"""공개 금융 텔레그램 채널 → 근거 카드 (telegram.channels, v75 — 병철 텔레그램 요청 2026-12-10).

무엇을:
  1) 수집 — 텔레그램 로그인(Telethon 등) 없이 공개 채널의 웹 미리보기 https://t.me/s/<채널아이디> 를 읽는다.
     최근 24시간(월요일 72시간 — evidence.houses.window_hours) 안의 새 글만: 글 · 쓴 시각 · 글 주소(https://t.me/<채널>/<번호>) · 첨부 그림 주소.
     이미 처리한 (채널, 글 번호)는 표 tg_channel_posts 로 건너뛴다. 채널 하나가 실패해도 다음 채널은 계속 —
     실패는 health_log(소스 'telegram.channels', detail.channel) + retry_queue(같은 일이 대기 중이면 또 넣지 않음).
  2) 거르기 — 글을 4분류 [분석 / 사실 / 전달 / 홍보] 로 먼저 나눈다 (규칙, 돈 안 듦). [홍보](광고·리딩방·가입 권유·인사·잡담)는 버린다.
  3) 장표 판독 — 그림이 붙은 글은 그림을 받아 inbox/ib_reports/_telegram/<채널>/ 에 두고(신문 본문 그림용, 지우지 않음)
     ib_collect.read_document(IB inbox 와 같은 Gemini 멀티모달 판독기)로 수치·핵심 논리·표(chart_table)를 읽는다.
     통로 순서 TG_CHART_LANES (기본 'vertex,paid' — Vertex 먼저(ENABLE_VERTEX 스위치 · google_spend 하루 $6·전체 $270·2027-02-28) →
     유료 키(google_spend 'yt_paid' 매달 $10 상한)). 한 번 돌 때 최대 TG_CHART_MAX(기본 10)장 — 넘친 글은 다음 차례에.
  4) 카드 — source_type='telegram_channel'. 글 카드(주소 = 글 주소) + 장표 카드(주소 = 로컬 그림 경로, metrics.link = 글 주소, metrics.chart_table).

채널 목록: config/telegram_channels.json ("channels": [{"username", "name", "enabled"}]) + .env TELEGRAM_PUBLIC_CHANNELS(쉼표, 선택).
텔레그램 리모컨 /tg_add · /tg_remove · /tg_list 가 JSON 파일을 고친다 (.env 는 읽기만).
"""
from __future__ import annotations

import json
import os
import re
import threading
import urllib.request
from datetime import datetime, timedelta, timezone
from html import unescape
from pathlib import Path
from typing import Any, Callable, Optional

from app.core.db import ROOT_DIR
from app.modules.evidence import store as E

SRC = "telegram.channels"                      # health_log · retry_queue 소스 이름
SOURCE_TYPE = "telegram_channel"
CONFIG_PATH = ROOT_DIR / "config" / "telegram_channels.json"
IMG_SUB = "_telegram"                          # inbox/ib_reports/_telegram/<채널>/ (inbox 판독기는 '_' 폴더를 건너뜀)
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
KST = timezone(timedelta(hours=9))
TS = "%Y-%m-%d %H:%M:%S"

MAX_PAGES = 3                                  # 채널마다 미리보기 몇 쪽까지 거슬러 (한 쪽 ≈ 20글)
IMG_PER_POST = 3                               # 글 하나에서 읽을 그림 수
IMG_MAX_BYTES = 8 * 1024 * 1024
CATEGORIES = ("분석", "사실", "전달", "홍보")
CONF = {"분석": 0.5, "사실": 0.55, "전달": 0.4}
# 카드 metrics 가운데 '수치'가 아닌 꼬리표 (신문이 수치 칸에 넣지 않게)
META_KEYS = ("channel", "message_id", "link", "category", "image_path", "chart_table", "chart_title", "as_of", "origin", "views", "kind")
_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_]{3,31}$")


# ---------------------------------------------------------------- 채널 목록

def normalize(raw: str) -> Optional[str]:
    """'@name' · 'name' · 't.me/name' · 'https://t.me/s/name' · 'https://t.me/name/123' → 'name' (소문자 아님 — 표시용 그대로).
    비공개 초대 주소(joinchat · +코드)나 틀린 모양은 None."""
    s = (raw or "").strip().strip("<>").strip()
    m = re.match(r"^(?:https?://)?(?:www\.)?(?:t\.me|telegram\.me)/(.+)$", s, re.I)
    if m:
        parts = [p for p in m.group(1).split("?")[0].split("/") if p]
        if parts and parts[0].lower() == "s":
            parts = parts[1:]
        if not parts or parts[0].startswith("+") or parts[0].lower() in ("joinchat", "c", "addlist"):
            return None
        s = parts[0]
    s = s.lstrip("@")
    return s if _NAME.match(s) else None


