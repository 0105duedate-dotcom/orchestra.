"""신기술 위험 보험 레이더 — 저장 (v64, 병철 2026-12-03 '기술혁신에 따른 위험을 관리하는 보험을 찾는 정보 파이프라인').

두 표:
- ins_tech_products : 찾은 보험 상품 하나 = 한 줄. dedup_key(보험사|상품 이름 정규화)로 같은 상품은 한 번만, 출처는 합친다.
- ins_tech_articles : 수집한 기사 하나 = 한 줄(url 하나). 정리 상태 llm_state 로 '대기 → 완료 / 상품아님 / 실패'.

상품 상태(후보·확인·관심·제외)는 화면 버튼(병철)만 바꾼다 — 자동 코드·MCP 는 '후보'로만 만든다.
표는 CREATE TABLE IF NOT EXISTS 로 만들어 기존 데이터를 그대로 둔다(evidence 와 같은 방식). 저장은 app/core/db.get_conn() 만.
"""
from __future__ import annotations

import json
import re
from datetime import datetime
from typing import Any, Optional

from app.core import db

# 기술 분야 (키, 화면 이름)
TECHS = (
    ("ai", "AI(생성형·에이전트)"),
    ("av", "자율주행"),
    ("drone", "드론·UAM"),
    ("robot", "로봇"),
    ("other", "기타 신기술"),
)
TECH_KEYS = tuple(k for k, _ in TECHS)
COVERAGES = ("배상책임", "성능보증", "사이버", "운영중단·비용", "자동차", "재물", "복합", "기타")
STATUS = ("후보", "확인", "관심", "제외")
ORIGINS = ("seed", "pipeline", "claude", "byeong")
LLM_STATES = ("대기", "완료", "상품아님", "실패")

TS = "%Y-%m-%d %H:%M:%S"


def _in(values: tuple) -> str:
    return ", ".join(f"'{v}'" for v in values)


SCHEMA = f"""
CREATE TABLE IF NOT EXISTS ins_tech_products (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    dedup_key    TEXT NOT NULL UNIQUE,
    name         TEXT NOT NULL CHECK (length(trim(name)) > 0),   -- 상품 이름
    insurer      TEXT,                                           -- 보험사(원보험사·MGA)
    partner      TEXT,                                           -- 함께 만든 곳(재보험사·AI 회사 등)
    tech         TEXT NOT NULL DEFAULT 'other' CHECK (tech IN ({_in(TECH_KEYS)})),
    coverage     TEXT NOT NULL DEFAULT '기타' CHECK (coverage IN ({_in(COVERAGES)})),
    country      TEXT,
    launched     TEXT,                                           -- 출시(발표) 때 'YYYY-MM' 또는 'YYYY-MM-DD'
    summary      TEXT,                                           -- 무엇을 보장하나 (한국어 한두 문장)
    trigger_note TEXT,                                           -- 보험사고 정의(무엇이 일어나야 보험금이 나가나)
    limits       TEXT,                                           -- 보상한도·판매 방식 등
    status       TEXT NOT NULL DEFAULT '후보' CHECK (status IN ({_in(STATUS)})),
    status_memo  TEXT,                                           -- 병철이 상태를 바꾸며 남긴 말
    origin       TEXT NOT NULL DEFAULT 'pipeline' CHECK (origin IN ({_in(ORIGINS)})),
    sources      TEXT NOT NULL DEFAULT '[]',                     -- JSON [url, ...]
    first_seen   TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    last_seen    TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);
CREATE INDEX IF NOT EXISTS ins_tech_products_tech ON ins_tech_products(tech, status);
CREATE TABLE IF NOT EXISTS ins_tech_articles (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    url          TEXT NOT NULL UNIQUE,
    title        TEXT NOT NULL,
    summary      TEXT,
    published    TEXT,
    publisher    TEXT,
    query        TEXT,
    lang         TEXT,
    tech         TEXT,                                           -- 규칙으로 본 기술 분야 (모르면 NULL)
    launch_like  INTEGER NOT NULL DEFAULT 0,                     -- 출시·도입 낱말이 있나
    llm_state    TEXT NOT NULL DEFAULT '대기' CHECK (llm_state IN ({_in(LLM_STATES)})),
    product_id   INTEGER REFERENCES ins_tech_products(id) ON DELETE SET NULL,
    collected_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);
CREATE INDEX IF NOT EXISTS ins_tech_articles_state ON ins_tech_articles(llm_state, collected_at);
CREATE TABLE IF NOT EXISTS ins_tech_meta (key TEXT PRIMARY KEY, value TEXT);
"""

