"""유튜브 — 글만 다루는 일을 Gemini 밖 무료 LLM 으로 (v40, 병철 2026-10-25 '렌즈를 다른 LLM 으로 · 자막 경로 둘 다 해').

왜: 영상 보기·장표 찾기·렌즈가 모두 GEMINI_API_KEY 하나의 요청 한도(분당·하루 요청 수)를 나눠 써서, 우선순위가 뒤인 렌즈가
    10/14 부터 81개 밀려 있었다(오류 '모두 잠시 쉬는 중 — 요청이 몰려 막힘'). 영상을 직접 보는 일은 Gemini 만 되지만,
    글을 읽고 쓰는 일은 어느 LLM 이든 된다.
1. text_llm(prompt): 글 → JSON. 통로 순서 config/ai_providers.json 'youtube_text_order'(기본 mistral → groq → gemini).
   통로마다 프롬프트 길이 한도(YT_MAX_CHARS — Groq 무료는 분당 토큰이 작아 짧은 것만). Gemini 는 마지막 예비(영상 한도와 같은 키라).
   쓰는 곳: 분야 렌즈(lenses.process), 예전 영상 분야 판정(lenses.classify_saved), 자막 정리(아래).
2. 자막 경로: youtube-transcript-api 로 자막(업로더 자막 → 자동 자막, 한국어 → 영어 → 아무거나)을 받아 text_llm 으로 첫 정리.
   화면은 못 보므로 charts = [] (장표는 Gemini 가 본 영상에서만). 언제 쓰나는 store.claim_next·process 가 정함:
   그 분야 시청 몫이 없고 budget.subs[분야] 가 켜져 있을 때 / Gemini 가 내용 검열(PROHIBITED_CONTENT·SAFETY)로 거부했을 때.
   자막으로 정리한 영상(yt_notes.via='자막')은 하루 시청 시간에 세지 않는다.
"""
from __future__ import annotations

import json
import re
from typing import Any, Optional

YT_TEXT_ORDER = ["mistral", "gemma", "openrouter", "groq", "gemini"]
# gemma = Gemini 키로 부르는 Gemma(공개 모델) — Flash 와 무료 한도를 따로 써서 영상 보기와 겹치지 않음
# openrouter = 무료(:free) 모델 — 키 하나에 하루 50번(충전 전)
YT_MAX_CHARS = {"groq": 6000}          # 이보다 긴 프롬프트는 그 통로를 건너뜀 (없으면 제한 없음)
OPENROUTER_PREFER = [r"nemotron-3-ultra", r"gemma-4-31b", r"nemotron-3-super-120b", r"^openrouter/free$"]
YT_MAX_TOKENS = {"groq": 6000}
SUB_CHUNK_CHARS = 10000                # 자막이 이보다 길면 나눠 정리하고 합침 (v41.1: 18000자 묶음은 Gemma 가 빈 답 — 렌즈 크기에 맞춤)
SUB_MAX_CHUNKS = 16
SUB_LANGS = ["ko", "en", "ja"]


from app.modules.youtube.store import YtError


class TextError(YtError):
    pass


def _order() -> list[str]:
    """통로 순서. v49: config free_channels 에 새로 더한 통로(키가 있는 것 — 예: nvidia · cerebras · cohere)는 적어 두지 않아도 Gemini 앞에 저절로 낀다."""
    from app.modules.chat import providers as P
    try:
        o = P.config().get("youtube_text_order")
    except Exception:   # noqa: BLE001
        o = None
    order = [x for x in (o or YT_TEXT_ORDER) if isinstance(x, str)]
    try:
        from app.modules.reference import free_llm as FL
        extra = [k for k, v in FL.channels().items() if k not in order and k != "gemini" and not v.get("local") and P.has_key(k)]
    except Exception:   # noqa: BLE001
        extra = []
    if extra:
        i = order.index("gemini") if "gemini" in order else len(order)
        order = order[:i] + extra + order[i:]
    return order


