"""넣은 링크 → 읽고 정리 → 근거 카드 → 아침 신문 (links.drop, v77 — 병철 텔레그램 요청 2026-12-10).

'메타 뮤즈'(밤새 자료를 찾는 에이전트) 나 병철이 기사·원문 링크를 넣으면:
  1) 받기 — 링크 여러 개를 한 번에 (글 속 주소를 모두 뽑음). 같은 주소(utm 꼬리·#조각 무시)는 한 번만. 메모(note)를 같이 넣을 수 있다.
     넣는 길: API POST /api/evidence/links · MCP add_paper_links · 텔레그램 /link · inbox/paper_links/*.txt|md|url|json 파일.
  2) 읽기 — 노트북이 주소를 열어 제목·매체·본문을 뽑는다 (reference/reading.fetch_web_text, 돈 안 듦).
     못 읽으면(유료벽·PDF·자바스크립트 전용) 넣은 사람 메모가 40자 이상일 때 메모만으로 정리(확신도 낮춤), 아니면 '실패'로 남기고
     다음 차례에 다시 (최대 MAX_ATTEMPTS 번). 링크 하나가 실패해도 다음 링크는 계속 — 실패는 health_log(소스 'links.drop').
  3) 정리 — 무료 LLM(Jev 배차 task 'evidence.link_drop', Vertex·유료 키 안 씀)이 한국어 요약 + 핵심 주장 몇 줄(JSON).
     원문 대조: 주장 속 숫자가 원문에 없으면 그 주장은 버리고, 따옴표 인용은 원문에 글자 그대로 있을 때만 남긴다.
     LLM 이 모두 실패하면 규칙 정리(원문 설명·첫 문단)로 카드 하나.
  4) 카드 — source_type 'link_drop': 요약 카드 1장 + 주장 카드 여러 장 (metrics: link·title·site·drop_id·by·kind).
  5) 신문 — paper.build 가 조판 직전에 밀린 링크를 처리(run)하고, gather 가 지난 호 뒤 정리된 링크를 '넣은 자료' 구획으로 모든 면에 준다
     (paper_items · paper_desk.brief_lines). 신문 시각은 MORNING_PAPER_TIME (기본 11:00).
"""
from __future__ import annotations

import json
import os
import re
import shutil
import threading
from datetime import datetime, timedelta
from typing import Any, Callable, Optional
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from app.core.db import ROOT_DIR
from app.modules.evidence import store as E

SRC = "links.drop"                       # health_log 소스 이름
SOURCE_TYPE = "link_drop"
TASK = "evidence.link_drop"              # Jev 배차 일 이름 (conductor.TASKS)
INBOX_DIR = ROOT_DIR / "inbox" / "paper_links"
TS = "%Y-%m-%d %H:%M:%S"
MAX_ATTEMPTS = 3                         # 읽기·정리 실패를 몇 번까지 다시
TEXT_MAX = 14000                         # LLM 에 줄 본문 글자 수
NOTE_MAX = 2000
NOTE_MIN_FALLBACK = 40                   # 원문을 못 읽었을 때 메모만으로 정리하려면 이 글자 수 이상
POINTS_MAX = 6                           # 링크 하나에서 주장 카드 최대
PAPER_MAX = 15                           # 신문 한 호에 넣는 링크 최대
STATUSES = ("queued", "done", "failed")
# 카드 metrics 가운데 '수치'가 아닌 꼬리표 (신문이 수치 칸에 넣지 않게)
META_KEYS = ("link", "title", "site", "drop_id", "by", "kind", "note", "quote", "speaker", "fallback")

_URL = re.compile(r"https?://[^\s<>\"'\]\)}，。、]+", re.I)
_TRACK = re.compile(r"^(utm_|fbclid$|gclid$|igshid$|mc_cid$|mc_eid$|ref_src$|cmpid$)", re.I)
_LOCK = threading.Lock()
_READY: set = set()
state: dict = {"running": False, "last": None, "last_at": None}


def _clock() -> datetime:
    return datetime.now()


def _now() -> str:
    return _clock().strftime(TS)


