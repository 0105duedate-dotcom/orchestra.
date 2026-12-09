"""v59 Step 3 — 글로벌 IB 리서치(공개 피드) · 비공개 IB 인용 레이더 · inbox 판독.
네트워크·유료 API 없이 가짜 RSS · 가짜 Gemini 응답과 임시 DB 로만 돈다."""
import json

import pytest

from app.core import google_spend as GS
from app.modules.evidence import ib_collect as IB
from app.modules.evidence import store as E
from app.modules.youtube import store as S

RSS = b"""<?xml version="1.0"?><rss version="2.0"><channel><title>t</title>
<item><title>Goldman Sachs: AI capex cycle still has room to run</title><link>https://www.goldmansachs.com/insights/ai-capex</link>
<description>We expect hyperscaler spending to keep growing in 2027. Nvidia (NVDA) remains the main beneficiary.</description>
<pubDate>Tue, 01 Dec 2026 03:00:00 GMT</pubDate></item>
<item><title>Why the dollar may weaken next year</title><link>https://www.goldmansachs.com/insights/dollar</link>
<pubDate>Mon, 30 Nov 2026 12:00:00 GMT</pubDate></item>
</channel></rss>"""

ATOM = b"""<?xml version="1.0" encoding="utf-8"?><feed xmlns="http://www.w3.org/2005/Atom"><title>BII</title>
<entry><title>Weekly commentary: staying overweight US equities</title><link href="https://www.blackrock.com/wc/1"/>
<updated>2026-11-30T08:00:00Z</updated><summary>We stay overweight US stocks on the AI theme.</summary></entry></feed>"""

NEWS = b"""<?xml version="1.0"?><rss version="2.0"><channel>
<item><title>Morgan Stanley raises Nvidia (NVDA) price target to $250 from $220 - Investing.com</title>
<link>https://news.example/1</link><source url="https://investing.com">Investing.com</source><pubDate>Tue, 01 Dec 2026 01:00:00 GMT</pubDate></item>
<item><title>JPMorgan downgrades Tesla to underweight, sees downside - Reuters</title>
<link>https://news.example/2</link><source url="https://reuters.com">Reuters</source><pubDate>Tue, 01 Dec 2026 02:00:00 GMT</pubDate></item>
<item><title>Stocks rally as inflation cools - CNBC</title>
<link>https://news.example/3</link><source url="https://cnbc.com">CNBC</source><pubDate>Tue, 01 Dec 2026 02:30:00 GMT</pubDate></item>
</channel></rss>"""

GEMINI_REPORT = {"doc_type": "ib_report", "source_name": "Goldman Sachs", "published": "2026-11-28",
                 "cards": [{"claim": "엔비디아 목표가를 250달러로 제시", "tickers": ["nvda"], "metrics": {"목표가": "$250"},
                            "stance": "bull", "confidence": 0.8, "excerpt": "PT $250"},
                           {"claim": "데이터센터 매출이 2027년 40% 늘 것", "tickers": ["NVDA"], "metrics": {"성장률": "40%"},
                            "stance": "bull", "confidence": 0.7, "excerpt": "DC revenue +40%"}]}
GEMINI_CHART = {"doc_type": "chart", "source_name": "Morgan Stanley", "published": "",
                "cards": [{"claim": "S&P 500 이익 수정 비율이 반등", "tickers": [], "metrics": {"수정 비율": "0.6"},
                           "stance": "bull", "confidence": 0.6, "excerpt": ""}]}


