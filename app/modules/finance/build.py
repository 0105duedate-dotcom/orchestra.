"""③ 기업 분석 · 포트폴리오 구성 (v57, 병철 요청 2026-11-25 '금융 탭 새로 구축하자').

병철의 구상을 그대로 화면 순서로 옮긴 것:

  기업 분석
    1단계 종목 선택 — 다섯 관점(STEPS)
      ① 해자(moat)  ② 패러다임 — 세상이 어떻게 흘러갈 것인가, 여러 시나리오(기업가·유명 투자자의 언행으로)
      ③ 장기적으로 흘러갈 호재와 악재  ④ 배당 및 재무구조(숫자는 여기서 계산)  ⑤ 업종의 업황 및 특성
    2단계 합리적 기대 수익 — 시나리오마다 '기준 이익 × (1+성장)^기간 × 그때 받을 배수' → 기간 수익률, 확률로 가중,
      같은 기간 지수(S&P 500) 기대 수익과 비교. 배수를 정하는 기준(anchors)도 여기서 계산해 보여 준다.
  포트폴리오 구성
    1단계 3·6·9·12·24개월로 '매수하기로 결정한 종목'(stage='매수 결정')들의 상관관계
    2단계 전제(premise) — 종목의 투자 근거 / 포트폴리오의 상관 구조. 숫자로 확인할 수 있는 전제(metric)는 프로그램이 확인하고,
      글로만 된 전제는 Claude 또는 병철이 상태(유지·약화·깨짐)를 적는다. 약화·깨짐 → '비중 조절 검토 신호'.

지키는 것
  - 숫자는 계산한다(dossier.financials · gurus.scorecard · portfolio.correlation). 가정(성장률·배수·확률)은 이유와 함께 사람이 또는 Claude 가.
  - '매수 결정'·'뺌' 같은 결정은 화면 버튼에서만(decide) — 근거 필수, 기억 저장소에 who=byeong kind=결정 으로 남는다.
  - 글에 사라·팔라를 쓰지 않는다. 신호는 '검토하라'는 알림일 뿐, 비중은 병철이 정한다.
"""
from __future__ import annotations

import json
import math
import statistics
import threading
import time
from datetime import date, datetime, timedelta
from typing import Any, Callable, Optional

from app.core.db import get_conn
from app.modules.finance import store
from app.modules.finance.collect import FinanceError

STAGE = "finance"

STEPS = [
    ("moat", "기업 자체의 해자",
     "무엇이 경쟁자를 막는가 — 기술·특허·생태계·전환 비용·규모의 경제·네트워크 효과·장기 계약·브랜드·규제 면허 중 이 회사에 실제로 있는 것. "
     "각각의 증거(숫자·사례), 해자가 넓어지는지 좁아지는지의 신호. data = {kinds:[해자 종류], strength:'넓음|좁음|없음|?', trend:'넓어짐|그대로|좁아짐|?'}"),
    ("paradigm", "패러다임 — 세상이 어떻게 흘러갈 것인가",
     "이 회사가 놓인 큰 흐름(기술·인구·정책·자본의 흐름)을 2~4개 시나리오로. 시나리오마다 이름, 확률(합 100), 어떻게 흘러가나(path), "
     "이 회사에 뜻하는 것(means), 이 길로 가고 있다는 신호(signposts), 그렇게 보는 사람들(voices — 기업가·유명 투자자의 실제 발언·행동: "
     "누가·직함·무엇을 말하거나 했나·날짜·출처). 말뿐 아니라 행동(투자·인수·지분 매매·설비투자)을 같이 본다. "
     "data = {scenarios:[{name, prob, path, means, signposts, voices:[{who, role, said, did, date, url}]}]}"),
    ("catalysts", "장기적으로 흘러갈 호재와 악재",
     "한두 달짜리 뉴스가 아니라 몇 분기~몇 년에 걸쳐 주가에 스며들 일들. 호재·악재마다 무엇인가, 언제쯤(1년 안|1~3년|3년 넘게), 크기(1 작음~3 큼), "
     "무엇을 보면 진행을 아는가. data = {items:[{dir:'호재|악재', what, when, size, watch}]}"),
    ("dividend", "배당 및 재무구조",
     "숫자(facts.dividend)는 프로그램이 계산한다: 배당 수익률·배당 성향·자사주·주주 환원 합계 vs 잉여현금흐름·순현금(순부채)·부채 배수·주식 수 변화. "
     "글은 이 숫자가 무엇을 뜻하는지: 주주에게 돈을 돌려줄 힘이 있나, 빚이 위기 때 짐이 되나, 주식 수가 늘어 내 몫이 묽어지나."),
    ("industry", "업종의 업황 및 특성",
     "이 업종이 돈을 버는 구조, 지금 사이클의 어디쯤인가(초입·확장·정점·수축), 경쟁 구도, 공급·수요 병목, 규제, 업종 성장률, "
     "이 회사가 업종 안에서 어디에 서 있나. data = {cycle:'초입|확장|정점|수축|?', growth:'업종 성장률 한 줄'}"),
    # v57.2 (병철 2026-11-25 '각종 이해관계 및 지정학적 리스크부터 기업에 관한 많은 정보를 습득해서 정리해')
    ("stakes", "이해관계·지정학 리스크",
     "이 회사의 운명에 손을 대는 이해관계자 지도 — 고객(집중도)·공급사(병목)·경쟁사·제휴사·정부·규제당국·대주주·경영진·노동·지역사회. "
     "각자 무엇을 원하고(interest), 회사에 얼마나 힘을 쓸 수 있으며(leverage 1~3), 회사에 유리한가 불리한가(dir). "
     "그리고 지정학 리스크 — 미중 기술 패권·수출통제·관세·대만·중동·유럽 규제·데이터 주권·전력·환율 등, 리스크마다 지역·가능성(낮음|중간|높음)·영향(1~3)·볼 것. "
     "data = {actors:[{who, kind, interest, leverage, dir:'유리|불리|양면'}], geo:[{risk, region, prob:'낮음|중간|높음', impact, watch}]}"),
    ("experts", "전문가들이 보는 배수·기대 수익률",
     "증권사 애널리스트(목표가·평가 방식·적용 배수·근거, 날짜), 유명 투자자(그들이 말한 기대 수익률·배수 기준·실제 매매), "
     "시장이 지금 가격에 담고 있는 기대(역산), 컨센서스 분포(최저·가운데·최고). 우리 2단계 시나리오와 어디서 같고 다른지. "
     "data = {views:[{who, house, date, method, multiple, target, implied_return, horizon, stance:'긍정|중립|부정', url}]}"),
]
STEP_GROUP = {"moat": "s1", "paradigm": "s1", "catalysts": "s1", "dividend": "s1", "industry": "s1", "stakes": "s1", "experts": "s2"}
STEP_KEYS = [k for k, _, _ in STEPS]
S1_KEYS = [k for k in STEP_KEYS if STEP_GROUP[k] == "s1"]
STEP_TITLE = {k: t for k, t, _ in STEPS}
HORIZONS = (3, 6, 9, 12, 24)
PICK_STAGES = ("분석 중", "매수 결정", "보류", "뺌")
DECISIONS = ("매수 결정", "보류", "뺌", "분석 중")
PREMISE_KINDS = ("투자 근거", "상관")
PREMISE_STATUS = ("유지", "약화", "깨짐", "?")
BASES = {"eps_next_fy": "다음 회계연도 EPS(컨센서스)", "eps_ttm": "최근 1년 EPS", "fcf_per_share": "주당 잉여현금흐름",
         "sales_per_share": "주당 매출"}
MULT_NAME = {"eps_next_fy": "선행 PER", "eps_ttm": "PER", "fcf_per_share": "P/FCF", "sales_per_share": "PSR"}
BANNED = ("사세요", "매수하세요", "매도하세요", "팔아라", "사라고", "추천합니다")
WARN_BAND = 0.10   # 숫자 전제: 기준에 10% 안쪽으로 다가오면 '약화'

