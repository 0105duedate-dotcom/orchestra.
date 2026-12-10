"""Jev 배차 — orchestra 의 모든 LLM 일을 Jev 가 맞는 모델에 나눠 맡긴다 (v51, 병철 2026-11-15
'쓸 수 있는 모든 모델 Jev 가 사용할 수 있게 · 다른 모든 기능에 가용한 LLM 들 전부 Jev 가 선별해서 접근 · 적합하게 조정').

생각의 순서
  1) 명단(pool): 지금 부를 수 있는 모델을 전부 모은다.
       글 정리(kind "text") = 구독 Claude · 무료 통로(mistral·gemma·openrouter·groq·nvidia·cerebras·cohere …)마다 고른 모델 · Gemini(마지막 예비)
       대화(kind "chat")    = 구독 Claude Haiku/Sonnet/Opus · '내 모델'(OpenRouter·NVIDIA, 도구 지원) · OpenRouter 무료 도구 모델 몇 개
     모델마다 체급(tier 1~5)과 특징(note) — config ai_providers.json "conductor.profiles"(이름 정규식), 없으면 아래 PROFILES.
  2) 실적 장부(표 conductor_calls): 일·모델마다 성공/실패, 걸린 초, 실패 이유(한국어 아님·너무 짧음·막힘 …). 최근 14일을 Jev 에게 보여 준다.
  3) 일 목록(TASKS, config "conductor.tasks" 로 덮어씀): 일마다 무엇이 중요한가(영어 설명 — Jev 가 읽음)·중요도·Claude 허용.
  4) Jev 에게 묻기: state = 일 설명 + 글 길이, 질문 = choice(모델마다 '이름: 특징. 체급. 이 일의 실적. 지금 바쁜가').
     답의 확률 순서 = 시도 순서(1등이 막히면 2등 …). 같은 일은 ttl_min(기본 180분) 동안 결정을 다시 씀 — 1등이 최근 두 번 실패하면 바로 다시 물음.
     Jev 를 못 부르면 체급·실적으로 줄을 세움(heuristic). 결정은 data/conductor.json 에 남겨 화면(설정 → Jev 배차)에 보임.
  5) 버리기(reject): 부른 쪽이 답을 버리면(한국어 아님·너무 짧음) 그 일에서 그 모델을 30분 뺀다 — 같은 일을 다시 부르면 다음 모델로.
일을 부르는 쪽: textllm.text_llm(task=…) · free_llm.ask_json(task=…) · autoroute(대화의 자동 고르기).
"""
from __future__ import annotations

import json
import re
import threading
import time
from pathlib import Path
from typing import Any, Optional

from app.core.db import DATA_DIR, get_conn
from app.modules.chat import providers as P

STATE_PATH = Path(DATA_DIR) / "conductor.json"
_LOCK = threading.Lock()
_REJECT: dict[tuple[str, str], float] = {}      # (일, 모델) → 언제까지 뺄지
_MEM: dict[str, dict] = {}                       # 일 → 마지막 결정
MAX_OPTIONS = 14

