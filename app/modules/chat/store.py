"""대화창 저장 (스키마 v17, v19): 대화·메시지·한 번의 답(run — v19 부터 모델마다 하나, 한 말에 여럿이 동시에)·허락 기다림·Cowork 우편함·고른 답."""
import json
from typing import Optional

from app.core.db import get_conn


class ChatError(Exception):
    pass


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
            cur = conn.execute(sql, params)
            return cur.lastrowid
    finally:
        conn.close()


def _j(s) -> Optional[dict]:
    try:
        return json.loads(s) if s else None
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------- 대화

def list_threads(include_archived: bool = False) -> list[dict]:
    rows = _q("""SELECT t.*, (SELECT COUNT(*) FROM chat_messages m WHERE m.thread_id = t.id AND m.role IN ('user','assistant','cowork')) AS n,
                 (SELECT state FROM chat_runs r WHERE r.thread_id = t.id ORDER BY r.id DESC LIMIT 1) AS run_state,
                 (SELECT COUNT(*) FROM chat_approvals a WHERE a.thread_id = t.id AND a.state = '대기') AS waiting,
                 (SELECT COUNT(*) FROM chat_mailbox b WHERE b.thread_id = t.id AND b.state IN ('대기','처리 중')) AS mailbox
                 FROM chat_threads t WHERE (? OR archived = 0) ORDER BY updated_at DESC, id DESC""", (1 if include_archived else 0,))
    return rows


def get_thread(tid: int) -> dict:
    r = _q("SELECT * FROM chat_threads WHERE id = ?", (tid,))
    if not r:
        raise ChatError(f"대화 #{tid} 가 없습니다.")
    t = r[0]
    try:   # 고른 모델 (아직 안 골랐으면 None — 보내기는 Claude 로)
        t["participants"] = json.loads(t.get("participants") or "null") or None
    except ValueError:
        t["participants"] = None
    return t


def create_thread(title: Optional[str] = None, model: Optional[str] = None) -> dict:
    tid = _x("INSERT INTO chat_threads (title, model) VALUES (?, ?)", ((title or "새 대화").strip()[:80] or "새 대화", model or None))
    return get_thread(tid)


def update_thread(tid: int, **f) -> dict:
    get_thread(tid)
    sets, vals = [], []
    if isinstance(f.get("participants"), list):
        f["participants"] = json.dumps(f["participants"], ensure_ascii=False)
    for k in ("title", "session_id", "model", "archived", "participants"):
        if k in f and f[k] is not None:
            sets.append(f"{k} = ?")
            vals.append(f[k])
    if sets:
        _x(f"UPDATE chat_threads SET {', '.join(sets)}, updated_at = datetime('now', 'localtime') WHERE id = ?", (*vals, tid))
    return get_thread(tid)


def touch(tid: int) -> None:
    _x("UPDATE chat_threads SET updated_at = datetime('now', 'localtime') WHERE id = ?", (tid,))


def delete_thread(tid: int) -> None:
    if active_run(tid):
        raise ChatError("답하는 중인 대화는 지울 수 없습니다. 먼저 멈추세요.")
    _x("DELETE FROM chat_threads WHERE id = ?", (tid,))


# ---------------------------------------------------------------- 메시지

def add_message(tid: int, role: str, body: str, run_id: Optional[int] = None, meta: Optional[dict] = None) -> int:
    mid = _x("INSERT INTO chat_messages (thread_id, run_id, role, body, meta) VALUES (?, ?, ?, ?, ?)",
             (tid, run_id, role, body or "", json.dumps(meta, ensure_ascii=False, default=str) if meta else None))
    touch(tid)
    return mid


def set_message(mid: int, body: str, meta: Optional[dict] = None) -> None:
    if meta is None:
        _x("UPDATE chat_messages SET body = ? WHERE id = ?", (body, mid))
    else:
        _x("UPDATE chat_messages SET body = ?, meta = ? WHERE id = ?", (body, json.dumps(meta, ensure_ascii=False, default=str), mid))


def messages(tid: int, after: int = 0, limit: int = 500) -> list[dict]:
    rows = _q("SELECT * FROM chat_messages WHERE thread_id = ? AND id > ? ORDER BY id LIMIT ?", (tid, after, limit))
    for r in rows:
        r["meta"] = _j(r["meta"])
    return rows


