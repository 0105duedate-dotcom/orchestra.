"""orchestra 업데이트 적용 — 커밋 → (패키지 설치) → 서버 다시 켜기 → (필요하면) Claude 데스크톱 앱 다시 켜기.

병철 요청(2026-09-26): 코드를 노트북에 올린 뒤 매번 손으로 하던
'Claude Code 탭에서 커밋 → stop.bat → start.bat → 데스크톱 앱 재시작'을 한 번에.

부르는 길
  1) Claude: MCP 도구 apply_update → spawn() 으로 이 파일을 창 없이, 부모(MCP 서버·앱)와 떨어진 프로세스로 실행하고 바로 돌아간다.
     그래서 서버와 앱을 끄는 동안에도 끝까지 간다.
  2) 병철: C:\\orchestra\\업데이트.bat 더블클릭 (창에 진행 상황이 보임)

커밋 메시지: data\\update_message.txt (Claude 가 써 둠, 커밋하면 update_message.done.txt 로 바뀜). 없으면 '업데이트 적용 (날짜)'.
결과: data\\update_result.json (단계마다 갱신, job 으로 구분) · logs\\update.log
표준 라이브러리만 쓴다 (가상환경이 망가져도 돌아가게).
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.request
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA, LOGS = ROOT / "data", ROOT / "logs"
MSG_FILE = DATA / "update_message.txt"
RESULT_FILE = DATA / "update_result.json"
LOG_FILE = LOGS / "update.log"
LOCK_FILE = LOGS / "update.lock"
PID_FILE = LOGS / "server.pid"
SERVER_URL = "http://127.0.0.1:8000/api/notes"
WIN = os.name == "nt"
NO_WINDOW = 0x08000000 if WIN else 0                    # CREATE_NO_WINDOW
DETACHED = (0x00000008 | 0x00000200) if WIN else 0     # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
BREAKAWAY = 0x01000000 if WIN else 0                   # CREATE_BREAKAWAY_FROM_JOB — 앱이 꺼질 때 같이 꺼지지 않게

result: dict = {}
_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))   # 127.0.0.1 은 프록시를 거치지 않게


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def log(msg: str) -> None:
    line = f"{_now()} {msg}"
    try:
        print(line, flush=True)
    except Exception:   # pythonw 는 화면이 없다
        pass
    LOGS.mkdir(exist_ok=True)
    with open(LOG_FILE, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def save() -> None:
    DATA.mkdir(exist_ok=True)
    tmp = RESULT_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(RESULT_FILE)


def run(cmd: list, timeout: int = 120) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace",
                          timeout=timeout, creationflags=NO_WINDOW)


def popen_detached(cmd: list) -> subprocess.Popen:
    """부모와 떨어진 프로세스로 실행 (부모가 꺼져도 계속 돈다)."""
    kw = dict(cwd=ROOT, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True)
    if WIN:
        try:
            return subprocess.Popen(cmd, creationflags=DETACHED | BREAKAWAY, **kw)
        except OSError:   # 부모가 속한 작업 묶음이 떨어져 나가기를 허락하지 않으면
            return subprocess.Popen(cmd, creationflags=DETACHED, **kw)
    return subprocess.Popen(cmd, start_new_session=True, **kw)


def spawn(commit: bool = True, server: bool = True, app: bool = False, message: str | None = None, deps: bool = False) -> str:
    """MCP 도구가 부른다: 메시지를 파일로 남기고 이 파일을 따로 떼어 실행한 뒤 job 이름을 돌려준다."""
    job = datetime.now().strftime("%Y%m%d-%H%M%S")
    if message:
        DATA.mkdir(exist_ok=True)
        MSG_FILE.write_text(message.strip() + "\n", encoding="utf-8")
    base = Path(getattr(sys, "_base_executable", sys.executable))   # 가상환경 실행기를 거치지 않는 진짜 파이썬
    exe = base.with_name("pythonw.exe") if WIN and base.with_name("pythonw.exe").exists() else base
    args = [str(exe), str(Path(__file__).resolve()), "--job", job]
    args += ["--commit"] if commit else []
    args += ["--server"] if server else []
    args += ["--app"] if app else []
    args += ["--deps"] if deps else []
    popen_detached(args)
    return job


# ---------------------------------------------------------------- 1. 커밋

def find_git() -> str | None:
    g = shutil.which("git")
    if g:
        return g
    cands = [r"C:\Program Files\Git\cmd\git.exe", r"C:\Program Files (x86)\Git\cmd\git.exe",
             os.path.expandvars(r"%LOCALAPPDATA%\Programs\Git\cmd\git.exe")]
    return next((c for c in cands if os.path.exists(c)), None)


def commit() -> dict:
    git = find_git()
    if not git:
        return {"ok": False, "error": "git 을 찾지 못했습니다 (Git for Windows 설치 확인)"}
    G = [git, "-c", "core.quotepath=false"]
    if (ROOT / ".git" / "index.lock").exists():
        return {"ok": False, "error": ".git\\index.lock 이 있습니다 — 다른 git 작업(Claude Code 탭 등)이 도는 중인지 확인하세요"}
    st = run(G + ["status", "--porcelain"])
    if st.returncode:
        return {"ok": False, "error": st.stderr.strip()[-300:]}
    changed = [ln[3:] for ln in st.stdout.splitlines() if ln.strip()]
    if not changed:
        return {"ok": True, "skipped": "바뀐 파일이 없어 커밋하지 않음"}
    message = MSG_FILE.read_text(encoding="utf-8-sig").strip() if MSG_FILE.exists() else ""
    if not message:
        message = f"업데이트 적용 ({datetime.now():%Y-%m-%d %H:%M})"
    add = run(G + ["add", "-A"])
    if add.returncode:
        return {"ok": False, "error": add.stderr.strip()[-300:]}
    ident = []
    if not (run(G + ["config", "user.email"]).stdout.strip() and run(G + ["config", "user.name"]).stdout.strip()):
        # 이름·이메일 설정이 하나라도 없으면 지난 커밋의 것을 쓴다
        who = run(G + ["log", "-1", "--format=%an%n%ae"]).stdout.splitlines()
        if len(who) >= 2:
            ident = ["-c", f"user.name={who[0]}", "-c", f"user.email={who[1]}"]
    LOGS.mkdir(exist_ok=True)
    mf = LOGS / "update_commit_msg.txt"
    mf.write_text(message + "\n", encoding="utf-8")
    c = run(G + ident + ["commit", "-F", str(mf)])
    if c.returncode:
        return {"ok": False, "error": (c.stdout + c.stderr).strip()[-400:]}
    if MSG_FILE.exists():
        MSG_FILE.replace(MSG_FILE.with_name("update_message.done.txt"))   # 다음 커밋에 다시 쓰이지 않게
    head = run(G + ["log", "-1", "--format=%h %s"]).stdout.strip()
    return {"ok": True, "commit": head, "n_files": len(changed), "files": changed[:60]}


# ---------------------------------------------------------------- 1-2. 패키지 (requirements.txt)

def install_deps() -> dict:
    """requirements.txt 에 새로 들어간 패키지를 가상환경에 설치 (이미 있으면 몇 초). 처음 claude-agent-sdk 는 100MB 남짓."""
    py = ROOT / ".venv" / "Scripts" / ("python.exe" if WIN else "python")
    if not py.exists():
        py = Path(sys.executable)
    r = run([str(py), "-m", "pip", "install", "--disable-pip-version-check", "-q", "-r", str(ROOT / "requirements.txt")], timeout=900)
    if r.returncode:
        return {"ok": False, "error": (r.stdout + r.stderr).strip()[-600:]}
    return {"ok": True}


# ---------------------------------------------------------------- 2. 서버 (stop.bat → start.bat 과 같은 일, 브라우저는 열지 않음)

def server_up(timeout: float = 1.5) -> bool:
    try:
        _opener.open(SERVER_URL, timeout=timeout).close()
        return True
    except Exception:
        return False


def restart_server() -> dict:
    if not WIN:
        return {"ok": False, "error": "윈도우에서만 합니다"}
    stopped = "꺼져 있었음"
    if PID_FILE.exists():
        pid = PID_FILE.read_text().strip()
        out = run(["tasklist", "/FI", f"PID eq {pid}", "/FI", "IMAGENAME eq pythonw.exe", "/NH"]).stdout
        if pid and pid in out:   # 번호가 다른 프로그램에 다시 쓰였을 수 있으니 pythonw.exe 인지 확인
            run(["taskkill", "/PID", pid, "/F"])
            stopped = "껐음"
        PID_FILE.unlink(missing_ok=True)
    elif server_up():
        stopped = "켜져 있지만 logs\\server.pid 가 없어 끄지 못함 (직접 켠 서버?)"
    for _ in range(10):
        if not server_up():
            break
        time.sleep(1)
    if server_up():
        return {"ok": False, "stopped": stopped, "error": "옛 서버가 아직 응답함 — 새 코드가 적용되지 않았을 수 있음"}
    popen_detached([str(ROOT / ".venv" / "Scripts" / "pythonw.exe"), str(ROOT / "tools" / "serve.py")])
    for i in range(40):
        time.sleep(1)
        if server_up():
            return {"ok": True, "stopped": stopped, "started_in_s": i + 1}
    return {"ok": False, "stopped": stopped, "error": "40초 안에 서버가 응답하지 않음 — logs\\server.log 확인"}


# ---------------------------------------------------------------- 3. Claude 데스크톱 앱 (새 MCP 도구를 읽게)

PS_HEAD = "$ErrorActionPreference = 'SilentlyContinue'; [Console]::OutputEncoding = [Text.Encoding]::UTF8\n"
# 데스크톱 앱 = claude.exe 중 옆에 resources\app.asar 가 있거나(Electron) --type= 도우미 프로세스를 거느린 것.
# Claude Code(명령줄 claude.exe)는 둘 다 아니므로 건드리지 않는다.
PS_FIND = PS_HEAD + r"""
$all = @(Get-CimInstance Win32_Process -Filter "Name='claude.exe'")
$paths = $all | Where-Object { $_.ExecutablePath } | Group-Object ExecutablePath | Where-Object {
  (Test-Path (Join-Path (Split-Path $_.Name) 'resources\app.asar')) -or
  (@($_.Group | Where-Object { $_.CommandLine -like '*--type=*' }).Count -gt 0) } | ForEach-Object { $_.Name }
