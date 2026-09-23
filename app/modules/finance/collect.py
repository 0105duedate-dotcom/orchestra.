"""금융 모듈 수집: 공개 데이터 세 곳에서 받아 저장한다 (모두 무료, 표준 라이브러리만 사용).

- FRED(미국 세인트루이스 연준): 거시 지표 월별 값. 키 없이 받는 CSV 주소를 쓴다.
- Stooq: 섹터 ETF·SPY 월말 가격 (섹터 상대강도용). 키 필요 없음.
- SEC EDGAR companyfacts: 미국 상장사가 공시한 재무 숫자 전부. .env 의 SEC_USER_AGENT(이름과 연락처 이메일)가 필요하다
  — SEC 규칙상 누가 받는지 밝혀야 하고, 없으면 차단된다.

토스증권 오픈API는 규격을 받으면 가격 출처로 바꿔 끼울 수 있게 price 받는 곳을 한 함수(fetch_prices)로 모아 두었다.
"""
import csv
import io
import json
import os
import urllib.error
import urllib.request
from datetime import date, datetime
from typing import Optional

from app.core.db import ROOT_DIR, get_conn

CONFIG = ROOT_DIR / "config" / "finance.json"
UA_DEFAULT = "Mozilla/5.0 (orchestra personal research)"


class FinanceError(ValueError):
    """금융 모듈 오류. API는 400, MCP는 도구 오류로 돌려준다."""


