"""구루의 눈 — 심층 분석에 덧붙이는 '유명 투자자 기준' 평가 (v39, 병철 요청 2026-10-25
'내가 매수하려고 관심을 갖는 종목을 다른 구루들은 어떻게 평가하는지, 그들이 가치를 부여하는 방식·종목을 고르는 원칙을 찾아서
내 종목 심층분석에 덧붙이는 기능 — 우선 빌 애크먼의 방식으로, 지금까지 한 것과 앞으로 할 종목분석에').

한 구루(GURUS) = 그 사람이 공개적으로 밝힌 원칙(principles) · 값을 매기는 방식(valuation) · 파는 이유(sells) · 피하는 것(avoids) · 출처.
한 평가(fin_guru_reviews) = 회사 × 구루 × 심층 분석 판(n) 하나:
  · actual   — 그 구루가 이 회사에 실제로 한 일(보유·매수·매도·발언, 날짜와 출처). 없으면 '보유·발언 없음'이라고 밝힘
  · checklist — 원칙마다 ○ 맞음 / △ 일부 / ✕ 어긋남 / ? 판단할 자료 부족 + 이유(그 구루의 말과 이 회사 숫자를 이어서)
  · scenarios — 그 구루식 값 매기기: 기준 이익(주당) × 성장률 × 몇 년 뒤 PER → 연 기대 수익률 (계산은 여기서, 가정은 Claude 가 이유와 함께)
  · body      — 개념 → 원칙별 대조 → 값 매기기 → 그 구루라면 무엇을 더 확인할까 → 큰 그림 (마크다운)
숫자(scorecard)는 여기서 계산한다(dossier.financials · valuation_one). 글은 Claude 가 쓴다.
사라·팔라 판단은 쓰지 않는다 — '이 기준에 얼마나 맞는가'와 '그 사람이 실제로 한 일'만. 판단은 병철이 한다.
구루를 더하려면 GURUS 에 한 항목을 넣으면 된다(키 · 이름 · 원칙 · 값 매기기 · 출처) — 화면·도구·계획이 그대로 따라온다.
"""
from __future__ import annotations

import json
import statistics
from datetime import date
from typing import Optional

from app.core.db import get_conn
from app.modules.finance import dossier, store
from app.modules.finance.collect import FinanceError

GRADES = ("○", "△", "✕", "?")

