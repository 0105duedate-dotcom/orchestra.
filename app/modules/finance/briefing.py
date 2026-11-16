"""아침 사전 정리 (v45, 병철 요청 2026-11-11 '오전 9시 혹은 그 이후에 작업하는 이유는, 그 시간 이전에 한국에서 유튜브나 다른 매체에서
미국시장 정리, 전문가들을 초빙해서 의견을 듣는 방송을 하고, 야간 동안 미국 전문가들의 코멘트를 확인하기 위함 — 조간 신문을 만들기 이전에
유튜브 정리본·각종 매체 정리본을 미리 다른 LLM 들이 처리하도록').

무엇을: 아침 신문(paper.py, 9시)이 쓰기 전에, 밤사이·아침에 나온 것을 갈래마다 '다른 무료 LLM'이 먼저 정리해 둔다. 신문은 이 정리본을 재료로 받는다.
  us_wrap    밤사이 미국 시장 — 뉴욕 증시 마감 기사(영어·한국어, Google 뉴스 RSS 제목·요약) + 종가판 숫자 → 무슨 일이 있었고 시장이 꼽는 이유. 먼저 쓸 통로 gemma
  experts    미국 전문가 코멘트 — 전략가·애널리스트·연준 인사 발언 기사 → 누가(이름·기관) 무엇을 말했나, 낙관/신중/비관. 먼저 쓸 통로 mistral
  kr_morning 한국 아침 방송·매체 — 어제 오후부터 정리된 금융 유튜브 요약(yt_notes: 한국 아침 방송·미국 시장 정리 영상) + 한국 아침 시황 기사
             → 방송들이 함께 짚은 것, 출연자·매체별 의견, 엇갈리는 곳, 오늘 한국장에서 볼 것. 먼저 쓸 통로 openrouter
  (통로가 막히면 textllm 의 나머지 순서로 넘어간다 — 누가 썼는지는 model 칸에.)
언제: us_wrap·experts 는 8:15, kr_morning 은 8:40 뒤(한국 시각). 호재·악재 정리·내러티브가 도는 동안은 기다린다(같은 무료 LLM).
  kr_morning 은 오늘 새벽 뒤 들어온 금융 영상이 아직 요약 중이면 9:10 까지 기다렸다가 쓴다. 못 쓴 갈래는 10분 뒤 다시(4번까지).
  신문(paper.due)은 이 정리가 끝나기를 기다린다(45분까지). 유튜브 쪽은 channels.due 가 5~9시에 금융 채널을 20분마다 본다.
규칙: 기사 제목·요약과 영상 요약에 있는 것만. 발언은 '누가 말했는지'가 자료 제목·요약에 드러난 것만(검사해서 아니면 버림). 사라·팔라 없음. 원문을 옮기지 않음.
표 fin_briefing(day × kind: body JSON · sources JSON · model). 400일.
"""
from __future__ import annotations

import json
import re
import threading
from datetime import datetime, timedelta
from typing import Optional

from app.core.db import get_conn
from app.modules.finance import narrative, news
from app.modules.finance.collect import FinanceError

KINDS = {   # v46: experts(제목에서 뽑은 요지) → quotes(본문·자막에서 그대로 가져온 말) · events(밤사이 사건 전부) 추가. 시작을 7:45 로 당김(LLM 을 여러 번 부름)
    "us_wrap": {"label": "밤사이 미국 시장", "prefer": "gemma", "at": (7, 45)},
    "events": {"label": "밤사이 사건", "prefer": "mistral", "at": (7, 30)},
    "quotes": {"label": "발언 그대로", "prefer": "gemma", "at": (7, 35)},   # v46.2: 문서를 두 배로 읽어 30분 일찍
    "kr_morning": {"label": "한국 아침 방송 · 매체", "prefer": "openrouter", "at": (8, 40)},
}
# ---- v46 밤사이 사건: 묶음마다 다른 LLM 이 자료(기사 제목·요약)에서 '주식 시장에 영향을 줄 만한 사건'을 빠짐없이 뽑는다
EVENT_GROUPS = [
    {"key": "macro", "label": "경제지표 · 연준 · 금리 · 환율 · 원자재", "prefer": "gemma",
     "q": [("en", "CPI OR PPI OR \"jobs report\" OR \"jobless claims\" OR \"retail sales\" OR GDP"), ("en", "Federal Reserve OR Fed officials rates"),
           ("en", "Treasury yields bond market"), ("en", "oil prices OR OPEC"), ("en", "dollar OR yen OR yuan currency markets"),
           ("ko", "미국 경제지표 발표"), ("ko", "연준 금리"), ("ko", "국제유가 OR 달러 환율")]},
    {"key": "policy", "label": "정책 · 정치 · 지정학 · 규제", "prefer": "mistral",
     "q": [("en", "White House OR Congress markets stocks"), ("en", "tariffs OR \"trade deal\" OR \"export controls\""), ("en", "antitrust OR regulation OR lawsuit big tech"),
           ("en", "sanctions OR war OR geopolitical markets"), ("en", "government shutdown OR budget OR tax bill"), ("ko", "미국 관세 OR 무역 협상"), ("ko", "백악관 OR 의회 증시 영향")]},
    {"key": "corp", "label": "기업 실적 · 가이던스 · 인수합병 · 제품 · 시간외 급등락", "prefer": "openrouter",
     "q": [("en", "earnings \"after the bell\" OR \"after hours\""), ("en", "shares surge OR jump OR plunge OR tumble after"), ("en", "raises guidance OR cuts guidance OR outlook"),
           ("en", "acquisition OR merger OR buyout announced"), ("en", "upgrade OR downgrade analyst stock"), ("en", "AI chips OR data center deal announced"),
           ("ko", "실적 발표 시간외 주가"), ("ko", "미국 주식 급등 OR 급락")]},
]
EVENT_CATS = ("경제지표", "연준·금리", "환율·원자재", "정책·정치", "지정학", "규제·소송", "실적·가이던스", "인수합병·계약", "제품·기술", "수급·시장", "기타")
EVENT_PER_GROUP = 14
# ---- v46 발언 그대로: 기사 본문과 인터뷰 영상 자막에서 '그 사람이 한 말'을 원문 그대로
ARTICLE_FEEDS = [("CNBC", "https://www.cnbc.com/id/100003114/device/rss/rss.html"), ("CNBC Markets", "https://www.cnbc.com/id/15839069/device/rss/rss.html"),
                 ("CNBC Economy", "https://www.cnbc.com/id/20910258/device/rss/rss.html"), ("CNBC Finance", "https://www.cnbc.com/id/10000664/device/rss/rss.html"),
                 ("Yahoo Finance", "https://finance.yahoo.com/news/rssindex"), ("MarketWatch", "https://feeds.content.dowjones.io/public/rss/mw_topstories"),
                 ("연준 연설", "https://www.federalreserve.gov/feeds/speeches.xml")]
QUOTE_CHANNELS = [{"name": "CNBC Television", "id": "UCrp_UI8XtuYfpiqluWLD7Lw"}, {"name": "Bloomberg Television", "id": "UCIALMKvObZNtJ6AmdCLP7Lg"},
                  {"name": "Yahoo Finance", "id": "UCEAZeUIeJs0IjQiqTCdVSIg"}]   # config finance.json "quote_channels": [{"name", "id"}] 로 바꿀 수 있음
QUOTE_HINT = re.compile(r"\b(says?|said|warns?|sees?|expects?|calls?|predicts?|thinks?|believes?|tells?|argues?|strategist|analyst|economist|investor|CEO|CIO|"
                        r"Fed|Powell|Dimon|Buffett|interview|outlook|forecast|on why|on the)\b|[\"“‘:]", re.I)
MARKET_HINT = re.compile(r"\b(stocks?|shares|markets?|S&P|Nasdaq|Dow|Wall Street|rally|sell-?off|bubble|rates?|inflation|Fed|econom\w*|earnings|recession|bonds?|yields?|"
                         r"tariffs?|invest\w*|Nvidia|chips?|Treasury|CPI|jobs|GDP|oil|dollar)\b|\bAI\b", re.I)
SKIP_HINT = re.compile(r"credit-?card|retire|mortgage|Social Security|my (husband|wife|mother|father|son|daughter)|\bI (paid|am|have|was)\b|I’m|newsletter|how to|best .* to buy|"
                       r"horoscope|recipe|travel|flying", re.I)   # 생활·개인 재무 상담 글은 뺌
QUOTE_ARTICLES = 24            # v46.2: 12 → 24 (본문 전체에서 따옴표 안의 말을 프로그램이 모두 찾고, LLM 은 누가·무슨 뜻인지만)
QUOTE_FETCH_CHARS = 14000      # 기사 본문을 이만큼 읽어 따옴표 안의 말을 찾는다
QUOTE_CANDS = 12               # 기사 하나에서 LLM 에 묻는 후보 수 (v47: QUOTE_BATCH 개씩 나눠 물음 — 후보마다 앞뒤 글을 더 길게 주느라)
QUOTE_BATCH = 6
QUOTE_CTX = 260                # 후보 앞뒤로 보여 주는 글자 수 (누가·어떤 얘기 끝에 말했는지 알 수 있게 — v47: 170 → 260)
QUOTE_LEAD = 500               # v47: 기사 첫머리도 함께 줌 (무슨 일을 다루는 기사인지 알아야 말의 맥락을 쓸 수 있음)
TONES = ("호재", "악재", "혼조")   # v47: 그 말이 주식 시장에 좋은 얘기인가 나쁜 얘기인가 (말한 사람의 낙관·비관과는 다름) — 화면이 종류별로 모음
GENERIC_WHO = re.compile(r"^(the\s+)?(chairman|chairwoman|chair|ceo|cfo|coo|president|analysts?|strategists?|economists?|officials?|spokes\w+|executives?|"
                         r"company|he|she|they|we|i|source|sources|traders?|investors?)$", re.I)   # 이름이 아닌 호칭뿐인 발언은 싣지 않음
