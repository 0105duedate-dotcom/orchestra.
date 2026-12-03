"""에크먼 투자 판단 엔진 (v65, 병철 2026-12-03).

티커 하나 → 네 단계:
  ① 사실 모으기 : 근거 카드(evidence_cards, 유튜브·IB·기사) + orchestra 숫자(구루의 눈 scorecard — SEC 재무·주가·컨센서스)
                  + 심층 분석 최신 완성 판 요약(있으면) — 모두 '있는 것만', 실패한 칸은 빈칸으로
  ② 에크먼 기록 : ackman_corpus(성공·실패 반성 사례 포함) 전문 검색 + ackman_13f(그 종목을 들었나·언제 늘리고 줄였나)
  ③ 8대 원칙 채점 : 단순·예측가능성 · 잉여현금흐름 · 시장 지배력 · 진입장벽 · 외부변수 저노출 · 재무건전성 · 경영진·지배구조 · 밸류에이션
                  → 원칙마다 Pass / Watch / Fail + 이유(이 회사 숫자와 에크먼 말·사례를 이어서)
  ④ 렌즈 의견 : Long / Pass / Short + 핵심 촉매 + 과거 에크먼 언행 대조 + 킬 스위치(이렇게 되면 틀린 것 — 손절 조건)
모델: Gemini 4 Neon (Vertex, 추론 깊이 high) → 안 되면 Gemini 3.1 Pro Preview → Vertex 를 못 쓰면 Jev 배차 (llm.deep_json).
의견은 '에크먼의 기준으로 보면'이라는 렌즈일 뿐이다 — 매매 결정은 병철이 화면에서 한다 (기억 저장소에 kind=결정 을 쓰지 않음).
"""
from __future__ import annotations

import json
import re
from typing import Any, Optional

from app.modules.ackman import llm as L
from app.modules.ackman import store as A

PRINCIPLES = [
    ("simple_predictable", "단순·예측 가능성", "무엇으로 돈을 버는지 한 문장으로 말할 수 있고 5~10년 뒤 매출·이익을 대략 그릴 수 있는가 (넷플릭스 2022 손절의 기준)"),
    ("fcf", "잉여현금흐름", "이익이 실제 현금(영업현금흐름 − 설비투자)으로 들어오고 주식보상을 빼고도 남는가"),
    ("dominance", "시장 지배력", "업계 1~2위이고 가격을 올려도 고객이 남는가"),
    ("barriers", "진입장벽", "새 회사가 따라 하기 어려운 이유(규모·네트워크·브랜드·전환 비용·면허)가 있는가"),
    ("low_extrinsic", "외부변수 저노출", "원자재·금리·환율·규제·경기처럼 회사가 어쩔 수 없는 변수에 이익이 덜 흔들리는가 (밸리언트·허벌라이프 교훈)"),
    ("balance_sheet", "재무건전성", "빚이 적어 불황에도 새로 빌리거나 주식을 찍지 않고 버티는가 (타깃 레버리지 교훈)"),
    ("management", "경영진·지배구조", "경영진이 자본을 잘 배분하고 약속을 지켜 왔는가, 소수 주주 목소리가 통하는 구조인가 (치폴레·캐나디언 퍼시픽)"),
    ("valuation", "밸류에이션", "몇 년 뒤 주당 이익(또는 FCF) × 합리적 배수로 연 기대 수익률이 높은가 — 올라서 기준을 못 넘으면 판다 (힐튼)"),
]
GRADES = ("Pass", "Watch", "Fail")
VERDICTS = ("Long", "Pass", "Short")

RULE = """너는 빌 애크먼(Pershing Square Capital Management)의 투자 원칙과 과거 사례로 종목을 보는 애널리스트다.
주어진 자료(facts · corpus · holdings_13f)만 쓴다. 자료에 없는 숫자·인용·사건을 지어내지 않는다 — 모르면 data_gaps 에 적는다.
corpus 를 근거로 쓸 때는 그 id 를 corpus_ids 에 단다. 성공 사례만이 아니라 실패·반성(post_mortem) 사례와 반드시 대조한다.
에크먼은 레버리지 없는 집중 투자, 단순·예측 가능한 현금 창출 사업, 고칠 수 있는 이유로 싸진 회사(촉매)를 좋아하고,
예측 가능성이 깨지면 빨리 판다(넷플릭스 2022), 규제·여론·인수 의존 사업에서 크게 데였다(밸리언트), 숏은 매우 드물고 공개 캠페인 비용이 크다(허벌라이프).
의견(verdict)은 '에크먼의 기준으로 보면'이라는 렌즈 의견이다. Short 는 사업 자체가 구조적으로 망가졌다는 근거가 분명할 때만.
모든 글은 한국어로. JSON 객체 하나만 출력한다."""

