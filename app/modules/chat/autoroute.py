"""자동 고르기 — Jev 가 부탁의 수준을 보고 답할 모델과 노력의 정도를 고른다 (v21, 병철 요청 2026-10-11).

생각의 순서
  1) 병철이 따로 모델을 고르지 않으면 '자동'이 기본이다(default_keys). 병철이 칩으로 고르면 그것이 '특별한 요청'.
  2) Jev 에게 병철의 말(과 바로 앞 대화 조금)을 건네고 묻는다:
       level  = 수준 표(levels)의 몇 번째 칸인가          ← score (칸 설명 = 표의 jev 문장들, 칸 수만큼)
       effort = 노력 표(efforts)의 몇 번째 칸인가          ← score
       code   = 코드·파일을 고쳐야 하나                    ← noul
       tools  = orchestra 자료를 찾아봐야 하나              ← noul
       ask    = 글 안에서 특정 모델을 콕 집어 부탁했나      ← choice (예: "Opus 로 답해줘") — 확신이 request_min 이상일 때만 따름
  3) 칸의 target 으로 모델을 정한다. 코드를 고쳐야 하면 Claude 만 고칠 수 있으므로 최소 code_min 칸.
     Claude 로 가면 effort 를 Agent SDK 노력 정도(low·medium·high·max)로 넘긴다.
칸을 늘리거나 바꾸는 것 = config/ai_providers.json 의 router.levels 에 한 줄 더 (이름·Jev 설명·target). 코드는 그대로.
target: 'free'(도구를 쓰는 무료 모델 자동) · 'openrouter:회사/모델:free'(특정 무료 모델) · 'claude' · 'claude:haiku|sonnet|opus'.
지금 자동의 대상은 무료 LLM + 구독 Claude 만(allow = ["free", "claude"]). 유료 OpenRouter 모델을 넣으려면 allow 에 "paid" 를 더한다.
Jev 를 못 부르면(키·잔액 없음) 대화에 고른 Claude 기본으로 돌아가고 그 이유를 남긴다. Jev 한 번 = 0.01원 안팎.
"""
from __future__ import annotations

from typing import Any, Optional

from app.modules.chat import jev
from app.modules.chat import models as M
from app.modules.chat import providers as P
from app.modules.chat import store

AUTO = "auto"
EFFORT_KO = {"low": "낮음", "medium": "보통", "high": "높음", "xhigh": "아주 높음", "max": "최대"}
CLAUDE_KO = {"haiku": "Haiku", "sonnet": "Sonnet", "opus": "Opus", "": "기본"}
CLAUDE_ALIAS = {"haiku": "Haiku / 하이쿠", "sonnet": "Sonnet / 소네트·소넷", "opus": "Opus / 오퍼스", "": "Claude"}
DEFAULT_LEVELS = [
    {"name": "기초", "target": "free",
     "jev": "Basic: a greeting, a quick fact, a short definition or a simple rewrite"},
    {"name": "보통", "target": "claude:haiku",
     "jev": "Moderate: a multi-step explanation, looking up stored notes or data, tidying a short text"},
    {"name": "어려움", "target": "claude:sonnet",
     "jev": "Hard: careful analysis, combining several sources, a judgment with reasons, a long piece of writing"},
    {"name": "아주 어려움", "target": "claude:opus",
     "jev": "Very hard: changing program code, an in-depth company or research analysis, long multi-step reasoning"},
]
DEFAULT_EFFORTS = [
    {"name": "low", "jev": "Low: answer directly"},
    {"name": "medium", "jev": "Medium: think a little before answering"},
    {"name": "high", "jev": "High: reason step by step and double-check"},
    {"name": "max", "jev": "Maximum: deep, exhaustive reasoning with verification"},
]
DEFAULT = {
    "jev_model": "typesafe/jev-1.13",
    "default_auto": True,
    "allow": ["free", "claude"],
    "levels": DEFAULT_LEVELS,
    "efforts": DEFAULT_EFFORTS,
    "code_min": "claude:sonnet",
    "free_model": "auto",
    "honor_requests": True,
    "request_min": 0.8,
    "db_min": 0.5,          # v22: Jev 가 'orchestra 자료가 필요하다'고 볼 확률이 이 이상이면 도구 + 압축본, 아니면 도구 없이 바로 답
    "effort_cap": "high",   # 2026-10-14: 자동 고르기가 넘지 않을 노력 정도 (max 는 병철이 모델을 콕 집을 때만)
    "area_min": 0.5,        # 분야(기억·금융·레퍼런스·문제·판단)마다 이 이상이면 그 분야 압축본을 붙임
    # v46 (병철 '모델을 제대로 고르지 못한다' 2026-11-12)
    "fresh_min": 0.5,       # 최신 정보(뉴스·최근 사건·지금 시세)가 필요할 확률이 이 이상이면 웹 검색을 먼저 함
    "follow_min": 0.6,      # 앞 부탁을 잇는 말('다시 시도해봐'·'진행해'·'3')일 확률이 이 이상이면 앞 부탁과 묶어 Jev 에게 다시 매기게 함
    "follow_hours": 24,     # 묶어 다시 매기기는 앞 말이 이 시간 안일 때만
    "split_search": True,   # 최신 정보가 필요하면 검색 담당(search_target)이 먼저 찾고, 설명은 수준에 맞는 모델이 함
    "search_target": "claude:haiku",   # 검색 담당 — 웹 검색 도구가 있는 구독 Claude 여야 함
    "sticky_margin": 0.3,   # 한 칸 아래로 내려가는 점수가 경계에서 이만큼 안쪽이면 앞 모델 유지(모델이 바뀌면 세션·캐시를 새로 시작)
    "sticky_minutes": 30,   # 모델 유지는 앞 말이 이 분 안일 때만
}
_OLD_TARGET = {"free": "free", "haiku": "claude:haiku", "sonnet": "claude:sonnet", "opus": "claude:opus"}


