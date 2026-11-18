"""유튜브 채널 구독 (v29.1, 병철 요청 2026-10-12 '자동으로 내가 지정한 채널의 영상을 읽고 정리').
v29.3 (병철 '채널의 특정 재생목록만 읽고 정리하거나, 생방송 풀버전을 정리할 수 있게 더 구체적으로'): 구독 = 채널 하나의 '갈래'.

개념
  - 유튜브는 채널마다 공개 RSS 피드를 줍니다: https://www.youtube.com/feeds/videos.xml?channel_id=UC… (키 없음, 최근 영상 15개, 올린 시각·제목).
    다만 2025-12부터 몇 시간씩 404 가 잦아서, 채널의 탭 페이지(동영상 /videos · 라이브 /streams · 재생목록 /playlist?list=)도 읽습니다.
    탭 페이지는 영상마다 'lockupViewModel' 덩어리(영상 번호 · 제목 · 길이 배지)로 되어 있습니다 — 2026-10-12 실제 페이지로 확인.
  - 갈래(source): videos = 올린 동영상(쇼츠·생방송 다시보기 빼고) / streams = 생방송 다시보기(풀버전) / all = 둘 다(+RSS) /
    playlist = 고른 재생목록 하나. 같은 채널을 여러 갈래로 구독할 수 있고(예: 알상무 '포인트 R' 재생목록은 사유의 흐름으로, 나머지는 시황으로),
    재생목록 갈래가 있으면 그 재생목록 영상은 같은 채널의 다른 갈래에서 겹쳐 넣지 않습니다.
  - 지금 방송 중이거나 예정인 생방송(길이 배지가 없음)은 끝날 때까지 '본 것'으로 적지 않고 기다립니다 — Gemini 는 끝난 영상만 볼 수 있음.
    풀버전은 길어서(2~3시간) 1시간씩 나눠 보고 합칩니다(store.summarize). 무료 하루 8시간이라 max_min(분)으로 너무 긴 것은 건너뛸 수 있음.
  - 아껴 쓰기: 처음 구독할 때 지금 있는 영상은 '구독 전'으로 건너뛰고(원하면 최근 몇 편만) · 한 번 확인에 갈래마다 최대 per_check 편 ·
    하루 채널 영상 합계 DAILY_MAX 편 · 쇼츠 빼기 · 제목 거르기 말 · 최대 길이.
  - 분야: 기본 '자동'(영상을 보고 분야마다 관련도 → 분야 렌즈, lenses.py). 분야를 고르면 그 분야 렌즈는 늘 만듦(+ 자동으로 닿는 분야).
저장: yt_channels(갈래) · yt_channel_videos(갈래가 본 영상마다 넣음/건너뜀 + 이유). 넣은 영상은 yt_notes.channel_ref = 갈래 번호.
"""
from __future__ import annotations

import json
import os
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta
from typing import Optional

from app.modules.youtube import store

CHECK_EVERY_H = float(os.environ.get("ORCHESTRA_YT_CHANNEL_HOURS") or 3)
DAILY_MAX = int(os.environ.get("ORCHESTRA_YT_DAILY_MAX") or 12)
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) orchestra/1.0", "Accept-Language": "ko-KR,ko;q=0.9,en;q=0.8",
      "Cookie": "CONSENT=YES+1; SOCS=CAI"}
NS = {"a": "http://www.w3.org/2005/Atom", "yt": "http://www.youtube.com/xml/schemas/2015", "media": "http://search.yahoo.com/mrss/"}
_UC = re.compile(r"^UC[A-Za-z0-9_-]{22}$")
SOURCES = {"videos": "올린 동영상", "streams": "생방송 다시보기(풀버전)", "all": "동영상 + 생방송", "playlist": "재생목록"}
AREA_CHOICES = [store.AUTO] + store.AREAS

