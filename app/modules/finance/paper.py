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
v68 (2026-12-04): 신문 시각은 MORNING_PAPER_TIME(기본 11:00) · 면마다 Vertex Gemini 4 Neon → 3.1 Pro → 무료 통로 · 장표 브리핑(desk 면)과 기사마다 [장표 근거 박스]
  · '말말말'은 신문에서 빼고 '밤 사이 애널리스트 & 금융전문가 의견' 표로 — 세부는 paper_desk.py · docs/modules/finance.md v68.
규칙: 사라·팔라 없음. 결정(kind=결정) 기록 없음. 계좌 금액·수량은 재료에도 LLM 에도 넣지 않는다(등락률·비중 순서만). MCP 도구 없음(계좌 종목이 담김).
"""
from __future__ import annotations

import json
import re
import threading
from datetime import datetime, timedelta
from typing import Optional

from app.core.db import get_conn
from app.modules.finance import briefing, closes, heatmap, narrative, news, paper_desk
from app.modules.finance import portfolio as P
from app.modules.finance.collect import FinanceError

PAPER_HOUR = paper_desk.paper_time()[0]   # v68: MORNING_PAPER_TIME (기본 11:00) — 판단은 paper_desk.paper_time() 을 그때그때 읽음
WAIT_MIN = 80              # 9시에 모으기가 아직 돌고 있으면 기다리는 최대 분 (v47: 위폴 아침 생방송 요약을 10:15 까지 기다리느라 75 → 80)
SUPPLEMENT_UNTIL = 15      # v47: 위폴 아침 방송 요약이 신문보다 늦게 들어오면 이 시각 전까지는 '추가판'으로 방송가·경제면을 다시 쓴다
STORY_RETRY_MIN = 45
STORY_TRIES = 4
OFFLINE_RETRY_MIN = 10     # v53: 인터넷이 끊겨 기사·재료를 못 만들었으면 연결이 돌아온 뒤 이 간격으로 재료부터 다시
OFFLINE_REBUILDS = 6       #      그렇게 다시 만드는 최대 횟수 (STORY_TRIES 에 더해)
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
CREATE TABLE IF NOT EXISTS fin_paper_pics (   -- v45: 신문에 실을 그림 검사 (금융·통계 장표만, 사람이 나온 화면은 안 됨) — 한 번 본 그림은 다시 묻지 않는다
    src        TEXT NOT NULL,              -- yt(유튜브 장표 yt_charts.id) · macro(공식 기관 그림 macro_items.id)
    ref        INTEGER NOT NULL,
    ok         INTEGER NOT NULL,           -- 1 = 실어도 됨
    why        TEXT, model TEXT, checked_at TEXT NOT NULL,
    PRIMARY KEY (src, ref)
);
"""

_lock = threading.Lock()
STATE = {"running": False, "progress": None, "error": None}
_wait_since: Optional[datetime] = None
_force_next = False        # v53: due() 가 '재료부터 다시'로 판단했을 때 run_background 가 force 로 돎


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
    """v45: 모두 끝난 지난 거래일 종가 (closes.board — 미국 것은 지난 미국 장, 한국 것은 지난 한국 장)."""
    try:
        return closes.board()
    except Exception as e:   # noqa: BLE001 — 시세판이 비어도 신문은 낸다
        return {"indices": [], "markets": [], "late": [], "errors": [f"시세판: {type(e).__name__} {e}"[:200]], "ref_us": None, "ref_kr": None}


def _companies(since: str, cutoff: str) -> tuple[list[dict], dict]:
    today = cutoff[:10]
    hs = news.holdings()
    sessions = {}
    for h in hs:   # v45: 지난 거래일 종가가 들어와 있게 일봉을 먼저 받는다 (막히면 있는 것으로)
        try:
            sessions[h["symbol"]] = news._sessions(h["symbol"], h["market"], 5, fetch=True)
        except Exception:   # noqa: BLE001
            try:
                sessions[h["symbol"]] = news._sessions(h["symbol"], h["market"], 5, fetch=False)
            except Exception:   # noqa: BLE001
                sessions[h["symbol"]] = []
    try:   # v46: 토스가 지난 거래일 봉을 못 준 종목(가끔 401)은 Yahoo 일봉으로 메운다 — 계좌 기준일이 종목마다 달라지지 않게
        ref_us = closes.refs()["us"]
        for h in hs:
            got = sessions.get(h["symbol"]) or []
            if h["market"] != "KR" and ref_us and (not got or got[-1]["date"] < ref_us):
                alt = closes.yahoo_sessions(h["symbol"])
                if alt and (not got or alt[-1]["date"] > got[-1]["date"]):
                    sessions[h["symbol"]] = alt
    except Exception:   # noqa: BLE001
        pass
    port, per = closes.account(sessions)   # 내 계좌 — 지난 거래일 종가 기준 (금액·수량 없이 비율만)
    out = []
    for h in hs:
        pc = per.get(h["symbol"]) or {}
        row = {"symbol": h["symbol"], "name": h["name"], "market": h["market"], "etf": h["etf"], "day_rate": pc.get("move"), "weight": pc.get("weight"),
               "pl_rate": pc.get("pl_rate")}
        sess = sessions.get(h["symbol"]) or []
        row["sessions"] = [{"date": s["date"], "close": s["close"], "move": s["move"], "excess": s["excess"], "big": s["big"]} for s in sess]
        if h["etf"]:
            out.append(row)
            continue
        fresh = _q("SELECT id, title, title_ko, url, source, publisher, published, tone, strength, topic, why FROM fin_news WHERE symbol = ? AND seen_at > ? AND seen_at <= ? "
                   "AND tone IN ('호재','악재') AND same_as IS NULL ORDER BY COALESCE(strength, 0) DESC, published DESC", (h["symbol"], since, cutoff))
        row["good"] = [r for r in fresh if r["tone"] == "호재"][:6]
        row["bad"] = [r for r in fresh if r["tone"] == "악재"][:6]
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
        for r in _q("SELECT id, title, title_ko, channel, one_line, url, done_at FROM yt_notes WHERE area = '금융' AND state = '완료' AND done_at > ? AND done_at <= ? "
                    "ORDER BY done_at DESC LIMIT 8", (since, cutoff)):
            out["videos"].append({"title": r["title_ko"] or r["title"], "channel": r["channel"], "one_line": _clean(r["one_line"] or "", 260), "url": r["url"],
                                  "done_at": r["done_at"], "note_id": r["id"]})
        try:   # v51.1: 신문에 넣기 직전 금융 렌즈 마무리(사전 정리가 이미 돌렸으면 바로 지나감) + 렌즈 핵심을 자료에
            from app.modules.youtube import lenses as YL
            YL.run_now([v["note_id"] for v in out["videos"][:4]], "금융", budget_s=180, max_n=2)
            for v in out["videos"]:
                v["lens"] = YL.fin_brief(v["note_id"])
        except Exception:   # noqa: BLE001
            pass
    if _has("fin_views"):
        for r in _q("SELECT scope, target, house, analyst, stance, summary, key_numbers, url, as_of FROM fin_views WHERE created_at > ? AND created_at <= ? "
                    "ORDER BY id DESC LIMIT 8", (since, cutoff)):
            out["views"].append({**r, "summary": _clean(r["summary"] or "", 300)})
    return out


# ---------------------------------------------------------------- 그림 (v45 — 금융·통계 장표만)

PIC_TYPES_NO = ("슬라이드 글", "기타", "지도", "")   # 글만 있는 화면·지도는 싣지 않는다
PIC_MAX = 4                 # 한 호에 싣는 바깥 그림(유튜브 장표·기관 그림) 수
PIC_CHECK_MAX = 8           # 한 번에 새로 검사하는 그림 수
PIC_PROMPT = ("이 그림을 신문에 실어도 되는지 판정하세요. 실을 수 있는 것은 '금융·경제 데이터 장표'뿐입니다 — 그래프(선·막대·산점도), 통계 표, 수치 도표.\n"
              "- is_chart: 화면의 대부분이 그래프·표·통계 수치인가 (true/false). 글만 있는 슬라이드, 로고, 방송 화면, 풍경·제품 사진은 false.\n"
              "- person: 사람이 보이는가 (true/false) — 얼굴·상반신·진행자·출연자, 구석의 작은 화면 속 사람, 인물 사진·일러스트 모두 true.\n"
              "- why: 한 문장.\n"
              'JSON 으로만: {"is_chart": true, "person": false, "why": ""}')


def _pic_ok(src: str, ref: int, path) -> Optional[bool]:
    """그림 한 장 검사 (Gemini 가 그림을 봄, 결과는 fin_paper_pics 에 남겨 다시 묻지 않음). 검사를 못 했으면 None — 그 그림은 싣지 않는다."""
    old = _q("SELECT ok FROM fin_paper_pics WHERE src = ? AND ref = ?", (src, ref))
    if old:
        return bool(old[0]["ok"])
    try:
        from app.modules.youtube import charts as YC, store as YS
        if YS.hold_others():   # v47: 아침 우선 채널(위폴) 몫을 지키는 동안은 새 그림 검사를 미룸 (Gemini 요청을 아낌) — 이번 호에는 안 실림
            return None
        raw, use = YS.gemini([{"inline_data": {"mime_type": "image/jpeg", "data": YC._b64(path, 960)}}, {"text": PIC_PROMPT}],
                             low_res=False, max_tokens=600, timeout=120)
    except Exception:   # noqa: BLE001 — 한도·오류 → 이번 호에는 싣지 않음, 다음에 다시 검사
        return None
    if not isinstance(raw, dict) or "is_chart" not in raw:
        return None
    ok = bool(raw.get("is_chart")) and not bool(raw.get("person"))
    c = _conn()
    try:
        with c:
            c.execute("INSERT OR REPLACE INTO fin_paper_pics (src, ref, ok, why, model, checked_at) VALUES (?,?,?,?,?,?)",
                      (src, ref, int(ok), _clean(str(raw.get("why") or ""), 200), (use or {}).get("model"), _now()))
    finally:
        c.close()
    return ok