@pytest.fixture(autouse=True)
def setup(monkeypatch, tmp_path):
    monkeypatch.setattr(GS, "_READY", False)
    monkeypatch.setattr(IB, "INBOX_DIR", tmp_path / "inbox" / "ib_reports")
    # v70 신선도 게이트 — 가짜 기사 날짜(2026-11-30~12-01)에 맞춘 시계 (화요일)
    from datetime import datetime
    monkeypatch.setattr(IB, "_clock", lambda: datetime(2026, 12, 1, 18, 0))
    monkeypatch.setenv("ORCHESTRA_IB_QUOTE_LLM", "0")
    monkeypatch.delenv("IB_INBOX_LANES", raising=False)
    monkeypatch.delenv("ENABLE_VERTEX", raising=False)
    for k in ("YT_PAID_MONTH_USD", "YT_PAID_DAY_USD", "VERTEX_BUDGET_USD", "VERTEX_DAY_USD", "VERTEX_UNTIL"):
        monkeypatch.delenv(k, raising=False)


def fake_fetch(table):
    def f(url):
        for k, v in table.items():
            if k in url:
                if isinstance(v, Exception):
                    raise v
                return v
        raise AssertionError(f"모르는 주소 {url}")
    return f


# ---------------------------------------------------------------- 공개 피드

def test_public_feed_rss_and_atom_make_cards(monkeypatch):
    monkeypatch.setattr(IB, "_fetch", fake_fetch({"gs.rss": RSS, "bii.atom": ATOM}))
    feeds = [{"name": "Goldman Sachs Insights", "kind": "rss", "url": "https://x/gs.rss"},
             {"name": "BlackRock Weekly Commentary", "kind": "rss", "url": "https://x/bii.atom"}]
    out = IB.run_public(feeds)
    assert not out["errors"]
    assert [r["made"] for r in out["ok"]] == [2, 1]
    cards = E.recent_cards(source_type="ib_public")
    assert len(cards) == 3
    nv = [c for c in cards if "AI capex" in c["claim"]][0]
    assert nv["ticker_list"] == ["NVDA"]
    assert nv["source_name"] == "Goldman Sachs Insights"
    assert nv["published_at"] == "2026-12-01 12:00"      # 한국 시각
    bii = [c for c in cards if "overweight" in c["claim"]][0]
    assert bii["stance"] == "bull"
    # 다시 돌려도 카드가 늘지 않음 (중복 방지)
    again = IB.run_public(feeds)
    assert [r["made"] for r in again["ok"]] == [0, 0]
    assert len(E.recent_cards(source_type="ib_public")) == 3


def test_google_news_kind_uses_query(monkeypatch):
    seen = []

    def f(url):
        seen.append(url)
        return RSS
    monkeypatch.setattr(IB, "_fetch", f)
    IB.run_public([{"name": "GS", "kind": "google_news", "q": "site:goldmansachs.com/insights"}])
    assert seen and seen[0].startswith("https://news.google.com/rss/search?q=site%3Agoldmansachs.com")


def test_one_feed_failure_does_not_stop_others(monkeypatch):
    monkeypatch.setattr(IB, "_fetch", fake_fetch({"broken": RuntimeError("503 서버 오류"), "bad.xml": b"<html>not rss",
                                                  "gs.rss": RSS}))
    feeds = [{"name": "Broken", "kind": "rss", "url": "https://x/broken"},
             {"name": "BadXML", "kind": "rss", "url": "https://x/bad.xml"},
             {"name": "Goldman Sachs Insights", "kind": "rss", "url": "https://x/gs.rss"},
             {"name": "Weird", "kind": "nope", "url": "https://x/gs.rss"}]
    out = IB.run_public(feeds)
    assert [e["feed"] for e in out["errors"]] == ["Broken", "BadXML", "Weird"]
    assert out["ok"][0]["made"] == 2
    h = E.pipeline_health()
    assert h["sources"][IB.SRC_PUBLIC]["error"] == 3
    assert h["sources"][IB.SRC_PUBLIC]["ok"] == 1
    due = E.due_retries(now="2999-01-01 00:00:00", source=IB.SRC_PUBLIC)
    assert sorted(r["job"]["name"] for r in due) == ["BadXML", "Broken", "Weird"]
    # 같은 실패가 또 나도 retry_queue 에 겹쳐 넣지 않음
    IB.run_public(feeds)
    assert len(E.due_retries(now="2999-01-01 00:00:00", source=IB.SRC_PUBLIC)) == 3


