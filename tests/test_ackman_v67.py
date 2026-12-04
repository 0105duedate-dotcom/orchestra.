"""v67 — inbox 서한 전량 저장 · 인터뷰/기사 세그먼트 정제(투자 vs 정치·대학 노이즈) · 유명 투자자 37명 (네트워크·유료 API 없음)."""
import json
import sqlite3

import pytest

from app.modules.ackman import collect as C
from app.modules.ackman import llm as L
from app.modules.ackman import segments as SG
from app.modules.ackman import store as A
from app.modules.ackman import superinvestors as SI
from app.modules.evidence import store as E


@pytest.fixture(autouse=True)
def no_llm(monkeypatch, temp_db):
    from app.core import db
    db.init_db(temp_db)
    SI._READY.clear()
    monkeypatch.delenv("ENABLE_VERTEX", raising=False)

    def boom(*a, **k):
        raise RuntimeError("LLM 막힘 (테스트)")
    monkeypatch.setattr(L, "light_json", boom)
    monkeypatch.setattr(L, "deep_json", boom)
    yield


def labeler(labels: dict):
    """세그먼트 분류 프롬프트에만 답하는 가짜 Hydrogen — {글 조각: 라벨}."""
    def fake(prompt, **k):
        if "세그먼트" not in prompt:
            raise RuntimeError("다른 프롬프트는 막힘")
        out = []
        for line in prompt.split("세그먼트:\n", 1)[1].splitlines():
            i, _, txt = line.partition(". ")
            for frag, lb in labels.items():
                if frag in txt:
                    out.append({"i": int(i), "label": lb, "why": "test"})
                    break
        return {"segments": out}, "gemini-4-hydrogen"
    return fake


VIDEO = {
    "one_line": "애크먼, 하버드 비판과 함께 우버 지분 확대 설명",
    "summary": "전체 요약 (정치 포함)",
    "sections": [
        {"t": "0:00", "heading": "Opening", "detail": "Ackman criticizes Harvard leadership and campus protests."},
        {"t": "4:10", "heading": "Uber thesis", "detail": "Pershing built a stake in Uber; free cash flow is inflecting."},
        {"t": "12:30", "heading": "Fed and rates", "detail": "He expects the Fed to cut as long-term yields stay high."},
        {"t": "20:05", "heading": "Election", "detail": "He talks about the presidential election and candidates."},
    ],
    "claims": ["Uber is one of the best-managed companies in the world", "Harvard has lost its way"],
    "tickers": ["UBER"],
    "_meta": {"title": "Ackman full interview"},
}


# ---------------------------------------------------------------- 세그먼트 정제
def test_split_video_uses_timestamps_and_claims():
    segs = SG.split_video(VIDEO)
    assert [s["t"] for s in segs[:4]] == ["0:00", "4:10", "12:30", "20:05"]
    assert [s["kind"] for s in segs] == ["section"] * 4 + ["claim"] * 2
    assert [s["i"] for s in segs] == list(range(6))


def test_video_keeps_only_investment_segments_with_llm_labels(monkeypatch):
    monkeypatch.setattr(L, "light_json", labeler({"Harvard leadership": "NOISE_CAMPUS", "stake in Uber": "COMPANY",
                                                  "Fed to cut": "MACRO", "presidential election": "NOISE_POLITICS",
                                                  "best-managed": "COMPANY", "lost its way": "NOISE_CAMPUS"}))
    A.mark("yt:DDDDDDDDDD1", "yt", "queued", {"title": "Ackman full interview"})
    out = C.process_videos(2, summarize=lambda vid, note: (VIDEO, {"via": "영상", "model": "fake"}))
    assert out["done"] == 1
    e = A.get_entry(out["ids"][0])
    assert "Uber" in e["summary"] and "Fed" in e["summary"] and "[4:10]" in e["summary"]
    assert "Harvard" not in e["summary"] and "election" not in e["summary"] and "하버드" not in e["summary"]   # one_line 도 노이즈가 있어 뺌
    assert e["key_quotes"] == ["Uber is one of the best-managed companies in the world"]
    assert e["segments"]["labels"] == {"NOISE_CAMPUS": 2, "COMPANY": 2, "MACRO": 1, "NOISE_POLITICS": 1}
    assert all(s["by"].startswith("llm") for s in e["segments"]["items"])
    assert A.seen("yt:DDDDDDDDDD1")["info"]["labels"]["COMPANY"] == 2


