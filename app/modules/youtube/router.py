"""유튜브 요약 API (v29). main.py 에서 include 만 한다."""
from typing import Optional

from fastapi import APIRouter, HTTPException, Query, Response
from pydantic import BaseModel, Field

from app.modules.youtube import channels, lenses, store, worker

router = APIRouter(prefix="/api/youtube", tags=["유튜브 요약"])


class AddIn(BaseModel):
    url: str = Field(min_length=5, max_length=500)
    area: str = "자동"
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
    url: str = Field("", max_length=300, description="@핸들 · 채널 주소 · 재생목록 주소 · 그 채널의 영상 주소")
    area: str = "자동"
    source: str = "videos"
    playlist: Optional[str] = Field(None, max_length=200)
    max_min: int = Field(0, ge=0, le=1000)
    note: Optional[str] = Field(None, max_length=2000)
    keywords: Optional[str] = Field(None, max_length=300)
    skip_shorts: bool = True
    per_check: int = Field(2, ge=1, le=5)
    backfill: int = Field(1, ge=0, le=5)


class ChannelPatch(BaseModel):
    area: Optional[str] = None
    max_min: Optional[int] = Field(None, ge=0, le=1000)
    note: Optional[str] = Field(None, max_length=2000)
    keywords: Optional[str] = Field(None, max_length=300)
    skip_shorts: Optional[bool] = None
    per_check: Optional[int] = Field(None, ge=1, le=5)
    enabled: Optional[bool] = None


@router.get("/channels")
def list_channels(area: str = "", others: int = 0):
    out = _g(channels.listing, area or None, bool(others))
    out["worker"] = dict(worker.STATE)
    return out


@router.post("/channels", status_code=201)
def add_channel(b: ChannelIn):
    r = _g(channels.add, b.url, b.area, b.note, b.keywords, b.skip_shorts, b.per_check, b.backfill, b.source, b.playlist, b.max_min)
    worker.wake()
    return r


@router.get("/channels/playlists")
def channel_playlists(url: str = Query(..., min_length=2)):
    """채널의 재생목록 목록 (구독할 때 고르기)."""
    return _g(channels.playlists, url)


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
    out = _g(store.add, r["url"], store.AUTO, None, r.get("created_by") or "byeong", True)   # 다시 볼 때도 분야는 영상을 보고 (병철이 고른 분야는 want 에 남음)
    worker.wake()
    return out


class LensIn(BaseModel):
    area: str


class DeepenIn(BaseModel):
    focus: Optional[str] = Field(None, max_length=1000)


@router.post("/{nid}/lens", status_code=202)
def add_lens(nid: int, b: LensIn):
    """'이 분야로도 보기' — 관련도와 상관없이 그 분야 렌즈를 만든다(글만 읽고 생각 — 영상 한도 안 씀)."""
    r = _g(lenses.ensure, nid, b.area)
    worker.wake()
    return r


@router.post("/{nid}/lens/{area}/deepen", status_code=202)
def deepen_lens(nid: int, area: str, b: DeepenIn):
    """[더 깊게] — 앞 층을 받아 한 층 더 (초점을 적으면 그것을)."""
    r = _g(lenses.deepen, nid, area, b.focus)
    worker.wake()
    return r


@router.post("/{nid}/ask")
def ask(nid: int, b: AskIn):
    """저장한 정리본으로 답(몇 초) 또는 영상을 다시 보고(1~3분)."""
    return _g(store.ask, nid, b.question, b.rewatch)


@router.delete("/{nid}", status_code=204)
def delete(nid: int):
    _g(store.delete, nid)
    return Response(status_code=204)
