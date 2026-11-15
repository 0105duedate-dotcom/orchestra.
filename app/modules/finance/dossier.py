"""기업 심층 분석 (스키마 v16, 병철 요청 2026-09).

흐름:
  1) 병철이 채팅에서 "○○ 심층 분석해줘" → Claude 가 add_dossier 로 등록하고 dossier_facts 로 숫자(재무 흐름·밸류에이션·컨센서스·
     관계·저장된 견해)를 받은 뒤, Bigdata.com·웹에서 10-K·실적 발표 통화·애널리스트 보고서·기사를 읽어 10개 칸을 쓴다(v41: 10번째 = 유튜브 영상의 논리와 투자 연결 — 새 영상이 나오면 trigger '영상' 판으로 그 칸만).
     start_version → save_section × 10 → finish_version(한눈에 요약). 시간이 걸려도 철저히.
  2) 분석 중인 회사는 새 분기 실적이 들어오면(fin_reports 에 매출이 채워지면) 정기 작업이 새 판을 쓴다(trigger='실적').
     바뀐 칸만 다시 쓰고 나머지는 지난 판에서 가져온다(carried). 판마다 '지난 판과 달라진 것'을 남긴다.
  3) 숫자는 여기서 계산한다(추측 없이 SEC 원본·토스증권 주가·Alpha Vantage 컨센서스). 글은 Claude 가 쓴다.
사라·팔라 같은 판단은 쓰지 않는다 — 숫자와 논리, 서로 다른 견해를 나란히 놓고 판단은 병철이 한다.
"""
import bisect
import json
import time
from datetime import date, timedelta
from typing import Optional

from app.core.db import get_conn
from app.modules.finance import collect, store
from app.modules.finance.collect import FinanceError

SECTIONS = [
    ("business", "사업 구조·매출 구성",
     "무엇으로 돈을 버는가: 사업부·제품·고객군·지역별 매출 비중과 최근 2~3년 변화(10-K 부문 주석, 최근 분기 발표). "
     "돈 버는 방식(판매·구독·수수료·라이선스), 가격과 물량 중 무엇이 매출을 움직이는지."),
    ("financials", "재무제표 흐름",
     "facts.financials 의 숫자로: 매출 성장(가속·감속), 마진(총이익·영업·순이익), 비용 구조(연구개발·판관비), 현금 전환(영업현금흐름 vs 순이익), "
     "설비투자와 잉여현금흐름, 재고·매출채권, 주식보상, 재무 상태(순현금·순부채). 숫자만 늘어놓지 말고 무엇이 그 흐름을 만들었는지 설명. "
     "facts.financials.signals 를 확인하고 설명한다. 빈칸을 남기지 않는다(병철 요청 2026-10-11): facts.financials.notes(계산하거나 다른 출처로 "
     "메운 지표 — 정의가 어떻게 다른지 한 줄씩 밝힘)와 blanks(비어 있는 지표 — 10-Q·10-K 원문에서 찾아 출처와 함께 채우거나, "
     "회사가 그 항목을 적지 않는 이유를 적음)를 본문에 다룬다. 부문별 매출·이익처럼 facts 에 없는 표도 원문에서 가져와 채운다."),
    ("industry", "업종 특성",
     "이 업종이 돈을 버는 구조, 경기에 얼마나 민감한가(사이클), 경쟁 구도와 점유율, 진입 장벽, 규제, 기술 변화, 공급망 병목, 업종 성장률."),
    ("moat", "기술적 해자",
     "무엇이 경쟁자를 막는가: 기술·특허·생태계(개발자·소프트웨어)·전환 비용·규모의 경제·네트워크 효과·장기 계약·브랜드. "
     "증거(숫자·사례)와 함께, 해자가 약해지고 있다는 신호도 적는다."),
    ("relations", "다른 기업과의 관계",
     "핵심 고객(매출 집중도)·공급사(의존도)·경쟁사·제휴·투자. 누가 협상력을 쥐는가, '고객이면서 경쟁사'인 곳. "
     "분석하며 찾은 관계는 add_edge_candidate(why 포함)로 관계도에도 올린다(이 회사와의 관계는 범위 밖 회사도 가능)."),
    ("management", "경영진·자본 배분",
     "CEO·CFO 이력과 재임 기간, 보상 구조(무엇에 연동되나), 돈을 어디에 쓰는가(설비투자·연구개발·자사주·배당·인수합병, facts 의 숫자), "
     "과거 가이던스·약속을 얼마나 지켰나."),
    ("analysts", "애널리스트 보고서",
     "최근 3개월 기관·애널리스트 견해: 강세 논리와 약세 논리, 목표가 범위, 등급 분포, 컨센서스(facts.estimates)가 올라가는지 내려가는지. "
     "기관·날짜·출처를 밝히고 요약만(원문 복사 금지). 저장할 만한 견해는 add_market_view 로도 넣는다."),
    ("risks", "리스크와 반대 논리",
     "10-K 위험 요인 중 실제로 중요한 것, 약세론자·공매도 쪽 논리, '무엇이 틀리면 이 회사 이야기가 깨지는가', 확인할 방법."),
    ("valuation", "밸류에이션 숫자·체크포인트",
     "facts.valuation 의 숫자(PER·선행 PER·PSR·EV/EBITDA·FCF 수익률)를 과거 범위(history)·동종 회사(peers)와 견주고, 지금 주가가 어떤 성장을 "
     "가정하는지 설명. 사라·팔라 판단은 쓰지 않는다. 끝에 체크포인트: 다음 실적 발표일, 그때 볼 지표, 예정된 이벤트."),
    ("youtube", "유튜브 종합 보고서 — 영상들이 말하는 이 회사",   # v41 (병철 2026-10-25 '영상 요약을 투자의견에 연결 — 심층분석서에 녹여지도록')
     # v41.2 (병철 2026-10-25 '영상들을 낱개로 병렬로 보여 주지 말고, 내용을 통합해 하나의 보고서로 쭉 읽히게 — 애널리스트 보고서처럼')
     "facts.youtube_videos(이 회사가 나온 경제 유튜브 영상의 요약·주장·숫자·금융 렌즈)와 youtube_charts(화면 장표)를 한데 녹여, "
     "애널리스트 보고서처럼 처음부터 끝까지 이어 읽히는 한 편의 글로 쓴다. 영상을 하나씩 나열하지 않는다(영상 1 은…, 영상 2 는… 금지) — "
     "여러 영상이 같은 이야기를 하면 하나의 논지로 묶고, 엇갈리면 그 갈림을 논점으로 세운다. 보통 1,500~3,000자, 이 순서의 소제목(###)으로: "
     "① 요약 — 영상들이 모이는 핵심 논지 3~5문장(판단이 아니라 '시장 이야기꾼들이 이 회사를 어떻게 보고 있나') "
     "② 핵심 논지 — 이 회사 이야기의 논리 사슬(전제 → 근거 → 그래서), 낯선 개념은 먼저 풀어 씀 "
     "③ 촉매와 성장 동력 — 영상들이 꼽는 앞으로의 사건·숫자 "
     "④ 강세 논리 vs 약세 논리 — 영상끼리, 또는 영상과 애널리스트 칸이 엇갈리는 곳을 나란히 "
     "⑤ 숫자로 맞춰 보기 — 영상의 주장을 이 심층 분석의 financials·valuation·컨센서스와 맞대어 맞는지·과장인지(공시·원자료로 확인한 값만) "
     "⑥ 거시·섹터 흐름 속 이 회사 — 장표·금리·업황 이야기와 이어서 "
     "⑦ 확인할 것 — 날짜와 지표(lens_checkpoints 를 묶어서) ⑧ 큰 그림. "
     "근거는 문장 안에 '(채널, 날짜, [시각](영상 시각 링크))'처럼 짧게 달고, sources 에도 영상 주소를 넣는다. 사실·의견·전망을 구분하고, "
     "how='자막' 영상은 화면을 보지 않고 자막으로 정리한 것임을 감안한다. 사라·팔라는 쓰지 않는다. 이 회사가 나온 영상이 없으면 "
     "'최근 요약된 영상 중 이 회사를 다룬 것이 없음'과 같은 섹터 장표(youtube_charts.sector_charts)에서 읽히는 업황 이야기를 같은 순서로 쓴다."),
]
SECTION_KEYS = [k for k, _, _ in SECTIONS]
MUST_ON_REPORT = ["financials", "analysts", "risks", "valuation"]   # 실적 판에서 반드시 다시 쓰는 칸
MUST_ON_VIDEO = ["youtube"]          # v41 '영상' 판(새 유튜브 영상이 나옴)에서 반드시 다시 쓰는 칸
TRIGGERS = ("요청", "실적", "다시", "영상")
SECTION_TITLE = {k: t for k, t, _ in SECTIONS}
RULES = [
    "숫자는 dossier_facts 의 값을 쓰고, 그 밖의 숫자는 출처(문서 이름·날짜·주소)를 sources 에 적는다. 추측으로 채우지 않는다.",
    "원문을 옮기지 않는다 — Claude 의 말로 요약, 인용은 한 대목 300자 이하.",
    "사라·팔라·목표 비중 같은 투자 판단은 쓰지 않는다. 강세·약세 논리를 나란히 놓고 판단은 병철이 한다.",
    "쉬운 말로. 전문 용어는 처음 나올 때 한 번 풀어 쓴다(예: EV/EBITDA = 회사를 통째로 살 때 값이 한 해 현금 이익의 몇 배인가).",
    "Bigdata.com 을 쓰면 그 이름 그대로 쓰고 https://bigdata.com 을 sources 에 넣는다.",
    "갱신(실적) 판에서는 바뀐 칸만 다시 쓰고 delta 에 '지난 판과 달라진 점'을 적는다. 재무·애널리스트·밸류에이션·리스크는 매번 다시 본다.",
    "미루지 않는다(병철 2026-10-12 '다음 판 같은 소리 하지 말고 매번 다 채워'): '다음 판에서 채울 것'·'확인하지 못함' 같은 빈칸을 남기지 않는다. "
    "facts 에 없거나 한 출처가 막히면 다른 출처(10-Q·10-K·S-1·DEF 14A 원문, 실적 발표문·주주 서한, 통화, 보도, 애널리스트 자료)로 끝까지 찾아 채운다. "
    "회사가 정말 공시하지 않는 항목이면 '회사가 공시하지 않음'과 그 이유를 적는다. 미루는 말이 들어간 칸은 저장이 거절된다.",
]
DEFER_WORDS = ("다음 판", "다음에 채", "채울 것", "채울 거리", "확인하지 못", "확인 못", "읽지 못", "못 읽", "찾지 못", "못 찾",
               "추후 보완", "나중에 채", "이번 판에서는")
