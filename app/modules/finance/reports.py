"""실적 발표 단위 표 (스키마 v10): 회사가 실적을 발표할 때마다 한 줄, 회계연도·분기 기준.

왜 '분기'가 아니라 '발표'인가
  회사마다 회계연도가 다르다 (NVDA 는 1월 말, MSFT 는 6월 말, AVGO 는 11월 초에 한 해가 끝남).
  그래서 달력 분기(1~3월 …)로 자르면 서로 다른 기간이 섞인다. 여기서는 회사가 스스로 붙인
  회계연도·분기(FY2027 Q2)와, 그 분기를 세상에 처음 알린 날(실적발표일)을 기준으로 한 줄을 만든다.

출처와 역할
  SEC 제출 목록(submissions) : 10-Q·10-K 가 어느 기간을 보고하는지(보고 기간 끝 날짜), 8-K 항목 2.02(실적 발표) 제출 시각
  SEC XBRL(companyfacts)     : 그 서류가 '이번 분기'로 처음 보고한 숫자 = 발표 수치 (나중에 고친 값이 아님)
  Alpha Vantage              : 조정 EPS(회사가 강조하는 기준 — 컨센서스와 같은 기준) · EPS/매출 컨센서스 · 다음 발표 예정일
                               · 대조용 재무제표(INCOME_STATEMENT)

위쪽 절반은 순수 함수(네트워크·DB 없음, 시험하기 쉬움), 아래쪽이 저장과 Alpha Vantage 받기 순서.
"""
import csv
import io
import json
from datetime import date, datetime, timedelta, timezone
from typing import Optional

# 지표 → US-GAAP 태그 후보 (앞의 것 우선). 한 서류 안에서 처음 찾은 태그를 쓴다.
TAGS = {
    # 은행은 '이자비용을 뺀 순영업수익'(RevenuesNetOfInterestExpense)이 매출에 해당 (JPM 등)
    "revenue": ["RevenuesNetOfInterestExpense", "Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax",
                "RevenueFromContractWithCustomerIncludingAssessedTax", "SalesRevenueNet", "SalesRevenueGoodsNet"],
    "gross_profit": ["GrossProfit"],
    "op_income": ["OperatingIncomeLoss"],
    # AVGO 처럼 NetIncomeLoss 대신 ProfitLoss 만 싣는 회사가 있다
    "net_income": ["NetIncomeLoss", "ProfitLoss", "NetIncomeLossAvailableToCommonStockholdersBasic"],
    "eps_gaap": ["EarningsPerShareDiluted", "EarningsPerShareBasicAndDiluted", "EarningsPerShareBasic"],
    "diluted_shares": ["WeightedAverageNumberOfDilutedSharesOutstanding",
                       "WeightedAverageNumberOfShareOutstandingBasicAndDiluted",
                       "WeightedAverageNumberOfSharesOutstandingBasic"],
}
UNITS = {"eps_gaap": "USD/shares", "diluted_shares": "shares"}  # 나머지는 USD
VALUE_KEYS = ("revenue", "gross_profit", "op_income", "net_income", "eps_gaap", "diluted_shares")
LABEL = {"revenue": "매출", "gross_profit": "매출총이익", "op_income": "영업이익", "net_income": "순이익",
         "eps_gaap": "희석 EPS", "diluted_shares": "희석 주식 수"}
FP_TO_Q = {"Q1": 1, "Q2": 2, "Q3": 3, "FY": 4, "Q4": 4}
NICE_SPLITS = (1.5, 2, 3, 4, 5, 6, 7, 8, 10, 15, 20, 25, 30, 40, 50)


# ---------------------------------------------------------------- 작은 도구

def _d(s: str) -> date:
    return date.fromisoformat(s[:10])


def _days(a: str, b: str) -> int:
    return (_d(b) - _d(a)).days


def _f(x) -> Optional[float]:
    """Alpha Vantage 숫자 문자열 → float ("None"·""·None → None)."""
    if x is None:
        return None
    try:
        v = float(str(x).replace(",", ""))
    except ValueError:
        return None
    return v


def _i(x) -> Optional[int]:
    v = _f(x)
    return int(round(v)) if v is not None else None


def money(v: Optional[float]) -> str:
    if v is None:
        return "–"
    a = abs(v)
    if a >= 1e9:
        return f"${v / 1e9:,.2f}B"
    if a >= 1e6:
        return f"${v / 1e6:,.1f}M"
    return f"${v:,.2f}"


def fq_label(fy: int, fq: int) -> str:
    return f"FY{fy} Q{fq}"


def next_fq(fy: int, fq: int) -> tuple[int, int]:
    return (fy, fq + 1) if fq < 4 else (fy + 1, 1)


# ---------------------------------------------------------------- 미국 동부 시각 (실적발표 장전·장후)

