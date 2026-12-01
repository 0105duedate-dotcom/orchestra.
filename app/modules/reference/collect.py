"""레퍼런스 수집: Meta가 만든 JSON(+이미지 폴더) 또는 엑셀(.xlsx)을 읽어 refs 테이블에 넣는다.

권장: C:\\orchestra\\inbox\\<묶음 이름>\\ 폴더에 목록.json 1개 + 이미지 파일들. JSON 의 "이미지" 칸에 파일 이름.
아래는 엑셀에 대한 설명.

엑셀 모양은 느슨하게 받는다.
- 열 이름은 여러 표현을 알아듣는다 (예: '주제'·'카테고리'·'분류' 모두 주제 열)
- 주제 열이 없으면 시트 이름을 주제로 본다 (시트가 '영화', '음악' 처럼 나뉘어 있을 때)
- 이미지는 세 가지 중 있는 것을 쓴다:
  ① 셀 위에 붙여 넣은 그림(그 그림이 걸친 행에 연결)  ② 이미지 주소 열(내려받아 사본 저장)
  ③ 구글 시트식 =IMAGE("주소") 수식
- 같은 게시물 링크·같은 이미지가 이미 있으면 건너뛴다 (같은 엑셀을 두 번 넣어도 안전)

외부 라이브러리 없이 표준 라이브러리(zipfile + xml)만 쓴다. xlsx 는 XML 파일 몇 개를 zip 으로 묶은 것이다.
"""
import io
import json
import posixpath
import datetime as dt
import re
import threading
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path
from typing import Optional
from xml.etree import ElementTree as ET

from app.core import memory
from app.core.db import REF_TOPICS
from app.modules.reference import store

NS = {
    "m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    "rel": "http://schemas.openxmlformats.org/package/2006/relationships",
    "xdr": "http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing",
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
}
R_ID = "{%s}id" % NS["r"]
R_EMBED = "{%s}embed" % NS["r"]

# 열 이름 → 내부 이름. 비교할 때는 공백·기호를 빼고 소문자로 맞춘다.
HEADER_ALIASES = {
    "topic": ["주제", "카테고리", "분류", "종류", "장르", "topic", "category"],
    "title": ["제목", "작품", "작품명", "이름", "대상", "title", "name"],
    "permalink": ["링크", "게시물링크", "게시물주소", "게시물url", "인스타링크", "url", "주소", "permalink", "link"],
    "author": ["게시자", "게시자id", "계정", "계정id", "아이디", "작성자", "author", "account", "username"],
    "description": ["설명", "자연어설명", "기준설명", "설명텍스트", "전체설명", "요약", "description", "desc"],
    "design_desc": ["디자인", "디자인설명", "디자인특징", "시각", "스타일", "design", "style"],
    "content_desc": ["내용", "내용설명", "메시지", "내용요약", "주제의식", "content", "message"],
    "keywords": ["키워드", "태그", "해시태그", "주제어", "keywords", "keyword", "tags", "hashtags"],
    "rank": ["순위", "인기순위", "랭킹", "rank", "ranking"],
    "popularity": ["좋아요", "좋아요수", "인기", "인기지표", "likes", "popularity"],
    "image": ["이미지", "이미지url", "이미지주소", "이미지링크", "사진", "썸네일", "image", "imageurl", "thumbnail"],
    "caption": ["캡션", "본문", "원문", "caption"],
    "note": ["메모", "비고", "note", "memo"],
    "medium": ["형태", "매체형태", "medium"],                      # 게시물(기본) / 글
    "site": ["사이트", "실린곳", "게재처", "site", "publication"],  # 글이 실린 곳 (예: Aeon)
}
GEUL_WORDS = {"글", "article", "essay", "text", "에세이", "아티클", "칼럼"}
TOPIC_ALIASES = {
    "영화": ["영화", "movie", "movies", "film", "films", "cinema", "시네마"],
    "철학": ["철학", "philosophy", "사상"],
    "음악": ["음악", "music", "노래", "song", "songs", "앨범", "album"],
    "책": ["책", "도서", "book", "books", "문학", "독서", "소설"],
}
MAX_DOWNLOAD = store.MAX_IMAGE_BYTES


def _norm(s: str) -> str:
    return re.sub(r"[\s_\-·./()\[\]:]+", "", (s or "").strip().lower())


_HEADER_LOOKUP = {_norm(a): key for key, aliases in HEADER_ALIASES.items() for a in aliases}
_TOPIC_LOOKUP = {_norm(a): t for t, aliases in TOPIC_ALIASES.items() for a in aliases}


