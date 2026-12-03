"""유명 투자자 컨센서스 (v66, 병철 2026-12-04 '컨센서스 메뉴 — 버핏·에크먼·드러켄밀러·테퍼·클라만·마이클 버리가 이 기업에 어떤 포지션인지').

  · 수집 : SEC EDGAR 공식 API 로 투자자마다 13F-HR(분기 보유 목록)을 받아 superinvestor_13f 에 넣는다.
           sec.py(퍼싱 스퀘어용)의 정보 표 읽기·직전 분기 맞대기(classify)·티커 맞추기를 그대로 쓰고, CIK 만 투자자마다 다르다.
           에크먼(퍼싱 스퀘어)은 이미 ackman_13f 에 있으므로 다시 받지 않고 거기서 읽는다.
           투자자 하나가 실패해도 다음 투자자는 계속 (health_log source = superinvestor.sec). 하루 한 번(13F 는 분기마다 나옴).
  · 점수 : 투자자마다 -100(강한 숏) ~ 0(중립) ~ +100(강한 롱).
           보통주 보유 = 롱 쪽(기본 +35, 그 투자자 포트폴리오 비중이 클수록 최대 +30 더), 직전 분기 대비 신규 +25 · 증액 +15 · 감액 -30,
           전량 매도 = -50, 풋옵션 = 숏 쪽(-60, 비중이 클수록 더, 신규·증액이면 -15 더), 콜옵션 = 롱 쪽(+45).
           근거 카드(evidence_cards) 가운데 그 투자자 이름이 나오는 롱 발언 +10(최대 +20) · 공개 숏 발언 -25(최대 -50).
           컨센서스 = 신호가 있는 투자자 점수의 평균 (보유도 발언도 없는 투자자는 빼고 셈).
  · 13F 의 한계: 분기 끝 45일 뒤에 나오는 늦은 자료이고, 미국 상장 주식·옵션의 '롱' 보유만 보인다(공매도는 안 나옴).
"""
from __future__ import annotations

import json
import os
from typing import Any, Callable, Optional

from app.modules.ackman import sec
from app.modules.ackman import store as A

SRC = "superinvestor.sec"
EVERY_H = 24
FIRST = 2          # 처음엔 최근 2분기 (직전 분기와 맞대려면 둘)
PER_RUN = 2        # 그 뒤엔 새 13F 만, 투자자마다 최대 2건

# CIK = SEC 가 기관마다 붙인 고유 번호. aliases = 근거 카드·기사에서 그 사람을 알아볼 이름들.
INVESTORS: list[dict] = [
    {"key": "buffett", "name": "워런 버핏", "firm": "Berkshire Hathaway", "cik": "0001067983",
     "aliases": ["buffett", "버핏", "berkshire", "버크셔"]},
    {"key": "ackman", "name": "빌 애크먼", "firm": "Pershing Square", "cik": sec.CIK,
     "aliases": ["ackman", "애크먼", "에크먼", "pershing", "퍼싱"]},
    {"key": "druckenmiller", "name": "스탠리 드러켄밀러", "firm": "Duquesne Family Office", "cik": "0001536411",
     "aliases": ["druckenmiller", "드러켄밀러", "duquesne"]},
    {"key": "tepper", "name": "데이비드 테퍼", "firm": "Appaloosa", "cik": "0001656456",
     "aliases": ["tepper", "테퍼", "appaloosa", "아팔루사"]},
    {"key": "klarman", "name": "세스 클라만", "firm": "Baupost Group", "cik": "0001061768",
     "aliases": ["klarman", "클라만", "baupost", "바우포스트"]},
    {"key": "burry", "name": "마이클 버리", "firm": "Scion Asset Management", "cik": "0001649339",
     "aliases": ["burry", "버리", "scion", "사이언"]},
]