def _us_dst(t: datetime) -> bool:
    """미국 서머타임: 3월 둘째 일요일 02:00 ~ 11월 첫째 일요일 02:00 (현지)."""
    y = t.year
    mar8, nov1 = date(y, 3, 8), date(y, 11, 1)
    start = mar8 + timedelta(days=(6 - mar8.weekday()) % 7)
    end = nov1 + timedelta(days=(6 - nov1.weekday()) % 7)
    s = datetime(start.year, start.month, start.day, 7, tzinfo=timezone.utc)
    e = datetime(end.year, end.month, end.day, 6, tzinfo=timezone.utc)
    return s <= t < e


def eastern(accepted: str) -> Optional[tuple[str, str, str]]:
    """SEC acceptanceDateTime(UTC, 예 2026-08-26T20:21:19.000Z) → (동부 날짜, 'HH:MM', 장전/장중/장후)."""
    if not accepted:
        return None
    try:
        t = datetime.fromisoformat(accepted.replace("Z", "+00:00"))
    except ValueError:
        return None
    if t.tzinfo is None:
        t = t.replace(tzinfo=timezone.utc)
    t = t.astimezone(timezone.utc)
    et = t - timedelta(hours=4 if _us_dst(t) else 5)
    hm = et.strftime("%H:%M")
    session = "장전" if hm < "09:30" else ("장후" if hm >= "16:00" else "장중")
    return et.strftime("%Y-%m-%d"), hm, session


# ---------------------------------------------------------------- SEC 제출 목록

def filings_from_submissions(chunks: list[dict]) -> list[dict]:
    """submissions JSON 의 배열 묶음들(recent + 옛날 파일들) → 서류 목록."""
    out, seen = [], set()
    for c in chunks:
        n = len(c.get("form") or [])
        for i in range(n):
            accn = c["accessionNumber"][i]
            if accn in seen:
                continue
            seen.add(accn)
            out.append({"form": c["form"][i], "accn": accn, "filed": c["filingDate"][i],
                        "report_date": (c.get("reportDate") or [""] * n)[i] or "",
                        "accepted": (c.get("acceptanceDateTime") or [""] * n)[i] or "",
                        "items": (c.get("items") or [""] * n)[i] or ""})
    return out


def earnings_releases(filings: list[dict]) -> list[dict]:
    """8-K 항목 2.02(영업 실적 공표) = 실적 발표. 동부 시각으로 날짜·장전/장후를 붙인다."""
    out = []
    for f in filings:
        if f["form"] != "8-K" or "2.02" not in f["items"].split(","):
            continue
        et = eastern(f["accepted"])
        out.append({"date": et[0] if et else f["filed"], "time": et[1] if et else None,
                    "session": et[2] if et else None, "accn": f["accn"]})
    return sorted(out, key=lambda a: a["date"])


# ---------------------------------------------------------------- XBRL 사실 색인

def index_facts(facts: dict) -> tuple[dict, dict]:
    """companyfacts → (서류 접수번호별 {지표: [(순위, 태그, 값)]}, 접수번호별 (fy, fp))."""
    gaap = (facts.get("facts") or {}).get("us-gaap") or {}
    by_accn: dict[str, dict] = {}
    label: dict[str, tuple] = {}
    for metric, tags in TAGS.items():
        unit = UNITS.get(metric, "USD")
        for rank, tag in enumerate(tags):
            for v in ((gaap.get(tag) or {}).get("units") or {}).get(unit) or []:
                a = v.get("accn")
                if not a or "end" not in v:
                    continue
                by_accn.setdefault(a, {}).setdefault(metric, []).append((rank, tag, v))
                if v.get("fy") and v.get("fp"):
                    label.setdefault(a, (int(v["fy"]), v["fp"]))
    return by_accn, label


def _span_ok(v: dict, end: str, kind: str, start: Optional[str] = None) -> bool:
    if v["end"] != end:
        return False
    s = v.get("start")
    if kind == "instant":
        return s is None
    if not s:
        return False
    if start and s != start:
        return False
    d = _days(s, end)
    return {"q": 80 <= d <= 100, "fy": 350 <= d <= 380, "ytd9": 240 <= d <= 290}[kind]


def _pick(entries: list, end: str, kind: str, tag: Optional[str] = None, start: Optional[str] = None):
    """(순위, 태그, 값) 중 조건에 맞는 가장 앞 순위 하나."""
    best = None
    for rank, t, v in entries or []:
        if tag and t != tag:
            continue
        if _span_ok(v, end, kind, start) and (best is None or rank < best[0]):
            best = (rank, t, v)
    return best


def _nice_ratio(r: float) -> Optional[float]:
    """주식 수 비율이 분할 배수(2·3·5·10·20…)에 가까우면 그 배수. 분할 앞뒤로 발행·희석이 섞여 몇 % 어긋나므로 2배 이상은 10% 까지 봐 준다."""
    for k in NICE_SPLITS:
        tol = 0.04 if k < 2 else 0.10
        if r >= 1.3 and abs(r / k - 1) < tol:
            return float(k)
        if 0 < r <= 0.77 and abs(r * k - 1) < tol:
            return 1 / k
    return None


# ---------------------------------------------------------------- SEC → 발표 단위 줄

