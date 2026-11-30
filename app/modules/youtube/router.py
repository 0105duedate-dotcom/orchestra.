"""유튜브 요약 API (v29). main.py 에서 include 만 한다."""
from typing import Optional

from fastapi import APIRouter, HTTPException, Query, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from app.modules.youtube import channels, charts, lenses, store, worker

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


class BudgetIn(BaseModel):
    total: float = Field(ge=0, le=1440)
    areas: dict[str, float]
    leftover: bool = True
    subs: Optional[dict[str, bool]] = None   # v40: 몫이 없으면 자막으로 대신
    quota_subs: Optional[bool] = None        # v41: Gemini 한도에 막히면 자막으로 먼저


@router.get("/budget")
def get_budget():
    """v39 하루 시청 시간 배분: 분야마다 몫(분)·오늘 쓴 분."""
    return store.share_used()


@router.put("/budget")
def put_budget(body: BudgetIn):
    return _g(store.set_budget, body.total, body.areas, body.leftover, body.subs, body.quota_subs)


@router.get("/dossier-videos/{ticker}")
def dossier_videos(ticker: str, limit: int = Query(15, ge=1, le=40)):
    """v41 ⑧ 심층 분석: 이 회사가 나온 영상의 요약·주장·금융 렌즈."""
    from app.modules.youtube import dossier_link
    return {"ticker": ticker.upper(), "items": dossier_link.videos(ticker, limit)}


@router.get("/subs-check")
def subs_check(url: str):
    """v40 이 영상에 받을 수 있는 자막이 있나 (언어·자동 자막·글자 수·앞부분)."""
    from app.modules.youtube import textllm
    vid = _g(store.video_id, url)
    try:
        s = textllm.fetch_subs(vid)
    except store.YtError as e:
        return {"video_id": vid, "ok": False, "why": str(e)}
    lines = textllm._blocks(s["items"])
    return {"video_id": vid, "ok": True, "lang": s["lang"], "generated": s["generated"],
            "chars": sum(len(x) for x in lines), "lines": len(lines), "head": lines[:3]}


@router.get("/text-models")
def text_models(probe: bool = False):
    """v40 글 정리(렌즈·자막) 통로 순서와 쓸 수 있나. probe=true 면 통로·모델마다 짧게 실제로 물어봄."""
    from app.modules.youtube import textllm
    out = {"order": textllm.status()}
    if probe:
        out["probe"] = textllm.probe()
    return out


@router.get("/paid")
def paid_status(probe: bool = False):
    """v58 구글 유료 사용 — 유튜브 유료 키(우선 채널)·Vertex(크레딧)의 쓴 금액(어림)·상한·스위치. probe=true 면 Vertex 를 아주 짧게 불러 봄."""
    from app.core import google_spend as GS
    from app.modules.chat import vertex as V
    ok, why = store.paid_ok()
    return {"spend": GS.summary(), "yt_paid": {"ready": ok, "why": why, "mode": __import__("os").environ.get("YT_PAID_MODE") or "fallback"},
            "vertex": V.status(probe)}


@router.get("")
def list_notes(area: str = "", q: str = "", ticker: str = "", limit: int = Query(60, ge=1, le=300), channel: str = ""):
    out = _g(store.listing, area or None, q or None, ticker or None, limit, channel or None)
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


# ---- 장표 → 투자 연결 (v35, charts.py) — '/{nid}' 보다 먼저

class ChartAddIn(BaseModel):
    t: str = Field(min_length=1, max_length=12, description="영상 시각 12:34 · 1:02:03 · 초")
    note: Optional[str] = Field(None, max_length=800)


class ChartPatchIn(BaseModel):
    title: Optional[str] = Field(None, max_length=300)
    scope: Optional[str] = None
    theme: Optional[str] = None
    sectors: Optional[list[str]] = None
    tickers: Optional[list[str]] = None
    what: Optional[str] = Field(None, max_length=3000)
    reading: Optional[str] = Field(None, max_length=3000)


@router.get("/charts")
def chart_list(scope: str = "", ticker: str = "", sector: str = "", theme: str = "", q: str = "",
               limit: int = Query(80, ge=1, le=300), values: bool = False):
    """장표 목록 (scope 거시·섹터·종목·기타). values=1 이면 이은 거시 지표의 orchestra 최신 값·영상 날 값도."""
    return _g(charts.listing, scope or None, ticker or None, sector or None, q or None, None, theme or None, False, limit, values)


@router.get("/charts/dossier/{ticker}")
def chart_for_dossier(ticker: str, limit: int = Query(30, ge=1, le=100)):
    return _g(charts.for_dossier, ticker, limit)


@router.get("/charts/{cid}")
def chart_get(cid: int):
    return _g(charts.get, cid)


@router.get("/charts/{cid}/image")
def chart_image(cid: int):
    p = _g(charts.image_path, cid)
    return FileResponse(p, media_type="image/jpeg", headers={"Cache-Control": "max-age=86400"})


@router.patch("/charts/{cid}")
def chart_patch(cid: int, b: ChartPatchIn):
    return _g(charts.patch, cid, b.model_dump(exclude_none=True))


@router.post("/charts/{cid}/redo", status_code=202)
def chart_redo(cid: int):
    r = _g(charts.redo, cid)
    worker.wake()
    return r


@router.delete("/charts/{cid}", status_code=204)
def chart_delete(cid: int):
    _g(charts.delete, cid)
    return Response(status_code=204)


@router.get("/{nid}/charts")
def note_charts(nid: int):
    return _g(charts.note_charts, nid)


@router.post("/{nid}/charts", status_code=202)
def note_chart_add(nid: int, b: ChartAddIn):
    """이 시각의 장표도 읽어 줘 (병철이 직접)."""
    r = _g(charts.add_manual, nid, b.t, b.note)
    worker.wake()
    return r


@router.post("/{nid}/charts/scan", status_code=202)
def note_chart_scan(nid: int):
    """예전에 요약한 영상: 영상을 한 번 더 보고 장표 시각을 찾음 (그날 금융·보험 몫을 씀)."""
    r = _g(charts.request_scan, nid)
    worker.wake()
    return r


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
