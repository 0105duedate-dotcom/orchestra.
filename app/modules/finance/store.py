"""금융 모듈 저장·조회 로직 (6b 분기 궤적 · 6c 섹터 상대강도 · 6d 관계 그래프 · 상태).

지켜야 할 규칙
- 관계(fin_edges)는 누가 올려도 '후보'로만 생긴다. 채택·기각은 decide_edge() 하나뿐이고 화면 버튼에서만 부른다.
  결정에는 근거가 반드시 있어야 하고, 병철의 결정 note(stage=금융)로 남는다.
- '공시' 신뢰도로 올리려면 출처 링크가 있어야 한다. 근거가 없으면 '추정'.
- 혁신 강도 가중치를 바꿀 때도 근거를 적어야 하고, 병철의 결정 note 로 남는다.
"""
import json
import statistics
from datetime import date
from typing import Optional

from app.core import authors, memory
from app.core.db import get_conn
from app.modules.finance import analysis
from app.modules.finance.collect import FinanceError, config, source_status

STAGE = "금융"
EDGE_KINDS = ("공급", "경쟁", "파트너", "합작", "투자")
DIRECTED_KINDS = ("공급", "투자")          # 화살표 = 물건·돈이 흐르는 쪽. 나머지는 방향 없는 관계
EDGE_DECISIONS = ("채택", "기각")
METRIC_LABEL = {
    "revenue": "매출", "gross_profit": "매출총이익", "op_income": "영업이익", "net_income": "순이익",
    "rnd": "연구개발비", "capex": "설비투자(CAPEX)", "ocf": "영업현금흐름", "inventory": "재고",
}
# 빈칸 메우기(v26): 회사가 합계 줄을 따로 적지 않을 때 company_quarters 가 구성 항목으로 메우고, 어떻게 메웠는지 notes 에 적는다
FILL_NOTE = {
    "gross_profit": "매출총이익 = 매출 − 매출원가 (회사가 매출총이익을 따로 적지 않아 계산한 값)",
    "sga": "판관비 = 판매·마케팅비 + 일반관리비 (회사가 합계를 따로 적지 않아 더한 값 — 물류·기술 비용처럼 회사가 따로 적는 줄은 들어 있지 않음)",
    "da": "감가상각 = 유형자산 감가상각 + 무형자산 상각 (현금흐름표 합계가 SEC 표준 태그에 없어 주석 값을 더함 — 리스 자산 상각 등이 빠져 "
          "실제보다 작을 수 있고, EBITDA·EV/EBITDA 도 그만큼 근사)",
    "da_dep": "감가상각 = 유형자산 감가상각 (무형자산 상각은 분기 값이 공시된 분기에만 더함 — 실제보다 작을 수 있고, EBITDA·EV/EBITDA 도 근사)",
    "rnd": "연구개발비 = Alpha Vantage 재무제표 값 (SEC 표준 자료에 연구개발비가 없음 — 아마존의 '기술·인프라 비용'처럼 "
           "연구개발보다 넓은 항목일 수 있음)",
    "nil": "자사주 매입·배당: 회사가 0 으로 공시한 뒤 서류에서 줄을 없앤 분기는 0 으로 이어 적음 (추정)",
    "prospectus": "상장 직후 첫 10-Q 전이라 투자설명서(424B4) 분기 표의 값(미감사)을 씀 — config/prospectus_quarters, 10-Q 가 나오면 SEC 값으로 바뀜 (v69.4)",
}
BLANK_LABEL = {"gross_profit": "매출총이익", "op_income": "영업이익", "rnd": "연구개발비", "sga": "판관비", "da": "감가상각",
               "capex": "설비투자", "ocf": "영업현금흐름", "sbc": "주식보상", "buyback": "자사주 매입", "dividends": "배당",
               "cash": "현금", "debt": "장기부채", "inventory": "재고", "receivables": "매출채권"}
DEFAULT_WEIGHTS = {"rnd_growth": 0.4, "capex_growth": 0.3, "rnd_intensity": 0.3}
WEIGHT_LABEL = {"rnd_growth": "연구개발비 증가율", "capex_growth": "설비투자 증가율", "rnd_intensity": "매출 대비 연구개발비"}


def _clean(s: Optional[str]) -> Optional[str]:
    s = (s or "").strip()
    return s or None


def _q(sql: str, params=()) -> list[dict]:
    conn = get_conn()
    try:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]
    finally:
        conn.close()


def get_setting(key: str, default=None):
    rows = _q("SELECT value FROM fin_settings WHERE key = ?", (key,))
    return json.loads(rows[0]["value"]) if rows else default


def set_setting(key: str, value) -> None:
    conn = get_conn()
    try:
        with conn:
            conn.execute("INSERT INTO fin_settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET "
                         "value = excluded.value, updated_at = datetime('now', 'localtime')",
                         (key, json.dumps(value, ensure_ascii=False)))
    finally:
        conn.close()


# ---------------------------------------------------------------- 상태

def status() -> dict:
    counts = _q("""SELECT
        (SELECT COUNT(*) FROM fin_series WHERE kind = 'macro') AS macro,
        (SELECT COUNT(*) FROM fin_series WHERE kind = 'price') AS prices,
        (SELECT COUNT(*) FROM fin_companies) AS companies,
        (SELECT COUNT(*) FROM fin_quarters) AS quarters,
        (SELECT COUNT(*) FROM fin_edges WHERE status = '후보') AS edge_candidates,
        (SELECT COUNT(*) FROM fin_edges WHERE status = '채택') AS edges_adopted,
        (SELECT COUNT(*) FROM fin_guidance) AS guidance,
        (SELECT COUNT(*) FROM fin_views) AS views,
        (SELECT COUNT(*) FROM fin_reports WHERE status = '발표') AS reports,
        (SELECT COUNT(*) FROM fin_reports WHERE status = '발표' AND verdict = '두 출처 일치') AS reports_ok,
        (SELECT COUNT(*) FROM fin_reports WHERE status = '발표' AND verdict = '확인 필요') AS reports_check,
        (SELECT COUNT(DISTINCT ticker) FROM fin_estimates WHERE eps_avg IS NOT NULL OR rev_avg IS NOT NULL) AS estimates_companies,
        (SELECT COUNT(*) FROM fin_edge_research) AS edge_research,
        (SELECT MAX(date) FROM fin_obs o JOIN fin_series s USING(series_id) WHERE s.kind='macro') AS macro_latest,
        (SELECT MAX(date) FROM fin_obs o JOIN fin_series s USING(series_id) WHERE s.kind='price') AS price_latest
    """)[0]
    from app.modules.finance.collect import av_budget
    try:
        b = av_budget()
    except FinanceError:
        b = {}
    idx = get_setting("index_members") or {}
    return {"counts": counts, "last_refresh": get_setting("last_refresh"), "sources": source_status(),
            "consensus": {"has_key": b.get("has_key"), "used_today": b.get("used"), "limit": b.get("limit"),
                          "blocked": b.get("blocked")},
            "index_as_of": idx.get("as_of")}


def index_of(ticker: str) -> list[str]:
    """S&P 500·나스닥 100 편입 여부 (위키백과 목록, 30일마다 갱신)."""
    idx = get_setting("index_members") or {}
    t = ticker.upper().replace(".", "-")
    return [k for k in ("S&P500", "NDX100") if t in (idx.get(k) or [])]


FYE_MONTH = {f"{m:02d}": f"{m}월" for m in range(1, 13)}


def _fye_label(fye: Optional[str]) -> Optional[str]:
    """SEC fiscalYearEnd 'MMDD' → '1월 말' (52·53주 회계연도는 그 근처 날짜에 끝남)."""
    if not fye or len(fye) != 4:
        return None
    m, d = fye[:2], int(fye[2:])
    return f"{FYE_MONTH.get(m, m)} {'말' if d >= 25 else ('초' if d <= 7 else str(d) + '일')}"


# ---------------------------------------------------------------- 시계열 (6a)

def list_series(kind: Optional[str] = None) -> list[dict]:
    sql = ("SELECT s.*, COUNT(o.date) AS n, MIN(o.date) AS first, MAX(o.date) AS last "
           "FROM fin_series s LEFT JOIN fin_obs o USING(series_id)")
    params = []
    if kind:
        sql += " WHERE s.kind = ?"
        params.append(kind)
    rows = _q(sql + " GROUP BY s.series_id ORDER BY s.kind, s.series_id", params)
    for r in rows:
        r["auto_mode"] = analysis.suggest_mode(r.get("unit"))
    return rows


def series_values(series_id: str) -> list[tuple[str, float]]:
    return [(r["date"], r["value"]) for r in
            _q("SELECT date, value FROM fin_obs WHERE series_id = ? ORDER BY date", (series_id,))]


def _series_name(series_id: str) -> str:
    r = _q("SELECT name FROM fin_series WHERE series_id = ?", (series_id,))
    if not r:
        raise FinanceError(f"{series_id}: 아직 받은 적이 없는 지표입니다. [새로 받기]를 먼저 눌러 주세요.")
    return r[0]["name"]


def _series_unit(series_id: str) -> Optional[str]:
    rows = _q("SELECT unit FROM fin_series WHERE series_id = ?", (series_id,))
    return rows[0]["unit"] if rows else None


def resolve_mode(series_id: str, mode: str) -> str:
    """mode='auto' 면 지표 단위에 맞는 변환 (analysis.suggest_mode)."""
    if mode == "auto":
        return analysis.suggest_mode(_series_unit(series_id))
    if mode not in analysis.MODES:
        raise FinanceError(f"변환은 auto 또는 {list(analysis.MODES)} 중 하나")
    return mode


def macro_pair(a: str, b: str, mode: str = "yoy", max_lag: int = 12, since: Optional[str] = None,
               mode_b: Optional[str] = None) -> dict:
    """mode 는 A 의 변환, mode_b 는 B 의 변환(없으면 mode 와 같게). 'auto' = 지표에 맞게."""
    if a == b:
        raise FinanceError("서로 다른 두 지표를 골라 주세요.")
    ma, mb = resolve_mode(a, mode), resolve_mode(b, mode_b or mode)
    rep = analysis.pair_report(series_values(a), series_values(b), ma, max(1, min(max_lag, 24)), since, mb)
    ua, ub = _series_unit(a), _series_unit(b)
    rep.update(a={"id": a, "name": _series_name(a), "unit": ua, "mode": ma, "axis": analysis.axis_label(ma, ua)},
               b={"id": b, "name": _series_name(b), "unit": ub, "mode": mb, "axis": analysis.axis_label(mb, ub)})
    return rep


