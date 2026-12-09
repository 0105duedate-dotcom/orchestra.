"""v72 상관 추적 — 지수 보정 · 추적 종목 직접 고르기 · 행렬 위/신호 아래 (네트워크 없이 가짜 일봉)."""
import pytest

from app.modules.finance import portfolio_optimizer as PO
from tests.test_portfolio_optimizer import _fake_closes, fake  # noqa: F401 — 같은 가짜 자료 fixture


def _latest(window_key):
    rows = PO._q("SELECT a, b, rho FROM portfolio_corr_daily WHERE window = ? AND day = (SELECT MAX(day) FROM portfolio_corr_daily WHERE window = ?)",
                 (window_key, window_key))
    return {(r["a"], r["b"]): r["rho"] for r in rows}


def test_default_adjust_is_beta(fake):
    assert PO.corr_settings() == {"symbols": None, "adjust": "beta"}
    assert PO.meta()["corr_settings"]["adjust"] == "beta"


def test_beta_adjust_removes_market_part(fake):
    res = PO.run_daily()
    raw, beta = _latest("252"), _latest("252b")
    # AAA·CCC 는 시장 요인만 함께 — 원래 상관은 높고, 지수 보정하면 0 근처
    assert raw[("AAA", "CCC")] > 0.3
    assert abs(beta[("AAA", "CCC")]) < 0.2
    assert raw[("AAA", "CCC")] - beta[("AAA", "CCC")] > 0.25
    # 지수와 똑같이 움직이는 VOO·SPY(=지수 자신)는 지수 보정에서 빠짐
    assert "VOO" in res["beta_skipped"]
    assert not any("VOO" in k for k in beta)
    assert any("VOO" in k for k in raw)
    assert res["adjust"] == "beta"


def test_custom_tracking_list_and_views(fake):
    info = PO.set_corr_settings(["aaa", "BBB", "tlt", "CCC"])
    assert info["custom"] and info["symbols"] == ["AAA", "BBB", "TLT", "CCC"]
    assert PO.tracked_symbols() == ["AAA", "BBB", "TLT", "CCC"]
    res = PO.run_daily()
    assert res["symbols"] == ["AAA", "BBB", "TLT", "CCC"]
    # 권장 비중 지도의 인덱스 풀(QQQ·SCHD …)은 추적에 끼지 않음
    assert all("QQQ" not in k and "SCHD" not in k for k in _latest("60"))
    for adj in ("raw", "beta"):
        cv = PO.corr_view("daily", "60", adj)
        assert cv["adjust"] == adj and cv["symbols"] == ["AAA", "BBB", "TLT", "CCC"]
        assert cv["track"]["custom"] and len(cv["matrix"]) == 4
    # 처음 기준(자동) 스냅숏도 추적 종목만
    assert PO.active_baseline()["snap"]["symbols"] == ["AAA", "BBB", "TLT", "CCC"]
    # 후보 전체(기본)로 되돌리기
    back = PO.set_corr_settings(reset=True)
    assert not back["custom"] and "VOO" in back["symbols"]


def test_adding_symbol_fills_baseline_and_backfills(fake):
    PO.set_corr_settings(["AAA", "BBB"])
    PO.snapshot_baseline("test", "byeong")
    PO.run_daily()
    base = PO.active_baseline()
    assert set(base["pairs"]) == {"AAA|BBB"}
    PO.set_corr_settings(["AAA", "BBB", "CCC"])
    res = PO.run_daily()
    assert res["baseline_filled"] >= 2
    base = PO.active_baseline("beta")
    assert {"AAA|BBB", "AAA|CCC", "BBB|CCC"} <= set(base["pairs"])
    assert base["pairs"]["AAA|CCC"]["eff"] is not None and base["pairs"]["AAA|CCC"]["eff_raw"] is not None
    assert "CCC" in base["snap"]["symbols"]
    assert len(PO.pair_series("AAA", "CCC", "60", 60, "beta")) > 5   # 새 종목도 추이 미니 차트용으로 거슬러 기록


def test_manual_override_per_adjust(fake):
    PO.set_corr_settings(["AAA", "BBB", "CCC"])
    PO.snapshot_baseline("test", "byeong")
    p = PO.set_baseline_pair("AAA", "CCC", rho=-0.5, memo="보정 기대", adjust="beta")
    assert p["rho_manual_beta"] == -0.5 and p["eff"] == -0.5 and p["eff_raw"] == p["rho"]
    assert p["rho_manual"] is None
    PO.run_daily()
    al = PO.alerts("60", "beta")
    hit = [x for x in al["alerts"] if (x["a"], x["b"]) == ("AAA", "CCC")]
    assert hit and hit[0]["manual"] and al["adjust_label"].startswith("지수 보정")
    # 원래 수익률 쪽 전제는 그대로
    assert not any(x["manual"] for x in PO.alerts("60", "raw")["alerts"])
    # 새 스냅숏에도 지수 보정 손 보정이 옮겨짐
    PO.snapshot_baseline("again", "byeong")
    assert PO.active_baseline("beta")["pairs"]["AAA|CCC"]["rho_manual_beta"] == -0.5
    q = PO.set_baseline_pair("AAA", "CCC", clear=True, adjust="beta")
    assert q["rho_manual_beta"] is None


