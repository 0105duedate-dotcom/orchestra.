"""v70 아침 신문 (병철 텔레그램 2026-12-10) — 본문 속 장표 · 장표 해설 · IB 유입 점검·기관별 집계 · IB 반영 바·배지 · 발언 코너 제거.
네트워크·유료 API 없음 (가짜 응답 · 임시 DB)."""
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from app.modules.cloud import delivery
from app.modules.evidence import houses as H
from app.modules.evidence import ib_collect as IB
from app.modules.evidence import store as E
from app.modules.finance import paper, paper_charts as PC, paper_desk

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def _env(monkeypatch, tmp_path):
    from app.core import google_spend as GS
    monkeypatch.setattr(GS, "_READY", False)   # 테스트마다 새 임시 DB — 돈 장부 표도 다시 만들게
    monkeypatch.setenv("ORCHESTRA_IB_QUOTE_LLM", "0")
    monkeypatch.setattr(IB, "INBOX_DIR", tmp_path / "inbox" / "ib_reports")
    monkeypatch.setattr(IB, "_clock", lambda: datetime(2026, 12, 1, 18, 0))   # 화요일


def _no_llm(monkeypatch, notes=None):
    """Vertex·무료 통로를 가짜로 — notes 가 None 이면 둘 다 막힘(규칙 요약으로)."""
    from app.modules.youtube import textllm

    def vw(prompt, *, max_tokens, what):
        if notes is None:
            raise RuntimeError("Vertex 건너뜀: ENABLE_VERTEX=false")
        return {"notes": notes}, {"model": "vertex:google/gemini-4-neon"}

    def free(*a, **k):
        raise RuntimeError("무료 통로 막힘")
    monkeypatch.setattr(paper_desk, "vertex_write", vw)
    monkeypatch.setattr(textllm, "text_llm", free)


# ---------------------------------------------------------------- 기관 이름표 · 배지

def test_house_names_and_badges():
    assert H.house_of("Goldman Sachs raises target") == "GS" and H.house_of("모건스탠리는 목표가를") == "MS"
    assert H.house_of("JPMorgan downgrades") == "JPM" and H.house_of("BofA Securities") == "BofA" and H.house_of("블랙록은") == "BLK"
    assert H.house_of("the subscriber cube") is None            # 'ubs' 가 낱말 속에 든 것은 아님
    t = H.badge_text("골드만삭스는 MSFT 목표가를 600달러로 올렸다. 시장은 담담했다.\nJP모건과 모건스탠리는 엇갈렸다.")
    assert "올렸다 [GS]." in t and "담담했다." in t and "[GS]" not in t.split("\n")[0].split("올렸다 [GS].")[1]
    assert "[JPM][MS]" in t
    assert H.badge_text(t) == t                                   # 두 번 붙이지 않음
    assert H.badges_used(t) == {"GS": 1, "JPM": 1, "MS": 1}


def test_intake_counts_by_house_and_health_api():
    E.add_card("Goldman raises MSFT", "news_quote", tickers=["MSFT"], source_name="Goldman Sachs", metrics={"ib": "Goldman Sachs"})
    E.add_card("Wells Fargo upgraded by Barclays", "news_quote", tickers=["WFC"], source_name="Barclays", metrics={"ib": "Barclays"})
    E.add_card("Morgan Stanley outlook", "ib_public", source_name="Morgan Stanley Thoughts on the Market")
    E.add_card("유튜브 카드", "youtube", source_name="위폴")
    x = H.intake(hours=24, now=datetime.now() + timedelta(minutes=5))
    assert x["total"] == 3 and x["by_house"]["GS"] == 1 and x["by_house"]["MS"] == 1 and x["by_house"]["BARC"] == 1
    assert x["by_house"]["JPM"] == 0 and x["by_house"]["BLK"] == 0       # 핵심 기관은 0 이어도 보임
    assert "GS 1" in H.intake_line(x) and "BofA 0" in H.intake_line(x)
    from fastapi.testclient import TestClient
    from app.main import app
    r = TestClient(app).get("/api/evidence/health?hours=24")
    assert r.status_code == 200 and "ib_houses" in r.json() and r.json()["ib_houses"]["by_house"]["GS"] == 1


def test_supervisor_health_shows_houses():
    import importlib
    import sys
    sys.path.insert(0, str(ROOT / "scripts"))
    ops = importlib.import_module("supervisor_ops")
    E.add_card("Goldman raises MSFT", "news_quote", tickers=["MSFT"], source_name="Goldman Sachs", metrics={"ib": "Goldman Sachs"})
    txt = ops.health_report(24)
    assert "IB 신규 수집" in txt and "GS" in txt and "BofA 0" in txt


# ---------------------------------------------------------------- IB 수집기 보수

