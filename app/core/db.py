"""SQLite 연결과 스키마.

스키마 버전은 PRAGMA user_version 에 기록한다.
스키마를 바꿀 때는 SCHEMA_VERSION 을 올리고 MIGRATIONS 에 함수를 추가한다.
"""
import os
import shutil
import sqlite3
from datetime import datetime
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT_DIR / "data"
# 테스트할 때 ORCHESTRA_DB 환경변수로 다른 DB 파일을 쓸 수 있다.
DB_PATH = Path(os.environ.get("ORCHESTRA_DB") or DATA_DIR / "orchestra.db")
BACKUP_DIR = DB_PATH.parent / "backups"

WHO_VALUES = ("byeong", "claude", "meta")
KIND_VALUES = ("질문", "제안", "결정", "반박", "메모", "결론", "수집")

SCHEMA_VERSION = 2


def _in_list(values: tuple) -> str:
    return ", ".join(f"'{v}'" for v in values)


def notes_ddl(table: str = "notes") -> str:
    return f"""
CREATE TABLE {table} (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    who         TEXT NOT NULL CHECK (who IN ({_in_list(WHO_VALUES)})),
    kind        TEXT NOT NULL CHECK (kind IN ({_in_list(KIND_VALUES)})),
    stage       TEXT,
    body        TEXT NOT NULL CHECK (length(trim(body)) > 0),
    basis       TEXT,
    replies_to  INTEGER REFERENCES notes(id),
    created_at  TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);
"""


def get_conn(db_path: Path | None = None) -> sqlite3.Connection:
    db_path = db_path or DB_PATH
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


# ---------------------------------------------------------------- migrations

def _migrate_to_2(conn: sqlite3.Connection) -> None:
    """kind 에 '결론', '수집' 추가. SQLite 는 CHECK 를 수정할 수 없어 테이블을 다시 만든다."""
    cols = "id, who, kind, stage, body, basis, replies_to, created_at"
    conn.execute(notes_ddl("notes_new"))
    conn.execute(f"INSERT INTO notes_new ({cols}) SELECT {cols} FROM notes")
    # AUTOINCREMENT 카운터를 그대로 이어받아 삭제된 id 가 재사용되지 않게 한다.
    seq = conn.execute("SELECT seq FROM sqlite_sequence WHERE name = 'notes'").fetchone()
    conn.execute("DROP TABLE notes")
    conn.execute("ALTER TABLE notes_new RENAME TO notes")
    if seq is not None:
        conn.execute("UPDATE sqlite_sequence SET seq = ? WHERE name = 'notes'", (seq[0],))


MIGRATIONS = {2: _migrate_to_2}


def _backup(db_path: Path, from_version: int) -> Path:
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    dest = BACKUP_DIR / f"{db_path.stem}-v{from_version}-{stamp}.db"
    shutil.copy2(db_path, dest)
    return dest


def init_db(db_path: Path | None = None) -> None:
    db_path = db_path or DB_PATH
    conn = get_conn(db_path)
    try:
        has_notes = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'notes'"
        ).fetchone()
        version = conn.execute("PRAGMA user_version").fetchone()[0]

        if not has_notes:
            with conn:
                conn.execute(notes_ddl())
                conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
            return

        # 버전 기록 이전에 만들어진 DB 는 v1 로 본다.
        version = version or 1
        if version >= SCHEMA_VERSION:
            return

        _backup(db_path, version)
        # 테이블을 다시 만드는 동안 외래키 검사를 끄고, 끝난 뒤 깨진 참조가 없는지 확인한다.
        conn.execute("PRAGMA foreign_keys = OFF")
        conn.execute("BEGIN")
        try:
            for v in range(version + 1, SCHEMA_VERSION + 1):
                MIGRATIONS[v](conn)
            broken = conn.execute("PRAGMA foreign_key_check").fetchall()
            if broken:
                raise RuntimeError(f"마이그레이션 후 외래키 오류: {[tuple(r) for r in broken]}")
            conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
        finally:
            conn.execute("PRAGMA foreign_keys = ON")
    finally:
        conn.close()
