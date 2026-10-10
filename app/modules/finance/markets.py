"""시장 지표: 지수 · 원자재 · 환율 · 금리 일봉 (v23, 병철 요청 2026-10-11).

출처를 고르는 순서 (항목마다 MARKETS 의 src 를 앞에서부터):
1. toss_ind — 토스증권 시장 지표 일봉 /api/v1/market-indicators/{심볼}/candles (진짜 지수·금리의 시가·고가·저가·종가).
   2026-10 공식 문서 기준 받아 주는 심볼은 8개(코스피·코스닥·국고채 6종)뿐이다. 그래도 해외 지수·환율·원자재 후보 심볼을
   하루 한 번 실제로 물어보고(probe), 되면 그날부터 토스 것을 쓴다 — 토스가 범위를 넓히면 저절로 바뀌게.
2. etf — 그 지표를 따라가는 미국 ETF 의 토스증권 일봉 (예: 금 → GLD). 모양은 같고 값의 크기만 다르다.
3. fred — 미국 연준 FRED 일별 값 (환율·국채 금리·원유 현물). 하루 한 값(종가)뿐이라 캔들 대신 선으로 그린다.
저장: fin_ohlc 에 키를 붙여 — 토스 지표 'TI:KOSPI', FRED 'FRED:DGS10', ETF 는 티커 그대로(종목 캔들과 같이 씀).
"""
import threading
from datetime import date, datetime, timedelta
from typing import Optional

from app.modules.finance import collect
from app.modules.finance.collect import FinanceError

YEARS = 25                    # 월봉 이동평균 200 까지 (월봉 200개 ≈ 17년)
RECHECK_HOURS = 3
PROBE_DAYS = 1                # 토스 후보 심볼을 다시 물어보는 간격 (일)