def normalize_topic(value: Optional[str]) -> Optional[str]:
    """'Movie', '영화 ' → '영화'. 모르는 값은 그대로(앞뒤 공백만 정리)."""
    v = (value or "").strip()
    if not v:
        return None
    return _TOPIC_LOOKUP.get(_norm(v), v)


# ---------------------------------------------------------------- xlsx 읽기

def _col_index(ref: str) -> int:
    """'C12' → 2 (0부터)."""
    letters = re.match(r"[A-Z]+", ref).group(0)
    n = 0
    for ch in letters:
        n = n * 26 + (ord(ch) - 64)
    return n - 1


def _row_index(ref: str) -> int:
    return int(re.search(r"\d+", ref).group(0)) - 1


def _rels(z: zipfile.ZipFile, part: str) -> dict[str, dict]:
    """part(예: xl/worksheets/sheet1.xml)의 관계 파일을 {rId: {target, type, external}} 로."""
    rels_path = posixpath.join(posixpath.dirname(part), "_rels", posixpath.basename(part) + ".rels")
    if rels_path not in z.namelist():
        return {}
    out = {}
    for r in ET.fromstring(z.read(rels_path)).findall("rel:Relationship", NS):
        external = r.get("TargetMode") == "External"
        target = r.get("Target")
        if not external:
            target = posixpath.normpath(posixpath.join(posixpath.dirname(part), target)) \
                if not target.startswith("/") else target.lstrip("/")
        out[r.get("Id")] = {"target": target, "type": r.get("Type", ""), "external": external}
    return out


def _formula_arg(formula: str, fn: str) -> Optional[str]:
    """=HYPERLINK("url", ...) / =IMAGE("url") 에서 첫 번째 문자열 인자."""
    m = re.match(rf'\s*{fn}\s*\(\s*"([^"]+)"', formula or "", re.I)
    return m.group(1) if m else None


def read_xlsx(data: bytes) -> list[dict]:
    """시트마다 {name, cells: {(행, 열): {"value", "link", "image_url"}}, images: {행: bytes}}."""
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise store.ReferenceRuleError("엑셀(.xlsx) 파일이 아닙니다. 옛 .xls 형식이면 .xlsx 로 다시 저장해 주세요.") from None
    names = set(z.namelist())
    if "xl/workbook.xml" not in names:
        raise store.ReferenceRuleError("엑셀(.xlsx) 파일이 아닙니다.")

    shared = []
    if "xl/sharedStrings.xml" in names:
        for si in ET.fromstring(z.read("xl/sharedStrings.xml")).findall("m:si", NS):
            shared.append("".join(t.text or "" for t in si.iter("{%s}t" % NS["m"])))

    wb = ET.fromstring(z.read("xl/workbook.xml"))
    wb_rels = _rels(z, "xl/workbook.xml")
    sheets = []
    for s in wb.findall("m:sheets/m:sheet", NS):
        part = wb_rels[s.get(R_ID)]["target"]
        root = ET.fromstring(z.read(part))
        rels = _rels(z, part)
        cells = {}
        for c in root.iter("{%s}c" % NS["m"]):
            ref, t = c.get("r"), c.get("t")
            v = c.find("m:v", NS)
            f = c.find("m:f", NS)
            if t == "s" and v is not None:
                value = shared[int(v.text)]
            elif t == "inlineStr":
                value = "".join(x.text or "" for x in c.iter("{%s}t" % NS["m"]))
            else:
                value = v.text if v is not None else None
            cell = {"value": (value or "").strip() or None, "link": None, "image_url": None}
            if f is not None and f.text:
                cell["link"] = _formula_arg(f.text, "HYPERLINK")
                cell["image_url"] = _formula_arg(f.text, "IMAGE")
            cells[(_row_index(ref), _col_index(ref))] = cell
        for h in root.findall("m:hyperlinks/m:hyperlink", NS):
            rel = rels.get(h.get(R_ID))
            if rel and rel["external"]:
                cells.setdefault((_row_index(h.get("ref")), _col_index(h.get("ref"))),
                                 {"value": None, "link": None, "image_url": None})["link"] = rel["target"]

        # 셀 위에 붙인 그림: 그림의 왼쪽 위 모서리가 걸친 행에 연결한다.
        images = {}
        for rel in rels.values():
            if not rel["type"].endswith("/drawing"):
                continue
            dpart = rel["target"]
            droot = ET.fromstring(z.read(dpart))
            drels = _rels(z, dpart)
            for anchor in list(droot):
                frm = anchor.find("xdr:from/xdr:row", NS)
                blip = anchor.find(".//a:blip", NS)
                if frm is None or blip is None:
                    continue
                media = drels.get(blip.get(R_EMBED))
                if media and not media["external"] and media["target"] in names:
                    images.setdefault(int(frm.text), z.read(media["target"]))
        sheets.append({"name": s.get("name"), "cells": cells, "images": images})
    return sheets