def macro_matrix(mode: str = "yoy", since: Optional[str] = None) -> list[dict]:
    """모든 거시 지표 쌍의 '가장 강한 시차'. 앞서는 쪽을 A 로 맞춰서 돌려준다. mode='auto' 면 지표마다 알맞게."""
    ids = [s["series_id"] for s in list_series("macro")]
    data = {i: analysis.transform(series_values(i), resolve_mode(i, mode)) for i in ids}
    if since:
        data = {i: [r for r in v if r[0] >= since] for i, v in data.items()}
    names = {s["series_id"]: s["name"] for s in list_series("macro")}
    out = []
    for i, a in enumerate(ids):
        for b in ids[i + 1:]:
            best = analysis.cross_corr(data[a], data[b], 12)["best"]
            if not best:
                continue
            lead, lag_ = (a, b) if best["lag"] >= 0 else (b, a)
            out.append({"lead": lead, "lead_name": names[lead], "follow": lag_, "follow_name": names[lag_],
                        "months": abs(best["lag"]), "r": best["r"], "n": best["n"], "n_eff": best["n_eff"],
                        "threshold": best["threshold"], "significant": best["significant"],
                        "verdict": best["verdict"], "passed": best["passed"],
                        "failed": [g["name"] for g in best["gates"] if not g["ok"]]})
    rank = {"뚜렷함": 0, "약함": 1, "우연일 수 있음": 2}
    out.sort(key=lambda r: (rank[r["verdict"]], -r["passed"], -abs(r["r"])))
    return out


# ---------------------------------------------------------------- 미국 주요 지수 (금융 탭 맨 위)

def index_quotes(spark_days: int = 60) -> dict:
    """지수마다 최근 종가, 전일 대비, 1개월(약 21거래일) 대비, 연초 대비(지난해 마지막 거래일 종가 기준), 최근 60거래일 선."""
    from app.modules.finance.collect import index_list
    out = []
    for ix in index_list():
        rows = _q("SELECT date, value FROM fin_daily WHERE series_id = ? ORDER BY date", (ix["id"],))
        item = {"id": ix["id"], "name": ix["name"], "proxy": ix.get("proxy"), "symbol": ix.get("symbol"),
                "source": "FRED" if ix.get("source") == "fred" else (ix.get("symbol") or ix["id"]) + " ETF"}
        if rows and ix.get("source") == "fred" and ix.get("candle"):
            rows, est = _fill_lag_from_etf(rows, ix["candle"])
            if est:
                item.update(estimated=est, fred_date=est and rows[-len(est) - 1]["date"],
                            estimate_note=f"FRED 가 {rows[-len(est) - 1]['date'][5:].replace('-', '/')} 까지만 올려서, "
                                          f"그 뒤 {len(est)}거래일은 {ix['candle'].upper()} ETF 종가 등락률로 이어 붙인 추정치 "
                                          f"(FRED 가 올리면 진짜 종가로 바뀜)")
        if rows:
            last = rows[-1]
            prev = rows[-2] if len(rows) > 1 else None
            month = rows[-22] if len(rows) > 21 else None
            ybase = [r for r in rows if r["date"][:4] < last["date"][:4]]
            pct = lambda a, b: round((a / b - 1) * 100, 2) if b else None
            item.update(date=last["date"], close=last["value"],
                        change=round(last["value"] - prev["value"], 2) if prev else None,
                        change_pct=pct(last["value"], prev["value"]) if prev else None,
                        month_pct=pct(last["value"], month["value"]) if month else None,
                        ytd_pct=pct(last["value"], ybase[-1]["value"]) if ybase else None,
                        spark=[r["value"] for r in rows[-spark_days:]])
        out.append(item)
    meta = get_setting("indices_at") or {}
    return {"indices": out, "fetched_at": meta.get("at"), "errors": meta.get("errors") or []}


LAG_FILL_MAX = 7   # FRED 가 이보다 더 늦으면(거래일) 메우지 않는다 — 그땐 출처 자체가 멈춘 것이라 추정이 길어지면 안 됨


def _fill_lag_from_etf(rows: list[dict], etf: str) -> tuple[list[dict], list[str]]:
    """FRED 지수 종가가 늦게 올라온 날들을, 그 지수를 따라가는 ETF 일봉(토스, fin_ohlc) 종가의 등락률로 메운다.

    왜: FRED 는 지수마다 올리는 때가 다르다(S&P 500 은 S&P 사 자료라 하루~이틀 늦는 일이 잦고, 나스닥도 가끔 늦음).
    그래서 맨 위 칸이 지수마다 다른 날짜에 머물렀다(2026-10-25: 나스닥·다우 10/23, S&P 500 10/21).
    방법: FRED 마지막 날 지수 값 × (그 뒤 ETF 종가 ÷ FRED 마지막 날 ETF 종가). 저장하지 않고 보여 줄 때만 계산하므로
    FRED 가 진짜 값을 올리면 저절로 그 값으로 바뀐다. 오차는 ETF 의 추적 오차(보통 0.05% 안팎)와, 배당락 날의 배당만큼(SPY 분기 약 0.3%).
    → (메운 rows, 추정한 날짜들)"""
    last = rows[-1]["date"]
    bars = _q("SELECT date, close FROM fin_ohlc WHERE symbol = ? AND date >= ? ORDER BY date", (etf.upper(), last))
    if len(bars) < 2 or bars[0]["date"] != last or not bars[0]["close"]:
        return rows, []
    later = bars[1:]
    if len(later) > LAG_FILL_MAX:
        return rows, []
    base_v, base_c = rows[-1]["value"], bars[0]["close"]
    filled = [{"date": b["date"], "value": round(base_v * b["close"] / base_c, 2)} for b in later if b["close"]]
    return rows + filled, [f["date"] for f in filled]


# ---------------------------------------------------------------- 분기 궤적 (6b)

def list_companies() -> list[dict]:
    rows = _q("""SELECT c.*, (SELECT MAX(period_end) FROM fin_quarters q WHERE q.ticker = c.ticker) AS latest,
                 (SELECT COUNT(*) FROM fin_guidance g WHERE g.ticker = c.ticker) AS guidance,
                 (SELECT MIN(announce_date) FROM fin_estimates e WHERE e.ticker = c.ticker AND e.horizon = '분기'
                    AND e.announce_date >= date('now', 'localtime')) AS next_announce,
                 (SELECT COUNT(*) FROM fin_reports r WHERE r.ticker = c.ticker AND r.verdict = '확인 필요') AS to_check
                 FROM fin_companies c ORDER BY c.sector, c.ticker""")
    sectors = config().get("sectors", {})
    for r in rows:
        r["sector_name"] = sectors.get(r["sector"] or "", "")
        r["indexes"] = index_of(r["ticker"])
        r["fye_label"] = _fye_label(r.get("fye"))
    return rows


def watch_tickers() -> list[dict]:
    """자동 새로 받기 대상: config 목록 + 화면에서 추가한 회사."""
    seen, out = set(), []
    for c in config().get("companies", []):
        t = c["ticker"].upper()
        seen.add(t)
        out.append({"ticker": t, "sector": c.get("sector")})
    for r in _q("SELECT ticker, sector FROM fin_companies"):
        if r["ticker"] not in seen:
            out.append({"ticker": r["ticker"], "sector": r["sector"]})
    return out


def _near(d1: str, d2: str, days: int = 20) -> bool:
    return abs((date.fromisoformat(d1) - date.fromisoformat(d2)).days) <= days


def _report_rows(ticker: str) -> list[dict]:
    return _q("SELECT * FROM fin_reports WHERE ticker = ? AND status = '발표' AND period_end IS NOT NULL "
              "ORDER BY period_end", (ticker,))


def _fill_gaps(t: dict, used: set) -> None:
    """한 분기의 빈칸을 구성 항목으로 메운다 (v26). 회사가 적은 값이 있으면 건드리지 않는다.
    계산해 메운 지표는 derived 에(화면의 *), Alpha Vantage 값으로 메운 지표는 av 에, 메운 방법은 used 에 남긴다."""
    def calc(metric, value, how=None):
        t[metric] = value
        t.setdefault("derived", []).append(metric)
        used.add(how or metric)

    rev = t.get("revenue")
    if t.get("gross_profit") is None and rev is not None and (t.get("cogs") or 0) > 0:
        calc("gross_profit", rev - t["cogs"])
    if t.get("sga") is None and t.get("sell") is not None and t.get("gna") is not None:
        calc("sga", t["sell"] + t["gna"])
    if t.get("da") is None and (t.get("dep") or 0) > 0:
        calc("da", t["dep"] + (t.get("amort") or 0), "da" if t.get("amort") is not None else "da_dep")
    av = t.pop("rnd_av", None)   # 재료로만 쓰고 내보내지 않는다
    if t.get("rnd") is None and av is not None:
        t["rnd"] = av
        t.setdefault("av", []).append("rnd")
        used.add("rnd")


