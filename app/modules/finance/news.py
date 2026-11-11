"""보유 종목 호재·악재 하루 정리 (v43, 병철 요청 2026-11-11 '내가 보유한 종목들에 대해서 매일 추가된 호재 및 악재를 정리해주는 시스템').

무엇을: 내 계좌에 든 종목(ETF 는 뺌)마다, 지난번 정리 뒤 새로 나온 소식을 모아 호재 · 악재 · 중립으로 나누고 회사마다 한 줄 요약을 남긴다.
  하루 = 한국 날짜. 그날 아침·저녁 정리에서 '처음 본' 소식이 그날 몫이다(기사 시각은 따로 적음) → '매일 추가된' 호재·악재.
어디서 모으나 (모두 키 없이, 노트북 서버가 직접):
  1) SEC 공시 — 미국 종목. 8-K(실적 발표·중요 계약·경영진 변동·구조조정 등, 항목 번호로 무엇인지 앎) · 10-Q · 10-K · 증자 서류(S-3·424B) · 지분 5% 신고(13D·13G).
     가장 믿을 만한 1차 자료 — 회사가 스스로 낸 서류.
  2) Yahoo Finance 종목 뉴스 RSS — 미국 종목 영어 기사 제목·요약.
  3) Google 뉴스 RSS — 영어(회사 이름) + 한국어(토스 이름 + 주가·실적·주식) 기사, 국내 종목은 한국어만.
어떻게 나누나: 무료 LLM(유튜브 렌즈와 같은 통로 youtube.textllm.text_llm — Mistral → Gemma → OpenRouter 무료 → Groq → Gemini)에
  회사마다 한 번 묻는다. 기사마다 호재/악재/중립/무관 · 강도 1~3 · 갈래(실적·계약·규제 …) · 한국어 제목 · 왜(한 문장), 그리고 그날 한 줄 요약.
  LLM 이 모두 막히면 '미분류'로 남겨 두고 다음 정리 때 다시 묻는다(최근 3일 것만).
규칙: 사라·팔라는 판단을 쓰지 않는다(호재·악재 = 그 소식이 실적·주가에 좋은 쪽/나쁜 쪽으로 읽힌다는 분류일 뿐). 기사 원문은 옮기지 않고 제목·짧은 요약만.
  계좌 종목 목록은 MCP 로 내보내지 않는다(portfolio.py 규칙 — 다른 회사 모델도 MCP 를 씀). 결정(kind=결정) 기록 없음.
언제: 서버가 아침 7시 · 저녁 7시 뒤 한 번씩(scheduler, fin_settings news_at). 화면 [지금 모으기].
표 fin_news(소식 하나) · fin_news_days(하루 × 종목 한 줄 요약). 120일 넘은 줄은 지움.
"""
from __future__ import annotations

import email.utils
import json
import re
import threading
import time
import urllib.parse
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from html import unescape
from typing import Optional

from app.core.db import get_conn
from app.modules.finance import collect
from app.modules.finance import portfolio as P
from app.modules.finance.collect import FinanceError

RUN_HOURS = (7, 19)        # 아침(미국 장 마감 뒤) · 저녁(국내 장 마감 · 미국 장 전 뉴스)
FIRST_DAYS = 3             # 처음(또는 오래 꺼져 있던 뒤) 거슬러 모으는 날 수
RETRY_DAYS = 3             # '미분류'를 다시 물어보는 기간
RETRY_MIN = 60             # 미분류가 남으면 이만큼 뒤 다시
RETRY_MAX = 6              # 한 정리 때(아침·저녁)마다 다시 묻는 횟수
KEEP_DAYS = 120
PER_FEED = 15              # 출처마다 최신 몇 개까지
MAX_ASK = 30               # 한 번에 LLM 에 묻는 기사 수 (회사마다)
UA_BROWSER = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
TONES = ("호재", "악재", "중립", "무관", "미분류")
TOPICS = ("실적·가이던스", "제품·기술", "계약·고객", "인수합병·투자", "규제·소송", "경영진·지배구조", "자본(자사주·배당·증자)",
          "애널리스트 의견", "업종·경쟁", "거시·정책", "주가 움직임", "기타")