FLOWS = ("revenue", "gross_profit", "op_income", "net_income", "rnd", "sga", "capex", "ocf", "fcf", "sbc", "da", "buyback",
         "dividends", "ebitda")
INSTANTS = ("cash", "st_invest", "debt", "equity", "inventory", "receivables", "shares_out")


def _q(sql: str, params=()) -> list[dict]:
    conn = get_conn()
    try:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]
    finally:
        conn.close()


def _clean(s: Optional[str]) -> Optional[str]:
    s = (s or "").strip()
    return s or None


def _ratio(a, b, pct=True, nd=1):
    if a is None or b in (None, 0):
        return None
    return round(a / b * (100 if pct else 1), nd)


# ---------------------------------------------------------------- 주가 (토스증권 일봉, fin_daily 'PX:티커')

def ensure_prices(ticker: str, years: int = 3) -> dict:
    """최근 몇 년 일별 종가. 마지막 값이 4일보다 오래되면 새로 받는다(실패해도 있는 값은 쓴다)."""
    sid = f"PX:{ticker}"
    rows = [(r["date"], r["value"]) for r in _q("SELECT date, value FROM fin_daily WHERE series_id = ? ORDER BY date", (sid,))]
    want_from = (date.today() - timedelta(days=int(365.25 * years))).isoformat()
    err = None
    stale = not rows or rows[-1][0] < (date.today() - timedelta(days=4)).isoformat() or rows[0][0] > want_from
    if stale:
        try:
            start = want_from if (not rows or rows[0][0] > want_from) else rows[-1][0]
            got = collect.fetch_daily_closes(ticker, start)
            collect._save_daily(sid, got)
            rows = [(r["date"], r["value"]) for r in _q("SELECT date, value FROM fin_daily WHERE series_id = ? ORDER BY date", (sid,))]
        except FinanceError as e:
            err = str(e)
        except Exception as e:  # 네트워크 등 — 있는 값으로
            err = f"{type(e).__name__} {e}"
    return {"rows": rows, "error": err, "source": collect.price_source()}


def _price_on(rows: list, day: str) -> Optional[float]:
    if not rows:
        return None
    i = bisect.bisect_right([d for d, _ in rows], day) - 1
    return rows[i][1] if i >= 0 else None


# ---------------------------------------------------------------- 재무 흐름

def _fy_of(label: str) -> Optional[str]:
    # 'FY26 Q1' → 'FY26'
    return label.split()[0] if label and label.startswith("FY") and " " in label else None


def _shares_rows(ticker: str) -> list[tuple[str, float]]:
    """발행 주식 수(10-Q·10-K 표지, 표지 날짜 기준 — 분기 끝보다 몇 주 뒤)."""
    return [(r["period_end"], r["value"]) for r in
            _q("SELECT period_end, value FROM fin_quarters WHERE ticker = ? AND metric = 'shares_out' ORDER BY period_end", (ticker,))]


def _shares_near(rows: list, day: str) -> Optional[float]:
    """분기 끝 뒤 75일 안의 첫 표지 값, 없으면 그 전 120일 안의 마지막 값."""
    d0 = date.fromisoformat(day)
    after = [v for d, v in rows if 0 <= (date.fromisoformat(d) - d0).days <= 75]
    if after:
        return after[0]
    before = [v for d, v in rows if 0 < (d0 - date.fromisoformat(d)).days <= 120]
    return before[-1] if before else None


