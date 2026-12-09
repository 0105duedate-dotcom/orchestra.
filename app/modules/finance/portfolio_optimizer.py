"""포트폴리오 최적화 엔진 v71 (병철 텔레그램 요청 2026-12-10) — 권장 비중 지도 · 전제 상관 vs 일일 상관 · 하한/상한·배당·인덱스 펀드.

쉽게 말하면
  ① 권장 비중 지도(트리맵): 전체 자산 100% 를 네모 하나로 보고, 종목·인덱스 펀드마다 '권장 비중'만큼의 넓이를 준다.
     색은 '지금 비중 − 권장 비중' — 지금이 더 많으면(과다) 붉게, 비슷하면 초록, 모자라면(부족) 푸르게.
  ② 상관 두 겹: 전제 상관(portfolio_corr_baseline) = 포트폴리오를 정할 때 기준으로 삼은 종목 짝마다의 상관(스냅숏 버튼 · 짝마다 손으로 보정·메모).
     일일 상관(portfolio_corr_daily) = 매일 장 마감 뒤 최근 60거래일(단기)·252거래일(중기) 상관을 새로 잰 값.
     둘의 차이가 0.25 이상이거나, 전제에서 음(−)이던 상관이 양(+)으로 바뀐 짝 → '상관관계 전제 이탈 경고'(화면 맨 위 + 텔레그램).
  ③ 최적화: 모든 후보에 하한(기본 3%, 1~10%)·상한(기본 25%)을 걸어 0% 로 빠지는 종목이 없게 하고,
     공분산(종목들이 함께 흔들리는 정도의 표)을 Ledoit–Wolf 수축으로 다듬어(표본이 적어 생기는 들쭉날쭉한 값을 평균 쪽으로 당김) 한 종목 쏠림을 줄인다.
     기대 수익 = 가격 기대(무위험 + β×시장 위험 프리미엄 − 시장 평균 배당, 병철의 2단계 기대 수익을 믿음만큼 섞음) + 그 종목 배당수익률 = 총수익률.
     선택: 목표 최소 배당수익률(포트폴리오 전체 배당이 이 값 이상) · 배당 가중치(배당 1%p 를 기대 수익에 얼마나 더 쳐 줄까).
     후보 = 보유 종목·매수 결정 종목(개별주, Satellite) + 인덱스 펀드 풀(기본 VOO·QQQ·SCHD·TLT·KODEX 200, Core) — 인덱스 전체 최소 비중을 걸 수 있다.
     방법 네 가지: 최대 샤프 · 최소 변동성 · 리스크 패리티(종목마다 위험 몫을 같게) · 상관 분산형(분산 비율 최대 — 서로 덜 닮은 것끼리).

자료: 가격 = 이 프로젝트의 일봉 보관(portfolio._closes — 토스 일봉, 없으면 Yahoo). 배당 = Yahoo(yfinance 패키지가 있으면 그것, 없으면 같은 Yahoo 차트 주소를 직접) —
  하루 한 번 표 fin_div_yield 에 보관, 못 받으면 0% 로 보고 이유를 health_log 에 남김. 돈 드는 호출 없음(LLM·Vertex 안 씀).
지키는 것: 계산일 뿐 사라·팔라는 판단이 아니다. 비중은 병철이 정한다. 결정(kind=결정)은 만들지 않는다.
"""
from __future__ import annotations

import json
import math
import os
import threading
import urllib.parse
from datetime import datetime, timedelta
from typing import Optional

from app.core.db import get_conn
from app.modules.finance import portfolio as P
from app.modules.finance.collect import FinanceError

DEFAULT_INDEX_POOL = ["VOO", "QQQ", "SCHD", "TLT", "069500"]   # 069500 = KODEX 200
INDEX_NAMES = {"VOO": "Vanguard S&P 500", "QQQ": "Invesco 나스닥 100", "SCHD": "Schwab 미국 배당", "TLT": "iShares 미국채 20년+",
               "069500": "KODEX 200", "SPY": "SPDR S&P 500", "IVV": "iShares S&P 500", "VTI": "Vanguard 미국 전체",
               "QQQM": "Invesco 나스닥 100 (M)", "DIA": "SPDR 다우", "IWM": "iShares 러셀 2000", "JEPQ": "JPMorgan 나스닥 프리미엄 인컴",
               "JEPI": "JPMorgan 프리미엄 인컴", "102110": "TIGER 200", "360750": "TIGER 미국S&P500", "133690": "TIGER 미국나스닥100"}
KNOWN_INDEX = set(INDEX_NAMES)
METHODS = {"max_sharpe": "최대 샤프 — 위험 한 단위당 초과 수익이 가장 큼",
           "min_vol": "최소 변동성 — 흔들림이 가장 작게",
           "risk_parity": "리스크 패리티 — 종목마다 전체 위험에서 차지하는 몫을 같게",
           "max_div": "상관 분산형 — 서로 덜 닮은 것끼리 (분산 비율 최대)"}
MIN_W, MAX_W = 0.03, 0.25
MIN_W_RANGE = (0.01, 0.10)
INDEX_MIN = 0.30          # 인덱스 펀드 전체 최소 비중 기본
ERP = 5.0                 # 시장 위험 프리미엄 %p
TRUST = 0.5
MKT_DIV_DEFAULT = 0.013   # S&P 500 배당수익률을 못 받았을 때
BENCH = "SPY"
LOOKBACK = 252
CORR_WINDOWS = {"60": 60, "252": 252}
ALERT_DIFF = 0.25         # |현재 − 전제| 이 이 이상이면 경고
BACKFILL = 20             # 일일 상관을 처음 기록할 때 거슬러 올라가는 거래일 (추이 미니 차트용)
KEEP_DAYS = 800
RUN_HOUR = 7              # 아침 7시 뒤 (미국 장 마감 뒤, corr_daily 와 같음)
DIV_TTL_H = 20
BAND = 1.5                # |지금 − 권장| 이 1.5%p 안이면 '적정'
# v72 상관 추적: 지수 보정 · 추적 종목 직접 고르기
ADJUST = {"raw": "원래 수익률", "beta": "지수 보정 (r − β×지수)"}
ADJUST_DEFAULT = "beta"   # 병철 요청 2026-12-10 — 추적·경고는 지수 보정이 기본 (화면에서 바꿈)
US_BENCH, KR_BENCH = "SPY", "069500"   # 지수 보정에 쓰는 지수: 미국 종목 S&P 500, 국내 종목 코스피 200
R2_SKIP = 0.95            # 지수와 거의 같이 움직이는 것(인덱스 펀드)은 지수 보정 상관에서 뺌 — 남는 건 잡음뿐
MAX_TRACK = 30
NOT_ADVICE = ("과거 일봉·배당과 병철이 적은 기대 수익으로 계산한 결과일 뿐 앞으로도 같다는 뜻이 아니며, 사거나 팔라는 추천이 아닙니다. "
              "하한·상한·인덱스 최소 비중은 '쏠림을 막는 울타리'이지 정답이 아닙니다.")

SCHEMA = """
CREATE TABLE IF NOT EXISTS fin_div_yield (
    symbol TEXT PRIMARY KEY,
    yield  REAL,                      -- 연 배당수익률 (0.031 = 3.1%), 못 받았으면 NULL
    src    TEXT,
    note   TEXT,
    at     TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS portfolio_corr_baseline_snap (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    symbols  TEXT NOT NULL,           -- JSON
    window   INTEGER NOT NULL,        -- 잰 거래일 수 (252)
    end      TEXT,                    -- 창의 마지막 거래일
    reason   TEXT,
    by_who   TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);
CREATE TABLE IF NOT EXISTS portfolio_corr_baseline (
    snap_id  INTEGER NOT NULL,
    a        TEXT NOT NULL,           -- 짝 (a < b)
    b        TEXT NOT NULL,
    rho      REAL,                    -- 스냅숏 때 잰 상관
    rho_manual REAL,                  -- 병철이 손으로 보정한 전제 상관 (있으면 이것을 씀)
    memo     TEXT,
    updated_at TEXT,
    PRIMARY KEY (snap_id, a, b)
);
CREATE TABLE IF NOT EXISTS portfolio_corr_daily (
    day      TEXT NOT NULL,           -- 창의 마지막 거래일
    window   TEXT NOT NULL,           -- '60' | '252'
    a        TEXT NOT NULL,
    b        TEXT NOT NULL,
    rho      REAL,
    n_days   INTEGER,
    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    PRIMARY KEY (day, window, a, b)
);
CREATE INDEX IF NOT EXISTS portfolio_corr_daily_ab ON portfolio_corr_daily(a, b, window, day);
"""

