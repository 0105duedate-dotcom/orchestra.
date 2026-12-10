"""일상용 서버 실행기. start.bat / 자동 시작이 pythonw.exe(창 없음)로 실행한다.

- 로그: logs/server.log (5MB가 넘으면 시작할 때 server.log.1 로 넘긴다)
- PID: logs/server.pid (stop.bat 이 읽는다)
- 잠금: logs/server.lock 으로 서버가 두 개 뜨지 않게 한다
"""
import atexit
import msvcrt
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOG_DIR = ROOT / "logs"
LOG_FILE = LOG_DIR / "server.log"
PID_FILE = LOG_DIR / "server.pid"
LOCK_FILE = LOG_DIR / "server.lock"
# v75(2026-12-10, 병철 요청): 외부 네트워크(jbc 호스트)에서도 들어오게 0.0.0.0 에 묶는다.
# 노트북 안에서는 예전처럼 http://127.0.0.1:8000 으로 열린다(0.0.0.0 은 '모든 주소'라 루프백도 포함).
# 되돌리려면 환경변수 ORCHESTRA_HOST=127.0.0.1 (포트는 ORCHESTRA_PORT, 기본 8000).
DEFAULT_HOST, DEFAULT_PORT = "0.0.0.0", 8000


def bind_address(env=None) -> tuple[str, int]:
    """서버가 묶일 (호스트, 포트). 환경변수가 비었거나 이상하면 기본값."""
    env = os.environ if env is None else env
    host = (env.get("ORCHESTRA_HOST") or "").strip() or DEFAULT_HOST
    try:
        port = int((env.get("ORCHESTRA_PORT") or "").strip() or DEFAULT_PORT)
        if not 0 < port < 65536:
            raise ValueError
    except ValueError:
        port = DEFAULT_PORT
    return host, port


HOST, PORT = bind_address()
MAX_LOG_BYTES = 5 * 1024 * 1024

LOG_CONFIG = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "default": {"format": "%(asctime)s %(levelname)s %(message)s"},
    },
    "handlers": {
        "default": {"class": "logging.StreamHandler", "formatter": "default", "stream": "ext://sys.stderr"},
    },
    "loggers": {
        "uvicorn": {"handlers": ["default"], "level": "INFO", "propagate": False},
        "uvicorn.error": {"level": "INFO"},
        "uvicorn.access": {"handlers": ["default"], "level": "INFO", "propagate": False},
    },
}


def main() -> int:
    LOG_DIR.mkdir(exist_ok=True)

    # 이미 다른 서버가 잠금을 쥐고 있으면 조용히 끝낸다.
    lock = open(LOCK_FILE, "a+")
    lock.seek(0)
    try:
        msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError:
        return 0

    if LOG_FILE.exists() and LOG_FILE.stat().st_size > MAX_LOG_BYTES:
        LOG_FILE.replace(LOG_FILE.with_suffix(".log.1"))
    log = open(LOG_FILE, "a", encoding="utf-8", buffering=1)
    sys.stdout = sys.stderr = log  # pythonw 에는 콘솔이 없으므로 로그 파일로 보낸다

    PID_FILE.write_text(str(os.getpid()))
    (ROOT / "data" / "server_off").unlink(missing_ok=True)   # stop.bat 이 남긴 '일부러 끔' 표시 — 다시 켰으니 지킴이가 지켜도 됨
    atexit.register(lambda: PID_FILE.unlink(missing_ok=True))

    os.chdir(ROOT)
    sys.path.insert(0, str(ROOT))
    import uvicorn

    uvicorn.run("app.main:app", host=HOST, port=PORT, log_config=LOG_CONFIG)
    return 0


if __name__ == "__main__":
    sys.exit(main())
