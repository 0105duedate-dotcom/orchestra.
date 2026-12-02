"""리포트 대결 (v47, 병철 요청 2026-11-13 '내가 보유한 기업에 대한 매수리포트와 매도리포트끼리 대결하도록 하는 시스템도 만들면 좋겠어. 이거는 신문 말고 따로').

※ v56(2026-11-19): 두 편 = 롱 편(매수 리포트 + 검증된 롱뷰 의견) · 숏 편(매도 리포트 + 검증된 숏뷰 의견). 의견은 opinions.py(여러 매체에서 사람이 직접 한 말,
  프로그램이 일곱 가지로 검증). 여는 주장 앞에 진영 종합(camp). 화면 낱말 '매수 편·매도 편' → '롱 편·숏 편', 기울기 '매수 쪽·매도 쪽' → '롱 쪽·숏 쪽'.

낱말부터:
  매수 리포트 = fin_views(애널리스트·기관 견해 — 증권사 보고서를 Claude 가 요약해 넣어 둔 것) 가운데 그 종목을 좋게 보는 것(관점 '긍정').
  매도 리포트 = 같은 표에서 나쁘게 보는 것(관점 '부정' — 매도·비중축소 의견, 적정 가치가 주가보다 낮다는 보고서 등).
  관점이 '중립'·'혼합'인 리포트는 어느 편도 아니므로 '심판석 참고'로 따로 둔다.
  쟁점 = 두 편이 같은 회사를 두고 서로 다른 결론을 내는 지점 (예: 'AI 설비투자가 이익으로 돌아오나').
  대결 = 두 편의 리포트를 쟁점마다 맞세워, 누가 무엇을 근거로 무엇을 주장하는지와 지금까지 나온 사실이 어느 쪽을 받치는지 나란히 보는 것.

※ v49(2026-11-15)부터 대결은 '쟁점 중심'(쟁점 정하기 → 여는 주장 → 논박 → 방어 → 심판, LLM 여덟 번, 구독 Claude 먼저) — 아래 '어떻게'는 v47 의 옛 흐름이고 새 흐름은 상수 위 주석과 docs/modules/finance.md v49.
어떻게 (v47 — 종목 하나 = 무료 LLM 다섯 번, 편마다 다른 통로):
  0) 재료 모으기 — LLM 없이: 리포트(REPORT_DAYS 일 안, 편마다 REPORT_MAX 건) · 리포트가 나온 뒤 주가(fin_ohlc 종가) · 최근 호재·악재(fin_news 강한 것부터, 매수 편에는 호재·매도 편에는 악재)
     · 사실(최근 분기 실적 fin_reports · 주가 1·3·6개월 · 다음 실적 발표일). 재료마다 번호(R = 리포트, N = 기사, F = 사실)를 붙여 LLM 이 근거로 가리키게 한다.
  1) 여는 주장 — 매수 편 변호인(먼저 쓸 통로 mistral) · 매도 편 변호인(gemma): 자기 편 재료만으로 가장 강한 논거 3~5개 + 스스로 인정하는 약한 고리.
  2) 반박 — 서로 상대의 논거를 보고 하나씩 반박하거나 '인정'.
  3) 심판(openrouter) — 쟁점 3~6개: 매수 편 말 · 매도 편 말 · 지금까지의 근거 · 기울기(매수 쪽|매도 쪽|팽팽|아직 모름) · 다음에 확인할 것. 양쪽 다 재료가 없어 못 다룬 것(blind).
  한 편에 리포트가 한 건도 없으면 그 편은 기사(호재·악재)만으로 세우고 화면에 '리포트 없음'을 밝힌다 — 리포트는 Claude 에게 '○○ 매도 리포트 찾아줘'로 더한다(MCP add_market_view).
언제: 화면 [대결 붙이기](종목 하나) · [새 리포트가 들어온 종목 모두]. 자동: 저녁 AUTO_HOUR(21시) 뒤 하루 한 번, 마지막 대결 뒤 새 리포트가 들어온 종목만 AUTO_MAX 개까지
  (아침 신문 흐름과 무료 LLM 을 다투지 않게 저녁에).
표 fin_duels(대결 한 번 = 한 줄: material · rounds JSON). 지난 대결을 지우지 않아 '리포트가 바뀌며 쟁점이 어떻게 달라졌나'가 남는다(400일).
규칙: 재료에 있는 것만. 사라·팔라 없음 — 심판은 '누가 이겼다'가 아니라 쟁점마다 근거의 기울기와 확인할 것을 적는다. 사고팔지는 병철이 정한다(결정 kind=결정 기록 없음).
  계좌 종목이 담기므로 MCP 도구는 만들지 않는다.
"""
from __future__ import annotations

import json
import re
import threading
import time
from datetime import datetime, timedelta
from typing import Optional

from app.core.db import get_conn
from app.modules.finance import narrative, news, opinions
from app.modules.finance.collect import FinanceError

# v49 (병철 2026-11-15 '대결의 질이 좋지 못함 — 팔란티어라면 주요 쟁점은 매출 성장이 지속될 수 있는가 · 중간선거 결과로 정부 매출이 감소할 가능성 · fwd PER 이 정당화 가능한가 이고,
#   주장의 핵심 근거를 서로 논박하는 결과가 나와야 하는데 각자 할 말만 하는 인상 · 번역이 안 된 부분이 있음'):
#   대결을 '쟁점 중심'으로 다시 짰다. ① 쟁점 정하기(병철이 적은 쟁점이 맨 앞, 그대로) → 쟁점마다 찾아 온 기사 → ② 두 편이 같은 쟁점에 답하고 '핵심 근거 하나'를 건다
#   → ③ 서로 상대의 그 핵심 근거를 직접 논박(각자 할 말 금지) → ④ 논박당한 편이 자기 핵심 근거를 방어 → ⑤ 심판이 쟁점마다 두 핵심 근거가 버텼는지·흔들렸는지·무너졌는지 가림.
#   글은 Claude(구독, textllm.claude_once)가 먼저 쓰고 안 되면 무료 통로. 한국어가 아닌 답은 버리고 다른 통로에 다시 묻는다(_ko_ok).
# v56 (병철 2026-11-19 '리포트 뿐만 아니라 여러 매체에서 나오는 검증된 의견들도 종합해서 롱뷰 숏뷰 정리 — 롱 보고서와 롱뷰 의견들 종합,
#   숏 보고서랑 숏뷰 의견들 종합해서 대결. 의견들은 정확히 검증된 것으로'):
#   두 편을 '롱 편(매수 리포트 + 검증된 롱뷰 의견)' · '숏 편(매도 리포트 + 검증된 숏뷰 의견)' 으로. 의견은 opinions.py 가 모으고 프로그램이 일곱 가지로 검증한다
#   (원문 그대로 · 말한 사람 · 소속 · 이 회사 얘기 · 방향 근거 · 번역 대조 · 날짜). 여는 주장에서 편마다 '진영 종합'(camp — 리포트·의견이 함께 미는 논지와 받치는 재료 번호)을 먼저 쓰고,
#   받치는 번호가 정말 그 편 재료인지 프로그램이 본다. rounds.v = 3. 재료 번호 O = 검증된 의견.
REPORT_DAYS = 240          # 이보다 오래된 리포트는 대결에 올리지 않는다
REPORT_MAX = 6             # 편마다 리포트 수
NEWS_DAYS = 30
NEWS_MAX = 7               # 편마다 기사 수
AUTO_HOUR = 21
AUTO_MAX = 2               # 자동으로 하루에 붙이는 종목 수 (무료 LLM 을 아낌)
KEEP_DAYS = 400
RETRY_WAIT_S = 40
SIDES = {"bull": {"label": "롱 편", "report": "매수 리포트", "view": "롱뷰", "stance": "긍정", "tone": "호재", "prefer": "claude", "alt": "mistral"},
         "bear": {"label": "숏 편", "report": "매도 리포트", "view": "숏뷰", "stance": "부정", "tone": "악재", "prefer": "claude", "alt": "gemma"}}
