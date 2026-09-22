"""기억 저장소 MCP 서버 (stdio).

Claude 데스크톱 앱이 이 파일을 직접 실행한다. DB는 app/core/memory.py 함수로만 다룬다.
stdout은 MCP 통신 전용이므로 print를 쓰면 안 된다.

직접 확인하려면 (C:\\orchestra 에서):
    .venv\\Scripts\\python app\\mcp_server.py
"""
import sys
from pathlib import Path
from typing import Annotated, Literal, Optional

# 데스크톱 앱은 작업 폴더를 정해 주지 않으므로 프로젝트 루트를 직접 경로에 넣는다.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mcp.server.mcpserver import MCPServer  # noqa: E402
from mcp.server.mcpserver.exceptions import ToolError  # noqa: E402
from pydantic import Field  # noqa: E402

from app.core import memory  # noqa: E402
from app.core.db import init_db  # noqa: E402
from app.modules.problem import store as problems  # noqa: E402

Who = Literal["byeong", "claude", "meta"]
Kind = Literal["질문", "제안", "결정", "반박", "메모", "결론", "수집"]
ClaudeKind = Literal["질문", "제안", "반박", "메모", "결론", "수집"]

mcp = MCPServer(
    name="orchestra-memory",
    instructions=(
        "orchestra 기억 저장소. note 하나는 who(누가) / kind(어떤 종류의 말) / stage(모듈 이름) / "
        "body(본문) / basis(근거) / replies_to(어느 note에 대한 답인지)로 이루어진다. "
        "who: byeong=사용자, claude=Claude, meta=수집 전용(판단하지 않음). "
        "kind=결정은 사용자만 내린다. "
        "문제 정의 모듈: add_problem_candidate 로 후보를 올리고 set_insurability 로 보험가능성을 1차 판정한다. "
        "채택·보류·기각은 사용자가 화면 버튼으로만 한다(Claude용 도구 없음)."
    ),
)


def _add(**fields) -> dict:
    try:
        return memory.add_note(**fields)
    except memory.NoteRuleError as e:
        raise ToolError(str(e)) from None


@mcp.tool()
def search_notes(
    stage: Annotated[Optional[str], Field(description="모듈 이름(예: 금융, 문제정의). 비우면 전체")] = None,
    who: Annotated[Optional[Who], Field(description="누가 남긴 note인지. 비우면 전체")] = None,
    kind: Annotated[Optional[Kind], Field(description="note 종류. 비우면 전체")] = None,
    keyword: Annotated[Optional[str], Field(description="body·basis에서 찾을 단어. 비우면 전체")] = None,
    limit: Annotated[int, Field(ge=1, le=200, description="최대 개수")] = 20,
) -> list[dict]:
    """기억 저장소에서 조건에 맞는 note를 최신순으로 찾는다.

    조건을 모두 비우면 최근 note 목록이 된다("최근 메모 보여줘" 같은 요청).
    조건을 여러 개 주면 모두 만족하는 note만 반환한다.
    """
    return memory.search_notes(stage=stage, who=who, kind=kind, keyword=keyword, limit=limit)


@mcp.tool()
def get_thread(
    note_id: Annotated[int, Field(description="묶음에 속한 아무 note의 id")],
) -> list[dict]:
    """note_id가 속한 질문-답 묶음 전체를 id순(오래된 것부터)으로 반환한다.

    replies_to를 따라 맨 처음 note까지 올라간 뒤, 그 아래 모든 답글을 모은다.
    """
    thread = memory.get_thread(note_id)
    if not thread:
        raise ToolError(f"id={note_id} 인 note가 없습니다.")
    return thread


@mcp.tool()
def add_note(
    kind: Annotated[ClaudeKind, Field(description="note 종류. '결정'은 쓸 수 없다")],
    body: Annotated[str, Field(min_length=1, description="본문. 자연어로, 나중에 읽어도 이해되게")],
    stage: Annotated[Optional[str], Field(description="모듈 이름(예: 금융, 문제정의)")] = None,
    basis: Annotated[Optional[str], Field(description="판단 근거")] = None,
    replies_to: Annotated[Optional[int], Field(description="답하는 대상 note의 id")] = None,
) -> dict:
    """Claude 이름(who="claude")으로 기억 저장소에 note를 하나 남기고, 저장된 note를 반환한다.

    who는 항상 "claude"로 고정된다. kind="결정"은 거부된다. 결정은 사용자만 내린다.
    """
    return _add(who="claude", kind=kind, body=body, stage=stage, basis=basis, replies_to=replies_to)