# ---------------------------------------------------------------- 표
_DDL = """
CREATE TABLE IF NOT EXISTS link_drops (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    url          TEXT NOT NULL UNIQUE,         -- 맞춘 주소 (utm 꼬리·#조각 뺌)
    raw_url      TEXT,                         -- 넣은 그대로
    note         TEXT,                         -- 넣은 사람 메모 (왜 넣었나 · 에이전트 요약)
    by           TEXT NOT NULL DEFAULT 'muse', -- 누가 넣었나 (muse · byeong · 에이전트 이름)
    via          TEXT,                         -- api · mcp · telegram · inbox
    status       TEXT NOT NULL DEFAULT 'queued',
    attempts     INTEGER NOT NULL DEFAULT 0,
    submitted_at TEXT NOT NULL,
    processed_at TEXT,
    title        TEXT,
    site         TEXT,
    published    TEXT,
    chars        INTEGER,
    digest       TEXT,                         -- JSON {title_ko, summary, points[], model, fallback}
    card_ids     TEXT,                         -- JSON [근거 카드 id]
    error        TEXT
);
CREATE INDEX IF NOT EXISTS link_drops_status ON link_drops(status, submitted_at);
CREATE INDEX IF NOT EXISTS link_drops_done ON link_drops(processed_at);
"""


def _conn():
    from app.core import db
    c = E._conn()
    key = str(db.DB_PATH)
    if key not in _READY:
        c.executescript(_DDL)
        _READY.add(key)
    return c


def _rows(sql: str, params=()) -> list[dict]:
    c = _conn()
    try:
        return [dict(r) for r in c.execute(sql, params).fetchall()]
    finally:
        c.close()


def _exec(sql: str, params=()) -> int:
    c = _conn()
    try:
        with c:
            cur = c.execute(sql, params)
            return cur.lastrowid
    finally:
        c.close()


def _j(v, default):
    try:
        return json.loads(v) if v else default
    except (TypeError, ValueError):
        return default


def _health(level: str, reason: str, detail: Any = None, run_id: Optional[str] = None) -> None:
    E.log_health(SRC, level, reason[:300] if reason else None, detail=detail, run_id=run_id)


# ---------------------------------------------------------------- 1) 받기
def extract_urls(text: str) -> list[str]:
    """글 속 http(s) 주소를 차례대로 (끝의 문장부호는 뗌)."""
    out = []
    for m in _URL.finditer(text or ""):
        u = m.group(0).rstrip(".,;:!?…'\"")
        if u not in out:
            out.append(u)
    return out


def normalize_url(u: str) -> Optional[str]:
    """주소 맞추기 — 스킴·호스트 소문자, #조각 · utm_ 같은 추적 꼬리 뺌. 틀린 모양이면 None."""
    s = (u or "").strip().strip("<>")
    if not re.match(r"^https?://", s, re.I):
        return None
    p = urlsplit(s)
    if not p.netloc or "." not in p.netloc:
        return None
    q = urlencode([(k, v) for k, v in parse_qsl(p.query, keep_blank_values=True) if not _TRACK.match(k)])
    path = p.path or "/"
    return urlunsplit((p.scheme.lower(), p.netloc.lower(), path, q, ""))


def submit(urls: Any = None, note: str = "", by: str = "muse", via: str = "api", text: str = "") -> dict:
    """링크를 받는다. urls = 주소 하나·목록, text = 주소가 섞인 글(모두 뽑음). 메모는 모든 링크에 같이 붙음.
    → {added:[{id,url}], duplicate:[{id,url,status}], bad:[raw]}"""
    raw: list[str] = []
    if isinstance(urls, str):
        raw += extract_urls(urls) or [urls]
    elif isinstance(urls, (list, tuple)):
        for u in urls:
            raw += extract_urls(str(u)) or [str(u)]
    raw += extract_urls(text or "")
    note = (note or "").strip()[:NOTE_MAX] or None
    by = (by or "muse").strip()[:40] or "muse"
    out: dict = {"added": [], "duplicate": [], "bad": []}
    seen = set()
    for r in raw:
        n = normalize_url(r)
        if not n:
            if r.strip():
                out["bad"].append(r.strip()[:200])
            continue
        if n in seen:
            continue
        seen.add(n)
        old = _rows("SELECT id, status FROM link_drops WHERE url = ?", (n,))
        if old:
            if note and old[0]["status"] != "done":   # 아직 처리 전이면 새 메모를 붙여 둠
                _exec("UPDATE link_drops SET note = COALESCE(note || char(10), '') || ? WHERE id = ?", (note, old[0]["id"]))
            out["duplicate"].append({"id": old[0]["id"], "url": n, "status": old[0]["status"]})
            continue
        rid = _exec("INSERT INTO link_drops (url, raw_url, note, by, via, status, submitted_at) VALUES (?,?,?,?,?, 'queued', ?)",
                    (n, r.strip()[:2000], note, by, via, _now()))
        out["added"].append({"id": rid, "url": n})
    if out["added"]:
        _health("info", f"링크 {len(out['added'])}개 받음 ({via})", detail={"by": by, "dup": len(out["duplicate"])})
    return out


