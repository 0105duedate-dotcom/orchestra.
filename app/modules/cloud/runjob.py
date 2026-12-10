"""Cloud Run Job — 하루 한 번 깨어나 장표 아침 신문을 만들고 텔레그램으로 보낸 뒤 꺼지는 무인 워커 (v66).

    python -m app.modules.cloud.runjob            # Cloud Scheduler 가 매일 11:00(한국, v68 — 0 11 * * * Asia/Seoul) 에 Job 을 깨움 (deploy/gcp/deploy_runjob.sh)
    python -m app.modules.cloud.runjob --dry      # 임대·저장소만 보고 끝 (배포 확인용)

차례 (한 번 실행 = 아래를 순서대로, 다 하면 꺼짐 — 컨테이너 디스크는 매번 새것):
  1. 임대(lease) 확인 — 노트북(bridge)이나 VM 워커가 살아서 쥐고 있으면 아무것도 안 하고 끝 (그쪽이 신문을 만든다).
     비어 있거나 45분 넘게 소식이 없으면 'job' 이름으로 잡고 → DB 스냅숏 받기 → 최근 장표 그림 받기 (bridge.tick 그대로).
  2. RUNJOB_STEPS (기본 indices,candles,news,telegram,muse,narrative,briefing,paper,deliver,all) 를 차례로. 하나가 실패해도 다음으로 (health_log 'cloud.runjob').
     차례 사이마다 임대를 다시 봐서 노트북이 돌려 달라고 했으면 멈추고 넘긴다. RUNJOB_MAX_MIN(기본 45)분이 지나면 남은 덜 중요한 일(all·candles)은 건너뜀.
     휴장일(한국 달력)에는 briefing·paper·deliver 를 쉰다 (노트북과 같은 규칙, RUNJOB_FORCE=1 이면 그래도 만듦).
  3. 끝 — DB 스냅숏·그림 올리고 임대 놓기 → 노트북이 켜지면 그 스냅숏을 받아 이어감(로컬 DB 동기화). 실행 기록은 저장소 runs/latest.json.
돈: LLM 은 노트북과 같은 통로·같은 장부(DB google_spend — 스냅숏으로 이어짐)라 Vertex·유료 키 상한이 그대로 지켜진다.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime
from typing import Callable, Optional

from dotenv import load_dotenv

from app.core.db import ROOT_DIR, init_db

DEFAULT_STEPS = ("indices", "candles", "news", "telegram", "muse", "narrative", "briefing", "paper", "deliver", "all")   # v75 telegram = 공개 금융 텔레그램 채널 · v78 muse = 뮤즈 채널 기사 링크
OPTIONAL = {"all", "candles"}                     # 시간이 모자라면 건너뛰는 일
HOLIDAY_SKIP = {"briefing", "paper", "deliver"}   # 휴장일에 쉬는 일


def _setup_env() -> None:
    os.environ.setdefault("ORCHESTRA_CLOUD_ROLE", "job")
    os.environ.setdefault("ORCHESTRA_KEEP_AWAKE", "0")
    os.environ.setdefault("ORCHESTRA_AUTO_IMPORT", "0")
    f = (os.environ.get("ORCHESTRA_ENV_FILE") or "").strip()   # Secret Manager 를 파일로 붙인 것 (deploy_runjob.sh)
    if f and os.path.isfile(f):
        load_dotenv(f, override=False)
    load_dotenv(ROOT_DIR / ".env", override=False)            # 컨테이너에는 보통 없음


def steps() -> list[str]:
    raw = os.environ.get("RUNJOB_STEPS") or ",".join(DEFAULT_STEPS)
    return [s.strip() for s in raw.split(",") if s.strip() in DEFAULT_STEPS]


def _max_sec() -> float:
    try:
        return float(os.environ.get("RUNJOB_MAX_MIN") or 45) * 60
    except ValueError:
        return 45 * 60


def _log(level: str, reason: str) -> None:
    try:
        from app.modules.evidence import store as ev
        ev.log_health("cloud.runjob", level, reason=reason[:300])
    except Exception:   # noqa: BLE001
        pass


# ---------------------------------------------------------------- 일 하나씩
def _fin(part: str) -> Callable[[], dict]:
    def go():
        from app.modules.finance import scheduler
        r = scheduler.run(part)
        return {"got": r.get("got"), "errors": len(r.get("errors") or [])}
    return go


def _news():
    from app.modules.finance import news
    r = news.run()
    return {k: r.get(k) for k in ("added", "done", "error") if k in r} if isinstance(r, dict) else {}


def _telegram():
    """v75: 공개 금융 텔레그램 채널 → 근거 카드 (신문 조판 전에 — 장표 판독은 노트북과 같은 google_spend 장부·상한)."""
    if (os.environ.get("TG_COLLECT") or "1").strip().lower() in ("0", "false", "off", "no"):
        return {"skip": "TG_COLLECT=0"}
    from app.modules.evidence import tg_channels
    r = tg_channels.run()
    if r.get("busy"):
        return {"busy": True}
    return {"channels": len(r.get("ok") or []), "cards": sum(int(x.get("made") or 0) for x in r.get("ok") or []),
            "errors": len(r.get("errors") or [])}


def _narrative():
    from app.modules.finance import narrative
    r = narrative.run()
    return {k: r.get(k) for k in ("done", "added", "error") if k in r} if isinstance(r, dict) else {}


def _briefing():
    from app.modules.finance import briefing
    have = briefing.today()
    todo = [k for k in briefing.KINDS if not (have.get(k) or {}).get("body")]   # 시각과 상관없이 오늘 아직 못 한 갈래 모두
    if not todo:
        return {"kinds": [], "note": "이미 다 정리됨"}
    briefing.run(kinds=todo)
    return {"kinds": todo}


def _paper():
    from app.modules.finance import paper
    if os.environ.get("RUNJOB_PAPER_FORCE", "0") == "1":   # 게이트 건너뛰기 (손으로 Job 을 돌릴 때만)
        r = paper.build()
        return {"day": r.get("day"), "story": r.get("story"), "model": r.get("model"), "error": r.get("error"), "gate": "FORCE"}
    g = paper.build_gated(via="job")   # v74: 오늘 첫 호는 수집 완료 게이트를 통과해야만 조판 (HOLD 면 재시도 → 최종 보류 알림)
    if "verdict" not in g:   # 이미 있는 호를 다시 쓴 것
        return {"day": g.get("day"), "story": g.get("story"), "model": g.get("model"), "error": g.get("error")}
    r = g.get("build") or {}
    return {"gate": g["verdict"], "gate_attempts": g.get("attempts"), "missing": (g.get("gate") or {}).get("missing"),
            "day": r.get("day"), "story": r.get("story"), "model": r.get("model"), "error": r.get("error")}


def _deliver():
    from app.modules.cloud import delivery
    from app.modules.finance import paper, paper_gate
    if paper_gate.held_today() and not paper._today_row():   # v74: 게이트 최종 보류 — 보낼 신문이 없음 (보류 알림은 게이트가 이미 보냄)
        return {"skip": "수집 완료 게이트 보류 — 오늘 신문 없음"}
    r = delivery.deliver(paper._kst().strftime("%Y-%m-%d"))
    if not r.get("ok"):
        raise RuntimeError(r.get("error") or r.get("why") or r.get("store_error") or "배달 실패")
    return {k: r.get(k) for k in ("day", "sent", "stored", "already")}


def _muse():
    """v78: 뮤즈 채널 — 스냅숏에 든 대기 링크의 본문·표·장표 판독 (그림은 data/muse_charts → cloud/media.py 가 GCS 로 올림)."""
    from app.modules.muse import links as muse
    r = muse.run()
    if r.get("busy") or r.get("skip"):
        return r
    return {"processed": r.get("processed"), "ok": r.get("ok"), "failed": len(r.get("failed") or [])}


RUNNERS: dict[str, Callable[[], dict]] = {
    "indices": _fin("indices"), "candles": _fin("candles"), "all": _fin("all"),
    "news": _news, "telegram": _telegram, "muse": _muse, "narrative": _narrative, "briefing": _briefing, "paper": _paper, "deliver": _deliver,
}


def _trading_day() -> bool:
    if os.environ.get("RUNJOB_FORCE", "0") == "1":
        return True
    try:
        from app.modules.finance import closes
        return closes.is_kr_trading_day()
    except Exception:   # noqa: BLE001 — 달력을 못 보면 평일로
        return datetime.now().weekday() < 5


def _report(backend, rep: dict) -> None:
    if backend is None:
        return
    try:
        from app.modules.cloud import sync
        raw = json.dumps(rep, ensure_ascii=False, default=str).encode("utf-8")
        backend.write("runs/latest.json", raw)
        sync.count(ops_a=1, up=len(raw))
    except Exception:   # noqa: BLE001
        pass


# ---------------------------------------------------------------- 한 번 실행
def run_once(names: Optional[list[str]] = None, clock: Callable[[], float] = time.time) -> dict:
    from app.core import cloud_gate
    from app.modules.cloud import bridge
    started = clock()
    rep: dict = {"started": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "role": cloud_gate.role(), "steps": {}}
    try:
        backend = bridge._backend()
    except Exception as e:   # noqa: BLE001
        backend = None
        rep["storage_error"] = type(e).__name__
    if backend is None:
        rep.update(action="no_bucket", ok=False)
        _log("error", "CLOUD_BUCKET 이 없어 Job 이 할 일이 없음")
        return rep
    first = bridge.tick(backend=backend)
    rep["lease"] = first.get("action")
    if not cloud_gate.holding():
        rep.update(ok=first.get("action") != "error", action="skip",
                   why={"idle": "다른 쪽(노트북·VM 워커)이 일하는 중", "no_snapshot": "노트북이 아직 첫 스냅숏을 올리지 않음",
                        "yield": "노트북이 돌려 달라고 함"}.get(first.get("action"), first.get("action")))
        _log("info", f"Job 쉼 — {rep['why']}")
        _report(backend, {**rep, "ended": datetime.now().strftime("%Y-%m-%d %H:%M:%S")})
        return rep

    trading = _trading_day()
    rep["trading_day"] = trading
    stopped = None
    for name in names if names is not None else steps():
        if not trading and name in HOLIDAY_SKIP:
            rep["steps"][name] = {"skip": "휴장일"}
            continue
        if name in OPTIONAL and clock() - started > _max_sec():
            rep["steps"][name] = {"skip": "시간 모자람"}
            continue
        t0 = clock()
        try:
            rep["steps"][name] = {"ok": True, **(RUNNERS[name]() or {})}
        except Exception as e:   # noqa: BLE001 — 하나가 실패해도 다음 일로
            rep["steps"][name] = {"ok": False, "error": f"{type(e).__name__}: {str(e)[:160]}"}
            _log("error", f"{name} 실패: {type(e).__name__}: {str(e)[:150]}")
        rep["steps"][name]["sec"] = round(clock() - t0, 1)
        t = bridge.tick(backend=backend)   # 살아 있음 표시 · 노트북이 돌려 달라고 했으면 여기서 넘김
        if not cloud_gate.holding():
            stopped = t.get("action")
            break
    if stopped:
        rep["stopped"] = f"임대를 넘김 ({stopped}) — 남은 일은 노트북이"
    else:
        try:
            rep["release"] = {k: v for k, v in bridge.release(backend, reason="Job 끝", drain=False).items() if k in ("ok", "push", "why")}
        except Exception as e:   # noqa: BLE001
            rep["release"] = {"ok": False, "error": type(e).__name__}
            _log("error", f"끝에 임대 놓기 실패: {type(e).__name__}")
    rep["ended"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    rep["sec"] = round(clock() - started, 1)
    rep["ok"] = all(s.get("ok", True) for s in rep["steps"].values())
    rep["action"] = "ran"
    _report(backend, rep)
    return rep


def last_report() -> Optional[dict]:
    """노트북 화면·API 용 — 저장소의 runs/latest.json (없으면 None)."""
    from app.modules.cloud import storage
    b = storage.from_env()
    if b is None:
        return None
    data, _ = b.read("runs/latest.json")
    return json.loads(data.decode("utf-8")) if data else None


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="orchestra Cloud Run Job — 장표 아침 신문")
    ap.add_argument("--dry", action="store_true", help="임대·저장소만 보고 끝")
    args = ap.parse_args(argv)
    _setup_env()
    init_db()
    from app.modules.cloud import bridge
    if args.dry:
        st = bridge.status()
        print(json.dumps({k: st.get(k) for k in ("role", "me", "storage", "token_via", "error")}, ensure_ascii=False))
        return 0
    rep = run_once()
    print(json.dumps(rep, ensure_ascii=False, default=str)[:4000], flush=True)
    return 0 if rep.get("action") in ("ran", "skip") else 1


if __name__ == "__main__":
    sys.exit(main())
