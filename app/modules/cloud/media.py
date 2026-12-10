"""장표 그림 동기화 (v66) — DB 스냅숏에는 그림 파일이 없다 (유튜브 장표 data/yt_charts · 공식 기관 그림 data/macro_imgs).

노트북이 스냅숏을 올릴 때 최근 CLOUD_MEDIA_DAYS(기본 7)일 안에 생긴 장표 그림 중 아직 안 올린 것만 저장소 media/ 에 올리고,
클라우드(VM 워커 · Cloud Run Job)가 스냅숏을 받은 뒤 같은 기간 그림 중 없는 것만 받는다 → 클라우드에서 만든 아침 신문에도 장표가 실린다.
저장소에 무엇이 있는지는 목록 파일 media/index.json {상대 경로: 바이트} 하나로 안다 (GCS 목록 읽기를 따로 쓰지 않음).
실패해도 예외를 던지지 않는다 — 그림 없이도 신문은 나온다 (health_log 'cloud.media').
"""
from __future__ import annotations

import json
import os
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

from app.core import db as core_db
from app.modules.cloud import sync

INDEX = "media/index.json"
# (표, 그림 칸, 날짜 칸, data/ 아래 폴더)
SOURCES = (("yt_charts", "image", "done_at", "yt_charts"),
           ("macro_items", "image", "created_at", "macro_imgs"),
           ("muse_charts", "image", "created_at", "muse_charts"))   # v78 뮤즈 기사 장표 (data/muse_charts)
MAX_FILES = 200            # 한 번에 오가는 그림 수 상한 (무료 쓰기 횟수 아끼기)
MAX_BYTES = 3_000_000      # 이보다 큰 그림 파일은 건너뜀


def _on() -> bool:
    return (os.environ.get("CLOUD_MEDIA", "1").strip().lower() not in ("0", "off", "false", "no"))


def _days() -> float:
    try:
        return float(os.environ.get("CLOUD_MEDIA_DAYS") or 7)
    except ValueError:
        return 7.0


def data_dir() -> Path:
    return Path(core_db.DATA_DIR)   # 장표 그림을 읽는 쪽(youtube/charts.CHART_DIR · macro_brief.IMG_DIR)과 같은 곳


def wanted(days: Optional[float] = None) -> list[str]:
    """최근 며칠 안에 생긴 장표 그림의 data/ 기준 상대 경로 (예: 'yt_charts/123.jpg')."""
    since = (datetime.now() - timedelta(days=_days() if days is None else days)).strftime("%Y-%m-%d %H:%M:%S")
    out: list[str] = []
    c = sqlite3.connect(core_db.DB_PATH)
    try:
        for table, col, at, folder in SOURCES:
            try:
                rows = c.execute(f"SELECT {col} FROM {table} WHERE {col} IS NOT NULL AND {col} != '' AND {at} > ? ORDER BY {at} DESC LIMIT ?",
                                 (since, MAX_FILES)).fetchall()
            except sqlite3.Error:   # 표가 아직 없음
                continue
            for (name,) in rows:
                name = str(name).replace("\\", "/")
                if ".." in name or name.startswith("/"):
                    continue
                out.append(f"{folder}/{name}")
    finally:
        c.close()
    return out[:MAX_FILES]


def _read_index(backend) -> dict:
    data, _ = backend.read(INDEX)
    sync.count(ops_b=1)
    try:
        return json.loads(data.decode("utf-8")) if data else {}
    except Exception:   # noqa: BLE001
        return {}


def _log(level: str, reason: str) -> None:
    try:
        from app.modules.evidence import store as ev
        ev.log_health("cloud.media", level, reason=reason[:300])
    except Exception:   # noqa: BLE001
        pass


def push(backend) -> dict:
    """아직 저장소에 없는 최근 그림을 올린다."""
    if backend is None or not _on():
        return {"sent": 0, "skipped": "off"}
    idx = _read_index(backend)
    base, sent, nbytes = data_dir(), 0, 0
    for rel in wanted():
        p = base / rel
        if rel in idx or not p.is_file():
            continue
        size = p.stat().st_size
        if size > MAX_BYTES:
            continue
        backend.upload("media/" + rel, p)
        sync.count(ops_a=1, up=size)
        idx[rel] = size
        sent, nbytes = sent + 1, nbytes + size
    if sent:
        backend.write(INDEX, json.dumps(idx, ensure_ascii=False).encode("utf-8"))
        sync.count(ops_a=1)
    return {"sent": sent, "bytes": nbytes}


def pull(backend) -> dict:
    """스냅숏을 받은 뒤 — 최근 그림 중 이 기계에 없는 것을 받는다."""
    if backend is None or not _on():
        return {"got": 0, "skipped": "off"}
    idx = _read_index(backend)
    base, got, missing = data_dir(), 0, 0
    for rel in wanted():
        p = base / rel
        if rel not in idx or p.is_file():
            continue
        p.parent.mkdir(parents=True, exist_ok=True)
        try:
            size = backend.download("media/" + rel, p)
        except Exception:   # noqa: BLE001 — 저장소 정리 규칙으로 지워졌거나 막힘 → 그 그림만 빠짐
            missing += 1
            continue
        sync.count(ops_b=1, down=int(size or 0))
        got += 1
    return {"got": got, "missing": missing}


def safe(backend, what: str) -> dict:
    """push/pull 을 예외 없이 (bridge 가 부름)."""
    try:
        r = push(backend) if what == "push" else pull(backend)
        if r.get("sent") or r.get("got"):
            _log("info", f"장표 그림 {'올림' if what == 'push' else '받음'} {r.get('sent') or r.get('got')}장")
        return r
    except Exception as e:   # noqa: BLE001
        _log("warn", f"장표 그림 {what} 실패: {type(e).__name__}: {str(e)[:150]}")
        return {"error": type(e).__name__}
