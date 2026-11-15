"""단상 — 병철이 따로 쓴 짧은 글을 모으고, 그 문체를 배워 초안을 쓴다 (v29.5, 병철 요청 2026-10-12).

'배운다' = 머신러닝 훈련이 아니다. 세 겹으로 문체를 붙잡아 두고, 초안을 쓰는 모델이 매번 그것을 읽는다.
  ① 버릇 숫자 — style.metrics 로 단상 전체의 문장 길이·끝맺음·접속어·1인칭·쉼표 … 를 잰 평균 (계산, LLM 없음)
  ② 자주 쓰는 말 — 단상 둘 이상에 나오는 두 어절 묶음 (계산)
  ③ 문체 규칙 — 무료 LLM(Gemini 등)이 단상을 읽고 '이렇게 쓴다'를 규칙 + 실제 문장 예시로 적음 (ref_musing_rules, 켜기·끄기·고치기·직접 적기)
초안: 병철이 '무엇을 쓸지'(생각 한두 줄)와 형식(단상·에세이)을 주면, 무료 작가(영어 에세이 공장과 같은 essay_writers)가
  규칙 + 버릇 숫자 + 자주 쓰는 말 + 견본 단상(부탁과 가장 닮은 것 몇 편, 원문 그대로)을 읽고 쓴다 → 초고(ref_pieces)로 저장되어
  '초고' 화면에서 병철이 고치고(고친 내용은 기존 문체 장부로 또 배움) 워드로 저장.
단상에서 배운 규칙은 영어 에세이 초고·AI 대화의 지시문에도 함께 들어간다(모든 작가가 병철 문체를 흡수).
단상은 병철의 글 — AI 가 단상을 대신 쓰거나 저장하지 않는다(MCP 는 읽기만).
"""
from __future__ import annotations

import json
import math
import re
import threading
import time
from collections import Counter
from datetime import datetime
from typing import Any, Optional

from app.core.db import get_conn
from app.modules.reference import style

SCHEMA = """
CREATE TABLE IF NOT EXISTS ref_musings (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    title       TEXT,
    body        TEXT NOT NULL CHECK (length(trim(body)) > 0),
    written_on  TEXT,                       -- 쓴 날 (YYYY-MM-DD, 모르면 비움)
    tags        TEXT NOT NULL DEFAULT '[]', -- JSON 목록
    source      TEXT NOT NULL DEFAULT '직접',  -- 직접 · 붙여넣기 · 파일
    chars       INTEGER NOT NULL DEFAULT 0,
    created_at  TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    updated_at  TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);
CREATE TABLE IF NOT EXISTS ref_musing_rules (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    category    TEXT NOT NULL,
    rule        TEXT NOT NULL CHECK (length(trim(rule)) > 0),
    example     TEXT,                       -- 단상에서 그대로 옮긴 짧은 예 (80자 안)
    status      TEXT NOT NULL DEFAULT '켜짐' CHECK (status IN ('켜짐', '꺼짐')),
    created_by  TEXT NOT NULL,              -- byeong (직접 적음·고침) 또는 배운 모델 이름표
    created_at  TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    updated_at  TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);
CREATE TABLE IF NOT EXISTS ref_musing_learns (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    at          TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    n_musings   INTEGER NOT NULL,
    max_id      INTEGER NOT NULL,
    model       TEXT,
    summary     TEXT,
    n_rules     INTEGER NOT NULL DEFAULT 0,
    error       TEXT
);
"""
SOURCES = ("직접", "붙여넣기", "파일")
CATEGORIES = ["어휘", "문장 길이", "끝맺음", "접속", "구성", "태도", "형식", "이미지·비유"]
FORMS = {"단상": "단상 한 편 (400~900자, 한 가지 생각을 짧고 밀도 있게)",
         "에세이": "에세이 한 편 (2,000~3,000자, 한 물음을 따라 생각을 밀고 감)"}
