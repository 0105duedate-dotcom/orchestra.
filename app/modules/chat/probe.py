"""무료 모델 미리 시험 (v22, 병철 요청 2026-10-11 '이런 오류가 날 만한 모델은 고치거나 아예 드러내').

OpenRouter 무료 모델은 목록에 '도구 지원'이라고 나와도 실제로는 막히는 경우가 많다:
  - 404 '조건에 맞는 제공사 없음' — 도구 부르기·tool_choice 를 함께 받아 주는 제공사가 없음 (Nemotron 3 Super 무료 판 등)
  - 403 앱 전용 (Inkling) · 무료 제공사가 내려감
그래서 대화창과 똑같은 모양(도구 1개 + tool_choice + max_tokens + require_parameters)으로 짧게 한 번 물어 보고
  ok        → 그대로 씀
  loose     → tool_choice 를 빼면 됨 → 그 모델은 tool_choice 없이 보냄 (providers.stream 이 이 표를 읽음)
  bad       → 드러냄: 자동 고르기·막힘 대신 모델·작가 목록에서 빠지고, 모델 찾기에 '안 됨' (다음 시험까지)
  unknown   → 429 등 잠시 막힘 — 다음에 다시 시험
결과는 data/ai_probe.json. 서버가 켜질 때 한 번, 그 뒤 하루 한 번(뒤에서). 모델당 한 번 = 무료 한도 1회.
"""
from __future__ import annotations

import json
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Optional

from app.core.db import DATA_DIR

RECHECK_S = 24 * 3600
BAD_RECHECK_S = 3 * 24 * 3600
GAP_S = 3.0
_LOCK = threading.Lock()
_STATE = {"running": False, "last": None}
_DUMMY_TOOL = [{"type": "function", "function": {"name": "orchestra_ping", "description": "Returns ok. Do not call unless asked.",
                                                 "parameters": {"type": "object", "properties": {}, "required": []}}}]
_BAD_WORDS = ("guard", "safety", "embed", "audio", "image", "lyria", "omni", "content-safety", "typesafe/", "router")


def _path() -> Path:
    return Path(DATA_DIR) / "ai_probe.json"


def table() -> dict:
    try:
        return json.loads(_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save(t: dict) -> None:
    p = _path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(t, ensure_ascii=False, indent=1), encoding="utf-8")


def record(model_id: str, state: str, why: str = "") -> None:
    with _LOCK:
        t = table()
        t[model_id] = {"state": state, "why": why[:200], "at": time.time(), "when": datetime.now().strftime("%Y-%m-%d %H:%M")}
        _save(t)


def state_of(model_id: str) -> Optional[dict]:
    return table().get(model_id)


def is_bad(model_id: str) -> Optional[str]:
    """시험에서 안 된 모델이면 이유 (드러낼 대상)."""
    s = table().get(model_id)
    return s["why"] or "시험에서 안 됨" if s and s.get("state") == "bad" else None


def loose(model_id: str) -> bool:
    s = table().get(model_id)
    return bool(s and s.get("state") == "loose")


def _one(prov: str, mid: str) -> tuple[str, str]:
    from app.modules.chat import providers as P
    msgs = [{"role": "user", "content": "Reply with the single word: ok"}]
    try:
        P.stream(prov, mid, msgs, _DUMMY_TOOL, max_tokens=32, timeout_s=60, _probe=True)
        return "ok", ""
    except P.ProviderError as e:
        sw = str(e)
        if P.is_app_only(sw):
            return "bad", "앱 전용"
        if e.status == 404 or "서비스하는 곳이 지금 없습니다" in sw or "찾을 수 없습니다" in sw:
            try:   # tool_choice 를 빼면 되는가
                P.stream(prov, mid, msgs, _DUMMY_TOOL, max_tokens=32, timeout_s=60, _probe=True, _no_tool_choice=True)
                return "loose", "tool_choice 없이만 됨"
            except P.ProviderError as e2:
                return "bad", ("도구 부르기를 받아 주는 제공사가 없음" if e2.status == 404 else str(e2)[:150])
        if e.status in (401, 402):
            return "unknown", str(e)[:150]
        if e.status == 429 or "너무 잦아" in sw or "하루 사용 횟수" in sw:
            return "unknown", "잠시 막힘(429)"
        if e.status in (400, 403):
            return "bad", sw[:150]
        return "unknown", sw[:150]


def candidates() -> list[dict]:
    """시험할 무료 도구 모델: 목록에서 값이 0 인 도구 모델 (라우터·검사용 등 뺌)."""
    from app.modules.chat import models as M
    try:
        cat = M.catalog("openrouter").get("models", [])
    except Exception:
        return []
    return [m for m in cat if m["tools"] and not (m.get("price_in") or 0) and not (m.get("price_out") or 0)
            and m["model_id"] not in ("openrouter/free", "openrouter/auto", "openrouter/auto-beta")
            and not any(w in m["model_id"] for w in _BAD_WORDS) and (m.get("context_length") or 0) >= 32000]


def run_all(force: bool = False) -> dict:
    from app.modules.chat import models as M
    from app.modules.chat import providers as P
    if not P.has_key("openrouter"):
        return {"skipped": "키 없음"}
    if _STATE["running"]:
        return {"skipped": "시험 중"}
    _STATE["running"] = True
    out = {}
    try:
        blocked = M.app_only()
        t = table()
        for m in candidates():
            mid = m["model_id"]
            if mid in blocked:
                record(mid, "bad", "앱 전용")
                continue
            s = t.get(mid)
            age = time.time() - (s or {}).get("at", 0)
            if not force and s and ((s["state"] in ("ok", "loose") and age < RECHECK_S) or (s["state"] == "bad" and age < BAD_RECHECK_S)):
                continue
            st, why = _one("openrouter", mid)
            if st == "bad" and why == "앱 전용":
                M.mark_app_only(mid)
            if st == "unknown" and s and s.get("state") in ("ok", "loose", "bad"):
                continue   # 잠시 막힌 것뿐 — 예전 결과 유지
            record(mid, st, why)
            out[mid] = st
            if st == "bad":   # 내 모델·작가에 있으면 끔
                M.hide_everywhere(mid, why)
            time.sleep(GAP_S)
    finally:
        _STATE["running"] = False
        _STATE["last"] = datetime.now().strftime("%Y-%m-%d %H:%M")
    return out


def start_background() -> None:
    def loop():
        time.sleep(20)
        while True:
            try:
                run_all()
            except Exception:   # noqa: BLE001 — 시험이 실패해도 서버는 그대로
                pass
            time.sleep(6 * 3600)
    threading.Thread(target=loop, name="ai-probe", daemon=True).start()