# ---- v49 Claude(구독) 한 번 묻기 — 병철 2026-11-15 '더 많고 더 우수한 LLM 들이 오케스트라에 접근할 수 있도록'
# AI 대화창이 쓰는 것과 같은 엔진(claude-agent-sdk + .env CLAUDE_CODE_OAUTH_TOKEN, 구독 로그인 — API 요금이 나가지 않음)을 도구 없이 한 번만 부른다.
# 구독 사용량을 쓰므로 기본 순서에는 넣지 않고, text_llm(prefer="claude") 로 '이 일은 Claude 가 먼저'라고 한 곳만 쓴다(지금은 리포트 대결). 안 되면 무료 통로로 넘어간다.
CLAUDE_TIMEOUT_S = 420
CLAUDE_MODEL_KEY = "text_claude_model"      # config ai_providers.json 에 적으면 그 모델로(예: "sonnet"), 없으면 구독의 기본 모델


def claude_usable() -> tuple[bool, str]:
    try:
        from app.modules.chat import engine as E
        import claude_agent_sdk  # noqa: F401
    except Exception as e:   # noqa: BLE001
        return False, f"claude-agent-sdk 없음 ({type(e).__name__})"
    if E.auth_mode() != "subscription":
        return False, "구독 로그인이 아님 (API 요금이 나갈 수 있어 쓰지 않음)"
    cli, _ = E.find_cli()
    if not cli:
        return False, "Claude Code 실행 파일을 못 찾음"
    return True, ""


def claude_once(prompt: str, rule: str = "", timeout_s: float = CLAUDE_TIMEOUT_S, web: bool = False, max_turns: int = 40) -> tuple[Any, dict]:
    """Claude(구독)에 글 하나를 묻고 JSON 을 받는다. 도구·MCP·프로젝트 설정 없이 한 번. 실패하면 TextError.
    v63 web=True: 웹 검색·웹 페이지 읽기(WebSearch·WebFetch) 두 도구만 쓰게 하고 max_turns 까지 여러 번 찾아보게 함 — 레포트 논리 찾기(finance/report_hunt.py)."""
    import asyncio
    import sys as _sys
    ok, why = claude_usable()
    if not ok:
        raise TextError(f"claude: {why}")
    from app.modules.chat import engine as E, providers as P
    from app.modules.reference import free_llm as FL
    from claude_agent_sdk import AssistantMessage, ClaudeAgentOptions, ClaudeSDKClient, ResultMessage, TextBlock
    import dataclasses
    fields = {f.name for f in dataclasses.fields(ClaudeAgentOptions)}
    try:
        model = (P.config().get(CLAUDE_MODEL_KEY) or "").strip() or None
    except Exception:   # noqa: BLE001
        model = None
    tools = ["WebSearch", "WebFetch"] if web else []
    tail = ("웹 검색(WebSearch)과 웹 페이지 읽기(WebFetch)만 쓸 수 있습니다. 다 찾은 뒤 마지막 답은 요청한 JSON 하나만(앞뒤 설명·코드 울타리 없이)." if web
            else "당신은 글만 쓰는 정리 담당입니다. 도구를 쓰지 말고, 요청한 JSON 하나만 답하세요(앞뒤 설명·코드 울타리 없이).")
    kw = {"system_prompt": (rule or "") + tail,
          "setting_sources": [], "mcp_servers": {}, "strict_mcp_config": True, "permission_mode": "default", "allowed_tools": list(tools), "max_turns": max_turns if web else 1,
          "model": model, "env": E._env(), "cwd": str(E.ROOT)}
    if "tools" in fields:
        kw["tools"] = list(tools)
    cli, _ = E.find_cli()
    kw["cli_path"] = str(cli)
    opts = ClaudeAgentOptions(**{k: v for k, v in kw.items() if k in fields})
    out: dict = {"text": "", "result": None}

    async def go():
        async with ClaudeSDKClient(options=opts) as client:
            await client.query(prompt)
            async for msg in client.receive_response():
                if isinstance(msg, AssistantMessage):
                    out["text"] += "".join(b.text for b in msg.content if isinstance(b, TextBlock))
                elif isinstance(msg, ResultMessage):
                    out["result"] = msg

    loop = asyncio.ProactorEventLoop() if _sys.platform == "win32" else asyncio.new_event_loop()
    try:
        loop.run_until_complete(asyncio.wait_for(go(), timeout_s))
    except Exception as e:   # noqa: BLE001
        raise TextError(f"claude: {E.friendly_error(e) if hasattr(E, 'friendly_error') else type(e).__name__}"[:300]) from None
    finally:
        try:
            loop.close()
        except Exception:   # noqa: BLE001
            pass
    r = out["result"]
    if r is not None and getattr(r, "is_error", False):
        raise TextError(f"claude: {str(getattr(r, 'result', '') or getattr(r, 'subtype', '') or '오류')[:200]}")
    try:
        final = str(getattr(r, "result", "") or "") if web else ""   # 웹 검색은 중간 말('찾아보겠습니다')이 섞이므로 마지막 답만
        body = FL._json_from(final or out["text"] or str(getattr(r, "result", "") or ""))
    except ValueError:
        raise TextError("claude: JSON 이 아닌 답") from None
    if not isinstance(body, dict) or not body:
        raise TextError("claude: 빈 답")
    u = (getattr(r, "usage", None) or {}) if r is not None else {}
    return body, {"in": int(u.get("input_tokens") or 0), "out": int(u.get("output_tokens") or 0), "model": f"claude:{model or '구독 기본'}"}


