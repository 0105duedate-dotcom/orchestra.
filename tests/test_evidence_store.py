"""근거 카드 · 헬스 로그 · 다시 돌릴 일 줄 테스트 (네트워크·유료 API 없음, 임시 DB)."""
from datetime import datetime, timedelta

import pytest

from app.core import db
from app.modules.evidence import store
from tests.conftest import REAL_DB


def test_uses_temp_db(temp_db):
    store.card_stats()
    assert db.DB_PATH == temp_db
    assert temp_db.exists()
    assert temp_db.resolve() != REAL_DB.resolve()


def test_add_card_and_dedup():
    a = store.add_card("엔비디아 데이터센터 매출이 두 배가 될 것", "ib_report", tickers=["nvda", "AMD"],
                       source_name="Goldman Sachs", metrics={"target_price": 250}, stance="bull",
                       source_url_or_path="https://example.com/r1", confidence=0.8)
    assert a["created"] is True
    # 공백·대소문자만 다른 같은 주장 → 새로 넣지 않고 기존 id
    b = store.add_card("엔비디아  데이터센터 매출이 두 배가 될 것 ", "ib_report", tickers=["NVDA"],
                       source_name="goldman sachs", source_url_or_path="https://example.com/r1")
    assert b == {"id": a["id"], "created": False}
    # 다른 출처면 다른 카드
    c = store.add_card("엔비디아 데이터센터 매출이 두 배가 될 것", "youtube", tickers=["NVDA"], source_name="위폴")
    assert c["created"] is True and c["id"] != a["id"]
    st = store.card_stats()
    assert st["total"] == 2
    assert st["by_source"] == {"ib_report": 1, "youtube": 1}
    card = store.recent_cards(source_type="ib_report")[0]
    assert card["ticker_list"] == ["NVDA", "AMD"]
    assert card["metrics"] == {"target_price": 250}
    assert card["stance"] == "bull" and card["confidence"] == 0.8


def test_add_card_validation():
    with pytest.raises(ValueError):
        store.add_card("  ", "youtube")
    with pytest.raises(ValueError):
        store.add_card("주장", "blog")
    with pytest.raises(ValueError):
        store.add_card("주장", "manual", stance="up")
    r = store.add_card("주장", "manual", confidence=3)
    assert store.recent_cards()[0]["confidence"] == 1.0 and r["created"]


def test_cards_by_ticker():
    store.add_card("A 주장", "news_quote", tickers=["AAPL"])
    store.add_card("B 주장", "chart", tickers=["AAPL", "MSFT"])
    store.add_card("C 주장", "manual", tickers=["MSFT"])
    aapl = store.cards_by_ticker("aapl")
    assert [c["claim"] for c in aapl] == ["B 주장", "A 주장"]
    assert len(store.cards_by_ticker("MSFT", limit=1)) == 1
    assert store.cards_by_ticker("TSLA") == []
    assert store.cards_by_ticker("AAPL", since="2999-01-01") == []
    assert len(store.cards_by_ticker("AAPL", since="2000-01-01")) == 2


def test_health_aggregate():
    store.log_health("youtube", "info", run_id="r1")
    store.log_health("youtube", "info", run_id="r1")
    store.log_health("youtube", "error", reason="Gemini 429", detail={"video": "abc"}, run_id="r1")
    store.log_health("ib_report", "discard", reason="티커 없음")
    store.log_health("ib_report", "bogus-level", reason="모르는 단계 → warn")
    h = store.pipeline_health(hours=24)
    assert h["sources"]["youtube"]["ok"] == 2
    assert h["sources"]["youtube"]["error"] == 1
    assert h["sources"]["ib_report"]["discard"] == 1
    assert h["sources"]["ib_report"]["warn"] == 1
    reasons = {e["reason"] for e in h["recent_errors"]}
    assert reasons == {"Gemini 429", "티커 없음"}


def test_log_health_never_raises(monkeypatch):
    def boom():
        raise RuntimeError("DB 잠김")
    monkeypatch.setattr(store, "_conn", boom)
    assert store.log_health("youtube", "error", reason="x") is None


def test_retry_backoff():
    t0 = datetime(2026, 12, 1, 9, 0, 0)
    rid = store.enqueue_retry("youtube", {"video_id": "abc"}, error="timeout", next_at=t0)
    assert [r["id"] for r in store.due_retries(now=t0)] == [rid]
    assert store.due_retries(now=t0 - timedelta(seconds=1)) == []
    assert store.due_retries(now=t0)[0]["job"] == {"video_id": "abc"}

    r = store.mark_retry(rid, ok=False, error="또 timeout", now=t0)
    assert r["attempts"] == 1 and r["status"] == "pending"
    assert r["next_at"] == "2026-12-01 09:01:00"  # 1분 뒤
    assert store.due_retries(now=t0 + timedelta(seconds=59)) == []
    assert len(store.due_retries(now=t0 + timedelta(seconds=60))) == 1

    r = store.mark_retry(rid, ok=False, error="또", now=t0)
    assert r["attempts"] == 2 and r["next_at"] == "2026-12-01 09:02:00"  # 2분 뒤
    r = store.mark_retry(rid, ok=False, error="또", now=t0)
    assert r["next_at"] == "2026-12-01 09:04:00"  # 4분 뒤

    r = store.mark_retry(rid, ok=True)
    assert r["status"] == "done"
    assert store.due_retries(now=t0 + timedelta(days=1)) == []
    assert store.backoff_seconds(100) == store.BACKOFF_MAX_SEC


def test_retry_dead_after_max():
    t0 = datetime(2026, 12, 1, 9, 0, 0)
    rid = store.enqueue_retry("ib_public", {"url": "https://example.com"}, next_at=t0)
    for i in range(store.MAX_ATTEMPTS):
        r = store.mark_retry(rid, ok=False, error=f"실패 {i + 1}", now=t0)
    assert r["attempts"] == store.MAX_ATTEMPTS
    assert r["status"] == "dead" and r["last_error"] == f"실패 {store.MAX_ATTEMPTS}"
    assert store.due_retries(now=t0 + timedelta(days=30)) == []
    assert store.pipeline_health()["retry"] == {"dead": 1}
    assert store.mark_retry(99999, ok=True) is None


def test_api_routes():
    from fastapi.testclient import TestClient

    from app.modules.evidence.router import router
    from fastapi import FastAPI

    app = FastAPI()
    app.include_router(router)
    store.add_card("주장", "manual", tickers=["NVDA"])
    store.log_health("manual", "info")
    c = TestClient(app)
    assert c.get("/api/evidence/ticker/nvda").json()["cards"][0]["claim"] == "주장"
    assert c.get("/api/evidence/recent").json()["stats"]["total"] == 1
    assert c.get("/api/evidence/recent?source_type=blog").status_code == 400
    assert c.get("/api/evidence/health").json()["sources"]["manual"]["ok"] == 1


def test_app_main_imports():
    import app.main as m

    paths = set(m.app.openapi()["paths"])  # include_router 된 경로까지 (app.routes 는 판마다 모양이 달라)
    assert "/api/evidence/health" in paths
    assert any(p.startswith("/api/problems") for p in paths)
    assert any(p.startswith("/api/finance") for p in paths)
