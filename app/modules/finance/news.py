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

v44 (병철 2026-11-11 '이미 과거에 제기된 내용이면 모으지 말고, 주가 상승에 기여했다고 평가되는 호재와 하락에 기여했다고 평가되는 악재를 핵심으로'):
 1) 재탕 거르기 — 두 겹. ① 제목이 최근 45일 안의 소식과 같으면(언론사만 다른 같은 기사) LLM 에 묻지도 않고 '재탕'. ② LLM 에 물을 때
    '이미 정리한 과거 소식(최근 30일)' 목록을 P번호로 함께 주고, 같은 사실·같은 주장을 다시 전하는 기사는 old=P번호 → tone '재탕', repeat_of=그 소식.
    같은 주제라도 새 숫자·새 결정·새 사건이 붙으면 새 소식. 재탕은 화면 목록에서 빼고 개수만 보여 준다(무엇을 뺐는지 펼쳐 볼 수 있음).
 2) 핵심 호재·악재 — attribute(). 종목 일봉(fin_ohlc)으로 '크게 움직인 거래일'(등락 ±1.5% 이상이고 기준 지수 SPY·KODEX 200 보다 같은 방향으로 0.7%p 이상)을 찾고,
    그 무렵의 호재(오른 날)·악재(내린 날) 후보를 모아 무료 LLM 에 한 번(모든 종목 한꺼번에) 묻는다: '이 움직임에 기여했다고 평가할 만한 것은?'
    고른 것만 key=1 + key_why(왜) + tday(거래일)·move(등락)·excess(지수 대비). LLM 이 막히면 규칙(강도 2 이상, 거래일마다 2개)으로 임시로 고르고 key_by='규칙' — 다음 정리 때 다시 묻는다.
    소식 → 거래일 짝짓기: 소식이 나온 뒤 처음 끝난 정규장. 갈래가 '주가 움직임'인 기사(이미 움직인 것을 설명)는 직전에 끝난 장(20시간 안).
    '기여했다고 평가'는 시각이 맞고 기사들이 이유로 꼽는다는 뜻이지 인과를 증명한 것이 아니다 — 화면에 그렇게 적는다.
