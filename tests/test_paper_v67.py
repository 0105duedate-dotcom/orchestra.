"""v68 아침 신문 개편 — 11:00 · Gemini 4 Neon 조판 · 장표 근거 박스 · 애널리스트 & 금융전문가 의견 · 말말말 제거 (네트워크·유료 API 없음)."""
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from app.core import google_spend as GS
from app.modules.chat import vertex as V
from app.modules.cloud import delivery
from app.modules.finance import paper, paper_desk

ROOT = Path(__file__).resolve().parents[1]


# ---------------------------------------------------------------- 1) 시각

def test_paper_time_default_and_env(monkeypatch):
    monkeypatch.delenv("MORNING_PAPER_TIME", raising=False)
    assert paper_desk.paper_time() == (11, 0) and paper_desk.time_label() == "11:00"
    monkeypatch.setenv("MORNING_PAPER_TIME", "10:30")
    assert paper_desk.paper_time() == (10, 30)
    monkeypatch.setenv("MORNING_PAPER_TIME", "25:99")
    assert paper_desk.paper_time() == (11, 0)


def test_due_waits_until_11_and_wakes_at_11(monkeypatch):
    monkeypatch.delenv("MORNING_PAPER_TIME", raising=False)
    monkeypatch.setattr(paper, "_kst", lambda: datetime(2026, 12, 4, 10, 59, 0))
    assert paper.due() is False
    assert 0 < paper.seconds_to_next() <= 90          # 11:00:20 까지
    monkeypatch.setattr(paper, "_kst", lambda: datetime(2026, 12, 4, 9, 0, 0))
    assert paper.due() is False                        # 옛 9시에는 더 이상 내지 않음
    assert abs(paper.seconds_to_next() - (2 * 3600 + 20)) < 2


def test_cloud_delivery_late_hour_and_scheduler_cron():
    assert delivery.late_hour() == 13
    sh = (ROOT / "deploy" / "gcp" / "deploy_runjob.sh").read_text(encoding="utf-8")
    assert 'RUNJOB_SCHEDULE:-0 11 * * *' in sh and 'Asia/Seoul' in sh


# ---------------------------------------------------------------- 2) 조판 모델

def test_vertex_write_uses_neon_medium_8192(monkeypatch):
    monkeypatch.setattr(V, "ready", lambda: (True, ""))
    seen = []

    def fake(prompt, rule="", **kw):
        seen.append(kw)
        return {"headline": "x"}, {"model": f"vertex:google/{kw['models_first'][0]}", "usd": 0.01}
    monkeypatch.setattr(V, "generate", fake)
    body, use = paper_desk.vertex_write("p", max_tokens=7000, what="t")
    assert body == {"headline": "x"} and use["model"] == "vertex:google/gemini-4-neon"
    kw = seen[0]
    assert kw["models_first"] == ["gemini-4-neon"] and kw["strict"] is True
    assert kw["thinking_level"] == "medium" and kw["max_tokens"] >= 8192


def test_vertex_write_falls_back_to_31_pro(monkeypatch):
    monkeypatch.setattr(V, "ready", lambda: (True, ""))
    calls = []

    def fake(prompt, rule="", **kw):
        calls.append(kw["models_first"][0])
        if kw["models_first"][0] == "gemini-4-neon":
            raise V.VertexError("Vertex gemini-4-neon 503: busy", 503)
        return {"lead": "y"}, {"model": "vertex:google/gemini-3.1-pro-preview"}
    monkeypatch.setattr(V, "generate", fake)
    _, use = paper_desk.vertex_write("p", max_tokens=100, what="t")
    assert calls == ["gemini-4-neon", "gemini-3.1-pro-preview"] and "3.1-pro" in use["model"]


def test_vertex_write_off_when_vertex_disabled(monkeypatch):
    monkeypatch.setenv("ENABLE_VERTEX", "false")
    with pytest.raises(RuntimeError):
        paper_desk.vertex_write("p", max_tokens=100, what="t")