# 체급·특징 — 위에서부터 처음 맞는 것. 'id' = 통로:모델 (예: nvidia:z-ai/glm-5.3-flash, claude:sonnet, gemma:gemma-4-31b-it)
PROFILES = [
    (r"^vertex:", 5, "Google Gemini Pro on Vertex AI, paid from the user's prepaid 90-day cloud credit: deep reasoning, reads up to 1M tokens of source material, "
                     "very good Korean, reliable JSON; spends credit, so it is meant for heavy, quality-first analysis"),
    (r"^claude(:opus)?$", 5, "Anthropic Claude Opus via the user's subscription: the best Korean writing and the deepest reasoning; slow (1-3 min) and spends limited subscription quota"),
    (r"^claude:sonnet$", 4, "Anthropic Claude Sonnet via the user's subscription: excellent Korean writing and careful analysis; slower and spends subscription quota"),
    (r"^claude:haiku$", 3, "Anthropic Claude Haiku via the user's subscription: fast, good Korean, light reasoning; spends a little subscription quota"),
    (r"nemotron-3(\.5)?-ultra|nemotron-ultra", 4, "NVIDIA Nemotron Ultra (very large): strong reasoning and long answers, decent Korean, free"),
    (r"mistral-large", 4, "Mistral Large: strong general model, good multilingual writing and reliable JSON, free tier"),
    (r"glm-5", 4, "Zhipu GLM 5: strong reasoning and tool use, good Korean, free"),
    (r"kimi-k2", 4, "Moonshot Kimi K2: strong reasoning and long context, free"),
    (r"deepseek-(v|r)\d", 4, "DeepSeek: strong reasoning, can be slow on free hosts, free"),
    (r"qwen3", 3, "Alibaba Qwen 3: good reasoning and multilingual, free"),
    (r"nemotron-3(\.5)?-super|nemotron-super", 3, "NVIDIA Nemotron Super: solid mid-size model, free"),
    (r"gpt-oss-120b", 3, "OpenAI gpt-oss-120b (open weights): good reasoning but sometimes answers in English, free"),
    (r"groq/compound", 3, "Groq Compound: very fast, small per-minute token budget (short inputs only), free"),
    (r"gemma-4|gemma-3-27b", 3, "Google Gemma (open model): good Korean, moderate reasoning, generous free quota"),
    (r"^gemini", 3, "Google Gemini Flash: good Korean and long inputs, but shares its quota with YouTube video watching — use as a reserve"),
    (r"mistral-medium|mistral-small", 3, "Mistral Medium/Small: fast, reliable JSON, decent Korean, free tier"),
    (r"command-a|command-r", 3, "Cohere Command: good multilingual writing, small monthly quota"),
    (r"minimax-m", 3, "MiniMax: long context, decent reasoning, free"),
    (r"llama-3\.3-70b|llama-4", 2, "Meta Llama: fast, weaker Korean, free"),
    (r"gpt-oss-20b|-flash$|-mini|-small", 2, "Small fast model: fine for short, simple jobs, free"),
    (r"openrouter/free", 2, "OpenRouter free router: picks any free model — unpredictable quality"),
]
DEFAULT_TIER = (2, "Free model with unknown strengths")