class RouteError(Exception):
    pass


# ---------------------------------------------------------------- 설정
def _norm_levels(raw: Any) -> list[dict]:
    """levels 를 [{name, target, jev, below?}] 로. 예전 모양 tiers [[문턱, 'haiku'], …] 도 받는다."""
    out: list[dict] = []
    for i, x in enumerate(raw or []):
        if isinstance(x, (list, tuple)) and len(x) == 2:   # 예전 tiers
            base = DEFAULT_LEVELS[min(i, len(DEFAULT_LEVELS) - 1)]
            x = {"name": base["name"], "target": _OLD_TARGET.get(str(x[1]), str(x[1])), "jev": base["jev"], "below": x[0]}
        if not isinstance(x, dict) or not x.get("target"):
            continue
        name = str(x.get("name") or f"{i + 1}단계")
        out.append({"name": name, "target": str(x["target"]).strip(), "jev": str(x.get("jev") or name),
                    **({"below": float(x["below"])} if x.get("below") is not None else {})})
    return out or [dict(x) for x in DEFAULT_LEVELS]


def _norm_efforts(raw: Any) -> list[dict]:
    from app.modules.chat.engine import EFFORTS as OK
    out: list[dict] = []
    for x in raw or []:
        if isinstance(x, str):
            x = next((d for d in DEFAULT_EFFORTS if d["name"] == x), {"name": x, "jev": x})
        if isinstance(x, dict) and x.get("name") in OK:
            out.append({"name": x["name"], "jev": str(x.get("jev") or x["name"])})
    return out or [dict(x) for x in DEFAULT_EFFORTS]


def cfg() -> dict:
    c = dict(DEFAULT)
    c.update({k: v for k, v in (P.config().get("router") or {}).items() if not k.startswith("_")})
    if "levels" not in (P.config().get("router") or {}) and "tiers" in c:   # 예전 설정
        c["levels"] = c["tiers"]
    c["levels"] = _norm_levels(c.get("levels"))
    c["efforts"] = _norm_efforts(c.get("efforts"))
    c["allow"] = [str(a) for a in (c.get("allow") or ["free", "claude"])]
    return c


def kind_of(target: str) -> str:
    t = (target or "").strip()
    if t == "free" or (t.startswith("free:")):
        return "free"
    if t == "claude" or t.startswith("claude:"):
        return "claude"
    if t.endswith(":free"):
        return "free"
    if (P.providers().get(t.split(":", 1)[0]) or {}).get("free"):   # v51: 무료 통로(NVIDIA NIM)의 모델
        return "free"
    return "paid"


def allowed(target: str, c: Optional[dict] = None) -> bool:
    return kind_of(target) in (c or cfg())["allow"]


def claude_sub(target: str) -> str:
    return target.split(":", 1)[1] if target.startswith("claude:") else ""


def target_label(target: str) -> str:
    k = kind_of(target)
    if k == "claude":
        return f"Claude {CLAUDE_KO.get(claude_sub(target), claude_sub(target))}"
    if target in ("free", "free:auto"):
        return "무료 모델"
    key = target[5:] if target.startswith("free:") else target
    try:
        return M.get_model(key)["label"]
    except Exception:
        return key.split("/")[-1]


