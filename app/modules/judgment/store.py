"""판단 사슬 (스키마 v18, 병철 요청 2026-09-27).

한 대상(관계 쌍·조합·문제·글·견해·연결)마다 판(round)이 번갈아 쌓인다:
  Claude 판 = 권고(채택·기각·수정·보류) + 확신(상·중·하) + 이유 단계(전제 → 근거 → 추론 → 반론 → 결론 → 확인할 것)
  병철 판   = 채택·기각·수정·보류·다시 생각·메모 + 근거  (관계는 7칸마다 확정)
  → Claude 가 병철 판을 읽고 '배운 것'(lesson)과 판단 장부(jd_rules)에 규칙을 적는다 → 다음 판단 전에 장부를 읽는다.
학습은 머신러닝이 아니다: 병철의 결정이 Claude 권고와 얼마나 같았나(일치율)와 병철이 적은 근거를 Claude 가 읽고 규칙으로 쌓는 것.
"""
import json
from datetime import date, datetime, timedelta
from typing import Optional

from app.core import authors, memory
from app.core.db import get_conn


class JudgmentError(Exception):
    pass


DOMAIN_OF = {"관계": "금융", "견해": "금융", "조합": "레퍼런스", "글": "레퍼런스", "연결": "레퍼런스", "문제": "문제 정의"}
STAGE_OF = {"금융": "금융", "레퍼런스": "레퍼런스", "문제 정의": "문제정의"}
STEP_KINDS = ("전제", "근거", "추론", "반론", "결론", "확인할 것")
RECS = ("채택", "기각", "수정", "보류")
CONFS = ("상", "중", "하")
BYEONG_ACTIONS = {
    "관계": ("확정", "다시 생각", "메모"),
    "조합": ("채택", "기각", "수정", "보류", "다시 생각", "메모"),
    "문제": ("채택", "기각", "수정", "보류", "다시 생각", "메모"),
    "글": ("채택", "기각", "수정", "다시 생각", "메모"),
    "견해": ("채택", "기각", "수정", "다시 생각", "메모"),
    "연결": ("채택", "기각", "수정", "다시 생각", "메모"),
}
MEANING = {   # 화면에 보여 줄 뜻
    "조합": {"채택": "글감으로 쓴다(조합 채택)", "기각": "쓰지 않는다(보관)", "보류": "후보로 둔다", "수정": "방향은 좋지만 고쳐서 — Claude 가 다시 엮음"},
    "문제": {"채택": "문제 채택", "기각": "문제 기각", "보류": "보류", "수정": "정의를 고쳐서 — Claude 가 다시 정리"},
    "글": {"채택": "좋은 자료", "기각": "쓸모없는 자료", "수정": "요약·주제를 고쳐야 함"},
    "견해": {"채택": "믿을 만한 견해", "기각": "쓸모없거나 믿기 어려움", "수정": "요약을 고쳐야 함"},
    "연결": {"채택": "좋은 연결", "기각": "억지 연결 — 연결을 지움", "수정": "이유를 고쳐야 함"},
}
WAITING, CLAUDE_TURN, DONE, OLD = "확인 대기", "Claude 차례", "확정", "예전 기록"


def _q(sql: str, params=()) -> list[dict]:
    conn = get_conn()
    try:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]
    finally:
        conn.close()


def _x(sql: str, params=()) -> int:
    conn = get_conn()
    try:
        with conn:
            return conn.execute(sql, params).lastrowid
    finally:
        conn.close()


def _clean(s) -> Optional[str]:
    s = (s or "").strip() if isinstance(s, str) else s
    return s or None


def _j(s, default=None):
    try:
        return json.loads(s) if s else default
    except (TypeError, ValueError):
        return default


def _parse(r: dict) -> dict:
    r["steps"] = _j(r.get("steps"), [])
    r["body"] = _j(r.get("body"), None)
    return r


# ---------------------------------------------------------------- 대상

