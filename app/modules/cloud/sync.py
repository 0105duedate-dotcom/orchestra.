"""DB 스냅숏 올리기·받아서 되살리기 + 이 기계의 동기화 상태 파일 + 무료 몫 장부.

- 스냅숏: SQLite 백업 API 로 '쓰는 중에도 깨지지 않는' 사본을 떠서 gzip → GCS `db/orchestra.db.gz`.
- 되살리기: 받아서 풀고 → 무결성 확인(quick_check) → 지금 DB 를 data/backups/cloud_before_*.db.gz 로 남긴 뒤
  → 백업 API 로 살아 있는 DB 에 덮어씀 (서버가 켜진 채로도 안전) → init_db() 로 표 판 맞춤.
- 상태 파일 data/orchestra_cloud_state.json 은 DB 밖에 둔다 (DB 를 되살려도 '어디까지 받았나'가 지워지지 않게).
- 무료 몫(GCP Always Free — Cloud Storage: 미국 리전 5GB · 쓰기(A) 5,000회/월 · 읽기(B) 50,000회/월 · 북미→밖 100GB/월)을
  달마다 셈. 쓰기 횟수가 CLOUD_MONTH_OPS_A 를 넘으면 정기 올리기를 6시간에 한 번으로 늦추고, 받은 양이 CLOUD_MONTH_DOWN_GB 를 넘으면 경고.
"""
from __future__ import annotations

import gzip
import json
import os
import shutil
import sqlite3
import tempfile
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Optional

from app.core import db

SNAP = "db/orchestra.db.gz"
_lock = threading.Lock()


def _f(env: str, default: float) -> float:
    try:
        return float(os.environ.get(env) or default)
    except ValueError:
        return default


# ---------------------------------------------------------------- 상태 파일
def state_path() -> Path:
    p = Path(db.DB_PATH)
    return p.with_name(p.stem + "_cloud_state.json")   # data/orchestra_cloud_state.json (DB 파일마다 따로)


def load_state() -> dict:
    try:
        return json.loads(state_path().read_text(encoding="utf-8"))
    except Exception:   # noqa: BLE001
        return {}


def save_state(st: dict) -> None:
    p = state_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, p)


def update_state(**kw) -> dict:
    with _lock:
        st = load_state()
        st.update(kw)
        save_state(st)
        return st


# ---------------------------------------------------------------- 무료 몫 장부
def count(ops_a: int = 0, ops_b: int = 0, up: int = 0, down: int = 0) -> dict:
    with _lock:
        st = load_state()
        month = datetime.now().strftime("%Y-%m")
        u = st.get("usage") or {}
        if u.get("month") != month:
            u = {"month": month, "ops_a": 0, "ops_b": 0, "up_bytes": 0, "down_bytes": 0}
        u["ops_a"] += ops_a
        u["ops_b"] += ops_b
        u["up_bytes"] += up
        u["down_bytes"] += down
        st["usage"] = u
        save_state(st)
        return u


def usage() -> dict:
    u = dict(load_state().get("usage") or {})
    if u.get("month") != datetime.now().strftime("%Y-%m"):
        u = {"month": datetime.now().strftime("%Y-%m"), "ops_a": 0, "ops_b": 0, "up_bytes": 0, "down_bytes": 0}
    caps = {"ops_a": int(_f("CLOUD_MONTH_OPS_A", 4000)), "down_gb": _f("CLOUD_MONTH_DOWN_GB", 20.0)}
    u["caps"] = caps
    u["ops_a_over"] = u["ops_a"] >= caps["ops_a"]
    u["down_over"] = u["down_bytes"] >= caps["down_gb"] * 1024 ** 3
    return u


# ---------------------------------------------------------------- DB 가 바뀌었나
def db_mtime() -> int:
    """DB(+WAL) 파일의 마지막 수정 시각 (나노초)."""
    p = Path(db.DB_PATH)
    m = 0
    for q in (p, p.with_name(p.name + "-wal")):
        try:
            m = max(m, q.stat().st_mtime_ns)
        except OSError:
            pass
    return m