def status() -> list[dict]:
    """화면용: 통로 순서와 쓸 수 있나."""
    from app.modules.reference import free_llm as FL
    out = []
    ok, why = claude_usable()
    out.append({"name": "claude", "usable": ok, "why": why, "note": "구독 Claude — 리포트 대결처럼 '먼저 Claude'라고 정한 일에만 (구독 사용량을 씀)"})
    try:   # v58
        from app.modules.chat import vertex as V
        ok, why = V.ready()
        out.append({"name": "vertex", "usable": ok, "why": why, "note": f"Vertex AI {', '.join(V.models())} — 크레딧으로 무거운 추론만 (ENABLE_VERTEX 스위치)"})
    except Exception:   # noqa: BLE001
        pass
    for name in _order():
        if name == "gemini":
            from app.modules.youtube import store as S
            ok, why = S.ready()
            out.append({"name": name, "usable": ok, "why": why or "", "note": "마지막 예비 (영상 보기와 같은 키)"})
            continue
        ok = _usable(name)
        out.append({"name": name, "usable": ok, "why": "" if ok else "키·설정 없음", "max_chars": YT_MAX_CHARS.get(name)})
    return out


def text_llm(prompt: str, *, max_tokens: int = 16000, published: Optional[str] = None, use_gemini: bool = True,
             prefer: Optional[str] = None, task: Optional[str] = None) -> tuple[Any, dict]:
    """글 → (JSON dict, {in, out, model, unit}). 모두 막히면 TextError ('쉬는 중' 이 들어가면 시도 횟수로 안 셈).
    v51: 배차(chat/conductor)가 켜져 있으면 Jev 가 이 일(task)에 맞는 모델 순서를 정한다 — prefer 는 '부하를 나누려는 힌트'로만 건넴.
    배차가 꺼져 있으면 예전처럼 통로 순서(prefer = 먼저 써 볼 통로, v45)."""
    try:
        from app.modules.chat import conductor as C
        if C.enabled():
            return _text_llm_jev(prompt, max_tokens=max_tokens, published=published, use_gemini=use_gemini, prefer=prefer, task=task)
    except TextError:
        raise
    except Exception:   # noqa: BLE001 — 배차가 고장 나도 글 정리는 예전 길로
        pass
    return _text_llm_order(prompt, max_tokens=max_tokens, published=published, use_gemini=use_gemini, prefer=prefer)


MAX_TRIES = 7       # 배차 순서에서 한 번에 시도할 모델 수


