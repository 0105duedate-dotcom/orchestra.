"""⑦ 포트폴리오 구성기 (v24, 병철 요청 2026-10-11) — 포트폴리오 이론으로 '적당한 변동성 · S&P 500 보다 덜 빠지는 하방 · S&P 500 + α 의 상단'.

병철이 정한 틀
- 고르는 곳: S&P 500 편입 종목 + 지수 펀드(SPY) + 미국 국채 ETF(BIL·SHY·IEF·TLT). 그 밖은 넣지 않는다.
- 하방: 바구니의 CVaR 95%(가장 나쁜 5% 날들의 평균 손실)가 S&P 500(SPY) CVaR 의 down 배 이하 (기본 1.0 = 'S&P 500 보다 더 빠지지 않게', 바꿀 수 있음).
- 상단: 기대 수익률이 S&P 500 기대 수익률 + excess %p (기본 3%p) 이상.
- 목표: 성향 3단계(안정·중간·공격) + 직접 조절.

계산 순서 (화면 '읽는 법'과 같은 순서) — 표준 라이브러리만
1. 일간 수익률: 모든 후보가 함께 거래된 날의 (오늘 종가 ÷ 어제 종가 − 1). 토스증권 수정주가 일봉.
2. 기대 수익률(수축 추정): 과거 평균만 믿으면 많이 오른 종목에 몰리고, 1년 평균은 장마다 크게 흔들린다(추정 오차). 그래서
   μᵢ = 무위험 + βᵢ × 시장 위험 프리미엄(erp, 기본 5%p) + trust × αᵢ  (αᵢ = 과거에 시장 몫보다 더 번 부분, trust 기본 0.4)
   S&P 500(SPY) 은 β = 1, α = 0 이라 기대 수익 = 무위험 + erp. 상단 목표 = 이 값 + excess.
3. 공분산: 일간 공분산 × 252, 대각 쪽으로 10% 당겨(수축) 숫자를 안정시킴.
4. 후보 줄이기: 섹터마다 (μ − 무위험) ÷ 변동성 이 높은 순으로 per_sector 개 + SPY + 국채 ETF.
5. 효율적 투자선: 위험 회피 정도 γ 를 바꿔 가며 '기대 수익 − γ/2 × 분산'이 가장 큰 비중을 구함
   (공매도 없음, 한 종목 최대 max_w, 지수 펀드·국채 ETF 는 fund_max, 섹터 최대 sector_max, 국채 최소 min_bond).
6. 점마다 과거 날들로 CVaR·최대 낙폭·하락 포착률을 재고, 하방 한도를 지키면서 상단 목표를 넘는 점 중 변동성이 가장 작은 점을 고름.
   목표를 못 넘으면 하방 한도 안에서 기대 수익이 가장 큰 점(목표 미달 표시), 하방 한도도 못 지키면 CVaR 가 가장 작은 점(한도 초과 표시).
7. 워크포워드 백테스트: 과거 lookback 으로 비중을 정하고 다음 63거래일(약 3개월)을 그대로 들고 가기를 되풀이 — 끼워 맞추기 확인용.

주의(화면 고정 문구): 과거 자료 계산일 뿐 추천이 아니다. 지금 S&P 500 편입 종목으로 과거를 돌리므로(생존 편향) 백테스트는 실제보다 좋게 나온다.
거래 비용·세금은 넣지 않았다. 계좌 정보는 쓰지 않는다(비교만 화면에서).
"""
import json
import math
import threading
import time
from datetime import date, datetime, timedelta
from typing import Optional

from app.core.db import get_conn
from app.modules.finance import collect
from app.modules.finance.collect import FinanceError

FUNDS = {
    "SPY": ("S&P 500 지수 펀드", "지수 펀드"),
    "BIL": ("미국채 1~3개월 (현금성)", "국채"),
    "SHY": ("미국채 1~3년", "국채"),
    "IEF": ("미국채 7~10년", "국채"),
    "TLT": ("미국채 20년 이상", "국채"),
}
BENCH = "SPY"
DATA_YEARS = 5.6               # 3년으로 정하고 2년 넘게 백테스트할 수 있게
LOOKBACK = {"1y": 252, "3y": 756, "5y": 1260}
SECTOR_KO = {
    "Information Technology": "정보기술", "Communication Services": "커뮤니케이션", "Consumer Discretionary": "경기소비재",
    "Consumer Staples": "필수소비재", "Energy": "에너지", "Financials": "금융", "Health Care": "헬스케어",
    "Industrials": "산업재", "Materials": "소재", "Real Estate": "부동산", "Utilities": "유틸리티",
}
PRESETS = {   # down = S&P 500 CVaR 의 몇 배까지, excess = S&P 500 + %p, max_w = 한 종목 최대, sector_max, min_bond = 국채 최소
    "안정": {"down": 0.75, "excess": 1.0, "max_w": 0.05, "sector_max": 0.25, "min_bond": 0.20, "trust": 0.3},
    "중간": {"down": 1.00, "excess": 3.0, "max_w": 0.08, "sector_max": 0.30, "min_bond": 0.00, "trust": 0.4},
    "공격": {"down": 1.25, "excess": 5.0, "max_w": 0.12, "sector_max": 0.40, "min_bond": 0.00, "trust": 0.5},
}
DEFAULTS = {**PRESETS["중간"], "vol_cap": None, "fund_max": 0.60, "per_sector": 5, "lookback": "3y", "min_hold": 0.005, "erp": 5.0,
            "include_index": True, "mdd_check": True, "pick": "safe"}
