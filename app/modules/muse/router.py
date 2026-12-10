"""뮤즈 채널 API (v78) — main.py 에서 include 만."""
from typing import Optional

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import FileResponse

from app.modules.muse import links as M

router = APIRouter(prefix="/api/muse", tags=["뮤즈 채널"])
MIME = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}


@router.post("/links")
def add_link(body: dict):
    """{"url": "https://…", "note": "한 줄 메모(선택)", "by": "muse(기본)", "text": "유료벽이면 붙여 넣은 본문(선택)",
    "images": [{"name": "…", "data": "base64 또는 data:image/png;base64,…"}](선택), "process": true(기본 — 바로 뒤에서 판독)}"""
    b = body or {}
    imgs = b.get("images") if isinstance(b.get("images"), list) else None
    r = M.submit(str(b.get("url") or ""), note=str(b.get("note") or ""), by=str(b.get("by") or "muse"), via=str(b.get("via") or "api")[:20],
                 text=str(b.get("text") or ""), images=imgs)
    if not r.get("ok"):
        raise HTTPException(400, r.get("error"))
    r["started"] = b.get("process", True) is not False and r["status"] == "pending" and M.run_background()
    return r


@router.get("/links")
def list_links(status: Optional[str] = None, limit: int = Query(30, ge=1, le=300), full: bool = True):
    if status and status not in M.STATUSES:
        raise HTTPException(400, f"status 는 {', '.join(M.STATUSES)} 중 하나")
    s = M.state
    return {"links": M.list_links(status, limit, full), "counts": M.counts(), "running": s["running"], "last_at": s["last_at"], "last": s["last"]}


@router.post("/links/ingest")
def ingest(background: bool = True):
    """대기(pending) 링크를 지금 판독. background=false 면 끝날 때까지 기다려 결과를 돌려줌."""
    if not background:
        return M.run()
    return {"started": M.run_background(), "counts": M.counts()}


@router.post("/links/{link_id}/attach")
def attach(link_id: int, body: dict):
    """유료벽 폴백 — {"text": 본문, "images": [...]} 를 붙이고 다시 대기로 → 판독 시작."""
    b = body or {}
    r = M.attach_manual(link_id, str(b.get("text") or ""), b.get("images") if isinstance(b.get("images"), list) else None)
    if not r.get("ok"):
        raise HTTPException(404, r.get("error"))
    r["started"] = M.run_background()
    return r


@router.post("/links/{link_id}/retry")
def retry(link_id: int):
    r = M.retry(link_id)
    if not r.get("ok"):
        raise HTTPException(404, r.get("error"))
    r["started"] = M.run_background()
    return r


@router.delete("/links/{link_id}")
def delete(link_id: int):
    r = M.delete(link_id)
    if not r.get("ok"):
        raise HTTPException(404 if "없는" in str(r.get("error")) else 409, r.get("error"))
    return r


@router.get("/charts/{chart_id}/image")
def chart_image(chart_id: int):
    p = M.chart_file(chart_id)
    if not p:
        raise HTTPException(404, "그림 없음")
    return FileResponse(str(p), media_type=MIME.get(p.suffix.lower(), "application/octet-stream"))