def _own_figures(data: dict) -> list[dict]:
    """orchestra 가 가진 숫자로 직접 그리는 장표 (화면이 SVG 로 그림 — 늘 실을 수 있음)."""
    figs = []
    mv = [{"label": h["name"], "value": s["move"], "date": s["date"]} for h in data["holdings"] for s in [(h.get("sessions") or [None])[-1]] if s]
    if mv:
        d = max(x["date"] for x in mv)
        figs.append({"id": "own:moves", "kind": "own", "type": "bars", "title": f"내 종목 {d[5:].replace('-', '/')} 종가 등락률", "unit": "%",
                     "series": [{"label": x["label"], "value": x["value"]} for x in mv if x["date"] == d],
                     "what": "보유 종목의 지난 거래일 하루 등락률", "source": "orchestra · 토스증권 일봉"})
    try:
        from app.modules.finance import store
        lines = []
        for i in store.index_quotes(spark_days=60)["indices"]:
            sp = [v for v in (i.get("spark") or []) if v]
            if len(sp) >= 20 and i["name"] in ("S&P 500", "나스닥 종합"):
                lines.append({"label": i["name"], "values": [round(v / sp[0] * 100, 2) for v in sp], "last": i.get("date")})
        if lines:
            figs.append({"id": "own:index", "kind": "own", "type": "lines", "title": "S&P 500 · 나스닥 최근 60거래일 (첫날 = 100)", "unit": "",
                         "series": lines, "what": "두 지수의 최근 60거래일 흐름을 첫날 100 으로 맞춰 견줌", "source": "orchestra · FRED"})
    except Exception:   # noqa: BLE001
        pass
    sec = [{"label": s["name"], "value": s["etf_moves"]["d20"], "base": s["etf_moves"].get("spy20")} for s in data.get("narratives") or []
           if (s.get("etf_moves") or {}).get("d20") is not None]
    if sec:
        figs.append({"id": "own:sectors", "kind": "own", "type": "bars", "title": "내 종목 섹터 ETF 20거래일 수익률", "unit": "%",
                     "series": [{"label": x["label"], "value": x["value"]} for x in sec] + ([{"label": "S&P 500", "value": sec[0]["base"], "ref": True}] if sec[0]["base"] is not None else []),
                     "what": "보유 종목이 속한 섹터 ETF 의 최근 20거래일 수익률과 S&P 500", "source": "orchestra · 토스증권 일봉"})
    return figs


def figures(data: dict, since: str, cutoff: str) -> list[dict]:
    """이번 호에 실을 수 있는 그림. 직접 그리는 장표 + (검사를 통과한) 유튜브 화면 장표·공식 기관 그림. 사람이 나온 화면·글만 있는 화면은 싣지 않는다."""
    figs = _own_figures(data)
    mine = {h["symbol"] for h in data["holdings"]}
    ext, checked = [], 0
    if _has("yt_charts"):
        from app.modules.youtube import charts as YC
        recent = (datetime.strptime(cutoff, "%Y-%m-%d %H:%M:%S") - timedelta(days=3)).strftime("%Y-%m-%d %H:%M:%S")
        rows = _q("SELECT c.id, c.chart_type, c.title, c.what, c.reading, c.t, c.tickers, c.as_of, c.source, c.theme, c.done_at, n.channel, n.url, n.title_ko, n.title AS vtitle "
                  "FROM yt_charts c JOIN yt_notes n ON n.id = c.note_id WHERE c.state = '완료' AND c.image IS NOT NULL AND c.done_at > ? AND c.done_at <= ? "
                  "ORDER BY c.done_at DESC LIMIT 30", (min(since, recent), cutoff))
        rows = [r for r in rows if (r["chart_type"] or "").strip() not in PIC_TYPES_NO]
        rows.sort(key=lambda r: (not (set(_j(r["tickers"], [])) & mine), r["done_at"] <= since, ), )   # 내 종목이 나온 것 · 이번 호 사이에 들어온 것 먼저
        for r in rows:
            if len(ext) >= PIC_MAX:
                break
            known = _q("SELECT ok FROM fin_paper_pics WHERE src = 'yt' AND ref = ?", (r["id"],))
            if not known and checked >= PIC_CHECK_MAX:
                continue
            try:
                ok = _pic_ok("yt", r["id"], YC.image_path(r["id"]))
            except Exception:   # noqa: BLE001 — 파일이 없음 등
                ok = None
            checked += 0 if known else 1
            if ok:
                ext.append({"id": f"yt:{r['id']}", "kind": "yt", "img": f"/api/youtube/charts/{r['id']}/image", "title": r["title"], "chart_type": r["chart_type"],
                            "what": _clean(r["what"] or "", 300), "reading": _clean(r["reading"] or "", 500), "as_of": r["as_of"], "theme": r["theme"],
                            "tickers": _j(r["tickers"], []), "source": f"{r['channel'] or '유튜브'} 영상 화면" + (f" (원자료 {r['source']})" if r.get("source") else ""),
                            "url": f"{r['url']}{'&' if '?' in (r['url'] or '') else '?'}t={r['t']}s"})
    if _has("macro_items") and len(ext) < PIC_MAX:
        from app.modules.finance import macro_brief
        for r in _q("SELECT id, theme, source, title, url, points, published FROM macro_items WHERE image IS NOT NULL AND created_at > ? AND created_at <= ? ORDER BY id DESC LIMIT 6",
                    ((datetime.strptime(cutoff, "%Y-%m-%d %H:%M:%S") - timedelta(days=7)).strftime("%Y-%m-%d %H:%M:%S"), cutoff)):
            if len(ext) >= PIC_MAX:
                break
            try:
                ok = _pic_ok("macro", r["id"], macro_brief.image_path(r["id"]))
            except Exception:   # noqa: BLE001
                ok = None
            if ok:
                ext.append({"id": f"macro:{r['id']}", "kind": "macro", "img": f"/api/finance/macro-brief/items/{r['id']}/image", "title": r["title"], "theme": r["theme"],
                            "what": _clean(r["points"] or "", 300), "reading": "", "as_of": r["published"], "source": r["source"], "url": r["url"]})
    return figs + ext



# ---------------------------------------------------------------- v55 방송면 (병철 2026-11-18 '위폴은 미국 증시 요약과 전문가 초대석 두 가지 — 둘 다 살려서,
#   영상의 장표도, 위폴 뿐 아니라 골드만삭스·김단테 같은 다른 경제 채널도 신문에')
# 낱말: 방송(show) = 이번 호 사이에 요약이 끝난 금융 영상 하나. 꼭지(part) = 방송 안의 한 덩어리.
#   위폴은 앞이 '미국 증시 요약'(바이킹스), 뒤가 '전문가 초대석'(버디버디). 나누는 곳 = 제목 괄호의 출연자 이름이 처음 나오는 방송 순서(꼭지 제목·내용),
#   없으면 '버디버디·대담·초대·합류·인터뷰' 같은 말이 처음 나오는 곳. 못 찾으면 꼭지 하나.
# 재료는 LLM 이 새로 쓰지 않는다 — 영상 요약(yt_notes.data.sections, Gemini 가 영상을 보고 쓴 방송 순서)을 그대로, 장표(yt_charts)는 영상 속 시각으로 꼭지에 배정.
# 오늘 호는 화면이 열 때마다 다시 셈(view) → 신문보다 늦게 끝난 방송·장표도 들어옴. 지난 호에 실린 방송은 다음 호에 다시 싣지 않음.
SHOW_MAX = 10
SHOW_CHART_MAX = 12
_GUEST = re.compile(r"([가-힣]{2,4})\s*(과장|위원|실장|대표|센터장|팀장|이사|차장|대리|주임|수석|부장|연구원|애널리스트|교수|본부장|상무|전무|매니저|소장|원장|박사|작가)")
_GUEST_HINT = re.compile(r"버디버디|초대석|대담|초대|합류|인터뷰|게스트|출연|모시고")


def _secs(t) -> Optional[int]:
    try:
        if isinstance(t, (int, float)):
            return int(t)
        p = [int(x) for x in str(t).strip().split(":")]
        return p[0] * 3600 + p[1] * 60 + p[2] if len(p) == 3 else p[0] * 60 + p[1] if len(p) == 2 else None
    except (ValueError, IndexError):
        return None


def _guests(title: str) -> list[str]:
    paren = re.findall(r"\(([^()]*)\)", title or "")
    return [m.group(0).strip() for p in paren[-1:] for m in _GUEST.finditer(p)]


def split_parts(title: str, sections: list[dict]) -> list[dict]:
    """방송 순서를 꼭지로 나눔 → [{name, title, guest, t0, t1, sections}]."""
    secs = [s for s in sections if isinstance(s, dict) and s.get("heading")]
    for s in secs:
        s["sec"] = _secs(s.get("t"))
    guests = _guests(title)
    names = [g.split()[0] if " " in g else _GUEST.match(g).group(1) for g in guests]
    cut = None
    for i, s in enumerate(secs[1:], 1):
        hay = f"{s.get('heading')} {s.get('detail') or ''}"
        if any(n in hay for n in names) and (_GUEST_HINT.search(hay) or any(n in str(s.get("heading")) for n in names)):
            cut = i
            break
    if cut is None:
        for i, s in enumerate(secs[1:], 1):
            if _GUEST_HINT.search(str(s.get("heading"))):
                cut = i
                break
    tparts = [x.strip() for x in (title or "").split("|")]
    wepoll = "바이킹스" in (title or "") or "버디버디" in (title or "")
    if cut is None:
        return [{"name": "방송 정리", "title": title, "guest": ", ".join(guests), "t0": 0, "t1": None, "sections": secs}]
    a, b = secs[:cut], secs[cut:]
    ta = tparts[0] if len(tparts) > 1 else ""
    tb = tparts[-1] if len(tparts) > 1 else ""
    return [{"name": "미국 증시 요약" if wepoll else "시장 정리", "title": re.sub(r"^\[[^\]]+\]\s*", "", ta), "guest": "", "t0": 0, "t1": b[0]["sec"], "sections": a},
            {"name": "전문가 초대석", "title": re.sub(r"\([^()]*\)\s*$", "", re.sub(r"^\[[^\]]+\]\s*", "", tb)).strip(), "guest": ", ".join(guests),
             "t0": b[0]["sec"], "t1": None, "sections": b}]