JUDGE_PREFER = "claude"    # 쟁점 정하기·심판. config finance.json "duel_prefer": {"bull": "mistral", "bear": "gemma", "judge": "openrouter"} 로 바꿀 수 있음 ("claude" = 구독 Claude)
JUDGE_ALT = "openrouter"
LEANS = ("롱 쪽", "숏 쪽", "팽팽", "아직 모름")
OLD_LEANS = {"매수 쪽": "롱 쪽", "매도 쪽": "숏 쪽"}   # v49 대결(rounds.v 2)의 낱말
HOLDS = ("버팀", "흔들림", "무너짐")
ISSUE_MAX = 5              # 한 대결의 쟁점 수 (병철이 적은 쟁점 포함)
MY_ISSUE_MAX = 5
ISSUE_NEWS = 5             # 쟁점마다 찾아 오는 기사 수 (Google 뉴스, 최근 ISSUE_NEWS_DAYS 일)
ISSUE_NEWS_DAYS = 45
DOSSIER_KEYS = (("financials", "재무"), ("valuation", "가치평가"), ("risks", "위험"), ("business", "사업"), ("moat", "해자"), ("analysts", "애널리스트"))
DOSSIER_CHARS = 1500       # 심층 분석 칸마다 주는 글자 수
SEED_ISSUES = {"PLTR": ["매출 성장이 지속될 수 있는가", "중간선거 결과로 정부 매출이 감소할 가능성", "선행(forward) PER 이 정당화될 수 있는가"]}   # 병철이 2026-11-15 채팅에서 말한 쟁점 — 표가 비어 있을 때 한 번만 넣음
NOTE = ("리포트 대결은 증권사·기관 리포트 요약(애널리스트 견해)과 여러 매체에 실린 검증된 의견(사람이 직접 한 말 — 원문 대조를 거침), 최근 호재·악재를 LLM 이 롱 편·숏 편으로 나눠 맞세운 것입니다. "
        "의견의 '검증'은 그 말을 정말 그 사람이 그렇게 했는지에 대한 확인이지, 그 말이 맞다는 뜻이 아닙니다. 한쪽 논리를 일부러 가장 강하게 세운 글이라 "
        "그대로 믿으면 안 되고, 사거나 팔라는 뜻이 아닙니다 — 쟁점마다 '다음에 확인할 것'을 직접 확인하세요.")

SCHEMA = """
CREATE TABLE IF NOT EXISTS fin_duels (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    symbol     TEXT NOT NULL,
    day        TEXT NOT NULL,              -- 한국 날짜
    material   TEXT NOT NULL,              -- 재료 (JSON: bull·bear·bench 리포트, 기사, 사실)
    rounds     TEXT,                       -- 대결 (JSON: open·rebut·judge) — 못 썼으면 NULL
    model      TEXT,
    error      TEXT,
    made_at    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS fin_duels_sym ON fin_duels(symbol, id);
CREATE TABLE IF NOT EXISTS fin_duel_issues (  -- v49: 병철이 직접 적은 쟁점 (종목마다) — 대결의 맨 앞 쟁점이 된다
    symbol     TEXT PRIMARY KEY,
    issues     TEXT NOT NULL,              -- JSON ["쟁점 한 줄", …]
    updated_at TEXT NOT NULL
);
"""

_lock = threading.Lock()
STATE = {"running": False, "progress": None, "error": None, "symbol": None}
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


def _has(table: str) -> bool:
    return bool(_q("SELECT name FROM sqlite_master WHERE name = ?", (table,)))


def _txt(v, n: int) -> str:
    s = re.sub(r"[ \t]+", " ", str(v or "")).strip()[:n]
    return "" if _ADVICE.search(s) else s


# ---------------------------------------------------------------- 재료 모으기 (LLM 없이)

def _close_on(sym: str, day: str) -> Optional[tuple[str, float]]:
    r = _q("SELECT date, close FROM fin_ohlc WHERE symbol = ? AND date >= ? AND close IS NOT NULL ORDER BY date LIMIT 1", (sym, day))
    return (r[0]["date"], float(r[0]["close"])) if r else None


def _last_close(sym: str) -> Optional[tuple[str, float]]:
    r = _q("SELECT date, close FROM fin_ohlc WHERE symbol = ? AND close IS NOT NULL ORDER BY date DESC LIMIT 1", (sym,))
    return (r[0]["date"], float(r[0]["close"])) if r else None


def _reports(sym: str) -> dict:
    """그 종목의 리포트를 편으로 나눔 → {bull: [...], bear: [...], bench: [...]}. 리포트마다 나온 뒤 주가 등락(since_pct)."""
    out = {"bull": [], "bear": [], "bench": []}
    if not _has("fin_views"):
        return out
    since = (_kst() - timedelta(days=REPORT_DAYS)).strftime("%Y-%m-%d")
    last = _last_close(sym)
    from app.modules.finance import report_hunt   # v63: 논리 줄(logic)·찾은 경로(origin) 칸
    report_hunt.ensure()
    for r in _q("SELECT id, house, analyst, stance, horizon, summary, key_numbers, source, url, as_of, created_at, logic, origin FROM fin_views WHERE scope = '기업' AND target = ? "
                "AND COALESCE(as_of, substr(created_at, 1, 10)) >= ? ORDER BY COALESCE(as_of, substr(created_at, 1, 10)) DESC, id DESC", (sym, since)):
        side = "bull" if r["stance"] == "긍정" else "bear" if r["stance"] == "부정" else "bench"
        if len(out[side]) >= REPORT_MAX:
            continue
        day = r["as_of"] or r["created_at"][:10]
        r["day"] = day
        base = _close_on(sym, day)
        r["since_pct"] = round((last[1] / base[1] - 1) * 100, 2) if last and base and base[1] and last[0] > base[0] else None
        r["since_from"] = base[0] if base else None
        r["summary"] = _clean(r["summary"] or "", 900)
        r["key_numbers"] = _clean(r["key_numbers"] or "", 300)
        r["logic"] = [p for p in (_j(r.get("logic"), []) or []) if isinstance(p, dict)][:5]
        out[side].append(r)
    return out


def _news(sym: str, tone: str) -> list[dict]:
    since = (_kst() - timedelta(days=NEWS_DAYS)).strftime("%Y-%m-%d")
    news._conn().close()   # fin_news 의 새 칸(key 등)이 있게
    rows = _q("SELECT id, title, title_ko, url, publisher, published, strength, topic, why, key, key_why, tday, move FROM fin_news WHERE symbol = ? AND tone = ? AND same_as IS NULL "
              "AND day >= ? ORDER BY COALESCE(key, 0) DESC, COALESCE(strength, 0) DESC, published DESC LIMIT ?", (sym, tone, since, NEWS_MAX))
    return [{**r, "title": r["title_ko"] or r["title"], "why": _clean(r["key_why"] or r["why"] or "", 240)} for r in rows]


