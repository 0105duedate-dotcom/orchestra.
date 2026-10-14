"""레퍼런스로 쓰는 초고와, 병철이 고친 글에서 배우는 문체 장부.

흐름 (하루 한 편):
  1) Claude 가 조합(글감) 하나로 에세이·칼럼 초고(2,000~3,000자)를 쓰고, 그것을 인스타 게시물(카드 5~10장 + 캡션)로 다시 엮는다.
     → 글 두 편(ref_pieces: 에세이, 인스타). 인스타 판은 parent_id 로 에세이를 가리킨다.
  2) 병철이 화면에서 두 글을 직접 고치고(병철 판), 고르고 싶은 부분에 메모를 단다(ref_piece_comments).
     '메모대로 다시 써 줘'를 누르면 다음 작업 때 Claude 가 새 판을 쓴다.
  3) Claude 는 병철 판을 바로 앞 Claude 판과 비교(style.compare)하고, 메모와 함께 읽어 문체 규칙을 장부(ref_style_rules)에 적는다.
  4) 다음 초고를 쓰기 전에 style_profile() 로 장부·숫자·자주 바꾼 말·예시를 읽는다.
판(version)은 Claude 판과 병철 판이 번갈아 쌓인다. 병철 판은 Claude 가 정리하기 전까지 한 줄을 고쳐 쓴다(저장할 때마다 줄이 늘지 않게).
"""
import json
from collections import Counter
from typing import Optional

from app.core import authors
from app.core.db import PIECE_FORMS, get_conn
from app.modules.reference import style, themes

RULE_CATEGORIES = ("어휘", "문장 길이", "끝맺음", "접속·흐름", "구성", "도입·마무리", "태도·목소리", "인용·예시", "형식", "기타")
FORM_GUIDE = {
    "에세이": "에세이·칼럼 한 편, 2,000~3,000자. 제목 한 줄. 조합의 구성품(영화·철학·음악·책)을 글감으로 엮되 요약을 나열하지 않고 "
            "하나의 물음을 따라 생각을 밀고 간다. 인용은 한 대목 300자 이하, 출처(작품·필자)를 밝힌다.",
    "인스타": "에세이를 인스타그램 게시물로 다시 엮는다: 카드 5~10장, 카드마다 1~3문장(한 장에 80자 안팎). 카드 사이는 '---' 한 줄로 나누고, "
            "마지막에 '캡션:' 으로 시작하는 캡션(3~6문장)과 해시태그 3~8개. 첫 카드는 멈춰 서게 만드는 한 문장.",
}


class DraftError(ValueError):
    pass


def _clean(s: Optional[str]) -> Optional[str]:
    s = (s or "").strip()
    return s or None


def _q(sql: str, params=()) -> list[dict]:
    conn = get_conn()
    try:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]
    finally:
        conn.close()


def _exec(sql: str, params=()) -> int:
    conn = get_conn()
    try:
        with conn:
            return conn.execute(sql, params).lastrowid
    finally:
        conn.close()


# ---------------------------------------------------------------- 글 (piece)

def _piece_row(pid: int) -> dict:
    r = _q("SELECT * FROM ref_pieces WHERE id = ?", (pid,))
    if not r:
        raise DraftError(f"id={pid} 인 글이 없습니다.")
    return r[0]


def _versions(pid: int) -> list[dict]:
    return _q("SELECT * FROM ref_piece_versions WHERE piece_id = ? ORDER BY n", (pid,))


def _pair(versions: list[dict]) -> tuple[Optional[dict], Optional[dict]]:
    """비교할 두 판: 가장 최근 병철 판과, 그 바로 앞의 Claude 판. 병철 판이 없으면 (마지막 Claude 판, None)."""
    last_b = next((v for v in reversed(versions) if v["author"] == "byeong"), None)
    if not last_b:
        last_c = next((v for v in reversed(versions) if v["author"] != "byeong"), None)
        return last_c, None
    base = next((v for v in reversed(versions) if v["author"] != "byeong" and v["n"] < last_b["n"]), None)
    return base, last_b


def _brief_piece(p: dict) -> dict:
    vs = _versions(p["id"])
    base, mine = _pair(vs)
    last = vs[-1] if vs else None
    comments = _q("SELECT status, COUNT(*) AS n FROM ref_piece_comments WHERE piece_id = ? GROUP BY status", (p["id"],))
    cm = {r["status"]: r["n"] for r in comments}
    out = {**p, "versions": len(vs), "last_author": last["author"] if last else None,
           "last_at": last["updated_at"] if last else None, "chars": style.metrics(last["body"])["chars"] if last else 0,
           "excerpt": (last["body"][:140] if last else None), "open_comments": cm.get("열림", 0),
           "comments": sum(cm.values()), "edit_ratio": None, "reviewed": None}
    if base and mine:
        out["edit_ratio"] = style.compare(base["body"], mine["body"])["summary"]["edit_ratio"]
        out["reviewed"] = bool(mine["reviewed_at"])
    if p.get("combo_id"):
        c = _q("SELECT title FROM ref_combos WHERE id = ?", (p["combo_id"],))
        out["combo_title"] = c[0]["title"] if c else None
    out["children"] = [r["id"] for r in _q("SELECT id FROM ref_pieces WHERE parent_id = ? ORDER BY id", (p["id"],))]
    return out


