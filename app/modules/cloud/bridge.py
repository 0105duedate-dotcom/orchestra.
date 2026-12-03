"""노트북 ↔ 클라우드 워커 교대 (임대 lease) — 한 번에 한 기계만 정기 일을 돈다.

GCS `lease.json` = {owner: local|worker|'', heartbeat(초), seq(마지막 스냅숏 번호), want('local' = 노트북이 돌려 달라고 함), want_at}.
쓰기는 세대 번호를 맞춰야만 되므로(Conflict) 두 기계가 동시에 임대를 잡지 못한다.

한 번 돌 때(tick, CLOUD_TICK_SEC 기본 120초마다):
  · 내가 쥐고 있음 → 워커인데 노트북이 돌려 달라고 하면: 문 닫기 → 돌던 일 끝나기 기다림 → 스냅숏 올리기 → 임대 놓기.
                    아니면: CLOUD_PUSH_MIN 마다(DB 가 바뀌었을 때만) 스냅숏 올리기 · CLOUD_HEARTBEAT_MIN 마다 살아 있음 표시.
  · 아무도 안 쥠 / 쥔 쪽이 CLOUD_LEASE_MIN 동안 소식 없음 → 잡는다 → 내 DB 보다 새 스냅숏이면 받아서 되살림 → 문 열기.
    (워커는 노트북이 막 돌려 달라고 했으면 양보)
  · 다른 쪽이 살아서 쥐고 있음 → 노트북이면 '돌려 달라' 표시(want), 워커면 쉼.
노트북 서버가 꺼질 때(stop) 마지막 스냅숏을 올리고 임대를 놓는다 → 워커가 다음 차례에 이어받는다.
GCS 에 닿지 못해도 예외를 던지지 않는다 (health_log 'cloud.bridge' 에 남김).
"""
from __future__ import annotations

import json
import os
import threading
import time
from typing import Optional

from app.core import cloud_gate
from app.modules.cloud import media, storage, sync

LEASE = "lease.json"
STATE = {"last": None, "error": None, "lease": None, "parked": False, "since": time.time()}
_stop = threading.Event()
_thread: Optional[threading.Thread] = None
_tick_lock = threading.Lock()


def _f(env: str, default: float) -> float:
    try:
        return float(os.environ.get(env) or default)
    except ValueError:
        return default


def lease_sec() -> float:
    return _f("CLOUD_LEASE_MIN", 45) * 60


def me() -> str:
    r = cloud_gate.role()
    return r if r in ("worker", "job") else "local"


def _cloud(who: str) -> bool:
    """클라우드 쪽(VM 워커 · v66 Cloud Run Job) — 노트북에 양보하고, 빈 저장소에서는 일하지 않는다."""
    return who in ("worker", "job")


def _log(level: str, reason: str, detail=None) -> None:
    try:
        from app.modules.evidence import store as ev
        ev.log_health("cloud.bridge", level, reason=reason[:300], detail=detail)
    except Exception:   # noqa: BLE001
        pass


def _backend():
    return storage.from_env()


# ---------------------------------------------------------------- 임대 읽기·쓰기
def read_lease(backend) -> tuple[dict, int]:
    data, gen = backend.read(LEASE)
    sync.count(ops_b=1)
    try:
        return (json.loads(data.decode("utf-8")) if data else {}), gen
    except Exception:   # noqa: BLE001 — 깨진 임대 파일은 빈 것으로 (세대 번호로 덮어씀)
        return {}, gen


def write_lease(backend, lease: dict, gen: int) -> int:
    g = backend.write(LEASE, json.dumps(lease, ensure_ascii=False).encode("utf-8"), if_generation=gen)
    sync.count(ops_a=1)
    STATE["lease"] = dict(lease)
    return g


def _alive(lease: dict, now: float) -> bool:
    return bool(lease.get("owner")) and now - float(lease.get("heartbeat") or 0) < lease_sec()


