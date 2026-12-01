"""orchestra DB 압축본 (v22, 병철 요청 2026-10-11).

Jev 가 '이 질문은 orchestra 자료가 필요하다'고 본 분야만 골라, 답할 모델의 지시문에 한눈 요약을 붙인다.
목적: 모델이 도구를 여러 번 헛돌지 않고 ① 무엇이 쌓여 있는지 ② 어느 도구로 자세히 볼지 바로 알게.
- 숫자·이름·최근 것만 (원문·긴 글은 넣지 않음). 분야마다 ~1,500자, 전체 ~6,000자 안.
- 계좌(보유 종목·금액)는 넣지 않는다 — 다른 회사 모델도 읽으므로 (MCP 와 같은 규칙).
- 10분 보관 (분야마다). 읽기만.
"""
from __future__ import annotations

import time
from typing import Callable

from app.core.db import get_conn

AREAS = {
    "memory": "기억 저장소",
    "finance": "금융",
    "reference": "레퍼런스·글",
    "problem": "문제 정의",
    "judgment": "판단 사슬",
}
AREA_JEV = {   # Jev 가 읽는 분야 설명 (영어가 더 정확)
    "memory": "the user's memory notes: past decisions, proposals, questions, memos, what was discussed before",
    "finance": "finance data: US companies' quarterly results, company relationships (suppliers, customers, competitors), "
               "analyst views, in-depth company dossiers, market indices, correlations",
    "reference": "reference library: Instagram posts and web essays about film, philosophy, music and books, themes, saved combinations, drafts, writing style",
    "problem": "social problem candidates and their insurability assessment (insurance product ideas)",
    "judgment": "the judgment log: why Claude proposed things, the user's accept/reject decisions and learned judgment rules",
}
TTL = 600
PER_AREA = 1500
_CACHE: dict[str, tuple[float, str]] = {}


def _q(sql: str, params=()) -> list[dict]:
    conn = get_conn()
    try:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]
    except Exception:   # noqa: BLE001 — 표가 없거나 바뀌어도 압축본은 나머지로
        return []
    finally:
        conn.close()


def _one(sql: str, params=()):
    r = _q(sql, params)
    return list(r[0].values())[0] if r else 0


def _cut(s: str, n: int) -> str:
    s = " ".join((s or "").split())
    return s if len(s) <= n else s[: n - 1] + "…"


def _memory() -> str:
    tot = _one("SELECT COUNT(*) FROM notes")
    by = _q("SELECT who, COUNT(*) AS n FROM notes GROUP BY who ORDER BY n DESC")
    dec = _q("SELECT id, stage, body, created_at FROM notes WHERE kind = '결정' ORDER BY id DESC LIMIT 4")
    rec = _q("SELECT id, who, kind, stage, body, created_at FROM notes ORDER BY id DESC LIMIT 6")
    out = [f"메모 {tot}건 (" + ", ".join(f"{r['who']} {r['n']}" for r in by) + ")"]
    if dec:
        out.append("최근 병철의 결정: " + " / ".join(f"#{r['id']}[{r['stage'] or ''}] {_cut(r['body'], 70)}" for r in dec))
    out.append("최근 기록: " + " / ".join(f"#{r['id']} {r['who']}·{r['kind']} {_cut(r['body'], 60)}" for r in rec))
    out.append("자세히: search_notes(키워드·누가·종류·단계)")
    return "\n".join(out)


def _finance() -> str:
    cos = _q("SELECT ticker, name FROM fin_companies ORDER BY ticker")
    last = _q("SELECT ticker, MAX(period_end) AS pe FROM fin_reports WHERE revenue IS NOT NULL GROUP BY ticker ORDER BY pe DESC LIMIT 1")
    dz = _q("SELECT d.ticker, d.status, MAX(v.n) AS n, MAX(v.as_of_period) AS per FROM fin_dossiers d "
            "LEFT JOIN fin_dossier_versions v ON v.ticker = d.ticker GROUP BY d.ticker")
    ed = _q("SELECT status, COUNT(*) AS n FROM fin_edges GROUP BY status")
    hubs = _q("SELECT t, COUNT(*) AS n FROM (SELECT src AS t FROM fin_edges WHERE status != '기각' UNION ALL "
              "SELECT dst FROM fin_edges WHERE status != '기각') GROUP BY t ORDER BY n DESC LIMIT 8")
    vw = _q("SELECT scope, target, house, stance, as_of FROM fin_views ORDER BY as_of DESC, id DESC LIMIT 5")
    out = [f"분기 실적을 받는 미국 상장사 {len(cos)}곳: " + ", ".join(c["ticker"] for c in cos)
           + (f" (가장 최근 분기 끝 {last[0]['pe']})" if last else "")]
    if dz:
        out.append("기업 심층 분석: " + ", ".join(f"{r['ticker']}({r['status']}, {r['n'] or 0}판, 기준 {r['per'] or '-'})" for r in dz))
    if ed:
        out.append("기업 관계 " + ", ".join(f"{r['status']} {r['n']}" for r in ed) + " · 관계 많은 회사: "
                   + ", ".join(f"{r['t']} {r['n']}" for r in hubs))
    if vw:
        out.append("최근 견해: " + " / ".join(f"{r['target'] or r['scope']} {r['house'] or ''} {r['stance']} ({r['as_of']})" for r in vw))
    ev = _q("SELECT COUNT(*) AS n, MAX(collected_at) AS last FROM evidence_cards")
    if ev and ev[0]["n"]:   # v60: 근거 카드 (유튜브·IB 리포트·뉴스 속 IB 인용) — 모든 대화 모델이 같은 압축본을 봄
        st = _q("SELECT source_type, COUNT(*) AS n FROM evidence_cards GROUP BY source_type ORDER BY n DESC")
        out.append(f"근거 카드 {ev[0]['n']}장 (" + ", ".join(f"{r['source_type']} {r['n']}" for r in st) + f", 마지막 수집 {ev[0]['last']})"
                   " — get_evidence_by_ticker(티커)·get_pipeline_health")
    out.append("자세히: company_reports(실적)·company_quarters·company_relations(관계)·get_dossier(심층 분석)·list_market_views·"
               "us_index_quotes·price_correlation(상관, adjust=beta 면 지수 몫을 뺌)·price_candles. 내 계좌는 도구로 볼 수 없음")
    return "\n".join(out)


