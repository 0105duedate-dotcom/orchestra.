"""내용 주제 색인과 저장한 조합.

색인이란?
  책 뒤의 '찾아보기'처럼, 게시물·글마다 "무엇에 관한 것인가"를 주제 이름으로 달아 두는 것.
  종류(영화·철학·음악·책)는 '어떤 매체냐'이고, 주제(예: 기억과 시간, 고독의 쓸모)는 '무엇을 말하냐'다.
  같은 주제 아래 모인 서로 다른 종류의 게시물·글이 '같이 엮어 글을 쓰기 좋은 묶음'이 된다.

누가 다나?
  Claude 가 글·게시물의 내용을 읽고 MCP(index_reference / save_reading)로 단다. 이유(reason)를 같이 남긴다.
  병철은 화면에서 주제를 합치거나 이름·설명을 고치고, 잘못 붙은 것을 뗀다.

조합이란?
  주제를 중심으로 게시물·글 몇 개를 골라 '한 편의 글감'으로 저장한 것.
  - 구성품 설명(role): 이 조합 안에서 그 게시물·글이 맡는 역할 (예: "문제를 던지는 장면", "개념을 주는 글")
  - 종합 설명(synthesis): 이것들을 엮으면 어떤 이야기가 되는가
  - 글쓰기 방향(angle): 첫 문장이나 구성 제안
  채택·보관은 병철이 화면에서 한다(채택은 병철의 결정 note 로 남는다).
"""
from collections import Counter
from typing import Optional

from app.core import authors, memory
from app.core.db import WHO_VALUES, get_conn
from app.modules.reference import store

COMBO_STATUS = ("후보", "채택", "보관")


def _clean(s: Optional[str]) -> Optional[str]:
    s = (s or "").strip()
    return s or None


def _q(sql: str, params=()) -> list[dict]:
    conn = get_conn()
    try:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]
    finally:
        conn.close()


def _brief(r: dict) -> dict:
    keys = ("id", "topic", "medium", "title", "image_url", "content_desc", "design_desc", "description",
            "keywords", "permalink", "site", "author", "caption")
    return {k: r.get(k) for k in keys}


# ---------------------------------------------------------------- 주제

def _find_theme(conn, key) -> Optional[dict]:
    if isinstance(key, int) or (isinstance(key, str) and key.isdigit()):
        r = conn.execute("SELECT * FROM ref_themes WHERE id = ?", (int(key),)).fetchone()
    else:
        r = conn.execute("SELECT * FROM ref_themes WHERE name = ?", ((key or "").strip(),)).fetchone()
    return dict(r) if r else None


def ensure_theme(name: str, created_by: str, description: Optional[str] = None,
                 parent: Optional[str] = None) -> dict:
    """이름으로 주제를 찾고, 없으면 만든다. 설명은 비어 있을 때만 채운다(사람이 고친 설명을 덮지 않게)."""
    name = _clean(name)
    if not name:
        raise store.ReferenceRuleError("주제 이름이 비어 있습니다.")
    if len(name) > 40:
        raise store.ReferenceRuleError("주제 이름은 40자 이하로 짧게 (설명은 description 에).")
    if not authors.valid(created_by):
        raise store.ReferenceRuleError("created_by 가 올바르지 않습니다.")
    conn = get_conn()
    try:
        with conn:
            t = _find_theme(conn, name)
            parent_id = None
            if _clean(parent):
                p = _find_theme(conn, parent) or {"id": conn.execute(
                    "INSERT INTO ref_themes (name, created_by) VALUES (?, ?)", (parent.strip(), created_by)).lastrowid}
                parent_id = p["id"]
            if not t:
                cur = conn.execute("INSERT INTO ref_themes (name, description, parent_id, created_by) VALUES (?, ?, ?, ?)",
                                   (name, _clean(description), parent_id, created_by))
                t = _find_theme(conn, cur.lastrowid)
            else:
                sets, params = [], []
                if _clean(description) and not t["description"]:
                    sets.append("description = ?")
                    params.append(_clean(description))
                if parent_id and not t["parent_id"] and parent_id != t["id"]:
                    sets.append("parent_id = ?")
                    params.append(parent_id)
                if sets:
                    conn.execute(f"UPDATE ref_themes SET {', '.join(sets)}, updated_at = datetime('now', 'localtime') "
                                 "WHERE id = ?", (*params, t["id"]))
                    t = _find_theme(conn, t["id"])
    finally:
        conn.close()
    return t


