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