def _reference() -> str:
    by = _q("SELECT medium, topic, COUNT(*) AS n FROM refs GROUP BY medium, topic ORDER BY n DESC")
    th = _q("SELECT t.name, COUNT(i.ref_id) AS n FROM ref_themes t LEFT JOIN ref_theme_items i ON i.theme_id = t.id "
            "GROUP BY t.id ORDER BY n DESC LIMIT 10")
    cb = _q("SELECT id, title, status FROM ref_combos ORDER BY id DESC LIMIT 5")
    pc = _q("SELECT id, form, title, status FROM ref_pieces WHERE parent_id IS NULL ORDER BY id DESC LIMIT 4")
    es = _q("SELECT status, COUNT(*) AS n FROM essays GROUP BY status")
    out = ["자료: " + ", ".join(f"{r['medium']}·{r['topic']} {r['n']}" for r in by)]
    if th:
        out.append("내용 주제(많은 순): " + ", ".join(f"{r['name']} {r['n']}" for r in th))
    if cb:
        out.append("저장한 조합: " + " / ".join(f"#{r['id']} {_cut(r['title'], 40)}({r['status']})" for r in cb))
    if pc:
        out.append("초고: " + " / ".join(f"#{r['id']} {r['form']} {_cut(r['title'], 40)}({r['status']})" for r in pc))
    if es:
        out.append("영어 에세이 수집: " + ", ".join(f"{r['status']} {r['n']}" for r in es))
    out.append("자세히: search_references·list_themes·view_theme·list_saved_combinations·get_draft·style_profile")
    return "\n".join(out)


def _problem() -> str:
    ps = _q("SELECT id, title, status FROM problems ORDER BY id DESC LIMIT 8")
    if not ps:
        return "아직 문제 후보가 없음. 자세히: list_problems"
    return ("문제 후보: " + " / ".join(f"#{r['id']} {_cut(r['title'], 60)}({r['status']})" for r in ps)
            + "\n자세히: list_problems (보험가능성 판정 포함)")


def _judgment() -> str:
    by = _q("SELECT domain, COUNT(*) AS n, SUM(CASE WHEN who = 'byeong' THEN 1 ELSE 0 END) AS b FROM jd_rounds GROUP BY domain")
    ag = _q("SELECT ROUND(AVG(agree), 2) AS a FROM jd_rounds WHERE who = 'byeong' AND agree IS NOT NULL")
    ru = _q("SELECT domain, rule FROM jd_rules WHERE state = '켜짐' ORDER BY strength DESC, id DESC LIMIT 6")
    out = ["판: " + ", ".join(f"{r['domain']} {r['n']}(병철 {r['b']})" for r in by)
           + (f" · 병철이 Claude 권고와 같은 정도 평균 {ag[0]['a']}" if ag and ag[0]["a"] is not None else "")]
    if ru:
        out.append("판단 장부(배운 규칙): " + " / ".join(f"[{r['domain']}] {_cut(r['rule'], 80)}" for r in ru))
    out.append("자세히: judgment_plan(분야)·judgment_chain")
    return "\n".join(out)


_BUILD: dict[str, Callable[[], str]] = {"memory": _memory, "finance": _finance, "reference": _reference,
                                        "problem": _problem, "judgment": _judgment}


def area(name: str) -> str:
    hit = _CACHE.get(name)
    if hit and time.time() - hit[0] < TTL:
        return hit[1]
    try:
        txt = _BUILD[name]()
    except Exception as e:   # noqa: BLE001
        txt = f"(압축본을 만들지 못함: {type(e).__name__})"
    txt = txt if len(txt) <= PER_AREA else txt[: PER_AREA - 1] + "…"
    _CACHE[name] = (time.time(), txt)
    return txt


def build(areas: list[str] | None = None) -> str:
    """고른 분야의 압축본 (없으면 전부)."""
    names = [a for a in (areas or list(AREAS)) if a in AREAS] or list(AREAS)
    parts = [f"### {AREAS[a]}\n{area(a)}" for a in names]
    return ("## orchestra DB 압축본 (지금 쌓인 것 한눈에 — 자세한 값은 도구로 확인하고, 말할 땐 도구에서 받은 값과 기준 시점을 밝힌다)\n"
            + "\n\n".join(parts))