GURUS: dict[str, dict] = {
    "ackman": {
        "key": "ackman",
        "name": "빌 애크먼",
        "fund": "퍼싱 스퀘어 (Pershing Square Capital Management)",
        "style": "집중 투자 + 행동주의 — 좋은 회사 8~12곳을 크게, 오래 들고, 필요하면 경영진·이사회와 직접 이야기해 고친다",
        "about": ("애크먼은 '훌륭한 회사를 싸게 사서 오래 들고 간다'는 가치 투자자이면서, 회사가 제 실력을 못 내면 지분을 들고 "
                  "경영진에게 바꾸라고 요구하는 행동주의(activism) 투자자다. 포트폴리오는 미국 대형주 10여 곳뿐이라 하나하나를 깊게 본다. "
                  "그가 고르는 회사는 '단순하고 예측 가능하며 잉여현금흐름을 만들어 내는' 사업, 진입 장벽이 높은 업종, "
                  "통제할 수 없는 바깥 변수(원자재 값·금리·규제)에 덜 흔들리는 회사다. 값은 '앞으로 몇 년 뒤 주당 이익(또는 잉여현금흐름)이 "
                  "얼마가 되고 그때 몇 배를 받을까'로 매기고, 그 결과 연 기대 수익률이 높을 때(2025 연차 보고서: 좋은 성장 회사가 "
                  "'연 20~30%+ 장기 수익'을 낼 값에 살 수 있다) 산다. 주가가 올라 그 기준을 못 넘으면 판다(2026-02 힐튼)."),
        "principles": [
            {"key": "simple", "title": "단순하고 예측 가능한 사업",
             "what": "무엇으로 돈을 버는지 한 문장으로 말할 수 있고, 5~10년 뒤 매출·이익을 대략 그릴 수 있는가. "
                     "애크먼은 2022-04 넷플릭스를 '앞날을 충분히 확신 있게 예측할 수 없게 됐다'며 석 달 만에 손해 보고 팔았다.",
             "check": "매출 성장의 꾸준함(최근 분기 YoY 가 음수였던 횟수), 영업이익률의 흔들림(표준편차), 사업부 수와 복잡도, 일회성 항목"},
            {"key": "fcf", "title": "잉여현금흐름을 만들어 내는 회사",
             "what": "이익이 장부상 숫자가 아니라 실제 현금(영업현금흐름 − 설비투자)으로 들어오는가. 주식보상(직원에게 주식으로 준 급여)을 "
                     "빼고도 남는가. 2026 넷플릭스 재매수 때 '잉여현금흐름이 이익의 약 90%'를 강조했다.",
             "check": "TTM 잉여현금흐름·FCF 마진, FCF ÷ 순이익, 주식보상을 뺀 FCF, 설비투자 ÷ 매출의 변화"},
            {"key": "moat", "title": "지배적 지위와 높은 진입 장벽",
             "what": "업계 1~2위이고 새로 들어오는 회사가 따라 하기 어려운 이유(규모·네트워크·브랜드·전환 비용)가 있는가. "
                     "아마존 웹서비스를 '800파운드 고릴라'(시장 점유율 40%+)라 부른 것이 이 기준이다.",
             "check": "점유율, 가격 결정력(값을 올려도 고객이 남나), 총이익률 수준과 추세 — 심층 분석의 해자·업종 칸"},
            {"key": "roic", "title": "높은 자본 수익률 · 큰 재투자가 필요 없는 사업",
             "what": "벌어들인 돈을 다시 넣지 않아도 커지거나, 넣으면 높은 수익을 내는가. 2012 강연에서 '재투자 자본이 적게 드는 회사'를 꼽았다. "
                     "우버를 '자본이 가벼운(capital-light) 장터'라서 좋아한다.",
             "check": "투하자본이익률(근사: 세후 영업이익 ÷ (자기자본 + 부채 − 현금)), 설비투자 ÷ 매출"},
            {"key": "extrinsic", "title": "통제할 수 없는 바깥 위험에 덜 노출",
             "what": "원자재 값·금리·환율·정부 규제·경기 순환처럼 회사가 어쩔 수 없는 변수에 이익이 크게 좌우되지 않는가.",
             "check": "경기·원자재 민감도, 규제·소송, 한두 고객·공급사 의존(심층 분석의 업종·관계·리스크 칸)"},
            {"key": "balance", "title": "튼튼한 재무 상태 — 바깥 돈 없이 버틴다",
             "what": "빚이 적어 불황이 와도 새로 돈을 빌리거나 주식을 찍지 않고 버틸 수 있는가.",
             "check": "순현금(+)·순부채(−), 순부채 ÷ EBITDA, 주식 수 증감(희석)"},
            {"key": "management", "title": "뛰어난 경영진과 좋은 지배구조",
             "what": "경영진이 주주 돈을 잘 쓰는가(자사주·배당·인수·투자), 약속을 지켜 왔는가. 2012 강연: 지배주주가 있는 회사는 피한다 "
                     "(소수 주주가 목소리를 낼 수 없어서) — 다만 2023~2026 알파벳·메타처럼 창업자 지배 회사도 값이 맞으면 샀다.",
             "check": "자본 배분 기록, 보상 연동, 의결권 구조(차등의결권), 가이던스 적중"},
            {"key": "valuation", "title": "매력적인 가격 — 높은 기대 수익률",
             "what": "자기가 추정한 몇 년 뒤 주당 이익(또는 FCF)에 합리적인 배수를 곱했을 때 연 기대 수익률이 높은가. 산 값의 예: "
                     "아마존 2025-04 약 25배(따라온 뒤 가장 낮은 배수), 메타 2025 약 20배, 마이크로소프트 2026-02 급락 뒤. "
                     "같은 이유로 오른 뒤에는 팔았다: 알파벳 2026(안전 마진이 줄어 마이크로소프트로 갈아탐), 힐튼 2026(23배→32배).",
             "check": "아래 값 매기기 시나리오(기준 이익 × 성장 × 출구 PER → 연 수익률), 선행 PER, FCF 수익률, 과거 PER 범위"},
            {"key": "catalyst", "title": "값이 싼 이유가 고칠 수 있는 것인가 (촉매)",
             "what": "행동주의자로서 애크먼은 '왜 싸게 거래되나'를 묻고, 그 이유가 일시적이거나 경영 개선·분사·자사주로 풀 수 있는지 본다 "
                     "(치폴레·캐나디언 퍼시픽·하워드 휴스). 시장의 일시적 공포(2025-04 관세 충격 때 아마존)도 촉매다.",
             "check": "주가가 눌린 이유(일시적 공포 vs 구조적 문제), 경영진이 바꿀 수 있는 것, 예정된 이벤트"},
        ],
        "valuation": {
            "how": ("퍼싱 2026 2분기 주주 서한(2026-08-12)이 밝힌 방식: 주식을 '사업의 일부 소유'로 보고, 5~10년의 '경제적 EPS'(회계상 일회성을 걷어 낸 주당 이익)를 "
                    "추정한 뒤 성장과 위험에 맞는 마지막 배수(terminal multiple)를 곱한다. 보유 회사는 3~5년 동안 EPS 를 연 15% 이상(절반은 20% 이상) 키울 것으로 본다. "
                    "짧게는 배수 변화가 이익 성장을 압도하지만, 길게 보면 수익률은 EPS 성장률에 가까워진다. 안전 마진이 핵심 — 성장 추정이 틀려도 괜찮은 수익이 나도록 "
                    "내재가치보다 싸게 산다. 단계로 쓰면: "
                    "① 3~5년 뒤 주당 이익(EPS) 또는 주당 잉여현금흐름을 스스로 추정한다(회사 가이던스·성장 동력·마진 개선·자사주로 줄어드는 주식 수). "
                    "② 그때 받을 만한 PER 을 정한다(좋은 회사라도 지나치게 높은 배수를 가정하지 않음 — 보유 회사들의 산 값은 대체로 16~26배). "
                    "③ 지금 주가에서 그 미래 주가까지 가는 연 수익률을 계산해, 높은 기준(퍼싱 2025 보고서 '연 20~30%+'를 기대할 수 있는 값)과 견준다. "
                    "④ 결과가 기준 아래면 아무리 좋은 회사여도 기다리거나 판다."),
            "years": 4,
            "exit_pe_ref": 20,
            "hurdles": [15, 20],
        },
        "sells": [
            "앞날을 예측할 자신이 없어졌을 때 — 넷플릭스 2022-04(광고 요금제 도입·가입자 감소 뒤, 손해 보고 매도)",
            "주가가 올라 기대 수익률이 기준 아래로 떨어졌을 때 — 힐튼 2026-02(PER 23배→32배), 알파벳 2026 1~2분기(안전 마진 축소)",
            "더 좋은 기회에 돈을 옮길 때 — 알파벳을 팔아 마이크로소프트(2026-05 X 글: '회사에 대한 반대 베팅이 아니다'), "
            "아마존 일부를 팔아 비자·마스터카드·S&P 글로벌·넷플릭스(2026 2분기)",
        ],
        "avoids": [
            "원자재·금리에 이익이 좌우되는 회사, 큰 설비투자가 계속 필요한 회사",
            "빚이 많아 바깥 자금이 끊기면 위험한 회사",
            "사업을 한 문장으로 설명하기 어렵거나 이익을 예측하기 힘든 회사(초기 성장 기업, 적자 기업)",
        ],
        "sources": [
            {"title": "Pershing Square Holdco, L.P. Form DRS/A — 'Our Core Investment Strategy'", "url": "https://www.sec.gov/Archives/edgar/data/2026053/000114036126005549/filename1.htm", "date": "2026"},
            {"title": "Pershing Square Holdings Ltd. 2025 Annual Report", "url": "https://assets.pershingsquareholdings.com/wp-content/uploads/2026/02/18175039/Pershing-Square-Holdings-Ltd.-2025-Annual-Report.pdf", "date": "2026-02"},
            {"title": "Bill Ackman — Everything You Need to Know About Finance and Investing in Under an Hour (Big Think, 요약)", "url": "https://marketfolly.com/2012/12/bill-ackman-on-everything-you-need-to.html", "date": "2012-12"},
            {"title": "Pershing Square Inc. 2Q26 Letter to Shareholders (넷플릭스·마이크로소프트·아마존·비자·마스터카드·S&P 글로벌, 값 매기는 방식)", "url": "https://pershingsquareinc.com/wp-content/uploads/2026/08/PS-Inc.-2Q26-Letter-to-Shareholders.pdf", "date": "2026-08-12"},
            {"title": "Hedge Fund Alpha — Pershing Square buys Amazon at lowest multiple (2025-05-22 투자자 통화)", "url": "https://hedgefundalpha.com/news/pershing-square-buys-amazon-lowest-multiple/", "date": "2025-05-23"},
            {"title": "Hedge Fund Alpha — Bill Ackman Portfolio: Pershing Square Top Holdings (13F Q2 2026)", "url": "https://hedgefundalpha.com/strategies/bill-ackman-portfolio/", "date": "2026-08"},
        ],
    },
}

