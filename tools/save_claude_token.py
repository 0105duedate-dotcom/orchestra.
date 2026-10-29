"""오케스트라 전용 Claude 열쇠(claude setup-token 이 준 sk-ant-oat01-…)를 .env 의 CLAUDE_CODE_OAUTH_TOKEN 에 넣는다.
claude_token.bat 이 부른다. 열쇠는 화면·로그·git 에 남기지 않는다(.env 는 .gitignore)."""
import getpass
import re
import sys
from pathlib import Path

ENV = Path(__file__).resolve().parent.parent / ".env"
KEY = "CLAUDE_CODE_OAUTH_TOKEN"


def main() -> int:
    print("위에 나온 sk-ant-oat01- 로 시작하는 열쇠를 붙여 넣고 Enter 를 누르세요.")
    print("(붙여 넣기: 마우스 오른쪽 클릭 또는 Ctrl+V — 화면에는 안 보이는 게 정상입니다. 그냥 Enter 면 취소)")
    tok = re.sub(r"\s+", "", getpass.getpass("열쇠: "))
    if not tok:
        print("취소했습니다 — .env 는 그대로입니다.")
        return 1
    if not tok.startswith("sk-ant-oat"):
        print("sk-ant-oat 로 시작하지 않습니다 — 열쇠를 다시 복사해 이 파일을 한 번 더 실행해 주세요. (.env 는 그대로)")
        return 1
    lines = ENV.read_text(encoding="utf-8").splitlines() if ENV.exists() else []
    out, done = [], False
    for ln in lines:
        if re.match(rf"\s*{KEY}\s*=", ln):
            if not done:
                out.append(f"{KEY}={tok}")
                done = True
            continue
        out.append(ln)
    if not done:
        out.append(f"{KEY}={tok}")
    ENV.write_text("\n".join(out) + "\n", encoding="utf-8")
    print(f".env 에 넣었습니다 (…{tok[-4:]}). 오케스트라 대화창에서 바로 다시 보내면 됩니다 — 서버를 다시 켤 필요 없음.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
