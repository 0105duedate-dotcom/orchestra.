"""근거 카드 저장소 · 헬스 로그 · 다시 돌릴 일 줄 (v59 Step 1).

- evidence_cards: 유튜브·IB 리포트·장표·뉴스에서 나온 주장 하나 = 카드 하나. dedup_key 로 같은 출처·주장은 한 번만.
- health_log: 수집기가 돌 때마다 성공·경고·오류·폐기 원인을 남긴다 (한 소스가 실패해도 전체는 계속).
- retry_queue: 실패한 일을 지수 백오프로 다시 돌린다. MAX_ATTEMPTS 번 넘게 실패하면 dead.

표는 CREATE TABLE IF NOT EXISTS 로 만들어 기존 데이터를 그대로 둔다. 저장은 app/core/db.get_conn() 만 쓴다.
"""
import hashlib
import json
import re
from datetime import datetime, timedelta
from typing import Any, Optional

from app.core import db

SOURCE_TYPES = ("youtube", "ib_report", "ib_public", "news_quote", "chart", "manual",
                "telegram_channel",   # v75: 공개 금융 텔레그램 채널 (evidence/tg_channels.py)
                "link_drop",          # v77: 넣은 기사·원문 링크 (evidence/link_drop.py) — 옛 표는 _migrate_source_types 가 데이터 그대로 옮김
                "muse_link")          # v78: 뮤즈 채널 기사 링크 (muse/links.py) — 같은 방식으로 옮김
STANCES = ("bull", "bear", "neutral", "mixed")
LEVELS = ("info", "warn", "error", "discard")
RETRY_STATUS = ("pending", "done", "dead")

MAX_ATTEMPTS = 5            # 이만큼 실패하면 dead
BACKOFF_BASE_SEC = 60       # 1분 → 2분 → 4분 → 8분 …
BACKOFF_MAX_SEC = 6 * 3600  # 아무리 길어도 6시간
EXCERPT_MAX = 500           # raw_excerpt 는 짧은 발췌만

TS = "%Y-%m-%d %H:%M:%S"


def _in(values: tuple) -> str:
    return ", ".join(f"'{v}'" for v in values)


def _cards_ddl(name: str = "evidence_cards") -> str:
    return f"""
CREATE TABLE IF NOT EXISTS {name} (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    ticker_list        TEXT NOT NULL DEFAULT '[]',          -- JSON 배열 ["NVDA","AMD"]
    source_type        TEXT NOT NULL CHECK (source_type IN ({_in(SOURCE_TYPES)})),
    source_name        TEXT,                                -- 채널·증권사·매체 이름
    published_at       TEXT,                                -- 원문이 나온 때
    collected_at       TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    claim              TEXT NOT NULL CHECK (length(trim(claim)) > 0),  -- 한 문장 주장
    metrics            TEXT NOT NULL DEFAULT '{{}}',        -- JSON 숫자·목표가·배수 등
    stance             TEXT NOT NULL DEFAULT 'neutral' CHECK (stance IN ({_in(STANCES)})),
    source_url_or_path TEXT,
    confidence         REAL CHECK (confidence IS NULL OR (confidence >= 0 AND confidence <= 1)),
    dedup_key          TEXT NOT NULL UNIQUE,
    raw_excerpt        TEXT
);
"""