NOT_ADVICE = "호재·악재는 그 소식이 실적·주가에 좋은 쪽/나쁜 쪽으로 읽힌다는 분류일 뿐, 사거나 팔라는 뜻이 아닙니다. 무료 LLM 이 기사 제목·요약만 보고 나눈 것이라 틀릴 수 있으니 원문을 확인하세요."

# ETF 는 회사 소식이 없으므로 건너뜀 (config finance.json "news_skip" 으로 더할 수 있음)
KNOWN_ETF = {"VOO", "SPY", "IVV", "VTI", "QQQ", "QQQM", "ONEQ", "DIA", "IWM", "SCHD", "JEPI", "JEPQ", "TLT", "IEF", "SHY", "BIL", "GLD", "SLV",
             "USO", "UNG", "SOXX", "SMH", "XLK", "XLF", "XLE", "XLV", "XLY", "XLP", "XLI", "XLB", "XLU", "XLRE", "XLC", "VT", "VEA", "VWO",
             "TQQQ", "SQQQ", "SOXL", "SOXS", "UPRO", "SPXL", "VGT", "VUG", "VTV", "SPLG", "SPYM", "069500"}
ETF_NAME_RE = re.compile(r"\b(ETF|ETN)\b|^(KODEX|TIGER|ACE|RISE|KBSTAR|SOL|HANARO|ARIRANG|PLUS|KOSEF)\b", re.I)