def subject_label(typ: str, key: str) -> str:
    try:
        if typ == "관계":
            from app.modules.finance import store as fin
            a, b = key.split("|")
            n = fin.company_names([a, b])
            return f"{n.get(a, a)} ↔ {n.get(b, b)}"
        if typ == "조합":
            r = _q("SELECT title FROM ref_combos WHERE id = ?", (int(key),))
            return r[0]["title"] if r else f"조합 #{key}"
        if typ == "문제":
            r = _q("SELECT title FROM problems WHERE id = ?", (int(key),))
            return r[0]["title"] if r else f"문제 #{key}"
        if typ == "글":
            r = _q("SELECT title, description, site FROM refs WHERE id = ?", (int(key),))
            return (r[0]["title"] or r[0]["description"] or f"글 #{key}") + (f" ({r[0]['site']})" if r and r[0]["site"] else "") if r else f"글 #{key}"
        if typ == "견해":
            r = _q("SELECT target, house, stance FROM fin_views WHERE id = ?", (int(key),))
            return f"{r[0]['target']} · {r[0]['house'] or '출처 미상'}" + (f" ({r[0]['stance']})" if r[0]["stance"] else "") if r else f"견해 #{key}"
        if typ == "연결":
            r = _q("SELECT a, b FROM ref_links WHERE id = ?", (int(key),))
            if not r:
                return f"연결 #{key}"
            t = {x["id"]: (x["title"] or x["description"] or f"#{x['id']}")
                 for x in _q("SELECT id, title, description FROM refs WHERE id IN (?, ?)", (r[0]["a"], r[0]["b"]))}
            return f"{(t.get(r[0]['a']) or '')[:24]} ↔ {(t.get(r[0]['b']) or '')[:24]}"
    except (ValueError, TypeError):
        pass
    return f"{typ} {key}"


def _exists(typ: str, key: str) -> bool:
    table = {"조합": "ref_combos", "문제": "problems", "글": "refs", "견해": "fin_views", "연결": "ref_links"}.get(typ)
    if typ == "관계":
        return "|" in key
    try:
        return bool(_q(f"SELECT 1 FROM {table} WHERE id = ?", (int(key),)))
    except (ValueError, TypeError):
        return False


def norm_key(typ: str, key) -> str:
    key = str(key).strip()
    if typ == "관계":
        from app.modules.finance import store as fin
        parts = [fin.norm_ticker(x) for x in key.replace("↔", "|").replace(",", "|").split("|") if x.strip()]
        if len(parts) != 2 or parts[0] == parts[1]:
            raise JudgmentError("관계는 'A|B' 두 회사 티커")
        return "|".join(sorted(parts))
    return key


def rounds(typ: str, key: str) -> list[dict]:
    return [_parse(r) for r in _q("SELECT * FROM jd_rounds WHERE subject_type = ? AND subject_key = ? ORDER BY n", (typ, key))]


def state_of(rs: list[dict]) -> str:
    main = [r for r in rs if r["action"] != "메모"]
    if not main:
        return "없음"
    last = main[-1]
    if authors.is_ai(last["who"]):
        return OLD if last["legacy"] else WAITING
    if last["action"] in ("다시 생각", "수정") or (last["action"] == "확정" and any(
            (d.get("decision") == "다시 생각") for d in ((last["body"] or {}).get("decisions") or []))):
        return CLAUDE_TURN
    return DONE


def last_claude(rs: list[dict]) -> Optional[dict]:
    return next((r for r in reversed(rs) if authors.is_ai(r["who"])), None)


def chain(typ: str, key) -> dict:
    key = norm_key(typ, key)
    rs = rounds(typ, key)
    label = subject_label(typ, key) if _exists(typ, key) else next((r["subject_label"] for r in reversed(rs) if r["subject_label"]), f"{typ} {key}")
    return {"subject_type": typ, "subject_key": key, "label": label, "domain": DOMAIN_OF[typ],
            "state": state_of(rs), "rounds": rs, "meaning": MEANING.get(typ)}


# ---------------------------------------------------------------- Claude 판

def check_steps(steps, min_n: int = 4) -> list[dict]:
    out = []
    for s in steps or []:
        if not isinstance(s, dict):
            continue
        k, t = (s.get("kind") or "").strip(), (s.get("text") or "").strip()
        if k not in STEP_KINDS:
            raise JudgmentError(f"이유 단계 kind 는 {STEP_KINDS} 중 하나 ('{k}')")
        if len(t) < 5:
            raise JudgmentError(f"이유 단계 '{k}' 이 너무 짧습니다 (쉬운 말로 한두 문장).")
        out.append({"kind": k, "text": t, **({"source": s["source"]} if s.get("source") else {})})
    kinds = {s["kind"] for s in out}
    need = [k for k in ("근거", "반론", "결론") if k not in kinds]
    if len(out) < min_n or need:
        raise JudgmentError(f"이유는 {min_n}단계 이상, 근거·반론·결론이 있어야 합니다 (빠진 것: {', '.join(need) or '단계 수'}). "
                            "전제 → 근거 → 추론 → 반론(이 판단이 틀릴 수 있는 이유) → 결론 → 확인할 것 순서로.")
    return out


