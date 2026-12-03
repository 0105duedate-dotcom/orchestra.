"""클라우드 교대 API (v62). 기본(ORCHESTRA_CLOUD_ROLE=local)에서는 상태만 보이고 아무것도 하지 않는다."""
from fastapi import APIRouter, HTTPException
from fastapi.responses import HTMLResponse

from app.core import cloud_gate
from app.modules.cloud import bridge, delivery, runjob

router = APIRouter(prefix="/api/cloud", tags=["cloud"])


def _need_bridge():
    if cloud_gate.role() == "local":
        raise HTTPException(400, "ORCHESTRA_CLOUD_ROLE=local — 클라우드 교대가 꺼져 있음 (docs/modules/cloud.md)")


@router.get("/status")
def cloud_status():
    return bridge.status()


@router.post("/push")
def cloud_push():
    """지금 스냅숏 올리기 (임대를 쥔 쪽만)."""
    _need_bridge()
    try:
        return bridge.push_now()
    except Exception as e:   # noqa: BLE001
        raise HTTPException(502, f"올리지 못함: {type(e).__name__}")


@router.post("/release")
def cloud_release():
    """[클라우드에 맡기기] — 노트북을 덮기 전에: 마지막 스냅숏을 올리고 임대를 워커에게 넘김 (다시 잡지 않고 쉼)."""
    _need_bridge()
    try:
        return bridge.release(reason="화면에서 클라우드에 맡김", drain=False, park=True)
    except Exception as e:   # noqa: BLE001
        raise HTTPException(502, f"넘기지 못함: {type(e).__name__}")


@router.post("/claim")
def cloud_claim():
    """[다시 노트북이 맡기] — 워커에게 돌려 달라고 함."""
    _need_bridge()
    return bridge.claim()


# ---------------------------------------------------------------- v66 Cloud Run Job · 아침 신문 배달
@router.get("/paper.html", response_class=HTMLResponse)
def cloud_paper_html(day: str | None = None):
    """텔레그램·저장소로 보내는 것과 같은 한 장짜리 HTML (장표 포함)."""
    page = delivery.render_html(day)
    if not page:
        raise HTTPException(404, "그날 신문이 없음")
    return HTMLResponse(page)


@router.get("/delivery")
def cloud_delivery():
    from app.modules.finance import store
    return {"enabled": delivery.enabled(), "telegram": bool(delivery._token() and delivery._chat()),
            "state": dict(delivery.STATE), "delivered": store.get_setting(delivery.KEY) or {}}


@router.post("/deliver")
def cloud_deliver(day: str | None = None, force: bool = False):
    """[텔레그램으로 보내기] — 그날 호를 저장소에 두고 텔레그램으로 (force = 이미 보냈어도 다시)."""
    r = delivery.deliver(day, force=force)
    if not r.get("ok") and r.get("why"):
        raise HTTPException(404, r["why"])
    return r


@router.get("/runjob")
def cloud_runjob_last():
    """Cloud Run Job 의 마지막 실행 기록 (저장소 runs/latest.json)."""
    try:
        return {"last": runjob.last_report()}
    except Exception as e:   # noqa: BLE001
        raise HTTPException(502, f"읽지 못함: {type(e).__name__}")