# 일 목록 — desc 는 Jev 가 읽는 영어 설명. weight: quality(품질 우선) | balanced | cheap(가볍고 빠르게). claude: 구독 Claude 를 후보에 넣을지
# vertex: Vertex AI(크레딧, v58)를 후보에 넣을지 — 무거운 추론 일만. .env ENABLE_VERTEX=false 면 어느 일에서도 빠짐(원클릭 스위치)
TASKS: dict[str, dict] = {
    "finance.news": {"ko": "보유 종목 호재·악재 정리", "weight": "balanced", "claude": False,
                     "desc": "Read many news snippets about one stock and write a structured Korean JSON summary of good/bad news with sources. Accuracy and natural Korean matter; runs often."},
    "finance.news_key": {"ko": "주가를 움직인 핵심 호재·악재", "weight": "balanced", "claude": False,
                         "desc": "Pick the few news items that actually moved a stock and explain why, in Korean JSON."},
    "finance.narrative": {"vertex": True, "ko": "섹터 내러티브", "weight": "balanced", "claude": False,
                          "desc": "Summarise the market narratives of one sector from news, in Korean JSON, tracking which stories persist."},
    "finance.briefing": {"ko": "아침 사전 정리", "weight": "balanced", "claude": False,
                         "desc": "Before 9am, condense overnight US market news, expert comments or Korean morning broadcasts into Korean JSON notes for a newspaper. Several of these run at once — spread them over different models."},
    "finance.paper": {"vertex": True, "ko": "아침 신문 면 쓰기", "weight": "quality", "claude": False,
                      "desc": "Write one page of a Korean morning newspaper (long, well-structured Korean articles in JSON) from prepared notes. Long, fluent Korean output matters most."},
    "finance.duel": {"vertex": True, "ko": "리포트 대결 (매수·매도·심판)", "weight": "quality", "claude": True,
                     "desc": "Debate a stock: build the strongest case for one side on given issues, attack the opponent's core evidence, defend, or judge. Must be precise, cite sources, and be written entirely in Korean. Quality matters most; runs a few times a day."},
    "finance.reports": {"ko": "레포트 논리 뽑기 (기사·증권사 PDF)", "weight": "quality", "claude": False,
                        "desc": "Read one article or one broker research PDF and extract each analyst report's reasoning as exact verbatim quotes from the text (copied character for character) plus a plain Korean one-line gloss, in JSON. A program checks every quote against the text, so exact copying matters most; never invent firms, numbers or quotes."},
    "finance.build": {"vertex": True, "ko": "기업 분석 1단계 초안 (해자·패러다임·호재악재·배당·업황)", "weight": "quality", "claude": True,
                      "desc": "From given research material only (no web), write a Korean JSON draft of five stock-selection angles: moat, paradigm scenarios with probabilities, long-term catalysts and risks, dividend and balance sheet, industry cycle. Never invent facts or quotes; cite given ids. Quality matters most; runs on demand."},
    "youtube.lens": {"vertex": True, "ko": "유튜브 분야 렌즈 (가장 중요)", "weight": "quality", "claude": True,
                     "desc": "Think through a YouTube video summary with a subject lens (finance: thesis, causal chain, second-order effects, counter-arguments, "
                             "what to check; also insurance, social problems, culture) and write long, precise Korean JSON. This is the user's most "
                             "important feature: it feeds the morning newspaper and company research reports, and runs only on demand — quality first."},
    "youtube.subs": {"ko": "유튜브 자막 정리", "weight": "balanced", "claude": False,
                     "desc": "Summarise a long video transcript chunk into Korean JSON (facts, numbers, opinions). Long input; many chunks."},
    "youtube.evidence": {"ko": "유튜브 요약 → 근거 카드", "weight": "cheap", "claude": False,
                         "desc": "Extract evidence cards (one claim each, tickers, numbers, bull/bear stance, confidence) from a finance video summary JSON. Short Korean JSON; cheap and fast is fine."},
    "evidence.ib_quote": {"ko": "IB 의견 기사 → 종목·목표가", "weight": "cheap", "claude": False,
                          "desc": "From short English news headlines about broker rating changes, extract ticker, company, price target, action and rating as JSON. Short; cheap and fast is fine."},
    "evidence.link_drop": {"ko": "넣은 기사 링크 → 신문 재료 정리", "weight": "balanced", "claude": False,
                           "desc": "Read one news article or source document the user dropped in, and write a Korean JSON summary plus a few key claims for the morning newspaper. "
                                   "Numbers and quotes must be copied exactly from the text (a program checks them); never invent. Runs a few dozen times a night."},
    "insurance.tech_product": {"ko": "신기술 보험 기사 → 상품 정리", "weight": "cheap", "claude": False,
                               "desc": "From short news titles/snippets about insurance and new technology (AI, autonomous vehicles, drones, robots), decide which report a specific insurance product launch and extract product, insurer, coverage type, country and a one-line Korean summary as JSON. Names must be copied exactly from the text; never invent. Short; cheap and fast is fine."},
    "youtube.classify": {"ko": "유튜브 분야 판정", "weight": "cheap", "claude": False,
                         "desc": "Decide which subject areas a video summary belongs to. Short JSON; cheap and fast is fine."},
    "reference.musing": {"ko": "단상 문체 배우기", "weight": "quality", "claude": False,
                         "desc": "Study the user's short Korean essays and describe their writing style precisely in Korean JSON. Subtle Korean reading matters."},
    "reference.image": {"ko": "이미지 주제 풀기", "weight": "cheap", "claude": False,
                        "desc": "Turn a short Korean theme into English image-search keywords in JSON. Short and simple."},
    "reference.classify": {"ko": "레퍼런스 분류·이름 짓기", "weight": "cheap", "claude": False,
                           "desc": "Classify a text or name a theme in short JSON. Simple; cheap and fast is fine."},
    "ackman.filter": {"ko": "에크먼 기사·영상 거르기 (투자·매크로만)", "weight": "cheap", "claude": False,
                      "desc": "From short English news titles or YouTube titles/descriptions about Bill Ackman / Pershing Square, keep only those about investing, stocks, positions, markets or macro (Fed, rates, economy) and drop politics, universities and social issues. Return JSON per item. Short; cheap and fast is fine."},
    "ackman.segment": {"ko": "에크먼 인터뷰·기사 세그먼트 라벨 (투자 vs 정치·대학 노이즈)", "weight": "cheap", "claude": False,
                       "desc": "Label each numbered segment of a Bill Ackman interview or article (topic/timestamp chunks) as INVESTMENT, MACRO, COMPANY, GOVERNANCE, NOISE_POLITICS, NOISE_CAMPUS or NOISE_OTHER. Return JSON {segments:[{i,label,why}]}. Short; cheap and fast is fine."},
    "ackman.extract": {"ko": "에크먼 자료 → 코퍼스 한 줄", "weight": "balanced", "claude": False,
                       "desc": "Read one article, interview summary or copied social-media thread by or about Bill Ackman and write a Korean JSON entry: title, tickers, category (macro/company/valuation/governance/post_mortem), outcome, summary and short verbatim key quotes copied exactly from the text. Never invent quotes or numbers."},
    "ackman.analysis": {"ko": "에크먼 렌즈 종목 분석 (Vertex 가 막힐 때만)", "weight": "quality", "claude": True,
                        "desc": "Score one stock against Pershing Square's eight investment principles (Pass/Watch/Fail with reasons), compare with Bill Ackman's past wins and post-mortems from the given corpus, and give a structured Korean JSON view (Long/Pass/Short lens opinion, catalysts, kill switch). Use only the given facts; cite corpus ids. Quality matters most; runs on demand."},
    "generic": {"ko": "기타 글 정리", "weight": "balanced", "claude": False,
                "desc": "Turn the given Korean text into a structured Korean JSON answer."},
}
WEIGHT_EN = {"quality": "Output quality matters most — prefer the strongest model that writes good Korean.",
             "balanced": "Balance quality with speed and free quota — a strong free model is ideal; save the subscription model for harder work.",
             "cheap": "This is a simple job — prefer a fast, light free model and keep strong models free for harder work."}