def add_claude_round(typ: str, key, recommendation: Optional[str], confidence: str, summary: str, steps,
                     body: Optional[dict] = None, label: Optional[str] = None) -> dict:
    if typ not in DOMAIN_OF:
        raise JudgmentError(f"대상 종류는 {list(DOMAIN_OF)} 중 하나")
    key = norm_key(typ, key)
    if not _exists(typ, key):
        raise JudgmentError(f"{typ} {key} 가 없습니다.")
    if typ != "관계" and recommendation not in RECS:
        raise JudgmentError(f"권고는 {RECS} 중 하나")
    if confidence not in CONFS:
        raise JudgmentError(f"확신은 {CONFS} 중 하나")
    summary = _clean(summary)
    if not summary or len(summary) < 10:
        raise JudgmentError("한 줄 판단(summary)을 적어 주세요.")
    steps = check_steps(steps)
    rs = rounds(typ, key)
    st = state_of(rs)
    if st == WAITING:
        raise JudgmentError(f"'{subject_label(typ, key)}' 은 병철의 확인을 기다리는 중입니다 (#{last_claude(rs)['id']}). 병철이 답한 뒤 다시 판단하세요.")
    n = (rs[-1]["n"] if rs else 0) + 1
    action = "제안" if not [r for r in rs if authors.is_ai(r["who"]) and not r["legacy"]] else "다시 판단"
    rid = _x("INSERT INTO jd_rounds (domain, subject_type, subject_key, subject_label, n, who, action, recommendation, confidence, summary, "
             "steps, body) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
             (DOMAIN_OF[typ], typ, key, label or subject_label(typ, key), n, authors.current(), action, recommendation, confidence, summary,
              json.dumps(steps, ensure_ascii=False), json.dumps(body, ensure_ascii=False) if body is not None else None))
    return get_round(rid)


def get_round(rid: int) -> dict:
    r = _q("SELECT * FROM jd_rounds WHERE id = ?", (rid,))
    if not r:
        raise JudgmentError(f"판 #{rid} 가 없습니다.")
    return _parse(r[0])


def amend_claude_round(rid: int, note: str, summary: Optional[str] = None, steps=None,
                       recommendation: Optional[str] = None, confidence: Optional[str] = None) -> dict:
    """Claude 가 자기 판의 잘못(사실·숫자·추론)을 병철이 답하기 전에 고친다. 무엇을 왜 고쳤는지 body.amended 에 남는다.
    병철이 이미 답했으면(다음 판이 있으면) 고칠 수 없다 — 그때는 다음 판에서 바로잡는다."""
    r = get_round(rid)
    if not authors.is_ai(r["who"]) or r["legacy"]:
        raise JudgmentError("AI 가 쓴 판만 고칠 수 있습니다.")
    if r["who"] != authors.current():
        raise JudgmentError(f"이 판은 {authors.label(r['who'])} 이 썼습니다 — 쓴 모델만 고칠 수 있습니다.")
    rs = rounds(r["subject_type"], r["subject_key"])
    if rs[-1]["id"] != rid:
        raise JudgmentError("뒤에 다른 판(병철의 답·메모)이 있어 고칠 수 없습니다 — 다음 판에서 바로잡으세요.")
    note = _clean(note)
    if not note or len(note) < 10:
        raise JudgmentError("무엇을 왜 고치는지(note) 적어 주세요.")
    f = {}
    if summary is not None:
        summary = _clean(summary)
        if not summary or len(summary) < 10:
            raise JudgmentError("한 줄 판단(summary)을 적어 주세요.")
        f["summary"] = summary
    if steps is not None:
        f["steps"] = json.dumps(check_steps(steps), ensure_ascii=False)
    if recommendation is not None:
        if r["subject_type"] == "관계" or recommendation not in RECS:
            raise JudgmentError(f"권고는 {RECS} 중 하나 (관계는 고칠 수 없음)")
        f["recommendation"] = recommendation
    if confidence is not None:
        if confidence not in CONFS:
            raise JudgmentError(f"확신은 {CONFS} 중 하나")
        f["confidence"] = confidence
    if not f:
        raise JudgmentError("고칠 것(summary·steps·recommendation·confidence)이 없습니다.")
    body = r["body"] if isinstance(r["body"], dict) else ({} if r["body"] is None else {"value": r["body"]})
    body.setdefault("amended", []).append({"at": datetime.now().strftime("%Y-%m-%d %H:%M"), "note": note,
                                           "fields": sorted(f)})
    f["body"] = json.dumps(body, ensure_ascii=False)
    _x("UPDATE jd_rounds SET " + ", ".join(f"{k} = ?" for k in f) + " WHERE id = ?", (*f.values(), rid))
    return get_round(rid)