SCHEMA = """
CREATE TABLE IF NOT EXISTS superinvestor_13f (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    investor TEXT NOT NULL,
    cik TEXT NOT NULL,
    accession TEXT NOT NULL,
    filed_at TEXT,
    period TEXT,
    issuer TEXT,
    title_of_class TEXT,
    cusip TEXT,
    ticker TEXT,
    shares REAL,
    value_usd REAL,
    weight REAL,
    put_call TEXT NOT NULL DEFAULT '',
    change TEXT,
    shares_prev REAL,
    change_pct REAL,
    source_url TEXT,
    collected_at TEXT NOT NULL,
    UNIQUE (cik, accession, cusip, put_call)
);
CREATE INDEX IF NOT EXISTS superinvestor_13f_ticker ON superinvestor_13f(ticker, investor, period);
CREATE INDEX IF NOT EXISTS superinvestor_13f_inv ON superinvestor_13f(investor, period);
"""
_READY: set = set()

Fetch = Callable[[str], bytes]


def _ensure() -> None:
    from app.core import db
    k = str(db.DB_PATH)
    if k in _READY:
        return
    c = A.conn()
    try:
        with c:
            c.executescript(SCHEMA)
    finally:
        c.close()
    _READY.add(k)


def q(sql: str, params=()) -> list[dict]:
    _ensure()
    return A.q(sql, params)


def investors() -> list[dict]:
    """config/superinvestors.json 이 있으면 그것으로 바꿈 (같은 모양의 목록) — 없으면 코드 기본값."""
    from app.core.db import ROOT_DIR
    p = ROOT_DIR / "config" / "superinvestors.json"
    if p.exists():
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(d, list) and all(isinstance(x, dict) and x.get("key") and x.get("cik") for x in d):
                return d
        except (OSError, ValueError):
            pass
    return INVESTORS


def _int_cik(cik: str) -> str:
    return str(int(cik))


def folder(cik: str, acc: str) -> str:
    return f"https://www.sec.gov/Archives/edgar/data/{_int_cik(cik)}/{acc.replace('-', '')}"


def recent_13f(cik: str, get: Fetch) -> list[dict]:
    d = json.loads(get(f"https://data.sec.gov/submissions/CIK{cik.zfill(10)}.json"))
    r = (d.get("filings") or {}).get("recent") or {}
    out = []
    for i, form in enumerate(r.get("form") or []):
        if form != "13F-HR":      # 정정 공시(/A)는 같은 분기가 겹쳐 넣지 않음
            continue
        out.append({"form": form, "accession": r["accessionNumber"][i], "filed": (r.get("filingDate") or [None] * (i + 1))[i],
                    "period": (r.get("reportDate") or [None] * (i + 1))[i] or None})
    return out


def _info_url(cik: str, acc: str, get: Fetch) -> Optional[str]:
    idx = json.loads(get(folder(cik, acc) + "/index.json"))
    items = [it.get("name") or "" for it in ((idx.get("directory") or {}).get("item") or [])]
    xmls = [n for n in items if n.lower().endswith(".xml") and n.lower() != "primary_doc.xml"]
    prefer = [n for n in xmls if "info" in n.lower() or "table" in n.lower()]
    for n in prefer + [n for n in xmls if n not in prefer]:
        return f"{folder(cik, acc)}/{n}"
    return None


def _prev(inv: str, period: str) -> Optional[list[dict]]:
    r = q("SELECT MAX(period) p FROM superinvestor_13f WHERE investor = ? AND period < ?", (inv, period))
    p = r[0]["p"] if r else None
    if not p:
        return None
    return q("SELECT issuer, title_of_class, cusip, value_usd, shares, put_call, ticker FROM superinvestor_13f"
             " WHERE investor = ? AND period = ? AND COALESCE(change, '') != 'exit'", (inv, p))


def _have(inv: str, acc: str) -> bool:
    return bool(q("SELECT 1 FROM superinvestor_13f WHERE investor = ? AND accession = ? LIMIT 1", (inv, acc)))


