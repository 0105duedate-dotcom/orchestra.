"""금융 ① 내 포트폴리오 · 상관 + 맨 위 지수 캔들 (v20, 병철 요청 2026-10-10).

세 가지를 한다 — 계산은 표준 라이브러리만 (노트북에 numpy 가 없어도 돈다).
1. 캔들과 이동평균: 일봉(fin_ohlc)을 주봉·월봉으로 묶고, 종가의 5·10·20·60·120·200 봉 단순 이동평균을 붙인다.
   미국 지수 자체의 시가·고가·저가는 무료로 받을 곳이 없어서(FRED 는 종가만, 토스증권은 미국 지수 없음, Alpha Vantage 지수는 유료)
   지수를 그대로 따라가는 ETF(ONEQ·SPY·DIA·IWM) 일봉으로 '대신' 그린다. 모양(오르내림)은 같고 값의 크기만 다르다.
2. 내 계좌: 토스증권 Open API 의 보유 종목 조회(읽기만)로 종목별·계좌 수익률 → 히트맵. 하루 한 줄씩 남겨 계좌 수익률 추이도 본다.
   계좌 조회가 막히면(권한·키 없음) 화면에서 보유 종목을 직접 적고, 현재가는 일봉 종가로 계산한다.
3. 상관계수 실험실: 고른 종목들의 '일간 수익률'끼리 상관계수 행렬, 변동성, 포트폴리오 변동성, 위험 기여도, 최소 분산 비중.
   가격끼리가 아니라 수익률끼리 보는 이유: 가격은 둘 다 오르기만 해도 상관이 1 에 가깝게 나온다(가짜 상관).

규칙: 사라·팔라는 판단은 쓰지 않는다. 최소 분산 비중은 '과거 자료로 계산한 결과'일 뿐 추천이 아니다(화면에 고정 문구).
계좌 정보는 이 노트북 DB 에만 둔다 — MCP 도구로 내보내지 않는다(다른 회사 모델이 읽지 않게).
"""
import json
import math
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from typing import Optional

from app.core.db import get_conn
from app.modules.finance import collect
from app.modules.finance.collect import FinanceError

MA_WINDOWS = (5, 10, 20, 60, 120, 200)
TF_LABEL = {"d": "일봉", "w": "주봉", "m": "월봉"}
TF_YEARS = {"d": 3, "w": 10, "m": 25}           # 이동평균 200 봉까지 그리려면 필요한 해 수 (월봉 200개 ≈ 17년)
PERIOD_DAYS = {"3m": 63, "6m": 126, "1y": 252, "3y": 756}
PERIOD_LABEL = {"3m": "3개월", "6m": "6개월", "1y": "1년", "3y": "3년"}
RECHECK_HOURS = 3                               # 같은 종목 일봉을 다시 확인하는 간격
MAX_BASKET = 20
SYMBOL_RE = re.compile(r"^[A-Z0-9][A-Z0-9.\-]{0,11}$")
NOT_ADVICE = "과거 수익률로 계산한 결과일 뿐 앞으로도 같다는 뜻이 아니며, 사거나 팔라는 추천이 아닙니다."


def _q(sql: str, params=()) -> list[dict]:
    conn = get_conn()
    try:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]
    finally:
        conn.close()


def _setting(key: str, default=None):
    from app.modules.finance.store import get_setting
    return get_setting(key, default)


def _set_setting(key: str, value) -> None:
    from app.modules.finance.store import set_setting
    set_setting(key, value)


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def clean_symbol(s: str) -> str:
    s = (s or "").strip().upper()
    if not SYMBOL_RE.match(s):
        raise FinanceError(f"종목 코드 '{s}' 를 알아보지 못했습니다 (미국은 티커 예: PLTR, 국내는 6자리 예: 005930)")
    return s


# ---------------------------------------------------------------- 일봉 받기·보관 (fin_ohlc)

_locks: dict[str, threading.Lock] = {}
_locks_guard = threading.Lock()


def _lock_for(sym: str) -> threading.Lock:
    with _locks_guard:
        return _locks.setdefault(sym, threading.Lock())


def ohlc_rows(symbol: str, since: Optional[str] = None) -> list[tuple]:
    sql = "SELECT date, open, high, low, close, volume FROM fin_ohlc WHERE symbol = ?"
    params: list = [symbol]
    if since:
        sql += " AND date >= ?"
        params.append(since)
    conn = get_conn()
    try:
        return [tuple(r) for r in conn.execute(sql + " ORDER BY date", params).fetchall()]
    finally:
        conn.close()