def _table(sheet: dict) -> tuple[Optional[int], dict[str, int], list[int]]:
    """앞쪽 5행 안에서 머리행을 찾는다. (머리행 번호, {내부이름: 열}, 데이터 행 번호들)."""
    cells = sheet["cells"]
    if not cells:
        return None, {}, []
    last_row = max(r for r, _ in cells)
    for hr in range(min(5, last_row + 1)):
        cols = {}
        for (r, c), cell in cells.items():
            if r == hr and cell["value"]:
                key = _HEADER_LOOKUP.get(_norm(cell["value"]))
                if key and key not in cols:
                    cols[key] = c
        if len(cols) >= 2:
            return hr, cols, list(range(hr + 1, last_row + 1))
    return None, {}, []


# ---------------------------------------------------------------- 이미지 내려받기

def download_image(url: str) -> bytes:
    if not re.match(r"^https?://", url or "", re.I):
        raise ValueError("이미지 주소가 http(s) 가 아닙니다")
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (orchestra reference import)"})
    with urllib.request.urlopen(req, timeout=15) as res:
        data = res.read(MAX_DOWNLOAD + 1)
    if len(data) > MAX_DOWNLOAD:
        raise ValueError("이미지가 너무 큽니다")
    store._sniff(data)  # 이미지가 아니면 오류
    return data


# ---------------------------------------------------------------- 가져오기 (공통)

SOURCE_LABEL = {"excel": "Meta 엑셀 가져오기", "json": "Meta JSON 가져오기"}


def _new_result(file_name: str) -> dict:
    return {"file": file_name, "sheets": [], "added": [], "skipped": [], "seen_again": [], "errors": [], "warnings": [],
            "images": {"embedded": 0, "file": 0, "downloaded": 0, "failed": 0, "none": 0}, "by_topic": {}}


def _int(v) -> Optional[int]:
    try:
        return int(float(str(v).replace(",", "").strip()))
    except (TypeError, ValueError):
        return None


def _apply_themes(result: dict, where: str, ref_id: int, row: dict, who: str) -> None:
    """JSON 항목의 "내용주제"를 주제 색인에 단다 (실패해도 게시물 저장은 그대로)."""
    if not row.get("themes"):
        return
    from app.modules.reference import themes  # 순환 import 를 피해 여기서
    try:
        themes.assign(ref_id, row["themes"], who)
        result["themed"] = result.get("themed", 0) + 1
    except store.ReferenceRuleError as e:
        result["warnings"].append(f"{where}: 내용주제를 달지 못함 — {e}")


def _save_row(result: dict, where: str, row: dict, source: str, file_name: str,
              image: Optional[bytes] = None, image_url: Optional[str] = None,
              download_images: bool = True, image_kind: str = "embedded", batch: Optional[str] = None,
              who: str = "meta") -> None:
    """한 줄(레퍼런스 하나)을 저장하고 결과 요약에 반영한다.

    row: topic / title / permalink / author / description / caption / note / axes({축 이름: 값})
    """
    image_note, kind = None, "none"
    if image is not None:
        kind = image_kind
    elif image_url and download_images:
        try:
            image = download_image(image_url)
            kind = "downloaded"
        except Exception as e:  # 이미지는 못 받아도 설명은 저장한다
            kind = "failed"
            image_note = f"이미지를 못 받음({type(e).__name__}): {image_url}"

    rank = _int(row.get("rank"))
    medium = "글" if str(row.get("medium") or "").strip().lower() in GEUL_WORDS else "게시물"
    try:
        ref = store.insert_reference(
            who, image=image, topic=normalize_topic(row.get("topic")), title=row.get("title"),
            permalink=row.get("permalink"), author=row.get("author"), caption=row.get("caption"),
            note="\n".join(filter(None, [row.get("note"), image_note])) or None,
            description=row.get("description"), source=source, source_file=file_name,
            design_desc=row.get("design_desc"), content_desc=row.get("content_desc"),
            keywords=row.get("keywords"), rank=rank, popularity=row.get("popularity"), batch=batch,
            medium=medium, site=row.get("site"),
        )
    except store.DuplicateReference as e:
        # 인기 게시물은 다음 묶음에도 또 올라온다 → 새로 만들지 않고 순위·재등장 횟수만 갱신
        store.mark_seen(e.existing_id, batch, rank=rank, popularity=row.get("popularity"),
                        fill={k: row.get(k) for k in ("design_desc", "content_desc", "keywords", "description",
                                                      "title", "author", "caption")})
        _apply_themes(result, where, e.existing_id, row, who)
        result["skipped"].append({"where": where, "reason": str(e), "existing_id": e.existing_id})
        result["seen_again"].append(e.existing_id)
        return
    except store.ReferenceRuleError as e:
        result["errors"].append({"where": where, "reason": str(e)})
        return

    # 분류축: 지금 있는 축 이름만 쓰고, 모르는 이름은 경고로 알려 준다.
    axes = row.get("axes") or {}
    if axes:
        known = {a["label"] for a in store.list_axes()}
        good = {k: str(v) for k, v in axes.items() if k in known and v not in (None, "")}
        unknown = [k for k in axes if k not in known]
        if unknown:
            result["warnings"].append(f"{where}: 모르는 분류축 {unknown} 은 건너뜀 (지금 분류축: {sorted(known)})")
        if good:
            ref = store.update_reference(ref["id"], "meta", axes=store.axes_from_labels(good))

    _apply_themes(result, where, ref["id"], row, who)
    result["added"].append(ref["id"])
    result["images"][kind] += 1  # 새로 저장된 것만 센다
    key = ref["topic"] or "(주제 없음)"
    result["by_topic"][key] = result["by_topic"].get(key, 0) + 1


