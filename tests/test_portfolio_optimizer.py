"""v71 포트폴리오 최적화 엔진 — 네트워크 없이 가짜 일봉·배당·보유로."""
import math
import random
from datetime import date, timedelta

import pytest

from app.modules.finance import portfolio_optimizer as PO

SYMS = ["AAA", "BBB", "CCC", "VOO", "QQQ", "SCHD", "TLT", "069500", "SPY"]
DIVS = {"AAA": 0.0, "BBB": 0.045, "CCC": 0.01, "VOO": 0.013, "QQQ": 0.006, "SCHD": 0.036, "TLT": 0.042, "069500": 0.02, "SPY": 0.013}


def _fake_closes(n_days=420, seed=7, flip_after=None):
    """시장 요인 + 종목 고유 요인. flip_after 일 뒤로는 TLT 가 시장과 같은 방향으로 (상관 부호 반전)."""
    rnd = random.Random(seed)
    d0 = date(2025, 1, 2)
    days = []
    d = d0
    while len(days) < n_days:
        if d.weekday() < 5:
            days.append(d.isoformat())
        d += timedelta(days=1)
    load = {"AAA": 1.3, "BBB": 0.6, "CCC": 1.0, "VOO": 1.0, "QQQ": 1.2, "SCHD": 0.8, "TLT": -0.4, "069500": 0.7, "SPY": 1.0}
    px = {s: 100.0 for s in SYMS}
    out = {s: {} for s in SYMS}
    for k, day in enumerate(days):
        m = rnd.gauss(0.0004, 0.01)
        for s in SYMS:
            b = load[s]
            if s == "TLT" and flip_after is not None and k >= flip_after:
                b = 1.0
            idio = 0.0 if s in ("SPY", "VOO") else rnd.gauss(0, 0.012)
            px[s] *= math.exp(b * m + idio + (0.0001 if s == "VOO" else 0))
            out[s][day] = px[s]
    return out


@pytest.fixture()
def fake(monkeypatch):
    from app.core import db
    db.init_db(db.DB_PATH)
    data = {"closes": _fake_closes()}
    monkeypatch.setattr(PO, "_closes", lambda s, years: data["closes"].get(s, {}))
    monkeypatch.setattr(PO, "_fetch_div_yield", lambda s: (DIVS.get(s, 0.0), "test"))
    monkeypatch.setattr(PO, "_current_holdings", lambda: [
        {"symbol": "AAA", "name": "에이", "value_krw": 6_000_000}, {"symbol": "BBB", "name": "비", "value_krw": 3_000_000},
        {"symbol": "CCC", "name": "씨", "value_krw": 1_000_000}])
    monkeypatch.setattr(PO, "_decided", lambda: [])
    monkeypatch.setattr(PO, "_risk_free", lambda: (0.04, "test"))
    monkeypatch.setattr(PO.P, "_names", lambda syms: {})
    sent = []
    from app.modules.cloud import delivery
    monkeypatch.setattr(delivery, "_tg", lambda method, data, files=None: sent.append(data) or {})
    monkeypatch.setattr(delivery, "_token", lambda: "x")
    monkeypatch.setattr(delivery, "_chat", lambda: "1")
    data["sent"] = sent
    return data


def test_project_box_bounds_and_sum():
    w = PO.project_box([5, -3, 0.2, 0.1, 9], 0.03, 0.25)
    assert abs(sum(w) - 1) < 1e-6
    assert all(0.03 - 1e-9 <= x <= 0.25 + 1e-9 for x in w)


def test_ledoit_wolf_shrinks_toward_identity():
    rnd = random.Random(1)
    rets = [[rnd.gauss(0, 0.01) for _ in range(30)] for _ in range(8)]   # 표본이 적음 → 수축이 커야
    S, delta = PO.ledoit_wolf(rets)
    assert 0 < delta <= 1
    off = max(abs(S[i][j]) for i in range(8) for j in range(8) if i != j)
    raw = PO.P._cov(rets)
    off_raw = max(abs(raw[i][j]) for i in range(8) for j in range(8) if i != j)
    assert off < off_raw


def test_enforce_linear_floor():
    y = [0.0, 0.05, 0.01, 0.02]
    w = PO.enforce([0.7, 0.1, 0.1, 0.1], 0.03, 0.6, [(y, 0.03)])
    assert sum(a * b for a, b in zip(w, y)) >= 0.03 - 1e-6
    assert abs(sum(w) - 1) < 1e-6 and min(w) >= 0.03 - 1e-9


def test_universe_includes_index_pool_and_current_weights(fake):
    U = PO.universe()
    assert U["symbols"][:3] == ["AAA", "BBB", "CCC"]
    for s in PO.DEFAULT_INDEX_POOL:
        assert s in U["symbols"] and U["kind"][s] == "인덱스"
    assert U["kind"]["AAA"] == "개별주"
    assert U["current"]["AAA"] == 60.0 and U["current"]["VOO"] == 0.0