SCHEMA = """
CREATE TABLE IF NOT EXISTS yt_channels (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    channel_id  TEXT NOT NULL,                 -- UC…
    title       TEXT, handle TEXT, url TEXT,
    source      TEXT NOT NULL DEFAULT 'videos', -- videos · streams · all · playlist
    playlist_id TEXT NOT NULL DEFAULT '',
    playlist_title TEXT,
    area        TEXT NOT NULL DEFAULT '자동',   -- 자동 또는 늘 볼 분야
    note        TEXT,                          -- 관심사 (영상마다 메모로 넘어감)
    keywords    TEXT,                          -- 제목 거르기 말 (쉼표) — 비면 모두
    skip_shorts INTEGER NOT NULL DEFAULT 1,
    max_min     INTEGER NOT NULL DEFAULT 0,    -- 이보다 긴 영상은 건너뜀 (0 = 제한 없음, 길이를 알 때만)
    per_check   INTEGER NOT NULL DEFAULT 2,
    enabled     INTEGER NOT NULL DEFAULT 1,
    last_check  TEXT, last_error TEXT, last_new INTEGER,
    primed      INTEGER NOT NULL DEFAULT 1,    -- 0 = 구독할 때 영상 목록을 못 읽음 → 처음 읽을 때 '구독 전' 기준을 잡음
    backfill    INTEGER NOT NULL DEFAULT 0,
    via         TEXT,                          -- 마지막으로 읽은 곳: rss · page
    created_at  TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    UNIQUE (channel_id, source, playlist_id)
);
CREATE TABLE IF NOT EXISTS yt_channel_videos (
    channel_ref INTEGER NOT NULL,
    video_id    TEXT NOT NULL,
    title       TEXT, published TEXT,
    state       TEXT NOT NULL,                 -- 넣음 · 건너뜀
    reason      TEXT,
    note_id     INTEGER,
    seen_at     TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    PRIMARY KEY (channel_ref, video_id)
);
"""

_MIG = False


def _conn():
    global _MIG
    c = store._conn()
    if not _MIG:
        _migrate(c)
        _MIG = True
    c.executescript(SCHEMA)
    return c


def _migrate(c) -> None:
    """v29.1~29.2 의 yt_channels(channel_id UNIQUE — 한 채널에 구독 하나)를 갈래 모양으로 다시 만듦 (id 그대로 → yt_channel_videos·yt_notes 연결 유지)."""
    row = c.execute("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'yt_channels'").fetchone()
    if not row:
        return
    cols = {r[1] for r in c.execute("PRAGMA table_info(yt_channels)")}
    if "source" in cols:
        return
    old = [x for x in ("id", "channel_id", "title", "handle", "url", "area", "note", "keywords", "skip_shorts", "per_check", "enabled", "last_check",
                       "last_error", "last_new", "primed", "backfill", "via", "created_at") if x in cols]
    c.execute("ALTER TABLE yt_channels RENAME TO yt_channels_v291")
    c.executescript(SCHEMA)
    c.execute(f"INSERT INTO yt_channels ({', '.join(old)}) SELECT {', '.join(old)} FROM yt_channels_v291")
    c.execute("DROP TABLE yt_channels_v291")
    c.commit()


def _q(sql, params=()):
    c = _conn()
    try:
        return [dict(r) for r in c.execute(sql, params).fetchall()]
    finally:
        c.close()


def _x(sql, params=()):
    c = _conn()
    try:
        with c:
            return c.execute(sql, params).lastrowid
    finally:
        c.close()


class _Down(store.YtError):
    """유튜브가 잠시 응답하지 않음(피드 404·5xx·연결 오류) — 채널이 없다는 뜻이 아님."""


def _get(url: str, timeout: float = 20, missing: str = "없는 채널(또는 주소)입니다") -> str:
    import httpx
    try:
        r = httpx.get(url, headers=UA, timeout=timeout, follow_redirects=True)
    except httpx.HTTPError as e:
        raise _Down(f"유튜브에 연결하지 못함: {e}") from None
    if r.status_code == 404:
        raise store.YtError(missing) if missing else _Down("유튜브가 404 를 돌려줌")
    if r.status_code >= 500 or r.status_code == 429:
        raise _Down(f"유튜브 {r.status_code}")
    if r.status_code >= 400:
        raise store.YtError(f"유튜브 {r.status_code}")
    return r.text


# ---------------------------------------------------------------- 채널 번호 · 재생목록 번호 찾기

_LIST = re.compile(r"[?&]list=([A-Za-z0-9_-]{10,})")


def playlist_of(text: str) -> Optional[str]:
    m = _LIST.search(text or "")
    if m:
        return m.group(1)
    t = (text or "").strip()
    return t if re.match(r"^(PL|OL|UU|FL|RD)[A-Za-z0-9_-]{8,}$", t) else None