# include_index(v24.1): 지수 펀드(SPY)를 후보에 넣을까 — 빼면 '지수를 직접 사지 않고' 종목·국채로만 지수보다 덜 빠지고 더 버는 바구니를 찾음
# mdd_check: 하방에 최대 낙폭(고점 대비 가장 깊이 빠진 정도)도 S&P 500 × down 이하로 / pick: safe = 목표를 넘는 것 중 가장 덜 흔들림, max = 하방 안에서 가장 많이 버는 것
MIN_STOCKS = 30
NOT_ADVICE = ("과거 일봉으로 계산한 결과일 뿐 앞으로도 같다는 뜻이 아니며, 사거나 팔라는 추천이 아닙니다. "
              "지금의 S&P 500 편입 종목으로 과거를 계산해 생존 편향(그동안 빠진 종목이 없음)이 있고, 거래 비용·세금은 넣지 않았습니다.")

job = {"running": None, "done": 0, "total": 0, "errors": [], "started": None, "finished": None, "note": None}
_lock = threading.Lock()


def _setting(key, default=None):
    from app.modules.finance.store import get_setting
    return get_setting(key, default)


def _set_setting(key, value) -> None:
    from app.modules.finance.store import set_setting
    set_setting(key, value)


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def toss_sym(t: str) -> str:
    """위키 표의 BRK-B·BF-B → 토스 BRK.B·BF.B."""
    return t.replace("-", ".")


# ---------------------------------------------------------------- 고를 곳 (S&P 500 + 지수 펀드 + 국채)

def universe() -> list[dict]:
    from app.modules.finance.store import company_names
    rows = []
    conn = get_conn()
    try:
        rows = [dict(r) for r in conn.execute(
            "SELECT ticker, name, sector FROM fin_universe WHERE indexes LIKE '%S&P500%' ORDER BY ticker")]
    finally:
        conn.close()
    names = company_names([r["ticker"] for r in rows])
    out = [{"ticker": r["ticker"], "symbol": toss_sym(r["ticker"]), "name": names.get(r["ticker"]) or r["name"] or r["ticker"],
            "sector": r["sector"] or "업종 모름", "kind": "주식"} for r in rows]
    out += [{"ticker": t, "symbol": t, "name": n, "sector": k, "kind": k} for t, (n, k) in FUNDS.items()]
    return out


def data_status() -> dict:
    """후보 종목 일봉이 얼마나 받아져 있나."""
    uni = universe()
    syms = [u["symbol"].upper() for u in uni]
    have = {}
    conn = get_conn()
    try:
        for r in conn.execute("SELECT symbol, MIN(date) AS a, MAX(date) AS b, COUNT(*) AS n FROM fin_ohlc GROUP BY symbol"):
            have[r["symbol"]] = (r["a"], r["b"], r["n"])
    finally:
        conn.close()
    want_from = (date.today() - timedelta(days=int(365.25 * (DATA_YEARS - 0.3)))).isoformat()
    full = sum(1 for s in syms if s in have and have[s][0] <= want_from)
    some = sum(1 for s in syms if s in have)
    last = _setting("opt_universe_at") or {}
    return {"total": len(syms), "stocks": len(syms) - len(FUNDS), "full": full, "some": some,
            "running": job["running"] == "data", "done": job["done"], "of": job["total"],
            "last": last, "universe_empty": len(syms) == len(FUNDS)}


def refresh_data(force: bool = False) -> dict:
    """S&P 500 종목 + 지수 펀드 + 국채 ETF 일봉을 DATA_YEARS 해까지 받는다 (처음 15~25분, 그다음은 하루 한 번 최근 것만)."""
    from app.modules.finance import portfolio
    uni = universe()
    if len(uni) == len(FUNDS):
        raise FinanceError("S&P 500 편입 목록을 아직 못 받았습니다 — 금융 탭 [지금 새로 받기](지수 편입 목록)를 먼저 해 주세요.")
    if not _lock.acquire(blocking=False):
        raise FinanceError("이미 받는 중이거나 계산 중입니다.")
    try:
        job.update(running="data", done=0, total=len(uni), errors=[], started=_now(), finished=None, note=None)
        for u in uni:
            try:
                r = portfolio.ensure_ohlc(u["symbol"], DATA_YEARS, force)
                if r["error"] and not r["rows"]:
                    job["errors"].append(f"{u['ticker']}: {r['error']}")
            except FinanceError as e:
                job["errors"].append(f"{u['ticker']}: {e}")
            except Exception as e:
                job["errors"].append(f"{u['ticker']}: {type(e).__name__} {e}")
            job["done"] += 1
        _set_setting("opt_universe_at", {"at": _now(), "n": len(uni), "errors": job["errors"][:30], "n_errors": len(job["errors"])})
        return {"count": job["done"], "errors": job["errors"][:30]}
    finally:
        job.update(running=None, finished=_now())
        _lock.release()


def refresh_data_background(force: bool = False) -> None:
    if job["running"]:
        raise FinanceError(f"이미 {'받는' if job['running'] == 'data' else '계산하는'} 중입니다.")
    if len(universe()) == len(FUNDS):
        raise FinanceError("S&P 500 편입 목록을 아직 못 받았습니다 — 금융 탭 [지금 새로 받기]를 먼저 해 주세요.")

    def go():
        try:
            refresh_data(force)
        except Exception as e:
            job["note"] = f"{type(e).__name__}: {e}"
    threading.Thread(target=go, name="optimizer-data", daemon=True).start()


