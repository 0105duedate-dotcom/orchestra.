"""리포트 대결 (v47, 병철 요청 2026-11-13 '내가 보유한 기업에 대한 매수리포트와 매도리포트끼리 대결하도록 하는 시스템도 만들면 좋겠어. 이거는 신문 말고 따로').

낱말부터:
  매수 리포트 = fin_views(애널리스트·기관 견해 — 증권사 보고서를 Claude 가 요약해 넣어 둔 것) 가운데 그 종목을 좋게 보는 것(관점 '긍정').
  매도 리포트 = 같은 표에서 나쁘게 보는 것(관점 '부정' — 매도·비중축소 의견, 적정 가치가 주가보다 낮다는 보고서 등).
  관점이 '중립'·'혼합'인 리포트는 어느 편도 아니므로 '심판석 참고'로 따로 둔다.
  쟁점 = 두 편이 같은 회사를 두고 서로 다른 결론을 내는 지점 (예: 'AI 설비투자가 이익으로 돌아오나').
  대결 = 두 편의 리포트를 쟁점마다 맞세워, 누가 무엇을 근거로 무엇을 주장하는지와 지금까지 나온 사실이 어느 쪽을 받치는지 나란히 보는 것.

어떻게 (종목 하나 = 무료 LLM 다섯 번, 편마다 다른 통로):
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
from app.modules.finance import narrative, news
from app.modules.finance.collect import FinanceError

REPORT_DAYS = 240          # 이보다 오래된 리포트는 대결에 올리지 않는다
REPORT_MAX = 6             # 편마다 리포트 수
NEWS_DAYS = 30
NEWS_MAX = 7               # 편마다 기사 수
AUTO_HOUR = 21
AUTO_MAX = 2               # 자동으로 하루에 붙이는 종목 수 (무료 LLM 을 아낌)
KEEP_DAYS = 400
RETRY_WAIT_S = 40
SIDES = {"bull": {"label": "매수 편", "stance": "긍정", "tone": "호재", "prefer": "mistral"},
         "bear": {"label": "매도 편", "stance": "부정", "tone": "악재", "prefer": "gemma"}}
JUDGE_PREFER = "openrouter"
LEANS = ("매수 쪽", "매도 쪽", "팽팽", "아직 모름")
NOTE = ("리포트 대결은 증권사·기관 리포트 요약(애널리스트 견해)과 최근 호재·악재를 무료 LLM 이 두 편으로 나눠 맞세운 것입니다. 한쪽 논리를 일부러 가장 강하게 세운 글이라 "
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
    for r in _q("SELECT id, house, analyst, stance, horizon, summary, key_numbers, source, url, as_of, created_at FROM fin_views WHERE scope = '기업' AND target = ? "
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


def material(sym: str, name: Optional[str] = None) -> dict:
    rep = _reports(sym)
    m = {"symbol": sym, "name": name or sym, **rep, "news": {"bull": _news(sym, "호재"), "bear": _news(sym, "악재")}, "facts": _facts(sym)}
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
    m["counts"] = {"bull": len(m["bull"]), "bear": len(m["bear"]), "bench": len(m["bench"]), "good": len(m["news"]["bull"]), "bad": len(m["news"]["bear"])}
    m["latest_view_id"] = max([r["id"] for s in ("bull", "bear", "bench") for r in m[s]] or [0])
    return m


# ---------------------------------------------------------------- 대결 (무료 LLM)

def _rep_line(r: dict) -> str:
    return (f"[{r['ref']}] {r.get('house') or '기관 미상'}" + (f" · {r['analyst']}" if r.get("analyst") else "") + f" · {r['day']} · 관점 {r['stance']}" + (f" · 기간 {r['horizon']}" if r.get("horizon") else "")
            + (f" · 리포트 뒤 주가 {_pc(r['since_pct'])}" if r.get("since_pct") is not None else "") + f"\n    {r['summary']}" + (f"\n    숫자: {r['key_numbers']}" if r.get("key_numbers") else ""))


def _news_line(x: dict) -> str:
    return (f"[{x['ref']}] {(x.get('published') or '')[:10]} {x.get('publisher') or ''} — {x['title']}" + (f" (강도 {x['strength']})" if x.get("strength") else "")
            + (f" ★그날 주가 {_pc(x['move'])} 에 기여했다고 평가" if x.get("key") and x.get("move") is not None else "") + (f" — {x['why']}" if x.get("why") else ""))


def _facts_block(m: dict) -> str:
    return "\n".join(f"[{f['ref']}] {f['text']}" for f in m["facts"]) or "(사실 자료 없음)"


RULES = ("규칙: 아래 재료에 없는 사실·숫자를 지어내지 마세요. 리포트의 말은 '○○(기관)은 …라고 본다'처럼 누구 말인지 밝혀 '주장'으로, 주가·실적 숫자는 사실로 씁니다. "
         "읽는 사람(통계학과 대학생)에게 사거나 팔라고 권하지 않습니다 — 당신은 토론에서 한쪽 논리를 가장 잘 대변할 뿐입니다. 낯선 말(예: RPO, capex, 멀티플)은 처음 나올 때 괄호로 짧게 풉니다. "
         "src 에는 근거로 쓴 재료 번호([R1]·[N3]·[F2] 의 R1·N3·F2)를 적습니다.\n")


def _open_prompt(m: dict, side: str) -> str:
    s = SIDES[side]
    reps, nws = m[side], m["news"][side]
    return (f"당신은 토론 대회에서 '{s['label']}'을 맡은 변호인입니다. 종목: {m['name']} ({m['symbol']}). "
            f"아래 재료만으로 {s['label']}이 낼 수 있는 가장 강한 논거를 세우세요 — {'이 회사를 좋게 보는 쪽' if side == 'bull' else '이 회사를 나쁘게 보는 쪽(주가가 비싸다·위험이 크다)'}의 논리입니다.\n" + RULES +
            "- thesis: 이 편의 주장을 한 문장으로\n"
            "- points: 가장 강한 논거 3~5개 [{claim: 논거 한 문장, because: 왜 그런지 2~3문장 — 재료의 숫자·사실을 넣어서, src: [재료 번호]}]\n"
            "- weak: 이 편이 스스로 인정해야 할 약한 고리 1~2개 (각 한 문장 — 재료에서 보이는 것)\n\n"
            f"===== {s['label']} 리포트 ({len(reps)}건) =====\n" + ("\n".join(_rep_line(r) for r in reps) or f"(리포트 없음 — 아래 {s['tone']} 기사와 사실만으로 세우고, thesis 끝에 '리포트 없이 기사만으로 세운 논거'라고 밝히세요)")
            + f"\n===== 최근 {s['tone']} 기사 =====\n" + ("\n".join(_news_line(x) for x in nws) or "(없음)")
            + "\n===== 사실 (두 편이 함께 봄) =====\n" + _facts_block(m) + "\n===== 끝 =====\n\n"
            'JSON 으로만: {"thesis": "", "points": [{"claim": "", "because": "", "src": ["R1"]}], "weak": [""]}')


def _rebut_prompt(m: dict, side: str, mine: dict, theirs: dict) -> str:
    s, o = SIDES[side], SIDES["bear" if side == "bull" else "bull"]
    reps, nws = m[side], m["news"][side]
    return (f"당신은 토론 대회에서 '{s['label']}'을 맡은 변호인입니다. 종목: {m['name']} ({m['symbol']}). 상대({o['label']})가 여는 주장을 냈습니다. 상대 논거를 하나씩 반박하세요.\n" + RULES +
            "- rebuttals: 상대 논거마다 하나씩 [{to: 상대 논거 번호, reply: 2~3문장 — 당신 편 재료와 사실로 왜 그 논거가 약한지(또는 이미 주가에 반영됐는지), src: [재료 번호], "
            "concede: 반박할 재료가 없어 인정하면 true}]. 인정할 때는 reply 에 '이 점은 인정한다'와 그래도 당신 편이 보는 까닭을 한 문장.\n"
            "- strongest: 이 대결에서 당신 편이 가장 믿는 한 가지를 한 문장으로\n\n"
            f"===== 상대({o['label']})의 주장: {theirs.get('thesis') or ''} =====\n" + "\n".join(f"{i}. {p['claim']} — {p['because']}" for i, p in enumerate(theirs.get("points") or [], 1))
            + f"\n===== 당신 편({s['label']})의 주장: {mine.get('thesis') or ''} =====\n" + "\n".join(f"- {p['claim']}" for p in mine.get("points") or [])
            + f"\n===== {s['label']} 리포트 =====\n" + ("\n".join(_rep_line(r) for r in reps) or "(리포트 없음)")
            + f"\n===== 최근 {s['tone']} 기사 =====\n" + ("\n".join(_news_line(x) for x in nws) or "(없음)")
            + "\n===== 사실 =====\n" + _facts_block(m) + "\n===== 끝 =====\n\n"
            'JSON 으로만: {"rebuttals": [{"to": 1, "reply": "", "src": ["F1"], "concede": false}], "strongest": ""}')


def _judge_prompt(m: dict, op: dict, rb: dict) -> str:
    def side_block(side: str) -> str:
        s, o = SIDES[side], op.get(side) or {}
        r = rb.get(side) or {}
        return (f"===== {s['label']} — 주장: {o.get('thesis') or '(못 씀)'} =====\n" + "\n".join(f"{i}. {p['claim']} — {p['because']} (근거 {', '.join(p.get('src') or [])})" for i, p in enumerate(o.get("points") or [], 1))
                + ("\n스스로 인정한 약한 고리: " + " / ".join(o["weak"]) if o.get("weak") else "")
                + ("\n상대에 대한 반박:\n" + "\n".join(f"  → 상대 {x['to']}번에: {'(인정) ' if x.get('concede') else ''}{x['reply']}" for x in r.get("rebuttals") or []) if r.get("rebuttals") else ""))
    bench = "\n".join(_rep_line(r) for r in m["bench"])
    return (f"당신은 토론 대회의 심판입니다. 종목: {m['name']} ({m['symbol']}). 매수 편과 매도 편이 리포트를 근거로 주장하고 서로 반박했습니다. 쟁점별로 정리하세요.\n"
            "규칙: 어느 편이 '이겼다'거나 사라·팔라고 말하지 않습니다. 쟁점마다 '지금까지 나온 사실'이 어느 쪽 말을 더 받치는지만 가립니다. 재료에 없는 사실·숫자를 지어내지 마세요. 낯선 말은 괄호로 풉니다.\n"
            "- issues: 두 편이 맞서는 쟁점 3~6개, 이 종목의 주가에 중요한 것부터 [{issue: 쟁점을 물음으로 한 문장(예: 'AI 설비투자가 이익으로 돌아오는가'), bull: 매수 편의 답 한두 문장(누구 리포트인지), "
            "bear: 매도 편의 답 한두 문장(누구 리포트인지), evidence: 사실([F..])·기사 가운데 무엇이 어느 편을 받치는지 2문장, lean: 매수 쪽 | 매도 쪽 | 팽팽 | 아직 모름, "
            "check: 이 쟁점을 판가름할 다음 숫자·일정 한 문장}]\n"
            "- summary: 5~7문장 — 이 대결이 결국 무엇을 두고 갈리는지 → 두 편이 같은 사실을 어떻게 다르게 읽는지(개념을 풀어서) → 무엇이 나오면 어느 쪽으로 기우는지\n"
            "- blind: 두 편 모두 재료가 없어 말하지 못한 중요한 것 0~3개 (각 한 문장)\n\n"
            + side_block("bull") + "\n\n" + side_block("bear")
            + ("\n\n===== 심판석 참고 — 중립·혼합 리포트 =====\n" + bench if bench else "")
            + "\n\n===== 사실 =====\n" + _facts_block(m) + "\n===== 끝 =====\n\n"
            'JSON 으로만: {"issues": [{"issue": "", "bull": "", "bear": "", "evidence": "", "lean": "팽팽", "check": ""}], "summary": "", "blind": [""]}')


def _ask(prompt: str, prefer: str, label: str, max_tokens: int = 5000):
    from app.modules.youtube import textllm
    last = None
    for attempt in range(3):
        STATE["progress"] = label + (f" — 무료 LLM 이 쉬는 중이라 다시 ({attempt + 1}/3)" if attempt else "")
        try:
            raw, use = textllm.text_llm(prompt, max_tokens=max_tokens, use_gemini=True, prefer=prefer)
            if isinstance(raw, dict) and raw:
                return raw, (use or {}).get("model") or "?"
            last = FinanceError("빈 답")
        except Exception as e:   # noqa: BLE001
            last = e
        if attempt < 2:
            time.sleep(RETRY_WAIT_S)
    raise FinanceError(f"{label}: {str(last)[:200]}")


def _refs(m: dict) -> set:
    return {r["ref"] for s in ("bull", "bear", "bench") for r in m[s]} | {x["ref"] for s in ("bull", "bear") for x in m["news"][s]} | {f["ref"] for f in m["facts"]}


def _src(v, ok: set) -> list[str]:
    out = []
    for x in (v if isinstance(v, list) else [v]):
        k = str(x or "").strip().strip("[]").upper()
        if k in ok and k not in out:
            out.append(k)
    return out[:5]


def _shape_open(raw: dict, ok: set) -> Optional[dict]:
    pts = [{"claim": _txt(p.get("claim"), 240), "because": _txt(p.get("because"), 700), "src": _src(p.get("src"), ok)}
           for p in raw.get("points") or [] if isinstance(p, dict) and _txt(p.get("claim"), 240) and _txt(p.get("because"), 700)][:5]
    if not pts:
        return None
    return {"thesis": _txt(raw.get("thesis"), 300), "points": pts, "weak": [w for w in (_txt(w, 240) for w in (raw.get("weak") or [])[:2]) if w]}


def _shape_rebut(raw: dict, ok: set, n_theirs: int) -> dict:
    out = []
    for x in raw.get("rebuttals") or []:
        try:
            to = int((x or {}).get("to"))
        except (TypeError, ValueError):
            continue
        if 1 <= to <= n_theirs and _txt(x.get("reply"), 700) and not any(y["to"] == to for y in out):
            out.append({"to": to, "reply": _txt(x["reply"], 700), "src": _src(x.get("src"), ok), "concede": bool(x.get("concede"))})
    return {"rebuttals": sorted(out, key=lambda y: y["to"]), "strongest": _txt(raw.get("strongest"), 300)}


def _shape_judge(raw: dict) -> Optional[dict]:
    issues = []
    for x in raw.get("issues") or []:
        if not isinstance(x, dict) or not _txt(x.get("issue"), 200):
            continue
        lean = str(x.get("lean") or "").strip()
        issues.append({"issue": _txt(x["issue"], 200), "bull": _txt(x.get("bull"), 500), "bear": _txt(x.get("bear"), 500), "evidence": _txt(x.get("evidence"), 600),
                       "lean": lean if lean in LEANS else "아직 모름", "check": _txt(x.get("check"), 300)})
    if not issues:
        return None
    tally = {k: sum(1 for i in issues if i["lean"] == k) for k in LEANS}
    return {"issues": issues[:6], "summary": _txt(raw.get("summary"), 2200), "blind": [b for b in (_txt(b, 240) for b in (raw.get("blind") or [])[:3]) if b], "tally": tally}


def run(symbol: str) -> dict:
    """한 종목의 대결을 붙인다 (재료 → 여는 주장 2 → 반박 2 → 심판). 못 쓴 단계가 있어도 쓴 데까지 남긴다."""
    sym = str(symbol or "").upper().strip()
    hs = {h["symbol"]: h for h in news.holdings() if not h["etf"]}
    if sym not in hs:
        raise FinanceError(f"{sym} 은 보유 종목(ETF 제외)이 아닙니다")
    if not _lock.acquire(blocking=False):
        raise FinanceError("리포트 대결을 이미 붙이는 중입니다")
    try:
        STATE.update(running=True, error=None, symbol=sym, progress="재료 모으는 중")
        m = material(sym, hs[sym]["name"])
        if not (m["bull"] or m["bear"] or m["news"]["bull"] or m["news"]["bear"]):
            raise FinanceError(f"{sym}: 맞세울 리포트도 호재·악재 기사도 없습니다")
        ok, models, errors = _refs(m), [], []
        rounds = {"open": {}, "rebut": {}, "judge": None}
        for side, s in SIDES.items():
            try:
                raw, model = _ask(_open_prompt(m, side), s["prefer"], f"{sym} 1/3 여는 주장 — {s['label']}")
                shaped = _shape_open(raw, ok)
                if shaped:
                    rounds["open"][side] = {**shaped, "model": model, "no_reports": not m[side]}
                    models.append(model)
                else:
                    errors.append(f"{s['label']} 여는 주장: 쓸 수 있는 답이 아님")
            except FinanceError as e:
                errors.append(str(e)[:160])
        if len(rounds["open"]) == 2:
            for side, s in SIDES.items():
                other = "bear" if side == "bull" else "bull"
                try:
                    raw, model = _ask(_rebut_prompt(m, side, rounds["open"][side], rounds["open"][other]), s["prefer"], f"{sym} 2/3 반박 — {s['label']}")
                    rounds["rebut"][side] = {**_shape_rebut(raw, ok, len(rounds["open"][other]["points"])), "model": model}
                    models.append(model)
                except FinanceError as e:
                    errors.append(str(e)[:160])
            try:
                raw, model = _ask(_judge_prompt(m, rounds["open"], rounds["rebut"]), JUDGE_PREFER, f"{sym} 3/3 심판 — 쟁점 정리", 6000)
                rounds["judge"] = _shape_judge(raw)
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
    """대결을 한 번도 안 붙였거나(리포트가 양쪽에 한 건씩은 있을 때), 마지막 대결 뒤 새 리포트가 들어온 보유 종목."""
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
    if now.hour < AUTO_HOUR or _auto_day == day or STATE["running"] or news.STATE["running"] or narrative.STATE["running"]:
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
        last = _q("SELECT id, made_at, rounds, error FROM fin_duels WHERE symbol = ? ORDER BY id DESC LIMIT 1", (h["symbol"],))
        j = ((_j(last[0]["rounds"], {}) or {}).get("judge") or {}) if last else {}
        out.append({"symbol": h["symbol"], "name": h["name"], "bull": len(rep["bull"]), "bear": len(rep["bear"]), "bench": len(rep["bench"]),
                    "last": {"id": last[0]["id"], "made_at": last[0]["made_at"], "tally": j.get("tally"), "error": last[0]["error"]} if last else None,
                    "stale": h["symbol"] in st})
    return {"holdings": out, "state": dict(STATE), "note": NOTE, "auto_hour": AUTO_HOUR, "auto_max": AUTO_MAX, "report_days": REPORT_DAYS,
            "sides": {k: {"label": v["label"], "prefer": v["prefer"]} for k, v in SIDES.items()}, "judge_prefer": JUDGE_PREFER}


def detail(symbol: str, duel_id: Optional[int] = None) -> dict:
    sym = str(symbol or "").upper().strip()
    row = _q("SELECT * FROM fin_duels WHERE symbol = ? AND id = ?", (sym, duel_id)) if duel_id else _q("SELECT * FROM fin_duels WHERE symbol = ? ORDER BY id DESC LIMIT 1", (sym,))
    hist = _q("SELECT id, made_at, error, rounds FROM fin_duels WHERE symbol = ? ORDER BY id DESC LIMIT 30", (sym,))
    name = next((h["name"] for h in news.holdings() if h["symbol"] == sym), sym)
    out = {"symbol": sym, "name": name, "now": material(sym, name), "state": dict(STATE), "note": NOTE, "duel": None,
           "history": [{"id": r["id"], "made_at": r["made_at"], "error": r["error"], "tally": (((_j(r["rounds"], {}) or {}).get("judge") or {}).get("tally"))} for r in hist]}
    if row:
        r = row[0]
        out["duel"] = {"id": r["id"], "day": r["day"], "made_at": r["made_at"], "material": _j(r["material"], {}), "rounds": _j(r["rounds"], None), "model": r["model"], "error": r["error"]}
    return out