def _shown_before(day: str) -> set:
    prev = _q("SELECT data FROM fin_paper WHERE day < ? ORDER BY day DESC LIMIT 1", (day,))
    return {s.get("note_id") for s in (_j(prev[0]["data"], {}).get("shows") or [])} if prev else set()


def shows(since: str, until: Optional[str], day: str) -> dict:
    """이번 호의 방송면 재료 → {items, waiting_charts}. until=None 이면 지금까지 (오늘 호를 화면이 열 때)."""
    if not _has("yt_notes"):
        return {"items": []}
    try:
        from app.modules.youtube import store as YS
        pm, names = YS.prio_map(), [p["name"] for p in YS.priority()]
    except Exception:   # noqa: BLE001
        pm, names = {}, []
    skip = _shown_before(day)
    rows = _q("SELECT id, title, title_ko, channel, channel_ref, one_line, summary, data, url, done_at, duration_min FROM yt_notes WHERE state = '완료' AND done_at > ? "
              + ("AND done_at <= ? " if until else "") + "AND (area = '금융' OR channel_ref IN (%s)) ORDER BY done_at DESC LIMIT 40" % (",".join(str(int(k)) for k in pm) or "-1"),
              (since, until) if until else (since,))
    rows = [r for r in rows if r["id"] not in skip]
    rows.sort(key=lambda r: pm.get(r["channel_ref"], 99))   # 우선 채널 먼저 · 같은 순위 안에서는 새 영상부터 (안정 정렬)
    out, wait = [], 0
    bad = {r["ref"] for r in _q("SELECT ref FROM fin_paper_pics WHERE src = 'yt' AND ok = 0")} if _has("fin_paper_pics") else set()
    for r in rows[:SHOW_MAX]:
        d = _j(r["data"], {})
        title = r["title"] or r["title_ko"] or ""
        parts = split_parts(title, d.get("sections") or [])
        charts = []
        if _has("yt_charts"):
            for c in _q("SELECT id, t, state, title, chart_type, what, reading, as_of, source FROM yt_charts WHERE note_id = ? ORDER BY t", (r["id"],)):
                if c["state"] in ("대기", "도는 중"):
                    wait += 1
                elif c["state"] == "완료" and (c["chart_type"] or "").strip() not in PIC_TYPES_NO and c["id"] not in bad:
                    charts.append(c)
        for p in parts:
            p["charts"] = [{"id": c["id"], "t": c["t"], "img": f"/api/youtube/charts/{c['id']}/image", "title": c["title"], "chart_type": c["chart_type"],
                            "what": _clean(c["what"] or "", 220), "reading": _clean(c["reading"] or "", 360), "as_of": c["as_of"], "source": c["source"],
                            "url": f"{r['url']}{'&' if '?' in (r['url'] or '') else '?'}t={int(c['t'])}s"}
                           for c in charts if (c["t"] or 0) >= (p["t0"] or 0) and (p["t1"] is None or (c["t"] or 0) < p["t1"])][:SHOW_CHART_MAX]
            p["sections"] = [{"t": s.get("t"), "sec": s.get("sec"), "heading": _clean(str(s.get("heading")), 120), "detail": _clean(str(s.get("detail") or ""), 600)}
                             for s in p["sections"]]
        rank = pm.get(r["channel_ref"], 99)
        out.append({"note_id": r["id"], "channel": r["channel"], "rank": rank if rank < 99 else None, "prio": names[rank] if rank < len(names) else None,
                    "title": r["title_ko"] or title, "url": r["url"], "done_at": r["done_at"], "minutes": r["duration_min"], "published": d.get("published"),
                    "speaker": _clean(str(d.get("speaker") or ""), 160), "one_line": _clean(r["one_line"] or "", 260),
                    "summary": _clean(r["summary"] or "", 900) if len(parts) == 1 and not parts[0]["sections"] else "",
                    "charts_waiting": sum(1 for c in _q("SELECT state FROM yt_charts WHERE note_id = ?", (r["id"],)) if c["state"] in ("대기", "도는 중")) if _has("yt_charts") else 0,
                    "parts": parts})
    return {"items": out, "more": max(0, len(rows) - SHOW_MAX), "at": _now()}


def gather(since: str, cutoff: str) -> dict:
    comps, port = _companies(since, cutoff)
    board = _board()
    data = {"day": cutoff[:10], "cutoff": cutoff, "since": since, **board, "portfolio": port, "holdings": comps,
            "narratives": narrative.recent(since), "macro": _macro(since, cutoff), **_extras(since, cutoff)}
    try:   # v47: 내러티브 수명 — 며칠째 이어지나 · 끊겼다 다시 나왔나 · 잠잠해졌나 (계산만)
        life = narrative.persistence()
        data["narr_life"] = life
        by_id = {x["id"]: x for x in life["items"]}
        for s in data["narratives"]:
            for n in s["narratives"]:
                x = by_id.get(n.get("id"))
                if x:
                    n["life"] = {"status": x["status"], "streak": x["streak"], "n_days": x["n_days"], "first_day": x["first_day"], "gap": x["gap"], "text": narrative.life_line(x)}
        life["sector_names"] = {v["etf"]: v["ko"] for v in narrative.SECTORS.values()}   # v48: 화면이 섹터마다 묶어 보여 주려고
    except Exception as e:   # noqa: BLE001
        data["narr_life"] = None
        data.setdefault("errors", []).append(f"내러티브 수명: {type(e).__name__} {e}"[:200])
    try:   # v45: 아침 사전 정리본 (밤사이 미국 시장 · 미국 전문가 코멘트 · 한국 아침 방송·매체 — 다른 LLM 들이 미리 정리)
        data["briefing"] = briefing.today(cutoff[:10])
    except Exception:   # noqa: BLE001
        data["briefing"] = {}
    try:   # v46: 시장 지도 — finviz 종가 히트맵 (섹터 정리의 재료이자 산업면 머리 그림)
        data["heatmap"] = heatmap.build()
    except Exception as e:   # noqa: BLE001
        data["heatmap"] = None
        data.setdefault("errors", []).append(f"finviz 히트맵: {type(e).__name__} {e}"[:200])
    try:   # v55: 방송면 — 채널별 방송을 꼭지(미국 증시 요약 | 전문가 초대석)로 나누고 장표를 꼭지에
        data["shows"] = shows(since, cutoff, cutoff[:10])
    except Exception as e:   # noqa: BLE001
        data["shows"] = {"items": []}
        data.setdefault("errors", []).append(f"방송면: {type(e).__name__} {e}"[:200])
    try:   # v68: 장표 근거 (근거 카드 · 우선 채널 영상 장표 판독) → 장표 브리핑 면 + 기사마다 [장표 근거 박스]
        data["chart_cards"] = paper_desk.chart_cards(since, cutoff, {h["symbol"] for h in comps})
    except Exception as e:   # noqa: BLE001
        data["chart_cards"] = []
        data.setdefault("errors", []).append(f"장표 근거: {type(e).__name__} {e}"[:200])
    try:   # v68 → v70: 밤사이 발언 재료 (연준 · IB 애널리스트 · 투자 대가, 최근 24시간 · 월요일 72시간) — 따로 싣지 않고 기사 본문에 녹임
        data["analysts"] = paper_desk.analysts(cutoff, data.get("briefing"))
    except Exception as e:   # noqa: BLE001
        data["analysts"] = {"hours": 24, "rows": []}
        data.setdefault("errors", []).append(f"발언 재료: {type(e).__name__} {e}"[:200])
    try:   # v77: 넣은 자료 — 메타 뮤즈·병철이 넣은 기사·원문 링크를 읽고 정리한 것 (지난 호 뒤 정리된 것)
        from app.modules.evidence import link_drop
        data["links"] = link_drop.paper_items(since, cutoff)
    except Exception as e:   # noqa: BLE001
        data["links"] = []
        data.setdefault("errors", []).append(f"넣은 자료: {type(e).__name__} {e}"[:200])
    try:   # v78: 뮤즈 자료 — 뮤즈가 남긴 기사(요약·논리·장표 id). 장표 카드는 chart_cards 에 [Muse] 로 먼저 들어감
        from app.modules.muse import links as muse
        data["muse"] = muse.paper_items(since, cutoff)
    except Exception as e:   # noqa: BLE001
        data["muse"] = []
        data.setdefault("errors", []).append(f"뮤즈 자료: {type(e).__name__} {e}"[:200])
    try:   # v70: 기관별 IB 신규 유입 (신문 머리 아래 'IB 반영' 바 · 0건이면 경고)
        from app.modules.evidence import houses
        data["ib_intake"] = houses.intake(now=datetime.fromisoformat(str(cutoff)[:19]))
    except Exception as e:   # noqa: BLE001
        data["ib_intake"] = None
        data.setdefault("errors", []).append(f"IB 유입 집계: {type(e).__name__} {e}"[:200])
    try:
        data["figures"] = figures(data, since, cutoff)
    except Exception as e:   # noqa: BLE001 — 그림이 없어도 신문은 낸다
        data["figures"] = []
        data.setdefault("errors", []).append(f"그림: {type(e).__name__} {e}"[:200])
    cal = [{"date": h["earnings"]["date"], "what": f"{h['name']} 실적 발표 ({h['earnings'].get('label') or ''} {h['earnings'].get('time') or ''})".replace("( )", "").strip()}
           for h in comps if h.get("earnings") and h["earnings"]["date"] <= (_kst() + timedelta(days=14)).strftime("%Y-%m-%d")]
    cal += [{"date": w["when"], "what": f"{w['what']}" + (f" — {w['why']}" if w.get("why") else "")} for w in data["macro"]["watch"]]
    data["calendar"] = sorted(cal, key=lambda x: x["date"])
    bf = data["briefing"]
    data["counts"] = {"good": sum(h.get("n_good", 0) for h in comps), "bad": sum(h.get("n_bad", 0) for h in comps),
                      "repeat": sum(h.get("n_repeat", 0) for h in comps), "unsorted": sum(h.get("n_unsorted", 0) for h in comps),
                      "key": sum(len(h.get("key_good") or []) + len(h.get("key_bad") or []) for h in comps),
                      "narratives": sum(len(s["narratives"]) for s in data["narratives"]),
                      "macro_items": len(data["macro"]["items"]), "videos": len(data["videos"]), "views": len(data["views"]),
                      "briefings": sum(1 for k, v in bf.items() if k in briefing.KINDS and v.get("body")), "briefings_all": len(briefing.KINDS),
                      "analysts": len((data.get("analysts") or {}).get("rows") or []),   # v70: 기사 본문에 녹이는 발언 재료 수
                      "links": len(data.get("links") or []),   # v77 넣은 기사·원문 링크
                      "muse": len(data.get("muse") or []),     # v78 뮤즈 채널 기사
                      "ib_new": int((data.get("ib_intake") or {}).get("total") or 0), "chart_cards": len(data.get("chart_cards") or []),
                      "events": len(((bf.get("events") or {}).get("body") or {}).get("events") or []),
                      "pictures": sum(1 for f in data["figures"] if f["kind"] != "own")}
    return data