def _near_value(vals: dict, day: str, back: int, tol: int = 10) -> Optional[float]:
    """day 에서 back 일 전(±tol 일)의 값."""
    target = date.fromisoformat(day) - timedelta(days=back)
    best = [(abs((date.fromisoformat(d) - target).days), v) for d, v in vals.items()]
    best = [b for b in best if b[0] <= tol]
    return min(best)[1] if best else None


def financials(ticker: str, n: int = 12) -> dict:
    """분기 흐름(최근 n분기) + TTM(최근 4분기 합) + 회계연도 합 + 눈에 띄는 신호. 금액 단위 달러."""
    ticker = store.norm_ticker(ticker)
    cq = store.company_quarters(ticker, n=n + 8)
    Q = cq["quarters"]
    sh = _shares_rows(ticker)
    revq = {r["period_end"]: r["value"] for r in
            _q("SELECT period_end, value FROM fin_quarters WHERE ticker = ? AND metric = 'revenue'", (ticker,)) if r["value"]}
    dil = {r["period_end"]: r["diluted_shares"] for r in
           _q("SELECT period_end, diluted_shares FROM fin_reports WHERE ticker = ? AND diluted_shares IS NOT NULL", (ticker,))}
    for i, q in enumerate(Q):
        # 주식 수: 표지 발행 주식 수 → 없으면 그 분기 발표 당시 희석 주식 수 (둘 다 그때 기준 — 분할 전 주가와 짝이 맞음)
        q["shares_out"] = _shares_near(sh, q["period_end"]) if sh else None
        if q["shares_out"] is None and dil.get(q["period_end"]):
            q["shares_out"], q["shares_kind"] = dil[q["period_end"]], "희석"
        rev = q.get("revenue")
        if q.get("op_income") is not None and q.get("da") is not None:
            q["ebitda"] = q["op_income"] + q["da"]
        prev = Q[i - 4] if i >= 4 else None
        if prev and rev and prev.get("revenue"):
            q["yoy"] = round((rev / prev["revenue"] - 1) * 100, 1)
        elif rev and q.get("period_end"):   # 지난해 같은 분기가 실적 표에 없으면(상장 직후) 같은 서류의 비교 기간 값으로
            py = _near_value(revq, q["period_end"], 365)
            if py:
                q["yoy"] = round((rev / py - 1) * 100, 1)
                q["yoy_from"] = "같은 서류의 지난해 비교 기간 값"
        q["rnd_pct"] = _ratio(q.get("rnd"), rev)
        q["sga_pct"] = _ratio(q.get("sga"), rev)
        q["capex_pct"] = _ratio(q.get("capex"), rev)
        q["fcf_margin"] = _ratio(q.get("fcf"), rev)
        q["sbc_pct"] = _ratio(q.get("sbc"), rev)
        q["cash_conv"] = _ratio(q.get("ocf"), q.get("net_income"), pct=False, nd=2) if (q.get("net_income") or 0) > 0 else None
        cogs = (rev - q["gross_profit"]) if rev is not None and q.get("gross_profit") is not None else None
        q["inv_days"] = round(q["inventory"] / (cogs / 91), 0) if q.get("inventory") and cogs and cogs > 0 else None
        q["dso"] = round(q["receivables"] / (rev / 91), 0) if q.get("receivables") and rev else None
        if q.get("cash") is not None or q.get("debt") is not None:
            q["net_cash"] = (q.get("cash") or 0) + (q.get("st_invest") or 0) - (q.get("debt") or 0)

    def ttm_at(i: int) -> Optional[dict]:
        if i < 3:
            return None
        part = Q[i - 3:i + 1]
        t = {"label": Q[i]["label"], "period_end": Q[i]["period_end"]}
        for k in FLOWS:
            vals = [x.get(k) for x in part]
            t[k] = sum(vals) if all(v is not None for v in vals) else None
        for k in INSTANTS + ("net_cash",):
            t[k] = Q[i].get(k)
        rev = t.get("revenue")
        for k, a in (("gross_margin", "gross_profit"), ("op_margin", "op_income"), ("net_margin", "net_income"),
                     ("fcf_margin", "fcf"), ("rnd_pct", "rnd"), ("capex_pct", "capex"), ("sbc_pct", "sbc")):
            t[k] = _ratio(t.get(a), rev)
        t["cash_conv"] = _ratio(t.get("ocf"), t.get("net_income"), pct=False, nd=2) if (t.get("net_income") or 0) > 0 else None
        t["shareholder_return"] = (t.get("buyback") or 0) + (t.get("dividends") or 0) if (t.get("buyback") is not None or t.get("dividends") is not None) else None
        return t

    last = len(Q) - 1
    ttm, ttm_prev = ttm_at(last), ttm_at(last - 4)
    if ttm and ttm_prev and ttm.get("revenue") and ttm_prev.get("revenue"):
        ttm["revenue_growth"] = round((ttm["revenue"] / ttm_prev["revenue"] - 1) * 100, 1)
    # 회계연도 합 (4분기가 모두 있는 해만)
    years: dict[str, list] = {}
    for q in Q:
        fy = _fy_of(q.get("label", ""))
        if fy:
            years.setdefault(fy, []).append(q)
    annual = []
    for fy, qs in years.items():
        if len(qs) == 4:
            row = {"fy": fy, "period_end": qs[-1]["period_end"]}
            for k in FLOWS:
                vals = [x.get(k) for x in qs]
                row[k] = sum(vals) if all(v is not None for v in vals) else None
            rev = row.get("revenue")
            row["op_margin"] = _ratio(row.get("op_income"), rev)
            row["net_margin"] = _ratio(row.get("net_income"), rev)
            row["fcf_margin"] = _ratio(row.get("fcf"), rev)
            annual.append(row)
    for i in range(1, len(annual)):
        a, b = annual[i - 1].get("revenue"), annual[i].get("revenue")
        if a and b:
            annual[i]["revenue_growth"] = round((b / a - 1) * 100, 1)
    shown = Q[-n:]
    return {"ticker": ticker, "company": cq["company"], "quarters": shown, "ttm": ttm, "ttm_prev": ttm_prev,
            "annual": annual, "signals": signals(Q, ttm, ttm_prev), "guidance": cq["guidance"], "unit": "USD",
            # v26: notes = 계산·다른 출처로 메운 지표의 정의, blanks = 그래도 비어 있는 지표 (글에서 밝히고 원문으로 채울 것)
            "notes": cq.get("notes") or [], "blanks": cq.get("blanks") or {}}


