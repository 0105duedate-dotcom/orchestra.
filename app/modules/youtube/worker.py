"""유튜브 요약 일꾼 (v29): 서버 안에서 하나씩 차례로. 화면·MCP 는 '대기'로 넣기만 하고, 이 스레드가 15초마다 꺼내 처리한다.
(MCP 서버는 따로 뜬 프로세스라 거기서 오래 돌리지 않는다.) 끄기: .env ORCHESTRA_YT_AUTO=0"""
from __future__ import annotations

import os
import threading

from app.modules.youtube import store

CHECK_S = 15
_stop = threading.Event()
_wake = threading.Event()
_thread = None
STATE = {"running": None, "last": None, "error": None}


def wake() -> None:
    _wake.set()


def _loop() -> None:
    while not _stop.is_set():
        try:
            r = store.claim_next()
            if r:
                STATE["running"] = r["id"]
                STATE["last"] = store.process(r)["id"]
                STATE["running"] = None
                continue          # 다음 것 바로
        except Exception as e:   # noqa: BLE001
            STATE["error"] = f"{type(e).__name__}: {e}"[:300]
            STATE["running"] = None
        _wake.wait(CHECK_S)
        _wake.clear()


def start() -> None:
    global _thread
    if (os.environ.get("ORCHESTRA_YT_AUTO") or "").strip() == "0" or _thread is not None:
        return
    try:
        store.reset_running()
    except Exception:   # noqa: BLE001
        pass
    _stop.clear()
    _thread = threading.Thread(target=_loop, daemon=True, name="youtube-worker")
    _thread.start()


def stop() -> None:
    _stop.set()
    _wake.set()
