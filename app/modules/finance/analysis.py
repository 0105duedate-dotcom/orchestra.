"""6a 거시 선행·후행 분석 — 표준 라이브러리만으로 계산한다 (노트북에 numpy 가 없어도 돈다).

순서 (화면 설명과 같은 순서):
1. 변환: 원래 값(level)은 대부분 '추세'를 가져서, 아무 두 지표나 같이 오르기만 해도 상관이 높게 나온다(가짜 상관).
   그래서 '전년 같은 달 대비 %(yoy)'나 '전달 대비 차이(diff)'로 바꿔 추세를 빼고 비교한다.
2. 단위근 검정(ADF): 변환한 값이 '평균으로 돌아오는 값(정상)'인지 확인한다. 통과해야 상관 숫자를 믿을 만하다.
3. 교차상관: A 를 k 개월 밀어서 B 와 겹쳐 본다. k 가 +3 에서 가장 크면 'A 가 B 보다 3개월 먼저 움직인다'.
4. 여러 번 비교 보정(본페로니): 시차 25개를 다 시험하면 우연히 하나쯤 높게 나온다. 그래서 기준선을 더 높게 잡는다.
5. 그랜저 검정(참고용): 'A 의 과거 값이 B 의 과거 값만으로 하는 예측을 더 낫게 만드는가'. 인과가 아니라 '예측에 도움' 여부다.

보수적으로 판정하는 네 관문 (2026-09 병철 요청 — 상관을 더 엄격하게)
 ① 자기상관 보정: 거시 지표는 이번 달 값이 지난달 값과 거의 같다(기억이 길다). 그러면 360개월이 있어도 서로 다른 정보는
    수십 개뿐이다. 두 지표의 자기상관으로 '유효 표본 수'(Pyper·Peterman 1998)를 줄여 잡고, t 분포 + 본페로니로 기준선을 다시 긋는다.
 ② 사전 백색화(버릇 걷어내기): A 를 자기 과거로 설명하는 AR 모형을 맞추고, 같은 걸러내기를 A·B 둘 다에 적용한 뒤 다시 교차상관.
    둘이 '각자 천천히 움직이는 버릇' 때문에 닮아 보인 것이면 여기서 사라진다 (Box·Jenkins 의 선후 관계 확인 방법).
 ③ 기간 안정성: 겹치는 기간을 앞·뒤 절반으로 나눠 두 기간 모두 같은 방향, 전체의 절반 이상 크기여야 한다.
 ④ 크기: |r| ≥ 0.3 (통계적으로만 의미 있고 실제로는 약한 관계를 걸러냄).
 네 관문을 모두 넘어야 '뚜렷함', 둘~셋이면서 ①·② 중 하나는 넘었으면 '약함(참고만)', 나머지는 '우연일 수 있음'.
"""
import math
from functools import lru_cache
from typing import Optional

Series = list[tuple[str, float]]  # [(YYYY-MM-01, 값)] 날짜순

MODES = {"level": "원래 값", "diff": "전달 대비 차이", "yoy": "전년 같은 달 대비 %", "mom": "전달 대비 %"}
RATE_UNITS = ("%", "%p")  # 금리·실업률·금리차처럼 이미 % 인 지표


def suggest_mode(unit: Optional[str]) -> str:
    """'자동' 변환: 이미 % 인 지표(금리 등)는 원래 값, 지수·금액은 전년 같은 달 대비 %.
    금리의 '전년 대비 %'는 0 근처에서 수천 % 로 튀어 모양이 망가지기 때문."""
    return "level" if (unit or "").strip() in RATE_UNITS else "yoy"


def axis_label(mode: str, unit: Optional[str]) -> str:
    """차트 축 이름: 변환한 값의 단위."""
    u = (unit or "").strip()
    if mode == "level":
        return u or "원래 값"
    if mode == "diff":
        return f"{'%p' if u in RATE_UNITS else u or '값'} (전달 대비 차이)"
    return "% (전년 같은 달 대비)" if mode == "yoy" else "% (전달 대비)"


# ---------------------------------------------------------------- 1. 변환

def _shift_month(d: str, k: int) -> str:
    y, m = int(d[:4]), int(d[5:7])
    t = y * 12 + (m - 1) + k
    return f"{t // 12:04d}-{t % 12 + 1:02d}-01"