def list_pieces(status: Optional[str] = None, form: Optional[str] = None, limit: int = 100) -> list[dict]:
    where, params = [], []
    if status:
        where.append("status = ?")
        params.append(status)
    if form:
        where.append("form = ?")
        params.append(form)
    rows = _q("SELECT * FROM ref_pieces" + (" WHERE " + " AND ".join(where) if where else "")
              + " ORDER BY id DESC LIMIT ?", (*params, max(1, min(limit, 500))))
    return [_brief_piece(p) for p in rows]


def get_piece(pid: int, with_compare: bool = True) -> dict:
    p = _piece_row(pid)
    vs = _versions(pid)
    out = _brief_piece(p)
    out["version_list"] = vs
    out["comment_list"] = _q("SELECT * FROM ref_piece_comments WHERE piece_id = ? ORDER BY id", (pid,))
    out["parent"] = _brief_piece(_piece_row(p["parent_id"])) if p.get("parent_id") else None
    out["child_list"] = [_brief_piece(_piece_row(c)) for c in out["children"]]
    base, mine = _pair(vs)
    out["base_version"], out["mine_version"] = base, mine
    out["compare"] = style.compare(base["body"], mine["body"]) if (with_compare and base and mine) else None
    return out


def request_draft(combo_id: int, note: Optional[str] = None, created_by: str = "byeong") -> dict:
    """병철이 조합 카드에서 '초고 요청' — 빈 글(상태 '요청')을 만들어 두면 다음 작업 때 Claude 가 채운다."""
    c = themes.get_combo(combo_id)
    have = _q("SELECT id, status FROM ref_pieces WHERE combo_id = ? AND form = '에세이' AND status != '보관'", (combo_id,))
    if have:
        raise DraftError(f"이 조합으로 쓴 글이 이미 있습니다 (#{have[0]['id']}, {have[0]['status']}). 다시 쓰게 하려면 그 글에서 '다시 써 줘'.")
    pid = _exec("INSERT INTO ref_pieces (combo_id, form, title, status, request_note, created_by) VALUES (?, '에세이', ?, '요청', ?, ?)",
                (combo_id, c["title"], _clean(note), created_by))
    return get_piece(pid, with_compare=False)


