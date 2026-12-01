"""포트폴리오 비중 조절 (v61, 병철 요청 2026-12-01).

병철의 기준 두 가지 — ① 상관관계 ② 투자 근거 약화 — 를 한 계산 안에서 만나게 한다.

1) 비중 찾기(optimize) — 상관으로 본 손실 위험과 기대 수익의 최적해
   낱낱의 개념
   - 기대 수익 μ: 종목마다 1년에 얼마 벌 것으로 보나(%). 두 가지를 섞는다.
       시장이 가격에 담은 값(prior) = 무위험 + β × 시장 위험 프리미엄(ERP, 기본 5%p)  — β = S&P 500 이 1% 움직일 때 이 종목이 움직이는 %
       병철의 값(view)            = 기업 분석 2단계의 '기대 수익(연)'
       μ = prior + 믿음 × (view − prior).  믿음(trust, 기본 0.5)이 0 이면 시장 값만, 1 이면 병철 값만.
       (블랙–리터만의 생각을 쉽게 줄인 것 — 기대 수익 몇 %p 차이에 비중이 한 종목으로 쏠리는 걸 막는다)
   - 투자 근거 상태가 μ 를 바꾼다: 약화 → 믿음 절반, 깨짐 → 믿음 0(병철 값을 쓰지 않음) + 비중 상한 = 계획 비중(없으면 같은 비중 몫).
   - 위험 Σ(공분산): 종목 변동성 × 종목끼리 상관. 일간 로그 수익률 공분산 × 252, 대각 쪽으로 10% 당겨 숫자를 안정시킴.
       window = 1y(기본) | mix(1년과 최근 3개월을 반씩 — 상관 경보가 울렸을 때) | 3m.
   논리 절차
   - '기대 수익 − γ/2 × 분산'이 가장 큰 비중을 γ(위험을 싫어하는 정도)를 바꿔 가며 구하면 효율적 투자선(같은 위험에서 기대 수익이 가장 큰 조합들)이 된다.
   - 그 선 위에서 세 점을 고른다: 샤프 최대(위험 한 단위당 초과 수익이 가장 큼) · S&P 500 위험 안(연 변동성이 S&P 500 이하인 점 중 기대 수익 최대) · 최소 분산.
   - 비교: 같은 비중 · 병철의 계획 비중(있으면). 점마다 같은 기간 S&P 500 과 견준 낙폭 판정(portfolio._tolerance).

2) 상관 전제(snapshot) vs 최근 상관 — 짝마다
   - 매수 결정을 누를 때(또는 화면 버튼) 그때의 1년 베타 보정 상관을 짝마다 '전제한 상관'으로 남긴다. 이미 있는 짝은 그대로 두고 새 짝만 더함.
   - 매일(신호를 볼 때) 최근 3개월 베타 보정 상관과 견준다. 베타 보정 = 시장과 함께 움직이는 몫을 뺀 '종목끼리의 고유한 관계'.
   - 표본 오차: 63일로 잰 상관은 우연만으로도 흔들린다. 차이의 표준오차 SE = √((1−r₀²)²/n₀ + (1−r₁²)²/n₁).
     |차이| ≥ 0.15 이고 2·SE 를 넘으면 약, 3·SE 를 넘으면 강.
   - 시장 동조화는 따로: 원래 수익률 평균 상관만 오르고 베타 보정 평균은 그대로면 '시장 전체가 함께 흔들리는 중'(참고) —
     분산으로는 못 막는 위험이라 종목 비중이 아니라 주식 전체 노출(지수·현금)의 문제.

3) 글로 된 전제의 확인 날짜
   - text·watch 에 적힌 날짜(2027-01-11, 2027-01 말, 2027년 1월)가 지났는데 그 뒤로 상태를 적지 않았으면 '확인할 때 됨'. 14일 안이면 '다가옴'.

지키는 것: 계산일 뿐 사라·팔라는 판단이 아니다. 비중은 병철이 정한다. 계좌 비중은 쓰지 않는다.
"""
from __future__ import annotations