RULES = [
    "사라·팔라·목표 비중은 쓰지 않는다. '이 구루의 기준에 얼마나 맞는가'와 '그 사람이 실제로 한 일'만 쓰고, 판단은 병철이 한다.",
    "구루의 말·행동(보유·매매·발언)은 날짜와 출처(13F, 주주 서한, 투자자 통화, 인터뷰, X 글)를 단다. 추측으로 '애크먼은 이렇게 생각할 것'을 만들지 않는다 — "
    "원칙을 이 회사 숫자에 대 보는 것은 Claude 의 대조라고 밝힌다.",
    "13F(분기마다 공개하는 미국 주식 보유 목록)는 분기 말 기준이고 45일 늦게 나온다 — 기준 분기를 밝힌다. 보유·발언이 없으면 '보유·발언 없음(찾아본 곳)'을 적는다.",
    "숫자는 guru_facts.scorecard·심층 분석 값을 쓰고, 그 밖의 숫자는 출처를 단다. 시나리오의 가정(성장률·출구 PER)은 이유를 함께 — 계산은 프로그램이 한다.",
    "쉬운 말로. 낯선 개념(13F·행동주의·FCF·투하자본이익률 등)은 처음 나올 때 풀어 쓴다. 순서: 개념 → 원칙별 대조 → 값 매기기 → 더 확인할 것 → 큰 그림.",
    "미루지 않는다: '다음에 확인' 같은 빈칸 대신 지금 찾아 채우고, 정말 자료가 없으면 ? 와 이유(무엇을 찾아봤나)를 적는다.",
]