def test_run_all_isolates_whole_branches(monkeypatch, tmp_path):
    monkeypatch.setattr(IB, "run_public", lambda **kw: (_ for _ in ()).throw(RuntimeError("공개 피드 통째로 고장")))
    monkeypatch.setattr(IB, "_fetch", fake_fetch({"news.google.com": NEWS}))
    real = IB.config()
    monkeypatch.setattr(IB, "config", lambda: {**real, "quote_radar": {"queries": ["q1"]}})
    out = IB.run_all()
    assert "error" in out["public"]
    assert out["quotes"]["ok"][0]["quotes"] == 2       # 다른 갈래는 계속
    assert E.pipeline_health()["sources"]["ib.public"]["error"] == 1


# ---------------------------------------------------------------- 인용 레이더

def test_parse_quote_rules():
    q = IB.parse_quote("Morgan Stanley raises Nvidia (NVDA) price target to $250 from $220")
    assert q["ib"] == "Morgan Stanley" and q["tickers"] == ["NVDA"] and q["target"] == 250 and q["target_from"] == 220
    assert q["action"] == "raise_target" and q["stance"] == "bull"
    q = IB.parse_quote("JPMorgan downgrades Tesla to underweight")
    assert q["ib"] == "JPMorgan" and q["tickers"] == ["TSLA"] and q["action"] == "downgrade" and q["stance"] == "bear"
    assert q["rating"] == "underweight"
    assert IB.parse_quote("Stocks rally as inflation cools") is None
    assert IB.parse_quote("Goldman Sachs CEO speaks at conference") is None   # 증권사만 있고 의견·목표가 없음


def test_quote_radar_makes_news_quote_cards(monkeypatch):
    monkeypatch.setattr(IB, "_fetch", fake_fetch({"news.google.com": NEWS}))
    out = IB.run_quotes(["(Goldman Sachs OR Morgan Stanley) (target price OR upgrade OR downgrade) when:1d"])
    assert not out["errors"]
    assert out["ok"][0] == {"query": out["ok"][0]["query"], "items": 3, "quotes": 2, "made": 2, "existed": 0}
    nv = E.cards_by_ticker("NVDA")
    assert len(nv) == 1
    c = nv[0]
    assert c["source_type"] == "news_quote" and c["source_name"] == "Morgan Stanley" and c["stance"] == "bull"
    assert c["metrics"]["target"] == 250 and c["metrics"]["ib"] == "Morgan Stanley" and c["metrics"]["publisher"] == "Investing.com"
    assert "목표가 $250" in c["claim"]
    ts = E.cards_by_ticker("TSLA")[0]
    assert ts["stance"] == "bear" and ts["metrics"]["action"] == "downgrade"
    # 같은 기사를 다시 봐도 카드가 늘지 않음
    again = IB.run_quotes(["q"])
    assert again["ok"][0]["made"] == 0 and again["ok"][0]["existed"] == 2


def test_quote_radar_llm_fills_missing_ticker(monkeypatch):
    from app.modules.youtube import textllm as TL
    news = NEWS.replace(b"Nvidia (NVDA)", b"Acme Robotics")
    monkeypatch.setattr(IB, "_fetch", fake_fetch({"news.google.com": news}))
    monkeypatch.setenv("ORCHESTRA_IB_QUOTE_LLM", "1")
    monkeypatch.setattr(TL, "text_llm", lambda *a, **k: ({"items": [{"i": 0, "ticker": "ACME", "company": "Acme Robotics", "target": 250}]}, {}))
    IB.run_quotes(["q"])
    c = E.cards_by_ticker("ACME")[0]
    assert c["metrics"]["company"] == "Acme Robotics"


