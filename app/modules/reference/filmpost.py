"""카드뉴스 자료 (v32 — 예전 이름 '영화 게시물' v30. 병철 요청 2026-10-14 '결국 내가 만들고 싶은 것은 인스타그램 카드뉴스야.
카드뉴스에는 배경사진, 글, 음악이 필요해. 글은 영화로 시작해 비슷한 주제의 애니·책(철학·인문학)으로, 또는 인디음악에서 시작해
서정적인 시·소설·산문으로 끝맺을 수도 있어. 네가 도울 것은 내가 글을 쓸 수 있도록 자세한 설명과 엮을 작품, 그에 걸맞는
(인공지능 느낌이 나지 않는) 이미지를 찾는 것. 초고 같은 것은 필요 없어. LLM 들 전부 이 정보를 찾도록').

생각:
- 글은 병철이 쓴다. AI(Gemini·무료 모델·AI 대화 모델·Claude)는 '자료'만 찾고 정리한다 — 초고를 쓰지 않는다.
- 시작점(seed_kind) 둘: 영화 · 음악(인디). 시작점이 주제를 정하고, 그 주제로 다른 작품을 엮는다.
    영화 → 자세한 설명(줄거리·장면·감독 맥락·평단·생각할 거리) + 애니 1~3편 + 책(철학·인문학) 1~3권 (+문학) + 배경음악 후보
    음악 → 자세한 설명(가수·앨범·가사 풀이·소리·인터뷰) + 시·소설·산문 2~4편 (+공식 가사 페이지 주소)
- 이미지 = 실제로 찍거나 만든 것: 영화 포스터·장면, 애니 포스터, 앨범 표지, 책 표지, 작가·가수 사진(위키미디어),
  분위기 사진은 사진가의 실제 사진(Openverse '사진' 분류·Pexels·Unsplash). AI 가 만든 그림(생성 이미지)은 쓰지 않는다.
- 저작권: 인용은 실제 문장만(원문 확인 — verify_quote), 한 대목 300자 이하·출처. 노래 가사는 옮기지 않고 풀어 쓰며 공식 가사 페이지로 연결.
  그림은 data/ref_images 에 참고용 사본만(git 제외) + 출처. 게시 전 사용 범위는 병철이 확인.

한 자료가 지나가는 단계 (ref_filmposts.step — 서버가 10분마다, 또는 화면 버튼으로):
  조사        웹 글 찾아 읽기(+영화 위키백과 문서) + Gemini(구글 검색) 기본 정보·평단·생각할 거리 후보 /
              유튜브 해석·리뷰·인터뷰 영상 3편 → 유튜브 요약(분야 '레퍼런스' — Gemini 가 영상을 직접 봄)
  영상 기다림  요약이 끝날 때까지 (최대 WAIT_MIN 분)
  엮기        Gemini(구글 검색): 시작점의 자세한 설명(dossier) + 엮을 작품(links)마다 자세한 설명·맞닿는 지점·다른 점·실제 인용 + 음악 후보
              → 인용 원문 확인(못 찾으면 요지로, 다른 실제 대목으로 다시 채움)
  음악·이미지  곡이 실제로 있는지(유튜브·한국 iTunes) + 가사 페이지 주소 / 포스터·장면·애니·앨범·책 표지·인물 사진 / 실사진 분위기 배경(이미지 모음)
  끝          → 병철이 자료를 읽고 직접 글을 씀 → [카드뉴스 만들기] 작업대(cardnews.py)에서 카드에 글을 넣고 그림을 고름
"""
from __future__ import annotations

import json
import os
import math
import re
import threading
import time
import urllib.parse
from datetime import datetime, timedelta
from typing import Any, Optional

from app.core.db import get_conn

STAGE = "레퍼런스"
STEPS = ["조사", "영상 기다림", "엮기", "음악·이미지", "줄글", "끝"]   # v32.1 줄글 = 모든 자료를 한 편의 참고 글로
LEGACY_STEPS = {"구성": "엮기", "초고": "끝"}   # v30 영화 게시물의 단계 이름 → v32
STATES = ("후보", "진행 중", "완성", "멈춤", "채택", "보관")
SEED_KINDS = ("영화", "음악")
LINK_KINDS = ("애니", "책(철학)", "책(인문학)", "소설", "시", "산문", "영화", "음악")
WAIT_MIN = 90            # 유튜브 요약을 기다리는 최대 분
VIDEOS = 3               # 조사할 해석·리뷰 영상 수
VIDEO_MIN, VIDEO_MAX = 4, 60   # 영상 길이(분) — 너무 짧은 쇼츠·너무 긴 라이브는 빼고
QUOTE_MAX = 300
MAX_TRIES = 3            # 한 단계가 연달아 실패하면 '멈춤'

RULES = [
    {"key": "목적", "title": "1. 목적 — 자료만, 글은 병철이",
     "rule": "목적은 병철이 인스타그램 카드뉴스(배경사진 + 글 + 음악)를 직접 쓰도록 돕는 것이다. AI 는 초고를 쓰지 않는다. "
             "병철이 읽고 생각을 엮을 수 있게 자세하고 정확한 자료(설명·엮을 작품·이미지·음악)를 찾아 정리한다."},
    {"key": "시작점", "title": "2. 시작점 — 영화 또는 인디음악",
     "rule": "자료는 영화 한 편(최근 개봉작 또는 평단의 찬사를 받은 고전) 또는 인디음악 한 곡(국내 위주)에서 시작한다. 시작점이 주제를 정한다. "
             "제목·원제·감독/가수·연도를 정확히 적는다."},
    {"key": "영화 설명", "title": "3. 영화의 자세한 설명",
     "rule": "영화: 한 문단 개요, 결말 전까지의 줄거리와 결말(스포일러, 따로), 핵심 장면 3~5개(무엇이 보이고 무엇을 뜻하나), "
             "감독·원작·제작 맥락, 평단·관객 반응, 감독이 밝힌 의도(출처), 생각할 거리(철학적 질문·현실 비판, 근거 장면)."},
    {"key": "음악 설명", "title": "4. 음악의 자세한 설명",
     "rule": "음악: 가수·밴드 소개, 앨범과 발표 맥락, 가사 풀이(화자·장면과 이미지·감정의 흐름을 절 순서대로 — 가사 원문은 옮기지 않고 "
             "공식 가사 페이지 주소를 단다), 소리·편곡이 가사와 맞물리는 방식, 가수가 인터뷰에서 밝힌 이야기(출처), 생각할 거리."},
    {"key": "엮기", "title": "5. 엮을 작품",
     "rule": "영화에서 시작하면 비슷한 주제의 애니메이션 1~3편과 책(철학·인문학) 1~3권(필요하면 문학 1편)을, 음악에서 시작하면 "
             "시·소설·산문 2~4편을 엮는다. 작품마다: 기본 정보, 자세한 설명(줄거리·핵심 개념), 시작점과 맞닿는 지점(구체적 장면·대목끼리), "
             "서로 다르게 보는 점, 함께 던질 질문."},
    {"key": "인용", "title": "6. 인용과 저작권",
     "rule": f"인용은 그 작품에 실제로 있는 문장만, 한 대목 {QUOTE_MAX}자 이하, 작품·저자·(가능하면) 장·쪽·번역본을 밝힌다. 원문(원어 또는 널리 "
             "쓰이는 영어 번역)을 함께 적고 서버가 원문을 확인한다 — 확인 못 하면 따옴표 없이 요지로. 노래 가사는 인용하지 않는다. "
             "저작권이 살아 있는 시는 짧게(한두 행)만, 저작권이 끝난 시(작가 사망 70년 지난 것)는 원문을 적어도 된다."},
    {"key": "이미지", "title": "7. 이미지 — 인공지능 느낌이 나지 않게",
     "rule": "AI 가 만든 그림은 쓰지 않는다. 영화 포스터·장면, 애니 포스터, 앨범 표지, 책 표지, 작가·가수 사진처럼 실제 작품의 그림과 "
             "사진가가 찍은 실제 사진(분위기 배경)만. 출처·저작자를 남기고, 게시 전 사용 범위는 병철이 확인한다."},
    {"key": "음악 고르기", "title": "8. 배경음악",
     "rule": "카드뉴스의 배경음악: 음악에서 시작했으면 그 곡, 영화에서 시작했으면 생각할 거리와 맞는 곡(국내·인디 위주) 3~4곡 후보. "
             "실제로 있는 곡만(유튜브·음원 검색으로 확인), 왜 맞는지 한두 문장, 가사는 옮기지 않는다."},
    {"key": "조사", "title": "9. 조사",
     "rule": "Gemini 로 유튜브(해석·리뷰·강의·인터뷰 — 영상을 직접 봄)와 웹 글(평론·인터뷰·해설)을 찾아 읽고 쌓는다. "
             "근거 없는 주장·숫자를 쓰지 않고 출처를 남긴다. 모르면 모른다고 쓴다."},
    {"key": "줄글", "title": "10. 기본은 줄글",
     "rule": "병철에게 보여 주는 자료와 답의 기본 형식은 줄글이다(병철 2026-10-15 '항상 기본값은 줄글'). 목록·표·글머리표는 병철이 따로 원할 때만. "
             "모은 자료는 마지막에 한 편의 긴 참고 글(줄거리·핵심 장면·맥락·생각할 거리·엮은 작품·인용·음악·그림)로 이어 쓴다 — 카드 초고가 아니라 병철이 읽고 글을 쓸 바탕."},
]


def rules_text(short: bool = False) -> str:
    """모든 LLM 의 지시문에 들어가는 같은 글 (AI 대화 모델·Claude 대화창·Gemini·무료 모델)."""
    head = "## 카드뉴스 자료 규칙 (병철이 정함 — 모든 AI 가 따른다)"
    rs = RULES[:7] if short else RULES
    return head + "\n" + "\n".join(f"- {r['title']}: {r['rule']}" for r in rs)


class FilmError(ValueError):
    pass


SCHEMA = """
CREATE TABLE IF NOT EXISTS ref_filmposts (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    film_title  TEXT NOT NULL,
    film_year   INTEGER,
    film_kind   TEXT,                 -- 최신 · 고전
    film_why    TEXT,                 -- 왜 이 영화인가 (후보일 때)
    film        TEXT,                 -- JSON: 원제·감독·나라·한 줄 소개·평단 반응
    title       TEXT,                 -- 게시물 제목
    note        TEXT,                 -- 병철이 적은 관심사
    state       TEXT NOT NULL DEFAULT '후보',
    step        TEXT,
    tries       INTEGER NOT NULL DEFAULT 0,
    error       TEXT,
    research    TEXT,                 -- JSON: {videos:[...], articles:[...], sources:[...], themes:[...], at}
    questions   TEXT,                 -- JSON
    books       TEXT,                 -- JSON
    music       TEXT,                 -- JSON (첫 번째 picked = 배경음악)
    images      TEXT,                 -- JSON
    outline     TEXT,                 -- JSON 카드
    caption     TEXT,
    hashtags    TEXT,                 -- JSON
    warnings    TEXT,                 -- JSON: 규칙 점검 결과
    models      TEXT,                 -- JSON: 단계마다 쓴 모델
    piece_id    INTEGER,              -- 초고 (ref_pieces, 인스타)
    created_by  TEXT NOT NULL DEFAULT 'byeong',
    decision_note_id INTEGER,
    step_at     TEXT,
    created_at  TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    updated_at  TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);
CREATE INDEX IF NOT EXISTS ref_filmposts_state ON ref_filmposts(state, step);
"""
MIGRATE = {"seed_kind": "TEXT DEFAULT '영화'", "seed_artist": "TEXT", "dossier": "TEXT", "links": "TEXT",   # v32 카드뉴스 자료
           "brief": "TEXT", "brief_at": "TEXT",   # v32.1 참고 글(줄글)
           "manual": "INTEGER DEFAULT 0"}   # v32.3 자료 찾기 없이 내 이미지·글로만
CHAT_SCHEMA = """
CREATE TABLE IF NOT EXISTS ref_filmpost_chat (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    fid       INTEGER NOT NULL,          -- ref_filmposts.id
    q         TEXT NOT NULL,             -- 병철이 더 알고 싶은 것
    a         TEXT,                      -- 답 (줄글)
    state     TEXT NOT NULL DEFAULT '대기',   -- 대기 · 도는 중 · 완료 · 실패
    who       TEXT,                      -- 답한 모델 (ai:google/…, claude)
    sources   TEXT,                      -- JSON [{title,url}]
    error     TEXT,
    appended  INTEGER DEFAULT 0,         -- 참고 글 끝에 덧붙였나
    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    answered_at TEXT
);
CREATE INDEX IF NOT EXISTS ref_filmpost_chat_fid ON ref_filmpost_chat(fid, id);
"""
JSON_COLS = ("film", "research", "questions", "books", "music", "images", "outline", "hashtags", "warnings", "models", "dossier", "links")
_MIGRATED = False
_LOCK = threading.Lock()
_SEARCH_COOL: dict = {}   # 구글 검색 도구 한도에 걸린 모델 → 다시 써 볼 시각 (생성 한도와 따로)
_JOB: dict = {"running": False, "what": None, "started": None, "stage": None, "last": None}


def _conn():
    global _MIGRATED
    c = get_conn()
    c.executescript(SCHEMA)
    c.executescript(CHAT_SCHEMA)
    if not _MIGRATED:   # 기존 자료를 지우지 않고 칸만 더함
        have = {r[1] for r in c.execute("PRAGMA table_info(ref_filmposts)").fetchall()}
        with c:
            for col, typ in MIGRATE.items():
                if col not in have:
                    c.execute(f"ALTER TABLE ref_filmposts ADD COLUMN {col} {typ}")
        _MIGRATED = True
    return c


def _q(sql: str, params=()) -> list[dict]:
    c = _conn()
    try:
        return [dict(r) for r in c.execute(sql, params).fetchall()]
    finally:
        c.close()


def _x(sql: str, params=()) -> int:
    c = _conn()
    try:
        with c:
            return c.execute(sql, params).lastrowid
    finally:
        c.close()


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _row(r: dict) -> dict:
    for k in JSON_COLS:
        try:
            r[k] = json.loads(r[k]) if r.get(k) else None
        except ValueError:
            r[k] = None
    return r


def _set(fid: int, **kw) -> None:
    if not kw:
        return
    vals = [json.dumps(v, ensure_ascii=False) if k in JSON_COLS and v is not None else v for k, v in kw.items()]
    _x(f"UPDATE ref_filmposts SET {', '.join(f'{k} = ?' for k in kw)}, updated_at = ? WHERE id = ?", (*vals, _now(), fid))


def get(fid: int) -> dict:
    r = _q("SELECT * FROM ref_filmposts WHERE id = ?", (fid,))
    if not r:
        raise FilmError(f"카드뉴스 자료 #{fid} 가 없습니다")
    p = _row(r[0])
    vids = ((p.get("research") or {}).get("videos")) or []
    if vids:   # 유튜브 요약 상태는 그때그때
        from app.modules.youtube import store as Y
        for v in vids:
            if v.get("note_id"):
                try:
                    n = Y.get(v["note_id"], full=False)
                    v.update({"state": n.get("state"), "one_line": n.get("one_line"), "title_ko": n.get("title_ko")})
                except Exception:   # noqa: BLE001 — 지운 요약
                    v["state"] = "없음"
    if p.get("piece_id"):
        try:
            from app.modules.reference import drafts
            pc = drafts.get_piece(p["piece_id"], with_compare=False)
            p["piece"] = {"id": pc["id"], "title": pc["title"], "status": pc["status"], "rewrite_requested": pc.get("rewrite_requested")}
        except Exception:   # noqa: BLE001
            p["piece"] = None
    p["chat"] = chat_list(fid)
    return p


def listing(state: Optional[str] = None, limit: int = 60) -> dict:
    if state:
        rows = _q("SELECT * FROM ref_filmposts WHERE state = ? ORDER BY updated_at DESC LIMIT ?", (state, limit))
    else:
        rows = _q("SELECT * FROM ref_filmposts ORDER BY CASE state WHEN '진행 중' THEN 0 WHEN '멈춤' THEN 1 WHEN '완성' THEN 2 "
                  "WHEN '후보' THEN 3 WHEN '채택' THEN 4 ELSE 5 END, updated_at DESC LIMIT ?", (limit,))
    counts = {r["state"]: r["n"] for r in _q("SELECT state, COUNT(*) n FROM ref_filmposts GROUP BY state")}
    return {"items": [_row(r) for r in rows], "counts": counts, "rules": RULES, "steps": STEPS, "job": job(), "can": can()}


def can() -> dict:
    from app.modules.youtube import store as Y
    ok, why = Y.ready()
    return {"gemini": ok, "why": why}


# ---------------------------------------------------------------- Gemini (+ 구글 검색 근거)

def _who(model: str) -> str:
    return f"ai:google/{model}"


def ask(prompt: str, *, search: bool = True, max_tokens: int = 12000, parts: Optional[list] = None,
        json_mode: bool = True) -> tuple[Any, dict]:
    """Gemini 한 번. search=True 면 구글 검색으로 근거를 찾아 답함(답과 함께 근거 주소 sources·검색어 queries).
    검색 도구를 쓰는 답은 JSON 모드를 함께 켤 수 없어, 글로 받은 뒤 JSON 을 꺼낸다."""
    from app.modules.reference import free_llm as FL
    from app.modules.youtube import store as Y
    ok, why = Y.ready()
    if not ok:
        raise FilmError(why)
    from app.modules.chat import models as M
    base_cfg = {"maxOutputTokens": max_tokens, "temperature": 0.4}
    contents = [{"role": "user", "parts": [*(parts or []), {"text": prompt}]}]
    try:
        ranked = [m for m in Y._ranked() if not M.cooling(m)]
    except Exception:   # noqa: BLE001
        ranked = []
    if not ranked:
        try:
            ranked = [Y._model()]
        except Y.YtError as e:
            raise FilmError(str(e)) from None
    errors: list[str] = []

    def call(model: str, with_search: bool) -> Optional[dict]:
        body: dict = {"contents": contents, "generationConfig": dict(base_cfg)}
        if with_search:
            body["tools"] = [{"google_search": {}}]
        elif json_mode:
            body["generationConfig"]["responseMimeType"] = "application/json"
        try:
            return Y._post(model, body, 420)   # 한 모델이 멈춰 있으면 7분 뒤 다음 모델로
        except Y._HttpErr as e:
            low = str(e).lower()
            if with_search and (e.status == 429 or (e.status == 400 and ("tool" in low or "search" in low or "ground" in low))):
                _SEARCH_COOL[model] = time.time() + (3600 if e.status == 429 else 86400)   # 이 모델은 검색만 잠시 못 씀
                errors.append(f"{model} 검색 {e.status}")
                return None
            if not e.status:   # 연결 끊김·읽기 시간 초과(상태 0) → 식히지 않고 다음 모델 (v30.9.9 — 구성 단계가 한 번에 멈췄음)
                errors.append(f"{model}: {Y._friendly(e)[:140]}")
                return None
            if e.status in (403, 404, 429) or e.status >= 500:   # 없어진 모델(404)·막힘·바쁨 → 다음 모델
                Y._cool(model, e)
                errors.append(f"{model}: {Y._friendly(e)[:140]}")
                return None
            raise FilmError(Y._friendly(e)) from None

    resp, model, grounded = None, None, False
    if search:   # ① 검색을 쓸 수 있는 모델을 차례로 (검색 한도는 모델마다 따로)
        for m in ranked[:5]:
            if _SEARCH_COOL.get(m, 0) > time.time():
                continue
            resp = call(m, True)
            if resp is not None:
                model, grounded = m, True
                break
    if resp is None:   # ② 검색 없이 (근거 주소 없음 — 단계마다 표시)
        for m in ranked[:5]:
            try:
                if M.cooling(m):
                    continue
            except Exception:   # noqa: BLE001
                pass
            resp = call(m, False)
            if resp is not None:
                model = m
                break
    if resp is None:
        raise FilmError("Gemini 를 부르지 못했습니다 — " + " / ".join(errors[-4:]))
    try:
        text, use = Y._text_of(resp)
    except Y.YtError as e:
        raise FilmError(str(e)) from None
    gm = ((resp.get("candidates") or [{}])[0].get("groundingMetadata")) or {}
    srcs, seen = [], set()
    for ch in gm.get("groundingChunks") or []:
        w = ch.get("web") or {}
        if w.get("uri") and w["uri"] not in seen:
            seen.add(w["uri"])
            srcs.append({"title": w.get("title") or "", "url": w["uri"]})
    use.update({"model": model, "who": _who(model), "grounded": grounded and bool(srcs), "sources": srcs,
                "queries": gm.get("webSearchQueries") or []})
    if not json_mode:
        return text.strip(), use
    try:
        return FL._json_from(text), use
    except ValueError:
        if use.get("finish") == "MAX_TOKENS":
            raise FilmError("Gemini 답이 길어 중간에 끊겼습니다") from None
        raise FilmError("Gemini 답이 JSON 모양이 아닙니다") from None


