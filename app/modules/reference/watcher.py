"""inbox 자동 가져오기: 서버가 켜져 있는 동안 몇 분마다 inbox 를 들여다보고, 새 묶음이 있으면 가져온다.

그 전에 '받은 파일 옮기기'를 한다: 다운로드·문서 폴더에 Meta 가 만든 JSON(예: philosophy_top10.json)이 생기면
inbox\\<그 파일을 받은 날짜>\\ 로 옮긴다. 같은 날 받은 주제별 파일 4개는 한 묶음이 된다.
- 옮기는 파일: 이름에 top10 / meta / 주제 이름(영화·철학·음악·책, movie·philosophy·music·book 등)이 들어가고,
  내용이 레퍼런스 JSON 모양(주제·제목·링크·디자인·내용 같은 칸)인 .json 만. 7일보다 오래된 파일은 건드리지 않는다.
- 감시할 폴더: .env 의 ORCHESTRA_WATCH_DIRS (세미콜론으로 구분). 기본은 다운로드;문서. 비워 두면 옮기지 않는다.

Google Drive 폴더(Drive for desktop 이 노트북에 동기화해 주는 폴더)도 본다 — '복사만' 한다.
- 위치: .env 의 ORCHESTRA_DRIVE_DIR. 비워 두면 'X:\\내 드라이브\\orchestra_meta' 또는 'X:\\My Drive\\orchestra_meta' 를 찾는다.
- Drive 에서는 지우지 않는다(휴대폰·다른 기기에서도 그대로 보이게). 대신 이미 가져온 파일을
  data\\drive_seen.json 에 적어 두어 두 번 가져오지 않는다. 내용이 바뀌면(크기·수정 시각) 다시 가져온다.
- 폴더 전용이므로 이름 검사 없이 내용만 본다. Drive 안의 하위 폴더(예: 2026-09-25\\)는 그대로 한 묶음,
  바로 들어 있는 .json 은 수정 날짜별 묶음이 된다. 이미지도 함께 복사된다.

- 파일을 복사하는 도중에 가져가지 않도록, 폴더 안 모든 파일이 SETTLE_SECONDS 초 동안 바뀌지 않았을 때만 가져온다.
- 가져오다 오류가 나면 그 폴더에 '_가져오기_오류.txt' 를 남기고, 폴더를 고치기(파일을 바꾸기) 전까지 다시 시도하지 않는다.
- 끄려면 .env 에 ORCHESTRA_AUTO_IMPORT=0 . 확인 간격은 ORCHESTRA_AUTO_IMPORT_MINUTES (기본 5분).
"""
import os
import shutil
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Optional

from app.modules.reference import collect, instagram, store

SETTLE_SECONDS = 60
ERROR_FILE = "_가져오기_오류.txt"

NAME_HINTS = ("top10", "top_10", "top-10", "meta")
MAX_AGE_DAYS = 7

state = {
    "enabled": False,
    "watch_dirs": [],
    "drive_dir": None,    # 찾은 Google Drive 폴더 (없으면 None)
    "last_moved": [],     # 최근 옮긴 파일 (최대 10개)
    "interval_min": 5,
    "last_scan": None,
    "last_imports": [],   # 최근 가져온 것 요약 (최대 10개)
    "last_error": None,
    "instagram": None,    # 인스타그램 자동 수집 상태
}
_stop = threading.Event()
_thread: Optional[threading.Thread] = None


def _files(p: Path) -> list[Path]:
    return [x for x in p.rglob("*") if x.is_file()] if p.is_dir() else [p]


def _ready(p: Path) -> bool:
    """복사가 끝났는지: 모든 파일이 한동안 그대로이고, 오류 표시가 최신이 아닐 것."""
    files = _files(p)
    if not files:
        return False
    newest = max(f.stat().st_mtime for f in files if f.name != ERROR_FILE) if any(
        f.name != ERROR_FILE for f in files) else 0
    if time.time() - newest < SETTLE_SECONDS:
        return False
    err = (p / ERROR_FILE) if p.is_dir() else p.with_name(p.name + ".오류.txt")
    return not (err.exists() and err.stat().st_mtime >= newest)  # 고치기 전에는 다시 시도하지 않음


def _watch_dirs() -> list[Path]:
    raw = os.environ.get("ORCHESTRA_WATCH_DIRS")
    if raw is None:
        raw = "~/Downloads;~/Documents"
    dirs = []
    for part in raw.split(";"):
        part = part.strip()
        if part:
            p = Path(os.path.expandvars(os.path.expanduser(part)))
            if p.is_dir():
                dirs.append(p)
    return dirs


def looks_like_meta_json(p: Path, check_name: bool = True) -> bool:
    """이름과 내용으로 Meta 레퍼런스 JSON 인지 판단한다 (엉뚱한 JSON 을 옮기지 않게)."""
    low = p.name.lower()
    if check_name and not (any(h in low for h in NAME_HINTS) or collect.topic_from_name(p.name)):
        return False
    try:
        data = p.read_bytes()
        if collect.check_json_bytes(data) == 0:
            return False
        doc = collect.json.loads(data.decode("utf-8-sig"))
        if isinstance(doc, dict):
            doc = {k: v for k, v in doc.items() if collect._norm(k) not in collect.BATCH_KEYS}
        items = [x for x, _ in collect._json_items(doc) if isinstance(x, dict)]
    except (store.ReferenceRuleError, OSError, ValueError):
        return False
    known = sum(1 for x in items if any(collect._HEADER_LOOKUP.get(collect._norm(k)) for k in x))
    return bool(items) and known >= len(items) / 2