SPLIT = re.compile(r"^\s*(?:-{3,}|={3,}|\*{3,})\s*$", re.M)   # 여러 편을 한꺼번에 붙여 넣을 때 사이 줄
AUTO_LEARN_EVERY = 3     # 마지막으로 배운 뒤 새 단상이 이만큼 쌓이면 저절로 다시 배움
MIN_TO_LEARN = 3
_JOB: dict = {"running": False}
_LOCK = threading.Lock()
_STOP2 = {"것이", "것을", "수 있다", "있는 것", "하는 것", "것은", "그 것", "수 없다"}


class MusingError(ValueError):
    pass


def _conn():
    c = get_conn()
    c.executescript(SCHEMA)
    return c


def _q(sql: str, params=()) -> list[dict]:
    c = _conn()
    try:
        return [dict(r) for r in c.execute(sql, params).fetchall()]
    finally:
        c.close()


def _x(sql: str, params=()) -> int:
    c = _conn()
    try:
        with c:
            return c.execute(sql, params).lastrowid
    finally:
        c.close()


def _chars(body: str) -> int:
    return len(re.sub(r"\s", "", body or ""))


def _row(r: dict) -> dict:
    r["tags"] = json.loads(r.get("tags") or "[]")
    return r


def _tags(tags) -> list[str]:
    if isinstance(tags, str):
        tags = re.split(r"[,#\s]+", tags)
    return [t.strip()[:30] for t in (tags or []) if t and t.strip()][:12]


def _date(d: Optional[str]) -> Optional[str]:
    d = (d or "").strip()
    if not d:
        return None
    try:
        return datetime.strptime(d[:10].replace(".", "-").replace("/", "-"), "%Y-%m-%d").strftime("%Y-%m-%d")
    except ValueError:
        raise MusingError("날짜는 2026-10-12 처럼 적어 주세요") from None


# ---------------------------------------------------------------- 저장 · 읽기

def add(body: str, title: Optional[str] = None, written_on: Optional[str] = None, tags=None, source: str = "직접",
        learn: bool = True) -> dict:
    body = (body or "").strip()
    if len(body) < 10:
        raise MusingError("단상이 너무 짧습니다 (10자 이상)")
    if source not in SOURCES:
        source = "직접"
    title = (title or "").strip()[:120] or None
    dup = _q("SELECT id FROM ref_musings WHERE body = ?", (body,))
    if dup:
        raise MusingError(f"같은 단상이 이미 있습니다 (#{dup[0]['id']})")
    mid = _x("INSERT INTO ref_musings (title, body, written_on, tags, source, chars) VALUES (?, ?, ?, ?, ?, ?)",
             (title, body, _date(written_on), json.dumps(_tags(tags), ensure_ascii=False), source, _chars(body)))
    if learn:
        maybe_learn()
    return get(mid)


def split_many(text: str) -> list[dict]:
    """여러 편을 한 번에: '---' 한 줄로 나눔. 각 편의 첫 줄이 '제목: …' 또는 '# …' 이면 제목, '날짜: 2026-10-01' 이면 쓴 날."""
    out = []
    for chunk in SPLIT.split(text or ""):
        lines = chunk.strip().split("\n")
        title = date = None
        while lines:
            m = re.match(r"^\s*(?:제목\s*[:：]|#+)\s*(.+)$", lines[0])
            d = re.match(r"^\s*(?:날짜|date)\s*[:：]\s*(\S+)", lines[0], re.I)
            if m and not title:
                title = m.group(1).strip()
            elif d and not date:
                date = d.group(1)
            else:
                break
            lines.pop(0)
        body = "\n".join(lines).strip()
        if len(body) >= 10:
            out.append({"title": title, "written_on": date, "body": body})
    return out