import calendar
import json
import math
import re
import threading
from datetime import date, datetime, timedelta
from typing import Optional

from app.core.db import get_conn
from app.modules.finance import portfolio as P
from app.modules.finance.collect import FinanceError

ERP = 5.0                 # 시장 위험 프리미엄 %p (optimizer 기본과 같음)
TRUST = 0.5               # 병철의 기대 수익을 얼마나 믿나 (0~1)
SHRINK = 0.10             # 공분산을 대각 쪽으로 당기는 몫
FUND_MAX = 0.60           # SPY 최대
WINDOWS = ("1y", "mix", "3m")
BENCH = "SPY"
N_PRE, N_NOW = 252, 63    # 전제(1년) · 최근(3개월) 표본 크기
MIN_DIFF = 0.15           # 이보다 작은 차이는 무시
UPCOMING_DAYS = 14
NOT_ADVICE = ("과거 일봉과 병철이 적은 기대 수익으로 계산한 결과일 뿐 앞으로도 같다는 뜻이 아니며, 사거나 팔라는 추천이 아닙니다. "
              "기대 수익 몇 %p 에 비중이 크게 바뀌니, 점 하나보다 '어느 쪽으로 기우나'를 보세요.")

SCHEMA = """
CREATE TABLE IF NOT EXISTS fin_corr_premise (
    a         TEXT NOT NULL,          -- 짝 (a < b, 알파벳 순)
    b         TEXT NOT NULL,
    r         REAL,                   -- 전제한 상관 (1년 베타 보정)
    r_raw     REAL,                   -- 같은 때 원래 수익률 상관
    n_days    INTEGER,
    end       TEXT,                   -- 잰 창의 마지막 거래일
    reason    TEXT,                   -- 매수 결정 | 처음 기준(자동) | 병철이 새 기준
    by_who    TEXT,
    active    INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);
CREATE INDEX IF NOT EXISTS fin_corr_premise_ab ON fin_corr_premise(a, b, active);
CREATE TABLE IF NOT EXISTS fin_corr_premise_avg (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    symbols   TEXT NOT NULL,          -- JSON — 이때의 매수 결정 종목
    avg       REAL,                   -- 1년 베타 보정 평균 상관
    avg_raw   REAL,                   -- 1년 원래 평균 상관
    end       TEXT,
    reason    TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);
"""


def _conn():
    c = get_conn()
    c.executescript(SCHEMA)
    return c


def _q(sql: str, params=()) -> list[dict]:
    c = _conn()
    try:
        return [dict(r) for r in c.execute(sql, params).fetchall()]
    finally:
        c.close()


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _today() -> date:
    from app.modules.finance import build
    return build._kst_today()


# ================================================================ 공통: 수익률·공분산

def _series(symbols: list[str], days: int) -> dict:
    """symbols + SPY 가 모두 거래된 날의 일간 로그 수익률 (마지막 days 일)."""
    years = days / 252 + 0.3
    got = {s: P._closes(s, years) for s in dict.fromkeys(list(symbols) + [BENCH])}
    errors = {s: e for s, (c, e) in got.items() if e}
    use = [s for s in symbols if len(got[s][0]) >= 40]
    dropped = [s for s in symbols if s not in use]
    if len(got[BENCH][0]) < 40:
        raise FinanceError("S&P 500(SPY) 일봉을 받지 못했습니다")
    common = set.intersection(*(set(got[s][0]) for s in use + [BENCH]))
    dates = sorted(common)[-(days + 1):]
    if len(dates) < 41:
        raise FinanceError("함께 거래된 날이 40일이 안 됩니다")

    def lr(c):
        return [math.log(c[dates[t]] / c[dates[t - 1]]) for t in range(1, len(dates))]
    return {"use": use, "dropped": dropped, "errors": errors, "dates": dates,
            "rets": [lr(got[s][0]) for s in use], "spy": lr(got[BENCH][0]),
            "closes": {s: got[s][0] for s in use + [BENCH]}}