def db_changed() -> bool:
    return db_mtime() > int(load_state().get("pushed_mtime") or 0)


# ---------------------------------------------------------------- 스냅숏
def make_snapshot(dest_gz: Path) -> int:
    """살아 있는 DB → gzip 사본. 사본 크기(바이트)."""
    with tempfile.TemporaryDirectory(prefix="orch_snap_") as td:
        raw = Path(td) / "snap.db"
        src = db.get_conn()
        dst = sqlite3.connect(raw)
        try:
            src.backup(dst)
        finally:
            dst.close()
            src.close()
        with open(raw, "rb") as fi, gzip.open(dest_gz, "wb", compresslevel=6) as fo:
            shutil.copyfileobj(fi, fo, 1 << 20)
    return Path(dest_gz).stat().st_size


def push(backend, seq: int, by: str) -> dict:
    """스냅숏을 올린다 (임대를 쥔 쪽만 부를 것). 임대의 seq 올리기는 부른 쪽(bridge)이 한다."""
    mt = db_mtime()
    with tempfile.TemporaryDirectory(prefix="orch_push_") as td:
        gz = Path(td) / "snap.db.gz"
        size = make_snapshot(gz)
        backend.upload(SNAP, gz)
    count(ops_a=1, up=size)
    now = time.time()
    update_state(pushed_mtime=mt, last_push_at=now, seq=seq, last_push={"at": _iso(now), "bytes": size, "seq": seq, "by": by})
    return {"bytes": size, "seq": seq}


def _quick_check(path: Path) -> None:
    c = sqlite3.connect(path)
    try:
        r = c.execute("PRAGMA quick_check").fetchone()
        if not r or r[0] != "ok":
            raise ValueError(f"받은 DB 가 깨짐: {r[0] if r else '?'}")
        c.execute("SELECT count(*) FROM sqlite_master").fetchone()
    finally:
        c.close()


def backup_current(tag: str = "cloud_before") -> Optional[Path]:
    """되살리기 전에 지금 DB 를 gzip 으로 남김. 이 종류(cloud_before_*)만 CLOUD_KEEP_BACKUPS(기본 3)개 넘으면 오래된 것부터 정리."""
    p = Path(db.DB_PATH)
    if not p.exists():
        return None
    bdir = p.parent / "backups"
    bdir.mkdir(parents=True, exist_ok=True)
    out = bdir / f"{tag}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.db.gz"
    make_snapshot(out)
    keep = max(1, int(_f("CLOUD_KEEP_BACKUPS", 3)))
    olds = sorted(bdir.glob(f"{tag}_*.db.gz"))
    for q in olds[:-keep]:
        try:
            q.unlink()
        except OSError:
            pass
    return out


def restore(backend, seq: int) -> dict:
    """GCS 스냅숏 → 살아 있는 DB. 실패하면 지금 DB 는 그대로 (예외)."""
    with tempfile.TemporaryDirectory(prefix="orch_pull_") as td:
        gz = Path(td) / "snap.db.gz"
        raw = Path(td) / "snap.db"
        n = backend.download(SNAP, gz)
        count(ops_b=1, down=n)
        with gzip.open(gz, "rb") as fi, open(raw, "wb") as fo:
            shutil.copyfileobj(fi, fo, 1 << 20)
        _quick_check(raw)
        local_newer = db_changed() and bool(load_state().get("pushed_mtime"))
        bk = backup_current()
        src = sqlite3.connect(raw)
        dst = db.get_conn()
        try:
            src.backup(dst)
        finally:
            dst.close()
            src.close()
    db.init_db()   # 오래된 판의 스냅숏이면 마이그레이션
    now = time.time()
    update_state(seq=seq, pushed_mtime=db_mtime(), last_pull_at=now,
                 last_pull={"at": _iso(now), "bytes": n, "seq": seq, "backup": bk.name if bk else None,
                            "local_changes_kept_in_backup": local_newer})
    return {"bytes": n, "seq": seq, "backup": str(bk) if bk else None, "local_newer": local_newer}


def _iso(t: float) -> str:
    return datetime.fromtimestamp(t).strftime("%Y-%m-%d %H:%M:%S")
