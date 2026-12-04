"""다른 회사 모델로 가는 '통로' (스키마 v19, 병철 요청 2026-10-10).

통로 = OpenAI 방식(/chat/completions)으로 말하는 서버. 지금은 OpenRouter 하나로 GPT·Gemini·Grok·DeepSeek·Qwen 등을 부른다.
통로 목록은 config/ai_providers.json — 새 통로(회사 키 직접 등)는 그 파일에 한 칸을 더하면 된다. 키는 .env 에만(key_env 이름).

stream(): 글자가 오는 대로 on_text 로 넘기고, 끝나면 {text, tool_calls, usage, finish, reasoning_details} 를 돌려준다.
도구 부르기(tool calling) = 모델이 '이 도구를 이 값으로 불러 달라'고 답하면, 엔진이 orchestra 도구를 실행해 결과를 돌려주고 다시 묻는 것.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any, Callable, Optional

from app.core.db import ROOT_DIR

CONFIG = Path(ROOT_DIR) / "config" / "ai_providers.json"
_CACHE: dict[str, Any] = {"mtime": None, "data": None}


class ProviderError(Exception):
    def __init__(self, message: str, status: Optional[int] = None, raw: Optional[str] = None):
        super().__init__(message)
        self.status = status
        self.raw = raw


def config() -> dict:
    try:
        m = CONFIG.stat().st_mtime
    except OSError:
        return {"providers": {}, "featured": [], "monthly_limit_usd_default": 10}
    if _CACHE["mtime"] != m:
        _CACHE["data"] = json.loads(CONFIG.read_text(encoding="utf-8"))
        _CACHE["mtime"] = m
    return _CACHE["data"]


def providers() -> dict[str, dict]:
    """켜진 통로만 ('_' 로 시작하는 이름은 예시라 끔)."""
    return {k: v for k, v in (config().get("providers") or {}).items() if not k.startswith("_") and isinstance(v, dict)}


def channels() -> dict[str, dict]:
    """v23: OpenRouter 밖 무료 통로(config free_channels — 영어 에세이 공장 전용). 대화창 통로(providers)와 따로 둔다."""
    return {k: v for k, v in (config().get("free_channels") or {}).items() if not k.startswith("_") and isinstance(v, dict)}


def get(name: str) -> dict:
    p = providers().get(name) or channels().get(name)
    if not p:
        raise ProviderError(f"통로 '{name}' 이 config/ai_providers.json 에 없습니다.")
    return p


def api_key(name: str) -> Optional[str]:
    env = get(name).get("key_env")
    v = (os.environ.get(env) or "").strip() if env else ""
    return v or None


GEMINI_KINDS = ("vertex", "gemini_fast", "gemini_cli")   # v60: AI 대화창의 Gemini 통로 (chat/gemini_chat.py) — 키 대신 Vertex 로그인·유료 키·CLI


def kind(name: str) -> Optional[str]:
    try:
        k = get(name).get("kind")
    except ProviderError:
        return None
    return k if k in GEMINI_KINDS else None


def has_key(name: str) -> bool:
    try:
        k = kind(name)
        if k:
            from app.modules.chat import gemini_chat as G
            return G.kind_ready(k)[0]
        return bool(api_key(name))
    except ProviderError:
        return False
    except Exception:   # noqa: BLE001 — Gemini 준비 확인이 실패하면 '키 없음'으로
        return False


def ready_why(name: str) -> Optional[str]:
    """v69.3 쓸 수 없는 까닭 한 줄 (쓸 수 있으면 None). Gemini 통로는 키가 아니라 상한·로그인 때문에 막히므로 그 까닭을 그대로
    (병철 2026-12-04 'vertex 키가 없다고 제미나이 모델을 사용할 수 없는데' — 실제로는 하루 상한에 닿은 것이었음)."""
    try:
        k = kind(name)
        if k:
            from app.modules.chat import gemini_chat as G
            ok, why = G.kind_ready(k)
            return None if ok else (why or "준비 안 됨")
        return None if api_key(name) else f".env 에 {get(name).get('key_env')} 가 없음"
    except Exception as e:   # noqa: BLE001
        return str(e)[:200]


def auto_ok(name: str) -> bool:
    """v60: Jev 자동 고르기 후보에 넣어도 되는 통로인가 — Gemini 통로(크레딧·유료 키)는 병철이 드롭다운에서 고를 때만."""
    try:
        return not get(name).get("manual_only")
    except ProviderError:
        return False


def _headers(name: str) -> dict:
    key = api_key(name)
    if not key:
        p = get(name)
        raise ProviderError(f"{p.get('label', name)} 키가 없습니다 — .env 에 {p.get('key_env')}=... 를 넣고 서버를 다시 켜세요 "
                            "(설정 방법: config/OpenRouter_설정방법.txt).", 401)
    h = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    h.update(get(name).get("headers") or {})
    return h


def _body_extra(name: str) -> dict:
    extra = json.loads(json.dumps(get(name).get("body") or {}))
    dc = (os.environ.get("ORCHESTRA_AI_DATA_COLLECTION") or "").strip().lower()
    if dc in ("allow", "deny") and isinstance(extra.get("provider"), dict):
        extra["provider"]["data_collection"] = dc
    return extra


APP_ONLY_MSG = ("이 무료 모델은 OpenRouter 가 정해 둔 코딩 에이전트·생산성 앱(openrouter.ai/apps 목록)에서만 쓰게 막아 둔 모델이라 "
                "orchestra 에서는 쓸 수 없습니다 — 내 모델에서 껐습니다. 다른 모델을 고르세요.")


def is_app_only(message: str) -> bool:
    """OpenRouter 가 특정 앱(에이전트 도구)에서만 쓰게 한 모델인가 (2026-10 Inkling Small 무료 판: 403 'only available on agentic harnesses').
    다른 앱 행세(머리말 위조)로 돌아가지 않는다 — 그 모델은 끄고 다른 모델을 쓴다."""
    low = (message or "").lower()
    return "agentic harness" in low or ("only available on" in low and "openrouter.ai/apps" in low) or "이 무료 모델은 openrouter 가 정해 둔" in low


def switch_reason(status: Optional[int], message: str) -> Optional[tuple[str, float]]:
    """다른 모델로 바꿔 다시 물을 만한 오류면 (이유, 그 모델을 쉬게 할 초). 키가 틀림·월 한도는 바꿔도 같으므로 None.
    v28: 잔액·키 한도 소진(→ 무료 모델·구독 Claude 로) · 대화가 너무 김(→ 더 길게 읽는 모델로)도 바꾼다."""
    low = (message or "").lower()
    if is_app_only(message):
        return "앱 전용 모델", 10 ** 9
    if status == 429 or "rate limit" in low or "너무 잦아" in low or "하루 사용 횟수" in low or "per-day" in low:
        return "요청이 몰려 막힘", (6 * 3600 if ("per-day" in low or "하루" in low) else 15 * 60)
    if status in (500, 502, 503, 504) or "overloaded" in low or "unavailable" in low or "바쁘거나" in low:
        return "제공사가 바쁨", 5 * 60
    if status == 404 or "no endpoints" in low or "찾을 수 없습니다" in low or "서비스하는 곳이 지금 없습니다" in low:
        return "서비스하는 곳이 없음", 3600
    if status == 403 and ("moderation" in low or "flagged" in low or "거절" in low):
        return "제공사가 거절", 30 * 60
    # v28(병철 요청 2026-10-11 '토큰을 소진해서 답을 못 하면 기억을 넘겨 다른 모델이 이어서'): 잔액·키 한도·대화 길이도 바꿔 묻는다.
    # 바뀐 모델이 같은 잔액을 쓰지 않도록 후보는 무료 모델·구독 Claude 뿐이고(autoroute._free_candidates),
    # 대화가 모델 한도보다 길면 더 큰 모델로 + 앞 기억은 줄여서 넘긴다.
    if status == 402 or "insufficient" in low or ("credits" in low and "limit" not in low) or "key limit" in low \
            or ("limit exceeded" in low and status in (402, 403)):
        return CREDIT_OUT, 6 * 3600
    if status in (400, 413) and ("context" in low or "too long" in low or "too many tokens" in low or "maximum" in low and "token" in low):
        return CONTEXT_OUT, 60
    return None


CREDIT_OUT = "잔액·키 한도 소진"
CONTEXT_OUT = "대화가 모델이 읽을 수 있는 길이보다 김"


def friendly(status: Optional[int], message: str, label: str = "OpenRouter") -> str:
    low = (message or "").lower()
    if is_app_only(message):
        return APP_ONLY_MSG
    if status == 401 or "invalid api key" in low or "no auth" in low:
        return f"{label} 키가 맞지 않습니다 — .env 의 키를 확인하세요."
    if status == 402 or "insufficient" in low or "credits" in low and "limit" not in low:
        return f"{label} 잔액(크레딧)이 모자랍니다 — {label} 사이트에서 충전하거나 키의 사용 한도를 올리세요."
    if status == 429 and ("free-models-per-day" in low or "free" in low and "per-day" in low):
        return ("OpenRouter 무료 모델 하루 사용 횟수를 다 썼습니다 — 내일 다시 쓰거나 다른 무료 모델을 쓰세요 "
                "(크레딧을 충전해 두면 무료 모델 하루 한도가 늘어나는 경우가 있음).")
    if status == 429 or "rate limit" in low:
        return "요청이 너무 잦아 잠시 막혔습니다 — 조금 뒤 다시 보내 주세요."
    if "key limit" in low or ("limit exceeded" in low and status in (402, 403)):
        return f"{label} 키에 걸어 둔 사용 한도를 다 썼습니다 — 사이트의 Keys 에서 한도를 올리거나 다음 달까지 기다리세요."
    if status == 404 and ("tool" in low or "endpoints" in low or "data policy" in low):
        if (os.environ.get("ORCHESTRA_AI_DATA_COLLECTION") or "").strip().lower() != "allow" and "data policy" in low:
            return ("이 모델을 '자료를 저장·학습하지 않는 제공사' 조건으로 서비스하는 곳이 없습니다 — 다른 모델을 고르거나 "
                    ".env 에 ORCHESTRA_AI_DATA_COLLECTION=allow 를 넣으세요(대신 제공사가 대화를 저장할 수 있음).")
        return "이 모델은 지금 orchestra 가 쓰는 조건(도구 부르기 등)을 받아 주는 제공사가 없습니다 — 다른 모델을 고르세요."
    if status == 404:
        return "모델을 찾을 수 없습니다 — 이름이 바뀌었을 수 있으니 '모델 찾기'에서 다시 고르세요."
    if status == 429 or "rate limit" in low:
        return "요청이 너무 잦아 잠시 막혔습니다 — 조금 뒤 다시 보내 주세요."
    if status in (502, 503, 504) or "overloaded" in low or "unavailable" in low:
        return "모델 제공사가 지금 바쁘거나 멈춰 있습니다 — 조금 뒤 다시 보내거나 다른 모델을 고르세요."
    if status == 403 or "moderation" in low or "flagged" in low:
        return f"제공사가 이 요청을 거절했습니다 (내용 검사): {message[:200]}"
    if status == 400 and "context" in low:
        return "대화가 너무 길어 모델이 한 번에 읽을 수 있는 양을 넘었습니다 — 새 대화로 시작하세요."
    return f"{label} 오류{f' {status}' if status else ''}: {message[:300]}"


def _merge_reasoning(acc: list, items: list) -> None:
    for it in items or []:
        if not isinstance(it, dict):
            continue
        idx = it.get("index")
        tgt = next((a for a in acc if idx is not None and a.get("index") == idx), None)
        if tgt is None:
            acc.append(dict(it))
            continue
        for k, v in it.items():
            if isinstance(v, str) and isinstance(tgt.get(k), str) and k not in ("type", "id", "format"):
                tgt[k] += v
            elif k not in tgt or tgt[k] in (None, ""):
                tgt[k] = v


def stream(name: str, model: str, messages: list[dict], tools: Optional[list[dict]] = None,
           on_text: Optional[Callable[[str], None]] = None, stop_check: Optional[Callable[[], bool]] = None,
           max_tokens: Optional[int] = None, timeout_s: float = 180.0, tool_choice: str = "auto",
           body_override: Optional[dict] = None, _probe: bool = False, _no_tool_choice: bool = False) -> dict:
    """v22: 도구를 줬는데 404(조건에 맞는 제공사 없음)면 tool_choice 를 빼고 한 번 더 — 되면 그 모델은 앞으로 늘 빼고(probe 'loose'),
    그래도 안 되면 probe 'bad' 로 적어 자동 고르기·후보에서 드러낸다."""
    k = kind(name)
    if k:   # v60: Gemini 통로 — 같은 약속(text·tool_calls·usage·finish)으로 돌려줌
        from app.modules.chat import gemini_chat as G
        return G.stream(k, model, messages, tools, on_text=on_text, stop_check=stop_check, max_tokens=max_tokens,
                        timeout_s=max(timeout_s, 300.0), tool_choice=tool_choice)
    from app.modules.chat import probe as PR
    no_tc = _no_tool_choice or (bool(tools) and PR.loose(model))
    try:
        return _stream(name, model, messages, tools, on_text, stop_check, max_tokens, timeout_s, tool_choice, body_override, no_tc)
    except ProviderError as e:
        if _probe or not tools or e.status != 404:
            raise
        if not no_tc:
            try:
                r = _stream(name, model, messages, tools, on_text, stop_check, max_tokens, timeout_s, tool_choice, body_override, True)
                PR.record(model, "loose", "tool_choice 없이만 됨 (대화 중 알아냄)")
                return r
            except ProviderError as e2:
                if e2.status != 404:
                    raise
                e = e2
        PR.record(model, "bad", "도구 부르기를 받아 주는 제공사가 없음 (대화 중 알아냄)")
        raise ProviderError(NO_TOOLS_MSG, 404, e.raw if hasattr(e, "raw") else None)


NO_TOOLS_MSG = ("이 모델은 지금 orchestra 자료를 읽고 쓰는 '도구 부르기'를 받아 주는 제공사가 없습니다 — 자동 고르기·후보에서 뺐습니다 "
                "(사흘 뒤 다시 시험). 다른 모델로 바꿔 묻습니다.")


def _stream(name: str, model: str, messages: list[dict], tools: Optional[list[dict]], on_text, stop_check, max_tokens,
            timeout_s: float, tool_choice: str, body_override: Optional[dict], no_tool_choice: bool) -> dict:
    """한 번 묻고 답 받기 (스트리밍). 도구를 부르겠다는 답이면 tool_calls 가 채워진다.
    tool_choice='none' = 도구 목록은 보여 주되 이번에는 부르지 말고 답하라 (도구 기록이 있는 대화는 목록을 빼면 거절하는 제공사가 있음)."""
    import httpx
    p = get(name)
    label = p.get("label", name)
    body: dict[str, Any] = {"model": model, "messages": messages, "stream": True}
    if tools:
        body["tools"] = tools
        if not no_tool_choice:
            body["tool_choice"] = tool_choice
    if max_tokens:
        body["max_tokens"] = max_tokens
    body.update(_body_extra(name))
    for k, v in (body_override or {}).items():   # 예: 초고 작가는 provider.data_collection 을 따로 정함
        if isinstance(v, dict) and isinstance(body.get(k), dict):
            body[k] = {**body[k], **v}
        else:
            body[k] = v
    url = p["base_url"].rstrip("/") + "/chat/completions"
    text, finish, usage, gen_id = "", None, None, None
    think = ""      # v51.2: 생각하는 모델이 따로 보내는 생각 글(reasoning_content · reasoning) — 빈 답 진단용
    calls: dict[int, dict] = {}
    reasoning: list = []
    stopped = False
    timeout = httpx.Timeout(timeout_s, connect=20.0)
    try:
        with httpx.Client(timeout=timeout) as cli:
            with cli.stream("POST", url, headers=_headers(name), json=body) as r:
                if r.status_code >= 400:
                    raw = r.read().decode("utf-8", "replace")
                    try:
                        j = json.loads(raw)
                        if isinstance(j, list) and j:   # Gemini(OpenAI 호환)는 오류를 [{"error": …}] 목록으로 줌 (v28)
                            j = j[0]
                        e = j.get("error") if isinstance(j, dict) else None
                        msg = (e.get("message") if isinstance(e, dict) else e) or raw
                    except ValueError:
                        msg = raw
                    raise ProviderError(friendly(r.status_code, str(msg), label), r.status_code, raw[:2000])
                for line in r.iter_lines():
                    if stop_check and stop_check():
                        stopped = True
                        break
                    if not line or line.startswith(":"):
                        continue
                    if not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        break
                    try:
                        ch = json.loads(data)
                    except ValueError:
                        continue
                    if ch.get("error"):
                        e = ch["error"]
                        raise ProviderError(friendly(e.get("code") if isinstance(e.get("code"), int) else None, str(e.get("message", e)), label),
                                            e.get("code") if isinstance(e.get("code"), int) else None, data[:2000])
                    gen_id = gen_id or ch.get("id")
                    if ch.get("usage"):
                        usage = ch["usage"]
                    for c in ch.get("choices") or []:
                        if c.get("error"):
                            e = c["error"]
                            raise ProviderError(friendly(e.get("code") if isinstance(e.get("code"), int) else None, str(e.get("message", e)), label),
                                                None, data[:2000])
                        d = c.get("delta") or {}
                        for tk in ("reasoning_content", "reasoning"):
                            if isinstance(d.get(tk), str):
                                think += d[tk]
                        piece = d.get("content")
                        if piece:
                            text += piece
                            if on_text:
                                on_text(text)
                        for tc in d.get("tool_calls") or []:
                            i = tc.get("index", len(calls))
                            slot = calls.setdefault(i, {"id": None, "name": "", "arguments": ""})
                            if tc.get("id"):
                                slot["id"] = tc["id"]
                            f = tc.get("function") or {}
                            if f.get("name"):
                                slot["name"] = f["name"] if not slot["name"] or slot["name"] == f["name"] else slot["name"] + f["name"]
                            if f.get("arguments"):
                                slot["arguments"] += f["arguments"]
                        if d.get("reasoning_details"):
                            _merge_reasoning(reasoning, d["reasoning_details"])
                        if c.get("finish_reason"):
                            finish = c["finish_reason"]
    except httpx.TimeoutException:
        raise ProviderError(f"{label} 가 {int(timeout_s)}초 안에 답하지 않았습니다 — 다시 보내거나 다른 모델을 고르세요.", 408)
    except httpx.HTTPError as e:
        raise ProviderError(f"{label} 에 닿지 못했습니다 ({type(e).__name__}: {e}) — 인터넷 연결을 확인하세요.")
    tool_calls = []
    for i in sorted(calls):
        c = calls[i]
        if not c["name"]:
            continue
        tool_calls.append({"id": c["id"] or f"call_{i}_{int(time.time())}", "type": "function",
                           "function": {"name": c["name"], "arguments": c["arguments"] or "{}"}})
    return {"text": text, "tool_calls": tool_calls, "usage": usage, "finish": finish, "id": gen_id,
            "reasoning_details": reasoning or None, "stopped": stopped, "thinking": think}


def get_json(name: str, path: str, auth: bool = True, timeout_s: float = 30.0) -> Any:
    import httpx
    p = get(name)
    url = p["base_url"].rstrip("/") + path
    try:
        r = httpx.get(url, headers=_headers(name) if auth else {}, timeout=timeout_s)
    except httpx.HTTPError as e:
        raise ProviderError(f"{p.get('label', name)} 에 닿지 못했습니다 ({type(e).__name__}).")
    if r.status_code >= 400:
        raise ProviderError(friendly(r.status_code, r.text[:300], p.get("label", name)), r.status_code)
    return r.json()
