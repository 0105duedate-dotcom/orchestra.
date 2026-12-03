"""v65 Gemini 4 전 모델 — 드롭다운 시딩 · 단가 · 추론 깊이 · Jev 제외 (네트워크 없음)."""
import json

import pytest

from app.core import google_spend as GS
from app.modules.chat import gemini_chat as G
from app.modules.chat import vertex as V

G4 = ["gemini-4-neon", "gemini-4-argon", "gemini-4-hydrogen", "gemini-4-carbon"]


def test_prices_per_million():
    assert GS.price("gemini-4-neon")[:2] == (3.0, 15.0)
    assert GS.price("gemini-4-argon")[:2] == (4.0, 20.0)
    assert GS.price("gemini-4-hydrogen")[:2] == (1.5, 7.5)
    assert GS.price("gemini-4-carbon")[:2] == (4.0, 20.0)
    assert GS.usd("gemini-4-neon", 1_000_000, 1_000_000) == pytest.approx(18.0)
    assert GS.price("gemini-3.1-pro-preview")[:2] == (2.0, 12.0)          # 옛 단가는 그대로


def test_spend_caps_unchanged(monkeypatch):
    for k in ("VERTEX_DAY_USD", "VERTEX_BUDGET_USD", "VERTEX_UNTIL", "YT_PAID_MONTH_USD"):
        monkeypatch.delenv(k, raising=False)
    c = GS.caps()
    assert c["vertex"] == {"total": 270.0, "day": 6.0, "until": "2027-02-28"} and c["yt_paid"]["month"] == 10.0


def test_gemini4_kept_out_of_default_order(monkeypatch):
    monkeypatch.setenv("VERTEX_MODELS", "gemini-4-neon,gemini-3.1-pro-preview,gemini-3-pro-preview,gemini-2.5-pro")
    assert V.live_models() == ["gemini-3.1-pro-preview", "gemini-3-pro-preview", "gemini-2.5-pro"]
    assert all(V.explicit_only(m) for m in G4) and not V.explicit_only("gemini-3.1-pro-preview")


def test_thinking_config_only_for_new_generations():
    assert V.thinking_config("gemini-4-neon", "high") == {"thinkingLevel": "high"}
    assert V.thinking_config("gemini-3.1-pro-preview", "medium") == {"thinkingLevel": "medium"}
    assert V.thinking_config("gemini-2.5-pro", "high") is None
    assert V.thinking_config("gemini-4-neon", "extreme") is None


def test_chat_thinking_level_medium_vs_high(monkeypatch):
    monkeypatch.delenv("GEMINI4_THINKING", raising=False)
    assert G.thinking_level([{"role": "user", "content": "안녕, 오늘 날씨 어때?"}]) == "medium"
    assert G.thinking_level([{"role": "user", "content": "NVDA 심층 분석해줘"}]) == "high"
    tool_turn = [{"role": "user", "content": "넷플릭스는?"},
                 {"role": "assistant", "content": "", "tool_calls": [{"id": "c", "function": {"name": "run_ackman_analysis", "arguments": "{}"}}]},
                 {"role": "tool", "tool_call_id": "c", "name": "run_ackman_analysis", "content": "{}"}]
    assert G.thinking_level(tool_turn) == "high"
    monkeypatch.setenv("GEMINI4_THINKING", "low")
    assert G.thinking_level([{"role": "user", "content": "심층"}]) == "low"


def test_with_thinking_adds_and_keeps_tokens():
    b = G.body_for([{"role": "user", "content": "hi"}], None, 100, "auto")
    b2 = G.with_thinking(b, "gemini-4-carbon", "medium")
    assert b2["generationConfig"]["thinkingConfig"] == {"thinkingLevel": "medium"}
    assert b2["generationConfig"]["maxOutputTokens"] >= 8192 and "thinkingConfig" not in b["generationConfig"]
    assert G.with_thinking(b, "gemini-2.5-pro", "high") is b