# 숫자로 확인하는 전제 — 화면의 고르기 목록과 MCP 설명이 이 표를 그대로 쓴다
METRICS = {
    "rev_growth": {"ko": "매출 성장률(최근 1년, %)", "unit": "%", "need": "fund"},
    "op_margin": {"ko": "영업이익률(최근 1년, %)", "unit": "%", "need": "fund"},
    "fcf_margin": {"ko": "잉여현금흐름 마진(최근 1년, %)", "unit": "%", "need": "fund"},
    "fwd_pe": {"ko": "선행 PER(배)", "unit": "배", "need": "fund"},
    "pe": {"ko": "PER(배)", "unit": "배", "need": "fund"},
    "div_yield": {"ko": "배당 수익률(%)", "unit": "%", "need": "fund"},
    "net_debt_ebitda": {"ko": "순부채 ÷ EBITDA(배, 순현금이면 0)", "unit": "배", "need": "fund"},
    "excess_since": {"ko": "결정한 날부터 S&P 500 대비 초과 수익(%p)", "unit": "%p", "need": "price"},
    "drawdown": {"ko": "결정한 날 뒤 고점 대비 하락(%, 음수)", "unit": "%", "need": "price"},
    "corr_pair": {"ko": "다른 종목과의 3개월 상관(arg = 그 종목)", "unit": "", "need": "corr"},
    "group_corr": {"ko": "같은 기간 묶음의 3개월 평균 상관(arg = 개월 수, 비우면 전체)", "unit": "", "need": "corr"},
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS fin_picks (
    ticker      TEXT PRIMARY KEY,
    stage       TEXT NOT NULL DEFAULT '분석 중',     -- 분석 중 | 매수 결정 | 보류 | 뺌 (결정은 화면 버튼에서만)
    horizon     INTEGER,                              -- 3·6·9·12·24 개월 (매수 결정 때 정함)
    weight      REAL,                                 -- 병철이 적은 계획 비중(%) — 선택
    decided_at  TEXT,                                 -- 마지막 결정 시각
    decided_price REAL,                               -- 매수 결정 때 종가 (초과 수익 전제의 출발점)
    decision_note_id INTEGER,
    note        TEXT,                                 -- 왜 관심을 가졌나 (등록할 때 한 줄)
    created_by  TEXT NOT NULL DEFAULT 'byeong',
    created_at  TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    updated_at  TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);
CREATE TABLE IF NOT EXISTS fin_pick_steps (
    ticker      TEXT NOT NULL REFERENCES fin_picks(ticker) ON DELETE CASCADE,
    step        TEXT NOT NULL,                        -- moat | paradigm | catalysts | dividend | industry
    summary     TEXT,                                 -- 한 줄
    body        TEXT,                                 -- 마크다운
    data        TEXT,                                 -- JSON (관점마다 모양이 다름 — STEPS 설명)
    sources     TEXT,                                 -- JSON [{title, url, date}]
    facts       TEXT,                                 -- JSON 쓸 때의 숫자 스냅숏 (배당·재무)
    created_by  TEXT,
    my_note     TEXT,                                 -- 병철의 메모 (화면)
    updated_at  TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    PRIMARY KEY (ticker, step)
);
CREATE TABLE IF NOT EXISTS fin_pick_expect (
    ticker      TEXT PRIMARY KEY REFERENCES fin_picks(ticker) ON DELETE CASCADE,
    inputs      TEXT NOT NULL,                        -- JSON {basis, months, index_annual, scenarios:[{name, prob, growth, multiple, why}]}
    result      TEXT,                                 -- JSON 계산 결과 (저장할 때의 값)
    created_by  TEXT,
    updated_at  TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);
CREATE TABLE IF NOT EXISTS fin_premises (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    ticker      TEXT,                                 -- NULL = 포트폴리오 전체
    kind        TEXT NOT NULL,                        -- 투자 근거 | 상관
    text        TEXT NOT NULL,                        -- 전제 (예: '데이터센터 매출이 해마다 30% 넘게 큰다')
    watch       TEXT,                                 -- 무엇을 보면 아는가
    metric      TEXT,                                 -- METRICS 키 (숫자로 확인할 때)
    arg         TEXT,                                 -- metric 의 인자 (corr_pair = 상대 종목, group_corr = 개월)
    op          TEXT,                                 -- '>=' | '<='  (전제가 맞으려면 값이 이래야 함)
    threshold   REAL,
    status      TEXT NOT NULL DEFAULT '?',
    status_why  TEXT,
    value       REAL,                                 -- 마지막으로 잰 값
    checked_at  TEXT,
    checked_by  TEXT,
    active      INTEGER NOT NULL DEFAULT 1,
    created_by  TEXT NOT NULL DEFAULT 'byeong',
    created_at  TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);
CREATE INDEX IF NOT EXISTS fin_premises_t ON fin_premises(ticker, active);
CREATE TABLE IF NOT EXISTS fin_premise_log (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    premise_id  INTEGER NOT NULL REFERENCES fin_premises(id) ON DELETE CASCADE,
    status      TEXT NOT NULL,
    value       REAL,
    why         TEXT,
    by_who      TEXT,
    at          TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);
CREATE INDEX IF NOT EXISTS fin_premise_log_p ON fin_premise_log(premise_id, id);
CREATE TABLE IF NOT EXISTS fin_pick_plans (       -- v57.2 한 기업 4일 분석 일정 (v57.3: 주말 포함 4일, 여러 종목 병렬)
    ticker      TEXT PRIMARY KEY,
    start_date  TEXT NOT NULL,
    days        TEXT NOT NULL,                        -- JSON [{day, date, title, blocks:[{start, end, title, steps, state, note, by, at}]}]
    state       TEXT NOT NULL DEFAULT '진행',          -- 진행 | 끝
    created_at  TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    updated_at  TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);
"""


def _conn():
    c = get_conn()
    c.executescript(SCHEMA)
    return c


def _q(sql: str, params=()) -> list[dict]:
    c = _conn()
    try:
        return [dict(r) for r in c.execute(sql, params).fetchall()]
    finally:
        c.close()


def _x(sql: str, params=()) -> int:
    c = _conn()
    try:
        with c:
            cur = c.execute(sql, params)
        return cur.lastrowid
    finally:
        c.close()


def _j(v, d):
    try:
        return json.loads(v) if v else d
    except (TypeError, ValueError):
        return d


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _sym(t: str) -> str:
    from app.modules.finance import portfolio
    return portfolio.clean_symbol(store.norm_ticker(t))


def _is_kr(t: str) -> bool:
    from app.modules.finance import collect
    return collect.is_kr_symbol(t)


def _clean(s: Optional[str], n: int = 20000) -> Optional[str]:
    s = (s or "").strip()
    return s[:n] if s else None


def _no_banned(*texts: Optional[str]) -> None:
    for t in texts:
        for w in BANNED:
            if t and w in t:
                raise FinanceError(f"'{w}' 같은 사라·팔라 말은 쓰지 않습니다 — 근거와 시나리오만, 결정은 병철이 합니다")


# ---------------------------------------------------------------- 종목 (picks)

def _pick(t: str) -> dict:
    r = _q("SELECT * FROM fin_picks WHERE ticker = ?", (t,))
    if not r:
        raise FinanceError(f"{t} 는 기업 분석 목록에 없습니다 — 먼저 종목을 더하세요")
    return r[0]


def resolve_name(q: str) -> dict:
    """v69 티커 또는 기업 이름 → 티커 (company_search.resolve). 후보가 여럿이면 candidates."""
    from app.modules.finance import company_search as CS
    return CS.resolve(q)


def _to_ticker(q: str) -> str:
    r = resolve_name(q)
    if r["ticker"]:
        t = _sym(r["ticker"])
        if r.get("name") and r["via"] in ("naver", "yahoo") and t not in store.company_names():
            store.set_company_name(t, r["name"])        # 화면·신문에 이름이 보이게 (웹에서 처음 찾은 회사만)
        return t
    if r["candidates"]:
        c = " · ".join(f"{x['name']}({x['ticker']})" for x in r["candidates"][:8])
        raise FinanceError(f"'{q.strip()}' 에 맞는 회사가 여럿입니다 — 하나를 골라 주세요: {c}")
    if r.get("name") and r.get("unlisted"):
        raise FinanceError(f"{r['name']} — 목록에 비상장으로 적혀 있고 웹에서도 상장 종목을 찾지 못했습니다. "
                           "그새 상장했다면 티커로 적어 주세요(예: 앤트로픽 = ANT)")
    raise FinanceError(f"'{q.strip()}' 는 상장 종목에서 찾지 못했습니다 — 비상장 회사(예: Anthropic·OpenAI)는 주가·재무가 없어 기업 분석에 넣을 수 없습니다. "
                       "상장 회사라면 정확한 이름이나 티커(미국 예 NVDA, 국내 6자리 예 005930)로 적어 주세요")


def add_pick(ticker: str, note: Optional[str] = None, created_by: str = "byeong",
             order: bool = False, start: Optional[str] = None) -> dict:
    """분석할 종목을 더한다(늘 '분석 중'). 이미 있으면 그대로 돌려줌.
    v69: ticker 자리에 기업 이름(한글·영문)도 됨 · order=True 면 더하자마자 이 종목만 4일 분석 주문(start 비우면 오늘부터)."""
    t = _to_ticker(ticker)
    if not _q("SELECT 1 FROM fin_picks WHERE ticker = ?", (t,)):
        _x("DELETE FROM fin_pick_plans WHERE ticker = ?", (t,))   # v69.2 예전에 뺀 종목이 남긴 일정은 치움 — 새로 더하면 새 주문
        _x("INSERT INTO fin_picks (ticker, note, created_by) VALUES (?, ?, ?)", (t, _clean(note, 400), created_by))
    if order:
        g = get_plan(t)
        if not (g and g["state"] == "진행"):
            order_plan(t, start)
    return get_pick(t)


def remove_pick(ticker: str) -> None:
    t = _sym(ticker)
    c = _conn()
    try:
        with c:
            c.execute("DELETE FROM fin_pick_steps WHERE ticker = ?", (t,))
            c.execute("DELETE FROM fin_pick_expect WHERE ticker = ?", (t,))
            c.execute("UPDATE fin_premises SET active = 0 WHERE ticker = ?", (t,))
            c.execute("DELETE FROM fin_pick_plans WHERE ticker = ?", (t,))   # v69.2 종목을 빼면 4일 일정도 (예전엔 남았음)
            c.execute("DELETE FROM fin_picks WHERE ticker = ?", (t,))
    finally:
        c.close()


def _last_close(t: str) -> tuple[Optional[str], Optional[float]]:
    from app.modules.finance import portfolio
    try:
        c, _e = portfolio._closes(t, 0.2)
    except Exception:   # noqa: BLE001
        return None, None
    if not c:
        return None, None
    d = max(c)
    return d, c[d]


def decide(ticker: str, decision: str, basis: str, horizon: Optional[int] = None, weight: Optional[float] = None) -> dict:
    """병철의 결정 — 화면 버튼에서만 부른다(MCP 에는 없음). 근거 필수, 기억 저장소에 who=byeong kind=결정."""
    from app.core import memory
    t = _sym(ticker)
    p = _pick(t)
    if decision not in DECISIONS:
        raise FinanceError(f"결정은 {DECISIONS} 중 하나")
    basis = _clean(basis, 2000)
    if not basis or len(basis) < 5:
        raise FinanceError("결정의 근거를 적어 주세요 (5자 이상)")
    if decision == "매수 결정":
        if horizon not in HORIZONS:
            raise FinanceError(f"매수 결정에는 기간(개월)을 {HORIZONS} 중에서 골라 주세요")
    if weight is not None and not (0 < weight <= 100):
        raise FinanceError("비중은 0~100%")
    name = store.company_names([t]).get(t, t)
    hz = f" · 기간 {horizon}개월" if decision == "매수 결정" else ""
    wt = f" · 계획 비중 {weight:g}%" if weight else ""
    note = memory.add_note(who="byeong", kind="결정", stage=STAGE,
                           body=f"기업 분석 {t} {name} → {decision}{hz}{wt} (이전: {p['stage']})", basis=basis,
                           replies_to=p.get("decision_note_id"))
    price = p.get("decided_price")
    if decision == "매수 결정" and p["stage"] != "매수 결정":
        price = _last_close(t)[1]
    _x("UPDATE fin_picks SET stage = ?, horizon = ?, weight = ?, decided_at = ?, decided_price = ?, decision_note_id = ?, "
       "updated_at = datetime('now','localtime') WHERE ticker = ?",
       (decision, horizon if decision == "매수 결정" else p.get("horizon"), weight if weight is not None else p.get("weight"),
        _now(), price, note["id"], t))
    if decision == "매수 결정" and p["stage"] != "매수 결정":   # v61: 이때의 상관을 '전제한 상관'으로 (새 짝만)
        from app.modules.finance import rebalance
        rebalance.snapshot_background(f"매수 결정 {t}", "byeong")
    return get_pick(t)


def list_picks() -> list[dict]:
    names = store.company_names()
    steps = {}
    for r in _q("SELECT ticker, step, summary, updated_at FROM fin_pick_steps WHERE body IS NOT NULL"):
        steps.setdefault(r["ticker"], {})[r["step"]] = r
    exp = {r["ticker"]: _j(r["result"], {}) for r in _q("SELECT ticker, result FROM fin_pick_expect")}
    prem = {}
    for r in _q("SELECT ticker, status FROM fin_premises WHERE active = 1 AND ticker IS NOT NULL"):
        prem.setdefault(r["ticker"], []).append(r["status"])
    out = []
    order = {s: i for i, s in enumerate(("매수 결정", "분석 중", "보류", "뺌"))}
    for p in _q("SELECT * FROM fin_picks"):
        t = p["ticker"]
        e = exp.get(t) or {}
        st = prem.get(t, [])
        out.append({**p, "name": names.get(t, t), "steps_done": [k for k in STEP_KEYS if k in steps.get(t, {})],
                    "s1_done": sum(1 for k in S1_KEYS if k in steps.get(t, {})), "s1_total": len(S1_KEYS),
                    "plan": plan_brief(t),
                    "expected": e.get("expected_total"), "excess": e.get("excess"), "months": e.get("months"),
                    "premises": len(st), "weak": sum(1 for s in st if s in ("약화", "깨짐"))})
    out.sort(key=lambda x: (order.get(x["stage"], 9), x.get("horizon") or 99, x["ticker"]))
    return out


def get_pick(ticker: str) -> dict:
    t = _sym(ticker)
    p = _pick(t)
    p["name"] = store.company_names([t]).get(t, t)
    rows = {r["step"]: r for r in _q("SELECT * FROM fin_pick_steps WHERE ticker = ?", (t,))}
    p["steps"] = []
    for k, title, guide in STEPS:
        r = rows.get(k) or {}
        p["steps"].append({"key": k, "title": title, "guide": guide, "group": STEP_GROUP[k], "summary": r.get("summary"), "body": r.get("body"),
                           "data": _j(r.get("data"), {}), "sources": _j(r.get("sources"), []), "facts": _j(r.get("facts"), None),
                           "created_by": r.get("created_by"), "my_note": r.get("my_note"), "updated_at": r.get("updated_at")})
    e = _q("SELECT * FROM fin_pick_expect WHERE ticker = ?", (t,))
    p["expect"] = {"inputs": _j(e[0]["inputs"], {}), "result": _j(e[0]["result"], None), "created_by": e[0]["created_by"],
                   "updated_at": e[0]["updated_at"]} if e else None
    p["premises"] = list_premises(t)
    p["dossier"] = bool(_q("SELECT 1 FROM sqlite_master WHERE name = 'fin_dossiers'")) and bool(
        _q("SELECT 1 FROM fin_dossiers WHERE ticker = ?", (t,)))
    p["draft"] = dict(DRAFT.get(t) or {})
    p["plan"] = get_plan(t)
    return p


# ---------------------------------------------------------------- 1단계: 숫자 (배당·재무) · 재료

def dividend_facts(t: str) -> dict:
    """배당 및 재무구조 숫자 — SEC 원본(분기 합 = 최근 1년)과 최근 종가로. 미국 공시 기업만."""
    from app.modules.finance import dossier, gurus
    if _is_kr(t):
        return {"note": "국내 종목은 SEC 재무 자료가 없어 숫자를 계산하지 못함 — 글로만"}
    try:
        sc = gurus.scorecard(t)
    except Exception as e:   # noqa: BLE001
        return {"note": f"재무 숫자를 받지 못함: {e}"}
    fin = dossier.financials(t, n=12)
    ttm = fin.get("ttm") or {}
    v, b, cash = sc["valuation"], sc["balance"], sc["cash"]
    mcap = v.get("market_cap")
    div = abs(ttm["dividends"]) if ttm.get("dividends") is not None else None
    buy = abs(ttm["buyback"]) if ttm.get("buyback") is not None else None
    fcf, ni = ttm.get("fcf"), ttm.get("net_income")
    r = lambda x, nd=1: None if x is None else round(x, nd)   # noqa: E731
    out = {
        "ttm_label": ttm.get("label"), "price": v.get("price"), "price_date": v.get("price_date"), "market_cap": mcap,
        "dividends_ttm": div, "buyback_ttm": buy,
        "div_yield": r(div / mcap * 100, 2) if div is not None and mcap else None,
        "payout_ni": r(div / ni * 100) if div is not None and ni and ni > 0 else None,
        "payout_fcf": r(div / fcf * 100) if div is not None and fcf and fcf > 0 else None,
        "shareholder_yield": r(((div or 0) + (buy or 0)) / mcap * 100, 2) if mcap and (div is not None or buy is not None) else None,
        "return_to_fcf": r(((div or 0) + (buy or 0)) / fcf * 100) if fcf and fcf > 0 and (div is not None or buy is not None) else None,
        "fcf_ttm": fcf, "fcf_margin": cash.get("fcf_margin"), "fcf_after_sbc": cash.get("fcf_after_sbc"),
        "net_cash": b.get("net_cash"), "debt": b.get("debt"), "cash_and_st": b.get("cash_and_st"),
        "net_debt_to_ebitda": b.get("net_debt_to_ebitda"), "shares_change_pct": b.get("shares_change_pct"),
        "shares_change_span": b.get("shares_change_span"), "roic_approx": sc["returns"].get("roic_approx"),
        "annual_dividends": [{"fy": a["fy"], "dividends": abs(a["dividends"]) if a.get("dividends") is not None else None,
                              "buyback": abs(a["buyback"]) if a.get("buyback") is not None else None, "fcf": a.get("fcf")}
                             for a in fin.get("annual") or []][-5:],
    }
    out["reads"] = {
        "div_yield": "배당 수익률 = 최근 1년 배당 총액 ÷ 시가총액. 지금 사서 1년 들면 배당으로 받는 몫",
        "payout_ni": "배당 성향 = 배당 ÷ 순이익. 100% 에 가까우면 이익을 거의 다 나눠 주는 것 — 늘릴 여지가 작음",
        "payout_fcf": "잉여현금흐름 대비 배당 = 실제로 남는 현금으로 배당을 감당하나. 100% 넘으면 빚이나 예금으로 주는 것",
        "shareholder_yield": "주주 환원 수익률 = (배당 + 자사주 매입) ÷ 시가총액",
        "net_debt_to_ebitda": "순부채 ÷ EBITDA = 빚을 한 해 현금 이익으로 몇 년이면 갚나. 3배 넘으면 불황 때 부담",
        "shares_change_pct": "주식 수 변화 — 늘면 내 몫이 묽어짐(주식 보상·증자), 줄면 자사주로 내 몫이 커짐",
    }
    return out


def _news_items(t: str, days: int = 180, n: int = 40) -> list[dict]:
    if not _q("SELECT 1 FROM sqlite_master WHERE name = 'fin_news'"):
        return []
    since = (date.today() - timedelta(days=days)).isoformat()
    rows = _q("SELECT id, day, title, title_ko, tone, strength, topic, why, url, publisher FROM fin_news "
              "WHERE symbol = ? AND day >= ? AND tone IN ('호재','악재') AND same_as IS NULL "
              "ORDER BY COALESCE(strength,1) DESC, day DESC LIMIT ?", (t, since, n))
    return rows


def _opinions(t: str) -> list[dict]:
    """리포트 대결이 모아 검증한 '사람이 직접 한 말' (opinions.py, 원문 대조 일곱 가지 통과분)."""
    if not _q("SELECT 1 FROM sqlite_master WHERE name = 'fin_duels'"):
        return []
    r = _q("SELECT material FROM fin_duels WHERE symbol = ? ORDER BY id DESC LIMIT 1", (t,))
    if not r:
        return []
    m = _j(r[0]["material"], {})
    out = []
    for side in ("bull", "bear", "bench"):
        for o in (m.get("opinions") or {}).get(side) or []:
            out.append({"side": {"bull": "롱", "bear": "숏", "bench": "중립"}[side], "who": o.get("who"), "role": o.get("org") or o.get("role"),
                        "quote": o.get("quote"), "ko": o.get("ko"), "point": o.get("point"), "date": o.get("date") or o.get("day"),
                        "url": o.get("url"), "source": o.get("source") or o.get("publisher")})
    return out


def _dossier_sections(t: str) -> dict:
    from app.modules.finance import dossier
    try:
        d = dossier.get_dossier(t)
    except Exception:   # noqa: BLE001 — 심층 분석이 없으면 빈 것
        return {}
    v = d.get("version") or {}
    secs = v.get("sections") or {}
    out = {"n": v.get("n"), "summary": v.get("summary"), "peers": d.get("peers") or []}
    for k in ("business", "moat", "industry", "management", "risks", "valuation", "youtube"):
        if secs.get(k):
            out[k] = (secs[k].get("body") or "")[:2500]
    return out


def facts(ticker: str) -> dict:
    """1단계를 쓰기 전에 읽는 것: 회사·주가, 배당·재무 숫자, 심층 분석(④ 기업 보고서) 칸 요약, 장기 호재·악재 후보(최근 6개월 뉴스),
    검증된 사람의 말(리포트 대결 재료), 지금 저장된 관점들, 지킬 것(rules)."""
    t = _sym(ticker)
    p = get_pick(t)
    uni = store.universe().get(t) or {}
    out = {"ticker": t, "name": p["name"], "sector": uni.get("sector_ko"), "sub_industry": uni.get("sub_industry"),
           "stage": p["stage"], "horizon": p.get("horizon"), "note": p.get("note"),
           "dividend": dividend_facts(t), "dossier": _dossier_sections(t), "news": _news_items(t), "opinions": _opinions(t),
           "saved": {s["key"]: {"summary": s["summary"], "updated_at": s["updated_at"]} for s in p["steps"] if s["body"]},
           "steps": [{"key": k, "title": tt, "guide": g} for k, tt, g in STEPS], "rules": RULES}
    return out


RULES = [
    "숫자는 facts 의 값을 쓰고, 그 밖의 숫자는 출처(문서·날짜·주소)를 sources 에 적는다. 추측으로 채우지 않는다.",
    "사라·팔라·Claude 자신의 목표가 같은 판단은 쓰지 않는다(애널리스트·투자자의 목표가·배수는 누가·언제·어떤 방식인지와 함께 옮겨도 됨). 근거·시나리오·확인할 것만 — 결정은 병철이 화면 버튼으로 한다.",
    "패러다임의 voices 는 실제로 확인한 발언·행동만(누가·직함·날짜·출처 주소). 기업가(CEO·창업자)와 유명 투자자(13F·주주 서한·인터뷰)를 함께 보고, "
    "말과 행동이 어긋나면 그 어긋남을 적는다.",
    "쉬운 말로. 전문 용어는 처음 나올 때 한 번 풀어 쓴다. 병철은 낱낱의 개념 → 논리 절차 → 큰 그림 순서의 설명을 좋아한다.",
    "장기 호재·악재는 한두 주짜리 뉴스가 아니라 몇 분기~몇 년 동안 주가에 스며들 일만. facts.news 는 후보일 뿐 — 단기 소음은 버린다.",
    "정확성과 지금의 유효성이 먼저다(병철 2026-11-25): 모든 숫자·발언은 날짜를 달고, 오래된 것은 그 뒤 바뀌었는지 다시 확인한다. "
    "원 출처를 찾지 못한 기사는 쓰지 않거나 '확인 못 함'이라고 밝힌다. 13F 는 옵션·스왑을 다 담지 않으니 본인 해명이 있으면 함께 적는다.",
]


def save_step(ticker: str, step: str, summary: str, body: str, data: Optional[dict] = None, sources: Optional[list] = None,
              created_by: str = "claude") -> dict:
    """1단계 관점 하나를 저장(같은 관점에 다시 쓰면 바뀜). 배당·재무 칸에는 쓸 때의 숫자를 함께 남긴다."""
    t = _sym(ticker)
    _pick(t)
    if step not in STEP_KEYS:
        raise FinanceError(f"관점은 {STEP_KEYS} 중 하나")
    summary, body = _clean(summary, 400), _clean(body)
    if not summary or len(summary) < 8:
        raise FinanceError("summary(한 줄 요약)를 8자 이상")
    if not body or len(body) < 150:
        raise FinanceError("body 는 150자 이상 — 근거와 논리를 적어 주세요")
    _no_banned(summary, body)
    data = _shape_data(step, data or {})
    fx = dividend_facts(t) if step == "dividend" else None
    c = _conn()
    try:
        with c:
            c.execute("INSERT INTO fin_pick_steps (ticker, step, summary, body, data, sources, facts, created_by, updated_at) "
                      "VALUES (?,?,?,?,?,?,?,?, datetime('now','localtime')) ON CONFLICT(ticker, step) DO UPDATE SET "
                      "summary=excluded.summary, body=excluded.body, data=excluded.data, sources=excluded.sources, facts=excluded.facts, "
                      "created_by=excluded.created_by, updated_at=excluded.updated_at",
                      (t, step, summary, body, json.dumps(data, ensure_ascii=False), json.dumps(sources or [], ensure_ascii=False),
                       json.dumps(fx, ensure_ascii=False) if fx else None, created_by))
            c.execute("UPDATE fin_picks SET updated_at = datetime('now','localtime') WHERE ticker = ?", (t,))
    finally:
        c.close()
    return {"ticker": t, "step": step, "saved": True}


def _shape_data(step: str, d: dict) -> dict:
    """관점마다 data 모양을 맞춘다 (모르는 칸은 버림)."""
    if step == "paradigm":
        scs = []
        for s in (d.get("scenarios") or [])[:5]:
            name = _clean(s.get("name"), 80)
            if not name:
                continue
            try:
                prob = float(s.get("prob") or 0)
            except (TypeError, ValueError):
                prob = 0
            voices = [{k: _clean(v.get(k), 600) for k in ("who", "role", "said", "did", "date", "url", "ref")}
                      for v in (s.get("voices") or [])[:8] if isinstance(v, dict) and (v.get("who") and (v.get("said") or v.get("did")))]
            scs.append({"name": name, "prob": max(0.0, min(prob, 100.0)), "path": _clean(s.get("path"), 1500),
                        "means": _clean(s.get("means"), 1200), "signposts": _clean(s.get("signposts"), 800), "voices": voices})
        tot = sum(s["prob"] for s in scs)
        if scs and tot and abs(tot - 100) > 0.5:   # 합이 100 이 아니면 비율대로 맞춤
            for s in scs:
                s["prob"] = round(s["prob"] / tot * 100, 1)
        if scs and len(scs) < 2:
            raise FinanceError("패러다임 시나리오는 2개 이상")
        return {"scenarios": scs}
    if step == "catalysts":
        items = []
        for it in (d.get("items") or [])[:20]:
            if not isinstance(it, dict) or it.get("dir") not in ("호재", "악재") or not _clean(it.get("what")):
                continue
            try:
                size = int(it.get("size") or 2)
            except (TypeError, ValueError):
                size = 2
            items.append({"dir": it["dir"], "what": _clean(it.get("what"), 600), "when": _clean(it.get("when"), 40),
                          "size": max(1, min(size, 3)), "watch": _clean(it.get("watch"), 400)})
        return {"items": items}
    if step == "moat":
        return {"kinds": [str(k)[:40] for k in (d.get("kinds") or [])][:8],
                "strength": d.get("strength") if d.get("strength") in ("넓음", "좁음", "없음", "?") else None,
                "trend": d.get("trend") if d.get("trend") in ("넓어짐", "그대로", "좁아짐", "?") else None}
    if step == "stakes":
        actors = []
        for a in (d.get("actors") or [])[:30]:
            if not isinstance(a, dict) or not _clean(a.get("who")):
                continue
            try:
                lev = int(a.get("leverage") or 2)
            except (TypeError, ValueError):
                lev = 2
            actors.append({"who": _clean(a.get("who"), 80), "kind": _clean(a.get("kind"), 30), "interest": _clean(a.get("interest"), 400),
                           "leverage": max(1, min(lev, 3)), "dir": a.get("dir") if a.get("dir") in ("유리", "불리", "양면") else "양면"})
        geo = []
        for g in (d.get("geo") or [])[:20]:
            if not isinstance(g, dict) or not _clean(g.get("risk")):
                continue
            try:
                imp = int(g.get("impact") or 2)
            except (TypeError, ValueError):
                imp = 2
            geo.append({"risk": _clean(g.get("risk"), 300), "region": _clean(g.get("region"), 40),
                        "prob": g.get("prob") if g.get("prob") in ("낮음", "중간", "높음") else "중간", "impact": max(1, min(imp, 3)),
                        "watch": _clean(g.get("watch"), 300)})
        return {"actors": actors, "geo": geo}
    if step == "experts":
        views = []
        for v in (d.get("views") or [])[:40]:
            if not isinstance(v, dict) or not _clean(v.get("who")):
                continue
            views.append({k: _clean(str(v.get(k)) if v.get(k) is not None else None, 400)
                          for k in ("who", "house", "date", "method", "multiple", "target", "implied_return", "horizon", "url")}
                         | {"stance": v.get("stance") if v.get("stance") in ("긍정", "중립", "부정") else None})
        return {"views": views, "consensus": d.get("consensus") if isinstance(d.get("consensus"), dict) else None}
    if step == "industry":
        return {"cycle": d.get("cycle") if d.get("cycle") in ("초입", "확장", "정점", "수축", "?") else None,
                "growth": _clean(d.get("growth"), 200)}
    return {}


def save_my_note(ticker: str, step: str, text: Optional[str]) -> dict:
    t = _sym(ticker)
    _pick(t)
    if step not in STEP_KEYS:
        raise FinanceError(f"관점은 {STEP_KEYS} 중 하나")
    c = _conn()
    try:
        with c:
            c.execute("INSERT INTO fin_pick_steps (ticker, step, my_note) VALUES (?,?,?) "
                      "ON CONFLICT(ticker, step) DO UPDATE SET my_note = excluded.my_note", (t, step, _clean(text, 4000)))
    finally:
        c.close()
    return {"ok": True}


# ---------------------------------------------------------------- 2단계: 합리적 기대 수익

_spy_cache: dict = {}


def index_reference(months: int) -> dict:
    """S&P 500(SPY) 이 과거에 같은 길이(months) 동안 낸 수익률의 분포 — 지수 기대 수익을 정할 때의 참고값."""
    from app.modules.finance import portfolio
    key = months
    hit = _spy_cache.get(key)
    if hit and time.time() - hit[0] < 6 * 3600:
        return hit[1]
    try:
        c, err = portfolio._closes("SPY", 10.5)
    except Exception as e:   # noqa: BLE001
        return {"note": f"SPY 일봉을 받지 못함: {e}"}
    ds = sorted(c)
    step = max(1, round(months * 21))
    rets = [(c[ds[i]] / c[ds[i - step]] - 1) * 100 for i in range(step, len(ds), 5)]
    if len(rets) < 10:
        return {"note": "SPY 일봉이 모자라 계산하지 못함" + (f" ({err})" if err else "")}
    rets.sort()
    q = lambda p: round(rets[min(len(rets) - 1, int(p * len(rets)))], 1)   # noqa: E731
    years = (date.fromisoformat(ds[-1]) - date.fromisoformat(ds[0])).days / 365.25
    cagr = ((c[ds[-1]] / c[ds[0]]) ** (1 / years) - 1) * 100 if years > 1 else None
    out = {"months": months, "from": ds[0], "to": ds[-1], "n": len(rets), "p25": q(0.25), "median": q(0.5), "p75": q(0.75),
           "worst": round(rets[0], 1), "best": round(rets[-1], 1), "cagr": round(cagr, 1) if cagr is not None else None,
           "reads": f"{ds[0][:4]}년 뒤로 SPY 를 아무 날에나 사서 {months}개월 들었을 때의 수익률 분포(배당 빼고). 가운데값이 '보통 이 정도'"}
    _spy_cache[key] = (time.time(), out)
    return out


def _base_values(t: str) -> dict:
    from app.modules.finance import dossier, gurus
    sc = gurus.scorecard(t)
    v = sc["valuation"]
    fin = dossier.financials(t, n=12)
    ttm = fin.get("ttm") or {}
    try:
        val = dossier.valuation_one(t, with_history=True)
    except Exception:   # noqa: BLE001
        val = {}
    shares = val.get("shares")
    sps = round(ttm["revenue"] / shares, 2) if ttm.get("revenue") and shares else None
    div = abs(ttm["dividends"]) if ttm.get("dividends") is not None else 0
    return {"price": v.get("price"), "price_date": v.get("price_date"),
            "eps_next_fy": v.get("eps_next_fy"), "eps_next_fy_label": v.get("eps_next_fy_label"),
            "eps_ttm": v.get("eps_ttm"), "fcf_per_share": v.get("fcf_per_share"), "sales_per_share": sps,
            "div_yield": round(div / val["market_cap"] * 100, 2) if val.get("market_cap") and div else 0.0,
            "history": val.get("history") or [], "pe_range": val.get("pe_range"), "fwd_eps": val.get("fwd_eps") or {},
            "revenue_growth": ttm.get("revenue_growth")}


def anchors(ticker: str, peers: bool = False) -> dict:
    """배수를 정하는 기준 다섯 가지 — 계산만, 고르는 것은 병철.
    ① 지금 배수 ② 자기 과거 범위 ③ 동종 회사(심층 분석의 peers, peers=True 일 때만 — 몇 초 걸림) ④ 성장 대비(PEG 1 기준) ⑤ 역산(지수만큼 벌려면 필요한 성장)."""
    from app.modules.finance import dossier
    t = _sym(ticker)
    if _is_kr(t):
        raise FinanceError("국내 종목은 SEC 재무 자료가 없어 배수 기준을 계산하지 못합니다 — 시나리오에 기준 값(base)을 직접 넣어 주세요")
    b = _base_values(t)
    price = b["price"]
    cur = {k: (round(price / b[k], 1) if price and b.get(k) and b[k] > 0 else None) for k in BASES}
    hist_pe = [h["pe"] for h in b["history"] if h.get("pe")]
    hist_ps = [h["ps"] for h in b["history"] if h.get("ps")]
    rng = lambda xs: {"min": min(xs), "median": round(statistics.median(xs), 1), "max": max(xs), "n": len(xs)} if xs else None   # noqa: E731
    fe = b["fwd_eps"]
    g_eps = None
    if fe.get("this_fy") and fe.get("next_fy") and fe["this_fy"]["eps"] and fe["this_fy"]["eps"] > 0:
        g_eps = round((fe["next_fy"]["eps"] / fe["this_fy"]["eps"] - 1) * 100, 1)
    out = {"ticker": t, "price": price, "price_date": b["price_date"], "bases": {k: b.get(k) for k in BASES},
           "base_labels": BASES, "mult_names": MULT_NAME, "current": cur, "div_yield": b["div_yield"],
           "history_pe": rng(hist_pe), "history_ps": rng(hist_ps), "eps_growth_next": g_eps, "revenue_growth": b["revenue_growth"],
           "peg_multiple": round(g_eps, 1) if g_eps and 5 <= g_eps <= 60 else None, "peers": None}
    if peers:
        dz = _dossier_sections(t)
        rows = []
        for pt in (dz.get("peers") or [])[:6]:
            try:
                v = dossier.valuation_one(pt)
                rows.append({"ticker": pt, "name": v.get("name"), "fwd_pe": v.get("fwd_pe"), "pe": v.get("pe"), "ps": v.get("ps"),
                             "revenue_growth": v.get("revenue_growth"), "op_margin": v.get("op_margin")})
            except Exception as e:   # noqa: BLE001
                rows.append({"ticker": pt, "error": str(e)[:120]})
        fp = [r["fwd_pe"] for r in rows if r.get("fwd_pe")]
        out["peers"] = {"rows": rows, "fwd_pe_median": round(statistics.median(fp), 1) if fp else None,
                        "note": None if rows else "④ 기업 보고서(심층 분석)에 동종 회사(peers)를 정해 두면 여기서 비교합니다"}
    out["reads"] = ANCHOR_READS
    return out


ANCHOR_READS = {
    "what": "배수(multiple) = 시장이 이 회사의 이익 1달러에 몇 달러를 내주는가. 주가 = 이익 × 배수. 그래서 몇 달 뒤 주가는 '그때의 이익'과 '그때 시장이 줄 배수' 두 가지로 정해진다.",
    "current": "① 지금 배수 — 아무것도 바뀌지 않는다는 기준선. 출구 배수를 지금과 같게 두면 수익은 오직 이익 성장(과 배당)에서만 나온다.",
    "history": "② 자기 과거 범위 — 이 회사가 지난 몇 년 동안 받아 온 배수의 바닥·가운데·천장. 비관 시나리오는 바닥 쪽, 낙관은 천장 쪽이 자연스럽다. 회사가 크게 바뀌었으면(성장 둔화·사업 전환) 옛 범위는 덜 맞는다.",
    "peers": "③ 동종 회사 — 비슷한 사업을 하는 회사들이 받는 배수. 더 빨리 크고 이익률이 높으면 위에, 아니면 아래에 서는 것이 보통.",
    "peg": "④ 성장 대비(PEG) — '배수 ≈ 이익 성장률(%)'이면 PEG 1. 30% 크는 회사에 30배 정도가 거칠게 공정하다는 경험칙. 성장이 오래 갈수록 더 받는다. 5% 아래·60% 위에서는 잘 안 맞아 보여 주지 않는다.",
    "hurdle": "⑤ 역산 — 거꾸로 묻기: 출구 배수를 지금 배수로 두고 같은 기간 지수만큼 벌려면 이익이 해마다 몇 % 커야 하나. 이 숫자가 컨센서스보다 높으면 '주가가 이미 많이 기대하고 있다'.",
    "short": "기간이 짧을수록(3~9개월) 이익은 별로 안 바뀌어 수익의 대부분이 배수의 변화(시장 분위기)에서 나온다. 기간이 길수록(24개월) 이익 성장이 수익을 끈다 — 짧은 기간에는 배수를 보수적으로.",
}


def compute_expect(ticker: str, inputs: dict) -> dict:
    """시나리오: 그때 주가 = 기준 값 × (1 + 연 성장률)^(개월/12) × 그때 받을 배수.
    기간 수익률 = 그때 주가 ÷ 지금 주가 − 1 + 배당 수익률 × 기간. 기대 수익 = 시나리오 확률로 가중.
    지수 = (1 + 지수 연 기대 수익률)^(개월/12) − 1. 초과 = 기대 − 지수."""
    t = _sym(ticker)
    p = _pick(t)
    basis = (inputs.get("basis") or "eps_next_fy").strip()
    if basis not in BASES:
        raise FinanceError(f"기준 값은 {list(BASES)} 중 하나")
    months = int(inputs.get("months") or p.get("horizon") or 12)
    if months not in HORIZONS:
        raise FinanceError(f"기간은 {HORIZONS} 개월 중 하나")
    try:
        idx = float(inputs.get("index_annual") if inputs.get("index_annual") is not None else 8)
    except (TypeError, ValueError):
        raise FinanceError("지수 연 기대 수익률은 숫자(%)") from None
    if not -30 <= idx <= 40:
        raise FinanceError("지수 연 기대 수익률은 −30~40%")
    if _is_kr(t):
        b = {"price": _last_close(t)[1], "div_yield": 0.0}
    else:
        b = _base_values(t)
    price = inputs.get("price") or b.get("price")
    if not price:
        raise FinanceError("지금 주가를 받지 못했습니다")
    base_default = b.get(basis)
    T = months / 12
    div = float(inputs.get("div_yield") if inputs.get("div_yield") is not None else (b.get("div_yield") or 0))
    rows = []
    for s in inputs.get("scenarios") or []:
        name = _clean(s.get("name"), 60) or "시나리오"
        base = s.get("base") if s.get("base") not in (None, "") else base_default
        try:
            base, g, m, prob = float(base), float(s.get("growth") or 0), float(s.get("multiple") or 0), float(s.get("prob") or 0)
        except (TypeError, ValueError):
            raise FinanceError(f"'{name}': 숫자 칸(기준 값·성장률·배수·확률)을 확인해 주세요") from None
        if base <= 0:
            raise FinanceError(f"'{name}': 기준 값({BASES[basis]})이 없거나 0 이하 — 적자면 기준을 주당 매출(PSR)로 바꾸세요")
        if not (-60 <= g <= 150) or not (0.3 <= m <= 300) or not (0 <= prob <= 100):
            raise FinanceError(f"'{name}': 성장률 −60~150%, 배수 0.3~300, 확률 0~100 안에서")
        pt = base * (1 + g / 100) ** T * m
        total = (pt / price - 1) * 100 + div * T
        rows.append({"name": name, "prob": prob, "base": round(base, 2), "growth": g, "multiple": m, "why": _clean(s.get("why"), 600),
                     "price_then": round(pt, 2), "total": round(total, 1),
                     "annual": round(((1 + total / 100) ** (1 / T) - 1) * 100, 1) if total > -100 else None,
                     "from_multiple": round((m / (price / base) - 1) * 100, 1),   # 배수 변화만으로 생기는 몫
                     "from_growth": round(((1 + g / 100) ** T - 1) * 100, 1)})
    if not rows:
        raise FinanceError("시나리오를 하나 이상 적어 주세요")
    ptot = sum(r["prob"] for r in rows)
    if ptot <= 0:
        for r in rows:
            r["prob"] = round(100 / len(rows), 1)
        ptot = 100
    exp_total = sum(r["total"] * r["prob"] for r in rows) / ptot
    exp_price = sum(r["price_then"] * r["prob"] for r in rows) / ptot
    idx_total = ((1 + idx / 100) ** T - 1) * 100
    cur_mult = price / base_default if base_default and base_default > 0 else None
    hurdle = None
    if cur_mult:
        need = ((1 + idx_total / 100 - div * T / 100)) ** (1 / T) - 1
        hurdle = round(need * 100, 1)
    lo = min(rows, key=lambda r: r["total"])
    res = {"ticker": t, "basis": basis, "basis_label": BASES[basis], "mult_name": MULT_NAME[basis], "months": months,
           "price": price, "price_date": b.get("price_date"), "base_default": base_default,
           "current_multiple": round(cur_mult, 1) if cur_mult else None, "div_yield": round(div, 2),
           "scenarios": rows, "prob_total": round(ptot, 1),
           "expected_total": round(exp_total, 1), "expected_annual": round(((1 + exp_total / 100) ** (1 / T) - 1) * 100, 1) if exp_total > -100 else None,
           "expected_price": round(exp_price, 2), "index_annual": idx, "index_total": round(idx_total, 1),
           "excess": round(exp_total - idx_total, 1), "worst": {"name": lo["name"], "total": lo["total"]},
           "hurdle_growth": hurdle,
           "hurdle_reads": (f"출구 배수를 지금({round(cur_mult, 1)}배)과 같게 두면, {months}개월 동안 지수만큼({round(idx_total, 1)}%) 벌려면 "
                            f"{BASES[basis]}가 연 {hurdle}% 커야 함") if hurdle is not None else None,
           "computed_at": _now()}
    return res


def save_expect(ticker: str, inputs: dict, created_by: str = "byeong") -> dict:
    t = _sym(ticker)
    for s in inputs.get("scenarios") or []:
        _no_banned(s.get("why"))
    res = compute_expect(t, inputs)
    clean_inputs = {"basis": res["basis"], "months": res["months"], "index_annual": res["index_annual"],
                    "scenarios": [{k: s.get(k) for k in ("name", "prob", "growth", "multiple", "why", "base")} for s in inputs.get("scenarios") or []]}
    c = _conn()
    try:
        with c:
            c.execute("INSERT INTO fin_pick_expect (ticker, inputs, result, created_by, updated_at) VALUES (?,?,?,?, datetime('now','localtime')) "
                      "ON CONFLICT(ticker) DO UPDATE SET inputs=excluded.inputs, result=excluded.result, created_by=excluded.created_by, "
                      "updated_at=excluded.updated_at",
                      (t, json.dumps(clean_inputs, ensure_ascii=False), json.dumps(res, ensure_ascii=False), created_by))
    finally:
        c.close()
    return res


# ---------------------------------------------------------------- 포트폴리오 1단계: 기간별 상관

def decided(include: tuple = ("매수 결정",)) -> list[dict]:
    return [p for p in list_picks() if p["stage"] in include]


def build_corr(period: str = "1y", adjust: str = "raw", with_holdings: bool = False) -> dict:
    """매수 결정 종목(+선택: 지금 보유 종목)을 기간(3·6·9·12·24개월) 순서로 줄 세운 상관 행렬과 기간 묶음마다의 평균 상관."""
    from app.modules.finance import portfolio
    picks = decided()
    hz = {p["ticker"]: p.get("horizon") for p in picks}
    syms = [p["ticker"] for p in picks]
    held = []
    if with_holdings:
        from app.modules.finance import news
        for h in news.holdings():
            if h["symbol"] not in syms:
                held.append(h["symbol"])
        syms += held
    if len(syms) < 2:
        return {"ok": False, "picks": picks, "note": "매수 결정한 종목이 둘 이상이어야 상관을 봅니다 — 기업 분석에서 [매수 결정]을 누르면 여기로 들어옵니다"}
    syms = syms[:portfolio.MAX_BASKET]
    c = portfolio.correlation(syms, period, None, 1.0, adjust, "auto")
    use = c["symbols"]
    order = sorted(range(len(use)), key=lambda i: (hz.get(use[i]) or 999, use[i]))
    M = c["matrix"]
    mat = [[M[i][j] for j in order] for i in order]
    s2 = [use[i] for i in order]
    groups = []
    for h in HORIZONS:
        g = [s for s in s2 if hz.get(s) == h]
        if not g:
            continue
        ix = [s2.index(s) for s in g]
        offs = [mat[a][b] for k, a in enumerate(ix) for b in ix[k + 1:] if mat[a][b] is not None]
        groups.append({"months": h, "symbols": g, "avg_corr": round(sum(offs) / len(offs), 3) if offs else None})
    high = []
    for i in range(len(s2)):
        for j in range(i + 1, len(s2)):
            r = mat[i][j]
            if r is not None and r >= 0.7:
                same = hz.get(s2[i]) and hz.get(s2[i]) == hz.get(s2[j])
                high.append({"a": s2[i], "b": s2[j], "r": r, "same_horizon": bool(same)})
    high.sort(key=lambda x: -x["r"])
    names = dict(zip(use, c["names"]))
    return {"ok": True, "symbols": s2, "names": [names.get(s, s) for s in s2], "horizon": [hz.get(s) for s in s2],
            "held_only": held, "matrix": mat, "avg_corr": c["avg_corr"], "groups": groups, "high": high[:12],
            "period": period, "period_label": c["period_label"], "adjust": adjust, "adjust_label": c["adjust_label"],
            "start": c["start"], "end": c["end"], "n_days": c["n_days"], "bench": c["bench"].get("label"),
            "vol": [c["vol"][use.index(s)] for s in s2],
            "weights": {p["ticker"]: p.get("weight") for p in picks},
            "reads": ("상관계수 = 두 종목의 하루 수익률이 같은 방향으로 움직인 정도(−1 ~ +1). 0.7 넘으면 '거의 같이 움직임' — "
                      "한 전제가 깨질 때 함께 흔들린다. 같은 기간 묶음 안에서 상관이 높으면, 팔 시점도 같아 위험이 한꺼번에 몰린다.")}


# ---------------------------------------------------------------- 포트폴리오 2단계: 전제 · 신호

def list_premises(ticker: Optional[str] = None, all_: bool = False) -> list[dict]:
    if ticker == "*":
        rows = _q("SELECT * FROM fin_premises WHERE active = 1 ORDER BY ticker IS NOT NULL, ticker, id")
    elif ticker:
        rows = _q("SELECT * FROM fin_premises WHERE active = 1 AND ticker = ? ORDER BY id", (ticker,))
    else:
        rows = _q("SELECT * FROM fin_premises WHERE active = 1 AND ticker IS NULL ORDER BY id")
    for r in rows:
        r["metric_ko"] = METRICS.get(r["metric"] or "", {}).get("ko")
        r["unit"] = METRICS.get(r["metric"] or "", {}).get("unit")
        r["log"] = _q("SELECT status, value, why, by_who, at FROM fin_premise_log WHERE premise_id = ? ORDER BY id DESC LIMIT 6", (r["id"],))
    return rows


def add_premise(ticker: Optional[str], kind: str, text: str, watch: Optional[str] = None, metric: Optional[str] = None,
                arg: Optional[str] = None, op: Optional[str] = None, threshold: Optional[float] = None, created_by: str = "byeong") -> dict:
    t = _sym(ticker) if ticker else None
    if t:
        _pick(t)
    if kind not in PREMISE_KINDS:
        raise FinanceError(f"전제 종류는 {PREMISE_KINDS} 중 하나")
    text = _clean(text, 400)
    if not text or len(text) < 6:
        raise FinanceError("전제를 6자 이상 적어 주세요")
    _no_banned(text, watch)
    metric = (metric or "").strip() or None
    if metric:
        if metric not in METRICS:
            raise FinanceError(f"숫자 기준은 {list(METRICS)} 중 하나")
        if op not in (">=", "<="):
            raise FinanceError("숫자 기준에는 op('>=' 이상이어야 함 / '<=' 이하여야 함)와 threshold 가 필요합니다")
        if threshold is None:
            raise FinanceError("threshold(기준 값)를 적어 주세요")
        if METRICS[metric]["need"] in ("fund", "price") and not t and metric != "group_corr":
            raise FinanceError("이 숫자 기준은 종목 전제에만 씁니다")
        if metric == "corr_pair":
            if not t or not arg:
                raise FinanceError("corr_pair 는 종목 전제이고 arg 에 상대 종목을 적습니다")
            arg = _sym(arg)
    pid = _x("INSERT INTO fin_premises (ticker, kind, text, watch, metric, arg, op, threshold, created_by) VALUES (?,?,?,?,?,?,?,?,?)",
             (t, kind, text, _clean(watch, 400), metric, (str(arg).strip() if arg else None), op if metric else None,
              float(threshold) if metric else None, created_by))
    if metric:
        try:
            check_one(pid, by="프로그램")
        except Exception:   # noqa: BLE001 — 숫자를 못 재도 전제는 남김
            pass
    return _q("SELECT * FROM fin_premises WHERE id = ?", (pid,))[0]


def remove_premise(pid: int) -> None:
    _x("UPDATE fin_premises SET active = 0 WHERE id = ?", (pid,))


def set_status(pid: int, status: str, why: str, by: str = "byeong") -> dict:
    if status not in PREMISE_STATUS:
        raise FinanceError(f"상태는 {PREMISE_STATUS} 중 하나")
    why = _clean(why, 1000)
    if not why or len(why) < 5:
        raise FinanceError("왜 그렇게 보는지(why)를 5자 이상")
    _no_banned(why)
    r = _q("SELECT * FROM fin_premises WHERE id = ? AND active = 1", (pid,))
    if not r:
        raise FinanceError(f"전제 #{pid} 가 없습니다")
    _log(pid, status, r[0].get("value"), why, by)
    return _q("SELECT * FROM fin_premises WHERE id = ?", (pid,))[0]


def _log(pid: int, status: str, value: Optional[float], why: Optional[str], by: str) -> None:
    c = _conn()
    try:
        with c:
            prev = c.execute("SELECT status FROM fin_premises WHERE id = ?", (pid,)).fetchone()
            c.execute("UPDATE fin_premises SET status = ?, status_why = ?, value = ?, checked_at = ?, checked_by = ? WHERE id = ?",
                      (status, why, value, _now(), by, pid))
            last = c.execute("SELECT status, value FROM fin_premise_log WHERE premise_id = ? ORDER BY id DESC LIMIT 1", (pid,)).fetchone()
            if not last or last["status"] != status or (prev and prev["status"] != status) or by not in ("프로그램",):
                c.execute("INSERT INTO fin_premise_log (premise_id, status, value, why, by_who) VALUES (?,?,?,?,?)", (pid, status, value, why, by))
    finally:
        c.close()


def _base_day(pr: dict) -> str:
    if pr.get("ticker"):
        p = _q("SELECT decided_at, stage FROM fin_picks WHERE ticker = ?", (pr["ticker"],))
        if p and p[0]["stage"] == "매수 결정" and p[0]["decided_at"]:
            return p[0]["decided_at"][:10]
    return (pr.get("created_at") or _now())[:10]


def metric_value(pr: dict) -> tuple[Optional[float], str]:
    """숫자 전제의 지금 값 → (값, 한 줄 설명)."""
    from app.modules.finance import dossier, gurus, portfolio
    m, t, arg = pr["metric"], pr.get("ticker"), pr.get("arg")
    if m in ("rev_growth", "op_margin", "fcf_margin"):
        ttm = dossier.financials(t, n=8).get("ttm") or {}
        v = ttm.get({"rev_growth": "revenue_growth", "op_margin": "op_margin", "fcf_margin": "fcf_margin"}[m])
        return v, f"최근 1년({ttm.get('label') or '?'}) 기준"
    if m in ("fwd_pe", "pe"):
        v = dossier.valuation_one(t)
        return v.get(m), f"{v.get('price_date') or ''} 종가 기준"
    if m == "div_yield":
        return dividend_facts(t).get("div_yield"), "최근 1년 배당 ÷ 시가총액"
    if m == "net_debt_ebitda":
        b = gurus.scorecard(t)["balance"]
        if b.get("net_cash") is not None and b["net_cash"] >= 0:
            return 0.0, "순현금 — 빚보다 현금이 많음"
        return b.get("net_debt_to_ebitda"), "순부채 ÷ 최근 1년 EBITDA"
    if m in ("excess_since", "drawdown"):
        day = _base_day(pr)
        c, _ = portfolio._closes(t, 2.5)
        ds = [d for d in sorted(c) if d >= day]
        if len(ds) < 2:
            return None, f"{day} 뒤 거래일이 아직 모자람"
        if m == "drawdown":
            peak = max(c[d] for d in ds)
            return round((c[ds[-1]] / peak - 1) * 100, 1), f"{ds[0]} 뒤 고점 대비"
        s, _ = portfolio._closes("SPY", 2.5)
        sd = [d for d in ds if d in s]
        if len(sd) < 2:
            return None, "SPY 일봉이 모자람"
        mine = (c[sd[-1]] / c[sd[0]] - 1) * 100
        spy = (s[sd[-1]] / s[sd[0]] - 1) * 100
        return round(mine - spy, 1), f"{sd[0]}~{sd[-1]}: 이 종목 {mine:+.1f}% · SPY {spy:+.1f}%"
    if m == "corr_pair":
        r = portfolio.correlation([t, arg], "3m", None, 1.0, "raw", "auto")
        return r["matrix"][0][1], f"{t}–{arg} 최근 3개월 일간 수익률 상관"
    if m == "group_corr":
        ps = decided()
        try:
            h = int(arg) if arg else None
        except ValueError:
            h = None
        syms = [p["ticker"] for p in ps if h is None or p.get("horizon") == h]
        if len(syms) < 2:
            return None, "묶음에 종목이 둘이 안 됨"
        r = portfolio.correlation(syms[:portfolio.MAX_BASKET], "3m", None, 1.0, "raw", "auto")
        return r["avg_corr"], f"{'전체' if h is None else f'{h}개월 묶음'} {len(syms)}종목 최근 3개월 평균 상관"
    raise FinanceError(f"모르는 숫자 기준 {m}")


def _judge(op: str, thr: float, v: float) -> str:
    ok = v >= thr if op == ">=" else v <= thr
    if not ok:
        return "깨짐"
    band = abs(thr) * WARN_BAND if thr else 0.05
    near = (v - thr) < band if op == ">=" else (thr - v) < band
    return "약화" if near else "유지"


def check_one(pid: int, by: str = "프로그램") -> dict:
    pr = _q("SELECT * FROM fin_premises WHERE id = ?", (pid,))[0]
    if not pr.get("metric"):
        return {"id": pid, "skipped": "글로 된 전제 — Claude 또는 병철이 상태를 적음"}
    v, how = metric_value(pr)
    if v is None:
        _log(pid, "?", None, f"값을 재지 못함 — {how}", by)
        return {"id": pid, "status": "?", "why": how}
    st = _judge(pr["op"], pr["threshold"], v)
    unit = METRICS[pr["metric"]]["unit"]
    why = f"지금 {v:g}{unit} (전제: {pr['op']} {pr['threshold']:g}{unit}) — {how}"
    _log(pid, st, v, why, by)
    return {"id": pid, "status": st, "value": v, "why": why}


CHECK = {"running": False, "at": None, "errors": [], "n": 0}
_check_lock = threading.Lock()


def check_all() -> dict:
    """숫자 전제를 모두 다시 잰다. 글로 된 전제는 그대로."""
    if not _check_lock.acquire(blocking=False):
        return {"running": True}
    CHECK.update(running=True, errors=[], n=0)
    try:
        for pr in _q("SELECT id FROM fin_premises WHERE active = 1 AND metric IS NOT NULL"):
            try:
                check_one(pr["id"])
                CHECK["n"] += 1
            except Exception as e:   # noqa: BLE001
                CHECK["errors"].append(f"#{pr['id']}: {e}"[:200])
        return {"checked": CHECK["n"], "errors": CHECK["errors"]}
    finally:
        CHECK.update(running=False, at=_now())
        _check_lock.release()


def check_background(force: bool = False) -> dict:
    """화면을 열 때: 마지막 확인이 6시간보다 오래되면 뒤에서 다시 잰다."""
    if CHECK["running"]:
        return {"running": True}
    if not force and CHECK["at"] and (datetime.now() - datetime.strptime(CHECK["at"], "%Y-%m-%d %H:%M:%S")).total_seconds() < 6 * 3600:
        return {"running": False, "at": CHECK["at"]}
    threading.Thread(target=check_all, daemon=True).start()
    return {"running": True}


def corr_drift() -> Optional[dict]:
    """자동 신호: 매수 결정 종목 전체의 평균 상관이 1년보다 최근 3개월에 0.15 넘게 올랐나(= 분산 효과가 줄어듦)."""
    from app.modules.finance import portfolio
    syms = [p["ticker"] for p in decided()][:portfolio.MAX_BASKET]
    if len(syms) < 2:
        return None
    try:
        y = portfolio.correlation(syms, "1y", None, 1.0, "raw", "auto")["avg_corr"]
        q = portfolio.correlation(syms, "3m", None, 1.0, "raw", "auto")["avg_corr"]
    except Exception:   # noqa: BLE001
        return None
    if y is None or q is None:
        return None
    return {"avg_1y": y, "avg_3m": q, "diff": round(q - y, 3), "fired": q - y >= 0.15}


def signals(with_drift: bool = True) -> dict:
    """비중 조절 검토 신호: 약화·깨짐 전제(종목·포트폴리오) + 상관 쏠림(자동). 신호는 알림일 뿐, 비중은 병철이 정한다."""
    names = store.company_names()
    picks = {p["ticker"]: p for p in list_picks()}
    out = []
    for pr in list_premises("*"):
        if pr["status"] not in ("약화", "깨짐"):
            continue
        t = pr.get("ticker")
        p = picks.get(t) if t else None
        level = "강" if pr["status"] == "깨짐" else "약"
        if pr["kind"] == "투자 근거":
            act = "투자 근거가 깨짐 — 이 종목 비중을 줄이거나 근거를 다시 세울지 검토" if level == "강" else "투자 근거가 약해짐 — 비중을 늘리지 말고 근거를 다시 확인"
        else:
            act = "전제한 상관 구조가 무너짐 — 같이 움직이는 종목들의 합친 비중을 검토" if level == "강" else "상관 구조가 기준에 다가옴 — 다음 확인 때 다시 봄"
        out.append({"level": level, "kind": pr["kind"], "ticker": t, "name": names.get(t, t) if t else "포트폴리오 전체",
                    "horizon": p.get("horizon") if p else None, "weight": p.get("weight") if p else None,
                    "premise_id": pr["id"], "premise": pr["text"], "status": pr["status"], "why": pr.get("status_why"),
                    "checked_at": pr.get("checked_at"), "action": act})
    # v61: 옛 자동 신호(원래 수익률 평균 상관 1년 vs 3개월)는 시장 전체 하락에도 울려서 빼고,
    # 전제한 상관(짝마다, 베타 보정) vs 최근 3개월 + 시장 동조화(참고)로 바꿈 → rebalance.corr_signals
    from app.modules.finance import rebalance
    corr = None
    if with_drift:
        try:
            corr = rebalance.corr_signals()
            out += corr["signals"]
        except Exception as e:   # noqa: BLE001 — 가격을 못 받아도 다른 신호는 보여 줌
            corr = {"error": str(e)[:200]}
    due = rebalance.due_scan()
    out += due["signals"]
    rank = {"강": 0, "약": 1, "확인": 2, "참고": 3}
    out.sort(key=lambda s: (rank.get(s["level"], 9), s["ticker"] or ""))
    return {"signals": out, "corr": {k: corr.get(k) for k in ("market", "missing", "baseline", "error") if k in corr} if corr else None,
            "upcoming": due["upcoming"], "check": dict(CHECK),
            "reads": ("신호는 '검토하라'는 알림입니다. 강 = 전제가 깨짐, 약 = 기준에 10% 안쪽으로 다가옴(또는 글로 '약화'라고 적음), "
                      "확인 = 글로 된 전제의 확인 날짜가 지남, 참고 = 시장 전체가 함께 흔들림(종목 비중 문제가 아님). 비중은 병철이 정합니다.")}


# ---------------------------------------------------------------- 계획 (Claude 가 MCP 로 채울 곳)

def plan() -> dict:
    out = {"picks": [], "premises_to_review": [], "rules": RULES, "steps": [{"key": k, "title": t} for k, t, _ in STEPS]}
    for p in list_picks():
        if p["stage"] == "뺌":
            continue
        miss = [k for k in STEP_KEYS if k not in p["steps_done"]]
        out["picks"].append({"ticker": p["ticker"], "name": p["name"], "stage": p["stage"], "horizon": p.get("horizon"),
                             "missing_steps": miss, "has_expect": p.get("expected") is not None, "premises": p["premises"]})
    week = (datetime.now() - timedelta(days=7)).strftime("%Y-%m-%d")
    for pr in list_premises("*"):
        if not pr.get("metric") and (not pr.get("checked_at") or pr["checked_at"] < week):
            out["premises_to_review"].append({"id": pr["id"], "ticker": pr.get("ticker"), "kind": pr["kind"], "text": pr["text"],
                                              "watch": pr.get("watch"), "status": pr["status"], "checked_at": pr.get("checked_at")})
    return out


# ---------------------------------------------------------------- 있는 자료로 초안 (구독 Claude 먼저 → 무료 모델, 웹 검색 없음)

DRAFT: dict[str, dict] = {}


def _draft_prompt(f: dict, steps: list[str]) -> str:
    ops = "\n".join(f"O{i + 1} [{o['side']}] {o.get('who')} ({o.get('role') or '소속 미상'}, {o.get('date') or '날짜 미상'}): "
                    f"{(o.get('ko') or o.get('quote') or '')[:300]}" for i, o in enumerate(f["opinions"][:24])) or "(없음)"
    news = "\n".join(f"N{i + 1} [{n['tone']}·{n.get('strength') or 1}] {n['day']} {(n.get('title_ko') or n['title'])[:140]} — {(n.get('why') or '')[:160]}"
                     for i, n in enumerate(f["news"][:40])) or "(없음)"
    dz = f["dossier"]
    dzt = "\n".join(f"[{k}] {dz[k][:1800]}" for k in ("business", "moat", "industry", "management", "risks", "valuation") if dz.get(k)) or "(심층 분석 없음)"
    guide = "\n".join(f"- {k}: {STEP_TITLE[k]} — {dict((a, c) for a, _, c in STEPS)[k]}" for k in steps)
    return (
        f"회사: {f['ticker']} {f['name']} · 섹터 {f.get('sector') or '?'} · {f.get('sub_industry') or ''}\n"
        f"병철이 관심을 가진 이유: {f.get('note') or '(없음)'}\n\n"
        f"[배당·재무 숫자 — 프로그램 계산]\n{json.dumps({k: v for k, v in f['dividend'].items() if k != 'reads'}, ensure_ascii=False)[:2500]}\n\n"
        f"[심층 분석에서 가져온 칸]\n{dzt}\n\n[최근 6개월 호재·악재 후보 (N 번호)]\n{news}\n\n"
        f"[원문 대조로 검증된 사람들의 말 (O 번호) — 기업가·투자자·애널리스트]\n{ops}\n\n"
        f"쓸 관점:\n{guide}\n\n"
        "규칙: 위 자료에 있는 것만 쓴다(웹을 볼 수 없음 — 지어내지 않음). 사라·팔라·목표가는 쓰지 않는다. 쉬운 한국어로, 개념 → 논리 → 큰 그림 순서.\n"
        "패러다임의 voices 는 반드시 위 O 번호 중에서만 ref 로 고른다(said 는 비워도 됨 — 프로그램이 원문을 넣음). 자료에 맞는 말이 없으면 voices 를 비운다.\n"
        "장기 호재·악재는 N 중 몇 분기~몇 년 이어질 것만 골라 묶고, 단기 소음은 버린다.\n"
        "JSON 하나로만 답: {\"steps\": {\"<관점 키>\": {\"summary\": \"한 줄\", \"body\": \"마크다운 400~1500자\", \"data\": {...관점 설명의 data 모양}}}}"
    )


def draft(ticker: str, force: bool = False) -> dict:
    """있는 자료(심층 분석·검증된 말·뉴스·숫자)만으로 1단계 초안. 웹 검색이 필요한 깊은 분석은 Claude 대화에서 MCP 로."""
    from app.modules.youtube import textllm
    t = _sym(ticker)
    st = DRAFT.setdefault(t, {})
    st.update(running=True, error=None, started=_now())
    try:
        f = facts(t)
        steps = [k for k in STEP_KEYS if force or k not in f["saved"]]
        if not steps:
            st.update(running=False, done=_now(), note="다섯 관점이 모두 있습니다 (다시 쓰려면 force)")
            return st
        body, use = textllm.text_llm(_draft_prompt(f, steps), max_tokens=12000, task="finance.build", prefer="claude")
        got = (body or {}).get("steps") if isinstance(body, dict) else None
        if not isinstance(got, dict):
            raise FinanceError("모델 답에 steps 가 없습니다")
        who = f"ai:{use.get('model') or 'llm'}" if isinstance(use, dict) else "ai:llm"
        saved, errs = [], []
        for k in steps:
            s = got.get(k)
            if not isinstance(s, dict):
                continue
            data = s.get("data") or {}
            if k == "paradigm":   # voices 는 O 번호만 — 원문(검증된 말)으로 채움
                for sc in data.get("scenarios") or []:
                    vs = []
                    for v in sc.get("voices") or []:
                        ref = str((v or {}).get("ref") or "").strip().upper().lstrip("O")
                        if ref.isdigit() and 1 <= int(ref) <= len(f["opinions"]):
                            o = f["opinions"][int(ref) - 1]
                            vs.append({"who": o.get("who"), "role": o.get("role"), "said": o.get("ko") or o.get("quote"), "date": o.get("date"),
                                       "url": o.get("url"), "ref": f"O{ref}"})
                    sc["voices"] = vs
            try:
                save_step(t, k, s.get("summary") or "", s.get("body") or "", data, [], created_by=who)
                saved.append(k)
            except FinanceError as e:
                errs.append(f"{k}: {e}")
        st.update(running=False, done=_now(), saved=saved, errors=errs, model=who)
        return st
    except Exception as e:   # noqa: BLE001
        st.update(running=False, error=str(e)[:300], done=_now())
        return st


def draft_background(ticker: str, force: bool = False) -> dict:
    t = _sym(ticker)
    _pick(t)
    if (DRAFT.get(t) or {}).get("running"):
        return {"running": True}
    DRAFT[t] = {"running": True}
    threading.Thread(target=draft, args=(t, force), daemon=True).start()
    return {"running": True}


def meta() -> dict:
    return {"steps": [{"key": k, "title": t, "guide": g, "group": STEP_GROUP[k]} for k, t, g in STEPS], "horizons": list(HORIZONS), "stages": list(PICK_STAGES),
            "block_states": list(BLOCK_STATES),
            "decisions": list(DECISIONS), "bases": BASES, "mult_names": MULT_NAME, "premise_kinds": list(PREMISE_KINDS),
            "premise_status": list(PREMISE_STATUS), "metrics": {k: v["ko"] for k, v in METRICS.items()}, "anchor_reads": ANCHOR_READS}


# ---------------------------------------------------------------- v57.2 한 기업 4일 분석 일정
# 병철 2026-11-25 '앞으로 한 기업을 4일 분석한다고 생각하고, 매일 업무 시간을 구획해서 업무를 완료해'.
# 4일(v57.3 부터 주말 포함, 여러 종목 병렬). 하루를 시간 블록으로 나누고, 블록마다 무엇을 하는지(steps = 채울 칸)를 정한다. 예약 작업(매일)이
# build_today 로 종목마다 오늘 블록을 받아 하고 build_block_done 으로 남긴다. '분석 중' 종목은 기다리지 않고 함께 열린다.
PLAN_TEMPLATE = [
    {"title": "1일차 · 회사 자체", "blocks": [
        ("09:00", "10:30", "자료 모으기 — 최근 10-K·10-Q·실적 발표·통화·주주 서한, 오케스트라 기업 보고서·유튜브 요약", []),
        ("10:30", "12:00", "해자 — 바닥(지키는 힘)과 위층(더 받는 힘), 증거와 약해지는 신호", ["moat"]),
        ("13:00", "14:30", "배당 및 재무구조 — 프로그램 숫자 읽기, 현금을 쓰는 순서", ["dividend"]),
        ("14:30", "16:30", "이해관계자 지도 — 고객·공급사·경쟁사·정부·대주주·경영진, 각자의 이익과 힘", ["stakes"]),
        ("16:30", "17:00", "출처 대조·일지 — 숫자·날짜를 원문과 맞추고 내일 넘길 질문 적기", []),
    ]},
    {"title": "2일차 · 세상과 위험", "blocks": [
        ("09:00", "10:30", "지정학·정책 리스크 모으기 — 수출통제·관세·대만·유럽 규제·데이터 주권·전력·세제", []),
        ("10:30", "12:30", "이해관계·지정학 칸 완성 — 리스크마다 가능성·영향·볼 것", ["stakes"]),
        ("13:30", "15:30", "업종의 업황 및 특성 — 사이클 위치, 경쟁 구도, 병목", ["industry"]),
        ("15:30", "17:00", "패러다임 시나리오 — 기업가·유명 투자자의 말과 행동(13F·서한·인터뷰)", ["paradigm"]),
        ("17:00", "17:30", "출처 대조·일지", []),
    ]},
    {"title": "3일차 · 시간과 남의 눈", "blocks": [
        ("09:00", "11:00", "장기 호재·악재 — 몇 분기~몇 년 동안 스며들 일만", ["catalysts"]),
        ("11:00", "13:00", "전문가들의 배수·기대 수익률 — 애널리스트 목표가·평가 방식, 유명 투자자의 기준, 시장이 담은 기대", ["experts"]),
        ("14:00", "16:00", "유튜브·말말말·검증된 의견을 칸들에 녹이고 엇갈림 정리", []),
        ("16:00", "17:00", "출처 대조·일지", []),
    ]},
    {"title": "4일차 · 숫자와 결정 준비", "blocks": [
        ("09:00", "11:00", "2단계 기대 수익 — 배수 기준 다섯 가지와 전문가 시각을 맞대 시나리오 계산", ["expect"]),
        ("11:00", "12:30", "전제 초안 — 무엇이 깨지면 이 종목을 산 이유가 무너지나(숫자 전제 포함)", ["premises"]),
        ("13:30", "15:30", "전 칸 사실 대조 — 지금도 유효한가(날짜·수정·철회)", []),
        ("15:30", "16:30", "한눈에 요약·병철에게 물을 것 — 결정은 병철이 화면 버튼으로", []),
    ]},
]
BLOCK_STATES = ("대기", "진행", "끝", "건너뜀")


def _workdays(start: date, n: int) -> list[date]:
    # v57.3 병철 2026-11-25 '주말도 상관없이' — 평일만 세지 않고 이어지는 n 일
    return [start + timedelta(days=i) for i in range(n)]


def _kst_today() -> date:
    return (datetime.utcnow() + timedelta(hours=9)).date()


def make_plan(ticker: str, start: Optional[str] = None, overwrite: bool = False) -> dict:
    """4일(주말 포함 이어지는 4일) 일정을 만든다. start 를 비우면 오늘(한국 날짜)."""
    t = _sym(ticker)
    _pick(t)
    if not overwrite and _q("SELECT 1 FROM fin_pick_plans WHERE ticker = ?", (t,)):
        return get_plan(t)
    d0 = date.fromisoformat(start) if start else _kst_today()
    dates = _workdays(d0, len(PLAN_TEMPLATE))
    days = [{"day": i + 1, "date": dt.isoformat(), "title": tp["title"],
             "blocks": [{"start": a, "end": b, "title": ti, "steps": st, "state": "대기", "note": None, "by": None, "at": None}
                        for a, b, ti, st in tp["blocks"]]}
            for i, (tp, dt) in enumerate(zip(PLAN_TEMPLATE, dates))]
    c = _conn()
    try:
        with c:
            c.execute("INSERT INTO fin_pick_plans (ticker, start_date, days) VALUES (?,?,?) ON CONFLICT(ticker) DO UPDATE SET "
                      "start_date=excluded.start_date, days=excluded.days, state='진행', updated_at=datetime('now','localtime')",
                      (t, dates[0].isoformat(), json.dumps(days, ensure_ascii=False)))
    finally:
        c.close()
    return get_plan(t)


def get_plan(ticker: str) -> Optional[dict]:
    r = _q("SELECT * FROM fin_pick_plans WHERE ticker = ?", (ticker,))
    if not r:
        return None
    p = r[0]
    p["days"] = _j(p["days"], [])
    today = _kst_today().isoformat()
    for d in p["days"]:
        bs = d["blocks"]
        d["done"] = sum(1 for b in bs if b["state"] in ("끝", "건너뜀"))
        d["total"] = len(bs)
        d["today"] = d["date"] == today
        d["late"] = d["date"] < today and d["done"] < d["total"]
    p["done"] = sum(d["done"] for d in p["days"])
    p["total"] = sum(d["total"] for d in p["days"])
    nxt = next(((d, b) for d in p["days"] for b in d["blocks"] if b["state"] in ("대기", "진행")), None)
    p["next"] = {"day": nxt[0]["day"], "date": nxt[0]["date"], **nxt[1]} if nxt else None
    return p


def plan_brief(ticker: str) -> Optional[dict]:
    p = get_plan(ticker)
    if not p:
        return None
    return {"state": p["state"], "done": p["done"], "total": p["total"],
            "days": [{"day": d["day"], "date": d["date"], "done": d["done"], "total": d["total"], "today": d["today"], "late": d["late"]} for d in p["days"]]}


def set_block(ticker: str, day: int, block: int, state: str, note: Optional[str] = None, by: str = "claude") -> dict:
    t = _sym(ticker)
    if state not in BLOCK_STATES:
        raise FinanceError(f"블록 상태는 {BLOCK_STATES} 중 하나")
    p = get_plan(t)
    if not p:
        raise FinanceError(f"{t} 의 4일 일정이 없습니다 — make_plan 먼저")
    try:
        b = p["days"][int(day) - 1]["blocks"][int(block)]
    except (IndexError, ValueError, TypeError):
        raise FinanceError("day(1~4)·block(0부터) 번호를 확인해 주세요") from None
    _no_banned(note)
    b.update(state=state, note=_clean(note, 2000), by=by, at=_now())
    days = [{k: v for k, v in d.items() if k not in ("done", "total", "today", "late")} for d in p["days"]]
    finished = all(x["state"] in ("끝", "건너뜀") for d in days for x in d["blocks"])
    _x("UPDATE fin_pick_plans SET days = ?, state = ?, updated_at = datetime('now','localtime') WHERE ticker = ?",
       (json.dumps(days, ensure_ascii=False), "끝" if finished else "진행", t))
    return get_plan(t)


def _redate(ticker: str, today: str) -> None:
    r = _q("SELECT start_date, days FROM fin_pick_plans WHERE ticker = ?", (ticker,))
    if not r:
        return
    d0 = date.fromisoformat(r[0]["start_date"])
    days = _j(r[0]["days"], [])
    changed = False
    for i, d in enumerate(days):
        want = (d0 + timedelta(days=i)).isoformat()
        if d.get("date") != want and d.get("date", "") > today and want >= today:
            d["date"] = want
            changed = True
    if changed:
        _x("UPDATE fin_pick_plans SET days = ?, updated_at = datetime('now','localtime') WHERE ticker = ?",
           (json.dumps(days, ensure_ascii=False), ticker))


def today_work(start_next: bool = False) -> dict:
    """예약 작업이 부르는 것: 진행 중인 모든 일정의 오늘(또는 밀린) 블록.
    v57.3 병철 2026-11-25 '올려둔 종목을 병렬적으로, 주말도 상관없이' — start_next 면 '분석 중'인데 일정이 없는 종목마다
    오늘부터 4일 일정을 한꺼번에 연다. todo 는 종목 섞어서 날짜·블록 순, works 는 종목별 요약."""
    today = _kst_today().isoformat()
    opened = []
    # v57.4 병철 2026-11-27 '새로 등록된 종목은 내가 주문을 하면 그때부터 4일 분량으로' — 종목을 더하기만 해서는 열리지 않는다.
    # 일정은 병철이 화면의 [4일 분석 주문](order_plan)으로 연다. start_next 는 옛 호출을 깨지 않으려 남겨 둔 것(기본 False).
    if start_next:
        for r in waiting_orders():
            make_plan(r["ticker"])
            opened.append(r["ticker"])
    waiting = [r["ticker"] for r in waiting_orders()]
    active = [r["ticker"] for r in _q("SELECT ticker FROM fin_pick_plans WHERE state = '진행' ORDER BY start_date, created_at")]
    for t in active:   # v57.3 평일만 세던 옛 일정: 아직 오지 않은 날을 시작일부터 이어지는 날로 당김(한 번, 상태는 그대로)
        _redate(t, today)
    if not active:
        return {"today": today, "todo": [], "works": [], "waiting_order": waiting,
                "note": "진행 중인 4일 일정이 없습니다" + (f" — 주문을 기다리는 종목: {', '.join(waiting)} (병철이 화면에서 주문하면 열림)" if waiting else "")}
    names = store.company_names(active)
    todo, works = [], []
    for t in active:
        p = get_plan(t)
        mine = []
        for d in p["days"]:
            if d["date"] > today:
                continue
            for i, b in enumerate(d["blocks"]):
                if b["state"] in ("대기", "진행"):
                    mine.append({"ticker": t, "name": names.get(t, t), "day": d["day"], "date": d["date"], "block": i, **b})
        todo += mine
        works.append({"ticker": t, "name": names.get(t, t), "opened_today": t in opened, "start_date": p["start_date"],
                      "reserved": p["start_date"] > today,
                      "end_date": p["days"][-1]["date"] if p["days"] else None, "done": p["done"], "total": p["total"],
                      "todo_count": len(mine), "next": p["next"]})
    todo.sort(key=lambda x: (x["date"], x["day"], x["start"], x["block"]))
    return {"today": today, "parallel": True, "opened_today": opened, "waiting_order": waiting, "works": works, "todo": todo,
            "how": ("여러 종목을 함께 진행한다(병렬). 한 번 돌 때 종목마다 가장 이른 '대기' 블록을 하나씩 — 밀린 것 먼저. "
                    "칸(steps)이 있는 블록은 build_facts 와 웹·공시·Bigdata.com 으로 확인한 뒤 save_build_step 으로 저장하고, "
                    "expect 는 save_build_expect, premises 는 add_build_premise. 블록마다 build_block_done(ticker, day, block, '끝', note) — "
                    "note 에 무엇을 확인했고 무엇이 남았는지 한두 문장. 미래 날짜의 블록은 하지 않는다(오늘 몫만). "
                    "waiting_order(주문을 기다리는 종목)는 일정을 열지 않는다 — 병철이 화면에서 주문한다."),
            "rules": RULES}


# ---------------------------------------------------------------- v57.4 4일 분석 주문 (예약)
# 병철 2026-11-27 '새로 등록된 종목이 있어서 내가 주문을 하면 그때부터 쭉 기업 분석하는 작업 4일 분량으로 작업하도록 예약기능'.
# 종목을 더하면 '주문 기다림'. 병철이 화면에서 [4일 분석 주문]을 누르면 그날(또는 고른 날)부터 이어지는 4일 일정이 열리고,
# 예약 작업(claude.ai, build_today)이 그때부터 날마다 블록을 이어 한다. 시작 전이면 [주문 취소]로 거둘 수 있다.

def waiting_orders() -> list[dict]:
    """'분석 중'인데 4일 일정이 없는 종목 = 병철의 주문을 기다리는 종목."""
    return _q("SELECT p.ticker, p.created_at FROM fin_picks p LEFT JOIN fin_pick_plans g ON g.ticker = p.ticker "
              "WHERE p.stage = '분석 중' AND g.ticker IS NULL ORDER BY p.created_at")


def order_plan(ticker: str, start: Optional[str] = None) -> dict:
    """4일 분석 주문 — start(YYYY-MM-DD)를 비우면 오늘(한국 날짜)부터, 미래 날짜면 그날부터(예약).
    이미 진행 중이면 거절, 끝난 일정이면 새로 짠다(다시 분석)."""
    t = _sym(ticker)
    p = _pick(t)
    if p["stage"] == "뺌":
        raise FinanceError(f"{t} 는 '뺌' 상태입니다 — 결정을 '분석 중'으로 돌린 뒤 주문하세요")
    today = _kst_today()
    if start:
        try:
            d0 = date.fromisoformat(start)
        except ValueError:
            raise FinanceError("시작일은 YYYY-MM-DD") from None
        if d0 < today:
            raise FinanceError("시작일은 오늘이나 그 뒤로 골라 주세요")
        if d0 > today + timedelta(days=60):
            raise FinanceError("시작일은 60일 안으로 골라 주세요")
    else:
        d0 = today
    g = get_plan(t)
    if g and g["state"] == "진행":
        raise FinanceError(f"{t} 는 이미 4일 분석이 진행 중입니다 ({g['start_date']} 시작, {g['done']}/{g['total']})")
    return make_plan(t, d0.isoformat(), overwrite=True)


def order_many(tickers: Optional[list[str]] = None, start: Optional[str] = None) -> dict:
    """여러 종목을 한꺼번에 주문. tickers 를 비우면 주문을 기다리는 종목 전부."""
    ts = [_sym(x) for x in tickers] if tickers else [r["ticker"] for r in waiting_orders()]
    ok, err = [], []
    for t in ts:
        try:
            order_plan(t, start)
            ok.append(t)
        except FinanceError as e:
            err.append({"ticker": t, "error": str(e)})
    return {"ordered": ok, "errors": err}


def cancel_plan(ticker: str) -> dict:
    """주문 취소 — 아직 한 블록도 손대지 않은 일정만. 이미 시작했으면 블록을 '건너뜀'으로."""
    t = _sym(ticker)
    g = get_plan(t)
    if not g:
        raise FinanceError(f"{t} 는 주문된 4일 일정이 없습니다")
    if g["state"] == "끝" or any(b["state"] != "대기" for d in g["days"] for b in d["blocks"]):
        raise FinanceError("이미 시작한 일정은 취소하지 않습니다 — 남은 블록을 '건너뜀'으로 바꿔 주세요")
    _x("DELETE FROM fin_pick_plans WHERE ticker = ?", (t,))
    return {"ticker": t, "cancelled": True}
