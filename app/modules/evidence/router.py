"""근거 카드 API (v59 Step 1). main.py 에서 include 만 한다. 카드는 읽기 전용 (v59 Step 3: IB 수집 돌리기 POST 하나)."""
from typing import Optional

from fastapi import APIRouter, HTTPException, Query

from app.modules.evidence import store

router = APIRouter(prefix="/api/evidence", tags=["근거 카드"])


@router.get("/ticker/{ticker}")
def by_ticker(ticker: str, since: Optional[str] = None, limit: int = Query(50, ge=1, le=500)):
    cards = store.cards_by_ticker(ticker, since=since, limit=limit)
    # v59 Step 5: counts(입장별 개수)는 새 필드 — 예전 ticker · cards 는 그대로
    return {"ticker": ticker.upper(), "cards": cards, "counts": store.stance_counts(cards)}


@router.get("/recent")
def recent(source_type: Optional[str] = None, limit: int = Query(50, ge=1, le=500)):
    if source_type and source_type not in store.SOURCE_TYPES:
        raise HTTPException(400, f"source_type 은 {', '.join(store.SOURCE_TYPES)} 중 하나")
    return {"cards": store.recent_cards(source_type=source_type, limit=limit), "stats": store.card_stats()}


@router.get("/health")
def health(hours: int = Query(24, ge=1, le=24 * 30)):
    out = store.pipeline_health(hours=hours)
    try:   # v70 새 필드: 기관별 새 IB 카드 수 (예전 필드는 그대로)
        from app.modules.evidence import houses
        out["ib_houses"] = houses.intake(hours=hours)
    except Exception:   # noqa: BLE001
        pass
    try:   # v75 새 필드: 텔레그램 채널별 수집·실패 건수
        from app.modules.evidence import tg_channels
        out["telegram_channels"] = tg_channels.stats(hours)
    except Exception:   # noqa: BLE001
        pass
    try:   # v78 새 필드: 뮤즈 채널 대기·판독 중·완료·실패 건수
        from app.modules.muse import links as muse
        out["muse_links"] = muse.counts()
    except Exception:   # noqa: BLE001
        pass
    return out


# ---- v75 공개 금융 텔레그램 채널 (telegram.channels)
@router.get("/tg/channels")
def tg_channels_list(hours: int = Query(24, ge=1, le=24 * 30)):
    """등록된 수집 채널 + 채널별 최근 hours 시간 수집·카드·홍보 버림·실패 건수."""
    from app.modules.evidence import tg_channels
    return {"channels": tg_channels.list_channels(), "stats": tg_channels.stats(hours)}


@router.post("/tg/channels")
def tg_channels_add(body: dict):
    """{"channel": "@아이디 | t.me/링크", "name": "보일 이름(선택)"} → 설정 파일 config/telegram_channels.json 에 추가."""
    from app.modules.evidence import tg_channels
    r = tg_channels.add_channel(str((body or {}).get("channel") or ""), str((body or {}).get("name") or ""))
    if not r.get("ok"):
        raise HTTPException(400, r.get("error"))
    return r


@router.delete("/tg/channels/{username}")
def tg_channels_remove(username: str):
    from app.modules.evidence import tg_channels
    r = tg_channels.remove_channel(username)
    if not r.get("ok"):
        raise HTTPException(400, r.get("error"))
    return r


@router.post("/tg/run")
def tg_run():
    """텔레그램 채널 수집만 지금 뒤에서 한 번 (돌고 있으면 started=false)."""
    import threading
    from app.modules.evidence import tg_channels
    if tg_channels.state["running"]:
        return {"started": False}
    threading.Thread(target=tg_channels.run, daemon=True, name="tg-channels").start()
    return {"started": True}


@router.get("/tg/status")
def tg_status():
    from app.modules.evidence import tg_channels
    s = tg_channels.state
    return {"running": s["running"], "last_at": s["last_at"], "last": s["last"]}


