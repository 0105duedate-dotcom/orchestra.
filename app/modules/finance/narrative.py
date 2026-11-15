"""섹터 내러티브 추적 (v44, 병철 요청 2026-11-11 '현재 시장에서 도는 내러티브를 여러 기사들이나 보고서를 보고서 지속적으로 업데이트하는 프로그램 —
AI 내러티브의 최근 향방은 좋았다 안 좋았다 하잖아. 내가 보유하고 있는 종목이 포함된 섹터에 대해서 어떤 내러티브가 돌고 있는지').

낱말부터:
  내러티브 = 시장 참여자들이 어떤 섹터를 사고파는 '이유'로 되풀이해 말하는 이야기 (예: 'AI 설비투자가 이익으로 돌아오나', '약가 인하 압박').
            개별 회사의 단발 소식(호재·악재, news.py)과 다르다 — 여러 기사가 같은 틀로 반복하는 '섹터 전체의 이야기'.
  방향(stance) = 그 이야기가 섹터 주가에 우호 / 비우호 / 혼조(찬반이 맞섬) 중 어느 쪽으로 도는가.
  흐름(trend)  = 지난 기록과 견줘 강해짐 / 유지 / 약해짐 / 뒤집힘(방향이 바뀜) / 새로 등장.
  열기(heat)   = 1 가끔 언급 · 2 여러 매체가 다룸 · 3 시장의 중심 화제.

무엇을: 내 계좌 종목(ETF 뺌)이 속한 GICS 섹터마다, 그날 새로 나온 자료에서 내러티브를 뽑아 '이어서' 적는다.
  이미 추적 중인 내러티브면 그 줄에 오늘 기록을 더하고(방향·흐름·열기·오늘 무슨 일), 새 이야기면 새로 만든다. → 좋았다 안 좋았다 하는 흐름이 날짜별로 남는다.
자료 (모두 키 없이, 노트북 서버가 직접 + orchestra 가 이미 가진 것):
  1) Google 뉴스 RSS — 섹터·세부 업종 검색어(영어·한국어, SECTORS · SUB_QUERIES · config finance.json "narrative_queries" 로 더함). 제목만(원문은 옮기지 않음).
  2) 보유 종목 소식 — news.py 가 그 사이 나눈 강도 2 이상 호재·악재(섹터 이야기를 강화·약화하는 근거로).
  3) 애널리스트·기관 견해 — fin_views 에 그 사이 들어온 섹터·보유 종목 견해(증권사 보고서 요약).
  4) 유튜브 장표 — yt_charts 중 그 섹터·보유 종목에 닿는 것(영상 속 주장으로 표시).
어떻게: 섹터마다 무료 LLM 한 번(news.py 와 같은 통로 youtube.textllm). 추적 중인 내러티브 목록과 최근 기록을 함께 줘서 같은 이야기를 새로 만들지 않게 한다.
  다른 섹터의 내러티브 이름도 보여 줘서 같은 이야기(예: AI 설비투자)는 한 내러티브가 여러 섹터에 걸치게 한다(기록은 섹터마다 따로).
언제: 아침 8시 · 저녁 8시 뒤 한 번씩(호재·악재 정리 7시·19시 다음, 아침 신문 9시 앞). 화면 [지금 살피기].
표 fin_narratives(내러티브 하나) · fin_narr_log(내러티브 × 섹터 × 날 한 줄). 기록은 400일 둔다. 14일 조용하면 화면에서 '식음'.
규칙: 사라·팔라는 쓰지 않는다. 내러티브는 '시장에서 도는 이야기'이지 사실 판정이 아니다 — 근거 기사 링크를 함께 둔다. 결정(kind=결정) 기록 없음.
  계좌 종목은 MCP 로 내보내지 않는다(이 모듈에 MCP 도구 없음).
"""
from __future__ import annotations

import json
import re
import threading
import time
from datetime import datetime, timedelta
from typing import Optional

from app.core.db import get_conn
from app.modules.finance import collect, news
from app.modules.finance import portfolio as P
from app.modules.finance.collect import FinanceError

RUN_HOURS = (8, 20)
FIRST_DAYS = 3             # 처음(또는 오래 꺼져 있던 뒤) 거슬러 보는 날 수
PER_FEED = 10              # 검색어마다 최신 몇 개
MAX_ITEMS = 45             # 섹터마다 LLM 에 주는 자료 수
MAX_NARR = 6               # 한 번에 섹터마다 적는 내러티브 수
QUIET_DAYS = 14            # 이만큼 기록이 없으면 '식음'
KEEP_DAYS = 400
RETRY_MIN = 60
RETRY_MAX = 4
STANCES = ("우호", "비우호", "혼조")
TRENDS = ("강해짐", "유지", "약해짐", "뒤집힘", "새로 등장")
NOTE = ("내러티브는 '시장에서 지금 도는 이야기'를 기사 제목·보고서 요약에서 무료 LLM 이 뽑은 것입니다. 사실 판정도, 사거나 팔라는 뜻도 아닙니다 — "
        "근거 기사를 눌러 확인하세요.")

