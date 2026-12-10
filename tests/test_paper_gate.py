"""v74 아침 신문 수집 완료 게이트 — PASS / 재시도 후 PASS / 최종 HOLD 시 조판 미호출 (네트워크·LLM 없음, 임시 DB)."""
import sys
from datetime import datetime, timedelta
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from app.modules.evidence import store as EV  # noqa: E402
from app.modules.finance import paper_gate as G  # noqa: E402

CFG = {"require_market_snapshot": True, "min_evidence_cards": 5, "min_chart_or_ib_cards": 1, "retry_count": 2, "retry_interval_min": 20}


@pytest.fixture(autouse=True)
def _gate_env(monkeypatch):
    for k in ("GATE_REQUIRE_MARKET_SNAPSHOT", "GATE_MIN_EVIDENCE_CARDS", "GATE_MIN_CHART_OR_IB_CARDS", "GATE_RETRY_COUNT", "GATE_RETRY_INTERVAL_MIN"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(G, "_kst", lambda: datetime.now())
    G.STATE.update(waiting=False, attempt=None, next_at=None, last=None)


def _index(monkeypatch, fresh: bool = True):
    from app.modules.finance import store
    exp = G.expected_us_session(datetime.now())
    d = exp if fresh else (datetime.fromisoformat(exp) - timedelta(days=5)).strftime("%Y-%m-%d")
    monkeypatch.setattr(store, "index_quotes", lambda spark_days=60: {"indices": [{"id": "SP500", "date": d, "close": 6000.0}]})


def _cards(n: int, source_type: str = "news_quote"):
    for i in range(n):
        EV.add_card(f"주장 {source_type} {i}", source_type, tickers=["NVDA"], source_name="test", source_url_or_path=f"u{i}")


# ---------------------------------------------------------------- 설정
def test_config_defaults_and_env(monkeypatch):
    assert G.config() == CFG
    monkeypatch.setenv("GATE_MIN_EVIDENCE_CARDS", "9")
    monkeypatch.setenv("GATE_REQUIRE_MARKET_SNAPSHOT", "false")
    monkeypatch.setenv("GATE_RETRY_INTERVAL_MIN", "x")   # 틀리면 기본값
    c = G.config()
    assert c["min_evidence_cards"] == 9 and c["require_market_snapshot"] is False and c["retry_interval_min"] == 20


def test_window_monday_72h():
    assert G.window_hours(datetime(2026, 12, 7, 11)) == 72   # 월요일
    assert G.window_hours(datetime(2026, 12, 8, 11)) == 24


def test_expected_us_session_skips_weekend_and_holiday():
    assert G.expected_us_session(datetime(2026, 12, 7, 11)) == "2026-12-04"    # 월 11시 → 금요일 장
    assert G.expected_us_session(datetime(2026, 11, 27, 11)) == "2026-11-25"   # 추수감사절(11/26) 건너뜀
    assert G.expected_us_session(datetime(2026, 12, 9, 11)) == "2026-12-08"


# ---------------------------------------------------------------- 검사
def test_check_pass(monkeypatch):
    _index(monkeypatch)
    _cards(4)
    _cards(1, "youtube")
    r = G.check_newspaper_readiness(datetime.now(), CFG)
    assert r["verdict"] == "PASS" and not r["missing"]
    by = {c["key"]: c for c in r["checks"]}
    assert by["evidence"]["count"] == 5 and by["chart_ib"]["count"] == 5


def test_check_hold_lists_reasons(monkeypatch):
    _index(monkeypatch, fresh=False)
    _cards(2, "manual")   # 장표·IB 가 아닌 카드
    r = G.check_newspaper_readiness(datetime.now(), CFG)
    assert r["verdict"] == "HOLD"
    by = {c["key"]: c for c in r["checks"]}
    assert not by["market"]["ok"] and not by["evidence"]["ok"] and not by["chart_ib"]["ok"]
    assert len(r["missing"]) == 3 and any("멈춤" in m for m in r["missing"])


def test_market_not_required(monkeypatch):
    _index(monkeypatch, fresh=False)
    _cards(5, "ib_public")
    r = G.check_newspaper_readiness(datetime.now(), {**CFG, "require_market_snapshot": False})
    assert r["verdict"] == "PASS"


def test_old_cards_outside_window_not_counted(monkeypatch):
    _index(monkeypatch)
    _cards(6, "ib_public")
    from app.core.db import get_conn
    c = get_conn()
    with c:
        c.execute("UPDATE evidence_cards SET collected_at = ?", ((datetime.now() - timedelta(hours=80)).strftime(G.TS),))
    c.close()
    r = G.check_newspaper_readiness(datetime.now(), CFG)   # 80시간 전 카드 = 24시간·72시간 창 모두 밖
    assert {c["key"]: c for c in r["checks"]}["evidence"]["count"] == 0


# ---------------------------------------------------------------- 게이트를 거친 조판
class Spy:
    def __init__(self, verdicts):
        self.verdicts = list(verdicts)
        self.builds = self.recollects = self.notifies = 0
        self.slept = []

    def check(self):
        v = self.verdicts.pop(0)
        return {"verdict": v, "day": datetime.now().strftime("%Y-%m-%d"), "at": datetime.now().strftime(G.TS),
                "checks": [{"key": "evidence", "label": "근거 카드", "ok": v == "PASS", "count": 5 if v == "PASS" else 1, "need": 5,
                            "why": None if v == "PASS" else "근거 카드 1장 < 기준 5장"}],
                "missing": [] if v == "PASS" else ["근거 카드 1장 < 기준 5장"]}

    def build(self):
        self.builds += 1
        return {"day": "x", "story": True}

    def recollect(self, res):
        self.recollects += 1
        assert res["verdict"] == "HOLD"   # 모자란 것만 다시 모음

    def notify(self, res, attempts):
        self.notifies += 1
        return "sent"

    def run(self):
        return G.run_gated(self.build, check=self.check, recollect_fn=self.recollect, sleep=self.slept.append, notify=self.notify, cfg=CFG)


def test_run_gated_pass_first_try():
    s = Spy(["PASS"])
    r = s.run()
    assert r["verdict"] == "PASS" and r["attempts"] == 1
    assert s.builds == 1 and s.recollects == 0 and s.slept == [] and s.notifies == 0
    assert G.last()["verdict"] == "PASS" and not G.held_today()


def test_run_gated_pass_after_retry():
    s = Spy(["HOLD", "HOLD", "PASS"])
    r = s.run()
    assert r["verdict"] == "PASS" and r["attempts"] == 3
    assert s.builds == 1 and s.recollects == 2 and s.slept == [20 * 60, 20 * 60] and s.notifies == 0
    assert not G.held_today()


def test_run_gated_final_hold_never_builds():
    s = Spy(["HOLD", "HOLD", "HOLD"])
    r = s.run()
    assert r["verdict"] == "HOLD" and r["attempts"] == 3 and r["notified"] == "sent"
    assert s.builds == 0                         # 조판(Neon) 절대 안 부름
    assert s.recollects == 2 and s.notifies == 1
    assert G.held_today()
    from app.core.db import get_conn
    c = get_conn()
    try:   # 날짜별 완료 표시(fin_paper 줄)도 없음
        n = c.execute("SELECT COUNT(*) FROM sqlite_master WHERE name = 'fin_paper'").fetchone()[0]
        assert not n or not c.execute("SELECT COUNT(*) FROM fin_paper").fetchone()[0]
    finally:
        c.close()


def test_paper_build_gated_uses_gate_then_skips_when_held(monkeypatch):
    from app.modules.finance import paper
    called = {"build": 0}
    monkeypatch.setattr(paper, "_today_row", lambda: False)
    monkeypatch.setattr(paper, "build", lambda force=False: called.__setitem__("build", called["build"] + 1) or {"day": "x"})
    monkeypatch.setattr(G, "check_newspaper_readiness", lambda now=None, cfg=None: {"verdict": "HOLD", "day": datetime.now().strftime("%Y-%m-%d"),
                                                                                    "checks": [], "missing": ["근거 부족"]})
    orig = G.run_gated
    monkeypatch.setattr(G, "run_gated", lambda build, via="auto": orig(build, via=via, check=G.check_newspaper_readiness,
                                                                      recollect_fn=lambda res: {}, sleep=lambda s: None,
                                                                      notify=lambda res, n: None, cfg=CFG))
    r = paper.build_gated()
    assert r["verdict"] == "HOLD" and r["attempts"] == 3 and called["build"] == 0
    assert paper._gate_blocks()                  # 오늘 최종 보류 → 자동 신문이 다시 시작하지 않음


def test_build_gated_existing_row_skips_gate(monkeypatch):
    from app.modules.finance import paper
    monkeypatch.setattr(paper, "_today_row", lambda: True)
    monkeypatch.setattr(paper, "build", lambda force=False: {"day": "today", "story": True})
    monkeypatch.setattr(G, "run_gated", lambda *a, **k: pytest.fail("이미 낸 호는 게이트를 다시 보지 않음"))
    assert paper.build_gated() == {"day": "today", "story": True}


# ---------------------------------------------------------------- 알림 · 텔레그램
def test_hold_text_and_notify(monkeypatch):
    from app.modules.cloud import delivery
    sent = []
    monkeypatch.setattr(delivery, "_token", lambda: "TOKEN")
    monkeypatch.setattr(delivery, "_chat", lambda: "1")
    monkeypatch.setattr(delivery, "_tg", lambda method, data, files=None: sent.append(data["text"]) or {"ok": True})
    res = {"day": "2026-12-10", "checks": [{"label": "근거 카드", "ok": False, "count": 2, "have": 2, "need": 5},
                                          {"label": "장표·IB 자료", "ok": True, "count": 3, "have": 3, "need": 1, "by_source": {"youtube": 3}}],
           "missing": ["근거 카드 2장 < 기준 5장"]}
    assert G.notify_hold(res, 3) == "sent"
    t = sent[0]
    assert t.startswith("[2026-12-10 조간신문 발행 보류]")
    assert "❌ 미충족 근거 카드: 확보 2 / 기준 5" in t and "✅ 충족 장표·IB 자료" in t and "근거 카드 2장 < 기준 5장" in t
    assert "TOKEN" not in t


def test_notify_without_telegram_is_quiet(monkeypatch):
    from app.modules.cloud import delivery
    monkeypatch.setattr(delivery, "_token", lambda: "")
    assert G.notify_hold({"day": "d", "checks": [], "missing": []}, 1) is None


def test_supervisor_news_force_and_gate(monkeypatch):
    import supervisor_ops as OPS
    assert OPS.news_force("--force") and OPS.news_force("-f") and not OPS.news_force("") and not OPS.news_force("오늘")
    hold = {"verdict": "HOLD", "day": "2026-12-10", "at": "2026-12-10 11:00:00",
            "checks": [{"key": "evidence", "label": "근거 카드", "ok": False, "count": 1, "need": 5}], "missing": ["근거 카드 1장 < 기준 5장"]}
    monkeypatch.setattr(G, "check_newspaper_readiness", lambda now=None, cfg=None: dict(hold))
    ok, msg = OPS.gate_check(False)
    assert not ok and "[2026-12-10 조간신문 발행 보류]" in msg
    line = OPS.health_report() if False else G.status_line()
    assert "HOLD" in line and "근거 카드 1장" in line
    ok, msg = OPS.gate_check(True)
    assert ok and "--force" in msg
    assert G.last()["verdict"] == "FORCE"


def test_run_news_hold_does_not_call_paper(monkeypatch):
    import supervisor_ops as OPS
    calls = []

    def http(method, path, timeout=30, **params):
        calls.append(path)
        if path == "/api/evidence/ib/run":
            return 200, {"started": True}
        if path == "/api/evidence/ib/status":
            return 200, {"running": False}
        return 200, {}
    monkeypatch.setattr(OPS, "http", http)
    monkeypatch.setattr(OPS, "server_up", lambda: True)
    monkeypatch.setattr(OPS, "gate_check", lambda force=False: (force, "보류"))
    assert OPS.run_news(lambda s: None) == "보류"
    assert "/api/finance/paper/run" not in calls     # HOLD 면 조판 요청 자체를 안 보냄


def test_health_report_has_gate_line(monkeypatch):
    import supervisor_ops as OPS
    monkeypatch.setattr(OPS, "spend_line", lambda: "💵 (테스트)")   # google_spend._READY 는 프로세스 전역이라 임시 DB 에서 건드리지 않음
    G.record({"verdict": "PASS", "day": "2026-12-10", "at": "2026-12-10 11:00:00",
              "checks": [{"label": "근거 카드", "ok": True, "count": 7}], "missing": []}, 0, final=True, via="auto")
    assert "🚦 신문 게이트" in OPS.health_report() and "PASS" in OPS.health_report()