# 8-K 항목 번호 → 무엇 (SEC Form 8-K 항목표)
SEC_8K_ITEMS = {
    "1.01": "중요 계약 체결", "1.02": "중요 계약 종료", "1.03": "파산·법정관리", "1.05": "사이버 보안 사고",
    "2.01": "인수·매각 완료", "2.02": "실적 발표", "2.03": "새 빚(채무) 발생", "2.04": "채무 조기 상환 사유 발생",
    "2.05": "구조조정 비용", "2.06": "자산 손상(상각)", "3.01": "상장 유지 기준 미달 통지", "3.02": "주식 사모 발행",
    "3.03": "주주 권리 변경", "4.01": "감사인 변경", "4.02": "과거 재무제표 신뢰 불가(정정)", "5.01": "지배권 변동",
    "5.02": "임원·이사 변동·보수", "5.03": "정관 변경·회계연도 변경", "5.07": "주주총회 표결 결과", "7.01": "공정공시(발표 자료)",
    "8.01": "기타 중요 사건", "9.01": "재무제표·첨부 자료",
}
SEC_FORMS = {"8-K": "수시 공시", "10-Q": "분기 보고서", "10-K": "연간 보고서", "S-3": "증권 발행 등록(증자 가능)", "S-3ASR": "증권 발행 등록(증자 가능)",
             "424B5": "증권 발행 설명서(발행 확정)", "424B2": "증권 발행 설명서", "SC 13D": "지분 5% 이상 신고(경영 참여)",
             "SC 13G": "지분 5% 이상 신고(단순 투자)", "SCHEDULE 13D": "지분 5% 이상 신고(경영 참여)", "SCHEDULE 13G": "지분 5% 이상 신고(단순 투자)",
             "DEF 14A": "주주총회 위임장 자료", "6-K": "해외 기업 수시 공시", "20-F": "해외 기업 연간 보고서"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS fin_news (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    symbol     TEXT NOT NULL,
    day        TEXT NOT NULL,              -- 처음 본 한국 날짜 (그날의 '새로 들어온 소식')
    url        TEXT NOT NULL,
    title      TEXT NOT NULL,              -- 원래 제목
    title_ko   TEXT,                       -- 한국어 제목 (LLM)
    snippet    TEXT,                       -- 출처가 준 짧은 요약 (원문 아님, 300자까지)
    source     TEXT NOT NULL,              -- sec | yahoo | google_en | google_ko
    publisher  TEXT,
    published  TEXT,                       -- 기사·공시 시각 (한국 시각 YYYY-MM-DD HH:MM)
    tone       TEXT NOT NULL DEFAULT '미분류',
    strength   INTEGER,                    -- 1 약 · 2 중 · 3 강
    topic      TEXT,
    why        TEXT,                       -- 왜 호재/악재인가 (한 문장)
    same_as    INTEGER,                    -- 같은 사건을 다룬 대표 기사 id (묶음)
    model      TEXT,                       -- 나눈 모델 (예 mistral:mistral-medium)
    seen_at    TEXT NOT NULL,
    classified_at TEXT,
    UNIQUE (symbol, url)
);
CREATE INDEX IF NOT EXISTS fin_news_day ON fin_news(day, symbol);
CREATE TABLE IF NOT EXISTS fin_news_days (
    day        TEXT NOT NULL,
    symbol     TEXT NOT NULL,
    name       TEXT,
    headline   TEXT,                       -- 그날 이 종목 소식 한 줄 요약 (LLM)
    n_good     INTEGER DEFAULT 0,
    n_bad      INTEGER DEFAULT 0,
    n_neutral  INTEGER DEFAULT 0,
    model      TEXT,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (day, symbol)
);
"""

_lock = threading.Lock()
STATE = {"running": False, "progress": None, "error": None}
_CIK: dict[str, str] = {}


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


def _kst() -> datetime:
    return collect._kst_now().replace(tzinfo=None)


def _now() -> str:
    return _kst().strftime("%Y-%m-%d %H:%M:%S")


# ---------------------------------------------------------------- 어떤 종목

def _is_etf(sym: str, name: str) -> bool:
    skip = set(x.upper() for x in (collect.config().get("news_skip") or []))
    return sym in KNOWN_ETF or sym in skip or bool(ETF_NAME_RE.search(name or ""))


def holdings() -> list[dict]:
    """내 계좌(최근 기록) + 직접 적은 보유. → [{symbol, name, market, etf}]."""
    snap = P.latest_snapshot()
    items = sorted((snap or {}).get("items") or [], key=lambda it: -(it.get("value_krw") or 0))
    out, seen = [], set()
    for it in items:
        s = str(it.get("symbol") or "").upper()
        if s and s not in seen and (it.get("qty") or 0) > 0:
            seen.add(s)
            out.append({"symbol": s, "name": it.get("name") or s, "market": it.get("market") or ("KR" if collect.is_kr_symbol(s) else "US")})
    for m in P._setting("portfolio_manual") or []:
        s = str(m.get("symbol") or "").upper()
        if s and s not in seen:
            seen.add(s)
            out.append({"symbol": s, "name": m.get("name") or s, "market": "KR" if collect.is_kr_symbol(s) else "US"})
    for h in out:
        h["etf"] = _is_etf(h["symbol"], h["name"])
    return out


def _english_name(sym: str) -> Optional[str]:
    rows = _q("SELECT name FROM fin_universe WHERE ticker = ? UNION ALL SELECT name FROM fin_companies WHERE ticker = ?", (sym, sym))
    for r in rows:
        n = (r.get("name") or "").strip()
        if n and n.lower() != "n/a":
            n = re.sub(r"\s*\((the|class [a-c])\)\s*$", "", n, flags=re.I)
            n = re.sub(r",?\s+(inc\.?|incorporated|corporation|corp\.?|co\.?|company|ltd\.?|plc|n\.v\.|s\.a\.)$", "", n, flags=re.I)
            return n.strip(" ,.&") or None
    return None


def _cik(sym: str) -> Optional[str]:
    if sym in _CIK:
        return _CIK[sym]
    rows = _q("SELECT cik FROM fin_companies WHERE ticker = ? AND cik IS NOT NULL UNION ALL "
              "SELECT cik FROM fin_universe WHERE ticker = ? AND cik IS NOT NULL", (sym, sym))
    cik = next((str(r["cik"]).zfill(10) for r in rows if r.get("cik")), None)
    if not cik:
        try:
            tm = collect.ticker_map()
            for k, v in tm.items():
                _CIK.setdefault(k, v["cik"])
            cik = (tm.get(sym) or tm.get(sym.replace(".", "-")) or {}).get("cik")
        except FinanceError:
            cik = None
    _CIK[sym] = cik
    return cik


# ---------------------------------------------------------------- 모으기

def _clean(s: str, n: int = 300) -> str:
    s = unescape(re.sub(r"<[^>]+>", " ", s or ""))
    s = re.sub(r"\s+", " ", s).strip()
    return s[:n]


def _kst_from_rfc822(s: str) -> Optional[str]:
    try:
        t = email.utils.parsedate_to_datetime(s)
    except (TypeError, ValueError, IndexError):
        return None
    if t is None:
        return None
    if t.tzinfo is None:
        t = t.replace(tzinfo=timezone.utc)
    return (t.astimezone(timezone.utc) + timedelta(hours=9)).strftime("%Y-%m-%d %H:%M")


def _rss(url: str, source: str) -> list[dict]:
    raw = collect._get(url, ua=UA_BROWSER, timeout=30, headers={"Accept": "application/rss+xml, application/xml;q=0.9, */*;q=0.5"})
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as e:
        raise FinanceError(f"{source}: RSS 를 읽지 못함 ({e})") from None
    out = []
    for it in root.iter("item"):
        title = _clean(it.findtext("title") or "", 300)
        link = (it.findtext("link") or "").strip()
        if not title or not link:
            continue
        src = it.find("source")
        publisher = (src.text or "").strip() if src is not None and src.text else ("Yahoo Finance" if source == "yahoo" else None)
        if publisher and title.endswith(f" - {publisher}"):   # Google 뉴스는 제목 끝에 언론사 이름을 붙임
            title = title[: -len(publisher) - 3].strip()
        snip = _clean(it.findtext("description") or "", 300)
        if source.startswith("google") or snip.lower().startswith(title.lower()[:40]):
            snip = ""   # Google 뉴스 요약은 제목·링크 목록뿐
        out.append({"url": link, "title": title, "snippet": snip, "source": source, "publisher": publisher,
                    "published": _kst_from_rfc822(it.findtext("pubDate") or "")})
    out.sort(key=lambda x: x.get("published") or "", reverse=True)
    return out[:PER_FEED]


def _google(q: str, lang: str) -> str:
    loc = {"ko": "hl=ko&gl=KR&ceid=KR:ko", "en": "hl=en-US&gl=US&ceid=US:en"}[lang]
    return f"https://news.google.com/rss/search?q={urllib.parse.quote(q)}&{loc}"


def _sec(sym: str, since: str) -> list[dict]:
    cik = _cik(sym)
    if not cik:
        return []
    sub = collect.sec_submissions(cik, since=since[:10])
    c = sub["chunks"][0]
    out = []
    for i in range(len(c.get("form") or [])):
        form = c["form"][i]
        if form not in SEC_FORMS:
            continue
        filed = c["filingDate"][i]
        if filed < since[:10]:
            continue
        acc = (c.get("acceptanceDateTime") or [""] * (i + 1))[i] or ""
        try:
            t = datetime.fromisoformat(acc.replace("Z", "+00:00"))
            pub = (t.astimezone(timezone.utc) + timedelta(hours=9)).strftime("%Y-%m-%d %H:%M")
        except ValueError:
            pub = filed + " 00:00"
        items = [x.strip() for x in ((c.get("items") or [""] * (i + 1))[i] or "").split(",") if x.strip()]
        what = [SEC_8K_ITEMS.get(x, f"항목 {x}") for x in items if x != "9.01"]
        doc = (c.get("primaryDocument") or [""] * (i + 1))[i] or ""
        accn = c["accessionNumber"][i]
        url = f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{accn.replace('-', '')}/{doc}" if doc else \
              f"https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK={cik}&type={urllib.parse.quote(form)}"
        desc = (c.get("primaryDocDescription") or [""] * (i + 1))[i] or ""
        title = f"[SEC {form}] {SEC_FORMS[form]}" + (f" — {', '.join(what)}" if what else "")
        out.append({"url": url, "title": title, "snippet": _clean(desc, 200), "source": "sec", "publisher": "SEC EDGAR",
                    "published": pub, "sec_items": items})
    return out


def gather(h: dict, since: str) -> tuple[list[dict], list[str]]:
    """한 종목의 새 소식 후보 (since = 한국 시각 'YYYY-MM-DD HH:MM' 이후). → (소식들, 오류)."""
    sym, kname = h["symbol"], h["name"]
    feeds: list[tuple[str, callable]] = []
    if h["market"] == "KR":
        feeds.append(("google_ko", lambda: _rss(_google(f'"{kname}" when:2d', "ko"), "google_ko")))
    else:
        ename = _english_name(sym)
        feeds.append(("sec", lambda: _sec(sym, since)))
        feeds.append(("yahoo", lambda: _rss(f"https://feeds.finance.yahoo.com/rss/2.0/headline?s={urllib.parse.quote(sym)}&region=US&lang=en-US", "yahoo")))
        feeds.append(("google_en", lambda: _rss(_google(f'"{ename or sym}" stock when:2d', "en"), "google_en")))
        if kname and kname.upper() != sym:
            feeds.append(("google_ko", lambda: _rss(_google(f'"{kname}" (주가 OR 실적 OR 주식) when:2d', "ko"), "google_ko")))
    got, errors = [], []
    for name, fn in feeds:
        try:
            got += fn()
        except FinanceError as e:
            errors.append(f"{sym} {name}: {e}")
        except Exception as e:   # noqa: BLE001 — 한 출처가 망가져도 나머지는
            errors.append(f"{sym} {name}: {type(e).__name__} {e}")
        time.sleep(0.4)
    out, seen = [], set()
    for x in got:
        if x.get("published") and x["published"] < since:
            continue
        key = re.sub(r"[^0-9a-z가-힣]", "", x["title"].lower())[:60]
        if key in seen:
            continue
        seen.add(key)
        out.append(x)
    return out, errors


def _save_new(sym: str, day: str, items: list[dict]) -> int:
    c = _conn()
    n = 0
    try:
        with c:
            for x in items:
                cur = c.execute("INSERT OR IGNORE INTO fin_news (symbol, day, url, title, snippet, source, publisher, published, topic, seen_at) "
                                "VALUES (?,?,?,?,?,?,?,?,?,?)",
                                (sym, day, x["url"], x["title"], x.get("snippet") or None, x["source"], x.get("publisher"), x.get("published"),
                                 "실적·가이던스" if "2.02" in (x.get("sec_items") or []) else None, _now()))
                n += cur.rowcount
    finally:
        c.close()
    return n


# ---------------------------------------------------------------- 나누기 (무료 LLM)

def _prompt(h: dict, ask: list[dict], done: list[dict]) -> str:
    lines = []
    for i, x in enumerate(ask, 1):
        src = {"sec": "SEC 공시(회사가 낸 서류)", "yahoo": "Yahoo Finance", "google_en": "Google 뉴스(영어)", "google_ko": "Google 뉴스(한국어)"}[x["source"]]
        lines.append(f"{i}. [{src}{' · ' + x['publisher'] if x.get('publisher') and x['source'] != 'sec' else ''} · {x.get('published') or '시각 모름'}] "
                     f"{x['title']}" + (f"\n   요약: {x['snippet']}" if x.get("snippet") else ""))
    prev = "\n".join(f"- [{d['tone']}] {d.get('title_ko') or d['title']}" for d in done[:20])
    return (
        f"당신은 개인 투자자의 보유 종목 소식을 정리하는 조수입니다. 회사: {h['name']} (티커 {h['symbol']}, {'한국' if h['market'] == 'KR' else '미국'} 상장).\n"
        "아래는 이 회사에 대해 새로 들어온 기사·공시 제목입니다. 기사 하나마다 다음을 정하세요.\n"
        "- tone: '호재'(이 회사의 실적·주가에 좋은 쪽으로 읽힘) | '악재'(나쁜 쪽) | '중립'(이 회사 이야기지만 좋고 나쁨이 뚜렷하지 않음) | "
        "'무관'(이 회사가 주인공이 아님 — 여러 종목을 나열한 기사, 이름만 같은 다른 회사·뜻(예: '메타'버스), 광고성 종목 추천 글)\n"
        "- strength: 1(약함 — 소문·일반 언급·작은 주가 움직임) | 2(중간 — 애널리스트 의견·목표가 변화, 업계 흐름, 작은 계약) | "
        "3(강함 — 실적·가이던스, 대형 계약·고객 득실, 규제·소송 결과, 인수합병, 증자·자사주, 경영진 교체)\n"
        f"- topic: {' | '.join(TOPICS)} 중 하나\n"
        "- title_ko: 자연스러운 한국어 제목(한국어 기사면 그대로 다듬기, 60자 이내)\n"
        "- why: 왜 호재·악재·중립인지 쉬운 한국어 한 문장(무관이면 빈 문자열). 제목에 없는 숫자·사실을 지어내지 마세요.\n"
        "- same_as: 앞 번호 기사와 같은 사건이면 그 번호, 아니면 0\n"
        "SEC 8-K '실적 발표'는 숫자를 모르면 '중립'(why 에 '실적 숫자는 공시 원문 확인')으로 두세요. "
        "'사라·팔라·매수 추천' 같은 말은 쓰지 마세요.\n"
        "그리고 headline: 오늘 이 회사 소식 전체(아래 '이미 정리한 오늘 소식' 포함)를 한두 문장으로 — 가장 중요한 호재·악재 중심, 무관 기사는 빼고. 쓸 소식이 없으면 빈 문자열.\n\n"
        + (f"이미 정리한 오늘 소식:\n{prev}\n\n" if prev else "")
        + "새 기사:\n" + "\n".join(lines) + "\n\n"
        'JSON 으로만 답하세요: {"items": [{"i": 1, "tone": "호재", "strength": 2, "topic": "실적·가이던스", "title_ko": "...", "why": "...", "same_as": 0}], "headline": "..."}'
    )


def classify(h: dict, day: str) -> dict:
    """그 종목의 미분류(최근 RETRY_DAYS일)를 한 번에 묻고, 그날 한 줄 요약을 만든다."""
    from app.modules.youtube import textllm
    sym = h["symbol"]
    since = (_kst() - timedelta(days=RETRY_DAYS)).strftime("%Y-%m-%d")
    ask = _q("SELECT * FROM fin_news WHERE symbol = ? AND tone = '미분류' AND day >= ? ORDER BY published DESC LIMIT ?", (sym, since, MAX_ASK))
    done = _q("SELECT * FROM fin_news WHERE symbol = ? AND day = ? AND tone IN ('호재','악재','중립') ORDER BY strength DESC", (sym, day))
    if not ask:
        _day_row(h, day, None, None)
        return {"asked": 0}
    try:
        body, use = textllm.text_llm(_prompt(h, ask, done), max_tokens=6000, use_gemini=True)
    except Exception as e:   # noqa: BLE001 — 모두 막힘 → 미분류로 남김
        _day_row(h, day, None, None)
        return {"asked": len(ask), "error": f"{sym}: LLM 못 씀 — {str(e)[:200]}"}
    res = body.get("items") if isinstance(body, dict) else None
    by_i = {}
    for r in res if isinstance(res, list) else []:
        try:
            by_i[int(r.get("i"))] = r
        except (TypeError, ValueError):
            continue
    model = (use or {}).get("model")
    c = _conn()
    n = 0
    try:
        with c:
            for i, x in enumerate(ask, 1):
                r = by_i.get(i)
                if not r:
                    continue
                tone = r.get("tone") if r.get("tone") in TONES[:4] else None
                if not tone:
                    continue
                try:
                    st = max(1, min(3, int(r.get("strength") or 1)))
                except (TypeError, ValueError):
                    st = 1
                topic = r.get("topic") if r.get("topic") in TOPICS else (x.get("topic") or "기타")
                same = None
                try:
                    j = int(r.get("same_as") or 0)
                    if 0 < j < i:
                        same = ask[j - 1]["id"]
                except (TypeError, ValueError):
                    pass
                why = _clean(str(r.get("why") or ""), 240) or None
                if why and re.search(r"(매수|매도)\s*(추천|권유|하세요)|사세요|파세요", why):
                    why = None
                c.execute("UPDATE fin_news SET tone=?, strength=?, topic=?, title_ko=?, why=?, same_as=?, model=?, classified_at=? WHERE id=?",
                          (tone, st, topic, _clean(str(r.get("title_ko") or ""), 120) or None, why, same, model, _now(), x["id"]))
                n += 1
    finally:
        c.close()
    head = _clean(str((body or {}).get("headline") or ""), 400) or None
    if head and re.search(r"(매수|매도)\s*(추천|권유|하세요)|사세요|파세요", head):
        head = None
    _day_row(h, day, head, model)
    return {"asked": len(ask), "classified": n, "model": model}


def _day_row(h: dict, day: str, headline: Optional[str], model: Optional[str]) -> None:
    cnt = {r["tone"]: r["n"] for r in _q("SELECT tone, COUNT(*) n FROM fin_news WHERE symbol = ? AND day = ? AND same_as IS NULL GROUP BY tone",
                                          (h["symbol"], day))}
    c = _conn()
    try:
        with c:
            old = c.execute("SELECT headline, model FROM fin_news_days WHERE day = ? AND symbol = ?", (day, h["symbol"])).fetchone()
            c.execute("INSERT OR REPLACE INTO fin_news_days (day, symbol, name, headline, n_good, n_bad, n_neutral, model, updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
                      (day, h["symbol"], h["name"], headline or (old["headline"] if old else None), cnt.get("호재", 0), cnt.get("악재", 0),
                       cnt.get("중립", 0), model or (old["model"] if old else None), _now()))
    finally:
        c.close()


# ---------------------------------------------------------------- 한 번 돌기

def run(force: bool = False) -> dict:
    if not _lock.acquire(blocking=False):
        raise FinanceError("호재·악재 정리가 이미 도는 중입니다")
    try:
        STATE.update(running=True, error=None)
        now = _kst()
        day = now.strftime("%Y-%m-%d")
        last = P._setting("news_at") or {}
        since_dt = now - timedelta(days=FIRST_DAYS)
        try:   # 지난 정리 6시간 전부터 (늦게 올라온 기사·시각 차이 여유)
            prev = datetime.strptime(last.get("at", ""), "%Y-%m-%d %H:%M:%S") - timedelta(hours=6)
            since_dt = max(since_dt, prev)
        except ValueError:
            pass
        since = since_dt.strftime("%Y-%m-%d %H:%M")
        hs = holdings()
        done, errors, skipped = [], [], []
        for k, h in enumerate(hs, 1):
            if h["etf"]:
                skipped.append(h["symbol"])
                continue
            STATE["progress"] = f"{k}/{len(hs)} {h['name']} 모으는 중"
            items, errs = gather(h, since)
            errors += errs
            added = _save_new(h["symbol"], day, items)
            STATE["progress"] = f"{k}/{len(hs)} {h['name']} 나누는 중"
            cl, asked, got = {}, 0, 0
            for _ in range(3):   # 한 번에 MAX_ASK 개씩, 많으면 3번까지
                cl = classify(h, day)
                asked += cl.get("asked", 0)
                got += cl.get("classified", 0)
                if cl.get("error") or cl.get("asked", 0) < MAX_ASK or not cl.get("classified"):
                    break
            if cl.get("error"):
                errors.append(cl["error"])
            done.append({"symbol": h["symbol"], "found": len(items), "added": added, "asked": asked, "classified": got, "model": cl.get("model")})
        c = _conn()
        try:
            with c:
                c.execute("DELETE FROM fin_news WHERE day < date('now', ?)", (f"-{KEEP_DAYS} days",))
                c.execute("DELETE FROM fin_news_days WHERE day < date('now', ?)", (f"-{KEEP_DAYS} days",))
        finally:
            c.close()
        pend = _q("SELECT COUNT(*) n FROM fin_news WHERE tone = '미분류' AND day >= ?",
                  ((now - timedelta(days=RETRY_DAYS)).strftime("%Y-%m-%d"),))[0]["n"]
        res = {"at": _now(), "day": day, "since": since, "done": done, "skipped_etf": skipped, "errors": errors[:30],
               "slot": _slot(now), "pending": pend, "retries": (last.get("retries", 0) + 1) if last.get("slot") == _slot(now) else 0}
        P._set_setting("news_at", res)
        return res
    except Exception as e:
        STATE["error"] = f"{type(e).__name__}: {e}"
        raise
    finally:
        STATE.update(running=False, progress=None)
        _lock.release()


def run_background(force: bool = False) -> None:
    if STATE["running"]:
        raise FinanceError("호재·악재 정리가 이미 도는 중입니다")

    def go():
        try:
            run(force)
        except Exception:   # noqa: BLE001 — STATE 에 남음
            pass
    threading.Thread(target=go, name="fin-news", daemon=True).start()


def _slot(now: datetime) -> Optional[str]:
    """지금까지 지난 가장 최근 정리 때 (예 '2026-11-11 07')."""
    for h in sorted(RUN_HOURS, reverse=True):
        if now.hour >= h:
            return f"{now:%Y-%m-%d} {h:02d}"
    y = now - timedelta(days=1)
    return f"{y:%Y-%m-%d} {max(RUN_HOURS):02d}"


def due() -> bool:
    if STATE["running"]:
        return False
    last = P._setting("news_at") or {}
    now = _kst()
    if (last.get("slot") or "") < (_slot(now) or ""):
        return True
    # 무료 LLM 이 막혀 '미분류'가 남았으면 1시간 뒤 다시 (한 정리 때마다 6번까지)
    try:
        ago = (now - datetime.strptime(last.get("at", ""), "%Y-%m-%d %H:%M:%S")).total_seconds()
    except ValueError:
        return False
    return bool(last.get("pending")) and ago > RETRY_MIN * 60 and last.get("retries", 0) < RETRY_MAX


# ---------------------------------------------------------------- 읽기 (화면)

def overview(days: int = 14) -> dict:
    hs = holdings()
    names = {h["symbol"]: h["name"] for h in hs}
    held = [h["symbol"] for h in hs if not h["etf"]]
    since = (_kst() - timedelta(days=days)).strftime("%Y-%m-%d")
    week = (_kst() - timedelta(days=6)).strftime("%Y-%m-%d")
    rows = _q("SELECT id, symbol, day, url, title, title_ko, snippet, source, publisher, published, tone, strength, topic, why, same_as, model "
              "FROM fin_news WHERE day >= ? ORDER BY day DESC, COALESCE(strength, 0) DESC, published DESC", (since,))
    heads = {(r["day"], r["symbol"]): r for r in _q("SELECT * FROM fin_news_days WHERE day >= ?", (since,))}
    dossiers = {r["ticker"] for r in _q("SELECT ticker FROM fin_dossiers")} if _q("SELECT name FROM sqlite_master WHERE name='fin_dossiers'") else set()
    by_day: dict[str, dict] = {}
    for r in rows:
        d = by_day.setdefault(r["day"], {})
        s = d.setdefault(r["symbol"], {"symbol": r["symbol"], "name": names.get(r["symbol"]) or (heads.get((r["day"], r["symbol"])) or {}).get("name") or r["symbol"],
                                       "held": r["symbol"] in held, "dossier": r["symbol"] in dossiers,
                                       "good": [], "bad": [], "neutral": [], "unsorted": [], "other": 0})
        key = {"호재": "good", "악재": "bad", "중립": "neutral", "미분류": "unsorted"}.get(r["tone"])
        if key is None:
            s["other"] += 1
            continue
        s[key].append(r)
    out_days = []
    for day in sorted(by_day, reverse=True):
        syms = list(by_day[day].values())
        for s in syms:
            hd = heads.get((day, s["symbol"])) or {}
            s["headline"], s["model"] = hd.get("headline"), hd.get("model")
            for k in ("good", "bad", "neutral"):   # 같은 사건 묶음: 대표 아래로
                rep = {x["id"]: x for x in s[k] if not x["same_as"]}
                keep = []
                for x in s[k]:
                    if x["same_as"] and x["same_as"] in rep:
                        rep[x["same_as"]].setdefault("also", []).append({"url": x["url"], "publisher": x["publisher"] or x["source"]})
                    else:
                        keep.append(x)
                s[k] = keep
        syms.sort(key=lambda s: (not s["held"], -(sum(x["strength"] or 1 for x in s["good"] + s["bad"])), s["name"]))
        out_days.append({"day": day, "symbols": syms,
                         "n_good": sum(len(s["good"]) for s in syms), "n_bad": sum(len(s["bad"]) for s in syms)})
    wk = {}
    for r in rows:
        if r["day"] >= week and not r["same_as"] and r["tone"] in ("호재", "악재"):
            w = wk.setdefault(r["symbol"], {"good": 0, "bad": 0, "good_w": 0, "bad_w": 0})
            k = "good" if r["tone"] == "호재" else "bad"
            w[k] += 1
            w[k + "_w"] += r["strength"] or 1
    return {"holdings": hs, "days": out_days, "week": wk, "last": P._setting("news_at"), "state": dict(STATE),
            "run_hours": list(RUN_HOURS), "not_advice": NOT_ADVICE, "topics": list(TOPICS)}