def _read_config() -> dict:
    try:
        d = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_config(d: dict) -> None:
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = CONFIG_PATH.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, CONFIG_PATH)


def _env_channels() -> list[str]:
    return [n for n in (normalize(x) for x in re.split(r"[,\s]+", os.environ.get("TELEGRAM_PUBLIC_CHANNELS") or "")) if n]


def list_channels() -> list[dict]:
    """설정 파일 + .env TELEGRAM_PUBLIC_CHANNELS → [{username, name, enabled, from}] (같은 채널은 한 줄, 대소문자 무시)."""
    out: dict[str, dict] = {}
    for c in _read_config().get("channels") or []:
        if not isinstance(c, dict):
            continue
        n = normalize(str(c.get("username") or ""))
        if n and n.lower() not in out:
            out[n.lower()] = {"username": n, "name": str(c.get("name") or "")[:80], "enabled": bool(c.get("enabled", True)),
                              "from": "config", "added_at": c.get("added_at")}
    for n in _env_channels():
        out.setdefault(n.lower(), {"username": n, "name": "", "enabled": True, "from": "env", "added_at": None})
    return list(out.values())


def channels() -> list[str]:
    return [c["username"] for c in list_channels() if c["enabled"]]


def add_channel(raw: str, name: str = "") -> dict:
    """채널을 설정 파일에 넣는다 (이미 있으면 켜기만). → {ok, username, created | error}"""
    n = normalize(raw)
    if not n:
        return {"ok": False, "error": "채널 아이디를 알아볼 수 없습니다 (예: /tg_add @채널아이디 또는 t.me/채널아이디 — 비공개 초대 링크는 안 됨)"}
    d = _read_config()
    d.setdefault("_설명", "v75 공개 금융 텔레그램 채널 수집 목록 (t.me/s/<username> 웹 미리보기). 텔레그램 /tg_add · /tg_remove · /tg_list 로 고침. enabled=false 면 쉼.")
    lst = [c for c in d.get("channels") or [] if isinstance(c, dict)]
    for c in lst:
        if str(c.get("username") or "").lower() == n.lower():
            was = c.get("enabled", True)
            c["enabled"] = True
            d["channels"] = lst
            _write_config(d)
            return {"ok": True, "username": c["username"], "created": False, "re_enabled": not was}
    lst.append({"username": n, "name": (name or "")[:80], "enabled": True, "added_at": datetime.now().strftime(TS)})
    d["channels"] = lst
    _write_config(d)
    return {"ok": True, "username": n, "created": True}


def remove_channel(raw: str) -> dict:
    """설정 파일에서 채널 줄을 뺀다 (이미 모은 카드·기록은 그대로). .env 에만 있는 채널은 여기서 못 뺌."""
    n = normalize(raw)
    if not n:
        return {"ok": False, "error": "채널 아이디를 알아볼 수 없습니다 (예: /tg_remove 채널아이디)"}
    d = _read_config()
    lst = [c for c in d.get("channels") or [] if isinstance(c, dict)]
    keep = [c for c in lst if str(c.get("username") or "").lower() != n.lower()]
    if len(keep) == len(lst):
        if n.lower() in {x.lower() for x in _env_channels()}:
            return {"ok": False, "username": n, "error": ".env TELEGRAM_PUBLIC_CHANNELS 에 있는 채널이라 여기서는 못 뺍니다 (.env 에서 직접 지워 주세요)"}
        return {"ok": False, "username": n, "error": "등록된 채널이 아닙니다 (/tg_list 로 확인)"}
    d["channels"] = keep
    _write_config(d)
    return {"ok": True, "username": n}


# ---------------------------------------------------------------- 받기 · 읽기

def _fetch(url: str, timeout: float = 25) -> bytes:
    """주소 하나 받기 (테스트가 바꿔 끼운다)."""
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "ko,en;q=0.8"})
    with urllib.request.urlopen(req, timeout=timeout) as r:   # noqa: S310 — 고정된 t.me / 텔레그램 CDN 주소
        return r.read(IMG_MAX_BYTES + 1)


def _clock() -> datetime:
    """지금 시각 (한국 시각, 테스트가 바꿔 끼운다)."""
    return datetime.now()


def preview_url(username: str, before: Optional[int] = None) -> str:
    return f"https://t.me/s/{username}" + (f"?before={int(before)}" if before else "")


