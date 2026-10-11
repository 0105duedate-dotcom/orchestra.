"""Jev — 결정 모델 (TypeSafe, OpenRouter 의 Decisions API) (스키마 v21).

Jev 는 글을 쓰지 않는다. 우리가 정한 질문에 '고른 답 + 확률'만 돌려준다:
  noul   = 예/아니오 (criteria {"true": 설명, "false": 설명}) → 답 noul = '예'일 확률
  choice = 여럿 중 하나 (criteria {선택지: 설명}) → choice·confidence·probabilities
  score  = 낮음→높음 단계 (criteria [단계 설명, …]) → score(확률 가중 위치 0..n-1)·confidence·probabilities
요금은 읽는 쪽(입력)만, 100만 토큰당 몇 센트 — 응답 usage.cost(달러)를 그대로 쓴다.
한 요청에 같은 글(state)에 대한 질문을 여러 개 묶는다(서로의 답은 못 봄). 질문이 많으면 나눠 보낸다.
v23 (병철 요청 2026-10-11): OpenRouter 없이도 — .env 에 TYPESAFE_API_KEY 가 있으면 TypeSafe 에 바로(POST api.typesafe.ai/v1/systemone,
같은 질문 모양, 응답에 cost 가 없어 input_tokens × price_in_per_m 로 셈). 순서: TypeSafe 직접 → OpenRouter. 키·잔액 문제면 다음 통로.
"""
from __future__ import annotations

import json
import os
from typing import Any, Optional

from app.modules.chat import providers as P

DEFAULT_MODEL = "typesafe/jev-1.13"
DEFAULT_URL = "https://openrouter.ai/api/alpha/decisions"
MAX_QUESTIONS = 40      # 한 요청에 묶는 질문 수 (같은 글을 다시 보내면 그만큼 돈이 듦). 거절되면 SAFE_QUESTIONS 로 나눔
SAFE_QUESTIONS = 12


class JevError(Exception):
    pass


DIRECT = "typesafe"


def _direct() -> dict:
    return P.config().get("jev_direct") or {}


def _direct_key() -> Optional[str]:
    env = _direct().get("key_env") or "TYPESAFE_API_KEY"
    return (os.environ.get(env) or "").strip() or None


def channels() -> list[str]:
    """Jev 를 부를 수 있는 통로 (먼저 쓸 것부터)."""
    out = []
    if _direct_key() and _direct().get("url"):
        out.append(DIRECT)
    if P.has_key("openrouter"):
        out.append("openrouter")
    return out


def available() -> bool:
    return bool(channels())


def _url(prov: str = "openrouter") -> str:
    if prov == DIRECT:
        return _direct().get("url")
    return (P.get(prov).get("decisions_url") or DEFAULT_URL).strip()


def _model_for(prov: str, model: str) -> str:
    """OpenRouter 이름(typesafe/jev-1.13) ↔ TypeSafe 이름(jev-1.13 / jev-latest)."""
    if prov == DIRECT:
        return _direct().get("model") or (model.split("/", 1)[-1] if model else "jev-latest")
    return model if "/" in model else f"typesafe/{model}"


def noul(instructions: str, yes: str, no: str) -> dict:
    return {"type": "noul", "instructions": instructions, "criteria": {"true": yes, "false": no}}


def choice(instructions: str, options: dict[str, str]) -> dict:
    return {"type": "choice", "instructions": instructions, "criteria": dict(options)}


def score(instructions: str, levels: list[str]) -> dict:
    return {"type": "score", "instructions": instructions, "criteria": list(levels)}


