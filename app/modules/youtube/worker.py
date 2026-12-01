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
STATE = {"running": None, "last": None, "error": None, "channels_at": None, "channel_error": None, "hold": None}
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


_last_idle_lens = 0.0


def _lens_step() -> bool:
    """분야 렌즈 하나 (글만 읽고 생각 — 영상 한도를 쓰지 않음, v29.3).
    v51.1 (병철 '자주 스캔할 필요 없어'): 급한 렌즈(요청·아침 신문 우선 채널·심층 분석 회사)는 바로, 그 밖은 lenses.IDLE_EVERY_MIN 분에 하나만."""
    global _last_idle_lens
    from app.modules.youtube import lenses
    l = lenses.claim_next(urgent_only=True)
    if not l and time.monotonic() - _last_idle_lens >= lenses.IDLE_EVERY_MIN * 60:
        l = lenses.claim_next()
        if l:
            _last_idle_lens = time.monotonic()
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


def _chart_step() -> bool:
    """v35 장표: 예전 금융 영상의 '장표 찾기'(영상을 한 번 더 봄, 금융·보험 몫) → 장표 하나(구간 받기 + 그림 읽기, 영상 한도 안 씀)."""
    from app.modules.youtube import charts
    c = charts.claim_chart(manual_only=True)   # 직접 넣은 장표가 먼저 (장표 찾기는 영상을 통째로 다시 봐서 오래 걸림)
    if c:
        STATE["running"] = f"장표 #{c['id']} (영상 #{c['note_id']} {c['t']}초, 직접)"
        charts.process_chart(c)
        STATE["running"] = None
        return True
    sc = charts.claim_scan()
    if sc:
        STATE["running"] = f"장표 찾기 #{sc['note_id']}"
        charts.process_scan(sc)
        STATE["running"] = None
        return True
    c = charts.claim_chart()
    if not c:
        return False
    STATE["running"] = f"장표 #{c['id']} (영상 #{c['note_id']} {c['t']}초)"
    charts.process_chart(c)
    STATE["running"] = None
    return True


def _loop() -> None:
    time.sleep(20)   # 서버가 다 뜬 뒤
    while not _stop.is_set():
        from app.core import cloud_gate
        if not cloud_gate.jobs_allowed():   # v62: 다른 기계가 임대를 쥔 동안은 쉼
            _wake.wait(60)
            _wake.clear()
            continue
        _channels()
        try:
            r = store.claim_next() or store.claim_recheck()   # v29.6: 덜 된 요약을 3시간 뒤 다시 (새 영상 먼저)
            if r:
                STATE["running"] = r["id"]
                STATE["last"] = store.process(r)["id"]
                STATE["running"] = None
                continue          # 다음 것 바로
            nid = store.claim_time_fix()           # v37: 시점을 몰라 잘못 적은 요약 글 바로잡기 (영상 안 봄) — 렌즈보다 먼저
            if nid:
                STATE["running"] = f"시점 바로잡기 #{nid}"
                store.process_time_fix(nid)
                STATE["running"] = None
                continue
            hold = store.hold_others()             # v47: 아침 우선 채널(위폴) 차례·몫을 지키는 동안 Gemini 를 쓰는 다른 일은 쉼
            STATE["hold"] = hold
            if (not hold and _backfill_step()) or _lens_step():   # 분야 판정 먼저 (판정이 렌즈를 정함) — 렌즈는 글 LLM 이라 그대로
                continue
            if not hold and _chart_step():         # v35: 장표는 요약·렌즈 다음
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
        store.revive_offline_waits()    # v53: 인터넷이 끊겨 밀린 것 → 바로 다시
        store.revive_quota_failures()   # v29.3: 하루 한도로 '실패'가 된 것을 되살림
        store.revive_late_failures()    # v29.6: 3번 만에 '실패'가 된 것 → 3시간 간격 다시
        store.recheck_backfill()        # v29.6: 최근 요약 중 영상 길이를 다 덮지 못한 것 → 다시 볼 때를 잡음
        store.revive_long_rests()       # v35.3: '쉬는 중'으로 하루씩 밀렸던 일 → 10분 뒤
        store.queue_time_fix_once()     # v37: 오늘 날짜를 몰라 '가상·미래·오류'로 잘못 적은 요약 13편 → 다시 보기 · 글 바로잡기
        from app.modules.youtube import lenses as _L
        _L.revive_late_failures()
        _L.revive_fixable_once()        # v32.8: 모델 바뀜·바쁨으로 끝난 렌즈 한 번 되살림
        from app.modules.youtube import charts as _C
        _C.reset_running()
        _C.backfill_recent()            # v35: 이 기능 전에 요약한 최근 금융 영상 → 장표 찾기
    except Exception:   # noqa: BLE001
        pass
    _stop.clear()
    _thread = threading.Thread(target=_loop, daemon=True, name="youtube-worker")
    _thread.start()


def stop() -> None:
    _stop.set()
    _wake.set()
