"""v77 — 넣은 기사·원문 링크(links.drop) → 읽기 → 정리(원문 대조) → 근거 카드 → 아침 신문 '넣은 자료' 구획.
네트워크·유료 API 없이 가짜 fetch · 가짜 LLM · 임시 DB · 임시 inbox 로만 돈다."""
import json
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

import pytest

from app.core import db
from app.modules.evidence import link_drop as LD
from app.modules.evidence import store as E

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

NOW = datetime(2026, 12, 11, 3, 0)

ARTICLE = {
    "url": "https://news.example.com/fed",
    "title": "Fed's Waller says rate cut likely in January",
    "site": "Example News",
    "published": "2026-12-10T22:00:00Z",
    "description": "Fed Governor Waller backs a January cut.",
    "text": ("Federal Reserve Governor Christopher Waller said on Wednesday that a 25 basis point cut in January is likely. "
             "\"Inflation is moving back toward 2% and the labor market is cooling,\" Waller said. "
             "Nvidia shares rose 3.5% after the remarks while Treasury yields fell to 4.05%. " * 3),
    "chars": 900,
}


def fake_llm(system, user):
    return ({"title_ko": "월러 '1월 금리 인하 가능성 높다'", "summary": "연준 월러 이사가 1월 0.25%p 인하 가능성이 높다고 말했다. 엔비디아가 3.5% 올랐다.",
             "stance": "bull", "tickers": ["NVDA", "bad ticker!"],
             "points": [
                 {"claim": "월러 이사는 1월 25bp 인하 가능성이 높다고 말했다", "tickers": [], "stance": "bull", "speaker": "Christopher Waller",
                  "quote": "Inflation is moving back toward 2% and the labor market is cooling"},
                 {"claim": "엔비디아 주가가 3.5% 올랐다", "tickers": ["NVDA"], "stance": "bull", "quote": "made up quote not in text"},
                 {"claim": "국채 금리가 3.80% 로 떨어졌다", "tickers": [], "stance": "neutral"},   # 원문에 없는 숫자 → 버림
             ]}, "ai:test/fake")


@pytest.fixture(autouse=True)
def setup(monkeypatch, tmp_path):
    monkeypatch.setattr(LD, "INBOX_DIR", tmp_path / "inbox" / "paper_links")
    monkeypatch.setattr(LD, "_clock", lambda: NOW)
    monkeypatch.setattr(LD, "_READY", set())
    monkeypatch.setattr(LD, "_fetch", lambda url: {**ARTICLE, "url": url})
    monkeypatch.setattr(LD, "_ask", fake_llm)
    monkeypatch.delenv("LINK_DROP", raising=False)
    monkeypatch.delenv("LINK_DROP_MAX", raising=False)


def test_submit_extracts_normalizes_and_dedups():
    r = LD.submit(text="밤새 찾은 것: https://news.example.com/fed?utm_source=x&id=7#top, 그리고 https://news.example.com/fed?id=7 . 이건 주소 아님 www",
                  note="연준 발언", by="muse")
    assert [x["url"] for x in r["added"]] == ["https://news.example.com/fed?id=7"]
    r2 = LD.submit(["https://NEWS.example.com/fed?id=7&fbclid=abc", "not a url"], via="mcp")
    assert r2["added"] == [] and r2["duplicate"][0]["status"] == "queued" and r2["bad"] == ["not a url"]


def test_process_makes_verified_cards_and_paper_section():
    LD.submit("https://news.example.com/fed", note="연준 발언 — 신문 1면 감", by="muse")
    res = LD.run()
    assert res["processed"] == 1 and res["ok"] == 1
    drop = LD.list_drops(full=True)[0]
    assert drop["status"] == "done" and drop["title_ko"].startswith("월러")
    claims = [p["claim"] for p in drop["points"]]
    assert "국채 금리가 3.80% 로 떨어졌다" not in claims            # 원문에 없는 숫자 → 버림
    assert len(claims) == 2
    nv = next(p for p in drop["points"] if "엔비디아" in p["claim"])
    assert nv["quote"] == ""                                          # 원문에 없는 인용 → 지움
    w = next(p for p in drop["points"] if "월러" in p["claim"])
    assert w["quote"].startswith("Inflation is moving")
    cards = E.recent_cards(source_type="link_drop")
    assert len(cards) == 3                                            # 요약 1 + 주장 2
    assert all(c["source_url_or_path"] == "https://news.example.com/fed" for c in cards)
    summary = next(c for c in cards if c["metrics"]["kind"] == "summary")
    assert summary["ticker_list"] == ["NVDA"] and summary["stance"] == "bull"
    # 신문 재료
    items = LD.paper_items("2026-12-10 11:00:00", "2026-12-11 11:00:00")
    assert len(items) == 1 and items[0]["id"].startswith("link:")
    lines = LD.brief_lines(items)
    assert lines[0].startswith("\n[넣은 자료") and any("Example News" in ln for ln in lines) and any("넣은 사람 메모" in ln for ln in lines)
    # 다시 돌려도 처리할 것 없음 · 같은 주소 다시 넣어도 중복
    assert LD.run()["processed"] == 0
    assert LD.submit("https://news.example.com/fed")["duplicate"][0]["status"] == "done"


