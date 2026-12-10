"""금융 모듈 API (6단계). main.py 에서 include 만 한다."""
import threading
from typing import Literal, Optional

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field

from app.core import memory
from app.modules.finance import build, briefing, analysis, collect, corr_daily, dossier, duel, gurus, macro_brief, markets, narrative, news, optimizer, paper, perf, portfolio, report_hunt, scheduler, store

router = APIRouter(prefix="/api/finance", tags=["금융"])


def _guard(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except (collect.FinanceError, memory.NoteRuleError) as e:
        raise HTTPException(400, str(e))


@router.get("/status")
def finance_status():
    s = store.status()
    s["auto"] = scheduler.state
    return s


@router.get("/meta")
def finance_meta():
    cfg = collect.config()
    return {"modes": analysis.MODES, "metrics": store.METRIC_LABEL, "edge_kinds": list(store.EDGE_KINDS),
            "edge_decisions": list(store.EDGE_DECISIONS), "sectors": cfg.get("sectors", {}),
            "benchmark": cfg.get("benchmark", "SPY")}


class RefreshIn(BaseModel):
    part: Literal["all", "macro", "prices", "companies", "consensus", "indices", "candles", "markets"] = "all"


@router.post("/refresh", status_code=202)
def refresh(r: RefreshIn):
    """뒤에서 받기 시작. 진행 상황은 /status 의 auto.running."""
    _guard(scheduler.run_background, r.part)
    return {"started": r.part}


@router.get("/indices")
def indices():
    """미국 주요 지수 최근 종가·전일 대비·연초 대비 (금융 탭 맨 위 띠)."""
    return store.index_quotes()


# ---- 6a 거시

@router.get("/series")
def series(kind: Optional[Literal["macro", "price"]] = None):
    return store.list_series(kind)


@router.get("/macro/pair")
def macro_pair(a: str, b: str, mode: str = "yoy", max_lag: int = Query(12, ge=1, le=24), since: Optional[str] = None,
               mode_b: Optional[str] = None):
    """mode = A 의 변환, mode_b = B 의 변환(없으면 같게). auto = 지표에 맞게(금리는 원래 값, 지수는 전년 대비 %)."""
    return _guard(store.macro_pair, a, b, mode, max_lag, since or None, mode_b or None)


@router.get("/macro/matrix")
def macro_matrix(mode: str = "yoy", since: Optional[str] = None):
    if mode != "auto" and mode not in analysis.MODES:
        raise HTTPException(400, f"mode 는 auto 또는 {list(analysis.MODES)} 중 하나")
    return store.macro_matrix(mode, since or None)


# ---- 6b 분기 궤적

@router.get("/companies")
def companies():
    return _guard(store.list_companies)


class CompanyIn(BaseModel):
    ticker: str = Field(min_length=1, max_length=10)
    sector: Optional[str] = None


@router.post("/companies", status_code=201)
def add_company(c: CompanyIn):
    """관심 기업 추가 — SEC 에서 바로 받아 오고(몇 초), 컨센서스 대조는 뒤에서 이어서 받는다(약 1분)."""
    res = _guard(collect.refresh_company, c.ticker, None, None, c.sector or None)

    def go():
        try:
            collect.refresh_consensus([res["ticker"]], max_calls=3)
        except Exception:
            pass
    threading.Thread(target=go, name=f"consensus-{res['ticker']}", daemon=True).start()
    res["indexes"] = store.index_of(res["ticker"])
    return res


@router.get("/companies/{ticker}/quarters")
def quarters(ticker: str, n: int = Query(8, ge=4, le=20)):
    return _guard(store.company_quarters, ticker, n)


@router.get("/companies/{ticker}/reports")
def reports(ticker: str, n: int = Query(12, ge=4, le=40)):
    """실적 발표 표: 회계연도·분기별 발표일, 발표 수치, 컨센서스, 차이, 검증."""
    return _guard(store.company_reports, ticker, n)


@router.post("/companies/{ticker}/verify")
def verify(ticker: str):
    """지금 다시 받아 대조 (SEC + Alpha Vantage 최대 4번, 1분 안팎)."""
    return _guard(collect.verify_company, ticker)


class GuidanceIn(BaseModel):
    text: str = Field(min_length=1)
    period_label: Optional[str] = None
    period_end: Optional[str] = None
    metric: Optional[str] = None
    low: Optional[float] = None
    high: Optional[float] = None


@router.post("/companies/{ticker}/guidance", status_code=201)
def add_guidance(ticker: str, g: GuidanceIn):
    return _guard(store.add_guidance, ticker, **g.model_dump())


@router.delete("/guidance/{gid}", status_code=204)
def delete_guidance(gid: int):
    store.delete_guidance(gid)
    return Response(status_code=204)


# ---- 6c 섹터

@router.get("/sectors")
def sectors(months: int = Query(6, ge=1, le=24)):
    return _guard(store.sector_strength, months)


class WeightsIn(BaseModel):
    weights: dict[str, float]
    basis: str = Field(min_length=1, description="바꾸는 근거 (필수, 병철의 결정 note 로 남음)")


@router.put("/weights")
def set_weights(w: WeightsIn):
    return _guard(store.set_weights, w.weights, w.basis)


# ---- 6d 관계 그래프

class EdgeIn(BaseModel):
    src: str
    dst: str
    kind: Literal["공급", "경쟁", "파트너", "합작", "투자"]
    item: str = Field(min_length=1)   # 무엇을 (공급 제품·경쟁 분야·제휴 내용·투자 규모)
    why: Optional[str] = None         # 왜 이 관계인가
    confidence: Literal["공시", "추정"] = "추정"
    source_url: Optional[str] = None
    section: Optional[str] = None
    as_of: Optional[str] = None
    note: Optional[str] = None
    src_name: Optional[str] = None
    dst_name: Optional[str] = None


class EdgePatchIn(BaseModel):
    item: Optional[str] = None
    why: Optional[str] = None
    note: Optional[str] = None
    source_url: Optional[str] = None
    section: Optional[str] = None
    as_of: Optional[str] = None


@router.get("/edges")
def edges(status: Optional[str] = None, ticker: Optional[str] = None):
    return store.list_edges(status or None, ticker or None)


@router.post("/edges", status_code=201)
def add_edge(e: EdgeIn):
    """병철이 화면에서 올리는 관계도 '후보'로 시작한다."""
    return _guard(store.add_edge_candidate, created_by="byeong", **e.model_dump())


@router.patch("/edges/{eid}")
def patch_edge(eid: int, p: EdgePatchIn):
    """관계의 설명(무엇을·왜·메모·출처)을 고친다 — 화면(병철)은 채택된 관계도 고칠 수 있다. 결정은 그대로."""
    return _guard(store.update_edge_candidate, eid, by="byeong", **p.model_dump())


@router.get("/relations-explain")
def relations_explain(center: Optional[str] = None, only_mixed: bool = False,
                      scope: Literal["in", "all"] = "in", sector: Optional[str] = None):
    """맨 아래 '관계 설명': 두 회사씩 묶어 왜 공급·경쟁·제휴하는지. scope=in 이면 S&P 500·나스닥 100 끼리만."""
    return store.relation_explanations(center or None, only_mixed, scope=scope, sector=sector or None)


@router.get("/relations/{ticker}")
def relations(ticker: str):
    """한 회사에서 본 관계 한눈에 (상대 회사마다 고객·공급사·경쟁사 등)."""
    return _guard(store.company_relations, ticker)


class EdgeDecisionIn(BaseModel):
    decision: Literal["채택", "기각"]
    basis: str = Field(min_length=1)


@router.post("/edges/{eid}/decision")
def decide_edge(eid: int, d: EdgeDecisionIn):
    return _guard(store.decide_edge, eid, d.decision, d.basis)


@router.get("/graph")
def graph(center: Optional[str] = None, hops: int = Query(1, ge=1, le=3), kinds: Optional[str] = None,
          candidates: bool = True, scope: Literal["in", "all"] = "in", sector: Optional[str] = None,
          max_nodes: int = Query(150, ge=20, le=600)):
    return store.graph(center or None, hops, [k for k in (kinds or "").split(",") if k], candidates,
                       scope=scope, sector=sector or None, max_nodes=max_nodes)


@router.get("/graph/focus")
def graph_focus(centers: str, strong: bool = True, per_center: int = Query(12, ge=3, le=40), scope: Literal["in", "all"] = "all"):
    """④ 기업 관계 집중 도식(v22): 고른 회사(쉼표로, 최대 6)와 직접 얽힌 유의미한 관계만, 역할(공급사·고객·경쟁사·제휴)과 함께."""
    return _guard(store.focus_graph, [c for c in centers.split(",") if c.strip()], strong, per_center, scope)


@router.get("/graph/pool")
def graph_pool():
    """집중 도식에 끌어 놓을 회사 목록 (심층 분석 → 관심 기업 → 유의미한 관계가 많은 순)."""
    return store.focus_pool()


@router.get("/edge-sectors")
def edge_sectors():
    """관계도 섹터 거르기 목록 + 범위 안 조사 진행률."""
    return {"sectors": store.sectors(), "coverage": store.research_coverage()}


@router.get("/edge-research")
def edge_research(limit: int = Query(30, ge=1, le=200)):
    """관계 탐구 기록 (Claude 가 정기적으로 조사한 것) + 다음에 볼 회사."""
    return {"log": store.list_edge_research(limit), "plan": store.edge_research_plan(8)}


# ---- 애널리스트·기관 견해

@router.get("/views")
def views(scope: Optional[str] = None, target: Optional[str] = None, limit: int = Query(30, ge=1, le=200)):
    return store.list_views(scope or None, target or None, limit)


@router.delete("/views/{vid}", status_code=204)
def delete_view(vid: int):
    store.delete_view(vid)
    return Response(status_code=204)


# ---- 기업 심층 분석 (v16). 회사 등록·글쓰기는 Claude(채팅 요청), 화면은 읽기 + 멈춤·동종 회사·지우기

@router.get("/company-search")
def company_search(q: str = Query("", max_length=60), limit: int = Query(12, ge=1, le=60)):
    """v66 티커·기업명(영문·한글, 대소문자 무시) 검색. q 가 비면 내 회사들(보고서·분석 목록·보유)."""
    from app.modules.finance import company_search as CS
    return {"items": CS.search(q, limit)}


@router.get("/company-link/{ticker}")
def company_link(ticker: str):
    """v66 ④ 기업 보고서 · 에크먼 렌즈 · 컨센서스 · 근거 카드의 지금 상태 — ③ 화면이 ④ 의 변경을 그대로 보여 줄 때 씀."""
    from app.modules.finance import company_search as CS
    try:
        return CS.link(ticker)
    except ValueError as e:
        raise HTTPException(400, str(e)) from None


@router.get("/dossiers")
def dossiers():
    return {"items": dossier.list_dossiers(), "sections": [{"key": k, "title": t} for k, t, _ in dossier.SECTIONS]}


@router.get("/dossiers/{ticker}")
def dossier_one(ticker: str, n: Optional[int] = Query(None, ge=1)):
    return _guard(dossier.get_dossier, ticker, n)


@router.get("/dossiers/{ticker}/gurus")
def dossier_gurus(ticker: str, n: Optional[int] = Query(None, ge=1)):
    """v39 구루의 눈: 이 회사(이 판까지)의 구루 평가."""
    return _guard(gurus.for_dossier, ticker, n)


class DossierPatch(BaseModel):
    status: Optional[Literal["분석 중", "멈춤"]] = None
    peers: Optional[list[str]] = Field(None, max_length=6)


@router.patch("/dossiers/{ticker}")
def dossier_patch(ticker: str, body: DossierPatch):
    d = _guard(dossier.set_dossier, ticker, body.status, body.peers)
    return {k: d[k] for k in ("ticker", "status", "peers")}


@router.delete("/dossiers/{ticker}", status_code=204)
def dossier_delete(ticker: str):
    dossier.delete_dossier(ticker)
    return Response(status_code=204)


# ---- ② 내 포트폴리오 · 상관 + 지수 캔들 (v20, portfolio.py)

@router.get("/index-candles")
def index_candles(n: int = Query(40, ge=5, le=120)):
    """맨 위 지수 칸의 작은 캔들 (지수를 따라가는 ETF 일봉으로 대신)."""
    return portfolio.index_candles(n)


@router.get("/candles")
def candles(symbol: str, tf: Literal["d", "w", "m"] = "d", n: int = Query(250, ge=20, le=2000)):
    """캔들(일·주·월봉) + 이동평균 5·10·20·60·120·200. 처음 보는 종목은 받는 데 몇 초~1분."""
    return _guard(portfolio.candles, symbol, tf, n)


@router.get("/portfolio")
def portfolio_get(refresh: Literal["auto", "now", "no"] = "auto"):
    """내 계좌: 토스증권 보유 종목(읽기만, 30분 넘었으면 새로) 또는 직접 적은 보유 종목."""
    return _guard(portfolio.portfolio, refresh)


class ManualRow(BaseModel):
    symbol: str = Field(min_length=1, max_length=12)
    qty: float = Field(gt=0)
    avg: float = Field(gt=0)
    currency: Optional[Literal["KRW", "USD"]] = None
    name: Optional[str] = Field(None, max_length=60)
    buy_fx: Optional[float] = Field(None, ge=500, le=3000)


class ManualIn(BaseModel):
    rows: list[ManualRow] = Field(default_factory=list, max_length=60)


class BuyFxIn(BaseModel):
    rate: Optional[float] = Field(None, description="달러 자산 평균 매수 환율 (비우면 토스 계좌 수익률에서 계산)")


@router.put("/portfolio/buyfx")
def portfolio_buyfx(b: BuyFxIn):
    """v36 원화 기준 수익률에 쓸 평균 매수 환율 직접 적기."""
    return _guard(portfolio.set_buy_fx, b.rate)


# ---- ② 기간 성과 v42 (perf.py) — 기준일 계좌에서 바꾼 것 · 실현손익 · 지수 비교
@router.get("/portfolio/perf")
def portfolio_perf(base: str = Query(perf.BASE_DEFAULT, pattern=r"^\d{4}-\d{2}-\d{2}$"), refresh_orders: bool = False):
    """기준일(한국 날짜) 계좌 기록부터 지금까지: 매매·실현손익·시간가중수익률 vs SPY·QQQ."""
    return _guard(perf.performance, base, refresh_orders)


class PerfPriceIn(BaseModel):
    key: str = Field(min_length=5, max_length=40, description="'티커|거래일|BUY/SELL'")
    price: Optional[float] = Field(None, description="1주 체결가(그 종목 통화). 비우면 지움")


@router.put("/portfolio/perf/price")
def portfolio_perf_price(b: PerfPriceIn):
    return _guard(perf.set_price, b.key, b.price)


@router.put("/portfolio/manual")
def portfolio_manual(m: ManualIn):
    return _guard(portfolio.set_manual, [r.model_dump() for r in m.rows])


@router.post("/portfolio/manual/add")
def portfolio_manual_add(r: ManualRow):
    """v61.2 다른 계좌 보유 한 종목 더하기 (같은 종목이면 수량 합치고 평균 단가 가중 평균)."""
    return _guard(portfolio.add_manual, r.symbol, r.qty, r.avg, r.currency, r.buy_fx)


@router.delete("/portfolio/manual/{symbol}")
def portfolio_manual_remove(symbol: str, qty: Optional[float] = Query(None, gt=0), currency: Optional[Literal["KRW", "USD"]] = None):
    """v76 다른 계좌 보유 한 종목 빼기 — qty 없으면 통째로, 있으면 그만큼 수량만 줄임 (토스 계좌 보유는 못 뺌)."""
    return _guard(portfolio.remove_manual, symbol, qty, currency)


@router.get("/corr")
def corr(symbols: str, period: Literal["3m", "6m", "1y", "3y"] = "1y", cap: float = Query(1.0, ge=0.05, le=1.0),
         weights: Optional[str] = None, adjust: Literal["raw", "excess", "beta"] = "raw", bench: str = "auto"):
    """종목 간 상관계수 (일간 수익률). symbols = 쉼표로, weights = '티커:비중,…'(선택).
    adjust(v22) = raw 원래 / excess 지수 빼기 / beta 베타 보정, bench = auto(공유 지수 자동) 또는 ETF 티커."""
    syms = [s for s in symbols.split(",") if s.strip()]
    w = None
    if weights:
        w = {}
        for part in weights.split(","):
            if ":" in part:
                k, v = part.split(":", 1)
                w[k.strip().upper()] = v
    return _guard(portfolio.correlation, syms, period, w, cap, adjust, bench)


@router.get("/corr/pair")
def corr_pair(a: str, b: str, period: Literal["3m", "6m", "1y", "3y"] = "1y", window: int = Query(60, ge=20, le=250),
              adjust: Literal["raw", "excess", "beta"] = "raw", bench: str = "auto"):
    return _guard(portfolio.correlation_pair, a, b, period, window, adjust, bench)


@router.get("/corr/daily")
def corr_daily_view(set: str = "", period: Literal["3m", "1y"] = "3m", adjust: Literal["raw", "beta"] = "beta", days: int = Query(120, ge=10, le=800)):
    """매일 상관계수 기록 (v35). set 을 비우면 기록하는 묶음 목록과 마지막 실행만, 주면 그 묶음의 흐름·가장 많이 바뀐 짝."""
    out = corr_daily.overview()
    if set:
        h = _guard(corr_daily.history, set, period, adjust, days)
        h.pop("all_movers", None)
        out["history"] = h
    return out


@router.post("/corr/daily/run", status_code=202)
def corr_daily_run():
    """지금 기록 (뒤에서). 처음이면 지난 60거래일을 거슬러 계산."""
    _guard(corr_daily.run_background)
    return corr_daily.overview()


@router.get("/news")
def news_view(days: int = Query(14, ge=1, le=120)):
    """v43 보유 종목 호재·악재 하루 정리 (③ 화면). 날짜마다 종목별 호재·악재·중립 + 한 줄 요약, 최근 7일 집계.
    v44: 재탕(이미 나온 내용)은 목록에서 빼고 repeats 로만, key = 주가를 올린 호재 · 내린 악재(핵심)."""
    return _guard(news.overview, days)


@router.post("/news/run", status_code=202)
def news_run():
    """지금 모으기 (뒤에서): SEC 공시 · Yahoo · Google 뉴스 → 무료 LLM 으로 호재·악재 나누기."""
    _guard(news.run_background)
    return {"state": news.STATE}


@router.post("/news/{nid}/irrelevant")
def news_irrelevant(nid: int):
    """화면의 [이 회사 소식 아님] — 이름만 같은 다른 회사 소식을 '무관'으로 돌리고 핵심 호재·악재에서 뺀다."""
    return _guard(news.mark_irrelevant, nid)


# ---- ⑤ 섹터 내러티브 v44 (narrative.py) — 내 종목이 속한 섹터에 지금 도는 이야기를 날마다 이어서
@router.get("/narratives")
def narratives_view(days: int = Query(30, ge=7, le=400)):
    """섹터마다 추적 중인 내러티브: 무엇인가 · 최근 방향(우호/비우호/혼조)·흐름·열기 · 날짜별 기록 · 근거 기사."""
    return _guard(narrative.overview, days)


@router.post("/narratives/run", status_code=202)
def narratives_run():
    """지금 살피기 (뒤에서): Google 뉴스 + 보유 종목 소식 + 애널리스트 견해 + 유튜브 장표 → 무료 LLM 이 섹터마다 내러티브를 이어 적음."""
    _guard(narrative.run_background)
    return {"state": narrative.STATE}


# ---- ① 아침 신문 v44 (paper.py) — 매일 9시, 그때까지 모은 기업·섹터·거시 정보를 한 장으로
@router.get("/briefing")
def briefing_view(day: Optional[str] = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$")):
    """v45 아침 사전 정리본 (밤사이 미국 시장 · 미국 전문가 코멘트 · 한국 아침 방송·매체) — 신문이 쓰기 전에 다른 LLM 들이 정리해 둔 것."""
    return _guard(briefing.view, day)


@router.post("/briefing/run", status_code=202)
def briefing_run(force: bool = Query(True), kinds: str = Query("", pattern=r"^[a-z_,]*$")):
    """지금 사전 정리 (뒤에서). force = 모든 갈래 다시. kinds = 'events,quotes' 처럼 주면 그 갈래만."""
    _guard(briefing.run_background, force, [k for k in kinds.split(",") if k] or None)
    return {"state": briefing.STATE}


@router.get("/paper")
def paper_view(day: str = Query("", pattern=r"^(\d{4}-\d{2}-\d{2})?$")):
    """그날 호(비우면 가장 최근 호): 재료(data) + LLM 이 쓴 기사(story) + 지난 호 날짜 목록."""
    return _guard(paper.view, day or None)


@router.post("/paper/run", status_code=202)
def paper_run(force: bool = False):
    """지금 만들기 (뒤에서). 오늘 호가 이미 있으면 기사만 다시 쓰고, force=true 면 지금까지의 정보로 재료부터 새로."""
    _guard(paper.run_background, force)
    return {"state": paper.STATE}


@router.get("/paper/gate")
def paper_gate_view(check: bool = False):
    """v74 수집 완료 게이트 — 최근 판정(last) · 재시도 대기 상태 · check=true 면 지금 다시 검사(기록 안 함, DB 만 읽음)."""
    from app.modules.finance import paper_gate
    out = {"last": paper_gate.last(), "state": paper_gate.STATE, "config": paper_gate.config()}
    if check:
        out["now"] = _guard(paper_gate.check_newspaper_readiness)
    return out


@router.get("/macro-brief")
def macro_brief_view(theme: str = "", days: int = Query(45, ge=7, le=400)):
    """v38 거시 분야별 주간 정리 · 공식 자료 · 리포트 · 지표 값 (⑥ 화면)."""
    return _guard(macro_brief.overview, theme or None, days)


@router.get("/macro-brief/brief")
def macro_brief_week(theme: str, week: str):
    return _guard(macro_brief.get_brief, theme, week) or {}


@router.get("/macro-brief/items/{iid}/image")
def macro_brief_image(iid: int):
    from fastapi.responses import FileResponse
    try:
        return FileResponse(macro_brief.image_path(iid), headers={"Cache-Control": "max-age=86400"})
    except collect.FinanceError as e:
        raise HTTPException(404, str(e))


@router.delete("/macro-brief/items/{iid}", status_code=204)
def macro_brief_item_delete(iid: int):
    _guard(macro_brief.delete_item, iid)
    from fastapi import Response
    return Response(status_code=204)


@router.get("/basket/prices")
def basket_prices(symbols: str, months: int = Query(24, ge=3, le=36)):
    """바구니 종목 + S&P 500(SPY) 종가를 같은 날짜에 맞춰 (v25) — 비중을 바꾸면 화면이 이것으로 바로 다시 그림."""
    return _guard(portfolio.basket_prices, [s for s in symbols.split(",") if s.strip()], months)


@router.get("/corr/bench")
def corr_bench():
    """상관 실험실 '기준 지수' 고르기 목록 (v22)."""
    return portfolio.bench_choices()


@router.get("/corr/pool")
def corr_pool():
    return portfolio.pool()


class SymbolIn(BaseModel):
    symbol: str = Field(min_length=1, max_length=12)


@router.post("/corr/extra", status_code=201)
def corr_extra(s: SymbolIn):
    """실험실 종목 모음에 종목 넣기 (일봉을 받아 보고 있으면 넣음)."""
    return _guard(portfolio.add_extra, s.symbol)


@router.delete("/corr/extra/{symbol}")
def corr_extra_delete(symbol: str):
    return portfolio.remove_extra(symbol)


class BasketIn(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    symbols: list[str] = Field(min_length=2, max_length=20)
    weights: Optional[dict[str, float]] = None
    shares: Optional[dict[str, float]] = None      # v27 주식 수 (계좌 총액 방식)
    total: Optional[float] = Field(None, ge=0)     # 계좌 총액 (cur 단위)
    cur: Optional[Literal["KRW", "USD"]] = None
    groups: Optional[list[dict]] = Field(None, max_length=20)   # v33 세부 그룹 [{id, name}]
    gof: Optional[dict[str, str]] = None                         # v33 종목 → 그룹 id
    saved_at: Optional[str] = None


class BasketsIn(BaseModel):
    baskets: list[BasketIn] = Field(default_factory=list, max_length=30)


@router.put("/corr/baskets")
def corr_baskets(b: BasketsIn):
    return _guard(portfolio.save_baskets, [x.model_dump() for x in b.baskets])


# ---- 시장 지표: 지수 · 원자재 · 환율 · 금리 (v23, markets.py)

@router.get("/markets")
def markets_overview(n: int = Query(40, ge=5, le=120)):
    """맨 위 '시장 지표' 띠. 출처 = 토스 시장 지표 일봉 → ETF 일봉(대신) → FRED 일별 값."""
    return markets.overview(n)


@router.get("/markets/candles")
def markets_candles(id: str, tf: Literal["d", "w", "m"] = "d", n: int = Query(250, ge=20, le=2000)):
    return _guard(markets.candles, id, tf, n)


@router.post("/markets/refresh", status_code=202)
def markets_refresh(probe: bool = False):
    """지금 새로 받기 (probe=true 면 토스 후보 심볼도 다시 물어봄). 뒤에서 돈다."""
    threading.Thread(target=lambda: markets.refresh_all(probe), name="finance-markets-now", daemon=True).start()
    return {"started": True}


# ---- ⑦ 포트폴리오 구성기 (v24, optimizer.py)

@router.get("/optimizer")
def optimizer_state():
    """성향·기본값·후보 일봉 상태·지난 계산·지난 백테스트·진행 중인 일."""
    return optimizer.state()


@router.post("/optimizer/data", status_code=202)
def optimizer_data(force: bool = False):
    """S&P 500 + SPY + 국채 ETF 일봉 받기 (뒤에서, 처음은 15~25분)."""
    _guard(optimizer.refresh_data_background, force)
    return {"started": True}


class OptParams(BaseModel):
    preset: Optional[Literal["안정", "중간", "공격"]] = None
    down: Optional[float] = Field(None, ge=0.3, le=2.0)
    excess: Optional[float] = Field(None, ge=-5, le=15)
    max_w: Optional[float] = Field(None, ge=0.02, le=0.5)
    sector_max: Optional[float] = Field(None, ge=0.1, le=1.0)
    min_bond: Optional[float] = Field(None, ge=0, le=0.8)
    trust: Optional[float] = Field(None, ge=0, le=1)
    erp: Optional[float] = Field(None, ge=0, le=10)
    vol_cap: Optional[float] = Field(None, ge=3, le=80)
    fund_max: Optional[float] = Field(None, ge=0.1, le=1.0)
    per_sector: Optional[int] = Field(None, ge=2, le=12)
    lookback: Optional[Literal["1y", "3y", "5y"]] = None
    include_index: Optional[bool] = None   # v24.1 지수 펀드(SPY) 후보 포함/제외
    mdd_check: Optional[bool] = None       # 최대 낙폭도 S&P 500 × down 이하로
    pick: Optional[Literal["safe", "max"]] = None  # 조건 맞는 것 중 덜 흔들리게 / 더 많이 벌게


@router.post("/optimizer/run")
def optimizer_run(p: OptParams):
    """계산 (몇 초). 결과는 fin_settings opt_last 에도 남음."""
    return _guard(optimizer.run_optimize, p.model_dump())


class BacktestIn(BaseModel):
    params: OptParams = Field(default_factory=OptParams)
    years: float = Field(2.0, ge=0.5, le=4.0)


@router.post("/optimizer/backtest", status_code=202)
def optimizer_backtest(b: BacktestIn):
    """워크포워드 백테스트 (뒤에서 1~3분). 결과는 GET /optimizer 의 backtest."""
    _guard(optimizer.backtest_background, b.params.model_dump(), b.years)
    return {"started": True}


# ---- ⑨ 리포트 대결 v47 (duel.py) — 보유 종목마다 매수 리포트와 매도 리포트를 쟁점별로 맞세움 (신문과 따로)
@router.get("/duel")
def duel_overview():
    """보유 종목마다 매수·매도·중립 리포트 수, 마지막 대결, 새 리포트가 들어와 다시 붙일 종목."""
    return _guard(duel.overview)


@router.post("/duel/run", status_code=202)
def duel_run_stale():
    """마지막 대결 뒤 새 리포트가 들어온 종목을 모두 붙인다 (뒤에서 차례로)."""
    _guard(duel.run_background, duel.stale())
    return {"state": duel.STATE}


# ---- v63 레포트 논리 찾기 (report_hunt.py) — 기사 본문 · 한경 컨센서스 PDF · 구독 Claude 웹 검색에서 레포트의 논리 문장을 출처와 함께 찾아 fin_views 에
@router.get("/duel/hunt")
def duel_hunt_status():
    """찾는 중인지 · 종목마다 지난번에 무엇을 찾았나(경로별 수·버린 까닭·못 읽은 곳)."""
    return report_hunt.status()


@router.post("/duel/hunt", status_code=202)
def duel_hunt_all():
    """보유 종목(ETF 제외) 모두 — 뒤에서 차례로 (종목마다 5~15분)."""
    _guard(report_hunt.run_background, None)
    return report_hunt.status()


@router.post("/duel/{symbol}/hunt", status_code=202)
def duel_hunt_one(symbol: str):
    _guard(report_hunt.run_background, [symbol.upper()])
    return report_hunt.status()


@router.get("/duel/{symbol}")
def duel_detail(symbol: str, id: Optional[int] = Query(None, ge=1)):
    return _guard(duel.detail, symbol, id)


@router.post("/duel/{symbol}/run", status_code=202)
def duel_run(symbol: str):
    """한 종목의 대결을 붙인다 (무료 LLM 다섯 번 — 3~6분)."""
    _guard(duel.run_background, [symbol.upper()])
    return {"state": duel.STATE}


class DuelIssuesIn(BaseModel):
    issues: list[str] = Field(default_factory=list, max_length=10)


@router.put("/duel/{symbol}/issues")
def duel_set_issues(symbol: str, body: DuelIssuesIn):
    """v49: 병철이 직접 적는 쟁점 (한 줄에 하나) — 다음 대결의 맨 앞 쟁점이 된다. 결정 기록이 아니라 설정."""
    return {"symbol": symbol.upper(), "issues": _guard(duel.set_my_issues, symbol, body.issues)}


# ---- ③ 기업 분석 · 포트폴리오 구성 (v57, build.py)

class PickIn(BaseModel):
    ticker: str = Field(min_length=1, max_length=60)            # v69 티커 또는 기업 이름
    note: Optional[str] = Field(default=None, max_length=400)
    order: bool = False                                          # v69 더하자마자 이 종목 4일 분석 주문
    start: Optional[str] = None


class DecideIn(BaseModel):
    decision: Literal["매수 결정", "보류", "뺌", "분석 중"]
    basis: str = Field(min_length=1, max_length=2000)
    horizon: Optional[int] = None
    weight: Optional[float] = None


class MyNoteIn(BaseModel):
    text: Optional[str] = Field(default=None, max_length=4000)


class StepIn(BaseModel):
    summary: str
    body: str
    data: Optional[dict] = None


class ExpectIn(BaseModel):
    basis: str = "eps_next_fy"
    months: Optional[int] = None
    index_annual: Optional[float] = 8
    div_yield: Optional[float] = None
    scenarios: list[dict] = []


class PremiseIn(BaseModel):
    ticker: Optional[str] = None
    kind: Literal["투자 근거", "상관"]
    text: str = Field(min_length=1, max_length=400)
    watch: Optional[str] = Field(default=None, max_length=400)
    metric: Optional[str] = None
    arg: Optional[str] = None
    op: Optional[Literal[">=", "<="]] = None
    threshold: Optional[float] = None


class PremiseStatusIn(BaseModel):
    status: Literal["유지", "약화", "깨짐", "?"]
    why: str = Field(min_length=1, max_length=1000)


@router.get("/build/meta")
def build_meta():
    return build.meta()


@router.get("/build/picks")
def build_picks():
    return {"picks": build.list_picks(), "portfolio_premises": build.list_premises(None)}


@router.post("/build/picks", status_code=201)
def build_add(r: PickIn):
    return _guard(build.add_pick, r.ticker, r.note, "byeong", r.order, r.start)


@router.get("/build/resolve")
def build_resolve(q: str = Query("", max_length=60)):
    """v69 티커·기업 이름 → 티커 (후보가 여럿이면 candidates)."""
    return build.resolve_name(q)


@router.get("/build/picks/{ticker}")
def build_get(ticker: str):
    return _guard(build.get_pick, ticker)


@router.delete("/build/picks/{ticker}", status_code=204)
def build_remove(ticker: str):
    _guard(build.remove_pick, ticker)
    return Response(status_code=204)


@router.post("/build/picks/{ticker}/decide")
def build_decide(ticker: str, r: DecideIn):
    """병철의 결정 (화면 버튼에서만). 기억 저장소에 who=byeong kind=결정."""
    return _guard(build.decide, ticker, r.decision, r.basis, r.horizon, r.weight)


@router.get("/build/picks/{ticker}/facts")
def build_facts(ticker: str):
    return _guard(build.facts, ticker)


@router.put("/build/picks/{ticker}/steps/{step}")
def build_step(ticker: str, step: str, r: StepIn):
    """병철이 화면에서 관점을 직접 쓸 때."""
    return _guard(build.save_step, ticker, step, r.summary, r.body, r.data, [], "byeong")


@router.put("/build/picks/{ticker}/steps/{step}/note")
def build_note(ticker: str, step: str, r: MyNoteIn):
    return _guard(build.save_my_note, ticker, step, r.text)


@router.post("/build/picks/{ticker}/draft", status_code=202)
def build_draft(ticker: str, force: bool = False):
    return _guard(build.draft_background, ticker, force)


@router.get("/build/picks/{ticker}/anchors")
def build_anchors(ticker: str, peers: bool = False):
    return _guard(build.anchors, ticker, peers)


@router.post("/build/picks/{ticker}/expect/preview")
def build_expect_preview(ticker: str, r: ExpectIn):
    return _guard(build.compute_expect, ticker, r.model_dump())


@router.put("/build/picks/{ticker}/expect")
def build_expect_save(ticker: str, r: ExpectIn):
    return _guard(build.save_expect, ticker, r.model_dump(), "byeong")


@router.get("/build/index-ref")
def build_index_ref(months: int = Query(12, ge=1, le=60)):
    return build.index_reference(months)


@router.get("/build/corr")
def build_corr(period: Literal["3m", "6m", "1y", "3y"] = "1y", adjust: Literal["raw", "excess", "beta"] = "raw", holdings: bool = False):
    return _guard(build.build_corr, period, adjust, holdings)


@router.post("/build/premises", status_code=201)
def build_premise_add(r: PremiseIn):
    return _guard(build.add_premise, r.ticker, r.kind, r.text, r.watch, r.metric, r.arg, r.op, r.threshold, "byeong")


@router.put("/build/premises/{pid}/status")
def build_premise_status(pid: int, r: PremiseStatusIn):
    return _guard(build.set_status, pid, r.status, r.why, "byeong")


@router.post("/build/premises/{pid}/check")
def build_premise_check(pid: int):
    return _guard(build.check_one, pid, "byeong")


@router.delete("/build/premises/{pid}", status_code=204)
def build_premise_remove(pid: int):
    build.remove_premise(pid)
    return Response(status_code=204)


@router.get("/build/signals")
def build_signals(drift: bool = True):
    build.check_background()
    return build.signals(drift)


# ---- v61 포트폴리오 3단계 비중 찾기 · 상관 전제 (rebalance.py)
@router.get("/build/optimize")
def build_optimize(window: Literal["1y", "mix", "3m"] = "1y", trust: float = Query(0.5, ge=0, le=1), cap: float = Query(0.35, ge=0.05, le=1),
                   index: bool = True, watch: bool = False):
    from app.modules.finance import rebalance
    return _guard(rebalance.optimize, window, trust, cap, index, watch)


@router.get("/build/corr-premise")
def build_corr_premise():
    from app.modules.finance import rebalance
    return _guard(rebalance.corr_status)


@router.post("/build/corr-premise")
def build_corr_premise_reset():
    """병철이 버튼으로: 지금 1년 상관을 모든 짝의 새 전제로."""
    from app.modules.finance import rebalance
    return _guard(rebalance.save_snapshot, "병철이 새 기준", "byeong", True)


# ---- v71 포트폴리오 최적화 엔진 (portfolio_optimizer.py): 권장 비중 지도 · 전제 상관 vs 일일 상관 · 하한/상한·배당·인덱스 펀드
class PoptRunIn(BaseModel):
    method: Literal["max_sharpe", "min_vol", "risk_parity", "max_div"] = "max_sharpe"
    min_weight: float = Field(3.0, ge=1, le=10)          # %
    max_weight: float = Field(25.0, ge=5, le=100)        # %
    div_target: Optional[float] = Field(default=None, ge=0, le=10)   # 목표 최소 배당수익률 %
    div_weight: float = Field(0.0, ge=0, le=3)
    index_min: Optional[float] = Field(default=None, ge=0, le=90)   # 인덱스 전체 최소 %
    include_index: bool = True
    trust: float = Field(0.5, ge=0, le=1)


class PoptPoolIn(BaseModel):
    symbols: Optional[list[str]] = None
    index_min: Optional[float] = Field(default=None, ge=0, le=90)   # %


class PoptPairIn(BaseModel):
    rho: Optional[float] = Field(default=None, ge=-1, le=1)
    memo: Optional[str] = Field(default=None, max_length=1000)
    clear: bool = False
    adjust: Optional[Literal["raw", "beta"]] = None    # v72 어느 전제를 고칠지 (없으면 화면에서 고른 방식)


class PoptTrackIn(BaseModel):
    """v72 상관 추적 종목·지수 보정 방식 (화면 버튼)."""
    symbols: Optional[list[str]] = None
    reset: bool = False                                 # True = 후보 전체(기본)로
    adjust: Optional[Literal["raw", "beta"]] = None
    refresh: bool = True                                # 바꾼 뒤 일일 상관을 바로 다시 기록


@router.get("/popt/meta")
def popt_meta():
    from app.modules.finance import portfolio_optimizer as PO
    return PO.meta()


@router.put("/popt/pool")
def popt_pool(r: PoptPoolIn):
    from app.modules.finance import portfolio_optimizer as PO
    return _guard(PO.set_index_pool, r.symbols, r.index_min / 100 if r.index_min is not None else None)


@router.post("/popt/run")
def popt_run(r: PoptRunIn):
    from app.modules.finance import portfolio_optimizer as PO
    return _guard(PO.optimize, r.method, r.min_weight / 100, r.max_weight / 100,
                  r.div_target / 100 if r.div_target else None, r.div_weight,
                  r.index_min / 100 if r.index_min is not None else None, r.include_index, r.trust)


@router.get("/popt/corr")
def popt_corr(view: Literal["baseline", "daily", "diff"] = "daily", window: Literal["60", "252"] = "60",
              adjust: Optional[Literal["raw", "beta"]] = None):
    from app.modules.finance import portfolio_optimizer as PO
    return _guard(PO.corr_view, view, window, adjust)


@router.get("/popt/corr/track")
def popt_corr_track():
    from app.modules.finance import portfolio_optimizer as PO
    return _guard(PO.track_info)


@router.put("/popt/corr/track")
def popt_corr_track_set(r: PoptTrackIn):
    """v72 추적 종목을 직접 고르고(더하기·빼기·빠른 고르기) 지수 보정 방식을 바꾼다. 종목을 바꾸면 일일 상관을 뒤에서 다시 기록."""
    from app.modules.finance import portfolio_optimizer as PO
    before = PO.corr_settings()["symbols"]
    out = _guard(PO.set_corr_settings, r.symbols, r.adjust, r.reset)
    out["refresh"] = None
    if r.refresh and (r.symbols is not None or r.reset) and PO.corr_settings()["symbols"] != before:
        try:
            PO.run_daily_background()
            out["refresh"] = "started"
        except Exception as e:   # noqa: BLE001 — 이미 도는 중이면 그 결과를 기다림
            out["refresh"] = str(e)
    return out


@router.post("/popt/corr/baseline")
def popt_corr_snapshot():
    """[전제 상관 스냅숏 저장] — 지금 1년 상관을 새 전제로 (손 보정·메모는 옮김)."""
    from app.modules.finance import portfolio_optimizer as PO
    return _guard(PO.snapshot_baseline, "병철이 스냅숏 저장", "byeong")


@router.put("/popt/corr/baseline/{a}/{b}")
def popt_corr_pair(a: str, b: str, r: PoptPairIn):
    from app.modules.finance import portfolio_optimizer as PO
    return _guard(PO.set_baseline_pair, a, b, r.rho, r.memo, r.clear, r.adjust or PO.corr_settings()["adjust"])


@router.get("/popt/corr/pair/{a}/{b}")
def popt_corr_series(a: str, b: str, window: Literal["60", "252"] = "60", days: int = Query(120, ge=10, le=800),
                     adjust: Literal["raw", "beta"] = "raw"):
    from app.modules.finance import portfolio_optimizer as PO
    return {"a": a.upper(), "b": b.upper(), "window": window, "adjust": adjust,
            "series": PO.pair_series(a.upper(), b.upper(), window, days, adjust)}


@router.post("/popt/corr/daily", status_code=202)
def popt_corr_daily():
    from app.modules.finance import portfolio_optimizer as PO
    _guard(PO.run_daily_background)
    return {"started": True}


@router.post("/build/check", status_code=202)
def build_check():
    return build.check_background(force=True)


# ---- v57.2 4일 분석 일정
class PlanIn(BaseModel):
    start: Optional[str] = None
    overwrite: bool = False


class BlockIn(BaseModel):
    state: Literal["대기", "진행", "끝", "건너뜀"]
    note: Optional[str] = Field(default=None, max_length=2000)


@router.get("/build/picks/{ticker}/plan")
def build_plan_get(ticker: str):
    return {"plan": build.get_plan(build._sym(ticker))}


@router.post("/build/picks/{ticker}/plan")
def build_plan_make(ticker: str, r: PlanIn):
    return _guard(build.make_plan, ticker, r.start, r.overwrite)


@router.put("/build/picks/{ticker}/plan/{day}/{block}")
def build_plan_block(ticker: str, day: int, block: int, r: BlockIn):
    return _guard(build.set_block, ticker, day, block, r.state, r.note, "byeong")


@router.get("/build/today")
def build_today_view():
    return build.today_work(start_next=False)


# ---- v57.4 4일 분석 주문 (병철이 누르면 그날·고른 날부터)
class OrderIn(BaseModel):
    start: Optional[str] = None


class OrderManyIn(BaseModel):
    tickers: Optional[list[str]] = None
    start: Optional[str] = None


@router.post("/build/picks/{ticker}/order")
def build_order(ticker: str, r: OrderIn):
    return _guard(build.order_plan, ticker, r.start)


@router.delete("/build/picks/{ticker}/plan")
def build_order_cancel(ticker: str):
    return _guard(build.cancel_plan, ticker)


@router.post("/build/order")
def build_order_many(r: OrderManyIn):
    return _guard(build.order_many, r.tickers, r.start)
