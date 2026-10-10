"""문제 정의 모듈의 저장 로직 (5단계).

흐름: 후보 수집(Claude) → 보험가능성 1차 판정(Claude) → 채택·보류·기각(병철만)

지켜야 할 규칙
- 새 문제는 항상 '후보'로만 생긴다. 상태를 바꾸는 길은 decide() 하나뿐이다.
- decide() 는 화면의 버튼에서만 부른다. MCP(Claude)에는 열어 두지 않는다.
- 결정할 때는 판단 근거가 반드시 있어야 하고, 그 결과는 기억 저장소에
  병철의 결정(who=byeong, kind=결정, stage=문제정의)으로 남는다.
"""
import json
from typing import Optional

from app.core import authors, memory
from app.core.db import GRADE_VALUES, INSURABILITY_CRITERIA, PROBLEM_STATUS, WHO_VALUES, get_conn

STAGE = "문제정의"
CRITERIA_KEYS = tuple(k for k, _ in INSURABILITY_CRITERIA)
CRITERIA_LABEL = dict(INSURABILITY_CRITERIA)
DECISIONS = ("채택", "보류", "기각")  # 버튼으로 고를 수 있는 상태 ('후보'로 되돌리기는 없음)

TEXT_FIELDS = ("victim", "loss", "freq_severity", "cost_bearer", "why_unsolved")


class ProblemRuleError(ValueError):
    """문제 정의 모듈 규칙 위반. API는 400, MCP는 도구 오류로 돌려준다."""


def _clean(s: Optional[str]) -> Optional[str]:
    s = (s or "").strip()
    return s or None


def _row_to_dict(conn, row) -> dict:
    d = dict(row)
    d["sources"] = json.loads(d["sources"] or "[]")
    grades = conn.execute(
        "SELECT criterion, grade, memo, updated_at FROM insurability WHERE problem_id = ?", (d["id"],)
    ).fetchall()
    by_key = {g["criterion"]: dict(g) for g in grades}
    d["insurability"] = [
        {"criterion": k, "label": CRITERIA_LABEL[k],
         "grade": by_key.get(k, {}).get("grade"), "memo": by_key.get(k, {}).get("memo")}
        for k in CRITERIA_KEYS
    ]
    return d


def get_problem(problem_id: int) -> Optional[dict]:
    conn = get_conn()
    try:
        row = conn.execute("SELECT * FROM problems WHERE id = ?", (problem_id,)).fetchone()
        return _row_to_dict(conn, row) if row else None
    finally:
        conn.close()


def list_problems(status: Optional[str] = None, keyword: Optional[str] = None) -> list[dict]:
    """최신순. status 로 거르거나 keyword 로 제목·본문 칸을 찾는다."""
    where, params = [], []
    if status:
        if status not in PROBLEM_STATUS:
            raise ProblemRuleError(f"status 는 {PROBLEM_STATUS} 중 하나여야 합니다.")
        where.append("status = ?")
        params.append(status)
    if keyword:
        escaped = keyword.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        cols = ("title",) + TEXT_FIELDS
        where.append("(" + " OR ".join(f"{c} LIKE ? ESCAPE '\\'" for c in cols) + ")")
        params += [f"%{escaped}%"] * len(cols)
    sql = "SELECT * FROM problems"
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY id DESC"
    conn = get_conn()
    try:
        return [_row_to_dict(conn, r) for r in conn.execute(sql, params).fetchall()]
    finally:
        conn.close()


def add_candidate(
    title: str,
    created_by: str = "claude",
    victim: Optional[str] = None,
    loss: Optional[str] = None,
    freq_severity: Optional[str] = None,
    cost_bearer: Optional[str] = None,
    why_unsolved: Optional[str] = None,
    sources: Optional[list[str]] = None,
) -> dict:
    """문제 후보를 추가한다. 상태는 항상 '후보'."""
    title = _clean(title)
    if not title:
        raise ProblemRuleError("title 은 비어 있을 수 없습니다.")
    if not authors.valid(created_by) or created_by == "meta":
        raise ProblemRuleError("문제 후보는 byeong 또는 claude 만 올릴 수 있습니다.")
    links = [s.strip() for s in (sources or []) if s and s.strip()]
    conn = get_conn()
    try:
        with conn:
            cur = conn.execute(
                "INSERT INTO problems (title, victim, loss, freq_severity, cost_bearer, why_unsolved, "
                "sources, created_by) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (title, _clean(victim), _clean(loss), _clean(freq_severity), _clean(cost_bearer),
                 _clean(why_unsolved), json.dumps(links, ensure_ascii=False), created_by),
            )
        return _row_to_dict(conn, conn.execute("SELECT * FROM problems WHERE id = ?", (cur.lastrowid,)).fetchone())
    finally:
        conn.close()