SCHEMA = _cards_ddl() + f"""
CREATE INDEX IF NOT EXISTS evidence_cards_src ON evidence_cards(source_type, collected_at);
CREATE TABLE IF NOT EXISTS evidence_card_tickers (           -- 티커별 조회용 (JSON 을 LIKE 로 뒤지지 않게)
    card_id INTEGER NOT NULL REFERENCES evidence_cards(id) ON DELETE CASCADE,
    ticker  TEXT NOT NULL,
    PRIMARY KEY (ticker, card_id)
);
CREATE TABLE IF NOT EXISTS health_log (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    at      TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    source  TEXT NOT NULL,                                  -- 어느 수집기
    run_id  TEXT,
    level   TEXT NOT NULL CHECK (level IN ({_in(LEVELS)})),
    reason  TEXT,                                           -- 오류·폐기 원인
    detail  TEXT                                            -- JSON
);
CREATE INDEX IF NOT EXISTS health_log_at ON health_log(at, source);
CREATE TABLE IF NOT EXISTS retry_queue (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    source     TEXT NOT NULL,
    job        TEXT NOT NULL,                               -- JSON 다시 돌릴 때 필요한 인자
    attempts   INTEGER NOT NULL DEFAULT 0,
    next_at    TEXT NOT NULL,
    last_error TEXT,
    status     TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ({_in(RETRY_STATUS)})),
    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);
CREATE INDEX IF NOT EXISTS retry_queue_due ON retry_queue(status, next_at);
"""

_READY: set[str] = set()  # 표를 만든 DB 파일 (테스트에서 DB 를 바꿔도 다시 만들게 경로별로)


def _conn():
    path = str(db.DB_PATH)
    conn = db.get_conn()
    if path not in _READY:
        conn.executescript(SCHEMA)
        _migrate_source_types(conn)
        _READY.add(path)
    return conn


_CARD_COLS = ("id, ticker_list, source_type, source_name, published_at, collected_at, claim, metrics, stance, "
              "source_url_or_path, confidence, dedup_key, raw_excerpt")


def _migrate_source_types(conn) -> bool:
    """v75: 옛 표의 source_type CHECK 에 새 종류(telegram_channel)가 없으면 표를 다시 만든다 (데이터는 그대로 옮김).
    SQLite 는 CHECK 를 고칠 수 없어 새 표 → 그대로 복사 → 개수 확인 → 옛 표 자리에 바꿔 넣기 (db._migrate_to_2 와 같은 방식).
    외래 키를 잠시 꺼서 evidence_card_tickers 가 지워지지 않게 한다. 개수가 다르면 되돌림."""
    row = conn.execute("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'evidence_cards'").fetchone()
    if not row or all(f"'{t}'" in (row[0] or "") for t in SOURCE_TYPES):
        return False
    conn.commit()
    conn.execute("PRAGMA foreign_keys = OFF")
    try:
        conn.execute("BEGIN")
        try:
            n = conn.execute("SELECT COUNT(*) FROM evidence_cards").fetchone()[0]
            conn.execute("DROP TABLE IF EXISTS evidence_cards_v75")
            conn.execute(_cards_ddl("evidence_cards_v75"))
            conn.execute(f"INSERT INTO evidence_cards_v75 ({_CARD_COLS}) SELECT {_CARD_COLS} FROM evidence_cards")
            if conn.execute("SELECT COUNT(*) FROM evidence_cards_v75").fetchone()[0] != n:
                raise RuntimeError("근거 카드 옮기기 개수가 맞지 않음")
            conn.execute("DROP TABLE evidence_cards")
            conn.execute("ALTER TABLE evidence_cards_v75 RENAME TO evidence_cards")
            conn.execute("CREATE INDEX IF NOT EXISTS evidence_cards_src ON evidence_cards(source_type, collected_at)")
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
    finally:
        conn.execute("PRAGMA foreign_keys = ON")
    return True


def _now() -> str:
    return datetime.now().strftime(TS)


def _ts(v: Optional[datetime | str]) -> str:
    if v is None:
        return _now()
    return v.strftime(TS) if isinstance(v, datetime) else str(v)


def _dumps(v: Any) -> str:
    return json.dumps(v, ensure_ascii=False, sort_keys=True, default=str)


def _norm_tickers(tickers) -> list[str]:
    if isinstance(tickers, str):
        tickers = [tickers]
    out: list[str] = []
    for t in tickers or []:
        t = str(t).strip().upper()
        if t and t not in out:
            out.append(t)
    return out