SHAPE = """출력 JSON 모양:
{"ticker": "...", "company": "회사 이름(자료에 있으면)",
 "principles": [{"key": "simple_predictable|fcf|dominance|barriers|low_extrinsic|balance_sheet|management|valuation",
                 "grade": "Pass|Watch|Fail", "reason": "이 회사 숫자·사실 + 에크먼 기준을 이어 2~4문장",
                 "evidence": ["쓴 숫자·카드 요지 짧게"], "corpus_ids": [정수]}],   ← 8개 모두, 위 순서대로
 "verdict": "Long|Pass|Short", "conviction": 0~1,
 "thesis": "에크먼이라면 이 회사를 어떻게 한 문단으로 설명할까 (3~5문장)",
 "catalysts": [{"what": "핵심 촉매", "when": "시점·조건", "why": "왜 가치를 드러내나"}],
 "ackman_parallels": [{"case": "과거 사례 이름", "corpus_id": 정수 또는 null, "type": "win|loss|post_mortem",
                       "similarity": "무엇이 닮았나", "lesson": "그 사례가 이 종목에 주는 경고·교훈"}],
 "ackman_actual": "에크먼·퍼싱이 이 종목에 실제로 한 일(13F 보유·증감·13D·발언) — 자료에 없으면 '기록 없음'",
 "kill_switch": [{"condition": "이렇게 되면 이 논리가 틀린 것", "metric": "볼 숫자", "threshold": "기준값"}],
 "valuation_view": "기대 수익률 관점 (자료의 PER·FCF 수익률·성장 숫자로, 계산은 간단히)",
 "data_gaps": ["판단하려면 더 필요한 자료"],
 "summary_ko": "세 줄 요약"}"""


def _safe(fn, *a, **k):
    try:
        return fn(*a, **k)
    except Exception as e:   # noqa: BLE001 — 칸 하나가 비어도 분석은 진행
        return {"error": f"{type(e).__name__}: {str(e)[:200]}"}


def _norm(t: str) -> str:
    t = (t or "").strip().upper().lstrip("$")
    if not re.fullmatch(r"[A-Z0-9][A-Z0-9.\-]{0,9}", t):
        raise ValueError(f"티커 모양이 아님: {t!r}")
    try:
        from app.modules.finance import store as FS
        return FS.norm_ticker(t)
    except Exception:   # noqa: BLE001
        return t


def _company_name(t: str) -> Optional[str]:
    try:
        from app.modules.finance import store as FS
        u = FS.universe().get(t) or {}
        return u.get("name")
    except Exception:   # noqa: BLE001
        return None