# ---------------------------------------------------------------- 설정
def cfg() -> dict:
    c = {"enabled": True, "ttl_min": 180, "reject_min": 30, "stats_days": 14, "jev_model": None, "chat": True,
         "bands": {"기초": [1, 4], "보통": [3, 4], "어려움": [4, 5], "아주 어려움": [5, 5]}}
    try:
        c.update({k: v for k, v in (P.config().get("conductor") or {}).items() if not k.startswith("_")})
    except Exception:   # noqa: BLE001
        pass
    return c


def enabled() -> bool:
    return bool(cfg().get("enabled", True))


def task_spec(task: Optional[str]) -> dict:
    t = task or "generic"
    base = TASKS.get(t) or TASKS.get(t.split(":")[0]) or TASKS.get(t.rsplit(".", 1)[0]) or TASKS["generic"]
    over = (cfg().get("tasks") or {}).get(t) or {}
    return {**base, **{k: v for k, v in over.items() if not str(k).startswith("_")}, "name": t}


def profile(uid: str, label: str = "") -> tuple[int, str]:
    low = uid.lower()
    for item in (cfg().get("profiles") or []):
        try:
            if re.search(item["match"], low):
                return int(item.get("tier") or 2), str(item.get("note") or label)
        except (KeyError, re.error, TypeError, ValueError):
            continue
    for pat, tier, note in PROFILES:
        if re.search(pat, low):
            return tier, note
    return DEFAULT_TIER


# ---------------------------------------------------------------- 실적 장부
def _ensure() -> None:
    conn = get_conn()
    try:
        with conn:
            conn.execute("CREATE TABLE IF NOT EXISTS conductor_calls (id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT NOT NULL DEFAULT (datetime('now','localtime')),"
                         " task TEXT NOT NULL, unit TEXT NOT NULL, ok INTEGER NOT NULL, secs REAL, why TEXT)")
            conn.execute("CREATE INDEX IF NOT EXISTS conductor_calls_unit ON conductor_calls(unit, at)")
            # v51.2: JSON 해석 버그(<thought> 생각 글)로 생긴 실패 줄 — 모델 탓이 아니라 지움 (그 전 기록만, 여러 번 돌아도 같음)
            conn.execute("DELETE FROM conductor_calls WHERE ok = 0 AND why LIKE 'JSON 이 아닌 답%' AND at < '2026-11-15 19:05:00'")
    finally:
        conn.close()


_READY = False


def _db(sql: str, params=(), write: bool = False) -> list[dict]:
    global _READY
    if not _READY:
        _ensure()
        _READY = True
    conn = get_conn()
    try:
        if write:
            with conn:
                conn.execute(sql, params)
            return []
        return [dict(r) for r in conn.execute(sql, params).fetchall()]
    finally:
        conn.close()


def record(task: Optional[str], uid: str, ok: bool, secs: Optional[float] = None, why: str = "") -> None:
    """한 번 부른 결과를 장부에. 실패가 쌓이면 다음 결정에서 Jev 가 보고 피함."""
    try:
        _db("INSERT INTO conductor_calls (task, unit, ok, secs, why) VALUES (?, ?, ?, ?, ?)",
            (task or "generic", uid, 1 if ok else 0, round(secs, 1) if secs is not None else None, (why or "")[:200]), write=True)
        _db("DELETE FROM conductor_calls WHERE at < datetime('now','localtime','-60 days')", write=True) if int(time.time()) % 97 == 0 else None
    except Exception:   # noqa: BLE001  (장부를 못 써도 일은 계속)
        pass


