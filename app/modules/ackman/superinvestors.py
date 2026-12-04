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
  · v67: 6명 → 37명(가치·성장·매크로·행동주의·멀티 전략). SEC 이름 대조로 잘못된 CIK 를 막고, 공시를 멈춘 곳은 stale 로 점수에서 뺀다.
"""
from __future__ import annotations

import json
import os
import re
from datetime import date
from typing import Any, Callable, Optional

from app.modules.ackman import sec
from app.modules.ackman import store as A

SRC = "superinvestor.sec"
EVERY_H = 24
FIRST = 2          # 처음엔 최근 2분기 (직전 분기와 맞대려면 둘)
PER_RUN = 2        # 그 뒤엔 새 13F 만, 투자자마다 최대 2건

# CIK = SEC 가 기관마다 붙인 고유 번호. aliases = 근거 카드·기사에서 그 사람을 알아볼 이름들.
#   style = 투자 스타일(value 가치 · growth 성장 · macro 매크로 · activist 행동주의 · multi 멀티 전략) — 화면 표시용.
#   v67(2026-12-04): 6명 → 37명. CIK 는 SEC submissions JSON 의 회사 이름과 맞춰 확인함 (아인혼은 지금 DME Capital Management 이름으로 13F 를 냄).
#   공시를 멈춘 곳(아쿠아마린 2022 · 사이언 2025)은 남겨 두되 마지막 분기가 오래되면 '오래된 13F' 로 표시하고 컨센서스 평균에서 13F 몫은 뺀다.
def _inv(key: str, name: str, firm: str, cik: str, style: str, aliases: list[str]) -> dict:
    return {"key": key, "name": name, "firm": firm, "cik": cik, "style": style, "aliases": aliases}


INVESTORS: list[dict] = [
    # ── 가치
    _inv("buffett", "워런 버핏", "Berkshire Hathaway", "0001067983", "value", ["buffett", "버핏", "berkshire", "버크셔"]),
    _inv("klarman", "세스 클라만", "Baupost Group", "0001061768", "value", ["klarman", "클라만", "baupost", "바우포스트"]),
    _inv("li_lu", "리 루", "Himalaya Capital", "0001709323", "value", ["li lu", "리루", "리 루", "himalaya capital", "히말라야"]),
    _inv("pabrai", "모니시 파브라이", "Dalal Street", "0001549575", "value", ["pabrai", "파브라이", "dalal street"]),
    _inv("spier", "가이 스파이어", "Aquamarine Capital", "0001404599", "value", ["guy spier", "스파이어", "aquamarine", "아쿠아마린"]),
    _inv("terry_smith", "테리 스미스", "Fundsmith", "0001569205", "value", ["terry smith", "테리 스미스", "fundsmith", "펀드스미스"]),
    _inv("dodge_cox", "도지 앤 콕스", "Dodge & Cox", "0000200217", "value", ["dodge & cox", "dodge and cox", "도지 앤 콕스", "도지앤콕스"]),
    _inv("marks", "하워드 마크스", "Oaktree Capital", "0000949509", "value", ["howard marks", "하워드 마크스", "oaktree", "오크트리"]),
    _inv("miller", "빌 밀러", "Miller Value Partners", "0001135778", "value", ["bill miller", "빌 밀러", "miller value"]),
    _inv("gayner", "토머스 게이너", "Markel Group", "0001096343", "value", ["gayner", "게이너", "markel", "마켈"]),
    _inv("russo", "토머스 루소", "Gardner Russo & Quinn", "0000860643", "value", ["tom russo", "thomas russo", "토머스 루소", "gardner russo"]),
    _inv("akre", "척 애크리", "Akre Capital", "0001112520", "value", ["akre", "애크리"]),
    _inv("hawkins", "메이슨 호킨스", "Southeastern Asset Management", "0000807985", "value", ["mason hawkins", "메이슨 호킨스", "southeastern asset"]),
    _inv("weitz", "월리 와이츠", "Weitz Investment", "0000883965", "value", ["wally weitz", "와이츠", "weitz investment"]),
    _inv("first_eagle", "퍼스트 이글", "First Eagle Investment", "0001325447", "value", ["first eagle", "퍼스트 이글"]),
    # ── 성장
    _inv("wood", "캐시 우드", "ARK Invest", "0001697748", "growth", ["cathie wood", "캐시 우드", "ark invest", "ark investment", "아크인베스트"]),
    _inv("baron", "론 배런", "Baron Capital", "0001017918", "growth", ["ron baron", "론 배런", "baron capital", "배런 캐피털", "bamco"]),
    _inv("mandel", "스티븐 맨델", "Lone Pine Capital", "0001061165", "growth", ["mandel", "맨델", "lone pine", "론 파인"]),
    _inv("coleman", "체이스 콜먼", "Tiger Global", "0001167483", "growth", ["chase coleman", "체이스 콜먼", "tiger global", "타이거 글로벌"]),
    _inv("laffont", "필리프 라퐁", "Coatue Management", "0001135730", "growth", ["laffont", "라퐁", "coatue", "코튜"]),
    _inv("halvorsen", "안드레아스 할보르센", "Viking Global", "0001103804", "growth", ["halvorsen", "할보르센", "viking global", "바이킹 글로벌"]),
    # ── 매크로
    _inv("druckenmiller", "스탠리 드러켄밀러", "Duquesne Family Office", "0001536411", "macro", ["druckenmiller", "드러켄밀러", "duquesne"]),
    _inv("tepper", "데이비드 테퍼", "Appaloosa", "0001656456", "macro", ["tepper", "테퍼", "appaloosa", "아팔루사"]),
    _inv("dalio", "레이 달리오", "Bridgewater Associates", "0001350694", "macro", ["dalio", "달리오", "bridgewater", "브리지워터"]),
    _inv("soros", "소로스 펀드", "Soros Fund Management", "0001029160", "macro", ["soros", "소로스"]),
    _inv("ptj", "폴 튜더 존스", "Tudor Investment", "0000923093", "macro", ["tudor jones", "튜더 존스", "tudor investment"]),
    _inv("burry", "마이클 버리", "Scion Asset Management", "0001649339", "macro", ["burry", "버리", "scion", "사이언"]),
    # ── 행동주의
    _inv("ackman", "빌 애크먼", "Pershing Square", sec.CIK, "activist", ["ackman", "애크먼", "에크먼", "pershing", "퍼싱"]),
    _inv("hohn", "크리스 혼", "TCI Fund Management", "0001647251", "activist", ["chris hohn", "크리스 혼", "tci fund", "the children's investment"]),
    _inv("einhorn", "데이비드 아인혼", "Greenlight Capital (DME Capital)", "0001489933", "activist",
         ["einhorn", "아인혼", "greenlight capital", "그린라이트", "dme capital"]),
    _inv("loeb", "댄 롭", "Third Point", "0001040273", "activist", ["dan loeb", "daniel loeb", "댄 롭", "대니얼 롭", "third point", "서드포인트", "서드 포인트"]),
    _inv("singer", "폴 싱어", "Elliott Investment Management", "0001791786", "activist", ["paul singer", "폴 싱어", "elliott", "엘리엇"]),
    _inv("icahn", "칼 아이칸", "Icahn Enterprises", "0000921669", "activist", ["icahn", "아이칸"]),
    _inv("valueact", "밸류액트", "ValueAct Capital", "0001418814", "activist", ["valueact", "밸류액트"]),
    _inv("starboard", "제프 스미스", "Starboard Value", "0001517137", "activist", ["starboard", "스타보드", "jeff smith", "제프 스미스"]),
    _inv("peltz", "넬슨 펠츠", "Trian Fund Management", "0001345471", "activist", ["peltz", "펠츠", "trian", "트라이언"]),
    # ── 멀티 전략
    _inv("griffin", "케네스 그리핀", "Citadel Advisors", "0001423053", "multi", ["ken griffin", "kenneth griffin", "그리핀", "citadel", "시타델"]),
    _inv("cohen", "스티브 코헨", "Point72", "0001603466", "multi", ["steve cohen", "steven cohen", "스티브 코헨", "point72", "포인트72"]),
]
STYLE_KO = {"value": "가치", "growth": "성장", "macro": "매크로", "activist": "행동주의", "multi": "멀티 전략"}
STALE_DAYS = 270   # 마지막 13F 분기가 이보다 오래되면(공시를 멈춤) '오래된 13F' — 컨센서스 평균에서 13F 몫을 뺌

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


def submissions(cik: str, get: Fetch) -> dict:
    return json.loads(get(f"https://data.sec.gov/submissions/CIK{cik.zfill(10)}.json"))


_GENERIC = {"llc", "lp", "l", "p", "inc", "ltd", "co", "the", "group", "management", "capital", "investment", "investments",
            "fund", "funds", "associates", "advisors", "partners", "holdings", "global", "asset", "et", "al", "ny", "tn", "ma", "and"}


def _words(s: str) -> set:
    return {w for w in re.findall(r"[a-z0-9]+", (s or "").lower()) if w not in _GENERIC and len(w) > 1}


def name_matches(inv: dict, sec_name: str) -> bool:
    """SEC 에 등록된 회사 이름이 우리가 아는 회사·사람 이름과 한 낱말이라도 겹치나 — CIK 를 잘못 적었을 때 엉뚱한 회사를 받지 않으려고.
    이름이 없으면(테스트·옛 응답) 통과."""
    if not sec_name:
        return True
    mine = _words(inv.get("firm") or "") | {w for a in inv.get("aliases") or [] for w in _words(a)}
    return bool(mine & _words(sec_name))


def recent_13f(cik: str, get: Fetch, subs: Optional[dict] = None) -> list[dict]:
    d = subs if subs is not None else submissions(cik, get)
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
    now, src = A.now(), folder(inv["cik"], f["accession"])
    prev = _prev(inv["key"], f.get("period") or f.get("filed") or "")
    c = A.conn()      # v67: 시타델·포인트72 처럼 수만 줄인 13F 도 연결 하나·트랜잭션 하나로
    try:
        with c:
            for r in sec.classify(rows, prev):
                t = r.get("ticker") or sec.ticker_for(r["cusip"], r.get("issuer") or "", names)
                cur = c.execute("INSERT OR IGNORE INTO superinvestor_13f (investor, cik, accession, filed_at, period, issuer, title_of_class, cusip,"
                                " ticker, shares, value_usd, weight, put_call, change, shares_prev, change_pct, source_url, collected_at)"
                                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                                (inv["key"], inv["cik"], f["accession"], f.get("filed"), f.get("period"), r.get("issuer"), r.get("title_of_class"),
                                 r["cusip"], t, r.get("shares"), r.get("value_usd"), r.get("weight"), r.get("put_call") or "", r.get("change"),
                                 r.get("shares_prev"), r.get("change_pct"), src, now))
                made += int(bool(cur.rowcount))
    finally:
        c.close()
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
            subs = submissions(inv["cik"], get)
            if not name_matches(inv, str(subs.get("name") or "")):
                raise ValueError(f"CIK {inv['cik']} 의 SEC 이름 '{subs.get('name')}' 이 {inv['firm']} 와 다름 — config/superinvestors.json 의 CIK 를 확인")
            fl = recent_13f(inv["cik"], get, subs)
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


def _alias_hit(alias: str, hay: str) -> bool:
    """영문 별칭은 낱말 경계로 ('ark' 가 'market' 에 걸리지 않게), 한글 별칭은 그대로 (조사가 붙으므로)."""
    a = alias.lower().strip()
    if not a:
        return False
    if re.fullmatch(r"[a-z0-9 &.'\-]+", a):
        return re.search(r"(?<![a-z0-9])" + re.escape(a) + r"(?![a-z0-9])", hay) is not None
    return a in hay


def _cards_for(inv: dict, cards: list[dict]) -> list[dict]:
    out = []
    for c in cards:
        hay = " ".join(str(c.get(k) or "") for k in ("claim", "source_name", "raw_excerpt")).lower()
        if any(_alias_hit(a, hay) for a in inv.get("aliases") or []):
            out.append(c)
    return out


def is_stale(period: Optional[str], today: Optional[date] = None) -> bool:
    """마지막 13F 분기가 STALE_DAYS 보다 오래됐나 (공시를 멈춘 투자자)."""
    if not period:
        return False
    try:
        p = date.fromisoformat(str(period)[:10])
    except ValueError:
        return False
    return ((today or date.today()) - p).days > STALE_DAYS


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
        stale = is_stale(per)
        sc = position_score([] if stale else rows, mine)      # 오래된 13F 는 보여 주기만, 점수엔 발언만
        if stale and rows:
            sc["reasons"] = sc["reasons"] + [f"13F 가 오래됨({per}) — 점수에서 뺌"]
        main = next((r for r in rows if not (r.get("put_call") or "")), rows[0] if rows else None)
        opts = [{"put_call": r.get("put_call"), "change": r.get("change"), "change_ko": CHANGE_KO.get(r.get("change"), r.get("change")),
                 "weight": r.get("weight"), "value_usd": r.get("value_usd"), "shares": r.get("shares")} for r in rows if r.get("put_call")]
        items.append({
            "key": inv["key"], "name": inv["name"], "firm": inv["firm"], "period": per, "filed_at": filed, "holds": bool(rows),
            "style": inv.get("style"), "style_ko": STYLE_KO.get(inv.get("style") or "", ""), "stale": stale,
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
        per = r[0]["p"] if r else None
        out.append({"key": inv["key"], "name": inv["name"], "firm": inv["firm"], "cik": inv["cik"], "style": inv.get("style"),
                    "latest_period": per, "rows": r[0]["n"] if r else 0, "stale": is_stale(per)})
    return {"investors": out, "count": len(out), "last_run": A.meta_get("last_superinvestors")}
