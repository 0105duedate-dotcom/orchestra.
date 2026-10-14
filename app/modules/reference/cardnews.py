"""카드뉴스 자료 → 인스타그램 카드뉴스 그림 (v31 → v32, 병철 요청 2026-10-14).

v31: '레퍼런스 칸에서 실제로 인스타그램 카드뉴스를 만들도록 — 이미지, 이미지 위의 글, 하단의 설명, 음악 삽입까지'.
v32: '초고 같은 것은 필요없어' — 글은 병철이 쓴다. AI 는 자료(설명·엮을 작품·인용·음악·그림)만 모은다.

생각:
- 처음 열면 자료로 만든 뼈대가 나온다: 표지 → 생각 → 엮은 작품마다 한 장(인용이 있으면 인용 틀) → 음악 → 마무리.
  머리말·본문은 빈칸이고, 카드 아래에 '쓸 거리'(자료에서 뽑은 설명·맞닿는 곳)를 띄운다 — 그림에는 들어가지 않음.
- 병철이 카드를 더하고·빼고·틀(표지·글·인용·음악·마무리)·그림·글 위치·어둡게 정도를 고르고 글을 쓴다. 표에 저장(settings v=32).
- 글이 빈 '글'·'마무리' 카드는 그리지 않는다. 인용 카드는 서버가 원문으로 확인한 인용을 크게, 병철의 본문은 해설로.
- 그림은 노트북에서 Pillow 로 직접 그린다(1080×1350, 인스타 세로 4:5).
- 아래 설명(캡션) = 병철이 쓴 캡션 + 배경음악 줄 + 해시태그 + 그림 출처. 복사 한 번으로 붙여 넣게.
- 음악: 인스타그램 음악은 앱 안의 허가된 음원 목록에서만 붙일 수 있다(공식 API·웹 게시에는 음악 넣기가 없음) → '앱에서 음악 추가 → 이 곡 검색' 안내.
- 올리기: 내려받기(zip)·구글 드라이브 폴더로 보내기 → 휴대폰 인스타 앱에서 여러 장 선택 → 음악 추가 → 캡션 붙여 넣기.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import re
import shutil
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Optional

from app.core.db import DATA_DIR, get_conn

W, H = 1080, 1350
OUT = Path(DATA_DIR) / "cards"
SRC = OUT / "_src"            # 그림 원본 (카드용 큰 그림 — data/ref_images 는 640px 미리보기라 흐림)
ROOT = Path(__file__).resolve().parents[3]

SCHEMA = """
CREATE TABLE IF NOT EXISTS ref_filmpost_cards (
    fid        INTEGER PRIMARY KEY,               -- ref_filmposts.id
    settings   TEXT,                              -- JSON {version, handle, credits, theme, cards:[{img, pos, dim, tpl, head, body}]}
    rendered   TEXT,                              -- JSON {at, version, files:[...], caption, music, export_dir}
    updated_at TEXT DEFAULT (datetime('now', 'localtime'))
);
"""

TEMPLATES = ("자동", "표지", "글", "인용", "음악", "마무리")
POSITIONS = ("아래", "가운데", "위")


class CardError(Exception):
    pass


def _conn():
    c = get_conn()
    c.executescript(SCHEMA)
    return c


def _row(fid: int) -> dict:
    c = _conn()
    try:
        r = c.execute("SELECT settings, rendered FROM ref_filmpost_cards WHERE fid = ?", (fid,)).fetchone()
    finally:
        c.close()
    if not r:
        return {"settings": {}, "rendered": None}
    return {"settings": json.loads(r[0] or "{}"), "rendered": json.loads(r[1]) if r[1] else None}


def _save_row(fid: int, settings: Optional[dict] = None, rendered: Optional[dict] = None) -> None:
    cur = _row(fid)
    s = settings if settings is not None else cur["settings"]
    r = rendered if rendered is not None else cur["rendered"]
    c = _conn()
    try:
        with c:
            c.execute("INSERT INTO ref_filmpost_cards (fid, settings, rendered, updated_at) VALUES (?, ?, ?, datetime('now', 'localtime')) "
                      "ON CONFLICT(fid) DO UPDATE SET settings = excluded.settings, rendered = excluded.rendered, updated_at = excluded.updated_at",
                      (fid, json.dumps(s, ensure_ascii=False), json.dumps(r, ensure_ascii=False) if r else None))
    finally:
        c.close()


# ---------------------------------------------------------------- 글꼴

def _font_paths() -> dict:
    """고딕(머리말·본문)과 명조(인용) — .env ORCHESTRA_CARD_FONT / config/fonts 의 글꼴을 먼저, 없으면 윈도우 맑은 고딕·바탕, 리눅스 Noto CJK."""
    win = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
    mine = sorted((ROOT / "config" / "fonts").glob("*.[ot]t[fc]")) if (ROOT / "config" / "fonts").is_dir() else []
    pick = lambda words: [p for p in mine if all(w in p.name.lower() for w in words)]   # noqa: E731
    env = (os.environ.get("ORCHESTRA_CARD_FONT") or "").strip()
    env_b = (os.environ.get("ORCHESTRA_CARD_FONT_BOLD") or "").strip()
    noto = Path("/usr/share/fonts/opentype/noto")
    cands = {
        "bold": [env_b, *pick(["bold"]), *pick(["semibold"]), win / "malgunbd.ttf", (noto / "NotoSansCJK-Bold.ttc", 1)],
        "regular": [env, *pick(["regular"]), *pick(["medium"]), win / "malgun.ttf", (noto / "NotoSansCJK-Regular.ttc", 1)],
        "serif": [*pick(["serif"]), *pick(["myeongjo"]), *pick(["batang"]), (win / "batang.ttc", 0), win / "batang.ttf",
                  (noto / "NotoSerifCJK-Regular.ttc", 1), win / "malgun.ttf"],
    }
    out = {}
    for k, lst in cands.items():
        for c in lst:
            if not c:
                continue
            path, idx = (c if isinstance(c, tuple) else (c, 0))
            if Path(path).exists():
                out[k] = (str(path), idx)
                break
    if "regular" not in out:
        raise CardError("한글 글꼴을 찾지 못했습니다 — C:\\orchestra\\config\\fonts 에 한글 .ttf/.otf 를 넣거나 .env ORCHESTRA_CARD_FONT 에 경로를 적어 주세요")
    out.setdefault("bold", out["regular"])
    out.setdefault("serif", out["regular"])
    return out


_FONTS: dict = {}


def _font(kind: str, size: int):
    from PIL import ImageFont
    key = (kind, size)
    if key not in _FONTS:
        path, idx = _font_paths()[kind]
        _FONTS[key] = ImageFont.truetype(path, size, index=idx)
    return _FONTS[key]


# ---------------------------------------------------------------- 병철이 쓴 글 → 카드

def _clean(t: str) -> str:
    t = re.sub(r"\*\*(.+?)\*\*", r"\1", t or "")
    t = re.sub(r"(?m)^#{1,6}\s*", "", t)
    return t.strip()


def _strip_paren(s: str) -> str:
    return re.sub(r"\s*[(（].*?[)）]", "", s or "").strip()


# ---------------------------------------------------------------- 그림

def _src_image(img: dict):
    """카드 배경용 큰 그림: 원본 주소에서 한 번 받아 data/cards/_src 에 두고, 못 받으면 640px 미리보기."""
    from PIL import Image
    SRC.mkdir(parents=True, exist_ok=True)
    url = img.get("url") or ""
    if url:
        key = hashlib.sha1(url.encode()).hexdigest()[:20] + ".jpg"
        p = SRC / key
        if not p.exists():
            try:
                from app.modules.reference import images
                got = images._fetch_thumb(url)
                if got:
                    im = Image.open(io.BytesIO(got[1])).convert("RGB")
                    im.thumbnail((2000, 2000))
                    im.save(p, "JPEG", quality=92)
            except Exception:   # noqa: BLE001 — 원본을 못 받으면 미리보기로
                pass
        if p.exists():
            return _trim_bars(Image.open(p).convert("RGB"))
    if img.get("file"):
        from app.modules.reference import images
        q = images.DIR / img["file"]
        if q.exists():
            return _trim_bars(Image.open(q).convert("RGB"))
    return None


def _trim_bars(im):
    """유튜브 4:3 그림(hq·sd)의 위아래 검은 띠, 좌우 띠를 잘라냄."""
    g = im.convert("L")
    w, h = g.size
    px = g.load()

    def dark_row(y):
        return sum(px[x, y] for x in range(0, w, max(1, w // 64))) / len(range(0, w, max(1, w // 64))) < 14

    def dark_col(x):
        return sum(px[x, y] for y in range(0, h, max(1, h // 64))) / len(range(0, h, max(1, h // 64))) < 14
    top = 0
    while top < h // 3 and dark_row(top):
        top += 1
    bot = h - 1
    while bot > h * 2 // 3 and dark_row(bot):
        bot -= 1
    left = 0
    while left < w // 4 and dark_col(left):
        left += 1
    right = w - 1
    while right > w * 3 // 4 and dark_col(right):
        right -= 1
    if top or bot < h - 1 or left or right < w - 1:
        return im.crop((left, top, right + 1, bot + 1))
    return im


def _cover(im, w: int, h: int, focus_y: float = 0.4):
    """그림을 w×h 에 꽉 차게 (넘치는 쪽을 잘라냄, 세로는 위쪽 40% 기준 — 얼굴이 대개 위에 있음)."""
    from PIL import Image
    r = max(w / im.width, h / im.height)
    im = im.resize((max(w, int(im.width * r + 0.5)), max(h, int(im.height * r + 0.5))), Image.LANCZOS)
    x = (im.width - w) // 2
    y = int((im.height - h) * focus_y)
    return im.crop((x, y, x + w, y + h))


def _contain(im, w: int, h: int):
    from PIL import Image
    r = min(w / im.width, h / im.height)
    return im.resize((max(1, int(im.width * r)), max(1, int(im.height * r))), Image.LANCZOS)


def _shade(im, dim: float, gradient: str = "아래"):
    """글이 잘 읽히게 어둡게: 전체 dim + 글 쪽으로 진해지는 그라데이션."""
    from PIL import Image
    base = Image.new("RGB", im.size, (0, 0, 0))
    im = Image.blend(im, base, max(0.0, min(0.9, dim)))
    grad = Image.new("L", (1, 256))
    for i in range(256):
        t = i / 255
        v = {"아래": t, "위": 1 - t, "가운데": 1 - abs(t - 0.5) * 2}.get(gradient, t)
        grad.putpixel((0, i), int(200 * max(0.0, v) ** 1.6))
    grad = grad.resize(im.size)
    return Image.composite(base, im, grad)


def _blurred(im, radius: int = 28, dim: float = 0.55):
    from PIL import ImageFilter
    return _shade(_cover(im, W, H).filter(ImageFilter.GaussianBlur(radius)), dim, "가운데")


def _plain(color=(18, 18, 22)):
    from PIL import Image
    return Image.new("RGB", (W, H), color)


# ---------------------------------------------------------------- 글 배치

def _wrap(draw, text: str, font, width: int) -> list[str]:
    """한국어 줄 바꿈: 띄어쓰기에서 먼저, 한 낱말이 너무 길면 글자 단위."""
    out = []
    for para in (text or "").split("\n"):
        para = para.strip()
        if not para:
            out.append("")
            continue
        line = ""
        for word in para.split(" "):
            cand = (line + " " + word).strip()
            if draw.textlength(cand, font=font) <= width:
                line = cand
                continue
            if line:
                out.append(line)
            line = ""
            for ch in word:
                if draw.textlength(line + ch, font=font) <= width:
                    line += ch
                else:
                    out.append(line)
                    line = ch
        if line:
            out.append(line)
    return out


def _block(draw, text: str, kind: str, size: int, width: int, max_h: int, min_size: int = 26, gap: float = 1.5):
    """주어진 높이에 들어갈 때까지 글자를 줄임 → (줄들, 글꼴, 줄 높이)."""
    while True:
        f = _font(kind, size)
        lines = _wrap(draw, text, f, width)
        lh = int(size * gap)
        if len(lines) * lh <= max_h or size <= min_size:
            if len(lines) * lh > max_h:   # 가장 작은 글자로도 넘치면 끝을 줄임표로
                keep = max(1, max_h // lh)
                lines = lines[:keep]
                lines[-1] = lines[-1].rstrip()[:-1] + "…"
            return lines, f, lh
        size -= 2


def _draw_lines(draw, lines, font, lh: int, x: int, y: int, fill=(255, 255, 255), align: str = "left", width: int = 0, shadow: bool = True):
    for i, ln in enumerate(lines):
        xx = x
        if align == "center" and width:
            xx = x + (width - draw.textlength(ln, font=font)) / 2
        if shadow:
            draw.text((xx + 2, y + i * lh + 2), ln, font=font, fill=(0, 0, 0))
        draw.text((xx, y + i * lh), ln, font=font, fill=fill)
    return y + len(lines) * lh


def _chrome(draw, idx: int, total: int, handle: str, spoiler: bool, credit: str, credits: bool):
    """모든 카드 공통: 위 왼쪽 표시(@계정·영화 철학), 위 오른쪽 '3 / 8', 스포일러 띠, 아래 그림 출처."""
    f = _font("regular", 26)
    draw.text((64, 52), handle or "영화 · 책 · 음악", font=f, fill=(235, 235, 235))
    t = f"{idx} / {total}"
    draw.text((W - 64 - draw.textlength(t, font=f), 52), t, font=f, fill=(235, 235, 235))
    if spoiler:
        fb = _font("bold", 26)
        tw = draw.textlength("스포일러 주의", font=fb)
        draw.rounded_rectangle((64, 100, 64 + tw + 36, 146), radius=22, fill=(196, 74, 58))
        draw.text((82, 107), "스포일러 주의", font=fb, fill=(255, 255, 255))
    if credits and credit:
        fs = _font("regular", 20)
        c = credit if draw.textlength(credit, font=fs) < W - 128 else credit[:60] + "…"
        draw.text((64, H - 48), c, font=fs, fill=(200, 200, 200))


# ---------------------------------------------------------------- 카드 틀

def _tpl_cover(bg, card: dict, p: dict, opt: dict):
    from PIL import ImageDraw
    im = _shade(_cover(bg, W, H, 0.3), opt.get("dim", 0.12), "아래") if bg else _plain()
    d = ImageDraw.Draw(im)
    f = p.get("film") or {}
    music_seed = (p.get("seed_kind") or "영화") == "음악"
    if music_seed:
        meta = " · ".join(x for x in [_strip_paren(p.get("seed_artist") or f.get("artist") or ""), f.get("album") and f"「{f['album']}」",
                                       str(p.get("film_year") or "")] if x)
    else:
        meta = " · ".join(x for x in [f.get("original_title"), str(p.get("film_year") or ""), f.get("director") and f"감독 {re.sub(r' *[(（].*', '', f['director'])}"] if x)
    y_end = H - 120
    head_lines, hf, hlh = _block(d, card["head"], "bold", 70, W - 128, 330, 44, 1.32)
    title_f = _font("bold", 40)
    title = f"「{p['film_title']}」" if music_seed else f"<{p['film_title']}>"
    total_h = 52 + 26 + len(head_lines) * hlh + 30 + 36
    y = y_end - total_h if opt.get("pos", "아래") == "아래" else (150 if opt.get("pos") == "위" else (H - total_h) // 2)
    d.text((64, y), title, font=title_f, fill=(255, 214, 120))
    y += 52 + 26
    y = _draw_lines(d, head_lines, hf, hlh, 64, y)
    d.text((64, y + 30), meta, font=_font("regular", 28), fill=(225, 225, 225))
    return im


def _tpl_text(bg, card: dict, p: dict, opt: dict):
    from PIL import ImageDraw
    pos = opt.get("pos", "아래")
    im = _shade(_cover(bg, W, H), opt.get("dim", 0.35), pos) if bg else _plain()
    d = ImageDraw.Draw(im)
    width = W - 128
    head_lines, hf, hlh = _block(d, card["head"], "bold", 58, width, 240, 40, 1.3)
    body_lines, bf, blh = _block(d, card["body"], "regular", 38, width, 620, 26, 1.62)
    total = len(head_lines) * hlh + 34 + len(body_lines) * blh
    y = {"아래": H - 110 - total, "위": 190, "가운데": (H - total) // 2}.get(pos, H - 110 - total)
    y = _draw_lines(d, head_lines, hf, hlh, 64, y)
    d.line((64, y + 12, 160, y + 12), fill=(255, 214, 120), width=4)
    _draw_lines(d, body_lines, bf, blh, 64, y + 34, fill=(240, 240, 240))
    return im


_Q = re.compile(r"[\"“]([^\"”]{12,})[\"”]")


def _split_quote(body: str) -> tuple[str, str]:
    m = _Q.search(body or "")
    if not m:
        return "", body
    # 인용을 품은 문장(앞의 '…는 『책』에서', 뒤의 '…라고 적는다.')은 통째로 빼고, 그 앞뒤 문장만 해설로 남김
    before = body[:m.start()]
    cut = max(before.rfind(". "), before.rfind(".\n"), before.rfind("다. "), before.rfind("\n"))
    before = before[:cut + 1].strip() if cut >= 0 else ""
    after = re.sub(r"^\s*[(（][^)）]*[)）]", "", body[m.end():])   # 인용 바로 뒤 (『책』, 저자)
    if re.match(r"^\s*(라고|이라고|고|며|라며|이라며|는|은|를|을|에서|처럼)", after):   # 인용 문장이 이어지면 그 문장 끝까지 뺌
        mm = re.search(r"[.!?。](\s|$)", after)
        after = after[mm.end():] if mm else ""
    after = re.sub(r"^\s*[.。]\s*", "", after).strip()
    rest = " ".join(x for x in (before, after) if x)
    return m.group(1).strip(), rest.strip()


def _tpl_quote(bg, card: dict, p: dict, opt: dict, book: Optional[dict], cover, quote: Optional[str] = None):
    """인용 카드: 엮은 작품의 확인된 인용(quote)을 크게, 병철이 쓴 본문은 그 아래 해설로. quote 가 없으면 본문의 "…" 를 인용으로."""
    from PIL import ImageDraw, ImageFilter
    im = _blurred(bg, 30, opt.get("dim", 0.62)) if bg else _plain((24, 22, 20))
    d = ImageDraw.Draw(im)
    if quote:
        quote, rest = quote.strip().strip("\"“”"), card["body"]
    else:
        quote, rest = _split_quote(card["body"])
    if not quote:
        return _tpl_text(bg, card, p, opt)
    y = 170
    x_text = 64
    if cover is not None:
        cv = _contain(cover, 260, 380)
        sh = cv.copy().convert("RGBA")
        shadow = sh.split()[-1].point(lambda _a: 140).filter(ImageFilter.GaussianBlur(8))
        im.paste((0, 0, 0), (64 + 10, y + 12, 64 + 10 + cv.width, y + 12 + cv.height), shadow)
        im.paste(cv, (64, y))
        hx = 64 + cv.width + 40
        head_lines, hf, hlh = _block(d, card["head"], "bold", 46, W - hx - 64, cv.height, 32, 1.3)
        _draw_lines(d, head_lines, hf, hlh, hx, y + 6)
        y += cv.height + 60
    else:
        head_lines, hf, hlh = _block(d, card["head"], "bold", 50, W - 128, 200, 34, 1.3)
        y = _draw_lines(d, head_lines, hf, hlh, 64, y) + 40
    d.text((x_text - 6, y - 40), "“", font=_font("serif", 120), fill=(255, 214, 120))
    q_lines, qf, qlh = _block(d, quote, "serif", 44, W - 128, H - y - 360, 28, 1.62)
    y = _draw_lines(d, q_lines, qf, qlh, x_text, y + 50)
    if book:
        a = re.sub(r"\s*[(（].*?[)）]", "", book.get("creator") or book.get("author") or "")
        t = re.sub(r"\s*[(（].*?[)）]", "", book.get("title") or "")
        d.text((x_text, y + 18), f"— {a}, 『{t}』", font=_font("regular", 28), fill=(255, 214, 120))
        y += 70
    if rest:
        r_lines, rf, rlh = _block(d, rest, "regular", 32, W - 128, H - y - 110, 24, 1.6)
        _draw_lines(d, r_lines, rf, rlh, x_text, y + 20, fill=(225, 225, 225))
    return im


def _tpl_music(bg, card: dict, p: dict, opt: dict, song: Optional[dict], art):
    from PIL import ImageDraw, ImageFilter
    im = _blurred(art or bg, 36, opt.get("dim", 0.6)) if (art or bg) else _plain((20, 24, 30))
    d = ImageDraw.Draw(im)
    y = 170
    if art is not None:
        a = _cover(art, 560, 560, 0.5)
        mask_sh = a.convert("L").point(lambda _v: 150).filter(ImageFilter.GaussianBlur(14))
        im.paste((0, 0, 0), ((W - 560) // 2 + 12, y + 16, (W - 560) // 2 + 572, y + 576), mask_sh)
        im.paste(a, ((W - 560) // 2, y))
        y += 560 + 50
    label = "♪ 배경음악"
    fl = _font("regular", 30)
    d.text(((W - d.textlength(label, font=fl)) / 2, y), label, font=fl, fill=(255, 214, 120))
    y += 54
    title = (song or {}).get("title") or card["head"]
    t_lines, tf, tlh = _block(d, title, "bold", 56, W - 160, 150, 36, 1.25)
    y = _draw_lines(d, t_lines, tf, tlh, 80, y, align="center", width=W - 160)
    artist = re.sub(r"\s*[(（].*?[)）]", "", (song or {}).get("artist") or "")
    if artist:
        fa = _font("regular", 34)
        d.text(((W - d.textlength(artist, font=fa)) / 2, y + 8), artist, font=fa, fill=(230, 230, 230))
        y += 60
    body = card["body"]
    if body:
        b_lines, bf, blh = _block(d, body, "regular", 32, W - 160, H - y - 120, 24, 1.6)
        _draw_lines(d, b_lines, bf, blh, 80, y + 24, fill=(225, 225, 225), align="center", width=W - 160)
    return im


def _tpl_end(bg, card: dict, p: dict, opt: dict):
    from PIL import ImageDraw
    im = _shade(_cover(bg, W, H), opt.get("dim", 0.55), "가운데") if bg else _plain()
    d = ImageDraw.Draw(im)
    head_lines, hf, hlh = _block(d, card["head"], "bold", 62, W - 160, 300, 40, 1.3)
    body_lines, bf, blh = _block(d, card["body"], "regular", 38, W - 160, 560, 26, 1.65)
    total = len(head_lines) * hlh + 50 + len(body_lines) * blh
    y = {"위": 200, "아래": H - 140 - total}.get(opt.get("pos"), (H - total) // 2)
    y = _draw_lines(d, head_lines, hf, hlh, 80, y, align="center", width=W - 160)
    d.line((W // 2 - 40, y + 22, W // 2 + 40, y + 22), fill=(255, 214, 120), width=4)
    _draw_lines(d, body_lines, bf, blh, 80, y + 50, fill=(240, 240, 240), align="center", width=W - 160)
    return im


# ---------------------------------------------------------------- 카드마다 틀·그림 고르기

def _norm(s: str) -> str:
    return re.sub(r"[^0-9a-z가-힣]+", "", (s or "").lower())


def _links(p: dict) -> list[dict]:
    """엮은 작품 (v32 links, 없으면 v30 의 books)."""
    return p.get("links") or p.get("books") or []


def _imgs(p: dict) -> list[dict]:
    return [i for i in (p.get("images") or []) if i.get("file")]


def _first(imgs: list[dict], *kinds: str, link: Optional[str] = None) -> Optional[int]:
    for k in kinds:
        for i, im in enumerate(imgs):
            if im.get("kind") == k and (link is None or _norm(im.get("link")) == _norm(link)):
                return i
    return None


def _link_image(imgs: list[dict], b: dict) -> Optional[int]:
    """엮은 작품의 그림: 애니·영화 포스터 → 책 표지 → 작가 사진."""
    return _first(imgs, "애니", "영화", "책", "인물", link=b.get("title"))


def _hint(b: dict) -> str:
    """카드 아래에 띄울 '이 카드에 쓸 거리' (자료에서 — 그림에는 안 들어감)."""
    parts = [b.get("about"), b.get("meet") and f"맞닿는 곳: {b['meet']}", b.get("differ") and f"다른 곳: {b['differ']}"]
    return "\n".join(x for x in parts if x)[:600]


def skeleton(p: dict) -> list[dict]:
    """처음 여는 카드 뼈대: 표지 → 생각 → 엮은 작품마다 한 장 → 음악 → 마무리. 글(머리말·본문)은 비워 둔다 — 병철이 씀."""
    imgs = _imgs(p)
    music_seed = (p.get("seed_kind") or "영화") == "음악"
    frames = [i for i, im in enumerate(imgs) if im.get("kind") in ("영화", "음악 영상")]
    photos = [i for i, im in enumerate(imgs) if im.get("kind") == "사진"]
    seed_img = _first(imgs, "앨범", "음악 영상", "인물") if music_seed else _first(imgs, "포스터", "영화")
    cards = [{"tpl": "표지", "head": "", "body": "", "img": seed_img}]
    cards.append({"tpl": "글", "head": "", "body": "", "img": (frames[1] if len(frames) > 1 else (frames or photos or [seed_img])[0]),
                  "hint": "생각할 거리:\n" + "\n".join(f"· {q.get('q')}" for q in (p.get("questions") or [])[:4])})
    for n, b in enumerate(_links(p)[:5]):
        pool = frames or photos
        bg = pool[n % len(pool)] if (b.get("quote") and pool) else _link_image(imgs, b)   # 인용 카드는 장면을 흐리게 깔고 표지는 따로 얹음
        cards.append({"tpl": "인용" if b.get("quote") else "글", "link": n, "head": f"{b.get('kind')} — {_strip_paren(b.get('title'))}",
                      "body": "", "img": bg, "hint": _hint(b)})
    pick = next((m for m in p.get("music") or [] if m.get("pick")), None)
    if pick and not (music_seed and _norm(pick.get("title")) == _norm(p.get("film_title"))):
        cards.append({"tpl": "음악", "head": "", "body": "", "img": None, "hint": pick.get("why") or ""})
    cards.append({"tpl": "마무리", "head": "", "body": "", "img": photos[0] if photos else seed_img})
    return cards


def _empty(c: dict) -> bool:
    """그릴 것이 없는 카드(글·마무리인데 머리말·본문이 다 비었음)는 건너뜀."""
    return c.get("tpl") in ("글", "마무리") and not (c.get("head") or "").strip() and not (c.get("body") or "").strip()


def _norm_card(c: dict, n_links: int, n_imgs: int) -> dict:
    tpl = c.get("tpl") if c.get("tpl") in TEMPLATES and c.get("tpl") != "자동" else "글"
    img = c.get("img")
    if img in ("", "자동"):
        img = None
    if img not in (None, "없음"):
        try:
            img = int(img)
        except (TypeError, ValueError):
            img = None
        if img is not None and not 0 <= img < n_imgs:
            img = None
    link = c.get("link")
    try:
        link = int(link) if link not in (None, "") else None
    except (TypeError, ValueError):
        link = None
    if link is not None and not 0 <= link < n_links:
        link = None
    out = {"tpl": tpl, "head": str(c.get("head") or ""), "body": str(c.get("body") or ""), "img": img, "link": link,
           "pos": c.get("pos") if c.get("pos") in POSITIONS else None, "spoiler": bool(c.get("spoiler"))}
    if c.get("dim") not in (None, ""):
        try:
            out["dim"] = max(0.0, min(0.9, float(c["dim"])))
        except (TypeError, ValueError):
            pass
    if c.get("hint"):
        out["hint"] = str(c["hint"])[:800]
    return out


def plan(fid: int) -> dict:
    """화면이 보여 줄 카드 목록: 병철이 저장한 카드가 있으면 그것, 없으면 자료로 만든 뼈대(글은 빈칸)."""
    from app.modules.reference import filmpost
    p = filmpost.get(fid)
    st = _row(fid)["settings"]
    imgs = _imgs(p)
    links = _links(p)
    mine = st.get("v") == 32 and isinstance(st.get("cards"), list) and st.get("cards")   # v31 의 카드 설정(초고 기준)은 버림
    raw = st["cards"] if mine else skeleton(p)
    cards = [_norm_card(c, len(links), len(imgs)) for c in raw if isinstance(c, dict)]
    pick = next((m for m in p.get("music") or [] if m.get("pick")), None)
    return {"fid": fid, "seed_kind": p.get("seed_kind") or "영화", "film": p["film_title"], "artist": p.get("seed_artist"),
            "saved": bool(mine), "cards": cards, "caption": st.get("caption") or "",
            "hashtags": st.get("hashtags") if isinstance(st.get("hashtags"), list) else (p.get("hashtags") or []),
            "links": [{"n": i, "kind": b.get("kind"), "title": b.get("title"), "creator": b.get("creator") or b.get("author"),
                       "quote": b.get("quote"), "check": b.get("check")} for i, b in enumerate(links)],
            "images": [{"n": i, "kind": im.get("kind"), "title": im.get("title"), "credit": im.get("credit"), "link": im.get("link")}
                       for i, im in enumerate(imgs)],
            "music": {k2: pick.get(k2) for k2 in ("title", "artist", "album", "youtube_url", "itunes_url")} if pick else None,
            "settings": {k: st.get(k) for k in ("handle", "credits")}, "templates": TEMPLATES[1:], "positions": POSITIONS}


def _short_credit(img: dict) -> str:
    """카드 아래·캡션의 그림 출처를 짧게: 포스터(위키백과) · CJ ENM Movie 예고편 · 『책』 표지(Open Library) · 앨범(유튜브·Apple Music)."""
    kind, src = img.get("kind"), (img.get("source") or "").strip()
    cr = (img.get("credit") or "").strip()
    if kind == "포스터":
        return f"포스터: {src or '배급사'}"
    if kind == "영화":
        ch = cr.split("—")[0].strip() if "—" in cr else src
        return f"장면: {ch} 예고편"
    if kind == "책":
        t = re.sub(r"\s*[;:(].*$", "", img.get("title") or "").strip()
        return f"『{t[:40]}』 표지: {src}"
    if kind == "앨범":
        return f"앨범: {'유튜브' if '유튜브' in src else src}"
    return cr or src


def caption_text(p: dict, parsed_caption: str, tags: list[str], pick: Optional[dict], credits: list[str]) -> str:
    cap = (parsed_caption or p.get("caption") or "").strip()
    parts = [cap]
    if pick:
        parts.append(f"🎵 배경음악 — {re.sub(r' *[(（].*?[)）]', '', pick.get('artist') or '')} 「{pick.get('title')}」")
    if tags:
        parts.append(" ".join(dict.fromkeys(t if t.startswith("#") else "#" + t for t in tags)))
    if credits:
        parts.append("이미지 출처 — " + " / ".join(dict.fromkeys(credits)))
    return "\n\n".join(x for x in parts if x)


def music_guide(pick: Optional[dict]) -> Optional[dict]:
    if not pick:
        return None
    artist = re.sub(r"\s*[(（].*?[)）]", "", pick.get("artist") or "")
    q = f"{pick.get('title')} {artist}".strip()
    return {"title": pick.get("title"), "artist": artist, "search": q, "youtube_url": pick.get("youtube_url"),
            "steps": ["휴대폰 인스타그램 앱 → + → 게시물 → 카드 그림 여러 장 선택(1번부터 차례로)",
                      "다음 → 아래 '음악 추가'(♪) → 검색에 이 곡 이름 입력",
                      "들려줄 구간(최대 90초)을 고르고 완료 → 캡션 붙여 넣기 → 공유",
                      "인스타 음악 목록에 이 곡이 없으면(계정 종류·지역에 따라 다름) 대안곡으로, 또는 음악 없이"]}


def render(fid: int, settings: Optional[dict] = None) -> dict:
    """카드 그림을 모두 그림 → data/cards/<fid>/card_01.png… + caption.txt + cards.zip. 빈 글 카드는 건너뜀."""
    from app.modules.reference import filmpost
    if settings:
        save_settings(fid, settings)
    p = filmpost.get(fid)
    st = _row(fid)["settings"]
    pl = plan(fid)
    imgs = _imgs(p)
    links = _links(p)
    pick = next((m for m in p.get("music") or [] if m.get("pick")), None)
    handle = (st.get("handle") or "").strip()
    credits_on = st.get("credits", True)
    drawn = [i for i, c in enumerate(pl["cards"]) if not _empty(c)]
    cards = [pl["cards"][i] for i in drawn]
    if not cards:
        raise CardError("그릴 카드가 없습니다 — 카드에 글을 쓰고 저장해 주세요")
    d = OUT / str(fid)
    if d.exists():
        shutil.rmtree(d)
    d.mkdir(parents=True, exist_ok=True)
    cache: dict = {}

    def load(i):
        if i is None or i == "없음":
            return None
        if i not in cache:
            cache[i] = _src_image(imgs[i])
        return cache[i]

    frames = [i for i, im in enumerate(imgs) if im.get("kind") in ("영화", "음악 영상", "사진", "포스터", "앨범")]
    files, credits = [], []
    total = len(cards)
    from PIL import ImageDraw
    for n, c in enumerate(cards):
        tpl = c["tpl"]
        card = {"head": _clean(c["head"]), "body": _clean(c["body"]), "spoiler": c.get("spoiler")}
        opt = {"pos": c.get("pos") or ("아래" if tpl in ("표지", "글") else "가운데")}
        if "dim" in c:
            opt["dim"] = c["dim"]
        img_i = c.get("img")
        if img_i is None and tpl in ("표지", "글", "마무리") and frames:   # 그림을 안 골랐으면 자료 그림 하나
            img_i = frames[n % len(frames)]
        bg = load(img_i) if img_i != "없음" else None
        credit = _short_credit(imgs[img_i]) if isinstance(img_i, int) else ""
        if tpl == "표지":
            im = _tpl_cover(bg, card, p, opt)
        elif tpl == "인용":
            b = links[c["link"]] if c.get("link") is not None else None
            ci = _first(imgs, "책", "애니", "영화", link=b.get("title")) if b else None
            cover = load(ci) if ci is not None else None
            im = _tpl_quote(bg, card, p, opt, b, cover, (b or {}).get("quote"))
            if ci is not None:
                credit = " / ".join(x for x in (credit, _short_credit(imgs[ci])) if x)
        elif tpl == "음악":
            ai = _first(imgs, "앨범")
            art = load(ai) if ai is not None else None
            im = _tpl_music(bg, card, p, opt, pick, art)
            if ai is not None:
                credit = _short_credit(imgs[ai])
        elif tpl == "마무리":
            im = _tpl_end(bg, card, p, opt)
        else:
            im = _tpl_text(bg, card, p, opt)
        _chrome(ImageDraw.Draw(im), n + 1, total, handle, bool(card.get("spoiler")), credit, credits_on)
        name = f"card_{n + 1:02d}.png"
        im.save(d / name, "PNG", optimize=True)
        files.append(name)
        if credit:
            credits += credit.split(" / ")
    cap = caption_text(p, pl["caption"], pl["hashtags"], pick, credits if credits_on else [])
    (d / "caption.txt").write_text(cap, encoding="utf-8")
    guide = music_guide(pick)
    with zipfile.ZipFile(d / "cards.zip", "w", zipfile.ZIP_DEFLATED) as z:
        for f in files:
            z.write(d / f, f)
        z.writestr("caption.txt", cap)
        if guide:
            z.writestr("music.txt", f"배경음악: {guide['artist']} 「{guide['title']}」\n인스타 앱 '음악 추가'에서 검색: {guide['search']}\n"
                                    f"{guide.get('youtube_url') or ''}\n\n" + "\n".join(guide["steps"]))
    rendered = {"at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "files": files, "index": drawn, "caption": cap, "music": guide, "export_dir": None}
    _save_row(fid, None, rendered)
    return {**rendered, "fid": fid}


def get(fid: int) -> dict:
    r = _row(fid)
    out = {"settings": r["settings"], "rendered": r["rendered"], "plan": plan(fid)}
    out["drive"] = str(_drive_root()) if _drive_root() else None
    return out


SETTING_KEYS = ("handle", "credits", "cards", "caption", "hashtags")


def save_settings(fid: int, settings: dict) -> dict:
    """화면의 카드(틀·그림·글)·캡션·해시태그·계정 표시를 저장. cards=[] 이면 뼈대로 되돌림."""
    s = {k: v for k, v in (settings or {}).items() if k in SETTING_KEYS}
    if "cards" in s and not isinstance(s["cards"], list):
        raise CardError("cards 는 목록이어야 합니다")
    if "hashtags" in s:
        if isinstance(s["hashtags"], str):
            s["hashtags"] = re.findall(r"#?[^\s#,]+", s["hashtags"])
        s["hashtags"] = [t if t.startswith("#") else "#" + t for t in s["hashtags"] if t][:30]
    if "cards" in s:
        from app.modules.reference import filmpost
        p = filmpost.get(fid)
        s["cards"] = [_norm_card(c, len(_links(p)), len(_imgs(p))) for c in s["cards"] if isinstance(c, dict)][:20]
    base = dict(_row(fid)["settings"])
    if base.get("v") != 32:   # v31 설정(초고 카드 기준 덮어쓰기)은 버림
        base.pop("cards", None)
        base.pop("version", None)
    _save_row(fid, {**base, **s, "v": 32})
    return get(fid)


def file_path(fid: int, name: str) -> Path:
    if not re.fullmatch(r"card_\d{2}\.png|cards\.zip|caption\.txt", name or ""):
        raise CardError("파일 이름이 올바르지 않습니다")
    p = OUT / str(fid) / name
    if not p.exists():
        raise CardError("아직 그리지 않았습니다 — '카드 그리기'를 먼저 눌러 주세요")
    return p


# ---------------------------------------------------------------- 휴대폰으로 옮기기 (구글 드라이브 동기화 폴더)

def _drive_root() -> Optional[Path]:
    raw = (os.environ.get("ORCHESTRA_CARDS_DIR") or "").strip()
    if raw:
        p = Path(os.path.expandvars(os.path.expanduser(raw)))
        return p if p.parent.is_dir() else None
    roots = [Path(f"{c}:\\") for c in "DEFGHIJKLMNOPQRSTUVWXYZ"] if os.name == "nt" else []
    roots += [Path.home(), Path.home() / "Google Drive"]
    for r in roots:
        for mine in ("내 드라이브", "My Drive"):
            p = r / mine
            try:
                if p.is_dir():
                    return p / "orchestra_cards"
            except OSError:
                continue
    return None


def export(fid: int, open_folder: bool = True) -> dict:
    """그린 카드를 구글 드라이브 동기화 폴더(없으면 C:\\orchestra\\exports\\cards)로 복사 — 휴대폰 드라이브 앱에서 받아 인스타에 올림."""
    from app.modules.reference import filmpost
    r = _row(fid)
    if not (r["rendered"] and r["rendered"].get("files")):
        raise CardError("아직 그리지 않았습니다 — '카드 그리기'를 먼저 눌러 주세요")
    p = filmpost.get(fid)
    base = _drive_root() or (ROOT / "exports" / "cards")
    name = re.sub(r'[\\/:*?"<>|]+', "", f"{datetime.now():%Y%m%d}_{p['film_title']}").strip() or f"filmpost_{fid}"
    dest = base / name
    dest.mkdir(parents=True, exist_ok=True)
    src = OUT / str(fid)
    for f in [*r["rendered"]["files"], "caption.txt"]:
        shutil.copy2(src / f, dest / f)
    if r["rendered"].get("music"):
        g = r["rendered"]["music"]
        (dest / "music.txt").write_text(f"배경음악: {g['artist']} 「{g['title']}」\n인스타 앱 '음악 추가'에서 검색: {g['search']}\n"
                                        f"{g.get('youtube_url') or ''}\n\n" + "\n".join(g["steps"]), encoding="utf-8")
    opened = False
    if open_folder and os.name == "nt":
        try:
            os.startfile(str(dest))   # noqa: S606 — 병철 노트북에서 탐색기 창
            opened = True
        except OSError:
            pass
    rendered = {**r["rendered"], "export_dir": str(dest), "export_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "export_drive": _drive_root() is not None}
    _save_row(fid, None, rendered)
    return {"dir": str(dest), "drive": _drive_root() is not None, "opened": opened, "files": len(r["rendered"]["files"])}
