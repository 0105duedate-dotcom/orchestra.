"""레퍼런스 모듈의 저장 로직.

한 줄(refs 테이블) = 이미지 사본 1장 + 그 이미지의 설명 + 주제(영화·철학·음악·책). 같은 id로 묶여 있다(커플링).
- 이미지: data/references/<내용 지문 16자>.<확장자> 로 사본 저장 (개인 참고용, 외부 공유 안 함)
- 설명: 자연어 description + 분류축 값(axes). 검색은 이 글로 한다
- 수집 경로 두 가지: ① Meta가 만든 엑셀을 가져오기(collect.py, 설명은 Meta 것) ② 병철이 화면에서 이미지 업로드
  (설명이 없으면 Claude가 MCP로 이미지를 직접 보고 붙인다). 설명은 병철이 화면에서 고칠 수 있다
- 조합: 서로 다른 주제 3개 이상 × 주제당 1~2개로 묶는다 (make_combinations)
"""
import base64
import binascii
import hashlib
import json
import math
import re
from collections import Counter
from pathlib import Path
from typing import Optional
from urllib.parse import urlsplit, urlunsplit

import itertools
import random

from app.core.db import DB_PATH, REF_TOPICS, get_conn

STAGE = "레퍼런스"
MEDIUMS = ("게시물", "글")  # 인스타그램 게시물 / 웹에서 읽은 인문학·철학 글
IMAGE_DIR = DB_PATH.parent / "references"
MAX_IMAGE_BYTES = 15 * 1024 * 1024

# 파일 앞부분(매직 넘버)으로 이미지 종류를 판별한다. 확장자는 믿지 않는다.
_MAGIC = (
    (b"\xff\xd8\xff", "image/jpeg", "jpg"),
    (b"\x89PNG\r\n\x1a\n", "image/png", "png"),
    (b"GIF87a", "image/gif", "gif"),
    (b"GIF89a", "image/gif", "gif"),
)


class ReferenceRuleError(ValueError):
    """레퍼런스 모듈 규칙 위반. API는 400, MCP는 도구 오류로 돌려준다."""


class DuplicateReference(ReferenceRuleError):
    def __init__(self, msg: str, existing_id: int):
        super().__init__(msg)
        self.existing_id = existing_id


def _clean(s: Optional[str]) -> Optional[str]:
    s = (s or "").strip()
    return s or None


def _sniff(data: bytes) -> tuple[str, str]:
    for magic, mime, ext in _MAGIC:
        if data.startswith(magic):
            return mime, ext
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp", "webp"
    raise ReferenceRuleError("이미지 파일이 아닙니다 (jpg, png, webp, gif 만 받습니다).")


def normalize_permalink(url: Optional[str]) -> Optional[str]:
    """인스타 링크의 공유용 꼬리(?igsh=...)를 떼어 같은 게시물이면 같은 문자열이 되게 한다."""
    url = _clean(url)
    if not url:
        return None
    if not re.match(r"^https?://", url, re.I):
        raise ReferenceRuleError("링크는 http:// 또는 https:// 로 시작해야 합니다.")
    parts = urlsplit(url)
    host = parts.netloc.lower()
    if host.endswith("instagram.com"):
        host = "www.instagram.com"
        path = parts.path if parts.path.endswith("/") else parts.path + "/"
        return urlunsplit(("https", host, path, "", ""))
    return url


def decode_image(data_b64: str) -> bytes:
    """'data:image/png;base64,....' 형태나 순수 base64 모두 받는다."""
    if not data_b64:
        raise ReferenceRuleError("이미지가 없습니다.")
    if data_b64.startswith("data:"):
        data_b64 = data_b64.split(",", 1)[-1]
    try:
        data = base64.b64decode(data_b64, validate=False)
    except (binascii.Error, ValueError):
        raise ReferenceRuleError("이미지 데이터를 읽을 수 없습니다.") from None
    if not data:
        raise ReferenceRuleError("이미지가 비어 있습니다.")
    if len(data) > MAX_IMAGE_BYTES:
        raise ReferenceRuleError(f"이미지가 너무 큽니다 (최대 {MAX_IMAGE_BYTES // 1024 // 1024}MB).")
    return data


# ---------------------------------------------------------------- 분류축