def save_claude_version(body: str, form: str, title: str, combo_id: Optional[int] = None, piece_id: Optional[int] = None,
                        parent_id: Optional[int] = None, note: Optional[str] = None, author: str = "claude",
                        standalone: bool = False, ai_redo: bool = False) -> dict:
    """AI 가 쓴 판을 저장한다 (author = 'claude' 또는 v21 무료 모델 'ai:회사/모델').
    - piece_id 없이: 새 글 (에세이면 combo_id, 인스타면 parent_id=에세이 id 를 준다)
    - piece_id 와 함께: '요청' 상태이거나 병철이 '다시 써 줘'를 누른 글에만 새 판을 더한다 (병철이 고치는 중인 글을 덮지 않는다)."""
    body, title = (body or "").strip(), _clean(title)
    if not authors.is_ai(author):
        raise DraftError(f"AI 판의 작성자가 올바르지 않음: {author}")
    if form not in PIECE_FORMS:
        raise DraftError(f"형태는 {PIECE_FORMS} 중 하나")
    if len(body) < 200:
        raise DraftError("본문이 너무 짧습니다 (200자 이상).")
    if form == "인스타" and not style.SLIDE_SEP.search(body):
        raise DraftError("인스타 판은 카드 사이를 '---' 한 줄로 나눠 주세요.")
    conn = get_conn()
    try:
        with conn:
            if piece_id:
                p = conn.execute("SELECT * FROM ref_pieces WHERE id = ?", (piece_id,)).fetchone()
                if not p:
                    raise DraftError(f"id={piece_id} 인 글이 없습니다.")
                last = conn.execute("SELECT author FROM ref_piece_versions WHERE piece_id = ? ORDER BY n DESC LIMIT 1", (piece_id,)).fetchone()
                untouched = p["status"] == "초고" and last is not None and authors.is_ai(last["author"])
                # ai_redo(v30.9.6 영화 게시물을 앞 단계부터 다시): 병철이 아직 손대지 않은 AI 초고에는 새 판을 더해도 됨 — 병철 판·고치는 중인 글은 그대로
                if p["status"] != "요청" and not p["rewrite_requested"] and not (ai_redo and untouched):
                    raise DraftError(f"#{piece_id} 는 '{p['status']}' 상태입니다. 병철이 '다시 써 줘'를 누른 글에만 새 판을 씁니다.")
                if p["form"] != form:
                    raise DraftError(f"#{piece_id} 는 {p['form']} 입니다.")
                n = (conn.execute("SELECT MAX(n) FROM ref_piece_versions WHERE piece_id = ?", (piece_id,)).fetchone()[0] or 0) + 1
                conn.execute("INSERT INTO ref_piece_versions (piece_id, n, author, body, note) VALUES (?, ?, ?, ?, ?)",
                             (piece_id, n, author, body, _clean(note)))
                conn.execute("UPDATE ref_pieces SET status = '초고', rewrite_requested = 0, title = COALESCE(?, title), "
                             "updated_at = datetime('now', 'localtime') WHERE id = ?", (title, piece_id))
                # 다시 쓰기 전에 달린 열린 메모는 이번 판에 반영한 것으로
                conn.execute("UPDATE ref_piece_comments SET status = '반영' WHERE piece_id = ? AND status = '열림'", (piece_id,))
                pid = piece_id
            else:
                if not title:
                    raise DraftError("제목이 필요합니다.")
                if form == "인스타" and standalone and not parent_id:
                    pass   # v30 영화 게시물: 에세이 없이 카드 게시물만 (filmpost)
                elif form == "인스타":
                    if not parent_id:
                        raise DraftError("인스타 판은 parent_id(원래 에세이 id)가 필요합니다.")
                    par = conn.execute("SELECT * FROM ref_pieces WHERE id = ?", (parent_id,)).fetchone()
                    if not par or par["form"] != "에세이":
                        raise DraftError(f"#{parent_id} 는 에세이가 아닙니다.")
                    combo_id = combo_id or par["combo_id"]
                    kid = conn.execute("SELECT id FROM ref_pieces WHERE parent_id = ? AND form = '인스타' AND status != '보관'",
                                       (parent_id,)).fetchone()
                    if kid:
                        raise DraftError(f"#{parent_id} 의 인스타 판(#{kid['id']})이 이미 있습니다. 병철이 '다시 써 줘'를 누르면 piece_id 로 새 판을 씁니다.")
                elif combo_id:
                    themes.get_combo(combo_id)   # 없으면 오류
                    req = conn.execute("SELECT id FROM ref_pieces WHERE combo_id = ? AND form = '에세이' AND status = '요청'",
                                       (combo_id,)).fetchone()
                    if req:   # 병철이 요청해 둔 빈 글이 있으면 거기에 채운다
                        return save_claude_version(body, form, title, piece_id=req["id"], note=note, author=author)
                pid = conn.execute("INSERT INTO ref_pieces (combo_id, parent_id, form, title, status, created_by) "
                                   "VALUES (?, ?, ?, ?, '초고', ?)",
                                   (combo_id, parent_id if form == "인스타" else None, form, title, author)).lastrowid
                conn.execute("INSERT INTO ref_piece_versions (piece_id, n, author, body, note) VALUES (?, 1, ?, ?, ?)",
                             (pid, author, body, _clean(note)))
    finally:
        conn.close()
    return get_piece(pid, with_compare=False)


def save_mine(pid: int, body: str, note: Optional[str] = None) -> dict:
    """병철이 고친 글 저장. 마지막 판이 아직 정리 안 된 병철 판이면 그 줄을 고쳐 쓰고, 아니면 새 병철 판."""
    body = (body or "").strip()
    if not body:
        raise DraftError("본문이 비어 있습니다.")
    p = _piece_row(pid)
    vs = _versions(pid)
    if not vs:
        raise DraftError("아직 Claude 초고가 없습니다.")
    last = vs[-1]
    conn = get_conn()
    try:
        with conn:
            if last["author"] == "byeong" and not last["reviewed_at"]:
                conn.execute("UPDATE ref_piece_versions SET body = ?, note = COALESCE(?, note), updated_at = datetime('now', 'localtime') "
                             "WHERE id = ?", (body, _clean(note), last["id"]))
            else:
                conn.execute("INSERT INTO ref_piece_versions (piece_id, n, author, body, note) VALUES (?, ?, 'byeong', ?, ?)",
                             (pid, last["n"] + 1, body, _clean(note)))
            status = p["status"] if p["status"] in ("다 고침",) else "고치는 중"
            conn.execute("UPDATE ref_pieces SET status = ?, updated_at = datetime('now', 'localtime') WHERE id = ?", (status, pid))
    finally:
        conn.close()
    return get_piece(pid)