STATE = {"running": False, "last": None, "error": None}
_lock = threading.Lock()


def _conn():
    c = get_conn()
    c.executescript(SCHEMA)
    _migrate(c)
    return c


def _migrate(c) -> None:
    """v72: 전제 상관에 '지수 보정' 값·손 보정 칸을 더함 (기존 행은 그대로, 새 칸은 NULL)."""
    have = {r[1] for r in c.execute("PRAGMA table_info(portfolio_corr_baseline)").fetchall()}
    for col in ("rho_beta", "rho_manual_beta"):
        if col not in have:
            try:
                c.execute(f"ALTER TABLE portfolio_corr_baseline ADD COLUMN {col} REAL")
                c.commit()
            except Exception:   # noqa: BLE001 — 동시에 두 곳이 더했으면 이미 있음
                pass


def _q(sql: str, params=()) -> list[dict]:
    c = _conn()
    try:
        return [dict(r) for r in c.execute(sql, params).fetchall()]
    finally:
        c.close()


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _health(level: str, reason: str, detail=None) -> None:
    try:
        from app.modules.evidence import store as ev
        ev.log_health("finance.popt", level, reason=reason[:300], detail=detail)
    except Exception:   # noqa: BLE001 — 로그 실패가 계산을 멈추지 않게
        pass


def _pair(a: str, b: str) -> tuple[str, str]:
    return (a, b) if a < b else (b, a)


# ================================================================ 설정 (인덱스 펀드 풀)

def settings() -> dict:
    s = P._setting("popt_settings") or {}
    pool = s.get("index_pool")
    return {"index_pool": pool if isinstance(pool, list) else list(DEFAULT_INDEX_POOL),
            "index_min": float(s.get("index_min", INDEX_MIN))}


def set_index_pool(symbols: Optional[list[str]] = None, index_min: Optional[float] = None) -> dict:
    cur = settings()
    if symbols is not None:
        clean = []
        for x in symbols:
            x = (x or "").strip()
            if not x:
                continue
            s = P.clean_symbol(x.split(".")[0] if x.upper().endswith((".KS", ".KQ")) else x)
            if s not in clean:
                clean.append(s)
        if len(clean) > 12:
            raise FinanceError("인덱스 펀드 후보는 12개까지")
        cur["index_pool"] = clean
    if index_min is not None:
        cur["index_min"] = min(max(float(index_min), 0.0), 0.9)
    P._set_setting("popt_settings", cur)
    return cur


def is_index(sym: str, pool: Optional[list[str]] = None) -> bool:
    return sym in (pool if pool is not None else settings()["index_pool"]) or sym in KNOWN_INDEX


# ================================================================ 지금 보유 (현재 비중)

def _current_holdings() -> list[dict]:
    """[{symbol, name, value_krw}] — 화면 ② 내 포트폴리오와 같은 값(토스 + 다른 계좌). 못 받으면 마지막 기록."""
    cur = None
    try:
        cur = P.portfolio("no").get("current")
    except Exception as e:   # noqa: BLE001
        _health("warn", f"계좌 읽기 실패 — 마지막 기록으로: {type(e).__name__} {e}")
        cur = P.latest_snapshot()
    out = []
    for it in (cur or {}).get("items") or []:
        if it.get("symbol"):
            out.append({"symbol": it["symbol"], "name": it.get("name"), "value_krw": P._f(it.get("value_krw")) or 0.0})
    return out


def _decided() -> list[dict]:
    try:
        from app.modules.finance import build
        return build.decided()
    except Exception:   # noqa: BLE001
        return []


def universe() -> dict:
    """최적화 후보: 보유 종목(평가금액 큰 20개) + 매수 결정 종목 + 인덱스 펀드 풀. → {symbols, current(%), kind, names}."""
    st = settings()
    pool = st["index_pool"]
    held = sorted(_current_holdings(), key=lambda x: -x["value_krw"])
    total = sum(h["value_krw"] for h in held) or 0.0
    syms: list[str] = []
    for h in held[:P.MAX_BASKET]:
        if h["symbol"] not in syms:
            syms.append(h["symbol"])
    for p in _decided():
        if p["ticker"] not in syms:
            syms.append(p["ticker"])
    for s in pool:
        if s not in syms:
            syms.append(s)
    cur = {}
    for h in held:
        cur[h["symbol"]] = cur.get(h["symbol"], 0.0) + (h["value_krw"] / total * 100 if total else 0.0)
    names = {}
    try:
        names = P._names(syms)
    except Exception:   # noqa: BLE001
        pass
    for h in held:
        if h.get("name") and names.get(h["symbol"]) in (None, h["symbol"]):
            names[h["symbol"]] = h["name"]
    for s in syms:
        if names.get(s) in (None, s) and s in INDEX_NAMES:
            names[s] = INDEX_NAMES[s]
    return {"symbols": syms, "current": {s: round(cur.get(s, 0.0), 2) for s in syms},
            "kind": {s: ("인덱스" if is_index(s, pool) else "개별주") for s in syms},
            "names": {s: names.get(s) or s for s in syms}, "held_total_krw": round(total), "pool": pool,
            "outside": [h["symbol"] for h in held[P.MAX_BASKET:]]}


# ================================================================ 배당수익률

def _yahoo_sym(sym: str) -> list[str]:
    from app.modules.finance import collect
    return [f"{sym}.KS", f"{sym}.KQ"] if collect.is_kr_symbol(sym) else [sym.replace(".", "-")]


def _fetch_div_yield(sym: str) -> tuple[Optional[float], str]:
    """최근 1년 배당 합 ÷ 지금 가격. → (yield, 출처). 못 받으면 FinanceError."""
    errs = []
    try:   # yfinance 가 설치돼 있으면 그것 (requirements 에 넣지 않음 — 없으면 같은 Yahoo 주소를 직접)
        import yfinance as yf   # type: ignore
        for ys in _yahoo_sym(sym):
            t = yf.Ticker(ys)
            h = t.history(period="1y", actions=True)
            if h is None or h.empty:
                continue
            price = float(h["Close"].iloc[-1])
            div = float(h["Dividends"].sum()) if "Dividends" in h else 0.0
            if price > 0:
                return div / price, "yfinance"
    except ImportError:
        pass
    except Exception as e:   # noqa: BLE001
        errs.append(f"yfinance {type(e).__name__}")
    from app.modules.finance import collect
    for ys in _yahoo_sym(sym):
        try:
            raw = collect._get(f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(ys)}"
                               "?range=1y&interval=1mo&events=div", ua="Mozilla/5.0", timeout=20)
        except FinanceError as e:
            errs.append(str(e)[:80])
            continue
        res = (json.loads(raw).get("chart") or {}).get("result") or []
        if not res:
            continue
        meta = res[0].get("meta") or {}
        price = meta.get("regularMarketPrice") or meta.get("chartPreviousClose")
        divs = ((res[0].get("events") or {}).get("dividends") or {}).values()
        cut = (datetime.now() - timedelta(days=366)).timestamp()
        tot = sum(float(d.get("amount") or 0) for d in divs if (d.get("date") or 0) >= cut)
        if price:
            return tot / float(price), "Yahoo"
    raise FinanceError("배당 자료를 받지 못함" + (f" — {'; '.join(errs)}" if errs else ""))