def make_dedup_key(source_type: str, source_name: Optional[str], source_url_or_path: Optional[str], claim: str) -> str:
    """같은 출처·같은 주장이면 같은 열쇠. 공백·대소문자 차이는 무시한다."""
    norm = re.sub(r"\s+", " ", claim or "").strip().lower()
    base = "|".join([source_type, (source_name or "").strip().lower(), (source_url_or_path or "").strip(), norm])
    return hashlib.sha1(base.encode("utf-8")).hexdigest()


def _card(row) -> dict:
    d = dict(row)
    for k, empty in (("ticker_list", []), ("metrics", {})):
        try:
            d[k] = json.loads(d[k]) if d[k] else empty
        except (TypeError, ValueError):
            d[k] = empty
    return d


# ---------------------------------------------------------------- 근거 카드

def add_card(claim: str, source_type: str, tickers=None, source_name: Optional[str] = None,
             published_at: Optional[str] = None, metrics: Optional[dict] = None, stance: str = "neutral",
             source_url_or_path: Optional[str] = None, confidence: Optional[float] = None,
             raw_excerpt: Optional[str] = None, dedup_key: Optional[str] = None) -> dict:
    """카드 하나를 넣는다. 이미 같은 dedup_key 가 있으면 넣지 않고 기존 id 를 돌려준다.

    돌려줌: {"id": int, "created": bool}
    """
    claim = (claim or "").strip()
    if not claim:
        raise ValueError("claim 이 비었습니다")
    if source_type not in SOURCE_TYPES:
        raise ValueError(f"source_type 은 {SOURCE_TYPES} 중 하나")
    if stance not in STANCES:
        raise ValueError(f"stance 는 {STANCES} 중 하나")
    if confidence is not None:
        confidence = max(0.0, min(1.0, float(confidence)))
    tick = _norm_tickers(tickers)
    key = dedup_key or make_dedup_key(source_type, source_name, source_url_or_path, claim)
    if raw_excerpt and len(raw_excerpt) > EXCERPT_MAX:
        raw_excerpt = raw_excerpt[:EXCERPT_MAX] + "…"
    conn = _conn()
    try:
        with conn:
            row = conn.execute("SELECT id FROM evidence_cards WHERE dedup_key = ?", (key,)).fetchone()
            if row:
                return {"id": row["id"], "created": False}
            cur = conn.execute(
                "INSERT INTO evidence_cards (ticker_list, source_type, source_name, published_at, collected_at,"
                " claim, metrics, stance, source_url_or_path, confidence, dedup_key, raw_excerpt)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (_dumps(tick), source_type, source_name, published_at, _now(), claim, _dumps(metrics or {}),
                 stance, source_url_or_path, confidence, key, raw_excerpt))
            cid = cur.lastrowid
            conn.executemany("INSERT OR IGNORE INTO evidence_card_tickers (card_id, ticker) VALUES (?, ?)",
                             [(cid, t) for t in tick])
            return {"id": cid, "created": True}
    finally:
        conn.close()


def cards_by_ticker(ticker: str, since: Optional[str] = None, limit: int = 50) -> list[dict]:
    """그 티커가 들어간 카드, 새것부터. since 는 'YYYY-MM-DD' 또는 시각 (collected_at 기준)."""
    sql = ("SELECT c.* FROM evidence_cards c JOIN evidence_card_tickers t ON t.card_id = c.id"
           " WHERE t.ticker = ?")
    params: list = [str(ticker).strip().upper()]
    if since:
        sql += " AND c.collected_at >= ?"
        params.append(since)
    sql += " ORDER BY c.collected_at DESC, c.id DESC LIMIT ?"
    params.append(max(1, int(limit)))
    conn = _conn()
    try:
        return [_card(r) for r in conn.execute(sql, params)]
    finally:
        conn.close()


def stance_counts(cards: list[dict]) -> dict:
    out = {s: 0 for s in STANCES}
    for c in cards:
        out[c.get("stance") if c.get("stance") in out else "neutral"] += 1
    return out


