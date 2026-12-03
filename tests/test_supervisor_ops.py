"""v60 텔레그램 운영 모드 — 낱말 규칙 의도 분류·티커 찾기·결과 글 모양 (네트워크·LLM 없음)."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import supervisor_ops as OPS  # noqa: E402


def test_regex_intent():
    assert OPS.regex_intent("오늘자 신문 만들어봐")["intent"] == "RUN_NEWS"
    assert OPS.regex_intent("오늘자 신문 만들수 있니")["intent"] == "ASK_GEMINI"     # 묻기만 하면 실행하지 않음
    assert OPS.regex_intent("inbox 리포트 읽어줘")["intent"] == "INGEST_IB"
    r = OPS.regex_intent("MRK 근거 정리해 줘")
    assert r["intent"] == "QUERY_TICKER" and r["ticker"] == "MRK"
    assert OPS.regex_intent("금융 화면에 버튼 하나 추가해 줘")["intent"] == "CODE_TASK"
    assert OPS.regex_intent("금리가 오르면 보험사는?")["intent"] == "ASK_GEMINI"


def test_classify_falls_back_without_gemini(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("Vertex 못 씀")
    monkeypatch.setattr(OPS, "gemini", boom)
    d = OPS.classify("오늘자 신문 만들어봐")
    assert d["intent"] == "RUN_NEWS" and "낱말 규칙" in d["by"]


def test_classify_uses_gemini_json(monkeypatch):
    monkeypatch.setattr(OPS, "gemini", lambda *a, **k: ({"intent": "query_ticker", "ticker": ""}, "vertex:test"))
    d = OPS.classify("nvda 어때")          # 티커가 없으면 질문으로
    assert d["intent"] == "ASK_GEMINI"
    d = OPS.classify("MRK 어때")
    assert d["intent"] == "QUERY_TICKER" and d["ticker"] == "MRK"


def test_find_tickers():
    assert OPS.find_tickers("MRK 와 NVDA, 그리고 005930 · AI CPI") == ["MRK", "NVDA", "005930"]


def test_ib_counts():
    last = {"public": {"ok": [{"made": 2}, {"made": 1}], "errors": [{"feed": "x"}]}, "quotes": {"error": "망가짐"},
            "inbox": {"ok": [{"made": 4}], "errors": []}, "retries": {"done": 0, "failed": 0}}
    made, errs, detail = OPS._ib_counts(last)
    assert made == 7 and errs == 2 and "공개 피드 +3/실패 1" in detail and "IB 인용 실패" in detail


def test_paper_summary_shape():
    view = {"paper": {"day": "2026-12-01", "edition": 30, "cutoff": "2026-12-01 21:00:00", "model": "vertex:google/gemini-3.1-pro-preview",
                      "story": {"headline": "반도체 강세", "lead": "본문", "one_line": "한 줄", "watch": ["CPI", "FOMC"]},
                      "data": {"counts": {"good": 3, "bad": 1, "briefings": 3, "briefings_all": 4}}}}
    s = OPS.paper_summary(view, 5, 1, "공개 피드 +5")
    assert "【1면】 반도체 강세" in s and "근거 카드 +5장" in s and "실패 1건" in s and OPS.WEB in s


def test_ticker_and_health_reports(temp_db):
    from app.modules.evidence import store as EV
    assert "없습니다" in OPS.ticker_report("MRK")
    EV.add_card("Keytruda 매출 성장", "ib_report", tickers=["MRK"], source_name="Goldman", stance="bull", confidence=0.8)
    s = OPS.ticker_report("mrk")
    assert "MRK 근거 카드 최근 1장" in s and "강세 1" in s and "Keytruda" in s
    EV.log_health("ib.public", "error", "타임아웃")
    h = OPS.health_report()
    assert "⚠ ib.public" in h and "재시도 큐" in h and "근거 카드 1장" in h


def test_dev_abbrevs_are_not_tickers():
    assert OPS.find_tickers("DOM 재렌더링, API 와 CSS 고쳐 줘 — MRK AAPL HTML JS") == ["MRK", "AAPL"]


def test_code_priority():
    # 개발 낱말 → 코드 작업 (에크먼·티커가 섞여 있어도)
    d = OPS.code_priority("에크먼 렌즈가 3초 뒤 닫히는 버그 고쳐 줘")
    assert d and d["intent"] == "CODE_TASK"
    assert OPS.ackman_intent("에크먼 렌즈 MRK 분석 화면 버그 고쳐 줘") is None
    assert OPS.ackman_intent("에크먼 렌즈로 MRK 분석해 줘")["intent"] == "ACKMAN"
    # 100자 이상 지시 → 코드 작업
    long = "기업보고서 맨 위에 검색 칸을 두고 티커나 회사 이름으로 찾게 하고, 보고서 대결의 쟁점마다 접고 펴게 하고, " * 2
    assert len(long) >= OPS.CODE_MIN_LEN and OPS.code_priority(long)["intent"] == "CODE_TASK"
    # 짧은 일상 요청·질문은 그대로
    assert OPS.code_priority("MRK 근거 정리해 줘") is None
    assert OPS.code_priority("오늘자 신문 만들어봐") is None
    assert OPS.code_priority("버튼 추가할 수 있니?") is None
    assert OPS.code_priority("금리가 오르면 보험사 이익은 어떻게 되는지 " * 6 + "어때?") is None


def test_classify_code_first_without_gemini(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("개발 지시는 Gemini 를 부르지 않음")
    monkeypatch.setattr(OPS, "gemini", boom)
    d = OPS.classify("폴링 때 DOM 이 다시 그려져 아코디언이 닫힘 — 고쳐 줘")
    assert d["intent"] == "CODE_TASK" and "DOM" in d["task"]
    assert OPS.regex_intent("감독관에 /code 명령어 추가해 줘")["intent"] == "CODE_TASK"


def test_code_task_shape():
    t = OPS.code_task("금융 화면에 근거 카드 개수 배지를 달아 줘")
    assert t["adhoc"] is True and t["id"].startswith("tg_") and "배지" in t["goal"] and t["acceptance"]
