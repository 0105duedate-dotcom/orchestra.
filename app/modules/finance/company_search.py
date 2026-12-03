"""티커·기업명 검색 (v66, 병철 2026-12-04 '기업보고서 맨 위에 티커·기업명 검색 — 영문·한글 모두, 대소문자 무시').

후보 = ④ 기업 보고서(fin_dossiers) · ③ 기업 분석 목록(fin_picks) · 내 계좌 보유(news.holdings) · S&P500·나스닥100 범위(fin_universe).
이름은 한국어(fin_names · KNOWN_NAMES · 계좌의 종목 이름)와 영어(fin_universe · fin_companies)를 함께 본다.
검색어가 비면 '내 회사들'(보고서·분석 목록·보유)만 돌려준다 — ③ 의 퍼싱 스퀘어·컨센서스 종목 고르기에도 쓴다.
"""
from __future__ import annotations

import re
from typing import Optional

from app.modules.finance import store

_HANGUL = re.compile(r"[가-힣]")


def _norm(s: str) -> str:
    return re.sub(r"[\s.,&()'\-·]+", "", str(s or "").lower())


def _put(out: dict, t: str, name: Optional[str]) -> dict:
    t = str(t or "").strip().upper()
    e = out.setdefault(t, {"ticker": t, "name_ko": None, "name_en": None, "dossier": False, "pick": None, "holding": False})
    n = (name or "").strip()
    if n and n.upper() != t and n.lower() not in ("n/a", "na", "-"):
        k = "name_ko" if _HANGUL.search(n) else "name_en"
        e[k] = e[k] or n
    return e


def companies(with_universe: bool = True) -> list[dict]:
    out: dict[str, dict] = {}
    for t, n in store.KNOWN_NAMES.items():
        if _HANGUL.search(n or ""):
            _put(out, t, n)
    for r in store._q("SELECT ticker, name FROM fin_names"):
        _put(out, r["ticker"], r["name"])
    for r in store._q("SELECT ticker, name FROM fin_companies"):
        _put(out, r["ticker"], r["name"])
    if with_universe:
        for r in store._q("SELECT ticker, name FROM fin_universe"):
            _put(out, r["ticker"], r["name"])
    for r in store._q("SELECT ticker FROM fin_dossiers"):
        _put(out, r["ticker"], None)["dossier"] = True
    from app.modules.finance import build
    for r in build._q("SELECT ticker, stage FROM fin_picks"):   # build._q 가 표를 먼저 만듦
        _put(out, r["ticker"], None)["pick"] = r["stage"]
    try:
        from app.modules.finance import news
        for h in news.holdings():
            if not h.get("etf"):
                _put(out, h["symbol"], h.get("name"))["holding"] = True
    except Exception:   # noqa: BLE001 — 계좌 기록이 없어도 검색은 됨
        pass
    return list(out.values())


def mine() -> list[dict]:
    """보고서·분석 목록·보유 중 하나라도 걸린 회사 (검색어 없을 때)."""
    items = [c for c in companies(with_universe=False) if c["dossier"] or c["pick"] or c["holding"]]
    items.sort(key=lambda c: (not c["holding"], not c["pick"], not c["dossier"], c["ticker"]))
    return items


def search(q: str, limit: int = 12) -> list[dict]:
    qn = _norm(q)
    if not qn:
        return mine()[:max(1, limit)]
    ranked = []
    for c in companies():
        t = c["ticker"].lower()
        names = [_norm(c["name_ko"]), _norm(c["name_en"])]
        if t == qn or _norm(t) == qn:
            r = 0
        elif t.startswith(qn):
            r = 1
        elif any(n.startswith(qn) for n in names if n):
            r = 2
        elif any(qn in n for n in names if n):
            r = 3
        else:
            continue
        mine_boost = 0 if (c["dossier"] or c["holding"] or c["pick"]) else 1
        ranked.append(((r, mine_boost, not c["dossier"], len(t), t), c))
    ranked.sort(key=lambda x: x[0])
    return [c for _, c in ranked[:max(1, limit)]]


def link(ticker: str) -> dict:
    """v66 한 회사의 '지금 상태' 한 묶음 — ④ 기업 보고서 · 에크먼 렌즈 · 유명 투자자 컨센서스 · 근거 카드.
    ③ 기업 분석 · 포트폴리오 화면이 이것 하나로 ④ 에서 바뀐 것(새 판·결정 근거·에크먼 분석)을 그대로 보여 준다. 갈래 하나가 실패해도 나머지는 돎."""
    t = str(ticker or "").strip().upper()
    if not t or len(t) > 12:
        raise ValueError("티커를 확인해 주세요")
    out: dict = {"ticker": t, "errors": []}
    try:
        from app.modules.finance import dossier
        d = next((x for x in dossier.list_dossiers() if x["ticker"] == t), None)
        out["dossier"] = d and {k: d.get(k) for k in ("name", "status", "versions", "drafting", "last_n", "as_of_period", "finished_at", "summary")}
    except Exception as e:   # noqa: BLE001
        out["dossier"] = None
        out["errors"].append(f"보고서: {str(e)[:120]}")
    try:
        from app.modules.ackman import store as A
        a = A.latest_analysis(t)
        r = (a or {}).get("result") or {}
        out["ackman"] = a and {"verdict": r.get("verdict"), "conviction": r.get("conviction"), "score": r.get("score"),
                               "summary_ko": r.get("summary_ko"), "created_at": a.get("created_at"), "model": a.get("model")}
    except Exception as e:   # noqa: BLE001
        out["ackman"] = None
        out["errors"].append(f"에크먼: {str(e)[:120]}")
    try:
        from app.modules.ackman import superinvestors as SI
        c = SI.consensus(t)
        out["consensus"] = {"score": c["consensus"], "label": c["label"], "n_signals": c["n_signals"],
                            "holders": [i["name"] for i in c["investors"] if i["holds"]]}
    except Exception as e:   # noqa: BLE001
        out["consensus"] = None
        out["errors"].append(f"컨센서스: {str(e)[:120]}")
    try:
        from app.modules.evidence import store as E
        out["evidence"] = E.stance_counts(E.cards_by_ticker(t, limit=200))
    except Exception as e:   # noqa: BLE001
        out["evidence"] = None
        out["errors"].append(f"근거 카드: {str(e)[:120]}")
    return out