def _ann_cov(rets: list[list[float]]) -> list[list[float]]:
    return [[x * 252 for x in row] for row in P._cov(rets)]


def _shrink(S: list[list[float]], k: float = SHRINK) -> list[list[float]]:
    n = len(S)
    return [[S[i][j] if i == j else (1 - k) * S[i][j] for j in range(n)] for i in range(n)]


# ================================================================ 1) 비중 찾기

def _premise_state(tickers: list[str]) -> dict:
    """종목마다 '투자 근거' 전제 중 가장 나쁜 상태와 그 전제들."""
    rank = {"깨짐": 3, "약화": 2, "유지": 1, "?": 0}
    out = {t: {"status": None, "items": []} for t in tickers}
    if not tickers:
        return out
    qs = ",".join("?" * len(tickers))
    for r in _q(f"SELECT id, ticker, text, status, status_why FROM fin_premises WHERE active = 1 AND kind = '투자 근거' AND ticker IN ({qs})",
                tuple(tickers)):
        o = out[r["ticker"]]
        o["items"].append(r)
        if o["status"] is None or rank.get(r["status"], 0) > rank.get(o["status"], 0):
            o["status"] = r["status"]
    return out


def _solve(mu: list[float], S: list[list[float]], caps: list[float], gamma: float, w0: list[float]) -> list[float]:
    from app.modules.finance import optimizer
    return optimizer._solve(mu, S, caps, ["x"] * len(mu), gamma, w0, 1.0, [], 0.0, iters=600)


def _stats(w: list[float], mu: list[float], S: list[list[float]], rf: float) -> dict:
    n = len(w)
    sw = [sum(S[i][j] * w[j] for j in range(n)) for i in range(n)]
    var = max(sum(w[i] * sw[i] for i in range(n)), 0.0)
    vol = math.sqrt(var)
    exp = sum(a * b for a, b in zip(w, mu))
    return {"w": [round(x * 100, 1) for x in w], "exp": round(exp * 100, 2), "vol": round(vol * 100, 2),
            "sharpe": round((exp - rf) / vol, 2) if vol else None,
            "rc": [round(w[i] * sw[i] / var * 100, 1) if var else None for i in range(n)]}