def company_quarters(ticker: str, n: int = 8) -> dict:
    """분기 실적 궤적. 분기 기준은 실적 발표 표(fin_reports: 회사의 회계연도·분기)이고,
    매출·매출총이익·영업이익·순이익은 발표 당시 값(SEC 원본), 나머지(연구개발비·설비투자 등)는 fin_quarters 에서.
    회사가 합계를 따로 적지 않아 빈 칸(매출총이익·판관비·감가상각·연구개발비)은 구성 항목으로 메운다(_fill_gaps) —
    notes = 메운 방법(정의가 다른 값이라는 표시), blanks = 그래도 비어 있는 지표."""
    ticker = ticker.upper()
    comp = _q("SELECT * FROM fin_companies WHERE ticker = ?", (ticker,))
    if not comp:
        raise FinanceError(f"{ticker}: 아직 받은 적이 없는 회사입니다.")
    rows = _q("SELECT metric, period_end, fy, fp, value, derived FROM fin_quarters WHERE ticker = ? ORDER BY period_end",
              (ticker,))
    reps = [r for r in _report_rows(ticker) if r["accn"]]  # 10-Q 가 나온 분기만 (발표만 되고 서류 전인 분기는 표에서)
    if reps:
        periods = [r["period_end"] for r in reps][-n:]
        table = {p: {"period_end": p} for p in periods}
        for r in reps:
            if r["period_end"] in table:
                t = table[r["period_end"]]
                t["label"] = f"FY{str(r['fy'])[-2:]} Q{r['fq']}"
                t["announce_date"] = r["announce_date"]
                for m in ("revenue", "gross_profit", "op_income", "net_income"):
                    if r[m] is not None:
                        t[m] = r[m]
                        if m in (r["derived"] or "").split(","):
                            t.setdefault("derived", []).append(m)
        core = {"revenue", "gross_profit", "op_income", "net_income"}
    else:
        # 기준 분기 = 매출이 있는 분기 (없으면 아무 지표)
        base = sorted({r["period_end"] for r in rows if r["metric"] == "revenue"}) or sorted({r["period_end"] for r in rows})
        periods = base[-n:]
        table = {p: {"period_end": p} for p in periods}
        core = set()
    used: set = set()
    for r in rows:
        if r["metric"] in core:
            continue
        for p in periods:
            if _near(r["period_end"], p, 10):
                table[p][r["metric"]] = r["value"]
                if r["derived"]:
                    table[p].setdefault("derived", []).append(r["metric"])
                    if r["derived"] == 2:   # 0 으로 이어 적은 자사주 매입·배당 (collect._fill_nil ⑤)
                        used.add("nil")
                    elif r["derived"] == 3:   # v69.4 투자설명서 값
                        used.add("prospectus")
                if r["metric"] == "revenue" and "label" not in table[p]:
                    table[p]["label"] = f"FY{str(r['fy'])[-2:]} {r['fp']}" if r["fy"] else p[:7]
    out = []
    for p in periods:
        t = table[p]
        _fill_gaps(t, used)
        rev = t.get("revenue")
        if rev:
            if t.get("gross_profit") is not None:
                t["gross_margin"] = round(t["gross_profit"] / rev * 100, 1)
            if t.get("op_income") is not None:
                t["op_margin"] = round(t["op_income"] / rev * 100, 1)
            if t.get("net_income") is not None:
                t["net_margin"] = round(t["net_income"] / rev * 100, 1)
        if t.get("ocf") is not None and t.get("capex") is not None:
            t["fcf"] = t["ocf"] - t["capex"]
        t.setdefault("label", p[:7])
        out.append(t)
    if "da_dep" in used:   # 무형자산 상각이 있는 분기와 없는 분기가 섞였으면 넓은 쪽 설명 하나만
        used.discard("da")
    return {"company": comp[0], "quarters": out, "labels": METRIC_LABEL, "guidance": list_guidance(ticker),
            "notes": [FILL_NOTE[k] for k in FILL_NOTE if k in used],
            "blanks": {m: l for m, l in BLANK_LABEL.items() if all(q.get(m) is None for q in out)}}


def _pct(a: Optional[float], b: Optional[float]) -> Optional[float]:
    if a is None or b is None or b == 0:
        return None
    return round((a - b) / abs(b) * 100, 2)


def company_reports(ticker: str, n: int = 12) -> dict:
    """실적 발표 표(회계연도·분기별 발표일·발표 수치·검증) + 앞으로의 컨센서스(다음 분기·이번/다음 회계연도 추정)."""
    ticker = ticker.upper()
    comp = _q("SELECT * FROM fin_companies WHERE ticker = ?", (ticker,))
    if not comp:
        raise FinanceError(f"{ticker}: 아직 받은 적이 없는 회사입니다.")
    c = comp[0]
    c["indexes"] = index_of(ticker)
    c["fye_label"] = _fye_label(c.get("fye"))
    rows = _q("SELECT * FROM fin_reports WHERE ticker = ? AND status = '발표' ORDER BY fy DESC, fq DESC", (ticker,))
    out = []
    for r in rows:
        r["label"] = f"FY{r['fy']} Q{r['fq']}"
        r["derived"] = [x for x in (r["derived"] or "").split(",") if x]
        r["notes"] = [x for x in (r["notes"] or "").split(" / ") if x]
        try:
            r["checks"] = json.loads(r["checks"]) if r["checks"] else []
        except ValueError:
            r["checks"] = []
        try:
            r["prov"] = json.loads(r["prov"]) if r.get("prov") else None
        except ValueError:
            r["prov"] = None
        for k in ("rev_alts", "eps_adj", "eps_est", "eps_est_n", "rev_est", "rev_est_n"):
            r.pop(k, None)
        sf = r.get("split_factor") or 1
        r["eps_gaap_now"] = round(r["eps_gaap"] / sf, 4) if r["eps_gaap"] is not None else None
        rev = r["revenue"]
        for m, k in (("gross_profit", "gross_margin"), ("op_income", "op_margin"), ("net_income", "net_margin")):
            r[k] = round(r[m] / rev * 100, 1) if rev and r[m] is not None else None
        out.append(r)
    est = _q("SELECT * FROM fin_estimates WHERE ticker = ? ORDER BY CASE horizon WHEN '분기' THEN 0 ELSE 1 END, period_end",
             (ticker,))
    for e in est:
        e["label"] = (f"FY{e['fy']} Q{e['fq']}" if e["fq"] else f"FY{e['fy']} 전체") if e["fy"] else e["period_end"][:7]
        e["eps_change_30d"] = _pct(e["eps_avg"], e["eps_avg_30d"])
        e["eps_change_90d"] = _pct(e["eps_avg"], e["eps_avg_90d"])
    from app.modules.finance.collect import av_budget
    try:
        b = av_budget()
    except FinanceError:
        b = {}
    cached = {x["fn"]: x["fetched_at"] for x in _q("SELECT fn, fetched_at FROM fin_av_cache WHERE ticker = ?", (ticker,))}
    nxt = next((e for e in est if e["horizon"] == "분기" and e["announce_date"]), None)
    return {"company": c, "reports": out[:n], "estimates": est, "next_announce": nxt and {
                "date": nxt["announce_date"], "time": nxt["announce_time"], "label": nxt["label"]},
            "total": len(out), "av_fetched": cached,
            "consensus": {"has_key": b.get("has_key"), "used_today": b.get("used"), "limit": b.get("limit")},
            "sources": {"발표 수치": "SEC 10-Q·10-K 원본 (그 분기를 처음 보고한 서류의 값)",
                        "실적발표일": "SEC 8-K 항목 2.02 제출 시각 (미국 동부 시각, 장전·장중·장후)",
                        "앞으로의 컨센서스·발표 예정일": "Alpha Vantage (EARNINGS_ESTIMATES, EARNINGS_CALENDAR) — 지난 분기 컨센서스는 두지 않음",
                        "대조": "Alpha Vantage 재무제표(INCOME_STATEMENT)"}}


# ---------------------------------------------------------------- 가이던스

def add_guidance(ticker: str, text: str, period_label: Optional[str] = None, period_end: Optional[str] = None,
                 metric: Optional[str] = None, low: Optional[float] = None, high: Optional[float] = None) -> dict:
    ticker, text = ticker.upper().strip(), _clean(text)
    if not text:
        raise FinanceError("가이던스 원문(회사가 한 말)을 붙여 넣어 주세요.")
    if metric and metric not in METRIC_LABEL:
        raise FinanceError(f"지표는 {list(METRIC_LABEL)} 중 하나")
    if (low is None) != (high is None) and metric:
        low = high = low if low is not None else high  # 한 숫자만 주면 점 가이던스
    if low is not None and high is not None and low > high:
        low, high = high, low
    if period_end:
        try:
            date.fromisoformat(period_end)
        except ValueError:
            raise FinanceError("분기 마지막 날은 YYYY-MM-DD 형식") from None
    conn = get_conn()
    try:
        with conn:
            cur = conn.execute("INSERT INTO fin_guidance (ticker, period_end, period_label, metric, low, high, text) "
                               "VALUES (?, ?, ?, ?, ?, ?, ?)",
                               (ticker, _clean(period_end), _clean(period_label), metric or None, low, high, text))
    finally:
        conn.close()
    return next(g for g in list_guidance(ticker) if g["id"] == cur.lastrowid)


def delete_guidance(gid: int) -> None:
    conn = get_conn()
    try:
        with conn:
            conn.execute("DELETE FROM fin_guidance WHERE id = ?", (gid,))
    finally:
        conn.close()


def list_guidance(ticker: str) -> list[dict]:
    """실적이 나온 분기는 '가이던스 대비 차이'를 붙인다."""
    gs = _q("SELECT * FROM fin_guidance WHERE ticker = ? ORDER BY COALESCE(period_end, created_at) DESC", (ticker.upper(),))
    for g in gs:
        g["actual"] = g["gap_pct"] = g["verdict"] = None
        if not (g["metric"] and g["period_end"] and g["low"] is not None):
            continue
        act = [r for r in _q("SELECT period_end, value FROM fin_quarters WHERE ticker = ? AND metric = ?",
                             (g["ticker"], g["metric"])) if _near(r["period_end"], g["period_end"])]
        if not act:
            continue
        v = act[0]["value"]
        mid = (g["low"] + g["high"]) / 2
        g["actual"] = v
        g["gap_pct"] = round((v / mid - 1) * 100, 1) if mid else None
        g["verdict"] = "상회" if v > g["high"] else "하회" if v < g["low"] else "범위 안"
    return gs


# ---------------------------------------------------------------- 섹터 상대강도 × 혁신 강도 (6c)

def _ret(series: list[tuple[str, float]], months: int) -> Optional[float]:
    if len(series) <= months:
        return None
    last, prev = series[-1][1], series[-1 - months][1]
    return last / prev - 1 if prev else None


def _ttm_growth(rows: list[dict]) -> Optional[float]:
    vals = [r["value"] for r in rows]
    if len(vals) < 8:
        return None
    now, before = sum(vals[-4:]), sum(vals[-8:-4])
    return (now / before - 1) * 100 if before > 0 else None


def weights() -> dict:
    w = get_setting("innovation_weights", DEFAULT_WEIGHTS)
    return {k: float(w.get(k, 0)) for k in DEFAULT_WEIGHTS}


def set_weights(new: dict, basis: str) -> dict:
    """가중치 변경은 병철만, 근거와 함께. 합이 1 이 되도록 맞춘다."""
    basis = _clean(basis)
    if not basis:
        raise FinanceError("가중치를 바꾸는 근거를 적어 주세요 (기억 저장소에 남습니다).")
    w = {k: max(0.0, float(new.get(k, 0))) for k in DEFAULT_WEIGHTS}
    total = sum(w.values())
    if total <= 0:
        raise FinanceError("가중치 합이 0 보다 커야 합니다.")
    w = {k: round(v / total, 3) for k, v in w.items()}
    old = weights()
    note = memory.add_note(
        who="byeong", kind="결정", stage=STAGE,
        body="혁신 강도 가중치 변경: " + ", ".join(f"{WEIGHT_LABEL[k]} {old[k]:.2f}→{w[k]:.2f}" for k in w),
        basis=basis)
    set_setting("innovation_weights", w)
    return {"weights": w, "note_id": note["id"]}


