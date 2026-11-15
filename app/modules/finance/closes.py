"""지난 거래일 종가판 (v45, 병철 요청 2026-11-11 '내 계좌는 거래일 종가 기준으로 기재 · 상단 지표는 전부 지난 거래일 종가를 기준으로').

아침 신문 맨 위 시세판과 '내 계좌' 칸을 모두 '끝난 지난 거래일의 종가'로 맞춘다.
  기준일: 미국 것(지수·VIX·미국채·달러·유가·금) = 끝난 지난 미국 정규장(ref_us, SPY 일봉에서 장 마감 시각이 지난 마지막 날),
          한국 것(코스피·코스닥·원/달러) = 끝난 지난 한국 정규장(ref_kr, 15:30 이 지난 마지막 날). 장중·장외로 미리 생긴 봉은 쓰지 않는다.
  출처: 미국 지수 = store.index_quotes(FRED 종가, 늦는 날은 ETF 등락률로 이은 추정 — 그대로 표시) · 코스피·코스닥·원/달러 = 토스 일봉(fin_ohlc)
        · 미국채 2년·10년 = 미 재무부 일별 수익률 곡선(그날 저녁에 올라옴 — FRED 는 하루 늦음) · VIX·달러 인덱스·WTI·브렌트·금 = Yahoo 일봉(그날 종가).
        재무부·Yahoo 가 막히면 원래 쓰던 FRED·토스 값으로 대신하되, 그 값의 날짜가 기준일보다 오래됐으면 late=True 로 표시한다(화면이 '○일 종가'를 눈에 띄게).
  내 계좌: 최근 계좌 기록의 보유 수량 × 종목 일봉의 지난 거래일 종가. 하루 등락률 = Σ수량×(종가−전 거래일 종가) / Σ수량×전 거래일 종가,
        매수가 대비 = Σ수량×종가 / Σ수량×평균 매수가 − 1 (통화 기준 — 환율 변동은 뺌). 금액·수량은 내보내지 않고 비율만 낸다.
        수량은 계좌를 마지막으로 읽은 때의 것이라, 장 마감 뒤에 사고판 것이 있으면 그만큼 어긋난다.
"""
from __future__ import annotations

import csv
import io
import json
import urllib.parse
from datetime import date, datetime, timedelta
from typing import Optional

from app.modules.finance import collect, news
from app.modules.finance import portfolio as P

UA = news.UA_BROWSER
# (id, 이름, 묶음, 단위, rate, Yahoo 심볼, 막혔을 때 markets 의 id)
YAHOO_CELLS = [
    ("VIX", "VIX (변동성 지수)", "지수", "pt", False, "^VIX", "VIX"),
    ("SOX", "필라델피아 반도체", "지수", "pt", False, "^SOX", None),
    ("DXY", "달러 인덱스 (DXY)", "환율", "지수", False, "DX-Y.NYB", None),
    ("WTI", "원유 WTI (선물)", "원자재", "$/배럴", False, "CL=F", "WTI"),
    ("BRENT", "원유 브렌트 (선물)", "원자재", "$/배럴", False, "BZ=F", "BRENT"),
    ("GOLD", "금 (선물)", "원자재", "$/온스", False, "GC=F", None),
]
KR_CELLS = [("KOSPI", "코스피"), ("KOSDAQ", "코스닥"), ("USDKRW", "원/달러")]


def _finished_us(d: str, now: datetime) -> bool:
    from app.modules.finance import perf
    return perf.close_kst(date.fromisoformat(d)) <= now


def _finished_kr(d: str, now: datetime) -> bool:
    t = date.fromisoformat(d)
    return datetime(t.year, t.month, t.day, 15, 30) <= now


def refs(now: Optional[datetime] = None) -> dict:
    """끝난 지난 거래일 — {us, kr}. 일봉이 없으면 None."""
    from app.modules.finance import markets
    now = now or news._kst()
    since = (now.date() - timedelta(days=20)).isoformat()
    us = [r[0] for r in P.ohlc_rows("SPY", since) if _finished_us(r[0], now)]
    kr = [r[0] for r in P.ohlc_rows(markets._key("toss_ind", "KOSPI"), since) if _finished_kr(r[0], now)]
    return {"us": us[-1] if us else None, "kr": kr[-1] if kr else None}