def optimize(window: str = "1y", trust: float = TRUST, cap: float = 0.35, with_index: bool = True,
             include_watch: bool = False, erp: float = ERP) -> dict:
    from app.modules.finance import build, optimizer
    if window not in WINDOWS:
        raise FinanceError(f"window 는 {WINDOWS} 중 하나")
    trust = min(max(float(trust), 0.0), 1.0)
    cap = min(max(float(cap), 0.05), 1.0)
    stages = ("매수 결정", "분석 중") if include_watch else ("매수 결정",)
    picks = [p for p in build.list_picks() if p["stage"] in stages]
    if include_watch:   # 분석 중은 기대 수익을 적은 종목만
        picks = [p for p in picks if p["stage"] == "매수 결정" or p.get("expected") is not None]
    if len(picks) + (1 if with_index else 0) < 2:
        return {"ok": False, "note": "매수 결정한 종목이 둘 이상이어야(또는 하나 + S&P 500) 비중을 찾습니다"}
    syms = [p["ticker"] for p in picks][:P.MAX_BASKET - 1]
    exp = {r["ticker"]: json.loads(r["result"] or "{}") for r in _q("SELECT ticker, result FROM fin_pick_expect")}
    long_ = _series(syms, 252)
    use = long_["use"]
    rets = long_["rets"]
    S_y = _ann_cov(rets + [long_["spy"]])
    if window != "1y":
        short = _series(use, 63)
        if short["use"] != use:
            raise FinanceError("최근 3개월 일봉이 모자란 종목이 있어 '최근' 위험으로 계산하지 못했습니다")
        S_q = _ann_cov(short["rets"] + [short["spy"]])
        S_full = S_q if window == "3m" else [[(a + b) / 2 for a, b in zip(ra, rb)] for ra, rb in zip(S_y, S_q)]
    else:
        S_full = S_y
    S_full = _shrink(S_full)
    rf, rf_note = optimizer._risk_free()
    spy_var = S_y[-1][-1]
    betas = [S_y[i][-1] / spy_var if spy_var else 1.0 for i in range(len(use))]
    idx_views = [exp[t].get("index_annual") for t in use if exp.get(t, {}).get("index_annual") is not None]
    idx_view = sum(idx_views) / len(idx_views) / 100 if idx_views else None
    st = _premise_state(use)
    pk = {p["ticker"]: p for p in picks}
    n_stock = len(use)
    assets, mu, caps = [], [], []
    for i, t in enumerate(use):
        prior = rf + betas[i] * erp / 100
        view = exp.get(t, {}).get("expected_annual")
        view = view / 100 if view is not None else None
        s = st[t]["status"]
        tr = trust if s not in ("약화", "깨짐") else (trust / 2 if s == "약화" else 0.0)
        m = prior if view is None else prior + tr * (view - prior)
        c = cap
        why = []
        if view is None:
            why.append("기대 수익을 적지 않아 시장 값만 씀")
        if s == "약화":
            why.append("투자 근거 약화 → 병철 값의 믿음 절반")
        if s == "깨짐":
            planned = (pk[t].get("weight") or 0) / 100
            c = min(cap, planned if planned > 0 else 1 / (n_stock + (1 if with_index else 0)))
            why.append(f"투자 근거 깨짐 → 병철 값을 쓰지 않고 비중 상한 {round(c * 100, 1)}%" + (" (계획 비중)" if planned > 0 else " (같은 비중 몫)"))
        mu.append(m)
        caps.append(c)
        assets.append({"ticker": t, "name": pk[t]["name"], "stage": pk[t]["stage"], "horizon": pk[t].get("horizon"),
                       "status": s, "premises": [{"id": x["id"], "text": x["text"], "status": x["status"]} for x in st[t]["items"]
                                                 if x["status"] in ("약화", "깨짐")],
                       "beta": round(betas[i], 2), "vol": round(math.sqrt(S_full[i][i]) * 100, 1),
                       "prior": round(prior * 100, 1), "view": round(view * 100, 1) if view is not None else None,
                       "trust": tr, "mu": round(m * 100, 1), "cap": round(c * 100, 1),
                       "planned": pk[t].get("weight"), "why": why})
    if with_index:
        m = rf + erp / 100
        if idx_view is not None:
            m = m + trust * (idx_view - m)
        mu.append(m)
        caps.append(FUND_MAX)
        assets.append({"ticker": BENCH, "name": "S&P 500 지수 펀드", "stage": "지수", "status": None, "premises": [], "beta": 1.0,
                       "vol": round(math.sqrt(S_full[-1][-1]) * 100, 1), "prior": round((rf + erp / 100) * 100, 1),
                       "view": round(idx_view * 100, 1) if idx_view is not None else None, "trust": trust, "mu": round(m * 100, 1),
                       "cap": FUND_MAX * 100, "planned": None,
                       "why": ["기업 분석 2단계에 적은 지수 기대 수익의 평균을 병철 값으로 씀"] if idx_view is not None else []})
        S = S_full
    else:
        S = [row[:-1] for row in S_full[:-1]]
    n = len(mu)
    if sum(caps) < 1 - 1e-9:
        raise FinanceError("비중 상한을 모두 더해도 100% 가 안 됩니다 — 한 종목 최대를 올리거나 S&P 500 을 후보에 넣으세요")
    # 효율적 투자선
    gammas = [0.25 * (1.45 ** k) for k in range(26)]
    w0 = optimizer._project([1 / n] * n, caps)
    pts, seen = [], set()
    w = w0
    for g in gammas:
        w = _solve(mu, S, caps, g, w)
        s_ = _stats(w, mu, S, rf)
        key = (round(s_["vol"], 1), round(s_["exp"], 1))
        if key in seen:
            continue
        seen.add(key)
        pts.append({"gamma": round(g, 2), "raw": w[:], **s_})
    wmin = _solve([0.0] * n, S, caps, 1.0, w0)
    pts_sorted = sorted(pts, key=lambda p: p["vol"])
    spy_vol = math.sqrt(spy_var) * 100
    best = max(pts, key=lambda p: p["sharpe"] if p["sharpe"] is not None else -9)
    under = [p for p in pts if p["vol"] <= spy_vol + 1e-9]
    spy_pt = max(under, key=lambda p: p["exp"]) if under else None
    sets = {"sharpe": {"label": "샤프 최대 — 위험 한 단위당 초과 수익이 가장 큼", "raw": best["raw"]},
            "minvar": {"label": "최소 분산 — 기대 수익을 보지 않고 흔들림만 가장 작게", "raw": wmin}}
    if spy_pt:
        sets["spyrisk"] = {"label": f"S&P 500 위험 안 — 연 변동성 {spy_vol:.1f}% 이하에서 기대 수익 최대", "raw": spy_pt["raw"]}
    sets["equal"] = {"label": "같은 비중", "raw": [1 / n] * n}
    planned = [(a.get("planned") or 0) / 100 for a in assets]
    if sum(planned) > 0:
        sets["plan"] = {"label": "병철의 계획 비중 (합이 100% 가 되게 맞춤)", "raw": [x / sum(planned) for x in planned]}
    closes = [long_["closes"][a["ticker"]] for a in assets]
    spy_c = long_["closes"][BENCH]
    for k, v in sets.items():
        v.update(_stats(v["raw"], mu, S, rf))
        try:
            v["tolerance"] = P._tolerance(v["raw"], closes, long_["dates"], spy_c)
        except Exception as e:   # noqa: BLE001 — 판정은 덤
            v["tolerance"] = {"verdict": None, "verdict_text": f"S&P 500 비교를 못 했습니다 — {e}"}
        del v["raw"]
    for p in pts:
        del p["raw"]
    hint = None
    try:
        cs = corr_signals()
        if any(x["kind"] == "상관" and x.get("direction") == "up" for x in cs["signals"]):
            hint = "상관 전제 경보가 울렸습니다 — 최근에 더 같이 움직이는 짝이 있으니 위험 계산을 '1년+최근 3개월 섞기'로도 보세요."
    except Exception:   # noqa: BLE001
        pass
    return {"ok": True, "assets": assets, "frontier": [{"vol": p["vol"], "exp": p["exp"], "sharpe": p["sharpe"]} for p in pts_sorted],
            "sets": sets, "spy_vol": round(spy_vol, 2), "rf": round(rf * 100, 2), "rf_note": rf_note, "erp": erp, "trust": trust,
            "cap": round(cap * 100), "window": window, "with_index": with_index, "include_watch": include_watch,
            "start": long_["dates"][0], "end": long_["dates"][-1], "dropped": long_["dropped"], "errors": long_["errors"],
            "hint": hint, "not_advice": NOT_ADVICE,
            "reads": ("μ(기대 수익) = 시장 값(무위험 + β×위험 프리미엄) + 믿음 × (병철 값 − 시장 값). 투자 근거가 약화면 믿음 절반, 깨짐이면 0 + 비중 상한. "
                      "위험 = 종목 변동성과 상관으로 만든 공분산. 효율적 투자선 = 같은 위험에서 기대 수익이 가장 큰 조합들.")}