def scan_inbox() -> dict:
    """inbox/paper_links/ 의 .txt·.md·.url·.json 파일에서 주소를 뽑아 넣고, 파일은 _done/ 으로 옮긴다 (지우지 않음).
    .json 은 {"urls": [...], "note": "...", "by": "..."} 또는 [{"url", "note"}] 모양도 받음."""
    res = {"files": 0, "added": 0, "duplicate": 0, "errors": []}
    if not INBOX_DIR.exists():
        return res
    for p in sorted(INBOX_DIR.iterdir()):
        if not p.is_file() or p.suffix.lower() not in (".txt", ".md", ".url", ".json"):
            continue
        try:
            body = p.read_text(encoding="utf-8", errors="replace")
            parts: list[dict] = []
            if p.suffix.lower() == ".json":
                d = json.loads(body)
                if isinstance(d, dict):
                    parts.append({"urls": d.get("urls") or d.get("url") or [], "note": d.get("note") or "", "by": d.get("by") or "muse"})
                elif isinstance(d, list):
                    for x in d:
                        if isinstance(x, dict):
                            parts.append({"urls": x.get("url") or x.get("urls") or [], "note": x.get("note") or "", "by": x.get("by") or "muse"})
                        else:
                            parts.append({"urls": str(x), "note": "", "by": "muse"})
            else:
                # 주소가 없는 줄은 메모로 (에이전트가 한 줄 설명을 같이 적는 경우)
                note = "\n".join(ln.strip() for ln in body.splitlines() if ln.strip() and not _URL.search(ln))[:NOTE_MAX]
                parts.append({"urls": extract_urls(body), "note": note, "by": "muse"})
            for x in parts:
                r = submit(x["urls"], note=x["note"], by=x["by"], via="inbox")
                res["added"] += len(r["added"])
                res["duplicate"] += len(r["duplicate"])
            done = INBOX_DIR / "_done"
            done.mkdir(parents=True, exist_ok=True)
            dest = done / p.name
            if dest.exists():
                dest = done / f"{p.stem}_{_clock():%Y%m%d%H%M%S}{p.suffix}"
            shutil.move(str(p), str(dest))
            res["files"] += 1
        except Exception as e:   # noqa: BLE001 — 파일 하나가 깨져도 다음 파일은 계속
            res["errors"].append({"file": p.name, "error": f"{type(e).__name__}: {str(e)[:160]}"})
            _health("warn", f"inbox 링크 파일 못 읽음: {p.name}: {type(e).__name__}")
    return res


# ---------------------------------------------------------------- 2) 읽기 · 3) 정리
def _fetch(url: str) -> dict:
    """주소 → {url, title, site, published, description, text, chars} (돈 안 듦)."""
    from app.modules.reference import reading
    return reading.fetch_web_text(url, max_chars=TEXT_MAX)


def _ask(system: str, user: str) -> tuple[Any, str]:
    """무료 LLM (Jev 배차 — Vertex·유료 키를 쓰지 않는 일) → (JSON, 이름표)."""
    from app.modules.reference import free_llm
    return free_llm.ask_json(system, user, max_tokens=3000, kind="classify", task=TASK)


