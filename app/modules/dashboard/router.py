"""대시보드 API (9단계를 앞당김). 각 모듈의 상태를 한 번에 모아 돌려준다 — 읽기만 한다."""
from fastapi import APIRouter

from app.core import memory
from app.core.db import get_conn
from app.modules.finance import scheduler as fin_scheduler
from app.modules.finance import store as fin_store
from app.modules.reference import watcher

router = APIRouter(prefix="/api/dashboard", tags=["대시보드"])


def _one(conn, sql, params=()):
    r = conn.execute(sql, params).fetchone()
    return dict(r) if r else {}


def _safe(fn):
    try:
        return fn()
    except Exception as e:  # 한 모듈이 망가져도 대시보드는 뜨게
        return {"error": f"{type(e).__name__}: {e}"}


def _reference():
    conn = get_conn()
    try:
        s = _one(conn, """SELECT COUNT(*) AS total,
            SUM(CASE WHEN medium = '게시물' AND (design_desc IS NULL OR content_desc IS NULL) THEN 1 ELSE 0 END) AS undescribed,
            MAX(COALESCE(last_batch, batch)) AS last_batch FROM refs""")
        s["last_batch_count"] = _one(conn, "SELECT COUNT(*) AS n FROM refs WHERE COALESCE(last_batch, batch) = ?",
                                     (s.get("last_batch"),)).get("n", 0) if s.get("last_batch") else 0
        s["insight_links"] = _one(conn, "SELECT COUNT(*) AS n FROM ref_links WHERE kind = 'insight'")["n"]
        s["readings"] = _one(conn, "SELECT COUNT(*) AS n FROM refs WHERE medium = '글'")["n"]
        s["themes"] = _one(conn, "SELECT COUNT(*) AS n FROM ref_themes")["n"]
        s["unindexed"] = _one(conn, "SELECT COUNT(*) AS n FROM refs r WHERE NOT EXISTS (SELECT 1 FROM ref_theme_items i "
                                    "WHERE i.ref_id = r.id)")["n"]
        s["combos"] = _one(conn, "SELECT COUNT(*) AS n, SUM(CASE WHEN synthesis IS NULL THEN 1 ELSE 0 END) AS empty, "
                                 "SUM(CASE WHEN status = '채택' THEN 1 ELSE 0 END) AS adopted FROM ref_combos")
        s["by_topic"] = {r["topic"] or "?": r["n"] for r in
                         conn.execute("SELECT topic, COUNT(*) AS n FROM refs GROUP BY topic").fetchall()}
    finally:
        conn.close()
    w = watcher.state
    s["watcher"] = {"enabled": w.get("enabled"), "last_scan": w.get("last_scan"), "last_error": w.get("last_error"),
                    "instagram": (w.get("instagram") or {}).get("configured")}
    return s


def _problem():
    conn = get_conn()
    try:
        by = {r["status"]: r["n"] for r in conn.execute("SELECT status, COUNT(*) AS n FROM problems GROUP BY status")}
        latest = [dict(r) for r in conn.execute("SELECT id, title, status FROM problems ORDER BY id DESC LIMIT 3")]
    finally:
        conn.close()
    return {"by_status": by, "latest": latest}


def _finance():
    s = fin_store.status()
    s["auto"] = fin_scheduler.state
    return s


@router.get("")
def dashboard():
    notes = memory.search_notes(limit=6)
    conn = get_conn()
    try:
        total = _one(conn, "SELECT COUNT(*) AS n FROM notes")["n"]
        pending = _one(conn, "SELECT COUNT(*) AS n FROM notes WHERE who != 'byeong' AND kind IN ('제안', '질문') "
                             "AND created_at >= datetime('now', 'localtime', '-7 days')")["n"]
    finally:
        conn.close()
    return {
        "memory": {"total": total, "recent": notes, "week_proposals": pending},
        "finance": _safe(_finance),
        "reference": _safe(_reference),
        "problem": _safe(_problem),
    }