SCHEMA = """
CREATE TABLE IF NOT EXISTS fin_guru_reviews (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    ticker      TEXT NOT NULL REFERENCES fin_dossiers(ticker) ON DELETE CASCADE,
    guru        TEXT NOT NULL,
    dossier_n   INTEGER NOT NULL,             -- 이 평가의 바탕이 된 심층 분석 판
    headline    TEXT NOT NULL,                -- 한 줄 (판단 아님: '9개 중 ○5 △3 ✕1 — 가격이 걸림')
    actual      TEXT NOT NULL,                -- 그 구루가 실제로 한 일 (마크다운)
    holding     TEXT,                         -- 보유 · 판 적 있음 · 없음
    checklist   TEXT NOT NULL,                -- JSON [{key, grade, why}]
    scenarios   TEXT,                         -- JSON [{name, basis, base, growth, years, exit_pe, why, price_then, annual_return}]
    body        TEXT NOT NULL,
    sources     TEXT,                         -- JSON
    scorecard   TEXT,                         -- JSON 쓸 때의 숫자 스냅숏
    created_by  TEXT NOT NULL DEFAULT 'claude',
    created_at  TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    updated_at  TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    UNIQUE (ticker, guru, dossier_n)
);
CREATE INDEX IF NOT EXISTS fin_guru_reviews_t ON fin_guru_reviews(ticker, guru, dossier_n);
"""
HOLDING = ("보유 중", "판 적 있음", "보유·발언 없음", "발언만 있음")
BANNED = ("사세요", "매수하세요", "매도하세요", "팔아라", "추천합니다", "목표 비중")
# 미루는 말 (심층 분석과 같은 원칙). '찾지 못'은 뺀다 — '13F 에서 보유를 찾지 못함'은 미루기가 아니라 사실이라서
DEFER = ("다음 판", "다음에 채", "채울 것", "채울 거리", "추후 보완", "나중에 채", "다음에 확인", "나중에 확인")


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


def _j(v, d):
    try:
        return json.loads(v) if v else d
    except (TypeError, ValueError):
        return d


def _guru(key: str) -> dict:
    g = GURUS.get((key or "").strip().lower())
    if not g:
        raise FinanceError(f"구루는 {', '.join(GURUS)} 중 하나")
    return g


def lens(key: str) -> dict:
    g = _guru(key)
    return {k: g[k] for k in ("key", "name", "fund", "style", "about", "principles", "valuation", "sells", "avoids", "sources")}


def list_gurus() -> list[dict]:
    return [{"key": g["key"], "name": g["name"], "fund": g["fund"], "style": g["style"]} for g in GURUS.values()]


# ---------------------------------------------------------------- 숫자: 구루 기준에 대 볼 값

def _r(v, nd=1):
    return None if v is None else round(v, nd)