def _text_llm_jev(prompt: str, *, max_tokens: int, published: Optional[str], use_gemini: bool, prefer: Optional[str],
                  task: Optional[str], only: Optional[list] = None) -> tuple[Any, dict]:
    import time as _t
    from app.modules.chat import conductor as C
    from app.modules.youtube import store as S
    errors, resting = [], 0
    rule = S.time_rule(published)
    try:
        held = bool(S.hold_others())
    except Exception:   # noqa: BLE001
        held = False
    units = C.rank(task, "text", len(prompt), hint=prefer)
    if only:   # 시험 창구: 이 모델들만 (배차 결정은 그대로)
        units = [u for u in C.text_pool(task or "generic", len(prompt)) if u["id"] in only]
    if not use_gemini or (held and len(units) > 1):
        units = [u for u in units if u["channel"] != "gemini"] or units
    for u in units[:MAX_TRIES]:
        ch, mid, t0 = u["channel"], u.get("model") or "", _t.time()
        if ch == "claude":
            try:
                body, use = claude_once(prompt, rule)
                C.record(task, u["id"], True, _t.time() - t0)
                return body, {**use, "unit": u["id"]}
            except TextError as e:
                errors.append(f"claude: {str(e)[:160]}")
                C.record(task, u["id"], False, None, str(e)[:120])
            continue
        if ch == "vertex":   # v58: Vertex AI (90일 크레딧) — 스위치·상한은 vertex.ready() 가 봄
            from app.modules.chat import vertex as V
            try:
                body, use = V.generate(prompt, rule, max_tokens=max(max_tokens, 16000), what=task or "")
                if isinstance(body, dict) and body:
                    C.record(task, u["id"], True, _t.time() - t0)
                    return body, {**use, "unit": u["id"]}
                errors.append(f"vertex:{mid}: 빈 답")
                C.record(task, u["id"], False, None, "빈 답")
            except V.VertexError as e:
                errors.append(f"vertex:{mid}: {str(e)[:160]}")
                resting += int(e.status == 429)
                C.record(task, u["id"], False, None, str(e)[:120])
            continue
        if ch == "gemini":
            try:
                body, use = S.gemini([{"text": prompt}], max_tokens=max_tokens, low_res=False, timeout=300, published=published)
                if isinstance(body, dict) and body:
                    C.record(task, u["id"], True, _t.time() - t0)
                    return body, {**(use or {}), "unit": u["id"]}
                errors.append("gemini: 빈 답")
                C.record(task, u["id"], False, None, "빈 답")
            except S.YtError as e:
                errors.append(f"gemini: {str(e)[:160]}")
                resting += int(S._resting(str(e)) or "바쁩니다" in str(e))
                C.record(task, u["id"], False, None, str(e)[:120])
            continue
        n0 = len(errors)
        got = _try(ch, mid, prompt, rule, max_tokens, errors)
        if got is not None:
            C.record(task, u["id"], True, _t.time() - t0)
            return got[0], {**got[1], "unit": u["id"]}
        last = errors[-1] if len(errors) > n0 else "?"
        if last.endswith("#429"):
            resting += 1
            errors[-1] = last = last[:-4]
        C.record(task, u["id"], False, None, last.split(": ", 1)[-1][:120])
    if not errors:
        raise TextError("글 정리에 쓸 LLM 이 없습니다 — .env 의 키(MISTRAL·GROQ·NVIDIA·GEMINI …)를 확인하세요")
    head = "글 정리 모델이 모두 잠시 쉬는 중입니다" if resting and resting >= len(errors) else "글 정리 모델을 부르지 못했습니다"
    raise TextError((head + " (Jev 배차) — " + " / ".join(errors))[:900])


