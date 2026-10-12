"""유튜브 요약 API (v29). main.py 에서 include 만 한다."""
from typing import Optional

from fastapi import APIRouter, HTTPException, Query, Response
from pydantic import BaseModel, Field

from app.modules.youtube import channels, store, worker

router = APIRouter(prefix="/api/youtube", tags=["유튜브 요약"])


class AddIn(BaseModel):
    url: str = Field(min_length=5, max_length=500)
    area: str = "기타"
    note: Optional[str] = Field(None, max_length=2000)
    redo: bool = False


class PatchIn(BaseModel):
    note: Optional[str] = Field(None, max_length=2000)
    area: Optional[str] = None


class AskIn(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    rewatch: bool = False


def _g(fn, *a, **k):
    try:
        return fn(*a, **k)
    except store.YtNotFound as e:
        raise HTTPException(404, str(e))
    except store.YtError as e:
        raise HTTPException(400, str(e))


@router.get("")
def list_notes(area: str = "", q: str = "", ticker: str = "", limit: int = Query(60, ge=1, le=300)):
    out = _g(store.listing, area or None, q or None, ticker or None, limit)
    out["worker"] = dict(worker.STATE)
    return out


@router.post("", status_code=202)
def add_note(b: AddIn):
    r = _g(store.add, b.url, b.area, b.note, "byeong", b.redo)
    worker.wake()
    return r


# ---- 채널 구독 (v29.1) — '/{nid}' 보다 먼저

class ChannelIn(BaseModel):
    url: str = Field(min_length=2, max_length=300, description="@핸들 · 채널 주소 · 그 채널의 영상 주소")
    area: str = "기타"
    note: Optional[str] = Field(None, max_length=2000)
    keywords: Optional[str] = Field(None, max_length=300)
    skip_shorts: bool = True
    per_check: int = Field(2, ge=1, le=5)
    backfill: int = Field(1, ge=0, le=5)


class ChannelPatch(BaseModel):
    area: Optional[str] = None
    note: Optional[str] = Field(None, max_length=2000)
    keywords: Optional[str] = Field(None, max_length=300)
    skip_shorts: Optional[bool] = None
    per_check: Optional[int] = Field(None, ge=1, le=5)
    enabled: Optional[bool] = None


@router.get("/channels")
def list_channels(area: str = ""):
    out = _g(channels.listing, area or None)
    out["worker"] = dict(worker.STATE)
    return out


@router.post("/channels", status_code=201)
def add_channel(b: ChannelIn):
    r = _g(channels.add, b.url, b.area, b.note, b.keywords, b.skip_shorts, b.per_check, b.backfill)
    worker.wake()
    return r


@router.patch("/channels/{cid}")
def patch_channel(cid: int, p: ChannelPatch):
    return _g(channels.update, cid, **p.model_dump(exclude_unset=True))


@router.delete("/channels/{cid}", status_code=204)
def delete_channel(cid: int):
    _g(channels.delete, cid)
    return Response(status_code=204)


@router.post("/channels/{cid}/check")
def check_channel(cid: int):
    r = _g(channels.check, cid)
    worker.wake()
    return r


@router.get("/channels/{cid}/videos")
def channel_videos(cid: int, limit: int = Query(20, ge=1, le=100)):
    _g(channels.get, cid)
    return channels.recent(cid, limit)


@router.get("/{nid}")
def get_note(nid: int):
    return _g(store.get, nid)


@router.patch("/{nid}")
def patch_note(nid: int, p: PatchIn):
    return _g(store.set_note, nid, p.note, p.area)


@router.post("/{nid}/redo", status_code=202)
def redo(nid: int):
    r = _g(store.get, nid, False)
    out = _g(store.add, r["url"], r["area"], None, r.get("created_by") or "byeong", True)
    worker.wake()
    return out


@router.post("/{nid}/ask")
def ask(nid: int, b: AskIn):
    """저장한 정리본으로 답(몇 초) 또는 영상을 다시 보고(1~3분)."""
    return _g(store.ask, nid, b.question, b.rewatch)


@router.delete("/{nid}", status_code=204)
def delete(nid: int):
    _g(store.delete, nid)
    return Response(status_code=204)