def list_axes(include_inactive: bool = False) -> list[dict]:
    conn = get_conn()
    try:
        sql = "SELECT * FROM ref_axes" + ("" if include_inactive else " WHERE active = 1") + " ORDER BY sort, id"
        return [dict(r) for r in conn.execute(sql)]
    finally:
        conn.close()


def save_axes(axes: list[dict]) -> list[dict]:
    """화면의 분류축 편집 결과를 통째로 받는다. [{id?, label, hint}] 순서가 곧 표시 순서.

    목록에서 빠진 기존 축은 지우지 않고 숨긴다(이미 적힌 값은 남는다).
    """
    labels = [_clean(a.get("label")) for a in axes]
    if any(not l for l in labels):
        raise ReferenceRuleError("분류축 이름은 비어 있을 수 없습니다.")
    if len(set(labels)) != len(labels):
        raise ReferenceRuleError("같은 이름의 분류축이 두 개 있습니다.")
    conn = get_conn()
    try:
        with conn:
            existing = {r["id"]: dict(r) for r in conn.execute("SELECT * FROM ref_axes")}
            keep = set()
            # 이름 UNIQUE 충돌을 피하려고 먼저 모두 숨기고 임시 이름을 준다.
            for aid in existing:
                conn.execute("UPDATE ref_axes SET label = '__tmp__' || id, active = 0 WHERE id = ?", (aid,))
            for i, (a, label) in enumerate(zip(axes, labels)):
                aid = a.get("id")
                if aid in existing:
                    conn.execute("UPDATE ref_axes SET label = ?, hint = ?, sort = ?, active = 1 WHERE id = ?",
                                 (label, _clean(a.get("hint")), i, aid))
                    keep.add(aid)
                else:
                    revived = next((k for k, v in existing.items() if v["label"] == label and k not in keep), None)
                    if revived is not None:  # 예전에 숨긴 같은 이름 축은 되살린다
                        conn.execute("UPDATE ref_axes SET label = ?, hint = ?, sort = ?, active = 1 WHERE id = ?",
                                     (label, _clean(a.get("hint")), i, revived))
                        keep.add(revived)
                    else:
                        conn.execute("INSERT INTO ref_axes (label, hint, sort) VALUES (?, ?, ?)",
                                     (label, _clean(a.get("hint")), i))
            for aid, v in existing.items():  # 숨긴 축은 원래 이름으로 돌려 둔다
                if aid not in keep:
                    conn.execute("UPDATE ref_axes SET label = ? WHERE id = ?", (v["label"], aid))
    finally:
        conn.close()
    return list_axes()


def _axes_by_label() -> dict[str, int]:
    return {a["label"]: a["id"] for a in list_axes()}


def axes_from_labels(values: dict[str, str]) -> dict[str, str]:
    """{축 이름: 값} → {축 id(문자열): 값}. 모르는 이름이면 오류."""
    by_label = _axes_by_label()
    unknown = [k for k in values if k not in by_label]
    if unknown:
        raise ReferenceRuleError(f"모르는 분류축 {unknown}. 지금 분류축: {list(by_label)}")
    return {str(by_label[k]): v.strip() for k, v in values.items() if v and v.strip()}


# ---------------------------------------------------------------- 저장·조회

def _row(r, axes_map: Optional[dict[int, str]] = None) -> dict:
    d = dict(r)
    raw = json.loads(d["axes"] or "{}")
    axes_map = axes_map if axes_map is not None else {a["id"]: a["label"] for a in list_axes(include_inactive=True)}
    d["axes"] = raw
    d["axes_labeled"] = {axes_map.get(int(k), f"#{k}"): v for k, v in raw.items()}
    d["image_url"] = f"/api/references/{d['id']}/image" if d["image_file"] else None
    d["keywords"] = json.loads(d.get("keywords") or "[]")
    d["status"] = "완료" if (d["description"] or d.get("design_desc") or d.get("content_desc")) else "설명 대기"
    return d


def clean_keywords(v) -> list[str]:
    """['그리움', '시간'] 또는 '그리움, 시간 #기억' → ['그리움', '시간', '기억'] (중복 제거, 순서 유지)."""
    if v is None:
        return []
    items = v if isinstance(v, (list, tuple)) else re.split(r"[,，、/#\n]+", str(v))
    out = []
    for x in items:
        x = str(x).strip().lstrip("#").strip()
        if x and x not in out:
            out.append(x)
    return out