@pytest.mark.parametrize("method", list(PO.METHODS))
def test_optimize_no_zero_weights(fake, method):
    r = PO.optimize(method, min_weight=0.03, max_weight=0.25)
    assert r["ok"]
    for m, s in r["sets"].items():
        assert abs(sum(s["w"]) - 100) < 0.2, m
        assert min(s["w"]) >= 3.0 - 0.05, (m, s["w"])
        assert max(s["w"]) <= 25.0 + 0.05, (m, s["w"])
        assert s["index_share"] >= PO.INDEX_MIN * 100 - 0.2
    assert 0 < r["shrinkage"] <= 1
    tick = [a["ticker"] for a in r["assets"]]
    assert "SPY" not in tick and "TLT" in tick and "069500" in tick


def test_total_return_includes_dividend(fake):
    r = PO.optimize("max_sharpe")
    a = {x["ticker"]: x for x in r["assets"]}
    assert a["BBB"]["div"] == 4.5
    assert abs(a["BBB"]["total_exp"] - (a["BBB"]["price_exp"] + 4.5)) < 0.02
    assert r["mkt_div"] == 1.3


def test_dividend_target_and_weight(fake):
    base = PO.optimize("min_vol")
    tgt = PO.optimize("min_vol", div_target=0.03)
    assert tgt["sets"]["min_vol"]["div"] >= 3.0 - 0.02
    assert tgt["div_target"] == 3.0
    hi = PO.optimize("max_sharpe", div_weight=3.0)
    assert hi["sets"]["max_sharpe"]["div"] >= base["sets"]["max_sharpe"]["div"] - 0.01
    impossible = PO.optimize("min_vol", div_target=0.20)
    assert any("최대" in n for n in impossible["notes"])


def test_min_weight_adjustable_and_too_many(fake):
    r = PO.optimize("min_vol", min_weight=0.10, max_weight=0.25)
    assert r["min_weight"] == 10.0 or any("하한" in n for n in r["notes"])
    assert min(r["sets"]["min_vol"]["w"]) >= r["min_weight"] - 0.05


def test_index_min_and_pool_settings(fake):
    PO.set_index_pool(["VOO", "SCHD", "069500.KS"], 0.5)
    st = PO.settings()
    assert st["index_pool"] == ["VOO", "SCHD", "069500"] and st["index_min"] == 0.5
    r = PO.optimize("max_sharpe")
    assert r["sets"]["max_sharpe"]["index_share"] >= 50 - 0.2
    assert "QQQ" not in [a["ticker"] for a in r["assets"]]


def test_treemap_tiles_colors(fake):
    r = PO.optimize("risk_parity")
    t = {x["ticker"]: x for x in r["tiles"]}
    assert abs(sum(x["target"] for x in r["tiles"]) - 100) < 0.2
    assert t["AAA"]["state"] == "과다"          # 지금 60% → 상한 25% 이하
    assert t["VOO"]["state"] == "부족" and t["VOO"]["kind"] == "인덱스"
    assert t["AAA"]["delta"] < 0 and t["VOO"]["delta"] > 0
    assert {"ticker", "current", "target", "delta", "div", "kind"} <= set(t["BBB"])


def test_div_yield_failure_keeps_going(fake, monkeypatch):
    def boom(s):
        if s == "QQQ":
            raise PO.FinanceError("막힘")
        return DIVS.get(s, 0.0), "test"
    monkeypatch.setattr(PO, "_fetch_div_yield", boom)
    d = PO.div_yields(["QQQ", "SCHD"], force=True)
    assert d["QQQ"]["yield"] is None and "못 받음" in d["QQQ"]["note"]
    assert d["SCHD"]["yield"] == 0.036


def test_baseline_daily_alerts_and_flip(fake):
    # 전제: 앞쪽 자료로 스냅숏 (TLT 는 시장과 반대) — 이 시험은 '원래 수익률' 경고 (v72 기본은 지수 보정)
    PO.set_corr_settings(adjust="raw")
    fake["closes"] = _fake_closes(flip_after=None)
    snap = PO.snapshot_baseline("test", "byeong")
    assert snap["ok"] and snap["pairs"] > 10
    base = PO.active_baseline()
    r_tlt = base["pairs"]["TLT|VOO"]["eff"]
    assert r_tlt < 0
    # 최근 60일: TLT 가 시장과 같이 → 부호 반전 경고
    fake["closes"] = _fake_closes(flip_after=330)
    res = PO.run_daily()
    assert res["rows"] > 0
    al = PO.alerts("60")
    keys = {(x["a"], x["b"]) for x in al["alerts"]}
    assert ("TLT", "VOO") in keys
    x = [x for x in al["alerts"] if (x["a"], x["b"]) == ("TLT", "VOO")][0]
    assert x["flip"] and x["series"] and x["base"] < 0 < x["now"]
    assert res["telegram"] == "sent" and "상관관계 전제 이탈" in fake["sent"][0]["text"]
    # 같은 날 두 번째는 다시 안 보냄
    assert PO.notify_alerts() is None
    lines = PO.alert_lines()
    assert lines and lines[0].startswith("⚠")


