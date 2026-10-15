"""릴스 영상 (v32.5, 병철 요청 2026-10-15 '릴스도 만들 수 있도록 영화를 대표할 짧은 영상도 준비해줘').

생각:
- 재료 = 그 자료의 공식 예고편·곡 영상(유튜브). 자료가 모은 장면 그림의 영상 + '예고편 더 찾기'(유튜브 검색) + 병철이 붙여 넣은 주소.
- 대표 장면 고르기: Gemini 가 예고편을 직접 보고(유튜브 주소를 그대로 넘김) 5~15초짜리 구간 3~5개를 고르고 왜 대표인지 적음.
  병철은 화면에서 유튜브 미리 보기(그 구간만 재생)로 확인하고 시작·끝 초를 고쳐 만든다.
- 만들기: 노트북 서버가 yt-dlp 로 그 구간만 받고 → ffmpeg(imageio-ffmpeg 가 함께 깔림)로 세로 1080×1920·30fps 로.
  '전체 보이기' = 흐린 같은 영상을 깔고 가운데에 원래 비율 그대로(시네마스코프도 잘리지 않음), '꽉 채우기' = 가운데를 잘라 화면 가득.
  글은 카드뉴스와 같은 글꼴·크기·정렬·색으로 상단·중단·하단에 얹음(인스타 화면의 위·아래 버튼 자리를 피해서). 소리는 끄기(인스타 앱 음악을 붙일 때)·켜기.
- 예고편은 배급사 저작물이다. 출처 줄을 영상 아래에 작게 남기고, 올리기 전 쓸 수 있는 범위는 병철이 확인한다.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from app.core.db import DATA_DIR, get_conn

OUT = Path(DATA_DIR) / "reels"
RW, RH = 1080, 1920
MAX_SEC = 60
SAFE_TOP, SAFE_BOTTOM = 230, 420   # 인스타 릴스 화면에서 위(계정·소리)·아래(캡션·버튼)가 덮는 자리

SCHEMA = """
CREATE TABLE IF NOT EXISTS ref_filmpost_reels (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    fid        INTEGER NOT NULL,          -- ref_filmposts.id
    video_id   TEXT NOT NULL,
    title      TEXT,
    channel    TEXT,
    start_s    REAL NOT NULL,
    end_s      REAL NOT NULL,
    opts       TEXT,                      -- JSON {mode, mute, fade, credit, font, head_size, body_size, color, align, top_head…bot_body}
    state      TEXT NOT NULL DEFAULT '대기',   -- 대기 · 만드는 중 · 완료 · 실패
    file       TEXT,
    error      TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    done_at    TEXT
);
CREATE INDEX IF NOT EXISTS ref_filmpost_reels_fid ON ref_filmpost_reels(fid, id);
CREATE TABLE IF NOT EXISTS ref_reel_hints (
    fid        INTEGER NOT NULL,
    video_id   TEXT NOT NULL,
    hints      TEXT,                      -- JSON [{start, end, what, why}]
    state      TEXT,                      -- 찾는 중 · 완료 · 실패
    error      TEXT,
    model      TEXT,
    at         TEXT,
    PRIMARY KEY (fid, video_id)
);
"""

_LOCK = threading.Lock()   # 영상은 한 번에 하나씩 (노트북이 버거워하지 않게)


class ReelError(ValueError):
    pass


def _conn():
    c = get_conn()
    c.executescript(SCHEMA)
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
            return c.execute(sql, params).lastrowid
    finally:
        c.close()


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def secs(v: Any) -> float:
    """'1:23' · '83' · '1:02:03' · 83.5 → 초."""
    if isinstance(v, (int, float)):
        return float(v)
    t = str(v or "").strip()
    if not t:
        raise ReelError("시간을 적어 주세요")
    parts = t.split(":")
    try:
        n = 0.0
        for p in parts:
            n = n * 60 + float(p)
        return n
    except ValueError:
        raise ReelError(f"시간 '{t}' 을 읽지 못했습니다 (예: 1:23 또는 83)") from None


def _vid(url_or_id: str) -> str:
    s = (url_or_id or "").strip()
    m = re.search(r"(?:v=|youtu\.be/|shorts/|embed/)([A-Za-z0-9_-]{11})", s)
    if m:
        return m.group(1)
    if re.fullmatch(r"[A-Za-z0-9_-]{11}", s):
        return s
    raise ReelError("유튜브 주소를 알아보지 못했습니다")


# ---------------------------------------------------------------- 재료 영상

def sources(fid: int) -> list[dict]:
    """이 자료의 예고편·곡 영상 (모은 장면 그림이 나온 영상)."""
    from app.modules.reference import filmpost
    p = filmpost.get(fid)
    out, seen = [], set()
    for im in p.get("images") or []:
        u = im.get("page_url") or ""
        if "youtube.com" not in u and "youtu.be" not in u:
            continue
        try:
            v = _vid(u)
        except ReelError:
            continue
        if v in seen:
            continue
        seen.add(v)
        t = re.sub(r"\s*—\s*장면\s*\d+$", "", im.get("title") or "")
        out.append({"video_id": v, "title": t, "channel": (im.get("credit") or "").split("—")[0].strip(), "kind": im.get("kind"),
                    "thumb": f"https://i.ytimg.com/vi/{v}/hqdefault.jpg", "url": f"https://www.youtube.com/watch?v={v}"})
    for e in (p.get("research") or {}).get("reel_sources") or []:   # 더 찾은 것·붙여 넣은 것
        if e.get("video_id") not in seen:
            seen.add(e["video_id"])
            out.append(e)
    return out


def find_more(fid: int) -> list[dict]:
    """유튜브에서 공식 예고편(영화)·뮤직비디오/라이브(음악)를 더 찾아 재료에 더함."""
    from app.modules.reference import filmpost
    p = filmpost.get(fid)
    music = (p.get("seed_kind") or "영화") == "음악"
    f = p.get("film") or {}
    q = (f"{filmpost._seed_artist(p)} {p['film_title']} MV" if music
         else f"{p['film_title']} {f.get('original_title') or ''} 예고편".strip())
    hits = filmpost.yt_search(q, 12)
    nt = filmpost._norm(p["film_title"])
    keep = [h for h in hits if h.get("minutes") and h["minutes"] <= (8 if music else 5) and nt in filmpost._norm(h["title"])
            and not re.search(r"리뷰|해석|결말|reaction|반응|요약|몰아보기", h["title"], re.I)]
    have = {s["video_id"] for s in sources(fid)}
    r0 = p.get("research") or {}
    extra = r0.get("reel_sources") or []
    for h in keep[:6]:
        if h["video_id"] not in have:
            extra.append({"video_id": h["video_id"], "title": h["title"], "channel": h.get("channel"), "kind": "찾은 영상",
                          "thumb": f"https://i.ytimg.com/vi/{h['video_id']}/hqdefault.jpg", "url": h["url"], "minutes": h.get("minutes")})
    filmpost._set(fid, research={**r0, "reel_sources": extra})
    return sources(fid)


def add_source(fid: int, url: str) -> list[dict]:
    """병철이 붙여 넣은 유튜브 주소를 재료로."""
    from app.modules.reference import filmpost
    v = _vid(url)
    p = filmpost.get(fid)
    r0 = p.get("research") or {}
    extra = [e for e in (r0.get("reel_sources") or []) if e.get("video_id") != v]
    title, channel = v, ""
    try:
        import httpx
        j = httpx.get("https://www.youtube.com/oembed", params={"url": f"https://www.youtube.com/watch?v={v}", "format": "json"}, timeout=15).json()
        title, channel = j.get("title") or v, j.get("author_name") or ""
    except Exception:   # noqa: BLE001
        pass
    extra.append({"video_id": v, "title": title, "channel": channel, "kind": "붙여 넣음", "thumb": f"https://i.ytimg.com/vi/{v}/hqdefault.jpg",
                  "url": f"https://www.youtube.com/watch?v={v}"})
    filmpost._set(fid, research={**r0, "reel_sources": extra})
    return sources(fid)


# ---------------------------------------------------------------- 대표 장면 (Gemini 가 예고편을 직접 봄)

HINT_PROMPT = """이 영상은 {what}이다. 병철이 인스타그램 릴스(세로 영상)로 쓸, 이 작품을 가장 잘 대표하는 짧은 구간을 고른다.
{rules}