def _text_llm_order(prompt: str, *, max_tokens: int = 16000, published: Optional[str] = None, use_gemini: bool = True,
                    prefer: Optional[str] = None) -> tuple[Any, dict]:
    """v50 까지의 길: 통로 순서대로 (배차가 꺼졌거나 고장 났을 때)."""
    from app.modules.chat import models as M, providers as P
    from app.modules.reference import free_llm as FL
    from app.modules.youtube import store as S
    errors, resting = [], 0
    rule = S.time_rule(published)
    order = _order()
    if prefer == "claude":   # v49: 이 일은 Claude(구독)가 먼저 — 안 되면 아래 무료 통로로
        try:
            return claude_once(prompt, rule)
        except TextError as e:
            errors.append(str(e)[:200])
    try:   # v47: 아침 우선 채널(위폴) 몫을 지키는 동안은 글 정리가 Gemini 를 먼저 쓰지도, 대타로 쓰지도 않는다 (다른 통로가 하나라도 있으면)
        held = bool(S.hold_others())
    except Exception:   # noqa: BLE001
        held = False
    if prefer in order and not (held and prefer == "gemini"):
        order = [prefer] + [x for x in order if x != prefer]
    for name in order:
        if name == "gemini":
            if not use_gemini or (held and len(order) > 1):
                continue
            try:
                body, use = S.gemini([{"text": prompt}], max_tokens=max_tokens, low_res=False, timeout=300, published=published)
                if isinstance(body, dict) and body:
                    return body, use
                errors.append("gemini: 빈 답")
            except S.YtError as e:
                errors.append(f"gemini: {str(e)[:160]}")
                resting += int(S._resting(str(e)) or "바쁩니다" in str(e))
            continue
        if not _usable(name):
            continue
        lim = YT_MAX_CHARS.get(name)
        if lim and len(prompt) > lim:
            continue
        try:
            cands = candidates(name)
        except Exception as e:   # noqa: BLE001
            errors.append(f"{name}: 모델 목록 {type(e).__name__}")
            continue
        live = [m for m in cands if not M.cooling(m)]
        if cands and not live:
            resting += 1
            errors.append(f"{name}: {cands[0]} 쉬는 중({M.cooling(cands[0])})")
            continue
        for mid in live:
            got = _try(name, mid, prompt, rule, max_tokens, errors)
            if got is not None:
                return got
            if errors and errors[-1].endswith("#429"):
                resting += 1
                errors[-1] = errors[-1][:-4]
    if not errors:
        raise TextError("글 정리에 쓸 무료 LLM 통로가 없습니다 — .env 에 MISTRAL_API_KEY·GROQ_API_KEY 또는 GEMINI_API_KEY")
    head = "글 정리 모델이 모두 잠시 쉬는 중입니다" if resting and resting >= len(errors) else "글 정리 모델을 부르지 못했습니다"
    raise TextError((head + " — " + " / ".join(errors))[:900])


def _chan(name: str) -> str:
    """부를 때 쓸 통로 이름 (gemma 는 gemini 통로)."""
    return "gemini" if name == "gemma" else name


def _usable(name: str) -> bool:
    from app.modules.chat import providers as P
    from app.modules.reference import free_llm as FL
    if name == "openrouter":
        return P.has_key("openrouter")
    ch = _chan(name)
    return ch in FL.channels() and FL.usable(ch)[0]


def candidates(name: str, n: int = 3) -> list[str]:
    """그 통로에서 prefer 순서대로 모델 몇 개 (하나가 막히면 같은 통로의 다음 것)."""
    import re as _re
    from app.modules.reference import free_llm as FL
    if name == "gemma":
        ids = [i for i in FL.models("gemini") if _re.match(r"^gemma-\d", i) and "-it" in i]
        return sorted(ids, key=lambda i: (FL._ver(i)[:1], "31b" in i or "27b" in i), reverse=True)[:2]
    if name == "openrouter":
        from app.modules.chat import models as M
        try:
            free = [m["model_id"] for m in (M.catalog("openrouter") or {}).get("models", []) if str(m.get("model_id", "")).endswith(":free") or m.get("model_id") == "openrouter/free"]
        except Exception:   # noqa: BLE001
            import json as _j
            from pathlib import Path
            from app.core.db import DATA_DIR
            free = [m["model_id"] for m in _j.loads((Path(DATA_DIR) / "ai_catalog_openrouter.json").read_text(encoding="utf-8")).get("models", [])
                    if str(m.get("model_id", "")).endswith(":free") or m.get("model_id") == "openrouter/free"]
        out = []
        for pat in OPENROUTER_PREFER:
            out += [i for i in free if _re.search(pat, i) and i not in out][:1]
        return out[:n]
    c = FL.channels()[name]
    ids = FL.models(name)
    avoid = [a.lower() for a in c.get("avoid") or []]
    ok = [i for i in ids if not any(a in i.lower() for a in avoid)]
    out: list[str] = []
    for pat in c.get("prefer") or []:
        for i in sorted((i for i in ok if _re.search(pat, i, _re.I)), key=FL._ver, reverse=True)[:1]:
            if i not in out:
                out.append(i)
    return out[:n] or ([FL.choose(name)] if FL.choose(name) else [])


