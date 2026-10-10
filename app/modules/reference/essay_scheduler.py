"""영어 에세이 공장 — 하루 한 번 자동 (스키마 v21).

서버가 켜져 있으면 10분마다 확인해서, 오늘 아직 안 돌았고 run_after_hour(기본 6시)가 지났으면:
모으기 → Jev 분류 → 조합 → 무료 모델 초고(drafts_per_day 편). 단계마다 실패해도 다음 단계는 해 본다.
끄기: .env ORCHESTRA_ESSAY_AUTO=0. 키(OPENROUTER_API_KEY)가 없으면 모으기만 한다.
"""
from __future__ import annotations

import os
import threading
from datetime import datetime

from app.modules.chat import providers as P
from app.modules.reference import essays

CHECK_EVERY_S = 600
_stop = threading.Event()
_thread = None
_busy = threading.Lock()


def ran_today() -> bool:
    return bool(essays._q("SELECT 1 FROM essay_runs WHERE kind = '하루' AND substr(started_at, 1, 10) = ?",
                          (datetime.now().strftime("%Y-%m-%d"),)))


def run_day(force: bool = False) -> dict:
    """하루치 한 번. 화면 [오늘 몫 지금 돌리기] 도 이것."""
    if not _busy.acquire(blocking=False):
        return {"busy": True}
    try:
        from app.modules.reference import essay_writer
        out: dict = {}
        for step, fn in (("모으기", essays.collect), ("분류", essays.index), ("조합", essays.make_combos), ("초고", essay_writer.run)):
            if step != "모으기" and not P.has_key("openrouter"):
                out[step] = {"skipped": "OpenRouter 키 없음"}
                continue
            try:
                r = fn()
                out[step] = {k: (len(v) if isinstance(v, list) else v) for k, v in r.items()} if isinstance(r, dict) else r
            except Exception as e:   # noqa: BLE001 — 한 단계가 실패해도 다음 단계
                out[step] = {"error": f"{type(e).__name__}: {e}"[:400]}
        essays.log_run("하루", not any("error" in v for v in out.values() if isinstance(v, dict)), out)
        return out
    finally:
        _busy.release()


def _loop() -> None:
    while not _stop.wait(CHECK_EVERY_S):
        try:
            hour = int(essays.config().get("run_after_hour") or 6)
            if datetime.now().hour >= hour and not ran_today():
                run_day()
        except Exception:   # noqa: BLE001
            pass


def start() -> None:
    global _thread
    if (os.environ.get("ORCHESTRA_ESSAY_AUTO") or "").strip() == "0" or _thread is not None:
        return
    _stop.clear()
    _thread = threading.Thread(target=_loop, daemon=True, name="essay-factory")
    _thread.start()


def stop() -> None:
    _stop.set()