GROUPS = ["지수", "원자재", "환율", "금리"]
# src: [(종류, 심볼), …] 앞에서부터 되는 것을 쓴다. unit: 화면 단위, rate=True 면 변화를 %p(포인트)로
MARKETS = [
    {"id": "KOSPI", "group": "지수", "name": "코스피", "unit": "pt", "src": [("toss_ind", "KOSPI")]},
    {"id": "KOSDAQ", "group": "지수", "name": "코스닥", "unit": "pt", "src": [("toss_ind", "KOSDAQ")]},
    {"id": "SPX", "group": "지수", "name": "S&P 500", "unit": "pt",
     "src": [("toss_ind", "SPX"), ("toss_ind", "SP500"), ("toss_ind", "US_SPX"), ("etf", "SPY")]},
    {"id": "COMP", "group": "지수", "name": "나스닥 종합", "unit": "pt",
     "src": [("toss_ind", "COMP"), ("toss_ind", "NASDAQ"), ("toss_ind", "IXIC"), ("toss_ind", "US_COMP"), ("etf", "ONEQ")]},
    {"id": "NDX", "group": "지수", "name": "나스닥 100", "unit": "pt",
     "src": [("toss_ind", "NDX"), ("toss_ind", "US_NDX"), ("etf", "QQQ")]},
    {"id": "DJI", "group": "지수", "name": "다우 존스", "unit": "pt",
     "src": [("toss_ind", "DJI"), ("toss_ind", "DJIA"), ("toss_ind", "US_DJI"), ("etf", "DIA")]},
    {"id": "RUT", "group": "지수", "name": "러셀 2000", "unit": "pt",
     "src": [("toss_ind", "RUT"), ("toss_ind", "US_RUT"), ("etf", "IWM")]},
    {"id": "SOX", "group": "지수", "name": "필라델피아 반도체", "unit": "pt",
     "src": [("toss_ind", "SOX"), ("toss_ind", "US_SOX"), ("etf", "SOXX")]},
    {"id": "VIX", "group": "지수", "name": "VIX (변동성 지수)", "unit": "pt",
     "src": [("toss_ind", "VIX"), ("toss_ind", "US_VIX"), ("fred", "VIXCLS")]},

    {"id": "GOLD", "group": "원자재", "name": "금", "unit": "$",
     "src": [("toss_ind", "GOLD"), ("toss_ind", "XAUUSD"), ("etf", "GLD")]},
    {"id": "SILVER", "group": "원자재", "name": "은", "unit": "$",
     "src": [("toss_ind", "SILVER"), ("toss_ind", "XAGUSD"), ("etf", "SLV")]},
    {"id": "WTI", "group": "원자재", "name": "원유 WTI", "unit": "$/배럴",
     "src": [("toss_ind", "WTI"), ("toss_ind", "CL"), ("fred", "DCOILWTICO")]},
    {"id": "BRENT", "group": "원자재", "name": "원유 브렌트", "unit": "$/배럴",
     "src": [("toss_ind", "BRENT"), ("fred", "DCOILBRENTEU")]},
    {"id": "OILETF", "group": "원자재", "name": "원유 ETF", "unit": "$", "src": [("etf", "USO")]},
    {"id": "NATGAS", "group": "원자재", "name": "천연가스", "unit": "$",
     "src": [("toss_ind", "NATGAS"), ("toss_ind", "NG"), ("etf", "UNG")]},
    {"id": "COPPER", "group": "원자재", "name": "구리", "unit": "$",
     "src": [("toss_ind", "COPPER"), ("toss_ind", "HG"), ("etf", "CPER")]},

    {"id": "USDKRW", "group": "환율", "name": "원/달러", "unit": "원",
     "src": [("toss_ind", "USDKRW"), ("toss_ind", "USD_KRW"), ("toss_ind", "FX_USDKRW"), ("fred", "DEXKOUS")]},
    {"id": "DXY", "group": "환율", "name": "달러 가치 (넓은 범위)", "unit": "지수",
     "src": [("toss_ind", "DXY"), ("toss_ind", "US_DXY"), ("fred", "DTWEXBGS")]},
    {"id": "USDJPY", "group": "환율", "name": "엔/달러", "unit": "엔", "src": [("toss_ind", "USDJPY"), ("fred", "DEXJPUS")]},
    {"id": "USDCNY", "group": "환율", "name": "위안/달러", "unit": "위안", "src": [("toss_ind", "USDCNY"), ("fred", "DEXCHUS")]},

    {"id": "US3M", "group": "금리", "name": "미국채 3개월", "unit": "%", "rate": True,
     "src": [("toss_ind", "US_BOND_3M"), ("fred", "DGS3MO")]},
    {"id": "US2Y", "group": "금리", "name": "미국채 2년", "unit": "%", "rate": True,
     "src": [("toss_ind", "US_BOND_2Y"), ("toss_ind", "US2Y"), ("fred", "DGS2")]},
    {"id": "US10Y", "group": "금리", "name": "미국채 10년", "unit": "%", "rate": True,
     "src": [("toss_ind", "US_BOND_10Y"), ("toss_ind", "US10Y"), ("fred", "DGS10")]},
    {"id": "US30Y", "group": "금리", "name": "미국채 30년", "unit": "%", "rate": True,
     "src": [("toss_ind", "US_BOND_30Y"), ("toss_ind", "US30Y"), ("fred", "DGS30")]},
    {"id": "US10Y2Y", "group": "금리", "name": "미국 장단기 금리차 (10년−2년)", "unit": "%p", "rate": True, "src": [("fred", "T10Y2Y")]},
    {"id": "KR3Y", "group": "금리", "name": "국고채 3년", "unit": "%", "rate": True, "src": [("toss_ind", "KR_BOND_3Y")]},
    {"id": "KR10Y", "group": "금리", "name": "국고채 10년", "unit": "%", "rate": True, "src": [("toss_ind", "KR_BOND_10Y")]},
]
BY_ID = {m["id"]: m for m in MARKETS}
ETF_NOTE = {
    "SPY": "S&P 500 을 따라가는 SPY ETF", "ONEQ": "나스닥 종합을 따라가는 ONEQ ETF", "QQQ": "나스닥 100 을 따라가는 QQQ ETF",
    "DIA": "다우를 따라가는 DIA ETF", "IWM": "러셀 2000 을 따라가는 IWM ETF", "SOXX": "반도체 지수를 따라가는 SOXX ETF",
    "GLD": "금 현물을 보관하는 GLD ETF (1주 ≈ 금 1/10 온스)", "SLV": "은 현물을 보관하는 SLV ETF",
    "USO": "WTI 원유 선물을 사는 USO ETF (선물을 갈아타는 비용 때문에 장기로는 유가보다 덜 오름)",
    "UNG": "천연가스 선물을 사는 UNG ETF (장기로는 가스 가격보다 크게 뒤처짐)", "CPER": "구리 선물을 사는 CPER ETF",
}
FRED_NOTE = {
    "DEXKOUS": "FRED DEXKOUS — 뉴욕 정오 기준 원/달러 (하루 한 값, 주 1번 몰아서 올라와서 그 뒤 며칠은 토스 매매기준율 16:00 값으로 메꿈)",
    "DTWEXBGS": "FRED 무역 가중 달러 지수(넓은 범위) — 교역국 통화 대비 달러 가치",
    "DEXJPUS": "FRED 뉴욕 정오 기준 엔/달러", "DEXCHUS": "FRED 뉴욕 정오 기준 위안/달러",
    "DGS3MO": "FRED 미국채 3개월 만기 수익률", "DGS2": "FRED 미국채 2년 만기 수익률", "DGS10": "FRED 미국채 10년 만기 수익률",
    "DGS30": "FRED 미국채 30년 만기 수익률", "T10Y2Y": "FRED 10년 − 2년 (음수면 '장단기 금리 역전')",
    "DCOILWTICO": "FRED WTI 원유 현물 (오클라호마 쿠싱)", "DCOILBRENTEU": "FRED 브렌트 원유 현물 (유럽)",
    "VIXCLS": "FRED VIX 종가 (S&P 500 옵션으로 잰 앞으로 30일 예상 변동성)",
}


