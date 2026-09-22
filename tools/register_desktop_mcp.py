"""Claude 데스크톱 앱(채팅 탭)에 기억 저장소 MCP 서버를 등록한다.

앱이 켜져 있으면 종료할 때 설정 파일을 덮어쓰므로, 앱을 완전히 종료한 뒤 실행한다.
    C:\\orchestra\\.venv\\Scripts\\python tools\\register_desktop_mcp.py
"""
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONFIG = Path(os.environ["APPDATA"]) / "Claude" / "claude_desktop_config.json"
ENTRY = {
    "command": str(ROOT / ".venv" / "Scripts" / "python.exe"),
    "args": [str(ROOT / "app" / "mcp_server.py")],
}


def claude_running() -> bool:
    out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq claude.exe", "/NH"],
                         capture_output=True, text=True).stdout
    return "claude.exe" in out.lower()


def main() -> int:
    if claude_running():
        print("Claude 앱이 아직 켜져 있습니다. 트레이 아이콘에서 완전히 종료한 뒤 다시 실행하세요.")
        return 1

    cfg = json.loads(CONFIG.read_text(encoding="utf-8")) if CONFIG.exists() else {}
    if cfg.get("mcpServers", {}).get("orchestra-memory") == ENTRY:
        print("이미 등록되어 있습니다. 앱을 켜면 됩니다.")
        return 0

    if CONFIG.exists():
        backup = CONFIG.with_name(CONFIG.name + ".bak-" + datetime.now().strftime("%Y%m%d-%H%M%S"))
        shutil.copy2(CONFIG, backup)
        print(f"백업: {backup}")
    CONFIG.parent.mkdir(parents=True, exist_ok=True)
    cfg.setdefault("mcpServers", {})["orchestra-memory"] = ENTRY
    CONFIG.write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("등록했습니다. 이제 Claude 앱을 켜세요.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