# ---------------------------------------------------------------- 기사 쓰기 (무료 LLM 한 번)

def _pc(v, unit="%") -> str:
    return "–" if v is None else f"{v:+.2f}{unit}"


def _brief(data: dict) -> str:
    """재료를 LLM 이 읽기 좋게 줄글로."""
    L = [f"[시세판 — 모두 끝난 지난 거래일 종가. 미국 것 기준일 {data.get('ref_us') or '?'} · 한국 것 기준일 {data.get('ref_kr') or '?'}]"]
    L += [f"- {i['name']} {i['close']:,.2f} ({_pc(i['change_pct'])}, {i['date']} 종가" + (", 추정" if i.get("estimated") else "") + (", 기준일보다 오래된 값" if i.get("late") else "")
          + f") · 1개월 {_pc(i.get('month_pct'))}" for i in data["indices"]]
    for m in data["markets"]:
        ch = f"{m['change']:+.3f}%p" if m["rate"] and m.get("change") is not None else _pc(m.get("change_pct"))
        L.append(f"- {m['name']} {m['close']:,.2f}{'%' if m.get('unit') == '%' else ''} ({ch}, {m['date']} 종가" + (", 기준일보다 오래된 값" if m.get("late") else "") + ")")
    pf = data["portfolio"]
    if pf.get("day_rate") is not None:
        L.append(f"- 내 계좌 ({pf.get('date')} 종가 기준): 하루 {_pc(pf['day_rate'])}" + (f" · 매수가 대비 {_pc(pf.get('pl_rate'))} (통화 기준, 환율 변동 제외)" if pf.get("pl_rate") is not None else ""))
    bf = data.get("briefing") or {}
    w = (bf.get("us_wrap") or {}).get("body")
    if w:
        L.append("\n[밤사이 미국 시장 — 사전 정리본 (마감 기사들을 다른 LLM 이 미리 정리한 것)]")
        L.append(f"{w.get('headline') or ''} — {w.get('summary') or ''}")
        L += [f"- 시장을 움직였다고 꼽힌 것: {d['what']} — {d.get('why') or ''}" for d in w.get("drivers") or []]
        L += [f"- 눈에 띈 종목·업종: {m['name']} {m.get('move') or ''} — {m.get('why') or ''}" for m in w.get("movers") or []]
    hm = data.get("heatmap")
    if hm and hm.get("sectors"):
        L.append(f"\n[시장 지도 — finviz S&P 500 히트맵 ({'장중 값' if hm.get('live') else str(hm.get('as_of') or '') + ' 종가'}): 오른 종목 {hm['breadth']['up']} · 내린 종목 {hm['breadth']['down']} / {hm['total']}]")
        for sc in sorted(hm["sectors"], key=lambda x: -x["perf"]):
            fmt = lambda xs: ", ".join(f"{x['n']}({x['t']}) {x['p']:+.1f}%" for x in xs)
            L.append(f"- {sc['name']} {sc['perf']:+.2f}% (S&P 500 안 비중 {sc['weight']}%, 오른 종목 {sc['up']}/{sc['n']})"
                     + (f" · 끌어올린 종목: {fmt(sc['pull_up'])}" if sc.get("pull_up") else "") + (f" · 끌어내린 종목: {fmt(sc['pull_down'])}" if sc.get("pull_down") else "")
                     + f" · 가장 많이 오른: {fmt(sc['top'][:2])} · 가장 많이 내린: {fmt(sc['bottom'][:2])}")
    ev = (bf.get("events") or {}).get("body")
    if ev:
        L.append("\n[밤사이 사건 — 사전 정리본 (분야마다 다른 LLM 이 기사에서 뽑은 것 — 앞에 있을수록 시장에 큰 사건)]")
        L += [f"- [{x['cat']} · {x['dir']} · {(x.get('when') or '')[5:]}] {x['what']}" + (f" — {x['why']}" if x.get("why") else "") + (f" (영향: {', '.join(x['who'])})" if x.get("who") else "")
              + (f" 〔엇갈린 보도 — 가장 새 보도를 적음. {x['conflict']}〕" if x.get("conflict") else "")
              for x in ev.get("events") or []]
    k = (bf.get("kr_morning") or {}).get("body")
    if k:
        L.append("\n[한국 아침 방송·매체 — 사전 정리본 (오늘 아침까지의 유튜브 요약·시황 기사를 다른 LLM 이 미리 정리한 것, 모두 '주장')]")
        L.append(f"{k.get('headline') or ''} — {k.get('summary') or ''}")
        for ch in k.get("channels") or []:   # v47: 우선 채널 (위폴 → 김단테 → 모건스탠리)
            L.append(f"- ★{ch['rank'] + 1}순위 {ch['who']} 「{ch.get('title') or ''}」: {ch['said']}" + (" / 핵심: " + " | ".join(ch["takeaways"]) if ch.get("takeaways") else ""))
        L += [f"- {p.get('who') or ''}: {p['what']}" for p in k.get("points") or []]
        L += [f"- 오늘 한국장에서 볼 것: {x}" for x in k.get("kr_watch") or []]
        if k.get("split"):
            L.append(f"- 엇갈리는 곳: {k['split']}")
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
            L.append(f"  · 「{n['name']}」 {n['stance']} · {n['trend']} · 열기 {n['heat']}" + (f" · {n['life']['text']}" if n.get("life") else "") + f": {n['today']}"
                     + (f" (이야기: {(n['summary'] or '')[:140]})" if n.get("summary") else ""))
    if not data["narratives"]:
        L.append("(새 기록 없음)")
    life = data.get("narr_life") or {}
    if life.get("items"):
        L.append(f"\n[내러티브 수명 — {life['since']} 부터 기록일 {life['all_days']}일 가운데 (기록일 = 내러티브를 살핀 날)]")
        for x in life["items"][:16]:
            L.append(f"- 「{x['name']}」 {x['stance']} · 열기 {x['heat']}: {narrative.life_line(x)}")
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
        L += [f"- {v['channel'] or ''}: {v['title']} — {v['one_line'][:180]}"
              + (f" / [금융 렌즈] 논리: {v['lens']['thesis'][:300]} · 확인할 것: {v['lens']['checkpoints'][:200]}" if v.get("lens") else "")
              for v in data["videos"]]
    if data["calendar"]:
        L.append("\n[일정]")
        L += [f"- {c['date']}: {c['what']}" for c in data["calendar"]]
    L += paper_desk.brief_lines(data)   # v68 장표 근거 · 전문가·기관 의견표
    if data.get("figures"):
        L.append("\n[실을 수 있는 그림 — 모두 금융·통계 장표]")
        L += [f"- id {g['id']}: {g['title']} — {g.get('what') or ''}" + (f" / 읽는 법: {g['reading'][:200]}" if g.get("reading") else "")
              + (f" / 출처 {g.get('source')}" if g.get("source") else "") + (f" / 기준 {g['as_of']}" if g.get("as_of") else "") for g in data["figures"]]
    return "\n".join(L)


PARTS = {   # v46.2: 한 번에 다 쓰게 하면 글이 짧아져서(머리기사 700자) 면마다 따로 쓴다 — 면마다 먼저 쓸 무료 LLM 도 다르게
    "front": {"label": "1면 머리기사", "prefer": "openrouter", "keys": ("headline", "lead", "one_line", "watch", "figures"), "max_tokens": 7000,
              "alt": "gemma", "min_chars": 1500},   # min_chars = 이 면 글자 수가 이보다 적으면 다른 통로에 한 번 더 (gemma 는 '10~14문장'을 줘도 700~900자로 줄여 씀 — 2026-11-12)
    "night": {"label": "밤사이 뉴욕 · 시장 지도", "prefer": "gemma", "keys": ("wallstreet", "market_map"), "max_tokens": 7000, "alt": "gemini", "min_chars": 1600},
    "biz": {"label": "기업면", "prefer": "mistral", "keys": ("companies",), "max_tokens": 9000, "alt": "gemma", "min_chars": 2400},
    "econ": {"label": "산업 · 경제 · 방송가", "prefer": "openrouter", "keys": ("sectors", "macro", "broadcast"), "max_tokens": 9000, "alt": "gemini", "min_chars": 2600},
    # v68: 장표 브리핑 (+ 옛 '밤 사이 애널리스트 & 금융전문가 의견' — v70 병철 2026-12-10: 따로 쓰지 않고 기사마다 본문에 녹임)
    "desk": {"label": "장표 브리핑", "prefer": "openrouter", "keys": ("chart_brief",), "max_tokens": 7000, "alt": "gemini",
             "min_chars": 600},
}
OLD_LABELS = {"장표 브리핑 · 애널리스트 & 금융전문가 의견": "장표 브리핑"}   # v70 전 호의 '못 쓴 면' 이름 → 지금 이름


