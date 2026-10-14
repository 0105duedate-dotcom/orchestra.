"""영화 게시물 (v30, 병철 요청 2026-10-14 '오케스트라 레퍼런스 게시물 구조 — 각각의 LLM 들도 따라야 할 규칙').

병철이 정한 게시물의 뼈대 (RULES — Gemini·무료 작가·AI 대화 모델·Claude 가 모두 같은 글을 읽는다):
  1. 시작은 영화 — 최근 개봉작 또는 평단의 찬사를 받은 고전 중 생각할 거리가 많은 영화
  2. 영화의 생각할 거리(대개 철학적 질문·현실 비판)를 담은 고전 문학·철학 책을 인용하며 엮는다
  3. 음악 = 게시물의 배경음악이면서 영화의 생각할 거리와 맞는 곡, 국내 음악으로
  4. 이미지 = 영화 장면·포스터, 앨범 표지, 책 표지처럼 직접 관련된 것
  조사는 Gemini 로 유튜브(해석·리뷰 영상을 직접 봄)와 웹 글(구글 검색 근거)을 찾아 쌓는다.

한 편이 지나가는 단계 (ref_filmposts.step — 서버가 10분마다, 또는 화면 버튼으로 다음 단계를 진행; 서버가 꺼졌다 켜져도 이어 감)
  조사        Gemini + 구글 검색: 영화 기본 정보·평단 반응·생각할 거리 후보·평론/해설 글(근거 주소) /
              유튜브 검색 결과 페이지(키 없음)에서 해석·리뷰 영상 3편 → 유튜브 요약(yt_notes, 분야 '레퍼런스')에 넣음 — Gemini 가 영상을 직접 봄
  영상 기다림  유튜브 일꾼이 요약을 끝낼 때까지 (최대 WAIT_MIN 분, 그 뒤엔 끝난 것만으로)
  구성        Gemini + 구글 검색: 규칙대로 생각할 거리 · 책·철학 인용(300자 이하, 출처) · 국내 음악 후보 · 카드 구성 · 캡션
  음악·이미지  음악이 실제로 있는 곡인지 유튜브·iTunes(한국 스토어)로 확인 + 앨범 표지 / 영화 = 위키백과 포스터 + 예고편 장면 / 책 = Google Books·Open Library 표지
  초고        영어 에세이 공장의 무료 작가가 규칙 + 구성 + 병철 문체 장부로 인스타 카드 게시물을 씀 → '초고' 화면(ref_pieces, 인스타)
그 뒤 병철이 초고를 고치고, 화면에서 채택·보관한다(채택은 병철 결정 note).

저작권: 인용은 한 대목 300자 이하·출처, 가사는 옮기지 않음, 영화·앨범·책 그림은 저작물이라 data/ref_images/ 에 참고용 사본만(git 제외) +
출처·크레디트를 남기고 게시 전 사용 범위를 병철이 확인한다.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
import urllib.parse
from datetime import datetime, timedelta
from typing import Any, Optional

from app.core.db import get_conn

STAGE = "레퍼런스"
STEPS = ["조사", "영상 기다림", "구성", "음악·이미지", "초고", "끝"]
STATES = ("후보", "진행 중", "완성", "멈춤", "채택", "보관")
WAIT_MIN = 90            # 유튜브 요약을 기다리는 최대 분
VIDEOS = 3               # 조사할 해석·리뷰 영상 수
VIDEO_MIN, VIDEO_MAX = 4, 60   # 영상 길이(분) — 너무 짧은 쇼츠·너무 긴 라이브는 빼고
QUOTE_MAX = 300
MAX_TRIES = 3            # 한 단계가 연달아 실패하면 '멈춤'

RULES = [
    {"key": "영화", "title": "1. 시작은 영화",
     "rule": "게시물은 언제나 영화 한 편에서 시작한다. 최근 개봉한 영화(대략 1년 안, 국내외) 또는 평단의 찬사를 받은 고전 중 "
             "생각할 거리가 많은 영화를 고른다. 제목·원제·감독·개봉 연도를 정확히 적는다."},
    {"key": "생각할 거리", "title": "2. 영화 안의 생각할 거리",
     "rule": "영화 안의 생각할 거리 1~3개를 뽑는다 — 대개 철학적 질문이거나 현실을 비판하는 내용이다. "
             "장면·설정·인물의 선택을 근거로 들고, 결말을 드러내는 내용은 '스포일러'로 표시한다."},
    {"key": "책·철학", "title": "3. 책·철학과 연결",
     "rule": "그 생각할 거리를 담아낸 고전 문학 또는 철학 책을 1~3권 골라 그 책의 내용을 인용하며 영화와 엮는다. "
             f"인용은 한 대목 {QUOTE_MAX}자 이하, 책 이름·저자·(가능하면) 장·쪽·번역본을 밝힌다. 실제로 그 책에 있는 문장만 쓰고 지어내지 않는다 — "
             "확실하지 않으면 인용 대신 요약하고 확신을 '하'로 적는다."},
    {"key": "음악", "title": "4. 음악 — 국내 음악",
     "rule": "음악은 게시물의 배경음악이면서 영화의 생각할 거리와 맞는 곡이어야 한다. 국내 음악(한국 가수·밴드의 곡)으로 고른다. "
             "왜 맞는지(곡의 주제·분위기·제목)를 한두 문장으로 쓰고, 가사는 옮기지 않는다. 실제로 있는 곡만 — 유튜브·음원 검색으로 확인한다."},
    {"key": "이미지", "title": "5. 이미지",
     "rule": "이미지는 영화 장면·포스터, 앨범 표지, 책 표지처럼 이 게시물과 직접 관련된 것으로 고른다. 출처·크레디트를 남기고, "
             "저작권이 있는 그림이므로 게시 전 사용 범위를 병철이 확인한다."},
    {"key": "조사", "title": "6. 조사",
     "rule": "내용은 Gemini 로 유튜브 영상(해석·리뷰·강의)과 웹 글(평론·인터뷰·철학 해설)을 찾아 보고 쌓는다. "
             "근거 없는 주장·숫자를 쓰지 않고 출처를 남긴다."},
    {"key": "카드", "title": "7. 카드 순서",
     "rule": "카드 5~10장: ① 영화(한 줄 소개와 질문) → ② 생각할 거리 → ③ 책·철학 인용과 연결 → ④ 다시 영화로 돌아와 넓히기 → "
             "⑤ 음악(배경음악과 고른 이유) → 마지막 생각·질문. 카드 사이는 '---' 한 줄, 맨 끝에 '캡션:'."},
]


def rules_text(short: bool = False) -> str:
    """모든 LLM 의 지시문에 들어가는 같은 글 (AI 대화 모델·Claude 대화창·무료 작가·Gemini)."""
    head = "## 레퍼런스 게시물 규칙 (병철이 정함 — 게시물을 만들 때 모든 AI 가 따른다)"
    if short:
        return head + "\n" + "\n".join(f"- {r['title']}: {r['rule']}" for r in RULES[:5])
    return head + "\n" + "\n".join(f"- {r['title']}: {r['rule']}" for r in RULES)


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
JSON_COLS = ("film", "research", "questions", "books", "music", "images", "outline", "hashtags", "warnings", "models")
_LOCK = threading.Lock()
_SEARCH_COOL: dict = {}   # 구글 검색 도구 한도에 걸린 모델 → 다시 써 볼 시각 (생성 한도와 따로)
_JOB: dict = {"running": False, "what": None, "started": None, "stage": None, "last": None}


def _conn():
    c = get_conn()
    c.executescript(SCHEMA)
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
        raise FilmError(f"영화 게시물 #{fid} 가 없습니다")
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


SUGGEST_PROMPT = """너는 병철의 인스타그램 레퍼런스 게시물을 기획한다. 게시물은 늘 영화 한 편에서 시작한다.
{rules}