def add_many(text: str, source: str = "붙여넣기", tags=None) -> dict:
    parts = split_many(text)
    if not parts:
        raise MusingError("넣을 단상이 없습니다 — 여러 편이면 사이에 '---' 한 줄을 넣어 주세요")
    added, skipped = [], []
    for p in parts:
        try:
            added.append(add(p["body"], p["title"], p["written_on"], tags, source, learn=False)["id"])
        except MusingError as e:
            skipped.append(str(e))
    if added:
        maybe_learn()
    return {"added": added, "skipped": skipped}


def add_file(name: str, data: bytes, tags=None) -> dict:
    """.txt · .md · .docx — 파일 하나에 여러 편이면 '---' 로 나눠 둠, 아니면 파일 하나 = 한 편(파일 이름이 제목)."""
    low = (name or "").lower()
    if low.endswith(".docx"):
        try:
            import docx
            import io
            text = "\n".join(p.text for p in docx.Document(io.BytesIO(data)).paragraphs)
        except Exception as e:   # noqa: BLE001
            raise MusingError(f"워드 파일을 읽지 못했습니다: {e}") from None
    elif low.endswith((".txt", ".md")):
        for enc in ("utf-8-sig", "cp949", "utf-16"):
            try:
                text = data.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        else:
            raise MusingError("글자 인코딩을 알 수 없습니다 (UTF-8 로 저장해 주세요)")
    else:
        raise MusingError(".txt · .md · .docx 파일만 받습니다")
    if not SPLIT.search(text) and not re.match(r"^\s*(?:제목\s*[:：]|#)", text):
        stem = re.sub(r"\.(docx|txt|md)$", "", name, flags=re.I)
        text = f"제목: {stem}\n{text}"
    return add_many(text, "파일", tags)


def get(mid: int) -> dict:
    r = _q("SELECT * FROM ref_musings WHERE id = ?", (mid,))
    if not r:
        raise MusingError(f"단상 #{mid} 가 없습니다")
    return _row(r[0])


def update(mid: int, body: Optional[str] = None, title: Optional[str] = None, written_on: Optional[str] = None, tags=None) -> dict:
    cur = get(mid)
    body = cur["body"] if body is None else body.strip()
    if len(body) < 10:
        raise MusingError("단상이 너무 짧습니다 (10자 이상)")
    _x("UPDATE ref_musings SET body = ?, title = ?, written_on = ?, tags = ?, chars = ?, updated_at = datetime('now', 'localtime') WHERE id = ?",
       (body, cur["title"] if title is None else (title.strip()[:120] or None),
        cur["written_on"] if written_on is None else _date(written_on),
        json.dumps(cur["tags"] if tags is None else _tags(tags), ensure_ascii=False), _chars(body), mid))
    return get(mid)


def delete(mid: int) -> None:
    get(mid)
    _x("DELETE FROM ref_musings WHERE id = ?", (mid,))


def listing(q: str = "", tag: str = "", limit: int = 200) -> dict:
    where, params = [], []
    for w in (q or "").split():
        where.append("(body LIKE ? OR title LIKE ?)")
        params += [f"%{w}%", f"%{w}%"]
    if tag:
        where.append("tags LIKE ?")
        params.append(f'%"{tag}"%')
    rows = _q("SELECT * FROM ref_musings" + (" WHERE " + " AND ".join(where) if where else "")
              + " ORDER BY COALESCE(written_on, substr(created_at, 1, 10)) DESC, id DESC LIMIT ?", (*params, limit))
    tags = Counter(t for r in _q("SELECT tags FROM ref_musings") for t in json.loads(r["tags"] or "[]"))
    tot = _q("SELECT COUNT(*) AS n, COALESCE(SUM(chars), 0) AS c FROM ref_musings")[0]
    return {"items": [_row(r) for r in rows], "total": tot["n"], "chars": tot["c"], "tags": tags.most_common(30),
            "learn": last_learn(), "job": dict(_JOB)}