def _cell(cid, name, group, unit, rate, rows: list[tuple], ref: Optional[str], src: str) -> Optional[dict]:
    """rows = [(날짜, 종가)] 오름차순. 기준일(ref) 까지의 마지막 값과 그 전 값."""
    rows = [(d, c) for d, c in rows if c is not None and (ref is None or d <= ref)]
    if not rows:
        return None
    (d, c), prev = rows[-1], (rows[-2][1] if len(rows) > 1 else None)
    out = {"id": cid, "name": name, "group": group, "unit": unit, "rate": rate, "close": round(c, 4), "date": d, "ref": ref,
           "late": bool(ref and d < ref), "src": src, "change": None, "change_pct": None}
    if prev:
        out["change"] = round(c - prev, 4)
        out["change_pct"] = None if rate else round((c / prev - 1) * 100, 2)
    return out


def _yahoo(sym: str) -> list[tuple]:
    """Yahoo 일봉 종가 [(거래일, 종가)] — 거래소 시각 기준 날짜."""
    raw = collect._get(f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(sym)}?range=1mo&interval=1d", ua=UA, timeout=20)
    res = (json.loads(raw).get("chart") or {}).get("result") or []
    if not res:
        return []
    off = (res[0].get("meta") or {}).get("gmtoffset") or 0
    ts = res[0].get("timestamp") or []
    cl = (((res[0].get("indicators") or {}).get("quote") or [{}])[0]).get("close") or []
    out = {}
    for t, c in zip(ts, cl):
        if c is not None:
            out[(datetime(1970, 1, 1) + timedelta(seconds=t + off)).date().isoformat()] = float(c)
    return sorted(out.items())


def _treasury(year: int) -> dict:
    """미 재무부 일별 수익률 곡선 → {'2 Yr': [(날짜, %)], '10 Yr': [...]}"""
    url = (f"https://home.treasury.gov/resource-center/data-chart-center/interest-rates/daily-treasury-rates.csv/{year}/all"
           f"?type=daily_treasury_yield_curve&field_tdr_date_value={year}&page&_format=csv")
    raw = collect._get(url, ua=UA, timeout=25).decode("utf-8-sig", "replace")
    out = {"2 Yr": [], "10 Yr": []}
    for row in csv.DictReader(io.StringIO(raw)):
        try:
            d = datetime.strptime((row.get("Date") or "").strip(), "%m/%d/%Y").date().isoformat()
        except ValueError:
            continue
        for k in out:
            try:
                out[k].append((d, float(row[k])))
            except (KeyError, TypeError, ValueError):
                pass
    return {k: sorted(v) for k, v in out.items()}


def _market_rows(mid: str) -> tuple[list[tuple], str]:
    """markets.py 가 고른 출처의 일봉 [(날짜, 종가)] 과 출처 이름 (DB 만 읽음)."""
    from app.modules.finance import markets
    m = markets.BY_ID[mid]
    cat = markets._setting("toss_ind_catalog") or {}
    ch = markets.choose(m, cat) or next(((k, s) for k, s in m["src"] if k != "toss_ind"), None)
    if not ch:
        return [], ""
    kind, sym = ch
    key = sym.upper() if kind == "etf" else markets._key(kind, sym)
    since = (date.today() - timedelta(days=30)).isoformat()
    return [(r[0], r[4]) for r in P.ohlc_rows(key, since)], {"toss_ind": "토스증권", "fred": "FRED", "etf": f"{sym} ETF"}.get(kind, kind)