오늘은 {today}. 구글 검색으로 확인하며, 생각할 거리가 많은 영화 {n}편을 골라라.
- 섞기: 최근 1년 안({since} 이후)에 개봉한 영화(국내 개봉 기준, 평단·관객 반응을 검색으로 확인) 절반, 평단의 찬사를 받은 고전 절반. {kind_hint}
  '최신'은 year 가 {y0} 또는 {y1} 인 영화만 — 그보다 오래된 영화는 '최신'이 아니다.
- 생각할 거리 = 철학적 질문이나 현실 비판이 뚜렷해서 고전 문학·철학 책과 엮을 수 있는 영화.
- 이미 다룬 영화는 빼라: {done}
{note}
최근 개봉작은 아래 목록(위키백과, 오늘 받은 것)에서 고르는 것을 우선한다 — 검색이 안 되면 이 목록에 없는 '최신' 영화를 지어내지 말 것:
{pool}
JSON 하나로만 답하라:
{{"films": [{{"title": "한국어 제목", "original_title": "원제", "english_title": "영어 제목", "year": 2025, "director": "감독", "kind": "최신|고전",
  "why": "생각할 거리 한두 문장 (스포일러 없이)", "themes": ["철학적 질문/현실 비판 키워드"], "books_hint": ["엮을 만한 고전 책 이름"]}}]}}"""


def suggest(n: int = 6, kind: str = "섞어", note: Optional[str] = None) -> dict:
    done = [r["film_title"] for r in _q("SELECT film_title FROM ref_filmposts ORDER BY id DESC LIMIT 80")]
    kind_hint = {"최신": "이번엔 모두 최근 개봉작으로.", "고전": "이번엔 모두 고전으로."}.get(kind, "")
    now = datetime.now()
    data, use = ask(SUGGEST_PROMPT.format(rules=rules_text(short=True), today=now.strftime("%Y-%m-%d"), n=n,
                                          since=(now - timedelta(days=365)).strftime("%Y-%m"), y0=now.year - 1, y1=now.year,
                                          kind_hint=kind_hint, done=", ".join(done[:60]) or "(없음)",
                                          note=f"병철이 원하는 방향: {note}" if note else "",
                                          pool=recent_pool() or "(목록을 못 받음)"), max_tokens=6000)
    films = (data or {}).get("films") if isinstance(data, dict) else data
    added, dropped = [], []
    have = {_norm(t) for t in done}
    pool = _norm(recent_pool())
    this_year = datetime.now().year
    for f in films or []:
        t = (f.get("title") or "").strip()
        if not t or _norm(t) in have:
            continue
        try:
            year = int(str(f.get("year") or "")[:4]) if f.get("year") else None
        except ValueError:
            year = None
        if f.get("kind") == "최신":   # 규칙 1: '최근 개봉' = 대략 1년 안 — 낡은 영화·확인 안 되는 영화는 뺌
            in_pool = bool(pool) and any(_norm(x) and _norm(x) in pool for x in (f.get("original_title"), f.get("english_title"), t))
            if not year or year < this_year - 1 or year > this_year or (not use["grounded"] and pool and not in_pool):
                dropped.append(f"{t}({year or '?'})")
                continue
        have.add(_norm(t))
        fid = _x("INSERT INTO ref_filmposts (film_title, film_year, film_kind, film_why, film, state, created_by, models) "
                 "VALUES (?, ?, ?, ?, ?, '후보', ?, ?)",
                 (t, year, f.get("kind") if f.get("kind") in ("최신", "고전") else None, (f.get("why") or "")[:600],
                  json.dumps({"original_title": f.get("original_title"), "english_title": f.get("english_title"), "director": f.get("director"), "themes": f.get("themes") or [],
                              "books_hint": f.get("books_hint") or [], "suggest_sources": use.get("sources")[:8]}, ensure_ascii=False),
                  use["who"], json.dumps({"후보": use["model"]}, ensure_ascii=False)))
        added.append(fid)
    return {"added": added, "dropped": dropped, "model": use["model"], "grounded": use["grounded"], "pool_chars": len(pool), "pool_error": _POOL.get("error")}


def start(film_title: str, year: Optional[int] = None, note: Optional[str] = None, by: str = "byeong", here: bool = True) -> dict:
    """here=False(MCP 프로세스): 표에만 넣고 웹 서버에 '진행해 줘'를 알림 — 긴 단계는 서버가 돌린다."""
    t = (film_title or "").strip()
    if len(t) < 1:
        raise FilmError("영화 제목을 적어 주세요")
    same = _q("SELECT id, state FROM ref_filmposts WHERE film_title = ? AND state IN ('진행 중', '완성', '채택') LIMIT 1", (t,))
    if same:
        raise FilmError(f"「{t}」 게시물이 이미 있습니다 (#{same[0]['id']}, {same[0]['state']})")
    fid = _x("INSERT INTO ref_filmposts (film_title, film_year, note, state, step, created_by, step_at) VALUES (?, ?, ?, '진행 중', '조사', ?, ?)",
             (t, year, (note or "").strip() or None, by, _now()))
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

RESEARCH_PROMPT = """너는 병철의 인스타그램 레퍼런스 게시물을 위한 조사를 한다. 구글 검색으로 확인한 사실만 쓴다.
{rules}

