"""글로벌 IB 리서치 & 장표 Inbox → 근거 카드 (v59 Step 3, 2026-12-01).

세 갈래 — 모두 evidence store.add_card 로 같은 모양의 카드가 된다.
  1) 공개 피드 (source_type='ib_public')  : Goldman Sachs Insights · Morgan Stanley Thoughts on the Market · BlackRock Weekly Commentary …
     목록은 config/ib_sources.json "public_feeds" (rss · google_news 검색어 · page 한 장). 글 하나 = 카드 하나(제목 + 첫 문장).
  2) 비공개 IB 인용 레이더 (source_type='news_quote') : 구글 뉴스 RSS 에 '(증권사들) (target price OR upgrade OR downgrade) when:1d'
     같은 검색어("quote_radar") → 기사 제목에서 증권사 · 종목 · 목표가 · 의견(상향·하향)을 규칙으로 뽑는다.
     무료 글 정리 LLM(Jev 배차 일 'evidence.ib_quote')이 되면 종목·목표가를 한 번 더 채운다 — 막히면 규칙만.
  3) 로컬 inbox (source_type='ib_report' | 'chart') : C:\\orchestra\\inbox\\ib_reports\\ 에 병철이 넣은 PDF·PNG·JPG 를
     Gemini 가 직접 보고 종목·주장·숫자를 뽑는다. 처리한 파일은 지우지 않고 _done\\ 으로 옮기고, 내용 지문(sha1)을
     표 ib_inbox_files 에 적어 같은 파일을 두 번 읽지 않는다.
     Gemini 통로 순서 = IB_INBOX_LANES (기본 'free,vertex'): 무료 키 → Vertex(vertex.generate — ENABLE_VERTEX 스위치·google_spend 상한 자동).
     'paid'(AI Studio 유료 키, google_spend 'yt_paid' 장부)는 IB_INBOX_LANES 에 직접 넣을 때만.

소스마다 격리: 한 소스가 실패해도 나머지는 계속 — 실패는 health_log(error) + retry_queue(같은 일이 이미 줄에 있으면 또 넣지 않음).
"""
from __future__ import annotations

import base64
import email.utils
import hashlib
import json
import os
import re
import shutil
import threading
import time
import urllib.parse
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from html import unescape
from pathlib import Path
from typing import Any, Optional

from app.core.db import ROOT_DIR
from app.modules.evidence import store as E

CONFIG_PATH = ROOT_DIR / "config" / "ib_sources.json"
INBOX_DIR = ROOT_DIR / "inbox" / "ib_reports"
DONE_NAME = "_done"

SRC_PUBLIC = "ib.public"      # health_log · retry_queue 소스 이름
SRC_QUOTE = "ib.quote"
SRC_INBOX = "ib.inbox"