def _setting(key, default=None):
    from app.modules.finance.store import get_setting
    return get_setting(key, default)


def _set_setting(key, value) -> None:
    from app.modules.finance.store import set_setting
    set_setting(key, value)


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _age_h(stamp: Optional[str]) -> float:
    try:
        return (datetime.now() - datetime.strptime(stamp or "", "%Y-%m-%d %H:%M:%S")).total_seconds() / 3600
    except ValueError:
        return 1e9


def items() -> list[dict]:
    """config/finance.json 의 "markets" 로 바꿀 수 있다 (같은 모양: id·group·name·unit·src)."""
    try:
        custom = collect.config().get("markets")
    except FinanceError:
        custom = None
    if not custom:
        return MARKETS
    out = []
    for m in custom:
        m = dict(m)
        m["src"] = [tuple(x) for x in m.get("src") or []]
        out.append(m)
    return out


def _item(mid: str) -> dict:
    for m in items():
        if m["id"] == (mid or "").upper():
            return m
    raise FinanceError(f"시장 지표 '{mid}' 를 모릅니다")


# ---------------------------------------------------------------- 토스 시장 지표: 되는 심볼 알아보기

def toss_catalog(force: bool = False) -> dict:
    """{심볼: {ok, error, at}} — 후보 심볼마다 토스에 일봉 한 개를 물어본 결과 (하루 보관)."""
    cat = _setting("toss_ind_catalog") or {}
    if not collect.toss_ready():
        return cat
    want = list(dict.fromkeys(s for m in items() for k, s in m["src"] if k == "toss_ind"))
    changed = False
    for s in want:
        c = cat.get(s)
        if c and not force and _age_h(c.get("at")) < PROBE_DAYS * 24:
            continue
        ok, err = collect.probe_toss_indicator(s)
        if ok is None:        # 네트워크 문제 등 — 판단 보류(지난 결과 유지)
            continue
        cat[s] = {"ok": ok, "error": err, "at": _now()}
        changed = True
    if changed:
        _set_setting("toss_ind_catalog", cat)
    return cat


def choose(m: dict, cat: Optional[dict] = None) -> Optional[tuple]:
    """항목의 출처 고르기 → (종류, 심볼). 토스 지표는 물어봐서 된 것만."""
    cat = toss_catalog() if cat is None else cat
    for kind, sym in m["src"]:
        if kind == "toss_ind":
            if collect.toss_ready() and (cat.get(sym) or {}).get("ok"):
                return kind, sym
        elif kind == "etf":
            return kind, sym
        elif kind == "fred":
            return kind, sym
    return None


def _key(kind: str, sym: str) -> str:
    return {"toss_ind": f"TI:{sym}", "fred": f"FRED:{sym}"}.get(kind, sym).upper()


_locks: dict = {}
_guard = threading.Lock()


def _lock(k):
    with _guard:
        return _locks.setdefault(k, threading.Lock())


