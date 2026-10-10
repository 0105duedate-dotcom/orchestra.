"""관계 검토 (판단 사슬의 '관계' 대상, v18, 병철 요청 2026-09-27).

두 회사 A<B 사이에 있을 수 있는 관계 7칸을 모두 판단한다 — 한두 가지만 보고 '경쟁' 이라고 적지 않는다.
  공급 A→B · 공급 B→A · 경쟁 · 제휴(파트너) · 합작 · 투자 A→B · 투자 B→A
칸마다 있음/없음/모름 + 확신 + 이유(한두 문장) + (있음이면) 무엇을·왜·근거. 그리고 두 회사 관계 전체를 입체적으로 본 종합 판단과 이유 단계.
병철은 칸마다 채택(Claude 판단이 맞음)·기각(틀림)·수정(고쳐서 받아들임)으로 확정한다 → fin_edges 에 반영.
"""
from typing import Optional

from app.core import authors
from app.core.db import get_conn
from app.modules.finance import store as fin
from app.modules.finance.collect import FinanceError
from app.modules.judgment import store as J
from app.modules.judgment.store import JudgmentError

SLOTS = [("supply_ab", "공급", "ab"), ("supply_ba", "공급", "ba"), ("compete", "경쟁", None), ("partner", "파트너", None),
         ("jv", "합작", None), ("invest_ab", "투자", "ab"), ("invest_ba", "투자", "ba")]
SLOT_KEYS = [k for k, _, _ in SLOTS]
VERDICTS = ("있음", "없음", "모름")
SLOT_GUIDE = {
    "supply_ab": "A 가 B 에 무언가를 파는가 (부품·장비·서비스·클라우드·라이선스). 10-K 고객·공급사 문단, 실적 통화",
    "supply_ba": "B 가 A 에 무언가를 파는가 (방향 반대)",
    "compete": "같은 고객·같은 시장을 두고 부딪히는가 — 제품군 하나라도(예: 자체 칩으로 대체). 어느 분야인지",
    "partner": "함께 개발·통합·공동 판매·인증 프로그램 등 손잡는 일이 있는가",
    "jv": "합작 법인·공동 투자 사업이 있는가",
    "invest_ab": "A 가 B 의 주식·워런트를 샀는가 (규모)",
    "invest_ba": "B 가 A 의 주식·워런트를 샀는가",
}


def slot_label(slot: str, a_name: str, b_name: str) -> str:
    k, kind, d = next(s for s in SLOTS if s[0] == slot)
    word = {"파트너": "제휴"}.get(kind, kind)
    if d == "ab":
        return f"{word} {a_name}→{b_name}"
    if d == "ba":
        return f"{word} {b_name}→{a_name}"
    return word


def _ends(slot: str, a: str, b: str) -> tuple[str, str, str]:
    _, kind, d = next(s for s in SLOTS if s[0] == slot)
    return (b, a, kind) if d == "ba" else (a, b, kind)


def slot_edges(slot: str, a: str, b: str, include_rejected: bool = False) -> list[dict]:
    src, dst, kind = _ends(slot, a, b)
    st = "" if include_rejected else " AND status != '기각'"
    if kind in fin.DIRECTED_KINDS:
        rows = fin._q(f"SELECT * FROM fin_edges WHERE src = ? AND dst = ? AND kind = ?{st} ORDER BY id", (src, dst, kind))
    else:
        rows = fin._q(f"SELECT * FROM fin_edges WHERE kind = ?{st} AND ((src = ? AND dst = ?) OR (src = ? AND dst = ?)) ORDER BY id",
                      (kind, src, dst, dst, src))
    return fin._decorate(rows)


def _scope_ok(a: str, b: str) -> None:
    uni = fin.universe()
    out = [t for t in (a, b) if uni and t not in uni]
    if out and not (fin.dossier_tickers() & {a, b}):
        raise JudgmentError(f"{', '.join(out)} 는 관계도 범위(S&P 500·나스닥 100) 밖입니다 (심층 분석 회사와의 관계만 예외).")