# ---------------------------------------------------------------- 병철 판

def _agree(rec: Optional[str], action: str) -> Optional[float]:
    if not rec or action in ("메모",):
        return None
    if action == rec:
        return 1.0
    if action == "수정":
        return 0.5 if rec in ("채택", "수정") else 0.0
    if action == "다시 생각":
        return 0.0
    return 0.0


def _insert_byeong(typ: str, key: str, action: str, basis: Optional[str], body: Optional[dict], agree: Optional[float]) -> dict:
    rs = rounds(typ, key)
    n = (rs[-1]["n"] if rs else 0) + 1
    rid = _x("INSERT INTO jd_rounds (domain, subject_type, subject_key, subject_label, n, who, action, basis, body, agree) "
             "VALUES (?, ?, ?, ?, ?, 'byeong', ?, ?, ?, ?)",
             (DOMAIN_OF[typ], typ, key, subject_label(typ, key), n, action, _clean(basis),
              json.dumps(body, ensure_ascii=False) if body is not None else None, agree))
    return get_round(rid)


def record_external(typ: str, key, action: str, basis: Optional[str], body: Optional[dict] = None) -> Optional[dict]:
    """예전 화면 버튼(조합 채택·문제 결정·관계 한 줄 결정)으로 병철이 결정했을 때도 사슬에 남긴다. 실패해도 결정은 그대로."""
    try:
        key = norm_key(typ, key)
        rs = rounds(typ, key)
        lc = last_claude(rs)
        waiting = state_of(rs) == WAITING
        if typ == "관계" and waiting:   # 7칸 검토가 기다리는 중이면 한 줄 결정은 메모로 (검토는 그대로 남김)
            return _insert_byeong(typ, key, "메모", f"(한 줄 결정) {action}: {(body or {}).get('sentence', '')} — {basis or ''}", body, None)
        agree = _agree(lc["recommendation"], action) if (lc and waiting and typ != "관계") else None
        return _insert_byeong(typ, key, action, basis, body, agree)
    except Exception:   # noqa: BLE001 — 기록 실패가 결정을 막으면 안 된다
        return None


def decide(typ: str, key, action: str, basis: Optional[str] = None, decisions: Optional[list[dict]] = None) -> dict:
    """병철의 판 (화면에서만). 관계는 action='확정' + decisions(7칸) / '다시 생각' / '메모'."""
    if typ not in DOMAIN_OF:
        raise JudgmentError(f"대상 종류는 {list(DOMAIN_OF)} 중 하나")
    key = norm_key(typ, key)
    if action not in BYEONG_ACTIONS[typ]:
        raise JudgmentError(f"{typ} 에는 {BYEONG_ACTIONS[typ]} 중 하나")
    basis = _clean(basis)
    rs = rounds(typ, key)
    lc = last_claude(rs)
    st = state_of(rs)
    if action == "메모":
        if not basis:
            raise JudgmentError("메모 내용을 적어 주세요.")
        return _insert_byeong(typ, key, "메모", basis, None, None)
    if action in ("기각", "수정", "보류", "다시 생각") and not basis:
        raise JudgmentError(f"'{action}' 은 이유를 적어 주세요 — Claude 가 이 이유로 배웁니다.")
    if typ == "관계":
        from app.modules.judgment import relations
        if action == "다시 생각":
            if not lc:
                raise JudgmentError("아직 Claude 의 관계 검토가 없습니다.")
            return _insert_byeong(typ, key, "다시 생각", basis, None, 0.0 if st == WAITING else None)
        if st != WAITING or not lc:
            raise JudgmentError("확정할 Claude 관계 검토가 없습니다 (이미 확정했거나 아직 검토 전).")
        body, agree, note_text = relations.apply(lc, decisions or [], basis)
        note = memory.add_note(who="byeong", kind="결정", stage="금융", body=f"관계 검토 확정 — {subject_label(typ, key)}: {note_text}",
                               basis=basis or "Claude 판단을 칸마다 확인")
        body["note_id"] = note["id"]
        relations.link_note(body, note["id"])
        return _insert_byeong(typ, key, "확정", basis, body, agree)
    if not _exists(typ, key):
        raise JudgmentError(f"{typ} {key} 가 없습니다.")
    agree = _agree(lc["recommendation"], action) if (lc and st == WAITING) else None
    _apply(typ, key, action, basis)
    return _insert_byeong(typ, key, action, basis, None, agree)