def nightly() -> dict:
    """scheduler 가 하루 한 번: 한 번이라도 받은 적 있으면 최근 것만 이어 받음 (처음 받기는 화면 버튼으로)."""
    if not _setting("opt_universe_at"):
        return {"skipped": "아직 처음 받기를 하지 않음", "errors": []}
    return refresh_data()


# ---------------------------------------------------------------- 자료 → 수익률

def _load_closes(symbols: list[str], since: str) -> dict[str, dict]:
    out: dict[str, dict] = {s: {} for s in symbols}
    conn = get_conn()
    try:
        for i in range(0, len(symbols), 400):
            part = symbols[i:i + 400]
            q = f"SELECT symbol, date, close FROM fin_ohlc WHERE date >= ? AND symbol IN ({','.join('?' * len(part))})"
            for r in conn.execute(q, [since, *part]):
                out[r["symbol"]][r["date"]] = r["close"]
    finally:
        conn.close()
    return out


def _risk_free() -> tuple[float, str]:
    conn = get_conn()
    try:
        r = conn.execute("SELECT date, close FROM fin_ohlc WHERE symbol = 'FRED:DGS3MO' ORDER BY date DESC LIMIT 1").fetchone()
    finally:
        conn.close()
    if r and 0 <= r["close"] <= 20:
        return r["close"] / 100, f"무위험 = 미국채 3개월 {r['close']:.2f}% ({r['date']}, FRED)"
    return 0.04, "무위험 수익률 자료가 없어 4% 로 둠"


def _returns(closes: dict[str, dict], symbols: list[str], dates: list[str]) -> tuple[list[str], list[list[float]], list[str]]:
    """dates(SPY 거래일) 기준 일간 수익률. 95% 이상 날짜가 있는 종목만, 빈 날은 앞 값으로 채움."""
    keep, rets, dropped = [], [], []
    for s in symbols:
        c = closes.get(s) or {}
        have = sum(1 for d in dates if d in c)
        if have < 0.95 * len(dates) or dates[0] not in c and not any(d in c for d in dates[:5]):
            dropped.append(s)
            continue
        seq, last = [], None
        for d in dates:
            v = c.get(d, last)
            seq.append(v)
            last = v if v is not None else last
        if seq[0] is None:
            first = next(v for v in seq if v is not None)
            seq = [first if v is None else v for v in seq]
        keep.append(s)
        rets.append([seq[t] / seq[t - 1] - 1 for t in range(1, len(seq))])
    return keep, rets, dropped


def _mean(x):
    return sum(x) / len(x)


def _cvar(r: list[float], q: float = 0.05) -> float:
    """가장 나쁜 q 비율 날들의 평균 손실(양수 %)."""
    s = sorted(r)
    k = max(1, int(len(s) * q))
    return -_mean(s[:k]) * 100


def _mdd(r: list[float]) -> float:
    v, peak, dd = 1.0, 1.0, 0.0
    for x in r:
        v *= 1 + x
        peak = max(peak, v)
        dd = min(dd, v / peak - 1)
    return -dd * 100


def _capture(rp: list[float], rm: list[float]) -> tuple[Optional[float], Optional[float]]:
    dn = [(a, b) for a, b in zip(rp, rm) if b < 0]
    up = [(a, b) for a, b in zip(rp, rm) if b > 0]
    d = _mean([a for a, _ in dn]) / _mean([b for _, b in dn]) * 100 if dn else None
    u = _mean([a for a, _ in up]) / _mean([b for _, b in up]) * 100 if up else None
    return d, u


def _scen_stats(rp: list[float], rm: list[float]) -> dict:
    d, u = _capture(rp, rm)
    sd = math.sqrt(sum((x - _mean(rp)) ** 2 for x in rp) / (len(rp) - 1))
    return {"hist_ret": round(((1 + _mean(rp)) ** 252 - 1) * 100, 2), "vol": round(sd * math.sqrt(252) * 100, 2),
            "cvar": round(_cvar(rp), 3), "mdd": round(_mdd(rp), 2),
            "down_cap": round(d, 1) if d is not None else None, "up_cap": round(u, 1) if u is not None else None}


TOLERANCE_BAND = 1.2   # 경계 = S&P 500 의 1.2배까지 (병철 2026-10-11: 기준은 S&P 500 이하)


def tolerance(rp: list[float], rm: list[float]) -> dict:
    """감당 가능한 변동성 판정 (v26, 병철 요청 2026-10-11 '기준은 S&P 500'). rp = 바구니 일간 수익률, rm = SPY 같은 날 수익률.
    상한 = S&P 500 의 연 변동성·최대 낙폭 (배수 1.0). 안 = 둘 다 이하, 경계 = 둘 다 TOLERANCE_BAND 배 이하, 초과 = 그 밖.
    샤프·칼마는 무위험 0 으로 단순 계산(참고용). 추천 아님."""
    p, m = _scen_stats(rp, rm), _scen_stats(rm, rm)
    ann_ret = p["hist_ret"]
    sharpe = round(ann_ret / p["vol"], 2) if p["vol"] else None
    calmar = round(ann_ret / p["mdd"], 2) if p["mdd"] else None
    v_r = p["vol"] / m["vol"] if m["vol"] else None
    d_r = p["mdd"] / m["mdd"] if m["mdd"] else None
    if v_r is not None and d_r is not None and v_r <= 1.0 and d_r <= 1.0:
        verdict = "안"
    elif v_r is not None and d_r is not None and v_r <= TOLERANCE_BAND and d_r <= TOLERANCE_BAND:
        verdict = "경계"
    else:
        verdict = "초과"
    return {"vol": p["vol"], "mdd": p["mdd"], "cvar": p["cvar"], "hist_ret": ann_ret,
            "sharpe": sharpe, "calmar": calmar,
            "spy_vol": m["vol"], "spy_mdd": m["mdd"], "vol_ratio": round(v_r, 2) if v_r else None,
            "mdd_ratio": round(d_r, 2) if d_r else None, "verdict": verdict,
            "verdict_text": f"연 변동성 {p['vol']:.1f}% (S&P 500 {m['vol']:.1f}%), 최대 낙폭 {p['mdd']:.1f}% (S&P 500 {m['mdd']:.1f}%) → {verdict}"}