@mcp.tool()
def record_my_decision(
    body: Annotated[str, Field(min_length=1, description="사용자가 내린 결정의 내용")],
    stage: Annotated[Optional[str], Field(description="모듈 이름(예: 금융, 문제정의)")] = None,
    basis: Annotated[Optional[str], Field(description="사용자가 밝힌 결정 근거")] = None,
) -> dict:
    """사용자(byeong)의 결정을 기록한다 (who="byeong", kind="결정").

    사용자가 명시적으로 결정을 기록하라고 할 때만 호출한다.
    Claude가 스스로 판단해 결정을 대신 기록하거나, 대화 내용에서 결정을 추측해 기록하면 안 된다.
    """
    return _add(who="byeong", kind="결정", body=body, stage=stage, basis=basis)


# ---------------------------------------------------------------- 문제 정의 (5단계)

Grade = Literal["○", "△", "✕"]


def _prob(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except problems.ProblemRuleError as e:
        raise ToolError(str(e)) from None


@mcp.tool()
def add_problem_candidate(
    title: Annotated[str, Field(min_length=1, description="문제를 한 줄로. 예: '프리랜서 배달기사의 사고 후 소득 공백'")],
    victim: Annotated[Optional[str], Field(description="누가 피해를 입나")] = None,
    loss: Annotated[Optional[str], Field(description="무엇을 잃나 (돈·시간·건강 등, 구체적으로)")] = None,
    freq_severity: Annotated[Optional[str], Field(description="빈도·심도 메모. 숫자가 있으면 출처와 함께")] = None,
    cost_bearer: Annotated[Optional[str], Field(description="지금 그 비용을 누가 부담하나")] = None,
    why_unsolved: Annotated[Optional[str], Field(description="왜 시장(보험사 등)이 아직 안 풀었나")] = None,
    sources: Annotated[Optional[list[str]], Field(description="출처 링크 목록 (금감원·국회 의안정보·보험연구원 등)")] = None,
) -> dict:
    """문제 정의 모듈에 사회 문제 '후보'를 하나 올린다. 상태는 항상 '후보'로만 생긴다.

    채택·보류·기각은 사용자가 화면 버튼으로 직접 한다. 올린 뒤 set_insurability 로 1차 판정을 붙인다.
    """
    return _prob(problems.add_candidate, title=title, created_by="claude", victim=victim, loss=loss,
                 freq_severity=freq_severity, cost_bearer=cost_bearer, why_unsolved=why_unsolved,
                 sources=sources)


@mcp.tool()
def set_insurability(
    problem_id: Annotated[int, Field(description="문제 id")],
    homogeneous: Annotated[Optional[Grade], Field(description="다수의 동질적 위험: ○/△/✕")] = None,
    homogeneous_memo: Annotated[Optional[str], Field(description="그렇게 본 이유")] = None,
    fortuitous: Annotated[Optional[Grade], Field(description="우연성: ○/△/✕")] = None,
    fortuitous_memo: Annotated[Optional[str], Field(description="그렇게 본 이유")] = None,
    measurable: Annotated[Optional[Grade], Field(description="측정 가능성: ○/△/✕")] = None,
    measurable_memo: Annotated[Optional[str], Field(description="그렇게 본 이유")] = None,
    non_catastrophic: Annotated[Optional[Grade], Field(description="비파국성: ○/△/✕")] = None,
    non_catastrophic_memo: Annotated[Optional[str], Field(description="그렇게 본 이유")] = None,
    affordable: Annotated[Optional[Grade], Field(description="보험료 감당 가능성: ○/△/✕")] = None,
    affordable_memo: Annotated[Optional[str], Field(description="그렇게 본 이유")] = None,
) -> dict:
    """문제의 보험가능성 다섯 요건을 1차 판정한다(○ 충족 / △ 조건부 / ✕ 불충족).

    준 요건만 덮어쓴다. 1차 판정일 뿐이며 문제의 상태(후보/채택 등)는 바꾸지 않는다.
    """
    given = {"homogeneous": (homogeneous, homogeneous_memo), "fortuitous": (fortuitous, fortuitous_memo),
             "measurable": (measurable, measurable_memo),
             "non_catastrophic": (non_catastrophic, non_catastrophic_memo),
             "affordable": (affordable, affordable_memo)}
    grades = {k: {"grade": g, "memo": m} for k, (g, m) in given.items() if g is not None}
    return _prob(problems.set_insurability, problem_id, grades)


@mcp.tool()
def list_problems(
    status: Annotated[Optional[Literal["후보", "보류", "채택", "기각"]], Field(description="상태로 거르기. 비우면 전체")] = None,
    keyword: Annotated[Optional[str], Field(description="제목·본문 칸에서 찾을 단어")] = None,
) -> list[dict]:
    """문제 정의 모듈의 문제 목록(최신순). 판정 표(insurability)도 함께 온다.

    새 후보를 올리기 전에 비슷한 문제가 이미 있는지 확인할 때 쓴다.
    """
    return _prob(problems.list_problems, status=status, keyword=keyword)


if __name__ == "__main__":
    init_db()
    mcp.run("stdio")