def signals(Q: list[dict], ttm: Optional[dict], ttm_prev: Optional[dict]) -> list[dict]:
    """재무 흐름에서 눈에 띄는 것 — 좋다·나쁘다가 아니라 '설명이 필요한 변화'."""
    out = []
    yoy = [q.get("yoy") for q in Q if q.get("yoy") is not None]
    if len(yoy) >= 3:
        a, b, c = yoy[-3:]
        if a < b < c:
            out.append({"key": "growth_up", "text": f"매출 증가율이 3분기 연속 빨라짐 ({a}% → {b}% → {c}%, 전년 같은 분기 대비)"})
        elif a > b > c:
            out.append({"key": "growth_down", "text": f"매출 증가율이 3분기 연속 느려짐 ({a}% → {b}% → {c}%, 전년 같은 분기 대비)"})
    if len(Q) >= 5 and Q[-1].get("op_margin") is not None and Q[-5].get("op_margin") is not None:
        d = round(Q[-1]["op_margin"] - Q[-5]["op_margin"], 1)
        if abs(d) >= 3:
            out.append({"key": "op_margin", "text": f"영업이익률이 1년 전보다 {'+' if d > 0 else ''}{d}%p ({Q[-5]['op_margin']}% → {Q[-1]['op_margin']}%)"})
    if ttm and ttm.get("cash_conv") is not None:
        c = ttm["cash_conv"]
        if c < 0.8:
            out.append({"key": "cash_low", "text": f"최근 1년 영업현금흐름이 순이익의 {c}배 — 이익만큼 현금이 들어오지 않음 (재고·매출채권 증가 등 확인)"})
        elif c > 1.4:
            out.append({"key": "cash_high", "text": f"최근 1년 영업현금흐름이 순이익의 {c}배 — 감가상각·주식보상·선수금 등으로 현금이 이익보다 많음"})
    for k, name in (("inv_days", "재고일수"), ("dso", "매출채권 회수일수")):
        if len(Q) >= 5 and Q[-1].get(k) is not None and Q[-5].get(k) is not None:
            d = Q[-1][k] - Q[-5][k]
            if abs(d) >= 15:
                out.append({"key": k, "text": f"{name}가 1년 전보다 {'+' if d > 0 else ''}{int(d)}일 ({int(Q[-5][k])}일 → {int(Q[-1][k])}일)"})
    if ttm and ttm.get("sbc_pct") is not None and ttm["sbc_pct"] >= 8:
        out.append({"key": "sbc", "text": f"주식보상 비용이 매출의 {ttm['sbc_pct']}% — 순이익·FCF 에 비해 주주 가치 희석이 큼"})
    if ttm and ttm_prev and ttm.get("capex_pct") is not None and ttm_prev.get("capex_pct") is not None:
        d = round(ttm["capex_pct"] - ttm_prev["capex_pct"], 1)
        if abs(d) >= 3:
            out.append({"key": "capex", "text": f"매출 대비 설비투자가 1년 새 {'+' if d > 0 else ''}{d}%p ({ttm_prev['capex_pct']}% → {ttm['capex_pct']}%)"})
    if ttm and ttm.get("net_cash") is not None:
        nc = ttm["net_cash"]
        out.append({"key": "net_cash", "text": f"{'순현금' if nc >= 0 else '순부채'} {abs(nc) / 1e9:,.1f}B 달러 (현금+단기투자 − 장기부채, 최근 분기 말)"})
    if ttm and ttm.get("shareholder_return") and ttm.get("fcf"):
        r = round(ttm["shareholder_return"] / ttm["fcf"] * 100) if ttm["fcf"] > 0 else None
        if r is not None:
            out.append({"key": "return", "text": f"최근 1년 자사주·배당으로 {ttm['shareholder_return'] / 1e9:,.1f}B 달러 — 잉여현금흐름의 {r}%"})
    return out


# ---------------------------------------------------------------- 밸류에이션

def _forward_eps(ticker: str) -> dict:
    rows = _q("SELECT stage, eps_avg, eps_n, fy FROM fin_estimates WHERE ticker = ? AND horizon = '연간' ORDER BY period_end", (ticker,))
    out = {}
    for r in rows:
        if r["eps_avg"] is None:
            continue
        if "다음" in (r["stage"] or ""):
            out["next_fy"] = r
        elif "이번" in (r["stage"] or ""):
            out["this_fy"] = r
    return out