SYSTEM = ("You are a careful Korean financial news editor. Read ONE article (or, if the article could not be opened, only the submitter's note) "
          "and summarise it for a Korean morning investment newspaper. Use ONLY facts in the given text — never invent numbers, names, dates or quotes. "
          "Reply with ONE JSON object only:\n"
          '{"title_ko": "한국어 제목 (원제 뜻)", "summary": "한국어 요약 3~5문장 — 무엇이 일어났나·왜 중요한가·시장/종목 영향", '
          '"stance": "bull|bear|neutral|mixed (시장·관련 종목에 좋은 소식이면 bull)", "tickers": ["US 티커 대문자, 원문에 나온 회사만"], '
          '"points": [{"claim": "한국어 한 문장 핵심 주장 (숫자는 원문 그대로)", "tickers": ["..."], "stance": "bull|bear|neutral|mixed", '
          '"speaker": "말한 사람·기관 (있으면)", "quote": "원문 문장을 글자 그대로 복사한 짧은 인용 (없으면 빈 문자열)"}]}\n'
          f"points: at most {POINTS_MAX}, most market-moving first.")


def _norm_space(s: str) -> str:
    return re.sub(r"\s+", " ", s or "").strip()


def _digits(s: str) -> list[str]:
    """'3.5%' · '1,200' · '2027' → ['3.5', '1200', '2027'] (쉼표 뺌)."""
    return [x.replace(",", "").rstrip(".") for x in re.findall(r"\d[\d,]*(?:\.\d+)?", s or "")]


def verify_point(point: dict, source: str) -> Optional[dict]:
    """원문 대조 — 주장 속 숫자가 원문에 모두 있어야 남김 · 인용은 원문에 글자 그대로 있을 때만. 틀리면 None (주장 버림)."""
    claim = _norm_space(str(point.get("claim") or ""))[:400]
    if len(claim) < 8:
        return None
    src_digits = set(_digits(source))
    if any(d not in src_digits for d in _digits(claim)):
        return None
    q = _norm_space(str(point.get("quote") or ""))[:300]
    if q and q.strip("\"'“”‘’") not in _norm_space(source):
        q = ""
    st = str(point.get("stance") or "neutral").lower()
    return {"claim": claim, "tickers": [str(t).upper() for t in point.get("tickers") or [] if re.match(r"^[A-Za-z0-9.\-]{1,10}$", str(t))][:6],
            "stance": st if st in E.STANCES else "neutral", "speaker": _norm_space(str(point.get("speaker") or ""))[:80], "quote": q}


def _rule_digest(doc: dict, note: str) -> dict:
    """LLM 이 모두 실패했을 때 — 원문 설명·첫 문단(또는 메모)으로 요약 (돈 안 듦)."""
    paras = [p.strip() for p in (doc.get("text") or "").split("\n\n") if len(p.strip()) > 40]
    summary = _norm_space(doc.get("description") or "") or _norm_space(" ".join(paras[:2]))[:600] or _norm_space(note)[:600]
    return {"title_ko": doc.get("title") or "", "summary": summary, "stance": "neutral", "tickers": [], "points": [], "model": "rule", "fallback": True}


def digest(doc: dict, note: str = "") -> dict:
    """읽은 글(또는 메모) → {title_ko, summary, stance, tickers, points[], model, fallback}. 원문 대조를 마친 주장만."""
    source = "\n".join(x for x in (doc.get("title") or "", doc.get("description") or "", doc.get("text") or "", note or "") if x)
    user = (f"주소: {doc.get('url') or ''}\n매체: {doc.get('site') or ''}\n제목: {doc.get('title') or ''}\n게시: {doc.get('published') or ''}\n"
            + (f"넣은 사람 메모: {note}\n" if note else "")
            + f"\n===== 본문 =====\n{(doc.get('text') or '(원문을 열지 못함 — 메모만 있음)')[:TEXT_MAX]}\n===== 끝 =====")
    try:
        body, who = _ask(SYSTEM, user)
        if not isinstance(body, dict) or not str(body.get("summary") or "").strip():
            raise ValueError("요약이 빈 답")
    except Exception as e:   # noqa: BLE001 — 규칙 정리로
        _health("warn", f"LLM 정리 실패 → 규칙 정리: {type(e).__name__}: {str(e)[:160]}", detail={"url": doc.get("url")})
        return _rule_digest(doc, note)
    pts, dropped = [], 0
    for p in (body.get("points") or [])[:POINTS_MAX * 2]:
        v = verify_point(p, source) if isinstance(p, dict) else None
        if v:
            pts.append(v)
        else:
            dropped += 1
        if len(pts) >= POINTS_MAX:
            break
    summary = _norm_space(str(body.get("summary") or ""))[:1200]
    st = str(body.get("stance") or "neutral").lower()
    return {"title_ko": _norm_space(str(body.get("title_ko") or doc.get("title") or ""))[:200], "summary": summary,
            "stance": st if st in E.STANCES else "neutral",
            "tickers": [str(t).upper() for t in body.get("tickers") or [] if re.match(r"^[A-Za-z0-9.\-]{1,10}$", str(t))][:8],
            "points": pts, "dropped": dropped, "model": who, "fallback": False}


