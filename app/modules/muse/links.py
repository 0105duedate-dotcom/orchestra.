"""muse.links (v78 — 병철 텔레그램 요청 2026-12-11) — 뮤즈(Muse)가 남긴 기사 링크 → 본문·표·장표 판독 → 근거 카드 → 아침 신문 본문.

흐름 (링크 하나씩 격리 — 하나가 실패해도 다음 링크·신문은 계속):
  1) 받기   submit(url, note, by, via, text, images) — 표 muse_links (url UNIQUE, status pending → processing → done | failed).
            유료벽 등으로 못 읽을 기사는 본문 글(text)·장표 그림(images, base64)을 손으로 붙여 넣을 수 있다 (manual 폴백).
  2) 읽기   fetch_article(url) — 주소를 열어 ① 정제된 본문 ② 본문 속 HTML <table> ③ 핵심 차트·그래프·인포그래픽 그림
            (로고·광고·작은 아이콘·추적 픽셀은 이름·크기로 거름) → 그림은 data/muse_charts/ 에 저장 (돈 안 듦).
  3) 판독   Gemini 멀티모달 워터폴 — 통로 MUSE_LANES (기본 'vertex,paid'):
            Vertex 먼저(vertex.generate → ENABLE_VERTEX 스위치 · google_spend 하루 $6·전체 $270·2027-02-28) →
            유료 키(google_spend 'yt_paid' 매달 $10, allow 를 먼저 묻고 add 는 _gemini_lane 안에서). max_output_tokens 8192.
            모두 막히면 무료 LLM(link_drop.digest, Jev 배차) + HTML 표는 그대로 표로 — 신문은 그래도 낸다.
  4) 카드   source_type 'muse_link' — 요약 카드(evidence_card_id) + 주장 카드(원문 대조 통과분) + 장표 카드
            (metrics.chart_table {title, headers, rows, source} · image_path · note(장표 해설) · curated=True).
            뮤즈가 직접 고른 자료라 텔레그램 채널의 [홍보] 자동 폐기(tg_channels.classify)를 거치지 않는다.
  5) 신문   paper_desk.chart_cards 가 '최근 24시간(월요일 72시간) 안에 등록된 링크'의 장표 카드를 우선 싣고
            (수집 시각이 창 밖이어도 등록 시각이 창 안이면 보존 — fresh_card_ids), 조판 모델이 관련 기사 본문에 펼친 채로 넣는다
            (paper_charts.card_spec → badge 'Muse' · 장표 해설).
  실패      status='failed' + health_log(소스 'muse.links') + retry_queue(kind muse_link) — run_retries 가 지수 백오프로 다시.
"""
from __future__ import annotations

import base64
import binascii
import json
import os
import re
import struct
import threading
import urllib.error
import urllib.request
from datetime import datetime, timedelta
from html import unescape
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urljoin, urlsplit

from app.core import db as core_db
from app.modules.evidence import store as E

SRC = "muse.links"                    # health_log · retry_queue 소스 이름
SOURCE_TYPE = "muse_link"
STATUSES = ("pending", "processing", "done", "failed")
TS = "%Y-%m-%d %H:%M:%S"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
HTML_MAX = 3_000_000
TEXT_MAX = 12000                      # 판독에 줄 본문 글자 수
NOTE_MAX = 2000
MANUAL_TEXT_MAX = 40000
IMG_MAX = 4                           # 링크 하나에서 판독할 그림 최대
IMG_MAX_BYTES = 8 * 1024 * 1024
IMG_MIN_BYTES = 6000                  # 이보다 작은 그림은 아이콘·픽셀로 보고 버림
IMG_MIN_W, IMG_MIN_H = 300, 160       # 이보다 작은 그림은 버림
TABLE_MAX, TABLE_ROWS, TABLE_COLS = 4, 15, 10
POINTS_MAX = 6
PAPER_MAX = 12
META_KEYS = ("link", "title", "site", "muse_id", "by", "kind", "curated", "image_path", "chart_table", "chart_title", "as_of",
             "origin", "note", "logic", "speaker", "quote", "lane", "fallback", "manual")

_URL = re.compile(r"https?://[^\s<>\"'\]\)}，。、]+", re.I)
_CHART_HINT = re.compile(r"(chart|graph|graphic|infographic|figure|fig\.|plot|table|data|그래프|차트|도표|표\s?\d|그림|인포그래픽|자료|추이|지표|전망)", re.I)
_SKIP_IMG = re.compile(r"(logo|icon|avatar|sprite|banner|advert|/ads?/|[_\-/]ad[_\-.]|doubleclick|adservice|pixel|tracking|tracker|beacon|favicon|"
                       r"emoji|button|btn|profile|author|byline|share|social|facebook|twitter|kakao|gravatar|placeholder|blank|spacer|1x1|"
                       r"thumb_?nail_?small|badge|subscribe|newsletter|promo)", re.I)
_LOCK = threading.Lock()
_READY: set = set()
state: dict = {"running": False, "last": None, "last_at": None}


def _clock() -> datetime:
    return datetime.now()


def _now() -> str:
    return _clock().strftime(TS)


def chart_dir() -> Path:
    return Path(core_db.DATA_DIR) / "muse_charts"


# ---------------------------------------------------------------- 표
_DDL = """
CREATE TABLE IF NOT EXISTS muse_links (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    url              TEXT NOT NULL UNIQUE,              -- 맞춘 주소 (utm 꼬리·#조각 뺌)
    submitted_by     TEXT NOT NULL DEFAULT 'muse',
    note             TEXT,                              -- 한 줄 메모
    status           TEXT NOT NULL DEFAULT 'pending',   -- pending · processing · done · failed
    title            TEXT,
    published_at     TEXT,
    evidence_card_id INTEGER,                           -- 요약 카드 id
    error_message    TEXT,
    created_at       TEXT NOT NULL,
    raw_url          TEXT,
    via              TEXT,                              -- web · api · telegram · mcp
    site             TEXT,
    attempts         INTEGER NOT NULL DEFAULT 0,
    processed_at     TEXT,
    digest           TEXT,                              -- JSON {title_ko, summary, stance, tickers, logic, points, lane, fallback}
    card_ids         TEXT,                              -- JSON [카드 id]
    manual_text      TEXT,                              -- 손으로 붙인 본문 (유료벽 폴백)
    manual_images    TEXT                               -- JSON [data/muse_charts 아래 파일 이름]
);
CREATE INDEX IF NOT EXISTS muse_links_status ON muse_links(status, created_at);
CREATE TABLE IF NOT EXISTS muse_charts (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    link_id     INTEGER NOT NULL,
    n           INTEGER NOT NULL,
    kind        TEXT NOT NULL,                          -- img · table
    image       TEXT,                                   -- data/muse_charts 아래 파일 이름 (cloud/media.py 가 동기화)
    src_url     TEXT,
    chart_table TEXT,                                   -- JSON {title, headers, rows, source}
    reading     TEXT,                                   -- JSON 판독 결과 (claim · note · metrics …)
    card_id     INTEGER,
    created_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS muse_charts_link ON muse_charts(link_id);
"""


