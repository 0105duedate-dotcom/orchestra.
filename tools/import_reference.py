"""Meta가 만든 레퍼런스 자료를 가져오는 명령.

사용 (C:\\orchestra 에서):
    .venv\\Scripts\\python tools\\import_reference.py            inbox 에 뭐가 있는지 보기
    .venv\\Scripts\\python tools\\import_reference.py 0922       inbox\\0922 폴더(목록.json + 이미지) 가져오기
    .venv\\Scripts\\python tools\\import_reference.py meta.xlsx  inbox\\meta.xlsx 가져오기
    --no-download   이미지 주소(https://…)를 내려받지 않음
    --keep          가져온 뒤 inbox\\_가져옴 으로 옮기지 않음
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.db import init_db  # noqa: E402
from app.modules.reference import collect  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description="inbox → orchestra 레퍼런스")
    ap.add_argument("name", nargs="?", help="inbox 안의 폴더 또는 파일 이름")
    ap.add_argument("--no-download", action="store_true")
    ap.add_argument("--keep", action="store_true")
    args = ap.parse_args()
    init_db()
    if not args.name:
        print(f"inbox: {collect.INBOX}")
        print(json.dumps(collect.list_inbox(), ensure_ascii=False, indent=2))
        return 0
    res = collect.import_inbox(args.name, download_images=not args.no_download, move_when_done=not args.keep)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