def scorecard(ticker: str) -> dict:
    """원칙에 대 볼 숫자 한 묶음 (모두 SEC 원본·토스 주가·컨센서스로 계산 — 근사인 것은 이름에 밝힘)."""
    t = store.norm_ticker(ticker)
    fin = dossier.financials(t, n=12)
    Q = fin["quarters"]
    ttm = fin.get("ttm") or {}
    try:
        val = dossier.valuation_one(t, with_history=True)
    except Exception as e:   # noqa: BLE001 — 주가가 안 되면 숫자 일부만
        val = {"note": str(e)}
    yoy = [q["yoy"] for q in Q if q.get("yoy") is not None]
    opm = [q["op_margin"] for q in Q if q.get("op_margin") is not None]
    fcfq = [q.get("fcf") for q in Q if q.get("fcf") is not None]
    rev, fcf, sbc, ni = ttm.get("revenue"), ttm.get("fcf"), ttm.get("sbc"), ttm.get("net_income")
    op, da = ttm.get("op_income"), ttm.get("da")
    cash = (ttm.get("cash") or 0) + (ttm.get("st_invest") or 0)
    debt, eq = ttm.get("debt"), ttm.get("equity")
    invested = (eq or 0) + (debt or 0) - cash if eq is not None else None
    ebitda = (op + da) if op is not None and da is not None else None
    shares = val.get("shares")
    sh_old = next((q.get("shares_out") for q in Q[:2] if q.get("shares_out")), None)
    sh_new = next((q.get("shares_out") for q in reversed(Q) if q.get("shares_out")), None)
    fwd = (val.get("fwd_eps") or {}).get("next_fy") or {}
    nxt = _q("SELECT period_end FROM fin_estimates WHERE ticker = ? AND horizon = '연간' AND stage LIKE '%다음%' AND eps_avg IS NOT NULL "
             "ORDER BY period_end DESC LIMIT 1", (t,))
    lead = None
    if nxt and nxt[0]["period_end"]:
        try:
            lead = round(max(0.0, (date.fromisoformat(str(nxt[0]["period_end"])[:10]) - date.today()).days / 365.25), 2)
        except ValueError:
            lead = None
    out = {
        "ticker": t, "ttm_label": ttm.get("label"), "quarters_seen": len(Q),
        "predictability": {
            "yoy_list": yoy[-8:], "negative_growth_quarters": sum(1 for y in yoy if y < 0), "of_quarters": len(yoy),
            "op_margin_now": opm[-1] if opm else None,
            "op_margin_stdev": _r(statistics.pstdev(opm), 1) if len(opm) >= 4 else None,
            "op_margin_range": [min(opm), max(opm)] if opm else None,
            "note": "영업이익률 표준편차 = 분기마다 이익률이 평균에서 얼마나 흔들렸나(%p). 작을수록 예측하기 쉬움",
        },
        "cash": {
            "fcf_ttm": fcf, "fcf_margin": ttm.get("fcf_margin"),
            "fcf_to_net_income": _r(fcf / ni, 2) if fcf is not None and ni and ni > 0 else None,
            "sbc_ttm": sbc, "fcf_after_sbc": (fcf - sbc) if fcf is not None and sbc is not None else None,
            "fcf_after_sbc_margin": _r((fcf - sbc) / rev * 100) if fcf is not None and sbc is not None and rev else None,
            "negative_fcf_quarters": sum(1 for x in fcfq if x < 0), "of_quarters": len(fcfq),
            "capex_pct": ttm.get("capex_pct"),
        },
        "returns": {
            "roic_approx": _r(op * 0.79 / invested * 100) if op is not None and invested and invested > 0 else None,
            "roic_note": "투하자본이익률(근사) = 최근 1년 영업이익 × (1 − 21% 법인세) ÷ (자기자본 + 부채 − 현금·단기투자). 순현금이 커 분모가 작으면 크게 나옴",
            "gross_margin": ttm.get("gross_margin"), "op_margin": ttm.get("op_margin"),
        },
        "balance": {
            "net_cash": ttm.get("net_cash"), "debt": debt, "cash_and_st": cash, "ebitda_ttm": ebitda,
            "net_debt_to_ebitda": _r(-ttm["net_cash"] / ebitda, 2) if ttm.get("net_cash") is not None and ebitda and ebitda > 0 and ttm["net_cash"] < 0 else None,
            # 주식 분할(예: NFLX 2025-11 10:1)이 끼면 표지 주식 수가 몇 배로 뛴다 — 0.6~1.6배 밖이면 비교하지 않음
            "shares_change_pct": _r((sh_new / sh_old - 1) * 100) if sh_old and sh_new and 0.6 <= sh_new / sh_old <= 1.6 else None,
            "shares_change_note": ("주식 분할이 끼어 표지 주식 수를 그대로 비교할 수 없음 — 자사주 효과는 심층 분석의 경영진 칸·자사주 금액으로"
                                   if sh_old and sh_new and not 0.6 <= sh_new / sh_old <= 1.6 else None),
            "shares_change_span": f"{Q[0]['label']} → {Q[-1]['label']}" if Q else None,
        },
        "valuation": {
            "price": val.get("price"), "price_date": val.get("price_date"), "market_cap": val.get("market_cap"),
            "pe": val.get("pe"), "fwd_pe": val.get("fwd_pe"), "fcf_yield": val.get("fcf_yield"), "ev_ebitda": val.get("ev_ebitda"),
            "pe_range": val.get("pe_range"),
            "eps_ttm": _r(ni / shares, 2) if ni is not None and shares else None,
            "eps_next_fy": fwd.get("eps"), "eps_next_fy_label": fwd.get("fy"),
            "eps_next_fy_end": nxt[0]["period_end"] if nxt else None, "eps_next_fy_lead_years": lead,
            "fcf_per_share": _r(fcf / shares, 2) if fcf is not None and shares else None,
            "fcf_after_sbc_per_share": _r((fcf - sbc) / shares, 2) if fcf is not None and sbc is not None and shares else None,
            "note": val.get("note"),
        },
    }
    return out


