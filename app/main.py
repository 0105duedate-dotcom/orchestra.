"""FastAPI 시작점.

실행 (C:\\orchestra 에서):
    .venv\\Scripts\\python -m uvicorn app.main:app --reload
"""
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal, Optional

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.core import memory
from app.core.db import ROOT_DIR, init_db

load_dotenv(ROOT_DIR / ".env")

STATIC_DIR = Path(__file__).resolve().parent / "static"


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    yield


app = FastAPI(title="orchestra", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


class NoteIn(BaseModel):
    who: Literal["byeong", "claude", "meta"]
    kind: Literal["질문", "제안", "결정", "반박", "메모", "결론", "수집"]
    body: str = Field(min_length=1)
    stage: Optional[str] = None
    basis: Optional[str] = None
    replies_to: Optional[int] = None


class Note(NoteIn):
    id: int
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
def read_notes():
    return memory.list_notes()