# ---------------------------------------------------------------- 최적화

def _project(v: list[float], caps: list[float]) -> list[float]:
    """합 1, 0 ≤ wᵢ ≤ capᵢ 인 비중 중 v 에 가장 가까운 것 (w = clip(v − τ, 0, cap), τ 이분법)."""
    lo, hi = min(v) - max(caps) - 1, max(v) + 1
    for _ in range(70):
        tau = (lo + hi) / 2
        if sum(min(max(x - tau, 0.0), c) for x, c in zip(v, caps)) > 1:
            lo = tau
        else:
            hi = tau
    w = [min(max(x - (lo + hi) / 2, 0.0), c) for x, c in zip(v, caps)]
    s = sum(w)
    return [x / s for x in w] if s > 0 else [1 / len(v)] * len(v)


def _repair(w: list[float], caps: list[float], groups: list[str], sector_max: float, bond_idx: list[int], min_bond: float) -> list[float]:
    """섹터 최대·국채 최소를 맞춤: 넘친 섹터는 줄이고 남는 몫은 다른 자산에 비중대로 나눔 (몇 번 되풀이)."""
    n = len(w)
    w = w[:]
    for _ in range(8):
        changed = False
        tot = {}
        for i, g in enumerate(groups):
            if g not in ("지수 펀드", "국채"):
                tot[g] = tot.get(g, 0.0) + w[i]
        spare = 0.0
        over = {g for g, t in tot.items() if t > sector_max + 1e-9}
        for g in over:
            f = sector_max / tot[g]
            for i in range(n):
                if groups[i] == g:
                    spare += w[i] * (1 - f)
                    w[i] *= f
            changed = True
        if bond_idx and min_bond > 0:
            b = sum(w[i] for i in bond_idx)
            if b < min_bond - 1e-9:
                need = min_bond - b
                if b > 0:
                    for i in bond_idx:
                        w[i] += need * w[i] / b
                else:
                    for i in bond_idx:
                        w[i] += need / len(bond_idx)
                spare -= need
                changed = True
        if abs(spare) > 1e-12:
            room = [i for i in range(n) if groups[i] not in over and (spare < 0 or w[i] < caps[i])
                    and not (spare < 0 and i in bond_idx and min_bond > 0)]
            base = sum(w[i] for i in room) or 1.0
            for i in room:
                w[i] = min(max(w[i] + spare * (w[i] / base if base else 1 / len(room)), 0.0), caps[i])
        s = sum(w)
        w = [x / s for x in w] if s > 0 else w
        if not changed:
            break
    return w


def _solve(mu, S, caps, groups, gamma, w0, sector_max, bond_idx, min_bond, iters=260):
    """'기대 수익 − γ/2 × 분산' 이 가장 큰 비중 (가속 투영 경사 상승, 매번 제약 안으로 되돌림)."""
    n = len(mu)
    lip = max(gamma * max(sum(abs(x) for x in row) for row in S), 1e-6)
    step = 1.0 / lip
    w = w0[:]
    y, tk = w[:], 1.0
    for _ in range(iters):
        sy = [sum(a * b for a, b in zip(S[i], y)) for i in range(n)]
        v = [y[i] + step * (mu[i] - gamma * sy[i]) for i in range(n)]
        wn = _repair(_project(v, caps), caps, groups, sector_max, bond_idx, min_bond)
        tn = (1 + math.sqrt(1 + 4 * tk * tk)) / 2
        y = [wn[i] + (tk - 1) / tn * (wn[i] - w[i]) for i in range(n)]
        if max(abs(a - b) for a, b in zip(wn, w)) < 1e-8:
            w = wn
            break
        w, tk = wn, tn
    return w