def pull_from_watch_dirs() -> list[dict]:
    """다운로드·문서 폴더의 Meta JSON 을 inbox\\<받은 날짜>\\ 로 옮긴다."""
    moved = []
    now = time.time()
    for d in _watch_dirs():
        for p in d.glob("*.json"):
            try:
                age = now - p.stat().st_mtime
                if age < SETTLE_SECONDS or age > MAX_AGE_DAYS * 86400 or not looks_like_meta_json(p):
                    continue
                batch = datetime.fromtimestamp(p.stat().st_mtime).strftime("%Y-%m-%d")
                folder = collect.INBOX / batch
                folder.mkdir(parents=True, exist_ok=True)
                dest = folder / p.name
                k = 2
                while dest.exists():
                    dest = folder / f"{p.stem}-{k}{p.suffix}"
                    k += 1
                shutil.move(str(p), str(dest))  # 다른 드라이브여도 된다 (복사 후 원본 삭제)
                moved.append({"from": str(p), "to": f"inbox/{batch}/{dest.name}",
                              "at": datetime.now().strftime("%m-%d %H:%M")})
            except OSError as e:
                moved.append({"from": str(p), "failed": str(e)})
    return moved


# ---------------------------------------------------------------- Google Drive (복사만)

DRIVE_SUBDIR = "orchestra_meta"
IMAGE_EXT = (".jpg", ".jpeg", ".png", ".webp", ".gif")


def find_drive_dir() -> Optional[Path]:
    raw = (os.environ.get("ORCHESTRA_DRIVE_DIR") or "").strip()
    if raw:
        p = Path(os.path.expandvars(os.path.expanduser(raw)))
        return p if p.is_dir() else None
    roots = []
    if os.name == "nt":
        roots += [Path(f"{c}:\\") for c in "DEFGHIJKLMNOPQRSTUVWXYZ"]
    roots += [Path.home(), Path.home() / "Google Drive"]
    for r in roots:
        for mine in ("내 드라이브", "My Drive"):
            p = r / mine / DRIVE_SUBDIR
            try:
                if p.is_dir():
                    return p
            except OSError:
                continue
    return None


def _seen_path() -> Path:
    return collect.store.DB_PATH.parent / "drive_seen.json"