PRIORITY_WAIT_UNTIL = (10, 15) # v47: 맨 앞 우선 채널(위폴)의 아침 생방송 요약을 이 시각까지 기다렸다가 '한국 아침 방송'을 쓴다
LATE_UNTIL = 15                # 그 뒤에 들어오면 이 시각 전까지는 '한국 아침 방송'을 다시 쓰고 신문에 추가판으로 더한다
QUOTE_VIDEOS = 6
QUOTE_DOC_CHARS = 4200         # 문서 하나 = LLM 한 번. 프롬프트가 5,800자 안쪽이어야 groq 도 받을 수 있다(textllm.YT_MAX_CHARS) — 통로가 많을수록 덜 막힘
CHUNK_CHARS = 4000             # 사건: 자료 목록을 이 글자 수씩 잘라 묻는다 (같은 이유)
BUDGET_MIN = {"events": 14, "quotes": 30}   # 갈래마다 다시 묻기를 허락하는 시간(분) — 넘으면 한 번씩만 묻고 넘어감
RETRY_WAIT_S = 40
QUOTE_PER_DOC = 4              # 자막·연설문(따옴표가 없는 글)에서 LLM 이 고르는 수
QUOTE_MAX_CHARS = 300          # 한 대목 300자까지 (원문을 통째로 옮기지 않는다)
ROTATE = ["groq", "gemma", "mistral", "openrouter", "gemini"]   # 문서 묶음마다 먼저 쓸 통로를 돌려 가며
QUERIES = {
    "us_wrap": [("en", '"stock market today"'), ("en", '"Wall Street" stocks close'), ("en", "S&P 500 Nasdaq Dow closes"),
                ("ko", "뉴욕증시 마감"), ("ko", "뉴욕증시")],
    "experts": [("en", "strategist says stocks"), ("en", '"Wall Street" analyst outlook market'), ("en", "Fed official says rates"),
                ("en", "economist warns OR expects market"), ("en", "chief investment officer says"), ("ko", "월가 전략가"), ("ko", "월가 전망 연준 발언")],
    "kr_morning": [("ko", "미국 증시 마감 시황"), ("ko", "오늘 증시 전망 코스피"), ("ko", "개장 전 체크 증시"), ("ko", "증권가 오늘 전망")],
}
PER_FEED = 12
MAX_ITEMS = 40
BREAK_MAX_DAYS = 7         # v48: 휴장 뒤 첫 거래일에 거슬러 보는 최대 날 수
VIDEO_WAIT_UNTIL = (9, 10)
RETRY_MIN = 10
TRIES = 4
KEEP_DAYS = 400
STANCES = ("낙관", "신중", "비관", "중립")

SCHEMA = """
CREATE TABLE IF NOT EXISTS fin_briefing (
    day        TEXT NOT NULL,              -- 한국 날짜 (그날 아침)
    kind       TEXT NOT NULL,              -- us_wrap · experts · kr_morning
    body       TEXT,                       -- 정리본 (JSON) — 못 썼으면 NULL
    sources    TEXT,                       -- 읽은 자료 (JSON [{n, title, url, publisher, published, kind}])
    model      TEXT,
    error      TEXT,
    tries      INTEGER NOT NULL DEFAULT 0,
    made_at    TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (day, kind)
);
"""

_lock = threading.Lock()
STATE = {"running": False, "progress": None, "error": None}
_kst, _now, _clean, _j = news._kst, news._now, news._clean, narrative._j
_ADVICE = re.compile(r"(매수|매도)\s*(추천|권유|하세요|하라)|사세요|파세요|비중을?\s*(늘리|줄이)(세요|라)")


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


def _txt(v, n: int) -> str:
    s = re.sub(r"[ \t]+", " ", str(v or "")).strip()[:n]
    return "" if _ADVICE.search(s) else s


# ---------------------------------------------------------------- 자료 모으기

def _feeds(kind: str, since: str) -> tuple[list[dict], list[str]]:
    """Google 뉴스 RSS — since(한국 시각 'YYYY-MM-DD HH:MM') 뒤에 나온 것만, 같은 제목은 하나로."""
    got, seen, errors = [], set(), []
    days = _span_days(since)
    for lang, q in QUERIES[kind]:
        try:
            rows = news._rss(news._google(f"{q} when:{days}d", lang), f"google_{lang}")[:PER_FEED * (2 if days > 1 else 1)]
        except Exception as e:   # noqa: BLE001 — 한 검색이 막혀도 나머지로
            errors.append(f"{q}: {str(e)[:80]}")
            continue
        for x in rows:
            k = news._title_key(x["title"])
            if len(k) < 10 or k in seen or (x.get("published") and x["published"] < since):
                continue
            seen.add(k)
            got.append({"title": x["title"], "snippet": _clean(x.get("snippet") or "", 200), "url": x["url"], "publisher": x.get("publisher"),
                        "published": x.get("published"), "kind": "기사", "lang": lang})
    got.sort(key=lambda x: x.get("published") or "", reverse=True)
    return got[:MAX_ITEMS * (2 if days > 1 else 1)], errors


def _videos(since: str) -> list[dict]:
    """since 뒤에 정리가 끝난 금융 유튜브 요약 (한국 아침 방송·미국 시장 정리 영상)."""
    if not _q("SELECT name FROM sqlite_master WHERE name = 'yt_notes'"):
        return []
    out = []
    try:   # v47: 우선 채널(위폴 → 김단테 → 모건스탠리) 영상은 맨 앞에, 더 자세히(방송 순서까지) 준다
        from app.modules.youtube import store as YS
        pm, names = YS.prio_map(), [p["name"] for p in YS.priority()]
    except Exception:   # noqa: BLE001
        pm, names = {}, []
    for r in _q("SELECT id, title, title_ko, channel, channel_ref, one_line, summary, data, url, done_at FROM yt_notes WHERE state = '완료' AND done_at > ? "
                "AND (area = '금융' OR channel_ref IN (%s)) ORDER BY done_at DESC LIMIT 14" % (",".join(str(int(k)) for k in pm) or "-1"), (since,)):
        d = _j(r["data"], {})
        rank = pm.get(r["channel_ref"], 99)
        pri = rank < 99
        claims = [f"{c.get('claim')} ({c.get('kind') or '주장'})" for c in (d.get("claims") or [])[:10 if pri else 6] if isinstance(c, dict) and c.get("claim")]
        secs = [f"{s.get('t') or ''} {s.get('heading') or ''}: {_clean(str(s.get('detail') or ''), 170)}" for s in (d.get("sections") or [])[:14]
                if isinstance(s, dict) and s.get("heading")] if pri else []
        out.append({"title": r["title_ko"] or r["title"], "url": r["url"], "publisher": r["channel"], "published": (r["done_at"] or "")[:16], "kind": "영상",
                    "snippet": _clean(r["one_line"] or "", 240), "summary": _clean(r["summary"] or "", 1400 if pri else 700), "claims": claims,
                    "speaker": _clean(str(d.get("speaker") or ""), 120), "rank": rank, "prio": names[rank] if pri and rank < len(names) else None,
                    "sections": secs, "note_id": r["id"]})
    out.sort(key=lambda x: x["rank"])   # 안정 정렬 — 같은 순위 안에서는 새 영상부터
    out = out[:9]
    _with_lenses(out, budget_s=300, max_n=3)
    return out


def _with_lenses(vids: list[dict], budget_s: float, max_n: int) -> None:
    """v51.1 (병철 '아침 신문에 유튜브 관련 자료를 추가할 때 원활하도록'): 쓰기 직전에 앞쪽 영상의 금융 렌즈가 아직이면 그 자리에서 돌리고
    (Jev 배차 — 가장 중요한 일이라 품질 우선), 렌즈의 논리·사슬·반대·확인할 것을 자료에 붙인다."""
    try:
        from app.modules.youtube import lenses as YL
        STATE["progress"] = "유튜브 렌즈 마무리 중 (신문 자료)"
        YL.run_now([v["note_id"] for v in vids[:max_n + 2] if v.get("note_id")], "금융", budget_s=budget_s, max_n=max_n)
        for v in vids:
            if v.get("note_id"):
                v["lens"] = YL.fin_brief(v["note_id"])
    except Exception:   # noqa: BLE001 — 렌즈가 없어도 영상 요약으로 씀
        pass


def prio_waiting() -> Optional[str]:
    """맨 앞 우선 채널(위폴)의 아침 생방송 요약을 아직 기다리는 중이면 그 까닭 (v47)."""
    try:
        from app.modules.youtube import store as YS
        mp = YS.morning_pending()
        return mp["why"] if mp["waiting"] else None
    except Exception:   # noqa: BLE001
        return None


def _top_done() -> Optional[str]:
    """맨 앞 우선 채널의 오늘 아침 방송 요약이 끝난 시각 (없으면 None)."""
    try:
        from app.modules.youtube import store as YS
        mp = YS.morning_pending()
        return mp["done_at"] if mp["done"] else None
    except Exception:   # noqa: BLE001
        return None


def pending_videos() -> int:
    """오늘 새벽 4시 뒤 들어왔는데 아직 요약이 안 끝난 금융 영상 수 (kr_morning·신문이 조금 기다리려고)."""
    if not _q("SELECT name FROM sqlite_master WHERE name = 'yt_notes'"):
        return 0
    t = _kst().replace(hour=4, minute=0, second=0, microsecond=0).strftime("%Y-%m-%d %H:%M:%S")
    return _q("SELECT COUNT(*) n FROM yt_notes WHERE area = '금융' AND state IN ('대기', '도는 중') AND created_at >= ?", (t,))[0]["n"]


def _numbers() -> str:
    """종가판 숫자 (LLM 이 지수 숫자를 지어내지 않게 사실로 준다)."""
    try:
        from app.modules.finance import closes
        b = closes.board()
    except Exception:   # noqa: BLE001
        return ""
    L = [f"- {i['name']} {i['close']:,.2f} ({i['change_pct']:+.2f}%, {i['date']} 종가)" for i in b["indices"] if i.get("change_pct") is not None]
    for m in b["markets"]:
        ch = f"{m['change']:+.3f}%p" if m["rate"] and m.get("change") is not None else (f"{m['change_pct']:+.2f}%" if m.get("change_pct") is not None else "")
        L.append(f"- {m['name']} {m['close']:,.2f}{'%' if m['unit'] == '%' else ''} ({ch}, {m['date']} 종가)")
    return "\n".join(L)


