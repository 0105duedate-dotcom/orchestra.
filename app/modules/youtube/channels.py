"""유튜브 채널 구독 (v29.1, 병철 요청 2026-10-12 '자동으로 내가 지정한 채널의 영상을 읽고 정리').

개념
  - 유튜브는 채널마다 공개 RSS 피드를 줍니다: https://www.youtube.com/feeds/videos.xml?channel_id=UC… (키 없음, 최근 영상 15개, 올린 시각·제목).
    그래서 '구독' = 이 피드를 몇 시간마다 읽어 처음 보는 영상을 요약 대기열(store.add)에 넣는 것입니다. 요약은 늘 같은 일꾼이 Gemini 로.
  - 채널 주소는 여러 모양(@핸들 · /channel/UC… · /c/이름 · /user/이름 · 그 채널의 영상 주소)이라, 채널 페이지(또는 영상의 oEmbed 작가 주소)를 한 번 읽어
    'UC' 로 시작하는 채널 번호(24자)를 찾아 둡니다.
  - 아껴 쓰기: 무료 Gemini 는 하루 영상 8시간까지라 ① 처음 구독할 때는 지금 있는 영상은 '본 것'으로 치고(원하면 최근 몇 편만 함께) ② 한 번 확인에 채널당 최대 per_check 편
    ③ 하루 채널 영상 합계 DAILY_MAX 편 ④ 쇼츠는 기본으로 뺌 ⑤ 제목 거르기 말(keywords)을 주면 그 말이 든 영상만.
저장: yt_channels(구독) · yt_channel_videos(피드에서 본 영상마다 한 줄: 넣음/건너뜀 + 이유). 넣은 영상은 yt_notes.channel_ref = 채널 번호.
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

SCHEMA = """
CREATE TABLE IF NOT EXISTS yt_channels (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    channel_id  TEXT NOT NULL UNIQUE,          -- UC…
    title       TEXT, handle TEXT, url TEXT,
    area        TEXT NOT NULL,                 -- 이 채널 영상을 어느 분야로 정리할까
    note        TEXT,                          -- 관심사 (영상마다 메모로 넘어감)
    keywords    TEXT,                          -- 제목 거르기 말 (쉼표) — 비면 모두
    skip_shorts INTEGER NOT NULL DEFAULT 1,
    per_check   INTEGER NOT NULL DEFAULT 2,
    enabled     INTEGER NOT NULL DEFAULT 1,
    last_check  TEXT, last_error TEXT, last_new INTEGER,
    created_at  TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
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


def _conn():
    c = store._conn()
    c.executescript(SCHEMA)
    return c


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


def _get(url: str, timeout: float = 20) -> str:
    import httpx
    try:
        r = httpx.get(url, headers=UA, timeout=timeout, follow_redirects=True)
    except httpx.HTTPError as e:
        raise store.YtError(f"유튜브에 연결하지 못함: {e}") from None
    if r.status_code == 404:
        raise store.YtError("없는 채널(또는 주소)입니다")
    if r.status_code >= 400:
        raise store.YtError(f"유튜브 {r.status_code}")
    return r.text


# ---------------------------------------------------------------- 채널 번호 찾기

def resolve(text: str) -> dict:
    """@핸들 · 채널 주소 · 영상 주소 · UC… → {channel_id, handle, url}."""
    t = (text or "").strip()
    if not t:
        raise store.YtError("채널 주소나 @핸들을 적어 주세요")
    if _UC.match(t):
        return {"channel_id": t, "handle": None, "url": f"https://www.youtube.com/channel/{t}"}
    m = re.search(r"/channel/(UC[A-Za-z0-9_-]{22})", t)
    if m:
        return {"channel_id": m.group(1), "handle": None, "url": f"https://www.youtube.com/channel/{m.group(1)}"}
    page = None
    if t.startswith("@") and " " not in t:
        page = f"https://www.youtube.com/{t}"
    elif re.search(r"youtube\.com/(@[^/?#]+|c/[^/?#]+|user/[^/?#]+)", t):
        page = "https://www.youtube.com/" + re.search(r"youtube\.com/(@[^/?#]+|c/[^/?#]+|user/[^/?#]+)", t).group(1)
    else:
        try:   # 그 채널의 영상 주소 → oEmbed 작가 주소
            vid = store.video_id(t)
        except store.YtError:
            raise store.YtError("채널 주소(youtube.com/@이름 · /channel/UC…)나 @핸들, 또는 그 채널의 영상 주소를 적어 주세요") from None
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
    html = _get(page)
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


# ---------------------------------------------------------------- 피드

def feed(channel_id: str) -> dict:
    xml = _get(f"https://www.youtube.com/feeds/videos.xml?channel_id={channel_id}")
    try:
        root = ET.fromstring(xml)
    except ET.ParseError as e:
        raise store.YtError(f"채널 피드를 읽지 못함: {e}") from None
    title = (root.findtext("a:title", default="", namespaces=NS) or "").strip()
    out = []
    for e in root.findall("a:entry", NS):
        vid = e.findtext("yt:videoId", default="", namespaces=NS)
        link = (e.find("a:link", NS).get("href") if e.find("a:link", NS) is not None else "") or ""
        if not vid:
            continue
        out.append({"video_id": vid, "title": (e.findtext("a:title", default="", namespaces=NS) or "").strip(),
                    "published": e.findtext("a:published", default="", namespaces=NS), "link": link,
                    "shorts": "/shorts/" in link})
    out.sort(key=lambda x: x["published"], reverse=True)
    return {"title": title, "items": out}


# ---------------------------------------------------------------- 구독 관리

def _row(r: dict) -> dict:
    r["enabled"] = bool(r["enabled"])
    r["skip_shorts"] = bool(r["skip_shorts"])
    r["counts"] = {x["state"]: x["n"] for x in _q("SELECT state, COUNT(*) AS n FROM yt_channel_videos WHERE channel_ref = ? GROUP BY state", (r["id"],))}
    r["done"] = _q("SELECT COUNT(*) AS n FROM yt_notes WHERE channel_ref = ? AND state = '완료'", (r["id"],))[0]["n"]
    return r


def listing(area: Optional[str] = None) -> dict:
    rows = _q("SELECT * FROM yt_channels" + (" WHERE area = ?" if area else "") + " ORDER BY enabled DESC, id DESC", (area,) if area else ())
    return {"items": [_row(r) for r in rows], "every_h": CHECK_EVERY_H, "daily_max": DAILY_MAX, "today": today_count()}


def get(cid: int) -> dict:
    r = _q("SELECT * FROM yt_channels WHERE id = ?", (cid,))
    if not r:
        raise store.YtNotFound(f"구독 채널 #{cid} 가 없습니다")
    return _row(r[0])


def add(text: str, area: str, note: Optional[str] = None, keywords: Optional[str] = None, skip_shorts: bool = True,
        per_check: int = 2, backfill: int = 1) -> dict:
    """채널 구독. 지금 피드에 있는 영상은 '본 것'으로 치고, 가장 최근 backfill 편만 바로 요약 대기열에."""
    if area not in store.AREAS:
        raise store.YtError(f"분야는 {store.AREAS} 중 하나")
    info = resolve(text)
    have = _q("SELECT id FROM yt_channels WHERE channel_id = ?", (info["channel_id"],))
    if have:
        raise store.YtError(f"이미 구독한 채널입니다 (#{have[0]['id']})")
    f = feed(info["channel_id"])
    cid = _x("INSERT INTO yt_channels (channel_id, title, handle, url, area, note, keywords, skip_shorts, per_check) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
             (info["channel_id"], f["title"] or info.get("handle"), info.get("handle"), info["url"], area, (note or "").strip() or None,
              (keywords or "").strip() or None, 1 if skip_shorts else 0, max(1, min(int(per_check or 2), 5))))
    ch = get(cid)
    queued = 0
    for it in f["items"]:
        ok, why = _wanted(ch, it)
        if ok and queued < max(0, min(int(backfill or 0), 5)):
            _queue(ch, it)
            queued += 1
        else:
            _seen(cid, it, "건너뜀", why if not ok else "구독하기 전에 올라온 영상")
    _x("UPDATE yt_channels SET last_check = ?, last_new = ? WHERE id = ?", (store._now(), queued, cid))
    return get(cid)


def update(cid: int, **kw) -> dict:
    get(cid)
    sets, params = [], []
    for k in ("area", "note", "keywords", "skip_shorts", "per_check", "enabled"):
        if kw.get(k) is None:
            continue
        v = kw[k]
        if k == "area" and v not in store.AREAS:
            raise store.YtError(f"분야는 {store.AREAS} 중 하나")
        if k in ("skip_shorts", "enabled"):
            v = 1 if v else 0
        if k == "per_check":
            v = max(1, min(int(v), 5))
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
              "WHERE v.channel_ref = ? ORDER BY v.published DESC LIMIT ?", (cid, limit))