# ---------------------------------------------------------------- 돌던 일
def busy() -> list[str]:
    """지금 돌고 있는 정기 일 이름들 (워커가 임대를 놓기 전에 기다림)."""
    out = []
    checks = (("app.modules.finance.scheduler", "state", "running"),
              ("app.modules.finance.news", "STATE", "running"),
              ("app.modules.finance.narrative", "STATE", "running"),
              ("app.modules.finance.briefing", "STATE", "running"),
              ("app.modules.finance.paper", "STATE", "running"),
              ("app.modules.youtube.worker", "STATE", "running"))
    import sys
    for mod, attr, key in checks:
        m = sys.modules.get(mod)
        try:
            if m is not None and (getattr(m, attr) or {}).get(key):
                out.append(mod.rsplit(".", 1)[-1])
        except Exception:   # noqa: BLE001
            pass
    m = sys.modules.get("app.modules.evidence.ib_collect")
    try:
        if m is not None and m._LOCK.locked():
            out.append("ib_collect")
    except Exception:   # noqa: BLE001
        pass
    return out


def _drain(max_sec: Optional[float] = None) -> list[str]:
    limit = time.time() + (_f("CLOUD_DRAIN_MAX_SEC", 600) if max_sec is None else max_sec)
    while True:
        b = busy()
        if not b or time.time() >= limit:
            return b
        time.sleep(5)


# ---------------------------------------------------------------- 올리기·놓기
def push_now(backend=None, lease: Optional[dict] = None, gen: Optional[int] = None, now: Optional[float] = None) -> dict:
    """스냅숏을 올리고 임대의 seq 를 올린다 (임대를 쥔 쪽만)."""
    backend = backend or _backend()
    if backend is None:
        return {"ok": False, "why": "CLOUD_BUCKET 없음"}
    if lease is None:
        lease, gen = read_lease(backend)
    if lease.get("owner") != me():
        return {"ok": False, "why": "임대를 쥐고 있지 않음"}
    seq = int(lease.get("seq") or 0) + 1
    res = sync.push(backend, seq, me())
    res["media"] = media.safe(backend, "push")   # v66: 최근 장표 그림도 (클라우드 신문에 실리게)
    lease = {**lease, "seq": seq, "heartbeat": now or time.time(), "pushed_by": me()}
    write_lease(backend, lease, gen)
    _log("info", f"스냅숏 올림 seq {seq} ({res['bytes'] // 1024}KB)")
    return {"ok": True, **res}


def release(backend=None, reason: str = "놓기", drain: bool = True, park: bool = False) -> dict:
    """마지막 스냅숏을 올리고 임대를 놓는다. park=True 면 노트북이 다시 잡지 않고 쉼 (화면 [클라우드에 맡기기])."""
    backend = backend or _backend()
    cloud_gate.set_holding(False)
    if park:
        STATE["parked"] = True
    if backend is None:
        return {"ok": False, "why": "CLOUD_BUCKET 없음"}
    left = _drain() if drain else busy()
    lease, gen = read_lease(backend)
    if lease.get("owner") != me():
        return {"ok": False, "why": "임대를 쥐고 있지 않음"}
    out = {"ok": True, "still_running": left}
    # 기록을 먼저 남겨 스냅숏에 들어가게 (뒤에 쓰면 다음에 되살릴 때 '이 기계에서 바뀐 것'으로 잘못 보임)
    _log("warn" if left else "info", f"임대 놓음 ({reason})" + (f" — 아직 도는 일: {left}" if left else ""))
    if sync.db_changed():   # 마지막 스냅숏 뒤로 바뀐 게 없으면 안 올림
        seq = int(lease.get("seq") or 0) + 1
        out["push"] = sync.push(backend, seq, me())
        out["push"]["media"] = media.safe(backend, "push")
        lease["seq"] = seq
    lease.update(owner="", heartbeat=time.time(), released_by=me(), released_why=reason[:80])
    if me() == "local":
        lease.pop("want", None)
    write_lease(backend, lease, gen)
    return out


def claim() -> dict:
    """[다시 노트북이 맡기] — park 를 풀어 다음 차례에 임대를 달라고 함."""
    STATE["parked"] = False
    return tick()


# ---------------------------------------------------------------- 한 번 돌기
def tick(now: Optional[float] = None, backend=None) -> dict:
    if cloud_gate.role() == "local":
        return {"action": "off"}
    backend = backend or _backend()
    if backend is None:
        cloud_gate.set_holding(False)
        return _done({"action": "no_bucket"})
    if not _tick_lock.acquire(blocking=False):
        return {"action": "busy"}
    try:
        return _done(_tick(backend, now or time.time()))
    except Exception as e:   # noqa: BLE001 — GCS 에 못 닿음 등: 지금 상태 그대로 두고 다음 차례에
        STATE["error"] = f"{type(e).__name__}: {str(e)[:200]}"
        _log("error", f"tick 실패: {STATE['error']}")
        _offline_fallback()
        return _done({"action": "error", "error": STATE["error"]})
    finally:
        _tick_lock.release()