# 면마다 재료를 골라 준다(머리말에 든 낱말 → 그 면에 주는 글자 수, 없으면 그 면에는 안 줌). 재료를 통째로 세 번 주면 무료 LLM 의 분당 한도에 걸린다(2026-11-12 — 3만 자 × 3번).
BRIEF_CAPS = {   # v68: '발언 그대로'·'미국 전문가'(말말말 재료)는 신문에서 뺌 · 장표 근거를 면마다
    # v70: '밤사이 발언 재료'(연준·IB·투자 대가)는 따로 쓰는 면이 없고, 기사를 쓰는 면마다 나눠 줘 본문에 녹이게 함
    "night": {"시세판": 2500, "시장 지도": 3500, "밤사이 미국 시장": 2500, "밤사이 사건": 6000, "장표 근거": 2500, "발언 재료": 3500},
    "front": {"시세판": 2500, "시장 지도": 2500, "밤사이 미국 시장": 2000, "밤사이 사건": 5000, "한국 아침": 1500, "보유 종목": 3000,
              "섹터 내러티브": 2000, "거시경제": 1500, "유튜브": 800, "일정": 600, "그림": 1500, "장표 근거": 2500, "발언 재료": 3000},
    "biz": {"시세판": 1200, "시장 지도": 1500, "밤사이 사건": 3500, "보유 종목": 12000, "견해": 1500, "일정": 600, "장표 근거": 3500, "발언 재료": 3500},
    "econ": {"시세판": 2500, "시장 지도": 2500, "밤사이 미국 시장": 1200, "밤사이 사건": 4000, "한국 아침": 2500, "섹터 내러티브": 7000, "거시경제": 4000,
             "견해": 1200, "유튜브": 1200, "내러티브 수명": 1800, "장표 근거": 2500, "발언 재료": 3000},
    "desk": {"시세판": 1200, "밤사이 사건": 2000, "보유 종목": 1500, "장표 근거": 9000},
}
BRIEF_CAPS["front"]["내러티브 수명"] = 1200
for _p, _cap in {"front": 4000, "night": 3500, "biz": 4000, "econ": 4000, "desk": 1500}.items():   # v77: 넣은 자료(메타 뮤즈 링크)는 모든 면에
    BRIEF_CAPS[_p]["넣은 자료"] = _cap


def _trim(material: str, part: str) -> str:
    """재료(_brief 글)를 '[머리말]' 구획으로 나눠 그 면에 필요한 구획만, 구획마다 정한 글자 수까지(줄 단위로 자름)."""
    caps = BRIEF_CAPS.get(part) or {}
    out = []
    for sec in re.split(r"\n(?=\[)", material):
        head = sec.split("\n", 1)[0]
        cap = next((v for k, v in caps.items() if k in head), None)
        if cap is None:
            continue
        if part == "front" and "보유 종목" in head:   # 1면에는 종목마다 주가·한 줄·핵심만 (낱낱의 새 소식은 기업면에)
            sec = "\n".join(ln for ln in sec.split("\n") if not ln.startswith("  · "))
        if len(sec) > cap:
            kept, size = [], 0
            for ln in sec.split("\n"):
                if size + len(ln) + 1 > cap and kept:
                    break
                kept.append(ln); size += len(ln) + 1
            sec = "\n".join(kept) + "\n(… 이 구획은 길어서 여기까지만)"
        out.append(sec)
    return "\n".join(out)


def _prompt(data: dict, part: str = "front") -> str:
    stocks = [h for h in data["holdings"] if not h["etf"]]
    keys = PARTS[part]["keys"]
    full = _prompt_all(data, stocks)
    head, rest = full.split("쓸 것:\n", 1)
    spec, tail = rest.split("\n\n===== 재료 =====", 1)
    lines = [ln for ln in spec.split("\n") if any(ln.startswith(f"- {k}:") for k in keys)]
    skel = {"headline": '"headline": "..."', "lead": '"lead": "..."', "one_line": '"one_line": "..."',
            "companies": '"companies": [{"symbol": "MSFT", "title": "...", "body": "..."}]', "sectors": '"sectors": [{"etf": "XLK", "title": "...", "body": "..."}]',
            "macro": '"macro": {"title": "...", "body": "..."}', "wallstreet": '"wallstreet": {"title": "...", "body": "..."}',
            "market_map": '"market_map": {"title": "...", "body": "..."}', "broadcast": '"broadcast": {"title": "...", "body": "..."}', "watch": '"watch": ["..."]',
            "figures": '"figures": [{"id": "own:index", "place": "lead", "caption": "..."}]',
            "chart_brief": '"chart_brief": {"title": "...", "body": "...", "picks": [{"id": "ev:1", "place": "macro", "why": "..."}]}'}
    material = "\n" + _trim(tail.split("\n===== 끝 =====", 1)[0].lstrip("\n"), part)
    return (head + f"이번에는 신문의 '{PARTS[part]['label']}' 만 씁니다 (다른 면은 다른 편집자가 씁니다). 적힌 문장 수를 꼭 채우세요 — 줄여 쓰지 말고, "
            "재료에 있는 숫자·이름·사건·발언을 하나하나 구체적으로 넣으세요. 문단이 길면 줄바꿈으로 나눕니다.\n쓸 것:\n" + "\n".join(lines)
            + "\n\n===== 재료 =====" + material + "\n===== 끝 =====\n\nJSON 으로만 답하세요: {" + ", ".join(skel[k] for k in keys) + "}")