def _apply(typ: str, key: str, action: str, basis: Optional[str]) -> None:
    """병철 판을 대상에 반영. 다시 생각·수정은 대상은 그대로 두고 Claude 차례로."""
    b = basis or "Claude 판단에 동의"
    if typ == "조합" and action in ("채택", "기각", "보류"):
        from app.modules.reference import themes
        themes.set_combo_status(int(key), {"채택": "채택", "기각": "보관", "보류": "후보"}[action], b, record=False)
    elif typ == "문제" and action in ("채택", "기각", "보류"):
        from app.modules.problem import store as prob
        prob.decide(int(key), action, b, record=False)
    elif typ == "연결" and action == "기각":
        from app.modules.reference import links
        try:
            links.delete_link(int(key))
        except Exception:   # 이미 지워졌으면 그대로
            pass


# ---------------------------------------------------------------- 판단 장부

def list_rules(domain: Optional[str] = None, include_off: bool = True) -> list[dict]:
    sql = "SELECT * FROM jd_rules WHERE 1 = 1" + (" AND domain = ?" if domain else "") + ("" if include_off else " AND state = '켜짐'")
    rows = _q(sql + " ORDER BY state, strength DESC, id", (domain,) if domain else ())
    for r in rows:
        r["examples"] = _j(r["examples"], [])
    return rows


def add_rule(domain: str, category: str, rule: str, created_by: str, examples=None, source: Optional[str] = None,
             subject_type: Optional[str] = None) -> dict:
    if domain not in STAGE_OF:
        raise JudgmentError(f"분야는 {list(STAGE_OF)} 중 하나")
    rule, category = _clean(rule), _clean(category)
    if not rule or len(rule) < 10 or not category:
        raise JudgmentError("규칙(한 문장)과 갈래(category)가 필요합니다.")
    ex = []
    for e in examples or []:
        if isinstance(e, dict) and (e.get("round_id") or e.get("text")):
            ex.append({k: e.get(k) for k in ("round_id", "text") if e.get(k)})
    rid = _x("INSERT INTO jd_rules (domain, subject_type, category, rule, examples, strength, source, created_by) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
             (domain, subject_type, category, rule, json.dumps(ex, ensure_ascii=False), max(1, len(ex)), _clean(source), created_by))
    return next(r for r in list_rules(domain) if r["id"] == rid)


def reinforce_rule(rule_id: int, round_id: Optional[int] = None, text: Optional[str] = None) -> dict:
    r = _q("SELECT * FROM jd_rules WHERE id = ?", (rule_id,))
    if not r:
        raise JudgmentError(f"규칙 #{rule_id} 가 없습니다.")
    ex = _j(r[0]["examples"], [])
    if round_id or text:
        ex.append({k: v for k, v in (("round_id", round_id), ("text", _clean(text))) if v})
    _x("UPDATE jd_rules SET strength = strength + 1, examples = ?, updated_at = datetime('now', 'localtime') WHERE id = ?",
       (json.dumps(ex[-12:], ensure_ascii=False), rule_id))
    return next(x for x in list_rules() if x["id"] == rule_id)