def resolve(text: str) -> dict:
    """@핸들 · 채널 주소 · 영상 주소 · 재생목록 주소 · UC… → {channel_id, handle, url}."""
    t = (text or "").strip()
    if not t:
        raise store.YtError("채널 주소나 @핸들을 적어 주세요")
    if _UC.match(t):
        return {"channel_id": t, "handle": None, "url": f"https://www.youtube.com/channel/{t}"}
    m = re.search(r"/channel/(UC[A-Za-z0-9_-]{22})", t)
    if m:
        return {"channel_id": m.group(1), "handle": None, "url": f"https://www.youtube.com/channel/{m.group(1)}"}
    pl = playlist_of(t)
    if pl and not re.search(r"youtube\.com/(@|c/|user/)", t) and ("playlist" in t or not re.search(r"[?&]v=|youtu\.be/", t)):
        info = playlist_info(pl)
        return {"channel_id": info["channel_id"], "handle": None, "url": f"https://www.youtube.com/channel/{info['channel_id']}"}
    page = None
    if t.startswith("@") and " " not in t:
        page = f"https://www.youtube.com/{t}"
    elif re.search(r"youtube\.com/(@[^/?#]+|c/[^/?#]+|user/[^/?#]+)", t):
        page = "https://www.youtube.com/" + re.search(r"youtube\.com/(@[^/?#]+|c/[^/?#]+|user/[^/?#]+)", t).group(1)
    else:
        try:   # 그 채널의 영상 주소 → oEmbed 작가 주소
            vid = store.video_id(t)
        except store.YtError:
            raise store.YtError("채널 주소(youtube.com/@이름 · /channel/UC…)·@핸들·재생목록 주소, 또는 그 채널의 영상 주소를 적어 주세요") from None
        import httpx
        try:
            d = httpx.get("https://www.youtube.com/oembed", params={"url": store.watch_url(vid), "format": "json"}, timeout=15).json()
        except Exception as e:   # noqa: BLE001
            raise store.YtError(f"영상으로 채널을 찾지 못함: {e}") from None
        page = d.get("author_url")
        if not page:
            raise store.YtError("영상으로 채널을 찾지 못함")
        m = re.search(r"/channel/(UC[A-Za-z0-9_-]{22})", page)
        if m:
            return {"channel_id": m.group(1), "handle": None, "url": page}
    html = _get(page, missing="없는 채널입니다 — 주소나 @핸들을 확인해 주세요")
    cid = None
    for pat in (r'<link rel="canonical" href="https://www\.youtube\.com/channel/(UC[A-Za-z0-9_-]{22})"',
                r'<meta itemprop="(?:identifier|channelId)" content="(UC[A-Za-z0-9_-]{22})"',
                r'"externalId":"(UC[A-Za-z0-9_-]{22})"', r'"channelId":"(UC[A-Za-z0-9_-]{22})"',
                r'feeds/videos\.xml\?channel_id=(UC[A-Za-z0-9_-]{22})'):
        m = re.search(pat, html)
        if m:
            cid = m.group(1)
            break
    if not cid:
        raise store.YtError("채널 페이지에서 채널 번호(UC…)를 찾지 못했습니다 — 채널 주소를 /channel/UC… 모양으로 넣어 보세요")
    h = re.search(r"youtube\.com/(@[^/?#\"]+)", page)
    return {"channel_id": cid, "handle": h.group(1) if h else None, "url": page}


def _og_title(html: str) -> str:
    m = re.search(r'<meta property="og:title" content="([^"]*)"', html) or re.search(r"<title>([^<]*?)(?: - YouTube)?</title>", html)
    import html as H
    return H.unescape((m.group(1) if m else "").strip())


def playlist_info(pl: str) -> dict:
    """재생목록 페이지 → {playlist_id, title, channel_id, items}."""
    html = _get(f"https://www.youtube.com/playlist?list={pl}", missing="없는 재생목록입니다")
    m = (re.search(r'"ownerChannelId":"(UC[A-Za-z0-9_-]{22})"', html) or re.search(r'"videoOwnerChannelId":"(UC[A-Za-z0-9_-]{22})"', html)
         or re.search(r'"browseId":"(UC[A-Za-z0-9_-]{22})"', html))
    if not m:
        raise store.YtError("재생목록의 채널을 찾지 못했습니다")
    return {"playlist_id": pl, "title": _og_title(html), "channel_id": m.group(1), "items": _page_items(html, "playlist")}


def playlists(text: str) -> dict:
    """채널의 재생목록 목록 (구독할 때 고르기) — 채널 /playlists 탭."""
    info = resolve(text)
    html = _get(f"https://www.youtube.com/channel/{info['channel_id']}/playlists", missing="재생목록 탭이 없음")
    out, seen = [], set()
    for seg in html.split('"lockupViewModel":{"contentImage"')[1:]:
        m = re.search(r'"contentId":"((?:PL|OL|FL)[A-Za-z0-9_-]+)"', seg)
        if not m or m.group(1) in seen:
            continue
        seen.add(m.group(1))
        mt = _LOCK_TITLE.search(seg)
        mc = re.search(r'"text":"(?:동영상 )?([\d,]+)(?:개| videos?)"', seg)
        out.append({"playlist_id": m.group(1), "title": _unq(mt.group(1)) if mt else m.group(1), "count": (mc.group(1) if mc else None)})
    return {"channel_id": info["channel_id"], "title": _og_title(html) or info.get("handle"), "playlists": out}


# ---------------------------------------------------------------- 영상 목록 읽기