def ensure(kind: str, sym: str, force: bool = False) -> dict:
    """그 출처의 일봉을 YEARS 해까지 받아 둔다. 처음은 전부, 그다음은 3시간마다 최근 것만. → {rows, error}"""
    if kind == "etf":
        from app.modules.finance import portfolio
        return portfolio.ensure_ohlc(sym, YEARS, force)
    from app.modules.finance.portfolio import ohlc_rows
    key = _key(kind, sym)
    want_from = (date.today() - timedelta(days=int(365.25 * YEARS))).isoformat()
    with _lock(key):
        rows = ohlc_rows(key)
        meta = _setting(f"ohlc:{key}") or {}
        need_full = not rows or ((meta.get("from") or "9999") > want_from and rows[0][0] > want_from)
        if not (need_full or force or _age_h(meta.get("checked")) >= RECHECK_HOURS):
            return {"rows": rows, "error": meta.get("error")}
        start = want_from if need_full else (date.fromisoformat(rows[-1][0]) - timedelta(days=15)).isoformat()
        err = None
        try:
            if kind == "toss_ind":
                got = collect.fetch_toss_indicator(sym, start)
            else:
                got = [(d, v, v, v, v, None) for d, v in collect.fetch_fred_daily(sym, start)]
            collect.save_ohlc(key, got)
            rows = ohlc_rows(key)
            if key == "FRED:DEXKOUS" and rows and collect.toss_ready():
                rows = _fill_usdkrw(key, rows)
        except FinanceError as e:
            err = str(e)
        except Exception as e:
            err = f"{type(e).__name__} {e}"
        _set_setting(f"ohlc:{key}", {"checked": _now(), "error": err,
                                     "from": want_from if (need_full and not err) else meta.get("from")})
        return {"rows": rows, "error": err}


def _fill_usdkrw(key: str, rows: list) -> list:
    """FRED 원/달러(DEXKOUS)는 주 1번 몰아서 올라와 최대 1주 늦다 → 그 뒤 평일은 토스 매매기준율(16:00)로 메꾼다.
    다음에 FRED 가 그날 값을 올리면 그 값으로 덮인다."""
    from app.modules.finance.portfolio import ohlc_rows
    last = date.fromisoformat(rows[-1][0])
    now = collect._kst_now()
    end = now.date() if now.hour >= 16 else now.date() - timedelta(days=1)
    days, d = [], last + timedelta(days=1)
    while d <= end and len(days) < 15:
        if d.weekday() < 5:
            days.append(d.isoformat())
        d += timedelta(days=1)
    if not days:
        return rows
    got = collect.fetch_toss_usdkrw_days(days)
    if got:
        collect.save_ohlc(key, [(dd, v, v, v, v, None) for dd, v in got])
        _set_setting("usdkrw_filled", {"days": [dd for dd, _ in got], "at": _now()})
        return ohlc_rows(key)
    return rows


def _source_info(m: dict, kind: str, sym: str) -> dict:
    if kind == "toss_ind":
        return {"kind": kind, "symbol": sym, "label": f"토스증권 시장 지표 {sym}", "line": False, "proxy": False,
                "note": "토스증권이 주는 진짜 지표 일봉(시가·고가·저가·종가)"}
    if kind == "etf":
        return {"kind": kind, "symbol": sym, "label": f"{sym} ETF (토스증권 일봉)", "line": False, "proxy": True,
                "note": f"{m['name']} 자체가 아니라 {ETF_NOTE.get(sym, sym + ' ETF')}의 캔들 — 토스증권 Open API 가 이 지표를 주지 않아 같은 방향으로 움직이는 ETF 로 대신"}
    return {"kind": kind, "symbol": sym, "label": f"FRED {sym}", "line": True, "proxy": False,
            "note": FRED_NOTE.get(sym, f"FRED {sym}") + " — 하루 한 값(종가)만 있어 캔들 대신 선과 이동평균"}


# ---------------------------------------------------------------- 화면: 목록 칸 · 큰 차트

_bg = {"running": False}


def refresh_all(force: bool = False) -> dict:
    """모든 항목을 새로 (서버가 3시간마다). 토스 후보 심볼도 하루 한 번 다시 물어본다. force = 기다리지 않고 지금 모두."""
    cat = toss_catalog(force)
    done, errors = {}, []
    for m in items():
        ch = choose(m, cat)
        if not ch:
            errors.append(f"{m['name']}: 쓸 수 있는 출처 없음")
            continue
        r = ensure(*ch, force=force)
        done[m["id"]] = len(r["rows"])
        if r["error"]:
            errors.append(f"{m['name']}({ch[1]}): {r['error']}")
    _set_setting("markets_at", {"at": _now(), "errors": errors[:12]})
    return {"done": done, "errors": errors}


def _bg_refresh() -> None:
    if _bg["running"]:
        return
    _bg["running"] = True

    def go():
        try:
            refresh_all()
        except Exception:
            pass
        finally:
            _bg["running"] = False
    threading.Thread(target=go, name="finance-markets", daemon=True).start()