def image_path(ref: dict) -> Optional[Path]:
    return IMAGE_DIR / ref["image_file"] if ref.get("image_file") else None


def get_reference(ref_id: int) -> Optional[dict]:
    conn = get_conn()
    try:
        r = conn.execute("SELECT * FROM refs WHERE id = ?", (ref_id,)).fetchone()
        return _row(r) if r else None
    finally:
        conn.close()


def list_references(status: Optional[str] = None, limit: Optional[int] = None,
                    topic: Optional[str] = None, batch: Optional[str] = None,
                    medium: Optional[str] = None) -> list[dict]:
    """최신순. status='설명 대기' 또는 '완료', topic='영화' 등, batch='2026-09-25' (그 묶음에 들어오거나 다시 보인 것),
    medium='게시물'(인스타그램) 또는 '글'(웹에서 읽은 글)."""
    where, params = [], []
    if medium:
        if medium not in MEDIUMS:
            raise ReferenceRuleError(f"medium 은 {MEDIUMS} 중 하나입니다.")
        where.append("medium = ?")
        params.append(medium)
    if batch:
        where.append("(batch = ? OR last_batch = ?)")
        params += [batch, batch]
    if status == "설명 대기":
        where.append("description IS NULL AND design_desc IS NULL AND content_desc IS NULL")
    elif status == "완료":
        where.append("(description IS NOT NULL OR design_desc IS NOT NULL OR content_desc IS NOT NULL)")
    elif status:
        raise ReferenceRuleError("status 는 '설명 대기' 또는 '완료' 입니다.")
    if topic == "(주제 없음)":
        where.append("topic IS NULL")
    elif topic:
        where.append("topic = ?")
        params.append(topic)
    sql = "SELECT * FROM refs" + (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY id DESC LIMIT ?"
    params.append(-1 if limit is None else limit)
    axes_map = {a["id"]: a["label"] for a in list_axes(include_inactive=True)}
    conn = get_conn()
    try:
        return [_row(r, axes_map) for r in conn.execute(sql, params)]
    finally:
        conn.close()


def list_batches() -> list[dict]:
    """수집 묶음 목록(최신 먼저): 묶음 이름, 새로 들어온 수, 다시 보인 수."""
    conn = get_conn()
    try:
        new = dict(conn.execute("SELECT batch, COUNT(*) FROM refs WHERE batch IS NOT NULL GROUP BY batch").fetchall())
        again = dict(conn.execute("SELECT last_batch, COUNT(*) FROM refs WHERE last_batch IS NOT NULL "
                                  "AND last_batch != IFNULL(batch, '') GROUP BY last_batch").fetchall())
    finally:
        conn.close()
    names = sorted(set(new) | set(again), reverse=True)
    return [{"batch": b, "new": new.get(b, 0), "seen_again": again.get(b, 0)} for b in names]


def topic_counts() -> dict[str, int]:
    """주제별 개수. 기본 네 주제는 0이어도 나온다."""
    conn = get_conn()
    try:
        got = {r[0]: r[1] for r in conn.execute("SELECT topic, COUNT(*) FROM refs GROUP BY topic")}
    finally:
        conn.close()
    out = {t: got.pop(t, 0) for t in REF_TOPICS}
    out.update({(k if k is not None else "(주제 없음)"): v for k, v in got.items()})
    return out


def save_image(data: bytes) -> tuple[str, str, str]:
    """이미지 사본을 저장하고 (파일 이름, 지문, 종류)를 돌려준다. 같은 이미지면 오류."""
    mime, ext = _sniff(data)
    sha = hashlib.sha256(data).hexdigest()
    conn = get_conn()
    try:
        dup = conn.execute("SELECT id FROM refs WHERE image_sha256 = ?", (sha,)).fetchone()
    finally:
        conn.close()
    if dup:
        raise DuplicateReference(f"같은 이미지가 이미 #{dup['id']} 로 저장돼 있습니다.", dup["id"])
    IMAGE_DIR.mkdir(parents=True, exist_ok=True)
    name = f"{sha[:16]}.{ext}"
    dest = IMAGE_DIR / name
    tmp = dest.with_suffix(dest.suffix + ".part")
    tmp.write_bytes(data)
    tmp.replace(dest)
    return name, sha, mime


def insert_reference(
    created_by: str,
    image: Optional[bytes] = None,
    topic: Optional[str] = None,
    title: Optional[str] = None,
    permalink: Optional[str] = None,
    author: Optional[str] = None,
    caption: Optional[str] = None,
    note: Optional[str] = None,
    description: Optional[str] = None,
    source: str = "upload",
    source_file: Optional[str] = None,
    design_desc: Optional[str] = None,
    content_desc: Optional[str] = None,
    keywords=None,
    rank: Optional[int] = None,
    popularity: Optional[str] = None,
    batch: Optional[str] = None,
    medium: str = "게시물",
    site: Optional[str] = None,
) -> dict:
    """한 줄을 만든다. 이미지는 있으면 사본을 저장한다. 같은 이미지·같은 링크면 DuplicateReference.

    디자인(design_desc)과 내용(content_desc·keywords)을 따로 받는다. description 은 전체 설명(선택).
    """
    link = normalize_permalink(permalink)
    if link:
        conn = get_conn()
        try:
            dup = conn.execute("SELECT id FROM refs WHERE permalink = ?", (link,)).fetchone()
        finally:
            conn.close()
        if dup:
            raise DuplicateReference(f"같은 게시물 링크가 이미 #{dup['id']} 로 저장돼 있습니다.", dup["id"])
    text_key = _clean(description) or _clean(design_desc) or _clean(content_desc)
    if not link and image is None and text_key:
        # 링크도 이미지도 없는 줄은 같은 주제·제목·설명이 이미 있으면 같은 것으로 본다.
        conn = get_conn()
        try:
            dup = conn.execute(
                "SELECT id FROM refs WHERE COALESCE(description, design_desc, content_desc) = ? "
                "AND IFNULL(topic, '') = ? AND IFNULL(title, '') = ?",
                (text_key, _clean(topic) or "", _clean(title) or "")).fetchone()
        finally:
            conn.close()
        if dup:
            raise DuplicateReference(f"같은 주제·제목·설명이 이미 #{dup['id']} 로 저장돼 있습니다.", dup["id"])
    name = sha = mime = None
    if image is not None:
        name, sha, mime = save_image(image)
    description = _clean(description)
    described = description or _clean(design_desc) or _clean(content_desc)
    conn = get_conn()
    try:
        try:
            with conn:
                cur = conn.execute(
                    "INSERT INTO refs (topic, title, image_file, image_sha256, image_mime, permalink, author, caption, "
                    "note, description, described_by, described_at, source, source_file, created_by, "
                    "design_desc, content_desc, keywords, rank, popularity, batch, last_batch, medium, site) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CASE WHEN ? IS NULL THEN NULL ELSE datetime('now', 'localtime') END, "
                    "?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (_clean(topic), _clean(title), name, sha, mime, link, _clean(author), _clean(caption), _clean(note),
                     description, created_by if described else None, described, source, source_file, created_by,
                     _clean(design_desc), _clean(content_desc),
                     json.dumps(clean_keywords(keywords), ensure_ascii=False), rank, _clean(popularity),
                     _clean(batch), _clean(batch), medium, _clean(site)),
                )
        except Exception:
            if name:
                (IMAGE_DIR / name).unlink(missing_ok=True)
            raise
        return _row(conn.execute("SELECT * FROM refs WHERE id = ?", (cur.lastrowid,)).fetchone())
    finally:
        conn.close()