def _done(r: dict) -> dict:
    if r.get("action") != "error":
        STATE["error"] = None
        STATE["last_ok"] = time.time()
    STATE["last"] = {**r, "at": sync._iso(time.time()), "holding": cloud_gate.holding()}
    return r


def _offline_fallback() -> None:
    """노트북(bridge)이 켜진 뒤 CLOUD_OFFLINE_OPEN_MIN(기본 30)분 동안 GCS 에 한 번도 닿지 못하면 그냥 여기서 일한다
    (핫스팟이 끊긴 채 아침을 맞아도 신문이 나오게). 다시 닿으면 보통 차례대로 — 그사이 워커가 쥐었으면 돌려받을 때 지금 DB 는 backups 에 남음."""
    if me() != "local" or cloud_gate.holding() or STATE.get("parked"):
        return
    if STATE.get("last_ok") is None and time.time() - STATE["since"] > _f("CLOUD_OFFLINE_OPEN_MIN", 30) * 60:
        cloud_gate.set_holding(True)
        STATE["offline_open"] = True
        _log("warn", "GCS 에 닿지 못해 노트북에서 그냥 일함")


def _tick(backend, now: float) -> dict:
    who = me()
    lease, gen = read_lease(backend)
    owner = lease.get("owner") or ""
    seq = int(lease.get("seq") or 0)
    st = sync.load_state()

    if owner == who:
        if _cloud(who) and lease.get("want") == "local" and now - float(lease.get("want_at") or 0) < lease_sec():
            r = release(backend, reason="노트북이 돌려 달라고 함")
            return {"action": "released", **r}
        if who == "local" and STATE.get("parked"):
            return {"action": "parked", **release(backend, reason="클라우드에 맡김", drain=False)}
        if seq > int(st.get("seq") or 0):   # 내가 쥐었는데 내 DB 가 더 옛것 (예: 서버가 꺼졌다 켜짐) — 받아서 맞춤
            sync.restore(backend, seq)
            media.safe(backend, "pull")
        cloud_gate.set_holding(True)
        STATE["offline_open"] = False
        due_push = now - float(st.get("last_push_at") or 0) >= _push_min() * 60 and sync.db_changed()
        if due_push:
            return {"action": "pushed", **push_now(backend, lease, gen, now)}
        if now - float(lease.get("heartbeat") or 0) >= _f("CLOUD_HEARTBEAT_MIN", 15) * 60:
            write_lease(backend, {**lease, "heartbeat": now}, gen)
            return {"action": "heartbeat"}
        return {"action": "hold"}

    if not _alive(lease, now):
        if _cloud(who) and lease.get("want") == "local" and now - float(lease.get("want_at") or 0) < lease_sec():
            cloud_gate.set_holding(False)
            return {"action": "yield"}
        if who == "local" and STATE.get("parked"):
            cloud_gate.set_holding(False)
            return {"action": "parked"}
        if _cloud(who) and seq == 0 and os.environ.get("CLOUD_WORKER_FRESH", "0") != "1":
            cloud_gate.set_holding(False)   # 노트북이 한 번도 스냅숏을 올리지 않았음 — 빈 DB(보유 종목·설정 없음)로 일하지 않는다
            return {"action": "no_snapshot"}
        new ={**lease, "owner": who, "heartbeat": now, "since": now}
        if who == "local":
            new.pop("want", None)
            new.pop("want_at", None)
        try:
            write_lease(backend, new, gen)
        except storage.Conflict:
            return {"action": "lost_race"}
        pulled = None
        if seq > int(st.get("seq") or 0):
            try:
                pulled = sync.restore(backend, seq)
            except Exception as e:   # noqa: BLE001 — 못 받으면 임대를 도로 놓고 문은 닫은 채
                write_lease(backend, {**lease}, read_lease(backend)[1])
                cloud_gate.set_holding(False)
                raise RuntimeError(f"스냅숏 되살리기 실패 — 임대 도로 놓음: {type(e).__name__}: {str(e)[:150]}") from e
            pulled["media"] = media.safe(backend, "pull")   # v66: 스냅숏에 없는 장표 그림
            if pulled.get("local_newer"):
                _log("warn", f"되살리기 전 이 기계에서 바뀐 것은 {pulled.get('backup')} 에 남김")
        if owner:   # 되살린 뒤에 적어야 DB 에 남는다
            _log("warn", f"{owner} 가 {int((now - float(lease.get('heartbeat') or 0)) / 60)}분 소식이 없어 {who} 가 이어받음")
        cloud_gate.set_holding(True)
        STATE["offline_open"] = False
        _log("info", f"{who} 가 임대를 잡음 (seq {seq}" + (", 스냅숏 받음)" if pulled else ")"))
        out = {"action": "acquired", "pulled": bool(pulled)}
        if seq == 0:   # 처음 — 워커가 이어받을 바탕 스냅숏을 바로 올려 둔다
            lease2, gen2 = read_lease(backend)
            out["first_push"] = push_now(backend, lease2, gen2, now)
        return out

    # 다른 쪽이 살아서 쥐고 있음
    if who == "local" and STATE.get("offline_open"):
        _log("warn", "다시 닿았는데 워커가 쥐고 있음 — 노트북 일을 멈추고 돌려 달라고 함")
    cloud_gate.set_holding(False)
    STATE["offline_open"] = False
    if who == "local" and not STATE.get("parked"):
        if lease.get("want") != "local" or now - float(lease.get("want_at") or 0) > lease_sec() / 2:
            try:
                write_lease(backend, {**lease, "want": "local", "want_at": now}, gen)
            except storage.Conflict:
                pass
            return {"action": "asked"}
        return {"action": "waiting"}
    return {"action": "idle", "owner": owner}