_VR = re.compile(r'"videoRenderer":\{"videoId":"([A-Za-z0-9_-]{11})"')
_ANY = re.compile(r'"videoId":"([A-Za-z0-9_-]{11})"')
_TITLE = re.compile(r'"title":\{"runs":\[\{"text":"((?:[^"\\]|\\.)*)"')
_LOCK_TITLE = re.compile(r'"lockupMetadataViewModel":\{"title":\{"content":"((?:[^"\\]|\\.)*)"')
_DUR = re.compile(r'"text":"(\d{1,2}:\d{2}(?::\d{2})?)"')
_LIVE = re.compile(r'BADGE_STYLE_LIVE|LIVE_NOW|"isLive(?:Now|Content)?":true|UPCOMING|"upcomingEventData"|"text":"(?:실시간|LIVE|라이브|최초 공개|예정)"', re.I)


def _unq(raw: str) -> str:
    try:
        return json.loads(f'"{raw}"')
    except ValueError:
        return raw


def _minutes(t: Optional[str]) -> Optional[float]:
    if not t:
        return None
    p = [int(x) for x in t.split(":")]
    s = p[0] * 3600 + p[1] * 60 + p[2] if len(p) == 3 else p[0] * 60 + p[1]
    return round(s / 60, 1)


def _page_items(html: str, kind: str) -> list[dict]:
    """탭 페이지의 영상들 (위에서부터). kind: videos · streams · playlist. 길이 배지가 없는 생방송 = 지금 방송 중·예정(live)."""
    items, seen = [], set()
    for seg in html.split('"lockupViewModel":{"contentImage"')[1:]:
        m = _ANY.search(seg)
        if not m or m.group(1) in seen:
            continue
        seen.add(m.group(1))
        mt, md = _LOCK_TITLE.search(seg), _DUR.search(seg)
        live = bool(_LIVE.search(seg)) or (kind == "streams" and not md)
        items.append({"video_id": m.group(1), "title": _unq(mt.group(1)) if mt else "", "published": "", "link": store.watch_url(m.group(1)),
                      "shorts": False, "minutes": _minutes(md.group(1)) if md else None, "live": live and not md})
        if len(items) >= 30:
            break
    if not items:   # 예전 화면(videoRenderer) 또는 그냥 videoId 순서
        for vid in (_VR.findall(html) or _ANY.findall(html)):
            if vid in seen:
                continue
            seen.add(vid)
            i = html.find(f'"videoId":"{vid}"')
            mt = _TITLE.search(html, i, i + 4000) if i >= 0 else None
            items.append({"video_id": vid, "title": _unq(mt.group(1)) if mt else "", "published": "", "link": store.watch_url(vid),
                          "shorts": False, "minutes": None, "live": False})
            if len(items) >= 30:
                break
    return items


def _tab(channel_id: str, tab: str) -> dict:
    html = _get(f"https://www.youtube.com/channel/{channel_id}/{tab}", missing=f"채널 {tab} 탭이 없음")
    items = _page_items(html, tab)
    if not items and tab == "videos":
        raise store.YtError("동영상 탭에서 영상을 찾지 못함")
    return {"title": _og_title(html), "items": items, "via": "page"}


def _rss(param: str, value: str) -> dict:
    xml = _get(f"https://www.youtube.com/feeds/videos.xml?{param}={value}", missing="")
    try:
        root = ET.fromstring(xml)
    except ET.ParseError as e:
        raise _Down(f"피드를 읽지 못함: {e}") from None
    title = (root.findtext("a:title", default="", namespaces=NS) or "").strip()
    out = []
    for e in root.findall("a:entry", NS):
        vid = e.findtext("yt:videoId", default="", namespaces=NS)
        link = (e.find("a:link", NS).get("href") if e.find("a:link", NS) is not None else "") or ""
        if not vid:
            continue
        out.append({"video_id": vid, "title": (e.findtext("a:title", default="", namespaces=NS) or "").strip(),
                    "published": e.findtext("a:published", default="", namespaces=NS), "link": link,
                    "shorts": "/shorts/" in link, "minutes": None, "live": False})
    out.sort(key=lambda x: x["published"], reverse=True)
    return {"title": title, "items": out, "via": "rss"}


def feed(ch) -> dict:
    """갈래의 최근 영상 (최신 먼저). ch = 갈래(dict) 또는 채널 번호(UC…, = videos 갈래)."""
    if isinstance(ch, str):
        ch = {"channel_id": ch, "source": "all", "playlist_id": ""}
    src, cid = ch.get("source") or "videos", ch["channel_id"]
    tries: list = []
    if src == "playlist":
        tries = [lambda: (lambda i: {"title": i["title"], "items": i["items"], "via": "page"})(playlist_info(ch["playlist_id"])),
                 lambda: _rss("playlist_id", ch["playlist_id"])]
    elif src == "streams":
        tries = [lambda: _tab(cid, "streams")]
    elif src == "videos":
        tries = [lambda: _tab(cid, "videos"), lambda: _rss("channel_id", cid)]
    else:   # all — RSS(업로드 전부) → 막히면 동영상 + 라이브 탭
        tries = [lambda: _rss("channel_id", cid), lambda: _merge(_tab(cid, "videos"), _tab(cid, "streams"))]
    errs = []
    for fn in tries:
        try:
            return fn()
        except store.YtError as e:
            errs.append(str(e))
    raise _Down("영상 목록을 못 읽음(" + " / ".join(errs)[:300] + ") — 다음 확인 때 다시")


