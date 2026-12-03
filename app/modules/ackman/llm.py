"""에크먼 모듈의 LLM 통로 (v65). 돈이 드는 호출은 모두 vertex.generate → google_spend.allow('vertex')/add (하루 $6 · 전체 $270 · 2027-02-28).

  light_json : 거르기·짧은 추출 — Vertex Gemini 4 Hydrogen → Flash(3.8 → 3.5) 만 (strict: 비싼 Pro 로 새지 않음), 추론 깊이 low.
               Vertex 가 꺼졌거나 막히면 무료 글 정리(free_llm.ask_json, Jev 배차 일 task) → 그래도 안 되면 RuntimeError (부른 쪽이 규칙으로).
  deep_json  : 에크먼 렌즈 분석 — Vertex Gemini 4 Neon(추론 깊이 high) → 안 되면 Gemini 3.1 Pro Preview(high)
               → Vertex 자체를 못 쓰면 Jev 배차 'ackman.analysis'(구독 Claude·무료 강한 모델). 답 길이는 최소 8192 토큰.
Gemini 4 는 이렇게 models_first 로 콕 집을 때만 쓰인다 (vertex.live_models 에서 빠져 Jev 자동 배차에는 안 들어감).
"""
from __future__ import annotations

from typing import Any, Optional

LIGHT_MODELS = ["gemini-4-hydrogen", "gemini-3.8-flash", "gemini-3.5-flash"]
DEEP_MODEL = "gemini-4-neon"
DEEP_FALLBACK = "gemini-3.1-pro-preview"
MIN_OUT = 8192


def _vertex_ok() -> tuple[bool, str]:
    try:
        from app.modules.chat import vertex as V
        return V.ready()
    except Exception as e:   # noqa: BLE001
        return False, f"{type(e).__name__}: {e}"


def light_json(prompt: str, *, what: str, task: str = "ackman.filter", max_tokens: int = MIN_OUT) -> tuple[Any, str]:
    """→ (JSON, 누가). 모두 막히면 RuntimeError."""
    errs = []
    ok, why = _vertex_ok()
    if ok:
        from app.modules.chat import vertex as V
        try:
            body, use = V.generate(prompt, "", max_tokens=max(max_tokens, MIN_OUT), json_mode=True, timeout=180, what=what[:120],
                                   models_first=LIGHT_MODELS, strict=True, thinking_level="low")
            return body, str(use.get("model"))
        except Exception as e:   # noqa: BLE001
            errs.append(f"vertex: {str(e)[:200]}")
    else:
        errs.append(f"vertex 건너뜀: {why}")
    try:
        from app.modules.reference import free_llm as FL
        body, who = FL.ask_json("JSON 하나로만 답하세요.", prompt, max_tokens=max(max_tokens, 4000), kind="classify", task=task)
        return body, f"free:{who}"
    except Exception as e:   # noqa: BLE001
        errs.append(f"free: {str(e)[:200]}")
    raise RuntimeError(" / ".join(errs))


def deep_json(prompt: str, rule: str, *, what: str, max_tokens: int = 16384) -> tuple[Any, dict]:
    """→ (JSON, {model, usd, lane, tried}). 모두 막히면 RuntimeError."""
    tried: list[str] = []
    ok, why = _vertex_ok()
    if ok:
        from app.modules.chat import vertex as V
        for m in (DEEP_MODEL, DEEP_FALLBACK):
            try:
                body, use = V.generate(prompt, rule, max_tokens=max(max_tokens, MIN_OUT), json_mode=True, timeout=600, what=what[:120],
                                       models_first=[m], strict=True, thinking_level="high")
                return body, {"model": use.get("model"), "usd": use.get("usd"), "lane": "vertex", "tried": tried}
            except Exception as e:   # noqa: BLE001 — 다음 모델로
                tried.append(f"{m}: {str(e)[:200]}")
    else:
        tried.append(f"vertex 건너뜀: {why}")
    try:
        from app.modules.youtube import textllm as T
        body, use = T.text_llm(f"{rule}\n\n{prompt}", max_tokens=max(max_tokens, MIN_OUT), use_gemini=True, task="ackman.analysis")
        return body, {"model": use.get("model"), "usd": 0.0, "lane": "jev", "tried": tried}
    except Exception as e:   # noqa: BLE001
        tried.append(f"jev: {str(e)[:200]}")
    raise RuntimeError("에크먼 분석 모델을 모두 쓸 수 없음 — " + " / ".join(tried))


def opt(fn, *a, default: Optional[Any] = None, **k):
    """실패해도 None (거르기 단계에서 규칙으로 물러나려고)."""
    try:
        return fn(*a, **k)
    except Exception:   # noqa: BLE001
        return default