def summary() -> dict:
    """화면용: 칸 표 · 노력 표 · 기본이 자동인가 · 쓸 수 있나."""
    c = cfg()
    return {"default_auto": bool(c.get("default_auto", True)), "usable": usable(),
            "levels": [{"name": lv["name"], "target": lv["target"], "label": target_label(lv["target"]), "allowed": allowed(lv["target"], c)}
                       for lv in c["levels"]],
            "efforts": [{"name": e["name"], "label": EFFORT_KO.get(e["name"], e["name"])} for e in c["efforts"]],
            "allow": c["allow"]}


def usable() -> bool:
    return P.has_key("openrouter")


def default_keys() -> list[str]:
    """병철이 따로 고르지 않았을 때 답할 모델: 자동(Jev) — Jev 를 부를 수 없으면 Claude."""
    return [AUTO] if cfg().get("default_auto", True) and usable() else [M.CLAUDE_KEY]


# ---------------------------------------------------------------- Jev 질문
def _ask_options(c: dict) -> dict[str, str]:
    """글 안의 특정 모델 부탁 → 고를 수 있는 target (칸 표에 있는 것 + 구독 Claude 셋, 허용된 것만)."""
    targets: list[str] = []
    for t in [lv["target"] for lv in c["levels"]] + ["claude:haiku", "claude:sonnet", "claude:opus"]:
        if t not in targets and allowed(t, c):
            targets.append(t)
    return {f"m{i}": t for i, t in enumerate(targets)}


def _ask_desc(t: str) -> str:
    if kind_of(t) == "claude":
        return f"The user explicitly asks that Claude {CLAUDE_ALIAS.get(claude_sub(t), claude_sub(t))} answer this (e.g. '{CLAUDE_KO.get(claude_sub(t), 'Claude')}로 답해줘')."
    if t in ("free", "free:auto"):
        return "The user explicitly asks for a free model (e.g. '무료 모델로 해줘')."
    return f"The user explicitly asks for the model {target_label(t)}."


def _questions(c: dict, pool: Optional[list] = None) -> tuple[dict, dict[str, str]]:
    q = {
        "level": jev.score("How hard is this request for an AI assistant? (The user writes in Korean.)", [lv["jev"] for lv in c["levels"]]),
        "effort": jev.score("How much careful thinking does a good answer need?", [e["jev"] for e in c["efforts"]]),
        "code": jev.noul("Does the user ask to change program code, files or the website itself?",
                         "Yes — editing code, files, screens or the site is requested.",
                         "No — only questions, explanations, writing or data lookup."),
        "tools": jev.noul("Does answering need the user's own stored data (memory notes, finance tables, references, past judgments)?",
                          "Yes — it refers to the user's stored records or site data.",
                          "No — general knowledge is enough."),
    }
    from app.modules.chat import digest   # v22: 어느 분야의 orchestra 자료가 필요한가 → 그 분야 압축본만
    for k, d in digest.AREA_JEV.items():
        q[f"area_{k}"] = jev.noul(f"Would answering well need this part of the user's stored data — {d}?",
                                  "Yes — this stored data is relevant to the request.", "No — not relevant.")
    q["fresh"] = jev.noul("Judge only the `request` field, not the earlier conversation (a thank-you, greeting or short reaction needs no lookup). "
                          "Does a correct answer to it depend on recent or current information that an AI model cannot know from its training — "
                          "news, a recent event, product launch or earnings release, today's or recent prices and market moves, "
                          "or words like 'latest', 'now', 'current', 'this week'?",
                          "Yes — it must be checked on the web or in up-to-date data before answering.",
                          "No — timeless knowledge, reasoning or writing is enough.")
    q["follow"] = jev.noul("Is the request only a short continuation of the previous turn — e.g. 'try again', 'go ahead', 'continue', "
                           "a bare choice like '3' or 'yes' — so that the real task is the one in previous_request / recent_conversation?",
                           "Yes — it continues or repeats the previous task.",
                           "No — it is a new, self-contained request.")
    opts: dict[str, str] = {}
    if c.get("honor_requests", True):
        opts = _ask_options(c)
        if opts:
            q["ask"] = jev.choice("Does the user explicitly name which AI model should answer? Mentioning a model only as a topic "
                                  "(e.g. comparing models) does not count.",
                                  {"none": "No specific model is requested.", **{k: _ask_desc(t) for k, t in opts.items()}})
    if pool:   # v51 Jev 배차: 명단 전체 중 어느 모델이 답하면 좋을까 — 수준 칸의 체급 안에서 가장 높은 것을 씀
        from app.modules.chat import conductor
        mq = conductor.chat_question(pool)
        if mq:
            q["model"] = mq
    return q, opts