@router.get("/cards/{card_id}/file")
def card_file(card_id: int):
    """v70: inbox/ib_reports 에서 읽은 장표 그림·리포트 PDF 원본 (신문 본문에 그림을 바로 싣기 위해). inbox 밖 경로는 거절."""
    from fastapi.responses import FileResponse
    from app.modules.finance import paper_charts
    p = paper_charts.card_file_path(card_id)
    if not p:
        raise HTTPException(404, "파일 없음")
    return FileResponse(str(p), media_type=paper_charts.MIME.get(p.suffix.lower(), "application/octet-stream"))


# ---- v59 Step 3 글로벌 IB 리서치 & 장표 Inbox
@router.post("/ib/run")
def ib_run():
    """공개 피드 · 인용 레이더 · inbox 판독을 뒤에서 한 번 돌린다."""
    from app.modules.evidence import ib_collect
    return {"started": ib_collect.run_background()}


@router.get("/ib/status")
def ib_status():
    from app.modules.evidence import ib_collect
    s = ib_collect.state
    return {"running": s["running"], "last_at": s["last_at"], "last": s["last"],
            "inbox": [p.name for p in ib_collect.inbox_files()], "inbox_dir": "inbox/ib_reports",
            "inbox_last": s.get("inbox_last"), "inbox_last_at": s.get("inbox_last_at")}   # v60: /ingest 결과 (새 필드)


@router.post("/ib/inbox")
def ib_inbox():
    """v60 (텔레그램 /ingest): inbox/ib_reports 의 PDF·장표만 지금 뒤에서 읽는다. 다른 IB 수집이 돌고 있으면 started=false."""
    from app.modules.evidence import ib_collect
    return {"started": ib_collect.run_inbox_background()}


# ---- v77 넣은 기사·원문 링크 (links.drop) — 메타 뮤즈·병철이 넣으면 읽고 정리해 아침 신문 '넣은 자료' 구획으로
@router.post("/links")
def links_add(body: dict):
    """{"urls": ["https://…", …] | "url": "https://…" | "text": "주소가 섞인 글", "note": "왜 넣었나(선택)", "by": "muse(기본)·byeong·에이전트 이름",
    "process": true(기본 — 바로 뒤에서 읽기 시작)} → {added, duplicate, bad, started}"""
    from app.modules.evidence import link_drop
    b = body or {}
    urls = b.get("urls") if b.get("urls") is not None else b.get("url")
    r = link_drop.submit(urls, note=str(b.get("note") or ""), by=str(b.get("by") or "muse"), via="api", text=str(b.get("text") or ""))
    if not r["added"] and not r["duplicate"]:
        raise HTTPException(400, "http(s) 주소를 찾지 못했습니다" + (f" ({', '.join(r['bad'][:3])})" if r["bad"] else ""))
    r["started"] = bool(r["added"]) and b.get("process", True) is not False and link_drop.enabled() and link_drop.run_background()
    return r


@router.get("/links")
def links_list(status: Optional[str] = None, limit: int = Query(30, ge=1, le=500), full: bool = False):
    from app.modules.evidence import link_drop
    if status and status not in link_drop.STATUSES:
        raise HTTPException(400, f"status 는 {', '.join(link_drop.STATUSES)} 중 하나")
    s = link_drop.state
    return {"links": link_drop.list_drops(status, limit, full), "counts": link_drop.counts(),
            "running": s["running"], "last_at": s["last_at"], "last": s["last"]}


@router.post("/links/run")
def links_run():
    """inbox/paper_links 파일 + 밀린 링크를 지금 뒤에서 처리 (돌고 있으면 started=false)."""
    from app.modules.evidence import link_drop
    return {"started": link_drop.run_background()}


@router.post("/links/{drop_id}/retry")
def links_retry(drop_id: int):
    from app.modules.evidence import link_drop
    r = link_drop.retry(drop_id)
    if not r.get("ok"):
        raise HTTPException(404, r.get("error"))
    r["started"] = link_drop.run_background()
    return r