def _finish(result: dict, source: str, record_note: bool, batch: Optional[str] = None,
            compute_links: bool = True) -> dict:
    """연결(디자인·내용)을 계산하고, 새로 들어온 게 있을 때만 기억 저장소에 Meta의 수집 기록을 남긴다."""
    from app.modules.reference import links  # 순환 import 를 피해 여기서

    result["batch"] = batch
    if not compute_links:
        return result
    touched = sorted(set(result["added"]) | set(result["seen_again"]))
    result["links"] = links.update_links(touched) if touched else {"design": 0, "content": 0}
    if record_note and result["added"]:
        topics = ", ".join(f"{k} {v}" for k, v in result["by_topic"].items()) or "없음"
        img = result["images"]
        label = "Claude 가 읽은 글 묶음" if result.get("who") == "claude" else SOURCE_LABEL[source]
        body = (f"[{label}] {result['file']}\n"
                f"- 새로 저장 {len(result['added'])}건 (주제별: {topics})\n"
                f"- 이미 있어 건너뜀 {len(result['skipped'])}건, 오류 {len(result['errors'])}건\n"
                f"- 이미지: 파일 {img['file']}, 엑셀 안 그림 {img['embedded']}, 주소로 내려받음 {img['downloaded']}, "
                f"실패 {img['failed']}, 없음 {img['none']}\n"
                f"- 레퍼런스 id: {result['added'][0]}~{result['added'][-1]}\n"
                f"- 이전 묶음에도 있던 인기 게시물 {len(result['seen_again'])}건 (순위·재등장 횟수 갱신)\n"
                f"- 자동 연결: 디자인 {result['links']['design']}쌍, 내용(다른 주제끼리) {result['links']['content']}쌍")
        if batch:
            body = body.replace("\n", f" · 묶음 {batch}\n", 1)
        if result.get("themed"):
            body += f"\n- 내용주제를 단 것 {result['themed']}건"
        result["note_id"] = memory.add_note(who=result.get("who", "meta"), kind="수집", stage=store.STAGE, body=body)["id"]
    return result


# ---------------------------------------------------------------- 엑셀