def evidence_for(ticker: str, limit: int = 40) -> dict:
    """(v59 Step 5) 화면 참고 자료용 — 그 종목 카드를 입장으로 나눔. long = bull · short = bear · other = neutral·mixed.
    카드는 자료일 뿐 결정이 아니다. 읽기가 실패해도 예외를 던지지 않고 빈 묶음 (기업 분석·보고서·대결 화면이 멈추지 않게)."""
    t = str(ticker or "").strip().upper()
    out = {"ticker": t, "total": 0, "counts": {s: 0 for s in STANCES}, "long": [], "short": [], "other": []}
    if not t:
        return out
    try:
        cards = cards_by_ticker(t, limit=limit)
    except Exception as e:   # noqa: BLE001
        out["error"] = f"{type(e).__name__}: {str(e)[:200]}"
        return out
    for c in cards:
        out["long" if c["stance"] == "bull" else "short" if c["stance"] == "bear" else "other"].append(c)
    out["total"] = len(cards)
    out["counts"] = stance_counts(cards)
    return out


def recent_cards(source_type: Optional[str] = None, limit: int = 50) -> list[dict]:
    sql, params = "SELECT * FROM evidence_cards", []
    if source_type:
        sql += " WHERE source_type = ?"
        params.append(source_type)
    sql += " ORDER BY collected_at DESC, id DESC LIMIT ?"
    params.append(max(1, int(limit)))
    conn = _conn()
    try:
        return [_card(r) for r in conn.execute(sql, params)]
    finally:
        conn.close()


def card_stats() -> dict:
    """전체 개수 · 출처 종류별 · 관점별 · 많이 나온 티커."""
    conn = _conn()
    try:
        total = conn.execute("SELECT COUNT(*) FROM evidence_cards").fetchone()[0]
        by_source = {r[0]: r[1] for r in conn.execute(
            "SELECT source_type, COUNT(*) FROM evidence_cards GROUP BY source_type")}
        by_stance = {r[0]: r[1] for r in conn.execute(
            "SELECT stance, COUNT(*) FROM evidence_cards GROUP BY stance")}
        top = [{"ticker": r[0], "cards": r[1]} for r in conn.execute(
            "SELECT ticker, COUNT(*) n FROM evidence_card_tickers GROUP BY ticker ORDER BY n DESC, ticker LIMIT 20")]
        last = conn.execute("SELECT MAX(collected_at) FROM evidence_cards").fetchone()[0]
        return {"total": total, "by_source": by_source, "by_stance": by_stance, "top_tickers": top,
                "last_collected_at": last}
    finally:
        conn.close()


# ---------------------------------------------------------------- 헬스 로그

def log_health(source: str, level: str, reason: Optional[str] = None, detail: Any = None,
               run_id: Optional[str] = None) -> Optional[int]:
    """수집기 한 번의 결과를 남긴다. 로그 쓰기가 실패해도 부른 쪽을 멈추지 않는다 (None 돌려줌).

    detail 에 비밀값(키·토큰)을 넣지 말 것.
    """
    if level not in LEVELS:
        level = "warn"
    try:
        conn = _conn()
        try:
            with conn:
                cur = conn.execute(
                    "INSERT INTO health_log (at, source, run_id, level, reason, detail) VALUES (?, ?, ?, ?, ?, ?)",
                    (_now(), source, run_id, level, (reason or "")[:1000] or None,
                     None if detail is None else _dumps(detail)))
                return cur.lastrowid
        finally:
            conn.close()
    except Exception:  # noqa: BLE001 — 로그 때문에 수집이 멈추면 안 된다
        return None


