"""아침 신문 (v44, 병철 요청 2026-11-11 '매일 추합된 정보들 — 기업에 관한 것이든지, 섹터에 관한 것이든지, 거시경제에 관한 것이든지 —
신문처럼 쭉 읽기 편하게 매일 아침 9시에 그 이전까지의 정보 종합해서 만들어줘').

무엇을: 매일 아침 9시(한국 시각)에 한 호. 지난 호를 낸 뒤부터 9시까지 orchestra 가 모은 것을 한 장으로 엮는다.
  재료(data) — 계산·조회만, LLM 없이 모음:
    시세판   : 미국 주요 지수 종가(store.index_quotes) · 시장 지표(markets.overview — 코스피·환율·금리·유가·금·VIX) · 내 계좌 하루 등락률(금액은 넣지 않음)
    기업     : 보유 종목마다 지난 거래일 등락·지수 대비(news._sessions) · 그날 한 줄 요약 · 핵심 호재·악재(주가를 움직였다고 평가된 것, news.key=1)
               · 그 사이 새로 들어온 호재·악재(강한 것부터 4개씩) · 재탕으로 뺀 수 · 다음 실적 발표일(fin_estimates)
    섹터     : 그 사이 적히거나 고쳐진 내러티브 기록(narrative.recent) + 섹터 ETF 5·20거래일 수익률
    거시경제 : 분야별 주간 정리의 한 줄(macro_briefs 최신) · 그 사이 들어온 공식 자료·리포트(macro_items) · 다음에 볼 것(watch 중 날짜가 가까운 것)
    그 밖    : 그 사이 정리된 금융 유튜브 요약(yt_notes) · 새 애널리스트 견해(fin_views)
  기사(story) — 무료 LLM 한 번(news.py 와 같은 통로)이 재료만 보고 쓴다: 1면 머리기사 · 오늘 한 줄 · 종목별 기사 · 섹터 기사 · 거시경제 기사 · 오늘 볼 것.
    쓰는 법: 낯선 말은 처음 나올 때 풀고, '무슨 일 → 왜 중요한가(개념) → 내 종목·섹터·거시가 어떻게 이어지나(큰 그림)' 순서. 재료에 없는 사실·숫자 금지, 사라·팔라 금지.
    LLM 이 모두 막히면 재료만으로 낸다(화면은 재료를 그대로 신문 틀에 앉힘) → 45분 뒤부터 기사만 다시 쓴다(4번까지). 재료는 처음 낸 그대로(9시까지의 정보).
언제: scheduler 가 9시에 맞춰 깨움. 그때 호재·악재 정리(7시)·내러티브 살피기(8시)가 아직 돌고 있거나 밀려 있으면 끝나기를 45분까지 기다린다.
  노트북이 9시에 꺼져 있었으면 켜진 뒤 처음 확인 때 낸다 — 그 호의 '마감'은 실제로 만든 시각으로 적는다.
표 fin_paper(하루 한 줄: data · story). 400일 둔다. 화면 금융 ① 아침 신문(fin_paper.js). [다시 만들기] = 지금까지의 정보로 그날 호를 새로.
규칙: 사라·팔라 없음. 결정(kind=결정) 기록 없음. 계좌 금액·수량은 재료에도 LLM 에도 넣지 않는다(등락률·비중 순서만). MCP 도구 없음(계좌 종목이 담김).
"""
from __future__ import annotations

import json
import re
import threading
from datetime import datetime, timedelta
from typing import Optional

from app.core.db import get_conn
from app.modules.finance import narrative, news
from app.modules.finance import portfolio as P
from app.modules.finance.collect import FinanceError

