"""v65 에크먼 모듈 — 코퍼스·검색 · SEC 13F/13D · 뉴스·유튜브 거르기 · 즉시 투입 · PDF 드롭박스 · 분석 엔진 (네트워크·유료 API 없음)."""
import json

import pytest

from app.modules.ackman import ackman_analyst as AN
from app.modules.ackman import collect as C
from app.modules.ackman import llm as L
from app.modules.ackman import sec as SEC
from app.modules.ackman import store as A
from app.modules.evidence import store as E

REAL_LIGHT, REAL_DEEP = L.light_json, L.deep_json


@pytest.fixture(autouse=True)
def no_llm(monkeypatch, temp_db):
    from app.core import db
    db.init_db(temp_db)
    monkeypatch.delenv("ENABLE_VERTEX", raising=False)

    def boom(*a, **k):
        raise RuntimeError("LLM 막힘 (테스트)")
    monkeypatch.setattr(L, "light_json", boom)
    monkeypatch.setattr(L, "deep_json", boom)
    yield


# ---------------------------------------------------------------- 코퍼스
def test_seed_once_and_fts_search_korean_and_ticker():
    assert A.seed()["made"] == 8 and A.seed()["made"] == 0
    st = A.corpus_stats()
    assert st["total"] == 8 and st["by_outcome"] == {"loss": 4, "win": 4}
    assert [r["title"][:3] for r in A.search("넷플릭스를 손절", limit=1)] == ["넷플릭"]
    assert A.search("", ticker="CMG")[0]["ticker_list"] == ["CMG"]
    assert {r["outcome"] for r in A.search("", category="post_mortem", limit=20)} == {"loss"}
    assert A.search("CDS 헤지")[0]["category"] == "macro"


def test_add_entry_dedup_and_validation():
    r1 = A.add_entry("허벌라이프 숏 재검토", "post_mortem", summary="요약", tickers="HLF, $hlf", source_url_or_path="https://x/1")
    r2 = A.add_entry("허벌라이프 숏 재검토", "post_mortem", source_url_or_path="https://x/1")
    assert r1["created"] and not r2["created"] and r1["id"] == r2["id"]
    e = A.get_entry(r1["id"])
    assert e["ticker_list"] == ["HLF"] and e["category"] == "company" and e["outcome"] == "na"
    with pytest.raises(ValueError):
        A.add_entry("  ", "letter")


# ---------------------------------------------------------------- SEC
SUBS = {"filings": {"recent": {
    "form": ["13F-HR", "SC 13D/A", "13F-HR", "4"],
    "accessionNumber": ["0001172661-26-000200", "0000899140-26-000050", "0001172661-26-000100", "x"],
    "filingDate": ["2026-11-14", "2026-10-02", "2026-08-14", "2026-01-01"],
    "reportDate": ["2026-09-30", "", "2026-06-30", ""],
    "primaryDocument": ["primary_doc.xml", "sc13da.htm", "primary_doc.xml", "a.xml"]}}}


def _table(rows):
    body = "".join(f"<infoTable><nameOfIssuer>{n}</nameOfIssuer><titleOfClass>COM</titleOfClass><cusip>{c}</cusip><value>{v}</value>"
                   f"<shrsOrPrnAmt><sshPrnamt>{s}</sshPrnamt><sshPrnamtType>SH</sshPrnamtType></shrsOrPrnAmt>{pc}</infoTable>"
                   for n, c, v, s, pc in rows)
    return f'<informationTable xmlns="http://www.sec.gov/edgar/document/thirteenf/informationtable">{body}</informationTable>'.encode()


Q2 = _table([("HILTON WORLDWIDE HLDGS INC", "43300A203", 1000, 100, ""), ("CHIPOTLE MEXICAN GRILL INC", "169656105", 500, 50, ""),
             ("NIKE INC", "654106103", 300, 30, "")])