def test_neon_cost_goes_to_spend_ledger(monkeypatch):
    """진짜 vertex.generate 를 가짜 HTTP 로 — 장부에 Neon 단가($3/$15 per 1M)로 적힘."""
    import httpx
    monkeypatch.setattr(V, "ready", lambda: (True, ""))
    monkeypatch.setattr(V, "_token", lambda: "tok")
    monkeypatch.setattr(V, "project", lambda: "proj")

    class R:
        status_code = 200
        text = ""

        def json(self):
            return {"candidates": [{"content": {"parts": [{"text": '{"lead": "ok"}'}]}, "finishReason": "STOP"}],
                    "usageMetadata": {"promptTokenCount": 100_000, "candidatesTokenCount": 10_000}}
    sent = {}

    def post(url, json=None, **kw):
        sent["url"], sent["body"] = url, json
        return R()
    monkeypatch.setattr(httpx, "post", post)
    before = GS.spent("vertex")
    body, use = paper_desk.vertex_write("글", max_tokens=100, what="아침 신문 테스트")
    assert body == {"lead": "ok"} and "gemini-4-neon" in sent["url"]
    cfg = sent["body"]["generationConfig"]
    assert cfg["maxOutputTokens"] >= 8192 and cfg["thinkingConfig"] == {"thinkingLevel": "medium"}
    assert GS.spent("vertex") - before == pytest.approx(0.3 + 0.15, abs=1e-4)


# ---------------------------------------------------------------- 3) 신문 재료·기사

def _data(**extra):
    d = {"day": "2026-12-04", "cutoff": "2026-12-04 11:00:00", "since": "2026-12-03 11:00:00", "indices": [], "markets": [], "portfolio": {},
         "holdings": [{"symbol": "MSFT", "name": "마이크로소프트", "market": "US", "etf": False, "sessions": [], "n_good": 0, "n_bad": 0}],
         "narratives": [], "narr_life": None, "macro": {"briefs": [], "items": [], "watch": []}, "views": [], "videos": [], "calendar": [],
         "figures": [], "heatmap": None,
         "briefing": {"quotes": {"body": {"quotes": [{"who": "Reddit 사용자", "quote": "QUOTE_SHOULD_NOT_APPEAR", "ko": "말말말 문장", "stance": "낙관"}]}},
                      "experts": {"body": {"voices": [{"who": "누군가", "said": "EXPERT_SHOULD_NOT_APPEAR", "stance": "중립"}]}}},
         "chart_cards": [{"id": "ev:1", "kind": "news_quote", "kind_ko": "IB 인용 레이더", "source": "Goldman Sachs", "title": "", "claim": "MSFT 목표가 상향",
                          "numbers": ["목표가: 600"], "tickers": ["MSFT"], "stance": "bull", "theme": None, "as_of": "2026-12-03", "at": "2026-12-04 08:00:00", "url": None},
                         {"id": "ytc:2", "kind": "yt_chart", "kind_ko": "유튜브 우선 채널 장표", "source": "위폴 영상 화면", "title": "미국 10년물 금리", "claim": "금리 하락",
                          "numbers": [], "tickers": [], "stance": "neutral", "theme": "거시", "as_of": None, "at": "2026-12-04 08:00:00", "url": None}],
         "analysts": {"hours": 24, "rows": [{"id": "an:1", "who": "Bill Ackman", "org": "Pershing Square", "kind": "투자 대가", "target": "시장", "view": "Long",
                                             "action": "", "numbers": "–", "logic": "미국 소비가 버틴다", "source": "에크먼 코퍼스", "at": None, "url": None}]}}
    d.update(extra)
    return d