def div_yields(symbols: list[str], force: bool = False) -> dict:
    """{sym: {yield, src, note, at}} — 하루(20시간) 한 번만 새로 받음. 하나가 실패해도 나머지는 그대로."""
    have = {r["symbol"]: r for r in _q(f"SELECT * FROM fin_div_yield WHERE symbol IN ({','.join('?' * len(symbols))})",
                                       tuple(symbols))} if symbols else {}
    out = {}
    for s in symbols:
        r = have.get(s)
        fresh = False
        if r and not force:
            try:
                fresh = (datetime.now() - datetime.strptime(r["at"], "%Y-%m-%d %H:%M:%S")).total_seconds() < DIV_TTL_H * 3600
            except ValueError:
                pass
        if fresh:
            out[s] = r
            continue
        try:
            y, src = _fetch_div_yield(s)
            y = None if y is None or y < 0 or y > 0.25 else round(y, 5)   # 25% 넘는 값은 일회성 특별 배당일 가능성 — 버림
            row = {"symbol": s, "yield": y, "src": src, "note": None if y is not None else "말이 안 되는 값이라 버림", "at": _now()}
        except Exception as e:   # noqa: BLE001 — 한 종목이 막혀도 계속
            _health("warn", f"배당수익률 {s}: {e}")
            if r:   # 옛 값이라도
                out[s] = {**r, "note": f"새로 받지 못해 {r['at'][:10]} 값 — {str(e)[:60]}"}
                continue
            row = {"symbol": s, "yield": None, "src": None, "note": f"못 받음 — {str(e)[:80]}", "at": _now()}
        c = _conn()
        try:
            with c:
                c.execute("INSERT OR REPLACE INTO fin_div_yield (symbol, yield, src, note, at) VALUES (?,?,?,?,?)",
                          (row["symbol"], row["yield"], row["src"], row["note"], row["at"]))
        finally:
            c.close()
        out[s] = row
    return out


# ================================================================ 수익률·공분산 (순수 파이썬)

def _closes(sym: str, years: float) -> dict:
    c, _e = P._closes(sym, years)
    return c


def _returns(symbols: list[str], days: int) -> dict:
    """symbols 가 모두 거래된 날의 일간 로그 수익률 (마지막 days 일). 일봉이 모자란 종목은 dropped."""
    years = days / 252 + 0.4
    got = {}
    for s in dict.fromkeys(symbols):
        try:
            got[s] = _closes(s, years)
        except Exception as e:   # noqa: BLE001
            _health("warn", f"일봉 {s}: {type(e).__name__} {e}")
            got[s] = {}
    use = [s for s in symbols if len(got.get(s) or {}) >= 40]
    dropped = [s for s in symbols if s not in use]
    if len(use) < 2:
        raise FinanceError("일봉을 받은 후보가 둘이 안 됩니다")
    dates = sorted(set.intersection(*(set(got[s]) for s in use)))[-(days + 1):]
    if len(dates) < 41:
        raise FinanceError("후보들이 함께 거래된 날이 40일이 안 됩니다")

    def lr(c):
        return [math.log(c[dates[t]] / c[dates[t - 1]]) for t in range(1, len(dates))]
    return {"use": use, "dropped": dropped, "dates": dates, "rets": [lr(got[s]) for s in use]}


def ledoit_wolf(rets: list[list[float]]) -> tuple[list[list[float]], float]:
    """Ledoit–Wolf(2004) 수축 공분산 (일간). 표본 공분산 S 를 '같은 분산·상관 0' 표적 m·I 쪽으로 δ 만큼 당긴다.
    δ 는 자료가 스스로 정한다: 표본이 적고 들쭉날쭉할수록 크게. → (Σ, δ)"""
    n, t = len(rets), len(rets[0])
    means = [sum(r) / t for r in rets]
    X = [[x - m for x in r] for r, m in zip(rets, means)]
    S = [[0.0] * n for _ in range(n)]
    for i in range(n):
        for j in range(i, n):
            v = sum(a * b for a, b in zip(X[i], X[j])) / t
            S[i][j] = S[j][i] = v
    m = sum(S[i][i] for i in range(n)) / n
    d2 = sum((S[i][j] - (m if i == j else 0.0)) ** 2 for i in range(n) for j in range(n))
    b2 = 0.0
    for k in range(t):
        col = [X[i][k] for i in range(n)]
        for i in range(n):
            ci = col[i]
            for j in range(n):
                b2 += (ci * col[j] - S[i][j]) ** 2
    b2 /= t * t
    b2 = min(b2, d2)
    delta = b2 / d2 if d2 > 0 else 1.0
    Sig = [[delta * (m if i == j else 0.0) + (1 - delta) * S[i][j] for j in range(n)] for i in range(n)]
    return Sig, delta


def corr_matrix(rets: list[list[float]]) -> list[list[Optional[float]]]:
    return P._corr_from_cov(P._cov(rets))


# ================================================================ 비중 풀기 (하한·상한·선형 바닥)

def project_box(v: list[float], lo: float, hi: float) -> list[float]:
    """합 1, lo ≤ wᵢ ≤ hi 인 비중 중 v 와 가장 가까운 것 (w = clip(v − τ, lo, hi), τ 이분법)."""
    a, b = min(v) - hi - 1.0, max(v) - lo + 1.0
    for _ in range(60):
        tau = (a + b) / 2
        if sum(min(max(x - tau, lo), hi) for x in v) > 1:
            a = tau
        else:
            b = tau
    return [min(max(x - (a + b) / 2, lo), hi) for x in v]


def _max_floor(c: list[float], lo: float, hi: float) -> float:
    """하한·상한 안에서 cᵀw 가 가질 수 있는 가장 큰 값 (큰 c 부터 상한까지 채움)."""
    w = [lo] * len(c)
    left = 1 - lo * len(c)
    for i in sorted(range(len(c)), key=lambda i: -c[i]):
        add = min(hi - lo, left)
        w[i] += add
        left -= add
        if left <= 1e-12:
            break
    return sum(a * b for a, b in zip(c, w))


def _dot(a, b) -> float:
    return sum(x * y for x, y in zip(a, b))


def enforce(w: list[float], lo: float, hi: float, floors: list[tuple[list[float], float]]) -> list[float]:
    """선형 바닥 cᵀw ≥ f (인덱스 전체 최소 · 목표 배당)를 맞춤: w + t·c 를 상자 안으로 되돌리며 t 를 이분법으로."""
    w = project_box(w, lo, hi)
    for _ in range(25):
        ok = True
        for c, f in floors:
            if _dot(c, w) >= f - 1e-6:
                continue
            ok = False
            hi_t = 1.0
            while _dot(c, project_box([x + hi_t * y for x, y in zip(w, c)], lo, hi)) < f and hi_t < 1e4:
                hi_t *= 2
            lo_t = 0.0
            for _ in range(50):
                mid = (lo_t + hi_t) / 2
                if _dot(c, project_box([x + mid * y for x, y in zip(w, c)], lo, hi)) >= f:
                    hi_t = mid
                else:
                    lo_t = mid
            w = project_box([x + hi_t * y for x, y in zip(w, c)], lo, hi)
        if ok:
            break
    return w


def _matvec(S, w):
    return [sum(a * b for a, b in zip(row, w)) for row in S]


