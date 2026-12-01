"""클라우드 워커 — 화면(FastAPI) 없이 정기 일만 도는 프로그램 (GCP e2-micro VM 의 systemd 가 켬).

    python -m app.modules.cloud.worker            # 계속 돎 (Ctrl+C / systemd stop → 마지막 스냅숏 올리고 임대 놓음)
    python -m app.modules.cloud.worker --once     # 임대 한 차례만 보고 끝 (배포 확인용)

도는 일 CLOUD_WORKER_JOBS (기본 finance,evidence,youtube):
  finance  — 금융 받기 · 7시 호재·악재 → 8시 내러티브 → 8:15·8:40 사전 정리 → 9시 아침 신문 · 21시 리포트 대결 (finance scheduler 그대로)
  evidence — IB 공개 피드 · 인용 레이더 → 근거 카드 (inbox 폴더는 노트북에만 있어 워커에선 빈 채로 지나감)
  youtube  — 우선 채널 영상 요약 · 장표 (아침 신문 방송가 면 재료)
모두 임대를 쥐었을 때만 돈다 (app/core/cloud_gate). 노트북이 켜져서 돌려 달라고 하면 하던 일을 끝내고 넘겨준다.
"""
from __future__ import annotations

import argparse
import os
import signal
import sys
import threading

from dotenv import load_dotenv

from app.core.db import ROOT_DIR, init_db

JOBS = ("finance", "evidence", "youtube")


def _setup_env() -> None:
    os.environ.setdefault("ORCHESTRA_CLOUD_ROLE", "worker")
    os.environ.setdefault("ORCHESTRA_KEEP_AWAKE", "0")     # VM 은 잠들지 않음
    os.environ.setdefault("ORCHESTRA_AUTO_IMPORT", "0")    # 레퍼런스 inbox 는 노트북 일
    load_dotenv(ROOT_DIR / ".env")   # VM 에서는 보통 없음 — systemd EnvironmentFile 이 먼저 (load_dotenv 는 덮어쓰지 않음)


def jobs() -> list[str]:
    raw = os.environ.get("CLOUD_WORKER_JOBS") or ",".join(JOBS)
    return [j.strip() for j in raw.split(",") if j.strip() in JOBS]


def start_jobs(names: list[str]) -> list[str]:
    started = []
    for name in names:
        try:
            if name == "finance":
                from app.modules.finance import scheduler
                scheduler.start()
            elif name == "evidence":
                from app.modules.evidence import ib_collect
                ib_collect.start()
            elif name == "youtube":
                from app.modules.youtube import worker as yt
                yt.start()
            started.append(name)
        except Exception as e:   # noqa: BLE001 — 하나가 못 켜져도 나머지는
            try:
                from app.modules.evidence import store as ev
                ev.log_health("cloud.worker", "error", reason=f"{name} 시작 실패: {type(e).__name__}: {str(e)[:150]}")
            except Exception:   # noqa: BLE001
                pass
    return started


def stop_jobs() -> None:
    for mod, fn in (("app.modules.finance.scheduler", "stop"), ("app.modules.evidence.ib_collect", "stop"),
                    ("app.modules.youtube.worker", "stop")):
        m = sys.modules.get(mod)
        if m is not None:
            try:
                getattr(m, fn)()
            except Exception:   # noqa: BLE001
                pass


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="orchestra 클라우드 워커")
    ap.add_argument("--once", action="store_true", help="임대 한 차례만 보고 끝")
    args = ap.parse_args(argv)
    _setup_env()
    from app.modules.cloud import bridge
    init_db()
    if args.once:
        r = bridge.tick()
        print(r)
        st = bridge.status()
        print({k: st[k] for k in ("role", "holding", "storage", "token_via", "error")})
        if bridge.cloud_gate.holding():
            bridge.release(reason="--once 확인", drain=False)
        return 0 if r.get("action") not in ("error", "no_bucket") else 1

    done = threading.Event()

    def _bye(*_):
        done.set()
    for s in (signal.SIGINT, getattr(signal, "SIGTERM", None)):
        if s is not None:
            try:
                signal.signal(s, _bye)
            except Exception:   # noqa: BLE001
                pass
    bridge.start()
    names = start_jobs(jobs())
    print(f"orchestra 워커 시작 — 일: {names} · 저장소: {bridge.status().get('storage')}", flush=True)
    while not done.wait(5):
        pass
    print("끄는 중 — 하던 일 끝내고 스냅숏 올리기", flush=True)
    stop_jobs()
    bridge.stop(final=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