def overview(n: int = 40) -> dict:
    """묶음(지수·원자재·환율·금리)마다 칸: 최근 값·전일 대비·작은 그림. DB 만 읽고, 비었거나 오래됐으면 뒤에서 받기 시작."""
    from app.modules.finance.portfolio import ohlc_rows
    cat = _setting("toss_ind_catalog") or {}
    out, stale = [], False
    for m in items():
        ch = choose(m, cat) if cat or not collect.toss_ready() else None
        if ch is None and collect.toss_ready() and not cat:
            stale = True      # 아직 토스에 물어보지 않음
            ch = next(((k, s) for k, s in m["src"] if k != "toss_ind"), None)
        if ch is None:
            out.append({"id": m["id"], "group": m["group"], "name": m["name"], "unit": m.get("unit"), "error": "쓸 수 있는 출처 없음"})
            continue
        kind, sym = ch
        rows = ohlc_rows(sym.upper() if kind == "etf" else _key(kind, sym))
        meta = _setting(f"ohlc:{sym.upper() if kind == 'etf' else _key(kind, sym)}") or {}
        if not rows or _age_h(meta.get("checked")) >= RECHECK_HOURS:
            stale = True
        it = {"id": m["id"], "group": m["group"], "name": m["name"], "unit": m.get("unit"), "rate": bool(m.get("rate")),
              "source": _source_info(m, kind, sym), "error": meta.get("error") if not rows else None}
        if rows:
            last, prev = rows[-1], (rows[-2] if len(rows) > 1 else None)
            it.update(date=last[0], close=last[4])
            if prev:
                it["change"] = round(last[4] - prev[4], 4)
                it["change_pct"] = round((last[4] / prev[4] - 1) * 100, 2) if prev[4] and not m.get("rate") else None
            it["bars"] = [{"t": d, "o": o, "h": h, "l": l, "c": c} for d, o, h, l, c, _ in rows[-n:]]
        out.append(it)
    if stale:
        _bg_refresh()
    meta = _setting("markets_at") or {}
    return {"groups": GROUPS, "items": out, "loading": _bg["running"], "fetched_at": meta.get("at"),
            "errors": meta.get("errors") or [],
            "toss_supported": sorted(s for s, c in cat.items() if c.get("ok")),
            "toss_checked": sorted(cat), "toss_ready": collect.toss_ready()}


def candles(mid: str, tf: str = "d", n: int = 250) -> dict:
    """큰 차트: portfolio.candles 와 같은 모양 + line(종가만 있는 출처)·unit·출처 설명."""
    from app.modules.finance.portfolio import MA_WINDOWS, TF_LABEL, resample, sma
    if tf not in TF_LABEL:
        raise FinanceError("tf 는 d(일봉)·w(주봉)·m(월봉) 중 하나")
    m = _item(mid)
    ch = choose(m)
    if not ch:
        raise FinanceError(f"{m['name']}: 쓸 수 있는 출처가 없습니다")
    got = ensure(*ch)
    rows = got["rows"]
    bars = resample(rows, tf)
    closes = [b["c"] for b in bars]
    src = _source_info(m, *ch)
    return {
        "symbol": m["id"], "market": m["id"], "name": m["name"], "unit": m.get("unit"), "rate": bool(m.get("rate")),
        "tf": tf, "tf_label": TF_LABEL[tf], "bars": bars[-n:], "ma": {str(k): sma(closes, k)[-n:] for k in MA_WINDOWS},
        "total": len(bars), "first": rows[0][0] if rows else None, "last": rows[-1][0] if rows else None,
        "ma_ready": {str(k): len(bars) >= k for k in MA_WINDOWS},
        "line": src["line"], "source": src["label"], "source_info": src, "index": None,
        "adjusted": "지표 값 그대로" if ch[0] != "etf" else "수정주가(분할 등 반영)", "error": got["error"],
    }


def refresh_market_all() -> dict:
    """scheduler part indices: 지수 종가·지수 캔들·계좌(portfolio.refresh_market) + 시장 지표 전부."""
    from app.modules.finance import portfolio
    res = portfolio.refresh_market()
    try:
        mk = refresh_all()
        res["errors"] = res["errors"] + mk["errors"]
        res["markets"] = mk["done"]
    except Exception as e:
        res["errors"].append(f"시장 지표: {type(e).__name__} {e}")
    return res