def _merge(a: dict, b: dict) -> dict:
    seen, items = set(), []
    for it in a["items"] + b["items"]:
        if it["video_id"] not in seen:
            seen.add(it["video_id"]); items.append(it)
    return {"title": a["title"] or b["title"], "items": items, "via": "page"}


# ---------------------------------------------------------------- 구독(갈래) 관리

def _label(r: dict) -> str:
    return f"재생목록 '{r.get('playlist_title') or r.get('playlist_id')}'" if r.get("source") == "playlist" else SOURCES.get(r.get("source") or "videos", "")


def _row(r: dict) -> dict:
    r["enabled"] = bool(r["enabled"])
    r["skip_shorts"] = bool(r["skip_shorts"])
    r["source_label"] = _label(r)
    r["counts"] = {x["state"]: x["n"] for x in _q("SELECT state, COUNT(*) AS n FROM yt_channel_videos WHERE channel_ref = ? GROUP BY state", (r["id"],))}
    r["done"] = _q("SELECT COUNT(*) AS n FROM yt_notes WHERE channel_ref = ? AND state = '완료'", (r["id"],))[0]["n"]
    return r


def listing(area: Optional[str] = None, others: bool = False) -> dict:
    """분야 칸에서는 그 분야로 고른 갈래 + '자동' 갈래 (자동은 어느 분야로든 들어올 수 있어서).
    others=True 면 다른 분야로 구독한 갈래도 'others' 로 함께 (v32.8 — 분야를 바꾼 구독이 화면에서 사라져 '구독이 없다'처럼 보이던 문제)."""
    rows = _q("SELECT * FROM yt_channels" + (" WHERE area = ? OR area = ?" if area else "") + " ORDER BY channel_id, enabled DESC, id",
              (area, store.AUTO) if area else ())
    out = {"items": [_row(r) for r in rows], "every_h": CHECK_EVERY_H, "daily_max": DAILY_MAX, "today": today_count(),
           "sources": SOURCES, "areas": AREA_CHOICES}
    if others and area:
        out["others"] = [_row(r) for r in _q("SELECT * FROM yt_channels WHERE area NOT IN (?, ?) ORDER BY area, channel_id, id", (area, store.AUTO))]
    return out


def get(cid: int) -> dict:
    r = _q("SELECT * FROM yt_channels WHERE id = ?", (cid,))
    if not r:
        raise store.YtNotFound(f"구독 #{cid} 가 없습니다")
    return _row(r[0])