def propose(a: str, b: str, slots: list[dict], overall: str, steps, confidence: str) -> dict:
    """Claude 의 관계 검토 한 판. 7칸 모두 필요. 있음 칸은 관계도에 '후보'로도 올린다(이미 있으면 설명을 보탬)."""
    key = J.norm_key("관계", f"{a}|{b}")
    a, b = key.split("|")
    _scope_ok(a, b)
    rs = J.rounds("관계", key)
    if J.state_of(rs) == J.WAITING:
        raise JudgmentError(f"'{J.subject_label('관계', key)}' 은 병철의 확인을 기다리는 중입니다 (#{J.last_claude(rs)['id']}).")
    if confidence not in J.CONFS:
        raise JudgmentError("확신은 상·중·하")
    steps = J.check_steps(steps)
    if not J._clean(overall) or len(J._clean(overall)) < 40:
        raise JudgmentError("두 회사 관계 전체를 입체적으로 본 종합 판단(overall, 2~4문장)이 필요합니다.")
    names = fin.company_names([a, b])
    got = {s.get("slot"): s for s in slots or [] if isinstance(s, dict)}
    missing = [k for k in SLOT_KEYS if k not in got]
    extra = [k for k in got if k not in SLOT_KEYS]
    if missing or extra:
        raise JudgmentError(f"7칸을 모두 판단해 주세요. 빠진 칸: {missing or '없음'}, 모르는 칸: {extra or '없음'} "
                            f"(칸: {', '.join(f'{k}={slot_label(k, names[a], names[b])}' for k in SLOT_KEYS)})")
    for k in SLOT_KEYS:   # 먼저 모두 검사 (관계도에 올리기 전에)
        s = got[k]
        if s.get("verdict") not in VERDICTS:
            raise JudgmentError(f"{k}: verdict 는 {VERDICTS} 중 하나")
        if len(J._clean(s.get("reason")) or "") < 10:
            raise JudgmentError(f"{k}({slot_label(k, names[a], names[b])}): 왜 {s.get('verdict')} 인지 reason 을 한두 문장으로")
        if s["verdict"] == "있음" and (not J._clean(s.get("item")) or len(J._clean(s.get("why")) or "") < 10):
            raise JudgmentError(f"{slot_label(k, names[a], names[b])} 이 '있음'이면 item(무엇을)과 why(왜, 한두 문장)가 필요합니다.")
    out = []
    for k in SLOT_KEYS:
        s = got[k]
        v = s.get("verdict")
        if v not in VERDICTS:
            raise JudgmentError(f"{k}: verdict 는 {VERDICTS} 중 하나")
        conf = s.get("confidence") or "중"
        if conf not in J.CONFS:
            raise JudgmentError(f"{k}: confidence 는 상·중·하")
        reason = J._clean(s.get("reason"))
        if not reason or len(reason) < 10:
            raise JudgmentError(f"{k}({slot_label(k, names[a], names[b])}): 왜 {v} 인지 reason 을 한두 문장으로")
        row = {"slot": k, "label": slot_label(k, names[a], names[b]), "verdict": v, "confidence": conf, "reason": reason}
        ev = [e for e in (s.get("evidence") or []) if isinstance(e, dict) and (e.get("url") or e.get("title"))][:8]
        row["evidence"] = ev
        row["existing"] = [f"#{e['id']} {e['sentence']} [{e['status']}]" for e in slot_edges(k, a, b, include_rejected=True)][:6]
        if v == "있음":
            item, why = J._clean(s.get("item")), J._clean(s.get("why"))
            if not item or not why or len(why) < 10:
                raise JudgmentError(f"{row['label']} 이 '있음'이면 item(무엇을)과 why(왜, 한두 문장)가 필요합니다.")
            basis_type = s.get("basis_type") or ("공시" if any("sec.gov" in (e.get("url") or "") for e in ev) else "추정")
            url = next((e.get("url") for e in ev if (e.get("url") or "").startswith("http")), None)
            if basis_type == "공시" and not url:
                raise JudgmentError(f"{row['label']}: '공시'는 근거 주소가 필요합니다.")
            if not url and basis_type == "추정" and not ev:
                raise JudgmentError(f"{row['label']}: 근거(evidence)를 하나 이상 적어 주세요.")
            row.update(item=item, why=why, basis_type=basis_type)
            src, dst, kind = _ends(k, a, b)
            existing = slot_edges(k, a, b)
            ids = []
            if existing:
                for e in existing:
                    ids.append(e["id"])
                    if e["status"] == "후보":
                        try:
                            fin.update_edge_candidate(e["id"], authors.current(), why=why if not e.get("why") else None,
                                                      item=item if not e.get("item") else None)
                        except FinanceError:
                            pass
            else:
                e0 = ev[0] if ev else {}
                try:
                    e = fin.add_edge_candidate(src, dst, kind, basis_type, authors.current(), url, e0.get("section"), e0.get("as_of") or e0.get("date"),
                                               f"관계 검토에서 올림: {reason[:200]}", item, why=why)
                    ids.append(e["id"])
                except FinanceError as err:
                    raise JudgmentError(f"{row['label']}: {err}")
            row["edge_ids"] = ids
        else:
            row["edge_ids"] = [e["id"] for e in slot_edges(k, a, b) if e["status"] == "후보"]   # 확정되면 기각될 후보
        out.append(row)
    overall = J._clean(overall)
    if not overall or len(overall) < 40:
        raise JudgmentError("두 회사 관계 전체를 입체적으로 본 종합 판단(overall, 2~4문장)이 필요합니다.")
    body = {"a": a, "b": b, "a_name": names[a], "b_name": names[b], "slots": out, "overall": overall}
    r = J.add_claude_round("관계", key, None, confidence, overall, steps, body, f"{names[a]} ↔ {names[b]}")
    if sum(1 for x in out if x["verdict"] == "있음") >= 2:
        try:
            fin.set_pair_summary(a, b, overall, authors.current())
        except Exception:
            pass
    return r


