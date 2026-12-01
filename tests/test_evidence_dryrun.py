"""v59 Step 5 — 통합 Dry-run (모든 근거 수집기를 가짜 소스로 · 한 소스를 고장 내도 끝까지) · 종목 근거 연동 API.
네트워크·유료 API 없이 임시 DB 로만 돈다 (scripts/evidence_dryrun.py 가 socket·Vertex·Gemini 호출을 막아 둠)."""
import importlib.util
from pathlib import Path

import pytest

from app.core import google_spend as GS
from app.modules.evidence import store as E

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("evidence_dryrun", ROOT / "scripts" / "evidence_dryrun.py")
DR = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(DR)


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    monkeypatch.setattr(GS, "_READY", False)
    monkeypatch.delenv("ENABLE_VERTEX", raising=False)


@pytest.mark.parametrize("fail", ["ib.public", "ib.quote", "ib.inbox", "youtube.evidence", "branch", "none"])
def test_dryrun_one_source_failure_does_not_stop_pipeline(tmp_path, fail):
    rep = DR.run(tmp_path, fail)
    bad = [c for c in rep["checks"] if not c["ok"]]
    assert rep["ok"], bad
    if fail != "none":
        src = "ib.public" if fail == "branch" else fail
        assert rep["health"][src]["error"] >= 1
    # 고장 낸 소스 말고는 카드를 만들었음
    assert rep["cards"]["total"] > 0


def test_dryrun_failed_jobs_go_to_retry_queue(tmp_path):
    DR.run(tmp_path, "ib.inbox")
    q = E.pipeline_health()["retry"]
    assert sum(q.values()) >= 1                   # 실패한 파일은 다시 돌릴 일로 남음
    assert (tmp_path / "inbox" / "ib_reports" / "report_broken.pdf").exists()        # 원본은 그대로
    assert (tmp_path / "inbox" / "ib_reports" / "_done" / "report_ok.pdf").exists()  # 성공한 것만 _done 으로


def test_dryrun_refuses_real_db(monkeypatch, tmp_path):
    from app.core import db
    monkeypatch.setattr(db, "DB_PATH", ROOT / "data" / "orchestra.db")
    with pytest.raises(RuntimeError):
        DR.run(tmp_path)


# ---------------------------------------------------------------- 종목 근거 연동

def _cards():
    E.add_card("목표가 250달러로 상향", "news_quote", tickers=["NVDA"], source_name="Morgan Stanley", stance="bull",
               source_url_or_path="https://x/1", confidence=0.6, published_at="2026-12-01")
    E.add_card("비중 축소로 하향", "news_quote", tickers=["NVDA"], source_name="JPMorgan", stance="bear",
               source_url_or_path="https://x/2", confidence=0.6)
    E.add_card("데이터센터 성장 둔화와 가속이 엇갈림", "youtube", tickers=["NVDA"], source_name="위폴", stance="mixed")
    E.add_card("다른 종목 이야기", "ib_public", tickers=["AAPL"], source_name="GS", stance="bull")


def test_evidence_for_splits_by_stance():
    _cards()
    ev = E.evidence_for("nvda")
    assert ev["ticker"] == "NVDA" and ev["total"] == 3
    assert [c["source_name"] for c in ev["long"]] == ["Morgan Stanley"]
    assert [c["source_name"] for c in ev["short"]] == ["JPMorgan"]
    assert len(ev["other"]) == 1
    assert ev["counts"] == {"bull": 1, "bear": 1, "neutral": 0, "mixed": 1}
    assert E.evidence_for("")["total"] == 0
    assert E.evidence_for("ZZZZ")["long"] == []


def test_evidence_for_never_raises(monkeypatch):
    monkeypatch.setattr(E, "cards_by_ticker", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("db 잠김")))
    ev = E.evidence_for("NVDA")
    assert ev["total"] == 0 and "error" in ev


def test_ticker_api_keeps_shape_and_adds_counts():
    from app.modules.evidence import router as R   # 서버 시작 작업(정기 수집 스레드)을 켜지 않게 함수로 직접
    _cards()
    r = R.by_ticker("nvda", since=None, limit=50)
    assert r["ticker"] == "NVDA" and len(r["cards"]) == 3          # 예전 필드 그대로
    assert r["counts"]["bull"] == 1 and r["counts"]["bear"] == 1   # 새 필드
    card = r["cards"][0]
    for k in ("source_name", "published_at", "stance", "confidence", "source_url_or_path", "claim"):
        assert k in card


def test_duel_detail_keeps_shape_and_adds_evidence(monkeypatch):
    from app.modules.finance import duel, news
    monkeypatch.setattr(news, "holdings", lambda: [{"symbol": "NVDA", "name": "엔비디아"}])
    monkeypatch.setattr(duel, "material", lambda sym, name=None, ops=None: {"counts": {"bull": 0, "bear": 0}})
    _cards()
    d = duel.detail("nvda")
    for k in ("symbol", "name", "now", "state", "note", "duel", "my_issues", "prefer", "history"):
        assert k in d                                               # 기존 응답 모양 유지
    ev = d["evidence"]
    assert len(ev["long"]) == 1 and len(ev["short"]) == 1 and len(ev["other"]) == 1
    # 근거 카드가 망가져도 대결 화면은 그대로
    monkeypatch.setattr(E, "evidence_for", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("x")))
    d2 = duel.detail("NVDA")
    assert d2["evidence"]["long"] == [] and "error" in d2["evidence"]


def test_static_files_wire_evidence():
    st = ROOT / "app" / "static"
    html = (st / "index.html").read_text(encoding="utf-8")
    assert "fin_evidence.js" in html and 'id="dz-evidence"' in html
    assert html.index("fin_evidence.js") < html.index("fin_build.js")
    assert "finEvidence" in (st / "fin_build.js").read_text(encoding="utf-8")
    assert "finEvidence" in (st / "fin_dossier.js").read_text(encoding="utf-8")
    assert "mountCamps" in (st / "fin_duel.js").read_text(encoding="utf-8")
    js = (st / "fin_evidence.js").read_text(encoding="utf-8")
    assert "/api/evidence/ticker/" in js