_ready_for: set[str] = set()


class RadarRuleError(ValueError):
    pass


def _conn():
    conn = db.get_conn()
    key = str(db.DB_PATH)
    if key not in _ready_for:
        conn.executescript(SCHEMA)
        cols = {r[1] for r in conn.execute("PRAGMA table_info(ins_tech_products)")}
        if "anatomy" not in cols:   # v64.3 구조 해부 (JSON) — 기존 줄은 NULL 로 남음
            conn.execute("ALTER TABLE ins_tech_products ADD COLUMN anatomy TEXT")
        _ready_for.add(key)
    return conn


def _now() -> str:
    return datetime.now().strftime(TS)


def norm(s: Optional[str]) -> str:
    """같은 상품을 알아보려고 쓰는 모양 — 소문자, 기호·공백·흔한 꼬리말 없앰."""
    s = (s or "").lower()
    s = re.sub(r"\b(insurance|insurer|inc|ltd|llc|group|co|corp|company|plc|se|ag|the)\b", " ", s)
    s = re.sub(r"(보험|주식회사|㈜|손해|손보|화재)", " ", s) if s else s
    return re.sub(r"[^0-9a-z가-힣]+", "", s)


def dedup_key(name: str, insurer: Optional[str]) -> str:
    return f"{norm(insurer)}|{norm(name)}"


def _month(s: Optional[str]) -> Optional[int]:
    m = re.match(r"(\d{4})-(\d{2})", s or "")
    return int(m.group(1)) * 12 + int(m.group(2)) if m else None


def _same_product(conn, insurer: Optional[str], tech: str, coverage: str, launched: Optional[str]):
    """기사마다 상품 이름을 조금씩 다르게 쓴다(예: 'KB드론배상책임보험'·'개인용 드론보험 개정'·'Drone Liability Policy').
    보험사(정규화)·분야·보장 종류가 같고 발표 달이 두 달 안이면 같은 상품으로 본다. 보험사를 모르면 합치지 않음."""
    ins = norm(insurer)
    if not ins:
        return None
    mo = _month(launched)
    for r in conn.execute("SELECT * FROM ins_tech_products WHERE tech = ? AND coverage = ? ORDER BY id", (tech, coverage)):
        if r["dedup_key"].split("|")[0] != ins:
            continue
        om = _month(r["launched"])
        if mo is None or om is None or abs(mo - om) <= 2:
            return r
    return None


def _row(r) -> dict:
    d = dict(r)
    if "sources" in d:
        try:
            d["sources"] = json.loads(d["sources"] or "[]")
        except ValueError:
            d["sources"] = []
    if d.get("anatomy"):
        try:
            d["anatomy"] = json.loads(d["anatomy"])
        except ValueError:
            d["anatomy"] = None
    return d


# ---------------------------------------------------------------- 상품