Q3 = _table([("HILTON WORLDWIDE HLDGS INC", "43300A203", 1500, 150, ""), ("CHIPOTLE MEXICAN GRILL INC", "169656105", 250, 25, ""),
             ("UBER TECHNOLOGIES INC", "90353T100", 750, 75, ""), ("UBER TECHNOLOGIES INC", "90353T100", 10, 1, "<putCall>Call</putCall>")])


def fake_sec(url: str) -> bytes:
    if url == SEC.SUBMISSIONS:
        return json.dumps(SUBS).encode()
    if url == SEC.TICKERS_URL:
        return json.dumps({"0": {"cik_str": 1, "ticker": "UBER", "title": "Uber Technologies, Inc."}}).encode()
    if url.endswith("000117266126000100/index.json"):
        return json.dumps({"directory": {"item": [{"name": "primary_doc.xml"}, {"name": "infotable_q2.xml"}]}}).encode()
    if url.endswith("000117266126000200/index.json"):
        return json.dumps({"directory": {"item": [{"name": "primary_doc.xml"}, {"name": "50240.xml"}]}}).encode()
    if url.endswith("infotable_q2.xml"):
        return Q2
    if url.endswith("50240.xml"):
        return Q3
    if url.endswith("-index-headers.html"):
        return b"<pre>SUBJECT COMPANY:\n\tCOMPANY DATA:\n\t\tCOMPANY CONFORMED NAME:\t\t\tHOWARD HUGHES HOLDINGS INC.\n</pre>"
    if url.endswith("sc13da.htm"):
        return b"<html>CUSIP No. 44267T102 ... PERCENT OF CLASS REPRESENTED BY AMOUNT IN ROW (11) <b>46.9 %</b></html>"
    raise AssertionError(f"모르는 주소 {url}")


def test_sec_13f_changes_and_13d():
    out = SEC.run(get=fake_sec)
    assert out["13f"] == 2 and out["13d"] == 1 and not out["errors"]
    assert A.periods() == ["2026-09-30", "2026-06-30"]
    rows = {(r["ticker"], r["put_call"]): r for r in A.holdings(period="2026-09-30")}
    assert rows[("HLT", "")]["change"] == "increase" and rows[("HLT", "")]["change_pct"] == 50.0
    assert rows[("CMG", "")]["change"] == "decrease"
    assert rows[("UBER", "")]["change"] == "new" and rows[("UBER", "Call")]["change"] == "new"
    assert rows[("NKE", "")]["change"] == "exit" and rows[("NKE", "")]["shares"] == 0
    assert abs(sum(r["weight"] for r in A.holdings(period="2026-09-30")) - 1.0) < 1e-6
    d = A.holdings(filing_type="13D")
    assert d[0]["ticker"] == "HHH" and d[0]["percent_of_class"] == 46.9 and d[0]["change"] == "13d_amend"
    assert SEC.run(get=fake_sec)["13f"] == 0          # 같은 공시는 다시 넣지 않음


def test_sec_list_failure_logged_not_raised():
    def broken(url):
        raise RuntimeError("SEC 403 — User-Agent")
    out = SEC.run(get=broken)
    assert out["errors"] and E.pipeline_health(1)["sources"]["ackman.sec"]["error"] == 1


def test_thousands_rule_and_name_match():
    rows = SEC.parse_info_table(_table([("X", "000000001", 7, 1, "")]), thousands=True)
    assert rows[0]["value_usd"] == 7000
    assert SEC.norm_name("Uber Technologies, Inc.") == SEC.norm_name("UBER TECHNOLOGIES INC") == "UBER TECHNOLOGIES"


# ---------------------------------------------------------------- 뉴스 레이더
RSS = b"""<rss><channel>
<item><title>Bill Ackman's Pershing Square builds stake in Uber - Reuters</title><link>https://n/1</link><source>Reuters</source>
<pubDate>Mon, 01 Dec 2026 10:00:00 GMT</pubDate></item>
<item><title>Ackman slams Harvard over campus protests - NYPost</title><link>https://n/2</link><pubDate>Mon, 01 Dec 2026 10:00:00 GMT</pubDate></item>
<item><title>Ackman says Fed should cut as yields jump, also blasts election rivals</title><link>https://n/3</link></item>
</channel></rss>"""