PAPER_HOUR = 9
WAIT_MIN = 45              # 9시에 모으기가 아직 돌고 있으면 기다리는 최대 분
STORY_RETRY_MIN = 45
STORY_TRIES = 4
KEEP_DAYS = 400
MARKET_IDS = ("KOSPI", "KOSDAQ", "VIX", "USDKRW", "DXY", "US2Y", "US10Y", "US10Y2Y", "WTI", "BRENT")   # 금·구리·반도체 지수는 ETF 값으로 대신 받는 날이 있어(값의 크기가 달라 오해) 뺌
NOT_ADVICE = ("이 신문은 orchestra 가 모은 자료를 무료 LLM 이 엮은 것입니다. 사거나 팔라는 뜻이 아니며, 기사 제목·요약만 보고 쓴 것이라 틀릴 수 있습니다 — "
              "중요한 것은 근거 링크로 확인하세요.")

SCHEMA = """
CREATE TABLE IF NOT EXISTS fin_paper (
    day        TEXT PRIMARY KEY,           -- 한국 날짜 (그날 아침 호)
    cutoff     TEXT NOT NULL,              -- 마감 — 이 시각까지의 정보 (YYYY-MM-DD HH:MM:SS)
    since      TEXT NOT NULL,              -- 지난 호 마감 (이 뒤에 들어온 것이 '새 소식')
    data       TEXT NOT NULL,              -- 재료 (JSON)
    story      TEXT,                       -- LLM 이 쓴 기사 (JSON) — 못 썼으면 NULL
    model      TEXT,
    error      TEXT,
    tries      INTEGER NOT NULL DEFAULT 0, -- 기사 쓰기 시도 횟수
    made_at    TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
"""

_lock = threading.Lock()
STATE = {"running": False, "progress": None, "error": None}
_wait_since: Optional[datetime] = None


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


def _has(table: str) -> bool:
    return bool(_q("SELECT name FROM sqlite_master WHERE name = ?", (table,)))


_kst, _now, _clean, _j = news._kst, news._now, news._clean, narrative._j


# ---------------------------------------------------------------- 재료 모으기 (LLM 없이)

def _board() -> dict:
    from app.modules.finance import markets, store
    out = {"indices": [], "markets": []}
    try:
        for i in store.index_quotes(spark_days=1)["indices"]:
            if i.get("close") is not None:
                out["indices"].append({"name": i["name"], "close": i["close"], "change_pct": i.get("change_pct"), "date": i.get("date"),
                                       "month_pct": i.get("month_pct"), "ytd_pct": i.get("ytd_pct"), "estimated": bool(i.get("estimated"))})
    except Exception as e:   # noqa: BLE001 — 시세판 한 칸이 비어도 신문은 낸다
        out["error"] = f"지수: {type(e).__name__} {e}"[:160]
    try:
        by = {m["id"]: m for m in markets.overview(n=2)["items"]}
        for mid in MARKET_IDS:
            m = by.get(mid)
            if m and m.get("close") is not None:
                out["markets"].append({"id": mid, "name": m["name"], "group": m["group"], "unit": m.get("unit"), "rate": bool(m.get("rate")),
                                       "close": m["close"], "change": m.get("change"), "change_pct": m.get("change_pct"), "date": m.get("date")})
    except Exception as e:   # noqa: BLE001
        out["error"] = (out.get("error", "") + f" 시장 지표: {type(e).__name__} {e}")[:300]
    return out