def build_reports(filings: list[dict], facts: dict, since: str = "2015-01-01") -> list[dict]:
    """10-Q·10-K 하나 = 분기 하나. 그 서류가 '이번 분기'로 보고한 값만 쓴다(발표 당시 값).

    4분기는 10-K 에 1년 값만 있는 경우가 많아서 '1년 값 − 3분기 보고서의 9개월 누적값'으로 만든다(derived 에 표시).
    """
    by_accn, label = index_facts(facts)
    periodic = sorted((f for f in filings if f["form"] in ("10-Q", "10-K") and f["report_date"]
                       and f["report_date"] >= since), key=lambda f: f["report_date"])
    releases = earnings_releases(filings)
    rows: list[dict] = []
    for f in periodic:
        a, rd = f["accn"], f["report_date"]
        notes = []
        if a in label:
            fy, fp = label[a]
            fq = FP_TO_Q.get(fp)
            if fq is None:
                continue
        elif rows and 80 <= _days(rows[-1]["period_end"], rd) <= 100:
            # 서류는 냈는데 SEC 요약 자료(companyfacts)에 숫자가 아직 안 들어온 경우 (2026-08 XOM 2분기처럼 가끔 있음)
            fy, fq = next_fq(rows[-1]["fy"], rows[-1]["fq"])
            notes.append(f"SEC 요약 자료에 이 {f['form']} 의 숫자가 아직 없음 — 원문(EDGAR)에서 확인 필요")
        else:  # XBRL 이 없는 옛날 서류
            continue
        E = by_accn.get(a, {})
        row = {"fy": fy, "fq": fq, "form": f["form"], "accn": a, "filed": f["filed"], "period_end": rd,
               "period_start": None, "derived": [], "rev_tag": None, "notes": notes}
        for m in VALUE_KEYS:
            hit = _pick(E.get(m), rd, "q")
            row[m] = hit[2]["val"] if hit else None
            if hit:
                row["period_start"] = row["period_start"] or hit[2]["start"]
                if m == "revenue":
                    row["rev_tag"] = hit[1]
        # 매출은 회사가 여러 태그로 싣는 경우가 있다 (XOM: 총수입·기타수익 포함 Revenues vs 판매수입). 후보를 모두 남긴다
        row["rev_alts"] = {t: h[2]["val"] for t in TAGS["revenue"] if (h := _pick(E.get("revenue"), rd, "q", tag=t))}
        if f["form"] == "10-K":
            _fill_q4(row, E, rows, by_accn)
            if not row["rev_alts"]:
                q3 = next((r for r in rows if r["fy"] == row["fy"] and r["fq"] == 3), None)
                for t in TAGS["revenue"]:
                    ann = _pick(E.get("revenue"), rd, "fy", tag=t)
                    ytd = q3 and ann and _pick(by_accn.get(q3["accn"], {}).get("revenue"), q3["period_end"], "ytd9",
                                               tag=t, start=ann[2]["start"])
                    if ann and ytd:
                        row["rev_alts"][t] = ann[2]["val"] - ytd[2]["val"]
        # 발표일: 분기 끝 뒤 ~ 10-Q/10-K 낸 날 사이의 마지막 8-K 2.02 (앞선 '예비 실적'이 아니라 본 발표)
        filed_et = (eastern(f["accepted"]) or (f["filed"],))[0]
        cands = [r for r in releases if rd < r["date"] <= filed_et and _days(rd, r["date"]) <= 120]
        if cands:
            r = cands[-1]
            row.update(announce_date=r["date"], announce_time=r["session"], announce_clock=r["time"],
                       announce_src="SEC 8-K 2.02")
        else:
            row.update(announce_date=None, announce_time=None, announce_clock=None, announce_src=None)
        rows.append(row)
    _fix_labels(rows)
    _split_factors(rows)
    _pending_release(rows, periodic, releases)
    return rows


def _pending_release(rows: list[dict], periodic: list[dict], releases: list[dict]) -> None:
    """실적은 발표(8-K)했는데 10-Q 는 아직인 분기 (은행은 보통 2~3주 늦게 냄) → 숫자 없이 발표 줄만 먼저 만든다."""
    if not rows or not periodic:
        return
    last, last_f = rows[-1], periodic[-1]
    filed_et = (eastern(last_f["accepted"]) or (last_f["filed"],))[0]
    later = [r for r in releases if r["date"] > filed_et and _days(last["period_end"], r["date"]) > 95]
    if not later:
        return
    r = later[0]
    fy, fq = next_fq(last["fy"], last["fq"])
    end = (_d(last["period_end"]) + timedelta(days=91)).isoformat()
    rows.append({"fy": fy, "fq": fq, "form": None, "accn": None, "filed": None, "period_end": end,
                 "period_start": _next_day(last["period_end"]), "derived": [], "rev_tag": None, "rev_alts": {},
                 "notes": ["10-Q 제출 전 — 발표일·조정 EPS 만 있고 SEC 원본 숫자는 10-Q 가 나오면 채워짐 (분기 끝 날짜는 추정)"],
                 **{k: None for k in VALUE_KEYS}, "split_factor": 1.0,
                 "announce_date": r["date"], "announce_time": r["session"], "announce_clock": r["time"],
                 "announce_src": "SEC 8-K 2.02"})