def _qp(mu, S, gamma, lo, hi, floors, w0, iters=300):
    """'기대 수익 − γ/2 × 분산 − 바닥 벌점' 이 가장 큰 비중 (가속 투영 경사, 매번 상자 안으로)."""
    n = len(mu)
    rho = 50.0 * max(gamma, 1.0)
    lip = gamma * max(sum(abs(x) for x in row) for row in S) + rho * sum(_dot(c, c) for c, _ in floors) + 1e-9
    step = 1.0 / lip
    w = project_box(w0, lo, hi)
    y, tk = w[:], 1.0
    for _ in range(iters):
        sy = _matvec(S, y)
        g = [mu[i] - gamma * sy[i] for i in range(n)]
        for c, f in floors:
            short = f - _dot(c, y)
            if short > 0:
                g = [g[i] + rho * short * c[i] for i in range(n)]
        wn = project_box([y[i] + step * g[i] for i in range(n)], lo, hi)
        tn = (1 + math.sqrt(1 + 4 * tk * tk)) / 2
        y = [wn[i] + (tk - 1) / tn * (wn[i] - w[i]) for i in range(n)]
        if max(abs(a - b) for a, b in zip(wn, w)) < 1e-9:
            w = wn
            break
        w, tk = wn, tn
    return enforce(w, lo, hi, floors)


def _stats(w, mu, S, rf, yields) -> dict:
    sw = _matvec(S, w)
    var = max(_dot(w, sw), 0.0)
    vol = math.sqrt(var)
    exp = _dot(w, mu)
    sd = [math.sqrt(max(S[i][i], 0.0)) for i in range(len(w))]
    return {"exp": exp, "vol": vol, "sharpe": (exp - rf) / vol if vol else None, "div": _dot(w, yields),
            "rc": [w[i] * sw[i] / var if var else None for i in range(len(w))],
            "div_ratio": _dot(w, sd) / vol if vol else None}


def solve(method: str, mu, S, rf, lo, hi, floors, yields) -> list[float]:
    n = len(mu)
    w0 = project_box([1 / n] * n, lo, hi)
    if method == "min_vol":
        return _qp([0.0] * n, S, 1.0, lo, hi, floors, w0, 600)
    if method == "max_sharpe":
        best, best_s, w = None, -1e9, w0
        for k in range(16):
            g = 0.5 * (1.6 ** k)
            w = _qp(mu, S, g, lo, hi, floors, w)
            s = _stats(w, mu, S, rf, yields)["sharpe"]
            if s is not None and s > best_s:
                best, best_s = w[:], s
        return best or w0
    if method == "risk_parity":
        w = w0
        for _ in range(400):
            sw = _matvec(S, w)
            var = _dot(w, sw)
            if var <= 0:
                break
            tgt = var / n
            w = project_box([w[i] * math.sqrt(tgt / max(w[i] * sw[i], 1e-18)) for i in range(n)], lo, hi)
        return enforce(w, lo, hi, floors)
    if method == "max_div":
        sd = [math.sqrt(max(S[i][i], 1e-18)) for i in range(n)]
        w = w0
        best, best_v = w0, -1.0
        for k in range(500):
            sw = _matvec(S, w)
            var = max(_dot(w, sw), 1e-18)
            vol = math.sqrt(var)
            num = _dot(w, sd)
            dr = num / vol
            if dr > best_v:
                best, best_v = w[:], dr
            g = [sd[i] / vol - num * sw[i] / (var * vol) for i in range(n)]
            gn = math.sqrt(_dot(g, g)) or 1.0
            step = 0.05 / (1 + k / 50)
            w = project_box([w[i] + step * g[i] / gn for i in range(n)], lo, hi)
        return enforce(best, lo, hi, floors)
    raise FinanceError(f"method 는 {list(METHODS)} 중 하나")


# ================================================================ 최적화 (화면 · API)

def _views() -> dict:
    """기업 분석 2단계 '기대 수익(연)'(가격 기대로 봄)과 투자 근거 상태."""
    out = {}
    try:
        for r in _q("SELECT ticker, result FROM fin_pick_expect"):
            v = (json.loads(r["result"] or "{}") or {}).get("expected_annual")
            if v is not None:
                out[r["ticker"]] = {"view": float(v) / 100}
    except Exception:   # noqa: BLE001 — 표가 없으면 시장 값만
        pass
    return out


def _premise_status(tickers: list[str]) -> dict:
    try:
        from app.modules.finance import rebalance
        return {t: v["status"] for t, v in rebalance._premise_state(tickers).items()}
    except Exception:   # noqa: BLE001
        return {}


def _risk_free() -> tuple[float, str]:
    try:
        from app.modules.finance import optimizer
        return optimizer._risk_free()
    except Exception:   # noqa: BLE001
        return 0.04, "무위험 수익률 자료가 없어 4% 로 둠"


