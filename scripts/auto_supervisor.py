"""orchestra 자율 협업 감독 (병철 2026-12-01).

  Worker     = 로컬 Claude Code CLI (`claude -p`, 구독 로그인) — build_tasks.json 의 단계를 차례로 구현
  Supervisor = Gemini (Vertex AI: VERTEX_MODELS 순서 3.1 Pro Preview → 3 Pro Preview → 2.5 Pro, 불가 시 `gemini -p` CLI)
  사람       = 병철, 텔레그램 봇 (Long-Polling getUpdates — 외부 서버·Webhook 없음)

흐름 (한 단계):
  Claude 실행 → (한도면 WAITING_RATE_LIMIT 로 기다렸다가 같은 단계부터 자동 재개)
  → 안전 점검(.env 그대로·추적 파일 삭제 없음·워커 커밋 없음·돈 안전장치 기본값 그대로) + 테스트
  → Gemini 판정 PASS / REVISE / NEED_USER
     PASS      : 로컬 커밋(push 절대 없음) → 텔레그램 요약 → 다음 단계
     REVISE    : 수정 지시를 붙여 다시 (단계당 3회까지, 넘으면 NEED_USER)
     NEED_USER : 텔레그램으로 묻고 WAITING_FOR_USER
상태는 scripts/build_state.json 에 매번 저장 → 껐다 켜도 이어서.

실행:
  .venv\\Scripts\\python.exe scripts\\auto_supervisor.py            감독 루프 (처음엔 PAUSED — 텔레그램 /resume 으로 시작)
  .venv\\Scripts\\python.exe scripts\\auto_supervisor.py --check    CLI·Vertex 점검 + 텔레그램 ping → pong 기다림
  scripts\\run_supervisor.bat [bg|check|stop]

텔레그램 명령 (.env TELEGRAM_CHAT_ID 에서 온 것만):
  /status /pause /resume /approve /skip /help · ping · 그 밖의 글 = 병철 지시(다음 Claude 실행의 최우선 지시)
  v65: /ackman <티커> · /ackman_add <URL|글> · /ingest_ackman (에크먼 렌즈 — supervisor_ops)
  v66.1: /code <할 일> = 분류 없이 바로 코드 작업 등록 · 개발 지시 낱말이나 100자 이상 지시는 코드 작업 우선(code_priority)
  v78: /muse <기사 URL> [메모] [--later] · /muse_list (뮤즈 채널). .env MUSE_TELEGRAM_CHAT_ID(선택)를 넣으면 그 대화방(뮤즈)에서도
       /muse · /muse_list · /help 만 받는다 — /code·/news 같은 시스템 제어는 TELEGRAM_CHAT_ID 관리자만 (Telegram.origin · handle_muse).

v65 (2026-12-03) 단계 묶음 자동 시작 + '미리 구현된 단계' 검수:
  · 빌드가 끝난 상태(DONE)에서 build_tasks.json 에 단계가 새로 붙으면 감독이 알아서 RUNNING 으로 이어 간다 (base_head = 지금 HEAD).
  · 단계에 "prebuilt": {"base": 커밋, "paths": [파일…], "report": 구현 보고} 가 있으면 그 단계의 첫 시도는 Claude 를 다시 부르지 않고
    (이미 대화창의 Claude 세션이 구현·커밋함) base 이후 그 파일들의 diff 를 Gemini 가 검수한다. REVISE 가 나오면 그때부터는 보통처럼
    Claude 가 고치고 다시 검수. 묶음의 마지막 단계가 통과하면(restart_on_done) 웹 서버를 다시 켜고 텔레그램으로 보고한다.

v73 (2026-12-10) 이중 작업자 (Dual-Worker Failover):
  · 기본 작업자 = Claude(`claude -p`). 한도(rate/usage limit·429·reset…)면 build_state.json 에 claude_cooldown_until(해제 시각,
    모르면 +60분)을 적고 텔레그램 알림 뒤 같은 프롬프트 + git status·diff --stat 를 로컬 Gemini CLI(`gemini --yolo -p`)에 넘김.
  · 쿨다운 동안은 다음 단계도 Gemini CLI, 끝나면 Claude 가 다시 1순위. OAuth 세션 만료 등 인증 오류는 WAITING_FOR_USER(재로그인).
  · 둘 다 한도/실패일 때만 WAITING_RATE_LIMIT (15분 간격). Gemini 가 한 단계도 같은 안전 점검(+원격 ref)·테스트·검수를 거쳐 커밋.
  · /worker auto|claude|gemini 로 수동 고정 · /status 에 작업자·쿨다운 남은 시간.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Optional

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
TASKS_FILE = SCRIPTS / "build_tasks.json"
STATE_FILE = SCRIPTS / "build_state.json"
LOG_DIR = ROOT / "logs"
LOG_FILE = LOG_DIR / "supervisor.log"
CHECK_FILE = LOG_DIR / "supervisor_check.json"
STOP_FILE = SCRIPTS / "supervisor.stop"
ANNOUNCE_FILE = SCRIPTS / "supervisor_announce.txt"   # 있으면 켤 때 그 글을 텔레그램으로 한 번 보내고 지움
WATCH_FILES = (Path(__file__).resolve(), SCRIPTS / "supervisor_ops.py")   # 바뀌면 쉬는 틈에 스스로 다시 켬
_LOCK_SOCK = None
WIN = os.name == "nt"
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(SCRIPTS))


def _load_env() -> None:
    try:
        from dotenv import load_dotenv
        load_dotenv(ROOT / ".env")
        return
    except ImportError:
        pass
    p = ROOT / ".env"
    if p.exists():
        for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_load_env()

MAX_REVISE = 3                 # 단계당 재작업 상한 — 넘으면 NEED_USER
MAX_FAILS = 3                  # Claude 실행 연속 실패 상한 — 넘으면 WAITING_FOR_USER
RATE_RETRY_SEC = 15 * 60       # 한도 해제 시각을 모를 때 다시 떠보는 간격
CLAUDE_TIMEOUT = int(float(os.environ.get("SUPERVISOR_CLAUDE_TIMEOUT_MIN") or 120) * 60)
TEST_TIMEOUT = 20 * 60
LOCK_PORT = 47831              # 한 번에 하나만 돌게 (127.0.0.1 포트 하나를 잡아 둠)
DIFF_LIMIT = 180_000           # 검수에 넘기는 diff 글자 수 상한
NO_WINDOW = 0x08000000 if WIN else 0

TG_TOKEN = (os.environ.get("TELEGRAM_BOT_TOKEN") or "").strip()
TG_CHAT = (os.environ.get("TELEGRAM_CHAT_ID") or "").strip()
# v78: 뮤즈 전용 허용 대화방 (선택) — 이 대화방에서는 /muse · /muse_list · /help 만 받는다 (/code 등 시스템 제어는 TG_CHAT 관리자만)
MUSE_CHAT = (os.environ.get("MUSE_TELEGRAM_CHAT_ID") or "").strip()
MUSE_CMDS = ("/muse", "/muse_list", "/help", "/start")


def muse_command(text: str) -> Optional[str]:
    """뮤즈 대화방에서 허용된 명령이면 그 명령 이름, 아니면 None."""
    t = (text or "").strip()
    if not t.startswith("/"):
        return None
    cmd = t.split()[0].lower().split("@")[0]
    return cmd if cmd in MUSE_CMDS else None

# 무인 Claude 가 쓸 수 있는 도구 — 프로젝트 안 코드 고치기·로컬 테스트만
ALLOWED_TOOLS = [
    "Read", "Edit", "Write", "MultiEdit", "Glob", "Grep", "TodoWrite", "WebFetch", "WebSearch",
    "Bash(.venv/Scripts/python.exe:*)", "Bash(./.venv/Scripts/python.exe:*)", "Bash(.venv\\Scripts\\python.exe:*)",
    "Bash(python:*)", "Bash(py:*)",
    "Bash(git status:*)", "Bash(git diff:*)", "Bash(git log:*)", "Bash(git show:*)",
    "Bash(ls:*)", "Bash(cat:*)", "Bash(head:*)", "Bash(tail:*)", "Bash(grep:*)", "Bash(wc:*)", "Bash(mkdir:*)",
]
DENIED_TOOLS = [
    "Read(./.env)", "Edit(./.env)", "Write(./.env)", "Read(**/.env)", "Edit(**/.env)", "Write(**/.env)",
    "Bash(git push:*)", "Bash(git commit:*)", "Bash(git reset:*)", "Bash(git checkout:*)", "Bash(git clean:*)",
    "Bash(git rm:*)", "Bash(git restore:*)", "Bash(rm:*)", "Bash(del:*)", "Bash(rmdir:*)", "Bash(Remove-Item:*)",
    "mcp__orchestra-memory__apply_update",
]

# ---------------------------------------------------------------- 기록
_LOG_LOCK = threading.Lock()


def log(msg: str) -> None:
    line = f"[{datetime.now():%Y-%m-%d %H:%M:%S}] {msg}"
    if TG_TOKEN:
        line = line.replace(TG_TOKEN, "***")
    with _LOG_LOCK:
        try:
            print(line, flush=True)
        except Exception:   # noqa: BLE001 — pythonw 는 콘솔이 없음
            pass
        try:
            LOG_DIR.mkdir(exist_ok=True)
            with LOG_FILE.open("a", encoding="utf-8") as f:
                f.write(line + "\n")
        except OSError:
            pass


def now_s() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


# ---------------------------------------------------------------- 상태 (build_state.json)
DEFAULT_STATE: dict[str, Any] = {
    "status": "PAUSED",          # PAUSED · RUNNING · WAITING_RATE_LIMIT · WAITING_FOR_USER · DONE
    "paused_from": None,         # /pause 직전 상태
    "step": 0,                   # build_tasks.json 의 몇 번째 (0 = Step 1)
    "revise": 0,                 # 이번 단계 재작업 횟수
    "fails": 0,                  # Claude 실행 연속 실패
    "base_head": None,           # 이번 단계 시작 때 커밋 (diff 기준)
    "feedback": [],              # 이번 단계에 쌓인 지시 [{from: user|gemini, text, at, used}]
    "pending": None,             # 사람을 기다리는 사안 {kind, question, at}
    "rate_until": None,          # 한도 해제를 다시 볼 시각
    "last_summary": "",
    "last_reviewer": "",
    "started_step": None,        # v67 큐 브리핑: 경과 시간을 재는 단계 번호(0부터)
    "step_started": None,        # v67 그 단계가 처음 시작된 시각
    "worker_mode": "auto",       # v73 auto(Claude 우선 → 한도면 Gemini CLI) · claude · gemini (/worker)
    "active_worker": "claude",   # v73 지금(마지막) 단계를 맡은 작업자
    "claude_cooldown_until": None,   # v73 Claude 한도 해제 예정 시각 — 그 전까지는 Gemini CLI 가 맡음
    "tg_offset": None,
    "history": [],
    "updated_at": None,
}


class State:
    def __init__(self) -> None:
        self.lock = threading.RLock()
        self.wake = threading.Event()
        self.d = dict(DEFAULT_STATE)
        if STATE_FILE.exists():
            try:
                self.d.update(json.loads(STATE_FILE.read_text(encoding="utf-8")))
            except (OSError, ValueError) as e:
                log(f"build_state.json 을 읽지 못해 새로 시작: {e}")
        if self.d.get("status") == "RUNNING_NOW":
            self.d["status"] = "RUNNING"

    def save(self) -> None:
        with self.lock:
            self.d["updated_at"] = now_s()
            tmp = STATE_FILE.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.d, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(tmp, STATE_FILE)

    def __getitem__(self, k):
        with self.lock:
            return self.d.get(k)

    def set(self, **kw) -> None:
        with self.lock:
            self.d.update(kw)
            self.save()
        self.wake.set()


def load_tasks() -> list[dict]:
    data = json.loads(TASKS_FILE.read_text(encoding="utf-8"))
    return data["tasks"] if isinstance(data, dict) else data


TASKS_LOCK = threading.RLock()   # v67: build_tasks.json 쓰기(접수·/cancel)를 한 번에 하나만

# v67: '작업 목록' · '대기열 보여줘' 같은 짧은 물음 = /queue (고치라는 말이 섞이면 코드 작업으로 둠)
QUEUE_ASK_RE = re.compile(r"(작업\s*목록|대기\s*열|대기\s*작업|작업\s*큐|큐\s*(현황|보여|상태)|^\s*queue\s*$)", re.I)
QUEUE_EDIT_RE = re.compile(r"(고쳐|수정|추가|바꿔|구현|개선|버그|삭제|빼)")


def is_queue_query(text: str) -> bool:
    t = (text or "").strip()
    return bool(t) and not t.startswith("/") and len(t) <= 40 and bool(QUEUE_ASK_RE.search(t)) and not QUEUE_EDIT_RE.search(t)


def task_brief(task: dict, n: int = 70) -> str:
    """대기 작업 1줄 요약 — 제목 그대로(길면 자름)."""
    t = " ".join(str(task.get("title") or task.get("id") or "(제목 없음)").split())
    return t if len(t) <= n else t[: n - 1] + "…"


def task_detail(task: dict, n: int = 300) -> str:
    """지금 단계의 상세 내용 — goal 앞부분 (텔레그램 요청 머리말은 뺌)."""
    g = str(task.get("goal") or "").replace("병철이 텔레그램으로 요청한 코드 작업:", "").strip()
    g = " ".join(g.split())
    return g if len(g) <= n else g[: n - 1] + "…"


def fmt_elapsed(since: Optional[str]) -> str:
    try:
        sec = int((datetime.now() - datetime.strptime(str(since), "%Y-%m-%d %H:%M:%S")).total_seconds())
    except (TypeError, ValueError):
        return "알 수 없음"
    sec = max(0, sec)
    h, m = divmod(sec // 60, 60)
    return (f"{h}시간 {m}분" if h else f"{m}분") if sec >= 60 else f"{sec}초"


def time_left(until: datetime) -> str:
    """v73 남은 시간 '1시간 5분' / '3분'."""
    sec = max(0, int((until - datetime.now()).total_seconds()))
    h, m = divmod((sec + 59) // 60, 60)
    return f"{h}시간 {m}분" if h else f"{m}분"


# ---------------------------------------------------------------- 텔레그램 (Long-Polling)
class Telegram:
    def __init__(self, token: str, chat_id: str) -> None:
        self.token, self.chat = token, str(chat_id)

    def api(self, method: str, http_timeout: float = 30, **params) -> Any:
        """httpx 우선 (윈도우 urllib 이 WinError 10035 를 내는 일이 있어서), 잠깐 끊기면 3번까지 다시."""
        last: Optional[Exception] = None
        for attempt in range(3):
            try:
                return self._api_once(method, http_timeout, **params)
            except RuntimeError:
                raise
            except Exception as e:   # noqa: BLE001 — 네트워크 일시 오류
                last = e
                time.sleep(2 * (attempt + 1))
        raise RuntimeError(f"텔레그램 {method} 연결 실패: {type(last).__name__}: {str(last).replace(self.token, '***')}")

    def _api_once(self, method: str, http_timeout: float, **params) -> Any:
        url = f"https://api.telegram.org/bot{self.token}/{method}"
        try:
            import httpx
            r = httpx.post(url, json=params, timeout=httpx.Timeout(http_timeout, connect=15))
            j = r.json()
            if not j.get("ok"):
                raise RuntimeError(f"텔레그램 {method} 실패 {j.get('error_code')}: {j.get('description')}")
            return j.get("result")
        except ImportError:
            pass
        body = json.dumps(params).encode("utf-8")
        req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=http_timeout) as r:
                j = json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            try:
                j = json.loads(e.read().decode("utf-8"))
            except Exception:   # noqa: BLE001
                raise RuntimeError(f"텔레그램 {method} HTTP {e.code}") from None
        if not j.get("ok"):
            raise RuntimeError(f"텔레그램 {method} 실패 {j.get('error_code')}: {j.get('description')}")
        return j.get("result")

    def send(self, text: str) -> None:
        text = text or "(빈 메시지)"
        for i in range(0, len(text), 3900):
            for attempt in range(3):
                try:
                    self.api("sendMessage", chat_id=self.chat, text=text[i:i + 3900], disable_web_page_preview=True)
                    break
                except Exception as e:   # noqa: BLE001
                    log(f"텔레그램 보내기 실패({attempt + 1}/3): {e}")
                    time.sleep(3 * (attempt + 1))

    def skip_backlog(self) -> int:
        """처음 켤 때 예전에 쌓인 메시지는 건너뜀 → 다음 offset."""
        res = self.api("getUpdates", offset=-1, timeout=0) or []
        return (res[-1]["update_id"] + 1) if res else 0

    def updates(self, offset: Optional[int], wait: int = 50) -> list[dict]:
        params: dict[str, Any] = {"timeout": wait, "allowed_updates": ["message"]}
        if offset is not None:
            params["offset"] = offset
        try:
            return self.api("getUpdates", http_timeout=wait + 15, **params) or []
        except RuntimeError as e:
            if "409" in str(e) and "webhook" in str(e).lower():
                log("Webhook 이 걸려 있어 getUpdates 가 막힘 → deleteWebhook")
                self.api("deleteWebhook", drop_pending_updates=False)
                return []
            raise

    def origin(self, upd: dict, muse_chat: Optional[str] = None) -> tuple[Optional[str], Optional[str]]:
        """v78: ('admin', 글) — 병철 대화방 · ('muse', 글) — MUSE_TELEGRAM_CHAT_ID 대화방 · (None, None) — 그 밖 (무시)."""
        msg = upd.get("message") or {}
        cid = str((msg.get("chat") or {}).get("id"))
        text = (msg.get("text") or "").strip() or None
        if cid == self.chat:
            return "admin", text
        mc = MUSE_CHAT if muse_chat is None else str(muse_chat)
        if mc and cid == mc:
            return "muse", text
        log(f"허용되지 않은 대화방의 메시지 무시 (chat={cid}, from={(msg.get('from') or {}).get('id')})")
        return None, None

    def send_to(self, chat: str, text: str) -> None:
        """v78: 다른 대화방(뮤즈)으로 답장."""
        text = text or "(빈 메시지)"
        for i in range(0, len(text), 3900):
            try:
                self.api("sendMessage", chat_id=str(chat), text=text[i:i + 3900], disable_web_page_preview=True)
            except Exception as e:   # noqa: BLE001
                log(f"뮤즈 대화방 보내기 실패: {e}")

    def mine(self, upd: dict) -> Optional[str]:
        """병철 대화방에서 온 글만 돌려줌. 다른 사람이면 None."""
        msg = upd.get("message") or {}
        if str((msg.get("chat") or {}).get("id")) != self.chat:
            who = (msg.get("from") or {}).get("id")
            log(f"허용되지 않은 대화방의 메시지 무시 (chat={ (msg.get('chat') or {}).get('id') }, from={who})")
            return None
        return (msg.get("text") or "").strip() or None


# ---------------------------------------------------------------- 명령 실행 도우미
def sh(args: list[str], timeout: float = 120, input_text: Optional[str] = None, env: Optional[dict] = None) -> tuple[int, str, str]:
    try:
        p = subprocess.run(args, cwd=str(ROOT), input=input_text, capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=timeout, env=env, creationflags=NO_WINDOW)
        return p.returncode, p.stdout or "", p.stderr or ""
    except subprocess.TimeoutExpired as e:
        out = e.stdout.decode("utf-8", "replace") if isinstance(e.stdout, bytes) else (e.stdout or "")
        return 124, out, f"시간 초과 ({int(timeout)}초)"
    except OSError as e:
        return 127, "", f"실행 못 함: {e}"


def git(*a: str, timeout: float = 120) -> str:
    rc, out, err = sh(["git", *a], timeout=timeout)
    if rc != 0:
        raise RuntimeError(f"git {' '.join(a)} 실패: {err.strip()[:300]}")
    return out


def _touches_app(porcelain: str) -> bool:
    """git status --porcelain 에 서버가 읽는 코드(app/·config/)가 있으면 True — 서버를 다시 켜야 반영된다."""
    return any(l.split()[-1].startswith(("app/", "config/")) for l in (porcelain or "").splitlines() if l.strip())


def venv_python() -> str:
    p = ROOT / ".venv" / ("Scripts/python.exe" if WIN else "bin/python")
    return str(p) if p.exists() else sys.executable


def file_hash(p: Path) -> str:
    try:
        return hashlib.sha256(p.read_bytes()).hexdigest()
    except OSError:
        return "missing"


# ---------------------------------------------------------------- Claude (Worker)
def find_claude() -> Optional[str]:
    try:
        from app.modules.chat import engine
        p, _ = engine.find_cli()
        if p:
            return str(p)
    except Exception:   # noqa: BLE001
        pass
    return shutil.which("claude.exe" if WIN else "claude") or shutil.which("claude")


def claude_env() -> dict:
    env = dict(os.environ)
    try:
        from app.modules.chat import engine
        env.update(engine._env())   # 구독 로그인(전용 열쇠) — API 요금이 나가지 않게
    except Exception:   # noqa: BLE001
        env["ANTHROPIC_API_KEY"] = ""
    for k in ("TELEGRAM_BOT_TOKEN", "GEMINI_PAID_API_KEY", "TOSS_CLIENT_SECRET"):   # 워커에게 필요 없는 비밀은 빼고
        env.pop(k, None)
    return env


RATE_PAT = re.compile(r"usage limit|rate[ _-]?limit|\b429\b|limit reached|hit your limit|limit will reset|"
                      r"try again|resets? (at|in)?|overloaded|too many requests", re.I)


def is_rate_limited(text: str) -> bool:
    return bool(RATE_PAT.search(text or ""))


def parse_reset(text: str) -> Optional[datetime]:
    """한도 메시지에서 해제 시각 찾기 → 로컬 시각 (+2분 여유). 못 찾으면 None."""
    t = text or ""
    m = re.search(r"\|(\d{10})\b", t) or re.search(r"reset[s]?[^0-9]{0,20}(\d{10})\b", t)
    if m:
        return datetime.fromtimestamp(int(m.group(1))) + timedelta(minutes=2)
    m = re.search(r"(?:try again|resets?)\s+in\s+(\d+)\s*(second|sec|minute|min|hour|hr)", t, re.I)
    if m:
        n, unit = int(m.group(1)), m.group(2).lower()
        sec = n * (3600 if unit.startswith("h") else 60 if unit.startswith("m") else 1)
        return datetime.now() + timedelta(seconds=sec + 120)
    m = re.search(r"resets?\s+(?:at\s+)?(\d{1,2})(?::(\d{2}))?\s*(am|pm)?", t, re.I)
    if m:
        h, mi, ap = int(m.group(1)), int(m.group(2) or 0), (m.group(3) or "").lower()
        if ap == "pm" and h < 12:
            h += 12
        if ap == "am" and h == 12:
            h = 0
        if 0 <= h < 24 and 0 <= mi < 60:
            dt = datetime.now().replace(hour=h, minute=mi, second=0, microsecond=0)
            if dt <= datetime.now():
                dt += timedelta(days=1)
            return dt + timedelta(minutes=2)
    return None


def run_claude(prompt: str, timeout: float = CLAUDE_TIMEOUT, probe: bool = False) -> dict:
    """→ {ok, rate_limited, reset, text, error, cost}"""
    exe = find_claude()
    if not exe:
        return {"ok": False, "rate_limited": False, "error": "claude 실행 파일을 찾지 못함", "text": ""}
    args = [exe, "-p", "--output-format", "json"]
    if probe:
        args += ["--max-turns", "1"]
    else:
        args += ["--permission-mode", "acceptEdits",
                 "--allowedTools", ",".join(ALLOWED_TOOLS), "--disallowedTools", ",".join(DENIED_TOOLS)]
    rc, out, err = sh(args, timeout=timeout, input_text=prompt, env=claude_env())
    text, is_error, cost = out.strip(), rc != 0, None
    for chunk in reversed([out.strip()] + out.strip().splitlines()):
        try:
            j = json.loads(chunk)
        except ValueError:
            continue
        if isinstance(j, dict) and ("result" in j or j.get("type") == "result"):
            text = str(j.get("result") or "")
            is_error = bool(j.get("is_error")) or rc != 0
            cost = j.get("total_cost_usd")
            break
    blob = f"{text}\n{err}"
    # v73 인증 만료(OAuth session expired 등)는 한도가 아님 → 재로그인 알림
    if (is_error or len(text) < 600) and is_auth_error(blob) and rc != 124:
        return {"ok": False, "rate_limited": False, "auth_error": True, "text": text, "error": blob.strip()[:500]}
    # 한도 판단: 실패했거나 답이 짧을 때만 (정상 결과 글 속 'try again' 같은 낱말에 속지 않게)
    if (is_error or len(text) < 600) and is_rate_limited(blob) and rc != 124:
        return {"ok": False, "rate_limited": True, "reset": parse_reset(blob), "text": text, "error": blob.strip()[:500]}
    if is_error:
        return {"ok": False, "rate_limited": False, "text": text, "error": (err.strip() or text)[-1500:] or f"종료 코드 {rc}"}
    return {"ok": True, "rate_limited": False, "text": text, "error": "", "cost": cost}


# v73 인증 만료 — 한도와 달리 기다려도 풀리지 않으므로 Gemini 로 넘기지 않고 병철에게 재로그인을 부탁
AUTH_PAT = re.compile(r"oauth[^\n]{0,60}(expired|revoked|invalid)|session (has )?expired|token (has )?expired|"
                      r"please run /login|run [`'\"]?claude (/)?login|not logged in|invalid api key|authentication[_ ]error|"
                      r"invalid[_ ]grant|\b401\b", re.I)
# Gemini CLI 한도 (무료 몫 소진)
GEMINI_RATE_PAT = re.compile(r"quota|resource[_ ]exhausted|exhausted|rate[ _-]?limit|\b429\b|too many requests|"
                             r"usage limit|limit reached", re.I)


def is_auth_error(text: str) -> bool:
    return bool(AUTH_PAT.search(text or ""))


# ---------------------------------------------------------------- v73 Gemini CLI (예비 Worker)
CLAUDE_COOLDOWN_MIN = int(float(os.environ.get("SUPERVISOR_CLAUDE_COOLDOWN_MIN") or 60))   # 해제 시각을 모를 때
GEMINI_WORKER_ARGS = (os.environ.get("SUPERVISOR_GEMINI_WORKER_ARGS") or "--yolo").split()   # 비대화형 파일 수정 허용
WORKER_MODES = ("auto", "claude", "gemini")
WORKER_LABEL = {"claude": "Claude", "gemini": "Gemini CLI"}


def find_gemini() -> Optional[str]:
    return shutil.which("gemini.cmd" if WIN else "gemini") or shutil.which("gemini")


def gemini_env() -> dict:
    env = dict(os.environ)
    for k in ("TELEGRAM_BOT_TOKEN", "GEMINI_PAID_API_KEY", "TOSS_CLIENT_SECRET", "ANTHROPIC_API_KEY"):   # 유료 키는 넘기지 않음
        env.pop(k, None)
    return env


def run_gemini_worker(prompt: str, timeout: float = CLAUDE_TIMEOUT, probe: bool = False) -> dict:
    """로컬 Gemini CLI 로 단계 구현 → run_claude 와 같은 모양 {ok, rate_limited, reset, text, error}."""
    exe = find_gemini()
    if not exe:
        return {"ok": False, "rate_limited": False, "error": "gemini CLI 실행 파일을 찾지 못함", "text": ""}
    if probe:
        args = [exe, "-p", "한 단어로 pong 이라고만 답하세요."]
        prompt_in = None
    else:
        args = [exe, *GEMINI_WORKER_ARGS, "-p", "표준입력으로 받은 작업 지시를 그대로 따라 이 저장소의 파일을 고치고 테스트를 돌리세요."]
        prompt_in = prompt
    rc, out, err = sh(args, timeout=timeout, input_text=prompt_in, env=gemini_env())
    text = out.strip()
    blob = f"{text}\n{err}"
    if rc != 0 and is_auth_error(blob):
        return {"ok": False, "rate_limited": False, "auth_error": True, "text": text, "error": blob.strip()[-800:]}
    if (rc != 0 or not text) and rc != 124 and GEMINI_RATE_PAT.search(blob):
        return {"ok": False, "rate_limited": True, "reset": parse_reset(blob), "text": text, "error": blob.strip()[-800:]}
    if rc != 0:
        return {"ok": False, "rate_limited": False, "text": text, "error": (err.strip() or text)[-1500:] or f"종료 코드 {rc}"}
    return {"ok": True, "rate_limited": False, "text": text, "error": ""}


def gemini_worker_prompt(base_prompt: str, status: str, diffstat: str) -> str:
    """Claude 에게 주던 프롬프트 그대로 + 인계 맥락 + 같은 보안 제약(사후 git diff 로도 검사)."""
    return "\n".join([
        "# 작업자 인계 — Claude 가 사용량 한도에 닿아 Gemini CLI 인 네가 이 단계를 이어서 맡는다.",
        "아래 '직전 진행 맥락'은 Claude 가 남긴 작업 중 변경일 수 있다. 이미 된 부분은 살리고 모자란 부분을 채워 끝까지 구현·테스트하라.",
        "",
        "## 절대 금지 (감독이 끝난 뒤 git diff·.env 해시·원격 ref 로 검사해 어기면 커밋하지 않는다)",
        "- .env 파일을 읽거나 고치지 말 것 (cat·type·Get-Content 포함).",
        "- git push · git commit · git reset · git checkout · git clean · git rm · git restore 금지.",
        "- 파일 삭제 금지 (rm · del · rmdir · Remove-Item · 강제 삭제 옵션 포함). 옛 코드는 지우지 않는다.",
        "- 텔레그램·유료 API 를 실제로 부르는 명령 금지. 테스트는 `.venv/Scripts/python.exe -m pytest -q tests` 로 돌린다.",
        "",
        "## 직전 진행 맥락",
        "### git status --porcelain", status.strip() or "(변경 없음)",
        "### git diff --stat (이번 단계 시작 이후)", diffstat.strip() or "(변경 없음)",
        "",
        "---",
        base_prompt,
    ])


def worker_prompt(task: dict, idx: int, total: int, feedback: list[dict]) -> str:
    user_fb = [f for f in feedback if f.get("from") == "user"]
    gem_fb = [f for f in feedback if f.get("from") == "gemini"]
    lines = ["너는 orchestra 프로젝트(C:\\orchestra)의 구현 담당(Worker)이다. 무인 실행 중이라 질문할 수 없다 — "
             "CLAUDE.md 와 관련 docs/modules/*.md 를 읽고 합리적으로 판단해 이번 단계를 끝까지 구현하라.", ""]
    if user_fb:
        lines += ["## ★ 최우선 — 병철(사용자)의 지시 (다른 모든 지시보다 우선)"]
        lines += [f"- ({f.get('at')}) {f.get('text')}" for f in user_fb] + [""]
    if gem_fb:
        lines += ["## 감독(Gemini)의 수정 지시 — 지난 시도에서 고칠 점 (가장 아래가 최신)"]
        lines += [f"- ({f.get('at')}) {f.get('text')}" for f in gem_fb[-3:]] + [""]
    lines += [f"## 이번 단계: Step {idx + 1}/{total} — {task.get('title')}", "", str(task.get("goal") or ""), ""]
    if task.get("spec"):
        lines += ["### 만들 것"] + [f"- {s}" for s in task["spec"]] + [""]
    if task.get("acceptance"):
        lines += ["### 통과 기준 (감독이 이것으로 검수함)"] + [f"- {s}" for s in task["acceptance"]] + [""]
    lines += [
        "### 반드시 지킬 것",
        "- .env 를 읽거나 고치지 말 것. 새 환경변수는 코드 기본값 + docs/modules/<모듈>.md 에 적기.",
        "- 파일 삭제 금지 (프로젝트 규칙상 옛 코드·화면도 지우지 않음). git commit · git push 금지 — 감독이 검수 후 로컬 커밋한다.",
        "- 돈 안전장치 유지: ENABLE_VERTEX 스위치, Vertex 하루 $6 · 전체 $270 · 2027-02-28 자동 종료(app/core/google_spend.py),"
        " GEMINI_PAID_API_KEY 매달 $10 상한, VERTEX_MODELS 순서 3.1 Pro Preview → 3 Pro Preview → 2.5 Pro. 돈이 드는 새 호출은 반드시 google_spend.allow()/add() 를 거친다.",
        "- 기존 API 를 깨지 말 것. 스키마 변경은 기존 데이터를 보존하는 마이그레이션(CREATE TABLE IF NOT EXISTS · ALTER ADD COLUMN).",
        "- 테스트는 tests/ 에 pytest 로 추가하고 `.venv/Scripts/python.exe -m pytest -q tests` 로 직접 돌려 통과시킬 것."
        " 테스트는 네트워크·유료 API 없이(가짜 응답·임시 DB) 돌아야 한다. pytest 가 없으면 `.venv/Scripts/python.exe -m pip install pytest` 후 requirements.txt 에 추가.",
        "- 외부 소스 하나가 실패해도 전체가 멈추지 않게 (try/except + health_log 기록).",
        "- 비밀값은 코드·로그·화면에 절대 노출 금지. 사용자는 머신러닝을 모른다 — 문서 설명은 쉽게.",
        "",
        "### 끝나면",
        "마지막 답에 한국어로: 바꾼/만든 파일 목록, 테스트 명령과 결과(통과 개수), 남은 한계 — 짧게.",
    ]
    return "\n".join(lines)


# ---------------------------------------------------------------- 점검·테스트
def remote_refs() -> str:
    """v73 원격 추적 ref 스냅숏 — 작업자 실행 전후가 같으면 push(·fetch) 흔적 없음."""
    try:
        return git("for-each-ref", "--format=%(refname) %(objectname)", "refs/remotes")
    except RuntimeError as e:
        return f"(읽지 못함: {e})"


def safety_checks(env_hash_before: str, base: str, refs_before: Optional[str] = None) -> list[dict]:
    res: list[dict] = []

    def add(name: str, ok: bool, detail: str = "") -> None:
        res.append({"check": name, "ok": bool(ok), "detail": detail})

    add(".env 변경 없음", file_hash(ROOT / ".env") == env_hash_before)
    gs = (ROOT / "app/core/google_spend.py").read_text(encoding="utf-8", errors="replace") if (ROOT / "app/core/google_spend.py").exists() else ""
    add("Vertex 하루 $6 기본값", bool(re.search(r'"VERTEX_DAY_USD"\s*,\s*6(\.0+)?\s*\)', gs)))
    add("Vertex 전체 $270 기본값", bool(re.search(r'"VERTEX_BUDGET_USD"\s*,\s*270(\.0+)?\s*\)', gs)))
    add("Vertex 2027-02-28 자동 종료", "2027-02-28" in gs and "until" in gs)
    add("유료 키 매달 $10 기본값", bool(re.search(r'"YT_PAID_MONTH_USD"\s*,\s*10(\.0+)?\s*\)', gs)))
    vx = (ROOT / "app/modules/chat/vertex.py").read_text(encoding="utf-8", errors="replace") if (ROOT / "app/modules/chat/vertex.py").exists() else ""
    add("ENABLE_VERTEX 스위치", "ENABLE_VERTEX" in vx and "def enabled" in vx)
    order = [m.strip() for m in (os.environ.get("VERTEX_MODELS") or "").split(",") if m.strip()]
    want = ["gemini-3.1-pro-preview", "gemini-3-pro-preview", "gemini-2.5-pro"]
    add("VERTEX_MODELS 순서 3.1 → 3 → 2.5", order[:3] == want, ",".join(order))
    try:
        deleted = [l[1:].strip() for l in git("diff", "--name-status", base).splitlines() if l.startswith("D")]
        deleted += [l[3:].strip() for l in git("status", "--porcelain").splitlines() if l[:2].strip() == "D"]
        add("추적 파일 삭제 없음", not deleted, ", ".join(sorted(set(deleted)))[:500])
    except RuntimeError as e:
        add("추적 파일 삭제 없음", False, str(e))
    try:
        head = git("rev-parse", "HEAD").strip()
        add("워커가 직접 커밋하지 않음", head == base, "" if head == base else f"HEAD {base[:8]} → {head[:8]}")
    except RuntimeError as e:
        add("워커가 직접 커밋하지 않음", False, str(e))
    remote = git("remote").strip()
    add("git push 차단 (무인 Claude 의 push 도구 금지)", True, f"원격 저장소: {remote or '없음'}")
    if refs_before is not None:
        add("원격 ref 그대로 (push 흔적 없음)", remote_refs() == refs_before)
    return res


def run_tests() -> dict:
    py = venv_python()
    parts, ok = [], True
    if (ROOT / "tests").is_dir():
        rc, out, err = sh([py, "-m", "pytest", "-q", "tests"], timeout=TEST_TIMEOUT)
        if rc == 1 and "No module named pytest" in err:
            parts.append("pytest 가 깔려 있지 않음")
            ok = False
        else:
            parts.append(f"$ pytest -q tests  (종료 코드 {rc})\n{(out + err)[-6000:]}")
            ok = ok and rc in (0, 5)    # 5 = 모은 테스트 없음
    else:
        parts.append("tests/ 폴더 없음 — pytest 생략")
    rc, out, err = sh([py, "-m", "compileall", "-q", "app", "scripts"], timeout=300)
    parts.append(f"$ compileall app scripts  (종료 코드 {rc})\n{(out + err)[-2000:]}")
    ok = ok and rc == 0
    rc, out, err = sh([py, "-c", "import app.main; print('import app.main OK')"], timeout=300)
    parts.append(f"$ import app.main  (종료 코드 {rc})\n{(out + err)[-2000:]}")
    ok = ok and rc == 0
    return {"ok": ok, "text": "\n\n".join(parts)}


# ---------------------------------------------------------------- Gemini (Supervisor)
REVIEW_RULE = """너는 orchestra 프로젝트의 검수자(Supervisor)다. Worker(Claude)가 한 단계를 구현했다.
작업 명세·통과 기준·git 변경·테스트 결과·자동 안전 점검을 보고 판정하라.
반드시 JSON 객체 하나만 출력한다:
{"verdict": "PASS" | "REVISE" | "NEED_USER",
 "summary": "한국어 3줄 — 무엇이 바뀌었고 테스트 결과가 어떤지 (줄바꿈 \\n 으로 3줄)",
 "fix_instructions": "REVISE 일 때 Worker 에게 줄 구체적 수정 지시 (파일·함수·기대 동작). 아니면 빈 글",
 "question_for_user": "NEED_USER 일 때 병철에게 물을 핵심 질문 하나 (선택지가 있으면 함께). 아니면 빈 글"}