def _listing(items: list[dict]) -> str:
    L = []
    for i, x in enumerate(items, 1):
        if x["kind"] == "영상":
            L.append(f"{i}. [{'★' + str(x['rank'] + 1) + '순위 우선 채널 ' + x['prio'] + ' · ' if x.get('prio') else ''}영상 · {x.get('publisher') or ''} · {x.get('published') or ''}] "
                     f"{x['title']} — {x.get('summary') or x.get('snippet') or ''}"
                     + (f" / 출연·진행: {x['speaker']}" if x.get("speaker") else "") + (" / 주장: " + " | ".join(x["claims"]) if x.get("claims") else "")
                     + (" / 방송 순서: " + " ▸ ".join(x["sections"]) if x.get("sections") else "")
                     + (f" / [금융 렌즈] 핵심 논리: {x['lens']['thesis']} · 사슬: {x['lens']['chain']} · 반대 논리: {x['lens']['counter']} · 확인할 것: {x['lens']['checkpoints']}"
                        if x.get("lens") else ""))
        else:
            L.append(f"{i}. [{x.get('publisher') or '기사'} · {x.get('published') or ''}] {x['title']}" + (f" — {x['snippet']}" if x.get("snippet") else ""))
    return "\n".join(L)


COMMON = ("규칙: 아래 '자료'의 제목·요약에 있는 것만 쓰세요. 없는 사실·숫자·발언을 지어내지 마세요. 원문 문장을 그대로 옮기지 말고 쉬운 한국어로 풀어 쓰세요. "
          "낯선 말은 처음 나올 때 괄호로 짧게 풉니다. '사라·팔라' 같은 말은 쓰지 않습니다. n 은 근거가 된 자료 번호입니다.\n")


def _break_note() -> str:
    """휴장 뒤 첫 거래일이면 LLM 에 '휴장일 동안의 것도 빠짐없이'라고 알리는 한 줄 (아니면 빈 글)."""
    try:
        from app.modules.finance import closes
        days = closes.closed_days_before()
        if days:
            return (f"※ 오늘은 휴장일({days[0][5:]}~{days[-1][5:]}) 뒤 첫 거래일입니다. 자료에는 지난 신문 뒤 휴장일 동안 나온 것이 모두 들어 있으니, "
                    "어젯밤 것만이 아니라 휴장일 동안의 일도 빠짐없이 다루고 언제 있었던 일인지 날짜를 밝히세요.\n")
    except Exception:   # noqa: BLE001
        pass
    return ""


def _prompt(kind: str, items: list[dict], day: str) -> str:
    head = f"오늘은 {day} (한국 시각 아침)입니다. 당신은 아침 신문 편집부의 자료 정리 담당입니다.\n" + COMMON + _break_note()
    nums = _numbers()
    if kind == "us_wrap":
        return (head + "할 일: 밤사이 미국 증시가 어떻게 끝났고, 기사들이 그 이유로 무엇을 꼽는지 정리합니다. 지수 숫자는 '종가판'의 값만 씁니다.\n"
                "- headline: 한 줄 (30자 안팎)\n- summary: 4~6문장 — 지수가 어떻게 끝났나 → 기사들이 꼽는 이유(여러 개면 비중 순) → 눈에 띈 업종·종목 → 기사끼리 해석이 갈리는 곳\n"
                "- drivers: 시장을 움직였다고 기사들이 꼽은 것 2~5개 [{what: 무엇, why: 왜 주가에 영향인지 쉬운 한 문장, n: [자료 번호]}]\n"
                "- movers: 기사에 이름이 나온 눈에 띈 종목·업종 0~6개 [{name, move: 기사에 적힌 움직임(없으면 빈 문자열), why, n: [번호]}]\n\n"
                f"===== 종가판 =====\n{nums}\n===== 자료 =====\n{_listing(items)}\n===== 끝 =====\n\n"
                'JSON 으로만: {"headline": "", "summary": "", "drivers": [{"what": "", "why": "", "n": [1]}], "movers": [{"name": "", "move": "", "why": "", "n": [1]}]}')
    if kind == "experts":
        return (head + "할 일: 밤사이 미국의 전문가(증권사 전략가·애널리스트·이코노미스트·운용사·연준 인사)가 무슨 말을 했는지 모읍니다.\n"
                "- voices: 3~10개 [{who: 사람 이름(없으면 빈 문자열), org: 소속 기관, said: 그 사람이 말한 요지를 쉬운 한국어 한두 문장으로, "
                "stance: 낙관|신중|비관|중립 (주식시장·경기를 보는 방향), topic: 무엇에 대한 말인지 짧게, n: 자료 번호 하나}]\n"
                "  ※ 미국 주식시장·경기·물가·금리·업종 전망에 대한 발언만 넣으세요. 한 회사의 인사·경영 소식, 미국 밖 나라의 지역 소식, 광고성 글, 시장 전체와 상관없는 말은 넣지 않습니다.\n"
                "  ※ 제목·요약에 사람 이름이나 기관 이름이 드러난 발언만 넣으세요. 누가 말했는지 모르는 '전문가들은…' 식의 글은 넣지 않습니다. who·org 는 자료에 적힌 표기 그대로.\n"
                "- summary: 3~4문장 — 전문가들 의견이 어디로 모이고 어디서 갈리는지\n\n"
                f"===== 자료 =====\n{_listing(items)}\n===== 끝 =====\n\n"
                'JSON 으로만: {"voices": [{"who": "", "org": "", "said": "", "stance": "신중", "topic": "", "n": 1}], "summary": ""}')
    return (head + "할 일: 오늘 아침까지 한국의 방송·유튜브·신문이 미국 시장과 오늘 장을 어떻게 정리했는지 모읍니다. 영상 요약은 그 채널·출연자의 주장입니다.\n"
            "- headline: 한 줄 (30자 안팎)\n- summary: 4~6문장 — 방송·매체들이 함께 짚은 것 → 출연자·매체마다 다른 해석 → 그래서 오늘 무엇을 보라고 하는지\n"
            "- channels: 자료에 ★ 가 붙은 '우선 채널' 영상마다 하나씩, ★ 순위 순서대로 [{who: 채널 이름(출연자가 자료에 있으면 '채널 — 출연자'), title: 그 방송이 오늘 다룬 주제 한 줄, "
            "said: 6~9문장 — 그 방송을 안 본 사람이 흐름을 따라올 수 있게 '방송 순서'대로 이어서: 무슨 일을 짚었나 → 그 까닭을 무엇으로 봤나(근거 숫자·자료) → 출연자의 주장 → 그래서 무엇을 보라고 했나. "
            "숫자·종목·사람 이름은 자료에 적힌 대로, takeaways: 그 방송이 남긴 핵심 2~4개(각 한 문장), n: 자료 번호 하나}]. ★ 영상이 없으면 빈 목록\n"
            "- points: 3~8개 [{who: 채널·방송·매체 이름(출연자 이름이 자료에 있으면 '채널 — 출연자'), what: 그들이 말한 요지 한두 문장, n: 자료 번호 하나}] — ★ 영상은 channels 에 썼으니 여기에는 나머지 방송·매체를\n"
            "- kr_watch: 오늘 한국 시장에서 볼 것 0~4개 (각 한 문장, 자료에 있는 것만)\n- split: 서로 엇갈리는 견해가 있으면 한두 문장, 없으면 빈 문자열\n\n"
            f"===== 종가판 =====\n{nums}\n===== 자료 =====\n{_listing(items)}\n===== 끝 =====\n\n"
            'JSON 으로만: {"headline": "", "summary": "", "channels": [{"who": "", "title": "", "said": "", "takeaways": [""], "n": 1}], '
            '"points": [{"who": "", "what": "", "n": 1}], "kr_watch": [""], "split": ""}')


def _named(name: str, src: dict) -> bool:
    """이름(사람·기관)이 그 자료에 정말 나오나 — 지어낸 발언을 걸러 낸다. 이름의 낱말 가운데 하나라도 자료 글에 있으면 통과."""
    hay = " ".join(str(src.get(k) or "") for k in ("title", "snippet", "summary", "publisher", "speaker")).lower()
    for w in re.findall(r"[a-z]{3,}|[가-힣]{2,}", (name or "").lower()):
        if w in hay:
            return True
    return False


def _ns(v, n_items: int) -> list[int]:
    vs = v if isinstance(v, list) else [v]
    return [i for i in (int(x) for x in vs if isinstance(x, (int, float)) or (isinstance(x, str) and x.isdigit())) if 1 <= i <= n_items][:4]


def _shape(kind: str, body: dict, items: list[dict]) -> Optional[dict]:
    n = len(items)
    if kind == "us_wrap":
        out = {"headline": _txt(body.get("headline"), 80), "summary": _txt(body.get("summary"), 1500), "drivers": [], "movers": []}
        for d in body.get("drivers") or []:
            if isinstance(d, dict) and _txt(d.get("what"), 120) and _ns(d.get("n"), n):
                out["drivers"].append({"what": _txt(d["what"], 120), "why": _txt(d.get("why"), 300), "n": _ns(d.get("n"), n)})
        for m in body.get("movers") or []:
            if isinstance(m, dict) and _txt(m.get("name"), 60) and _ns(m.get("n"), n):
                out["movers"].append({"name": _txt(m["name"], 60), "move": _txt(m.get("move"), 60), "why": _txt(m.get("why"), 240), "n": _ns(m.get("n"), n)})
        return out if out["summary"] else None
    if kind == "experts":
        out = {"voices": [], "summary": _txt(body.get("summary"), 900), "dropped": 0}
        for v in body.get("voices") or []:
            ns = _ns((v or {}).get("n"), n) if isinstance(v, dict) else []
            who, org, said = (_txt(v.get("who"), 60), _txt(v.get("org"), 80), _txt(v.get("said"), 400)) if isinstance(v, dict) else ("", "", "")
            if not ns or not said or not (who or org) or not _named(f"{who} {org}", items[ns[0] - 1]):
                out["dropped"] += 1
                continue
            st = str(v.get("stance") or "").strip()
            out["voices"].append({"who": who, "org": org, "said": said, "stance": st if st in STANCES else "중립", "topic": _txt(v.get("topic"), 60), "n": ns[0]})
        return out if out["voices"] or out["summary"] else None
    out = {"headline": _txt(body.get("headline"), 80), "summary": _txt(body.get("summary"), 1500), "points": [], "channels": [],
           "kr_watch": [w for w in (_txt(w, 240) for w in (body.get("kr_watch") or [])[:4]) if w], "split": _txt(body.get("split"), 400)}
    for ch in body.get("channels") or []:   # v47: 우선 채널 영상 — 자료에 ★ 로 준 것만
        ns = _ns((ch or {}).get("n"), n) if isinstance(ch, dict) else []
        if ns and items[ns[0] - 1].get("prio") and _txt(ch.get("said"), 2000) and not any(c["n"] == ns[0] for c in out["channels"]):
            src = items[ns[0] - 1]
            out["channels"].append({"who": _txt(ch.get("who"), 80) or src.get("publisher") or src["prio"], "prio": src["prio"], "rank": src["rank"], "title": _txt(ch.get("title"), 120),
                                    "said": _txt(ch["said"], 2000), "takeaways": [t for t in (_txt(t, 240) for t in (ch.get("takeaways") or [])[:4]) if t], "n": ns[0]})
    out["channels"].sort(key=lambda c: c["rank"])
    out["priority"] = [{"name": x["prio"], "rank": x["rank"], "n": i, "title": x["title"]} for i, x in enumerate(items, 1) if x.get("prio")]
    for p in body.get("points") or []:
        ns = _ns((p or {}).get("n"), n) if isinstance(p, dict) else []
        if ns and _txt(p.get("what"), 400) and _named(str(p.get("who") or ""), items[ns[0] - 1]):
            out["points"].append({"who": _txt(p.get("who"), 80), "what": _txt(p["what"], 400), "n": ns[0]})
    return out if out["summary"] else None


