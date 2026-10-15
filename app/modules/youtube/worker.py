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


_failed_areas: dict[int, int] = {}


def _lens_step() -> bool:
    """분야 렌즈 하나 (글만 읽고 생각 — 영상 한도를 쓰지 않음, v29.3)."""
    from app.modules.youtube import lenses
    l = lenses.claim_next()
    if not l:
        return False
    STATE["running"] = f"렌즈 {l['area']} #{l['note_id']}"
    lenses.process(l)
    STATE["running"] = None
    return True


def _backfill_step() -> bool:
    """분야 판정 없이 저장된 예전 영상: 저장한 정리로 판정(영상 다시 안 봄) → 렌즈. 실패가 3번이면 빈 판정으로 넘어감."""
    from app.modules.youtube import lenses
    nid = lenses.needs_areas(skip={k for k, v in _failed_areas.items() if v >= 3})
    if not nid:
        return False
    STATE["running"] = f"분야 판정 #{nid}"
    try:
        lenses.classify_saved(nid)
    except Exception as e:   # noqa: BLE001
        msg = str(e)
        STATE["error"] = f"분야 판정 #{nid}: {msg}"[:300]
        STATE["running"] = None
        if lenses.transient(msg):   # Gemini 가 쉬는 중·바쁨·한도 — 실패로 세지 않고 다음 바퀴에 (쉬는 동안은 부르지도 않음)
            return False
        _failed_areas[nid] = _failed_areas.get(nid, 0) + 1
        if _failed_areas[nid] >= 3:
            lenses.mark_areas_failed(nid, msg)
        return False
    STATE["running"] = None
    return True


def _loop() -> None:
    time.sleep(20)   # 서버가 다 뜬 뒤
    while not _stop.is_set():
        _channels()
        try:
            r = store.claim_next() or store.claim_recheck()   # v29.6: 덜 된 요약을 3시간 뒤 다시 (새 영상 먼저)
            if r:
                STATE["running"] = r["id"]
                STATE["last"] = store.process(r)["id"]
                STATE["running"] = None
                continue          # 다음 것 바로
            if _backfill_step() or _lens_step():   # 분야 판정 먼저 (판정이 렌즈를 정함)
                continue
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
        store.revive_quota_failures()   # v29.3: 하루 한도로 '실패'가 된 것을 되살림
        store.revive_late_failures()    # v29.6: 3번 만에 '실패'가 된 것 → 3시간 간격 다시
        store.recheck_backfill()        # v29.6: 최근 요약 중 영상 길이를 다 덮지 못한 것 → 다시 볼 때를 잡음
        from app.modules.youtube import lenses as _L
        _L.revive_late_failures()
        _L.revive_fixable_once()        # v32.8: 모델 바뀜·바쁨으로 끝난 렌즈 한 번 되살림
    except Exception:   # noqa: BLE001
        pass
    _stop.clear()
    _thread = threading.Thread(target=_loop, daemon=True, name="youtube-worker")
    _thread.start()


def stop() -> None:
    _stop.set()
    _wake.set()
