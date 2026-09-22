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
    return FileResponse(STATIC_DIR / "index.html")


@app.post("/api/notes", response_model=Note, status_code=201)
def create_note(note: NoteIn):
    if not note.body.strip():
        raise HTTPException(400, "body는 비어 있을 수 없습니다.")
    if note.replies_to is not None and memory.get_note(note.replies_to) is None:
        raise HTTPException(400, f"replies_to={note.replies_to} note가 없습니다.")
    return memory.add_note(**note.model_dump())


@app.get("/api/notes", response_model=list[Note])
def read_notes():
    return memory.list_notes()