def config() -> dict:
    try:
        return json.loads(CONFIG.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise FinanceError(f"config/finance.json 을 읽지 못했습니다: {e}") from None


def _base(env: str, default: str) -> str:
    return (os.environ.get(env) or default).rstrip("/")


def _get(url: str, ua: Optional[str] = None, timeout: int = 40) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": ua or UA_DEFAULT, "Accept-Encoding": "identity"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as res:
            return res.read()
    except urllib.error.HTTPError as e:
        raise FinanceError(f"{url.split('?')[0]} 응답 {e.code}") from None
    except urllib.error.URLError as e:
        raise FinanceError(f"{url.split('?')[0]} 에 연결하지 못함: {e.reason}") from None


def _month(d: str) -> str:
    return d[:7] + "-01"


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _save_series(series_id: str, name: str, kind: str, unit: Optional[str], source: str,
                 rows: list[tuple[str, float]]) -> int:
    conn = get_conn()
    try:
        with conn:
            conn.execute(
                "INSERT INTO fin_series (series_id, name, kind, unit, source, updated_at) VALUES (?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(series_id) DO UPDATE SET name = excluded.name, unit = excluded.unit, "
                "source = excluded.source, updated_at = excluded.updated_at",
                (series_id, name, kind, unit, source, _now()))
            conn.executemany(
                "INSERT INTO fin_obs (series_id, date, value) VALUES (?, ?, ?) "
                "ON CONFLICT(series_id, date) DO UPDATE SET value = excluded.value",
                [(series_id, d, v) for d, v in rows])
    finally:
        conn.close()
    return len(rows)


# ---------------------------------------------------------------- FRED

def fetch_fred(series_id: str) -> list[tuple[str, float]]:
    """FRED 월별 값. 일별 계열(T10Y2Y 등)은 달마다 평균을 낸다."""
    url = f"{_base('FIN_FRED_BASE', 'https://fred.stlouisfed.org')}/graph/fredgraph.csv?id={series_id}"
    text = _get(url).decode("utf-8-sig", errors="replace")
    rows = list(csv.reader(io.StringIO(text)))
    if len(rows) < 2 or len(rows[0]) < 2:
        raise FinanceError(f"FRED {series_id}: 읽을 수 없는 응답")
    by_month: dict[str, list[float]] = {}
    for r in rows[1:]:
        if len(r) < 2 or not r[0] or r[1] in ("", "."):
            continue
        try:
            by_month.setdefault(_month(r[0]), []).append(float(r[1]))
        except ValueError:
            continue
    return sorted((m, sum(v) / len(v)) for m, v in by_month.items())


# ---------------------------------------------------------------- 가격 (Stooq)

def fetch_prices(symbol: str) -> list[tuple[str, float]]:
    """월말 종가. 기호는 미국 ETF 이름(XLK, SPY). 출처를 바꾸려면 이 함수만 고치면 된다."""
    url = f"{_base('FIN_STOOQ_BASE', 'https://stooq.com')}/q/d/l/?s={symbol.lower()}.us&i=m"
    text = _get(url).decode("utf-8-sig", errors="replace")
    rows = list(csv.DictReader(io.StringIO(text)))
    out = []
    for r in rows:
        d, c = r.get("Date") or r.get("날짜"), r.get("Close") or r.get("종가")
        try:
            out.append((_month(d), float(c)))
        except (TypeError, ValueError):
            continue
    if not out:
        raise FinanceError(f"가격 {symbol}: 데이터가 없습니다 (응답: {text[:60]!r})")
    return out


# ---------------------------------------------------------------- SEC EDGAR

def _sec_ua() -> str:
    ua = (os.environ.get("SEC_USER_AGENT") or "").strip()
    if not ua or "@" not in ua:
        raise FinanceError("SEC 는 받는 사람의 연락처를 요구합니다. .env 에 SEC_USER_AGENT=이름 이메일주소 를 적어 주세요 "
                           "(예: SEC_USER_AGENT=orchestra hong@example.com).")
    return ua


def ticker_map() -> dict[str, dict]:
    url = f"{_base('FIN_SEC_WWW', 'https://www.sec.gov')}/files/company_tickers.json"
    data = json.loads(_get(url, ua=_sec_ua()))
    return {v["ticker"].upper(): {"cik": str(v["cik_str"]).zfill(10), "name": v["title"]} for v in data.values()}


def company_facts(cik: str) -> dict:
    url = f"{_base('FIN_SEC_BASE', 'https://data.sec.gov')}/api/xbrl/companyfacts/CIK{cik}.json"
    return json.loads(_get(url, ua=_sec_ua(), timeout=60))


# 우리 이름 → 회사마다 다르게 쓰는 US-GAAP 태그 후보 (앞에 있는 것 우선)
METRIC_TAGS = {
    "revenue": ["RevenueFromContractWithCustomerExcludingAssessedTax", "Revenues",
                "RevenueFromContractWithCustomerIncludingAssessedTax", "SalesRevenueNet"],
    "gross_profit": ["GrossProfit"],
    "op_income": ["OperatingIncomeLoss"],
    "net_income": ["NetIncomeLoss"],
    "rnd": ["ResearchAndDevelopmentExpense", "ResearchAndDevelopmentExpenseExcludingAcquiredInProcessCost"],
    "capex": ["PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets"],
    "ocf": ["NetCashProvidedByUsedInOperatingActivities"],
    "inventory": ["InventoryNet"],
}
INSTANT = {"inventory"}  # 특정 날짜의 잔액 (나머지는 기간 동안의 흐름)


def _days(a: str, b: str) -> int:
    return (date.fromisoformat(b) - date.fromisoformat(a)).days


def _neg(s: str) -> tuple:
    """문자열 내림차순 정렬용 (나중 날짜가 먼저)."""
    return tuple(-ord(ch) for ch in s)


def quarters_from_facts(facts: dict) -> dict[str, list[dict]]:
    """companyfacts 에서 분기 값을 복원한다.

    회사는 분기 보고서(10-Q)에 '3개월 값'과 '올해 누적값'을 섞어 싣고, 4분기는 연간 보고서(10-K)의 1년 값에만 들어 있다.
    그래서 같은 회계연도 시작일을 가진 값들을 끝나는 날 순서로 늘어놓고, 앞의 누적값을 빼서 분기 값을 만든다.
      예) 1년 합계 100, 9개월 누적 70  →  4분기 = 30   (derived=1 로 표시)
    """
    gaap = (facts.get("facts") or {}).get("us-gaap") or {}
    out = {}
    for metric, tags in METRIC_TAGS.items():
        # 회사가 중간에 태그를 바꾸는 일이 흔해서(예: 2022년부터 Revenues) 후보 태그를 모두 합친다.
        # 같은 기간이 여러 번 나오면 가장 나중에 낸 서류의 값(정정 반영)을 쓴다.
        entries = []
        for rank, tag in enumerate(tags):
            for v in ((gaap.get(tag) or {}).get("units") or {}).get("USD") or []:
                if v.get("form") in ("10-Q", "10-K", "10-Q/A", "10-K/A") and "end" in v:
                    entries.append({**v, "_rank": rank})
        if not entries:
            continue

        def better(new, old):  # 나중에 고쳐 낸 값 우선, 같은 서류면 목록 앞의 태그
            return (_neg(new.get("filed", "")), new["_rank"]) < (_neg(old.get("filed", "")), old["_rank"])

        def label(new, old):  # 회계연도·분기 이름은 처음 보고한 서류 기준 (다음 해 비교용 재수록은 fy 가 달라짐)
            return new.get("filed", "") < old["_first"]

        rows = {}
        if metric in INSTANT:
            spans = {}
            for v in entries:
                k = v["end"]
                if k not in spans:
                    spans[k] = {**v, "_first": v.get("filed", ""), "_fy": v.get("fy"), "_fp": v.get("fp")}
                    continue
                cur = spans[k]
                if label(v, cur):
                    cur.update(_first=v.get("filed", ""), _fy=v.get("fy"), _fp=v.get("fp"))
                if better(v, cur):
                    cur.update(val=v["val"], filed=v.get("filed", ""), _rank=v["_rank"])
            for e, v in spans.items():
                rows[e] = {"period_end": e, "value": v["val"], "fy": v["_fy"], "fp": v["_fp"], "derived": 0}
        else:
            spans = {}
            for v in entries:
                if "start" not in v:
                    continue
                k = (v["start"], v["end"])
                if k not in spans:
                    spans[k] = {**v, "_first": v.get("filed", ""), "_fy": v.get("fy"), "_fp": v.get("fp")}
                    continue
                cur = spans[k]
                if label(v, cur):
                    cur.update(_first=v.get("filed", ""), _fy=v.get("fy"), _fp=v.get("fp"))
                if better(v, cur):
                    cur.update(val=v["val"], filed=v.get("filed", ""), _rank=v["_rank"])
            # ① 직접 보고된 3개월 값
            for (s, e), v in spans.items():
                if 80 <= _days(s, e) <= 100:
                    rows[e] = {"period_end": e, "value": v["val"], "fy": v["_fy"], "fp": v["_fp"], "derived": 0}
            # ② 같은 시작일의 누적값끼리 빼서 복원 (3개월 값이 없을 때만)
            by_start = {}
            for (s, e), v in spans.items():
                by_start.setdefault(s, []).append((e, v))
            for s, lst in by_start.items():
                lst.sort(key=lambda x: x[0])
                prev_end, prev_val = s, None
                for e, v in lst:
                    if prev_val is not None and 80 <= _days(prev_end, e) <= 100 and e not in rows:
                        rows[e] = {"period_end": e, "value": v["val"] - prev_val, "fy": v["_fy"],
                                   "fp": "Q4" if v["_fp"] == "FY" else v["_fp"], "derived": 1}
                    prev_end, prev_val = e, v["val"]
            # ③ 1년 값 − 그해 앞 세 분기 합 (누적값이 없는 회사용)
            for (s, e), v in spans.items():
                if 350 <= _days(s, e) <= 380 and e not in rows:
                    inside = [r for pe, r in rows.items() if s < pe < e and _days(s, pe) < 300]
                    if len(inside) == 3:
                        rows[e] = {"period_end": e, "value": v["val"] - sum(r["value"] for r in inside),
                                   "fy": v["_fy"], "fp": "Q4", "derived": 1}
        out[metric] = sorted(rows.values(), key=lambda r: r["period_end"])
    return out


# ---------------------------------------------------------------- 한꺼번에 새로 받기

def refresh_macro() -> dict:
    done, errors = {}, []
    for s in config().get("macro", []):
        try:
            done[s["id"]] = _save_series(s["id"], s["name"], "macro", s.get("unit"), "FRED", fetch_fred(s["id"]))
        except FinanceError as e:
            errors.append(str(e))
    return {"series": done, "errors": errors}


def refresh_prices() -> dict:
    cfg = config()
    done, errors = {}, []
    for sym, name in [(cfg.get("benchmark", "SPY"), "기준(S&P500)"), *cfg.get("sectors", {}).items()]:
        try:
            done[sym] = _save_series(f"price:{sym}", f"{sym} {name}", "price", "달러", "Stooq", fetch_prices(sym))
        except FinanceError as e:
            errors.append(str(e))
    return {"series": done, "errors": errors}


def refresh_company(ticker: str, cik: Optional[str] = None, name: Optional[str] = None,
                    sector: Optional[str] = None) -> dict:
    ticker = ticker.upper().strip()
    if not cik:
        info = ticker_map().get(ticker)
        if not info:
            raise FinanceError(f"{ticker}: SEC 에 등록된 미국 공시 기업이 아닙니다 (외국 기업 20-F 는 분기 숫자가 없음).")
        cik, name = info["cik"], name or info["name"]
    q = quarters_from_facts(company_facts(cik))
    conn = get_conn()
    try:
        with conn:
            conn.execute(
                "INSERT INTO fin_companies (ticker, cik, name, sector, updated_at) VALUES (?, ?, ?, ?, ?) "
                "ON CONFLICT(ticker) DO UPDATE SET cik = excluded.cik, name = COALESCE(excluded.name, name), "
                "sector = COALESCE(excluded.sector, sector), updated_at = excluded.updated_at",
                (ticker, cik, name, sector, _now()))
            for metric, rows in q.items():
                conn.executemany(
                    "INSERT INTO fin_quarters (ticker, metric, period_end, fy, fp, value, derived) VALUES (?, ?, ?, ?, ?, ?, ?) "
                    "ON CONFLICT(ticker, metric, period_end) DO UPDATE SET value = excluded.value, fy = excluded.fy, "
                    "fp = excluded.fp, derived = excluded.derived",
                    [(ticker, metric, r["period_end"], r["fy"], r["fp"], r["value"], r["derived"]) for r in rows])
    finally:
        conn.close()
    return {"ticker": ticker, "metrics": {k: len(v) for k, v in q.items()}}


def refresh_companies() -> dict:
    done, errors = {}, []
    try:
        tmap = ticker_map()
    except FinanceError as e:
        return {"companies": {}, "errors": [str(e)]}
    from app.modules.finance.store import watch_tickers  # config 목록 + 화면에서 추가한 회사
    for c in watch_tickers():
        t = c["ticker"]
        info = tmap.get(t)
        if not info:
            errors.append(f"{t}: SEC 목록에 없음")
            continue
        try:
            done[t] = refresh_company(t, info["cik"], info["name"], c.get("sector"))["metrics"]
        except FinanceError as e:
            errors.append(f"{t}: {e}")
    return {"companies": done, "errors": errors}


def refresh_all() -> dict:
    """거시·가격·기업 전부. 서버가 하루 한 번 알아서 부른다."""
    out = {"at": _now(), "macro": refresh_macro(), "prices": refresh_prices(), "companies": refresh_companies()}
    conn = get_conn()
    try:
        with conn:
            conn.execute("INSERT INTO fin_settings (key, value) VALUES ('last_refresh', ?) "
                         "ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = datetime('now', 'localtime')",
                         (json.dumps({"at": out["at"], "errors": out["macro"]["errors"] + out["prices"]["errors"]
                                      + out["companies"]["errors"]}, ensure_ascii=False),))
    finally:
        conn.close()
    return out
