"""유튜브 요약 일꾼 (v29): 서버 안에서 하나씩 차례로. 화면·MCP 는 '대기'로 넣기만 하고, 이 스레드가 15초마다 꺼내 처리한다.
(MCP 서버는 따로 뜬 프로세스라 거기서 오래 돌리지 않는다.) 끄기: .env ORCHESTRA_YT_AUTO=0
v29.1: 5분마다 구독 채널 중 확인할 때가 된 것(channels.CHECK_EVERY_H, 기본 3시간)의 피드를 읽어 새 영상을 대기열에."""
from __future__ import annotations

import os
import threading
import time

from app.modules.youtube import store

CHECK_S = 15
CHANNEL_POLL_S = 300
_stop = threading.Event()
_wake = threading.Event()
_thread = None
STATE = {"running": None, "last": None, "error": None, "channels_at": None, "channel_error": None}
_last_poll = 0.0


def wake() -> None:
    _wake.set()


def _channels() -> None:
    global _last_poll
    if time.monotonic() - _last_poll < CHANNEL_POLL_S:
        return
    _last_poll = time.monotonic()
    try:
        from app.modules.youtube import channels
        channels.check_due()
        STATE["channels_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
        STATE["channel_error"] = None
    except Exception as e:   # noqa: BLE001
        STATE["channel_error"] = f"{type(e).__name__}: {e}"[:300]


def _loop() -> None:
    time.sleep(20)   # 서버가 다 뜬 뒤
    while not _stop.is_set():
        _channels()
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