def _facts(sym: str) -> list[dict]:
    """두 편이 함께 보는 사실 — 주가 흐름 · 최근 분기 실적 · 다음 실적 발표일. [{text, kind}]"""
    out = []
    px = _q("SELECT date, close FROM fin_ohlc WHERE symbol = ? AND close IS NOT NULL ORDER BY date DESC LIMIT 130", (sym,))
    if len(px) > 21:
        last = px[0]
        mv = lambda n: round((last["close"] / px[n]["close"] - 1) * 100, 1) if len(px) > n and px[n]["close"] else None
        hi = max(p["close"] for p in px)
        out.append({"kind": "주가", "text": f"주가 {last['date']} 종가 {last['close']:,.2f} — 1개월(21거래일) {_pc(mv(21))} · 3개월(63거래일) {_pc(mv(63))} · 6개월(126거래일) {_pc(mv(126))} · "
                                              f"최근 6개월 고점 대비 {_pc(round((last['close'] / hi - 1) * 100, 1))}"})
    if _has("fin_reports"):
        qs = _q("SELECT fy, fq, announce_date, revenue, op_income, net_income, eps_gaap FROM fin_reports WHERE ticker = ? AND revenue IS NOT NULL "
                "ORDER BY period_end DESC LIMIT 5", (sym,))
        for q in qs[:4]:
            yo = _q("SELECT revenue, op_income FROM fin_reports WHERE ticker = ? AND fy = ? AND fq = ? AND revenue IS NOT NULL", (sym, (q["fy"] or 0) - 1, q["fq"]))
            g = round((q["revenue"] / yo[0]["revenue"] - 1) * 100, 1) if yo and yo[0]["revenue"] else None
            opm = round(q["op_income"] / q["revenue"] * 100, 1) if q.get("op_income") is not None and q["revenue"] else None
            out.append({"kind": "실적", "text": f"FY{q['fy']} Q{q['fq']} (발표 {q['announce_date'] or '?'}): 매출 {q['revenue'] / 1e9:,.2f}십억 달러" + (f" (전년 같은 분기 대비 {_pc(g)})" if g is not None else "")
                                                + (f" · 영업이익률 {opm}%" if opm is not None else "") + (f" · 희석 EPS {q['eps_gaap']:.2f}" if q.get("eps_gaap") is not None else "")})
    if _has("fin_estimates"):
        e = _q("SELECT announce_date, announce_time, eps_avg, rev_avg, eps_n FROM fin_estimates WHERE ticker = ? AND horizon = '분기' AND announce_date >= ? ORDER BY announce_date LIMIT 1",
               (sym, _kst().strftime("%Y-%m-%d")))
        if e:
            out.append({"kind": "일정", "text": f"다음 실적 발표 {e[0]['announce_date']} {e[0]['announce_time'] or ''}".strip()
                                                + (f" — 시장 예상(컨센서스) EPS {e[0]['eps_avg']}" + (f" (애널리스트 {e[0]['eps_n']}명)" if e[0].get("eps_n") else "") if e[0].get("eps_avg") is not None else "")})
    return out


def _pc(v) -> str:
    return "–" if v is None else f"{v:+.1f}%"


def my_issues(sym: str) -> list[str]:
    r = _q("SELECT issues FROM fin_duel_issues WHERE symbol = ?", (sym,))
    if r:
        return [x for x in (_j(r[0]["issues"], []) or []) if isinstance(x, str) and x.strip()][:MY_ISSUE_MAX]
    if sym in SEED_ISSUES:
        set_my_issues(sym, SEED_ISSUES[sym])
        return list(SEED_ISSUES[sym])
    return []


def set_my_issues(sym: str, issues: list[str]) -> list[str]:
    """병철이 화면에 적은 쟁점을 저장 (한 줄에 하나, MY_ISSUE_MAX 개까지). 대결의 맨 앞 쟁점으로 그대로 쓰인다."""
    sym = str(sym or "").upper().strip()
    out = []
    for x in issues or []:
        t = re.sub(r"\s+", " ", str(x or "")).strip(" -·•\t")[:120]
        if t and t not in out:
            out.append(t)
    out = out[:MY_ISSUE_MAX]
    c = _conn()
    try:
        with c:
            c.execute("INSERT OR REPLACE INTO fin_duel_issues (symbol, issues, updated_at) VALUES (?,?,?)", (sym, json.dumps(out, ensure_ascii=False), _now()))
    finally:
        c.close()
    return out


def _dossier(sym: str) -> list[dict]:
    """⑧ 기업 심층 분석의 가장 새 완성본에서 재무·가치평가·위험 등 칸의 앞부분 (두 편이 함께 보는 배경 — Claude 가 쓴 글이라 사실과 해석이 섞여 있음)."""
    if not _has("fin_dossier_versions"):
        return []
    v = _q("SELECT id, n, as_of_period FROM fin_dossier_versions WHERE ticker = ? AND state = '완성' ORDER BY n DESC LIMIT 1", (sym,))
    if not v:
        return []
    rows = {r["key"]: r["body"] for r in _q("SELECT key, body FROM fin_dossier_sections WHERE version_id = ?", (v[0]["id"],))}
    out = []
    for key, label in DOSSIER_KEYS:
        body = re.sub(r"[#*`>|]+", " ", rows.get(key) or "")
        body = re.sub(r"\s+", " ", body).strip()
        if len(body) > 200:
            out.append({"key": key, "label": label, "text": body[:DOSSIER_CHARS], "version": v[0]["n"], "period": v[0]["as_of_period"]})
    return out


def _issue_news(name: str, sym: str, queries: list[tuple[str, str]], seen: set) -> list[dict]:
    """쟁점 하나를 두고 Google 뉴스에서 찾아 온 기사 (제목·짧은 요약만). queries = [(lang, 검색어)]."""
    out = []
    for lang, q in queries:
        try:
            rows = news._rss(news._google(f"{q} when:{ISSUE_NEWS_DAYS}d", lang), f"google_{lang}")[:8]
        except Exception:   # noqa: BLE001 — 한 검색이 막혀도 나머지로
            continue
        for x in rows:
            k = news._title_key(x["title"])
            if len(k) < 10 or k in seen:
                continue
            seen.add(k)
            out.append({"title": x["title"], "snippet": _clean(x.get("snippet") or "", 220), "url": x["url"], "publisher": x.get("publisher"), "published": x.get("published")})
    out.sort(key=lambda x: x.get("published") or "", reverse=True)
    return out[:ISSUE_NEWS]


def material(sym: str, name: Optional[str] = None, ops: Optional[dict] = None) -> dict:
    """ops = opinions.collect() 결과 (대결을 붙일 때만 모음 — 기사 본문·자막을 받아 오느라 오래 걸려서). 없으면 의견 칸은 비어 있다."""
    rep = _reports(sym)
    ops = ops or {}
    m = {"symbol": sym, "name": name or sym, **rep, "news": {"bull": _news(sym, "호재"), "bear": _news(sym, "악재")}, "facts": _facts(sym),
         "dossier": _dossier(sym), "my_issues": my_issues(sym), "issue_news": [],
         "opinions": {k: list(ops.get(k) or []) for k in ("bull", "bear", "bench")}, "opinion_check": ops.get("check")}
    # 번호: R1.. 리포트(매수 → 매도 → 심판석) · N1.. 기사(호재 → 악재) · F1.. 사실 — 화면과 LLM 이 같은 번호를 쓴다
    i = 0
    for side in ("bull", "bear", "bench"):
        for r in m[side]:
            i += 1
            r["ref"] = f"R{i}"
    i = 0
    for side in ("bull", "bear"):
        for x in m["news"][side]:
            i += 1
            x["ref"] = f"N{i}"
    for i, f in enumerate(m["facts"], 1):
        f["ref"] = f"F{i}"
    for i, d in enumerate(m["dossier"], 1):
        d["ref"] = f"D{i}"
    i = 0
    for side in ("bull", "bear", "bench"):
        for o in m["opinions"][side]:
            i += 1
            o["ref"] = f"O{i}"
    m["counts"] = {"bull": len(m["bull"]), "bear": len(m["bear"]), "bench": len(m["bench"]), "good": len(m["news"]["bull"]), "bad": len(m["news"]["bear"]),
                   "op_bull": len(m["opinions"]["bull"]), "op_bear": len(m["opinions"]["bear"]), "op_bench": len(m["opinions"]["bench"])}
    m["latest_view_id"] = max([r["id"] for s in ("bull", "bear", "bench") for r in m[s]] or [0])
    return m


# ---------------------------------------------------------------- 대결 (무료 LLM)

def _rep_line(r: dict) -> str:
    return (f"[{r['ref']}] {r.get('house') or '기관 미상'}" + (f" · {r['analyst']}" if r.get("analyst") else "") + f" · {r['day']} · 관점 {r['stance']}" + (f" · 기간 {r['horizon']}" if r.get("horizon") else "")
            + (f" · 리포트 뒤 주가 {_pc(r['since_pct'])}" if r.get("since_pct") is not None else "") + (f" · 찾은 경로 {r['origin']}" if r.get("origin") else "")
            + f"\n    {(r['summary'].split('논리: ')[0].strip() or '(결론 한 줄 없음)') if r.get('logic') else r['summary']}" + (f"\n    숫자: {r['key_numbers']}" if r.get("key_numbers") else "")
            + "".join(f"\n    논리 {i}: {p.get('ko') or ''}\n      원문: \"{(p.get('quote') or '')[:320]}\" — {p.get('outlet') or ''}" + ("" if p.get("checked") else " (원문 대조 못 함)")
                      for i, p in enumerate(r.get("logic") or [], 1)))


