"""AI 대화창의 Gemini 통로 (v60, 병철 2026-12-01 '00 AI 대화 드롭다운에 제미나이를 — 별도 챗봇 없이').

다른 모델과 똑같은 길(ai_engine._run → providers.stream)을 탄다. 그래서 같은 대화·앞 내용·지시문·orchestra 압축본(digest)·도구를 그대로 쓴다.
여기서는 OpenAI 모양(messages · tools · tool_calls) ↔ Gemini 모양(contents · functionDeclarations · functionCall)만 바꿔 준다.

통로 세 가지 (config/ai_providers.json providers 의 kind):
  vertex     : Gemini 3.1 Pro (Vertex) — ENABLE_VERTEX 가 켜져 있을 때만. 404(없어진 모델)면 VERTEX_MODELS 순서(3.1 → 3 → 2.5 Pro)로.
  gemini_fast: Gemini Flash (3.8 → 3.5 → 2.5, 없어진 모델은 건너뜀) — Vertex 가 되면 Vertex, 아니면 AI Studio 유료 키(GEMINI_PAID_API_KEY).
  gemini_cli : 노트북의 `gemini -p` (Google AI Pro 구독) — 도구 없이 글만.
돈: 부르기 전에 google_spend.allow(갈래), 끝나면 google_spend.add(갈래, 모델, 토큰) — Jev 의 Vertex 통로·유튜브 유료 키와 같은 장부·상한
    (Vertex 하루 $6 · 전체 $270 · 2027-02-28 꺼짐 / 유료 키 매달 $10). 대화창 '다른 모델 월 한도'(OpenRouter 달러)에는 넣지 않는다(cost 0 으로 알림).
답 길이는 최소 8192 토큰 (생각 토큰 몫).

v65 (병철 2026-12-03 'Gemini 4 전 모델을 00 AI 대화 드롭다운에'): Gemini 4 Neon · Argon · Hydrogen · Carbon (Vertex) 를 같은 vertex 통로로.
  · ENABLE_VERTEX=false 면 3.1 Pro 와 똑같이 '키 없음'(회색) — providers.has_key → kind_ready('vertex').
  · Jev 자동 고르기에는 안 들어감 (google_vertex 통로가 manual_only + vertex.live_models 가 gemini-4-* 를 뺌). 크레딧 보호.
  · 추론 깊이(thinkingLevel): 일반 대화 medium, 심층 분석(병철 말에 '심층·깊이·분석해·deep' 등, 또는 에크먼 분석 도구 결과가 오간 차례) high.
    모델이 thinkingLevel 을 거부하면(400) 빼고 한 번 더. 없어진 모델(404)이면 VERTEX_MODELS 순서(3.1 Pro …)로.
  · 금액은 vertex 장부 그대로 (단가 core/google_spend PRICES — neon $3/$15 · argon $4/$20 · hydrogen $1.5/$7.5 · carbon $4/$20).
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time
from typing import Any, Callable, Optional

MIN_OUT = 8192
STUDIO_BASE = "https://generativelanguage.googleapis.com/v1beta/models"
PAID_ENV = "GEMINI_PAID_API_KEY"
FAST_CHAIN = ["gemini-3.8-flash", "gemini-3.5-flash", "gemini-2.5-flash"]   # 2026-12: 2.5 Flash 는 새 사용자에게 닫힘(404) → 최신 Flash 부터
GEMINI4 = ["gemini-4-neon", "gemini-4-argon", "gemini-4-hydrogen", "gemini-4-carbon"]   # v65 드롭다운 (명시 호출 전용)
CHAT_THINKING = "medium"     # v65 일반 대화
DEEP_THINKING = "high"       # v65 심층 분석
_DEEP_WORDS = re.compile(r"심층|깊이|깊게|자세히 분석|분석해|분석 해|따져|딥다이브|deep\s*dive|in[- ]depth|thorough|run_ackman_analysis|에크먼|애크먼|ackman",
                         re.I)
SIG_SKIP = "skip_thought_signature_validator"   # Gemini 3 가 함수 부르기 앞에 요구하는 서명 — 기록이 없을 때 쓰는 공식 대체값
_TYPES = {"string": "STRING", "number": "NUMBER", "integer": "INTEGER", "boolean": "BOOLEAN", "array": "ARRAY", "object": "OBJECT"}
_KEEP = ("description", "enum", "format", "minimum", "maximum", "minItems", "maxItems", "minLength", "maxLength", "pattern", "title")


def _err(msg: str, status: Optional[int] = None):
    from app.modules.chat.providers import ProviderError
    return ProviderError(msg, status)


# ---------------------------------------------------------------- 쓸 수 있나
def kind_ready(kind: str) -> tuple[bool, str]:
    try:
        from app.modules.chat import vertex as V
        vok, vwhy = V.ready()
    except Exception as e:   # noqa: BLE001
        vok, vwhy = False, str(e)
    if kind == "vertex":
        return vok, vwhy
    if kind == "gemini_fast":
        if vok:
            return True, ""
        if (os.environ.get(PAID_ENV) or "").strip():
            from app.core import google_spend as GS
            ok, why = GS.allow("yt_paid")
            return ok, why
        return False, f"Vertex 불가({vwhy}) · {PAID_ENV} 없음"
    if kind == "gemini_cli":
        return (True, "") if cli_path() else (False, "gemini CLI 가 이 노트북에 없음 (npm i -g @google/gemini-cli 후 gemini 로 한 번 로그인)")
    return False, f"모르는 Gemini 통로 {kind}"


def cli_path() -> Optional[str]:
    return shutil.which("gemini") or shutil.which("gemini.cmd")


# ---------------------------------------------------------------- 모양 바꾸기
def to_schema(s: Any, root: Optional[dict] = None, depth: int = 0) -> dict:
    """JSON Schema(MCP 도구 인자) → Gemini Schema(OpenAPI 부분집합). 모르는 칸은 버리고, $ref 는 풀고, ['string','null'] 은 nullable."""
    if not isinstance(s, dict) or depth > 12:
        return {"type": "STRING"}
    root = root or s
    if "$ref" in s:
        ref = str(s["$ref"]).split("/")[-1]
        tgt = (root.get("$defs") or root.get("definitions") or {}).get(ref)
        return to_schema(tgt, root, depth + 1) if tgt else {"type": "OBJECT"}
    for k in ("anyOf", "oneOf"):
        if isinstance(s.get(k), list):
            opts = [o for o in s[k] if not (isinstance(o, dict) and o.get("type") == "null")]
            base = to_schema(opts[0] if opts else {"type": "string"}, root, depth + 1)
            if len(opts) < len(s[k]):
                base["nullable"] = True
            if s.get("description") and "description" not in base:
                base["description"] = s["description"]
            return base
    if isinstance(s.get("allOf"), list) and s["allOf"]:
        return to_schema(s["allOf"][0], root, depth + 1)
    t = s.get("type")
    out: dict = {}
    if isinstance(t, list):
        nn = [x for x in t if x != "null"]
        if len(nn) < len(t):
            out["nullable"] = True
        t = nn[0] if nn else "string"
    if not t:
        t = "object" if "properties" in s else "array" if "items" in s else "string"
    out["type"] = _TYPES.get(str(t).lower(), "STRING")
    for k in _KEEP:
        if k in s and s[k] is not None:
            out[k] = s[k]
    if "enum" in out:
        out["enum"] = [str(x) for x in out["enum"] if x is not None]
        out["type"] = "STRING"
    if "format" in out and out["format"] not in ("enum", "date-time", "int32", "int64", "float", "double"):
        out.pop("format")
    if out["type"] == "OBJECT":
        props = s.get("properties") or {}
        if props:
            out["properties"] = {k: to_schema(v, root, depth + 1) for k, v in props.items()}
            req = [r for r in (s.get("required") or []) if r in props]
            if req:
                out["required"] = req
    elif out["type"] == "ARRAY":
        out["items"] = to_schema(s.get("items") or {"type": "string"}, root, depth + 1)
    return out


def to_tools(tools: Optional[list[dict]]) -> Optional[list[dict]]:
    decls = []
    for t in tools or []:
        fn = (t or {}).get("function") or {}
        if not fn.get("name"):
            continue
        d: dict = {"name": fn["name"], "description": (fn.get("description") or "")[:4000]}
        params = fn.get("parameters") or {}
        sch = to_schema(params) if params else None
        if sch and sch.get("type") == "OBJECT" and sch.get("properties"):
            d["parameters"] = sch
        decls.append(d)
    return [{"functionDeclarations": decls}] if decls else None


def _text_of(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(str(c.get("text") or "") for c in content if isinstance(c, dict))
    return "" if content is None else str(content)


def to_contents(messages: list[dict]) -> tuple[Optional[dict], list[dict]]:
    """OpenAI messages → (systemInstruction, contents). 이어지는 같은 역할은 합친다(도구 결과 여러 개 → 한 user 차례)."""
    system, contents, names = [], [], {}
    for m in messages:
        role = m.get("role")
        if role == "system":
            system.append(_text_of(m.get("content")))
            continue
        parts: list[dict] = []
        if role == "assistant":
            txt = _text_of(m.get("content"))
            if txt.strip():
                parts.append({"text": txt})
            for i, tc in enumerate(m.get("tool_calls") or []):
                fn = tc.get("function") or {}
                names[tc.get("id")] = fn.get("name")
                try:
                    args = json.loads(fn.get("arguments") or "{}")
                except ValueError:
                    args = {}
                part = {"functionCall": {"name": fn.get("name") or "?", "args": args if isinstance(args, dict) else {}}}
                if i == 0:   # Gemini 3: 한 차례의 첫 함수 부르기에 생각 서명이 있어야 함
                    part["thoughtSignature"] = tc.get("thought_signature") or SIG_SKIP
                parts.append(part)
            g_role = "model"
        elif role == "tool":
            parts.append({"functionResponse": {"name": names.get(m.get("tool_call_id")) or m.get("name") or "tool",
                                               "response": {"result": _text_of(m.get("content"))[:60000]}}})
            g_role = "user"
        else:
            txt = _text_of(m.get("content"))
            parts.append({"text": txt if txt.strip() else "(빈 말)"})
            g_role = "user"
        if not parts:
            continue
        if contents and contents[-1]["role"] == g_role:
            contents[-1]["parts"].extend(parts)
        else:
            contents.append({"role": g_role, "parts": parts})
    if contents and contents[0]["role"] != "user":
        contents.insert(0, {"role": "user", "parts": [{"text": "(대화 이어짐)"}]})
    sysi = {"parts": [{"text": "\n\n".join(x for x in system if x)}]} if any(system) else None
    return sysi, contents


def body_for(messages: list[dict], tools: Optional[list[dict]], max_tokens: Optional[int], tool_choice: str) -> dict:
    sysi, contents = to_contents(messages)
    body: dict = {"contents": contents,
                  "generationConfig": {"maxOutputTokens": max(int(max_tokens or 0), MIN_OUT), "temperature": 0.4}}
    if sysi:
        body["systemInstruction"] = sysi
    gt = to_tools(tools)
    if gt:
        body["tools"] = gt
        body["toolConfig"] = {"functionCallingConfig": {"mode": "NONE" if tool_choice == "none" else "AUTO"}}
    return body


def thinking_level(messages: list[dict]) -> str:
    """v65: 병철의 마지막 말(또는 에크먼 분석 도구가 오간 차례)이 심층 분석이면 high, 아니면 medium. .env GEMINI4_THINKING 로 고정 가능."""
    fixed = (os.environ.get("GEMINI4_THINKING") or "").strip().lower()
    if fixed in ("low", "medium", "high"):
        return fixed
    for m in reversed(messages or []):
        if m.get("role") == "tool" and "ackman" in str(m.get("name") or ""):
            return DEEP_THINKING
        if m.get("role") == "assistant":
            if any("ackman" in str((tc.get("function") or {}).get("name") or "") for tc in (m.get("tool_calls") or [])):
                return DEEP_THINKING
        if m.get("role") == "user":
            return DEEP_THINKING if _DEEP_WORDS.search(_text_of(m.get("content"))) else CHAT_THINKING
    return CHAT_THINKING


def with_thinking(body: dict, model: str, level: Optional[str]) -> dict:
    """그 모델이 thinkingLevel 을 알면(Gemini 3·4) generationConfig 에 넣은 새 body. 아니면 그대로."""
    from app.modules.chat import vertex as V
    tc = V.thinking_config(model, level)
    if not tc:
        return body
    return {**body, "generationConfig": {**(body.get("generationConfig") or {}), "thinkingConfig": tc}}


# ---------------------------------------------------------------- 스트리밍 답 읽기
_FINISH = {"STOP": "stop", "MAX_TOKENS": "length", "SAFETY": "content_filter", "RECITATION": "content_filter",
           "BLOCKLIST": "content_filter", "PROHIBITED_CONTENT": "content_filter", "SPII": "content_filter"}


def read_sse(lines, on_text: Optional[Callable[[str], None]], stop_check: Optional[Callable[[], bool]]) -> dict:
    """streamGenerateContent?alt=sse 의 'data: {...}' 줄들 → {text, tool_calls, usage, finish, stopped}."""
    text, calls, usage, finish, stopped, sig = "", [], {}, None, False, None
    for raw in lines:
        if stop_check and stop_check():
            stopped = True
            break
        line = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else raw
        line = line.strip()
        if not line.startswith("data:"):
            continue
        try:
            j = json.loads(line[5:].strip())
        except ValueError:
            continue
        if j.get("usageMetadata"):
            usage = j["usageMetadata"]
        for c in j.get("candidates") or []:
            for p in ((c.get("content") or {}).get("parts") or []):
                if p.get("thought"):
                    continue
                if p.get("functionCall"):
                    fc = p["functionCall"]
                    calls.append({"id": f"call_{len(calls)}_{int(time.time() * 1000) % 100000}", "type": "function",
                                  "function": {"name": fc.get("name"), "arguments": json.dumps(fc.get("args") or {}, ensure_ascii=False)},
                                  "thought_signature": p.get("thoughtSignature") or sig})
                elif p.get("text"):
                    text += p["text"]
                    if on_text:
                        on_text(text)
                if p.get("thoughtSignature"):
                    sig = p["thoughtSignature"]
            if c.get("finishReason"):
                finish = _FINISH.get(c["finishReason"], "stop")
        if j.get("promptFeedback", {}).get("blockReason"):
            finish = "content_filter"
    if calls and finish in (None, "stop"):
        finish = "tool_calls"
    tin = int(usage.get("promptTokenCount") or 0)
    tout = int(usage.get("candidatesTokenCount") or 0) + int(usage.get("thoughtsTokenCount") or 0)
    return {"text": text, "tool_calls": calls, "finish": finish, "stopped": stopped,
            "usage": {"prompt_tokens": tin, "completion_tokens": tout}}


def _post_stream(url: str, headers: dict, body: dict, timeout_s: float, on_text, stop_check) -> dict:
    import httpx
    try:
        with httpx.stream("POST", url, json=body, headers=headers, timeout=httpx.Timeout(timeout_s, connect=20)) as r:
            if r.status_code >= 400:
                raw = r.read().decode("utf-8", "replace")
                try:
                    msg = (json.loads(raw).get("error") or {}).get("message") or raw
                except ValueError:
                    msg = raw
                raise _err(f"Gemini {r.status_code}: {str(msg)[:400]}", r.status_code)
            return read_sse(r.iter_lines(), on_text, stop_check)
    except httpx.HTTPError as e:
        raise _err(f"Gemini 에 연결하지 못함: {type(e).__name__}: {e}", 503) from None


# ---------------------------------------------------------------- 부르기
def stream(kind: str, model: str, messages: list[dict], tools: Optional[list[dict]] = None,
           on_text: Optional[Callable[[str], None]] = None, stop_check: Optional[Callable[[], bool]] = None,
           max_tokens: Optional[int] = None, timeout_s: float = 300.0, tool_choice: str = "auto") -> dict:
    """providers.stream 과 같은 약속: {text, tool_calls, usage{prompt_tokens, completion_tokens, cost}, finish, stopped}."""
    mid = model.split("/", 1)[1] if model.startswith("google/") else model
    if kind == "gemini_cli":
        return _cli(messages, on_text)
    from app.core import google_spend as GS
    from app.modules.chat import vertex as V
    body = body_for(messages, tools, max_tokens, tool_choice)
    lanes: list[str] = []
    vok, vwhy = V.ready()
    if vok:
        lanes.append("vertex")
    if kind == "gemini_fast" and (os.environ.get(PAID_ENV) or "").strip():
        lanes.append("yt_paid")
    if not lanes:
        raise _err(f"Gemini 를 쓸 수 없습니다 — {vwhy or 'ENABLE_VERTEX 가 꺼져 있음'}"
                   + ("" if kind == "vertex" else f" · {PAID_ENV} 도 없음"), 402)
    last: Optional[Exception] = None
    for lane in lanes:
        ok, why = GS.allow(lane)
        if not ok:
            last = _err(f"Gemini ({GS.LANES[lane]['ko']}) 금액 상한: {why}", 402)
            continue
        order = [mid] + [m for m in (V.live_models() if kind == "vertex" else FAST_CHAIN) if m != mid]
        level = thinking_level(messages) if V.explicit_only(mid) else None   # v65: Gemini 4 만 추론 깊이를 정해 보냄
        if lane == "vertex":
            for m in order:
                if V._GONE.get(m, 0) > time.time():
                    continue
                url = V._url(m).replace(":generateContent", ":streamGenerateContent") + "?alt=sse"
                headers = {"Authorization": f"Bearer {V._token()}", "x-goog-user-project": V.project(), "Content-Type": "application/json"}
                b = with_thinking(body, m, level)
                try:
                    try:
                        r = _post_stream(url, headers, b, timeout_s, on_text, stop_check)
                    except Exception as e:   # noqa: BLE001 — 추론 깊이를 모르는 모델이면 빼고 한 번 더
                        if b is body or getattr(e, "status", None) != 400 or "thinking" not in str(e).lower():
                            raise
                        r = _post_stream(url, headers, body, timeout_s, on_text, stop_check)
                except Exception as e:   # noqa: BLE001
                    last = e
                    if getattr(e, "status", None) == 404:
                        V._GONE[m] = time.time() + 86400
                        continue
                    if getattr(e, "status", None) == 401:
                        V._TOK.update(token=None, exp=0)
                    break
                return _done(r, lane, m)
        else:
            key = (os.environ.get(PAID_ENV) or "").strip()
            for m in order:
                url = f"{STUDIO_BASE}/{m}:streamGenerateContent?alt=sse"
                try:
                    r = _post_stream(url, {"x-goog-api-key": key, "Content-Type": "application/json"}, body, timeout_s, on_text, stop_check)
                except Exception as e:   # noqa: BLE001
                    last = e
                    if getattr(e, "status", None) == 404:
                        continue
                    break
                return _done(r, lane, m)
    raise last if last else _err("Gemini 를 부르지 못함", 503)


def _done(r: dict, lane: str, model: str) -> dict:
    from app.core import google_spend as GS
    u = r["usage"]
    usd = GS.add(lane, model, u["prompt_tokens"], u["completion_tokens"], "AI 대화")
    r["usage"] = {**u, "cost": 0.0, "google_usd": usd, "google_lane": lane, "google_model": model}
    return r


def _cli(messages: list[dict], on_text) -> dict:
    exe = cli_path()
    if not exe:
        raise _err(kind_ready("gemini_cli")[1], 503)
    lines = []
    for m in messages:
        role = {"system": "지시", "user": "병철", "assistant": "Gemini", "tool": "도구 결과"}.get(m.get("role"), m.get("role"))
        txt = _text_of(m.get("content"))
        if txt.strip():
            lines.append(f"[{role}]\n{txt}")
    prompt = "\n\n".join(lines)[-120000:] + "\n\n[Gemini] 위 대화에 이어 병철의 마지막 말에 답하세요 (한국어)."
    env = {k: v for k, v in os.environ.items() if k not in ("TELEGRAM_BOT_TOKEN", PAID_ENV)}
    try:
        p = subprocess.run([exe, "-p", "표준입력의 대화에 이어 답하세요."], input=prompt, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=600, env=env, creationflags=0x08000000 if os.name == "nt" else 0)
    except subprocess.TimeoutExpired:
        raise _err("gemini CLI 가 10분 안에 답하지 않음", 504) from None
    if p.returncode != 0:
        raise _err(f"gemini CLI 실패({p.returncode}): {(p.stderr or p.stdout).strip()[:300]}", 503)
    text = (p.stdout or "").strip()
    if on_text and text:
        on_text(text)
    return {"text": text, "tool_calls": [], "finish": "stop", "stopped": False,
            "usage": {"prompt_tokens": len(prompt) // 3, "completion_tokens": len(text) // 2, "cost": 0.0}}