def add_reference(
    image_b64: str,
    created_by: str = "byeong",
    permalink: Optional[str] = None,
    author: Optional[str] = None,
    caption: Optional[str] = None,
    note: Optional[str] = None,
    topic: Optional[str] = None,
    title: Optional[str] = None,
) -> dict:
    """화면 업로드: 이미지 사본을 저장하고 한 줄을 만든다. 설명은 비어 있는 채로('설명 대기') 시작한다."""
    return insert_reference(created_by, image=decode_image(image_b64), topic=topic, title=title,
                            permalink=permalink, author=author, caption=caption, note=note)


def update_reference(ref_id: int, who: str, **fields) -> dict:
    """permalink / author / caption / note / description / axes({축 id: 값}) 중 준 것만 고친다.

    description 이나 axes 를 고치면 그 설명의 작성자(described_by)가 who 로 바뀐다.
    """
    ref = get_reference(ref_id)
    if ref is None:
        raise ReferenceRuleError(f"id={ref_id} 인 레퍼런스가 없습니다.")
    sets, params = [], []
    for k in ("author", "caption", "note", "topic", "title", "popularity"):
        if k in fields:
            sets.append(f"{k} = ?")
            params.append(_clean(fields[k]))
    if "permalink" in fields:
        link = normalize_permalink(fields["permalink"])
        if link:
            conn = get_conn()
            try:
                dup = conn.execute("SELECT id FROM refs WHERE permalink = ? AND id != ?", (link, ref_id)).fetchone()
            finally:
                conn.close()
            if dup:
                raise DuplicateReference(f"같은 게시물 링크가 이미 #{dup['id']} 로 저장돼 있습니다.", dup["id"])
        sets.append("permalink = ?")
        params.append(link)
    touched_desc = False
    for k in ("description", "design_desc", "content_desc"):
        if k in fields:
            sets.append(f"{k} = ?")
            params.append(_clean(fields[k]))
            touched_desc = True
    if "keywords" in fields:
        sets.append("keywords = ?")
        params.append(json.dumps(clean_keywords(fields["keywords"]), ensure_ascii=False))
        touched_desc = True
    if "axes" in fields:
        valid = {str(a["id"]) for a in list_axes(include_inactive=True)}
        axes = {str(k): v.strip() for k, v in (fields["axes"] or {}).items() if v and v.strip()}
        bad = [k for k in axes if k not in valid]
        if bad:
            raise ReferenceRuleError(f"모르는 분류축 id {bad}")
        sets.append("axes = ?")
        params.append(json.dumps(axes, ensure_ascii=False))
        touched_desc = True
    if touched_desc:
        sets += ["described_by = ?", "described_at = datetime('now', 'localtime')"]
        params.append(who)
    if not sets:
        return ref
    sets.append("updated_at = datetime('now', 'localtime')")
    conn = get_conn()
    try:
        with conn:
            conn.execute(f"UPDATE refs SET {', '.join(sets)} WHERE id = ?", (*params, ref_id))
    finally:
        conn.close()
    return get_reference(ref_id)