def _prep(p: dict, end: Optional[str] = None) -> dict:
    """lookback 창의 수익률·기대 수익률·공분산·후보까지. end = 이 날짜까지만 씀(백테스트)."""
    uni = universe()
    if len(uni) == len(FUNDS):
        raise FinanceError("S&P 500 편입 목록이 아직 없습니다 — 금융 탭 [지금 새로 받기]를 먼저.")
    n_days = LOOKBACK[p["lookback"]]
    since = (date.fromisoformat(end) if end else date.today()) - timedelta(days=int(n_days / 252 * 366) + 20)
    syms = [u["symbol"].upper() for u in uni]
    closes = _load_closes(syms, since.isoformat())
    bench = closes.get(BENCH) or {}
    dates = sorted(d for d in bench if not end or d <= end)[-(n_days + 1):]
    if len(dates) < 120:
        raise FinanceError("S&P 500(SPY) 일봉이 모자랍니다 — [후보 일봉 받기]를 먼저 해 주세요.")
    meta = {u["symbol"].upper(): u for u in uni}
    keep, rets, dropped = _returns(closes, syms, dates)
    if BENCH not in keep:
        raise FinanceError("SPY 수익률을 만들 수 없습니다")
    rm = rets[keep.index(BENCH)]
    rf, rf_note = _risk_free()
    mu_m = _mean(rm) * 252
    var_m = sum((x - _mean(rm)) ** 2 for x in rm) / (len(rm) - 1)
    stats = []
    for s, r in zip(keep, rets):
        m = _mean(r)
        cov_m = sum((a - m) * (b - _mean(rm)) for a, b in zip(r, rm)) / (len(r) - 1)
        beta = cov_m / var_m if var_m else 1.0
        hist = m * 252
        alpha = hist - rf - beta * (mu_m - rf)          # 과거에 시장 몫(β)보다 더 번(덜 번) 부분
        prior = rf + beta * p["erp"] / 100               # 시장 모형: 무위험 + β × 시장 위험 프리미엄
        mu = prior + p["trust"] * alpha
        sd = math.sqrt(sum((x - m) ** 2 for x in r) / (len(r) - 1)) * math.sqrt(252)
        stats.append({"s": s, "hist": hist, "prior": prior, "alpha": alpha, "mu": mu, "beta": beta, "vol": sd,
                      "score": (mu - rf) / sd if sd else 0, "kind": meta[s]["kind"], "sector": meta[s]["sector"]})
    # 후보 줄이기: 섹터마다 점수 높은 순 per_sector 개 + 지수 펀드·국채 전부
    by_sec: dict[str, list] = {}
    for st in stats:
        if st["kind"] == "주식":
            by_sec.setdefault(st["sector"], []).append(st)
    cand = [st for st in stats if st["kind"] != "주식" and (p["include_index"] or st["s"] != BENCH)]
    n_stocks = sum(1 for st in stats if st["kind"] == "주식")
    if n_stocks < MIN_STOCKS:
        raise FinanceError(f"일봉이 있는 S&P 500 종목이 {n_stocks}개뿐입니다 — [후보 일봉 받기]가 끝난 뒤 계산해 주세요 (처음 15~25분)")
    for sec, lst in by_sec.items():
        cand += sorted(lst, key=lambda x: -x["score"])[:p["per_sector"]]
    idx = {s: i for i, s in enumerate(keep)}
    R = [rets[idx[c["s"]]] for c in cand]
    T = len(rm)
    means = [_mean(r) for r in R]
    dev = [[x - m for x in r] for r, m in zip(R, means)]
    n = len(cand)
    S = [[0.0] * n for _ in range(n)]
    for i in range(n):
        for j in range(i, n):
            v = sum(a * b for a, b in zip(dev[i], dev[j])) / (T - 1) * 252
            S[i][j] = S[j][i] = v
    for i in range(n):            # 대각 쪽으로 10% 수축
        for j in range(n):
            if i != j:
                S[i][j] *= 0.9
    mu_spy = rf + p["erp"] / 100                      # S&P 500 기대 수익 = 무위험 + 시장 위험 프리미엄 (과거 1년 평균처럼 크게 흔들리지 않게)
    return {"cand": cand, "R": R, "rm": rm, "S": S, "dates": dates, "rf": rf, "rf_note": rf_note, "mu_m": mu_spy, "hist_m": mu_m,
            "n_universe": len(keep), "n_stocks": n_stocks, "n_stocks_total": sum(1 for u in uni if u["kind"] == "주식"),
            "dropped": dropped, "meta": meta}


def _evaluate(w, d) -> dict:
    mu = sum(wi * c["mu"] for wi, c in zip(w, d["cand"]))
    var = sum(w[i] * sum(d["S"][i][j] * w[j] for j in range(len(w))) for i in range(len(w)))
    T = len(d["rm"])
    rp = [sum(w[i] * d["R"][i][t] for i in range(len(w)) if w[i] > 0) for t in range(T)]
    return {"exp_ret": round(mu * 100, 2), "exp_vol": round(math.sqrt(max(var, 0)) * 100, 2), **_scen_stats(rp, d["rm"]), "_rp": rp}


def _params(params: Optional[dict]) -> dict:
    """기본값 ← 성향(preset) ← 화면에서 직접 바꾼 값 순으로 덮음. 범위를 벗어난 값은 막음."""
    params = {k: v for k, v in (params or {}).items() if v is not None}
    p = {**DEFAULTS, **PRESETS.get(params.get("preset") or "중간", {}), **params}
    # 성향 없이 막대를 직접 맞춰 보냈으면 '직접' (전에는 '중간'으로 적혀 직접 바꾼 조건이 반영 안 된 것처럼 보였음)
    p["preset"] = params.get("preset") or ("직접" if any(k in params for k in PRESETS["중간"]) else "중간")
    lim = {"down": (0.3, 2.0), "excess": (-5.0, 15.0), "max_w": (0.02, 0.5), "sector_max": (0.1, 1.0), "min_bond": (0.0, 0.8),
           "trust": (0.0, 1.0), "fund_max": (0.1, 1.0), "per_sector": (2, 12), "erp": (0.0, 10.0)}
    for k, (a, b) in lim.items():
        p[k] = min(max(float(p[k]), a), b)
    p["per_sector"] = int(p["per_sector"])
    p["include_index"] = bool(p["include_index"]) if not isinstance(p["include_index"], str) else p["include_index"] not in ("0", "false", "False")
    p["mdd_check"] = bool(p["mdd_check"]) if not isinstance(p["mdd_check"], str) else p["mdd_check"] not in ("0", "false", "False")
    if p["pick"] not in ("safe", "max"):
        p["pick"] = "safe"
    if p.get("vol_cap") is not None:
        p["vol_cap"] = min(max(float(p["vol_cap"]), 3.0), 80.0)
    return p