def reject(task: Optional[str], uid: str, why: str) -> None:
    """부른 쪽이 답을 버림(한국어 아님·너무 짧음 …) — 실패로 적고 이 일에서 잠시 뺌."""
    record(task, uid, False, None, why)
    _REJECT[(task or "generic", uid)] = time.time() + float(cfg().get("reject_min", 30)) * 60


def _rejected(task: str, uid: str) -> bool:
    until = _REJECT.get((task, uid))
    return bool(until and until > time.time())


def stats(task: Optional[str] = None) -> dict[str, dict]:
    """모델마다 {n, ok, secs, task_n, task_ok, busy(10분 안 부른 수), last_why}."""
    days = int(cfg().get("stats_days", 14))
    try:
        rows = _db("SELECT unit, task, ok, secs, why, at FROM conductor_calls WHERE at >= datetime('now','localtime',?) ORDER BY id",
                   (f"-{days} days",))
    except Exception:   # noqa: BLE001
        rows = []
    now = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(time.time() - 600))
    recent3 = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(time.time() - 3 * 86400))
    out: dict[str, dict] = {}
    for r in rows:
        s = out.setdefault(r["unit"], {"n": 0, "ok": 0, "secs": [], "task_n": 0, "task_ok": 0, "busy": 0, "last_why": "", "fails_1h": 0,
                                       "last_ok": None, "streak": 0, "ok3": 0, "hard3": 0})
        s["n"] += 1
        s["last_ok"] = bool(r["ok"])
        soft = not r["ok"] and _transient(r["why"])
        if not soft:   # 요청 몰림·잠시 쉼(429·503·시간 초과)은 '안 됨'으로 세지 않음 — 곧 풀리므로
            s["streak"] = 0 if r["ok"] else s["streak"] + 1      # 끝에서부터 이어진 진짜 실패 수
        if r["at"] >= recent3:
            s["ok3"] += r["ok"]
            s["hard3"] += 0 if (r["ok"] or soft) else 1
        s["ok"] += r["ok"]
        if r["secs"] is not None and r["ok"]:
            s["secs"].append(r["secs"])
        if task and r["task"] == task:
            s["task_n"] += 1
            s["task_ok"] += r["ok"]
        if r["at"] >= now:
            s["busy"] += 1
        if not r["ok"]:
            s["last_why"] = r["why"] or ""
            if r["at"] >= time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(time.time() - 3600)) and (not task or r["task"] == task):
                s["fails_1h"] += 1
    for s in out.values():
        xs = sorted(s.pop("secs"))
        s["secs"] = xs[len(xs) // 2] if xs else None
    return out


# ---------------------------------------------------------------- 명단
def _unit(uid: str, label: str, **kw) -> dict:
    tier, note = profile(uid, label)
    return {"id": uid, "label": label, "tier": tier, "note": note, **kw}


def text_pool(task: str, prompt_len: int = 0) -> list[dict]:
    """글 정리 일에 부를 수 있는 모델. id = 'claude' | 'gemini' | '<통로>:<모델>'."""
    from app.modules.chat import models as M
    from app.modules.youtube import textllm as T
    spec = task_spec(task)
    out: list[dict] = []
    if spec.get("claude"):
        ok, _ = T.claude_usable()
        if ok:
            sub = (P.config().get(T.CLAUDE_MODEL_KEY) or "").strip().lower()
            out.append(_unit(f"claude:{sub}" if sub else "claude", f"Claude {sub.title() or '구독 기본'}", channel="claude", model=sub))
    if spec.get("vertex"):   # v58: 크레딧으로 쓰는 Vertex Pro — 스위치·로그인·금액 상한이 모두 될 때만 명단에
        try:
            from app.modules.chat import vertex as V
            if V.ready()[0]:
                for mid in V.live_models()[:2]:
                    out.append(_unit(f"vertex:{mid}", f"{mid} (Vertex·크레딧)", channel="vertex", model=mid))
        except Exception:   # noqa: BLE001
            pass
    for ch in T._order():
        if ch == "gemini":
            try:
                from app.modules.youtube import store as S
                if S.ready()[0]:
                    out.append(_unit("gemini", "Gemini Flash", channel="gemini", model=""))
            except Exception:   # noqa: BLE001
                pass
            continue
        try:
            if not T._usable(ch):
                continue
            lim = T.YT_MAX_CHARS.get(ch)
            if lim and prompt_len > lim:
                continue
            for mid in T.candidates(ch, n=4 if ch == "nvidia" else 3):
                if M.cooling(mid):
                    continue
                out.append(_unit(f"{ch}:{mid}", f"{mid.split('/')[-1]} ({ch})", channel=ch, model=mid))
        except Exception:   # noqa: BLE001
            continue
    seen, uniq = set(), []
    for u in out:
        if u["id"] not in seen:
            seen.add(u["id"])
            uniq.append(u)
    return uniq


def chat_pool(allow: list[str]) -> list[dict]:
    """대화(도구 부르기)에 쓸 모델. id = 'claude:haiku|sonnet|opus' | 내 모델 키."""
    from app.modules.chat import models as M
    out: list[dict] = []
    if "claude" in allow:
        for sub in ("haiku", "sonnet", "opus"):
            out.append(_unit(f"claude:{sub}", f"Claude {sub.title()}", key=M.CLAUDE_KEY, claude_model=sub, free=False))
    for m in M.my_models():
        mid = m["model_id"]
        if not (m.get("tools") and P.has_key(M.split_key(m["key"])[0])) or M.cooling(mid) or M.unusable(mid):
            continue
        if not P.auto_ok(M.split_key(m["key"])[0]):   # v60: Gemini 드롭다운 모델은 병철이 고를 때만 (크레딧은 Jev 의 vertex 통로가 따로)
            continue
        free = (m.get("price_in") or 0) == 0 and (m.get("price_out") or 0) == 0
        if (free and "free" not in allow) or (not free and "paid" not in allow):
            continue
        u = _unit(m["key"], m["label"], key=m["key"], claude_model=None, free=free, ctx=m.get("context_length"))
        out.append(u)
    try:   # OpenRouter 무료 도구 모델도 몇 개 (내 모델에 없으면 고를 때 넣음)
        from app.modules.chat import autoroute as AR
        for x in AR._free_candidates({u["id"] for u in out}, AR.cfg())[:3]:
            out.append(_unit(x["key"], x["label"], key=x["key"], claude_model=None, free=True, ctx=x.get("ctx")))
    except Exception:   # noqa: BLE001
        pass
    return out


def describe(u: dict, st: dict, task: Optional[str] = None) -> str:
    s = st.get(u["id"]) or {}
    bits = [f"{u['label']}: {u['note']}.", f"Strength tier {u['tier']}/5."]
    if u.get("ctx"):
        bits.append(f"Reads up to {round(u['ctx'] / 1000)}k tokens.")
    if u.get("key") and u.get("claude_model") is None:
        bits.append("Can call the user's orchestra data tools.")
    if s.get("task_n"):
        bits.append(f"On this task: {s['task_ok']}/{s['task_n']} usable answers.")
    elif s.get("n"):
        bits.append(f"Recent record (all tasks): {s['ok']}/{s['n']} usable" + (f", ~{round(s['secs'])}s each" if s.get("secs") else "") + ".")
    else:
        bits.append("No track record yet.")
    if s.get("fails_1h"):
        bits.append(f"Failed {s['fails_1h']} time(s) in the last hour ({s.get('last_why', '')[:60]}).")
    if s.get("busy", 0) >= 3:
        bits.append(f"Busy: called {s['busy']} times in the last 10 minutes (rate limits are likely).")
    return " ".join(bits)


TRANSIENT = ("429", "잦아", "쉬는", "바쁩", "503", "502", "500", "시간 안에", "timeout", "Timeout", "rate", "몰려", "한도")


def _transient(why: Optional[str]) -> bool:
    w = why or ""
    return any(x in w for x in TRANSIENT) and not any(x in w.lower() for x in ("404", "not found", "제공사가 없", "401", "403"))


PERMANENT = ("404", "찾을 수 없", "제공사가 없", "not found", "no endpoints", "401", "403", "권한", "키가", "invalid", "deprecated", "없어진")


def broken(uid: str, st: dict) -> Optional[str]:
    """v51.1 (병철 '작동 안 하는 LLM 은 최후순위'): 지금 안 되는 모델이면 그 까닭.
    ① 최근(stats_days) 두 번 넘게 불렀는데 한 번도 쓸 만한 답이 없음 ② 마지막이 '없는 모델·권한·키' 같은 오래갈 실패
    ③ 끝에서부터 세 번 넘게 이어서 실패. 요청 몰림·잠시 쉼(429·503·시간 초과)은 세지 않는다(그런 모델은 명단에서 '쉬는 중'으로 잠시 빠짐). 하나라도 맞으면 순서 맨 뒤 (Jev 가 고른 것이라도)."""
    s = st.get(uid) or {}
    if s.get("hard3", 0) >= 2 and s.get("ok3", 0) == 0:      # 최근 3일 진짜 실패만 (요청 몰림은 빼고) — 3일이 지나면 다시 앞으로
        return f"최근 3일 {s['hard3']}번 실패(성공 없음)"
    if s.get("last_ok") is False and any(w in (s.get("last_why") or "").lower() for w in PERMANENT):
        return "없는 모델·권한 오류"
    if s.get("streak", 0) >= 3:
        return f"{s['streak']}번 이어서 실패"
    try:
        from app.modules.chat import models as M
        mid = uid.split(":", 1)[1] if ":" in uid and not uid.startswith("claude") else ""
        why = M.unusable(mid) if mid else None
        if why:
            return str(why)
    except Exception:   # noqa: BLE001
        pass
    return None


def _demote(order: list[dict], st: dict) -> list[dict]:
    """순서는 그대로 두고 안 되는 모델만 맨 뒤로 (그 안에서는 원래 순서)."""
    good = [u for u in order if not broken(u["id"], st)]
    bad = [u for u in order if broken(u["id"], st)]
    for u in bad:
        u["broken"] = broken(u["id"], st)
    return good + bad


def _heuristic(units: list[dict], st: dict, weight: str) -> list[dict]:
    def key(u):
        s = st.get(u["id"]) or {}
        rate = (s.get("ok", 0) + 1) / (s.get("n", 0) + 2)
        claude_pen = 1 if u["id"].startswith("claude") and weight != "quality" else 0
        tier = u["tier"] if weight != "cheap" else 6 - u["tier"]
        return (-(tier - claude_pen * 3) * rate, s.get("busy", 0))
    return sorted(units, key=key)


def _trim(units: list[dict], st: dict, weight: str) -> list[dict]:
    """Jev 에게 보일 후보는 MAX_OPTIONS 개까지 — 실패가 잦은 것·같은 통로의 둘째 모델부터 뺀다."""
    if len(units) <= MAX_OPTIONS:
        return units
    return _heuristic(units, st, weight)[:MAX_OPTIONS]


def _save_state() -> None:
    try:
        STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
        STATE_PATH.write_text(json.dumps(_MEM, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass


def _load_state() -> None:
    if _MEM or not STATE_PATH.exists():
        return
    try:
        _MEM.update(json.loads(STATE_PATH.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        pass


# ---------------------------------------------------------------- 결정
def rank(task: Optional[str], kind: str = "text", prompt_len: int = 0, hint: Optional[str] = None,
         exclude: Optional[set] = None, units: Optional[list[dict]] = None) -> list[dict]:
    """이 일을 맡길 모델 순서 (먼저 부를 것부터). Jev 결정을 ttl 동안 다시 씀."""
    t = task or "generic"
    spec = task_spec(t)
    c = cfg()
    pool = units if units is not None else (text_pool(t, prompt_len) if kind == "text" else [])
    pool = [u for u in pool if u["id"] not in (exclude or set()) and not _rejected(t, u["id"])]
    if not pool:
        return []
    ids = {u["id"]: u for u in pool}
    st = stats(t)
    with _LOCK:
        _load_state()
        mem = _MEM.get(t)
    fresh = mem and time.time() - mem.get("ts", 0) < float(c.get("ttl_min", 180)) * 60
    top_bad = mem and mem.get("order") and (st.get(mem["order"][0]) or {}).get("fails_1h", 0) >= 2
    new_units = mem and any(u not in mem.get("seen", []) for u in ids)
    if fresh and not top_bad and not new_units:
        order = [ids[i] for i in mem["order"] if i in ids]
        rest = [u for u in _heuristic(pool, st, spec["weight"]) if u not in order]
        return _demote(order + rest, st)
    healthy = [u for u in pool if not broken(u["id"], st)]
    order, why, cost, via = _ask_jev(t, spec, healthy or pool, st, prompt_len, hint)   # 안 되는 모델은 Jev 후보에서도 뺌
    rest = [u for u in _heuristic(pool, st, spec["weight"]) if u not in order]
    full = _demote(order + rest, st)
    with _LOCK:
        _MEM[t] = {"ts": time.time(), "at": time.strftime("%Y-%m-%d %H:%M"), "kind": kind, "ko": spec.get("ko", t),
                   "order": [u["id"] for u in full], "labels": [u["label"] for u in full][:6], "probs": why,
                   "via": via, "cost_usd": cost, "seen": list(ids)}
        _save_state()
    return full


def _ask_jev(task: str, spec: dict, pool: list[dict], st: dict, prompt_len: int, hint: Optional[str]):
    from app.modules.chat import jev
    weight = spec.get("weight", "balanced")
    cands = _trim(pool, st, weight)
    if len(cands) == 1 or not jev.available():
        return _heuristic(cands, st, weight), {}, 0.0, "순서(체급·실적)" if len(cands) > 1 else "하나뿐"
    opts = {f"m{i}": describe(u, st, task) for i, u in enumerate(cands)}
    state = {"task": spec["desc"], "priority": WEIGHT_EN.get(weight, ""), "input_size": f"about {prompt_len} characters" if prompt_len else "unknown"}
    if hint:
        state["program_hint"] = f"The program would otherwise start with the '{hint}' channel to spread load — follow it only if it fits."
    try:
        res = jev.decide(state, {"pick": jev.choice("Which AI model should do this task? Weigh how well it fits the task's needs, "
                                                    "its strength, its track record and whether it is busy or failing. "
                                                    "The subscription Claude models spend limited quota.", opts)},
                         model=cfg().get("jev_model") or None, timeout_s=25)
        a = res["answers"].get("pick") or {}
        probs = a.get("probabilities") if isinstance(a.get("probabilities"), dict) else {}
        if not probs and a.get("choice") in opts:
            probs = {a["choice"]: 1.0}
        ranked = sorted(opts, key=lambda k: -float(probs.get(k) or 0))
        order = [cands[int(k[1:])] for k in ranked]
        return order, {cands[int(k[1:])]["id"]: round(float(probs.get(k) or 0), 3) for k in ranked[:6]}, float(res.get("cost_usd") or 0), "Jev"
    except Exception as e:   # noqa: BLE001
        return _heuristic(cands, st, weight), {"error": str(e)[:160]}, 0.0, "순서(Jev 못 부름)"


def chat_pick(levels_name: str, A: dict, pool: list[dict]) -> Optional[dict]:
    """대화: Jev 가 매긴 모델 확률(A['model']) 중 이 수준 칸의 체급 안에서 가장 높은 것."""
    from app.modules.chat import jev
    band = (cfg().get("bands") or {}).get(levels_name)
    if not band or not pool:
        return None
    lo, hi = int(band[0]), int(band[1])
    a = A.get("model") or {}
    probs = a.get("probabilities") if isinstance(a, dict) and isinstance(a.get("probabilities"), dict) else {}
    inband = [u for u in pool if lo <= u["tier"] <= hi]
    st = stats("chat")
    inband = [u for u in inband if not broken(u["id"], st)] or inband
    if not inband:
        return None
    best = max(inband, key=lambda u: float(probs.get(u["_opt"], 0) or 0))
    p = float(probs.get(best["_opt"], 0) or 0)
    return {**best, "p": round(p, 3)} if p > 0 else None


def chat_question(pool: list[dict]) -> Optional[dict]:
    """대화 Jev 질문 묶음에 넣을 '어느 모델이 답할까' (choice). pool 의 각 항목에 _opt 를 붙인다."""
    from app.modules.chat import jev
    if len(pool) < 2:
        return None
    st = stats("chat")
    opts = {}
    for i, u in enumerate(pool[:MAX_OPTIONS + 2]):
        u["_opt"] = f"m{i}"
        opts[u["_opt"]] = describe(u, st, "chat")
    return jev.choice("Which AI model would answer this request best? Free models are preferred when they can do it well; "
                      "the subscription Claude models are strongest but spend limited quota.", opts)


def overview() -> dict:
    """화면(설정 → Jev 배차): 일마다 마지막 결정 + 모델마다 실적."""
    _load_state()
    st = stats()
    tasks = []
    for t, m in sorted(_MEM.items(), key=lambda kv: -kv[1].get("ts", 0)):
        tasks.append({"task": t, "ko": m.get("ko") or task_spec(t).get("ko", t), "at": m.get("at"), "via": m.get("via"),
                      "labels": m.get("labels", [])[:4], "probs": m.get("probs") or {}, "cost_usd": m.get("cost_usd", 0)})
    models = sorted(({"id": k, **v, "tier": profile(k)[0], "broken": broken(k, st)} for k, v in st.items()), key=lambda x: (bool(x["broken"]), -x["n"]))
    return {"enabled": enabled(), "tasks": tasks, "models": models[:40], "task_list": {k: v["ko"] for k, v in TASKS.items()},
            "bands": cfg().get("bands")}


def forget(task: Optional[str] = None) -> None:
    """결정을 지움 — 다음에 Jev 가 새로 고름 (화면 [다시 고르게])."""
    with _LOCK:
        _load_state()
        if task:
            _MEM.pop(task, None)
        else:
            _MEM.clear()
        _save_state()
