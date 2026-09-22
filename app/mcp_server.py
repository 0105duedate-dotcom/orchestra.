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

Who = Literal["byeong", "claude", "meta"]
Kind = Literal["질문", "제안", "결정", "반박", "메모", "결론", "수집"]
ClaudeKind = Literal["질문", "제안", "반박", "메모", "결론", "수집"]

mcp = MCPServer(
    name="orchestra-memory",
    instructions=(
        "orchestra 기억 저장소. note 하나는 who(누가) / kind(어떤 종류의 말) / stage(모듈 이름) / "
        "body(본문) / basis(근거) / replies_to(어느 note에 대한 답인지)로 이루어진다. "
        "who: byeong=사용자, claude=Claude, meta=수집 전용(판단하지 않음). "
        "kind=결정은 사용자만 내린다."
    ),
)


def _check_replies_to(replies_to: Optional[int]) -> None:
    if replies_to is not None and memory.get_note(replies_to) is None:
        raise ToolError(f"replies_to={replies_to} 인 note가 없습니다.")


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
    if not body.strip():
        raise ToolError("body는 비어 있을 수 없습니다.")
    _check_replies_to(replies_to)
    return memory.add_note(who="claude", kind=kind, body=body, stage=stage, basis=basis, replies_to=replies_to)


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
    if not body.strip():
        raise ToolError("body는 비어 있을 수 없습니다.")
    return memory.add_note(who="byeong", kind="결정", body=body, stage=stage, basis=basis)


if __name__ == "__main__":
    init_db()
    mcp.run("stdio")