# ---------------------------------------------------------------- v46 밤사이 사건 (묶음마다 다른 LLM)

def _ask(prompt: str, prefer: str, max_tokens: int, deadline: datetime, label: str):
    """무료 LLM 한 번 — 모두 막혔으면 RETRY_WAIT_S 초 쉬고 다시(2번까지, deadline 을 넘기면 다시 안 함). → (답 dict, use) 또는 예외."""
    import time
    from app.modules.youtube import textllm
    last = None
    for attempt in range(3):
        try:
            raw, use = textllm.text_llm(prompt, max_tokens=max_tokens, use_gemini=True, prefer=prefer, task="finance.briefing")
            if isinstance(raw, dict):
                return raw, use
            last = FinanceError("JSON 이 아닌 답")
        except Exception as e:   # noqa: BLE001
            last = e
        if attempt == 2 or _kst() >= deadline:
            break
        STATE["progress"] = f"{label} — 무료 LLM 이 모두 쉬는 중이라 {RETRY_WAIT_S}초 뒤 다시"
        time.sleep(RETRY_WAIT_S)
    raise last


def _chunks(items: list[dict]) -> list[list[tuple[int, dict]]]:
    """자료를 번호(1부터)와 함께 CHUNK_CHARS 글자씩."""
    out, cur, size = [], [], 0
    for i, x in enumerate(items, 1):
        n = len(x["title"]) + len(x.get("snippet") or "") + 40
        if cur and size + n > CHUNK_CHARS:
            out.append(cur); cur, size = [], 0
        cur.append((i, x)); size += n
    if cur:
        out.append(cur)
    return out


def _listing_numbered(pairs: list[tuple[int, dict]]) -> str:
    return "\n".join(f"{i}. [{x.get('publisher') or '기사'} · {x.get('published') or ''}] {x['title']}" + (f" — {x['snippet'][:160]}" if x.get("snippet") else "") for i, x in pairs)


def _group_feeds(g: dict, since: str, extra: list[dict]) -> list[dict]:
    got, seen = [], set()
    days = _span_days(since)
    for lang, q in g["q"]:
        try:
            rows = news._rss(news._google(f"{q} when:{days}d", lang), f"google_{lang}")[:PER_FEED * (2 if days > 1 else 1)]
        except Exception:   # noqa: BLE001
            continue
        for x in rows:
            k = news._title_key(x["title"])
            if len(k) < 10 or k in seen or (x.get("published") and x["published"] < since):
                continue
            seen.add(k)
            got.append({"title": x["title"], "snippet": _clean(x.get("snippet") or "", 200), "url": x["url"], "publisher": x.get("publisher"),
                        "published": x.get("published"), "kind": "기사"})
    for x in extra:
        k = news._title_key(x["title"])
        if k not in seen:
            seen.add(k)
            got.append(x)
    got.sort(key=lambda x: x.get("published") or "", reverse=True)
    return got[:(MAX_ITEMS + 10) * (2 if days > 1 else 1)]


def _direct_feeds(since: str) -> list[dict]:
    """CNBC·Yahoo·MarketWatch·연준 피드의 새 글 (원문 주소가 바로 있어 본문을 읽을 수 있음)."""
    out, seen = [], set()
    for name, url in ARTICLE_FEEDS:
        try:
            rows = news._rss(url, "yahoo" if "yahoo" in url else "feed")
        except Exception:   # noqa: BLE001
            continue
        for x in rows[:40]:
            k = news._title_key(x["title"])
            if len(k) < 10 or k in seen or (x.get("published") and x["published"] < since):
                continue
            seen.add(k)
            out.append({"title": x["title"], "snippet": _clean(x.get("snippet") or "", 240), "url": x["url"], "publisher": name, "published": x.get("published"), "kind": "기사"})
    return out


def _events_prompt(g: dict, pairs: list[tuple[int, dict]], day: str) -> str:
    return (f"오늘은 {day} (한국 시각 아침)입니다. 당신은 아침 신문 편집부의 '밤사이 사건' 담당입니다. 맡은 분야: {g['label']}.\n" + COMMON + _break_note() +
            "할 일: 아래 자료에서 '미국 주식 시장에 영향을 줄 만한 사건'을 빠짐없이 뽑습니다 — 발표된 지표, 연준·정부의 결정과 발언, 정책·규제·소송, 전쟁·제재, "
            "기업 실적·가이던스·인수합병·큰 계약·제품, 시간외 급등락, 원자재·금리·환율의 큰 움직임. 같은 사건을 다룬 기사는 하나로 묶습니다(n 에 번호를 모두).\n"
            f"- events: 중요한 것부터 최대 {EVENT_PER_GROUP // 2}개 [{{what: 무슨 일이 있었나 — 사실 한 문장(숫자·이름은 자료에 적힌 대로), "
            f"cat: {' | '.join(EVENT_CATS)} 중 하나, why: 왜 주식 시장에 영향인지 쉬운 한 문장, "
            "dir: 호재 | 악재 | 엇갈림 | 불확실 (미국 주식 전반 또는 관련 종목 기준), who: 영향을 받는 업종·종목(자료에 나온 것만, 없으면 빈 목록), n: [자료 번호]}]\n"
            "  ※ 의견·전망 글, 종목 추천 글, 사건이 아닌 해설은 넣지 않습니다. 광고성 글도 뺍니다.\n\n"
            f"===== 자료 =====\n{_listing_numbered(pairs)}\n===== 끝 =====\n\n"
            'JSON 으로만: {"events": [{"what": "", "cat": "경제지표", "why": "", "dir": "악재", "who": [""], "n": [1]}]}')


def _desk(events: list[dict], day: str, deadline: datetime) -> tuple[list[dict], dict]:
    """같은 사건을 다룬 항목을 하나로 묶고(근거 기사 번호는 합침) 시장에 중요한 순서로 세운다. → (사건들, {merged, model})"""
    listing = "\n".join(f"{i}. [{e['cat']} · {e['dir']}] {e['what'][:150]}" for i, e in enumerate(events, 1))
    prompt = (f"오늘은 {day} (한국 시각 아침)입니다. 당신은 아침 신문의 편집 데스크입니다. 아래는 여러 담당이 따로 뽑아 온 '밤사이 사건' 목록이라 같은 사건이 겹쳐 있습니다.\n"
              "할 일 1 — groups: 같은 사건(같은 발표·같은 회사의 같은 일·같은 지표)을 다룬 번호끼리 묶습니다. 묶음 안에서 가장 정확하고 자세한 것을 맨 앞에. "
              "서로 다른 사건은 묶지 마세요(같은 회사라도 다른 일이면 따로). 겹치지 않는 사건은 혼자 한 묶음. 모든 번호가 꼭 한 번씩 나와야 합니다.\n"
              "할 일 2 — 묶음의 순서: 미국 주식 시장 전체에 영향이 큰 사건부터(물가·금리·연준 > 시장을 흔든 대형주 사건 > 정책·지정학 > 개별 기업).\n"
              "할 일 3 — conflicts: 같은 일을 두고 내용이나 방향이 서로 어긋나는 보도(예: '휴전 기대에 유가 하락' 과 '휴전이 불투명해 유가 상승')가 있으면 그 번호들과, "
              "무엇이 어떻게 다른지 한 문장(note — 번호를 쓰지 말고 말로 풀어서). 없으면 빈 목록.\n\n"
              f"{listing}\n\n"
              'JSON 으로만: {"groups": [[3, 7], [1], [2, 9, 12]], "conflicts": [{"n": [3, 7], "note": ""}]}')
    raw, use = _ask(prompt, "gemma", 3000, deadline, "밤사이 사건 — 묶기")
    n, used, out = len(events), set(), []
    for g in raw.get("groups") or []:
        ids = [i for i in (g if isinstance(g, list) else [g]) if isinstance(i, int) and 1 <= i <= n and i not in used]
        if not ids:
            continue
        used.update(ids)
        head = dict(events[ids[0] - 1])
        for i in ids[1:]:
            head["n"] = sorted(set(head["n"]) | set(events[i - 1]["n"]))
            head["when"] = max(head["when"], events[i - 1]["when"])
        if len(ids) > 1:
            head["merged"] = len(ids)
            head["versions"] = sorted((_version(events[i - 1]) for i in ids), key=lambda v: v["when"], reverse=True)   # v47: 묶인 보도를 버리지 않고 둠 (새 것부터)
        head["_ids"] = ids
        out.append(head)
    out += [dict(events[i - 1], _ids=[i]) for i in range(1, n + 1) if i not in used]   # 빠뜨린 번호는 뒤에 그대로
    n_conf = 0
    for c in raw.get("conflicts") or []:
        ids = [i for i in ((c or {}).get("n") or []) if isinstance(i, int) and 1 <= i <= n] if isinstance(c, dict) else []
        note = re.sub(r"\s*\(\s*\d+(?:\s*[,·]\s*\d+)*\s*\)", "", _txt((c or {}).get("note"), 240)).strip() if isinstance(c, dict) else ""
        home = next((ev for ev in out if ids and ids[0] in ev["_ids"]), None)
        if not home or not note:
            continue
        # v47 (병철 '엇갈린 보도는 일단 시계열로 최신 정보를 게시하되, 그 반대되는 보도도 누르면 확인할 수 있게'):
        # 가장 새 보도를 머리로 올리고, 나머지(같은 묶음의 다른 보도 + 다른 묶음에 있던 반대 보도)는 versions 에 새 것부터 둔다.
        vs = home.get("versions") or [_version(home)]
        for i in ids[1:]:                      # 다른 묶음에 있던 반대 보도 — 그 묶음을 통째로 이 사건에 합침 (같은 일이 두 번 실리지 않게)
            other = next((ev for ev in out if ev is not home and i in ev["_ids"]), None)
            if other is None:
                continue
            vs += [v for v in (other.get("versions") or [_version(other)]) if not any(v["what"] == w["what"] for w in vs)]
            home["n"] = sorted(set(home["n"]) | set(other["n"]))
            home["_ids"] = home["_ids"] + other["_ids"]
            home["merged"] = len(home["_ids"])
            out.remove(other)
        vs.sort(key=lambda v: v["when"], reverse=True)
        latest = vs[0]
        home.update(conflict=note, versions=vs, what=latest["what"], why=latest["why"] or home.get("why") or "", dir=latest["dir"], when=latest["when"], latest_n=latest["n"])
        n_conf += 1
    for ev in out:
        ev.pop("_ids", None)
    return out, {"merged": n - len(out), "before": n, "conflicts": sum(1 for ev in out if ev.get("conflict")), "model": (use or {}).get("model")}