def _news_line(x: dict) -> str:
    return (f"[{x['ref']}] {(x.get('published') or '')[:10]} {x.get('publisher') or ''} — {x['title']}" + (f" (강도 {x['strength']})" if x.get("strength") else "")
            + (f" ★그날 주가 {_pc(x['move'])} 에 기여했다고 평가" if x.get("key") and x.get("move") is not None else "") + (f" — {x['why']}" if x.get("why") else ""))


def _op_line(o: dict) -> str:
    who = o["who"] + (f"({', '.join(x for x in (o.get('org'), o.get('role')) if x)})" if o.get("org") or o.get("role") else "")
    return (f"[{o['ref']}] {who} · {o.get('publisher') or ''} · {(o.get('published') or '')[:10]} · {o['kind']}" + (" · 회사 사람의 말" if o.get("insider") else "")
            + (f" · 같은 말을 실은 매체 {len(o['outlets'])}곳" if len(o.get("outlets") or []) > 1 else "") + (" · 자동 자막" if o.get("auto_subs") else "")
            + f"\n    원문: \"{o['quote']}\"" + (f"\n    번역: {o['ko']}" if o.get("ko") else "") + (f"\n    요지: {o['point']}" if o.get("point") else "")
            + (f"\n    자리: {o['context']}" if o.get("context") else ""))


def _facts_block(m: dict) -> str:
    return "\n".join(f"[{f['ref']}] {f['text']}" for f in m["facts"]) or "(사실 자료 없음)"


RULES = ("규칙: ① 아래 재료에 없는 사실·숫자를 지어내지 마세요. 리포트·의견의 말은 '○○(기관)은 …라고 본다', '○○(소속)은 …라고 말했다'처럼 누구 말인지 밝혀 '주장'으로, 주가·실적 숫자는 사실로 씁니다. "
         "② 모든 글은 한국어로 씁니다 — 영어 문장을 쓰지 마세요(회사·사람·제품 이름과 RPO·PER 같은 약어만 원어 그대로, 약어는 처음 나올 때 괄호로 뜻을 풉니다). "
         "③ 읽는 사람(통계학과 대학생)에게 사거나 팔라고 권하지 않습니다 — 당신은 토론에서 한쪽 논리를 가장 잘 대변할 뿐입니다. "
         "④ src 에는 근거로 쓴 재료 번호만 적습니다(R = 리포트, O = 검증된 의견(사람이 직접 한 말), N = 종목 기사, X = 쟁점 기사, F = 사실, D = 심층 분석 — 예: [\"R1\", \"O2\", \"F2\"]). "
         "⑤ 의견(O)은 '그 사람이 정말 그렇게 말했다'까지만 확인된 것입니다 — 말의 내용이 맞는지는 사실(F)·실적과 맞대 보세요.\n")


def _block(title: str, lines: list[str], empty: str = "(없음)") -> str:
    return f"===== {title} =====\n" + ("\n".join(lines) or empty) + "\n"


def _shared(m: dict) -> str:
    """두 편이 함께 보는 재료: 사실 · 쟁점마다 찾아 온 기사 · 심층 분석."""
    xs = [f"[{x['ref']}] (쟁점 {x['issue']}) {(x.get('published') or '')[:10]} {x.get('publisher') or ''} — {x['title']}" + (f" — {x['snippet']}" if x.get("snippet") else "") for x in m.get("issue_news") or []]
    ds = [f"[{d['ref']}] {d['label']}: {d['text']}" for d in m.get("dossier") or []]
    bench = [_op_line(o) for o in (m.get("opinions") or {}).get("bench") or []]
    return (_block("사실 (orchestra 가 가진 주가·실적 숫자)", [f"[{f['ref']}] {f['text']}" for f in m["facts"]])
            + (_block("심판석 참고 의견 (중립이거나 회사 사람의 말 — 어느 편도 아님, 검증된 말)", bench) if bench else "")
            + _block("쟁점마다 찾아 온 최근 기사 (제목·요약만 — 기사의 주장)", xs)
            + _block("기업 심층 분석 발췌 (orchestra 에 있는 글 — 숫자는 사실, 해석은 그 글의 견해)", ds))


def _side_material(m: dict, side: str) -> str:
    s = SIDES[side]
    ops = (m.get("opinions") or {}).get(side) or []
    return (_block(f"{s['label']}의 {s['report']} ({len(m[side])}건)", [_rep_line(r) for r in m[side]], f"(리포트 없음 — 아래 {s['view']} 의견·{s['tone']} 기사와 함께 보는 재료로 세웁니다)")
            + _block(f"{s['label']}의 검증된 {s['view']} 의견 ({len(ops)}건 — 여러 매체에서 사람이 직접 한 말, 원문 대조를 거침)", [_op_line(o) for o in ops], "(검증을 통과한 의견 없음)")
            + _block(f"최근 {s['tone']} 기사", [_news_line(x) for x in m["news"][side]]))


def _frame_prompt(m: dict) -> str:
    mine = m.get("my_issues") or []
    return (f"당신은 토론 대회의 진행자입니다. 종목: {m['name']} ({m['symbol']}). 롱 편(매수 리포트 + 롱뷰 의견)과 숏 편(매도 리포트 + 숏뷰 의견)이 맞붙을 '쟁점'을 정하세요.\n"
            "쟁점 = 두 편이 같은 물음에 서로 다른 답을 내는 지점. 주가에 중요한 것부터, 서로 겹치지 않게. 모든 글은 한국어로.\n"
            + (f"※ 이 종목의 주인이 직접 적은 쟁점 {len(mine)}개가 있습니다. 이것들을 순서와 뜻을 바꾸지 말고 맨 앞에 그대로 넣으세요(mine: true): " + " / ".join(f"({i}) {x}" for i, x in enumerate(mine, 1)) + "\n" if mine else "")
            + f"- issues: 모두 {max(3, min(ISSUE_MAX, len(mine) + 2))}개 안팎(최대 {ISSUE_MAX}) [{{q: 쟁점을 물음 한 문장으로, why: 왜 이 종목 주가에 중요한지 한 문장(낯선 말은 풀어서), "
            "mine: 주인이 적은 쟁점이면 true, find_ko: 이 쟁점의 최근 근거 기사를 찾을 한국어 검색어(회사 이름 포함, 4~6낱말), find_en: 같은 뜻의 영어 검색어(회사 영어 이름 포함)}]\n\n"
            + _side_material(m, "bull") + _side_material(m, "bear")
            + _block("사실", [f"[{f['ref']}] {f['text']}" for f in m["facts"]])
            + 'JSON 으로만: {"issues": [{"q": "", "why": "", "mine": false, "find_ko": "", "find_en": ""}]}')


def _issues_block(issues: list[dict]) -> str:
    return _block("쟁점", [f"쟁점 {i}. {x['q']}" + (f" — {x['why']}" if x.get("why") else "") + (" 〔주인이 직접 적은 쟁점〕" if x.get("mine") else "") for i, x in enumerate(issues, 1)])