# ---------------------------------------------------------------- 문체 ① 버릇 숫자 ② 자주 쓰는 말 (계산)

def _bodies() -> list[str]:
    return [r["body"] for r in _q("SELECT body FROM ref_musings ORDER BY id")]


def phrases(bodies: Optional[list[str]] = None, top: int = 20) -> list[dict]:
    """단상 둘 이상에 나오는 두 어절 묶음 (예: '그럼에도 나는', '어쩌면 그것은'). 흔한 뼈대 말은 뺌."""
    bodies = bodies if bodies is not None else _bodies()
    df: Counter = Counter()
    tf: Counter = Counter()
    for b in bodies:
        seen = set()
        for s in style.sentences(b):
            toks = [style._bare(t) for t in s.split()]
            toks = [t for t in toks if t]
            for i in range(len(toks) - 1):
                g = f"{toks[i]} {toks[i + 1]}"
                if len(g) < 4 or g in _STOP2:
                    continue
                tf[g] += 1
                seen.add(g)
        df.update(seen)
    need = 2 if len(bodies) >= 2 else 1
    out = [{"phrase": g, "musings": df[g], "times": tf[g]} for g in df if df[g] >= need]
    out.sort(key=lambda x: (-x["musings"], -x["times"], x["phrase"]))
    return out[:top]


def profile() -> dict:
    bodies = _bodies()
    if not bodies:
        return {"n": 0, "numbers": [], "phrases": [], "endings": {}, "length": None}
    mm = style.mean_metrics(bodies)
    chars = [_chars(b) for b in bodies]
    ends = Counter(style.ending(s) for b in bodies for s in style.sentences(b))
    total = sum(ends.values()) or 1
    conn = Counter()
    for b in bodies:
        for k, v in style.metrics(b).get("top_connectives") or []:
            conn[k] += v
    nums = [{"metric": k, "label": style.METRIC_LABEL[k], "value": mm[k]} for k in style.KEY_METRICS if k in mm]
    return {"n": len(bodies), "numbers": nums, "phrases": phrases(bodies),
            "endings": {k: round(100 * v / total, 1) for k, v in ends.most_common()},
            "connectives": conn.most_common(8),
            "length": {"mean": round(sum(chars) / len(chars)), "min": min(chars), "max": max(chars)}}


# ---------------------------------------------------------------- 문체 ③ 규칙 (무료 LLM 이 읽고 적음)

def rules(status: Optional[str] = None) -> list[dict]:
    return _q("SELECT * FROM ref_musing_rules" + (" WHERE status = ?" if status else "") + " ORDER BY status = '꺼짐', id",
              (status,) if status else ())


def add_rule(category: str, rule: str, example: Optional[str] = None) -> dict:
    if not (rule or "").strip():
        raise MusingError("규칙을 적어 주세요")
    rid = _x("INSERT INTO ref_musing_rules (category, rule, example, created_by) VALUES (?, ?, ?, 'byeong')",
             ((category or "형식").strip()[:20], rule.strip()[:400], (example or "").strip()[:200] or None))
    return _q("SELECT * FROM ref_musing_rules WHERE id = ?", (rid,))[0]


def update_rule(rid: int, status: Optional[str] = None, rule: Optional[str] = None, category: Optional[str] = None) -> dict:
    r = _q("SELECT * FROM ref_musing_rules WHERE id = ?", (rid,))
    if not r:
        raise MusingError(f"규칙 #{rid} 가 없습니다")
    if status and status not in ("켜짐", "꺼짐"):
        raise MusingError("상태는 켜짐·꺼짐")
    edited = rule is not None and rule.strip() != r[0]["rule"]
    _x("UPDATE ref_musing_rules SET status = COALESCE(?, status), rule = COALESCE(?, rule), category = COALESCE(?, category), "
       "created_by = CASE WHEN ? THEN 'byeong' ELSE created_by END, updated_at = datetime('now', 'localtime') WHERE id = ?",
       (status, rule.strip()[:400] if rule else None, category, 1 if edited else 0, rid))
    return _q("SELECT * FROM ref_musing_rules WHERE id = ?", (rid,))[0]