# ================================================================ 2) 상관 전제 vs 최근 상관

def _pair(a: str, b: str) -> tuple[str, str]:
    return (a, b) if a < b else (b, a)


def premise_pairs() -> dict:
    return {(r["a"], r["b"]): r for r in _q("SELECT * FROM fin_corr_premise WHERE active = 1")}


_snap_lock = threading.Lock()


def save_snapshot(reason: str = "병철이 새 기준", by: str = "byeong", reset: bool = False) -> dict:
    """지금 매수 결정 종목들의 1년 베타 보정 상관을 '전제한 상관'으로 남긴다.
    reset=False: 이미 전제가 있는 짝은 그대로, 새 짝만 더함 (매수 결정 때). reset=True: 모든 짝을 지금 값으로 (화면 버튼)."""
    from app.modules.finance import build
    syms = [p["ticker"] for p in build.decided()][:P.MAX_BASKET]
    if len(syms) < 2:
        return {"ok": False, "note": "매수 결정 종목이 둘 이상이어야 상관 전제를 남깁니다"}
    with _snap_lock:
        c = P.correlation(syms, "1y", None, 1.0, "beta", "auto")
        use, M, R = c["symbols"], c["matrix"], c["matrix_raw"] or c["matrix"]
        have = premise_pairs()
        added, kept = [], 0
        conn = _conn()
        try:
            with conn:
                for i in range(len(use)):
                    for j in range(i + 1, len(use)):
                        a, b = _pair(use[i], use[j])
                        if (a, b) in have and not reset:
                            kept += 1
                            continue
                        conn.execute("UPDATE fin_corr_premise SET active = 0 WHERE a = ? AND b = ? AND active = 1", (a, b))
                        conn.execute("INSERT INTO fin_corr_premise (a, b, r, r_raw, n_days, end, reason, by_who) VALUES (?,?,?,?,?,?,?,?)",
                                     (a, b, M[i][j], R[i][j], c["n_days"], c["end"], reason, by))
                        added.append(f"{a}–{b}")
                conn.execute("INSERT INTO fin_corr_premise_avg (symbols, avg, avg_raw, end, reason) VALUES (?,?,?,?,?)",
                             (json.dumps(use), c["avg_corr"], c["avg_corr_raw"], c["end"], reason))
        finally:
            conn.close()
    _CACHE.update(at=None, val=None)
    return {"ok": True, "added": added, "kept": kept, "end": c["end"], "avg": c["avg_corr"], "avg_raw": c["avg_corr_raw"]}