# GICS 섹터(영어 이름) → ETF · 한국어 이름 · 검색어. 검색어는 '섹터 전체 이야기'가 걸리게 넓게.
SECTORS = {
    "Information Technology": {"etf": "XLK", "ko": "기술", "alias": ["정보기술", "기술", "IT"],
                               "en": ['"tech stocks"', '"AI trade" OR "AI stocks" OR "AI bubble"', '"software stocks"'],
                               "kr": ["기술주 뉴욕증시", "AI 관련주 전망"]},
    "Communication Services": {"etf": "XLC", "ko": "통신서비스", "alias": ["커뮤니케이션", "통신서비스", "통신"],
                               "en": ['"big tech" stocks', '"digital advertising" OR "ad spending" stocks', '"AI capex" OR "AI spending" hyperscalers'],
                               "kr": ["빅테크 주가", "빅테크 AI 투자"]},
    "Consumer Discretionary": {"etf": "XLY", "ko": "경기소비재", "alias": ["경기소비재", "임의소비재"],
                               "en": ['"consumer discretionary" stocks', '"consumer spending" retail stocks', '"e-commerce" stocks'],
                               "kr": ["미국 소비 둔화 증시", "경기소비재 주가"]},
    "Consumer Staples": {"etf": "XLP", "ko": "필수소비재", "alias": ["필수소비재"],
                         "en": ['"consumer staples" stocks', '"defensive stocks"'], "kr": ["필수소비재 주가"]},
    "Energy": {"etf": "XLE", "ko": "에너지", "alias": ["에너지"],
               "en": ['"energy stocks"', '"oil prices" stocks OPEC'], "kr": ["에너지주 유가"]},
    "Financials": {"etf": "XLF", "ko": "금융", "alias": ["금융"],
                   "en": ['"bank stocks"', '"financial stocks" rates'], "kr": ["미국 은행주", "금융주 금리"]},
    "Health Care": {"etf": "XLV", "ko": "헬스케어", "alias": ["헬스케어", "건강관리", "제약"],
                    "en": ['"healthcare stocks"', '"pharma stocks" OR "drugmakers"', '"drug pricing" OR "pharma tariffs"'],
                    "kr": ["제약주 약가", "미국 헬스케어 주가"]},
    "Industrials": {"etf": "XLI", "ko": "산업재", "alias": ["산업재"],
                    "en": ['"industrial stocks"', '"manufacturing" stocks tariffs'], "kr": ["산업재 주가"]},
    "Materials": {"etf": "XLB", "ko": "소재", "alias": ["소재"],
                  "en": ['"materials stocks"', '"commodity" stocks metals'], "kr": ["소재주 원자재"]},
    "Utilities": {"etf": "XLU", "ko": "유틸리티", "alias": ["유틸리티"],
                  "en": ['"utility stocks"', '"power demand" data centers utilities'], "kr": ["유틸리티 전력 수요 주가"]},
    "Real Estate": {"etf": "XLRE", "ko": "부동산", "alias": ["부동산", "리츠"],
                    "en": ['"REITs" stocks', '"real estate stocks" rates'], "kr": ["리츠 금리"]},
}
BY_ETF = {v["etf"]: {**v, "gics": k} for k, v in SECTORS.items()}
# 세부 업종(GICS sub-industry)에 든 말 → 더할 검색어
SUB_QUERIES = (
    ("Semiconductor", '"chip stocks" OR "semiconductor stocks"'),
    ("Software", '"software stocks" AI disruption OR "SaaS"'),
    ("Interactive Media", '"Meta" OR "Alphabet" AI spending investors'),
    ("Broadline Retail", '"Amazon" OR "retail" stocks consumer AWS cloud'),
    ("Pharmaceuticals", '"big pharma" stocks patent OR pipeline OR pricing'),
    ("Biotechnology", '"biotech stocks"'),
    ("Automobile", '"EV stocks" OR "auto stocks"'),
    ("Banks", '"bank earnings" OR "net interest income"'),
    ("Aerospace", '"defense stocks"'),
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS fin_narratives (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    name       TEXT NOT NULL,              -- 짧은 이름 (예: AI 설비투자 과잉 논쟁)
    summary    TEXT,                       -- 이 이야기가 무엇인가 (2~3문장)
    sectors    TEXT NOT NULL DEFAULT '[]', -- 걸친 섹터 ETF 코드들 (JSON)
    tickers    TEXT NOT NULL DEFAULT '[]', -- 닿는 보유 종목 (JSON)
    first_day  TEXT NOT NULL,
    last_day   TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS fin_narr_log (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    narrative_id INTEGER NOT NULL,
    sector       TEXT NOT NULL,            -- ETF 코드
    day          TEXT NOT NULL,            -- 한국 날짜
    stance       TEXT NOT NULL,            -- 우호 | 비우호 | 혼조
    trend        TEXT NOT NULL,            -- 강해짐 | 유지 | 약해짐 | 뒤집힘 | 새로 등장
    heat         INTEGER NOT NULL DEFAULT 1,
    today        TEXT,                     -- 그날 이 이야기가 어떻게 움직였나
    sources      TEXT NOT NULL DEFAULT '[]', -- 근거 [{title, url, publisher, published, kind}]
    model        TEXT,
    created_at   TEXT NOT NULL,
    updated_at   TEXT NOT NULL,
    UNIQUE (narrative_id, sector, day)
);
CREATE INDEX IF NOT EXISTS fin_narr_log_day ON fin_narr_log(day, sector);
"""

_lock = threading.Lock()
STATE = {"running": False, "progress": None, "error": None}


def _conn():
    news._conn().close()   # fin_news 의 v44 칸(key·key_why 등)이 먼저 있어야 한다 — 서버를 켠 뒤 호재·악재를 아직 안 열었어도
    c = get_conn()
    c.executescript(SCHEMA)
    return c


def _q(sql: str, params=()) -> list[dict]:
    c = _conn()
    try:
        return [dict(r) for r in c.execute(sql, params).fetchall()]
    finally:
        c.close()


def _j(v, d):
    try:
        return json.loads(v) if v else d
    except (TypeError, ValueError):
        return d


_kst, _now, _clean = news._kst, news._now, news._clean


# ---------------------------------------------------------------- 어떤 섹터

def my_sectors() -> tuple[list[dict], list[dict]]:
    """내 계좌 종목이 속한 섹터. → ([{etf, name, gics, holdings:[{symbol,name,sub}], subs}], 섹터를 몰라 뺀 종목들).
    섹터는 fin_universe(GICS) → fin_companies(ETF 코드) → config finance.json "narrative_sectors": {"종목": "XLK"} 순서로 찾는다."""
    manual = {str(k).upper(): str(v).upper() for k, v in (collect.config().get("narrative_sectors") or {}).items()}
    out: dict[str, dict] = {}
    unknown = []
    for h in news.holdings():
        if h["etf"]:
            continue
        sym = h["symbol"]
        etf, sub = manual.get(sym), None
        u = _q("SELECT sector, sub_industry FROM fin_universe WHERE ticker = ?", (sym,))
        if u:
            sub = u[0].get("sub_industry")
            etf = etf or (SECTORS.get(u[0].get("sector") or "") or {}).get("etf")
        if not etf:
            c = _q("SELECT sector FROM fin_companies WHERE ticker = ?", (sym,))
            etf = c[0]["sector"] if c and c[0].get("sector") in BY_ETF else None
        if etf not in BY_ETF:
            unknown.append({"symbol": sym, "name": h["name"]})
            continue
        s = out.setdefault(etf, {"etf": etf, "name": BY_ETF[etf]["ko"], "gics": BY_ETF[etf]["gics"], "holdings": [], "subs": []})
        s["holdings"].append({"symbol": sym, "name": h["name"], "sub": sub})
        if sub and sub not in s["subs"]:
            s["subs"].append(sub)
    return list(out.values()), unknown


def _queries(sec: dict) -> list[tuple[str, str]]:
    info = BY_ETF[sec["etf"]]
    extra = (collect.config().get("narrative_queries") or {}).get(sec["etf"]) or {}
    en = list(info["en"]) + [q for key, q in SUB_QUERIES if any(key.lower() in (s or "").lower() for s in sec["subs"])] + list(extra.get("en") or [])
    kr = list(info["kr"]) + list(extra.get("kr") or [])
    seen, out = set(), []
    for lang, qs in (("en", en), ("ko", kr)):
        for q in qs:
            if q not in seen:
                seen.add(q)
                out.append((lang, q))
    return out


# ---------------------------------------------------------------- 자료 모으기

def gather(sec: dict, since: str) -> tuple[list[dict], list[str]]:
    """한 섹터의 새 자료 (since = 한국 시각 'YYYY-MM-DD HH:MM' 이후). → (자료들, 오류). 자료 = {kind, title, note, url, publisher, published}."""
    items, errors = [], []
    syms = [h["symbol"] for h in sec["holdings"]]
    # 1) Google 뉴스
    for lang, q in _queries(sec):
        try:
            for x in news._rss(news._google(f"{q} when:2d", lang), f"google_{lang}")[:PER_FEED]:
                if x.get("published") and x["published"] < since:
                    continue
                items.append({"kind": "기사", "title": x["title"], "note": "", "url": x["url"], "publisher": x.get("publisher"), "published": x.get("published")})
        except FinanceError as e:
            errors.append(f"{sec['name']} 뉴스({q[:24]}): {e}")
        except Exception as e:   # noqa: BLE001 — 한 검색어가 망가져도 나머지는
            errors.append(f"{sec['name']} 뉴스({q[:24]}): {type(e).__name__} {e}")
        time.sleep(0.4)
    seen, news_items = set(), []
    for x in sorted(items, key=lambda x: x.get("published") or "", reverse=True):
        k = news._title_key(x["title"])
        if k in seen:
            continue
        seen.add(k)
        news_items.append(x)
    own = []
    ph = ",".join("?" * len(syms)) or "''"
    # 2) 보유 종목 소식 (강도 2 이상, 대표 기사)
    for r in _q(f"SELECT symbol, title, title_ko, why, url, publisher, published, tone, strength FROM fin_news WHERE symbol IN ({ph}) AND tone IN ('호재','악재') "
                "AND same_as IS NULL AND COALESCE(strength, 1) >= 2 AND seen_at >= ? ORDER BY strength DESC, published DESC LIMIT 12", (*syms, since + ":00")):
        own.append({"kind": f"보유 종목 소식 · {r['symbol']} {r['tone']}", "title": r["title_ko"] or r["title"], "note": r["why"] or "",
                    "url": r["url"], "publisher": r["publisher"], "published": r["published"]})
    # 3) 애널리스트·기관 견해
    if _q("SELECT name FROM sqlite_master WHERE name = 'fin_views'"):
        for r in _q(f"SELECT scope, target, house, stance, summary, url, as_of, created_at FROM fin_views WHERE created_at >= ? AND "
                    f"((scope = '기업' AND target IN ({ph})) OR scope = '섹터') ORDER BY created_at DESC LIMIT 12", (since + ":00", *syms)):
            if r["scope"] == "섹터" and not any(a in (r["target"] or "") for a in BY_ETF[sec["etf"]]["alias"] + [sec["etf"]]):
                continue
            own.append({"kind": f"애널리스트 견해 · {r['house'] or ''} → {r['target']} {r['stance'] or ''}".strip(), "title": _clean(r["summary"], 220), "note": "",
                        "url": r["url"], "publisher": r["house"], "published": (r["as_of"] or r["created_at"] or "")[:16]})
    # 4) 유튜브 장표 (영상 속 주장)
    if _q("SELECT name FROM sqlite_master WHERE name = 'yt_charts'"):
        for r in _q("SELECT c.title, c.reading, c.said, c.sectors, c.tickers, c.done_at, n.url, n.channel FROM yt_charts c LEFT JOIN yt_notes n ON n.id = c.note_id "
                    "WHERE c.done_at >= ? AND c.title IS NOT NULL ORDER BY c.done_at DESC LIMIT 60", (since + ":00",)):
            secs, tks = _j(r["sectors"], []), _j(r["tickers"], [])
            if not (set(tks) & set(syms)) and not any(a in secs for a in BY_ETF[sec["etf"]]["alias"]):
                continue
            own.append({"kind": f"유튜브 장표(영상 속 주장) · {r['channel'] or ''}".strip(" ·"), "title": r["title"], "note": _clean(r["said"] or r["reading"] or "", 200),
                        "url": r["url"], "publisher": r["channel"], "published": (r["done_at"] or "")[:16]})
            if sum(1 for x in own if x["kind"].startswith("유튜브")) >= 6:
                break
    room = max(MAX_ITEMS - len(own), 20)
    return news_items[:room] + own, errors


# ---------------------------------------------------------------- LLM

def _tracked(etf: str) -> tuple[list[dict], list[dict]]:
    """(이 섹터에서 추적 중인 내러티브 + 최근 기록 3개, 다른 섹터의 내러티브) — 최근 60일 안에 기록이 있는 것."""
    since = (_kst() - timedelta(days=60)).strftime("%Y-%m-%d")
    mine, others = [], []
    for n in _q("SELECT * FROM fin_narratives WHERE last_day >= ? ORDER BY last_day DESC, id DESC", (since,)):
        if etf in _j(n["sectors"], []):
            n["logs"] = _q("SELECT day, stance, trend, heat, today FROM fin_narr_log WHERE narrative_id = ? AND sector = ? ORDER BY day DESC LIMIT 3", (n["id"], etf))
            mine.append(n)
        else:
            others.append(n)
    return mine[:14], others[:10]


def _prompt(sec: dict, items: list[dict], mine: list[dict], others: list[dict], day: str) -> str:
    lines = []
    for i, x in enumerate(items, 1):
        head = " · ".join([v for v in (x["kind"], x.get("publisher") if x["kind"] == "기사" else None, (x.get("published") or "")[5:]) if v])
        lines.append(f"{i}. [{head}] {x['title']}" + (f"\n   {x['note']}" if x.get("note") else ""))
    track = []
    for n in mine:
        logs = " / ".join(f"{g['day'][5:]} {g['stance']}·{g['trend']}(열기 {g['heat']}): {(g['today'] or '')[:90]}" for g in n.get("logs") or [])
        track.append(f"N{n['id']} 「{n['name']}」 — {(n['summary'] or '')[:160]}" + (f"\n   최근 기록: {logs}" if logs else ""))
    oth = "\n".join(f"N{n['id']} 「{n['name']}」 — {(n['summary'] or '')[:100]}" for n in others)
    hold = ", ".join(f"{h['name']}({h['symbol']})" for h in sec["holdings"])
    return (
        "당신은 주식시장의 '내러티브'를 날마다 추적하는 조수입니다. 내러티브 = 시장 참여자들이 어떤 섹터를 사고파는 이유로 되풀이해 말하는 이야기 "
        "(예: 'AI 설비투자가 이익으로 돌아오나', '금리 인하 기대와 성장주', '약가 인하 압박'). "
        "개별 회사의 단발 소식은 내러티브가 아닙니다 — 다만 그 소식이 섹터 전체의 이야기를 강화하거나 약화하면 근거로 쓰세요.\n"
        f"섹터: {sec['name']} ({sec['etf']} · {sec['gics']}) · 세부 업종: {', '.join(sec['subs']) or '—'} · 읽는 사람이 가진 종목: {hold}\n"
        f"오늘: {day}\n\n"
        + ("[이 섹터에서 지금까지 추적해 온 내러티브]\n" + "\n".join(track) + "\n\n" if track else "[이 섹터에서 추적해 온 내러티브는 아직 없습니다]\n\n")
        + ("[다른 섹터에서 추적 중인 내러티브 — 같은 이야기가 이 섹터에도 돌면 새로 만들지 말고 그 번호를 쓰세요]\n" + oth + "\n\n" if oth else "")
        + "[새로 들어온 자료]\n" + "\n".join(lines) + "\n\n"
        "할 일 — 새 자료에서 이 섹터에 지금 도는 내러티브를 찾아, 내러티브마다 아래를 적으세요.\n"
        "- id: 이미 추적 중인 이야기와 같으면 그 번호(N12 이면 12), 새 이야기면 0\n"
        "- name: 새 이야기일 때만 — 짧고 구체적인 한국어 이름(20자 안팎, 예: 'AI 설비투자 과잉 논쟁'). 기존 것이면 빈 문자열\n"
        "- summary: 이 이야기가 무엇인지 2~3문장. 낯선 개념은 먼저 한 줄로 풀고(예: '설비투자(capex) = 데이터센터·칩을 사는 데 쓰는 돈'), "
        "'무엇이 걸려 있나 → 낙관 쪽 논리 → 비관 쪽 논리' 순서로. 기존 것은 내용이 달라졌을 때만 고쳐 쓰고 아니면 빈 문자열\n"
        "- stance: '우호'(이 섹터 주가에 좋은 쪽으로 도는 이야기) | '비우호'(나쁜 쪽) | '혼조'(찬반이 맞섬)\n"
        "- trend: 지난 기록과 견줘 '강해짐' | '유지' | '약해짐' | '뒤집힘'(방향이 바뀜). 새 이야기면 '새로 등장'\n"
        "- heat: 1(가끔 언급) | 2(여러 매체가 다룸) | 3(시장의 중심 화제). 근거 자료가 하나뿐이면 1\n"
        "- today: 이번 자료에서 이 이야기가 어떻게 움직였는지 1~2문장 — 누가 무엇을 말했나, 무슨 일이 있었나\n"
        "- evidence: 근거가 된 자료 번호들(1~5개)\n"
        "- tickers: 이 이야기에 닿는, 읽는 사람이 가진 종목의 티커들\n"
        f"새 자료에 언급이 없는 내러티브는 내보내지 마세요. 많아야 {MAX_NARR}개, 중요한 것부터. 서로 같은 이야기를 둘로 나누지 마세요.\n"
        "자료에 없는 사실·숫자를 지어내지 말고, '사라·팔라·매수 추천' 같은 말은 쓰지 마세요. 유튜브 장표·애널리스트 견해는 '주장'으로 다루세요.\n\n"
        'JSON 으로만 답하세요: {"narratives": [{"id": 0, "name": "...", "summary": "...", "stance": "혼조", "trend": "새로 등장", "heat": 2, '
        '"today": "...", "evidence": [1, 4], "tickers": ["MSFT"]}]}'
    )


_ADVICE = re.compile(r"(매수|매도)\s*(추천|권유|하세요)|사세요|파세요")


def _name_key(s: str) -> str:
    return re.sub(r"[^0-9a-z가-힣]", "", (s or "").lower())


def update_sector(sec: dict, items: list[dict], day: str) -> dict:
    """한 섹터: LLM 에 묻고 내러티브·그날 기록을 적는다."""
    from app.modules.youtube import textllm
    if not items:
        return {"sector": sec["etf"], "items": 0, "written": 0}
    mine, others = _tracked(sec["etf"])
    try:
        body, use = textllm.text_llm(_prompt(sec, items, mine, others, day), max_tokens=5000, use_gemini=True, task="finance.narrative")
    except Exception as e:   # noqa: BLE001 — 모두 막힘 → 다음에 다시
        return {"sector": sec["etf"], "items": len(items), "written": 0, "error": f"{sec['name']}: LLM 못 씀 — {str(e)[:180]}"}
    model = (use or {}).get("model")
    known = {n["id"]: n for n in mine + others}
    by_name = {_name_key(n["name"]): n for n in mine + others}
    held = {h["symbol"] for h in sec["holdings"]}
    now, n_new, n_upd = _now(), 0, 0
    c = _conn()
    try:
        with c:
            for r in ((body.get("narratives") if isinstance(body, dict) else None) or [])[:MAX_NARR]:
                if not isinstance(r, dict):
                    continue
                stance = r.get("stance") if r.get("stance") in STANCES else None
                today = _clean(str(r.get("today") or ""), 500)
                if not stance or not today or _ADVICE.search(today):
                    continue
                try:
                    nid = int(re.sub(r"\D", "", str(r.get("id") or 0)) or 0)
                except ValueError:
                    nid = 0
                name = _clean(str(r.get("name") or ""), 60)
                summary = _clean(str(r.get("summary") or ""), 700)
                if _ADVICE.search(summary):
                    summary = ""
                old = known.get(nid) or (by_name.get(_name_key(name)) if name else None)
                srcs = []
                for e in r.get("evidence") or []:
                    try:
                        x = items[int(e) - 1]
                    except (TypeError, ValueError, IndexError):
                        continue
                    if int(e) >= 1 and x.get("url") and x["url"] not in [s["url"] for s in srcs]:
                        srcs.append({"title": x["title"][:160], "url": x["url"], "publisher": x.get("publisher"), "published": x.get("published"),
                                     "kind": x["kind"].split(" · ")[0]})
                if not srcs:
                    continue            # 근거 없는 이야기는 적지 않는다
                tks = [t for t in (str(t).upper() for t in (r.get("tickers") or [])) if t in held]
                try:
                    heat = max(1, min(3, int(r.get("heat") or 1)))
                except (TypeError, ValueError):
                    heat = 1
                if len(srcs) < 2:
                    heat = 1
                trend = r.get("trend") if r.get("trend") in TRENDS else "유지"
                if old:
                    nid = old["id"]
                    had = bool(c.execute("SELECT 1 FROM fin_narr_log WHERE narrative_id = ? AND sector = ?", (nid, sec["etf"])).fetchone())
                    if trend == "새로 등장" and had:
                        trend = "유지"
                    secs = sorted(set(_j(old["sectors"], [])) | {sec["etf"]})
                    alltk = sorted(set(_j(old["tickers"], [])) | set(tks))
                    c.execute("UPDATE fin_narratives SET summary = ?, sectors = ?, tickers = ?, last_day = ?, updated_at = ? WHERE id = ?",
                              (summary or old["summary"], json.dumps(secs), json.dumps(alltk), day, now, nid))
                    n_upd += 1
                else:
                    if not name or not summary:
                        continue        # 새 이야기는 이름·설명이 있어야
                    trend = "새로 등장"
                    cur = c.execute("INSERT INTO fin_narratives (name, summary, sectors, tickers, first_day, last_day, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?)",
                                    (name, summary, json.dumps([sec["etf"]]), json.dumps(sorted(tks)), day, day, now, now))
                    nid = cur.lastrowid
                    known[nid] = by_name[_name_key(name)] = {"id": nid, "name": name, "summary": summary, "sectors": json.dumps([sec["etf"]]), "tickers": json.dumps(sorted(tks))}
                    n_new += 1
                prev = c.execute("SELECT id, today, sources, heat, created_at FROM fin_narr_log WHERE narrative_id = ? AND sector = ? AND day = ?", (nid, sec["etf"], day)).fetchone()
                if prev:   # 같은 날 두 번째 살핌: 오늘 기록에 잇고 근거를 합친다
                    merged = _j(prev["sources"], [])
                    merged += [s for s in srcs if s["url"] not in {m["url"] for m in merged}]
                    text = prev["today"] or ""
                    if today[:40] not in text:
                        text = (text + " / " + today).strip(" /")[:900]
                    c.execute("UPDATE fin_narr_log SET stance = ?, trend = ?, heat = ?, today = ?, sources = ?, model = ?, updated_at = ? WHERE id = ?",
                              (stance, trend, max(heat, prev["heat"] or 1), text, json.dumps(merged[:8], ensure_ascii=False), model, now, prev["id"]))
                else:
                    c.execute("INSERT INTO fin_narr_log (narrative_id, sector, day, stance, trend, heat, today, sources, model, created_at, updated_at) "
                              "VALUES (?,?,?,?,?,?,?,?,?,?,?)", (nid, sec["etf"], day, stance, trend, heat, today, json.dumps(srcs[:5], ensure_ascii=False), model, now, now))
    finally:
        c.close()
    return {"sector": sec["etf"], "items": len(items), "written": n_new + n_upd, "new": n_new, "model": model}


# ---------------------------------------------------------------- 한 번 돌기

def _slot(now: datetime) -> str:
    for h in sorted(RUN_HOURS, reverse=True):
        if now.hour >= h:
            return f"{now:%Y-%m-%d} {h:02d}"
    y = now - timedelta(days=1)
    return f"{y:%Y-%m-%d} {max(RUN_HOURS):02d}"


def run() -> dict:
    if not _lock.acquire(blocking=False):
        raise FinanceError("내러티브 살피기가 이미 도는 중입니다")
    try:
        STATE.update(running=True, error=None)
        now = _kst()
        day = now.strftime("%Y-%m-%d")
        last = P._setting("narr_at") or {}
        since_dt = now - timedelta(days=FIRST_DAYS)
        try:   # 지난 살핌 2시간 전부터 (늦게 올라온 기사 여유)
            since_dt = max(since_dt, datetime.strptime(last.get("ok_at") or "", "%Y-%m-%d %H:%M:%S") - timedelta(hours=2))
        except ValueError:
            pass
        since = since_dt.strftime("%Y-%m-%d %H:%M")
        secs, unknown = my_sectors()
        done, errors = [], []
        for k, sec in enumerate(secs, 1):
            STATE["progress"] = f"{k}/{len(secs)} {sec['name']} 자료 모으는 중"
            try:   # 섹터 ETF 일봉 (이야기와 실제 주가를 나란히 보려고) — 못 받아도 그냥 넘어감
                P.ensure_ohlc(sec["etf"], 1)
            except Exception:   # noqa: BLE001
                pass
            items, errs = gather(sec, since)
            errors += errs
            STATE["progress"] = f"{k}/{len(secs)} {sec['name']} 내러티브 읽는 중 (자료 {len(items)}건)"
            res = update_sector(sec, items, day)
            if res.get("error"):
                errors.append(res["error"])
            done.append(res)
        c = _conn()
        try:
            with c:
                c.execute("DELETE FROM fin_narr_log WHERE day < date('now', ?)", (f"-{KEEP_DAYS} days",))
                c.execute("DELETE FROM fin_narratives WHERE id NOT IN (SELECT narrative_id FROM fin_narr_log)")
        finally:
            c.close()
        failed = sum(1 for d in done if d.get("error"))
        ok = bool(done) and failed < len(done)
        slot = _slot(now)
        res = {"at": _now(), "ok_at": _now() if ok or not done else last.get("ok_at"), "day": day, "since": since, "done": done,
               "unknown": unknown, "errors": errors[:30], "slot": slot, "failed": failed,
               "retries": (last.get("retries", 0) + 1) if last.get("slot") == slot else 0}
        P._set_setting("narr_at", res)
        return res
    except Exception as e:
        STATE["error"] = f"{type(e).__name__}: {e}"
        raise
    finally:
        STATE.update(running=False, progress=None)
        _lock.release()


def run_background() -> None:
    if STATE["running"]:
        raise FinanceError("내러티브 살피기가 이미 도는 중입니다")

    def go():
        try:
            run()
        except Exception:   # noqa: BLE001 — STATE 에 남음
            pass
    threading.Thread(target=go, name="fin-narrative", daemon=True).start()


def due() -> bool:
    if STATE["running"] or news.STATE["running"]:      # 호재·악재 정리와 같은 무료 LLM 을 쓰므로 겹치지 않게
        return False
    last = P._setting("narr_at") or {}
    now = _kst()
    if (last.get("slot") or "") < _slot(now):
        return True
    try:   # LLM 이 막혀 못 읽은 섹터가 있으면 1시간 뒤 다시 (한 살핌 때마다 4번까지)
        ago = (now - datetime.strptime(last.get("at", ""), "%Y-%m-%d %H:%M:%S")).total_seconds()
    except ValueError:
        return False
    return bool(last.get("failed")) and ago > RETRY_MIN * 60 and last.get("retries", 0) < RETRY_MAX


# ---------------------------------------------------------------- 읽기 (화면 · 아침 신문)

def _etf_moves(etf: str) -> Optional[dict]:
    """섹터 ETF 의 최근 5·20거래일 수익률과 S&P 500(SPY) 대비 — 이야기와 실제 주가를 나란히 보려고 (DB 에 있는 일봉만)."""
    since = (_kst() - timedelta(days=60)).strftime("%Y-%m-%d")
    a, b = P.ohlc_rows(etf, since), P.ohlc_rows("SPY", since)
    if len(a) < 6 or len(b) < 6:
        return None
    r = lambda rows, n: round((rows[-1][4] / rows[-1 - n][4] - 1) * 100, 2) if len(rows) > n and rows[-1 - n][4] else None
    out = {"date": a[-1][0], "d5": r(a, 5), "d20": r(a, 20), "spy5": r(b, 5), "spy20": r(b, 20)}
    return out


def overview(days: int = 30) -> dict:
    secs, unknown = my_sectors()
    today = _kst().strftime("%Y-%m-%d")
    since = (_kst() - timedelta(days=days)).strftime("%Y-%m-%d")
    quiet = (_kst() - timedelta(days=QUIET_DAYS)).strftime("%Y-%m-%d")
    strip_days = [(_kst() - timedelta(days=i)).strftime("%Y-%m-%d") for i in range(13, -1, -1)]
    out = []
    for sec in secs:
        narrs = []
        for n in _q("SELECT * FROM fin_narratives WHERE last_day >= ? ORDER BY last_day DESC, id DESC", (since,)):
            if sec["etf"] not in _j(n["sectors"], []):
                continue
            logs = _q("SELECT day, stance, trend, heat, today, sources, model, updated_at FROM fin_narr_log WHERE narrative_id = ? AND sector = ? AND day >= ? "
                      "ORDER BY day DESC", (n["id"], sec["etf"], since))
            if not logs:
                continue
            for g in logs:
                g["sources"] = _j(g["sources"], [])
            by_day = {g["day"]: g for g in logs}
            narrs.append({"id": n["id"], "name": n["name"], "summary": n["summary"], "first_day": n["first_day"], "last_day": logs[0]["day"],
                          "tickers": _j(n["tickers"], []), "other_sectors": [BY_ETF[e]["ko"] for e in _j(n["sectors"], []) if e != sec["etf"] and e in BY_ETF],
                          "cooled": logs[0]["day"] < quiet, "latest": logs[0], "history": logs,
                          "strip": [{"day": d, "stance": (by_day.get(d) or {}).get("stance"), "heat": (by_day.get(d) or {}).get("heat")} for d in strip_days]})
        narrs.sort(key=lambda x: (x["cooled"], -int(x["last_day"].replace("-", "")), -(x["latest"]["heat"] or 1)))
        out.append({**sec, "narratives": narrs, "etf_moves": _etf_moves(sec["etf"]), "queries": [q for _l, q in _queries(sec)]})
    return {"sectors": out, "unknown": unknown, "last": P._setting("narr_at"), "state": dict(STATE), "run_hours": list(RUN_HOURS),
            "note": NOTE, "today": today, "quiet_days": QUIET_DAYS, "life": persistence()}


def recent(since: str) -> list[dict]:
    """아침 신문용: since(한국 시각) 뒤에 적히거나 고쳐진 기록 — 섹터마다 내러티브·방향·흐름·오늘."""
    secs, _ = my_sectors()
    out = []
    for sec in secs:
        rows = _q("SELECT g.*, n.name, n.summary FROM fin_narr_log g JOIN fin_narratives n ON n.id = g.narrative_id "
                  "WHERE g.sector = ? AND g.updated_at >= ? ORDER BY g.heat DESC, g.updated_at DESC", (sec["etf"], since))
        for r in rows:
            r["sources"] = _j(r["sources"], [])
        if rows:
            out.append({"etf": sec["etf"], "name": sec["name"], "holdings": [h["symbol"] for h in sec["holdings"]], "etf_moves": _etf_moves(sec["etf"]),
                        "narratives": [{"id": r["narrative_id"], "name": r["name"], "summary": r["summary"], "day": r["day"], "stance": r["stance"], "trend": r["trend"],
                                        "heat": r["heat"], "today": r["today"], "sources": r["sources"][:3]} for r in rows]})
    return out


# ---------------------------------------------------------------- v47 내러티브 수명 (얼마나 이어지고 있나 · 사라졌다 다시 나왔나)
# 병철 2026-11-13 '시장의 핵심 내러티브가 얼마나 지속되고 있는지도 판단할 수 있게 … 사라졌다가 다시 발생한다면 그러한 내러티브도 제시'
# 낱말: 기록일 = 내러티브 살피기가 돈 날(fin_narr_log 에 한 줄이라도 있는 날). 내러티브가 '언급된 날' = 그 날 그 내러티브에 기록이 있는 날(섹터가 여럿이면 한 번으로 셈).
#   이어진 날 수(streak) = 마지막으로 언급된 날에서 거슬러, 기록일을 하루도 거르지 않고 이어진 날 수.
#   다시 등장 = 기록일 기준 RETURN_GAP 일 넘게 언급이 끊겼다가, 최근 RETURN_RECENT 기록일 안에 다시 언급된 것.
#   잠잠 = 마지막 기록일에는 언급이 없는 것(며칠째인지 함께). QUIET_DAYS(14일) 넘으면 '식음'.
RETURN_GAP = 2
RETURN_RECENT = 5
LIFE_STRIP = 30            # 화면 띠에 보여 주는 최근 기록일 수


def persistence(limit: int = 40) -> dict:
    """→ {days: [기록일…], items: [{id, name, summary, sectors, first_day, last_day, n_days, span_days, streak, status, gap, away, heat, stance, strip}]}
    status: 새로 등장 | 이어짐 | 다시 등장 | 잠잠 | 식음. strip = 최근 LIFE_STRIP 기록일마다 {day, heat, stance} 또는 None. 계산만 — LLM 을 쓰지 않는다."""
    all_days = [r["day"] for r in _q("SELECT DISTINCT day FROM fin_narr_log ORDER BY day")]
    if not all_days:
        return {"days": [], "items": []}
    idx = {d: i for i, d in enumerate(all_days)}
    latest = all_days[-1]
    by: dict = {}
    for r in _q("SELECT g.narrative_id, g.sector, g.day, g.stance, g.trend, g.heat, n.name, n.summary FROM fin_narr_log g JOIN fin_narratives n ON n.id = g.narrative_id ORDER BY g.day"):
        b = by.setdefault(r["narrative_id"], {"id": r["narrative_id"], "name": r["name"], "summary": r["summary"], "sectors": [], "log": {}})
        if r["sector"] not in b["sectors"]:
            b["sectors"].append(r["sector"])
        old = b["log"].get(r["day"])
        if old is None or (r["heat"] or 0) > old["heat"]:      # 섹터가 여럿이면 그날 가장 뜨거운 기록으로
            b["log"][r["day"]] = {"day": r["day"], "heat": int(r["heat"] or 1), "stance": r["stance"], "trend": r["trend"]}
    strip_days = all_days[-LIFE_STRIP:]
    items = []
    for b in by.values():
        days = sorted(b["log"])
        first, last = days[0], days[-1]
        runs, cur = [], [days[0]]                              # 기록일을 거르지 않고 이어진 구간들
        for d in days[1:]:
            if idx[d] - idx[cur[-1]] == 1:
                cur.append(d)
            else:
                runs.append(cur); cur = [d]
        runs.append(cur)
        streak = len(runs[-1])
        away = len(all_days) - 1 - idx[last]                   # 마지막 언급 뒤 지나간 기록일 수
        gap = (idx[runs[-1][0]] - idx[runs[-2][-1]] - 1) if len(runs) > 1 else 0   # 지난 구간과 이번 구간 사이에 비어 있던 기록일 수
        cal_away = (datetime.strptime(latest, "%Y-%m-%d") - datetime.strptime(last, "%Y-%m-%d")).days
        if away == 0:
            if gap >= RETURN_GAP and len(all_days) - idx[runs[-1][0]] <= RETURN_RECENT:
                status = "다시 등장"
            elif len(days) == 1 and len(all_days) > 1:
                status = "새로 등장"
            else:
                status = "이어짐"
        else:
            status = "식음" if cal_away >= QUIET_DAYS else "잠잠"
        lastlog = b["log"][last]
        flips = sum(1 for a, c in zip(days, days[1:]) if b["log"][a]["stance"] != b["log"][c]["stance"])
        items.append({"id": b["id"], "name": b["name"], "summary": b["summary"], "sectors": b["sectors"], "first_day": first, "last_day": last, "n_days": len(days),
                      "span_days": (datetime.strptime(last, "%Y-%m-%d") - datetime.strptime(first, "%Y-%m-%d")).days + 1,
                      "span_logs": idx[last] - idx[first] + 1, "streak": streak, "status": status, "gap": gap, "away": away, "runs": len(runs), "flips": flips,
                      "back_from": runs[-2][-1] if len(runs) > 1 else None, "back_on": runs[-1][0] if len(runs) > 1 else None,
                      "heat": lastlog["heat"], "stance": lastlog["stance"], "trend": lastlog["trend"],
                      "strip": [b["log"].get(d) for d in strip_days]})
    order = {"다시 등장": 0, "이어짐": 1, "새로 등장": 2, "잠잠": 3, "식음": 4}
    items.sort(key=lambda x: (order[x["status"]], -x["streak"] if x["status"] in ("이어짐", "다시 등장") else x["away"], -x["heat"], -x["n_days"]))
    return {"days": strip_days, "all_days": len(all_days), "since": all_days[0], "latest": latest, "items": items[:limit],
            "sector_names": {v["etf"]: v["ko"] for v in SECTORS.values()}}


def life_line(x: dict) -> str:
    """한 내러티브의 수명을 한 구절로 (신문 재료·화면 공통)."""
    if x["status"] == "다시 등장":
        return f"다시 등장 — {x['back_from'][5:].replace('-', '/')} 뒤 기록일 {x['gap']}일 끊겼다가 {x['back_on'][5:].replace('-', '/')} 부터 {x['streak']}일째 (처음 {x['first_day'][5:].replace('-', '/')})"
    if x["status"] == "새로 등장":
        return f"새로 등장 ({x['first_day'][5:].replace('-', '/')})"
    if x["status"] == "이어짐":
        return (f"{x['streak']}일째 이어짐 (처음 {x['first_day'][5:].replace('-', '/')}" + (f", 그 사이 {x['runs'] - 1}번 끊김" if x["runs"] > 1 else "")
                + (f", 방향이 {x['flips']}번 바뀜" if x["flips"] else "") + ")")
    return f"{x['status']} — {x['last_day'][5:].replace('-', '/')} 뒤 기록일 {x['away']}일째 언급 없음 (그 전 {x['n_days']}일 언급)"
