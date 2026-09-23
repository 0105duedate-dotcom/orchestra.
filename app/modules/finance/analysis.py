"""6a 거시 선행·후행 분석 — 표준 라이브러리만으로 계산한다 (노트북에 numpy 가 없어도 돈다).

순서 (화면 설명과 같은 순서):
1. 변환: 원래 값(level)은 대부분 '추세'를 가져서, 아무 두 지표나 같이 오르기만 해도 상관이 높게 나온다(가짜 상관).
   그래서 '전년 같은 달 대비 %(yoy)'나 '전달 대비 차이(diff)'로 바꿔 추세를 빼고 비교한다.
2. 단위근 검정(ADF): 변환한 값이 '평균으로 돌아오는 값(정상)'인지 확인한다. 통과해야 상관 숫자를 믿을 만하다.
3. 교차상관: A 를 k 개월 밀어서 B 와 겹쳐 본다. k 가 +3 에서 가장 크면 'A 가 B 보다 3개월 먼저 움직인다'.
4. 여러 번 비교 보정(본페로니): 시차 25개를 다 시험하면 우연히 하나쯤 높게 나온다. 그래서 기준선을 더 높게 잡는다.
5. 그랜저 검정(참고용): 'A 의 과거 값이 B 의 과거 값만으로 하는 예측을 더 낫게 만드는가'. 인과가 아니라 '예측에 도움' 여부다.
"""
import math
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


def cross_corr(a: Series, b: Series, max_lag: int = 12, alpha: float = 0.05) -> dict:
    """lag=k 는 'A 의 t 월 값 ↔ B 의 t+k 월 값'. k>0 에서 가장 크면 A 가 k 개월 먼저 움직인다."""
    bmap = dict(b)
    tests = 2 * max_lag + 1
    z = _norm_ppf(1 - alpha / tests / 2)  # 본페로니: 기준을 시험 횟수만큼 엄하게
    rows = []
    for k in range(-max_lag, max_lag + 1):
        pa, pb = [], []
        for d, v in a:
            w = bmap.get(_shift_month(d, k))
            if w is not None:
                pa.append(v)
                pb.append(w)
        r = _corr(pa, pb)
        if r is None:
            continue
        thr = z / math.sqrt(len(pa))
        rows.append({"lag": k, "r": round(r, 3), "n": len(pa), "threshold": round(thr, 3), "significant": abs(r) > thr})
    best = max(rows, key=lambda x: abs(x["r"])) if rows else None
    return {"lags": rows, "best": best, "z": round(z, 2), "tests": tests}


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


def granger(x: Series, y: Series, p: int = 3) -> Optional[dict]:
    """'x 의 과거 p 개월 값이 y 예측을 더 낫게 하나?' p 값이 0.05 보다 작으면 '도움이 된다'(참고만)."""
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
    return {"f": round(f, 2), "p": round(pv, 4), "lags": p, "n": n, "helps": pv < 0.05}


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
    elif not best["significant"]:
        reading = f"가장 강한 시차는 {lag:+d}개월(r={best['r']})이지만 보정한 기준선({best['threshold']})을 넘지 못해 우연일 수 있습니다."
    elif lag > 0:
        reading = f"A 가 B 보다 약 {lag}개월 먼저 움직입니다 (r={best['r']}, {'같은' if best['r'] > 0 else '반대'} 방향)."
    elif lag < 0:
        reading = f"B 가 A 보다 약 {-lag}개월 먼저 움직입니다 (r={best['r']}, {'같은' if best['r'] > 0 else '반대'} 방향)."
    else:
        reading = f"두 지표가 같은 달에 함께 움직입니다 (r={best['r']})."
    return {
        "mode": mode, "mode_b": mode_b,
        "mode_label": MODES[mode] if mode == mode_b else f"A {MODES[mode]} · B {MODES[mode_b]}",
        "adf": {"a": adf([v for _, v in ta]), "b": adf([v for _, v in tb])},
        "xcorr": xc,
        "granger": {"a_to_b": granger(ta, tb), "b_to_a": granger(tb, ta)},
        "reading": reading,
        "chart": {"a": normalize(ta), "b": normalize(tb), "best_lag": lag,
                  # 좌우 두 축으로 그릴 때 쓰는 실제 값 (변환 후)
                  "a_raw": [(d, round(v, 4)) for d, v in ta], "b_raw": [(d, round(v, 4)) for d, v in tb]},
    }