def test_video_all_noise_is_discarded_not_stored(monkeypatch):
    monkeypatch.setattr(L, "light_json", labeler({"Harvard": "NOISE_CAMPUS", "election": "NOISE_POLITICS", "": "NOISE_OTHER"}))
    A.mark("yt:DDDDDDDDDD2", "yt", "queued", {"title": "Ackman on Harvard"})
    d = {"sections": [{"t": "0:00", "heading": "Harvard", "detail": "Harvard president resigns."},
                      {"t": "9:00", "heading": "Vote", "detail": "The election."}], "claims": []}
    out = C.process_videos(2, summarize=lambda vid, note: (d, {"via": "영상"}))
    assert out["done"] == 0 and out["discarded"] == 1
    assert A.seen("yt:DDDDDDDDDD2")["status"] == "discard"
    assert not A.q("SELECT 1 FROM ackman_corpus WHERE origin = 'youtube'")
    assert E.pipeline_health(1)["sources"]["ackman.youtube"]["discard"] >= 1


def test_rule_fallback_korean_and_english():
    assert SG.rule_label("그는 하버드 총장 사퇴를 요구했다")[0] == "NOISE_CAMPUS"
    assert SG.rule_label("He attacked the Democrats over immigration")[0] == "NOISE_POLITICS"
    assert SG.rule_label("연준이 금리를 내려야 한다고 말했다")[0] == "MACRO"
    assert SG.rule_label("치폴레의 매출과 이익이 늘었다")[0] == "COMPANY"
    assert SG.rule_label("Harvard should sell stocks")[0] == "NOISE_OTHER"           # 섞임 + LLM 없음 → 보수적으로 버림
    assert SG.rule_label("He told a story about his childhood")[0] == "NOISE_OTHER"
    assert SG.rule_label("He told a story about his childhood", default_keep=True)[0] == "INVESTMENT"
    res = SG.refine(SG.split_video({"sections": [{"t": "1:00", "heading": "하버드", "detail": "캠퍼스 시위 이야기"},
                                                 {"t": "5:00", "heading": "힐튼", "detail": "힐튼의 자산 경량 사업 모델"}]}),
                    default_keep=True)
    assert [s["t"] for s in res["kept"]] == ["5:00"] and not res["llm"]


def test_mixed_video_is_queued_not_discarded_at_screening():
    out = C.screen_videos([{"video_id": "EEEEEEEEEE1", "title": "Ackman on Harvard, the election and his Uber stake",
                            "description": "", "channel": "Podcast", "secs": 3600}])
    assert out["queued"] == 1 and out["offtopic"] == 0
    assert A.seen("yt:EEEEEEEEEE1")["info"]["mixed"] is True
    out2 = C.screen_videos([{"video_id": "EEEEEEEEEE2", "title": "Ackman on Harvard protests", "description": "campus",
                             "channel": "Podcast", "secs": 3600}])
    assert out2["offtopic"] == 1                                       # 투자 낱말이 전혀 없으면 여전히 폐기


RSS = b"""<?xml version="1.0"?><rss><channel>
<item><title>Ackman raises Uber stake. He also blasts Harvard president</title><link>https://n/m1</link></item>
</channel></rss>"""