def sector_strength(months: int = 6) -> dict:
    """X = 섹터 ETF 가 SPY 보다 얼마나 더 올랐나(%p), Y = 그 섹터 관심 기업들의 혁신 투자 강도(대리지표)."""
    cfg = config()
    bench = series_values(f"price:{cfg.get('benchmark', 'SPY')}")
    b_ret = _ret(bench, months)
    w = weights()
    comps = _q("SELECT ticker, name, sector FROM fin_companies")
    out = []
    for sym, name in cfg.get("sectors", {}).items():
        s_ret = _ret(series_values(f"price:{sym}"), months)
        rel = round((s_ret - b_ret) * 100, 1) if s_ret is not None and b_ret is not None else None
        members = []
        for c in [c for c in comps if c["sector"] == sym]:
            q = {m: _q("SELECT period_end, value FROM fin_quarters WHERE ticker = ? AND metric = ? ORDER BY period_end",
                       (c["ticker"], m)) for m in ("rnd", "capex", "revenue")}
            rg, cg = _ttm_growth(q["rnd"]), _ttm_growth(q["capex"])
            rev4 = sum(r["value"] for r in q["revenue"][-4:]) if len(q["revenue"]) >= 4 else None
            rnd4 = sum(r["value"] for r in q["rnd"][-4:]) if len(q["rnd"]) >= 4 else None
            ri = rnd4 / rev4 * 100 if rev4 and rnd4 is not None else None
            members.append({"ticker": c["ticker"], "rnd_growth": rg, "capex_growth": cg, "rnd_intensity": ri})

        def med(k):
            v = [m[k] for m in members if m[k] is not None]
            return statistics.median(v) if v else None
        parts = {k: med(k) for k in DEFAULT_WEIGHTS}
        usable = {k: v for k, v in parts.items() if v is not None and w[k] > 0}
        score = None
        if usable:
            ws = sum(w[k] for k in usable)
            score = round(sum(max(-100.0, min(100.0, v)) * w[k] for k, v in usable.items()) / ws, 1)
        out.append({"sector": sym, "name": name, "rel_return": rel,
                    "innovation": score, "parts": {k: (round(v, 1) if v is not None else None) for k, v in parts.items()},
                    "companies": [m["ticker"] for m in members]})
    return {"months": months, "benchmark": cfg.get("benchmark", "SPY"), "weights": w, "weight_labels": WEIGHT_LABEL,
            "sectors": out,
            "warning": "혁신 강도는 관심 기업 몇 곳의 연구개발비·설비투자로 만든 대리지표일 뿐입니다. 섹터 전체를 대표하지 않습니다."}


# ---------------------------------------------------------------- 기업 관계 그래프 (6d)
#
# 한 줄 = 두 회사 사이의 관계 하나. 같은 두 회사가 여러 줄을 가질 수 있다 (예: 엔비디아는 메타에 GPU 를 공급하고,
# 동시에 메타의 자체 칩 MTIA 와 경쟁한다 → 공급 1줄 + 경쟁 1줄).
#   공급  src → dst : src 가 dst 에 item 을 판다 (MU → NVDA, item='HBM 메모리')
#   투자  src → dst : src 가 dst 의 주식을 산다 (워런트 포함)
#   경쟁·파트너·합작 : 방향 없음, item = 어느 분야에서 / 무엇을 함께

# 관계에 자주 나오는 회사의 한국어 이름 (fin_names 에 적힌 이름이 먼저, 그다음 관심 기업 이름, 없으면 티커)
KNOWN_NAMES = {
    "NVDA": "엔비디아", "AMD": "AMD", "MRVL": "마벨", "AVGO": "브로드컴", "MU": "마이크론", "INTC": "인텔",
    "MSFT": "마이크로소프트", "GOOGL": "구글(알파벳)", "GOOG": "구글(알파벳)", "META": "메타", "AMZN": "아마존",
    "TSLA": "테슬라", "LLY": "일라이 릴리", "JPM": "JP모건", "XOM": "엑슨모빌", "CAT": "캐터필러",
    "TSM": "TSMC", "005930.KS": "삼성전자", "000660.KS": "SK하이닉스", "2317.TW": "홍하이(폭스콘)",
    "3231.TW": "위스트론", "FN": "패브리넷", "GFS": "글로벌파운드리", "SNDK": "샌디스크", "AMKR": "앰코",
    "ASX": "ASE", "QCOM": "퀄컴", "AAPL": "애플", "ORCL": "오라클", "ASML": "ASML", "ARM": "Arm",
    "ANET": "아리스타", "CSCO": "시스코", "DELL": "델", "SMCI": "슈퍼마이크로", "HPE": "HPE",
    "CRWV": "코어위브", "2454.TW": "미디어텍", "285A.T": "키옥시아", "LITE": "루멘텀", "QBTS": "D-Wave",
    "PLTR": "팔란티어", "SPY": "S&P 500 ETF", "QQQ": "나스닥 100 ETF", "ONEQ": "나스닥 종합 ETF", "DIA": "다우 ETF",
    "IWM": "러셀 2000 ETF", "005930": "삼성전자", "000660": "SK하이닉스",
}
ROLE_OF = {  # 중심 회사에서 본 상대의 역할: (kind, 중심이 src 인가) → 이름
    ("공급", True): "고객", ("공급", False): "공급사", ("투자", True): "투자한 곳", ("투자", False): "투자자",
    ("경쟁", True): "경쟁사", ("경쟁", False): "경쟁사", ("파트너", True): "제휴", ("파트너", False): "제휴",
    ("합작", True): "합작", ("합작", False): "합작",
}


# ---- 관계도 범위: S&P 500 ∪ 나스닥 100 (fin_universe, 위키백과 표·QQQ 보유 종목에서 30일마다)

SECTOR_KO = {
    "Information Technology": "정보기술", "Communication Services": "커뮤니케이션", "Consumer Discretionary": "경기소비재",
    "Consumer Staples": "필수소비재", "Energy": "에너지", "Financials": "금융", "Health Care": "헬스케어",
    "Industrials": "산업재", "Materials": "소재", "Real Estate": "부동산", "Utilities": "유틸리티",
}
TICKER_ALIASES = {"GOOG": "GOOGL", "FOX": "FOXA", "NWS": "NWSA", "BRK.B": "BRK-B", "BF.B": "BF-B",  # 같은 회사의 다른 주식
                  "ANTHROPIC": "ANT"}   # v69.2 비상장 때 임시 이름표 → 상장 뒤 진짜 티커 (2026-11-19 나스닥 ANT)

# v69.2 비상장 때 임시 이름표로 적어 둔 회사가 상장하면: 옛 이름표 → (새 티커, 한국어 이름). 서버를 켤 때 한 번 옮긴다(여러 번 돌아도 같음).
RENAMED_TICKERS = {"ANTHROPIC": ("ANT", "앤트로픽")}
_RENAME_COLS = [("fin_picks", "ticker"), ("fin_pick_plans", "ticker"), ("fin_pick_steps", "ticker"), ("fin_pick_expect", "ticker"),
                ("fin_premises", "ticker"), ("fin_edges", "src"), ("fin_edges", "dst"), ("fin_edge_research", "ticker"),
                ("fin_names", "ticker")]


def migrate_renamed_tickers() -> dict:
    """옛 이름표를 새 티커로 — 관계도·쌍 요약·이름·기업 분석 목록·4일 일정. 새 티커 줄이 이미 있으면 옛 줄은 그대로 둔다(덮어쓰지 않음)."""
    done: dict = {}
    conn = get_conn()
    try:
        conn.execute("PRAGMA foreign_keys = OFF")   # 부모(fin_picks)와 자식 표의 티커를 함께 바꾸는 동안만
        have = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        with conn:
            for old, (new, name) in RENAMED_TICKERS.items():
                n = 0
                for t, col in _RENAME_COLS:
                    if t in have:
                        n += conn.execute(f"UPDATE OR IGNORE {t} SET {col} = ? WHERE {col} = ?", (new, old)).rowcount
                if "fin_pairs" in have:   # a < b 로 정렬된 한 줄
                    for r in conn.execute("SELECT a, b FROM fin_pairs WHERE a = ? OR b = ?", (old, old)).fetchall():
                        a, b = (new if r[0] == old else r[0]), (new if r[1] == old else r[1])
                        a, b = min(a, b), max(a, b)
                        n += conn.execute("UPDATE OR IGNORE fin_pairs SET a = ?, b = ? WHERE a = ? AND b = ?", (a, b, r[0], r[1])).rowcount
                if "fin_names" in have:
                    conn.execute("UPDATE fin_names SET name = ? WHERE ticker = ? AND name LIKE '%비상장%'", (name, new))
                    conn.execute("INSERT OR IGNORE INTO fin_names (ticker, name) VALUES (?, ?)", (new, name))
                if n:
                    done[old] = {"to": new, "rows": n}
    finally:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.close()
    return done


def norm_ticker(t: str) -> str:
    t = (t or "").upper().strip()
    return TICKER_ALIASES.get(t, t)


def universe() -> dict:
    """관계도 범위 {티커: {name, sector, sector_ko, sub_industry, indexes}}. 아직 목록을 못 받았으면 빈 dict(= 거르지 않음)."""
    out = {}
    for r in _q("SELECT ticker, name, sector, sub_industry, indexes FROM fin_universe"):
        r["sector_ko"] = SECTOR_KO.get(r["sector"] or "", r["sector"])
        out[r["ticker"]] = r
    return out


def research_coverage(uni: Optional[dict] = None) -> dict:
    """범위 안 회사 중 몇 곳을 조사했나 (섹터별)."""
    uni = universe() if uni is None else uni
    done = {r["ticker"] for r in _q("SELECT DISTINCT ticker FROM fin_edge_research")}
    by = {}
    for t, r in uni.items():
        k = r["sector_ko"] or "섹터 모름"
        g = by.setdefault(k, {"sector": k, "total": 0, "researched": 0})
        g["total"] += 1
        g["researched"] += t in done
    return {"total": len(uni), "researched": sum(1 for t in uni if t in done),
            "by_sector": sorted(by.values(), key=lambda g: -g["total"])}