def _fill_q4(row: dict, E: dict, rows: list[dict], by_accn: dict) -> None:
    """10-K 줄의 비어 있는 분기 값을 '1년 − 9개월 누적'(없으면 '1년 − 1~3분기 합')으로 채운다. 같은 태그끼리만 뺀다."""
    rd = row["period_end"]
    prev = [r for r in rows if r["fy"] == row["fy"] and r["fq"] in (1, 2, 3)]
    q3 = next((r for r in prev if r["fq"] == 3), None)
    for m in VALUE_KEYS:
        if row[m] is not None:
            continue
        if m == "diluted_shares":  # 가중평균 주식 수는 더하고 뺄 수 없다 → 1년 값을 4분기 근사로
            ann = _pick(E.get(m), rd, "fy")
            if ann:
                row[m] = ann[2]["val"]
                row["derived"].append(m)
            continue
        for tag in TAGS[m]:
            ann = _pick(E.get(m), rd, "fy", tag=tag)
            if not ann:
                continue
            start = ann[2]["start"]
            val = None
            if q3:
                ytd = _pick(by_accn.get(q3["accn"], {}).get(m), q3["period_end"], "ytd9", tag=tag, start=start)
                if ytd:
                    v9 = ytd[2]["val"]
                    if m == "eps_gaap":  # 9개월과 1년 사이에 주식분할이 있으면 9개월 EPS 를 새 주식 수 기준으로
                        sh_a = _pick(E.get("diluted_shares"), rd, "fy")
                        sh_9 = _pick(by_accn.get(q3["accn"], {}).get("diluted_shares"), q3["period_end"], "ytd9",
                                     start=start)
                        if sh_a and sh_9 and sh_9[2]["val"]:
                            k = _nice_ratio(sh_a[2]["val"] / sh_9[2]["val"])
                            if k:
                                v9 = v9 / k
                    val = ann[2]["val"] - v9
            if val is None and m != "eps_gaap" and len(prev) == 3 \
                    and all(r.get(m) is not None for r in prev) and all(
                        (r["rev_tag"] == tag) if m == "revenue" else True for r in prev):
                val = ann[2]["val"] - sum(r[m] for r in prev)
            if val is None and m == "revenue" and q3:  # 마지막 수단: 3분기 보고서의 9개월 값이 다른 매출 태그일 때
                ytd = _pick(by_accn.get(q3["accn"], {}).get(m), q3["period_end"], "ytd9", start=start)
                if ytd:
                    val = ann[2]["val"] - ytd[2]["val"]
                    row["notes"].append(f"4분기 매출: 1년({tag})과 9개월({ytd[1]}) 태그가 달라 근사")
            if val is not None:
                row[m] = val
                row["derived"].append(m)
                row["period_start"] = row["period_start"] or (q3 and _next_day(q3["period_end"]))
                if m == "revenue":
                    row["rev_tag"] = tag
                break


def _next_day(s: str) -> str:
    return (_d(s) + timedelta(days=1)).isoformat()


def _fix_labels(rows: list[dict]) -> None:
    """회계연도 표기를 그 해를 닫는 10-K 의 표기에 맞춘다 (분기 서류의 표기가 어긋나는 회사 대비). 같은 이름이 둘이면 뒤의 것을 버린다."""
    for i, r in enumerate(rows):
        if r["fq"] == 4:
            continue
        nxt = next((k for k in rows[i + 1:] if k["fq"] == 4 and 0 < _days(r["period_end"], k["period_end"]) <= 370), None)
        if nxt and nxt["fy"] != r["fy"]:
            r["notes"].append(f"회계연도 표기 {r['fy']} → {nxt['fy']} (10-K 기준으로 맞춤)")
            r["fy"] = nxt["fy"]
        if r.get("period_start") is None:
            prv = rows[i - 1] if i else None
            if prv and 80 <= _days(prv["period_end"], r["period_end"]) <= 100:
                r["period_start"] = _next_day(prv["period_end"])
    seen, keep = set(), []
    for r in rows:
        k = (r["fy"], r["fq"])
        if k in seen:
            continue
        seen.add(k)
        keep.append(r)
    rows[:] = keep


def _split_factors(rows: list[dict]) -> None:
    """발표 당시 희석 주식 수가 한 분기 사이에 2배·10배처럼 딱 떨어지게 뛰면 주식분할. 그 이전 줄의 EPS 를 지금 기준으로 나눌 배수."""
    def shares(r):  # 주식 수가 없으면(GOOGL 처럼 주식 종류별로만 싣는 회사) 순이익 ÷ EPS 로 짐작
        if r.get("diluted_shares"):
            return r["diluted_shares"]
        ni, eps = r.get("net_income"), r.get("eps_gaap")
        if ni and eps and abs(eps) >= 0.05 and ni / eps > 0:
            return ni / eps
        return None

    splits = []
    for i in range(1, len(rows)):
        a, b = shares(rows[i - 1]), shares(rows[i])
        if a and b:
            k = _nice_ratio(b / a)
            if k:
                splits.append((i, k))
    for i, r in enumerate(rows):
        f = 1.0
        for j, k in splits:
            if j > i:
                f *= k
        r["split_factor"] = f
        if f != 1:
            r["notes"].append(f"뒤에 주식분할 {f:g}배 → EPS 를 지금 주식 수 기준으로 나눠 봄")