def add(text: str, area: str = store.AUTO, note: Optional[str] = None, keywords: Optional[str] = None, skip_shorts: bool = True,
        per_check: int = 2, backfill: int = 1, source: str = "videos", playlist: Optional[str] = None, max_min: int = 0) -> dict:
    """구독 한 갈래. 지금 목록에 있는 영상은 '본 것'으로 치고, 가장 최근 backfill 편만 바로 요약 대기열에."""
    area = area or store.AUTO
    if area not in AREA_CHOICES:
        raise store.YtError(f"분야는 {AREA_CHOICES} 중 하나")
    pl = playlist_of(playlist or "") or (playlist_of(text) if (source == "playlist" or "playlist?list=" in (text or "")) else None)
    if pl:
        source = "playlist"
    if source not in SOURCES:
        raise store.YtError(f"읽을 곳은 {list(SOURCES)} 중 하나")
    if source == "playlist" and not pl:
        raise store.YtError("재생목록을 골라 주세요 (재생목록 주소 또는 [재생목록 불러오기])")
    pinfo = playlist_info(pl) if pl else None
    info = resolve(text) if not (pinfo and (playlist_of(text) == pl or not text.strip())) else {
        "channel_id": pinfo["channel_id"], "handle": None, "url": f"https://www.youtube.com/channel/{pinfo['channel_id']}"}
    have = _q("SELECT id, title, area, enabled FROM yt_channels WHERE channel_id = ? AND source = ? AND playlist_id = ?", (info["channel_id"], source, pl or ""))
    if have:
        h = have[0]
        raise store.YtError(f"이미 구독 중입니다 — '{h['title'] or info['channel_id']}' {SOURCES.get(source, source)} (#{h['id']}, 분야 '{h['area']}'"
                            + ("" if h["enabled"] else ", 꺼 둠") + "). 아래 구독 목록(다른 분야로 구독한 것 포함)에서 분야를 바꾸거나 켜면 됩니다.")
    backfill = max(0, min(int(backfill or 0), 5))
    row = {"channel_id": info["channel_id"], "source": source, "playlist_id": pl or ""}
    try:
        f, down = ({"title": pinfo["title"], "items": pinfo["items"], "via": "page"} if pinfo else feed(row)), None
    except _Down as e:          # 유튜브가 잠시 막혀도 구독은 해 두고, 처음 읽힐 때 기준을 잡음
        f, down = {"title": None, "items": [], "via": None}, str(e)
    ch_title = None if pinfo else f["title"]
    cid = _x("INSERT INTO yt_channels (channel_id, title, handle, url, source, playlist_id, playlist_title, area, note, keywords, skip_shorts, max_min, "
             "per_check, primed, backfill, via, last_error) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
             (info["channel_id"], ch_title or _sibling_title(info["channel_id"]) or info.get("handle"), info.get("handle"), info["url"], source, pl or "",
              pinfo["title"] if pinfo else None, area, (note or "").strip() or None, (keywords or "").strip() or None, 1 if skip_shorts else 0,
              max(0, int(max_min or 0)), max(1, min(int(per_check or 2), 5)), 0 if down else 1, backfill, f["via"],
              f"구독은 됨 — 지금은 영상 목록을 못 읽어 다음 확인 때 기준을 잡음 ({down[:160]})" if down else None))
    if not down:
        _prime(get(cid), f)
    out = get(cid)
    out["down"] = down
    return out


def _sibling_title(channel_id: str) -> Optional[str]:
    r = _q("SELECT title FROM yt_channels WHERE channel_id = ? AND source != 'playlist' AND title IS NOT NULL LIMIT 1", (channel_id,))
    return r[0]["title"] if r else None


def _prime(ch: dict, f: dict) -> int:
    """구독 기준 잡기: 지금 목록의 영상은 '구독하기 전'으로 건너뛰고, 가장 최근 backfill 편만 대기열에 (방송 중인 것은 기다림)."""
    queued = 0
    for it in f["items"]:
        if it.get("live"):
            continue
        if not it.get("title") and ch.get("keywords") and queued < int(ch.get("backfill") or 0):
            it["title"] = store.oembed(it["video_id"]).get("title") or ""
        ok, why = _wanted(ch, it)
        if ok and queued < int(ch.get("backfill") or 0):
            _queue(ch, it)
            queued += 1
        else:
            _seen(ch["id"], it, "건너뜀", why if not ok else "구독하기 전에 올라온 영상")
    _x("UPDATE yt_channels SET primed = 1, last_check = ?, last_new = ?, last_error = NULL, via = ? WHERE id = ?",
       (store._now(), queued, f.get("via"), ch["id"]))
    return queued


def update(cid: int, **kw) -> dict:
    get(cid)
    sets, params = [], []
    for k in ("area", "note", "keywords", "skip_shorts", "per_check", "enabled", "max_min"):
        if kw.get(k) is None:
            continue
        v = kw[k]
        if k == "area" and v not in AREA_CHOICES:
            raise store.YtError(f"분야는 {AREA_CHOICES} 중 하나")
        if k in ("skip_shorts", "enabled"):
            v = 1 if v else 0
        if k == "per_check":
            v = max(1, min(int(v), 5))
        if k == "max_min":
            v = max(0, int(v))
        sets.append(f"{k} = ?"); params.append(v)
    if sets:
        _x(f"UPDATE yt_channels SET {', '.join(sets)} WHERE id = ?", (*params, cid))
    return get(cid)


def delete(cid: int) -> None:
    """구독만 끊음 — 이미 만든 요약은 남김."""
    get(cid)
    _x("DELETE FROM yt_channel_videos WHERE channel_ref = ?", (cid,))
    _x("DELETE FROM yt_channels WHERE id = ?", (cid,))


def recent(cid: int, limit: int = 20) -> list[dict]:
    return _q("SELECT v.*, n.state AS note_state, n.one_line FROM yt_channel_videos v LEFT JOIN yt_notes n ON n.id = v.note_id "
              "WHERE v.channel_ref = ? ORDER BY v.seen_at DESC, v.published DESC, v.rowid LIMIT ?", (cid, limit))


# ---------------------------------------------------------------- 확인

def today_count() -> int:
    return _q("SELECT COUNT(*) AS n FROM yt_notes WHERE channel_ref IS NOT NULL AND substr(created_at, 1, 10) = ?",
              (datetime.now().strftime("%Y-%m-%d"),))[0]["n"]