def _cards(row: dict, doc: dict, dg: dict, memo_only: bool) -> list[int]:
    """요약 카드 1장 + 주장 카드들 → 카드 id 목록."""
    base = {"link": row["url"], "title": doc.get("title") or dg.get("title_ko") or "", "site": doc.get("site") or "",
            "drop_id": row["id"], "by": row["by"]}
    if memo_only:
        base["fallback"] = "메모만 (원문을 열지 못함)"
    name = doc.get("site") or urlsplit(row["url"]).netloc
    conf = 0.35 if memo_only else (0.45 if dg.get("fallback") else 0.6)
    pub = doc.get("published") or None
    ids = []
    head = _norm_space(f"{dg.get('title_ko') or doc.get('title') or ''} — {dg.get('summary') or ''}").strip(" —")
    if head:
        r = E.add_card(head[:600], SOURCE_TYPE, tickers=dg.get("tickers"), source_name=name, published_at=pub,
                       metrics={**base, "kind": "summary"}, stance=dg.get("stance") or "neutral", source_url_or_path=row["url"],
                       confidence=conf, raw_excerpt=(doc.get("text") or row.get("note") or "")[:500])
        ids.append(r["id"])
    for p in dg.get("points") or []:
        met = {**base, "kind": "point"}
        if p.get("speaker"):
            met["speaker"] = p["speaker"]
        if p.get("quote"):
            met["quote"] = p["quote"]
        r = E.add_card(p["claim"], SOURCE_TYPE, tickers=p.get("tickers") or dg.get("tickers"), source_name=name, published_at=pub,
                       metrics=met, stance=p.get("stance") or "neutral", source_url_or_path=row["url"], confidence=conf,
                       raw_excerpt=p.get("quote") or None)
        ids.append(r["id"])
    return ids


def process_one(row: dict, run_id: Optional[str] = None) -> dict:
    """링크 하나 처리 — 실패해도 예외를 밖으로 던지지 않음. → {id, ok, cards | error}"""
    note = row.get("note") or ""
    memo_only = False
    try:
        try:
            doc = _fetch(row["url"])
            if len(_norm_space(doc.get("text") or "")) < 200 and not doc.get("description"):
                raise ValueError("본문이 거의 없음 (자바스크립트 전용·유료벽일 수 있음)")
        except Exception as fe:   # noqa: BLE001
            if len(_norm_space(note)) < NOTE_MIN_FALLBACK:
                raise RuntimeError(f"원문을 못 읽음: {type(fe).__name__}: {str(fe)[:200]}") from None
            memo_only = True
            doc = {"url": row["url"], "title": "", "site": urlsplit(row["url"]).netloc.removeprefix("www."), "text": "", "description": ""}
            _health("warn", f"원문을 못 읽어 메모만으로 정리: {type(fe).__name__}", detail={"id": row["id"], "url": row["url"]}, run_id=run_id)
        dg = digest(doc, note)
        if not dg.get("summary"):
            raise RuntimeError("정리할 내용이 없음")
        ids = _cards(row, doc, dg, memo_only)
        _exec("UPDATE link_drops SET status='done', attempts=attempts+1, processed_at=?, title=?, site=?, published=?, chars=?, "
              "digest=?, card_ids=?, error=NULL WHERE id=?",
              (_now(), (doc.get("title") or dg.get("title_ko") or "")[:300], doc.get("site"), doc.get("published"), doc.get("chars"),
               json.dumps({**dg, "memo_only": memo_only}, ensure_ascii=False), json.dumps(ids), row["id"]))
        _health("info", f"링크 정리 → 카드 {len(ids)}장", detail={"id": row["id"], "url": row["url"], "model": dg.get("model")}, run_id=run_id)
        return {"id": row["id"], "ok": True, "cards": len(ids), "memo_only": memo_only}
    except Exception as e:   # noqa: BLE001 — 링크 하나가 실패해도 다음은 계속
        att = int(row.get("attempts") or 0) + 1
        err = f"{type(e).__name__}: {str(e)[:300]}"
        _exec("UPDATE link_drops SET status=?, attempts=?, error=?, processed_at=? WHERE id=?",
              ("failed" if att >= MAX_ATTEMPTS else "queued", att, err, _now() if att >= MAX_ATTEMPTS else None, row["id"]))
        _health("error" if att >= MAX_ATTEMPTS else "warn", f"링크 처리 실패 ({att}/{MAX_ATTEMPTS}): {err}",
                detail={"id": row["id"], "url": row["url"]}, run_id=run_id)
        return {"id": row["id"], "ok": False, "error": err, "attempts": att}