def ensure_ohlc(symbol: str, years: float = 3, force: bool = False) -> dict:
    """일봉이 years 해만큼 있게 한다. 처음이면 과거까지 넘겨 받고, 그다음엔 3시간마다 최근 것만 다시 받는다.
    실패해도 이미 있는 값은 그대로 쓴다. → {rows, error, fetched}"""
    sym = clean_symbol(symbol)
    want_from = (date.today() - timedelta(days=int(365.25 * years))).isoformat()
    with _lock_for(sym):
        rows = ohlc_rows(sym)
        meta = _setting(f"ohlc:{sym}") or {}
        asked_from = meta.get("from") or "9999-12-31"
        need_full = not rows or (asked_from > want_from and rows[0][0] > want_from)
        checked = meta.get("checked") or ""
        try:
            fresh = (datetime.now() - datetime.strptime(checked, "%Y-%m-%d %H:%M:%S")).total_seconds() < RECHECK_HOURS * 3600
        except ValueError:
            fresh = False
        if not (need_full or force or not fresh):
            return {"rows": rows, "error": meta.get("error"), "fetched": False}
        start = want_from if need_full else (date.fromisoformat(rows[-1][0]) - timedelta(days=10)).isoformat()
        err = None
        try:
            got = collect.fetch_ohlc(sym, start)
            collect.save_ohlc(sym, got)
            rows = ohlc_rows(sym)
        except FinanceError as e:
            err = str(e)
        except Exception as e:      # 네트워크 등 — 있는 값으로
            err = f"{type(e).__name__} {e}"
        _set_setting(f"ohlc:{sym}", {"checked": _now(), "error": err,
                                     "from": min(asked_from, want_from) if (need_full and not err) else meta.get("from")})
        return {"rows": rows, "error": err, "fetched": True}


# ---------------------------------------------------------------- 캔들: 일·주·월봉 + 이동평균

def resample(rows: list[tuple], tf: str) -> list[dict]:
    """일봉 → 주봉(월~금 한 주)·월봉. 시가 = 첫날 시가, 고가 = 가장 높은 값, 저가 = 가장 낮은 값, 종가 = 마지막 날 종가.
    t = 그 봉의 첫 거래일(월봉은 YYYY-MM)."""
    out: list[dict] = []
    key_prev = None
    for d, o, h, l, c, v in rows:
        if tf == "w":
            iso = date.fromisoformat(d).isocalendar()
            key = (iso[0], iso[1])
        elif tf == "m":
            key = d[:7]
        else:
            key = d
        if key != key_prev:
            out.append({"t": d[:7] if tf == "m" else d, "o": o, "h": h, "l": l, "c": c, "v": v, "end": d})
            key_prev = key
        else:
            b = out[-1]
            b["h"] = max(b["h"], h)
            b["l"] = min(b["l"], l)
            b["c"] = c
            b["end"] = d
            if v is not None:
                b["v"] = (b["v"] or 0) + v
    return out


def sma(values: list[float], n: int) -> list[Optional[float]]:
    """단순 이동평균: 최근 n 개 값의 평균. 앞쪽 n−1 개는 값이 모자라 비움(None)."""
    out: list[Optional[float]] = []
    s = 0.0
    for i, x in enumerate(values):
        s += x
        if i >= n:
            s -= values[i - n]
        out.append(round(s / n, 4) if i >= n - 1 else None)
    return out


def _index_meta(symbol: str) -> Optional[dict]:
    for ix in collect.index_list():
        if (ix.get("candle") or "").upper() == symbol:
            return ix
    return None


def candles(symbol: str, tf: str = "d", n: int = 250) -> dict:
    """한 종목(또는 지수 대신 ETF)의 캔들 n 개와 이동평균. 이동평균은 전체 기간으로 계산한 뒤 자르므로 앞쪽도 정확하다."""
    if tf not in TF_LABEL:
        raise FinanceError("tf 는 d(일봉)·w(주봉)·m(월봉) 중 하나")
    sym = clean_symbol(symbol)
    got = ensure_ohlc(sym, TF_YEARS[tf])
    bars = resample(got["rows"], tf)
    closes = [b["c"] for b in bars]
    ma = {str(k): sma(closes, k)[-n:] for k in MA_WINDOWS}
    shown = bars[-n:]
    ix = _index_meta(sym)
    first = got["rows"][0][0] if got["rows"] else None
    return {
        "symbol": sym, "tf": tf, "tf_label": TF_LABEL[tf], "bars": shown, "ma": ma,
        "total": len(bars), "first": first, "last": got["rows"][-1][0] if got["rows"] else None,
        "ma_ready": {str(k): len(bars) >= k for k in MA_WINDOWS},
        "index": {"id": ix["id"], "name": ix["name"], "note": collect.CANDLE_PROXY_NOTE.get(sym)} if ix else None,
        "name": ix["name"] if ix else _names([sym]).get(sym, sym),
        "error": got["error"], "source": collect.PRICE_SOURCE_LABEL.get(collect.price_source()),
        "adjusted": "수정주가(분할 등 반영)",
    }


_bg = {"running": False}


def _bg_index_ohlc() -> None:
    if _bg["running"]:
        return
    _bg["running"] = True

    def go():
        try:
            refresh_index_ohlc()
        finally:
            _bg["running"] = False
    threading.Thread(target=go, name="finance-index-ohlc", daemon=True).start()


