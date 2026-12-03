"""구글 유료 사용 장부 (v58, 병철 2026-11-30 'Gemini Pro 구독 크레딧 · 클라우드 크레딧을 orchestra 에').

두 갈래(lane)를 돈으로 적는다 — 실제 청구는 Google Cloud 콘솔이 정답이고, 여기 금액은 토큰 × 단가로 어림한 값이다.
  yt_paid : AI Studio 유료 키(.env GEMINI_PAID_API_KEY) — Google AI Pro 구독의 매달 $10(₩13,433) 크레딧. 우선 채널 영상·장표만.
            상한 = 이번 달 YT_PAID_MONTH_USD(기본 10) · 하루 YT_PAID_DAY_USD(기본 1.5 — v59, 전엔 0.8).
  vertex  : Vertex AI (90일 클라우드 크레딧 ₩402,977 ≈ $300, 2027-03-01 만료). 무거운 글 추론만.
            상한 = 전체 VERTEX_BUDGET_USD(기본 270 — 크레딧의 90%) · 하루 VERTEX_DAY_USD(기본 6) · VERTEX_UNTIL(기본 2027-02-28) 이후 꺼짐.
한 번 부르기 전에 allow(lane) 로 '아직 써도 되나'를 묻고, 끝나면 add(lane, model, in, out) 로 적는다.
상한은 '쓴 돈 + 한 번 몫 여유(reserve)' 로 비교해 한 번에 넘쳐도 조금만 넘도록 한다.
단가는 config ai_providers.json "google_prices" [{match, in, out, in_long, out_long}] 로 덮어쓸 수 있다 (100만 토큰당 달러, long = 20만 토큰 넘는 요청).
"""
from __future__ import annotations

import os
import re
from datetime import date, datetime
from typing import Optional

from app.core.db import get_conn

# 100만 토큰당 달러 (입력, 출력, 20만 넘는 입력, 20만 넘는 출력) — 위에서부터 처음 맞는 것. 모르는 모델은 비싼 쪽으로 어림.
PRICES = [
    # v65 (병철 2026-12-03): Gemini 4 — Vertex 가격표 그대로 (긴 입력 할증은 공개 전이라 같은 값). 드롭다운·에크먼 모듈에서만 (Jev 자동에서 빠짐)
    (r"gemini-4-neon", 3.00, 15.0, None, None),
    (r"gemini-4-argon", 4.00, 20.0, None, None),
    (r"gemini-4-hydrogen", 1.50, 7.50, None, None),
    (r"gemini-4-carbon", 4.00, 20.0, None, None),
    (r"gemini-4", 4.00, 20.0, None, None),                  # 모르는 Gemini 4 는 비싼 쪽으로
    (r"flash-lite", 0.25, 1.50, None, None),
    (r"gemini-3\.[5-9]-flash", 0.75, 3.75, None, None),     # Vertex 가격표: 3.6~3.8 Flash 소개 가격 2026-12-31 까지 (그 뒤는 아래 _after_intro)
    (r"flash", 1.50, 9.00, None, None),
    (r"2\.5-pro", 1.25, 10.0, 2.50, 15.0),
    (r"pro", 2.00, 12.0, 4.00, 18.0),
]
DEFAULT_PRICE = (2.00, 12.0, 4.00, 18.0)
INTRO_END = date(2026, 12, 31)

LANES = {
    "yt_paid": {"ko": "유튜브 유료 키", "reserve": 0.15},
    "vertex": {"ko": "Vertex AI", "reserve": 1.0},
}


def _f(env: str, default: float) -> float:
    try:
        return float(os.environ.get(env) or default)
    except ValueError:
        return default


def caps() -> dict:
    return {
        "yt_paid": {"month": _f("YT_PAID_MONTH_USD", 10.0), "day": _f("YT_PAID_DAY_USD", 1.5)},   # v59: 0.8 → 1.5 (위폴 2시간 방송 한 편 ≈ $0.5~1)
        "vertex": {"total": _f("VERTEX_BUDGET_USD", 270.0), "day": _f("VERTEX_DAY_USD", 6.0),
                   "until": (os.environ.get("VERTEX_UNTIL") or "2027-02-28").strip()},
    }


# ---------------------------------------------------------------- 표
_READY = False