def test_one_query_failure_does_not_stop_others(monkeypatch):
    def f(url):
        if "bad" in url:
            raise RuntimeError("429 too many")
        return NEWS
    monkeypatch.setattr(IB, "_fetch", f)
    out = IB.run_quotes(["bad query", "good query"])
    assert len(out["errors"]) == 1 and out["ok"][0]["made"] == 2
    assert E.due_retries(now="2999-01-01 00:00:00", source=IB.SRC_QUOTE)[0]["job"]["q"] == "bad query"


# ---------------------------------------------------------------- inbox 판독

def _gemini_by_mime(calls):
    def g(parts, **kw):
        mime = parts[0]["inline_data"]["mime_type"]
        calls.append(mime)
        return (GEMINI_REPORT if mime == "application/pdf" else GEMINI_CHART), {"model": "fake"}
    return g


def test_inbox_reads_pdf_and_image_and_keeps_files(monkeypatch):
    calls = []
    monkeypatch.setattr(S, "gemini", _gemini_by_mime(calls))
    inbox = IB.INBOX_DIR
    inbox.mkdir(parents=True)
    (inbox / "gs_nvda.pdf").write_bytes(b"%PDF-1.4 fake report")
    (inbox / "ms_chart.png").write_bytes(b"\x89PNG fake chart")
    (inbox / "notes.txt").write_text("무시")
    out = IB.run_inbox()
    assert not out["errors"]
    assert sorted(calls) == ["application/pdf", "image/png"]
    rep = E.recent_cards(source_type="ib_report")
    assert len(rep) == 2 and all(c["source_name"] == "Goldman Sachs" for c in rep)
    assert E.cards_by_ticker("NVDA")[0]["ticker_list"] == ["NVDA"]
    ch = E.recent_cards(source_type="chart")
    assert len(ch) == 1 and ch[0]["source_name"] == "Morgan Stanley"
    # 원본은 지우지 않고 _done 으로 옮김
    assert (inbox / "_done" / "gs_nvda.pdf").read_bytes() == b"%PDF-1.4 fake report"
    assert (inbox / "_done" / "ms_chart.png").exists()
    assert (inbox / "notes.txt").exists()
    assert not (inbox / "gs_nvda.pdf").exists()
    # 같은 내용의 파일을 다시 넣으면 Gemini 를 부르지 않고 _done 으로만
    (inbox / "copy.pdf").write_bytes(b"%PDF-1.4 fake report")
    IB.run_inbox()
    assert len(calls) == 2
    assert (inbox / "_done" / "copy.pdf").exists()
    assert len(E.recent_cards(source_type="ib_report")) == 2


def test_inbox_failure_keeps_file_and_other_files_continue(monkeypatch):
    def g(parts, **kw):
        if parts[0]["inline_data"]["mime_type"] == "application/pdf":
            raise S.YtError("Gemini 한도에 걸렸습니다")
        return GEMINI_CHART, {}
    monkeypatch.setattr(S, "gemini", g)
    inbox = IB.INBOX_DIR
    inbox.mkdir(parents=True)
    (inbox / "a_bad.pdf").write_bytes(b"%PDF bad")
    (inbox / "b_chart.jpg").write_bytes(b"\xff\xd8 jpg")
    out = IB.run_inbox()
    assert [e["file"] for e in out["errors"]] == ["a_bad.pdf"]
    assert out["ok"][0]["status"] == "done"
    assert (inbox / "a_bad.pdf").exists()                  # 실패한 파일은 그대로 남음
    assert (inbox / "_done" / "b_chart.jpg").exists()
    due = E.due_retries(now="2999-01-01 00:00:00", source=IB.SRC_INBOX)
    assert due[0]["job"]["name"] == "a_bad.pdf"
    # 다음 정기 수집에서는 Gemini 를 또 부르지 않고 retry 차례를 기다림
    out2 = IB.run_inbox()
    assert out2["ok"][0]["status"] == "waiting_retry"
    # retry 차례 — 이번엔 Gemini 가 답함
    monkeypatch.setattr(S, "gemini", _gemini_by_mime([]))
    from datetime import datetime, timedelta
    res = IB.run_retries(now=datetime.now() + timedelta(hours=1))
    assert res["done"] >= 1
    assert (inbox / "_done" / "a_bad.pdf").exists()
    assert len(E.recent_cards(source_type="ib_report")) == 2