def optimize(method: str = "max_sharpe", min_weight: float = MIN_W, max_weight: float = MAX_W,
             div_target: Optional[float] = None, div_weight: float = 0.0, index_min: Optional[float] = None,
             include_index: bool = True, trust: float = TRUST, erp: float = ERP) -> dict:
    """권장 비중 계산. 비율은 모두 소수(0.03 = 3%). div_target = 목표 최소 배당수익률(소수) 또는 None."""
    if method not in METHODS:
        raise FinanceError(f"method 는 {list(METHODS)} 중 하나")
    notes = []
    lo = min(max(float(min_weight), MIN_W_RANGE[0]), MIN_W_RANGE[1])
    hi = min(max(float(max_weight), 0.05), 1.0)
    trust = min(max(float(trust), 0.0), 1.0)
    U = universe()
    cands = [s for s in U["symbols"] if include_index or U["kind"][s] != "인덱스" or U["current"].get(s)]
    if len(cands) < 2:
        return {"ok": False, "note": "보유·매수 결정 종목과 인덱스 펀드를 합쳐 후보가 둘 이상이어야 비중을 찾습니다"}
    R = _returns(cands + [BENCH], LOOKBACK)
    use = [s for s in R["use"] if s != BENCH or BENCH in cands]
    if BENCH not in R["use"]:
        raise FinanceError("S&P 500(SPY) 일봉을 받지 못해 β 를 잴 수 없습니다")
    rets = {s: r for s, r in zip(R["use"], R["rets"])}
    dropped = [s for s in R["dropped"] if s != BENCH]
    if dropped:
        notes.append(f"일봉이 모자라 뺀 후보: {', '.join(dropped)}")
    n = len(use)
    if n < 2:
        return {"ok": False, "note": "일봉을 받은 후보가 둘이 안 됩니다"}
    if n * lo > 1:
        lo2 = math.floor(100 / n) / 100
        notes.append(f"후보 {n}개 × 하한 {lo * 100:.0f}% 가 100% 를 넘어 하한을 {lo2 * 100:.0f}% 로 낮춤")
        lo = lo2
    if n * hi < 1:
        hi2 = math.ceil(100 / n) / 100
        notes.append(f"후보 {n}개 × 상한 {hi * 100:.0f}% 가 100% 가 안 돼 상한을 {hi2 * 100:.0f}% 로 올림")
        hi = hi2
    Sd, delta = ledoit_wolf([rets[s] for s in use])
    S = [[x * 252 for x in row] for row in Sd]
    spy = rets[BENCH]
    spy_var = sum((x - sum(spy) / len(spy)) ** 2 for x in spy) / (len(spy) - 1)
    betas = []
    for s in use:
        r = rets[s]
        mr, ms = sum(r) / len(r), sum(spy) / len(spy)
        cov = sum((a - mr) * (b - ms) for a, b in zip(r, spy)) / (len(r) - 1)
        betas.append(cov / spy_var if spy_var else 1.0)
    dv = div_yields(list(dict.fromkeys(use + [BENCH])))
    y = [float((dv.get(s) or {}).get("yield") or 0.0) for s in use]
    mkt_div = (dv.get(BENCH) or {}).get("yield")
    mkt_div = float(mkt_div) if mkt_div is not None else MKT_DIV_DEFAULT
    rf, rf_note = _risk_free()
    views = _views()
    pst = _premise_status([s for s in use if U["kind"].get(s) != "인덱스"])
    mu, mu_obj, assets = [], [], []
    for i, s in enumerate(use):
        prior = rf + betas[i] * erp / 100 - mkt_div          # 가격 기대 (시장 값)
        view = (views.get(s) or {}).get("view")
        st = pst.get(s)
        tr = 0.0 if st == "깨짐" else (trust / 2 if st == "약화" else trust)
        price = prior if view is None else prior + tr * (view - prior)
        total = price + y[i]
        mu.append(total)
        mu_obj.append(total + float(div_weight) * y[i])
        assets.append({"ticker": s, "name": U["names"].get(s, s), "kind": U["kind"].get(s, "개별주"),
                       "beta": round(betas[i], 2), "vol": round(math.sqrt(S[i][i]) * 100, 1),
                       "div": round(y[i] * 100, 2), "div_src": (dv.get(s) or {}).get("src"), "div_note": (dv.get(s) or {}).get("note"),
                       "price_exp": round(price * 100, 2), "total_exp": round(total * 100, 2),
                       "view": round(view * 100, 1) if view is not None else None, "premise": st,
                       "current": U["current"].get(s, 0.0)})
    floors = []
    idx_vec = [1.0 if a["kind"] == "인덱스" else 0.0 for a in assets]
    imin = settings()["index_min"] if index_min is None else min(max(float(index_min), 0.0), 0.9)
    idx_floor = 0.0
    if include_index and any(idx_vec) and imin > 0:
        cap = _max_floor(idx_vec, lo, hi)
        if cap < imin - 1e-9:
            notes.append(f"인덱스 펀드 최소 {imin * 100:.0f}% 는 상한 때문에 못 맞춰 {cap * 100:.0f}% 로")
            imin = cap
        floors.append((idx_vec, imin))
        idx_floor = imin
    dt = None
    if div_target is not None and float(div_target) > 0:
        dt = float(div_target)
        cap = _max_floor(y, lo, hi)
        if cap < dt - 1e-9:
            notes.append(f"목표 배당 {dt * 100:.1f}% 는 후보·상한으로 낼 수 있는 최대 {cap * 100:.2f}% 를 넘어 최대로 맞춤")
            dt = cap
        floors.append((y, dt))
    sets = {}
    for m in METHODS:
        w = solve(m, mu_obj, S, rf, lo, hi, floors, y)
        st_ = _stats(w, mu, S, rf, y)
        sets[m] = {"label": METHODS[m], "w": [round(x * 100, 2) for x in w], "exp": round(st_["exp"] * 100, 2),
                   "vol": round(st_["vol"] * 100, 2), "sharpe": round(st_["sharpe"], 2) if st_["sharpe"] is not None else None,
                   "div": round(st_["div"] * 100, 2), "div_ratio": round(st_["div_ratio"], 2) if st_["div_ratio"] else None,
                   "rc": [round(x * 100, 1) if x is not None else None for x in st_["rc"]],
                   "index_share": round(sum(w[i] for i in range(n) if idx_vec[i]) * 100, 1)}
    cur_tot = sum(a["current"] for a in assets) or 0.0
    rec = sets[method]["w"]
    tiles = []
    for i, a in enumerate(assets):
        cur = round(a["current"] / cur_tot * 100, 2) if cur_tot else 0.0   # 후보 안에서 다시 100% 로
        d = round(cur - rec[i], 2)
        tiles.append({"ticker": a["ticker"], "name": a["name"], "kind": a["kind"], "current": cur, "target": rec[i],
                      "delta": round(rec[i] - cur, 2), "div": a["div"],
                      "state": "과다" if d > BAND else ("부족" if d < -BAND else "적정")})
    tiles.sort(key=lambda t: -t["target"])
    res = {"ok": True, "method": method, "method_label": METHODS[method], "assets": assets, "sets": sets, "tiles": tiles,
           "min_weight": round(lo * 100, 2), "max_weight": round(hi * 100, 2), "index_min": round(idx_floor * 100, 1),
           "div_target": round(dt * 100, 2) if dt is not None else None, "div_weight": div_weight, "trust": trust, "erp": erp,
           "rf": round(rf * 100, 2), "rf_note": rf_note, "mkt_div": round(mkt_div * 100, 2), "shrinkage": round(delta, 3),
           "start": R["dates"][0], "end": R["dates"][-1], "n_days": len(R["dates"]) - 1, "notes": notes,
           "outside": U["outside"], "band": BAND, "not_advice": NOT_ADVICE,
           "reads": ("총 기대 수익 = 가격 기대(무위험 + β×위험 프리미엄 − S&P 500 배당, 병철의 2단계 기대 수익을 믿음만큼 섞음) + 그 종목 배당. "
                     f"위험 = 1년 일간 수익률 공분산을 Ledoit–Wolf 로 {delta * 100:.0f}% 만큼 평균 쪽으로 당긴 것. "
                     "모든 후보는 하한~상한 사이 — 0% 로 빠지는 종목이 없습니다.")}
    P._set_setting("popt_last", {"at": _now(), "method": method, "tiles": tiles, "end": res["end"]})
    return res


# ================================================================ 상관 두 겹: 전제(baseline) · 일일(daily)
# v72 (병철 텔레그램 2026-12-10): ① 지수 보정 — 원래 수익률 상관과 함께 '지수와 함께 움직이는 몫을 뺀' 상관(r − α − β×지수)도 잰다.
#   미국 종목은 S&P 500(SPY), 국내 종목은 코스피 200(KODEX 200) 기준. 지수와 거의 같이 움직이는 인덱스 펀드(R² ≥ 0.95)는 보정 상관에서 뺀다.
#   ② 추적 종목을 직접 고른다 — 권장 비중 지도의 후보(인덱스 풀 등)가 그대로 따라오지 않게. 고르지 않았으면 예전처럼 후보 전체.

def _wkey(window: str, adjust: str) -> str:
    """portfolio_corr_daily.window 칸 값: 원래 = '60'|'252', 지수 보정 = '60b'|'252b' (옛 행은 그대로 '원래')."""
    return str(window) + ("b" if adjust == "beta" else "")


def _adj(adjust: Optional[str]) -> str:
    a = adjust or corr_settings()["adjust"]
    if a not in ADJUST:
        raise FinanceError(f"adjust 는 {list(ADJUST)} 중 하나")
    return a


def corr_settings() -> dict:
    s = P._setting("popt_corr_settings") or {}
    syms = s.get("symbols")
    return {"symbols": syms if isinstance(syms, list) and syms else None,
            "adjust": s.get("adjust") if s.get("adjust") in ADJUST else ADJUST_DEFAULT}


def _clean_list(symbols: list[str]) -> list[str]:
    out = []
    for x in symbols or []:
        x = (x or "").strip()
        if not x:
            continue
        s = P.clean_symbol(x.split(".")[0] if x.upper().endswith((".KS", ".KQ")) else x)
        if s and s not in out:
            out.append(s)
    return out


def set_corr_settings(symbols: Optional[list[str]] = None, adjust: Optional[str] = None, reset: bool = False) -> dict:
    """추적 종목·보정 방식을 바꾼다 (화면 버튼). reset=True 면 추적 종목을 '후보 전체(기본)'로 되돌림."""
    cur = corr_settings()
    if reset:
        cur["symbols"] = None
    elif symbols is not None:
        clean = _clean_list(symbols)
        if len(clean) == 1:
            raise FinanceError("상관은 두 종목 이상이어야 잴 수 있습니다")
        if len(clean) > MAX_TRACK:
            raise FinanceError(f"추적 종목은 {MAX_TRACK}개까지")
        cur["symbols"] = clean or None
    if adjust is not None:
        if adjust not in ADJUST:
            raise FinanceError(f"adjust 는 {list(ADJUST)} 중 하나")
        cur["adjust"] = adjust
    P._set_setting("popt_corr_settings", cur)
    return track_info()


def tracked_symbols() -> list[str]:
    s = corr_settings()["symbols"]
    return list(s) if s else _corr_universe()


def _corr_universe() -> list[str]:
    U = universe()
    return U["symbols"]