def test_news_mixed_article_keeps_only_investment_sentences(monkeypatch):
    monkeypatch.setattr(L, "light_json", labeler({"Uber stake": "COMPANY", "Harvard": "NOISE_CAMPUS"}))
    out = C.run_news(get=lambda url: RSS)
    assert out["made"] == 1 and out["segmented"] == 1
    e = A.search("Uber")[0]
    full = A.get_entry(e["id"])
    assert "Harvard" not in full["summary"] and "Uber" in full["summary"]
    assert full["segments"]["labels"] == {"COMPANY": 1, "NOISE_CAMPUS": 1}


def test_add_text_drops_noise_paragraphs_and_all_noise(monkeypatch):
    text = ("We added to our Alphabet position; search economics remain superb and the stock is cheap.\n\n"
            "Separately, Harvard's leadership failed its students and must resign.")
    monkeypatch.setattr(L, "light_json", labeler({"Alphabet": "COMPANY", "Harvard": "NOISE_CAMPUS"}))
    r = C.add(text=text)
    e = A.get_entry(r["id"])
    assert "Harvard" not in e["summary"] and "Alphabet" in e["summary"] and r["labels"] == {"COMPANY": 1, "NOISE_CAMPUS": 1}
    r2 = C.add(text="Harvard's president must resign.\n\nThe election is rigged.")
    assert r2["discarded"] and r2["id"] is None


# ---------------------------------------------------------------- inbox 전량 저장
def _entries(n):
    secs = ["philosophy", "portfolio_review", "company", "macro", "risk", "governance", "post_mortem", "other"]
    return [{"title": f"꼭지 {i}" if i % 5 else "", "section": secs[i % len(secs)], "summary": f"내용 {i} — 대학 기부금 이야기도 포함",
             "tickers": [], "category": "", "key_quotes": []} for i in range(n)]


def test_inbox_saves_every_section_without_noise_filter(tmp_path):
    (tmp_path / "annual_report.pdf").write_bytes(b"%PDF annual")
    calls = []

    def reader(data, mime, name, prompt=None, what=None, **k):
        calls.append(k)
        assert "거르지 말고" in prompt and "주주서한" in prompt
        return {"doc_type": "letter", "title": "PSH Annual Report 2025", "published": "2026-03-20", "entries": _entries(18)}, "fake"
    out = C.run_inbox(tmp_path, reader)
    ok = out["ok"][0]
    assert ok["made"] == 18 and ok["passes"] == 1                       # 예전 12개 상한 없음 · 제목 없는 꼭지·'대학' 낱말도 버리지 않음
    assert set(ok["sections"]) == {"philosophy", "portfolio_review", "company", "macro", "risk", "governance", "post_mortem", "other"}
    rows = A.q("SELECT section, category, title FROM ackman_corpus WHERE origin = 'inbox'")
    assert len(rows) == 18 and all(r["section"] for r in rows)
    assert {r["category"] for r in rows if r["section"] == "macro"} == {"macro"}
    assert any(r["title"].startswith("PSH Annual Report 2025 —") for r in rows)
    assert calls[0].get("max_tokens") == 16384


def test_inbox_retries_then_light_model_fallback(tmp_path):
    (tmp_path / "letter.pdf").write_bytes(b"%PDF letter")
    seen = []

    def reader(data, mime, name, prompt=None, what=None, models_first=None, max_tokens=None):
        seen.append(models_first)
        if not models_first:
            raise RuntimeError("JSON 이 잘림 (장문)")
        return {"doc_type": "letter", "entries": [{"title": "투자 철학", "section": "philosophy", "summary": "단순·예측 가능한 기업"}]}, "vertex"
    out = C.run_inbox(tmp_path, reader)
    assert out["ok"][0]["made"] == 1 and out["ok"][0]["lane"] == "vertex·light"
    assert seen == [None, None, L.LIGHT_MODELS]                         # ① 기본 ② 다시 ③ 가벼운 모델(Hydrogen → Flash)
    assert E.pipeline_health(1)["sources"]["ackman.inbox"]["warn"] == 2