def _conn():
    c = E._conn()
    key = str(core_db.DB_PATH)
    if key not in _READY:
        c.executescript(_DDL)
        _READY.add(key)
    return c


def _rows(sql: str, params=()) -> list[dict]:
    c = _conn()
    try:
        return [dict(r) for r in c.execute(sql, params).fetchall()]
    finally:
        c.close()


def _exec(sql: str, params=()) -> int:
    c = _conn()
    try:
        with c:
            return c.execute(sql, params).lastrowid
    finally:
        c.close()


def _j(v, default):
    if isinstance(v, (dict, list)):
        return v
    try:
        return json.loads(v) if v else default
    except (TypeError, ValueError):
        return default


def _health(level: str, reason: str, detail: Any = None, run_id: Optional[str] = None) -> None:
    E.log_health(SRC, level, (reason or "")[:300] or None, detail=detail, run_id=run_id)


def _sp(s: str) -> str:
    return re.sub(r"\s+", " ", s or "").strip()


# ---------------------------------------------------------------- 1) 받기
def normalize_url(u: str) -> Optional[str]:
    from app.modules.evidence import link_drop
    return link_drop.normalize_url(u)


def _img_kind(data: bytes) -> Optional[tuple[str, str]]:
    if data[:3] == b"\xff\xd8\xff":
        return ".jpg", "image/jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return ".png", "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp", "image/webp"
    return None


def img_size(data: bytes) -> Optional[tuple[int, int]]:
    """그림 머리에서 (가로, 세로) — PNG · JPEG · WEBP(VP8/VP8L/VP8X). 모르면 None."""
    try:
        if data[:8] == b"\x89PNG\r\n\x1a\n":
            return struct.unpack(">II", data[16:24])
        if data[:3] == b"\xff\xd8\xff":
            i = 2
            while i < len(data) - 9:
                if data[i] != 0xFF:
                    i += 1
                    continue
                m = data[i + 1]
                if m in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                    h, w = struct.unpack(">HH", data[i + 5:i + 9])
                    return w, h
                if m in (0xD8, 0x01) or 0xD0 <= m <= 0xD7:
                    i += 2
                    continue
                i += 2 + struct.unpack(">H", data[i + 2:i + 4])[0]
            return None
        if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
            ch = data[12:16]
            if ch == b"VP8X":
                return 1 + int.from_bytes(data[24:27], "little"), 1 + int.from_bytes(data[27:30], "little")
            if ch == b"VP8 ":
                w, h = struct.unpack("<HH", data[26:30])
                return w & 0x3FFF, h & 0x3FFF
            if ch == b"VP8L":
                b = data[21:25]
                return 1 + (((b[1] & 0x3F) << 8) | b[0]), 1 + (((b[3] & 0x0F) << 10) | (b[2] << 2) | ((b[1] & 0xC0) >> 6))
    except (struct.error, IndexError):
        return None
    return None


def _decode_image(item: Any) -> Optional[bytes]:
    """{"data": "base64 또는 data:image/png;base64,…"} 또는 그 글 자체 → 바이트."""
    s = item.get("data") if isinstance(item, dict) else item
    if not isinstance(s, str) or not s:
        return None
    if s.startswith("data:"):
        s = s.split(",", 1)[-1]
    try:
        return base64.b64decode(s, validate=False)
    except (binascii.Error, ValueError):
        return None


def _save_image(link_id: int, tag: str, data: bytes) -> str:
    """그림을 data/muse_charts/<링크>_<tag>.확장자 로 → 파일 이름. 형식이 아니거나 너무 크면 ValueError."""
    if len(data) > IMG_MAX_BYTES:
        raise ValueError("그림이 8MB 넘음")
    k = _img_kind(data)
    if not k:
        raise ValueError("그림 형식을 모름 (png·jpg·webp 만)")
    d = chart_dir()
    d.mkdir(parents=True, exist_ok=True)
    name = f"{int(link_id)}_{tag}{k[0]}"
    (d / name).write_bytes(data)
    return name


def attach_manual(link_id: int, text: str = "", images: Optional[list] = None) -> dict:
    """유료벽 폴백 — 본문 글·장표 그림을 손으로 붙인다. 이미 정리된 링크면 다시 대기로."""
    row = get(link_id)
    if not row:
        return {"ok": False, "error": "없는 링크 번호"}
    names = list(_j(row.get("manual_images"), []))
    bad = 0
    for it in images or []:
        data = _decode_image(it)
        try:
            if not data:
                raise ValueError("빈 그림")
            names.append(_save_image(link_id, f"m{len(names) + 1}", data))
        except ValueError:
            bad += 1
    txt = (text or "").strip()[:MANUAL_TEXT_MAX] or row.get("manual_text")
    _exec("UPDATE muse_links SET manual_text = ?, manual_images = ?, status = CASE WHEN status = 'processing' THEN status ELSE 'pending' END, "
          "error_message = NULL WHERE id = ?", (txt, json.dumps(names), int(link_id)))
    return {"ok": True, "id": int(link_id), "images": len(names), "bad_images": bad, "text_chars": len(txt or "")}


def submit(url: str, note: str = "", by: str = "muse", via: str = "api", text: str = "", images: Optional[list] = None) -> dict:
    """링크 하나 받기 → {ok, id, url, duplicate, status} | {ok: False, error}. 같은 주소면 메모·첨부만 더함."""
    raw = (url or "").strip()
    m = _URL.search(raw)
    n = normalize_url(m.group(0).rstrip(".,;:!?…'\"") if m else raw)
    if not n:
        return {"ok": False, "error": "http(s) 기사 주소가 아님"}
    note = (note or "").strip()[:NOTE_MAX] or None
    by = (by or "muse").strip()[:40] or "muse"
    old = _rows("SELECT id, status FROM muse_links WHERE url = ?", (n,))
    if old:
        lid = old[0]["id"]
        if note and old[0]["status"] != "done":
            _exec("UPDATE muse_links SET note = COALESCE(note || char(10), '') || ? WHERE id = ?", (note, lid))
        out = {"ok": True, "id": lid, "url": n, "duplicate": True, "status": old[0]["status"]}
    else:
        lid = _exec("INSERT INTO muse_links (url, raw_url, submitted_by, note, via, status, created_at) VALUES (?,?,?,?,?, 'pending', ?)",
                    (n, raw[:2000], by, note, via, _now()))
        out = {"ok": True, "id": lid, "url": n, "duplicate": False, "status": "pending"}
        _health("info", f"뮤즈 링크 받음 #{lid} ({via})", detail={"by": by, "url": n})
    if (text or "").strip() or images:
        r = attach_manual(lid, text, images)
        out["manual"] = {k: r.get(k) for k in ("images", "bad_images", "text_chars")}
        out["status"] = get(lid)["status"]
    return out


