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

SCHEMA_VERSION = 3

# 문제 정의 모듈(5단계)
PROBLEM_STATUS = ("후보", "보류", "채택", "기각")
GRADE_VALUES = ("○", "△", "✕")
# 보험가능성 다섯 요건: (키, 화면 이름)
INSURABILITY_CRITERIA = (
    ("homogeneous", "다수의 동질적 위험"),
    ("fortuitous", "우연성"),
    ("measurable", "측정 가능성"),
    ("non_catastrophic", "비파국성"),
    ("affordable", "보험료 감당 가능성"),
)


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


def _migrate_to_3(conn: sqlite3.Connection) -> None:
    """5단계 문제 정의 모듈: problems, insurability 테이블 추가. 기존 notes 는 건드리지 않는다."""
    conn.execute(f"""
CREATE TABLE IF NOT EXISTS problems (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    title           TEXT NOT NULL CHECK (length(trim(title)) > 0),
    victim          TEXT,   -- 누가 피해를 입나
    loss            TEXT,   -- 무엇을 잃나
    freq_severity   TEXT,   -- 빈도·심도 메모
    cost_bearer     TEXT,   -- 지금 누가 비용을 부담하나
    why_unsolved    TEXT,   -- 왜 시장이 안 풀었나
    sources         TEXT NOT NULL DEFAULT '[]',  -- 출처 링크 목록 (JSON 배열)
    status          TEXT NOT NULL DEFAULT '후보' CHECK (status IN ({_in_list(PROBLEM_STATUS)})),
    created_by      TEXT NOT NULL CHECK (created_by IN ({_in_list(WHO_VALUES)})),
    decision_note_id INTEGER REFERENCES notes(id),  -- 마지막 결정 기록
    created_at      TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    updated_at      TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
)""")
    keys = _in_list(tuple(k for k, _ in INSURABILITY_CRITERIA))
    conn.execute(f"""
CREATE TABLE IF NOT EXISTS insurability (
    problem_id  INTEGER NOT NULL REFERENCES problems(id),
    criterion   TEXT NOT NULL CHECK (criterion IN ({keys})),
    grade       TEXT NOT NULL CHECK (grade IN ({_in_list(GRADE_VALUES)})),
    memo        TEXT,
    updated_at  TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    PRIMARY KEY (problem_id, criterion)
)""")


MIGRATIONS = {2: _migrate_to_2, 3: _migrate_to_3}


def _backup(db_path: Path, from_version: int) -> Path:
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    dest = BACKUP_DIR / f"{db_path.stem}-v{from_version}-{stamp}.db"
    shutil.copy2(db_path, dest)
    return dest


def init_db(db_path: Path | None = None) -> None:
    """DB를 최신 스키마로 맞춘다.

    웹 서버와 MCP 서버가 거의 동시에 켜질 수 있으므로, 쓰기 잠금(BEGIN IMMEDIATE)을 잡은 뒤
    버전을 다시 읽어 이미 다른 쪽이 올려 놓았으면 아무것도 하지 않는다.
    """
    db_path = db_path or DB_PATH
    fresh = not db_path.exists()
    conn = get_conn(db_path)
    conn.isolation_level = None  # 트랜잭션을 직접 연다
    try:
        if conn.execute("PRAGMA user_version").fetchone()[0] >= SCHEMA_VERSION:
            return
        # 테이블을 다시 만드는 동안 외래키 검사를 끄고, 끝난 뒤 깨진 참조가 없는지 확인한다.
        conn.execute("PRAGMA foreign_keys = OFF")
        conn.execute("BEGIN IMMEDIATE")
        try:
            has_notes = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'notes'"
            ).fetchone()
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            if not has_notes:
                conn.execute(notes_ddl())
                version = 2  # notes_ddl 은 v2 모양이다
            else:
                # 버전 기록 이전에 만들어진 DB 는 v1 로 본다.
                version = version or 1
            if version >= SCHEMA_VERSION:
                conn.execute("COMMIT")
                return
            if has_notes and not fresh:
                _backup(db_path, version)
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