def track_info() -> dict:
    """화면 '추적 종목' 칸: 지금 추적 목록 + 빠른 고르기(매수 결정만 · 보유+결정 · 후보 전체)."""
    st = corr_settings()
    presets = {}
    try:
        U = universe()
        presets["all"] = U["symbols"]
        held = [h["symbol"] for h in sorted(_current_holdings(), key=lambda x: -x["value_krw"])[:P.MAX_BASKET]]
        dec = [p["ticker"] for p in _decided()]
        presets["decided"] = list(dict.fromkeys(dec))
        presets["held_decided"] = [s for s in dict.fromkeys(held + dec) if U["kind"].get(s) != "인덱스"]
    except Exception as e:   # noqa: BLE001 — 계좌를 못 읽어도 목록은 보임
        _health("warn", f"추적 종목 빠른 고르기 목록 실패: {type(e).__name__} {e}")
    syms = st["symbols"] or presets.get("all") or []
    return {"custom": st["symbols"] is not None, "symbols": syms, "adjust": st["adjust"], "adjust_labels": ADJUST,
            "presets": presets, "max": MAX_TRACK}


def _bench_of(sym: str) -> str:
    from app.modules.finance import collect
    return KR_BENCH if collect.is_kr_symbol(sym) else US_BENCH


def _load(symbols: list[str], days: int) -> dict:
    """추적 종목 + 지수 보정에 쓸 지수의 일봉 → 수익률. 지수는 필요한 나라 것만 (국내 종목이 없으면 KODEX 200 을 안 섞음 — 함께 거래된 날이 줄지 않게)."""
    benches = list(dict.fromkeys(_bench_of(s) for s in symbols))
    R = _returns(list(dict.fromkeys(symbols + benches)), days)
    by = dict(zip(R["use"], R["rets"]))
    tracked = [s for s in symbols if s in by]
    return {"tracked": tracked, "by": by, "dates": R["dates"],
            "dropped": [s for s in R["dropped"] if s in symbols],
            "bench_missing": [b for b in benches if b not in by]}


def _pairs_window(L: dict, lo: int, hi: int, adjust: str) -> tuple[dict, list[str]]:
    """수익률 [lo:hi] 구간의 짝마다 상관. adjust='beta' 면 종목마다 자기 나라 지수로 r − α − β×지수 를 만든 뒤 잰다. → (pairs, 뺀 종목)"""
    if adjust == "raw":
        syms = L["tracked"]
        return _pairs_from(syms, corr_matrix([L["by"][s][lo:hi] for s in syms])), []
    keep, series, skipped = [], [], []
    for s in L["tracked"]:
        bm = _bench_of(s)
        if bm == s or bm not in L["by"]:
            skipped.append(s)
            continue
        e, mm = P.adjust_returns(L["by"][s][lo:hi], L["by"][bm][lo:hi], "beta")
        if mm["r2"] >= R2_SKIP:
            skipped.append(s)
            continue
        keep.append(s)
        series.append(e)
    if len(keep) < 2:
        return {}, skipped
    return _pairs_from(keep, corr_matrix(series)), skipped


def _pairs_from(use: list[str], M) -> dict:
    out = {}
    for i in range(len(use)):
        for j in range(i + 1, len(use)):
            if M[i][j] is not None:
                out[_pair(use[i], use[j])] = round(M[i][j], 4)
    return out


def snapshot_baseline(reason: str = "병철이 스냅숏 저장", by: str = "byeong", window: int = 252) -> dict:
    """지금 추적 종목의 최근 window 거래일 상관(원래 · 지수 보정 둘 다)을 새 '전제 상관'으로 남긴다.
    이전 스냅숏의 손 보정·메모는 같은 짝이면 그대로 옮긴다(지우지 않음)."""
    L = _load(tracked_symbols(), window)
    if len(L["tracked"]) < 2:
        raise FinanceError("일봉을 받은 추적 종목이 둘이 안 됩니다")
    n = len(L["dates"]) - 1
    raw, _s = _pairs_window(L, 0, n, "raw")
    beta, skipped = _pairs_window(L, 0, n, "beta")
    prev = active_baseline()
    c = _conn()
    try:
        with c:
            sid = c.execute("INSERT INTO portfolio_corr_baseline_snap (symbols, window, end, reason, by_who) VALUES (?,?,?,?,?)",
                            (json.dumps(L["tracked"]), window, L["dates"][-1], reason, by)).lastrowid
            for key in dict.fromkeys(list(raw) + list(beta)):
                a, b = key
                old = (prev.get("pairs") or {}).get(f"{a}|{b}") or {}
                touched = old.get("memo") or old.get("rho_manual") is not None or old.get("rho_manual_beta") is not None
                c.execute("INSERT INTO portfolio_corr_baseline (snap_id, a, b, rho, rho_manual, memo, updated_at, rho_beta, rho_manual_beta) "
                          "VALUES (?,?,?,?,?,?,?,?,?)",
                          (sid, a, b, raw.get(key), old.get("rho_manual"), old.get("memo"), _now() if touched else None,
                           beta.get(key), old.get("rho_manual_beta")))
    finally:
        c.close()
    return {"ok": True, "snap_id": sid, "symbols": L["tracked"], "dropped": L["dropped"], "end": L["dates"][-1],
            "pairs": len(raw), "pairs_beta": len(beta), "beta_skipped": skipped}


def _eff(r: dict, adjust: str):
    if adjust == "beta":
        return r.get("rho_manual_beta") if r.get("rho_manual_beta") is not None else r.get("rho_beta")
    return r.get("rho_manual") if r.get("rho_manual") is not None else r.get("rho")


def active_baseline(adjust: str = "raw") -> dict:
    """가장 최근 전제 스냅숏. 짝마다 eff = 그 보정 방식의 전제(손 보정이 있으면 그것), manual_eff = 그 방식의 손 보정."""
    s = _q("SELECT * FROM portfolio_corr_baseline_snap ORDER BY id DESC LIMIT 1")
    if not s:
        return {"snap": None, "pairs": {}}
    snap = s[0]
    snap["symbols"] = json.loads(snap["symbols"])
    pairs = {}
    for r in _q("SELECT * FROM portfolio_corr_baseline WHERE snap_id = ?", (snap["id"],)):
        r["eff"] = _eff(r, adjust)
        r["eff_raw"], r["eff_beta"] = _eff(r, "raw"), _eff(r, "beta")
        r["manual_eff"] = r.get("rho_manual_beta") if adjust == "beta" else r.get("rho_manual")
        pairs[f"{r['a']}|{r['b']}"] = r
    return {"snap": snap, "pairs": pairs}


def set_baseline_pair(a: str, b: str, rho: Optional[float] = None, memo: Optional[str] = None, clear: bool = False,
                      adjust: str = "raw") -> dict:
    """짝 하나의 전제 상관을 손으로 보정(rho)·메모. adjust 로 '원래'·'지수 보정' 중 어느 전제를 고칠지.
    clear=True 면 그 방식의 보정을 지우고 잰 값으로. 스냅숏이 없으면 오류."""
    if adjust not in ADJUST:
        raise FinanceError(f"adjust 는 {list(ADJUST)} 중 하나")
    col = "rho_manual_beta" if adjust == "beta" else "rho_manual"
    a, b = _pair(P.clean_symbol(a), P.clean_symbol(b))
    if a == b:
        raise FinanceError("서로 다른 두 종목이어야 합니다")
    if rho is not None and not -1.0 <= float(rho) <= 1.0:
        raise FinanceError("상관계수는 −1 ~ 1")
    base = active_baseline(adjust)
    if not base["snap"]:
        raise FinanceError("먼저 [전제 상관 스냅숏 저장]을 눌러 주세요")
    sid = base["snap"]["id"]
    old = base["pairs"].get(f"{a}|{b}")
    c = _conn()
    try:
        with c:
            if old is None:
                c.execute(f"INSERT INTO portfolio_corr_baseline (snap_id, a, b, rho, {col}, memo, updated_at) VALUES (?,?,?,?,?,?,?)",
                          (sid, a, b, None, None if clear else rho, memo, _now()))
            else:
                new_r = None if clear else (float(rho) if rho is not None else old[col])
                new_m = memo if memo is not None else old["memo"]
                c.execute(f"UPDATE portfolio_corr_baseline SET {col} = ?, memo = ?, updated_at = ? WHERE snap_id = ? AND a = ? AND b = ?",
                          (new_r, new_m, _now(), sid, a, b))
    finally:
        c.close()
    return active_baseline(adjust)["pairs"].get(f"{a}|{b}") or {}