def refresh_index_ohlc() -> dict:
    done, errors = {}, []
    for ix in collect.index_list():
        sym = (ix.get("candle") or "").upper()
        if not sym:
            continue
        r = ensure_ohlc(sym, TF_YEARS["m"])
        done[sym] = len(r["rows"])
        if r["error"]:
            errors.append(f"캔들 {ix['name']}({sym}): {r['error']}")
    return {"done": done, "errors": errors}


def index_candles(n: int = 40) -> dict:
    """맨 위 지수 칸의 작은 캔들(최근 n 거래일). DB 에 있는 것만 읽고, 비어 있으면 뒤에서 받기 시작한다(첫 받기는 1~2분)."""
    out, missing = [], False
    for ix in collect.index_list():
        sym = (ix.get("candle") or "").upper()
        rows = ohlc_rows(sym)[-n:] if sym else []
        if sym and not rows:
            missing = True
        out.append({"id": ix["id"], "name": ix["name"], "symbol": sym or None, "note": collect.CANDLE_PROXY_NOTE.get(sym),
                    "bars": [{"t": d, "o": o, "h": h, "l": l, "c": c} for d, o, h, l, c, _ in rows]})
    if missing and collect.price_source() == "toss":
        _bg_index_ohlc()
    return {"indices": out, "loading": _bg["running"]}


# ---------------------------------------------------------------- 이름

def _names(symbols: list[str]) -> dict:
    from app.modules.finance.store import company_names
    names = company_names(symbols)
    snap = latest_snapshot()
    if snap:
        for it in snap["items"]:
            if it.get("name") and (names.get(it["symbol"]) in (None, it["symbol"])):
                names[it["symbol"]] = it["name"]
    for it in _setting("portfolio_manual") or []:
        if it.get("name") and names.get(it["symbol"]) in (None, it["symbol"]):
            names[it["symbol"]] = it["name"]
    return names


# ---------------------------------------------------------------- 내 계좌

def _f(v) -> Optional[float]:
    try:
        return None if v is None else float(v)
    except (TypeError, ValueError):
        return None


def _mask(no: Optional[str]) -> str:
    s = re.sub(r"\D", "", str(no or ""))
    return f"****{s[-4:]}" if len(s) >= 4 else "****"


def _usdkrw() -> tuple[Optional[float], str]:
    """환율은 1시간 보관 (화면을 열 때마다 묻지 않게)."""
    c = _setting("usdkrw") or {}
    try:
        if c.get("rate") and (datetime.now() - datetime.strptime(c["at"], "%Y-%m-%d %H:%M:%S")).total_seconds() < 3600:
            return c["rate"], c["source"]
    except (KeyError, ValueError):
        pass
    rate, src = collect.fetch_usdkrw()
    if rate:
        _set_setting("usdkrw", {"rate": rate, "source": src, "at": _now()})
        return rate, src
    return c.get("rate"), (c.get("source") or src) + (" (지난 값)" if c.get("rate") else "")


def _krw(amount: Optional[float], currency: str, fx: Optional[float]) -> Optional[float]:
    if amount is None:
        return None
    if currency == "KRW":
        return amount
    return amount * fx if fx else None


def _finish(items: list[dict], fx: Optional[float]) -> tuple[list[dict], dict]:
    """원화 환산·비중·계좌 합계."""
    for it in items:
        it["value_krw"] = _krw(it.get("value"), it["currency"], fx)
        it["cost_krw"] = _krw(it.get("cost"), it["currency"], fx)
        it["pl_krw"] = _krw(it.get("pl"), it["currency"], fx)
        it["day_pl_krw"] = _krw(it.get("day_pl"), it["currency"], fx)
    total_v = sum(it["value_krw"] or 0 for it in items)
    total_c = sum(it["cost_krw"] or 0 for it in items)
    day_pl = sum(it["day_pl_krw"] or 0 for it in items)
    for it in items:
        it["weight"] = round(it["value_krw"] / total_v * 100, 2) if total_v and it["value_krw"] is not None else None
    items.sort(key=lambda x: -(x["value_krw"] or 0))
    by_cur = {}
    for it in items:
        g = by_cur.setdefault(it["currency"], {"cost": 0.0, "value": 0.0, "pl": 0.0, "n": 0})
        g["cost"] += it.get("cost") or 0
        g["value"] += it.get("value") or 0
        g["pl"] += it.get("pl") or 0
        g["n"] += 1
    for g in by_cur.values():
        g["pl_rate"] = round(g["pl"] / g["cost"] * 100, 2) if g["cost"] else None
    prev_v = total_v - day_pl
    summary = {
        "cost_krw": round(total_c), "value_krw": round(total_v), "pl_krw": round(total_v - total_c),
        "pl_rate": round((total_v / total_c - 1) * 100, 2) if total_c else None,
        "day_pl_krw": round(day_pl), "day_rate": round(day_pl / prev_v * 100, 2) if prev_v else None,
        "by_currency": by_cur, "fx": fx, "n": len(items),
    }
    return items, summary