PER_FEED = 15                 # 공개 피드마다 최신 몇 개
MAX_FILE_MB = 18              # Gemini 에 한 번에 보낼 수 있는 크기 (inline 20MB 아래)
FILE_TYPES = {".pdf": "application/pdf", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"

_BULL = ("upgrade", "raises", "raised", "lifts", "boosts", "outperform", "overweight", "buy rating", "bullish", "upside",
         "상향", "매수", "호재", "상승", "강세")
_BEAR = ("downgrade", "cuts", "cut ", "lowers", "lowered", "slashes", "underperform", "underweight", "sell rating", "bearish",
         "downside", "하향", "매도", "악재", "하락", "약세")


# ---------------------------------------------------------------- 설정 · 공통

def config() -> dict:
    try:
        return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _fetch(url: str) -> bytes:
    """주소 하나를 받아 온다 (테스트는 이 함수를 가짜로 바꾼다)."""
    from app.modules.finance import collect
    return collect._get(url, ua=UA, timeout=30, headers={"Accept": "application/rss+xml, application/xml;q=0.9, text/html;q=0.8, */*;q=0.5"})


def google_news_url(q: str) -> str:
    return f"https://news.google.com/rss/search?q={urllib.parse.quote(q)}&hl=en-US&gl=US&ceid=US:en"


def _clean(s: str, n: int = 400) -> str:
    s = unescape(re.sub(r"<[^>]+>", " ", s or ""))
    return re.sub(r"\s+", " ", s).strip()[:n]


def _when(s: str) -> Optional[str]:
    """RSS(RFC 822)·Atom(ISO) 시각 → 한국 시각 'YYYY-MM-DD HH:MM'."""
    s = (s or "").strip()
    if not s:
        return None
    t = None
    try:
        t = email.utils.parsedate_to_datetime(s)
    except (TypeError, ValueError, IndexError):
        try:
            t = datetime.fromisoformat(s.replace("Z", "+00:00"))
        except ValueError:
            return None
    if t is None:
        return None
    if t.tzinfo is None:
        t = t.replace(tzinfo=timezone.utc)
    return (t.astimezone(timezone.utc) + timedelta(hours=9)).strftime("%Y-%m-%d %H:%M")


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def parse_feed(raw: bytes) -> list[dict]:
    """RSS 또는 Atom → [{title, url, summary, published, publisher}]. 모양이 틀리면 ValueError."""
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as e:
        raise ValueError(f"RSS 를 읽지 못함 ({e})") from None
    out = []
    for it in root.iter():
        name = _local(it.tag)
        if name not in ("item", "entry"):
            continue
        kids = {_local(c.tag): c for c in it}
        title = _clean((kids["title"].text if "title" in kids else "") or "", 300)
        link = ""
        if "link" in kids:
            link = (kids["link"].text or "").strip() or kids["link"].get("href", "")
        summ = ""
        for k in ("description", "summary", "content", "encoded"):
            if k in kids and (kids[k].text or "").strip():
                summ = _clean(kids[k].text, 600)
                break
        pub = None
        for k in ("pubDate", "published", "updated", "date"):
            if k in kids and kids[k].text:
                pub = _when(kids[k].text)
                if pub:
                    break
        publisher = (kids["source"].text or "").strip() if "source" in kids and kids["source"].text else None
        if publisher and title.endswith(f" - {publisher}"):   # 구글 뉴스는 제목 끝에 언론사를 붙임
            title = title[: -len(publisher) - 3].strip()
        if summ and summ.lower().startswith(title.lower()[:40]):
            summ = ""                                         # 구글 뉴스 요약 = 제목 되풀이
        if title and link:
            out.append({"title": title, "url": link, "summary": summ, "published": pub, "publisher": publisher})
    if not out and _local(root.tag) not in ("rss", "feed", "RDF"):
        raise ValueError("RSS·Atom 모양이 아님")
    return out


def _stance(text: str) -> str:
    low = (text or "").lower()
    up = any(k in low for k in _BULL)
    down = any(k in low for k in _BEAR)
    return "mixed" if up and down else "bull" if up else "bear" if down else "neutral"


def find_tickers(text: str, names: Optional[dict] = None) -> list[str]:
    """(NASDAQ:NVDA) · (NVDA) · $NVDA · 회사 이름(config company_tickers) → 티커."""
    out: list[str] = []
    for m in re.finditer(r"\((?:(?:NASDAQ|NYSE|AMEX|NYSEARCA)\s*:\s*)?([A-Z]{1,5}(?:\.[A-Z])?)\)|\$([A-Z]{1,5})\b|(?:NASDAQ|NYSE)\s*:\s*([A-Z]{1,5})", text or ""):
        t = next(g for g in m.groups() if g)
        if t not in out and t not in ("CEO", "CFO", "AI", "US", "PT", "EPS", "ETF", "IPO", "GDP"):
            out.append(t)
    low = (text or "").lower()
    for name, tk in (names if names is not None else config().get("company_tickers") or {}).items():
        if re.search(r"(?<![a-z0-9])" + re.escape(name.lower()) + r"(?![a-z0-9])", low) and tk not in out:
            out.append(tk)
    return out


def _pending(source: str, job: dict) -> bool:
    conn = E._conn()
    try:
        return conn.execute("SELECT 1 FROM retry_queue WHERE source = ? AND job = ? AND status = 'pending'",
                            (source, E._dumps(job))).fetchone() is not None
    finally:
        conn.close()


def _fail(source: str, job: dict, e: BaseException, run_id: Optional[str]) -> str:
    msg = f"{type(e).__name__}: {str(e)[:300]}"
    E.log_health(source, "error", msg, {**job}, run_id=run_id)
    try:
        if not _pending(source, job):
            E.enqueue_retry(source, job, error=msg, next_at=datetime.now() + timedelta(seconds=E.BACKOFF_BASE_SEC))
    except Exception:   # noqa: BLE001 — 줄에 못 넣어도 다음 정기 수집이 다시 함
        pass
    return msg


def _rid() -> str:
    return datetime.now().strftime("%Y%m%d%H%M%S")


# ---------------------------------------------------------------- 1) 공개 피드

def _feed_items(feed: dict) -> list[dict]:
    kind = (feed.get("kind") or "rss").lower()
    if kind == "google_news":
        return parse_feed(_fetch(google_news_url(feed["q"])))[:PER_FEED]
    if kind == "rss":
        return parse_feed(_fetch(feed["url"]))[:PER_FEED]
    if kind == "page":
        html = _fetch(feed["url"]).decode("utf-8", "replace")

        def meta(prop: str) -> str:
            m = re.search(r'<meta[^>]+(?:property|name)=["\']' + re.escape(prop) + r'["\'][^>]*content=["\']([^"\']*)', html, re.I)
            return _clean(m.group(1), 600) if m else ""
        title = meta("og:title") or _clean((re.search(r"<title[^>]*>(.*?)</title>", html, re.I | re.S) or [None, ""])[1], 300)
        if not title:
            raise ValueError("페이지에서 제목을 찾지 못함")
        return [{"title": title, "url": feed["url"], "summary": meta("og:description") or meta("description"),
                 "published": _when(meta("article:modified_time") or meta("article:published_time")), "publisher": None}]
    raise ValueError(f"모르는 kind: {kind}")


def _first_sentence(s: str, n: int = 240) -> str:
    s = (s or "").strip()
    m = re.match(r"(.{20,}?[.!?。])(\s|$)", s)
    return (m.group(1) if m else s)[:n]


# ---- v70 (병철 2026-12-10 'IB 소식 실제 유입 점검') — DB 를 보니 ① 공개 피드(구글 뉴스 검색)가 2023·2025년 옛 글을 새 카드로 넣고
#      ② 같은 제목이 주소만 달리 두 번 들어오고 ③ 'Thoughts on the Market' 검색이 그 기관과 상관없는 일반 기사를 끌어왔다.
#      → 신선도 게이트(평일 24시간 · 월요일 72시간 + 여유 FRESH_SLACK_H) · 같은 제목 막기 · 구글 뉴스 검색 피드는 기관 이름이 있어야.
FRESH_SLACK_H = 12            # 수집 주기(몇 시간)만큼 여유 — 창 끝에 걸린 글을 놓치지 않게


def _clock() -> datetime:
    """지금 시각 (테스트가 바꿔 끼운다)."""
    return datetime.now()


def fresh_cutoff(now: Optional[datetime] = None) -> str:
    """이보다 먼저 게시된 글은 '옛 글'로 버린다 — 'YYYY-MM-DD HH:MM' (한국 시각)."""
    from app.modules.evidence.houses import window_hours
    now = now or _clock()
    return (now - timedelta(hours=window_hours(now) + FRESH_SLACK_H)).strftime("%Y-%m-%d %H:%M")


def _stale(published: Optional[str], cutoff: str) -> bool:
    """게시 시각이 있고 창보다 오래됐으면 True (시각을 모르면 버리지 않음)."""
    return bool(published) and str(published)[:16] < cutoff


def _norm_title(t: str) -> str:
    return re.sub(r"[^a-z0-9가-힣]+", " ", (t or "").lower()).strip()


def _title_seen(source_type: str, title: str, days: int = 14) -> bool:
    """같은 종류 카드 가운데 같은 제목(대소문자·문장부호 무시)이 최근 days 일 안에 이미 있나."""
    n = _norm_title(title)
    if len(n) < 12:
        return False
    since = (_clock() - timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S")
    conn = E._conn()
    try:
        rows = conn.execute("SELECT claim, raw_excerpt FROM evidence_cards WHERE source_type = ? AND collected_at > ? ORDER BY id DESC LIMIT 400",
                            (source_type, since)).fetchall()
    finally:
        conn.close()
    return any(_norm_title(str(r["claim"] or "")).startswith(n) or _norm_title(str(r["raw_excerpt"] or "")) == n for r in rows)


def collect_feed(feed: dict, run_id: Optional[str] = None) -> dict:
    """공개 피드 하나 → 카드. 예외는 밖으로 던진다 (run_public 이 격리).
    v70: 옛 글(신선도 창 밖) · 이미 실은 같은 제목 · (구글 뉴스 검색 피드에서) 기관 이름이 없는 일반 기사는 버림 — 까닭은 health_log 에 개수로."""
    from app.modules.evidence.houses import house_of, houses_in
    items = _feed_items(feed)
    cut = fresh_cutoff()
    need_house = (feed.get("kind") or "rss").lower() == "google_news" and feed.get("need_house", True)
    feed_house = house_of(feed["name"])
    made = existed = stale = dup = noise = 0
    seen: set[str] = set()
    for it in items:
        if _stale(it.get("published"), cut):
            stale += 1
            continue
        nt = _norm_title(it["title"])
        if nt in seen or _title_seen("ib_public", it["title"]):
            dup += 1
            continue
        seen.add(nt)
        if need_house and feed_house and feed_house not in houses_in(f"{it['title']} {it.get('summary') or ''} {it.get('publisher') or ''}"):
            noise += 1
            continue
        lead = _first_sentence(it.get("summary") or "")
        claim = it["title"] if not lead else f"{it['title']} — {lead}"
        got = E.add_card(claim[:400], "ib_public", tickers=find_tickers(f"{it['title']} {it.get('summary') or ''}"),
                         source_name=feed["name"], published_at=it.get("published"), metrics={},
                         stance=_stance(claim), source_url_or_path=it["url"], confidence=0.5,
                         raw_excerpt=it.get("summary") or None,
                         dedup_key=E.make_dedup_key("ib_public", feed["name"], it["url"], it["title"]))
        made += int(got["created"])
        existed += int(not got["created"])
    drop = f" · 버림: 옛 글 {stale} · 같은 제목 {dup} · 기관 무관 일반 기사 {noise}" if stale + dup + noise else ""
    E.log_health(SRC_PUBLIC, "info" if items else "discard",
                 f"{feed['name']}: 새 카드 {made} (이미 있음 {existed}){drop}" if items else f"{feed['name']}: 글이 없음",
                 {"feed": feed["name"], "stale": stale, "dup": dup, "noise": noise}, run_id=run_id)
    return {"feed": feed["name"], "items": len(items), "made": made, "existed": existed, "stale": stale, "dup": dup, "noise": noise}


def run_public(feeds: Optional[list[dict]] = None, run_id: Optional[str] = None) -> dict:
    run_id = run_id or _rid()
    feeds = feeds if feeds is not None else [f for f in config().get("public_feeds") or [] if f.get("enabled", True)]
    out = {"ok": [], "errors": []}
    for f in feeds:
        try:
            out["ok"].append(collect_feed(f, run_id))
        except Exception as e:   # noqa: BLE001 — 한 피드가 망가져도 다음 피드는 계속
            out["errors"].append({"feed": f.get("name"), "error": _fail(SRC_PUBLIC, {"kind": "feed", "name": f.get("name")}, e, run_id)})
    return out


# ---------------------------------------------------------------- 2) 비공개 IB 인용 레이더

_ACTIONS = [("upgrade", r"\bupgrade[sd]?\b"), ("downgrade", r"\bdowngrade[sd]?\b"),
            ("initiate", r"\binitiat(?:es|ed|ing)\b"), ("raise_target", r"\b(?:raise[sd]?|lifts?|lifted|boosts?|hikes?|ups)\b[^.]{0,40}\b(?:target|pt)\b"),
            ("cut_target", r"\b(?:cuts?|lowers?|lowered|slashes|trims?|reduces?)\b[^.]{0,40}\b(?:target|pt)\b"),
            ("reiterate", r"\b(?:reiterates?|maintains?|keeps?)\b")]
_RATINGS = ("strong buy", "buy", "overweight", "outperform", "neutral", "equal-weight", "equal weight", "hold", "market perform",
            "underweight", "underperform", "sell")


def ib_in(text: str, ib_names: Optional[dict] = None) -> Optional[str]:
    low = (text or "").lower()
    names = ib_names if ib_names is not None else config().get("ib_names") or {}
    best = None
    for canon, aliases in names.items():
        for a in [canon] + list(aliases or []):
            m = re.search(r"(?<![a-z0-9])" + re.escape(a.lower()) + r"(?![a-z0-9])", low)
            if m and (best is None or m.start() < best[0]):
                best = (m.start(), canon)
    return best[1] if best else None


def _money(s: str) -> Optional[float]:
    try:
        return float(s.replace(",", ""))
    except (TypeError, ValueError):
        return None


def parse_quote(title: str, summary: str = "", ib_names: Optional[dict] = None, names: Optional[dict] = None) -> Optional[dict]:
    """기사 제목 → {ib, tickers, action, rating, target, target_from, stance} — 증권사와 (의견 또는 목표가)가 없으면 None."""
    text = f"{title} {summary}".strip()
    by = re.search(r"\bby\s+(.{2,40}?)(?:\s+(?:with|to|on|at|after|amid|as|for|from)\b|[,;:]|$)", title or "", re.I)
    ib = (ib_in(by.group(1), ib_names) if by else None) or ib_in(text, ib_names)   # v70: 'Wells Fargo upgraded by Barclays' → Barclays
    if not ib:
        return None
    low = text.lower()
    action = next((a for a, pat in _ACTIONS if re.search(pat, low)), None)
    target = target_from = None
    m = re.search(r"(?:price target|target price|\bpt\b|target)[^$\d]{0,25}(?:to|at|of)?\s*\$\s?(\d[\d,]*(?:\.\d+)?)"
                  r"(?:\s*from\s*\$\s?(\d[\d,]*(?:\.\d+)?))?", low)
    if m:
        target, target_from = _money(m.group(1)), _money(m.group(2)) if m.group(2) else None
    else:
        m = re.search(r"\$\s?(\d[\d,]*(?:\.\d+)?)\s*(?:price )?target", low)
        if m:
            target = _money(m.group(1))
    if target and target_from and action in (None, "reiterate"):   # v70: 'Adjusts PT to $55 From $75, Keeps Buy' 은 의견 유지가 아니라 목표가 하향
        action = "raise_target" if target > target_from else "cut_target" if target < target_from else "reiterate"
    if not action and target is None:
        return None
    if not action and not re.search(r"price target|target price|\bpt\b|rating|coverage|analyst", low):
        return None   # v70: 증권사 이름 + 달러 숫자만 있는 일반 기사(예: 'Goldman ... $500 million deal')는 버림
    rating = next((r for r in _RATINGS if re.search(r"(?<![a-z])" + re.escape(r) + r"(?![a-z])", low)), None)
    stance = {"upgrade": "bull", "raise_target": "bull", "downgrade": "bear", "cut_target": "bear"}.get(action or "")
    if not stance:
        if rating in ("strong buy", "buy", "overweight", "outperform"):
            stance = "bull"
        elif rating in ("underweight", "underperform", "sell"):
            stance = "bear"
        else:
            stance = "neutral"
    out = {"ib": ib, "tickers": find_tickers(text, names), "action": action, "rating": rating,
           "target": target, "target_from": target_from, "stance": stance}
    comp = company_in(title)
    if comp:
        out["company"] = comp
    return out


# v70: 제목 속 회사 이름 — 티커를 못 찾은 인용(DB 의 절반)도 '어느 회사'인지 남기고, 같은 사건을 다른 매체가 전한 것을 하나로 묶으려고
_COMPANY_PATS = [
    r"initiat\w*\s+(?:coverage\s+(?:of|on)\s+)?(?P<c>.+?)\s+(?:at|with)\b",
    r"adjusts\s+price\s+target\s+on\s+(?P<c>.+?)\s+to\b",
    r"adjusts\s+(?P<c>.+?)\s+price\s+target\b",
    r"(?:raises|lifts|boosts|cuts|lowers|trims|reduces|hikes)\s+(?:price\s+target\s+on\s+)?(?P<c>.+?)(?:'s|’s)?\s+(?:price\s+target|target|pt)\b",
    r"(?:raises|lifts|boosts|cuts|lowers|trims|reduces)\s+price\s+target\s+on\s+(?P<c>.+?)\s+to\b",
    r"(?:upgrades|downgrades|maintains|reiterates\s+\w+\s+rating\s+on|reiterates|keeps)\s+(?P<c>.+?)\s+(?:to|at|with|as)\b",
    r"^(?P<c>.+?)(?:\s+stock)?\s+(?:upgraded|downgraded|initiated|coverage initiated|price target (?:raised|cut|lowered))\b",
]
_NOT_COMPANY = re.compile(r"\b(?:goldman|morgan stanley|jpmorgan|j\.p\.|bank of america|bofa|citi|ubs|barclays|jefferies|bernstein|wells fargo|"
                          r"deutsche|evercore|mizuho|nomura|analyst|analysts)\b", re.I)


def company_in(title: str) -> Optional[str]:
    t = re.sub(r"\s+", " ", title or "").strip()
    for p in _COMPANY_PATS:
        m = re.search(p, t, re.I)
        if m:
            c = re.sub(r"^(?:the|shares of)\s+", "", m.group("c").strip(" ,.'\""), flags=re.I)
            c = re.sub(r"\s*\((?:[A-Z]+:\s*)?[A-Z.]{1,6}\)\s*$", "", c)
            if 1 < len(c) <= 60 and not _NOT_COMPANY.search(c) and not re.search(r"\$|\d{2,}", c):
                return c
    return None


_SUFFIX = re.compile(r"\b(?:inc|corp|corporation|co|company|ltd|plc|holdings?|group|international|laboratories|labs|technologies|technology|"
                     r"systems|the|stock|shares|class [ab])\b\.?", re.I)


def company_key(name: Optional[str]) -> str:
    """같은 회사를 매체마다 다르게 쓴 이름을 한 열쇠로 — 'Bio-Rad Laboratories' · 'Bio-Rad Labs' → 'bio-rad'."""
    s = _SUFFIX.sub(" ", (name or "").lower())
    words = [w for w in re.split(r"[^a-z0-9&\-]+", s) if w]
    return " ".join(words[:2])


QUOTE_PROMPT = """아래는 증권사(IB) 의견을 전하는 영어 뉴스 제목 목록입니다. 제목마다 실제 적힌 것만 뽑으세요(지어내지 말 것).
JSON 하나로만: {"items": [{"i": 번호, "ticker": 미국 티커 또는 "", "company": 회사 이름, "target": 목표가 숫자 또는 null,
 "action": "upgrade|downgrade|initiate|raise_target|cut_target|reiterate|" , "rating": 투자의견 영어 그대로 또는 ""}]}
제목:
"""


def _llm_fill(rows: list[dict]) -> int:
    """규칙이 못 채운 티커·목표가를 무료 글 정리 LLM 으로 채운다 (돈 안 드는 통로만, use_gemini=False). 채운 개수."""
    if (os.environ.get("ORCHESTRA_IB_QUOTE_LLM") or "1").strip() == "0":
        return 0
    need = [r for r in rows if not r["q"]["tickers"] or r["q"]["target"] is None]
    if not need:
        return 0
    try:
        from app.modules.youtube import textllm as TL
        body, _ = TL.text_llm(QUOTE_PROMPT + "\n".join(f"{i}. {r['title']}" for i, r in enumerate(need)),
                              max_tokens=3000, use_gemini=False, task="evidence.ib_quote")
    except Exception:   # noqa: BLE001 — LLM 이 막히면 규칙 결과 그대로
        return 0
    items = body.get("items") if isinstance(body, dict) else None
    n = 0
    for x in items if isinstance(items, list) else []:
        try:
            r = need[int(x.get("i"))]
        except (TypeError, ValueError, IndexError, AttributeError):
            continue
        tk = str(x.get("ticker") or "").strip().upper()
        if tk and re.fullmatch(r"[A-Z]{1,5}(?:\.[A-Z]{1,2})?", tk) and not r["q"]["tickers"]:
            r["q"]["tickers"] = [tk]
            n += 1
        if r["q"]["target"] is None and isinstance(x.get("target"), (int, float)) and x["target"] > 0:
            r["q"]["target"] = float(x["target"])
        if x.get("company"):
            r["q"]["company"] = str(x["company"])[:80]
    return n


def _quote_claim(q: dict, title: str) -> str:
    who = q["ib"]
    what = ", ".join(q["tickers"]) or q.get("company") or "종목"
    act = {"upgrade": "투자의견 상향", "downgrade": "투자의견 하향", "initiate": "분석 개시", "raise_target": "목표가 상향",
           "cut_target": "목표가 하향", "reiterate": "의견 유지"}.get(q.get("action") or "", "의견")
    bits = [f"{who}, {what} {act}"]
    if q.get("rating"):
        bits.append(f"({q['rating']})")
    if q.get("target") is not None:
        bits.append(f"목표가 ${q['target']:g}" + (f" (이전 ${q['target_from']:g})" if q.get("target_from") else ""))
    return " ".join(bits) + f" — 기사: {title}"


def run_quotes(queries: Optional[list[str]] = None, run_id: Optional[str] = None) -> dict:
    run_id = run_id or _rid()
    cfg = config().get("quote_radar") or {}
    if queries is None:
        queries = (cfg.get("queries") or []) if cfg.get("enabled", True) else []
    per = int(cfg.get("per_query") or 40)
    out = {"ok": [], "errors": []}
    cut = fresh_cutoff()
    for q in queries:
        try:
            items = parse_feed(_fetch(google_news_url(q)))[:per]
            rows, dropped, stale, dup = [], 0, 0, 0
            seen: set[str] = set()
            for it in items:
                if _stale(it.get("published"), cut):   # v70: 신선도 게이트 (평일 24시간 · 월요일 72시간 + 여유)
                    stale += 1
                    continue
                pq = parse_quote(it["title"], it.get("summary") or "")
                if not pq:
                    dropped += 1
                    continue
                who = ",".join(pq["tickers"]) or company_key(pq.get("company")) or _norm_title(it["title"])
                k = f"{pq['ib']}|{who}|{pq.get('action') or ''}|{(it.get('published') or '')[:10]}"
                if k in seen:                           # v70: 같은 사건을 다른 매체가 또 전함 (한 번 안에서)
                    dup += 1
                    continue
                seen.add(k)
                rows.append({"q": pq, **it})
            filled = _llm_fill(rows)
            made = existed = 0
            for r in rows:
                pq = r["q"]
                day = (r.get("published") or "")[:10]
                if _title_seen("news_quote", r["title"], days=3):   # v70: 열쇠를 바꾸기 전에 넣은 같은 기사
                    existed += 1
                    continue
                # v70: 열쇠 = 증권사 · (티커 → 회사 이름 → 제목) · 조치 · 날짜 — 목표가 숫자를 빼 같은 사건을 매체마다 따로 넣지 않게
                who = ",".join(pq["tickers"]) or company_key(pq.get("company")) or re.sub(r"\W+", " ", r["title"].lower()).strip()
                key = hashlib.sha1("|".join(["news_quote.v70", pq["ib"], who, pq.get("action") or "", day]).encode("utf-8")).hexdigest()
                metrics = {k: pq[k] for k in ("action", "rating", "target", "target_from", "company") if pq.get(k) is not None}
                metrics["ib"] = pq["ib"]
                if r.get("publisher"):
                    metrics["publisher"] = r["publisher"]
                got = E.add_card(_quote_claim(pq, r["title"]), "news_quote", tickers=pq["tickers"], source_name=pq["ib"],
                                 published_at=r.get("published"), metrics=metrics, stance=pq["stance"],
                                 source_url_or_path=r["url"], confidence=0.6 if pq["tickers"] and pq.get("target") else 0.45,
                                 raw_excerpt=r["title"], dedup_key=key)
                made += int(got["created"])
                existed += int(not got["created"])
            E.log_health(SRC_QUOTE, "info" if rows else "discard",
                         f"기사 {len(items)}개 → 인용 {len(rows)} (새 카드 {made}, 이미 {existed}, 증권사 의견 아님 {dropped}, LLM 보충 {filled}"
                         + (f", 옛 기사 {stale}" if stale else "") + (f", 같은 사건 다른 매체 {dup}" if dup else "") + ")",
                         {"query": q[:200], "stale": stale, "dup": dup, "not_ib": dropped}, run_id=run_id)
            out["ok"].append({"query": q, "items": len(items), "quotes": len(rows), "made": made, "existed": existed})
        except Exception as e:   # noqa: BLE001 — 검색어 하나가 막혀도 다음 검색어는 계속
            out["errors"].append({"query": q, "error": _fail(SRC_QUOTE, {"kind": "query", "q": q}, e, run_id)})
    return out


# ---------------------------------------------------------------- 3) 로컬 inbox (PDF·장표 그림)

INBOX_SCHEMA = """
CREATE TABLE IF NOT EXISTS ib_inbox_files (
    sha1         TEXT PRIMARY KEY,                 -- 파일 내용 지문 (이름이 바뀌어도 같은 파일)
    name         TEXT NOT NULL,
    size         INTEGER,
    status       TEXT NOT NULL DEFAULT 'new',      -- done · failed · skipped
    doc_type     TEXT,                             -- ib_report · chart
    cards        INTEGER NOT NULL DEFAULT 0,
    lane         TEXT,                             -- 읽은 통로 (free · vertex · paid)
    moved_to     TEXT,
    error        TEXT,
    attempts     INTEGER NOT NULL DEFAULT 0,
    processed_at TEXT
);
"""
_INBOX_READY: set[str] = set()


def _iconn():
    from app.core import db
    conn = E._conn()
    if str(db.DB_PATH) not in _INBOX_READY:
        conn.executescript(INBOX_SCHEMA)
        _INBOX_READY.add(str(db.DB_PATH))
    return conn


def _file_row(sha: str) -> Optional[dict]:
    conn = _iconn()
    try:
        r = conn.execute("SELECT * FROM ib_inbox_files WHERE sha1 = ?", (sha,)).fetchone()
        return dict(r) if r else None
    finally:
        conn.close()


def _save_row(sha: str, **kw) -> None:
    conn = _iconn()
    try:
        with conn:
            conn.execute("INSERT OR IGNORE INTO ib_inbox_files (sha1, name) VALUES (?, ?)", (sha, kw.get("name") or "?"))
            if kw:
                conn.execute(f"UPDATE ib_inbox_files SET {', '.join(f'{k} = ?' for k in kw)} WHERE sha1 = ?", (*kw.values(), sha))
    finally:
        conn.close()


READ_PROMPT = """첨부는 증권사(IB) 리서치 리포트 PDF 이거나 금융 장표(그래프·표) 그림입니다. 문서에 실제로 있는 것만 뽑으세요 — 지어내지 말 것.
JSON 하나로만 답하세요:
{"doc_type": "ib_report"(리포트·글 문서) | "chart"(그래프·표 한 장),
 "source_name": 낸 곳(증권사·기관 이름, 모르면 ""), "published": "YYYY-MM-DD" 또는 "",
 "cards": [{"claim": 한국어 한 문장 주장, "tickers": [미국 티커 등, 없으면 []],
            "metrics": {숫자 이름: 값과 단위} (목표가·EPS·성장률·배수 등, 없으면 {}),
            "stance": "bull|bear|neutral|mixed", "confidence": 0~1 (숫자 근거가 분명할수록 높게),
            "excerpt": 근거가 된 원문 짧은 발췌(200자 이내)}]}
주장 하나 = 카드 하나, 최대 15개. 문서가 금융 자료가 아니면 cards 를 [] 로."""


def _lanes() -> list[str]:
    raw = os.environ.get("IB_INBOX_LANES") or "free,vertex"
    return [x.strip().lower() for x in raw.split(",") if x.strip().lower() in ("free", "vertex", "paid")]


def read_document(data: bytes, mime: str, name: str, prompt: Optional[str] = None, what: Optional[str] = None,
                  lanes: Optional[list[str]] = None, models_first: Optional[list[str]] = None,
                  max_tokens: int = 8192) -> tuple[Any, str]:
    """Gemini 로 파일 하나 판독 → (답 JSON, 통로). 통로마다 막히면 다음, 모두 막히면 RuntimeError.
    돈이 드는 통로: vertex = vertex.generate(ready() → google_spend.allow('vertex'), 끝나면 add) ·
                     paid = youtube store 유료 키(google_spend.allow/add 'yt_paid').
    v65: prompt·what·lanes 를 주면 다른 모듈(에크먼 inbox)도 같은 판독기를 쓴다 — 기본은 IB 리포트 그대로.
    v67: models_first(가벼운 모델로 다시 읽기 — 에크먼 inbox 폴백, strict 라 비싼 Pro 로 새지 않음) · max_tokens(긴 서한 전량 판독)."""
    prompt = prompt or READ_PROMPT
    parts = [{"inline_data": {"mime_type": mime, "data": base64.b64encode(data).decode("ascii")}}, {"text": prompt}]
    errs = []
    for lane in (lanes or _lanes()):
        try:
            if lane == "vertex":
                from app.modules.chat import vertex as V
                extra = {"models_first": models_first, "strict": True, "thinking_level": "low"} if models_first else {}
                body, _ = V.generate(prompt, "", parts=parts[:1], max_tokens=max(8192, max_tokens), json_mode=True, timeout=300,
                                     what=(what or f"IB inbox {name}")[:120], **extra)
                if isinstance(body, str):
                    from app.modules.reference import free_llm as FL
                    body = FL._json_from(body)
            else:
                from app.modules.youtube import store as S
                if lane == "paid":
                    from app.core import google_spend as GS
                    ok, why = GS.allow("yt_paid")
                    if not ok:
                        raise RuntimeError(f"유료 키 상한: {why}")
                    with S.paid_lane(True):
                        body, _ = S._gemini_lane(parts, paid=True, json_mode=True, max_tokens=max(8000, max_tokens), low_res=False,
                                                 timeout=300, model=None, published=None)
                else:   # 무료 키만 (paid_lane 을 켜지 않았으니 유료 키로 넘어가지 않음)
                    body, _ = S.gemini(parts, json_mode=True, max_tokens=max(8000, max_tokens), low_res=False, timeout=300)
            if isinstance(body, dict):
                return body, lane
            raise RuntimeError("답이 JSON 이 아님")
        except Exception as e:   # noqa: BLE001 — 다음 통로로
            errs.append(f"{lane}: {type(e).__name__}: {str(e)[:200]}")
    raise RuntimeError("Gemini 통로가 모두 막힘 — " + " / ".join(errs or ["IB_INBOX_LANES 가 비었음"]))


def _cards_from(body: dict, path: Path, sha: str) -> tuple[str, int, int]:
    doc = str(body.get("doc_type") or "").strip().lower()
    doc = doc if doc in ("ib_report", "chart") else ("chart" if path.suffix.lower() != ".pdf" else "ib_report")
    src = str(body.get("source_name") or "").strip()[:80] or f"inbox:{path.name}"
    pub = str(body.get("published") or "").strip()[:10] or None
    made = existed = 0
    for c in (body.get("cards") or [])[:15]:
        if not isinstance(c, dict) or not str(c.get("claim") or "").strip():
            continue
        st = str(c.get("stance") or "").lower()
        try:
            conf = float(c.get("confidence"))
        except (TypeError, ValueError):
            conf = None
        tk = c.get("tickers") if isinstance(c.get("tickers"), list) else []
        try:
            got = E.add_card(str(c["claim"])[:400], doc, tickers=tk, source_name=src, published_at=pub,
                             metrics=c.get("metrics") if isinstance(c.get("metrics"), dict) else {},
                             stance=st if st in E.STANCES else _stance(str(c["claim"])),
                             source_url_or_path=f"inbox/ib_reports/{DONE_NAME}/{path.name}", confidence=conf,
                             raw_excerpt=str(c.get("excerpt") or "")[:500] or None,
                             dedup_key=E.make_dedup_key(doc, sha, None, str(c["claim"])))
        except ValueError:
            continue
        made += int(got["created"])
        existed += int(not got["created"])
    return doc, made, existed


def _move_done(path: Path) -> str:
    """처리한 파일을 _done\\ 으로 옮긴다 (지우지 않음). 같은 이름이 있으면 뒤에 시각을 붙임."""
    done = path.parent / DONE_NAME
    done.mkdir(parents=True, exist_ok=True)
    dest = done / path.name
    if dest.exists():
        dest = done / f"{path.stem}_{datetime.now().strftime('%Y%m%d%H%M%S')}{path.suffix}"
    shutil.move(str(path), str(dest))
    return str(dest)


def process_file(path: Path, run_id: Optional[str] = None, retry: bool = False) -> dict:
    """파일 하나 → 카드. 예외는 밖으로 던진다 (run_inbox 가 격리). 원본은 지우지 않는다."""
    data = path.read_bytes()
    sha = hashlib.sha1(data).hexdigest()
    row = _file_row(sha)
    if row and row["status"] == "done":                 # 같은 내용을 또 넣음 → 읽지 않고 _done 으로만
        moved = _move_done(path)
        E.log_health(SRC_INBOX, "discard", f"{path.name}: 이미 처리한 파일과 같은 내용", {"file": path.name}, run_id=run_id)
        return {"file": path.name, "status": "duplicate", "moved_to": moved}
    if row and row["status"] == "failed" and not retry:  # 실패한 파일은 retry_queue 차례에만
        return {"file": path.name, "status": "waiting_retry"}
    if len(data) > MAX_FILE_MB * 1024 * 1024:
        _save_row(sha, name=path.name, size=len(data), status="skipped", error=f"{MAX_FILE_MB}MB 넘음")
        E.log_health(SRC_INBOX, "discard", f"{path.name}: {len(data) // (1024 * 1024)}MB — {MAX_FILE_MB}MB 넘어 건너뜀 (나눠서 넣어 주세요)",
                     {"file": path.name}, run_id=run_id)
        return {"file": path.name, "status": "too_big"}
    if row and row["status"] == "skipped":
        return {"file": path.name, "status": "too_big"}
    _save_row(sha, name=path.name, size=len(data), attempts=(row or {}).get("attempts", 0) + 1)
    try:
        body, lane = read_document(data, FILE_TYPES[path.suffix.lower()], path.name)
        doc, made, existed = _cards_from(body, path, sha)
    except Exception as e:
        _save_row(sha, status="failed", error=f"{type(e).__name__}: {str(e)[:300]}")
        raise
    moved = _move_done(path)
    _save_row(sha, status="done", doc_type=doc, cards=made + existed, lane=lane, moved_to=moved, error=None,
              processed_at=E._now())
    E.log_health(SRC_INBOX, "info" if made + existed else "discard",
                 f"{path.name}: {doc} 카드 {made}장 새로 (이미 {existed}) — {lane}" if made + existed else f"{path.name}: 뽑을 주장이 없음 ({lane})",
                 {"file": path.name, "lane": lane}, run_id=run_id)
    return {"file": path.name, "status": "done", "doc_type": doc, "made": made, "existed": existed, "lane": lane, "moved_to": moved}


def inbox_files(folder: Optional[Path] = None) -> list[Path]:
    folder = folder or INBOX_DIR
    folder.mkdir(parents=True, exist_ok=True)
    return sorted(p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in FILE_TYPES and not p.name.startswith(("_", ".", "~")))


def run_inbox(folder: Optional[Path] = None, run_id: Optional[str] = None) -> dict:
    run_id = run_id or _rid()
    out = {"ok": [], "errors": []}
    for p in inbox_files(folder):
        try:
            out["ok"].append(process_file(p, run_id))
        except Exception as e:   # noqa: BLE001 — 파일 하나가 망가져도 다음 파일은 계속
            out["errors"].append({"file": p.name, "error": _fail(SRC_INBOX, {"kind": "file", "name": p.name}, e, run_id)})
    return out


# ---------------------------------------------------------------- 다시 돌리기 · 전체

def run_retries(now: Optional[datetime] = None, limit: Optional[int] = None) -> dict:
    """retry_queue 에서 차례가 된 IB 일을 다시 돌린다. limit = 이번에 다시 돌릴 최대 개수 (None = 전부, v59 Step 4 MCP)."""
    done = failed = 0
    feeds = {f.get("name"): f for f in config().get("public_feeds") or []}
    for src in (SRC_PUBLIC, SRC_QUOTE, SRC_INBOX):
        if limit is not None and done + failed >= limit:
            break
        for r in E.due_retries(now=now, source=src, limit=50 if limit is None else max(1, limit - done - failed)):
            job = r["job"] if isinstance(r["job"], dict) else {}
            try:
                if src == SRC_PUBLIC:
                    if job.get("name") not in feeds:
                        raise ValueError("설정에서 빠진 피드")
                    collect_feed(feeds[job["name"]], f"retry{r['id']}")
                elif src == SRC_QUOTE:
                    res = run_quotes([job.get("q") or ""], f"retry{r['id']}")
                    if res["errors"]:
                        raise RuntimeError(res["errors"][0]["error"])
                else:
                    p = INBOX_DIR / str(job.get("name") or "")
                    if p.exists():
                        process_file(p, f"retry{r['id']}", retry=True)
                E.mark_retry(r["id"], True)
                done += 1
            except Exception as e:   # noqa: BLE001
                E.mark_retry(r["id"], False, error=f"{type(e).__name__}: {str(e)[:300]}")
                failed += 1
    return {"done": done, "failed": failed}


_LOCK = threading.Lock()
state: dict = {"running": False, "last": None, "last_at": None, "inbox_last": None, "inbox_last_at": None}


def _run_telegram(rid: str) -> dict:
    """v75: 공개 금융 텔레그램 채널 갈래 — TG_COLLECT=0 이면 쉼. 채널마다 격리는 tg_channels.run 안에서."""
    if (os.environ.get("TG_COLLECT") or "1").strip().lower() in ("0", "false", "off", "no"):
        return {"skip": "TG_COLLECT=0"}
    from app.modules.evidence import tg_channels
    return tg_channels.run(run_id=rid)


def _run_links(rid: str) -> dict:
    """v77: 넣은 기사·원문 링크 갈래 (links.drop) — LINK_DROP=0 이면 쉼. 링크마다 격리는 link_drop.run 안에서."""
    from app.modules.evidence import link_drop
    return link_drop.run(run_id=rid)


def _run_muse(rid: str) -> dict:
    """v78: 뮤즈 채널 갈래 (muse.links) — 대기 링크 판독 + 차례가 된 재시도. MUSE_LINKS=0 이면 쉼. 링크마다 격리는 muse.links 안에서."""
    from app.modules.muse import links as muse
    return muse.run(run_id=rid)


def run_all() -> dict:
    """세 갈래 + 다시 돌리기 (+ v75 텔레그램 채널 · v77 넣은 링크). 갈래 하나가 통째로 무너져도 나머지는 돈다."""
    if not _LOCK.acquire(blocking=False):
        return {"busy": True}
    state["running"] = True
    rid = _rid()
    out: dict = {"run_id": rid}
    try:
        for name, fn in (("retries", run_retries), ("public", lambda: run_public(run_id=rid)),
                         ("quotes", lambda: run_quotes(run_id=rid)), ("inbox", lambda: run_inbox(run_id=rid)),
                         ("telegram", lambda: _run_telegram(rid)),   # v75 공개 금융 텔레그램 채널 (telegram.channels)
                         ("links", lambda: _run_links(rid)),         # v77 넣은 기사·원문 링크 (links.drop)
                         ("muse", lambda: _run_muse(rid))):          # v78 뮤즈 채널 기사 링크 (muse.links)
            try:
                out[name] = fn()
            except Exception as e:   # noqa: BLE001
                E.log_health("ib." + name, "error", f"{type(e).__name__}: {str(e)[:300]}", run_id=rid)
                out[name] = {"error": str(e)[:300]}
        state.update(last=out, last_at=E._now())
        return out
    finally:
        state["running"] = False
        _LOCK.release()


def run_background() -> bool:
    if state["running"]:
        return False
    threading.Thread(target=run_all, daemon=True, name="ib-collect").start()
    return True


def run_inbox_now() -> dict:
    """v60 (텔레그램 /ingest): inbox 만 지금 — 다른 IB 수집이 돌고 있으면 {'busy': True}. 결과는 state['inbox_last']."""
    if not _LOCK.acquire(blocking=False):
        return {"busy": True}
    state["running"] = True
    try:
        try:
            out = run_inbox()
        except Exception as e:   # noqa: BLE001
            E.log_health(SRC_INBOX, "error", f"{type(e).__name__}: {str(e)[:300]}")
            out = {"ok": [], "errors": [{"file": "*", "error": str(e)[:300]}]}
        state.update(inbox_last=out, inbox_last_at=E._now())
        return out
    finally:
        state["running"] = False
        _LOCK.release()


def run_inbox_background() -> bool:
    if state["running"]:
        return False
    threading.Thread(target=run_inbox_now, daemon=True, name="ib-inbox").start()
    return True


# ---- 정기 수집: IB_COLLECT_HOURS(기본 6시간, 0 = 끔). 서버 켜고 5분 뒤 첫 번째.
_stop = threading.Event()
_thread: Optional[threading.Thread] = None


def _hours() -> float:
    try:
        return float(os.environ.get("IB_COLLECT_HOURS") or 6)
    except ValueError:
        return 6.0


def _loop() -> None:
    if _stop.wait(300):
        return
    while not _stop.is_set():
        from app.core import cloud_gate
        if not cloud_gate.jobs_allowed():   # v62: 다른 기계가 임대를 쥔 동안은 쉼 (넘겨받으면 곧 돎)
            if _stop.wait(120):
                return
            continue
        try:
            run_all()
        except Exception:   # noqa: BLE001
            pass
        if _stop.wait(max(0.25, _hours()) * 3600):
            return


def start() -> None:
    global _thread
    if _hours() <= 0 or (_thread and _thread.is_alive()):
        return
    _stop.clear()
    _thread = threading.Thread(target=_loop, daemon=True, name="ib-collect-loop")
    _thread.start()


def stop() -> None:
    _stop.set()