def import_excel(data: bytes, file_name: str, download_images: bool = True, record_note: bool = True,
                 batch: Optional[str] = None) -> dict:
    """엑셀 하나를 가져온다. 결과 요약을 돌려주고, 기억 저장소에 Meta의 수집 기록을 남긴다."""
    sheets = read_xlsx(data)
    batch = batch or Path(file_name).stem
    result = _new_result(file_name)

    for sheet in sheets:
        hr, cols, rows = _table(sheet)
        if hr is None:
            result["sheets"].append({"name": sheet["name"], "rows": 0, "note": "머리행(열 이름)을 찾지 못해 건너뜀"})
            continue
        sheet_topic = normalize_topic(sheet["name"]) if normalize_topic(sheet["name"]) in REF_TOPICS else None
        n_rows = 0
        for r in rows:
            def get(key):
                c = cols.get(key)
                return sheet["cells"].get((r, c)) if c is not None else None

            def val(key):
                cell = get(key)
                return cell["value"] if cell else None

            link_cell = get("permalink")
            permalink = (link_cell["link"] or link_cell["value"]) if link_cell else None
            img_cell = get("image")
            image_url = (img_cell["image_url"] or img_cell["link"] or img_cell["value"]) if img_cell else None
            # 이미지 열이 없어도 어느 셀이든 =IMAGE("...") 가 있으면 쓴다.
            if not image_url:
                image_url = next((c["image_url"] for (rr, _), c in sheet["cells"].items()
                                  if rr == r and c["image_url"]), None)
            row = {k: val(k) for k in ("topic", "title", "author", "description", "caption", "note",
                                       "design_desc", "content_desc", "keywords", "rank", "popularity")}
            if not any([row["description"], row["design_desc"], row["content_desc"], row["title"], permalink,
                        image_url, r in sheet["images"]]):
                continue  # 빈 행
            n_rows += 1
            row["permalink"] = permalink
            row["topic"] = row["topic"] or sheet_topic
            _save_row(result, f"{sheet['name']} {r + 1}행", row, "excel", file_name,
                      image=sheet["images"].get(r), image_url=image_url,
                      download_images=download_images, image_kind="embedded", batch=batch)
        result["sheets"].append({"name": sheet["name"], "rows": n_rows, "columns": sorted(cols)})
    return _finish(result, "excel", record_note, batch)


# ---------------------------------------------------------------- JSON (+ 이미지 파일 폴더)
# 모양 세 가지를 모두 받는다.
#   ① [ {…}, {…} ]                               레퍼런스 목록
#   ② { "items": [ … ] }  (또는 "레퍼런스", "목록")  목록을 한 번 감싼 것
#   ③ { "영화": [ … ], "음악": [ … ] }              주제별로 나눈 것 (안쪽에 주제가 없으면 바깥 이름이 주제)
# 항목 하나의 열쇠(key)는 엑셀 열 이름과 같은 표현을 알아듣는다. 추가로
#   "분류축": {"색감": "필름톤", ...}   "이미지": "파일이름.jpg" 또는 "https://..." 또는 "data:image/...".

JSON_AXES_KEYS = {_norm(k) for k in ("분류축", "축", "axes", "attributes", "속성")}
JSON_LIST_KEYS = {_norm(k) for k in ("items", "레퍼런스", "목록", "references", "posts", "게시물", "data", "글", "글목록")}
JSON_THEME_KEYS = {_norm(k) for k in ("내용주제", "주제색인", "색인", "themes")}
JSON_WHO_KEYS = {_norm(k) for k in ("작성자", "누가", "who")}  # 맨 위: "claude" 면 Claude 가 만든 파일 (기본 meta)


def _themes_value(v) -> list[dict]:
    """["기억과 시간", {"이름": "고독", "이유": "…", "비중": 0.5}] → [{"name", "reason", "weight"}]."""
    out = []
    for x in v if isinstance(v, list) else [v]:
        if isinstance(x, str) and x.strip():
            out.append({"name": x.strip()})
        elif isinstance(x, dict):
            name = x.get("이름") or x.get("name") or x.get("주제")
            if name:
                out.append({"name": str(name).strip(), "reason": x.get("이유") or x.get("reason"),
                            "weight": x.get("비중") or x.get("weight") or 1,
                            "description": x.get("설명") or x.get("description")})
    return out[:6]


def _json_items(doc) -> list[tuple[dict, Optional[str]]]:
    """(항목, 바깥에서 정해진 주제) 목록으로 편다."""
    if isinstance(doc, list):
        return [(x, None) for x in doc]
    if isinstance(doc, dict):
        for k, v in doc.items():
            if _norm(k) in JSON_LIST_KEYS and isinstance(v, list):
                return [(x, None) for x in v]
        out = []
        for k, v in doc.items():
            if isinstance(v, list):
                out += [(x, k) for x in v]
        if out:
            return out
        if any(_HEADER_LOOKUP.get(_norm(k)) for k in doc):  # 항목 하나만 있는 경우
            return [(doc, None)]
    raise store.ReferenceRuleError(
        "JSON 모양을 알 수 없습니다. [ {...}, {...} ] 목록이나 {\"영화\": [...], \"음악\": [...]} 모양이어야 합니다.")