def update_rule(rule_id: int, **f) -> dict:
    sets, vals = [], []
    for k in ("rule", "category", "state"):
        if f.get(k) is not None:
            if k == "state" and f[k] not in ("켜짐", "꺼짐"):
                raise JudgmentError("상태는 켜짐 · 꺼짐")
            sets.append(f"{k} = ?")
            vals.append(f[k])
    if sets:
        _x(f"UPDATE jd_rules SET {', '.join(sets)}, updated_at = datetime('now', 'localtime') WHERE id = ?", (*vals, rule_id))
    return next(x for x in list_rules() if x["id"] == rule_id)


def delete_rule(rule_id: int) -> None:
    _x("DELETE FROM jd_rules WHERE id = ?", (rule_id,))


# ---------------------------------------------------------------- 배우기 (Claude 가 정기 작업 처음에)

def mark_reviewed(round_id: int, lesson: str) -> dict:
    r = get_round(round_id)
    if r["who"] != "byeong":
        raise JudgmentError("병철의 판만 정리합니다.")
    lesson = _clean(lesson)
    if not lesson or len(lesson) < 10:
        raise JudgmentError("이 판에서 배운 것을 한두 문장으로 적어 주세요.")
    _x("UPDATE jd_rounds SET reviewed_at = datetime('now', 'localtime'), lesson = ? WHERE id = ?", (lesson, round_id))
    return get_round(round_id)


def stats(domain: Optional[str] = None) -> dict:
    where = "who = 'byeong' AND agree IS NOT NULL AND legacy = 0" + (" AND domain = ?" if domain else "")
    rows = _q(f"SELECT agree, created_at FROM jd_rounds WHERE {where} ORDER BY created_at", (domain,) if domain else ())
    vals = [r["agree"] for r in rows]
    weeks: dict[str, list] = {}
    for r in rows:
        d = date.fromisoformat(r["created_at"][:10])
        wk = (d - timedelta(days=d.weekday())).isoformat()
        weeks.setdefault(wk, []).append(r["agree"])
    trend = [{"week": k, "rate": round(sum(v) / len(v) * 100), "n": len(v)} for k, v in sorted(weeks.items())]
    subj = _q("SELECT subject_type, subject_key FROM jd_rounds" + (" WHERE domain = ?" if domain else "") + " GROUP BY subject_type, subject_key",
              (domain,) if domain else ())
    waiting = turn = 0
    for s in subj:
        st = state_of(rounds(s["subject_type"], s["subject_key"]))
        waiting += st == WAITING
        turn += st == CLAUDE_TURN
    unreviewed = _q("SELECT COUNT(*) AS n FROM jd_rounds WHERE who = 'byeong' AND reviewed_at IS NULL AND legacy = 0"
                    + (" AND domain = ?" if domain else ""), (domain,) if domain else ())[0]["n"]
    return {"domain": domain, "agree_all": round(sum(vals) / len(vals) * 100) if vals else None,
            "agree_recent": round(sum(vals[-10:]) / len(vals[-10:]) * 100) if vals else None, "decisions": len(vals),
            "trend": trend, "waiting": waiting, "claude_turn": turn, "unreviewed": unreviewed,
            "rules": len(list_rules(domain, include_off=False)) if domain else len(list_rules(include_off=False))}


def plan(domain: str) -> dict:
    """Claude 가 판단하기 전에: ① 정리할 병철 판(to_review) ② 다시 판단할 대상(rethink) ③ 켜진 규칙 ④ 일치율."""
    if domain not in STAGE_OF:
        raise JudgmentError(f"분야는 {list(STAGE_OF)} 중 하나")
    to_review = []
    for r in _q("SELECT * FROM jd_rounds WHERE domain = ? AND who = 'byeong' AND reviewed_at IS NULL AND legacy = 0 ORDER BY id", (domain,)):
        r = _parse(r)
        prev = next((x for x in reversed(rounds(r["subject_type"], r["subject_key"])) if authors.is_ai(x["who"]) and x["n"] < r["n"]), None)
        to_review.append({"round": r, "claude_before": prev})
    rethink = []
    for s in _q("SELECT DISTINCT subject_type, subject_key FROM jd_rounds WHERE domain = ?", (domain,)):
        rs = rounds(s["subject_type"], s["subject_key"])
        if state_of(rs) == CLAUDE_TURN:
            rethink.append({"subject_type": s["subject_type"], "subject_key": s["subject_key"],
                            "label": subject_label(s["subject_type"], s["subject_key"]), "chain": rs[-4:]})
    return {
        "domain": domain, "to_review": to_review, "rethink": rethink,
        "rules": list_rules(domain, include_off=False), "stats": stats(domain),
        "how": [
            "1) to_review 의 병철 판마다: 직전 Claude 판(권고·이유)과 병철의 결정·근거를 나란히 놓고, 왜 같았나/달랐나를 따진다. "
            "되풀이되거나 병철이 분명히 밝힌 기준이면 add_judgment_rule(분야, 갈래, 규칙 한 문장, examples=[round_id]), 비슷한 규칙이 있으면 reinforce_judgment_rule. "
            "끝나면 mark_judgment_reviewed(round_id, lesson=배운 것 1~2문장).",
            "2) rethink 대상은 병철의 근거를 반영해 다시 판단한다 (관계는 propose_relation_review, 나머지는 record_judgment).",
            "3) 새로 수집할 때는 분야마다 2~4건만, 한 건마다 rules 를 먼저 읽고 이유 단계를 깊게: 전제 → 근거(자료·숫자) → 추론 → 반론(틀릴 수 있는 이유) → 결론 → 확인할 것.",
        ],
    }