def recent_messages(tid: int, n: int = 12) -> list[dict]:
    rows = _q("SELECT id, role, body, created_at FROM chat_messages WHERE thread_id = ? AND role IN ('user','assistant','cowork') "
              "ORDER BY id DESC LIMIT ?", (tid, n))
    return list(reversed(rows))


# ---------------------------------------------------------------- 한 번의 답 (run)

def active_run(tid: int) -> Optional[dict]:
    r = _q("SELECT * FROM chat_runs WHERE thread_id = ? AND state = '도는 중' ORDER BY id DESC LIMIT 1", (tid,))
    return r[0] if r else None


def active_runs(tid: int) -> list[dict]:
    return _q("SELECT * FROM chat_runs WHERE thread_id = ? AND state = '도는 중' ORDER BY id", (tid,))


def start_run(tid: int, engine: str = "claude", model: Optional[str] = None, turn_id: Optional[int] = None) -> int:
    return _x("INSERT INTO chat_runs (thread_id, engine, model, turn_id) VALUES (?, ?, ?, ?)", (tid, engine, model, turn_id))


def runs(tid: int, after_turn: int = 0) -> list[dict]:
    rows = _q("SELECT * FROM chat_runs WHERE thread_id = ? AND COALESCE(turn_id, 0) >= ? ORDER BY id", (tid, after_turn))
    for r in rows:
        r["result"] = _j(r["result"])
    return rows


def set_run_meta(run_id: int, result: dict) -> None:
    """도는 중에도 비용·단계를 화면에 보이게 result 를 갱신."""
    _x("UPDATE chat_runs SET result = ? WHERE id = ?", (json.dumps(result, ensure_ascii=False, default=str), run_id))


# ---------------------------------------------------------------- 고른 답 (여럿에게 물었을 때)

def pick(turn_id: int, run_id: Optional[int]) -> dict:
    t = _q("SELECT id, thread_id FROM chat_messages WHERE id = ? AND role = 'user'", (turn_id,))
    if not t:
        raise ChatError("그런 질문이 없습니다.")
    if run_id is None:
        _x("DELETE FROM chat_picks WHERE turn_id = ?", (turn_id,))
        return {"turn_id": turn_id, "run_id": None}
    r = _q("SELECT id, model, engine FROM chat_runs WHERE id = ? AND turn_id = ?", (run_id, turn_id))
    if not r:
        raise ChatError("그 질문에 대한 답이 아닙니다.")
    _x("INSERT INTO chat_picks (turn_id, run_id, model) VALUES (?, ?, ?) ON CONFLICT(turn_id) DO UPDATE SET run_id = excluded.run_id, "
       "model = excluded.model, created_at = datetime('now', 'localtime')", (turn_id, run_id, r[0]["model"] or r[0]["engine"]))
    return {"turn_id": turn_id, "run_id": run_id}


def picks(tid: int) -> dict:
    return {r["turn_id"]: r["run_id"] for r in _q("SELECT p.turn_id, p.run_id FROM chat_picks p JOIN chat_messages m ON m.id = p.turn_id "
                                                  "WHERE m.thread_id = ?", (tid,))}


def pick_stats() -> list[dict]:
    """모델마다: 여럿에게 물은 질문에 참여한 수 · 병철이 고른 수."""
    rows = _q("""SELECT r.engine, r.model, COUNT(*) AS answered,
                 SUM(CASE WHEN p.run_id = r.id THEN 1 ELSE 0 END) AS picked
                 FROM chat_runs r JOIN chat_picks p ON p.turn_id = r.turn_id GROUP BY r.engine, r.model ORDER BY picked DESC""")
    return rows


def finish_run(run_id: int, state: str, error: Optional[str] = None, result: Optional[dict] = None) -> None:
    _x("UPDATE chat_runs SET state = ?, error = ?, result = ?, finished_at = datetime('now', 'localtime') WHERE id = ?",
       (state, error, json.dumps(result, ensure_ascii=False, default=str) if result else None, run_id))
    try:   # v51: Jev 배차 실적 장부 — 대화 모델도 일 'chat' 으로 (멈춤은 병철이 멈춘 것이라 세지 않음)
        if state in ("끝", "실패"):
            r = get_run(run_id) or {}
            eng, mod = r.get("engine") or "claude", r.get("model") or ""
            unit = (f"claude:{mod}" if mod and mod != "claude" else "claude") if eng == "claude" else mod
            from app.modules.chat import conductor
            conductor.record("chat", unit, state == "끝", (result or {}).get("duration_s"), (error or "")[:120])
    except Exception:   # noqa: BLE001
        pass
    # 끝났는데 아직 허락을 기다리던 것은 정리
    _x("UPDATE chat_approvals SET state = '시간 초과', decided_at = datetime('now', 'localtime') WHERE run_id = ? AND state = '대기'", (run_id,))


