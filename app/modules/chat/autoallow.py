"""대화창 자동 허락 (v27, 병철 요청 2026-10-11 '로컬에서 돌리는 기업분석 요청에서 계속 내 허락을 받게 되는데 자동화').

노트북 Claude(대화창)가 파일을 고치거나 명령을 돌릴 때마다 [허락] 카드를 띄우던 것을, 병철이 켠 종류만 묻지 않고 허락한다.
- 종류: edit = C:\\orchestra 안 파일 고치기 · bash = 명령 실행 · read = C:\\orchestra 밖 파일 읽기
- 범위: 대화마다(threads) + 새 대화 기본값(default). 대화에 따로 정한 값이 있으면 그것, 없으면 기본값.
- 그래도 늘 묻는 것: 위험할 수 있는 명령(지우기·git push/reset·설치·프로세스 끄기 등), DB 파일을 읽기 전용이 아닌 방식으로 여는 명령,
  결정 기록(record_my_decision), orchestra 밖 MCP 도구. 늘 막는 것(engine.policy 의 deny: 비밀값 · 밖 파일 고치기 · data/.git 폴더)은 그대로 막는다.
- 자동으로 허락한 것도 chat_approvals 에 '자동 허락'으로 남는다 (무엇을 했는지 나중에 볼 수 있게).
저장: data/chat_autoallow.json (git 에 안 올라감)."""
from __future__ import annotations

import json
import re
import tempfile
from pathlib import Path
from typing import Optional

from app.core.db import DATA_DIR

KINDS = {"edit": "파일 고치기 (C:\\orchestra 안)", "bash": "명령 실행", "read": "C:\\orchestra 밖 파일 읽기"}
EDIT_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}
CMD_TOOLS = {"Bash", "PowerShell"}
READ_TOOLS = {"Read", "Glob", "Grep", "LS", "NotebookRead"}

# 자동으로 허락하지 않고 늘 묻는 명령 (되돌리기 어렵거나 노트북 밖에 영향)
DANGER_CMD = re.compile(
    r"(\brm\s+-[a-z]*[rf]|\brm\s+--recursive|\brmdir\b|\brd\s+/s|\bdel\s+/[sqf]|\bdel\b.*\*|Remove-Item\b|\bunlink\b"
    r"|\bgit\s+(push|reset\s+--hard|clean|checkout\s+--|restore\b|rebase|filter-branch|branch\s+-D|stash\s+(drop|clear)|commit\b|tag\s+-d)"
    r"|\bshutdown\b|\bformat\s+[a-z]:|Stop-Computer|Restart-Computer|\bcurl\b[^|]*\|\s*(sh|bash|iex|python)|\bwget\b[^|]*\|\s*(sh|bash)"
    r"|Invoke-Expression|\biex\b|\bpip3?\s+(un)?install|\bpython\S*\s+-m\s+pip\s+(un)?install|\bnpm\s+(i|install|uninstall)\b|\bwinget\b|\bchoco\b"
    r"|taskkill|Stop-Process|\bkill\b|\breg\s+(add|delete|import)|Set-ExecutionPolicy|schtasks|netsh|\bsc\s+(stop|delete|config)"
    r"|\bmv\b.*(\.git|data[\\/]|\.venv)|\bmove\b.*(\.git|data[\\/]))",
    re.I)
DB_FILE = re.compile(r"orchestra\.db", re.I)


def _path() -> Path:
    return Path(DATA_DIR) / "chat_autoallow.json"


def _load() -> dict:
    try:
        d = json.loads(_path().read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(d: dict) -> None:
    p = _path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")


def _clean(r: Optional[dict]) -> dict:
    return {k: bool((r or {}).get(k)) for k in KINDS}


def rules(tid: Optional[int]) -> dict:
    """{'edit': bool, 'bash': bool, 'read': bool, 'scope': 'thread'|'default'} — 이 대화에 지금 걸린 규칙."""
    d = _load()
    t = (d.get("threads") or {}).get(str(tid)) if tid is not None else None
    if t is not None:
        return {**_clean(t), "scope": "thread"}
    return {**_clean(d.get("default")), "scope": "default"}


def overview(tid: Optional[int]) -> dict:
    d = _load()
    return {"kinds": KINDS, "now": rules(tid), "default": _clean(d.get("default")),
            "thread": _clean((d.get("threads") or {}).get(str(tid))) if tid is not None and str(tid) in (d.get("threads") or {}) else None}


def set_rules(tid: Optional[int], values: dict, scope: str = "thread") -> dict:
    d = _load()
    v = _clean(values)
    if scope == "default":
        d["default"] = v
    elif scope == "reset" and tid is not None:
        (d.get("threads") or {}).pop(str(tid), None)
    else:
        if tid is None:
            raise ValueError("대화 번호가 필요합니다")
        d.setdefault("threads", {})[str(tid)] = v
    _save(d)
    return overview(tid)


def allow_kind(tid: int, kind: str) -> dict:
    """허락 카드의 '이 대화에서 이런 건 계속 허락' — 지금 규칙에 그 종류 하나를 더해 이 대화 규칙으로 저장."""
    if kind not in KINDS:
        raise ValueError(f"종류는 {list(KINDS)} 중 하나")
    r = rules(tid)
    r[kind] = True
    return set_rules(tid, r, "thread")


def kind_of(tool: str) -> Optional[str]:
    if tool in EDIT_TOOLS:
        return "edit"
    if tool in CMD_TOOLS:
        return "bash"
    if tool in READ_TOOLS:
        return "read"
    return None


def check(tid: int, tool: str, inp: dict) -> tuple[bool, str]:
    """(자동으로 허락해도 되나, 이유). engine.policy 가 'ask' 라고 한 것만 여기로 온다."""
    kind = kind_of(tool)
    if not kind:
        return False, "자동 허락 대상이 아닌 도구"
    if not rules(tid).get(kind):
        return False, f"'{KINDS[kind]}' 자동 허락이 꺼져 있음"
    if kind == "bash":
        cmd = str(inp.get("command") or "")
        if DANGER_CMD.search(cmd):
            return False, "되돌리기 어려울 수 있는 명령이라 자동으로 허락하지 않음"
        if DB_FILE.search(cmd) and "mode=ro" not in cmd:
            return False, "DB 파일을 읽기 전용(mode=ro)이 아닌 방식으로 여는 명령이라 자동으로 허락하지 않음"
    return True, f"자동 허락 — {KINDS[kind]}"


def own_scratch(path: str) -> bool:
    """노트북 Claude 가 스스로 만든 파일(도구 결과 보관 · 임시 폴더) — 밖이어도 읽기는 묻지 않는다."""
    p = str(path or "").replace("\\", "/").lower()
    if "/.claude/projects/" in p and "/tool-results/" in p:
        return True
    try:
        tmp = str(Path(tempfile.gettempdir()).resolve()).replace("\\", "/").lower()
        return bool(tmp) and str(Path(path).resolve()).replace("\\", "/").lower().startswith(tmp + "/")
    except (OSError, ValueError):
        return False