# ---------------------------------------------------------------- Alpha Vantage 응답 읽기

def av_earnings(js: Optional[dict]) -> list[dict]:
    out = []
    for q in (js or {}).get("quarterlyEarnings") or []:
        if not q.get("fiscalDateEnding"):
            continue
        out.append({"fde": q["fiscalDateEnding"], "reported_date": q.get("reportedDate") or None,
                    "eps_adj": _f(q.get("reportedEPS")), "eps_est": _f(q.get("estimatedEPS")),
                    "time": {"pre-market": "장전", "post-market": "장후"}.get(q.get("reportTime") or "")})
    return out


def av_estimates(js: Optional[dict]) -> list[dict]:
    out = []
    for e in (js or {}).get("estimates") or []:
        if e.get("horizon") != "fiscal quarter" or not e.get("date"):
            continue
        en, rn = _i(e.get("eps_estimate_analyst_count")), _i(e.get("revenue_estimate_analyst_count"))
        out.append({"date": e["date"],
                    "eps_est": _f(e.get("eps_estimate_average")) if en else None, "eps_n": en or None,
                    "rev_est": _f(e.get("revenue_estimate_average")) if rn else None, "rev_n": rn or None})
    return out


def av_income(js: Optional[dict]) -> list[dict]:
    out = []
    for q in (js or {}).get("quarterlyReports") or []:
        if q.get("fiscalDateEnding"):
            out.append({"fde": q["fiscalDateEnding"], "revenue": _f(q.get("totalRevenue")),
                        "net_income": _f(q.get("netIncome")), "op_income": _f(q.get("operatingIncome"))})
    return out


def av_calendar(text: Optional[str]) -> list[dict]:
    """EARNINGS_CALENDAR 는 CSV (symbol,name,reportDate,fiscalDateEnding,estimate,currency,timeOfTheDay)."""
    out = []
    for r in csv.DictReader(io.StringIO(text or "")):
        if r.get("symbol") and r.get("reportDate"):
            out.append({"symbol": r["symbol"].upper(), "report_date": r["reportDate"], "fde": r.get("fiscalDateEnding"),
                        "eps_est": _f(r.get("estimate")),
                        "time": {"pre-market": "장전", "post-market": "장후"}.get((r.get("timeOfTheDay") or "").strip())})
    return out


def _nearest(items: list[dict], key: str, end: str, tol: int = 20) -> Optional[dict]:
    best = None
    for it in items:
        try:
            d = abs(_days(it[key], end))
        except (ValueError, TypeError, KeyError):
            continue
        if d <= tol and (best is None or d < best[0]):
            best = (d, it)
    return best[1] if best else None


# ---------------------------------------------------------------- 합치기 + 검증

