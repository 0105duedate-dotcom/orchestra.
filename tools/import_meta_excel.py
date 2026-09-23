"""(예전 이름) 엑셀 파일 하나를 경로로 가져오기. 새 방식은 tools/import_reference.py 를 쓴다.

    .venv\\Scripts\\python tools\\import_meta_excel.py 어딘가\\meta.xlsx
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.db import init_db  # noqa: E402
from app.modules.reference import collect  # noqa: E402

if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(__doc__)
        sys.exit(1)
    init_db()
    p = Path(sys.argv[1])
    fn = collect.import_json if p.suffix.lower() == ".json" else collect.import_excel
    kw = {"folder": p.parent} if fn is collect.import_json else {}
    print(json.dumps(fn(p.read_bytes(), p.name, **kw), ensure_ascii=False, indent=2))