def snapshot_background(reason: str, by: str) -> None:
    threading.Thread(target=lambda: _safe(save_snapshot, reason, by, False), daemon=True).start()


def _safe(f, *a):
    try:
        f(*a)
    except Exception:   # noqa: BLE001
        pass


def _se(r0: float, r1: float) -> float:
    return math.sqrt((1 - r0 * r0) ** 2 / N_PRE + (1 - r1 * r1) ** 2 / N_NOW)


_CACHE = {"at": None, "val": None}


def corr_signals(max_age_min: int = 60) -> dict:
    """전제한 상관(짝마다) vs 최근 3개월 베타 보정 상관 → 경보. 전제가 하나도 없으면 지금 1년 값으로 '처음 기준'을 자동으로 남긴다."""
    from app.modules.finance import build
    if _CACHE["at"] and (datetime.now() - _CACHE["at"]).total_seconds() < max_age_min * 60:
        return _CACHE["val"]
    syms = [p["ticker"] for p in build.decided()][:P.MAX_BASKET]
    out = {"signals": [], "pairs": [], "market": None, "missing": [], "baseline": None}
    if len(syms) < 2:
        return out
    have = premise_pairs()
    if not have:
        save_snapshot("처음 기준(자동) — 이때의 1년 상관", "프로그램", False)
        have = premise_pairs()
    now = P.correlation(syms, "3m", None, 1.0, "beta", "auto")
    use, M, R = now["symbols"], now["matrix"], now["matrix_raw"] or now["matrix"]
    for i in range(len(use)):
        for j in range(i + 1, len(use)):
            a, b = _pair(use[i], use[j])
            pre = have.get((a, b))
            r1 = M[i][j]
            if pre is None:
                out["missing"].append(f"{a}–{b}")
                continue
            if r1 is None or pre["r"] is None:
                continue
            d = r1 - pre["r"]
            se = _se(pre["r"], r1)
            z = d / se if se else 0.0
            row = {"a": a, "b": b, "pre": round(pre["r"], 3), "now": round(r1, 3), "diff": round(d, 3), "z": round(z, 1),
                   "pre_raw": pre.get("r_raw"), "now_raw": R[i][j], "since": pre["end"], "reason": pre["reason"]}
            out["pairs"].append(row)
            if abs(d) >= MIN_DIFF and abs(z) >= 2:
                up = d > 0
                lvl = "강" if abs(z) >= 3 and up else "약"
                out["signals"].append({
                    "level": lvl, "kind": "상관", "direction": "up" if up else "down", "ticker": None, "name": f"{a} · {b}",
                    "premise_id": None, "premise": f"(전제한 상관) {a}–{b} 고유 상관 {pre['r']:+.2f} — {pre['end']} 1년 기준, {pre['reason']}",
                    "status": "깨짐" if lvl == "강" else "약화",
                    "why": (f"최근 3개월 {r1:+.2f} ({d:+.2f}, 우연으로 볼 수 있는 폭의 {abs(z):.1f}배) · 원래 수익률로는 "
                            f"{(pre.get('r_raw') or 0):+.2f} → {(R[i][j] or 0):+.2f} · 시장과 함께 움직이는 몫을 뺀 값"),
                    "checked_at": _now(),
                    "action": ("두 종목이 전제보다 같이 움직임 — 한 사건에 함께 흔들릴 수 있으니 둘의 합친 비중을 검토"
                               if up else "두 종목이 전제보다 따로 움직임 — 분산은 좋아졌지만 관계가 바뀐 이유(사업·고객 변화)를 확인")})
    out["pairs"].sort(key=lambda r: -abs(r["z"]))
    base = _q("SELECT avg, avg_raw, end, reason FROM fin_corr_premise_avg ORDER BY id DESC LIMIT 1")
    if base:
        b = base[0]
        out["baseline"] = b
        d_raw = (now["avg_corr_raw"] or 0) - (b["avg_raw"] or 0)
        d_beta = (now["avg_corr"] or 0) - (b["avg"] or 0)
        out["market"] = {"avg_raw_pre": b["avg_raw"], "avg_raw_now": now["avg_corr_raw"], "avg_pre": b["avg"], "avg_now": now["avg_corr"],
                         "d_raw": round(d_raw, 3), "d_beta": round(d_beta, 3)}
        if d_beta >= 0.10:
            out["signals"].append({"level": "강" if d_beta >= 0.2 else "약", "kind": "상관", "direction": "up", "ticker": None,
                                   "name": "포트폴리오 전체", "premise_id": None,
                                   "premise": f"(전제한 상관) 종목들의 고유 평균 상관 {b['avg']:+.2f} ({b['end']} 1년)",
                                   "status": "깨짐" if d_beta >= 0.2 else "약화",
                                   "why": f"최근 3개월 {now['avg_corr']:+.2f} ({d_beta:+.2f}) — 시장 몫을 빼도 함께 움직이는 정도가 늘어남",
                                   "checked_at": _now(), "action": "분산 효과가 실제로 줄어듦 — 같이 움직이기 시작한 짝을 위에서 보고 합친 비중을 검토"})
        elif d_raw >= 0.15:
            out["signals"].append({"level": "참고", "kind": "시장 동조화", "direction": "market", "ticker": None, "name": "포트폴리오 전체",
                                   "premise_id": None, "premise": "종목들이 따로 움직여 위험이 나뉜다",
                                   "status": "참고",
                                   "why": (f"원래 평균 상관 {b['avg_raw']:+.2f} → 최근 3개월 {now['avg_corr_raw']:+.2f}, "
                                           f"그런데 시장 몫을 뺀 평균은 {b['avg']:+.2f} → {now['avg_corr']:+.2f} 로 그대로"),
                                   "checked_at": _now(),
                                   "action": "종목끼리의 관계는 그대로 — 시장 전체가 함께 흔들리는 중. 종목 비중이 아니라 주식 전체 노출(지수·현금)의 문제"})
    _CACHE.update(at=datetime.now(), val=out)
    return out


