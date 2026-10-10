"""자동 고르기 — Jev 가 부탁의 수준을 보고 답할 모델과 노력의 정도를 고른다 (스키마 v21, 병철 요청 2026-10-11).

생각의 순서
  1) Jev 에게 병철의 말(과 바로 앞 대화 조금)을 건네고 네 가지를 묻는다:
     level  = 얼마나 어려운 일인가 (0 기초 · 1 보통 · 2 어려움 · 3 아주 어려움)        ← score
     effort = 얼마나 깊이 생각해야 하나 (0 낮음 · 1 보통 · 2 높음 · 3 최대)            ← score
     code   = 코드·파일을 고쳐야 하나 (예/아니오)                                    ← noul
     tools  = orchestra 자료(기억·금융·레퍼런스)를 찾아봐야 하나 (예/아니오)          ← noul
  2) 표(config/ai_providers.json 의 router)로 모델을 정한다:
     기초 → 무료 모델(도구를 쓸 수 있는 ':free') / 보통 → Claude Haiku / 어려움 → Claude Sonnet / 아주 어려움 → Claude Opus.
     코드를 고쳐야 하면 무료 모델은 못 씀(코드는 Claude 만) → 최소 code_min(기본 Sonnet).
  3) Claude 로 가면 effort 를 그 답의 노력 정도(low·medium·high·max)로 넘긴다(Agent SDK effort).
Jev 를 못 부르면(키·잔액 없음) 대화에 고른 Claude 기본으로 돌아가고 그 이유를 남긴다. Jev 한 번 = 0.01원 안팎.
"""
from __future__ import annotations

from typing import Any, Optional

from app.modules.chat import jev
from app.modules.chat import models as M
from app.modules.chat import providers as P
from app.modules.chat import store

AUTO = "auto"
LEVELS = ["기초", "보통", "어려움", "아주 어려움"]
EFFORTS = ["low", "medium", "high", "max"]
EFFORT_KO = {"low": "낮음", "medium": "보통", "high": "높음", "xhigh": "아주 높음", "max": "최대"}
CLAUDE_KO = {"haiku": "Haiku", "sonnet": "Sonnet", "opus": "Opus", "": "기본"}
DEFAULT = {
    "jev_model": "typesafe/jev-1.13",
    "tiers": [[0.75, "free"], [1.6, "haiku"], [2.4, "sonnet"], [9, "opus"]],
    "efforts": EFFORTS,
    "code_min": "sonnet",
    "free_model": "auto",
}
_ORDER = ["free", "haiku", "sonnet", "opus"]


def cfg() -> dict:
    c = dict(DEFAULT)
    c.update(P.config().get("router") or {})
    return c


def _questions() -> dict:
    return {
        "level": jev.score("How hard is this request for an AI assistant? (The user writes in Korean.)", [
            "Basic: a greeting, a quick fact, a short definition or a simple rewrite",
            "Moderate: a multi-step explanation, looking up stored notes or data, tidying a short text",
            "Hard: careful analysis, combining several sources, a judgment with reasons, a long piece of writing",
            "Very hard: changing program code, an in-depth company or research analysis, long multi-step reasoning"]),
        "effort": jev.score("How much careful thinking does a good answer need?", [
            "Low: answer directly", "Medium: think a little before answering",
            "High: reason step by step and double-check", "Maximum: deep, exhaustive reasoning with verification"]),
        "code": jev.noul("Does the user ask to change program code, files or the website itself?",
                         "Yes — editing code, files, screens or the site is requested.",
                         "No — only questions, explanations, writing or data lookup."),
        "tools": jev.noul("Does answering need the user's own stored data (memory notes, finance tables, references, past judgments)?",
                          "Yes — it refers to the user's stored records or site data.",
                          "No — general knowledge is enough."),
    }


def _free_model() -> Optional[str]:
    """도구를 쓸 수 있는 무료 모델: config free_model 이 키면 그것, auto 면 내 모델 중 ':free' → 없으면 목록에서 하나 골라 넣음."""
    want = cfg().get("free_model") or "auto"
    if want != "auto":
        return want
    mine = [m for m in M.my_models() if m["model_id"].endswith(":free") and m.get("tools")]
    if mine:
        return mine[0]["key"]
    try:
        cat = [m for m in M.catalog("openrouter").get("models", []) if m["model_id"].endswith(":free") and m["tools"]]
    except P.ProviderError:
        return None
    cat.sort(key=lambda m: (-(m.get("context_length") or 0), -(m.get("created") or 0)))
    for m in cat[:5]:
        try:
            M.add_model(m["key"])
            return m["key"]
        except (M.ModelError, P.ProviderError):
            continue
    return None


def _context(tid: int) -> str:
    rows = store.recent_messages(tid, 4)
    return "\n".join(f"{r['role']}: {r['body'][:400]}" for r in rows)[-1500:]


def decide(tid: int, text: str) -> dict:
    """→ {"key": 'claude' | '통로:모델', "claude_model", "effort", "level", "level_label", "effort_label", "code", "tools",
          "cost_usd", "label", "why", "fallback"}"""
    c = cfg()
    out: dict[str, Any] = {"fallback": False, "cost_usd": 0.0}
    try:
        res = jev.decide({"request": text[:6000], "recent_conversation": _context(tid)}, _questions(), model=c.get("jev_model"))
    except (jev.JevError, P.ProviderError) as e:
        t = store.get_thread(tid)
        return {"key": M.CLAUDE_KEY, "claude_model": t.get("model") or "", "effort": None, "fallback": True, "cost_usd": 0.0,
                "label": f"Claude {CLAUDE_KO.get(t.get('model') or '', '기본')}", "why": f"Jev 를 부르지 못해 Claude 기본으로 ({e})"[:300]}
    A = res["answers"]
    level = jev.level(A.get("level"))
    effort_s = jev.level(A.get("effort"))
    code_p = jev.p_yes(A.get("code")) or 0.0
    tools_p = jev.p_yes(A.get("tools")) or 0.0
    level = 1.0 if level is None else level
    effort_s = 1.0 if effort_s is None else effort_s
    tier = next((name for th, name in c["tiers"] if level < float(th)), "opus")
    why = [f"수준 {LEVELS[min(3, int(round(level)))]}({level:.1f})"]
    if code_p >= 0.6 and _ORDER.index(tier) < _ORDER.index(c.get("code_min") or "sonnet"):
        tier = c.get("code_min") or "sonnet"
        why.append("코드를 고쳐야 해 Claude")
    efforts = c.get("efforts") or EFFORTS
    effort = efforts[min(len(efforts) - 1, max(0, int(round(effort_s))))]
    out.update(level=round(level, 2), level_label=LEVELS[min(3, int(round(level)))], effort_score=round(effort_s, 2),
               code=round(code_p, 2), tools=round(tools_p, 2), cost_usd=res["cost_usd"])
    if tier == "free":
        key = _free_model()
        if key:
            m = M.get_model(key)
            prov, _ = M.split_key(key)
            if P.has_key(prov) and m["enabled"]:
                out.update(key=key, claude_model=None, effort=None, label=f"{m['label']} (무료)",
                           why=" · ".join(why + ["무료 모델로"]))
                return out
        tier = "haiku"
        why.append("쓸 무료 모델이 없어 Haiku")
    out.update(key=M.CLAUDE_KEY, claude_model=tier, effort=effort,
               label=f"Claude {CLAUDE_KO.get(tier, tier)} · 노력 {EFFORT_KO.get(effort, effort)}",
               effort_label=EFFORT_KO.get(effort, effort), why=" · ".join(why + [f"생각 깊이 {effort_s:.1f}"]))
    return out