def _prompt_all(data: dict, stocks: list) -> str:
    return (
        "당신은 개인 투자자 한 사람을 위한 아침 신문의 편집자입니다. 아래 '재료'만으로 오늘 아침 신문 기사를 쓰세요. "
        f"오늘은 {data['day']} 이고, 마감은 {data['cutoff'][11:16]} (한국 시각) — 그때까지 모인 정보입니다.\n"
        + (f"※ 오늘은 휴장일({data['after_break']['days'][0][5:]}~{data['after_break']['days'][-1][5:]}) 뒤 첫 거래일이라, 재료에는 지난 호({data['since'][:16]}) 뒤 휴장일 동안의 소식이 모두 들어 있습니다. "
           "'밤사이'만이 아니라 휴장일 동안 있었던 일을 날짜를 밝혀 빠짐없이 다루세요.\n" if data.get("after_break") else "") +
        "읽는 사람: 통계학과 대학생, 보험·금융에 관심. 금융 용어는 알지만 낯선 말(예: capex, RPO, 가이던스)은 처음 나올 때 괄호로 짧게 풀어 주세요.\n"
        "쓰는 법:\n"
        "- 신문 기사체의 쉬운 한국어. 한 기사 안에서 '무슨 일이 있었나 → 왜 중요한가(개념을 풀어서) → 그래서 내 종목·섹터·거시가 어떻게 이어지나(큰 그림)' 순서로 차근차근.\n"
        "- 재료에 없는 사실·숫자를 지어내지 마세요. 숫자는 재료에 있는 그대로. 기사·영상·애널리스트의 말은 '주장'으로(…라고 전했다, …라는 평가), 주가·지표 숫자는 사실로.\n"
        "- '사라·팔라·매수 추천·비중을 늘려라' 같은 말은 쓰지 않습니다. 대신 '다음에 확인할 것'을 적습니다.\n"
        "- 새 소식이 없는 종목은 지난 거래일 주가만 한 문장으로. 억지로 길게 쓰지 마세요.\n"
        "- 시세판과 내 계좌 숫자는 모두 '끝난 지난 거래일의 종가'입니다(미국 것은 지난 미국 장, 한국 것은 지난 한국 장). '기준일보다 오래된 값'이라고 적힌 것은 쓰지 않거나 날짜를 밝히세요. 주간 정리는 그 주를 밝히세요.\n"
        "- '사전 정리본'(밤사이 미국 시장 · 밤사이 사건 · 한국 아침 방송·매체)은 다른 모델이 미리 정리해 둔 재료입니다. 머리기사와 각 기사에 녹여 쓰되, 방송·기관의 말은 누가 말했는지 밝혀 '주장'으로 옮기세요.\n"
        "- '장표 근거'(유튜브 우선 채널 장표 판독 · IB 리포트 PDF · 공개 IB 피드 · IB 인용 레이더)의 수치·지표 비교는 기사마다 적극 인용하고, 인용할 때 출처(기관·채널)와 기준일을 밝히세요. "
        "기사 본문 안의 장표(그림·표·막대)와 장표 해설은 화면이 기사 속에 바로 그려 넣으니 본문에 표를 다시 그리지 마세요.\n"
        "- 일반 커뮤니티 글·화제성 코멘트는 쓰지 않습니다. 사람의 말은 '밤사이 발언 재료'(연준 인사 · IB 애널리스트 · 이름난 투자 대가)에 있는 것만 씁니다.\n"
        "- 발언·의견을 따로 모은 목록·코너·'말말말' 식 나열은 만들지 마세요. 각 발언은 그 이슈를 다루는 기사 본문 안에서 근거(왜 그런가)·인용(누가 무엇을 근거로 말했나)·"
        "반론(다른 쪽은 어떻게 보나)으로 자연스럽게 녹입니다 — 연준 인사 발언은 주로 경제·밤사이 뉴욕·1면, IB 목표가·투자의견은 그 종목의 기업 기사, 투자 대가 의견은 관련 기사에. "
        "어느 기사에도 이어지지 않는 단편적인 말은 버리세요. 증권사를 인용할 때는 기관 이름(골드만삭스·모건스탠리·JP모건 …)을 문장 안에 꼭 밝히세요(화면이 [GS] 같은 출처 배지를 붙입니다).\n"
        "쓸 것:\n"
        "- headline: 1면 머리기사 제목 (30자 안팎, 오늘 가장 중요한 한 가지 — 내 종목·섹터·거시 중에서)\n"
        "- lead: 1면 머리기사 본문 10~14문장, 문단 2~3개(문단 사이는 줄바꿈). 오늘 재료 전체를 꿰는 큰 그림 — ① 밤사이 시장이 어떻게 끝났고 무엇이 움직였나(지수 숫자 · 시장 지도의 섹터 · 밤사이 사건) "
        "② 왜 그랬나(사건과 장표 근거의 수치·IB 의견을 출처를 밝혀 엮기) ③ 내 종목·섹터에는 어떻게 닿았나 ④ 오늘 이후 무엇이 남았나. 재료에 있는 숫자·이름·발언을 아끼지 말고 구체적으로.\n"
        "- one_line: 바쁜 날 이것만 읽어도 되는 한 문장\n"
        f"- companies: 보유 종목마다 하나씩({', '.join(h['symbol'] for h in stocks)}) — symbol, title(20자 안팎), body(6~9문장: 지난 거래일 주가와 지수 대비 → 핵심 호재·악재 → 새로 들어온 호재·악재를 하나하나 구체적으로(무슨 일·왜 호재/악재인지) → 밤사이 사건·발언·섹터 흐름 중 이 회사에 닿는 것 → 확인할 것)\n"
        "- sectors: 재료에 내러티브 기록이 있는 섹터마다 하나씩 — etf, title, body(5~7문장: 시장 지도에서 그 섹터가 어땠나(등락률·끌어올린/내린 종목) → 어떤 이야기가 도는지 → "
        "그 이야기가 며칠째 이어지는지·끊겼다가 다시 나온 것인지('내러티브 수명'에 적힌 대로 — 오래 이어진 이야기와 막 나온 이야기를 구분) → 방향이 좋아졌는지 나빠졌는지 → 내 종목과 어떻게 닿는지). 기록이 없으면 빈 목록\n"
        "- macro: title, body(7~10문장: 지수·금리·환율·유가 숫자 → 밤사이 사건 가운데 경제지표·연준·정책·지정학 → 주간 정리·새 자료가 말하는 것 → 내 종목에 닿는 길). 재료가 시세판뿐이면 숫자 중심으로 짧게\n"
        "- wallstreet: 밤사이 뉴욕 증시 기사 — title, body(7~10문장: 지수가 어떻게 끝났나 → 시장이 꼽는 이유 → 밤사이 사건을 중요한 순서로 → 장표 근거의 수치와 IB·투자 대가 의견 가운데 시장 전체에 닿는 것 2~4개(누가·무엇을 근거로) → 의견이 모이는 곳·갈리는 곳). 사전 정리본이 없으면 null\n"
        "- market_map: 시장 지도(finviz 히트맵) 읽기 — title, body(6~9문장: 오른 종목·내린 종목 수 → 가장 강한 섹터와 약한 섹터, 각 섹터를 끌어올린·끌어내린 종목 → 왜 그런 그림이 나왔는지(사건·내러티브와 잇기) → 내 종목이 속한 섹터는 어디에 섰나). 시장 지도 재료가 없으면 null\n"
        "- broadcast: 아침 방송·매체가 짚은 것 — title, body(6~10문장, 문단 2~3개: ★ 가 붙은 우선 채널 방송이 재료에 있으면 ★ 순위대로 먼저(위폴 아침 생방송 → 김단테 → 모건스탠리), "
        "방송마다 '무엇을 짚었고 → 까닭을 무엇으로 봤고 → 무엇을 보라고 했는지' 흐름을 살려서 → 그다음 다른 방송·매체들이 함께 짚은 것과 서로 다른 해석 → 오늘 한국장에서 볼 것). 사전 정리본이 없으면 null\n"
        "- watch: 오늘·이번 주에 확인할 것 2~5개 (각 한 문장, 날짜가 있으면 날짜부터)\n"
        "- figures: '실을 수 있는 그림' 가운데 기사와 맞는 것을 골라 어디에 실을지 0~5개 — id(목록의 id 그대로), place(lead | wallstreet | macro | broadcast | company:종목코드 | sector:ETF코드 중 하나, 한 자리에 하나), "
        "caption(그림이 무엇을 보여 주고 왜 이 기사 옆에 있는지 한두 문장 — 그림 설명에 있는 것만). 맞는 그림이 없으면 빈 목록\n"
        "- chart_brief: 장표 브리핑 — title, body(6~10문장, 문단 2~3개: '장표 근거'의 수치·지표 비교를 주제별로 묶어 '무엇을 보여 주나 → 숫자가 말하는 것 → 출처마다 같은 곳·다른 곳 → 내 종목·섹터에 닿는 길' 순서로, 수치는 출처·기준일과 함께), "
        "picks(장표 근거 id 를 어느 기사 본문 안에 장표로 실을지 0~12개 — id(목록 그대로), place(lead | wallstreet | macro | company:종목코드 | sector:ETF코드), why(한 문장)). 장표 근거가 없으면 null\n\n"
        "===== 재료 =====\n" + _brief(data) + "\n===== 끝 =====\n\n"
        'JSON 으로만 답하세요: {"headline": "...", "lead": "...", "one_line": "...", "companies": [{"symbol": "MSFT", "title": "...", "body": "..."}], '
        '"sectors": [{"etf": "XLK", "title": "...", "body": "..."}], "macro": {"title": "...", "body": "..."}, "wallstreet": {"title": "...", "body": "..."}, '
        '"market_map": {"title": "...", "body": "..."}, "broadcast": {"title": "...", "body": "..."}, "watch": ["..."], "figures": [{"id": "own:index", "place": "lead", "caption": "..."}], '
        '"chart_brief": {"title": "...", "body": "...", "picks": [{"id": "ev:1", "place": "macro", "why": "..."}]}}'
    )


_ADVICE = re.compile(r"(매수|매도)\s*(추천|권유|하세요|하라)|사세요|파세요|비중을?\s*(늘리|줄이)(세요|라)")


def _txt(v, n: int) -> str:
    s = re.sub(r"[ \t]+", " ", str(v or "")).strip()[:n]
    return "" if _ADVICE.search(s) else s


def _weight(raw: dict, keys) -> int:
    """그 면에 쓴 글자 수 (본문만)."""
    n = 0
    for k in keys:
        v = raw.get(k)
        if isinstance(v, str):
            n += len(v)
        elif isinstance(v, dict):
            n += len(str(v.get("body") or ""))
        elif isinstance(v, list):
            n += sum(len(str(x.get("body") or "")) if isinstance(x, dict) else 0 for x in v)
    return n


def _check_story(story: dict, data: dict) -> dict:
    """v52 (병철 2026-11-16 '원문과 요약 차이') — 기사 문장의 숫자·영문 이름을 이번 호 재료 전체와 대조해, 재료에 없는 것이 든 문장을 뺀다.
    (반올림·만/억 단위는 같은 숫자로 봄. 뜻이 미묘하게 바뀐 것은 못 잡음 — 사건 요약 단계(briefing._check_events)에서 원문과 먼저 맞춘다.)"""
    from app.modules.finance import fidelity
    src = fidelity.data_source(data)
    dropped = []
    def fix(obj, key, where):
        if obj and isinstance(obj.get(key), str):
            obj[key], d = fidelity.filter_text(obj[key], src)
            dropped.extend({**x, "where": where} for x in d)
    fix(story, "lead", "1면")
    fix(story, "one_line", "한 줄")
    for c in story.get("companies") or []:
        fix(c, "body", c.get("symbol"))
    for x in story.get("sectors") or []:
        fix(x, "body", x.get("etf"))
    for key, where in (("macro", "경제"), ("wallstreet", "월가"), ("broadcast", "방송가"), ("market_map", "시장 지도"), ("chart_brief", "장표 브리핑")):
        fix(story.get(key), "body", where)
    w2 = []
    for w in story.get("watch") or []:
        if fidelity.problems(w, src, directions=False):
            dropped.append({"sentence": w[:300], "why": " · ".join(fidelity.problems(w, src, directions=False)), "where": "오늘 볼 것"})
        else:
            w2.append(w)
    story["watch"] = w2
    return {"dropped": len(dropped), "examples": dropped[:8]}