def _text(html: str) -> str:
    s = re.sub(r"<br\s*/?>", "\n", html or "", flags=re.I)
    s = re.sub(r"<[^>]+>", "", s)
    s = unescape(s)
    s = re.sub(r"[ \t ]+", " ", s)
    return re.sub(r"\n\s*\n+", "\n", s).strip()


def _kst(iso: str) -> Optional[str]:
    try:
        dt = datetime.fromisoformat(iso.strip().replace("Z", "+00:00"))
    except (ValueError, AttributeError):
        return None
    if dt.tzinfo is not None:
        dt = dt.astimezone(KST).replace(tzinfo=None)
    return dt.strftime(TS)


def parse_page(html: str, username: str) -> dict:
    """t.me/s/<채널> 한 쪽 → {title, posts:[{channel, message_id, text, published, link, images, forwarded, views}]} (오래된 글부터)."""
    title = ""
    m = re.search(r'<meta[^>]+property="og:title"[^>]*content="([^"]*)"', html or "", re.I)
    if m:
        title = unescape(m.group(1)).strip()[:80]
    starts = [(mm.start(), mm.group(1), int(mm.group(2))) for mm in re.finditer(r'data-post="([^"/]+)/(\d+)"', html or "")]
    posts = []
    for i, (pos, ch, mid) in enumerate(starts):
        seg = html[pos:starts[i + 1][0] if i + 1 < len(starts) else len(html)]
        tm = re.search(r'<div class="tgme_widget_message_text[^"]*"[^>]*>(.*?)</div>', seg, re.S)
        text = _text(tm.group(1)) if tm else ""
        dm = re.search(r'<time[^>]*datetime="([^"]+)"', seg)
        imgs = re.findall(r'tgme_widget_message_photo_wrap[^"]*"[^>]*?background-image:url\([\'"]?([^\'")]+)', seg)
        vm = re.search(r'class="tgme_widget_message_views">([^<]+)<', seg)
        posts.append({"channel": ch, "message_id": mid, "text": text, "published": _kst(dm.group(1)) if dm else None,
                      "link": f"https://t.me/{ch}/{mid}", "images": list(dict.fromkeys(unescape(u) for u in imgs))[:IMG_PER_POST],
                      "forwarded": "tgme_widget_message_forwarded_from" in seg, "views": vm.group(1).strip() if vm else None})
    return {"title": title, "posts": sorted(posts, key=lambda p: p["message_id"])}


def window_cutoff(now: Optional[datetime] = None) -> str:
    """이보다 먼저 쓴 글은 건너뜀 — 최근 24시간 (월요일 72시간)."""
    from app.modules.evidence.houses import window_hours
    now = now or _clock()
    return (now - timedelta(hours=window_hours(now))).strftime(TS)


def fetch_recent(username: str, cutoff: str) -> dict:
    """창 안의 글을 모은다 — 첫 쪽의 가장 오래된 글이 아직 창 안이면 ?before= 로 MAX_PAGES 쪽까지."""
    title, got, before = "", {}, None
    for _ in range(MAX_PAGES):
        page = parse_page(_fetch(preview_url(username, before)).decode("utf-8", "replace"), username)
        title = title or page["title"]
        ps = page["posts"]
        if not ps:
            break
        for p in ps:
            got[p["message_id"]] = p
        oldest = ps[0]
        if not oldest.get("published") or oldest["published"] < cutoff or (before and oldest["message_id"] >= before):
            break
        before = oldest["message_id"]
    posts = [p for p in sorted(got.values(), key=lambda p: p["message_id"]) if p.get("published") and p["published"] >= cutoff]
    return {"title": title, "posts": posts}


# ---------------------------------------------------------------- 4분류 사전 거르기 [분석 / 사실 / 전달 / 홍보]

_PROMO = re.compile(r"(#?광고|(?-i:\bAD\b)|협찬|제휴|이벤트|리딩방|무료\s*리딩|무료방|유료방|vip\s*방|가입\s*(하기|문의|링크|코드)|추천인|추천\s*코드|"
                    r"오픈\s*채팅|오픈톡|카톡\s*문의|문의\s*(주세요|하세요|는)|구독\s*(하세요|해\s*주세요|부탁)|할인\s*(코드|쿠폰)|쿠폰|수익\s*인증|"
                    r"선착순|무료\s*체험|레퍼럴|referral|promo\s*code|sponsored|giveaway|airdrop|join\s+(our|my)\s+(channel|group)|"
                    r"dm\s+(me|for)|subscribe\s+(now|to)|sign\s*up)", re.I)
