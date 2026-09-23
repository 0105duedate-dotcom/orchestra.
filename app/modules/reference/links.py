"""레퍼런스끼리의 연결: 디자인이 닮은 것끼리, 내용이 이어지는 것끼리.

게시물 하나를 두 겹으로 본다.
- 디자인 겹: design_desc(구성·서체·색·여백) + 분류축 값  →  '디자인 모음'(비슷한 디자인끼리 묶음)
- 내용 겹:   제목 + content_desc(무엇을 말하나) + keywords  →  '내용 연결'(서로 다른 주제끼리 이어 줌)

얼마나 닮았는지(0~1)는 이렇게 잰다 — 머신러닝이 아니라 '글자가 얼마나 겹치나'를 세는 방법이다.
1) 글을 2~3글자 조각으로 자른다.  "필름톤" → 필름, 름톤, 필름톤
2) 모든 게시물에 흔한 조각(예: '있는')은 점수를 낮추고, 드문 조각은 높인다 (TF-IDF).
3) 두 게시물의 조각 점수 목록이 같은 방향을 가리킬수록 1에 가깝다 (코사인 유사도).
내용 겹에서는 여기에 '키워드가 몇 개나 겹치나'(자카드 지수 = 겹친 수 / 합친 수)를 섞는다.

글자가 겹쳐야만 찾을 수 있으므로, 말은 달라도 뜻이 통하는 연결(예: '그리움' ↔ '반복')은
Claude가 게시물을 읽고 이유와 함께 'insight' 연결로 직접 단다. 자동 연결은 후보를 좁히는 용도다.
"""
import itertools
import math
import random
import re
from collections import Counter, defaultdict
from typing import Optional

from app.core.db import get_conn
from app.modules.reference import store

DESIGN_MIN = 0.20      # 이 점수 이상인 디자인 쌍만 저장
CONTENT_MIN = 0.12     # 이 점수 이상인 내용 쌍만 저장
TOP_K = 8              # 게시물 하나당 종류별로 가장 가까운 몇 개까지 저장할지
KEYWORD_WEIGHT = 0.4   # 내용 점수 = 글 조각 점수 × 0.6 + 키워드 겹침 × 0.4 (둘 다 키워드가 있을 때)


# ---------------------------------------------------------------- 두 겹의 글

def design_text(r: dict) -> str:
    axes = " ".join(f"{k} {v}" for k, v in (r.get("axes_labeled") or {}).items())
    base = r.get("design_desc") or r.get("description") or ""
    return f"{base} {axes}".strip()


def content_text(r: dict) -> str:
    base = r.get("content_desc") or (r.get("description") if not r.get("design_desc") else "") or ""
    kw = " ".join(r.get("keywords") or [])
    return " ".join(filter(None, [r.get("title"), base, kw, r.get("caption")]))


def _kwset(r: dict) -> set[str]:
    return {k.strip().lower() for k in (r.get("keywords") or []) if k.strip()}


class _Index:
    """글 조각 TF-IDF 를 한 번에 만들고, '이 글과 가까운 글'을 빨리 찾게 역색인을 둔다."""

    def __init__(self, texts: list[str]):
        grams = [store._grams(t) for t in texts]
        n = len(grams)
        df = Counter(g for c in grams for g in c)
        self.idf = {g: math.log((n + 1) / (d + 1)) + 1 for g, d in df.items()}
        self.vecs = []
        self.post = defaultdict(list)  # 조각 → [(글 번호, 가중치)]
        for i, c in enumerate(grams):
            v = {g: (1 + math.log(tf)) * self.idf[g] for g, tf in c.items()}
            norm = math.sqrt(sum(x * x for x in v.values())) or 1.0
            v = {g: x / norm for g, x in v.items()}
            self.vecs.append(v)
            for g, w in v.items():
                self.post[g].append((i, w))

    def scores(self, i: int) -> dict[int, float]:
        acc = defaultdict(float)
        for g, w in self.vecs[i].items():
            for j, wj in self.post[g]:
                if j != i:
                    acc[j] += w * wj
        return acc


# ---------------------------------------------------------------- 계산·저장

def _upsert(conn, a: int, b: int, kind: str, score: float, reason: str, who: str = "claude") -> None:
    a, b = min(a, b), max(a, b)
    conn.execute(
        "INSERT INTO ref_links (a, b, kind, score, reason, created_by) VALUES (?, ?, ?, ?, ?, ?) "
        "ON CONFLICT(a, b, kind) DO UPDATE SET score = excluded.score, reason = excluded.reason",
        (a, b, kind, round(score, 4), reason, who),
    )