def process(limit: Optional[int] = None, run_id: Optional[str] = None) -> dict:
    """밀린 링크(queued)를 오래된 것부터 처리."""
    lim = limit if limit is not None else int(os.environ.get("LINK_DROP_MAX") or 30)
    rows = _rows("SELECT * FROM link_drops WHERE status = 'queued' ORDER BY submitted_at, id LIMIT ?", (max(1, lim),))
    res = [process_one(r, run_id) for r in rows]
    return {"processed": len(res), "ok": sum(1 for r in res if r["ok"]), "failed": [r for r in res if not r["ok"]]}


def enabled() -> bool:
    return (os.environ.get("LINK_DROP") or "1").strip().lower() not in ("0", "false", "off", "no")


def run(run_id: Optional[str] = None, limit: Optional[int] = None) -> dict:
    """inbox 파일 → 밀린 링크 처리. 다른 차례가 돌고 있으면 {'busy': True}."""
    if not enabled():
        return {"skip": "LINK_DROP=0"}
    if not _LOCK.acquire(blocking=False):
        return {"busy": True}
    state["running"] = True
    try:
        out: dict = {}
        try:
            out["inbox"] = scan_inbox()
        except Exception as e:   # noqa: BLE001
            out["inbox"] = {"error": str(e)[:200]}
            _health("error", f"inbox 훑기 실패: {type(e).__name__}: {str(e)[:200]}", run_id=run_id)
        out.update(process(limit, run_id))
        state.update(last=out, last_at=_now())
        return out
    finally:
        state["running"] = False
        _LOCK.release()


def run_background(limit: Optional[int] = None) -> bool:
    if state["running"]:
        return False
    threading.Thread(target=run, kwargs={"limit": limit}, daemon=True, name="link-drop").start()
    return True


def retry(drop_id: int) -> dict:
    """실패한 링크를 다시 차례에 (시도 횟수 0 으로)."""
    n = _rows("SELECT id FROM link_drops WHERE id = ?", (int(drop_id),))
    if not n:
        return {"ok": False, "error": "없는 링크 번호"}
    _exec("UPDATE link_drops SET status='queued', attempts=0, error=NULL WHERE id=?", (int(drop_id),))
    return {"ok": True, "id": int(drop_id)}


# ---------------------------------------------------------------- 보기
def _view(r: dict, full: bool = False) -> dict:
    dg = _j(r.get("digest"), {}) or {}
    out = {k: r.get(k) for k in ("id", "url", "by", "via", "status", "attempts", "submitted_at", "processed_at", "title", "site", "error")}
    out["note"] = (r.get("note") or "")[: (NOTE_MAX if full else 160)] or None
    out["title_ko"] = dg.get("title_ko")
    out["summary"] = dg.get("summary") if full else (dg.get("summary") or "")[:200] or None
    out["n_points"] = len(dg.get("points") or [])
    out["memo_only"] = bool(dg.get("memo_only"))
    out["cards"] = _j(r.get("card_ids"), [])
    if full:
        out["points"] = dg.get("points") or []
        out["model"] = dg.get("model")
    return out