def _companies(since: str, cutoff: str) -> tuple[list[dict], dict]:
    snap = P.latest_snapshot() or {}
    by_sym = {str(it.get("symbol") or "").upper(): it for it in snap.get("items") or []}
    summ = snap.get("summary") or {}
    port = {"day_rate": summ.get("day_rate"), "pl_rate": summ.get("pl_rate"), "taken_at": snap.get("taken_at"), "n": summ.get("n")}
    today = cutoff[:10]
    out = []
    for h in news.holdings():
        it = by_sym.get(h["symbol"]) or {}
        row = {"symbol": h["symbol"], "name": h["name"], "market": h["market"], "etf": h["etf"], "day_rate": it.get("day_rate"), "weight": it.get("weight")}
        try:
            sess = news._sessions(h["symbol"], h["market"], 5, fetch=False)
        except Exception:   # noqa: BLE001
            sess = []
        row["sessions"] = [{"date": s["date"], "close": s["close"], "move": s["move"], "excess": s["excess"], "big": s["big"]} for s in sess]
        if h["etf"]:
            out.append(row)
            continue
        fresh = _q("SELECT id, title, title_ko, url, source, publisher, published, tone, strength, topic, why FROM fin_news WHERE symbol = ? AND seen_at > ? AND seen_at <= ? "
                   "AND tone IN ('호재','악재') AND same_as IS NULL ORDER BY COALESCE(strength, 0) DESC, published DESC", (h["symbol"], since, cutoff))
        row["good"] = [r for r in fresh if r["tone"] == "호재"][:4]
        row["bad"] = [r for r in fresh if r["tone"] == "악재"][:4]
        row["n_good"], row["n_bad"] = sum(r["tone"] == "호재" for r in fresh), sum(r["tone"] == "악재" for r in fresh)
        cnt = {r["tone"]: r["n"] for r in _q("SELECT tone, COUNT(*) n FROM fin_news WHERE symbol = ? AND seen_at > ? AND seen_at <= ? GROUP BY tone", (h["symbol"], since, cutoff))}
        row["n_repeat"], row["n_unsorted"] = cnt.get("재탕", 0), cnt.get("미분류", 0)
        hd = _q("SELECT day, headline FROM fin_news_days WHERE symbol = ? AND day >= ? AND headline IS NOT NULL ORDER BY day DESC LIMIT 1", (h["symbol"], since[:10]))
        row["headline"] = hd[0]["headline"] if hd else None
        keys = _q("SELECT id, title, title_ko, url, publisher, published, tone, strength, topic, why, key_why, key_by, tday, move, excess FROM fin_news "
                  "WHERE symbol = ? AND key = 1 AND key_at > ? AND key_at <= ? ORDER BY tday DESC, COALESCE(strength, 0) DESC", (h["symbol"], since, cutoff))
        row["key_good"] = [r for r in keys if r["tone"] == "호재"]
        row["key_bad"] = [r for r in keys if r["tone"] == "악재"]
        if _has("fin_estimates"):
            e = _q("SELECT announce_date, announce_time, stage FROM fin_estimates WHERE ticker = ? AND horizon = '분기' AND announce_date >= ? "
                   "ORDER BY announce_date LIMIT 1", (h["symbol"], today))
            if e:
                row["earnings"] = {"date": e[0]["announce_date"], "time": e[0]["announce_time"], "label": e[0]["stage"]}
        out.append(row)
    return out, port


def _macro(since: str, cutoff: str) -> dict:
    out = {"briefs": [], "items": [], "watch": []}
    today = cutoff[:10]
    if _has("macro_briefs"):
        seen = set()
        for r in _q("SELECT theme, week, headline, watch, created_at FROM macro_briefs WHERE week >= ? ORDER BY week DESC, id DESC",
                    ((_kst() - timedelta(days=45)).strftime("%Y-%m-%d"),)):
            if r["theme"] in seen:
                continue
            seen.add(r["theme"])
            out["briefs"].append({"theme": r["theme"], "week": r["week"], "headline": r["headline"], "new": r["created_at"] > since})
            for w in _j(r["watch"], []):
                when = str((w or {}).get("when") or "")
                if re.fullmatch(r"\d{4}-\d{2}-\d{2}", when) and today <= when <= (_kst() + timedelta(days=10)).strftime("%Y-%m-%d"):
                    out["watch"].append({"when": when, "what": w.get("what"), "why": w.get("why"), "theme": r["theme"]})
        out["watch"].sort(key=lambda w: w["when"])
    if _has("macro_items"):
        for r in _q("SELECT theme, kind, source, title, published, url, points FROM macro_items WHERE created_at > ? AND created_at <= ? ORDER BY id DESC LIMIT 12",
                    (since, cutoff)):
            out["items"].append({**r, "points": _clean(r["points"] or "", 320)})
    return out


