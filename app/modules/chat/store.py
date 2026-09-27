"""대화창 저장 (스키마 v17): 대화·메시지·한 번의 답(run)·허락 기다림·Cowork 우편함."""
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
    return r[0]


def create_thread(title: Optional[str] = None, model: Optional[str] = None) -> dict:
    tid = _x("INSERT INTO chat_threads (title, model) VALUES (?, ?)", ((title or "새 대화").strip()[:80] or "새 대화", model or None))
    return get_thread(tid)


def update_thread(tid: int, **f) -> dict:
    get_thread(tid)
    sets, vals = [], []
    for k in ("title", "session_id", "model", "archived"):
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


def start_run(tid: int) -> int:
    return _x("INSERT INTO chat_runs (thread_id) VALUES (?)", (tid,))


def finish_run(run_id: int, state: str, error: Optional[str] = None, result: Optional[dict] = None) -> None:
    _x("UPDATE chat_runs SET state = ?, error = ?, result = ?, finished_at = datetime('now', 'localtime') WHERE id = ?",
       (state, error, json.dumps(result, ensure_ascii=False, default=str) if result else None, run_id))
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

def add_approval(run_id: int, tid: int, tool: str, inp: dict, summary: str) -> int:
    return _x("INSERT INTO chat_approvals (run_id, thread_id, tool, input, summary) VALUES (?, ?, ?, ?, ?)",
              (run_id, tid, tool, json.dumps(inp, ensure_ascii=False, default=str)[:60000], summary))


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
    if b["state"] in ("답함", "취소"):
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