def _toss_items(overviews: list[dict]) -> list[dict]:
    merged: dict[str, dict] = {}
    for ov in overviews:
        for x in ov.get("items") or []:
            sym = str(x.get("symbol") or "").upper()
            if not sym:
                continue
            mv, pl, dpl = x.get("marketValue") or {}, x.get("profitLoss") or {}, x.get("dailyProfitLoss") or {}
            it = {"symbol": sym, "name": x.get("name") or sym, "market": x.get("marketCountry") or ("KR" if collect.is_kr_symbol(sym) else "US"),
                  "currency": (x.get("currency") or ("KRW" if collect.is_kr_symbol(sym) else "USD")).upper(),
                  "qty": _f(x.get("quantity")) or 0.0, "avg": _f(x.get("averagePurchasePrice")), "last": _f(x.get("lastPrice")),
                  "cost": _f(mv.get("purchaseAmount")), "value": _f(mv.get("amount")),
                  "pl": _f(pl.get("amount")), "pl_rate": None if _f(pl.get("rate")) is None else round(_f(pl.get("rate")) * 100, 2),
                  "pl_rate_after_cost": None if _f(pl.get("rateAfterCost")) is None else round(_f(pl.get("rateAfterCost")) * 100, 2),
                  "day_pl": _f(dpl.get("amount")), "day_rate": None if _f(dpl.get("rate")) is None else round(_f(dpl.get("rate")) * 100, 2)}
            if it["cost"] is None and it["avg"] is not None:
                it["cost"] = it["avg"] * it["qty"]
            if it["value"] is None and it["last"] is not None:
                it["value"] = it["last"] * it["qty"]
            if sym in merged:   # 계좌가 여럿이면 같은 종목을 합친다
                m = merged[sym]
                for k in ("qty", "cost", "value", "pl", "day_pl"):
                    m[k] = (m.get(k) or 0) + (it.get(k) or 0)
                m["avg"] = m["cost"] / m["qty"] if m["qty"] else m["avg"]
                m["pl_rate"] = round(m["pl"] / m["cost"] * 100, 2) if m["cost"] else None
                prev = (m["value"] or 0) - (m["day_pl"] or 0)
                m["day_rate"] = round(m["day_pl"] / prev * 100, 2) if prev else None
                m["pl_rate_after_cost"] = None
            else:
                merged[sym] = it
    return list(merged.values())


def _save_snapshot(source: str, summary: dict, items: list[dict]) -> None:
    from app.modules.finance.collect import _kst_now
    day = _kst_now().strftime("%Y-%m-%d")
    conn = get_conn()
    try:
        with conn:
            conn.execute("INSERT INTO fin_portfolio_days (day, taken_at, source, summary, items) VALUES (?, ?, ?, ?, ?) "
                         "ON CONFLICT(day) DO UPDATE SET taken_at = excluded.taken_at, source = excluded.source, "
                         "summary = excluded.summary, items = excluded.items",
                         (day, _now(), source, json.dumps(summary, ensure_ascii=False), json.dumps(items, ensure_ascii=False)))
    finally:
        conn.close()


def refresh_holdings() -> dict:
    """토스증권에서 보유 종목을 받아 오늘 줄로 남긴다. 계좌 번호는 끝 4자리만 남긴다."""
    if not collect.toss_ready():
        raise FinanceError("토스증권 키(.env TOSS_CLIENT_ID·TOSS_CLIENT_SECRET)가 없습니다 — 보유 종목을 직접 적어 주세요.")
    try:
        accounts = [a for a in collect.fetch_toss_accounts() if a.get("accountSeq") is not None]
        accounts = [a for a in accounts if (a.get("accountType") or "BROKERAGE") == "BROKERAGE"] or accounts
        if not accounts:
            raise FinanceError("토스증권에 조회할 수 있는 주식 계좌가 없습니다.")
        overviews = [collect.fetch_toss_holdings(a["accountSeq"]) for a in accounts]
        fx, fx_src = _usdkrw()
        items, summary = _finish(_toss_items(overviews), fx)
        if len(overviews) == 1:   # 계좌 하나면 토스가 계산한 계좌 수익률(현재 환율로 원화 환산)을 그대로
            ov = overviews[0]
            r = _f((ov.get("profitLoss") or {}).get("rate"))
            ra = _f((ov.get("profitLoss") or {}).get("rateAfterCost"))
            dr = _f((ov.get("dailyProfitLoss") or {}).get("rate"))
            if r is not None:
                summary["pl_rate"] = round(r * 100, 2)
            if ra is not None:
                summary["pl_rate_after_cost"] = round(ra * 100, 2)
            if dr is not None:
                summary["day_rate"] = round(dr * 100, 2)
        summary.update(fx_source=fx_src, accounts=[_mask(a.get("accountNo")) for a in accounts],
                       source_label="토스증권 계좌")
        _save_snapshot("toss", summary, items)
        _set_setting("portfolio_at", {"at": _now(), "error": None, "source": "toss"})
        return {"items": len(items), "accounts": len(accounts)}
    except FinanceError as e:
        _set_setting("portfolio_at", {"at": _now(), "error": str(e), "source": "toss"})
        raise


