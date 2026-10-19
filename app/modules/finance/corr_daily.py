"""매일 상관계수 기록 (v35, 병철 요청 2026-10-19 '종목 간 상관계수 업데이트를 매일 부탁할게').

무엇을: 내 계좌 종목(평가금액 큰 20개)과 저장한 바구니마다, 거래일 하루에 한 장씩 상관 행렬을 남긴다.
  기간 2가지(3개월 = 63거래일 · 1년 = 252거래일) × 보는 방식 2가지(원래 수익률 · 베타 보정).
  계산은 상관 실험실(portfolio.correlation)과 같다 — 일간 로그 수익률, 모든 종목과 기준 지수가 함께 거래된 날만,
  베타 보정 = 창 안에서 r = α + β·지수 를 맞춘 뒤 남은 몫(잔차)끼리의 상관. 기준 지수는 shared_benchmark(auto).
왜 매일: 상관은 고정된 값이 아니다. 같은 두 종목도 시장이 흔들리면 함께 움직이는 정도가 바뀐다(위기 때 1 에 가까워짐).
  매일 남겨 두면 '언제부터 같이 움직이기 시작했나 / 따로 놀기 시작했나'를 볼 수 있다 → 분산 효과가 줄어드는지 확인.
처음 한 번: 지난 BACKFILL(60) 거래일을 거슬러 계산해 둔다(그날까지의 가격만 써서 — 그날 알 수 있던 값 그대로).
언제: scheduler 가 아침 7시 뒤 하루 한 번(미국 장 마감 16:00 동부 = 한국 5~6시, 토스 일봉이 들어온 뒤).
표 fin_corr_daily(set_key, end, period, adjust) 한 줄 = 그 거래일까지의 창으로 계산한 행렬 하나.
계좌 세트(account)는 MCP 로 내보내지 않는다(portfolio.py 규칙과 같음). 과거 계산일 뿐 사라·팔라는 판단이 아니다.
"""
from __future__ import annotations

import json
import math
import threading
from datetime import datetime
from typing import Optional

from app.core.db import get_conn
from app.modules.finance import portfolio as P
from app.modules.finance.collect import FinanceError

WINDOWS = {"3m": 63, "1y": 252}
ADJUSTS = ("raw", "beta")
BACKFILL = 60            # 처음 기록할 때 거슬러 올라가는 거래일 수
KEEP_DAYS = 800          # 이보다 오래된 줄은 지움 (약 3년)
RUN_HOUR = 7             # 아침 7시 뒤 (미국 장 마감 + 토스 일봉)
BIG_MOVE = 0.2           # 1주·1달 사이 상관이 이만큼 바뀌면 '크게 바뀜'

SCHEMA = """
CREATE TABLE IF NOT EXISTS fin_corr_daily (
    set_key   TEXT NOT NULL,          -- account | basket:<이름>
    end       TEXT NOT NULL,          -- 창의 마지막 거래일 (YYYY-MM-DD)
    period    TEXT NOT NULL,          -- 3m | 1y
    adjust    TEXT NOT NULL,          -- raw | beta
    set_name  TEXT NOT NULL,
    symbols   TEXT NOT NULL,          -- JSON 목록 (행렬 순서)
    matrix    TEXT NOT NULL,          -- JSON n×n
    avg       REAL,                   -- 짝마다 상관의 평균
    beta      TEXT,                   -- JSON 종목별 β (지수 대비, 그 창)
    bench     TEXT,                   -- 쓴 기준 지수 (쉼표)
    n_days    INTEGER,
    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    PRIMARY KEY (set_key, end, period, adjust)
);
CREATE INDEX IF NOT EXISTS fin_corr_daily_set ON fin_corr_daily(set_key, period, adjust, end);
"""

_lock = threading.Lock()
STATE = {"running": False, "last": None, "error": None, "progress": None}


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


# ---------------------------------------------------------------- 무엇을 기록하나

def sets(include_account: bool = True) -> list[dict]:
    """기록할 종목 묶음: 내 계좌(평가금액 큰 20개) + 저장한 바구니. 종목이 둘 안 되는 묶음은 뺌."""
    out = []
    if include_account:
        snap = P.latest_snapshot()
        items = sorted((snap or {}).get("items") or [], key=lambda it: -(it.get("value_krw") or 0))
        held = [it["symbol"] for it in items if it.get("symbol")]
        held += [m["symbol"] for m in (P._setting("portfolio_manual") or []) if m.get("symbol") and m["symbol"] not in held]
        held = list(dict.fromkeys(held))[:P.MAX_BASKET]
        if len(held) >= 2:
            out.append({"key": "account", "name": "내 계좌", "symbols": held})
    for bk in P._setting("corr_baskets") or []:
        syms = list(dict.fromkeys(bk.get("symbols") or []))[:P.MAX_BASKET]
        if bk.get("name") and len(syms) >= 2:
            out.append({"key": f"basket:{bk['name']}", "name": bk["name"], "symbols": syms})
    return out