def ingest(inv: dict, f: dict, get: Fetch, names: dict) -> int:
    url = _info_url(inv["cik"], f["accession"], get)
    if not url:
        raise ValueError(f"{f['accession']}: 정보 표 XML 이 없음")
    rows = sec.parse_info_table(get(url), thousands=(f.get("filed") or "9999") < sec.THOUSANDS_UNTIL)
    for r in rows:
        r["ticker"] = sec.ticker_for(r["cusip"], r.get("issuer") or "", names)
    made = 0
    _ensure()
    for r in sec.classify(rows, _prev(inv["key"], f.get("period") or f.get("filed") or "")):
        t = r.get("ticker") or sec.ticker_for(r["cusip"], r.get("issuer") or "", names)
        n = A.x("INSERT OR IGNORE INTO superinvestor_13f (investor, cik, accession, filed_at, period, issuer, title_of_class, cusip, ticker,"
                " shares, value_usd, weight, put_call, change, shares_prev, change_pct, source_url, collected_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (inv["key"], inv["cik"], f["accession"], f.get("filed"), f.get("period"), r.get("issuer"), r.get("title_of_class"),
                 r["cusip"], t, r.get("shares"), r.get("value_usd"), r.get("weight"), r.get("put_call") or "", r.get("change"),
                 r.get("shares_prev"), r.get("change_pct"), folder(inv["cik"], f["accession"]), A.now()))
        made += int(bool(n))
    return made


def run(get: Optional[Fetch] = None, run_id: Optional[str] = None, only: Optional[list[str]] = None) -> dict:
    """투자자마다 새 13F 만 받아 넣는다. 한 투자자가 실패해도 다음 투자자는 계속."""
    from app.modules.evidence import store as E
    get = get or sec.fetch
    out: dict[str, Any] = {"investors": {}, "rows": 0, "errors": []}
    names = sec.name_map(get)
    for inv in investors():
        if inv["key"] == "ackman" or (only and inv["key"] not in only):
            continue      # 에크먼은 ackman_13f (sec.py) 가 이미 받음
        got = {"filings": 0, "rows": 0}
        try:
            fl = recent_13f(inv["cik"], get)
            first = not q("SELECT 1 FROM superinvestor_13f WHERE investor = ? LIMIT 1", (inv["key"],))
            fl = fl[: FIRST if first else PER_RUN]
            for f in sorted(fl, key=lambda z: (z.get("period") or "", z.get("filed") or "")):   # 옛 분기부터 → 직전 분기와 비교
                if _have(inv["key"], f["accession"]):
                    continue
                try:
                    n = ingest(inv, f, get, names)
                    got["filings"] += 1
                    got["rows"] += n
                except Exception as e:   # noqa: BLE001
                    out["errors"].append(f"{inv['key']} {f['accession']}: {str(e)[:200]}")
                    E.log_health(SRC, "error", f"{inv['name']} 13F {f['accession']}: {type(e).__name__}: {str(e)[:300]}", run_id=run_id)
            if got["filings"]:
                E.log_health(SRC, "info", f"{inv['name']} 13F {got['filings']}건 {got['rows']}줄", run_id=run_id)
        except Exception as e:   # noqa: BLE001
            out["errors"].append(f"{inv['key']}: {str(e)[:200]}")
            E.log_health(SRC, "error", f"{inv['name']} 공시 목록: {type(e).__name__}: {str(e)[:300]}", run_id=run_id)
        out["investors"][inv["key"]] = got
        out["rows"] += got["rows"]
    if not os.environ.get("SEC_USER_AGENT"):
        E.log_health(SRC, "warn", "SEC_USER_AGENT 가 .env 에 없어 기본값으로 요청함", run_id=run_id)
    A.meta_set("last_superinvestors", A.now())
    return out


# ---------------------------------------------------------------- 점수 · 컨센서스
CHANGE_KO = {"new": "신규", "increase": "증액", "same": "유지", "decrease": "감액", "exit": "전량 매도", None: "—"}
CHANGE_PT = {"new": 25, "increase": 15, "same": 0, "decrease": -30}