def _json_row(item: dict) -> tuple[dict, Optional[str]]:
    row, image = {}, None
    for k, v in item.items():
        nk = _norm(k)
        if nk in JSON_AXES_KEYS and isinstance(v, dict):
            row["axes"] = {str(a).strip(): ("" if b is None else str(b).strip()) for a, b in v.items()}
            continue
        if nk in JSON_THEME_KEYS:
            row["themes"] = _themes_value(v)
            continue
        key = _HEADER_LOOKUP.get(nk)
        if not key or v is None:
            continue
        if isinstance(v, list):  # 설명을 여러 줄 목록으로 준 경우 등
            v = "\n".join(str(x) for x in v)
        v = str(v).strip()
        if not v:
            continue
        if key == "image":
            image = v
        elif key not in row:
            row[key] = v
    return row, image


def _safe_child(folder: Path, name: str) -> Optional[Path]:
    """폴더 안의 파일만 허용 (../ 로 밖을 가리키면 거부)."""
    p = (folder / name).resolve()
    return p if p.parent == folder.resolve() or folder.resolve() in p.parents else None


BATCH_KEYS = {_norm(k) for k in ("수집일", "수집날짜", "날짜", "묶음", "batch", "date", "collected_at")}


def topic_from_name(name: str) -> Optional[str]:
    """파일 이름에서 주제를 짐작한다. philosophy_top10.json → 철학, 영화_0925.json → 영화."""
    stem = _norm(Path(name).stem)
    for alias, topic in sorted(_TOPIC_LOOKUP.items(), key=lambda x: -len(x[0])):
        if alias and alias in stem:
            return topic
    return None


def import_json(data: bytes, file_name: str, images: Optional[dict[str, bytes]] = None,
                folder: Optional[Path] = None, download_images: bool = True, record_note: bool = True,
                batch: Optional[str] = None, topic_hint: Optional[str] = None, compute_links: bool = True) -> dict:
    """JSON 을 가져온다. 이미지 파일 이름은 images(화면 업로드) 또는 folder(inbox 폴더)에서 찾는다."""
    try:
        doc = json.loads(data.decode("utf-8-sig"))
    except UnicodeDecodeError:
        raise store.ReferenceRuleError("JSON 파일은 UTF-8 로 저장해 주세요.") from None
    except json.JSONDecodeError as e:
        raise store.ReferenceRuleError(f"JSON 문법 오류: {e.lineno}번째 줄 {e.colno}번째 글자 근처 ({e.msg})") from None

    images = {k.lower(): v for k, v in (images or {}).items()}
    result = _new_result(file_name)
    who = "meta"
    if isinstance(doc, dict):  # 맨 위에 "수집일": "2026-09-25" 가 있으면 그것이 묶음 이름
        batch = next((str(v).strip() for k, v in doc.items() if _norm(k) in BATCH_KEYS and v), None) or batch
        w = next((str(v).strip().lower() for k, v in doc.items() if _norm(k) in JSON_WHO_KEYS and v), "meta")
        who = "claude" if w == "claude" else "meta"
        doc = {k: v for k, v in doc.items() if _norm(k) not in BATCH_KEYS and _norm(k) not in JSON_WHO_KEYS}
    result["who"] = who
    batch = batch or Path(file_name).stem
    items = _json_items(doc)
    for i, (item, outer_topic) in enumerate(items, 1):
        where = f"{i}번째 항목"
        if not isinstance(item, dict):
            result["errors"].append({"where": where, "reason": "항목이 { } 모양이 아닙니다"})
            continue
        row, img = _json_row(item)
        # 주제: 항목 안 → 바깥 묶음 이름 → 파일 이름(philosophy_top10.json) 순서로 정한다
        row["topic"] = row.get("topic") or outer_topic or topic_hint or topic_from_name(file_name)
        if row.get("title"):
            where += f" ({row['title']})"
        if not any([row.get("description"), row.get("design_desc"), row.get("content_desc"), row.get("title"),
                    row.get("permalink"), img]):
            result["warnings"].append(f"{where}: 내용이 비어 있어 건너뜀")
            continue

        image, image_url = None, None
        if img:
            if img.startswith("data:"):
                try:
                    image = store.decode_image(img)
                except store.ReferenceRuleError as e:
                    result["errors"].append({"where": where, "reason": str(e)})
                    continue
            elif re.match(r"^https?://", img, re.I):
                image_url = img
            else:
                name = img.replace("\\", "/").split("/")[-1]
                if name.lower() in images:
                    image = images[name.lower()]
                elif folder is not None and (p := _safe_child(folder, img)) and p.is_file():
                    image = p.read_bytes()
                else:
                    result["warnings"].append(f"{where}: 이미지 파일 '{img}' 을 찾지 못해 이미지 없이 저장")
            if image is not None:
                try:
                    store._sniff(image)
                except store.ReferenceRuleError as e:
                    result["warnings"].append(f"{where}: '{img}' — {e} 이미지 없이 저장")
                    image = None
        _save_row(result, where, row, "json", file_name, image=image, image_url=image_url,
                  download_images=download_images, image_kind="file", batch=batch, who=who)
    result["sheets"].append({"name": file_name, "rows": len(items)})
    return _finish(result, "json", record_note, batch, compute_links)