def optimize(params: Optional[dict] = None, d: Optional[dict] = None, frontier_points: int = 14) -> dict:
    p = _params(params)
    if p["lookback"] not in LOOKBACK:
        raise FinanceError(f"lookback 은 {list(LOOKBACK)} 중 하나")
    d = d or _prep(p)
    cand = d["cand"]
    n = len(cand)
    groups = [c["sector"] if c["kind"] == "주식" else c["kind"] for c in cand]
    caps = [p["max_w"] if c["kind"] == "주식" else p["fund_max"] for c in cand]
    bond_idx = [i for i, c in enumerate(cand) if c["kind"] == "국채"]
    mu = [c["mu"] for c in cand]
    spy = _scen_stats(d["rm"], d["rm"])
    spy.update(exp_ret=round(d["mu_m"] * 100, 2), hist_mean=round(d["hist_m"] * 100, 2))
    target_ret = d["mu_m"] * 100 + p["excess"]
    cvar_lim = spy["cvar"] * p["down"]
    mdd_lim = spy["mdd"] * p["down"] if p["mdd_check"] else None
    vol_lim = p["vol_cap"]

    def ok_down(e):
        return (e["cvar"] <= cvar_lim + 1e-9 and (mdd_lim is None or e["mdd"] <= mdd_lim + 1e-9)
                and (vol_lim is None or e["vol"] <= vol_lim + 1e-9))

    gammas = [10 ** (-0.6 + 3.2 * k / (frontier_points - 1)) for k in range(frontier_points)][::-1]
    w = _project([1 / n] * n, caps)
    pts = []
    for g in gammas:                        # 위험을 많이 싫어하는 쪽(γ 큼)부터 → 점점 공격적으로, 앞 답에서 이어 풂
        w = _solve(mu, d["S"], caps, groups, g, w, p["sector_max"], bond_idx, p["min_bond"])
        e = _evaluate(w, d)
        pts.append({"gamma": g, "w": w[:], **e})
    # 하방 한도 경계를 더 촘촘히 (이웃한 두 점 사이 이분)
    for k in range(len(pts) - 1):
        a, b = pts[k], pts[k + 1]
        if ok_down(a) and not ok_down(b):
            lo, hi, wl = a["gamma"], b["gamma"], a["w"]
            for _ in range(5):
                mid = math.sqrt(lo * hi)
                wm = _solve(mu, d["S"], caps, groups, mid, wl, p["sector_max"], bond_idx, p["min_bond"])
                em = _evaluate(wm, d)
                pts.append({"gamma": mid, "w": wm, **em})
                if ok_down(em):
                    lo, wl = mid, wm
                else:
                    hi = mid
            break
    feas = [x for x in pts if ok_down(x)]
    hit = [x for x in feas if x["exp_ret"] >= target_ret - 1e-9]
    down_txt = "CVaR" + (" · 최대 낙폭" if mdd_lim is not None else "")
    if hit and p["pick"] == "max":
        best, verdict = max(hit, key=lambda x: x["exp_ret"]), "목표 달성"
        why = f"하방 한도({down_txt} ≤ S&P 500 × {p['down']:.2f}) 안에서 기대 수익이 가장 큰 것"
    elif hit:
        best, verdict = min(hit, key=lambda x: x["exp_vol"]), "목표 달성"
        why = f"하방 한도({down_txt} ≤ S&P 500 × {p['down']:.2f}) 안에서 상단 목표(S&P 500 + {p['excess']:.1f}%p)를 넘는 비중 중 변동성이 가장 작은 것"
    elif feas:
        best, verdict = max(feas, key=lambda x: x["exp_ret"]), "상단 목표 미달"
        why = (f"하방 한도({down_txt} ≤ S&P 500 × {p['down']:.2f})를 지키면서 낼 수 있는 기대 수익이 S&P 500 + "
               f"{max(feas, key=lambda x: x['exp_ret'])['exp_ret'] - d['mu_m'] * 100:.1f}%p 가 최대 — 하방 한도를 넓히거나 목표를 낮추세요")
    else:
        best, verdict = min(pts, key=lambda x: x["cvar"]), "하방 한도 초과"
        why = "제약 안에서 만들 수 있는 가장 덜 빠지는 비중도 하방 한도를 넘습니다 — 국채 최소·하방 배수를 바꿔 보세요"
    def tidy(w0):
        """아주 작은 비중은 빼고 다시 나눔 → 상한·섹터·국채 다시 맞춤."""
        wb = [x if x >= p["min_hold"] else 0.0 for x in w0]
        s = sum(wb)
        wb = [x / s for x in wb]
        on = [i for i in range(n) if wb[i] > 0]                 # 남긴 종목 안에서만 상한을 다시 맞춤(뺀 종목이 되살아나지 않게)
        sub = _project([wb[i] for i in on], [caps[i] for i in on])
        wb = [0.0] * n
        for k, i in enumerate(on):
            wb[i] = sub[k]
        wb = _repair(wb, caps, groups, p["sector_max"], bond_idx, p["min_bond"])
        wb = [x if x >= 1e-4 else 0.0 for x in wb]
        s = sum(wb)
        return [x / s for x in wb]

    wb = tidy(best["w"])
    ev = _evaluate(wb, d)
    if verdict != "하방 한도 초과" and not ok_down(ev):
        # 정리하다 하방 한도를 살짝 넘으면(경계에 붙은 점일 때) 한 칸씩 덜 공격적인 점으로 물러남
        pool = hit if verdict == "목표 달성" else feas
        lower = sorted((x for x in pool if x is not best and x["exp_ret"] < best["exp_ret"]), key=lambda x: -x["exp_ret"])
        rest = sorted((x for x in pool if x is not best and x not in lower), key=lambda x: x["cvar"])
        for x in lower + rest:
            w2 = tidy(x["w"])
            e2 = _evaluate(w2, d)
            if ok_down(e2):
                wb, ev = w2, e2
                break
    rp = ev.pop("_rp")
    var = ev["exp_vol"] ** 2 / 1e4
    S = d["S"]
    holds = []
    for i, c in enumerate(cand):
        if wb[i] <= 0:
            continue
        rc = wb[i] * sum(S[i][j] * wb[j] for j in range(n)) / var * 100 if var else None
        m = d["meta"][c["s"]]
        holds.append({"symbol": c["s"], "ticker": m["ticker"], "name": m["name"], "sector": c["sector"],
                      "sector_ko": SECTOR_KO.get(c["sector"], c["sector"]), "kind": c["kind"],
                      "w": round(wb[i] * 100, 2), "mu": round(c["mu"] * 100, 2), "hist": round(c["hist"] * 100, 2), "alpha": round(c["alpha"] * 100, 2),
                      "beta": round(c["beta"], 2), "vol": round(c["vol"] * 100, 1), "rc": round(rc, 1) if rc is not None else None})
    holds.sort(key=lambda x: -x["w"])
    sectors = {}
    for h in holds:
        k = h["sector_ko"] if h["kind"] == "주식" else h["kind"]
        sectors[k] = round(sectors.get(k, 0) + h["w"], 2)
    sectors = dict(sorted(((k, v) for k, v in sectors.items() if v > 0), key=lambda kv: -kv[1]))
    front = sorted(({"exp_vol": x["exp_vol"], "exp_ret": x["exp_ret"], "cvar": x["cvar"], "mdd": x["mdd"],
                     "ok": ok_down(x), "hit": ok_down(x) and x["exp_ret"] >= target_ret} for x in pts), key=lambda x: x["exp_vol"])
    spy_vol = math.sqrt(S[[c["s"] for c in cand].index(BENCH)][[c["s"] for c in cand].index(BENCH)]) * 100 if BENCH in [c["s"] for c in cand] else spy["vol"]
    goal = {   # 병철의 목표: 지수보다 덜 빠지고(하방) 더 번다(상단)
        "less_drop": ev["cvar"] <= spy["cvar"] + 1e-9 and ev["mdd"] <= spy["mdd"] + 1e-9,
        "more_earn": ev["exp_ret"] >= spy["exp_ret"] + p["excess"] - 1e-9,
        "beat_index_hist": ev["hist_ret"] > spy["hist_ret"],
    }
    cov_ratio = d["n_stocks"] / max(d["n_stocks_total"], 1)
    warn = (f"S&P 500 {d['n_stocks_total']}종목 중 일봉이 있는 {d['n_stocks']}종목으로만 계산했습니다 — [후보 일봉 받기]를 끝내면 결과가 달라집니다"
            if cov_ratio < 0.8 else None)
    return {
        "goal": goal, "warning": warn,
        "params": {k: p[k] for k in ("preset", "down", "excess", "max_w", "sector_max", "min_bond", "trust", "vol_cap", "fund_max", "per_sector", "lookback", "erp",
                                        "include_index", "mdd_check", "pick") if k in p},
        "window": {"start": d["dates"][0], "end": d["dates"][-1], "days": len(d["rm"])},
        "rf": round(d["rf"] * 100, 2), "rf_note": d["rf_note"],
        "spy": {**spy, "exp_vol": round(spy_vol, 2)},
        "target": {"ret": round(target_ret, 2), "cvar": round(cvar_lim, 3), "mdd": round(mdd_lim, 2) if mdd_lim is not None else None, "vol": vol_lim},
        "verdict": verdict, "why": why, "result": ev, "holdings": holds, "sectors": sectors,
        "n_holdings": len(holds), "frontier": front,
        "universe": {"n": d["n_universe"], "candidates": n, "dropped": len(d["dropped"]), "stocks": d["n_stocks"], "stocks_total": d["n_stocks_total"],
                     "index_fund": p["include_index"]},
        "not_advice": NOT_ADVICE, "at": _now(),
        "curve": _curve(rp, d["rm"], d["dates"]),
    }