def get_run(run_id: int) -> Optional[dict]:
    r = _q("SELECT * FROM chat_runs WHERE id = ?", (run_id,))
    if not r:
        return None
    r[0]["result"] = _j(r[0]["result"])
    return r[0]


def last_run(tid: int) -> Optional[dict]:
    r = _q("SELECT id FROM chat_runs WHERE thread_id = ? ORDER BY id DESC LIMIT 1", (tid,))
    return get_run(r[0]["id"]) if r else None


def orphan_runs() -> int:
    """서버를 다시 켰을 때 '도는 중'으로 남은 답은 끊긴 것."""
    conn = get_conn()
    try:
        with conn:
            n = conn.execute("UPDATE chat_runs SET state = '실패', error = '서버가 다시 켜져 끊김', finished_at = datetime('now', 'localtime') "
                             "WHERE state = '도는 중'").rowcount
            conn.execute("UPDATE chat_approvals SET state = '시간 초과', decided_at = datetime('now', 'localtime') WHERE state = '대기'")
        return n
    finally:
        conn.close()


# ---------------------------------------------------------------- 허락

def add_approval(run_id: int, tid: int, tool: str, inp: dict, summary: str, state: str = "대기", reason: Optional[str] = None) -> int:
    """state='자동 허락'(v27 autoallow) 이면 바로 끝난 기록으로 — 무엇을 묻지 않고 했는지 남긴다.
    표의 state 는 정해진 값만 받으므로 '허락' 으로 적고 reason 을 '자동 허락 — …' 으로 시작한다."""
    if state == "대기":
        return _x("INSERT INTO chat_approvals (run_id, thread_id, tool, input, summary, reason) VALUES (?, ?, ?, ?, ?, ?)",
                  (run_id, tid, tool, json.dumps(inp, ensure_ascii=False, default=str)[:60000], summary, reason))
    return _x("INSERT INTO chat_approvals (run_id, thread_id, tool, input, summary, state, reason, decided_at) VALUES (?, ?, ?, ?, ?, ?, ?, datetime('now', 'localtime'))",
              (run_id, tid, tool, json.dumps(inp, ensure_ascii=False, default=str)[:60000], summary, "허락",
               reason if (reason or "").startswith("자동 허락") else f"자동 허락 — {reason or ''}"))


def auto_count(tid: int) -> int:
    return _q("SELECT COUNT(*) AS n FROM chat_approvals WHERE thread_id = ? AND state = '허락' AND reason LIKE '자동 허락%'", (tid,))[0]["n"]


def get_approval(aid: int) -> dict:
    r = _q("SELECT * FROM chat_approvals WHERE id = ?", (aid,))
    if not r:
        raise ChatError(f"허락 요청 #{aid} 가 없습니다.")
    r[0]["input"] = _j(r[0]["input"])
    return r[0]


def approvals(tid: int, only_waiting: bool = False) -> list[dict]:
    rows = _q("SELECT * FROM chat_approvals WHERE thread_id = ? " + ("AND state = '대기' " if only_waiting else "") + "ORDER BY id", (tid,))
    for r in rows:
        r["input"] = _j(r["input"])
    return rows


def decide_approval(aid: int, allow: bool, reason: Optional[str] = None) -> dict:
    a = get_approval(aid)
    if a["state"] != "대기":
        raise ChatError(f"이미 '{a['state']}' 로 끝난 요청입니다.")
    reason = (reason or "").strip() or None
    _x("UPDATE chat_approvals SET state = ?, reason = ?, decided_at = datetime('now', 'localtime') WHERE id = ?",
       ("허락" if allow else "거절", reason, aid))
    add_message(a["thread_id"], "system", f"{'허락함' if allow else '거절함'} — {a['summary'] or a['tool']}" + (f" (이유: {reason})" if reason else ""),
                a["run_id"], meta={"approval": aid})
    return get_approval(aid)


