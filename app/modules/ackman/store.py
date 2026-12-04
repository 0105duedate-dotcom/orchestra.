"""에크먼 모듈 저장소 (v65).

표
  ackman_corpus   : 에크먼의 서한·발표 덱·인터뷰·기사 속 발언·반성 사례 한 줄씩. dedup_key 로 같은 자료를 두 번 넣지 않는다.
  ackman_corpus_fts: 전문 검색(FTS5). 한국어 조사가 붙어도 찾히도록 trigram 토크나이저를 먼저 쓰고, 안 되면 unicode61,
                     그것도 안 되면(FTS5 가 없는 파이썬) LIKE 검색으로 물러난다.
  ackman_13f      : 분기별 13F 보유(수량·비중·신규/증액/감액/전량 매도)와 13D 공시 한 줄씩.
  ackman_seen     : 이미 본 유튜브 영상·기사 주소·파일 (중복 막기 + 처리 대기열).
  ackman_meta     : 마지막 실행 시각 같은 작은 값.
  ackman_analyses : 에크먼 렌즈 분석 결과 (티커별, 최신이 위).
모든 표는 CREATE TABLE IF NOT EXISTS — 기존 데이터는 그대로 둔다.
"""
from __future__ import annotations

import hashlib
import json
import re
import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from app.core.db import ROOT_DIR, get_conn

SOURCE_TYPES = ("letter", "deck", "interview", "news_quote", "post_mortem")
CATEGORIES = ("macro", "company", "valuation", "governance", "post_mortem")
OUTCOMES = ("win", "loss", "ongoing", "na")
CHANGES = ("new", "increase", "decrease", "exit", "same", "13d", "13d_amend")
SEED_PATH = ROOT_DIR / "config" / "ackman_seed.json"
TS = "%Y-%m-%d %H:%M:%S"


def _in(values: tuple) -> str:
    return ", ".join(f"'{v}'" for v in values)


SCHEMA = f"""
CREATE TABLE IF NOT EXISTS ackman_corpus (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_type TEXT NOT NULL CHECK (source_type IN ({_in(SOURCE_TYPES)})),
    published_at TEXT,
    title TEXT NOT NULL,
    ticker_list TEXT NOT NULL DEFAULT '[]',
    category TEXT NOT NULL DEFAULT 'company' CHECK (category IN ({_in(CATEGORIES)})),
    outcome TEXT NOT NULL DEFAULT 'na' CHECK (outcome IN ({_in(OUTCOMES)})),
    summary TEXT NOT NULL DEFAULT '',
    key_quotes TEXT NOT NULL DEFAULT '[]',
    source_url_or_path TEXT,
    origin TEXT,
    dedup_key TEXT UNIQUE,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ackman_corpus_pub ON ackman_corpus(published_at);
CREATE TABLE IF NOT EXISTS ackman_13f (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    filing_type TEXT NOT NULL,
    accession TEXT NOT NULL,
    filed_at TEXT,
    period TEXT,
    issuer TEXT,
    title_of_class TEXT,
    cusip TEXT,
    ticker TEXT,
    shares REAL,
    value_usd REAL,
    weight REAL,
    put_call TEXT NOT NULL DEFAULT '',
    change TEXT CHECK (change IS NULL OR change IN ({_in(CHANGES)})),
    shares_prev REAL,
    change_pct REAL,
    percent_of_class REAL,
    source_url TEXT,
    collected_at TEXT NOT NULL,
    UNIQUE (accession, cusip, put_call)
);
CREATE INDEX IF NOT EXISTS ackman_13f_ticker ON ackman_13f(ticker, period);
CREATE INDEX IF NOT EXISTS ackman_13f_period ON ackman_13f(filing_type, period);
CREATE TABLE IF NOT EXISTS ackman_seen (
    key TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'done',
    info TEXT,
    tries INTEGER NOT NULL DEFAULT 0,
    error TEXT,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ackman_seen_status ON ackman_seen(kind, status);
CREATE TABLE IF NOT EXISTS ackman_meta (k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE IF NOT EXISTS ackman_analyses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ticker TEXT NOT NULL,
    created_at TEXT NOT NULL,
    model TEXT,
    usd REAL,
    verdict TEXT,
    result TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ackman_analyses_ticker ON ackman_analyses(ticker, id);
"""