def write_story(data: dict, prev: Optional[dict] = None, prev_model: Optional[str] = None) -> tuple[Optional[dict], Optional[str], Optional[str]]:
    """→ (기사, 모델, 오류). v46.2: 면마다 따로(PARTS) — 1면을 못 쓰면 기사 없음, 다른 면을 못 쓰면 그 면만 재료로 나간다.
    prev = 같은 재료로 먼저 쓴 기사(못 쓴 면이 있던 것) — 이미 쓴 면은 그대로 두고 못 쓴 면만 다시 쓴다."""
    from app.modules.youtube import textllm
    body, models, missing = {}, ([prev_model] if prev and prev_model else []), []
    if prev and isinstance(prev.get("missing"), list):   # v70: 옛 면 이름 → 지금 이름
        prev["missing"] = [OLD_LABELS.get(x, x) for x in prev["missing"]]
    for part, cfg in PARTS.items():
        if prev and isinstance(prev.get("missing"), list) and cfg["label"] not in prev["missing"]:
            body.update({k: prev.get(k) for k in cfg["keys"]})   # 이미 쓴 면
            continue
        got, last, got_model = None, None, None
        prompt = _prompt(data, part)
        try:   # v68: 조판은 Vertex Gemini 4 Neon(추론 깊이 medium) → 3.1 Pro Preview 먼저 — 꺼졌거나 막히면 아래 무료 통로
            STATE["progress"] = f"기사 쓰는 중 — {cfg['label']} (Gemini 4 Neon)"
            raw, use = paper_desk.vertex_write(prompt, max_tokens=max(cfg["max_tokens"] * 2, paper_desk.MIN_OUT), what=f"아침 신문 {cfg['label']}")
            if isinstance(raw, dict) and any(raw.get(k) for k in cfg["keys"]):
                got, got_model = raw, (use or {}).get("model") or "vertex"
            else:
                last = "Vertex 빈 답"
        except Exception as e:   # noqa: BLE001
            last = str(e)[:200]
        STATE["progress"] = f"기사 쓰는 중 — {cfg['label']} (무료 LLM)"
        for prefer in ((cfg["prefer"], cfg.get("alt")) if got is None or _weight(got, cfg["keys"]) < cfg["min_chars"] else ()):   # 먼저 맡긴 통로의 글이 비었거나 너무 짧으면 다른 통로에 한 번 더 — 더 긴 쪽을 싣는다
            try:
                raw, use = textllm.text_llm(prompt, max_tokens=cfg["max_tokens"], use_gemini=True, prefer=prefer, task="finance.paper")
            except Exception as e:   # noqa: BLE001 — 모두 막힘: 바로 다시 불러도 같음
                last = str(e)[:200]
                break
            if isinstance(raw, dict) and any(raw.get(k) for k in cfg["keys"]):
                if got is None or _weight(raw, cfg["keys"]) > _weight(got, cfg["keys"]):
                    got, got_model = raw, (use or {}).get("model") or "?"
                if _weight(got, cfg["keys"]) >= cfg["min_chars"]:
                    break
                last = "글이 짧음"
            else:
                last = "빈 답"
            try:   # v51: 버린(짧은·빈) 답 — Jev 배차가 다음 시도에서 다른 모델을 쓰게
                from app.modules.chat import conductor as _C
                if (use or {}).get("unit"):
                    _C.reject("finance.paper", use["unit"], last)
            except Exception:   # noqa: BLE001
                pass
        if got is not None:
            models.append(got_model)
        if got is None:
            if part == "front":
                return None, None, f"기사를 쓰지 못했습니다(무료 LLM 이 막힘) — 재료만 실었습니다. {last or ''}"
            missing.append(cfg["label"])
            if prev:   # v47: 추가판으로 다시 쓰다 실패 — 먼저 쓴 글은 그대로 둔다
                body.update({k: prev.get(k) for k in cfg["keys"] if prev.get(k)})
            continue
        body.update({k: got.get(k) for k in cfg["keys"]})
    use = {"model": " · ".join(dict.fromkeys(models))}
    if not _txt(body.get("lead"), 2000):
        return None, use["model"], "LLM 이 빈 답을 줬습니다 — 재료만 실었습니다."
    syms = {h["symbol"] for h in data["holdings"]}
    etfs = {s["etf"] for s in data["narratives"]}
    story = {"headline": _txt(body.get("headline"), 80), "lead": _txt(body.get("lead"), 4000), "one_line": _txt(body.get("one_line"), 300),
             "companies": [], "sectors": [], "macro": None, "watch": []}
    for c in body.get("companies") or []:
        if isinstance(c, dict) and str(c.get("symbol") or "").upper() in syms and _txt(c.get("body"), 2200):
            story["companies"].append({"symbol": str(c["symbol"]).upper(), "title": _txt(c.get("title"), 60), "body": _txt(c.get("body"), 2200)})
    for s in body.get("sectors") or []:
        if isinstance(s, dict) and str(s.get("etf") or "").upper() in etfs and _txt(s.get("body"), 2000):
            story["sectors"].append({"etf": str(s["etf"]).upper(), "title": _txt(s.get("title"), 60), "body": _txt(s.get("body"), 2000)})
    m = body.get("macro")
    if isinstance(m, dict) and _txt(m.get("body"), 3000):
        story["macro"] = {"title": _txt(m.get("title"), 60), "body": _txt(m.get("body"), 3000)}
    story["watch"] = [w for w in (_txt(w, 240) for w in (body.get("watch") or [])[:6]) if w]
    for key in ("wallstreet", "broadcast", "market_map", "chart_brief"):   # v45: 사전 정리본으로 쓰는 기사 · v46: 시장 지도 읽기 · v68 장표 브리핑 (v70: 전문가 의견 면은 없앰 — 본문에 녹임)
        m = body.get(key)
        story[key] = {"title": _txt(m.get("title"), 60), "body": _txt(m.get("body"), 3000)} if isinstance(m, dict) and _txt(m.get("body"), 3000) else None
    cb = body.get("chart_brief") if isinstance(body.get("chart_brief"), dict) else {}
    story["boxes"] = paper_desk.place_boxes(story, data, cb.get("picks") if isinstance(cb.get("picks"), list) else [])   # v68 [장표 근거 박스] 자리
    ids = {g["id"] for g in data.get("figures") or []}
    places = {"lead", "wallstreet", "macro", "broadcast"}   # 시장 지도 그림은 늘 산업면 머리에 실린다 | {f"company:{x}" for x in syms} | {f"sector:{x}" for x in etfs}
    story["figures"], used_id, used_place = [], set(), set()
    for g in body.get("figures") or []:   # 그림 자리 — 목록에 있는 id · 정해진 자리만, 한 자리에 하나
        if not isinstance(g, dict):
            continue
        gid, place = str(g.get("id") or "").strip(), str(g.get("place") or "").strip()
        if gid in ids and place in places and gid not in used_id and place not in used_place:
            used_id.add(gid); used_place.add(place)
            story["figures"].append({"id": gid, "place": place, "caption": _txt(g.get("caption"), 300)})
    story["fidelity"] = _check_story(story, data)   # v52 재료 대조 — 재료에 없는 숫자·이름이 든 문장은 뺀다
    try:   # v70: 기사 본문 속 장표(그림·표·막대) + 장표 해설(Neon) + IB 출처 배지 + IB 반영 바
        from app.modules.finance import paper_charts
        STATE["progress"] = "장표 해설 쓰는 중 (Gemini 4 Neon)"
        paper_charts.attach(story, data)
    except Exception as e:   # noqa: BLE001 — 장표가 없어도 신문은 낸다
        paper_desk._health("warn", f"본문 장표·IB 배지 실패: {type(e).__name__}: {e}")
    story["missing"] = missing
    return story, (use or {}).get("model"), (f"못 쓴 면: {' · '.join(missing)} (LLM 이 막힘) — 그 면은 재료만 실었습니다. [다시 만들기]로 다시 쓸 수 있습니다." if missing else None)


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
        prev_story = prev_model = None
        if old and not force:
            data, tries, made = _j(old[0]["data"], {}), old[0]["tries"], old[0]["made_at"]
            cutoff, since = old[0]["cutoff"], old[0]["since"]
            ps = _j(old[0]["story"], None)
            late = _late_broadcast(data, day)
            if late:   # v47 추가판: 신문을 낸 뒤 위폴 아침 방송 요약이 들어옴 → 방송가 정리본을 바꿔 끼우고 그 면(산업·경제·방송가)만 다시 쓴다
                data.setdefault("briefing", {})["kr_morning"] = late
                data["supplement"] = {"at": _now(), "what": "위폴 아침 방송 요약이 늦게 들어와 아침 방송가를 다시 씀"}
                if isinstance(ps, dict):
                    ps["missing"] = list(dict.fromkeys((ps.get("missing") or []) + [PARTS["econ"]["label"]]))
                    ps["for_cutoff"] = cutoff
                tries = min(tries, STORY_TRIES - 1)
            if isinstance(ps, dict) and ps.get("missing") and ps.get("for_cutoff") == cutoff:   # 못 쓴 면만 다시
                prev_story, prev_model = ps, old[0]["model"]
        else:
            try:   # v46: 아직 한 번도 안 돌린 사전 정리 갈래가 있으면(직접 [만들기]를 눌렀거나 노트북을 늦게 켠 날) 그것부터 — force 면 못 쓴 갈래도 다시
                have = briefing.today(day)
                todo = [k for k in briefing.KINDS if k not in have or (force and not have[k].get("body"))]
                if todo and not briefing.STATE["running"]:
                    STATE["progress"] = "사전 정리부터 (밤사이 시장 · 사건 · 발언 · 아침 방송)"
                    briefing.run(kinds=todo)
            except Exception:   # noqa: BLE001 — 정리본이 없어도 신문은 낸다
                pass
            try:   # v77: 메타 뮤즈·병철이 넣은 기사·원문 링크 가운데 아직 못 읽은 것을 조판 직전에 읽고 정리 (실패해도 신문은 냄)
                from app.modules.evidence import link_drop
                STATE["progress"] = "넣은 링크 읽고 정리하는 중"
                link_drop.run()
            except Exception:   # noqa: BLE001
                pass
            try:   # v78: 뮤즈 채널 — 대기 링크의 본문·표·장표를 조판 직전에 판독 (실패해도 신문은 냄)
                from app.modules.muse import links as muse
                STATE["progress"] = "뮤즈 링크 판독하는 중"
                muse.run()
            except Exception:   # noqa: BLE001
                pass
            now = _kst()
            cutoff = now.strftime("%Y-%m-%d %H:%M:%S")
            prev = _q("SELECT cutoff FROM fin_paper WHERE day < ? ORDER BY day DESC LIMIT 1", (day,))
            floor = (now - timedelta(days=briefing.BREAK_MAX_DAYS)).strftime("%Y-%m-%d %H:%M:%S")   # v48: 4일 → 7일 (긴 연휴 뒤 첫 거래일에 휴장일 소식까지)
            since = max(prev[0]["cutoff"], floor) if prev else (now - timedelta(hours=24)).strftime("%Y-%m-%d %H:%M:%S")
            data, tries, made = gather(since, cutoff), 0, _now()
            try:   # v48: 휴장 뒤 첫 거래일 — 어느 휴장일들의 소식까지 담았는지 적어 둠
                gap = closes.closed_days_before(now)
                data["after_break"] = {"days": gap, "since": since} if gap else None
            except Exception:   # noqa: BLE001
                data["after_break"] = None
        STATE["progress"] = "기사 쓰는 중 (무료 LLM)"
        story, model, err = write_story(data, prev_story, prev_model)
        if story:
            story["for_cutoff"] = cutoff   # 이 기사가 어느 재료로 쓰였나 (재료를 새로 모으면 지난 기사 면을 이어 쓰지 않게)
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