def _try(name: str, mid: str, prompt: str, rule: str, max_tokens: int, errors: list) -> Optional[tuple[Any, dict]]:
    from app.modules.chat import models as M, providers as P
    from app.modules.reference import free_llm as FL
    if True:
        mt = min(max_tokens, YT_MAX_TOKENS.get(name, max_tokens))
        msgs = [{"role": "system", "content": rule}, {"role": "user", "content": prompt}]
        def call(js: bool):
            if name == "openrouter":
                return P.stream("openrouter", mid, msgs, None, max_tokens=mt, timeout_s=300,
                                body_override={"response_format": {"type": "json_object"}} if js else None)
            return FL.chat(_chan(name), mid, msgs, mt, timeout_s=300, json_mode=js)
        try:
            try:
                r = call(True)
            except P.ProviderError as e:
                low = str(e).lower() + str(getattr(e, "raw", "") or "").lower()
                if e.status == 400 or "json_validate" in low or "response_format" in low or "json mode" in low:   # json 모드를 안 받는 모델
                    r = call(False)
                else:
                    raise
            try:
                body = FL._json_from(r.get("text") or "")
            except ValueError:
                body = None
            if (not isinstance(body, dict) or not body) and r.get("thinking"):   # v51.2: 본문이 비고 생각 칸에만 답을 둔 모델
                try:
                    body = FL._json_from(r["thinking"][-20000:])
                except ValueError:
                    body = None
            if not isinstance(body, dict) or not body:
                u = r.get("usage") or {}
                raise ValueError(f"빈 답 — 끝난 이유 {r.get('finish')}, 글 {len(r.get('text') or '')}자, 생각 {len(r.get('thinking') or '')}자, "
                                 f"쓴 토큰 {u.get('completion_tokens')}/{mt}, 앞부분 {(r.get('text') or '')[:60]!r}")
            u = r.get("usage") or {}
            return body, {"in": int(u.get("prompt_tokens") or 0), "out": int(u.get("completion_tokens") or 0), "model": f"{name}:{mid}"}
        except P.ProviderError as e:
            sw = P.switch_reason(e.status, str(e))
            if sw:
                M.cool(mid, sw[1], f"{sw[0]} · {str(e)[:120]}")
            raw = re.sub(r"\s+", " ", str(getattr(e, "raw", "") or ""))[:220]
            errors.append(f"{name}:{mid}: {e.status} {str(e)[:120]}" + (f" [원문 {raw}]" if raw else "") + ("#429" if e.status == 429 else ""))
        except ValueError as e:
            errors.append(f"{name}:{mid}: JSON 이 아닌 답 ({str(e)[:220]})")
        except Exception as e:   # noqa: BLE001
            errors.append(f"{name}:{mid}: {type(e).__name__} {str(e)[:120]}")
    return None


def probe() -> list[dict]:
    """통로·모델마다 아주 짧게 물어봄 (화면·점검용). 쉬는 표시는 무시하고 실제로 부름."""
    out = []
    for name in _order():
        if name == "gemini":
            continue
        try:
            cands = candidates(name)
        except Exception as e:   # noqa: BLE001
            out.append({"name": name, "ok": False, "error": f"모델 목록 {type(e).__name__}: {e}"[:300]})
            continue
        from app.modules.chat import models as M
        for mid in cands:
            errs: list = []
            t0 = __import__("time").time()
            got = _try(name, mid, '{"ok": true} 를 그대로 JSON 으로 답하세요.', "JSON 하나로만 답하세요.", 50, errs)
            out.append({"name": name, "model": mid, "ok": got is not None, "s": round(__import__("time").time() - t0, 1),
                        "error": errs[-1] if errs else None, "cooling": M.cooling(mid)})
    return out


# ---------------------------------------------------------------- 자막

def _api():
    try:
        from youtube_transcript_api import YouTubeTranscriptApi   # noqa: F401
        return YouTubeTranscriptApi
    except ImportError:
        raise TextError("youtube-transcript-api 가 설치되지 않았습니다 — 업데이트(패키지 설치 포함)를 다시 적용하세요") from None