def upsert_product(*, name: str, insurer: Optional[str] = None, partner: Optional[str] = None, tech: str = "other",
                   coverage: str = "기타", country: Optional[str] = None, launched: Optional[str] = None,
                   summary: Optional[str] = None, trigger_note: Optional[str] = None, limits: Optional[str] = None,
                   sources: Optional[list[str]] = None, origin: str = "pipeline") -> tuple[dict, bool]:
    """같은 상품(dedup_key)이 있으면 비어 있는 칸만 채우고 출처를 합친다. (상품, 새로 만들었나).
    상태는 건드리지 않는다 — 새 상품은 언제나 '후보'."""
    name = (name or "").strip()
    if not name:
        raise RadarRuleError("상품 이름이 비었습니다")
    if tech not in TECH_KEYS:
        tech = "other"
    if coverage not in COVERAGES:
        coverage = "기타"
    if origin not in ORIGINS:
        raise RadarRuleError(f"origin 은 {ORIGINS} 중 하나")
    src = [s.strip() for s in (sources or []) if isinstance(s, str) and s.strip()]
    key = dedup_key(name, insurer)
    with _conn() as conn:
        old = conn.execute("SELECT * FROM ins_tech_products WHERE dedup_key = ?", (key,)).fetchone()
        if old is None and origin in ("pipeline", "claude"):
            old = _same_product(conn, insurer, tech, coverage, launched)
        if old is None:
            cur = conn.execute(
                """INSERT INTO ins_tech_products (dedup_key, name, insurer, partner, tech, coverage, country, launched,
                   summary, trigger_note, limits, origin, sources) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (key, name[:200], insurer, partner, tech, coverage, country, launched, summary, trigger_note, limits,
                 origin, json.dumps(src, ensure_ascii=False)))
            pid, created = cur.lastrowid, True
        else:
            o = _row(old)
            merged = o["sources"] + [s for s in src if s not in o["sources"]]
            fill = {k: v for k, v in dict(partner=partner, country=country, launched=launched, summary=summary,
                                          trigger_note=trigger_note, limits=limits).items() if v and not o.get(k)}
            sets = ", ".join(f"{k} = ?" for k in fill)
            conn.execute(f"UPDATE ins_tech_products SET {sets + ', ' if sets else ''}sources = ?, last_seen = ? WHERE id = ?",
                         (*fill.values(), json.dumps(merged[:30], ensure_ascii=False), _now(), o["id"]))
            pid, created = o["id"], False
    return get_product(pid), created


def get_product(pid: int) -> Optional[dict]:
    with _conn() as conn:
        r = conn.execute("SELECT * FROM ins_tech_products WHERE id = ?", (pid,)).fetchone()
        if r is None:
            return None
        p = _row(r)
        p["articles"] = [dict(a) for a in conn.execute(
            "SELECT id, url, title, published, publisher FROM ins_tech_articles WHERE product_id = ? "
            "ORDER BY COALESCE(published, collected_at) DESC LIMIT 20", (pid,))]
    return p


def list_products(tech: Optional[str] = None, status: Optional[str] = None, keyword: Optional[str] = None,
                  limit: int = 300) -> list[dict]:
    q, args = "SELECT p.*, (SELECT COUNT(*) FROM ins_tech_articles a WHERE a.product_id = p.id) AS n_articles " \
              "FROM ins_tech_products p WHERE 1=1", []
    if tech:
        q += " AND p.tech = ?"
        args.append(tech)
    if status:
        q += " AND p.status = ?"
        args.append(status)
    if keyword:
        q += " AND (p.name LIKE ? OR p.insurer LIKE ? OR p.partner LIKE ? OR p.summary LIKE ? OR p.country LIKE ?)"
        args += [f"%{keyword}%"] * 5
    q += " ORDER BY COALESCE(p.launched, '') DESC, p.last_seen DESC LIMIT ?"
    args.append(int(limit))
    with _conn() as conn:
        return [_row(r) for r in conn.execute(q, args)]


def counts() -> dict:
    with _conn() as conn:
        by_tech = {r[0]: r[1] for r in conn.execute("SELECT tech, COUNT(*) FROM ins_tech_products GROUP BY tech")}
        by_status = {r[0]: r[1] for r in conn.execute("SELECT status, COUNT(*) FROM ins_tech_products GROUP BY status")}
        arts = {r[0]: r[1] for r in conn.execute("SELECT llm_state, COUNT(*) FROM ins_tech_articles GROUP BY llm_state")}
    return {"tech": by_tech, "status": by_status, "articles": arts}


def set_status(pid: int, status: str, memo: Optional[str] = None) -> dict:
    """화면 버튼(병철)에서만 부른다. MCP 도구는 만들지 않는다."""
    if status not in STATUS:
        raise RadarRuleError(f"상태는 {STATUS} 중 하나")
    with _conn() as conn:
        n = conn.execute("UPDATE ins_tech_products SET status = ?, status_memo = ? WHERE id = ?",
                         (status, (memo or "").strip() or None, pid)).rowcount
    if not n:
        raise RadarRuleError(f"id={pid} 상품이 없습니다")
    return get_product(pid)


def seed_if_empty(items: list[dict]) -> int:
    """표가 비었을 때만 config 의 seed 를 넣는다(처음 한 번). 넣은 개수."""
    with _conn() as conn:
        if conn.execute("SELECT COUNT(*) FROM ins_tech_products").fetchone()[0]:
            return 0
    n = 0
    for it in items or []:
        try:
            upsert_product(**{k: (it.get(k) or None) for k in ("name", "insurer", "partner", "country", "launched", "summary",
                                                     "trigger_note", "limits")},
                           tech=it.get("tech") or "other", coverage=it.get("coverage") or "기타",
                           sources=it.get("sources") or [], origin="seed")
            n += 1
        except RadarRuleError:
            continue
    return n


# ---------------------------------------------------------------- v64.3 구조 해부

ANATOMY_KEYS = ("one_line", "frame", "who", "trigger", "parts", "exclusions", "limits", "basis", "pricing",
                "capacity", "distribution", "actuary", "unknown", "note", "sources")


def set_anatomy(pid: int, anatomy: dict, summary: Optional[str] = None) -> dict:
    """상품 하나의 구조 해부(JSON)를 저장. summary 를 주면 한 줄 요약도 고침(조사로 틀린 점을 바로잡을 때). 상태는 건드리지 않음."""
    if not isinstance(anatomy, dict) or not anatomy.get("one_line"):
        raise RadarRuleError("anatomy 는 dict 이고 one_line(한 줄 정체)이 있어야 합니다")
    bad = [k for k in anatomy if k not in ANATOMY_KEYS]
    if bad:
        raise RadarRuleError(f"모르는 칸: {bad} — 쓸 수 있는 칸 {ANATOMY_KEYS}")
    with _conn() as conn:
        args = [json.dumps(anatomy, ensure_ascii=False), _now(), pid]
        q = "UPDATE ins_tech_products SET anatomy = ?, last_seen = ?"
        if summary:
            q += ", summary = ?"
            args.insert(2, summary.strip()[:400])
        n = conn.execute(q + " WHERE id = ?", args).rowcount
    if not n:
        raise RadarRuleError(f"id={pid} 상품이 없습니다")
    return get_product(pid)


def set_overview(overview: dict) -> dict:
    """보험 탭 맨 위 '해부 틀·큰 그림' — {concepts:[{term, plain, why}], big_picture:[{title, body}], updated}."""
    if not isinstance(overview, dict) or not overview.get("concepts"):
        raise RadarRuleError("overview 에는 concepts 가 있어야 합니다")
    overview = {**overview, "updated": _now()}
    with _conn() as conn:
        conn.execute("INSERT OR REPLACE INTO ins_tech_meta (key, value) VALUES ('overview', ?)",
                     (json.dumps(overview, ensure_ascii=False),))
    return overview


def get_overview() -> Optional[dict]:
    with _conn() as conn:
        r = conn.execute("SELECT value FROM ins_tech_meta WHERE key = 'overview'").fetchone()
    try:
        return json.loads(r[0]) if r else None
    except ValueError:
        return None


PIPELINE_VERSION = 2   # 정리 규칙(프롬프트·합치기)을 바꾸면 올림 → 자동 수집 상품을 지우고 기사를 '대기'로 돌려 다시 정리


def reset_pipeline_if_old() -> bool:
    """v64.1: 처음 판(1)이 만든 겹친 상품·통신 요금제 같은 잘못 잡은 상품을 새 규칙으로 다시 정리하게 한다.
    병철이 상태를 바꾼(후보가 아닌) 상품과 seed·claude·byeong 상품은 건드리지 않는다."""
    with _conn() as conn:
        conn.execute("CREATE TABLE IF NOT EXISTS ins_tech_meta (key TEXT PRIMARY KEY, value TEXT)")
        r = conn.execute("SELECT value FROM ins_tech_meta WHERE key = 'pipeline_version'").fetchone()
        if r and int(r[0]) >= PIPELINE_VERSION:
            return False
        ids = [x[0] for x in conn.execute("SELECT id FROM ins_tech_products WHERE origin = 'pipeline' AND status = '후보'")]
        if ids:
            q = ",".join("?" * len(ids))
            conn.execute(f"UPDATE ins_tech_articles SET llm_state = '대기', product_id = NULL WHERE product_id IN ({q})", ids)
            conn.execute(f"DELETE FROM ins_tech_products WHERE id IN ({q})", ids)
        conn.execute("UPDATE ins_tech_articles SET llm_state = '대기' WHERE llm_state IN ('상품아님', '실패')")
        conn.execute("INSERT OR REPLACE INTO ins_tech_meta (key, value) VALUES ('pipeline_version', ?)", (str(PIPELINE_VERSION),))
    return True


# ---------------------------------------------------------------- 기사

def add_article(*, url: str, title: str, summary: Optional[str] = None, published: Optional[str] = None,
                publisher: Optional[str] = None, query: Optional[str] = None, lang: Optional[str] = None,
                tech: Optional[str] = None, launch_like: bool = False) -> Optional[int]:
    """새 기사면 id, 이미 있던 url 이면 None."""
    with _conn() as conn:
        cur = conn.execute(
            """INSERT OR IGNORE INTO ins_tech_articles (url, title, summary, published, publisher, query, lang, tech, launch_like)
               VALUES (?,?,?,?,?,?,?,?,?)""",
            (url, title[:300], (summary or "")[:600] or None, published, publisher, query, lang, tech, int(bool(launch_like))))
        return cur.lastrowid if cur.rowcount else None


def pending_articles(limit: int = 30) -> list[dict]:
    """LLM 이 정리할 기사 — 출시 낱말이 있는 것만, 최근 것부터."""
    with _conn() as conn:
        return [dict(r) for r in conn.execute(
            "SELECT * FROM ins_tech_articles WHERE llm_state = '대기' AND launch_like = 1 "
            "ORDER BY collected_at DESC LIMIT ?", (int(limit),))]


def mark_article(aid: int, state: str, product_id: Optional[int] = None) -> None:
    if state not in LLM_STATES:
        raise RadarRuleError(f"llm_state 는 {LLM_STATES} 중 하나")
    with _conn() as conn:
        conn.execute("UPDATE ins_tech_articles SET llm_state = ?, product_id = COALESCE(?, product_id) WHERE id = ?",
                     (state, product_id, aid))


def list_articles(state: Optional[str] = None, only_launch: bool = False, limit: int = 60) -> list[dict]:
    q, args = "SELECT * FROM ins_tech_articles WHERE 1=1", []
    if state:
        q += " AND llm_state = ?"
        args.append(state)
    if only_launch:
        q += " AND launch_like = 1"
    q += " ORDER BY COALESCE(published, collected_at) DESC LIMIT ?"
    args.append(int(limit))
    with _conn() as conn:
        return [dict(r) for r in conn.execute(q, args)]


def meta() -> dict[str, Any]:
    return {"techs": [{"key": k, "label": v} for k, v in TECHS], "coverages": list(COVERAGES),
            "status": list(STATUS), "llm_states": list(LLM_STATES)}