# ---------------------------------------------------------------- 계산

def _series(symbols: list[str], need_days: int) -> dict:
    """종목·기준 지수 종가를 함께 거래된 날짜에 맞춰 로그 수익률로. → {use, dates, rets, bret, per, used, errors}."""
    years = need_days / 252 + 0.3
    got = {s: P._closes(s, years) for s in symbols}
    errors = {s: e for s, (c, e) in got.items() if e}
    use = [s for s in symbols if len(got[s][0]) >= 30]
    if len(use) < 2:
        raise FinanceError("일봉을 받은 종목이 둘이 안 됩니다" + (" — " + "; ".join(errors.values()) if errors else ""))
    bm = P.shared_benchmark(use, "auto")
    bclose = {}
    for b in bm["used"]:
        c, e = P._closes(b, years)
        if len(c) < 30:
            raise FinanceError(f"기준 지수 {b} 일봉을 받지 못했습니다" + (f" — {e}" if e else ""))
        bclose[b] = c
    dates = sorted(set.intersection(*(set(got[s][0]) for s in use), *(set(c) for c in bclose.values())))
    if len(dates) < 22:
        raise FinanceError("함께 거래된 날이 20일이 안 됩니다")

    def lr(c):
        return [math.log(c[dates[t]] / c[dates[t - 1]]) for t in range(1, len(dates))]
    return {"use": use, "dates": dates, "rets": [lr(got[s][0]) for s in use], "bret": {b: lr(c) for b, c in bclose.items()},
            "per": bm["per"], "used": bm["used"], "errors": errors}


def _snapshot(S: dict, end_i: int, window: int, adjust: str) -> Optional[dict]:
    """dates[end_i] 로 끝나는 window 거래일 창의 상관 행렬. 수익률 t 는 dates[t] → dates[t+1] 의 하루."""
    hi = end_i                      # 수익률 인덱스는 날짜보다 하나 적음: 마지막 수익률 = rets[end_i - 1]
    lo = max(0, hi - window)
    if hi - lo < 20:
        return None
    rets = [r[lo:hi] for r in S["rets"]]
    betas = []
    if adjust == "beta":
        adj = []
        for s, r in zip(S["use"], rets):
            m = S["bret"][S["per"][s]][lo:hi]
            e, mm = P.adjust_returns(r, m, "beta")
            adj.append(e)
            betas.append(round(mm["beta"], 2))
        rets = adj
    else:
        for s, r in zip(S["use"], rets):
            betas.append(round(P.market_model(r, S["bret"][S["per"][s]][lo:hi])["beta"], 2))
    corr = P._corr_from_cov(P._cov(rets))
    n = len(S["use"])
    offs = [corr[i][j] for i in range(n) for j in range(i + 1, n) if corr[i][j] is not None]
    return {"matrix": [[None if v is None else round(v, 3) for v in row] for row in corr],
            "avg": round(sum(offs) / len(offs), 4) if offs else None, "beta": betas, "n_days": hi - lo}


def record_set(st: dict, backfill: Optional[int] = None) -> dict:
    """한 묶음: 아직 기록 안 된 거래일만 계산해 넣는다(처음이면 지난 BACKFILL 거래일까지)."""
    S = _series(st["symbols"], max(WINDOWS.values()) + BACKFILL + 5)
    sym_json = json.dumps(S["use"], ensure_ascii=False)
    have = {(r["end"], r["period"], r["adjust"]) for r in
            _q("SELECT end, period, adjust FROM fin_corr_daily WHERE set_key = ? AND symbols = ?", (st["key"], sym_json))}
    # 처음(또는 종목 구성이 바뀐 뒤 처음)이면 지난 BACKFILL 거래일까지, 아니면 최근 5거래일 중 빠진 날만
    back = backfill if backfill is not None else (BACKFILL if not have else 5)
    dates = S["dates"]
    rows, ends = [], []
    for k in range(back, -1, -1):
        end_i = len(dates) - 1 - k
        if end_i < 21:
            continue
        ends.append(dates[end_i])
        for per, win in WINDOWS.items():
            for adj in ADJUSTS:
                if (dates[end_i], per, adj) in have:
                    continue
                snap = _snapshot(S, end_i, win, adj)
                if snap:
                    rows.append((st["key"], dates[end_i], per, adj, st["name"], sym_json,
                                 json.dumps(snap["matrix"]), snap["avg"], json.dumps(snap["beta"]), ",".join(S["used"]), snap["n_days"]))
    if rows:
        c = _conn()
        try:
            with c:
                c.executemany("INSERT OR REPLACE INTO fin_corr_daily (set_key, end, period, adjust, set_name, symbols, matrix, avg, beta, bench, n_days) "
                              "VALUES (?,?,?,?,?,?,?,?,?,?,?)", rows)
        finally:
            c.close()
    return {"set": st["name"], "added": len(rows), "last_end": dates[-1], "dropped": [s for s in st["symbols"] if s not in S["use"]],
            "errors": S["errors"]}