NEWS = """<?xml version="1.0"?><rss version="2.0"><channel>
<item><title>Morgan Stanley raises Nvidia (NVDA) price target to $250 from $220 - Investing.com</title>
<link>https://n/1</link><pubDate>Tue, 01 Dec 2026 01:00:00 GMT</pubDate></item>
<item><title>Morgan Stanley lifts Nvidia (NVDA) price target to $250 from $220 - MarketBeat</title>
<link>https://n/2</link><pubDate>Tue, 01 Dec 2026 01:30:00 GMT</pubDate></item>
<item><title>JPMorgan downgrades Tesla to underweight - Reuters</title>
<link>https://n/3</link><pubDate>Fri, 20 Nov 2026 02:00:00 GMT</pubDate></item>
<item><title>Goldman Sachs leads $500 million deal for startup - CNBC</title>
<link>https://n/4</link><pubDate>Tue, 01 Dec 2026 02:30:00 GMT</pubDate></item>
</channel></rss>""".encode()


def test_quote_radar_drops_stale_duplicate_and_generic(monkeypatch):
    monkeypatch.setattr(IB, "_fetch", lambda url: NEWS)
    IB.run_quotes(queries=["q"])
    rows = E._conn().execute("SELECT claim, metrics FROM evidence_cards WHERE source_type = 'news_quote'").fetchall()
    assert len(rows) == 1 and "Nvidia" in rows[0]["claim"]      # 같은 사건 두 매체 → 하나 · 옛 기사 · 거래 기사 버림
    h = E._conn().execute("SELECT reason FROM health_log WHERE source = ? ORDER BY id DESC LIMIT 1", (IB.SRC_QUOTE,)).fetchone()
    assert "옛 기사 1" in h["reason"] and "같은 사건 다른 매체 1" in h["reason"]
    IB.run_quotes(queries=["q"])                                  # 다시 돌려도 새 카드 없음
    assert E._conn().execute("SELECT COUNT(*) FROM evidence_cards WHERE source_type = 'news_quote'").fetchone()[0] == 1


def test_parse_quote_fixes():
    q = IB.parse_quote("Wells Fargo upgraded by Barclays to overweight")
    assert q and q["ib"] == "Barclays" and q["action"] == "upgrade"
    q = IB.parse_quote("Jefferies Adjusts PT to $55 From $75, Keeps Buy on Acme")
    assert q and q["action"] == "cut_target"
    assert IB.parse_quote("Goldman Sachs leads $500 million deal for startup") is None
    assert IB.company_key("Bio-Rad Laboratories") == IB.company_key("Bio-Rad Labs Inc") == "bio-rad"


def test_public_feed_drops_stale_dup_and_unrelated(monkeypatch):
    rss = """<?xml version="1.0"?><rss version="2.0"><channel>
<item><title>Goldman Sachs: AI capex cycle still has room to run</title><link>https://g/1</link><pubDate>Tue, 01 Dec 2026 03:00:00 GMT</pubDate></item>
<item><title>Goldman Sachs: AI capex cycle still has room to run!</title><link>https://g/2</link><pubDate>Tue, 01 Dec 2026 03:10:00 GMT</pubDate></item>
<item><title>Goldman Sachs 2025 outlook</title><link>https://g/3</link><pubDate>Mon, 02 Dec 2024 03:00:00 GMT</pubDate></item>
<item><title>Stocks rally as inflation cools</title><link>https://g/4</link><pubDate>Tue, 01 Dec 2026 04:00:00 GMT</pubDate></item>
</channel></rss>""".encode()
    monkeypatch.setattr(IB, "_fetch", lambda url: rss)
    got = IB.collect_feed({"name": "Goldman Sachs Insights", "kind": "google_news", "q": "goldman sachs"})
    assert got["made"] == 1 and got["stale"] == 1 and got["dup"] == 1 and got["noise"] == 1


# ---------------------------------------------------------------- 본문 장표 · 장표 해설