def company_names(tickers=None) -> dict:
    names = {t: n for t, n in KNOWN_NAMES.items()}
    for r in _q("SELECT ticker, name FROM fin_universe WHERE name IS NOT NULL"):
        if (r["name"] or "").strip().lower() not in ("", "n/a", "na", "-"):   # 새 종목은 ETF 자료에 'n/a' (2026-10 SPCX)
            names.setdefault(r["ticker"], r["name"])
    for r in _q("SELECT ticker, name FROM fin_companies"):
        if r["ticker"] not in names and r.get("name"):
            names[r["ticker"]] = r["name"]
    for r in _q("SELECT ticker, name FROM fin_names"):
        names[r["ticker"]] = r["name"]
    return names if tickers is None else {t: names.get(t, t) for t in tickers}


def set_company_name(ticker: str, name: str) -> None:
    ticker, name = (ticker or "").upper().strip(), _clean(name)
    if not ticker or not name:
        return
    conn = get_conn()
    try:
        with conn:
            conn.execute("INSERT INTO fin_names (ticker, name) VALUES (?, ?) ON CONFLICT(ticker) DO UPDATE SET "
                         "name = excluded.name, updated_at = datetime('now', 'localtime')", (ticker, name))
    finally:
        conn.close()


def edge_sentence(e: dict, names: Optional[dict] = None) -> str:
    """사람이 읽는 한 문장. 예: '마이크론 → 엔비디아 · 공급 : HBM 메모리' / '엔비디아 ⇄ 메타 · 경쟁 : AI 가속기'."""
    names = names or {}
    a, b = names.get(e["src"], e["src"]), names.get(e["dst"], e["dst"])
    item = e.get("item") or "(무엇인지 아직 안 적음)"
    arrow = "→" if e["kind"] in DIRECTED_KINDS else "⇄"
    word = {"파트너": "제휴"}.get(e["kind"], e["kind"])
    return f"{a} {arrow} {b} · {word} : {item}"


def _decorate(edges: list[dict]) -> list[dict]:
    names = company_names()
    for e in edges:
        e["src_name"], e["dst_name"] = names.get(e["src"], e["src"]), names.get(e["dst"], e["dst"])
        e["sentence"] = edge_sentence(e, names)
        e["directed"] = e["kind"] in DIRECTED_KINDS
    return edges


def _norm_item(s: Optional[str]) -> str:
    return "".join((s or "").lower().split())


def _find_duplicate(src: str, dst: str, kind: str, item: Optional[str]) -> Optional[dict]:
    """같은 관계가 이미 있나. 방향 없는 관계는 양쪽 방향을 다 본다. 공급·투자는 item 이 겹칠 때만 같은 관계
    (삼성전자 → 엔비디아 'HBM 메모리' 와 '웨이퍼 파운드리' 는 서로 다른 두 줄이 될 수 있다)."""
    if kind in DIRECTED_KINDS:
        rows = _q("SELECT * FROM fin_edges WHERE src = ? AND dst = ? AND kind = ? AND status != '기각'", (src, dst, kind))
        it = _norm_item(item)
        for r in rows:
            other = _norm_item(r.get("item"))
            if not it or not other or it in other or other in it:
                return r
        return None
    rows = _q("SELECT * FROM fin_edges WHERE kind = ? AND status != '기각' AND ((src = ? AND dst = ?) OR (src = ? AND dst = ?))",
              (kind, src, dst, dst, src))
    return rows[0] if rows else None


def add_edge_candidate(src: str, dst: str, kind: str, confidence: str, created_by: str,
                       source_url: Optional[str] = None, section: Optional[str] = None,
                       as_of: Optional[str] = None, note: Optional[str] = None, item: Optional[str] = None,
                       src_name: Optional[str] = None, dst_name: Optional[str] = None,
                       why: Optional[str] = None) -> dict:
    src, dst = norm_ticker(src), norm_ticker(dst)
    if not src or not dst or src == dst:
        raise FinanceError("서로 다른 두 회사(티커)가 필요합니다.")
    if authors.is_ai(created_by):   # 병철 요청(2026-09): 관계도는 S&P 500·나스닥 100 회사끼리만 (AI 가 올릴 때)
        uni = universe()
        out = [t for t in (src, dst) if uni and t not in uni]
        focus = dossier_tickers() & {src, dst}   # 예외(v16): 심층 분석 중인 회사와의 관계는 상대가 범위 밖이어도 받는다
        if out and not focus:
            raise FinanceError(f"{', '.join(out)} 는 관계도 범위(S&P 500·나스닥 100) 밖입니다. 범위 안 회사끼리의 관계만 올립니다 "
                               "(중요하면 조사 기록 요약에만 적어 주세요). 심층 분석 중인 회사와의 관계는 예외.")
    if kind == "고객":  # 옛 이름: 'A→B 고객' = B 가 A 의 고객 = A 가 B 에 공급 (방향 그대로)
        kind = "공급"
    if kind not in EDGE_KINDS:
        raise FinanceError(f"관계 종류는 {EDGE_KINDS} 중 하나")
    if confidence not in ("공시", "추정"):
        raise FinanceError("신뢰도는 '공시' 또는 '추정'")
    item = _clean(item)
    if not item:
        raise FinanceError("무엇을 공급하는지·어느 분야에서 경쟁하는지(item)를 적어 주세요. 예: 'HBM 메모리', 'AI 가속기'.")
    source_url = _clean(source_url)
    if confidence == "공시" and not (source_url and source_url.startswith(("http://", "https://"))):
        raise FinanceError("'공시' 관계는 출처 링크(공시 문서 주소)가 있어야 합니다. 없으면 '추정'으로 올려 주세요.")
    dup = _find_duplicate(src, dst, kind, item)
    if dup:
        raise FinanceError(f"같은 관계가 이미 있습니다 (#{dup['id']} {edge_sentence(dup, company_names())}). "
                           "내용을 더하려면 update_edge_candidate 로 고쳐 주세요.")
    for t, n in ((src, src_name), (dst, dst_name)):
        if n:
            set_company_name(t, n)
    conn = get_conn()
    try:
        with conn:
            cur = conn.execute(
                "INSERT INTO fin_edges (src, dst, kind, item, why, source_url, section, confidence, as_of, note, created_by) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (src, dst, kind, item, _clean(why), source_url, _clean(section), confidence, _clean(as_of), _clean(note),
                 created_by))
    finally:
        conn.close()
    return get_edge(cur.lastrowid)


EDGE_EDITABLE = ("item", "why", "note", "source_url", "section", "as_of", "confidence")


def update_edge_candidate(eid: int, by: str = "claude", **fields) -> dict:
    """관계의 설명만 고친다 (무엇을·왜·메모·출처·위치·시점·신뢰도). 두 회사·종류·상태는 못 바꾼다 —
    틀렸으면 병철이 화면에서 기각하고 새 후보를 올린다.
    Claude(by='claude'): '후보'는 모두 고칠 수 있고, 이미 채택·기각된 관계는 비어 있는 '무엇을'·'왜'만 채울 수 있다
    (결정 자체와 병철이 본 내용은 건드리지 않음). 병철(by='byeong', 화면)은 상태와 상관없이 설명을 고칠 수 있다."""
    e = get_edge(eid)
    if not e:
        raise FinanceError(f"id={eid} 인 관계가 없습니다.")
    sets = {k: _clean(v) if isinstance(v, str) else v for k, v in fields.items() if k in EDGE_EDITABLE and v is not None}
    if e["status"] != "후보" and by != "byeong":
        fillable = {k: v for k, v in sets.items() if k in ("item", "why") and not (e.get(k) or "").strip()}
        if not fillable:
            raise FinanceError(f"#{eid} 는 이미 '{e['status']}' 되었습니다. 결정된 관계는 비어 있는 '무엇을'·'왜'만 채울 수 있고, "
                               "나머지는 병철만 바꿀 수 있습니다.")
        sets = fillable
    if not sets:
        raise FinanceError(f"고칠 내용이 없습니다 ({', '.join(EDGE_EDITABLE)} 중에서).")
    conf = sets.get("confidence", e["confidence"])
    if conf not in ("공시", "추정"):
        raise FinanceError("신뢰도는 '공시' 또는 '추정'")
    url = sets.get("source_url", e["source_url"])
    if conf == "공시" and not (url and str(url).startswith(("http://", "https://"))):
        raise FinanceError("'공시' 관계는 출처 링크(공시 문서 주소)가 있어야 합니다.")
    conn = get_conn()
    try:
        with conn:
            conn.execute(f"UPDATE fin_edges SET {', '.join(f'{k} = ?' for k in sets)}, "
                         "updated_at = datetime('now', 'localtime') WHERE id = ?", (*sets.values(), eid))
    finally:
        conn.close()
    return get_edge(eid)


def get_edge(eid: int) -> Optional[dict]:
    r = _q("SELECT * FROM fin_edges WHERE id = ?", (eid,))
    return _decorate(r)[0] if r else None


