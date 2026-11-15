"""이미지 모음 (v28, 병철 요청 2026-10-11 '인스타그램·카드뉴스에 자주 쓰는 배경 이미지, 글의 주제·내용과 맞아떨어지는 이미지를 모으는 파이프라인').

순서 (주제 하나마다)
  1) 검색어 만들기 — 주제 이름·설명(한국어)을 무료 LLM(Gemini 등, free_llm)에게 주고 영어 검색어 3개 + 분위기·색을 받는다.
     '배경' 용도면 카드뉴스에 흔히 쓰는 배경 모양(종이 질감·부드러운 그라데이션·흐린 자연·필름 입자 …)과 분위기를 섞는다.
  2) 찾기 — 다시 써도 되는 이미지만 주는 곳에서:
       Openverse (WordPress 재단, 키 없음 · CC0·CC BY·CC BY-SA 처럼 '상업적 이용·변형 가능'만 거름)
       Pexels · Unsplash · Pixabay (.env 에 키가 있을 때만 — 셋 다 무료 키, 자기 라이선스로 상업적 이용 가능)
     인스타그램·페이스북 게시물 이미지는 긁어 오지 않는다 (남의 저작물 + 서비스 약관 위반).
  3) 미리보기 내려받기 — 작은 그림(최대 640px)만 data/ref_images/ 에. 원본은 링크로 두고 '채택'할 때만 받는다.
  4) 맞는지 보기 — Gemini(무료, 그림을 볼 수 있음)에게 미리보기와 주제를 함께 보여 주고
     '이 글의 카드뉴스 {배경/내용 그림}으로 맞나'를 0~10점 + 이유 한 문장(+ 배경이면 글자를 얹을 빈 공간이 있나)으로 받는다.
  5) 저장 — ref_images 표: 출처·작가·라이선스·저작자 표시 문구·점수·이유·상태(후보/채택/버림).
화면: 레퍼런스 탭 '이미지 모음'. 하루 한 번(영어 에세이 공장 run_day 끝) 아직 이미지가 적은 주제 2개를 채운다.

v29.5 (병철 2026-10-12 '이미지가 겹치는 게 너무 잦다 — 이전 이미지를 뺀 나머지만'):
  예전엔 같은 주제·용도 안에서만 겹침을 걸렀고, 검색은 늘 첫 쪽만 봤고, 무료 LLM 이 쉬면 모든 주제가 같은 기본 배경 검색어를 써서
  68장 중 서로 다른 그림이 16장뿐이었다. 이제
  ① 이미 모은 그림은 주제·용도·상태(버림 포함)와 상관없이 다시 받지 않는다 — 출처 번호 · 같은 파일(sha256) · 거의 같은 그림(dHash 해밍 거리 ≤ 6)
  ② 새 그림이 모자라면 다음 쪽(최대 5쪽)까지 넘겨 찾는다
  ③ 검색어: 이 주제에 이미 쓴 검색어는 피하라고 LLM 에 알려 주고, LLM 이 없을 때의 기본 배경 검색어도 덜 쓴 것부터 고른다
  ④ 예전에 겹쳐 들어온 그림은 처음 것(또는 채택한 것)만 남기고 나머지를 '버림'(이유: 중복)
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Optional

from app.core.db import DATA_DIR, get_conn

DIR = Path(DATA_DIR) / "ref_images"
UA = "orchestra/1.0 (personal reference collector)"
PURPOSES = {"배경": "카드뉴스·인스타그램 게시물의 배경 (글자를 얹을 자리가 있는 사진·질감)", "내용": "글의 주제·내용을 보여 주는 그림"}
ASPECTS = {"4:5": "tall", "9:16": "tall", "1:1": "square", "16:9": "wide", "전부": ""}
# 카드뉴스·인스타그램 글 게시물에 흔히 쓰는 배경 모양 (검색어 재료) — 글자를 얹기 쉬운 단순한 배경 위주
BG_STYLES = ["paper texture", "soft gradient background", "minimal flat lay", "blurred nature bokeh", "film grain texture",
             "linen fabric texture", "concrete wall texture", "calm sea horizon minimal", "foggy forest", "old book pages",
             "night city bokeh", "abstract pastel shapes", "sky clouds minimal", "dried flowers minimal"]
SCHEMA = """
CREATE TABLE IF NOT EXISTS ref_images (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    source       TEXT NOT NULL,                 -- openverse · pexels · unsplash · pixabay
    source_id    TEXT NOT NULL,
    topic        TEXT NOT NULL,                 -- 무엇을 위해 찾았나 (주제 이름 또는 직접 적은 글)
    theme_id     INTEGER,                       -- ref_themes.id (주제 색인에서 골랐으면)
    purpose      TEXT NOT NULL,                 -- 배경 · 내용
    query        TEXT,
    title        TEXT,
    page_url     TEXT,                          -- 출처 페이지 (라이선스 확인용)
    image_url    TEXT,                          -- 원본 그림 주소
    thumb_url    TEXT,
    width        INTEGER, height INTEGER,
    creator      TEXT,
    license      TEXT,                          -- cc0 · by · by-sa · pdm · pexels · unsplash · pixabay
    license_url  TEXT,
    attribution  TEXT,                          -- 저작자 표시 문구 (CC BY 류는 게시할 때 함께 적어야 함)
    tags         TEXT,                          -- JSON 목록
    thumb_file   TEXT,                          -- data/ref_images/ 안 미리보기 파일
    fit          REAL,                          -- 0~10 (Gemini 가 본 '이 글에 맞나')
    fit_reason   TEXT,
    fit_space    TEXT,                          -- 배경: 글자를 얹을 빈 공간 (위·가운데·아래·없음)
    fit_by       TEXT,
    state        TEXT NOT NULL DEFAULT '후보' CHECK (state IN ('후보', '채택', '버림')),
    created_at   TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    UNIQUE (source, source_id, topic, purpose)
);
CREATE INDEX IF NOT EXISTS ref_images_topic ON ref_images(topic, purpose);
"""
MAX_PAGES = 5            # 새 그림이 모자라면 몇 쪽까지 넘겨 볼까
NEAR_DUP = 6             # dHash(64비트) 해밍 거리가 이 이하면 같은 그림으로 봄
_MIGRATED = {"done": False}
LICENSE_NOTE = {
    "cc0": "CC0 — 저작권 없음, 표시 없이 자유롭게", "pdm": "퍼블릭 도메인 — 자유롭게",
    "by": "CC BY — 게시할 때 저작자 표시 문구를 함께", "by-sa": "CC BY-SA — 저작자 표시 + 고친 그림도 같은 라이선스로",
    "pexels": "Pexels 라이선스 — 표시 없이 무료(사진 자체를 그대로 되팔기는 안 됨)",
    "unsplash": "Unsplash 라이선스 — 표시 없이 무료(비슷한 사진 서비스를 만드는 데는 안 됨)",
    "pixabay": "Pixabay 라이선스 — 표시 없이 무료(그대로 되팔기는 안 됨)",
}


class ImageError(Exception):
    pass


class ImageNotFound(ImageError):
    pass


def _conn():
    c = get_conn()
    c.executescript(SCHEMA)
    if not _MIGRATED["done"]:
        _MIGRATED["done"] = True
        cols = {r[1] for r in c.execute("PRAGMA table_info(ref_images)").fetchall()}
        if "phash" not in cols:   # v29.5: 거의 같은 그림 찾기용 지문 (16진수 16자리)
            with c:
                c.execute("ALTER TABLE ref_images ADD COLUMN phash TEXT")
        if "ai_like" not in cols:   # v32: AI 가 만든 그림 같음(1) — 카드뉴스에 쓰지 않음 (병철 2026-10-14 '인공지능 느낌이 나지 않는 이미지')
            with c:
                c.execute("ALTER TABLE ref_images ADD COLUMN ai_like INTEGER")
        try:
            _backfill_and_dedupe(c)
        except Exception:   # noqa: BLE001 — 정리가 실패해도 모으기는 됨
            pass
    return c


def _q(sql: str, params=()) -> list[dict]:
    c = _conn()
    try:
        return [dict(r) for r in c.execute(sql, params).fetchall()]
    finally:
        c.close()


def _x(sql: str, params=()) -> int:
    c = _conn()
    try:
        with c:
            cur = c.execute(sql, params)
            return cur.lastrowid
    finally:
        c.close()


def _get(url: str, headers: Optional[dict] = None, timeout: float = 20) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA, **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read()
    except urllib.error.HTTPError as e:
        raise ImageError(f"{urllib.parse.urlparse(url).netloc} {e.code}: {e.read()[:200].decode('utf-8', 'replace')}") from None
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise ImageError(f"{urllib.parse.urlparse(url).netloc} 에 연결하지 못함: {e}") from None


def _json(url: str, headers: Optional[dict] = None) -> Any:
    return json.loads(_get(url, headers).decode("utf-8"))


# ---------------------------------------------------------------- 겹침 막기 (v29.5)

def dhash(data: bytes) -> Optional[str]:
    """그림 지문 (dHash 64비트): 9×8 회색으로 줄여 가로로 옆 칸보다 밝은지 → 크기·압축이 달라도 같은 그림이면 거의 같은 값.
    Pillow 가 없으면 None (그때는 출처 번호·같은 파일로만 거름)."""
    try:
        from PIL import Image
        import io
        im = Image.open(io.BytesIO(data)).convert("L").resize((9, 8))
        px = list(im.getdata())
    except Exception:   # noqa: BLE001
        return None
    bits = 0
    for y in range(8):
        for x in range(8):
            bits = (bits << 1) | (1 if px[y * 9 + x] > px[y * 9 + x + 1] else 0)
    return f"{bits:016x}"


def _ham(a: str, b: str) -> int:
    return bin(int(a, 16) ^ int(b, 16)).count("1")


def _near(h: Optional[str], hashes: list[str]) -> bool:
    return bool(h) and any(_ham(h, x) <= NEAR_DUP for x in hashes)


def _backfill_and_dedupe(c) -> None:
    """지문이 없는 예전 그림에 지문을 달고, 겹친 그림은 처음 것(채택한 게 있으면 그것)만 남기고 '버림'."""
    rows = [dict(r) for r in c.execute("SELECT id, source, source_id, thumb_file, phash, state, fit_reason FROM ref_images ORDER BY id").fetchall()]
    with c:
        for r in rows:
            if not r["phash"] and r["thumb_file"] and (DIR / r["thumb_file"]).exists():
                h = dhash((DIR / r["thumb_file"]).read_bytes())
                if h:
                    c.execute("UPDATE ref_images SET phash = ? WHERE id = ?", (h, r["id"]))
                    r["phash"] = h
        # 남길 것: 채택 먼저, 그다음 오래된 것
        rows.sort(key=lambda r: (r["state"] != "채택", r["id"]))
        kept: list[dict] = []
        for r in rows:
            twin = next((k for k in kept if (k["source"], k["source_id"]) == (r["source"], r["source_id"])
                         or (r["thumb_file"] and k["thumb_file"] == r["thumb_file"])
                         or (r["phash"] and k["phash"] and _ham(r["phash"], k["phash"]) <= NEAR_DUP)), None)
            if twin is None:
                kept.append(r)
            elif r["state"] == "후보":
                c.execute("UPDATE ref_images SET state = '버림', fit_reason = ? WHERE id = ?",
                          ((f"중복 — #{twin['id']} 와 같은 그림이라 뺌" + (f" (전: {r['fit_reason']})" if r.get("fit_reason") else ""))[:300], r["id"]))


def seen_sets() -> dict:
    """지금까지 모은 모든 그림(주제·용도·상태 상관없이)의 출처 번호 · 파일 · 지문."""
    rows = _q("SELECT source, source_id, thumb_file, phash FROM ref_images")
    return {"keys": {(r["source"], str(r["source_id"])) for r in rows}, "files": {r["thumb_file"] for r in rows if r["thumb_file"]},
            "hashes": [r["phash"] for r in rows if r["phash"]]}


# ---------------------------------------------------------------- 찾는 곳

def sources() -> list[dict]:
    """쓸 수 있는 곳 (키가 필요한 곳은 .env 에 키가 있을 때만)."""
    out = [{"name": "openverse", "label": "Openverse (CC 라이선스, 키 없음)", "ready": True, "key_env": None}]
    for n, lab, env in (("pexels", "Pexels", "PEXELS_API_KEY"), ("unsplash", "Unsplash", "UNSPLASH_ACCESS_KEY"), ("pixabay", "Pixabay", "PIXABAY_API_KEY")):
        out.append({"name": n, "label": lab, "ready": bool((os.environ.get(env) or "").strip()), "key_env": env})
    return out


def _openverse(q: str, aspect: str, n: int, page: int = 1) -> list[dict]:
    p = {"q": q, "license_type": "commercial,modification", "page_size": min(n, 20), "mature": "false", "page": page,
         "category": "photograph"}   # v32: 사진만 (일러스트·디지털 아트 제외 — AI 생성 그림이 섞이기 쉬움)
    if ASPECTS.get(aspect):
        p["aspect_ratio"] = ASPECTS[aspect]
    d = _json("https://api.openverse.org/v1/images/?" + urllib.parse.urlencode(p))
    out = []
    for r in d.get("results") or []:
        lic = (r.get("license") or "").lower()
        out.append({"source": "openverse", "source_id": r.get("id"), "title": r.get("title"), "page_url": r.get("foreign_landing_url"),
                    "image_url": r.get("url"), "thumb_url": r.get("thumbnail") or r.get("url"), "width": r.get("width"), "height": r.get("height"),
                    "creator": r.get("creator"), "license": lic, "license_url": r.get("license_url"),
                    "attribution": r.get("attribution") or f"\"{r.get('title') or ''}\" by {r.get('creator') or '?'} ({lic.upper()})",
                    "tags": [t.get("name") for t in (r.get("tags") or []) if t.get("name")][:12]})
    return out


def _pexels(q: str, aspect: str, n: int, page: int = 1) -> list[dict]:
    o = {"tall": "portrait", "wide": "landscape", "square": "square"}.get(ASPECTS.get(aspect) or "", "")
    d = _json("https://api.pexels.com/v1/search?" + urllib.parse.urlencode({"query": q, "per_page": min(n, 30), "page": page, **({"orientation": o} if o else {})}),
              {"Authorization": os.environ["PEXELS_API_KEY"].strip()})
    return [{"source": "pexels", "source_id": str(r["id"]), "title": r.get("alt"), "page_url": r.get("url"),
             "image_url": (r.get("src") or {}).get("original"), "thumb_url": (r.get("src") or {}).get("medium"),
             "width": r.get("width"), "height": r.get("height"), "creator": r.get("photographer"), "license": "pexels",
             "license_url": "https://www.pexels.com/license/", "attribution": f"Photo by {r.get('photographer')} on Pexels", "tags": []}
            for r in d.get("photos") or []]


def _unsplash(q: str, aspect: str, n: int, page: int = 1) -> list[dict]:
    o = {"tall": "portrait", "wide": "landscape", "square": "squarish"}.get(ASPECTS.get(aspect) or "", "")
    d = _json("https://api.unsplash.com/search/photos?" + urllib.parse.urlencode({"query": q, "per_page": min(n, 30), "page": page, **({"orientation": o} if o else {})}),
              {"Authorization": f"Client-ID {os.environ['UNSPLASH_ACCESS_KEY'].strip()}"})
    return [{"source": "unsplash", "source_id": r["id"], "title": r.get("alt_description") or r.get("description"), "page_url": (r.get("links") or {}).get("html"),
             "image_url": (r.get("urls") or {}).get("regular"), "thumb_url": (r.get("urls") or {}).get("small"),
             "width": r.get("width"), "height": r.get("height"), "creator": (r.get("user") or {}).get("name"), "license": "unsplash",
             "license_url": "https://unsplash.com/license", "attribution": f"Photo by {(r.get('user') or {}).get('name')} on Unsplash",
             "tags": [t.get("title") for t in r.get("tags") or [] if t.get("title")][:12]}
            for r in d.get("results") or []]


def _pixabay(q: str, aspect: str, n: int, page: int = 1) -> list[dict]:
    o = {"tall": "vertical", "wide": "horizontal"}.get(ASPECTS.get(aspect) or "", "all")
    d = _json("https://pixabay.com/api/?" + urllib.parse.urlencode({"key": os.environ["PIXABAY_API_KEY"].strip(), "q": q[:100], "image_type": "photo",
                                                                    "orientation": o, "per_page": max(3, min(n, 50)), "safesearch": "true", "page": page}))
    return [{"source": "pixabay", "source_id": str(r["id"]), "title": r.get("tags"), "page_url": r.get("pageURL"),
             "image_url": r.get("largeImageURL"), "thumb_url": r.get("webformatURL"), "width": r.get("imageWidth"), "height": r.get("imageHeight"),
             "creator": r.get("user"), "license": "pixabay", "license_url": "https://pixabay.com/service/license-summary/",
             "attribution": f"Image by {r.get('user')} from Pixabay", "tags": [t.strip() for t in (r.get("tags") or "").split(",") if t.strip()]}
            for r in d.get("hits") or []]


SEARCH = {"openverse": _openverse, "pexels": _pexels, "unsplash": _unsplash, "pixabay": _pixabay}

AI_WORDS = ("ai generated", "ai-generated", "aigenerated", "generated by ai", "midjourney", "stable diffusion", "stablediffusion", "dall-e",
            "dalle", "firefly", "generative ai", "ai art", "aiart", "ai image", "leonardo ai", "neural network art", "diffusion model")


def looks_ai(it: dict) -> bool:
    """제목·태그·설명에 AI 생성 표시가 있으면 (v32 — 카드뉴스는 실제 사진만)."""
    t = " ".join([str(it.get("title") or ""), " ".join(str(x) for x in (it.get("tags") or [])), str(it.get("attribution") or "")]).lower()
    return any(w in t for w in AI_WORDS)


# ---------------------------------------------------------------- 검색어 · 맞는지 보기 (무료 LLM)

def _used_queries(topic: Optional[str] = None) -> dict:
    rows = _q("SELECT query, COUNT(*) AS n FROM ref_images WHERE query IS NOT NULL" + (" AND topic = ?" if topic else "") + " GROUP BY query",
              (topic,) if topic else ())
    return {r["query"]: r["n"] for r in rows}


def _theme_words(topic: str) -> list[str]:
    """LLM 이 없을 때: 그 주제에 묶인 영어 에세이·글 제목·키워드에서 영어 낱말."""
    rows = _q("SELECT r.title, r.keywords FROM ref_themes t JOIN ref_theme_items i ON i.theme_id = t.id JOIN refs r ON r.id = i.ref_id "
              "WHERE t.name = ? LIMIT 12", (topic,))
    words: list[str] = []
    stop = {"the", "and", "for", "with", "that", "this", "from", "into", "what", "when", "your", "about", "how", "why", "are", "was"}
    for r in rows:
        for w in re.findall(r"[A-Za-z]{4,}", f"{r.get('title') or ''} {r.get('keywords') or ''}"):
            if w.lower() not in stop and w.lower() not in words:
                words.append(w.lower())
    return words


def make_queries(topic: str, detail: str, purpose: str) -> dict:
    """주제(한국어) → 영어 검색어 3개 · 분위기 · 색. 무료 LLM 이 없으면 간단히.
    v29.5: 이 주제에 이미 쓴 검색어를 알려 주고 다른 각도를 달라고 한다 (같은 검색어 = 같은 그림)."""
    from app.modules.reference import free_llm as FL
    used = _used_queries(topic)
    system = ("You turn a Korean essay theme into short English image-search queries for free stock photo sites. "
              "Return JSON: {\"queries\": [3 queries, 2-4 words each, concrete visual nouns, no text/quotes], \"mood\": \"2-4 English words\", "
              "\"colors\": [2-3 color words], \"why_ko\": \"한국어 한 문장 — 왜 이런 그림이 이 주제에 맞나\"}.")
    if purpose == "배경":
        system += (" The images will be BACKGROUNDS for Instagram card-news posts with Korean text on top: prefer calm, simple, low-detail "
                   "scenes or textures with empty space (e.g. " + ", ".join(BG_STYLES[:8]) + "), matching the theme's mood. No people's faces.")
    else:
        system += " The images should SHOW the theme's content or a strong visual metaphor for it."
    if used:
        system += (" These queries were ALREADY used for this theme and returned images the user has seen — give 3 NEW, clearly different "
                   "angles (other objects, places, light, metaphors), not rewordings: " + "; ".join(list(used)[:15]) + ".")
    err = ""
    for attempt in (1, 2):   # Gemini 가 잠깐 바쁘면(503·429) 30초 쉬고 한 번 더
        try:
            d, who = FL.ask_json(system, f"Theme: {topic}\nAbout: {detail or '-'}", max_tokens=3000, task="reference.image")   # Gemini 2.5+ 는 생각에도 토큰을 씀 → 넉넉히
            qs = [str(q).strip() for q in (d.get("queries") or []) if str(q).strip() and str(q).strip() not in used][:3] if isinstance(d, dict) else []
            if qs:
                return {"queries": qs, "mood": d.get("mood"), "colors": d.get("colors") or [], "why": d.get("why_ko"), "by": who}
            err = "검색어가 비어 있음"
        except Exception as e:   # noqa: BLE001
            err = str(e)[:240]
        if attempt == 1:
            time.sleep(30)
    import random
    ascii_words = " ".join(re.findall(r"[A-Za-z]{3,}", f"{topic} {detail}"))[:60]
    words = _theme_words(topic)
    all_used = _used_queries()
    if purpose == "배경":   # 배경은 흔한 배경 모양만으로도 쓸 만함 — 지금까지 덜 쓴 모양부터 (모든 주제가 같은 검색어를 쓰지 않게)
        styles = sorted(BG_STYLES, key=lambda b: (all_used.get(b, 0), random.random()))
        base = ([ascii_words] if ascii_words else []) + ([f"{words[0]} {styles[0]}"] if words else []) + styles
        base = [q for q in base if q not in used] or base
        return {"queries": base[:3], "mood": None, "colors": [], "why": None, "by": None, "note": f"무료 LLM 없이 기본 배경 검색어 ({err})"}
    cand = ([ascii_words] if ascii_words else []) + [" ".join(words[i:i + 2]) for i in range(0, min(len(words), 8), 2)]
    cand = [q for q in cand if q and q not in used]
    if cand:
        return {"queries": cand[:3], "mood": None, "colors": [], "why": None, "by": None, "note": f"무료 LLM 없이 주제에 묶인 글의 영어 낱말로 ({err})"}
    raise ImageError("검색어를 만들 무료 LLM(Gemini 등)이 지금 응답하지 않습니다 — 몇 분 뒤 다시 누르거나, 주제에 영어 낱말을 함께 적어 주세요. (" + err + ")")


def _thumb_b64(path: Path) -> str:
    return base64.b64encode(path.read_bytes()).decode("ascii")


JUDGE_BATCH = 6          # 한 번에 보여 줄 그림 수 (무료 Gemini 는 분당 요청 수가 적어서, 여러 장을 한 번에 묻는다)


def _gemini() -> Optional[str]:
    from app.modules.reference import free_llm as FL
    from app.modules.chat import models as M
    if "gemini" not in FL.channels() or not FL.usable("gemini")[0]:
        return None
    mid = FL.choose("gemini")
    return None if not mid or M.cooling(mid) else mid


def judge_many(items: list[dict], topic: str, detail: str, purpose: str, notes: Optional[list] = None) -> list[Optional[dict]]:
    """Gemini(그림을 보는 무료 모델)에게 미리보기 여러 장(번호 1..n)과 주제를 함께 보여 주고 각각 이 글에 맞는지 묻는다.
    → 그림마다 {fit, reason, space, by} 또는 None(못 봄). 너무 잦다(429)고 하면 25초 쉬고 한 번 더."""
    from app.modules.reference import free_llm as FL
    from app.modules.chat import models as M, providers as P
    out: list[Optional[dict]] = [None] * len(items)
    paths = [DIR / (it.get("thumb_file") or "") for it in items]
    idx = [i for i, (it, p) in enumerate(zip(items, paths)) if it.get("thumb_file") and p.exists()]
    notes = notes if notes is not None else []
    mid = _gemini()
    if idx and not mid and "gemini" in FL.channels() and FL.usable("gemini")[0]:   # 잠깐 쉬는 중이면(바쁨·잦음) 한 번 기다려 봄
        time.sleep(45)
        mid = _gemini()
    if not idx or not mid:
        if idx:
            notes.append("Gemini 를 쓸 수 없음 (키가 없거나 그 모델이 쉬는 중)")
        return out
    use = "배경(위에 한국어 글자를 얹음)" if purpose == "배경" else "글의 내용을 보여 주는 그림"
    for k in range(0, len(idx), JUDGE_BATCH):
        part = idx[k:k + JUDGE_BATCH]
        ask = (f"아래 그림 {len(part)}장(차례로 1~{len(part)}번)을 인스타그램 카드뉴스의 {use}으로 쓰려 합니다. "
               f"글의 주제: '{topic}'" + (f" — {detail[:300]}" if detail else "") + ". "
               "그림마다 JSON 으로만 답하세요: {\"items\": [{\"n\": 번호, \"fit\": 0~10 정수(이 주제·분위기와 얼마나 맞나), "
               "\"reason\": \"한국어 한 문장\", \"space\": \"글자를 얹을 빈 자리: 위/가운데/아래/없음\", "
               "\"text_in_image\": true/false(그림 안에 글자·로고·워터마크가 있나), "
               "\"ai_like\": true/false(실제로 찍은 사진이 아니라 AI 가 만든 그림 같은가 — 지나치게 매끈한 피부·비현실적 조명·뭉개진 손가락이나 글자·"
               "일러스트풍 합성)}]}")
        content: list[dict] = [{"type": "text", "text": ask}]
        for j, i in enumerate(part, 1):
            content.append({"type": "text", "text": f"{j}번"})
            content.append({"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{_thumb_b64(paths[i])}"}})
        msgs = [{"role": "user", "content": content}]
        r = None
        for attempt in (1, 2):
            try:
                r = FL.chat("gemini", mid, msgs, 2500 + 300 * len(part), timeout_s=120, json_mode=True)   # 생각 토큰 몫까지
                break
            except P.ProviderError as e:
                sw = P.switch_reason(e.status, str(e))
                if attempt == 1 and e.status == 429 and "per-day" not in str(e).lower() and "하루" not in str(e):
                    time.sleep(25)
                    continue
                if sw:
                    M.cool(mid, sw[1], sw[0])
                notes.append(f"Gemini 오류: {str(e)[:200]}")
                return out
            except Exception as e:   # noqa: BLE001 — 연결 끊김 등: 한 번 쉬고 다시, 그래도 안 되면 점수 없이 저장하고 나중에 [다시 보기]
                if attempt == 1:
                    time.sleep(25)
                    continue
                notes.append(f"Gemini 연결 오류: {type(e).__name__}: {str(e)[:160]}")
                return out
        try:
            d = FL._json_from((r or {}).get("text") or "")
            rows = d.get("items") if isinstance(d, dict) else None
            if rows is None and isinstance(d, dict) and "fit" in d:
                rows = [{**d, "n": 1}]
        except ValueError as e:
            rows = None
            notes.append(f"Gemini 답이 JSON 이 아님 ({e}): {((r or {}).get('text') or '')[:120]}")
        for row in rows or []:
            try:
                j = int(row.get("n")) - 1
                fit = float(row.get("fit"))
            except (TypeError, ValueError, AttributeError):
                continue
            if not 0 <= j < len(part):
                continue
            if row.get("text_in_image") is True:   # 글자·로고가 든 그림은 카드뉴스에 쓰기 어렵다
                fit = min(fit, 4.0)
            ai = row.get("ai_like") is True
            if ai:   # AI 가 만든 그림 같으면 카드뉴스에 쓰지 않음 (v32)
                fit = min(fit, 1.0)
            out[part[j]] = {"fit": max(0.0, min(fit, 10.0)), "reason": ("AI 생성 그림 같음 — " if ai else "") + str(row.get("reason") or "")[:300],
                            "space": str(row.get("space") or "")[:20], "by": M.who_for(f"gemini:{mid}"), "ai_like": 1 if ai else 0}
        if k + JUDGE_BATCH < len(idx):
            time.sleep(12)   # 무료 한도(분당 요청·토큰)를 넘지 않게
    return out


def judge(item: dict, topic: str, detail: str, purpose: str, notes: Optional[list] = None) -> Optional[dict]:
    return judge_many([item], topic, detail, purpose, notes)[0]


# ---------------------------------------------------------------- 모으기

def _fetch_thumb(url: str) -> Optional[tuple[str, bytes, Optional[str]]]:
    """미리보기를 받아 (파일 이름 = 내용 sha256, 내용, 지문). 아직 저장하지 않음."""
    if not url:
        return None
    try:
        data = _get(url, timeout=25)
    except ImageError:
        return None
    if len(data) < 800 or len(data) > 4_000_000:
        return None
    return hashlib.sha256(data).hexdigest()[:24] + ".jpg", data, dhash(data)


def _save_thumb(url: str, got: Optional[tuple] = None) -> Optional[str]:
    got = got or _fetch_thumb(url)
    if not got:
        return None
    name, data, _h = got
    DIR.mkdir(parents=True, exist_ok=True)
    p = DIR / name
    if not p.exists():
        try:   # 크면 640px 로 줄임 (Pillow 가 없으면 그대로)
            from PIL import Image
            import io
            im = Image.open(io.BytesIO(data)).convert("RGB")
            im.thumbnail((640, 640))
            im.save(p, "JPEG", quality=82)
        except Exception:   # noqa: BLE001
            p.write_bytes(data)
    return name


SEARCH_BUDGET_S = 150    # 찾기·미리보기 받기에 쓰는 최대 시간 (그 뒤 Gemini 보기)


def collect(topic: str, purpose: str = "내용", aspect: str = "4:5", detail: str = "", theme_id: Optional[int] = None,
            per_query: int = 8, judge_top: int = 18, progress=None, queries: Optional[list] = None) -> dict:
    """progress(글): 화면에 지금 단계를 알림 (v29.5.1 — 오래 걸려 '안 돈다'고 보이던 것)."""
    say = progress or (lambda _t: None)
    topic = (topic or "").strip()
    if not topic:
        raise ImageError("주제(또는 글 내용)를 적어 주세요")
    if purpose not in PURPOSES:
        raise ImageError(f"용도는 {list(PURPOSES)} 중 하나")
    if aspect not in ASPECTS:
        raise ImageError(f"비율은 {list(ASPECTS)} 중 하나")
    if theme_id and not detail:
        th = _q("SELECT name, description FROM ref_themes WHERE id = ?", (theme_id,))
        if th:
            detail = th[0].get("description") or ""
    _conn().close()   # 지문 칸·예전 중복 정리 (처음 한 번)
    if queries:   # v32 카드뉴스 자료: Gemini 가 이미 고른 영어 검색어(실제 사진용)
        qs = {"queries": [str(q) for q in queries][:6], "mood": "", "colors": [], "why_ko": "자료의 분위기 검색어"}
    else:
        say("① 검색어 만드는 중 (무료 LLM)")
        qs = make_queries(topic, detail, purpose)
    from concurrent.futures import ThreadPoolExecutor
    t0 = time.monotonic()
    want = per_query * 3
    seen = seen_sets()                    # 지금까지 모은 모든 그림 — 다시 받지 않음
    keys, files, hashes = set(seen["keys"]), set(seen["files"]), list(seen["hashes"])
    errors: list[str] = []
    found = skipped = pages_used = 0
    keep: list[dict] = []
    ready = [x for x in sources() if x["ready"]]
    for page in range(1, MAX_PAGES + 1):   # 새 그림이 모자라면 다음 쪽으로
        got_any = False
        if time.monotonic() - t0 > SEARCH_BUDGET_S:
            errors.append(f"찾기 시간({SEARCH_BUDGET_S}초)을 넘겨 {len(keep)}장에서 멈춤")
            break
        for s in ready:
            for q in qs["queries"]:
                if len(keep) >= want or time.monotonic() - t0 > SEARCH_BUDGET_S:
                    break
                say(f"② 찾는 중 — {s['name']} {page}쪽 '{q}' · 새 그림 {len(keep)}/{want}장 · 이미 모은 것 {skipped}장 건너뜀")
                try:
                    batch = SEARCH[s["name"]](q, aspect, per_query, page)
                except (ImageError, KeyError, ValueError) as e:
                    if page == 1:
                        errors.append(f"{s['name']}: {str(e)[:160]}")
                    continue
                finally:
                    time.sleep(0.4)
                fresh = []
                for it in batch:
                    if not (it.get("source_id") and it.get("thumb_url")):
                        continue
                    got_any = True
                    found += 1
                    if looks_ai(it):   # AI 생성 표시가 있는 그림은 받지 않음
                        skipped += 1
                        continue
                    k = (it["source"], str(it["source_id"]))
                    if k in keys:
                        skipped += 1
                        continue
                    keys.add(k)
                    fresh.append(it)
                with ThreadPoolExecutor(max_workers=6) as ex:   # 미리보기는 한꺼번에 받음 (한 장씩이면 몇 분)
                    thumbs = list(ex.map(lambda it: _fetch_thumb(it["thumb_url"]), fresh))
                for it, t in zip(fresh, thumbs):
                    if not t:
                        continue
                    if t[0] in files or _near(t[2], hashes):   # 같은 파일 또는 거의 같은 그림 (다른 곳·다른 크기로 올라온 같은 사진)
                        skipped += 1
                        continue
                    files.add(t[0])
                    if t[2]:
                        hashes.append(t[2])
                    it["query"] = q
                    it["thumb_file"] = _save_thumb(it["thumb_url"], t)
                    it["phash"] = t[2]
                    keep.append(it)
                    if len(keep) >= want:
                        break
        pages_used = page
        if len(keep) >= want or not got_any:
            break
    say(f"③ Gemini 가 그림 {min(len(keep), judge_top)}장을 보는 중 (6장씩, 한 번에 30초 안팎)")
    js = judge_many(keep[:judge_top], topic, detail, purpose, errors) + [None] * max(0, len(keep) - judge_top)
    saved = judged = 0
    for it, j in zip(keep, js):
        if j:
            judged += 1
        _x("INSERT OR IGNORE INTO ref_images (source, source_id, topic, theme_id, purpose, query, title, page_url, image_url, thumb_url, width, height, "
           "creator, license, license_url, attribution, tags, thumb_file, fit, fit_reason, fit_space, fit_by, phash, ai_like) VALUES "
           "(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
           (it["source"], str(it["source_id"]), topic, theme_id, purpose, it.get("query"), (it.get("title") or "")[:300], it.get("page_url"),
            it.get("image_url"), it.get("thumb_url"), it.get("width"), it.get("height"), (it.get("creator") or "")[:200], it.get("license"),
            it.get("license_url"), (it.get("attribution") or "")[:500], json.dumps(it.get("tags") or [], ensure_ascii=False),
            it["thumb_file"], j["fit"] if j else None, j["reason"] if j else None, j["space"] if j else None, j["by"] if j else None,
            it.get("phash"), (j or {}).get("ai_like")))
        saved += 1
    return {"topic": topic, "purpose": purpose, "aspect": aspect, "queries": qs, "found": found, "saved": saved, "judged": judged,
            "skipped_seen": skipped, "pages": pages_used,
            "errors": errors[:10], "sources": [s["name"] for s in sources() if s["ready"]]}


def rejudge(image_id: int) -> dict:
    r = get(image_id)
    detail = ""
    if r.get("theme_id"):
        th = _q("SELECT description FROM ref_themes WHERE id = ?", (r["theme_id"],))
        detail = (th[0].get("description") or "") if th else ""
    notes: list = []
    j = judge(r, r["topic"], detail, r["purpose"], notes)
    if not j:
        raise ImageError("Gemini(무료) 가 이 그림을 보지 못했습니다 — " + ("; ".join(notes) or "답에 점수가 없음"))
    _x("UPDATE ref_images SET fit = ?, fit_reason = ?, fit_space = ?, fit_by = ?, ai_like = ? WHERE id = ?",
       (j["fit"], j["reason"], j["space"], j["by"], j.get("ai_like"), image_id))
    return get(image_id)


def judge_missing(topic: str, purpose: str, limit: int = 18) -> dict:
    """점수가 없는 그림(Gemini 가 그때 못 봤던 것)을 다시 보게 한다 — 6장씩."""
    rows = _q("SELECT * FROM ref_images WHERE topic = ? AND purpose = ? AND fit IS NULL AND state != '버림' ORDER BY id LIMIT ?", (topic, purpose, limit))
    detail = ""
    tid = next((r["theme_id"] for r in rows if r.get("theme_id")), None)
    if tid:
        th = _q("SELECT description FROM ref_themes WHERE id = ?", (tid,))
        detail = (th[0].get("description") or "") if th else ""
    notes: list = []
    js = judge_many(rows, topic, detail, purpose, notes)
    n = 0
    for r, j in zip(rows, js):
        if j:
            n += 1
            _x("UPDATE ref_images SET fit = ?, fit_reason = ?, fit_space = ?, fit_by = ?, ai_like = ? WHERE id = ?",
               (j["fit"], j["reason"], j["space"], j["by"], j.get("ai_like"), r["id"]))
    return {"topic": topic, "purpose": purpose, "queries": {}, "found": len(rows), "saved": 0, "judged": n, "errors": notes[:10], "kind": "다시 보기"}


# ---------------------------------------------------------------- 읽기 · 고르기

def _row(r: dict) -> dict:
    r["tags"] = json.loads(r.get("tags") or "[]")
    r["license_note"] = LICENSE_NOTE.get((r.get("license") or "").lower(), r.get("license") or "")
    return r


def get(image_id: int) -> dict:
    r = _q("SELECT * FROM ref_images WHERE id = ?", (image_id,))
    if not r:
        raise ImageNotFound(f"이미지 #{image_id} 가 없습니다")
    return _row(r[0])


def listing(topic: Optional[str] = None, purpose: Optional[str] = None, state: Optional[str] = None, limit: int = 120) -> dict:
    where, params = [], []
    if topic:
        where.append("topic = ?"); params.append(topic)
    if purpose:
        where.append("purpose = ?"); params.append(purpose)
    if state:
        where.append("state = ?"); params.append(state)
    else:
        where.append("state != '버림'")
    rows = _q("SELECT * FROM ref_images" + (" WHERE " + " AND ".join(where) if where else "")
              + " ORDER BY (state = '채택') DESC, COALESCE(fit, -1) DESC, id DESC LIMIT ?", (*params, limit))
    topics = _q("SELECT topic, purpose, COUNT(*) AS n, SUM(state = '채택') AS picked, MAX(created_at) AS at FROM ref_images "
                "WHERE state != '버림' GROUP BY topic, purpose ORDER BY at DESC LIMIT 80")
    themes = _q("SELECT id, name, description FROM ref_themes ORDER BY name") if _q("SELECT name FROM sqlite_master WHERE name = 'ref_themes'") else []
    return {"items": [_row(r) for r in rows], "topics": topics, "themes": themes, "sources": sources(), "purposes": PURPOSES,
            "aspects": list(ASPECTS), "bg_styles": BG_STYLES, "licenses": LICENSE_NOTE}


def set_state(image_id: int, state: str) -> dict:
    if state not in ("후보", "채택", "버림"):
        raise ImageError("상태는 후보·채택·버림 중 하나")
    r = get(image_id)
    _x("UPDATE ref_images SET state = ? WHERE id = ?", (state, image_id))
    if state == "채택" and r.get("image_url"):   # 채택하면 원본도 받아 둠 (나중에 링크가 막혀도 쓰게)
        try:
            data = _get(r["image_url"], timeout=40)
            if 1000 < len(data) < 25_000_000:
                (DIR / "picked").mkdir(parents=True, exist_ok=True)
                ext = ".png" if data[:4] == b"\x89PNG" else ".jpg"
                (DIR / "picked" / f"{image_id}_{r['source']}{ext}").write_bytes(data)
        except ImageError:
            pass
    return get(image_id)


def thumb_path(image_id: int) -> Optional[Path]:
    r = get(image_id)
    p = DIR / (r.get("thumb_file") or "")
    return p if r.get("thumb_file") and p.exists() else None


def original_path(image_id: int) -> Optional[Path]:
    ps = sorted((DIR / "picked").glob(f"{image_id}_*")) if (DIR / "picked").exists() else []
    return ps[0] if ps else None


# ---------------------------------------------------------------- 하루 한 번 (영어 에세이 공장 run_day 끝)

def daily(n_themes: int = 2) -> dict:
    """이미지가 적은 주제 n 개에 '내용'·'배경' 이미지를 채운다."""
    if not _q("SELECT name FROM sqlite_master WHERE name = 'ref_themes'"):
        return {"skipped": "주제 색인이 없음"}
    themes = _q("SELECT t.id, t.name, t.description, (SELECT COUNT(*) FROM ref_images i WHERE i.theme_id = t.id AND i.state != '버림') AS n "
                "FROM ref_themes t ORDER BY n, t.id LIMIT ?", (n_themes,))
    done = []
    for t in themes:
        for purpose in ("내용", "배경"):
            try:
                r = collect(t["name"], purpose, "4:5", t.get("description") or "", t["id"], per_query=6, judge_top=8)
                done.append({"theme": t["name"], "purpose": purpose, "saved": r["saved"], "judged": r["judged"], "errors": r["errors"][:2]})
            except ImageError as e:
                done.append({"theme": t["name"], "purpose": purpose, "error": str(e)[:200]})
    return {"done": done}