def _extras(since: str, cutoff: str) -> dict:
    out = {"videos": [], "views": []}
    if _has("yt_notes"):
        for r in _q("SELECT title, title_ko, channel, one_line, url, done_at FROM yt_notes WHERE area = '금융' AND state = '완료' AND done_at > ? AND done_at <= ? "
                    "ORDER BY done_at DESC LIMIT 8", (since, cutoff)):
            out["videos"].append({"title": r["title_ko"] or r["title"], "channel": r["channel"], "one_line": _clean(r["one_line"] or "", 260), "url": r["url"], "done_at": r["done_at"]})
    if _has("fin_views"):
        for r in _q("SELECT scope, target, house, analyst, stance, summary, key_numbers, url, as_of FROM fin_views WHERE created_at > ? AND created_at <= ? "
                    "ORDER BY id DESC LIMIT 8", (since, cutoff)):
            out["views"].append({**r, "summary": _clean(r["summary"] or "", 300)})
    return out


def gather(since: str, cutoff: str) -> dict:
    comps, port = _companies(since, cutoff)
    board = _board()
    data = {"day": cutoff[:10], "cutoff": cutoff, "since": since, **board, "portfolio": port, "holdings": comps,
            "narratives": narrative.recent(since), "macro": _macro(since, cutoff), **_extras(since, cutoff)}
    cal = [{"date": h["earnings"]["date"], "what": f"{h['name']} 실적 발표 ({h['earnings'].get('label') or ''} {h['earnings'].get('time') or ''})".replace("( )", "").strip()}
           for h in comps if h.get("earnings") and h["earnings"]["date"] <= (_kst() + timedelta(days=14)).strftime("%Y-%m-%d")]
    cal += [{"date": w["when"], "what": f"{w['what']}" + (f" — {w['why']}" if w.get("why") else "")} for w in data["macro"]["watch"]]
    data["calendar"] = sorted(cal, key=lambda x: x["date"])
    data["counts"] = {"good": sum(h.get("n_good", 0) for h in comps), "bad": sum(h.get("n_bad", 0) for h in comps),
                      "repeat": sum(h.get("n_repeat", 0) for h in comps), "unsorted": sum(h.get("n_unsorted", 0) for h in comps),
                      "key": sum(len(h.get("key_good") or []) + len(h.get("key_bad") or []) for h in comps),
                      "narratives": sum(len(s["narratives"]) for s in data["narratives"]),
                      "macro_items": len(data["macro"]["items"]), "videos": len(data["videos"]), "views": len(data["views"])}
    return data


# ---------------------------------------------------------------- 기사 쓰기 (무료 LLM 한 번)

def _pc(v, unit="%") -> str:
    return "–" if v is None else f"{v:+.2f}{unit}"