def _load_seen() -> dict:
    try:
        return collect.json.loads(_seen_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _sig(f: Path) -> str:
    st = f.stat()
    return f"{st.st_size}:{int(st.st_mtime)}"


def pull_from_drive() -> list[dict]:
    """Drive 폴더에서 새로 생기거나 바뀐 Meta JSON(과 이미지)을 inbox 로 복사한다. Drive 에서는 지우지 않는다."""
    d = find_drive_dir()
    state["drive_dir"] = str(d) if d else None
    if d is None:
        return []
    seen = _load_seen()
    copied, now = [], time.time()

    def fresh(f: Path) -> bool:
        key = str(f.relative_to(d))
        return seen.get(key) != _sig(f) and now - f.stat().st_mtime >= SETTLE_SECONDS

    try:
        entries = sorted(d.iterdir())
    except OSError as e:
        state["last_error"] = f"Drive 폴더를 읽지 못함: {e}"
        return []
    for p in entries:
        try:
            if p.name.startswith(("_", ".")):
                continue
            if p.is_dir():  # 하위 폴더 = 한 묶음 (JSON + 이미지)
                jsons = [f for f in p.glob("*.json") if fresh(f) and looks_like_meta_json(f, check_name=False)]
                if not jsons:
                    continue
                dest = collect.INBOX / p.name
                dest.mkdir(parents=True, exist_ok=True)
                for f in p.iterdir():
                    if f.is_file() and (f in jsons or f.suffix.lower() in IMAGE_EXT):
                        shutil.copy2(f, dest / f.name)
                for f in jsons:
                    seen[str(f.relative_to(d))] = _sig(f)
                copied.append({"from": f"Drive/{p.name}/", "to": f"inbox/{p.name}/",
                               "files": [f.name for f in jsons], "at": datetime.now().strftime("%m-%d %H:%M")})
            elif p.suffix.lower() == ".json" and fresh(p) and looks_like_meta_json(p, check_name=False):
                batch = datetime.fromtimestamp(p.stat().st_mtime).strftime("%Y-%m-%d")
                dest = collect.INBOX / batch
                dest.mkdir(parents=True, exist_ok=True)
                shutil.copy2(p, dest / p.name)
                seen[str(p.relative_to(d))] = _sig(p)
                copied.append({"from": f"Drive/{p.name}", "to": f"inbox/{batch}/{p.name}",
                               "at": datetime.now().strftime("%m-%d %H:%M")})
        except OSError as e:  # Drive 가 아직 내려받는 중이거나 오프라인
            copied.append({"from": f"Drive/{p.name}", "failed": str(e)})
    if copied:
        _seen_path().write_text(collect.json.dumps(seen, ensure_ascii=False, indent=1), encoding="utf-8")
    return copied


def _backdate(folder: Path) -> None:
    """옮겨 온 파일은 바로 가져가도 되도록 '다 받은 상태'로 본다."""
    old = time.time() - SETTLE_SECONDS - 1
    for f in folder.rglob("*"):
        if f.is_file():
            os.utime(f, (old, old))


def scan_once() -> list[dict]:
    """다운로드·문서 폴더에서 Meta JSON 을 옮겨 오고, inbox 를 훑어 준비된 묶음을 모두 가져온다."""
    moved = pull_from_watch_dirs() + pull_from_drive()
    if moved:
        state["last_moved"] = (moved + state["last_moved"])[:10]
        for m in moved:
            if m.get("to"):
                _backdate(collect.INBOX / m["to"].split("/")[1])
    done = []
    for item in collect.list_inbox():
        if not item.get("ok"):
            continue
        p = collect.INBOX / item["name"]
        if not p.exists() or not _ready(p):
            continue
        try:
            res = collect.import_inbox(item["name"])
            summary = {"name": item["name"], "at": datetime.now().strftime("%m-%d %H:%M"),
                       "added": len(res["added"]), "seen_again": len(res["seen_again"]),
                       "errors": len(res["errors"]), "links": res.get("links"), "note_id": res.get("note_id")}
            if res["errors"] and p.exists():
                target = (p / ERROR_FILE) if p.is_dir() else p.with_name(p.name + ".오류.txt")
                target.write_text("\r\n".join(
                    ["가져오기 중 오류가 있었습니다. 고친 뒤 저장하면 자동으로 다시 가져옵니다.", ""]
                    + [f"- {e['where']}: {e['reason']}" for e in res["errors"]]
                    + [f"! {w}" for w in res["warnings"]]), encoding="utf-8")
        except Exception as e:  # 한 묶음이 실패해도 감시는 계속한다
            if not p.exists():  # 그 사이 화면에서 먼저 가져간 경우
                continue
            summary = {"name": item["name"], "at": datetime.now().strftime("%m-%d %H:%M"), "failed": str(e)}
            if p.exists():
                target = (p / ERROR_FILE) if p.is_dir() else p.with_name(p.name + ".오류.txt")
                target.write_text(f"가져오기 실패: {e}\r\n고친 뒤 저장하면 자동으로 다시 가져옵니다.\r\n", encoding="utf-8")
        done.append(summary)
    return done


def _instagram_tick() -> None:
    """인스타그램 API 설정이 있으면, 마지막 수집 후 IG_COLLECT_DAYS(기본 3)일이 지났을 때 새로 모은다."""
    if not instagram.configured():
        state["instagram"] = {"configured": False}
        return
    try:
        days = float(os.environ.get("IG_COLLECT_DAYS", "3"))
    except ValueError:
        days = 3.0
    info = {"configured": True, "every_days": days, "last_run": instagram.load_state().get("last_run")}
    if instagram.due(days):
        try:
            rep = instagram.collect_now()
            info.update(last_run=instagram.load_state().get("last_run"), last_report=rep, last_error=None)
            state["last_imports"] = ([{"name": f"인스타그램 {rep['batch']}", "at": datetime.now().strftime("%m-%d %H:%M"),
                                       "added": (rep.get("import") or {}).get("added"), "errors": len(rep["errors"])}]
                                     + state["last_imports"])[:10]
        except Exception as e:
            info["last_error"] = str(e)
    state["instagram"] = info


def _loop() -> None:
    while not _stop.is_set():
        try:
            _instagram_tick()
        except Exception as e:
            state["last_error"] = f"인스타그램: {type(e).__name__}: {e}"
        try:
            got = scan_once()
            state["last_scan"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            if got:
                state["last_imports"] = (got + state["last_imports"])[:10]
            state["last_error"] = None
        except Exception as e:
            state["last_error"] = f"{type(e).__name__}: {e}"
        _stop.wait(state["interval_min"] * 60)


def start() -> None:
    """서버가 켜질 때 한 번 부른다(main.py lifespan)."""
    global _thread
    if os.environ.get("ORCHESTRA_AUTO_IMPORT", "1").strip() in ("0", "false", "off", "no"):
        state["enabled"] = False
        return
    try:
        state["interval_min"] = max(1, int(os.environ.get("ORCHESTRA_AUTO_IMPORT_MINUTES", "5")))
    except ValueError:
        state["interval_min"] = 5
    state["enabled"] = True
    state["watch_dirs"] = [str(d) for d in _watch_dirs()]
    d = find_drive_dir()
    state["drive_dir"] = str(d) if d else None
    _stop.clear()
    _thread = threading.Thread(target=_loop, name="inbox-watcher", daemon=True)
    _thread.start()


def stop() -> None:
    _stop.set()
