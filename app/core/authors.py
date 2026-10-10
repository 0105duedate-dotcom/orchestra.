"""이름표 (스키마 v19, 병철 요청 2026-10-10): 누가 썼나.

기억 저장소와 모든 모듈의 who·created_by 값:
  byeong            병철 (결정은 병철만)
  claude            Claude — Cowork·정기 작업·대화창의 Claude 구독 엔진 (예전부터 쓰던 값)
  meta              Meta 수집 (판단하지 않음)
  ai:<회사>/<모델>   다른 회사 모델 — 예: ai:openai/gpt-6.1-sol, ai:google/gemini-3.8-flash (OpenRouter 모델 이름 그대로)

DB 의 CHECK 는 v19 에서 "('byeong','claude','meta') 이거나 'ai:' 로 시작"으로 넓혔다.
도구(MCP)를 부른 AI 가 누구인지는 current() 가 알려 준다 — 대화창 엔진이 다른 모델 대신 도구를 부를 때 acting(who) 로 감싼다.
따로 떨어진 MCP 서버(Claude 데스크톱 앱·Cowork 가 띄움)에서는 언제나 'claude'.
"""
import contextvars
import re
from contextlib import contextmanager
from typing import Optional

BASE = ("byeong", "claude", "meta")
AI_PREFIX = "ai:"
_ID = re.compile(r"^ai:[a-z0-9][a-z0-9._-]*(/[A-Za-z0-9][A-Za-z0-9._:+-]*)?$")
_CUR: contextvars.ContextVar[str] = contextvars.ContextVar("orchestra_author", default="claude")

COMPANY = {   # 모델 이름 앞부분 → 회사 이름 (화면용)
    "openai": "OpenAI", "google": "Google", "anthropic": "Anthropic", "x-ai": "xAI", "deepseek": "DeepSeek",
    "qwen": "Alibaba Qwen", "moonshotai": "Moonshot", "z-ai": "Zhipu Z.ai", "mistralai": "Mistral", "meta": "Meta",
    "meta-llama": "Meta", "microsoft": "Microsoft", "amazon": "Amazon", "nvidia": "NVIDIA", "cohere": "Cohere",
    "minimax": "MiniMax", "xiaomi": "Xiaomi", "tencent": "Tencent", "baidu": "Baidu", "perplexity": "Perplexity",
    "stepfun": "StepFun", "inception": "Inception",
}
_UPPER = {"gpt": "GPT", "glm": "GLM", "ai": "AI", "r1": "R1", "v3": "V3", "v4": "V4", "llm": "LLM", "oss": "OSS", "vl": "VL"}


def current() -> str:
    return _CUR.get()


@contextmanager
def acting(who: str):
    """이 안에서 부른 도구가 쓰는 것은 who 이름으로 남는다."""
    if not valid(who):
        raise ValueError(f"이름표가 올바르지 않음: {who}")
    tok = _CUR.set(who)
    try:
        yield who
    finally:
        _CUR.reset(tok)


def valid(who: Optional[str]) -> bool:
    if who in BASE:
        return True
    return bool(who) and len(who) <= 80 and bool(_ID.match(who))


def is_ai(who: Optional[str]) -> bool:
    """AI 쪽 판(Claude 든 다른 모델이든)."""
    return who == "claude" or bool(who and who.startswith(AI_PREFIX))


def ai_who(model_id: str) -> str:
    """OpenRouter 모델 이름(openai/gpt-6.1-sol) → 이름표(ai:openai/gpt-6.1-sol)."""
    m = (model_id or "").strip().lower()
    head, _, last = m.rpartition("/")
    last = last.split(":")[0]            # ':free'·':online' 같은 변형 꼬리는 같은 모델로 본다
    m = f"{head}/{last}" if head else last
    w = AI_PREFIX + m[:77]
    if not valid(w):
        raise ValueError(f"모델 이름을 이름표로 바꿀 수 없음: {model_id}")
    return w


def company_of(who_or_model: Optional[str]) -> Optional[str]:
    s = (who_or_model or "")
    if s == "claude":
        return "Anthropic"
    s = s[len(AI_PREFIX):] if s.startswith(AI_PREFIX) else s
    vendor = s.split("/")[0] if "/" in s else ""
    return COMPANY.get(vendor, vendor or None)


def pretty_model(model_id: str) -> str:
    """openai/gpt-6.1-sol → GPT 6.1 Sol, google/gemini-3.8-flash → Gemini 3.8 Flash."""
    name = model_id.split("/", 1)[-1].split(":")[0]
    words = []
    for w in re.split(r"[-_ ]+", name):
        if not w:
            continue
        low = w.lower()
        if low in _UPPER:
            words.append(_UPPER[low])
        elif re.fullmatch(r"\d[\w.]*", w):
            words.append(w)
        else:
            words.append(w[:1].upper() + w[1:])
    out = " ".join(words)
    return re.sub(r"^GPT (\d)", r"GPT-\1", out)


def label(who: Optional[str], names: Optional[dict] = None) -> str:
    """화면에 보일 이름. names = {who: '내가 붙인 이름'} (ai_models 표에서)."""
    if who == "byeong":
        return "병철"
    if who == "claude":
        return "Claude"
    if who == "meta":
        return "Meta"
    if who and names and who in names:
        return names[who]
    if who and who.startswith(AI_PREFIX):
        return pretty_model(who[len(AI_PREFIX):])
    return who or "?"