def update_links(ref_ids: Optional[list[int]] = None) -> dict:
    """ref_ids(보통 방금 들어온 묶음)와 나머지 전체 사이의 디자인·내용 연결을 계산해 저장한다.

    ref_ids 가 없으면 전체를 다시 계산한다(자동 연결만 지우고 새로 만든다. Claude·병철이 단 insight 는 그대로).
    """
    refs = store.list_references()
    if not refs:
        return {"design": 0, "content": 0}
    pos = {r["id"]: i for i, r in enumerate(refs)}
    targets = [pos[i] for i in (ref_ids or [r["id"] for r in refs]) if i in pos]
    d_idx = _Index([design_text(r) for r in refs])
    c_idx = _Index([content_text(r) for r in refs])
    kws = [_kwset(r) for r in refs]

    made = {"design": set(), "content": set()}
    conn = get_conn()
    try:
        with conn:
            if ref_ids is None:
                conn.execute("DELETE FROM ref_links WHERE kind IN ('design', 'content')")
            for i in targets:
                ri = refs[i]
                # 디자인: 주제와 상관없이 닮은 것
                if d_idx.vecs[i]:
                    best = sorted(((s, j) for j, s in d_idx.scores(i).items() if s >= DESIGN_MIN), reverse=True)[:TOP_K]
                    for s, j in best:
                        _upsert(conn, ri["id"], refs[j]["id"], "design", s, "자동: 디자인 설명·분류축이 비슷함")
                        made["design"].add(frozenset((ri["id"], refs[j]["id"])))
                # 내용: 서로 다른 주제끼리만 (같은 주제끼리는 이미 한 묶음이므로)
                if c_idx.vecs[i] or kws[i]:
                    text_s = c_idx.scores(i) if c_idx.vecs[i] else {}
                    cands = []
                    for j, rj in enumerate(refs):
                        if j == i or not ri["topic"] or not rj["topic"] or rj["topic"] == ri["topic"]:
                            continue
                        t = text_s.get(j, 0.0)
                        shared = kws[i] & kws[j]
                        if kws[i] and kws[j]:
                            jac = len(shared) / len(kws[i] | kws[j])
                            s = (1 - KEYWORD_WEIGHT) * t + KEYWORD_WEIGHT * jac
                        else:
                            s = t
                        if s >= CONTENT_MIN:
                            cands.append((s, j, shared))
                    for s, j, shared in sorted(cands, key=lambda x: x[0], reverse=True)[:TOP_K]:
                        reason = ("자동: 겹치는 키워드 " + ", ".join(sorted(shared))) if shared else "자동: 내용 설명이 비슷함"
                        _upsert(conn, ri["id"], refs[j]["id"], "content", s, reason)
                        made["content"].add(frozenset((ri["id"], refs[j]["id"])))
    finally:
        conn.close()
    return {k: len(v) for k, v in made.items()}  # 계산한 쌍의 수


def add_insight(a: int, b: int, reason: str, who: str = "claude", score: float = 1.0) -> dict:
    """사람(또는 Claude)이 읽고 판단한 연결. 이유는 필수 — 나중에 게시물을 만들 때 그대로 쓰인다."""
    reason = (reason or "").strip()
    if not reason:
        raise store.ReferenceRuleError("insight 연결에는 이유를 적어야 합니다.")
    if a == b:
        raise store.ReferenceRuleError("같은 게시물끼리는 연결할 수 없습니다.")
    for x in (a, b):
        if store.get_reference(x) is None:
            raise store.ReferenceRuleError(f"id={x} 인 레퍼런스가 없습니다.")
    score = max(0.0, min(1.0, float(score)))
    conn = get_conn()
    try:
        with conn:
            _upsert(conn, a, b, "insight", score, reason, who)
        row = conn.execute("SELECT * FROM ref_links WHERE a = ? AND b = ? AND kind = 'insight'",
                           (min(a, b), max(a, b))).fetchone()
        return dict(row)
    finally:
        conn.close()


def delete_link(link_id: int) -> None:
    conn = get_conn()
    try:
        with conn:
            if conn.execute("DELETE FROM ref_links WHERE id = ?", (link_id,)).rowcount == 0:
                raise store.ReferenceRuleError(f"id={link_id} 인 연결이 없습니다.")
    finally:
        conn.close()


# ---------------------------------------------------------------- 읽기

def _brief(r: dict) -> dict:
    keys = ("id", "topic", "title", "image_url", "design_desc", "content_desc", "description", "keywords",
            "permalink", "rank", "seen_count", "batch", "medium", "site", "author")
    return {k: r.get(k) for k in keys}


