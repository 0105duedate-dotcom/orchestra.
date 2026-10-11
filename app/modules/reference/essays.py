"""영어 에세이 공장 — 모으기 · Jev 분류 · 조합 (스키마 v21, 병철 요청 2026-10-10).

흐름
  1) 모으기(collect): config/essay_pipeline.json 의 사이트 새 글 목록(RSS/Atom)에서 링크·제목만 담는다 — LLM 없음, 0원.
  2) 분류(index): 노트북이 원문을 잠깐 읽어 Jev 에게 건넨다 → 담을 만한가·매체(영화/철학/음악/책)·깊이·글감 적합도·주제(내용 주제 색인)마다 예/아니오.
     저장은 링크 + Jev 분류표만(원문·요약 없음). 담을 글은 refs(글) 한 줄 + 주제 색인으로 이어져 기존 주제 지도·조합에 들어간다.
  3) 조합(make_combos): 한 주제에 서로 다른 매체 3개 이상이 모이면 매체마다 가장 맞는 글 하나씩 골라 조합(ref_combos)을 만든다.
  4) 초고는 essay_writer.py (무료 모델이 원문을 새로 읽어 씀).
이름표: Jev 가 만든 것 = 'ai:typesafe/jev-1.13'.
v23 (병철 요청 2026-10-11, OpenRouter 없이도 돌게):
  - Jev 통로 = TypeSafe 직접(TYPESAFE_API_KEY) → OpenRouter. 둘 다 없거나 키·잔액 문제면 무료 LLM(free_llm.decide)이 같은 질문에 답해 대신 분류
    (그 글의 이름표는 그 모델, essays.jev 에 _by 로 남김).
  - 주제 짓기(propose_themes): Jev 는 새 주제를 못 만들므로, 어느 주제에도 안 든 글들을 무료 LLM 이 읽고 여러 글을 묶는 새 주제를 지어
    ref_themes 에 넣은 뒤 그 글들을 바로 다시 분류한다. Claude 는 검토(합치기·이름 고치기)만.
"""
from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime
from email.utils import parsedate_to_datetime
from html import unescape
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urljoin

from app.core import authors
from app.core.db import ROOT_DIR, get_conn
from app.modules.reference import reading, store, themes

CONFIG = Path(ROOT_DIR) / "config" / "essay_pipeline.json"
TOPICS = ("영화", "철학", "음악", "책")


class EssayError(ValueError):
    pass


def config() -> dict:
    try:
        return json.loads(CONFIG.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"sources": []}


def jev_who() -> str:
    return authors.ai_who((config().get("jev") or {}).get("model") or "typesafe/jev-1.13")


def _q(sql: str, params=()) -> list[dict]:
    conn = get_conn()
    try:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]
    finally:
        conn.close()


def _x(sql: str, params=()) -> int:
    conn = get_conn()
    try:
        with conn:
            return conn.execute(sql, params).lastrowid
    finally:
        conn.close()


def log_run(kind: str, ok: bool, detail: Any) -> int:
    return _x("INSERT INTO essay_runs (kind, ok, detail, finished_at) VALUES (?, ?, ?, datetime('now', 'localtime'))",
              (kind, 1 if ok else 0, json.dumps(detail, ensure_ascii=False, default=str)[:20000]))


# ---------------------------------------------------------------- 1) 모으기