def test_alerts_only_inside_tracked(fake):
    PO.set_corr_settings(adjust="raw")
    fake["closes"] = _fake_closes()
    PO.snapshot_baseline("test", "byeong")          # 후보 전체로 전제
    fake["closes"] = _fake_closes(flip_after=330)
    PO.set_corr_settings(["AAA", "BBB", "CCC"])     # TLT·VOO 는 추적에서 뺌
    PO.run_daily()
    al = PO.alerts("60")
    assert all(x["a"] in ("AAA", "BBB", "CCC") and x["b"] in ("AAA", "BBB", "CCC") for x in al["alerts"])


def test_settings_validation(fake):
    with pytest.raises(PO.FinanceError):
        PO.set_corr_settings(["AAA"])
    with pytest.raises(PO.FinanceError):
        PO.set_corr_settings(adjust="weird")
    with pytest.raises(PO.FinanceError):
        PO.set_corr_settings([f"T{i}" for i in range(PO.MAX_TRACK + 1)])
    with pytest.raises(PO.FinanceError):
        PO.corr_view("daily", "60", "weird")


def test_migration_keeps_old_baseline_rows(fake):
    from app.core.db import get_conn
    c = get_conn()
    c.executescript("""
        DROP TABLE IF EXISTS portfolio_corr_baseline;
        CREATE TABLE portfolio_corr_baseline (snap_id INTEGER NOT NULL, a TEXT NOT NULL, b TEXT NOT NULL, rho REAL, rho_manual REAL,
            memo TEXT, updated_at TEXT, PRIMARY KEY (snap_id, a, b));
        CREATE TABLE IF NOT EXISTS portfolio_corr_baseline_snap (id INTEGER PRIMARY KEY AUTOINCREMENT, symbols TEXT NOT NULL,
            window INTEGER NOT NULL, end TEXT, reason TEXT, by_who TEXT, created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')));
        INSERT INTO portfolio_corr_baseline_snap (symbols, window, end, reason, by_who) VALUES ('["AAA","BBB"]', 252, '2026-01-01', 'old', 'byeong');
        INSERT INTO portfolio_corr_baseline VALUES (1, 'AAA', 'BBB', 0.4, -0.2, '옛 메모', NULL);
    """)
    c.commit()
    c.close()
    b = PO.active_baseline()
    p = b["pairs"]["AAA|BBB"]
    assert p["rho"] == 0.4 and p["rho_manual"] == -0.2 and p["memo"] == "옛 메모" and p["eff"] == -0.2
    assert p["rho_beta"] is None and PO.active_baseline("beta")["pairs"]["AAA|BBB"]["eff"] is None
    # 일일 기록이 돌면 빈 지수 보정 전제만 채움 (원래 값·손 보정은 그대로)
    PO.set_corr_settings(["AAA", "BBB"])
    PO.run_daily()
    p = PO.active_baseline("beta")["pairs"]["AAA|BBB"]
    assert p["rho_beta"] is not None and p["rho"] == 0.4 and p["rho_manual"] == -0.2


def test_api_track_routes(fake):
    from fastapi.testclient import TestClient
    from app.main import app
    c = TestClient(app)
    t = c.get("/api/finance/popt/corr/track").json()
    assert t["adjust"] == "beta" and not t["custom"] and "decided" in t["presets"]
    r = c.put("/api/finance/popt/corr/track", json={"symbols": ["AAA", "BBB", "CCC"], "adjust": "raw", "refresh": False}).json()
    assert r["custom"] and r["adjust"] == "raw" and r["refresh"] is None
    assert c.put("/api/finance/popt/corr/track", json={"symbols": ["AAA"], "refresh": False}).status_code == 400
    assert c.put("/api/finance/popt/corr/track", json={"adjust": "x"}).status_code == 422
    PO.run_daily()
    v = c.get("/api/finance/popt/corr?view=daily&window=60&adjust=beta").json()
    assert v["adjust"] == "beta" and v["symbols"] == ["AAA", "BBB", "CCC"]
    assert c.post("/api/finance/popt/corr/baseline").json()["ok"]
    p = c.put("/api/finance/popt/corr/baseline/AAA/BBB", json={"rho": 0.1, "adjust": "beta"}).json()
    assert p["rho_manual_beta"] == 0.1
    s = c.get("/api/finance/popt/corr/pair/AAA/BBB?window=60&adjust=beta").json()
    assert s["adjust"] == "beta" and s["series"]


def test_ui_matrix_above_signals():
    from pathlib import Path
    js = (Path(__file__).resolve().parents[1] / "app" / "static" / "fin_popt.js").read_text(encoding="utf-8")
    assert js.index('id="pq-mat"') < js.index('id="pq-alerts"')          # 행렬 위, 비중 조절 신호 아래
    assert js.index('id="pq-mat"') < js.index("비중 조절 검토 신호")
    for s in ("/popt/corr/track", "지수 보정", 'id="pq-adj"', "data-preset", "매수 결정 종목만", "후보 전체(기본)"):
        assert s in js, s
    code = "\n".join(ln for ln in js.splitlines() if not ln.strip().startswith("//"))
    assert code.count("{") == code.count("}") and code.count("(") == code.count(")") and code.count("`") % 2 == 0
