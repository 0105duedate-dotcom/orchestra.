"""Meta AI가 준 다운로드 링크의 JSON 파일을 inbox 묶음 폴더에 받아 두는 명령.

orchestra 화면(레퍼런스 탭 → 'Meta 링크로 받기')에서도 똑같이 할 수 있다. 이 명령은 화면 없이 할 때 쓴다.
Meta가 준 requests 코드 대신 이것을 쓰면: 설치할 것 없이 받고, 올바른 JSON 인지 확인하고,
orchestra 가 가져갈 자리(inbox\\<수집일>\\)에 넣는다. 서버가 켜져 있으면 1분 뒤 자동으로 가져간다.

사용 (C:\\orchestra 에서):
    .venv\\Scripts\\python tools\\fetch_meta.py 링크1 링크2 링크3 링크4
    .venv\\Scripts\\python tools\\fetch_meta.py 링크1 --date 2026-09-25     묶음 이름 직접 지정 (기본: 오늘)
    .venv\\Scripts\\python tools\\fetch_meta.py 링크1 링크2 --import         받은 뒤 바로 가져오기
    .venv\\Scripts\\python tools\\fetch_meta.py --file C:\\Users\\정병철\\Documents\\philosophy_top10.json
                                                                         이미 받아 둔 파일을 inbox 로 복사
"""
import argparse
import datetime as dt
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.db import init_db  # noqa: E402
from app.modules.reference import collect, store  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description="Meta JSON → inbox 묶음 폴더")
    ap.add_argument("urls", nargs="*", help="Meta AI가 준 다운로드 링크들")
    ap.add_argument("--file", action="append", default=[], help="이미 받아 둔 JSON 파일 경로 (여러 번 가능)")
    ap.add_argument("--date", default=dt.date.today().isoformat(), help="묶음 이름 (기본: 오늘)")
    ap.add_argument("--import", dest="do_import", action="store_true", help="받은 뒤 바로 가져오기")
    args = ap.parse_args()
    if not args.urls and not args.file:
        print(__doc__)
        return 1

    ok = True
    if args.urls:
        got = collect.fetch_to_inbox(args.urls, args.date)
        print(f"묶음 폴더: {got['folder']}")
        for s in got["saved"]:
            print(f"  OK {s['file']} — {s['items']}개 항목" + (f", 주제: {s['topic']}" if s["topic"] else ""))
        for f in got["failed"]:
            ok = False
            print(f"  X {f['url']}\n    {f['reason']}")
    for f in args.file:
        src = Path(f)
        try:
            n = collect.check_json_bytes(src.read_bytes())
        except store.ReferenceRuleError as e:
            ok = False
            print(f"  X {src.name}: {e}")
            continue
        folder = collect.INBOX / args.date
        folder.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, folder / src.name)
        print(f"  OK {src.name} 복사 — {n}개 항목")

    if args.do_import:
        init_db()
        res = collect.import_inbox(args.date)
        print(f"가져옴: 새로 {len(res['added'])}건 {res['by_topic']}, 다시 보인 인기 게시물 {len(res['seen_again'])}건, "
              f"자동 연결 {res.get('links')}, 오류 {len(res['errors'])}건")
        for w in res["warnings"][:10]:
            print("  !", w)
    else:
        print("다음: 서버가 켜져 있으면 1분 뒤 자동으로 가져갑니다 (또는 레퍼런스 탭 [inbox 확인])")
    return 0 if ok else 2


if __name__ == "__main__":
    sys.exit(main())