def valuation_one(ticker: str, with_history: bool = False) -> dict:
    """PER·선행 PER·PSR·EV/EBITDA·FCF 수익률. 시가총액 = 최근 종가 × 발행 주식 수(없으면 희석 주식 수) — 근사."""
    ticker = store.norm_ticker(ticker)
    ensure_company(ticker)   # 동종 회사가 아직 없으면 SEC 에서 받는다 (몇 초)
    fin = financials(ticker, n=16)
    px = ensure_prices(ticker)
    rows = px["rows"]
    out = {"ticker": ticker, "name": store.company_names([ticker])[ticker], "price_source": px["source"],
           "price_error": px["error"]}
    ttm = fin["ttm"] or {}
    Q = fin["quarters"]
    sh_rows = _shares_rows(ticker)
    diluted = _q("SELECT diluted_shares FROM fin_reports WHERE ticker = ? AND diluted_shares IS NOT NULL ORDER BY period_end DESC LIMIT 1",
                 (ticker,))
    # 지금 시가총액: 가장 최근 표지 발행 주식 수 → 없으면 최근 분기 희석 주식 수
    shares = (sh_rows[-1][1] if sh_rows else None) or (diluted[0]["diluted_shares"] if diluted else None)
    out["shares_kind"] = "발행" if sh_rows else ("희석" if diluted else None)
    if not rows or not shares:
        out["note"] = "주가나 주식 수가 없어 계산하지 못함" + (f" ({px['error']})" if px["error"] else "")
        return out
    price_date, price = rows[-1]
    mcap = price * shares
    bal = ttm or (Q[-1] if Q else {})   # 잔액은 TTM 이 없어도(상장 직후 — 분기 하나뿐) 최근 분기 말 값으로 (2026-10 SPCX: EV = 시가총액이던 버그)
    ev = mcap - (bal.get("cash") or 0) - (bal.get("st_invest") or 0) + (bal.get("debt") or 0)
    fwd = _forward_eps(ticker)
    out.update({
        "price": price, "price_date": price_date, "shares": shares, "market_cap": mcap, "ev": ev,
        "pe": round(mcap / ttm["net_income"], 1) if (ttm.get("net_income") or 0) > 0 else None,
        "ps": round(mcap / ttm["revenue"], 2) if ttm.get("revenue") else None,
        "ev_ebitda": round(ev / ttm["ebitda"], 1) if (ttm.get("ebitda") or 0) > 0 else None,
        "fcf_yield": round(ttm["fcf"] / mcap * 100, 2) if ttm.get("fcf") is not None else None,
        "fwd_pe": round(price / fwd["next_fy"]["eps_avg"], 1) if fwd.get("next_fy") and fwd["next_fy"]["eps_avg"] > 0 else None,
        "fwd_pe_this": round(price / fwd["this_fy"]["eps_avg"], 1) if fwd.get("this_fy") and fwd["this_fy"]["eps_avg"] > 0 else None,
        "fwd_eps": {k: {"eps": v["eps_avg"], "n": v["eps_n"], "fy": v["fy"]} for k, v in fwd.items()},
        "revenue_growth": ttm.get("revenue_growth"), "op_margin": ttm.get("op_margin"), "fcf_margin": ttm.get("fcf_margin"),
        "ttm_label": ttm.get("label"),
    })
    if not ttm and Q:   # 1년치가 없으면 '연환산'(최근 분기 × 4)을 따로 — 성장 중인 회사는 1년 실적보다 크게 나옴을 밝힘
        last = Q[-1]
        rr = {k: last[k] * 4 for k in ("revenue", "op_income", "net_income", "ebitda") if last.get(k) is not None}
        out["run_rate"] = {
            "label": f"{last.get('label')} × 4", "basis": "최근 분기 × 4 (1년 실적이 아직 없음)", **rr,
            "ps": round(mcap / rr["revenue"], 2) if rr.get("revenue") else None,
            "pe": round(mcap / rr["net_income"], 1) if (rr.get("net_income") or 0) > 0 else None,
            "ev_ebitda": round(ev / rr["ebitda"], 1) if (rr.get("ebitda") or 0) > 0 else None,
            "revenue_growth": last.get("yoy"),
        }
    if with_history:
        hist = []
        for i in range(3, len(Q)):
            part = Q[i - 3:i + 1]
            ni = [x.get("net_income") for x in part]
            rv = [x.get("revenue") for x in part]
            p = _price_on(rows, Q[i]["period_end"])
            sh = Q[i].get("shares_out")   # 그때 주식 수만 (분할 전 주가 × 지금 주식 수는 틀린 값이 됨)
            if p is None or not sh or rows[0][0] > Q[i]["period_end"]:
                continue
            m = p * sh
            h = {"label": Q[i]["label"], "period_end": Q[i]["period_end"], "price": p}
            if all(v is not None for v in ni) and sum(ni) > 0:
                h["pe"] = round(m / sum(ni), 1)
            if all(v is not None for v in rv) and sum(rv) > 0:
                h["ps"] = round(m / sum(rv), 2)
            hist.append(h)
        out["history"] = hist
        pes = [h["pe"] for h in hist if h.get("pe")]
        if pes:
            out["pe_range"] = {"min": min(pes), "max": max(pes), "median": sorted(pes)[len(pes) // 2], "n": len(pes)}
    return out


def valuation(ticker: str, peers: Optional[list[str]] = None) -> dict:
    main = valuation_one(ticker, with_history=True)
    out = {"company": main, "peers": [], "errors": []}
    for p in (peers or [])[:6]:
        try:
            out["peers"].append(valuation_one(p))
        except (FinanceError, Exception) as e:   # 한 회사가 안 돼도 나머지는
            out["errors"].append(f"{p}: {e}")
    out["note"] = ("시가총액 = 최근 종가 × 발행 주식 수(근사). PER = 시가총액 ÷ 최근 1년 순이익, 선행 PER = 주가 ÷ 다음 회계연도 EPS 컨센서스, "
                   "EV = 시가총액 − 현금·단기투자 + 장기부채, EBITDA = 영업이익 + 감가상각. 판단이 아니라 비교용 숫자.")
    return out


# ---------------------------------------------------------------- 분석 중인 회사 · 판 · 칸

def _dossier(ticker: str) -> dict:
    r = _q("SELECT * FROM fin_dossiers WHERE ticker = ?", (ticker,))
    if not r:
        raise FinanceError(f"{ticker} 는 심층 분석 목록에 없습니다. add_dossier 로 먼저 등록하세요.")
    d = r[0]
    d["peers"] = json.loads(d["peers"] or "[]")
    return d


NEW_METRICS = ("cash", "sga", "sbc", "da", "shares_out")   # v16 에서 새로 받는 지표
_retried: dict[str, float] = {}   # 지표 판(METRICS_V)을 맞추려다 실패한 때 — 같은 회사를 연달아 다시 받지 않게


def ensure_company(t: str, required: bool = True) -> None:
    """SEC 자료가 없거나 v16 새 지표(현금·판관비·주식보상·감가상각·발행 주식 수)가 아직 없으면 지금 받는다 (몇 초).
    지표 목록이 늘어난 뒤(collect.METRICS_V) 아직 다시 받지 않은 회사도 한 번 받는다 — 빈칸 메우기 재료(v26)가 들어오게.
    required=False 면 실패해도 넘어간다 (있는 숫자로 계산)."""
    have = _q("SELECT 1 FROM fin_companies WHERE ticker = ?", (t,))
    newm = _q(f"SELECT 1 FROM fin_quarters WHERE ticker = ? AND metric IN ({','.join('?' * len(NEW_METRICS))}) LIMIT 1", (t, *NEW_METRICS))
    fresh = (store.get_setting("metrics_v") or {}).get(t, 0) >= collect.METRICS_V
    if have and newm and fresh:
        return
    if have and newm and time.time() - _retried.get(t, 0) < 600:   # 방금 받다 실패했으면(네트워크 등) 10분은 있는 숫자로
        return
    try:
        collect.refresh_company(t)
    except Exception:
        _retried[t] = time.time()
        if required and not have:
            raise


def add_dossier(ticker: str, note: Optional[str] = None, peers: Optional[list[str]] = None, created_by: str = "claude") -> dict:
    """분석할 회사 등록 (이미 있으면 메모·동종 회사만 보탬). SEC 자료가 없으면 바로 받는다 — 미국 공시 기업만."""
    t = store.norm_ticker(ticker)
    ensure_company(t)
    if not _q("SELECT 1 FROM fin_quarters WHERE ticker = ? AND metric = 'revenue' LIMIT 1", (t,)):
        raise FinanceError(f"{t}: SEC 에 분기 숫자(10-Q)가 없습니다 — 미국 공시 기업만 심층 분석합니다 (외국 기업 20-F 는 분기 숫자가 없음).")
    pe = json.dumps(sorted({store.norm_ticker(p) for p in (peers or []) if p and store.norm_ticker(p) != t}))
    conn = get_conn()
    try:
        with conn:
            conn.execute("INSERT INTO fin_dossiers (ticker, note, peers, created_by) VALUES (?, ?, ?, ?) ON CONFLICT(ticker) DO UPDATE SET "
                         "note = COALESCE(excluded.note, note), peers = CASE WHEN excluded.peers != '[]' THEN excluded.peers ELSE peers END, "
                         "status = '분석 중', updated_at = datetime('now', 'localtime')", (t, _clean(note), pe, created_by))
    finally:
        conn.close()
    return get_dossier(t)


def set_dossier(ticker: str, status: Optional[str] = None, peers: Optional[list[str]] = None) -> dict:
    t = store.norm_ticker(ticker)
    _dossier(t)
    conn = get_conn()
    try:
        with conn:
            if status:
                if status not in ("분석 중", "멈춤"):
                    raise FinanceError("상태는 분석 중 · 멈춤")
                conn.execute("UPDATE fin_dossiers SET status = ?, updated_at = datetime('now', 'localtime') WHERE ticker = ?", (status, t))
            if peers is not None:
                conn.execute("UPDATE fin_dossiers SET peers = ?, updated_at = datetime('now', 'localtime') WHERE ticker = ?",
                             (json.dumps(sorted({store.norm_ticker(p) for p in peers if p})), t))
    finally:
        conn.close()
    return get_dossier(t)


def delete_dossier(ticker: str) -> None:
    conn = get_conn()
    try:
        with conn:
            conn.execute("DELETE FROM fin_dossiers WHERE ticker = ?", (store.norm_ticker(ticker),))
    finally:
        conn.close()


def _latest_report(ticker: str) -> Optional[dict]:
    """숫자가 들어온 가장 최근 분기 (발표 + 매출 있음)."""
    r = _q("SELECT fy, fq, period_end, announce_date FROM fin_reports WHERE ticker = ? AND status = '발표' AND revenue IS NOT NULL "
           "ORDER BY period_end DESC LIMIT 1", (ticker,))
    if not r:
        return None
    r = r[0]
    r["label"] = f"FY{str(r['fy'])[-2:]} Q{r['fq']}"   # company_quarters 와 같은 모양 (FY27 Q2)
    return r


def _versions(ticker: str) -> list[dict]:
    return _q("SELECT id, ticker, n, trigger, state, as_of_period, as_of_end, summary, changes, created_by, created_at, finished_at "
              "FROM fin_dossier_versions WHERE ticker = ? ORDER BY n", (ticker,))


def _sections(vid: int) -> dict:
    out = {}
    for r in _q("SELECT * FROM fin_dossier_sections WHERE version_id = ?", (vid,)):
        r["sources"] = json.loads(r["sources"] or "[]")
        r["title"] = SECTION_TITLE.get(r["key"], r["key"])
        out[r["key"]] = r
    return out


def get_dossier(ticker: str, n: Optional[int] = None) -> dict:
    """회사 한 곳: 상태·판 목록·고른 판(없으면 가장 최근 완성 판, 없으면 작성 중)의 칸과 숫자."""
    t = store.norm_ticker(ticker)
    d = _dossier(t)
    vs = _versions(t)
    d["name"] = store.company_names([t])[t]
    d["versions"] = vs
    pick = None
    if n is not None:
        pick = next((v for v in vs if v["n"] == n), None)
    else:
        pick = next((v for v in reversed(vs) if v["state"] == "완성"), None) or (vs[-1] if vs else None)
    if pick:
        row = _q("SELECT facts FROM fin_dossier_versions WHERE id = ?", (pick["id"],))[0]
        pick = {**pick, "facts": json.loads(row["facts"] or "{}"), "sections": _sections(pick["id"])}
        pick["missing"] = [k for k in SECTION_KEYS if k not in pick["sections"]]
    d["version"] = pick
    d["section_order"] = [{"key": k, "title": t2} for k, t2, _ in SECTIONS]
    uni = store.universe()
    d["universe"] = uni.get(t)
    d["latest_report"] = _latest_report(t)
    return d


def list_dossiers() -> list[dict]:
    out = []
    names = store.company_names()
    for d in _q("SELECT * FROM fin_dossiers ORDER BY updated_at DESC"):
        vs = _versions(d["ticker"])
        done = [v for v in vs if v["state"] == "완성"]
        last = done[-1] if done else None
        out.append({"ticker": d["ticker"], "name": names.get(d["ticker"], d["ticker"]), "status": d["status"], "note": d["note"],
                    "versions": len(vs), "drafting": any(v["state"] == "작성 중" for v in vs),
                    "last_n": last["n"] if last else None, "as_of_period": last["as_of_period"] if last else None,
                    "finished_at": last["finished_at"] if last else None,
                    "summary": (last["summary"] or "")[:180] if last else None, "created_at": d["created_at"]})
    return out


def ensure_consensus(t: str) -> None:
    """심층 분석 회사의 연간 컨센서스(이번·다음 회계연도 EPS)가 아직 없으면 지금 받는다 (Alpha Vantage 최대 3번, 예산 안).
    새로 등록한 회사는 하루 한 번 받기 전까지 선행 PER 이 비어 있던 것을 막는다 (2026-10 NFLX·SPCX)."""
    if _q("SELECT 1 FROM fin_estimates WHERE ticker = ? AND horizon != '분기' LIMIT 1", (t,)):
        return
    if _q("SELECT 1 FROM fin_av_cache WHERE ticker = ? AND fn = 'EARNINGS_ESTIMATES' AND fetched_at >= date('now', 'localtime')", (t,)):
        return   # 오늘 이미 받았는데도 없으면(추정치 없는 회사) 다시 부르지 않음
    try:
        collect.refresh_consensus([t], max_calls=3)
    except Exception:   # 키 없음·예산·네트워크 — 있는 숫자로
        pass


def facts(ticker: str) -> dict:
    """Claude 가 쓰기 전에 읽는 숫자와 자료 한 묶음."""
    t = store.norm_ticker(ticker)
    d = _dossier(t)
    ensure_company(t, required=False)
    ensure_consensus(t)
    fin = financials(t, n=12)
    val = valuation(t, d["peers"])
    est = _q("SELECT * FROM fin_estimates WHERE ticker = ? ORDER BY CASE horizon WHEN '분기' THEN 0 ELSE 1 END, period_end", (t,))
    uni = store.universe().get(t)
    rel = store.company_relations(t)
    views = store.list_views("기업", t, 20)
    prev = next((v for v in reversed(_versions(t)) if v["state"] == "완성"), None)
    return {
        "ticker": t, "name": store.company_names([t])[t], "note": d["note"], "peers": d["peers"],
        "company": fin["company"], "sector": (uni or {}).get("sector_ko"), "sub_industry": (uni or {}).get("sub_industry"),
        "indexes": store.index_of(t), "latest_report": _latest_report(t),
        "financials": fin, "valuation": val, "estimates": est,
        "next_announce": next((e["announce_date"] for e in est if e["horizon"] == "분기" and e.get("announce_date")), None),
        "relations": {"counterparts": [{k: g[k] for k in ("ticker", "name", "roles", "summary", "mixed")}
                                       | {"edges": [e["sentence"] + (f" — 왜? {e['why']}" if e.get("why") else "") for e in g["edges"]]}
                                       for g in rel["counterparts"]], "summary": rel["summary"]},
        "market_views": [{k: v[k] for k in ("house", "analyst", "stance", "summary", "key_numbers", "as_of", "url")} for v in views],
        "previous": ({"n": prev["n"], "as_of_period": prev["as_of_period"], "summary": prev["summary"],
                      "sections": {k: {"body": s["body"], "sources": s["sources"]} for k, s in _sections(prev["id"]).items()}}
                     if prev else None),
        "sections": [{"key": k, "title": t2, "what": g} for k, t2, g in SECTIONS],
        "rules": RULES,
        **_youtube_facts(t),
    }


def _youtube_facts(t: str) -> dict:
    """v41: 이 회사가 나온 유튜브 영상(요약·주장·금융 렌즈) — '유튜브 영상의 논리와 투자 연결' 칸의 자료."""
    try:
        from app.modules.youtube import dossier_link as YD
        prep = {}
        try:   # v51.1: 이 회사 영상의 금융 렌즈가 아직이면 쓰기 전에 하나 마저 (나머지는 뒤에서 — plan 이 미리 돌려 둠)
            prep = YD.prepare(t, budget_s=60, max_n=1)
            if prep.get("skipped") or prep.get("waiting"):
                YD.prepare_background([t])
        except Exception:   # noqa: BLE001
            pass
        vs = YD.videos(t, limit=12)
        return {"youtube_videos": {"count": len(vs), "items": [YD.brief(v) for v in vs], "rule": YD.RULE,
                                   **({"lens_pending": len(prep.get("skipped") or []) + len(prep.get("waiting") or [])} if prep else {})}}
    except Exception as e:   # noqa: BLE001
        return {"youtube_videos": {"count": 0, "items": [], "error": f"{type(e).__name__}: {e}"[:200]}}


def _youtube_due(t: str, last: Optional[dict]) -> Optional[str]:
    """새 영상 판이 필요한가 → 이유. 지난 완성 판 뒤에 이 회사 영상이 새로 요약됐거나, 지난 판에 영상 칸이 없는데 영상이 있음."""
    if not last:
        return None
    try:
        from app.modules.youtube import dossier_link as YD
        vs = YD.videos(t, limit=30)
    except Exception:   # noqa: BLE001
        return None
    if not vs:
        return None
    has = "youtube" in _sections(last["id"])
    newer = [v for v in vs if (v["summarized_at"] or "") > (last["finished_at"] or "")]
    if not has:
        return f"유튜브 영상 칸이 아직 없음 (이 회사 영상 {len(vs)}편)"
    if newer:
        return f"지난 판 뒤 새 유튜브 영상 {len(newer)}편 — " + " · ".join((v["title"] or "")[:30] for v in newer[:3])
    return None


def start_version(ticker: str, trigger: str = "요청", created_by: str = "claude") -> dict:
    """새 판 시작: 숫자 스냅숏을 저장하고, 지난 완성 판의 칸을 '가져옴'으로 복사해 둔다(갱신 때 바뀐 칸만 다시 쓰면 되게).
    작성 중인 판이 이미 있으면 그것을 이어서 쓴다."""
    t = store.norm_ticker(ticker)
    _dossier(t)
    if trigger not in TRIGGERS:
        raise FinanceError("trigger 는 요청 · 실적 · 다시 · 영상")
    vs = _versions(t)
    draft = next((v for v in vs if v["state"] == "작성 중"), None)
    if draft:
        return {"version_id": draft["id"], "n": draft["n"], "resumed": True, "have": list(_sections(draft["id"]).keys())}
    d = _dossier(t)
    ensure_company(t, required=False)
    fin = financials(t, n=12)
    val = valuation(t, d["peers"])
    lr = _latest_report(t)
    snap = {"financials": {k: fin[k] for k in ("quarters", "ttm", "ttm_prev", "annual", "signals", "notes", "blanks")},
            "valuation": val, "taken_at": date.today().isoformat()}
    prev = next((v for v in reversed(vs) if v["state"] == "완성"), None)
    conn = get_conn()
    try:
        with conn:
            n = (vs[-1]["n"] if vs else 0) + 1
            vid = conn.execute("INSERT INTO fin_dossier_versions (ticker, n, trigger, as_of_period, as_of_end, facts, created_by) "
                               "VALUES (?, ?, ?, ?, ?, ?, ?)",
                               (t, n, trigger, lr["label"] if lr else None, lr["period_end"] if lr else None,
                                json.dumps(snap, ensure_ascii=False, default=str), created_by)).lastrowid
            if prev:
                conn.execute("INSERT INTO fin_dossier_sections (version_id, key, body, delta, sources, carried) "
                             "SELECT ?, key, body, NULL, sources, 1 FROM fin_dossier_sections WHERE version_id = ?", (vid, prev["id"]))
    finally:
        conn.close()
    return {"version_id": vid, "n": n, "resumed": False, "as_of_period": lr["label"] if lr else None,
            "carried_from": prev["n"] if prev else None}


def _draft(ticker: str) -> dict:
    v = next((v for v in _versions(ticker) if v["state"] == "작성 중"), None)
    if not v:
        raise FinanceError(f"{ticker}: 작성 중인 판이 없습니다. start_dossier_version 으로 먼저 시작하세요.")
    return v


def _sources(src) -> str:
    out = []
    for s in src or []:
        if isinstance(s, dict) and (s.get("url") or s.get("title")):
            out.append({"title": _clean(s.get("title")) or s.get("url"), "url": _clean(s.get("url")), "date": _clean(s.get("date"))})
    return json.dumps(out[:30], ensure_ascii=False)


def save_section(ticker: str, key: str, body: str, sources=None, delta: Optional[str] = None) -> dict:
    t = store.norm_ticker(ticker)
    if key not in SECTION_KEYS:
        raise FinanceError(f"칸은 {SECTION_KEYS} 중 하나")
    body = (body or "").strip()
    if len(body) < 150:
        raise FinanceError("칸 본문이 너무 짧습니다 (150자 이상, 철저히).")
    hit = [w for w in DEFER_WORDS if w in body]
    if hit:
        raise FinanceError(f"미루는 말이 있습니다({', '.join(hit)}). 다음 판으로 미루지 말고 지금 다른 출처까지 찾아 채우세요 — "
                           "회사가 공시하지 않는 항목이면 '회사가 공시하지 않음'과 이유를 적습니다 (병철 2026-10-12).")
    v = _draft(t)
    conn = get_conn()
    try:
        with conn:
            conn.execute("INSERT INTO fin_dossier_sections (version_id, key, body, delta, sources, carried) VALUES (?, ?, ?, ?, ?, 0) "
                         "ON CONFLICT(version_id, key) DO UPDATE SET body = excluded.body, delta = excluded.delta, sources = excluded.sources, "
                         "carried = 0, updated_at = datetime('now', 'localtime')", (v["id"], key, body, _clean(delta), _sources(sources)))
    finally:
        conn.close()
    have = _sections(v["id"])
    return {"version_id": v["id"], "n": v["n"], "saved": key, "chars": len(body),
            "written": [k for k in SECTION_KEYS if k in have and not have[k]["carried"]],
            "carried": [k for k in SECTION_KEYS if k in have and have[k]["carried"]],
            "missing": [k for k in SECTION_KEYS if k not in have]}


def finish_version(ticker: str, summary: str, changes: Optional[str] = None) -> dict:
    """판 마무리: 10개 칸이 모두 있어야 한다. 영상 판은 유튜브 칸을 새로 써야 한다. 요청·다시 판은 모든 칸을 이번에 새로 써야 하고, 실적 판은 MUST_ON_REPORT 를 새로 써야 한다."""
    t = store.norm_ticker(ticker)
    v = _draft(t)
    summary = _clean(summary)
    if not summary or len(summary) < 100:
        raise FinanceError("한눈에 요약(5~8문장)이 필요합니다.")
    have = _sections(v["id"])
    missing = [k for k in SECTION_KEYS if k not in have]
    if missing:
        raise FinanceError(f"아직 안 쓴 칸: {', '.join(SECTION_TITLE[k] for k in missing)}")
    must = SECTION_KEYS if v["trigger"] in ("요청", "다시") else MUST_ON_VIDEO if v["trigger"] == "영상" else MUST_ON_REPORT
    stale = [k for k in must if have[k]["carried"]]
    if stale:
        raise FinanceError(f"이번 판에서 다시 써야 하는 칸: {', '.join(SECTION_TITLE[k] for k in stale)}")
    prev_exists = v["n"] > 1
    if prev_exists and not _clean(changes):
        raise FinanceError("지난 판과 달라진 것(changes)을 적어 주세요.")
    conn = get_conn()
    try:
        with conn:
            conn.execute("UPDATE fin_dossier_versions SET state = '완성', summary = ?, changes = ?, finished_at = datetime('now', 'localtime') "
                         "WHERE id = ?", (summary, _clean(changes), v["id"]))
            conn.execute("UPDATE fin_dossiers SET updated_at = datetime('now', 'localtime') WHERE ticker = ?", (t,))
    finally:
        conn.close()
    told = announce_finished(t, v["n"], summary)
    out = {"ticker": t, "n": v["n"], "state": "완성", "rewritten": [k for k in SECTION_KEYS if not have[k]["carried"]], "announced": told}
    try:   # v39 구루의 눈: 판이 끝나면 바로 이어서 구루 평가를 쓴다 (병철 2026-10-25 '앞으로 할 종목분석에도')
        from app.modules.finance import gurus
        out["guru_next"] = {"due": [d for d in gurus.plan()["due"] if d["ticker"] == t],
                            "do": "이어서 구루마다 guru_facts(ticker, guru) → save_guru_review — 심층 분석 화면 '구루의 눈'에 붙는다"}
    except Exception:   # noqa: BLE001
        pass
    return out


def announce_finished(t: str, n: int, summary: str) -> list[int]:
    """판이 완성되는 즉시(v28, 병철 요청 2026-10-11 '심층 분석이 끝나면 저장이 바로 이어지게') 그 회사를 부탁한 대화창 우편함을 찾아
    그 대화에 요약·바로가기를 단다. 한 요청에 여러 회사면 회사마다 바로 달고, 모두 끝나면 우편함을 '답함'으로 닫는다
    (Cowork 정기 작업이 나중에 answer_mailbox 를 부르면 자동 답을 그 답으로 바꿔 씀). 실패해도 판 마무리는 그대로."""
    import re as _re
    try:
        from app.modules.chat import store as chat
        name = store.company_names([t]).get(t) or t
        told = []
        all_t = list(dict.fromkeys([r["ticker"] for r in _q("SELECT ticker FROM fin_dossiers")] + [t]))
        for b in chat.list_mailbox(limit=60):
            if b["state"] not in ("대기", "처리 중") or not b.get("thread_id"):
                continue
            req = b["request"] or ""
            wanted = [x for x in all_t if _re.search(rf"(?<![A-Z]){_re.escape(x)}(?![A-Z])", req)]
            if t not in wanted:
                continue
            done, left = [], []
            for x in wanted:
                fin = _q("SELECT n, summary FROM fin_dossier_versions WHERE ticker = ? AND state = '완성' AND finished_at >= ? ORDER BY n DESC LIMIT 1",
                         (x, b["created_at"]))
                (done if fin else left).append((x, fin[0] if fin else None))
            chat.add_message(b["thread_id"], "cowork",
                             f"**{name}({t}) 심층 분석 {n}판이 완성됐습니다** — 금융 탭 ⑧ 기업 심층 분석 → {t} 에서 전체 칸을 보세요.\n\n"
                             f"**한눈에 요약**\n{summary}"
                             + (f"\n\n_아직 쓰는 중: {', '.join(x for x, _ in left)} — 끝나는 대로 여기에 바로 알립니다._" if left else ""),
                             meta={"mailbox": b["id"], "dossier": t, "progress": True})
            if not left:
                body = "(자동) 부탁하신 심층 분석이 모두 완성됐습니다.\n\n" + "\n".join(
                    f"- **{store.company_names([x]).get(x) or x}({x}) {f['n']}판** — 금융 탭 ⑧ → {x}" for x, f in done)
                chat.answer_mailbox(b["id"], body, [])
            told.append(b["id"])
        return told
    except Exception as e:   # noqa: BLE001 — 알림이 실패해도 판은 이미 저장됨
        import logging
        logging.getLogger("orchestra").warning("심층 분석 완성 알림 실패: %s: %s", type(e).__name__, e)
        return []


def plan() -> dict:
    """실적 뒤 자동 갱신할 차례: 분석 중인 회사 중 마지막 완성 판 뒤에 새 분기 숫자가 들어온 곳, 또는 120일 넘게 안 본 곳."""
    due, waiting = [], []
    for d in _q("SELECT * FROM fin_dossiers WHERE status = '분석 중'"):
        t = d["ticker"]
        vs = _versions(t)
        draft = next((v for v in vs if v["state"] == "작성 중"), None)
        last = next((v for v in reversed(vs) if v["state"] == "완성"), None)
        lr = _latest_report(t)
        item = {"ticker": t, "name": store.company_names([t])[t], "last_n": last["n"] if last else None,
                "last_as_of": last["as_of_period"] if last else None, "latest_report": lr["label"] if lr else None}
        if draft:
            due.append({**item, "why": f"작성 중인 {draft['n']}판을 마저 쓰기", "trigger": draft["trigger"]})
        elif not last:
            due.append({**item, "why": "아직 완성된 판이 없음", "trigger": "요청"})
        elif lr and (not last["as_of_end"] or lr["period_end"] > last["as_of_end"]):
            due.append({**item, "why": f"새 분기 실적 {lr['label']} (지난 판 기준 {last['as_of_period']})", "trigger": "실적"})
        elif last["finished_at"] and last["finished_at"][:10] < (date.today() - timedelta(days=120)).isoformat():
            due.append({**item, "why": "120일 넘게 새 판이 없음", "trigger": "다시"})
        elif (yw := _youtube_due(t, last)):   # v41 새 유튜브 영상 → 영상 칸만 다시 쓰는 판
            due.append({**item, "why": yw, "trigger": "영상"})
        else:
            nxt = _q("SELECT MIN(announce_date) AS d FROM fin_estimates WHERE ticker = ? AND horizon = '분기' AND announce_date >= date('now')", (t,))
            waiting.append({**item, "next_announce": nxt[0]["d"] if nxt else None})
    try:   # v39: 구루 평가가 없거나 지난 판 기준인 회사 (판을 새로 쓰지 않는 날에도 채움)
        from app.modules.finance import gurus
        guru_due = gurus.plan()["due"]
    except Exception as e:   # noqa: BLE001
        guru_due = [{"error": str(e)}]
    due.sort(key=lambda x: x["trigger"] == "영상")   # v41 영상 판(유튜브 칸만)은 가벼우니 뒤로
    try:   # v51.1: 이번에 쓸 회사들의 유튜브 금융 렌즈를 뒤에서 미리 (dossier_facts 가 기다리지 않게)
        from app.modules.youtube import dossier_link as YD
        YD.prepare_background([x.get("ticker") for x in due if isinstance(x, dict) and x.get("ticker")])
    except Exception:   # noqa: BLE001
        pass
    return {"due": due, "waiting": waiting, "guru_due": guru_due,
            "sections": [{"key": k, "title": t2, "what": g} for k, t2, g in SECTIONS], "rules": RULES}