def _open_prompt(m: dict, side: str, issues: list[dict]) -> str:
    s = SIDES[side]
    return (f"당신은 토론 대회에서 '{s['label']}'을 맡은 변호인입니다. 종목: {m['name']} ({m['symbol']}). "
            f"{'이 회사를 좋게 보는 쪽' if side == 'bull' else '이 회사를 나쁘게 보는 쪽(주가가 비싸다·위험이 크다)'}의 논리를 가장 강하게 세우되, 아래 '쟁점'마다 하나씩 답해야 합니다(쟁점 밖의 얘기는 하지 않습니다).\n"
            f"당신 편의 재료는 {s['report']}(R)와 여러 매체에서 모은 검증된 {s['view']} 의견(O)입니다. 먼저 이 둘을 '종합'해 진영 전체가 무엇을 미는지 정리한 뒤 쟁점에 답하세요.\n" + RULES +
            f"- camp: 진영 종합 — {{view: 리포트와 의견들이 함께 그리는 그림 2~3문장, pillars: 진영의 핵심 논지 2~4개 [{{point: 논지 한 문장, backers: 이 논지를 미는 리포트·의견 번호(R·O — 이 편 재료만, 여럿이면 모두)}}], "
            "split: 같은 편 안에서 엇갈리거나 정도가 다른 점 한 문장(없으면 빈 문자열)}\n"
            "- thesis: 이 편의 주장을 한 문장으로\n"
            "- answers: 쟁점마다 하나씩, 쟁점 번호 순서대로 [{issue: 쟁점 번호, claim: 이 쟁점에 대한 이 편의 답 한 문장, "
            "core: 그 답을 받치는 '핵심 근거 하나' — 가장 자신 있는 숫자·사실 하나를 출처와 함께 한 문장으로(상대가 바로 이 근거를 공격합니다. 여러 개를 늘어놓지 말고 하나만), "
            "because: 그 핵심 근거가 왜 이 답으로 이어지는지 2~3문장(개념을 풀어서), src: [재료 번호]}]. 재료가 없어 답할 수 없는 쟁점은 claim 에 '이 쟁점에는 재료가 없다'고 쓰고 core 는 빈 문자열.\n"
            "- weak: 이 편이 스스로 인정해야 할 약한 고리 1~2개 (각 한 문장)\n\n"
            + _issues_block(issues) + _side_material(m, side) + _shared(m)
            + 'JSON 으로만: {"camp": {"view": "", "pillars": [{"point": "", "backers": ["R1", "O1"]}], "split": ""}, "thesis": "", "answers": [{"issue": 1, "claim": "", "core": "", "because": "", "src": ["R1"]}], "weak": [""]}')


def _attack_prompt(m: dict, side: str, issues: list[dict], mine: dict, theirs: dict) -> str:
    s, o = SIDES[side], SIDES["bear" if side == "bull" else "bull"]
    their = "\n".join(f"쟁점 {a['issue']}. 상대의 답: {a['claim']}\n   상대의 핵심 근거: {a['core'] or '(근거를 내지 못함)'}\n   상대의 설명: {a['because']}" for a in theirs.get("answers") or [])
    return (f"당신은 토론 대회에서 '{s['label']}'을 맡은 변호인입니다. 종목: {m['name']} ({m['symbol']}). 지금은 '논박' 차례입니다.\n"
            f"상대({o['label']})가 쟁점마다 '핵심 근거'를 하나씩 걸었습니다. 당신이 할 일은 당신 편 주장을 되풀이하는 것이 아니라, **상대의 그 핵심 근거 자체**가 왜 상대의 결론을 받치지 못하는지 보이는 것입니다.\n"
            "논박하는 길(쓸 수 있는 것만): 그 숫자의 정의·범위가 결론과 다르다 / 기간·기저효과 때문에 부풀려졌다 / 더 새로운 사실이 뒤집는다 / 이미 주가에 반영됐다 / 그 근거가 맞아도 결론이 따라 나오지 않는다 / 같은 재료의 다른 숫자와 어긋난다.\n" + RULES +
            "- attacks: 쟁점마다 하나씩 [{issue: 쟁점 번호, target: 상대 핵심 근거 가운데 당신이 겨냥하는 바로 그 부분을 한 구절로 옮김, "
            "attack: 3~4문장 — 그 근거가 왜 약한지 재료의 숫자·사실로(당신 편 주장을 다시 말하지 말 것), ask: 상대가 답해야 하는 물음 한 문장, src: [재료 번호], "
            "concede: 그 근거를 흔들 재료가 없으면 true — 그때는 attack 에 '이 근거는 인정한다'와 그래도 결론이 달라지는 까닭 한 문장}]\n\n"
            + _issues_block(issues) + _block(f"상대({o['label']})가 건 것", [their])
            + _block(f"당신 편({s['label']})이 건 것 (참고)", [f"쟁점 {a['issue']}. {a['claim']} — 핵심 근거: {a['core']}" for a in mine.get("answers") or []])
            + _side_material(m, side) + _shared(m)
            + 'JSON 으로만: {"attacks": [{"issue": 1, "target": "", "attack": "", "ask": "", "src": ["F1"], "concede": false}]}')


def _defend_prompt(m: dict, side: str, issues: list[dict], mine: dict, attacks_on_me: dict) -> str:
    s, o = SIDES[side], SIDES["bear" if side == "bull" else "bull"]
    by = {a["issue"]: a for a in attacks_on_me.get("attacks") or []}
    lines = []
    for a in mine.get("answers") or []:
        t = by.get(a["issue"])
        lines.append(f"쟁점 {a['issue']}. 당신의 핵심 근거: {a['core'] or '(없음)'}\n   상대의 논박: " + (("(인정함) " if t.get("concede") else "") + f"〔겨냥: {t.get('target') or ''}〕 {t['attack']}" + (f"\n   상대의 물음: {t['ask']}" if t.get("ask") else "") if t else "(논박이 없었음)"))
    return (f"당신은 토론 대회에서 '{s['label']}'을 맡은 변호인입니다. 종목: {m['name']} ({m['symbol']}). 지금은 '방어' 차례입니다.\n"
            f"상대({o['label']})가 당신의 핵심 근거를 쟁점마다 논박했습니다. 논박에 **직접** 답하세요 — 상대가 겨냥한 그 지점과 상대의 물음에 답해야 하고, 다른 얘기로 넘어가면 안 됩니다. 답할 재료가 없으면 솔직히 물러서세요.\n" + RULES +
            "- defenses: 쟁점마다 하나씩 [{issue: 쟁점 번호, answer: 2~4문장 — 상대의 논박과 물음에 대한 직접 답(재료의 숫자·사실로), "
            "holds: 버팀 | 흔들림 | 무너짐 — 논박을 받고 난 지금 당신의 핵심 근거가 어떤 상태인지 스스로 정직하게, src: [재료 번호]}]\n\n"
            + _issues_block(issues) + _block("논박당한 것", lines) + _side_material(m, side) + _shared(m)
            + 'JSON 으로만: {"defenses": [{"issue": 1, "answer": "", "holds": "흔들림", "src": ["F1"]}]}')


def _judge_prompt(m: dict, issues: list[dict], R: dict) -> str:
    def ex(side: str, n: int) -> str:
        s, other = SIDES[side], "bear" if side == "bull" else "bull"
        a = next((x for x in (R["open"].get(side) or {}).get("answers") or [] if x["issue"] == n), None)
        t = next((x for x in (R["attack"].get(other) or {}).get("attacks") or [] if x["issue"] == n), None)   # 상대가 이 편 근거를 논박한 것
        d = next((x for x in (R["defend"].get(side) or {}).get("defenses") or [] if x["issue"] == n), None)
        return (f"  [{s['label']}] 답: {(a or {}).get('claim') or '(없음)'}\n    핵심 근거: {(a or {}).get('core') or '(없음)'} (근거 {', '.join((a or {}).get('src') or [])})\n"
                f"    → 상대의 논박: {('(인정) ' if (t or {}).get('concede') else '') + (t or {}).get('attack', '(없음)')}\n"
                f"    → 방어: {(d or {}).get('answer') or '(없음)'} 〔스스로 본 상태: {(d or {}).get('holds') or '?'}〕")
    body = "\n".join(f"쟁점 {i}. {x['q']}\n{ex('bull', i)}\n{ex('bear', i)}" for i, x in enumerate(issues, 1))
    camps = "\n".join(f"[{SIDES[sd]['label']}] {((R['open'].get(sd) or {}).get('camp') or {}).get('view') or '(종합 없음)'}" for sd in ("bull", "bear"))
    return (f"당신은 토론 대회의 심판입니다. 종목: {m['name']} ({m['symbol']}). 롱 편(매수 리포트 + 롱뷰 의견)과 숏 편(매도 리포트 + 숏뷰 의견)이 쟁점마다 핵심 근거를 하나씩 걸고, 서로 그 근거를 논박하고, 방어했습니다.\n"
            f"두 진영의 종합:\n{camps}\n"
            "규칙: 어느 편이 '이겼다'거나 사라·팔라고 말하지 않습니다. 쟁점마다, 논박을 거친 뒤 두 편의 핵심 근거가 각각 버텼는지를 '재료의 사실'에 비춰 가립니다 — 말솜씨가 아니라 근거로. "
            "재료에 없는 사실·숫자를 지어내지 마세요. 모든 글은 한국어로(약어는 괄호로 풀기).\n"
            "- issues: 쟁점마다 하나씩, 번호 순서대로 [{issue: 쟁점 번호, bull_core: 롱 편 핵심 근거의 상태 버팀 | 흔들림 | 무너짐, bear_core: 숏 편 핵심 근거의 상태, "
            "clash: 3~4문장 — 두 편이 실제로 부딪친 지점이 무엇이었고, 어느 논박이 상대 근거에 먹혔고 어느 것은 빗나갔는지(누가 무엇을 답하지 못했는지 포함), "
            "evidence: 사실([F..])·기사 가운데 무엇이 어느 편을 받치는지 1~2문장 — 의견(O)은 말한 사람이 있다는 것일 뿐이니 사실과 맞을 때만 무게를 둡니다, lean: 롱 쪽 | 숏 쪽 | 팽팽 | 아직 모름, check: 이 쟁점을 판가름할 다음 숫자·일정 한 문장}]\n"
            "- summary: 5~7문장 — 이 대결이 결국 무엇을 두고 갈리는지 → 두 편이 같은 사실을 어떻게 다르게 읽는지(개념을 풀어서) → 논박을 거치고 남은 것 → 무엇이 나오면 어느 쪽으로 기우는지\n"
            "- blind: 두 편 모두 재료가 없어 제대로 다투지 못한 것 0~3개 (각 한 문장 — 어떤 자료가 있으면 다툴 수 있는지)\n\n"
            + _block("쟁점별 공방", [body]) + _shared(m)
            + _block("두 편의 리포트·의견 목록 (번호 확인용)", [f"[{r['ref']}] {SIDES[sd]['label']} 리포트 · {r.get('house') or ''}" for sd in ("bull", "bear") for r in m[sd]]
                     + [f"[{o['ref']}] {SIDES[sd]['label']} 의견 · {o['who']} — {o.get('point') or o.get('ko') or ''}" for sd in ("bull", "bear") for o in (m.get("opinions") or {}).get(sd) or []])
            + 'JSON 으로만: {"issues": [{"issue": 1, "bull_core": "흔들림", "bear_core": "버팀", "clash": "", "evidence": "", "lean": "팽팽", "check": ""}], "summary": "", "blind": [""]}')