def merge(rows: list[dict], earnings: list[dict], estimates: list[dict], income: list[dict],
          calendar: list[dict], symbol: str, upcoming_n: int = 2) -> tuple[list[dict], list[dict]]:
    """SEC 줄(발표)에 Alpha Vantage 의 조정 EPS·컨센서스·대조 값을 붙이고, 다음 분기(예정) 줄을 만든다."""
    _prefer_revenue_tag(rows, income)
    for r in rows:
        e = _nearest(earnings, "fde", r["period_end"])
        est = _nearest(estimates, "date", r["period_end"])
        inc = _nearest(income, "fde", r["period_end"])
        r["eps_adj"] = e["eps_adj"] if e else None
        r["eps_est"] = e["eps_est"] if e else None
        if r["eps_est"] is None and est and r.get("split_factor", 1) == 1:
            r["eps_est"] = est["eps_est"]  # 추정치 표의 옛 EPS 는 분할 전 기준일 수 있어 분할이 없을 때만
        r["eps_est_n"] = est["eps_n"] if est else None
        r["rev_est"] = est["rev_est"] if est else None
        r["rev_est_n"] = est["rev_n"] if est else None
        r["av_date"] = e["reported_date"] if e else None
        if e and e["time"]:
            r["announce_time"] = e["time"]  # 회사 공지 기준 장전·장후 (8-K 제출 시각은 조금 늦을 수 있음)
        if not r.get("announce_date"):
            if e and e["reported_date"]:
                r.update(announce_date=e["reported_date"], announce_src="Alpha Vantage")
            else:
                r.update(announce_date=None, announce_src=None)
        r["prov"] = None
        if r.get("revenue") is None and inc and inc.get("revenue"):  # SEC 원본이 아직 없으면 AV 값을 임시로 (따로 표시)
            r["prov"] = {k: inc.get(k) for k in ("revenue", "op_income", "net_income")}
            r.setdefault("notes", []).append("매출·영업이익·순이익은 Alpha Vantage 재무제표 임시값 (SEC 원본이 들어오면 바뀜)")
        r["checks"], r["verdict"] = _checks(r, inc)
    upcoming = []
    if rows:
        last = rows[-1]
        fy, fq = last["fy"], last["fq"]
        future = sorted((x for x in estimates if _days(last["period_end"], x["date"]) > 45), key=lambda x: x["date"])
        # 달력에서 이미 발표 줄이 있는 분기(분기 끝이 가까운 것)는 뺀다
        cal = [c for c in calendar if c["symbol"] == symbol.upper() and c.get("fde")
               and _days(last["period_end"], c["fde"]) > 45]
        for x in future[:upcoming_n]:
            fy, fq = next_fq(fy, fq)
            c = _nearest(cal, "fde", x["date"], tol=25)
            upcoming.append({"fy": fy, "fq": fq, "status": "예정", "period_end": x["date"], "period_start": None,
                             "announce_date": c["report_date"] if c else None,
                             "announce_time": c["time"] if c else None,
                             "announce_src": "Alpha Vantage 예정" if c else None,
                             "eps_est": x["eps_est"], "eps_est_n": x["eps_n"],
                             "rev_est": x["rev_est"], "rev_est_n": x["rev_n"]})
        if not future and cal:  # 추정치 표가 아직 없으면 달력만으로 한 줄
            c = min(cal, key=lambda c: c["report_date"])
            fy, fq = next_fq(fy, fq)
            upcoming.append({"fy": fy, "fq": fq, "status": "예정", "period_end": c["fde"], "period_start": None,
                             "announce_date": c["report_date"], "announce_time": c["time"],
                             "announce_src": "Alpha Vantage 예정", "eps_est": c["eps_est"], "eps_est_n": None,
                             "rev_est": None, "rev_est_n": None})
    return rows, upcoming


def _prefer_revenue_tag(rows: list[dict], income: list[dict]) -> None:
    """매출 태그가 여럿이면, 여러 분기에서 Alpha Vantage 재무제표(자료 회사의 표준 매출)와 0.5% 안으로 맞는 태그를
    회사 전체에 쓴다 — 컨센서스·서프라이즈가 같은 기준으로 계산되도록 (XOM: 판매수입 기준)."""
    votes: dict[str, int] = {}
    for r in rows:
        alts, inc = r.get("rev_alts") or {}, _nearest(income, "fde", r["period_end"])
        if len(alts) < 2 or not inc or not inc.get("revenue"):
            continue
        tag, val = min(alts.items(), key=lambda kv: abs(kv[1] / inc["revenue"] - 1))
        if abs(val / inc["revenue"] - 1) <= 0.005:
            votes[tag] = votes.get(tag, 0) + 1
    if not votes:
        return
    best = max(votes, key=votes.get)
    for r in rows:
        alts = r.get("rev_alts") or {}
        if best in alts and r.get("rev_tag") != best:
            r["revenue"], r["rev_tag"] = alts[best], best
            r.setdefault("notes", []).append(f"매출은 {best} 기준 (자료 회사 표준 매출과 같은 태그라서)")


def _checks(r: dict, inc: Optional[dict]) -> tuple[list[dict], str]:
    """한 줄의 검증. hard = 틀렸을 가능성이 큰 것(숫자끼리 안 맞음)."""
    out = []

    def add(name, ok, note, hard=False):
        out.append({"name": name, "ok": bool(ok), "note": note, "hard": hard})

    rev, ni = r.get("revenue"), r.get("net_income")
    # ① 다른 출처(Alpha Vantage 재무제표)와 같은가
    av_ok = []
    if inc:
        for m in ("revenue", "net_income"):
            ours, theirs = r.get(m), inc.get(m)
            if ours is not None and theirs:
                gap = ours / theirs - 1
                ok = abs(gap) <= 0.01
                av_ok.append(ok)
                add(f"{LABEL[m]} · Alpha Vantage 재무제표", ok, f"SEC {money(ours)} / AV {money(theirs)} ({gap:+.1%})")
    # ② 컨센서스와 너무 멀지 않은가 (태그를 잘못 골랐을 때 잡힘)
    if rev and r.get("rev_est"):
        gap = rev / r["rev_est"] - 1
        add("매출 · 컨센서스와의 거리", abs(gap) <= 0.15, f"컨센서스 대비 {gap:+.1%}", hard=abs(gap) > 0.25)
    # ③ EPS × 주식 수 ≈ 순이익 (회사 안에서 숫자끼리 맞는가)
    eps, sh = r.get("eps_gaap"), r.get("diluted_shares")
    if eps is not None and sh and ni and "eps_gaap" not in r.get("derived", []) and abs(ni) > 1e6:
        gap = eps * sh / ni - 1
        add("EPS × 주식 수 = 순이익", abs(gap) <= 0.05, f"{gap:+.1%} (우선주 배당·소수주주 몫만큼은 차이 날 수 있음)",
            hard=abs(gap) > 0.15)
    # ④ 이익이 매출보다 클 수 없다
    for m in ("gross_profit", "op_income"):
        if r.get(m) is not None and rev:
            add(f"{LABEL[m]} ≤ 매출", r[m] <= rev * 1.001, f"{money(r[m])} / {money(rev)}", hard=r[m] > rev * 1.001)
    # ⑤ 발표일 두 출처
    if r.get("announce_src") == "SEC 8-K 2.02" and r.get("av_date"):
        d = abs(_days(r["announce_date"], r["av_date"]))
        add("실적발표일 · SEC 와 Alpha Vantage", d <= 1, f"SEC {r['announce_date']} / AV {r['av_date']}")
    if any(c["hard"] and not c["ok"] for c in out):
        verdict = "확인 필요"
    elif av_ok and all(av_ok):
        verdict = "두 출처 일치"
    elif av_ok:
        near = next((c for c in out if c["name"].startswith("매출 · 컨센서스")), None)
        verdict = "정의 차이" if (near is None or near["ok"]) else "확인 필요"
    else:
        verdict = "대조 전"
    return out, verdict