def test_inbox_long_pdf_is_read_in_page_ranges(tmp_path):
    data = b"%PDF " + b"<< /Type /Page >> " * 45 + b"<< /Type /Pages >>"
    (tmp_path / "long_letter.pdf").write_bytes(data)
    assert C.pdf_pages(data) == 45 and C.page_ranges(45) == [(1, 20), (21, 40), (41, 45)]
    prompts = []

    def reader(data, mime, name, prompt=None, what=None, **k):
        prompts.append(prompt)
        if "21~40쪽" in prompt and not k.get("models_first"):
            raise RuntimeError("가운데 덩어리 실패")
        return {"doc_type": "letter", "entries": [{"title": f"꼭지 {len(prompts)}", "section": "company", "summary": "s"}]}, "fake"
    ok = C.run_inbox(tmp_path, reader)["ok"][0]
    assert ok["passes"] == 3 and ok["made"] == 3
    assert any("1~20쪽" in p for p in prompts) and any("41~45쪽" in p for p in prompts)


def test_inbox_no_entries_still_keeps_document(tmp_path):
    (tmp_path / "deck.pdf").write_bytes(b"%PDF deck")
    ok = C.run_inbox(tmp_path, lambda data, mime, name, prompt=None, what=None, **k: ({"doc_type": "deck", "title": "Investor Day", "entries": []}, "fake"))["ok"][0]
    assert ok["made"] == 1 and ok["sections"] == {"other": 1}


def test_corpus_migration_adds_columns_and_keeps_rows(temp_db):
    A._READY.pop(str(temp_db), None)
    c = sqlite3.connect(temp_db)
    c.executescript(A.SCHEMA)
    c.execute("INSERT INTO ackman_corpus (source_type, title, created_at) VALUES ('letter', '옛 줄', '2026-01-01 00:00:00')")
    c.commit()
    c.close()
    cols = {r["name"] for r in A.q("PRAGMA table_info(ackman_corpus)")}
    assert {"section", "segments"} <= cols
    assert A.q("SELECT title FROM ackman_corpus")[0]["title"] == "옛 줄"


# ---------------------------------------------------------------- 유명 투자자 37명
VERIFIED_SEC_NAMES = {   # 2026-12-04 SEC submissions JSON 의 이름 (CIK 확인용)
    "0001647251": "TCI Fund Management Ltd", "0001489933": "DME Capital Management, LP", "0001423053": "CITADEL ADVISORS LLC",
    "0001603466": "Point72 Asset Management, L.P.", "0001017918": "BAMCO INC /NY/", "0001549575": "Dalal Street, LLC",
    "0000923093": "TUDOR INVESTMENT CORP ET AL", "0001029160": "SOROS FUND MANAGEMENT LLC", "0001697748": "ARK Investment Management LLC",
    "0001135778": "MILLER VALUE PARTNERS, LLC", "0001404599": "Aquamarine Capital Management, LLC", "0001569205": "Fundsmith LLP",
    "0000200217": "DODGE & COX", "0000949509": "OAKTREE CAPITAL MANAGEMENT LP", "0001040273": "Third Point LLC",
    "0001709323": "Himalaya Capital Management LLC", "0001350694": "Bridgewater Associates, LP", "0001067983": "BERKSHIRE HATHAWAY INC",
    "0001536411": "Duquesne Family Office LLC", "0001656456": "Appaloosa LP", "0001061768": "BAUPOST GROUP LLC/MA",
    "0001649339": "Scion Asset Management, LLC", "0001061165": "LONE PINE CAPITAL LLC", "0001167483": "TIGER GLOBAL MANAGEMENT LLC",
    "0001791786": "Elliott Investment Management L.P.", "0001103804": "VIKING GLOBAL INVESTORS LP", "0000921669": "ICAHN CARL C",
    "0001418814": "ValueAct Holdings, L.P.", "0001517137": "Starboard Value LP", "0001345471": "TRIAN FUND MANAGEMENT, L.P.",
    "0000860643": "GARDNER RUSSO & QUINN LLC", "0001096343": "MARKEL GROUP INC.", "0001112520": "AKRE CAPITAL MANAGEMENT LLC",
    "0001135730": "COATUE MANAGEMENT LLC", "0000807985": "SOUTHEASTERN ASSET MANAGEMENT INC/TN/",
    "0000883965": "WEITZ INVESTMENT MANAGEMENT, INC.", "0001325447": "First Eagle Investment Management, LLC",
}


