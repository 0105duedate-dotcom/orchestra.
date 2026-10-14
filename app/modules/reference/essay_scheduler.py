"""하루 한 번 자동 + 10분마다 카드뉴스 자료 진행 (예전 이름 '영어 에세이 공장', 스키마 v21).

v32 (병철 2026-10-14 '영화나 음악이 글의 시작이자 주제를 정하는 기준이니, 모아 둔 에세이는 남기되 더 이상 수집하지 말고 자료함에만 보관'):
하루 한 번 하는 일은 '카드뉴스 자료'(filmpost.daily — 영화·인디음악 후보 받기, 하나 시작) 하나뿐. 에세이 모으기·분류·주제·조합·초고는 하지 않는다
(함수는 남아 있음 — 다시 켜려면 RUN_STEPS 에 되돌림). 아래는 예전 설명.

서버가 켜져 있으면 10분마다 확인해서, 오늘 아직 안 돌았고 run_after_hour(기본 6시)가 지났으면:
모으기 → 분류(Jev, 없으면 무료 LLM) → 주제 짓기(무료 LLM) → 조합 → 무료 모델 초고(drafts_per_day 편) → 이미지 → 영화 게시물(v30). 단계마다 실패해도 다음 단계는 해 본다.
끄기: .env ORCHESTRA_ESSAY_AUTO=0. v23: OpenRouter 키가 없어도 TypeSafe 키·무료 통로(Gemini·Mistral·Groq·Ollama)로 돈다.
"""
from __future__ import annotations

import os
import threading
from datetime import datetime

from app.modules.reference import essays, free_llm as FL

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
        from app.modules.reference import filmpost
        out: dict = {}
        for step, fn in (("카드뉴스 자료", filmpost.daily),):   # v32: 에세이 수집·초고는 멈춤 (자료함에 보관만)
            if step == "분류" and not essays.can_classify():
                out[step] = {"skipped": "Jev 키도 무료 LLM 도 없음"}
                continue
            if step == "주제" and not FL.order("classify"):
                out[step] = {"skipped": "무료 LLM 없음 (Claude 검토 때 제안)"}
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
        try:   # v30 영화 게시물: 진행 중인 것·'다시 써 줘'를 10분마다 한 단계씩 (유튜브 요약을 기다리는 단계가 있어 하루 한 번으로는 느림)
            from app.modules.reference import filmpost
            filmpost.kick_if_due()
        except Exception:   # noqa: BLE001
            pass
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