def transform(series: Series, mode: str) -> Series:
    if mode not in MODES:
        raise ValueError(f"mode 는 {list(MODES)} 중 하나")
    if mode == "level":
        return list(series)
    by = dict(series)
    out = []
    for d, v in series:
        prev = by.get(_shift_month(d, -12 if mode == "yoy" else -1))
        if prev is None:
            continue
        if mode == "diff":
            out.append((d, v - prev))
        elif prev != 0:
            out.append((d, (v / prev - 1) * 100))
    return out


# ---------------------------------------------------------------- 최소제곱 (작은 회귀용)

def _solve(a: list[list[float]], b: list[float]) -> Optional[list[float]]:
    """가우스 소거. 풀 수 없으면 None."""
    n = len(b)
    m = [row[:] + [b[i]] for i, row in enumerate(a)]
    for c in range(n):
        p = max(range(c, n), key=lambda r: abs(m[r][c]))
        if abs(m[p][c]) < 1e-12:
            return None
        m[c], m[p] = m[p], m[c]
        for r in range(n):
            if r != c:
                f = m[r][c] / m[c][c]
                for k in range(c, n + 1):
                    m[r][k] -= f * m[c][k]
    return [m[i][n] / m[i][i] for i in range(n)]


def ols(X: list[list[float]], y: list[float]) -> Optional[dict]:
    """y = X·b. 계수, 잔차제곱합, 계수 표준오차."""
    n, k = len(y), len(X[0])
    if n <= k:
        return None
    xtx = [[sum(X[r][i] * X[r][j] for r in range(n)) for j in range(k)] for i in range(k)]
    xty = [sum(X[r][i] * y[r] for r in range(n)) for i in range(k)]
    b = _solve(xtx, xty)
    if b is None:
        return None
    rss = sum((y[r] - sum(X[r][i] * b[i] for i in range(k))) ** 2 for r in range(n))
    s2 = rss / (n - k)
    se = []
    for i in range(k):  # (X'X)^-1 의 대각 원소
        e = [1.0 if j == i else 0.0 for j in range(k)]
        col = _solve(xtx, e)
        se.append(math.sqrt(max(col[i] * s2, 0)) if col else float("nan"))
    return {"b": b, "rss": rss, "se": se, "n": n, "k": k}


# ---------------------------------------------------------------- 2. 단위근 검정 (ADF)

ADF_CRIT_5 = -2.86  # 상수항이 있는 경우 5% 기준값 (표본이 클 때 근사)


def adf(values: list[float], lags: int = 2) -> Optional[dict]:
    """Δx_t = a + g·x_{t-1} + Σ c_i·Δx_{t-i}.  g 의 t 값이 -2.86 보다 작으면 '정상'(평균으로 돌아옴)."""
    x = values
    dx = [x[i] - x[i - 1] for i in range(1, len(x))]
    X, y = [], []
    for t in range(lags, len(dx)):
        X.append([1.0, x[t]] + [dx[t - i] for i in range(1, lags + 1)])  # x[t] = x_{t-1} (dx 인덱스 기준)
        y.append(dx[t])
    if len(y) < 24:
        return None
    r = ols(X, y)
    if r is None or not r["se"][1] or math.isnan(r["se"][1]):
        return None
    t = r["b"][1] / r["se"][1]
    return {"t": round(t, 2), "crit5": ADF_CRIT_5, "stationary": t < ADF_CRIT_5, "n": r["n"]}


# ---------------------------------------------------------------- 3·4. 교차상관 + 보정

def _corr(a: list[float], b: list[float]) -> Optional[float]:
    n = len(a)
    if n < 3:
        return None
    ma, mb = sum(a) / n, sum(b) / n
    va = sum((x - ma) ** 2 for x in a)
    vb = sum((x - mb) ** 2 for x in b)
    if va <= 0 or vb <= 0:
        return None
    return sum((a[i] - ma) * (b[i] - mb) for i in range(n)) / math.sqrt(va * vb)