def update_theme(theme_id: int, name: Optional[str] = None, description: Optional[str] = None,
                 parent: Optional[str] = None, clear_parent: bool = False) -> dict:
    """이름·설명·큰 주제를 고친다 (화면 또는 Claude)."""
    conn = get_conn()
    try:
        with conn:
            t = _find_theme(conn, theme_id)
            if not t:
                raise store.ReferenceRuleError(f"id={theme_id} 인 주제가 없습니다.")
            sets, params = [], []
            if _clean(name) and _clean(name) != t["name"]:
                if _find_theme(conn, _clean(name)):
                    raise store.ReferenceRuleError(f"'{name}' 주제가 이미 있습니다. 합치기를 쓰세요.")
                sets.append("name = ?")
                params.append(_clean(name))
            if description is not None:
                sets.append("description = ?")
                params.append(_clean(description))
            if clear_parent:
                sets.append("parent_id = NULL")
            elif _clean(parent):
                p = _find_theme(conn, parent)
                if not p:
                    raise store.ReferenceRuleError(f"큰 주제 '{parent}' 가 없습니다.")
                if p["id"] == t["id"]:
                    raise store.ReferenceRuleError("자기 자신을 큰 주제로 둘 수 없습니다.")
                sets.append("parent_id = ?")
                params.append(p["id"])
            if sets:
                conn.execute(f"UPDATE ref_themes SET {', '.join(sets)}, updated_at = datetime('now', 'localtime') "
                             "WHERE id = ?", (*params, t["id"]))
    finally:
        conn.close()
    return get_theme(theme_id)


def merge_themes(src_id: int, dst_id: int) -> dict:
    """src 주제의 게시물·글·조합을 dst 로 옮기고 src 를 지운다 (비슷한 주제가 둘로 갈렸을 때)."""
    if src_id == dst_id:
        raise store.ReferenceRuleError("같은 주제끼리는 합칠 수 없습니다.")
    conn = get_conn()
    try:
        with conn:
            s, d = _find_theme(conn, src_id), _find_theme(conn, dst_id)
            if not s or not d:
                raise store.ReferenceRuleError("합칠 주제를 찾지 못했습니다.")
            conn.execute("INSERT OR IGNORE INTO ref_theme_items (theme_id, ref_id, reason, weight, created_by, created_at) "
                         "SELECT ?, ref_id, reason, weight, created_by, created_at FROM ref_theme_items WHERE theme_id = ?",
                         (d["id"], s["id"]))
            conn.execute("INSERT OR IGNORE INTO ref_combo_themes (combo_id, theme_id) "
                         "SELECT combo_id, ? FROM ref_combo_themes WHERE theme_id = ?", (d["id"], s["id"]))
            conn.execute("UPDATE ref_themes SET parent_id = ? WHERE parent_id = ?", (d["id"], s["id"]))
            if not d["description"] and s["description"]:
                conn.execute("UPDATE ref_themes SET description = ? WHERE id = ?", (s["description"], d["id"]))
            conn.execute("DELETE FROM ref_themes WHERE id = ?", (s["id"],))
    finally:
        conn.close()
    return get_theme(dst_id)


def delete_theme(theme_id: int) -> None:
    conn = get_conn()
    try:
        with conn:
            conn.execute("DELETE FROM ref_themes WHERE id = ?", (theme_id,))
    finally:
        conn.close()


def assign(ref_id: int, items: list[dict], created_by: str, replace: bool = False) -> list[dict]:
    """게시물·글 하나에 주제를 단다. items = [{"name", "reason", "weight"(1 또는 0.5), "description"}]."""
    if store.get_reference(ref_id) is None:
        raise store.ReferenceRuleError(f"id={ref_id} 인 레퍼런스가 없습니다.")
    if not items:
        raise store.ReferenceRuleError("주제를 하나 이상 주세요.")
    if len(items) > 6:
        raise store.ReferenceRuleError("주제는 한 번에 6개까지 (중심 1~3개 + 곁가지).")
    resolved = []
    for it in items:
        t = ensure_theme(it.get("name", ""), created_by, it.get("description"), it.get("parent"))
        w = float(it.get("weight") or 1)
        resolved.append((t, _clean(it.get("reason")), 1.0 if w >= 0.75 else 0.5))
    conn = get_conn()
    try:
        with conn:
            if replace:
                conn.execute("DELETE FROM ref_theme_items WHERE ref_id = ?", (ref_id,))
            for t, reason, w in resolved:
                conn.execute(
                    "INSERT INTO ref_theme_items (theme_id, ref_id, reason, weight, created_by) VALUES (?, ?, ?, ?, ?) "
                    "ON CONFLICT(theme_id, ref_id) DO UPDATE SET reason = COALESCE(excluded.reason, reason), "
                    "weight = excluded.weight", (t["id"], ref_id, reason, w, created_by))
    finally:
        conn.close()
    return ref_themes(ref_id)