def _curve(rp, rm, dates, step: int = 3) -> dict:
    a, b, va, vb = [], [], 100.0, 100.0
    out_d = []
    for t, (x, y) in enumerate(zip(rp, rm)):
        va *= 1 + x
        vb *= 1 + y
        if t % step == 0 or t == len(rp) - 1:
            out_d.append(dates[t + 1])
            a.append(round(va, 2))
            b.append(round(vb, 2))
    return {"dates": out_d, "port": a, "spy": b}


def run_optimize(params: dict) -> dict:
    if job["running"] == "data":
        raise FinanceError("후보 일봉을 받는 중입니다 — 끝난 뒤 계산해 주세요 (진행률은 화면 위).")
    t0 = time.time()
    r = optimize(params)
    r["took_s"] = round(time.time() - t0, 1)
    _set_setting("opt_last", r)
    return r


# ---------------------------------------------------------------- 워크포워드 백테스트

def backtest(params: dict, years: float = 2.0, hold: int = 63) -> dict:
    """lookback 으로 비중을 정하고 다음 hold 거래일 동안 그대로 들고 감(값이 변하는 대로 비중도 흘러감) → 되풀이."""
    p = _params(params)
    uni = universe()
    syms = [u["symbol"].upper() for u in uni]
    n_look = LOOKBACK[p["lookback"]]
    since = (date.today() - timedelta(days=int((years + n_look / 252) * 366) + 30)).isoformat()
    closes = _load_closes(syms, since)
    alld = sorted(closes.get(BENCH) or {})
    start_i = len(alld) - int(years * 252)
    if start_i < n_look:
        raise FinanceError(f"자료가 모자랍니다 — lookback {p['lookback']} + 백테스트 {years}년이 필요 (SPY {len(alld)}거래일 있음)")
    reb = list(range(start_i, len(alld) - 5, hold))
    va = vb = 100.0
    curve_d, curve_a, curve_b, rp_all, rm_all, steps = [], [], [], [], [], []
    job.update(total=len(reb), done=0)
    for k, i0 in enumerate(reb):
        end = alld[i0]
        d = _prep(p, end=end)
        r = optimize(p, d=d, frontier_points=10)
        w = {h["symbol"]: h["w"] / 100 for h in r["holdings"]}
        i1 = min(i0 + hold, len(alld) - 1)
        seg = alld[i0:i1 + 1]
        seg_a, seg_b = [], []
        # 들고 가기: 종목마다 시작 금액 = 비중, 매일 그 종목 값만큼 변함
        val = dict(w)
        prev_total = 1.0
        for t in range(1, len(seg)):
            for s in val:
                c0 = closes.get(s, {}).get(seg[t - 1])
                c1 = closes.get(s, {}).get(seg[t])
                if c0 and c1:
                    val[s] *= c1 / c0
            tot = sum(val.values())
            ra = tot / prev_total - 1
            prev_total = tot
            rb = closes[BENCH][seg[t]] / closes[BENCH][seg[t - 1]] - 1
            va *= 1 + ra
            vb *= 1 + rb
            rp_all.append(ra)
            rm_all.append(rb)
            seg_a.append(ra)
            seg_b.append(rb)
            curve_d.append(seg[t])
            curve_a.append(round(va, 2))
            curve_b.append(round(vb, 2))
        ta = (math.prod(1 + x for x in seg_a) - 1) * 100 if seg_a else 0.0
        tb = (math.prod(1 + x for x in seg_b) - 1) * 100 if seg_b else 0.0
        steps.append({"date": end, "verdict": r["verdict"], "n": r["n_holdings"], "exp_ret": r["result"]["exp_ret"],
                      "seg_ret": round(ta, 2), "seg_spy": round(tb, 2), "seg_mdd": round(_mdd(seg_a), 2) if seg_a else 0, "seg_mdd_spy": round(_mdd(seg_b), 2) if seg_b else 0,
                      "spy_exp": r["spy"]["exp_ret"], "top": [f"{h['ticker']} {h['w']:.0f}%" for h in r["holdings"][:5]],
                      "bond": round(sum(h["w"] for h in r["holdings"] if h["kind"] == "국채"), 1)})
        job["done"] = k + 1
    stp = _scen_stats(rp_all, rm_all)
    sts = _scen_stats(rm_all, rm_all)
    thin = max(1, len(curve_d) // 300)
    ns = max(len(steps), 1)
    goal = {"less_drop": stp["mdd"] <= sts["mdd"] and stp["cvar"] <= sts["cvar"], "more_earn": va > vb,
            "win_ret": round(sum(1 for x in steps if x["seg_ret"] > x["seg_spy"]) / ns * 100),
            "win_drop": round(sum(1 for x in steps if x["seg_mdd"] <= x["seg_mdd_spy"]) / ns * 100),
            "win_down_months": round(sum(1 for x in steps if x["seg_spy"] < 0 and x["seg_ret"] > x["seg_spy"]) / max(sum(1 for x in steps if x["seg_spy"] < 0), 1) * 100)
            if any(x["seg_spy"] < 0 for x in steps) else None}
    out = {"goal": goal, "params": r["params"], "years": years, "hold": hold, "rebalances": len(reb),
           "port": {**stp, "total": round(va - 100, 2)}, "spy": {**sts, "total": round(vb - 100, 2)},
           "curve": {"dates": curve_d[::thin], "port": curve_a[::thin], "spy": curve_b[::thin]},
           "steps": steps, "at": _now(), "not_advice": NOT_ADVICE}
    return out


def backtest_background(params: dict, years: float = 2.0) -> None:
    if job["running"]:
        raise FinanceError(f"이미 {'일봉을 받는' if job['running'] == 'data' else '계산하는'} 중입니다.")

    def go():
        with _lock:
            job.update(running="backtest", done=0, total=0, errors=[], started=_now(), finished=None, note=None)
            try:
                r = backtest(params, years)
                _set_setting("opt_backtest", r)
            except Exception as e:
                job["note"] = f"{type(e).__name__}: {e}"
                _set_setting("opt_backtest", {"error": job["note"], "at": _now()})
            finally:
                job.update(running=None, finished=_now())
    threading.Thread(target=go, name="optimizer-backtest", daemon=True).start()


def state() -> dict:
    return {"job": dict(job), "data": data_status(), "presets": PRESETS, "defaults": DEFAULTS, "funds": FUNDS,
            "last": _setting("opt_last"), "backtest": _setting("opt_backtest"), "not_advice": NOT_ADVICE}