def mark_seen(ref_id: int, batch: Optional[str], rank: Optional[int] = None,
              popularity: Optional[str] = None, fill: Optional[dict] = None) -> dict:
    """이미 있는 게시물이 새 묶음에 다시 인기 게시물로 올라왔을 때: 순위·묶음·재등장 횟수를 갱신한다.

    fill 로 준 칸(디자인·내용·키워드 등)은 비어 있을 때만 채운다(사람이 고친 설명을 덮어쓰지 않게).
    같은 묶음을 두 번 가져오면 횟수는 늘지 않는다.
    """
    ref = get_reference(ref_id)
    if ref is None:
        raise ReferenceRuleError(f"id={ref_id} 인 레퍼런스가 없습니다.")
    sets, params = [], []
    if batch and batch != ref.get("last_batch") and batch != ref.get("batch"):
        sets += ["seen_count = seen_count + 1", "last_batch = ?"]
        params.append(batch)
    if rank is not None:
        sets.append("rank = ?")
        params.append(rank)
    if _clean(popularity):
        sets.append("popularity = ?")
        params.append(_clean(popularity))
    for k, v in (fill or {}).items():
        if k == "keywords":
            if not ref["keywords"] and clean_keywords(v):
                sets.append("keywords = ?")
                params.append(json.dumps(clean_keywords(v), ensure_ascii=False))
        elif k in ("design_desc", "content_desc", "description", "title", "author", "caption") and not ref.get(k) and _clean(v):
            sets.append(f"{k} = ?")
            params.append(_clean(v))
    if sets:
        sets.append("updated_at = datetime('now', 'localtime')")
        conn = get_conn()
        try:
            with conn:
                conn.execute(f"UPDATE refs SET {', '.join(sets)} WHERE id = ?", (*params, ref_id))
        finally:
            conn.close()
    return get_reference(ref_id)


