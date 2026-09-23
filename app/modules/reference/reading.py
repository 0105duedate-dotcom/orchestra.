"""읽기 파이프라인: 웹의 인문학·철학 글을 읽고 '글'로 저장한다.

흐름
1. 찾기   — config/reading_sources.json 의 사이트 목록(또는 Claude 가 브라우저로 찾은 글)
2. 읽기   — Claude 가 데스크톱 앱 브라우저로 직접 읽거나, fetch_web_text(url) 로 노트북이 본문을 받아 Claude 에게 넘긴다
3. 저장   — save_reading(): 요약(Claude 가 쓴 말)·짧은 인용·키워드·종류(영화/철학/음악/책)·내용 주제
4. 연결   — 저장하면 자동 연결(links.update_links)과 주제 색인(themes)이 바로 붙는다

저작권: 원문 전체는 저장하지 않는다. 링크 + Claude 가 쓴 요약 + 300자 이하 인용만 남긴다.
"""
import html
import json
import re
import threading
import urllib.error
import urllib.request
from html.parser import HTMLParser
from typing import Optional
from urllib.parse import urlsplit

from datetime import datetime

from app.core.db import DB_PATH, ROOT_DIR
from app.modules.reference import links, store, themes

SOURCES = ROOT_DIR / "config" / "reading_sources.json"
QUEUE = DB_PATH.parent / "reading_queue.json"   # 병철이 '이 글 읽어 줘' 하고 넣어 둔 주소들
_qlock = threading.Lock()
EXCERPT_MAX = 300
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/128.0 Safari/537.36 orchestra-reader")


