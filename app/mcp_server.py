"""기억 저장소 MCP 서버 (stdio).

Claude 데스크톱 앱이 이 파일을 직접 실행한다. DB는 app/core/memory.py 함수로만 다룬다.
stdout은 MCP 통신 전용이므로 print를 쓰면 안 된다.

직접 확인하려면 (C:\\orchestra 에서):
    .venv\\Scripts\\python app\\mcp_server.py
"""
import json
import sys
from pathlib import Path
from typing import Annotated, Any, Literal, Optional

# 데스크톱 앱은 작업 폴더를 정해 주지 않으므로 프로젝트 루트를 직접 경로에 넣는다.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dotenv import load_dotenv  # noqa: E402
from mcp.server.mcpserver import MCPServer  # noqa: E402
from mcp.server.mcpserver.exceptions import ToolError  # noqa: E402
from pydantic import BaseModel, Field  # noqa: E402

from app.core import authors, memory  # noqa: E402
from app.core.db import init_db  # noqa: E402
from app.modules.finance import build as fin_build  # noqa: E402
from app.modules.finance import collect as fin_collect  # noqa: E402
from app.modules.finance import dossier as fin_dossier  # noqa: E402
from app.modules.finance import gurus as fin_gurus  # noqa: E402
from app.modules.finance import markets as fin_mk  # noqa: E402
from app.modules.finance import portfolio as fin_pf  # noqa: E402
from app.modules.finance import scheduler as fin_scheduler  # noqa: E402
from app.modules.finance import store as fin  # noqa: E402
from app.modules.chat import store as chat  # noqa: E402
from app.modules.judgment import relations as jd_rel  # noqa: E402
from app.modules.judgment import store as jd  # noqa: E402
from app.modules.problem import store as problems  # noqa: E402
from app.modules.reference import collect as ref_collect  # noqa: E402
from app.modules.reference import drafts as ref_drafts  # noqa: E402
from app.modules.reference import essays as ref_essays  # noqa: E402
from app.modules.reference import filmpost as ref_film  # noqa: E402
from app.modules.reference import instagram as ref_instagram  # noqa: E402
from app.modules.reference import links as ref_links  # noqa: E402
from app.modules.reference import musings as ref_musings  # noqa: E402
from app.modules.reference import reading as ref_reading  # noqa: E402
from app.modules.reference import themes as ref_themes  # noqa: E402
from app.modules.reference import store as refs  # noqa: E402

# ---- 토큰 절약 (2026-10-14): 도구 결과를 모델에 넘길 때 JSON 들여쓰기·빈 값(null)을 빼고, 목록은 한 덩어리로.
# MCP 기본은 indent=2 + 목록 항목마다 따로 → 같은 내용이 20~30% 더 많은 토큰. 이미지·글 블록은 그대로 둔다.
from mcp.server.mcpserver.utilities import func_metadata as _fm  # noqa: E402
import pydantic_core as _pc  # noqa: E402


def _drop_none(v: Any) -> Any:
    if isinstance(v, dict):
        return {k: _drop_none(x) for k, x in v.items() if x is not None}
    if isinstance(v, (list, tuple)):
        return [_drop_none(x) for x in v]
    return v


_orig_convert = getattr(_fm, "_convert_to_content", None)   # mcp 판이 바뀌어 이름이 없으면 패치를 건너뜀


def _compact_convert(result: Any):
    if isinstance(result, str):
        return [_fm.TextContent(type="text", text=result)]
    if isinstance(result, (dict, list, tuple, BaseModel)):
        items = result if isinstance(result, (list, tuple)) else [result]
        if not any(isinstance(x, (_fm.ContentBlock, _fm.Image, _fm.Audio)) for x in items):
            data = _pc.to_jsonable_python(result, fallback=str)
            return [_fm.TextContent(type="text", text=json.dumps(_drop_none(data), ensure_ascii=False, separators=(",", ":")))]
    return _orig_convert(result)


if _orig_convert is not None:
    _fm._convert_to_content = _compact_convert

Who = str   # byeong | claude | meta | ai:회사/모델 (v19 이름표)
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
        "채택·보류·기각은 사용자가 화면 버튼으로만 한다(Claude용 도구 없음). "
        "레퍼런스 모듈(주제: 영화·철학·음악·책): Meta가 만든 JSON 묶음 폴더(또는 엑셀)는 C:\\orchestra\\inbox 에 두면 "
        "list_reference_inbox 로 확인하고 import_reference_inbox 로 가져온다. 설명이 없는 이미지는 view_reference 로 직접 보고 describe_reference 로 붙인다. "
        "게시물은 디자인 겹(design_desc)과 내용 겹(content_desc·keywords)으로 나뉜다. 자동 연결은 글자 겹침 기반이므로, "
        "묶음이 들어오면 list_batch_references 로 읽고 뜻이 통하는 다른 주제 쌍에 add_insight_link 로 이유를 단다. "
        "combine_references(mode='linked')는 연결을 따라 서로 다른 주제 3개 이상 × 주제당 1~2개를 모은다. "
        "금융 심층 분석: 병철이 채팅에서 '○○ 심층 분석해줘'라고 할 때만 add_dossier → dossier_facts → start_dossier_version → "
        "(공시·실적 통화·애널리스트 보고서·기사를 충분히 읽고) save_dossier_section × 10 → finish_dossier_version (10번째 youtube = 유튜브 종합 보고서 — 이 회사가 나온 영상들을 애널리스트 보고서처럼 하나로 녹임, dossier_facts.youtube_videos). "
        "실적 뒤 갱신은 dossier_plan 이 알려 준다. 투자 판단(사라·팔라)은 쓰지 않는다. "
        "구루의 눈(v39): 판을 끝내면(finish_dossier_version 의 guru_next) 이어서 guru_facts → 그 구루(우선 빌 애크먼)의 실제 보유·발언을 13F·서한·통화로 찾고 → "
        "save_guru_review(원칙별 ○△✕?·값 매기기 시나리오). 밀린 것은 guru_plan(= dossier_plan.guru_due). "
        "에크먼 렌즈(v65): 에크먼의 서한·인터뷰·반성 사례·13F 는 query_ackman_corpus, 종목을 퍼싱 8대 원칙으로 채점한 렌즈 의견은 run_ackman_analysis. "
        "오케스트라 대화창에서 넘어온 조사는 우편함(mailbox_plan → claim_mailbox → answer_mailbox)으로 처리하고 답은 같은 대화에 달린다. "
        "판단 사슬(v18): 수집·제안하기 전에 judgment_plan(분야)로 병철의 지난 결정에서 배우고(to_review → 규칙 → mark_judgment_reviewed), "
        "rethink 부터 다시 판단한다. 새 수집은 분야마다 2~4건만, 모든 수집·제안에 judgment(권고·확신·이유 단계)를 붙인다. "
        "기업 관계는 pair_review_plan → propose_relation_review(7칸 모두)로. 올린 판에서 사실·숫자 잘못을 찾으면 병철이 답하기 전에 amend_judgment 로 고친다(고친 기록이 남음). "
        "영어 에세이 공장(v21): 모으기·Jev 분류·조합·무료 모델 초고는 서버가 하루 한 번 스스로 한다. Claude 는 검토만 — "
        "essay_review_plan 으로 주제 없는 글(새 주제 제안 set_theme → essay_reclassify)과 문체 정리(draft_plan.reviews)를 본다. Claude 는 초고를 쓰지 않는다(병철이 직접 부탁할 때만)."
        " 유튜브(v29): 병철이 유튜브 주소를 주며 정리를 부탁하면 add_youtube_video(분야 고르기) — Gemini 가 영상을 직접 보고 요약해 yt_notes 에 저장한다. "
        "금융·레퍼런스·보험·문제 정의 일을 할 때 search_youtube_notes 로 저장한 영상 요약도 자료로 찾는다(영상의 주장은 출처와 함께, 사실 확인은 따로). "
        "채널을 지정해 자동 정리를 부탁하면 add_youtube_channel(서버가 3시간마다 새 영상을 요약 — 동영상·생방송 다시보기·재생목록 갈래, list_youtube_playlists). "
        "영상 하나는 분야 렌즈 여러 개로 나뉘어 깊게 정리된다(add_youtube_lens · deepen_youtube_lens)."
        " 유튜브 장표(v35): 금융 영상 화면에 띄운 그래프·표는 서버가 그림으로 받아 Gemini 가 읽고 거시/섹터/종목으로 나눠 둔다 — "
        "거시경제를 볼 때·심층 분석을 쓸 때 list_youtube_charts 로 찾고(dossier_facts 에도 youtube_charts 로 들어감), 영상의 주장은 영상·시각 출처와 함께 쓴다. "
        "병철이 '이 영상 몇 분 몇 초 그래프'를 말하면 add_youtube_chart. 매일 상관 기록은 corr_daily_history(계좌 묶음은 내보내지 않음)."
        " 거시 주간 정리(v38): 매주 정기 작업이 macro_brief_plan → 분야마다 공식 기관 자료·리포트를 찾아 add_macro_item → save_macro_brief(9분야)."
    ),
)


def _add(**fields) -> dict:
    try:
        return memory.add_note(**fields)
    except memory.NoteRuleError as e:
        raise ToolError(str(e)) from None


# ---- 판단 사슬(v18): Claude 가 수집·제안하는 모든 것에 '판단 한 판'(권고·확신·이유 단계)을 붙인다

class JudgmentStep(BaseModel):
    kind: Literal["전제", "근거", "추론", "반론", "결론", "확인할 것"] = Field(
        description="전제(무엇을 기준으로 보나) → 근거(자료·숫자, 출처) → 추론(그래서 무엇을 뜻하나) → 반론(이 판단이 틀릴 수 있는 이유) → 결론 → 확인할 것(무엇을 보면 판단이 바뀌나)")
    text: str = Field(description="쉬운 말 한두 문장")
    source: Optional[str] = Field(default=None, description="근거 주소나 문서 이름 (있으면)")


class JudgmentIn(BaseModel):
    recommendation: Literal["채택", "기각", "수정", "보류"] = Field(description="병철에게 권하는 결정")
    confidence: Literal["상", "중", "하"] = Field(description="확신")
    summary: str = Field(min_length=10, description="한 줄 판단 (무엇을 왜 권하나)")
    steps: list[JudgmentStep] = Field(min_length=4, description="이유 단계 4~7개 — 근거·반론·결론은 꼭")


def _check_judgment(j: Optional["JudgmentIn"]) -> None:
    if j is None:
        raise ToolError("judgment(권고·확신·한 줄 판단·이유 단계)가 필요합니다 — 판단 사슬 규칙(v18). judgment_plan 의 how 를 보세요.")
    try:
        jd.check_steps([x.model_dump() for x in j.steps])
    except jd.JudgmentError as e:
        raise ToolError(str(e)) from None


def _judge(typ: str, key, j: "JudgmentIn") -> Optional[dict]:
    try:
        r = jd.add_claude_round(typ, key, j.recommendation, j.confidence, j.summary, [x.model_dump() for x in j.steps])
        return {"round_id": r["id"], "n": r["n"], "state": "확인 대기"}
    except jd.JudgmentError as e:
        return {"error": str(e)}


@mcp.tool()
def search_notes(
    stage: Annotated[Optional[str], Field(description="모듈 이름(예: 금융, 문제정의). 비우면 전체")] = None,
    who: Annotated[Optional[Who], Field(description="누가 남긴 note인지 (byeong·claude·meta·ai:회사/모델 — 다른 회사 모델은 'ai:' 로 시작). 비우면 전체")] = None,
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
    """도구를 부른 AI 의 이름표(Claude 면 who="claude", 다른 모델이면 who="ai:회사/모델")로 기억 저장소에 note를 하나 남기고, 저장된 note를 반환한다.

    who는 부른 AI 로 정해진다(고를 수 없음). kind="결정"은 거부된다. 결정은 사용자만 내린다.
    """
    return _add(who=authors.current(), kind=kind, body=body, stage=stage, basis=basis, replies_to=replies_to)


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
    judgment: Annotated[Optional[JudgmentIn], Field(description="판단 한 판 (필수): 이 문제를 병철이 채택할 만한가 — 권고·확신·이유 단계")] = None,
) -> dict:
    """문제 정의 모듈에 사회 문제 '후보'를 하나 올린다. 상태는 항상 '후보'로만 생긴다. 한 번에 2~4개만, 깊게.

    채택·보류·기각은 사용자가 화면에서 직접 한다. 올린 뒤 set_insurability 로 1차 판정을 붙인다.
    먼저 judgment_plan('문제 정의') 의 규칙을 읽는다.
    """
    _check_judgment(judgment)
    p = _prob(problems.add_candidate, title=title, created_by=authors.current(), victim=victim, loss=loss,
              freq_severity=freq_severity, cost_bearer=cost_bearer, why_unsolved=why_unsolved,
              sources=sources)
    p["judgment"] = _judge("문제", p["id"], judgment)
    return p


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


# ---------------------------------------------------------------- 레퍼런스

def _ref(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except (refs.ReferenceRuleError, ref_drafts.DraftError) as e:
        raise ToolError(str(e)) from None


def _ref_summary(r: dict) -> dict:
    keys = ("id", "topic", "medium", "site", "title", "status", "source", "batch", "rank", "seen_count", "design_desc", "content_desc",
            "keywords", "permalink", "author", "note", "caption", "description", "axes_labeled",
            "described_by", "created_at", "score")
    return {k: r[k] for k in keys if k in r}


@mcp.tool()
def list_reference_axes() -> list[dict]:
    """레퍼런스 분류축 목록(이름과 적는 법 힌트). describe_reference 의 axes 키로 이 이름을 쓴다."""
    return [{"label": a["label"], "hint": a["hint"]} for a in refs.list_axes()]


@mcp.tool()
def list_references(
    status: Annotated[Optional[Literal["설명 대기", "완료"]], Field(description="'설명 대기'면 아직 설명이 없는 것만")] = None,
    topic: Annotated[Optional[str], Field(description="영화 / 철학 / 음악 / 책")] = None,
    limit: Annotated[int, Field(ge=1, le=200)] = 30,
) -> list[dict]:
    """저장된 레퍼런스(인스타 게시물 이미지 + 설명 + 주제) 목록, 최신순. 이미지는 view_reference 로 본다."""
    return [_ref_summary(r) for r in _ref(refs.list_references, status=status, topic=topic, limit=limit)]


@mcp.tool()
def view_reference(reference_id: Annotated[int, Field(description="레퍼런스 id")]) -> list:
    """레퍼런스 이미지를 직접 본다. 병철의 메모·캡션·지금 설명도 함께 온다.

    설명을 쓰기 전에 반드시 이 도구로 이미지를 먼저 본다.
    """
    from mcp.server.mcpserver import Image  # 도구를 쓸 때만 필요

    r = refs.get_reference(reference_id)
    if r is None:
        raise ToolError(f"id={reference_id} 인 레퍼런스가 없습니다.")
    path = refs.image_path(r)
    if path is None or not path.exists():
        return [json.dumps(_ref_summary(r), ensure_ascii=False), "(이 레퍼런스에는 이미지 사본이 없습니다)"]
    return [json.dumps(_ref_summary(r), ensure_ascii=False), _image_for_claude(path, Image)]


def _image_for_claude(path: Path, Image):
    """큰 이미지는 Claude가 받을 수 있는 크기로 줄여서 보낸다(원본 파일은 그대로). Pillow가 없으면 원본."""
    if path.stat().st_size <= 3_500_000:
        return Image(path=path)
    try:
        import io

        from PIL import Image as PILImage
    except ImportError:
        return Image(path=path)
    with PILImage.open(path) as im:
        im = im.convert("RGB")
        im.thumbnail((1600, 1600))
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=85)
    return Image(data=buf.getvalue(), format="jpeg")


@mcp.tool()
def describe_reference(
    reference_id: Annotated[int, Field(description="레퍼런스 id")],
    design: Annotated[Optional[str], Field(description=(
        "디자인 설명: 이미지를 본 그대로 구성·서체·색·여백·분위기를 구체적인 말로 3~5문장. "
        "나중에 '여백 많은 명조 타이포' 같은 문장으로 찾을 수 있게"))] = None,
    content: Annotated[Optional[str], Field(description="내용 설명: 이 게시물이 무엇을 말하는지(메시지·소재·관점) 2~4문장")] = None,
    keywords: Annotated[Optional[list[str]], Field(description="내용 키워드 3~8개. 다른 주제와 이어질 만한 개념어(예: 그리움, 반복, 시간)")] = None,
    axes: Annotated[Optional[dict[str, str]], Field(description=(
        "분류축 값 {축 이름: 값}. 축 이름은 list_reference_axes 의 label 그대로. 모르면 비워 둔다"))] = None,
    description: Annotated[Optional[str], Field(description="(예전 방식) 전체 설명 한 덩어리. design/content 를 쓰면 비워 둔다")] = None,
) -> dict:
    """레퍼런스에 디자인 설명·내용 설명·키워드·분류축을 붙인다(작성자 claude). 준 칸만 덮어쓰고, 연결을 다시 계산한다."""
    if not any([design, content, keywords, axes, description]):
        raise ToolError("design / content / keywords / axes / description 중 하나는 있어야 합니다.")
    fields = {}
    if design is not None:
        fields["design_desc"] = design
    if content is not None:
        fields["content_desc"] = content
    if keywords is not None:
        fields["keywords"] = keywords
    if description is not None:
        fields["description"] = description
    if axes:
        fields["axes"] = _ref(refs.axes_from_labels, axes)
    r = _ref(refs.update_reference, reference_id, authors.current(), **fields)
    ref_links.update_links([reference_id])
    return _ref_summary(r)


@mcp.tool()
def search_references(
    query: Annotated[str, Field(min_length=1, description="원하는 느낌을 문장으로. 예: '여백 많은 명조 타이포'")],
    limit: Annotated[int, Field(ge=1, le=50)] = 10,
) -> list[dict]:
    """설명이 문장과 가까운 레퍼런스를 순서대로. 디자인을 만들 때 참고 이미지를 고르는 데 쓴다."""
    return [_ref_summary(r) for r in refs.search(query, limit=limit)]


@mcp.tool()
def list_reference_inbox() -> list[dict]:
    """C:\\orchestra\\inbox 에 놓인 가져올 거리 목록.

    묶음 폴더(안에 .json 1개 + 이미지 파일들), .json 파일, .xlsx 파일을 보여 준다. '_' 로 시작하는 것은 무시.
    """
    return ref_collect.list_inbox()


@mcp.tool()
def import_reference_inbox(
    name: Annotated[str, Field(description="inbox 안의 묶음 폴더 이름 또는 파일 이름 (예: 0922, meta.json)")],
    download_images: Annotated[bool, Field(description="이미지가 주소(https://…)로 적혀 있으면 내려받아 사본 저장")] = True,
) -> dict:
    """Meta가 만든 JSON(+이미지 폴더) 또는 엑셀을 레퍼런스로 저장하고, 기억 저장소에 Meta의 수집 기록을 남긴다.

    같은 게시물·같은 이미지는 건너뛴다. 오류 없이 끝나면 inbox\\_가져옴\\ 으로 옮긴다.
    """
    return _ref(ref_collect.import_inbox, name, download_images=download_images)


@mcp.tool()
def combine_references(
    n: Annotated[int, Field(ge=1, le=30, description="만들 조합 개수")] = 5,
    min_topics: Annotated[int, Field(ge=1, description="최소 주제 수 (서로 다른 주제)")] = 3,
    max_per: Annotated[int, Field(ge=1, description="주제당 최대 개수")] = 2,
    topics: Annotated[Optional[list[str]], Field(description="쓸 주제만 (비우면 전체)")] = None,
    query: Annotated[Optional[str], Field(description="원하는 느낌 문장. 주면 가까운 것이 더 잘 뽑힌다 (random 모드)")] = None,
    seed: Annotated[Optional[int], Field(description="같은 값이면 같은 결과")] = None,
    mode: Annotated[Literal["linked", "random"], Field(description=(
        "linked: 내용 연결(자동+insight)을 따라 이어진 것끼리 모음 — 새 게시물 재조립용 / random: 무작위"))] = "linked",
    start_id: Annotated[Optional[int], Field(description="linked 모드에서 출발할 게시물 id")] = None,
) -> dict:
    """서로 다른 주제 min_topics 개 이상, 주제당 1~max_per 개로 레퍼런스를 묶은 조합을 만든다.

    linked 모드는 조합마다 why(묶인 이유 목록)와 design_reference(출발 게시물과 디자인이 닮은 것)를 함께 준다.
    이것을 뼈대로 새 게시물의 내용과 디자인을 구상한다.
    """
    if mode == "linked":
        out = []
        for i in range(n):
            try:
                out.append(ref_links.linked_combination(min_topics=min_topics, max_per=max_per, topics=topics,
                                                        seed=None if seed is None else seed + i, start_id=start_id))
            except refs.ReferenceRuleError as e:
                if not out:
                    raise ToolError(str(e)) from None
        return {"mode": "linked", "combinations": out}
    res = _ref(refs.make_combinations, n=n, min_topics=min_topics, max_per=max_per, topics=topics,
               query=query, seed=seed)
    for c in res["combinations"]:
        for g in c["groups"]:
            g["items"] = [_ref_summary(i) for i in g["items"]]
    return res


@mcp.tool()
def related_references(
    reference_id: Annotated[int, Field(description="레퍼런스 id")],
    limit: Annotated[int, Field(ge=1, le=30)] = 8,
) -> dict:
    """이 게시물과 디자인이 닮은 것(design) / 내용이 이어지는 다른 주제 게시물(content) / insight 연결."""
    return _ref(ref_links.related, reference_id, limit=limit)


@mcp.tool()
def list_reference_batches() -> list[dict]:
    """Meta 수집 묶음(3일마다) 목록: 새로 들어온 수, 이전에도 있던 인기 게시물 수."""
    return refs.list_batches()


