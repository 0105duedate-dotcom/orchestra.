"""근거 카드 API (v59 Step 1). main.py 에서 include 만 한다. 읽기 전용."""
from typing import Optional

from fastapi import APIRouter, HTTPException, Query

from app.modules.evidence import store

router = APIRouter(prefix="/api/evidence", tags=["근거 카드"])


@router.get("/ticker/{ticker}")
def by_ticker(ticker: str, since: Optional[str] = None, limit: int = Query(50, ge=1, le=500)):
    return {"ticker": ticker.upper(), "cards": store.cards_by_ticker(ticker, since=since, limit=limit)}


@router.get("/recent")
def recent(source_type: Optional[str] = None, limit: int = Query(50, ge=1, le=500)):
    if source_type and source_type not in store.SOURCE_TYPES:
        raise HTTPException(400, f"source_type 은 {', '.join(store.SOURCE_TYPES)} 중 하나")
    return {"cards": store.recent_cards(source_type=source_type, limit=limit), "stats": store.card_stats()}


@router.get("/health")
def health(hours: int = Query(24, ge=1, le=24 * 30)):
    return store.pipeline_health(hours=hours)