def _fill_baseline(L: dict) -> int:
    """추적 종목을 새로 더했거나 옛 스냅숏에 지수 보정 값이 없으면, 빈 짝만 지금 1년 값으로 채운다(있는 값·손 보정은 그대로).
    → 채운 짝 수."""
    base = active_baseline()
    if not base["snap"]:
        return 0
    n = len(L["dates"]) - 1
    lo = max(0, n - LOOKBACK)
    raw, _s = _pairs_window(L, lo, n, "raw")
    beta, _s2 = _pairs_window(L, lo, n, "beta")
    sid = base["snap"]["id"]
    done = 0
    c = _conn()
    try:
        with c:
            for key in dict.fromkeys(list(raw) + list(beta)):
                a, b = key
                old = base["pairs"].get(f"{a}|{b}")
                if old is None:
                    c.execute("INSERT INTO portfolio_corr_baseline (snap_id, a, b, rho, rho_beta, memo, updated_at) VALUES (?,?,?,?,?,?,?)",
                              (sid, a, b, raw.get(key), beta.get(key), None, None))
                    done += 1
                elif (old.get("rho") is None and raw.get(key) is not None) or (old.get("rho_beta") is None and beta.get(key) is not None):
                    c.execute("UPDATE portfolio_corr_baseline SET rho = COALESCE(rho, ?), rho_beta = COALESCE(rho_beta, ?) "
                              "WHERE snap_id = ? AND a = ? AND b = ?", (raw.get(key), beta.get(key), sid, a, b))
                    done += 1
            syms = list(dict.fromkeys(base["snap"]["symbols"] + L["tracked"]))
            if syms != base["snap"]["symbols"]:
                c.execute("UPDATE portfolio_corr_baseline_snap SET symbols = ? WHERE id = ?", (json.dumps(syms), sid))
    finally:
        c.close()
    return done


def run_daily(backfill: Optional[int] = None) -> dict:
    """매일 장 마감 뒤: 추적 종목 짝마다 최근 60·252거래일 상관(원래 · 지수 보정)을 portfolio_corr_daily 에.
    처음(또는 새 종목·새 보정 방식이 생기면) BACKFILL 거래일을 거슬러."""
    if not _lock.acquire(blocking=False):
        raise FinanceError("일일 상관 기록이 이미 도는 중입니다")
    try:
        STATE.update(running=True, error=None)
        syms = tracked_symbols()
        L = _load(syms, max(CORR_WINDOWS.values()) + BACKFILL + 2)
        use, dates = L["tracked"], L["dates"]
        if len(use) < 2:
            raise FinanceError("일봉을 받은 추적 종목이 둘이 안 됩니다")
        have = {(r["day"], r["window"]) for r in _q("SELECT DISTINCT day, window FROM portfolio_corr_daily")}
        seen_w = {w for _d, w in have}
        prev_syms = set((P._setting("popt_corr_at") or {}).get("symbols") or [])
        fresh = (not have) or bool(set(use) - prev_syms) or any(_wkey(w, a) not in seen_w for w in CORR_WINDOWS for a in ADJUST)
        back = backfill if backfill is not None else (BACKFILL if fresh else 5)
        rows, skipped = [], set()
        for k in range(back, -1, -1):
            end_i = len(dates) - 1 - k          # 날짜 인덱스, 마지막 수익률 = rets[end_i - 1]
            if end_i < 21:
                continue
            day = dates[end_i]
            for wk, win in CORR_WINDOWS.items():
                lo_ = max(0, end_i - win)
                if end_i - lo_ < 20:
                    continue
                for adj in ADJUST:
                    key = _wkey(wk, adj)
                    if (day, key) in have and k > 0 and not fresh:
                        continue
                    pairs, sk = _pairs_window(L, lo_, end_i, adj)
                    if k == 0:
                        skipped.update(sk)
                    for (a, b), r in pairs.items():
                        rows.append((day, key, a, b, r, end_i - lo_))
        c = _conn()
        try:
            with c:
                c.executemany("INSERT OR REPLACE INTO portfolio_corr_daily (day, window, a, b, rho, n_days) VALUES (?,?,?,?,?,?)", rows)
                c.execute("DELETE FROM portfolio_corr_daily WHERE day < date('now', ?)", (f"-{KEEP_DAYS} days",))
        finally:
            c.close()
        filled = 0
        if not active_baseline()["snap"]:   # 전제가 하나도 없으면 첫 기준을 자동으로 (병철이 언제든 다시 저장)
            try:
                snapshot_baseline("처음 기준(자동) — 이때의 1년 상관", "프로그램")
            except Exception as e:   # noqa: BLE001
                _health("warn", f"첫 전제 상관 자동 저장 실패: {e}")
        else:
            try:
                filled = _fill_baseline(L)
            except Exception as e:   # noqa: BLE001
                _health("warn", f"새 추적 종목 전제 채우기 실패: {e}")
        al = alerts()
        sent = None
        try:
            sent = notify_alerts(al)
        except Exception as e:   # noqa: BLE001 — 알림이 막혀도 기록은 끝남
            _health("warn", f"상관 경고 텔레그램 실패: {e}")
        errs = [f"일봉 없음: {s}" for s in L["dropped"]] + [f"지수 일봉 없음(지수 보정 못 함): {b}" for b in L["bench_missing"]]
        res = {"at": _now(), "day": datetime.now().strftime("%Y-%m-%d"), "last_end": dates[-1], "symbols": use,
               "dropped": L["dropped"], "rows": len(rows), "alerts": len(al["alerts"]), "telegram": sent,
               "adjust": al.get("adjust"), "beta_skipped": sorted(skipped), "baseline_filled": filled,
               "done": [{"added": len(rows)}], "errors": errs}
        P._set_setting("popt_corr_at", res)
        _health("info", f"일일 상관 {len(rows)}줄 · 경고 {len(al['alerts'])}")
        STATE.update(last=res)
        return res
    except Exception as e:
        STATE["error"] = f"{type(e).__name__}: {e}"
        _health("error", f"일일 상관 실패: {type(e).__name__} {e}")
        raise
    finally:
        STATE["running"] = False
        _lock.release()


def run_daily_background() -> None:
    if STATE["running"]:
        raise FinanceError("일일 상관 기록이 이미 도는 중입니다")

    def go():
        try:
            run_daily()
        except Exception:   # noqa: BLE001 — STATE 에 남음
            pass
    threading.Thread(target=go, name="popt-corr", daemon=True).start()


def daily_due() -> bool:
    now = datetime.now()
    if now.hour < RUN_HOUR:
        return False
    return (P._setting("popt_corr_at") or {}).get("day") != now.strftime("%Y-%m-%d")


def _daily_latest(window: str, adjust: str = "raw") -> tuple[Optional[str], dict]:
    w = _wkey(window, adjust)
    r = _q("SELECT MAX(day) AS d FROM portfolio_corr_daily WHERE window = ?", (w,))
    d = r[0]["d"] if r else None
    if not d:
        return None, {}
    return d, {f"{x['a']}|{x['b']}": x["rho"] for x in _q("SELECT a, b, rho FROM portfolio_corr_daily WHERE window = ? AND day = ?", (w, d))}


def pair_series(a: str, b: str, window: str = "60", days: int = 120, adjust: str = "raw") -> list[dict]:
    a, b = _pair(a, b)
    rows = _q("SELECT day, rho FROM portfolio_corr_daily WHERE a = ? AND b = ? AND window = ? ORDER BY day DESC LIMIT ?",
              (a, b, _wkey(window, adjust), days))
    return rows[::-1]