def set_manual(rows: list[dict]) -> list[dict]:
    """직접 적은 보유 종목 [{symbol, qty, avg, currency?, name?}] — 비우면 지움."""
    out = []
    for r in rows:
        sym = clean_symbol(r.get("symbol") or "")
        qty, avg = _f(r.get("qty")), _f(r.get("avg"))
        if not qty or qty <= 0 or avg is None or avg <= 0:
            raise FinanceError(f"{sym}: 수량과 평균 단가는 0 보다 큰 숫자여야 합니다")
        cur = (r.get("currency") or ("KRW" if collect.is_kr_symbol(sym) else "USD")).upper()
        if cur not in ("KRW", "USD"):
            raise FinanceError(f"{sym}: 통화는 KRW 또는 USD")
        out.append({"symbol": sym, "qty": qty, "avg": avg, "currency": cur, "name": (r.get("name") or "").strip() or None})
    _set_setting("portfolio_manual", out)
    return out


def compute_manual() -> Optional[dict]:
    """직접 적은 보유 종목을 최근 종가로 평가 (오늘 손익 = 마지막 종가 ÷ 그 전 종가)."""
    manual = _setting("portfolio_manual") or []
    if not manual:
        return None
    fx, fx_src = _usdkrw()
    items, errors = [], []
    for m in manual:
        got = ensure_ohlc(m["symbol"], 1)
        rows = got["rows"]
        if got["error"] and not rows:
            errors.append(f"{m['symbol']}: {got['error']}")
        last = rows[-1][4] if rows else None
        prev = rows[-2][4] if len(rows) > 1 else None
        cost = m["qty"] * m["avg"]
        value = m["qty"] * last if last else None
        items.append({"symbol": m["symbol"], "name": m.get("name") or m["symbol"], "market": "KR" if collect.is_kr_symbol(m["symbol"]) else "US",
                      "currency": m["currency"], "qty": m["qty"], "avg": m["avg"], "last": last, "cost": cost, "value": value,
                      "pl": value - cost if value is not None else None,
                      "pl_rate": round((value / cost - 1) * 100, 2) if value is not None and cost else None,
                      "day_pl": (last - prev) * m["qty"] if last and prev else None,
                      "day_rate": round((last / prev - 1) * 100, 2) if last and prev else None,
                      "price_date": rows[-1][0] if rows else None})
    names = _names([i["symbol"] for i in items])
    for it in items:
        if it["name"] == it["symbol"]:
            it["name"] = names.get(it["symbol"], it["symbol"])
    items, summary = _finish(items, fx)
    summary.update(fx_source=fx_src, accounts=[], source_label="직접 입력 (최근 종가로 평가)", errors=errors)
    _save_snapshot("manual", summary, items)
    return {"summary": summary, "items": items, "taken_at": _now(), "source": "manual"}


def latest_snapshot(source: Optional[str] = None) -> Optional[dict]:
    sql = "SELECT * FROM fin_portfolio_days" + (" WHERE source = ?" if source else "") + " ORDER BY day DESC LIMIT 1"
    rows = _q(sql, (source,) if source else ())
    if not rows:
        return None
    r = rows[0]
    return {"day": r["day"], "taken_at": r["taken_at"], "source": r["source"],
            "summary": json.loads(r["summary"]), "items": json.loads(r["items"])}


def history(days: int = 400) -> list[dict]:
    out = []
    for r in _q("SELECT day, source, summary FROM fin_portfolio_days ORDER BY day DESC LIMIT ?", (days,)):
        s = json.loads(r["summary"])
        out.append({"day": r["day"], "source": r["source"], "pl_rate": s.get("pl_rate"), "day_rate": s.get("day_rate"),
                    "value_krw": s.get("value_krw"), "cost_krw": s.get("cost_krw")})
    return out[::-1]


def portfolio(refresh: str = "auto") -> dict:
    """화면 ① 의 계좌 칸. refresh = auto(30분 넘었으면 새로) | now | no."""
    meta = _setting("portfolio_at") or {}
    toss = collect.toss_ready()
    manual = _setting("portfolio_manual") or []
    err = None
    if toss and refresh != "no":
        stale = True
        try:
            stale = (datetime.now() - datetime.strptime(meta.get("at") or "", "%Y-%m-%d %H:%M:%S")).total_seconds() > 1800
        except ValueError:
            pass
        if refresh == "now" or stale:
            try:
                refresh_holdings()
            except FinanceError as e:
                err = str(e)
            except Exception as e:
                err = f"{type(e).__name__} {e}"
            meta = _setting("portfolio_at") or {}
    err = err or meta.get("error")
    snap = latest_snapshot("toss") if toss else None
    if snap and not err:
        cur = {**snap, "source": "toss"}
    elif manual:
        cur = compute_manual()
    else:
        cur = snap   # 계좌 조회가 막혔으면 마지막으로 받은 것이라도
    return {"toss_ready": toss, "error": err, "checked_at": meta.get("at"), "manual": manual,
            "current": cur, "history": history(), "note": "수익률 = (평가금액 ÷ 매입금액 − 1). 미국 주식은 현재 환율로 원화 환산."}