_CHAT = re.compile(r"^(좋은\s*(아침|하루|밤|주말)|굿모닝|굿밤|안녕하세요|감사합니다|고맙습니다|오늘도\s*(화이팅|파이팅)|수고\s*하셨|ㅋ+|ㅎ+|^\W+$|"
                   r"good\s*morning|gm\b|thanks?)", re.I)
_ANALYSIS = re.compile(r"(전망|때문|따라서|그래서|의미|시사|판단|분석|예상|가능성|우려|기대|논리|해석|요인|영향|배경|관점|리스크|밸류에이션|"
                       r"→|=>|because|expect|implies|outlook|suggests|therefore|risk|valuation|driven by|we think|in our view)", re.I)
_FACT = re.compile(r"(발표|기록|체결|실적|속보|공시|집계|잠정|확정|상승|하락|마감|종가|cpi|pce|gdp|fomc|금리|yoy|qoq|mom|"
                   r"reported|announced|rose|fell|closed|beat|miss|guidance)", re.I)
_NUM = re.compile(r"[-+]?\d[\d,.]*\s*(%|bp|배|조|억|만|달러|원|\$|x\b)|\$\s?\d")


def classify(text: str, has_image: bool = False, forwarded: bool = False) -> tuple[str, str]:
    """글 → (분류, 까닭). 홍보 = 광고·리딩방·가입 권유·인사·잡담 (버림). 규칙만 — 돈 안 듦."""
    t = (text or "").strip()
    flat = re.sub(r"\s+", " ", t)
    if _PROMO.search(flat):
        return "홍보", "광고·가입 권유 말"
    if not flat and not has_image:
        return "홍보", "빈 글"
    cues = len(_ANALYSIS.findall(flat))
    if flat and len(flat) < 40 and not has_image and (_CHAT.search(flat) or not (cues or _NUM.search(flat) or _FACT.search(flat))):
        return "홍보", "짧은 잡담·인사"
    nums = len(_NUM.findall(flat))
    if cues >= 2 or (cues >= 1 and len(flat) >= 200):
        return "분석", f"해석 말 {cues}개"
    links = len(re.findall(r"https?://", flat))
    if forwarded or (links and len(re.sub(r"https?://\S+", "", flat)) < 120):
        return "전달", "다른 곳 글을 옮김" if forwarded else "주소 + 짧은 말"
    if nums or _FACT.search(flat) or has_image:
        return "사실", f"수치 {nums}개" if nums else ("장표 그림" if has_image and not flat else "사실 말")
    return "전달", "그 밖의 글"


# ---------------------------------------------------------------- 표 · 상태

SCHEMA = """
CREATE TABLE IF NOT EXISTS tg_channel_posts (
    channel      TEXT NOT NULL,                 -- 소문자 채널 아이디
    message_id   INTEGER NOT NULL,
    published_at TEXT,
    link         TEXT,
    category     TEXT,                          -- 분석 · 사실 · 전달 · 홍보
    status       TEXT NOT NULL,                 -- carded · discarded · failed
    cards        INTEGER NOT NULL DEFAULT 0,
    images       TEXT NOT NULL DEFAULT '[]',    -- 받은 그림 로컬 경로 JSON
    reason       TEXT,
    collected_at TEXT NOT NULL,
    PRIMARY KEY (channel, message_id)
);
CREATE INDEX IF NOT EXISTS tg_channel_posts_at ON tg_channel_posts(collected_at, channel);
"""
_READY: set[str] = set()


def _conn():
    from app.core import db
    c = E._conn()
    if str(db.DB_PATH) not in _READY:
        c.executescript(SCHEMA)
        _READY.add(str(db.DB_PATH))
    return c


def _row(channel: str, mid: int) -> Optional[dict]:
    c = _conn()
    try:
        r = c.execute("SELECT * FROM tg_channel_posts WHERE channel = ? AND message_id = ?", (channel.lower(), int(mid))).fetchone()
        return dict(r) if r else None
    finally:
        c.close()


def _save(post: dict, status: str, category: str, cards: int = 0, images: Optional[list] = None, reason: str = "") -> None:
    c = _conn()
    try:
        with c:
            c.execute("INSERT INTO tg_channel_posts (channel, message_id, published_at, link, category, status, cards, images, reason, collected_at) "
                      "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(channel, message_id) DO UPDATE SET status = excluded.status, "
                      "category = excluded.category, cards = tg_channel_posts.cards + excluded.cards, images = excluded.images, "
                      "reason = excluded.reason, collected_at = excluded.collected_at",
                      (post["channel"].lower(), int(post["message_id"]), post.get("published"), post.get("link"), category, status,
                       int(cards), json.dumps(images or [], ensure_ascii=False), (reason or "")[:300], E._now()))
    finally:
        c.close()