def test_investor_pool_is_large_unique_and_names_match_sec():
    inv = SI.INVESTORS
    assert len(inv) >= 30
    assert len({i["key"] for i in inv}) == len(inv) and len({i["cik"] for i in inv}) == len(inv)
    assert all(len(i["cik"]) == 10 and i["cik"].isdigit() and i["style"] in SI.STYLE_KO for i in inv)
    want = {"hohn", "einhorn", "griffin", "cohen", "baron", "pabrai", "ptj", "soros", "wood", "miller", "spier", "terry_smith",
            "dodge_cox", "tepper", "klarman", "marks", "loeb", "li_lu", "druckenmiller", "buffett", "ackman", "burry", "dalio"}
    assert want <= {i["key"] for i in inv}
    for i in inv:
        if i["key"] != "ackman":
            assert SI.name_matches(i, VERIFIED_SEC_NAMES[i["cik"]]), i["key"]
    assert not SI.name_matches(SI.INVESTORS[0], "SOME OTHER COMPANY LLC")


def test_wrong_cik_is_skipped_and_logged():
    def get(url):
        if url.endswith("company_tickers.json"):
            return b"{}"
        if "submissions" in url:
            return json.dumps({"name": "UNRELATED BAKERY INC", "filings": {"recent": {"form": []}}}).encode()
        raise AssertionError(url)
    out = SI.run(get=get, only=["buffett"])
    assert out["investors"]["buffett"]["filings"] == 0 and "다름" in out["errors"][0]
    assert E.pipeline_health(1)["sources"]["superinvestor.sec"]["error"] >= 1


def test_stale_13f_shown_but_not_scored_and_alias_boundaries():
    from datetime import date
    assert SI.is_stale("2022-06-30", date(2026, 12, 4)) and not SI.is_stale("2026-09-30", date(2026, 12, 4))
    SI._ensure()
    A.x("INSERT INTO superinvestor_13f (investor, cik, accession, filed_at, period, issuer, cusip, ticker, shares, value_usd, weight,"
        " put_call, change, collected_at) VALUES ('spier', '0001404599', 'a1', '2022-08-01', '2022-06-30', 'MASTERCARD', '57636Q104',"
        " 'MA', 1, 100, 0.3, '', 'same', ?)", (A.now(),))
    by = {i["key"]: i for i in SI.consensus("MA")["investors"]}
    assert by["spier"]["holds"] and by["spier"]["stale"] and by["spier"]["score"] is None and by["spier"]["style_ko"] == "가치"
    assert len(by) >= 30
    wood = next(i for i in SI.INVESTORS if i["key"] == "wood")
    assert not SI._cards_for(wood, [{"claim": "the stock market rallied", "source_name": "Reuters"}])
    assert SI._cards_for(wood, [{"claim": "ARK Invest bought more shares", "source_name": "CNBC"}])
    assert SI._cards_for(wood, [{"claim": "캐시 우드가 매수했다", "source_name": "한경"}])


def test_sec_pace_spaces_requests(monkeypatch):
    from app.modules.ackman import sec as SEC
    t = {"now": 100.0, "slept": []}
    monkeypatch.setattr(SEC.time, "monotonic", lambda: t["now"])
    monkeypatch.setattr(SEC.time, "sleep", lambda s: t["slept"].append(round(s, 3)))
    SEC._last[0] = 100.0
    SEC._pace()
    assert t["slept"] == [SEC.MIN_GAP] and SEC.MIN_GAP >= 0.1          # 초당 10번 이하
