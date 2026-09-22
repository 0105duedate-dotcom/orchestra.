"""SQLite 연결과 스키마."""
import sqlite3
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT_DIR / "data"
DB_PATH = DATA_DIR / "orchestra.db"

WHO_VALUES = ("byeong", "claude", "meta")
KIND_VALUES = ("질문", "제안", "결정", "반박", "메모")

SCHEMA = f"""
CREATE TABLE IF NOT EXISTS notes (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    who         TEXT NOT NULL CHECK (who IN ({", ".join(f"'{v}'" for v in WHO_VALUES)})),
    kind        TEXT NOT NULL CHECK (kind IN ({", ".join(f"'{v}'" for v in KIND_VALUES)})),
    stage       TEXT,
    body        TEXT NOT NULL CHECK (length(trim(body)) > 0),
    basis       TEXT,
    replies_to  INTEGER REFERENCES notes(id),
    created_at  TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);
"""


def get_conn() -> sqlite3.Connection:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db() -> None:
    with get_conn() as conn:
        conn.executescript(SCHEMA)