def test_fetch_fail_uses_note_or_retries_then_fails(monkeypatch):
    def boom(url):
        raise RuntimeError("paywall")
    monkeypatch.setattr(LD, "_fetch", boom)
    LD.submit("https://paywalled.example.com/a", note="짧은 메모")                      # 메모가 짧음 → 실패, 다시 차례
    LD.submit("https://paywalled.example.com/b", note="골드만삭스가 S&P 500 연말 목표치를 7,600 으로 올렸다는 보도 — 에이전트 요약입니다.")
    r = LD.run()
    assert r["processed"] == 2 and r["ok"] == 1
    a = next(x for x in LD.list_drops() if x["url"].endswith("/a"))
    b = next(x for x in LD.list_drops(full=True) if x["url"].endswith("/b"))
    assert a["status"] == "queued" and a["attempts"] == 1 and "paywall" in a["error"]
    assert b["status"] == "done" and b["memo_only"]
    for _ in range(LD.MAX_ATTEMPTS):
        LD.run()
    a = next(x for x in LD.list_drops() if x["url"].endswith("/a"))
    assert a["status"] == "failed" and a["attempts"] == LD.MAX_ATTEMPTS
    h = E.pipeline_health(hours=24 * 365)
    assert "links.drop" in json.dumps(h, ensure_ascii=False)
    assert LD.retry(a["id"])["ok"] and LD.list_drops(status="queued")[0]["attempts"] == 0


def test_llm_failure_falls_back_to_rule(monkeypatch):
    def bad(system, user):
        raise RuntimeError("no free model")
    monkeypatch.setattr(LD, "_ask", bad)
    LD.submit("https://news.example.com/x")
    assert LD.run()["ok"] == 1
    d = LD.list_drops(full=True)[0]
    assert d["model"] == "rule" and "Waller" in d["summary"]
    assert len(E.recent_cards(source_type="link_drop")) == 1


def test_inbox_files_moved_to_done():
    LD.INBOX_DIR.mkdir(parents=True)
    (LD.INBOX_DIR / "night.txt").write_text("엔비디아 관련\nhttps://news.example.com/n1\nhttps://news.example.com/n2\n", encoding="utf-8")
    (LD.INBOX_DIR / "more.json").write_text(json.dumps([{"url": "https://news.example.com/n3", "note": "메모"}]), encoding="utf-8")
    (LD.INBOX_DIR / "skip.pdf").write_bytes(b"%PDF")
    r = LD.run()
    assert r["inbox"]["files"] == 2 and r["inbox"]["added"] == 3 and r["ok"] == 3
    assert (LD.INBOX_DIR / "_done" / "night.txt").exists() and (LD.INBOX_DIR / "skip.pdf").exists()
    n1 = next(x for x in LD.list_drops(full=True) if x["url"].endswith("/n1"))
    assert n1["note"] == "엔비디아 관련" and n1["by"] == "muse"


def test_disabled_switch(monkeypatch):
    monkeypatch.setenv("LINK_DROP", "0")
    LD.submit("https://news.example.com/off")
    assert LD.run() == {"skip": "LINK_DROP=0"}


def test_old_cards_table_migrates_to_accept_link_drop(tmp_path, monkeypatch):
    """옛 CHECK(link_drop 없음) 표에 카드가 있어도 처음 열 때 그대로 옮기고 새 종류를 받는다."""
    path = tmp_path / "old.db"
    monkeypatch.setattr(db, "DB_PATH", path)
    monkeypatch.setattr(E, "_READY", set())
    old_types = tuple(t for t in E.SOURCE_TYPES if t != "link_drop")
    monkeypatch.setattr(E, "SOURCE_TYPES", old_types)
    E.add_card("옛 카드", "manual")
    monkeypatch.setattr(E, "SOURCE_TYPES", old_types + ("link_drop",))
    monkeypatch.setattr(E, "_READY", set())
    assert E.add_card("새 카드", "link_drop")["created"]
    assert {c["claim"] for c in E.recent_cards()} == {"옛 카드", "새 카드"}


def test_paper_brief_includes_links_section():
    from app.modules.finance import paper, paper_desk
    LD.submit("https://news.example.com/fed")
    LD.run()
    data = {"links": LD.paper_items("2026-12-10 11:00:00", "2026-12-11 11:00:00")}
    lines = paper_desk.brief_lines(data)
    assert any(ln.startswith("\n[넣은 자료") for ln in lines)
    for part in paper.PARTS:
        assert "넣은 자료" in paper.BRIEF_CAPS[part]
    trimmed = paper._trim("\n".join(lines).lstrip("\n"), "front")
    assert "월러" in trimmed


def test_api_and_telegram(monkeypatch):
    from fastapi.testclient import TestClient
    from app.main import app
    monkeypatch.setattr(LD, "run_background", lambda limit=None: False)
    c = TestClient(app)
    r = c.post("/api/evidence/links", json={"urls": ["https://news.example.com/api1"], "note": "n"})
    assert r.status_code == 200 and len(r.json()["added"]) == 1
    assert c.post("/api/evidence/links", json={"text": "주소 없음"}).status_code == 400
    j = c.get("/api/evidence/links").json()
    assert j["counts"]["queued"] == 1 and j["links"][0]["url"].endswith("/api1")
    assert c.get("/api/evidence/links?status=zzz").status_code == 400
    import supervisor_ops as OPS
    said = []
    out = OPS.link_add("https://news.example.com/tg1 반도체 정리 부탁", said.append)
    assert "링크 1개 받음" in out and said
    d = next(x for x in LD.list_drops(full=True) if x["url"].endswith("/tg1"))
    assert d["status"] == "done" and d["note"] == "반도체 정리 부탁" and d["by"] == "byeong"
    assert "넣은 링크" in OPS.link_list()
    assert "주소를 함께" in OPS.link_add("")


def test_paper_time_default_11():
    from app.modules.finance import paper_desk
    import os
    if os.environ.get("MORNING_PAPER_TIME"):
        pytest.skip("MORNING_PAPER_TIME 이 환경에 있음")
    assert paper_desk.paper_time() == (11, 0)