def _norm_ppf(p: float) -> float:
    """표준정규 분위수 (Acklam 근사, 소수 셋째 자리까지 충분)."""
    a = [-3.969683028665376e+01, 2.209460984245205e+02, -2.759285104469687e+02, 1.383577518672690e+02,
         -3.066479806614716e+01, 2.506628277459239e+00]
    b = [-5.447609879822406e+01, 1.615858368580409e+02, -1.556989798598866e+02, 6.680131188771972e+01,
         -1.328068155288572e+01]
    c = [-7.784894002430293e-03, -3.223964580411365e-01, -2.400758277161838e+00, -2.549732539343734e+00,
         4.374664141464968e+00, 2.938163982698783e+00]
    d = [7.784695709041462e-03, 3.224671290700398e-01, 2.445134137142996e+00, 3.754408661907416e+00]
    if p < 0.02425:
        q = math.sqrt(-2 * math.log(p))
        return (((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / \
               ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1)
    if p > 1 - 0.02425:
        return -_norm_ppf(1 - p)
    q = p - 0.5
    r = q * q
    return (((((a[0] * r + a[1]) * r + a[2]) * r + a[3]) * r + a[4]) * r + a[5]) * q / \
           (((((b[0] * r + b[1]) * r + b[2]) * r + b[3]) * r + b[4]) * r + 1)


def _acf(x: list[float], max_lag: int) -> list[float]:
    """자기상관 ρ(0..max_lag)."""
    n = len(x)
    if n < 3:
        return [1.0]
    m = sum(x) / n
    v = sum((xi - m) ** 2 for xi in x)
    if v <= 0:
        return [1.0]
    out = [1.0]
    for k in range(1, min(max_lag, n - 2) + 1):
        out.append(sum((x[i] - m) * (x[i + k] - m) for i in range(n - k)) / v)
    return out


def effective_n(n: int, acf_a: list[float], acf_b: list[float]) -> float:
    """유효 표본 수 N* (Pyper & Peterman 1998): 1/N* = 1/N + (2/N)·Σ_{j=1..N/5} ((N−j)/N)·ρa(j)·ρb(j).
    두 지표가 모두 '기억이 길면'(자기상관이 크면) N* 가 N 보다 훨씬 작아진다."""
    if n < 4:
        return float(n)
    J = min(len(acf_a), len(acf_b)) - 1
    J = min(J, max(1, n // 5))
    s = sum(((n - j) / n) * acf_a[j] * acf_b[j] for j in range(1, J + 1))
    inv = 1 / n + 2 / n * s
    ne = 1 / inv if inv > 0 else float(n)
    return max(3.0, min(float(n), ne))


@lru_cache(maxsize=4096)
def _t_crit(alpha_two_sided: float, df: float) -> float:
    lo, hi = 0.0, 1e3
    for _ in range(50):
        mid = (lo + hi) / 2
        p = _betai(df / 2, 0.5, df / (df + mid * mid))
        if p > alpha_two_sided:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def t_crit(alpha_two_sided: float, df: float) -> float:
    """t 분포 양쪽 꼬리 확률이 alpha 가 되는 t (이분법, 자유도는 0.1 단위로 반올림해 기억)."""
    return _t_crit(round(alpha_two_sided, 8), round(max(df, 1.0), 1))


def r_threshold(n_eff: float, alpha: float, tests: int) -> float:
    """유효 표본 수 n_eff 에서, 시험 tests 번을 본페로니로 보정했을 때 우연을 넘는 |r| 기준."""
    df = max(n_eff - 2, 1.0)
    t = t_crit(alpha / tests, df)
    return t / math.sqrt(t * t + df)


def _ar_fit(x: list[float], max_p: int = 4) -> list[float]:
    """AR(p) 계수 φ (p 는 AIC 로 1~max_p 중 고름). 평균을 뺀 값에 상수항 없이 맞춘다."""
    n = len(x)
    if n < 30:
        return []
    m = sum(x) / n
    z = [v - m for v in x]
    best, best_aic = [], None
    for p in range(1, max_p + 1):
        X = [[z[t - i] for i in range(1, p + 1)] for t in range(max_p, n)]
        y = z[max_p:]
        r = ols(X, y)
        if not r or r["rss"] <= 0:
            continue
        aic = len(y) * math.log(r["rss"] / len(y)) + 2 * p
        if best_aic is None or aic < best_aic:
            best, best_aic = r["b"], aic
    return best


def prewhiten(a: Series, b: Series) -> tuple[Series, Series, int]:
    """A 에 맞춘 AR 걸러내기를 A·B 둘 다에 적용 (연속된 달만). 돌려주는 값: (A 잔차, B 걸러낸 값, AR 차수)."""
    phi = _ar_fit([v for _, v in a])
    if not phi:
        return [], [], 0
    p = len(phi)
    am, bm = dict(a), dict(b)
    mean_a = sum(am.values()) / len(am)
    mean_b = sum(bm.values()) / len(bm) if bm else 0.0

    def filt(mp: dict, mean: float) -> Series:
        out = []
        for d, v in sorted(mp.items()):
            past = [mp.get(_shift_month(d, -i)) for i in range(1, p + 1)]
            if None in past:
                continue
            out.append((d, (v - mean) - sum(phi[i] * (past[i] - mean) for i in range(p))))
        return out
    return filt(am, mean_a), filt(bm, mean_b), p


def _pairs(a: Series, bmap: dict, k: int) -> tuple[list[str], list[float], list[float]]:
    ds, pa, pb = [], [], []
    for d, v in a:
        w = bmap.get(_shift_month(d, k))
        if w is not None:
            ds.append(d)
            pa.append(v)
            pb.append(w)
    return ds, pa, pb


MIN_R = 0.3   # 관문 ④


def cross_corr(a: Series, b: Series, max_lag: int = 12, alpha: float = 0.05) -> dict:
    """lag=k 는 'A 의 t 월 값 ↔ B 의 t+k 월 값'. k>0 에서 가장 크면 A 가 k 개월 먼저 움직인다.
    시차마다 r(그대로), n, n_eff(유효 표본 수), threshold(보정 기준), r_pw(버릇 걷어낸 뒤 r).
    best 에는 네 관문(gates)과 판정(verdict: 뚜렷함/약함/우연일 수 있음)이 붙는다. significant = 뚜렷함."""
    bmap = dict(b)
    tests = 2 * max_lag + 1
    J = 60
    acf_a, acf_b = _acf([v for _, v in a], J), _acf([v for _, v in b], J)
    wa, wb, ar_p = prewhiten(a, b)
    wbmap = dict(wb)
    acf_wa, acf_wb = _acf([v for _, v in wa], J), _acf([v for _, v in wb], J)
    rows = []
    for k in range(-max_lag, max_lag + 1):
        ds, pa, pb = _pairs(a, bmap, k)
        r = _corr(pa, pb)
        if r is None:
            continue
        ne = effective_n(len(pa), acf_a, acf_b)
        thr = r_threshold(ne, alpha, tests)
        _, qa, qb = _pairs(wa, wbmap, k)
        rpw = _corr(qa, qb) if len(qa) >= 24 else None
        thr_pw = r_threshold(effective_n(len(qa), acf_wa, acf_wb), alpha, tests) if rpw is not None else None
        rows.append({"lag": k, "r": round(r, 3), "n": len(pa), "n_eff": round(ne, 1), "threshold": round(thr, 3),
                     "significant": abs(r) > thr,           # 관문 ① (그 시차에서)
                     "r_pw": round(rpw, 3) if rpw is not None else None,
                     "threshold_pw": round(thr_pw, 3) if thr_pw is not None else None})
    if not rows:
        return {"lags": [], "best": None, "tests": tests, "ar_p": ar_p}
    best = dict(max(rows, key=lambda x: abs(x["r"])))
    k, r = best["lag"], best["r"]
    # ② 버릇 걷어낸 뒤에도 같은 방향으로 기준을 넘나 (시차 ±1개월까지 봐 줌)
    near = [x for x in rows if abs(x["lag"] - k) <= 1 and x["r_pw"] is not None]
    pw_ok = [x for x in near if x["r_pw"] * r > 0 and abs(x["r_pw"]) > x["threshold_pw"]]
    pw_best = max(near, key=lambda x: abs(x["r_pw"])) if near else None
    # ③ 앞·뒤 절반
    ds, pa, pb = _pairs(a, bmap, k)
    h = len(pa) // 2
    r1, r2 = (_corr(pa[:h], pb[:h]), _corr(pa[h:], pb[h:])) if h >= 12 else (None, None)
    stable = (r1 is not None and r2 is not None and r1 * r > 0 and r2 * r > 0
              and min(abs(r1), abs(r2)) >= 0.5 * abs(r))
    gates = [
        {"key": "autocorr", "name": "자기상관 보정", "ok": best["significant"],
         "detail": f"|r|={abs(r):.2f} vs 기준 {best['threshold']:.2f} (유효 표본 {best['n_eff']:.0f}개 / 실제 {best['n']}개월)"},
        {"key": "prewhiten", "name": "버릇 걷어낸 뒤", "ok": bool(pw_ok),
         "detail": (f"AR({ar_p}) 걸러낸 뒤 r={pw_best['r_pw']:+.2f} (시차 {pw_best['lag']:+d}) vs 기준 {pw_best['threshold_pw']:.2f}"
                    if pw_best else "자료가 짧아 계산 못 함")},
        {"key": "stable", "name": "앞·뒤 기간", "ok": stable,
         "detail": (f"앞 절반 r={r1:+.2f} ({ds[0][:7]}~) · 뒤 절반 r={r2:+.2f} ({ds[h][:7]}~)" if r1 is not None else "기간이 짧아 나눠 보지 못함")},
        {"key": "size", "name": "크기", "ok": abs(r) >= MIN_R, "detail": f"|r|={abs(r):.2f} (기준 {MIN_R})"},
    ]
    passed = sum(g["ok"] for g in gates)
    evidence = gates[0]["ok"] or gates[1]["ok"]   # 통계적 근거(① 또는 ②)가 하나도 없으면 크기·안정성만으론 '약함'도 아님
    verdict = "뚜렷함" if passed == 4 else "약함" if (passed >= 2 and evidence) else "우연일 수 있음"
    best.update(gates=gates, passed=passed, verdict=verdict, significant=verdict == "뚜렷함",
                r_first=round(r1, 3) if r1 is not None else None, r_second=round(r2, 3) if r2 is not None else None)
    return {"lags": rows, "best": best, "tests": tests, "ar_p": ar_p, "min_r": MIN_R}


# ---------------------------------------------------------------- 5. 그랜저 검정 (참고용)

def _betacf(a: float, b: float, x: float) -> float:
    qab, qap, qam = a + b, a + 1, a - 1
    c, d = 1.0, 1 - qab * x / qap
    d = 1 / (d if abs(d) > 1e-30 else 1e-30)
    h = d
    for m in range(1, 200):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1 + aa * d
        d = 1 / (d if abs(d) > 1e-30 else 1e-30)
        c = 1 + aa / c
        c = c if abs(c) > 1e-30 else 1e-30
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1 + aa * d
        d = 1 / (d if abs(d) > 1e-30 else 1e-30)
        c = 1 + aa / c
        c = c if abs(c) > 1e-30 else 1e-30
        de = d * c
        h *= de
        if abs(de - 1) < 3e-10:
            break
    return h


def _betai(a: float, b: float, x: float) -> float:
    if x <= 0:
        return 0.0
    if x >= 1:
        return 1.0
    bt = math.exp(math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b) + a * math.log(x) + b * math.log(1 - x))
    if x < (a + 1) / (a + b + 2):
        return bt * _betacf(a, b, x) / a
    return 1 - bt * _betacf(b, a, 1 - x) / b


def f_pvalue(f: float, d1: int, d2: int) -> float:
    """F 분포에서 f 보다 클 확률."""
    if f <= 0:
        return 1.0
    return _betai(d2 / 2, d1 / 2, d2 / (d2 + d1 * f))


GRANGER_ALPHA = 0.01   # 보수적으로: 0.05 가 아니라 0.01


def granger(x: Series, y: Series, p: int = 3) -> Optional[dict]:
    """'x 의 과거 p 개월 값이 y 예측을 더 낫게 하나?' p 값이 0.01 보다 작으면 '도움이 된다'(참고만).
    두 지표가 정상(단위근 검정 통과)이 아니면 pair_report 가 판단을 보류한다."""
    xm, ym = dict(x), dict(y)
    dates = sorted(set(xm) & set(ym))
    rows_r, rows_u, target = [], [], []
    for d in dates:
        ylags = [ym.get(_shift_month(d, -i)) for i in range(1, p + 1)]
        xlags = [xm.get(_shift_month(d, -i)) for i in range(1, p + 1)]
        if None in ylags or None in xlags:
            continue
        target.append(ym[d])
        rows_r.append([1.0] + ylags)
        rows_u.append([1.0] + ylags + xlags)
    n = len(target)
    if n < 30:
        return None
    r, u = ols(rows_r, target), ols(rows_u, target)
    if not r or not u or u["rss"] <= 0:
        return None
    d2 = n - (2 * p + 1)
    f = ((r["rss"] - u["rss"]) / p) / (u["rss"] / d2)
    pv = f_pvalue(f, p, d2)
    return {"f": round(f, 2), "p": round(pv, 4), "lags": p, "n": n, "helps": pv < GRANGER_ALPHA, "alpha": GRANGER_ALPHA}


# ---------------------------------------------------------------- 묶어서

def normalize(series: Series) -> Series:
    """0~1 로 눌러 담기 (단위가 다른 두 선을 한 그림에 그리려고)."""
    if not series:
        return []
    vs = [v for _, v in series]
    lo, hi = min(vs), max(vs)
    span = hi - lo or 1
    return [(d, round((v - lo) / span, 4)) for d, v in series]


def pair_report(a: Series, b: Series, mode: str = "yoy", max_lag: int = 12, since: Optional[str] = None,
                mode_b: Optional[str] = None) -> dict:
    """mode_b 를 주면 B 는 다른 방식으로 바꾼다 (예: 금리는 원래 값, 물가는 전년 대비 %)."""
    mode_b = mode_b or mode
    ta, tb = transform(a, mode), transform(b, mode_b)
    if since:
        ta = [r for r in ta if r[0] >= since]
        tb = [r for r in tb if r[0] >= since]
    xc = cross_corr(ta, tb, max_lag)
    best = xc["best"]
    lag = best["lag"] if best else 0
    if not best:
        reading = "겹치는 기간이 너무 짧아 계산하지 못했습니다."
    else:
        who = (f"A 가 B 보다 약 {lag}개월 먼저" if lag > 0 else f"B 가 A 보다 약 {-lag}개월 먼저" if lag < 0 else "같은 달에 함께")
        dirw = "같은" if best["r"] > 0 else "반대"
        failed = [g["name"] for g in best["gates"] if not g["ok"]]
        if best["verdict"] == "뚜렷함":
            reading = f"{who} 움직입니다 (r={best['r']}, {dirw} 방향). 네 관문(자기상관 보정·버릇 걷어내기·앞뒤 기간·크기)을 모두 넘었습니다."
        elif best["verdict"] == "약함":
            reading = (f"가장 강한 시차는 {lag:+d}개월(r={best['r']}, {dirw} 방향)이지만 네 관문 중 {best['passed']}개만 넘었습니다 "
                       f"(못 넘은 것: {', '.join(failed)}). 참고만 하세요.")
        else:
            reading = (f"가장 강한 시차는 {lag:+d}개월(r={best['r']})이지만 관문을 거의 넘지 못해 우연일 수 있습니다 "
                       f"(못 넘은 것: {', '.join(failed)}).")
    adf_a, adf_b = adf([v for _, v in ta]), adf([v for _, v in tb])
    both_stationary = bool(adf_a and adf_b and adf_a["stationary"] and adf_b["stationary"])
    gr = {"a_to_b": granger(ta, tb), "b_to_a": granger(tb, ta), "held": not both_stationary,
          "held_reason": None if both_stationary else "두 지표 중 하나 이상이 단위근 검정을 통과하지 못해(정상 아님) 그랜저 결과는 판단 보류"}
    if gr["held"]:
        for k2 in ("a_to_b", "b_to_a"):
            if gr[k2]:
                gr[k2]["helps"] = False
    return {
        "mode": mode, "mode_b": mode_b,
        "mode_label": MODES[mode] if mode == mode_b else f"A {MODES[mode]} · B {MODES[mode_b]}",
        "adf": {"a": adf_a, "b": adf_b},
        "xcorr": xc,
        "granger": gr,
        "reading": reading,
        "chart": {"a": normalize(ta), "b": normalize(tb), "best_lag": lag,
                  # 좌우 두 축으로 그릴 때 쓰는 실제 값 (변환 후)
                  "a_raw": [(d, round(v, 4)) for d, v in ta], "b_raw": [(d, round(v, 4)) for d, v in tb]},
    }
