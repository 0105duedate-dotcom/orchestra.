"""대화창 API (스키마 v17, v19 여러 회사 모델). 화면: static/chat.js."""
from typing import Literal, Optional

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field

from app.modules.chat import ai_engine, autoallow, dispatch, engine, store
from app.modules.chat import models as M
from app.modules.chat import providers as P
from app.modules.chat import tools as T
from app.modules.chat.store import ChatError

router = APIRouter(prefix="/api/chat", tags=["대화"])
Model = Literal["", "sonnet", "opus", "haiku"]


def _guard(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except (ChatError, M.ModelError, P.ProviderError) as e:
        raise HTTPException(400, str(e))


@router.get("/status")
def status():
    out = engine.status()
    provs = []
    for n, p in P.providers().items():
        why = P.ready_why(n)
        provs.append({"name": n, "label": p.get("label", n), "has_key": why is None, "key_env": p.get("key_env"), "why": why})
    out["ai"] = {"providers": provs, "running": ai_engine.running(), "max_parallel": dispatch.MAX_PARALLEL}
    if not any(x["has_key"] for x in provs):
        out["hints"] = out.get("hints", []) + ["다른 회사 모델(GPT·Gemini·Grok 등)을 쓰려면 .env 에 OPENROUTER_API_KEY 를 넣고 서버를 다시 켜세요 "
                                               "— 방법: C:\\orchestra\\config\\OpenRouter_설정방법.txt"]
    return out


def _runs_view(runs: list[dict]) -> list[dict]:
    names = M.names()
    for r in runs:
        r["label"] = dispatch.run_label(r, names)
        r["who"] = "claude" if (r.get("engine") or "claude") == "claude" else (r.get("result") or {}).get("who") or _who(r.get("model"))
    return runs


def _who(key) -> Optional[str]:
    try:
        return M.who_for(key)
    except Exception:
        return None


@router.get("/names")
def names():
    """이름표 → 화면 이름 (병철이 붙인 이름, 없으면 모델 이름을 다듬은 것). 모든 탭의 whoLabel 이 씀."""
    out = {}
    try:   # v21 초고 작가(무료 모델)도
        from app.modules.reference import essay_writer
        for w in essay_writer.writers():
            out[w["who"]] = w["label"]
    except Exception:   # noqa: BLE001
        pass
    for r in M.my_models(include_off=True):
        out[r["who"]] = r["label"]
    return out


@router.get("/threads")
def threads(archived: bool = False):
    return store.list_threads(archived)


class ThreadIn(BaseModel):
    title: Optional[str] = Field(None, max_length=80)
    model: Optional[Model] = None


@router.post("/threads", status_code=201)
def new_thread(body: ThreadIn):
    return store.create_thread(body.title, body.model or None)


@router.get("/threads/{tid}")
def thread(tid: int, after: int = Query(0, ge=0)):
    """after=0 이면 전부, 아니면 그 뒤 메시지 + 이번 질문의 답(run)들만 (화면이 1초마다 부름)."""
    t = _guard(store.get_thread, tid)
    act = store.active_runs(tid)          # 먼저 — 답이 끝난 뒤 받은 메시지·run 이 '도는 중'으로 남지 않게 (순서: 도는 것 → 메시지 → run)
    msgs = store.messages(tid, after)
    run = store.active_run(tid) or store.last_run(tid)
    if after:
        last_turn = min([r["turn_id"] for r in act if r.get("turn_id")] or [run["turn_id"] if run and run.get("turn_id") else 0])
        runs = store.runs(tid, after_turn=last_turn or 0) if last_turn else ([store.get_run(run["id"])] if run else [])
    else:
        runs = store.runs(tid)
    return {"thread": t, "messages": msgs, "run": run, "runs": _runs_view(runs),
            "active": [r["id"] for r in act], "picks": store.picks(tid),
            "approvals": store.approvals(tid, only_waiting=True),
            "autoallow": {**autoallow.overview(tid), "count": store.auto_count(tid)},   # v27 자동 허락
            "mailbox": [b for b in store.list_mailbox(limit=50) if b["thread_id"] == tid]}


class ThreadPatch(BaseModel):
    title: Optional[str] = Field(None, min_length=1, max_length=80)
    model: Optional[Model] = None
    archived: Optional[bool] = None
    participants: Optional[list[str]] = Field(None, max_length=8)


@router.patch("/threads/{tid}")
def patch_thread(tid: int, body: ThreadPatch):
    parts = None
    if body.participants is not None:
        parts = _guard(dispatch.validate, body.participants, None) if body.participants else [M.CLAUDE_KEY]
    return _guard(store.update_thread, tid, title=body.title, model=body.model,
                  archived=None if body.archived is None else int(body.archived), participants=parts)


@router.delete("/threads/{tid}", status_code=204)
def delete_thread(tid: int):
    _guard(store.delete_thread, tid)
    return Response(status_code=204)


class SendIn(BaseModel):
    text: str = Field(min_length=1, max_length=20000)
    model: Optional[Model] = None          # Claude 구독 엔진의 세부 모델 (기본/Sonnet/Opus/Haiku)
    models: Optional[list[str]] = Field(None, max_length=8)   # v19: 답할 모델들 ['claude', 'openrouter:openai/…'] — 비우면 대화에 고른 모델
    to_cowork: bool = False   # True = 바로 답하지 않고 Cowork 우편함으로 (오래 걸리는 조사)


@router.post("/threads/{tid}/send")
def send(tid: int, body: SendIn):
    if body.to_cowork:
        _guard(store.get_thread, tid)
        store.add_message(tid, "user", body.text, meta={"to_cowork": True})
        t = store.get_thread(tid)
        if t["title"] == "새 대화":
            store.update_thread(tid, title=" ".join(body.text.split())[:40])
        b = _guard(store.add_mailbox, tid, body.text, "byeong")
        return {"mailbox": b["id"]}
    return _guard(dispatch.send, tid, body.text, body.models, body.model)


@router.post("/threads/{tid}/stop")
def stop(tid: int):
    return engine.stop(tid)


@router.post("/runs/{run_id}/stop")
def stop_one(run_id: int):
    r = store.get_run(run_id)
    if not r:
        raise HTTPException(404, "그런 답이 없습니다.")
    if r["state"] != "도는 중":
        return {"stopped": False}
    ok = engine.stop_run(run_id) if (r.get("engine") or "claude") == "claude" else ai_engine.stop_run(run_id)
    if not ok:
        store.finish_run(run_id, "멈춤", error="스레드 없음")
    return {"stopped": True}


class PickIn(BaseModel):
    run_id: Optional[int] = None   # None = 고른 것 지우기


@router.post("/turns/{turn_id}/pick")
def pick(turn_id: int, body: PickIn):
    """여럿에게 물었을 때 '이 답이 낫다'."""
    return _guard(store.pick, turn_id, body.run_id)


# ---------------------------------------------------------------- 모델 (v19)

@router.get("/models")
def models_overview():
    """통로(키 있음/없음·잔액), 내 모델, 이번 달 비용, Claude 구독 엔진 세부 모델."""
    out = _guard(M.overview)
    out["claude"] = {"key": M.CLAUDE_KEY, "label": "Claude", "company": "Anthropic", "sub_models": engine.MODELS, "who": "claude"}
    out["max_parallel"] = dispatch.MAX_PARALLEL
    out["picks"] = store.pick_stats()
    from app.modules.chat import autoroute
    try:
        out["router"] = autoroute.summary()   # 자동 고르기 칸 표 (v21 보완)
    except Exception as e:  # 설정이 깨져도 모델 목록은 보여 줌
        out["router"] = {"default_auto": False, "usable": False, "levels": [], "efforts": [], "error": str(e)[:200]}
    return out


@router.get("/models/catalog")
def models_catalog(q: str = "", company: str = "", tools_only: bool = True, provider: str = "openrouter", refresh: bool = False,
                   limit: int = Query(60, ge=1, le=300)):
    if refresh:
        _guard(M.catalog, provider, True)
    return _guard(M.search_catalog, provider, q, company, tools_only, limit)


class ModelIn(BaseModel):
    key: str = Field(min_length=3, max_length=200)
    label: Optional[str] = Field(None, max_length=60)


@router.post("/models", status_code=201)
def add_model(body: ModelIn):
    return _guard(M.add_model, body.key, body.label)


class ModelPatch(BaseModel):
    label: Optional[str] = Field(None, max_length=60)
    enabled: Optional[bool] = None
    sort: Optional[int] = None
    note: Optional[str] = Field(None, max_length=500)


@router.patch("/models/{key:path}")
def patch_model(key: str, body: ModelPatch):
    return _guard(M.update_model, key, label=body.label, enabled=None if body.enabled is None else int(body.enabled),
                  sort=body.sort, note=body.note)


@router.delete("/models/{key:path}", status_code=204)
def delete_model(key: str):
    _guard(M.delete_model, key)
    return Response(status_code=204)


@router.post("/models-seed")
def models_seed():
    """[대표 모델 다시 넣기] — 회사마다 도구를 지원하는 최신 모델 하나씩 (이미 있으면 켜기만)."""
    _guard(M.seed_defaults, "openrouter", True)
    return _guard(M.overview)


@router.get("/route-preview")
def route_preview(tid: int, text: str = Query(min_length=1, max_length=4000)):
    """자동 고르기를 보내지 않고 미리 보기 (Jev 한 번)."""
    from app.modules.chat import autoroute
    return _guard(autoroute.decide, tid, text)


@router.post("/models-refresh-prices")
def refresh_prices(provider: str = "openrouter"):
    _guard(M.catalog, provider, True)
    _guard(M.refresh_prices, provider)
    return _guard(M.overview)


@router.get("/usage")
def usage(month: Optional[str] = Query(None, pattern=r"^\d{4}-\d{2}$")):
    return {"usage": M.month_cost(month), "picks": store.pick_stats(),
            "keys": {n: M.key_info(n) for n in P.providers()}}


@router.get("/conductor")
def conductor_overview():
    """v51 Jev 배차: 일마다 마지막 결정(누구 순서로 맡겼나) + 모델마다 최근 실적."""
    from app.modules.chat import conductor
    return conductor.overview()


class ConductorTry(BaseModel):
    task: str = "generic"
    prompt: str = Field("오늘 날짜와 '배차 시험'이라는 말을 넣어 {\"ok\": true, \"note\": 한국어 한 문장} JSON 으로 답하세요.", max_length=20000)
    max_tokens: int = Field(800, ge=50, le=16000)
    only: Optional[list[str]] = None     # v51.2 이 모델만 (예: ["nvidia:z-ai/glm-5.3-flash"])


@router.post("/conductor/try")
def conductor_try(b: ConductorTry):
    """v51 시험: 배차 길(text_llm)을 한 번 돌려 누가 답했는지·몇 초·어떤 순서였는지 돌려줌."""
    import time as _t
    from app.modules.chat import conductor
    from app.modules.youtube import textllm
    t0 = _t.time()
    order = [u["id"] for u in conductor.rank(b.task, "text", len(b.prompt))][:8]
    try:
        if b.only:
            body, use = textllm._text_llm_jev(b.prompt, max_tokens=b.max_tokens, published=None, use_gemini=True, prefer=None, task=b.task, only=b.only)
        else:
            body, use = textllm.text_llm(b.prompt, max_tokens=b.max_tokens, task=b.task)
        return {"ok": True, "order": order, "use": use, "secs": round(_t.time() - t0, 1), "answer": body}
    except Exception as e:   # noqa: BLE001
        return {"ok": False, "order": order, "error": str(e)[:900], "secs": round(_t.time() - t0, 1)}


@router.post("/conductor/forget")
def conductor_forget(task: Optional[str] = None):
    """결정을 지움 — 다음 번에 Jev 가 새로 고름. task 를 주지 않으면 모든 일."""
    from app.modules.chat import conductor
    conductor.forget(task)
    return conductor.overview()


@router.get("/ai-writes")
def ai_writes(who: Optional[str] = None, thread_id: Optional[int] = None, limit: int = Query(100, ge=1, le=500)):
    """다른 모델이 도구로 orchestra 에 쓴 기록."""
    rows = T.writes(who, thread_id, limit)
    names = M.names()
    for r in rows:
        r["label"] = names.get(r["who"]) or r["who"]
    return rows


class DecideIn(BaseModel):
    allow: bool
    reason: Optional[str] = Field(None, max_length=1000)
    always: bool = False          # v27 '허락 + 이 대화에서 이런 건 계속 허락'


@router.post("/approvals/{aid}")
def decide(aid: int, body: DecideIn):
    if body.always and body.allow:
        a = _guard(store.get_approval, aid)
        kind = autoallow.kind_of(a["tool"])
        if kind:
            autoallow.allow_kind(a["thread_id"], kind)
    return _guard(store.decide_approval, aid, body.allow, body.reason)


class AutoIn(BaseModel):
    thread_id: Optional[int] = None
    scope: Literal["thread", "default", "reset"] = "thread"
    edit: bool = False
    bash: bool = False
    read: bool = False


@router.get("/autoallow")
def autoallow_get(thread_id: Optional[int] = Query(None)):
    """자동 허락 (v27): 지금 이 대화에 걸린 규칙 · 새 대화 기본값."""
    return autoallow.overview(thread_id)


@router.put("/autoallow")
def autoallow_put(b: AutoIn):
    try:
        return autoallow.set_rules(b.thread_id, b.model_dump(), b.scope)
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.post("/mailbox/{bid}/cancel")
def cancel_mailbox(bid: int):
    return _guard(store.cancel_mailbox, bid)


class ApplyIn(BaseModel):
    thread_id: Optional[int] = None
    title: Optional[str] = Field(None, max_length=120)
    restart_app: bool = False


@router.post("/apply-update")
def apply_update(body: ApplyIn):
    """커밋 → 패키지 설치 → 서버 다시 켜기 → (restart_app) 데스크톱 앱 다시 켜기. 떨어진 프로세스로 돌고 바로 돌아온다."""
    try:
        return engine.apply_update(body.thread_id, body.title, body.restart_app)
    except ChatError as e:
        raise HTTPException(400, str(e))
    except Exception as e:
        raise HTTPException(500, f"업데이트 적용을 시작하지 못함: {type(e).__name__}: {e}")


@router.get("/update-status")
def update_status():
    import json
    from app.core.db import ROOT_DIR
    res = ROOT_DIR / "data" / "update_result.json"
    return json.loads(res.read_text(encoding="utf-8")) if res.exists() else None