def delete_rule(rid: int) -> None:
    _x("DELETE FROM ref_musing_rules WHERE id = ?", (rid,))


def last_learn() -> Optional[dict]:
    r = _q("SELECT * FROM ref_musing_learns ORDER BY id DESC LIMIT 1")
    return r[0] if r else None


def _learn_input(max_chars: int = 14000) -> tuple[str, int, int]:
    rows = _q("SELECT id, title, body FROM ref_musings ORDER BY id DESC")
    parts, used = [], 0
    for r in rows:   # 최근 것부터, 길이 한도 안에서 (한 편은 1,500자까지)
        b = r["body"][:1500]
        if used + len(b) > max_chars and parts:
            break
        parts.append(f"[단상 #{r['id']}{' · ' + r['title'] if r['title'] else ''}]\n{b}")
        used += len(b)
    return "\n\n".join(parts), len(parts), max((r["id"] for r in rows), default=0)


LEARN_SYSTEM = """You are a Korean prose-style analyst. You will read short personal essays (단상) written by one person, 병철.
Describe HOW he writes — not what he writes about — as concrete, checkable rules another writer could follow to imitate his voice.
Return JSON only: {"summary": "한국어 3~4문장 — 이 사람 문체의 큰 그림",
 "rules": [{"category": one of ["어휘","문장 길이","끝맺음","접속","구성","태도","형식","이미지·비유"],
            "rule": "한국어 한 문장, '~한다'/'~하지 않는다' 꼴의 지시 (예: '문단 첫 문장은 짧게 끊어 던지고 다음 문장에서 풀어 쓴다')",
            "example": "그 규칙이 보이는 그의 실제 문장을 80자 안으로 그대로 옮김"}]}
Give 8-14 rules. Base every rule on patterns that appear in more than one piece. Do not invent; do not praise; no generic advice."""


def learn(by: str = "자동") -> dict:
    """무료 LLM 이 단상을 읽고 문체 규칙을 다시 적는다. 병철이 직접 적거나 고친 규칙(created_by byeong)은 그대로 두고,
    지난번 배운 규칙(모델이 적은 것)은 이번 결과로 바꾼다. 꺼 둔 규칙과 같은 말은 다시 켜지 않는다."""
    from app.modules.reference import free_llm as FL
    text, n, max_id = _learn_input()
    if n < MIN_TO_LEARN:
        raise MusingError(f"단상이 {MIN_TO_LEARN}편 이상 있어야 문체를 배울 수 있습니다 (지금 {n}편)")
    pf = profile()
    nums = "\n".join(f"- {x['label']}: {x['value']}" for x in pf["numbers"][:12])
    user = f"버릇 숫자(계산한 값):\n{nums}\n\n단상 {n}편:\n\n{text}"
    try:
        d, who = FL.ask_json(LEARN_SYSTEM, user, max_tokens=6000, task="reference.musing")
    except Exception as e:   # noqa: BLE001
        _x("INSERT INTO ref_musing_learns (n_musings, max_id, error) VALUES (?, ?, ?)", (n, max_id, str(e)[:500]))
        raise MusingError(f"문체를 배우지 못했습니다 — {e}") from None
    got = [x for x in (d.get("rules") or []) if isinstance(x, dict) and str(x.get("rule") or "").strip()] if isinstance(d, dict) else []
    if not got:
        _x("INSERT INTO ref_musing_learns (n_musings, max_id, model, error) VALUES (?, ?, ?, ?)", (n, max_id, who, "규칙이 비어 있는 답"))
        raise MusingError("무료 LLM 의 답에 규칙이 없었습니다 — 잠시 뒤 다시 눌러 주세요")
    off = {r["rule"] for r in rules("꺼짐")}
    c = _conn()
    try:
        with c:
            c.execute("DELETE FROM ref_musing_rules WHERE created_by != 'byeong' AND status = '켜짐'")
            k = 0
            for x in got[:16]:
                rule = str(x["rule"]).strip()[:400]
                if rule in off:
                    continue
                cat = str(x.get("category") or "형식").strip()[:20]
                c.execute("INSERT INTO ref_musing_rules (category, rule, example, created_by) VALUES (?, ?, ?, ?)",
                          (cat if cat in CATEGORIES else "형식", rule, str(x.get("example") or "")[:200] or None, who))
                k += 1
            c.execute("INSERT INTO ref_musing_learns (n_musings, max_id, model, summary, n_rules) VALUES (?, ?, ?, ?, ?)",
                      (n, max_id, who, str(d.get("summary") or "")[:1500], k))
    finally:
        c.close()
    return {"rules": k, "musings": n, "model": who, "summary": d.get("summary"), "by": by}