def related(ref_id: int, limit: int = 10) -> dict:
    """이 게시물과 디자인이 닮은 것 / 내용이 이어지는 것(다른 주제) / insight 연결."""
    if store.get_reference(ref_id) is None:
        raise store.ReferenceRuleError(f"id={ref_id} 인 레퍼런스가 없습니다.")
    conn = get_conn()
    try:
        rows = conn.execute(
            "SELECT * FROM ref_links WHERE a = ? OR b = ? ORDER BY score DESC", (ref_id, ref_id)).fetchall()
    finally:
        conn.close()
    out = {"design": [], "content": [], "insight": []}
    for l in rows:
        other = store.get_reference(l["b"] if l["a"] == ref_id else l["a"])
        if other and len(out[l["kind"]]) < limit:
            out[l["kind"]].append({"link_id": l["id"], "score": l["score"], "reason": l["reason"],
                                   "by": l["created_by"], "ref": _brief(other)})
    return out


def list_links(kind: Optional[str] = None, batch: Optional[str] = None, min_score: float = 0.0,
               limit: int = 50) -> list[dict]:
    """내용·insight 연결 목록(점수 순). batch 를 주면 그 묶음 게시물이 낀 연결만."""
    kinds = [kind] if kind else ["content", "insight"]
    conn = get_conn()
    try:
        marks = ",".join("?" * len(kinds))
        sql = f"SELECT l.* FROM ref_links l WHERE l.kind IN ({marks}) AND l.score >= ?"
        params = [*kinds, min_score]
        if batch:
            sql += (" AND (l.a IN (SELECT id FROM refs WHERE batch = ? OR last_batch = ?)"
                    " OR l.b IN (SELECT id FROM refs WHERE batch = ? OR last_batch = ?))")
            params += [batch] * 4
        sql += " ORDER BY CASE l.kind WHEN 'insight' THEN 0 ELSE 1 END, l.score DESC LIMIT ?"
        params.append(limit)
        rows = conn.execute(sql, params).fetchall()
    finally:
        conn.close()
    cache = {}

    def get(i):
        if i not in cache:
            cache[i] = store.get_reference(i)
        return cache[i]

    return [{"link_id": l["id"], "kind": l["kind"], "score": l["score"], "reason": l["reason"], "by": l["created_by"],
             "a": _brief(get(l["a"])), "b": _brief(get(l["b"]))} for l in rows if get(l["a"]) and get(l["b"])]


def design_groups(threshold: float = 0.3, min_size: int = 2) -> list[dict]:
    """디자인이 닮은 게시물끼리 묶은 '디자인 모음'.

    방법(대표 뽑기): 닮은 짝이 가장 많은 게시물을 대표로 세우고, 대표와 threshold 이상 닮은 것들을
    한 모음으로 묶는다. 묶인 것은 빼고 다음 대표를 찾는다. (줄줄이 이어져 거대한 한 덩어리가 되는 것을 막는다)
    """
    conn = get_conn()
    try:
        rows = conn.execute("SELECT a, b, score FROM ref_links WHERE kind = 'design' AND score >= ?",
                            (threshold,)).fetchall()
    finally:
        conn.close()
    nb = defaultdict(dict)
    for a, b, s in rows:
        nb[a][b] = s
        nb[b][a] = s
    used, groups = set(), []
    for leader in sorted(nb, key=lambda x: (-len(nb[x]), x)):
        if leader in used:
            continue
        members = [leader] + [m for m, _ in sorted(nb[leader].items(), key=lambda x: -x[1]) if m not in used]
        if len(members) < min_size:
            continue
        used.update(members)
        refs = [store.get_reference(m) for m in members]
        refs = [r for r in refs if r]
        groups.append({
            "leader": leader,
            "size": len(refs),
            "label": _group_label(refs),
            "topics": dict(Counter(r["topic"] or "(주제 없음)" for r in refs)),
            "members": [dict(_brief(r), score=(1.0 if r["id"] == leader else nb[leader].get(r["id"])))
                        for r in refs],
        })
    return groups


def _group_label(refs: list[dict]) -> str:
    """모음의 이름표: 절반 이상에 나오는 분류축 값, 없으면 디자인 설명에 자주 나오는 낱말."""
    vals = Counter(v for r in refs for v in set((r.get("axes_labeled") or {}).values()))
    common = [v for v, c in vals.most_common(3) if c >= max(2, len(refs) / 2)]
    if common:
        return " · ".join(common)
    words = Counter(w for r in refs for w in set(re.findall(r"[가-힣A-Za-z]{2,}", design_text(r))))
    return " · ".join(w for w, c in words.most_common(3) if c >= 2) or "비슷한 디자인"


