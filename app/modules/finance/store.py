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

from app.core import memory
from app.core.db import get_conn
from app.modules.finance import analysis
from app.modules.finance.collect import FinanceError, config, source_status

STAGE = "금융"
EDGE_KINDS = ("고객", "공급", "경쟁", "파트너", "합작")
EDGE_DECISIONS = ("채택", "기각")
METRIC_LABEL = {
    "revenue": "매출", "gross_profit": "매출총이익", "op_income": "영업이익", "net_income": "순이익",
    "rnd": "연구개발비", "capex": "설비투자(CAPEX)", "ocf": "영업현금흐름", "inventory": "재고",
}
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
        (SELECT COUNT(*) FROM fin_reports WHERE status = '발표' AND eps_est IS NOT NULL) AS reports_consensus,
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
                        "months": abs(best["lag"]), "r": best["r"], "n": best["n"],
                        "threshold": best["threshold"], "significant": best["significant"]})
    out.sort(key=lambda r: (not r["significant"], -abs(r["r"])))
    return out


# ---------------------------------------------------------------- 분기 궤적 (6b)

def list_companies() -> list[dict]:
    rows = _q("""SELECT c.*, (SELECT MAX(period_end) FROM fin_quarters q WHERE q.ticker = c.ticker) AS latest,
                 (SELECT COUNT(*) FROM fin_guidance g WHERE g.ticker = c.ticker) AS guidance,
                 (SELECT MIN(announce_date) FROM fin_reports r WHERE r.ticker = c.ticker AND r.status = '예정'
                    AND r.announce_date IS NOT NULL) AS next_announce,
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


def company_quarters(ticker: str, n: int = 8) -> dict:
    """분기 실적 궤적. 분기 기준은 실적 발표 표(fin_reports: 회사의 회계연도·분기)이고,
    매출·매출총이익·영업이익·순이익은 발표 당시 값(SEC 원본), 나머지(연구개발비·설비투자 등)는 fin_quarters 에서."""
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
    for r in rows:
        if r["metric"] in core:
            continue
        for p in periods:
            if _near(r["period_end"], p, 10):
                table[p][r["metric"]] = r["value"]
                if r["derived"]:
                    table[p].setdefault("derived", []).append(r["metric"])
                if r["metric"] == "revenue" and "label" not in table[p]:
                    table[p]["label"] = f"FY{str(r['fy'])[-2:]} {r['fp']}" if r["fy"] else p[:7]
    out = []
    for p in periods:
        t = table[p]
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
    return {"company": comp[0], "quarters": out, "labels": METRIC_LABEL, "guidance": list_guidance(ticker)}


def _pct(a: Optional[float], b: Optional[float]) -> Optional[float]:
    if a is None or b is None or b == 0:
        return None
    return round((a - b) / abs(b) * 100, 2)


def company_reports(ticker: str, n: int = 12) -> dict:
    """실적 발표 표: 회계연도·분기마다 발표일, 발표 수치(SEC 원본), 컨센서스(Alpha Vantage), 차이, 검증."""
    ticker = ticker.upper()
    comp = _q("SELECT * FROM fin_companies WHERE ticker = ?", (ticker,))
    if not comp:
        raise FinanceError(f"{ticker}: 아직 받은 적이 없는 회사입니다.")
    c = comp[0]
    c["indexes"] = index_of(ticker)
    c["fye_label"] = _fye_label(c.get("fye"))
    rows = _q("SELECT * FROM fin_reports WHERE ticker = ? ORDER BY fy DESC, fq DESC", (ticker,))
    out, upcoming = [], []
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
        r.pop("rev_alts", None)
        sf = r.get("split_factor") or 1
        r["eps_gaap_now"] = round(r["eps_gaap"] / sf, 4) if r["eps_gaap"] is not None else None
        r["rev_surprise"] = _pct(r["revenue"], r["rev_est"])
        r["eps_surprise"] = _pct(r["eps_adj"], r["eps_est"])
        rev = r["revenue"]
        for m, k in (("gross_profit", "gross_margin"), ("op_income", "op_margin"), ("net_income", "net_margin")):
            r[k] = round(r[m] / rev * 100, 1) if rev and r[m] is not None else None
        (upcoming if r["status"] == "예정" else out).append(r)
    from app.modules.finance.collect import av_budget
    try:
        b = av_budget()
    except FinanceError:
        b = {}
    cached = {x["fn"]: x["fetched_at"] for x in _q("SELECT fn, fetched_at FROM fin_av_cache WHERE ticker = ?", (ticker,))}
    return {"company": c, "reports": out[:n], "upcoming": sorted(upcoming, key=lambda r: (r["fy"], r["fq"])),
            "total": len(out), "av_fetched": cached,
            "consensus": {"has_key": b.get("has_key"), "used_today": b.get("used"), "limit": b.get("limit")},
            "sources": {"발표 수치": "SEC 10-Q·10-K 원본 (그 분기를 처음 보고한 서류의 값)",
                        "실적발표일": "SEC 8-K 항목 2.02 제출 시각 (미국 동부 시각), 장전·장후는 Alpha Vantage 공지 기준",
                        "조정 EPS·컨센서스·예정일": "Alpha Vantage (EARNINGS, EARNINGS_ESTIMATES, EARNINGS_CALENDAR)",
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

def add_edge_candidate(src: str, dst: str, kind: str, confidence: str, created_by: str,
                       source_url: Optional[str] = None, section: Optional[str] = None,
                       as_of: Optional[str] = None, note: Optional[str] = None) -> dict:
    src, dst = src.upper().strip(), dst.upper().strip()
    if not src or not dst or src == dst:
        raise FinanceError("서로 다른 두 회사(티커)가 필요합니다.")
    if kind not in EDGE_KINDS:
        raise FinanceError(f"관계 종류는 {EDGE_KINDS} 중 하나")
    if confidence not in ("공시", "추정"):
        raise FinanceError("신뢰도는 '공시' 또는 '추정'")
    source_url = _clean(source_url)
    if confidence == "공시" and not (source_url and source_url.startswith(("http://", "https://"))):
        raise FinanceError("'공시' 관계는 출처 링크(공시 문서 주소)가 있어야 합니다. 없으면 '추정'으로 올려 주세요.")
    dup = _q("SELECT id FROM fin_edges WHERE src = ? AND dst = ? AND kind = ? AND status != '기각'", (src, dst, kind))
    if dup:
        raise FinanceError(f"같은 관계가 이미 있습니다 (#{dup[0]['id']}).")
    conn = get_conn()
    try:
        with conn:
            cur = conn.execute(
                "INSERT INTO fin_edges (src, dst, kind, source_url, section, confidence, as_of, note, created_by) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (src, dst, kind, source_url, _clean(section), confidence, _clean(as_of), _clean(note), created_by))
    finally:
        conn.close()
    return get_edge(cur.lastrowid)


def get_edge(eid: int) -> Optional[dict]:
    r = _q("SELECT * FROM fin_edges WHERE id = ?", (eid,))
    return r[0] if r else None


def list_edges(status: Optional[str] = None, ticker: Optional[str] = None) -> list[dict]:
    where, params = [], []
    if status:
        where.append("status = ?")
        params.append(status)
    if ticker:
        where.append("(src = ? OR dst = ?)")
        params += [ticker.upper()] * 2
    sql = "SELECT * FROM fin_edges" + (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY id DESC"
    return _q(sql, params)


def decide_edge(eid: int, decision: str, basis: str) -> dict:
    """병철의 채택·기각. 화면 버튼에서만 부른다."""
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
        body=f"관계 #{eid} {e['src']} →({e['kind']}) {e['dst']} [{e['confidence']}] → {decision} (이전: {e['status']})",
        basis=basis, replies_to=e["decision_note_id"])
    conn = get_conn()
    try:
        with conn:
            conn.execute("UPDATE fin_edges SET status = ?, decision_note_id = ?, updated_at = datetime('now', 'localtime') "
                         "WHERE id = ?", (decision, note["id"], eid))
    finally:
        conn.close()
    return get_edge(eid)


def graph(center: Optional[str] = None, hops: int = 1, kinds: Optional[list[str]] = None,
          include_candidates: bool = True) -> dict:
    statuses = ("채택", "후보") if include_candidates else ("채택",)
    edges = [e for e in _q("SELECT * FROM fin_edges") if e["status"] in statuses
             and (not kinds or e["kind"] in kinds)]
    if center:
        center = center.upper()
        keep, frontier = {center}, {center}
        for _ in range(max(1, min(hops, 3))):
            nxt = set()
            for e in edges:
                if e["src"] in frontier or e["dst"] in frontier:
                    nxt |= {e["src"], e["dst"]}
            frontier = nxt - keep
            keep |= nxt
        edges = [e for e in edges if e["src"] in keep and e["dst"] in keep]
    names = {c["ticker"]: c for c in _q("SELECT ticker, name, sector FROM fin_companies")}
    nodes = sorted({e["src"] for e in edges} | {e["dst"] for e in edges} | ({center} if center else set()))
    return {
        "nodes": [{"id": t, "name": (names.get(t) or {}).get("name"), "sector": (names.get(t) or {}).get("sector"),
                   "center": t == center} for t in nodes],
        "edges": edges,
    }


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