def board(now: Optional[datetime] = None) -> dict:
    """시세판 — 모두 끝난 지난 거래일 종가. → {ref_us, ref_kr, indices, markets, late[], errors[]}"""
    from app.modules.finance import store
    now = now or news._kst()
    rf = refs(now)
    out = {"ref_us": rf["us"], "ref_kr": rf["kr"], "indices": [], "markets": [], "late": [], "errors": []}
    try:
        for i in store.index_quotes(spark_days=1)["indices"]:
            if i.get("close") is None:
                continue
            est = bool(i.get("estimated"))
            out["indices"].append({"id": i["id"], "name": i["name"], "close": i["close"], "change_pct": i.get("change_pct"), "date": i.get("date"),
                                   "month_pct": i.get("month_pct"), "ytd_pct": i.get("ytd_pct"), "estimated": est, "ref": rf["us"],
                                   "late": bool(rf["us"] and i.get("date") and i["date"] < rf["us"]), "src": "FRED" + (" · ETF 로 이은 추정" if est else "")})
    except Exception as e:   # noqa: BLE001 — 한 칸이 비어도 신문은 낸다
        out["errors"].append(f"지수: {type(e).__name__} {e}"[:160])
    cells = []
    for cid, name in KR_CELLS:
        try:
            rows, src = _market_rows(cid)
            rows = [(d, c) for d, c in rows if _finished_kr(d, now)]
            c = _cell(cid, name, "지수" if cid != "USDKRW" else "환율", "pt" if cid != "USDKRW" else "원", False, rows, rf["kr"], src)
            if c:
                cells.append(c)
        except Exception as e:   # noqa: BLE001
            out["errors"].append(f"{name}: {type(e).__name__} {e}"[:160])
    try:   # 미국채 — 재무부(그날 저녁 발표). 1월 초에는 지난해 것도 읽어 전일 대비를 낸다
        y = int((rf["us"] or now.strftime("%Y-%m-%d"))[:4])
        tr = _treasury(y)
        if len(tr["10 Yr"]) < 2:
            prev = _treasury(y - 1)
            tr = {k: prev[k] + tr[k] for k in tr}
        for cid, name, k in (("US2Y", "미국채 2년", "2 Yr"), ("US10Y", "미국채 10년", "10 Yr")):
            c = _cell(cid, name, "금리", "%", True, tr[k], rf["us"], "미 재무부")
            if c:
                cells.append(c)
    except Exception as e:   # noqa: BLE001
        out["errors"].append(f"미국채(재무부): {type(e).__name__} {e}"[:160])
    for cid, name in (("US2Y", "미국채 2년"), ("US10Y", "미국채 10년")):   # 재무부가 막혔으면 FRED 로
        if not any(c["id"] == cid for c in cells):
            try:
                rows, src = _market_rows(cid)
                c = _cell(cid, name, "금리", "%", True, rows, rf["us"], src)
                if c:
                    cells.append(c)
            except Exception:   # noqa: BLE001
                pass
    by = {c["id"]: c for c in cells}
    if "US2Y" in by and "US10Y" in by and by["US2Y"]["date"] == by["US10Y"]["date"]:
        a, b = by["US10Y"], by["US2Y"]
        sp = {"id": "US10Y2Y", "name": "장단기 금리차 (10년−2년)", "group": "금리", "unit": "%p", "rate": True, "close": round(a["close"] - b["close"], 4),
              "date": a["date"], "ref": rf["us"], "late": a["late"], "src": a["src"], "change_pct": None,
              "change": None if a["change"] is None or b["change"] is None else round(a["change"] - b["change"], 4)}
        cells.append(sp)
    for cid, name, group, unit, rate, ysym, fallback in YAHOO_CELLS:
        c = None
        try:
            rows = [(d, v) for d, v in _yahoo(ysym) if _finished_us(d, now)]
            c = _cell(cid, name, group, unit, rate, rows, rf["us"], "Yahoo")
        except Exception as e:   # noqa: BLE001
            out["errors"].append(f"{name}(Yahoo): {type(e).__name__} {e}"[:160])
        if c is None and fallback:
            try:
                rows, src = _market_rows(fallback)
                from app.modules.finance import markets
                c = _cell(cid, markets.BY_ID[fallback]["name"], group, markets.BY_ID[fallback].get("unit") or unit, rate, rows, rf["us"], src)
            except Exception:   # noqa: BLE001
                c = None
        if c:
            cells.append(c)
    order = ["KOSPI", "KOSDAQ", "USDKRW", "VIX", "SOX", "DXY", "US2Y", "US10Y", "US10Y2Y", "WTI", "BRENT", "GOLD"]
    out["markets"] = sorted(cells, key=lambda c: order.index(c["id"]) if c["id"] in order else 99)
    out["late"] = [f"{c['name']} {c['date']}" for c in out["indices"] + out["markets"] if c.get("late")]
    return out