def _db(sql: str, params=(), write: bool = False) -> list[dict]:
    global _READY
    conn = get_conn()
    try:
        if not _READY:
            with conn:
                conn.execute("CREATE TABLE IF NOT EXISTS google_spend (id INTEGER PRIMARY KEY AUTOINCREMENT,"
                             " at TEXT NOT NULL DEFAULT (datetime('now','localtime')), day TEXT NOT NULL, lane TEXT NOT NULL,"
                             " model TEXT, in_tok INTEGER, out_tok INTEGER, usd REAL NOT NULL, what TEXT)")
                conn.execute("CREATE INDEX IF NOT EXISTS google_spend_lane ON google_spend(lane, day)")
            _READY = True
        if write:
            with conn:
                conn.execute(sql, params)
            return []
        return [dict(r) for r in conn.execute(sql, params).fetchall()]
    finally:
        conn.close()


# ---------------------------------------------------------------- 단가
def price(model: str) -> tuple[float, float, float, float]:
    low = (model or "").lower()
    table = list(PRICES)
    try:
        from app.modules.chat import providers as P
        over = [(x["match"], float(x["in"]), float(x["out"]), x.get("in_long"), x.get("out_long"))
                for x in (P.config().get("google_prices") or []) if isinstance(x, dict) and x.get("match")]
        table = over + table
    except Exception:   # noqa: BLE001
        pass
    for pat, i, o, il, ol in table:
        try:
            if re.search(pat, low):
                if pat.startswith(r"gemini-3\.") and date.today() > INTRO_END:
                    i, o = 1.50, 9.00     # 소개 가격이 끝나면 어림을 비싼 쪽으로
                return float(i), float(o), float(il or i), float(ol or o)
        except re.error:
            continue
    return DEFAULT_PRICE


def usd(model: str, tin: int, tout: int) -> float:
    i, o, il, ol = price(model)
    long_ = tin > 200_000
    return round(((il if long_ else i) * tin + (ol if long_ else o) * tout) / 1_000_000, 5)


# ---------------------------------------------------------------- 적기·묻기
def add(lane: str, model: str, tin: int, tout: int, what: str = "") -> float:
    v = usd(model, int(tin or 0), int(tout or 0))
    try:
        _db("INSERT INTO google_spend (day, lane, model, in_tok, out_tok, usd, what) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (date.today().isoformat(), lane, model, int(tin or 0), int(tout or 0), v, (what or "")[:120]), write=True)
    except Exception:   # noqa: BLE001 — 장부를 못 써도 일은 계속 (다만 아래 allow 가 덜 셈)
        pass
    return v


def spent(lane: str, since: Optional[str] = None) -> float:
    rows = _db("SELECT COALESCE(SUM(usd), 0) AS s FROM google_spend WHERE lane = ?" + (" AND day >= ?" if since else ""),
               (lane, since) if since else (lane,))
    return round(float(rows[0]["s"] or 0), 4) if rows else 0.0


def allow(lane: str) -> tuple[bool, str]:
    """이 갈래를 한 번 더 써도 되나 → (된다, 안 되는 까닭)."""
    c = caps().get(lane) or {}
    reserve = LANES.get(lane, {}).get("reserve", 0.5)
    today = date.today().isoformat()
    try:
        d = spent(lane, today)
        if c.get("day") is not None and d + reserve > c["day"]:
            return False, f"오늘 상한 ${c['day']:.2f} 에 닿음 (오늘 ${d:.2f})"
        if "month" in c:
            m = spent(lane, today[:8] + "01")
            if m + reserve > c["month"]:
                return False, f"이번 달 상한 ${c['month']:.2f} 에 닿음 (이번 달 ${m:.2f})"
        if "total" in c:
            t = spent(lane)
            if t + reserve > c["total"]:
                return False, f"전체 상한 ${c['total']:.2f} 에 닿음 (지금까지 ${t:.2f})"
    except Exception as e:   # noqa: BLE001 — 장부를 못 읽으면 돈을 쓰지 않는 쪽으로
        return False, f"장부를 읽지 못함 ({type(e).__name__})"
    if c.get("until") and today > c["until"]:
        return False, f"{c['until']} 이 지나 꺼짐 (크레딧 만료 대비)"
    return True, ""


def summary() -> dict:
    """화면·점검용."""
    today = date.today().isoformat()
    out = {"caps": caps(), "at": datetime.now().strftime("%Y-%m-%d %H:%M")}
    for lane in LANES:
        try:
            out[lane] = {"today": spent(lane, today), "month": spent(lane, today[:8] + "01"), "total": spent(lane),
                         "allow": allow(lane),
                         "recent": _db("SELECT at, model, in_tok, out_tok, usd, what FROM google_spend WHERE lane = ? ORDER BY id DESC LIMIT 8", (lane,))}
        except Exception as e:   # noqa: BLE001
            out[lane] = {"error": str(e)[:200]}
    return out