작품: {title}
생각할 거리: {qs}

할 일: 영상을 처음부터 끝까지 보고, 5~15초짜리 구간 4개를 고른다.
- 글자(자막·제목 카드·배급사 로고·관람 등급 화면)가 크게 나오는 구간은 피한다.
- 장면이 바뀌는 지점에서 시작·끝나게(말이 중간에 잘리지 않게). 결말을 드러내는 장면은 spoiler 를 true 로.
- 서로 다른 분위기로: 가장 상징적인 이미지 하나, 인물의 감정이 드러나는 순간 하나, 움직임이 큰 장면 하나, 조용한 여백 하나.
JSON 하나로만 답하라:
{{"hints": [{{"start": "0:42", "end": "0:51", "what": "무엇이 보이나 (한 문장)", "why": "왜 이 작품을 대표하나 (한 문장)", "mood": "", "spoiler": false}}]}}"""


def hints(fid: int, video_id: str) -> dict:
    r = _q("SELECT * FROM ref_reel_hints WHERE fid = ? AND video_id = ?", (fid, video_id))
    if not r:
        return {"state": None, "hints": []}
    h = r[0]
    return {"state": h["state"], "hints": json.loads(h["hints"] or "[]"), "error": h.get("error"), "model": h.get("model"), "at": h.get("at")}


def suggest(fid: int, video_id: str) -> dict:
    """뒤에서 Gemini 가 대표 장면을 고름 (1~2분)."""
    _vid(video_id)
    _x("INSERT INTO ref_reel_hints (fid, video_id, state, at) VALUES (?, ?, '찾는 중', ?) "
       "ON CONFLICT(fid, video_id) DO UPDATE SET state = '찾는 중', error = NULL, at = excluded.at", (fid, video_id, _now()))
    threading.Thread(target=_suggest_run, args=(fid, video_id), daemon=True, name=f"reel-hint-{video_id}").start()
    return {"state": "찾는 중"}


def _suggest_run(fid: int, video_id: str) -> None:
    from app.modules.reference import filmpost
    try:
        p = filmpost.get(fid)
        music = (p.get("seed_kind") or "영화") == "음악"
        qs = " / ".join(q.get("q") or "" for q in (p.get("questions") or [])[:3]) or "(없음)"
        prompt = HINT_PROMPT.format(what="노래의 뮤직비디오(또는 라이브 영상)" if music else "영화의 공식 예고편", rules=filmpost.rules_text(short=True),
                                    title=f"{p['film_title']} ({p.get('film_year') or ''})", qs=qs)
        data, use = filmpost.ask(prompt, search=False, max_tokens=4000,
                                 parts=[{"file_data": {"file_uri": f"https://www.youtube.com/watch?v={video_id}"}}])
        out = []
        for h in (data or {}).get("hints") or []:
            try:
                a, b = secs(h.get("start")), secs(h.get("end"))
            except ReelError:
                continue
            if b - a < 2 or b - a > MAX_SEC:
                continue
            out.append({"start": round(a, 1), "end": round(b, 1), "what": h.get("what") or "", "why": h.get("why") or "",
                        "mood": h.get("mood") or "", "spoiler": bool(h.get("spoiler"))})
        if not out:
            raise ReelError("쓸 만한 구간을 받지 못했습니다")
        _x("UPDATE ref_reel_hints SET hints = ?, state = '완료', model = ?, at = ? WHERE fid = ? AND video_id = ?",
           (json.dumps(out, ensure_ascii=False), use.get("model"), _now(), fid, video_id))
    except Exception as e:   # noqa: BLE001
        _x("UPDATE ref_reel_hints SET state = '실패', error = ?, at = ? WHERE fid = ? AND video_id = ?", (str(e)[:400], _now(), fid, video_id))


# ---------------------------------------------------------------- 만들기

def _ffmpeg() -> str:
    """ffmpeg 실행 파일. imageio-ffmpeg 의 파일 이름(ffmpeg-win-x86_64-v7.1.exe)은 yt-dlp 가 알아보지 못해 data/bin/ffmpeg(.exe) 로 한 번 복사."""
    try:
        import os
        import imageio_ffmpeg
        src = Path(imageio_ffmpeg.get_ffmpeg_exe())
        dst = Path(DATA_DIR) / "bin" / ("ffmpeg.exe" if os.name == "nt" else "ffmpeg")
        if not dst.exists() or dst.stat().st_size != src.stat().st_size:
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
            if os.name != "nt":
                dst.chmod(0o755)
        if str(dst.parent) not in os.environ.get("PATH", "").split(os.pathsep):   # yt-dlp 의 '구간만 받기' 검사는 PATH 에서 찾음
            os.environ["PATH"] = str(dst.parent) + os.pathsep + os.environ.get("PATH", "")
        return str(dst)
    except Exception:   # noqa: BLE001
        exe = shutil.which("ffmpeg")
        if exe:
            return exe
    raise ReelError("ffmpeg 을 찾지 못했습니다 — [업데이트 적용]을 한 번 눌러 패키지(imageio-ffmpeg)를 깔아 주세요")


def text_layer(opts: dict, credit: str = "") -> "Any":
    """세로 영상 위에 얹을 투명 그림 (상단·중단·하단 글 + 아래 작은 출처)."""
    from PIL import Image, ImageDraw
    from app.modules.reference import cardnews as C
    im = Image.new("RGBA", (RW, RH), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    sh = C.SIZES.get(opts.get("head_size") or "보통", 1.0)
    sb = C.SIZES.get(opts.get("body_size") or "보통", 1.0)
    color = C.COLORS.get(opts.get("color") or "흰색", (255, 255, 255))
    dark = sum(color) < 200
    font = opts.get("font") or ""
    custom = font if font not in ("", "고딕", "명조") else None
    fk_head = ("id:" + custom) if custom else ("serif" if font == "명조" else "bold")
    fk_body = ("id:" + custom) if custom else ("serif" if font == "명조" else "regular")
    align = {"왼쪽": "left", "가운데": "center", "오른쪽": "right"}.get(opts.get("align") or "가운데", "center")
    x, width = 80, RW - 160
    slots = {k: ((opts.get(f"{e}_head") or "").strip(), (opts.get(f"{e}_body") or "").strip()) for k, e in C.SLOTS}
    slots = {k: v for k, v in slots.items() if v[0] or v[1]}
    room = (RH - SAFE_TOP - SAFE_BOTTOM) // max(1, len(slots)) - 30
    for k, (head, body) in slots.items():
        hl, hf, hlh = C._block(d, head, fk_head, int(66 * sh), width, int(room * 0.6) if body else room, 22, 1.28) if head else ([], None, 0)
        gap = int(24 * max(sh, sb) ** 0.5) if hl and body else 0
        bl, bf, blh = C._block(d, body, fk_body, int(42 * sb), width, max(60, room - len(hl) * hlh - gap), 20, 1.6) if body else ([], None, 0)
        total = len(hl) * hlh + gap + len(bl) * blh
        y = {"위": SAFE_TOP, "가운데": (RH - total) // 2, "아래": RH - SAFE_BOTTOM - total}[k]
        if opts.get("band", True):   # 글 뒤를 살짝 어둡게(밝은 글씨) / 밝게(검은 글씨) 깔아 읽히게
            band = Image.new("RGBA", (RW, total + 80), (255, 255, 255, 120) if dark else (0, 0, 0, 105))
            im.alpha_composite(band, (0, max(0, y - 40)))
            d = ImageDraw.Draw(im)
        if hl:
            y = C._draw_lines(d, hl, hf, hlh, x, y, fill=color + (255,), align=align, width=width, shadow=not dark)
        if bl:
            C._draw_lines(d, bl, bf, blh, x, y + gap, fill=color + (255,), align=align, width=width, shadow=not dark)
    if credit and opts.get("credit", True):
        fs = C._font("regular", 24)
        c = credit if d.textlength(credit, font=fs) < RW - 160 else credit[:50] + "…"
        d.text((x, RH - SAFE_BOTTOM + 40), c, font=fs, fill=(230, 230, 230, 210))
    return im


def make(fid: int, video_id: str, start: Any, end: Any, opts: Optional[dict] = None) -> dict:
    """릴스 하나를 뒤에서 만듦 → 표에 '대기'로 넣고 바로 돌아옴."""
    from app.modules.reference import filmpost
    filmpost.get(fid)
    video_id = _vid(video_id)
    a, b = secs(start), secs(end)
    if b <= a:
        raise ReelError("끝이 시작보다 뒤여야 합니다")
    if b - a > MAX_SEC:
        raise ReelError(f"릴스 한 편은 {MAX_SEC}초까지로 해 주세요")
    src = next((s for s in sources(fid) if s["video_id"] == video_id), {"title": video_id, "channel": ""})
    o = {k: v for k, v in (opts or {}).items() if k in OPT_KEYS}
    rid = _x("INSERT INTO ref_filmpost_reels (fid, video_id, title, channel, start_s, end_s, opts) VALUES (?, ?, ?, ?, ?, ?, ?)",
             (fid, video_id, src.get("title"), src.get("channel"), a, b, json.dumps(o, ensure_ascii=False)))
    threading.Thread(target=_run, args=(rid,), daemon=True, name=f"reel-{rid}").start()
    return get(rid)


OPT_KEYS = ("mode", "mute", "fade", "credit", "band", "font", "head_size", "body_size", "color", "align",
            "top_head", "top_body", "mid_head", "mid_body", "bot_head", "bot_body", "speed")


def _run(rid: int) -> None:
    with _LOCK:
        r = _q("SELECT * FROM ref_filmpost_reels WHERE id = ?", (rid,))
        if not r:
            return
        r = r[0]
        _x("UPDATE ref_filmpost_reels SET state = '만드는 중', error = NULL WHERE id = ?", (rid,))
        try:
            name = _build(r)
            _x("UPDATE ref_filmpost_reels SET state = '완료', file = ?, done_at = ? WHERE id = ?", (name, _now(), rid))
        except Exception as e:   # noqa: BLE001
            _x("UPDATE ref_filmpost_reels SET state = '실패', error = ? WHERE id = ?", (str(e)[:500], rid))


def _download(video_id: str, a: float, b: float, work: Path) -> Path:
    """yt-dlp 로 그 구간(앞뒤 1초 여유)만 받음."""
    try:
        import yt_dlp
        from yt_dlp.utils import download_range_func
    except ImportError:
        raise ReelError("yt-dlp 가 없습니다 — [업데이트 적용]을 한 번 눌러 패키지를 깔아 주세요") from None
    lo, hi = max(0.0, a - 1.0), b + 1.0
    opts = {"format": "bv*[height<=1080][ext=mp4]+ba[ext=m4a]/b[height<=1080][ext=mp4]/bv*[height<=1080]+ba/b",
            "outtmpl": str(work / "src.%(format_id)s.%(ext)s"), "download_ranges": download_range_func(None, [(lo, hi)]),
            "force_keyframes_at_cuts": True, "ffmpeg_location": _ffmpeg(), "merge_output_format": "mp4",
            "quiet": True, "no_warnings": True, "noprogress": True, "noplaylist": True}
    url = f"https://www.youtube.com/watch?v={video_id}"
    try:   # 유튜브는 이제 영상 주소를 풀 때 자바스크립트가 필요 — pip 'deno' 가 실행기를 함께 깔아 줌 (yt-dlp[default] 의 풀이 스크립트와 함께)
        import deno
        opts["js_runtimes"] = {"deno": {"path": deno.find_deno_bin()}}
    except Exception:   # noqa: BLE001
        pass
    def video_file():
        for f in sorted(work.glob("src*"), key=lambda p: p.stat().st_size, reverse=True):
            if f.suffix.lower() in (".part", ".ytdl"):
                continue
            pr = subprocess.run([_ffmpeg(), "-nostdin", "-hide_banner", "-i", str(f)], capture_output=True, text=True, encoding="utf-8",
                                errors="replace", stdin=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            if "Video:" in (pr.stderr or ""):
                return f
        return None

    tries = [({}, opts["format"]), ({}, "bv*[vcodec!=none][height<=1080]+ba/b[vcodec!=none]"),
             ({"extractor_args": {"youtube": {"player_client": ["tv", "web_safari"]}}}, "bv*[height<=1080]+ba/b"),
             ({"extractor_args": {"youtube": {"player_client": ["android_vr"]}}}, "bv*[height<=1080]+ba/b"),
             ({"extractor_args": {"youtube": {"player_client": ["mweb"]}}}, "18/b")]
    errs = []
    for extra, fmt in tries:   # 형식·접속 방식을 바꿔 가며 (유튜브 쪽 변화에 견디게)
        try:
            with yt_dlp.YoutubeDL({**opts, **extra, "format": fmt}) as y:
                y.download([url])
            if video_file():
                break
            errs.append(f"{fmt}: 영상 없이 소리만 받음")
        except Exception as e:   # noqa: BLE001
            errs.append(re.sub(r"^ERROR:\s*", "", str(e))[:140])
        for f in work.glob("src*"):
            f.unlink(missing_ok=True)
    else:
        raise ReelError("유튜브에서 받지 못했습니다 — " + " / ".join(dict.fromkeys(errs))[:400] + " (pip install -U yt-dlp 로 올리면 풀릴 때가 많음)")
    got = video_file()
    if not got:
        raise ReelError("받은 영상 파일이 없습니다")
    return got


def _build(r: dict) -> str:
    opts = json.loads(r.get("opts") or "{}")
    a, b = float(r["start_s"]), float(r["end_s"])
    dur = b - a
    work = OUT / str(r["fid"]) / f"work_{r['id']}"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True, exist_ok=True)
    try:
        src = _download(r["video_id"], a, b, work)
        credit = f"영상: {r.get('channel') or '유튜브'} — {r.get('title') or ''}".strip(" —")
        layer = text_layer(opts, credit)
        layer.save(work / "layer.png")
        offset = 1.0 if a >= 1.0 else a   # 앞에 붙여 받은 여유
        speed = float(opts.get("speed") or 1.0)
        speed = min(2.0, max(0.5, speed))
        vf_src = f"setpts=PTS/{speed}" if speed != 1.0 else "null"
        if (opts.get("mode") or "전체") == "꽉":
            chain = f"[0:v]{vf_src},scale={RW}:{RH}:force_original_aspect_ratio=increase,crop={RW}:{RH},setsar=1[v0]"
        else:   # 흐린 같은 영상 위에 원래 비율 그대로
            chain = (f"[0:v]{vf_src},split=2[a][b];[a]scale={RW}:{RH}:force_original_aspect_ratio=increase,crop={RW}:{RH},"
                     f"boxblur=24:2,eq=brightness=-0.12,setsar=1[bg];[b]scale={RW}:-2,setsar=1[fg];[bg][fg]overlay=(W-w)/2:(H-h)/2[v0]")
        out_dur = dur / speed
        fade = ""
        if opts.get("fade", True):
            fade = f",fade=t=in:st=0:d=0.4,fade=t=out:st={max(0.0, out_dur - 0.5):.2f}:d=0.5"
        chain += f";[v0][1:v]overlay=0:0,fps=30,format=yuv420p{fade}[v]"
        name = f"reel_{r['id']}.mp4"
        out = OUT / str(r["fid"]) / name
        cmd = [_ffmpeg(), "-nostdin", "-y", "-ss", f"{offset:.2f}", "-i", str(src), "-i", str(work / "layer.png"),
               "-filter_complex", chain, "-map", "[v]", "-t", f"{out_dur:.2f}"]
        if opts.get("mute"):
            cmd += ["-an"]
        else:
            af = f"atempo={speed}," if speed != 1.0 else ""
            afade = f"afade=t=in:st=0:d=0.3,afade=t=out:st={max(0.0, out_dur - 0.6):.2f}:d=0.6" if opts.get("fade", True) else "anull"
            cmd += ["-map", "0:a?", "-af", af + afade, "-c:a", "aac", "-b:a", "160k"]
        cmd += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-movflags", "+faststart", str(out)]
        p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600, stdin=subprocess.DEVNULL,   # MCP 프로세스의 stdin(대화 통로)을 건드리지 않게
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if p.returncode != 0 or not out.exists() or out.stat().st_size == 0:
            out.unlink(missing_ok=True)   # 반쯤 만든 빈 파일은 남기지 않음
            raise ReelError("영상 만들기 실패 — " + (p.stderr or "")[-300:])
        return name
    finally:
        shutil.rmtree(work, ignore_errors=True)


def get(rid: int) -> dict:
    r = _q("SELECT * FROM ref_filmpost_reels WHERE id = ?", (rid,))
    if not r:
        raise ReelError("그 릴스가 없습니다")
    x = r[0]
    x["opts"] = json.loads(x.get("opts") or "{}")
    return x


def listing(fid: int) -> dict:
    _x("UPDATE ref_filmpost_reels SET state = '실패', error = '중간에 멈췄습니다 (서버·앱을 다시 켜는 사이) — [다시] 를 눌러 주세요' "
       "WHERE state IN ('만드는 중', '대기') AND created_at < datetime('now', 'localtime', '-15 minutes')")
    rows = _q("SELECT * FROM ref_filmpost_reels WHERE fid = ? ORDER BY id DESC", (fid,))
    for x in rows:
        x["opts"] = json.loads(x.get("opts") or "{}")
    srcs = sources(fid)
    for s in srcs:
        s["hints"] = hints(fid, s["video_id"])
    return {"sources": srcs, "reels": rows, "max_sec": MAX_SEC}


def retry(rid: int) -> dict:
    get(rid)
    _x("UPDATE ref_filmpost_reels SET state = '대기', error = NULL WHERE id = ?", (rid,))
    threading.Thread(target=_run, args=(rid,), daemon=True).start()
    return get(rid)


def delete(rid: int) -> None:
    """병철이 화면에서 지운 릴스 — 표에서 빼고, 만든 영상 파일도 지움(이 기능이 만든 파일만)."""
    x = get(rid)
    if x.get("file"):
        (OUT / str(x["fid"]) / x["file"]).unlink(missing_ok=True)
    _x("DELETE FROM ref_filmpost_reels WHERE id = ?", (rid,))


def file_path(rid: int) -> Path:
    x = get(rid)
    if not x.get("file"):
        raise ReelError("아직 만들어지지 않았습니다")
    p = OUT / str(x["fid"]) / x["file"]
    if not p.exists():
        raise ReelError("영상 파일이 없습니다")
    return p