영화: 「{film}」{year}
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
JSON 하나로만 답하라:
{{"film": {{"title": "", "original_title": "", "director": "", "country": "", "year": 2025, "runtime_min": 0, "logline": "", "kind": "최신|고전",
  "reception": ""}},
 "themes": [{{"q": "생각할 거리 (질문 형태)", "kind": "철학|현실 비판", "evidence": "", "spoiler": false}}],
 "articles": [{{"title": "", "site": "", "author": "", "url": "", "point": ""}}],
 "intent": "감독이 밝힌 의도 (없으면 빈 글)"}}"""


def _step_research(p: dict) -> dict:
    film = p["film_title"]
    year = f" ({p['film_year']})" if p.get("film_year") else ""
    f0 = p.get("film") or {}
    eng = f0.get("english_title") or f0.get("original_title") or ""
    _WEB_LOG.clear()
    try:
        found = read_articles([f"영화 {film} 평론", f"{eng} film review" if eng else "", f"{film} 해석 철학 의미",
                               f"{eng} film essay philosophy" if eng else f"{film} 영화 비평"], k=6)
    except Exception:   # noqa: BLE001
        found = []
    try:   # 영화 위키백과 문서(줄거리·제작·평단) — 검색이 막혀도 근거 있는 글 한 편 (v30.9)
        wf = wiki_film_text(film, p.get("film_year"), f0.get("original_title") or eng or None)
    except Exception as e:   # noqa: BLE001
        wf = None
        _WEB_LOG.append(f"위키백과 영화 문서: {str(e)[:60]}")
    if wf and wf["url"] not in {a["url"] for a in found}:
        found.insert(0, wf)
    found_txt ="\n\n".join(f"[{i + 1}] {a['title']} — {a['site']} ({a['url']})\n{a['text'][:2500]}" for i, a in enumerate(found)) or "(없음)"
    data, use = ask(RESEARCH_PROMPT.format(rules=rules_text(short=True), film=film, year=year, found=found_txt,
                                           note=f"병철의 관심: {p['note']}" if p.get("note") else ""), max_tokens=10000)
    data = data if isinstance(data, dict) else {}
    f = data.get("film") or {}
    prev = p.get("film") or {}
    film_info = {**prev, **{k: v for k, v in f.items() if v not in (None, "", 0)}}
    try:
        year_n = int(str(film_info.get("year") or p.get("film_year") or "")[:4])
    except ValueError:
        year_n = p.get("film_year")
    # 유튜브: 해석·리뷰·철학 영상 → 유튜브 요약 대기열 (Gemini 가 영상을 직접 봄)
    from app.modules.youtube import store as Y
    cands, seen = [], set()
    for q in (f"영화 {film} 해석", f"{film} 리뷰 철학", f"{film} {film_info.get('original_title') or ''} 결말 해석".strip()):
        try:
            hits = yt_search(q, 12)
        except Exception:   # noqa: BLE001 — 유튜브가 잠시 막혀도 글 조사만으로 계속
            hits = []
        for h in hits:
            if h["video_id"] in seen or not h.get("minutes") or not (VIDEO_MIN <= h["minutes"] <= VIDEO_MAX):
                continue
            nt = _norm(film)
            if nt and nt not in _norm(h["title"]):
                continue   # 다른 영화 영상
            seen.add(h["video_id"])
            cands.append(h)
        time.sleep(0.5)
    cands.sort(key=lambda h: -h["views_n"])
    picked, chans = [], set()
    for h in cands:
        if h["channel"] in chans:
            continue
        chans.add(h["channel"])
        picked.append(h)
        if len(picked) >= VIDEOS:
            break
    videos = []
    for h in picked:
        try:
            n = Y.add(h["url"], "레퍼런스", note=f"영화 게시물 #{p['id']} 「{film}」 조사 — 생각할 거리(철학적 질문·현실 비판), "
                                                 f"이어 볼 책·철학, 어울리는 국내 음악의 실마리를 눈여겨봄", created_by=use["who"])
            videos.append({**{k: h[k] for k in ("video_id", "url", "title", "channel", "minutes", "views")}, "note_id": n["id"]})
        except Exception as e:   # noqa: BLE001
            videos.append({**{k: h[k] for k in ("video_id", "url", "title", "channel", "minutes", "views")}, "error": str(e)[:200]})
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
    research = {"videos": videos, "articles": arts, "themes": data.get("themes") or [],
                "intent": data.get("intent") or "", "sources": use["sources"][:20], "queries": use["queries"],
                "grounded": use["grounded"], "at": _now(), "yt_candidates": len(cands),
                "web_read": [{"title": a["title"], "url": a["url"], "site": a.get("site"), "via": a["via"], "excerpt": a["text"][:3000 if a.get("via") == "위키백과" else 1200]} for a in found],
                "web_log": _WEB_LOG[-30:]}
    models = {**(p.get("models") or {}), "조사": use["model"]}
    _set(p["id"], film=film_info, film_year=year_n, film_kind=film_info.get("kind") if film_info.get("kind") in ("최신", "고전") else p.get("film_kind"),
         research=research, models=models, step="영상 기다림" if any(v.get("note_id") for v in videos) else "구성", step_at=_now())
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
        out.append(f"### 영상 「{n.get('title_ko') or v.get('title')}」 ({v.get('channel')}, {v.get('url')})\n"
                   f"요약: {_txt(n.get('summary'), 1500)}\n주장: {claims}\n레퍼런스 렌즈: {lens_body}")
    return "\n\n".join(out)[:max_chars]


COMPOSE_PROMPT = """너는 병철의 인스타그램 레퍼런스 게시물(카드뉴스)을 구성한다. 아래 규칙을 모두 지킨다.
{rules}

## 영화
{film}

## 조사 — 웹 글 (웹 검색으로 찾아 읽은 글 · Gemini 검색 근거)
{articles}

## 조사 — 유튜브 해석·리뷰 영상 (Gemini 가 영상을 보고 정리한 것)
{videos}

## 생각할 거리 후보 (조사 단계)
{themes}
{note}
할 일 (구글 검색으로 확인하며):
1) 생각할 거리 1~3개를 고른다 (철학적 질문 또는 현실 비판, 근거 장면, 스포일러 여부).
2) 그 생각할 거리를 담아낸 고전 문학·철학 책 1~3권 — 책에서 실제 문장을 인용({qmax}자 이하, 한국어 번역이면 번역자·출판사를 알면 적고, 원문 언어도),
   장·절·쪽을 알면 적고, 영화와 어떻게 이어지는지 2~3문장. 인용이 정확한지 검색으로 확인하고 확신(상·중·하)을 적는다. 모르면 인용 대신 요약(quote 를 비우고 summary).
   original 에는 그 인용의 원문을 그대로 (영어로 쓰인 책은 영어 원문, 다른 언어 책은 널리 쓰이는 영어 번역본 문장, 한국어 책은 한국어) —
   서버가 이 원문을 구텐베르크 전문·웹 글에서 찾아 확인하고, 찾지 못하면 인용을 요지로 내린다.
3) 국내 음악(한국 가수·밴드의 곡) 후보 4곡 — 첫 곡이 배경음악, 나머지는 대안. 실제로 있는 곡만, 정확한 곡 제목과 가수(한국어 표기),
   왜 이 영화의 생각할 거리와 맞는지 한두 문장(가사를 옮기지 말고 주제·분위기로).