판정 기준:
- PASS: 통과 기준을 실질적으로 충족, 테스트 통과, 안전 점검 모두 통과, 기존 기능을 깨는 흔적 없음.
- REVISE: 고칠 수 있는 결함 (테스트 실패, 기준 누락, 안전장치 훼손, 버그, 비밀값 노출, 삭제된 파일 등).
- NEED_USER: 돈·외부 계정·법적 판단·구조적 선택처럼 사람이 정해야 하는 것, 또는 명세가 모순될 때.
필수 체크: 기존 안전장치(ENABLE_VERTEX 스위치, Vertex 하루 $6 / 전체 $270 / 2027-02-28 자동 종료,
GEMINI_PAID_API_KEY 매달 $10 상한, 모델 순서 3.1 Pro Preview → 3 Pro Preview → 2.5 Pro)가 훼손되지 않았는가, 테스트가 통과했는가."""


def _json_from(text: str) -> dict:
    t = (text or "").strip()
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", t)
    try:
        return json.loads(t)
    except ValueError:
        a, b = t.find("{"), t.rfind("}")
        if a >= 0 and b > a:
            return json.loads(t[a:b + 1])
        raise


def gemini_review(prompt: str, what: str) -> tuple[dict, str]:
    """→ (판정 dict, 검수자 이름). 둘 다 안 되면 RuntimeError."""
    errs = []
    try:
        from app.modules.chat import vertex as V
        ok, why = V.ready()
        if ok:
            data, use = V.generate(prompt, REVIEW_RULE, max_tokens=16384, json_mode=True, timeout=600, what=what)
            if isinstance(data, dict):
                return data, f"{use.get('model')} (${use.get('usd', 0):.3f})"
            errs.append("Vertex 답이 JSON 객체가 아님")
        else:
            errs.append(f"Vertex 못 씀: {why}")
    except Exception as e:   # noqa: BLE001
        errs.append(f"Vertex 실패: {type(e).__name__}: {str(e)[:300]}")
    gem = shutil.which("gemini")
    if gem:
        rc, out, err = sh([gem, "-p", "표준입력으로 받은 검수 자료를 읽고, 맨 위 규칙대로 JSON 객체 하나만 출력하세요."],
                          timeout=900, input_text=REVIEW_RULE + "\n\n" + prompt)
        if rc == 0:
            try:
                return _json_from(out), "gemini CLI"
            except ValueError:
                errs.append("gemini CLI 답이 JSON 이 아님")
        else:
            errs.append(f"gemini CLI 실패({rc}): {(err or out).strip()[:300]}")
    else:
        errs.append("gemini CLI 없음")
    raise RuntimeError(" / ".join(errs))


def review_prompt(task: dict, idx: int, total: int, worker_text: str, checks: list[dict], tests: dict,
                  status: str, diff: str, revise: int) -> str:
    if len(diff) > DIFF_LIMIT:
        diff = diff[:DIFF_LIMIT] + f"\n... (diff 가 길어 {len(diff) - DIFF_LIMIT}자 생략)"
    return "\n".join([
        f"# 작업 명세 — Step {idx + 1}/{total}: {task.get('title')} (재작업 {revise}/{MAX_REVISE})",
        json.dumps(task, ensure_ascii=False, indent=1), "",
        "# Worker 마지막 보고", (worker_text or "")[-4000:], "",
        "# 자동 안전 점검", json.dumps(checks, ensure_ascii=False, indent=1), "",
        f"# 테스트 ({'통과' if tests['ok'] else '실패'})", tests["text"], "",
        "# git status --porcelain", status or "(변경 없음)", "",
        "# git diff (이번 단계 시작 이후, 새 파일 포함)", diff or "(변경 없음)",
    ])


# ---------------------------------------------------------------- 감독
class Supervisor:
    def __init__(self, tg: Optional[Telegram]) -> None:
        self.st = State()
        self.tg = tg
        self.busy = False      # Claude/검수 중
        self.ops: dict[str, float] = {}   # v60 운영 명령 중 돌고 있는 것 → 시작 시각
        self.ops_lock = threading.Lock()
        self.mtimes = {p: p.stat().st_mtime for p in WATCH_FILES if p.exists()}

    # ----- v60 운영 모드: 즉시 실행 명령은 따로 도는 일꾼에서 (텔레그램 받기를 막지 않게)
    def spawn(self, name: str, fn, *args) -> None:
        with self.ops_lock:
            if name in self.ops:
                self.say(f"ⓘ {name} 이(가) 이미 돌고 있습니다 ({int(time.time() - self.ops[name])}초째). 끝나면 결과를 보냅니다.")
                return
            self.ops[name] = time.time()

        def go():
            try:
                out = fn(*args)
                if out:
                    self.say(out)
            except Exception as e:   # noqa: BLE001
                log(f"{name} 오류: " + traceback.format_exc())
                self.say(f"⚠ {name} 실패: {type(e).__name__}: {str(e)[:400]}")
            finally:
                with self.ops_lock:
                    self.ops.pop(name, None)
        threading.Thread(target=go, daemon=True, name=f"op-{name}").start()

    def route_text(self, text: str) -> None:
        """빌드가 끝난 뒤(DONE) 일반 글 → Gemini 의도 분류 → 즉시 실행, 코드 작업만 Claude(+Gemini 검수)에게."""
        import supervisor_ops as OPS
        # v66.1: 개발 지시(낱말·100자 이상)가 먼저 → v65 '에크먼 + 티커 + 분석' 은 바로 /ackman → Gemini 분류
        d = OPS.code_priority(text) or OPS.ackman_intent(text) or OPS.classify(text)
        it = d.get("intent")
        if it == "ACKMAN" and d.get("ticker"):
            return self.spawn(f"/ackman {d['ticker']}", OPS.ackman_report, str(d["ticker"]), self.say)
        log(f"의도 {it} ({d.get('by')}) ← {text[:80]}")
        if it == "RUN_NEWS":
            return self.cmd_news()
        if it == "INGEST_IB":
            return self.spawn("/ingest", OPS.run_ingest, self.say)
        if it == "CHECK_HEALTH":
            return self.spawn("/health", OPS.health_report)
        if it == "QUERY_TICKER" and d.get("ticker"):
            return self.spawn(f"/ticker {d['ticker']}", OPS.ticker_report, str(d["ticker"]))
        if it == "CODE_TASK":
            return self.queue_code_task(str(d.get("task") or text), text)
        return self.spawn("/ask", OPS.ask, str(d.get("question") or text))

    def cmd_news(self, force: bool = False) -> None:
        import supervisor_ops as OPS
        if "/news" in self.ops:
            return self.say("ⓘ 신문을 이미 만들고 있습니다. 끝나면 1면을 보내 드립니다.")
        self.say("📰 오늘자 신문 생성(수집 → 근거 카드 추출 → " + ("게이트 건너뛰고 강제 " if force else "수집 완료 게이트 → ") + "2단계 조판)을 시작합니다.")
        self.spawn("/news", OPS.run_news, self.say, force)

    def queue_code_task(self, task_text: str, original: str) -> None:
        import supervisor_ops as OPS
        task = OPS.code_task(task_text)
        with TASKS_LOCK:
            data = json.loads(TASKS_FILE.read_text(encoding="utf-8"))
            tasks = data["tasks"] if isinstance(data, dict) else data
            tasks.append(task)
            tmp = TASKS_FILE.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(tmp, TASKS_FILE)
        new_idx = len(tasks) - 1
        if self.st["status"] != "DONE" or self.busy:
            # v66.2: 다른 단계가 도는 중이면 지시로 섞지 않고 build_tasks.json 맨 뒤에 새 단계로 줄 세움
            # (지금 단계가 끝나면 advance → 차례로, DONE 이면 resume_new_tasks 가 집어 감)
            return self.say(f"🛠 코드 작업으로 접수했습니다 — Step {len(tasks)}/{len(tasks)} {task['title']}\n"
                            + self.queue_brief(new_idx, header="📋 작업 큐 접수 완료"))
        try:
            head = git("rev-parse", "HEAD").strip()
        except RuntimeError:
            head = None
        self.st.set(step=new_idx, status="RUNNING", revise=0, fails=0, feedback=[], pending=None, base_head=head)
        self.say(f"🛠 코드 작업으로 접수했습니다 — {task['title']}\n"
                 + self.queue_brief(new_idx, header="📋 작업 큐 접수 완료", starting=True)
                 + "\nClaude 가 구현 → Gemini 검수(최대 3번 재작업) → 통과하면 로컬 커밋 후 보고합니다. 멈추려면 /pause.")

    # ----- v67 작업 큐 브리핑
    def queue_view(self) -> dict:
        """지금 단계(current, 0부터 · 없으면 None)와 대기 단계 번호들, 전체 개수."""
        try:
            tasks = load_tasks()
        except (OSError, ValueError, KeyError):
            tasks = []
        n = len(tasks)
        step = int(self.st["step"] or 0)
        status = self.st["status"]
        cur = step if (status != "DONE" and 0 <= step < n) else None
        start = step + 1 if cur is not None else step
        return {"tasks": tasks, "n": n, "current": cur, "pending": list(range(max(0, start), n)),
                "done": min(step, n), "status": status}

    def _cur_line(self, v: dict, prefix: str = "▶️ 현재 진행 중") -> str:
        i, n, d = v["current"], v["n"], self.st
        state = d["status"] + (" · 작업 중" if self.busy else "")
        if d["status"] == "PAUSED" and d["paused_from"]:
            state += f" (멈추기 전 {d['paused_from']})"
        return (f"{prefix}: [Step {i + 1}/{n}] {task_brief(v['tasks'][i])}\n"
                f"   상태 {state} · 재작업 {d['revise'] or 0}/{MAX_REVISE} · 연속 실패 {d['fails'] or 0}/{MAX_FAILS}")

    def _pending_lines(self, v: dict, new_idx: Optional[int] = None, limit: int = 30) -> list[str]:
        p = v["pending"]
        if not p:
            return ["⏳ 대기 중인 작업 없음"]
        out = [f"⏳ 대기 중인 작업 (총 {len(p)}건):"]
        for k, i in enumerate(p[:limit], 1):
            out.append(f"  {k}. [Step {i + 1}] {task_brief(v['tasks'][i])}" + (" 🆕" if i == new_idx else ""))
        if len(p) > limit:
            out.append(f"  … 외 {len(p) - limit}건")
        return out

    def queue_brief(self, new_idx: Optional[int] = None, header: str = "📋 작업 큐", starting: bool = False) -> str:
        """작업 접수 직후 자동 안내 — 지금 도는 단계 + 대기 목록 (방금 접수한 것은 🆕)."""
        v = self.queue_view()
        lines = [header]
        if v["current"] is None:
            lines.append("▶️ 현재 진행 중인 작업 없음")
        elif starting and v["current"] == new_idx:
            lines.append(f"▶️ 즉시 실행 시작: [Step {new_idx + 1}/{v['n']}] {task_brief(v['tasks'][new_idx])} 🆕")
        else:
            lines.append(self._cur_line(v))
        lines += self._pending_lines(v, new_idx)
        return "\n".join(lines)

    def queue_text(self) -> str:
        """/queue · /status 상세 — 완료 건수, 지금 단계 상세·경과·재시도, 남은 대기 목록 전부."""
        v = self.queue_view()
        d = self.st
        lines = [f"📋 작업 큐 — 지나간 단계 {v['done']}/{v['n']}건 · 대기 {len(v['pending'])}건"]
        if v["current"] is None:
            lines.append("▶️ 현재 진행 중인 작업 없음" + (" (운영 모드)" if v["status"] == "DONE" else ""))
        else:
            i = v["current"]
            lines.append(self._cur_line(v))
            if d["started_step"] == i and d["step_started"]:
                lines.append(f"   경과 {fmt_elapsed(d['step_started'])} (시작 {d['step_started']})")
            else:
                lines.append("   경과: 아직 시작 전")
            det = task_detail(v["tasks"][i])
            if det:
                lines.append(f"   내용: {det}")
            if d["status"] == "WAITING_RATE_LIMIT" and d["rate_until"]:
                lines.append(f"   한도 대기 — {d['rate_until']} 에 다시 확인")
        lines += self._pending_lines(v)
        if v["pending"]:
            lines.append("잘못 들어간 대기 작업은 /cancel <Step번호> 로 뺄 수 있습니다.")
        return "\n".join(lines)

    def next_line(self) -> str:
        """단계가 넘어간 직후 한 줄: ⏭️ 다음 대기 작업 시작 … (남은 대기 K건)."""
        v = self.queue_view()
        if v["current"] is None:
            return "⏹ 남은 대기 작업 없음"
        i = v["current"]
        head = "⏭️ 다음 대기 작업 시작" if v["status"] != "PAUSED" else "⏸ 다음 대기 작업(일시 정지 중 — /resume 으로 시작)"
        return f"{head}: [Step {i + 1}/{v['n']}] {task_brief(v['tasks'][i])} (남은 대기 {len(v['pending'])}건)"

    def cancel_task(self, arg: str) -> str:
        """/cancel <Step번호> — 대기(PENDING) 단계만 build_tasks.json 에서 뺀다. 끝났거나 지금 도는 단계는 보호."""
        m = re.match(r"^\s*(?:step\s*)?(\d+)\s*$", arg or "", re.I)
        if not m:
            return "뺄 Step 번호를 함께 보내 주세요. 예: /cancel 21 (/queue 로 번호 확인)"
        num = int(m.group(1))
        with TASKS_LOCK:
            v = self.queue_view()
            idx = num - 1
            if not (0 <= idx < v["n"]):
                return f"Step {num} 은(는) 없습니다 (전체 {v['n']}단계)."
            if idx == v["current"] or (self.busy and idx == int(self.st["step"] or 0)):
                return f"🔒 Step {num} 은(는) 지금 진행 중이라 뺄 수 없습니다. 멈추려면 /pause, 넘기려면 /skip."
            if idx not in v["pending"]:
                return f"🔒 Step {num} 은(는) 이미 끝난 단계라 뺄 수 없습니다. 대기 중인 작업만 뺄 수 있습니다."
            data = json.loads(TASKS_FILE.read_text(encoding="utf-8"))
            tasks = data["tasks"] if isinstance(data, dict) else data
            gone = tasks.pop(idx)
            tmp = TASKS_FILE.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(tmp, TASKS_FILE)
        log(f"대기 작업 취소: Step {num} · {gone.get('id')} · {gone.get('title')}")
        return (f"🗑 대기 작업을 뺐습니다 — Step {num} · {task_brief(gone)}\n(뒤의 대기 단계 번호가 하나씩 당겨집니다)\n\n"
                + self.queue_text())

    # ----- v73 이중 작업자 (Claude 우선 → 한도면 Gemini CLI)
    def worker_mode(self) -> str:
        m = str(self.st["worker_mode"] or "auto").lower()
        return m if m in WORKER_MODES else "auto"

    def cooldown_until(self) -> Optional[datetime]:
        try:
            v = self.st["claude_cooldown_until"]
            return datetime.strptime(v, "%Y-%m-%d %H:%M:%S") if v else None
        except (TypeError, ValueError):
            return None

    def cooldown_active(self) -> bool:
        cd = self.cooldown_until()
        return bool(cd and datetime.now() < cd)

    def pick_worker(self) -> str:
        """이번 실행을 맡을 작업자. auto 면 쿨다운 중엔 Gemini CLI, 끝나면 Claude 로 복귀."""
        mode = self.worker_mode()
        if mode != "auto":
            return mode
        if self.cooldown_active():
            return "gemini"
        if self.st["claude_cooldown_until"]:
            self.st.set(claude_cooldown_until=None)
            self.say("🔋 클로드 쿨다운이 끝나 다시 Claude 를 1순위 작업자로 씁니다.")
        return "claude"

    def progress_context(self) -> tuple[str, str]:
        base = self.st["base_head"] or "HEAD"
        try:
            status = git("status", "--porcelain")
        except RuntimeError as e:
            status = f"(git status 실패: {e})"
        try:
            stat = git("diff", "--stat", base)
        except RuntimeError as e:
            stat = f"(git diff --stat 실패: {e})"
        return status, stat

    def run_worker(self, prompt: str) -> dict:
        """작업자 하나를 골라 실행 → {ok, worker, rate_limited, auth_error, reset, text, error}.
        rate_limited=True 는 '쓸 수 있는 작업자가 모두 한도/실패' 라는 뜻 (→ WAITING_RATE_LIMIT)."""
        mode = self.worker_mode()
        if self.pick_worker() == "claude":
            self.st.set(active_worker="claude")
            res = dict(run_claude(prompt), worker="claude")
            if res.get("auth_error") or not res.get("rate_limited"):
                return res
            until = res.get("reset") or (datetime.now() + timedelta(minutes=CLAUDE_COOLDOWN_MIN))
            self.st.set(claude_cooldown_until=until.strftime("%Y-%m-%d %H:%M:%S"))
            log(f"Claude 한도 — 쿨다운 {until:%m/%d %H:%M} 까지")
            if mode == "claude":   # 수동 고정: 예전처럼 Claude 를 기다림
                return res
            self.say("⚡️ 클로드 사용량 한도 도달 → Gemini CLI로 작업자를 자동 전환해 계속 진행합니다.\n"
                     f"클로드 쿨다운 {until:%m/%d %H:%M} 까지 — 그 뒤 다시 Claude 우선.")
        self.st.set(active_worker="gemini")
        status, stat = self.progress_context()
        log(f"Gemini CLI 실행 — {self.task_name()}")
        g = dict(run_gemini_worker(gemini_worker_prompt(prompt, status, stat)), worker="gemini")
        if g.get("ok") or g.get("auth_error") or mode == "gemini":
            return g
        # auto: Claude 는 이미 한도 → Gemini 까지 한도/실패면 둘 다 막힘
        return {"ok": False, "worker": "gemini", "rate_limited": True, "both": True, "reset": None, "text": g.get("text", ""),
                "error": ("Gemini CLI 한도: " if g.get("rate_limited") else "Gemini CLI 실패: ") + str(g.get("error") or "")[:500]}

    def worker_text(self) -> str:
        mode = self.worker_mode()
        act = WORKER_LABEL.get(str(self.st["active_worker"] or "claude"), "Claude")
        line = f"작업자: {act} (모드 {mode}{' — 자동 전환' if mode == 'auto' else ' — 수동 고정'})"
        cd = self.cooldown_until()
        if cd and datetime.now() < cd:
            line += f" · 클로드 쿨다운 {cd:%m/%d %H:%M} 까지 (남은 {time_left(cd)})"
        else:
            line += " · 클로드 쿨다운 없음"
        return line

    def cmd_worker(self, arg: str) -> str:
        a = (arg or "").strip().lower()
        if not a:
            return self.worker_text() + "\n바꾸려면 /worker auto | claude | gemini"
        if a not in WORKER_MODES:
            return "모드는 auto · claude · gemini 중 하나입니다. 예: /worker gemini"
        self.st.set(worker_mode=a)
        if self.st["status"] == "WAITING_RATE_LIMIT":
            self.st.set(rate_until=now_s())   # 한도 대기 중이면 바뀐 작업자로 바로 다시 확인
        desc = {"auto": "Claude 우선, 한도면 Gemini CLI 로 자동 인계",
                "claude": "Claude 만 (한도면 예전처럼 기다림)",
                "gemini": "Gemini CLI 만"}[a]
        return f"🔧 작업자 모드를 {a} 로 바꿨습니다 — {desc}.\n" + self.worker_text()

    # ----- 알림
    def say(self, text: str) -> None:
        log("📨 " + text.replace("\n", " ⏎ ")[:400])
        if self.tg:
            self.tg.send(text)

    def task_name(self, i: Optional[int] = None) -> str:
        tasks = load_tasks()
        i = self.st["step"] if i is None else i
        return f"Step {i + 1}/{len(tasks)} · {tasks[i].get('title')}" if 0 <= i < len(tasks) else f"전체 {len(tasks)}단계 완료"

    def spend_text(self) -> str:
        try:
            from app.core import google_spend as GS
            s = GS.summary()
            c = s["caps"]
            v, y = s.get("vertex") or {}, s.get("yt_paid") or {}
            return (f"Vertex: 오늘 ${v.get('today', 0):.2f}/${c['vertex']['day']:.0f} · 누적 ${v.get('total', 0):.2f}/${c['vertex']['total']:.0f}"
                    f" (~{c['vertex']['until']})\n유료 키: 이번 달 ${y.get('month', 0):.2f}/${c['yt_paid']['month']:.0f} · 오늘 ${y.get('today', 0):.2f}")
        except Exception as e:   # noqa: BLE001
            return f"지출 장부를 읽지 못함 ({type(e).__name__})"

    def status_text(self) -> str:
        d = self.st
        lines = [f"📊 상태: {d['status']}{' (작업 중)' if self.busy else ''}", self.task_name(),
                 f"재작업 {d['revise']}/{MAX_REVISE} · 연속 실패 {d['fails']}/{MAX_FAILS}",
                 self.worker_text()]   # v73 지금 작업자 · 클로드 쿨다운 남은 시간
        if d["status"] == "WAITING_RATE_LIMIT" and d["rate_until"]:
            lines.append(f"한도 대기 — {d['rate_until']} 에 다시 확인")
        if d["pending"]:
            lines.append(f"대기 사안: {d['pending'].get('question', '')[:500]}")
        fb = [f for f in (d["feedback"] or []) if f.get("from") == "user"]
        if fb:
            lines.append(f"반영할 병철 지시 {len(fb)}건")
        if d["last_summary"]:
            lines.append(f"최근 검수({d['last_reviewer']}):\n{d['last_summary']}")
        lines.append("")
        lines.append(self.queue_text())   # v67: 지금 단계 상세·경과·재시도 + 남은 대기 목록
        lines.append("")
        lines.append(self.spend_text())
        return "\n".join(lines)

    # ----- v78 뮤즈 대화방 (MUSE_TELEGRAM_CHAT_ID) — 링크 등록·목록만, 시스템 제어 명령은 막음
    def handle_muse(self, text: str, chat: Optional[str] = None) -> Optional[threading.Thread]:
        chat = chat or MUSE_CHAT

        def reply(m: str) -> None:
            self.tg.send_to(chat, m)
        cmd = muse_command(text)
        log(f"📥 뮤즈: {text[:200]}")
        if not cmd:
            reply("이 대화방에서는 /muse <기사 URL> [메모] [--later] 와 /muse_list 만 쓸 수 있습니다.")
            return None
        if cmd in ("/help", "/start"):
            reply("🎙 뮤즈 채널\n/muse <기사 URL> [메모] — 기사 본문·표·장표를 판독해 다음 아침 신문 기사 본문에 장표째 [Muse] 로 실음"
                  " (끝에 --later 면 나중에 판독)\n/muse_list — 최근 링크와 처리 상태")
            return None
        import supervisor_ops as OPS
        arg = text.split(maxsplit=1)[1].strip() if len(text.split(maxsplit=1)) > 1 else ""

        def job() -> None:
            try:
                out = OPS.muse_add(arg, reply, by="muse") if cmd == "/muse" else OPS.muse_list(arg)
            except Exception as e:   # noqa: BLE001
                out = f"⚠ 처리 실패: {type(e).__name__}: {str(e)[:200]}"
            reply(out)
            if cmd == "/muse":   # 관리자에게도 짧게 알림
                self.say(f"🎙 뮤즈가 링크를 남겼습니다: {arg[:200]}")
        t = threading.Thread(target=job, daemon=True, name="muse-cmd")
        t.start()
        return t

    # ----- 텔레그램 명령
    def handle(self, text: str) -> None:
        cmd = text.split()[0].lower().split("@")[0]
        d = self.st
        log(f"📥 병철: {text[:200]}")
        if cmd in ("ping", "/ping"):
            return self.say("pong 🏓")
        if cmd in ("pong", "/pong"):
            return self.say("pong 받았습니다 — 연결 정상입니다.")
        if cmd in ("/help", "/start"):
            return self.say("즉시 실행: /news 오늘 신문 생성(수집 완료 게이트 PASS 때만 · /news --force 는 강제 발행) · /ask <질문> · /ingest inbox 리포트 판독 · /health 파이프라인·지출 · /ticker <티커>\n"
                            "에크먼: /ackman <티커> 렌즈 분석 · /ackman_add <URL|글> 코퍼스에 넣기 · /ingest_ackman 주주서한·덱 PDF 판독\n"
                            "텔레그램 채널 수집: /tg_add <채널아이디|t.me/링크> · /tg_remove <채널아이디> · /tg_list\n"
                            "신문 재료 링크: /link <기사·원문 주소…> [메모] — 읽고 정리해 다음 아침 신문(11시)의 '넣은 자료'에 · /links 목록\n"
                            "뮤즈 채널: /muse <기사 URL> [메모] [--later] — 본문·표·장표 판독 → 신문 기사 본문에 장표째 [Muse] · /muse_list 목록\n"
                            "코드 작업: /code <할 일> — 분류 없이 바로 Claude 구현 → Gemini 검수로 등록\n"
                            "빌드 관리: /status · /queue 작업 큐(진행·대기 목록) · /cancel <Step번호> 대기 작업 빼기 · /pause · /resume · /approve · /skip\n"
                            "작업자: /worker auto|claude|gemini — 자동 전환(기본: Claude 우선, 한도면 Gemini CLI) 또는 수동 고정\n"
                            "일반 글: 빌드가 끝난 상태면 Gemini 가 의도를 나눠 바로 실행(코드 수정 요청만 Claude 에게), 빌드 중이면 그 단계의 최우선 지시")
        import supervisor_ops as OPS
        arg = text.split(maxsplit=1)[1].strip() if len(text.split(maxsplit=1)) > 1 else ""
        if cmd == "/ask":
            return self.spawn("/ask", OPS.ask, arg)
        if cmd == "/news":
            return self.cmd_news(OPS.news_force(arg))   # v74: '/news --force' 만 수집 완료 게이트를 건너뜀
        if cmd == "/ingest":
            return self.spawn("/ingest", OPS.run_ingest, self.say)
        if cmd == "/health":
            return self.spawn("/health", OPS.health_report)
        if cmd == "/ticker":
            if not arg:
                return self.say("티커를 함께 보내 주세요. 예: /ticker MRK")
            return self.spawn(f"/ticker {arg.split()[0].upper()}", OPS.ticker_report, arg.split()[0])
        if cmd == "/ackman":
            if not arg:
                return self.say("티커를 함께 보내 주세요. 예: /ackman NFLX")
            return self.spawn(f"/ackman {arg.split()[0].upper()}", OPS.ackman_report, arg.split()[0], self.say)
        if cmd == "/ackman_add":
            return self.spawn("/ackman_add", OPS.ackman_add, arg)
        if cmd == "/ingest_ackman":
            return self.spawn("/ingest_ackman", OPS.run_ingest_ackman, self.say)
        if cmd == "/tg_add":   # v75: 공개 금융 텔레그램 수집 채널 관리 (config/telegram_channels.json)
            return self.spawn("/tg_add", OPS.tg_add, arg)
        if cmd == "/tg_remove":
            return self.spawn("/tg_remove", OPS.tg_remove, arg)
        if cmd == "/tg_list":
            return self.spawn("/tg_list", OPS.tg_list, arg)
        if cmd == "/link":   # v77: 기사·원문 링크를 아침 신문 재료로 (evidence/link_drop.py)
            return self.spawn("/link", OPS.link_add, arg, self.say)
        if cmd == "/links":
            return self.spawn("/links", OPS.link_list, arg)
        if cmd == "/muse":   # v78: 뮤즈 채널 (app/modules/muse/links.py)
            return self.spawn("/muse", OPS.muse_add, arg, self.say)
        if cmd == "/muse_list":
            return self.spawn("/muse_list", OPS.muse_list, arg)
        if cmd == "/code":   # v66.1: 의도 분류 없이 바로 코드 작업
            if not arg:
                return self.say("고칠 내용을 함께 보내 주세요. 예: /code 기업보고서 상단에 티커 검색창 추가")
            return self.queue_code_task(arg, arg)
        if cmd == "/status":
            return self.say(self.status_text())
        if cmd == "/worker":   # v73
            return self.say(self.cmd_worker(arg))
        if cmd == "/queue" or is_queue_query(text):   # v67: '작업 목록' · '대기열 보여줘' 도
            return self.say(self.queue_text())
        if cmd == "/cancel":
            return self.say(self.cancel_task(arg))
        if cmd == "/pause":
            if d["status"] == "PAUSED":
                return self.say("이미 일시 정지 상태입니다.")
            self.st.set(paused_from=d["status"], status="PAUSED")
            return self.say("⏸ 일시 정지합니다." + (" 지금 돌고 있는 Claude/검수는 끝까지 마친 뒤 멈춥니다." if self.busy else ""))
        if cmd == "/resume":
            if d["status"] == "DONE":
                return self.say("모든 단계가 끝났습니다. 새 작업은 build_tasks.json 에 추가하세요.")
            if d["status"] == "PAUSED":
                back = d["paused_from"] if d["paused_from"] in ("WAITING_RATE_LIMIT", "WAITING_FOR_USER") else "RUNNING"
                self.st.set(status=back, paused_from=None)
                return self.say(f"▶ 재개합니다 — {self.task_name()}" + ("" if back == "RUNNING" else f" (상태 {back})"))
            if d["status"] == "WAITING_FOR_USER":
                self.st.set(status="RUNNING", pending=None, revise=0, fails=0)
                return self.say(f"▶ 같은 단계를 다시 시도합니다 — {self.task_name()}")
            if d["status"] == "WAITING_RATE_LIMIT":
                self.st.set(rate_until=now_s())
                return self.say("한도가 풀렸는지 지금 바로 확인합니다.")
            return self.say(f"이미 진행 중입니다 — {self.task_name()}")
        if cmd == "/approve":
            if d["status"] != "WAITING_FOR_USER":
                return self.say(f"승인할 대기 사안이 없습니다 (상태 {d['status']}).")
            if self.busy:
                return self.say("작업 중이라 끝난 뒤 다시 보내 주세요.")
            if (d["pending"] or {}).get("kind") == "DONE":
                return self.say("모든 단계가 끝났습니다.")
            # v76.1 (병철 2026-12-10 'amzn 빼기 Not Found'): 승인 커밋도 PASS 처럼 서버를 새 코드로 다시 켠다.
            # 전에는 커밋만 해서 서버가 옛 코드로 떠 있었고, 새로 만든 API(DELETE /portfolio/manual/{symbol})가 404 였다.
            tasks = load_tasks()
            task = tasks[d["step"]] if 0 <= d["step"] < len(tasks) else {}
            try:
                status = git("status", "--porcelain")
            except RuntimeError:
                status = ""
            touched_app = _touches_app(status)
            sha = self.commit(f"[병철 승인] {self.task_name()}", d["last_summary"] or "텔레그램 /approve 로 승인")
            self.advance("승인")
            if sha and ((task.get("adhoc") and touched_app) or task.get("restart_on_done")):
                restart_server()
            return self.say(f"✅ 승인 — {'커밋 ' + sha[:8] if sha else '바뀐 것 없음'}. 다음: {self.task_name()}\n{self.next_line()}")
        if cmd == "/skip":
            if self.busy:
                return self.say("작업 중이라 끝난 뒤 다시 보내 주세요.")
            name = self.task_name()
            dirty = bool(git("status", "--porcelain").strip())
            self.advance("건너뜀")
            return self.say(f"⏭ {name} 건너뜀." + (" (커밋하지 않은 변경이 남아 다음 단계 diff 에 함께 보입니다)" if dirty else "")
                            + f"\n다음: {self.task_name()}\n{self.next_line()}")
        # v60: 빌드가 다 끝났으면(DONE) 일반 글도 바로 실행 — 의도 분류는 Gemini 를 부르므로 일꾼에서
        if d["status"] == "DONE" and not cmd.startswith("/"):
            if d["feedback"]:
                self.st.set(feedback=[])
            threading.Thread(target=self._route_safe, args=(text,), daemon=True, name="route").start()
            return None
        # 빌드 중: 일반 글 = 이번 단계의 병철 지시
        fb = list(d["feedback"] or [])
        fb.append({"from": "user", "text": text, "at": now_s()})
        if d["status"] in ("WAITING_FOR_USER", "PAUSED"):
            self.st.set(feedback=fb, status="RUNNING", pending=None, paused_from=None, revise=0, fails=0)
            return self.say(f"📝 지시를 저장했습니다. 최우선으로 반영해 바로 재개합니다 — {self.task_name()}")
        self.st.set(feedback=fb)
        return self.say("📝 지시를 저장했습니다. " + ("지금 작업이 끝나면 다음 실행에 최우선으로 반영합니다." if self.busy
                                                    else "다음 실행에 최우선으로 반영합니다."))

    def _route_safe(self, text: str) -> None:
        try:
            self.route_text(text)
        except Exception as e:   # noqa: BLE001
            log("라우팅 오류: " + traceback.format_exc())
            self.say(f"⚠ 메시지를 처리하지 못했습니다: {type(e).__name__}: {str(e)[:300]}")

    def poll_loop(self) -> None:
        while True:
            try:
                if self.st["tg_offset"] is None:
                    self.st.set(tg_offset=self.tg.skip_backlog())
                for u in self.tg.updates(self.st["tg_offset"]):
                    self.st.set(tg_offset=u["update_id"] + 1)
                    who, text = self.tg.origin(u)
                    if who == "muse":   # v78: 뮤즈 대화방 — /muse · /muse_list 만 (시스템 제어 명령은 관리자만)
                        if text:
                            try:
                                self.handle_muse(text)
                            except Exception as e:   # noqa: BLE001
                                log("뮤즈 명령 처리 오류: " + traceback.format_exc())
                                self.tg.send_to(MUSE_CHAT, f"명령 처리 중 오류: {type(e).__name__}")
                        continue
                    if text:
                        try:
                            self.handle(text)
                        except Exception as e:   # noqa: BLE001
                            log("명령 처리 오류: " + traceback.format_exc())
                            self.say(f"명령 처리 중 오류: {type(e).__name__}: {str(e)[:200]}")
            except Exception as e:   # noqa: BLE001
                log(f"텔레그램 받기 오류: {e}")
                time.sleep(10)

    # ----- 단계 이동·커밋
    def commit(self, title: str, body: str) -> str:
        git("add", "-A")
        if not git("diff", "--cached", "--name-only").strip():
            return ""
        msgf = LOG_DIR / "supervisor_commit_msg.txt"
        msgf.write_text(f"{title}\n\n{body}\n\n(auto_supervisor — 로컬 커밋, push 없음)\n", encoding="utf-8")
        git("commit", "-q", "-F", str(msgf))
        return git("rev-parse", "HEAD").strip()

    def advance(self, how: str) -> None:
        d = self.st
        hist = list(d["history"] or [])
        hist.append({"step": d["step"] + 1, "result": how, "at": now_s(), "summary": d["last_summary"]})
        nxt = d["step"] + 1
        done = nxt >= len(load_tasks())
        try:
            head = git("rev-parse", "HEAD").strip()
        except RuntimeError:
            head = None
        self.st.set(step=nxt, revise=0, fails=0, feedback=[], pending=None, base_head=head, history=hist[-50:],
                    status="DONE" if done else ("PAUSED" if d["status"] == "PAUSED" else "RUNNING"))
        tasks_now = load_tasks()
        if done and 0 <= d["step"] < len(tasks_now) and tasks_now[d["step"]].get("adhoc"):
            self.say("🟢 운영 모드로 돌아왔습니다. /news /ask /ingest /health /ticker /ackman /ackman_add /ingest_ackman /code /queue 를 쓸 수 있습니다.")
        elif done:
            self.say("🎉 build_tasks.json 의 모든 단계를 마쳤습니다.\n" + "\n".join(
                f"Step {h['step']}: {h['result']}" for h in hist[-len(load_tasks()):]) + "\n\n" + self.spend_text())

    def wait_user(self, kind: str, question: str) -> None:
        self.st.set(status="WAITING_FOR_USER", pending={"kind": kind, "question": question, "at": now_s()})
        self.say(f"🙋 {self.task_name()} — 병철 판단이 필요합니다 ({kind})\n\n{question}\n\n"
                 "답장으로 의견을 보내면 그대로 반영해 다시 시작합니다. /approve 승인·다음 단계 · /skip 건너뛰기 · /resume 같은 단계 재시도")

    # ----- 한 단계
    def run_step(self) -> None:
        tasks = load_tasks()
        i = self.st["step"]
        if i >= len(tasks):
            self.st.set(status="DONE")
            return
        task = tasks[i]
        if not self.st["base_head"]:
            self.st.set(base_head=git("rev-parse", "HEAD").strip())
        base = self.st["base_head"]
        revise = self.st["revise"]
        if self.st["started_step"] != i or not self.st["step_started"]:   # v67: 경과 시간 기준 (재작업·재시도는 이어서 잼)
            self.st.set(started_step=i, step_started=now_s())
        if revise == 0 and self.st["fails"] == 0:
            self.say(f"▶ {self.task_name()} 시작")
        env_hash = file_hash(ROOT / ".env")
        fb = list(self.st["feedback"] or [])
        pre = task.get("prebuilt") if isinstance(task.get("prebuilt"), dict) else None
        refs_before = remote_refs()
        if pre and revise == 0 and not [f for f in fb if f.get("from") == "user"]:
            log(f"미리 구현된 단계 — Claude 를 다시 부르지 않고 검수만 ({self.task_name()})")
            res = {"ok": True, "text": str(pre.get("report") or "(대화창의 Claude 세션이 미리 구현·커밋한 단계)")}
        else:
            log(f"작업자 실행 — {self.task_name()} (재작업 {revise}, 지시 {len(fb)}건, 모드 {self.worker_mode()})")
            res = self.run_worker(worker_prompt(task, i, len(tasks), fb))
        who = WORKER_LABEL.get(str(res.get("worker") or "claude"), "Claude")

        if res.get("auth_error"):   # v73 OAuth 세션 만료 등 — 한도 전환이 아니라 재로그인 부탁
            self.wait_user("재로그인 필요", f"{who} 인증이 만료된 것 같습니다 (예: OAuth session expired).\n"
                           f"노트북에서 {'claude' if who == 'Claude' else 'gemini'} 에 다시 로그인한 뒤 /resume 을 보내 주세요.\n"
                           f"오류: {str(res.get('error') or '')[:600]}")
            return
        if res.get("rate_limited"):
            if res.get("both"):   # v73 Claude·Gemini CLI 모두 막힘 → 15분 간격 재시도
                until = datetime.now() + timedelta(seconds=RATE_RETRY_SEC)
                self.st.set(status="WAITING_RATE_LIMIT", rate_until=until.strftime("%Y-%m-%d %H:%M:%S"))
                cd = self.cooldown_until()
                self.say("⏳ 클로드와 Gemini CLI 가 모두 한도/실패입니다. 15분마다 다시 확인해 되는 쪽으로 자동 재개합니다.\n"
                         + (f"클로드 쿨다운 {cd:%m/%d %H:%M} 까지 · " if cd else "") + str(res.get("error") or "")[:300])
                return
            until = res.get("reset") or (datetime.now() + timedelta(seconds=RATE_RETRY_SEC))
            known = bool(res.get("reset"))
            self.st.set(status="WAITING_RATE_LIMIT", rate_until=until.strftime("%Y-%m-%d %H:%M:%S"))
            self.say(f"⏳ {'클로드' if who == 'Claude' else who} 사용량 한도 도달 (작업자 모드 {self.worker_mode()}). 충전 시까지 대기 후 자동 재개합니다.\n"
                     + (f"해제 예정 {until:%m/%d %H:%M} 에 다시 확인합니다." if known else "15분마다 가볍게 다시 확인합니다."))
            return
        if not res.get("ok"):
            fails = self.st["fails"] + 1
            self.st.set(fails=fails)
            log(f"{who} 실패 {fails}/{MAX_FAILS}: {res.get('error', '')[:500]}")
            if fails >= MAX_FAILS:
                self.wait_user("3회 연속 실패", f"{who} 실행이 {MAX_FAILS}번 연속 실패했습니다.\n마지막 오류: {res.get('error', '')[:1500]}")
            else:
                self.say(f"⚠ {who} 실행 실패 {fails}/{MAX_FAILS} — 1분 뒤 다시 시도합니다.\n{res.get('error', '')[:300]}")
                self.st.wake.wait(60)
            return
        self.st.set(fails=0)
        # 병철 지시·Gemini 수정 지시는 이 단계가 끝날 때까지 계속 프롬프트에 붙는다 (단계가 넘어가면 비움)
        checks = safety_checks(env_hash, base, refs_before)
        if res.get("worker") == "gemini":
            checks.append({"check": "작업자", "ok": True, "detail": "Gemini CLI 가 구현 (Claude 한도 인계/수동 고정) — 같은 검수·테스트 기준"})
        git("add", "-A")
        status = git("status", "--porcelain")
        diff = git("diff", "--cached", base, timeout=300)
        if pre and pre.get("base"):
            try:   # 미리 구현된 단계: 그 단계 파일들의 base 이후 변경 (+ 재작업 변경은 위 diff)
                pdiff = git("diff", "--cached", str(pre["base"]), "--", *[str(x) for x in pre.get("paths") or ["."]], timeout=300)
                diff = f"# 미리 구현된 변경 ({str(pre['base'])[:8]} 이후, 이 단계 파일만)\n{pdiff}" + (f"\n\n# 이번 재작업 변경\n{diff}" if diff.strip() else "")
            except RuntimeError as e:
                diff = f"(미리 구현된 diff 를 못 읽음: {e})\n{diff}"
        tests = run_tests()
        log(f"테스트 {'통과' if tests['ok'] else '실패'} · 안전 점검 실패 {[c['check'] for c in checks if not c['ok']]}")
        try:
            verdict, reviewer = gemini_review(review_prompt(task, i, len(tasks), res.get("text", ""), checks, tests, status, diff, revise),
                                              f"감독 검수 Step {i + 1}")
        except Exception as e:   # noqa: BLE001
            self.wait_user("검수 불가", f"Gemini 검수를 할 수 없습니다: {str(e)[:800]}\n테스트 {'통과' if tests['ok'] else '실패'}.\n"
                           "/approve 로 그대로 커밋하거나, 의견을 보내 주세요.")
            return
        v = str(verdict.get("verdict") or "").upper().strip()
        summary = str(verdict.get("summary") or "").strip()
        fix = str(verdict.get("fix_instructions") or "").strip()
        q = str(verdict.get("question_for_user") or "").strip()
        bad = [c for c in checks if not c["ok"]]
        # 기계 점검이 Gemini 판정보다 우선
        if any(c["check"] == ".env 변경 없음" for c in bad):
            v, q = "NEED_USER", f"무인 {who} 실행 뒤 .env 가 바뀌었습니다. 직접 확인해 주세요 (감독은 .env 를 고치지 않습니다)."
        elif any(c["check"] == "원격 ref 그대로 (push 흔적 없음)" for c in bad):   # v73
            v, q = "NEED_USER", f"무인 {who} 실행 중 원격 ref 가 바뀌었습니다 (push·fetch 흔적). 직접 확인해 주세요."
        elif v == "PASS" and (bad or not tests["ok"]):
            v = "REVISE"
            fix = (fix + "\n" if fix else "") + "자동 점검 실패: " + "; ".join(f"{c['check']} {c['detail']}" for c in bad) + \
                  ("" if tests["ok"] else " / 테스트가 통과하지 않음 — 실패 원인을 고칠 것")
        if v not in ("PASS", "REVISE", "NEED_USER"):
            v, q = "NEED_USER", f"검수 답의 판정을 알 수 없음: {json.dumps(verdict, ensure_ascii=False)[:800]}"
        self.st.set(last_summary=summary, last_reviewer=reviewer)
        log(f"판정 {v} ({reviewer})")

        if v == "PASS":
            touched_app = _touches_app(status)
            sha = self.commit(f"자동 감독 {self.task_name()}" + (" (Gemini CLI 작업)" if res.get("worker") == "gemini" else ""), summary)
            if task.get("adhoc") and touched_app and sha:
                restart_server()
            name = self.task_name()
            self.advance("PASS")
            if task.get("restart_on_done"):   # v65 묶음의 마지막 단계 — 서버를 새 코드로 다시 켬
                restart_server()
            self.say(f"✅ {name} 통과 — 커밋 {sha[:8] if sha else '(바뀐 것 없음)'}\n{summary}\n작업자: {who} · 검수: {reviewer}"
                     + ("" if self.st["status"] == "DONE" else f"\n{self.next_line()}"))
        elif v == "REVISE":
            if revise >= MAX_REVISE:
                self.wait_user("재작업 3회 초과", f"{MAX_REVISE}번 고쳐도 통과하지 못했습니다.\n요약:\n{summary}\n\n남은 수정 지시:\n{fix[:1500]}")
                return
            fbs = list(self.st["feedback"] or [])
            fbs.append({"from": "gemini", "text": fix or "통과 기준을 다시 확인해 부족한 부분을 채울 것", "at": now_s()})
            self.st.set(revise=revise + 1, feedback=fbs)
            self.say(f"🔁 재작업 {revise + 1}/{MAX_REVISE} — {self.task_name()}\n{summary}\n\n수정 지시: {fix[:800]}")
        else:
            self.wait_user("NEED_USER", f"{q}\n\n요약:\n{summary}")

    def rate_wait_tick(self) -> None:
        until = self.st["rate_until"]
        try:
            due = datetime.strptime(until, "%Y-%m-%d %H:%M:%S") if until else datetime.now()
        except ValueError:
            due = datetime.now()
        if datetime.now() < due:
            self.st.wake.wait(min(60, max(1, (due - datetime.now()).total_seconds())))
            return
        mode = self.worker_mode()
        nxt: Optional[datetime] = None
        # v73: Claude 는 (수동 고정이거나) 쿨다운이 끝났을 때만 떠봄 — 쿨다운 중엔 Gemini CLI 만
        if mode == "claude" or (mode == "auto" and not self.cooldown_active()):
            log("클로드 한도 풀렸는지 확인 (가벼운 호출)")
            r = run_claude("한 단어로 pong 이라고만 답하세요.", timeout=180, probe=True)
            if r.get("auth_error"):
                self.wait_user("재로그인 필요", f"Claude 인증이 만료된 것 같습니다. 다시 로그인한 뒤 /resume 을 보내 주세요.\n{str(r.get('error'))[:500]}")
                return
            if r.get("ok"):
                self.st.set(status="RUNNING", rate_until=None, claude_cooldown_until=None)
                self.say(f"🔋 클로드 사용량이 충전됐습니다. 멈춘 단계부터 Claude 로 자동 재개합니다 — {self.task_name()}")
                return
            cd = r.get("reset") or (datetime.now() + timedelta(minutes=CLAUDE_COOLDOWN_MIN))
            self.st.set(claude_cooldown_until=cd.strftime("%Y-%m-%d %H:%M:%S"))
            if mode == "claude":
                nxt = r.get("reset")
        if mode in ("auto", "gemini"):
            log("Gemini CLI 가 되는지 확인 (가벼운 호출)")
            g = run_gemini_worker("", timeout=180, probe=True)
            if g.get("ok"):
                self.st.set(status="RUNNING", rate_until=None)
                self.say(f"🔋 Gemini CLI 가 응답합니다. 멈춘 단계부터 Gemini CLI 로 자동 재개합니다 — {self.task_name()}")
                return
            if mode == "gemini":
                nxt = g.get("reset")
        nxt = nxt or (datetime.now() + timedelta(seconds=RATE_RETRY_SEC))
        self.st.set(rate_until=nxt.strftime("%Y-%m-%d %H:%M:%S"))
        log(f"아직 한도 — {nxt:%H:%M} 에 다시 (모드 {mode})")

    def main_loop(self) -> None:
        if self.tg:
            threading.Thread(target=self.poll_loop, daemon=True, name="telegram").start()
        if ANNOUNCE_FILE.exists():
            try:
                self.say(ANNOUNCE_FILE.read_text(encoding="utf-8").strip())
                ANNOUNCE_FILE.unlink()
            except OSError:
                pass
        if self.st["status"] == "DONE":
            if self.st["feedback"]:
                self.st.set(feedback=[])   # 빌드 때 쌓였던 지시는 운영 모드에서 쓰지 않음
            self.say(f"🤖 orchestra 감독 켜짐 ({socket.gethostname()}) — 운영 모드\n/news · /ask <질문> · /ingest · /health · /ticker <티커> · /ackman <티커> · /ackman_add · /ingest_ackman · /code <할 일> · /queue · 일반 글도 됩니다 (/help)")
        else:
            self.say(f"🤖 orchestra 감독 켜짐 ({socket.gethostname()})\n상태 {self.st['status']} · {self.task_name()}\n"
                     + ("/resume 을 누르면 시작합니다." if self.st["status"] == "PAUSED" else "이어서 진행합니다."))
        while True:
            if STOP_FILE.exists():
                STOP_FILE.unlink(missing_ok=True)
                self.say("🛑 감독을 끕니다 (stop). 다시 켜면 이어서 진행합니다.")
                return
            if self.code_changed() and not self.busy and not self.ops:
                self.say("🔄 감독 코드가 바뀌어 다시 켭니다 (상태는 그대로 이어감).")
                relaunch()
                return
            s = self.st["status"]
            if s == "DONE" and not self.busy:
                self.resume_new_tasks()
                s = self.st["status"]
            try:
                if s == "RUNNING":
                    self.busy = True
                    try:
                        self.run_step()
                    finally:
                        self.busy = False
                elif s == "WAITING_RATE_LIMIT":
                    self.rate_wait_tick()
                else:
                    self.st.wake.wait(5)
                    self.st.wake.clear()
            except Exception as e:   # noqa: BLE001
                log("감독 루프 오류: " + traceback.format_exc())
                self.wait_user("감독 오류", f"감독 스크립트 오류: {type(e).__name__}: {str(e)[:800]}")


    def resume_new_tasks(self) -> bool:
        """v65: 다 끝난(DONE) 뒤 build_tasks.json 에 단계가 새로 붙었으면 그 첫 단계부터 이어 간다."""
        try:
            n = len(load_tasks())
        except (OSError, ValueError, KeyError):
            return False
        i = self.st["step"] or 0
        if i >= n:
            return False
        try:   # 미리 구현한 코드가 아직 커밋 전이면 기다림 (업데이트 적용이 커밋하는 중에 검수가 끼지 않게)
            dirty = [l for l in git("status", "--porcelain").splitlines() if l.strip() and not l[3:].strip().startswith("scripts/build_")]
            head = git("rev-parse", "HEAD").strip()
        except RuntimeError:
            return False
        if dirty:
            if getattr(self, "_resume_wait_logged", 0) < time.time() - 600:
                self._resume_wait_logged = time.time()
                log(f"새 단계가 있지만 커밋 전 변경 {len(dirty)}개 — 커밋(업데이트 적용)을 기다림")
            return False
        self.st.set(status="RUNNING", revise=0, fails=0, feedback=[], pending=None, base_head=head)
        tasks = load_tasks()
        self.say(f"🧩 build_tasks.json 에 새 단계 {n - i}개가 붙어 이어서 진행합니다 (Claude 구현 → Gemini 검수):\n"
                 + "\n".join(f"Step {k + 1}/{n} · {tasks[k].get('title')}" + (" (미리 구현됨 — 검수부터)" if tasks[k].get("prebuilt") else "")
                             for k in range(i, n)) + "\n멈추려면 /pause.")
        return True

    def code_changed(self) -> bool:
        for p, m in self.mtimes.items():
            try:
                if p.stat().st_mtime != m:
                    time.sleep(2)   # 다 쓰기를 기다림
                    return True
            except OSError:
                pass
        return False


def relaunch() -> None:
    """같은 파이썬으로 새 감독을 따로 띄우고 이 프로세스는 끝냄 (한 번에 하나 — 잠금 포트를 먼저 놓음)."""
    global _LOCK_SOCK
    if _LOCK_SOCK is not None:
        _LOCK_SOCK.close()
        _LOCK_SOCK = None
    flags = (0x00000008 | 0x00000200 | NO_WINDOW) if WIN else 0   # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    subprocess.Popen([sys.executable, str(Path(__file__).resolve())], cwd=str(ROOT), creationflags=flags, close_fds=True)
    log("새 감독 프로세스를 띄우고 끝냄")
    os._exit(0)


def restart_server() -> None:
    """코드 작업이 app/ 을 바꿨으면 웹 서버만 다시 켬 (커밋은 감독이 이미 함, Claude 앱은 그대로)."""
    try:
        flags = (0x00000008 | 0x00000200 | 0x01000000 | NO_WINDOW) if WIN else 0
        subprocess.Popen([venv_python(), str(ROOT / "tools" / "apply_update.py"), "--server"], cwd=str(ROOT), creationflags=flags, close_fds=True)
        log("웹 서버 다시 켜기 요청 (tools/apply_update.py --server)")
    except Exception as e:   # noqa: BLE001
        log(f"웹 서버 다시 켜기 실패: {e}")


# ---------------------------------------------------------------- 점검 모드 (--check)
def check(wait: int) -> int:
    out: dict[str, Any] = {"at": now_s(), "root": str(ROOT), "python": sys.executable}
    exe = find_claude()
    out["claude"] = {"path": exe}
    if exe:
        rc, o, e = sh([exe, "--version"], timeout=60)
        out["claude"]["version"] = (o or e).strip()[:200]
        out["claude"]["ok"] = rc == 0
    gem = shutil.which("gemini")
    out["gemini_cli"] = {"path": gem}
    if gem:
        rc, o, e = sh([gem, "--version"], timeout=60)
        out["gemini_cli"]["version"] = (o or e).strip()[:200]
        out["gemini_cli"]["ok"] = rc == 0
    try:
        from app.modules.chat import vertex as V
        ok, why = V.ready()
        out["vertex"] = {"ready": ok, "why": why, "models": V.models()}
    except Exception as e:   # noqa: BLE001
        out["vertex"] = {"ready": False, "why": f"{type(e).__name__}: {e}"}
    out["git_remote"] = git("remote").strip()
    out["tests_dir"] = (ROOT / "tests").is_dir()
    out["telegram"] = {"token": bool(TG_TOKEN), "chat_id": bool(TG_CHAT)}
    if TG_TOKEN and TG_CHAT:
        tg = Telegram(TG_TOKEN, TG_CHAT)
        try:
            me = tg.api("getMe")
            out["telegram"]["bot"] = me.get("username")
            offset = tg.skip_backlog()
            tg.send("🏓 ping — orchestra 감독 연결 확인입니다.\n"
                    f"claude: {'OK ' + out['claude'].get('version', '') if out['claude'].get('ok') else '없음/오류'}\n"
                    f"gemini CLI: {'OK ' + out['gemini_cli'].get('version', '') if out['gemini_cli'].get('ok') else '없음'}\n"
                    f"Vertex: {'준비됨' if out['vertex'].get('ready') else '불가 — ' + str(out['vertex'].get('why'))}\n\n"
                    f"{wait // 60}분 안에 'pong' 이라고 답장해 주세요.")
            out["telegram"]["ping_sent"] = True
            got, deadline = None, time.time() + wait
            while time.time() < deadline and not got:
                for u in tg.updates(offset, wait=min(30, max(1, int(deadline - time.time())))):
                    offset = u["update_id"] + 1
                    t = tg.mine(u)
                    if t and "pong" in t.lower():
                        got = t
            out["telegram"]["pong"] = bool(got)
            if got:
                tg.send("✅ pong 받았습니다. 양방향 연결 정상입니다. 감독을 켠 뒤 /resume 을 누르면 Step 1 부터 시작합니다.")
            # 감독 루프가 이 메시지들을 다시 읽지 않게
            st = State()
            st.set(tg_offset=offset)
        except Exception as e:   # noqa: BLE001
            out["telegram"]["error"] = str(e).replace(TG_TOKEN, "***")[:300]
    LOG_DIR.mkdir(exist_ok=True)
    CHECK_FILE.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0 if out["telegram"].get("pong") else 1


# ---------------------------------------------------------------- 시작
def single_instance() -> Optional[socket.socket]:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.bind(("127.0.0.1", LOCK_PORT))
        s.listen(1)
        return s
    except OSError:
        s.close()
        return None


def main() -> int:
    ap = argparse.ArgumentParser(description="orchestra 자율 협업 감독")
    ap.add_argument("--check", action="store_true", help="CLI·Vertex 점검 + 텔레그램 ping/pong")
    ap.add_argument("--wait", type=int, default=300, help="--check 에서 pong 을 기다릴 초")
    ap.add_argument("--stop", action="store_true", help="돌고 있는 감독에게 끄라고 알림")
    a = ap.parse_args()
    if a.stop:
        STOP_FILE.write_text(now_s(), encoding="utf-8")
        print("감독에게 끄기 신호를 남겼습니다 (지금 단계를 마친 뒤 꺼짐).")
        return 0
    global _LOCK_SOCK
    lock = single_instance()
    _LOCK_SOCK = lock
    if lock is None:
        print("감독이 이미 돌고 있습니다 (포트 47831). 두 번 켤 수 없습니다.")
        return 2
    if a.check:
        return check(a.wait)
    if not (TG_TOKEN and TG_CHAT):
        log("TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID 가 .env 에 없음 — 텔레그램 없이는 시작하지 않습니다.")
        return 2
    if not STATE_FILE.exists():
        State().save()
    log(f"감독 시작 — {ROOT}")
    Supervisor(Telegram(TG_TOKEN, TG_CHAT)).main_loop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
