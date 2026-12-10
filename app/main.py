"""FastAPI 시작점.

실행 (C:\\orchestra 에서):
    .venv\\Scripts\\python -m uvicorn app.main:app --reload
"""
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal, Optional

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.core import memory
from app.core.db import KIND_VALUES, ROOT_DIR, WHO_VALUES, init_db
from app.modules.ackman.router import router as ackman_router
from app.modules.chat import store as chat_store
from app.modules.chat.router import router as chat_router
from app.modules.cloud import bridge as cloud_bridge
from app.modules.cloud.router import router as cloud_router
from app.modules.dashboard.router import router as dashboard_router
from app.modules.evidence.router import router as evidence_router
from app.modules.judgment.router import router as judgment_router
from app.modules.finance import scheduler as finance_scheduler
from app.modules.finance.router import router as finance_router
from app.modules.insurance.router import router as insurance_router
from app.modules.muse.router import router as muse_router
from app.modules.problem.router import router as problem_router
from app.modules.reference import essay_scheduler
from app.modules.reference import watcher as inbox_watcher
from app.modules.reference.router import router as reference_router
from app.modules.youtube import worker as yt_worker
from app.modules.youtube.router import router as youtube_router

load_dotenv(ROOT_DIR / ".env")

STATIC_DIR = Path(__file__).resolve().parent / "static"


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    try:   # v69.2 상장한 회사의 옛 임시 이름표(ANTHROPIC → ANT)를 진짜 티커로
        from app.modules.finance import store as fin_store
        fin_store.migrate_renamed_tickers()
    except Exception:   # noqa: BLE001 — 서버 켜기를 막지 않음
        pass
    cloud_bridge.start()  # v62 노트북↔클라우드 워커 교대 (.env ORCHESTRA_CLOUD_ROLE=bridge 일 때만, 기본 local 은 아무것도 안 함)
    from app.core import awake
    awake.start()  # v54 노트북이 새벽에 잠들어 아침 위폴 생방송을 놓치지 않게 (.env ORCHESTRA_KEEP_AWAKE=0 이면 꺼짐)
    chat_store.orphan_runs()  # 서버가 꺼지며 끊긴 대화 답은 '실패'로 정리
    inbox_watcher.start()  # inbox 자동 가져오기 (.env ORCHESTRA_AUTO_IMPORT=0 이면 꺼짐)
    finance_scheduler.start()  # 금융 자료 하루 한 번 (.env ORCHESTRA_FIN_AUTO=0 이면 꺼짐)
    from app.modules.chat import probe as ai_probe
    ai_probe.start_background()  # v22 무료 모델 미리 시험 (켤 때 + 6시간마다, 모델마다 하루 한 번) → 안 되는 모델은 드러냄
    essay_scheduler.start()  # 영어 에세이 공장 하루 한 번 (v21, .env ORCHESTRA_ESSAY_AUTO=0 이면 꺼짐)
    yt_worker.start()  # 유튜브 요약 일꾼 (v29, .env ORCHESTRA_YT_AUTO=0 이면 꺼짐)
    from app.modules.evidence import ib_collect
    from app.modules.insurance import collect as ins_tech
    ins_tech.start()  # v64 신기술 위험 보험 레이더 (.env INS_TECH_HOURS=0 이면 꺼짐, 기본 24시간)
    ib_collect.start()  # v59 IB 리서치·인용 레이더·inbox → 근거 카드 (.env IB_COLLECT_HOURS=0 이면 꺼짐, 기본 6시간)
    from app.modules.ackman import collect as ackman_collect
    ackman_collect.start()  # v65 에크먼 코퍼스 시드 + SEC·뉴스·유튜브·inbox (.env ACKMAN_COLLECT_HOURS=0 이면 꺼짐, 기본 6시간마다 확인)
    yield
    cloud_bridge.stop()  # 쥐고 있었으면 마지막 스냅숏 올리고 임대 놓기
    ib_collect.stop()
    from app.modules.ackman import collect as ackman_collect
    ackman_collect.stop()
    from app.modules.insurance import collect as ins_tech
    ins_tech.stop()
    awake.stop()
    yt_worker.stop()
    essay_scheduler.stop()
    finance_scheduler.stop()
    inbox_watcher.stop()


app = FastAPI(title="orchestra", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
app.include_router(problem_router)  # 5단계 문제 정의
app.include_router(reference_router)  # 레퍼런스
app.include_router(finance_router)  # 6단계 금융
app.include_router(dashboard_router)  # 대시보드
app.include_router(chat_router)  # Claude 대화창 (v17)
app.include_router(judgment_router)  # 판단 사슬 (v18)
app.include_router(youtube_router)  # 유튜브 요약 (v29)
app.include_router(evidence_router)  # 근거 카드·헬스 로그 (v59)
app.include_router(cloud_router)  # 클라우드 워커 교대 (v62)
app.include_router(insurance_router)  # 신기술 위험 보험 레이더 (v64)
app.include_router(ackman_router)  # 빌 에크먼 애널리스트 (v65)
app.include_router(muse_router)  # 뮤즈 채널 muse.links (v78)


@app.middleware("http")
async def no_cache_static(request: Request, call_next):
    # 화면 파일(js/css)을 고친 뒤 브라우저가 예전 사본을 쓰지 않게 매번 확인시킨다.
    response = await call_next(request)
    if request.url.path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-cache"
    return response


class NoteIn(BaseModel):
    who: Literal["byeong", "claude", "meta"]
    kind: Literal["질문", "제안", "결정", "반박", "메모", "결론", "수집"]
    body: str = Field(min_length=1)
    stage: Optional[str] = None
    basis: Optional[str] = None
    replies_to: Optional[int] = None


class Note(BaseModel):
    """읽기용 — v19 부터 who 에 다른 회사 모델 이름표('ai:회사/모델')도 온다."""
    id: int
    who: str
    kind: str
    body: str
    stage: Optional[str] = None
    basis: Optional[str] = None
    replies_to: Optional[int] = None
    created_at: str


@app.get("/", include_in_schema=False)
def index():
    # 화면을 고친 뒤 브라우저가 예전 index.html 을 캐시에서 쓰지 않게 한다.
    return FileResponse(STATIC_DIR / "index.html", headers={"Cache-Control": "no-cache"})


@app.post("/api/notes", response_model=Note, status_code=201)
def create_note(note: NoteIn):
    try:
        return memory.add_note(**note.model_dump())
    except memory.NoteRuleError as e:
        raise HTTPException(400, str(e))


@app.get("/api/notes", response_model=list[Note])
def read_notes(
    who: Optional[str] = None,
    kind: Optional[str] = None,
    stage: Optional[str] = None,
    keyword: Optional[str] = None,
    limit: Optional[int] = Query(None, ge=1),
):
    """조건 없이 부르면 전체 목록(최신순). 조건을 주면 모두 만족하는 note만."""
    return memory.search_notes(
        who=who or None, kind=kind or None, stage=stage or None,
        keyword=keyword or None, limit=limit,
    )


@app.get("/api/notes/{note_id}/thread", response_model=list[Note])
def read_thread(note_id: int):
    """note_id가 속한 대화 묶음 전체 (MCP get_thread와 같은 로직)."""
    thread = memory.get_thread(note_id)
    if not thread:
        raise HTTPException(404, f"id={note_id} 인 note가 없습니다.")
    return thread


@app.get("/api/meta")
def read_meta():
    """화면 드롭다운에 쓰는 선택지."""
    return {"who": list(WHO_VALUES), "who_filter": [*WHO_VALUES, "ai"], "kind": list(KIND_VALUES), "stage": memory.list_stages()}