# ---------------------------------------------------------------- 연결을 따라 만드는 조합

def linked_combination(min_topics: int = 3, min_per: int = 1, max_per: int = 2, seed: Optional[int] = None,
                       start_id: Optional[int] = None, topics: Optional[list[str]] = None) -> dict:
    """내용 연결을 따라가며 서로 다른 주제 min_topics 개 이상 × 주제당 1~2개를 모은다.

    1) 출발 게시물을 고른다(start_id 또는 연결이 많은 것 중 무작위)
    2) 아직 안 쓴 주제마다, 지금까지 모은 것들과 가장 강하게 이어진 게시물을 뽑는다(강할수록 잘 뽑힘)
    3) 모은 것들 사이의 연결 이유를 함께 돌려준다 → 새 게시물의 뼈대
    4) 출발 게시물과 디자인이 닮은 것들을 '디자인 참고'로 붙인다
    """
    rng = random.Random(seed)
    pool = [r for r in store.list_references() if r["topic"] and (not topics or r["topic"] in topics)]
    by_id = {r["id"]: r for r in pool}
    by_topic = defaultdict(list)
    for r in pool:
        by_topic[r["topic"]].append(r["id"])
    if len([t for t, ids in by_topic.items() if len(ids) >= min_per]) < min_topics:
        raise store.ReferenceRuleError(f"주제가 {min_topics}개 이상 있어야 합니다. 지금: "
                                       f"{ {t: len(v) for t, v in by_topic.items()} }")

    conn = get_conn()
    try:
        rows = conn.execute("SELECT a, b, kind, score, reason FROM ref_links WHERE kind IN ('content', 'insight')").fetchall()
    finally:
        conn.close()
    strength = defaultdict(dict)   # id → {id: (강도, 이유)}
    for a, b, kind, s, reason in rows:
        if a in by_id and b in by_id:
            w = s + (1.0 if kind == "insight" else 0.0)   # 사람이 판단한 연결을 더 무겁게
            for x, y in ((a, b), (b, a)):
                if w > strength[x].get(y, (0, ""))[0]:
                    strength[x][y] = (w, reason)

    if start_id is not None:
        if start_id not in by_id:
            raise store.ReferenceRuleError(f"id={start_id} 인 레퍼런스가 없거나 주제가 없습니다.")
        start = start_id
    else:
        ids = list(by_id)
        start = rng.choices(ids, weights=[1 + len(strength[i]) for i in ids])[0]

    chosen = [start]
    used_topics = [by_id[start]["topic"]]
    # 출발 주제에서 1개 더 뽑을지
    if max_per > 1 and rng.random() < 0.5:
        more = [(strength[start].get(j, (0,))[0], j) for j in by_topic[used_topics[0]] if j != start]
        more = [m for m in more if m[0] > 0]
        if more:
            chosen.append(max(more)[1])
    want = rng.randint(min_topics, len(by_topic))
    others = [t for t in by_topic if t not in used_topics]
    rng.shuffle(others)
    for t in others:
        if len(used_topics) >= want:
            break
        cand = [j for j in by_topic[t] if j not in chosen]
        if not cand:
            continue
        ws = [sum(strength[c].get(j, (0,))[0] for c in chosen) for j in cand]
        k = rng.randint(min_per, min(max_per, len(cand)))
        picked = []
        for _ in range(k):
            wts = [w + 0.05 for w in ws]  # 연결이 없어도 아주 낮은 확률로는 뽑힐 수 있게
            i = rng.choices(range(len(cand)), weights=wts)[0]
            picked.append(cand.pop(i))
            ws.pop(i)
        chosen += picked
        used_topics.append(t)

    if len(used_topics) < min_topics:
        raise store.ReferenceRuleError("연결을 따라 주제를 충분히 모으지 못했습니다. 다시 시도하거나 무작위 조합을 쓰세요.")
    why = []
    for x, y in itertools.combinations(chosen, 2):
        if y in strength[x]:
            why.append({"a": x, "b": y, "strength": round(strength[x][y][0], 3), "reason": strength[x][y][1]})
    why.sort(key=lambda w: -w["strength"])

    groups = defaultdict(list)
    for i in chosen:
        groups[by_id[i]["topic"]].append(_brief(by_id[i]))
    design_ref = related(start, limit=3)["design"]
    return {
        "start": start,
        "topics": list(groups),
        "groups": [{"topic": t, "items": items} for t, items in groups.items()],
        "why": why,
        "design_reference": [d["ref"] | {"score": d["score"]} for d in design_ref],
        "linked_ratio": round(len({i for w in why for i in (w["a"], w["b"])}) / len(chosen), 2),
    }