def _pending(job: dict) -> bool:
    c = E._conn()
    try:
        return c.execute("SELECT 1 FROM retry_queue WHERE source = ? AND job = ? AND status = 'pending'", (SRC, E._dumps(job))).fetchone() is not None
    finally:
        c.close()


def _fail(job: dict, e: BaseException, channel: str, run_id: Optional[str]) -> str:
    msg = f"{type(e).__name__}: {str(e)[:300]}"
    E.log_health(SRC, "error", f"@{channel}: {msg}", {"channel": channel.lower(), "kind": job.get("kind")}, run_id=run_id)
    try:
        if not _pending(job):
            E.enqueue_retry(SRC, job, error=msg, next_at=datetime.now() + timedelta(seconds=E.BACKOFF_BASE_SEC))
    except Exception:   # noqa: BLE001 — 줄에 못 넣어도 다음 정기 수집이 다시 함
        pass
    return msg


# ---------------------------------------------------------------- 장표 판독

CHART_PROMPT = """첨부는 금융 텔레그램 채널 글에 붙은 그림입니다. 그림에 실제로 있는 것만 읽으세요 — 지어내지 말 것.
JSON 하나로만 답하세요:
{"is_chart": 그래프·표·수치 장표면 true (사람 사진·광고·밈·로고면 false),
 "title": 장표 제목(없으면 ""), "as_of": 기준일 "YYYY-MM-DD" 또는 "", "origin": 원자료 출처(그림에 적힌 곳, 없으면 ""),
 "claim": 이 장표가 보여 주는 핵심 변화·논리를 한국어 한 문장으로,
 "tickers": [미국·한국 티커, 없으면 []], "stance": "bull|bear|neutral|mixed", "confidence": 0~1 (숫자가 분명할수록 높게),
 "metrics": {핵심 수치 이름: 값과 단위} (최대 8개, 없으면 {}),
 "chart_table": {"columns": [열 이름 …], "rows": [[값 …] …]} (그림 속 표·막대·선의 수치를 표로, 최대 12줄, 못 읽으면 {}),
 "excerpt": 그림 속 중요한 글자 그대로(200자 이내)}"""


def _lanes() -> list[str]:
    raw = os.environ.get("TG_CHART_LANES") or "vertex,paid"
    return [x.strip().lower() for x in raw.split(",") if x.strip().lower() in ("free", "vertex", "paid")]


def _chart_budget() -> int:
    if (os.environ.get("TG_CHART_READ") or "1").strip().lower() in ("0", "false", "off", "no"):
        return 0
    try:
        return max(0, int(os.environ.get("TG_CHART_MAX") or 10))
    except ValueError:
        return 10


def _img_dir(channel: str) -> Path:
    from app.modules.evidence import ib_collect
    return Path(ib_collect.INBOX_DIR) / IMG_SUB / channel.lower()


def _ext(data: bytes) -> Optional[tuple[str, str]]:
    if data[:3] == b"\xff\xd8\xff":
        return ".jpg", "image/jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return ".png", "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp", "image/webp"
    return None


def save_image(post: dict, n: int, url: str) -> tuple[bytes, str, str]:
    """그림 하나 받아 inbox/ib_reports/_telegram/<채널>/<번호>_<n>.확장자 로 (이미 있으면 그 파일). → (내용, mime, 상대 경로)."""
    folder = _img_dir(post["channel"])
    for ext, mime in ((".jpg", "image/jpeg"), (".png", "image/png"), (".webp", "image/webp")):
        p = folder / f"{post['message_id']}_{n}{ext}"
        if p.is_file():
            return p.read_bytes(), mime, f"inbox/ib_reports/{IMG_SUB}/{post['channel'].lower()}/{p.name}"
    if not url.startswith("https://"):
        raise ValueError("그림 주소가 https 가 아님")
    data = _fetch(url)
    if len(data) > IMG_MAX_BYTES:
        raise ValueError("그림이 8MB 넘음")
    kind = _ext(data)
    if not kind:
        raise ValueError("그림 형식을 모름")
    folder.mkdir(parents=True, exist_ok=True)
    p = folder / f"{post['message_id']}_{n}{kind[0]}"
    p.write_bytes(data)
    return data, kind[1], f"inbox/ib_reports/{IMG_SUB}/{post['channel'].lower()}/{p.name}"