def corr_status() -> dict:
    """화면용: 전제한 상관 짝 표 + 경보."""
    try:
        s = corr_signals(max_age_min=10)
    except FinanceError as e:
        return {"ok": False, "note": str(e)}
    return {"ok": True, **s, "reads": ("전제한 상관 = 매수 결정 때의 1년 베타 보정 상관(짝마다, 시장과 함께 움직이는 몫을 뺀 값). "
                                       "최근 = 3개월 베타 보정. '우연 폭의 몇 배' = 차이 ÷ 표준오차 — 2배 넘고 차이가 0.15 이상이면 경보.")}


# ================================================================ 3) 글로 된 전제의 확인 날짜

_D_FULL = re.compile(r"(20\d\d)[-./](\d{1,2})[-./](\d{1,2})")
_D_MON = re.compile(r"(20\d\d)[-./](\d{1,2})(?![-./]?\d)")
_D_KO = re.compile(r"(20\d\d)년\s*(\d{1,2})월(?:\s*(\d{1,2})일)?")


def _dates(text: str) -> list[date]:
    out = []
    t = text or ""
    for m in _D_FULL.finditer(t):
        try:
            out.append(date(int(m[1]), int(m[2]), int(m[3])))
        except ValueError:
            pass
    rest = _D_FULL.sub(" ", t)
    for m in _D_MON.finditer(rest):
        y, mo = int(m[1]), int(m[2])
        if 1 <= mo <= 12:
            out.append(date(y, mo, calendar.monthrange(y, mo)[1]))
    for m in _D_KO.finditer(t):
        y, mo = int(m[1]), int(m[2])
        if not 1 <= mo <= 12:
            continue
        try:
            out.append(date(y, mo, int(m[3])) if m[3] else date(y, mo, calendar.monthrange(y, mo)[1]))
        except ValueError:
            pass
    return sorted(set(out))