def alerts(window: str = "60", adjust: Optional[str] = None) -> dict:
    """전제 대비 이탈한 짝(= 비중 조절 검토 신호): |현재 − 전제| ≥ 0.25 또는 전제 음(−) → 현재 양(+).
    추적 종목 안의 짝만. adjust 를 안 주면 화면에서 고른 방식(기본 지수 보정)."""
    adjust = _adj(adjust)
    base = active_baseline(adjust)
    day, now = _daily_latest(window, adjust)
    _d2, mid = _daily_latest("252", adjust)
    track = set(tracked_symbols())
    out = []
    for key, p in base["pairs"].items():
        if p["a"] not in track or p["b"] not in track:
            continue
        r0, r1 = p["eff"], now.get(key)
        if r0 is None or r1 is None:
            continue
        d = r1 - r0
        flip = r0 < 0 < r1
        if abs(d) >= ALERT_DIFF or flip:
            why = []
            if abs(d) >= ALERT_DIFF:
                why.append(f"전제 {r0:+.2f} → 현재 {r1:+.2f} ({d:+.2f})")
            if flip:
                why.append("음(−)에서 양(+)으로 부호 반전 — 서로 받쳐 주던 짝이 같이 움직이기 시작")
            out.append({"a": p["a"], "b": p["b"], "base": round(r0, 3), "now": round(r1, 3), "mid": mid.get(key),
                        "diff": round(d, 3), "flip": flip, "manual": p["manual_eff"] is not None, "memo": p["memo"],
                        "why": " · ".join(why), "series": pair_series(p["a"], p["b"], window, 60, adjust)})
    out.sort(key=lambda x: (-int(x["flip"]), -abs(x["diff"])))
    return {"window": window, "adjust": adjust, "adjust_label": ADJUST[adjust], "day": day, "baseline": base["snap"],
            "alerts": out, "threshold": ALERT_DIFF}


def alert_lines(limit: int = 8) -> list[str]:
    """텔레그램·아침 신문 요약용 한 줄씩 (경고가 없으면 빈 목록)."""
    try:
        al = alerts()
    except Exception:   # noqa: BLE001
        return []
    if not al["alerts"]:
        return []
    lines = [f"⚠ 상관관계 전제 이탈 {len(al['alerts'])}짝 (최근 60거래일 · {al['adjust_label']}, {al['day']})"]
    for x in al["alerts"][:limit]:
        lines.append(f"· {x['a']}–{x['b']}: {x['why']}")
    return lines


def _tg_enabled() -> bool:
    v = (os.environ.get("CORR_ALERT_TELEGRAM") or "1").strip().lower()
    return v not in ("0", "off", "false", "no")


def notify_alerts(al: Optional[dict] = None) -> Optional[str]:
    """경고가 있고 텔레그램이 설정돼 있으면 하루 한 번(같은 짝 묶음이면 다시 안 보냄) 보낸다. → 'sent' | None."""
    al = al or alerts()
    if not al["alerts"] or not _tg_enabled():
        return None
    from app.modules.cloud import delivery
    if not delivery._token() or not delivery._chat():
        return None
    key = sorted(f"{x['a']}-{x['b']}" for x in al["alerts"]) + [al.get("adjust") or "raw"]
    last = P._setting("popt_corr_tg") or {}
    today = datetime.now().strftime("%Y-%m-%d")
    if last.get("day") == today or last.get("pairs") == key:
        return None
    text = "\n".join(alert_lines(12) + ["", "orchestra ③ 포트폴리오 구성 → 상관 전제 vs 현재에서 추이를 보세요 · 사거나 팔라는 뜻이 아닙니다"])
    delivery._tg("sendMessage", {"chat_id": delivery._chat(), "text": text[:3900], "disable_web_page_preview": True})
    P._set_setting("popt_corr_tg", {"day": today, "pairs": key, "at": _now()})
    return "sent"


def corr_view(view: str = "daily", window: str = "60", adjust: Optional[str] = None) -> dict:
    """화면 3단 탭: baseline(전제) | daily(현재) | diff(현재 − 전제). 행렬(위) + 비중 조절 신호(아래) + 기록 상태.
    행·열 = 추적 종목(병철이 고른 목록, 없으면 후보 전체)."""
    if view not in ("baseline", "daily", "diff"):
        raise FinanceError("view 는 baseline · daily · diff")
    if window not in CORR_WINDOWS:
        raise FinanceError(f"window 는 {list(CORR_WINDOWS)}")
    adjust = _adj(adjust)
    base = active_baseline(adjust)
    day, now = _daily_latest(window, adjust)
    track = tracked_symbols()
    seen = set()
    for k in list(now) + list(base["pairs"]):
        seen.update(k.split("|"))
    syms = [s for s in track if s in seen]
    missing = [s for s in track if s not in seen]
    n = len(syms)

    def val(i, j):
        if i == j:
            return 1.0 if view != "diff" else 0.0
        a, b = _pair(syms[i], syms[j])
        k = f"{a}|{b}"
        r0 = (base["pairs"].get(k) or {}).get("eff")
        r1 = now.get(k)
        if view == "baseline":
            return r0
        if view == "daily":
            return r1
        return round(r1 - r0, 3) if r0 is not None and r1 is not None else None
    M = [[val(i, j) for j in range(n)] for i in range(n)]
    memos = {k: {"memo": p["memo"], "manual": p["manual_eff"], "rho": p["rho_beta"] if adjust == "beta" else p["rho"]}
             for k, p in base["pairs"].items() if p["memo"] or p["manual_eff"] is not None}
    names = {}
    try:
        names = P._names(syms)
    except Exception:   # noqa: BLE001
        pass
    last_run = P._setting("popt_corr_at")
    return {"ok": True, "view": view, "window": window, "adjust": adjust, "adjust_label": ADJUST[adjust],
            "symbols": syms, "names": [names.get(s) or INDEX_NAMES.get(s) or s for s in syms],
            "matrix": M, "day": day, "baseline": base["snap"], "memos": memos, "alerts": alerts(window, adjust)["alerts"],
            "threshold": ALERT_DIFF, "last_run": last_run, "state": dict(STATE), "track": track_info(), "not_yet": missing,
            "beta_skipped": (last_run or {}).get("beta_skipped") or [],
            "reads": ("전제 상관 = 포트폴리오를 정할 때(스냅숏 버튼) 1년(252거래일) 수익률로 잰 짝마다의 상관 — 손으로 보정한 짝은 그 값. "
                      "현재 상관 = 매일 아침 최근 60거래일(단기)·252거래일(중기)로 새로 잰 값. "
                      "지수 보정 = 종목마다 '지수(미국 S&P 500 · 국내 코스피 200)와 함께 움직이는 몫'을 빼고 남은 움직임끼리 잰 상관 — "
                      "시장 전체가 같이 오르내려서 생기는 상관을 걷어 낸 '종목끼리의 고유한 관계'. 지수와 거의 똑같이 움직이는 인덱스 펀드는 여기서 빠짐. "
                      f"괴리 = 현재 − 전제. |괴리| ≥ {ALERT_DIFF} 또는 음→양 부호 반전이면 비중 조절 검토 신호(경고).")}


def meta() -> dict:
    return {"methods": METHODS, "defaults": {"min_weight": MIN_W * 100, "max_weight": MAX_W * 100, "index_min": settings()["index_min"] * 100,
                                              "div_target": None, "div_weight": 0.0, "trust": TRUST},
            "min_weight_range": [MIN_W_RANGE[0] * 100, MIN_W_RANGE[1] * 100], "settings": settings(),
            "default_pool": DEFAULT_INDEX_POOL, "index_names": INDEX_NAMES, "alert_diff": ALERT_DIFF, "windows": list(CORR_WINDOWS),
            "last": P._setting("popt_last"), "corr_at": P._setting("popt_corr_at"),
            "corr_settings": corr_settings(), "adjust_labels": ADJUST}