def list_edges(status: Optional[str] = None, ticker: Optional[str] = None) -> list[dict]:
    where, params = [], []
    if status:
        where.append("status = ?")
        params.append(status)
    if ticker:
        where.append("(src = ? OR dst = ?)")
        params += [ticker.upper()] * 2
    sql = "SELECT * FROM fin_edges" + (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY id DESC"
    return _decorate(_q(sql, params))


def decide_edge(eid: int, decision: str, basis: str, record: bool = True) -> dict:
    """병철의 채택·기각. 화면 버튼에서만 부른다. 판단 사슬(v18)에도 병철 판으로 남긴다."""
    if decision not in EDGE_DECISIONS:
        raise FinanceError(f"결정은 {EDGE_DECISIONS} 중 하나")
    basis = _clean(basis)
    if not basis:
        raise FinanceError("판단 근거를 적어야 결정할 수 있습니다.")
    e = get_edge(eid)
    if not e:
        raise FinanceError(f"id={eid} 인 관계가 없습니다.")
    note = memory.add_note(
        who="byeong", kind="결정", stage=STAGE,
        body=f"관계 #{eid} {e['sentence']} [{e['confidence']}] → {decision} (이전: {e['status']})",
        basis=basis, replies_to=e["decision_note_id"])
    conn = get_conn()
    try:
        with conn:
            conn.execute("UPDATE fin_edges SET status = ?, decision_note_id = ?, updated_at = datetime('now', 'localtime') "
                         "WHERE id = ?", (decision, note["id"], eid))
    finally:
        conn.close()
    if record:
        from app.modules.judgment import store as judgment
        judgment.record_external("관계", f"{e['src']}|{e['dst']}", decision, basis, {"edge": eid, "sentence": e["sentence"]})
    return get_edge(eid)


def dossier_tickers() -> set[str]:
    """심층 분석(v16) 목록의 회사들 — 관계 범위 예외."""
    return {r["ticker"] for r in _q("SELECT ticker FROM fin_dossiers")}


def _scope_filter(edges: list[dict], scope: str, sector: Optional[str], uni: dict) -> tuple[list[dict], int]:
    """scope='in': 두 끝이 모두 범위(S&P 500·나스닥 100) 안인 관계만. sector: 한쪽 끝이라도 그 섹터면 남김."""
    hidden = 0
    if scope == "in" and uni:
        kept = [e for e in edges if e["src"] in uni and e["dst"] in uni]
        hidden = len(edges) - len(kept)
        edges = kept
    if sector:
        sec = lambda t: ((uni.get(t) or {}).get("sector_ko"), (uni.get(t) or {}).get("sector"))
        edges = [e for e in edges if sector in sec(e["src"]) or sector in sec(e["dst"])]
    return edges, hidden


def graph(center: Optional[str] = None, hops: int = 1, kinds: Optional[list[str]] = None,
          include_candidates: bool = True, scope: str = "in", sector: Optional[str] = None, max_nodes: int = 150) -> dict:
    statuses = ("채택", "후보") if include_candidates else ("채택",)
    uni = universe()
    edges = [e for e in _q("SELECT * FROM fin_edges") if e["status"] in statuses
             and (not kinds or e["kind"] in kinds)]
    edges, hidden = _scope_filter(edges, scope, sector, uni)
    trimmed = None
    if center:
        center = norm_ticker(center)
        keep, frontier = {center}, {center}
        for _ in range(max(1, min(hops, 3))):
            nxt = set()
            for e in edges:
                if e["src"] in frontier or e["dst"] in frontier:
                    nxt |= {e["src"], e["dst"]}
            frontier = nxt - keep
            keep |= nxt
        if hops <= 1:   # 1단계: 중심과 직접 이어진 선만 (이웃끼리의 선까지 그리면 알아보기 어렵다)
            edges = [e for e in edges if center in (e["src"], e["dst"])]
        else:
            edges = [e for e in edges if e["src"] in keep and e["dst"] in keep]
    else:   # 전체: 회사가 너무 많으면 관계가 많은 회사부터 max_nodes 곳만
        deg: dict[str, int] = {}
        for e in edges:
            for t in (e["src"], e["dst"]):
                deg[t] = deg.get(t, 0) + 1
        if len(deg) > max_nodes:
            top = set(sorted(deg, key=lambda t: (-deg[t], t))[:max_nodes])
            trimmed = {"shown": len(top), "total": len(deg)}
            edges = [e for e in edges if e["src"] in top and e["dst"] in top]
    watch = {c["ticker"]: c for c in _q("SELECT ticker, name, sector FROM fin_companies")}
    names = company_names()
    nodes = sorted({e["src"] for e in edges} | {e["dst"] for e in edges} | ({center} if center else set()))
    edges = _decorate(edges)
    return {
        "nodes": [{"id": t, "name": names.get(t, t), "watched": t in watch,
                   "sector": (uni.get(t) or {}).get("sector_ko") or (watch.get(t) or {}).get("sector"),
                   "in_scope": (t in uni) if uni else None, "center": t == center} for t in nodes],
        "edges": edges,
        "links": relation_pairs(edges, center),   # 두 회사당 선 하나 (공급·경쟁이 겹치면 한 선에 함께)
        "scope": {"mode": scope, "universe": len(uni), "hidden_out_of_scope": hidden, "sector": sector, "trimmed": trimmed},
    }


FOCUS_MAX_CENTERS = 6
ROLE_SIDE = {"공급사": "left", "고객": "right", "경쟁사": "bottom", "제휴": "top", "합작": "top", "투자한 곳": "top", "투자자": "top"}


def _pair_strength(p: dict, centers: set) -> tuple[bool, int]:
    """두 회사 묶음이 '유의미'한가 + 순서 점수. 유의미 = 병철이 채택했거나, 공시 문서가 근거이거나, 고른 회사끼리의 관계.
    점수: 채택 4 · 공시 3 · 여러 겹 2 · 관심 기업 1 · '왜' 있음 1 · 관계 줄 수."""
    both = p["a"] in centers and p["b"] in centers
    strong = both or p["status"] == "채택" or p["confidence"] == "공시"
    score = (4 * (p["status"] == "채택") + 3 * (p["confidence"] == "공시") + 2 * p["mixed"] + p["watched"]
             + any(f.get("why") for f in p["facets"]) + len(p["facets"]) + 10 * both)
    return strong, score


def focus_graph(centers: list[str], strong_only: bool = True, per_center: int = 12, scope: str = "all") -> dict:
    """④ 기업 관계 — 고른 회사(들)만 가운데 두고 '유의미한' 관계만 (v22, 병철 요청 2026-10-11).
    전체 관계도는 너무 빽빽해서 뒤로 숨기고, 화면 큰 칸에 회사를 끌어 놓으면 그 회사 중심으로 펼친다.
    - 고른 회사와 직접 이어진 관계만(이웃끼리의 선은 그리지 않음). 고른 회사끼리의 관계는 늘 보임
    - strong_only: 채택 또는 공시 근거만 (나머지는 숨기고 개수만). 회사마다 점수 순으로 per_center 곳까지
    - 이웃마다 중심에서 본 역할(공급사·고객·경쟁사·제휴·투자) → 화면이 공급사는 왼쪽, 고객은 오른쪽, 경쟁사는 아래, 제휴·투자는 위에 놓음
    - scope 기본 all: 한 회사를 깊게 볼 때는 TSMC·삼성전자 같은 범위 밖 회사도 중요하다"""
    cs = []
    for c in centers:
        c = norm_ticker(c)
        if c and c not in cs:
            cs.append(c)
    cs = cs[:FOCUS_MAX_CENTERS]
    if not cs:
        raise FinanceError("가운데 둘 회사를 하나 이상 골라 주세요.")
    cset = set(cs)
    uni = universe()
    edges = [e for e in _q("SELECT * FROM fin_edges") if e["status"] != "기각" and (e["src"] in cset or e["dst"] in cset)]
    edges, hidden_scope = _scope_filter(edges, scope, None, uni)
    pairs = relation_pairs(_decorate(edges))
    keep, hidden, capped = {}, {c: 0 for c in cs}, {c: 0 for c in cs}
    for c in cs:
        mine = []
        for p in pairs:
            if c not in (p["a"], p["b"]):
                continue
            strong, score = _pair_strength(p, cset)
            if strong_only and not strong:
                hidden[c] += 1
                continue
            mine.append((score, p))
        mine.sort(key=lambda x: (-x[0], x[1]["a_name"] + x[1]["b_name"]))
        for k, (score, p) in enumerate(mine):
            other = p["b"] if p["a"] == c else p["a"]
            if k >= per_center and other not in cset:
                capped[c] += 1
                continue
            keep[p["key"]] = (score, p)
    names = company_names()
    watch = {r["ticker"] for r in _q("SELECT ticker FROM fin_companies")}
    links, roles = [], {}
    for score, p in sorted(keep.values(), key=lambda x: -x[0]):
        p = dict(p)
        p["strength"] = score
        p["roles"] = {}
        for c in cs:
            if c in (p["a"], p["b"]):
                other = p["b"] if p["a"] == c else p["a"]
                rl = list(dict.fromkeys(ROLE_OF[(f["kind"], f["src"] == c)] for f in p["facets"]))
                rl.sort(key=lambda r: list(ROLE_SIDE).index(r))
                p["roles"][c] = rl
                roles.setdefault(other, {})[c] = rl
        links.append(p)
    nodes = list(cs) + sorted({t for p in links for t in (p["a"], p["b"])} - cset)
    deg = {}
    for p in links:
        for t in (p["a"], p["b"]):
            deg[t] = deg.get(t, 0) + 1
    return {
        "centers": cs,
        "nodes": [{"id": t, "name": names.get(t, t), "center": t in cset, "watched": t in watch,
                   "sector": (uni.get(t) or {}).get("sector_ko"), "in_scope": (t in uni) if uni else None,
                   "degree": deg.get(t, 0),
                   "roles": roles.get(t, {}),   # {중심: [역할…]} — 이웃이 각 중심에게 무엇인가
                   "side": {c: ROLE_SIDE.get((rl or ["제휴"])[0], "top") for c, rl in roles.get(t, {}).items()}}
                  for t in nodes],
        "links": links,
        "hidden_weak": hidden, "hidden_cap": capped, "per_center": per_center, "hidden_scope": hidden_scope, "strong_only": strong_only,
        "shared": sorted(t for t, r in roles.items() if len(r) > 1 and t not in cset),   # 고른 회사 둘 이상과 얽힌 회사
    }


def focus_pool(limit: int = 400) -> dict:
    """끌어 놓을 회사 목록: 관계가 있는 회사(유의미한 관계 수 순) + 관심 기업 + 심층 분석 회사."""
    uni = universe()
    names = company_names()
    watch = [r["ticker"] for r in _q("SELECT ticker FROM fin_companies ORDER BY ticker")]
    dz = dossier_tickers()
    cnt, strong = {}, {}
    for e in _q("SELECT src, dst, status, confidence FROM fin_edges WHERE status != '기각'"):
        for t in (e["src"], e["dst"]):
            cnt[t] = cnt.get(t, 0) + 1
            strong[t] = strong.get(t, 0) + (e["status"] == "채택" or e["confidence"] == "공시")
    allt = set(cnt) | set(watch) | dz
    rows = [{"ticker": t, "name": names.get(t, t), "edges": cnt.get(t, 0), "strong": strong.get(t, 0),
             "watched": t in watch, "dossier": t in dz, "sector": (uni.get(t) or {}).get("sector_ko")} for t in allt]
    rows.sort(key=lambda r: (not r["dossier"], not r["watched"], -r["strong"], -r["edges"], r["name"]))
    return {"companies": rows[:limit], "total": len(rows)}


def sectors() -> list[str]:
    """관계도 섹터 거르기 목록 (한국어)."""
    return sorted({r["sector_ko"] for r in universe().values() if r["sector_ko"]})


# ---- 두 회사 사이 관계 묶음: 공급·경쟁·제휴가 겹치는 현실을 한 덩어리로 보여 준다

KIND_ORDER = {"공급": 0, "투자": 1, "파트너": 2, "합작": 3, "경쟁": 4}


def pair_key(a: str, b: str) -> tuple[str, str]:
    a, b = a.upper().strip(), b.upper().strip()
    return (a, b) if a < b else (b, a)


def set_pair_summary(a: str, b: str, summary: str, created_by: str) -> dict:
    """두 회사 관계를 한 문단으로 (예: 메타는 엔비디아 GPU 의 큰 고객이지만 자체 칩으로 의존을 줄이는 중)."""
    a, b = pair_key(a, b)
    summary = _clean(summary)
    if a == b or not summary:
        raise FinanceError("서로 다른 두 회사와 설명이 필요합니다.")
    if not _q("SELECT 1 FROM fin_edges WHERE ((src = ? AND dst = ?) OR (src = ? AND dst = ?)) AND status != '기각' LIMIT 1",
              (a, b, b, a)):
        raise FinanceError(f"{a}–{b} 사이에 관계가 아직 없습니다. 관계 후보를 먼저 올려 주세요.")
    conn = get_conn()
    try:
        with conn:
            conn.execute("INSERT INTO fin_pairs (a, b, summary, created_by) VALUES (?, ?, ?, ?) ON CONFLICT(a, b) DO UPDATE SET "
                         "summary = excluded.summary, created_by = excluded.created_by, updated_at = datetime('now', 'localtime')",
                         (a, b, summary, created_by))
    finally:
        conn.close()
    return {"a": a, "b": b, "summary": summary}


def _auto_summary(facets: list[dict], names: dict) -> str:
    """요약이 따로 없을 때: 관계마다 '왜'를 이어 붙인다 (없으면 문장)."""
    return " ".join(f.get("why") or f["sentence"] for f in facets)


def relation_pairs(edges: list[dict], center: Optional[str] = None) -> list[dict]:
    """관계 줄들을 두 회사 묶음으로. 묶음마다 종류들, 공급 방향, 가장 강한 근거, 요약, 중심에서 본 역할."""
    names = company_names()
    watch = {c["ticker"] for c in _q("SELECT ticker FROM fin_companies")}
    stored = {(r["a"], r["b"]): r for r in _q("SELECT * FROM fin_pairs")}
    groups: dict[tuple, list] = {}
    for e in edges:
        groups.setdefault(pair_key(e["src"], e["dst"]), []).append(e)
    out = []
    for (a, b), facets in groups.items():
        facets.sort(key=lambda e: (KIND_ORDER.get(e["kind"], 9), e["id"]))
        kinds = list(dict.fromkeys(f["kind"] for f in facets))
        sup = {(f["src"], f["dst"]) for f in facets if f["kind"] in DIRECTED_KINDS}
        flow = "both" if (a, b) in sup and (b, a) in sup else "ab" if (a, b) in sup else "ba" if (b, a) in sup else None
        st = stored.get((a, b))
        p = {"key": f"{a}|{b}", "a": a, "b": b, "a_name": names.get(a, a), "b_name": names.get(b, b),
             "kinds": kinds, "mixed": len(kinds) > 1, "flow": flow,
             "confidence": "공시" if any(f["confidence"] == "공시" for f in facets) else "추정",
             "status": "채택" if any(f["status"] == "채택" for f in facets) else "후보",
             "summary": st["summary"] if st else _auto_summary(facets, names),
             "summary_by": (st["created_by"] if st else None), "watched": a in watch or b in watch,
             "facets": facets}
        if center:
            c = center.upper()
            if c in (a, b):
                other = b if a == c else a
                p["other"], p["other_name"] = other, names.get(other, other)
                p["roles"] = list(dict.fromkeys(ROLE_OF[(f["kind"], f["src"] == c)] for f in facets))
        out.append(p)
    out.sort(key=lambda p: (not p["mixed"], not p["watched"], -len(p["facets"]), p["a_name"] + p["b_name"]))
    return out


def relation_explanations(center: Optional[str] = None, only_mixed: bool = False, include_rejected: bool = False,
                          scope: str = "in", sector: Optional[str] = None) -> dict:
    """화면 맨 아래 '관계 설명': 두 회사씩 묶어, 왜 공급하고 왜 경쟁·제휴하는지.
    center 에 쉼표로 여러 회사(v22 집중 도식)를 주면 그 회사들 중 하나라도 낀 관계."""
    many = [norm_ticker(c) for c in (center or "").split(",") if c.strip()]
    if len(many) > 1:
        seen, edges = set(), []
        for c in many:
            for e in list_edges(ticker=c):
                if e["id"] not in seen:
                    seen.add(e["id"])
                    edges.append(e)
        if not include_rejected:
            edges = [e for e in edges if e["status"] != "기각"]
        edges, _ = _scope_filter(edges, scope, sector, universe())
        pairs = relation_pairs(edges, None)
        if only_mixed:
            pairs = [p for p in pairs if p["mixed"]]
        return {"center": ",".join(many), "pairs": pairs, "total": len(pairs),
                "mixed": sum(1 for p in pairs if p["mixed"]),
                "missing_why": sum(1 for p in pairs for f in p["facets"] if not f.get("why"))}
    center = many[0] if many else None
    edges = list_edges(ticker=center) if center else list_edges()
    if not include_rejected:
        edges = [e for e in edges if e["status"] != "기각"]
    edges, _ = _scope_filter(edges, scope, sector, universe())
    pairs = relation_pairs(edges, center)
    if only_mixed:
        pairs = [p for p in pairs if p["mixed"]]
    return {"center": center.upper() if center else None, "pairs": pairs, "total": len(pairs),
            "mixed": sum(1 for p in pairs if p["mixed"]),
            "missing_why": sum(1 for p in pairs for f in p["facets"] if not f.get("why"))}


def company_relations(ticker: str, include_rejected: bool = False) -> dict:
    """한 회사에서 본 관계 한눈에: 상대 회사마다 역할(고객·공급사·경쟁사·제휴·투자)과 관계 문장들.
    예: 엔비디아에서 본 메타 = [고객, 경쟁사] — GPU 를 사 가면서 자체 칩(MTIA)으로 경쟁."""
    t = norm_ticker(ticker)
    if not t:
        raise FinanceError("티커가 필요합니다.")
    rows = [e for e in list_edges(ticker=t) if include_rejected or e["status"] != "기각"]
    names = company_names()
    watch = {c["ticker"] for c in _q("SELECT ticker FROM fin_companies")}
    groups: dict[str, dict] = {}
    for e in rows:
        other = e["dst"] if e["src"] == t else e["src"]
        g = groups.setdefault(other, {"ticker": other, "name": names.get(other, other), "watched": other in watch,
                                      "roles": [], "edges": []})
        role = ROLE_OF[(e["kind"], e["src"] == t)]
        if role not in g["roles"]:
            g["roles"].append(role)
        if e["kind"] not in DIRECTED_KINDS and e["src"] != t:   # 방향 없는 관계는 중심 회사를 앞에
            e = {**e, "sentence": edge_sentence({**e, "src": t, "dst": other}, names)}
        g["edges"].append({**e, "role": role})
    order = ["고객", "공급사", "경쟁사", "제휴", "합작", "투자한 곳", "투자자"]
    summaries = {(r["a"], r["b"]): r["summary"] for r in _q("SELECT a, b, summary FROM fin_pairs")}
    for other, g in groups.items():
        g["summary"] = summaries.get(pair_key(t, other))
    out = sorted(groups.values(), key=lambda g: (-len(g["roles"]), not g["watched"], -len(g["edges"]), g["name"]))
    for g in out:
        g["roles"].sort(key=order.index)
        g["edges"].sort(key=lambda e: (order.index(e["role"]), e["id"]))
        g["mixed"] = len(g["roles"]) > 1   # 고객이면서 경쟁사 같은 복합 관계
    counts = {r: sum(1 for g in out if r in g["roles"]) for r in order}
    return {"ticker": t, "name": names.get(t, t), "counterparts": out,
            "summary": {k: v for k, v in counts.items() if v}, "edges_total": len(rows)}


# ---- 관계 탐구: 어느 회사를 다음에 조사할지 + 조사 기록 (Claude 가 정기적으로 이어서 탐구)

EDGE_RULES = [
    "종류와 방향: 공급 = src 가 dst 에 item 을 판다 (MU→NVDA 공급, item='HBM 메모리'; NVDA→META 공급, item='GPU'). "
    "투자 = src 가 dst 의 주식을 산다(워런트 포함). 경쟁·파트너·합작은 방향이 없다.",
    "item(무엇을)은 꼭 적는다: 공급이면 제품·서비스(예: 'HBM4 메모리 (Vera Rubin용)'), 경쟁이면 분야(예: 'AI 가속기 — 메타 자체 칩 MTIA'), "
    "제휴면 무엇을 함께 하는지, 투자면 규모.",
    "두 회사 사이 관계는 여러 개일 수 있다: 엔비디아는 메타에 GPU 를 공급하면서(공급) 메타의 자체 칩과 경쟁한다(경쟁). 각각 따로 올린다.",
    "why(왜)도 꼭 적는다: 이 관계가 왜 생겼는지 쉬운 말 한두 문장. 경쟁이면 '무엇을 두고, 어떤 방식으로' 부딪히는지 "
    "(예: '메타가 브로드컴과 만든 MTIA 칩으로 추천·광고 계산을 옮기면서, 그만큼 엔비디아 GPU 를 덜 산다'), "
    "제휴면 서로 무엇을 얻는지. 두 회사 관계가 여러 겹이면 set_pair_summary 로 전체 그림을 한 문단(2~4문장)으로 남긴다.",
    "공시: 10-K·10-Q·8-K·20-F 에 회사 이름이 적혀 있을 때만, 그 문서 주소와 어느 부분(section)인지 함께. 나머지는 추정.",
    "추정: 기사·보도자료·실적발표 통화에서 확인한 것. 출처 주소(source_url)와 기준 시점(as_of)을 꼭 적는다. '보도'면 note 에 그렇게 적는다.",
    "범위: 관계도는 S&P 500·나스닥 100 회사끼리만(병철 요청 2026-09). 두 끝이 모두 범위 안일 때만 올린다 — "
    "범위 밖 회사(TSMC·삼성전자·SK하이닉스 등)와의 관계는 올리지 않고, 중요하면 조사 기록 요약에만 적는다. "
    "예외: 한쪽이 심층 분석 중인 회사(dossier)면 상대가 범위 밖이어도 올린다(그 회사 심층 분석 화면에만 보이고, 전체 관계도에는 안 보임). "
    "같은 회사의 다른 주식은 하나로(GOOG→GOOGL, FOX→FOXA, NWS→NWSA). 한국어 이름이 널리 쓰이면 src_name/dst_name 으로 준다.",
    "같은 업종끼리: 한 번에 같은 세부 업종(GICS sub-industry) 회사들을 묶어 보므로, 10-K 경쟁 문단에 서로의 이름이 나오면 경쟁으로, "
    "공급사·고객 문단에 나오면 공급으로 올린다. 업종 밖이라도 범위 안 회사와의 관계면 올린다.",
    "같은 관계가 이미 있으면 새로 올리지 말고 update_edge_candidate 로 item·note·출처를 보탠다. 추측으로 만들지 않는다. 채택·기각은 병철이 한다.",
]


def _plan_entry(t: str, why: str, edges: list[dict], last: dict, names: dict, uni: dict) -> dict:
    mine = [e for e in edges if t in (e["src"], e["dst"])]
    prev = _q("SELECT summary, created_at FROM fin_edge_research WHERE ticker = ? ORDER BY id DESC LIMIT 1", (t,))
    u = uni.get(t) or {}
    sec = _q("SELECT name FROM fin_companies WHERE ticker = ?", (t,))
    nm = u.get("name") or (sec[0]["name"] if sec and sec[0].get("name") else t)   # 검색어는 영어 공식 이름
    return {
        "ticker": t, "name": names.get(t, t), "english_name": nm, "why": why,
        "sector": u.get("sector_ko"), "sub_industry": u.get("sub_industry"),
        "last_researched": (last.get(t) or {}).get("at"), "times": (last.get(t) or {}).get("n") or 0,
        "known_edges": [f"#{e['id']} {e['sentence']} [{e['confidence']}·{e['status']}]" for e in mine],
        "roles_so_far": {g["name"]: g["roles"] for g in company_relations(t)["counterparts"]} if mine else {},
        "last_summary": prev[0]["summary"] if prev else None,
        "suggested_searches": [
            f"{nm} 10-K competition section: main competitors named",
            f"{nm} 10-K customer concentration (customers over 10% of revenue)",
            f"{nm} major suppliers, foundry or contract manufacturers named in 10-K",
            f"{nm} strategic partnership, supply agreement or equity investment announced",
        ],
    }


def edge_research_plan(limit: int = 8) -> dict:
    """다음에 조사할 회사들. 범위(S&P 500·나스닥 100) 목록이 있으면 같은 세부 업종끼리 묶어서 —
    아직 안 본 관심 기업이 든 업종 → 안 본 회사가 많은 업종 순. 모두 한 번씩 봤으면 가장 오래전에 본 순.
    범위 목록이 아직 없으면 예전처럼 관심 기업 → 관계로 이어진 회사 순."""
    limit = max(1, min(limit, 20))
    uni = universe()
    watch = [c["ticker"] for c in watch_tickers()]
    edges = list_edges()
    last = {r["ticker"]: r for r in _q("SELECT ticker, MAX(created_at) AS at, COUNT(*) AS n, SUM(found) AS found "
                                        "FROM fin_edge_research GROUP BY ticker")}
    names = company_names()
    deg: dict[str, int] = {}
    for e in edges:
        for t in (e["src"], e["dst"]):
            deg[t] = deg.get(t, 0) + 1
    cluster = None
    if not uni:
        linked = sorted(({e["src"] for e in edges} | {e["dst"] for e in edges}) - set(watch))
        cands = [(t, "관심 기업", 0) for t in watch] + [(t, "관계로 이어진 회사", 1) for t in linked]
        cands.sort(key=lambda x: ((last.get(x[0]) or {}).get("at") or "", x[2]))
        picks = [(t, why) for t, why, _ in cands[:limit]]
    else:
        groups: dict[str, list[str]] = {}
        for t, r in uni.items():
            groups.setdefault(r["sub_industry"] or r["sector"] or "업종 모름", []).append(t)   # 세부 업종(GICS) 단위
        fresh = lambda g: [t for t in groups[g] if t not in last]
        rank = lambda t: (t not in watch, -deg.get(t, 0), "NDX100" not in (uni[t]["indexes"] or ""), t)
        todo = [g for g in groups if fresh(g)]
        picks = []
        if todo:
            # 안 본 관심 기업이 든 업종 → 안 본 회사가 많은 업종. 섹터를 모르는 묶음은 맨 뒤
            todo.sort(key=lambda g: (g == "업종 모름", not any(t in watch for t in fresh(g)), -len(fresh(g)), g))
            first = todo[0]
            sector = uni[groups[first][0]]["sector"]
            order = [first] + [g for g in todo[1:] if uni[groups[g][0]]["sector"] == sector] + todo[1:]
            used = []
            for g in order:
                if len(picks) >= limit:
                    break
                add = sorted(fresh(g), key=rank)[:limit - len(picks)]
                if add:
                    used.append(g)
                    picks += [(t, f"업종 묶음: {g}") for t in add]
            cluster = {"sector": SECTOR_KO.get(sector or "", sector), "sub_industries": used,
                       "peers": {g: [f"{names.get(t, t)} ({t})" for t in sorted(groups[g])] for g in used}}
        else:   # 모두 한 번씩 봤으면 오래전에 본 순
            old = sorted(uni, key=lambda t: ((last.get(t) or {}).get("at") or "", t))[:limit]
            picks = [(t, "다시 보기 (가장 오래전에 조사)") for t in old]
    out = [_plan_entry(t, why, edges, last, names, uni) for t, why in picks]
    return {"next": out, "cluster": cluster, "rules": EDGE_RULES, "edges_total": len(edges),
            "coverage": research_coverage(uni) if uni else None,
            "candidates_waiting": sum(1 for e in edges if e["status"] == "후보"),
            "missing_item": [f"#{e['id']} {e['sentence']}" for e in edges if not e.get("item")][:30],
            "missing_why": [f"#{e['id']} {e['sentence']}" for e in edges if not e.get("why") and e["status"] != "기각"][:30]}


def log_edge_research(ticker: str, summary: str, found: int = 0, sources: Optional[str] = None,
                      created_by: str = "claude") -> dict:
    ticker, summary = ticker.upper().strip(), _clean(summary)
    if not ticker or not summary:
        raise FinanceError("티커와 요약이 필요합니다.")
    conn = get_conn()
    try:
        with conn:
            cur = conn.execute("INSERT INTO fin_edge_research (ticker, found, summary, sources, created_by) "
                               "VALUES (?, ?, ?, ?, ?)", (ticker, max(0, int(found or 0)), summary, _clean(sources), created_by))
    finally:
        conn.close()
    return _q("SELECT * FROM fin_edge_research WHERE id = ?", (cur.lastrowid,))[0]


def list_edge_research(limit: int = 30) -> list[dict]:
    return _q("SELECT * FROM fin_edge_research ORDER BY id DESC LIMIT ?", (max(1, min(limit, 200)),))


# ---------------------------------------------------------------- 애널리스트·기관 견해

VIEW_SCOPES = ("거시", "섹터", "기업")
STANCES = ("긍정", "중립", "부정", "혼합")


def add_view(scope: str, target: str, summary: str, created_by: str, house: Optional[str] = None,
             analyst: Optional[str] = None, stance: Optional[str] = None, horizon: Optional[str] = None,
             key_numbers: Optional[str] = None, source: Optional[str] = None, url: Optional[str] = None,
             as_of: Optional[str] = None) -> dict:
    """견해 하나를 저장한다. 원문을 옮기지 않고 Claude 의 요약으로. 같은 주소의 같은 대상은 새로 만들지 않는다."""
    if scope not in VIEW_SCOPES:
        raise FinanceError(f"scope 는 {VIEW_SCOPES} 중 하나")
    target, summary = _clean(target), _clean(summary)
    if not target or not summary:
        raise FinanceError("대상(target)과 요약(summary)이 필요합니다.")
    if scope != "거시":
        target = target.upper()
    if stance and stance not in STANCES:
        raise FinanceError(f"관점은 {STANCES} 중 하나")
    url = _clean(url)
    if url and not url.startswith(("http://", "https://")):
        raise FinanceError("url 은 http(s):// 로 시작해야 합니다.")
    if as_of:
        try:
            date.fromisoformat(as_of[:10])
        except ValueError:
            raise FinanceError("as_of 는 YYYY-MM-DD") from None
    if url:
        dup = _q("SELECT id FROM fin_views WHERE url = ? AND scope = ? AND target = ?", (url, scope, target))
        if dup:
            return {**get_view(dup[0]["id"]), "duplicate": True}
    conn = get_conn()
    try:
        with conn:
            cur = conn.execute(
                "INSERT INTO fin_views (scope, target, house, analyst, stance, horizon, summary, key_numbers, source, url, "
                "as_of, created_by) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (scope, target, _clean(house), _clean(analyst), stance or None, _clean(horizon), summary,
                 _clean(key_numbers), _clean(source), url, (as_of or "")[:10] or None, created_by))
    finally:
        conn.close()
    return get_view(cur.lastrowid)


def get_view(vid: int) -> Optional[dict]:
    r = _q("SELECT * FROM fin_views WHERE id = ?", (vid,))
    return r[0] if r else None


def list_views(scope: Optional[str] = None, target: Optional[str] = None, limit: int = 30) -> list[dict]:
    where, params = [], []
    if scope:
        where.append("scope = ?")
        params.append(scope)
    if target:
        where.append("target = ?")
        params.append(target if scope == "거시" else target.upper())
    sql = ("SELECT * FROM fin_views" + (" WHERE " + " AND ".join(where) if where else "")
           + " ORDER BY COALESCE(as_of, substr(created_at, 1, 10)) DESC, id DESC LIMIT ?")
    return _q(sql, (*params, limit))


def delete_view(vid: int) -> None:
    conn = get_conn()
    try:
        with conn:
            conn.execute("DELETE FROM fin_views WHERE id = ?", (vid,))
    finally:
        conn.close()