def unassign(ref_id: int, theme_id: int) -> None:
    conn = get_conn()
    try:
        with conn:
            conn.execute("DELETE FROM ref_theme_items WHERE ref_id = ? AND theme_id = ?", (ref_id, theme_id))
    finally:
        conn.close()


def ref_themes(ref_id: int) -> list[dict]:
    return _q("SELECT t.id, t.name, t.description, i.reason, i.weight, i.created_by FROM ref_theme_items i "
              "JOIN ref_themes t ON t.id = i.theme_id WHERE i.ref_id = ? ORDER BY i.weight DESC, t.name", (ref_id,))


def list_themes() -> list[dict]:
    """주제 전체: 몇 개가 속했는지(종류·형태별), 큰 주제, 작은 주제."""
    themes = _q("SELECT * FROM ref_themes ORDER BY name")
    rows = _q("SELECT i.theme_id, r.topic, r.medium FROM ref_theme_items i JOIN refs r ON r.id = i.ref_id")
    by = {}
    for r in rows:
        d = by.setdefault(r["theme_id"], {"n": 0, "topics": Counter(), "media": Counter()})
        d["n"] += 1
        d["topics"][r["topic"] or "?"] += 1
        d["media"][r["medium"]] += 1
    combos = Counter(r["theme_id"] for r in _q("SELECT theme_id FROM ref_combo_themes"))
    names = {t["id"]: t["name"] for t in themes}
    for t in themes:
        d = by.get(t["id"], {"n": 0, "topics": Counter(), "media": Counter()})
        t.update(count=d["n"], topics=dict(d["topics"]), media=dict(d["media"]), combos=combos.get(t["id"], 0),
                 parent=names.get(t["parent_id"]), children=[x["name"] for x in themes if x["parent_id"] == t["id"]],
                 kinds=len(d["topics"]))
    return themes


def get_theme(key) -> dict:
    conn = get_conn()
    try:
        t = _find_theme(conn, key)
    finally:
        conn.close()
    if not t:
        raise store.ReferenceRuleError(f"'{key}' 주제가 없습니다.")
    members = []
    for m in _q("SELECT ref_id, reason, weight, created_by FROM ref_theme_items WHERE theme_id = ? "
                "ORDER BY weight DESC, ref_id DESC", (t["id"],)):
        r = store.get_reference(m["ref_id"])
        if r:
            members.append({**_brief(r), "reason": m["reason"], "weight": m["weight"], "by": m["created_by"]})
    # 같이 자주 붙는 주제 (같은 게시물·글에 함께 달린 횟수)
    co = _q("""SELECT t.id, t.name, COUNT(*) AS n FROM ref_theme_items a
               JOIN ref_theme_items b ON a.ref_id = b.ref_id AND b.theme_id != a.theme_id
               JOIN ref_themes t ON t.id = b.theme_id WHERE a.theme_id = ? GROUP BY t.id ORDER BY n DESC LIMIT 8""",
            (t["id"],))
    combos = _q("SELECT c.id, c.title, c.status FROM ref_combo_themes x JOIN ref_combos c ON c.id = x.combo_id "
                "WHERE x.theme_id = ? ORDER BY c.id DESC", (t["id"],))
    parent = _q("SELECT id, name FROM ref_themes WHERE id = ?", (t["parent_id"],)) if t["parent_id"] else []
    children = _q("SELECT id, name FROM ref_themes WHERE parent_id = ? ORDER BY name", (t["id"],))
    topics = Counter(m["topic"] or "?" for m in members)
    return {**t, "members": members, "related": co, "combos": combos, "parent": parent[0] if parent else None,
            "children": children, "topics": dict(topics)}


def unindexed(limit: int = 30, medium: Optional[str] = None) -> list[dict]:
    """내용 설명은 있는데 주제가 아직 안 붙은 것 (Claude 가 색인할 차례)."""
    sql = ("SELECT r.id FROM refs r WHERE NOT EXISTS (SELECT 1 FROM ref_theme_items i WHERE i.ref_id = r.id) "
           "AND COALESCE(r.content_desc, r.description, r.caption) IS NOT NULL")
    params: list = []
    if medium:
        sql += " AND r.medium = ?"
        params.append(medium)
    sql += " ORDER BY r.id DESC LIMIT ?"
    params.append(limit)
    return [_brief(store.get_reference(r["id"])) for r in _q(sql, params)]