def _index(score: Optional[float], n: int, bounds: Optional[list] = None) -> int:
    if score is None:
        return min(1, n - 1)
    if bounds and all(b is not None for b in bounds[:-1]):
        for i, b in enumerate(bounds[:-1]):
            if score < b:
                return i
        return n - 1
    return max(0, min(n - 1, int(score + 0.5)))


# ---------------------------------------------------------------- 무료 모델
def _free_model(c: dict, want: str = "free") -> Optional[str]:
    """도구를 쓰는 무료 모델 키. target 이 특정 모델이면 그것, 아니면 config free_model(auto 면 내 모델 중 ':free' → 목록에서 하나 골라 넣음)."""
    if want not in ("free", "free:auto"):
        key = want[5:] if want.startswith("free:") else want
        return key if kind_of(key) == "free" else None
    pref = c.get("free_model") or "auto"
    if pref != "auto":
        return pref if pref.endswith(":free") else None
    mine = [m for m in M.my_models() if m["model_id"].endswith(":free") and m.get("tools") and m.get("enabled")
            and not M.cooling(m["model_id"]) and not M.unusable(m["model_id"])]
    if mine:
        return mine[0]["key"]
    try:
        blocked = M.app_only()
        cat = [m for m in M.catalog("openrouter").get("models", []) if m["model_id"].endswith(":free") and m["tools"]
               and m["model_id"] not in blocked and not M.cooling(m["model_id"]) and not M.unusable(m["model_id"])]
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


def _resolve(target: str, c: dict) -> Optional[tuple[str, Optional[str], str]]:
    """target → (보낼 키, claude 세부 모델, 화면 이름). 쓸 수 없으면 None."""
    if not allowed(target, c):
        return None
    k = kind_of(target)
    if k == "claude":
        sub = claude_sub(target)
        from app.modules.chat.engine import MODELS
        return (M.CLAUDE_KEY, sub if sub in MODELS else "", target_label(target)) if sub in MODELS else None
    key = _free_model(c, target) if k == "free" else target
    if not key:
        return None
    try:
        m = M.get_model(key)
        prov, _ = M.split_key(key)
    except (M.ModelError, P.ProviderError):
        if k != "free":
            return None
        try:
            m = M.add_model(key)
            prov, _ = M.split_key(key)
        except (M.ModelError, P.ProviderError):
            return None
    if not (P.has_key(prov) and m.get("enabled")) or M.cooling(M.split_key(key)[1]) or M.unusable(M.split_key(key)[1]):
        return None
    lab = m["label"]
    if k == "free" and "free" not in lab.lower() and "무료" not in lab:
        lab += " (무료)"
    return key, None, lab


def _prev(tid: int) -> Optional[dict]:
    """이 대화의 바로 앞 병철 말이 자동 고르기였으면 그 결정(meta.route)과 몇 분 전인지. 아니면 None (v46)."""
    from datetime import datetime
    for m in reversed(store.messages(tid, 0, limit=5000)):
        if m["role"] != "user":
            continue
        r = (m.get("meta") or {}).get("route") or {}
        if not r or r.get("fallback") or not isinstance(r.get("level_index"), int):
            return None
        try:
            age = (datetime.now() - datetime.strptime(str(m["created_at"])[:19], "%Y-%m-%d %H:%M:%S")).total_seconds() / 60
        except (TypeError, ValueError, KeyError):
            return None
        return {"route": r, "age_min": age, "text": m["body"] or ""}
    return None


def _context(tid: int) -> str:
    rows = store.recent_messages(tid, 4)
    return "\n".join(f"{r['role']}: {r['body'][:400]}" for r in rows)[-1500:]


