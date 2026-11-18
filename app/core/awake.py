"""v54 노트북 잠 막기 (병철 2026-11-18 '매번 당일 위폴 생방송이 업로드되지 못한다').

까닭: 2026-11-18 서버 기록이 00:45 → 03:13 → 07:22 → 11:21 → 12:08 로 몇 시간씩 비어 있었다(5분마다 도는 서버 지킴이도 조용).
  = 아무도 안 쓰는 새벽에 윈도우가 노트북을 재워, 아침 7~9시 위폴 생방송이 끝나는 것을 일꾼이 보지 못했다.
  07:22 에 잠깐 깨어 '방송 중'을 보고 다시 잠들었다가 12:08 에 깨어서야 대기열에 넣음 → 9시 신문·10:15 추가판 모두 놓침.

방법: 윈도우의 SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED) — '이 프로그램이 일하는 중이니 저절로 잠들지 마'.
  · 화면은 그대로 꺼진다(ES_DISPLAY_REQUIRED 는 안 씀). 서버가 꺼지면 신호도 사라져 원래대로 잔다.
  · 이 신호는 그것을 보낸 스레드가 살아 있는 동안만 유효 → 따로 스레드 하나가 1분마다 다시 보낸다.
  · 덮개를 닫거나 시작 메뉴에서 '절전'을 누르면 그래도 잔다 (그건 윈도우 전원 설정 몫).
  · 전원이 꽂혀 있으면 늘, 배터리면 아침(BATTERY_WINDOW, 5시~11시 30분)에만 잡는다.
끄기: .env ORCHESTRA_KEEP_AWAKE=0
"""
from __future__ import annotations

import logging
import os
import sys
import threading
from datetime import datetime
from typing import Optional

log = logging.getLogger("orchestra.awake")

ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001
BATTERY_WINDOW = ((5, 0), (11, 30))
REFRESH_S = 60

STATE: dict = {"on": False, "why": None, "at": None, "error": None}
_stop = threading.Event()
_thread: Optional[threading.Thread] = None


def _on_ac() -> Optional[bool]:
    """전원이 꽂혀 있나 (모르면 None)."""
    try:
        import ctypes
        from ctypes import wintypes

        class SPS(ctypes.Structure):
            _fields_ = [("ACLineStatus", wintypes.BYTE), ("BatteryFlag", wintypes.BYTE), ("BatteryLifePercent", wintypes.BYTE),
                        ("SystemStatusFlag", wintypes.BYTE), ("BatteryLifeTime", wintypes.DWORD), ("BatteryFullLifeTime", wintypes.DWORD)]
        s = SPS()
        if not ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(s)):
            return None
        return {0: False, 1: True}.get(s.ACLineStatus)
    except Exception:   # noqa: BLE001
        return None


def _want(now: datetime) -> tuple[bool, str]:
    ac = _on_ac()
    if ac is not False:
        return True, "전원 연결 — 늘 깨어 있음" if ac else "전원 상태를 몰라 깨어 있음"
    (h1, m1), (h2, m2) = BATTERY_WINDOW
    t = (now.hour, now.minute)
    if (h1, m1) <= t < (h2, m2):
        return True, f"배터리 — 아침({h1}:{m1:02d}~{h2}:{m2:02d}) 위폴 생방송·신문 동안만 깨어 있음"
    return False, "배터리 — 아침이 아니라 윈도우 설정대로 잠"


def _set(flags: int) -> bool:
    import ctypes
    return bool(ctypes.windll.kernel32.SetThreadExecutionState(flags))


def _loop() -> None:
    held = False
    while not _stop.is_set():
        try:
            want, why = _want(datetime.now())
            if want:
                ok = _set(ES_CONTINUOUS | ES_SYSTEM_REQUIRED)
                if ok and not held:
                    log.info("[잠 막기] 켬 — %s", why)
                held = ok
            elif held:
                _set(ES_CONTINUOUS)
                held = False
                log.info("[잠 막기] 풂 — %s", why)
            STATE.update(on=held, why=why, at=datetime.now().strftime("%Y-%m-%d %H:%M:%S"), error=None)
        except Exception as e:   # noqa: BLE001
            STATE.update(error=f"{type(e).__name__}: {e}"[:200])
        _stop.wait(REFRESH_S)
    try:
        _set(ES_CONTINUOUS)
    except Exception:   # noqa: BLE001
        pass
    STATE.update(on=False)


def start() -> None:
    global _thread
    if sys.platform != "win32" or os.environ.get("ORCHESTRA_KEEP_AWAKE", "1").strip() == "0":
        STATE.update(why="꺼짐 (윈도우가 아니거나 ORCHESTRA_KEEP_AWAKE=0)")
        return
    if _thread and _thread.is_alive():
        return
    _stop.clear()
    _thread = threading.Thread(target=_loop, name="keep-awake", daemon=True)
    _thread.start()


def stop() -> None:
    _stop.set()