def _version(ev: dict) -> dict:
    """사건 하나의 '보도 한 갈래' (묶을 때 버리지 않고 남겨 두는 모양)."""
    return {"what": ev["what"], "why": ev.get("why") or "", "dir": ev["dir"], "when": ev.get("when") or "", "n": list(ev["n"])}


# ---------------------------------------------------------------- v52 원문 대조 (병철 2026-11-16 '요약이 원문과 다르다 — 연준(Kimberly Fed)이 내년 3.75%… ← 원문은 알리안츠의 2028년 말 전망')
# LLM 이 쓴 사건 한 줄(what)을 그 근거 기사(제목·요약)와 프로그램이 대조한다(fidelity.problems — 숫자 · 영문 이름 · 연도 · 올림/내림 방향).
# 걸리면 ① 문제와 원문을 보여 주고 한 번 고쳐 쓰게 한 뒤 다시 대조 → ② 그래도 걸리면 원문 제목을 그대로 싣는다(fidelity='원문 제목').
# why(왜 시장에 영향인가)는 해설이라 숫자만 본다 — 원문에 없는 숫자가 있으면 비운다.

def _src_of(ev: dict):
    from app.modules.finance import fidelity
    xs = ev.get("_src") or []
    return fidelity.Source([f"{x.get('title') or ''} {x.get('snippet') or ''}" for x in xs], [x.get("published") or "" for x in xs])


def _headline(ev: dict) -> str:
    x = (ev.get("_src") or [{}])[0]
    t = re.sub(r"\s+[-|–]\s+[^-|–]{2,40}$", "", (x.get("title") or "").strip())   # 끝의 ' - 매체 이름' 을 뗌
    return f"{t} ({x.get('publisher')})" if x.get("publisher") else t


def _check_events(events: list[dict], day: str, deadline: datetime) -> dict:
    from app.modules.finance import fidelity
    bad = []
    for ev in events:
        src = _src_of(ev)
        why = fidelity.problems(ev["what"], src)
        if why:
            bad.append((ev, src, why))
        if ev.get("why") and any(p.startswith("원문에 없는 숫자") for p in fidelity.problems(ev["why"], src, directions=False)):
            ev["why"] = ""
    stat = {"checked": len(events), "flagged": len(bad), "rewritten": 0, "headline": 0, "examples": []}
    fixed: dict[int, str] = {}
    if bad:
        STATE["progress"] = f"밤사이 사건 — 원문과 다른 {len(bad)}건 고쳐 쓰기"
        lines = []
        for k, (ev, src, why) in enumerate(bad, 1):
            srcs = " / ".join(f"[{x.get('publisher') or '기사'}] {x.get('title') or ''}" + (f" — {x.get('snippet')[:200]}" if x.get("snippet") else "") for x in ev.get("_src") or [])
            lines.append(f"{k}. 쓴 문장: {ev['what']}\n   문제: {' · '.join(why)}\n   원문: {srcs}")
        prompt = (f"오늘은 {day} 입니다. 아래 문장들은 기사 원문을 한국어 한 문장으로 옮긴 것인데, 원문과 어긋난 곳이 있습니다(문제 칸).\n"
                  "할 일: 각 문장을 원문에 맞게 다시 씁니다. 규칙 — 원문에 있는 것만. 숫자·연도·날짜는 원문 그대로(‘2028년 말’을 ‘내년’으로 바꾸지 않음). "
                  "누가 한 말·전망인지(기관·사람) 원문대로 밝힙니다(예: '알리안츠는 …로 전망했다'). 올림/내림 · 오름/내림 방향을 뒤집지 않습니다. "
                  "원문에 없는 이름을 넣지 않습니다. 영어 원문은 한국어로 옮깁니다(사람·회사 이름은 원문 철자 그대로 괄호에).\n\n"
                  + "\n".join(lines) + '\n\nJSON 으로만: {"fixes": [{"k": 1, "what": ""}]}')
        try:
            raw, _use = _ask(prompt, "gemma", 2500, deadline, "밤사이 사건 — 원문 대조 고쳐 쓰기")
            for f in raw.get("fixes") or []:
                if isinstance(f, dict) and isinstance(f.get("k"), int) and 1 <= f["k"] <= len(bad) and _txt(f.get("what"), 300):
                    fixed[f["k"]] = _txt(f["what"], 300)
        except Exception:   # noqa: BLE001 — 못 고치면 원문 제목으로
            pass
    for k, (ev, src, why) in enumerate(bad, 1):
        old = ev["what"]
        new = fixed.get(k)
        if new and not fidelity.problems(new, src):
            ev["what"], ev["fidelity"] = new, "고쳐 씀"
            stat["rewritten"] += 1
        else:
            ev["what"], ev["fidelity"] = _headline(ev), "원문 제목"
            stat["headline"] += 1
        if len(stat["examples"]) < 6:
            stat["examples"].append({"was": old[:200], "why": " · ".join(why), "now": ev["what"][:200]})
    for ev in events:
        ev.pop("_src", None)
    return stat


def make_events(day: str, since: str) -> tuple[Optional[dict], list[dict], Optional[str], Optional[str]]:
    """→ (body {events, groups}, sources, model 요약, 오류). 묶음마다 다른 LLM 을 먼저 써서 따로 뽑고 합친다."""
    from app.modules.youtube import textllm
    direct = _direct_feeds(since)
    sources, events, groups, errors = [], [], [], []
    deadline = _kst() + timedelta(minutes=BUDGET_MIN["events"])
    for gi, g in enumerate(EVENT_GROUPS):
        STATE["progress"] = f"밤사이 사건 {gi + 1}/{len(EVENT_GROUPS)} — {g['label']}"
        items = _group_feeds(g, since, direct if g["key"] == "corp" else [])
        if len(items) < 3:
            groups.append({"key": g["key"], "label": g["label"], "items": len(items), "events": 0, "model": None, "error": "자료 부족"})
            continue
        base = len(sources)
        sources += [{"n": base + i, "title": x["title"], "url": x["url"], "publisher": x.get("publisher"), "published": x.get("published"), "kind": x["kind"]}
                    for i, x in enumerate(items, 1)]
        n_ok, used, errs = 0, set(), []
        chunks = _chunks(items)
        for ci, pairs in enumerate(chunks):
            label = f"밤사이 사건 {gi + 1}/{len(EVENT_GROUPS)} — {g['label']} ({ci + 1}/{len(chunks)})"
            STATE["progress"] = label
            try:
                raw, use = _ask(_events_prompt(g, pairs, day), ROTATE[(ROTATE.index(g["prefer"]) + ci) % len(ROTATE)] if g["prefer"] in ROTATE else g["prefer"], 3500, deadline, label)
            except Exception as e:   # noqa: BLE001
                errs.append(str(e)[:100])
                continue
            used.add((use or {}).get("model"))
            valid = {i for i, _x in pairs}
            for ev in raw.get("events") or []:
                if not isinstance(ev, dict):
                    continue
                ns = [i for i in _ns(ev.get("n"), len(items)) if i in valid]
                what = _txt(ev.get("what"), 300)
                if not ns or not what:
                    continue
                cat, d = str(ev.get("cat") or "").strip(), str(ev.get("dir") or "").strip()
                when = max((items[i - 1].get("published") or "") for i in ns)
                events.append({"what": what, "cat": cat if cat in EVENT_CATS else "기타", "why": _txt(ev.get("why"), 300), "dir": d if d in ("호재", "악재", "엇갈림", "불확실") else "불확실",
                               "who": [w for w in (_txt(w, 40) for w in (ev.get("who") or [])[:6] if isinstance(w, str)) if w], "when": when, "group": g["key"],
                               "n": [base + i for i in ns], "_src": [items[i - 1] for i in ns]})
                n_ok += 1
        if errs:
            errors.append(f"{g['label']}: {len(errs)}/{len(chunks)} 묶음 못 씀 ({errs[0]})")
        groups.append({"key": g["key"], "label": g["label"], "items": len(items), "events": n_ok, "model": " · ".join(sorted(m for m in used if m)) or None,
                       "error": (f"{len(errs)}/{len(chunks)} 묶음 못 씀" if errs else None)})
    fid = _check_events(events, day, deadline)   # v52 원문 대조 — 원문과 어긋난 문장은 고쳐 쓰거나 원문 제목으로
    # 묶음 사이에 겹친 사건(같은 기사 번호는 없으니 글이 거의 같은 것)을 하나로
    uniq, seen = [], []
    for ev in events:
        k = set(re.findall(r"[0-9a-z가-힣]{2,}", ev["what"].lower()))
        if any(len(k & s2) >= 0.7 * min(len(k), len(s2)) and min(len(k), len(s2)) >= 4 for s2 in seen):
            continue
        seen.append(k)
        uniq.append(ev)
    uniq.sort(key=lambda e: e["when"], reverse=True)
    desk = None
    if len(uniq) >= 6:   # v46.2 편집 데스크: 묶음(분야·기사 조각)이 달라 따로 뽑힌 '같은 사건'을 하나로 묶고 중요한 순서로
        STATE["progress"] = "밤사이 사건 — 같은 사건 묶고 중요한 순서로"
        try:
            uniq, desk = _desk(uniq, day, deadline)
        except Exception as e:   # noqa: BLE001 — 못 묶으면 그대로(새 것부터)
            errors.append(f"사건 묶기: {str(e)[:80]}")
    if not uniq:
        return None, sources, None, "사건을 뽑지 못했습니다" + (f" — {' / '.join(errors)[:200]}" if errors else "")
    models = " · ".join(sorted({m for g in groups if g.get("model") for m in g["model"].split(" · ")}))
    return {"events": uniq, "groups": groups, "desk": desk, "fidelity": fid}, sources, models, (" / ".join(errors)[:300] or None)