def _cards(tmp_inbox: Path):
    tmp_inbox.mkdir(parents=True, exist_ok=True)
    (tmp_inbox / "_done").mkdir(exist_ok=True)
    (tmp_inbox / "_done" / "ms_chart.png").write_bytes(b"\x89PNG fake")
    return [
        {"id": "ev:1", "kind": "news_quote", "kind_ko": "IB 인용 레이더", "source": "Goldman Sachs", "title": "", "claim": "Goldman raises MSFT PT to $600 from $550",
         "numbers": ["목표가: 600"], "tickers": ["MSFT"], "as_of": "2026-12-03", "url": "https://x/1",
         "metrics": {"ib": "Goldman Sachs", "action": "raise_target", "target": 600, "target_from": 550, "rating": "buy"}},
        {"id": "ev:2", "kind": "news_quote", "kind_ko": "IB 인용 레이더", "source": "Morgan Stanley", "title": "", "claim": "Morgan Stanley cuts MSFT PT",
         "numbers": [], "tickers": ["MSFT"], "as_of": "2026-12-03", "url": None,
         "metrics": {"ib": "Morgan Stanley", "action": "cut_target", "target": 500, "target_from": 520}},
        {"id": "ev:3", "kind": "chart", "kind_ko": "IB 장표 그림", "source": "Morgan Stanley", "title": "", "claim": "S&P 500 이익 수정 비율 반등",
         "numbers": [], "tickers": [], "as_of": None, "url": None, "metrics": {"수정 비율": "0.6"}, "path": "inbox/ib_reports/_done/ms_chart.png"},
        {"id": "ev:4", "kind": "ib_public", "kind_ko": "공개 IB 피드", "source": "BlackRock", "title": "", "claim": "미국 주식 비중 확대 유지",
         "numbers": [], "tickers": [], "as_of": None, "url": None, "metrics": {}},
    ]


def test_build_inline_types(monkeypatch, tmp_path):
    cc = _cards(IB.INBOX_DIR)
    monkeypatch.setattr(PC, "_q", lambda sql, p=(): [{"source_type": "chart", "source_url_or_path": "inbox/ib_reports/_done/ms_chart.png"}])
    story = {"boxes": {"company:MSFT": ["ev:1", "ev:2"], "macro": ["ev:3"]}}
    inl = PC.build_inline(story, {"chart_cards": cc})
    msft = inl["company:MSFT"]
    assert len(msft) == 1 and msft[0]["type"] == "table" and msft[0]["columns"][0] == "기관"    # 두 의견 → 한 표
    assert msft[0]["rows"][0][0] == "Goldman Sachs [GS]" and msft[0]["rows"][0][5] == "+9.1%" and len(msft[0]["series"]) == 2
    assert inl["macro"][0]["type"] == "img" and inl["macro"][0]["img"] == "/api/evidence/cards/3/file"
    assert inl["chart_brief"][0]["type"] == "fact" and inl["chart_brief"][0]["houses"] == ["BLK"]   # 남은 것은 장표 브리핑으로
    assert PC.card_file_path(3).name == "ms_chart.png"
    monkeypatch.setattr(PC, "_q", lambda sql, p=(): [{"source_type": "chart", "source_url_or_path": "../../secret.png"}])
    assert PC.card_file_path(3) is None                                                           # inbox 밖은 거절


def test_chart_notes_neon_then_rule_fallback(monkeypatch, tmp_path):
    cc = _cards(IB.INBOX_DIR)
    data = {"chart_cards": cc, "figures": [{"id": "own:index", "kind": "own", "title": "지수", "series": [{"label": "S&P", "value": 1.2}], "unit": "%"}]}
    story = {"boxes": {"company:MSFT": ["ev:1", "ev:2"]}, "lead": "골드만삭스는 목표가를 올렸다. 모건스탠리는 내렸다.", "companies": [{"symbol": "MSFT", "body": "JP모건 의견."}]}
    _no_llm(monkeypatch, notes=[{"id": "ic1", "note": "증권사 두 곳의 목표가가 엇갈렸다. 다음 실적에서 클라우드 성장률을 확인할 것."},
                                 {"id": "ic2", "note": "지금 MSFT 를 매수 추천합니다."}])
    monkeypatch.setattr("app.modules.finance.fidelity.filter_text", lambda t, s: (t, []))
    PC.attach(story, data)
    s1 = story["inline"]["company:MSFT"][0]
    assert s1["note"].startswith("증권사 두 곳") and "neon" in s1["note_by"]
    others = [s for xs in story["inline"].values() for s in xs if s["cid"] != "ic1"]
    assert others and all(s["note"] and s["note_by"] == "규칙 요약" for s in others)   # 사라는 말은 버리고 규칙 요약
    assert story["fig_notes"]["own:index"]["note"]                                       # 신문 그림에도 해설
    assert "[GS]" in story["lead"] and "[MS]" in story["lead"] and "[JPM]" in story["companies"][0]["body"]
    bar = story["ib_bar"]
    assert bar["warn"] is True and {i["code"] for i in bar["items"]} >= {"GS", "MS", "JPM", "BofA", "UBS", "BLK"}
    gs = next(i for i in bar["items"] if i["code"] == "GS")
    assert gs["used"] == 2 and gs["name"] == "Goldman Sachs"                             # 본문 배지 1 + 본문 장표 1


def test_rule_note_when_all_lanes_blocked(monkeypatch):
    _no_llm(monkeypatch, notes=None)
    spec = PC.quote_spec(_cards(IB.INBOX_DIR)[:2])
    notes, by = PC.chart_notes({"x": [{**spec, "cid": "ic1", "place": "x"}]}, [], {"chart_cards": []})
    assert by["ic1"] == "규칙 요약" and "올린 쪽 1건" in notes["ic1"] and "내린 쪽 1건" in notes["ic1"]


