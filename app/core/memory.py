"""기억 저장소 읽기/쓰기 함수."""
from typing import Optional

from app.core import authors
from app.core.db import get_conn


class NoteRuleError(ValueError):
    """기억 저장소 규칙 위반. API는 400, MCP는 도구 오류로 돌려준다."""


def check_note_rules(who: str, kind: str, body: str) -> None:
    """모든 쓰기 경로(API, MCP, 모듈)가 거치는 규칙 검사."""
    if not body or not body.strip():
        raise NoteRuleError("body는 비어 있을 수 없습니다.")
    if not authors.valid(who):
        raise NoteRuleError(f"who 는 byeong·claude·meta 또는 다른 모델 이름표(ai:회사/모델)여야 합니다: {who}")
    if kind == "결정" and who != "byeong":
        raise NoteRuleError("kind='결정'은 사용자(byeong)만 기록할 수 있습니다.")
    if who == "meta" and kind != "수집":
        raise NoteRuleError("meta는 수집 전용입니다. kind='수집'만 기록할 수 있습니다.")


def add_note(
    who: str,
    kind: str,
    body: str,
    stage: Optional[str] = None,
    basis: Optional[str] = None,
    replies_to: Optional[int] = None,
) -> dict:
    check_note_rules(who, kind, body)
    if replies_to is not None and get_note(replies_to) is None:
        raise NoteRuleError(f"replies_to={replies_to} 인 note가 없습니다.")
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


# stage 로 쓰는 모듈 이름. 화면 드롭다운의 기본 선택지.
STAGES = ("전체", "기억저장소", "문제정의", "금융", "레퍼런스", "보험")


def list_stages() -> list[str]:
    """기본 stage 목록 + DB에 이미 쓰인 다른 stage(자유 텍스트라 있을 수 있다)."""
    conn = get_conn()
    try:
        used = [r[0] for r in conn.execute(
            "SELECT DISTINCT stage FROM notes WHERE stage IS NOT NULL AND trim(stage) != '' ORDER BY stage"
        )]
    finally:
        conn.close()
    return list(STAGES) + [s for s in used if s not in STAGES]


def list_notes() -> list[dict]:
    conn = get_conn()
    try:
        rows = conn.execute("SELECT * FROM notes ORDER BY id DESC").fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def search_notes(
    stage: Optional[str] = None,
    who: Optional[str] = None,
    kind: Optional[str] = None,
    keyword: Optional[str] = None,
    limit: Optional[int] = 20,
) -> list[dict]:
    """조건에 맞는 note를 최신순으로. keyword는 body와 basis에서 찾는다. limit=None 이면 전부."""
    where, params = [], []
    for col, val in (("stage", stage), ("who", who), ("kind", kind)):
        if val is None:
            continue
        if col == "who" and val in ("ai", "ai:"):   # 다른 회사 모델 전부 (v19 이름표 'ai:회사/모델')
            where.append("who LIKE 'ai:%'")
            continue
        where.append(f"{col} = ?")
        params.append(val)
    if keyword:
        escaped = keyword.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        where.append("(body LIKE ? ESCAPE '\\' OR basis LIKE ? ESCAPE '\\')")
        params += [f"%{escaped}%"] * 2
    sql = "SELECT * FROM notes"
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY id DESC LIMIT ?"
    params.append(-1 if limit is None else limit)  # SQLite 에서 LIMIT -1 은 제한 없음

    conn = get_conn()
    try:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]
    finally:
        conn.close()


def get_thread(note_id: int) -> list[dict]:
    """note_id가 속한 대화 묶음 전체(맨 처음 note와 그 아래 모든 답글)를 id순으로.

    note가 없으면 빈 목록.
    """
    conn = get_conn()
    try:
        row = conn.execute("SELECT * FROM notes WHERE id = ?", (note_id,)).fetchone()
        if row is None:
            return []
        # 위로 올라가 맨 처음 note를 찾는다.
        seen = {row["id"]}
        while row["replies_to"] is not None and row["replies_to"] not in seen:
            parent = conn.execute("SELECT * FROM notes WHERE id = ?", (row["replies_to"],)).fetchone()
            if parent is None:
                break
            row = parent
            seen.add(row["id"])
        # 아래로 내려가 모든 답글을 모은다.
        thread = {row["id"]: dict(row)}
        frontier = [row["id"]]
        while frontier:
            marks = ",".join("?" * len(frontier))
            children = conn.execute(
                f"SELECT * FROM notes WHERE replies_to IN ({marks})", frontier
            ).fetchall()
            frontier = [c["id"] for c in children if c["id"] not in thread]
            thread.update({c["id"]: dict(c) for c in children})
        return [thread[i] for i in sorted(thread)]
    finally:
        conn.close()