def set_status(pid: int, status: str) -> dict:
    """병철이 화면에서: 다 고침 / 보관 / 고치는 중(다시 열기)."""
    if status not in ("다 고침", "보관", "고치는 중", "초고"):
        raise DraftError("상태는 다 고침 · 보관 · 고치는 중 중 하나")
    if status == "다 고침" and not any(v["author"] == "byeong" for v in _versions(pid)):
        raise DraftError("아직 고친 판이 없습니다. 고친 뒤 저장하고 '다 고침'을 눌러 주세요.")
    _piece_row(pid)
    _exec("UPDATE ref_pieces SET status = ?, updated_at = datetime('now', 'localtime') WHERE id = ?", (status, pid))
    out = get_piece(pid)
    if status == "다 고침":   # v21: 다 고친 글은 워드 파일로도 (orchestra → 파일, 한쪽으로만)
        try:
            out["docx"] = export_docx(pid)
        except Exception as e:   # noqa: BLE001 — 파일 저장 실패가 상태 바꾸기를 막지 않게
            out["docx"] = {"error": f"{type(e).__name__}: {e}"}
    return out


# ---------------------------------------------------------------- 워드 파일 (v21)

def docx_dir():
    import os
    from pathlib import Path
    from app.core.db import ROOT_DIR
    from app.modules.reference import essays
    d = (os.environ.get("ORCHESTRA_DOCX_DIR") or essays.config().get("docx_dir") or "").strip()
    return Path(d) if d else Path(ROOT_DIR) / "글모음"


def export_docx(pid: int) -> dict:
    """병철이 고친 마지막 판을 .docx 로 (없으면 마지막 판). C:\orchestra\글모음\날짜_제목_#id.docx — 같은 글은 덮어씀."""
    import re as _re
    from datetime import date
    from docx import Document
    from docx.shared import Pt
    p = _piece_row(pid)
    vs = _versions(pid)
    if not vs:
        raise DraftError("아직 판이 없습니다.")
    mine = next((v for v in reversed(vs) if v["author"] == "byeong"), None)
    v = mine or vs[-1]
    base = next((b for b in reversed(vs) if b["author"] != "byeong" and b["n"] < v["n"]), None) if mine else v
    doc = Document()
    st = doc.styles["Normal"]
    st.font.name = "맑은 고딕"
    st.font.size = Pt(11)
    doc.add_heading(p["title"], level=1)
    for para in _re.split(r"\n\s*\n", v["body"].strip()):
        if para.strip() == "---":
            doc.add_paragraph("")
            continue
        doc.add_paragraph(para.strip())
    meta = doc.add_paragraph()
    run = meta.add_run(f"\n{p['form']} · 초고 {authors.label(base['author']) if base else '?'} · "
                       f"{'병철이 고침' if mine else '고치기 전'} · {v['updated_at'][:10]} · orchestra #{pid}")
    run.font.size = Pt(8)
    if p.get("combo_id"):
        links = _q("SELECT r.title, r.permalink FROM ref_combo_items ci JOIN refs r ON r.id = ci.ref_id "
                   "WHERE ci.combo_id = ? AND r.permalink IS NOT NULL ORDER BY ci.sort", (p["combo_id"],))
        if links:
            src = doc.add_paragraph()
            r2 = src.add_run("참고한 글: " + " / ".join(f"{x['title']} ({x['permalink']})" for x in links))
            r2.font.size = Pt(8)
    folder = docx_dir()
    folder.mkdir(parents=True, exist_ok=True)
    safe = _re.sub(r'[\\/:*?"<>|\r\n]+', " ", p["title"]).strip()[:60] or "글"
    for old in folder.glob(f"*_#{pid}.docx"):   # 같은 글의 예전 파일은 지움(제목이 바뀌었을 수 있음)
        try:
            old.unlink()
        except OSError:
            pass
    path = folder / f"{date.today():%Y-%m-%d}_{safe}_#{pid}.docx"
    doc.save(str(path))
    return {"path": str(path), "version": v["n"], "by_byeong": bool(mine)}


def request_rewrite(pid: int, note: Optional[str] = None) -> dict:
    """'메모대로 다시 써 줘' — 다음 작업 때 Claude 가 병철 판·메모를 반영한 새 판을 쓴다."""
    p = _piece_row(pid)
    if p["status"] == "요청":
        raise DraftError("아직 첫 초고를 기다리는 글입니다.")
    if note:
        add_comment(pid, note, None, None, "byeong")
    if not _q("SELECT 1 FROM ref_piece_comments WHERE piece_id = ? AND status = '열림'", (pid,)) and \
            _versions(pid)[-1]["author"] != "byeong":
        raise DraftError("무엇을 바꿀지 메모를 하나 이상 달거나, 직접 고쳐 저장한 뒤 눌러 주세요.")
    _exec("UPDATE ref_pieces SET rewrite_requested = 1, updated_at = datetime('now', 'localtime') WHERE id = ?", (pid,))
    return get_piece(pid)