def _strings(v) -> list[str]:
    if isinstance(v, str):
        return [v]
    if isinstance(v, dict):
        return [s2 for k, x in v.items() if k not in ("src", "find_en", "backers", "quote", "cue", "who", "org", "role") for s2 in _strings(x)]   # 영어 검색어·원문 인용은 일부러 영어
    if isinstance(v, list):
        return [s2 for x in v for s2 in _strings(x)]
    return []


def _ko_ok(raw) -> bool:
    """답이 한국어인가 — 50자 넘는 글마다 글자(한글+영문) 가운데 한글이 20% 이상이어야 한다. (2026-11-14 팔란티어 대결의 매수 편 반박이 통째로 영어였음)"""
    for t in _strings(raw):
        if len(t) < 50:
            continue
        ko, en = len(re.findall(r"[가-힣]", t)), len(re.findall(r"[A-Za-z]", t))
        if ko < 0.2 * (ko + en):      # 회사·기관 이름과 약어가 많은 한국어 문장은 통과, 영어 문장은 걸림
            return False
    return True


def _prefer(role: str) -> list[str]:
    """그 역할을 맡길 통로 순서 (먼저 쓸 것, 대타). config finance.json "duel_prefer" 로 바꿈."""
    try:
        from app.modules.finance import collect
        cfg = collect.config().get("duel_prefer") or {}
    except Exception:   # noqa: BLE001
        cfg = {}
    if role == "judge":
        return [cfg.get("judge") or JUDGE_PREFER, JUDGE_ALT]
    return [cfg.get(role) or SIDES[role]["prefer"], SIDES[role]["alt"]]


def _reject(use, why: str) -> None:
    """v51: 버린 답 — Jev 배차 장부에 실패로 적고 30분 동안 이 일에서 그 모델을 뺌(다음 시도는 다른 모델)."""
    try:
        from app.modules.chat import conductor as C
        if (use or {}).get("unit"):
            C.reject("finance.duel", use["unit"], why)
    except Exception:   # noqa: BLE001
        pass


def _ask(prompt: str, prefers: list[str], label: str, max_tokens: int = 6000):
    """통로를 차례로 — 한국어가 아닌 답·빈 답이면 다음 통로. 모두 막히면 한 번 쉬었다 다시."""
    from app.modules.youtube import textllm
    last = None
    for attempt in range(2):
        for prefer in dict.fromkeys(prefers):
            STATE["progress"] = label + (" — 다시" if attempt else "")
            try:
                raw, use = textllm.text_llm(prompt, max_tokens=max_tokens, use_gemini=True, prefer=prefer, task="finance.duel")
            except Exception as e:   # noqa: BLE001
                last = e
                continue
            if not isinstance(raw, dict) or not raw:
                last = FinanceError("빈 답")
                _reject(use, "빈 답")
            elif not _ko_ok(raw):
                last = FinanceError(f"한국어가 아닌 답({(use or {}).get('model')})이라 버림")
                _reject(use, "한국어 아님")
            else:
                return raw, (use or {}).get("model") or "?"
        if attempt == 0:
            time.sleep(RETRY_WAIT_S)
    raise FinanceError(f"{label}: {str(last)[:200]}")


def _refs(m: dict) -> set:
    return ({r["ref"] for s in ("bull", "bear", "bench") for r in m[s]} | {x["ref"] for s in ("bull", "bear") for x in m["news"][s]} | {f["ref"] for f in m["facts"]}
            | {d["ref"] for d in m.get("dossier") or []} | {x["ref"] for x in m.get("issue_news") or []}
            | {o["ref"] for s in ("bull", "bear", "bench") for o in (m.get("opinions") or {}).get(s) or []})


def _side_refs(m: dict, side: str) -> set:
    """그 편의 리포트·의견 번호 — 진영 종합의 '받치는 재료'가 정말 그 편 것인지 볼 때."""
    return {r["ref"] for r in m[side]} | {o["ref"] for o in (m.get("opinions") or {}).get(side) or []}


def _src(v, ok: set) -> list[str]:
    out = []
    for x in (v if isinstance(v, list) else [v]):
        for k in re.findall(r"[RNXFDO]\d+", str(x or "").upper()):
            if k in ok and k not in out:
                out.append(k)
    return out[:6]


def _num(v, n: int) -> Optional[int]:
    try:
        i = int(v)
    except (TypeError, ValueError):
        return None
    return i if 1 <= i <= n else None


def _shape_frame(raw: dict, mine: list[str]) -> list[dict]:
    got = [{"q": _txt(x.get("q"), 160), "why": _txt(x.get("why"), 300), "mine": False, "find_ko": _clean(str(x.get("find_ko") or ""), 80), "find_en": _clean(str(x.get("find_en") or ""), 100)}
           for x in raw.get("issues") or [] if isinstance(x, dict) and _txt(x.get("q"), 160)]
    out = []
    for i, q in enumerate(mine):   # 병철이 적은 쟁점은 글자 그대로 맨 앞에 (LLM 이 준 까닭·검색어만 빌림)
        g = got[i] if i < len(got) else {}
        out.append({"q": q, "why": g.get("why") or "", "mine": True, "find_ko": g.get("find_ko") or "", "find_en": g.get("find_en") or ""})
    out += [g for g in got[len(mine):] if not any(g["q"] == o["q"] for o in out)]
    return out[:ISSUE_MAX]


def _shape_camp(raw, side_ok: set) -> Optional[dict]:
    """진영 종합 — 논지마다 받치는 번호를 그 편 재료(R·O)로만 남기고, 받치는 것이 없는 논지는 버림 (LLM 이 지어낸 '다들 그렇게 본다'를 거름)."""
    if not isinstance(raw, dict):
        return None
    pillars = []
    for p in (raw.get("pillars") or [])[:4]:
        if not isinstance(p, dict) or not _txt(p.get("point"), 300):
            continue
        backers = [k for k in _src(p.get("backers"), side_ok)]
        if backers:
            pillars.append({"point": _txt(p["point"], 300), "backers": backers, "n_reports": sum(k.startswith("R") for k in backers), "n_opinions": sum(k.startswith("O") for k in backers)})
    view = _txt(raw.get("view"), 700)
    if not (view or pillars):
        return None
    return {"view": view, "pillars": pillars, "split": _txt(raw.get("split"), 300)}


