"""v59 Step 4 — 근거 파이프라인 MCP 도구 4개를 함수로 직접 불러 본다.
임시 DB · 가짜 Gemini 응답 · 가짜 피드로만 (네트워크·유료 API 없음)."""
import asyncio
import json
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from app import mcp_server as M
from app.core import google_spend as GS
from app.modules.evidence import ib_collect as IB
from app.modules.evidence import store as E
from app.modules.youtube import store as S

NEW_TOOLS = {"get_pipeline_health", "get_evidence_by_ticker", "ingest_ib_inbox", "retry_failed_jobs"}
SNAPSHOT = Path(__file__).with_name("mcp_tools_snapshot.json")   # Step 4 이전 도구 이름 → 인자 이름

REPORT = {"doc_type": "ib_report", "source_name": "Goldman Sachs", "published": "2026-11-28",
          "cards": [{"claim": "엔비디아 목표가를 250달러로 제시", "tickers": ["NVDA"], "metrics": {"목표가": "$250"},
                     "stance": "bull", "confidence": 0.8, "excerpt": "PT $250"}]}


@pytest.fixture(autouse=True)
def setup(monkeypatch, tmp_path):
    monkeypatch.setattr(GS, "_READY", False)
    monkeypatch.setattr(IB, "INBOX_DIR", tmp_path / "inbox" / "ib_reports")
    monkeypatch.setenv("ORCHESTRA_IB_QUOTE_LLM", "0")
    monkeypatch.setenv("IB_INBOX_LANES", "free")        # 무료 키(가짜)만 — 돈 드는 통로는 이 테스트에서 안 씀
    monkeypatch.delenv("ENABLE_VERTEX", raising=False)
    monkeypatch.setattr(S, "_gemini_lane", lambda *a, **k: pytest.fail("유료 키를 부르면 안 됨"))


def _tools() -> dict:
    return {t.name: t for t in asyncio.run(M.mcp.list_tools())}


def test_new_tools_registered_and_old_tools_unchanged():
    tools = _tools()
    assert NEW_TOOLS <= set(tools)
    before = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    for name, params in before.items():
        assert name in tools, f"기존 도구 {name} 가 사라짐"
        assert sorted((tools[name].input_schema or {}).get("properties", {})) == params, f"{name} 인자가 바뀜"
    # 결정·돈 쓰는 설정 변경 도구는 새로 만들지 않음 (v64 보험 레이더 · v65 에크먼 도구처럼 뒤에 더한 도구는 허용 목록으로)
    later = {"tech_insurance_list", "tech_insurance_scan", "add_tech_insurance_product", "set_tech_insurance_overview",
             "set_tech_insurance_anatomy", "query_ackman_corpus", "run_ackman_analysis",
             "add_paper_links"}   # v77: 기사·원문 링크를 아침 신문 재료로 (돈 안 쓰는 무료 정리)
    extra = set(tools) - set(before)
    assert extra - later == NEW_TOOLS
    assert not [n for n in extra if "decision" in n or "spend" in n.replace("google_spend_status", "") or n.startswith("set_budget")]


def test_get_pipeline_health_summary_and_detail():
    for i in range(7):
        E.log_health("ib.public", "error", f"피드 {i} 503")
    E.log_health("youtube.waterfall", "info", "ok")
    E.enqueue_retry("ib.public", {"name": "x"}, error="503")
    E.add_card("데이터센터 매출 40% 성장", "manual", tickers=["NVDA"])
    out = M.get_pipeline_health()
    assert out["sources"]["ib.public"]["error"] == 7 and out["sources"]["youtube.waterfall"]["ok"] == 1
    assert len(out["recent_errors"]) == 5                      # 요약은 5건까지
    assert out["retry"] == {"pending": 1}
    assert out["cards"]["total"] == 1 and "by_stance" not in out["cards"]
    assert out["ib"]["inbox_waiting"] == []
    full = M.get_pipeline_health(hours=48, detail=True)
    assert len(full["recent_errors"]) == 7 and "by_stance" in full["cards"]
    # _compact_convert 로 한 덩어리 JSON (null 없음)
    text = M._compact_convert(out)[0].text
    assert "null" not in text and "\n" not in text


def test_get_evidence_by_ticker_summary_limit_detail():
    long_claim = "엔비디아 " + "가" * 300
    E.add_card(long_claim, "ib_report", tickers=["nvda"], source_name="GS", stance="bull", confidence=0.8,
               metrics={"목표가": 250}, raw_excerpt="PT $250")
    E.add_card("테슬라 의견 하향", "news_quote", tickers=["TSLA", "NVDA"], source_name="JPM", stance="bear")
    E.add_card("관계없는 카드", "manual", tickers=["AAPL"])
    out = M.get_evidence_by_ticker("nvda")
    assert out["ticker"] == "NVDA" and out["count"] == 2
    assert out["stance"] == {"bull": 1, "bear": 1}
    c = next(x for x in out["cards"] if x["type"] == "ib_report")
    assert len(c["claim"]) <= 201 and "metrics" not in c and "raw_excerpt" not in c
    assert M.get_evidence_by_ticker("NVDA", limit=1)["count"] == 1
    d = M.get_evidence_by_ticker("NVDA", detail=True)
    full = next(x for x in d["cards"] if x["source_type"] == "ib_report")
    assert full["metrics"] == {"목표가": 250} and full["raw_excerpt"] == "PT $250"
    assert M.get_evidence_by_ticker("MSFT")["count"] == 0


