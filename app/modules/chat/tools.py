"""다른 회사 모델이 orchestra 자료를 읽고 쓰는 다리 (스키마 v19).

Claude 가 쓰는 orchestra-memory MCP 도구(app/mcp_server.py)를 같은 프로세스 안에서 그대로 부른다 — 규칙(판단 필수·후보만·결정 금지)이 똑같다.
- 자주 쓰는 도구(CORE)는 모델에게 바로 보여 주고, 나머지 70여 개는 orchestra_find_tools 로 찾아 orchestra_call 로 부른다
  (도구 설명을 모두 보내면 한 번에 2만 토큰이 넘어 비싸다).
- 부르는 동안 authors.acting(이름표) 로 감싸, 쓴 것마다 그 모델의 이름표(ai:회사/모델)가 남는다.
- 쓰기 도구는 ai_writes 에 누가·무엇을·결과를 남긴다 (화면 '다른 모델이 쓴 것').
- 막는 도구(DENY): 업데이트 적용·Cowork 우편함 처리·결정 기록·대량 수집, 그리고 초고·문체 장부(Claude 의 매일 작업과 병철 문체 학습 몫).
"""
from __future__ import annotations

import asyncio
import contextvars
import json
import threading
from typing import Any, Optional

from app.core import authors
from app.core.db import get_conn

CORE = ["search_notes", "add_note", "judgment_plan", "judgment_chain", "record_judgment", "list_edges", "company_relations",
        "company_reports", "list_market_views", "add_market_view", "list_problems", "search_references",
        "list_saved_combinations", "get_dossier", "fetch_web_text", "add_youtube_video", "search_youtube_notes", "get_youtube_note",
        "filmpost_rules", "list_filmposts", "get_filmpost", "start_filmpost", "save_filmpost_part", "check_quote", "ask_filmpost", "answer_filmpost",
        "get_evidence_by_ticker", "get_pipeline_health",   # v60: 근거 카드 (읽기만)
        "query_ackman_corpus", "run_ackman_analysis"]      # v65: 에크먼 렌즈 — 드롭다운의 모든 모델(Gemini 4 포함)이 바로 부름
DENY = {
    "apply_update": "코드 적용(커밋·서버 재시작)은 병철이 화면 버튼으로만 합니다.",
    "mailbox_plan": "Cowork 정기 작업 전용 도구입니다.",
    "claim_mailbox": "Cowork 정기 작업 전용 도구입니다.",
    "answer_mailbox": "Cowork 정기 작업 전용 도구입니다.",
    "record_my_decision": "결정은 병철만 화면에서 내립니다.",
    "instagram_collect_now": "인스타그램 수집은 정해진 주기 작업만 합니다 (API 한도).",
    "fetch_meta_links": "파일 내려받기는 수집 작업만 합니다.",
    "import_reference_inbox": "대량 가져오기는 수집 작업만 합니다.",
    "import_reference_json": "대량 가져오기는 수집 작업만 합니다.",
    "refresh_finance": "금융 자료 새로 받기는 서버가 정해진 시각에 합니다 (API 한도).",
    "save_draft": "초고는 Claude 의 매일 작업이 씁니다 (병철 문체 학습이 Claude 판 ↔ 병철 판 비교라서).",
    "add_style_rule": "문체 장부는 Claude 의 초고 작업이 정리합니다.",
    "reinforce_style_rule": "문체 장부는 Claude 의 초고 작업이 정리합니다.",
    "mark_style_reviewed": "문체 장부는 Claude 의 초고 작업이 정리합니다.",
}
WRITE_PREFIX = ("add_", "save_", "record_", "propose_", "set_", "update_", "describe_", "index_", "merge_", "log_", "amend_",
                "mark_", "reinforce_", "start_", "finish_", "queue_", "verify_")
RESULT_MAX = 12000
_CAT: dict[str, dict] = {}
_LOCK = threading.Lock()