def test_manual_baseline_override_and_views(fake):
    PO.set_corr_settings(adjust="raw")
    PO.snapshot_baseline("test", "byeong")
    PO.run_daily()
    p = PO.set_baseline_pair("voo", "aaa", rho=-0.9, memo="헤지 기대")
    assert p["rho_manual"] == -0.9 and p["memo"] == "헤지 기대" and p["eff"] == -0.9
    al = PO.alerts("60")
    assert any((x["a"], x["b"]) == ("AAA", "VOO") and x["manual"] for x in al["alerts"])
    for v in ("baseline", "daily", "diff"):
        cv = PO.corr_view(v, "60")
        assert cv["ok"] and len(cv["matrix"]) == len(cv["symbols"])
    i, j = cv["symbols"].index("AAA"), cv["symbols"].index("VOO")
    assert cv["matrix"][i][j] > 0.9   # 현재(양) − 전제(−0.9)
    # 새 스냅숏에도 손 보정·메모는 옮겨짐
    PO.snapshot_baseline("again", "byeong")
    assert PO.active_baseline()["pairs"]["AAA|VOO"]["memo"] == "헤지 기대"
    q = PO.set_baseline_pair("AAA", "VOO", clear=True)
    assert q["rho_manual"] is None
    with pytest.raises(PO.FinanceError):
        PO.set_baseline_pair("AAA", "VOO", rho=1.5)


def test_paper_summary_includes_alert(fake, monkeypatch):
    from app.modules.cloud import delivery
    monkeypatch.setattr(PO, "alert_lines", lambda limit=8: ["⚠ 상관관계 전제 이탈 1짝", "· TLT–VOO: 부호 반전"])
    txt = delivery.summary_text({"day": "2026-12-10", "edition": 1, "story": {"headline": "h"}})
    assert "상관관계 전제 이탈" in txt


def test_scheduler_part_registered():
    from app.modules.finance import scheduler
    assert scheduler.PARTS["poptcorr"] is PO.run_daily
    s = scheduler._summary("poptcorr", {"rows": 5, "alerts": 1, "errors": []})
    assert s["got"]["전제 이탈 경고"] == 1


def test_api_routes(fake):
    from fastapi.testclient import TestClient
    from app.main import app
    c = TestClient(app)
    m = c.get("/api/finance/popt/meta").json()
    assert "max_sharpe" in m["methods"] and m["defaults"]["min_weight"] == 3.0
    r = c.post("/api/finance/popt/run", json={"method": "min_vol", "min_weight": 3, "max_weight": 25, "div_target": 2.5}).json()
    assert r["ok"] and r["sets"]["min_vol"]["div"] >= 2.48
    assert c.post("/api/finance/popt/run", json={"min_weight": 0.5}).status_code == 422
    assert c.post("/api/finance/popt/corr/baseline").json()["ok"]
    assert c.put("/api/finance/popt/corr/baseline/AAA/BBB", json={"memo": "m"}).json()["memo"] == "m"
    assert c.get("/api/finance/popt/corr?view=diff&window=252").json()["view"] == "diff"
    assert c.put("/api/finance/popt/pool", json={"symbols": ["VOO", "TLT"], "index_min": 20}).json()["index_min"] == 0.2


def test_static_ui_wired():
    from pathlib import Path
    root = Path(__file__).resolve().parents[1] / "app" / "static"
    js = (root / "fin_popt.js").read_text(encoding="utf-8")
    for s in ("/popt/run", "/popt/corr", "/popt/corr/baseline", "/popt/pool", "squarify", "전제 상관관계", "현재 상관관계", "괴리 (현재 − 전제)",
              "상관관계 전제 이탈 경고", "현재 ", "예상 배당수익률", "자산구분", "window.finPopt"):
        assert s in js, s
    code = "\n".join(ln for ln in js.splitlines() if not ln.strip().startswith("//"))
    assert code.count("{") == code.count("}") and code.count("(") == code.count(")") and code.count("`") % 2 == 0
    b = (root / "fin_build.js").read_text(encoding="utf-8")
    assert 'data-pf="map"' in b and 'data-pf="cdrift"' in b and "finPopt?.mountMap" in b
    assert 'data-pf="opt"' in b   # 옛 3단계는 그대로
    html = (root / "index.html").read_text(encoding="utf-8")
    assert html.index("fin_popt.js") < html.index("fin_build.js")