def account(sessions: dict[str, list[dict]]) -> tuple[dict, dict]:
    """내 계좌를 지난 거래일 종가로. sessions = {종목: news._sessions 결과(끝난 거래일들)}.
    → ({date, day_rate, pl_rate, n, n_missing, dates, taken_at, basis}, {종목: {close, date, move, pl_rate, weight}})  — 금액·수량은 내보내지 않는다."""
    snap = P.latest_snapshot() or {}
    fx = (snap.get("summary") or {}).get("fx") or 0
    tot_v = tot_p = tot_c = 0.0
    per, dates, missing = {}, {}, 0
    for it in snap.get("items") or []:
        sym = str(it.get("symbol") or "").upper()
        qty, avg = it.get("qty") or 0, it.get("avg") or 0
        s = (sessions.get(sym) or [None])[-1]
        if not sym or not qty or not s or not s.get("close"):
            missing += bool(sym and qty)
            continue
        f = (fx or 1.0) if (it.get("currency") or "").upper() == "USD" else 1.0   # 통화를 섞어 더할 때만 쓰는 환산 (비율에는 환율 변동이 안 들어감)
        close, prev = s["close"], s["close"] / (1 + s["move"] / 100)
        v, p, c = qty * close * f, qty * prev * f, qty * avg * f
        tot_v, tot_p, tot_c = tot_v + v, tot_p + p, tot_c + c
        per[sym] = {"close": close, "date": s["date"], "move": s["move"], "pl_rate": round((close / avg - 1) * 100, 2) if avg else None, "_v": v}
        dates[s["date"]] = dates.get(s["date"], 0) + 1
    for sym, r in per.items():
        r["weight"] = round(r.pop("_v") / tot_v * 100, 2) if tot_v else None
    acc = {"basis": "종가", "date": max(dates) if dates else None, "dates": dates, "n": len(per), "n_missing": missing,
           "day_rate": round((tot_v / tot_p - 1) * 100, 2) if tot_p else None, "pl_rate": round((tot_v / tot_c - 1) * 100, 2) if tot_c else None,
           "taken_at": snap.get("taken_at")}
    return acc, per


def yahoo_sessions(sym: str, n: int = 5, now: Optional[datetime] = None) -> list[dict]:
    """토스 일봉이 지난 거래일 것을 못 받았을 때(가끔 401) Yahoo 일봉으로 대신 — news._sessions 와 같은 모양(지수 대비는 없음)."""
    from app.modules.finance import perf
    now = now or news._kst()
    rows = [(d, c) for d, c in _yahoo(sym) if _finished_us(d, now)]
    out = []
    for i in range(1, len(rows)):
        (d, c), pc = rows[i], rows[i - 1][1]
        if c and pc:
            out.append({"date": d, "close_at": perf.close_kst(date.fromisoformat(d)), "close": round(c, 4), "move": round((c / pc - 1) * 100, 2), "excess": None, "big": False, "src": "Yahoo"})
    return out[-n:]


# ---------------------------------------------------------------- v48 한국 거래일 (조간 신문을 내는 날)
# 병철 2026-11-15 '휴장일에는 신문 작성하지 마, 대신 휴장일 이후 첫 거래일에는 휴장일에 있던 이슈까지 전부 확인하는 걸로'.
# 휴장일 = 한국 증시가 쉬는 날(토·일 + 아래 공휴일·연말 휴장). 달력은 손으로 적은 것이라 임시공휴일·선거일처럼 바뀌는 날은
# config finance.json "kr_holidays": ["YYYY-MM-DD", …] 로 더하고 "kr_trading_days": […] 로 뺄 수 있다.
KR_HOLIDAYS = {
    "2026-12-25", "2026-12-31",
    "2027-01-01", "2027-02-08", "2027-02-09", "2027-03-01", "2027-05-05", "2027-05-13", "2027-08-16", "2027-09-14", "2027-09-15", "2027-09-16",
    "2027-10-04", "2027-10-11", "2027-12-27", "2027-12-31",
}


def is_kr_trading_day(d=None) -> bool:
    d = d or news._kst().date()
    if hasattr(d, "date"):
        d = d.date()
    iso = d.isoformat()
    try:
        from app.modules.finance import collect
        cfg = collect.config()
        if iso in set(cfg.get("kr_trading_days") or []):
            return True
        extra = set(cfg.get("kr_holidays") or [])
    except Exception:   # noqa: BLE001
        extra = set()
    return d.weekday() < 5 and iso not in KR_HOLIDAYS and iso not in extra


def closed_days_before(d=None) -> list[str]:
    """d(기본 오늘) 바로 앞에 이어진 휴장일들 (오래된 날부터) — 휴장 뒤 첫 거래일의 신문이 '어느 날들의 소식까지 담았나'를 밝히려고."""
    d = d or news._kst().date()
    if hasattr(d, "date"):
        d = d.date()
    out = []
    x = d - timedelta(days=1)
    while not is_kr_trading_day(x) and len(out) < 12:
        out.append(x.isoformat())
        x -= timedelta(days=1)
    return out[::-1]