def delete_piece(pid: int) -> None:
    _exec("DELETE FROM ref_pieces WHERE id = ?", (pid,))


# ---------------------------------------------------------------- 메모

def add_comment(pid: int, comment: str, quote: Optional[str] = None, version_id: Optional[int] = None,
                created_by: str = "byeong") -> dict:
    comment = _clean(comment)
    if not comment:
        raise DraftError("메모가 비어 있습니다.")
    _piece_row(pid)
    quote = _clean(quote)
    if quote and len(quote) > 1500:
        quote = quote[:1500]
    if version_id is None:
        vs = _versions(pid)
        version_id = vs[-1]["id"] if vs else None
    cid = _exec("INSERT INTO ref_piece_comments (piece_id, version_id, quote, comment, created_by) VALUES (?, ?, ?, ?, ?)",
                (pid, version_id, quote, comment, created_by))
    return _q("SELECT * FROM ref_piece_comments WHERE id = ?", (cid,))[0]


def set_comment_status(cid: int, status: str) -> dict:
    if status not in ("열림", "반영", "닫힘"):
        raise DraftError("메모 상태는 열림 · 반영 · 닫힘")
    _exec("UPDATE ref_piece_comments SET status = ? WHERE id = ?", (status, cid))
    r = _q("SELECT * FROM ref_piece_comments WHERE id = ?", (cid,))
    if not r:
        raise DraftError(f"id={cid} 인 메모가 없습니다.")
    return r[0]


def delete_comment(cid: int) -> None:
    _exec("DELETE FROM ref_piece_comments WHERE id = ?", (cid,))


# ---------------------------------------------------------------- 문체 장부

def _rule_out(r: dict) -> dict:
    r = dict(r)
    try:
        r["examples"] = json.loads(r["examples"] or "[]")
    except ValueError:
        r["examples"] = []
    return r


def list_rules(form: Optional[str] = None, status: Optional[str] = None) -> list[dict]:
    where, params = [], []
    if form:
        where.append("(form = ? OR form IS NULL)")
        params.append(form)
    if status:
        where.append("status = ?")
        params.append(status)
    rows = _q("SELECT * FROM ref_style_rules" + (" WHERE " + " AND ".join(where) if where else "")
              + " ORDER BY status = '꺼짐', evidence DESC, id", tuple(params))
    return [_rule_out(r) for r in rows]


def _examples(examples) -> list[dict]:
    out = []
    for e in examples or []:
        if isinstance(e, dict) and (e.get("before") or e.get("after")):
            out.append({"before": (e.get("before") or "")[:400], "after": (e.get("after") or "")[:400],
                        **({"piece_id": int(e["piece_id"])} if e.get("piece_id") else {})})
    return out[:6]


def add_rule(category: str, rule: str, created_by: str, form: Optional[str] = None, examples=None,
             source: str = "고친 글") -> dict:
    rule, category = _clean(rule), _clean(category) or "기타"
    if not rule:
        raise DraftError("규칙 문장이 비어 있습니다.")
    if form and form not in PIECE_FORMS:
        raise DraftError(f"형태는 {PIECE_FORMS} 중 하나 (비우면 공통)")
    if source not in ("고친 글", "메모", "병철이 직접"):
        raise DraftError("근거는 고친 글 · 메모 · 병철이 직접")
    same = _q("SELECT id FROM ref_style_rules WHERE rule = ? AND COALESCE(form, '') = COALESCE(?, '')", (rule, form))
    if same:
        raise DraftError(f"같은 규칙이 이미 있습니다 (#{same[0]['id']}). 근거를 보태려면 reinforce_style_rule.")
    rid = _exec("INSERT INTO ref_style_rules (form, category, rule, examples, source, created_by) VALUES (?, ?, ?, ?, ?, ?)",
                (form, category, rule, json.dumps(_examples(examples), ensure_ascii=False), source, created_by))
    return _rule_out(_q("SELECT * FROM ref_style_rules WHERE id = ?", (rid,))[0])


def reinforce_rule(rid: int, before: Optional[str] = None, after: Optional[str] = None,
                   piece_id: Optional[int] = None) -> dict:
    """같은 버릇을 또 봤을 때: 근거 수 +1, 예시 보탬 (최근 6개)."""
    r = _q("SELECT * FROM ref_style_rules WHERE id = ?", (rid,))
    if not r:
        raise DraftError(f"id={rid} 인 규칙이 없습니다.")
    ex = _rule_out(r[0])["examples"]
    if before or after:
        ex = (ex + _examples([{"before": before, "after": after, "piece_id": piece_id}]))[-6:]
    _exec("UPDATE ref_style_rules SET evidence = evidence + 1, examples = ?, updated_at = datetime('now', 'localtime') WHERE id = ?",
          (json.dumps(ex, ensure_ascii=False), rid))
    return _rule_out(_q("SELECT * FROM ref_style_rules WHERE id = ?", (rid,))[0])