def run(force: bool = False) -> dict:
    """모든 묶음을 기록 (scheduler 하루 한 번 · 화면 [지금 기록]). → {done, errors, headline}."""
    if not _lock.acquire(blocking=False):
        raise FinanceError("상관 기록이 이미 도는 중입니다")
    try:
        STATE.update(running=True, error=None)
        done, errors = [], []
        all_sets = sets()
        for i, st in enumerate(all_sets, 1):
            STATE["progress"] = f"{i}/{len(all_sets)} {st['name']}"
            try:
                done.append(record_set(st))
            except FinanceError as e:
                errors.append(f"{st['name']}: {e}")
            except Exception as e:   # noqa: BLE001 — 한 묶음이 망가져도 나머지는
                errors.append(f"{st['name']}: {type(e).__name__} {e}")
        c = _conn()
        try:
            with c:
                c.execute("DELETE FROM fin_corr_daily WHERE end < date('now', ?)", (f"-{KEEP_DAYS} days",))
        finally:
            c.close()
        head = headline()
        res = {"at": _now(), "day": datetime.now().strftime("%Y-%m-%d"), "done": done, "errors": errors, "headline": head}
        P._set_setting("corr_daily_at", res)
        STATE.update(last=res, progress=None)
        return res
    except Exception as e:
        STATE["error"] = f"{type(e).__name__}: {e}"
        raise
    finally:
        STATE["running"] = False
        _lock.release()


def run_background(force: bool = False) -> None:
    if STATE["running"]:
        raise FinanceError("상관 기록이 이미 도는 중입니다")

    def go():
        try:
            run(force)
        except Exception:   # noqa: BLE001 — STATE 에 남음
            pass
    threading.Thread(target=go, name="corr-daily", daemon=True).start()


def due() -> bool:
    now = datetime.now()
    if now.hour < RUN_HOUR:
        return False
    last = (P._setting("corr_daily_at") or {}).get("day")
    return last != now.strftime("%Y-%m-%d")


# ---------------------------------------------------------------- 읽기

def _rows(set_key: str, period: str, adjust: str, limit: int = 400) -> list[dict]:
    rows = _q("SELECT end, symbols, matrix, avg, beta, bench, n_days, set_name FROM fin_corr_daily "
              "WHERE set_key = ? AND period = ? AND adjust = ? ORDER BY end DESC LIMIT ?", (set_key, period, adjust, limit))
    for r in rows:
        r["symbols"] = json.loads(r["symbols"])
        r["matrix"] = json.loads(r["matrix"])
        r["beta"] = json.loads(r["beta"] or "[]")
    return rows[::-1]


def _pair(r: dict, a: str, b: str) -> Optional[float]:
    s = r["symbols"]
    if a not in s or b not in s:
        return None
    return r["matrix"][s.index(a)][s.index(b)]