_FTS_COLS = "title, summary, key_quotes, ticker_list"
_TRIGGERS = f"""
CREATE TRIGGER IF NOT EXISTS ackman_corpus_ai AFTER INSERT ON ackman_corpus BEGIN
  INSERT INTO ackman_corpus_fts(rowid, {_FTS_COLS}) VALUES (new.id, new.title, new.summary, new.key_quotes, new.ticker_list);
END;
CREATE TRIGGER IF NOT EXISTS ackman_corpus_ad AFTER DELETE ON ackman_corpus BEGIN
  INSERT INTO ackman_corpus_fts(ackman_corpus_fts, rowid, {_FTS_COLS}) VALUES ('delete', old.id, old.title, old.summary, old.key_quotes, old.ticker_list);
END;
CREATE TRIGGER IF NOT EXISTS ackman_corpus_au AFTER UPDATE ON ackman_corpus BEGIN
  INSERT INTO ackman_corpus_fts(ackman_corpus_fts, rowid, {_FTS_COLS}) VALUES ('delete', old.id, old.title, old.summary, old.key_quotes, old.ticker_list);
  INSERT INTO ackman_corpus_fts(rowid, {_FTS_COLS}) VALUES (new.id, new.title, new.summary, new.key_quotes, new.ticker_list);
END;
"""

_READY: dict[str, Any] = {}       # DB 파일 경로 → fts 종류 ('trigram' | 'unicode61' | None)
_LOCK = threading.Lock()


def now() -> str:
    return datetime.now().strftime(TS)


SECTIONS = ("philosophy", "portfolio_review", "company", "macro", "risk", "governance", "post_mortem", "other")
# v67 칸 더하기 (기존 줄은 NULL 그대로) — section: 서한·보고서 안의 어느 꼭지인지 · segments: 인터뷰·기사에서 남긴/버린 세그먼트 기록(JSON)
_ADD_COLS = (("section", "TEXT"), ("segments", "TEXT"))


def _setup(conn) -> Optional[str]:
    with conn:
        conn.executescript(SCHEMA)
        have_cols = {r[1] for r in conn.execute("PRAGMA table_info(ackman_corpus)").fetchall()}
        for col, typ in _ADD_COLS:
            if col not in have_cols:
                conn.execute(f"ALTER TABLE ackman_corpus ADD COLUMN {col} {typ}")
    fts = None
    have = conn.execute("SELECT sql FROM sqlite_master WHERE name = 'ackman_corpus_fts'").fetchone()
    if have:
        fts = "trigram" if "trigram" in (have[0] or "") else "unicode61"
    else:
        for tok in ("trigram", "unicode61"):
            try:
                with conn:
                    conn.execute(f"CREATE VIRTUAL TABLE ackman_corpus_fts USING fts5({_FTS_COLS}, "
                                 f"content='ackman_corpus', content_rowid='id', tokenize='{tok}')")
                fts = tok
                break
            except Exception:   # noqa: BLE001 — 이 토크나이저(또는 FTS5 자체)가 없는 SQLite
                continue
        if fts:
            with conn:
                conn.execute("INSERT INTO ackman_corpus_fts(ackman_corpus_fts) VALUES ('rebuild')")
    if fts:
        with conn:
            conn.executescript(_TRIGGERS)
    return fts


def conn():
    """연결 하나 (처음이면 표·검색 색인을 만든다)."""
    c = get_conn()
    from app.core import db
    k = str(db.DB_PATH)
    if k not in _READY:
        with _LOCK:
            if k not in _READY:
                _READY[k] = _setup(c)
    return c


def fts_kind() -> Optional[str]:
    c = conn()
    c.close()
    from app.core import db
    return _READY.get(str(db.DB_PATH))


def q(sql: str, params=()) -> list[dict]:
    c = conn()
    try:
        return [dict(r) for r in c.execute(sql, params).fetchall()]
    finally:
        c.close()


def x(sql: str, params=()) -> int:
    c = conn()
    try:
        with c:
            cur = c.execute(sql, params)
            return cur.lastrowid or cur.rowcount
    finally:
        c.close()


def meta_get(k: str, default: Any = None) -> Any:
    r = q("SELECT v FROM ackman_meta WHERE k = ?", (k,))
    if not r:
        return default
    try:
        return json.loads(r[0]["v"])
    except (TypeError, ValueError):
        return r[0]["v"]