def get(link_id: int) -> Optional[dict]:
    r = _rows("SELECT * FROM muse_links WHERE id = ?", (int(link_id),))
    return r[0] if r else None


def delete(link_id: int) -> dict:
    """링크 지우기 — 이미 만든 근거 카드·그림 파일은 그대로 둔다 (근거 카드는 읽기 전용 기록)."""
    r = get(link_id)
    if not r:
        return {"ok": False, "error": "없는 링크 번호"}
    if r["status"] == "processing":
        return {"ok": False, "error": "판독 중인 링크는 끝난 뒤 지울 수 있습니다"}
    _exec("DELETE FROM muse_charts WHERE link_id = ?", (int(link_id),))
    _exec("DELETE FROM muse_links WHERE id = ?", (int(link_id),))
    _health("info", f"뮤즈 링크 지움 #{link_id}", detail={"url": r["url"]})
    return {"ok": True, "id": int(link_id)}


def retry(link_id: int) -> dict:
    r = get(link_id)
    if not r:
        return {"ok": False, "error": "없는 링크 번호"}
    _exec("UPDATE muse_links SET status = 'pending', error_message = NULL WHERE id = ? AND status != 'processing'", (int(link_id),))
    return {"ok": True, "id": int(link_id)}


# ---------------------------------------------------------------- 2) 읽기 — 본문 · 표 · 그림
def _fetch(url: str, timeout: float = 25, limit: int = HTML_MAX) -> tuple[str, str, bytes]:
    """주소 → (최종 주소, Content-Type, 바이트). 테스트가 바꿔 끼운다."""
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "ko,en;q=0.8", "Accept-Encoding": "identity"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:   # noqa: S310 — 뮤즈·병철이 넣은 http(s) 주소만
            return r.geturl(), r.headers.get("Content-Type", ""), r.read(limit + 1)
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"응답 {e.code}" + (" (유료벽·로그인 필요일 수 있음)" if e.code in (401, 402, 403) else "")) from None
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise RuntimeError(f"연결 실패: {getattr(e, 'reason', e)}") from None


def _region(html: str) -> str:
    """기사 본문 영역 — <article> (여럿이면 가장 긴 것) → <main> → 전체."""
    arts = re.findall(r"<article\b.*?</article>", html, re.S | re.I)
    if arts:
        return max(arts, key=len)
    m = re.search(r"<main\b.*?</main>", html, re.S | re.I)
    return m.group(0) if m else html


