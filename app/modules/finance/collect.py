"""금융 모듈 수집: 공개 데이터 세 곳에서 받아 저장한다 (모두 무료, 표준 라이브러리만 사용).

- FRED(미국 세인트루이스 연준): 거시 지표 월별 값. .env FRED_API_KEY(무료)가 있으면 공식 API, 없으면 키 없는 CSV 주소
  (키 없는 주소는 자주 막힌다 — 2026-09 노트북에서 시간 초과 확인).
- 섹터 ETF·SPY 월말 가격: 토스증권 Open API(.env TOSS_CLIENT_ID·TOSS_CLIENT_SECRET) → Alpha Vantage(ALPHAVANTAGE_API_KEY)
  → Stooq(키 없음, 2026-09 부터 웹 페이지만 돌려줘 사실상 막힘) 순서로 있는 것을 쓴다.
- SEC EDGAR companyfacts: 미국 상장사가 공시한 재무 숫자 전부. .env 의 SEC_USER_AGENT(이름과 연락처 이메일)가 필요하다
  — SEC 규칙상 누가 받는지 밝혀야 하고, 없으면 차단된다.

비밀값(키)은 .env 에만 두고, 오류 문구에는 주소의 ? 뒤(키가 들어가는 곳)를 절대 넣지 않는다.
"""
import csv
import http.client
import io
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta
from html.parser import HTMLParser
from typing import Optional

from app.core.db import ROOT_DIR, get_conn
from app.modules.finance.reports import TAGS as REPORT_TAGS

CONFIG = ROOT_DIR / "config" / "finance.json"
UA_DEFAULT = "Mozilla/5.0 (orchestra personal research)"


class FinanceError(ValueError):
    """금융 모듈 오류. API는 400, MCP는 도구 오류로 돌려준다."""

    def __init__(self, msg: str, status: Optional[int] = None, retry_after: Optional[str] = None):
        super().__init__(msg)
        self.status = status
        self.retry_after = retry_after