def due_scan() -> dict:
    """글로 된 전제마다 적어 둔 날짜 중 '전제를 만든 뒤 ~ 오늘'에 지났는데 그 뒤로 상태를 적지 않은 것 → 확인할 때 됨."""
    from app.modules.finance import build
    today = _today()
    names = {p["ticker"]: p["name"] for p in build.list_picks()}
    overdue, upcoming = [], []
    for pr in _q("SELECT id, ticker, kind, text, watch, status, checked_at, created_at FROM fin_premises WHERE active = 1 AND metric IS NULL"):
        made = datetime.strptime(pr["created_at"][:10], "%Y-%m-%d").date()
        checked = datetime.strptime(pr["checked_at"][:10], "%Y-%m-%d").date() if pr.get("checked_at") else None
        ds = [d for d in _dates(f"{pr['text']} {pr.get('watch') or ''}") if d > made]
        past = [d for d in ds if d <= today and (checked is None or checked < d)]
        soon = [d for d in ds if today < d <= today + timedelta(days=UPCOMING_DAYS)]
        base = {"premise_id": pr["id"], "ticker": pr["ticker"], "name": names.get(pr["ticker"], pr["ticker"]) if pr["ticker"] else "포트폴리오 전체",
                "kind": pr["kind"], "premise": pr["text"], "watch": pr.get("watch"), "status": pr["status"]}
        if past:
            overdue.append({**base, "due": past[-1].isoformat()})
        if soon:
            upcoming.append({**base, "due": soon[0].isoformat(), "in_days": (soon[0] - today).days})
    upcoming.sort(key=lambda x: x["due"])
    signals = [{"level": "확인", "kind": "확인할 때", "ticker": o["ticker"], "name": o["name"], "premise_id": o["premise_id"],
                "premise": o["premise"], "status": o["status"],
                "why": f"적어 둔 확인 날짜 {o['due']} 가 지났는데 그 뒤로 상태를 적지 않음 · 볼 것: {o.get('watch') or '—'}",
                "checked_at": None, "action": "결과(실적·공시·발표)를 보고 상태를 유지·약화·깨짐 중 하나로 적어 주세요"} for o in overdue]
    return {"overdue": overdue, "upcoming": upcoming, "signals": signals}
