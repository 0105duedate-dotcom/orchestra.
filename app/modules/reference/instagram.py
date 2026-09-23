"""인스타그램 공식 API로 주제별 인기 게시물을 직접 모은다 (Meta AI 없이, 사람 손 없이).

무엇을 쓰나: Instagram Graph API 의 '해시태그 검색' — Meta가 공식으로 열어 둔 통로다.
  1) 해시태그 이름 → 해시태그 번호   (GET /ig_hashtag_search?user_id=..&q=북스타그램)
  2) 그 해시태그의 인기 게시물       (GET /{해시태그 번호}/top_media?user_id=..&fields=..)
     → 캡션, 이미지 주소, 게시물 링크, 좋아요 수, 댓글 수, 올린 시각
  3) (선택) 지켜볼 계정의 최근 게시물 — 비즈니스 디스커버리
     (GET /{내 계정}?fields=business_discovery.username(계정이름){...media{...}})
     → 해시태그와 달리 게시자 이름이 남는다. 프로페셔널(비즈니스·크리에이터) 계정만 볼 수 있다.
주제마다 해시태그 몇 개의 인기 게시물을 모아 좋아요 순으로 10개를 고르고, 이미지를 바로 내려받아
inbox\\<오늘 날짜>\\instagram.json 으로 둔다 → orchestra 가 평소처럼 가져가고, Claude가 디자인·내용 설명을 채운다.

필요한 것(.env, 한 번만): IG_USER_ID(인스타 비즈니스/크리에이터 계정 번호), IG_ACCESS_TOKEN(페이스북 로그인 토큰).
해시태그 목록: config\\instagram_hashtags.json (주제별). 7일 동안 서로 다른 해시태그는 30개까지만 조회된다는
인스타그램 규칙이 있어서, 같은 해시태그를 되풀이해 쓰는 것은 괜찮지만 종류를 30개 넘게 늘리면 안 된다.

알아둘 점
- 해시태그로 모은 게시물은 게시자 ID(username)를 받을 수 없다(인스타 규칙). 지켜볼 계정으로 모은 것은 남는다.
- 여러 장 게시물은 첫 장, 동영상은 이미지 없이 캡션만 저장한다.
- 이미지 주소는 금방 막히므로 모을 때 바로 내려받는다. 사본은 개인 참고용.
"""
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime
from pathlib import Path
from typing import Optional

from app.core.db import ROOT_DIR
from app.modules.reference import collect, store

CONFIG = ROOT_DIR / "config" / "instagram_hashtags.json"
DEFAULT_TAGS = {
    "영화": ["영화추천", "영화명대사", "영화스타그램"],
    "철학": ["철학", "철학스타그램", "인문학"],
    "음악": ["음악추천", "플레이리스트", "음악스타그램"],
    "책": ["책스타그램", "북스타그램", "책추천"],
}
PER_TOPIC = 10
ACCOUNT_RECENT_DAYS = 30   # 지켜볼 계정은 최근 30일 게시물만 후보로
FIELDS = "id,caption,media_type,media_url,permalink,like_count,comments_count,timestamp,children{media_type,media_url}"


class InstagramError(store.ReferenceRuleError):
    pass


def _base() -> str:
    # 시험할 때는 IG_GRAPH_BASE 로 가짜 서버를 가리킬 수 있다.
    return (os.environ.get("IG_GRAPH_BASE") or f"https://graph.facebook.com/{os.environ.get('IG_GRAPH_VERSION', 'v24.0')}").rstrip("/")


def _creds() -> tuple[str, str]:
    uid = (os.environ.get("IG_USER_ID") or "").strip()
    tok = (os.environ.get("IG_ACCESS_TOKEN") or "").strip()
    if not uid or not tok:
        raise InstagramError("인스타그램 API 설정이 없습니다 (.env 의 IG_USER_ID, IG_ACCESS_TOKEN).")
    return uid, tok


def configured() -> bool:
    return bool((os.environ.get("IG_USER_ID") or "").strip() and (os.environ.get("IG_ACCESS_TOKEN") or "").strip())