def _push_min() -> float:
    if me() == "job":   # v66: Job 은 끝날 때(release) 한 번만 올린다
        return 10 ** 6
    base = _f("CLOUD_PUSH_MIN", 60 if me() == "worker" else 180)
    return max(base, 360) if sync.usage().get("ops_a_over") else base


# ---------------------------------------------------------------- 돌리기
def _loop() -> None:
    while not _stop.is_set():
        tick()
        holding = cloud_gate.holding()
        wait = _f("CLOUD_TICK_SEC", 120)
        if not holding and STATE.get("last", {}).get("action") in ("asked", "waiting"):
            wait = min(wait, 60)   # 돌려받기를 기다리는 동안은 조금 자주
        _stop.wait(max(10, wait))


def start() -> None:
    """bridge·worker 일 때만. 첫 차례는 곧바로(스레드에서) — 그동안 문은 닫혀 있다."""
    global _thread
    if cloud_gate.role() == "local" or (_thread and _thread.is_alive()):
        return
    cloud_gate.set_holding(False)
    STATE["since"] = time.time()
    _stop.clear()
    _thread = threading.Thread(target=_loop, daemon=True, name="cloud-bridge")
    _thread.start()


def stop(final: bool = True) -> None:
    """서버가 꺼질 때 — 쥐고 있었으면 마지막 스냅숏을 올리고 놓는다."""
    _stop.set()
    if final and cloud_gate.role() != "local" and cloud_gate.holding():
        try:
            release(reason="서버 끔", drain=me() == "worker")
        except Exception as e:   # noqa: BLE001
            _log("error", f"끌 때 놓기 실패: {type(e).__name__}: {str(e)[:150]}")


def status() -> dict:
    b = None
    try:
        b = _backend()
    except Exception:   # noqa: BLE001
        pass
    return {"role": cloud_gate.role(), "me": me(), "holding": cloud_gate.holding(), "jobs_allowed": cloud_gate.jobs_allowed(),
            "storage": b.describe() if b else None, "token_via": storage.token_via(),
            "parked": STATE.get("parked"), "offline_open": STATE.get("offline_open"), "last": STATE.get("last"),
            "error": STATE.get("error"), "lease": STATE.get("lease"), "busy": busy(),
            "sync": {k: v for k, v in sync.load_state().items() if k in ("seq", "last_push", "last_pull")},
            "usage": sync.usage(),
            "settings": {"tick_sec": _f("CLOUD_TICK_SEC", 120), "lease_min": _f("CLOUD_LEASE_MIN", 45),
                         "push_min": _push_min(), "heartbeat_min": _f("CLOUD_HEARTBEAT_MIN", 15)}}