def gather(ticker: str) -> dict:
    """① + ② — 모델에 넣을 자료 묶음 (모두 '있는 것만')."""
    t = _norm(ticker)
    from app.modules.evidence import store as E
    ev = _safe(E.evidence_for, t, 30)
    cards = []
    if isinstance(ev, dict) and not ev.get("error"):
        for c in (ev.get("long") or []) + (ev.get("short") or []) + (ev.get("other") or []):
            cards.append({"id": c["id"], "date": (c.get("published_at") or c.get("collected_at") or "")[:10], "type": c["source_type"],
                          "source": c.get("source_name"), "stance": c["stance"], "claim": (c.get("claim") or "")[:300],
                          "metrics": c.get("metrics")})
    facts: dict[str, Any] = {"evidence_cards": cards[:30], "evidence_counts": (ev or {}).get("counts") if isinstance(ev, dict) else None}
    from app.modules.finance import gurus as G
    facts["numbers"] = _safe(G.scorecard, t)
    try:
        from app.modules.finance import dossier as D
        d = D.get_dossier(t)
        v = next((x for x in reversed(d.get("versions") or []) if x.get("state") == "완성"), None)
        if v:
            full = D.get_dossier(t, v["n"])["version"]
            facts["dossier"] = {"n": v["n"], "as_of": v.get("as_of_period"), "summary": (v.get("summary") or "")[:3000],
                                "sections": {k: (full["sections"][k]["body"] or "")[:2500]
                                             for k in ("business", "moat", "industry", "management", "risks") if k in full.get("sections", {})}}
    except Exception as e:   # noqa: BLE001 — 심층 분석이 없는 종목도 있음
        facts["dossier"] = {"none": f"{type(e).__name__}: {str(e)[:120]}"}
    name = _company_name(t)
    words = [t] + ([name.split()[0]] if name else [])
    corpus = A.search(t, ticker=t, limit=8)
    seen = {c["id"] for c in corpus}
    for c in A.search(" ".join(words), limit=8):
        if c["id"] not in seen:
            corpus.append(c)
            seen.add(c["id"])
    for c in A.search("", category="post_mortem", limit=6) + A.search("", outcome="win", limit=6):   # 반성·성공 사례는 늘 대조
        if c["id"] not in seen:
            corpus.append(c)
            seen.add(c["id"])
    corpus_brief = [{"id": c["id"], "date": (c.get("published_at") or "")[:10], "type": c["source_type"], "category": c["category"],
                     "outcome": c["outcome"], "tickers": c["ticker_list"], "title": c["title"], "summary": (c.get("summary") or "")[:900],
                     "key_quotes": (c.get("key_quotes") or [])[:4]} for c in corpus[:24]]
    h = A.holdings(ticker=t, limit=20)
    holdings = [{"type": r["filing_type"], "period": r["period"], "filed": r["filed_at"], "shares": r["shares"], "value_usd": r["value_usd"],
                 "weight": r["weight"], "change": r["change"], "change_pct": r["change_pct"], "percent_of_class": r["percent_of_class"],
                 "put_call": r["put_call"] or None} for r in h]
    latest = A.periods()[:1]
    top = [{"ticker": r["ticker"], "issuer": r["issuer"], "weight": r["weight"], "change": r["change"]}
           for r in (A.holdings(period=latest[0], limit=15) if latest else [])]
    return {"ticker": t, "company": name, "facts": facts, "corpus": corpus_brief, "holdings_13f": holdings,
            "pershing_latest_portfolio": {"period": latest[0] if latest else None, "top": top}}


def build_prompt(material: dict) -> str:
    pr = "\n".join(f"{i + 1}. {k} — {ko}: {what}" for i, (k, ko, what) in enumerate(PRINCIPLES))
    return "\n\n".join([
        f"# 종목: {material['ticker']}" + (f" ({material['company']})" if material.get("company") else ""),
        "# Pershing Square 8대 투자 원칙 (이 순서·key 그대로 채점)", pr,
        "# 자료 (JSON)", json.dumps({k: material[k] for k in ("facts", "corpus", "holdings_13f", "pershing_latest_portfolio")},
                                  ensure_ascii=False, default=str)[:180000],
        SHAPE,
    ])


def _ids(v: Any, valid: set[int]) -> list[int]:
    out = []
    for x in v or []:
        try:
            i = int(x)
        except (TypeError, ValueError):
            continue
        if i in valid and i not in out:
            out.append(i)
    return out