# ---------------------------------------------------------------- 결정
def decide(tid: int, text: str) -> dict:
    """→ {"key": 'claude' | '통로:회사/모델:free', "claude_model", "effort", "level", "level_label", "level_index", "effort_label",
          "code", "tools", "requested", "cost_usd", "label", "why", "fallback"}"""
    c = cfg()
    levels, efforts = c["levels"], c["efforts"]
    out: dict[str, Any] = {"fallback": False, "cost_usd": 0.0, "requested": None}
    pool = []
    try:   # v51: Jev 배차 — 쓸 수 있는 대화 모델 전부(구독 Claude · 내 모델(OpenRouter·NVIDIA) · OpenRouter 무료 도구 모델)
        from app.modules.chat import conductor
        if conductor.enabled() and conductor.cfg().get("chat", True):
            pool = conductor.chat_pool(c["allow"])
    except Exception:   # noqa: BLE001
        pool = []
    q, opts = _questions(c, pool)
    prev = _prev(tid)
    state = {"request": text[:6000], "recent_conversation": _context(tid)}
    if prev:
        state["previous_request"] = prev["text"][:1500]
    try:
        res = jev.decide(state, q, model=c.get("jev_model"))
    except (jev.JevError, P.ProviderError) as e:
        t = store.get_thread(tid)
        return {"key": M.CLAUDE_KEY, "claude_model": t.get("model") or "", "effort": None, "fallback": True, "cost_usd": 0.0, "requested": None,
                "label": f"Claude {CLAUDE_KO.get(t.get('model') or '', '기본')}", "why": f"Jev 를 부르지 못해 Claude 기본으로 ({e})"[:300]}
    A = res["answers"]
    cost = float(res.get("cost_usd") or 0)
    # v46.1 (병철 '이어받더라도 단순히 같은 모델로 하면 안 되지'): 잇는 말이면 앞 모델을 베끼지 않고,
    # 앞 부탁 + 이번 말을 한 덩어리로 Jev 에게 다시 물어 '지금 실제로 해야 할 일'의 수준·노력·자료·최신 정보를 새로 매긴다.
    follow_p = jev.p_yes(A.get("follow")) or 0.0
    followed = bool(prev) and prev["age_min"] <= float(c.get("follow_hours", 24)) * 60 and \
        follow_p >= float(c.get("follow_min", 0.6))   # 짧다고 문턱을 낮추지 않음 — '고마워'(0.39)가 앞 부탁으로 묶여 검색까지 갔음
    if followed:
        joined = ("(The new message continues an earlier task. Judge the task that must actually be carried out now: "
                  "if it only says 'try again' or 'go ahead', that is the earlier task itself; if it picks an option or asks for "
                  "one smaller step, judge only that step.)\n"
                  f"Earlier request: {prev['text'][:3000]}\nNew message: {text[:3000]}")
        try:
            res2 = jev.decide({"request": joined, "recent_conversation": state["recent_conversation"]},
                              {k: v for k, v in q.items() if k != "follow"}, model=c.get("jev_model"))
            A = {**res2["answers"], "follow": A.get("follow")}
            cost += float(res2.get("cost_usd") or 0)
        except (jev.JevError, P.ProviderError):
            followed = False    # 다시 묻지 못하면 이번 말만 본 답을 그대로 씀
    lv_s, ef_s = jev.level(A.get("level")), jev.level(A.get("effort"))
    code_p = jev.p_yes(A.get("code")) or 0.0
    tools_p = jev.p_yes(A.get("tools")) or 0.0
    idx = _index(lv_s, len(levels), [lv.get("below") for lv in levels])
    eidx = _index(ef_s, len(efforts))
    why = [f"수준 {levels[idx]['name']}" + (f"({lv_s:.1f})" if lv_s is not None else "")]
    # v46: 대화의 흐름 — ① 앞 부탁을 잇는 말이면 그 말만 보고 매기지 않고 앞 수준·노력·자료 범위를 이어받는다
    #                    ② 점수가 경계 바로 아래라 한 칸 내려갈 뿐이면 앞 모델을 그대로 둔다 (모델이 바뀌면 세션을 새로 시작해 앞 대화가 요약으로 줄어듦)
    fresh_p = jev.p_yes(A.get("fresh")) or 0.0
    if followed:
        why = [f"앞 부탁과 묶어 다시 매김 → 수준 {levels[idx]['name']}" + (f"({lv_s:.1f})" if lv_s is not None else "")]
    elif prev:
        pidx = min(prev["route"]["level_index"], len(levels) - 1)
        age = prev["age_min"]
        if pidx == idx + 1 and age <= float(c.get("sticky_minutes", 30)) and lv_s is not None:
            edge = levels[idx].get("below")
            edge = float(edge) if edge is not None else pidx - 0.5
            if lv_s >= edge - float(c.get("sticky_margin", 0.3)):
                idx = pidx
                why = [f"수준 {levels[idx]['name']}({lv_s:.1f}, 경계 근처라 앞 모델 유지)"]
    web = fresh_p >= float(c.get("fresh_min", 0.5))
    effort = efforts[eidx]["name"]
    out.update(follow=round(follow_p, 2), followed=followed)
    out.update(level=round(lv_s, 2) if lv_s is not None else None, level_index=idx, level_label=levels[idx]["name"], levels_n=len(levels),
               effort_score=round(ef_s, 2) if ef_s is not None else None, code=round(code_p, 2), tools=round(tools_p, 2), cost_usd=cost)

    # 글 안의 특별 요청 ("Opus 로 답해줘")
    target = None
    if opts:
        pick, p = jev.picked(A.get("ask"))
        if pick in opts and (p or 0) >= float(c.get("request_min", 0.8)):
            target = opts[pick]
            out["requested"] = target
            why = [f"병철이 {target_label(target)} 을(를) 콕 집음"]
    if target is None:
        target = levels[idx]["target"]
        # 코드는 Claude 만 고친다 → 최소 code_min 칸
        if code_p >= 0.6 and kind_of(target) != "claude":
            cm = c.get("code_min") or "claude:sonnet"
            cm = _OLD_TARGET.get(cm, cm)
            j = next((i for i, lv in enumerate(levels) if lv["target"] == cm), None)
            target = levels[j]["target"] if j is not None and j > idx else cm
            why.append("코드를 고쳐야 해 Claude")
    # v51 Jev 배차: 수준 칸이 정해지면 그 칸의 체급(conductor bands) 안에서 Jev 가 매긴 확률이 가장 높은 모델.
    # 병철이 콕 집었거나(requested) 코드를 고쳐야 하면(Claude 만) 건너뜀. 못 고르면 예전처럼 칸의 target.
    if pool and not out.get("requested") and code_p < 0.6:
        try:
            from app.modules.chat import conductor
            pk = conductor.chat_pick(levels[idx]["name"], A, pool)
        except Exception:   # noqa: BLE001
            pk = None
        if pk:
            target = f"claude:{pk['claude_model']}" if pk.get("claude_model") else pk["key"]
            why.append(f"Jev 배차 {pk['label']}({round(pk['p'] * 100)}%)")
            out["conductor"] = {"pick": pk["id"], "p": pk["p"], "pool": len(pool)}
    # v46.1 (병철 '검색이 가능한 모델과 설명하는 모델을 분리'): 최신 정보가 필요하면 검색 담당(웹 검색이 되는 구독 Claude, 기본 Haiku)이
    # 먼저 사실만 모으고, 설명은 수준에 맞게 고른 모델(무료 모델 포함)이 그 자료로 한다. 코드를 고치는 일은 나누지 않는다.
    search = None
    st = str(c.get("search_target") or "claude:haiku")
    if web and c.get("split_search", True) and "claude" in c["allow"] and kind_of(st) == "claude" and code_p < 0.6:
        from app.modules.chat.engine import MODELS as _CM
        if claude_sub(st) in _CM:
            search = {"model": claude_sub(st), "label": target_label(st)}
    # 쓸 수 없으면(무료 모델 없음·허용 밖) 위 칸으로 올라가 보고, 위에 없으면 아래 칸으로
    tried = [target]
    got = _resolve(target, c)
    j0 = next((i for i, lv in enumerate(levels) if lv["target"] == target), idx)
    for j in list(range(j0 + 1, len(levels))) + list(range(j0 - 1, -1, -1)):
        if got is not None:
            break
        t2 = levels[j]["target"]
        if t2 in tried:
            continue
        tried.append(t2)
        got = _resolve(t2, c)
        if got:
            why.append(f"{target_label(target)} 은(는) 쓸 수 없어 {levels[j]['name']} 칸")
            target = t2
    if got is None:   # 그래도 없으면 구독 Claude 기본
        got = (M.CLAUDE_KEY, "", "Claude 기본")
        why.append("쓸 수 있는 칸이 없어 Claude 기본")
        target = "claude"
    key, sub, label = got
    out["target"] = target
    # v22: orchestra 자료를 볼까 — tools 확률(전체) + 분야별 확률. 필요 없으면 도구 없이 가볍게 답
    from app.modules.chat import digest
    area_p = {k: round(jev.p_yes(A.get(f"area_{k}")) or 0.0, 2) for k in digest.AREAS}
    need_db = tools_p >= float(c.get("db_min", 0.5)) or any(p >= 0.8 for p in area_p.values()) or code_p >= 0.6
    need = need_db or web      # v46: 최신 정보가 필요하면 '도구 없이 바로 답'으로 보내지 않는다(웹 검색을 해야 함)
    areas = [k for k, p in sorted(area_p.items(), key=lambda kv: -kv[1]) if p >= float(c.get("area_min", 0.5))] if need else []
    if need_db and not areas:
        areas = [max(area_p, key=area_p.get)] if area_p else []
    out["db"] = {"need": need, "p": round(tools_p, 2), "areas": areas, "area_p": area_p, "web": web, "fresh": round(fresh_p, 2)}
    if not need:
        why.append("자료: 안 봄(바로 답)")
    else:
        why.append("자료: " + " + ".join(([("·".join(digest.AREAS[a] for a in areas) + " 압축본 + 도구")] if areas else [])
                                       + (["웹 검색(최신 정보)"] if web else [])))
    # 토큰 절약(2026-10-14): 자동으로는 노력을 effort_cap(기본 high)보다 높이지 않는다 — 'max' 는 생각 토큰이 몇 배.
    # 병철이 모델을 콕 집어 부탁한 경우(requested)는 Jev 가 고른 그대로.
    cap = c.get("effort_cap") or "high"
    order = [e["name"] for e in efforts]
    if not out.get("requested") and effort in order and cap in order and order.index(effort) > order.index(cap):
        why.append(f"노력 {EFFORT_KO.get(effort, effort)}→{EFFORT_KO.get(cap, cap)}(자동 상한)")
        effort = cap
    if search:
        out["search"] = search
        why.append(f"검색 {search['label']} → 설명 {label}")
    if key == M.CLAUDE_KEY:
        out.update(key=key, claude_model=sub, effort=effort, effort_label=EFFORT_KO.get(effort, effort),
                   label=f"{label} · 노력 {EFFORT_KO.get(effort, effort)}",
                   why=" · ".join(why + [f"생각 깊이 {EFFORT_KO.get(effort, effort)}" + (f"({ef_s:.1f})" if ef_s is not None else "")]))
    else:
        out.update(key=key, claude_model=None, effort=None, label=label, why=" · ".join(why + ["무료 모델로"]))
    return out