# ---------------------------------------------------------------- 저장한 조합

def _combo_items(items: list[dict]) -> list[tuple[int, Optional[str]]]:
    out, seen = [], set()
    for it in items or []:
        rid = int(it.get("ref_id") or it.get("id") or 0)
        if not rid or rid in seen:
            continue
        if store.get_reference(rid) is None:
            raise store.ReferenceRuleError(f"id={rid} 인 레퍼런스가 없습니다.")
        seen.add(rid)
        out.append((rid, _clean(it.get("role"))))
    if len(out) < 2:
        raise store.ReferenceRuleError("조합에는 게시물·글이 2개 이상 있어야 합니다.")
    if len(out) > 12:
        raise store.ReferenceRuleError("조합은 12개 이하로 (한 편의 글감이 되도록).")
    return out


def save_combo(title: str, items: list[dict], created_by: str, synthesis: Optional[str] = None,
               angle: Optional[str] = None, theme_names: Optional[list[str]] = None) -> dict:
    title = _clean(title)
    if not title:
        raise store.ReferenceRuleError("조합 제목이 필요합니다.")
    rows = _combo_items(items)
    tids = [ensure_theme(n, created_by)["id"] for n in (theme_names or []) if _clean(n)]
    conn = get_conn()
    try:
        with conn:
            cid = conn.execute("INSERT INTO ref_combos (title, synthesis, angle, created_by) VALUES (?, ?, ?, ?)",
                               (title, _clean(synthesis), _clean(angle), created_by)).lastrowid
            conn.executemany("INSERT INTO ref_combo_items (combo_id, ref_id, role, sort) VALUES (?, ?, ?, ?)",
                             [(cid, rid, role, i) for i, (rid, role) in enumerate(rows)])
            conn.executemany("INSERT OR IGNORE INTO ref_combo_themes (combo_id, theme_id) VALUES (?, ?)",
                             [(cid, t) for t in tids])
    finally:
        conn.close()
    return get_combo(cid)


def update_combo(combo_id: int, title: Optional[str] = None, synthesis: Optional[str] = None,
                 angle: Optional[str] = None, roles: Optional[dict] = None, theme_names: Optional[list[str]] = None,
                 items: Optional[list[dict]] = None, who: str = "claude") -> dict:
    """제목·종합 설명·글쓰기 방향·구성품 역할(roles={ref_id: 역할})·주제를 고친다. items 를 주면 구성품을 바꾼다."""
    c = get_combo(combo_id)
    new_rows = _combo_items(items) if items is not None else None
    tids = [ensure_theme(n, who)["id"] for n in (theme_names or []) if _clean(n)] if theme_names is not None else None
    conn = get_conn()
    try:
        with conn:
            sets, params = [], []
            for k, v in (("title", title), ("synthesis", synthesis), ("angle", angle)):
                if v is not None:
                    if k == "title" and not _clean(v):
                        raise store.ReferenceRuleError("조합 제목은 비울 수 없습니다.")
                    sets.append(f"{k} = ?")
                    params.append(_clean(v))
            if sets:
                conn.execute(f"UPDATE ref_combos SET {', '.join(sets)}, updated_at = datetime('now', 'localtime') "
                             "WHERE id = ?", (*params, combo_id))
            if new_rows is not None:
                old_roles = {m["id"]: m["role"] for m in c["items"]}
                conn.execute("DELETE FROM ref_combo_items WHERE combo_id = ?", (combo_id,))
                conn.executemany("INSERT INTO ref_combo_items (combo_id, ref_id, role, sort) VALUES (?, ?, ?, ?)",
                                 [(combo_id, rid, role or old_roles.get(rid), i) for i, (rid, role) in enumerate(new_rows)])
            for rid, role in (roles or {}).items():
                conn.execute("UPDATE ref_combo_items SET role = ? WHERE combo_id = ? AND ref_id = ?",
                             (_clean(role), combo_id, int(rid)))
            if tids is not None:
                conn.execute("DELETE FROM ref_combo_themes WHERE combo_id = ?", (combo_id,))
                conn.executemany("INSERT OR IGNORE INTO ref_combo_themes (combo_id, theme_id) VALUES (?, ?)",
                                 [(combo_id, t) for t in tids])
    finally:
        conn.close()
    return get_combo(combo_id)