def test_news_rules_only_when_llm_blocked():
    out = C.run_news(get=lambda url: RSS)
    assert out == {"seen": 3, "kept": 1, "discarded": 2, "made": 1, "segmented": 1}   # 섞인 3번은 문장 세그먼트로 나눴지만 LLM 없이 가를 수 없어 폐기
    assert A.search("Uber")[0]["source_type"] == "news_quote"
    assert C.run_news(get=lambda url: RSS)["seen"] == 0                    # 본 기사는 다시 안 봄
    assert E.pipeline_health(1)["sources"]["ackman.news"]["discard"] == 2


def test_news_llm_keeps_mixed_macro(monkeypatch):
    monkeypatch.setattr(L, "light_json", lambda prompt, **k: ({"items": [
        {"i": 0, "keep": True, "category": "company", "tickers": ["UBER"], "summary_ko": "우버 지분 확대"},
        {"i": 2, "keep": True, "category": "macro", "tickers": [], "summary_ko": "연준 인하 주장"}]}, "fake"))
    out = C.run_news(get=lambda url: RSS)
    assert out["made"] == 2
    assert A.search("연준")[0]["category"] == "macro"


# ---------------------------------------------------------------- 유튜브 탐색기
def fake_yt(path, params):
    if path == "search":
        return {"items": [{"id": {"videoId": v}, "snippet": {"title": t, "description": d, "channelTitle": ch, "publishedAt": "2026-11-30T12:00:00Z"}}
                          for v, t, d, ch in [
                              ("AAAAAAAAAA1", "Bill Ackman full interview on investing and Hilton", "stocks", "The Economic Club"),
                              ("AAAAAAAAAA2", "Ackman on Harvard and campus protests", "politics", "Some Channel"),
                              ("AAAAAAAAAA3", "Ackman on the Fed and markets", "yields", "CNBC Television"),
                              ("AAAAAAAAAA4", "Ackman stock shorts", "short clip", "Random Shorts")]]}
    return {"items": [{"id": "AAAAAAAAAA1", "contentDetails": {"duration": "PT1H5M"}}, {"id": "AAAAAAAAAA2", "contentDetails": {"duration": "PT45M"}},
                      {"id": "AAAAAAAAAA3", "contentDetails": {"duration": "PT6M30S"}}, {"id": "AAAAAAAAAA4", "contentDetails": {"duration": "PT59S"}}]}


def test_youtube_filters_duration_topic_and_dup():
    out = C.run_youtube_search(get=fake_yt)
    assert out == {"candidates": 4, "short": 1, "dup": 0, "offtopic": 1, "queued": 2}   # CNBC 6분은 통과, 일반 59초는 제외
    assert [r["key"] for r in A.queued("yt")] == ["yt:AAAAAAAAAA1", "yt:AAAAAAAAAA3"] or len(A.queued("yt")) == 2
    assert C.run_youtube_search(get=fake_yt)["dup"] == 4


def test_iso_duration_and_major():
    assert C.iso_secs("PT1H2M3S") == 3723 and C.iso_secs("P1DT1S") == 86401 and C.iso_secs("junk") == 0
    assert C.long_enough(320, "Bloomberg Television") and not C.long_enough(320, "Some Podcast")


