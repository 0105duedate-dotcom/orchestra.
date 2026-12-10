"""금융 ② 내 포트폴리오 · 상관 + 맨 위 지수 캔들 (v20, 병철 요청 2026-10-10).

세 가지를 한다 — 계산은 표준 라이브러리만 (노트북에 numpy 가 없어도 돈다).
1. 캔들과 이동평균: 일봉(fin_ohlc)을 주봉·월봉으로 묶고, 종가의 5·10·20·60·120·200 봉 단순 이동평균을 붙인다.
   미국 지수 자체의 시가·고가·저가는 무료로 받을 곳이 없어서(FRED 는 종가만, 토스증권은 미국 지수 없음, Alpha Vantage 지수는 유료)
   지수를 그대로 따라가는 ETF(ONEQ·SPY·DIA·IWM) 일봉으로 '대신' 그린다. 모양(오르내림)은 같고 값의 크기만 다르다.
2. 내 계좌: 토스증권 Open API 의 보유 종목 조회(읽기만)로 종목별·계좌 수익률 → 히트맵. 하루 한 줄씩 남겨 계좌 수익률 추이도 본다.
   계좌 조회가 막히면(권한·키 없음) 화면에서 보유 종목을 직접 적고, 현재가는 일봉 종가로 계산한다.
3. 상관계수 실험실: 고른 종목들의 '일간 수익률'끼리 상관계수 행렬, 변동성, 포트폴리오 변동성, 위험 기여도, 최소 분산 비중.
   가격끼리가 아니라 수익률끼리 보는 이유: 가격은 둘 다 오르기만 해도 상관이 1 에 가깝게 나온다(가짜 상관).
   v22(병철 요청 2026-10-11): '공유 지수 빼고 보기' — 지수가 오르면 다 같이 오르므로, 그 몫을 빼고 남은 움직임끼리의 상관.
   지수 빼기(r − 지수) 와 베타 보정(r − α − β·지수, 시장 모형의 잔차) 두 가지. 지수는 종목들이 함께 들어 있는 지수를 자동으로 고름.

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
RECHECK_FAIL_MIN = 10                           # 지난번 받기가 실패했으면 이만큼 뒤 다시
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
            # 지난번에 실패했으면(인증·네트워크) 3시간이 아니라 10분 뒤 다시 — 실패가 '확인함'으로 굳어 오류만 계속 보이던 것(2026-11-15)
            wait_s = RECHECK_FAIL_MIN * 60 if meta.get("error") else RECHECK_HOURS * 3600
            fresh = (datetime.now() - datetime.strptime(checked, "%Y-%m-%d %H:%M:%S")).total_seconds() < wait_s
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


# ---------------------------------------------------------------- 원화 기준 · 달러 기준 (v36, 병철 요청 2026-10-21 '자산을 평가할 때 달러 기준으로 보기, 원화 기준으로 보기')
# 개념: 미국 주식 수익은 원화로 보면 (1 + 달러 수익률) × (지금 환율 ÷ 살 때 환율) − 1. 같은 계좌라도
#   달러 기준 = 주가만의 수익(원화를 거치지 않음), 원화 기준 = 주가 수익 + 환율 수익.
#   원화 손익 = 평가(달러) × 지금 환율 − 매입(달러) × 살 때 환율 = [주가 효과] (평가 − 매입)(달러) × 지금 환율 + [환율 효과] 매입(달러) × (지금 환율 − 살 때 환율).
# 살 때 환율: 토스 Open API 보유 종목에는 '매수 환율' 칸이 없다. 그러나 계좌 하나일 때 토스가 주는 계좌 수익률(profitLoss.rate)은
#   매수 당시 환율로 계산한 원화 수익률이라(2026-10 기록: 사고팔지 않은 10-17·10-18 에 같은 1,347.0, 사고판 날만 바뀜),
#   평균 매수 환율 = (평가(원) ÷ (1 + 토스 수익률) − 국내 종목 매입(원)) ÷ 미국 종목 매입(달러) 로 거꾸로 구한다.
#   병철이 직접 적은 값(fin_settings portfolio_buy_fx)이 있으면 그것을 먼저. 둘 다 없으면 오늘 환율(환율 효과 0, 화면에 그렇다고 적음).
#   종목마다의 원화 수익률은 계좌 평균 매수 환율로 '추정' — 종목마다 산 날이 달라 실제와 조금 다를 수 있다.
# 국내 종목을 달러로 볼 때도 같은 문제가 있지만(살 때 환율 모름) 오늘 환율로 나눈다 — 국내 종목의 달러 수익률은 주가 수익률과 같게 둠.

def buy_fx_of(summary: dict, items: list[dict]) -> tuple[Optional[float], str]:
    fx = _f(summary.get("fx"))
    user = _setting("portfolio_buy_fx") or {}
    if _f(user.get("rate")):
        return float(user["rate"]), "직접 적은 값"
    usd_cost = sum(_f(it.get("cost")) or 0 for it in items if it.get("currency") == "USD")
    krw_cost = sum(_f(it.get("cost")) or 0 for it in items if it.get("currency") == "KRW")
    rate = _f(summary.get("pl_rate"))
    toss_rate = summary.get("source_label") == "토스증권 계좌" and len(summary.get("accounts") or []) == 1
    if toss_rate and rate is not None and usd_cost > 0 and summary.get("value_krw") and fx:
        fxb = (summary["value_krw"] / (1 + rate / 100) - krw_cost) / usd_cost
        if 0.7 * fx < fxb < 1.3 * fx:
            return round(fxb, 2), "토스 계좌 수익률에서 거꾸로 계산"
    return None, "모름 — 오늘 환율로 계산(환율 효과 빠짐)"


def with_basis(summary: dict, items: list[dict]) -> tuple[dict, list[dict]]:
    """summary.basis = {krw, usd} · 종목마다 *_usd 와 원화 기준 수익률(pl_rate_krw, 추정). 저장한 줄을 읽을 때 계산(예전 줄도 됨)."""
    fx = _f(summary.get("fx"))
    fxb, how = buy_fx_of(summary, items)
    buy = fxb or fx
    k = {"value": 0.0, "cost": 0.0, "price": 0.0, "fxe": 0.0}
    u = {"value": 0.0, "cost": 0.0, "day": 0.0}
    for it in items:
        v, c, pl, dpl = (_f(it.get(x)) for x in ("value", "cost", "pl", "day_pl"))
        if it.get("currency") == "USD":
            it.update(value_usd=v, cost_usd=c, pl_usd=pl, day_pl_usd=dpl)
            ck = c * buy if c is not None and buy else _f(it.get("cost_krw"))
            vk = _f(it.get("value_krw"))
            it["cost_krw_buy"] = ck
            it["pl_krw_buy"] = vk - ck if vk is not None and ck is not None else None
            it["pl_rate_krw"] = round((vk / ck - 1) * 100, 2) if vk is not None and ck else None
            it["fx_effect_krw"] = c * (fx - buy) if c is not None and fx and buy else 0.0
            if v is not None and c is not None and fx:
                k["price"] += (v - c) * fx
            k["fxe"] += it["fx_effect_krw"] or 0
        else:   # KRW
            it.update(value_usd=v / fx if v is not None and fx else None, cost_usd=c / fx if c is not None and fx else None,
                      pl_usd=pl / fx if pl is not None and fx else None, day_pl_usd=dpl / fx if dpl is not None and fx else None,
                      cost_krw_buy=c, pl_krw_buy=pl, pl_rate_krw=it.get("pl_rate"), fx_effect_krw=0.0)
            k["price"] += pl or 0
        k["value"] += _f(it.get("value_krw")) or 0
        k["cost"] += _f(it.get("cost_krw_buy")) or 0
        u["value"] += it.get("value_usd") or 0
        u["cost"] += it.get("cost_usd") or 0
        u["day"] += it.get("day_pl_usd") or 0
    pk = k["value"] - k["cost"]
    pu = u["value"] - u["cost"]
    prev_u = u["value"] - u["day"]
    summary["basis"] = {
        "krw": {"value": round(k["value"]), "cost": round(k["cost"]), "pl": round(pk), "pl_rate": round(pk / k["cost"] * 100, 2) if k["cost"] else None,
                "price_effect": round(k["price"]), "fx_effect": round(k["fxe"]), "day_pl": summary.get("day_pl_krw"), "day_rate": summary.get("day_rate"),
                "buy_fx": fxb, "buy_fx_how": how},
        "usd": {"value": round(u["value"], 2), "cost": round(u["cost"], 2), "pl": round(pu, 2), "pl_rate": round(pu / u["cost"] * 100, 2) if u["cost"] else None,
                "day_pl": round(u["day"], 2), "day_rate": round(u["day"] / prev_u * 100, 2) if prev_u else None},
        "fx": fx,
    }
    return summary, items


def set_buy_fx(rate: Optional[float]) -> dict:
    """달러 자산 평균 매수 환율 직접 적기 (비우면 지움 → 토스 계좌 수익률에서 계산)."""
    r = _f(rate)
    if r is not None and not 500 <= r <= 3000:
        raise FinanceError("환율은 1달러 = 500~3,000원 사이 숫자로")
    _set_setting("portfolio_buy_fx", {"rate": r, "at": _now()} if r else {})
    return {"rate": r}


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


# ---------------------------------------------------------------- v51 정규장 / 장외 가격 기준 (병철 요청 2026-11-15)
# '정규장일 때는 조회 시각 기준으로 총 수익률과 오늘 수익률을, 애프터·프리마켓 등 장외 시간에는 가장 최근 거래일 정규장 종가로 히트맵을'.
# 정규장: 미국 = 동부 9:30~16:00 (월~금, 한국 시각은 서머타임에 따라 23:30~06:00 / 00:30~07:00), 한국 = 9:00~15:30 (한국 거래일).
#   정규장 중인 종목은 토스가 준 현재가(lastPrice)·토스 수익률을 그대로 쓴다.
#   장외인 종목은 끝난 최근 정규장 일봉 종가(news._sessions — 장 마감 시각이 지난 봉만)로 다시 계산한다:
#     현재가 = 그 종가, 평가 = 수량 × 종가, 총 수익률 = 평가 ÷ 매입 − 1, 오늘 수익률 = 그 종가 ÷ 그 전 거래일 종가 − 1.
#   일봉이 아직 그 날 것을 못 받았으면 한 번 새로 받고(30분에 한 번까지), 그래도 없으면 Yahoo 일봉(미국 종목), 그래도 없으면 토스 값 그대로(표시함).
# 미국 휴장일(추수감사절 등)은 달력이 없어 '정규장 시간'으로 볼 수 있지만, 그날은 거래가 없어 토스 현재가 = 지난 종가라 결과는 같다.
US_OPEN_MIN = 390   # 정규장 길이 6시간 30분
_force_seen: dict = {}


def market_is_regular(market: str, now: Optional[datetime] = None) -> bool:
    from app.modules.finance import perf
    now = now or collect._kst_now()
    if market == "KR":
        from app.modules.finance import closes
        return now.weekday() < 5 and closes.is_kr_trading_day(now.date()) and \
            now.replace(hour=9, minute=0, second=0, microsecond=0) <= now < now.replace(hour=15, minute=30, second=0, microsecond=0)
    for d in (now.date(), now.date() - timedelta(days=1)):   # 미국 장은 한국 날짜로 밤을 넘긴다
        if d.weekday() >= 5:
            continue
        close = perf.close_kst(d)
        if close - timedelta(minutes=US_OPEN_MIN) <= now < close:
            return True
    return False


def _expected_session(market: str, now: datetime) -> str:
    """장 마감이 지난 최근 평일(휴장일은 모름) — 일봉이 이 날 것까지 있어야 '최신'."""
    from app.modules.finance import perf
    d = now.date()
    for _ in range(10):
        if d.weekday() < 5:
            close = datetime(d.year, d.month, d.day, 15, 30) if market == "KR" else perf.close_kst(d)
            if close <= now:
                return d.isoformat()
        d -= timedelta(days=1)
    return ""


def _last_regular_session(sym: str, market: str, now: datetime) -> Optional[dict]:
    """끝난 최근 정규장 {date, close, move(%), src}."""
    from app.modules.finance import news
    sess = news._sessions(sym, market, n=2, fetch=True)
    want = _expected_session(market, now)
    if (not sess or sess[-1]["date"] < want) and _force_seen.get(sym) != (want, now.strftime("%Y-%m-%d %H") + str(now.minute // 30)):
        _force_seen[sym] = (want, now.strftime("%Y-%m-%d %H") + str(now.minute // 30))
        ensure_ohlc(sym, 1, force=True)   # 마감 직후라 일봉이 아직 안 왔을 수 있음 → 한 번 새로
        sess = news._sessions(sym, market, n=2, fetch=False) or sess
    if (not sess or sess[-1]["date"] < want) and market != "KR":
        try:
            from app.modules.finance import closes
            ys = closes.yahoo_sessions(sym, 2, now)
            if ys and (not sess or ys[-1]["date"] > sess[-1]["date"]):
                return {**ys[-1], "src": "Yahoo"}
        except Exception:   # noqa: BLE001
            pass
    return {**sess[-1], "src": "토스 일봉"} if sess else None


def apply_price_basis(items: list[dict], now: Optional[datetime] = None, force_close: bool = False) -> dict:
    """장외 종목을 최근 정규장 종가로 바꾼다(items 를 고침). → summary.price_basis. force_close = 토스 계좌 현재가를 못 받았을 때
    (v67.2: 그래도 정규장인 종목은 collect.fetch_live_quote 현재가로 — 못 구하면 예전처럼 종가)."""
    now = now or collect._kst_now()
    live, closed, missing, dates = [], [], [], {}
    for it in items:
        mk = "KR" if (it.get("market") == "KR" or it.get("currency") == "KRW") else "US"
        regular = market_is_regular(mk, now)
        if not force_close and regular:
            it["price_basis"] = "live"
            live.append(it["symbol"])
            continue
        if regular and it.get("qty"):   # v67.2 토스 계좌를 못 받았어도 정규장이면 현재가 (하나증권 종목과 같은 길)
            try:
                lq = collect.fetch_live_quote(it["symbol"])
            except Exception:   # noqa: BLE001 — 못 받으면 아래 종가로
                lq = None
            if lq and lq.get("last") and lq.get("prev_close"):
                qty, cost, old_v = it["qty"], it.get("cost"), it.get("value")
                value = qty * lq["last"]
                it["last_toss"] = it.get("last")
                it.update(last=round(lq["last"], 4), value=value, day_pl=qty * (lq["last"] - lq["prev_close"]),
                          day_rate=round((lq["last"] / lq["prev_close"] - 1) * 100, 2), price_basis="live", live_src=lq.get("src"))
                if cost:
                    it["pl"] = value - cost
                    it["pl_rate"] = round((value / cost - 1) * 100, 2)
                if it.get("pl_rate_after_cost") is not None and old_v:
                    it["pl_rate_after_cost"] = round(((1 + it["pl_rate_after_cost"] / 100) * value / old_v - 1) * 100, 2)
                live.append(it["symbol"])
                continue
        s = None
        try:
            s = _last_regular_session(it["symbol"], mk, now)
        except Exception:   # noqa: BLE001 — 일봉을 못 받으면 토스 값 그대로
            s = None
        if not s or not s.get("close") or not it.get("qty"):
            it["price_basis"] = "live_fallback"
            missing.append(it["symbol"])
            continue
        close = float(s["close"])
        prev = close / (1 + s["move"] / 100)
        qty, cost, old_v = it["qty"], it.get("cost"), it.get("value")
        value = qty * close
        it["last_toss"] = it.get("last")
        it.update(last=round(close, 4), value=value, day_pl=qty * (close - prev), day_rate=round(s["move"], 2),
                  price_basis="close", close_date=s["date"], close_src=s.get("src"))
        if cost:
            it["pl"] = value - cost
            it["pl_rate"] = round((value / cost - 1) * 100, 2)
        if it.get("pl_rate_after_cost") is not None and old_v:
            it["pl_rate_after_cost"] = round(((1 + it["pl_rate_after_cost"] / 100) * value / old_v - 1) * 100, 2)
        closed.append(it["symbol"])
        dates[s["date"]] = dates.get(s["date"], 0) + 1
    off = closed + missing   # 장외인 종목 (종가를 못 구한 것 포함 — 기준 판정은 시각으로)
    mode = "close" if off and not live else ("live" if not off else "mixed")
    return {"mode": mode, "at": now.strftime("%Y-%m-%d %H:%M"), "close_dates": dates,
            "live": live, "closed": closed, "missing": missing}


def _needed_mode(items: list[dict], now: Optional[datetime] = None) -> str:
    now = now or collect._kst_now()
    reg = [market_is_regular("KR" if (it.get("market") == "KR" or it.get("currency") == "KRW") else "US", now) for it in items]
    return "live" if reg and all(reg) else ("close" if not any(reg) else "mixed")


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
        raw = _toss_items(overviews)
        raw_value_krw = sum(_krw(it.get("value"), it["currency"], fx) or 0 for it in raw)
        basis = apply_price_basis(raw)   # v51 장외 종목은 최근 정규장 종가로
        items, summary = _finish(raw, fx)
        if len(overviews) == 1:   # 계좌 하나면 토스가 계산한 계좌 수익률(매수 당시 환율 기준 원화)을 쓴다
            ov = overviews[0]
            r = _f((ov.get("profitLoss") or {}).get("rate"))
            ra = _f((ov.get("profitLoss") or {}).get("rateAfterCost"))
            dr = _f((ov.get("dailyProfitLoss") or {}).get("rate"))
            # 종가로 바꾼 만큼 평가가 달라졌으면 같은 비율로 옮긴다: 매입(살 때 환율) = 토스 평가 ÷ (1 + 토스 수익률) 은 그대로이므로
            #   새 수익률 = (1 + 토스 수익률) × 새 평가 ÷ 토스 평가 − 1  (buy_fx_of 가 이 수익률로 살 때 환율을 거꾸로 구해도 같은 값)
            k = summary["value_krw"] / raw_value_krw if raw_value_krw and basis["closed"] else 1.0
            if r is not None:
                summary["pl_rate"] = round(((1 + r) * k - 1) * 100, 2)
            if ra is not None:
                summary["pl_rate_after_cost"] = round(((1 + ra) * k - 1) * 100, 2)
            if dr is not None and not basis["closed"]:   # 종가로 바꾼 종목이 있으면 오늘 수익률은 종목 합으로(_finish)
                summary["day_rate"] = round(dr * 100, 2)
        summary["price_basis"] = basis
        summary.update(fx_source=fx_src, accounts=[_mask(a.get("accountNo")) for a in accounts],
                       source_label="토스증권 계좌")
        _save_snapshot("toss", summary, items)
        _set_setting("portfolio_at", {"at": _now(), "error": None, "source": "toss"})
        return {"items": len(items), "accounts": len(accounts)}
    except FinanceError as e:
        _set_setting("portfolio_at", {"at": _now(), "error": str(e), "source": "toss"})
        raise


def set_manual(rows: list[dict]) -> list[dict]:
    """직접 적은 보유 종목 [{symbol, qty, avg, currency?, name?, buy_fx?}] — 비우면 지움.
    v61.2: 토스 계좌가 있으면 '다른 계좌 보유'로 토스 보유와 합쳐 히트맵에 그린다(merge_extra). buy_fx(달러 종목을 살 때 환율)를 안 적으면
    전에 같은 종목·수량·단가로 적어 둔 값을, 그것도 없으면 적는 날 환율을 남긴다(적는 날 ≈ 산 날)."""
    prev = {(m["symbol"], m["qty"], m["avg"]): m.get("buy_fx") for m in (_setting("portfolio_manual") or [])}
    fx_now = None
    out = []
    for r in rows:
        sym = clean_symbol(r.get("symbol") or "")
        qty, avg = _f(r.get("qty")), _f(r.get("avg"))
        if not qty or qty <= 0 or avg is None or avg <= 0:
            raise FinanceError(f"{sym}: 수량과 평균 단가는 0 보다 큰 숫자여야 합니다")
        cur = (r.get("currency") or ("KRW" if collect.is_kr_symbol(sym) else "USD")).upper()
        if cur not in ("KRW", "USD"):
            raise FinanceError(f"{sym}: 통화는 KRW 또는 USD")
        bfx = _f(r.get("buy_fx")) or prev.get((sym, qty, avg))
        if cur == "USD" and not bfx:
            if fx_now is None:
                try:
                    fx_now = _usdkrw()[0]
                except Exception:   # noqa: BLE001
                    fx_now = 0
            bfx = fx_now or None
        out.append({"symbol": sym, "qty": qty, "avg": avg, "currency": cur, "name": (r.get("name") or "").strip() or None,
                    "buy_fx": round(bfx, 2) if bfx else None})
    _set_setting("portfolio_manual", out)
    return out


def add_manual(symbol: str, qty: float, avg: float, currency: Optional[str] = None, buy_fx: Optional[float] = None) -> list[dict]:
    """v61.2 한 종목 더하기 — 이미 있으면 수량을 더하고 평균 단가·살 때 환율을 수량으로 가중 평균."""
    sym = clean_symbol(symbol)
    rows = [dict(m) for m in (_setting("portfolio_manual") or [])]
    q, a = _f(qty), _f(avg)
    if not q or q <= 0 or not a or a <= 0:
        raise FinanceError("수량과 평균 단가는 0 보다 큰 숫자여야 합니다")
    cur = (currency or ("KRW" if collect.is_kr_symbol(sym) else "USD")).upper()
    bfx = _f(buy_fx)
    if cur == "USD" and not bfx:
        bfx = _usdkrw()[0]
    for m in rows:
        if m["symbol"] == sym and m.get("currency", cur) == cur:
            tq = m["qty"] + q
            if cur == "USD":
                m["buy_fx"] = round(((m.get("buy_fx") or bfx) * m["qty"] * m["avg"] + bfx * q * a) / (m["qty"] * m["avg"] + q * a), 2)
            m["avg"] = round((m["qty"] * m["avg"] + q * a) / tq, 6)
            m["qty"] = tq
            break
    else:
        rows.append({"symbol": sym, "qty": q, "avg": a, "currency": cur, "name": None, "buy_fx": round(bfx, 2) if bfx else None})
    _set_setting("portfolio_manual", rows)
    return rows


def remove_manual(symbol: str, qty: Optional[float] = None, currency: Optional[str] = None) -> list[dict]:
    """v76 (병철 2026-12-10 '히트맵에 더하기뿐 아니라 삭제도'): 다른 계좌 보유 한 종목 빼기.
    qty 를 비우면(또는 가진 수량 이상이면) 그 줄을 통째로 지우고, 적으면 그만큼만 수량을 줄인다(판 것 — 평균 단가·살 때 환율은 그대로).
    토스 계좌 보유는 증권사 기록이라 여기서 지우지 않는다(직접 적은 줄만)."""
    sym = clean_symbol(symbol)
    rows = [dict(m) for m in (_setting("portfolio_manual") or [])]
    cur = currency.upper() if currency else None
    hit = [m for m in rows if m["symbol"] == sym and (cur is None or (m.get("currency") or cur) == cur)]
    if not hit:
        raise FinanceError(f"{sym}: 직접 더한 종목에 없습니다 (토스 계좌 보유는 여기서 뺄 수 없음)")
    q = _f(qty)
    if q is not None and q <= 0:
        raise FinanceError("뺄 수량은 0 보다 큰 숫자여야 합니다")
    m = hit[0]
    if q is None or q >= m["qty"] - 1e-9:
        rows.remove(m)
    else:
        m["qty"] = round(m["qty"] - q, 6)
    _set_setting("portfolio_manual", rows)
    return rows


_SUM_KEYS =("qty", "cost", "value", "pl", "day_pl", "value_krw", "cost_krw", "pl_krw", "day_pl_krw", "cost_krw_buy", "pl_krw_buy",
             "fx_effect_krw", "value_usd", "cost_usd", "pl_usd", "day_pl_usd")


def merge_extra(cur: dict, manual: list[dict], now: Optional[datetime] = None) -> dict:
    """v61.2 (병철 2026-12-01 '다른 증권 계좌도 히트맵에'): 토스 보유(with_basis 를 거친 것)에 다른 계좌 보유를 합친다.
    가격: 토스에도 있는 종목은 토스 쪽과 같은 가격(같은 기준 — 정규장 현재가 또는 정규장 종가), 없는 종목은 끝난 최근 정규장 종가.
    원화 매입 = 달러 매입 × 그 줄의 살 때 환율(buy_fx, 없으면 오늘 환율). 같은 종목은 한 타일로 합치고 extra_qty 로 다른 계좌 몫을 남긴다.
    계좌 수익률(원화·달러)은 합친 매입·평가로 다시 — 세금·수수료 뺀 수익률은 토스 계좌만 알아서 지운다."""
    items = [dict(it) for it in cur.get("items") or []]
    sm = dict(cur.get("summary") or {})
    fx = _f(sm.get("fx"))
    if not fx:
        return cur
    by = {it["symbol"]: it for it in items}
    names = _names([m["symbol"] for m in manual])
    now = now or collect._kst_now()
    errors, live_syms, close_syms, close_dates = [], [], [], {}
    for m in manual:
        sym, q, cost = m["symbol"], m["qty"], m["qty"] * m["avg"]
        usd = m.get("currency", "USD") == "USD"
        base = by.get(sym)
        last, day_rate, src = None, None, None
        mk = "US" if usd else "KR"
        if base and base.get("last"):
            last, day_rate, src = base["last"], base.get("day_rate"), base.get("price_basis")
        elif market_is_regular(mk, now):   # v67 정규장이면 현재가 (전에는 정규장에도 종가로만 그려 '안 움직임')
            try:
                lq = collect.fetch_live_quote(sym)
            except Exception as e:   # noqa: BLE001
                lq = None
                errors.append(f"{sym}: 현재가 — {e}")
            if lq:
                last, day_rate, src = lq["last"], lq["move"], "live"
                live_syms.append(sym)
        if not last:
            try:
                s_ = _last_regular_session(sym, "US" if usd else "KR", now)
            except Exception as e:   # noqa: BLE001
                s_ = None
                errors.append(f"{sym}: {e}")
            if s_ and s_.get("close"):
                last, day_rate, src = float(s_["close"]), s_.get("move"), "close"
                close_syms.append(sym)
                if s_.get("date"):
                    close_dates[s_["date"]] = close_dates.get(s_["date"], 0) + 1
        if not last:
            errors.append(f"{sym}: 가격을 받지 못해 매입가로 둠")
            last, day_rate = m["avg"], 0.0
        value = q * last
        day_pl = value - value / (1 + day_rate / 100) if day_rate is not None else 0.0
        bfx = (_f(m.get("buy_fx")) or fx) if usd else 1.0
        k = fx if usd else 1.0
        x = {"qty": q, "cost": cost, "value": value, "pl": value - cost, "day_pl": day_pl,
             "value_krw": value * k, "cost_krw": cost * k, "pl_krw": (value - cost) * k, "day_pl_krw": day_pl * k,
             "cost_krw_buy": cost * bfx, "pl_krw_buy": value * k - cost * bfx, "fx_effect_krw": cost * (fx - bfx) if usd else 0.0,
             "value_usd": value if usd else value / fx, "cost_usd": cost if usd else cost / fx,
             "pl_usd": (value - cost) if usd else (value - cost) / fx, "day_pl_usd": day_pl if usd else day_pl / fx}
        if base:
            for key in _SUM_KEYS:
                base[key] = (_f(base.get(key)) or 0.0) + x[key]
            base["extra_qty"] = (base.get("extra_qty") or 0) + q
            base["accounts_in"] = "토스 + 다른 계좌"
        else:
            base = {"symbol": sym, "name": m.get("name") or names.get(sym, sym), "market": "US" if usd else "KR",
                    "currency": "USD" if usd else "KRW", "last": last, "price_basis": src or "close", **x,
                    "extra_qty": q, "accounts_in": "다른 계좌"}
            items.append(base)
            by[sym] = base
        b = base
        b["avg"] = b["cost"] / b["qty"] if b["qty"] else b.get("avg")
        b["pl_rate"] = round((b["value"] / b["cost"] - 1) * 100, 2) if b["cost"] else None
        b["pl_rate_krw"] = round((b["value_krw"] / b["cost_krw_buy"] - 1) * 100, 2) if b.get("cost_krw_buy") else None
        prev = b["value"] - b["day_pl"]
        b["day_rate"] = round(b["day_pl"] / prev * 100, 2) if prev else None
        b["pl_rate_after_cost"] = None
    tv = sum(it.get("value_krw") or 0 for it in items)
    for it in items:
        it["weight"] = round(it["value_krw"] / tv * 100, 2) if tv and it.get("value_krw") is not None else None
    items.sort(key=lambda it: -(it.get("value_krw") or 0))
    S = lambda key: sum(_f(it.get(key)) or 0.0 for it in items)   # noqa: E731
    kv, kc, dk = S("value_krw"), S("cost_krw_buy"), S("day_pl_krw")
    uv, uc, du = S("value_usd"), S("cost_usd"), S("day_pl_usd")
    price_eff = sum(((_f(it.get("value")) or 0) - (_f(it.get("cost")) or 0)) * (fx if it.get("currency") == "USD" else 1) for it in items)
    old_b = sm.get("basis") or {}
    if live_syms or close_syms:   # v67 가격 기준 표시에 다른 계좌 종목도 넣는다 (정규장 = 현재가 / 장외 = 종가)
        pb = dict(sm.get("price_basis") or {"mode": "live", "live": [], "closed": [], "missing": [], "close_dates": {}})
        pb["live"] = list(pb.get("live") or []) + [s for s in live_syms if s not in (pb.get("live") or [])]
        pb["closed"] = list(pb.get("closed") or []) + [s for s in close_syms if s not in (pb.get("closed") or [])]
        cd = dict(pb.get("close_dates") or {})
        for d, n in close_dates.items():
            cd[d] = cd.get(d, 0) + n
        pb["close_dates"] = cd
        off = pb["closed"] + list(pb.get("missing") or [])
        pb["mode"] = "close" if off and not pb["live"] else ("live" if not off else "mixed")
        pb["extra_live"] = live_syms
        sm["price_basis"] = pb
    sm.update(value_krw=round(kv), cost_krw=round(S("cost_krw")), pl_krw=round(kv - S("cost_krw")),
              pl_rate=round((kv / kc - 1) * 100, 2) if kc else None, pl_rate_after_cost=None,
              day_pl_krw=round(dk), day_rate=round(dk / (kv - dk) * 100, 2) if kv - dk else None, n=len(items),
              source_label=(sm.get("source_label") or "") + " + 다른 계좌",
              extra={"n": len(manual), "symbols": [m["symbol"] for m in manual], "errors": errors},
              basis={"krw": {"value": round(kv), "cost": round(kc), "pl": round(kv - kc), "pl_rate": round((kv / kc - 1) * 100, 2) if kc else None,
                             "price_effect": round(price_eff), "fx_effect": round(S("fx_effect_krw")), "day_pl": round(dk),
                             "day_rate": round(dk / (kv - dk) * 100, 2) if kv - dk else None,
                             "buy_fx": (old_b.get("krw") or {}).get("buy_fx"),
                             "buy_fx_how": ((old_b.get("krw") or {}).get("buy_fx_how") or "") + " · 다른 계좌는 줄마다 적은 환율"},
                     "usd": {"value": round(uv, 2), "cost": round(uc, 2), "pl": round(uv - uc, 2), "pl_rate": round((uv / uc - 1) * 100, 2) if uc else None,
                             "day_pl": round(du, 2), "day_rate": round(du / (uv - du) * 100, 2) if uv - du else None},
                     "fx": fx})
    return {**cur, "items": items, "summary": sm}


def compute_manual() -> Optional[dict]:
    """직접 적은 보유 종목을 최근 종가로 평가 (오늘 손익 = 마지막 종가 ÷ 그 전 종가)."""
    manual = _setting("portfolio_manual") or []
    if not manual:
        return None
    fx, fx_src = _usdkrw()
    items, errors, live_syms = [], [], []
    now = collect._kst_now()
    for m in manual:
        got = ensure_ohlc(m["symbol"], 1)
        rows = got["rows"]
        if got["error"] and not rows:
            errors.append(f"{m['symbol']}: {got['error']}")
        last = rows[-1][4] if rows else None
        prev = rows[-2][4] if len(rows) > 1 else None
        basis_m = "close"
        if market_is_regular("KR" if (collect.is_kr_symbol(m["symbol"]) or m.get("currency") == "KRW") else "US", now):
            try:   # v67 정규장이면 현재가 · 전일 종가
                lq = collect.fetch_live_quote(m["symbol"])
            except Exception:   # noqa: BLE001
                lq = None
            if lq:
                last, prev, basis_m = lq["last"], lq["prev_close"], "live"
                live_syms.append(m["symbol"])
        cost = m["qty"] * m["avg"]
        value = m["qty"] * last if last else None
        items.append({"symbol": m["symbol"], "name": m.get("name") or m["symbol"], "market": "KR" if collect.is_kr_symbol(m["symbol"]) else "US",
                      "currency": m["currency"], "qty": m["qty"], "avg": m["avg"], "last": last, "cost": cost, "value": value,
                      "pl": value - cost if value is not None else None,
                      "pl_rate": round((value / cost - 1) * 100, 2) if value is not None and cost else None,
                      "day_pl": (last - prev) * m["qty"] if last and prev else None,
                      "day_rate": round((last / prev - 1) * 100, 2) if last and prev else None,
                      "price_date": (now.strftime("%Y-%m-%d") if basis_m == "live" else (rows[-1][0] if rows else None)),
                      "price_basis": basis_m})
    names = _names([i["symbol"] for i in items])
    for it in items:
        if it["name"] == it["symbol"]:
            it["name"] = names.get(it["symbol"], it["symbol"])
    items, summary = _finish(items, fx)
    summary.update(fx_source=fx_src, accounts=[], errors=errors,
                   source_label="직접 입력 (정규장 현재가 · 장외 최근 종가로 평가)" if live_syms else "직접 입력 (최근 종가로 평가)")
    if live_syms:
        closed = [it["symbol"] for it in items if it["symbol"] not in live_syms]
        summary["price_basis"] = {"mode": "mixed" if closed else "live", "live": live_syms, "closed": closed, "missing": [],
                                  "close_dates": {}, "at": now.strftime("%Y-%m-%d %H:%M")}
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
    for r in _q("SELECT day, source, summary, items FROM fin_portfolio_days ORDER BY day DESC LIMIT ?", (days,)):
        s = json.loads(r["summary"])
        try:   # v36 원화 기준(매수 환율)·달러 기준 수익률
            b = with_basis(dict(s), json.loads(r["items"] or "[]"))[0]["basis"]
        except Exception:   # noqa: BLE001
            b = {"krw": {}, "usd": {}}
        out.append({"day": r["day"], "source": r["source"], "pl_rate": s.get("pl_rate"), "day_rate": s.get("day_rate"),
                    "value_krw": s.get("value_krw"), "cost_krw": s.get("cost_krw"),
                    "pl_rate_krw": b["krw"].get("pl_rate"), "pl_rate_usd": b["usd"].get("pl_rate"), "value_usd": b["usd"].get("value"),
                    "fx": s.get("fx"), "buy_fx": b["krw"].get("buy_fx")})
    return out[::-1]


def _kst_today() -> str:
    return collect._kst_now().strftime("%Y-%m-%d")


def reprice_stale(snap: dict) -> dict:
    """v53.1 (병철 2026-11-17 '히트맵 등락률이 실제랑 다르다' — 토스가 IP 를 막은 동안 화면이 금요일 기록을 그대로 그림).
    토스 계좌를 새로 받지 못했을 때: 보유 수량·평균 단가는 마지막 기록 그대로 두고, 가격만 끝난 최근 정규장 종가(토스 일봉 → Yahoo)로 다시 계산한다.
    정규장 중인 종목은 v67.2 부터 fetch_live_quote 현재가(못 구하면 종가). 계좌 수익률은 v51 과 같은 식으로 평가 변화 비율만큼 옮긴다."""
    items = [dict(it) for it in snap.get("items") or []]
    old_sum = dict(snap.get("summary") or {})
    try:
        fx, fx_src = _usdkrw()
    except Exception:   # noqa: BLE001
        fx, fx_src = old_sum.get("fx"), old_sum.get("fx_source")
    fx = fx or old_sum.get("fx")
    for it in items:   # 장중이 아닌 것처럼 종가로 (apply_price_basis 가 '정규장'이면 그대로 두므로 시각을 장외로 간주)
        it.pop("price_basis", None)
    basis = apply_price_basis(items, collect._kst_now(), force_close=True)
    old_v = sum(_krw(it.get("value"), it["currency"], old_sum.get("fx") or fx) or 0 for it in snap.get("items") or [])
    items, summary = _finish(items, fx)
    k = summary["value_krw"] / old_v if old_v else 1.0   # 지난 기록 → 지금 (주가 변화 + 환율 변화)
    if old_sum.get("source_label") == "토스증권 계좌" and len(old_sum.get("accounts") or []) == 1:
        for key in ("pl_rate", "pl_rate_after_cost"):   # 계좌 수익률(살 때 환율 기준)은 매입이 그대로이므로 평가가 변한 비율만큼 옮긴다
            if old_sum.get(key) is not None:
                summary[key] = round(((1 + old_sum[key] / 100) * k - 1) * 100, 2)
    summary.update(fx_source=fx_src, accounts=old_sum.get("accounts"), source_label=old_sum.get("source_label"), price_basis=basis,
                   stale_holdings=snap.get("taken_at"))
    return {**snap, "items": items, "summary": summary, "repriced_at": collect._kst_now().strftime("%Y-%m-%d %H:%M")}


def portfolio(refresh: str = "auto") -> dict:
    """화면 ②(내 포트폴리오)의 계좌 칸. refresh = auto(30분 넘었으면 새로) | now | no."""
    meta = _setting("portfolio_at") or {}
    toss = collect.toss_ready()
    manual = _setting("portfolio_manual") or []
    err = None
    if toss and refresh != "no":
        stale = True
        last = latest_snapshot("toss") if toss else None
        need = _needed_mode((last or {}).get("items") or [])
        try:   # v51 정규장 중이면 5분, 장외면 30분 — 정규장이 열리거나 닫혀 기준이 바뀌었으면 바로 새로
            age = (datetime.now() - datetime.strptime(meta.get("at") or "", "%Y-%m-%d %H:%M:%S")).total_seconds()
            stale = age > (300 if need != "close" else 1800) \
                or (((last or {}).get("summary") or {}).get("price_basis") or {}).get("mode") != need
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
    if snap and (not err or manual):   # v67.2 토스 조회가 막혀도 마지막 토스 보유 + 다른 계좌를 합쳐 그림 (전에는 다른 계좌만 남았음)
        cur = snap if err else {**snap, "source": "toss"}
    elif manual:
        cur = compute_manual()
    else:
        cur = snap   # 계좌 조회가 막혔으면 마지막으로 받은 것이라도
    if cur and cur.get("items") and cur is snap and (err or str(cur.get("taken_at") or "")[:10] != _kst_today()):
        try:   # v53.1 토스 계좌를 못 받았으면 지난 기록을 그대로 그리지 않고, 수량은 그대로·가격은 최신 정규장 종가로 다시
            cur = reprice_stale(cur)
        except Exception:   # noqa: BLE001 — 못 하면 지난 기록 그대로 (화면에 오류가 함께 나옴)
            pass
    if cur and cur.get("items"):   # v36 원화 기준 · 달러 기준
        cur = {**cur}
        cur["summary"], cur["items"] = with_basis(dict(cur["summary"]), [dict(it) for it in cur["items"]])
        if manual and cur.get("source") == "toss":   # v61.2 다른 계좌 보유를 토스 보유와 합침
            try:
                cur = merge_extra(cur, manual)
            except Exception as e:   # noqa: BLE001 — 못 합치면 토스만, 이유는 화면에
                err = (err + " · " if err else "") + f"다른 계좌 보유를 합치지 못함 — {e}"
    return {"toss_ready": toss, "error": err, "checked_at": meta.get("at"), "manual": manual, "buy_fx_manual": (_setting("portfolio_buy_fx") or {}).get("rate"),
            "current": cur, "history": history(),
            "note": "원화 기준 = 매입은 매수 당시 환율(평균), 평가는 지금 환율 → 주가 효과 + 환율 효과. 달러 기준 = 주가만의 수익(국내 종목은 지금 환율로 달러 환산)."}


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


# ---- 공유 지수 빼고 보기 (v22) ----
# 지수 자체 일봉은 무료로 받을 곳이 없어 지수를 따라가는 ETF 로 대신한다(맨 위 지수 캔들과 같은 방식).
BENCH = {
    "SPY": "S&P 500", "QQQ": "나스닥 100", "ONEQ": "나스닥 종합", "DIA": "다우", "IWM": "러셀 2000",
    "069500": "코스피 200", "SOXX": "필라델피아 반도체",
}
BENCH_NOTE = {"SPY": "SPY ETF", "QQQ": "QQQ ETF", "ONEQ": "ONEQ ETF", "DIA": "DIA ETF", "IWM": "IWM ETF",
              "069500": "KODEX 200 ETF", "SOXX": "SOXX ETF"}
GICS_ETF = {"Information Technology": "XLK", "Communication Services": "XLC", "Consumer Discretionary": "XLY",
            "Consumer Staples": "XLP", "Energy": "XLE", "Financials": "XLF", "Health Care": "XLV",
            "Industrials": "XLI", "Materials": "XLB", "Real Estate": "XLRE", "Utilities": "XLU"}
KR_BENCH = "069500"
ADJ_LABEL = {"raw": "원래 수익률", "excess": "지수 빼기 (r − 지수)", "beta": "베타 보정 (r − β×지수)"}


def bench_choices() -> dict:
    """화면 '기준 지수' 고르기 목록: 시장 지수 ETF + 섹터 ETF(config finance.json sectors)."""
    sectors = (collect.config().get("sectors") or {})
    out = [{"symbol": k, "label": f"{v} ({BENCH_NOTE[k]})"} for k, v in BENCH.items()]
    out += [{"symbol": k, "label": f"{v} 섹터 ({k})"} for k, v in sectors.items() if k not in BENCH]
    return {"auto": "자동 — 종목들이 함께 들어 있는 지수", "list": out, "modes": ADJ_LABEL}


def _bench_label(sym: str) -> str:
    if sym in BENCH:
        return f"{BENCH[sym]} ({BENCH_NOTE[sym]}로 대신)"
    sec = (collect.config().get("sectors") or {}).get(sym)
    return f"{sec} 섹터 ({sym})" if sec else sym


def shared_benchmark(symbols: list[str], choice: str = "auto") -> dict:
    """종목마다 뺄 지수를 정한다. choice = 'auto' 또는 ETF 티커(모든 종목에 같은 것).
    auto: 미국 종목이 모두 나스닥 100 에 있으면 QQQ, 아니면 S&P 500(SPY — 모두 S&P 500 에 없어도 가장 넓은 미국 시장으로),
          국내 종목은 코스피 200(KODEX 200, 069500). 국내·미국이 섞이면 종목마다 자기 나라 지수."""
    from app.modules.finance.store import norm_ticker, universe
    choice = (choice or "auto").strip().upper()
    if choice != "AUTO":
        sym = clean_symbol(choice)
        return {"per": {s: sym for s in symbols}, "used": [sym], "auto": False,
                "label": _bench_label(sym), "reason": "직접 고른 지수", "sector_hint": None}
    uni = universe()
    us = [s for s in symbols if not collect.is_kr_symbol(s)]
    kr = [s for s in symbols if collect.is_kr_symbol(s)]
    idx = {s: set(((uni.get(norm_ticker(s)) or {}).get("indexes") or "").split(",")) for s in us}
    if us and all("NDX100" in idx[s] for s in us):
        us_b, why = "QQQ", "모든 미국 종목이 나스닥 100 에 들어 있음"
    elif us and all("S&P500" in idx[s] for s in us):
        us_b, why = "SPY", "모든 미국 종목이 S&P 500 에 들어 있음"
    else:
        out = [s for s in us if not (idx[s] & {"S&P500", "NDX100"})]
        us_b = "SPY"
        why = ("모두가 함께 든 지수가 없어 가장 넓은 S&P 500 으로" if not out
               else f"{', '.join(out[:4])}{' 등' if len(out) > 4 else ''}은 S&P 500·나스닥 100 밖 — 가장 넓은 S&P 500 으로")
        if not uni:
            why = "지수 편입 목록을 아직 못 받아 S&P 500 으로"
    per = {s: us_b for s in us} | {s: KR_BENCH for s in kr}
    used = list(dict.fromkeys(per[s] for s in symbols))
    if us and kr:
        label = f"미국 종목은 {_bench_label(us_b)}, 국내 종목은 {_bench_label(KR_BENCH)}"
        why = f"국내·미국이 섞여 종목마다 자기 나라 지수 — 미국: {why}"
    elif kr:
        label, why = _bench_label(KR_BENCH), "국내 종목 — 코스피 200"
    else:
        label = _bench_label(us_b)
    secs = {(uni.get(norm_ticker(s)) or {}).get("sector") for s in us}
    hint = None
    if us and not kr and len(secs) == 1 and None not in secs and GICS_ETF.get(next(iter(secs))):
        etf = GICS_ETF[next(iter(secs))]
        from app.modules.finance.store import SECTOR_KO
        hint = {"symbol": etf, "sector": SECTOR_KO.get(next(iter(secs)), next(iter(secs)))}
    return {"per": per, "used": used, "auto": True, "label": label, "reason": why, "sector_hint": hint}


def _mean(x: list[float]) -> float:
    return sum(x) / len(x)


def market_model(r: list[float], m: list[float]) -> dict:
    """한 종목 수익률 r 을 지수 수익률 m 으로 설명하는 직선 r = α + β·m + e (최소제곱).
    β = 지수가 1% 움직일 때 이 종목이 평균적으로 움직이는 % · R² = 하루 움직임 중 지수로 설명되는 몫."""
    mr, mm = _mean(r), _mean(m)
    vm = sum((x - mm) ** 2 for x in m)
    cv = sum((a - mr) * (b - mm) for a, b in zip(r, m))
    vr = sum((x - mr) ** 2 for x in r)
    beta = cv / vm if vm else 0.0
    alpha = mr - beta * mm
    r2 = cv * cv / (vm * vr) if vm and vr else 0.0
    return {"beta": beta, "alpha": alpha, "r2": r2}


def adjust_returns(r: list[float], m: list[float], mode: str) -> tuple[list[float], dict]:
    """mode: raw = 그대로 / excess = r − m (지수만큼 빼기) / beta = r − α − β·m (지수와 함께 움직이는 몫을 정확히 빼기)."""
    mm = market_model(r, m)
    if mode == "excess":
        return [a - b for a, b in zip(r, m)], mm
    if mode == "beta":
        return [a - mm["alpha"] - mm["beta"] * b for a, b in zip(r, m)], mm
    return list(r), mm


def correlation(symbols: list[str], period: str = "1y", weights: Optional[dict] = None, cap: float = 1.0,
                adjust: str = "raw", bench: str = "auto") -> dict:
    """고른 종목들의 일간 로그 수익률 상관계수 행렬 + 변동성 + 비중별 포트폴리오 위험.
    모든 종목이 함께 거래된 날만 쓴다(국내·미국이 섞이면 두 나라가 모두 연 날).
    adjust(v22): raw | excess | beta — 상관 행렬만 '공유 지수를 뺀 수익률'로 계산한다. 비중별 위험(변동성)은 실제로 흔들리는
    크기이므로 늘 원래 수익률로. 지수 기준이면 원래 상관(matrix_raw)·종목별 β·R²·고유 변동성도 함께."""
    if period not in PERIOD_DAYS:
        raise FinanceError(f"period 는 {list(PERIOD_DAYS)} 중 하나")
    if adjust not in ADJ_LABEL:
        raise FinanceError(f"adjust 는 {list(ADJ_LABEL)} 중 하나")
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
    bm = shared_benchmark(use, bench)
    bclose = {}
    for b in bm["used"]:
        c, e = _closes(b, years)
        if len(c) < 30:
            raise FinanceError(f"기준 지수 {_bench_label(b)} 일봉을 받지 못했습니다" + (f" — {e}" if e else ""))
        bclose[b] = c
    common = set.intersection(*(set(got[s][0]) for s in use), *(set(c) for c in bclose.values()))
    dates = sorted(common)[-(days + 1):]
    if len(dates) < 21:
        raise FinanceError("함께 거래된 날이 20일이 안 됩니다 (상장한 지 얼마 안 된 종목이 있나요?)")

    def lr(c):
        return [math.log(c[dates[t]] / c[dates[t - 1]]) for t in range(1, len(dates))]
    rets = [lr(got[s][0]) for s in use]
    bret = {b: lr(c) for b, c in bclose.items()}
    cov = _cov(rets)
    corr_raw = _corr_from_cov(cov)
    adj, mms = [], []
    for s, r in zip(use, rets):
        e, mm = adjust_returns(r, bret[bm["per"][s]], adjust)
        adj.append(e)
        mms.append(mm)
    corr = corr_raw if adjust == "raw" else _corr_from_cov(_cov(adj))
    vol = [round(math.sqrt(cov[i][i] * 252) * 100, 2) for i in range(len(use))]
    ret = [round((got[s][0][dates[-1]] / got[s][0][dates[0]] - 1) * 100, 2) for s in use]
    n = len(use)
    offs = [corr[i][j] for i in range(n) for j in range(i + 1, n) if corr[i][j] is not None]
    pairs = sorted(((corr[i][j], use[i], use[j]) for i in range(n) for j in range(i + 1, n) if corr[i][j] is not None))
    avg_corr_each = [round(sum(corr[i][j] for j in range(n) if j != i and corr[i][j] is not None) / (n - 1), 3) for i in range(n)]

    sets, wvec = {"equal": {"label": "같은 비중", **_port_stats([1 / n] * n, cov, vol)}}, {"equal": [1 / n] * n}
    acct = _account_weights(use)
    if acct:
        sets["account"] = {"label": "내 계좌 비중", "held": acct["held"], **_port_stats(acct["w"], cov, vol)}
        wvec["account"] = acct["w"]
    if weights:
        raw = [max(_f(weights.get(s)) or 0.0, 0.0) for s in use]
        if sum(raw) > 0:
            wvec["custom"] = [x / sum(raw) for x in raw]
            sets["custom"] = {"label": "직접 정한 비중", **_port_stats(wvec["custom"], cov, vol)}
    cap = min(max(_f(cap) or 1.0, 0.05), 1.0)
    wvec["minvar"] = min_variance(cov, cap)
    sets["minvar"] = {"label": "최소 분산 (계산)" + (f" · 한 종목 최대 {round(cap * 100)}%" if cap < 1 else ""),
                      **_port_stats(wvec["minvar"], cov, vol)}
    # v26: 감당 가능한 변동성 판정(S&P 500 기준) — 비중마다 같은 기간 SPY 와 비교
    try:
        spy, _e = _closes(BASKET_BENCH, years)
        for k, w in wvec.items():
            sets[k]["tolerance"] = _tolerance(w, [got[s][0] for s in use], dates, spy)
    except Exception as e:   # 판정은 덤 — 실패해도 상관 결과는 그대로
        for k in sets:
            sets[k].setdefault("tolerance", {"verdict": None, "verdict_text": f"S&P 500 비교를 못 했습니다 — {e}"})
    names = _names(use)
    bench_ret = {b: round((bclose[b][dates[-1]] / bclose[b][dates[0]] - 1) * 100, 2) for b in bm["used"]}
    idio = [round(math.sqrt(max(_cov([e])[0][0], 0) * 252) * 100, 2) for e in
            ([[a - mm["alpha"] - mm["beta"] * b for a, b in zip(r, bret[bm["per"][s]])] for s, r, mm in zip(use, rets, mms)])]
    raw_offs = [corr_raw[i][j] for i in range(n) for j in range(i + 1, n) if corr_raw[i][j] is not None]
    return {
        "adjust": adjust, "adjust_label": ADJ_LABEL[adjust],
        "bench": {**{k: bm[k] for k in ("used", "auto", "label", "reason", "sector_hint")},
                  "per": [bm["per"][s] for s in use], "ret": bench_ret,
                  "names": {b: _bench_label(b) for b in bm["used"]}},
        "beta": [round(mm["beta"], 2) for mm in mms], "r2": [round(mm["r2"] * 100, 1) for mm in mms],   # R² 는 %
        "idio_vol": idio,
        "matrix_raw": corr_raw if adjust != "raw" else None,
        "avg_corr_raw": round(sum(raw_offs) / len(raw_offs), 3) if raw_offs else None,
        "symbols": use, "names": [names.get(s, s) for s in use], "period": period, "period_label": PERIOD_LABEL[period],
        "n_days": len(dates) - 1, "start": dates[0], "end": dates[-1],
        "matrix": corr, "vol": vol, "ret": ret, "avg_corr_each": avg_corr_each,
        "avg_corr": round(sum(offs) / len(offs), 3) if offs else None,
        "pairs_low": [{"a": a, "b": b, "r": r, "raw": corr_raw[use.index(a)][use.index(b)]} for r, a, b in pairs[:3]],
        "pairs_high": [{"a": a, "b": b, "r": r, "raw": corr_raw[use.index(a)][use.index(b)]} for r, a, b in pairs[::-1][:3]],
        # 지수를 빼자 상관이 가장 많이 줄어든 짝 = 같이 움직인 게 대부분 '시장 탓'이던 짝
        "pairs_market": ([{"a": use[i], "b": use[j], "raw": corr_raw[i][j], "r": corr[i][j]}
                          for _, i, j in sorted(((corr_raw[i][j] - corr[i][j]), i, j) for i in range(n) for j in range(i + 1, n)
                                                if corr[i][j] is not None and corr_raw[i][j] is not None)[::-1][:3]]
                         if adjust != "raw" else []),
        "sets": sets, "errors": errors, "dropped": dropped,
        "mixed_markets": len({collect.is_kr_symbol(s) for s in use}) > 1,
        "not_advice": NOT_ADVICE,
    }


def _tolerance(w: list[float], closes: list[dict], dates: list[str], spy: dict) -> dict:
    """비중 w 로 매일 다시 맞춘 바구니의 일간 수익률을 SPY 와 같은 날끼리 비교해 감당 가능한 변동성을 판정(optimizer.tolerance).
    SPY 가 쉬는 날은 빼고, 연속한 두 거래일이 모두 SPY 에 있을 때만 하루 수익률로 쓴다."""
    from app.modules.finance import optimizer
    ds = [d for d in dates if d in spy]
    rp, rm = [], []
    for a, b in zip(ds, ds[1:]):
        rp.append(sum(wi * (c[b] / c[a] - 1) for wi, c in zip(w, closes)))
        rm.append(spy[b] / spy[a] - 1)
    if len(rp) < 20:
        return {"verdict": None, "verdict_text": "S&P 500 과 함께 거래된 날이 20일이 안 돼 판정하지 않습니다"}
    t = optimizer.tolerance(rp, rm)
    t["basis"] = "매일 비중을 다시 맞춘 수익률 · S&P 500 은 SPY ETF 로 대신 · 거래 비용·세금 없음"
    return t


def _account_weights(symbols: list[str]) -> Optional[dict]:
    snap = latest_snapshot()
    if not snap:
        return None
    val = {it["symbol"]: it.get("value_krw") or 0 for it in snap["items"]}
    w = [val.get(s, 0) for s in symbols]
    if sum(w) <= 0:
        return None
    return {"w": [x / sum(w) for x in w], "held": [s for s in symbols if val.get(s)]}


def correlation_pair(a: str, b: str, period: str = "1y", window: int = 60, adjust: str = "raw", bench: str = "auto") -> dict:
    """두 종목: 기간 전체 상관 + 굴러가는(rolling) window 일 상관 + 같은 출발점(100)으로 맞춘 가격.
    adjust(v22) 가 지수 기준이면 굴러가는 상관도 지수를 뺀 수익률로, 가격 대신 '지수를 뺀 누적'(처음 = 100)을 그린다.
    β 는 보여 주는 기간 전체로 한 번 잰 값."""
    a, b = clean_symbol(a), clean_symbol(b)
    if period not in PERIOD_DAYS:
        raise FinanceError(f"period 는 {list(PERIOD_DAYS)} 중 하나")
    if adjust not in ADJ_LABEL:
        raise FinanceError(f"adjust 는 {list(ADJ_LABEL)} 중 하나")
    window = min(max(int(window), 20), 250)
    days = PERIOD_DAYS[period]
    yrs = days / 252 + window / 252 + 0.2
    ca, ea = _closes(a, yrs)
    cb, eb = _closes(b, yrs)
    if "," in (bench or ""):   # 'A의 지수,B의 지수' — 상관 표(바구니 전체로 고른 지수)와 같은 기준을 쓰려고 화면이 넘김
        ba, bb = [clean_symbol(x) for x in bench.split(",")[:2]]
        bm = {"per": {a: ba, b: bb}, "used": list(dict.fromkeys([ba, bb])),
              "label": _bench_label(ba) if ba == bb else f"{_bench_label(ba)} / {_bench_label(bb)}"}
    else:
        bm = shared_benchmark([a, b], bench)
    bclose = {}
    for x in bm["used"]:
        c, e = _closes(x, yrs)
        if len(c) < 30:
            raise FinanceError(f"기준 지수 {_bench_label(x)} 일봉을 받지 못했습니다" + (f" — {e}" if e else ""))
        bclose[x] = c
    dates = sorted(set(ca) & set(cb) & set.intersection(*(set(c) for c in bclose.values())))
    if len(dates) < window + 2:
        raise FinanceError("두 종목(과 기준 지수)이 함께 거래된 날이 모자랍니다: " + " ".join(filter(None, [ea, eb])))

    def lr(c):
        return [math.log(c[dates[t]] / c[dates[t - 1]]) for t in range(1, len(dates))]
    ra, rb = lr(ca), lr(cb)
    ma, mb = lr(bclose[bm["per"][a]]), lr(bclose[bm["per"][b]])
    n_show = min(days, len(ra))
    # β 는 보여 주는 기간으로 재고, 그 β 로 전체(굴러가는 창 앞쪽 포함)를 고친다
    mma = market_model(ra[-n_show:], ma[-n_show:])
    mmb = market_model(rb[-n_show:], mb[-n_show:])
    raw_a, raw_b = ra, rb
    if adjust == "excess":
        ra, rb = [x - y for x, y in zip(ra, ma)], [x - y for x, y in zip(rb, mb)]
    elif adjust == "beta":   # α(평균 초과분)는 남겨 둔다 — 상관은 같고, 누적 그래프가 '지수 몫을 뺀 뒤 얼마나 앞섰나'를 보여 줌
        ra = [x - mma["beta"] * y for x, y in zip(ra, ma)]
        rb = [x - mmb["beta"] * y for x, y in zip(rb, mb)]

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
    k = len(shown) - 1

    def cum(rets):   # 처음 = 100 에서 (지수 뺀) 로그 수익률을 쌓아 간 값
        out, v = [100.0], 0.0
        for x in rets[-k:]:
            v += x
            out.append(round(100 * math.exp(v), 2))
        return out
    raw_full = pearson(raw_a[-k:], raw_b[-k:])
    b0 = bm["per"][a]
    return {"a": a, "b": b, "name_a": names.get(a, a), "name_b": names.get(b, b), "window": window,
            "period_label": PERIOD_LABEL[period], "corr": round(full, 4) if full is not None else None,
            "corr_raw": round(raw_full, 4) if raw_full is not None else None,
            "adjust": adjust, "adjust_label": ADJ_LABEL[adjust], "bench_label": bm["label"],
            "beta_a": round(mma["beta"], 2), "beta_b": round(mmb["beta"], 2),
            "r2_a": round(mma["r2"] * 100, 1), "r2_b": round(mmb["r2"] * 100, 1),
            "roll_dates": roll_dates, "roll": [round(x, 4) if x is not None else None for x in roll[-show:]],
            "dates": shown, "a_norm": [round(ca[d] / base_a * 100, 2) for d in shown],
            "b_norm": [round(cb[d] / base_b * 100, 2) for d in shown],
            "bench_norm": [round(bclose[b0][d] / bclose[b0][shown[0]] * 100, 2) for d in shown] if len(bm["used"]) == 1 else None,
            "a_adj": cum(ra) if adjust != "raw" else None, "b_adj": cum(rb) if adjust != "raw" else None}


BASKET_BENCH = "SPY"          # 바구니 가격 그래프의 기준 지수 — 늘 S&P 500 (SPY ETF 로 대신)
BASKET_MONTHS = 24            # 화면 기간 3·6·9·12·24개월 중 가장 긴 것


def basket_prices(symbols: list[str], months: int = BASKET_MONTHS) -> dict:
    """바구니 종목 + S&P 500(SPY) 의 최근 months 개월(+ 여유) 종가를 SPY 거래일에 맞춰 준다 (v25, 병철 요청 2026-10-11).
    화면(fin_portfolio.js)이 이것으로 비중을 바꿀 때마다 서버 왕복 없이 바구니 값·기간별 수익·낙폭·변동성을 다시 계산한다.
    SPY 가 쉬는 날(국내 휴장 차이 등)은 빼고, 종목이 그날 값이 없으면 바로 앞 값으로 채운다(최대 5거래일 — 상장 전은 비움)."""
    syms = []
    for s in symbols:
        s = clean_symbol(s)
        if s not in syms and s != BASKET_BENCH:
            syms.append(s)
    if not syms:
        raise FinanceError("바구니에 종목이 없습니다")
    if len(syms) > MAX_BASKET:
        raise FinanceError(f"한 번에 {MAX_BASKET}개까지")
    years = months / 12 + 0.15
    with ThreadPoolExecutor(max_workers=3) as ex:
        got = dict(zip(syms + [BASKET_BENCH], ex.map(lambda s: _closes(s, years), syms + [BASKET_BENCH])))
    bench, berr = got.pop(BASKET_BENCH)
    if len(bench) < 60:
        raise FinanceError("S&P 500(SPY) 일봉을 받지 못했습니다" + (f" — {berr}" if berr else ""))
    start = (date.fromisoformat(max(bench)) - timedelta(days=int(months * 30.44) + 12)).isoformat()
    dates = sorted(d for d in bench if d >= start)
    series, first, errors = {}, {}, {}
    for s, (c, e) in got.items():
        if e:
            errors[s] = e
        out, last, gap = [], None, 0
        for d in dates:
            v = c.get(d)
            if v is not None:
                last, gap = v, 0
            elif last is not None:
                gap += 1
                v = last if gap <= 5 else None
            out.append(round(v, 4) if v is not None else None)
        if any(v is not None for v in out):
            series[s] = out
            first[s] = next(d for d, v in zip(dates, out) if v is not None)
        else:
            errors.setdefault(s, "일봉을 받지 못했습니다")
    names = _names(list(series))
    fx, fx_src = _usdkrw()   # v27 계좌 총액(원·달러)으로 주식 수를 셀 때 — 미국 종목 값 × 환율
    return {"fx": fx, "fx_source": fx_src, "currency": {s: ("KRW" if collect.is_kr_symbol(s) else "USD") for s in series},
            "dates": dates, "bench": BASKET_BENCH, "bench_name": "S&P 500 (SPY ETF 로 대신)",
            "bench_close": [round(bench[d], 4) for d in dates], "series": series, "first": first,
            "names": {s: names.get(s, s) for s in series}, "errors": errors, "months": months,
            "note": "수정주가(토스증권) 종가 · 기간 시작일에 비중대로 사서 그대로 들고 간 값 · 거래 비용·세금·환율 없음",
            "not_advice": NOT_ADVICE}


def sp500_list() -> list[dict]:
    """종목 모음의 'S&P 500' 묶음 — 섹터별로 끌어 쓰라고 (편입 목록은 fin_universe, 위키백과 한 달에 한 번)."""
    from app.modules.finance.optimizer import universe
    from app.modules.finance.store import SECTOR_KO
    return [{"s": u["symbol"], "t": u["ticker"], "n": u["name"], "sec": SECTOR_KO.get(u["sector"], u["sector"])}
            for u in universe() if u["kind"] == "주식"]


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
    try:
        sp = sp500_list()
    except Exception:
        sp = []
    return {"held": held, "tracked": [t for t in tracked if t not in held], "extra": [e for e in extra if e not in held and e not in tracked],
            "names": names, "baskets": baskets, "periods": PERIOD_LABEL, "sp500": sp}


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
                    "shares": bk.get("shares") or None, "total": bk.get("total"), "cur": bk.get("cur"),   # v27 계좌 총액 · 주식 수
                    "groups": [{"id": str(g.get("id"))[:24], "name": str(g.get("name") or "")[:20]} for g in (bk.get("groups") or []) if g.get("id") and g.get("name")][:20] or None,
                    "gof": {clean_symbol(k): str(v)[:24] for k, v in (bk.get("gof") or {}).items() if v} or None,   # v33 세부 그룹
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