def config() -> dict:
    try:
        return json.loads(CONFIG.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise FinanceError(f"config/finance.json 을 읽지 못했습니다: {e}") from None


def _base(env: str, default: str) -> str:
    return (os.environ.get(env) or default).rstrip("/")


_ENV_SEEN = {"mtime": None}
_ENV_FILE = ROOT_DIR / ".env"


def _reload_env() -> None:
    """v61.1 (2026-12-01): .env 를 고치면(키 재발급 등) 서버·MCP 를 다시 켜지 않아도 새 값을 쓰게 — 파일이 바뀌었을 때만 다시 읽는다.
    전에는 시작할 때 한 번만 읽어서, 토스 키를 새로 받아 .env 에 넣어도 켜져 있던 프로세스는 옛 키로 401 을 계속 받았다."""
    try:
        m = _ENV_FILE.stat().st_mtime
    except OSError:
        return
    if _ENV_SEEN["mtime"] == m:
        return
    _ENV_SEEN["mtime"] = m
    try:
        from dotenv import dotenv_values
        for k, v in dotenv_values(_ENV_FILE).items():
            if v is not None:
                os.environ[k] = v
    except Exception:   # noqa: BLE001
        pass


def _env(name: str) -> str:
    _reload_env()
    return (os.environ.get(name) or "").strip()


def _get(url: str, ua: Optional[str] = None, timeout: int = 40, data: Optional[bytes] = None,
         headers: Optional[dict] = None) -> bytes:
    """주소를 받아 온다. 네트워크 문제는 모두 FinanceError 로 바꾼다 (시간 초과·연결 끊김 포함)."""
    short = url.split("?")[0]  # 키가 들어 있는 ? 뒤는 오류 문구에 넣지 않는다
    req = urllib.request.Request(url, data=data, headers={"User-Agent": ua or UA_DEFAULT, "Accept-Encoding": "identity",
                                                          **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as res:
            return res.read()
    except urllib.error.HTTPError as e:
        raise FinanceError(f"{short} 응답 {e.code}", e.code, e.headers.get("Retry-After")) from None
    except urllib.error.URLError as e:
        raise FinanceError(f"{short} 에 연결하지 못함: {e.reason}") from None
    except (TimeoutError, OSError, http.client.HTTPException) as e:  # 읽는 도중 시간 초과·끊김
        raise FinanceError(f"{short} 에서 받는 중 끊김: {type(e).__name__} {e}".strip()) from None


def source_status() -> dict:
    """어떤 출처를 쓰는지 (키 값은 절대 돌려주지 않는다)."""
    return {
        "거시": "FRED 공식 API" if _env("FRED_API_KEY") else "FRED 키 없는 주소 (자주 막힘 — .env FRED_API_KEY 권장)",
        "가격": {"toss": "토스증권 Open API", "alphavantage": "Alpha Vantage",
                 "stooq": "Stooq (막혀 있음 — 토스증권 키 권장)"}[price_source()],
        "기업": "SEC (연락처 있음)" if "@" in _env("SEC_USER_AGENT") else "SEC 연락처 없음 — .env SEC_USER_AGENT 필요",
    }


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
    key = _env("FRED_API_KEY")
    if key:
        base = _base("FIN_FRED_API", "https://api.stlouisfed.org")
        q = {"series_id": series_id, "api_key": key, "file_type": "json", "frequency": "m", "aggregation_method": "avg"}
        try:
            raw = _get(f"{base}/fred/series/observations?{urllib.parse.urlencode(q)}", timeout=40)
        except FinanceError as e:
            if e.status != 400:
                raise
            q.pop("frequency")
            q.pop("aggregation_method")  # 분기 계열처럼 월로 바꿀 수 없는 것은 원래 주기로
            try:
                raw = _get(f"{base}/fred/series/observations?{urllib.parse.urlencode(q)}", timeout=40)
            except FinanceError as e2:
                if e2.status == 400:
                    raise FinanceError(f"FRED {series_id}: 요청 거절(400) — .env 의 FRED_API_KEY 가 맞는지, "
                                       "지표 코드가 맞는지 확인해 주세요.", 400) from None
                raise
        by_month: dict[str, list[float]] = {}
        for o in json.loads(raw).get("observations", []):
            v = o.get("value")
            if v in (None, "", "."):
                continue
            try:
                by_month.setdefault(_month(o["date"]), []).append(float(v))
            except (KeyError, ValueError):
                continue
        if not by_month:
            raise FinanceError(f"FRED {series_id}: 값이 없습니다")
        return sorted((m, sum(v) / len(v)) for m, v in by_month.items())
    url = f"{_base('FIN_FRED_BASE', 'https://fred.stlouisfed.org')}/graph/fredgraph.csv?id={series_id}"
    try:
        text = _get(url, timeout=60).decode("utf-8-sig", errors="replace")
    except FinanceError as e:
        raise FinanceError(f"{e} — .env 에 FRED_API_KEY(무료)를 넣으면 공식 API 로 받습니다") from None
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

def price_source() -> str:
    if _env("TOSS_CLIENT_ID") and _env("TOSS_CLIENT_SECRET"):
        return "toss"
    if _env("ALPHAVANTAGE_API_KEY"):
        return "alphavantage"
    return "stooq"


PRICE_SOURCE_LABEL = {"toss": "토스증권", "alphavantage": "Alpha Vantage", "stooq": "Stooq"}


def fetch_prices(symbol: str, years: float = 15) -> list[tuple[str, float]]:
    """월말 종가 [(YYYY-MM-01, 종가)]. 기호는 미국 ETF 이름(XLK, SPY). years 는 토스에서 얼마나 거슬러 받을지."""
    src = price_source()
    if src == "toss":
        return fetch_prices_toss(symbol, years)
    if src == "alphavantage":
        return fetch_prices_alphavantage(symbol)
    return fetch_prices_stooq(symbol)


# ---- 토스증권 Open API (https://developers.tossinvest.com) ----
# 인증: OAuth2 client credentials → access_token(24시간). 일봉 /api/v1/candles (한 번에 200개, before 로 과거로 넘김)

_toss = {"token": None, "exp": 0.0, "cred": None}
_toss_lock = __import__("threading").Lock()
_TOKEN_FILE = ROOT_DIR / "data" / "toss_token.json"   # v61.1 웹 서버·MCP 서버·스레드가 토큰 하나를 같이 씀 (.gitignore 의 data)


def _cred_tag() -> str:
    import hashlib
    return hashlib.sha256(f"{_env('TOSS_CLIENT_ID')}:{_env('TOSS_CLIENT_SECRET')}".encode()).hexdigest()[:16]


def _token_file_read() -> Optional[dict]:
    try:
        d = json.loads(_TOKEN_FILE.read_text(encoding="utf-8"))
        return d if d.get("token") and d.get("exp") else None
    except Exception:   # noqa: BLE001
        return None


def _token_file_write(token: str, exp: float, cred: str) -> None:
    try:
        tmp = _TOKEN_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps({"token": token, "exp": exp, "cred": cred}), encoding="utf-8")
        os.replace(tmp, _TOKEN_FILE)
    except Exception:   # noqa: BLE001
        pass


def _toss_base() -> str:
    return _base("FIN_TOSS_BASE", "https://openapi.tossinvest.com")


def _public_ip() -> str:
    """지금 공인 IP (토스 허용 IP 안내용). 못 구하면 ''."""
    for url in ("https://api.ipify.org", "https://checkip.amazonaws.com"):
        try:
            ip = _get(url, timeout=5).decode("ascii", "ignore").strip()
            if re.fullmatch(r"[0-9a-fA-F:.]{7,45}", ip):
                return ip
        except Exception:   # noqa: BLE001
            continue
    return ""


def _toss_token(force: bool = False, bad: Optional[str] = None) -> str:
    """토큰 하나를 프로세스·스레드가 같이 쓴다 (v61.1, 2026-12-01).
    전에는 웹 서버·MCP 서버·상관 계산의 스레드 3개가 따로 토큰을 받았다. 새 토큰을 받으면 앞 토큰이 무효가 되는 경우가 있어,
    서로의 토큰을 무효로 만들며 401 이 번갈아 났다(재시도 한 번뿐이라 그대로 실패 — MRK 등 일봉 누락·하루 늦은 가격).
    force = 방금 401 — bad(실패한 토큰)와 다른 토큰이 파일에 있으면(다른 곳이 새로 받음) 그걸 쓰고, 없을 때만 새로 받는다.
    키(.env)가 바뀌면 옛 키로 받은 토큰은 버린다."""
    cred = _cred_tag()
    with _toss_lock:
        if _toss["cred"] != cred:
            _toss.update(token=None, exp=0.0, cred=cred)
        now = time.time()
        if not force and _toss["token"] and now < _toss["exp"] - 300:
            return _toss["token"]
        f = _token_file_read()
        if f and f.get("cred") == cred and now < f["exp"] - 300 and f["token"] != ((bad or _toss["token"]) if force else None):
            _toss.update(token=f["token"], exp=f["exp"])
            return f["token"]
        tok = _toss_token_new()
        _toss.update(token=tok[0], exp=tok[1])
        _token_file_write(tok[0], tok[1], cred)
        return tok[0]


def _toss_token_new() -> tuple[str, float]:
    body = urllib.parse.urlencode({"grant_type": "client_credentials", "client_id": _env("TOSS_CLIENT_ID"),
                                   "client_secret": _env("TOSS_CLIENT_SECRET")}).encode()
    try:
        d = json.loads(_get(f"{_toss_base()}/oauth2/token", data=body,
                            headers={"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"}))
    except FinanceError as e:
        if e.status == 403:   # 키는 맞지만 이 공인 IP 가 허용 목록에 없음 (이사·휴대폰 데이터로 IP 가 바뀌면 생김, 2026-11-15)
            ip = _public_ip()
            raise FinanceError(f"토스증권이 이 인터넷 주소를 막았습니다(403) — WTS 설정 > Open API > 허용 IP 관리에 "
                               f"{'지금 공인 IP ' + ip + ' 를' if ip else '지금 공인 IP 를'} 추가해 주세요 "
                               "(키 문제가 아님 · 휴대폰 데이터·핫스팟은 IP 가 자주 바뀜).", 403) from None
        if e.status in (400, 401):
            raise FinanceError(f"토스증권 인증 실패({e.status}) — .env 의 TOSS_CLIENT_ID·TOSS_CLIENT_SECRET 을 확인해 주세요 "
                               "(WTS 설정 > Open API 에서 발급).", e.status) from None
        raise
    return d["access_token"], time.time() + int(d.get("expires_in") or 3600)


def _toss_get(path: str, params: dict) -> dict:
    url = f"{_toss_base()}{path}?{urllib.parse.urlencode(params)}"
    force, bad, n401 = False, None, 0
    for attempt in range(6):
        tok = _toss_token(force, bad)
        try:
            return json.loads(_get(url, headers={"Authorization": f"Bearer {tok}", "Accept": "application/json"}))
        except FinanceError as e:
            force = False
            if e.status == 429:  # 너무 자주 부름 — 알려 준 만큼 기다렸다가 다시
                try:
                    wait = float(e.retry_after or 2)
                except ValueError:
                    wait = 2
                time.sleep(min(max(wait, 1), 30))
                continue
            if e.status == 401 and n401 < 2:  # 토큰 만료·다른 곳이 새로 받음 → 같이 쓰는 토큰을 다시 보고 한 번 더 (두 번까지)
                n401 += 1
                force, bad = True, tok
                time.sleep(0.3 * n401)
                continue
            raise
    raise FinanceError(f"토스증권 {path}: 호출 한도에 계속 걸립니다. 잠시 뒤 다시 받아 주세요.")


def fetch_prices_toss(symbol: str, years: float = 15) -> list[tuple[str, float]]:
    """일봉을 과거로 넘겨 가며 받아 달마다 마지막 거래일 종가를 고른다(수정주가)."""
    oldest = (date.today() - timedelta(days=int(years * 366))).isoformat()
    closes: dict[str, tuple[str, float]] = {}
    before = None
    cut = None if is_kr_symbol(symbol) else us_last_done()   # 미국: 아직 안 끝난 장(장외 거래로 생긴 봉)은 빼고
    for _ in range(int(years * 1.4) + 2):  # 200거래일 ≈ 9.5개월
        params = {"symbol": symbol.upper(), "interval": "1d", "count": 200, "adjusted": "true"}
        if before:
            params["before"] = before
        res = (_toss_get("/api/v1/candles", params).get("result") or {})
        candles = res.get("candles") or []
        if not candles:
            break
        for c in candles:
            day = str(c.get("timestamp", ""))[:10]
            if cut and day > cut:
                continue
            try:
                v = float(c["closePrice"])
            except (KeyError, TypeError, ValueError):
                continue
            m = _month(day)
            if m not in closes or day > closes[m][0]:
                closes[m] = (day, v)
        before = res.get("nextBefore")
        if not before or min(str(c.get("timestamp", ""))[:10] for c in candles) < oldest:
            break
        time.sleep(0.2)  # 서버를 너무 빨리 두드리지 않게
    if not closes:
        raise FinanceError(f"토스증권 {symbol}: 일봉이 없습니다 (종목 코드 확인)")
    return sorted((m, v) for m, (_, v) in closes.items())


# ---- Alpha Vantage (무료 키: 하루 25번) ----

def fetch_prices_alphavantage(symbol: str) -> list[tuple[str, float]]:
    d = json.loads(av_get("TIME_SERIES_MONTHLY_ADJUSTED", symbol.upper()))
    ts = d.get("Monthly Adjusted Time Series")
    if not ts:
        msg = d.get("Note") or d.get("Information") or d.get("Error Message") or "알 수 없는 응답"
        raise FinanceError(f"Alpha Vantage {symbol}: {str(msg)[:120]}")
    out = []
    for day, row in ts.items():
        try:
            out.append((_month(day), float(row["5. adjusted close"])))
        except (KeyError, ValueError):
            continue
    return sorted(out)


# ---- Stooq (키 없음, 막힐 수 있음) ----

def fetch_prices_stooq(symbol: str) -> list[tuple[str, float]]:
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
        hint = " — Stooq 가 웹 페이지만 돌려줍니다. .env 에 토스증권 키를 넣어 주세요" if "<html" in text[:200].lower() else ""
        raise FinanceError(f"가격 {symbol}: 데이터가 없습니다{hint}")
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


def sec_submissions(cik: str, since: str = "2015-01-01") -> dict:
    """SEC 제출 목록. 최근 1,000건은 한 번에 오고, 그보다 옛날은 파일을 더 받아야 한다 (since 까지만)."""
    base = _base("FIN_SEC_BASE", "https://data.sec.gov")
    sub = json.loads(_get(f"{base}/submissions/CIK{cik}.json", ua=_sec_ua(), timeout=60))
    chunks = [sub["filings"]["recent"]]
    oldest = min(chunks[0].get("filingDate") or ["9999"])
    for f in sub["filings"].get("files") or []:
        if oldest <= since:
            break
        if (f.get("filingTo") or "") < since:
            continue
        time.sleep(0.15)  # SEC: 초당 10번 이하
        c = json.loads(_get(f"{base}/submissions/{f['name']}", ua=_sec_ua(), timeout=60))
        chunks.append(c)
        oldest = min(oldest, min(c.get("filingDate") or ["9999"]))
    return {"fye": sub.get("fiscalYearEnd"), "name": sub.get("name"), "chunks": chunks}


# ---- S&P 500 · 나스닥 100 편입 목록 (위키백과 표, 한 달에 한 번) ----

INDEX_PAGES = {"S&P500": "https://en.wikipedia.org/wiki/List_of_S%26P_500_companies",
               "NDX100": "https://en.wikipedia.org/wiki/Nasdaq-100"}
INDEX_ETF = {"NDX100": "QQQ"}  # 2026-09 위키백과 Nasdaq-100 문서에 구성 종목 표가 없어짐 → QQQ 보유 종목으로


class _Tables(HTMLParser):
    """위키백과 표(wikitable)들을 줄·칸 글자로 모은다. id="constituents" 표가 있으면 그것을 먼저 쓴다."""

    def __init__(self):
        super().__init__()
        self.stack, self.tables = [], []   # stack: 지금 열려 있는 표 번호(안쪽 표 대비)
        self.row, self.cell, self.in_cell = [], "", False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "table":
            ok = a.get("id") == "constituents" or "wikitable" in (a.get("class") or "")
            self.tables.append({"id": a.get("id"), "rows": []} if ok else None)
            self.stack.append(len(self.tables) - 1)
        elif not self.stack or self.tables[self.stack[-1]] is None:
            return
        elif tag == "tr":
            self.row = []
        elif tag in ("td", "th"):
            self.in_cell, self.cell = True, ""

    def handle_endtag(self, tag):
        if tag == "table" and self.stack:
            self.stack.pop()
            return
        if not self.stack or self.tables[self.stack[-1]] is None:
            return
        if tag in ("td", "th") and self.in_cell:
            self.row.append(self.cell.strip())
            self.in_cell = False
        elif tag == "tr" and self.row:
            self.tables[self.stack[-1]]["rows"].append(self.row)
            self.row = []

    def handle_data(self, data):
        if self.in_cell:
            self.cell += data


def fetch_index_members() -> dict:
    """지수별로 따로 받는다 — 하나가 실패해도 다른 하나는 남긴다 (실패는 errors 에).
    out[지수] = 티커 목록, out["info"] = {티커: {name, sector, sub_industry, cik}} (관계도 범위 fin_universe 용)."""
    out = {"as_of": date.today().isoformat(), "errors": [], "info": {}}
    for key in INDEX_PAGES:
        try:
            got = _fetch_index(key)
            out[key] = got["tickers"]
            for t, inf in got["info"].items():
                out["info"].setdefault(t, {}).update({k: v for k, v in inf.items() if v})
        except FinanceError as e:
            etf = INDEX_ETF.get(key)
            try:  # 위키백과 표가 없으면 그 지수를 그대로 따라가는 ETF 의 보유 종목(Alpha Vantage ETF_PROFILE, 한 번)
                if not etf:
                    raise
                hold = json.loads(av_get("ETF_PROFILE", etf)).get("holdings") or []
                names = {h["symbol"].upper().replace(".", "-"): (h.get("description") or "").strip()
                         for h in hold if h.get("symbol") and h["symbol"] != "n/a"}
                if len(names) < 90:
                    raise FinanceError(f"{key}: {etf} 보유 종목이 {len(names)}개뿐")
                out[key] = sorted(names)
                for t, n in names.items():
                    if n and n.lower() not in ("n/a", "na", "-"):   # 새로 들어온 종목은 설명이 'n/a' (2026-10 SPCX)
                        out["info"].setdefault(t, {}).setdefault("name", n)
            except (FinanceError, ValueError) as e2:
                out["errors"].append(f"{e} / {e2}" if e2 is not e else str(e))
    if not any(k in out for k in INDEX_PAGES):
        raise FinanceError(" / ".join(out["errors"]))
    return out


def _fetch_index(key: str) -> dict:
    """위키백과 편입 종목 표 → {"tickers": [...], "info": {티커: {name, sector, sub_industry, cik}}}."""
    ua = _env("SEC_USER_AGENT") or UA_DEFAULT
    p = _Tables()
    p.feed(_get(INDEX_PAGES[key], ua=f"orchestra/1.0 ({ua})", timeout=40).decode("utf-8", errors="replace"))
    tables = sorted((t for t in p.tables if t and t["rows"]), key=lambda t: t["id"] != "constituents")
    need = 450 if key == "S&P500" else 90
    ticks: list[str] = []
    info: dict = {}
    for t in tables:
        head = [h.split("[")[0].strip().lower() for h in t["rows"][0]]  # 'Ticker[13]' 처럼 각주가 붙기도 함
        col = next((i for i, h in enumerate(head) if h in ("symbol", "ticker", "ticker symbol")), None)
        if col is None:
            continue
        cols = {k: next((i for i, h in enumerate(head) if h in names), None) for k, names in (
            ("name", ("security", "company", "name")), ("sector", ("gics sector",)),
            ("sub_industry", ("gics sub-industry", "gics sub industry")), ("cik", ("cik",)))}
        info = {}
        for r in t["rows"][1:]:
            if len(r) <= col or not r[col].strip() or len(r[col].strip()) > 6:
                continue
            tk = r[col].strip().upper().replace(".", "-")
            info[tk] = {k: (r[i].strip() if i is not None and len(r) > i else None) for k, i in cols.items()}
        ticks = sorted(info)
        if len(ticks) >= need:
            break
    if len(ticks) < need:
        raise FinanceError(f"{key}: 위키백과에서 편입 종목 표를 못 찾았습니다 ({len(ticks)}개)")
    return {"tickers": ticks, "info": info}


# 나스닥 100 에만 있는 회사(S&P 500 표에 없어 섹터를 모름) 중 잘 알려진 곳의 GICS 섹터·세부 업종 — 없으면 '업종 모름'
EXTRA_SECTORS = {
    "ASML": ("Information Technology", "Semiconductor Materials & Equipment"),
    "ARM": ("Information Technology", "Semiconductors"), "MRVL": ("Information Technology", "Semiconductors"),
    "GFS": ("Information Technology", "Semiconductors"), "MSTR": ("Information Technology", "Application Software"),
    "TEAM": ("Information Technology", "Application Software"), "SHOP": ("Information Technology", "Internet Services & Infrastructure"),
    "MDB": ("Information Technology", "Internet Services & Infrastructure"), "ZS": ("Information Technology", "Systems Software"),
    "AZN": ("Health Care", "Pharmaceuticals"), "PDD": ("Consumer Discretionary", "Broadline Retail"),
    "MELI": ("Consumer Discretionary", "Broadline Retail"), "CCEP": ("Consumer Staples", "Soft Drinks & Non-alcoholic Beverages"),
    "TRI": ("Industrials", "Research & Consulting Services"), "BIDU": ("Communication Services", "Interactive Media & Services"),
    "JD": ("Consumer Discretionary", "Broadline Retail"), "SIRI": ("Communication Services", "Cable & Satellite"),
    "LULU": ("Consumer Discretionary", "Apparel, Accessories & Luxury Goods"), "ALNY": ("Health Care", "Biotechnology"),
    "INSM": ("Health Care", "Biotechnology"), "FER": ("Industrials", "Construction & Engineering"),
}


def _save_universe(members: dict) -> int:
    """관계도 범위 = S&P 500 ∪ 나스닥 100. 같은 회사의 여러 주식(GOOG·GOOGL, FOX·FOXA, NWS·NWSA)은 CIK 로 묶어
    긴 티커(보통 A주) 하나만 남긴다."""
    info = members.get("info") or {}
    idx: dict[str, list[str]] = {}
    for key in INDEX_PAGES:
        for t in members.get(key) or []:
            idx.setdefault(t, []).append(key)
    by_cik: dict[str, str] = {}
    for t in sorted(idx, key=lambda x: (-len(x), x)):
        cik = (info.get(t) or {}).get("cik")
        if cik:
            cik = cik.lstrip("0")
            if cik in by_cik:   # 같은 회사의 다른 주식 → 먼저 남긴 티커에 지수만 보탬
                keep = by_cik[cik]
                idx[keep] = sorted(set(idx[keep]) | set(idx[t]))
                idx[t] = []
                continue
            by_cik[cik] = t
    rows = [(t, (info.get(t) or {}).get("name"),
             (info.get(t) or {}).get("sector") or EXTRA_SECTORS.get(t, (None, None))[0],
             (info.get(t) or {}).get("sub_industry") or EXTRA_SECTORS.get(t, (None, None))[1],
             (info.get(t) or {}).get("cik"), ",".join(sorted(ks))) for t, ks in idx.items() if ks]
    if not rows:
        return 0
    conn = get_conn()
    try:
        with conn:
            old = {r[0]: r for r in conn.execute("SELECT ticker, name, sector, sub_industry, cik FROM fin_universe")}
            conn.execute("DELETE FROM fin_universe")
            # 이번에 이름·섹터를 못 받은 회사(ETF 로만 받은 경우 등)는 예전 값을 둔다
            conn.executemany(
                "INSERT INTO fin_universe (ticker, name, sector, sub_industry, cik, indexes) VALUES (?, ?, ?, ?, ?, ?)",
                [(t, n or (old.get(t) or [None, None])[1], sec or (old.get(t) or [None] * 3)[2],
                  sub or (old.get(t) or [None] * 4)[3], cik or (old.get(t) or [None] * 5)[4], ix)
                 for t, n, sec, sub, cik, ix in rows])
    finally:
        conn.close()
    return len(rows)


# ---- Alpha Vantage: 실적·컨센서스 (무료 키 하루 25번 → 하루 예산을 세며 쓴다) ----

_av_last = {"t": 0.0}


def av_budget() -> dict:
    """오늘 쓴 Alpha Vantage 호출 수. 한도는 config/finance.json 의 alphavantage_daily (기본 20)."""
    from app.modules.finance.store import get_setting
    b = get_setting("av_budget") or {}
    today = date.today().isoformat()
    if b.get("date") != today:
        b = {"date": today, "used": 0, "blocked": False}
    b["limit"] = int(config().get("alphavantage_daily", 20))
    b["has_key"] = bool(_env("ALPHAVANTAGE_API_KEY"))
    return b


def av_get(fn: str, symbol: Optional[str] = None, **params) -> str:
    """Alpha Vantage 한 번 부르기 (본문 문자열). 예산·호출 간격(13초)을 지키고, 한도 문구가 오면 오늘은 멈춘다."""
    from app.modules.finance.store import set_setting
    b = av_budget()
    if not b["has_key"]:
        raise FinanceError("Alpha Vantage 키가 없습니다 (.env ALPHAVANTAGE_API_KEY).")
    if b["blocked"]:
        raise FinanceError(f"Alpha Vantage 가 오늘 호출 한도를 알려 와 멈춰 있습니다 ({b['used']}번 씀) — 내일 이어서 받습니다.")
    if b["used"] >= b["limit"]:
        raise FinanceError(f"Alpha Vantage 오늘 예산을 다 썼습니다 ({b['used']}/{b['limit']}) — 내일 이어서 받습니다.")
    q = {"function": fn, **({"symbol": symbol} if symbol else {}), **params, "apikey": _env("ALPHAVANTAGE_API_KEY")}
    for attempt in (1, 2):
        wait = (13 if attempt == 1 else 65) - (time.time() - _av_last["t"])  # 무료 키는 1분에 5번까지
        if wait > 0:
            time.sleep(wait)
        try:
            body = _get(f"{_base('FIN_AV_BASE', 'https://www.alphavantage.co')}/query?{urllib.parse.urlencode(q)}",
                        timeout=60).decode("utf-8", errors="replace")
        finally:
            _av_last["t"] = time.time()
            b["used"] += 1
            set_setting("av_budget", {k: b[k] for k in ("date", "used", "blocked")})
        head = body.lstrip()[:400]
        if not (head.startswith("{") and ('"Information"' in head or '"Note"' in head or '"Error Message"' in head)):
            return body
        try:
            msg = json.loads(body)
        except ValueError:
            msg = {}
        text = str(msg.get("Information") or msg.get("Note") or msg.get("Error Message") or head)
        low = text.lower()
        if "per second" in low or ("spreading out" in low and "per day" not in low):
            if attempt == 1:
                continue  # 짧은 시간에 몰린 것 — 1분 쉬고 한 번 더
        if "premium" in low and "per day" not in low:  # 유료 전용 기능 — 이 호출만 실패, 오늘 예산은 그대로
            raise FinanceError(f"Alpha Vantage {fn}: 유료 키 전용 기능입니다.")
        if any(w in low for w in ("rate limit", "per day", "spreading out", "frequency")):
            b["blocked"] = True
            set_setting("av_budget", {k: b[k] for k in ("date", "used", "blocked")})
            raise FinanceError(f"Alpha Vantage 호출 한도에 걸렸습니다 — 내일 이어서 받습니다. ({text[:100]})")
        raise FinanceError(f"Alpha Vantage {fn} {symbol or ''}: {text[:120]}")
    raise FinanceError(f"Alpha Vantage {fn} {symbol or ''}: 응답이 없습니다")


# 우리 이름 → 회사마다 다르게 쓰는 US-GAAP 태그 후보 (앞에 있는 것 우선)
METRIC_TAGS = {
    "revenue": REPORT_TAGS["revenue"],  # 실적 발표 표(reports.py)와 같은 순서 — 은행 순영업수익 → 총매출 → 계약 매출
    "gross_profit": ["GrossProfit"],
    "op_income": ["OperatingIncomeLoss"],
    "net_income": REPORT_TAGS["net_income"],
    "rnd": ["ResearchAndDevelopmentExpense", "ResearchAndDevelopmentExpenseExcludingAcquiredInProcessCost"],
    "capex": ["PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets"],
    "ocf": ["NetCashProvidedByUsedInOperatingActivities"],
    "inventory": ["InventoryNet"],
    # ---- 심층 분석(v16)용: 비용 구조·주주 환원·재무 상태
    "sga": ["SellingGeneralAndAdministrativeExpense"],
    "sbc": ["ShareBasedCompensation", "AllocatedShareBasedCompensationExpense"],
    "da": ["DepreciationDepletionAndAmortization", "DepreciationAndAmortization", "DepreciationAmortizationAndAccretionNet"],
    "buyback": ["PaymentsForRepurchaseOfCommonStock", "PaymentsForRepurchaseOfEquity"],
    # 구글은 2026년 2분기부터 PaymentsOfOrdinaryDividends 로 바꿔 적는다
    "dividends": ["PaymentsOfDividendsCommonStock", "PaymentsOfDividends", "PaymentsOfOrdinaryDividends"],
    "cash": ["CashAndCashEquivalentsAtCarryingValue", "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents"],
    "st_invest": ["ShortTermInvestments", "MarketableSecuritiesCurrent", "AvailableForSaleSecuritiesDebtSecuritiesCurrent"],
    "debt": ["LongTermDebt", "LongTermDebtNoncurrent", "LongTermDebtAndCapitalLeaseObligations"],
    "equity": ["StockholdersEquity"],
    "receivables": ["AccountsReceivableNetCurrent"],
    # ---- 빈칸 메우기(v26)용 재료: 합계 줄을 따로 적지 않는 회사(아마존·구글·MS 등)는 store.company_quarters 가 이것으로 계산한다
    "cogs": ["CostOfRevenue", "CostOfGoodsAndServicesSold"],                        # 매출원가 → 매출총이익 = 매출 − 매출원가
    "sell": ["SellingAndMarketingExpense", "MarketingExpense", "SellingExpense"],   # 판매·마케팅비 ┐ 판관비 = 두 줄의 합
    "gna": ["GeneralAndAdministrativeExpense"],                                     # 일반관리비     ┘
    "dep": ["Depreciation"],                                                        # 유형자산 감가상각 ┐ 감가상각 = 두 줄의 합
    "amort": ["AmortizationOfIntangibleAssets"],                                    # 무형자산 상각     ┘ (현금흐름표 합계 태그가 없을 때만)
}
INSTANT = {"inventory", "cash", "st_invest", "debt", "equity", "receivables"}  # 특정 날짜의 잔액 (나머지는 기간 동안의 흐름)
NIL_OK = {"buyback", "dividends"}   # 나간 돈(0 이상)뿐인 지표 — 누적값이 0 이면 그 안의 분기도 0 이라고 말할 수 있다
METRICS_V = 27                      # 받는 지표가 늘면 올린다 → dossier.ensure_company 가 옛 판으로 받은 회사를 한 번 다시 받음


def _days(a: str, b: str) -> int:
    return (date.fromisoformat(b) - date.fromisoformat(a)).days


def _neg(s: str) -> tuple:
    """문자열 내림차순 정렬용 (나중 날짜가 먼저)."""
    return tuple(-ord(ch) for ch in s)


def _fill_nil(rows: dict, spans: dict, quarters: dict) -> None:
    """자사주 매입·배당처럼 '나간 돈'은 음수가 없다 → 0 이라고 공시한 기간 안의 분기는 0 이다 (v26, 아마존 자사주 매입).
    quarters = 이 회사의 분기 끝 날짜들(매출이 있는 분기). 이미 값이 있는 분기는 건드리지 않는다.
      ④ 누적값(반기·9개월·1년)이 0 → 그 안의 분기도 0 (derived=1, 정확한 값)
      ⑤ 마지막으로 공시한 값이 0 이고 그 뒤 서류에서는 줄 자체가 사라짐 → 그 뒤 분기도 0 으로 이어 적음
         (derived=2, 추정 — 회사가 다시 사거나 주면 그 분기부터 공시 값이 들어와 덮어쓴다)"""
    def zero(pe, mark):
        q = quarters[pe]
        rows[pe] = {"period_end": pe, "value": 0.0, "fy": q["fy"], "fp": q["fp"], "derived": mark}

    for (s, e), v in spans.items():
        if v["val"] == 0 and _days(s, e) > 100:
            for pe in quarters:
                if s < pe <= e and pe not in rows:
                    zero(pe, 1)
    last = max(e for _, e in spans)
    if all(v["val"] == 0 for (_, e), v in spans.items() if e == last):
        for pe in quarters:
            if pe > last and pe not in rows:
                zero(pe, 2)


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
            if metric in NIL_OK and spans:
                _fill_nil(rows, spans, {r["period_end"]: r for r in out.get("revenue", [])})
        out[metric] = sorted(rows.values(), key=lambda r: r["period_end"])
    # 발행 주식 수(dei, 표지에 적는 날짜 기준). 주식 종류가 여럿이면(GOOGL A·B·C) 같은 서류의 값을 더한다
    dei = ((facts.get("facts") or {}).get("dei") or {}).get("EntityCommonStockSharesOutstanding") or {}
    by = {}
    for v in (dei.get("units") or {}).get("shares") or []:
        if v.get("form") in ("10-Q", "10-K", "10-Q/A", "10-K/A") and "end" in v:
            k = (v.get("accn"), v["end"])
            by.setdefault(k, {"period_end": v["end"], "value": 0.0, "fy": v.get("fy"), "fp": v.get("fp"), "derived": 0})
            by[k]["value"] += v["val"]
    if by:
        last = {}
        for r in by.values():   # 같은 날짜가 여러 서류에 있으면 나중 것
            last[r["period_end"]] = r
        out["shares_out"] = sorted(last.values(), key=lambda r: r["period_end"])
    return out


# ---------------------------------------------------------------- 한꺼번에 새로 받기

def refresh_macro() -> dict:
    done, errors = {}, []
    for s in config().get("macro", []):
        try:
            done[s["id"]] = _save_series(s["id"], s["name"], "macro", s.get("unit"), "FRED", fetch_fred(s["id"]))
        except FinanceError as e:
            errors.append(str(e))
        except Exception as e:  # 예상 못 한 오류도 한 지표만 건너뛰고 기록
            errors.append(f"FRED {s['id']}: {type(e).__name__} {e}")
    return {"series": done, "errors": errors}


def _has_history(series_id: str, years: int = 3) -> bool:
    conn = get_conn()
    try:
        r = conn.execute("SELECT MIN(date) FROM fin_obs WHERE series_id = ?", (series_id,)).fetchone()
    finally:
        conn.close()
    cut = (date.today() - timedelta(days=365 * years)).isoformat()
    return bool(r and r[0] and r[0] < cut)


def refresh_prices() -> dict:
    cfg = config()
    done, errors = {}, []
    src = price_source()
    years_full = float(cfg.get("price_years", 15))
    for i, (sym, name) in enumerate([(cfg.get("benchmark", "SPY"), "기준(S&P500)"), *cfg.get("sectors", {}).items()]):
        try:
            # 이미 오래된 값까지 있으면 최근 1년만 다시 받는다 (토스 호출 수 줄이기)
            years = 1 if _has_history(f"price:{sym}") else years_full
            done[sym] = _save_series(f"price:{sym}", f"{sym} {name}", "price", "달러", PRICE_SOURCE_LABEL[src],
                                     fetch_prices(sym, years))
        except FinanceError as e:
            errors.append(str(e))
        except Exception as e:
            errors.append(f"가격 {sym}: {type(e).__name__} {e}")
    return {"series": done, "errors": errors, "source": PRICE_SOURCE_LABEL[src]}


# ---------------------------------------------------------------- 미국 주요 지수 (일별 종가 + 월별 거시 계열)
# 나스닥 종합·S&P 500·다우는 FRED 일별 종가(S&P·다우는 라이선스 때문에 최근 10년만).
# 러셀 2000 은 FRED 가 2019년에 뺐고 토스증권 Open API 는 미국 지수를 주지 않아서, 러셀 2000 을 그대로 따라가는
# ETF(IWM) 종가로 대신한다 — 화면에 '(IWM 으로 대신)'을 꼭 붙인다.

INDEX_DEFAULT = [
    {"id": "NASDAQCOM", "name": "나스닥 종합", "source": "fred", "candle": "ONEQ"},
    {"id": "SP500", "name": "S&P 500", "source": "fred", "candle": "SPY"},
    {"id": "DJIA", "name": "다우 존스 산업평균", "source": "fred", "candle": "DIA"},
    {"id": "RUSSELL2000", "name": "러셀 2000", "source": "etf", "symbol": "IWM", "candle": "IWM",
     "proxy": "IWM ETF 종가로 대신 (FRED 가 2019년에 러셀 지수를 뺐고, 토스증권 Open API 는 미국 지수를 주지 않음)"},
]
# 캔들(시가·고가·저가·종가)은 지수 자체로는 무료로 받을 곳이 없다 — FRED 는 종가만, 토스증권 Open API 는 미국 지수가 없음,
# Alpha Vantage INDEX_DATA 는 유료. 그래서 지수를 그대로 따라가는 ETF 의 일봉으로 '대신' 그린다(모양은 같고 값의 크기만 다름).
CANDLE_PROXY_NOTE = {
    "ONEQ": "나스닥 종합지수를 따라가는 ETF(피델리티 ONEQ)",
    "SPY": "S&P 500 을 따라가는 ETF(SPY, 값은 지수의 약 1/10)",
    "DIA": "다우 지수를 따라가는 ETF(DIA, 값은 지수의 약 1/100)",
    "IWM": "러셀 2000 을 따라가는 ETF(IWM)",
}


def index_list() -> list[dict]:
    return config().get("indices") or INDEX_DEFAULT


def fetch_fred_daily(series_id: str, start: str) -> list[tuple[str, float]]:
    """FRED 일별 값 [(YYYY-MM-DD, 값)] (start 이후). 공휴일의 '.' 은 건너뜀."""
    key = _env("FRED_API_KEY")
    out = []
    if key:
        base = _base("FIN_FRED_API", "https://api.stlouisfed.org")
        q = {"series_id": series_id, "api_key": key, "file_type": "json", "observation_start": start}
        for o in json.loads(_get(f"{base}/fred/series/observations?{urllib.parse.urlencode(q)}", timeout=40)).get("observations", []):
            v = o.get("value")
            if v not in (None, "", "."):
                try:
                    out.append((o["date"], float(v)))
                except (KeyError, ValueError):
                    pass
    else:
        url = f"{_base('FIN_FRED_BASE', 'https://fred.stlouisfed.org')}/graph/fredgraph.csv?id={series_id}&cosd={start}"
        for r in list(csv.reader(io.StringIO(_get(url, timeout=60).decode("utf-8-sig", errors="replace"))))[1:]:
            if len(r) >= 2 and r[1] not in ("", "."):
                try:
                    out.append((r[0], float(r[1])))
                except ValueError:
                    pass
    if not out:
        raise FinanceError(f"FRED {series_id}: 일별 값이 없습니다")
    return sorted(out)


def _us_eastern_now() -> datetime:
    """미국 동부 시각 (서머타임: 3월 둘째 일요일 ~ 11월 첫째 일요일)."""
    from datetime import timezone
    utc = datetime.now(timezone.utc).replace(tzinfo=None)
    y = utc.year
    mar = datetime(y, 3, 8 + (6 - datetime(y, 3, 8).weekday()) % 7, 7)    # 둘째 일요일 02:00 EST = 07:00 UTC
    nov = datetime(y, 11, 1 + (6 - datetime(y, 11, 1).weekday()) % 7, 6)  # 첫째 일요일 02:00 EDT = 06:00 UTC
    return utc - timedelta(hours=4 if mar <= utc < nov else 5)


def us_last_done() -> str:
    """마지막으로 끝난 미국 정규장(동부 09:30~16:00)의 날짜. 동부 16:15 전이면 어제(동부 기준)까지.
    토스는 장전·장후·주간거래(한국 낮)도 거래돼서, 아직 정규장이 열리지 않은 날짜의 봉(거래량이 아주 적은)을 미리 만든다
    (2026-11-05 한국 14시 = 동부 11/5 00시에 SPY·QQQ 등 11/5 봉이 들어와 상단 지수가 장외 값으로 움직였음, 병철 2026-11-05).
    → 이 날짜보다 뒤의 미국 봉은 받지도 저장하지도 않는다. 주말·휴장일은 그냥 봉이 없는 날이라 상관없음."""
    et = _us_eastern_now()
    d = et.date() if (et.hour, et.minute) >= (16, 15) else et.date() - timedelta(days=1)
    return d.isoformat()


def purge_unfinished_us() -> int:
    """이미 저장된 '아직 안 끝난 미국 장' 봉·종가를 지운다 (fin_ohlc 미국 종목·ETF, fin_daily 러셀(IWM)·PX:미국 종목).
    국내 종목, 'TI:'·'FRED:'·'M:' 같은 지표 키는 건드리지 않는다."""
    cut = us_last_done()
    conn = get_conn()
    n = 0
    try:
        with conn:
            for sym, in conn.execute("SELECT DISTINCT symbol FROM fin_ohlc WHERE date > ?", (cut,)).fetchall():
                if ":" in sym or is_kr_symbol(sym):
                    continue
                n += conn.execute("DELETE FROM fin_ohlc WHERE symbol = ? AND date > ?", (sym, cut)).rowcount
            for sid, in conn.execute("SELECT DISTINCT series_id FROM fin_daily WHERE date > ?", (cut,)).fetchall():
                us = sid == "RUSSELL2000" or (sid.startswith("PX:") and not is_kr_symbol(sid[3:]))
                if us:
                    n += conn.execute("DELETE FROM fin_daily WHERE series_id = ? AND date > ?", (sid, cut)).rowcount
    finally:
        conn.close()
    return n


def fetch_daily_closes(symbol: str, start: str) -> list[tuple[str, float]]:
    """미국 ETF 일별 종가 [(YYYY-MM-DD, 종가)]. 아직 장이 끝나지 않은 오늘 봉은 뺀다 (종가 기준)."""
    src = price_source()
    rows: dict[str, float] = {}
    if src == "toss":
        before = None
        for _ in range(8):
            params = {"symbol": symbol.upper(), "interval": "1d", "count": 200, "adjusted": "false"}
            if before:
                params["before"] = before
            res = (_toss_get("/api/v1/candles", params).get("result") or {})
            candles = res.get("candles") or []
            for c in candles:
                try:
                    rows[str(c.get("timestamp", ""))[:10]] = float(c["closePrice"])
                except (KeyError, TypeError, ValueError):
                    continue
            before = res.get("nextBefore")
            if not candles or not before or min(str(c.get("timestamp", ""))[:10] for c in candles) < start:
                break
            time.sleep(0.2)
    elif src == "alphavantage":
        d = json.loads(av_get("TIME_SERIES_DAILY", symbol.upper(), outputsize="compact"))
        for day, row in (d.get("Time Series (Daily)") or {}).items():
            try:
                rows[day] = float(row["4. close"])
            except (KeyError, ValueError):
                continue
    else:
        url = f"{_base('FIN_STOOQ_BASE', 'https://stooq.com')}/q/d/l/?s={symbol.lower()}.us&i=d"
        for r in csv.DictReader(io.StringIO(_get(url).decode("utf-8-sig", errors="replace"))):
            try:
                rows[r["Date"]] = float(r["Close"])
            except (KeyError, TypeError, ValueError):
                continue
    cut = us_last_done()   # 장중·장외(주간거래·장전)로 생긴 아직 안 끝난 날 봉은 종가가 아님
    out = sorted((d, v) for d, v in rows.items() if start <= d <= cut)
    if not out:
        raise FinanceError(f"{symbol}: 일별 종가가 없습니다")
    return out


def _save_daily(series_id: str, rows: list[tuple[str, float]]) -> int:
    conn = get_conn()
    try:
        with conn:
            conn.executemany("INSERT INTO fin_daily (series_id, date, value) VALUES (?, ?, ?) "
                             "ON CONFLICT(series_id, date) DO UPDATE SET value = excluded.value",
                             [(series_id, d, v) for d, v in rows])
    finally:
        conn.close()
    return len(rows)


def refresh_indices(monthly: Optional[bool] = None) -> dict:
    """미국 주요 지수: 일별 종가(최근 약 14개월, 연초 대비 계산용)와, 하루 한 번 월별 계열(거시 선행·후행 분석용).
    서버가 3시간마다 부른다 — 미국 장이 끝난 뒤 FRED·토스에 종가가 올라오면 바로 반영된다."""
    from app.modules.finance.store import get_setting, set_setting
    start = (date.today() - timedelta(days=430)).isoformat()
    last_monthly = (get_setting("indices_monthly_at") or {}).get("at", "")
    if monthly is None:
        monthly = last_monthly[:10] != date.today().isoformat()
    done, errors = {}, []
    for ix in index_list():
        sid = ix["id"]
        try:
            if ix.get("source") == "fred":
                daily = fetch_fred_daily(sid, start)
            else:
                daily = fetch_daily_closes(ix.get("symbol") or sid, start)
            done[sid] = _save_daily(sid, daily)
            if monthly:
                if ix.get("source") == "fred":
                    _save_series(sid, f"{ix['name']} (월평균)", "macro", "지수", "FRED", fetch_fred(sid))
                else:
                    sym = ix.get("symbol") or sid
                    years = 1 if _has_history(sid) else float(config().get("price_years", 15))
                    _save_series(sid, f"{ix['name']} ({sym} 월말)", "macro", "달러(ETF)", PRICE_SOURCE_LABEL[price_source()],
                                 fetch_prices(sym, years))
        except FinanceError as e:
            errors.append(f"지수 {ix['name']}: {e}")
        except Exception as e:
            errors.append(f"지수 {ix['name']}: {type(e).__name__} {e}")
    set_setting("indices_at", {"at": _now(), "errors": errors[:6], "done": done})
    if monthly and len(done) == len(index_list()):
        set_setting("indices_monthly_at", {"at": _now()})
    return {"series": done, "errors": errors, "monthly": monthly}


# 법인이 바뀌어 SEC 등록번호(CIK)가 새로 생긴 회사의 옛 번호 — 옛 번호의 공시 이력을 이어 붙인다.
# (2026 XOM 은 지주회사 ExxonMobil Holdings Corp 로 바뀌어 2분기부터 새 CIK 로 공시)
PRIOR_CIKS = {"XOM": ["0000034088"]}


def _prior_ciks(ticker: str, cik: str) -> list[str]:
    from app.modules.finance.store import get_setting
    saved = (get_setting("prior_ciks") or {}).get(ticker, [])
    cfg = (config().get("prior_ciks") or {}).get(ticker, [])
    return [c for c in dict.fromkeys([*PRIOR_CIKS.get(ticker, []), *cfg, *saved]) if c and c != cik]


def _remember_prior_cik(ticker: str, new_cik: str) -> None:
    """저장된 CIK 가 바뀌었으면 옛 번호를 기억해 둔다 (다음부터 이력 잇기)."""
    from app.modules.finance.store import get_setting, set_setting
    conn = get_conn()
    try:
        r = conn.execute("SELECT cik FROM fin_companies WHERE ticker = ?", (ticker,)).fetchone()
    finally:
        conn.close()
    if r and r[0] and r[0] != new_cik:
        cur = get_setting("prior_ciks") or {}
        cur[ticker] = list(dict.fromkeys([*(cur.get(ticker) or []), r[0]]))
        set_setting("prior_ciks", cur)


# ---- 표지 발행 주식 수: companyfacts 에 없을 때 서류 본문(inline XBRL)에서 ----

_IX_RE = re.compile(r"<ix:nonFraction\b([^>]*)>(.*?)</ix:nonFraction>", re.S | re.I)
_CTX_RE = re.compile(r"<xbrli:context\b[^>]*\bid=\"([^\"]+)\"[^>]*>(.*?)</xbrli:context>", re.S | re.I)
_INSTANT_RE = re.compile(r"<xbrli:instant>\s*(\d{4}-\d{2}-\d{2})\s*</xbrli:instant>", re.I)


def _attr(attrs: str, name: str) -> Optional[str]:
    m = re.search(rf'\b{name}="([^"]*)"', attrs, re.I)
    return m.group(1) if m else None


def parse_cover_shares(html: str) -> Optional[dict]:
    """10-Q·10-K 본문의 dei:EntityCommonStockSharesOutstanding(주식 종류마다 한 줄)을 모두 더한다.
    주식 종류(A·B주)를 '종류 축'으로만 적은 회사는 SEC companyfacts 에 이 값이 아예 없다 (2026-10 SPCX: 가중평균 58.6억 주로
    시가총액이 절반 아래로 계산되던 버그). 돌려주는 값 = {value, period_end(표지 날짜), classes(줄 수)} 또는 None."""
    ctx = {}
    for cid, body in _CTX_RE.findall(html):
        m = _INSTANT_RE.search(body)
        if m:
            ctx[cid] = m.group(1)
    vals, dates = {}, []
    for attrs, inner in _IX_RE.findall(html):
        if (_attr(attrs, "name") or "").lower() != "dei:entitycommonstocksharesoutstanding":
            continue
        txt = re.sub(r"<[^>]+>", "", inner).strip().replace(",", "").replace(" ", "")
        if not re.fullmatch(r"\d+(\.\d+)?", txt or ""):
            continue
        v = float(txt) * (10 ** int(_attr(attrs, "scale") or 0))
        if (_attr(attrs, "sign") or "") == "-":
            v = -v
        cref = _attr(attrs, "contextRef") or str(len(vals))
        vals[cref] = v   # 같은 줄이 본문에 두 번 나와도(표지·주석) 한 번만
        if ctx.get(cref):
            dates.append(ctx[cref])
    if not vals:
        return None
    return {"value": sum(vals.values()), "period_end": max(dates) if dates else None, "classes": len(vals)}


def cover_shares(cik: str, chunks: list[dict], have: list[dict], limit: int = 2) -> list[dict]:
    """companyfacts 의 발행 주식 수가 비었거나 최근 10-Q·10-K 것이 없으면, 그 서류 본문을 받아 표지 값을 읽는다(최근 limit 건)."""
    www = _base("FIN_SEC_WWW", "https://www.sec.gov")
    files = []
    for c in chunks:
        n = len(c.get("form") or [])
        for i in range(n):
            if c["form"][i] in ("10-Q", "10-K"):
                files.append({"accn": c["accessionNumber"][i], "filed": c["filingDate"][i],
                              "report_date": (c.get("reportDate") or [""] * n)[i] or "",
                              "doc": (c.get("primaryDocument") or [""] * n)[i] or ""})
    files.sort(key=lambda f: f["filed"], reverse=True)
    dates = [r["period_end"] for r in have]
    out = []
    for f in files[:limit]:
        rep = f["report_date"] or f["filed"]
        if any(0 <= (date.fromisoformat(d) - date.fromisoformat(rep)).days <= 75 for d in dates):
            continue   # 이 서류의 표지 값은 이미 있음
        if not f["doc"]:
            continue
        url = f"{www}/Archives/edgar/data/{int(cik)}/{f['accn'].replace('-', '')}/{f['doc']}"
        try:
            time.sleep(0.15)
            got = parse_cover_shares(_get(url, ua=_sec_ua(), timeout=60).decode("utf-8", "replace"))
        except FinanceError:
            continue
        if got:
            out.append({"period_end": got["period_end"] or f["filed"], "value": got["value"], "fy": None, "fp": None,
                        "derived": 0})
    return out



PROSPECTUS_DIR = ROOT_DIR / "config" / "prospectus_quarters"


def prospectus_quarters(ticker: str) -> dict[str, list[dict]]:
    """v69.4 (병철 '앤트로픽 기업분석이 막혀있어', 2026-12-10)
    갓 상장한 회사는 첫 10-Q 를 내기 전까지 SEC XBRL(companyfacts)이 텅 비어 있다 — 분기 숫자는 투자설명서(424B4) 표에만 있다.
    config/prospectus_quarters/<티커>.json 에 그 표를 출처와 함께 옮겨 두면, XBRL 에 분기 매출이 없을 때만 그 값을 쓴다.
    derived=3 = '투자설명서 값'. 10-Q 가 들어오면 XBRL 값이 생겨 이 파일은 저절로 안 쓰인다(같은 분기는 다음 받기에서 덮어씀)."""
    f = PROSPECTUS_DIR / f"{ticker.upper()}.json"
    if not f.exists():
        return {}
    try:
        d = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    out = {}
    for m, lst in (d.get("metrics") or {}).items():
        out[m] = [{"period_end": r["period_end"], "fy": r.get("fy"), "fp": r.get("fp"), "value": float(r["value"]), "derived": 3}
                  for r in lst if r.get("period_end") and r.get("value") is not None]
    return out

def refresh_company(ticker: str, cik: Optional[str] = None, name: Optional[str] = None,
                    sector: Optional[str] = None) -> dict:
    ticker = ticker.upper().strip()
    if not cik:
        info = ticker_map().get(ticker)
        if not info:
            raise FinanceError(f"{ticker}: SEC 에 등록된 미국 공시 기업이 아닙니다 (외국 기업 20-F 는 분기 숫자가 없음).")
        cik, name = info["cik"], name or info["name"]
    from app.modules.finance import reports
    _remember_prior_cik(ticker, cik)
    facts = company_facts(cik)
    q = quarters_from_facts(facts)
    since = f"{date.today().year - int(config().get('report_years', 10))}-01-01"
    time.sleep(0.15)
    sub = sec_submissions(cik, since)
    rows = reports.build_reports(reports.filings_from_submissions(sub["chunks"]), facts, since)
    extra = cover_shares(cik, sub["chunks"], q.get("shares_out") or [])   # 표지 주식 수가 companyfacts 에 없을 때 (SPCX)
    if extra:
        q["shares_out"] = sorted({r["period_end"]: r for r in [*(q.get("shares_out") or []), *extra]}.values(),
                                 key=lambda r: r["period_end"])
    if not q.get("revenue"):              # v69.4 상장 직후 첫 10-Q 전(앤트로픽) — 투자설명서 분기 표로 임시로 메움
        for m, lst in prospectus_quarters(ticker).items():
            q.setdefault(m, lst)
    for old in _prior_ciks(ticker, cik):  # 옛 법인의 공시를 앞에 이어 붙인다
        try:
            time.sleep(0.15)
            f_old = company_facts(old)
            time.sleep(0.15)
            s_old = sec_submissions(old, since)
        except FinanceError:
            continue
        first = min((r["period_end"] for r in rows), default="9999-12-31")
        olds = [r for r in reports.build_reports(reports.filings_from_submissions(s_old["chunks"]), f_old, since)
                if r["accn"] and r["period_end"] < first]
        for r in olds:
            r["notes"].append(f"옛 법인(CIK {old}) 공시")
        rows = olds + rows
        reports.relabel_splits(rows)
        q_old = quarters_from_facts(f_old)
        for m, lst in q_old.items():
            firsts = min((r["period_end"] for r in q.get(m, [])), default="9999-12-31")
            q[m] = [r for r in lst if r["period_end"] < firsts] + q.get(m, [])
    conn = get_conn()
    try:
        with conn:
            conn.execute(
                "INSERT INTO fin_companies (ticker, cik, name, sector, updated_at, fye, reports_at) VALUES (?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(ticker) DO UPDATE SET cik = excluded.cik, name = COALESCE(excluded.name, name), "
                "sector = COALESCE(excluded.sector, sector), updated_at = excluded.updated_at, fye = excluded.fye, "
                "reports_at = excluded.reports_at",
                (ticker, cik, name, sector, _now(), sub.get("fye"), _now()))
            reports.save_sec_rows(conn, ticker, rows)
            summary = reports.apply_av(conn, ticker)
            for metric, rows in q.items():
                conn.executemany(
                    "INSERT INTO fin_quarters (ticker, metric, period_end, fy, fp, value, derived) VALUES (?, ?, ?, ?, ?, ?, ?) "
                    "ON CONFLICT(ticker, metric, period_end) DO UPDATE SET value = excluded.value, fy = excluded.fy, "
                    "fp = excluded.fp, derived = excluded.derived",
                    [(ticker, metric, r["period_end"], r["fy"], r["fp"], r["value"], r["derived"]) for r in rows])
    finally:
        conn.close()
    from app.modules.finance.store import get_setting, set_setting
    set_setting("metrics_v", {**(get_setting("metrics_v") or {}), ticker: METRICS_V})   # 어느 판의 지표 목록으로 받았나
    return {"ticker": ticker, "metrics": {k: len(v) for k, v in q.items()}, "reports": summary}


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
        except Exception as e:
            errors.append(f"{t}: {type(e).__name__} {e}")
    return {"companies": done, "errors": errors}


def refresh_index_members(force: bool = False) -> dict:
    """S&P 500·나스닥 100 편입 목록 (30일에 한 번). 관심 기업에 편입 표시를 붙이고, 관계도 범위(fin_universe)를 만든다."""
    from app.modules.finance.store import get_setting, set_setting
    cur = get_setting("index_members") or {}
    conn = get_conn()
    try:
        have_universe = conn.execute("SELECT COUNT(*) FROM fin_universe WHERE sector IS NOT NULL").fetchone()[0] > 0
    finally:
        conn.close()
    if not force and have_universe and cur.get("as_of") and all(cur.get(k) for k in INDEX_PAGES) \
            and (date.today() - date.fromisoformat(cur["as_of"])).days < 30:
        return {"as_of": cur["as_of"], "fresh": False}  # 빠진 지수·범위 목록이 있으면 30일 안 됐어도 다시
    new = fetch_index_members()
    merged = {**{k: v for k, v in cur.items() if k in INDEX_PAGES}, **{k: v for k, v in new.items() if k != "info"}}
    set_setting("index_members", merged)  # 실패한 지수는 예전 목록을 둔다
    n = _save_universe({**merged, "info": new.get("info") or {}})
    if new["errors"]:
        raise FinanceError(" / ".join(new["errors"]))
    return {"as_of": new["as_of"], "fresh": True, "universe": n, **{k: len(merged.get(k) or []) for k in INDEX_PAGES}}


def refresh_consensus(tickers: Optional[list[str]] = None, max_calls: Optional[int] = None) -> dict:
    """Alpha Vantage 에서 조정 EPS·컨센서스·대조용 재무제표를 예산 안에서 받는다 (급한 것부터)."""
    from app.modules.finance import reports
    from app.modules.finance.store import watch_tickers
    b = av_budget()
    if not b["has_key"]:
        return {"done": [], "errors": ["Alpha Vantage 키가 없어 컨센서스는 건너뜀 (.env ALPHAVANTAGE_API_KEY)"], "left": None}
    tickers = [t.upper() for t in (tickers or [c["ticker"] for c in watch_tickers()])]
    conn = get_conn()
    try:
        plan = reports.av_plan(conn, tickers)
    finally:
        conn.close()
    done, errors, touched = [], [], set()
    for n, (_, t, fn) in enumerate(plan):
        if max_calls is not None and n >= max_calls:
            break
        try:
            if fn == "EARNINGS_CALENDAR":
                body = av_get(fn, horizon="3month")
            else:
                body = av_get(fn, t)
                json.loads(body)  # JSON 이 아니면 저장하지 않음
        except FinanceError as e:
            errors.append(str(e))
            if "예산" in str(e) or "한도" in str(e) or "키가 없" in str(e):
                break
            continue
        except ValueError:
            errors.append(f"Alpha Vantage {fn} {t}: JSON 이 아닌 응답")
            continue
        conn = get_conn()
        try:
            with conn:
                conn.execute("INSERT INTO fin_av_cache (ticker, fn, fetched_at, body) VALUES (?, ?, ?, ?) "
                             "ON CONFLICT(ticker, fn) DO UPDATE SET fetched_at = excluded.fetched_at, body = excluded.body",
                             (t, fn, _now(), body))
        finally:
            conn.close()
        done.append(f"{t} {fn}")
        touched.update(tickers if t == "*" else [t])
    conn = get_conn()
    try:
        with conn:
            for t in touched:
                if conn.execute("SELECT 1 FROM fin_reports WHERE ticker = ? LIMIT 1", (t,)).fetchone():
                    reports.apply_av(conn, t)
        left = len(reports.av_plan(conn, tickers))
    finally:
        conn.close()
    return {"done": done, "errors": errors, "left": left, "budget": av_budget()}


def verify_company(ticker: str) -> dict:
    """한 회사를 지금 다시 받아 대조: SEC(발표 수치·발표일) + Alpha Vantage(조정 EPS·컨센서스·재무제표, 예산 안에서 최대 4번)."""
    from app.modules.finance.store import watch_tickers
    t = ticker.upper().strip()
    sector = next((c.get("sector") for c in watch_tickers() if c["ticker"] == t), None)
    sec = refresh_company(t, sector=sector)
    av = refresh_consensus([t], max_calls=3)
    return {"ticker": t, "sec": sec.get("reports"), "alpha_vantage": {k: av[k] for k in ("done", "errors", "left")}}


def refresh_all() -> dict:
    """거시·가격·기업 전부. 서버가 하루 한 번 알아서 부른다."""
    out = {"at": _now(), "macro": refresh_macro(), "prices": refresh_prices(), "companies": refresh_companies()}
    try:
        ix = refresh_indices(monthly=True)
        out["macro"]["errors"] += ix["errors"]
        out["indices"] = ix
    except Exception as e:
        out["macro"]["errors"].append(f"주요 지수: {type(e).__name__} {e}")
    try:
        out["index"] = refresh_index_members()
    except FinanceError as e:
        out["companies"]["errors"].append(f"지수 편입 목록: {e}")
    except Exception as e:
        out["companies"]["errors"].append(f"지수 편입 목록: {type(e).__name__} {e}")
    try:
        out["consensus"] = refresh_consensus()
    except Exception as e:
        out["consensus"] = {"done": [], "errors": [f"컨센서스: {type(e).__name__} {e}"], "left": None}
    conn = get_conn()
    try:
        with conn:
            conn.execute("INSERT INTO fin_settings (key, value) VALUES ('last_refresh', ?) "
                         "ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = datetime('now', 'localtime')",
                         (json.dumps({"at": out["at"], "errors": out["macro"]["errors"] + out["prices"]["errors"]
                                      + out["companies"]["errors"], "sources": source_status(),
                                      "consensus": {"done": len(out["consensus"]["done"]), "left": out["consensus"]["left"],
                                                    "notes": out["consensus"]["errors"][:5]}}, ensure_ascii=False),))
    finally:
        conn.close()
    return out


# ---- 일봉 시가·고가·저가·종가 (캔들·이동평균·상관계수용, v20 fin_ohlc) ----

def is_kr_symbol(symbol: str) -> bool:
    """국내 종목코드(6자리, 숫자 또는 영문·숫자)."""
    s = (symbol or "").strip().upper()
    return len(s) == 6 and s[0].isdigit()


def _kst_now() -> datetime:
    from datetime import timezone
    return datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(hours=9)


def _drop_unfinished(rows: dict, symbol: str) -> None:
    """아직 장이 끝나지 않은 오늘 봉은 뺀다 (캔들·이동평균은 종가 기준)."""
    if is_kr_symbol(symbol):
        now = _kst_now()
        if (now.hour, now.minute) < (15, 40):
            rows.pop(now.strftime("%Y-%m-%d"), None)
    else:   # 동부 '오늘'만이 아니라, 끝난 정규장 뒤 날짜는 모두 (토스 주간거래 봉은 한국 날짜라 동부 내일일 수 있음)
        cut = us_last_done()
        for d in [d for d in rows if d > cut]:
            rows.pop(d, None)


def fetch_ohlc(symbol: str, start: str) -> list[tuple]:
    """일봉 [(YYYY-MM-DD, 시가, 고가, 저가, 종가, 거래량)] (start 이후, 날짜순).
    토스증권: 수정주가(adjusted=true — 미국은 5% 넘게 차이 나는 분할 등만 고침), 한 번에 200개씩 과거로.
    키가 없으면 Alpha Vantage(최근 100거래일만) → Stooq."""
    sym = symbol.strip().upper()
    src = price_source()
    rows: dict[str, tuple] = {}

    def put(day, o, h, l, c, v):
        try:
            o, h, l, c = float(o), float(h), float(l), float(c)
        except (TypeError, ValueError):
            return
        if min(o, h, l, c) <= 0:
            return
        try:
            v = float(v) if v not in (None, "") else None
        except (TypeError, ValueError):
            v = None
        rows[day] = (day, o, max(h, o, c), min(l, o, c), c, v)

    if src == "toss":
        before = None
        for _ in range(60):     # 60 × 200거래일 ≈ 47년 (그보다 오래되면 멈춤)
            params = {"symbol": sym, "interval": "1d", "count": 200, "adjusted": "true"}
            if before:
                params["before"] = before
            try:
                res = (_toss_get("/api/v1/candles", params).get("result") or {})
            except FinanceError as e:
                if e.status in (400, 404) and not rows:
                    raise FinanceError(f"{sym}: 토스증권에 없는 종목입니다 (미국은 티커 예: PLTR, 국내는 6자리 예: 005930)", e.status) from None
                raise
            candles = res.get("candles") or []
            for c in candles:
                put(str(c.get("timestamp", ""))[:10], c.get("openPrice"), c.get("highPrice"),
                    c.get("lowPrice"), c.get("closePrice"), c.get("volume"))
            before = res.get("nextBefore")
            if not candles or not before or min(str(c.get("timestamp", ""))[:10] for c in candles) < start:
                break
            time.sleep(0.2)
    elif src == "alphavantage":
        d = json.loads(av_get("TIME_SERIES_DAILY", sym, outputsize="compact"))
        for day, r in (d.get("Time Series (Daily)") or {}).items():
            put(day, r.get("1. open"), r.get("2. high"), r.get("3. low"), r.get("4. close"), r.get("5. volume"))
    else:
        url = f"{_base('FIN_STOOQ_BASE', 'https://stooq.com')}/q/d/l/?s={sym.lower()}.us&i=d"
        for r in csv.DictReader(io.StringIO(_get(url).decode("utf-8-sig", errors="replace"))):
            put(r.get("Date", ""), r.get("Open"), r.get("High"), r.get("Low"), r.get("Close"), r.get("Volume"))
    _drop_unfinished(rows, sym)
    out = sorted(v for d, v in rows.items() if d and d >= start)
    if not out:
        raise FinanceError(f"{sym}: 일봉이 없습니다 (종목 코드 확인 — 미국은 티커, 국내는 6자리 코드)")
    return out


def save_ohlc(symbol: str, rows: list[tuple]) -> int:
    conn = get_conn()
    try:
        with conn:
            conn.executemany(
                "INSERT INTO fin_ohlc (symbol, date, open, high, low, close, volume) VALUES (?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(symbol, date) DO UPDATE SET open = excluded.open, high = excluded.high, low = excluded.low, "
                "close = excluded.close, volume = excluded.volume",
                [(symbol.upper(), *r) for r in rows])
    finally:
        conn.close()
    return len(rows)


# ---- v67 정규장 현재가 (토스 계좌에 없는 종목 — 하나증권 등 다른 계좌에 적어 둔 종목, 병철 2026-12-04) ----
# 토스 계좌 종목은 계좌 조회가 현재가(lastPrice)를 주지만, 다른 계좌 종목은 그 길이 없어 정규장에도 종가로만 그려졌다.
# 정규장 중에는 아직 끝나지 않은 오늘 일봉의 종가 = 지금 가격이다 → 토스 일봉(최근 몇 개)에서 '진행 중인 봉'의 종가를 현재가로,
# 그 앞의 끝난 봉 종가를 전일 종가로 쓴다. 토스가 안 되면 Yahoo 시세(regularMarketPrice · chartPreviousClose).
# 같은 종목은 60초 안에는 다시 묻지 않는다(화면을 자주 열어도 호출이 늘지 않게).
LIVE_TTL = 60
_live_cache: dict = {}


def _live_from_toss(sym: str) -> Optional[dict]:
    res = (_toss_get("/api/v1/candles", {"symbol": sym, "interval": "1d", "count": 5, "adjusted": "true"}).get("result") or {})
    bars = {}
    for c in res.get("candles") or []:
        try:
            v = float(c.get("closePrice"))
        except (TypeError, ValueError):
            continue
        d = str(c.get("timestamp", ""))[:10]
        if d and v > 0:
            bars[d] = v
    if not bars:
        return None
    if is_kr_symbol(sym):
        today = _kst_now().date().isoformat()
        done = (date.fromisoformat(today) - timedelta(days=1)).isoformat()
    else:
        today = _us_eastern_now().date().isoformat()
        done = us_last_done()
    live = [d for d in sorted(bars) if d > done]
    fin = [d for d in sorted(bars) if d <= done]
    if not live or not fin:
        return None
    d = today if today in live else live[-1]
    return {"last": bars[d], "prev_close": bars[fin[-1]], "date": d, "src": "토스 현재가"}


def _live_from_yahoo(sym: str) -> Optional[dict]:
    names = [f"{sym}.KS", f"{sym}.KQ"] if is_kr_symbol(sym) else [sym]
    for ys in names:
        try:
            raw = _get(f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(ys)}?range=1d&interval=1d",
                       ua="Mozilla/5.0", timeout=15)
        except FinanceError:
            continue
        res = (json.loads(raw).get("chart") or {}).get("result") or []
        meta = (res[0].get("meta") or {}) if res else {}
        last, prev = meta.get("regularMarketPrice"), meta.get("chartPreviousClose") or meta.get("previousClose")
        if last and prev:
            return {"last": float(last), "prev_close": float(prev), "date": None, "src": "Yahoo 현재가"}
    return None


def fetch_live_quote(symbol: str) -> Optional[dict]:
    """정규장 중 현재가 {last, prev_close, move(%), date, src} — 못 구하면 None (호출하는 쪽이 종가로 대신)."""
    sym = symbol.strip().upper()
    hit = _live_cache.get(sym)
    if hit and time.time() - hit[0] < LIVE_TTL:
        return hit[1]
    q = None
    for fn in ((_live_from_toss,) if price_source() == "toss" else ()) + (_live_from_yahoo,):
        try:
            q = fn(sym)
        except Exception:   # noqa: BLE001 — 한 곳이 실패해도 다음 곳으로
            q = None
        if q and q["prev_close"] > 0 and 0.4 < q["last"] / q["prev_close"] < 1.6:   # 말이 안 되는 값은 버림
            q["move"] = round((q["last"] / q["prev_close"] - 1) * 100, 2)
            break
        q = None
    _live_cache[sym] = (time.time(), q)
    return q


# ---- 내 계좌 (토스증권 Open API 계좌·보유 종목 — 읽기만. 주문 API 는 절대 부르지 않는다) ----

def toss_ready() -> bool:
    return bool(_env("TOSS_CLIENT_ID") and _env("TOSS_CLIENT_SECRET"))


def _toss_get_account(path: str, account_seq, params: Optional[dict] = None) -> dict:
    """계좌가 필요한 조회 (X-Tossinvest-Account 머리말)."""
    url = f"{_toss_base()}{path}" + (f"?{urllib.parse.urlencode(params)}" if params else "")
    bad = None
    for attempt in range(4):
        tok = _toss_token(attempt == 1, bad)
        bad = tok
        hdr = {"Authorization": f"Bearer {tok}", "Accept": "application/json"}
        if account_seq is not None:
            hdr["X-Tossinvest-Account"] = str(account_seq)
        try:
            return json.loads(_get(url, headers=hdr))
        except FinanceError as e:
            if e.status == 429:
                time.sleep(2)
                continue
            if e.status == 401 and attempt == 0:   # 토큰 만료(또는 다른 프로세스가 새 토큰을 받음) → 새로 받아 한 번 더
                continue
            if e.status in (401, 403):
                raise FinanceError(f"토스증권 계좌 조회가 막혔습니다({e.status}) — WTS 설정 > Open API 에서 계좌(자산) 조회 권한이 "
                                   "켜져 있는지 확인해 주세요. 그동안은 화면에서 보유 종목을 직접 적을 수 있습니다.", e.status) from None
            raise
    raise FinanceError(f"토스증권 {path}: 호출 한도에 계속 걸립니다. 잠시 뒤 다시 받아 주세요.")


def fetch_toss_accounts() -> list[dict]:
    """[{accountSeq, accountNo, accountType}] — 지금은 BROKERAGE(국내·해외 주식 통합)만 나온다."""
    return list(_toss_get_account("/api/v1/accounts", None).get("result") or [])


def fetch_toss_holdings(account_seq) -> dict:
    """보유 종목 + 계좌 요약 (HoldingsOverview). 국내·미국 주식만 (해외 옵션·채권 제외)."""
    return _toss_get_account("/api/v1/holdings", account_seq).get("result") or {}


def fetch_usdkrw() -> tuple[Optional[float], str]:
    """1달러 = ? 원. 토스 매매기준율(midRate) → FRED DEXKOUS(전날 종가) 순."""
    if toss_ready():
        try:
            r = (_toss_get("/api/v1/exchange-rate", {"baseCurrency": "USD", "quoteCurrency": "KRW"}).get("result") or {})
            v = r.get("midRate") or r.get("rate")
            if v:
                return float(v), "토스증권 매매기준율"
        except (FinanceError, TypeError, ValueError):
            pass
    try:
        rows = fetch_fred_daily("DEXKOUS", (date.today() - timedelta(days=20)).isoformat())
        return rows[-1][1], f"FRED DEXKOUS ({rows[-1][0]})"
    except Exception:
        return None, "환율 없음"


# ---- 토스증권 시장 지표 일봉 (v23 markets.py) — /api/v1/market-indicators/{심볼}/candles ----
# 2026-10 공식 문서: 받아 주는 심볼은 8개(KOSPI·KOSDAQ·KR_BOND_*). 그 밖은 400 unsupported-symbol.

def probe_toss_indicator(symbol: str) -> tuple:
    """이 심볼의 일봉을 토스가 주나? → (True, None) / (False, 이유) / (None, 이유 = 네트워크 등으로 판단 못 함)."""
    sym = symbol.strip().upper()
    try:
        res = _toss_get(f"/api/v1/market-indicators/{urllib.parse.quote(sym)}/candles", {"interval": "1d", "count": 1})
    except FinanceError as e:
        if e.status in (400, 404):
            return False, f"토스 응답 {e.status} (지원하지 않는 심볼)"
        return None, str(e)
    candles = (res.get("result") or {}).get("candles") or []
    return (True, None) if candles else (False, "일봉이 비어 있음")


def fetch_toss_indicator(symbol: str, start: str) -> list[tuple]:
    """토스 시장 지표 일봉 [(날짜, 시가, 고가, 저가, 종가, 거래량)] (start 이후)."""
    sym = symbol.strip().upper()
    rows: dict[str, tuple] = {}
    before = None
    for _ in range(60):
        params = {"interval": "1d", "count": 200}
        if before:
            params["before"] = before
        res = (_toss_get(f"/api/v1/market-indicators/{urllib.parse.quote(sym)}/candles", params).get("result") or {})
        candles = res.get("candles") or []
        for c in candles:
            day = str(c.get("timestamp", ""))[:10]
            try:
                o, h, l, cl = (float(c[k]) for k in ("openPrice", "highPrice", "lowPrice", "closePrice"))
            except (KeyError, TypeError, ValueError):
                continue
            try:
                v = float(c.get("volume")) if c.get("volume") not in (None, "") else None
            except (TypeError, ValueError):
                v = None
            rows[day] = (day, o, max(h, o, cl), min(l, o, cl), cl, v)
        before = res.get("nextBefore")
        if not candles or not before or min(str(c.get("timestamp", ""))[:10] for c in candles) < start:
            break
        time.sleep(0.25)      # MARKET_INDICATOR_CHART 초당 5번
    now = _kst_now()
    if (now.hour, now.minute) < (15, 40):          # 국내 장(·채권) 마감 전이면 오늘 봉은 뺀다
        rows.pop(now.strftime("%Y-%m-%d"), None)
    out = sorted(v for d, v in rows.items() if d and d >= start)
    if not out:
        raise FinanceError(f"토스 시장 지표 {sym}: 일봉이 없습니다")
    return out


def fetch_toss_usdkrw_days(days: list[str]) -> list[tuple]:
    """그날 한국 시각 16:00 의 토스 매매기준율(midRate) [(날짜, 값)] — FRED DEXKOUS 가 늦게(주 1번) 올라오는 며칠을 메꾼다.
    실패한 날은 건너뜀."""
    out = []
    for d in days:
        try:
            r = (_toss_get("/api/v1/exchange-rate", {"baseCurrency": "USD", "quoteCurrency": "KRW",
                                                     "dateTime": f"{d}T16:00:00+09:00"}).get("result") or {})
            v = r.get("midRate") or r.get("rate")
            if v:
                out.append((d, float(v)))
        except (FinanceError, TypeError, ValueError):
            continue
        time.sleep(0.35)      # MARKET_INFO 초당 3번
    return out