# ---------------------------------------------------------------- v46 발언 그대로 (기사 본문 · 인터뷰 자막에서)

def _flat(s: str) -> str:
    return re.sub(r"[^0-9a-z]+", "", (s or "").lower())


def _channels() -> list[dict]:
    try:
        from app.modules.finance import collect
        cfg = collect.config().get("quote_channels")
        if isinstance(cfg, list) and cfg:
            return [c for c in cfg if isinstance(c, dict) and c.get("id")]
    except Exception:   # noqa: BLE001
        pass
    return QUOTE_CHANNELS


def _video_feed(ch: dict, since: str) -> list[dict]:
    import xml.etree.ElementTree as ET
    from app.modules.finance import collect
    raw = collect._get(f"https://www.youtube.com/feeds/videos.xml?channel_id={ch['id']}", ua=news.UA_BROWSER, timeout=20)
    A = "{http://www.w3.org/2005/Atom}"
    Y = "{http://www.youtube.com/xml/schemas/2015}"
    out = []
    for e in ET.fromstring(raw).iter(f"{A}entry"):
        vid, title, pub = e.findtext(f"{Y}videoId"), (e.findtext(f"{A}title") or "").strip(), (e.findtext(f"{A}published") or "")
        try:
            t = (datetime.fromisoformat(pub.replace("Z", "+00:00")).replace(tzinfo=None) + timedelta(hours=9)).strftime("%Y-%m-%d %H:%M")
        except ValueError:
            t = ""
        if vid and title and "#shorts" not in title.lower() and (not t or t >= since):
            out.append({"title": title, "url": f"https://www.youtube.com/watch?v={vid}", "vid": vid, "publisher": ch.get("name") or "YouTube", "published": t, "kind": "영상"})
    return out


def _quote_docs(since: str) -> tuple[list[dict], list[str]]:
    """발언을 찾을 문서 — 기사 본문(직접 피드) + 인터뷰 영상 자막. 제목으로 '누가 말했다' 냄새가 나는 것부터."""
    from app.modules.reference import reading
    from app.modules.youtube import textllm
    notes, docs = [], []
    arts = [x for x in _direct_feeds(since) if x["publisher"] == "연준 연설" or (MARKET_HINT.search(x["title"]) and not SKIP_HINT.search(x["title"]))]
    arts.sort(key=lambda x: x.get("published") or "", reverse=True)
    arts.sort(key=lambda x: (x["publisher"] != "연준 연설", not QUOTE_HINT.search(x["title"])))   # 안정 정렬 — 같은 순위 안에서는 새 글부터
    for x in arts[:QUOTE_ARTICLES + 6]:
        if sum(d["kind"] == "기사" for d in docs) >= QUOTE_ARTICLES:
            break
        try:
            r = reading.fetch_web_text(x["url"], max_chars=QUOTE_FETCH_CHARS, timeout=20)
        except Exception as e:   # noqa: BLE001 — 막힌 사이트는 건너뜀
            notes.append(f"{x['publisher']}: {str(e)[:60]}")
            continue
        if len(r.get("text") or "") >= 600:
            docs.append({**x, "text": r["text"], "url": r.get("url") or x["url"]})
    vids = []
    for ch in _channels():
        try:
            vids += _video_feed(ch, since)
        except Exception as e:   # noqa: BLE001
            notes.append(f"{ch.get('name')}: {str(e)[:60]}")
    vids = [v for v in vids if MARKET_HINT.search(v["title"]) and not SKIP_HINT.search(v["title"])]
    vids.sort(key=lambda v: v["published"], reverse=True)
    vids.sort(key=lambda v: not QUOTE_HINT.search(v["title"]))
    for v in vids[:QUOTE_VIDEOS + 6]:
        if sum(d["kind"] == "영상" for d in docs) >= QUOTE_VIDEOS:
            break
        try:
            subs = textllm.fetch_subs(v["vid"])
        except Exception as e:   # noqa: BLE001 — 자막 없음·막힘
            notes.append(f"{v['publisher']} 자막: {str(e)[:50]}")
            continue
        if (subs.get("lang") or "").split("-")[0] != "en":
            continue
        text = " ".join(t for _s, t in subs["items"])
        if len(text) >= 600:
            docs.append({**v, "text": text[:QUOTE_DOC_CHARS], "generated": bool(subs.get("generated"))})
    return docs, notes


def _quotes_prompt(batch: list[dict], day: str) -> str:
    parts = []
    for i, d in enumerate(batch, 1):
        parts.append(f"##### 문서 {i} — [{d['kind']} · {d['publisher']} · {d.get('published') or ''}] {d['title']}\n{d['text']}")
    return (f"오늘은 {day} (한국 시각 아침)입니다. 당신은 아침 신문 편집부의 '말말말' 담당입니다.\n"
            "할 일: 아래 문서(기사 본문 · 인터뷰 영상 자막)에서, 사람이 미국 주식시장·경기·물가·금리·업종·AI 투자에 대해 '직접 한 말'을 찾아 원문 그대로 가져옵니다.\n"
            "읽는 사람은 이 문서를 보지 않았습니다. 말만 떼어 놓으면 무슨 얘기인지 알 수 없으니, 말마다 '맥락'을 붙이는 것이 당신의 일입니다.\n"
            "- about (맨 위에 한 번): 이 문서가 다루는 일을 2문장으로 — 무슨 일이 있었고, 그래서 무엇을 두고 말하고 있나.\n"
            "- quote: 문서에 있는 영어 문장을 한 글자도 바꾸지 말고 그대로 (한 대목 1~2문장, 280자 이내). 기사라면 따옴표 안의 말, 자막이라면 그 사람이 말한 문장. "
            "요약하거나 다듬거나 이어 붙이지 마세요 — 그대로가 아니면 버려집니다.\n"
            "- who: 말한 사람 이름(문서에 적힌 표기 그대로). 자막이라 말한 사람이 분명하지 않으면 제목에 나온 출연자만 — 누군지 모르면 그 말은 넣지 않습니다. 진행자·기자의 말은 넣지 않습니다.\n"
            "- org: 소속(문서에 있으면), role: 직함(문서에 있으면)\n" + _CTX_FIELDS + "- doc: 문서 번호\n"
            f"문서마다 시장에 의미 있는 말을 0~{QUOTE_PER_DOC}개. 회사 홍보 문구, 인사말, 시장과 상관없는 말은 넣지 않습니다. '사라·팔라'는 말한 사람의 말이면 그대로 두되 당신이 보태지는 마세요.\n\n"
            + "\n\n".join(parts) + "\n\n"
            'JSON 으로만: {"about": "", "quotes": [{"doc": 1, "who": "", "org": "", "role": "", "who_is": "", "quote": "", "context": "", "ko": "", "point": "", "means": "", '
            '"tone": "혼조", "stance": "신중", "topic": ""}]}')


# v47 (병철 2026-11-13 '말말말 부분은 발췌를 하니 맥락을 이해하지 못하겠어. 모든 말들을 맥락을 이해할 수 있게끔 정리해줘'):
# 말마다 '누구인가 → 어떤 자리·어떤 얘기 끝에 → (대명사를 풀어 준) 번역 → 그 말로 주장하는 바 → 시장에는 무슨 뜻' 을 붙인다.
_CTX_FIELDS = (
    "- who_is: 이 사람이 누구이고 왜 이 사람 말이 시장에서 무게가 있는지 한 구절 (글에 있는 것만 — 예: '반도체 업종을 맡는 번스타인의 애널리스트')\n"
    "- context: 어떤 자리에서, 무엇을 두고 이야기하다가 나온 말인지 1~2문장 (인터뷰·보고서·연설·실적 발표 등 글에 있는 대로 — 바로 앞에서 무슨 얘기를 하고 있었는지까지)\n"
    "- ko: 그 말의 충실한 한국어 번역 (보태거나 빼지 않음). 다만 it·they·that·this·he 같은 대명사나 '그 조치' 같은 말이 가리키는 것은 [대괄호]로 밝힙니다 — 예: '그것[유가 상한제]은 …'\n"
    "- point: 이 말로 그 사람이 주장하려는 바를 앞뒤 글까지 살려 쉬운 한국어 2문장으로 — 무엇을 근거로 무엇을 말하는지. 낯선 말은 괄호로 짧게 풉니다\n"
    "- means: 이 말이 맞다면 주식 시장(또는 관련 업종·종목)에는 무슨 뜻인지 한 문장\n"
    "- tone: 호재 | 악재 | 혼조 — 이 말의 내용이 미국 주식 시장(또는 그 업종·종목)에 좋은 얘기면 호재, 나쁜 얘기면 악재, 양쪽이 섞였거나 방향을 알 수 없으면 혼조\n"
    "- stance: 낙관 | 신중 | 비관 | 중립 (말한 사람이 주식시장·경기를 보는 방향)\n- topic: 무엇에 대한 말인지 짧게\n")


def _quote_spans(text: str) -> list[tuple[int, int]]:
    """따옴표 안 구간 (시작, 끝) — 둥근 따옴표 “ ” 는 짝대로, 곧은 따옴표 " 는 나온 순서대로 둘씩(열고 닫고) 짝지음.
    (정규식으로 아무 따옴표나 짝지으면 '닫는 따옴표 ~ 다음 여는 따옴표' 사이의 기자 글이 인용으로 잡힌다 — 2026-11-12 확인)"""
    spans, open_curly, open_straight = [], None, None
    for i, ch in enumerate(text):
        if ch == "“":
            open_curly = i
        elif ch == "”" and open_curly is not None:
            spans.append((open_curly + 1, i)); open_curly = None
        elif ch == '"':
            if open_straight is None:
                open_straight = i
            else:
                spans.append((open_straight + 1, i)); open_straight = None
        elif ch == "\n" and open_straight is not None and i - open_straight > 600:
            open_straight = None      # 짝이 안 맞는 따옴표 — 문단을 넘겨 길어지면 버리고 다시
    return sorted(spans)


