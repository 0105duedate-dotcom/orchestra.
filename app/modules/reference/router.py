"""레퍼런스 모듈 API. main.py 에서 include 만 한다."""
import io
from typing import Optional

from fastapi import APIRouter, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field

import base64
import threading
import time
import binascii

from app.core.db import REF_TOPICS
from app.modules.reference import collect, drafts, filmpost, images, instagram, links, musings, reading, store, style, themes, watcher

router = APIRouter(prefix="/api/references", tags=["레퍼런스"])


class RefIn(BaseModel):
    image: str = Field(min_length=1, description="이미지 (data URL 또는 base64)")
    topic: Optional[str] = None
    title: Optional[str] = None
    permalink: Optional[str] = None
    author: Optional[str] = None
    caption: Optional[str] = None
    note: Optional[str] = None


class RefPatch(BaseModel):
    design_desc: Optional[str] = None
    content_desc: Optional[str] = None
    keywords: Optional[list[str]] = None
    popularity: Optional[str] = None
    topic: Optional[str] = None
    title: Optional[str] = None
    permalink: Optional[str] = None
    author: Optional[str] = None
    caption: Optional[str] = None
    note: Optional[str] = None
    description: Optional[str] = None
    axes: Optional[dict[str, str]] = None


class ImportIn(BaseModel):
    file: str = Field(min_length=1, description="JSON 또는 엑셀 파일 (data URL 또는 base64)")
    name: str = "meta.json"
    images: dict[str, str] = Field(default_factory=dict, description="JSON 과 함께 고른 이미지 {파일 이름: data URL}")
    download_images: bool = True
    batch: Optional[str] = Field(None, description="수집 묶음 이름 (비우면 JSON 안의 수집일 또는 파일 이름)")
    topic: Optional[str] = Field(None, description="항목에 주제가 없을 때 쓸 주제")


class FetchIn(BaseModel):
    urls: list[str] = Field(min_length=1, description="Meta AI가 준 다운로드 링크들")
    batch: Optional[str] = Field(None, description="묶음 이름 (비우면 오늘 날짜)")
    import_now: bool = True


class LinkIn(BaseModel):
    a: int
    b: int
    reason: str = Field(min_length=1, description="왜 같이 보면 좋은지")
    score: float = Field(1.0, ge=0, le=1)


class AxisIn(BaseModel):
    id: Optional[int] = None
    label: str
    hint: Optional[str] = None