def _snips(items) -> list[tuple[float, str]]:
    out = []
    for s in items:
        if isinstance(s, dict):
            t, txt = s.get("start"), s.get("text")
        else:
            t, txt = getattr(s, "start", None), getattr(s, "text", None)
        txt = re.sub(r"\s+", " ", str(txt or "")).strip()
        if txt and txt not in ("[음악]", "[Music]", "[박수]", "[Applause]"):
            out.append((float(t or 0), txt))
    return out


def fetch_subs(vid: str) -> dict:
    """→ {lang, generated, items: [(초, 글)]}. 없으면 TextError('자막 없음 …')."""
    API = _api()
    try:
        if hasattr(API, "list_transcripts") and not hasattr(API, "fetch"):          # 옛 판 (0.x)
            tl = API.list_transcripts(vid)
        else:
            tl = API().list(vid)
        trs = list(tl)
    except Exception as e:   # noqa: BLE001
        name = type(e).__name__
        if any(k in name for k in ("NoTranscript", "TranscriptsDisabled", "VideoUnavailable")):
            raise TextError(f"자막 없음 — 이 영상에는 받을 수 있는 자막이 없습니다 ({name})") from None
        raise TextError(f"자막을 받지 못했습니다 ({name}: {str(e)[:160]})") from None
    if not trs:
        raise TextError("자막 없음 — 이 영상에는 받을 수 있는 자막이 없습니다")

    def rank(t):
        code = (getattr(t, "language_code", "") or "").split("-")[0]
        li = SUB_LANGS.index(code) if code in SUB_LANGS else len(SUB_LANGS)
        return (li, bool(getattr(t, "is_generated", False)))
    best = sorted(trs, key=rank)[0]
    try:
        items = _snips(best.fetch())
    except Exception as e:   # noqa: BLE001
        raise TextError(f"자막을 받지 못했습니다 ({type(e).__name__}: {str(e)[:160]})") from None
    if sum(len(x[1]) for x in items) < 200:
        raise TextError("자막 없음 — 자막이 거의 비어 있습니다(노래·음악 영상이면 정리할 말이 없음)")
    return {"lang": getattr(best, "language_code", "?"), "generated": bool(getattr(best, "is_generated", False)), "items": items}


def _blocks(items: list[tuple[float, str]], every: int = 30) -> list[str]:
    """30초마다 한 줄: '[m:ss] 글'."""
    from app.modules.youtube.store import _hms
    out, cur, start = [], [], None
    for t, txt in items:
        if start is None:
            start = t
        if t - start >= every and cur:
            out.append(f"[{_hms(start)}] " + " ".join(cur))
            cur, start = [], t
        cur.append(txt)
    if cur:
        out.append(f"[{_hms(start or 0)}] " + " ".join(cur))
    return out


def _sub_prompt(area, note, meta, subs: dict, part: Optional[tuple[int, int]] = None) -> str:
    from app.modules.youtube import store as S
    base = S._prompt(area, note, meta)
    base = base.replace("이 유튜브 영상을 보고 정리합니다. 영상 화면의 글자·표·그래프도 함께 읽으세요.",
                        "이 유튜브 영상의 자막(대본)을 읽고 정리합니다. 화면은 볼 수 없으니 화면에 무엇이 나왔는지는 짐작하지 말고, "
                        "자막에 나온 말만으로 정리하세요. charts 는 [] 로 두세요.")
    kind = "자동 자막(음성 인식 — 고유명사·숫자가 틀렸을 수 있음)" if subs.get("generated") else "업로더가 올린 자막"
    seg = f" 중 {part[0] + 1}/{part[1]} 묶음" if part else ""
    return (base + f"\n\n[자막{seg} — {kind}, 언어 {subs.get('lang')}. 줄 앞의 [시각]이 영상 전체 기준 시각이니 t 에 그대로 쓰세요]\n")