def test_stream_sends_thinking_and_falls_back_to_31_pro(monkeypatch):
    """Gemini 4 Neon 이 없어졌으면(404) VERTEX_MODELS 순서(3.1 Pro)로 — 첫 요청에는 thinkingLevel, 대체 모델 장부에 금액."""
    from app.modules.chat import providers as P
    monkeypatch.setattr(V, "ready", lambda: (True, ""))
    monkeypatch.setattr(V, "_token", lambda: "tok")
    monkeypatch.setattr(V, "project", lambda: "p")
    monkeypatch.setenv("VERTEX_MODELS", "gemini-3.1-pro-preview,gemini-3-pro-preview,gemini-2.5-pro")
    monkeypatch.setattr(GS, "allow", lambda lane: (True, ""))
    added = []
    monkeypatch.setattr(GS, "add", lambda lane, model, i, o, what="": added.append((lane, model)) or 0.01)
    V._GONE.clear()
    sent = []

    def fake_post(url, headers, body, timeout_s, on_text, stop_check):
        sent.append((url, json.loads(json.dumps(body))))
        if "gemini-4-neon" in url:
            raise P.ProviderError("Gemini 404: not found", 404)
        return {"text": "답", "tool_calls": [], "finish": "stop", "stopped": False, "usage": {"prompt_tokens": 10, "completion_tokens": 5}}
    monkeypatch.setattr(G, "_post_stream", fake_post)
    r = G.stream("vertex", "google/gemini-4-neon", [{"role": "user", "content": "AAPL 깊이 분석해줘"}])
    assert r["text"] == "답" and r["usage"]["google_model"] == "gemini-3.1-pro-preview"
    assert sent[0][1]["generationConfig"]["thinkingConfig"] == {"thinkingLevel": "high"}
    assert "gemini-4-neon" in sent[0][0] and "gemini-3.1-pro-preview" in sent[1][0]
    assert added == [("vertex", "gemini-3.1-pro-preview")]
    V._GONE.clear()


def test_gemini4_greyed_when_vertex_off(monkeypatch):
    from app.modules.chat import providers as P
    monkeypatch.setenv("ENABLE_VERTEX", "false")
    assert P.has_key("google_vertex") is False and P.auto_ok("google_vertex") is False
    with pytest.raises(P.ProviderError) as e:
        G.stream("vertex", "google/gemini-4-hydrogen", [{"role": "user", "content": "hi"}])
    assert e.value.status == 402


def test_seed_adds_gemini4_once_even_after_old_seed(tmp_path, monkeypatch, temp_db):
    from app.core import db
    from app.modules.chat import models as M
    db.init_db(temp_db)
    monkeypatch.setattr(M, "_flags_path", lambda: tmp_path / "ai_seeded.json")
    M.mark_seeded("ai_models:gemini")                      # 예전(v60) 세 모델은 이미 넣은 사용자
    keys = M.seed_gemini()
    assert keys == [f"google_vertex:google/{m}" for m in G4]
    labels = {m["key"]: m["label"] for m in M.my_models(include_off=True)}
    assert labels["google_vertex:google/gemini-4-neon"] == "Gemini 4 Neon (Vertex)"
    assert labels["google_vertex:google/gemini-4-carbon"] == "Gemini 4 Carbon (Vertex)"
    assert M.seed_gemini() == []


def test_conductor_vertex_lane_excludes_gemini4(monkeypatch):
    monkeypatch.setenv("VERTEX_MODELS", "gemini-4-neon,gemini-3.1-pro-preview")
    from app.modules.chat import conductor as C
    monkeypatch.setattr(V, "ready", lambda: (True, ""))
    assert "ackman.analysis" in C.TASKS and "ackman.filter" in C.TASKS
    assert [m for m in V.live_models()[:2]] == ["gemini-3.1-pro-preview"]