# ---------------------------------------------------------------- 화면용

def pending(domain: Optional[str] = None, types: Optional[list[str]] = None) -> list[dict]:
    out = []
    sql = "SELECT subject_type, subject_key, MAX(id) AS last FROM jd_rounds WHERE 1 = 1"
    params: list = []
    if domain:
        sql += " AND domain = ?"
        params.append(domain)
    for s in _q(sql + " GROUP BY subject_type, subject_key ORDER BY last DESC", params):
        if types and s["subject_type"] not in types:
            continue
        rs = rounds(s["subject_type"], s["subject_key"])
        if state_of(rs) != WAITING:
            continue
        out.append({"subject_type": s["subject_type"], "subject_key": s["subject_key"], "label": subject_label(s["subject_type"], s["subject_key"]),
                    "round": last_claude(rs), "history": len(rs), "memos": [r for r in rs if r["action"] == "메모"][-3:],
                    "actions": BYEONG_ACTIONS[s["subject_type"]], "meaning": MEANING.get(s["subject_type"])})
    return out


def timeline(domain: str, days: int = 30) -> dict:
    since = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d") if days else "0000"
    pts = []
    for r in _q("SELECT id, subject_type, subject_key, subject_label, n, who, action, recommendation, confidence, agree, legacy, summary, "
                "basis, lesson, created_at FROM jd_rounds WHERE domain = ? AND created_at >= ? ORDER BY created_at, id", (domain, since)):
        pts.append({**r, "kind": "판단", "subject": f"{r['subject_type']}:{r['subject_key']}"})
    if domain == "레퍼런스":   # 초고: Claude 판 ↔ 병철이 고친 판
        for r in _q("SELECT v.id, v.piece_id, v.n, v.author, v.created_at, p.title, p.form FROM ref_piece_versions v "
                    "JOIN ref_pieces p ON p.id = v.piece_id WHERE v.created_at >= ? ORDER BY v.created_at", (since,)):
            pts.append({"id": f"v{r['id']}", "kind": "초고", "subject": f"초고:{r['piece_id']}", "subject_type": "초고",
                        "subject_key": str(r["piece_id"]), "subject_label": f"{r['form']} · {r['title'] or ''}", "n": r["n"],
                        "who": r["author"], "action": "초고" if r["author"] == "claude" else "고침", "created_at": r["created_at"]})
    if domain == "금융":   # 심층 분석 판 (Claude)
        try:
            for r in _q("SELECT id, ticker, n, trigger, finished_at, created_by FROM fin_dossier_versions WHERE state = '완성' AND finished_at >= ?", (since,)):
                pts.append({"id": f"d{r['id']}", "kind": "심층 분석", "subject": f"심층:{r['ticker']}", "subject_type": "심층 분석",
                            "subject_key": r["ticker"], "subject_label": f"{r['ticker']} 심층 분석", "n": r["n"], "who": r["created_by"] or "claude",
                            "action": f"{r['n']}판({r['trigger']})", "created_at": r["finished_at"]})
        except Exception:   # 심층 분석 표가 없는 옛 DB
            pass
    pts.sort(key=lambda p: (p["created_at"], str(p["id"])))
    return {"domain": domain, "days": days, "points": pts, "stats": stats(domain)}