4) 쓸 이미지 — 영화 장면(어떤 장면인지)·포스터, 앨범 표지, 책 표지.
5) 카드 6~9장 구성 — 규칙의 카드 순서대로. 카드마다 제목과 2~4문장(병철이 고칠 초안), 어떤 그림을 깔지.
6) 게시물 제목, 캡션(3~5문장), 해시태그 8~12개.
JSON 하나로만 답하라:
{{"title": "", "questions": [{{"q": "", "kind": "철학|현실 비판", "evidence": "", "spoiler": false}}],
 "books": [{{"title": "한국어 책 이름", "title_en": "원제 또는 영어판 제목", "author": "한국어 이름 (영어 이름)", "kind": "고전 문학|철학", "year": "", "quote": "", "original": "", "quote_lang": "ko", "translator": "", "where": "",
   "summary": "", "link": "", "question": 1, "confidence": "상|중|하", "source_url": ""}}],
 "music": [{{"title": "", "artist": "", "album": "", "year": "", "why": "", "mood": ""}}],
 "images": [{{"kind": "영화|포스터|앨범|책", "what": ""}}],
 "outline": [{{"n": 1, "role": "영화|생각할 거리|책·철학|영화로 돌아가기|음악|마무리", "head": "", "body": "", "image": "영화|포스터|앨범|책|없음"}}],
 "caption": "", "hashtags": [""]}}"""


def _step_compose(p: dict) -> dict:
    r = p.get("research") or {}
    f = p.get("film") or {}
    film = (f"「{p['film_title']}」 ({f.get('original_title') or ''}, {f.get('director') or ''}, {f.get('country') or ''}, {p.get('film_year') or ''})\n"
            f"한 줄: {f.get('logline') or ''}\n평단: {f.get('reception') or ''}\n감독의 의도: {r.get('intent') or ''}")
    arts = "\n".join(f"- {a.get('title')} — {a.get('site') or ''} {a.get('author') or ''} ({a.get('url') or ''}): {a.get('point') or ''}"
                     for a in (r.get("articles") or [])[:10]) or "(없음)"
    ex = "\n\n".join(f"[{w.get('site') or ''}] {w.get('title')} ({w.get('url')})\n{w.get('excerpt')}" for w in (r.get("web_read") or []) if w.get("excerpt"))
    if ex:
        arts += "\n\n### 실제로 읽은 글의 본문 일부\n" + ex[:7000]
    themes = "\n".join(f"- {t.get('q')} [{t.get('kind') or ''}] 근거: {t.get('evidence') or ''}" for t in (r.get("themes") or [])[:6]) or "(없음)"
    data, use = ask(COMPOSE_PROMPT.format(rules=rules_text(), film=film, articles=arts, videos=_video_material(p) or "(영상 요약 없음)",
                                          themes=themes, qmax=QUOTE_MAX, note=f"\n병철의 관심: {p['note']}" if p.get("note") else ""),
                    max_tokens=16000)
    if not isinstance(data, dict):
        raise FilmError("구성 답이 JSON 이 아닙니다")
    books = []
    for b in data.get("books") or []:
        if not use["grounded"]:
            b["source_url"] = None
            if b.get("quote"):
                b["confidence"] = "하" if b.get("confidence") != "상" else "중"   # 검색으로 확인 못 한 인용
        q = (b.get("quote") or "").strip()
        if len(q) > QUOTE_MAX:     # 규칙: 인용 300자 이하
            b["quote"] = q[:QUOTE_MAX - 1].rstrip() + "…"
            b["trimmed"] = True
        books.append(b)
    outline = data.get("outline") or []
    questions = data.get("questions") or []
    _WEB_LOG.clear()
    verify_books(books, questions, p["film_title"], outline)   # 원문 확인 → 못 하면 요지 → 실제 대목으로 다시 채우기
    data["outline"] = outline
    music = [m for m in data.get("music") or [] if (m.get("title") or "").strip()]
    models = {**(p.get("models") or {}), "구성": use["model"]}
    srcs = (r.get("sources") or []) + [s for s in use["sources"] if s["url"] not in {x["url"] for x in r.get("sources") or []}]
    _set(p["id"], title=(data.get("title") or "").strip() or f"{p['film_title']}에 대하여", questions=data.get("questions") or [],
         books=books, music=music, images=[{"kind": i.get("kind"), "what": i.get("what"), "wish": True} for i in data.get("images") or []],
         outline=data.get("outline") or [], caption=data.get("caption"), hashtags=data.get("hashtags") or [], models=models,
         research={**r, "sources": srcs[:30], "compose_queries": use["queries"], "quote_log": _WEB_LOG[-20:]}, step="음악·이미지", step_at=_now())
    return {"books": len(books), "music": len(music), "cards": len(data.get("outline") or [])}


MUSIC_PROMPT = """영화 「{film}」로 만드는 인스타그램 게시물의 배경음악을 고른다. 국내 음악(한국 가수·밴드의 곡)만.
게시물의 생각할 거리: {questions}
이미 확인해 보니 음원·유튜브에서 찾을 수 없었던 곡(다시 내지 말 것): {failed}
실제로 발표된 곡만 6곡 — 정확한 곡 제목(음원 사이트 표기 그대로)과 가수(한국어 표기, 영어 활동명이면 괄호 안에), 앨범, 발표 연도,
왜 이 영화의 생각할 거리와 맞는지 한두 문장(가사를 옮기지 말고 곡의 주제·분위기·제목으로). 널리 알려진 곡과 덜 알려진 곡을 섞는다.
JSON 하나로만: {{"music": [{{"title": "", "artist": "", "album": "", "year": "", "why": "", "mood": ""}}]}}"""


def repair_music(p: dict, failed: list[dict], rounds: int = 2) -> list[dict]:
    """확인되는 국내 곡이 하나도 없으면 Gemini 에게 다른 후보를 받아 다시 확인 (규칙 ④ — 배경음악을 비워 두지 않음, v30.9)."""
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


def _sync_music_card(outline: list, pick: Optional[dict]) -> list:
    """카드의 음악 칸은 확인된 배경음악으로 (구성 단계·다른 AI 가 확인 안 된 곡을 썼을 수 있음)."""
    if not pick:
        return outline
    for c in outline:
        if (c.get("role") or "") == "음악" and _norm(pick.get("title")) not in _norm(f"{c.get('head')} {c.get('body')}"):
            c["head"] = f"배경음악 — {pick.get('artist')} 「{pick.get('title')}」"
            c["body"] = (pick.get("why") or "").strip() + (f" ({pick['mood']})" if pick.get("mood") else "")
            c["fixed"] = "확인된 배경음악으로 바꿈"
    return outline


def _order_music(checked: list[dict]) -> list[dict]:
    ok = [m for m in checked if m["verified"] and m["korean"]]
    music = ok + [m for m in checked if m not in ok]
    for i, m in enumerate(music):
        m["pick"] = (i == 0 and m in ok)
    return music


def _step_media(p: dict) -> dict:
    # 음악 — 실제로 있는 곡·국내 음악인지 확인, 앨범 표지. 하나도 확인 안 되면 다른 후보를 받아 다시
    _WEB_LOG.clear()
    checked = [check_song(m) for m in (p.get("music") or [])[:6]]
    if not any(m["verified"] and m["korean"] for m in checked):
        checked = repair_music(p, checked) + checked
    music = _order_music(checked)
    ok = [m for m in music if m.get("verified") and m.get("korean")]
    dropped = []
    if ok:   # 확인된 곡이 있으면 못 찾은 후보는 목록에서 빼고 조사 기록에만 (화면 경고가 없는 곡으로 채워지지 않게)
        dropped = [{k: m.get(k) for k in ("title", "artist", "why")} for m in music if m not in ok]
        music = ok
    imgs = [i for i in (p.get("images") or []) if i.get("wish")]   # 바라는 그림 목록은 남겨 둠
    found = []
    f = p.get("film") or {}
    w = wiki_film(p["film_title"], p.get("film_year"), f.get("original_title"))
    if w:
        found.append({"kind": "포스터", "title": w["title"], "url": w["url"], "page_url": w["page_url"], "source": w["source"],
                      "credit": f"영화 「{p['film_title']}」 포스터 — 배급사 저작물", "file": _save(w["url"])})
    try:   # 영화 장면 = 공식 예고편 영상의 대표 장면 (유튜브 썸네일)
        nt = _norm(p["film_title"])
        fy = p.get("film_year")

        def same_film(t: str) -> bool:
            if re.search(r"뮤지컬|musical|연극|공연|오페라|낭독|리뷰|해석|결말|reaction|반응", t, re.I):
                return False   # 같은 이름의 뮤지컬·연극 예고편, 리뷰 영상은 영화 장면이 아님 (v30.9.11 — '2024 뮤지컬 프랑켄슈타인'이 들어왔음)
            ys = [int(y) for y in re.findall(r"(?<!\d)((?:19|20)\d\d)(?!\d)", t)]
            return not (fy and ys and not any(abs(int(fy) - y) <= 1 for y in ys))
        tr = [h for h in yt_search(f"{p['film_title']} {f.get('original_title') or ''} 예고편".strip(), 8)
              if h.get("minutes") and h["minutes"] <= 5 and nt in _norm(h["title"])
              and re.search(r"예고|티저|trailer|teaser", h["title"], re.I) and same_film(h["title"])]
    except Exception:   # noqa: BLE001
        tr = []
    for h in tr[:2]:
        # 예고편의 대표 그림(maxresdefault)은 채널이 글씨를 얹은 것이 많음 → 유튜브가 영상 중간에서 뽑아 둔 장면 그림(1·2·3)을 먼저 (v31)
        got = 0
        for k in (1, 2, 3):
            for size in (f"maxres{k}", f"sd{k}", f"hq{k}"):
                url = f"https://i.ytimg.com/vi/{h['video_id']}/{size}.jpg"
                fn = _save(url)
                if fn:
                    found.append({"kind": "영화", "title": f"{h['title']} — 장면 {k}", "url": url, "page_url": h["url"], "source": "유튜브 예고편 장면",
                                  "credit": f"{h['channel']} — 영화 「{p['film_title']}」 예고편 장면", "file": fn})
                    got += 1
                    break
        if not got:
            for size in ("maxresdefault", "hqdefault"):
                url = f"https://i.ytimg.com/vi/{h['video_id']}/{size}.jpg"
                fn = _save(url)
                if fn:
                    found.append({"kind": "영화", "title": h["title"], "url": url, "page_url": h["url"], "source": "유튜브 예고편",
                                  "credit": f"{h['channel']} — 영화 「{p['film_title']}」 예고편 장면", "file": fn})
                    break
    pick = next((m for m in music if m.get("pick")), None)
    if pick and not pick.get("art_url") and pick.get("video_id"):   # 음원에서 앨범 표지를 못 찾으면 곡 영상의 대표 그림
        for size in ("maxresdefault", "hqdefault"):
            url = f"https://i.ytimg.com/vi/{pick['video_id']}/{size}.jpg"
            fn = _save(url)
            if fn:
                found.append({"kind": "앨범", "title": f"{pick.get('artist')} — {pick.get('title')} (곡 영상)", "url": url,
                              "page_url": pick.get("youtube_url"), "source": "유튜브 곡 영상",
                              "credit": f"{pick.get('yt_channel') or ''} — {pick.get('artist')} 「{pick.get('title')}」", "file": fn})
                break
    p["outline"] = _sync_music_card(p.get("outline") or [], pick)
    for m in music[:2]:
        if m.get("art_url"):
            found.append({"kind": "앨범", "title": f"{m.get('artist')} — {m.get('album') or m.get('title')}", "url": m["art_url"],
                          "page_url": m.get("itunes_url"), "source": "Apple Music(iTunes 한국)",
                          "credit": f"{m.get('artist')} 「{m.get('album') or m.get('title')}」 앨범 표지", "file": _save(m["art_url"])})
    for b in (p.get("books") or [])[:3]:
        c = book_cover(b.get("title") or "", b.get("author") or "", b.get("title_en") or "")
        if c:
            found.append({"kind": "책", "title": c["title"], "url": c["url"], "page_url": c.get("page_url"), "source": c["source"],
                          "credit": f"{c.get('credit') or b.get('author') or ''} 「{c['title']}」 표지", "file": _save(c["url"])})
    found = [x for x in found if x.get("file")]
    for x in found:
        x["license"] = "저작물 — 개인 참고용 사본, 게시 전 사용 범위 확인"
    warns = check_rules({**p, "music": music, "images": found})
    r0 = p.get("research") or {}
    _set(p["id"], music=music, images=found + imgs, outline=p.get("outline") or [], warnings=warns, step="초고", step_at=_now(),
         research={**r0, "music_dropped": (r0.get("music_dropped") or []) + dropped, "media_log": _WEB_LOG[-20:]})
    return {"music_ok": len(ok), "images": len(found), "warnings": len(warns)}


def check_rules(p: dict) -> list[dict]:
    """규칙 점검 — 화면에 경고로 보여 줌."""
    w = []
    if not p.get("film_title"):
        w.append({"rule": "영화", "msg": "영화가 없음"})
    if not p.get("questions"):
        w.append({"rule": "생각할 거리", "msg": "생각할 거리가 비었음"})
    books = p.get("books") or []
    if not books:
        w.append({"rule": "책·철학", "msg": "엮은 책·철학이 없음"})
    for b in books:
        if b.get("trimmed"):
            w.append({"rule": "책·철학", "msg": f"「{b.get('title')}」 인용이 {QUOTE_MAX}자를 넘어 잘랐음"})
        if b.get("quote") and (b.get("confidence") or "") == "하":
            w.append({"rule": "책·철학", "msg": f"「{b.get('title')}」 인용 정확도 확신 '하' — 원문 확인 필요"})
        if b.get("quote") and b.get("check") == "못 찾음":
            w.append({"rule": "책·철학", "msg": f"「{b.get('title')}」 인용 원문을 구텐베르크·웹 글에서 찾지 못함 — 판본 차이일 수 있으니 출처 확인"})
        if b.get("quote") and b.get("check") == "대기":
            w.append({"rule": "책·철학", "msg": f"「{b.get('title')}」 인용 원문 확인 중 (서버가 곧 확인)"})
        if b.get("unverified_quote") and not b.get("quote"):
            w.append({"rule": "책·철학", "msg": f"「{b.get('title')}」 인용을 원문으로 확인하지 못해 요지로만 씀 — 원문을 확인하면 인용으로"})
        if not b.get("quote") and not b.get("summary"):
            w.append({"rule": "책·철학", "msg": f"「{b.get('title')}」 인용·요약이 없음"})
    music = p.get("music") or []
    if not any(m.get("pick") for m in music):
        w.append({"rule": "음악", "msg": "확인된 국내 곡이 없어 배경음악을 못 정함 — 후보를 직접 확인"})
    for m in music:
        if not m.get("verified"):
            w.append({"rule": "음악", "msg": f"「{m.get('title')}」({m.get('artist')}) — 유튜브·음원에서 못 찾음(없는 곡일 수 있음)"})
        elif not m.get("korean"):
            w.append({"rule": "음악", "msg": f"「{m.get('title')}」({m.get('artist')}) — 국내 음악인지 불확실"})
    kinds = {i.get("kind") for i in (p.get("images") or []) if i.get("file")}
    for k, label in (("영화", "영화 장면"), ("앨범", "앨범 표지"), ("책", "책 표지")):
        if k not in kinds and not (k == "영화" and "포스터" in kinds):
            w.append({"rule": "이미지", "msg": f"{label} 그림을 못 찾음"})
    outline = p.get("outline") or []
    if outline and (outline[0].get("role") or "") != "영화":
        w.append({"rule": "카드", "msg": "첫 카드가 영화가 아님"})
    return w


DRAFT_GUIDE = """너는 병철의 인스타그램 카드뉴스 게시물 초고를 쓰는 작가다. 병철은 이 초고를 직접 고쳐 자기 글로 완성한다.
- 첫 줄은 '제목: …', 빈 줄 뒤에 카드들. 카드 사이는 '---' 한 줄. 카드 6~9장, 카드마다 첫 줄은 짧은 머리말, 그 아래 2~5문장.
  머리말은 카드 역할 이름('영화 한 줄 소개', '마무리', '[철학]' 같은)이 아니라 그 카드의 생각을 담은 짧은 말 — 카드 그림 위에 크게 얹힌다.