def _get(path: str, **params) -> dict:
    _, tok = _creds()
    params["access_token"] = tok
    url = f"{_base()}/{path.lstrip('/')}?{urllib.parse.urlencode(params)}"
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "orchestra"}), timeout=30) as res:
            return json.loads(res.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            err = json.loads(e.read().decode("utf-8")).get("error", {})
        except ValueError:
            err = {}
        msg = err.get("message") or str(e)
        if err.get("code") == 190:
            msg = "토큰이 만료됐거나 잘못됐습니다 — .env 의 IG_ACCESS_TOKEN 을 새로 발급해 넣어 주세요. (" + msg + ")"
        raise InstagramError(f"인스타그램 API 오류: {msg}") from None
    except urllib.error.URLError as e:
        raise InstagramError(f"인스타그램 API 에 연결하지 못했습니다: {e.reason}") from None


def _load_config() -> dict:
    try:
        return json.loads(CONFIG.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def load_accounts() -> dict[str, list[str]]:
    """설정 파일의 "계정": {"영화": ["계정이름", ...]} — 없으면 빈 목록."""
    acc = _load_config().get("계정") or {}
    try:
        return {collect.normalize_topic(k): [a.lstrip("@").strip() for a in v if a.strip()]
                for k, v in acc.items() if not k.startswith("_")}
    except AttributeError:
        return {}


def load_hashtags() -> dict[str, list[str]]:
    try:
        data = json.loads(CONFIG.read_text(encoding="utf-8"))
        tags = {collect.normalize_topic(k): [t.lstrip("#").strip() for t in v if t.strip()]
                for k, v in data.items() if not k.startswith("_") and k != "계정" and isinstance(v, list)}
    except (OSError, ValueError, AttributeError):
        tags = dict(DEFAULT_TAGS)
    unique = {t for v in tags.values() for t in v}
    if len(unique) > 30:
        raise InstagramError(f"해시태그가 {len(unique)}개입니다. 인스타그램 규칙상 7일에 30개까지만 조회됩니다.")
    return tags


def _state_path() -> Path:
    return store.DB_PATH.parent / "instagram_state.json"


def load_state() -> dict:
    try:
        return json.loads(_state_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save_state(st: dict) -> None:
    _state_path().write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding="utf-8")


def check() -> dict:
    """설정이 맞는지: 계정 번호·토큰으로 내 계정 이름을 읽어 본다."""
    uid, _ = _creds()
    me = _get(uid, fields="username,media_count")
    return {"ok": True, "username": me.get("username"), "hashtags": load_hashtags(), "accounts": load_accounts()}


def _account_media(username: str) -> tuple[list[dict], Optional[int]]:
    """비즈니스 디스커버리: 다른 프로페셔널 계정의 최근 게시물(최대 50개)과 팔로워 수."""
    uid, _ = _creds()
    fields = (f"business_discovery.username({username})"
              "{username,followers_count,media.limit(50){" + FIELDS + "}}")
    res = _get(uid, fields=fields).get("business_discovery") or {}
    return (res.get("media") or {}).get("data") or [], res.get("followers_count")


def _hashtag_id(tag: str, st: dict) -> str:
    ids = st.setdefault("hashtag_ids", {})
    if tag not in ids:  # 번호는 바뀌지 않으므로 한 번 찾으면 저장해 둔다
        uid, _ = _creds()
        res = _get("ig_hashtag_search", user_id=uid, q=tag)
        data = res.get("data") or []
        if not data:
            raise InstagramError(f"#{tag} 해시태그를 찾지 못했습니다.")
        ids[tag] = data[0]["id"]
    return ids[tag]


_TAG_RE = re.compile(r"#([0-9A-Za-z가-힣_]+)")


def _keywords(caption: str, skip: set[str]) -> list[str]:
    """캡션의 해시태그를 키워드로 (검색에 쓴 해시태그는 모두에게 붙어 있으니 뺀다)."""
    out = []
    for t in _TAG_RE.findall(caption or ""):
        if t.lower() not in skip and t not in out:
            out.append(t)
    return out[:8]


def _image_url(m: dict) -> Optional[str]:
    if m.get("media_type") == "IMAGE":
        return m.get("media_url")
    if m.get("media_type") == "CAROUSEL_ALBUM":
        for c in (m.get("children") or {}).get("data", []):
            if c.get("media_type") == "IMAGE" and c.get("media_url"):
                return c["media_url"]
    return None


def collect_now(batch: Optional[str] = None, import_now: bool = True) -> dict:
    """주제별 인기 게시물 10개씩 모아 inbox\\<묶음>\\ 에 JSON+이미지로 두고, 바로 가져온다."""
    uid, _ = _creds()
    tags = load_hashtags()
    accounts = load_accounts()
    st = load_state()
    batch = batch or date.today().isoformat()
    folder = collect.INBOX / batch
    folder.mkdir(parents=True, exist_ok=True)
    out = {"수집일": batch, "출처": "Instagram Graph API 해시태그 인기 게시물"}
    report = {"batch": batch, "topics": {}, "errors": []}

    for topic in list(dict.fromkeys([*tags, *accounts])):
        tlist = tags.get(topic, [])
        pool = {}
        cutoff = time.time() - ACCOUNT_RECENT_DAYS * 86400
        for name in accounts.get(topic, []):
            try:
                media, followers = _account_media(name)
            except InstagramError as e:
                report["errors"].append(f"{topic} @{name}: {e}")
                continue
            for m in media:
                try:
                    ts = datetime.strptime(m.get("timestamp", "")[:19], "%Y-%m-%dT%H:%M:%S").timestamp()
                except ValueError:
                    ts = time.time()
                if m.get("id") and m["id"] not in pool and ts >= cutoff:
                    m["_account"], m["_followers"] = name, followers
                    pool[m["id"]] = m
        for tag in tlist:
            try:
                hid = _hashtag_id(tag, st)
                res = _get(f"{hid}/top_media", user_id=uid, fields=FIELDS, limit=50)
            except InstagramError as e:
                report["errors"].append(f"{topic} #{tag}: {e}")
                continue
            for m in res.get("data") or []:
                if m.get("id") and m["id"] not in pool:
                    m["_tag"] = tag
                    pool[m["id"]] = m
        ranked = sorted(pool.values(), key=lambda m: (m.get("like_count") or 0, m.get("comments_count") or 0),
                        reverse=True)[:PER_TOPIC]
        skip = {t.lower() for t in tlist}
        items = []
        for rank, m in enumerate(ranked, 1):
            img_name = None
            url = _image_url(m)
            if url:
                try:
                    data = collect.download_image(url)
                    ext = store._sniff(data)[1]
                    img_name = f"{topic}_{rank:02d}.{ext}"
                    (folder / img_name).write_bytes(data)
                except Exception as e:  # 이미지는 못 받아도 게시물은 남긴다
                    report["errors"].append(f"{topic} {rank}위 이미지: {type(e).__name__}")
            caption = (m.get("caption") or "").strip()
            items.append({
                "순위": rank,
                "제목": None,
                "링크": m.get("permalink"),
                "캡션": caption[:2000] or None,
                "키워드": _keywords(caption, skip),
                "게시자": m.get("_account"),
                "좋아요": str(m["like_count"]) if m.get("like_count") is not None else None,
                "이미지": img_name,
                "메모": (f"@{m['_account']} 최근 게시물" + (f"(팔로워 {m['_followers']:,})" if m.get("_followers") else "")
                         if m.get("_account") else f"#{m['_tag']} 인기 게시물")
                        + f" · {m.get('media_type', '')} · {m.get('timestamp', '')[:10]}"
                        + (f" · 댓글 {m['comments_count']}" if m.get("comments_count") is not None else ""),
            })
        out[topic] = items
        report["topics"][topic] = len(items)

    (folder / "instagram.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    st["last_run"] = datetime.now().isoformat(timespec="seconds")
    st["last_batch"] = batch
    st["last_report"] = {k: v for k, v in report.items() if k != "import"}
    _save_state(st)
    if import_now:
        res = collect.import_inbox(batch)
        report["import"] = {"added": len(res["added"]), "seen_again": len(res["seen_again"]),
                            "links": res.get("links"), "note_id": res.get("note_id"), "moved_to": res.get("moved_to")}
    return report


def due(every_days: float) -> bool:
    """마지막으로 모은 지 every_days 일이 지났나."""
    last = load_state().get("last_run")
    if not last:
        return True
    try:
        return (time.time() - datetime.fromisoformat(last).timestamp()) >= every_days * 86400 - 600
    except ValueError:
        return True