def test_process_videos_to_corpus_and_retry():
    C.screen_videos([{"video_id": "BBBBBBBBBB1", "title": "Ackman interview on stocks", "description": "", "channel": "CNBC", "secs": 900}])
    calls = {"n": 0}

    def summ(vid, note):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("워터폴 전부 막힘")
        return {"summary": "그는 힐튼의 자산 경량 모델을 칭찬했다.", "one_line": "힐튼 칭찬", "claims": ["Hilton is a great business"],
                "tickers": ["HLT"], "_meta": {"title": "t"}}, {"via": "영상", "model": "fake"}
    assert C.process_videos(2, summarize=summ)["failed"] == 1
    out = C.process_videos(2, summarize=summ)
    assert out["done"] == 1
    e = A.get_entry(out["ids"][0])
    assert e["source_type"] == "interview" and e["ticker_list"] == ["HLT"] and e["source_url_or_path"].endswith("BBBBBBBBBB1")


# ---------------------------------------------------------------- B 즉시 투입
def test_add_text_rules_and_verified_quotes(monkeypatch):
    thread = "We just bought more Alphabet. Search is a great business and AI makes it better. The stock trades at a discount."
    r = C.add(text=thread)
    assert r["kind"] == "text" and r["created"] and not r["llm"]
    monkeypatch.setattr(L, "light_json", lambda prompt, **k: ({"is_investing": True, "title": "알파벳 추가 매수", "tickers": ["GOOGL"],
                                                                 "category": "valuation", "summary": "검색 사업",
                                                                 "key_quotes": ["Search is a great business", "지어낸 인용 문장입니다"]}, "fake"))
    r2 = C.add(text=thread + " Second note.")
    e = A.get_entry(r2["id"])
    assert e["key_quotes"] == ["Search is a great business"] and e["category"] == "valuation"


def test_add_youtube_url_queues(monkeypatch):
    monkeypatch.setattr(C, "start_videos_background", lambda: True)
    r = C.add(url="https://youtu.be/CCCCCCCCCC1")
    assert r == {"kind": "youtube", "video_id": "CCCCCCCCCC1", "status": "queued", "started": True}
    assert A.seen("yt:CCCCCCCCCC1")["status"] == "queued"


def test_add_article_needs_body():
    with pytest.raises(ValueError):
        C.add(url="https://example.com/a", fetch_text=lambda u: {"text": "짧음"})
    r = C.add(url="https://example.com/b", fetch_text=lambda u: {"title": "Ackman letter", "text": "Pershing Square stock portfolio " * 20})
    assert r["kind"] == "article" and r["created"]


# ---------------------------------------------------------------- C PDF 드롭박스
def test_inbox_pdf_moves_to_processed_and_isolates(tmp_path):
    (tmp_path / "2025_letter.pdf").write_bytes(b"%PDF letter")
    (tmp_path / "broken.pdf").write_bytes(b"%PDF broken")

    def reader(data, mime, name, prompt=None, what=None):
        assert "주주서한" in prompt
        if b"broken" in data:
            raise RuntimeError("판독 실패")
        return {"doc_type": "letter", "published": "2026-03-01", "entries": [
            {"title": "브룩필드 신규 투자", "tickers": ["BN"], "category": "company", "outcome": "ongoing", "summary": "s", "key_quotes": ["q"]},
            {"title": "넷플릭스 반성", "tickers": ["NFLX"], "category": "post_mortem", "outcome": "loss", "summary": "s2"}]}, "fake"
    out = C.run_inbox(tmp_path, reader)
    assert len(out["ok"]) == 1 and out["ok"][0]["made"] == 2 and out["errors"][0]["file"] == "broken.pdf"
    assert (tmp_path / "processed" / "2025_letter.pdf").exists() and (tmp_path / "broken.pdf").exists()
    (tmp_path / "again.pdf").write_bytes(b"%PDF letter")                 # 같은 내용 → 읽지 않고 processed 로
    assert C.run_inbox(tmp_path, reader)["ok"][0]["status"] == "duplicate"