# ---------------------------------------------------------------- 유튜브 검색 (키 없음 — 검색 결과 페이지)

_SEG = '"videoRenderer":{"videoId":"'
_T = re.compile(r'"title":\{"runs":\[\{"text":"((?:[^"\\]|\\.)*)"')
_CH = re.compile(r'"(?:longBylineText|ownerText)":\{"runs":\[\{"text":"((?:[^"\\]|\\.)*)"')
_LEN = re.compile(r'"lengthText":\{"accessibility":\{"accessibilityData":\{"label":"[^"]*"\}\},"simpleText":"(\d{1,2}:\d{2}(?::\d{2})?)"')
_VIEWS = re.compile(r'"viewCountText":\{"simpleText":"([^"]*)"')
_AGO = re.compile(r'"publishedTimeText":\{"simpleText":"([^"]*)"')


def _unq(raw: str) -> str:
    try:
        return json.loads(f'"{raw}"')
    except ValueError:
        return raw


def _views_n(t: Optional[str]) -> int:
    if not t:
        return 0
    m = re.search(r"([\d.,]+)\s*(만|천|억|K|M|B)?", t.replace(" ", ""), re.I)
    if not m:
        return 0
    n = float(m.group(1).replace(",", ""))
    mul = {"천": 1e3, "만": 1e4, "억": 1e8, "k": 1e3, "m": 1e6, "b": 1e9}.get((m.group(2) or "").lower(), 1)
    return int(n * mul)


def parse_search(html: str, n: int = 12) -> list[dict]:
    """유튜브 검색 결과 페이지 → 영상들(위에서부터). 2026-10-14 실제 페이지: videoRenderer 덩어리(제목·채널·길이·조회수·올린 때)."""
    out, seen = [], set()
    for seg in html.split(_SEG)[1:]:
        vid = seg[:11]
        if not re.fullmatch(r"[A-Za-z0-9_-]{11}", vid) or vid in seen:
            continue
        seen.add(vid)
        part = seg[:9000]
        mt, mc, ml, mv, ma = _T.search(part), _CH.search(part), _LEN.search(part), _VIEWS.search(part), _AGO.search(part)
        mins = None
        if ml:
            p = [int(x) for x in ml.group(1).split(":")]
            mins = round((p[0] * 3600 + p[1] * 60 + p[2] if len(p) == 3 else p[0] * 60 + p[1]) / 60, 1)
        out.append({"video_id": vid, "url": f"https://www.youtube.com/watch?v={vid}", "title": _unq(mt.group(1)) if mt else "",
                    "channel": _unq(mc.group(1)) if mc else "", "minutes": mins, "views": mv.group(1) if mv else "",
                    "views_n": _views_n(mv.group(1) if mv else ""), "ago": ma.group(1) if ma else ""})
        if len(out) >= n:
            break
    return out


def yt_search(query: str, n: int = 12) -> list[dict]:
    from app.modules.youtube import channels as C
    url = "https://www.youtube.com/results?" + urllib.parse.urlencode({"search_query": query, "hl": "ko", "gl": "KR"})
    return parse_search(C._get(url, missing=""), n)


# ---------------------------------------------------------------- 웹 글 찾기 (키 없음 — Gemini 구글 검색이 한도일 때도 실제 글을 읽게)

_BROWSER_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/141.0 Safari/537.36"
_SKIP_SITES = ("youtube.com", "youtu.be", "instagram.com", "facebook.com", "tiktok.com", "x.com", "twitter.com", "pinterest.")


def _clean_html(t: str) -> str:
    import html as H
    return re.sub(r"\s+", " ", H.unescape(re.sub(r"<[^>]+>", " ", t or ""))).strip()


def _ddg(q: str) -> list[dict]:
    import httpx
    r = httpx.post("https://html.duckduckgo.com/html/", data={"q": q, "kl": "kr-kr"},
                   headers={"User-Agent": _BROWSER_UA, "Accept-Language": "ko,en;q=0.8"}, timeout=20, follow_redirects=True)
    if r.status_code >= 400:
        raise FilmError(f"DuckDuckGo {r.status_code}")
    out = []
    for m in re.finditer(r'<a[^>]+class="result__a"[^>]+href="([^"]+)"[^>]*>(.*?)</a>(.*?)(?=<a[^>]+class="result__a"|$)', r.text, re.S):
        href, title, rest = m.group(1), _clean_html(m.group(2)), m.group(3)
        u = urllib.parse.parse_qs(urllib.parse.urlparse(href.replace("&amp;", "&")).query).get("uddg", [href])[0]
        if u.startswith("//"):
            u = "https:" + u
        sn = re.search(r'class="result__snippet"[^>]*>(.*?)</a>', rest, re.S)
        if u.startswith("http") and "duckduckgo.com" not in u:
            out.append({"url": u, "title": title, "snippet": _clean_html(sn.group(1)) if sn else "", "via": "DuckDuckGo"})
    return out


def _bing_real(u: str) -> str:
    """Bing 의 건너가기 주소(bing.com/ck/a?...&u=a1<base64>) → 진짜 주소. (v30.9 — 이걸 안 풀어 모든 결과가 bing.com 한 곳으로 겹쳤음)"""
    import base64
    if "bing.com/ck/" not in u:
        return u
    v = (urllib.parse.parse_qs(urllib.parse.urlparse(u).query).get("u") or [""])[0]
    if v.startswith("a1"):
        b = v[2:]
        try:
            real = base64.urlsafe_b64decode(b + "=" * (-len(b) % 4)).decode("utf-8", "replace")
            if real.startswith("http"):
                return real
        except Exception:   # noqa: BLE001
            pass
    return u


def _bing(q: str) -> list[dict]:
    import httpx
    ko = _has_hangul(q)   # 영어 구절 확인은 영어 시장으로 (한국 시장은 따옴표 구절을 무시한 결과를 줬음)
    r = httpx.get("https://www.bing.com/search?" + urllib.parse.urlencode({"q": q, "setlang": "ko" if ko else "en", "cc": "KR" if ko else "US"}),
                  headers={"User-Agent": _BROWSER_UA, "Accept-Language": "ko,en;q=0.8"}, timeout=20, follow_redirects=True)
    if r.status_code >= 400:
        raise FilmError(f"Bing {r.status_code}")
    out = []
    for blk in r.text.split('<li class="b_algo"')[1:]:
        m = re.search(r'<h2[^>]*>\s*<a[^>]+href="(https?://[^"]+)"[^>]*>(.*?)</a>', blk, re.S)
        if not m:
            continue
        sn = re.search(r"<p[^>]*>(.*?)</p>", blk, re.S)
        out.append({"url": _bing_real(m.group(1).replace("&amp;", "&")), "title": _clean_html(m.group(2)),
                    "snippet": _clean_html(sn.group(1)) if sn else "", "via": "Bing"})
    return out


def _ddg_lite(q: str) -> list[dict]:
    import httpx
    r = httpx.post("https://lite.duckduckgo.com/lite/", data={"q": q, "kl": "kr-kr"},
                   headers={"User-Agent": _BROWSER_UA, "Accept-Language": "ko,en;q=0.8"}, timeout=20, follow_redirects=True)
    if r.status_code >= 400:
        raise FilmError(f"DuckDuckGo lite {r.status_code}")
    out = []
    for m in re.finditer(r"<a[^>]+href=\"([^\"]+)\"[^>]*class=['\"]result-link['\"][^>]*>(.*?)</a>|<a[^>]+class=['\"]result-link['\"][^>]+href=\"([^\"]+)\"[^>]*>(.*?)</a>", r.text, re.S):
        href = (m.group(1) or m.group(3) or "").replace("&amp;", "&")
        title = _clean_html(m.group(2) or m.group(4))
        u = urllib.parse.parse_qs(urllib.parse.urlparse(href).query).get("uddg", [href])[0]
        if u.startswith("//"):
            u = "https:" + u
        if u.startswith("http") and "duckduckgo.com" not in u:
            out.append({"url": u, "title": title, "snippet": "", "via": "DuckDuckGo lite"})
    return out


def _get_text(url: str, timeout: int = 20) -> str:
    """urllib 로 GET (reading.fetch_web_text 와 같은 방식 — httpx 요청은 DuckDuckGo 가 빈 쪽을 주는 날이 있었음, v30.9)."""
    import urllib.request
    from app.modules.reference import reading
    req = urllib.request.Request(url, headers={"User-Agent": reading.UA, "Accept-Language": "ko,en;q=0.8", "Accept-Encoding": "identity"})
    with urllib.request.urlopen(req, timeout=timeout) as res:
        raw = res.read(2_000_000)
        cs = res.headers.get_content_charset() or "utf-8"
    return raw.decode(cs, errors="replace")


def _ddg_links(html_text: str, via: str) -> list[dict]:
    out = []
    for m in re.finditer(r'<a\b[^>]*class="result__a"[^>]*>(.*?)</a>', html_text, re.S):
        tag = m.group(0)
        hm = re.search(r'href="([^"]+)"', tag)
        if not hm:
            continue
        href = hm.group(1).replace("&amp;", "&")
        u = urllib.parse.parse_qs(urllib.parse.urlparse(href).query).get("uddg", [href])[0]
        if u.startswith("//"):
            u = "https:" + u
        if u.startswith("http") and "duckduckgo.com" not in u:
            out.append({"url": u, "title": _clean_html(m.group(1)), "snippet": "", "via": via})
    return out


def _ddg_get(q: str) -> list[dict]:
    """DuckDuckGo HTML 을 urllib GET 으로 (노트북에서 결과가 나오는 방식)."""
    t = _get_text("https://html.duckduckgo.com/html/?" + urllib.parse.urlencode({"q": q}))
    out = _ddg_links(t, "DuckDuckGo")
    if not out:
        tm = re.search(r"<title>(.*?)</title>", t, re.S)
        _WEB_LOG.append(f"DuckDuckGo 빈 쪽: {_clean_html(tm.group(1))[:40] if tm else len(t)}")
    return out


_WEB_LOG: list[str] = []   # 마지막 검색들의 엔진별 결과 (조사 기록에 남김 — 왜 0편인지 알 수 있게)


def web_search(q: str, n: int = 8, skip: bool = True) -> list[dict]:
    """검색 결과 페이지(키 없음): DuckDuckGo HTML(urllib GET) → Bing(건너가기 주소 풂) → DuckDuckGo POST → lite. 유튜브·SNS·bing.com 은 뺌."""
    for fn in (_ddg_get, _bing, _ddg, _ddg_lite):
        try:
            hits = [h for h in fn(q) if not (skip and any(sk in h["url"] for sk in _SKIP_SITES)) and "bing.com/" not in h["url"]]
            _WEB_LOG.append(f"{fn.__name__} '{q[:30]}': {len(hits)}")
        except Exception as e:   # noqa: BLE001
            hits = []
            _WEB_LOG.append(f"{fn.__name__} '{q[:30]}': {type(e).__name__} {str(e)[:80]}")
        if hits:
            return hits[:n]
        time.sleep(1.0)
    return []


def read_articles(queries: list[str], k: int = 5, max_chars: int = 3500) -> list[dict]:
    """여러 검색어로 찾은 글 중 앞의 k편을 실제로 읽음 (본문 일부) — Gemini 에 재료로, 주소는 진짜."""
    from app.modules.reference import reading
    seen, lists = set(), []
    for q in queries:
        if not q:
            continue
        one = []
        for h in web_search(q, 8):
            key = re.sub(r"[?#].*$", "", h["url"]).rstrip("/")
            if key in seen:
                continue
            seen.add(key)
            one.append(h)
        lists.append(one)
        time.sleep(0.6)
    # 검색어마다 번갈아 하나씩 — 한 검색어(한국어 블로그)로만 채워지지 않게, 평론·해설 쪽이 섞이게
    hits = [h for row in __import__("itertools").zip_longest(*lists) for h in row if h]
    out = []
    for h in hits:
        if len(out) >= k:
            break
        try:
            page = reading.fetch_web_text(h["url"], max_chars=max_chars, timeout=20)
            text = (page.get("text") or "").strip()
        except Exception as e:   # noqa: BLE001 — 로그인·자바스크립트 글은 건너뜀
            _WEB_LOG.append(f"읽기 실패 {urllib.parse.urlparse(h['url']).netloc}: {str(e)[:60]}")
            continue
        if len(text) < 400:
            _WEB_LOG.append(f"본문 짧음 {urllib.parse.urlparse(h['url']).netloc}: {len(text)}자")
            continue
        out.append({**h, "site": page.get("site") or urllib.parse.urlparse(h["url"]).netloc, "author": page.get("author"),
                    "title": page.get("title") or h["title"], "text": text})
    return out


# ---------------------------------------------------------------- 인용 확인 (v30.9 — 규칙 ③ '실제로 그 책에 있는 문장만')
# 생각: 한국어 인용은 번역이라 그대로 찾을 수 없다 → 인용마다 원문(원어 또는 널리 쓰이는 영어 번역) 'original' 을 함께 받고,
# 그 원문의 조각이 ① 프로젝트 구텐베르크 전문(저작권이 끝난 고전) 또는 ② 웹 검색으로 찾은 글 본문에 그대로 있는지 본다.
# 찾으면 확신 '상' + 확인한 주소. 못 찾으면 인용을 요지로 내리고, Gemini 에게 다른 실제 대목을 받아 다시 확인한다(repair).

def _qnorm(s: Optional[str]) -> str:
    return re.sub(r"[^0-9a-z가-힣à-ÿ]+", "", (s or "").lower())