- 맨 끝 카드 뒤에 '캡션:' 으로 시작하는 캡션(3~5문장)과 해시태그 한 줄.
- 아래 '구성'의 순서·내용을 따르되 문장은 병철의 문체로 새로 쓴다. 요약 나열이 아니라 영화의 한 물음을 따라 생각을 밀고 간다.
- 책 인용은 구성에 있는 문장만, 한 글자도 바꾸지 않고 그대로 따옴표에 넣고 책 이름·저자를 밝힌다 ({qmax}자 이하). 일부만 쓸 때는 앞뒤를 '…'로 줄인다.
  '요지'로 적힌 책은 따옴표 없이 '…라고 본다' 식으로만. 영화 대사도 구성에 없으면 따옴표로 지어내지 않는다. 새 인용·사실·숫자를 지어내지 않는다.
  (서버가 초고의 따옴표 속 문장을 구성과 맞춰 보고, 구성에 없으면 그 초고를 버린다)
- 음악 카드는 배경음악 곡 제목·가수와 고른 이유 (곡 제목은 구성의 표기 그대로). 가사는 옮기지 않는다.
- 결말을 드러내는 내용이 있으면 그 카드 머리에 '(스포일러)'.
- 한국어로만 쓴다 — 한자·일본어 글자를 섞지 않는다 (서버가 섞인 초고를 버린다).
- 아래 '병철의 문체 장부'를 지킨다. 견본 글의 내용은 가져오지 말고 말투·호흡만 따른다."""


def _material(p: dict) -> str:
    f = p.get("film") or {}
    pick = next((m for m in p.get("music") or [] if m.get("pick")), None) or ((p.get("music") or [None])[0])
    parts = [f"## 영화\n「{p['film_title']}」 ({f.get('original_title') or ''}, 감독 {f.get('director') or '?'}, {p.get('film_year') or ''})\n"
             f"한 줄: {f.get('logline') or ''}",
             "## 생각할 거리\n" + "\n".join(f"- {q.get('q')} (근거: {q.get('evidence') or ''}){' [스포일러]' if q.get('spoiler') else ''}"
                                         for q in p.get("questions") or []),
             "## 책·철학\n" + "\n".join(
                 f"- {b.get('author')} 『{b.get('title')}』{(' (' + b['translator'] + ' 옮김)') if b.get('translator') else ''} {b.get('where') or ''}\n"
                 f"  인용: \"{b.get('quote')}\"" if b.get("quote") else
                 f"- {b.get('author')} 『{b.get('title')}』 요지(따옴표 없이 '…라고 본다' 식으로만, 인용처럼 쓰지 않음): {b.get('summary') or ''}"
                 for b in p.get("books") or []) + "\n" + "\n".join(f"  연결: {b.get('link') or ''}" for b in p.get("books") or []),
             f"## 배경음악\n{pick.get('artist')} — 「{pick.get('title')}」 ({pick.get('album') or ''}, {pick.get('year') or ''}): {pick.get('why') or ''}"
             if pick else "## 배경음악\n(정해지지 않음)",
             "## 구성 (카드)\n" + "\n".join(f"{c.get('n')}. [{c.get('role')}] {c.get('head')} — {c.get('body')} (그림: {c.get('image')})"
                                         for c in p.get("outline") or []),
             f"## 캡션 초안\n{p.get('caption') or ''}\n{' '.join(p.get('hashtags') or [])}"]
    return "\n\n".join(parts)


_QUOTE_RE = re.compile(r'["“「『]([^"”」』\n]{18,})["”」』]')


def draft_problems(p: dict, body: str) -> list[str]:
    """초고가 규칙을 지켰나 (모든 작가 공통, v30.9): ① 따옴표 안 긴 문장은 구성에 있는 인용·카드 글에서 온 것만(지어낸 인용 막기)
    ② 영화 제목이 들어 있음 ③ 확인된 배경음악 곡 제목이 들어 있음."""
    out = []
    f = p.get("film") or {}
    src = _qnorm(" ".join([b.get("quote") or "" for b in p.get("books") or []] + [b.get("original") or "" for b in p.get("books") or []]
                          + [f"{b.get('title')} {b.get('author')} {b.get('where') or ''}" for b in p.get("books") or []]
                          + [q.get("evidence") or "" for q in p.get("questions") or []]
                          + [f.get("logline") or "", f.get("original_title") or "", p.get("title") or ""]
                          + [f"{m.get('title')} {m.get('album') or ''}" for m in p.get("music") or []]))
    for m in _QUOTE_RE.finditer(body):
        seg = m.group(1)
        pieces = [x for x in re.split(r"…|\.\.\.|\(중략\)", seg) if len(_qnorm(x)) >= 12]
        if any(_qnorm(x) not in src for x in pieces):
            out.append(f"구성에 없는 인용 「{seg[:40]}…」")
            if len(out) >= 3:
                break
    if _norm(p["film_title"]) not in _norm(body):
        out.append("영화 제목이 없음")
    odd = re.findall(r"[\u3040-\u30ff\u4e00-\u9fff]+", body)   # 한자·일본 글자가 섞여 나옴(모델 버릇, 예: '全体주의')
    if odd:
        out.append(f"한자·일본 글자 섞임 {' '.join(dict.fromkeys(odd))[:20]}")
    pick = next((m for m in p.get("music") or [] if m.get("pick")), None)
    if pick and _norm(pick.get("title")) not in _norm(body):
        out.append(f"배경음악 「{pick.get('title')}」이 빠짐")
    return out


def _step_draft(p: dict, piece_id: Optional[int] = None) -> dict:
    from app.modules.chat import models as M, providers as P
    from app.modules.reference import drafts, essay_writer as EW, free_llm as FL
    FL.sync_writers()
    piece_id = piece_id or p.get("piece_id")   # 앞 단계부터 다시 했으면 같은 초고에 새 판으로
    errors, used = [], set()
    user = "# 이 게시물의 구성\n" + _material(p)
    if piece_id:
        g = drafts.get_piece(piece_id, with_compare=False)
        lastv = (g["version_list"] or [{}])[-1]
        if g.get("status") not in ("요청", "초고") and not g.get("rewrite_requested") or \
           (g.get("status") == "초고" and lastv.get("author") == "byeong" and not g.get("rewrite_requested")):
            _set(p["id"], step="끝", state="완성", step_at=_now())   # 병철이 고치는 중 — 초고는 덮지 않고 끝냄
            return {"piece_id": piece_id, "skipped": "병철이 고치는 중인 초고 — 초고 화면에서 '다시 써 줘'를 누르면 새 판"}
        mine = next((v for v in reversed(g["version_list"]) if v["author"] == "byeong"), None)
        notes = [c for c in g["comment_list"] if c["status"] == "열림"]
        if mine:
            user += "\n\n# 병철이 고친 판 (이 방향을 살려 다시 쓴다)\n" + mine["body"][:5000]
        if notes:
            user += "\n\n# 병철의 메모\n" + "\n".join(f"- {('「' + c['quote'][:60] + '」 ') if c.get('quote') else ''}{c['comment']}" for c in notes)

    def card_shape(text: str) -> tuple[str, str]:
        title, body = EW.parse_draft(FL.clean(text or ""), p.get("title") or p["film_title"])
        if body.count("---") < 3 or len(body) < 500:
            raise EW.WriterError(f"카드 모양이 아닙니다 (구분선 {body.count('---')}개, {len(body)}자)")
        bad = draft_problems(p, body)
        if bad:
            raise EW.WriterError("규칙에 어긋난 초고: " + " · ".join(bad))
        return title, body

    def save(title: str, body: str, label: str, who: str) -> dict:
        note = f"영화 게시물 #{p['id']} 「{p['film_title']}」 · {label} · 규칙 v30.9"
        saved = drafts.save_claude_version(body, "인스타", title, piece_id=piece_id, note=note, author=who, standalone=True, ai_redo=True)
        if not piece_id:
            drafts._exec("UPDATE ref_pieces SET request_note = ? WHERE id = ?",
                         (f"[영화 게시물 #{p['id']}] 「{p['film_title']}」", saved["id"]))
        _set(p["id"], piece_id=saved["id"], models={**(p.get("models") or {}), "초고": label}, step="끝", state="완성", step_at=_now())
        return {"piece_id": saved["id"], "writer": label, "errors": errors}

    for _ in range(6):   # ① 무료 작가 (에세이 초고와 같은 순서·쉬게 하기)
        w = EW.pick(used)
        if not w:
            break
        used.add(w["key"])
        b = EW.budget_for(w)
        system = DRAFT_GUIDE.format(qmax=QUOTE_MAX) + "\n\n" + rules_text() + "\n\n" + EW.style_block(min(b["style_chars"], 6000))
        try:
            # 생각하는 모델은 생각에 토큰을 먼저 써서 답이 비기 쉬움 → 작가 몫을 다 줌
            r = EW._call(w, [{"role": "system", "content": system}, {"role": "user", "content": user}], b)
            title, body = card_shape(r.get("text") or "")
        except (P.ProviderError, EW.WriterError) as e:
            sw = P.switch_reason(getattr(e, "status", None), str(e))
            if sw:
                M.cool(M.split_key(w["key"])[1], sw[1], sw[0])
            try:
                EW._x("UPDATE essay_writers SET fails = fails + 1, last_error = ? WHERE key = ?", (str(e)[:300], w["key"]))
            except Exception:   # noqa: BLE001
                pass
            errors.append(f"{w['label']}: {str(e)[:160]}")
            continue
        try:
            EW._x("UPDATE essay_writers SET drafts = drafts + 1, last_at = datetime('now', 'localtime'), last_error = NULL WHERE key = ?", (w["key"],))
        except Exception:   # noqa: BLE001
            pass
        return save(title, body, w["label"], w["who"])
    # ② 무료 작가가 모두 막혔으면 조사·구성을 한 Gemini 가 씀 (문체 장부는 그대로). 규칙 검사에 걸리면 걸린 점을 알려 주고 한 번 더
    extra = ""
    for _ in range(2):
        try:
            text, use = ask(DRAFT_GUIDE.format(qmax=QUOTE_MAX) + "\n\n" + rules_text() + "\n\n" + EW.style_block(6000) + "\n\n" + user + extra,
                            search=False, json_mode=False, max_tokens=12000)
            title, body = card_shape(text)
            return save(title, body, f"Gemini {use['model']}", use["who"])
        except EW.WriterError as e:
            errors.append(f"Gemini: {str(e)[:160]}")
            extra = f"\n\n# 지난 초고가 서버 검사에 걸린 점 (이번엔 고쳐서)\n{str(e)[:400]}"
        except FilmError as e:
            errors.append(f"Gemini: {str(e)[:160]}")
            break
    raise FilmError("초고를 쓸 작가가 없었습니다: " + ("; ".join(errors) if errors else "켜진 작가가 없음 (레퍼런스 '영어 에세이' 작가 목록·무료 통로 키 확인)"))


STEP_FN = {"조사": _step_research, "구성": _step_compose, "음악·이미지": _step_media, "초고": _step_draft}


def advance(fid: int, max_steps: int = 5) -> dict:
    """다음 단계들을 지금 진행 (기다려야 하는 단계에서 멈춤)."""
    done = []
    for _ in range(max_steps):
        p = get(fid)
        if p["state"] != "진행 중":
            break
        step = p.get("step") or "조사"
        if step == "영상 기다림":
            ok, why = _wait_done(p)
            if not ok:
                done.append({"step": step, "wait": why})
                break
            _set(fid, step="구성", step_at=_now())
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
    """서버가 주기적으로: 진행 중인 게시물마다 다음 단계 + 병철이 '다시 써 줘'를 누른 영화 게시물 초고."""
    if not _LOCK.acquire(blocking=False):
        return {"busy": True}
    _JOB.update({"running": True, "what": "진행", "started": _now()})
    out = []
    try:
        try:   # AI 가 고쳐 넣은 인용부터 원문 확인 (초고가 확인 안 된 인용으로 쓰이지 않게)
            _JOB["stage"] = "인용 원문 확인"
            v = verify_pending()
            if v:
                out.append({"verified": v})
        except Exception as e:   # noqa: BLE001
            out.append({"verify_error": str(e)[:300]})
        for r in _q("SELECT id FROM ref_filmposts WHERE state = '진행 중' ORDER BY id"):
            out.append(advance(r["id"]))
        for r in _q("SELECT f.id, f.piece_id FROM ref_filmposts f JOIN ref_pieces p ON p.id = f.piece_id WHERE p.rewrite_requested = 1"):
            try:
                out.append({"rewrite": r["id"], **_step_draft(get(r["id"]), piece_id=r["piece_id"])})
            except Exception as e:   # noqa: BLE001
                out.append({"rewrite": r["id"], "error": str(e)[:300]})
        return {"ran": out}
    finally:
        _JOB.update({"running": False, "stage": None, "last": {"at": _now(), "ran": out[-6:]}})
        _LOCK.release()


def kick() -> None:
    """뒤에서 바로 한 번 진행 (화면 버튼)."""
    threading.Thread(target=tick, daemon=True, name="filmpost").start()


def kick_if_due() -> None:
    """10분마다(essay_scheduler): 진행 중인 게시물이나 '다시 써 줘'가 있을 때만 뒤에서 한 번."""
    if (os.environ.get("ORCHESTRA_FILMPOST_AUTO") or "").strip() == "0":
        return
    if _q("SELECT 1 FROM ref_filmposts WHERE state = '진행 중' LIMIT 1") or \
       _q("SELECT 1 FROM ref_filmposts WHERE books LIKE '%대기%' AND state NOT IN ('보관') LIMIT 1") or \
       _q("SELECT 1 FROM ref_filmposts f JOIN ref_pieces p ON p.id = f.piece_id WHERE p.rewrite_requested = 1 LIMIT 1"):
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
    return _bg("영화 후보", suggest, n, kind, note)


def redo(fid: int, step: str) -> dict:
    """한 단계부터 다시 (조사·구성·음악·이미지·초고). 초고가 이미 있으면 '다시 써 줘'는 초고 화면에서."""
    if step not in STEP_FN:
        raise FilmError(f"단계는 {list(STEP_FN)} 중 하나")
    p = get(fid)
    if step == "초고" and p.get("piece_id"):
        raise FilmError(f"초고 #{p['piece_id']} 가 이미 있습니다 — '초고' 화면에서 고치거나 '다시 써 줘'를 누르면 새 판을 씁니다")
    _set(fid, state="진행 중", step=step, tries=0, error=None, step_at=_now())
    kick()
    return get(fid)


def set_state(fid: int, state: str, basis: Optional[str] = None) -> dict:
    """병철이 화면에서만: 채택 · 보관 · 후보(되돌림). 채택은 병철 결정 note."""
    if state not in ("채택", "보관", "후보", "완성"):
        raise FilmError("상태는 채택 · 보관 · 후보 · 완성 중 하나")
    p = get(fid)
    note_id = p.get("decision_note_id")
    if state == "채택" and p["state"] not in ("완성", "채택"):
        raise FilmError("채택은 초고까지 다 된(완성) 게시물만 할 수 있습니다")
    if state == "완성" and not p.get("piece_id"):
        raise FilmError("초고가 아직 없습니다")
    if state == "채택":
        from app.core import memory
        note = memory.add_note(who="byeong", kind="결정", stage=STAGE,
                               body=f"영화 게시물 #{fid} 「{p['film_title']}」 채택 — {p.get('title') or ''}", basis=(basis or "").strip() or None)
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


def save_part(fid: int, part: str, value: Any, by: str = "claude") -> dict:
    """AI(Claude·다른 모델)가 규칙대로 한 칸을 고쳐 씀 (MCP). 상태·결정은 못 바꿈.
    책 인용은 '확인 대기'로 두고 서버가 원문을 확인(verify_pending) — MCP 도구가 오래 걸리지 않게. 결과는 짧게(바뀐 칸·경고)."""
    allowed = {"questions": list, "books": list, "music": list, "outline": list, "caption": str, "hashtags": list, "title": str}
    if part not in allowed or not isinstance(value, allowed[part]):
        raise FilmError(f"칸은 {list(allowed)} 중 하나, 모양은 {allowed.get(part, list).__name__}")
    p = get(fid)
    if p["state"] in ("채택", "보관"):
        raise FilmError(f"#{fid} 는 '{p['state']}' 상태라 고칠 수 없습니다 — 병철이 화면에서 되돌린 뒤에")
    extra: dict = {}
    if part == "books":
        for b in value:
            if len((b.get("quote") or "")) > QUOTE_MAX:
                raise FilmError(f"「{b.get('title')}」 인용이 {QUOTE_MAX}자를 넘습니다 — 규칙 3")
            if not (b.get("title") and b.get("author")):
                raise FilmError("책 이름(title)·저자(author)가 필요합니다")
            if b.get("quote") and not (b.get("original") or "").strip():
                raise FilmError(f"「{b.get('title')}」 인용의 원문(original — 원어 또는 널리 쓰이는 영어 번역 그대로)이 필요합니다 — 서버가 원문으로 확인합니다")
            if b.get("quote"):
                b["check"] = "대기"
                b.pop("verified_url", None)
    if part == "music":
        value = _order_music([check_song(m) for m in value])
        if not any(m.get("pick") for m in value):
            raise FilmError("확인되는 국내 곡이 하나도 없습니다 (유튜브·한국 iTunes 에서 제목·가수로 찾지 못함) — 규칙 4")
        gone = [m for m in value if not (m.get("verified") and m.get("korean"))]
        if gone:   # 못 찾은 곡은 빼고 알려 줌
            extra["research"] = {**(p.get("research") or {}), "music_dropped": ((p.get("research") or {}).get("music_dropped") or [])
                                 + [{k: m.get(k) for k in ("title", "artist", "why")} for m in gone]}
            value = [m for m in value if m not in gone]
        extra["outline"] = _sync_music_card(p.get("outline") or [], next(m for m in value if m.get("pick")))
    if part == "outline":
        value = _sync_music_card(value, next((m for m in p.get("music") or [] if m.get("pick")), None))
    _set(fid, **{part: value}, **extra)
    p = get(fid)
    _set(fid, warnings=check_rules(p), models={**(p.get("models") or {}), f"고침:{part}": by})
    if part == "books":
        ping_server()
    p = get(fid)
    out = {"id": fid, "part": part, "state": p["state"], "step": p.get("step"), "warnings": p.get("warnings") or []}
    if part == "music":
        out["music"] = [{k: m.get(k) for k in ("title", "artist", "verified", "korean", "pick", "youtube_url", "album")} for m in p["music"]]
        if extra.get("research"):
            out["dropped"] = [f"{m.get('artist')} 「{m.get('title')}」 — 음원·유튜브에서 못 찾아 뺌" for m in gone]
    if part == "books":
        out["books"] = [{k: b.get(k) for k in ("title", "check", "confidence")} for b in p["books"]]
    return out


def verify_pending() -> list[dict]:
    """서버(tick): AI 가 고쳐 넣은 책 인용 중 '확인 대기'를 원문으로 확인. 못 찾으면(확신 '상'이 아니면) 요지로."""
    done = []
    for r in _q("SELECT id FROM ref_filmposts WHERE books LIKE '%대기%' AND state NOT IN ('보관')"):
        p = get(r["id"])
        books = p.get("books") or []
        if not any(b.get("check") == "대기" for b in books):
            continue
        for b in books:
            if b.get("check") == "대기":
                b.pop("check", None)
        outline = p.get("outline") or []
        verify_books([b for b in books if not b.get("check")], p.get("questions") or [], p["film_title"], outline, repair=True)
        _set(p["id"], books=books, outline=outline)
        _set(p["id"], warnings=check_rules(get(p["id"])))
        done.append({"id": p["id"], "checks": [b.get("check") for b in books]})
    return done


def daily() -> dict:
    """하루 한 번(영어 에세이 공장 run_day): 후보가 3편 아래면 Gemini 로 후보를 받고, 진행 중인 게시물이 없으면 후보 하나를 시작."""
    if (os.environ.get("ORCHESTRA_FILMPOST_AUTO") or "").strip() == "0":
        return {"skipped": "ORCHESTRA_FILMPOST_AUTO=0"}
    if not can()["gemini"]:
        return {"skipped": "Gemini 키 없음"}
    out: dict = {}
    if len(_q("SELECT id FROM ref_filmposts WHERE state = '후보'")) < 3:
        try:
            out["suggest"] = suggest(5)
        except FilmError as e:
            out["suggest"] = {"error": str(e)[:300]}
    if not _q("SELECT 1 FROM ref_filmposts WHERE state IN ('진행 중') LIMIT 1"):
        c = _q("SELECT id FROM ref_filmposts WHERE state = '후보' ORDER BY id LIMIT 1")
        if c:
            _set(c[0]["id"], state="진행 중", step="조사", tries=0, error=None, step_at=_now())
            out["started"] = c[0]["id"]
            kick()   # 다음 단계는 뒤에서 (tick 과 같은 잠금 — 같은 게시물을 두 번 돌리지 않게)
    return out


def brief() -> dict:
    """MCP·AI 대화용 짧은 목록."""
    rows = _q("SELECT id, film_title, film_year, state, step, title, piece_id, error FROM ref_filmposts ORDER BY updated_at DESC LIMIT 30")
    return {"rules": RULES, "items": rows}