def describe(ref_id: int, description: str, axes_by_label: dict[str, str], who: str = "claude") -> dict:
    """Claude가 이미지를 보고 설명과 분류축 값을 붙인다."""
    description = _clean(description)
    if not description:
        raise ReferenceRuleError("설명은 비어 있을 수 없습니다.")
    return update_reference(ref_id, who, description=description, axes=axes_from_labels(axes_by_label or {}))


def delete_reference(ref_id: int) -> None:
    ref = get_reference(ref_id)
    if ref is None:
        raise ReferenceRuleError(f"id={ref_id} 인 레퍼런스가 없습니다.")
    conn = get_conn()
    try:
        with conn:
            conn.execute("DELETE FROM refs WHERE id = ?", (ref_id,))
    finally:
        conn.close()
    if image_path(ref):
        image_path(ref).unlink(missing_ok=True)


# ---------------------------------------------------------------- 문장 검색
# 원하는 느낌을 문장으로 쓰면, 저장된 설명과 글자 조각이 얼마나 겹치는지로 순위를 매긴다.
# (한국어 형태소 분석기 없이: 단어마다 2~3글자 조각을 만들어 비교하는 TF-IDF 방식)

def _grams(text: str) -> Counter:
    grams = Counter()
    for word in re.findall(r"[0-9A-Za-z가-힣]+", (text or "").lower()):
        if len(word) == 1:
            grams[word] += 1
            continue
        for n in (2, 3):
            for i in range(len(word) - n + 1):
                grams[word[i:i + n]] += 1
    return grams


def _doc_text(r: dict) -> str:
    axes = " ".join(f"{k} {v}" for k, v in r["axes_labeled"].items())
    return " ".join(filter(None, [r["topic"], r["title"], r["description"], r.get("design_desc"),
                                  r.get("content_desc"), " ".join(r.get("keywords") or []), axes, r["note"], r["caption"]]))


def search(query: str, limit: int = 30, topic: Optional[str] = None,
           pool: Optional[list[dict]] = None) -> list[dict]:
    """문장과 가까운 순. 각 결과에 score(0~1)를 붙인다. 설명이 빈약한 이미지는 잘 안 걸린다."""
    q = _grams(query)
    if not q:
        return []
    refs = pool if pool is not None else list_references(topic=topic)
    docs = [_grams(_doc_text(r)) for r in refs]
    n = len(docs)
    df = Counter(g for d in docs for g in d)
    idf = {g: math.log((n + 1) / (c + 1)) + 1 for g, c in df.items()}

    def vec(c: Counter) -> dict:
        v = {g: (1 + math.log(tf)) * idf.get(g, math.log(n + 1) + 1) for g, tf in c.items()}
        norm = math.sqrt(sum(x * x for x in v.values())) or 1.0
        return {g: x / norm for g, x in v.items()}

    qv = vec(q)
    scored = []
    for r, d in zip(refs, docs):
        if not d:
            continue
        dv = vec(d)
        s = sum(w * dv.get(g, 0.0) for g, w in qv.items())
        if s > 0:
            scored.append({**r, "score": round(s, 4)})
    scored.sort(key=lambda x: x["score"], reverse=True)
    return scored[:limit]


# ---------------------------------------------------------------- 주제 조합
# 규칙: 서로 다른 주제를 min_topics 개 이상(기본 3) 고르고, 고른 주제마다 1~2개씩 뽑아 한 묶음을 만든다.
# 예) 영화 1 + 철학 2 + 음악 1  /  영화 2 + 음악 1 + 책 1 + 철학 1
#
# 경우의 수(참고용): 주제 t 에 n_t 개가 있으면, 그 주제에서 1~2개 고르는 방법은 C(n_t,1) + C(n_t,2).
# 전체 = (주제 min_topics 개 이상을 고르는 모든 경우) 각각에 대해 위 값을 곱해 더한 것.

def _ways_per_topic(n: int, min_per: int, max_per: int) -> int:
    return sum(math.comb(n, k) for k in range(min_per, max_per + 1))