def _post(state: dict, questions: dict, model: str, prov: str, timeout_s: float) -> dict:
    import httpx
    if prov == DIRECT:
        label = _direct().get("label", "TypeSafe")
        headers = {"Authorization": f"Bearer {_direct_key()}", "Content-Type": "application/json"}
    else:
        label = P.get(prov).get("label", prov)
        headers = P._headers(prov)
    body = {"model": _model_for(prov, model), "state": state, "questions": questions}
    try:
        r = httpx.post(_url(prov), headers=headers, json=body, timeout=timeout_s)
    except httpx.TimeoutException:
        raise JevError(f"Jev 가 {int(timeout_s)}초 안에 답하지 않았습니다.")
    except httpx.HTTPError as e:
        raise JevError(f"{label} 에 닿지 못했습니다 ({type(e).__name__}).")
    if r.status_code >= 400:
        try:
            msg = (r.json().get("error") or {}).get("message") or r.text
        except ValueError:
            msg = r.text
        raise JevError(P.friendly(r.status_code, str(msg)[:400], label))
    try:
        res = r.json()
    except ValueError:
        raise JevError("Jev 응답을 읽지 못했습니다 (JSON 아님).")
    if prov == DIRECT and isinstance(res, dict):     # TypeSafe 직접은 usage 에 돈이 없어 토큰으로 셈
        u = res.get("usage") if isinstance(res.get("usage"), dict) else {}
        if u.get("cost") is None:
            u["cost"] = int(u.get("input_tokens") or 0) * float(_direct().get("price_in_per_m") or 0.042) / 1_000_000
        res["usage"] = u
    return res


_MONEY = ("키", "잔액", "한도", "401", "402", "크레딧")


def decide(state: dict, questions: dict, model: Optional[str] = None, prov: Optional[str] = None,
           timeout_s: float = 60.0) -> dict:
    """질문들에 답 받기 → {"answers": {이름: 답}, "cost_usd", "input_tokens", "raw": [응답 id…], "channel"}.
    prov 를 주지 않으면 channels() 순서(TypeSafe 직접 → OpenRouter), 키·잔액 문제면 다음 통로로."""
    if not questions:
        return {"answers": {}, "cost_usd": 0.0, "input_tokens": 0, "raw": [], "channel": None}
    order = [prov] if prov else channels()
    if not order:
        raise JevError("Jev 키가 없습니다 — .env 에 TYPESAFE_API_KEY(TypeSafe 직접) 또는 OPENROUTER_API_KEY.")
    last: Optional[JevError] = None
    for ch in order:
        try:
            return {**_decide(state, questions, model, ch, timeout_s), "channel": ch}
        except JevError as e:
            last = e
            if not any(w in str(e) for w in _MONEY):
                raise
    raise last  # type: ignore[misc]


def _decide(state: dict, questions: dict, model: Optional[str], prov: str, timeout_s: float) -> dict:
    names = list(questions)
    answers: dict[str, Any] = {}
    cost, tin, ids = 0.0, 0, []
    step = MAX_QUESTIONS
    i = 0
    while i < len(names):
        part = {n: questions[n] for n in names[i:i + step]}
        try:
            res = _post(state, part, model or DEFAULT_MODEL, prov, timeout_s)
        except JevError as e:
            if step > SAFE_QUESTIONS and len(part) > SAFE_QUESTIONS and any(w in str(e).lower() for w in ("question", "too many", "400")):
                step = SAFE_QUESTIONS     # 질문이 너무 많다고 거절하면 작게 나눠 다시
                continue
            raise
        i += step
        got = res.get("answers")
        if not isinstance(got, dict):
            raise JevError(f"Jev 응답에 answers 가 없습니다: {json.dumps(res, ensure_ascii=False)[:300]}")
        answers.update(got)
        u = res.get("usage") or {}
        cost += float(u.get("cost") or 0)
        tin += int(u.get("input_tokens") or 0)
        ids.append(res.get("id"))
    return {"answers": answers, "cost_usd": cost, "input_tokens": tin, "raw": ids}


# ---------------------------------------------------------------- 답 읽기 (모양이 조금 달라도 견디게)

def p_yes(a: Any) -> Optional[float]:
    if not isinstance(a, dict):
        return None
    v = a.get("noul", a.get("probability", a.get("p")))
    try:
        return float(v)
    except (TypeError, ValueError):
        return 1.0 if v is True else 0.0 if v is False else None


def picked(a: Any) -> tuple[Optional[str], Optional[float]]:
    if not isinstance(a, dict):
        return None, None
    c = a.get("choice")
    probs = a.get("probabilities") or {}
    p = probs.get(c) if isinstance(probs, dict) else None
    try:
        p = float(p if p is not None else a.get("confidence"))
    except (TypeError, ValueError):
        p = None
    return (str(c) if c is not None else None), p


def level(a: Any) -> Optional[float]:
    if not isinstance(a, dict):
        return None
    try:
        return float(a.get("score"))
    except (TypeError, ValueError):
        return None