class _Tables(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tables: list[dict] = []
        self.depth = 0
        self.cur: Optional[dict] = None
        self.row: Optional[list] = None
        self.cell: Optional[list] = None
        self.head_row = False
        self.in_caption = False

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            self.depth += 1
            if self.depth == 1:
                self.cur = {"caption": "", "rows": [], "head": None}
        elif self.depth != 1:
            return
        elif tag == "caption":
            self.in_caption = True
        elif tag == "tr":
            self.row, self.head_row = [], True
        elif tag in ("td", "th") and self.row is not None:
            self.cell = []
            if tag == "td":
                self.head_row = False
        elif tag == "br" and self.cell is not None:
            self.cell.append(" ")

    def handle_endtag(self, tag):
        if tag == "table":
            if self.depth == 1 and self.cur is not None:
                self.tables.append(self.cur)
                self.cur = None
            self.depth = max(0, self.depth - 1)
        elif self.depth != 1:
            return
        elif tag == "caption":
            self.in_caption = False
        elif tag in ("td", "th") and self.cell is not None and self.row is not None:
            self.row.append(_sp("".join(self.cell))[:60])
            self.cell = None
        elif tag == "tr" and self.row is not None and self.cur is not None:
            if any(self.row):
                if self.head_row and self.cur["head"] is None and not self.cur["rows"]:
                    self.cur["head"] = self.row
                else:
                    self.cur["rows"].append(self.row)
            self.row = None

    def handle_data(self, data):
        if self.depth != 1 or self.cur is None:
            return
        if self.in_caption:
            self.cur["caption"] += data
        elif self.cell is not None:
            self.cell.append(data)


def extract_tables(html: str, source: str = "") -> list[dict]:
    """본문 속 <table> → [{title, headers, rows, source}] (2행·2열 이상만 — 배치용 표는 버림)."""
    p = _Tables()
    try:
        p.feed(html or "")
    except Exception:   # noqa: BLE001 — 깨진 HTML 이면 읽은 데까지
        pass
    out = []
    for t in p.tables:
        rows = [r[:TABLE_COLS] for r in t["rows"] if len([c for c in r if c]) >= 2]
        head = (t["head"] or [])[:TABLE_COLS]
        if not head and rows:
            head, rows = rows[0], rows[1:]
        if len(rows) < 2 or len(head) < 2:
            continue
        out.append({"title": _sp(t["caption"])[:120], "headers": head, "rows": rows[:TABLE_ROWS], "source": source})
        if len(out) >= TABLE_MAX:
            break
    return out


class _Imgs(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.imgs: list[dict] = []
        self.fig: Optional[dict] = None
        self.cap = False

    def handle_starttag(self, tag, attrs):
        a = {k.lower(): (v or "") for k, v in attrs}
        if tag == "figure":
            self.fig = {"caption": ""}
        elif tag == "figcaption":
            self.cap = True
        elif tag in ("img", "source"):
            src = a.get("data-src") or a.get("data-original") or a.get("data-lazy-src") or a.get("src") or ""
            ss = a.get("srcset") or a.get("data-srcset") or ""
            if ss:   # 가장 큰 그림
                best, bw = None, -1
                for part in ss.split(","):
                    bits = part.strip().split()
                    if not bits:
                        continue
                    w = int(re.sub(r"\D", "", bits[1]) or 0) if len(bits) > 1 and bits[1].endswith("w") else 0
                    if w >= bw:
                        best, bw = bits[0], w
                src = best or src
            if not src:
                return
            self.imgs.append({"src": src, "alt": a.get("alt") or a.get("title") or "", "cls": f"{a.get('class', '')} {a.get('id', '')}",
                              "w": a.get("width") or "", "h": a.get("height") or "", "fig": self.fig})

    def handle_endtag(self, tag):
        if tag == "figcaption":
            self.cap = False
        elif tag == "figure":
            self.fig = None

    def handle_data(self, data):
        if self.cap and self.fig is not None:
            self.fig["caption"] += data


def image_candidates(html: str, base_url: str) -> list[dict]:
    """본문 영역의 그림 → 차트 같아 보이는 것부터 [{url, alt, caption, score}] (로고·광고·아이콘·svg·gif 는 뺌)."""
    p = _Imgs()
    try:
        p.feed(html or "")
    except Exception:   # noqa: BLE001
        pass
    out, seen = [], set()
    for i, im in enumerate(p.imgs):
        src = unescape(im["src"]).strip()
        if src.startswith("data:") or not src:
            continue
        u = urljoin(base_url, src)
        if not u.startswith(("http://", "https://")) or u in seen:
            continue
        path = urlsplit(u).path.lower()
        if path.endswith((".svg", ".gif", ".ico")):
            continue
        cap = _sp((im["fig"] or {}).get("caption") or "")
        blob = f"{u} {im['alt']} {im['cls']}"
        if _SKIP_IMG.search(blob):
            continue
        try:
            if (im["w"] and int(re.sub(r"\D", "", im["w"]) or 0) < 200) or (im["h"] and int(re.sub(r"\D", "", im["h"]) or 0) < 120):
                continue
        except ValueError:
            pass
        seen.add(u)
        score = (3 if _CHART_HINT.search(f"{im['alt']} {cap} {path}") else 0) + (1 if im["fig"] is not None else 0) - i * 0.01
        out.append({"url": u, "alt": _sp(im["alt"])[:200], "caption": cap[:300], "score": score})
    out.sort(key=lambda x: -x["score"])
    return out


def parse_html(html: str, final_url: str) -> dict:
    """HTML → {title, site, published, description, text, tables, images}. 본문은 reference/reading 의 읽개 그대로."""
    from app.modules.reference import reading
    p = reading._Reader()
    try:
        p.feed(html)
    except Exception:   # noqa: BLE001
        pass
    m = p.meta
    lines = p.blocks["article"] or p.blocks["main"] or p.blocks["body"]
    seen, body = set(), []
    for ln in lines:
        if ln not in seen:
            seen.add(ln)
            body.append(ln)
    site = m.get("og:site_name") or urlsplit(final_url).netloc.removeprefix("www.")
    region = _region(html)
    return {"url": final_url, "title": unescape(m.get("og:title") or p.title.strip() or ""), "site": site,
            "published": m.get("article:published_time") or m.get("date") or None,
            "description": m.get("og:description") or m.get("description") or None,
            "text": "\n\n".join(body), "tables": extract_tables(region, site), "images": image_candidates(region, final_url)}


def fetch_article(url: str) -> dict:
    final, ctype, raw = _fetch(url)
    if "html" not in (ctype or "").lower() and not raw.lstrip()[:15].lower().startswith((b"<!doctype", b"<html")):
        raise RuntimeError(f"HTML 기사가 아님 ({ctype or '형식 모름'})")
    from app.modules.reference import reading
    doc = parse_html(reading._decode(raw[:HTML_MAX], ctype), final)
    doc["chars"] = len(doc["text"])
    return doc


def _download_images(link_id: int, cands: list[dict], limit: int = IMG_MAX) -> list[dict]:
    """후보 그림을 받아 크기·형식으로 한 번 더 거르고 저장 → [{n, name, data, mime, alt, caption, src}]. 그림 하나 실패는 건너뜀."""
    got = []
    for c in cands:
        if len(got) >= limit:
            break
        try:
            _, _, data = _fetch(c["url"], timeout=20, limit=IMG_MAX_BYTES)
            if len(data) < IMG_MIN_BYTES or len(data) > IMG_MAX_BYTES:
                continue
            k = _img_kind(data)
            sz = img_size(data)
            if not k or (sz and (sz[0] < IMG_MIN_W or sz[1] < IMG_MIN_H)):
                continue
            if sz and sz[0] / max(1, sz[1]) > 6:   # 가로로 아주 긴 띠 = 광고 배너
                continue
            n = len(got) + 1
            name = _save_image(link_id, f"img{n}", data)
            got.append({"n": n, "name": name, "data": data, "mime": k[1], "alt": c.get("alt") or "", "caption": c.get("caption") or "", "src": c["url"]})
        except Exception:   # noqa: BLE001 — 그림 하나가 안 받아져도 다음
            continue
    return got


# ---------------------------------------------------------------- 3) 판독 (Gemini 멀티모달 워터폴)
READ_PROMPT = """당신은 한국 아침 투자 신문의 자료 담당 기자입니다. 아래는 '뮤즈'가 신문에 꼭 반영하라고 남긴 기사 한 편과
그 기사 본문 속 HTML 표, 그리고 첨부한 그림(기사 속 차트·그래프·인포그래픽 후보, 순서대로 img1, img2 …)입니다.
기사·표·그림에 실제로 있는 것만 쓰세요 — 숫자·이름·날짜·인용을 지어내지 마세요. 사라·팔라 같은 투자 권유는 쓰지 않습니다.
JSON 하나로만 답하세요:
{"title_ko": "한국어 제목", "summary": "한국어 요약 3~5문장 — 무엇이 일어났나·왜 중요한가·시장/종목 영향",
 "stance": "bull|bear|neutral|mixed", "tickers": ["원문에 나온 회사의 미국·한국 티커"],
 "logic": ["핵심 논리 한 줄 (최대 4줄)"],
 "points": [{"claim": "한국어 한 문장 핵심 주장(숫자는 원문 그대로)", "tickers": [], "stance": "bull|bear|neutral|mixed",
             "speaker": "말한 사람·기관(있으면)", "quote": "원문 문장을 글자 그대로 복사한 짧은 인용(없으면 \"\")"}],
 "charts": [{"ref": "img1 또는 table1", "is_chart": 그래프·표·수치 장표면 true(사람 사진·로고·광고면 false),
             "title": "장표 제목", "claim": "이 장표가 보여 주는 핵심 변화를 한국어 한 문장으로",
             "note": "장표 해설 2~3문장 — 핵심 변화(숫자는 장표 그대로) + 투자 시사점",
             "as_of": "기준일 YYYY-MM-DD 또는 \"\"", "origin": "원자료 출처(장표에 적힌 곳)", "tickers": [], "stance": "bull|bear|neutral|mixed",
             "metrics": {"핵심 수치 이름": "값과 단위"},
             "chart_table": {"title": "표 제목", "headers": ["열 이름"], "rows": [["값"]], "source": "출처"}}]}
points 는 최대 6개. charts 는 첨부 그림과 HTML 표마다 하나씩(장표가 아니면 is_chart false). chart_table 은 그림 속 막대·선·표의 수치를 최대 12줄로."""


def lanes() -> list[str]:
    raw = os.environ.get("MUSE_LANES") or "vertex,paid"
    return [x.strip().lower() for x in raw.split(",") if x.strip().lower() in ("vertex", "paid", "free")]


def read_enabled() -> bool:
    return (os.environ.get("MUSE_READ") or "1").strip().lower() not in ("0", "false", "off", "no")


def _gemini(prompt: str, imgs: list[dict], what: str) -> tuple[dict, str]:
    """그림 여러 장 + 글 → (JSON, 통로). ib_collect.read_document 와 같은 워터폴 — 돈 드는 통로는 스위치·google_spend 를 거친다.
    vertex: vertex.generate 안에서 ready()(ENABLE_VERTEX · google_spend.allow('vertex')) → 끝나면 add.
    paid:   google_spend.allow('yt_paid') 를 먼저 묻고, 장부 add 는 youtube store._gemini_lane 안에서."""
    parts = [{"inline_data": {"mime_type": g["mime"], "data": base64.b64encode(g["data"]).decode("ascii")}} for g in imgs]
    errs = []
    for lane in lanes():
        try:
            if lane == "vertex":
                from app.modules.chat import vertex as V
                body, _ = V.generate(prompt, "", parts=parts or None, max_tokens=8192, json_mode=True, timeout=300, what=what[:120])
                if isinstance(body, str):
                    from app.modules.reference import free_llm as FL
                    body = FL._json_from(body)
            else:
                from app.modules.youtube import store as S
                full = parts + [{"text": prompt}]
                if lane == "paid":
                    from app.core import google_spend as GS
                    ok, why = GS.allow("yt_paid")
                    if not ok:
                        raise RuntimeError(f"유료 키 상한: {why}")
                    with S.paid_lane(True):
                        body, _ = S._gemini_lane(full, paid=True, json_mode=True, max_tokens=8192, low_res=False, timeout=300, model=None, published=None)
                else:
                    body, _ = S.gemini(full, json_mode=True, max_tokens=8192, low_res=False, timeout=300)
            if isinstance(body, dict):
                return body, lane
            raise RuntimeError("답이 JSON 이 아님")
        except Exception as e:   # noqa: BLE001 — 다음 통로로
            errs.append(f"{lane}: {type(e).__name__}: {str(e)[:200]}")
    raise RuntimeError("Gemini 통로가 모두 막힘 — " + " / ".join(errs or ["MUSE_LANES 가 비었음"]))


def _tables_text(tables: list[dict]) -> str:
    out = []
    for i, t in enumerate(tables, 1):
        out.append(f"[table{i}] {t.get('title') or ''}\n" + " | ".join(t["headers"]) + "\n" + "\n".join(" | ".join(r) for r in t["rows"]))
    return "\n\n".join(out)


def _clean_table(t: Any, source: str = "") -> dict:
    """{title, headers|columns, rows, source} 모양으로 맞춤. 못 쓰면 {}."""
    if not isinstance(t, dict):
        return {}
    heads = [str(c)[:40] for c in (t.get("headers") or t.get("columns") or []) if c is not None][:TABLE_COLS]
    rows = [[str(v)[:40] for v in r][:TABLE_COLS] for r in (t.get("rows") or []) if isinstance(r, list)][:TABLE_ROWS]
    if not heads or not rows:
        return {}
    return {"title": _sp(str(t.get("title") or ""))[:120], "headers": heads, "rows": rows, "source": _sp(str(t.get("source") or source))[:120]}


def _tick(xs) -> list[str]:
    return [str(t).upper() for t in xs or [] if re.match(r"^[A-Za-z0-9.\-]{1,10}$", str(t))][:8]


def _stance(s) -> str:
    s = str(s or "neutral").lower()
    return s if s in E.STANCES else "neutral"


def read_article(row: dict, doc: dict, imgs: list[dict]) -> dict:
    """본문·표·그림 → {title_ko, summary, stance, tickers, logic, points, charts[], lane, fallback}. 원문 대조를 거친 주장만."""
    from app.modules.evidence import link_drop
    note = row.get("note") or ""
    text = doc.get("text") or ""
    source = "\n".join(x for x in (doc.get("title") or "", doc.get("description") or "", text, _tables_text(doc.get("tables") or []), note) if x)
    body, lane = None, None
    if read_enabled():
        user = (f"\n\n주소: {row['url']}\n매체: {doc.get('site') or ''}\n제목: {doc.get('title') or ''}\n게시: {doc.get('published') or ''}\n"
                + (f"뮤즈 메모: {note}\n" if note else "")
                + "".join(f"img{g['n']}: alt '{g['alt']}' · 설명 '{g['caption']}'\n" for g in imgs)
                + f"\n===== 본문 =====\n{text[:TEXT_MAX] or '(본문 없음)'}\n===== 끝 =====\n"
                + (f"\n===== HTML 표 =====\n{_tables_text(doc.get('tables') or [])[:6000]}\n" if doc.get("tables") else ""))
        try:
            body, lane = _gemini(READ_PROMPT + user, imgs, f"뮤즈 링크 #{row['id']} {doc.get('site') or ''}")
        except Exception as e:   # noqa: BLE001 — 무료 LLM 정리로
            _health("warn", f"#{row['id']} Gemini 판독 실패 → 무료 정리: {str(e)[:200]}", detail={"id": row["id"]})
    if not isinstance(body, dict) or not _sp(str(body.get("summary") or "")):
        dg = link_drop.digest({**doc, "text": text}, note)
        out = {**{k: dg.get(k) for k in ("title_ko", "summary", "stance", "tickers", "points")}, "logic": [], "lane": dg.get("model") or "rule",
               "fallback": True, "charts": []}
        # 판독을 못 받아도 HTML 표는 그대로 장표로, 그림은 alt·설명이 있을 때만
        for i, t in enumerate(doc.get("tables") or [], 1):
            out["charts"].append({"ref": f"table{i}", "title": t.get("title") or f"기사 속 표 {i}", "claim": t.get("title") or f"{doc.get('site') or '기사'} 본문 표",
                                  "note": "", "chart_table": _clean_table(t, doc.get("site") or ""), "tickers": [], "stance": "neutral", "metrics": {}})
        for g in imgs:
            cl = _sp(g.get("caption") or g.get("alt") or "")
            if len(cl) >= 8:
                out["charts"].append({"ref": f"img{g['n']}", "title": cl[:80], "claim": cl[:300], "note": "", "chart_table": {}, "tickers": [],
                                      "stance": "neutral", "metrics": {}})
        return out
    pts = []
    for p in (body.get("points") or [])[:POINTS_MAX * 2]:
        v = link_drop.verify_point(p, source) if isinstance(p, dict) else None
        if v:
            pts.append(v)
        if len(pts) >= POINTS_MAX:
            break
    charts = []
    for c in body.get("charts") or []:
        if not isinstance(c, dict) or c.get("is_chart") is False:
            continue
        ref = str(c.get("ref") or "").strip().lower()
        if not re.fullmatch(r"(img|table)\d+", ref):
            continue
        charts.append({"ref": ref, "title": _sp(str(c.get("title") or ""))[:120], "claim": _sp(str(c.get("claim") or ""))[:380],
                       "note": _sp(str(c.get("note") or ""))[:420], "as_of": _sp(str(c.get("as_of") or ""))[:10],
                       "origin": _sp(str(c.get("origin") or ""))[:120], "tickers": _tick(c.get("tickers")), "stance": _stance(c.get("stance")),
                       "metrics": {str(k)[:40]: _sp(str(v))[:60] for k, v in (c.get("metrics") or {}).items() if v not in (None, "")}
                       if isinstance(c.get("metrics"), dict) else {},
                       "chart_table": _clean_table(c.get("chart_table"), c.get("origin") or doc.get("site") or "")})
    # HTML 표인데 모델이 빠뜨린 것은 원래 표 그대로
    have = {c["ref"] for c in charts}
    for i, t in enumerate(doc.get("tables") or [], 1):
        if f"table{i}" not in have:
            charts.append({"ref": f"table{i}", "title": t.get("title") or f"기사 속 표 {i}", "claim": t.get("title") or f"{doc.get('site') or '기사'} 본문 표",
                           "note": "", "chart_table": _clean_table(t, doc.get("site") or ""), "tickers": [], "stance": "neutral", "metrics": {}})
    return {"title_ko": _sp(str(body.get("title_ko") or doc.get("title") or ""))[:200], "summary": _sp(str(body.get("summary") or ""))[:1200],
            "stance": _stance(body.get("stance")), "tickers": _tick(body.get("tickers")),
            "logic": [_sp(str(x))[:200] for x in (body.get("logic") or []) if _sp(str(x))][:4], "points": pts, "charts": charts,
            "lane": lane, "fallback": False}


# ---------------------------------------------------------------- 4) 카드
def _cards(row: dict, doc: dict, rd: dict, imgs: list[dict]) -> tuple[list[int], Optional[int], list[dict]]:
    """→ (카드 id 목록, 요약 카드 id, 장표 [{ref, card_id, image, table, reading}])."""
    site = doc.get("site") or urlsplit(row["url"]).netloc.removeprefix("www.")
    name = f"{site} (Muse)"
    base = {"link": row["url"], "title": doc.get("title") or rd.get("title_ko") or "", "site": site, "muse_id": row["id"],
            "by": row.get("submitted_by") or "muse", "curated": True}
    if rd.get("fallback"):
        base["fallback"] = "무료 정리 (Gemini 판독 못 함)"
    if doc.get("manual"):
        base["manual"] = True
    pub = doc.get("published") or None
    conf = 0.5 if rd.get("fallback") else 0.65
    ids, head_id, charts = [], None, []
    head = _sp(f"{rd.get('title_ko') or doc.get('title') or ''} — {rd.get('summary') or ''}").strip(" —")
    if head:
        r = E.add_card(head[:600], SOURCE_TYPE, tickers=rd.get("tickers"), source_name=name, published_at=pub,
                       metrics={**base, "kind": "summary", "logic": rd.get("logic") or []}, stance=rd.get("stance") or "neutral",
                       source_url_or_path=row["url"], confidence=conf, raw_excerpt=(doc.get("text") or row.get("note") or "")[:500])
        ids.append(r["id"])
        head_id = r["id"]
    for p in rd.get("points") or []:
        met = {**base, "kind": "point"}
        for k in ("speaker", "quote"):
            if p.get(k):
                met[k] = p[k]
        r = E.add_card(p["claim"], SOURCE_TYPE, tickers=p.get("tickers") or rd.get("tickers"), source_name=name, published_at=pub, metrics=met,
                       stance=p.get("stance") or "neutral", source_url_or_path=row["url"], confidence=conf, raw_excerpt=p.get("quote") or None)
        ids.append(r["id"])
    by_ref = {f"img{g['n']}": g for g in imgs}
    for c in rd.get("charts") or []:
        g = by_ref.get(c["ref"])
        claim = c.get("claim") or c.get("title") or ""
        if len(_sp(claim)) < 4 or (not g and not c.get("chart_table")):
            continue
        rel = f"data/muse_charts/{g['name']}" if g else None
        met = {**base, "kind": "chart", "chart_title": c.get("title") or "", "chart_table": c.get("chart_table") or {}, "note": c.get("note") or "",
               "as_of": c.get("as_of") or "", "origin": c.get("origin") or "", "lane": rd.get("lane")}
        if rel:
            met["image_path"] = rel
        met.update({k: v for k, v in (c.get("metrics") or {}).items() if k not in META_KEYS})
        r = E.add_card(claim[:600], SOURCE_TYPE, tickers=c.get("tickers") or rd.get("tickers"), source_name=name,
                       published_at=(c.get("as_of") or pub or None), metrics=met, stance=c.get("stance") or "neutral",
                       source_url_or_path=rel or row["url"], confidence=conf, raw_excerpt=(c.get("note") or "")[:500] or None)
        ids.append(r["id"])
        charts.append({"ref": c["ref"], "card_id": r["id"], "image": g["name"] if g else None, "src": g["src"] if g else None,
                       "table": c.get("chart_table") or {}, "reading": {k: c.get(k) for k in ("title", "claim", "note", "as_of", "origin", "metrics")}})
    return ids, head_id, charts


def _fail(row: dict, err: str, run_id: Optional[str]) -> dict:
    """failed 로 적고 health_log + retry_queue (이미 대기 중인 재시도가 있으면 다시 넣지 않음)."""
    att = int(row.get("attempts") or 0) + 1
    _exec("UPDATE muse_links SET status='failed', attempts=?, error_message=?, processed_at=? WHERE id=?", (att, err[:500], _now(), row["id"]))
    _health("error", f"#{row['id']} 판독 실패: {err}", detail={"id": row["id"], "url": row["url"]}, run_id=run_id)
    job = {"kind": "muse_link", "id": row["id"]}
    try:
        c = E._conn()
        try:
            dup = c.execute("SELECT 1 FROM retry_queue WHERE source = ? AND job = ? AND status = 'pending'", (SRC, E._dumps(job))).fetchone()
        finally:
            c.close()
        if not dup:
            E.enqueue_retry(SRC, job, error=err[:300], next_at=datetime.now() + timedelta(seconds=E.BACKOFF_BASE_SEC * 10))
    except Exception:   # noqa: BLE001 — 줄에 못 넣어도 화면·/muse 로 다시 돌릴 수 있음
        pass
    return {"id": row["id"], "ok": False, "error": err, "attempts": att}


def process_one(row: dict, run_id: Optional[str] = None) -> dict:
    """링크 하나 판독 — 예외를 밖으로 던지지 않음."""
    lid = row["id"]
    _exec("UPDATE muse_links SET status='processing' WHERE id=?", (lid,))
    try:
        manual_text = (row.get("manual_text") or "").strip()
        manual_imgs = _j(row.get("manual_images"), [])
        doc, fetch_err = None, None
        try:
            doc = fetch_article(row["url"])
            if len(_sp(doc.get("text") or "")) < 200 and not doc.get("tables") and not doc.get("images"):
                raise RuntimeError("본문이 거의 없음 (유료벽·자바스크립트 전용일 수 있음)")
        except Exception as fe:   # noqa: BLE001
            fetch_err = f"{type(fe).__name__}: {str(fe)[:200]}"
            if not manual_text and not manual_imgs:
                return _fail(row, f"기사를 못 읽음 — {fetch_err} · 화면에서 본문·장표를 붙여 넣으면 그것으로 판독합니다", run_id)
            doc = {"url": row["url"], "title": "", "site": urlsplit(row["url"]).netloc.removeprefix("www."), "text": "", "description": "",
                   "tables": [], "images": []}
            _health("warn", f"#{lid} 기사를 못 읽어 붙여 넣은 본문·장표로 판독: {fetch_err}", detail={"id": lid}, run_id=run_id)
        if manual_text:
            doc["text"] = (manual_text + ("\n\n" + doc["text"] if doc.get("text") and doc["text"] not in manual_text else ""))
            doc["manual"] = True
        imgs = _download_images(lid, doc.get("images") or [])
        for nm in manual_imgs:   # 손으로 붙인 그림 (뒤에 이어 번호)
            p = chart_dir() / nm
            if p.is_file() and len(imgs) < IMG_MAX + 4:
                data = p.read_bytes()
                k = _img_kind(data)
                if k:
                    imgs.append({"n": len(imgs) + 1, "name": nm, "data": data, "mime": k[1], "alt": "붙여 넣은 장표", "caption": "", "src": None})
                    doc["manual"] = True
        rd = read_article(row, doc, imgs)
        if not rd.get("summary") and not rd.get("charts"):
            return _fail(row, "판독할 내용이 없음", run_id)
        ids, head_id, charts = _cards(row, doc, rd, imgs)
        _exec("DELETE FROM muse_charts WHERE link_id = ?", (lid,))
        for i, c in enumerate(charts, 1):
            _exec("INSERT INTO muse_charts (link_id, n, kind, image, src_url, chart_table, reading, card_id, created_at) VALUES (?,?,?,?,?,?,?,?,?)",
                  (lid, i, "img" if c["image"] else "table", c["image"], c["src"], json.dumps(c["table"], ensure_ascii=False),
                   json.dumps(c["reading"], ensure_ascii=False), c["card_id"], _now()))
        dg = {k: rd.get(k) for k in ("title_ko", "summary", "stance", "tickers", "logic", "points", "lane", "fallback")}
        dg["fetch_error"] = fetch_err
        _exec("UPDATE muse_links SET status='done', attempts=attempts+1, processed_at=?, title=?, site=?, published_at=?, evidence_card_id=?, "
              "digest=?, card_ids=?, error_message=NULL WHERE id=?",
              (_now(), (doc.get("title") or rd.get("title_ko") or "")[:300], doc.get("site"), doc.get("published"), head_id,
               json.dumps(dg, ensure_ascii=False), json.dumps(ids), lid))
        _health("info", f"#{lid} 판독 → 카드 {len(ids)}장 (장표 {len(charts)})", detail={"id": lid, "lane": rd.get("lane")}, run_id=run_id)
        return {"id": lid, "ok": True, "cards": len(ids), "charts": len(charts), "lane": rd.get("lane")}
    except Exception as e:   # noqa: BLE001 — 링크 하나가 무너져도 다음은 계속
        return _fail(row, f"{type(e).__name__}: {str(e)[:300]}", run_id)


def enabled() -> bool:
    return (os.environ.get("MUSE_LINKS") or "1").strip().lower() not in ("0", "false", "off", "no")


def _max() -> int:
    try:
        return max(1, int(os.environ.get("MUSE_MAX") or 20))
    except ValueError:
        return 20


def process(limit: Optional[int] = None, run_id: Optional[str] = None) -> dict:
    """대기(pending) 링크를 오래된 것부터. 30분 넘게 processing 에 멈춘 것(서버가 꺼졌던 경우)은 대기로 되돌림."""
    stale = (_clock() - timedelta(minutes=30)).strftime(TS)
    _exec("UPDATE muse_links SET status='pending' WHERE status='processing' AND COALESCE(processed_at, created_at) < ?", (stale,))
    rows = _rows("SELECT * FROM muse_links WHERE status = 'pending' ORDER BY created_at, id LIMIT ?", (limit or _max(),))
    res = [process_one(r, run_id) for r in rows]
    return {"processed": len(res), "ok": sum(1 for r in res if r["ok"]), "failed": [r for r in res if not r["ok"]]}


def run_retries(limit: int = 10, run_id: Optional[str] = None) -> dict:
    """retry_queue 의 muse_link 일 — 차례가 된 실패 링크를 다시 판독 (지수 백오프 · 5번이면 dead)."""
    done = failed = 0
    for r in E.due_retries(source=SRC, limit=limit):
        job = r["job"] if isinstance(r["job"], dict) else {}
        row = get(job.get("id") or 0) if job.get("kind") == "muse_link" else None
        if not row or row["status"] == "done":
            E.mark_retry(r["id"], True)
            continue
        res = process_one(row, run_id or f"retry{r['id']}")
        E.mark_retry(r["id"], res["ok"], error=None if res["ok"] else res.get("error"))
        if res["ok"]:
            done += 1
        else:
            failed += 1
    return {"done": done, "failed": failed}


def run(run_id: Optional[str] = None, limit: Optional[int] = None) -> dict:
    """대기 링크 판독 + 차례가 된 재시도. 다른 차례가 돌고 있으면 {'busy': True}. MUSE_LINKS=0 이면 쉼(받기만)."""
    if not enabled():
        return {"skip": "MUSE_LINKS=0"}
    if not _LOCK.acquire(blocking=False):
        return {"busy": True}
    state["running"] = True
    try:
        out = process(limit, run_id)
        try:
            out["retries"] = run_retries(run_id=run_id)
        except Exception as e:   # noqa: BLE001
            out["retries"] = {"error": str(e)[:200]}
        state.update(last=out, last_at=_now())
        return out
    finally:
        state["running"] = False
        _LOCK.release()


def run_background(limit: Optional[int] = None) -> bool:
    if state["running"] or not enabled():
        return False
    threading.Thread(target=run, kwargs={"limit": limit}, daemon=True, name="muse-links").start()
    return True


# ---------------------------------------------------------------- 보기
def charts_of(link_id: int) -> list[dict]:
    out = []
    for c in _rows("SELECT * FROM muse_charts WHERE link_id = ? ORDER BY n", (int(link_id),)):
        rd = _j(c.get("reading"), {})
        out.append({"id": c["id"], "n": c["n"], "kind": c["kind"], "card_id": c["card_id"],
                    "image": f"/api/muse/charts/{c['id']}/image" if c.get("image") else None,
                    "table": _j(c.get("chart_table"), {}), "title": rd.get("title"), "claim": rd.get("claim"), "note": rd.get("note")})
    return out


def chart_file(chart_id: int) -> Optional[Path]:
    r = _rows("SELECT image FROM muse_charts WHERE id = ?", (int(chart_id),))
    return resolve(r[0]["image"]) if r and r[0].get("image") else None


def resolve(rel: str) -> Optional[Path]:
    """'data/muse_charts/파일' 또는 '파일' → 실제 파일 (data/muse_charts 밖이면 None)."""
    rel = str(rel or "").replace("\\", "/")
    if not rel or rel.startswith("http"):
        return None
    base = chart_dir().resolve()
    p = (base / rel.split("muse_charts/", 1)[-1]).resolve()
    try:
        p.relative_to(base)
    except ValueError:
        return None
    return p if p.is_file() and p.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp") else None


def _view(r: dict, full: bool = True) -> dict:
    dg = _j(r.get("digest"), {}) or {}
    out = {k: r.get(k) for k in ("id", "url", "submitted_by", "note", "status", "title", "published_at", "evidence_card_id", "error_message",
                                 "created_at", "via", "site", "attempts", "processed_at")}
    out.update(title_ko=dg.get("title_ko"), summary=dg.get("summary") if full else (dg.get("summary") or "")[:200] or None,
               stance=dg.get("stance"), tickers=dg.get("tickers") or [], lane=dg.get("lane"), fallback=bool(dg.get("fallback")),
               cards=_j(r.get("card_ids"), []), manual=bool(r.get("manual_text") or _j(r.get("manual_images"), [])))
    if full:
        out["logic"] = dg.get("logic") or []
        out["points"] = dg.get("points") or []
        out["charts"] = charts_of(r["id"])
    return out


def list_links(status: Optional[str] = None, limit: int = 30, full: bool = True) -> list[dict]:
    sql, params = "SELECT * FROM muse_links", []
    if status:
        sql += " WHERE status = ?"
        params.append(status)
    sql += " ORDER BY id DESC LIMIT ?"
    params.append(max(1, min(int(limit), 300)))
    return [_view(r, full) for r in _rows(sql, params)]


def counts() -> dict:
    c = {s: 0 for s in STATUSES}
    c.update({r["status"]: r["n"] for r in _rows("SELECT status, COUNT(*) AS n FROM muse_links GROUP BY status")})
    return c


def health_line() -> str:
    c = counts()
    return f"🎙 muse.links — 대기 {c['pending']} · 판독 중 {c['processing']} · 완료 {c['done']} · 실패 {c['failed']}"


def status_text(limit: int = 10) -> str:
    lines = [health_line()]
    for x in list_links(limit=limit, full=False):
        mark = {"done": "✅", "pending": "⏳", "processing": "🔄", "failed": "⚠"}.get(x["status"], "·")
        lines.append(f"{mark} #{x['id']} {(x.get('title_ko') or x.get('title') or x['url'])[:70]}"
                     + (f" — {x['error_message'][:80]}" if x["status"] == "failed" and x.get("error_message") else ""))
    return "\n".join(lines)


# ---------------------------------------------------------------- 5) 신문
def window_hours(now: datetime) -> int:
    return 72 if now.weekday() == 0 else 24


def fresh_card_ids(since: str) -> list[int]:
    """since 뒤 '등록된' 링크(정리 완료)의 카드 id — 수집 시각과 상관없이 신선도 창 안으로 친다."""
    ids: list[int] = []
    for r in _rows("SELECT card_ids FROM muse_links WHERE status = 'done' AND created_at >= ?", (since,)):
        ids += [int(i) for i in _j(r.get("card_ids"), []) if str(i).isdigit()]
    return ids


def paper_items(since: str, cutoff: str, now: Optional[datetime] = None, limit: int = PAPER_MAX) -> list[dict]:
    """이번 호 재료 — 지난 호 뒤 정리됐거나 최근 24시간(월 72시간) 안에 등록된 완료 링크."""
    now = now or datetime.strptime(str(cutoff)[:19], TS)
    fresh = (now - timedelta(hours=window_hours(now))).strftime(TS)
    out = []
    for r in _rows("SELECT * FROM muse_links WHERE status = 'done' AND processed_at <= ? AND (processed_at > ? OR created_at >= ?) "
                   "ORDER BY created_at, id LIMIT ?", (cutoff, since, fresh, max(1, limit))):
        dg = _j(r.get("digest"), {}) or {}
        out.append({"id": f"muse:{r['id']}", "url": r["url"], "site": r.get("site") or urlsplit(r["url"]).netloc, "title": r.get("title") or "",
                    "title_ko": dg.get("title_ko") or "", "summary": dg.get("summary") or "", "stance": dg.get("stance") or "neutral",
                    "tickers": dg.get("tickers") or [], "logic": dg.get("logic") or [], "points": dg.get("points") or [],
                    "note": (r.get("note") or "")[:300], "published": r.get("published_at"),
                    "charts": [f"ev:{c['card_id']}" for c in charts_of(r["id"]) if c.get("card_id")]})
    return out


def brief_lines(items: list[dict]) -> list[str]:
    """신문 재료 '[뮤즈 자료 …]' — 별도 코너 금지, 관련 기사 본문에 녹이고 장표는 그 기사 박스(boxes)에."""
    if not items:
        return []
    L = ["\n[뮤즈 자료 — 뮤즈(Muse)가 신문에 꼭 반영하라고 직접 골라 남긴 기사. 따로 목록·코너로 쓰지 말고, 이 이슈를 다루는 기사 본문 안에 "
         "근거·맥락으로 녹이고 매체 이름을 밝힐 것. 각 자료의 '장표' id(ev:…)는 그 기사 자리의 boxes 에 넣어 본문 안에 장표가 펼쳐 실리게 할 것 "
         "(장표 아래 해설·[Muse] 배지는 자동). 요약·주장은 그 매체의 보도이며 숫자는 적힌 그대로만]"]
    for x in items:
        L.append(f"- {x['id']} [{x['site']}" + (f" · {str(x['published'])[:10]}" if x.get("published") else "") + f"] 「{x['title_ko'] or x['title']}」"
                 + f" | 입장 {x['stance']}" + (f" | 종목 {', '.join(x['tickers'])}" if x.get("tickers") else "")
                 + (f" | 장표 {', '.join(x['charts'])}" if x.get("charts") else ""))
        if x.get("summary"):
            L.append(f"  요약: {x['summary']}")
        for lg in x.get("logic") or []:
            L.append(f"  논리: {lg}")
        for p in x.get("points") or []:
            L.append(f"  · {p['claim']}" + (f" — {p['speaker']}" if p.get("speaker") else "") + (f" (원문: \"{p['quote']}\")" if p.get("quote") else ""))
        if x.get("note"):
            L.append(f"  뮤즈 메모: {x['note']}")
    return L