# ---------------------------------------------------------------- 상관계수 실험실

def _closes(symbol: str, years: float) -> tuple[dict, Optional[str]]:
    got = ensure_ohlc(symbol, years)
    return {d: c for d, _o, _h, _l, c, _v in got["rows"]}, got["error"]


def _cov(rets: list[list[float]]) -> list[list[float]]:
    n, t = len(rets), len(rets[0])
    means = [sum(r) / t for r in rets]
    dev = [[x - m for x in r] for r, m in zip(rets, means)]
    cov = [[0.0] * n for _ in range(n)]
    for i in range(n):
        for j in range(i, n):
            v = sum(a * b for a, b in zip(dev[i], dev[j])) / (t - 1)
            cov[i][j] = cov[j][i] = v
    return cov


def _corr_from_cov(cov: list[list[float]]) -> list[list[Optional[float]]]:
    n = len(cov)
    sd = [math.sqrt(cov[i][i]) for i in range(n)]
    return [[(1.0 if i == j else round(cov[i][j] / (sd[i] * sd[j]), 4)) if sd[i] and sd[j] else None
             for j in range(n)] for i in range(n)]


def _proj_capped_simplex(v: list[float], cap: float) -> list[float]:
    """합이 1, 0 ≤ w ≤ cap 인 비중 중에서 v 와 가장 가까운 것 (τ 를 이분법으로 찾음: w = clip(v − τ, 0, cap))."""
    lo, hi = min(v) - cap - 1, max(v) + 1
    for _ in range(80):
        tau = (lo + hi) / 2
        s = sum(min(max(x - tau, 0.0), cap) for x in v)
        if s > 1:
            lo = tau
        else:
            hi = tau
    tau = (lo + hi) / 2
    w = [min(max(x - tau, 0.0), cap) for x in v]
    s = sum(w)
    return [x / s for x in w] if s else [1 / len(v)] * len(v)


def min_variance(cov: list[list[float]], cap: float = 1.0, iters: int = 800) -> list[float]:
    """공매도 없이(비중 ≥ 0) 한 종목 최대 cap 아래에서 포트폴리오 분산 wᵀΣw 가 가장 작은 비중.
    가속 투영 경사 하강(FISTA): 분산이 줄어드는 쪽으로 조금씩 옮기고, 매번 '합 1·0~cap' 안으로 되돌린다."""
    n = len(cov)
    cap = max(cap, 1.0 / n + 1e-9)
    lip = 2 * max(sum(abs(x) for x in row) for row in cov) or 1.0
    step = 1.0 / lip
    w = [1.0 / n] * n
    y, tk = w[:], 1.0
    for _ in range(iters):
        g = [2 * sum(cov[i][j] * y[j] for j in range(n)) for i in range(n)]
        w_new = _proj_capped_simplex([y[i] - step * g[i] for i in range(n)], cap)
        tk_new = (1 + math.sqrt(1 + 4 * tk * tk)) / 2
        y = [w_new[i] + (tk - 1) / tk_new * (w_new[i] - w[i]) for i in range(n)]
        if max(abs(a - b) for a, b in zip(w_new, w)) < 1e-10:
            w = w_new
            break
        w, tk = w_new, tk_new
    return w


def _port_stats(w: list[float], cov: list[list[float]], vol: list[float]) -> dict:
    n = len(w)
    sw = [sum(cov[i][j] * w[j] for j in range(n)) for i in range(n)]
    var = sum(w[i] * sw[i] for i in range(n))
    pvol = math.sqrt(max(var, 0) * 252) * 100
    avg_vol = sum(w[i] * vol[i] for i in range(n))
    return {
        "w": [round(x * 100, 2) for x in w],
        "vol": round(pvol, 2),                                   # 포트폴리오 연 변동성 %
        "avg_vol": round(avg_vol, 2),                            # 종목 변동성을 비중대로 평균한 값 % (분산 효과가 없을 때)
        "div_ratio": round(avg_vol / pvol, 3) if pvol else None,  # 1 보다 클수록 섞어서 위험이 줄어든 것
        "rc": [round(w[i] * sw[i] / var * 100, 1) if var else None for i in range(n)],   # 위험 기여도 % (합 100)
    }