def set_insurability(problem_id: int, grades: dict[str, dict]) -> dict:
    """보험가능성 1차 판정. grades = {criterion: {"grade": "○|△|✕", "memo": "..."}}.

    준 요건만 덮어쓰고 나머지는 그대로 둔다. 상태는 바꾸지 않는다.
    """
    if not grades:
        raise ProblemRuleError("판정할 요건이 하나도 없습니다.")
    for k, v in grades.items():
        if k not in CRITERIA_KEYS:
            raise ProblemRuleError(f"알 수 없는 요건 '{k}'. 가능한 값: {CRITERIA_KEYS}")
        if (v or {}).get("grade") not in GRADE_VALUES:
            raise ProblemRuleError(f"'{k}' 의 grade 는 {GRADE_VALUES} 중 하나여야 합니다.")
    conn = get_conn()
    try:
        if conn.execute("SELECT 1 FROM problems WHERE id = ?", (problem_id,)).fetchone() is None:
            raise ProblemRuleError(f"id={problem_id} 인 문제가 없습니다.")
        with conn:
            for k, v in grades.items():
                conn.execute(
                    "INSERT INTO insurability (problem_id, criterion, grade, memo) VALUES (?, ?, ?, ?) "
                    "ON CONFLICT(problem_id, criterion) DO UPDATE SET grade = excluded.grade, "
                    "memo = excluded.memo, updated_at = datetime('now', 'localtime')",
                    (problem_id, k, v["grade"], _clean(v.get("memo"))),
                )
            conn.execute("UPDATE problems SET updated_at = datetime('now', 'localtime') WHERE id = ?", (problem_id,))
        return _row_to_dict(conn, conn.execute("SELECT * FROM problems WHERE id = ?", (problem_id,)).fetchone())
    finally:
        conn.close()


def decide(problem_id: int, decision: str, basis: str, record: bool = True) -> dict:
    """병철의 결정(채택·보류·기각). 화면의 버튼에서만 부른다.

    결정은 기억 저장소에 who=byeong, kind=결정 으로 먼저 남기고, 그 note id 를 문제에 연결한다.
    """
    if decision not in DECISIONS:
        raise ProblemRuleError(f"결정은 {DECISIONS} 중 하나여야 합니다.")
    basis = _clean(basis)
    if not basis:
        raise ProblemRuleError("판단 근거를 적어야 결정할 수 있습니다.")
    problem = get_problem(problem_id)
    if problem is None:
        raise ProblemRuleError(f"id={problem_id} 인 문제가 없습니다.")

    note = memory.add_note(
        who="byeong", kind="결정", stage=STAGE,
        body=f"문제 #{problem_id} 「{problem['title']}」 → {decision} (이전 상태: {problem['status']})",
        basis=basis, replies_to=problem["decision_note_id"],
    )
    conn = get_conn()
    try:
        with conn:
            conn.execute(
                "UPDATE problems SET status = ?, decision_note_id = ?, updated_at = datetime('now', 'localtime') "
                "WHERE id = ?",
                (decision, note["id"], problem_id),
            )
    finally:
        conn.close()
    if record:   # 판단 사슬(v18)에도 병철 판으로
        from app.modules.judgment import store as judgment
        judgment.record_external("문제", problem_id, decision, basis)
    return get_problem(problem_id)


def decision_history(problem_id: int) -> list[dict]:
    """이 문제에 대한 결정 기록(기억 저장소 note) 전체, 오래된 것부터."""
    problem = get_problem(problem_id)
    if problem is None or problem["decision_note_id"] is None:
        return []
    return [n for n in memory.get_thread(problem["decision_note_id"]) if n["kind"] == "결정"]