def normalize(raw: Any, material: dict) -> dict:
    """모델 답을 정해진 모양으로 — 원칙 8개 · 등급·의견 값 검사 · 없는 corpus id 지움."""
    if not isinstance(raw, dict):
        raise ValueError("분석 답이 JSON 객체가 아님")
    valid = {c["id"] for c in material.get("corpus") or []}
    got = {str(p.get("key")): p for p in raw.get("principles") or [] if isinstance(p, dict)}
    principles = []
    for k, ko, _ in PRINCIPLES:
        p = got.get(k) or {}
        g = str(p.get("grade") or "").strip().title()
        principles.append({"key": k, "title": ko, "grade": g if g in GRADES else "Watch",
                           "reason": str(p.get("reason") or "자료가 부족해 판단 보류").strip(),
                           "evidence": [str(e)[:200] for e in (p.get("evidence") or [])][:5],
                           "corpus_ids": _ids(p.get("corpus_ids"), valid), "missing": not p})
    v = str(raw.get("verdict") or "").strip().title()
    try:
        conv = max(0.0, min(1.0, float(raw.get("conviction"))))
    except (TypeError, ValueError):
        conv = None
    par = []
    for x in raw.get("ackman_parallels") or []:
        if isinstance(x, dict) and x.get("case"):
            cid = _ids([x.get("corpus_id")], valid)
            par.append({"case": str(x["case"])[:120], "corpus_id": cid[0] if cid else None, "type": str(x.get("type") or "")[:20],
                        "similarity": str(x.get("similarity") or "")[:400], "lesson": str(x.get("lesson") or "")[:400]})
    ks = [{"condition": str(x.get("condition") or "")[:300], "metric": str(x.get("metric") or "")[:120], "threshold": str(x.get("threshold") or "")[:120]}
          for x in raw.get("kill_switch") or [] if isinstance(x, dict) and x.get("condition")]
    cat = [{"what": str(x.get("what") or "")[:300], "when": str(x.get("when") or "")[:120], "why": str(x.get("why") or "")[:300]}
           for x in raw.get("catalysts") or [] if isinstance(x, dict) and x.get("what")]
    score = {g: sum(1 for p in principles if p["grade"] == g) for g in GRADES}
    return {
        "ticker": material["ticker"], "company": raw.get("company") or material.get("company"),
        "principles": principles, "score": score,
        "verdict": v if v in VERDICTS else "Pass", "verdict_raw": raw.get("verdict"), "conviction": conv,
        "thesis": str(raw.get("thesis") or ""), "catalysts": cat[:6], "ackman_parallels": par[:6],
        "ackman_actual": str(raw.get("ackman_actual") or ("기록 없음" if not material.get("holdings_13f") else "")),
        "kill_switch": ks[:6], "valuation_view": str(raw.get("valuation_view") or ""),
        "data_gaps": [str(x)[:200] for x in raw.get("data_gaps") or []][:8], "summary_ko": str(raw.get("summary_ko") or ""),
        "inputs": {"evidence_cards": len(material["facts"].get("evidence_cards") or []), "corpus": len(material.get("corpus") or []),
                   "holdings_13f": len(material.get("holdings_13f") or []),
                   "numbers": "error" not in (material["facts"].get("numbers") or {"error": 1}),
                   "dossier": "none" not in (material["facts"].get("dossier") or {"none": 1})},
        "note": "에크먼의 원칙·과거 사례로 본 렌즈 의견입니다 — 매수·매도 결정은 병철이 화면에서 합니다.",
    }


def analyze(ticker: str, *, force: bool = False, max_age_h: float = 24.0, llm=None) -> dict:
    """에크먼 렌즈 분석 (같은 종목을 24시간 안에 또 부르면 저장된 결과 — force 면 새로)."""
    t = _norm(ticker)
    if not force:
        last = A.latest_analysis(t)
        if last:
            from datetime import datetime
            try:
                age = (datetime.now() - datetime.strptime(last["created_at"], A.TS)).total_seconds() / 3600
            except ValueError:
                age = 1e9
            if age < max_age_h:
                return {**last["result"], "cached": True, "created_at": last["created_at"], "model": last["model"], "usd": last["usd"]}
    from app.modules.evidence import store as E
    material = gather(t)
    try:
        raw, use = (llm or L.deep_json)(build_prompt(material), RULE, what=f"에크먼 렌즈 {t}")
    except Exception as e:
        E.log_health("ackman.analyst", "error", f"{t}: {type(e).__name__}: {str(e)[:300]}")
        raise
    res = normalize(raw, material)
    res["model"], res["usd"], res["lane"] = use.get("model"), use.get("usd"), use.get("lane")
    res["created_at"] = A.now()
    A.save_analysis(t, res, use.get("model"), use.get("usd"))
    E.log_health("ackman.analyst", "info", f"{t}: {res['verdict']} (Pass {res['score']['Pass']}·Watch {res['score']['Watch']}·Fail {res['score']['Fail']}) — {use.get('model')}")
    return {**res, "cached": False}


def brief(res: dict) -> dict:
    """대화·MCP·텔레그램용 짧은 모양."""
    return {"ticker": res.get("ticker"), "verdict": res.get("verdict"), "conviction": res.get("conviction"), "score": res.get("score"),
            "principles": [{"title": p["title"], "grade": p["grade"], "reason": p["reason"][:240]} for p in res.get("principles") or []],
            "catalysts": [c["what"] for c in res.get("catalysts") or []],
            "ackman_parallels": [f"{p['case']}: {p['lesson'][:160]}" for p in res.get("ackman_parallels") or []],
            "kill_switch": [f"{k['condition']} ({k['metric']} {k['threshold']})".strip() for k in res.get("kill_switch") or []],
            "ackman_actual": res.get("ackman_actual"), "summary_ko": res.get("summary_ko"), "model": res.get("model"),
            "created_at": res.get("created_at"), "cached": res.get("cached"), "note": res.get("note")}