def meta_set(k: str, v: Any) -> None:
    x("INSERT INTO ackman_meta (k, v) VALUES (?, ?) ON CONFLICT(k) DO UPDATE SET v = excluded.v", (k, json.dumps(v, ensure_ascii=False)))


# ---------------------------------------------------------------- 코퍼스
def norm_tickers(v: Any) -> list[str]:
    if isinstance(v, str):
        try:
            v = json.loads(v)
        except ValueError:
            v = re.split(r"[,\s/]+", v)
    out: list[str] = []
    for t in v or []:
        t = str(t or "").strip().upper().lstrip("$")
        if re.fullmatch(r"[A-Z0-9][A-Z0-9.\-]{0,9}", t) and t not in out:
            out.append(t)
    return out[:20]


def _quotes(v: Any) -> list[str]:
    if isinstance(v, str):
        try:
            v = json.loads(v)
        except ValueError:
            v = [v]
    return [str(s).strip()[:500] for s in (v or []) if str(s or "").strip()][:12]


def make_key(*parts: Any) -> str:
    raw = "|".join(str(p or "").strip().lower() for p in parts)
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()


def corpus_row(r: dict) -> dict:
    d = dict(r)
    for k in ("ticker_list", "key_quotes"):
        try:
            d[k] = json.loads(d.get(k) or "[]")
        except ValueError:
            d[k] = []
    if d.get("segments"):
        try:
            d["segments"] = json.loads(d["segments"])
        except (TypeError, ValueError):
            d["segments"] = None
    return d


def add_entry(title: str, source_type: str, *, summary: str = "", published_at: Optional[str] = None, tickers: Any = None,
              category: str = "company", outcome: str = "na", key_quotes: Any = None, source_url_or_path: Optional[str] = None,
              origin: str = "manual", dedup_key: Optional[str] = None, section: Optional[str] = None,
              segments: Any = None) -> dict:
    """코퍼스에 한 줄. 같은 dedup_key(기본: 출처 주소 + 제목)가 있으면 넣지 않고 그 줄을 돌려줌 → {"id", "created"}.
    v67: section(서한 안의 꼭지 — SECTIONS) · segments(인터뷰·기사에서 남긴/버린 세그먼트 기록, JSON) 는 있으면 함께."""
    title = (title or "").strip()[:300]
    if not title:
        raise ValueError("제목이 비었습니다")
    st = source_type if source_type in SOURCE_TYPES else "news_quote"
    cat = category if category in CATEGORIES else "company"
    out = outcome if outcome in OUTCOMES else "na"
    key = dedup_key or make_key(source_url_or_path or "", title)
    have = q("SELECT id FROM ackman_corpus WHERE dedup_key = ?", (key,))
    if have:
        return {"id": have[0]["id"], "created": False}
    nid = x("INSERT INTO ackman_corpus (source_type, published_at, title, ticker_list, category, outcome, summary, key_quotes,"
            " source_url_or_path, origin, dedup_key, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (st, (published_at or None) and str(published_at)[:19], title, json.dumps(norm_tickers(tickers)), cat, out,
             (summary or "").strip()[:6000], json.dumps(_quotes(key_quotes), ensure_ascii=False),
             (source_url_or_path or None) and str(source_url_or_path)[:600], origin, key, now()))
    sec_v = section if section in SECTIONS else None
    if sec_v or segments is not None:
        x("UPDATE ackman_corpus SET section = ?, segments = ? WHERE id = ?",
          (sec_v, None if segments is None else json.dumps(segments, ensure_ascii=False)[:20000], nid))
    return {"id": nid, "created": True}


def get_entry(cid: int) -> Optional[dict]:
    r = q("SELECT * FROM ackman_corpus WHERE id = ?", (cid,))
    return corpus_row(r[0]) if r else None