def _clamp(v: float) -> int:
    return int(round(max(-100.0, min(100.0, v))))


def position_score(rows: list[dict], cards: Optional[list[dict]] = None) -> dict:
    """그 투자자의 최신 분기 줄들(보통주·풋·콜·전량 매도) + 그 투자자 발언 카드 → {score, label, reasons}. 신호가 없으면 score=None."""
    pts, reasons = 0.0, []
    sig = False
    for r in rows:
        pc = (r.get("put_call") or "").title()
        ch = r.get("change")
        w = float(r.get("weight") or 0)
        if ch == "exit":
            if pc == "Put":    # 풋을 정리한 것은 숏 신호가 사라진 것
                pts += 20
                reasons.append("풋옵션 정리 +20")
            else:
                pts -= 50
                reasons.append(f"{'콜옵션 ' if pc == 'Call' else ''}전량 매도 −50")
            sig = True
        elif pc == "Put":
            v = -60 - min(25.0, w * 250) - (15 if ch in ("new", "increase") else 0)
            pts += v
            reasons.append(f"풋옵션 보유{(' (' + CHANGE_KO[ch] + ')') if ch in ('new', 'increase') else ''} {v:+.0f}")
            sig = True
        elif pc == "Call":
            v = 45 + min(20.0, w * 200) + (10 if ch in ("new", "increase") else -15 if ch == "decrease" else 0)
            pts += v
            reasons.append(f"콜옵션 보유 {v:+.0f}")
            sig = True
        else:
            v = 35 + min(30.0, w * 300) + CHANGE_PT.get(ch, 0)
            pts += v
            reasons.append(f"보통주 비중 {w * 100:.1f}%{(' · ' + CHANGE_KO[ch]) if ch in CHANGE_PT else ''} {v:+.0f}")
            sig = True
    bull = [c for c in cards or [] if c.get("stance") == "bull"]
    bear = [c for c in cards or [] if c.get("stance") == "bear"]
    if bull:
        v = min(20, 10 * len(bull))
        pts += v
        reasons.append(f"롱 발언 {len(bull)}건 +{v}")
        sig = True
    if bear:
        v = min(50, 25 * len(bear))
        pts -= v
        reasons.append(f"공개 숏 발언 {len(bear)}건 −{v}")
        sig = True
    if not sig:
        return {"score": None, "label": "보유·발언 없음", "reasons": []}
    s = _clamp(pts)
    return {"score": s, "label": label(s), "reasons": reasons}


def label(s: Optional[float]) -> str:
    if s is None:
        return "신호 없음"
    if s >= 60:
        return "강한 롱"
    if s >= 20:
        return "롱"
    if s > -20:
        return "중립"
    if s > -60:
        return "숏"
    return "강한 숏"


def _latest_rows(inv: dict, t: str) -> tuple[Optional[str], Optional[str], list[dict]]:
    """그 투자자의 가장 최근 분기에서 이 티커 줄들 (전량 매도 줄 포함). → (분기, 공시일, 줄들)."""
    if inv["key"] == "ackman":
        p = q("SELECT MAX(period) p FROM ackman_13f WHERE filing_type LIKE '13F%'")
        per = p[0]["p"] if p else None
        if not per:
            return None, None, []
        rows = q("SELECT * FROM ackman_13f WHERE filing_type LIKE '13F%' AND period = ? AND ticker = ?", (per, t))
        fd = q("SELECT MAX(filed_at) f FROM ackman_13f WHERE filing_type LIKE '13F%' AND period = ?", (per,))
        return per, fd[0]["f"] if fd else None, rows
    p = q("SELECT MAX(period) p FROM superinvestor_13f WHERE investor = ?", (inv["key"],))
    per = p[0]["p"] if p else None
    if not per:
        return None, None, []
    rows = q("SELECT * FROM superinvestor_13f WHERE investor = ? AND period = ? AND ticker = ?", (inv["key"], per, t))
    fd = q("SELECT MAX(filed_at) f FROM superinvestor_13f WHERE investor = ? AND period = ?", (inv["key"], per))
    return per, fd[0]["f"] if fd else None, rows