def read_chart(data: bytes, mime: str, post: dict) -> tuple[dict, str]:
    """Gemini 멀티모달 판독 (ib_collect.read_document 그대로 — 돈 드는 통로는 그 안에서 스위치·google_spend 를 거침)."""
    from app.modules.evidence import ib_collect
    prompt = CHART_PROMPT + ("\n\n참고 — 이 그림이 붙은 글 본문(그림과 다르면 그림을 따름):\n" + post["text"][:1200] if post.get("text") else "")
    body, lane = ib_collect.read_document(data, mime, f"{post['channel']}_{post['message_id']}", prompt=prompt,
                                          what=f"텔레그램 장표 @{post['channel']}/{post['message_id']}", lanes=_lanes())
    return body, lane


def _clean_table(t: Any) -> dict:
    if not isinstance(t, dict):
        return {}
    cols = [str(c)[:40] for c in (t.get("columns") or []) if c is not None][:10]
    rows = [[str(v)[:40] for v in r][:10] for r in (t.get("rows") or []) if isinstance(r, list)][:12]
    return {"columns": cols, "rows": rows} if cols and rows else {}


# ---------------------------------------------------------------- 글 하나 → 카드

def _claim(text: str) -> str:
    lines = [ln.strip() for ln in (text or "").split("\n") if len(ln.strip()) >= 8 and not re.fullmatch(r"https?://\S+", ln.strip())]
    first = lines[0] if lines else (text or "").strip()
    if len(first) < 60 and len(lines) > 1:   # 머리 한 줄이 짧으면 다음 줄까지
        first = f"{first} — {lines[1]}"
    return first[:380]


def _names() -> dict:
    try:
        from app.modules.evidence import ib_collect
        return ib_collect.config().get("company_tickers") or {}
    except Exception:   # noqa: BLE001
        return {}


def process_post(post: dict, title: str = "", budget: Optional[list] = None, run_id: Optional[str] = None) -> dict:
    """글 하나 → 카드. 예외는 그림 판독이 실패했을 때만 밖으로 (부른 쪽이 retry_queue 에). budget = [남은 판독 장수] (같이 줄어듦)."""
    from app.modules.evidence import ib_collect
    ch = post["channel"]
    src_name = f"텔레그램 @{ch}" + (f" ({title})" if title and title.lower() != ch.lower() else "")
    cat, why = classify(post.get("text") or "", bool(post.get("images")), bool(post.get("forwarded")))
    if cat == "홍보":
        _save(post, "discarded", cat, reason=why)
        return {"status": "discarded", "category": cat, "reason": why}
    text = post.get("text") or ""
    made = 0
    base = {"channel": ch.lower(), "message_id": post["message_id"], "link": post["link"], "category": cat}
    if post.get("views"):
        base["views"] = post["views"]
    if text.strip():
        got = E.add_card(_claim(text), SOURCE_TYPE, tickers=ib_collect.find_tickers(text, _names()), source_name=src_name,
                         published_at=post.get("published"), metrics={**base, "kind": "text"}, stance=ib_collect._stance(text),
                         source_url_or_path=post["link"], confidence=CONF.get(cat, 0.4), raw_excerpt=text[:500],
                         dedup_key=E.make_dedup_key(SOURCE_TYPE, ch.lower(), post["link"], "text"))
        made += int(got["created"])
    paths, errors, deferred, charts = [], [], 0, 0
    for n, url in enumerate(post.get("images") or [], 1):
        if budget is not None and budget[0] <= 0:
            deferred += 1
            continue
        try:
            data, mime, rel = save_image(post, n, url)
            paths.append(rel)
            if budget is not None:
                budget[0] -= 1
            body, lane = read_chart(data, mime, post)
            if not body.get("is_chart") or not str(body.get("claim") or "").strip():
                continue
            met = {str(k)[:40]: v for k, v in (body.get("metrics") or {}).items()} if isinstance(body.get("metrics"), dict) else {}
            met = {k: v for k, v in list(met.items())[:8] if k not in META_KEYS}
            table = _clean_table(body.get("chart_table"))
            st = str(body.get("stance") or "").lower()
            try:
                conf = float(body.get("confidence"))
            except (TypeError, ValueError):
                conf = 0.5
            got = E.add_card(str(body["claim"])[:400], SOURCE_TYPE,
                             tickers=body.get("tickers") if isinstance(body.get("tickers"), list) else ib_collect.find_tickers(text, _names()),
                             source_name=src_name, published_at=post.get("published"),
                             metrics={**met, **base, "kind": "chart", "image_path": rel, "chart_table": table,
                                      "chart_title": str(body.get("title") or "")[:120], "as_of": str(body.get("as_of") or "")[:10],
                                      "origin": str(body.get("origin") or "")[:80], "lane": lane},
                             stance=st if st in E.STANCES else ib_collect._stance(str(body["claim"])), source_url_or_path=rel,
                             confidence=conf, raw_excerpt=str(body.get("excerpt") or "")[:500] or None,
                             dedup_key=E.make_dedup_key(SOURCE_TYPE, ch.lower(), f"{post['link']}#img{n}", "chart"))
            made += int(got["created"])
            charts += 1
        except Exception as e:   # noqa: BLE001 — 그림 하나가 망가져도 다른 그림·글 카드는 남김
            errors.append(f"그림 {n}: {type(e).__name__}: {str(e)[:200]}")
    if deferred and not errors:
        # 이번 판독 한도를 다 써서 못 읽은 그림 — 표에 적지 않아 다음 차례(창 안이면)에 다시 봄 (글 카드는 이미 있어 중복 없음)
        return {"status": "deferred", "category": cat, "made": made, "deferred": deferred}
    if errors:
        _save(post, "failed", cat, made, paths, "; ".join(errors))
        raise RuntimeError("; ".join(errors)[:400])
    _save(post, "carded" if made or charts or text.strip() else "discarded", cat, made, paths,
          why if made or text.strip() else "장표가 아닌 그림뿐")
    return {"status": "carded", "category": cat, "made": made, "charts": charts}


