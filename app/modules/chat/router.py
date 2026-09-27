"""대화창 API (스키마 v17). 화면: static/chat.js."""
from typing import Literal, Optional

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field

from app.modules.chat import engine, store
from app.modules.chat.store import ChatError

router = APIRouter(prefix="/api/chat", tags=["대화"])
Model = Literal["", "sonnet", "opus", "haiku"]


def _guard(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except ChatError as e:
        raise HTTPException(400, str(e))


@router.get("/status")
def status():
    return engine.status()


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
    t = _guard(store.get_thread, tid)
    run = store.active_run(tid) or store.last_run(tid)
    return {"thread": t, "messages": store.messages(tid, after), "run": run,
            "approvals": store.approvals(tid, only_waiting=True),
            "mailbox": [b for b in store.list_mailbox(limit=50) if b["thread_id"] == tid]}


class ThreadPatch(BaseModel):
    title: Optional[str] = Field(None, min_length=1, max_length=80)
    model: Optional[Model] = None
    archived: Optional[bool] = None


@router.patch("/threads/{tid}")
def patch_thread(tid: int, body: ThreadPatch):
    return _guard(store.update_thread, tid, title=body.title, model=body.model,
                  archived=None if body.archived is None else int(body.archived))


@router.delete("/threads/{tid}", status_code=204)
def delete_thread(tid: int):
    _guard(store.delete_thread, tid)
    return Response(status_code=204)


class SendIn(BaseModel):
    text: str = Field(min_length=1, max_length=20000)
    model: Optional[Model] = None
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
    return _guard(engine.send, tid, body.text, body.model)


@router.post("/threads/{tid}/stop")
def stop(tid: int):
    return engine.stop(tid)


class DecideIn(BaseModel):
    allow: bool
    reason: Optional[str] = Field(None, max_length=1000)


@router.post("/approvals/{aid}")
def decide(aid: int, body: DecideIn):
    return _guard(store.decide_approval, aid, body.allow, body.reason)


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
