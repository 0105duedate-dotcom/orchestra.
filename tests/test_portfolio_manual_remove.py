"""v76 히트맵에서 빼기 — 직접 더한(다른 계좌) 종목을 통째로 또는 수량만큼 뺀다. 네트워크 없이(설정은 가짜 사전)."""
from pathlib import Path

import pytest

from app.modules.finance import collect, portfolio


@pytest.fixture()
def settings(monkeypatch):
    s = {"portfolio_manual": [
        {"symbol": "AAPL", "qty": 10.0, "avg": 150.0, "currency": "USD", "name": None, "buy_fx": 1300.0},
        {"symbol": "005930", "qty": 5.0, "avg": 70000.0, "currency": "KRW", "name": None, "buy_fx": None},
    ]}
    monkeypatch.setattr(portfolio, "_setting", lambda k: s.get(k))
    monkeypatch.setattr(portfolio, "_set_setting", lambda k, v: s.__setitem__(k, v))
    monkeypatch.setattr(portfolio, "_usdkrw", lambda: pytest.fail("빼기는 환율을 묻지 않음"))
    return s


def test_remove_whole_row(settings):
    rows = portfolio.remove_manual("aapl")
    assert [r["symbol"] for r in rows] == ["005930"]
    assert settings["portfolio_manual"] == rows


def test_remove_partial_keeps_avg_and_fx(settings):
    rows = portfolio.remove_manual("AAPL", 4)
    a = next(r for r in rows if r["symbol"] == "AAPL")
    assert a["qty"] == 6.0 and a["avg"] == 150.0 and a["buy_fx"] == 1300.0


def test_remove_qty_at_least_holding_drops_row(settings):
    rows = portfolio.remove_manual("005930", 5)
    assert [r["symbol"] for r in rows] == ["AAPL"]


def test_remove_unknown_or_bad_qty_errors(settings):
    with pytest.raises(collect.FinanceError):
        portfolio.remove_manual("MSFT")
    with pytest.raises(collect.FinanceError):
        portfolio.remove_manual("AAPL", -1)
    with pytest.raises(collect.FinanceError):
        portfolio.remove_manual("AAPL", currency="KRW")   # 통화가 다른 줄은 없음
    assert len(settings["portfolio_manual"]) == 2       # 실패하면 아무것도 안 바뀜


def test_api_delete(settings):
    from fastapi.testclient import TestClient
    from app.main import app
    c = TestClient(app)
    r = c.delete("/api/finance/portfolio/manual/AAPL?qty=3")
    assert r.status_code == 200 and next(x for x in r.json() if x["symbol"] == "AAPL")["qty"] == 7.0
    r = c.delete("/api/finance/portfolio/manual/AAPL")
    assert r.status_code == 200 and [x["symbol"] for x in r.json()] == ["005930"]
    assert c.delete("/api/finance/portfolio/manual/AAPL").status_code == 400
    assert c.delete("/api/finance/portfolio/manual/005930?qty=0").status_code == 422


def test_static_ui_wired():
    root = Path(__file__).resolve().parents[1] / "app" / "static"
    html = (root / "index.html").read_text(encoding="utf-8")
    assert 'id="pf-del-btn"' in html and 'id="pf-extra-list"' in html and "히트맵에 더하기" in html
    js = (root / "fin_portfolio.js").read_text(encoding="utf-8")
    for s in ("removeExtra", "drawExtraList", "data-pfdel", 'method: "DELETE"', "/portfolio/manual/add"):
        assert s in js, s
    # 새로 넣은 두 함수만 괄호 짝 확인 (파일 전체는 정규식 문자열 때문에 개수가 원래 안 맞음)
    code = js[js.index("async function removeExtra"):js.index("async function saveManual")]
    assert code.count("{") == code.count("}") and code.count("(") == code.count(")") and code.count("`") % 2 == 0