def _windows(original: str) -> list[str]:
    """원문에서 겹치지 않는 조각 셋(앞·가운데·뒤, 각 36자) — 판본마다 앞뒤 구두점·말줄임이 달라도 한 조각은 맞게."""
    n = _qnorm(original)
    if len(n) < 30:
        return [n] if len(n) >= 18 else []
    w = 36 if len(n) >= 60 else 24
    return list(dict.fromkeys([n[:w], n[max(0, len(n) // 2 - w // 2):][:w], n[-w:]]))


def _win_ok(text_n: str, wins: list[str]) -> bool:
    """조각 셋 중 둘 이상(조각이 하나면 그 하나)이 들어 있으면 같은 문장 — 앞부분만 같은 다른 번역본을 막음."""
    return bool(wins) and sum(1 for w in wins if w in text_n) >= max(1, len(wins) - 1)


def _phrase(original: str, words: int = 9, start: int = 0) -> str:
    ws = re.findall(r"[A-Za-zÀ-ÿ'’]+|[가-힣]+", original or "")
    return " ".join(ws[start:start + words])


_GUT_CACHE: dict = {}


def _same_name(a: str, b: str) -> bool:
    """저자 성 비교 — 음역 차이(Dostoevsky/Dostoyevsky, Virgil/Vergilius)를 넘게: 앞 4글자 또는 닮음 0.75 이상."""
    import difflib
    a, b = _qnorm(a), _qnorm(b)
    if not (a and b):
        return False
    n = min(len(a), len(b))
    return a[:4] == b[:4] or difflib.SequenceMatcher(None, a, b).ratio() >= 0.75 or \
        (n >= 5 and difflib.SequenceMatcher(None, a[:n], b[:n]).ratio() >= 0.8)


def _gutenberg_text(title: str, author: str, log: Optional[list] = None) -> Optional[tuple[str, str]]:
    """구텐베르크(gutendex, 키 없음)에서 영어 전문 → (주소, 본문). 저자 이름이 닮은 책만."""
    import httpx
    log = log if log is not None else []
    t_ko, t_en = _split_name(title)
    a_ko, a_en = _split_name(author)
    names = [x for x in re.findall(r"[A-Za-z]+", f"{a_en} {a_ko}") if len(x) >= 4]
    q = t_en or (t_ko if not _has_hangul(t_ko) else "")
    if not q or not names:
        log.append("구텐베르크: 영어 제목·저자가 없어 건너뜀")
        return None
    key = q.lower()
    if key in _GUT_CACHE:
        return _GUT_CACHE[key]
    out = None
    try:
        j = _http_json("https://gutendex.com/books?" + urllib.parse.urlencode({"search": q, "languages": "en"}), timeout=40)
        res = j.get("results") or []
        log.append(f"구텐베르크 '{q[:30]}': {len(res)}권")
        for b in res[:8]:
            anames = re.findall(r"[A-Za-z]+", " ".join(a.get("name") or "" for a in b.get("authors") or []))
            if not any(_same_name(x, y) for x in names for y in anames if len(y) >= 4):
                continue
            fm = b.get("formats") or {}
            url = next((u for k, u in fm.items() if k.startswith("text/plain") and not u.endswith(".zip")), None)
            if not url:
                continue
            r = httpx.get(url, headers={"User-Agent": _ua()}, timeout=90, follow_redirects=True)
            log.append(f"구텐베르크 #{b.get('id')} 받음 {r.status_code} {len(r.text)}자")
            if r.status_code < 400 and len(r.text) > 20000:
                out = (f"https://www.gutenberg.org/ebooks/{b.get('id')}", r.text)
                break
    except Exception as e:   # noqa: BLE001
        log.append(f"구텐베르크 '{q[:30]}': {type(e).__name__} {str(e)[:60]}")
    _GUT_CACHE[key] = out
    return out


def _page_text(url: str) -> str:
    """확인용으로 페이지 글자 전부(본문 뽑기 없이 태그만 지움 — 인용이 옆 칸·각주에 있어도 찾게). HTML·글자 문서만."""
    import html as H
    try:   # urllib 먼저 — 위키미디어는 노트북의 httpx 요청을 403 으로 막았음 (v30.9.7)
        t = _get_text(url, timeout=15)
    except Exception:   # noqa: BLE001
        import httpx
        r = httpx.get(url, headers={"User-Agent": _BROWSER_UA, "Accept-Language": "en,ko;q=0.8"}, timeout=12, follow_redirects=True)
        if r.status_code >= 400:
            raise FilmError(f"응답 {r.status_code}")
        ct = r.headers.get("content-type", "")
        if "html" not in ct and "text" not in ct:
            raise FilmError(f"글 문서가 아님 ({ct[:30]})")
        t = r.text
    t = t[:3_000_000]
    t = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", t, flags=re.S | re.I)
    return H.unescape(re.sub(r"<[^>]+>", " ", t))


def _web_find(original: str, wins: list[str], start: int, tried: set, log: list, pages: int = 4) -> Optional[dict]:
    ph = _phrase(original, 8, start)
    if len(ph) < 15:
        return None
    before = len(_WEB_LOG)
    hits = web_search(f"\"{ph}\"", 8, skip=False)   # 확인할 때는 SNS 글의 요약문도 증거로 씀
    log.append(f"검색 \"{ph[:40]}\": {len(hits)}건 ({'; '.join(_WEB_LOG[before:])[:120]})")
    for h in hits[:pages]:
        if h["url"] in tried:
            continue
        tried.add(h["url"])
        if h.get("snippet") and _win_ok(_qnorm(h["snippet"]), wins):
            return {"url": h["url"], "how": "웹 검색 결과 글"}
        try:
            text = _qnorm(_page_text(h["url"]))
        except Exception as e:   # noqa: BLE001
            log.append(f"읽기 실패 {urllib.parse.urlparse(h['url']).netloc}: {str(e)[:50]}")
            continue
        if _win_ok(text, wins):
            return {"url": h["url"], "how": "웹 글 본문"}
        log.append(f"{urllib.parse.urlparse(h['url']).netloc}: 본문 {len(text)}자에 없음")
    return None


def _author_names(author: str) -> list[str]:
    a_ko, a_en = _split_name(author)
    return [x for x in re.findall(r"[A-Za-z]+|[가-힣]+", f"{a_en} {a_ko}") if len(x) >= 2]


def _books_find(original: str, author: str, log: list) -> Optional[dict]:
    """Google Books 본문 검색(키 없음): 정확한 구절("…")이 그 저자의 책 본문에 있으면 확인. 책 표지 찾기와 같은 API."""
    names = _author_names(author)
    for start in (0, max(1, len(re.findall(r"[A-Za-zÀ-ÿ'’]+|[가-힣]+", original)) // 2 - 3)):
        ph = _phrase(original, 7, start)
        if len(ph) < 15:
            continue
        params = {"q": f"\"{ph}\"", "maxResults": 10}
        if (os.environ.get("GOOGLE_BOOKS_API_KEY") or "").strip():   # 선택: 키가 있으면 하루 한도가 넉넉함 (없어도 됨)
            params["key"] = os.environ["GOOGLE_BOOKS_API_KEY"].strip()
        j = None
        for wait in (0, 4):
            time.sleep(wait)
            try:
                j = _http_json("https://www.googleapis.com/books/v1/volumes?" + urllib.parse.urlencode(params), timeout=15)
                break
            except Exception as e:   # noqa: BLE001 — 429(키 없는 한도)면 4초 쉬고 한 번 더
                log.append(f"Google Books: {str(e)[-30:]}")
                if "429" not in str(e):
                    break
        if j is None:
            continue
        items = j.get("items") or []
        log.append(f"Google Books \"{ph[:30]}\": {len(items)}권")
        for it in items:
            vi = it.get("volumeInfo") or {}
            au = re.findall(r"[A-Za-z]+|[가-힣]+", " ".join(vi.get("authors") or []))
            if any(_same_name(x, y) for x in names for y in au if len(x) >= 4 and len(y) >= 4) or \
               any(x == y for x in names for y in au if _has_hangul(x)):
                return {"url": vi.get("infoLink") or vi.get("canonicalVolumeLink"), "how": f"Google Books 본문 검색 — 『{vi.get('title')}』"}
        time.sleep(0.4)
    return None


def _wikiquote_find(original: str, wins: list[str], log: list) -> Optional[dict]:
    """위키인용집(영어·한국어) 본문 검색 — 이름난 문장은 대개 여기 출처와 함께 있음."""
    ph = _phrase(original, 7, 0)
    if len(ph) < 15:
        return None
    sites = [("ko", "wikiquote", "위키인용집"), ("en", "wikiquote", "위키인용집")] if _has_hangul(original) else \
        [("en", "wikiquote", "위키인용집"), ("en", "wikisource", "위키문헌")]   # 위키문헌 = 저작권이 끝난 번역본 전문
    for lang, site, label in sites:
        try:
            j = _http_json(f"https://{lang}.{site}.org/w/api.php?" + urllib.parse.urlencode(
                {"action": "query", "list": "search", "srsearch": f"\"{ph}\"", "srwhat": "text", "srlimit": 3, "format": "json"}), timeout=15)
        except Exception as e:   # noqa: BLE001
            log.append(f"{label}({lang}): {str(e)[:60]}")
            continue
        hits = (j.get("query") or {}).get("search") or []
        log.append(f"{label}({lang}): {len(hits)}쪽")
        for h in hits:
            url = f"https://{lang}.{site}.org/wiki/" + urllib.parse.quote(h["title"].replace(" ", "_"))
            try:   # 검색은 앞 7단어만 맞춰 봄 → 보이는 문서 글자에서 앞·가운데·뒤 조각까지 맞는지 (다른 번역본 막기)
                # (위키문헌 장(章)은 대개 Page: 문서를 끌어와 보여 줘서 action=raw 에는 본문이 없음 — 그려진 쪽을 읽음, v30.9.6)
                raw = _page_text(f"https://{lang}.{site}.org/w/index.php?" + urllib.parse.urlencode({"title": h["title"], "action": "render"}))
            except Exception as e:   # noqa: BLE001
                log.append(f"{label} 「{h['title']}」 읽기 실패: {str(e)[:40]}")
                continue
            raw_n = _qnorm(raw)
            hit_n = sum(1 for w in wins if w in raw_n)
            if hit_n >= max(1, len(wins) - 1):
                return {"url": url, "how": f"{label} 「{h['title']}」 (조각 {hit_n}/{len(wins)})"}
            log.append(f"{label} 「{h['title']}」: 앞부분만 같고 문장은 다름(다른 번역본?) {hit_n}/{len(wins)}")
    return None


def verify_quote(original: str, title: str, author: str, log: Optional[list] = None, quick: bool = False) -> Optional[dict]:
    """원문 조각이 실제 글에 있는지. 있으면 {url, how}. 순서: Google Books 본문 검색(그 저자의 책) → 위키인용집 → 웹 검색(앞 8단어)
    → 구텐베르크 전문 → 웹 검색(가운데 8단어). (웹 검색은 노트북에서 막히는 날이 있어 API 를 먼저 — v30.9.3)
    quick=True(MCP — 노트북 연결이 60초에 끊김)면 웹 검색 한 번·글 3편만. log 에 단계마다 무엇을 봤는지."""
    log = log if log is not None else []
    wins = _windows(original)
    if not wins:
        log.append("원문이 너무 짧음")
        return None
    v = _books_find(original, author, log) or _wikiquote_find(original, wins, log)
    if v:
        return v
    tried: set = set()
    v = _web_find(original, wins, 0, tried, log, pages=2 if quick else 4)
    if v or quick:
        return v
    if not _has_hangul(original):
        g = _gutenberg_text(title, author, log)
        if g:
            if _win_ok(_qnorm(g[1]), wins):
                return {"url": g[0], "how": "구텐베르크 원문 전문"}
            log.append("구텐베르크 전문에는 없음(다른 번역본)")
    n_words = len(re.findall(r"[A-Za-zÀ-ÿ'’]+|[가-힣]+", original))
    return _web_find(original, wins, max(1, n_words // 2 - 4), tried, log)


REPAIR_PROMPT = """책 『{title}』({author})에서 아래 생각할 거리와 이어지는 실제 대목을 2~3개 찾아라. 구글 검색으로 확인한 대목만.
생각할 거리: {question}
영화: 「{film}」
- original: 대목의 원문 그대로 (영어로 쓰인 책은 영어 원문, 다른 언어로 쓰인 책은 널리 쓰이는 영어 번역본 문장 그대로, 한국어 책은 한국어). 30~70단어. 지어내지 않는다.
- edition: 그 문장이 실린 판본·번역자 (예: Constance Garnett 영역, 1914)
- where: 장·절·쪽(알면)
- ko: original 을 한국어로 옮긴 것 ({qmax}자 이하, 뜻을 바꾸지 않음)
JSON 하나로만: {{"passages": [{{"original": "", "edition": "", "where": "", "ko": ""}}]}}"""


def repair_quote(b: dict, question: str, film: str) -> Optional[dict]:
    """확인 못 한 인용 대신 Gemini 에게 실제 대목을 받아 확인 → 확인된 첫 대목으로 인용을 채움."""
    try:
        data, use = ask(REPAIR_PROMPT.format(title=b.get("title"), author=b.get("author"), question=question or b.get("link") or "",
                                             film=film, qmax=QUOTE_MAX), max_tokens=6000)
    except FilmError as e:
        _WEB_LOG.append(f"인용 다시 찾기 실패 「{b.get('title')}」: {str(e)[:80]}")
        return None
    for ps in ((data or {}).get("passages") or [])[:3] if isinstance(data, dict) else []:
        orig, ko = (ps.get("original") or "").strip(), (ps.get("ko") or "").strip()
        if not orig or not ko or len(ko) > QUOTE_MAX:
            continue
        v = verify_quote(orig, b.get("title") or "", b.get("author") or "")
        if v:
            return {"quote": ko, "original": orig, "where": ps.get("where") or b.get("where"),
                    "translator": f"{ps.get('edition') or '원문'}에서 옮김 ({use['model']})", "confidence": "상",
                    "verified_url": v["url"], "verified_how": v["how"], "check": "확인됨", "repaired": True}
    return None


def verify_books(books: list[dict], questions: list[dict], film: str, outline: Optional[list] = None, repair: bool = True) -> list[dict]:
    """책마다: 인용 원문 확인 → 못 하면(확신 '상'이 아니면) 요지로 내리고 → 다른 실제 대목으로 다시 채우기."""
    outline = outline if outline is not None else []
    for b in books:
        q, orig = (b.get("quote") or "").strip(), (b.get("original") or "").strip()
        if b.get("check") == "확인됨" and q:
            continue
        vlog: list = []
        v = verify_quote(orig, b.get("title") or "", b.get("author") or "", vlog) if (q and orig) else None
        b["check_log"] = vlog[-16:]
        if v:
            b.update({"confidence": "상", "verified_url": v["url"], "verified_how": v["how"], "check": "확인됨"})
            tr = (b.get("translator") or "").strip()
            if _has_hangul(q) and not _has_hangul(orig) and "옮김" not in tr:
                # 확인한 것은 원문(영어)뿐 — 한국어 문장은 AI 가 옮긴 것이므로 출판 번역자 이름을 붙이지 않음 (v30.9.10)
                b["translator_claimed"] = tr or None
                b["translator"] = "원문에서 옮김" + (f" (출판 번역: {tr} — 문장은 다를 수 있음)" if tr else "")
            continue
        if q and (b.get("confidence") or "") == "상" and orig:
            b["check"] = "못 찾음"   # 상으로 적었지만 검색으로 못 찾음 — 경고로 남김(판본 차이일 수 있음)
            continue
        if q:   # 규칙 ③: 확인되지 않은 인용은 따옴표로 쓰지 않는다
            b["summary"] = (b.get("summary") or "").strip() or q
            b["unverified_quote"] = q
            b["quote"] = ""
            for c in outline:
                body = c.get("body") or ""
                for qq in (f"\"{q}\"", f"“{q}”", f"'{q}'", f"‘{q}’"):
                    body = body.replace(qq, f"{q} (요지)")
                c["body"] = body
        b["check"] = "요지"
        if repair:
            qi = b.get("question")
            qtext = ""
            if isinstance(qi, int) and 1 <= qi <= len(questions):
                qtext = questions[qi - 1].get("q") or ""
            fixed = repair_quote(b, qtext or (questions[0].get("q") if questions else ""), film)
            if fixed:
                old = b.get("unverified_quote") or ""
                b.update(fixed)
                if old:
                    for c in outline:
                        c["body"] = (c.get("body") or "").replace(f"{old} (요지)", f"\"{fixed['quote']}\"")
    return books


# ---------------------------------------------------------------- 그림 · 음원 찾기 (키 없음)

def _ua() -> str:
    """위키미디어는 연락처 없는 User-Agent 를 막는다 — .env SEC_USER_AGENT(이름 이메일)를 연락처로."""
    contact = (os.environ.get("SEC_USER_AGENT") or "").strip()
    return f"orchestra/1.0 (personal reference; {contact})" if contact else "orchestra/1.0 (personal reference; https://localhost)"


def _http_json(url: str, timeout: float = 20) -> Any:
    import httpx
    r = httpx.get(url, headers={"User-Agent": _ua(), "Accept": "application/json"}, timeout=timeout, follow_redirects=True)
    if r.status_code >= 400:
        raise FilmError(f"{url.split('?')[0]} 응답 {r.status_code}")
    return r.json()


def _has_hangul(s: Optional[str]) -> bool:
    return bool(s and re.search(r"[가-힣]", s))


def _norm(s: Optional[str]) -> str:
    return re.sub(r"[\s\W_]+", "", (s or "").lower())


def itunes_song(title: str, artist: str) -> Optional[dict]:
    """한국 iTunes 스토어에서 곡 찾기 → 앨범·발매 연도·앨범 표지(600px)·장르. 제목이 맞는 것만."""
    title = _split_name(title)[0] or title
    artist = _split_name(artist)[0] or artist
    results = []
    for term in (f"{artist} {title}".strip(), title):   # 가수 이름이 영어로 등록된 곡도 있어 제목만으로 한 번 더
        try:
            j = _http_json("https://itunes.apple.com/search?" + urllib.parse.urlencode(
                {"term": term, "country": "KR", "entity": "song", "limit": 25, "lang": "ko_kr"}))
            results += j.get("results") or []
        except Exception:   # noqa: BLE001
            continue
        if any(_norm(title) and _norm(title) in _norm(r.get("trackName")) for r in results):
            break
    nt, na = _norm(title), _norm(artist)
    best = None
    for r in results:
        tn, an = _norm(r.get("trackName")), _norm(r.get("artistName"))
        if not tn or (nt not in tn and tn not in nt):
            continue
        score = 2 if (na and (na in an or an in na)) else 0
        if best is None or score > best[0]:
            best = (score, r)
    if not best:
        return None
    r = best[1]
    art = (r.get("artworkUrl100") or "").replace("100x100bb", "600x600bb")
    return {"track": r.get("trackName"), "artist": r.get("artistName"), "album": r.get("collectionName"),
            "year": (r.get("releaseDate") or "")[:4] or None, "genre": r.get("primaryGenreName"), "art_url": art or None,
            "itunes_url": r.get("trackViewUrl"), "artist_match": best[0] > 0}


_KR_GENRES = ("k-pop", "가요", "korean", "케이팝", "인디", "발라드", "트로트", "k-")


def check_song(m: dict) -> dict:
    """음악 후보가 실제로 있는 곡인지 (유튜브 검색 + 한국 iTunes), 국내 음악인지."""
    title, artist = (m.get("title") or "").strip(), (m.get("artist") or "").strip()
    out = {**m, "verified": False, "korean": _has_hangul(artist)}
    it = itunes_song(title, artist) if title else None
    if it:
        out.update({"album": out.get("album") or it["album"], "year": out.get("year") or it["year"], "genre": it["genre"],
                    "art_url": it["art_url"], "itunes_url": it["itunes_url"]})
        if it["artist_match"]:
            out["verified"] = True
        g = (it.get("genre") or "").lower()
        out["korean"] = out["korean"] or _has_hangul(it.get("artist")) or any(k in g for k in _KR_GENRES)
    try:
        hits = yt_search(f"{artist} {title}", 6)
    except Exception:   # noqa: BLE001
        hits = []
    nt = _norm(title)
    a_main, a_alt = _split_name(artist)   # '넥스트 (N.EX.T)' → 넥스트 / NEXT
    names = [x for x in (_norm(a_main), _norm(a_alt), _norm(artist)) if x]
    for h in hits:
        ht, hc = _norm(h["title"]), _norm(h["channel"])
        # 가수 이름이 영상 제목이나 채널에 있어야 함 — 예전엔 '…- Topic' 채널이면 누구 곡이든 통과해,
        # 김광진 「태어나줘서 고마워」가 박정민의 같은 제목 곡으로 확인됐음 (v31)
        if nt and nt in ht and (not names or any(n in ht or n in hc for n in names)):
            out.update({"youtube_url": h["url"], "video_id": h["video_id"], "yt_title": h["title"], "yt_channel": h["channel"]})
            out["verified"] = True
            break
    return out


def _wiki_film_page(title: str, year: Optional[int], original: Optional[str]) -> Optional[tuple[str, dict]]:
    """위키백과(한국어 → 영어)에서 이 영화 문서 찾기 → (언어, REST summary). 제목이 영화와 같은 문서만."""
    tries = [("ko", f"{title} {year or ''} 영화", ("영화",)), ("en", f"{original or title} {year or ''} film", ("film",)),
             ("en", f"{original or title} film", ("film",))]
    for lang, q, must in tries:
        try:
            s = _http_json(f"https://{lang}.wikipedia.org/w/api.php?" + urllib.parse.urlencode(
                {"action": "query", "list": "search", "srsearch": q.strip(), "srlimit": 5, "format": "json"}))
        except Exception:   # noqa: BLE001
            continue
        for hit in ((s.get("query") or {}).get("search") or []):
            try:
                summ = _http_json(f"https://{lang}.wikipedia.org/api/rest_v1/page/summary/" + urllib.parse.quote(hit["title"].replace(" ", "_")))
            except Exception:   # noqa: BLE001
                continue
            desc = f"{summ.get('description') or ''} {summ.get('extract') or ''}"
            if not any(w in desc.lower() for w in must):
                continue
            ht = _norm(re.sub(r"\(.*?\)", "", summ.get("title") or hit["title"]))
            names = [_norm(x) for x in (title, original) if _norm(x)]
            if not any(nm == ht or (len(nm) >= 3 and nm in ht and len(ht) <= len(nm) + 6) for nm in names):
                continue   # 다른 문서(시상식·감독·원작 등)는 받지 않음 — 제목이 영화와 같은 문서만
            years = {int(y) for y in re.findall(r"(?<!\d)((?:19|20)\d\d)(?!\d)", f"{summ.get('title') or ''} {summ.get('description') or ''}")}
            if year and years and not any(abs(int(year) - y) <= 1 for y in years):
                continue   # 같은 제목의 다른 해 영화 (예: 1931년 「프랑켄슈타인」)
            return lang, summ
    return None


def wiki_film(title: str, year: Optional[int], original: Optional[str]) -> Optional[dict]:
    """위키백과 영화 문서의 대표 그림(대개 포스터). 한국어 문서에 그림이 없으면 영어 문서도 본다."""
    found = _wiki_film_page(title, year, original)
    cands = [found] if found else []
    if found and found[0] == "ko" and not ((found[1].get("originalimage") or found[1].get("thumbnail") or {}).get("source")):
        en = _wiki_film_page(original or title, year, original)
        if en and en[0] == "en":
            cands.append(en)
    for lang, summ in cands:
        img = (summ.get("originalimage") or summ.get("thumbnail") or {}).get("source")
        if img and not re.search(r"\.svg", img, re.I):
            return {"url": img, "page_url": ((summ.get("content_urls") or {}).get("desktop") or {}).get("page"),
                    "title": summ.get("title"), "source": f"위키백과({lang})"}
    return None


def wiki_film_text(title: str, year: Optional[int], original: Optional[str], max_chars: int = 6000) -> Optional[dict]:
    """조사 재료: 영화 위키백과 문서 본문(줄거리·제작·평단). 웹 검색이 막혀도 근거 있는 글 한 편은 읽게 (v30.9)."""
    found = _wiki_film_page(title, year, original)
    if not found:
        return None
    lang, summ = found
    try:
        text = _wiki_text(summ.get("title") or "", max_chars=max_chars, lang=lang)
    except Exception:   # noqa: BLE001
        text = summ.get("extract") or ""
    if len(text) < 300:
        return None
    url = ((summ.get("content_urls") or {}).get("desktop") or {}).get("page") or f"https://{lang}.wikipedia.org/wiki/{urllib.parse.quote(summ.get('title') or '')}"
    return {"url": url, "title": summ.get("title"), "site": f"위키백과({lang})", "author": None, "via": "위키백과", "snippet": summ.get("extract") or "",
            "text": text}


def _split_name(s: str) -> tuple[str, str]:
    """'전체주의의 기원 (The Origins of Totalitarianism)' → ('전체주의의 기원', 'The Origins of Totalitarianism')."""
    s = (s or "").strip()
    inner = re.findall(r"\(([^()]*)\)", s)
    main = re.sub(r"\s*\([^()]*\)", "", s).strip()
    return main, (inner[0].strip() if inner else "")


def book_cover(title: str, author: str, title_en: str = "") -> Optional[dict]:
    """책 표지: Google Books(한국어판 먼저, 저자 있이 → 없이) → 원제로 → Open Library(원제·저자 영어 이름)."""
    t_ko, t_en = _split_name(title)
    t_en = t_en or (title_en or "").strip()
    a_ko, a_en = _split_name(author)
    a_ko = a_ko.split()[-1] if a_ko and not _has_hangul(a_ko) else a_ko   # 'Hannah Arendt' → 'Arendt'
    tries = [("ko", t_ko, a_ko), ("ko", t_ko, ""), (None, t_en or t_ko, (a_en or a_ko).split()[-1] if (a_en or a_ko) else "")]
    for lang, tt, aa in tries:
        if not tt:
            continue
        q = f"intitle:{tt}" + (f" inauthor:{aa}" if aa else "")
        params = {"q": q, "maxResults": 5, "printType": "books"}
        if lang:
            params["langRestrict"] = lang
        try:
            j = _http_json("https://www.googleapis.com/books/v1/volumes?" + urllib.parse.urlencode(params))
        except Exception:   # noqa: BLE001
            continue
        for it in j.get("items") or []:
            vi = it.get("volumeInfo") or {}
            img = (vi.get("imageLinks") or {}).get("thumbnail") or (vi.get("imageLinks") or {}).get("smallThumbnail")
            if img:
                img = img.replace("http://", "https://").replace("&edge=curl", "")
                return {"url": img, "page_url": vi.get("infoLink"), "title": vi.get("title"),
                        "credit": ", ".join(vi.get("authors") or []) + (f" · {vi.get('publisher')}" if vi.get("publisher") else ""),
                        "source": "Google Books"}
    try:
        j = _http_json("https://openlibrary.org/search.json?" + urllib.parse.urlencode(
            {"title": t_en or t_ko, "author": (a_en or a_ko or ""), "limit": 3}))
        for d in j.get("docs") or []:
            if d.get("cover_i"):
                return {"url": f"https://covers.openlibrary.org/b/id/{d['cover_i']}-L.jpg", "title": d.get("title"),
                        "page_url": f"https://openlibrary.org{d.get('key')}", "credit": ", ".join(d.get("author_name") or []),
                        "source": "Open Library"}
    except Exception:   # noqa: BLE001
        pass
    return None


def _wiki_page(names: list[str], must: tuple, langs: tuple = ("ko", "en"), extra: str = "") -> Optional[tuple[str, dict]]:
    """위키백과에서 이름이 같은 문서(설명에 must 낱말) → (언어, REST summary). 사람·애니·책 공통 (v32)."""
    names = [n for n in dict.fromkeys(x.strip() for x in names if x and x.strip())]
    for lang in langs:
        for nm in names:
            if lang == "ko" and not _has_hangul(nm):
                continue
            if lang == "en" and _has_hangul(nm):
                continue
            try:
                s = _http_json(f"https://{lang}.wikipedia.org/w/api.php?" + urllib.parse.urlencode(
                    {"action": "query", "list": "search", "srsearch": f"{nm} {extra}".strip(), "srlimit": 5, "format": "json"}))
            except Exception:   # noqa: BLE001
                continue
            for hit in ((s.get("query") or {}).get("search") or []):
                ht = _norm(re.sub(r"\(.*?\)", "", hit["title"]))
                nn = _norm(nm)
                if not (nn == ht or (len(nn) >= 3 and nn in ht and len(ht) <= len(nn) + 8)):
                    continue
                try:
                    summ = _http_json(f"https://{lang}.wikipedia.org/api/rest_v1/page/summary/" + urllib.parse.quote(hit["title"].replace(" ", "_")))
                except Exception:   # noqa: BLE001
                    continue
                desc = f"{summ.get('description') or ''} {summ.get('extract') or ''}".lower()
                if must and not any(w in desc for w in must):
                    continue
                return lang, summ
    return None


def _wiki_img(found: Optional[tuple[str, dict]]) -> Optional[dict]:
    if not found:
        return None
    lang, summ = found
    img = (summ.get("originalimage") or summ.get("thumbnail") or {}).get("source")
    if not img or re.search(r"\.svg", img, re.I):
        return None
    return {"url": img, "page_url": ((summ.get("content_urls") or {}).get("desktop") or {}).get("page"),
            "title": summ.get("title"), "source": f"위키백과({lang})"}


def wiki_person_text(name: str, must: tuple, max_chars: int = 5000) -> Optional[dict]:
    """가수·작가 위키백과 문서 본문 — 조사 재료."""
    main, alt = _split_name(name)
    found = _wiki_page([main, alt], must)
    if not found:
        return None
    lang, summ = found
    try:
        text = _wiki_text(summ.get("title") or "", max_chars=max_chars, lang=lang)
    except Exception:   # noqa: BLE001
        text = summ.get("extract") or ""
    if len(text) < 200:
        return None
    url = ((summ.get("content_urls") or {}).get("desktop") or {}).get("page") or ""
    return {"url": url, "title": summ.get("title"), "site": f"위키백과({lang})", "author": None, "via": "위키백과", "snippet": summ.get("extract") or "",
            "text": text}


PERSON_WORDS = ("작가", "시인", "소설가", "철학자", "감독", "가수", "밴드", "음악", "만화", "애니메이터", "writer", "poet", "novelist",
                "philosopher", "director", "singer", "band", "musician", "animator", "author", "essayist", "수필가", "평론가", "critic")
WORK_WORDS = {"애니": ("애니메이션", "애니", "anime", "animated", "animation", "만화", "manga", "영화", "film", "series", "시리즈"),
              "영화": ("영화", "film", "movie")}


def person_photo(name: str) -> Optional[dict]:
    """작가·감독·가수 사진 (위키백과 대표 그림 — 대개 위키미디어 공용의 실제 사진)."""
    main, alt = _split_name(name)
    return _wiki_img(_wiki_page([main, alt], PERSON_WORDS))


def work_poster(kind: str, title: str, title_en: str = "", year: Any = None) -> Optional[dict]:
    """애니·영화 포스터 (위키백과)."""
    main, alt = _split_name(title)
    names = [main, title_en or alt]
    return _wiki_img(_wiki_page(names, WORK_WORDS.get(kind, WORK_WORDS["영화"])))


def lyrics_links(title: str, artist: str) -> list[dict]:
    """공식 가사가 실린 음원 사이트 곡 페이지 (벅스·멜론·지니·바이브) — 가사는 옮기지 않고 주소로 연결 (v32)."""
    pats = (("bugs.co.kr/track/", "벅스"), ("melon.com/song/detail", "멜론"), ("genie.co.kr/detail/songInfo", "지니"), ("vibe.naver.com/track/", "바이브"))
    out, seen = [], set()
    a = _split_name(artist)[0] or artist
    for q in (f"{a} {title} 가사 벅스", f"{a} {title} 가사 멜론", f"{a} {title} 가사"):
        for h in web_search(q, 8, skip=False):
            for pat, label in pats:
                if pat in h["url"] and label not in seen:
                    seen.add(label)
                    out.append({"site": label, "url": h["url"], "title": h.get("title")})
        if len(out) >= 2:
            break
        time.sleep(0.5)
    return out


def _save(url: Optional[str]) -> Optional[str]:
    if not url:
        return None
    try:
        from app.modules.reference import images
        return images._save_thumb(url)
    except Exception:   # noqa: BLE001
        return None


# ---------------------------------------------------------------- 영화 후보

_POOL: dict = {"at": 0.0, "text": ""}


def _wiki_text(title: str, max_chars: int = 9000, lang: str = "en") -> str:
    import html as H
    import httpx
    r = httpx.get(f"https://{lang}.wikipedia.org/api/rest_v1/page/html/" + urllib.parse.quote(title.replace(" ", "_")),
                  headers={"User-Agent": _ua()}, timeout=40, follow_redirects=True)
    if r.status_code >= 400:
        raise FilmError(f"위키백과 '{title}' 응답 {r.status_code}")
    body = r.text
    i = body.find("<body")
    body = body[i:] if i >= 0 else body
    t = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", body, flags=re.S)
    t = re.sub(r"<(?:/p|br|/tr|/li|/h\d)[^>]*>", "\n", t)
    t = re.sub(r"<td[^>]*>", " | ", t)
    t = H.unescape(re.sub(r"<[^>]+>", " ", t))
    t = re.sub(r"[ \t]+", " ", t)
    t = re.sub(r"\n\s*\n+", "\n", t)
    return t[:max_chars]


def recent_pool() -> str:
    """최근 1년 개봉작 목록 (위키백과 영어판 '한국 영화 목록'·'그해 영화' — 키 없음, 하루 보관).
    Gemini 의 구글 검색이 한도에 걸려도 '최신' 영화를 지어내거나 낡은 영화를 고르지 않게 재료로 준다."""
    if time.time() - _POOL["at"] < 86400 and _POOL["text"]:
        return _POOL["text"]
    y = datetime.now().year
    parts = []
    for title, n in ((f"List of {y} box office number-one films in South Korea", 6000), (f"{y} in film", 14000),
                     (f"List of South Korean films of {y}", 8000), (f"List of {y - 1} box office number-one films in South Korea", 4000)):
        try:
            t = _wiki_text(title, n)
        except Exception as e:   # noqa: BLE001
            _POOL["error"] = f"{type(e).__name__}: {e}"[:200]
            t = ""
        if t:
            parts.append(f"### 위키백과 '{title}'\n{t}")
    if parts:   # 못 받았으면 보관하지 않음 (다음에 다시)
        _POOL.update({"at": time.time(), "text": "\n\n".join(parts), "error": None})
    return "\n\n".join(parts)


SUGGEST_PROMPT = """너는 병철의 인스타그램 카드뉴스 자료를 기획한다. 자료는 영화 한 편 또는 인디음악 한 곡에서 시작한다.
{rules}

오늘은 {today}. 구글 검색으로 확인하며 시작점 후보 {n}개를 골라라. {kind_hint}
- 영화: 최근 1년 안({since} 이후, year 가 {y0} 또는 {y1})에 개봉한 영화와 평단의 찬사를 받은 고전을 섞는다.
  생각할 거리(철학적 질문·현실 비판)가 뚜렷해서 애니메이션·철학/인문학 책과 엮을 수 있는 영화.
- 음악: 국내 인디음악(인디 레이블·자립 음악가·밴드) 중 가사가 서정적이거나 생각할 거리가 있어 시·소설·산문과 엮을 수 있는 곡.
  실제로 발표된 곡만 — 곡 제목·가수·앨범·연도를 정확히. 너무 유명한 주류 가요보다 평단·청자에게 사랑받은 인디 곡.
- 이미 다룬 것은 빼라: {done}
{note}
최근 개봉 영화는 아래 목록(위키백과, 오늘 받은 것)에서 고르는 것을 우선한다 — 이 목록에 없는 '최신' 영화를 지어내지 말 것:
{pool}
JSON 하나로만 답하라:
{{"items": [{{"seed": "영화|음악", "title": "한국어 제목(곡 제목)", "original_title": "원제", "english_title": "영어 제목",
  "year": 2025, "director": "감독(영화)", "artist": "가수·밴드(음악)", "album": "앨범(음악)", "kind": "최신|고전|인디",
  "why": "생각할 거리 한두 문장 (스포일러 없이)", "themes": ["주제 키워드"], "links_hint": ["엮을 만한 작품 (애니·책·시·소설·산문)"]}}]}}"""


def suggest(n: int = 6, kind: str = "섞어", note: Optional[str] = None) -> dict:
    """시작점 후보: kind = 섞어 · 영화 · 음악 · 최신(영화) · 고전(영화)."""
    done = [r["film_title"] for r in _q("SELECT film_title FROM ref_filmposts ORDER BY id DESC LIMIT 80")]
    kind_hint = {"최신": "이번엔 모두 최근 개봉 영화로.", "고전": "이번엔 모두 고전 영화로.", "영화": "이번엔 모두 영화로 (최신·고전 섞어).",
                 "음악": "이번엔 모두 국내 인디음악으로."}.get(kind, "영화와 인디음악을 반반 섞어라.")
    now = datetime.now()
    pool_txt = recent_pool() if kind != "음악" else ""
    data, use = ask(SUGGEST_PROMPT.format(rules=rules_text(short=True), today=now.strftime("%Y-%m-%d"), n=n,
                                          since=(now - timedelta(days=365)).strftime("%Y-%m"), y0=now.year - 1, y1=now.year,
                                          kind_hint=kind_hint, done=", ".join(done[:60]) or "(없음)",
                                          note=f"병철이 원하는 방향: {note}" if note else "",
                                          pool=pool_txt or "(음악만 고르는 중이거나 목록을 못 받음)"), max_tokens=7000)
    items = (data or {}).get("items") or (data or {}).get("films") if isinstance(data, dict) else data
    added, dropped = [], []
    have = {_norm(t) for t in done}
    pool = _norm(pool_txt)
    this_year = datetime.now().year
    for f in items or []:
        t = (f.get("title") or "").strip()
        seed = "음악" if (f.get("seed") == "음악" or f.get("artist") and not f.get("director")) else "영화"
        if not t or _norm(t) in have:
            continue
        try:
            year = int(str(f.get("year") or "")[:4]) if f.get("year") else None
        except ValueError:
            year = None
        if seed == "음악":   # 실제로 있는 곡인지 먼저 확인 (지어낸 곡은 후보로도 두지 않음)
            ck = check_song({"title": t, "artist": f.get("artist") or ""})
            if not ck.get("verified"):
                dropped.append(f"{f.get('artist')} 「{t}」(못 찾음)")
                continue
        elif f.get("kind") == "최신":   # '최근 개봉' = 대략 1년 안 — 낡은 영화·확인 안 되는 영화는 뺌
            in_pool = bool(pool) and any(_norm(x) and _norm(x) in pool for x in (f.get("original_title"), f.get("english_title"), t))
            if not year or year < this_year - 1 or year > this_year or (not use["grounded"] and pool and not in_pool):
                dropped.append(f"{t}({year or '?'})")
                continue
        have.add(_norm(t))
        info = {"original_title": f.get("original_title"), "english_title": f.get("english_title"), "director": f.get("director"),
                "artist": f.get("artist"), "album": f.get("album"), "themes": f.get("themes") or [],
                "links_hint": f.get("links_hint") or f.get("books_hint") or [], "suggest_sources": use.get("sources")[:8]}
        fid = _x("INSERT INTO ref_filmposts (film_title, film_year, film_kind, film_why, film, state, created_by, models, seed_kind, seed_artist) "
                 "VALUES (?, ?, ?, ?, ?, '후보', ?, ?, ?, ?)",
                 (t, year, f.get("kind") if f.get("kind") in ("최신", "고전", "인디") else None, (f.get("why") or "")[:600],
                  json.dumps(info, ensure_ascii=False), use["who"], json.dumps({"후보": use["model"]}, ensure_ascii=False),
                  seed, (f.get("artist") or "").strip() or None))
        added.append(fid)
    return {"added": added, "dropped": dropped, "model": use["model"], "grounded": use["grounded"], "pool_chars": len(pool), "pool_error": _POOL.get("error")}


def start(film_title: str, year: Optional[int] = None, note: Optional[str] = None, by: str = "byeong", here: bool = True,
          seed_kind: str = "영화", artist: Optional[str] = None, manual: bool = False) -> dict:
    """새 자료. seed_kind = 영화 · 음악(artist 필요). here=False(MCP 프로세스): 표에만 넣고 웹 서버에 '진행해 줘'를 알림."""
    t = (film_title or "").strip()
    if len(t) < 1:
        raise FilmError("영화 제목 또는 곡 제목을 적어 주세요")
    if seed_kind not in SEED_KINDS:
        raise FilmError(f"시작점은 {SEED_KINDS} 중 하나")
    if manual:   # v32.3 자료 찾기 없이 — 바로 '완성'으로 두고 내 이미지를 올려 카드뉴스를 만듦
        fid = _x("INSERT INTO ref_filmposts (film_title, film_year, note, state, step, created_by, step_at, seed_kind, seed_artist, manual) "
                 "VALUES (?, ?, ?, '완성', '끝', ?, ?, ?, ?, 1)",
                 (t, year, (note or "").strip() or None, by, _now(), seed_kind, (artist or "").strip() or None))
        return get(fid)
    if seed_kind == "음악" and not (artist or "").strip():
        raise FilmError("음악은 가수·밴드 이름도 적어 주세요")
    same = _q("SELECT id, state FROM ref_filmposts WHERE film_title = ? AND COALESCE(seed_artist, '') = ? AND state IN ('진행 중', '완성', '채택') LIMIT 1",
              (t, (artist or "").strip()))
    if same:
        raise FilmError(f"「{t}」 자료가 이미 있습니다 (#{same[0]['id']}, {same[0]['state']})")
    fid = _x("INSERT INTO ref_filmposts (film_title, film_year, note, state, step, created_by, step_at, seed_kind, seed_artist) "
             "VALUES (?, ?, ?, '진행 중', '조사', ?, ?, ?, ?)",
             (t, year, (note or "").strip() or None, by, _now(), seed_kind, (artist or "").strip() or None))
    kick() if here else ping_server()
    return get(fid)


def ping_server() -> bool:
    """MCP 프로세스에서: 웹 서버(127.0.0.1:8000)에 영화 게시물 진행을 알림. 서버가 꺼져 있으면 켜질 때 10분 주기로 이어 감."""
    try:
        import httpx
        httpx.post("http://127.0.0.1:8000/api/references/filmposts/tick", timeout=3)
        return True
    except Exception:   # noqa: BLE001
        return False


def begin(fid: int, note: Optional[str] = None) -> dict:
    p = get(fid)
    if p["state"] not in ("후보", "멈춤", "보관"):
        raise FilmError(f"#{fid} 는 '{p['state']}' 상태입니다")
    _set(fid, state="진행 중", step=p.get("step") if p["state"] == "멈춤" and p.get("step") else "조사", tries=0, error=None,
         note=(note or "").strip() or p.get("note"), step_at=_now())
    kick()
    return get(fid)


# ---------------------------------------------------------------- 단계

RESEARCH_PROMPT = """너는 병철의 인스타그램 카드뉴스 자료를 위해 조사한다. 구글 검색으로 확인한 사실만 쓴다. 병철은 이 자료를 읽고 직접 글을 쓴다.
{rules}

시작점: 영화 「{film}」{year}
{note}
## 찾아 읽은 글 (웹 검색 결과에서 실제로 읽은 본문 일부)
{found}

조사할 것:
1) 영화 기본 정보 (원제, 감독, 나라, 개봉 연도, 상영 시간, 한 줄 소개 — 스포일러 없이)
2) 평단·관객 반응 (주요 평론가·매체·영화제 수상, 짧게)
3) 이 영화의 생각할 거리 후보 3~5개 — 철학적 질문 또는 현실 비판. 무엇이 그 생각을 일으키는지(장면·설정·인물의 선택)
4) 이 영화를 깊이 읽은 글 4~8편 — 평론·인터뷰·철학/사회 해설 (한국어와 영어 섞어서). 제목·매체·글쓴이·주소·핵심 한두 문장(네 말로).
   아래 '찾아 읽은 글'이 있으면 그 글들을 먼저 쓰고 주소는 그대로 옮긴다(주소를 지어내지 않는다).
5) 감독·배우 인터뷰에서 감독이 밝힌 의도가 있으면 (짧게, 출처와 함께)
6) 엮을 만한 애니메이션·철학/인문학 책 실마리 (평론·영상에서 실제로 언급된 것 먼저)
JSON 하나로만 답하라:
{{"film": {{"title": "", "original_title": "", "director": "", "country": "", "year": 2025, "runtime_min": 0, "logline": "", "kind": "최신|고전",
  "reception": ""}},
 "themes": [{{"q": "생각할 거리 (질문 형태)", "kind": "철학|현실 비판", "evidence": "", "spoiler": false}}],
 "articles": [{{"title": "", "site": "", "author": "", "url": "", "point": ""}}],
 "links_hint": ["엮을 만한 작품"],
 "intent": "감독이 밝힌 의도 (없으면 빈 글)"}}"""

RESEARCH_PROMPT_MUSIC = """너는 병철의 인스타그램 카드뉴스 자료를 위해 조사한다. 구글 검색으로 확인한 사실만 쓴다. 병철은 이 자료를 읽고 직접 글을 쓴다.
{rules}

시작점: 음악 — {artist} 「{film}」{year}
{note}
## 찾아 읽은 글 (웹 검색 결과에서 실제로 읽은 본문 일부)
{found}

조사할 것 (가사 원문은 옮기지 않는다):
1) 곡 기본 정보 (곡 제목, 가수·밴드, 앨범, 발표일, 장르, 레이블, 작사·작곡)
2) 가수·밴드 소개 (언제 시작했나, 음악의 결, 대표 앨범, 인디 신에서의 자리)
3) 이 곡을 다룬 글 4~8편 — 음악 평론(웹진·매체), 인터뷰, 앨범 소개, 청자 해설. 제목·매체·글쓴이·주소·핵심 한두 문장(네 말로).
   아래 '찾아 읽은 글'이 있으면 그 글들을 먼저 쓰고 주소는 그대로 옮긴다(주소를 지어내지 않는다).
4) 가수가 인터뷰·소개글에서 밝힌 곡의 이야기(무엇을 쓰고 싶었나, 출처와 함께)
5) 이 곡의 생각할 거리 후보 3~5개 — 가사의 장면·감정이 어떤 물음을 남기나
6) 엮을 만한 시·소설·산문 실마리 (평론·인터뷰에서 실제로 언급된 것 먼저)
JSON 하나로만 답하라:
{{"song": {{"title": "", "artist": "", "album": "", "year": 2020, "date": "", "genre": "", "label": "", "credits": "작사·작곡", "logline": "곡을 한 문장으로", "kind": "인디"}},
 "artist_info": "가수·밴드 소개 3~5문장",
 "reception": "평단·청자 반응",
 "themes": [{{"q": "생각할 거리 (질문 형태)", "kind": "철학|정서|현실", "evidence": "가사의 어느 장면·감정에서 (원문 인용 없이)", "spoiler": false}}],
 "articles": [{{"title": "", "site": "", "author": "", "url": "", "point": ""}}],
 "links_hint": ["엮을 만한 시·소설·산문"],
 "intent": "가수가 밝힌 곡의 이야기 (없으면 빈 글)"}}"""


def _seed_artist(p: dict) -> str:
    return (p.get("seed_artist") or (p.get("film") or {}).get("artist") or "").strip()


# ---------------------------------------------------------------- 조사 영상 고르기 (v32.9)
# 병철 2026-10-15 '하나의 게시물 혹은 릴스를 만들 때, 더욱 풍부한 유튜브 리뷰 내지는 해석 영상,
#   게시물의 구조 흐름을 만드는데 도움이 될 수 있도록 하는 영상을 찾도록 해.'
# 예전(v30~32.8): 검색어 3개 → 조회수 순 3편. 줄거리 몰아보기·리액션이 조회수로 올라오고, 흐름을 배울 영상은 따로 찾지 않았다.
# 이제: 역할 셋으로 나눠 찾음 —
#   해석  = 상징·장면·결말·주제를 파고드는 해석·평론 (2~3편)
#   비하인드 = 감독·배우·가수가 직접 밝힌 이야기(인터뷰·코멘터리·GV) (1편)
#   흐름  = 이야기를 잘 짜서 끌고 가는 영상 에세이·강의형 평론 — 어떻게 열고, 어떤 순서로 끌고 가, 어떻게 맺나를 게시물·릴스 흐름의 틀로 (1~2편)
# 점수 = 역할 말(해석·상징·의미·video essay…) + 길이(8~35분이 가장 좋음) + 조회수(로그, 작게) − 줄거리 몰아보기·리액션·쇼츠·요약.
# 채널은 겹치지 않게, 합계 길이는 VIDEO_BUDGET 분 안(하루 카드뉴스 영상 몫을 다 쓰지 않게).
VIDEO_PLAN = {"해석": 3, "비하인드": 1, "흐름": 2}
VIDEO_TOTAL = 5
VIDEO_BUDGET = 150      # 한 자료에 쓰는 유튜브 영상 분 (하루 카드뉴스 몫 240분 중)
_GOOD = {
    "해석": r"해석|분석|상징|의미|숨은|결말|평론|비평|리뷰|철학|메타포|은유|explained|analysis|meaning|symbolism|ending|review|breakdown",
    "비하인드": r"인터뷰|감독|코멘터리|GV|비하인드|제작기|메이킹|기자회견|토크|interview|director|commentary|behind|making of|Q&A|press",
    "흐름": r"영상\s*에세이|에세이|강의|읽기|깊이|이야기|왜|어떻게|video essay|essay|lecture|deep dive|how .* works|why",
}
_BAD = r"몰아보기|줄거리\s*요약|결말\s*포함|결말포함|요약본|\d+분\s*요약|리액션|reaction|쇼츠|shorts|#shorts|예고편|trailer|teaser|OST\s*모음|명장면\s*모음|full movie|풀영화"
ROLE_LOOK = {
    ("해석", False): "생각할 거리(철학적 질문·현실 비판), 핵심 장면이 무엇을 말하나, 상징·결말 해석, 엮을 만한 애니메이션·철학/인문학 책의 실마리를 눈여겨봄",
    ("비하인드", False): "감독·배우가 직접 밝힌 의도·제작 맥락·장면 뒤 이야기(누가 어디서 한 말인지)를 눈여겨봄",
    ("흐름", False): "이 영상이 이야기를 짜는 방식 — 어떻게 열고(첫 질문·장면), 어떤 순서로 끌고 가며(전환·근거), 어떻게 맺나 — "
                    "카드뉴스·릴스 흐름의 틀로 쓸 수 있게 구간별로 자세히, 그리고 생각할 거리",
    ("해석", True): "가사가 그리는 장면·감정, 곡의 이야기, 엮을 만한 시·소설·산문의 실마리를 눈여겨봄",
    ("비하인드", True): "가수가 직접 밝힌 곡·앨범의 이야기(누가 어디서 한 말인지)를 눈여겨봄",
    ("흐름", True): "이 영상이 곡 이야기를 짜는 방식 — 어떻게 열고, 어떤 순서로 끌고 가며, 어떻게 맺나 — 카드뉴스·릴스 흐름의 틀로 쓸 수 있게 구간별로 자세히",
}


def _video_queries(film: str, artist: str, music: bool, info: dict) -> dict:
    orig = (info.get("original_title") or info.get("english_title") or "").strip()
    director = (info.get("director") or "").split("(")[0].strip()
    if music:
        return {"해석": [f"{artist} {film} 해석", f"{artist} {film} 가사 의미", f"{artist} 앨범 리뷰"],
                "비하인드": [f"{artist} 인터뷰", f"{artist} {film} 비하인드"],
                "흐름": [f"{artist} 음악 이야기", f"{artist} 다큐", f"{artist} 음악 세계 분석"]}
    q = {"해석": [f"영화 {film} 해석", f"{film} 결말 해석", f"{film} 상징 의미", f"{film} 평론"],
         "비하인드": [f"{film} 감독 인터뷰", f"{film} GV", f"{film} 비하인드"],
         "흐름": [f"{film} 영상 에세이", f"{film} 철학", f"{film} 깊이 읽기"]}
    if orig and _norm(orig) != _norm(film):
        q["해석"].append(f"{orig} explained ending")
        q["비하인드"].append(f"{orig} director interview")
        q["흐름"] += [f"{orig} video essay", f"{orig} analysis"]
    if director:
        q["비하인드"].append(f"{director} 인터뷰 {film}")
    return q


def _score(h: dict, role: str) -> float:
    t = f"{h.get('title') or ''} {h.get('channel') or ''}"
    if re.search(_BAD, t, re.I):
        return -1.0
    m = float(h.get("minutes") or 0)
    s = 2.0 * len(set(x.lower() for x in re.findall(_GOOD[role], t, re.I)))
    s += 1.5 if 8 <= m <= 35 else (0.5 if m <= 60 else 0)
    if role == "흐름" and m >= 12:
        s += 1.0       # 흐름을 배우려면 너무 짧지 않게
    s += math.log10(max(10, h.get("views_n") or 10)) * 0.6
    return s


def _pick_videos(film: str, artist: str, music: bool, info: dict) -> tuple[list[dict], dict]:
    """역할마다 검색 → 그 작품 영상만 → 점수 순 → 채널·영상 겹치지 않게 VIDEO_PLAN 만큼, 합계 VIDEO_BUDGET 분 안."""
    key = _norm(artist if music else film)
    orig = _norm(info.get("original_title") or info.get("english_title") or "")
    pool: dict[str, list[dict]] = {}
    seen_q: dict[str, list[dict]] = {}
    for role, qs in _video_queries(film, artist, music, info).items():
        got, ids = [], set()
        for q in qs:
            if q not in seen_q:
                try:
                    seen_q[q] = yt_search(q, 15)
                except Exception:   # noqa: BLE001 — 유튜브가 잠시 막혀도 글 조사만으로 계속
                    seen_q[q] = []
                time.sleep(0.4)
            for h in seen_q[q]:
                if h["video_id"] in ids or not h.get("minutes") or not (VIDEO_MIN <= h["minutes"] <= VIDEO_MAX):
                    continue
                name = _norm(h["title"]) + _norm(h.get("channel"))
                if key and key not in name and not (orig and orig in name):
                    continue   # 다른 작품 영상
                sc = _score(h, role)
                if sc < 0:
                    continue
                ids.add(h["video_id"])
                got.append({**h, "role": role, "score": round(sc, 2)})
        pool[role] = sorted(got, key=lambda h: -h["score"])
    picked, vids, chans, total = [], set(), set(), 0.0

    def take(role: str, limit: int) -> None:
        nonlocal total
        n = 0
        for h in pool.get(role, []):
            if n >= limit or len(picked) >= VIDEO_TOTAL:
                return
            if h["video_id"] in vids or h["channel"] in chans or total + h["minutes"] > VIDEO_BUDGET:
                continue
            picked.append(h); vids.add(h["video_id"]); chans.add(h["channel"]); total += h["minutes"]; n += 1

    take("해석", 2); take("비하인드", 1); take("흐름", 1)          # 역할마다 먼저 하나씩(해석은 둘)
    take("흐름", VIDEO_PLAN["흐름"] - sum(h["role"] == "흐름" for h in picked))
    take("해석", VIDEO_PLAN["해석"] - sum(h["role"] == "해석" for h in picked))
    for role in ("해석", "흐름", "비하인드"):                       # 모자라면 아무 역할로 채움
        take(role, VIDEO_TOTAL)
    return picked, {r: len(v) for r, v in pool.items()}


def _step_research(p: dict) -> dict:
    film = p["film_title"]
    music = (p.get("seed_kind") or "영화") == "음악"
    artist = _seed_artist(p)
    year = f" ({p['film_year']})" if p.get("film_year") else ""
    f0 = p.get("film") or {}
    eng = f0.get("english_title") or f0.get("original_title") or ""
    _WEB_LOG.clear()
    if music:
        queries = [f"{artist} {film} 리뷰", f"{artist} 인터뷰", f"{artist} {film} 가사 의미", f"{artist} 앨범 리뷰 웹진"]
    else:
        queries = [f"영화 {film} 평론", f"{eng} film review" if eng else "", f"{film} 해석 철학 의미",
                   f"{eng} film essay philosophy" if eng else f"{film} 영화 비평"]
    try:
        found = read_articles(queries, k=6)
    except Exception:   # noqa: BLE001
        found = []
    if not music:
        try:   # 영화 위키백과 문서(줄거리·제작·평단) — 검색이 막혀도 근거 있는 글 한 편 (v30.9)
            wf = wiki_film_text(film, p.get("film_year"), f0.get("original_title") or eng or None)
        except Exception as e:   # noqa: BLE001
            wf = None
            _WEB_LOG.append(f"위키백과 영화 문서: {str(e)[:60]}")
        if wf and wf["url"] not in {a["url"] for a in found}:
            found.insert(0, wf)
    else:
        try:   # 가수 위키백과 문서
            wa = wiki_person_text(artist, ("가수", "밴드", "음악", "singer", "band", "musician", "rapper"))
        except Exception:   # noqa: BLE001
            wa = None
        if wa and wa["url"] not in {a["url"] for a in found}:
            found.insert(0, wa)
    found_txt = "\n\n".join(f"[{i + 1}] {a['title']} — {a['site']} ({a['url']})\n{a['text'][:2500]}" for i, a in enumerate(found)) or "(없음)"
    note = f"병철의 관심: {p['note']}" if p.get("note") else ""
    if music:
        data, use = ask(RESEARCH_PROMPT_MUSIC.format(rules=rules_text(short=True), film=film, artist=artist, year=year, found=found_txt, note=note),
                        max_tokens=10000)
    else:
        data, use = ask(RESEARCH_PROMPT.format(rules=rules_text(short=True), film=film, year=year, found=found_txt, note=note), max_tokens=10000)
    data = data if isinstance(data, dict) else {}
    f = (data.get("song") if music else data.get("film")) or {}
    prev = p.get("film") or {}
    film_info = {**prev, **{k: v for k, v in f.items() if v not in (None, "", 0)}}
    if music:
        film_info["artist"] = film_info.get("artist") or artist
        if data.get("artist_info"):
            film_info["artist_info"] = data["artist_info"]
        if data.get("reception"):
            film_info["reception"] = data["reception"]
    try:
        year_n = int(str(film_info.get("year") or p.get("film_year") or "")[:4])
    except ValueError:
        year_n = p.get("film_year")
    # 유튜브: 해석·리뷰·인터뷰 영상 + 흐름(구조) 참고 영상 → 유튜브 요약 대기열 (Gemini 가 영상을 직접 봄) — v32.9 _pick_videos
    from app.modules.youtube import store as Y
    picked, cands = _pick_videos(film, artist, music, film_info)
    videos = []
    what = f"{artist} 「{film}」" if music else f"「{film}」"
    for h in picked:
        role = h["role"]
        try:
            n = Y.add(h["url"], "레퍼런스", note=f"카드뉴스 자료 #{p['id']} {what} 조사 · {role} — {ROLE_LOOK[(role, music)]}", created_by=use["who"])
            videos.append({**{k: h.get(k) for k in ("video_id", "url", "title", "channel", "minutes", "views")}, "role": role, "note_id": n["id"]})
        except Exception as e:   # noqa: BLE001
            videos.append({**{k: h.get(k) for k in ("video_id", "url", "title", "channel", "minutes", "views")}, "role": role, "error": str(e)[:200]})
    try:
        from app.modules.youtube import worker
        worker.wake()
    except Exception:   # noqa: BLE001
        pass
    arts = data.get("articles") or []
    real = {re.sub(r"[?#].*$", "", a["url"]).rstrip("/") for a in found}
    if not use["grounded"]:   # 검색 근거 없이 쓴 답의 주소는 지어낸 것일 수 있음 → 실제로 읽은 글의 주소만 남기고 나머지는 '확인 안 됨'
        arts = [a if a.get("url") and re.sub(r"[?#].*$", "", a["url"]).rstrip("/") in real else {**a, "url": None, "unverified": True}
                for a in arts]
    have = {re.sub(r"[?#].*$", "", a.get("url") or "").rstrip("/") for a in arts}
    for a in found:   # 읽었는데 답에 빠진 글도 목록에
        if re.sub(r"[?#].*$", "", a["url"]).rstrip("/") not in have:
            arts.append({"title": a["title"], "site": a["site"], "author": a.get("author"), "url": a["url"], "point": a.get("snippet") or "", "read": True})
    research = {"videos": videos, "articles": arts, "themes": data.get("themes") or [], "links_hint": data.get("links_hint") or [],
                "intent": data.get("intent") or "", "sources": use["sources"][:20], "queries": use["queries"],
                "grounded": use["grounded"], "at": _now(), "yt_candidates": cands,
                "web_read": [{"title": a["title"], "url": a["url"], "site": a.get("site"), "via": a["via"],
                              "excerpt": a["text"][:3000 if a.get("via") == "위키백과" else 1200]} for a in found],
                "web_log": _WEB_LOG[-30:]}
    models = {**(p.get("models") or {}), "조사": use["model"]}
    kind = film_info.get("kind") if film_info.get("kind") in ("최신", "고전", "인디") else p.get("film_kind")
    _set(p["id"], film=film_info, film_year=year_n, film_kind=kind, research=research, models=models,
         step="영상 기다림" if any(v.get("note_id") for v in videos) else "엮기", step_at=_now())
    return {"videos": len(videos), "articles": len(research["articles"])}


def _wait_done(p: dict) -> tuple[bool, str]:
    vids = [v for v in ((p.get("research") or {}).get("videos") or []) if v.get("note_id")]
    states = [v.get("state") for v in vids]
    if all(s in ("완료", "실패", "없음") for s in states):
        return True, "모든 영상 요약이 끝남"
    since = datetime.strptime(p.get("step_at") or _now(), "%Y-%m-%d %H:%M:%S")
    if datetime.now() - since > timedelta(minutes=WAIT_MIN):
        return True, f"{WAIT_MIN}분 기다림 — 끝난 {states.count('완료')}편으로 진행"
    return False, f"유튜브 요약 {states.count('완료')}/{len(vids)} 끝남"


def _txt(x: Any, n: int) -> str:
    """글이든 dict·list 든 글자로 (렌즈 층 body 는 dict, 요약은 글 또는 dict)."""
    if x is None:
        return ""
    if not isinstance(x, str):
        x = json.dumps(x, ensure_ascii=False)
    return x[:n]


def _video_material(p: dict, max_chars: int = 9000) -> str:
    from app.modules.youtube import store as Y
    out = []
    for v in ((p.get("research") or {}).get("videos") or []):
        if not v.get("note_id"):
            continue
        try:
            n = Y.get(v["note_id"], full=True)
        except Exception:   # noqa: BLE001
            continue
        if n.get("state") != "완료":
            continue
        d = n.get("data") or {}
        lens = next((l for l in (n.get("lenses") or []) if l.get("area") == "레퍼런스"), None)
        lens_body = ""
        if lens and lens.get("layers"):
            lens_body = _txt(lens["layers"][-1].get("body"), 1800)
        claims = "; ".join(_txt(c.get("text") or c.get("claim") if isinstance(c, dict) else c, 120) for c in (d.get("claims") or [])[:6])
        role = v.get("role") or "해석"
        flow = ""
        if role == "흐름":   # v32.9 흐름 영상: 구간 순서(여는 법·전환·맺는 법)를 그대로 — 게시물·릴스 순서를 짤 때 볼 틀
            secs = [x for x in (d.get("sections") or []) if isinstance(x, dict)]
            flow = "\n흐름(구간 순서): " + " → ".join(f"[{x.get('t') or ''}] {x.get('heading') or ''}" for x in secs[:14])
        out.append(f"### 영상 ({role}) 「{n.get('title_ko') or v.get('title')}」 ({v.get('channel')}, {v.get('url')})\n"
                   f"요약: {_txt(n.get('summary'), 1500)}\n주장: {claims}{flow}\n레퍼런스 렌즈: {lens_body}")
    return "\n\n".join(out)[:max_chars]


LINK_FIELDS = """{{{{"kind": "{kinds}", "title": "한국어 제목", "title_en": "원제 또는 영어 제목", "creator": "감독·작가·시인 (한국어 이름 (원어 이름))",
   "year": "", "where_to_read": "어디서 볼 수 있나 (시집·출판사·번역본·방영처)",
   "about": "이 작품을 자세히 — 줄거리 또는 핵심 개념·주장, 6~10문장",
   "meet": "시작점과 맞닿는 지점 — 시작점의 어느 장면·대목과 이 작품의 어느 장면·대목이 짝을 이루나, 구체적으로 3~5문장",
   "differ": "서로 다르게 보는 점 2~3문장",
   "quote": "실제 문장 인용 ({qmax}자 이하, 한국어) — 애니는 대사, 확실하지 않으면 빈 글",
   "original": "그 인용의 원문 그대로 (원어 또는 널리 쓰이는 영어 번역본 문장 — 서버가 이 원문으로 확인함)",
   "quote_lang": "ko", "translator": "번역본·번역자", "where": "장·절·쪽·화",
   "summary": "인용이 없을 때 요지", "confidence": "상|중|하", "question": 1,
   "for_card": "카드 한 장에 얹을 만한 핵심 한 줄 (병철이 고칠 메모)"}}}}"""

LINK_PROMPT = """너는 병철이 인스타그램 카드뉴스 글을 직접 쓰도록 자료를 정리한다. 초고를 쓰지 말고, 병철이 읽고 생각을 엮을 수 있게 자세하고 정확하게.
구글 검색으로 확인한 사실만. 모르면 모른다고 쓴다.
{rules}

## 시작점 — 영화
{film}

## 조사 — 웹 글 (실제로 읽은 글 · Gemini 검색 근거)
{articles}

## 조사 — 유튜브 해석·리뷰 영상 (Gemini 가 영상을 보고 정리한 것)
{videos}

## 생각할 거리 후보 · 엮을 실마리 (조사 단계)
{themes}
{note}
할 일:
1) dossier — 영화의 자세한 설명.
2) questions — 생각할 거리 2~4개 (철학적 질문 또는 현실 비판, 근거 장면, 스포일러 여부).
3) links — 비슷한 주제의 애니메이션 1~3편(kind '애니'), 철학 또는 인문학 책 1~3권(kind '책(철학)' 또는 '책(인문학)'), 필요하면 문학 1편.
   실제로 있는 작품만. 작품마다 자세한 설명과 맞닿는 지점을 구체적으로.
4) music — 카드뉴스 배경음악 후보 4곡: 생각할 거리와 맞는 곡, 국내 위주(인디 포함). 실제로 있는 곡만, 정확한 제목·가수(한국어 표기).
5) photo_keywords — 배경으로 쓸 '실제 사진'을 찾을 영어 검색어 4~6개 (사람 얼굴 없는 풍경·사물·질감, 이 영화의 분위기).
JSON 하나로만 답하라:
{{"title": "자료 제목 한 줄",
 "dossier": {{"overview": "무엇에 대한 영화인가 한 문단", "plot": "결말 전까지의 줄거리 6~10문장", "plot_spoiler": "결말·반전 4~6문장 (스포일러)",
   "scenes": [{{"scene": "장면 이름", "when": "어느 대목", "what": "무엇이 보이나", "meaning": "무엇을 말하나"}}],
   "context": "감독·원작·제작 맥락 4~6문장", "reception": "평단·관객 반응 3~5문장", "intent": "감독이 밝힌 의도 (출처)"}},
 "questions": [{{"q": "", "kind": "철학|현실 비판", "evidence": "", "spoiler": false}}],
 "links": [""" + LINK_FIELDS.format(kinds="애니|책(철학)|책(인문학)|소설|시|산문|영화", qmax=QUOTE_MAX) + """],
 "music": [{{"title": "", "artist": "", "album": "", "year": "", "why": "", "mood": ""}}],
 "photo_keywords": [""]}}"""

LINK_PROMPT_MUSIC = """너는 병철이 인스타그램 카드뉴스 글을 직접 쓰도록 자료를 정리한다. 초고를 쓰지 말고, 병철이 읽고 생각을 엮을 수 있게 자세하고 정확하게.
구글 검색으로 확인한 사실만. 모르면 모른다고 쓴다. 노래 가사 원문은 옮기지 않는다(풀어서 설명).
{rules}

## 시작점 — 음악
{film}

## 조사 — 웹 글 (실제로 읽은 글 · Gemini 검색 근거)
{articles}

## 조사 — 유튜브 해석·인터뷰 영상 (Gemini 가 영상을 보고 정리한 것)
{videos}

## 생각할 거리 후보 · 엮을 실마리 (조사 단계)
{themes}
{note}
할 일:
1) dossier — 곡의 자세한 설명. lyrics_reading 은 1절·후렴·2절·브리지 순서로 화자가 누구에게 무엇을 말하나, 어떤 장면·이미지가 나오나,
   감정이 어떻게 흘러가나 (가사 원문 인용 없이 풀어서, 8~14문장).
2) questions — 생각할 거리 2~4개.
3) links — 이 곡과 비슷한 정서·주제의 시·소설·산문 2~4편 (kind '시'·'소설'·'산문'). 실제로 있는 작품만.
   시는 시집·출판사까지. 저작권이 끝난 시(작가 사망 70년 지난 것 — 예: 윤동주·김소월·이상·한용운·정지용, 외국 고전 시)는 핵심 몇 행을 quote 에,
   그 밖의 작품은 짧게(한두 행)만 또는 요지로.
4) music — 배경음악: 첫 곡은 시작점 곡 그대로, 그다음 비슷한 결의 국내 인디 곡 2곡.
5) photo_keywords — 배경으로 쓸 '실제 사진'을 찾을 영어 검색어 4~6개 (사람 얼굴 없는 풍경·사물·질감, 이 곡의 분위기).
JSON 하나로만 답하라:
{{"title": "자료 제목 한 줄",
 "dossier": {{"overview": "곡을 한 문단으로", "artist": "가수·밴드 소개 4~6문장", "album": "앨범과 발표 맥락 3~5문장",
   "lyrics_reading": "가사 풀이 (원문 인용 없이)", "sound": "소리·편곡·목소리가 가사와 맞물리는 방식 3~5문장",
   "intent": "가수가 인터뷰에서 밝힌 이야기 (출처)", "reception": "평단·청자 반응 2~4문장"}},
 "questions": [{{"q": "", "kind": "철학|정서|현실", "evidence": "", "spoiler": false}}],
 "links": [""" + LINK_FIELDS.format(kinds="시|소설|산문|책(인문학)", qmax=QUOTE_MAX) + """],
 "music": [{{"title": "", "artist": "", "album": "", "year": "", "why": "", "mood": ""}}],
 "photo_keywords": [""]}}"""


def _step_link(p: dict) -> dict:
    """엮기: 시작점의 자세한 설명 + 엮을 작품 + 음악 후보 → 인용 원문 확인."""
    r = p.get("research") or {}
    f = p.get("film") or {}
    music = (p.get("seed_kind") or "영화") == "음악"
    if music:
        seed = (f"{_seed_artist(p)} 「{p['film_title']}」 (앨범 {f.get('album') or '?'}, {p.get('film_year') or ''}, {f.get('genre') or ''})\n"
                f"한 줄: {f.get('logline') or ''}\n가수: {f.get('artist_info') or ''}\n반응: {f.get('reception') or ''}\n가수가 밝힌 이야기: {r.get('intent') or ''}")
    else:
        seed = (f"「{p['film_title']}」 ({f.get('original_title') or ''}, {f.get('director') or ''}, {f.get('country') or ''}, {p.get('film_year') or ''})\n"
                f"한 줄: {f.get('logline') or ''}\n평단: {f.get('reception') or ''}\n감독의 의도: {r.get('intent') or ''}")
    arts = "\n".join(f"- {a.get('title')} — {a.get('site') or ''} {a.get('author') or ''} ({a.get('url') or ''}): {a.get('point') or ''}"
                     for a in (r.get("articles") or [])[:10]) or "(없음)"
    ex = "\n\n".join(f"[{w.get('site') or ''}] {w.get('title')} ({w.get('url')})\n{w.get('excerpt')}" for w in (r.get("web_read") or []) if w.get("excerpt"))
    if ex:
        arts += "\n\n### 실제로 읽은 글의 본문 일부\n" + ex[:8000]
    themes = "\n".join(f"- {t.get('q')} [{t.get('kind') or ''}] 근거: {t.get('evidence') or ''}" for t in (r.get("themes") or [])[:6]) or "(없음)"
    hints = (r.get("links_hint") or []) + (f.get("links_hint") or f.get("books_hint") or [])
    if hints:
        themes += "\n엮을 실마리: " + ", ".join(dict.fromkeys(str(h) for h in hints))
    tpl = LINK_PROMPT_MUSIC if music else LINK_PROMPT
    data, use = ask(tpl.format(rules=rules_text(), film=seed, articles=arts, videos=_video_material(p) or "(영상 요약 없음)",
                               themes=themes, note=f"\n병철의 관심: {p['note']}" if p.get("note") else ""), max_tokens=24000)
    if not isinstance(data, dict):
        raise FilmError("엮기 답이 JSON 이 아닙니다")
    links = []
    for b in data.get("links") or []:
        if not (b.get("title") or "").strip():
            continue
        b["kind"] = b.get("kind") if b.get("kind") in LINK_KINDS else ("애니" if "애니" in str(b.get("kind")) else "책(인문학)")
        b["author"] = b.get("creator") or b.get("author") or ""
        if not use["grounded"] and b.get("quote"):
            b["confidence"] = "하" if b.get("confidence") != "상" else "중"   # 검색으로 확인 못 한 인용
        q = (b.get("quote") or "").strip()
        if len(q) > QUOTE_MAX:     # 규칙: 인용 300자 이하
            b["quote"] = q[:QUOTE_MAX - 1].rstrip() + "…"
            b["trimmed"] = True
        links.append(b)
    questions = data.get("questions") or []
    _WEB_LOG.clear()
    checkable = [b for b in links if b["kind"] != "애니"]   # 애니 대사는 원문 확인 길이 없음 → 확신 표시만
    verify_books(checkable, questions, p["film_title"], [])
    for b in links:
        if b["kind"] == "애니" and b.get("quote") and (b.get("confidence") or "") != "상":
            b["summary"] = (b.get("summary") or "").strip() or b["quote"]
            b["unverified_quote"], b["quote"], b["check"] = b["quote"], "", "요지"
    music_list = [m for m in data.get("music") or [] if (m.get("title") or "").strip()]
    if music and not any(_norm(m.get("title")) == _norm(p["film_title"]) for m in music_list):
        music_list.insert(0, {"title": p["film_title"], "artist": _seed_artist(p), "album": f.get("album"), "year": p.get("film_year"),
                              "why": "시작점 곡", "mood": ""})
    models = {**(p.get("models") or {}), "엮기": use["model"]}
    srcs = (r.get("sources") or []) + [s for s in use["sources"] if s["url"] not in {x["url"] for x in r.get("sources") or []}]
    _set(p["id"], title=(data.get("title") or "").strip() or f"{p['film_title']}에서 시작하는 카드뉴스", questions=questions,
         dossier=data.get("dossier") or {}, links=links, music=music_list,
         research={**r, "sources": srcs[:30], "link_queries": use["queries"], "quote_log": _WEB_LOG[-20:],
                   "photo_keywords": [str(k) for k in (data.get("photo_keywords") or [])][:6]},
         models=models, step="음악·이미지", step_at=_now())
    return {"links": len(links), "music": len(music_list)}


MUSIC_PROMPT = """「{film}」에서 시작하는 인스타그램 카드뉴스의 배경음악을 고른다. 국내 음악 위주(인디 포함).
생각할 거리: {questions}
이미 확인해 보니 음원·유튜브에서 찾을 수 없었던 곡(다시 내지 말 것): {failed}
실제로 발표된 곡만 6곡 — 정확한 곡 제목(음원 사이트 표기 그대로)과 가수(한국어 표기, 영어 활동명이면 괄호 안에), 앨범, 발표 연도,
왜 이 자료의 생각할 거리와 맞는지 한두 문장(가사를 옮기지 말고 곡의 주제·분위기·제목으로). 널리 알려진 곡과 덜 알려진 인디 곡을 섞는다.
JSON 하나로만: {{"music": [{{"title": "", "artist": "", "album": "", "year": "", "why": "", "mood": ""}}]}}"""


def repair_music(p: dict, failed: list[dict], rounds: int = 2) -> list[dict]:
    """확인되는 곡이 하나도 없으면 Gemini 에게 다른 후보를 받아 다시 확인 (규칙 8 — 배경음악을 비워 두지 않음)."""
    tried = [f"{m.get('artist')} 「{m.get('title')}」" for m in failed]
    qs = " / ".join(q.get("q") or "" for q in (p.get("questions") or [])[:3])
    for _ in range(rounds):
        try:
            data, _use = ask(MUSIC_PROMPT.format(film=p["film_title"], questions=qs, failed=", ".join(tried) or "(없음)"), max_tokens=4000)
        except FilmError as e:
            _WEB_LOG.append(f"음악 다시 고르기 실패: {str(e)[:80]}")
            return []
        cands = [m for m in ((data or {}).get("music") or []) if isinstance(data, dict) and (m.get("title") or "").strip()]
        checked = [check_song(m) for m in cands[:6]]
        ok = [m for m in checked if m["verified"] and m["korean"]]
        if ok:
            return ok
        tried += [f"{m.get('artist')} 「{m.get('title')}」" for m in checked]
    return []


def _order_music(checked: list[dict], seed: Optional[str] = None) -> list[dict]:
    """확인된 곡을 앞으로 (음악 시작점이면 그 곡이 맨 앞 — 배경음악)."""
    ok = [m for m in checked if m.get("verified") and (m.get("korean") or seed)]
    if seed:
        ok.sort(key=lambda m: _norm(m.get("title")) != _norm(seed))
    music = ok + [m for m in checked if m not in ok]
    for i, m in enumerate(music):
        m["pick"] = (i == 0 and m in ok)
    return music


def _yt_frames(video_id: str, kind: str, title: str, page_url: str, credit: str, source: str, n: int = 3) -> list[dict]:
    """유튜브가 영상 중간에서 뽑아 둔 장면 그림 1·2·3 (채널이 글씨를 얹은 대표 그림 대신)."""
    out = []
    for k in range(1, n + 1):
        for size in (f"maxres{k}", f"sd{k}", f"hq{k}"):
            url = f"https://i.ytimg.com/vi/{video_id}/{size}.jpg"
            fn = _save(url)
            if fn:
                out.append({"kind": kind, "title": f"{title} — 장면 {k}", "url": url, "page_url": page_url, "source": source, "credit": credit, "file": fn})
                break
    return out


def _photos(p: dict, notes: list) -> list[dict]:
    """분위기 배경 = 사진가가 찍은 실제 사진 (이미지 모음 — Openverse '사진' 분류·Pexels·Unsplash, AI 생성 그림은 거름, Gemini 가 맞는지 봄)."""
    from app.modules.reference import images
    kws = ((p.get("research") or {}).get("photo_keywords") or [])[:6]
    topic = f"카드뉴스 #{p['id']} {p['film_title']}"
    detail = " / ".join([*(q.get("q") or "" for q in (p.get("questions") or [])[:3]), "keywords: " + ", ".join(kws)])
    try:
        images.collect(topic, "배경", "4:5", detail=detail, per_query=6, judge_top=12, queries=kws or None)
    except Exception as e:   # noqa: BLE001 — 사진을 못 모아도 다른 그림은 남김
        notes.append(f"분위기 사진: {str(e)[:160]}")
        return []
    rows = images._q("SELECT id, image_url, page_url, thumb_file, attribution, source, fit, fit_reason, title FROM ref_images "
                     "WHERE topic = ? AND state != '버림' AND thumb_file IS NOT NULL AND COALESCE(ai_like, 0) = 0 "
                     "ORDER BY COALESCE(fit, 0) DESC LIMIT 8", (topic,))
    return [{"kind": "사진", "title": (r.get("title") or "")[:80], "url": r["image_url"], "page_url": r["page_url"], "source": r["source"],
             "credit": r.get("attribution") or r["source"], "file": r["thumb_file"], "ref_image_id": r["id"], "fit": r.get("fit"),
             "fit_reason": r.get("fit_reason")} for r in rows if (r.get("fit") is None or r["fit"] >= 5)]


def _step_media(p: dict) -> dict:
    """음악 확인(+가사 페이지) · 시작점 그림 · 엮은 작품 그림 · 인물 사진 · 실제 사진 배경."""
    _WEB_LOG.clear()
    notes: list[str] = []
    music_seed = (p.get("seed_kind") or "영화") == "음악"
    seed_title = p["film_title"] if music_seed else None
    checked = [check_song(m) for m in (p.get("music") or [])[:6]]
    if not any(m["verified"] and (m["korean"] or music_seed) for m in checked):
        checked = repair_music(p, checked) + checked
    music = _order_music(checked, seed_title)
    ok = [m for m in music if m.get("verified")]
    dropped = []
    if ok:   # 확인된 곡이 있으면 못 찾은 후보는 목록에서 빼고 조사 기록에만
        dropped = [{k: m.get(k) for k in ("title", "artist", "why")} for m in music if m not in ok]
        music = ok
    for m in music[:3]:   # 공식 가사 페이지 (가사는 옮기지 않음)
        try:
            m["lyrics"] = lyrics_links(m.get("title") or "", m.get("artist") or "")
        except Exception:   # noqa: BLE001
            m["lyrics"] = []
    found: list[dict] = []
    f = p.get("film") or {}
    if music_seed:
        seed = next((m for m in music if _norm(m.get("title")) == _norm(p["film_title"])), music[0] if music else None)
        if seed and seed.get("art_url"):
            big = re.sub(r"/\d+x\d+bb\.", "/1200x1200bb.", seed["art_url"])
            found.append({"kind": "앨범", "title": f"{seed.get('artist')} — {seed.get('album') or seed.get('title')}", "url": big,
                          "page_url": seed.get("itunes_url"), "source": "Apple Music(iTunes 한국)",
                          "credit": f"{seed.get('artist')} 「{seed.get('album') or seed.get('title')}」 앨범 표지", "file": _save(big)})
        if seed and seed.get("video_id"):
            found += _yt_frames(seed["video_id"], "음악 영상", f"{seed.get('artist')} 「{seed.get('title')}」", seed.get("youtube_url"),
                                f"{seed.get('yt_channel') or ''} — {seed.get('artist')} 「{seed.get('title')}」 영상 장면", "유튜브 곡 영상")
        ph = person_photo(_seed_artist(p))
        if ph:
            found.append({"kind": "인물", "title": ph["title"], "url": ph["url"], "page_url": ph["page_url"], "source": ph["source"],
                          "credit": f"{ph['title']} — {ph['source']}", "file": _save(ph["url"])})
    else:
        w = wiki_film(p["film_title"], p.get("film_year"), f.get("original_title"))
        if w:
            found.append({"kind": "포스터", "title": w["title"], "url": w["url"], "page_url": w["page_url"], "source": w["source"],
                          "credit": f"영화 「{p['film_title']}」 포스터 — 배급사 저작물", "file": _save(w["url"])})
        try:   # 영화 장면 = 공식 예고편에서 유튜브가 뽑아 둔 장면 그림
            nt = _norm(p["film_title"])
            fy = p.get("film_year")

            def same_film(t: str) -> bool:
                if re.search(r"뮤지컬|musical|연극|공연|오페라|낭독|리뷰|해석|결말|reaction|반응", t, re.I):
                    return False
                ys = [int(y) for y in re.findall(r"(?<!\d)((?:19|20)\d\d)(?!\d)", t)]
                return not (fy and ys and not any(abs(int(fy) - y) <= 1 for y in ys))
            tr = [h for h in yt_search(f"{p['film_title']} {f.get('original_title') or ''} 예고편".strip(), 8)
                  if h.get("minutes") and h["minutes"] <= 5 and nt in _norm(h["title"])
                  and re.search(r"예고|티저|trailer|teaser", h["title"], re.I) and same_film(h["title"])]
        except Exception:   # noqa: BLE001
            tr = []
        for h in tr[:2]:
            found += _yt_frames(h["video_id"], "영화", h["title"], h["url"], f"{h['channel']} — 영화 「{p['film_title']}」 예고편 장면", "유튜브 예고편 장면")
        pick = next((m for m in music if m.get("pick")), None)
        if pick and pick.get("art_url"):
            found.append({"kind": "앨범", "title": f"{pick.get('artist')} — {pick.get('album') or pick.get('title')}", "url": pick["art_url"],
                          "page_url": pick.get("itunes_url"), "source": "Apple Music(iTunes 한국)",
                          "credit": f"{pick.get('artist')} 「{pick.get('album') or pick.get('title')}」 앨범 표지", "file": _save(pick["art_url"])})
        elif pick and pick.get("video_id"):
            found += _yt_frames(pick["video_id"], "앨범", f"{pick.get('artist')} 「{pick.get('title')}」", pick.get("youtube_url"),
                                f"{pick.get('yt_channel') or ''} — {pick.get('artist')} 「{pick.get('title')}」", "유튜브 곡 영상", n=1)
    links = p.get("links") or []
    for b in links[:5]:   # 엮은 작품의 그림 + 작가 사진
        try:
            if b.get("kind") in ("애니", "영화"):
                w = work_poster(b["kind"], b.get("title") or "", b.get("title_en") or "", b.get("year"))
                if w:
                    found.append({"kind": b["kind"], "title": w["title"], "url": w["url"], "page_url": w["page_url"], "source": w["source"],
                                  "credit": f"{b['kind']} 「{b.get('title')}」 포스터 — 제작사 저작물", "file": _save(w["url"]), "link": b.get("title")})
            else:
                c = book_cover(b.get("title") or "", b.get("author") or b.get("creator") or "", b.get("title_en") or "")
                if c:
                    found.append({"kind": "책", "title": c["title"], "url": c["url"], "page_url": c.get("page_url"), "source": c["source"],
                                  "credit": f"{c.get('credit') or b.get('author') or ''} 「{c['title']}」 표지", "file": _save(c["url"]), "link": b.get("title")})
            ph = person_photo(b.get("creator") or b.get("author") or "")
            if ph:
                found.append({"kind": "인물", "title": ph["title"], "url": ph["url"], "page_url": ph["page_url"], "source": ph["source"],
                              "credit": f"{ph['title']} — {ph['source']}", "file": _save(ph["url"]), "link": b.get("title")})
        except Exception as e:   # noqa: BLE001
            notes.append(f"「{b.get('title')}」 그림: {str(e)[:80]}")
    found = [x for x in found if x.get("file")]
    for x in found:
        x["license"] = "저작물 — 개인 참고용 사본, 게시 전 사용 범위 확인"
    found += _photos(p, notes)
    found += [i for i in (p.get("images") or []) if i.get("mine")]   # 병철이 올린 그림은 그대로 둠
    p2 = {**p, "music": music, "images": found}
    warns = check_rules(p2)
    r0 = p.get("research") or {}
    _set(p["id"], music=music, images=found, warnings=warns, step="줄글", step_at=_now(),
         research={**r0, "music_dropped": (r0.get("music_dropped") or []) + dropped, "media_log": (_WEB_LOG + notes)[-24:]})
    return {"music_ok": len(ok), "images": len(found), "warnings": len(warns)}


# ---------------------------------------------------------------- v32.1 줄글: 모은 자료를 한 편의 참고 글로 (병철 2026-10-15)
# '내가 참고할 수 있게 긴 줄글로 알려줘, 다 종합해서. 줄거리 핵심장면 맥락 노래 애니 철학 등등 하나의 게시물에 들어갈 때
#  참고할 모든 내용을 줄글로 쭉 적어줘 … 항상 기본값은 줄글이라고 생각해'

def _plain_prose(t: str) -> str:
    """마크다운 머리·글머리표·굵게를 걷어 줄글로 (문단은 빈 줄 하나)."""
    t = (t or "").replace("\r\n", "\n")
    t = re.sub(r"(?m)^\s{0,3}#{1,6}\s*", "", t)
    t = re.sub(r"(?m)^\s*(?:[-*•·]|\d+[.)])\s+", "", t)
    t = re.sub(r"\*\*(.+?)\*\*", r"\1", t)
    t = re.sub(r"(?<!\*)\*(?!\s)(.+?)(?<!\s)\*(?!\*)", r"\1", t)
    t = re.sub(r"\n{3,}", "\n\n", t)
    return t.strip()


def _material_text(p: dict, max_chars: int = 30000) -> str:
    """한 자료의 모든 것을 AI 가 읽을 글로 (참고 글·대화 답에 씀)."""
    music_seed = (p.get("seed_kind") or "영화") == "음악"
    f = p.get("film") or {}
    d = p.get("dossier") or {}
    r = p.get("research") or {}
    out = []
    if music_seed:
        out.append(f"## 시작점 — 음악: {_seed_artist(p)} 「{p['film_title']}」 ({p.get('film_year') or ''}) "
                   f"앨범 {f.get('album') or '?'} · {f.get('genre') or ''} · {f.get('label') or ''} · {f.get('credits') or ''}")
    else:
        out.append(f"## 시작점 — 영화: 「{p['film_title']}」 ({f.get('original_title') or ''}, {p.get('film_year') or ''}) "
                   f"감독 {f.get('director') or '?'} · {f.get('country') or ''} · {f.get('runtime_min') or '?'}분")
    for k, lab in (("overview", "개요"), ("plot", "줄거리(결말 전)"), ("plot_spoiler", "결말(스포일러)"), ("artist", "가수·밴드"),
                   ("album", "앨범·맥락"), ("lyrics_reading", "가사 풀이"), ("sound", "소리"), ("context", "제작 맥락"),
                   ("reception", "반응"), ("intent", "만든 이가 밝힌 의도")):
        if d.get(k):
            out.append(f"### {lab}\n{d[k]}")
    for s in d.get("scenes") or []:
        out.append(f"### 핵심 장면 「{s.get('scene')}」 ({s.get('when') or ''})\n{s.get('what') or ''} — {s.get('meaning') or ''}")
    if not d:
        out.append(f"한 줄: {f.get('logline') or ''}\n반응: {f.get('reception') or ''}\n의도: {r.get('intent') or ''}")
    qs = p.get("questions") or []
    if qs:
        out.append("### 생각할 거리\n" + "\n".join(f"- {q.get('q')} (근거: {q.get('evidence') or ''}){' [스포일러]' if q.get('spoiler') else ''}" for q in qs))
    for b in (p.get("links") or p.get("books") or []):
        ok = b.get("check") == "확인됨"
        qline = (f"인용(원문 확인됨, {b.get('verified_how') or ''}): \"{b.get('quote')}\" — {b.get('translator') or ''}, {b.get('where') or ''}" if ok and b.get("quote")
                 else f"요지(원문 확인 못 함 — 따옴표로 인용하지 말 것): {b.get('summary') or b.get('unverified_quote') or b.get('quote') or ''}")
        out.append(f"### 엮은 작품 [{b.get('kind')}] 「{b.get('title')}」 {b.get('creator') or b.get('author') or ''} ({b.get('year') or ''}) "
                   f"— 볼 곳: {b.get('where_to_read') or ''}\n설명: {b.get('about') or ''}\n맞닿는 곳: {b.get('meet') or b.get('link') or ''}\n"
                   f"다른 곳: {b.get('differ') or ''}\n{qline}")
    vm = _video_material(p, 8000)
    if vm:   # v32.9 해석·비하인드·흐름 영상 (Gemini 가 영상을 보고 정리한 것)
        out.append("### 유튜브 영상 (해석 · 비하인드 · 흐름)\n" + vm)
    mus = p.get("music") or []
    if mus:
        out.append("### 음악 (첫 곡 = 배경음악, 가사는 옮기지 말 것)\n" + "\n".join(
            f"- {m.get('artist')} 「{m.get('title')}」 ({m.get('album') or ''}, {m.get('year') or ''}){' [배경음악]' if m.get('pick') else ''}: "
            f"{m.get('why') or ''} 분위기 {m.get('mood') or ''} · 듣기 {m.get('youtube_url') or ''} · 가사 {', '.join(l.get('url') for l in (m.get('lyrics') or []))}"
            for m in mus))
    imgs = [i for i in (p.get("images") or []) if i.get("file")]
    if imgs:
        out.append("### 모은 그림\n" + "\n".join(f"- [{i.get('kind')}] {i.get('title')} — {i.get('credit') or ''}" for i in imgs[:24]))
    vids = [v for v in r.get("videos") or [] if v.get("one_line")]
    if vids or r.get("articles"):
        out.append("### 조사한 영상·글\n" + "\n".join([f"- 영상 「{v.get('title_ko') or v.get('title')}」({v.get('channel')}): {v.get('one_line')}" for v in vids]
                                                    + [f"- 글 「{a.get('title')}」({a.get('site') or ''}): {a.get('point') or ''}" for a in (r.get("articles") or [])[:8]]))
    if p.get("note"):
        out.append(f"### 병철의 관심\n{p['note']}")
    return "\n\n".join(out)[:max_chars]


BRIEF_PROMPT = """너는 병철이 인스타그램 카드뉴스 글을 직접 쓸 때 옆에 두고 읽을 '참고 글'을 쓴다. 카드 초고가 아니다.
{rules}

## 지금까지 모은 자료
{material}

할 일: 위 자료를 모두 종합해 한 편의 긴 줄글(한국어, 4,000~7,000자)로 이어 쓴다.
- 형식: 소제목·글머리표·표·굵게 없이 문단만. 문단 사이는 빈 줄 하나. 문단은 대여섯 문장 이상.
- 순서: {order}
- 각 대목에서 시작점의 어느 장면(또는 가사의 어느 대목)이 엮은 작품의 어느 대목과 맞닿는지 구체적으로 잇고, 서로 다르게 보는 점도 쓴다.
- 결말·반전은 그 문단 첫머리에 '여기부터 결말을 말한다'고 밝힌다.
- 인용: '원문 확인됨' 표시가 있는 인용만 따옴표로 그대로 쓰고 작품·번역·대목을 밝힌다. 확인 못 한 것은 따옴표 없이 요지로만.
- 노래 가사는 옮기지 않는다(풀어서 말한다). 자료에 없는 사실·숫자·장면을 지어내지 않는다 — 자료끼리 어긋나면 확실한 쪽만 쓰거나 '자료마다 다르다'고 쓴다.
- 마지막 문단: 이 자료로 카드뉴스를 쓸 때 붙잡을 만한 물음 두세 개와, 어울리는 배경 그림(모은 그림 중에서)·배경음악을 줄글로.
글만 답하라."""

ORDER_FILM = ("영화가 무엇에 대한 이야기인지 → 줄거리(결말 전) → 핵심 장면들과 그 뜻 → 만든 맥락·원작·반응·감독의 의도 → 생각할 거리 → "
              "엮은 애니메이션 하나하나(무슨 작품이고 어디서 영화와 만나나) → 엮은 철학·인문학 책·문학 하나하나(핵심 개념과 영화의 장면) → 결말과 그 뒤에 남는 물음 → "
              "흐름 참고(자료의 '흐름' 영상들이 어떻게 열고·어떤 순서로 끌고 가·어떻게 맺는지 — 병철이 게시물·릴스 순서를 짤 때 볼 틀로, 초고가 아니라 그 영상들의 짜임새 설명) → 배경음악")
ORDER_MUSIC = ("곡과 가수 소개 → 앨범과 발표 맥락 → 가사 풀이(절 순서대로 화자·장면·감정의 흐름) → 소리와 편곡 → 가수가 밝힌 이야기·반응 → 생각할 거리 → "
               "엮은 시·소설·산문 하나하나(무슨 작품이고 가사의 어느 대목과 만나나) → "
               "흐름 참고(자료의 '흐름' 영상들이 곡 이야기를 어떻게 열고·끌고·맺는지 — 게시물·릴스 순서를 짤 때 볼 틀, 초고 아님) → 함께 들을 곡")


def _step_brief(p: dict) -> dict:
    """줄글: 모은 자료를 한 편의 참고 글로 (검색 없이 — 자료 밖 사실을 지어내지 않게)."""
    music_seed = (p.get("seed_kind") or "영화") == "음악"
    prompt = BRIEF_PROMPT.format(rules=rules_text(), material=_material_text(p), order=ORDER_MUSIC if music_seed else ORDER_FILM)
    text, use = ask(prompt, search=False, max_tokens=16000, json_mode=False)
    text = _plain_prose(text)
    if len(text) < 1500:
        raise FilmError(f"참고 글이 너무 짧게 왔습니다 ({len(text)}자) — 다음 차례에 다시")
    p2 = {**p, "brief": text, "state": "완성"}
    _set(p["id"], brief=text, brief_at=_now(), step="끝", state="완성", step_at=_now(), warnings=check_rules(p2),
         models={**(p.get("models") or {}), "줄글": use.get("model")})
    return {"chars": len(text), "model": use.get("model")}


# ---------------------------------------------------------------- v32.3 내 이미지 올리기 (병철 2026-10-15 '내가 따로 저장한 이미지들을 업로드')

MY_MAX = 25 * 1024 * 1024


def add_my_images(fid: int, files: list[dict]) -> dict:
    """화면에서 올린 그림들(base64) → 원본은 data/cards/_src, 미리보기는 이미지 모음 폴더 → 자료의 그림 목록 끝에 '내 이미지'로."""
    import base64
    import hashlib
    import io
    from PIL import Image, ImageOps
    from app.modules.reference import cardnews, images
    p = get(fid)
    if not files:
        raise FilmError("올릴 그림이 없습니다")
    if len(files) > 30:
        raise FilmError("한 번에 30장까지 올릴 수 있습니다")
    cardnews.SRC.mkdir(parents=True, exist_ok=True)
    images.DIR.mkdir(parents=True, exist_ok=True)
    imgs = p.get("images") or []
    added, errors = [], []
    for f in files:
        name = (f.get("name") or "그림").strip()[:120]
        try:
            raw = base64.b64decode((f.get("data") or "").split(",", 1)[-1])
            if len(raw) > MY_MAX:
                raise FilmError("25MB 를 넘습니다")
            im = Image.open(io.BytesIO(raw))
            im = ImageOps.exif_transpose(im).convert("RGB")   # 휴대폰 사진의 돌림 정보 반영
        except FilmError as e:
            errors.append(f"{name}: {e}")
            continue
        except Exception:   # noqa: BLE001
            errors.append(f"{name}: 그림 파일이 아닙니다")
            continue
        h = hashlib.sha1(raw).hexdigest()[:20]
        if any(x.get("src_file") == f"mine_{h}.jpg" for x in imgs):
            errors.append(f"{name}: 이미 올린 그림")
            continue
        big = im.copy()
        big.thumbnail((2400, 2400))
        big.save(cardnews.SRC / f"mine_{h}.jpg", "JPEG", quality=93)
        small = im.copy()
        small.thumbnail((640, 640))
        small.save(images.DIR / f"mine_{h}.jpg", "JPEG", quality=85)
        item = {"kind": "내 이미지", "title": re.sub(r"\.[A-Za-z0-9]{2,5}$", "", name), "url": "", "page_url": None, "source": "내가 올림",
                "credit": (f.get("credit") or "").strip()[:120], "file": f"mine_{h}.jpg", "src_file": f"mine_{h}.jpg", "mine": True,
                "size": [im.width, im.height], "at": _now()}
        imgs.append(item)
        added.append(item["title"])
    _set(fid, images=imgs)
    return {"added": added, "errors": errors, "images": len([i for i in imgs if i.get("file")])}


def update_my_image(fid: int, n: int, credit: Optional[str] = None, title: Optional[str] = None) -> dict:
    p = get(fid)
    imgs = [i for i in (p.get("images") or []) if i.get("file")]
    if not 0 <= n < len(imgs) or not imgs[n].get("mine"):
        raise FilmError("내가 올린 그림만 고칠 수 있습니다")
    if credit is not None:
        imgs[n]["credit"] = credit.strip()[:120]
    if title is not None:
        imgs[n]["title"] = title.strip()[:120] or imgs[n]["title"]
    _set(fid, images=imgs + [i for i in (p.get("images") or []) if not i.get("file")])
    return get(fid)


def remove_my_image(fid: int, n: int) -> dict:
    """내가 올린 그림 하나를 자료에서 뺌 (파일은 남김 — 지우기는 하지 않음). 카드 설정의 그림 번호도 맞춤."""
    from app.modules.reference import cardnews
    p = get(fid)
    imgs = [i for i in (p.get("images") or []) if i.get("file")]
    if not 0 <= n < len(imgs) or not imgs[n].get("mine"):
        raise FilmError("내가 올린 그림만 뺄 수 있습니다")
    imgs.pop(n)
    _set(fid, images=imgs + [i for i in (p.get("images") or []) if not i.get("file")])
    cardnews.shift_images(fid, n)
    return get(fid)



# ---------------------------------------------------------------- v32.1 더 알고 싶은 것 (자료 옆 대화창)

CHAT_PROMPT = """너는 병철이 인스타그램 카드뉴스 글을 쓰도록 자료를 찾아 주는 조사 도우미다. 글(초고)을 대신 쓰지 않는다.
{rules}

## 이 카드뉴스 자료
{material}

## 지금까지의 참고 글 (앞부분)
{brief}

## 앞서 나눈 말
{history}

## 병철이 더 알고 싶은 것
{q}

답하는 법: 구글 검색으로 확인하며, 기본은 줄글(문단만 — 병철이 목록·표를 원하면 그때만). 자세하고 구체적으로, 시작점과 어떻게 이어지는지까지.
작품을 새로 권하면 실제로 있는 것만(만든 이·연도·볼 곳), 인용은 확실한 문장만 출처와 함께 — 확실하지 않으면 요지로. 노래 가사는 옮기지 않는다.
모르면 모른다고 쓴다. 글만 답하라."""


def chat_list(fid: int) -> list[dict]:
    rows = _q("SELECT * FROM ref_filmpost_chat WHERE fid = ? ORDER BY id", (fid,))
    for r in rows:
        try:
            r["sources"] = json.loads(r["sources"]) if r.get("sources") else []
        except ValueError:
            r["sources"] = []
    return rows


def chat_ask(fid: int, q: str, here: bool = True) -> dict:
    """병철(또는 대화창)이 이 자료에 대해 더 알고 싶은 것 → 표에 넣고 Gemini 가 뒤에서 답함."""
    q = (q or "").strip()
    if len(q) < 2:
        raise FilmError("물을 것을 적어 주세요")
    get(fid)
    cid = _x("INSERT INTO ref_filmpost_chat (fid, q) VALUES (?, ?)", (fid, q[:2000]))
    if here:
        threading.Thread(target=_chat_answer, args=(cid,), daemon=True, name=f"filmpost-chat-{cid}").start()
    else:
        ping_server()
    return {"id": cid, "fid": fid, "state": "대기"}


def _chat_answer(cid: int) -> None:
    r = _q("SELECT * FROM ref_filmpost_chat WHERE id = ?", (cid,))
    if not r or r[0]["state"] not in ("대기", "실패"):
        return
    row = r[0]
    _x("UPDATE ref_filmpost_chat SET state = '도는 중', error = NULL WHERE id = ?", (cid,))
    try:
        p = get(row["fid"])
        hist = [c for c in p.get("chat") or [] if c["id"] < cid and c.get("a")][-4:]
        history = "\n\n".join(f"병철: {c['q']}\n답: {c['a'][:1500]}" for c in hist) or "(없음)"
        prompt = CHAT_PROMPT.format(rules=rules_text(), material=_material_text(p, 20000), brief=(p.get("brief") or "(아직 없음)")[:5000],
                                    history=history, q=row["q"])
        text, use = ask(prompt, search=True, max_tokens=12000, json_mode=False)
        text = _plain_prose(text)
        _x("UPDATE ref_filmpost_chat SET a = ?, state = '완료', who = ?, sources = ?, answered_at = ? WHERE id = ?",
           (text, use.get("who"), json.dumps((use.get("sources") or [])[:12], ensure_ascii=False), _now(), cid))
    except Exception as e:   # noqa: BLE001 — Gemini 혼잡·한도면 '대기'로 두고 다음 tick(10분)에 다시
        resting = any(w in str(e) for w in ("쉬는 중", "한도", "429", "바쁩니다", "부르지 못했습니다"))
        _x("UPDATE ref_filmpost_chat SET state = ?, error = ? WHERE id = ?", ("대기" if resting else "실패", str(e)[:500], cid))


def chat_pending() -> None:
    """서버(tick): MCP 등 다른 프로세스가 넣은 질문, Gemini 혼잡으로 미룬 질문을 답함."""
    for r in _q("SELECT id FROM ref_filmpost_chat WHERE state = '대기' ORDER BY id LIMIT 3"):
        _chat_answer(r["id"])


def chat_retry(fid: int, cid: int) -> dict:
    r = _q("SELECT * FROM ref_filmpost_chat WHERE id = ? AND fid = ?", (cid, fid))
    if not r:
        raise FilmError("그 질문이 없습니다")
    _x("UPDATE ref_filmpost_chat SET state = '대기' WHERE id = ?", (cid,))
    threading.Thread(target=_chat_answer, args=(cid,), daemon=True).start()
    return {"id": cid, "state": "대기"}


def chat_answer_by(fid: int, cid: int, answer: str, by: str = "claude") -> dict:
    """Claude(MCP)가 질문에 직접 답을 남김."""
    r = _q("SELECT * FROM ref_filmpost_chat WHERE id = ? AND fid = ?", (cid, fid))
    if not r:
        raise FilmError("그 질문이 없습니다")
    _x("UPDATE ref_filmpost_chat SET a = ?, state = '완료', who = ?, answered_at = ?, error = NULL WHERE id = ?",
       (_plain_prose(answer), by, _now(), cid))
    return {"id": cid, "state": "완료"}


def chat_append(fid: int, cid: int) -> dict:
    """답을 참고 글 끝에 덧붙임 (병철 화면 버튼)."""
    r = _q("SELECT * FROM ref_filmpost_chat WHERE id = ? AND fid = ?", (cid, fid))
    if not r or not r[0].get("a"):
        raise FilmError("덧붙일 답이 없습니다")
    p = get(fid)
    brief = (p.get("brief") or "").rstrip()
    brief = (brief + "\n\n" if brief else "") + f"(더 찾아본 것 — {r[0]['q'][:80]})\n\n{r[0]['a']}"
    _set(fid, brief=brief, brief_at=_now())
    _x("UPDATE ref_filmpost_chat SET appended = 1 WHERE id = ?", (cid,))
    return get(fid)


def chat_delete(fid: int, cid: int) -> None:
    _x("DELETE FROM ref_filmpost_chat WHERE id = ? AND fid = ?", (cid, fid))


def check_rules(p: dict) -> list[dict]:
    """규칙 점검 — 화면에 경고로 보여 줌 (자료가 빈 곳·확인 안 된 곳)."""
    if p.get("manual"):   # 내 이미지·글로만 만드는 자료는 점검하지 않음
        return []
    w = []
    music_seed = (p.get("seed_kind") or "영화") == "음악"
    d = p.get("dossier") or {}
    need = ("overview", "artist", "lyrics_reading") if music_seed else ("overview", "plot", "scenes")
    labels = {"overview": "개요", "artist": "가수 소개", "lyrics_reading": "가사 풀이", "plot": "줄거리", "scenes": "핵심 장면"}
    for k in need:
        if not d.get(k):
            w.append({"rule": "설명", "msg": f"{labels[k]} 칸이 비었음"})
    if not p.get("questions"):
        w.append({"rule": "생각할 거리", "msg": "생각할 거리가 비었음"})
    links = p.get("links") or []
    kinds = {b.get("kind") for b in links}
    if music_seed:
        if not kinds & {"시", "소설", "산문", "책(인문학)"}:
            w.append({"rule": "엮기", "msg": "엮은 시·소설·산문이 없음"})
    else:
        if "애니" not in kinds:
            w.append({"rule": "엮기", "msg": "엮은 애니메이션이 없음"})
        if not kinds & {"책(철학)", "책(인문학)"}:
            w.append({"rule": "엮기", "msg": "엮은 철학·인문학 책이 없음"})
    for b in links:
        t = b.get("title")
        if not (b.get("about") and b.get("meet")):
            w.append({"rule": "엮기", "msg": f"「{t}」 설명·맞닿는 지점이 비었음"})
        if b.get("trimmed"):
            w.append({"rule": "인용", "msg": f"「{t}」 인용이 {QUOTE_MAX}자를 넘어 잘랐음"})
        if b.get("quote") and b.get("check") == "못 찾음":
            w.append({"rule": "인용", "msg": f"「{t}」 인용 원문을 찾지 못함 — 판본 차이일 수 있으니 출처 확인"})
        if b.get("quote") and b.get("check") == "대기":
            w.append({"rule": "인용", "msg": f"「{t}」 인용 원문 확인 중 (서버가 곧 확인)"})
        if b.get("unverified_quote") and not b.get("quote"):
            w.append({"rule": "인용", "msg": f"「{t}」 인용을 원문으로 확인하지 못해 요지로만 씀"})
    music = p.get("music") or []
    if not any(m.get("pick") for m in music):
        w.append({"rule": "음악", "msg": "확인된 배경음악이 없음 — 후보를 직접 확인"})
    for m in music:
        if not m.get("verified"):
            w.append({"rule": "음악", "msg": f"「{m.get('title')}」({m.get('artist')}) — 유튜브·음원에서 못 찾음"})
    if music_seed and music and not (music[0].get("lyrics") or []):
        w.append({"rule": "음악", "msg": "공식 가사 페이지를 못 찾음 — 음원 사이트에서 곡 이름으로 찾아 주세요"})
    imgs = [i for i in (p.get("images") or []) if i.get("file")]
    have = {i.get("kind") for i in imgs}
    if music_seed:
        if "앨범" not in have:
            w.append({"rule": "이미지", "msg": "앨범 표지를 못 찾음"})
    elif not have & {"포스터", "영화"}:
        w.append({"rule": "이미지", "msg": "영화 포스터·장면을 못 찾음"})
    if "사진" not in have:
        w.append({"rule": "이미지", "msg": "분위기 배경 사진을 못 찾음 — 이미지 모음에서 더 모으기"})
    if p.get("state") in ("완성", "채택") and not (p.get("brief") or "").strip():
        w.append({"rule": "줄글", "msg": "참고 글(줄글)이 아직 없음 — '줄글 다시'"})
    return w


STEP_FN = {"조사": _step_research, "엮기": _step_link, "음악·이미지": _step_media, "줄글": _step_brief}


def advance(fid: int, max_steps: int = 5) -> dict:
    """다음 단계들을 지금 진행 (기다려야 하는 단계에서 멈춤)."""
    done = []
    for _ in range(max_steps):
        p = get(fid)
        if p["state"] != "진행 중":
            break
        step = p.get("step") or "조사"
        if step in LEGACY_STEPS:   # v30 이름 → v32
            step = LEGACY_STEPS[step]
            _set(fid, step=step)
        if step == "영상 기다림":
            ok, why = _wait_done(p)
            if not ok:
                done.append({"step": step, "wait": why})
                break
            _set(fid, step="엮기", step_at=_now())
            done.append({"step": step, "ok": why})
            continue
        if step == "끝":
            _set(fid, state="완성")
            break
        _JOB["stage"] = f"#{fid} {step}"
        try:
            r = STEP_FN[step](p)
            _set(fid, tries=0, error=None)
            done.append({"step": step, **(r or {})})
        except Exception as e:   # noqa: BLE001 — 실패는 기록하고 다음 차례에 다시
            msg = f"{step}: {e}"[:500]
            resting = any(w in str(e) for w in ("쉬는 중", "한도", "429", "바쁩니다", "부르지 못했습니다"))   # Gemini 사정은 횟수로 안 셈
            tries = p.get("tries", 0) + (0 if resting else 1)
            _set(fid, tries=tries, error=msg, state="멈춤" if tries >= MAX_TRIES else "진행 중")
            done.append({"step": step, "error": msg})
            break
    return {"id": fid, "done": done}


def tick() -> dict:
    """서버가 주기적으로: AI 가 고쳐 넣은 인용 원문 확인 → 진행 중인 자료마다 다음 단계."""
    if not _LOCK.acquire(blocking=False):
        return {"busy": True}
    _JOB.update({"running": True, "what": "진행", "started": _now()})
    out = []
    try:
        try:
            _JOB["stage"] = "인용 원문 확인"
            v = verify_pending()
            if v:
                out.append({"verified": v})
        except Exception as e:   # noqa: BLE001
            out.append({"verify_error": str(e)[:300]})
        for r in _q("SELECT id FROM ref_filmposts WHERE state = '진행 중' ORDER BY id"):
            out.append(advance(r["id"]))
        try:
            _JOB["stage"] = "더 알고 싶은 것 답하기"
            chat_pending()
        except Exception as e:   # noqa: BLE001
            out.append({"chat_error": str(e)[:200]})
        return {"ran": out}
    finally:
        _JOB.update({"running": False, "stage": None, "last": {"at": _now(), "ran": out[-6:]}})
        _LOCK.release()


def kick() -> None:
    """뒤에서 바로 한 번 진행 (화면 버튼)."""
    threading.Thread(target=tick, daemon=True, name="filmpost").start()


def kick_if_due() -> None:
    """10분마다(essay_scheduler): 진행 중인 자료나 확인할 인용이 있을 때만 뒤에서 한 번."""
    if (os.environ.get("ORCHESTRA_FILMPOST_AUTO") or "").strip() == "0":
        return
    if _q("SELECT 1 FROM ref_filmposts WHERE state = '진행 중' LIMIT 1") or \
       _q("SELECT 1 FROM ref_filmposts WHERE (links LIKE '%대기%' OR books LIKE '%대기%') AND state NOT IN ('보관') LIMIT 1") or \
       _q("SELECT 1 FROM ref_filmpost_chat WHERE state = '대기' LIMIT 1"):
        kick()


def job() -> dict:
    return dict(_JOB)


_SLOCK = threading.Lock()   # 영화 후보 받기 (진행 잠금과 따로 — 후보를 받는 동안에도 게시물은 진행)


def _bg(what: str, fn, *a, **k) -> dict:
    if not _SLOCK.acquire(blocking=False):
        raise FilmError("영화 후보를 받는 중입니다")

    def run():
        _JOB.update({"running": True, "what": what, "started": _now(), "stage": what})
        try:
            r = fn(*a, **k)
            _JOB["last"] = {"at": _now(), "what": what, "result": r}
        except Exception as e:   # noqa: BLE001
            _JOB["last"] = {"at": _now(), "what": what, "error": str(e)[:400]}
        finally:
            _JOB.update({"running": False, "stage": None})
            _SLOCK.release()
    threading.Thread(target=run, daemon=True, name="filmpost-" + what).start()
    return {"started": what}


def suggest_bg(n: int = 6, kind: str = "섞어", note: Optional[str] = None) -> dict:
    return _bg("후보", suggest, n, kind, note)


def redo(fid: int, step: str) -> dict:
    """한 단계부터 다시 (조사 · 엮기 · 음악·이미지 · 줄글). v30 이름(구성)도 받음."""
    step = LEGACY_STEPS.get(step, step)
    if step not in STEP_FN:
        raise FilmError(f"단계는 {list(STEP_FN)} 중 하나")
    get(fid)
    _set(fid, state="진행 중", step=step, tries=0, error=None, step_at=_now())
    kick()
    return get(fid)


def more_videos(fid: int) -> dict:
    """v32.9 [영상 더 찾기]: 이미 만든 자료에도 해석·비하인드·흐름 영상을 더 찾아 유튜브 요약 대기열에 넣음 (있는 영상·채널은 건너뜀).
    요약이 끝나면 [줄글 다시] 로 참고 글에 반영."""
    from app.modules.youtube import store as Y, worker
    p = get(fid)
    music = (p.get("seed_kind") or "영화") == "음악"
    artist = _seed_artist(p)
    r = dict(p.get("research") or {})
    have = list(r.get("videos") or [])
    ids = {v.get("video_id") for v in have}
    chans = {v.get("channel") for v in have}
    picked, cands = _pick_videos(p["film_title"], artist, music, p.get("film") or {})
    what = f"{artist} 「{p['film_title']}」" if music else f"「{p['film_title']}」"
    new = []
    for h in picked:
        if h["video_id"] in ids or h["channel"] in chans:
            continue
        try:
            n = Y.add(h["url"], "레퍼런스", note=f"카드뉴스 자료 #{fid} {what} 조사 · {h['role']} — {ROLE_LOOK[(h['role'], music)]}", created_by="claude")
            new.append({**{k: h.get(k) for k in ("video_id", "url", "title", "channel", "minutes", "views")}, "role": h["role"], "note_id": n["id"]})
        except Exception as e:   # noqa: BLE001
            new.append({**{k: h.get(k) for k in ("video_id", "url", "title", "channel", "minutes", "views")}, "role": h["role"], "error": str(e)[:200]})
    r["videos"] = have + new
    r["yt_candidates"] = cands
    _set(fid, research=r)
    try:
        worker.wake()
    except Exception:   # noqa: BLE001
        pass
    return {"added": len(new), "candidates": cands, "videos": new}


def set_state(fid: int, state: str, basis: Optional[str] = None) -> dict:
    """병철이 화면에서만: 채택(이 자료로 카드뉴스를 씀) · 보관 · 후보(되돌림). 채택은 병철 결정 note."""
    if state not in ("채택", "보관", "후보", "완성"):
        raise FilmError("상태는 채택 · 보관 · 후보 · 완성 중 하나")
    p = get(fid)
    note_id = p.get("decision_note_id")
    if state == "채택" and p["state"] not in ("완성", "채택"):
        raise FilmError("채택은 자료가 다 모인(완성) 것만 할 수 있습니다")
    if state == "채택":
        from app.core import memory
        note = memory.add_note(who="byeong", kind="결정", stage=STAGE,
                               body=f"카드뉴스 자료 #{fid} 「{p['film_title']}」 채택 — {p.get('title') or ''}", basis=(basis or "").strip() or None)
        note_id = note["id"]
    _set(fid, state=state, decision_note_id=note_id)
    return get(fid)


def update(fid: int, note: Optional[str] = None, music_pick: Optional[int] = None) -> dict:
    p = get(fid)
    kw: dict = {}
    if note is not None:
        kw["note"] = note.strip() or None
    if music_pick is not None:
        music = p.get("music") or []
        if not 0 <= music_pick < len(music):
            raise FilmError("그 음악이 없습니다")
        for i, m in enumerate(music):
            m["pick"] = i == music_pick
        kw["music"] = music
        kw["warnings"] = check_rules({**p, "music": music})
    _set(fid, **kw)
    return get(fid)


def delete(fid: int) -> None:
    get(fid)
    _x("DELETE FROM ref_filmposts WHERE id = ?", (fid,))


def image_file(fid: int, n: int) -> Optional[str]:
    imgs = [i for i in (get(fid).get("images") or []) if i.get("file")]
    if not 0 <= n < len(imgs):
        return None
    return imgs[n]["file"]


PARTS = {"questions": list, "links": list, "music": list, "dossier": dict, "title": str, "brief": str}


def save_part(fid: int, part: str, value: Any, by: str = "claude") -> dict:
    """AI(Claude·다른 모델)가 규칙대로 자료 한 칸을 고쳐 씀 (MCP). 상태·결정은 못 바꿈.
    엮은 작품의 인용은 '확인 대기'로 두고 서버가 원문을 확인(verify_pending). 결과는 짧게(바뀐 칸·경고)."""
    if part == "books":   # v30 이름
        part = "links"
    if part not in PARTS or not isinstance(value, PARTS[part]):
        raise FilmError(f"칸은 {list(PARTS)} 중 하나, 모양은 {PARTS.get(part, list).__name__}")
    p = get(fid)
    if p["state"] in ("채택", "보관"):
        raise FilmError(f"#{fid} 는 '{p['state']}' 상태라 고칠 수 없습니다 — 병철이 화면에서 되돌린 뒤에")
    extra: dict = {}
    gone: list = []
    if part == "links":
        for b in value:
            if len((b.get("quote") or "")) > QUOTE_MAX:
                raise FilmError(f"「{b.get('title')}」 인용이 {QUOTE_MAX}자를 넘습니다 — 규칙 6")
            if not (b.get("title") and (b.get("creator") or b.get("author"))):
                raise FilmError("작품 이름(title)·만든 사람(creator)이 필요합니다")
            if b.get("kind") not in LINK_KINDS:
                raise FilmError(f"kind 는 {LINK_KINDS} 중 하나")
            b["author"] = b.get("creator") or b.get("author")
            if b.get("quote") and not (b.get("original") or "").strip() and b.get("kind") != "애니":
                raise FilmError(f"「{b.get('title')}」 인용의 원문(original — 원어 또는 널리 쓰이는 영어 번역 그대로)이 필요합니다 — 서버가 원문으로 확인합니다")
            if b.get("quote") and b.get("kind") != "애니":
                b["check"] = "대기"
                b.pop("verified_url", None)
    if part == "music":
        seed = p["film_title"] if (p.get("seed_kind") == "음악") else None
        value = _order_music([check_song(m) for m in value], seed)
        if not any(m.get("pick") for m in value):
            raise FilmError("확인되는 곡이 하나도 없습니다 (유튜브·한국 iTunes 에서 제목·가수로 찾지 못함) — 규칙 8")
        gone = [m for m in value if not m.get("verified")]
        if gone:
            extra["research"] = {**(p.get("research") or {}), "music_dropped": ((p.get("research") or {}).get("music_dropped") or [])
                                 + [{k: m.get(k) for k in ("title", "artist", "why")} for m in gone]}
            value = [m for m in value if m not in gone]
    if part == "brief":
        value = _plain_prose(value)
        if len(value) < 400:
            raise FilmError("참고 글이 너무 짧습니다 (줄글로 400자 이상)")
        extra["brief_at"] = _now()
    _set(fid, **{part: value}, **extra)
    p = get(fid)
    _set(fid, warnings=check_rules(p), models={**(p.get("models") or {}), f"고침:{part}": by})
    if part == "links":
        ping_server()
    p = get(fid)
    out = {"id": fid, "part": part, "state": p["state"], "step": p.get("step"), "warnings": p.get("warnings") or []}
    if part == "music":
        out["music"] = [{k: m.get(k) for k in ("title", "artist", "verified", "korean", "pick", "youtube_url", "album")} for m in p["music"]]
        if gone:
            out["dropped"] = [f"{m.get('artist')} 「{m.get('title')}」 — 음원·유튜브에서 못 찾아 뺌" for m in gone]
    if part == "links":
        out["links"] = [{k: b.get(k) for k in ("kind", "title", "check", "confidence")} for b in p["links"]]
    return out


def verify_pending() -> list[dict]:
    """서버(tick): AI 가 고쳐 넣은 인용 중 '확인 대기'를 원문으로 확인. 못 찾으면(확신 '상'이 아니면) 요지로."""
    done = []
    for r in _q("SELECT id FROM ref_filmposts WHERE (links LIKE '%대기%' OR books LIKE '%대기%') AND state NOT IN ('보관')"):
        p = get(r["id"])
        col = "links" if p.get("links") else "books"
        items = p.get(col) or []
        if not any(b.get("check") == "대기" for b in items):
            continue
        for b in items:
            if b.get("check") == "대기":
                b.pop("check", None)
        verify_books([b for b in items if not b.get("check") and b.get("kind") != "애니"], p.get("questions") or [], p["film_title"], [], repair=True)
        _set(p["id"], **{col: items})
        _set(p["id"], warnings=check_rules(get(p["id"])))
        done.append({"id": p["id"], "checks": [b.get("check") for b in items]})
    return done


def daily() -> dict:
    """하루 한 번(run_day): 후보가 4개 아래면 Gemini 로 영화·인디음악 후보를 받고, 진행 중인 자료가 없으면 후보 하나를 시작."""
    if (os.environ.get("ORCHESTRA_FILMPOST_AUTO") or "").strip() == "0":
        return {"skipped": "ORCHESTRA_FILMPOST_AUTO=0"}
    if not can()["gemini"]:
        return {"skipped": "Gemini 키 없음"}
    out: dict = {}
    if len(_q("SELECT id FROM ref_filmposts WHERE state = '후보'")) < 4:
        try:
            out["suggest"] = suggest(6, "섞어")
        except FilmError as e:
            out["suggest"] = {"error": str(e)[:300]}
    if not _q("SELECT 1 FROM ref_filmposts WHERE state IN ('진행 중') LIMIT 1"):
        last = _q("SELECT seed_kind FROM ref_filmposts WHERE state IN ('완성', '채택') ORDER BY updated_at DESC LIMIT 1")
        want = "영화" if last and last[0].get("seed_kind") == "음악" else "음악"   # 영화·음악을 번갈아
        c = (_q("SELECT id FROM ref_filmposts WHERE state = '후보' AND COALESCE(seed_kind, '영화') = ? ORDER BY id LIMIT 1", (want,))
             or _q("SELECT id FROM ref_filmposts WHERE state = '후보' ORDER BY id LIMIT 1"))
        if c:
            _set(c[0]["id"], state="진행 중", step="조사", tries=0, error=None, step_at=_now())
            out["started"] = c[0]["id"]
            kick()
    return out


def brief() -> dict:
    """MCP·AI 대화용 짧은 목록."""
    rows = _q("SELECT id, seed_kind, film_title, seed_artist, film_year, state, step, title, error FROM ref_filmposts ORDER BY updated_at DESC LIMIT 30")
    return {"rules": RULES, "items": rows}