# ---------------------------------------------------------------- 저장 (DB)

SEC_COLS = ("period_start", "period_end", "announce_date", "announce_time", "announce_src", "form", "accn", "filed",
            "revenue", "gross_profit", "op_income", "net_income", "eps_gaap", "diluted_shares", "split_factor",
            "derived", "rev_tag", "notes", "rev_alts")
AV_COLS = ("announce_date", "announce_time", "announce_src", "eps_adj", "eps_est", "eps_est_n", "rev_est", "rev_est_n",
           "checks", "verdict")


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def save_sec_rows(conn, ticker: str, rows: list[dict]) -> None:
    ticker = ticker.upper()
    for r in rows:
        vals = {k: r.get(k) for k in SEC_COLS}
        vals["derived"] = ",".join(r.get("derived") or []) or None
        vals["notes"] = " / ".join(r.get("notes") or []) or None
        vals["rev_alts"] = json.dumps(r.get("rev_alts") or {}) if r.get("rev_alts") else None
        cols = ", ".join(("ticker", "fy", "fq", "status", *SEC_COLS, "updated_at"))
        qs = ", ".join("?" * (len(SEC_COLS) + 5))
        upd = ", ".join(f"{k} = excluded.{k}" for k in (*SEC_COLS, "status", "updated_at"))
        conn.execute(f"INSERT INTO fin_reports ({cols}) VALUES ({qs}) ON CONFLICT(ticker, fy, fq) DO UPDATE SET {upd}",
                     (ticker, r["fy"], r["fq"], "발표", *vals.values(), _now()))
    # 이번에 다시 만든 목록에 없는 '발표' 줄(옛 계산의 잘못된 이름 등)은 지운다
    keep = {(r["fy"], r["fq"]) for r in rows}
    for fy, fq in conn.execute("SELECT fy, fq FROM fin_reports WHERE ticker = ? AND status = '발표'", (ticker,)).fetchall():
        if (fy, fq) not in keep:
            conn.execute("DELETE FROM fin_reports WHERE ticker = ? AND fy = ? AND fq = ?", (ticker, fy, fq))


def _cache(conn, ticker: str, fn: str):
    r = conn.execute("SELECT body, fetched_at FROM fin_av_cache WHERE ticker = ? AND fn = ?", (ticker, fn)).fetchone()
    if not r:
        return None, None
    return r[0], r[1]


def load_sec_rows(conn, ticker: str) -> list[dict]:
    cur = conn.execute("SELECT * FROM fin_reports WHERE ticker = ? AND status = '발표' ORDER BY period_end", (ticker,))
    names = [d[0] for d in cur.description]
    rows = []
    for t in cur.fetchall():
        r = dict(zip(names, t))
        r["derived"] = (r["derived"] or "").split(",") if r["derived"] else []
        r["notes"] = r["notes"].split(" / ") if r.get("notes") else []
        try:
            r["rev_alts"] = json.loads(r["rev_alts"]) if r.get("rev_alts") else {}
        except ValueError:
            r["rev_alts"] = {}
        if r["announce_src"] != "SEC 8-K 2.02":  # 전에 Alpha Vantage 로 채운 값은 다시 계산
            r["announce_date"] = r["announce_time"] = r["announce_src"] = None
        rows.append(r)
    return rows