def update_rule(rid: int, rule: Optional[str] = None, category: Optional[str] = None, status: Optional[str] = None,
                form: Optional[str] = "__keep__") -> dict:
    """병철이 화면에서: 규칙 문장·분류·켜짐/꺼짐·형태를 고친다."""
    sets, params = [], []
    if rule is not None:
        if not _clean(rule):
            raise DraftError("규칙 문장은 비울 수 없습니다.")
        sets.append("rule = ?")
        params.append(_clean(rule))
    if category is not None:
        sets.append("category = ?")
        params.append(_clean(category) or "기타")
    if status is not None:
        if status not in ("켜짐", "꺼짐"):
            raise DraftError("상태는 켜짐 · 꺼짐")
        sets.append("status = ?")
        params.append(status)
    if form != "__keep__":
        if form and form not in PIECE_FORMS:
            raise DraftError(f"형태는 {PIECE_FORMS} 중 하나 (비우면 공통)")
        sets.append("form = ?")
        params.append(form or None)
    if not sets:
        raise DraftError("고칠 것이 없습니다.")
    _exec(f"UPDATE ref_style_rules SET {', '.join(sets)}, updated_at = datetime('now', 'localtime') WHERE id = ?", (*params, rid))
    r = _q("SELECT * FROM ref_style_rules WHERE id = ?", (rid,))
    if not r:
        raise DraftError(f"id={rid} 인 규칙이 없습니다.")
    return _rule_out(r[0])


def delete_rule(rid: int) -> None:
    _exec("DELETE FROM ref_style_rules WHERE id = ?", (rid,))


def _edited_pairs(form: Optional[str] = None) -> list[dict]:
    """(Claude 판, 병철 판) 쌍 전부 — 병철 판마다 바로 앞 Claude 판과. 오래된 것부터 (다시 쓴 글은 쌍이 여럿)."""
    rows = _q("SELECT * FROM ref_pieces" + (" WHERE form = ?" if form else "") + " ORDER BY id", (form,) if form else ())
    out = []
    for p in rows:
        vs = _versions(p["id"])
        for v in vs:
            if v["author"] != "byeong":
                continue
            base = next((b for b in reversed(vs) if b["author"] != "byeong" and b["n"] < v["n"]), None)
            if base:
                out.append({"piece": p, "base": base, "mine": v})
    return sorted(out, key=lambda x: x["mine"]["updated_at"])


def style_profile(form: Optional[str] = None, examples: int = 4) -> dict:
    """다음 초고를 쓰기 전에 읽는 문체 장부 한 장:
    켜진 규칙 · 병철 글과 Claude 초고의 버릇 숫자 비교 · 자주 바꾼 말 · 최근에 고친 문장 예시 · 아직 열린 메모 · 고친 정도 추이."""
    pairs = _edited_pairs(form)
    subs = Counter()
    trend, recent = [], []
    for x in pairs:
        cmp_ = style.compare(x["base"]["body"], x["mine"]["body"])
        for s in cmp_["substitutions"]:
            subs[(s["from"], s["to"])] += 1
        trend.append({"piece_id": x["piece"]["id"], "form": x["piece"]["form"], "title": x["piece"]["title"],
                      "versions": f"{x['base']['n']}→{x['mine']['n']}판",
                      "date": x["mine"]["updated_at"][:10], "edit_ratio": cmp_["summary"]["edit_ratio"],
                      "kept_share": cmp_["summary"]["kept_share"], "author": x["base"]["author"]})
        for o in cmp_["ops"]:
            if o["op"] == "edit" and o["ratio"] < 0.9:
                recent.append({"piece_id": x["piece"]["id"], "form": x["piece"]["form"], "claude": o["a"], "byeong": o["b"],
                               "author": x["base"]["author"]})
    claude_m = style.mean_metrics([x["base"]["body"] for x in pairs])
    byeong_m = style.mean_metrics([x["mine"]["body"] for x in pairs])
    numbers = []
    for k in style.KEY_METRICS:
        if k in claude_m:
            a, b = claude_m[k], byeong_m[k]
            numbers.append({"metric": k, "label": style.METRIC_LABEL[k], "claude": a, "byeong": b,
                            "direction": "늘릴 것" if b > a * 1.15 and b - a >= 0.5 else
                                         "줄일 것" if b < a * 0.85 and a - b >= 0.5 else "비슷"})
    open_c = _q("SELECT c.*, p.title, p.form FROM ref_piece_comments c JOIN ref_pieces p ON p.id = c.piece_id "
                "WHERE c.status = '열림'" + (" AND p.form = ?" if form else "") + " ORDER BY c.id DESC LIMIT 30",
                (form,) if form else ())
    past_c = _q("SELECT c.quote, c.comment, p.form FROM ref_piece_comments c JOIN ref_pieces p ON p.id = c.piece_id "
                "WHERE c.status != '열림'" + (" AND p.form = ?" if form else "") + " ORDER BY c.id DESC LIMIT 30",
                (form,) if form else ())
    by_model: dict[str, dict] = {}
    for t in trend:   # 모델마다 병철이 얼마나 고쳤나 (낮을수록 병철 문체에 가까움)
        b = by_model.setdefault(t["author"], {"author": t["author"], "pieces": 0, "edit_sum": 0.0})
        b["pieces"] += 1
        b["edit_sum"] += float(t["edit_ratio"] or 0)
    for b in by_model.values():
        b["edit_ratio"] = round(b.pop("edit_sum") / b["pieces"], 3) if b["pieces"] else None
    return {
        "form": form, "pieces_edited": len(pairs),
        "by_model": sorted(by_model.values(), key=lambda b: (b["edit_ratio"] is None, b["edit_ratio"] or 0)),
        "rules": [r for r in list_rules(form) if r["status"] == "켜짐"],
        "rules_off": [{"id": r["id"], "rule": r["rule"]} for r in list_rules(form, "꺼짐")],
        "numbers": numbers,
        "target": {n["metric"]: n["byeong"] for n in numbers},
        "substitutions": [{"from": a, "to": b, "count": n} for (a, b), n in subs.most_common(25)],
        "examples": recent[-examples:],
        "open_comments": open_c, "past_comments": past_c,
        "trend": trend,
        "note": ("아직 병철이 고친 글이 없어 숫자·예시가 비어 있습니다. 첫 초고는 켜진 규칙과 조합 설명만 보고 씁니다."
                 if not pairs else None),
    }