def _candidates(text: str) -> list[dict]:
    """기사 본문에서 따옴표 안의 말을 모두 찾는다 (프로그램이 — LLM 이 고르다 빠뜨리지 않게). → [{quote, ctx}] 글 순서대로.
    quote 는 본문 그대로, ctx 는 앞뒤 글(누가 말했는지 알 수 있게). 너무 짧은 말(낱말 5개 미만)·너무 긴 것(300자 넘음)은 뺀다."""
    out, seen = [], set()
    for a0, b0 in _quote_spans(text):
        q = re.sub(r"\s+", " ", text[a0:b0]).strip().rstrip(",")
        if not (30 <= len(q) <= QUOTE_MAX_CHARS) or len(q.split()) < 5 or q.lower() in seen:
            continue
        seen.add(q.lower())
        a, b = max(0, a0 - 1 - QUOTE_CTX), min(len(text), b0 + 1 + QUOTE_CTX)
        out.append({"quote": q, "ctx": re.sub(r"\s+", " ", text[a:b]).strip()})
    return out


def _cands_prompt(d: dict, cands: list[dict], day: str) -> str:
    listing = "\n".join(f"[{i}] \"{c['quote']}\"\n    앞뒤 글: …{c['ctx']}…" for i, c in enumerate(cands, 1))
    lead = re.sub(r"\s+", " ", d["text"][:QUOTE_LEAD]).strip()
    return (f"오늘은 {day} (한국 시각 아침)입니다. 당신은 아침 신문 편집부의 '말말말' 담당입니다.\n"
            f"아래는 기사 「{d['title']}」({d['publisher']})의 첫머리와, 그 기사에서 프로그램이 찾아낸 '따옴표 안의 말'·앞뒤 글입니다. 말은 원문 그대로이니 고치지 마세요.\n"
            "읽는 사람은 이 기사를 읽지 않았습니다. 말만 떼어 놓으면 무슨 얘기인지 알 수 없으니, 말마다 '맥락'을 붙이는 것이 당신의 일입니다.\n"
            "할 일 1 — about: 이 기사가 다루는 일을 2문장으로 — 무슨 일이 있었고, 그래서 사람들이 무엇을 두고 말하고 있나.\n"
            "할 일 2 — quotes: 후보마다, 사람이 미국 주식시장·경기·물가·금리·정책·업종·기업·AI 투자에 대해 직접 한 말이면 아래를 채워 돌려줍니다. 시장과 상관없는 말, "
            "누가 말했는지 앞뒤 글로 알 수 없는 말, 제목·문서 이름·홍보 문구는 빼세요(그 번호를 돌려주지 않으면 됩니다). 쓸 만한 말은 빠짐없이 돌려주세요.\n"
            "- c: 후보 번호\n- who: 말한 사람 이름(첫머리·앞뒤 글에 적힌 표기 그대로 — 성만 있으면 성만). 'the chairman'·'he' 처럼 이름이 아닌 말로만 나오면 글에서 이름을 찾아 쓰고, "
            "끝내 못 찾으면 그 후보는 뺍니다\n- org: 소속(글에 있으면), role: 직함(글에 있으면)\n" + _CTX_FIELDS + "\n"
            f"===== 기사 첫머리 =====\n{lead}\n===== 따옴표 안의 말 후보 =====\n{listing}\n\n"
            'JSON 으로만: {"about": "", "quotes": [{"c": 1, "who": "", "org": "", "role": "", "who_is": "", "context": "", "ko": "", "point": "", "means": "", '
            '"tone": "혼조", "stance": "신중", "topic": ""}]}')


def _verbatim(quote: str, text_flat: str) -> bool:
    """quote 가 문서에 그대로 있나 (대소문자·띄어쓰기·문장부호 차이는 봐줌). '…' 로 줄인 말은 조각마다 있어야 함."""
    pieces = [p for p in (_flat(p) for p in re.split(r"\.\.\.|…|\[[^\]]*\]", quote)) if p]
    return bool(pieces) and all(len(p) >= 15 and p in text_flat for p in pieces)


def make_quotes(day: str, since: str) -> tuple[Optional[dict], list[dict], Optional[str], Optional[str]]:
    from app.modules.youtube import textllm
    STATE["progress"] = "발언 그대로 — 기사 본문·인터뷰 자막 받는 중"
    docs, notes = _quote_docs(since)
    sources = [{"n": i, "title": d["title"], "url": d["url"], "publisher": d.get("publisher"), "published": d.get("published"), "kind": d["kind"]} for i, d in enumerate(docs, 1)]
    if not docs:
        return None, sources, None, "읽을 수 있는 기사 본문·자막이 없었습니다" + (f" ({'; '.join(notes)[:200]})" if notes else "")
    quotes, models, errors, dropped = [], set(), [], 0
    deadline = _kst() + timedelta(minutes=BUDGET_MIN["quotes"])
    n_cands, seen_q = 0, set()

    def add(d: dict, quote: str, q: dict, about: str = "") -> bool:
        who = _clean(str(q.get("who") or ""), 60)
        key = _flat(quote)[:80]
        if not who or GENERIC_WHO.match(who.strip()) or key in seen_q or not _named(who, {"title": d["title"], "summary": d["text"]}):
            return False
        seen_q.add(key)
        st, tone = str(q.get("stance") or "").strip(), str(q.get("tone") or "").strip()
        st = st if st in STANCES else "중립"
        quotes.append({"who": who, "org": _clean(str(q.get("org") or ""), 80), "role": _clean(str(q.get("role") or ""), 80), "quote": quote,
                       "ko": _clean(str(q.get("ko") or ""), 600), "context": _clean(str(q.get("context") or ""), 360), "stance": st,
                       "tone": tone if tone in TONES else {"낙관": "호재", "비관": "악재"}.get(st, "혼조"),
                       "who_is": _clean(str(q.get("who_is") or ""), 160), "point": _txt(q.get("point"), 480), "means": _txt(q.get("means"), 280),
                       "about": about, "doc_title": _clean(d["title"], 160),
                       "topic": _clean(str(q.get("topic") or ""), 60), "n": docs.index(d) + 1, "kind": d["kind"], "auto_subs": bool(d.get("generated"))})
        return True

    for bi, d in enumerate(docs):
        label = f"발언 그대로 {bi + 1}/{len(docs)} — {d['publisher']}"
        STATE["progress"] = label
        # 기사: 따옴표 안의 말을 프로그램이 모두 찾아 두고(그대로임이 보장됨) LLM 은 누가·무슨 뜻인지만. 자막·연설문: 따옴표가 없으니 LLM 이 고르고 그대로인지 검사.
        cands_all = _candidates(d["text"])[:QUOTE_CANDS] if d["kind"] == "기사" and d.get("publisher") != "연준 연설" else []
        n_cands += len(cands_all)
        if d["kind"] == "기사" and d.get("publisher") != "연준 연설" and not cands_all:
            continue   # 따옴표 안의 말이 없는 기사 — 묻지 않음
        short = {**d, "text": d["text"][:QUOTE_DOC_CHARS]}
        flat = _flat(short["text"])
        for ci, cands in enumerate([cands_all[i:i + QUOTE_BATCH] for i in range(0, len(cands_all), QUOTE_BATCH)] or [[]]):   # v47: 후보를 QUOTE_BATCH 개씩 (앞뒤 글이 길어져서)
            try:
                raw, use = _ask(_cands_prompt(d, cands, day) if cands else _quotes_prompt([short], day), ROTATE[(bi + ci) % len(ROTATE)], 4200, deadline, label)
            except Exception as e:   # noqa: BLE001
                errors.append(str(e)[:100])
                continue
            models.add((use or {}).get("model"))
            about = _txt(raw.get("about"), 320) if isinstance(raw, dict) else ""
            for q in (raw.get("quotes") if isinstance(raw, dict) else None) or []:
                if not isinstance(q, dict):
                    continue
                if cands:
                    try:
                        c = cands[int(q.get("c")) - 1] if int(q.get("c")) >= 1 else None
                    except (TypeError, ValueError, IndexError):
                        c = None
                    dropped += 0 if c and add(d, c["quote"], q, about) else 1
                    continue
                quote = re.sub(r"\s+", " ", str(q.get("quote") or "")).strip().strip('"“”')
                cut = re.search(r"[”\"]", quote)      # 따옴표가 닫힌 뒤의 '…라고 누가 말했다' 는 잘라 냄
                if cut and cut.start() >= 15:
                    quote = quote[:cut.start()].rstrip(" ,")
                # 그대로인지 · 말한 사람이 문서(제목·본문)에 있는지 검사 — 아니면 버림
                if not quote or len(quote) > QUOTE_MAX_CHARS or not _verbatim(quote, flat) or not add(d, quote, q, about):
                    dropped += 1
    batches = docs
    if not quotes:
        return None, sources, " · ".join(sorted(m for m in models if m)) or None, "그대로 가져올 발언을 찾지 못했습니다" + (f" — {' / '.join(errors)[:200]}" if errors else "")
    if errors:
        errors = [f"{len(errors)}/{len(batches)} 문서는 LLM 이 막혀 못 읽음 ({errors[0]})"]
    return ({"quotes": quotes, "docs": len(docs), "articles": sum(d["kind"] == "기사" for d in docs), "videos": sum(d["kind"] == "영상" for d in docs),
             "dropped": dropped, "candidates": n_cands, "notes": notes[:8]}, sources, " · ".join(sorted(m for m in models if m)), (" / ".join(errors)[:300] or None))


# ---------------------------------------------------------------- 한 갈래 쓰기

def _last_paper_cutoff(now: datetime) -> Optional[str]:
    """오늘보다 앞선 마지막 신문의 마감 시각 'YYYY-MM-DD HH:MM' (없으면 None)."""
    try:
        r = _q("SELECT cutoff FROM fin_paper WHERE day < ? ORDER BY day DESC LIMIT 1", (now.strftime("%Y-%m-%d"),))
        return r[0]["cutoff"][:16] if r else None
    except Exception:   # noqa: BLE001 — 신문 표가 아직 없음
        return None


def _since(kind: str, now: datetime) -> str:
    """v48: 휴장일 뒤 첫 거래일에는 지난 신문 마감 뒤(휴장일 동안)의 것까지 — 평소 범위와 지난 신문 마감 가운데 더 이른 때부터 (BREAK_MAX_DAYS 일까지만)."""
    base = _since_base(kind, now)
    try:
        from app.modules.finance import closes
        last = _last_paper_cutoff(now)
        if last and closes.closed_days_before(now) and last < base:
            return max(last, (now - timedelta(days=BREAK_MAX_DAYS)).strftime("%Y-%m-%d %H:%M"))
    except Exception:   # noqa: BLE001
        pass
    return base