def seed(path: Optional[Path] = None) -> dict:
    """config/ackman_seed.json 의 대표 성공·실패 사례를 한 번만 넣는다 (dedup_key = seed:<key>)."""
    p = path or SEED_PATH
    try:
        data = json.loads(Path(p).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        return {"made": 0, "error": f"시드 파일을 읽지 못함: {e}"}
    made = 0
    for e in data.get("entries") or []:
        if not isinstance(e, dict) or not e.get("key") or not e.get("title"):
            continue
        r = add_entry(e["title"], e.get("source_type") or "post_mortem", summary=e.get("summary") or "",
                      published_at=e.get("published_at"), tickers=e.get("ticker_list"), category=e.get("category") or "company",
                      outcome=e.get("outcome") or "na", key_quotes=e.get("key_quotes"),
                      source_url_or_path=e.get("source_url_or_path"), origin="seed", dedup_key=f"seed:{e['key']}")
        made += int(r["created"])
    return {"made": made, "total": len(data.get("entries") or [])}


def _fts_query(terms: list[str], kind: str) -> str:
    ok = [t for t in terms if len(t) >= (3 if kind == "trigram" else 1)]
    return " OR ".join('"' + t.replace('"', '""') + '"' for t in ok)


def search(query: str = "", *, ticker: Optional[str] = None, category: Optional[str] = None, outcome: Optional[str] = None,
           limit: int = 10) -> list[dict]:
    """전문 검색 + 티커·분류·결과 거르기. 검색어가 비면 최신순. 결과마다 match(어떻게 찾았나)."""
    limit = max(1, min(int(limit or 10), 100))
    where, params = [], []
    if ticker:
        where.append("c.ticker_list LIKE ?")
        params.append(f'%"{ticker.strip().upper()}"%')
    if category in CATEGORIES:
        where.append("c.category = ?")
        params.append(category)
    if outcome in OUTCOMES:
        where.append("c.outcome = ?")
        params.append(outcome)
    terms = _terms(query)
    found: dict[int, dict] = {}
    kind = fts_kind()
    if terms and kind:
        expr = _fts_query(terms, kind)
        if expr:
            sql = ("SELECT c.*, bm25(ackman_corpus_fts) AS score FROM ackman_corpus_fts JOIN ackman_corpus c ON c.id = ackman_corpus_fts.rowid"
                   " WHERE ackman_corpus_fts MATCH ?" + "".join(f" AND {w}" for w in where) + " ORDER BY score LIMIT ?")
            try:
                for r in q(sql, [expr, *params, limit]):
                    found.setdefault(r["id"], {**corpus_row(r), "match": "fts"})
            except Exception:   # noqa: BLE001 — 검색식이 이상하면 아래 LIKE 로
                pass
    if terms and len(found) < limit:   # 짧은 말(2글자 한국어·티커)·FTS 가 없는 경우 — LIKE
        like = ["(c.title LIKE ? OR c.summary LIKE ? OR c.key_quotes LIKE ? OR c.ticker_list LIKE ?)"] * len(terms)
        sql = ("SELECT c.* FROM ackman_corpus c WHERE (" + " OR ".join(like) + ")" + "".join(f" AND {w}" for w in where)
               + " ORDER BY COALESCE(c.published_at, c.created_at) DESC LIMIT ?")
        for r in q(sql, _like_params(terms, params, limit)):
            if r["id"] not in found:
                found[r["id"]] = {**corpus_row(r), "match": "like"}
            if len(found) >= limit:
                break
    if not terms:
        sql = "SELECT c.* FROM ackman_corpus c" + (" WHERE " + " AND ".join(where) if where else "") + \
              " ORDER BY COALESCE(c.published_at, c.created_at) DESC LIMIT ?"
        for r in q(sql, [*params, limit]):
            found[r["id"]] = {**corpus_row(r), "match": "recent"}
    return list(found.values())[:limit]


_PARTICLE = re.compile(r"(에서|에게|으로|부터|까지|처럼|보다|이다|하는|했던|한|은|는|이|가|을|를|의|도|와|과|로|에)$")


def _terms(query: str) -> list[str]:
    """검색어 → 낱말 (한국어 조사를 뗀 꼴도 함께 — '밸리언트에서' → '밸리언트')."""
    out: list[str] = []
    for t in re.split(r"[\s,;|]+", (query or "").strip()):
        if not t:
            continue
        for v in (t, _PARTICLE.sub("", t) if re.search(r"[가-힣]", t) and len(t) > 2 else t):
            if v and v not in out:
                out.append(v)
    return out[:16]


def _like_params(terms: list[str], where_params: list, limit: int) -> list:
    ps: list = []
    for t in terms:
        ps += [f"%{t}%"] * 3 + [f'%"{t.upper()}"%']
    return ps + where_params + [limit]


def corpus_stats() -> dict:
    rows = q("SELECT source_type, category, outcome, COUNT(*) n FROM ackman_corpus GROUP BY source_type, category, outcome")
    out: dict = {"total": 0, "by_source": {}, "by_category": {}, "by_outcome": {}, "fts": fts_kind()}
    for r in rows:
        out["total"] += r["n"]
        for k, f in (("by_source", "source_type"), ("by_category", "category"), ("by_outcome", "outcome")):
            out[k][r[f]] = out[k].get(r[f], 0) + r["n"]
    return out


# ---------------------------------------------------------------- 13F · 13D
def holdings(ticker: Optional[str] = None, period: Optional[str] = None, filing_type: str = "13F-HR", limit: int = 60) -> list[dict]:
    if ticker:
        return q("SELECT * FROM ackman_13f WHERE ticker = ? ORDER BY COALESCE(period, filed_at) DESC, filing_type LIMIT ?",
                 (ticker.strip().upper(), limit))
    if not period:
        r = q("SELECT MAX(period) p FROM ackman_13f WHERE filing_type LIKE '13F%'")
        period = r[0]["p"] if r else None
    if filing_type.startswith("13F"):
        return q("SELECT * FROM ackman_13f WHERE filing_type LIKE '13F%' AND period = ? ORDER BY COALESCE(weight, 0) DESC LIMIT ?",
                 (period, limit))
    return q("SELECT * FROM ackman_13f WHERE filing_type NOT LIKE '13F%' ORDER BY filed_at DESC LIMIT ?", (limit,))


def periods() -> list[str]:
    return [r["period"] for r in q("SELECT DISTINCT period FROM ackman_13f WHERE filing_type LIKE '13F%' AND period IS NOT NULL ORDER BY period DESC")]


def have_accession(acc: str) -> bool:
    return bool(q("SELECT 1 FROM ackman_13f WHERE accession = ? LIMIT 1", (acc,)))


# ---------------------------------------------------------------- 본 것 · 대기열
def seen(key: str) -> Optional[dict]:
    r = q("SELECT * FROM ackman_seen WHERE key = ?", (key,))
    if not r:
        return None
    d = dict(r[0])
    try:
        d["info"] = json.loads(d.get("info") or "{}")
    except ValueError:
        d["info"] = {}
    return d


def mark(key: str, kind: str, status: str, info: Any = None, error: Optional[str] = None, bump: bool = False) -> None:
    x("INSERT INTO ackman_seen (key, kind, status, info, tries, error, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)"
      " ON CONFLICT(key) DO UPDATE SET status = excluded.status, info = COALESCE(excluded.info, ackman_seen.info),"
      " tries = ackman_seen.tries + ?, error = excluded.error, updated_at = excluded.updated_at",
      (key, kind, status, None if info is None else json.dumps(info, ensure_ascii=False), int(bump), (error or None) and error[:500],
       now(), int(bump)))


def queued(kind: str, limit: int = 10) -> list[dict]:
    rows = q("SELECT * FROM ackman_seen WHERE kind = ? AND status = 'queued' ORDER BY updated_at LIMIT ?", (kind, limit))
    for d in rows:
        try:
            d["info"] = json.loads(d.get("info") or "{}")
        except ValueError:
            d["info"] = {}
    return rows


def seen_counts() -> dict:
    out: dict = {}
    for r in q("SELECT kind, status, COUNT(*) n FROM ackman_seen GROUP BY kind, status"):
        out.setdefault(r["kind"], {})[r["status"]] = r["n"]
    return out


# ---------------------------------------------------------------- 분석 결과
def save_analysis(ticker: str, result: dict, model: Optional[str], usd: Optional[float]) -> int:
    return x("INSERT INTO ackman_analyses (ticker, created_at, model, usd, verdict, result) VALUES (?, ?, ?, ?, ?, ?)",
             (ticker.upper(), now(), model, usd, result.get("verdict"), json.dumps(result, ensure_ascii=False)))


def latest_analysis(ticker: str) -> Optional[dict]:
    r = q("SELECT * FROM ackman_analyses WHERE ticker = ? ORDER BY id DESC LIMIT 1", (ticker.strip().upper(),))
    if not r:
        return None
    d = dict(r[0])
    d["result"] = json.loads(d["result"])
    return d


def analyses(limit: int = 30) -> list[dict]:
    return q("SELECT id, ticker, created_at, model, usd, verdict FROM ackman_analyses ORDER BY id DESC LIMIT ?", (limit,))