def _brief(data: dict) -> str:
    """재료를 LLM 이 읽기 좋게 줄글로."""
    L = [f"[시세판 — 마감 {data['cutoff'][:16]}]"]
    L += [f"- {i['name']} {i['close']:,.2f} ({_pc(i['change_pct'])}, {i['date']} 종가" + (", 추정" if i.get("estimated") else "") + f") · 1개월 {_pc(i.get('month_pct'))}"
          for i in data["indices"]]
    for m in data["markets"]:
        ch = f"{m['change']:+.3f}%p" if m["rate"] and m.get("change") is not None else _pc(m.get("change_pct"))
        L.append(f"- {m['name']} {m['close']:,.2f}{'%' if m['rate'] else ''} ({ch}, {m['date']})")
    if data["portfolio"].get("day_rate") is not None:
        L.append(f"- 내 계좌 하루 등락률 {_pc(data['portfolio']['day_rate'])} (기록 {str(data['portfolio'].get('taken_at') or '')[:16]})")
    L.append("\n[보유 종목 — 지난 호 뒤 새로 들어온 것]")
    for h in data["holdings"]:
        s = (h.get("sessions") or [None])[-1]
        mv = f"지난 거래일({s['date']}) {_pc(s['move'])}" + (f", 지수 대비 {_pc(s['excess'], '%p')}" if s and s.get("excess") is not None else "") if s else "주가 자료 없음"
        if h["etf"]:
            L.append(f"■ {h['name']} ({h['symbol']}, ETF) — {mv}")
            continue
        L.append(f"■ {h['name']} ({h['symbol']}) — {mv} · 새 호재 {h['n_good']} · 새 악재 {h['n_bad']}" + (f" · 재탕이라 뺀 것 {h['n_repeat']}" if h.get("n_repeat") else "")
                 + (f" · 다음 실적 발표 {h['earnings']['date']}" if h.get("earnings") else ""))
        if h.get("headline"):
            L.append(f"  한 줄: {h['headline']}")
        for k in (h.get("key_good") or []) + (h.get("key_bad") or []):
            L.append(f"  ★핵심 {k['tone']} ({k['tday']} 주가 {_pc(k['move'])} 에 기여했다고 평가): {k['title_ko'] or k['title']} — {k.get('key_why') or k.get('why') or ''}")
        for x in (h.get("good") or []) + (h.get("bad") or []):
            L.append(f"  · {x['tone']}(강도 {x.get('strength') or 1}, {x.get('topic') or '기타'}): {x['title_ko'] or x['title']}" + (f" — {x['why']}" if x.get("why") else ""))
    L.append("\n[섹터 내러티브 — 지난 호 뒤 기록]")
    for s in data["narratives"]:
        em = s.get("etf_moves") or {}
        L.append(f"■ {s['name']} ({s['etf']}; 보유 {', '.join(s['holdings'])})" + (f" — ETF 5거래일 {_pc(em.get('d5'))} (S&P 500 {_pc(em.get('spy5'))})" if em else ""))
        for n in s["narratives"]:
            L.append(f"  · 「{n['name']}」 {n['stance']} · {n['trend']} · 열기 {n['heat']}: {n['today']}" + (f" (이야기: {(n['summary'] or '')[:140]})" if n.get("summary") else ""))
    if not data["narratives"]:
        L.append("(새 기록 없음)")
    L.append("\n[거시경제]")
    for b in data["macro"]["briefs"]:
        L.append(f"- 주간 정리 · {b['theme']} ({b['week']} 주{', 새로 씀' if b['new'] else ''}): {b['headline']}")
    for it in data["macro"]["items"]:
        L.append(f"- 새 자료 · {it['theme']} · {it['kind']} · {it['source']}: {it['title']} — {it['points']}")
    for w in data["macro"]["watch"]:
        L.append(f"- 다음에 볼 것 {w['when']}: {w['what']}" + (f" — {w['why']}" if w.get("why") else ""))
    if data["views"]:
        L.append("\n[새 애널리스트·기관 견해 — 주장]")
        L += [f"- {v['scope']} {v['target']} · {v.get('house') or ''} · {v.get('stance') or ''}: {v['summary'][:200]}" for v in data["views"]]
    if data["videos"]:
        L.append("\n[새로 정리된 금융 유튜브 — 영상 속 주장]")
        L += [f"- {v['channel'] or ''}: {v['title']} — {v['one_line'][:180]}" for v in data["videos"]]
    if data["calendar"]:
        L.append("\n[일정]")
        L += [f"- {c['date']}: {c['what']}" for c in data["calendar"]]
    return "\n".join(L)


