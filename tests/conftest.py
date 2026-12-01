"""pytest 공통 설정 — 실제 data/orchestra.db 를 절대 건드리지 않게 임시 SQLite 파일을 쓴다."""
import os
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# app 을 import 하기 전에 DB 경로를 임시 파일로 돌린다 (app/core/db.py 가 ORCHESTRA_DB 를 읽음).
_SESSION_DIR = Path(tempfile.mkdtemp(prefix="orchestra_test_"))
os.environ["ORCHESTRA_DB"] = str(_SESSION_DIR / "session.db")

REAL_DB = ROOT / "data" / "orchestra.db"


@pytest.fixture(autouse=True)
def temp_db(tmp_path, monkeypatch):
    """테스트마다 새 빈 DB 파일."""
    from app.core import db

    path = tmp_path / "test.db"
    monkeypatch.setattr(db, "DB_PATH", path)
    assert path.resolve() != REAL_DB.resolve()
    yield path
