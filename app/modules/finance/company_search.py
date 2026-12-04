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


# v69.2 지수 목록에 아직 없는 새 상장 회사의 영어 이름 (지수 편입 전까지)
EXTRA_NAMES_EN = {"ANT": "Anthropic"}


def companies(with_universe: bool = True) -> list[dict]:
    out: dict[str, dict] = {}
    for t, n in EXTRA_NAMES_EN.items():
        _put(out, t, n)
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


# ---------------------------------------------------------------- v69 이름 → 티커 (병철 2026-12-04 '티커가 아니라 기업이름으로 써도 등록되도록')

_SUFFIX = re.compile(r"(incorporated|inc|corporation|corp|company|co|ltd|limited|plc|pbc|holdings|holding|group|class[a-c]|주식회사|㈜)$")


def _core(s: str) -> str:
    """이름 비교용 — 소문자·기호 빼고, 끝의 Inc·Corp·Holdings 같은 꼬리를 뗀다."""
    n = _norm(s)
    for _ in range(3):
        m = _SUFFIX.search(n)
        if not m or m.start() == 0:
            break
        n = n[:m.start()]
    return n


def _label(c: dict) -> str:
    return c.get("name_ko") or c.get("name_en") or c["ticker"]


def _web(q: str) -> list[dict]:
    """목록에 없는 이름 — 한글이면 네이버 증권 자동완성, 아니면 Yahoo 검색. 실패하면 빈 목록(등록은 오류로 안내)."""
    import json
    import urllib.parse
    from app.modules.finance import collect
    out: list[dict] = []
    try:
        if _HANGUL.search(q):
            raw = collect._get("https://ac.stock.naver.com/ac?q=" + urllib.parse.quote(q) + "&target=stock",
                               ua="Mozilla/5.0", timeout=10)
            for it in (json.loads(raw.decode("utf-8", "replace")).get("items") or [])[:10]:
                code = str(it.get("code") or "").strip().upper()
                nation = str(it.get("nationCode") or it.get("nation") or "").upper()
                if not code:
                    continue
                if nation not in ("", "KOR", "KR"):
                    code = code.split(".")[0]          # 미국 종목은 'NVDA.O' 같은 꼬리를 뗌
                out.append({"ticker": code, "name": str(it.get("name") or "").strip() or None, "via": "naver"})
        else:
            raw = collect._get("https://query2.finance.yahoo.com/v1/finance/search?q=" + urllib.parse.quote(q)
                               + "&quotesCount=10&newsCount=0", ua="Mozilla/5.0", timeout=10)
            for it in (json.loads(raw.decode("utf-8", "replace")).get("quotes") or []):
                if str(it.get("quoteType") or "").upper() not in ("EQUITY", "ETF"):
                    continue
                sym = str(it.get("symbol") or "").strip().upper()
                if sym.endswith((".KS", ".KQ")):
                    sym = sym[:-3]                      # 국내는 6자리
                elif "." in sym and not sym.split(".")[-1] in ("A", "B"):
                    continue                            # 그 밖의 해외 거래소(.L .T …)는 빼고 미국·한국만
                out.append({"ticker": sym, "name": it.get("longname") or it.get("shortname"), "via": "yahoo"})
    except Exception:   # noqa: BLE001 — 인터넷이 안 되면 목록 안에서만 찾음
        return []
    seen, uniq = set(), []
    for x in out:
        if x["ticker"] and x["ticker"] not in seen:
            seen.add(x["ticker"])
            uniq.append(x)
    return uniq


def _base(t: str) -> str:
    t = str(t or "").upper()
    return t[:-3] if t.endswith((".KS", ".KQ")) and len(t) == 9 else t   # '005930.KS' = '005930'


def _dedup(items: list[dict]) -> list[dict]:
    """같은 회사가 '005930' 과 '005930.KS' 로 두 번 나오면 하나로 (이름은 있는 쪽)."""
    out: dict[str, dict] = {}
    for c in items:
        b = _base(c["ticker"])
        e = out.get(b)
        if e is None:
            out[b] = {**c, "ticker": b}
        else:
            for k in ("name_ko", "name_en"):
                e[k] = e.get(k) or c.get(k)
    return list(out.values())