def correlation(symbols: list[str], period: str = "1y", weights: Optional[dict] = None, cap: float = 1.0) -> dict:
    """고른 종목들의 일간 로그 수익률 상관계수 행렬 + 변동성 + 비중별 포트폴리오 위험.
    모든 종목이 함께 거래된 날만 쓴다(국내·미국이 섞이면 두 나라가 모두 연 날)."""
    if period not in PERIOD_DAYS:
        raise FinanceError(f"period 는 {list(PERIOD_DAYS)} 중 하나")
    syms = []
    for s in symbols:
        s = clean_symbol(s)
        if s not in syms:
            syms.append(s)
    if len(syms) < 2:
        raise FinanceError("종목을 둘 이상 골라 주세요")
    if len(syms) > MAX_BASKET:
        raise FinanceError(f"한 번에 {MAX_BASKET}개까지")
    days = PERIOD_DAYS[period]
    years = days / 252 + 0.2
    with ThreadPoolExecutor(max_workers=3) as ex:
        got = dict(zip(syms, ex.map(lambda s: _closes(s, years), syms)))
    errors = {s: e for s, (c, e) in got.items() if e}
    dropped = [s for s, (c, _) in got.items() if len(c) < 30]
    use = [s for s in syms if s not in dropped]
    if len(use) < 2:
        raise FinanceError("일봉을 받은 종목이 둘이 안 됩니다 — " + "; ".join(errors.values()))
    common = set.intersection(*(set(got[s][0]) for s in use))
    dates = sorted(common)[-(days + 1):]
    if len(dates) < 21:
        raise FinanceError("함께 거래된 날이 20일이 안 됩니다 (상장한 지 얼마 안 된 종목이 있나요?)")
    rets = [[math.log(got[s][0][dates[t]] / got[s][0][dates[t - 1]]) for t in range(1, len(dates))] for s in use]
    cov = _cov(rets)
    corr = _corr_from_cov(cov)
    vol = [round(math.sqrt(cov[i][i] * 252) * 100, 2) for i in range(len(use))]
    ret = [round((got[s][0][dates[-1]] / got[s][0][dates[0]] - 1) * 100, 2) for s in use]
    n = len(use)
    offs = [corr[i][j] for i in range(n) for j in range(i + 1, n) if corr[i][j] is not None]
    pairs = sorted(((corr[i][j], use[i], use[j]) for i in range(n) for j in range(i + 1, n) if corr[i][j] is not None))
    avg_corr_each = [round(sum(corr[i][j] for j in range(n) if j != i and corr[i][j] is not None) / (n - 1), 3) for i in range(n)]

    sets = {"equal": {"label": "같은 비중", **_port_stats([1 / n] * n, cov, vol)}}
    acct = _account_weights(use)
    if acct:
        sets["account"] = {"label": "내 계좌 비중", "held": acct["held"], **_port_stats(acct["w"], cov, vol)}
    if weights:
        raw = [max(_f(weights.get(s)) or 0.0, 0.0) for s in use]
        if sum(raw) > 0:
            sets["custom"] = {"label": "직접 정한 비중", **_port_stats([x / sum(raw) for x in raw], cov, vol)}
    cap = min(max(_f(cap) or 1.0, 0.05), 1.0)
    sets["minvar"] = {"label": "최소 분산 (계산)" + (f" · 한 종목 최대 {round(cap * 100)}%" if cap < 1 else ""),
                      **_port_stats(min_variance(cov, cap), cov, vol)}
    names = _names(use)
    return {
        "symbols": use, "names": [names.get(s, s) for s in use], "period": period, "period_label": PERIOD_LABEL[period],
        "n_days": len(dates) - 1, "start": dates[0], "end": dates[-1],
        "matrix": corr, "vol": vol, "ret": ret, "avg_corr_each": avg_corr_each,
        "avg_corr": round(sum(offs) / len(offs), 3) if offs else None,
        "pairs_low": [{"a": a, "b": b, "r": r} for r, a, b in pairs[:3]],
        "pairs_high": [{"a": a, "b": b, "r": r} for r, a, b in pairs[::-1][:3]],
        "sets": sets, "errors": errors, "dropped": dropped,
        "mixed_markets": len({collect.is_kr_symbol(s) for s in use}) > 1,
        "not_advice": NOT_ADVICE,
    }


def _account_weights(symbols: list[str]) -> Optional[dict]:
    snap = latest_snapshot()
    if not snap:
        return None
    val = {it["symbol"]: it.get("value_krw") or 0 for it in snap["items"]}
    w = [val.get(s, 0) for s in symbols]
    if sum(w) <= 0:
        return None
    return {"w": [x / sum(w) for x in w], "held": [s for s in symbols if val.get(s)]}


