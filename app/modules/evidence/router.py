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
    return store.pipeline_health(hours=hours)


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