def resolve(q: str) -> dict:
    """티커나 기업 이름(한글·영문, 대소문자·띄어쓰기 무시)을 티커 하나로.
    돌려줌 {ticker, name, via, candidates}: ticker 가 None 이면 후보가 여럿이거나 못 찾은 것(candidates 로 고르게)."""
    raw = str(q or "").strip()
    if not raw:
        return {"ticker": None, "name": None, "via": None, "candidates": []}
    qn, qc = _norm(raw), _core(raw)
    allc = _dedup(companies())
    # v69.1 관계도용으로 이름만 적어 둔 비상장 회사(KNOWN_NAMES 의 '앤트로픽(비상장)' 같은 것)는 등록 후보에서 뺀다
    priv = {c["ticker"]: c for c in allc if "비상장" in (c.get("name_ko") or "") + (c.get("name_en") or "")}
    for c in priv.values():
        names = [_core(re.sub(r"\(비상장\)", "", c.get("name_ko") or "")), _core(c.get("name_en") or "")]
        if c["ticker"].lower() == qn or (qc and any(n and (n == qc or n.startswith(qc)) for n in names)):
            # v69.2 '비상장' 표시는 낡을 수 있다(앤트로픽은 2026-11-19 상장) — 웹에서 같은 이름의 상장 종목을 한 번 더 찾는다
            for q2 in [x for x in (c.get("name_en"), re.sub(r"\(비상장\)", "", c.get("name_ko") or "").strip(), raw) if x]:
                web = [w for w in _web(q2) if _core(w["name"] or "").startswith(_core(q2)) or _core(q2).startswith(_core(w["name"] or "") or "\0")]
                if web:
                    return {"ticker": web[0]["ticker"], "name": web[0]["name"], "via": web[0]["via"], "candidates": []}
            return {"ticker": None, "name": _label(c), "via": "known", "candidates": [], "unlisted": True}
    cs = [c for c in allc if c["ticker"] not in priv]
    # 1) 티커 그대로
    for c in cs:
        if c["ticker"].lower() == qn or _norm(c["ticker"]) == qn:
            return {"ticker": c["ticker"], "name": _label(c), "via": "ticker", "candidates": []}
    # 2) 이름이 딱 맞음 (꼬리 떼고)
    exact = [c for c in cs if qc and qc in (_core(c["name_ko"] or ""), _core(c["name_en"] or ""))]
    if len(exact) == 1:
        return {"ticker": exact[0]["ticker"], "name": _label(exact[0]), "via": "name", "candidates": []}
    if len(exact) > 1:
        return {"ticker": None, "name": None, "via": "name",
                "candidates": [{"ticker": c["ticker"], "name": _label(c)} for c in exact[:8]]}
    # 3) 이름 일부 — 하나뿐이면 그것
    part = [c for c in _dedup(search(raw, 12)) if c["ticker"] not in priv][:8]
    if len(part) == 1:
        return {"ticker": part[0]["ticker"], "name": _label(part[0]), "via": "name", "candidates": []}
    if len(part) > 1:
        return {"ticker": None, "name": None, "via": "name",
                "candidates": [{"ticker": c["ticker"], "name": _label(c)} for c in part]}
    # 4) 목록 밖 — 웹 검색 (이름 꼴일 때 먼저, 티커 꼴이면 그대로 받아 줌: 예전처럼)
    looks_symbol = not _HANGUL.search(raw) and bool(re.match(r"^[A-Za-z0-9][A-Za-z0-9.\-]{0,11}$", raw)) and (len(raw) <= 5 or raw[0].isdigit())
    if looks_symbol:
        return {"ticker": raw.upper(), "name": None, "via": "ticker", "candidates": []}
    web = _web(raw)
    hit = [w for w in web if _core(w["name"] or "") == qc]
    pick = hit[0] if len(hit) == 1 else (web[0] if len(web) == 1 else None)
    if pick:
        return {"ticker": pick["ticker"], "name": pick["name"], "via": pick["via"], "candidates": []}
    if web:
        return {"ticker": None, "name": None, "via": web[0]["via"],
                "candidates": [{"ticker": w["ticker"], "name": w["name"] or w["ticker"]} for w in web[:8]]}
    # v69.1 (병철 '앤트로픽이 비상장으로 뜨는데?') — 상장 목록·웹 어디에도 없는 긴 이름을 티커로 받아 주지 않는다
    #   (예전엔 'Anthropic' 이 'ANTHROPIC' 이라는 없는 티커로 등록됐음). 비상장 회사일 가능성이 큼.
    return {"ticker": None, "name": None, "via": None, "candidates": [], "unlisted": True}