def _prompt(data: dict) -> str:
    stocks = [h for h in data["holdings"] if not h["etf"]]
    return (
        "당신은 개인 투자자 한 사람을 위한 아침 신문의 편집자입니다. 아래 '재료'만으로 오늘 아침 신문 기사를 쓰세요. "
        f"오늘은 {data['day']} 이고, 마감은 {data['cutoff'][11:16]} (한국 시각) — 그때까지 모인 정보입니다.\n"
        "읽는 사람: 통계학과 대학생, 보험·금융에 관심. 금융 용어는 알지만 낯선 말(예: capex, RPO, 가이던스)은 처음 나올 때 괄호로 짧게 풀어 주세요.\n"
        "쓰는 법:\n"
        "- 신문 기사체의 쉬운 한국어. 한 기사 안에서 '무슨 일이 있었나 → 왜 중요한가(개념을 풀어서) → 그래서 내 종목·섹터·거시가 어떻게 이어지나(큰 그림)' 순서로 차근차근.\n"
        "- 재료에 없는 사실·숫자를 지어내지 마세요. 숫자는 재료에 있는 그대로. 기사·영상·애널리스트의 말은 '주장'으로(…라고 전했다, …라는 평가), 주가·지표 숫자는 사실로.\n"
        "- '사라·팔라·매수 추천·비중을 늘려라' 같은 말은 쓰지 않습니다. 대신 '다음에 확인할 것'을 적습니다.\n"
        "- 새 소식이 없는 종목은 지난 거래일 주가만 한 문장으로. 억지로 길게 쓰지 마세요.\n"
        "- 시세판 숫자 옆의 날짜를 보세요. 며칠 지난 값(마감일보다 2거래일 넘게 오래된 것)은 쓰지 않거나 '○일 기준'이라고 밝히세요. 주간 정리는 그 주를 밝히세요.\n"
        "쓸 것:\n"
        "- headline: 1면 머리기사 제목 (30자 안팎, 오늘 가장 중요한 한 가지 — 내 종목·섹터·거시 중에서)\n"
        "- lead: 1면 머리기사 본문 5~7문장. 오늘 재료 전체를 꿰는 큰 그림 — 시장이 어땠고, 내 종목에 무슨 일이 있었고, 어떤 이야기(내러티브)가 돌고, 거시 환경은 어떤지.\n"
        "- one_line: 바쁜 날 이것만 읽어도 되는 한 문장\n"
        f"- companies: 보유 종목마다 하나씩({', '.join(h['symbol'] for h in stocks)}) — symbol, title(20자 안팎), body(2~4문장: 지난 거래일 주가 → 핵심 호재·악재와 새 소식 → 확인할 것)\n"
        "- sectors: 재료에 내러티브 기록이 있는 섹터마다 하나씩 — etf, title, body(2~4문장: 어떤 이야기가 도는지, 방향이 좋아졌는지 나빠졌는지, 내 종목과 어떻게 닿는지). 기록이 없으면 빈 목록\n"
        "- macro: title, body(4~6문장: 지수·금리·환율·유가 숫자 → 주간 정리·새 자료가 말하는 것 → 내 종목에 닿는 길). 재료가 시세판뿐이면 숫자 중심으로 짧게\n"
        "- watch: 오늘·이번 주에 확인할 것 2~5개 (각 한 문장, 날짜가 있으면 날짜부터)\n\n"
        "===== 재료 =====\n" + _brief(data) + "\n===== 끝 =====\n\n"
        'JSON 으로만 답하세요: {"headline": "...", "lead": "...", "one_line": "...", "companies": [{"symbol": "MSFT", "title": "...", "body": "..."}], '
        '"sectors": [{"etf": "XLK", "title": "...", "body": "..."}], "macro": {"title": "...", "body": "..."}, "watch": ["..."]}'
    )


_ADVICE = re.compile(r"(매수|매도)\s*(추천|권유|하세요|하라)|사세요|파세요|비중을?\s*(늘리|줄이)(세요|라)")


def _txt(v, n: int) -> str:
    s = re.sub(r"[ \t]+", " ", str(v or "")).strip()[:n]
    return "" if _ADVICE.search(s) else s