def _shape_open(raw: dict, ok: set, n: int, side_ok: Optional[set] = None) -> Optional[dict]:
    ans = []
    for a in raw.get("answers") or []:
        i = _num((a or {}).get("issue"), n) if isinstance(a, dict) else None
        if i and _txt(a.get("claim"), 300) and not any(x["issue"] == i for x in ans):
            ans.append({"issue": i, "claim": _txt(a["claim"], 300), "core": _txt(a.get("core"), 400), "because": _txt(a.get("because"), 800), "src": _src(a.get("src"), ok)})
    if not ans:
        return None
    return {"camp": _shape_camp(raw.get("camp"), side_ok or set()), "thesis": _txt(raw.get("thesis"), 300), "answers": sorted(ans, key=lambda x: x["issue"]),
            "weak": [w for w in (_txt(w, 240) for w in (raw.get("weak") or [])[:2]) if w]}


def _shape_attack(raw: dict, ok: set, n: int) -> dict:
    out = []
    for a in raw.get("attacks") or []:
        i = _num((a or {}).get("issue"), n) if isinstance(a, dict) else None
        if i and _txt(a.get("attack"), 900) and not any(x["issue"] == i for x in out):
            out.append({"issue": i, "target": _txt(a.get("target"), 240), "attack": _txt(a["attack"], 900), "ask": _txt(a.get("ask"), 240), "src": _src(a.get("src"), ok), "concede": bool(a.get("concede"))})
    return {"attacks": sorted(out, key=lambda x: x["issue"])}


def _shape_defend(raw: dict, ok: set, n: int) -> dict:
    out = []
    for a in raw.get("defenses") or []:
        i = _num((a or {}).get("issue"), n) if isinstance(a, dict) else None
        if i and _txt(a.get("answer"), 900) and not any(x["issue"] == i for x in out):
            h = str(a.get("holds") or "").strip()
            out.append({"issue": i, "answer": _txt(a["answer"], 900), "holds": h if h in HOLDS else "흔들림", "src": _src(a.get("src"), ok)})
    return {"defenses": sorted(out, key=lambda x: x["issue"])}


def _shape_judge(raw: dict, n: int) -> Optional[dict]:
    issues = []
    for x in raw.get("issues") or []:
        i = _num((x or {}).get("issue"), n) if isinstance(x, dict) else None
        if not i or any(y["issue"] == i for y in issues):
            continue
        lean, bc, rc = (str(x.get(k) or "").strip() for k in ("lean", "bull_core", "bear_core"))
        lean = OLD_LEANS.get(lean, lean)
        issues.append({"issue": i, "bull_core": bc if bc in HOLDS else "흔들림", "bear_core": rc if rc in HOLDS else "흔들림", "clash": _txt(x.get("clash"), 900),
                       "evidence": _txt(x.get("evidence"), 600), "lean": lean if lean in LEANS else "아직 모름", "check": _txt(x.get("check"), 300)})
    if not issues:
        return None
    tally = {k: sum(1 for i in issues if i["lean"] == k) for k in LEANS}
    return {"issues": sorted(issues, key=lambda y: y["issue"]), "summary": _txt(raw.get("summary"), 2400), "blind": [b for b in (_txt(b, 300) for b in (raw.get("blind") or [])[:3]) if b], "tally": tally}


def run(symbol: str) -> dict:
    """한 종목의 대결 (v2 — 쟁점 중심): 재료 → 쟁점 정하기 → 쟁점 기사 찾기 → 여는 주장 2 → 논박 2 → 방어 2 → 심판. 못 쓴 단계가 있어도 쓴 데까지 남긴다."""
    sym = str(symbol or "").upper().strip()
    hs = {h["symbol"]: h for h in news.holdings() if not h["etf"]}
    if sym not in hs:
        raise FinanceError(f"{sym} 은 보유 종목(ETF 제외)이 아닙니다")
    if not _lock.acquire(blocking=False):
        raise FinanceError("리포트 대결을 이미 붙이는 중입니다")
    try:
        STATE.update(running=True, error=None, symbol=sym, progress="재료 모으는 중")
        errors = []
        # 0) 검증된 의견 모으기 (기사 본문 · 말말말 · 유튜브 자막 → 프로그램이 일곱 가지로 검증) — 막혀도 리포트만으로 대결은 붙인다
        try:
            ops = opinions.collect(sym, hs[sym]["name"], _ask, _prefer("judge"), progress=lambda s: STATE.__setitem__("progress", s))
        except Exception as e:   # noqa: BLE001
            ops = {"check": {"error": f"{type(e).__name__}: {str(e)[:160]}"}}
            errors.append(f"의견 모으기: {str(e)[:120]}")
        m = material(sym, hs[sym]["name"], ops)
        if not (m["bull"] or m["bear"] or m["news"]["bull"] or m["news"]["bear"] or m["opinions"]["bull"] or m["opinions"]["bear"]):
            raise FinanceError(f"{sym}: 맞세울 리포트도 의견도 호재·악재 기사도 없습니다")
        models = list((ops.get("check") or {}).get("models") or [])
        rounds = {"v": 3, "issues": [], "open": {}, "attack": {}, "defend": {}, "judge": None}
        # ① 쟁점 정하기 (병철이 적은 쟁점이 맨 앞)
        try:
            raw, model = _ask(_frame_prompt(m), _prefer("judge"), f"{sym} 1/5 쟁점 정하기", 3000)
            rounds["issues"] = _shape_frame(raw, m["my_issues"])
            models.append(model)
        except FinanceError as e:
            errors.append(str(e)[:160])
        if not rounds["issues"]:
            rounds["issues"] = [{"q": q, "why": "", "mine": True, "find_ko": "", "find_en": ""} for q in m["my_issues"]]
        if not rounds["issues"]:
            raise FinanceError(f"{sym}: 쟁점을 정하지 못했습니다 — 화면에 '내가 보는 쟁점'을 적어 주면 그것으로 붙입니다. {' / '.join(errors)[:200]}")
        issues, n = rounds["issues"], len(rounds["issues"])
        # 쟁점마다 최근 기사를 찾아 재료에 더함 (X 번호)
        STATE["progress"] = f"{sym} 쟁점 기사 찾는 중"
        seen: set = set()
        en_name = None
        try:
            en_name = news._english_name(sym)
        except Exception:   # noqa: BLE001
            pass
        for i, x in enumerate(issues, 1):
            qs = [("ko", x["find_ko"] or f"{m['name']} {x['q']}"[:60])]
            if x.get("find_en") or en_name:
                qs.append(("en", x["find_en"] or f"{en_name} {sym}"))
            for it in _issue_news(m["name"], sym, qs, seen):
                m["issue_news"].append({**it, "issue": i, "ref": f"X{len(m['issue_news']) + 1}"})
        ok = _refs(m)
        # ② 여는 주장 — 쟁점마다 답 + 핵심 근거 하나
        for side, s in SIDES.items():
            try:
                raw, model = _ask(_open_prompt(m, side, issues), _prefer(side), f"{sym} 2/5 여는 주장 — {s['label']}")
                shaped = _shape_open(raw, ok, n, _side_refs(m, side))
                if shaped:
                    rounds["open"][side] = {**shaped, "model": model, "no_reports": not m[side], "n_opinions": len(m["opinions"][side])}
                    models.append(model)
                else:
                    errors.append(f"{s['label']} 여는 주장: 쓸 수 있는 답이 아님")
            except FinanceError as e:
                errors.append(str(e)[:160])
        if len(rounds["open"]) == 2:
            # ③ 논박 — 상대의 핵심 근거를 직접
            for side, s in SIDES.items():
                other = "bear" if side == "bull" else "bull"
                try:
                    raw, model = _ask(_attack_prompt(m, side, issues, rounds["open"][side], rounds["open"][other]), _prefer(side), f"{sym} 3/5 논박 — {s['label']}")
                    rounds["attack"][side] = {**_shape_attack(raw, ok, n), "model": model}
                    models.append(model)
                except FinanceError as e:
                    errors.append(str(e)[:160])
            # ④ 방어 — 논박당한 자기 핵심 근거를
            for side, s in SIDES.items():
                other = "bear" if side == "bull" else "bull"
                if not (rounds["attack"].get(other) or {}).get("attacks"):
                    continue
                try:
                    raw, model = _ask(_defend_prompt(m, side, issues, rounds["open"][side], rounds["attack"][other]), _prefer(side), f"{sym} 4/5 방어 — {s['label']}")
                    rounds["defend"][side] = {**_shape_defend(raw, ok, n), "model": model}
                    models.append(model)
                except FinanceError as e:
                    errors.append(str(e)[:160])
            # ⑤ 심판
            try:
                raw, model = _ask(_judge_prompt(m, issues, rounds), _prefer("judge"), f"{sym} 5/5 심판 — 쟁점 정리", 7000)
                rounds["judge"] = _shape_judge(raw, n)
                if rounds["judge"]:
                    rounds["judge"]["model"] = model
                    models.append(model)
                else:
                    errors.append("심판: 쓸 수 있는 답이 아님")
            except FinanceError as e:
                errors.append(str(e)[:160])
        done = bool(rounds["open"])
        c = _conn()
        try:
            with c:
                cur = c.execute("INSERT INTO fin_duels (symbol, day, material, rounds, model, error, made_at) VALUES (?,?,?,?,?,?,?)",
                                (sym, _kst().strftime("%Y-%m-%d"), json.dumps(m, ensure_ascii=False), json.dumps(rounds, ensure_ascii=False) if done else None,
                                 " · ".join(dict.fromkeys(models)) or None, " / ".join(errors)[:500] or None, _now()))
                c.execute("DELETE FROM fin_duels WHERE made_at < datetime('now', 'localtime', ?)", (f"-{KEEP_DAYS} days",))
                did = cur.lastrowid
        finally:
            c.close()
        return {"id": did, "symbol": sym, "ok": done and bool(rounds["judge"]), "errors": errors}
    except Exception as e:
        STATE["error"] = f"{type(e).__name__}: {e}"
        raise
    finally:
        STATE.update(running=False, progress=None, symbol=None)
        _lock.release()