@mcp.tool()
def list_batch_references(
    batch: Annotated[str, Field(description="묶음 이름 (list_reference_batches 의 batch)")],
    topic: Annotated[Optional[str], Field(description="영화 / 철학 / 음악 / 책")] = None,
) -> list[dict]:
    """한 묶음의 게시물들(주제·순위·디자인·내용·키워드). insight 연결을 찾을 때 이것부터 읽는다."""
    rows = _ref(refs.list_references, batch=batch, topic=topic)
    rows.sort(key=lambda r: (r["topic"] or "", r["rank"] or 999))
    return [_ref_summary(r) for r in rows]


@mcp.tool()
def list_content_links(
    batch: Annotated[Optional[str], Field(description="이 묶음 게시물이 낀 연결만")] = None,
    kind: Annotated[Optional[Literal["content", "insight"]], Field(description="비우면 둘 다")] = None,
    limit: Annotated[int, Field(ge=1, le=200)] = 40,
) -> list[dict]:
    """서로 다른 주제끼리의 내용 연결 목록 (insight 먼저, 그다음 점수 순)."""
    return ref_links.list_links(kind=kind, batch=batch, limit=limit)


@mcp.tool()
def add_insight_link(
    a: Annotated[int, Field(description="게시물 id")],
    b: Annotated[int, Field(description="다른 주제의 게시물 id")],
    reason: Annotated[str, Field(min_length=1, description=(
        "같이 보면 어떤 인사이트가 생기는지 2~3문장. 글자가 겹치지 않아도 뜻이 통하는 연결이 핵심 "
        "(예: 영화의 '반복되는 복도 장면' ↔ 키에르케고르의 '반복' 개념)"))],
    strength: Annotated[float, Field(ge=0, le=1, description="연결의 강도 0~1")] = 0.8,
    judgment: Annotated[Optional[JudgmentIn], Field(description="판단 한 판 (필수): 이 연결이 억지가 아닌가 — 권고·확신·이유 단계(반론 포함)")] = None,
) -> dict:
    """두 게시물 사이에 Claude가 판단한 insight 연결을 단다. 조합(linked)에서 자동 연결보다 무겁게 쓰인다. 한 번에 2~4개만.
    병철이 화면에서 기각하면 연결이 지워진다."""
    _check_judgment(judgment)
    link = _ref(ref_links.add_insight, a, b, reason, who=authors.current(), score=strength)
    link["judgment"] = _judge("연결", link["id"], judgment)
    return link


@mcp.tool()
def reference_design_groups(
    threshold: Annotated[float, Field(ge=0.05, le=1, description="높을수록 엄격하게 묶음")] = 0.3,
) -> list[dict]:
    """디자인이 닮은 게시물끼리 묶은 '디자인 모음' 목록."""
    return ref_links.design_groups(threshold=threshold)


@mcp.tool()
def fetch_meta_links(
    urls: Annotated[list[str], Field(min_length=1, description="Meta AI가 준 JSON 다운로드 링크들 (보통 주제별 4개)")],
    batch: Annotated[Optional[str], Field(description="묶음 이름. 비우면 오늘 날짜 (예: 2026-09-25)")] = None,
    import_now: Annotated[bool, Field(description="받은 뒤 바로 orchestra 에 가져오기")] = True,
) -> dict:
    """병철이 채팅에 붙여 준 Meta 다운로드 링크를 노트북의 inbox\\<묶음>\\ 에 받고 바로 가져온다.

    링크가 JSON 대신 웹페이지(로그인 화면 등)를 돌려주면 저장하지 않고 failed 에 이유를 담는다.
    """
    got = _ref(ref_collect.fetch_to_inbox, urls, batch)
    if import_now and got["saved"]:
        got["import"] = _ref(ref_collect.import_inbox, got["batch"])
    return got


@mcp.tool()
def import_reference_json(
    content: Annotated[Optional[str], Field(description="JSON 파일 내용(글) 그대로")] = None,
    content_base64: Annotated[Optional[str], Field(description=(
        "JSON 파일 내용을 base64 로 — Google Drive 커넥터 download_file_content 가 돌려준 content 값을 그대로 넣는다"))] = None,
    file_name: Annotated[str, Field(description="원래 파일 이름 (예: philosophy_top10.json). 항목에 주제가 없으면 이 이름으로 주제를 짐작")] = "meta.json",
    batch: Annotated[Optional[str], Field(description="수집 묶음 이름 (예: 2026-09-25). 비우면 JSON 안의 수집일, 그것도 없으면 파일 이름")] = None,
    topic: Annotated[Optional[str], Field(description="항목에 주제가 없을 때 쓸 주제 (영화·철학·음악·책)")] = None,
    image_urls: Annotated[bool, Field(description="항목의 이미지가 https:// 주소면 내려받아 사본 저장")] = True,
) -> dict:
    """JSON 을 orchestra 레퍼런스로 바로 저장한다 (파일을 inbox 에 둘 필요 없음).

    Google Drive 커넥터로 읽었을 때: download_file_content 의 content(base64)를 content_base64 에 그대로 넘긴다.
    (base64 를 직접 풀어 옮겨 적지 말 것 — 긴 파일에서 글자가 틀어진다.)
    같은 게시물은 새로 만들지 않고 순위·재등장만 갱신하고, 디자인·내용 연결을 계산하고, 기억 저장소에 Meta 수집 기록을 남긴다.
    이미지 파일 이름만 적힌 항목은 이미지 없이 저장된다.
    """
    if content_base64:
        import base64
        import binascii

        try:
            data = base64.b64decode(content_base64.split(",", 1)[-1] if content_base64.startswith("data:") else content_base64)
        except (binascii.Error, ValueError):
            raise ToolError("content_base64 를 풀 수 없습니다.") from None
    elif content:
        data = content.encode("utf-8")
    else:
        raise ToolError("content 또는 content_base64 중 하나가 필요합니다.")
    return _ref(ref_collect.import_json, data, file_name, download_images=image_urls, batch=batch, topic_hint=topic)

@mcp.tool()
def instagram_collect_now() -> dict:
    """인스타그램 공식 API(해시태그 인기 게시물)로 영화·철학·음악·책 주제별 10개를 지금 모아 orchestra 에 저장한다.

    설정(.env IG_USER_ID, IG_ACCESS_TOKEN)이 없으면 오류. 평소에는 서버가 3일마다 알아서 모은다.
    모은 게시물은 디자인·내용 설명이 비어 있으니 view_reference 로 보고 describe_reference 로 채운다.
    """
    return _ref(ref_instagram.collect_now)


# ---------------------------------------------------------------- 레퍼런스: 읽기 · 내용 주제 색인 · 저장한 조합
# 흐름: reading_plan → (브라우저로 읽기 또는 fetch_web_text) → save_reading → index_reference(게시물 색인)
#       → save_combination(구성품 역할 + 종합 설명). 조합 채택·보관은 병철이 화면에서 한다.

class ThemeTag(BaseModel):
    name: str = Field(description="내용 주제 이름 2~12자. 매체가 아니라 '무엇을 말하나' (예: 기억과 시간, 고독의 쓸모, 몸의 기억). "
                                  "이미 있는 주제(list_themes)와 뜻이 같으면 그 이름을 그대로 쓴다")
    reason: Optional[str] = Field(None, description="왜 이 주제에 속하는지 한 문장")
    weight: float = Field(1.0, description="1 = 중심 주제, 0.5 = 곁가지")
    description: Optional[str] = Field(None, description="새 주제일 때만: 이 주제가 무엇을 묻는지 한두 문장")


class ComboPart(BaseModel):
    ref_id: int = Field(description="게시물·글 id")
    role: str = Field(description="구성품 설명: 이 조합 안에서 맡는 역할 1~2문장 (예: '질문을 던지는 장면', '개념의 뼈대를 주는 글')")


def _theme_dicts(items: Optional[list[ThemeTag]]) -> list[dict]:
    return [t.model_dump() for t in (items or [])]


@mcp.tool()
def reading_plan() -> dict:
    """읽기 작업을 시작할 때 먼저 부른다: 읽을 사이트 목록·규칙, 병철이 '읽어 줘' 하고 넣은 주소, 지금 있는 내용 주제,
    주제가 아직 안 붙은 게시물 수, 최근 저장한 글."""
    th = ref_themes.list_themes()
    return {
        "sources": _ref(ref_reading.sources),
        "queue": ref_reading.queue_list(),
        "themes": [{"name": t["name"], "count": t["count"], "topics": t["topics"]} for t in th],
        "unindexed": len(ref_themes.unindexed(500)),
        # 최근 저장한 글 (다시 읽지 않도록 주소까지) — 매일 12편씩 읽으므로 넉넉히
        "recent_readings": [{"id": r["id"], "title": r["title"], "site": r.get("site"), "topic": r["topic"],
                             "url": r.get("permalink"), "saved": (r.get("created_at") or "")[:10]}
                            for r in refs.list_references(medium="글", limit=80)],
        "readings_by_topic": {t: len(refs.list_references(medium="글", topic=t)) for t in ("영화", "철학", "음악", "책")},
    }


@mcp.tool()
def fetch_web_text(
    url: Annotated[str, Field(description="글 주소")],
    max_chars: Annotated[int, Field(ge=1000, le=60000, description="본문 최대 글자 수")] = 20000,
) -> dict:
    """노트북에서 글 주소를 열어 제목·글쓴이·사이트·본문을 뽑아 준다(브라우저 없이). 본문이 비었거나
    자바스크립트로만 보이는 사이트면 데스크톱 앱 브라우저로 읽는다. 읽은 뒤 save_reading 으로 저장."""
    return _ref(ref_reading.fetch_web_text, url, max_chars)


@mcp.tool()
def save_reading(
    url: Annotated[str, Field(description="글 주소")],
    title: Annotated[str, Field(description="글 제목 (원어 그대로, 필요하면 '원제 — 한국어 뜻')")],
    topic: Annotated[Literal["영화", "철학", "음악", "책"], Field(description="종류: 이 글이 가장 가까운 매체·분야")],
    summary: Annotated[str, Field(description="요약 3~6문장, Claude 의 말로 (원문 문장을 옮기지 않는다). "
                                              "무엇을 주장하고, 어떤 예를 들고, 어떤 질문을 남기는지")],
    themes: Annotated[list[ThemeTag], Field(description="내용 주제 1~4개")],
    keywords: Annotated[Optional[list[str]], Field(description="개념 키워드 3~8개")] = None,
    excerpt: Annotated[Optional[str], Field(description="가장 중요한 한 대목 인용 300자 이하 (원문 그대로)")] = None,
    author: Annotated[Optional[str], Field(description="글쓴이")] = None,
    site: Annotated[Optional[str], Field(description="실린 곳 (예: Aeon)")] = None,
    judgment: Annotated[Optional[JudgmentIn], Field(description="판단 한 판 (필수): 이 글을 왜 골랐고 무엇에 쓸 수 있나 — 권고(채택=좋은 자료)·확신·이유 단계")] = None,
) -> dict:
    """읽은 웹 글을 '글'로 저장하고 내용 주제를 단다. 같은 주소면 새로 고친다. 원문 전체는 저장하지 않는다. 하루 2~4편만, 깊게."""
    _check_judgment(judgment)
    r = _ref(ref_reading.save_reading, url, title, topic, summary, authors.current(), author, site, excerpt, keywords,
             _theme_dicts(themes))
    return {"action": r["action"], "reference": _ref_summary(r["reference"]),
            "themes": [t["name"] for t in r["themes"]], "links": r["links"],
            "judgment": _judge("글", r["reference"]["id"], judgment)}


@mcp.tool()
def list_themes() -> list[dict]:
    """내용 주제 색인 전체: 이름, 설명, 속한 수, 종류별 수(kinds 가 3 이상이면 서로 다른 종류가 모인 좋은 글감), 큰 주제."""
    return [{k: t[k] for k in ("id", "name", "description", "count", "topics", "media", "kinds", "parent", "children",
                                "combos")} for t in ref_themes.list_themes()]


@mcp.tool()
def view_theme(theme: Annotated[str, Field(description="주제 이름 또는 id")]) -> dict:
    """주제 하나: 속한 게시물·글(이유 포함), 같이 자주 붙는 주제, 이 주제로 만든 조합."""
    t = _ref(ref_themes.get_theme, theme)
    t["members"] = [{k: m.get(k) for k in ("id", "topic", "medium", "title", "content_desc", "site", "reason", "weight")}
                    for m in t["members"]]
    return t


@mcp.tool()
def set_theme(
    name: Annotated[str, Field(description="주제 이름 (없으면 새로 만든다)")],
    description: Annotated[Optional[str], Field(description="이 주제가 무엇을 묻는지 한두 문장")] = None,
    parent: Annotated[Optional[str], Field(description="큰 주제 이름 (예: '시간' 아래 '기억과 시간')")] = None,
    new_name: Annotated[Optional[str], Field(description="이름을 바꿀 때")] = None,
) -> dict:
    """주제를 만들거나 설명·큰 주제·이름을 고친다."""
    t = _ref(ref_themes.ensure_theme, name, authors.current(), description, parent)
    if new_name or description or parent:
        t = _ref(ref_themes.update_theme, t["id"], new_name, description, parent)
    return {k: t.get(k) for k in ("id", "name", "description", "parent_id")}


@mcp.tool()
def merge_themes(
    source: Annotated[str, Field(description="없앨 주제 이름 또는 id")],
    into: Annotated[str, Field(description="남길 주제 이름 또는 id")],
) -> dict:
    """뜻이 같은 두 주제를 하나로 합친다 (source 의 게시물·글·조합이 into 로 옮겨감)."""
    s = _ref(ref_themes.get_theme, source)
    d = _ref(ref_themes.get_theme, into)
    t = _ref(ref_themes.merge_themes, s["id"], d["id"])
    return {"into": t["name"], "count": len(t["members"])}


@mcp.tool()
def index_reference(
    reference_id: Annotated[int, Field(description="게시물·글 id")],
    themes: Annotated[list[ThemeTag], Field(description="내용 주제 1~4개")],
    replace: Annotated[bool, Field(description="True 면 기존 주제를 지우고 이것으로 바꿈")] = False,
) -> dict:
    """게시물(또는 글)의 내용을 읽고 내용 주제를 단다. 먼저 list_themes 로 있는 주제를 확인하고 뜻이 같으면 재사용."""
    got = _ref(ref_themes.assign, reference_id, _theme_dicts(themes), authors.current(), replace)
    return {"reference_id": reference_id, "themes": [{"name": t["name"], "reason": t["reason"]} for t in got]}


@mcp.tool()
def list_unindexed_references(
    limit: Annotated[int, Field(ge=1, le=100)] = 30,
    medium: Annotated[Optional[Literal["게시물", "글"]], Field(description="게시물 또는 글만")] = None,
) -> list[dict]:
    """내용 설명은 있는데 주제가 아직 안 붙은 게시물·글 (index_reference 할 차례)."""
    return [{k: r.get(k) for k in ("id", "topic", "medium", "title", "content_desc", "description", "keywords", "caption")}
            for r in ref_themes.unindexed(limit, medium)]


@mcp.tool()
def save_combination(
    title: Annotated[str, Field(description="조합 제목 = 이 글감의 가제 (예: '반복은 지루함인가 구원인가')")],
    parts: Annotated[list[ComboPart], Field(description="구성품 2~8개와 각자의 역할. 서로 다른 종류(영화·철학·음악·책)와 글·게시물을 섞을수록 좋다")],
    synthesis: Annotated[str, Field(description="종합 설명 4~8문장: 이것들을 엮으면 어떤 이야기·질문이 되는지, 구성품들이 어떻게 서로를 비추는지")],
    themes: Annotated[list[str], Field(description="이 조합이 다루는 내용 주제 이름 1~3개")],
    angle: Annotated[Optional[str], Field(description="글쓰기 방향: 첫 문장 제안과 3~4단 구성")] = None,
    judgment: Annotated[Optional[JudgmentIn], Field(description="판단 한 판 (필수): 이 조합이 좋은 글감인가 — 권고·확신·이유 단계(반론: 억지로 엮은 곳은 없나)")] = None,
) -> dict:
    """주제를 중심으로 게시물·글을 묶어 글감(조합)으로 저장한다. 상태는 '후보'. 채택은 병철이 화면에서. 한 번에 1~2개만."""
    _check_judgment(judgment)
    c = _ref(ref_themes.save_combo, title, [p.model_dump() for p in parts], authors.current(), synthesis, angle, themes)
    return {"combo_id": c["id"], "title": c["title"], "topics": c["topics"], "themes": [t["name"] for t in c["themes"]],
            "judgment": _judge("조합", c["id"], judgment)}


@mcp.tool()
def describe_combination(
    combo_id: Annotated[int, Field(description="조합 id")],
    synthesis: Annotated[Optional[str], Field(description="종합 설명 4~8문장")] = None,
    roles: Annotated[Optional[dict[str, str]], Field(description="{게시물·글 id: 역할 설명}")] = None,
    angle: Annotated[Optional[str], Field(description="글쓰기 방향")] = None,
    title: Annotated[Optional[str], Field(description="제목을 바꿀 때")] = None,
    themes: Annotated[Optional[list[str]], Field(description="내용 주제 이름 (주면 바꿈)")] = None,
) -> dict:
    """저장된 조합(병철이 화면에서 저장한 것 포함)에 종합 설명·구성품 역할·글쓰기 방향을 채운다."""
    c = _ref(ref_themes.update_combo, combo_id, title, synthesis, angle,
             {int(k): v for k, v in (roles or {}).items()}, themes, None, authors.current())
    return {"combo_id": c["id"], "missing": c["missing"]}


@mcp.tool()
def list_saved_combinations(
    status: Annotated[Optional[Literal["후보", "채택", "보관"]], Field(description="상태로 거르기")] = None,
) -> list[dict]:
    """저장된 조합: 제목, 종합 설명, 구성품(역할), 주제, 비어 있는 칸(missing)."""
    out = []
    for c in ref_themes.list_combos(status):
        out.append({"id": c["id"], "title": c["title"], "status": c["status"], "synthesis": c["synthesis"],
                    "angle": c["angle"], "themes": [t["name"] for t in c["themes"]], "missing": c["missing"],
                    "parts": [{"id": i["id"], "topic": i["topic"], "medium": i["medium"], "title": i["title"],
                               "role": i["role"]} for i in c["items"]]})
    return out


# ---------------------------------------------------------------- 레퍼런스: 초고 · 병철이 고친 글 · 문체 장부

PieceForm = Literal["에세이", "인스타"]


class StyleExample(BaseModel):
    before: str = Field(description="Claude 가 쓴 문장(또는 구절)")
    after: str = Field(description="병철이 고친 문장")
    piece_id: Optional[int] = None


@mcp.tool()
def draft_plan() -> dict:
    """매일 초고 작업의 할 일: reviews(문체 장부로 정리할 병철 판) · rewrites(병철이 '메모대로 다시 써 줘'를 누른 글, 최신 판과 열린 메모)
    · requests(병철이 조합 카드에서 요청한 초고, 조합 내용 포함) · next_combo(요청이 없을 때 오늘 쓸 조합)
    · style(에세이·인스타 문체 장부: 켜진 규칙, 버릇 숫자, 병철이 자주 바꾼 말, 고친 예시, 메모) · how(형태별 쓰는 법과 순서)."""
    return _ref(ref_drafts.draft_plan)


@mcp.tool()
def essay_review_plan(limit: Annotated[int, Field(ge=1, le=60, description="몇 편까지")] = 20) -> dict:
    """[v21 영어 에세이 공장 — Claude 검토용] 현황(상태별 수·이번 달 Jev 비용·조합 수) · Jev 가 어느 주제에도 넣지 못한 글(no_theme: 제목·링크·매체)
    · 최근 작업 기록(모으기·분류·조합·초고, 오류) · 초고 작가(무료 모델)별 병철이 고친 정도(by_model, 낮을수록 병철 문체에 가까움).
    할 일: no_theme 가 쌓이면 링크를 읽고(fetch_web_text) 여러 글을 묶을 새 내용 주제를 set_theme 로 만든 뒤 essay_reclassify 로 다시 분류시킨다.
    v23: 무료 LLM 이 먼저 주제를 짓는다(공장의 '주제' 단계) — Claude 는 그 주제(ai_themes)를 보고 합치기(merge_themes)·이름 고치기만.
    channels = OpenRouter 밖 무료 통로(키·켜짐·고른 모델), jev = Jev 통로 순서.
    원문 요약을 저장하지 않는다(병철 요청: 링크 + 분류표만)."""
    st = ref_essays.stats()
    no_theme = [{k: e[k] for k in ("id", "title", "url", "site", "medium", "keep_p", "depth", "fit")}
                for e in ref_essays.list_essays("분류됨", 300) if not e["themes"]][:limit]
    prof = ref_drafts.style_profile("에세이", 0)
    from app.modules.reference import essay_writer
    from app.modules.chat import jev as _jev
    from app.modules.reference import free_llm as _fl
    ai_themes = [{k: t.get(k) for k in ("id", "name", "description", "created_by")} for t in ref_themes.list_themes()
                 if str(t.get("created_by") or "").startswith("ai:") and t.get("created_by") != ref_essays.jev_who()][-15:]
    return {"stats": st, "no_theme": no_theme, "by_model": prof.get("by_model", []), "ai_themes": ai_themes,
            "channels": _fl.status(), "jev": _jev.channels(),
            "writers": [{k: w[k] for k in ("key", "label", "enabled", "drafts", "fails", "last_error")} for w in essay_writer.writers()],
            "style_reviews_waiting": len(ref_drafts.pending_reviews())}