$paths
"""


def ps(script: str, timeout: int = 60) -> subprocess.CompletedProcess:
    enc = base64.b64encode(script.encode("utf-16-le")).decode()
    return run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-EncodedCommand", enc], timeout)


def app_paths() -> list[str]:
    return [ln.strip() for ln in ps(PS_FIND).stdout.splitlines() if ln.strip()]


def restart_app() -> dict:
    if not WIN:
        return {"ok": False, "error": "윈도우에서만 합니다"}
    paths = app_paths()
    if not paths:
        return {"ok": False, "error": "켜져 있는 Claude 데스크톱 앱을 찾지 못함 — 직접 켜 주세요"}
    path = paths[0]
    q = path.replace("'", "''")
    ps(PS_HEAD + f"""Get-CimInstance Win32_Process -Filter "Name='claude.exe'" | Where-Object {{ $_.ExecutablePath -eq '{q}' }} |
  ForEach-Object {{ Stop-Process -Id $_.ProcessId -Force }}""")
    for _ in range(20):
        if path not in app_paths():
            break
        time.sleep(1)
    time.sleep(2)
    how = ps(PS_HEAD + f"""$a = Get-StartApps | Where-Object {{ $_.Name -eq 'Claude' }} | Select-Object -First 1
if ($a) {{ Start-Process ("shell:AppsFolder\\" + $a.AppID); 'start-menu ' + $a.AppID }} else {{ Start-Process -FilePath '{q}'; 'exe' }}""").stdout.strip()
    for i in range(60):
        time.sleep(1)
        if app_paths():
            return {"ok": True, "app": path, "launched_by": how, "back_in_s": i + 1}
    return {"ok": False, "app": path, "launched_by": how, "error": "60초 안에 앱이 다시 뜨지 않음 — 직접 켜 주세요"}


# ---------------------------------------------------------------- 순서대로

def main() -> int:
    ap = argparse.ArgumentParser(description="orchestra 업데이트 적용")
    ap.add_argument("--commit", action="store_true", help="git 커밋 (data\\update_message.txt)")
    ap.add_argument("--server", action="store_true", help="웹 서버 다시 켜기")
    ap.add_argument("--app", action="store_true", help="Claude 데스크톱 앱 다시 켜기 (새 MCP 도구)")
    ap.add_argument("--deps", action="store_true", help="requirements.txt 패키지 설치 (서버 다시 켜기 전에)")
    ap.add_argument("--job", default=None)
    a = ap.parse_args()
    if not (a.commit or a.server or a.app or a.deps):
        a.commit = a.server = a.app = a.deps = True

    LOGS.mkdir(exist_ok=True)
    try:   # 두 개가 동시에 돌지 않게 (10분 넘은 잠금은 버림)
        if LOCK_FILE.exists() and time.time() - LOCK_FILE.stat().st_mtime > 600:
            LOCK_FILE.unlink()
        fd = os.open(LOCK_FILE, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        os.close(fd)
    except FileExistsError:
        log("다른 업데이트 적용이 도는 중이라 끝냅니다.")
        return 1

    global result
    result = {"job": a.job or datetime.now().strftime("%Y%m%d-%H%M%S"), "state": "도는 중", "started_at": _now(),
              "asked": {"commit": a.commit, "deps": a.deps, "server": a.server, "app": a.app}, "steps": {}}
    save()
    try:
        steps = [("commit", "커밋", commit, a.commit), ("deps", "패키지 설치", install_deps, a.deps),
                 ("server", "서버 다시 켜기", restart_server, a.server),
                 ("app", "Claude 데스크톱 앱 다시 켜기", restart_app, a.app)]   # 앱은 맨 마지막 (연결이 끊기므로)
        for key, name, fn, want in steps:
            if not want:
                continue
            log(f"[{name}] 시작")
            result["steps"][key] = {"state": "도는 중"}
            save()
            try:
                r = fn()
            except Exception as e:
                r = {"ok": False, "error": f"{type(e).__name__}: {e}"}
            result["steps"][key] = r
            save()
            log(f"[{name}] {'끝' if r.get('ok') else '실패'} — {json.dumps(r, ensure_ascii=False)[:500]}")
        result["ok"] = all(s.get("ok") for s in result["steps"].values())
        result["state"] = "끝"
        result["finished_at"] = _now()
        save()
        log("모두 끝났습니다." if result["ok"] else "일부 단계가 실패했습니다 — 위 내용을 확인하세요.")
        return 0 if result["ok"] else 2
    finally:
        LOCK_FILE.unlink(missing_ok=True)


if __name__ == "__main__":
    sys.exit(main())