def correlation_pair(a: str, b: str, period: str = "1y", window: int = 60) -> dict:
    """두 종목: 기간 전체 상관 + 굴러가는(rolling) window 일 상관 + 같은 출발점(100)으로 맞춘 가격."""
    a, b = clean_symbol(a), clean_symbol(b)
    if period not in PERIOD_DAYS:
        raise FinanceError(f"period 는 {list(PERIOD_DAYS)} 중 하나")
    window = min(max(int(window), 20), 250)
    days = PERIOD_DAYS[period]
    ca, ea = _closes(a, days / 252 + window / 252 + 0.2)
    cb, eb = _closes(b, days / 252 + window / 252 + 0.2)
    dates = sorted(set(ca) & set(cb))
    if len(dates) < window + 2:
        raise FinanceError("두 종목이 함께 거래된 날이 모자랍니다: " + " ".join(filter(None, [ea, eb])))
    ra = [math.log(ca[dates[t]] / ca[dates[t - 1]]) for t in range(1, len(dates))]
    rb = [math.log(cb[dates[t]] / cb[dates[t - 1]]) for t in range(1, len(dates))]

    def pearson(x, y):
        mx, my = sum(x) / len(x), sum(y) / len(y)
        sx = math.sqrt(sum((v - mx) ** 2 for v in x))
        sy = math.sqrt(sum((v - my) ** 2 for v in y))
        return sum((p - mx) * (q - my) for p, q in zip(x, y)) / (sx * sy) if sx and sy else None

    roll = [pearson(ra[i - window:i], rb[i - window:i]) for i in range(window, len(ra) + 1)]
    show = min(days, len(roll))
    roll_dates = dates[-show:]
    shown = dates[-(min(days, len(ra)) + 1):]
    full = pearson(ra[-(len(shown) - 1):], rb[-(len(shown) - 1):])
    base_a, base_b = ca[shown[0]], cb[shown[0]]
    names = _names([a, b])
    return {"a": a, "b": b, "name_a": names.get(a, a), "name_b": names.get(b, b), "window": window,
            "period_label": PERIOD_LABEL[period], "corr": round(full, 4) if full is not None else None,
            "roll_dates": roll_dates, "roll": [round(x, 4) if x is not None else None for x in roll[-show:]],
            "dates": shown, "a_norm": [round(ca[d] / base_a * 100, 2) for d in shown],
            "b_norm": [round(cb[d] / base_b * 100, 2) for d in shown]}


def pool() -> dict:
    """상관 실험실 왼쪽 종목 모음: 내 계좌 종목 · 관심 기업 · 심층 분석 · 저장한 바구니 · 직접 넣은 종목."""
    snap = latest_snapshot()
    held = [it["symbol"] for it in snap["items"]] if snap else []
    held += [m["symbol"] for m in (_setting("portfolio_manual") or []) if m["symbol"] not in held]
    tracked = [r["ticker"] for r in _q("SELECT ticker FROM fin_companies ORDER BY ticker")]
    extra = _setting("corr_extra") or []
    baskets = _setting("corr_baskets") or []
    allsyms = list(dict.fromkeys(held + tracked + extra + [s for bk in baskets for s in bk.get("symbols", [])]))
    names = _names(allsyms)
    return {"held": held, "tracked": [t for t in tracked if t not in held], "extra": [e for e in extra if e not in held and e not in tracked],
            "names": names, "baskets": baskets, "periods": PERIOD_LABEL}


def add_extra(symbol: str) -> list[str]:
    sym = clean_symbol(symbol)
    got = ensure_ohlc(sym, 1.2)
    if not got["rows"]:
        raise FinanceError(got["error"] or f"{sym}: 일봉을 받지 못했습니다")
    extra = _setting("corr_extra") or []
    if sym not in extra:
        extra.append(sym)
        _set_setting("corr_extra", extra[-60:])
    return extra


def remove_extra(symbol: str) -> list[str]:
    sym = (symbol or "").strip().upper()
    extra = [s for s in (_setting("corr_extra") or []) if s != sym]
    _set_setting("corr_extra", extra)
    return extra


def save_baskets(baskets: list[dict]) -> list[dict]:
    out = []
    for bk in baskets[:30]:
        name = (bk.get("name") or "").strip()[:40]
        syms = [clean_symbol(s) for s in bk.get("symbols") or []][:MAX_BASKET]
        if not name or len(syms) < 2:
            raise FinanceError("바구니에는 이름과 종목 둘 이상이 필요합니다")
        out.append({"name": name, "symbols": syms, "weights": bk.get("weights") or None,
                    "saved_at": bk.get("saved_at") or _now()})
    _set_setting("corr_baskets", out)
    return out


# ---------------------------------------------------------------- 자동 받기 (scheduler 가 부름)

def refresh_extras() -> dict:
    """지수 캔들용 ETF 일봉 + (토스 키가 있으면) 내 계좌. 서로 실패해도 다른 쪽은 받는다."""
    out = refresh_index_ohlc()
    if collect.toss_ready():
        try:
            refresh_holdings()
            out["portfolio"] = "ok"
        except FinanceError as e:
            out["errors"].append(f"내 계좌: {e}")
        except Exception as e:
            out["errors"].append(f"내 계좌: {type(e).__name__} {e}")
    return out


def refresh_market() -> dict:
    """3시간마다: 지수 종가(FRED) → 지수 캔들(ETF 일봉) → 내 계좌."""
    res = collect.refresh_indices()
    try:
        ex = refresh_extras()
        res["errors"] = res["errors"] + ex["errors"]
        res["candles"] = ex["done"]
    except Exception as e:
        res["errors"].append(f"캔들·계좌: {type(e).__name__} {e}")
    return res