def stale() -> list[str]:
    """대결을 한 번도 안 붙였거나(리포트가 양쪽에 한 건씩은 있을 때), 마지막 대결 뒤 새 리포트가 들어온 보유 종목.
    (v56: 의견은 붙일 때마다 새로 모으므로 '새 의견'으로는 고르지 않음 — 의견만 바뀐 종목은 화면의 [다시 붙이기]로)"""
    out = []
    for h in news.holdings():
        if h["etf"]:
            continue
        rep = _reports(h["symbol"])
        latest = max([r["id"] for s in ("bull", "bear", "bench") for r in rep[s]] or [0])
        last = _q("SELECT material FROM fin_duels WHERE symbol = ? AND rounds IS NOT NULL ORDER BY id DESC LIMIT 1", (h["symbol"],))
        if not last:
            if rep["bull"] and rep["bear"]:
                out.append(h["symbol"])
        elif latest > int((_j(last[0]["material"], {}) or {}).get("latest_view_id") or 0):
            out.append(h["symbol"])
    return out


def run_many(symbols: list[str]) -> dict:
    done = []
    for s in symbols:
        try:
            done.append(run(s))
        except FinanceError as e:
            done.append({"symbol": s, "ok": False, "errors": [str(e)[:200]]})
    return {"done": done}


def run_background(symbols: list[str]) -> None:
    if STATE["running"]:
        raise FinanceError("리포트 대결을 이미 붙이는 중입니다")
    if not symbols:
        raise FinanceError("붙일 종목이 없습니다 — 마지막 대결 뒤 새로 들어온 리포트가 없습니다")
    threading.Thread(target=lambda: run_many(symbols), name="fin-duel", daemon=True).start()


_auto_day: Optional[str] = None


def due() -> list[str]:
    """저녁 AUTO_HOUR 시 뒤 하루 한 번: 새 리포트가 들어온 종목 AUTO_MAX 개까지 (다른 무료 LLM 일이 도는 동안은 기다림)."""
    global _auto_day
    now = _kst()
    day = now.strftime("%Y-%m-%d")
    from app.modules.finance import report_hunt   # v63: 레포트 논리를 찾는 동안은 기다렸다가 새 레포트까지 넣고 붙임
    if now.hour < AUTO_HOUR or _auto_day == day or STATE["running"] or news.STATE["running"] or narrative.STATE["running"] or report_hunt.STATE["running"]:
        return []
    _auto_day = day
    return stale()[:AUTO_MAX]


# ---------------------------------------------------------------- 읽기 (화면)

def overview() -> dict:
    out, st = [], set(stale())
    for h in news.holdings():
        if h["etf"]:
            continue
        rep = _reports(h["symbol"])
        last = _q("SELECT id, made_at, rounds, error, json_extract(material, '$.counts') AS counts FROM fin_duels WHERE symbol = ? ORDER BY id DESC LIMIT 1", (h["symbol"],))
        j = ((_j(last[0]["rounds"], {}) or {}).get("judge") or {}) if last else {}
        lc = (_j(last[0]["counts"], {}) or {}) if last else {}
        out.append({"symbol": h["symbol"], "name": h["name"], "bull": len(rep["bull"]), "bear": len(rep["bear"]), "bench": len(rep["bench"]),
                    "op_bull": lc.get("op_bull"), "op_bear": lc.get("op_bear"),
                    "last": {"id": last[0]["id"], "made_at": last[0]["made_at"], "tally": j.get("tally"), "error": last[0]["error"]} if last else None,
                    "stale": h["symbol"] in st})
    from app.modules.finance import report_hunt
    return {"holdings": out, "state": dict(STATE), "hunt": report_hunt.status(), "note": NOTE, "auto_hour": AUTO_HOUR, "auto_max": AUTO_MAX, "report_days": REPORT_DAYS,
            "sides": {k: {"label": v["label"], "prefer": _prefer(k)[0]} for k, v in SIDES.items()}, "judge_prefer": _prefer("judge")[0]}


def detail(symbol: str, duel_id: Optional[int] = None) -> dict:
    sym = str(symbol or "").upper().strip()
    row = _q("SELECT * FROM fin_duels WHERE symbol = ? AND id = ?", (sym, duel_id)) if duel_id else _q("SELECT * FROM fin_duels WHERE symbol = ? ORDER BY id DESC LIMIT 1", (sym,))
    hist = _q("SELECT id, made_at, error, rounds FROM fin_duels WHERE symbol = ? ORDER BY id DESC LIMIT 30", (sym,))
    name = next((h["name"] for h in news.holdings() if h["symbol"] == sym), sym)
    out = {"symbol": sym, "name": name, "now": material(sym, name), "state": dict(STATE), "note": NOTE, "duel": None, "my_issues": my_issues(sym),
           "prefer": {"bull": _prefer("bull"), "bear": _prefer("bear"), "judge": _prefer("judge")},
           "history": [{"id": r["id"], "made_at": r["made_at"], "error": r["error"], "tally": (((_j(r["rounds"], {}) or {}).get("judge") or {}).get("tally"))} for r in hist]}
    if row:
        r = row[0]
        out["duel"] = {"id": r["id"], "day": r["day"], "made_at": r["made_at"], "material": _j(r["material"], {}), "rounds": _j(r["rounds"], None), "model": r["model"], "error": r["error"]}
    out["evidence"] = evidence(sym)
    return out


def evidence(sym: str) -> dict:
    """(v59 Step 5) 근거 카드를 참고 자료로 — 롱 진영(bull) · 숏 진영(bear) · 그 밖(neutral·mixed). 대결 글(LLM)에는 넣지 않는다.
    근거 카드 표가 없거나 읽기가 실패해도 대결 화면은 그대로 (빈 묶음)."""
    try:
        from app.modules.evidence import store as E
        return E.evidence_for(sym, limit=40)
    except Exception as e:   # noqa: BLE001
        return {"ticker": sym, "total": 0, "counts": {}, "long": [], "short": [], "other": [], "error": str(e)[:200]}