def set_combo_status(combo_id: int, status: str, basis: Optional[str] = None, record: bool = True) -> dict:
    """병철이 화면에서만: 후보 → 채택 / 보관. 채택은 병철의 결정 note 로 남는다. 판단 사슬(v18)에도 병철 판으로."""
    if status not in COMBO_STATUS:
        raise store.ReferenceRuleError(f"상태는 {COMBO_STATUS} 중 하나")
    c = get_combo(combo_id)
    note_id = c["decision_note_id"]
    if status == "채택":
        note = memory.add_note(who="byeong", kind="결정", stage=store.STAGE,
                               body=f"조합 #{combo_id} 「{c['title']}」 → 채택 (글감으로 쓰기로 함)",
                               basis=_clean(basis), replies_to=note_id)
        note_id = note["id"]
    conn = get_conn()
    try:
        with conn:
            conn.execute("UPDATE ref_combos SET status = ?, decision_note_id = ?, updated_at = datetime('now', 'localtime') "
                         "WHERE id = ?", (status, note_id, combo_id))
    finally:
        conn.close()
    if record and status != c["status"]:
        from app.modules.judgment import store as judgment
        judgment.record_external("조합", combo_id, {"채택": "채택", "보관": "기각", "후보": "보류"}[status], basis)
    return get_combo(combo_id)


def delete_combo(combo_id: int) -> None:
    conn = get_conn()
    try:
        with conn:
            conn.execute("DELETE FROM ref_combos WHERE id = ?", (combo_id,))
    finally:
        conn.close()


def get_combo(combo_id: int) -> dict:
    rows = _q("SELECT * FROM ref_combos WHERE id = ?", (combo_id,))
    if not rows:
        raise store.ReferenceRuleError(f"id={combo_id} 인 조합이 없습니다.")
    c = rows[0]
    items = []
    for it in _q("SELECT ref_id, role FROM ref_combo_items WHERE combo_id = ? ORDER BY sort", (combo_id,)):
        r = store.get_reference(it["ref_id"])
        if r:
            items.append({**_brief(r), "role": it["role"], "themes": [t["name"] for t in ref_themes(r["id"])]})
    c["items"] = items
    c["themes"] = _q("SELECT t.id, t.name, t.description FROM ref_combo_themes x JOIN ref_themes t ON t.id = x.theme_id "
                     "WHERE x.combo_id = ? ORDER BY t.name", (combo_id,))
    c["topics"] = dict(Counter(i["topic"] or "?" for i in items))
    # 구성품끼리 이미 이어진 연결 (insight / 자동 내용)
    ids = [i["id"] for i in items]
    if len(ids) >= 2:
        ph = ",".join("?" * len(ids))
        c["links"] = _q(f"SELECT a, b, kind, score, reason FROM ref_links WHERE kind IN ('insight', 'content') "
                        f"AND a IN ({ph}) AND b IN ({ph}) ORDER BY kind DESC, score DESC", (*ids, *ids))
    else:
        c["links"] = []
    c["missing"] = [k for k, v in (("종합 설명", c["synthesis"]), ("구성품 역할", all(i["role"] for i in items))) if not v]
    return c


def list_combos(status: Optional[str] = None) -> list[dict]:
    ids = _q("SELECT id FROM ref_combos" + (" WHERE status = ?" if status else "") + " ORDER BY id DESC",
             (status,) if status else ())
    return [get_combo(r["id"]) for r in ids]


# ---------------------------------------------------------------- 주제 지도 (그래프)