@mcp.tool()
def essay_reclassify(essay_ids: Annotated[list[int], Field(min_length=1, max_length=40, description="다시 분류할 에세이 id")]) -> dict:
    """[v21] 새 주제를 만든 뒤 이 에세이들을 Jev 가 다시 분류하게 '새로' 상태로 되돌린다(다음 분류 때 반영, 편당 1원 안쪽)."""
    out = []
    for i in essay_ids:
        try:
            out.append(ref_essays.skip(i, back=True)["id"])
        except ref_essays.EssayError as e:
            raise ToolError(str(e)) from None
    return {"queued": out}


@mcp.tool()
def get_draft(piece_id: Annotated[int, Field(description="글 id")]) -> dict:
    """글 하나: 모든 판(Claude/병철), 메모, 연결된 에세이·인스타 판, 가장 최근 병철 판과 바로 앞 Claude 판의 비교."""
    g = _ref(ref_drafts.get_piece, piece_id)
    if g.get("compare"):
        g["compare"] = {k: g["compare"][k] for k in ("summary", "shifts", "substitutions")}
    return g


@mcp.tool()
def save_draft(
    body: Annotated[str, Field(description="본문 전체. 에세이는 문단 사이 빈 줄. 인스타는 카드 사이 '---' 한 줄, 마지막에 '캡션:' 과 해시태그")],
    form: Annotated[PieceForm, Field(description="에세이 / 인스타")],
    title: Annotated[str, Field(description="제목")],
    combo_id: Annotated[Optional[int], Field(description="에세이를 새로 쓸 때: 어떤 조합(글감)으로 썼나")] = None,
    parent_id: Annotated[Optional[int], Field(description="인스타 판을 새로 쓸 때: 원래 에세이 id")] = None,
    piece_id: Annotated[Optional[int], Field(description="요청된 글이나 병철이 다시 써 달라고 한 글에 새 판을 쓸 때")] = None,
    note: Annotated[Optional[str], Field(description="무엇을 참고해 썼나 (조합 구성품, 반영한 규칙·메모) 2~4문장")] = None,
) -> dict:
    """Claude 가 쓴 초고(판)를 저장한다. 병철이 고치는 중인 글은 덮지 않는다 — 새 판은 '요청' 상태이거나 '다시 써 줘'를 누른 글에만.
    그 조합에 병철이 요청해 둔 빈 글이 있으면 거기에 채운다."""
    g = _ref(ref_drafts.save_claude_version, body, form, title, combo_id, piece_id, parent_id, note)
    return {"piece_id": g["id"], "form": g["form"], "title": g["title"], "status": g["status"], "versions": g["versions"],
            "chars": g["chars"], "parent_id": g["parent_id"]}


@mcp.tool()
def style_profile(form: Annotated[Optional[PieceForm], Field(description="에세이 / 인스타 (비우면 둘 다)")] = None) -> dict:
    """문체 장부 한 장 — 초고를 쓰기 전에 읽는다: 켜진 규칙(rules), 병철 글과 Claude 초고의 버릇 숫자 비교(numbers: 늘릴 것·줄일 것),
    병철이 자주 바꾼 말(substitutions), 최근에 고친 문장 예시, 열린·지난 메모, 고친 정도 추이(trend: 낮아질수록 초고가 병철 문체에 가까움)."""
    return _ref(ref_drafts.style_profile, form)


def _fp(fn, *a, **k):
    try:
        return fn(*a, **k)
    except ref_film.FilmError as e:
        raise ToolError(str(e)) from None


@mcp.tool()
def filmpost_rules() -> dict:
    """카드뉴스 자료 규칙 (v32, 병철이 정함 — 모든 AI 가 따름). 병철은 인스타그램 카드뉴스를 직접 쓰고, AI 는 그 글을 쓸 자료만 모은다(초고 금지).
    시작점 = 영화 또는 인디음악. 영화 → 자세한 설명(줄거리·핵심 장면·맥락·반응) + 엮을 애니메이션·철학/인문학 책(작품마다 설명·맞닿는 곳·다른 곳·확인된 인용).
    인디음악 → 곡·가수 설명 + 가사 풀이(가사 원문은 옮기지 않고 공식 가사 링크) + 엮을 시·소설·산문. 배경음악·실제 이미지(AI 그림 금지)까지.
    자료를 고치거나 더하기 전에 읽는다."""
    return {"rules": ref_film.RULES, "text": ref_film.rules_text(), "steps": ref_film.STEPS, "link_kinds": ref_film.LINK_KINDS}


@mcp.tool()
def list_filmposts(
    state: Annotated[Optional[str], Field(description="후보 · 진행 중 · 완성 · 멈춤 · 채택 · 보관 (비우면 모두)")] = None,
) -> dict:
    """카드뉴스 자료 목록 (시작점 영화/음악·단계·상태·규칙 점검 경고)."""
    r = ref_film.listing(state, 40)
    keep = ("id", "seed_kind", "film_title", "seed_artist", "film_year", "film_kind", "film_why", "title", "state", "step", "error", "warnings", "updated_at")
    return {"items": [{k: x.get(k) for k in keep} for x in r["items"]], "counts": r["counts"], "steps": r["steps"]}


@mcp.tool()
def get_filmpost(filmpost_id: Annotated[int, Field(description="카드뉴스 자료 번호")]) -> dict:
    """카드뉴스 자료 하나: 시작점(영화·음악) 정보, dossier(자세한 설명), 생각할 거리, links(엮은 작품 — 설명·맞닿는 곳·다른 곳·인용과 원문 확인),
    음악(확인 여부·유튜브·앨범·공식 가사 링크), 이미지, 조사(유튜브 요약 상태·웹 글·근거 주소), brief(참고 글 — 줄글), chat(대화창 질문·답), 경고."""
    return _fp(ref_film.get, filmpost_id)


@mcp.tool()
def start_filmpost(
    film: Annotated[str, Field(description="시작점 제목 — 영화 제목 또는 곡 제목 (한국어 권장)")],
    year: Annotated[Optional[int], Field(description="개봉·발표 연도 (같은 제목이 여럿일 때)")] = None,
    note: Annotated[Optional[str], Field(description="병철의 관심사 — 어떤 생각할 거리를 보고 싶은지")] = None,
    seed_kind: Annotated[Literal["영화", "음악"], Field(description="시작점 종류")] = "영화",
    artist: Annotated[Optional[str], Field(description="음악일 때 가수·밴드 (필수)")] = None,
) -> dict:
    """영화 또는 인디음악 한 곡으로 카드뉴스 자료를 시작한다 — 서버가 조사(Gemini+구글 검색·유튜브 해석/인터뷰 영상 요약) → 영상 기다림 →
    엮기(자세한 설명·엮을 작품·인용 원문 확인) → 음악·이미지를 차례로 진행. 진행은 get_filmpost 로 본다."""
    return _fp(ref_film.start, film, year, note, authors.current(), False, seed_kind=seed_kind, artist=artist)


@mcp.tool()
def save_filmpost_part(
    filmpost_id: Annotated[int, Field(description="카드뉴스 자료 번호")],
    part: Annotated[Literal["questions", "links", "music", "dossier", "title", "brief"], Field(description="고칠 칸")],
    value: Annotated[Any, Field(description="questions [{q, kind, evidence, spoiler}] · "
                                             "links [{kind 애니|책(철학)|책(인문학)|소설|시|산문|영화|음악, title, title_en, creator, year, where_to_read, about, meet, differ, "
                                             "quote(300자 이하 한국어), original(인용의 원문 그대로 — 애니 대사 말고는 필수), translator, where, summary, confidence, for_card}] · "
                                             "music [{title, artist, why, mood}] (실제로 있는 곡인지 도구가 확인, 첫 곡 = 배경음악) · "
                                             "dossier {영화: overview, plot, plot_spoiler, scenes[{scene, when, what, meaning}], context, reception, intent / "
                                             "음악: overview, artist, album, lyrics_reading(가사 원문 없이), sound, intent, reception} · title 글 · "
                                             "brief 참고 글(줄글 — 모든 자료를 이어 쓴 긴 글, 소제목·글머리표 없이 문단만, 400자 이상)")],
) -> dict:
    """카드뉴스 자료의 한 칸을 규칙대로 고쳐 쓴다 (Gemini 가 틀렸거나 병철이 더 자세히 해 달라고 할 때). 인용 300자 초과·원문 없는 인용·확인 안 되는 음악은 거절.
    links 의 인용은 '확인 대기'로 들어가고 서버가 원문으로 확인한다. 상태(채택·보관)는 못 바꾼다 — 병철이 화면에서만. 글(초고)은 쓰지 않는다."""
    return _fp(ref_film.save_part, filmpost_id, part, value, authors.current())


@mcp.tool()
def check_quote(
    original: Annotated[str, Field(description="인용의 원문 그대로 (원어 또는 널리 쓰이는 영어 번역본 문장)")],
    title: Annotated[str, Field(description="책·작품 이름 (원제를 괄호로 함께 주면 좋음)")],
    author: Annotated[str, Field(description="저자 (영어 이름을 괄호로 함께)")],
) -> dict:
    """인용이 실제로 그 작품에 있는지 확인 (카드뉴스 자료 규칙 '인용과 저작권'): 위키문헌·구텐베르크 전문 → 웹 검색으로 찾은 글 본문에서 원문 조각을 찾는다.
    links 인용을 save_filmpost_part 로 넣기 전에 써 본다. 여기선 빠른 확인(웹 검색 한 번·글 3편) — found=False 여도 save_filmpost_part 로 넣으면
    서버가 구텐베르크 전문까지 다시 확인한다(check 대기 → 확인됨/못 찾음). 원문 앞부분을 정확히 줄수록 잘 찾는다."""
    log: list = []
    v = ref_film.verify_quote(original, title, author, log, quick=True)
    return {"found": bool(v), **(v or {}), "log": log}


@mcp.tool()
def render_cardnews(
    filmpost_id: Annotated[int, Field(description="카드뉴스 자료 번호 (완성된 자료)")],
) -> dict:
    """병철이 화면 '카드뉴스 만들기'에서 쓰고 저장한 카드를 인스타그램 카드 그림(1080×1350 PNG)으로 다시 그린다 — 표지·글·인용(확인된 인용 + 표지)·음악(앨범)·마무리 틀.
    글을 쓰지는 않는다(병철이 씀). 아직 저장한 카드가 없으면 자료로 만든 뼈대 중 글이 있는 카드만 그린다.
    결과는 노트북 data\\cards\\<id>\\ (card_01.png…, caption.txt, cards.zip). 음악은 인스타 앱에서 붙임(안내가 music 에)."""
    from app.modules.reference import cardnews
    try:
        r = cardnews.render(filmpost_id)
    except (cardnews.CardError, ref_film.FilmError) as e:
        raise ToolError(str(e)) from None
    return {"files": r["files"], "caption": r["caption"], "music": r["music"], "dir": f"data\\cards\\{filmpost_id}"}


@mcp.tool()
def more_filmpost_videos(
    filmpost_id: Annotated[int, Field(description="카드뉴스 자료 번호")],
) -> dict:
    """카드뉴스 자료에 유튜브 영상을 더 찾아 붙인다 (병철 2026-10-15 '더욱 풍부한 리뷰·해석 영상, 게시물 구조 흐름에 도움이 될 영상'):
    해석(장면·상징·결말) · 비하인드(만든 이의 말) · 흐름(이야기를 여는 법·순서·맺는 법 — 게시물·릴스 흐름의 틀) 으로 나눠 찾고,
    줄거리 몰아보기·리액션·쇼츠는 뺌. 있는 영상·채널은 건너뛰고 유튜브 요약 대기열로. 요약이 끝나면 redo_filmpost(step='줄글')."""
    return _fp(ref_film.more_videos, filmpost_id)


@mcp.tool()
def redo_filmpost(
    filmpost_id: Annotated[int, Field(description="카드뉴스 자료 번호")],
    step: Annotated[Literal["조사", "엮기", "음악·이미지", "줄글"], Field(description="이 단계부터 다시 (뒤 단계는 차례로 이어짐). 줄글 = 모은 자료로 참고 글만 다시")],
) -> dict:
    """카드뉴스 자료를 한 단계부터 다시 진행시킨다 (서버가 뒤에서). 조사·엮기부터 다시 하면 그 뒤 칸(설명·생각할 거리·엮은 작품·음악·그림)은 새로 쓰인다 —
    save_filmpost_part 로 고친 칸을 살리려면 '음악·이미지'(음악 확인·가사 링크·그림 다시 찾기)부터. 채택·보관된 자료는 못 건드림."""
    p = _fp(ref_film.get, filmpost_id)
    if p["state"] in ("채택", "보관"):
        raise ToolError(f"#{filmpost_id} 는 '{p['state']}' 상태 — 병철이 화면에서만 바꿉니다")
    ref_film._set(filmpost_id, state="진행 중", step=step, tries=0, error=None, step_at=ref_film._now())
    pinged = ref_film.ping_server()
    return {"id": filmpost_id, "state": "진행 중", "step": step, "server": "알림" if pinged else "꺼져 있음 — 서버 지킴이가 켜면 10분 안에 이어 감"}


@mcp.tool()
def ask_filmpost(
    filmpost_id: Annotated[int, Field(description="카드뉴스 자료 번호")],
    question: Annotated[str, Field(description="이 자료에 대해 더 알고 싶은 것 (병철의 말 그대로)")],
) -> dict:
    """카드뉴스 자료 옆 대화창에 '더 알고 싶은 것'을 넣는다 — 웹 서버의 Gemini 가 자료 전체를 읽고 구글 검색으로 줄글 답을 단다(화면에서 보임).
    Claude 가 직접 답하려면 answer_filmpost 를 쓴다."""
    return _fp(ref_film.chat_ask, filmpost_id, question, False)


@mcp.tool()
def answer_filmpost(
    filmpost_id: Annotated[int, Field(description="카드뉴스 자료 번호")],
    chat_id: Annotated[int, Field(description="대화창 질문 번호 (get_filmpost 의 chat[].id)")],
    answer: Annotated[str, Field(description="답 — 기본은 줄글(문단만), 자료와 이어지게 자세히. 가사는 옮기지 않음")],
) -> dict:
    """카드뉴스 자료 대화창의 질문에 Claude 가 직접 답을 남긴다 (Gemini 답이 실패했거나 병철이 Claude 답을 원할 때)."""
    return _fp(ref_film.chat_answer_by, filmpost_id, chat_id, answer, authors.current())


@mcp.tool()
def make_reel(
    filmpost_id: Annotated[int, Field(description="카드뉴스 자료 번호")],
    video_id: Annotated[str, Field(description="유튜브 영상 id 또는 주소 (자료의 예고편·곡 영상)")],
    start: Annotated[str, Field(description="시작 (1:23 또는 83)")],
    end: Annotated[str, Field(description="끝 (최대 60초 길이)")],
    top_head: Annotated[Optional[str], Field(description="상단 머리글")] = None,
    bot_body: Annotated[Optional[str], Field(description="하단 본문")] = None,
    mute: Annotated[bool, Field(description="소리 끄기 (기본은 원본 소리를 넣음, 인스타 앱에서 음악을 붙일 때만 True)")] = False,
    wait: Annotated[bool, Field(description="다 만들 때까지 기다림 (최대 3분)")] = True,
) -> dict:
    """릴스·게시물 영상 하나를 만든다 (병철이 화면 '릴스 영상 만들기'에서 하는 것과 같음): 유튜브 구간만 고화질로 받아 4:5 1080×1350 영상(가운데를 4:5 로 자름) + 글 + 출처 줄.
    결과는 노트북 data\\reels\\<자료 번호>\\reel_<번호>.mp4. 예고편은 배급사 저작물 — 게시 전 사용 범위는 병철이 확인."""
    import time as _t
    from app.modules.reference import reels
    try:
        opts = {"mute": mute, "fade": True, "credit": True, "band": True}
        if top_head:
            opts["top_head"] = top_head
        if bot_body:
            opts["bot_body"] = bot_body
        r = reels.make(filmpost_id, video_id, start, end, opts)
        if wait:
            for _ in range(90):
                _t.sleep(2)
                r = reels.get(r["id"])
                if r["state"] in ("완료", "실패"):
                    break
    except (reels.ReelError, ref_film.FilmError) as e:
        raise ToolError(str(e)) from None
    return {k: r.get(k) for k in ("id", "state", "file", "error", "start_s", "end_s", "title")}


@mcp.tool()
def reel_hints(
    filmpost_id: Annotated[int, Field(description="카드뉴스 자료 번호")],
    video_id: Annotated[str, Field(description="유튜브 영상 id (자료의 예고편·곡 영상)")],
) -> dict:
    """Gemini 가 예고편·곡 영상을 직접 보고 릴스로 쓸 대표 구간(5~15초) 4개를 고른다 (1~2분 기다림). 화면 '대표 장면 찾기'와 같음."""
    import time as _t
    from app.modules.reference import reels
    try:
        reels.suggest(filmpost_id, reels._vid(video_id))
        for _ in range(80):
            _t.sleep(2)
            h = reels.hints(filmpost_id, reels._vid(video_id))
            if h["state"] in ("완료", "실패"):
                return h
    except (reels.ReelError, ref_film.FilmError) as e:
        raise ToolError(str(e)) from None
    return reels.hints(filmpost_id, reels._vid(video_id))


@mcp.tool()
def musing_style(
    query: Annotated[Optional[str], Field(description="(선택) 이 말과 닮은 단상을 견본으로 몇 편 함께 돌려줌")] = None,
) -> dict:
    """병철이 따로 쓴 단상에서 배운 문체 (v29.5, 읽기만): rules(켜진·꺼진 규칙과 예문), summary(문체 큰 그림), numbers(버릇 숫자 평균),
    phrases(자주 쓰는 두 어절), endings(끝맺음 비율), n(단상 수). query 를 주면 samples(닮은 단상 원문 몇 편).
    병철 대신 글을 쓸 때 이것을 따른다. 단상은 병철의 글 — 대신 쓰거나 저장하지 않는다(그런 도구는 없음)."""
    pf = ref_musings.profile()
    last = ref_musings.last_learn()
    out = {"n": pf["n"], "summary": (last or {}).get("summary"), "rules": ref_musings.rules(), "numbers": pf["numbers"],
           "phrases": pf["phrases"], "endings": pf["endings"], "length": pf["length"]}
    if query:
        out["samples"] = ref_musings.samples(query, k=3, max_chars=4000)
    return out


@mcp.tool()
def style_diff(
    version_id: Annotated[Optional[int], Field(description="정리할 병철 판 id (draft_plan 의 reviews)")] = None,
    piece_id: Annotated[Optional[int], Field(description="version_id 가 없으면 이 글의 가장 최근 병철 판")] = None,
) -> dict:
    """병철 판과 바로 앞 Claude 판 비교: changes(문장마다 고침·지움·보탬, 고친 문장은 낱말 단위), substitutions(바뀐 말),
    shifts(뚜렷하게 늘리거나 줄인 버릇), 메모, 지금 장부의 규칙. 이것을 읽고 add_style_rule / reinforce_style_rule 로 장부에 적는다."""
    return _ref(ref_drafts.style_diff, piece_id, version_id)


@mcp.tool()
def add_style_rule(
    category: Annotated[str, Field(description="어휘 · 문장 길이 · 끝맺음 · 접속·흐름 · 구성 · 도입·마무리 · 태도·목소리 · 인용·예시 · 형식 · 기타")],
    rule: Annotated[str, Field(min_length=8, description="다음 초고에 바로 쓸 수 있는 규칙 한 문장 (예: \"'~것이다'로 맺지 않고 바로 '~다'로 끝낸다\")")],
    source: Annotated[Literal["고친 글", "메모"], Field(description="어디서 배웠나")],
    form: Annotated[Optional[PieceForm], Field(description="한 형태에만 해당하면 (비우면 공통)")] = None,
    examples: Annotated[Optional[list[StyleExample]], Field(description="근거가 된 고침 1~3개 (Claude 문장 → 병철 문장)")] = None,
) -> dict:
    """문체 장부에 새 규칙. 한 번의 고침에서 우연히 보인 것보다, 여러 곳에서 되풀이된 버릇·메모로 분명히 적힌 바람을 적는다.
    이미 비슷한 규칙이 있으면 reinforce_style_rule 로 근거만 보탠다."""
    return _ref(ref_drafts.add_rule, category, rule, authors.current(), form, [e.model_dump() for e in examples or []], source)


@mcp.tool()
def reinforce_style_rule(
    rule_id: Annotated[int, Field(description="규칙 id")],
    before: Annotated[Optional[str], Field(description="Claude 문장")] = None,
    after: Annotated[Optional[str], Field(description="병철이 고친 문장")] = None,
    piece_id: Annotated[Optional[int], Field(description="글 id")] = None,
) -> dict:
    """같은 버릇을 또 봤을 때: 근거 수 +1, 예시 보탬."""
    return _ref(ref_drafts.reinforce_rule, rule_id, before, after, piece_id)


@mcp.tool()
def mark_style_reviewed(
    version_id: Annotated[int, Field(description="정리한 병철 판 id")],
    summary: Annotated[str, Field(description="이번 고침에서 배운 것 1~3문장 (예: 문장을 절반으로 자르고 1인칭을 씀)")],
) -> dict:
    """병철 판 하나를 장부로 정리했다고 표시 (다음 draft_plan 의 reviews 에서 빠진다)."""
    return _ref(ref_drafts.mark_reviewed, version_id, summary)


# ---------------------------------------------------------------- 금융 (6단계)
# 관계 채택·기각과 혁신 가중치 변경은 병철만 화면에서 한다. 여기에는 만들지 않는다.