def list_drops(status: Optional[str] = None, limit: int = 30, full: bool = False) -> list[dict]:
    sql, params = "SELECT * FROM link_drops", []
    if status:
        sql += " WHERE status = ?"
        params.append(status)
    sql += " ORDER BY id DESC LIMIT ?"
    params.append(max(1, min(int(limit), 500)))
    return [_view(r, full) for r in _rows(sql, params)]


def counts() -> dict:
    return {r["status"]: r["n"] for r in _rows("SELECT status, COUNT(*) AS n FROM link_drops GROUP BY status")}


def status_text(limit: int = 10) -> str:
    c = counts()
    lines = [f"🔗 넣은 링크 — 대기 {c.get('queued', 0)} · 정리 {c.get('done', 0)} · 실패 {c.get('failed', 0)}"]
    for x in list_drops(limit=limit):
        mark = {"done": "✅", "queued": "⏳", "failed": "⚠"}.get(x["status"], "·")
        lines.append(f"{mark} #{x['id']} {(x.get('title_ko') or x.get('title') or x['url'])[:70]}"
                     + (f" — {x['error'][:60]}" if x["status"] != "done" and x.get("error") else ""))
    return "\n".join(lines)


def paper_items(since: str, cutoff: str, limit: int = PAPER_MAX) -> list[dict]:
    """이번 호 재료 — 지난 호(since) 뒤 정리를 마친 링크. 오래된 것부터 (에이전트가 밤새 넣은 차례대로)."""
    out = []
    for r in _rows("SELECT * FROM link_drops WHERE status = 'done' AND processed_at > ? AND processed_at <= ? ORDER BY submitted_at, id LIMIT ?",
                   (since, cutoff, max(1, limit))):
        dg = _j(r.get("digest"), {}) or {}
        out.append({"id": f"link:{r['id']}", "url": r["url"], "site": r.get("site") or urlsplit(r["url"]).netloc, "title": r.get("title") or "",
                    "title_ko": dg.get("title_ko") or "", "summary": dg.get("summary") or "", "stance": dg.get("stance") or "neutral",
                    "tickers": dg.get("tickers") or [], "points": dg.get("points") or [], "note": (r.get("note") or "")[:300],
                    "by": r.get("by"), "published": r.get("published"), "memo_only": bool(dg.get("memo_only")),
                    "submitted_at": r.get("submitted_at")})
    return out


def brief_lines(items: list[dict]) -> list[str]:
    """신문 재료 구획 '[넣은 자료 …]' (paper._brief → paper_desk.brief_lines 가 붙임)."""
    if not items:
        return []
    L = ["\n[넣은 자료 — 메타 뮤즈·병철이 밤새 직접 넣은 기사·원문 링크를 읽고 정리한 것 (편집국이 꼭 보라고 넣은 자료). "
         "관련된 면의 기사 본문에 반드시 반영하고 매체 이름을 밝힐 것 — 요약·주장은 그 매체의 보도·주장이며, 숫자는 적힌 그대로만]"]
    for x in items:
        L.append(f"- {x['id']} [{x['site']}" + (f" · {str(x['published'])[:10]}" if x.get("published") else "") + "] "
                 + f"「{x['title_ko'] or x['title']}」" + (f" (원제 {x['title']})" if x.get("title") and x['title'] != x.get("title_ko") else "")
                 + f" | 입장 {x['stance']}" + (f" | 종목 {', '.join(x['tickers'])}" if x.get("tickers") else "")
                 + (" | ※원문을 열지 못해 넣은 사람 메모로 정리" if x.get("memo_only") else ""))
        if x.get("summary"):
            L.append(f"  요약: {x['summary']}")
        for p in x.get("points") or []:
            L.append(f"  · {p['claim']}" + (f" — {p['speaker']}" if p.get("speaker") else "") + (f" (원문: \"{p['quote']}\")" if p.get("quote") else ""))
        if x.get("note") and not x.get("memo_only"):
            L.append(f"  넣은 사람 메모: {x['note']}")
    return L