def graph(center: Optional[str] = None, hops: int = 2, show: Optional[set[str]] = None, limit: int = 400) -> dict:
    """노드: 주제(t:id) · 게시물/글(r:id) · 조합(c:id).  선: 소속(주제–게시물), 구성(조합–게시물), 조합 주제(조합–주제),
    뜻 연결(insight), 자동 내용 연결(content, 켰을 때만), 큰 주제(주제–주제).
    center 를 주면 거기서 hops 단계 안에 있는 것만."""
    show = show or {"themes", "refs", "combos", "insight"}
    themes_ = {t["id"]: t for t in list_themes()}
    nodes, edges = {}, []

    def ref_node(r: dict) -> None:
        nid = f"r:{r['id']}"
        if nid not in nodes:
            nodes[nid] = {"id": nid, "type": "ref", "label": r.get("title") or (r.get("content_desc") or "")[:16] or f"#{r['id']}",
                          "topic": r.get("topic"), "medium": r.get("medium"), "image": r.get("image_url"), "ref_id": r["id"]}

    refs_by_id = {r["id"]: r for r in store.list_references()}
    if "themes" in show:
        for t in themes_.values():
            nodes[f"t:{t['id']}"] = {"id": f"t:{t['id']}", "type": "theme", "label": t["name"], "count": t["count"],
                                     "kinds": t["kinds"], "theme_id": t["id"]}
            if t["parent_id"] and t["parent_id"] in themes_:
                edges.append({"id": f"p{t['id']}", "source": f"t:{t['parent_id']}", "target": f"t:{t['id']}",
                              "kind": "parent", "label": "큰 주제"})
        if "refs" in show:
            for i in _q("SELECT theme_id, ref_id, reason, weight FROM ref_theme_items"):
                r = refs_by_id.get(i["ref_id"])
                if r:
                    ref_node(r)
                    edges.append({"id": f"m{i['theme_id']}-{i['ref_id']}", "source": f"t:{i['theme_id']}",
                                  "target": f"r:{i['ref_id']}", "kind": "member", "weight": i["weight"],
                                  "reason": i["reason"]})
    if "combos" in show:
        for c in _q("SELECT id, title, status, synthesis FROM ref_combos"):
            nodes[f"c:{c['id']}"] = {"id": f"c:{c['id']}", "type": "combo", "label": c["title"], "status": c["status"],
                                     "combo_id": c["id"], "described": bool(c["synthesis"])}
        for i in _q("SELECT combo_id, ref_id, role FROM ref_combo_items"):
            r = refs_by_id.get(i["ref_id"])
            if r and "refs" in show:
                ref_node(r)
                edges.append({"id": f"k{i['combo_id']}-{i['ref_id']}", "source": f"c:{i['combo_id']}",
                              "target": f"r:{i['ref_id']}", "kind": "part", "reason": i["role"]})
        if "themes" in show:
            for i in _q("SELECT combo_id, theme_id FROM ref_combo_themes"):
                edges.append({"id": f"ct{i['combo_id']}-{i['theme_id']}", "source": f"c:{i['combo_id']}",
                              "target": f"t:{i['theme_id']}", "kind": "combo_theme"})
    if "refs" in show:
        kinds = [k for k in ("insight", "content") if k in show]
        if kinds:
            ph = ",".join("?" * len(kinds))
            for l in _q(f"SELECT id, a, b, kind, score, reason FROM ref_links WHERE kind IN ({ph})"
                        + (" AND score >= 0.2" if "content" in kinds else ""), kinds):
                ra, rb = refs_by_id.get(l["a"]), refs_by_id.get(l["b"])
                if not ra or not rb:
                    continue
                if l["kind"] == "content" and (f"r:{l['a']}" not in nodes or f"r:{l['b']}" not in nodes):
                    continue  # 자동 연결은 이미 그림에 있는 것끼리만 (너무 많아지지 않게)
                ref_node(ra)
                ref_node(rb)
                edges.append({"id": f"l{l['id']}", "source": f"r:{l['a']}", "target": f"r:{l['b']}", "kind": l["kind"],
                              "reason": l["reason"], "score": l["score"]})
    edges = [e for e in edges if e["source"] in nodes and e["target"] in nodes]
    if center and center in nodes:
        keep, frontier = {center}, {center}
        for _ in range(max(1, min(hops, 4))):
            nxt = set()
            for e in edges:
                if e["source"] in frontier:
                    nxt.add(e["target"])
                if e["target"] in frontier:
                    nxt.add(e["source"])
            frontier = nxt - keep
            keep |= nxt
        nodes = {k: v for k, v in nodes.items() if k in keep}
        edges = [e for e in edges if e["source"] in keep and e["target"] in keep]
        nodes[center]["center"] = True
    truncated = len(nodes) > limit
    if truncated:  # 연결이 많은 것부터 남긴다
        deg = Counter()
        for e in edges:
            deg[e["source"]] += 1
            deg[e["target"]] += 1
        keep = {k for k, _ in sorted(nodes.items(), key=lambda kv: (kv[1]["type"] == "ref", -deg[kv[0]]))[:limit]}
        nodes = {k: v for k, v in nodes.items() if k in keep}
        edges = [e for e in edges if e["source"] in keep and e["target"] in keep]
    return {"nodes": list(nodes.values()), "edges": edges, "truncated": truncated}