def history(set_key: str, period: str = "3m", adjust: str = "beta", days: int = 120) -> dict:
    """한 묶음의 기록: 평균 상관 흐름 · 최근 행렬 · 1주(5거래일)·1달(21거래일) 전과 견줘 가장 많이 바뀐 짝 · 종목별 평균 상관 변화."""
    if period not in WINDOWS or adjust not in ADJUSTS:
        raise FinanceError(f"period 는 {list(WINDOWS)}, adjust 는 {list(ADJUSTS)} 중 하나")
    rows = _rows(set_key, period, adjust, days)
    if not rows:
        return {"set_key": set_key, "period": period, "adjust": adjust, "rows": 0, "series": [], "latest": None, "movers": []}
    last = rows[-1]
    w1 = rows[-6] if len(rows) >= 6 else None
    m1 = rows[-22] if len(rows) >= 22 else rows[0] if len(rows) > 1 else None
    syms = last["symbols"]
    n = len(syms)
    movers = []
    for i in range(n):
        for j in range(i + 1, n):
            a, b = syms[i], syms[j]
            now = last["matrix"][i][j]
            if now is None:
                continue
            pw = _pair(w1, a, b) if w1 else None
            pm = _pair(m1, a, b) if m1 else None
            movers.append({"a": a, "b": b, "now": now, "w1": pw, "m1": pm,
                           "d_w1": round(now - pw, 3) if pw is not None else None,
                           "d_m1": round(now - pm, 3) if pm is not None else None,
                           "series": [x for x in (_pair(r, a, b) for r in rows[-60:])]})
    key = lambda x: -abs(x["d_m1"] if x["d_m1"] is not None else (x["d_w1"] or 0))   # noqa: E731
    movers.sort(key=key)
    for x in movers:
        x["big"] = any(d is not None and abs(d) >= BIG_MOVE for d in (x["d_w1"], x["d_m1"]))

    def each(r):   # 종목마다 다른 종목들과의 평균 상관
        s = r["symbols"]
        return {sym: (lambda v: round(sum(v) / len(v), 3) if v else None)(
            [r["matrix"][i][j] for j in range(len(s)) if j != i and r["matrix"][i][j] is not None]) for i, sym in enumerate(s)}
    e_now, e_m1 = each(last), each(m1) if m1 else {}
    stocks = [{"s": s, "now": e_now.get(s), "m1": e_m1.get(s), "d_m1": round(e_now[s] - e_m1[s], 3) if e_now.get(s) is not None and e_m1.get(s) is not None else None,
               "beta": last["beta"][k] if k < len(last["beta"]) else None} for k, s in enumerate(syms)]
    names = P._names(syms)
    return {"set_key": set_key, "set_name": last["set_name"], "period": period, "adjust": adjust, "rows": len(rows),
            "series": [{"end": r["end"], "avg": r["avg"]} for r in rows],
            "latest": {"end": last["end"], "symbols": syms, "names": [names.get(s, s) for s in syms], "matrix": last["matrix"],
                       "avg": last["avg"], "bench": last["bench"], "n_days": last["n_days"]},
            "compare": {"w1": w1["end"] if w1 else None, "m1": m1["end"] if m1 else None,
                        "avg_w1": w1["avg"] if w1 else None, "avg_m1": m1["avg"] if m1 else None},
            "movers": movers[:12], "all_movers": movers, "stocks": sorted(stocks, key=lambda x: -abs(x["d_m1"] or 0)),
            "big_move": BIG_MOVE, "not_advice": P.NOT_ADVICE}


def headline() -> list[str]:
    """묶음마다 한 줄 (베타 보정 · 3개월): 평균 상관 1주 전 → 지금, 가장 크게 바뀐 짝."""
    out = []
    for st in sets():
        try:
            h = history(st["key"], "3m", "beta", 40)
        except Exception:   # noqa: BLE001
            continue
        if not h["latest"]:
            continue
        c = h["compare"]
        line = f"{st['name']}: 평균 상관(베타 보정·3개월) {h['latest']['avg']:+.2f}"
        if c.get("avg_w1") is not None:
            line += f" (1주 전 {c['avg_w1']:+.2f})"
        mv = max((m for m in h["all_movers"] if m["d_w1"] is not None), key=lambda m: abs(m["d_w1"]), default=None)
        if mv:
            line += f" · 1주 동안 가장 크게 바뀐 짝 {mv['a']}–{mv['b']} {mv['w1']:+.2f}→{mv['now']:+.2f}"
        out.append(line)
    return out


def overview(include_account: bool = True) -> dict:
    """화면 첫 칸: 기록하는 묶음 · 마지막 실행 · 한 줄 요약."""
    have = {r["set_key"]: r for r in _q("SELECT set_key, MAX(end) AS last_end, COUNT(DISTINCT end) AS days FROM fin_corr_daily GROUP BY set_key")}
    sts = [{**st, "last_end": (have.get(st["key"]) or {}).get("last_end"), "days": (have.get(st["key"]) or {}).get("days") or 0}
           for st in sets(include_account)]
    last = P._setting("corr_daily_at") or {}
    if not include_account:
        last = {k: v for k, v in last.items() if k != "headline"}
        last["headline"] = [h for h in (last.get("headline") or []) if not h.startswith("내 계좌")]
    return {"sets": sts, "last": last, "state": dict(STATE), "windows": {"3m": "3개월 (63거래일)", "1y": "1년 (252거래일)"},
            "adjusts": {"raw": P.ADJ_LABEL["raw"], "beta": P.ADJ_LABEL["beta"]}, "run_hour": RUN_HOUR}