def test_brief_has_charts_and_analysts_but_no_quotes():
    text = paper._brief(_data())
    assert "[장표 근거" in text and "id ev:1" in text and "발언 재료" in text and "Bill Ackman" in text
    assert "발언 그대로" not in text and "QUOTE_SHOULD_NOT_APPEAR" not in text and "EXPERT_SHOULD_NOT_APPEAR" not in text
    for part in paper.PARTS:
        pr = paper._prompt(_data(), part)
        assert "발언 그대로" not in pr and "QUOTE_SHOULD_NOT_APPEAR" not in pr
        assert "- analysts:" not in pr and '"analysts"' not in pr          # v70: 의견 코너는 스키마에서 빠짐
    desk = paper._prompt(_data(), "desk")
    assert "- chart_brief:" in desk and "id ev:1" in desk
    for part in ("front", "night", "biz", "econ"):                         # v70: 발언 재료는 기사를 쓰는 면마다 — 본문에 녹이라고
        assert "Bill Ackman" in paper._prompt(_data(), part)


def test_write_story_neon_first_with_boxes_and_new_corner(monkeypatch):
    long = "가나다라마바사 아자차카타파하. " * 120

    def fake_vw(prompt, *, max_tokens, what):
        assert max_tokens >= 8192
        if "장표 해설" in what:   # v70 장표 해설 한 번
            return {"notes": []}, {"model": "vertex:google/gemini-4-neon"}
        return {"headline": "머리", "lead": long, "one_line": "한 줄", "watch": [], "figures": [], "wallstreet": {"title": "월가", "body": long},
                "market_map": None, "companies": [{"symbol": "MSFT", "title": "마소", "body": long}], "sectors": [], "macro": {"title": "경제", "body": long},
                "broadcast": None, "chart_brief": {"title": "장표", "body": long, "picks": [{"id": "ytc:2", "place": "macro", "why": "금리"}]},
                "analysts": {"title": "의견", "body": long}}, {"model": "vertex:google/gemini-4-neon"}
    monkeypatch.setattr(paper_desk, "vertex_write", fake_vw)
    from app.modules.youtube import textllm

    def no_free(*a, **k):
        raise AssertionError("Neon 이 충분히 썼으면 무료 통로를 부르지 않음")
    monkeypatch.setattr(textllm, "text_llm", no_free)
    story, model, err = paper.write_story(_data())
    assert story and err is None and "gemini-4-neon" in model
    assert story["chart_brief"]["title"] == "장표" and "analysts" not in story   # v70: 모델이 옛 칸을 써 와도 싣지 않음
    assert "ev:1" in story["boxes"]["company:MSFT"] and "ytc:2" in story["boxes"]["macro"] and story["boxes"].get("lead")
    assert story["inline"]["company:MSFT"] and all(s.get("note") for xs in story["inline"].values() for s in xs)


def test_write_story_falls_back_to_free_llm(monkeypatch):
    def vw_fail(*a, **k):
        raise RuntimeError("Vertex 건너뜀: ENABLE_VERTEX=false")
    monkeypatch.setattr(paper_desk, "vertex_write", vw_fail)
    from app.modules.youtube import textllm
    long = "자유 통로 글입니다. " * 200

    def free(prompt, **kw):
        assert kw["task"] == "finance.paper"
        return {"headline": "h", "lead": long, "one_line": "o", "watch": [], "figures": [], "wallstreet": None, "market_map": None,
                "companies": [], "sectors": [], "macro": None, "broadcast": None, "chart_brief": None, "analysts": None}, {"model": "free:x"}
    monkeypatch.setattr(textllm, "text_llm", free)
    story, model, _ = paper.write_story(_data())
    assert story and model == "free:x"


# ---------------------------------------------------------------- 4) 재료 모으기 (임시 DB)