def test_get_evidence_by_ticker_failure_logs_health(monkeypatch):
    monkeypatch.setattr(E, "cards_by_ticker", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("DB 고장")))
    with pytest.raises(M.ToolError):
        M.get_evidence_by_ticker("NVDA")
    assert E.pipeline_health()["sources"]["mcp.get_evidence_by_ticker"]["error"] == 1


def test_ingest_ib_inbox(monkeypatch):
    assert M.ingest_ib_inbox()["files"] == 0                   # 빈 inbox
    calls = []

    def g(parts, **kw):
        calls.append(parts[0]["inline_data"]["mime_type"])
        if parts[0]["inline_data"]["mime_type"] == "image/png":
            raise S.YtError("Gemini 한도")
        return REPORT, {"model": "fake"}
    monkeypatch.setattr(S, "gemini", g)
    inbox = IB.INBOX_DIR
    (inbox / "gs.pdf").write_bytes(b"%PDF fake")
    (inbox / "bad.png").write_bytes(b"\x89PNG fake")
    out = M.ingest_ib_inbox()
    assert out["files"] == 2 and out["cards_made"] == 1
    assert [e["file"] for e in out["errors"]] == ["bad.png"]   # 하나 실패해도 다른 파일은 계속
    assert out["ok"][0]["status"] == "done" and out["ok"][0]["lane"] == "free"
    assert (inbox / "_done" / "gs.pdf").exists() and (inbox / "bad.png").exists()   # 지우지 않음
    assert M.get_evidence_by_ticker("NVDA")["count"] == 1
    # 이미 수집이 돌고 있으면 기다리지 않고 바로 알림
    IB._LOCK.acquire()
    try:
        assert M.ingest_ib_inbox()["busy"] is True
    finally:
        IB._LOCK.release()


def test_retry_failed_jobs_limit_and_backoff(monkeypatch):
    monkeypatch.setattr(S, "gemini", lambda parts, **kw: (REPORT, {}))
    inbox = IB.INBOX_DIR
    inbox.mkdir(parents=True)
    (inbox / "a.pdf").write_bytes(b"%PDF a")
    (inbox / "b.pdf").write_bytes(b"%PDF b")
    past = datetime.now() - timedelta(minutes=1)
    E.enqueue_retry(IB.SRC_INBOX, {"kind": "file", "name": "a.pdf"}, error="한도", next_at=past)
    E.enqueue_retry(IB.SRC_INBOX, {"kind": "file", "name": "b.pdf"}, error="한도", next_at=past)
    E.enqueue_retry(IB.SRC_PUBLIC, {"name": "없는 피드"}, error="503", next_at=past)
    E.enqueue_retry(IB.SRC_INBOX, {"kind": "file", "name": "later.pdf"}, next_at=datetime.now() + timedelta(hours=1))

    out = M.retry_failed_jobs(limit=1)                         # limit 만큼만
    assert out["done"] + out["failed"] == 1 and out["still_due"] == 2
    out = M.retry_failed_jobs()
    assert out["done"] == 2 and out["failed"] == 0 and out["still_due"] == 0
    # 설정에서 빠진 피드는 실패 → 백오프로 미룸 (차례가 아닌 later.pdf 는 그대로 pending)
    assert out["queue"]["done"] == 2 and out["queue"]["pending"] == 2
    assert (inbox / "_done" / "a.pdf").exists() and (inbox / "_done" / "b.pdf").exists()
    IB._LOCK.acquire()
    try:
        assert M.retry_failed_jobs()["busy"] is True
    finally:
        IB._LOCK.release()


def test_gemini_settings_example_has_no_secrets():
    root = Path(__file__).resolve().parents[1]
    raw = (root / "docs" / "gemini_settings.example.json").read_text(encoding="utf-8")
    cfg = json.loads(raw)
    srv = cfg["mcpServers"]["orchestra-memory"]
    assert srv["command"].replace("\\", "/").endswith(".venv/Scripts/python.exe")
    assert any(a.replace("\\", "/").endswith("app/mcp_server.py") for a in srv["args"])
    assert "env" not in srv or not srv["env"]
    low = raw.lower()
    for bad in ("api_key", "apikey", "token", "secret", "password", "aiza", "sk-", "bearer"):
        assert bad not in low, bad