def _run_job(kind: str, fn, *a, **k) -> dict:
    with _LOCK:
        if _JOB.get("running"):
            raise MusingError(f"'{_JOB.get('kind')}' 이(가) 아직 도는 중입니다")
        _JOB.clear()
        _JOB.update({"running": True, "kind": kind, "started": time.strftime("%H:%M:%S")})

    def work():
        try:
            _JOB.update({"result": fn(*a, **k), "error": None})
        except Exception as e:   # noqa: BLE001
            _JOB.update({"result": None, "error": str(e)[:500]})
        finally:
            _JOB.update({"running": False, "ended": time.strftime("%H:%M:%S")})

    threading.Thread(target=work, daemon=True, name=f"musing-{kind}").start()
    return dict(_JOB)


def job() -> dict:
    return dict(_JOB)


def learn_bg(by: str = "병철") -> dict:
    return _run_job("문체 배우기", learn, by)


def maybe_learn() -> None:
    """새 단상이 AUTO_LEARN_EVERY 편 쌓이면 뒤에서 다시 배움 (도는 일이 있으면 건너뜀)."""
    try:
        n = _q("SELECT COUNT(*) AS n, COALESCE(MAX(id), 0) AS m FROM ref_musings")[0]
        last = last_learn()
        base = last["max_id"] if last and not last.get("error") else 0
        newer = _q("SELECT COUNT(*) AS n FROM ref_musings WHERE id > ?", (base,))[0]["n"]
        if n["n"] >= MIN_TO_LEARN and (last is None or last.get("error") or newer >= AUTO_LEARN_EVERY) and not _JOB.get("running"):
            learn_bg("자동")
    except Exception:   # noqa: BLE001 — 저장은 이미 됨
        pass


# ---------------------------------------------------------------- 견본 고르기 (부탁과 닮은 단상)

def _grams(t: str) -> Counter:
    t = re.sub(r"\s+", "", t or "")
    return Counter(t[i:i + 2] for i in range(len(t) - 1))


def _cos(a: Counter, b: Counter) -> float:
    if not a or not b:
        return 0.0
    dot = sum(v * b.get(k, 0) for k, v in a.items())
    return dot / (math.sqrt(sum(v * v for v in a.values())) * math.sqrt(sum(v * v for v in b.values())))


def samples(prompt: str, k: int = 4, max_chars: int = 5000, must: Optional[list[int]] = None) -> list[dict]:
    """견본: 부탁과 글자 조각(2글자)이 가장 닮은 단상 + 가장 최근 단상 하나 (같은 말투를 여러 결로 보여 주려고)."""
    rows = _q("SELECT id, title, body FROM ref_musings ORDER BY id DESC")
    if not rows:
        return []
    must = [m for m in (must or []) if any(r["id"] == m for r in rows)]
    g = _grams(prompt)
    ranked = sorted(rows, key=lambda r: -_cos(g, _grams(r["body"])))
    pick = [r for r in rows if r["id"] in must]
    for r in ranked[: k + 2] + rows[:1]:
        if len(pick) >= k + len(must):
            break
        if r not in pick:
            pick.append(r)
    out, used = [], 0
    for r in pick:
        b = r["body"][:1800]
        if used + len(b) > max_chars and out:
            break
        out.append({"id": r["id"], "title": r["title"], "body": b})
        used += len(b)
    return out