# ---------------------------------------------------------------- 막히면 다른 모델로 (v22, 병철 요청 2026-10-11)
MAX_SWITCH = 3          # 한 차례(병철 말 하나)에 바꿔 묻는 최대 횟수
FREE_CANDIDATES = 5     # Jev 에게 보여 줄 무료 후보 수
_BAD_WORDS = ("guard", "safety", "embed", "audio", "image", "lyria", "omni", "content-safety", "typesafe/", "router")


def _free_candidates(exclude: set[str], c: dict) -> list[dict]:
    """다른 무료 도구 모델 후보: 내 모델(켜진 것) 먼저, 모자라면 목록에서. 막힌·쉬는·앱 전용·이번 차례에 쓴 모델은 뺀다."""
    if "free" not in c["allow"]:
        return []
    blocked = M.app_only()
    out, seen = [], set(exclude)
    for m in M.my_models():
        if (m["key"] not in seen and m.get("tools") and not any(w in m["model_id"] for w in _BAD_WORDS) and (m.get("price_in") or 0) == 0 and (m.get("price_out") or 0) == 0
                and m["model_id"] not in blocked and not M.cooling(m["model_id"]) and not M.unusable(m["model_id"])
                and P.has_key(M.split_key(m["key"])[0])):
            out.append({"key": m["key"], "label": m["label"], "ctx": m.get("context_length"), "company": m.get("company"), "mine": True})
            seen.add(m["key"])
    try:
        cat = M.catalog("openrouter").get("models", [])
    except P.ProviderError:
        cat = []
    from app.modules.chat import probe
    pt = probe.table()
    cat = sorted(cat, key=lambda m: ((pt.get(m["model_id"]) or {}).get("state") not in ("ok", "loose"), -(m.get("created") or 0)))
    for m in cat:
        if len(out) >= FREE_CANDIDATES:
            break
        if (m["key"] in seen or not m["tools"] or (m.get("price_in") or 0) or (m.get("price_out") or 0) or m["model_id"] == "openrouter/free"
                or m["model_id"] in blocked or M.cooling(m["model_id"]) or M.unusable(m["model_id"]) or (m.get("context_length") or 0) < 32000
                or any(w in m["model_id"] for w in _BAD_WORDS)):
            continue
        out.append({"key": m["key"], "label": m["name"], "ctx": m.get("context_length"), "company": m.get("company"), "mine": False})
        seen.add(m["key"])
    return out[:FREE_CANDIDATES]