def _span_days(since: str) -> int:
    """since 부터 지금까지 며칠인가 (Google 뉴스 'when:Nd' · 자료 수 한도에 씀). 1~BREAK_MAX_DAYS."""
    try:
        d = (_kst() - datetime.strptime(since[:16], "%Y-%m-%d %H:%M")).total_seconds() / 86400
    except ValueError:
        return 1
    return max(1, min(BREAK_MAX_DAYS, int(d) + (1 if d > 1.25 else 0)))


def _since_base(kind: str, now: datetime) -> str:
    if kind == "kr_morning":      # 어제 오후 3시 뒤 (한국 장 마감 뒤 방송부터 오늘 아침까지)
        return (now - timedelta(days=1)).replace(hour=15, minute=0).strftime("%Y-%m-%d %H:%M")
    try:                          # 미국 것: 지난 미국 장이 끝나기 3시간 전부터
        from app.modules.finance import closes, perf
        from datetime import date as _d
        ref = closes.refs(now)["us"]
        if ref:
            back = 10 if kind in ("events", "quotes") else 3   # 사건·발언은 지난 미국 장이 열리기 전(한국 저녁)부터 밤새 것 모두
            return (perf.close_kst(_d.fromisoformat(ref)) - timedelta(hours=back)).strftime("%Y-%m-%d %H:%M")
    except Exception:   # noqa: BLE001
        pass
    return (now - timedelta(hours=20)).strftime("%Y-%m-%d %H:%M")


def make(kind: str) -> dict:
    """한 갈래를 정리해 적는다."""
    from app.modules.youtube import textllm
    now = _kst()
    day, since = now.strftime("%Y-%m-%d"), _since(kind, now)
    if kind in ("events", "quotes"):   # v46: 여러 번 LLM 을 부르는 갈래
        try:
            body, srcs, model, err = (make_events if kind == "events" else make_quotes)(day, since)
        except Exception as e:   # noqa: BLE001
            body, srcs, model, err = None, [], None, f"{type(e).__name__}: {str(e)[:200]}"
        return _save(day, kind, body, srcs, model, err)
    items, errors = _feeds(kind, since)
    if kind == "kr_morning":
        items = _videos(since.replace(" ", " ") + ":00") + items
    items = items[:MAX_ITEMS + (20 if _span_days(since) > 1 else 0)]
    body, model, err = None, None, None
    if len(items) < 3:
        err = f"자료가 {len(items)}건뿐이라 쓰지 않았습니다" + (f" ({'; '.join(errors)[:160]})" if errors else "")
    else:
        try:
            raw, use = textllm.text_llm(_prompt(kind, items, day), max_tokens=5000, use_gemini=True, prefer=KINDS[kind]["prefer"], task="finance.briefing")
            model = (use or {}).get("model")
            body = _shape(kind, raw, items) if isinstance(raw, dict) else None
            if body is None:
                err = "LLM 이 쓸 수 있는 답을 주지 않았습니다"
            elif kind == "kr_morning":   # v47: 맨 앞 우선 채널(위폴)의 오늘 아침 방송이 이 정리에 들어갔나 — 안 들어갔으면 들어온 뒤 다시 쓴다
                try:
                    from app.modules.youtube import store as YS
                    ids = set(YS.morning_pending()["note_ids"])
                except Exception:   # noqa: BLE001
                    ids = set()
                body["top_ok"] = any(x.get("rank") == 0 and x.get("note_id") in ids for x in items)
        except Exception as e:   # noqa: BLE001 — 통로가 모두 막힘 → 다음에 다시
            err = f"무료 LLM 이 막힘 — {str(e)[:200]}"
    srcs = [{"n": i, "title": x["title"], "url": x["url"], "publisher": x.get("publisher"), "published": x.get("published"), "kind": x["kind"]}
            for i, x in enumerate(items, 1)]
    return _save(day, kind, body, srcs, model, err)


def _save(day: str, kind: str, body: Optional[dict], srcs: list[dict], model: Optional[str], err: Optional[str]) -> dict:
    c = _conn()
    try:
        with c:
            old = c.execute("SELECT tries, made_at, body FROM fin_briefing WHERE day = ? AND kind = ?", (day, kind)).fetchone()
            if body is None and old and old["body"]:      # 다시 쓰다 실패 — 먼저 쓴 것을 둔다
                c.execute("UPDATE fin_briefing SET error = ?, tries = tries + 1, updated_at = ? WHERE day = ? AND kind = ?", (err, _now(), day, kind))
            else:
                c.execute("INSERT OR REPLACE INTO fin_briefing (day, kind, body, sources, model, error, tries, made_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
                          (day, kind, json.dumps(body, ensure_ascii=False) if body else None, json.dumps(srcs, ensure_ascii=False), model, err,
                           (old["tries"] if old else 0) + 1, old["made_at"] if old else _now(), _now()))
            c.execute("DELETE FROM fin_briefing WHERE day < date('now', ?)", (f"-{KEEP_DAYS} days",))
    finally:
        c.close()
    return {"kind": kind, "items": len(srcs), "ok": body is not None, "model": model, "error": err}


def _todo(now: datetime, force: bool = False) -> list[str]:
    day = now.strftime("%Y-%m-%d")
    rows = {r["kind"]: r for r in _q("SELECT kind, body, tries, updated_at FROM fin_briefing WHERE day = ?", (day,))}
    out = []
    for kind, cfg in KINDS.items():
        if force:
            out.append(kind)
            continue
        if (now.hour, now.minute) < cfg["at"]:
            continue
        r = rows.get(kind)
        if r is None:
            if kind == "kr_morning" and (now.hour, now.minute) < VIDEO_WAIT_UNTIL and pending_videos():
                continue      # 아침 방송 영상이 아직 요약 중 — 조금 기다렸다가
            if kind == "kr_morning" and (now.hour, now.minute) < PRIORITY_WAIT_UNTIL and prio_waiting():
                continue      # v47: 위폴 아침 생방송(7시대 시작 · 9시쯤 끝남)이 요약될 때까지
            out.append(kind)
        elif kind == "kr_morning" and r["body"] and now.hour < LATE_UNTIL and r["tries"] < TRIES + 3 and not (_j(r["body"], {}) or {}).get("top_ok") and _top_done():
            try:              # v47: 위폴 방송 없이 먼저 쓴 날 — 요약이 들어오면 다시 쓴다 (신문은 추가판으로 받음)
                if (now - datetime.strptime(r["updated_at"], "%Y-%m-%d %H:%M:%S")).total_seconds() > 5 * 60:
                    out.append(kind)
            except ValueError:
                pass
        elif not r["body"] and r["tries"] < TRIES:
            try:
                if (now - datetime.strptime(r["updated_at"], "%Y-%m-%d %H:%M:%S")).total_seconds() > RETRY_MIN * 60:
                    out.append(kind)
            except ValueError:
                pass
    return out


def _open_today() -> bool:
    try:
        from app.modules.finance import closes
        return closes.is_kr_trading_day()
    except Exception:   # noqa: BLE001
        return True


def due() -> bool:
    if STATE["running"] or news.STATE["running"] or narrative.STATE["running"] or not _open_today():   # v48: 휴장일에는 사전 정리도 쉼 (신문을 안 내므로)
        return False
    return bool(_todo(_kst()))


def waiting() -> bool:
    """신문이 기다려야 하나: 정리가 돌고 있거나, 쓸 갈래가 남았거나, 아침 방송 영상 요약을 기다리는 중."""
    now = _kst()
    if not _open_today():
        return False
    if STATE["running"] or _todo(now):
        return True
    day = now.strftime("%Y-%m-%d")
    have = {r["kind"] for r in _q("SELECT kind FROM fin_briefing WHERE day = ?", (day,))}
    hm = (now.hour, now.minute)
    if "kr_morning" not in have and hm >= KINDS["kr_morning"]["at"] and hm < PRIORITY_WAIT_UNTIL and prio_waiting():
        return True       # v47: 위폴 아침 생방송 요약을 기다리는 중
    return "kr_morning" not in have and hm >= KINDS["kr_morning"]["at"] and hm < VIDEO_WAIT_UNTIL and pending_videos() > 0


def run(force: bool = False, kinds: Optional[list[str]] = None) -> dict:
    if not _lock.acquire(blocking=False):
        raise FinanceError("아침 사전 정리를 이미 하는 중입니다")
    try:
        STATE.update(running=True, error=None, progress=None)
        todo = [k for k in (kinds or _todo(_kst(), force)) if k in KINDS]
        done = []
        for i, kind in enumerate(todo, 1):
            STATE["progress"] = f"{i}/{len(todo)} {KINDS[kind]['label']} 정리 중"
            done.append(make(kind))
        return {"done": done}
    except Exception as e:
        STATE["error"] = f"{type(e).__name__}: {e}"
        raise
    finally:
        STATE.update(running=False, progress=None)
        _lock.release()


def run_background(force: bool = False, kinds: Optional[list[str]] = None) -> None:
    if STATE["running"]:
        raise FinanceError("아침 사전 정리를 이미 하는 중입니다")

    def go():
        try:
            run(force, kinds)
        except Exception:   # noqa: BLE001 — STATE 에 남음
            pass
    threading.Thread(target=go, name="fin-briefing", daemon=True).start()


# ---------------------------------------------------------------- 읽기

def today(day: Optional[str] = None) -> dict:
    """그날의 정리본 — {kind: {label, body, sources, model, error, updated_at}} (신문 재료 · 화면)."""
    day = day or _kst().strftime("%Y-%m-%d")
    out = {}
    for r in _q("SELECT * FROM fin_briefing WHERE day = ?", (day,)):
        out[r["kind"]] = {"label": KINDS.get(r["kind"], {}).get("label", r["kind"]), "body": _j(r["body"], None), "sources": _j(r["sources"], []),
                          "model": r["model"], "error": r["error"], "tries": r["tries"], "updated_at": r["updated_at"]}
    return out


def view(day: Optional[str] = None) -> dict:
    return {"day": day or _kst().strftime("%Y-%m-%d"), "items": today(day), "state": dict(STATE), "pending_videos": pending_videos(), "prio_waiting": prio_waiting(),
            "kinds": {k: {"label": v["label"], "prefer": v["prefer"], "at": f"{v['at'][0]:02d}:{v['at'][1]:02d}"} for k, v in KINDS.items()}}