# ---------------------------------------------------------------- 지시문 조각 (초안·영어 에세이·AI 대화가 함께 씀)

def style_section(max_rules: int = 20, with_numbers: bool = True) -> str:
    rs = rules("켜짐")
    if not rs and not _q("SELECT 1 FROM ref_musings LIMIT 1"):
        return ""
    out = ["## 병철의 단상에서 배운 문체"]
    last = last_learn()
    if last and last.get("summary"):
        out.append(last["summary"])
    out += [f"- [{r['category']}] {r['rule']}" + (f" (예: 「{r['example']}」)" if r.get("example") else "") for r in rs[:max_rules]]
    if with_numbers:
        pf = profile()
        if pf["n"]:
            pick = {"avg_sentence", "short_share", "long_share", "sentences_per_paragraph", "end_da", "end_q", "end_noun",
                    "connectives", "first_person", "commas", "dashes", "ellipsis"}
            out.append("버릇 숫자(병철 단상 평균): " + " · ".join(f"{x['label']} {x['value']}" for x in pf["numbers"] if x["metric"] in pick))
            if pf["phrases"]:
                out.append("자주 쓰는 말: " + ", ".join(f"'{p['phrase']}'" for p in pf["phrases"][:12]))
    return "\n".join(out)


# ---------------------------------------------------------------- 초안 쓰기

DRAFT_GUIDE = """너는 병철의 글 초안을 쓰는 작가다. 병철은 이 초안을 직접 고쳐 자기 글로 완성한다.
가장 중요한 것은 병철의 목소리다 — 아래 '단상에서 배운 문체'와 '견본 단상'의 말투·호흡·문장 길이·끝맺음을 그대로 따른다.
- 첫 줄은 '제목: …', 빈 줄 뒤에 본문. 한국어.
- 견본 단상의 내용·문장을 옮기지 않는다(말투만 따른다). 병철이 '이어 쓸 단상'으로 고른 것이 있으면 그 생각을 이어 받아 넓힌다.
- 사실·숫자·인용을 지어내지 않는다. 모르면 쓰지 않는다. 설명조·교훈조로 끝맺지 않는다.
- 형식과 길이를 지킨다."""


def build_messages(prompt: str, form: str, continue_ids: Optional[list[int]] = None, budget: int = 9000) -> tuple[list[dict], list[int]]:
    if form not in FORMS:
        raise MusingError(f"형식은 {list(FORMS)} 중 하나")
    sty = style_section()
    smp = samples(prompt, k=4, max_chars=max(2500, budget - len(sty) - 1500), must=continue_ids)
    cont = [s for s in smp if s["id"] in (continue_ids or [])]
    rest = [s for s in smp if s["id"] not in (continue_ids or [])]
    system = DRAFT_GUIDE + "\n\n" + (sty or "(아직 배운 규칙이 없음 — 견본 단상의 말투를 따른다)")
    if rest:
        system += "\n\n## 견본 단상 (말투만 따른다)\n" + "\n\n".join(f"《{s['title'] or '#' + str(s['id'])}》\n{s['body']}" for s in rest)
    user = [f"# 쓸 것\n형식: {FORMS[form]}", f"무엇을: {prompt.strip()}"]
    if cont:
        user.append("## 이어 쓸 단상 (이 생각을 이어 받아 넓힌다)\n" + "\n\n".join(f"《{s['title'] or '#' + str(s['id'])}》\n{s['body']}" for s in cont))
    return [{"role": "system", "content": system}, {"role": "user", "content": "\n\n".join(user)}], [s["id"] for s in smp]