def test_ib_bar_no_warning_when_new_intake():
    bar = PC.ib_bar({"lead": "골드만삭스 [GS]."}, {"chart_cards": [], "ib_intake": {"total": 3, "hours": 24, "by_house": {"GS": 3}}})
    assert bar["warn"] is False and bar["intake_total"] == 3


# ---------------------------------------------------------------- 신문 전체 · 클라우드 HTML · 화면

def test_story_has_inline_charts_and_no_opinion_corner(monkeypatch):
    long = "골드만삭스는 MSFT 목표가를 올렸다고 전했다. " * 80
    from app.modules.youtube import textllm

    def vw(prompt, *, max_tokens, what):
        if "장표 해설" in what:
            return {"notes": [{"id": "ic1", "note": "목표가 변화를 보여 준다."}]}, {"model": "vertex:google/gemini-4-neon"}
        assert "밤 사이 애널리스트 & 금융전문가 의견" not in prompt and '"analysts"' not in prompt
        return {"headline": "머리", "lead": long, "one_line": "한 줄", "watch": [], "figures": [], "wallstreet": {"title": "월가", "body": long},
                "companies": [{"symbol": "MSFT", "title": "마소", "body": long}], "sectors": [], "macro": {"title": "경제", "body": long},
                "chart_brief": {"title": "장표", "body": long, "picks": []}, "analysts": {"title": "옛 코너", "body": long}}, {"model": "vertex:google/gemini-4-neon"}
    monkeypatch.setattr(paper_desk, "vertex_write", vw)
    monkeypatch.setattr(textllm, "text_llm", lambda *a, **k: (_ for _ in ()).throw(AssertionError("무료 통로 안 씀")))
    data = {"day": "2026-12-04", "cutoff": "2026-12-04 11:00:00", "since": "2026-12-03 11:00:00", "indices": [], "markets": [], "portfolio": {},
            "holdings": [{"symbol": "MSFT", "name": "마이크로소프트", "market": "US", "etf": False, "sessions": [], "n_good": 0, "n_bad": 0}],
            "narratives": [], "narr_life": None, "macro": {"briefs": [], "items": [], "watch": []}, "views": [], "videos": [], "calendar": [],
            "figures": [], "heatmap": None, "briefing": {}, "chart_cards": _cards(IB.INBOX_DIR)[:2],
            "analysts": {"hours": 24, "rows": [{"id": "an:1", "who": "Christopher Waller", "org": "Federal Reserve", "kind": "연준", "target": "금리", "view": "Neutral",
                                                "action": "", "numbers": "–", "logic": "인하는 천천히", "source": "발언 원문 대조", "at": None, "url": None}]},
            "ib_intake": {"total": 0, "hours": 24, "by_house": {"GS": 0}}}
    story, model, err = paper.write_story(data)
    assert story and err is None and "analysts" not in story
    assert story["inline"]["company:MSFT"][0]["note"] == "목표가 변화를 보여 준다."
    assert "[GS]" in story["lead"] and story["ib_bar"]["warn"] is True
    html = delivery.render_html(row={"day": "2026-12-04", "edition": 9, "cutoff": "2026-12-04 11:00:00", "model": model, "data": data, "story": story})
    assert "장표 해설" in html and "IB 반영:" in html and "신규 유입 0건" in html and "<table>" in html
    assert "애널리스트 &amp; 금융전문가 의견" not in html and "[장표 근거 박스]" not in html and "옛 코너" not in html


def test_prompt_tells_model_to_weave_speech_into_articles():
    pr = paper._prompt_all({"day": "d", "cutoff": "2026-12-04 11:00:00", "indices": [], "markets": [], "portfolio": {}, "holdings": [], "narratives": [],
                            "macro": {"briefs": [], "items": [], "watch": []}, "views": [], "videos": [], "calendar": [], "figures": []}, [])
    assert "근거" in pr and "인용" in pr and "반론" in pr and "버리세요" in pr and "목록·코너" in pr
    assert "- analysts:" not in pr and paper.PARTS["desk"]["keys"] == ("chart_brief",)


def test_ui_renders_inline_and_bar():
    js = (ROOT / "app" / "static" / "fin_paper.js").read_text(encoding="utf-8")
    assert "function inlineChart(" in js and "function chartNote(" in js and "function ibBar(" in js and "ppwarn" in js
    assert "<img src=" in js and "<table class=\"ppquotes ppitable\"" in js
    css = (ROOT / "app" / "static" / "fin_daily.css").read_text(encoding="utf-8")
    assert ".ppcnote" in css and ".ppib " in css and ".ppibbar" in css