# ---------------------------------------------------------------- 확인

def today_count() -> int:
    return _q("SELECT COUNT(*) AS n FROM yt_notes WHERE channel_ref IS NOT NULL AND substr(created_at, 1, 10) = ?",
              (datetime.now().strftime("%Y-%m-%d"),))[0]["n"]


def _wanted(ch: dict, it: dict) -> tuple[bool, str]:
    if ch["skip_shorts"] and it.get("shorts"):
        return False, "쇼츠"
    kws = [k.strip().lower() for k in re.split(r"[,，]", ch.get("keywords") or "") if k.strip()]
    if kws and not any(k in (it.get("title") or "").lower() for k in kws):
        return False, "제목에 거르기 말이 없음"
    return True, ""


def _seen(cid: int, it: dict, state: str, reason: str, note_id: Optional[int] = None) -> None:
    _x("INSERT OR IGNORE INTO yt_channel_videos (channel_ref, video_id, title, published, state, reason, note_id) VALUES (?, ?, ?, ?, ?, ?, ?)",
       (cid, it["video_id"], it.get("title"), it.get("published"), state, reason, note_id))


def _queue(ch: dict, it: dict) -> dict:
    r = store.add(it["video_id"], ch["area"], ch.get("note"), "byeong", False, ch["id"])
    _seen(ch["id"], it, "넣음", "이미 요약한 영상" if r.get("existed") else "", r["id"])
    return r