def _run(coro):
    """코루틴을 이 스레드에서 끝까지 (대화 엔진 스레드에는 돌고 있는 이벤트 루프가 없다)."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    # 혹시 루프 안에서 불리면 따로 스레드에서 (이름표가 따라가도록 context 를 복사)
    box: dict = {}
    ctx = contextvars.copy_context()

    def go():
        try:
            box["v"] = ctx.run(asyncio.run, coro)
        except BaseException as e:   # noqa: BLE001
            box["e"] = e
    t = threading.Thread(target=go)
    t.start()
    t.join()
    if "e" in box:
        raise box["e"]
    return box["v"]


def _mcp():
    from app import mcp_server
    return mcp_server


def catalog() -> dict[str, dict]:
    with _LOCK:
        if not _CAT:
            for t in _run(_mcp().mcp.list_tools()):
                schema = getattr(t, "input_schema", None) or getattr(t, "inputSchema", None) or {"type": "object", "properties": {}}
                _CAT[t.name] = {"description": (t.description or "").strip(), "schema": schema}
        return _CAT


def _deref(node: Any, defs: dict, depth: int = 0) -> Any:
    if depth > 12:
        return node
    if isinstance(node, dict):
        if "$ref" in node:
            name = node["$ref"].split("/")[-1]
            base = dict(defs.get(name, {}))
            extra = {k: v for k, v in node.items() if k != "$ref"}
            return _deref({**base, **extra}, defs, depth + 1)
        out = {}
        for k, v in node.items():
            if k in ("$defs", "definitions", "title"):
                continue
            if k == "default" and v is None:
                continue
            out[k] = _deref(v, defs, depth + 1)
        any_of = out.get("anyOf")
        if isinstance(any_of, list):   # Optional[X] → X (비우면 안 보내면 됨 — 일부 모델은 null 섞인 anyOf 를 못 읽음)
            non_null = [a for a in any_of if not (isinstance(a, dict) and a.get("type") == "null")]
            if len(non_null) == 1 and len(non_null) < len(any_of):
                rest = {k: v for k, v in out.items() if k != "anyOf"}
                return {**non_null[0], **rest}
        return out
    if isinstance(node, list):
        return [_deref(x, defs, depth + 1) for x in node]
    return node


def clean_schema(schema: dict) -> dict:
    s = _deref(schema, schema.get("$defs") or schema.get("definitions") or {})
    s.setdefault("type", "object")
    s.setdefault("properties", {})
    return s


def allowed(name: str) -> bool:
    return name in catalog() and name not in DENY


def is_write(name: str) -> bool:
    return name.startswith(WRITE_PREFIX)


def _summary(desc: str) -> str:
    first = desc.strip().split("\n")[0]
    return first[:160]


def spec(name: str) -> dict:
    c = catalog()[name]
    return {"type": "function", "function": {"name": name, "description": c["description"][:1500], "parameters": clean_schema(c["schema"])}}


META = [
    {"type": "function", "function": {
        "name": "orchestra_find_tools",
        "description": ("orchestra 도구 찾기. 바로 보이는 도구 말고도 70여 개가 더 있다 (금융: company_quarters·macro_lead_lag·sector_strength·"
                        "dossier_facts·edge_research_plan·pair_review_plan·propose_relation_review / 레퍼런스: list_references·view_theme·"
                        "list_themes·reading_plan·save_reading·add_insight_link·save_combination / 문제: add_problem_candidate·set_insurability / "
                        "판단: amend_judgment 등). query 로 찾으면 이름·한 줄 설명 목록, name 을 주면 그 도구의 전체 설명과 인자(parameters)를 준다."),
        "parameters": {"type": "object", "properties": {
            "query": {"type": "string", "description": "찾을 말 (예: '분기 실적', '관계 7칸', '글 저장'). 비우면 전체 목록"},
            "name": {"type": "string", "description": "정확한 도구 이름 — 주면 그 도구의 인자 설명을 준다"}}}}},
    {"type": "function", "function": {
        "name": "orchestra_call",
        "description": "orchestra_find_tools 로 찾은 도구를 부른다. 인자는 그 도구의 parameters 대로 arguments 에 넣는다.",
        "parameters": {"type": "object", "properties": {
            "name": {"type": "string", "description": "도구 이름"},
            "arguments": {"type": "object", "description": "도구 인자 (JSON 객체)"}}, "required": ["name"]}}},
]


def openai_tools() -> list[dict]:
    cat = catalog()
    return [spec(n) for n in CORE if n in cat and n not in DENY] + META


def find_tools(query: Optional[str] = None, name: Optional[str] = None) -> Any:
    cat = catalog()
    if name:
        if name not in cat:
            return {"error": f"'{name}' 라는 도구는 없습니다."}
        if name in DENY:
            return {"error": f"'{name}' 은 쓸 수 없습니다: {DENY[name]}"}
        s = spec(name)["function"]
        return {"name": name, "description": cat[name]["description"], "parameters": s["parameters"], "writes": is_write(name)}
    words = [w for w in (query or "").lower().split() if w]
    rows = []
    for n, c in cat.items():
        if n in DENY:
            continue
        hay = f"{n} {c['description']}".lower()
        if words and not any(w in hay for w in words):
            continue
        rows.append({"name": n, "summary": _summary(c["description"]), "writes": is_write(n), "direct": n in CORE})
    return {"tools": rows[:60], "how": "인자가 궁금하면 orchestra_find_tools(name=...) → orchestra_call(name, arguments)."}


def _text(res: Any) -> str:
    content = getattr(res, "content", None)
    parts = []
    if isinstance(content, list):
        for c in content:
            t = getattr(c, "text", None)
            if t:
                parts.append(t)
    if not parts:
        sc = getattr(res, "structured_content", None) or getattr(res, "structuredContent", None)
        if sc is not None:
            parts.append(json.dumps(sc, ensure_ascii=False, default=str))
        elif isinstance(res, (dict, list, str)):
            parts.append(res if isinstance(res, str) else json.dumps(res, ensure_ascii=False, default=str))
    return "\n".join(parts)


def _record(thread_id, run_id, who, tool, args, result, ok) -> None:
    conn = get_conn()
    try:
        with conn:
            conn.execute("INSERT INTO ai_writes (thread_id, run_id, who, tool, args, result, ok) VALUES (?, ?, ?, ?, ?, ?, ?)",
                         (thread_id, run_id, who, tool, json.dumps(args, ensure_ascii=False, default=str)[:4000], (result or "")[:2000], 1 if ok else 0))
    finally:
        conn.close()


def execute(name: str, args: Any, who: str, thread_id: Optional[int] = None, run_id: Optional[int] = None) -> tuple[str, bool, str]:
    """도구 하나 실행 → (모델에게 돌려줄 글, 성공 여부, 실제로 부른 도구 이름)."""
    if not isinstance(args, dict):
        args = {}
    if name == "orchestra_find_tools":
        return json.dumps(find_tools(args.get("query"), args.get("name")), ensure_ascii=False)[:RESULT_MAX], True, name
    if name == "orchestra_call":
        inner = args.get("name") or ""
        inner_args = args.get("arguments")
        if isinstance(inner_args, str):
            try:
                inner_args = json.loads(inner_args or "{}")
            except ValueError:
                return "arguments 는 JSON 객체여야 합니다.", False, inner
        return execute(inner, inner_args or {}, who, thread_id, run_id)
    cat = catalog()
    if name not in cat:
        return f"'{name}' 라는 도구는 없습니다 — orchestra_find_tools 로 찾아보세요.", False, name
    if name in DENY:
        return f"이 도구는 쓸 수 없습니다: {DENY[name]}", False, name
    from mcp.server.mcpserver.exceptions import ToolError
    ok = True
    try:
        with authors.acting(who):
            res = _run(_mcp().mcp.call_tool(name, args))
        text = _text(res)
        if getattr(res, "is_error", False) or getattr(res, "isError", False):
            ok = False
    except ToolError as e:
        text, ok = f"오류: {e}", False
    except Exception as e:   # noqa: BLE001 — 모델에게 알려 다시 시도하게
        text, ok = f"오류: {type(e).__name__}: {e}", False
    if len(text) > RESULT_MAX:
        text = text[:RESULT_MAX] + f"\n…(결과가 길어 {RESULT_MAX:,}자까지만 — limit 를 줄이거나 조건을 좁혀 다시 부르세요)"
    if is_write(name):
        _record(thread_id, run_id, who, name, args, text, ok)
    return text, ok, name


def writes(who: Optional[str] = None, thread_id: Optional[int] = None, limit: int = 100) -> list[dict]:
    where, params = [], []
    if who:
        where.append("who = ?")
        params.append(who)
    if thread_id:
        where.append("thread_id = ?")
        params.append(thread_id)
    conn = get_conn()
    try:
        rows = conn.execute("SELECT * FROM ai_writes" + (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY id DESC LIMIT ?",
                            (*params, limit)).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()