def _guard(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except store.DuplicateReference as e:
        raise HTTPException(409, {"message": str(e), "existing_id": e.existing_id})
    except (store.ReferenceRuleError, drafts.DraftError) as e:
        raise HTTPException(400, str(e))


@router.get("/axes")
def get_axes():
    return store.list_axes()


@router.put("/axes")
def put_axes(axes: list[AxisIn]):
    return _guard(store.save_axes, [a.model_dump() for a in axes])


@router.get("/topics")
def get_topics():
    """주제별 개수. 기본 주제: 영화·철학·음악·책."""
    return {"defaults": list(REF_TOPICS), "counts": store.topic_counts()}


@router.get("/batches")
def get_batches():
    """Meta 수집 묶음(3일마다) 목록."""
    return store.list_batches()


@router.get("/design-groups")
def get_design_groups(threshold: float = Query(0.3, ge=0.05, le=1), min_size: int = Query(2, ge=2)):
    """디자인이 닮은 것끼리 묶은 '디자인 모음'. threshold 가 높을수록 더 엄격하게 묶는다."""
    return links.design_groups(threshold=threshold, min_size=min_size)


@router.get("/links")
def get_links(kind: Optional[str] = None, batch: Optional[str] = None,
              min_score: float = Query(0.0, ge=0, le=2), limit: int = Query(50, ge=1, le=500)):
    """서로 다른 주제끼리의 내용 연결(자동 content + 사람·Claude가 단 insight)."""
    if kind and kind not in ("content", "insight", "design"):
        raise HTTPException(400, "kind 는 content / insight / design 중 하나입니다.")
    return links.list_links(kind=kind, batch=batch or None, min_score=min_score, limit=limit)


@router.post("/links", status_code=201)
def post_link(l: LinkIn):
    """병철이 직접 다는 insight 연결."""
    return _guard(links.add_insight, l.a, l.b, l.reason, who="byeong", score=l.score)


@router.delete("/links/{link_id}", status_code=204)
def del_link(link_id: int):
    _guard(links.delete_link, link_id)
    return Response(status_code=204)


@router.post("/links/rebuild")
def rebuild_links():
    """자동 연결(디자인·내용)을 전부 다시 계산한다. insight 연결은 그대로 둔다."""
    return links.update_links(None)


@router.get("/combos")
def get_combos(
    n: int = Query(5, ge=1, le=30),
    min_topics: int = Query(3, ge=1),
    max_topics: Optional[int] = Query(None, ge=1),
    min_per: int = Query(1, ge=1),
    max_per: int = Query(2, ge=1),
    topics: Optional[str] = Query(None, description="쉼표로 구분 (예: 영화,음악,책)"),
    q: Optional[str] = None,
    seed: Optional[int] = None,
    only_described: bool = False,
    mode: str = Query("random", description="random: 무작위 / linked: 내용 연결을 따라"),
    start_id: Optional[int] = None,
):
    """서로 다른 주제 min_topics 개 이상 × 주제당 min_per~max_per 개 조합."""
    tlist = [t.strip() for t in topics.split(",") if t.strip()] if topics else None
    if mode == "linked":
        out = []
        for i in range(n):
            try:
                out.append(links.linked_combination(min_topics=min_topics, min_per=min_per, max_per=max_per,
                                                    seed=None if seed is None else seed + i,
                                                    start_id=start_id, topics=tlist))
            except store.ReferenceRuleError as e:
                if not out:
                    raise HTTPException(400, str(e))
        return {"mode": "linked", "combinations": out}
    return _guard(store.make_combinations, n=n, min_topics=min_topics, max_topics=max_topics,
                  min_per=min_per, max_per=max_per,
                  topics=[t.strip() for t in topics.split(",") if t.strip()] if topics else None,
                  query=q, seed=seed, only_described=only_described)


def _b64(s: str) -> bytes:
    try:
        return base64.b64decode(s.split(",", 1)[-1] if s.startswith("data:") else s)
    except (binascii.Error, ValueError):
        raise HTTPException(400, "파일을 읽을 수 없습니다.")


@router.post("/import")
def import_file(x: ImportIn):
    """Meta가 만든 JSON(+이미지) 또는 엑셀을 가져온다. 결과 요약을 돌려준다."""
    data = _b64(x.file)
    if x.name.lower().endswith(".json"):
        images = {name: _b64(v) for name, v in x.images.items()}
        return _guard(collect.import_json, data, x.name, images=images, download_images=x.download_images,
                      batch=x.batch or None, topic_hint=x.topic or None)
    return _guard(collect.import_excel, data, x.name, download_images=x.download_images)


@router.post("/fetch")
def fetch(f: FetchIn):
    """Meta 링크들을 inbox\\<묶음>\\ 에 받고(import_now 면) 바로 가져온다."""
    got = _guard(collect.fetch_to_inbox, f.urls, f.batch)
    if f.import_now and got["saved"]:
        got["import"] = _guard(collect.import_inbox, got["batch"])
    return got


@router.get("/instagram")
def instagram_status():
    """인스타그램 공식 API 자동 수집 설정·마지막 결과."""
    st = instagram.load_state()
    try:
        tags = instagram.load_hashtags()
    except store.ReferenceRuleError as e:
        tags = {"오류": [str(e)]}
    return {"configured": instagram.configured(), "last_run": st.get("last_run"), "last_batch": st.get("last_batch"),
            "last_report": st.get("last_report"), "hashtags": tags}


@router.post("/instagram/check")
def instagram_check():
    """설정 확인: 계정 번호·토큰으로 내 계정 이름을 읽어 본다."""
    return _guard(instagram.check)


@router.post("/instagram/collect")
def instagram_collect():
    """지금 바로 주제별 인기 게시물을 모아 가져온다."""
    return _guard(instagram.collect_now)


@router.get("/watcher")
def watcher_state():
    """inbox 자동 가져오기 상태."""
    return watcher.state


@router.post("/watcher/scan")
def watcher_scan():
    """지금 바로 inbox 를 한 번 훑어 준비된 묶음을 가져온다 (복사 후 1분이 지난 것만)."""
    return {"imported": watcher.scan_once()}


@router.get("/inbox")
def get_inbox():
    """C:\\orchestra\\inbox 에 놓인 가져올 거리."""
    return {"path": str(collect.INBOX), "items": collect.list_inbox()}


@router.post("/inbox/{name}")
def import_inbox(name: str, download_images: bool = True):
    """inbox 의 묶음 폴더 / .json / .xlsx 하나를 가져오고 inbox\\_가져옴 으로 옮긴다."""
    return _guard(collect.import_inbox, name, download_images=download_images)


# ---------------------------------------------------------------- 내용 주제 색인 · 저장한 조합 · 주제 지도 · 읽기
# ('/{ref_id}' 보다 앞에 둬야 한다)

class ThemeIn(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    description: Optional[str] = None
    parent: Optional[str] = None


class ThemePatch(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    parent: Optional[str] = None
    clear_parent: bool = False


class MergeIn(BaseModel):
    into: int


class ThemeItem(BaseModel):
    name: str = Field(min_length=1)
    reason: Optional[str] = None
    weight: float = 1


class AssignIn(BaseModel):
    items: list[ThemeItem] = Field(min_length=1)


class ComboItem(BaseModel):
    ref_id: int
    role: Optional[str] = None


class ComboIn(BaseModel):
    title: str = Field(min_length=1)
    items: list[ComboItem] = Field(min_length=2)
    synthesis: Optional[str] = None
    angle: Optional[str] = None
    themes: list[str] = Field(default_factory=list)


class ComboPatch(BaseModel):
    title: Optional[str] = None
    synthesis: Optional[str] = None
    angle: Optional[str] = None
    roles: Optional[dict[int, str]] = None
    themes: Optional[list[str]] = None


class ComboStatusIn(BaseModel):
    status: str
    basis: Optional[str] = None


class QueueIn(BaseModel):
    url: str = Field(min_length=8)
    note: Optional[str] = None


@router.get("/themes")
def get_themes():
    """내용 주제 색인 전체 (몇 개가 속했는지, 종류별 수, 큰 주제·작은 주제)."""
    return themes.list_themes()


@router.post("/themes", status_code=201)
def post_theme(t: ThemeIn):
    return _guard(themes.ensure_theme, t.name, "byeong", t.description, t.parent)


@router.get("/themes/{theme_id}")
def get_theme(theme_id: int):
    return _guard(themes.get_theme, theme_id)


@router.put("/themes/{theme_id}")
def put_theme(theme_id: int, t: ThemePatch):
    return _guard(themes.update_theme, theme_id, t.name, t.description, t.parent, t.clear_parent)


@router.post("/themes/{theme_id}/merge")
def merge_theme(theme_id: int, m: MergeIn):
    """이 주제를 다른 주제(into)에 합친다."""
    return _guard(themes.merge_themes, theme_id, m.into)


@router.delete("/themes/{theme_id}", status_code=204)
def delete_theme(theme_id: int):
    themes.delete_theme(theme_id)
    return Response(status_code=204)


@router.get("/unindexed")
def get_unindexed(limit: int = Query(30, ge=1, le=200), medium: Optional[str] = None):
    """내용 설명은 있는데 주제가 아직 안 붙은 것."""
    return themes.unindexed(limit, medium or None)


@router.get("/saved-combos")
def get_saved_combos(status: Optional[str] = None):
    return themes.list_combos(status or None)


@router.post("/saved-combos", status_code=201)
def post_saved_combo(c: ComboIn):
    """화면에서 만든 조합을 저장 (종합 설명은 비워 두면 Claude 가 나중에 채운다)."""
    return _guard(themes.save_combo, c.title, [i.model_dump() for i in c.items], "byeong",
                  c.synthesis, c.angle, c.themes)


@router.get("/saved-combos/{combo_id}")
def get_saved_combo(combo_id: int):
    return _guard(themes.get_combo, combo_id)


@router.put("/saved-combos/{combo_id}")
def put_saved_combo(combo_id: int, c: ComboPatch):
    return _guard(themes.update_combo, combo_id, c.title, c.synthesis, c.angle, c.roles, c.themes, None, "byeong")


@router.post("/saved-combos/{combo_id}/status")
def post_combo_status(combo_id: int, s: ComboStatusIn):
    """채택 / 보관 / 후보 — 병철만, 화면 버튼으로."""
    return _guard(themes.set_combo_status, combo_id, s.status, s.basis)


@router.delete("/saved-combos/{combo_id}", status_code=204)
def delete_saved_combo(combo_id: int):
    themes.delete_combo(combo_id)
    return Response(status_code=204)


@router.get("/map")
def get_map(center: Optional[str] = None, hops: int = Query(2, ge=1, le=4),
            show: str = Query("themes,refs,combos,insight", description="themes,refs,combos,insight,content")):
    """주제 지도: 주제(t:id) · 게시물/글(r:id) · 조합(c:id) 과 그 사이의 선."""
    return themes.graph(center or None, hops, {x.strip() for x in show.split(",") if x.strip()})


@router.get("/reading")
def get_reading():
    """읽을 곳(사이트 목록)과 병철이 넣어 둔 '읽어 줘' 대기열."""
    return {"sources": _guard(reading.sources), "queue": reading.queue_list()}


@router.post("/reading/queue", status_code=201)
def post_reading_queue(q: QueueIn):
    return _guard(reading.queue_add, q.url, q.note, "byeong")


@router.delete("/reading/queue", status_code=200)
def delete_reading_queue(url: str):
    return reading.queue_remove(url)


# ---- 초고 · 병철이 고친 글 · 문체 장부 (drafts.py, style.py)

class PieceRequestIn(BaseModel):
    combo_id: int
    note: Optional[str] = Field(None, description="초고에 바라는 점 (선택)")


class MineIn(BaseModel):
    body: str = Field(min_length=1)
    note: Optional[str] = None


class PieceStatusIn(BaseModel):
    status: str


class RewriteIn(BaseModel):
    note: Optional[str] = None


class CommentIn(BaseModel):
    comment: str = Field(min_length=1)
    quote: Optional[str] = None
    version_id: Optional[int] = None


class CommentStatusIn(BaseModel):
    status: str


class RuleIn(BaseModel):
    category: str = "기타"
    rule: str = Field(min_length=1)
    form: Optional[str] = None


class RulePatch(BaseModel):
    rule: Optional[str] = None
    category: Optional[str] = None
    status: Optional[str] = None
    form: Optional[str] = "__keep__"


@router.get("/pieces")
def get_pieces(status: Optional[str] = None, form: Optional[str] = None):
    """Claude 가 쓴 초고(에세이·인스타)와 병철이 고친 글 목록."""
    return drafts.list_pieces(status or None, form or None)


@router.post("/pieces", status_code=201)
def post_piece(r: PieceRequestIn):
    """조합으로 초고 요청 — 다음 작업(매일 아침) 때 Claude 가 에세이와 인스타 판을 쓴다."""
    return _guard(drafts.request_draft, r.combo_id, r.note, "byeong")


@router.get("/pieces/{pid}")
def get_piece(pid: int):
    return _guard(drafts.get_piece, pid)


@router.put("/pieces/{pid}/mine")
def put_mine(pid: int, m: MineIn):
    """병철이 고친 글 저장 (정리 전이면 같은 판을 고쳐 씀)."""
    return _guard(drafts.save_mine, pid, m.body, m.note)


@router.post("/pieces/{pid}/status")
def post_piece_status(pid: int, s: PieceStatusIn):
    return _guard(drafts.set_status, pid, s.status)


@router.post("/pieces/{pid}/rewrite")
def post_rewrite(pid: int, r: RewriteIn):
    """'메모대로 다시 써 줘'."""
    return _guard(drafts.request_rewrite, pid, r.note)


@router.delete("/pieces/{pid}", status_code=204)
def delete_piece(pid: int):
    drafts.delete_piece(pid)
    return Response(status_code=204)


@router.post("/pieces/{pid}/comments", status_code=201)
def post_comment(pid: int, c: CommentIn):
    """고른 부분(quote)에 메모 — 무엇을 어떻게 바꾸고 싶은지."""
    return _guard(drafts.add_comment, pid, c.comment, c.quote, c.version_id, "byeong")


@router.post("/piece-comments/{cid}/status")
def post_comment_status(cid: int, s: CommentStatusIn):
    return _guard(drafts.set_comment_status, cid, s.status)


@router.delete("/piece-comments/{cid}", status_code=204)
def delete_comment(cid: int):
    drafts.delete_comment(cid)
    return Response(status_code=204)


@router.get("/style")
def get_style(form: Optional[str] = None):
    """문체 장부: 규칙 · 버릇 숫자(Claude 초고 vs 병철) · 자주 바꾼 말 · 고친 정도 추이."""
    prof = _guard(drafts.style_profile, form or None, 6)
    prof["all_rules"] = drafts.list_rules(form or None)
    prof["categories"] = list(drafts.RULE_CATEGORIES)
    prof["metric_labels"] = style.METRIC_LABEL
    return prof


@router.post("/style/rules", status_code=201)
def post_rule(r: RuleIn):
    """병철이 직접 적는 문체 규칙."""
    return _guard(drafts.add_rule, r.category, r.rule, "byeong", r.form or None, None, "병철이 직접")


@router.patch("/style/rules/{rid}")
def patch_rule(rid: int, r: RulePatch):
    return _guard(drafts.update_rule, rid, r.rule, r.category, r.status, r.form)


@router.delete("/style/rules/{rid}", status_code=204)
def delete_rule(rid: int):
    drafts.delete_rule(rid)
    return Response(status_code=204)


@router.post("/pieces/{pid}/docx")
def post_piece_docx(pid: int):
    """v21: 이 글을 워드(.docx)로 저장 — C:\\orchestra\\글모음 (병철이 고친 마지막 판, 없으면 마지막 판)."""
    return _guard(drafts.export_docx, pid)


# ---------------------------------------------------------------- 영어 에세이 공장 (v21)

def _eguard(fn, *args, **kwargs):
    from app.modules.chat import models as _M
    from app.modules.chat import providers as _P
    from app.modules.reference import essay_writer, essays
    try:
        return fn(*args, **kwargs)
    except (essays.EssayError, essay_writer.WriterError, _M.ModelError, _P.ProviderError) as e:
        raise HTTPException(400, str(e))


_JOB: dict = {"step": None, "started": None, "result": None}


def _job(step: str, n: Optional[int]) -> None:
    import time as _t
    from app.modules.reference import essay_scheduler, essay_writer, essays
    fns = {"모으기": lambda: essays.collect(n), "분류": lambda: essays.index(n), "주제": lambda: essays.propose_themes(n or 12),
           "조합": lambda: essays.make_combos(n or 4),
           "초고": lambda: essay_writer.run(n), "하루": lambda: essay_scheduler.run_day(True)}
    lock = essay_scheduler._busy
    if step != "하루" and not lock.acquire(blocking=False):
        _JOB["result"] = {"error": "다른 작업이 돌고 있습니다."}
        return
    try:
        _JOB.update(step=step, started=_t.time(), result=None)
        try:
            _JOB["result"] = fns[step]()
        except Exception as e:   # noqa: BLE001
            _JOB["result"] = {"error": f"{type(e).__name__}: {e}"[:500]}
    finally:
        _JOB["step"] = None
        if step != "하루":
            lock.release()


@router.get("/essays")
def get_essays(status: Optional[str] = None, limit: int = Query(150, ge=1, le=500)):
    """모은 영어 에세이(링크 + Jev 분류표) · 현황 · 지금 도는 작업."""
    from app.modules.chat import jev as _J, providers as _P
    from app.modules.reference import essays, free_llm as _FL
    free = _FL.order("classify")
    return {"essays": essays.list_essays(status or None, limit), "stats": essays.stats(), "pipeline": essays.pipeline(), "has_key": _P.has_key("openrouter"),
            "can": {"jev": _J.channels(), "free": free, "classify": bool(_J.channels() or free), "themes": bool(free)},
            "job": {"step": _JOB["step"], "result": _JOB["result"]}}


class EssayJobIn(BaseModel):
    step: str = Field(pattern="^(모으기|분류|주제|조합|초고|하루)$")
    n: Optional[int] = Field(None, ge=1, le=50)


@router.post("/essays/jobs", status_code=202)
def post_essay_job(j: EssayJobIn):
    """작업 하나를 뒤에서 시작 (모으기 · 분류 · 조합 · 초고 · 하루 = 전부). 끝나면 GET /essays 의 job.result."""
    import threading as _th
    if _JOB["step"]:
        raise HTTPException(409, f"'{_JOB['step']}' 작업이 아직 도는 중입니다.")
    _th.Thread(target=_job, args=(j.step, j.n), daemon=True, name=f"essay-{j.step}").start()
    return {"started": j.step}


class EssaySkipIn(BaseModel):
    back: bool = False


@router.post("/essays/{eid}/skip")
def post_essay_skip(eid: int, s: EssaySkipIn):
    from app.modules.reference import essays
    return _eguard(essays.skip, eid, s.back)


@router.get("/essays/channels")
def get_essay_channels(refresh: bool = False):
    """v23 OpenRouter 밖 무료 통로(Gemini·Mistral·Groq·Ollama)와 Jev 통로 — 키·켜짐·고른 모델."""
    from app.modules.chat import jev as _J
    from app.modules.reference import free_llm as _FL
    d = _J._direct()
    return {"channels": _FL.status(refresh), "jev": _J.channels(),
            "jev_direct": {"label": d.get("label"), "key_env": d.get("key_env"), "signup": d.get("signup")}}


@router.get("/essays/writers")
def get_writers():
    """초고 작가(무료 모델) 목록과 모델마다 병철이 고친 정도."""
    from app.modules.reference import essay_writer, free_llm as _FL
    _FL.sync_writers()
    essay_writer.seed_writers()
    prof = drafts.style_profile("에세이", 0)
    return {"writers": essay_writer.writers(), "by_model": prof.get("by_model", [])}


@router.get("/essays/writers/catalog")
def get_writer_catalog(q: str = ""):
    from app.modules.reference import essay_writer
    return _eguard(essay_writer.free_catalog, q)[:80]


class WriterIn(BaseModel):
    key: str = Field(min_length=3, max_length=200)


@router.post("/essays/writers", status_code=201)
def post_writer(w: WriterIn):
    from app.modules.reference import essay_writer
    return _eguard(essay_writer.add_writer, w.key)


class WriterPatch(BaseModel):
    enabled: Optional[bool] = None
    label: Optional[str] = Field(None, max_length=60)


@router.patch("/essays/writers/{key:path}")
def patch_writer(key: str, w: WriterPatch):
    from app.modules.reference import essay_writer
    return _eguard(essay_writer.update_writer, key, w.enabled, w.label)


@router.delete("/essays/writers/{key:path}", status_code=204)
def delete_writer(key: str):
    from app.modules.reference import essay_writer
    essay_writer.delete_writer(key)
    return Response(status_code=204)


@router.get("/{ref_id}/themes")
def get_ref_themes(ref_id: int):
    return themes.ref_themes(ref_id)


@router.post("/{ref_id}/themes")
def post_ref_themes(ref_id: int, a: AssignIn):
    """병철이 화면에서 주제를 붙일 때."""
    return _guard(themes.assign, ref_id, [i.model_dump() for i in a.items], "byeong")


@router.delete("/{ref_id}/themes/{theme_id}", status_code=204)
def delete_ref_theme(ref_id: int, theme_id: int):
    themes.unassign(ref_id, theme_id)
    return Response(status_code=204)


@router.get("")
def list_refs(
    q: Optional[str] = Query(None, description="원하는 느낌을 문장으로. 주면 가까운 순"),
    status: Optional[str] = None,
    topic: Optional[str] = None,
    batch: Optional[str] = None,
    medium: Optional[str] = Query(None, description="게시물 / 글"),
    theme: Optional[int] = Query(None, description="이 내용 주제에 속한 것만"),
):
    if theme:
        ids = {m["id"] for m in _guard(themes.get_theme, theme)["members"]}
    if q and q.strip():
        pool = store.list_references(batch=batch or None, medium=medium or None) if (batch or medium) else None
        out = _guard(store.search, q, topic=topic or None, pool=pool)
    else:
        out = _guard(store.list_references, status=status or None, topic=topic or None, batch=batch or None,
                     medium=medium or None)
    return [r for r in out if r["id"] in ids] if theme else out


@router.post("", status_code=201)
def add_ref(r: RefIn):
    """병철이 화면에서 올릴 때. 설명은 비어 있는 '설명 대기'로 시작한다."""
    return _guard(store.add_reference, r.image, created_by="byeong", permalink=r.permalink,
                  author=r.author, caption=r.caption, note=r.note, topic=r.topic, title=r.title)


# ---------------------------------------------------------------- 단상 (v29.5, 병철 요청 2026-10-12)
# 병철이 따로 쓴 짧은 글 → 문체(버릇 숫자·자주 쓰는 말·규칙) → 그 문체로 초안. '/{ref_id}' 보다 먼저 등록.

def _mu(fn, *a, **k):
    try:
        return fn(*a, **k)
    except musings.MusingError as e:
        raise HTTPException(400, str(e))
    except drafts.DraftError as e:
        raise HTTPException(400, str(e))


class MusingIn(BaseModel):
    body: str = Field(min_length=1, max_length=40000)
    title: Optional[str] = Field(None, max_length=200)
    written_on: Optional[str] = None
    tags: list[str] = Field(default_factory=list)


class MusingPatch(BaseModel):
    body: Optional[str] = Field(None, max_length=40000)
    title: Optional[str] = Field(None, max_length=200)
    written_on: Optional[str] = None
    tags: Optional[list[str]] = None


class MusingBulkIn(BaseModel):
    text: str = Field(min_length=1, max_length=400000)
    tags: list[str] = Field(default_factory=list)


class MusingRuleIn(BaseModel):
    category: str = "형식"
    rule: str = Field(min_length=1, max_length=400)
    example: Optional[str] = Field(None, max_length=200)


class MusingRulePatch(BaseModel):
    status: Optional[str] = None
    rule: Optional[str] = Field(None, max_length=400)
    category: Optional[str] = None


class MusingDraftIn(BaseModel):
    prompt: str = Field(min_length=1, max_length=4000)
    form: str = "단상"
    continue_ids: list[int] = Field(default_factory=list)
    writer: Optional[str] = None


@router.get("/musings")
def musing_list(q: str = "", tag: str = "", limit: int = Query(200, ge=1, le=2000)):
    return musings.listing(q, tag, limit)


@router.post("/musings", status_code=201)
def musing_add(m: MusingIn):
    return _mu(musings.add, m.body, m.title, m.written_on, m.tags, "직접")


@router.post("/musings/bulk", status_code=201)
def musing_bulk(m: MusingBulkIn):
    """여러 편 한꺼번에 — 사이에 '---' 한 줄. 각 편 첫 줄 '제목: …' · '날짜: 2026-10-01' 은 제목·쓴 날로."""
    return _mu(musings.add_many, m.text, "붙여넣기", m.tags)


@router.post("/musings/file", status_code=201)
async def musing_file(file: UploadFile = File(...), tags: str = Form("")):
    data = await file.read()
    if len(data) > 8_000_000:
        raise HTTPException(400, "파일이 너무 큽니다 (8MB 까지)")
    return _mu(musings.add_file, file.filename or "단상.txt", data, tags)


@router.get("/musings/style")
def musing_style():
    return {"profile": musings.profile(), "rules": musings.rules(), "learn": musings.last_learn(), "job": musings.job(),
            "categories": musings.CATEGORIES, "forms": musings.FORMS, "writers": musings.writer_list()}


@router.post("/musings/learn", status_code=202)
def musing_learn():
    return _mu(musings.learn_bg, "병철")


@router.get("/musings/job")
def musing_job():
    return musings.job()


@router.post("/musings/draft", status_code=202)
def musing_draft(d: MusingDraftIn):
    if d.form not in musings.FORMS:
        raise HTTPException(400, f"형식은 {list(musings.FORMS)} 중 하나")
    return _mu(musings.draft_bg, d.prompt, d.form, d.continue_ids, d.writer)


@router.post("/musings/rules", status_code=201)
def musing_rule_add(r: MusingRuleIn):
    return _mu(musings.add_rule, r.category, r.rule, r.example)


@router.patch("/musings/rules/{rid}")
def musing_rule_patch(rid: int, r: MusingRulePatch):
    return _mu(musings.update_rule, rid, r.status, r.rule, r.category)


@router.delete("/musings/rules/{rid}", status_code=204)
def musing_rule_delete(rid: int):
    _mu(musings.delete_rule, rid)


@router.get("/musings/{mid}")
def musing_get(mid: int):
    return _mu(musings.get, mid)


@router.patch("/musings/{mid}")
def musing_patch(mid: int, m: MusingPatch):
    return _mu(musings.update, mid, m.body, m.title, m.written_on, m.tags)


@router.delete("/musings/{mid}", status_code=204)
def musing_delete(mid: int):
    _mu(musings.delete, mid)


# ---------------------------------------------------------------- 이미지 모음 (v28)
# 주의: '/{ref_id}' 보다 먼저 등록해야 '/images' 가 레퍼런스 번호로 읽히지 않는다.

class ImgCollectIn(BaseModel):
    topic: str = Field(min_length=1, max_length=300)
    purpose: str = "내용"
    aspect: str = "4:5"
    detail: str = Field("", max_length=2000)
    theme_id: Optional[int] = None


class ImgPatch(BaseModel):
    state: str


_IMG_JOB: dict = {"running": False}
_IMG_LOCK = threading.Lock()


def _img(fn, *a, **k):
    try:
        return fn(*a, **k)
    except images.ImageNotFound as e:
        raise HTTPException(404, str(e))
    except images.ImageError as e:
        raise HTTPException(400, str(e))


@router.get("/images")
def img_list(topic: str = "", purpose: str = "", state: str = "", limit: int = Query(120, ge=1, le=500)):
    out = _img(images.listing, topic or None, purpose or None, state or None, limit)
    out["job"] = dict(_IMG_JOB)
    return out


@router.post("/images/collect", status_code=202)
def img_collect(b: ImgCollectIn):
    """모으기는 1~3분 걸릴 수 있어(찾기 + 미리보기 받기 + Gemini 가 한 장씩 보기) 뒤에서 돌리고 바로 돌아온다. 화면은 /images/job 을 본다."""
    if b.purpose not in images.PURPOSES or b.aspect not in images.ASPECTS:
        raise HTTPException(400, "용도·비율 값이 틀렸습니다")
    with _IMG_LOCK:
        if _IMG_JOB.get("running"):
            raise HTTPException(409, f"'{_IMG_JOB.get('topic')}' 이미지를 아직 모으는 중입니다.")
        _IMG_JOB.clear()
        _IMG_JOB.update({"running": True, "topic": b.topic, "purpose": b.purpose, "started": time.strftime("%H:%M:%S")})

    def work():
        try:
            r = images.collect(b.topic, b.purpose, b.aspect, b.detail, b.theme_id, progress=lambda t: _IMG_JOB.update({"stage": t}))
            _IMG_JOB.update({"result": r, "error": None})
        except Exception as e:   # noqa: BLE001
            _IMG_JOB.update({"result": None, "error": f"{type(e).__name__}: {e}"[:400]})
        finally:
            _IMG_JOB.update({"running": False, "ended": time.strftime("%H:%M:%S")})

    threading.Thread(target=work, daemon=True, name="ref-images").start()
    return dict(_IMG_JOB)


class ImgJudgeIn(BaseModel):
    topic: str = Field(min_length=1)
    purpose: str = "내용"


@router.post("/images/judge-missing", status_code=202)
def img_judge_missing(b: ImgJudgeIn):
    """점수 없는 그림을 Gemini 가 다시 보게 (뒤에서)."""
    with _IMG_LOCK:
        if _IMG_JOB.get("running"):
            raise HTTPException(409, f"'{_IMG_JOB.get('topic')}' 작업이 아직 도는 중입니다.")
        _IMG_JOB.clear()
        _IMG_JOB.update({"running": True, "topic": b.topic, "purpose": b.purpose, "started": time.strftime("%H:%M:%S"), "kind": "다시 보기"})

    def work():
        try:
            _IMG_JOB.update({"result": images.judge_missing(b.topic, b.purpose), "error": None})
        except Exception as e:   # noqa: BLE001
            _IMG_JOB.update({"result": None, "error": f"{type(e).__name__}: {e}"[:400]})
        finally:
            _IMG_JOB.update({"running": False, "ended": time.strftime("%H:%M:%S")})

    threading.Thread(target=work, daemon=True, name="ref-images-judge").start()
    return dict(_IMG_JOB)


@router.get("/images/job")
def img_job():
    return dict(_IMG_JOB)


@router.patch("/images/{image_id}")
def img_patch(image_id: int, p: ImgPatch):
    return _img(images.set_state, image_id, p.state)


@router.post("/images/{image_id}/judge")
def img_judge(image_id: int):
    return _img(images.rejudge, image_id)


@router.get("/images/{image_id}/thumb", include_in_schema=False)
def img_thumb(image_id: int):
    p = _img(images.thumb_path, image_id)
    if not p:
        raise HTTPException(404, "미리보기가 없습니다.")
    return FileResponse(p, media_type="image/jpeg", headers={"Cache-Control": "max-age=31536000, immutable"})


@router.get("/images/{image_id}/original", include_in_schema=False)
def img_original(image_id: int):
    p = _img(images.original_path, image_id)
    if not p:
        raise HTTPException(404, "원본은 '채택'한 그림만 받아 둡니다.")
    return FileResponse(p, filename=p.name)


# ---------------------------------------------------------------- 카드뉴스 자료 (v30 영화 게시물 → v32) — '/{ref_id}' 보다 먼저

class FilmStartIn(BaseModel):
    film: str = Field(min_length=1, max_length=200, description="시작점 제목 (영화 제목 또는 곡 제목)")
    year: Optional[int] = None
    note: Optional[str] = Field(None, max_length=1000, description="병철의 관심사")
    seed_kind: str = Field("영화", description="영화 · 음악")
    artist: Optional[str] = Field(None, max_length=200, description="음악일 때 가수·밴드")
    manual: bool = Field(False, description="자료 찾기 없이 — 내 이미지·글로만 카드뉴스를 만들 빈 자료")


class FilmSuggestIn(BaseModel):
    n: int = Field(6, ge=1, le=10)
    kind: str = Field("섞어", description="섞어(영화+음악) · 영화 · 음악 · 최신(영화) · 고전(영화)")
    note: Optional[str] = Field(None, max_length=500)


class FilmPatch(BaseModel):
    state: Optional[str] = Field(None, description="채택 · 보관 · 후보 · 완성 (화면에서 병철만)")
    basis: Optional[str] = None
    note: Optional[str] = None
    music_pick: Optional[int] = None


class FilmRedoIn(BaseModel):
    step: str = Field(description="조사 · 엮기 · 음악·이미지 · 줄글")


class FilmChatIn(BaseModel):
    q: str = Field(min_length=2, max_length=2000, description="이 자료에 대해 더 알고 싶은 것")


def _fp(fn, *a, **k):
    try:
        return fn(*a, **k)
    except filmpost.FilmError as e:
        raise HTTPException(404 if "없습니다" in str(e) and "#" in str(e) else 400, str(e)) from None


@router.get("/filmposts")
def fp_list(state: Optional[str] = None):
    return filmpost.listing(state)


@router.post("/filmposts", status_code=201)
def fp_start(m: FilmStartIn):
    return _fp(filmpost.start, m.film, m.year, m.note, "byeong", seed_kind=m.seed_kind, artist=m.artist, manual=m.manual)


@router.post("/filmposts/suggest", status_code=202)
def fp_suggest(m: FilmSuggestIn):
    return _fp(filmpost.suggest_bg, m.n, m.kind, m.note)


@router.get("/filmposts/job")
def fp_job():
    return filmpost.job()


@router.post("/filmposts/tick", status_code=202)
def fp_tick():
    filmpost.kick()
    return {"started": True}


@router.get("/filmposts/{fid}")
def fp_get(fid: int):
    return _fp(filmpost.get, fid)


@router.post("/filmposts/{fid}/begin")
def fp_begin(fid: int, m: Optional[FilmPatch] = None):
    return _fp(filmpost.begin, fid, (m.note if m else None))


@router.post("/filmposts/{fid}/redo")
def fp_redo(fid: int, m: FilmRedoIn):
    return _fp(filmpost.redo, fid, m.step)


@router.post("/filmposts/{fid}/videos/more")
def fp_more_videos(fid: int):
    """v32.9 해석·비하인드·흐름 영상 더 찾기 (유튜브 요약 대기열로)."""
    return _fp(filmpost.more_videos, fid)


class MyImageFile(BaseModel):
    name: str = Field(max_length=300)
    data: str = Field(description="그림 파일 base64 (data: 주소 그대로도 됨)")
    credit: Optional[str] = Field(None, max_length=200, description="출처·찍은 사람 (선택)")


class MyImagesIn(BaseModel):
    files: list[MyImageFile] = Field(min_length=1, max_length=30)


class MyImagePatch(BaseModel):
    credit: Optional[str] = Field(None, max_length=200)
    title: Optional[str] = Field(None, max_length=200)


@router.post("/filmposts/{fid}/myimages")
def fp_myimages(fid: int, m: MyImagesIn):
    """v32.3 내가 따로 저장한 그림 올리기 → 이 자료의 그림 목록에 '내 이미지'로 (카드 배경으로 고를 수 있음)."""
    return _fp(filmpost.add_my_images, fid, [f.model_dump() for f in m.files])


@router.patch("/filmposts/{fid}/myimages/{n}")
def fp_myimage_patch(fid: int, n: int, m: MyImagePatch):
    return _fp(filmpost.update_my_image, fid, n, m.credit, m.title)


@router.delete("/filmposts/{fid}/myimages/{n}")
def fp_myimage_del(fid: int, n: int):
    return _fp(filmpost.remove_my_image, fid, n)


@router.get("/filmposts/{fid}/chat")
def fp_chat(fid: int):
    return _fp(filmpost.chat_list, fid)


@router.post("/filmposts/{fid}/chat", status_code=202)
def fp_chat_ask(fid: int, m: FilmChatIn):
    return _fp(filmpost.chat_ask, fid, m.q)


@router.post("/filmposts/{fid}/chat/{cid}/retry", status_code=202)
def fp_chat_retry(fid: int, cid: int):
    return _fp(filmpost.chat_retry, fid, cid)


@router.post("/filmposts/{fid}/chat/{cid}/append")
def fp_chat_append(fid: int, cid: int):
    return _fp(filmpost.chat_append, fid, cid)


@router.delete("/filmposts/{fid}/chat/{cid}", status_code=204)
def fp_chat_delete(fid: int, cid: int):
    _fp(filmpost.chat_delete, fid, cid)


@router.patch("/filmposts/{fid}")
def fp_patch(fid: int, m: FilmPatch):
    if m.state:
        return _fp(filmpost.set_state, fid, m.state, m.basis)
    return _fp(filmpost.update, fid, m.note, m.music_pick)


@router.delete("/filmposts/{fid}", status_code=204)
def fp_delete(fid: int):
    _fp(filmpost.delete, fid)


@router.get("/filmposts/{fid}/image/{n}", include_in_schema=False)
def fp_image(fid: int, n: int):
    name = _fp(filmpost.image_file, fid, n)
    p = images.DIR / name if name else None
    if not p or not p.exists():
        raise HTTPException(404, "그림이 없습니다.")
    return FileResponse(p, media_type="image/jpeg", headers={"Cache-Control": "max-age=86400"})


# ---- 카드뉴스 (v31 → v32: 카드뉴스 자료 + 병철이 쓴 글 → 인스타그램 카드 그림·캡션·음악 안내 — cardnews.py)

class CardSettingsIn(BaseModel):
    settings: dict = Field(default_factory=dict, description="{handle, credits, caption, hashtags, cards:[{tpl, img, link, pos, dim, head, body, spoiler}]} — cards=[] 이면 뼈대로")


def _cn(fn, *a, **k):
    from app.modules.reference import cardnews
    try:
        return fn(*a, **k)
    except (cardnews.CardError, filmpost.FilmError) as e:
        raise HTTPException(400, str(e)) from None


@router.get("/filmposts/{fid}/cards")
def fp_cards(fid: int):
    from app.modules.reference import cardnews
    return _cn(cardnews.get, fid)


@router.put("/filmposts/{fid}/cards")
def fp_cards_save(fid: int, m: CardSettingsIn):
    from app.modules.reference import cardnews
    return _cn(cardnews.save_settings, fid, m.settings)


@router.post("/filmposts/{fid}/cards/render")
def fp_cards_render(fid: int, m: Optional[CardSettingsIn] = None):
    from app.modules.reference import cardnews
    if m and m.settings:
        _cn(cardnews.save_settings, fid, m.settings)
    return _cn(cardnews.render, fid)


class CardPreviewIn(BaseModel):
    card: dict = Field(default_factory=dict)
    n: int = 0
    total: int = 1
    settings: dict = Field(default_factory=dict)


@router.post("/filmposts/{fid}/cards/preview", include_in_schema=False)
def fp_cards_preview(fid: int, m: CardPreviewIn):
    """v32.3 카드 한 장만 바로 그려 보기 (저장 안 함)."""
    from fastapi.responses import Response
    from app.modules.reference import cardnews
    data = _cn(cardnews.preview, fid, m.card, m.n, m.total, m.settings)
    return Response(data, media_type="image/jpeg", headers={"Cache-Control": "no-store"})


# ---- 릴스·게시물 영상 (v32.5~6 — reels.py: 예고편 대표 구간 → 4:5 1080×1350 영상)

def _rl(fn, *a, **k):
    from app.modules.reference import reels
    try:
        return fn(*a, **k)
    except (reels.ReelError, filmpost.FilmError) as e:
        raise HTTPException(400, str(e)) from None


class ReelSourceIn(BaseModel):
    url: str = Field(max_length=500, description="유튜브 주소")


class ReelHintIn(BaseModel):
    video_id: str = Field(max_length=20)


class ReelIn(BaseModel):
    video_id: str = Field(max_length=20)
    start: str = Field(max_length=20, description="시작 (1:23 또는 83)")
    end: str = Field(max_length=20, description="끝")
    opts: dict = Field(default_factory=dict, description="{mode 꽉|검은 바탕, crop_x 0~1, crop_y 0~1, zoom 1~3, clip_id, mute, fade, credit, band, speed, font, head_size, body_size, color, align, top_head…bot_body}")


@router.get("/filmposts/{fid}/reels")
def fp_reels(fid: int):
    from app.modules.reference import reels
    return _rl(reels.listing, fid)


@router.post("/filmposts/{fid}/reels/sources")
def fp_reels_add_source(fid: int, m: ReelSourceIn):
    from app.modules.reference import reels
    return _rl(reels.add_source, fid, m.url)


@router.post("/filmposts/{fid}/reels/find")
def fp_reels_find(fid: int):
    from app.modules.reference import reels
    return _rl(reels.find_more, fid)


@router.post("/filmposts/{fid}/reels/hints", status_code=202)
def fp_reels_hints(fid: int, m: ReelHintIn):
    from app.modules.reference import reels
    return _rl(reels.suggest, fid, m.video_id)


class ReelClipIn(BaseModel):
    video_id: str = Field(max_length=20)
    start: str = Field(max_length=20)
    end: str = Field(max_length=20)


@router.post("/filmposts/{fid}/reels/clips", status_code=202)
def fp_reels_clip(fid: int, m: ReelClipIn):
    """v32.6 구간 불러오기 — 고른 구간(앞뒤 여유 포함)을 고화질로 받아 둠."""
    from app.modules.reference import reels
    return _rl(reels.clip, fid, m.video_id, m.start, m.end)


@router.get("/filmposts/{fid}/reels/clips/{cid}")
def fp_reels_clip_get(fid: int, cid: int):
    from app.modules.reference import reels
    return _rl(reels.clip_get, cid)


@router.get("/filmposts/{fid}/reels/clips/{cid}/file", include_in_schema=False)
def fp_reels_clip_file(fid: int, cid: int):
    from app.modules.reference import reels
    return FileResponse(_rl(reels.clip_path, cid), media_type="video/mp4", headers={"Cache-Control": "max-age=3600"})


@router.post("/filmposts/{fid}/reels", status_code=202)
def fp_reels_make(fid: int, m: ReelIn):
    from app.modules.reference import reels
    return _rl(reels.make, fid, m.video_id, m.start, m.end, m.opts)


@router.post("/filmposts/{fid}/reels/{rid}/retry", status_code=202)
def fp_reels_retry(fid: int, rid: int):
    from app.modules.reference import reels
    return _rl(reels.retry, rid)


@router.delete("/filmposts/{fid}/reels/{rid}", status_code=204)
def fp_reels_delete(fid: int, rid: int):
    from app.modules.reference import reels
    _rl(reels.delete, rid)


@router.get("/filmposts/{fid}/reels/{rid}/file", include_in_schema=False)
def fp_reels_file(fid: int, rid: int, dl: int = 0):
    from app.modules.reference import reels
    p = _rl(reels.file_path, rid)
    name = None
    if dl:
        name = f"{_rl(filmpost.get, fid)['film_title']}_릴스_{rid}.mp4"
    return FileResponse(p, media_type="video/mp4", filename=name, headers={"Cache-Control": "no-store"})


@router.get("/filmposts/{fid}/reels/{rid}/audio", include_in_schema=False)
def fp_reels_audio(fid: int, rid: int):
    """v32.7 이 영상 구간의 원본 소리만 mp3 로 받기."""
    from app.modules.reference import reels
    p = _rl(reels.audio_path, rid)
    name = f"{_rl(filmpost.get, fid)['film_title']}_소리_{rid}.mp3"
    return FileResponse(p, media_type="audio/mpeg", filename=name, headers={"Cache-Control": "no-store"})


class FontIn(BaseModel):
    name: str = Field(max_length=300)
    data: str


@router.get("/cardfonts")
def card_fonts(refresh: int = 0):
    """v32.3 카드에 쓸 수 있는 한글 글꼴 (내가 올린 글꼴 · 이 컴퓨터에 깔린 글꼴)."""
    from app.modules.reference import cardnews
    return [{k: f[k] for k in ("id", "name", "family", "style", "mine")} for f in cardnews.font_list(bool(refresh))]


@router.post("/cardfonts")
def card_fonts_add(m: FontIn):
    from app.modules.reference import cardnews
    r = _cn(cardnews.add_font, m.name, m.data)
    return {"added": r["added"], "fonts": [{k: f[k] for k in ("id", "name", "family", "style", "mine")} for f in r["fonts"]]}


@router.get("/cardfonts/{fid}/sample", include_in_schema=False)
def card_font_sample(fid: str, text: str = "가나다 글꼴 미리 보기 ABC 123"):
    """글꼴 이름 옆 작은 미리 보기 그림."""
    from fastapi.responses import Response
    from PIL import Image, ImageDraw
    from app.modules.reference import cardnews
    f = cardnews._font_by_id(fid, 30) if fid not in ("고딕", "명조") else cardnews._font("serif" if fid == "명조" else "regular", 30)
    if f is None:
        raise HTTPException(404, "글꼴이 없습니다")
    im = Image.new("RGB", (520, 48), (255, 255, 255))
    ImageDraw.Draw(im).text((8, 6), text[:40], font=f, fill=(20, 20, 20))
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return Response(buf.getvalue(), media_type="image/png", headers={"Cache-Control": "max-age=3600"})


@router.post("/filmposts/{fid}/cards/export")
def fp_cards_export(fid: int):
    from app.modules.reference import cardnews
    return _cn(cardnews.export, fid)


@router.get("/filmposts/{fid}/cards/file/{name}", include_in_schema=False)
def fp_cards_file(fid: int, name: str, dl: int = 0):
    from app.modules.reference import cardnews
    p = _cn(cardnews.file_path, fid, name)
    media = {"png": "image/png", "zip": "application/zip", "txt": "text/plain; charset=utf-8"}[name.rsplit(".", 1)[-1]]
    fname = None
    if dl:
        film = _cn(filmpost.get, fid)["film_title"]
        fname = f"{film}_{name}" if name != "cards.zip" else f"{film}_카드뉴스.zip"
    return FileResponse(p, media_type=media, filename=fname, headers={"Cache-Control": "no-store"})


@router.get("/{ref_id}")
def get_ref(ref_id: int):
    ref = store.get_reference(ref_id)
    if ref is None:
        raise HTTPException(404, f"id={ref_id} 인 레퍼런스가 없습니다.")
    return ref


@router.get("/{ref_id}/related")
def get_related(ref_id: int, limit: int = Query(8, ge=1, le=50)):
    """디자인이 닮은 것 / 내용이 이어지는 것(다른 주제) / insight 연결."""
    return _guard(links.related, ref_id, limit=limit)


@router.get("/{ref_id}/image", include_in_schema=False)
def get_image(ref_id: int):
    ref = store.get_reference(ref_id)
    if ref is None or store.image_path(ref) is None or not store.image_path(ref).exists():
        raise HTTPException(404, "이미지가 없습니다.")
    # 이미지는 바뀌지 않으므로(내용 지문이 파일 이름) 오래 캐시해도 된다.
    return FileResponse(store.image_path(ref), media_type=ref["image_mime"],
                        headers={"Cache-Control": "max-age=31536000, immutable"})


@router.patch("/{ref_id}")
def patch_ref(ref_id: int, p: RefPatch):
    """화면에서 병철이 고칠 때. 보낸 칸만 바뀐다."""
    return _guard(store.update_reference, ref_id, "byeong", **p.model_dump(exclude_unset=True))


@router.delete("/{ref_id}", status_code=204)
def delete_ref(ref_id: int):
    _guard(store.delete_reference, ref_id)
    return Response(status_code=204)