def collect_channel(username: str, budget: Optional[list] = None, run_id: Optional[str] = None, now: Optional[datetime] = None) -> dict:
    """채널 하나 — 채널 받기 실패는 밖으로 던지고(run 이 격리), 글 하나의 실패는 여기서 retry_queue 에."""
    cut = window_cutoff(now)
    page = fetch_recent(username, cut)
    seen = new = made = discard = failed = deferred = 0
    cats: dict[str, int] = {}
    for p in page["posts"]:
        r = _row(p["channel"], p["message_id"])
        if r and r["status"] in ("carded", "discarded", "failed"):
            seen += 1
            continue
        new += 1
        try:
            res = process_post(p, page["title"], budget, run_id)
        except Exception as e:   # noqa: BLE001
            failed += 1
            _fail({"kind": "post", "post": {k: p.get(k) for k in ("channel", "message_id", "text", "published", "link", "images", "forwarded")},
                   "title": page["title"]}, e, username, run_id)
            continue
        cats[res["category"]] = cats.get(res["category"], 0) + 1
        made += int(res.get("made") or 0)
        discard += int(res["status"] == "discarded")
        deferred += int(res["status"] == "deferred")
    out = {"channel": username, "title": page["title"], "posts": len(page["posts"]), "new": new, "seen": seen, "made": made,
           "discarded": discard, "failed": failed, "deferred": deferred, "categories": cats}
    E.log_health(SRC, "info" if page["posts"] else "discard",
                 f"@{username}: 새 글 {new} → 카드 {made} · 홍보 버림 {discard}" + (f" · 판독 미룸 {deferred}" if deferred else "")
                 + (f" · 실패 {failed}" if failed else "") if page["posts"] else f"@{username}: 창 안의 새 글 없음",
                 {"channel": username.lower(), "new": new, "made": made, "discarded": discard, "failed": failed, "categories": cats}, run_id=run_id)
    return out


# ---------------------------------------------------------------- 다시 돌리기 · 전체

def run_retries(now: Optional[datetime] = None, limit: Optional[int] = None, budget: Optional[list] = None) -> dict:
    done = failed = 0
    for r in E.due_retries(now=now, source=SRC, limit=50 if limit is None else max(1, limit)):
        job = r["job"] if isinstance(r["job"], dict) else {}
        try:
            if job.get("kind") == "channel":
                if (job.get("channel") or "").lower() not in {c.lower() for c in channels()}:
                    raise ValueError("목록에서 빠진 채널")
                collect_channel(job["channel"], budget, f"retry{r['id']}", now)
            elif job.get("kind") == "post" and isinstance(job.get("post"), dict):
                process_post(job["post"], job.get("title") or "", budget, f"retry{r['id']}")
            E.mark_retry(r["id"], True)
            done += 1
        except Exception as e:   # noqa: BLE001
            E.mark_retry(r["id"], False, error=f"{type(e).__name__}: {str(e)[:300]}")
            failed += 1
    return {"done": done, "failed": failed}


_LOCK = threading.Lock()
state: dict = {"running": False, "last": None, "last_at": None}


