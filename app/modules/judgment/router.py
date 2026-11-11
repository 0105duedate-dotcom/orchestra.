"""판단 사슬 API (v18). 화면: static/judgment.js (금융 ⑨ · 레퍼런스 '판단 사슬' · 문제 정의 위쪽 · ④ 확인할 관계 검토)."""
from typing import Literal, Optional

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field

from app.core import memory
from app.modules.finance.collect import FinanceError
from app.modules.judgment import store
from app.modules.judgment.store import JudgmentError

router = APIRouter(prefix="/api/judgment", tags=["판단 사슬"])
Domain = Literal["금융", "레퍼런스", "문제 정의"]
Typ = Literal["관계", "견해", "조합", "글", "연결", "문제"]


def _guard(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except (JudgmentError, FinanceError, memory.NoteRuleError) as e:
        raise HTTPException(400, str(e))
    except Exception as e:   # 다른 모듈의 규칙 오류(ReferenceRuleError·ProblemRuleError 등)도 화면에 그대로
        if type(e).__name__.endswith("RuleError"):
            raise HTTPException(400, str(e))
        raise


@router.get("/overview")
def overview():
    return {d: store.stats(d) for d in ("금융", "레퍼런스", "문제 정의")}


@router.get("/pending")
def pending(domain: Optional[Domain] = None, types: Optional[str] = None):
    return store.pending(domain, [t for t in (types or "").split(",") if t] or None)


@router.get("/timeline")
def timeline(domain: Domain, days: int = Query(30, ge=0, le=3650)):
    return store.timeline(domain, days)


@router.get("/chain")
def chain(type: Typ, key: str):
    return _guard(store.chain, type, key)


class SlotDecision(BaseModel):
    slot: str
    decision: Literal["채택", "기각", "수정"]
    item: Optional[str] = Field(None, max_length=300)
    why: Optional[str] = Field(None, max_length=1000)


class DecideIn(BaseModel):
    type: Typ
    key: str
    action: Literal["확정", "채택", "기각", "수정", "보류", "다시 생각", "메모"]
    basis: Optional[str] = Field(None, max_length=3000)
    decisions: Optional[list[SlotDecision]] = None


@router.post("/decide")
def decide(d: DecideIn):
    r = _guard(store.decide, d.type, d.key, d.action, d.basis, [x.model_dump() for x in d.decisions or []])
    return {"round": r, "chain": store.chain(d.type, d.key)}


@router.get("/rules")
def rules(domain: Optional[Domain] = None):
    return store.list_rules(domain)


class RuleIn(BaseModel):
    domain: Domain
    category: str = Field(min_length=1, max_length=40)
    rule: str = Field(min_length=10, max_length=500)


@router.post("/rules", status_code=201)
def add_rule(r: RuleIn):
    return _guard(store.add_rule, r.domain, r.category, r.rule, "byeong", source="병철")


class RulePatch(BaseModel):
    rule: Optional[str] = Field(None, min_length=10, max_length=500)
    category: Optional[str] = Field(None, max_length=40)
    state: Optional[Literal["켜짐", "꺼짐"]] = None


@router.patch("/rules/{rid}")
def patch_rule(rid: int, p: RulePatch):
    return _guard(store.update_rule, rid, **p.model_dump())


@router.delete("/rules/{rid}", status_code=204)
def delete_rule(rid: int):
    store.delete_rule(rid)
    return Response(status_code=204)