def _price_then(base: float, growth: float, years: int, exit_pe: float) -> float:
    return base * (1 + growth / 100) ** years * exit_pe


def run_scenarios(sc: dict, scenarios: list[dict]) -> list[dict]:
    """시나리오: 기준 값(basis = eps_next_fy · eps_ttm · fcf_per_share · fcf_after_sbc_per_share 또는 숫자 base) × (1+성장)^년 × 출구 배수
    → 그때 주가와 지금 주가에서의 연 수익률(배당 빼고). 지금 주가는 scorecard 의 종가."""
    v = sc["valuation"]
    price = v.get("price")
    out = []
    for s in scenarios or []:
        basis = (s.get("basis") or "eps_next_fy").strip()
        base = s.get("base")
        if base is None:
            base = v.get(basis)
        if base is None or base <= 0:
            raise FinanceError(f"시나리오 '{s.get('name')}': 기준 값({basis})이 없거나 0 이하 — 적자 회사면 basis 를 다른 것으로 하거나 base 에 "
                               "스스로 추정한 몇 년 뒤가 아닌 '지금 기준' 주당 값을 넣고 이유를 적으세요")
        g, n, m = float(s.get("growth", 0)), int(s.get("years") or 4), float(s.get("exit_pe") or 0)
        if not (-50 <= g <= 100) or not (1 <= n <= 10) or not (3 <= m <= 150):
            raise FinanceError("성장률 −50~100%, 기간 1~10년, 출구 배수 3~150 안에서")
        why = (s.get("why") or "").strip()
        if len(why) < 20:
            raise FinanceError(f"시나리오 '{s.get('name')}': 가정의 이유(why)를 20자 이상")
        # 기준 값이 미래 회계연도(다음 FY 컨센서스)면 그 회계연도 끝까지의 시간(lead)도 수익률 기간에 넣는다
        lead = s.get("lead_years")
        if lead is None:
            lead = (v.get("eps_next_fy_lead_years") or 1.0) if basis == "eps_next_fy" and s.get("base") is None else 0.0
        lead = max(0.0, min(float(lead), 3.0))
        pt = _price_then(base, g, n, m)
        out.append({"name": (s.get("name") or "").strip() or "시나리오", "basis": basis, "base": round(base, 2), "growth": g, "years": n,
                    "lead_years": round(lead, 2), "total_years": round(n + lead, 2),
                    "exit_pe": m, "why": why, "price_now": price, "price_then": round(pt, 2),
                    "annual_return": round(((pt / price) ** (1 / (n + lead)) - 1) * 100, 1) if price else None})
    return out


def hurdle_growth(sc: dict, guru: str) -> list[dict]:
    """'이 구루의 기준 수익률을 내려면 이익이 해마다 몇 % 커야 하나' — 출구 배수는 구루의 참고값(애크먼 20배) 고정."""
    g = _guru(guru)["valuation"]
    v = sc["valuation"]
    price, out = v.get("price"), []
    for basis in ("eps_next_fy", "fcf_per_share"):
        base = v.get(basis)
        if not price or not base or base <= 0:
            continue
        lead = (v.get("eps_next_fy_lead_years") or 1.0) if basis == "eps_next_fy" else 0.0
        for h in g["hurdles"]:
            need = (price * (1 + h / 100) ** (g["years"] + lead) / (base * g["exit_pe_ref"])) ** (1 / g["years"]) - 1
            out.append({"basis": basis, "hurdle": h, "years": g["years"], "lead_years": round(lead, 2), "exit_pe": g["exit_pe_ref"],
                        "growth_needed": round(need * 100, 1),
                        "reads": f"지금 주가에서 {round(g['years'] + lead, 1)}년 동안 연 {h}% 를 내려면, 기준 값이 {g['years']}년 동안 해마다 이만큼 커지고 그때 {g['exit_pe_ref']}배를 받아야 함"})
    return out