def failover(tid: int, turn_id: int, failed_key: str, failed_label: str, reason: str) -> Optional[dict]:
    """한 모델이 막혔을 때(요청 몰림·제공사 바쁨·앱 전용 등) Jev 가 남은 후보 중 하나를 고른다.
    후보 = 다른 무료 도구 모델(최대 5) + 이번 차례에 아직 안 쓴 구독 Claude(허용될 때). Jev 를 못 부르면 첫 무료 후보 → Claude.
    → {"key", "claude_model", "effort", "label", "why"} 또는 None(바꿀 곳이 없거나 이미 MAX_SWITCH 번 바꿈)."""
    c = cfg()
    runs = [r for r in store.runs(tid) if r.get("turn_id") == turn_id]
    if sum(1 for r in runs if r.get("state") == "실패") > MAX_SWITCH:
        return None
    used = {r.get("model") or "" for r in runs if (r.get("engine") or "claude") != "claude"} | {failed_key}
    claude_used = any((r.get("engine") or "claude") == "claude" for r in runs)
    msgs = [m for m in store.messages(tid, 0, limit=5000) if m["id"] == turn_id]
    text = msgs[0]["body"] if msgs else ""
    route = ((msgs[0].get("meta") or {}).get("route") or {}) if msgs else {}
    cands = _free_candidates(used, c)
    if reason == P.CONTEXT_OUT:   # v28 대화가 길어 막힘 → 더 길게 읽는 모델만 (앞 대화는 줄여서 넘김)
        try:
            need = (M.get_model(failed_key).get("context_length") or 0) if failed_key != M.CLAUDE_KEY else 0
        except M.ModelError:
            need = 0
        cands = [x for x in cands if (x.get("ctx") or 0) > need] or cands
    opts: dict[str, dict] = {f"f{i}": x for i, x in enumerate(cands)}
    if "claude" in c["allow"] and not claude_used:
        sub = claude_sub(route.get("target") or "") if kind_of(route.get("target") or "") == "claude" else "haiku"
        opts["claude"] = {"key": M.CLAUDE_KEY, "claude_model": sub, "label": f"Claude {CLAUDE_KO.get(sub, sub)}", "effort": route.get("effort")}
    if not opts:
        return None
    pick, why = None, ""
    if len(opts) > 1 and usable():
        desc = {}
        for k, x in opts.items():
            if k == "claude":
                desc[k] = (f"{x['label']} — the user's paid subscription model: strongest and can edit code, but slower and uses the user's quota. "
                           "Choose it for hard, long or code-changing requests, or when no free model fits.")
            else:
                desc[k] = (f"{x['label']} ({x.get('company') or ''}) — free model, context {round((x.get('ctx') or 0) / 1000)}k tokens"
                           + (", already in the user's model list" if x.get("mine") else "") + ". Good enough for simple and moderate requests.")
        try:
            res = jev.decide({"request": text[:4000], "failed_model": f"{failed_label} ({reason})",
                              "level": route.get("level_label") or ""},
                             {"pick": jev.choice("The first AI model was blocked. Which remaining model should answer this request instead? "
                                                 "Prefer a free model when it can handle the request well.", desc)},
                             model=c.get("jev_model"))
            p, pr = jev.picked(res["answers"].get("pick"))
            if p in opts:
                pick, why = p, f"Jev 가 고름({round((pr or 0) * 100)}%)"
        except (jev.JevError, P.ProviderError) as e:
            why = f"Jev 를 못 불러 순서대로 ({str(e)[:80]})"
    if pick is None:
        pick = next(iter(opts))
        why = why or ("후보가 하나라 그것으로" if len(opts) == 1 else "Jev 를 쓸 수 없어 목록 순서대로")
    x = opts[pick]
    if pick != "claude":
        try:
            m = M.get_model(x["key"])
            if not m.get("enabled"):
                M.update_model(x["key"], enabled=1)
        except M.ModelError:
            try:
                M.add_model(x["key"])
            except (M.ModelError, P.ProviderError):
                return None
        return {"key": x["key"], "claude_model": None, "effort": None, "label": x["label"], "why": why}
    return {"key": M.CLAUDE_KEY, "claude_model": x["claude_model"] or "", "effort": x.get("effort"), "label": x["label"], "why": why}