def run(names: Optional[list[str]] = None, run_id: Optional[str] = None, now: Optional[datetime] = None) -> dict:
    """다시 돌릴 일 → 채널마다 (하나가 실패해도 다음 채널). 다른 수집이 돌고 있으면 {'busy': True}."""
    if not _LOCK.acquire(blocking=False):
        return {"busy": True}
    state["running"] = True
    run_id = run_id or datetime.now().strftime("%Y%m%d%H%M%S")
    out: dict = {"run_id": run_id, "ok": [], "errors": []}
    budget = [_chart_budget()]
    try:
        try:
            out["retries"] = run_retries(now=now, budget=budget)
        except Exception as e:   # noqa: BLE001
            E.log_health(SRC, "error", f"다시 돌리기 실패: {type(e).__name__}: {str(e)[:200]}", run_id=run_id)
            out["retries"] = {"error": str(e)[:200]}
        for ch in (names if names is not None else channels()):
            try:
                out["ok"].append(collect_channel(ch, budget, run_id, now))
            except Exception as e:   # noqa: BLE001 — 채널 하나가 막혀도 다음 채널은 계속
                out["errors"].append({"channel": ch, "error": _fail({"kind": "channel", "channel": ch}, e, ch, run_id)})
        out["charts_left"] = budget[0]
        state.update(last=out, last_at=E._now())
        return out
    finally:
        state["running"] = False
        _LOCK.release()


# ---------------------------------------------------------------- 집계 (/health)

def stats(hours: int = 24, now: Optional[datetime] = None) -> dict:
    """채널별 최근 hours 시간 — posts(처리한 새 글) · cards(만든 카드) · discarded(홍보 버림) · failed(health_log 실패)."""
    now = now or datetime.now()
    since = (now - timedelta(hours=hours)).strftime(TS)
    per: dict[str, dict] = {c["username"].lower(): {"username": c["username"], "enabled": c["enabled"], "posts": 0, "cards": 0,
                                                    "discarded": 0, "failed": 0} for c in list_channels()}

    def slot(ch: str) -> dict:
        return per.setdefault(ch.lower(), {"username": ch, "enabled": False, "posts": 0, "cards": 0, "discarded": 0, "failed": 0})
    c = _conn()
    try:
        for r in c.execute("SELECT channel, status, COUNT(*) n, SUM(cards) k FROM tg_channel_posts WHERE collected_at >= ? GROUP BY channel, status",
                           (since,)):
            s = slot(r["channel"])
            s["posts"] += r["n"]
            s["cards"] += int(r["k"] or 0)
            if r["status"] == "discarded":
                s["discarded"] += r["n"]
        for r in c.execute("SELECT detail FROM health_log WHERE source = ? AND level = 'error' AND at >= ?", (SRC, since)):
            try:
                ch = (json.loads(r["detail"] or "{}") or {}).get("channel")
            except ValueError:
                ch = None
            if ch:
                slot(ch)["failed"] += 1
    finally:
        c.close()
    rows = sorted(per.values(), key=lambda x: x["username"].lower())
    return {"hours": hours, "channels": rows, "total": {k: sum(x[k] for x in rows) for k in ("posts", "cards", "discarded", "failed")}}


def health_lines(hours: int = 24) -> list[str]:
    s = stats(hours)
    if not s["channels"]:
        return ["📡 telegram.channels: 등록된 채널 없음 (/tg_add @채널아이디)"]
    t = s["total"]
    out = [("⚠ " if t["failed"] else "📡 ") + f"telegram.channels (최근 {hours}시간) 수집 {t['posts']} · 카드 {t['cards']} · 홍보 버림 {t['discarded']} · 실패 {t['failed']}"]
    for x in s["channels"]:
        mark = "⚠" if x["failed"] else ("·" if x["enabled"] else "⏸")
        out.append(f"   {mark} @{x['username']}: 수집 {x['posts']} · 카드 {x['cards']} · 버림 {x['discarded']} · 실패 {x['failed']}")
    return out


def list_text() -> str:
    cs = list_channels()
    if not cs:
        return "📡 등록된 텔레그램 수집 채널이 없습니다. /tg_add @채널아이디 (또는 t.me/채널아이디) 로 넣어 주세요."
    lines = [f"📡 텔레그램 수집 채널 {len(cs)}개 (최근 24시간 · 월요일 72시간 새 글을 6시간마다·신문 전에 모음)"]
    for c in cs:
        lines.append(f"{'✓' if c['enabled'] else '⏸'} @{c['username']}" + (f" — {c['name']}" if c.get("name") else "")
                     + (" (.env)" if c["from"] == "env" else "") + f"  https://t.me/s/{c['username']}")
    return "\n".join(lines)