def _merge(results: list[dict], file_name: str) -> dict:
    out = _new_result(file_name)
    for r in results:
        for k in ("sheets", "added", "skipped", "seen_again", "errors", "warnings"):
            out[k] += r[k]
        for k, v in r["images"].items():
            out["images"][k] += v
        for k, v in r["by_topic"].items():
            out["by_topic"][k] = out["by_topic"].get(k, 0) + v
        out["themed"] = out.get("themed", 0) + r.get("themed", 0)
        if r.get("who") == "claude":
            out["who"] = "claude"
    return out


# ---------------------------------------------------------------- inbox 폴더

INBOX = store.DB_PATH.parent.parent / "inbox"   # C:\orchestra\inbox
DONE_DIR_NAME = "_가져옴"


def list_inbox() -> list[dict]:
    """inbox 안에서 가져올 수 있는 것: 묶음 폴더(안에 .json), .json 파일, .xlsx 파일. '_' 로 시작하면 무시."""
    INBOX.mkdir(exist_ok=True)
    out = []
    for p in sorted(INBOX.iterdir()):
        if p.name.startswith(("_", ".")) or p.name == "ib_reports":   # v59: IB 리포트 inbox 는 evidence/ib_collect 가 읽음
            continue
        if p.is_dir():
            jsons = sorted(p.glob("*.json"))
            imgs = [x for x in p.iterdir() if x.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp", ".gif")]
            err = p / "_가져오기_오류.txt"
            out.append({"name": p.name, "kind": "폴더", "json": [j.name for j in jsons], "images": len(imgs),
                        "ok": bool(jsons), "note": None if jsons else "폴더 안에 .json 파일이 없습니다",
                        "error_note": err.read_text(encoding="utf-8", errors="replace")[:500] if err.exists() else None})
        elif p.suffix.lower() in (".json", ".xlsx"):
            err = p.with_name(p.name + ".오류.txt")
            out.append({"name": p.name, "kind": p.suffix.lower()[1:], "ok": True,
                        "error_note": err.read_text(encoding="utf-8", errors="replace")[:500] if err.exists() else None})
    return out


_IMPORT_LOCK = threading.Lock()  # 화면 버튼과 자동 가져오기가 같은 묶음을 동시에 건드리지 않게


def import_inbox(name: str, download_images: bool = True, move_when_done: bool = True) -> dict:
    """inbox 안의 묶음 폴더 / .json / .xlsx 하나를 가져온다. 끝나면 inbox\\_가져옴\\ 으로 옮긴다."""
    with _IMPORT_LOCK:
        return _import_inbox(name, download_images, move_when_done)


def _import_inbox(name: str, download_images: bool, move_when_done: bool) -> dict:
    target = (INBOX / name).resolve()
    if target.parent != INBOX.resolve() or not target.exists() or name.startswith(("_", ".")):
        raise store.ReferenceRuleError(f"inbox 에 '{name}' 이 없습니다.")
    if target.is_dir():
        # 한 묶음 폴더 = 수집 한 번. JSON 은 1개(4주제 통합)여도, 주제별 4개(philosophy_top10.json 등)여도 된다.
        jsons = sorted(target.glob("*.json"))
        if not jsons:
            raise store.ReferenceRuleError(f"'{name}' 폴더 안에 .json 파일이 없습니다.")
        parts = []
        for j in jsons:
            try:
                parts.append(import_json(j.read_bytes(), f"{name}/{j.name}", folder=target,
                                         download_images=download_images, batch=name,
                                         record_note=False, compute_links=False))
            except store.ReferenceRuleError as e:  # 한 파일이 깨져도 나머지는 가져온다
                bad = _new_result(j.name)
                bad["errors"].append({"where": j.name, "reason": str(e)})
                parts.append(bad)
        res = _finish(_merge(parts, f"{name}/ ({len(jsons)}개 파일)"), "json", True, name)
    elif target.suffix.lower() == ".json":
        res = import_json(target.read_bytes(), name, folder=INBOX, download_images=download_images)
    elif target.suffix.lower() == ".xlsx":
        res = import_excel(target.read_bytes(), name, download_images=download_images)
    else:
        raise store.ReferenceRuleError("묶음 폴더, .json, .xlsx 만 가져올 수 있습니다.")

    if move_when_done and not res["errors"]:
        done = INBOX / DONE_DIR_NAME
        done.mkdir(exist_ok=True)
        dest = done / target.name
        n = 2
        while dest.exists():
            dest = done / f"{target.stem}-{n}{target.suffix}"
            n += 1
        target.rename(dest)
        res["moved_to"] = f"inbox/{DONE_DIR_NAME}/{dest.name}"
    elif move_when_done:
        res["warnings"].append("오류가 있어 inbox 에 그대로 두었습니다. 고친 뒤 다시 가져오면 이미 들어간 것은 건너뜁니다.")
    return res


# ---------------------------------------------------------------- Meta 다운로드 링크 → inbox

MAX_FETCH = 30 * 1024 * 1024


def _fetch_name(url: str, headers, index: int) -> str:
    cd = headers.get("Content-Disposition") or ""
    m = re.search(r"filename\*?=(?:UTF-8'')?\"?([^\";]+)", cd, re.I)
    name = urllib.parse.unquote(m.group(1)) if m else Path(urllib.parse.urlsplit(url).path).name
    name = re.sub(r'[\\/:*?"<>|]', "_", name or "").strip() or f"meta_{index}.json"
    return name if name.lower().endswith((".json", ".xlsx")) else name + ".json"


def check_json_bytes(data: bytes) -> int:
    """JSON 이 맞는지 확인하고 항목 수를 돌려준다. 틀리면 ReferenceRuleError (로그인 페이지를 받은 경우 등)."""
    try:
        doc = json.loads(data.decode("utf-8-sig"))
    except UnicodeDecodeError:
        raise store.ReferenceRuleError("UTF-8 이 아닙니다. Meta에게 UTF-8 JSON 으로 달라고 해 주세요.") from None
    except json.JSONDecodeError as e:
        head = data[:80].decode("utf-8", errors="replace").replace("\n", " ")
        raise store.ReferenceRuleError(
            f"JSON 이 아닙니다({e.msg}). 링크가 파일 대신 웹페이지(로그인 화면 등)를 돌려준 것 같습니다. 앞부분: {head!r}") from None
    if isinstance(doc, dict):
        doc = {k: v for k, v in doc.items() if _norm(k) not in BATCH_KEYS}
    return len(_json_items(doc))


def fetch_to_inbox(urls: list[str], batch: Optional[str] = None) -> dict:
    """Meta AI가 준 다운로드 링크들을 inbox\\<묶음>\\ 에 받는다. JSON 이 아닌 것은 저장하지 않고 알려 준다."""
    batch = (batch or dt.date.today().isoformat()).strip()
    if not re.fullmatch(r"[\w\-. ]+", batch) or batch.startswith(("_", ".")):
        raise store.ReferenceRuleError("묶음 이름은 글자·숫자·-·_ 로만 (예: 2026-09-25).")
    folder = INBOX / batch
    folder.mkdir(parents=True, exist_ok=True)
    saved, failed = [], []
    for i, url in enumerate([u.strip() for u in urls if u and u.strip()], 1):
        try:
            if not re.match(r"^https?://", url, re.I):
                raise store.ReferenceRuleError("http:// 또는 https:// 링크가 아닙니다.")
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (orchestra fetch)"})
            with urllib.request.urlopen(req, timeout=60) as res:
                data = res.read(MAX_FETCH + 1)
                name = _fetch_name(url, res.headers, i)
            if len(data) > MAX_FETCH:
                raise store.ReferenceRuleError("파일이 너무 큽니다.")
            n = check_json_bytes(data) if name.lower().endswith(".json") else None
            dest = folder / name
            k = 2
            while dest.exists():
                dest = folder / f"{Path(name).stem}-{k}{Path(name).suffix}"
                k += 1
            dest.write_bytes(data)
            saved.append({"file": dest.name, "items": n, "topic": topic_from_name(dest.name)})
        except Exception as e:  # 링크 하나가 실패해도 나머지는 받는다
            failed.append({"url": url, "reason": str(e) if isinstance(e, store.ReferenceRuleError)
                           else f"{type(e).__name__}: {e}"})
    if not saved and not any(folder.iterdir()):
        folder.rmdir()  # 하나도 못 받았으면 빈 폴더를 남기지 않는다
    return {"batch": batch, "folder": str(folder), "saved": saved, "failed": failed}
