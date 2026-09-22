"""기억 저장소 읽기/쓰기 함수."""
from typing import Optional

from app.core.db import get_conn


def add_note(
    who: str,
    kind: str,
    body: str,
    stage: Optional[str] = None,
    basis: Optional[str] = None,
    replies_to: Optional[int] = None,
) -> dict:
    conn = get_conn()
    try:
        with conn:
            cur = conn.execute(
                "INSERT INTO notes (who, kind, stage, body, basis, replies_to) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (who, kind, stage, body, basis, replies_to),
            )
        row = conn.execute("SELECT * FROM notes WHERE id = ?", (cur.lastrowid,)).fetchone()
        return dict(row)
    finally:
        conn.close()


def get_note(note_id: int) -> Optional[dict]:
    conn = get_conn()
    try:
        row = conn.execute("SELECT * FROM notes WHERE id = ?", (note_id,)).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def list_notes() -> list[dict]:
    conn = get_conn()
    try:
        rows = conn.execute("SELECT * FROM notes ORDER BY id DESC").fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()