def draft(prompt: str, form: str = "단상", continue_ids: Optional[list[int]] = None, writer: Optional[str] = None, tries: int = 4) -> dict:
    """초안 한 편 → 초고(ref_pieces, 형태 '에세이')로 저장. 작가는 영어 에세이 공장의 무료 작가 중 덜 쓴 것부터(막히면 다음)."""
    from app.modules.chat import models as M, providers as P
    from app.modules.reference import drafts, essay_writer as EW
    prompt = (prompt or "").strip()
    if len(prompt) < 4:
        raise MusingError("무엇을 쓸지 한두 줄 적어 주세요")
    if not _q("SELECT 1 FROM ref_musings LIMIT 1"):
        raise MusingError("먼저 단상을 하나 이상 저장해 주세요 — 그 문체로 씁니다")
    errors, used = [], set()
    order: list[dict] = []
    if writer:
        w0 = next((w for w in EW.writers(include_off=False) if w["key"] == writer), None)
        if not w0:
            raise MusingError("고른 작가가 꺼져 있거나 없습니다")
        order.append(w0)
    for _ in range(tries):
        w = order.pop(0) if order else EW.pick(used)
        if not w:
            break
        used.add(w["key"])
        b = EW.budget_for(w)
        msgs, sample_ids = build_messages(prompt, form, continue_ids, budget=b["style_chars"] + 3000)
        max_tok = b["max_tokens"] if form == "에세이" else min(b["max_tokens"], 3000)
        t0 = time.monotonic()
        try:
            r = EW._call(w, msgs, {**b, "max_tokens": max_tok})
            title, body = EW.parse_draft(r.get("text") or "", prompt[:30])
            if len(body) < (250 if form == "단상" else 900):
                raise EW.WriterError(f"답이 너무 짧습니다 ({len(body)}자)")
        except (P.ProviderError, EW.WriterError) as e:
            sw = P.switch_reason(getattr(e, "status", None), str(e))
            if sw:
                M.cool(M.split_key(w["key"])[1], sw[1], sw[0])
            errors.append(f"{w['label']}: {str(e)[:160]}")
            continue
        note = (f"단상 문체로 쓴 {form} 초안 · {w['label']} · 견본 단상 {', '.join('#' + str(i) for i in sample_ids)}"
                + (f" · 이어 쓴 단상 {', '.join('#' + str(i) for i in continue_ids)}" if continue_ids else "")
                + f" · {round(time.monotonic() - t0)}초 · 부탁: {prompt[:200]}")
        saved = drafts.save_claude_version(body, "에세이", title, note=note, author=w["who"])
        try:
            drafts._exec("UPDATE ref_pieces SET request_note = ? WHERE id = ?", (f"[단상 문체 · {form}] {prompt[:500]}", saved["id"]))
        except Exception:   # noqa: BLE001
            pass
        return {"piece_id": saved["id"], "title": saved["title"], "writer": w["label"], "samples": sample_ids, "errors": errors}
    raise MusingError("초안을 쓸 수 있는 무료 작가가 없었습니다: " + ("; ".join(errors) if errors else
                      "켜진 작가가 없음 — 레퍼런스 '영어 에세이'의 작가 목록이나 무료 통로(Gemini 등) 키를 확인하세요"))


def draft_bg(prompt: str, form: str = "단상", continue_ids: Optional[list[int]] = None, writer: Optional[str] = None) -> dict:
    return _run_job("초안 쓰기", draft, prompt, form, continue_ids, writer)


def writer_list() -> list[dict]:
    from app.modules.reference import essay_writer as EW
    return [{"key": w["key"], "label": w["label"], "ready": EW.ready(w), "drafts": w["drafts"]} for w in EW.writers(include_off=False)]
