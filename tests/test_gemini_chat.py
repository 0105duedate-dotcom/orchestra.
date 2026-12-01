"""v60 AI 대화창 Gemini 통로 — 모양 바꾸기·스트림 읽기·통로 판정 (네트워크 없음)."""
import json

from app.modules.chat import gemini_chat as G


def test_schema_refs_anyof_and_types():
    s = {"type": "object", "properties": {
        "ticker": {"type": "string", "title": "Ticker", "description": "티커"},
        "limit": {"anyOf": [{"type": "integer", "maximum": 100}, {"type": "null"}], "default": None},
        "tags": {"type": "array", "items": {"$ref": "#/$defs/Tag"}},
        "mode": {"enum": ["a", "b"]},
        "x": {"type": ["number", "null"], "additionalProperties": False},
    }, "required": ["ticker", "nope"], "$defs": {"Tag": {"type": "object", "properties": {"name": {"type": "string"}}}}}
    out = G.to_schema(s)
    assert out["type"] == "OBJECT" and out["required"] == ["ticker"]
    p = out["properties"]
    assert p["ticker"]["type"] == "STRING" and p["ticker"]["description"] == "티커"
    assert p["limit"]["type"] == "INTEGER" and p["limit"]["nullable"] is True and p["limit"]["maximum"] == 100
    assert p["tags"]["items"]["properties"]["name"]["type"] == "STRING"
    assert p["mode"] == {"type": "STRING", "enum": ["a", "b"]}
    assert p["x"]["type"] == "NUMBER" and p["x"]["nullable"] is True and "additionalProperties" not in p["x"]


def test_tools_skip_empty_params():
    t = G.to_tools([{"type": "function", "function": {"name": "a", "description": "d", "parameters": {"type": "object", "properties": {}}}},
                    {"type": "function", "function": {"name": "b", "parameters": {"type": "object", "properties": {"q": {"type": "string"}}}}}])
    decl = t[0]["functionDeclarations"]
    assert "parameters" not in decl[0] and decl[1]["parameters"]["properties"]["q"]["type"] == "STRING"


def test_contents_roles_tool_round_trip():
    msgs = [{"role": "system", "content": "지시"}, {"role": "user", "content": "MRK 근거?"},
            {"role": "assistant", "content": "찾아볼게요", "tool_calls": [
                {"id": "c1", "type": "function", "function": {"name": "get_evidence_by_ticker", "arguments": '{"ticker": "MRK"}'}, "thought_signature": "SIG"},
                {"id": "c2", "type": "function", "function": {"name": "get_pipeline_health", "arguments": "{}"}}]},
            {"role": "tool", "tool_call_id": "c1", "content": "카드 3장"},
            {"role": "tool", "tool_call_id": "c2", "content": "정상"}]
    sysi, contents = G.to_contents(msgs)
    assert sysi["parts"][0]["text"] == "지시"
    assert [c["role"] for c in contents] == ["user", "model", "user"]
    model_parts = contents[1]["parts"]
    assert model_parts[1]["functionCall"] == {"name": "get_evidence_by_ticker", "args": {"ticker": "MRK"}}
    assert model_parts[1]["thoughtSignature"] == "SIG" and "thoughtSignature" not in model_parts[2]
    resp = contents[2]["parts"]
    assert resp[0]["functionResponse"]["name"] == "get_evidence_by_ticker" and resp[1]["functionResponse"]["name"] == "get_pipeline_health"


def test_body_min_tokens_and_tool_choice():
    b = G.body_for([{"role": "user", "content": "hi"}], [{"type": "function", "function": {"name": "a", "parameters": {}}}], 1000, "none")
    assert b["generationConfig"]["maxOutputTokens"] == 8192
    assert b["toolConfig"]["functionCallingConfig"]["mode"] == "NONE"


def test_read_sse_text_calls_usage():
    lines = [
        "data: " + json.dumps({"candidates": [{"content": {"parts": [{"text": "생각", "thought": True}, {"text": "안녕"}]}}]}),
        "",
        "data: " + json.dumps({"candidates": [{"content": {"parts": [{"text": "하세요"},
                                                                       {"functionCall": {"name": "f", "args": {"a": 1}}, "thoughtSignature": "S1"}]},
                                               "finishReason": "STOP"}],
                               "usageMetadata": {"promptTokenCount": 10, "candidatesTokenCount": 5, "thoughtsTokenCount": 7}}),
    ]
    seen = []
    r = G.read_sse(lines, seen.append, None)
    assert r["text"] == "안녕하세요" and seen[-1] == "안녕하세요"
    assert r["finish"] == "tool_calls" and r["tool_calls"][0]["function"]["name"] == "f"
    assert json.loads(r["tool_calls"][0]["function"]["arguments"]) == {"a": 1} and r["tool_calls"][0]["thought_signature"] == "S1"
    assert r["usage"] == {"prompt_tokens": 10, "completion_tokens": 12}


def test_read_sse_max_tokens_and_stop():
    r = G.read_sse(["data: " + json.dumps({"candidates": [{"content": {"parts": [{"text": "x"}]}, "finishReason": "MAX_TOKENS"}]})], None, None)
    assert r["finish"] == "length"
    r = G.read_sse(["data: {}"], None, lambda: True)
    assert r["stopped"] is True


def test_provider_kind_and_gating(monkeypatch):
    from app.modules.chat import providers as P
    monkeypatch.setenv("ENABLE_VERTEX", "false")
    monkeypatch.delenv("GEMINI_PAID_API_KEY", raising=False)
    assert P.kind("google_vertex") == "vertex" and P.kind("openrouter") is None
    assert P.has_key("google_vertex") is False          # 스위치가 꺼지면 드롭다운에서 '키 없음'
    assert P.auto_ok("google_vertex") is False and P.auto_ok("openrouter") is True
    try:
        G.stream("vertex", "google/gemini-3.1-pro-preview", [{"role": "user", "content": "hi"}])
        assert False, "꺼진 스위치에서 불리면 안 됨"
    except P.ProviderError as e:
        assert e.status == 402


def test_seed_gemini_models_once(tmp_path, monkeypatch, temp_db):
    from app.core import db
    from app.modules.chat import models as M
    db.init_db(temp_db)
    monkeypatch.setattr(M, "_flags_path", lambda: tmp_path / "ai_seeded.json")   # 실제 data/ai_seeded.json 을 건드리지 않게
    keys = M.seed_gemini(force=True)
    assert "google_vertex:google/gemini-3.1-pro-preview" in keys
    labels = {m["key"]: m["label"] for m in M.my_models(include_off=True)}
    assert labels["google_fast:google/gemini-3.8-flash"] == "Gemini 3.8 Flash (Vertex / Paid)"
    assert M.seed_gemini() == []   # 두 번째는 넣지 않음