def test_chart_cards_and_analysts_from_db():
    from app.modules.evidence import store as ev
    ev.add_card("Goldman raises MSFT target", "news_quote", tickers=["MSFT"], source_name="Goldman Sachs",
                metrics={"ib": "Goldman Sachs", "action": "raises", "target": 600, "target_from": 550}, stance="bull", source_url_or_path="https://x/1")
    ev.add_card("Fed cut odds chart", "ib_report", tickers=[], source_name="Morgan Stanley PDF", metrics={"fed_cut_prob": "70%"}, source_url_or_path="C:/inbox/a.pdf")
    ev.add_card("just an opinion", "youtube", tickers=["AAPL"], source_name="채널", metrics={})
    now = datetime.now() + timedelta(minutes=5)
    cutoff = now.strftime("%Y-%m-%d %H:%M:%S")
    since = (now - timedelta(hours=24)).strftime("%Y-%m-%d %H:%M:%S")
    cc = paper_desk.chart_cards(since, cutoff, {"MSFT"}, now=now)
    claims = [c["claim"] for c in cc]
    assert claims[0] == "Goldman raises MSFT target" and "Fed cut odds chart" in claims and "just an opinion" not in claims
    assert any("목표가: 600" in n for n in cc[0]["numbers"])
    bf = {"quotes": {"body": {"quotes": [{"who": "Bill Ackman", "org": "Pershing Square", "quote": "I am long on $10 bn", "ko": "롱", "tone": "호재", "n": 1},
                                         {"who": "Random Redditor", "quote": "to the moon", "ko": "달까지", "tone": "호재", "n": 2}]},
                     "sources": [{"n": 1, "url": "https://x/a"}]}}
    an = paper_desk.analysts(cutoff, bf, now=now)
    who = [r["who"] for r in an["rows"]]
    assert "Bill Ackman" in who and "Random Redditor" not in who and "Goldman Sachs" in who
    gs = next(r for r in an["rows"] if r["who"] == "Goldman Sachs")
    assert gs["view"] == "Long" and "목표가: 600" in gs["numbers"] and gs["target"] == "MSFT"


def test_window_monday_72h():
    assert paper_desk.window_hours(datetime(2026, 12, 7, 11)) == 72      # 월요일
    assert paper_desk.window_hours(datetime(2026, 12, 8, 11)) == 24
    assert paper_desk.view_of("bear") == "Short" and paper_desk.view_of("neutral", "downgrade") == "Short" and paper_desk.view_of("중립") == "Neutral"


# ---------------------------------------------------------------- 5) 클라우드 HTML

def test_cloud_html_has_boxes_and_analysts_no_quotes():
    d = _data()
    st = {"headline": "머리", "lead": "본문", "companies": [{"symbol": "MSFT", "title": "t", "body": "b"}], "macro": {"title": "m", "body": "mb"},
          "chart_brief": {"title": "장표", "body": "브리핑"}, "analysts": {"title": "의견", "body": "의견 글"},
          "boxes": {"company:MSFT": ["ev:1"], "macro": ["ytc:2"], "lead": ["ev:1"]}}
    html = delivery.render_html(row={"day": "2026-12-04", "edition": 3, "cutoff": "2026-12-04 11:00:00", "model": "vertex:google/gemini-4-neon", "data": d, "story": st})
    assert html.count("[장표 근거 박스]") >= 4      # 1면 · 기업 · 경제 · 장표 브리핑 (v70 전 호 — story.inline 없음)
    assert "애널리스트 &amp; 금융전문가 의견" not in html     # v70: 의견 코너는 옛 호에서도 싣지 않음
    assert "말말말" not in html and "QUOTE_SHOULD_NOT_APPEAR" not in html


def test_ui_template_dropped_voices():
    js = (ROOT / "app" / "static" / "fin_paper.js").read_text(encoding="utf-8")
    assert "function voices(" not in js and "말말말 <small>" not in js
    assert "an = analystsCorner(" not in js and "an = \"\"" in js          # v70: 의견 코너를 그리지 않음
    assert "[장표 근거 박스]" in js and "장표 해설" in js and "ibBar(D, S)" in js and "inlineChart" in js