def count_combinations(pool_by_topic: dict[str, list], min_topics: int = 3, max_topics: Optional[int] = None,
                       min_per: int = 1, max_per: int = 2) -> int:
    topics = [t for t, items in pool_by_topic.items() if len(items) >= min_per]
    max_topics = min(max_topics or len(topics), len(topics))
    total = 0
    for k in range(min_topics, max_topics + 1):
        for chosen in itertools.combinations(topics, k):
            prod = 1
            for t in chosen:
                prod *= _ways_per_topic(len(pool_by_topic[t]), min_per, max_per)
            total += prod
    return total


def make_combinations(
    n: int = 5,
    min_topics: int = 3,
    max_topics: Optional[int] = None,
    min_per: int = 1,
    max_per: int = 2,
    topics: Optional[list[str]] = None,
    query: Optional[str] = None,
    seed: Optional[int] = None,
    only_described: bool = False,
) -> dict:
    """주제가 섞인 조합을 n 개 만든다. 서로 겹치지 않는(같은 구성이 아닌) 조합만 돌려준다.

    - topics: 쓸 주제를 제한 (기본: 레퍼런스가 있는 모든 주제)
    - query: 원하는 느낌 문장. 주면 그 문장과 가까운 것이 더 잘 뽑힌다 (가까울수록 뽑힐 확률↑)
    - seed: 같은 값을 주면 같은 결과 (다시 보기용)
    """
    if min_per < 1 or max_per < min_per:
        raise ReferenceRuleError("주제당 개수는 1 이상이고, 최대가 최소보다 작을 수 없습니다.")
    if min_topics < 1:
        raise ReferenceRuleError("최소 주제 수는 1 이상이어야 합니다.")
    pool = list_references(status="완료" if only_described else None)
    pool = [r for r in pool if r["topic"]]
    if topics:
        pool = [r for r in pool if r["topic"] in topics]

    weight = {r["id"]: 1.0 for r in pool}
    if query and query.strip():
        for r in search(query, limit=len(pool) or 1, pool=pool):
            weight[r["id"]] = 1.0 + 9.0 * r["score"]  # 가장 가까운 것은 최대 10배 잘 뽑힌다

    by_topic: dict[str, list[dict]] = {}
    for r in pool:
        by_topic.setdefault(r["topic"], []).append(r)
    usable = sorted((t for t, items in by_topic.items() if len(items) >= min_per),
                    key=lambda t: (REF_TOPICS.index(t) if t in REF_TOPICS else 99, t))
    counts = {t: len(by_topic.get(t, [])) for t in usable}
    if len(usable) < min_topics:
        raise ReferenceRuleError(
            f"주제가 {min_topics}개 이상 있어야 조합할 수 있습니다. 지금 쓸 수 있는 주제: "
            f"{counts or '없음'}")
    max_topics = min(max_topics or len(usable), len(usable))
    if max_topics < min_topics:
        raise ReferenceRuleError("최대 주제 수가 최소 주제 수보다 작습니다.")
    total = count_combinations(by_topic, min_topics, max_topics, min_per, max_per)

    rng = random.Random(seed)

    def pick(items: list[dict], k: int) -> list[dict]:
        # 가중치 있는 비복원 추출 (가까운 것이 먼저 뽑히기 쉽다)
        items, chosen = list(items), []
        for _ in range(k):
            ws = [weight[i["id"]] for i in items]
            i = rng.choices(range(len(items)), weights=ws)[0]
            chosen.append(items.pop(i))
        return chosen

    seen, combos = set(), []
    attempts = 0
    while len(combos) < min(n, total) and attempts < n * 50:
        attempts += 1
        k = rng.randint(min_topics, max_topics)
        chosen_topics = rng.sample(usable, k)
        groups = []
        for t in sorted(chosen_topics, key=usable.index):
            m = rng.randint(min_per, min(max_per, len(by_topic[t])))
            groups.append({"topic": t, "items": pick(by_topic[t], m)})
        key = frozenset(i["id"] for g in groups for i in g["items"])
        if key in seen:
            continue
        seen.add(key)
        combos.append({
            "topics": [g["topic"] for g in groups],
            "size": len(key),
            "groups": groups,
        })
    return {
        "rule": {"min_topics": min_topics, "max_topics": max_topics, "min_per": min_per, "max_per": max_per},
        "topic_counts": counts,
        "possible": total,
        "seed": seed,
        "query": query,
        "combinations": combos,
    }