def _cards_for(inv: dict, cards: list[dict]) -> list[dict]:
    out = []
    for c in cards:
        hay = " ".join(str(c.get(k) or "") for k in ("claim", "source_name", "raw_excerpt")).lower()
        if any(a.lower() in hay for a in inv.get("aliases") or []):
            out.append(c)
    return out


def consensus(ticker: str) -> dict:
    """유명 투자자들이 이 종목에 어떤 포지션인가 + -100~+100 컨센서스."""
    t = str(ticker or "").strip().upper()
    if not t or len(t) > 12:
        raise ValueError("티커를 확인해 주세요")
    try:
        from app.modules.evidence import store as E
        cards = E.cards_by_ticker(t, limit=200)
    except Exception:   # noqa: BLE001 — 근거 카드가 없어도 13F 로는 셈
        cards = []
    items, scores = [], []
    for inv in investors():
        per, filed, rows = _latest_rows(inv, t)
        mine = _cards_for(inv, cards)
        sc = position_score(rows, mine)
        main = next((r for r in rows if not (r.get("put_call") or "")), rows[0] if rows else None)
        opts = [{"put_call": r.get("put_call"), "change": r.get("change"), "change_ko": CHANGE_KO.get(r.get("change"), r.get("change")),
                 "weight": r.get("weight"), "value_usd": r.get("value_usd"), "shares": r.get("shares")} for r in rows if r.get("put_call")]
        items.append({
            "key": inv["key"], "name": inv["name"], "firm": inv["firm"], "period": per, "filed_at": filed, "holds": bool(rows),
            "weight": main.get("weight") if main and not main.get("put_call") else None,
            "value_usd": main.get("value_usd") if main else None, "shares": main.get("shares") if main else None,
            "change": main.get("change") if main and not main.get("put_call") else None,
            "change_ko": CHANGE_KO.get(main.get("change"), main.get("change")) if main and not main.get("put_call") else ("—" if not rows else "옵션만"),
            "change_pct": main.get("change_pct") if main else None,
            "options": opts, "source_url": (rows[0].get("source_url") if rows else None),
            "cards": [{"id": c["id"], "stance": c.get("stance"), "claim": c.get("claim"), "source_name": c.get("source_name"),
                       "published_at": c.get("published_at"), "url": c.get("source_url_or_path")} for c in mine[:5]],
            **sc,
        })
        if sc["score"] is not None:
            scores.append(sc["score"])
    cons = _clamp(sum(scores) / len(scores)) if scores else None
    have = [i["key"] for i in items if i["period"]]
    return {"ticker": t, "consensus": cons, "label": label(cons), "n_signals": len(scores), "investors": items,
            "collected": have, "last_run": A.meta_get("last_superinvestors"),
            "note": "13F 는 분기 끝 45일 뒤에 나오는 늦은 자료이고 롱 보유만 보입니다(공매도는 안 나옴). 숏 쪽 신호는 전량 매도·풋옵션·공개 숏 발언(근거 카드)으로만 잡습니다. 매매 결정이 아니라 참고 자료입니다."}


def status() -> dict:
    out = []
    for inv in investors():
        if inv["key"] == "ackman":
            r = q("SELECT MAX(period) p, COUNT(*) n FROM ackman_13f WHERE filing_type LIKE '13F%'")
        else:
            r = q("SELECT MAX(period) p, COUNT(*) n FROM superinvestor_13f WHERE investor = ?", (inv["key"],))
        out.append({"key": inv["key"], "name": inv["name"], "firm": inv["firm"], "cik": inv["cik"],
                    "latest_period": r[0]["p"] if r else None, "rows": r[0]["n"] if r else 0})
    return {"investors": out, "last_run": A.meta_get("last_superinvestors")}