def apply(lc: dict, decisions: list[dict], basis: Optional[str]) -> tuple[dict, float, str]:
    """병철의 칸별 확정을 관계도에 반영. decisions = [{slot, decision: 채택|기각|수정, item?, why?}] — 7칸 모두."""
    body = lc["body"] or {}
    a, b = body["a"], body["b"]
    by_slot = {s["slot"]: s for s in body.get("slots", [])}
    got = {d.get("slot"): d for d in decisions if isinstance(d, dict)}
    missing = [by_slot[k]["label"] for k in SLOT_KEYS if k in by_slot and k not in got]
    if missing:
        raise JudgmentError(f"칸마다 확정해 주세요. 남은 칸: {', '.join(missing)}")
    changed, results, score, lines = [], [], 0.0, []
    for k in SLOT_KEYS:
        s, d = by_slot[k], got[k]
        dec = d.get("decision")
        if dec not in ("채택", "기각", "수정"):
            raise JudgmentError(f"{s['label']}: 채택·기각·수정 중 하나")
        item, why = J._clean(d.get("item")), J._clean(d.get("why"))
        src, dst, kind = _ends(k, a, b)
        res = {"slot": k, "label": s["label"], "claude": s["verdict"], "decision": dec}
        if s["verdict"] == "있음":
            ids = [e["id"] for e in slot_edges(k, a, b)] or s.get("edge_ids") or []
            if dec == "채택":
                changed += _set_status(ids, "채택")
                res["result"] = "있음 확정"
            elif dec == "기각":
                changed += _set_status(ids, "기각")
                res["result"] = "없음 (Claude 판단 틀림)"
            else:
                if ids and (item or why):
                    fin.update_edge_candidate(ids[0], "byeong", item=item, why=why)
                changed += _set_status(ids, "채택")
                res.update(result="있음 (고쳐서)", item=item, why=why)
        else:
            cands = [e["id"] for e in slot_edges(k, a, b) if e["status"] == "후보"]
            if dec == "채택":
                changed += _set_status(cands, "기각")
                res["result"] = "없음 확정" if s["verdict"] == "없음" else "모름 → 없음으로 둠"
            else:
                if not item:
                    raise JudgmentError(f"{s['label']}: Claude 는 '{s['verdict']}' 이라고 봤습니다. 관계가 있다면 무엇을(item) 적어 주세요.")
                e = fin.add_edge_candidate(src, dst, kind, "추정", "byeong", None, None, None, f"병철이 관계 검토에서 바로잡음: {basis or ''}"[:300],
                                           item, why=why)
                changed += _set_status([e["id"]], "채택")
                res.update(result="있음 (병철이 바로잡음)", item=item, why=why)
        score += {"채택": 1.0, "수정": 0.5, "기각": 0.0}[dec]
        results.append(res)
        lines.append(f"{s['label']} {s['verdict']}→{dec}")
    agree = round(score / len(results), 3) if results else None
    return {"decisions": results, "edges_changed": changed}, agree, "; ".join(lines)


def _set_status(ids: list[int], status: str) -> list[int]:
    ids = [i for i in ids if i]
    if not ids:
        return []
    conn = get_conn()
    try:
        with conn:
            conn.executemany("UPDATE fin_edges SET status = ?, updated_at = datetime('now', 'localtime') WHERE id = ?",
                             [(status, i) for i in ids])
    finally:
        conn.close()
    return ids