def write_story(data: dict) -> tuple[Optional[dict], Optional[str], Optional[str]]:
    """→ (기사, 모델, 오류)."""
    from app.modules.youtube import textllm
    try:
        body, use = textllm.text_llm(_prompt(data), max_tokens=7000, use_gemini=True)
    except Exception as e:   # noqa: BLE001 — 모두 막힘 → 재료만으로 낸다
        return None, None, f"기사를 쓰지 못했습니다(무료 LLM 이 막힘) — 재료만 실었습니다. {str(e)[:200]}"
    if not isinstance(body, dict) or not _txt(body.get("lead"), 2000):
        return None, (use or {}).get("model"), "LLM 이 빈 답을 줬습니다 — 재료만 실었습니다."
    syms = {h["symbol"] for h in data["holdings"]}
    etfs = {s["etf"] for s in data["narratives"]}
    story = {"headline": _txt(body.get("headline"), 80), "lead": _txt(body.get("lead"), 2000), "one_line": _txt(body.get("one_line"), 300),
             "companies": [], "sectors": [], "macro": None, "watch": []}
    for c in body.get("companies") or []:
        if isinstance(c, dict) and str(c.get("symbol") or "").upper() in syms and _txt(c.get("body"), 1200):
            story["companies"].append({"symbol": str(c["symbol"]).upper(), "title": _txt(c.get("title"), 60), "body": _txt(c.get("body"), 1200)})
    for s in body.get("sectors") or []:
        if isinstance(s, dict) and str(s.get("etf") or "").upper() in etfs and _txt(s.get("body"), 1200):
            story["sectors"].append({"etf": str(s["etf"]).upper(), "title": _txt(s.get("title"), 60), "body": _txt(s.get("body"), 1200)})
    m = body.get("macro")
    if isinstance(m, dict) and _txt(m.get("body"), 1800):
        story["macro"] = {"title": _txt(m.get("title"), 60), "body": _txt(m.get("body"), 1800)}
    story["watch"] = [w for w in (_txt(w, 240) for w in (body.get("watch") or [])[:6]) if w]
    return story, (use or {}).get("model"), None


# ---------------------------------------------------------------- 한 호 내기

def build(force: bool = False) -> dict:
    """오늘 호를 낸다. 이미 있으면 기사만 다시 쓴다(재료는 처음 낸 그대로). force = 지금까지의 정보로 재료부터 새로."""
    if not _lock.acquire(blocking=False):
        raise FinanceError("아침 신문을 이미 만드는 중입니다")
    try:
        STATE.update(running=True, error=None, progress="재료 모으는 중")
        now = _kst()
        day, cutoff = now.strftime("%Y-%m-%d"), now.strftime("%Y-%m-%d %H:%M:%S")
        old = _q("SELECT * FROM fin_paper WHERE day = ?", (day,))
        if old and not force:
            data, tries, made = _j(old[0]["data"], {}), old[0]["tries"], old[0]["made_at"]
            cutoff, since = old[0]["cutoff"], old[0]["since"]
        else:
            prev = _q("SELECT cutoff FROM fin_paper WHERE day < ? ORDER BY day DESC LIMIT 1", (day,))
            floor = (now - timedelta(days=4)).strftime("%Y-%m-%d %H:%M:%S")
            since = max(prev[0]["cutoff"], floor) if prev else (now - timedelta(hours=24)).strftime("%Y-%m-%d %H:%M:%S")
            data, tries, made = gather(since, cutoff), 0, _now()
        STATE["progress"] = "기사 쓰는 중 (무료 LLM)"
        story, model, err = write_story(data)
        c = _conn()
        try:
            with c:
                c.execute("INSERT INTO fin_paper (day, cutoff, since, data, story, model, error, tries, made_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?) "
                          "ON CONFLICT(day) DO UPDATE SET cutoff = excluded.cutoff, since = excluded.since, data = excluded.data, "
                          "story = COALESCE(excluded.story, fin_paper.story), model = COALESCE(excluded.model, fin_paper.model), error = excluded.error, "
                          "tries = excluded.tries, made_at = excluded.made_at, updated_at = excluded.updated_at",
                          (day, cutoff, since, json.dumps(data, ensure_ascii=False), json.dumps(story, ensure_ascii=False) if story else None, model, err,
                           tries + 1, made, _now()))
                c.execute("DELETE FROM fin_paper WHERE day < date('now', ?)", (f"-{KEEP_DAYS} days",))
        finally:
            c.close()
        return {"day": day, "cutoff": cutoff, "story": bool(story), "model": model, "error": err, "counts": data.get("counts")}
    except Exception as e:
        STATE["error"] = f"{type(e).__name__}: {e}"
        raise
    finally:
        STATE.update(running=False, progress=None)
        _lock.release()