def summarize_subs(vid: str, area, note: Optional[str], meta: dict) -> tuple[dict, dict]:
    """자막으로 첫 정리 → (요약 dict, {in, out, model, chunks, subs})."""
    from app.modules.youtube import store as S
    subs = fetch_subs(vid)
    lines = _blocks(subs["items"])
    if meta.get("secs") is None and subs["items"]:
        meta = dict(meta, secs=subs["items"][-1][0])
    text = "\n".join(lines)
    chunks: list[str] = []
    if len(text) <= SUB_CHUNK_CHARS:
        chunks = [text]
    else:
        cur = ""
        for ln in lines:
            if len(cur) + len(ln) > SUB_CHUNK_CHARS and cur:
                chunks.append(cur)
                cur = ""
            cur += ln + "\n"
        if cur:
            chunks.append(cur)
        chunks = chunks[:SUB_MAX_CHUNKS]
    info = {"lang": subs["lang"], "generated": subs["generated"], "chars": len(text)}
    if len(chunks) == 1:
        d, use = text_llm(_sub_prompt(area, note, meta, subs) + chunks[0], published=meta.get("published"), task="youtube.subs")
        use.update(chunks=1, subs=info)
        return S._clean(d), use
    parts, tin, tout, model = [], 0, 0, None
    for i, ch in enumerate(chunks):
        d, use = text_llm(_sub_prompt(area, note, meta, subs, (i, len(chunks))) + ch, max_tokens=8000, published=meta.get("published"), task="youtube.subs")
        parts.append(S._clean(d))
        tin += use["in"]; tout += use["out"]; model = use["model"]
    merged = _merge(parts)
    # 전체 요약·한 줄만 따로 (묶음 요약들을 받아 짧게 — 큰 JSON 을 다시 쓰게 하지 않음)
    try:
        top, use = text_llm("아래는 한 유튜브 영상의 자막을 시간 순서로 나눠 정리한 묶음별 요약입니다. 영상 전체를 하나로 보고 JSON 으로만 답하세요: "
                            '{"one_line": 한 줄 요약, "summary": 5~10문장 — 낯선 개념을 먼저 풀고 영상의 논리를 순서대로 따라가 큰 그림으로 마무리}\n\n'
                            + "\n\n".join(f"[{i + 1}] {p.get('one_line', '')}\n{p.get('summary', '')}" for i, p in enumerate(parts))[:20000],
                            max_tokens=3000, published=meta.get("published"), task="youtube.subs")
        tin += use["in"]; tout += use["out"]
        merged["one_line"] = str(top.get("one_line") or merged["one_line"]).strip()
        merged["summary"] = str(top.get("summary") or merged["summary"]).strip()
    except TextError:
        pass   # 묶음 요약을 이어 붙인 것 그대로
    return merged, {"in": tin, "out": tout, "model": model, "chunks": len(parts), "subs": info}


def _merge(parts: list[dict]) -> dict:
    """묶음별 정리를 프로그램이 합침 (v41.1): 구간·주장·숫자는 이어 붙이고, 개념·티커·태그는 겹친 것을 뺌, 분야 관련도는 가장 높은 것."""
    first = parts[0]
    out: dict = {k: first.get(k) for k in ("title_ko", "speaker", "duration_min", "extra")}
    for k in ("sections", "claims", "numbers", "questions"):
        out[k] = [x for p in parts for x in (p.get(k) or [])]
    seen, out["concepts"] = set(), []
    for p in parts:
        for c in p.get("concepts") or []:
            key = str((c or {}).get("term") if isinstance(c, dict) else c).strip()
            if key and key not in seen:
                seen.add(key); out["concepts"].append(c)
    out["tickers"] = sorted({t for p in parts for t in (p.get("tickers") or [])})[:30]
    out["tags"] = list(dict.fromkeys(t for p in parts for t in (p.get("tags") or [])))[:12]
    areas: dict = {}
    for p in parts:
        for a, v in (p.get("areas") or {}).items():
            if a not in areas or (v or {}).get("score", 0) > (areas[a] or {}).get("score", 0):
                areas[a] = v
    out["areas"] = areas
    out["charts"] = []
    out["caution"] = " / ".join(dict.fromkeys(p.get("caution") for p in parts if p.get("caution")))[:1500]
    out["one_line"] = first.get("one_line") or ""
    out["summary"] = "\n\n".join(p.get("summary") or "" for p in parts if p.get("summary"))[:6000]
    return out