def _wanted(ch: dict, it: dict) -> tuple[bool, str]:
    if ch["skip_shorts"] and it.get("shorts"):
        return False, "쇼츠"
    mx = int(ch.get("max_min") or 0)
    if mx and it.get("minutes") and it["minutes"] > mx:
        return False, f"{round(it['minutes'])}분 — 최대 {mx}분 넘음"
    kws = [k.strip().lower() for k in re.split(r"[,，]", ch.get("keywords") or "") if k.strip()]
    if kws and not any(k in (it.get("title") or "").lower() for k in kws):
        return False, "제목에 거르기 말이 없음"
    return True, ""


def _seen(cid: int, it: dict, state: str, reason: str, note_id: Optional[int] = None) -> None:
    _x("INSERT OR IGNORE INTO yt_channel_videos (channel_ref, video_id, title, published, state, reason, note_id) VALUES (?, ?, ?, ?, ?, ?, ?)",
       (cid, it["video_id"], it.get("title"), it.get("published"), state, reason, note_id))


def _queue(ch: dict, it: dict) -> dict:
    note = " / ".join(x for x in (ch.get("note"), f"{_label(ch)}에서 온 영상" if ch.get("source") in ("playlist", "streams") else None) if x) or None
    r = store.add(it["video_id"], ch["area"] or store.AUTO, note, "byeong", False, ch["id"])
    _seen(ch["id"], it, "넣음", "이미 요약한 영상" if r.get("existed") else "", r["id"])
    return r


def _siblings(ch: dict) -> dict[str, str]:
    """같은 채널의 다른 갈래가 맡은 영상 → 이유. 재생목록 갈래의 영상은 다른 갈래에서 겹쳐 넣지 않음."""
    out: dict[str, str] = {}
    for s in _q("SELECT * FROM yt_channels WHERE channel_id = ? AND id != ? AND enabled = 1", (ch["channel_id"], ch["id"])):
        lab = _label(s)
        for r in _q("SELECT video_id FROM yt_channel_videos WHERE channel_ref = ? AND state = '넣음'", (s["id"],)):
            out.setdefault(r["video_id"], f"같은 채널의 다른 구독({lab})에서 넣음")
        if s["source"] == "playlist" and ch.get("source") != "playlist":
            try:
                for it in feed(s)["items"]:
                    out.setdefault(it["video_id"], f"{lab} 구독이 맡는 영상")
            except store.YtError:
                pass
    return out


LIVE_CONFIRM_MAX = 3


def _confirm_live(items: list[dict]) -> None:
    """v54: 탭 페이지는 '길이 표시가 없으면 방송 중'으로 본다 — 그런데 긴 생방송은 끝난 뒤 다시보기를 만드는 몇 시간 동안
    길이 표시가 안 붙을 수 있어, 끝난 방송을 계속 기다리는 일이 생긴다. 우선 채널(위폴 등)만 영상 페이지를 직접 열어
    isLiveNow·isUpcoming 이 모두 false 면 '끝남'으로 바로잡는다 (페이지를 못 읽으면 그대로 기다림)."""
    n = 0
    for it in items:
        if not it.get("live") or n >= LIVE_CONFIRM_MAX:
            continue
        n += 1
        try:
            info = store.video_info(it["video_id"])
        except Exception:   # noqa: BLE001
            continue
        if info and not info.get("live_now") and not info.get("upcoming") and info.get("secs"):
            it["live"] = False
            it["minutes"] = round(info["secs"] / 60, 1)
            if not it.get("title"):
                it["title"] = store.oembed(it["video_id"]).get("title") or ""