def link_note(body: dict, note_id: int) -> None:
    ids = body.get("edges_changed") or []
    if not ids:
        return
    conn = get_conn()
    try:
        with conn:
            conn.executemany("UPDATE fin_edges SET decision_note_id = ? WHERE id = ?", [(note_id, i) for i in ids])
    finally:
        conn.close()


def pair_plan(limit: int = 3) -> dict:
    """오늘 깊게 볼 두 회사 쌍 (2~4쌍). ① 병철이 '다시 생각' 한 쌍 ② 후보 관계가 있지만 아직 검토하지 않은 쌍(후보 많은 순)
    ③ 이번 업종 묶음(edge_research_plan 의 cluster) 안에서 아직 검토하지 않은 쌍."""
    limit = max(1, min(limit, 4))
    names = fin.company_names()
    reviewed = {r["subject_key"]: r for r in J._q("SELECT subject_key, MAX(n) AS n FROM jd_rounds WHERE subject_type = '관계' AND legacy = 0 "
                                                   "GROUP BY subject_key")}
    picks: list[tuple[str, str]] = []
    for s in J.plan("금융")["rethink"]:
        if s["subject_type"] == "관계":
            picks.append((s["subject_key"], "병철이 다시 생각해 달라고 함: " + next((r.get("basis") or "" for r in reversed(s["chain"]) if r["who"] == "byeong"), "")))
    cand: dict[str, int] = {}
    watch = {c["ticker"] for c in fin.watch_tickers()}
    for e in fin.list_edges(status="후보"):
        k = "|".join(sorted((e["src"], e["dst"])))
        if k not in reviewed:
            cand[k] = cand.get(k, 0) + 1
    uni = fin.universe()
    for k in sorted(cand, key=lambda k: (-cand[k], not (set(k.split("|")) & watch), k)):
        a, b = k.split("|")
        if uni and (a not in uni or b not in uni) and not (fin.dossier_tickers() & {a, b}):
            continue
        picks.append((k, f"후보 관계 {cand[k]}줄이 확인을 기다림 — 7칸으로 다시 검토"))
    plan = fin.edge_research_plan(8)
    peers = [e["ticker"] for e in plan["next"]]
    for i, x in enumerate(peers):
        for y in peers[i + 1:]:
            k = "|".join(sorted((x, y)))
            if k not in reviewed and k not in cand:
                picks.append((k, f"같은 업종 묶음 ({(plan.get('cluster') or {}).get('sector') or ''})"))
    seen, out = set(), []
    for k, why in picks:
        if k in seen:
            continue
        seen.add(k)
        a, b = k.split("|")
        known = [e for e in fin.list_edges() if {e["src"], e["dst"]} == {a, b}]
        rs = J.rounds("관계", k)
        out.append({"pair": k, "a": a, "b": b, "a_name": names.get(a, a), "b_name": names.get(b, b), "why": why,
                    "sectors": [(uni.get(t) or {}).get("sub_industry") for t in (a, b)],
                    "known_edges": [f"#{e['id']} {e['sentence']} [{e['confidence']}·{e['status']}]" + (f" — 왜? {e['why']}" if e.get("why") else "")
                                    for e in known],
                    "chain": [{"n": r["n"], "who": r["who"], "action": r["action"], "summary": r["summary"], "basis": r["basis"]} for r in rs[-4:]],
                    "suggested_searches": [f"{names.get(a, a)} {names.get(b, b)} supplier customer 10-K",
                                           f"{names.get(a, a)} {names.get(b, b)} partnership OR competition 2026"]})
        if len(out) >= limit:
            break
    return {"pairs": out, "slots": [{"slot": k, "kind": kind, "direction": d, "what": SLOT_GUIDE[k]} for k, kind, d in SLOTS],
            "edge_rules": fin.EDGE_RULES, "coverage": plan.get("coverage"), "cluster": plan.get("cluster"),
            "how": "쌍마다 7칸을 모두 판단(있음·없음·모름 + 확신 + 이유 + 있음이면 item·why·evidence) → 두 회사 관계를 입체적으로 본 overall "
                   "+ 이유 단계(전제→근거→추론→반론→결론→확인할 것) → propose_relation_review. 한 칸만 보고 결론 내지 않는다. "
                   "고객이면서 경쟁사인 복합 관계를 특히 따진다. 끝나면 두 회사 모두 log_edge_research."}