def pending_reviews() -> list[dict]:
    """Claude 가 문체 장부로 정리할 병철 판: '다 고침'이 된 글, 또는 병철이 저장하고 하루 넘게 손대지 않은 판."""
    rows = _q("""SELECT v.id AS version_id, v.piece_id, v.n, v.updated_at, p.title, p.form, p.status
                 FROM ref_piece_versions v JOIN ref_pieces p ON p.id = v.piece_id
                 WHERE v.author = 'byeong' AND v.reviewed_at IS NULL
                   AND (p.status = '다 고침' OR v.updated_at <= datetime('now', 'localtime', '-1 day'))
                 ORDER BY v.id""")
    return rows


def style_diff(piece_id: Optional[int] = None, version_id: Optional[int] = None) -> dict:
    """문체 정리용: 병철 판 하나(version_id, 없으면 그 글의 가장 최근 병철 판)와 바로 앞 Claude 판 비교 + 메모 + 지금 장부."""
    if version_id:
        v = _q("SELECT * FROM ref_piece_versions WHERE id = ?", (version_id,))
        if not v or v[0]["author"] != "byeong":
            raise DraftError(f"id={version_id} 인 병철 판이 없습니다.")
        mine = v[0]
        piece_id = mine["piece_id"]
    elif piece_id:
        mine = next((v for v in reversed(_versions(piece_id)) if v["author"] == "byeong"), None)
        if not mine:
            raise DraftError(f"#{piece_id} 에는 아직 병철이 고친 판이 없습니다.")
    else:
        raise DraftError("piece_id 나 version_id 가 필요합니다.")
    p = _piece_row(piece_id)
    vs = _versions(piece_id)
    base = next((b for b in reversed(vs) if b["author"] != "byeong" and b["n"] < mine["n"]), None)
    if not base:
        raise DraftError("비교할 Claude 판이 없습니다.")
    c = style.compare(base["body"], mine["body"])
    comments = [x for x in _q("SELECT * FROM ref_piece_comments WHERE piece_id = ? ORDER BY id", (piece_id,))]
    return {"piece": {k: p[k] for k in ("id", "title", "form", "status", "combo_id")},
            "base_version": {k: base[k] for k in ("id", "n", "created_at")},
            "mine_version": {k: mine[k] for k in ("id", "n", "updated_at", "note", "reviewed_at")},
            "summary": c["summary"], "shifts": c["shifts"], "substitutions": c["substitutions"],
            "changes": [o for o in c["ops"] if o["op"] != "same"],
            "comments": comments,
            "rules_now": [{"id": r["id"], "category": r["category"], "rule": r["rule"], "evidence": r["evidence"]}
                          for r in list_rules(p["form"])]}


def mark_reviewed(version_id: int, summary: str) -> dict:
    summary = _clean(summary)
    if not summary:
        raise DraftError("무엇을 배웠는지 한두 문장 요약이 필요합니다.")
    v = _q("SELECT * FROM ref_piece_versions WHERE id = ?", (version_id,))
    if not v or v[0]["author"] != "byeong":
        raise DraftError(f"id={version_id} 인 병철 판이 없습니다.")
    _exec("UPDATE ref_piece_versions SET reviewed_at = datetime('now', 'localtime'), review_note = ? WHERE id = ?",
          (summary, version_id))
    return _q("SELECT id, piece_id, n, reviewed_at, review_note FROM ref_piece_versions WHERE id = ?", (version_id,))[0]


