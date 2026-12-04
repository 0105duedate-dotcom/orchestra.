"""v67 포트폴리오 히트맵 — 토스 계좌에 없는(하나증권 등 다른 계좌) 종목도 정규장에는 현재가로 움직이는지.
네트워크 없이: 토스·Yahoo 응답과 시각을 가짜로 바꾼다."""
import json
from datetime import datetime

import pytest

from app.modules.finance import collect, portfolio


@pytest.fixture(autouse=True)
def _clear_cache():
    collect._live_cache.clear()
    yield
    collect._live_cache.clear()


def _toss_candles(bars):
    return {"result": {"candles": [{"timestamp": f"{d}T00:00:00", "closePrice": c} for d, c in bars]}}


def test_live_quote_from_toss_unfinished_bar(monkeypatch):
    monkeypatch.setattr(collect, "price_source", lambda: "toss")
    monkeypatch.setattr(collect, "_us_eastern_now", lambda: datetime(2026, 12, 4, 11, 0))
    monkeypatch.setattr(collect, "us_last_done", lambda: "2026-12-03")
    monkeypatch.setattr(collect, "_toss_get", lambda path, params: _toss_candles(
        [("2026-12-02", 100.0), ("2026-12-03", 110.0), ("2026-12-04", 115.5)]))
    q = collect.fetch_live_quote("nvda")
    assert q["last"] == 115.5 and q["prev_close"] == 110.0 and q["move"] == 5.0
    assert q["src"] == "토스 현재가"


def test_live_quote_falls_back_to_yahoo(monkeypatch):
    monkeypatch.setattr(collect, "price_source", lambda: "toss")

    def boom(path, params):
        raise collect.FinanceError("막힘", 401)
    monkeypatch.setattr(collect, "_toss_get", boom)
    meta = {"chart": {"result": [{"meta": {"regularMarketPrice": 52.0, "chartPreviousClose": 50.0}}]}}
    monkeypatch.setattr(collect, "_get", lambda url, **kw: json.dumps(meta).encode())
    q = collect.fetch_live_quote("XYZ")
    assert q["last"] == 52.0 and q["move"] == 4.0 and q["src"] == "Yahoo 현재가"


def test_live_quote_none_when_no_unfinished_bar(monkeypatch):
    monkeypatch.setattr(collect, "price_source", lambda: "toss")
    monkeypatch.setattr(collect, "_us_eastern_now", lambda: datetime(2026, 12, 4, 11, 0))
    monkeypatch.setattr(collect, "us_last_done", lambda: "2026-12-03")
    monkeypatch.setattr(collect, "_toss_get", lambda path, params: _toss_candles([("2026-12-02", 100.0), ("2026-12-03", 110.0)]))
    monkeypatch.setattr(collect, "_get", lambda url, **kw: b'{"chart": {"result": []}}')
    assert collect.fetch_live_quote("ABC") is None


def _cur():
    toss = {"symbol": "AAPL", "name": "Apple", "market": "US", "currency": "USD", "qty": 1.0, "avg": 100.0, "last": 120.0,
            "cost": 100.0, "value": 120.0, "pl": 20.0, "day_pl": 2.0, "day_rate": 1.69, "price_basis": "live",
            "value_krw": 168000.0, "cost_krw": 140000.0, "cost_krw_buy": 140000.0}
    return {"source": "toss", "items": [toss],
            "summary": {"fx": 1400.0, "source_label": "토스증권 계좌",
                        "price_basis": {"mode": "live", "live": ["AAPL"], "closed": [], "missing": [], "close_dates": {}}}}


def _patch_common(monkeypatch, regular: bool):
    monkeypatch.setattr(portfolio, "_names", lambda syms: {s: s for s in syms})
    monkeypatch.setattr(portfolio, "market_is_regular", lambda mk, now=None: regular)
    monkeypatch.setattr(collect, "fetch_live_quote", lambda sym: {"last": 55.0, "prev_close": 50.0, "move": 10.0, "src": "토스 현재가"})
    monkeypatch.setattr(portfolio, "_last_regular_session",
                        lambda sym, mk, now: {"date": "2026-12-03", "close": 50.0, "move": 0.0, "src": "토스 일봉"})


def test_merge_extra_uses_live_price_in_regular_session(monkeypatch):
    _patch_common(monkeypatch, regular=True)
    manual = [{"symbol": "HANA1", "qty": 10.0, "avg": 40.0, "currency": "USD", "buy_fx": 1400.0}]
    out = portfolio.merge_extra(_cur(), manual, now=datetime(2026, 12, 5, 1, 0))
    it = next(i for i in out["items"] if i["symbol"] == "HANA1")
    assert it["last"] == 55.0 and it["price_basis"] == "live"
    assert it["value"] == 550.0 and it["day_rate"] == 10.0
    pb = out["summary"]["price_basis"]
    assert pb["mode"] == "live" and "HANA1" in pb["live"] and pb["extra_live"] == ["HANA1"]


def test_merge_extra_uses_close_outside_regular_session(monkeypatch):
    _patch_common(monkeypatch, regular=False)
    manual = [{"symbol": "HANA1", "qty": 10.0, "avg": 40.0, "currency": "USD", "buy_fx": 1400.0}]
    out = portfolio.merge_extra(_cur(), manual, now=datetime(2026, 12, 5, 12, 0))
    it = next(i for i in out["items"] if i["symbol"] == "HANA1")
    assert it["last"] == 50.0 and it["price_basis"] == "close"
    pb = out["summary"]["price_basis"]
    assert "HANA1" in pb["closed"] and pb["mode"] == "mixed" and pb["close_dates"] == {"2026-12-03": 1}