def apply_av(conn, ticker: str) -> dict:
    """저장된 SEC 줄 + 보관해 둔 Alpha Vantage 응답 → 합친 결과를 fin_reports 에 다시 쓴다 (네트워크 안 씀)."""
    ticker = ticker.upper()
    rows = load_sec_rows(conn, ticker)
    parsed = {}
    for fn in ("EARNINGS", "EARNINGS_ESTIMATES", "INCOME_STATEMENT"):
        body, _ = _cache(conn, ticker, fn)
        try:
            parsed[fn] = json.loads(body) if body else None
        except ValueError:
            parsed[fn] = None
    cal_body, _ = _cache(conn, "*", "EARNINGS_CALENDAR")
    rows, upcoming = merge(rows, av_earnings(parsed["EARNINGS"]), av_estimates(parsed["EARNINGS_ESTIMATES"]),
                           av_income(parsed["INCOME_STATEMENT"]), av_calendar(cal_body), ticker)
    for r in rows:
        conn.execute("UPDATE fin_reports SET announce_date = ?, announce_time = ?, announce_src = ?, eps_adj = ?, "
                     "eps_est = ?, eps_est_n = ?, rev_est = ?, rev_est_n = ?, checks = ?, verdict = ?, revenue = ?, "
                     "rev_tag = ?, derived = ?, notes = ?, prov = ?, updated_at = ? WHERE ticker = ? AND fy = ? AND fq = ?",
                     (r.get("announce_date"), r.get("announce_time"), r.get("announce_src"), r.get("eps_adj"),
                      r.get("eps_est"), r.get("eps_est_n"), r.get("rev_est"), r.get("rev_est_n"),
                      json.dumps(r.get("checks") or [], ensure_ascii=False), r.get("verdict"), r.get("revenue"),
                      r.get("rev_tag"), ",".join(r.get("derived") or []) or None,
                      " / ".join(dict.fromkeys(r.get("notes") or [])) or None,
                      json.dumps(r["prov"]) if r.get("prov") else None, _now(), ticker, r["fy"], r["fq"]))
    conn.execute("DELETE FROM fin_reports WHERE ticker = ? AND status = '예정'", (ticker,))
    for u in upcoming:
        conn.execute("INSERT OR IGNORE INTO fin_reports (ticker, fy, fq, status, period_end, announce_date, announce_time, "
                     "announce_src, eps_est, eps_est_n, rev_est, rev_est_n, verdict, updated_at) "
                     "VALUES (?, ?, ?, '예정', ?, ?, ?, ?, ?, ?, ?, ?, NULL, ?)",
                     (ticker, u["fy"], u["fq"], u["period_end"], u["announce_date"], u["announce_time"],
                      u["announce_src"], u["eps_est"], u["eps_est_n"], u["rev_est"], u["rev_est_n"], _now()))
    return {"rows": len(rows), "upcoming": len(upcoming),
            "verdicts": {v: sum(1 for r in rows if r.get("verdict") == v) for v in {r.get("verdict") for r in rows}}}


# ---------------------------------------------------------------- Alpha Vantage 받을 순서 (무료 키 하루 25번)

AV_FNS = ("EARNINGS", "EARNINGS_ESTIMATES", "INCOME_STATEMENT")


def av_plan(conn, tickers: list[str], today: Optional[str] = None) -> list[tuple[int, str, str]]:
    """(우선순위, 티커, 함수) 목록. 숫자가 작을수록 먼저.

    0 오늘 달력 · 1 처음 받는 회사의 EARNINGS · 2 새 실적이 나온 뒤 EARNINGS · 3 처음 EARNINGS_ESTIMATES
    · 4 새 실적 뒤 대조용 재무제표 · 5 처음 대조용 재무제표 · 6 7일 지난 컨센서스
    같은 날 이미 받은 것은 다시 받지 않는다.
    """
    today = today or date.today().isoformat()
    tasks = []
    _, cal_at = _cache(conn, "*", "EARNINGS_CALENDAR")
    if not cal_at or cal_at[:10] < today:
        tasks.append((0, "*", "EARNINGS_CALENDAR"))
    for t in tickers:
        t = t.upper()
        last = conn.execute("SELECT MAX(announce_date), MAX(period_end) FROM fin_reports WHERE ticker = ? AND status = '발표'",
                            (t,)).fetchone()
        last_ann, last_end = (last or (None, None))
        at = {fn: (_cache(conn, t, fn)[1] or "") for fn in AV_FNS}

        def has_period(fn):
            body, _ = _cache(conn, t, fn)
            if not body or not last_end:
                return False
            try:
                js = json.loads(body)
            except ValueError:
                return False
            items = av_earnings(js) if fn == "EARNINGS" else av_income(js)
            return _nearest(items, "fde", last_end) is not None

        for fn, first, after_new in (("EARNINGS", 1, 2), ("EARNINGS_ESTIMATES", 3, 6), ("INCOME_STATEMENT", 5, 4)):
            got = at[fn]
            if got[:10] == today:
                continue
            if not got:
                tasks.append((first, t, fn))
            elif fn != "EARNINGS_ESTIMATES" and last_ann and got[:10] <= last_ann:
                tasks.append((after_new, t, fn))
            elif fn != "EARNINGS_ESTIMATES" and last_end and not has_period(fn) and _days(last_end, today) <= 60:
                tasks.append((after_new, t, fn))  # AV 에 아직 새 분기가 안 들어왔으면 하루 한 번 다시
            elif fn == "EARNINGS_ESTIMATES" and (_days(got[:10], today) >= 7 or (last_ann and got[:10] <= last_ann)):
                tasks.append((after_new, t, fn))
    return sorted(tasks)