# ---------------------------------------------------------------- 오늘의 할 일 (Claude 정기 작업)

def _combo_for_draft(c: dict) -> dict:
    return {"id": c["id"], "title": c["title"], "status": c["status"], "synthesis": c["synthesis"], "angle": c["angle"],
            "themes": [t["name"] for t in c["themes"]],
            "items": [{"id": i["id"], "topic": i["topic"], "medium": i["medium"], "title": i["title"], "role": i["role"],
                       "content": i.get("content_desc") or i.get("description"), "quote": i.get("caption") if i["medium"] == "글" else None,
                       "site": i.get("site"), "author": i.get("author"), "link": i.get("permalink"),
                       "keywords": i.get("keywords")} for i in c["items"]]}


def _held_by_judgment(combo_id: int) -> bool:
    """판단 사슬(v18): Claude 가 '수정'·'기각'을 권하고 병철의 답을 기다리는 조합은 초고를 쓰지 않고 기다린다."""
    from app.modules.judgment import store as jd
    rs = jd.rounds("조합", str(combo_id))
    if jd.state_of(rs) == jd.WAITING:
        lc = jd.last_claude(rs)
        return bool(lc and lc["recommendation"] in ("수정", "기각"))
    return jd.state_of(rs) == jd.CLAUDE_TURN


def next_combo() -> Optional[dict]:
    """요청이 없을 때 쓸 조합: 채택 → 후보(종합 설명 있는 것) 중 아직 글이 없는 가장 최근 것.
    판단 사슬에서 고치거나 보관하자는 권고가 병철의 답을 기다리는 조합, 병철이 다시 생각·수정을 요청한 조합은 건너뛴다."""
    used = {r["combo_id"] for r in _q("SELECT DISTINCT combo_id FROM ref_pieces WHERE combo_id IS NOT NULL")}
    for status in ("채택", "후보"):
        for r in _q("SELECT id FROM ref_combos WHERE status = ? AND synthesis IS NOT NULL ORDER BY id DESC", (status,)):
            if r["id"] not in used and not _held_by_judgment(r["id"]):
                return themes.get_combo(r["id"])
    return None


def draft_plan() -> dict:
    """정기 작업이 부르는 것: ① 다시 써 달라는 글 ② 병철이 요청한 초고 ③ 문체 정리할 병철 판 ④ 요청이 없으면 오늘 쓸 조합,
    그리고 두 형태의 문체 장부와 쓰는 방법."""
    rewrites = []
    for p in _q("SELECT * FROM ref_pieces WHERE rewrite_requested = 1 ORDER BY id"):
        g = get_piece(p["id"])
        rewrites.append({"piece_id": p["id"], "form": p["form"], "title": p["title"],
                         "latest": g["version_list"][-1]["body"], "latest_author": g["version_list"][-1]["author"],
                         "open_comments": [c for c in g["comment_list"] if c["status"] == "열림"],
                         "parent_id": p["parent_id"]})
    requests = []
    for p in _q("SELECT * FROM ref_pieces WHERE status = '요청' ORDER BY id"):
        c = themes.get_combo(p["combo_id"]) if p["combo_id"] else None
        requests.append({"piece_id": p["id"], "note": p["request_note"], "combo": _combo_for_draft(c) if c else None})
    nxt = None if requests else next_combo()
    return {
        "rewrites": rewrites, "requests": requests, "reviews": pending_reviews(),
        "next_combo": _combo_for_draft(nxt) if nxt else None,
        "style": {"에세이": style_profile("에세이"), "인스타": style_profile("인스타")},
        "how": {
            **FORM_GUIDE,
            "순서": "v21(2026-10-10)부터 Claude 는 검토만 한다: 문체 정리(reviews: style_diff → add_style_rule / reinforce_style_rule → "
                  "mark_style_reviewed)와 by_model(모델마다 병철이 고친 정도) 점검. 새 초고·다시 쓰기·요청 초고는 무료 모델 작가"
                  "(essay_writer, 하루 한 번 자동)가 쓴다 — Claude 는 save_draft 를 부르지 않는다(병철이 대화에서 직접 부탁할 때만).",
            "문체": "style.rules(켜진 규칙)를 모두 지키고, numbers 의 '늘릴 것/줄일 것'과 substitutions(병철이 자주 바꾼 말)을 따른다. "
                  "open_comments·past_comments 에 병철이 적은 바람도 반영한다. 병철 흉내를 과장하지 않는다.",
        },
    }