def test_merge_extra_falls_back_to_close_when_live_fails(monkeypatch):
    _patch_common(monkeypatch, regular=True)
    monkeypatch.setattr(collect, "fetch_live_quote", lambda sym: None)
    manual = [{"symbol": "HANA1", "qty": 10.0, "avg": 40.0, "currency": "USD", "buy_fx": 1400.0}]
    out = portfolio.merge_extra(_cur(), manual, now=datetime(2026, 12, 5, 1, 0))
    it = next(i for i in out["items"] if i["symbol"] == "HANA1")
    assert it["last"] == 50.0 and it["price_basis"] == "close"


def test_merge_extra_same_symbol_follows_toss_price(monkeypatch):
    _patch_common(monkeypatch, regular=True)
    manual = [{"symbol": "AAPL", "qty": 1.0, "avg": 100.0, "currency": "USD", "buy_fx": 1400.0}]
    out = portfolio.merge_extra(_cur(), manual, now=datetime(2026, 12, 5, 1, 0))
    it = out["items"][0]
    assert it["qty"] == 2.0 and it["value"] == 240.0 and it["extra_qty"] == 1.0


# ---- v67.2 토스 조회가 막혔을 때 · 화면 자동 새로고침

def _toss_item():
    return {"symbol": "AAPL", "market": "US", "currency": "USD", "qty": 2.0, "cost": 200.0, "value": 240.0, "last": 120.0,
            "day_rate": 0.0, "pl": 40.0, "pl_rate": 20.0}


def test_force_close_still_uses_live_quote_in_regular_session(monkeypatch):
    monkeypatch.setattr(portfolio, "market_is_regular", lambda mk, now=None: True)
    monkeypatch.setattr(collect, "fetch_live_quote", lambda sym: {"last": 130.0, "prev_close": 125.0, "move": 4.0, "src": "Yahoo 현재가"})
    monkeypatch.setattr(portfolio, "_last_regular_session", lambda *a: pytest.fail("정규장 현재가가 있으면 종가를 찾지 않음"))
    items = [_toss_item()]
    pb = portfolio.apply_price_basis(items, now=datetime(2026, 12, 5, 1, 0), force_close=True)
    it = items[0]
    assert it["price_basis"] == "live" and it["last"] == 130.0 and it["value"] == 260.0
    assert it["day_rate"] == 4.0 and it["pl_rate"] == 30.0 and it["last_toss"] == 120.0
    assert pb["mode"] == "live" and pb["live"] == ["AAPL"]


def test_force_close_falls_back_to_close_without_quote(monkeypatch):
    monkeypatch.setattr(portfolio, "market_is_regular", lambda mk, now=None: True)
    monkeypatch.setattr(collect, "fetch_live_quote", lambda sym: None)
    monkeypatch.setattr(portfolio, "_last_regular_session",
                        lambda sym, mk, now: {"date": "2026-12-03", "close": 110.0, "move": 0.0, "src": "토스 일봉"})
    items = [_toss_item()]
    pb = portfolio.apply_price_basis(items, now=datetime(2026, 12, 5, 1, 0), force_close=True)
    assert items[0]["price_basis"] == "close" and items[0]["last"] == 110.0 and pb["mode"] == "close"


def test_portfolio_keeps_toss_holdings_when_toss_fails(monkeypatch):
    """토스 조회가 막혀도 다른 계좌만 남지 않고, 마지막 토스 보유(가격은 다시 계산) + 다른 계좌를 합친다."""
    manual = [{"symbol": "HANA1", "qty": 1.0, "avg": 40.0, "currency": "USD", "buy_fx": 1400.0}]
    settings = {"portfolio_manual": manual, "portfolio_at": {"at": "2026-12-05 00:00:00", "error": "토스 막힘"}}
    monkeypatch.setattr(portfolio, "_setting", lambda k: settings.get(k))
    monkeypatch.setattr(collect, "toss_ready", lambda: True)

    def fail():
        raise portfolio.FinanceError("토스 막힘")
    monkeypatch.setattr(portfolio, "refresh_holdings", fail)
    snap = {**_cur(), "day": "2026-12-04", "taken_at": "2026-12-04 23:00:00"}
    monkeypatch.setattr(portfolio, "latest_snapshot", lambda source=None: snap)
    monkeypatch.setattr(portfolio, "compute_manual", lambda: pytest.fail("토스 기록이 있으면 다른 계좌만 그리지 않음"))
    monkeypatch.setattr(portfolio, "reprice_stale", lambda s: {**s, "repriced_at": "x"})
    monkeypatch.setattr(portfolio, "with_basis", lambda s, i: (s, i))
    monkeypatch.setattr(portfolio, "merge_extra", lambda cur, m: {**cur, "merged": [x["symbol"] for x in m]})
    monkeypatch.setattr(portfolio, "history", lambda days=400: [])
    out = portfolio.portfolio("now")
    assert "토스 막힘" in out["error"]
    assert out["current"]["merged"] == ["HANA1"] and out["current"]["repriced_at"] == "x"
    assert out["current"]["items"][0]["symbol"] == "AAPL"


def test_screen_polls_even_when_opened_before_market_open():
    from pathlib import Path
    js = (Path(__file__).resolve().parents[1] / "app" / "static" / "fin_portfolio.js").read_text(encoding="utf-8")
    body = js[js.index("async function loadPortfolio"):js.index("function drawPortfolio")]
    assert "60000" in body and "300000" in body
    assert 'if (mode === "live" || mode === "mixed") {' not in body   # 장외에 연 화면도 타이머를 단다