def _fin(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except (fin_collect.FinanceError, memory.NoteRuleError) as e:
        raise ToolError(str(e)) from None
    except Exception as e:  # 예상 못 한 오류도 무엇인지 보이게
        raise ToolError(f"{type(e).__name__}: {e}") from None


@mcp.tool()
def finance_status() -> dict:
    """금융 자료가 언제 마지막으로 받아졌는지, 지표·기업·분기·관계 후보가 몇 개인지."""
    return fin.status()


@mcp.tool()
def refresh_finance(
    part: Annotated[Literal["all", "macro", "prices", "companies", "consensus", "indices", "candles"], Field(description="all=전부, macro=FRED 거시, prices=섹터 ETF 가격, companies=SEC 분기 실적, consensus=Alpha Vantage 앞으로의 추정치(하루 예산 안에서), indices=미국 주요 지수 종가 + 지수 캔들 + 계좌, candles=지수 캔들(ETF 일봉)만")] = "all",
) -> dict:
    """공개 데이터(FRED·Stooq·SEC)에서 지금 새로 받는다. 서버가 하루 한 번 알아서 받으므로 급할 때만. 1~2분 걸릴 수 있다."""
    return _fin(fin_scheduler.run, part)


@mcp.tool()
def us_index_quotes() -> dict:
    """미국 주요 지수(나스닥 종합·S&P 500·다우·러셀 2000[IWM 으로 대신])의 최근 종가, 전일 대비 %, 1개월 대비 %, 연초 대비 %."""
    r = fin.index_quotes()
    for i in r["indices"]:
        i.pop("spark", None)
    return r


@mcp.tool()
def price_candles(
    symbol: Annotated[str, Field(description="미국 티커(예: SPY, PLTR) 또는 국내 6자리 코드(예: 005930). 지수 캔들은 ONEQ·SPY·DIA·IWM 으로 대신")],
    tf: Annotated[Literal["d", "w", "m"], Field(description="d=일봉, w=주봉, m=월봉")] = "d",
    n: Annotated[int, Field(ge=5, le=400, description="최근 몇 봉")] = 30,
) -> dict:
    """한 종목의 최근 캔들(시가·고가·저가·종가)과 종가 이동평균 5·10·20·60·120·200 (토스증권 수정주가). 읽기만."""
    r = _fin(fin_pf.candles, symbol, tf, n)
    for b in r["bars"]:
        b.pop("end", None)
    return r


@mcp.tool()
def price_correlation(
    symbols: Annotated[list[str], Field(min_length=2, max_length=20, description="종목 2~20개 (미국 티커 또는 국내 6자리 코드)")],
    period: Annotated[Literal["3m", "6m", "1y", "3y"], Field(description="기간")] = "1y",
    cap: Annotated[float, Field(ge=0.05, le=1.0, description="최소 분산 비중을 구할 때 한 종목 최대 비중 (1 = 제한 없음)")] = 1.0,
    adjust: Annotated[Literal["raw", "excess", "beta"], Field(description="raw=원래 수익률, excess=지수 수익률을 뺀 것, beta=베타 보정 잔차(지수와 함께 움직이는 몫을 정확히 뺌)")] = "raw",
    bench: Annotated[str, Field(description="뺄 지수: auto(종목들이 함께 든 지수 — 나스닥 100 QQQ / S&P 500 SPY / 국내 069500) 또는 ETF 티커(XLK·SOXX 등)")] = "auto",
) -> dict:
    """종목 간 일간 수익률 상관계수 행렬, 연 변동성, 같은 비중·최소 분산(계산) 포트폴리오의 변동성·위험 기여도.
    adjust 가 지수 기준이면 matrix 는 공유 지수를 뺀 상관, matrix_raw 는 원래 상관, beta·r2(%)·idio_vol(고유 변동성 %) 도 함께.
    sets 의 비중마다 tolerance(v26) = 같은 기간 S&P 500(SPY)과 견준 감당 가능한 변동성 판정: verdict 안(연 변동성·최대 낙폭 모두 S&P 500 이하)
    / 경계(1.2배 이하) / 초과, vol·mdd·cvar·sharpe·calmar·vol_ratio·mdd_ratio, verdict_text 한 줄.
    과거 자료 계산일 뿐 사라·팔라는 판단이 아니다 — 답할 때도 추천으로 쓰지 말 것. 병철의 계좌 비중은 여기서 돌려주지 않는다."""
    r = _fin(fin_pf.correlation, symbols, period, None, cap, adjust, bench)
    r["sets"].pop("account", None)   # 계좌 정보는 MCP 로 내보내지 않음 (다른 회사 모델도 이 도구를 씀)
    return r


@mcp.tool()
def market_indicators(
    group: Annotated[Optional[Literal["지수", "원자재", "환율", "금리"]], Field(description="묶음 (비우면 전부)")] = None,
) -> dict:
    """시장 지표(코스피·코스닥·미국 지수·금·원유·구리·원/달러·달러 지수·미국채 3개월~30년·장단기 금리차·국고채)의 최근 값과 전일 대비.
    출처가 지표마다 다르다 — source.kind: toss_ind(토스 진짜 지표) / etf(따라가는 ETF 로 대신, 값의 크기가 지표와 다름) / fred(FRED 일별 값).
    답할 때 etf 는 '○○ ETF 기준'이라고 밝힐 것. 자세한 봉은 price_candles 대신 이 id 로 화면에서."""
    r = fin_mk.overview(5)
    r["items"] = [{k: v for k, v in it.items() if k != "bars"} for it in r["items"] if not group or it["group"] == group]
    return r


@mcp.tool()
def list_finance_series(kind: Annotated[Optional[Literal["macro", "price"]], Field(description="macro=거시, price=섹터 ETF")] = None) -> list[dict]:
    """받아 둔 시계열 목록 (id, 이름, 기간)."""
    return fin.list_series(kind)


@mcp.tool()
def macro_lead_lag(
    a: Annotated[str, Field(description="지표 A id (예: PPIACO)")],
    b: Annotated[str, Field(description="지표 B id (예: CPIAUCSL)")],
    mode: Annotated[Literal["auto", "yoy", "diff", "mom", "level"], Field(description="A 의 변환. yoy(전년 같은 달 대비 %) 기본, auto=지표에 맞게(금리 등 % 지표는 원래 값)")] = "yoy",
    since: Annotated[Optional[str], Field(description="이 날짜 이후만 (YYYY-MM-01)")] = None,
    mode_b: Annotated[Optional[Literal["auto", "yoy", "diff", "mom", "level"]], Field(description="B 의 변환 (없으면 mode 와 같게)")] = None,
) -> dict:
    """두 거시 지표의 선행·후행 (보수적): 단위근 검정, 교차상관 ±12개월을 네 관문으로 판정 —
    ① 자기상관 보정(유효 표본 수 + 본페로니) ② 버릇 걷어낸 뒤(사전 백색화) ③ 앞·뒤 기간 안정성 ④ |r|≥0.3.
    xcorr.best.verdict = 뚜렷함(모두 통과) / 약함(참고만) / 우연일 수 있음. 그랜저는 두 지표가 정상일 때만, p<0.01. 차트용 값은 뺀다."""
    rep = _fin(fin.macro_pair, a, b, mode, 12, since, mode_b)
    rep.pop("chart", None)
    rep["xcorr"]["lags"] = [x for x in rep["xcorr"]["lags"] if x["significant"]]  # 관문 ①을 넘은 시차만
    return rep


@mcp.tool()
def macro_lead_lag_table(mode: Annotated[Literal["auto", "yoy", "diff", "mom", "level"], Field(description="변환 (auto=지표마다 알맞게)")] = "yoy") -> list[dict]:
    """모든 거시 지표 쌍에서 '누가 몇 개월 먼저 움직이나' 표. 판정(뚜렷함 → 약함 → 우연일 수 있음) 순."""
    return _fin(fin.macro_matrix, mode)


@mcp.tool()
def company_quarters(
    ticker: Annotated[str, Field(description="미국 공시 기업 티커 (예: NVDA)")],
    n: Annotated[int, Field(ge=4, le=20, description="최근 몇 분기")] = 8,
) -> dict:
    """분기 실적 궤적: 매출·매출총이익·영업이익·순이익·연구개발비·설비투자·재고·영업현금흐름, 이익률, FCF, 가이던스 대비 차이.
    회사가 합계를 따로 적지 않아 비는 칸은 구성 항목으로 메운다(v26): 매출총이익 = 매출 − 매출원가(cogs), 판관비 = 판매·마케팅비(sell) +
    일반관리비(gna), 감가상각 = 유형자산 감가상각(dep) + 무형자산 상각(amort), 연구개발비 = Alpha Vantage 값(분기의 av 에 표시).
    분기마다 derived = 계산한 지표, notes = 메운 방법(정의가 다르다는 뜻 — 답할 때 밝힐 것), blanks = 그래도 비어 있는 지표."""
    return _fin(fin.company_quarters, ticker, n)


@mcp.tool()
def company_reports(
    ticker: Annotated[str, Field(description="미국 공시 기업 티커 (예: NVDA)")],
    n: Annotated[int, Field(ge=4, le=40, description="최근 몇 번의 발표")] = 8,
) -> dict:
    """실적 발표 표 (회계연도·분기 기준): 실적발표일·장전/장후, 발표 수치(SEC 원본: 매출·영업이익·순이익·희석 EPS),
    검증 결과(두 출처 일치/정의 차이/확인 필요/대조 전) + 앞으로의 컨센서스(다음 분기·이번/다음 회계연도 EPS·매출 추정,
    범위·애널리스트 수·30일 변화)와 다음 발표 예정일. 지난 분기 컨센서스·서프라이즈는 두지 않는다."""
    return _fin(fin.company_reports, ticker, n)


@mcp.tool()
def verify_company(ticker: Annotated[str, Field(description="티커")]) -> dict:
    """한 회사를 지금 다시 받아 대조한다: SEC(발표 수치·발표일) + Alpha Vantage(추정치·대조용 재무제표, 예산 안에서 최대 3번). 1분 안팎."""
    return _fin(fin_collect.verify_company, ticker)


@mcp.tool()
def add_finance_company(
    ticker: Annotated[str, Field(description="미국 공시 기업 티커")],
    sector: Annotated[Optional[str], Field(description="섹터 ETF 코드 (XLK 등)")] = None,
) -> dict:
    """관심 기업을 추가하고 SEC 에서 분기 실적을 바로 받는다 (외국 20-F 기업은 안 됨)."""
    return _fin(fin_collect.refresh_company, ticker, None, None, sector)


@mcp.tool()
def add_guidance(
    ticker: Annotated[str, Field(description="티커")],
    text: Annotated[str, Field(description="회사가 한 말 원문 (실적 발표문·콜에서)")],
    period_label: Annotated[Optional[str], Field(description="예: FY26 Q3")] = None,
    period_end: Annotated[Optional[str], Field(description="가이던스가 가리키는 분기 마지막 날 YYYY-MM-DD")] = None,
    metric: Annotated[Optional[Literal["revenue", "gross_profit", "op_income", "net_income", "capex", "rnd", "ocf", "inventory"]], Field(description="숫자로 비교할 지표")] = None,
    low: Annotated[Optional[float], Field(description="범위 아래 (달러, 원 단위 그대로: 65억 달러 = 6500000000)")] = None,
    high: Annotated[Optional[float], Field(description="범위 위")] = None,
) -> dict:
    """회사 가이던스를 저장한다. 실적이 나오면 화면에 '상회/범위 안/하회'가 붙는다. 출처는 text 에 함께 적는다."""
    return _fin(fin.add_guidance, ticker, text, period_label, period_end, metric, low, high)


@mcp.tool()
def sector_strength(months: Annotated[int, Field(ge=1, le=24, description="몇 개월 수익률로 비교")] = 6) -> dict:
    """섹터 ETF 의 SPY 대비 초과수익(%p) × 혁신 강도(관심 기업 연구개발비·설비투자 대리지표)."""
    return _fin(fin.sector_strength, months)


@mcp.tool()
def add_edge_candidate(
    src: Annotated[str, Field(description="공급·투자면 파는 쪽·돈 내는 쪽 티커 (예: MU). 경쟁·파트너·합작이면 아무 쪽이나")],
    dst: Annotated[str, Field(description="공급·투자면 사는 쪽·받는 쪽 티커 (예: NVDA)")],
    kind: Annotated[Literal["공급", "경쟁", "파트너", "합작", "투자"], Field(
        description="공급 = src 가 dst 에 item 을 판다 (MU→NVDA 'HBM 메모리', NVDA→META 'GPU'). 투자 = src 가 dst 주식을 산다. "
                    "경쟁·파트너·합작은 방향 없음. 같은 두 회사가 공급이면서 경쟁일 수 있다 — 각각 올린다")],
    item: Annotated[str, Field(description="무엇을: 공급 제품·서비스 / 경쟁 분야 / 제휴 내용 / 투자 규모. 예: 'HBM4 메모리 (Vera Rubin용)', "
                                           "'AI 가속기 — 메타 자체 칩 MTIA', '인텔 보통주 50억 달러'")],
    why: Annotated[str, Field(min_length=10, description="왜 이 관계인가 — 쉬운 말 한두 문장. 경쟁이면 무엇을 두고 어떻게 부딪히는지, "
                                                          "제휴면 서로 무엇을 얻는지, 공급이면 왜 그 회사에서 사는지(대체가 쉬운지)")],
    confidence: Annotated[Literal["공시", "추정"], Field(description="공시=공시 문서에 적혀 있음(링크 필수), 추정=기사·통화·정황")],
    source_url: Annotated[Optional[str], Field(description="근거 문서 주소")] = None,
    section: Annotated[Optional[str], Field(description="어느 부분 (예: 10-K Item 1 경쟁, 2026-02 실적 발표 통화)")] = None,
    as_of: Annotated[Optional[str], Field(description="기준 시점 (예: FY2025 10-K, 2026-02)")] = None,
    note: Annotated[Optional[str], Field(description="한두 줄: 문서에 무엇이 적혀 있었나 (보도면 '보도'라고)")] = None,
    src_name: Annotated[Optional[str], Field(description="src 의 한국어 이름 (처음 나오는 회사일 때, 예: 'SK하이닉스')")] = None,
    dst_name: Annotated[Optional[str], Field(description="dst 의 한국어 이름")] = None,
) -> dict:
    """기업 관계를 '후보'로 올린다. 채택·기각은 병철이 화면에서 근거와 함께 한다.
    두 회사 모두 관계도 범위(S&P 500·나스닥 100) 안이어야 한다 — 범위 밖(TSMC·삼성전자 등)은 거절된다.
    예외: 한쪽이 심층 분석 중인 회사(list_dossiers)면 상대가 범위 밖이어도 받는다 (TSMC→NVDA 공급 등).
    가장 강한 근거는 10-K 의 고객 집중도(매출 10% 이상 고객)·공급사·경쟁 문단이다. 같은 관계가 있으면 update_edge_candidate 로 보탠다."""
    e = _fin(fin.add_edge_candidate, src, dst, kind, confidence, authors.current(), source_url, section, as_of, note, item,
             src_name, dst_name, why)
    return {"id": e["id"], "sentence": e["sentence"], "confidence": e["confidence"], "status": e["status"]}


@mcp.tool()
def update_edge_candidate(
    edge_id: Annotated[int, Field(description="관계 id")],
    item: Annotated[Optional[str], Field(description="무엇을 (더 구체적으로)")] = None,
    why: Annotated[Optional[str], Field(description="왜 이 관계인가 (쉬운 말 한두 문장)")] = None,
    note: Annotated[Optional[str], Field(description="메모: 근거 문서에 무엇이 적혀 있었나 (통째로 바뀜)")] = None,
    source_url: Annotated[Optional[str], Field(description="근거 문서 주소")] = None,
    section: Annotated[Optional[str], Field(description="어느 부분")] = None,
    as_of: Annotated[Optional[str], Field(description="기준 시점")] = None,
    confidence: Annotated[Optional[Literal["공시", "추정"]], Field(description="신뢰도 (공시면 링크 필수)")] = None,
) -> dict:
    """관계의 설명만 고친다. '후보'는 모든 설명을, 이미 채택·기각된 관계는 비어 있는 item·why 만 채울 수 있다.
    두 회사·종류·상태(채택/기각)는 못 바꾼다 — 틀렸으면 새 후보를 올리고 note 에 적는다."""
    e = _fin(fin.update_edge_candidate, edge_id, authors.current(), item=item, why=why, note=note, source_url=source_url,
             section=section, as_of=as_of, confidence=confidence)
    return {"id": e["id"], "sentence": e["sentence"], "confidence": e["confidence"], "why": e.get("why"), "note": e["note"]}


@mcp.tool()
def set_pair_summary(
    a: Annotated[str, Field(description="회사 A 티커")],
    b: Annotated[str, Field(description="회사 B 티커")],
    summary: Annotated[str, Field(min_length=20, description="두 회사가 어떻게 얽혀 있는지 2~4문장, 쉬운 말. 예: '메타는 엔비디아 GPU 를 "
                                                             "가장 많이 사는 회사 가운데 하나지만, 브로드컴과 만든 자체 칩 MTIA 로 추천·광고 계산을 "
                                                             "옮기며 의존을 줄이고 있다. 그래서 지금은 고객, 길게 보면 경쟁자다.'")],
) -> dict:
    """두 회사 관계 전체 그림(공급·경쟁·제휴가 겹치는 모습)을 한 문단으로 저장한다. 화면의 관계 선을 누르면 맨 위에 나온다."""
    return _fin(fin.set_pair_summary, a, b, summary, authors.current())


@mcp.tool()
def company_relations(ticker: Annotated[str, Field(description="티커 (예: NVDA)")]) -> dict:
    """한 회사에서 본 관계 한눈에: 상대 회사마다 역할(고객·공급사·경쟁사·제휴·투자)과 관계 문장.
    예: 엔비디아에서 본 메타 = 고객이면서 경쟁사."""
    r = _fin(fin.company_relations, ticker)
    for g in r["counterparts"]:
        g["edges"] = [{"id": e["id"], "sentence": e["sentence"], "why": e.get("why"), "role": e["role"],
                       "confidence": e["confidence"], "status": e["status"], "as_of": e["as_of"]} for e in g["edges"]]
    return r


@mcp.tool()
def add_market_view(
    scope: Annotated[Literal["거시", "섹터", "기업"], Field(description="거시 = 경제 전체, 섹터 = 산업군(ETF 코드), 기업 = 티커")],
    target: Annotated[str, Field(description="거시: 주제(물가·금리·고용·미국 경기·중국·환율 등) / 섹터: XLK 같은 섹터 ETF 코드 / 기업: NVDA 같은 티커")],
    summary: Annotated[str, Field(description="견해 요약 2~5문장, Claude 의 말로 (원문을 옮기지 않는다): 무엇을 전망하고 근거는 무엇인지")],
    house: Annotated[Optional[str], Field(description="기관 (예: IMF, 연준, Goldman Sachs, Morgan Stanley, 삼성증권)")] = None,
    analyst: Annotated[Optional[str], Field(description="애널리스트·이코노미스트 이름")] = None,
    stance: Annotated[Optional[Literal["긍정", "중립", "부정", "혼합"]], Field(description="관점")] = None,
    horizon: Annotated[Optional[str], Field(description="기간 (예: 12개월, 2027년)")] = None,
    key_numbers: Annotated[Optional[str], Field(description="숫자 한 줄 (예: 목표가 $210, 2027 성장률 2.1%)")] = None,
    source: Annotated[Optional[str], Field(description="어디서 봤나 (Bigdata.com, Pinegap, FactSet, 웹 검색, 기사 이름)")] = None,
    url: Annotated[Optional[str], Field(description="근거 주소")] = None,
    as_of: Annotated[Optional[str], Field(description="견해가 나온 날 YYYY-MM-DD")] = None,
    judgment: Annotated[Optional[JudgmentIn], Field(description="판단 한 판 (필수): 이 견해를 왜 골랐고 얼마나 믿을 만한가 — 권고(채택=믿을 만함)·확신·이유 단계")] = None,
) -> dict:
    """거시 이코노미스트·산업 애널리스트·기관의 견해를 요약해 금융 탭에 저장한다 (같은 주소·같은 대상은 한 번만). 한 번에 2~4건만.
    커넥터(Bigdata.com·Pinegap·FactSet·Alpha Vantage 뉴스 등)나 웹 검색으로 읽은 것을 넣는다. 추측으로 만들지 않는다."""
    _check_judgment(judgment)
    v = _fin(fin.add_view, scope, target, summary, authors.current(), house, analyst, stance, horizon, key_numbers, source, url, as_of)
    return {"id": v["id"], "duplicate": v.get("duplicate", False), "judgment": _judge("견해", v["id"], judgment)}


@mcp.tool()
def list_market_views(
    scope: Annotated[Optional[Literal["거시", "섹터", "기업"]], Field(description="범위")] = None,
    target: Annotated[Optional[str], Field(description="대상 (거시 주제·섹터 코드·티커)")] = None,
    limit: Annotated[int, Field(ge=1, le=100)] = 30,
) -> list[dict]:
    """저장된 견해 목록 (최근 것부터). 새로 모으기 전에 이미 있는 것을 확인할 때."""
    return fin.list_views(scope, target, limit)


@mcp.tool()
def edge_research_plan(limit: Annotated[int, Field(ge=1, le=20, description="몇 곳")] = 8) -> dict:
    """기업 관계를 이어서 탐구할 차례. 범위(S&P 500·나스닥 100)를 같은 세부 업종끼리 묶어 — 안 본 관심 기업이 든 업종 →
    안 본 회사가 많은 업종 순, 모두 봤으면 오래전에 본 순. cluster = 이번 업종 묶음과 같은 업종 회사들(peers), coverage = 진행률.
    회사마다 이미 아는 관계, 지난 조사 요약, 검색어 제안, 지켜야 할 규칙(rules)을 준다.
    조사는 Bigdata.com 같은 커넥터(공시·기사), 웹 검색, SEC 공시로 하고 찾은 것은 add_edge_candidate(있으면 update_edge_candidate),
    끝나면 log_edge_research. missing_item = '무엇을'이 빈 관계 (채워야 할 것)."""
    return _fin(fin.edge_research_plan, limit)


@mcp.tool()
def log_edge_research(
    ticker: Annotated[str, Field(description="조사한 회사 티커")],
    summary: Annotated[str, Field(description="무엇을 찾아봤고 무엇이 나왔나 (못 찾은 것도), 2~4문장")],
    found: Annotated[int, Field(ge=0, description="이번에 새로 올린 관계 후보 수")] = 0,
    sources: Annotated[Optional[str], Field(description="본 곳 (커넥터 이름·검색어·문서)")] = None,
) -> dict:
    """관계 탐구 기록을 남긴다 (다음 차례를 정하는 데 쓰임)."""
    return _fin(fin.log_edge_research, ticker, summary, found, sources, authors.current())


@mcp.tool()
def list_edges(
    status: Annotated[Optional[Literal["후보", "채택", "기각"]], Field(description="상태로 거르기")] = None,
    ticker: Annotated[Optional[str], Field(description="이 회사가 낀 관계만")] = None,
    limit: Annotated[int, Field(ge=1, le=500, description="최근 것부터 몇 개")] = 40,
    detail: Annotated[bool, Field(description="True 면 근거·출처·메모까지 전부 (기본은 한 줄 요약만)")] = False,
) -> list[dict]:
    """기업 관계 목록(최근 것부터). sentence = 사람이 읽는 한 줄 (예: '마이크론 → 엔비디아 : HBM 메모리 공급').
    기본은 한 줄 요약만 — 근거(why·note·source_url)가 필요하면 ticker 로 좁혀 detail=True."""
    rows = fin.list_edges(status, ticker)[:limit]
    if detail:
        return rows
    keep = ("id", "src", "dst", "kind", "status", "confidence", "as_of", "sentence")
    return [{k: r.get(k) for k in keep} for r in rows]


# ---- 기업 심층 분석 (v16): 병철이 채팅에서 요청한 회사만. 판(version)마다 9개 칸 + 한눈에 요약

SectionKey = Literal["business", "financials", "industry", "moat", "relations", "management", "analysts", "risks", "valuation", "youtube"]


class DossierSource(BaseModel):
    title: str = Field(description="문서 이름 (예: 'NVIDIA 10-K FY2026 Item 1', 'Morgan Stanley 보고서 요약 — Bigdata.com')")
    url: Optional[str] = Field(default=None, description="주소 (Bigdata.com 이면 결과의 주소 그대로)")
    date: Optional[str] = Field(default=None, description="문서 날짜 YYYY-MM-DD")


@mcp.tool()
def add_dossier(
    ticker: Annotated[str, Field(description="미국 공시 기업 티커 (예: NVDA). SEC 자료가 없으면 바로 받는다")],
    note: Annotated[Optional[str], Field(description="병철이 요청하며 말한 관심사·질문 (예: '해자가 얼마나 단단한가')")] = None,
    peers: Annotated[Optional[list[str]], Field(description="밸류에이션을 견줄 동종 회사 티커 3~6개 (미국 공시 기업)")] = None,
) -> dict:
    """심층 분석 목록에 회사를 올린다. 병철이 채팅에서 직접 요청했을 때만 쓴다 (스스로 고르지 않는다).
    올린 회사는 매일 SEC 로 새로 받고, 새 분기 실적이 들어오면 정기 작업이 새 판을 쓴다."""
    d = _fin(fin_dossier.add_dossier, ticker, note, peers, authors.current())
    return {k: d[k] for k in ("ticker", "name", "status", "note", "peers", "universe", "latest_report")} | {"versions": len(d["versions"])}


@mcp.tool()
def set_dossier(
    ticker: Annotated[str, Field(description="티커")],
    peers: Annotated[Optional[list[str]], Field(description="동종 회사 목록 (통째로 바뀜)")] = None,
    status: Annotated[Optional[Literal["분석 중", "멈춤"]], Field(description="병철이 채팅에서 멈추라고/다시 하라고 했을 때만")] = None,
) -> dict:
    """심층 분석 회사의 동종 회사 목록이나 상태(분석 중·멈춤)를 바꾼다. 멈춤이면 실적 뒤 자동 갱신을 하지 않는다."""
    d = _fin(fin_dossier.set_dossier, ticker, status, peers)
    return {k: d[k] for k in ("ticker", "status", "peers")}


@mcp.tool()
def list_dossiers() -> list[dict]:
    """심층 분석 목록: 회사마다 상태·판 수·마지막 판 기준 분기·요약 앞부분."""
    return fin_dossier.list_dossiers()


@mcp.tool()
def dossier_plan() -> dict:
    """실적 뒤 자동 갱신 차례. due = 지금 써야 하는 회사(작성 중인 판 마저 쓰기 / 아직 판 없음 / 새 분기 실적이 들어옴 / 120일 넘음)와
    trigger(요청·실적·다시·영상 — 영상 = 지난 판 뒤 이 회사 유튜브 영상이 새로 요약됨, youtube 칸만), waiting = 다음 실적 발표를 기다리는 회사. sections·rules = 칸마다 무엇을 쓰나·지켜야 할 규칙."""
    return _fin(fin_dossier.plan)


@mcp.tool()
def dossier_facts(ticker: Annotated[str, Field(description="티커")]) -> dict:
    """쓰기 전에 읽는 숫자와 자료 한 묶음: financials(분기 흐름·TTM·회계연도·signals), valuation(PER·선행 PER·PSR·EV/EBITDA·
    FCF 수익률, 과거 범위, 동종 회사), estimates(컨센서스), next_announce, relations(관계도), market_views(저장된 견해),
    previous(지난 판의 칸), sections(칸마다 무엇을 쓰나), rules, youtube_videos(v41 이 회사가 나온 유튜브 영상의 요약·주장·금융 렌즈 — youtube 칸 자료), youtube_charts. 숫자는 여기 값을 쓰고, 그 밖의 숫자는 출처를 단다.
    financials.notes = 계산·다른 출처로 메운 지표의 정의(재무 칸에 밝힐 것), financials.blanks = 비어 있는 지표(원문에서 찾아 채울 것).
    주가·동종 회사 자료를 받느라 몇십 초 걸릴 수 있다."""
    r = _fin(fin_dossier.facts, ticker)
    try:   # v35: 이 회사·같은 섹터의 유튜브 장표 (영상의 주장 — 출처와 함께, 사실 확인은 따로)
        from app.modules.youtube import charts as yt_ch
        ch = yt_ch.for_dossier(ticker, 12)
        r["youtube_charts"] = {"sector": ch["sector"], "direct": [yt_ch.brief(x) for x in ch["direct"]],
                               "sector_charts": [yt_ch.brief(x) for x in ch["sector_charts"]],
                               "rule": "유튜브 장표는 영상 속 주장이다 — 쓸 때는 채널·날짜·시각 링크를 출처로 달고, 숫자는 공시·원자료로 확인한 뒤에"}
    except Exception as e:   # noqa: BLE001
        r["youtube_charts"] = {"error": str(e)}
    return r


@mcp.tool()
def start_dossier_version(
    ticker: Annotated[str, Field(description="티커")],
    trigger: Annotated[Literal["요청", "실적", "다시", "영상"], Field(description="요청 = 병철이 처음 요청 / 실적 = 새 분기 실적 뒤 갱신 / 다시 = 병철이 처음부터 다시 요청 / "
                                                                    "영상 = 이 회사가 나온 유튜브 영상이 새로 요약됨(v41 — youtube 칸만 새로 쓰면 됨)")] = "요청",
) -> dict:
    """새 판을 시작한다 (숫자 스냅숏 저장, 지난 판의 칸은 '가져옴'으로 복사). 작성 중인 판이 있으면 그것을 이어 쓴다(resumed, have)."""
    return _fin(fin_dossier.start_version, ticker, trigger, authors.current())


@mcp.tool()
def save_dossier_section(
    ticker: Annotated[str, Field(description="티커")],
    key: Annotated[SectionKey, Field(description="business=사업 구조·매출 구성, financials=재무제표 흐름, industry=업종 특성, moat=기술적 해자, "
                                                  "relations=다른 기업과의 관계, management=경영진·자본 배분, analysts=애널리스트 보고서, "
                                                  "risks=리스크와 반대 논리, valuation=밸류에이션 숫자·체크포인트, "
                                                  "youtube=유튜브 종합 보고서(v41 — dossier_facts.youtube_videos 를 영상별 나열이 아니라 애널리스트 보고서처럼 하나로 녹임)")],
    body: Annotated[str, Field(min_length=150, description="본문 (마크다운: '### 소제목', '- 목록', '**굵게**', 표는 '| a | b |'). 쉬운 말로, "
                                                           "전문 용어는 처음 한 번 풀어 쓴다. 숫자마다 기준 시점. 원문 복사 금지(인용 300자 이하)")],
    sources: Annotated[Optional[list[DossierSource]], Field(description="이 칸에 쓴 자료 (문서 이름·주소·날짜)")] = None,
    delta: Annotated[Optional[str], Field(description="갱신 판에서: 지난 판과 달라진 점 한두 문장")] = None,
) -> dict:
    """작성 중인 판에 칸 하나를 쓴다 (같은 칸을 다시 쓰면 바뀜). 남은 칸(missing)·가져온 칸(carried)을 돌려준다.
    미루지 않는다: '다음 판에서'·'확인하지 못함' 같은 말이 들어간 본문은 거절된다 — 다른 출처까지 찾아 지금 채우고,
    회사가 공시하지 않는 항목이면 '회사가 공시하지 않음'과 이유를 적는다 (병철 2026-10-12)."""
    return _fin(fin_dossier.save_section, ticker, key, body, [x.model_dump() for x in sources or []], delta)


@mcp.tool()
def finish_dossier_version(
    ticker: Annotated[str, Field(description="티커")],
    summary: Annotated[str, Field(min_length=100, description="한눈에 요약 5~8문장: 이 회사가 무엇으로 돈을 벌고, 지금 숫자가 말하는 것, "
                                                              "해자와 약점, 강세·약세 논리의 핵심, 다음에 볼 것. 사라·팔라 판단은 쓰지 않는다")],
    changes: Annotated[Optional[str], Field(description="두 번째 판부터 필수: 지난 판과 달라진 것 (숫자·견해·관계·리스크)")] = None,
) -> dict:
    """판을 마무리한다. 10칸이 모두 있어야 하고(영상 판은 youtube 칸을 새로), 요청·다시 판은 모든 칸을, 실적 판은 재무·애널리스트·리스크·밸류에이션을 이번에 새로 써야 한다."""
    return _fin(fin_dossier.finish_version, ticker, summary, changes)


@mcp.tool()
def get_dossier(
    ticker: Annotated[str, Field(description="티커")],
    n: Annotated[Optional[int], Field(description="몇 번째 판 (비우면 가장 최근 완성 판)")] = None,
) -> dict:
    """심층 분석 한 회사의 판 목록과 고른 판의 칸 본문·출처 (숫자 스냅숏은 빼고)."""
    d = _fin(fin_dossier.get_dossier, ticker, n)
    v = d.get("version")
    if v:
        v = {k: v[k] for k in ("n", "trigger", "state", "as_of_period", "summary", "changes", "created_at", "finished_at", "missing")} | {
            "sections": {k: {"title": s["title"], "body": s["body"], "delta": s["delta"], "carried": bool(s["carried"]),
                             "sources": s["sources"]} for k, s in v["sections"].items()}}
    return {k: d[k] for k in ("ticker", "name", "status", "note", "peers", "latest_report")} | {
        "versions": [{k: x[k] for k in ("n", "trigger", "state", "as_of_period", "finished_at")} for x in d["versions"]], "version": v}


# ---- 구루의 눈 (v39, 병철 요청 2026-10-25): 심층 분석에 '유명 투자자 기준' 평가를 덧붙인다. 우선 빌 애크먼.

GuruKey = Literal["ackman"]


class GuruCheck(BaseModel):
    key: str = Field(description="원칙 키 (guru_facts.checklist_keys — 애크먼: simple, fcf, moat, roic, extrinsic, balance, management, valuation, catalyst)")
    grade: Literal["○", "△", "✕", "?"] = Field(description="○ 맞음 · △ 일부만 · ✕ 어긋남 · ? 판단할 자료 부족(이유에 무엇을 찾아봤나)")
    why: str = Field(min_length=30, description="그 구루의 기준(말·사례) + 이 회사 숫자(scorecard·심층 분석)를 이어서, 쉬운 말로 2~4문장")


class GuruScenario(BaseModel):
    name: str = Field(description="보수적 · 기본 · 낙관 등")
    basis: Literal["eps_next_fy", "eps_ttm", "fcf_per_share", "fcf_after_sbc_per_share"] = Field(
        default="eps_next_fy", description="기준 주당 값 — scorecard.valuation 의 값을 프로그램이 넣는다 (적자면 FCF 쪽, 둘 다 없으면 base 에 직접)")
    base: Optional[float] = Field(default=None, description="기준 값을 직접 줄 때만 (달러/주, 이유를 why 에)")
    growth: float = Field(description="기준 값이 해마다 커지는 비율 % (자사주로 줄어드는 주식 수 포함)")
    years: int = Field(default=4, ge=1, le=10, description="기준 값에서 몇 년 더 키우나 (애크먼은 보통 3~5년)")
    lead_years: Optional[float] = Field(default=None, ge=0, le=3, description="오늘부터 기준 값의 시점까지 몇 년 — 비우면 eps_next_fy 는 그 회계연도 끝까지(scorecard.valuation.eps_next_fy_lead_years), 나머지는 0. 수익률 기간 = years + lead_years")
    exit_pe: float = Field(description="그때 받을 배수 (PER 또는 주가÷FCF)")
    why: str = Field(min_length=20, description="성장률·배수를 이렇게 잡은 이유 (가이던스·컨센서스·과거 범위·그 구루가 산 배수)")


@mcp.tool()
def guru_plan(guru: Annotated[Optional[GuruKey], Field(description="비우면 모든 구루")] = None) -> dict:
    """구루 평가를 써야 할 곳: 심층 분석 회사마다 가장 최근 완성 판에 그 구루의 평가가 없으면 due (새 판이 나오면 다시 due).
    done = 이미 쓴 평가 한 줄. rules = 지킬 것. dossier_plan 의 guru_due 와 같다."""
    return _fin(fin_gurus.plan, guru)


@mcp.tool()
def guru_facts(
    ticker: Annotated[str, Field(description="티커 (완성된 심층 분석 판이 있어야 함)")],
    guru: Annotated[GuruKey, Field(description="구루")] = "ackman",
) -> dict:
    """구루 평가를 쓰기 전에 읽는 것: guru(원칙·값 매기는 방식·파는 이유·피하는 것·출처), dossier(최근 완성 판의 요약과 사업·해자·업종·경영진·리스크·
    밸류에이션 칸), scorecard(원칙에 대 볼 숫자 — 예측 가능성·현금·자본 수익률·재무 상태·밸류에이션), hurdle_growth(그 구루의 기준 수익률을 내려면
    이익이 해마다 몇 % 커야 하나), previous(지난 평가), rules. 그 뒤 13F·주주 서한·투자자 통화·인터뷰·X 글에서 그 구루가 이 회사에 실제로 한 일을 찾는다."""
    return _fin(fin_gurus.facts, ticker, guru)


@mcp.tool()
def save_guru_review(
    ticker: Annotated[str, Field(description="티커")],
    guru: Annotated[GuruKey, Field(description="구루")],
    headline: Annotated[str, Field(min_length=10, description="한 줄 — 판단이 아니라 대조 결과 (예: '9개 중 ○5 △3 ✕1 — 사업은 맞지만 가격이 기준에 못 미침')")],
    actual: Annotated[str, Field(min_length=60, description="그 구루가 이 회사에 실제로 한 일 (마크다운): 보유·매수·매도(13F 기준 분기, 주식 수·비중), "
                                                            "발언(날짜·자리·요지). 없으면 '보유·발언 없음'과 찾아본 곳")],
    holding: Annotated[Literal["보유 중", "판 적 있음", "보유·발언 없음", "발언만 있음"], Field(description="지금 상태")],
    checklist: Annotated[list[GuruCheck], Field(description="원칙마다 하나씩 모두")],
    scenarios: Annotated[list[GuruScenario], Field(description="그 구루식 값 매기기 2~3개 — 연 수익률은 프로그램이 계산")],
    body: Annotated[str, Field(min_length=600, description="본문 마크다운: 먼저 알아 둘 개념 → 원칙별로 본 이 회사 → 값 매기기(시나리오 읽는 법) → "
                                                           "그 구루라면 더 확인할 것 → 큰 그림(심층 분석 결론과 어디서 같고 다른가). 사라·팔라는 쓰지 않는다")],
    sources: Annotated[Optional[list[DossierSource]], Field(description="쓴 자료 (13F·서한·통화·기사)")] = None,
) -> dict:
    """구루 평가를 저장한다 (회사 × 구루 × 가장 최근 완성 판 — 같은 판에 다시 쓰면 바뀜). 원칙이 하나라도 빠지거나, 시나리오가 2개 미만이거나,
    사라·팔라·미루는 말이 있으면 거절. 금융 탭 ⑧ 심층 분석 화면 '구루의 눈'에 붙는다."""
    return _fin(fin_gurus.save_review, ticker, guru, headline, actual, holding, [c.model_dump() for c in checklist], body,
                [x.model_dump() for x in scenarios], [x.model_dump() for x in sources or []], authors.current())


@mcp.tool()
def get_guru_review(
    ticker: Annotated[str, Field(description="티커")],
    guru: Annotated[GuruKey, Field(description="구루")] = "ackman",
) -> dict:
    """저장된 구루 평가 (가장 최근 판). 없으면 {review: null}."""
    return {"review": _fin(fin_gurus.get_review, ticker, guru)}


# ---- ③ 기업 분석 · 포트폴리오 구성 (v57, 병철 2026-11-25) — app/modules/finance/build.py
BuildStep = Literal["moat", "paradigm", "catalysts", "dividend", "industry", "stakes", "experts"]


@mcp.tool()
def build_plan() -> dict:
    """금융 탭 ③ 기업 분석 · 포트폴리오 구성에서 채울 곳: 종목마다 비어 있는 1단계 관점(missing_steps), 2단계 기대 수익이 있나,
    일주일 넘게 확인하지 않은 글로 된 전제(premises_to_review). rules = 지킬 것."""
    return _fin(fin_build.plan)


@mcp.tool()
def add_build_pick(
    ticker: Annotated[str, Field(description="티커(미국 예 NVDA, 국내 6자리) 또는 기업 이름(한글·영문, 예 '엔비디아', 'Palantir')")],
    note: Annotated[Optional[str], Field(description="왜 관심을 갖게 됐나 한 줄")] = None,
) -> dict:
    """기업 분석 목록에 종목을 더한다(늘 '분석 중'). 이름이면 티커로 바꿔 등록하고, 후보가 여럿이면 오류에 후보를 적어 돌려준다.
    4일 분석 주문은 병철이 화면에서 한다. 매수 결정·보류·뺌은 병철이 화면 버튼으로만 한다 — 이 도구로는 못 바꿈."""
    return _fin(fin_build.add_pick, ticker, note, authors.current())


@mcp.tool()
def build_facts(ticker: Annotated[str, Field(description="티커 (기업 분석 목록에 있어야 함)")]) -> dict:
    """1단계를 쓰기 전에 읽는 것: 배당·재무 숫자(프로그램 계산), ④ 기업 보고서(심층 분석) 칸 요약, 최근 6개월 호재·악재 후보,
    원문 대조로 검증된 사람의 말(리포트 대결 재료), 이미 저장된 관점, 관점마다의 안내(steps.guide)와 data 모양, rules.
    그 뒤 웹·Bigdata.com 에서 기업가(CEO·창업자)와 유명 투자자(13F·주주 서한·인터뷰)의 언행을 찾아 패러다임 시나리오를 세운다."""
    return _fin(fin_build.facts, ticker)


@mcp.tool()
def save_build_step(
    ticker: Annotated[str, Field(description="티커")],
    step: Annotated[BuildStep, Field(description="moat 해자 · paradigm 패러다임 시나리오 · catalysts 장기 호재·악재 · dividend 배당·재무구조 · industry 업황·특성 · stakes 이해관계·지정학 · experts 전문가들의 배수·기대 수익률")],
    summary: Annotated[str, Field(min_length=8, description="한 줄 요약 (판단 아님)")],
    body: Annotated[str, Field(min_length=150, description="본문 마크다운 — 개념 → 근거 → 논리 → 큰 그림. 사라·팔라 금지")],
    data: Annotated[Optional[dict], Field(description="관점마다의 구조: paradigm {scenarios:[{name, prob(합 100), path, means, signposts, "
                                                     "voices:[{who, role, said, did, date, url}]}]} · catalysts {items:[{dir 호재|악재, what, when 1년 안|1~3년|3년 넘게, size 1~3, watch}]} · "
                                                     "moat {kinds, strength 넓음|좁음|없음|?, trend 넓어짐|그대로|좁아짐|?} · industry {cycle 초입|확장|정점|수축|?, growth} · "
                                                     "stakes {actors:[{who, kind, interest, leverage 1~3, dir 유리|불리|양면}], geo:[{risk, region, prob 낮음|중간|높음, impact 1~3, watch}]} · "
                                                     "experts {views:[{who, house, date, method, multiple, target, implied_return, horizon, stance 긍정|중립|부정, url}], consensus:{low, median, high, n, as_of}}")] = None,
    sources: Annotated[Optional[list[DossierSource]], Field(description="쓴 자료")] = None,
) -> dict:
    """1단계 관점 하나를 저장(다시 쓰면 바뀜). 배당·재무 칸은 쓸 때의 숫자 스냅숏이 함께 남는다. 화면 ③ 기업 분석에 바로 보임."""
    return _fin(fin_build.save_step, ticker, step, summary, body, data, [x.model_dump() for x in sources or []], authors.current())


class BuildScenario(BaseModel):
    name: str = Field(description="시나리오 이름 — 패러다임 시나리오 이름과 맞추면 좋음 (예: 비관·기본·낙관)")
    prob: float = Field(description="확률 % (합 100)")
    growth: float = Field(description="기준 값의 연 성장률 %")
    multiple: float = Field(description="기간 끝에 받을 배수 (basis 에 맞는 배수: 선행 PER·PER·P/FCF·PSR)")
    why: str = Field(min_length=20, description="그 성장률·배수를 고른 이유 (어떤 기준 — 과거 범위·동종 회사·PEG·역산 — 에서 왔나)")


@mcp.tool()
def save_build_expect(
    ticker: Annotated[str, Field(description="티커")],
    scenarios: Annotated[list[BuildScenario], Field(description="2~4개")],
    basis: Annotated[Literal["eps_next_fy", "eps_ttm", "fcf_per_share", "sales_per_share"], Field(description="기준 값 (적자면 sales_per_share)")] = "eps_next_fy",
    months: Annotated[Optional[int], Field(description="기간 3·6·9·12·24 개월 (비우면 매수 결정 때 정한 기간, 없으면 12)")] = None,
    index_annual: Annotated[float, Field(description="같은 기간 지수(S&P 500) 연 기대 수익률 % — 계산 근거를 why 에")] = 8,
) -> dict:
    """2단계 합리적 기대 수익을 저장. 계산(그때 주가·기간 수익률·확률 가중 기대·지수 대비 초과·역산 성장률)은 프로그램이 한다.
    먼저 화면이나 build_facts 로 배수 기준을 보고 가정의 이유를 적는다. 병철이 화면에서 고치면 그것이 남는다."""
    return _fin(fin_build.save_expect, ticker, {"basis": basis, "months": months, "index_annual": index_annual,
                                                "scenarios": [x.model_dump() for x in scenarios]}, authors.current())


@mcp.tool()
def add_build_premise(
    kind: Annotated[Literal["투자 근거", "상관"], Field(description="투자 근거 = 종목을 사는 이유 / 상관 = 포트폴리오의 상관 구조")],
    text: Annotated[str, Field(min_length=6, description="전제 한 문장")],
    ticker: Annotated[Optional[str], Field(description="종목 전제면 티커, 포트폴리오 전체면 비움")] = None,
    watch: Annotated[Optional[str], Field(description="무엇을 보면 아는가")] = None,
    metric: Annotated[Optional[Literal["rev_growth", "op_margin", "fcf_margin", "fwd_pe", "pe", "div_yield", "net_debt_ebitda",
                                       "excess_since", "drawdown", "corr_pair", "group_corr"]],
                      Field(description="숫자로 확인할 수 있으면 — 프로그램이 자동으로 잰다")] = None,
    arg: Annotated[Optional[str], Field(description="corr_pair = 상대 티커, group_corr = 개월 수")] = None,
    op: Annotated[Optional[Literal[">=", "<="]], Field(description="전제가 맞으려면 값이 이 이상(>=)/이하(<=)")] = None,
    threshold: Annotated[Optional[float], Field(description="기준 값")] = None,
) -> dict:
    """포트폴리오 2단계 전제를 더한다. 숫자 전제는 곧바로 한 번 재고, 약화(기준 10% 안쪽)·깨짐이면 '비중 조절 검토 신호'가 뜬다."""
    return _fin(fin_build.add_premise, ticker, kind, text, watch, metric, arg, op, threshold, authors.current())


@mcp.tool()
def set_build_premise_status(
    premise_id: Annotated[int, Field(description="전제 id (build_plan 의 premises_to_review)")],
    status: Annotated[Literal["유지", "약화", "깨짐", "?"], Field(description="지금 상태")],
    why: Annotated[str, Field(min_length=5, description="근거 — 날짜·숫자·출처")],
) -> dict:
    """글로 된 전제의 상태를 적는다 (실적·뉴스·발언으로 확인한 뒤). 약화·깨짐이면 화면 맨 위 신호에 뜬다. 비중은 병철이 정한다."""
    return _fin(fin_build.set_status, premise_id, status, why, authors.current())


@mcp.tool()
def build_today() -> dict:
    """기업 4일 분석(주말 포함 이어지는 4일, 하루를 시간 블록으로)에서 오늘 할 블록 — 여러 종목 병렬.
    v57.4: 일정은 병철이 화면에서 [4일 분석 주문]을 누른 종목만 열린다(누른 날 또는 고른 날부터). 주문을 기다리는 종목은
    waiting_order 에만 보이고 열지 않는다. todo = 종목 섞은 오늘·밀린 블록(각각 ticker 붙음), works = 종목별 진행(reserved = 시작일 전).
    한 번 돌 때 종목마다 블록 하나씩, 블록마다 build_block_done 으로 남긴다."""
    return _fin(fin_build.today_work)


@mcp.tool()
def build_block_done(
    ticker: Annotated[str, Field(description="티커")],
    day: Annotated[int, Field(description="1~4일차")],
    block: Annotated[int, Field(description="그날 블록 번호 (0부터, build_today 의 block)")],
    state: Annotated[Literal["진행", "끝", "건너뜀"], Field(description="상태")] = "끝",
    note: Annotated[Optional[str], Field(description="무엇을 확인했고 무엇이 남았나 한두 문장")] = None,
) -> dict:
    """4일 일정의 블록 하나를 끝냄(화면 ③ 기업 분석 '4일 일정'에 바로 보임)."""
    return _fin(fin_build.set_block, ticker, day, block, state, note, authors.current())


@mcp.tool()
def build_make_plan(
    ticker: Annotated[str, Field(description="티커 (기업 분석 목록에 있어야 함)")],
    start: Annotated[Optional[str], Field(description="시작일 YYYY-MM-DD (비우면 오늘 — 주말도 그대로 시작, 이어지는 4일)")] = None,
    overwrite: Annotated[bool, Field(description="이미 있으면 새로 짬")] = False,
) -> dict:
    """한 종목의 4일 분석 일정을 만든다 — 병철이 대화에서 직접 '이 종목 4일 분석 주문해' 라고 했을 때만 쓴다(v57.4)."""
    return _fin(fin_build.make_plan, ticker, start, overwrite)


@mcp.tool()
def build_signals() -> dict:
    """비중 조절 검토 신호 목록 (v61): 강·약 = 투자 근거 전제 깨짐·약화, 상관 = 전제한 상관(매수 결정 때 1년 베타 보정, 짝마다) vs 최근 3개월
    (차이 0.15 이상이고 표본 오차의 2배 넘으면), 확인 = 글로 된 전제에 적힌 날짜가 지났는데 상태를 안 적음, 참고 = 시장 동조화(종목 관계는 그대로).
    upcoming = 14일 안에 확인 날짜가 오는 전제. 신호는 검토 알림일 뿐 — 비중은 병철이 정한다."""
    return _fin(fin_build.signals)


@mcp.tool()
def build_optimize(
    window: Annotated[Literal["1y", "mix", "3m"], Field(description="위험(공분산)을 잴 기간: 1y · mix(1년과 최근 3개월 반씩) · 3m")] = "1y",
    trust: Annotated[float, Field(ge=0, le=1, description="병철의 기대 수익을 얼마나 믿나 (0 = 시장 값만, 1 = 병철 값만)")] = 0.5,
    cap: Annotated[float, Field(ge=0.05, le=1.0, description="한 종목 최대 비중")] = 0.35,
    with_index: Annotated[bool, Field(description="S&P 500 지수 펀드(SPY, 최대 60%)도 후보로")] = True,
    include_watch: Annotated[bool, Field(description="기대 수익을 적은 '분석 중' 종목도 넣어 보기")] = False,
) -> dict:
    """포트폴리오 3단계 비중 찾기 (v61): 기대 수익(시장 값 + 믿음 × (병철의 2단계 값 − 시장 값), 투자 근거 약화 → 믿음 절반, 깨짐 → 0 + 비중 상한)과
    상관으로 만든 위험으로 효율적 투자선을 그리고 샤프 최대 · S&P 500 위험 안 · 최소 분산 · 같은 비중 · 계획 비중을 비교한다.
    계산일 뿐 사라·팔라는 판단이 아니다 — 답할 때도 추천으로 쓰지 말 것. 계좌 비중은 쓰지 않는다."""
    from app.modules.finance import rebalance
    return _fin(rebalance.optimize, window, trust, cap, with_index, include_watch)


@mcp.tool()
def build_corr_premise() -> dict:
    """전제한 상관(짝마다 매수 결정 때의 1년 베타 보정 상관) vs 최근 3개월 — 짝 표(차이·표본 오차 배수), 시장 동조화, 전제 없는 새 짝."""
    from app.modules.finance import rebalance
    return _fin(rebalance.corr_status)


# ---- 업데이트 적용 (병철 요청 2026-09-26): 커밋 → 서버 다시 켜기 → 데스크톱 앱 다시 켜기를 한 번에 (tools/apply_update.py)

def _updater():
    import importlib.util
    path = Path(__file__).resolve().parents[1] / "tools" / "apply_update.py"
    spec = importlib.util.spec_from_file_location("orchestra_apply_update", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@mcp.tool()
def apply_update(
    message: Annotated[str, Field(min_length=10, description="커밋 메시지: 첫 줄 = 무엇을 바꿨나(한국어 한 줄), 빈 줄, '- ' 목록으로 바뀐 점, "
                                                          "끝에 세션이 알려 준 서명 줄(없으면 'Co-Authored-By: Claude <noreply@anthropic.com>')")],
    restart_server: Annotated[bool, Field(description="웹 서버를 다시 켤지 — app/ 의 파이썬·config 를 바꿨으면 True, 화면 파일(static)·문서만이면 False")] = True,
    restart_app: Annotated[bool, Field(description="Claude 데스크톱 앱을 다시 켤지 — mcp_server.py 나 app/ 의 파이썬을 바꿨으면 True(새 MCP 도구·코드를 읽게). "
                                                   "다시 켜는 동안 노트북 연결이 1~2분 끊긴다")] = False,
    commit: Annotated[bool, Field(description="git 커밋 (바뀐 파일이 없으면 건너뜀)")] = True,
    install_deps: Annotated[bool, Field(description="requirements.txt 패키지 설치 (이미 있으면 몇 초, 서버 다시 켜기 전에)")] = True,
) -> dict:
    """노트북(C:\\orchestra)에 올려 둔 코드 바꿈을 적용한다: git 커밋 → 웹 서버 다시 켜기 → (restart_app) Claude 데스크톱 앱 다시 켜기.
    병철이 요청한 코드 수정을 노트북에 올린 뒤에만 쓴다. 따로 떨어진 프로세스로 돌고 바로 돌아온다(job 이름) —
    결과는 update_status 또는 data\\update_result.json(같은 job 인지 확인) · logs\\update.log.
    .env·data·logs·inbox 는 .gitignore 라 커밋되지 않는다. push 는 하지 않는다."""
    try:
        job = _updater().spawn(commit=commit, server=restart_server, app=restart_app, message=message, deps=install_deps)
    except Exception as e:
        raise ToolError(f"업데이트 적용을 시작하지 못함: {type(e).__name__}: {e}") from None
    return {"job": job, "started": True, "steps": [n for n, on in (("커밋", commit), ("패키지 설치", install_deps), ("서버 다시 켜기", restart_server),
                                                                    ("데스크톱 앱 다시 켜기", restart_app)) if on],
            "note": "몇 초~몇 분 걸림. update_status 로 확인. 앱을 다시 켜면 이 연결이 잠시 끊겼다가 돌아온다."}


@mcp.tool()
def update_status() -> dict:
    """마지막 업데이트 적용 결과(data\\update_result.json: job·단계마다 ok/오류·커밋)와 logs\\update.log 끝 20줄."""
    root = Path(__file__).resolve().parents[1]
    res = root / "data" / "update_result.json"
    logf = root / "logs" / "update.log"
    out = {"result": json.loads(res.read_text(encoding="utf-8")) if res.exists() else None}
    out["log_tail"] = logf.read_text(encoding="utf-8").splitlines()[-20:] if logf.exists() else []
    return out


@mcp.tool()
def google_spend_status(probe_vertex: bool = False) -> dict:
    """v58 구글 유료 사용 점검 — 유튜브 유료 키(우선 채널, 매달 $10 크레딧)와 Vertex AI(90일 크레딧)의 쓴 금액(토큰×단가 어림)·상한·스위치(ENABLE_VERTEX)·로그인 상태.
    probe_vertex=True 면 Vertex 를 아주 짧게 실제로 불러 봄. 실제 청구는 Google Cloud 콘솔이 정답."""
    from app.core import google_spend as GS
    from app.modules.chat import vertex as V
    from app.modules.youtube import store as YS
    ok, why = YS.paid_ok()
    return {"spend": GS.summary(), "yt_paid": {"ready": ok, "why": why}, "vertex": V.status(probe_vertex)}


# ---- 근거 파이프라인 (v59 Step 4): Claude·Gemini CLI 가 같은 도구로 보고 돌린다. 결정·돈 쓰는 설정 변경 도구는 두지 않는다.
# 돈이 드는 호출(inbox 판독의 Vertex·유료 키 통로)은 ib_collect.read_document 안에서 google_spend.allow()/add() 를 거친다.

def _ev_fail(tool: str, e: BaseException):
    from app.modules.evidence import store as EV
    EV.log_health(f"mcp.{tool}", "error", f"{type(e).__name__}: {str(e)[:300]}")
    raise ToolError(f"{tool} 실패: {type(e).__name__}: {str(e)[:300]}") from None


def _ev_card(c: dict, detail: bool) -> dict:
    if detail:
        return c
    claim = c.get("claim") or ""
    return {"id": c["id"], "date": (c.get("published_at") or c.get("collected_at") or "")[:10], "type": c["source_type"],
            "source": c.get("source_name"), "stance": c["stance"], "conf": c.get("confidence"),
            "claim": claim[:200] + ("…" if len(claim) > 200 else ""), "url": c.get("source_url_or_path")}


@mcp.tool()
def tech_insurance_list(
    tech: Annotated[Optional[Literal["ai", "av", "drone", "robot", "other"]], Field(description="기술 분야: ai(AI) · av(자율주행) · drone(드론·UAM) · robot · other")] = None,
    status: Annotated[Optional[Literal["후보", "확인", "관심", "제외"]], Field(description="상태로 거르기")] = None,
    keyword: Annotated[Optional[str], Field(description="상품·보험사·요약 검색어")] = None,
    limit: Annotated[int, Field(ge=1, le=200)] = 30,
    detail: Annotated[bool, Field(description="True 면 출처·보험사고 정의·한도까지")] = False,
) -> dict:
    """[보험 · 신기술 위험 보험 레이더 v64] AI·자율주행·드론·로봇 위험을 다루는 보험 상품 목록과 수집 현황.
    상태(확인·관심·제외)는 병철이 화면에서만 정한다 — 여기서는 읽기만."""
    from app.modules.insurance import collect as IC
    from app.modules.insurance import store as IS
    rows = IS.list_products(tech=tech, status=status, keyword=keyword, limit=limit)
    keep = None if detail else ("id", "name", "insurer", "partner", "tech", "coverage", "country", "launched", "status", "summary")
    return {"counts": IS.counts(), "last_run": IC.state.get("last_at"),
            "products": [r if keep is None else {k: r.get(k) for k in keep} for r in rows]}


@mcp.tool()
def tech_insurance_scan() -> dict:
    """[보험 · 신기술 위험 보험 레이더 v64] 지금 한 번 찾는다 — 구글 뉴스(영·한 검색어 config/tech_insurance_sources.json) →
    보험 낱말 거르기 → 무료 LLM 이 상품 출시 기사만 상품으로 정리(원문 대조). 뒤에서 돌고 바로 돌아온다(1~3분 뒤 tech_insurance_list)."""
    from app.modules.insurance import collect as IC
    return {"started": IC.run_background(), "running": IC.state["running"], "last_at": IC.state.get("last_at")}


@mcp.tool()
def add_tech_insurance_product(
    name: Annotated[str, Field(min_length=1, description="상품 이름(원문 그대로)")],
    sources: Annotated[list[str], Field(min_length=1, description="출처 링크 (보도자료·기사) — 필수")],
    insurer: Annotated[Optional[str], Field(description="보험사·MGA")] = None,
    partner: Annotated[Optional[str], Field(description="함께 만든 곳(재보험사·AI 회사·정부 등)")] = None,
    tech: Annotated[Literal["ai", "av", "drone", "robot", "other"], Field(description="기술 분야")] = "other",
    coverage: Annotated[Literal["배상책임", "성능보증", "사이버", "운영중단·비용", "자동차", "재물", "복합", "기타"], Field(description="보장 종류")] = "기타",
    country: Annotated[Optional[str], Field(description="나라 (한국어)")] = None,
    launched: Annotated[Optional[str], Field(description="출시·발표 'YYYY-MM'")] = None,
    summary: Annotated[Optional[str], Field(description="무엇을 보장하나, 한국어 한두 문장 (출처에 있는 사실만)")] = None,
    trigger_note: Annotated[Optional[str], Field(description="보험사고 정의")] = None,
    limits: Annotated[Optional[str], Field(description="보상한도·판매 방식")] = None,
) -> dict:
    """[보험 · 신기술 위험 보험 레이더 v64] 웹 조사로 찾은 상품을 '후보'로 올린다(같은 보험사·이름이면 출처만 합침).
    상태 바꾸기 도구는 없다 — 확인·관심·제외는 병철이 화면 버튼으로."""
    from app.modules.insurance import store as IS
    try:
        p, created = IS.upsert_product(name=name, insurer=insurer, partner=partner, tech=tech, coverage=coverage, country=country,
                                       launched=launched, summary=summary, trigger_note=trigger_note, limits=limits,
                                       sources=sources, origin="claude")
    except IS.RadarRuleError as e:
        raise ToolError(str(e))
    return {"created": created, "id": p["id"], "name": p["name"], "status": p["status"], "sources": len(p["sources"])}


@mcp.tool()
def set_tech_insurance_anatomy(
    product_id: Annotated[int, Field(description="상품 id (tech_insurance_list)")],
    anatomy: Annotated[dict, Field(description="구조 해부 JSON. 칸: one_line(한 줄 정체, 필수) · frame(단독/특약/결합 + 이유) · who(계약자·피보험자) · "
                                         "trigger(보험사고 정의) · parts([{name, party:'1자|3자|비용', what}]) · exclusions · limits · basis(배상청구/사고발생 기준) · "
                                         "pricing(요율 요소) · capacity(위험을 누가 지나) · distribution · actuary(계리 관점 해설) · unknown(공개 안 된 것) · note · sources([url])")],
    summary: Annotated[Optional[str], Field(description="한 줄 요약을 조사 결과로 바로잡을 때만")] = None,
) -> dict:
    """[보험 · 신기술 위험 보험 레이더 v64.3] 상품 구조 해부를 저장한다(화면 카드의 '구조 해부'). 출처에 있는 사실만, 모르는 것은 unknown 에.
    상태(확인·관심·제외)는 바꾸지 않는다."""
    from app.modules.insurance import store as IS
    try:
        p = IS.set_anatomy(product_id, anatomy, summary)
    except IS.RadarRuleError as e:
        raise ToolError(str(e))
    return {"id": p["id"], "name": p["name"], "saved": sorted(p["anatomy"].keys())}


@mcp.tool()
def set_tech_insurance_overview(
    overview: Annotated[dict, Field(description="{concepts: [{term, plain(쉬운 설명), why(왜 중요한가)}], big_picture: [{title, body}]} — 보험 탭 맨 위 '해부 틀·큰 그림'")],
) -> dict:
    """[보험 · 신기술 위험 보험 레이더 v64.3] 모든 상품을 읽는 데 쓰는 공통 개념과 큰 그림을 저장한다."""
    from app.modules.insurance import store as IS
    try:
        o = IS.set_overview(overview)
    except IS.RadarRuleError as e:
        raise ToolError(str(e))
    return {"concepts": len(o.get("concepts") or []), "big_picture": len(o.get("big_picture") or []), "updated": o["updated"]}


@mcp.tool()
def get_pipeline_health(
    hours: Annotated[int, Field(ge=1, le=720, description="최근 몇 시간")] = 24,
    detail: Annotated[bool, Field(description="True 면 최근 오류 20건 · 카드 통계 전부, False 면 오류 5건 · 요약")] = False,
) -> dict:
    """[근거 파이프라인 v59] 수집기(youtube.* · ib.*)별 성공(ok)·경고·실패(error)·폐기(discard) 개수, 최근 오류, 다시 돌릴 일 줄(retry: pending·done·dead), 근거 카드 수.
    실패가 쌓였으면 retry_failed_jobs, inbox 에 파일이 남았으면 ingest_ib_inbox."""
    from app.modules.evidence import ib_collect as IB
    from app.modules.evidence import store as EV
    try:
        h = EV.pipeline_health(hours)
        st = EV.card_stats()
        if not detail:
            h["recent_errors"] = [{**e, "reason": (e.get("reason") or "")[:160]} for e in h["recent_errors"][:5]]
            st = {"total": st["total"], "by_source": st["by_source"], "last_collected_at": st["last_collected_at"],
                  "top_tickers": st["top_tickers"][:5]}
        h["cards"] = st
        h["ib"] = {"running": IB.state["running"], "last_at": IB.state["last_at"],
                   "inbox_waiting": [p.name for p in IB.inbox_files()][:20]}
        try:   # v70: 기관별(GS · MS · JPM · BofA · UBS · BLK …) 최근 새 IB 카드 수
            from app.modules.evidence import houses as HS
            h["ib_houses"] = HS.intake(hours=hours)
        except Exception:   # noqa: BLE001
            pass
        return h
    except Exception as e:  # noqa: BLE001
        _ev_fail("get_pipeline_health", e)


@mcp.tool()
def get_evidence_by_ticker(
    ticker: Annotated[str, Field(min_length=1, max_length=20, description="티커 (예: NVDA) — 대소문자 상관없음")],
    limit: Annotated[int, Field(ge=1, le=100, description="몇 장까지 (새것부터)")] = 20,
    detail: Annotated[bool, Field(description="True 면 숫자(metrics)·원문 발췌·dedup_key 까지 전부")] = False,
) -> dict:
    """[근거 파이프라인 v59] 그 종목이 들어간 근거 카드(유튜브·IB 리포트·공개 리서치·뉴스 속 IB 인용·장표) — 새것부터.
    카드는 '누가 그렇게 말했다'는 자료일 뿐, 사라·팔라가 아니다. 결정은 병철이 화면에서."""
    from app.modules.evidence import store as EV
    try:
        cards = EV.cards_by_ticker(ticker, limit=limit)
        stance: dict[str, int] = {}
        for c in cards:
            stance[c["stance"]] = stance.get(c["stance"], 0) + 1
        return {"ticker": ticker.strip().upper(), "count": len(cards), "stance": stance,
                "cards": [_ev_card(c, detail) for c in cards]}
    except Exception as e:  # noqa: BLE001
        _ev_fail("get_evidence_by_ticker", e)


@mcp.tool()
def ingest_ib_inbox() -> dict:
    """[근거 파이프라인 v59] C:\\orchestra\\inbox\\ib_reports 의 IB 리포트 PDF·장표 그림을 지금 읽어 근거 카드로 만든다.
    원본은 지우지 않고 _done 으로 옮긴다. 파일 하나가 실패해도 나머지는 계속(실패는 health_log + retry_queue).
    통로는 IB_INBOX_LANES(기본 무료 키 → Vertex) — 돈이 드는 통로는 ENABLE_VERTEX 스위치와 google_spend 상한을 거친다. 파일마다 몇십 초~몇 분."""
    from app.modules.evidence import ib_collect as IB
    try:
        waiting = IB.inbox_files()
        if not waiting:
            return {"files": 0, "note": f"inbox 가 비었습니다 — {IB.INBOX_DIR} 에 PDF·PNG·JPG 를 넣으세요."}
        if not IB._LOCK.acquire(blocking=False):
            return {"busy": True, "note": "IB 수집이 이미 돌고 있습니다. 잠시 뒤 get_pipeline_health 로 확인하세요."}
        try:
            res = IB.run_inbox()
        finally:
            IB._LOCK.release()
        ok = [{k: r.get(k) for k in ("file", "status", "doc_type", "made", "existed", "lane")} for r in res["ok"]]
        return {"files": len(waiting), "ok": ok, "errors": res["errors"],
                "cards_made": sum(r.get("made") or 0 for r in res["ok"])}
    except Exception as e:  # noqa: BLE001
        _ev_fail("ingest_ib_inbox", e)


@mcp.tool()
def add_paper_links(
    urls: Annotated[list[str], Field(description="기사·원문 주소 (http/https) 하나 이상 — 글 속에 섞여 있어도 주소만 뽑음")],
    note: Annotated[Optional[str], Field(description="왜 넣었나 · 에이전트가 읽은 요점 (원문을 못 열면 이 메모로 정리, 40자 이상일 때)")] = None,
    by: Annotated[str, Field(description="넣은 쪽 (기본 muse = 메타 뮤즈, 병철이면 byeong)")] = "muse",
) -> dict:
    """[아침 신문 v77] 밤새 찾은 기사·원문 링크를 신문 재료로 넣는다. 서버가 주소를 열어 읽고(무료) 무료 LLM 이 한국어 요약·핵심 주장으로 정리
    (숫자·인용은 원문 대조) → 근거 카드(link_drop) → 다음 아침 신문(MORNING_PAPER_TIME, 기본 11:00)의 '넣은 자료' 구획으로 모든 면에.
    같은 주소는 한 번만. 처리는 뒤에서 — 결과는 GET /api/evidence/links."""
    from app.modules.evidence import link_drop
    try:
        r = link_drop.submit(urls, note=note or "", by=by or "muse", via="mcp")
        r["started"] = bool(r["added"]) and link_drop.enabled() and link_drop.run_background()
        return r
    except Exception as e:  # noqa: BLE001
        _ev_fail("add_paper_links", e)


@mcp.tool()
def retry_failed_jobs(
    limit: Annotated[int, Field(ge=1, le=50, description="이번에 다시 돌릴 최대 개수")] = 10,
) -> dict:
    """[근거 파이프라인 v59] retry_queue 에서 다시 돌릴 차례가 된 실패 일(IB 공개 피드·인용 검색·inbox 파일)을 limit 개까지 다시 돌린다.
    성공하면 done, 또 실패하면 1분→2분→4분… 뒤로 미루고 5번이면 dead. 차례가 아직 안 된 일은 건드리지 않는다."""
    from app.modules.evidence import ib_collect as IB
    from app.modules.evidence import store as EV
    try:
        if not IB._LOCK.acquire(blocking=False):
            return {"busy": True, "note": "IB 수집이 이미 돌고 있습니다(그 안에서 다시 돌리기도 함)."}
        try:
            res = IB.run_retries(limit=limit)
        finally:
            IB._LOCK.release()
        res["queue"] = EV.pipeline_health(1)["retry"]
        res["still_due"] = len(EV.due_retries(limit=100))
        return res
    except Exception as e:  # noqa: BLE001
        _ev_fail("retry_failed_jobs", e)



# ---- v65 빌 에크먼(Pershing Square) 렌즈 — 대화창의 모든 모델(Gemini 4 드롭다운 포함)과 Claude·Gemini CLI 가 같은 도구로

@mcp.tool()
def query_ackman_corpus(
    query: Annotated[str, Field(max_length=300, description="찾을 말 (예: 'Netflix 손절', '예측 가능성', 'Fed yields', 'CMG'). 비우면 최신순")] = "",
    ticker: Annotated[Optional[str], Field(max_length=12, description="그 티커가 달린 항목만")] = None,
    category: Annotated[Optional[Literal["macro", "company", "valuation", "governance", "post_mortem"]], Field(description="분류")] = None,
    outcome: Annotated[Optional[Literal["win", "loss", "ongoing", "na"]], Field(description="결과")] = None,
    limit: Annotated[int, Field(ge=1, le=30, description="몇 개까지")] = 8,
    detail: Annotated[bool, Field(description="True 면 요약 전문·인용·출처까지")] = False,
) -> dict:
    """[에크먼 v65] 빌 애크먼의 주주서한·발표 덱·인터뷰·기사 속 발언·성공/실패 반성 사례(밸리언트·허벌라이프 숏·넷플릭스 손절·타깃 ·
    치폴레·힐튼·캐나디언 퍼시픽·2020 CDS 헤지 …)를 전문 검색한다. 13F 보유 변화가 궁금하면 ticker 를 주고 holdings 를 본다."""
    from app.modules.ackman import store as AK
    try:
        items = AK.search(query, ticker=ticker, category=category, outcome=outcome, limit=limit)
        if not detail:
            items = [{"id": c["id"], "date": (c.get("published_at") or "")[:10], "type": c["source_type"], "category": c["category"],
                      "outcome": c["outcome"], "tickers": c["ticker_list"], "title": c["title"],
                      "summary": (c.get("summary") or "")[:300] + ("…" if len(c.get("summary") or "") > 300 else ""),
                      "quotes": (c.get("key_quotes") or [])[:2]} for c in items]
        out = {"count": len(items), "items": items, "stats": {k: v for k, v in AK.corpus_stats().items() if k in ("total", "by_outcome")}}
        if ticker:
            out["holdings_13f"] = [{k: r[k] for k in ("filing_type", "period", "filed_at", "shares", "value_usd", "weight", "change",
                                                      "change_pct", "percent_of_class")} for r in AK.holdings(ticker=ticker, limit=12)]
        return out
    except Exception as e:  # noqa: BLE001
        _ev_fail("query_ackman_corpus", e)


@mcp.tool()
def run_ackman_analysis(
    ticker: Annotated[str, Field(min_length=1, max_length=12, description="티커 (예: NFLX)")],
    force: Annotated[bool, Field(description="True 면 24시간 안의 저장된 결과를 쓰지 않고 새로 분석 (Vertex 크레딧이 듦)")] = False,
    detail: Annotated[bool, Field(description="True 면 원칙별 근거·사례 id 까지 전부")] = False,
) -> dict:
    """[에크먼 v65] 그 종목을 빌 애크먼의 렌즈로 분석한다 — 근거 카드·orchestra 숫자·에크먼 코퍼스(성공·실패 사례)·13F 를 모아
    Pershing Square 8대 원칙을 Pass/Watch/Fail 로 채점하고 Long/Pass/Short 렌즈 의견·핵심 촉매·과거 에크먼 언행 대조·킬 스위치(손절 조건)를 낸다.
    모델: Gemini 4 Neon(Vertex, 추론 깊이 high) → 3.1 Pro Preview → (Vertex 불가 시) Jev 배차. 새로 돌리면 1~3분.
    의견은 렌즈일 뿐이고 매매 결정은 병철이 화면에서 한다."""
    from app.modules.ackman import ackman_analyst as AN
    try:
        res = AN.analyze(ticker, force=force)
        return res if detail else AN.brief(res)
    except Exception as e:  # noqa: BLE001
        _ev_fail("run_ackman_analysis", e)

# ---- 오케스트라 대화창 ↔ Cowork 우편함 (v17): 오래 걸리는 조사는 대화창의 Claude 가 넘기고, Cowork 정기 작업이 같은 대화에 답을 단다

def _chat(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except chat.ChatError as e:
        raise ToolError(str(e)) from None


class MailSource(BaseModel):
    title: str = Field(description="자료 이름 (예: 'NVIDIA 10-Q FY27 Q2', 'Bigdata.com — Morgan Stanley 보고서 요약')")
    url: Optional[str] = Field(default=None, description="주소")
    date: Optional[str] = Field(default=None, description="자료 날짜 YYYY-MM-DD")


@mcp.tool()
def queue_for_cowork(
    thread_id: Annotated[int, Field(description="오케스트라 대화 id (대화창 지시문에 적힌 thread_id)")],
    request: Annotated[str, Field(min_length=10, description="Cowork 가 할 일: 무엇을, 왜, 병철이 말한 조건·관심사까지 (예: 'NVDA 심층 분석 — "
                                                          "병철 관심: 해자가 얼마나 단단한가, 동종 AMD·AVGO')")],
) -> dict:
    """[오케스트라 대화창용] 오래 걸리거나 커넥터(Bigdata.com 등)가 필요한 조사를 Cowork 우편함에 넘긴다.
    Cowork 정기 작업이 한 시간 안에 처리하고 같은 대화에 답을 단다."""
    b = _chat(chat.add_mailbox, thread_id, request, authors.current())
    return {"id": b["id"], "state": b["state"], "note": "Cowork 정기 작업이 한 시간 안에 이 대화에 답을 답니다."}


@mcp.tool()
def mailbox_plan(limit: Annotated[int, Field(ge=1, le=10, description="몇 건")] = 3) -> dict:
    """[Cowork 정기 작업용] 오케스트라 대화창에서 넘어온 조사 요청 — 오래된 것부터. context = 그 대화의 최근 메시지(무슨 이야기 중이었나)."""
    return chat.mailbox_plan(limit)


@mcp.tool()
def claim_mailbox(mailbox_id: Annotated[int, Field(description="우편함 id")]) -> dict:
    """[Cowork 정기 작업용] 이 요청을 지금 처리한다고 표시 ('처리 중', 3시간 넘게 답이 없으면 다시 차례가 됨)."""
    return _chat(chat.claim_mailbox, mailbox_id)


@mcp.tool()
def answer_mailbox(
    mailbox_id: Annotated[int, Field(description="우편함 id")],
    answer: Annotated[str, Field(min_length=20, description="답 (마크다운). 병철에게 쓰는 말투, 개념을 먼저 풀고 순서대로. 오케스트라에 저장한 것이 있으면 어디서 보는지")],
    sources: Annotated[Optional[list[MailSource]], Field(description="쓴 자료")] = None,
) -> dict:
    """[Cowork 정기 작업용] 우편함 요청에 답한다 — 오케스트라의 같은 대화에 'Cowork' 메시지로 달린다."""
    b = _chat(chat.answer_mailbox, mailbox_id, answer, [x.model_dump() for x in sources or []])
    return {"id": b["id"], "state": b["state"], "thread_id": b["thread_id"]}


# ---- 판단 사슬 도구 (v18)

Domain = Literal["금융", "레퍼런스", "문제 정의"]
SubjectType = Literal["관계", "견해", "조합", "글", "연결", "문제"]


def _jd(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except (jd.JudgmentError, fin_collect.FinanceError) as e:
        raise ToolError(str(e)) from None


@mcp.tool()
def judgment_plan(domain: Annotated[Domain, Field(description="분야")]) -> dict:
    """판단하기 전에 먼저 부른다. to_review = 아직 정리하지 않은 병철의 판(직전 Claude 판과 나란히 — 무엇이 같고 달랐나),
    rethink = 병철이 '다시 생각'·'수정'을 요청한 대상(다시 판단할 차례), rules = 켜진 판단 규칙(반드시 지킴), stats = 일치율 추이, how = 순서."""
    return _jd(jd.plan, domain)


@mcp.tool()
def mark_judgment_reviewed(
    round_id: Annotated[int, Field(description="정리한 병철 판 id")],
    lesson: Annotated[str, Field(min_length=10, description="이 판에서 배운 것 1~2문장 (병철의 기준이 무엇이었나, 내 판단의 어디가 달랐나)")],
) -> dict:
    """병철 판을 읽고 배운 것을 적는다 (화면의 사슬에 'Claude 가 배운 것'으로 보임)."""
    r = _jd(jd.mark_reviewed, round_id, lesson)
    return {"id": r["id"], "lesson": r["lesson"]}


class RuleExample(BaseModel):
    round_id: Optional[int] = Field(default=None, description="근거가 된 판 id")
    text: Optional[str] = Field(default=None, description="짧은 설명 (병철 근거 요약 등)")


@mcp.tool()
def add_judgment_rule(
    domain: Annotated[Domain, Field(description="분야")],
    category: Annotated[str, Field(description="갈래 (예: 근거의 질, 관계 방향, 글감 고르기, 믿을 만한 출처, 보험가능성)")],
    rule: Annotated[str, Field(min_length=10, description="다음 판단에 바로 쓸 수 있는 규칙 한 문장 (예: '기사 한 건만으로는 공급 관계를 있음으로 보지 않는다 — 10-K·실적 통화에서 한 번 더 확인')")],
    examples: Annotated[Optional[list[RuleExample]], Field(description="근거 판 1~3개")] = None,
    source: Annotated[Optional[Literal["불일치", "근거", "메모"]], Field(description="어디서 배웠나: 불일치=내 권고와 병철 결정이 달랐음, 근거=병철이 적은 이유, 메모")] = None,
    subject_type: Annotated[Optional[SubjectType], Field(description="특정 대상에만 해당하면")] = None,
) -> dict:
    """판단 장부에 규칙을 적는다. 한 번 우연히 보인 것은 적지 않는다 — 되풀이됐거나 병철이 분명히 밝힌 기준만. 비슷한 규칙이 있으면 reinforce_judgment_rule."""
    return _jd(jd.add_rule, domain, category, rule, authors.current(), [e.model_dump() for e in examples or []], source, subject_type)


@mcp.tool()
def reinforce_judgment_rule(
    rule_id: Annotated[int, Field(description="규칙 id")],
    round_id: Annotated[Optional[int], Field(description="새 근거 판 id")] = None,
    text: Annotated[Optional[str], Field(description="짧은 설명")] = None,
) -> dict:
    """이미 있는 규칙에 새 근거를 보탠다 (강도 +1)."""
    return _jd(jd.reinforce_rule, rule_id, round_id, text)


@mcp.tool()
def record_judgment(
    subject_type: Annotated[Literal["견해", "조합", "글", "연결", "문제"], Field(description="대상 종류 (관계는 propose_relation_review)")],
    subject_id: Annotated[int, Field(description="대상 id (견해 id·조합 id·글 id·연결 id·문제 id)")],
    judgment: Annotated[JudgmentIn, Field(description="판단 한 판")],
) -> dict:
    """이미 있는 대상에 판단 한 판을 남긴다 — 병철이 '다시 생각'·'수정'을 요청한 뒤 다시 판단할 때(judgment_plan.rethink),
    또는 판단 없이 들어온 것에 처음 판단을 붙일 때. 병철의 확인을 기다리는 중이면 거절된다."""
    return _jd(lambda: jd.add_claude_round(subject_type, subject_id, judgment.recommendation, judgment.confidence, judgment.summary,
                                           [x.model_dump() for x in judgment.steps]))


@mcp.tool()
def amend_judgment(
    round_id: Annotated[int, Field(description="고칠 Claude 판 id (record_judgment·propose_relation_review 결과의 id/round_id)")],
    note: Annotated[str, Field(min_length=10, description="무엇을 왜 고치나 (예: '초고 순서를 잘못 적음 — 최근 것부터 고름')")],
    summary: Annotated[Optional[str], Field(description="새 한 줄 판단")] = None,
    steps: Annotated[Optional[list[JudgmentStep]], Field(description="새 이유 단계 전체 (근거·반론·결론 필수)")] = None,
    recommendation: Annotated[Optional[Literal["채택", "기각", "수정", "보류"]], Field(description="새 권고 (관계는 불가)")] = None,
    confidence: Annotated[Optional[Literal["상", "중", "하"]], Field(description="새 확신")] = None,
) -> dict:
    """자기 판의 잘못(사실·숫자·추론)을 병철이 답하기 전에 고친다. 고친 기록(언제·왜)은 판에 남아 화면에 보인다.
    병철이 이미 답했거나 메모를 달았으면 거절 — 그때는 다음 판에서 바로잡는다."""
    return _jd(lambda: jd.amend_claude_round(round_id, note, summary,
                                             [x.model_dump() for x in steps] if steps is not None else None,
                                             recommendation, confidence))


@mcp.tool()
def judgment_chain(
    subject_type: Annotated[SubjectType, Field(description="대상 종류")],
    subject_id: Annotated[str, Field(description="대상 id (관계는 'AMD|NVDA')")],
) -> dict:
    """한 대상의 판단 사슬 전체: Claude 판(권고·이유 단계) ↔ 병철 판(결정·근거) ↔ 배운 것."""
    return _jd(jd.chain, subject_type, subject_id)


@mcp.tool()
def pair_review_plan(limit: Annotated[int, Field(ge=1, le=4, description="오늘 볼 두 회사 쌍 수 (2~4)")] = 3) -> dict:
    """관계 탐구: 오늘 깊게 검토할 두 회사 쌍. ① 병철이 다시 생각해 달라고 한 쌍 ② 후보 관계가 확인을 기다리는 쌍 ③ 이번 업종 묶음의 쌍.
    쌍마다 이미 아는 관계·사슬·검색어, 그리고 7칸(slots) 설명과 관계 규칙."""
    return _jd(jd_rel.pair_plan, limit)


class Evidence(BaseModel):
    title: str = Field(description="문서 이름 (예: 'NVIDIA 10-K FY2026 Item 1A 경쟁', 'Bigdata.com — Reuters 2026-08-12')")
    url: Optional[str] = Field(default=None, description="주소")
    section: Optional[str] = Field(default=None, description="어느 부분")
    as_of: Optional[str] = Field(default=None, description="기준 시점 YYYY-MM 또는 FY")


class RelationSlot(BaseModel):
    slot: Literal["supply_ab", "supply_ba", "compete", "partner", "jv", "invest_ab", "invest_ba"] = Field(
        description="a<b (티커 알파벳 순): supply_ab = a 가 b 에 판다, supply_ba = b 가 a 에 판다, compete 경쟁, partner 제휴, jv 합작, invest_ab = a 가 b 주식을 산다, invest_ba")
    verdict: Literal["있음", "없음", "모름"]
    confidence: Literal["상", "중", "하"] = "중"
    reason: str = Field(min_length=10, description="왜 이 판단인지 한두 문장 (없음·모름도 이유를: 무엇을 찾아봤는데 없었나)")
    item: Optional[str] = Field(default=None, description="있음이면: 무엇을 (제품·분야·규모)")
    why: Optional[str] = Field(default=None, description="있음이면: 왜 이 관계인가 쉬운 말 한두 문장")
    basis_type: Optional[Literal["공시", "추정"]] = Field(default=None, description="있음이면: 공시(10-K 등, 주소 필수) / 추정(기사·통화)")
    evidence: Optional[list[Evidence]] = None


@mcp.tool()
def propose_relation_review(
    a: Annotated[str, Field(description="회사 티커 (순서는 상관없음 — 알파벳 순으로 a<b 로 맞춰짐, slot 방향도 그 순서 기준)")],
    b: Annotated[str, Field(description="다른 회사 티커")],
    slots: Annotated[list[RelationSlot], Field(min_length=7, max_length=7, description="7칸 모두: supply_ab, supply_ba, compete, partner, jv, invest_ab, invest_ba")],
    overall: Annotated[str, Field(min_length=40, description="두 회사 관계를 입체적으로 본 종합 판단 2~4문장 (예: '지금은 고객, 길게 보면 경쟁자' 같은 복합 관계와 그 무게)")],
    steps: Annotated[list[JudgmentStep], Field(min_length=4, description="종합 판단의 이유 단계 — 근거·반론·결론 필수")],
    confidence: Annotated[Literal["상", "중", "하"], Field(description="종합 확신")],
) -> dict:
    """두 회사 관계 검토 한 판을 올린다 (병철이 칸마다 확정). '있음' 칸은 관계도에 후보로도 올라간다. 병철의 확인을 기다리는 쌍이면 거절.
    a<b 는 티커 알파벳 순 — 넘긴 순서와 다르면 supply_ab/ba·invest_ab/ba 의 방향을 알파벳 순서 기준으로 적어야 한다."""
    x, y = sorted([fin.norm_ticker(a), fin.norm_ticker(b)])
    r = _jd(jd_rel.propose, x, y, [s.model_dump() for s in slots], overall, [st.model_dump() for st in steps], confidence)
    return {"round_id": r["id"], "pair": r["subject_key"], "n": r["n"], "label": r["subject_label"],
            "slots": [{"slot": s["slot"], "label": s["label"], "verdict": s["verdict"], "edge_ids": s.get("edge_ids")} for s in r["body"]["slots"]]}


# ---- 유튜브 요약 (v29, 병철 요청 2026-10-12): Gemini 가 공개 유튜브 영상을 보고 분야별로 정리 → yt_notes

YtArea = Literal["금융", "레퍼런스", "보험", "문제 정의", "기타"]
YtAreaAuto = Literal["자동", "금융", "레퍼런스", "보험", "문제 정의", "기타"]


def _yt(fn, *a, **k):
    from app.modules.youtube import store as yt
    try:
        return fn(*a, **k)
    except yt.YtError as e:
        raise ToolError(str(e)) from None


@mcp.tool()
def add_youtube_video(
    url: Annotated[str, Field(description="공개 유튜브 영상 주소 (watch?v=… · youtu.be/… · shorts/…)")],
    area: Annotated[YtAreaAuto, Field(description="'자동'(기본) = Gemini 가 영상을 보고 분야마다 관련도를 매겨 닿는 분야마다 렌즈(깊은 분석)를 만듦. "
                                                  "분야를 고르면 그 분야 렌즈는 늘 만듦(+ 자동으로 닿는 분야). 한 영상이 여러 분야에 들어갈 수 있음")] = "자동",
    note: Annotated[Optional[str], Field(description="이 영상에서 특히 볼 것 (병철이 말한 관심사)")] = None,
    wait_s: Annotated[int, Field(ge=0, le=300, description="끝날 때까지 기다릴 초 (0 이면 넣기만). 영상 길이에 따라 1~5분")] = 180,
) -> dict:
    """유튜브 영상을 Gemini 요약 대기열에 넣는다(같은 영상·분야는 다시 만들지 않음). 실제 요약은 orchestra 서버의 일꾼이 하므로 서버가 켜져 있어야 한다.
    병철이 영상 주소를 주며 정리·요약·저장을 부탁할 때 쓴다. 결과는 get_youtube_note 로도 볼 수 있다."""
    import time as _t
    from app.modules.youtube import store as yt
    r = _yt(yt.add, url, area, note, authors.current())
    end = _t.time() + wait_s
    while r["state"] in ("대기", "도는 중") and _t.time() < end:
        _t.sleep(5)
        r = yt.get(r["id"], full=False)
    out = yt.brief(yt.get(r["id"]))
    if out["state"] in ("대기", "도는 중"):
        out["hint"] = "아직 요약 중 — 조금 뒤 get_youtube_note(id). 서버가 꺼져 있으면 켜질 때 처리됨"
    return out


@mcp.tool()
def get_youtube_note(note_id: Annotated[int, Field(description="유튜브 요약 번호")]) -> dict:
    """유튜브 요약 하나 전부(요약·개념·구간별 내용·주장과 근거·숫자·티커·분야별 칸·질문과 답)."""
    from app.modules.youtube import store as yt
    return _yt(lambda: yt.brief(yt.get(note_id)))


@mcp.tool()
def search_youtube_notes(
    query: Annotated[Optional[str], Field(description="찾을 말 (제목·요약·내용·메모에서)")] = None,
    area: Annotated[Optional[YtArea], Field(description="분야로 거르기")] = None,
    ticker: Annotated[Optional[str], Field(description="이 티커가 나온 영상만 (금융)")] = None,
    limit: Annotated[int, Field(ge=1, le=50)] = 15,
) -> dict:
    """저장한 유튜브 요약 찾기 — 금융·레퍼런스·보험·문제 정의 자료로 함께 쓰기."""
    from app.modules.youtube import store as yt
    r = _yt(yt.listing, area, query, ticker, limit)
    return {"items": [{"id": x["id"], "state": x["state"], "area": x["area"], "lenses": x.get("lenses"), "title": x.get("title"), "channel": x.get("channel"),
                       "one_line": x.get("one_line"), "tickers": x["tickers"], "tags": x["tags"], "url": x["watch_url"], "done_at": x.get("done_at")}
                      for x in r["items"]], "counts": r["counts"], "ready": r["ready"], "why": r["why"]}


@mcp.tool()
def ask_youtube_note(
    note_id: Annotated[int, Field(description="유튜브 요약 번호")],
    question: Annotated[str, Field(description="그 영상에 대한 질문")],
    rewatch: Annotated[bool, Field(description="true = Gemini 가 영상을 다시 보고 답(1~3분, 하루 영상 한도를 씀). false = 저장한 정리본으로 답(빠름)")] = False,
) -> dict:
    """저장한 유튜브 요약에 질문하고 답을 그 요약에 남긴다."""
    from app.modules.youtube import store as yt
    r = _yt(yt.ask, note_id, question, rewatch)
    return {"id": note_id, "answer": (r["data"].get("qa") or [{}])[-1]}



MacroTheme = Literal["금리·통화정책", "물가", "고용·소비", "성장·경기", "환율·달러", "원자재·에너지", "유동성·신용", "주식시장 전체", "정책·지정학"]


@mcp.tool()
def macro_brief_plan(theme: Annotated[Optional[MacroTheme], Field(description="한 분야만 자세히(지표 값·지난 본문까지). 비우면 9분야 차례")] = None) -> dict:
    """거시 분야별 주간 정리(v38, Claude 정기 작업 매주) 차례: due = 이번 주(월요일 기준) 정리가 아직 없는 분야, 분야마다 지난 정리·그 뒤 들어온
    유튜브 장표(youtube_new)·이번 주 모은 자료·찾아볼 공식 자료(official_to_check). theme 을 주면 orchestra 지표의 지금 값과 1주·1달 변화(indicators)도. rules 를 지킨다."""
    from app.modules.finance import macro_brief as mb
    return _fin(mb.plan, theme)


@mcp.tool()
def add_macro_item(
    theme: Annotated[MacroTheme, Field(description="분야")],
    kind: Annotated[Literal["공식", "리포트"], Field(description="공식 = 정부·중앙은행·통계 기관 발표 / 리포트 = 증권사·자산운용사·연구기관 리포트")],
    source: Annotated[str, Field(description="기관·증권사 이름 (예: BLS, 연준, 골드만삭스)")],
    title: Annotated[str, Field(description="자료 제목")],
    url: Annotated[str, Field(description="원문 주소 (필수)")],
    points: Annotated[str, Field(description="Claude 의 말로 요약한 핵심 — 이 자료·장표가 무엇을 보여 주나, 숫자(기준 기간), 왜 중요한가. 80자 이상, 인용은 300자 이하")],
    published: Annotated[Optional[str], Field(description="발표일 YYYY-MM-DD")] = None,
    numbers: Annotated[Optional[list[dict]], Field(description="[{what, value, when}] 자료의 핵심 숫자")] = None,
    image_url: Annotated[Optional[str], Field(description="공식 기관 장표 그림 주소(https, png·jpg·svg) — 서버가 받아 둠. 리포트 그림은 넣지 않는다(저작물)")] = None,
) -> dict:
    """거시 분야 자료 하나 넣기 (같은 분야·같은 주소면 고침). ⑥ 거시경제 화면의 그 분야 칸에 '공식 자료'·'리포트'로 보인다."""
    from app.modules.finance import macro_brief as mb
    return _fin(mb.add_item, theme, kind, source, title, url, points, published, numbers, image_url, authors.current())


@mcp.tool()
def save_macro_brief(
    theme: Annotated[MacroTheme, Field(description="분야")],
    headline: Annotated[str, Field(description="이번 주 이 분야를 한 줄로")],
    body: Annotated[str, Field(description="마크다운 400자 이상: 낯선 개념 먼저 → 지금 숫자(지표·공식 발표, 기준 시점) → 공식·리포트·유튜브가 각각 말하는 것 → 엇갈리는 곳 → 큰 그림. 투자 판단 금지")],
    signals: Annotated[Optional[list[dict]], Field(description="[{what 무엇이, now 지금 값·상태, direction 오름/내림/그대로, why 왜 중요}] 3~6개")] = None,
    watch: Annotated[Optional[list[dict]], Field(description="[{when 날짜, what 무슨 발표·사건, why 무엇을 볼까}] 다음에 볼 것")] = None,
    item_ids: Annotated[Optional[list[int]], Field(description="이 정리에 쓴 add_macro_item 자료 번호")] = None,
    chart_ids: Annotated[Optional[list[int]], Field(description="이 정리에 쓴 유튜브 장표 번호")] = None,
    sources: Annotated[Optional[list[str]], Field(description="그 밖에 쓴 출처 (이름 · 날짜 · 주소)")] = None,
) -> dict:
    """분야의 이번 주(월요일 기준) 정리 저장 — 같은 주에 다시 쓰면 바꿈, 지난 주 판은 남는다. 기억 저장소에 한 줄 '수집'."""
    from app.modules.finance import macro_brief as mb
    return _fin(mb.save_brief, theme, headline, body, signals, watch, item_ids, chart_ids, sources, authors.current())


@mcp.tool()
def list_youtube_charts(
    scope: Annotated[Optional[Literal["거시", "섹터", "종목", "기타"]], Field(description="범위로 거르기")] = None,
    ticker: Annotated[Optional[str], Field(description="이 티커가 나오거나 이 심층 분석 회사에 이어진 장표만")] = None,
    sector: Annotated[Optional[str], Field(description="GICS 섹터 한국어 이름(정보기술·커뮤니케이션·경기소비재·필수소비재·에너지·금융·헬스케어·산업재·소재·부동산·유틸리티)")] = None,
    theme: Annotated[Optional[str], Field(description="주제: 금리·통화정책 · 물가 · 고용·소비 · 성장·경기 · 환율·달러 · 원자재·에너지 · 유동성·신용 · 주식시장 전체 · 정책·지정학 · 업황·수요 · 실적·밸류에이션 · 기타")] = None,
    query: Annotated[Optional[str], Field(description="찾을 말")] = None,
    limit: Annotated[int, Field(ge=1, le=60)] = 20,
) -> dict:
    """경제·투자 유튜브 영상 화면의 장표(그래프·표)를 읽어 둔 것: 보이는 것(what·reading) · 영상에서 한 말(said) · 투자로 잇는 해석(meaning·chain·check·counter),
    거시 지표(macro, orchestra 지표 id) · 섹터 · 티커 · 이어진 심층 분석 회사(dossiers). 거시면 이은 지표의 영상 날 값과 지금 값(values)도."""
    from app.modules.youtube import charts as yt_ch
    r = _yt(yt_ch.listing, scope, ticker, sector, query, None, theme, False, limit, scope == "거시")
    return {"items": [{**yt_ch.brief(x), **({"values": [{k: v.get(k) for k in ("id", "name", "unit", "last", "at_video", "since_video")} for v in x.get("values") or []]}
                                           if x.get("values") else {})} for x in r["items"]],
            "counts": r["counts"], "waiting": r["waiting"]}


@mcp.tool()
def get_youtube_chart(chart_id: Annotated[int, Field(description="장표 번호")]) -> dict:
    """장표 하나 전부 (그림 주소 image_url 은 orchestra 서버 안 — 화면에서 봄)."""
    from app.modules.youtube import charts as yt_ch
    c = _yt(yt_ch.get, chart_id)
    return {**yt_ch.brief(c), "state": c["state"], "error": c.get("error"), "invest": c.get("invest"), "numbers": c.get("numbers"),
            "values": c.get("values"), "image_url": c.get("image_url"), "chart_type": c.get("chart_type")}


@mcp.tool()
def add_youtube_chart(
    note_id: Annotated[int, Field(description="유튜브 요약 번호 (search_youtube_notes 로 찾음)")],
    at: Annotated[str, Field(description="영상 시각 12:34 · 1:02:03 · 초")],
    note: Annotated[Optional[str], Field(description="이 장표에서 볼 것 (병철이 말한 것)")] = None,
    wait_s: Annotated[int, Field(ge=0, le=240, description="읽을 때까지 기다릴 초 (0 이면 넣기만). 보통 30초~2분")] = 120,
) -> dict:
    """병철이 말한 영상의 그 시각 장표를 그림으로 받아 읽게 한다 (서버 일꾼이 함 — 서버가 켜져 있어야). 같은 시각(±2초)이 있으면 다시 읽음."""
    import time as _t
    from app.modules.youtube import charts as yt_ch
    c = _yt(yt_ch.add_manual, note_id, at, note, "claude")
    end = _t.time() + wait_s
    while c["state"] in ("대기", "도는 중") and _t.time() < end:
        _t.sleep(5)
        c = yt_ch.get(c["id"])
    out = {**yt_ch.brief(c), "state": c["state"], "error": c.get("error"), "invest": c.get("invest"), "image_url": c.get("image_url")}
    if c["state"] in ("대기", "도는 중"):
        out["hint"] = "아직 읽는 중 — 조금 뒤 get_youtube_chart(id)"
    return out


@mcp.tool()
def corr_daily_history(
    basket: Annotated[str, Field(description="저장한 바구니 이름 (corr_daily_history 를 이름 없이 부르면 목록)")] = "",
    period: Annotated[Literal["3m", "1y"], Field(description="창 길이: 3m = 63거래일 · 1y = 252거래일")] = "3m",
    adjust: Annotated[Literal["raw", "beta"], Field(description="raw = 원래 수익률 · beta = 베타 보정(지수와 함께 움직이는 몫을 뺀 잔차끼리)")] = "beta",
) -> dict:
    """매일 상관계수 기록(v35, 서버가 아침 7시 뒤 하루 한 번): 평균 상관 흐름 · 1주·1달 전과 견줘 가장 많이 바뀐 짝 · 종목별 평균 상관 변화.
    병철의 계좌 묶음은 내보내지 않는다(저장한 바구니만). 과거 계산일 뿐 사라·팔라는 판단이 아니다."""
    from app.modules.finance import corr_daily as fin_cd
    ov = fin_cd.overview(include_account=False)
    out = {"baskets": [{"name": x["name"], "symbols": x["symbols"], "days": x["days"], "last_end": x["last_end"]} for x in ov["sets"]],
           "last_run": (ov["last"] or {}).get("at"), "headline": (ov["last"] or {}).get("headline")}
    if basket:
        h = _fin(fin_cd.history, f"basket:{basket}", period, adjust, 120)
        h.pop("all_movers", None)
        for m in h.get("movers") or []:
            m.pop("series", None)
        h["series"] = (h.get("series") or [])[-40:]
        out["history"] = h
    return out


@mcp.tool()
def add_youtube_channel(
    channel: Annotated[str, Field(description="채널 주소(youtube.com/@이름 · /channel/UC…) · @핸들 · 재생목록 주소 · 또는 그 채널의 영상 주소")],
    area: Annotated[YtAreaAuto, Field(description="'자동'(기본, 영상마다 닿는 분야로) 또는 늘 볼 분야")] = "자동",
    source: Annotated[Literal["videos", "streams", "all", "playlist"], Field(description="읽을 곳: videos 올린 동영상 · streams 생방송 다시보기(풀버전) · all 둘 다 · playlist 재생목록 하나")] = "videos",
    playlist: Annotated[Optional[str], Field(description="source=playlist 일 때 재생목록 번호나 주소 (list_youtube_playlists 로 찾기)")] = None,
    max_min: Annotated[int, Field(ge=0, le=1000, description="이보다 긴 영상(분)은 건너뜀, 0 = 제한 없음 (풀버전 생방송은 길어 무료 하루 8시간을 많이 씀)")] = 0,
    note: Annotated[Optional[str], Field(description="이 채널에서 특히 볼 것 (영상마다 메모로 넘어감)")] = None,
    keywords: Annotated[Optional[str], Field(description="제목에 이 말(쉼표로 여럿) 중 하나가 있을 때만 — 비우면 모두")] = None,
    skip_shorts: Annotated[bool, Field(description="쇼츠는 빼기")] = True,
    per_check: Annotated[int, Field(ge=1, le=5, description="한 번 확인(3시간마다)에 최대 몇 편")] = 2,
    backfill: Annotated[int, Field(ge=0, le=5, description="구독하면서 최근 몇 편은 바로 요약할까")] = 1,
) -> dict:
    """유튜브 채널 구독 — 서버가 3시간마다 채널 피드를 보고 새 영상을 Gemini 요약 대기열에 넣는다. 병철이 채널을 지정해 자동 정리를 부탁할 때."""
    from app.modules.youtube import channels as ych
    r = _yt(ych.add, channel, area, note, keywords, skip_shorts, per_check, backfill, source, playlist, max_min)
    return {k: r.get(k) for k in ("id", "title", "channel_id", "url", "source_label", "playlist_title", "area", "note", "keywords", "skip_shorts",
                                  "max_min", "per_check", "counts", "down")}


@mcp.tool()
def list_youtube_playlists(channel: Annotated[str, Field(description="채널 주소 · @핸들")]) -> dict:
    """채널의 재생목록 목록 — 특정 재생목록만 구독할 때(add_youtube_channel source=playlist)."""
    from app.modules.youtube import channels as ych
    return _yt(ych.playlists, channel)


@mcp.tool()
def add_youtube_lens(
    note_id: Annotated[int, Field(description="유튜브 요약 번호")],
    area: Annotated[YtArea, Field(description="이 분야의 눈으로도 깊게 보기")],
) -> dict:
    """영상 하나를 다른 분야 렌즈로도 보게 한다 (글만 읽고 생각 — 영상 한도 안 씀, 서버 일꾼이 1분 안팎)."""
    from app.modules.youtube import lenses as yl
    r = _yt(yl.ensure, note_id, area)
    return {"lens_id": r["id"], "area": r["area"], "state": r["state"], "depth": r["depth"]}


@mcp.tool()
def deepen_youtube_lens(
    note_id: Annotated[int, Field(description="유튜브 요약 번호")],
    area: Annotated[YtArea, Field(description="어느 분야 렌즈를")],
    focus: Annotated[Optional[str], Field(description="이번 층에서 파고들 물음 (비우면 앞 층의 가장 약하거나 중요한 고리)")] = None,
) -> dict:
    """분야 렌즈를 한 층 더 깊게 (전제 의심 → 2·3차 효과 → 증거 → 다른 분야와 연결 → 다음 질문). 최대 6층."""
    from app.modules.youtube import lenses as yl
    r = _yt(yl.deepen, note_id, area, focus)
    return {"lens_id": r["id"], "area": r["area"], "state": r["state"], "next_depth": r["depth"] + 1}


@mcp.tool()
def list_youtube_channels(area: Annotated[Optional[YtArea], Field(description="분야로 거르기")] = None) -> dict:
    """구독한 유튜브 채널 목록 (마지막 확인·넣은 영상 수·요약 완료 수)."""
    from app.modules.youtube import channels as ych
    r = _yt(ych.listing, area)
    return {"every_h": r["every_h"], "daily_max": r["daily_max"], "today": r["today"],
            "items": [{k: x.get(k) for k in ("id", "title", "url", "source_label", "playlist_title", "area", "note", "keywords", "max_min", "enabled",
                                             "last_check", "last_error", "counts", "done")}
                      for x in r["items"]]}


def _server_watchdog() -> None:
    """서버 지킴이 (v30.9, 2026-10-14 서버가 6시간 꺼져 영화 게시물이 멈췄던 일): 데스크톱 앱이 켜져 있는 동안(이 MCP 프로세스)
    5분마다 웹 서버(127.0.0.1:8000)를 보고, 꺼져 있으면 켠다. stop.bat 으로 일부러 끈 때(data\\server_off)와
    업데이트 적용 중(update_result 의 state '도는 중')에는 켜지 않는다. 끄기: .env ORCHESTRA_SERVER_WATCHDOG=0"""
    import os
    import threading
    import time as _t

    root = Path(__file__).resolve().parents[1]

    def loop() -> None:
        _t.sleep(60)
        while True:
            try:
                if (os.environ.get("ORCHESTRA_SERVER_WATCHDOG") or "").strip() != "0" and not (root / "data" / "server_off").exists():
                    u = _updater()
                    busy = False
                    res = root / "data" / "update_result.json"
                    if res.exists():
                        try:
                            busy = json.loads(res.read_text(encoding="utf-8")).get("state") == "도는 중"
                        except ValueError:
                            busy = False
                    mark = root / "data" / "watchdog_last"
                    recent = mark.exists() and _t.time() - mark.stat().st_mtime < 180   # 다른 MCP 프로세스의 지킴이가 막 켰음
                    if not busy and not recent and not u.server_up(3) and not u.server_up(5):
                        mark.write_text(_t.strftime("%Y-%m-%d %H:%M:%S"), encoding="utf-8")
                        u.log("[서버 지킴이] 웹 서버가 꺼져 있어 켭니다")
                        r = u.restart_server()
                        u.log(f"[서버 지킴이] {json.dumps(r, ensure_ascii=False)}")
            except Exception as e:   # noqa: BLE001 — 지킴이는 MCP 를 멈추지 않는다
                try:
                    _updater().log(f"[서버 지킴이] 오류 {type(e).__name__}: {str(e)[:200]}")
                except Exception:   # noqa: BLE001
                    pass
            _t.sleep(300)

    threading.Thread(target=loop, daemon=True, name="server-watchdog").start()


if __name__ == "__main__":
    load_dotenv(Path(__file__).resolve().parents[1] / ".env")  # 인스타그램 API 설정 등
    init_db()
    _server_watchdog()
    mcp.run("stdio")