# ---------------------------------------------------------------- 분석 엔진
GOOD = {"ticker": "NFLX", "principles": [{"key": k, "grade": g, "reason": f"{k} 이유", "corpus_ids": [1, 999]} for k, g in
                                         zip([p[0] for p in AN.PRINCIPLES], ["Pass", "Pass", "Pass", "Watch", "Fail", "Pass", "Watch", "weird"])],
        "verdict": "long", "conviction": 0.7, "thesis": "t", "catalysts": [{"what": "광고 요금제", "when": "2027", "why": "ARPU"}],
        "ackman_parallels": [{"case": "넷플릭스 2022", "corpus_id": 3, "type": "loss", "similarity": "가입자", "lesson": "예측 가능성"}],
        "kill_switch": [{"condition": "가입자 2분기 연속 감소", "metric": "가입자", "threshold": "<0"}], "summary_ko": "요약"}


def test_analyze_structured_cached_and_logged(monkeypatch):
    A.seed()
    seen = {}

    def fake_deep(prompt, rule, what):
        seen["prompt"] = prompt
        return GOOD, {"model": "vertex:google/gemini-4-neon", "usd": 0.12, "lane": "vertex"}
    monkeypatch.setattr(L, "deep_json", fake_deep)
    r = AN.analyze("nflx")
    assert r["verdict"] == "Long" and r["score"] == {"Pass": 4, "Watch": 3, "Fail": 1} and not r["cached"]
    assert [p["key"] for p in r["principles"]] == [p[0] for p in AN.PRINCIPLES]
    assert r["principles"][0]["corpus_ids"] == [1]                       # 없는 id(999)는 지움
    assert r["principles"][7]["grade"] == "Watch"                        # 모르는 등급은 Watch
    assert "넷플릭스(Netflix)" in seen["prompt"] and "post_mortem" in seen["prompt"]   # 반성 사례가 늘 자료에 들어감
    assert AN.analyze("NFLX")["cached"] is True
    assert A.latest_analysis("NFLX")["model"] == "vertex:google/gemini-4-neon"
    b = AN.brief(r)
    assert b["verdict"] == "Long" and len(b["principles"]) == 8


def test_analyze_failure_raises_and_logs():
    with pytest.raises(RuntimeError):
        AN.analyze("AAPL", force=True)
    assert E.pipeline_health(1)["sources"]["ackman.analyst"]["error"] == 1
    with pytest.raises(ValueError):
        AN.analyze("../etc")


def test_deep_json_order_neon_then_31_then_jev(monkeypatch):
    monkeypatch.setattr(L, "deep_json", REAL_DEEP)                       # 진짜 llm.deep_json 으로
    from app.modules.chat import vertex as V
    monkeypatch.setattr(V, "ready", lambda: (True, ""))
    calls = []

    def gen(prompt, rule, **k):
        calls.append((k["models_first"], k["strict"], k["thinking_level"], k["max_tokens"]))
        if k["models_first"] == ["gemini-4-neon"]:
            raise V.VertexError("Vertex gemini-4-neon 429", 429)
        return {"ok": 1}, {"model": "vertex:google/gemini-3.1-pro-preview", "usd": 0.05}
    monkeypatch.setattr(V, "generate", gen)
    body, use = L.deep_json("p", "r", what="t")
    assert body == {"ok": 1} and use["lane"] == "vertex"
    assert calls == [(["gemini-4-neon"], True, "high", 16384), (["gemini-3.1-pro-preview"], True, "high", 16384)]


def test_light_json_is_strict_hydrogen_first(monkeypatch):
    monkeypatch.setattr(L, "light_json", REAL_LIGHT)
    from app.modules.chat import vertex as V
    monkeypatch.setattr(V, "ready", lambda: (True, ""))
    got = {}

    def gen(prompt, rule, **k):
        got.update(k)
        return {"items": []}, {"model": "vertex:google/gemini-4-hydrogen"}
    monkeypatch.setattr(V, "generate", gen)
    L.light_json("p", what="w")
    assert got["models_first"][0] == "gemini-4-hydrogen" and got["strict"] is True and got["max_tokens"] >= 8192