def _late_broadcast(data: dict, day: str) -> Optional[dict]:
    """신문에 실린 '한국 아침 방송' 정리본에는 위폴 아침 방송이 없는데, 그 뒤에 다시 쓴 정리본에는 있으면 그 새 정리본 (v47)."""
    try:
        have = (((data.get("briefing") or {}).get("kr_morning") or {}).get("body") or {})
        if have.get("top_ok"):
            return None
        new = briefing.today(day).get("kr_morning") or {}
        return new if (new.get("body") or {}).get("top_ok") else None
    except Exception:   # noqa: BLE001
        return None


def _today_row() -> bool:
    return bool(_q("SELECT 1 FROM fin_paper WHERE day = ?", (_kst().strftime("%Y-%m-%d"),)))


def build_gated(force: bool = False, via: str = "auto") -> dict:
    """v74 자동 신문: 오늘 호가 아직 없으면 수집 완료 게이트(paper_gate)를 통과해야만 조판한다.
    이미 낸 호(기사 다시 쓰기·추가판)는 게이트를 이미 지난 것이라 그대로 build."""
    from app.modules.finance import paper_gate
    if _today_row():
        return build(force)
    return paper_gate.run_gated(lambda: build(force), via=via)


def run_background(force: bool = False, gate: bool = False) -> None:
    """gate=True = 자동 스케줄러(v74 게이트를 거침). 화면 [만들기]·API 는 gate=False (병철이 직접 누른 것)."""
    if STATE["running"]:
        raise FinanceError("아침 신문을 이미 만드는 중입니다")

    global _force_next
    force, _force_next = force or _force_next, False

    def go():
        try:
            build_gated(force) if gate else build(force)
        except Exception:   # noqa: BLE001 — STATE 에 남음
            pass
    threading.Thread(target=go, name="fin-paper", daemon=True).start()


def _gate_blocks() -> bool:
    """v74: 게이트가 재시도를 기다리는 중이거나, 오늘 최종 HOLD 로 멈췄으면 자동 신문을 다시 시작하지 않는다."""
    try:
        from app.modules.finance import paper_gate
        return paper_gate._lock.locked() or paper_gate.held_today()
    except Exception:   # noqa: BLE001
        return False


def due() -> bool:
    global _wait_since
    if STATE["running"]:
        return False
    now = _kst()
    if (now.hour, now.minute) < paper_desk.paper_time():   # v68: MORNING_PAPER_TIME (기본 11:00)
        _wait_since = None
        return False
    row = _q("SELECT story, tries, updated_at FROM fin_paper WHERE day = ?", (now.strftime("%Y-%m-%d"),))
    if not row and not closes.is_kr_trading_day(now):   # v48: 휴장일(토·일·공휴일)에는 신문을 내지 않는다 — 그 사이 소식은 다음 거래일 호가 모두 담음. 화면 [만들기]로는 낼 수 있음
        return False
    if not row and _gate_blocks():   # v74 수집 완료 게이트 — 재시도 대기 중 · 오늘 최종 보류
        return False
    if not row:
        # 호재·악재 정리(7시)·내러티브 살피기(8시)가 돌고 있거나 밀려 있으면 끝나기를 기다린다 (WAIT_MIN 분까지)
        busy = news.STATE["running"] or narrative.STATE["running"] or briefing.STATE["running"]
        try:   # v45: 아침 사전 정리(밤사이 미국 시장 · 전문가 코멘트 · 한국 아침 방송)가 끝나야 그 정리본을 실을 수 있다
            busy = busy or news.due() or narrative.due() or briefing.waiting()
        except Exception:   # noqa: BLE001
            pass
        if busy:
            _wait_since = _wait_since or now
            if (now - _wait_since).total_seconds() < WAIT_MIN * 60:
                return False
        _wait_since = None
        return True
    r = row[0]
    if now.hour < SUPPLEMENT_UNTIL and not (news.STATE["running"] or narrative.STATE["running"] or briefing.STATE["running"]):
        try:   # v47 추가판: 위폴 아침 방송이 신문보다 늦게 정리됨 → 방송가 면을 다시
            full = _q("SELECT data FROM fin_paper WHERE day = ?", (now.strftime("%Y-%m-%d"),))
            if full and _late_broadcast(_j(full[0]["data"], {}), now.strftime("%Y-%m-%d")):
                return True
        except Exception:   # noqa: BLE001
            pass
    try:   # v53: 인터넷이 끊긴 채로 만든 호(기사 못 씀 · 재료 빠짐) — 연결이 돌아오면 10분 간격으로 재료부터 다시
        from app.core import net
        global _force_next
        full = _q("SELECT data, error, tries, updated_at FROM fin_paper WHERE day = ?", (now.strftime("%Y-%m-%d"),))[0]
        off = net.count_offline((_j(full["data"], {}) or {}).get("errors") or []) + (1 if net.is_offline_error(full["error"]) else 0)
        age = (now - datetime.strptime(full["updated_at"], "%Y-%m-%d %H:%M:%S")).total_seconds()
        if off and full["tries"] < STORY_TRIES + OFFLINE_REBUILDS and age > OFFLINE_RETRY_MIN * 60 and net.online() \
                and not (news.STATE["running"] or narrative.STATE["running"] or briefing.STATE["running"]):
            _force_next = True
            return True
    except Exception:   # noqa: BLE001
        pass
    whole = bool(r["story"]) and not (_j(r["story"], {}) or {}).get("missing")   # v46.2: 못 쓴 면이 남은 기사도 45분 뒤 그 면만 다시
    if whole or r["tries"] >= STORY_TRIES or news.STATE["running"] or narrative.STATE["running"] or briefing.STATE["running"]:
        return False
    try:   # 기사를 못 썼으면 45분 뒤부터 다시 (재료는 그대로)
        return (now - datetime.strptime(r["updated_at"], "%Y-%m-%d %H:%M:%S")).total_seconds() > STORY_RETRY_MIN * 60
    except ValueError:
        return False


def seconds_to_next() -> float:
    """다음 신문 시각(MORNING_PAPER_TIME, 기본 11:00)까지 남은 초 (scheduler 가 그때 맞춰 깨려고)."""
    now = _kst()
    h, m = paper_desk.paper_time()
    t = now.replace(hour=h, minute=m, second=20, microsecond=0)
    if t <= now:
        t += timedelta(days=1)
    return (t - now).total_seconds()


def waiting() -> bool:
    """신문 시각은 지났는데 오늘 호가 아직 없다(모으기가 끝나기를 기다리는 중) — scheduler 가 자주 확인하려고."""
    now = _kst()
    return ((now.hour, now.minute) >= paper_desk.paper_time() and not STATE["running"] and closes.is_kr_trading_day(now)
            and not _q("SELECT 1 FROM fin_paper WHERE day = ?", (now.strftime("%Y-%m-%d"),)) and not _gate_blocks())


# ---------------------------------------------------------------- 읽기 (화면)

def view(day: Optional[str] = None) -> dict:
    days = [r["day"] for r in _q("SELECT day FROM fin_paper ORDER BY day DESC LIMIT 120")]
    row = _q("SELECT * FROM fin_paper WHERE day = ?", (day,)) if day else _q("SELECT * FROM fin_paper ORDER BY day DESC LIMIT 1")
    out = {"days": days, "state": dict(STATE), "hour": paper_desk.paper_time()[0], "time": paper_desk.time_label(), "not_advice": NOT_ADVICE, "today": _kst().strftime("%Y-%m-%d"), "paper": None,
           "closed_today": not closes.is_kr_trading_day(), "closed_before": closes.closed_days_before(),
           "pre": {"state": dict(briefing.STATE), "prio_waiting": briefing.prio_waiting(),
                   "kinds": {k: {"label": v["label"], "at": f"{v['at'][0]:02d}:{v['at'][1]:02d}", "prefer": v["prefer"]} for k, v in briefing.KINDS.items()}}}
    if row:
        r = row[0]
        out["paper"] = {"day": r["day"], "cutoff": r["cutoff"], "since": r["since"], "data": _j(r["data"], {}), "story": _j(r["story"], None),
                        "model": r["model"], "error": r["error"], "tries": r["tries"], "made_at": r["made_at"], "updated_at": r["updated_at"],
                        "edition": _q("SELECT COUNT(*) n FROM fin_paper WHERE day <= ?", (r["day"],))[0]["n"]}
        if r["day"] == out["today"]:   # v55: 오늘 호의 방송면은 열 때마다 다시 셈 (신문보다 늦게 끝난 방송·장표도) — 다음 호가 같은 방송을 다시 싣지 않게 저장
            try:
                d = out["paper"]["data"]
                new = shows(r["since"], None, r["day"])
                if [x["note_id"] for x in new["items"]] != [x["note_id"] for x in (d.get("shows") or {}).get("items") or []] or \
                        sum(len(p["charts"]) for x in new["items"] for p in x["parts"]) != sum(len(p["charts"]) for x in (d.get("shows") or {}).get("items") or [] for p in x.get("parts") or []):
                    d["shows"] = new
                    c = _conn()
                    try:
                        with c:
                            c.execute("UPDATE fin_paper SET data = ? WHERE day = ?", (json.dumps(d, ensure_ascii=False), r["day"]))
                    finally:
                        c.close()
                else:
                    d["shows"] = new
            except Exception:   # noqa: BLE001
                pass
    return out