# ---------------------------------------------------------------- 계획 · 쓰기 · 읽기

def _latest_done(t: str) -> Optional[dict]:
    r = _q("SELECT n, as_of_period, finished_at FROM fin_dossier_versions WHERE ticker = ? AND state = '완성' ORDER BY n DESC LIMIT 1", (t,))
    return r[0] if r else None


def plan(guru: Optional[str] = None) -> dict:
    """써야 할 평가: 심층 분석 회사마다 가장 최근 완성 판에 그 구루의 평가가 없으면 due (새 판이 나오면 다시)."""
    keys = [_guru(guru)["key"]] if guru else list(GURUS)
    due, done = [], []
    names = store.company_names()
    for d in _q("SELECT ticker, status FROM fin_dossiers ORDER BY updated_at DESC"):
        t = d["ticker"]
        last = _latest_done(t)
        if not last:
            continue
        for k in keys:
            have = _q("SELECT dossier_n, headline, updated_at FROM fin_guru_reviews WHERE ticker = ? AND guru = ? ORDER BY dossier_n DESC LIMIT 1", (t, k))
            item = {"ticker": t, "name": names.get(t, t), "guru": k, "dossier_n": last["n"], "as_of": last["as_of_period"]}
            if not have:
                due.append({**item, "why": "아직 평가 없음"})
            elif have[0]["dossier_n"] < last["n"] and _q(   # v41: 유튜브 칸만 바꾼 '영상' 판은 구루 평가를 다시 쓸 일이 아님
                    "SELECT 1 FROM fin_dossier_versions WHERE ticker = ? AND state = '완성' AND n > ? AND trigger != '영상' LIMIT 1",
                    (t, have[0]["dossier_n"])):
                due.append({**item, "why": f"심층 분석 {last['n']}판이 새로 나옴 (지난 평가는 {have[0]['dossier_n']}판 기준)"})
            else:
                done.append({**item, "headline": have[0]["headline"], "at": have[0]["updated_at"]})
    return {"due": due, "done": done, "gurus": list_gurus(), "rules": RULES,
            "how": "회사마다 guru_facts(ticker, guru) → 13F·주주 서한·통화·인터뷰로 그 구루가 이 회사에 한 일 찾기 → save_guru_review"}


def facts(ticker: str, guru: str = "ackman") -> dict:
    t = store.norm_ticker(ticker)
    g = lens(guru)
    d = dossier.get_dossier(t)
    v = next((x for x in reversed(d["versions"]) if x["state"] == "완성"), None)
    if not v:
        raise FinanceError(f"{t}: 완성된 심층 분석 판이 없습니다 — 심층 분석을 먼저 끝내세요.")
    full = dossier.get_dossier(t, v["n"])["version"]
    sc = scorecard(t)
    prev = get_review(t, g["key"])
    keep = ("business", "moat", "industry", "management", "risks", "valuation")
    return {
        "ticker": t, "name": d["name"], "guru": g, "dossier": {
            "n": v["n"], "as_of_period": v["as_of_period"], "summary": v["summary"],
            "sections": {k: full["sections"][k]["body"] for k in keep if k in full["sections"]},
            "note": "심층 분석의 칸 중 구루 기준에 바로 쓰이는 것만 (전문은 get_dossier)"},
        "scorecard": sc, "hurdle_growth": hurdle_growth(sc, g["key"]),
        "previous": prev, "rules": RULES,
        "checklist_keys": [p["key"] for p in g["principles"]], "grades": {"○": "맞음", "△": "일부만", "✕": "어긋남", "?": "판단할 자료 부족"},
        "holding_values": HOLDING,
    }


