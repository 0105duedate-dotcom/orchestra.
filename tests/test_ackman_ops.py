"""v65 텔레그램 에크먼 명령 — 의도 · 결과 글 · 서버가 꺼졌을 때 직접 처리 (네트워크·LLM 없음)."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import supervisor_ops as OPS  # noqa: E402


def test_ackman_intent():
    assert OPS.ackman_intent("에크먼 렌즈로 NFLX 분석해줘") == {"intent": "ACKMAN", "ticker": "NFLX"}
    assert OPS.ackman_intent("애크먼이라면 HLT 어때?")["ticker"] == "HLT"
    assert OPS.ackman_intent("NFLX 근거 정리") is None
    assert OPS.ackman_intent("에크먼 요즘 뭐해?") is None


def test_ackman_text_shape():
    a = {"ticker": "CMG", "verdict": "Long", "conviction": 0.8, "score": {"Pass": 6, "Watch": 1, "Fail": 1}, "summary_ko": "요약",
         "principles": [{"title": "단순·예측 가능성", "grade": "Pass", "reason": "이유"}, {"title": "밸류에이션", "grade": "Fail", "reason": "비쌈"}],
         "catalysts": [{"what": "신규 매장"}], "ackman_parallels": [{"case": "치폴레 2016", "lesson": "경영진"}],
         "kill_switch": [{"condition": "동일점 매출 역성장"}], "model": "vertex:google/gemini-4-neon", "created_at": "2026-12-03 20:00:00"}
    t = OPS.ackman_text(a)
    assert "CMG 에크먼 렌즈 — Long" in t and "✅ 단순·예측 가능성" in t and "❌ 밸류에이션" in t
    assert "킬 스위치" in t and "매매 결정이 아닙니다" in t


def test_ackman_report_bad_ticker():
    assert "티커를 함께" in OPS.ackman_report("")


def test_ackman_add_local_when_server_down(monkeypatch, temp_db):
    from app.core import db
    from app.modules.ackman import llm as L
    db.init_db(temp_db)
    monkeypatch.setattr(OPS, "server_up", lambda: False)
    monkeypatch.setattr(L, "light_json", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("막힘")))
    out = OPS.ackman_add("Pershing Square added to its Alphabet stake; stock looks cheap on earnings.")
    assert out.startswith("📥 에크먼 코퍼스 #") and "규칙으로 저장" in out
    assert "넣을 것을" in OPS.ackman_add("")