def test_inbox_too_big_is_skipped_not_deleted(monkeypatch):
    monkeypatch.setattr(IB, "MAX_FILE_MB", 0)
    monkeypatch.setattr(S, "gemini", lambda *a, **k: pytest.fail("너무 큰 파일은 Gemini 에 보내지 않음"))
    IB.INBOX_DIR.mkdir(parents=True)
    (IB.INBOX_DIR / "huge.pdf").write_bytes(b"%PDF big")
    out = IB.run_inbox()
    assert out["ok"][0]["status"] == "too_big"
    assert (IB.INBOX_DIR / "huge.pdf").exists()


# ---------------------------------------------------------------- 돈 안전장치

def test_vertex_lane_respects_switch_and_spend(monkeypatch):
    """IB_INBOX_LANES=vertex 라도 ENABLE_VERTEX 가 꺼져 있으면 부르지 않고, 장부에 돈이 적히지 않음."""
    import httpx
    monkeypatch.setenv("IB_INBOX_LANES", "vertex")
    monkeypatch.setattr(httpx, "post", lambda *a, **k: pytest.fail("Vertex 를 부르면 안 됨"))
    with pytest.raises(RuntimeError, match="ENABLE_VERTEX"):
        IB.read_document(b"x", "application/pdf", "a.pdf")
    assert GS.spent("vertex") == 0


def test_vertex_lane_goes_through_google_spend(monkeypatch):
    from app.modules.chat import vertex as V
    monkeypatch.setenv("IB_INBOX_LANES", "vertex")
    monkeypatch.setattr(V, "ready", lambda: GS.allow("vertex"))
    monkeypatch.setattr(V, "_token", lambda: "tok")

    class R:
        status_code = 200

        def json(self):
            return {"candidates": [{"content": {"parts": [{"text": json.dumps(GEMINI_CHART)}]}, "finishReason": "STOP"}],
                    "usageMetadata": {"promptTokenCount": 1000, "candidatesTokenCount": 100}}
    import httpx
    sent = {}
    monkeypatch.setattr(httpx, "post", lambda url, json=None, **k: sent.update(body=json) or R())
    body, lane = IB.read_document(b"img", "image/png", "c.png")
    assert lane == "vertex" and body["doc_type"] == "chart"
    assert GS.spent("vertex") > 0                                  # google_spend.add 를 거침
    parts = sent["body"]["contents"][0]["parts"]
    assert parts[0]["inlineData"]["mimeType"] == "image/png" and "JSON" in parts[1]["text"]
    # 하루 상한에 닿으면 더 부르지 않음
    monkeypatch.setenv("VERTEX_DAY_USD", "0.0001")
    with pytest.raises(RuntimeError, match="상한"):
        IB.read_document(b"img", "image/png", "c.png")


def test_paid_lane_blocked_by_cap(monkeypatch):
    monkeypatch.setenv("IB_INBOX_LANES", "paid")
    monkeypatch.setenv("YT_PAID_DAY_USD", "0")
    monkeypatch.setattr(S, "_gemini_lane", lambda *a, **k: pytest.fail("상한을 넘으면 유료 키를 부르면 안 됨"))
    with pytest.raises(RuntimeError, match="상한"):
        IB.read_document(b"x", "application/pdf", "a.pdf")


def test_reference_inbox_ignores_ib_reports(monkeypatch, tmp_path):
    from app.modules.reference import collect as RC
    monkeypatch.setattr(RC, "INBOX", tmp_path)
    (tmp_path / "ib_reports").mkdir()
    assert RC.list_inbox() == []
