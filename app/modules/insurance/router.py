"""보험 모듈 API — v64 신기술 위험 보험 레이더. main.py 에서 include 만 한다."""
from typing import Literal, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.modules.insurance import collect as C
from app.modules.insurance import store as S

router = APIRouter(prefix="/api/insurance/tech", tags=["보험 · 신기술 위험 레이더"])


class StatusIn(BaseModel):
    status: Literal["후보", "확인", "관심", "제외"]
    memo: Optional[str] = None


@router.get("/meta")
def meta():
    return {**S.meta(), "counts": S.counts(), "run": {k: C.state[k] for k in ("running", "last_at")},
            "last": C.state.get("last"), "hours": C._hours()}


@router.get("")
def list_products(tech: Optional[str] = None, status: Optional[str] = None, keyword: Optional[str] = None):
    return S.list_products(tech=tech or None, status=status or None, keyword=keyword or None)


@router.get("/overview")
def overview():
    """v64.3 해부 틀(공통 개념) · 큰 그림."""
    return S.get_overview() or {}


@router.get("/articles")
def list_articles(state: Optional[str] = None, only_launch: bool = False, limit: int = 60):
    return S.list_articles(state=state or None, only_launch=only_launch, limit=min(max(limit, 1), 300))


@router.post("/run")
def run_now():
    """[지금 찾기] — 뒤에서 돈다. 끝나면 /meta 의 last 에 결과."""
    return {"started": C.run_background(), "running": C.state["running"]}


@router.get("/{pid}")
def get_product(pid: int):
    p = S.get_product(pid)
    if p is None:
        raise HTTPException(404, f"id={pid} 상품이 없습니다")
    return p


@router.post("/{pid}/status")
def set_status(pid: int, s: StatusIn):
    """확인·관심·제외 버튼 (병철만 — MCP 도구는 없음)."""
    try:
        return S.set_status(pid, s.status, s.memo)
    except S.RadarRuleError as e:
        raise HTTPException(400, str(e))