"""
from __future__ import annotations

import email.utils
import json
import re
import threading
import time
import urllib.parse
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta, timezone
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
TONES = ("호재", "악재", "중립", "무관", "미분류", "재탕")   # 재탕 = 이미 과거에 나온 내용 (v44, 목록에서 뺌)
PAST_DAYS = 30             # LLM 에 '이미 정리한 과거 소식'으로 보여 주는 기간
PAST_MAX = 40              # 그 목록 길이
TITLE_DAYS = 45            # 같은 제목을 재탕으로 보는 기간
KEY_LOOK_DAYS = 10         # 핵심 여부를 따지는 소식의 나이
KEY_SESSIONS = 12          # 살펴보는 최근 거래일 수
MOVE_MIN = 1.5             # '크게 움직인 날' — 종목 등락 % (절댓값)
EXCESS_MIN = 0.7           # 그리고 기준 지수보다 같은 방향으로 이만큼(%p)
KEY_PER_SESSION = 3        # 한 거래일에 핵심으로 고르는 최대 개수
KEY_NOTE = ("핵심 = 주가가 크게 움직인 거래일(등락 ±1.5% 이상이면서 지수보다 0.7%p 이상 같은 방향, 또는 지수보다 1.5%p 이상 혼자 움직인 날)에, 시각이 맞고 기사들이 그 이유로 꼽는 호재·악재를 "
            "무료 LLM 이 고른 것입니다. '기여했다고 평가된다'는 뜻이지 인과를 증명한 것은 아닙니다.")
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
-- v44 에서 더한 칸 (_migrate 가 ALTER 로 붙임): repeat_of(재탕이면 먼저 나온 소식 id) · tday(짝지은 거래일) · move(그날 등락 %) · excess(지수 대비 %p)
--   · key(1 = 핵심) · key_why(왜 그 움직임에 기여했다고 보나) · key_by(고른 모델 또는 '규칙') · key_at(따진 때)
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


NEW_COLS = (("repeat_of", "INTEGER"), ("tday", "TEXT"), ("move", "REAL"), ("excess", "REAL"),
            ("key", "INTEGER DEFAULT 0"), ("key_why", "TEXT"), ("key_by", "TEXT"), ("key_at", "TEXT"))
_migrated = False


def _conn():
    global _migrated
    c = get_conn()
    c.executescript(SCHEMA)
    if not _migrated:   # v44: 기존 줄은 그대로 두고 칸만 더한다
        have = {r[1] for r in c.execute("PRAGMA table_info(fin_news)").fetchall()}
        with c:
            for name, typ in NEW_COLS:
                if name not in have:
                    c.execute(f"ALTER TABLE fin_news ADD COLUMN {name} {typ}")
        _migrated = True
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


def _title_key(t: str) -> str:
    return re.sub(r"[^0-9a-z가-힣]", "", (t or "").lower())[:60]


def _save_new(sym: str, day: str, items: list[dict]) -> tuple[int, int]:
    """새 소식을 적는다. → (새로 적은 수, 그중 제목이 같아 바로 '재탕'으로 둔 수).
    제목이 최근 TITLE_DAYS 일 안의 소식과 같으면(언론사만 다른 같은 기사) LLM 에 묻지 않고 재탕. SEC 공시는 제목이 틀에 박혀 있어 뺀다."""
    since = (_kst() - timedelta(days=TITLE_DAYS)).strftime("%Y-%m-%d")
    old: dict[str, int] = {}
    for r in _q("SELECT id, title, repeat_of FROM fin_news WHERE symbol = ? AND day >= ? AND source != 'sec' ORDER BY id", (sym, since)):
        k = _title_key(r["title"])
        if len(k) >= 12:
            old.setdefault(k, r["repeat_of"] or r["id"])
    c = _conn()
    n = rep = 0
    try:
        with c:
            for x in items:
                k = _title_key(x["title"])
                first = old.get(k) if x["source"] != "sec" and len(k) >= 12 else None
                cur = c.execute("INSERT OR IGNORE INTO fin_news (symbol, day, url, title, snippet, source, publisher, published, topic, seen_at, tone, repeat_of) "
                                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                                (sym, day, x["url"], x["title"], x.get("snippet") or None, x["source"], x.get("publisher"), x.get("published"),
                                 "실적·가이던스" if "2.02" in (x.get("sec_items") or []) else None, _now(),
                                 "재탕" if first else "미분류", first))
                n += cur.rowcount
                rep += cur.rowcount if first else 0
                if cur.rowcount and not first and x["source"] != "sec" and len(k) >= 12:
                    old[k] = cur.lastrowid
    finally:
        c.close()
    return n, rep


# ---------------------------------------------------------------- 나누기 (무료 LLM)

def _past(sym: str, skip: set) -> list[dict]:
    """이미 정리한 과거 소식 (최근 PAST_DAYS 일, 대표 기사만) — 재탕을 가리는 기준. 최근·강한 것부터."""
    since = (_kst() - timedelta(days=PAST_DAYS)).strftime("%Y-%m-%d")
    rows = _q("SELECT id, day, tone, strength, title, title_ko, why FROM fin_news WHERE symbol = ? AND day >= ? AND tone IN ('호재','악재','중립') "
              "AND same_as IS NULL ORDER BY day DESC, COALESCE(strength, 0) DESC, id DESC LIMIT ?", (sym, since, PAST_MAX + len(skip)))
    return [r for r in rows if r["id"] not in skip][:PAST_MAX]


def _prompt(h: dict, ask: list[dict], done: list[dict], day: Optional[str] = None) -> str:
    lines = []
    for i, x in enumerate(ask, 1):
        src = {"sec": "SEC 공시(회사가 낸 서류)", "yahoo": "Yahoo Finance", "google_en": "Google 뉴스(영어)", "google_ko": "Google 뉴스(한국어)"}[x["source"]]
        lines.append(f"{i}. [{src}{' · ' + x['publisher'] if x.get('publisher') and x['source'] != 'sec' else ''} · {x.get('published') or '시각 모름'}] "
                     f"{x['title']}" + (f"\n   요약: {x['snippet']}" if x.get("snippet") else ""))
    prev = "\n".join(f"P{i}. [{d['day'][5:]} {d['tone']}] {d.get('title_ko') or d['title']}" + (f" — {d['why'][:70]}" if d.get("why") else "")
                     for i, d in enumerate(done[:PAST_MAX], 1))
    day = day or _kst().strftime("%Y-%m-%d")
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
        "- old: 이 기사가 아래 '이미 정리한 과거 소식'의 어느 것과 같은 사실·같은 주장을 다시 전할 뿐이면 그 P번호의 숫자(예: P3 이면 3), 아니면 0. "
        "같은 주제라도 새 숫자·새 결정·새 사건이 더해졌으면(예: 소송 '제기' 뒤의 '판결', 실적 '예상' 뒤의 '발표', 목표가를 '또' 바꿈) 새 소식이므로 0. "
        "과거 목록이 없으면 모두 0.\n"
        "SEC 8-K '실적 발표'는 숫자를 모르면 '중립'(why 에 '실적 숫자는 공시 원문 확인')으로 두세요. "
        "'사라·팔라·매수 추천' 같은 말은 쓰지 마세요.\n"
        f"그리고 headline: 오늘({day[5:]}) 이 회사에 '새로' 나온 소식 전체(과거 목록에서 날짜가 {day[5:]} 인 것 포함)를 한두 문장으로 — 가장 중요한 호재·악재 중심, "
        "무관·재탕(old 가 0 이 아닌 것)은 빼고. 새로 쓸 소식이 없으면 빈 문자열.\n\n"
        + (f"이미 정리한 과거 소식 (최근 {PAST_DAYS}일, [월-일 분류]):\n{prev}\n\n" if prev else "")
        + "새 기사:\n" + "\n".join(lines) + "\n\n"
        'JSON 으로만 답하세요: {"items": [{"i": 1, "tone": "호재", "strength": 2, "topic": "실적·가이던스", "title_ko": "...", "why": "...", "same_as": 0, "old": 0}], "headline": "..."}'
    )


def classify(h: dict, day: str) -> dict:
    """그 종목의 미분류(최근 RETRY_DAYS일)를 한 번에 묻고, 그날 한 줄 요약을 만든다."""
    from app.modules.youtube import textllm
    sym = h["symbol"]
    since = (_kst() - timedelta(days=RETRY_DAYS)).strftime("%Y-%m-%d")
    ask = _q("SELECT * FROM fin_news WHERE symbol = ? AND tone = '미분류' AND day >= ? ORDER BY published DESC LIMIT ?", (sym, since, MAX_ASK))
    done = _past(sym, {x["id"] for x in ask})
    if not ask:
        _day_row(h, day, None, None)
        return {"asked": 0}
    try:
        body, use = textllm.text_llm(_prompt(h, ask, done, day), max_tokens=6000, use_gemini=True, task="finance.news")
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
    n = old_n = 0
    try:
        with c:
            for i, x in enumerate(ask, 1):
                r = by_i.get(i)
                if not r:
                    continue
                tone = r.get("tone") if r.get("tone") in TONES[:4] else None
                if not tone:
                    continue
                first = None   # v44: 과거에 이미 나온 내용이면 재탕 (무관은 그대로 무관)
                try:
                    j = int(re.sub(r"\D", "", str(r.get("old") or 0)) or 0)
                    if 0 < j <= len(done) and tone != "무관":
                        first = done[j - 1]["id"]
                except (TypeError, ValueError):
                    pass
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
                c.execute("UPDATE fin_news SET tone=?, strength=?, topic=?, title_ko=?, why=?, same_as=?, repeat_of=?, model=?, classified_at=? WHERE id=?",
                          ("재탕" if first else tone, st, topic, _clean(str(r.get("title_ko") or ""), 120) or None, why,
                           None if first else same, first, model, _now(), x["id"]))
                n += 1
                old_n += 1 if first else 0
            # 대표 기사가 재탕이 됐으면 그 아래 묶인 기사도 함께 재탕
            c.execute("UPDATE fin_news SET tone = '재탕', repeat_of = (SELECT r.repeat_of FROM fin_news r WHERE r.id = fin_news.same_as), same_as = NULL "
                      "WHERE symbol = ? AND same_as IN (SELECT id FROM fin_news WHERE symbol = ? AND tone = '재탕')", (sym, sym))
    finally:
        c.close()
    head = _clean(str((body or {}).get("headline") or ""), 400) or None
    if head and re.search(r"(매수|매도)\s*(추천|권유|하세요)|사세요|파세요", head):
        head = None
    _day_row(h, day, head, model)
    return {"asked": len(ask), "classified": n, "old": old_n, "model": model}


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


# ---------------------------------------------------------------- 핵심 호재·악재 (v44): 주가 움직임과 맞추기

def _sessions(sym: str, market: str, n: int = KEY_SESSIONS, fetch: bool = True) -> list[dict]:
    """끝난 최근 n 거래일 — {date, close_at(장 마감 한국 시각), close, move(%), excess(지수 대비 %p), big}."""
    from app.modules.finance import perf
    bench = P.KR_BENCH if market == "KR" else "SPY"
    if fetch:
        rows, brows = P.ensure_ohlc(sym, 1)["rows"], P.ensure_ohlc(bench, 1)["rows"]
    else:
        since = (date.today() - timedelta(days=n * 3 + 10)).isoformat()
        rows, brows = P.ohlc_rows(sym, since), P.ohlc_rows(bench, since)
    bc = {r[0]: r[4] for r in brows}
    now, out = _kst(), []
    for i in range(1, len(rows)):
        d, c, pd, pc = rows[i][0], rows[i][4], rows[i - 1][0], rows[i - 1][4]
        if not c or not pc:
            continue
        dt = date.fromisoformat(d)
        close_at = datetime(dt.year, dt.month, dt.day, 15, 30) if market == "KR" else perf.close_kst(dt)
        if close_at > now:      # 아직 안 끝난 장(장중·장외로 미리 생긴 봉)은 뺌
            continue
        mv = (c / pc - 1) * 100
        ex = mv - (bc[d] / bc[pd] - 1) * 100 if bc.get(d) and bc.get(pd) else None
        # 크게 움직인 날: 등락 ±1.5% 이상이면서 지수보다 같은 방향 0.7%p 이상, 또는 등락 ±1% 이상이면서 지수보다 1.5%p 이상(시장은 잠잠한데 혼자 움직임)
        big = abs(mv) >= MOVE_MIN and (ex is None or (ex * mv > 0 and abs(ex) >= EXCESS_MIN)) \
            or (ex is not None and ex * mv > 0 and abs(ex) >= MOVE_MIN and abs(mv) >= 1.0)
        out.append({"date": d, "close_at": close_at, "close": c, "move": round(mv, 2), "excess": None if ex is None else round(ex, 2), "big": big})
    return out[-n:]


def _pub(x: dict) -> datetime:
    for v in (x.get("published"), (x.get("seen_at") or "")[:16]):
        try:
            return datetime.strptime(v or "", "%Y-%m-%d %H:%M")
        except ValueError:
            continue
    return _kst()


def _match(x: dict, sess: list[dict]) -> tuple[Optional[dict], bool]:
    """소식 하나를 거래일과 짝짓는다. → (방향이 맞는 '크게 움직인 날' 또는 None, 결론이 났나).
    결론이 안 남 = 소식 뒤의 장이 아직 안 끝남(다음 정리 때 다시)."""
    pub, want = _pub(x), (1 if x["tone"] == "호재" else -1)
    after = next((s for s in sess if s["close_at"] > pub), None)
    before = next((s for s in reversed(sess) if s["close_at"] <= pub and pub - s["close_at"] <= timedelta(hours=20)), None)
    order = [before, after] if x.get("topic") == "주가 움직임" else [after]
    for s in order:
        if s and s["big"] and s["move"] * want > 0:
            return s, True
    return None, after is not None


def _key_prompt(groups: list[dict]) -> str:
    parts = []
    for g in groups:
        h = g["h"]
        parts.append(f"## {h['name']} ({h['symbol']})")
        for s in g["sessions"]:
            parts.append(f"거래일 {s['date']} (장 마감 한국 시각 {s['close_at']:%m-%d %H:%M}) — 주가 {s['move']:+.2f}%"
                         + (f", 지수 대비 {s['excess']:+.2f}%p" if s["excess"] is not None else "") + " · 후보:")
            for x in s["cands"]:
                parts.append(f"  - id {x['id']} [{x['tone']} · 강도 {x.get('strength') or 1} · {x.get('topic') or '기타'} · {(x.get('published') or '')[5:]}] "
                             f"{x.get('title_ko') or x['title']}" + (f" — {x['why'][:90]}" if x.get("why") else ""))
    return (
        "당신은 개인 투자자를 위해 '주가가 왜 움직였나'를 정리하는 조수입니다. 아래는 종목마다 주가가 크게 움직인 거래일과, 그 무렵 나온 소식 후보입니다 "
        "(오른 날에는 호재 후보, 내린 날에는 악재 후보만 있습니다).\n"
        f"거래일마다 그날 움직임에 '기여했다고 평가할 수 있는' 후보를 고르세요 (0~{KEY_PER_SESSION}개).\n"
        "고르는 기준 — (1) 기사 제목·설명이 스스로 그 주가 움직임의 이유로 든 것(예: '…로 주가 하락'), "
        "(2) 실적·가이던스, 대형 계약·고객, 규제·소송 결과, 인수합병처럼 그만한 움직임을 설명할 만한 큰 소식이면서 시각이 맞는 것"
        "(장 마감 전에 나왔거나, 마감 직후 그 움직임을 설명한 기사).\n"
        "고르지 않는 것 — 이 회사가 주인공이 아닌 소식(이름만 비슷한 다른 회사 — 예: 메타 플랫폼스와 '메타랩스'는 다른 회사), 작은 소식, 일반 언급·전망 글, 시각이 안 맞는 것, 같은 이유를 되풀이한 두 번째 기사(대표 하나만). 설명할 후보가 없으면 그 거래일은 비워 두세요.\n"
        "why: 왜 그 움직임에 기여했다고 보는지 쉬운 한국어 한 문장. 제목·설명에 없는 사실이나 숫자를 지어내지 말고, '사라·팔라' 같은 말은 쓰지 마세요.\n\n"
        + "\n".join(parts) + "\n\n"
        'JSON 으로만 답하세요: {"keys": [{"id": 123, "why": "..."}]}'
    )


def attribute(hs: Optional[list[dict]] = None) -> dict:
    """주가를 올린 호재 · 내린 악재를 고른다 (모든 종목을 LLM 한 번에). 새로 따질 소식이 없으면 LLM 을 부르지 않는다."""
    from app.modules.youtube import textllm
    hs = [h for h in (hs or holdings()) if not h["etf"]]
    now = _kst()
    since = (now - timedelta(days=KEY_LOOK_DAYS)).strftime("%Y-%m-%d")
    redo = (now - timedelta(hours=3)).strftime("%Y-%m-%d %H:%M:%S")     # 규칙으로 임시로 고른 것은 3시간 뒤부터 다시 묻는다
    groups, settle, errors = [], [], []
    for h in hs:
        rows = _q("SELECT * FROM fin_news WHERE symbol = ? AND day >= ? AND tone IN ('호재','악재') AND same_as IS NULL "
                  "AND (key_at IS NULL OR (key_by = '규칙' AND key_at < ?)) ORDER BY COALESCE(strength, 0) DESC, published", (h["symbol"], since, redo))
        if not rows:
            continue
        try:
            sess = _sessions(h["symbol"], h["market"])
        except Exception as e:   # noqa: BLE001 — 일봉을 못 받으면 그 종목은 다음에
            errors.append(f"{h['symbol']} 일봉: {str(e)[:80]}")
            continue
        by_day: dict[str, dict] = {}
        for x in rows:
            s, done = _match(x, sess)
            if s:
                by_day.setdefault(s["date"], {**s, "cands": []})["cands"].append(x)
            elif done:
                after = next((t for t in sess if t["close_at"] > _pub(x)), None)
                settle.append((x["id"], after))
        if by_day:
            for s in by_day.values():
                s["cands"] = s["cands"][:12]
            groups.append({"h": h, "sessions": [by_day[d] for d in sorted(by_day)]})
    c = _conn()
    try:
        with c:   # 크게 움직인 날과 안 맞은 소식 = 핵심 아님 (결론)
            for nid, s in settle:
                c.execute("UPDATE fin_news SET key = 0, key_why = NULL, key_by = NULL, key_at = ?, tday = ?, move = ?, excess = ? WHERE id = ?",
                          (_now(), s and s["date"], s and s["move"], s and s["excess"], nid))
    finally:
        c.close()
    cands = {x["id"]: (x, s) for g in groups for s in g["sessions"] for x in s["cands"]}
    if not cands:
        return {"sessions": 0, "candidates": 0, "keys": 0, "settled": len(settle), **({"error": " / ".join(errors)} if errors else {})}
    picks: dict[int, str] = {}
    by, err = None, None
    try:
        body, use = textllm.text_llm(_key_prompt(groups), max_tokens=3000, use_gemini=True, task="finance.news_key")
        by = (use or {}).get("model") or "LLM"
        per: dict[tuple, int] = {}
        for r in (body.get("keys") if isinstance(body, dict) else None) or []:
            try:
                nid = int(r.get("id"))
            except (TypeError, ValueError, AttributeError):
                continue
            if nid not in cands or nid in picks:
                continue
            x, s = cands[nid]
            k = (x["symbol"], s["date"])
            if per.get(k, 0) >= KEY_PER_SESSION:
                continue
            why = _clean(str(r.get("why") or ""), 240)
            if re.search(r"(매수|매도)\s*(추천|권유|하세요)|사세요|파세요", why):
                why = ""
            per[k] = per.get(k, 0) + 1
            picks[nid] = why
    except Exception as e:   # noqa: BLE001 — LLM 이 모두 막힘 → 규칙으로 임시
        err = f"LLM 못 씀 — 규칙(강도 2 이상)으로 임시로 고름: {str(e)[:120]}"
        by = "규칙"
        for g in groups:
            for s in g["sessions"]:
                for x in [x for x in s["cands"] if (x.get("strength") or 1) >= 2][:2]:
                    picks[x["id"]] = (f"{s['date'][5:]} 주가가 {s['move']:+.1f}%"
                                      + (f"(지수 대비 {s['excess']:+.1f}%p)" if s["excess"] is not None else "") + f" 움직인 날 무렵의 {x['tone']} — 시각이 맞아 임시로 고름")
    c = _conn()
    try:
        with c:
            for nid, (x, s) in cands.items():
                c.execute("UPDATE fin_news SET key = ?, key_why = ?, key_by = ?, key_at = ?, tday = ?, move = ?, excess = ? WHERE id = ?",
                          (1 if nid in picks else 0, picks.get(nid) or None, by, _now(), s["date"], s["move"], s["excess"], nid))
    finally:
        c.close()
    out = {"sessions": sum(len(g["sessions"]) for g in groups), "candidates": len(cands), "keys": len(picks), "settled": len(settle), "by": by}
    if err or errors:
        out["error"] = " / ".join([e for e in [err] + errors if e])
    return out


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
            added, old_n = _save_new(h["symbol"], day, items)
            STATE["progress"] = f"{k}/{len(hs)} {h['name']} 나누는 중"
            cl, asked, got = {}, 0, 0
            for _ in range(3):   # 한 번에 MAX_ASK 개씩, 많으면 3번까지
                cl = classify(h, day)
                asked += cl.get("asked", 0)
                got += cl.get("classified", 0)
                old_n += cl.get("old", 0)
                if cl.get("error") or cl.get("asked", 0) < MAX_ASK or not cl.get("classified"):
                    break
            if cl.get("error"):
                errors.append(cl["error"])
            done.append({"symbol": h["symbol"], "found": len(items), "added": added, "asked": asked, "classified": got, "old": old_n, "model": cl.get("model")})
        c = _conn()
        try:
            with c:
                c.execute("DELETE FROM fin_news WHERE day < date('now', ?)", (f"-{KEEP_DAYS} days",))
                c.execute("DELETE FROM fin_news_days WHERE day < date('now', ?)", (f"-{KEEP_DAYS} days",))
        finally:
            c.close()
        STATE["progress"] = "주가 움직임과 맞춰 핵심 호재·악재 고르는 중"
        try:   # v44: 주가를 올린 호재 · 내린 악재
            key = attribute(hs)
        except Exception as e:   # noqa: BLE001 — 핵심 고르기가 실패해도 정리는 남긴다
            key = {"error": f"{type(e).__name__}: {e}"[:200]}
        if key.get("error"):
            errors.append(f"핵심 고르기: {key['error']}")
        pend = _q("SELECT COUNT(*) n FROM fin_news WHERE tone = '미분류' AND day >= ?",
                  ((now - timedelta(days=RETRY_DAYS)).strftime("%Y-%m-%d"),))[0]["n"]
        res = {"at": _now(), "day": day, "since": since, "done": done, "skipped_etf": skipped, "errors": errors[:30], "key": key,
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

def mark_irrelevant(nid: int) -> dict:
    """병철이 화면에서 '이 회사 소식 아님'을 누름 — LLM 이 이름만 같은 다른 회사 소식을 잘못 넣었을 때.
    그 소식과 그 아래 묶인 같은 소식(same_as)을 '무관'으로 돌리고 핵심에서 뺀다. 다시 묻지 않는다(key_at 을 남김)."""
    c = _conn()
    try:
        with c:
            n = c.execute("UPDATE fin_news SET tone = '무관', key = 0, key_why = NULL, key_by = '직접', key_at = ? WHERE id = ? OR same_as = ?",
                          (_now(), nid, nid)).rowcount
    finally:
        c.close()
    if not n:
        raise FinanceError(f"소식 {nid} 이(가) 없습니다")
    return {"id": nid, "changed": n}


def overview(days: int = 14) -> dict:
    hs = holdings()
    names = {h["symbol"]: h["name"] for h in hs}
    held = [h["symbol"] for h in hs if not h["etf"]]
    since = (_kst() - timedelta(days=days)).strftime("%Y-%m-%d")
    week = (_kst() - timedelta(days=6)).strftime("%Y-%m-%d")
    rows = _q("SELECT id, symbol, day, url, title, title_ko, snippet, source, publisher, published, tone, strength, topic, why, same_as, model, "
              "repeat_of, key, key_why, key_by, tday, move, excess "
              "FROM fin_news WHERE day >= ? ORDER BY day DESC, COALESCE(strength, 0) DESC, published DESC", (since,))
    first = {r["id"]: r for r in _q("SELECT id, day, title, title_ko, url FROM fin_news WHERE id IN (SELECT repeat_of FROM fin_news WHERE day >= ? AND repeat_of IS NOT NULL)", (since,))}
    heads = {(r["day"], r["symbol"]): r for r in _q("SELECT * FROM fin_news_days WHERE day >= ?", (since,))}
    dossiers = {r["ticker"] for r in _q("SELECT ticker FROM fin_dossiers")} if _q("SELECT name FROM sqlite_master WHERE name='fin_dossiers'") else set()
    by_day: dict[str, dict] = {}
    for r in rows:
        d = by_day.setdefault(r["day"], {})
        s = d.setdefault(r["symbol"], {"symbol": r["symbol"], "name": names.get(r["symbol"]) or (heads.get((r["day"], r["symbol"])) or {}).get("name") or r["symbol"],
                                       "held": r["symbol"] in held, "dossier": r["symbol"] in dossiers,
                                       "good": [], "bad": [], "neutral": [], "unsorted": [], "other": 0, "repeats": []})
        if r["tone"] == "재탕":   # v44: 이미 나온 내용 — 목록에서 빼고, 무엇을 뺐는지만
            f = first.get(r["repeat_of"]) or {}
            s["repeats"].append({"title": r["title_ko"] or r["title"], "url": r["url"], "publisher": r["publisher"],
                                 "first_day": f.get("day"), "first_title": f.get("title_ko") or f.get("title")})
            continue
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
            "run_hours": list(RUN_HOURS), "not_advice": NOT_ADVICE, "topics": list(TOPICS),
            "key": key_view(hs, since), "key_note": KEY_NOTE, "move_min": MOVE_MIN, "excess_min": EXCESS_MIN}


def key_view(hs: Optional[list[dict]] = None, since: Optional[str] = None) -> list[dict]:
    """핵심 호재·악재 (화면·아침 신문): 종목마다 최근 거래일 움직임과, 주가를 올린 호재 · 내린 악재."""
    hs = [h for h in (hs or holdings()) if not h["etf"]]
    since = since or (_kst() - timedelta(days=14)).strftime("%Y-%m-%d")
    rows = _q("SELECT id, symbol, day, url, title, title_ko, source, publisher, published, tone, strength, topic, why, key_why, key_by, tday, move, excess "
              "FROM fin_news WHERE key = 1 AND tone IN ('호재','악재') AND COALESCE(tday, day) >= ? ORDER BY tday DESC, COALESCE(strength, 0) DESC", (since,))
    out = []
    for h in hs:
        try:
            sess = _sessions(h["symbol"], h["market"], 7, fetch=False)
        except Exception:   # noqa: BLE001
            sess = []
        mine = [r for r in rows if r["symbol"] == h["symbol"]]
        out.append({"symbol": h["symbol"], "name": h["name"],
                    "sessions": [{"date": s["date"], "move": s["move"], "excess": s["excess"], "big": s["big"]} for s in sess],
                    "good": [r for r in mine if r["tone"] == "호재"], "bad": [r for r in mine if r["tone"] == "악재"]})
    return out