def check(cid: int) -> dict:
    """한 채널: 피드에서 처음 보는 영상 → 걸러서 최근 것부터 per_check 편까지 대기열에 (오늘 한도 안에서)."""
    ch = get(cid)
    try:
        f = feed(ch["channel_id"])
    except store.YtError as e:
        _x("UPDATE yt_channels SET last_check = ?, last_error = ? WHERE id = ?", (store._now(), str(e)[:300], cid))
        return {"id": cid, "error": str(e)}
    seen = {r["video_id"] for r in _q("SELECT video_id FROM yt_channel_videos WHERE channel_ref = ?", (cid,))}
    new = [it for it in f["items"] if it["video_id"] not in seen]
    queued, skipped, held = 0, 0, 0
    for it in new:
        ok, why = _wanted(ch, it)
        if not ok:
            _seen(cid, it, "건너뜀", why); skipped += 1
            continue
        if queued >= ch["per_check"]:
            _seen(cid, it, "건너뜀", f"한 번 확인에 {ch['per_check']}편까지 (더 최근 영상 먼저)"); skipped += 1
            continue
        if today_count() >= DAILY_MAX:
            held += 1          # 오늘 한도 — '본 것'으로 적지 않아 다음 확인(내일)에 다시
            continue
        _queue(ch, it); queued += 1
    _x("UPDATE yt_channels SET last_check = ?, last_error = ?, last_new = ?, title = COALESCE(?, title) WHERE id = ?",
       (store._now(), f"오늘 한도({DAILY_MAX}편)에 걸려 {held}편은 내일" if held else None, queued, f["title"] or None, cid))
    return {"id": cid, "title": f["title"], "new": len(new), "queued": queued, "skipped": skipped, "held": held}


def due() -> list[int]:
    cut = (datetime.now() - timedelta(hours=CHECK_EVERY_H)).strftime("%Y-%m-%d %H:%M:%S")
    return [r["id"] for r in _q("SELECT id FROM yt_channels WHERE enabled = 1 AND (last_check IS NULL OR last_check <= ?) ORDER BY last_check", (cut,))]


def check_due() -> list[dict]:
    return [check(cid) for cid in due()]


def check_all() -> list[dict]:
    return [check(r["id"]) for r in _q("SELECT id FROM yt_channels WHERE enabled = 1")]