def sources() -> dict:
    try:
        return json.loads(SOURCES.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise store.ReferenceRuleError(f"config/reading_sources.json 을 읽지 못했습니다: {e}") from None


# ---------------------------------------------------------------- 읽을 글 대기열 (병철 → Claude)

def _load_queue() -> list[dict]:
    try:
        return json.loads(QUEUE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def _save_queue(q: list[dict]) -> None:
    QUEUE.parent.mkdir(parents=True, exist_ok=True)
    QUEUE.write_text(json.dumps(q, ensure_ascii=False, indent=1), encoding="utf-8")


def queue_list() -> list[dict]:
    return _load_queue()


def queue_add(url: str, note: Optional[str] = None, who: str = "byeong") -> list[dict]:
    url = (url or "").strip()
    if not re.match(r"^https?://", url, re.I):
        raise store.ReferenceRuleError("http:// 또는 https:// 로 시작하는 주소를 넣어 주세요.")
    with _qlock:
        q = _load_queue()
        if not any(x["url"] == url for x in q):
            q.append({"url": url, "note": (note or "").strip() or None, "by": who,
                      "added_at": datetime.now().strftime("%Y-%m-%d %H:%M")})
            _save_queue(q)
    return q


def queue_remove(url: str) -> list[dict]:
    with _qlock:
        q = [x for x in _load_queue() if x["url"] != (url or "").strip()]
        _save_queue(q)
    return q


# ---------------------------------------------------------------- 본문 받기 (노트북 쪽, 브라우저 없이)

_SKIP = {"script", "style", "noscript", "nav", "header", "footer", "aside", "form", "svg", "button", "iframe", "figure"}
_BLOCK = {"p", "h1", "h2", "h3", "h4", "li", "blockquote", "pre"}


class _Reader(HTMLParser):
    """<article> 이 있으면 그 안만, 없으면 <main>, 그것도 없으면 <body> 전체에서 문단 글을 모은다."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.meta: dict[str, str] = {}
        self.title = ""
        self._in_title = False
        self.skip = 0
        self.zone: list[str] = []          # 지금 열려 있는 article/main
        self.blocks = {"article": [], "main": [], "body": []}
        self.cur: Optional[list[str]] = None
        self.cur_tag = ""

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "meta":
            k = (a.get("property") or a.get("name") or "").lower()
            if k and a.get("content"):
                self.meta.setdefault(k, a["content"].strip())
        elif tag == "title":
            self._in_title = True
        if tag in _SKIP:
            self.skip += 1
        if tag in ("article", "main"):
            self.zone.append(tag)
        if tag in _BLOCK and not self.skip:
            self.cur, self.cur_tag = [], tag
        if tag == "br" and self.cur is not None:
            self.cur.append(" ")

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False
        if tag in _SKIP and self.skip:
            self.skip -= 1
        if tag in _BLOCK and self.cur is not None and tag == self.cur_tag:
            text = re.sub(r"\s+", " ", "".join(self.cur)).strip()
            if len(text) >= 25 or (tag.startswith("h") and text):
                line = f"## {text}" if tag in ("h1", "h2", "h3") else text
                self.blocks["body"].append(line)
                for z in set(self.zone):
                    self.blocks[z].append(line)
            self.cur = None
        if tag in ("article", "main") and tag in self.zone:
            self.zone.remove(tag)

    def handle_data(self, data):
        if self._in_title:
            self.title += data
        if self.cur is not None and not self.skip:
            self.cur.append(data)


def _decode(raw: bytes, content_type: str) -> str:
    m = re.search(r"charset=([\w-]+)", content_type or "", re.I) or \
        re.search(rb'<meta[^>]+charset=["\']?([\w-]+)', raw[:4000], re.I)
    enc = (m.group(1).decode() if isinstance(m.group(1), bytes) else m.group(1)) if m else "utf-8"
    try:
        return raw.decode(enc, errors="replace")
    except LookupError:
        return raw.decode("utf-8", errors="replace")


def fetch_web_text(url: str, max_chars: int = 20000, timeout: int = 25) -> dict:
    """글 주소에서 제목·글쓴이·사이트·본문을 뽑는다. 로그인·자바스크립트로만 보이는 글은 못 읽는다(그땐 브라우저로)."""
    if not re.match(r"^https?://", url or "", re.I):
        raise store.ReferenceRuleError("http:// 또는 https:// 로 시작하는 주소를 주세요.")
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "ko,en;q=0.8",
                                               "Accept-Encoding": "identity"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as res:
            final = res.geturl()
            ctype = res.headers.get("Content-Type", "")
            raw = res.read(3_000_000)
    except urllib.error.HTTPError as e:
        raise store.ReferenceRuleError(f"{url} 응답 {e.code} — 브라우저로 읽어 주세요.") from None
    except (urllib.error.URLError, TimeoutError) as e:
        raise store.ReferenceRuleError(f"{url} 에 연결하지 못함: {getattr(e, 'reason', e)}") from None
    if "html" not in ctype and not raw.lstrip()[:15].lower().startswith((b"<!doctype", b"<html")):
        raise store.ReferenceRuleError(f"HTML 문서가 아닙니다 ({ctype or '형식 모름'}).")
    p = _Reader()
    p.feed(_decode(raw, ctype))
    m = p.meta
    lines = p.blocks["article"] or p.blocks["main"] or p.blocks["body"]
    # 같은 줄이 두 번(모바일·PC 복제 등) 나오면 한 번만
    seen, body = set(), []
    for ln in lines:
        if ln not in seen:
            seen.add(ln)
            body.append(ln)
    text = "\n\n".join(body)
    return {
        "url": final,
        "title": html.unescape(m.get("og:title") or p.title.strip() or ""),
        "author": m.get("author") or m.get("article:author") or m.get("byl") or None,
        "site": m.get("og:site_name") or urlsplit(final).netloc.removeprefix("www."),
        "published": m.get("article:published_time") or m.get("date") or None,
        "description": m.get("og:description") or m.get("description") or None,
        "chars": len(text),
        "truncated": len(text) > max_chars,
        "text": text[:max_chars],
    }


# ---------------------------------------------------------------- 저장

def save_reading(url: str, title: str, topic: str, summary: str, created_by: str = "claude",
                 author: Optional[str] = None, site: Optional[str] = None, excerpt: Optional[str] = None,
                 keywords=None, themes_in: Optional[list[dict]] = None, note: Optional[str] = None) -> dict:
    """읽은 글 한 편을 '글'로 저장한다. 같은 주소가 이미 '글'로 있으면 요약·키워드를 새로 고친다.

    themes_in: [{"name": "기억과 시간", "reason": "…", "weight": 1}] — 없으면 나중에 index_reference 로 붙여도 된다.
    """
    title, summary, topic = (title or "").strip(), (summary or "").strip(), (topic or "").strip()
    if not title:
        raise store.ReferenceRuleError("글 제목이 필요합니다.")
    if len(summary) < 40:
        raise store.ReferenceRuleError("요약은 40자 이상, 무엇을 말하는 글인지 알 수 있게 적어 주세요.")
    if not topic:
        raise store.ReferenceRuleError(f"종류(topic)를 정해 주세요: {', '.join(store.REF_TOPICS)} 중 가장 가까운 것.")
    excerpt = (excerpt or "").strip() or None
    if excerpt and len(excerpt) > EXCERPT_MAX:
        raise store.ReferenceRuleError(f"인용은 {EXCERPT_MAX}자 이하로 (원문 전체를 옮기지 않기 위해). 지금 {len(excerpt)}자.")
    link = store.normalize_permalink(url)
    conn = store.get_conn()
    try:
        old = conn.execute("SELECT id, medium FROM refs WHERE permalink = ?", (link,)).fetchone()
    finally:
        conn.close()
    if old and old["medium"] != "글":
        raise store.DuplicateReference(f"같은 주소가 게시물 #{old['id']} 로 저장돼 있습니다.", old["id"])
    if old:
        ref = store.update_reference(old["id"], created_by, title=title, topic=topic, author=author,
                                     caption=excerpt, content_desc=summary, keywords=keywords,
                                     **({"note": note} if note else {}))
        if site:
            c = store.get_conn()
            try:
                with c:
                    c.execute("UPDATE refs SET site = ? WHERE id = ?", (site.strip(), ref["id"]))
            finally:
                c.close()
        action = "갱신"
    else:
        ref = store.insert_reference(created_by, topic=topic, title=title, permalink=link, author=author,
                                     caption=excerpt, note=note, content_desc=summary, keywords=keywords,
                                     source="web", medium="글", site=site)
        action = "새로 저장"
    got_themes = themes.assign(ref["id"], themes_in or [], created_by) if themes_in else []
    if any(x["url"] in (url, link) for x in _load_queue()):
        queue_remove(url)
        queue_remove(link)
    made = links.update_links([ref["id"]])
    return {"action": action, "reference": store.get_reference(ref["id"]), "themes": got_themes, "links": made}
