"""에크먼 모듈 API (v65) — /api/ackman/*. 기존 API 는 건드리지 않는다."""
from __future__ import annotations

import threading
from typing import Literal, Optional

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from app.modules.ackman import ackman_analyst as AN
from app.modules.ackman import collect as C
from app.modules.ackman import store as A
from app.modules.ackman import superinvestors as SI

router = APIRouter(prefix="/api/ackman", tags=["ackman"])
_RUNNING: dict[str, str] = {}      # 뒤에서 돌고 있는 분석 티커 → 시작 시각
_RLOCK = threading.Lock()


@router.get("/status")
def status():
    return {**C.status(), "analyzing": dict(_RUNNING)}


@router.get("/corpus")
def corpus(q: str = "", ticker: Optional[str] = None, category: Optional[str] = None, outcome: Optional[str] = None,
           limit: int = Query(20, ge=1, le=100)):
    return {"items": A.search(q, ticker=ticker, category=category, outcome=outcome, limit=limit), "stats": A.corpus_stats()}


@router.get("/corpus/{cid}")
def corpus_one(cid: int):
    e = A.get_entry(cid)
    if not e:
        raise HTTPException(404, "없는 항목")
    return e


@router.get("/13f")
def holdings(ticker: Optional[str] = None, period: Optional[str] = None, kind: Literal["13F", "13D"] = "13F",
             limit: int = Query(60, ge=1, le=300)):
    return {"periods": A.periods(), "rows": A.holdings(ticker=ticker, period=period, filing_type="13F-HR" if kind == "13F" else "13D",
                                                       limit=limit)}


class AddIn(BaseModel):
    url: Optional[str] = Field(None, max_length=2000)
    text: Optional[str] = Field(None, max_length=200000)
    title: Optional[str] = Field(None, max_length=300)
    source_type: Optional[Literal["letter", "deck", "interview", "news_quote", "post_mortem"]] = None


@router.post("/add")
def add(body: AddIn):
    """Track B — 유튜브 주소 · 기사 주소 · 복사한 X 스레드 글을 바로 코퍼스로."""
    try:
        return C.add(body.url, body.text, body.title, body.source_type)
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    except Exception as e:   # noqa: BLE001
        raise HTTPException(502, f"{type(e).__name__}: {str(e)[:300]}") from None


@router.post("/inbox")
def inbox():
    """Track C — inbox/ackman 의 주주서한·발표 덱 PDF 를 뒤에서 판독 (다른 에크먼 수집이 돌면 started=false)."""
    return {"started": C.run_inbox_background(), "files": [p.name for p in C.inbox_files()]}


@router.get("/consensus/{ticker}")
def consensus(ticker: str):
    """v66 컨센서스 — 유명 투자자(버핏·에크먼·드러켄밀러·테퍼·클라만·버리)의 13F 포지션·최근 매매·발언 → -100(숏) ~ +100(롱)."""
    try:
        return SI.consensus(ticker)
    except ValueError as e:
        raise HTTPException(400, str(e)) from None


@router.get("/superinvestors")
def superinvestors():
    return SI.status()


@router.post("/collect")
def collect(track: Literal["all", "sec", "superinvestors", "news", "youtube", "videos", "inbox"] = "all", force: bool = True):
    return {"started": C.run_background(force=force, tracks=None if track == "all" else [track])}


def _run_bg(t: str, force: bool) -> None:
    try:
        AN.analyze(t, force=force)
    except Exception:   # noqa: BLE001 — 실패는 health_log 에 남음
        pass
    finally:
        with _RLOCK:
            _RUNNING.pop(t, None)


@router.post("/analyze/{ticker}")
def analyze(ticker: str, force: bool = False, wait: bool = False):
    """에크먼 렌즈 분석. wait=true 면 끝날 때까지(1~3분) 기다려 결과, 아니면 뒤에서 돌리고 started."""
    try:
        t = AN._norm(ticker)
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    if wait:
        try:
            return AN.analyze(t, force=force)
        except Exception as e:   # noqa: BLE001
            raise HTTPException(502, f"{type(e).__name__}: {str(e)[:400]}") from None
    with _RLOCK:
        if t in _RUNNING:
            return {"started": False, "running": True, "since": _RUNNING[t]}
        _RUNNING[t] = A.now()
    threading.Thread(target=_run_bg, args=(t, force), daemon=True, name=f"ackman-{t}").start()
    return {"started": True}


@router.get("/analysis/{ticker}")
def analysis(ticker: str):
    try:
        t = AN._norm(ticker)
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    last = A.latest_analysis(t)
    return {"ticker": t, "running": t in _RUNNING, "analysis": ({**last["result"], "created_at": last["created_at"], "model": last["model"],
                                                                 "usd": last["usd"]} if last else None)}


@router.get("/analyses")
def analyses(limit: int = Query(30, ge=1, le=200)):
    return {"items": A.analyses(limit)}