# ---------------------------------------------------------------- Cowork 우편함

def add_mailbox(tid: Optional[int], request: str, created_by: str) -> dict:
    request = (request or "").strip()
    if len(request) < 5:
        raise ChatError("무엇을 조사할지 적어 주세요.")
    if tid is not None:
        get_thread(tid)
    bid = _x("INSERT INTO chat_mailbox (thread_id, request, created_by) VALUES (?, ?, ?)", (tid, request, created_by))
    if tid is not None:
        add_message(tid, "system", f"Cowork 우편함에 넣음 (#{bid}) — 정기 작업이 한 시간 안에 이 대화에 답을 답니다.\n\n> {request[:400]}",
                    meta={"mailbox": bid})
    return get_mailbox(bid)


def get_mailbox(bid: int) -> dict:
    r = _q("SELECT * FROM chat_mailbox WHERE id = ?", (bid,))
    if not r:
        raise ChatError(f"우편함 #{bid} 가 없습니다.")
    r[0]["sources"] = _j(r[0]["sources"]) or []
    return r[0]


def list_mailbox(state: Optional[str] = None, limit: int = 30) -> list[dict]:
    rows = _q("SELECT * FROM chat_mailbox " + ("WHERE state = ? " if state else "") + "ORDER BY id DESC LIMIT ?",
              ((state, limit) if state else (limit,)))
    for r in rows:
        r["sources"] = _j(r["sources"]) or []
    return rows


def mailbox_plan(limit: int = 3) -> dict:
    """Cowork 정기 작업이 처리할 차례: 대기(오래된 것부터) + 오래 '처리 중'으로 남은 것. 대화 맥락(최근 메시지)을 함께."""
    rows = _q("SELECT * FROM chat_mailbox WHERE state = '대기' OR (state = '처리 중' AND created_at < datetime('now', 'localtime', '-3 hours')) "
              "ORDER BY id LIMIT ?", (limit,))
    out = []
    for r in rows:
        ctx = recent_messages(r["thread_id"], 10) if r["thread_id"] else []
        out.append({"id": r["id"], "thread_id": r["thread_id"], "request": r["request"], "created_at": r["created_at"],
                    "context": [{"role": m["role"], "body": m["body"][:1500]} for m in ctx]})
    waiting = _q("SELECT COUNT(*) AS n FROM chat_mailbox WHERE state = '대기'")[0]["n"]
    return {"items": out, "waiting_total": waiting}


def claim_mailbox(bid: int) -> dict:
    b = get_mailbox(bid)
    if b["state"] in ("답함", "취소"):
        raise ChatError(f"우편함 #{bid} 는 이미 '{b['state']}' 입니다.")
    _x("UPDATE chat_mailbox SET state = '처리 중' WHERE id = ?", (bid,))
    return get_mailbox(bid)


def answer_mailbox(bid: int, answer: str, sources: Optional[list] = None) -> dict:
    b = get_mailbox(bid)
    auto = b["state"] == "답함" and (b.get("answer") or "").startswith("(자동)")   # v28: 심층 분석 완성 때 서버가 단 자동 답 → Cowork 의 답으로 바꿔 씀
    if b["state"] in ("답함", "취소") and not auto:
        raise ChatError(f"우편함 #{bid} 는 이미 '{b['state']}' 입니다.")
    answer = (answer or "").strip()
    if len(answer) < 20:
        raise ChatError("답이 너무 짧습니다.")
    src = [s for s in (sources or []) if isinstance(s, dict) and (s.get("url") or s.get("title"))][:30]
    _x("UPDATE chat_mailbox SET state = '답함', answer = ?, sources = ?, answered_at = datetime('now', 'localtime') WHERE id = ?",
       (answer, json.dumps(src, ensure_ascii=False), bid))
    if b["thread_id"]:
        add_message(b["thread_id"], "cowork", answer, meta={"mailbox": bid, "sources": src, "request": b["request"][:300]})
    return get_mailbox(bid)


def cancel_mailbox(bid: int) -> dict:
    b = get_mailbox(bid)
    if b["state"] == "답함":
        raise ChatError("이미 답한 것은 취소할 수 없습니다.")
    _x("UPDATE chat_mailbox SET state = '취소' WHERE id = ?", (bid,))
    return get_mailbox(bid)