def pipeline_health(hours: int = 24) -> dict:
    """최근 hours 시간 동안 소스별 성공(info)·경고·실패(error)·폐기 개수와 최근 오류."""
    since = (datetime.now() - timedelta(hours=hours)).strftime(TS)
    conn = _conn()
    try:
        sources: dict[str, dict] = {}
        for r in conn.execute("SELECT source, level, COUNT(*) n, MAX(at) last FROM health_log"
                              " WHERE at >= ? GROUP BY source, level", (since,)):
            s = sources.setdefault(r["source"], {"ok": 0, "warn": 0, "error": 0, "discard": 0, "last_at": None})
            s["ok" if r["level"] == "info" else r["level"]] += r["n"]
            if not s["last_at"] or r["last"] > s["last_at"]:
                s["last_at"] = r["last"]
        errors = [dict(r) for r in conn.execute(
            "SELECT at, source, run_id, level, reason FROM health_log WHERE at >= ? AND level IN ('error', 'discard')"
            " ORDER BY at DESC, id DESC LIMIT 20", (since,))]
        retry = {r[0]: r[1] for r in conn.execute("SELECT status, COUNT(*) FROM retry_queue GROUP BY status")}
        return {"hours": hours, "since": since, "sources": sources, "recent_errors": errors, "retry": retry}
    finally:
        conn.close()


# ---------------------------------------------------------------- 다시 돌릴 일

def backoff_seconds(attempts: int) -> int:
    """attempts 번 실패한 뒤 기다릴 시간: 1분·2분·4분… (최대 6시간)."""
    return min(BACKOFF_MAX_SEC, BACKOFF_BASE_SEC * (2 ** max(0, attempts - 1)))


def enqueue_retry(source: str, job: Any, error: Optional[str] = None,
                  next_at: Optional[datetime | str] = None) -> int:
    """실패한 일을 줄에 넣는다. 기본은 바로(지금) 다시 돌릴 수 있게."""
    conn = _conn()
    try:
        with conn:
            cur = conn.execute(
                "INSERT INTO retry_queue (source, job, attempts, next_at, last_error, status, created_at, updated_at)"
                " VALUES (?, ?, 0, ?, ?, 'pending', ?, ?)",
                (source, _dumps(job), _ts(next_at), (error or "")[:1000] or None, _now(), _now()))
            return cur.lastrowid
    finally:
        conn.close()


def _retry(row) -> dict:
    d = dict(row)
    try:
        d["job"] = json.loads(d["job"])
    except (TypeError, ValueError):
        pass
    return d


def due_retries(now: Optional[datetime | str] = None, source: Optional[str] = None, limit: int = 50) -> list[dict]:
    """지금 다시 돌릴 차례가 된 pending 일."""
    sql = "SELECT * FROM retry_queue WHERE status = 'pending' AND next_at <= ?"
    params: list = [_ts(now)]
    if source:
        sql += " AND source = ?"
        params.append(source)
    sql += " ORDER BY next_at, id LIMIT ?"
    params.append(max(1, int(limit)))
    conn = _conn()
    try:
        return [_retry(r) for r in conn.execute(sql, params)]
    finally:
        conn.close()


def mark_retry(retry_id: int, ok: bool, error: Optional[str] = None,
               now: Optional[datetime | str] = None) -> Optional[dict]:
    """다시 돌린 결과를 적는다. 성공 → done. 실패 → attempts+1, 지수 백오프로 next_at, MAX_ATTEMPTS 넘으면 dead."""
    base = now if isinstance(now, datetime) else (datetime.strptime(now, TS) if now else datetime.now())
    conn = _conn()
    try:
        with conn:
            row = conn.execute("SELECT * FROM retry_queue WHERE id = ?", (retry_id,)).fetchone()
            if not row:
                return None
            if ok:
                conn.execute("UPDATE retry_queue SET status = 'done', updated_at = ? WHERE id = ?",
                             (_now(), retry_id))
            else:
                attempts = row["attempts"] + 1
                status = "dead" if attempts >= MAX_ATTEMPTS else "pending"
                next_at = (base + timedelta(seconds=backoff_seconds(attempts))).strftime(TS)
                conn.execute("UPDATE retry_queue SET attempts = ?, next_at = ?, last_error = ?, status = ?,"
                             " updated_at = ? WHERE id = ?",
                             (attempts, next_at, (error or "")[:1000] or None, status, _now(), retry_id))
            return _retry(conn.execute("SELECT * FROM retry_queue WHERE id = ?", (retry_id,)).fetchone())
    finally:
        conn.close()