def run_background(force: bool = False) -> None:
    if STATE["running"]:
        raise FinanceError("아침 신문을 이미 만드는 중입니다")

    def go():
        try:
            build(force)
        except Exception:   # noqa: BLE001 — STATE 에 남음
            pass
    threading.Thread(target=go, name="fin-paper", daemon=True).start()


def due() -> bool:
    global _wait_since
    if STATE["running"]:
        return False
    now = _kst()
    if now.hour < PAPER_HOUR:
        _wait_since = None
        return False
    row = _q("SELECT story, tries, updated_at FROM fin_paper WHERE day = ?", (now.strftime("%Y-%m-%d"),))
    if not row:
        # 호재·악재 정리(7시)·내러티브 살피기(8시)가 돌고 있거나 밀려 있으면 끝나기를 기다린다 (WAIT_MIN 분까지)
        busy = news.STATE["running"] or narrative.STATE["running"]
        try:
            busy = busy or news.due() or narrative.due()
        except Exception:   # noqa: BLE001
            pass
        if busy:
            _wait_since = _wait_since or now
            if (now - _wait_since).total_seconds() < WAIT_MIN * 60:
                return False
        _wait_since = None
        return True
    r = row[0]
    if r["story"] or r["tries"] >= STORY_TRIES or news.STATE["running"] or narrative.STATE["running"]:
        return False
    try:   # 기사를 못 썼으면 45분 뒤부터 다시 (재료는 그대로)
        return (now - datetime.strptime(r["updated_at"], "%Y-%m-%d %H:%M:%S")).total_seconds() > STORY_RETRY_MIN * 60
    except ValueError:
        return False


def seconds_to_next() -> float:
    """다음 9시까지 남은 초 (scheduler 가 그때 맞춰 깨려고)."""
    now = _kst()
    t = now.replace(hour=PAPER_HOUR, minute=0, second=20, microsecond=0)
    if t <= now:
        t += timedelta(days=1)
    return (t - now).total_seconds()


def waiting() -> bool:
    """9시는 지났는데 오늘 호가 아직 없다(모으기가 끝나기를 기다리는 중) — scheduler 가 자주 확인하려고."""
    now = _kst()
    return now.hour >= PAPER_HOUR and not STATE["running"] and not _q("SELECT 1 FROM fin_paper WHERE day = ?", (now.strftime("%Y-%m-%d"),))


# ---------------------------------------------------------------- 읽기 (화면)

def view(day: Optional[str] = None) -> dict:
    days = [r["day"] for r in _q("SELECT day FROM fin_paper ORDER BY day DESC LIMIT 120")]
    row = _q("SELECT * FROM fin_paper WHERE day = ?", (day,)) if day else _q("SELECT * FROM fin_paper ORDER BY day DESC LIMIT 1")
    out = {"days": days, "state": dict(STATE), "hour": PAPER_HOUR, "not_advice": NOT_ADVICE, "today": _kst().strftime("%Y-%m-%d"), "paper": None}
    if row:
        r = row[0]
        out["paper"] = {"day": r["day"], "cutoff": r["cutoff"], "since": r["since"], "data": _j(r["data"], {}), "story": _j(r["story"], None),
                        "model": r["model"], "error": r["error"], "tries": r["tries"], "made_at": r["made_at"], "updated_at": r["updated_at"],
                        "edition": _q("SELECT COUNT(*) n FROM fin_paper WHERE day <= ?", (r["day"],))[0]["n"]}
    return out
