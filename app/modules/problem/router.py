"""문제 정의 모듈 API (5단계). main.py 에서 include 만 한다."""
from typing import Literal, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.core import memory
from app.core.db import GRADE_VALUES, INSURABILITY_CRITERIA, PROBLEM_STATUS
from app.modules.problem import store

router = APIRouter(prefix="/api/problems", tags=["문제 정의"])


class CandidateIn(BaseModel):
    title: str = Field(min_length=1)
    victim: Optional[str] = None
    loss: Optional[str] = None
    freq_severity: Optional[str] = None
    cost_bearer: Optional[str] = None
    why_unsolved: Optional[str] = None
    sources: list[str] = []


class GradeIn(BaseModel):
    grade: Literal["○", "△", "✕"]
    memo: Optional[str] = None


class DecisionIn(BaseModel):
    decision: Literal["채택", "보류", "기각"]
    basis: str = Field(min_length=1, description="판단 근거 (필수)")


def _guard(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except (store.ProblemRuleError, memory.NoteRuleError) as e:
        raise HTTPException(400, str(e))


@router.get("/meta")
def problem_meta():
    return {
        "status": list(PROBLEM_STATUS),
        "decisions": list(store.DECISIONS),
        "grades": list(GRADE_VALUES),
        "criteria": [{"key": k, "label": v} for k, v in INSURABILITY_CRITERIA],
    }


@router.get("")
def list_problems(status: Optional[str] = None, keyword: Optional[str] = None):
    return _guard(store.list_problems, status=status or None, keyword=keyword or None)


@router.post("", status_code=201)
def add_candidate(c: CandidateIn):
    """화면에서 병철이 직접 후보를 올릴 때. 상태는 항상 '후보'."""
    return _guard(store.add_candidate, created_by="byeong", **c.model_dump())


@router.get("/{problem_id}")
def get_problem(problem_id: int):
    p = store.get_problem(problem_id)
    if p is None:
        raise HTTPException(404, f"id={problem_id} 인 문제가 없습니다.")
    p["decisions"] = store.decision_history(problem_id)
    return p


@router.put("/{problem_id}/insurability")
def set_insurability(problem_id: int, grades: dict[str, GradeIn]):
    return _guard(store.set_insurability, problem_id, {k: v.model_dump() for k, v in grades.items()})


@router.post("/{problem_id}/decision")
def decide(problem_id: int, d: DecisionIn):
    """채택·보류·기각 버튼. 근거 필수, 결과는 병철의 결정으로 기억 저장소에 남는다."""
    return _guard(store.decide, problem_id, d.decision, d.basis)