def save_review(ticker: str, guru: str, headline: str, actual: str, holding: str, checklist: list[dict], body: str,
                scenarios: Optional[list[dict]] = None, sources=None, created_by: str = "claude") -> dict:
    t = store.norm_ticker(ticker)
    g = _guru(guru)
    last = _latest_done(t)
    if not last:
        raise FinanceError(f"{t}: 완성된 심층 분석 판이 없습니다.")
    headline, actual, body = (headline or "").strip(), (actual or "").strip(), (body or "").strip()
    if len(headline) < 10 or len(actual) < 60 or len(body) < 600:
        raise FinanceError("한 줄(10자+) · 실제로 한 일(60자+) · 본문(600자+)을 모두 채우세요")
    if holding not in HOLDING:
        raise FinanceError(f"holding 은 {' · '.join(HOLDING)} 중 하나")
    hit = [w for w in BANNED + DEFER if w in body + headline + actual]
    if hit:
        raise FinanceError(f"쓰지 않는 말이 있습니다({', '.join(hit)}) — 사라·팔라 판단과 미루는 말은 빼세요.")
    want = [p["key"] for p in g["principles"]]
    got = {}
    for c in checklist or []:
        k, gr, why = c.get("key"), c.get("grade"), (c.get("why") or "").strip()
        if k not in want:
            raise FinanceError(f"checklist key 는 {want}")
        if gr not in GRADES:
            raise FinanceError(f"grade 는 {' '.join(GRADES)}")
        if len(why) < 30:
            raise FinanceError(f"'{k}' 이유를 30자 이상 (그 구루의 기준 + 이 회사 숫자)")
        got[k] = {"key": k, "grade": gr, "why": why}
    miss = [k for k in want if k not in got]
    if miss:
        raise FinanceError(f"빠진 원칙: {miss}")
    sc = scorecard(t)
    scen = run_scenarios(sc, scenarios or [])
    if g["key"] == "ackman" and len(scen) < 2:
        raise FinanceError("애크먼식 값 매기기 시나리오를 2개 이상(예: 보수적·기본·낙관) 넣으세요")
    src = []
    for s in sources or []:
        if isinstance(s, dict) and (s.get("title") or s.get("url")):
            src.append({"title": (s.get("title") or s.get("url")).strip(), "url": s.get("url"), "date": s.get("date")})
    c = _conn()
    try:
        with c:
            c.execute("INSERT INTO fin_guru_reviews (ticker, guru, dossier_n, headline, actual, holding, checklist, scenarios, body, sources, scorecard, created_by) "
                      "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(ticker, guru, dossier_n) DO UPDATE SET headline = excluded.headline, "
                      "actual = excluded.actual, holding = excluded.holding, checklist = excluded.checklist, scenarios = excluded.scenarios, "
                      "body = excluded.body, sources = excluded.sources, scorecard = excluded.scorecard, updated_at = datetime('now', 'localtime')",
                      (t, g["key"], last["n"], headline, actual, holding, json.dumps([got[k] for k in want], ensure_ascii=False),
                       json.dumps(scen, ensure_ascii=False), body, json.dumps(src[:30], ensure_ascii=False),
                       json.dumps(sc, ensure_ascii=False, default=str), created_by))
    finally:
        c.close()
    tally = {gr: sum(1 for x in got.values() if x["grade"] == gr) for gr in GRADES}
    return {"ticker": t, "guru": g["key"], "dossier_n": last["n"], "tally": tally, "scenarios": scen}


def _row(r: dict) -> dict:
    r = dict(r)
    for k, dflt in (("checklist", []), ("scenarios", []), ("sources", []), ("scorecard", {})):
        r[k] = _j(r.get(k), dflt)
    r["tally"] = {gr: sum(1 for x in r["checklist"] if x["grade"] == gr) for gr in GRADES}
    return r


def get_review(ticker: str, guru: str, dossier_n: Optional[int] = None, with_scorecard: bool = False) -> Optional[dict]:
    t = store.norm_ticker(ticker)
    sql = "SELECT * FROM fin_guru_reviews WHERE ticker = ? AND guru = ?" + (" AND dossier_n <= ?" if dossier_n else "") + " ORDER BY dossier_n DESC LIMIT 1"
    r = _q(sql, (t, _guru(guru)["key"], dossier_n) if dossier_n else (t, _guru(guru)["key"]))
    if not r:
        return None
    x = _row(r[0])
    if not with_scorecard:
        x.pop("scorecard", None)
    return x


def for_dossier(ticker: str, dossier_n: Optional[int] = None) -> dict:
    """화면: 이 회사(이 판까지)의 구루 평가들 + 구루 렌즈(원칙 제목·설명)."""
    out = []
    for k, g in GURUS.items():
        r = get_review(ticker, k, dossier_n, with_scorecard=True)
        titles = {p["key"]: p for p in g["principles"]}
        if r:
            for c in r["checklist"]:
                c["title"] = titles.get(c["key"], {}).get("title", c["key"])
                c["what"] = titles.get(c["key"], {}).get("what")
        out.append({"guru": {kk: g[kk] for kk in ("key", "name", "fund", "style", "about", "sells", "avoids", "sources")} | {"valuation_how": g["valuation"]["how"]},
                    "review": r})
    return {"items": out}
