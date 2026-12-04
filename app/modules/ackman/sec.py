"""Track A-1 — SEC EDGAR 공식 API 로 Pershing Square 공시 받기 (v65).

  · 목록  : https://data.sec.gov/submissions/CIK0001336528.json (filings.recent)
  · 13F-HR: 공시 폴더 index.json → 정보 표(informationTable) XML → 종목·CUSIP·평가액·주식 수·풋/콜
            직전 분기와 CUSIP 로 맞대어 new(신규)·increase(증액)·decrease(감액)·same·exit(전량 매도) 를 매긴다.
            평가액 단위: 2023-01-03 이전 공시는 천 달러, 그 뒤는 달러 (SEC 규칙 변경).
  · 13D   : 'SC 13D(/A)' · 'SCHEDULE 13D(/A)' — 공시 헤더(-index-headers.html)의 SUBJECT COMPANY 이름, 본문에서 비율(%)·CUSIP 을 최선으로.
SEC 규칙: 요청마다 User-Agent 에 '이름 + 연락 이메일' (.env SEC_USER_AGENT, 없으면 기본값 — 막히면 health_log 에 넣으라고 남김),
          초당 10번 이하 (여기선 요청 사이 0.15초). 네트워크는 fetch() 하나로 모아 테스트가 가짜로 바꾼다.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
import xml.etree.ElementTree as ET
from typing import Any, Callable, Optional

from app.modules.ackman import store as A

CIK = "0001336528"
CIK_INT = "1336528"
SUBMISSIONS = f"https://data.sec.gov/submissions/CIK{CIK}.json"
ARCHIVE = f"https://www.sec.gov/Archives/edgar/data/{CIK_INT}"
TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
SRC = "ackman.sec"
F13 = ("13F-HR", "13F-HR/A")
F13D = ("SC 13D", "SC 13D/A", "SCHEDULE 13D", "SCHEDULE 13D/A")
FIRST_13F = 8          # 처음엔 최근 8분기(2년)
FIRST_13D = 10
THOUSANDS_UNTIL = "2023-01-03"

# 퍼싱이 오래 들고 있던 종목 — 13F 에는 티커가 없어 CUSIP 로 먼저 맞추고, 없으면 회사 이름으로 SEC 티커 목록과 맞춘다.
CUSIP_TICKERS = {
    "02079K107": "GOOG", "02079K305": "GOOGL", "43300A203": "HLT", "169656105": "CMG", "76131D103": "QSR",
    "44267T102": "HHH", "13646K108": "CP", "90353T100": "UBER", "11271J107": "BN", "654106103": "NKE",
    "023135106": "AMZN", "548661107": "LOW", "594918104": "MSFT", "30303M102": "META", "64110L106": "NFLX",
    "313586109": "FNMA", "313400301": "FMCC", "42806J700": "HTZ",
}

Fetch = Callable[[str], bytes]


def user_agent() -> str:
    ua = (os.environ.get("SEC_USER_AGENT") or "").strip()
    return ua or "orchestra personal-research (set SEC_USER_AGENT in .env: name email)"


MIN_GAP = 0.15                 # 요청 사이 최소 간격(초) — 초당 약 6.7번 (SEC 한도 10번)
_GATE = threading.Lock()
_last = [0.0]


def _pace(gap: float = MIN_GAP) -> None:
    """v67: 여러 갈래(퍼싱 sec.py · 유명 투자자 37곳)가 동시에 불러도 프로세스 전체에서 초당 10번을 넘지 않게 한 줄로 세움."""
    with _GATE:
        wait = _last[0] + gap - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        _last[0] = time.monotonic()


def fetch(url: str) -> bytes:
    """주소 하나 (SEC 규칙대로 User-Agent · 천천히). 429·503(너무 잦음·잠시 막힘)은 2·4초 쉬고 두 번까지 다시. 테스트는 이 함수를 바꾼다."""
    import httpx
    for attempt in range(3):
        _pace()
        r = httpx.get(url, headers={"User-Agent": user_agent(), "Accept-Encoding": "gzip, deflate"}, timeout=60, follow_redirects=True)
        if r.status_code in (429, 503) and attempt < 2:
            time.sleep(2 * (attempt + 1))
            continue
        break
    if r.status_code == 403:
        raise RuntimeError("SEC 403 — User-Agent 가 막힘. .env 에 SEC_USER_AGENT='이름 이메일' 을 넣어 주세요")
    if r.status_code >= 400:
        raise RuntimeError(f"SEC {r.status_code}: {url}")
    return r.content


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def recent_filings(get: Fetch = None) -> list[dict]:
    get = get or fetch
    d = json.loads(get(SUBMISSIONS))
    r = (d.get("filings") or {}).get("recent") or {}
    out = []
    for i, form in enumerate(r.get("form") or []):
        out.append({"form": form, "accession": r["accessionNumber"][i], "filed": (r.get("filingDate") or [None] * (i + 1))[i],
                    "period": (r.get("reportDate") or [None] * (i + 1))[i] or None,
                    "primary": (r.get("primaryDocument") or [None] * (i + 1))[i]})
    return out


def folder(acc: str) -> str:
    return f"{ARCHIVE}/{acc.replace('-', '')}"


def info_table_url(acc: str, get: Fetch) -> Optional[str]:
    idx = json.loads(get(folder(acc) + "/index.json"))
    items = [it.get("name") or "" for it in ((idx.get("directory") or {}).get("item") or [])]
    xmls = [n for n in items if n.lower().endswith(".xml") and n.lower() != "primary_doc.xml"]
    prefer = [n for n in xmls if "info" in n.lower() or "table" in n.lower()]
    for n in prefer + [n for n in xmls if n not in prefer]:
        return f"{folder(acc)}/{n}"
    return None


def parse_info_table(raw: bytes, thousands: bool = False) -> list[dict]:
    """13F 정보 표 XML → [{issuer, title_of_class, cusip, value_usd, shares, put_call}] (같은 CUSIP·풋콜은 합침)."""
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as e:
        raise ValueError(f"13F 정보 표를 읽지 못함 ({e})") from None
    rows: dict[tuple, dict] = {}
    for it in root.iter():
        if _local(it.tag) != "infoTable":
            continue
        f: dict[str, str] = {}
        for c in it.iter():
            f[_local(c.tag)] = (c.text or "").strip()
        cusip = f.get("cusip", "").upper()
        if not cusip:
            continue
        pc = (f.get("putCall") or "").strip().title()
        try:
            val = float(f.get("value") or 0) * (1000 if thousands else 1)
        except ValueError:
            val = 0.0
        try:
            sh = float(f.get("sshPrnamt") or 0)
        except ValueError:
            sh = 0.0
        k = (cusip, pc)
        r = rows.setdefault(k, {"issuer": f.get("nameOfIssuer"), "title_of_class": f.get("titleOfClass"), "cusip": cusip,
                                "value_usd": 0.0, "shares": 0.0, "put_call": pc})
        r["value_usd"] += val
        r["shares"] += sh
    if not rows and _local(root.tag) != "informationTable":
        raise ValueError("13F 정보 표 모양이 아님")
    return list(rows.values())


_SUFFIX = re.compile(r"\b(INC|INCORPORATED|CORP|CORPORATION|CO|COMPANY|LTD|LIMITED|PLC|HOLDINGS?|GROUP|CL\s*[A-C]|CLASS\s*[A-C]|COM|NEW|THE|SA|NV|LP|L\s*P|DEL|N\s*V)\b\.?")


def norm_name(s: str) -> str:
    s = re.sub(r"[^A-Z0-9 ]", " ", (s or "").upper().replace("&", " AND "))
    s = _SUFFIX.sub(" ", s)
    return re.sub(r"\s+", " ", s).strip()


def name_map(get: Fetch) -> dict[str, str]:
    """SEC company_tickers.json → {정리한 회사 이름: 티커}. 하루 한 번 받아 ackman_meta 에 둔다."""
    have = A.meta_get("sec_names")
    if isinstance(have, dict) and have.get("day") == A.now()[:10] and have.get("map"):
        return have["map"]
    try:
        d = json.loads(get(TICKERS_URL))
        m: dict[str, str] = {}
        for v in d.values():
            n = norm_name(v.get("title") or "")
            if n and n not in m:
                m[n] = v.get("ticker")
        A.meta_set("sec_names", {"day": A.now()[:10], "map": m})
        return m
    except Exception:   # noqa: BLE001 — 이름 목록이 없어도 CUSIP 표로는 맞춤
        return have.get("map", {}) if isinstance(have, dict) else {}


def ticker_for(cusip: str, issuer: str, names: dict[str, str]) -> Optional[str]:
    if cusip in CUSIP_TICKERS:
        return CUSIP_TICKERS[cusip]
    return names.get(norm_name(issuer)) or None


def classify(cur: list[dict], prev: Optional[list[dict]]) -> list[dict]:
    """이번 분기 vs 직전 분기 → 변화 + 직전 분기에만 있던 것은 exit 줄로 더함."""
    total = sum(r["value_usd"] for r in cur) or 0.0
    pmap = {(r["cusip"], r.get("put_call") or ""): r for r in (prev or [])}
    out = []
    for r in cur:
        p = pmap.get((r["cusip"], r.get("put_call") or ""))
        r = dict(r, weight=round(r["value_usd"] / total, 6) if total else None)
        if prev is None:
            r.update(change=None, shares_prev=None, change_pct=None)
        elif not p or not p.get("shares"):
            r.update(change="new", shares_prev=0.0, change_pct=None)
        else:
            ps = float(p["shares"] or 0)
            diff = (r["shares"] - ps) / ps if ps else None
            ch = "same" if diff is not None and abs(diff) < 0.005 else ("increase" if (diff or 0) > 0 else "decrease")
            r.update(change=ch, shares_prev=ps, change_pct=round(diff * 100, 2) if diff is not None else None)
        out.append(r)
    if prev is not None:
        now_keys = {(r["cusip"], r.get("put_call") or "") for r in cur}
        for k, p in pmap.items():
            if k not in now_keys and float(p.get("shares") or 0) > 0:
                out.append({"issuer": p.get("issuer"), "title_of_class": p.get("title_of_class"), "cusip": p["cusip"],
                            "value_usd": 0.0, "shares": 0.0, "put_call": p.get("put_call") or "", "weight": 0.0,
                            "change": "exit", "shares_prev": float(p["shares"]), "change_pct": -100.0, "ticker": p.get("ticker")})
    return out


def _prev_rows(period: str) -> Optional[list[dict]]:
    r = A.q("SELECT MAX(period) p FROM ackman_13f WHERE filing_type LIKE '13F%' AND period < ? AND change IS NOT 'exit'", (period,))
    p = r[0]["p"] if r else None
    if not p:
        return None
    return A.q("SELECT issuer, title_of_class, cusip, value_usd, shares, put_call, ticker FROM ackman_13f"
               " WHERE filing_type LIKE '13F%' AND period = ? AND COALESCE(change, '') != 'exit'", (p,))


def save_13f(f: dict, rows: list[dict], names: dict[str, str]) -> int:
    made = 0
    for r in rows:
        t = r.get("ticker") or ticker_for(r["cusip"], r.get("issuer") or "", names)
        n = A.x("INSERT OR IGNORE INTO ackman_13f (filing_type, accession, filed_at, period, issuer, title_of_class, cusip, ticker, shares,"
                " value_usd, weight, put_call, change, shares_prev, change_pct, source_url, collected_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (f["form"], f["accession"], f.get("filed"), f.get("period"), r.get("issuer"), r.get("title_of_class"), r["cusip"], t,
                 r.get("shares"), r.get("value_usd"), r.get("weight"), r.get("put_call") or "", r.get("change"), r.get("shares_prev"),
                 r.get("change_pct"), folder(f["accession"]), A.now()))
        made += int(bool(n))
    return made


def ingest_13f(f: dict, get: Fetch, names: dict[str, str]) -> int:
    url = info_table_url(f["accession"], get)
    if not url:
        raise ValueError(f"{f['accession']}: 정보 표 XML 이 없음")
    rows = parse_info_table(get(url), thousands=(f.get("filed") or "9999") < THOUSANDS_UNTIL)
    for r in rows:
        r["ticker"] = ticker_for(r["cusip"], r.get("issuer") or "", names)
    return save_13f(f, classify(rows, _prev_rows(f.get("period") or f.get("filed") or "")), names)


def _first(pattern: str, text: str, flags=re.I | re.S) -> Optional[str]:
    m = re.search(pattern, text, flags)
    return m.group(1).strip() if m else None


def parse_13d(header: str, body: str) -> dict:
    """헤더(SUBJECT COMPANY) + 본문(XML 이든 HTML 이든) → {issuer, cusip, percent}. 못 찾은 칸은 None."""
    issuer = _first(r"SUBJECT COMPANY:.*?COMPANY CONFORMED NAME:\s*([^\n<]+)", header) or \
        _first(r"<issuerName>\s*([^<]+)</issuerName>", body)
    cusip = _first(r"<(?:issuerCusip|issuerCUSIP|cusipNumber|cusip)>\s*([0-9A-Z]{6,9})\s*<", body) or \
        _first(r"CUSIP\s*(?:No\.?|Number)?\s*[:#]?\s*([0-9A-Z]{6}[0-9A-Z]{2,3})", re.sub(r"<[^>]+>", " ", body))
    pct = _first(r"<percentOfClass>\s*([\d.]+)\s*</percentOfClass>", body) or \
        _first(r"PERCENT OF CLASS.{0,300}?(\d{1,3}(?:\.\d+)?)\s*%", re.sub(r"<[^>]+>", " ", body))
    try:
        p = float(pct) if pct else None
    except ValueError:
        p = None
    return {"issuer": issuer, "cusip": (cusip or "").upper() or None, "percent": p}


def ingest_13d(f: dict, get: Fetch, names: dict[str, str]) -> int:
    acc = f["accession"]
    try:
        header = get(f"{folder(acc)}/{acc}-index-headers.html").decode("utf-8", "replace")
    except Exception:   # noqa: BLE001
        header = ""
    body = ""
    if f.get("primary"):
        try:
            body = get(f"{folder(acc)}/{f['primary'].split('/')[-1]}").decode("utf-8", "replace")
        except Exception:   # noqa: BLE001
            body = ""
    d = parse_13d(header, body)
    cusip = d["cusip"] or f"13D:{acc}"
    t = ticker_for(cusip, d["issuer"] or "", names)
    n = A.x("INSERT OR IGNORE INTO ackman_13f (filing_type, accession, filed_at, period, issuer, cusip, ticker, put_call, change,"
            " percent_of_class, source_url, collected_at) VALUES (?, ?, ?, ?, ?, ?, ?, '', ?, ?, ?, ?)",
            (f["form"], acc, f.get("filed"), f.get("filed"), d["issuer"], cusip, t, "13d_amend" if f["form"].endswith("/A") else "13d",
             d["percent"], folder(acc), A.now()))
    return int(bool(n))


def run(get: Fetch = None, run_id: Optional[str] = None) -> dict:
    """새 13F·13D 만 받아 넣는다. 공시 하나가 망가져도 다음 공시는 계속 (실패는 health_log)."""
    from app.modules.evidence import store as E
    get = get or fetch
    out: dict[str, Any] = {"13f": 0, "13d": 0, "rows": 0, "errors": []}
    try:
        filings = recent_filings(get)
    except Exception as e:   # noqa: BLE001
        E.log_health(SRC, "error", f"공시 목록을 받지 못함: {type(e).__name__}: {str(e)[:300]}", run_id=run_id)
        out["errors"].append(str(e)[:300])
        return out
    names = name_map(get)
    first = not A.periods()
    f13 = [f for f in filings if f["form"] == "13F-HR"][: FIRST_13F if first else 4]   # 정정 공시(/A)는 같은 분기가 겹쳐 넣지 않음
    f13d = [f for f in filings if f["form"] in F13D][: FIRST_13D]
    for f in sorted(f13, key=lambda z: (z.get("period") or "", z.get("filed") or "")):   # 옛 분기부터 → 직전 분기와 비교가 됨
        if A.have_accession(f["accession"]):
            continue
        try:
            n = ingest_13f(f, get, names)
            out["13f"] += 1
            out["rows"] += n
            E.log_health(SRC, "info", f"13F {f.get('period')} ({f['accession']}) {n}줄", run_id=run_id)
        except Exception as e:   # noqa: BLE001
            out["errors"].append(f"{f['accession']}: {str(e)[:200]}")
            E.log_health(SRC, "error", f"13F {f['accession']}: {type(e).__name__}: {str(e)[:300]}", run_id=run_id)
    for f in f13d:
        if A.have_accession(f["accession"]):
            continue
        try:
            out["13d"] += ingest_13d(f, get, names)
        except Exception as e:   # noqa: BLE001
            out["errors"].append(f"{f['accession']}: {str(e)[:200]}")
            E.log_health(SRC, "error", f"13D {f['accession']}: {type(e).__name__}: {str(e)[:300]}", run_id=run_id)
    if not os.environ.get("SEC_USER_AGENT"):
        E.log_health(SRC, "warn", "SEC_USER_AGENT 가 .env 에 없어 기본값으로 요청함 — SEC 가 막으면 '이름 이메일' 을 넣어 주세요", run_id=run_id)
    A.meta_set("last_sec", A.now())
    return out