def check(cid: int) -> dict:
    """한 갈래: 처음 보는 영상 → 걸러서 최근 것부터 per_check 편까지 대기열에 (오늘 한도 안에서, 방송 중인 것은 끝날 때까지 기다림)."""
    ch = get(cid)
    try:
        f = feed(ch)
    except store.YtError as e:
        from app.core import net
        at = store._now()
        if net.is_offline_error(e):   # v53: 인터넷이 끊겨 못 봤으면 3시간 뒤가 아니라 10분 뒤 다시 (아침 생방송을 놓치지 않게)
            at = (datetime.now() - timedelta(hours=CHECK_EVERY_H) + timedelta(minutes=10)).strftime("%Y-%m-%d %H:%M:%S")
        _x("UPDATE yt_channels SET last_check = ?, last_error = ? WHERE id = ?", (at, str(e)[:300], cid))
        return {"id": cid, "error": str(e)}
    if not ch.get("primed"):
        q = _prime(ch, f)
        return {"id": cid, "title": f["title"], "new": 0, "queued": q, "skipped": len(f["items"]) - q, "held": 0, "via": f["via"], "primed": True}
    seen = {r["video_id"] for r in _q("SELECT video_id FROM yt_channel_videos WHERE channel_ref = ?", (cid,))}
    new = [it for it in f["items"] if it["video_id"] not in seen]
    sib = _siblings(ch) if new else {}
    for it in new:                 # 탭 페이지에서 읽었으면 제목이 빈 것이 있음 → oEmbed (거르기 말에 필요)
        if not it.get("title") and not it.get("live"):
            it["title"] = store.oembed(it["video_id"]).get("title") or ""
    queued, skipped, held, live = 0, 0, 0, 0
    rank = store.prio_rank(cid)
    if rank < store.NO_RANK:
        _confirm_live(new)
    for it in new:
        if it.get("live"):
            live += 1                  # 방송 중·예정 — '본 것'으로 적지 않아 끝난 뒤 다시
            try:                       # v47: 우선 채널의 생방송이면 적어 둠 (조간 신문이 끝나기를 기다림 · 끝났는지 5분마다 봄)
                if rank < store.NO_RANK:
                    store.note_live_seen(cid, it["video_id"], it.get("title"))
            except Exception:   # noqa: BLE001
                pass
            continue
        if it["video_id"] in sib:
            _seen(cid, it, "건너뜀", sib[it["video_id"]]); skipped += 1
            continue
        ok, why = _wanted(ch, it)
        if not ok:
            _seen(cid, it, "건너뜀", why); skipped += 1
            continue
        if queued >= ch["per_check"]:
            _seen(cid, it, "건너뜀", f"한 번 확인에 {ch['per_check']}편까지 (더 최근 영상 먼저)"); skipped += 1
            continue
        if today_count() >= DAILY_MAX and rank >= store.NO_RANK:   # v47: 우선 채널은 하루 편수 한도와 상관없이 넣음
            held += 1          # 오늘 한도 — '본 것'으로 적지 않아 다음 확인(내일)에 다시
            continue
        _queue(ch, it); queued += 1
    notes = [f"오늘 한도({DAILY_MAX}편)에 걸려 {held}편은 내일" if held else "", f"방송 중·예정 {live}편은 끝나면" if live else ""]
    _x("UPDATE yt_channels SET last_check = ?, last_error = ?, last_new = ?, via = ? WHERE id = ?",
       (store._now(), " · ".join(x for x in notes if x) or None, queued, f["via"], cid))
    return {"id": cid, "title": f["title"], "new": len(new), "queued": queued, "skipped": skipped, "held": held, "live": live, "via": f["via"]}


MORNING = (5, 11)          # v45: 아침 신문(9시) 전 — 이 시각(한국) 사이에는 금융 채널을 MORNING_MIN 분마다 본다 (밤사이·아침 방송을 9시 전에 정리하려고)
MORNING_MIN = 20


def due() -> list[int]:
    now = datetime.now()
    cut = (now - timedelta(hours=CHECK_EVERY_H)).strftime("%Y-%m-%d %H:%M:%S")
    ids = [r["id"] for r in _q("SELECT id FROM yt_channels WHERE enabled = 1 AND (last_check IS NULL OR last_check <= ?) "
                               "ORDER BY (source = 'playlist') DESC, last_check", (cut,))]   # 재생목록 갈래 먼저 (다른 갈래가 겹쳐 넣지 않게)
    if MORNING[0] <= now.hour < MORNING[1]:
        cut2 = (now - timedelta(minutes=MORNING_MIN)).strftime("%Y-%m-%d %H:%M:%S")
        ids += [r["id"] for r in _q("SELECT id FROM yt_channels WHERE enabled = 1 AND area IN ('금융', ?) AND last_check <= ? "
                                    "ORDER BY (source = 'playlist') DESC, last_check", (store.AUTO, cut2)) if r["id"] not in ids]
        try:   # v47: 맨 앞 우선 채널(위폴)이 방송 중이면 끝났는지 일꾼이 돌 때마다(5분) 본다 — 끝나자마자 대기열에
            mp = store.morning_pending()
            if mp["waiting"] and not mp["note_ids"]:
                cut3 = (now - timedelta(minutes=4)).strftime("%Y-%m-%d %H:%M:%S")
                top = [ref for ref, rk in store.prio_map().items() if rk == 0]
                ids += [r["id"] for r in _q("SELECT id FROM yt_channels WHERE enabled = 1 AND last_check <= ?", (cut3,)) if r["id"] in top and r["id"] not in ids]
        except Exception:   # noqa: BLE001
            pass
    return ids


def check_due() -> list[dict]:
    return [check(cid) for cid in due()]


def check_all() -> list[dict]:
    return [check(r["id"]) for r in _q("SELECT id FROM yt_channels WHERE enabled = 1 ORDER BY (source = 'playlist') DESC, id")]