def _get(url: str, timeout: int = 20) -> tuple[bytes, str, str]:
    req = urllib.request.Request(url, headers={"User-Agent": reading.UA, "Accept": "application/rss+xml, application/atom+xml, "
                                               "application/xml, text/xml, text/html;q=0.8", "Accept-Encoding": "identity"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as res:
            return res.read(4_000_000), res.headers.get("Content-Type", ""), res.geturl()
    except urllib.error.HTTPError as e:
        raise EssayError(f"응답 {e.code}") from None
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise EssayError(f"연결 안 됨: {getattr(e, 'reason', e)}") from None


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower() if isinstance(tag, str) else ""


def _text(el) -> str:
    return unescape(re.sub(r"\s+", " ", "".join(el.itertext()) if el is not None else "")).strip()


def _date(s: str) -> Optional[str]:
    s = (s or "").strip()
    if not s:
        return None
    try:
        return parsedate_to_datetime(s).strftime("%Y-%m-%d")
    except (TypeError, ValueError, IndexError):
        m = re.match(r"(\d{4}-\d{2}-\d{2})", s)
        return m.group(1) if m else None


def parse_feed(raw: bytes, base: str = "") -> list[dict]:
    """RSS 2.0 / Atom → [{url, title, author, published}] (최근 것부터, 피드 순서)."""
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as e:
        raise EssayError(f"피드를 읽지 못함 ({e})") from None
    items = []
    for el in root.iter():
        name = _local(el.tag)
        if name not in ("item", "entry"):
            continue
        d: dict[str, Any] = {}
        for ch in el:
            n = _local(ch.tag)
            if n == "title":
                d["title"] = _text(ch)
            elif n == "link":
                href = ch.get("href")
                if href and ch.get("rel", "alternate") == "alternate":
                    d["url"] = urljoin(base, href)
                elif not href and _text(ch):
                    d.setdefault("url", _text(ch))
            elif n in ("creator", "author"):
                nm = ch.find("{*}name")
                d.setdefault("author", _text(nm) if nm is not None else _text(ch))
            elif n in ("pubdate", "published", "updated", "date"):
                d.setdefault("published", _date(_text(ch)))
            elif n == "guid" and (ch.get("isPermaLink", "true") != "false") and re.match(r"https?://", _text(ch)):
                d.setdefault("url", _text(ch))
        if d.get("url") and d.get("title"):
            items.append(d)
    return items


def discover_feed(html_bytes: bytes, base: str) -> Optional[str]:
    head = html_bytes[:300_000].decode("utf-8", "replace")
    for m in re.finditer(r"<link\b[^>]*>", head, re.I):
        tag = m.group(0)
        if re.search(r"rel=[\"']?alternate", tag, re.I) and re.search(r"type=[\"']?application/(rss|atom)\+xml", tag, re.I):
            h = re.search(r"href=[\"']([^\"']+)", tag, re.I)
            if h:
                return urljoin(base, unescape(h.group(1)))
    return None


def source_items(src: dict) -> tuple[list[dict], str]:
    """사이트 하나의 새 글 목록 → (글들, 쓴 피드 주소)."""
    url = src.get("feed") or src.get("home")
    if not url:
        raise EssayError("feed 나 home 주소가 없습니다")
    raw, ctype, final = _get(url)
    looks_xml = "xml" in ctype or raw.lstrip()[:200].lower().startswith((b"<?xml", b"<rss", b"<feed"))
    if not looks_xml:
        feed = discover_feed(raw, final)
        if not feed and src.get("feed") and src.get("home"):
            raw2, _, final2 = _get(src["home"])
            feed = discover_feed(raw2, final2)
        if not feed:
            raise EssayError("RSS 주소를 찾지 못함 — config 에 feed 를 적어 주세요")
        raw, ctype, final = _get(feed)
    return parse_feed(raw, final), final


def _known(url: str) -> bool:
    link = store.normalize_permalink(url)
    return bool(_q("SELECT 1 FROM essays WHERE url = ? UNION SELECT 1 FROM refs WHERE permalink = ?", (link, link)))


def collect(limit: Optional[int] = None, only: Optional[str] = None) -> dict:
    """사이트마다 새 글 링크를 담는다(per_source 개까지, 모두 합쳐 collect_per_day 개까지)."""
    cfg = config()
    total = int(limit or cfg.get("collect_per_day") or 24)
    per = int(cfg.get("per_source") or 3)
    added, report = [], []
    for src in cfg.get("sources") or []:
        if only and src.get("name") != only:
            continue
        if len(added) >= total:
            break
        row = {"source": src.get("name"), "new": 0}
        try:
            items, feed = source_items(src)
            row["feed"], row["items"] = feed, len(items)
            for it in items:
                if row["new"] >= per or len(added) >= total:
                    break
                try:
                    url = store.normalize_permalink(it["url"])
                except store.ReferenceRuleError:
                    continue
                if _known(url):
                    continue
                eid = _x("INSERT OR IGNORE INTO essays (url, title, site, author, published, source) VALUES (?, ?, ?, ?, ?, ?)",
                         (url, it["title"][:300], src.get("name"), (it.get("author") or "")[:120] or None, it.get("published"),
                          src.get("name")))
                if eid:
                    row["new"] += 1
                    added.append({"id": eid, "title": it["title"], "site": src.get("name")})
        except EssayError as e:
            row["error"] = str(e)
        report.append(row)
    log_run("모으기", not all("error" in r for r in report) if report else True, {"added": len(added), "sources": report})
    return {"added": added, "sources": report}


# ---------------------------------------------------------------- 2) Jev 분류

def _questions(theme_rows: list[dict]) -> dict:
    from app.modules.chat import jev
    q = {
        "keep": jev.noul(
            "Decide whether this web page is a substantive essay worth keeping as source material for a reflective personal essay.",
            "A substantive essay: argument, interpretation, criticism or personal reflection about ideas, art, film, music, books or how to live.",
            "Not an essay source: news, announcement, interview transcript, listicle, event or product notice, newsletter, short blurb, or the page text is missing."),
        "medium": jev.choice("Which field is this essay mainly about?", {
            "영화": "Film, cinema, directors, television or moving images",
            "철학": "Philosophy, ideas, ethics, mind, society or how to live",
            "음악": "Music, musicians, songs, albums or sound",
            "책": "Books, literature, poetry, writers or reading",
            "기타": "Something else (science, politics, travel, technology …)"}),
        "depth": jev.score("How deep and developed is the essay?", [
            "Light: short or surface-level", "Moderate: develops one idea with some evidence",
            "Deep: sustained, original argument with rich examples"]),
        "fit": jev.score("How well could this essay be combined with works from other fields (film, music, books, philosophy) in one essay?", [
            "Hard to connect beyond its own topic", "Some ideas could connect to other fields",
            "A universal human theme that connects naturally across film, music, books and philosophy"]),
    }
    for t in theme_rows:
        desc = (t.get("description") or "").strip()
        q[f"theme_{t['id']}"] = jev.noul(
            f"Does the essay meaningfully engage this theme? Theme (Korean): '{t['name']}'" + (f" — {desc}" if desc else ""),
            f"Yes, the theme '{t['name']}' is central or clearly developed in the essay.",
            "No, the theme is absent or only mentioned in passing.")
    return q


def index_one(eid: int) -> dict:
    """에세이 하나: 원문을 읽어 Jev 로 분류 → 상태·분류표 저장, 담을 글이면 refs(글)+주제 색인."""
    from app.modules.chat import jev
    cfg = config()
    jc = cfg.get("jev") or {}
    rows = _q("SELECT * FROM essays WHERE id = ?", (eid,))
    if not rows:
        raise EssayError(f"에세이 #{eid} 가 없습니다.")
    e = rows[0]
    try:
        page = reading.fetch_web_text(e["url"], max_chars=int(jc.get("max_chars") or 60000))
    except store.ReferenceRuleError as ex:
        _x("UPDATE essays SET status = '끊김', error = ?, checked_at = datetime('now', 'localtime') WHERE id = ?", (str(ex)[:300], eid))
        return {"id": eid, "status": "끊김", "error": str(ex)}
    text = page.get("text") or ""
    words = len(re.findall(r"[A-Za-z']+", text))
    if words < int(cfg.get("min_words") or 900):
        _x("UPDATE essays SET status = '건너뜀', words = ?, error = ?, checked_at = datetime('now', 'localtime') WHERE id = ?",
           (words, f"너무 짧음 ({words}단어) — Jev 에 보내지 않음", eid))
        return {"id": eid, "status": "건너뜀", "words": words}
    trows = _q("SELECT id, name, description FROM ref_themes ORDER BY id")
    state = {"title": page.get("title") or e["title"], "site": page.get("site") or e["site"] or "", "text": text}
    res = _classify(eid, state, _questions(trows), jc)
    A = res["answers"]
    keep_p = jev.p_yes(A.get("keep"))
    medium, medium_p = jev.picked(A.get("medium"))
    depth, fit = jev.level(A.get("depth")), jev.level(A.get("fit"))
    th = float(jc.get("theme_threshold") or 0.6)
    got = []
    for t in trows:
        p = jev.p_yes(A.get(f"theme_{t['id']}"))
        if p is not None and p >= th:
            got.append({"id": t["id"], "name": t["name"], "p": round(p, 3)})
    got.sort(key=lambda x: -x["p"])
    keep = keep_p is not None and keep_p >= float(jc.get("keep_threshold") or 0.55)
    status = "분류됨" if keep else "건너뜀"
    slim = {k: {kk: vv for kk, vv in (v or {}).items() if kk in ("choice", "noul", "score", "confidence")} for k, v in A.items()
            if isinstance(v, dict)}
    ref_id = None
    who = res.get("who") or jev_who()
    if res.get("who"):
        slim["_by"] = res["who"]
    if keep and medium in TOPICS:
        try:
            ref = store.insert_reference(who, topic=medium, title=state["title"][:300], permalink=e["url"],
                                         author=page.get("author") or e["author"], keywords=[g["name"] for g in got[:6]],
                                         source="web", medium="글", site=state["site"][:120] or None,
                                         note=f"영어 에세이 공장 — {'Jev' if not res.get('who') else '무료 LLM'} 분류 (원문·요약 저장 안 함)",
                                         description=(f"영어 에세이 · {state['site'] or e['source'] or ''} · "
                                                      f"{'Jev' if not res.get('who') else '무료 LLM'} 분류: {medium}"
                                                      + (f" · 주제 {', '.join(g['name'] for g in got[:4])}" if got else "")
                                                      + " — 원문은 링크에서 (요약 없음)"))
            ref_id = ref["id"]
        except store.DuplicateReference as d:
            ref_id = d.existing_id
        if ref_id and got:
            tag = "Jev" if not res.get("who") else "무료 LLM"
            themes.assign(ref_id, [{"name": g["name"], "reason": f"{tag} {g['p']:.0%}", "weight": 1 if g["p"] >= 0.8 else 0.5}
                                   for g in got[:6]], who)
    _x("""UPDATE essays SET status = ?, words = ?, medium = ?, medium_p = ?, keep_p = ?, depth = ?, fit = ?, themes = ?, jev = ?,
          cost_usd = cost_usd + ?, ref_id = COALESCE(?, ref_id), error = NULL, title = ?, author = COALESCE(author, ?),
          indexed_at = datetime('now', 'localtime'), checked_at = datetime('now', 'localtime') WHERE id = ?""",
       (status, words, medium, medium_p, keep_p, depth, fit, json.dumps(got, ensure_ascii=False), json.dumps(slim, ensure_ascii=False),
        res["cost_usd"], ref_id, state["title"][:300], page.get("author"), eid))
    return {"id": eid, "status": status, "medium": medium, "keep_p": keep_p, "themes": got, "cost_usd": res["cost_usd"], "ref_id": ref_id}


def can_classify() -> bool:
    from app.modules.chat import jev
    from app.modules.reference import free_llm
    return jev.available() or bool(free_llm.order("classify"))


def _classify(eid: int, state: dict, questions: dict, jc: dict) -> dict:
    """Jev(TypeSafe 직접 → OpenRouter) → 안 되면(키 없음·잔액·한도) 무료 LLM 이 같은 질문에 답함."""
    from app.modules.chat import jev
    from app.modules.reference import free_llm
    err = None
    if jev.available():
        try:
            return jev.decide(state, questions, model=jc.get("model"))
        except jev.JevError as ex:
            err = str(ex)
            if not any(w in err for w in ("키", "잔액", "한도", "401", "402", "크레딧", "닿지 못", "답하지 않")):
                _x("UPDATE essays SET error = ? WHERE id = ?", (err[:300], eid))
                raise EssayError(err)
    if jc.get("free_fallback", True):
        try:
            return free_llm.decide(state, questions, max_text=int(jc.get("free_max_chars") or 14000))
        except free_llm.FreeError as ex:
            err = (err + " / " if err else "") + str(ex)
    msg = err or "분류할 통로가 없습니다 — Jev 키(TYPESAFE_API_KEY·OPENROUTER_API_KEY)나 무료 LLM(config/무료_LLM_설정방법.txt)."
    _x("UPDATE essays SET error = ? WHERE id = ?", (msg[:300], eid))
    raise EssayError(msg)


def index(limit: Optional[int] = None) -> dict:
    cfg = config()
    n = int(limit or cfg.get("index_per_day") or 24)
    done, errors = [], []
    for r in _q("SELECT id FROM essays WHERE status = '새로' ORDER BY id LIMIT ?", (n,)):
        try:
            done.append(index_one(r["id"]))
        except EssayError as e:
            errors.append({"id": r["id"], "error": str(e)})
            if any(w in str(e) for w in ("키", "잔액", "한도")):   # 키·돈 문제면 더 해도 소용없음
                break
    cost = sum(float(d.get("cost_usd") or 0) for d in done)
    log_run("분류", not errors, {"done": len(done), "kept": sum(1 for d in done if d["status"] == "분류됨"),
                                 "cost_usd": cost, "errors": errors[:10]})
    return {"done": done, "errors": errors, "cost_usd": cost}


# ---------------------------------------------------------------- 2-1) 새 주제 짓기 (무료 LLM)

THEME_GUIDE = """너는 병철의 글감 서가를 정리하는 사서다. 아래 영어 에세이들은 기존 주제 어디에도 들지 못했다.
여러 글을 함께 묶을 '내용 주제'를 지어라. 주제 = 그 글들이 공통으로 묻는 인간적 물음 (예: '기억과 시간', '몸이 아는 것', '확신과 의심 사이').
- 주제마다 서로 다른 글 2편 이상을 묶는다. 한 편만 맞는 주제는 만들지 않는다.
- 영화·음악·책·철학을 가로질러 이어질 만한 보편적인 물음일수록 좋다. 매체 이름(영화, 음악)이나 사람 이름은 주제가 아니다.
- 이름은 한국어 20자 이하, 설명은 한국어 한두 문장(무엇을 묻는 주제인가).
- 아래 '기존 주제'와 뜻이 같으면 새로 만들지 말고 existing 에 그 이름을 그대로 쓴다.
- 최대 MAXN개. 묶을 것이 없으면 빈 목록.
JSON 하나로만 답한다: {"themes": [{"name": "...", "description": "...", "existing": null 또는 "기존 주제 이름", "essays": [글 번호, ...]}]}"""


def propose_themes(limit: int = 12, max_new: int = 3, reindex: bool = True) -> dict:
    """주제 없이 담긴 글(분류됨·themes 빈 것)을 무료 LLM 이 읽고 새 주제를 지음 → ref_themes → 그 글들을 다시 분류(새 주제 질문이 붙음)."""
    from app.modules.reference import free_llm
    rows = _q("SELECT id, url, title, site, medium FROM essays WHERE status = '분류됨' AND themes = '[]' ORDER BY id DESC LIMIT ?", (limit,))
    if len(rows) < 2:
        return {"made": [], "reindexed": [], "note": "주제 없는 글이 2편 미만"}
    docs = []
    for i, r in enumerate(rows, 1):
        try:
            page = reading.fetch_web_text(r["url"], max_chars=2500)
            ex = re.sub(r"\s+", " ", page.get("text") or "")[:1400]
        except store.ReferenceRuleError:
            ex = ""
        docs.append(f"[{i}] ({r['medium'] or '?'}) {r['title']} — {r['site'] or ''}\n{ex}")
    existing = [t["name"] for t in _q("SELECT name FROM ref_themes ORDER BY id")]
    system = THEME_GUIDE.replace("MAXN", str(max_new))
    user = "기존 주제: " + (", ".join(existing) if existing else "(없음)") + "\n\n글들:\n" + "\n\n".join(docs)
    try:
        raw, who = free_llm.ask_json(system, user, max_tokens=3000, kind="classify")
    except free_llm.FreeError as ex:
        log_run("주제", False, {"error": str(ex)[:300]})
        raise EssayError(str(ex))
    made, touched = [], set()
    for t in (raw.get("themes") if isinstance(raw, dict) else None) or []:
        if len(made) >= max_new or not isinstance(t, dict):
            continue
        ids = []
        for n in t.get("essays") or []:
            try:
                k = int(n)
            except (TypeError, ValueError):
                continue
            if 1 <= k <= len(rows) and rows[k - 1]["id"] not in ids:
                ids.append(rows[k - 1]["id"])
        if len(ids) < 2:
            continue
        name = (t.get("existing") or t.get("name") or "").strip()
        if not name or len(name) > 40:
            continue
        try:
            th = themes.ensure_theme(name, who, (t.get("description") or "").strip()[:300] or None)
        except store.ReferenceRuleError:
            continue
        made.append({"id": th["id"], "name": th["name"], "new": name not in existing, "essays": ids})
        touched.update(ids)
    redone = []
    if reindex and touched:
        for eid in sorted(touched):
            _x("UPDATE essays SET status = '새로' WHERE id = ?", (eid,))
            try:
                redone.append(index_one(eid))
            except EssayError as ex:
                redone.append({"id": eid, "error": str(ex)[:200]})
    log_run("주제", True, {"made": made, "by": who, "reindexed": len(redone)})
    return {"made": made, "by": who, "reindexed": redone}


# ---------------------------------------------------------------- 3) 조합

def _used_refs() -> set[int]:
    return {r["ref_id"] for r in _q("SELECT ci.ref_id FROM ref_combo_items ci JOIN ref_combos c ON c.id = ci.combo_id "
                                    "WHERE c.created_by = ?", (jev_who(),))}


def make_combos(limit: int = 4) -> dict:
    """한 주제에 서로 다른 매체 3개 이상 → 매체마다 가장 맞는 글 하나(Jev 확률 × 적합도 × 깊이) → 조합.
    영어 에세이를 중심으로, 모자란 매체는 예전에 읽어 둔 '글'(링크 있음)로 채운다. 이미 공장 조합에 쓴 글은 다시 쓰지 않는다."""
    who = jev_who()
    used = _used_refs()
    ess = {r["ref_id"]: r for r in _q("SELECT * FROM essays WHERE status = '분류됨' AND ref_id IS NOT NULL")}
    made = []
    for t in _q("SELECT id, name FROM ref_themes ORDER BY id"):
        if len(made) >= limit:
            break
        cands = _q("""SELECT r.id, r.topic, r.title, r.site, r.permalink, i.weight FROM ref_theme_items i JOIN refs r ON r.id = i.ref_id
                      WHERE i.theme_id = ? AND r.medium = '글' AND r.permalink IS NOT NULL""", (t["id"],))
        best: dict[str, tuple[float, dict]] = {}
        for c in cands:
            if c["id"] in used or c["topic"] not in TOPICS:
                continue
            e = ess.get(c["id"])
            if e:
                p = next((g["p"] for g in json.loads(e["themes"] or "[]") if g["id"] == t["id"]), c["weight"])
                sc = p * (1 + (e["fit"] or 0)) * (1 + (e["depth"] or 0) / 2) + 0.5   # 영어 에세이를 먼저
            else:
                sc = float(c["weight"] or 0.5)
            if c["topic"] not in best or sc > best[c["topic"]][0]:
                best[c["topic"]] = (sc, c)
        if len(best) < 3 or not any(b[1]["id"] in ess for b in best.values()):
            continue
        picks = sorted(best.values(), key=lambda x: -x[0])[:4]
        items = [{"ref_id": c["id"], "role": f"{c['topic']} · {c['site'] or ''}".strip(" ·")} for _, c in picks]
        title = f"{t['name']} — " + " · ".join(c["topic"] for _, c in picks)
        combo = themes.save_combo(title, items, who, theme_names=[t["name"]])
        used.update(i["ref_id"] for i in items)
        made.append({"id": combo["id"], "title": title, "items": len(items)})
    if made:
        log_run("조합", True, {"made": made})
    return {"made": made}


# ---------------------------------------------------------------- 보기

def _row(r: dict) -> dict:
    r["themes"] = json.loads(r.get("themes") or "[]")
    r.pop("jev", None)
    return r


def list_essays(status: Optional[str] = None, limit: int = 200) -> list[dict]:
    rows = _q("SELECT * FROM essays " + ("WHERE status = ? " if status else "") + "ORDER BY id DESC LIMIT ?",
              ((status, limit) if status else (limit,)))
    return [_row(r) for r in rows]


def skip(eid: int, back: bool = False) -> dict:
    """병철이 화면에서: 이 글 건너뛰기(조합에 안 씀) / 되돌리기(다시 분류 대기)."""
    if not _q("SELECT 1 FROM essays WHERE id = ?", (eid,)):
        raise EssayError(f"에세이 #{eid} 가 없습니다.")
    _x("UPDATE essays SET status = ?, error = ? WHERE id = ?", ("새로" if back else "건너뜀", None if back else "병철이 건너뜀", eid))
    return _row(_q("SELECT * FROM essays WHERE id = ?", (eid,))[0])


def stats() -> dict:
    by = {r["status"]: r["n"] for r in _q("SELECT status, COUNT(*) AS n FROM essays GROUP BY status")}
    month = datetime.now().strftime("%Y-%m")
    cost = _q("SELECT COALESCE(SUM(cost_usd), 0) AS c FROM essays WHERE substr(indexed_at, 1, 7) = ?", (month,))[0]["c"]
    media = {r["medium"]: r["n"] for r in _q("SELECT medium, COUNT(*) AS n FROM essays WHERE status = '분류됨' GROUP BY medium")}
    combos = _q("SELECT COUNT(*) AS n FROM ref_combos WHERE created_by = ?", (jev_who(),))[0]["n"]
    no_theme = _q("SELECT COUNT(*) AS n FROM essays WHERE status = '분류됨' AND themes = '[]'")[0]["n"]
    runs = _q("SELECT id, kind, ok, detail, finished_at FROM essay_runs ORDER BY id DESC LIMIT 12")
    for r in runs:
        try:
            r["detail"] = json.loads(r["detail"] or "null")
        except ValueError:
            pass
    return {"by_status": by, "media": media, "jev_cost_month": round(float(cost), 5), "combos": combos, "no_theme": no_theme,
            "runs": runs, "sources": [s.get("name") for s in config().get("sources") or []]}


def pipeline() -> dict:
    """흐름 도식용 (병철 요청 2026-10-11): 글이 지금 어느 단계에 몇 편 있나.
    ①② 는 글(essays) 단위, ③ 은 조합 단위, ④⑤⑥ 은 초고(ref_pieces) 단위 — 한 편이 다음 단계로 가면 앞 단계 숫자에서 빠진다(지금 머문 곳만 셈)."""
    by = {r["status"]: r["n"] for r in _q("SELECT status, COUNT(*) AS n FROM essays GROUP BY status")}
    total = sum(by.values())
    used = _q("""SELECT COUNT(*) AS n FROM essays e WHERE e.status = '분류됨' AND e.ref_id IN
                 (SELECT ci.ref_id FROM ref_combo_items ci JOIN ref_combos c ON c.id = ci.combo_id WHERE c.status != '보관')""")[0]["n"]
    kept = by.get("분류됨", 0)
    jw = jev_who()
    # 공장의 초고: 무료 모델(ai:)이 쓴 판이 있거나, Jev 조합에서 나왔거나, 아직 '요청'인 에세이
    pieces = _q("""SELECT p.id, p.status, p.rewrite_requested FROM ref_pieces p LEFT JOIN ref_combos c ON c.id = p.combo_id
                   WHERE p.form = '에세이' AND p.parent_id IS NULL AND (p.status = '요청' OR c.created_by = ?
                         OR EXISTS (SELECT 1 FROM ref_piece_versions v WHERE v.piece_id = p.id AND v.author GLOB 'ai:*'))""", (jw,))
    ps: dict[str, int] = {}
    for p in pieces:
        ps[p["status"]] = ps.get(p["status"], 0) + 1
    rewrite = sum(1 for p in pieces if p["rewrite_requested"] and p["status"] in ("초고", "고치는 중"))
    combos_all = _q("SELECT COUNT(*) AS n FROM ref_combos WHERE created_by = ? AND status != '보관'", (jw,))[0]["n"]
    combos_wait = _q("""SELECT COUNT(*) AS n FROM ref_combos c WHERE c.created_by = ? AND c.status != '보관'
                        AND NOT EXISTS (SELECT 1 FROM ref_pieces p WHERE p.combo_id = c.id AND p.form = '에세이')""", (jw,))[0]["n"]
    words = 0
    try:   # 워드로 저장된 글 수 (C:\orchestra\글모음\…_#id.docx)
        from app.modules.reference import drafts
        done_ids = {p["id"] for p in pieces if p["status"] == "다 고침"}
        words = sum(1 for f in drafts.docx_dir().glob("*_#*.docx") if f.stem.rsplit("_#", 1)[-1].isdigit()
                    and int(f.stem.rsplit("_#", 1)[-1]) in done_ids)
    except Exception:
        pass
    dropped = by.get("건너뜀", 0) + by.get("끊김", 0) + by.get("오류", 0)
    stages = [
        {"key": "collect", "steps": ["모으기"], "name": "모으기", "n": by.get("새로", 0), "unit": "편", "what": "분류 기다림",
         "sub": f"모두 {total}편 모음"},
        {"key": "index", "steps": ["분류", "주제"], "name": "Jev 분류", "n": max(0, kept - used), "unit": "편", "what": "담음 · 조합 전",
         "sub": f"걸러짐 {dropped}편" if dropped else "걸러진 글 없음"},
        {"key": "combo", "steps": ["조합"], "name": "조합", "n": combos_wait + ps.get("요청", 0), "unit": "개", "what": "초고 기다림",
         "sub": f"조합 {combos_all}개 · 글 {used}편 씀"},
        {"key": "draft", "steps": ["초고"], "name": "무료 모델 초고", "n": ps.get("초고", 0), "unit": "편", "what": "병철 차례",
         "sub": f"다시 쓰기 대기 {rewrite}편" if rewrite else "무료 모델이 씀"},
        {"key": "edit", "steps": [], "name": "병철 고침", "n": ps.get("고치는 중", 0), "unit": "편", "what": "고치는 중", "sub": ""},
        {"key": "done", "steps": [], "name": "다 고침 · 워드", "n": ps.get("다 고침", 0), "unit": "편", "what": "끝",
         "sub": f"워드 파일 {words}개"},
    ]
    return {"total": total, "stages": stages,
            "bar": [{"key": "wait", "label": "분류 기다림", "n": by.get("새로", 0)},
                    {"key": "kept", "label": "담음 · 조합 전", "n": max(0, kept - used)},
                    {"key": "used", "label": "조합에 들어감", "n": used},
                    {"key": "drop", "label": "걸러짐(건너뜀·끊김·오류)", "n": dropped}]}
