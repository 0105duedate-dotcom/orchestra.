"""유튜브 요약 (v29, 병철 요청 2026-10-12 '유튜브만 제미나이로 요약 및 DB 저장 — 금융, 레퍼런스, 보험 등 전반적으로 모두').

개념
  - Gemini 는 공개 유튜브 영상을 주소만 받아 직접 '봅니다'(화면 + 소리). 자막을 따로 받거나 영상을 내려받지 않습니다.
    무료 키 기준 하루 8시간 분량까지, 공개 영상만(비공개·일부 공개 안 됨) — Google 문서 'Video understanding'.
  - 영상 1초 ≈ 100 토큰(낮은 화질로 볼 때). 1시간 ≈ 36만 토큰이라 Gemini Flash(100만 토큰)는 2시간 반 안팎까지 한 번에.
    더 길면 1시간씩 잘라(videoMetadata 시작·끝) 따로 본 뒤 하나로 합칩니다.
  - 분야(area)마다 무엇을 뽑을지가 다릅니다(AREA_GUIDE): 금융 = 사실/의견/전망을 나누고 숫자·티커, 보험 = 계리 개념을 기초부터,
    레퍼런스 = 사유의 흐름·글감·카드뉴스 흐름, 문제 정의 = 피해자·손실·빈도·심도.
흐름: 병철(화면) 또는 AI(MCP youtube_summarize)가 주소를 넣음 → yt_notes '대기' → 서버의 일꾼 스레드(worker.py)가 하나씩 →
      oEmbed 로 제목·채널(키 없음) → Gemini generateContent(file_data.file_uri = 유튜브 주소, JSON 답) → '완료'.
      429(잦음·하루 한도)·바쁨이면 10분 뒤 다시(최대 3번). 질문은 저장한 요약으로 답(빠르고 쌈) 또는 '영상 다시 보고' 답.
저장하는 것: 요약·개념·구간별 내용·주장과 근거·숫자·티커 등 Gemini 가 쓴 글과 병철 메모. 영상·자막 원문은 저장하지 않음.
v29.3 (병철 2026-10-12 '분야로 나눠 정리, 종류마다 생각의 깊이, 한 영상에 여러 분야'): 영상을 볼 때 분야를 하나 정해 두지 않고
      공통 정리 + 분야마다 관련도(areas)를 받은 뒤, 분야별 렌즈(lenses.py)가 따로 깊게 생각한다. area 칸 = '주 분야'(관련도 가장 높은 것).
v29.6 (병철 2026-10-13 '위폴 생방송이 요약이 안 된다 — 갓 나와서 그런 거라면 미진한 영상은 3시간 뒤 다시'):
  ① 실패: 10분 간격 3번 뒤에도 안 되면(바쁨·연결·답 모양 등) '실패'로 끝내지 않고 3시간 뒤 다시 — LATE_ROUNDS(4)번까지
     (비공개·없는 영상·키 없음은 다시 해도 같으므로 바로 '실패'). 분야 렌즈도 같은 규칙.
  ② 덜 된 요약: 갓 끝난 생방송은 다시보기가 아직 다 만들어지지 않아 Gemini 가 앞부분만 보는 일이 있다(위폴 105분 방송 → 85분까지만).
     요약이 끝나면 구간(sections) 시각이 영상 길이의 COVER_MIN(90%)까지 오는지 보고, 모자라면 요약은 그대로 두고(화면에 '덜 됨' 표시)
     3시간 뒤 영상을 다시 봄 — RECHECK_MAX(2)번까지. 다시 본 요약이 더 많이 덮으면 바꾸고, 그 영상의 분야 렌즈(1층)도 새 요약으로 다시 씀.
"""
from __future__ import annotations

import json
import os
import re
from contextlib import contextmanager
import threading
import time
import urllib.parse
from datetime import datetime, timedelta
from typing import Any, Optional

from app.core.db import get_conn

AREAS = ["금융", "레퍼런스", "보험", "문제 정의", "기타"]
AUTO = "자동"            # 넣을 때 분야를 정하지 않음 → 영상을 보고 Gemini 가 분야마다 관련도를 매김
STATES = ("대기", "도는 중", "완료", "실패")
MAX_TRIES = 3
RETRY_MIN = 10
CHUNK_S = 3600            # 너무 긴 영상은 1시간씩
LONG_S = 150 * 60         # 이보다 긴 영상(생방송 풀버전 등)은 처음부터 1시간씩 나눠 봄 (한 번에 보면 입력 토큰 초과)
LIVE_WAIT_MIN = 30        # 생방송 중·예정이면 30분마다 다시 확인
MAX_CHUNKS = 6
LATE_H = 3                # v29.6: 미진한 영상은 3시간 뒤 다시
LATE_ROUNDS = 4           # 실패: 10분 간격 MAX_TRIES 번 뒤 3시간 간격으로 몇 번 더
RECHECK_MAX = 2           # 덜 된 요약: 3시간 뒤 다시 보기 최대 횟수
COVER_MIN = 0.9           # 구간 시각이 영상 길이의 이만큼까지 와야 '다 봄'
COVER_FROM_MIN = 20       # 이보다 짧은 영상은 덮은 정도를 따지지 않음
_FINAL = ("비공개", "없는 영상", "지워졌", "GEMINI_API_KEY", "키가 없", "키를 넣", "자막으로도 못 함",
          "신선도 게이트", "이미 처리한 영상")   # v59: 건너뛴 영상은 되살리지 않음
_BLOCKED = ("PROHIBITED_CONTENT", "SAFETY", "BLOCKLIST", "RECITATION")   # v40: Gemini 가 내용 때문에 거부 → 자막 경로로


def _quota_like(msg: str, r: dict) -> bool:
    """v41: Gemini 무료 한도(하루 요청 수) 또는 오래 쉬는 중 — 기다리면 풀리지만 그동안 요약이 비므로 자막으로 먼저.
    잠깐 쉬는 것(분당 한도)은 갓 들어온 영상이면 기다림: 넣은 지 2시간 넘은 영상만."""
    low = msg.lower()
    if "exceeded your current quota" in low or "무료 한도에 걸렸" in msg:
        return True
    if "쉬는 중" in msg:
        try:
            return (datetime.now() - datetime.strptime(str(r.get("created_at"))[:19], "%Y-%m-%d %H:%M:%S")).total_seconds() > 7200
        except ValueError:
            return False
    return False
GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta"

SCHEMA = """
CREATE TABLE IF NOT EXISTS yt_notes (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    video_id    TEXT NOT NULL,
    url         TEXT NOT NULL,
    area        TEXT NOT NULL,                 -- 금융 · 레퍼런스 · 보험 · 문제 정의 · 기타
    note        TEXT,                          -- 병철 메모 (이 영상에서 특히 볼 것)
    title       TEXT, channel TEXT, thumb_url TEXT,
    state       TEXT NOT NULL DEFAULT '대기',   -- 대기 · 도는 중 · 완료 · 실패
    error       TEXT,
    tries       INTEGER NOT NULL DEFAULT 0,
    next_try    TEXT,
    title_ko    TEXT,
    one_line    TEXT,
    summary     TEXT,
    data        TEXT,                          -- JSON: concepts · sections · claims · numbers · tickers · tags · extra · questions · caution · qa
    duration_min REAL,
    model       TEXT,
    tokens_in   INTEGER, tokens_out INTEGER,
    chunks      INTEGER,
    created_by  TEXT NOT NULL DEFAULT 'byeong',
    created_at  TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    updated_at  TEXT,
    done_at     TEXT,
    UNIQUE (video_id, area)
);
CREATE INDEX IF NOT EXISTS yt_notes_area ON yt_notes(area, created_at);
"""

AREA_HINT = {   # 영상을 볼 때 분야마다 눈여겨볼 것 (깊은 생각은 lenses.py 의 렌즈가 따로)
    "금융": "투자·경제·기업·시장·거시 — 말하는 사람의 직함·이해관계, 사실/의견/전망 구분, 숫자는 언제 기준인지, 회사 티커",
    "레퍼런스": "영화·음악(인디)·애니·책·시 — 카드뉴스 자료: 다루는 작품의 줄거리·가사가 그리는 장면(가사 원문은 옮기지 않음), 짚은 장면과 해석, 예로 든 작품, 남기는 질문",
    "보험": "위험·보험·계리·건강·재해·책임 — 무엇이 사고인가, 얼마나 자주·크게, 계리 개념",
    "문제 정의": "누군가 손해를 보는데 아직 풀리지 않은 사회 문제 — 누가·무엇을 잃나, 빈도·심도",
}

OUT_SHAPE = """JSON 하나로만 답하세요 (한국어, 쉬운 말):
{"title_ko": 영상 제목의 한국어 뜻(이미 한국어면 그대로),
 "speaker": 말하는 사람·채널이 어떤 곳인지 한 줄 (직함·소속·이해관계),
 "duration_min": 영상 길이(분, 숫자),
 "one_line": 한 줄 요약,
 "summary": 5~10문장 요약 — 낯선 개념을 먼저 풀고, 영상의 논리를 순서대로 따라가 큰 그림으로 마무리,
 "concepts": [{"term": 용어, "explain": 기초부터 2~4문장}],
 "sections": [{"t": "mm:ss" 또는 "h:mm:ss" (영상 전체 기준 시작 시각), "heading": 소제목, "detail": 4~8문장 — 숫자·이름·논리를 빠뜨리지 말고}] — 영상 흐름 전체를 덮게 (나중에 영상을 다시 보지 않고 이 정리만으로 분야별로 깊게 생각합니다),
 "claims": [{"claim": 주장, "evidence": 영상이 든 근거(없으면 '근거 없음'), "kind": "사실|의견|전망", "t": "mm:ss"}],
 "numbers": [{"what": 무엇의 숫자, "value": 값과 단위, "when": 기준 시점, "t": "mm:ss"}],
 "charts": [{"t": "mm:ss" (장표가 화면에 다 뜬 시각, 영상 전체 기준), "end": 내려간 시각, "title": 장표 제목(화면 글자 그대로), "said": 그때 한 말 한두 문장}] — 화면에 띄운 그래프·표·수치 슬라이드만(얼굴·썸네일·광고·구독 안내 화면은 빼고, 같은 장표가 다시 나오면 처음 한 번), 중요한 것부터 최대 15개. 경제·투자와 관계없는 영상이면 [],
 "tickers": [나온 회사 티커 (미국은 영문, 한국은 6자리 코드)],
 "tags": [주제어 3~8개],
 "areas": {"금융": {"score": 0~1, "why": 왜 닿나 한 줄, "focus": 이 분야로 볼 대목(시각 포함)}, "레퍼런스": {...}, "보험": {...}, "문제 정의": {...}},
 "questions": [영상만으로는 확인되지 않아 더 찾아볼 것],
 "caution": 광고·협찬·과장·틀렸을 수 있는 대목(없으면 빈 글자)}"""

AREAS_RULE = ("areas: 한 영상이 여러 분야에 닿을 수 있습니다(예: 엔비디아 리스크 → 금융 0.9, 보험 0.4). 분야마다 이 영상이 그 분야 공부·글쓰기·조사에 "
              "얼마나 쓸모 있는지 0~1 로, 억지로 높이지 말고 거의 안 닿으면 0.1 이하. 분야 뜻: "
              + " / ".join(f"{a} = {h}" for a, h in AREA_HINT.items()))


class YtError(Exception):
    pass


class YtNotFound(YtError):
    pass


# ---------------------------------------------------------------- DB

_MIGRATED = False


def _conn():
    global _MIGRATED
    c = get_conn()
    c.executescript(SCHEMA)
    if not _MIGRATED:   # v29.1: 채널 구독에서 들어온 영상 (yt_channels.id)
        cols = {r[1] for r in c.execute("PRAGMA table_info(yt_notes)")}
        if "channel_ref" not in cols:
            c.execute("ALTER TABLE yt_notes ADD COLUMN channel_ref INTEGER")
            c.commit()
        for col in ("recheck_at TEXT", "rechecks INTEGER NOT NULL DEFAULT 0", "coverage REAL",   # v29.6 덜 된 요약 다시 보기
                    "via TEXT"):   # v40: NULL = Gemini 가 영상을 봄 · '자막' = 자막을 다른 LLM 이 읽음 · '자막없음' = 자막 경로 불가(시청 몫을 기다림)
            if col.split()[0] not in cols:
                c.execute(f"ALTER TABLE yt_notes ADD COLUMN {col}")
                c.commit()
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


def _row(r: dict, full: bool = True) -> dict:
    d = json.loads(r.get("data") or "{}")
    r["data"] = d if full else None
    r["tickers"] = d.get("tickers") or []
    r["tags"] = d.get("tags") or []
    r["n_qa"] = len(d.get("qa") or [])
    r["watch_url"] = f"https://www.youtube.com/watch?v={r['video_id']}"
    return r


# ---------------------------------------------------------------- 주소

_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")


def video_id(url: str) -> str:
    """유튜브 주소(보통·짧은·쇼츠·라이브·embed) 또는 영상 아이디 11자 → 아이디."""
    u = (url or "").strip()
    if _ID.match(u):
        return u
    try:
        p = urllib.parse.urlparse(u if "://" in u else "https://" + u)
    except ValueError:
        p = None
    if p and p.netloc:
        host = p.netloc.lower().split(":")[0]
        if host.endswith("youtu.be"):
            cand = p.path.strip("/").split("/")[0]
            if _ID.match(cand):
                return cand
        if host.endswith("youtube.com") or host.endswith("youtube-nocookie.com"):
            qs = urllib.parse.parse_qs(p.query)
            if qs.get("v") and _ID.match(qs["v"][0]):
                return qs["v"][0]
            parts = [x for x in p.path.split("/") if x]
            if len(parts) >= 2 and parts[0] in ("shorts", "live", "embed", "v") and _ID.match(parts[1]):
                return parts[1]
    raise YtError("유튜브 영상 주소가 아닙니다 — 예: https://www.youtube.com/watch?v=… 또는 https://youtu.be/…")


def watch_url(vid: str) -> str:
    return f"https://www.youtube.com/watch?v={vid}"


def oembed(vid: str) -> dict:
    """제목·채널·썸네일 (키 없음). 비공개·지운 영상은 401/404."""
    import httpx
    try:
        r = httpx.get("https://www.youtube.com/oembed", params={"url": watch_url(vid), "format": "json"}, timeout=15)
    except httpx.HTTPError as e:
        return {"error": f"유튜브에 연결하지 못함: {e}"}
    if r.status_code in (401, 403):
        return {"error": "비공개 영상 — Gemini 는 공개 영상만 볼 수 있습니다", "private": True}
    if r.status_code == 404:
        return {"error": "없는 영상이거나 지워졌습니다", "missing": True}
    if r.status_code >= 400:
        return {"error": f"유튜브 {r.status_code}"}
    d = r.json()
    return {"title": d.get("title"), "channel": d.get("author_name"), "thumb_url": d.get("thumbnail_url")}


# ---------------------------------------------------------------- Gemini (원래 API generateContent — 유튜브 주소를 직접 받음)

PAID_KEY_ENV = "GEMINI_PAID_API_KEY"   # v58: AI Studio 유료 키 (Google AI Pro 구독의 매달 $10 크레딧) — 우선 채널 영상·장표만


def _paid_key() -> Optional[str]:
    return (os.environ.get(PAID_KEY_ENV) or "").strip() or None


def paid_ok() -> tuple[bool, str]:
    """v58: 유료 키를 지금 써도 되나 (키가 있고, 끄지 않았고, 금액 상한 안)."""
    if not _paid_key():
        return False, f".env 에 {PAID_KEY_ENV} 가 없음"
    if (os.environ.get("YT_PAID_MODE") or "fallback").strip().lower() == "off":
        return False, "YT_PAID_MODE=off"
    from app.core import google_spend as GS
    return GS.allow("yt_paid")


def _key(paid: bool = False) -> Optional[str]:
    if paid:
        return _paid_key()
    try:
        from app.modules.chat import providers as P
        k = P.api_key("gemini")
        if k:
            return k
    except Exception:   # noqa: BLE001
        pass
    return (os.environ.get("GEMINI_API_KEY") or "").strip() or None


def ready() -> tuple[bool, str]:
    if not _key():
        return False, ".env 에 GEMINI_API_KEY 가 없습니다 (aistudio.google.com/apikey 에서 무료로 받음)"
    return True, ""


def _ranked() -> list[str]:
    """쓸 수 있는 Gemini 모델을 좋은 순서로: 무료 통로 설정(free_channels.gemini prefer 정규식 순서, 같은 칸 안에서는 판 숫자 큰 것) → 나머지.
    예: gemini-3.8-flash → 3.7 → 3.6 → 3.5 → 2.5-flash → gemini-flash-latest. 모델마다 무료 한도·붐비는 정도가 따로라, 하나가 바쁘면 다음 것."""
    from app.modules.reference import free_llm as FL
    c = FL.channels().get("gemini") or {}
    avoid = [a.lower() for a in c.get("avoid") or []]
    ids = [i for i in FL.models("gemini") if not any(a in i.lower() for a in avoid)]
    out: list[str] = []
    for pat in c.get("prefer") or []:
        out += [i for i in sorted((i for i in ids if re.search(pat, i, re.I)), key=FL._ver, reverse=True) if i not in out and "gemma" not in i]
    return out


def _ck(model: str, paid: bool = False) -> str:
    """쉬게 하는 표시의 이름 — v58: 유료 키는 한도가 따로라 'paid:' 를 붙여 무료 키와 따로 쉰다."""
    return f"paid:{model}" if paid else model


def _model(paid: bool = False) -> str:
    """가장 좋은 Gemini 모델 중 쉬지 않는 것. 모두 쉬면 '쉬는 중' (일꾼이 풀릴 때까지 기다림). 목록을 못 받으면 기본값.
    v58: 유료 키는 .env ORCHESTRA_YT_PAID_MODEL 이 있으면 그것을 먼저."""
    try:
        from app.modules.chat import models as M
        ranked = _ranked()
        pin = (os.environ.get("ORCHESTRA_YT_PAID_MODEL") or "").strip() if paid else ""
        if pin:
            ranked = [pin] + [x for x in ranked if x != pin]
        for mid in ranked:
            if not M.cooling(_ck(mid, paid)):
                return mid
        if ranked:
            raise YtError(f"Gemini{'(유료 키)' if paid else ''}({ranked[0]} 외 {len(ranked) - 1}개) 가 모두 잠시 쉬는 중입니다 — {M.cooling(_ck(ranked[0], paid))}")
    except YtError:
        raise
    except Exception:   # noqa: BLE001
        pass
    return os.environ.get("ORCHESTRA_YT_MODEL") or "gemini-flash-latest"


class _HttpErr(Exception):
    def __init__(self, status: int, msg: str):
        super().__init__(msg)
        self.status = status


def _post(model: str, body: dict, timeout: float, paid: bool = False) -> dict:
    import httpx
    url = f"{GEMINI_BASE}/models/{model}:generateContent"
    try:
        r = httpx.post(url, headers={"x-goog-api-key": _key(paid) or "", "Content-Type": "application/json"}, json=body,
                       timeout=httpx.Timeout(timeout, connect=20))
    except httpx.HTTPError as e:
        raise _HttpErr(0, f"Gemini 에 연결하지 못함: {type(e).__name__}: {e}") from None
    if r.status_code >= 400:
        try:
            j = r.json()
            j = j[0] if isinstance(j, list) and j else j
            msg = ((j or {}).get("error") or {}).get("message") or r.text
        except ValueError:
            msg = r.text
        raise _HttpErr(r.status_code, str(msg)[:1500])   # v56: 600 → 1500 (429 원문 뒤쪽의 'Quota exceeded for metric … limit …' 까지)
    return r.json()


def _text_of(resp: dict) -> tuple[str, dict]:
    cands = resp.get("candidates") or []
    if not cands:
        fb = (resp.get("promptFeedback") or {}).get("blockReason")
        raise YtError(f"Gemini 가 답하지 않았습니다{' — ' + fb if fb else ''}")
    c = cands[0]
    parts = (c.get("content") or {}).get("parts") or []
    text = "".join(p.get("text") or "" for p in parts if not p.get("thought"))
    if not text.strip():
        raise YtError(f"Gemini 답이 비었습니다 (끝난 이유 {c.get('finishReason')})")
    u = resp.get("usageMetadata") or {}
    return text, {"in": int(u.get("promptTokenCount") or 0), "out": int(u.get("candidatesTokenCount") or 0) + int(u.get("thoughtsTokenCount") or 0),
                  "finish": c.get("finishReason")}


def time_rule(published: Optional[str] = None) -> str:
    """v37 시점 규칙 (병철 2026-10-21 '제미나이가 며칠째 유튜브 영상을 잘못 읽는다'):
    Gemini 는 학습한 때의 세상에 멈춰 있어, 오늘 날짜를 주지 않으면 영상 속 2025~2026년의 실제 일을
    '미래 시점·가상 시나리오·별칭·오류'로 고쳐 적었다(연준 의장 워시를 '현직은 파월이라 오류', 스페이스X 2026년 3분기 실적을 '가상 자료',
    SNDK 를 '가상의 티커', 코스피 영상 전체를 '2026년 가상 시나리오'로). 모든 Gemini 요청 앞에 붙인다."""
    today = datetime.now().strftime("%Y-%m-%d")
    pub = f" 이 영상을 올린 날은 {str(published)[:10]}입니다." if published else ""
    return (f"[시점 규칙 — 가장 먼저 지킬 것] 오늘은 {today}(한국 시각)입니다.{pub} 당신이 학습한 지식은 오늘보다 1년 넘게 오래됐을 수 있습니다. "
            "그래서 영상·자료에 나오는 최근 사실 — 사람의 직함(예: 중앙은행 의장·장관·CEO)·선거 결과·회사의 상장·분사·티커·실적·인수합병·"
            "새 제품과 AI 모델 이름·2025~2026년의 날짜와 숫자 — 가 당신이 아는 것과 달라도 '틀렸다·오류·가상·미래 시점을 가정·별칭·코드명·존재하지 않음'이라고 "
            "하지 마세요. 오늘 이전의 날짜는 과거·현재입니다. 영상이 말한 것은 '영상의 주장'으로 그대로 옮기고, 확인이 필요하면 '영상 주장 — 따로 확인 필요'라고만 쓰세요. "
            "주의(caution)·반대 논리·사실 확인 칸에도 당신의 옛 지식으로 영상을 고치는 말을 쓰지 마세요 — 거기에는 광고·협찬·말하는 사람의 이해관계·과장·근거 없음·"
            "영상 안에서 스스로 밝힌 연출(예: '이건 AI 로 만든 영상입니다')만 씁니다.\n\n")


@contextmanager
def paid_lane(on: bool = True):
    """v58: 이 스레드의 Gemini 요청이 막히면 유료 키로 넘어가도 되는가 (우선 채널 영상 요약·장표 찾기·장표 읽기가 켬)."""
    before = getattr(_tl, "paid", False)
    _tl.paid = bool(on)
    try:
        yield
    finally:
        _tl.paid = before


def _paid_mode() -> Optional[str]:
    """None = 유료 키 안 씀 | 'fallback' = 무료 먼저, 한도·쉬는 중·바쁨이면 유료 | 'first' = 유료 먼저 (.env YT_PAID_MODE)."""
    if not getattr(_tl, "paid", False):
        return None
    mode = (os.environ.get("YT_PAID_MODE") or "fallback").strip().lower()
    if mode not in ("fallback", "first") or not paid_ok()[0]:
        return None
    return mode


def _paid_worth(msg: str) -> bool:
    return "한도에 걸렸" in msg or "쉬는 중" in msg or "바쁩니다" in msg or "exceeded your current quota" in msg.lower() or "세 번 물었지만" in msg


def gemini(parts: list[dict], *, json_mode: bool = True, max_tokens: int = 24000, low_res: bool = True,
           timeout: float = 900, model: Optional[str] = None, published: Optional[str] = None) -> tuple[Any, dict]:
    """Gemini 한 번 → (JSON 이면 dict, 아니면 글, {in, out, model}). v37: 맨 앞에 시점 규칙(오늘 날짜·영상 올린 날)을 늘 붙임.
    v58: 우선 채널 일(paid_lane)이면 무료 키가 막힐 때 유료 키(GEMINI_PAID_API_KEY)로 한 번 더 — 금액은 core/google_spend 장부, 상한을 넘으면 안 씀."""
    kw = dict(json_mode=json_mode, max_tokens=max_tokens, low_res=low_res, timeout=timeout, model=model, published=published)
    if getattr(_tl, "waterfall", False):   # v59: 우선 채널 영상 요약 = Vertex → 유료 키 → 무료 키
        return _waterfall(parts, **kw)
    mode = _paid_mode()
    if mode == "first":
        try:
            return _gemini_lane(parts, paid=True, **kw)
        except YtError as e:
            if not _paid_worth(str(e)):
                raise
    try:
        return _gemini_lane(parts, paid=False, **kw)
    except YtError as e:
        if mode == "fallback" and _paid_worth(str(e)) and paid_ok()[0]:
            try:
                return _gemini_lane(parts, paid=True, **kw)
            except YtError as e2:
                raise YtError(f"{e} / 유료 키로도 못 함: {str(e2)[:300]}") from None
        raise


# ---- v59 Step 2 워터폴 (우선 채널 영상 요약만): '돈 드는 순서'로 한 단계씩 — 앞 단계가 막히면 다음, 막힌 까닭은 health_log.
#   ① Vertex AI (ENABLE_VERTEX 켬 + google_spend.allow('vertex') — vertex.ready() 가 둘 다 봄, 모델 순서는 VERTEX_MODELS 그대로)
#   ② 유료 키 GEMINI_PAID_API_KEY (paid_ok() = 키 있음 · YT_PAID_MODE≠off · google_spend.allow('yt_paid'))
#   ③ 무료 키 (예전 길)
#   ④ 자막만 받아 무료 LLM 이 요약 — _process 가 ③까지 막히면 (textllm.summarize_subs)
WATERFALL_SRC = "youtube.waterfall"


@contextmanager
def waterfall_lane(on: bool = True):
    before = getattr(_tl, "waterfall", False)
    _tl.waterfall = bool(on)
    try:
        yield
    finally:
        _tl.waterfall = before


def _wf_log(level: str, reason: str, parts: list, step: str) -> None:
    try:
        from app.modules.evidence import store as E
        uri = next((p["file_data"]["file_uri"] for p in parts if isinstance(p, dict) and p.get("file_data")), None)
        E.log_health(WATERFALL_SRC, level, reason[:600], {"step": step, "video": uri}, run_id=(uri or "")[-11:] or None)
    except Exception:   # noqa: BLE001 — 로그 때문에 요약이 멈추면 안 됨
        pass


def _vertex_lane(parts: list[dict], *, json_mode: bool, max_tokens: int, low_res: bool, timeout: float,
                 model: Optional[str], published: Optional[str]) -> tuple[Any, dict]:
    """Vertex 로 영상 보기 — 금액은 vertex.generate 가 google_spend.add('vertex') 로 적음."""
    from app.modules.chat import vertex as V
    uri = next((p["file_data"]["file_uri"] for p in parts if isinstance(p, dict) and p.get("file_data")), "글")
    try:
        body, use = V.generate("", time_rule(published), parts=parts, max_tokens=max_tokens, json_mode=json_mode,
                               timeout=timeout, low_res=low_res, what=f"유튜브 {uri}"[:120])
    except V.VertexError as e:
        raise YtError(f"[Vertex] {e}") from None
    use = dict(use or {})
    use.setdefault("in", 0)
    use.setdefault("out", 0)
    use["vertex"] = True
    return body, use


def _waterfall(parts: list[dict], **kw) -> tuple[Any, dict]:
    from app.modules.chat import vertex as V
    try:
        ok, why = V.ready()
    except Exception as e:   # noqa: BLE001
        ok, why = False, f"Vertex 상태를 읽지 못함 ({type(e).__name__})"
    if ok:
        try:
            out = _vertex_lane(parts, **kw)
            _wf_log("info", f"Vertex 로 봄 ({out[1].get('model')})", parts, "vertex")
            return out
        except YtError as e:
            _wf_log("warn", f"Vertex 실패 → 유료 키: {e}", parts, "vertex")
    else:
        _wf_log("warn", f"Vertex 건너뜀: {why}", parts, "vertex")
    ok, why = paid_ok()
    if ok:
        try:
            out = _gemini_lane(parts, paid=True, **kw)
            _wf_log("info", f"유료 키로 봄 ({out[1].get('model')})", parts, "yt_paid")
            return out
        except YtError as e:
            _wf_log("warn", f"유료 키 실패 → 무료 키: {e}", parts, "yt_paid")
    else:
        _wf_log("warn", f"유료 키 건너뜀: {why}", parts, "yt_paid")
    try:
        out = _gemini_lane(parts, paid=False, **kw)
        _wf_log("info", f"무료 키로 봄 ({out[1].get('model')})", parts, "free")
        return out
    except YtError as e:
        _wf_log("warn", f"무료 키 실패 → 자막: {e}", parts, "free")
        raise


def _gemini_lane(parts: list[dict], *, paid: bool, json_mode: bool, max_tokens: int, low_res: bool,
                 timeout: float, model: Optional[str], published: Optional[str]) -> tuple[Any, dict]:
    if paid:
        if not _paid_key():
            raise YtError(f".env 에 {PAID_KEY_ENV} 가 없습니다")
    else:
        ok, why = ready()
        if not ok:
            raise YtError(why)
    parts = [{"text": time_rule(published)}] + list(parts)
    fixed = model is not None
    model = model or _model(paid)
    cfg: dict = {"maxOutputTokens": max_tokens, "temperature": 0.3}
    if json_mode:
        cfg["responseMimeType"] = "application/json"
    if low_res:
        cfg["mediaResolution"] = "MEDIA_RESOLUTION_LOW"
    body = {"contents": [{"role": "user", "parts": parts}], "generationConfig": cfg}
    for attempt in (1, 2, 3):
        try:
            resp = _post(model, body, timeout, paid)
            if not paid:
                _count_call(model)
            break
        except _HttpErr as e:
            low = str(e).lower()
            if e.status == 429:
                if not paid:
                    _count_call(model, hit=True)
                _log_429(("paid:" if paid else "") + model, str(e), parts)
            elif e.status == 0 and "timeout" in str(e).lower() and not paid:
                _count_call(model)   # v56: 응답을 기다리다 끊긴 요청도 Google 쪽 하루 한도에서는 한 번 — 예전엔 안 세서 남은 몫을 많게 봤음
            if "mediaResolution" in cfg and e.status == 400 and "mediaresolution" in low.replace("_", ""):
                cfg.pop("mediaResolution", None)        # 그 모델이 낮은 화질 설정을 모르면 빼고 다시
                continue
            if e.status == 404 and ("no longer available" in low or "not found" in low):
                _gone(_ck(model, paid))          # v32.8: 없어진 모델(2.5-flash 404) — 하루 동안 고르지 않음
            elif e.status == 429 or e.status >= 500:   # 너무 긴 영상(400) 등은 모델 탓이 아니라 쉬게 하지 않음
                _cool(_ck(model, paid), e)
            if not fixed and attempt < 3 and (e.status in (404, 429) or e.status >= 500):   # v47: 한도(429)에 걸린 모델도 쉬게 하고 다음 모델로 (모델마다 무료 한도가 따로)
                try:                  # v32.8: 바쁨·없어진 모델이면 실패로 끝내지 말고 다음 모델로 한 번 더 (예전엔 3.8 이 바쁘면 2.5 로 가서 404)
                    nxt = _model(paid)
                except YtError:
                    nxt = None
                if nxt and nxt != model:
                    model = nxt
                    continue
            raise YtError(("[유료 키] " if paid else "") + _friendly(e)) from None
    else:
        raise YtError("Gemini 에 세 번 물었지만 답을 받지 못했습니다 — 조금 뒤 다시 합니다")
    text, use = _text_of(resp)
    use["model"] = model
    if paid:
        from app.core import google_spend as GS
        use["paid_usd"] = GS.add("yt_paid", model, use.get("in", 0), use.get("out", 0),
                                 next((p["file_data"]["file_uri"] for p in parts if isinstance(p, dict) and p.get("file_data")), "글·그림"))
        use["paid"] = True
    if not json_mode:
        return text.strip(), use
    try:
        from app.modules.reference import free_llm as FL
        return FL._json_from(text), use
    except ValueError:
        if use.get("finish") == "MAX_TOKENS":
            raise YtError("Gemini 답이 너무 길어 중간에 끊겼습니다 — 다시 요약하면 짧게 시도합니다") from None
        raise YtError("Gemini 답이 JSON 모양이 아닙니다") from None


def _friendly(e: "_HttpErr") -> str:
    s, m = e.status, str(e)
    low = m.lower()
    if s == 429:
        q = quota_of(m)
        return ("Gemini 무료 한도에 걸렸습니다" + (f" [{q}]" if q else "(분당 요청 또는 하루 유튜브 8시간)") + " — 조금 뒤 다시 합니다. 원문: " + m[:160])
    if s in (500, 502, 503, 504):
        return "Gemini 가 지금 바쁩니다 — 조금 뒤 다시 합니다. 원문: " + m[:160]
    if s in (401, 403) and ("api key" in low or "permission" in low):
        return "Gemini 키가 틀렸거나 권한이 없습니다 (.env GEMINI_API_KEY)"
    if s == 400 and ("private" in low or "unavailable" in low or "not supported" in low and "video" in low):
        return "이 영상은 Gemini 가 볼 수 없습니다(비공개·일부 공개·연령 제한·지역 제한일 수 있음). 원문: " + m[:160]
    return f"Gemini 오류 {s}: {m[:300]}"


_QUOTA = re.compile(r"metric:\s*([\w./-]+)[^\n]*?limit:\s*(\d+)([^\n]*)", re.I)


def quota_of(msg: str) -> str:
    """v56: 429 원문에서 걸린 한도 이름·값 → '분당 입력 토큰 250000' 같은 짧은 말 (모르면 빈 문자열)."""
    out = []
    for metric, lim, rest in _QUOTA.findall(msg or ""):
        low = metric.lower() + " " + rest.lower().replace(" ", "_")   # 2026-11-19 실제: metric 이름엔 없고 description 에 'requests per day' 가 있음
        kind = ("분당 입력 토큰" if "token" in low else "하루 요청" if "per_day" in low or "perday" in low else
                "분당 요청" if "request" in low else metric.rsplit("/", 1)[-1])
        if "per_day" in low and "token" in low:
            kind = "하루 입력 토큰"
        out.append(f"{kind} {lim}")
    return " · ".join(dict.fromkeys(out))


def _log_429(model: str, msg: str, parts: list) -> None:
    """v56 (병철 2026-11-19 '이번에는 왜 생방송이 안 들어온 거야?'): 거절 원문을 잘라 버려 어느 한도에 걸렸는지 몰랐다 — 최근 30건을 yt_meta 'gemini_429' 에."""
    try:
        vid = next((p["file_data"]["file_uri"] for p in parts if isinstance(p, dict) and p.get("file_data")), None)
        span = next((p.get("video_metadata") for p in parts if isinstance(p, dict) and p.get("video_metadata")), None)
        log = (_meta_get("gemini_429") or [])[-29:]
        log.append({"at": _now(), "model": model, "video": vid, "span": span, "quota": quota_of(msg), "msg": msg[:1500]})
        _meta_set("gemini_429", log)
    except Exception:   # noqa: BLE001
        pass


def _gone(model: str) -> None:
    try:
        from app.modules.chat import models as M
        M.cool(model, 24 * 3600, "없어진 모델(404)")
    except Exception:   # noqa: BLE001
        pass


def _cool(model: str, e: "_HttpErr") -> None:
    try:
        from app.modules.chat import models as M, providers as P
        sw = P.switch_reason(e.status, str(e))
        if sw:
            M.cool(model, min(sw[1], 15 * 60) if e.status != 429 else sw[1], sw[0])
    except Exception:   # noqa: BLE001
        pass


def _rest_left() -> float:
    """쉬는 Gemini 모델 가운데 가장 먼저 풀리는 것까지 남은 초.
    v35.3: 예전엔 '가장 긴 것'이라, 없어진 모델(2.5-flash 404 → 하루 쉼)이 섞이면 잠깐 바쁜 것뿐인데도 모든 일이 하루 뒤로 밀렸다
    (2026-10-20 실제: 장표 14개·렌즈 10개가 12~24시간 뒤로). 하나라도 풀리면 다시 할 수 있으므로 가장 짧은 것."""
    try:
        from app.modules.chat import models as M
        now = time.monotonic()
        left = [v[0] - now for k, v in M._COOL.items() if "gemini" in k and v[0] > now]
        return min(left) if left else 0
    except Exception:   # noqa: BLE001
        return 0


def revive_long_rests() -> int:
    """서버를 켤 때: '쉬는 중'으로 1시간 넘게 밀려 있던 일(영상·렌즈·장표)을 10분 뒤로 당김 (v35.3 — 위 _rest_left 버그로 밀린 것).
    쉼 표시는 프로세스 메모리에만 있어 다시 켜면 사라지므로, 진짜 하루 한도(quota)면 그때 다시 1시간씩 밀린다."""
    soon = (datetime.now() + timedelta(minutes=10)).strftime("%Y-%m-%d %H:%M:%S")
    far = (datetime.now() + timedelta(hours=1)).strftime("%Y-%m-%d %H:%M:%S")
    n = 0
    c = _conn()
    try:
        tabs = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        with c:
            for t in ("yt_notes", "yt_lenses", "yt_charts", "yt_chart_scans"):
                if t in tabs:
                    n += c.execute(f"UPDATE {t} SET next_try = ? WHERE state = '대기' AND next_try > ? AND error LIKE '%쉬는 중%'",
                                   (soon, far)).rowcount
    finally:
        c.close()
    return n


def _resting(msg: str) -> bool:
    """시도 횟수로 세지 않을 오류: 모델이 잠시 쉬는 중 / 무료 하루 한도(quota — 미국 서부 자정에 풀림, 한국 오후 4~5시)."""
    return "쉬는 중" in msg or "exceeded your current quota" in msg.lower()


def revive_offline_waits() -> int:
    """v53: 인터넷이 끊겨 '대기'·'실패'로 밀린 영상(3시간 뒤 · 횟수 소진) → 횟수를 돌려주고 바로 다시. 서버가 켜질 때 한 번."""
    from app.core import net
    c = _conn()
    try:
        rows = c.execute("SELECT id, error FROM yt_notes WHERE state IN ('대기', '실패') AND error IS NOT NULL").fetchall()
        ids = [r[0] for r in rows if net.is_offline_error(r[1])]
        with c:
            for i in ids:
                c.execute("UPDATE yt_notes SET state = '대기', tries = 0, next_try = NULL WHERE id = ?", (i,))
        return len(ids)
    finally:
        c.close()


def revive_quota_failures() -> int:
    """v29.3: 예전엔 무료 하루 한도(quota)도 3번 만에 '실패'로 끝냈음 → 다시 '대기'로 (한도가 풀리면 처리)."""
    c = _conn()
    try:
        with c:
            return c.execute("UPDATE yt_notes SET state = '대기', tries = 0, next_try = NULL WHERE state = '실패' AND "
                             "(error LIKE '%exceeded your current quota%' OR error LIKE '%한도에 걸렸습니다%')").rowcount
    finally:
        c.close()


def retry_plan(msg: str, tries_before: int) -> tuple[str, int, int, str]:
    """실패 뒤 어떻게 할까 → (상태, 시도 횟수, 기다릴 초, 화면 글). 영상·렌즈가 같이 씀 (v29.6).
    쉬는 중·하루 한도 = 횟수로 안 셈 · 곧 풀릴 오류 = 10분 간격 MAX_TRIES 번 → 그 뒤 3시간 간격 LATE_ROUNDS 번 ·
    비공개·없는 영상·키 문제 = 바로 실패 · 그 밖의 오류(답 모양 등)도 3시간 간격으로 (갓 올라온 영상이면 풀릴 수 있음)."""
    if _resting(msg):
        wait = 3600 if "quota" in msg.lower() else max(RETRY_MIN * 60, int(_rest_left()))
        return "대기", tries_before, wait, msg
    from app.core import net
    if net.is_offline_error(msg):   # v53: 인터넷이 끊겨서 생긴 실패 — 횟수로 세지 않고 10분 뒤 다시 (핫스팟이 끊길 때마다 3시간씩 밀리던 것)
        return "대기", tries_before, RETRY_MIN * 60, f"인터넷 연결이 끊겨 {RETRY_MIN}분 뒤 다시 — {msg}"
    tries = tries_before + 1
    if any(k in msg for k in _FINAL):
        return "실패", tries, 0, msg
    if _retryable(msg) and tries < MAX_TRIES:
        return "대기", tries, RETRY_MIN * 60, msg
    if tries < MAX_TRIES + LATE_ROUNDS:
        left = MAX_TRIES + LATE_ROUNDS - tries
        return "대기", tries, LATE_H * 3600, f"{LATE_H}시간 뒤 다시 시도 (남은 {left}번) — {msg}"
    return "실패", tries, 0, msg


def _retryable(msg: str) -> bool:
    return any(k in msg for k in ("한도에 걸렸", "바쁩니다", "연결하지 못함", "쉬는 중", "끊겼습니다"))


_TOO_LONG = re.compile(r"input token count[^0-9]*(\d+)[^0-9]+(?:maximum|exceeds)[^0-9]*(\d+)?", re.I)


def _too_long(msg: str) -> Optional[int]:
    """'입력 토큰이 너무 많음' 오류면 대략의 영상 길이(초)."""
    low = msg.lower()
    if "token" not in low or not any(k in low for k in ("exceed", "too long", "too many", "maximum")):
        return None
    m = _TOO_LONG.search(msg)
    n = int(m.group(1)) if m else 0
    return int(n / 100) if n else 4 * 3600


# ---------------------------------------------------------------- 요약 만들기

def _prompt(area: str, note: Optional[str], meta: dict, part: Optional[tuple[int, int]] = None) -> str:
    who = f"제목: {meta.get('title') or '?'} / 채널: {meta.get('channel') or '?'}" + (f" / 올린 날: {str(meta['published'])[:10]}" if meta.get("published") else "")
    seg = f"\n이번에는 영상의 {_hms(part[0])}~{_hms(part[1])} 구간만 봅니다(타임스탬프는 영상 전체 기준으로)." if part else ""
    want = [a for a in (area if isinstance(area, list) else [area]) if a in AREA_HINT]
    if meta.get("live"):
        seg += ("\n이 영상은 생방송 다시보기(풀버전)입니다 — 시작 전 대기·잡담·광고·채팅 읽기 시간은 건너뛰고, 내용이 있는 구간을 촘촘히"
                "(30분마다 적어도 2~3개) sections 로. 방송 중 화면에 띄운 차트·표의 숫자도 numbers 에.")
    return ("당신은 병철(응용통계학과, 보험 계리·상품개발 지망, 개념을 먼저 자세히 풀고 논리 순서대로 큰 그림으로 설명하는 것을 좋아함)을 위해 "
            "이 유튜브 영상을 보고 정리합니다. 영상 화면의 글자·표·그래프도 함께 읽으세요. 지어내지 말고 영상에 나온 것만, 모르면 모른다고. "
            "말하는 사람이 '사라/팔라'고 해도 그 말은 영상의 주장으로만 옮기세요.\n"
            f"{who}{seg}\n{AREAS_RULE}\n"
            + (f"병철이 특히 이 분야로 보고 싶어 합니다: {', '.join(want)} — 그 분야 대목을 빠짐없이.\n" if want else "")
            + (f"병철 메모(특히 볼 것): {note}\n" if note else "") + OUT_SHAPE)


def _hms(s: int) -> str:
    s = int(s)
    return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60}:{s % 60:02d}"


def _video_part(vid: str, start: Optional[int] = None, end: Optional[int] = None) -> dict:
    p: dict = {"file_data": {"file_uri": watch_url(vid)}}
    if start is not None:
        p["video_metadata"] = {"start_offset": f"{int(start)}s", "end_offset": f"{int(end)}s"}
    return p


PIECE_S = 30 * 60          # v56: 한도에 걸린 긴 방송은 30분씩 (한 번에 보내는 토큰을 1/4 로)
SPLIT_OVER_S = 40 * 60     #      이보다 긴 영상만 나눔
PIECE_GAP_S = 65           #      조각 사이 쉼 — 분당 한도가 풀리게


def _tpm_like(msg: str) -> bool:
    """한 번에 너무 많이 보내서 걸린 한도인가 (분당 입력 토큰) — '하루 요청 수'면 나눠 봐야 요청만 늘어 소용없음."""
    if "한도에 걸렸" not in msg:
        return False
    m = re.search(r"한도에 걸렸습니다 \[([^\]]+)\]", msg)   # _friendly 가 붙인 한도 이름
    q = m.group(1) if m else quota_of(msg)
    return not q or ("토큰" in q and "하루" not in q)


def _pieces(vid: str, area, note: Optional[str], meta: dict, secs: int) -> tuple[dict, dict]:
    """v56: 긴 방송을 PIECE_S 씩 보고 합침. 끝낸 조각은 yt_meta 'pieces:<vid>' 에 남겨, 중간에 한도에 걸려도 다음 시도는 남은 조각부터."""
    key = f"pieces:{vid}"
    done = _meta_get(key) or {}
    n = min(8, max(2, -(-secs // PIECE_S)))
    tin, tout, model, first = 0, 0, None, True
    for i in range(n):
        if str(i) in done:
            continue
        if not first:
            time.sleep(PIECE_GAP_S)
        first = False
        a, b = i * PIECE_S, min((i + 1) * PIECE_S, secs + 60)
        d, use = gemini([_video_part(vid, a, b), {"text": _prompt(area, note, meta, (a, min(b, secs)))}], published=meta.get("published"))
        done[str(i)] = _clean(d)
        _meta_set(key, done)
        tin += use["in"]; tout += use["out"]; model = use["model"]
    parts = [done[str(i)] for i in range(n) if str(i) in done]
    merged, use = gemini([{"text": f"아래는 한 유튜브 영상을 {PIECE_S // 60}분씩 나눠 정리한 JSON 들입니다. 겹치는 것을 합쳐 영상 전체 하나로 다시 정리하세요. "
                                   "sections 는 모두 이어 붙이고(시각 순서), summary·one_line·concepts·areas 는 전체 기준으로 새로.\n"
                                   + _prompt(area, note, meta) + "\n\n" + json.dumps(parts, ensure_ascii=False)[:400000]}], low_res=False)
    _meta_set(key, None)
    return _clean(merged), {"in": tin + use["in"], "out": tout + use["out"], "model": model or use["model"], "chunks": len(parts)}


def summarize(vid: str, area, note: Optional[str], meta: dict) -> tuple[dict, dict]:
    """→ (요약 dict, {in, out, model, chunks}). meta.secs(영상 길이)가 LONG_S 보다 길면 처음부터 1시간씩 나눠 봄.
    v56: 40분 넘는 영상이 한 번에 보내다 '분당 입력 토큰' 한도에 걸리면(위폴 2시간 생방송 ≈ 60만 토큰) 30분씩 나눠 봄 — 한 번 걸린 영상은 다음 시도부터 바로 나눔."""
    secs = int(meta.get("secs") or 0)
    if secs > SPLIT_OVER_S and (_meta_get(f"pieces:{vid}") is not None):
        return _pieces(vid, area, note, meta, secs)
    if secs <= LONG_S:
        try:
            d, use = gemini([_video_part(vid), {"text": _prompt(area, note, meta)}], published=meta.get("published"))
            use["chunks"] = 1
            return _clean(d), use
        except YtError as e:
            if secs > SPLIT_OVER_S and _tpm_like(str(e)):
                _meta_set(f"pieces:{vid}", {})       # 다음 시도부터 바로 나눠 봄
                return _pieces(vid, area, note, meta, secs)
            secs = _too_long(str(e))
            if not secs:
                raise
    # 너무 긴 영상: 1시간씩 잘라 보고 합침
    n = min(MAX_CHUNKS, max(2, -(-secs // CHUNK_S)))
    parts, tin, tout, model = [], 0, 0, None
    for i in range(n):
        a, b = i * CHUNK_S, (i + 1) * CHUNK_S
        try:
            d, use = gemini([_video_part(vid, a, min(b, secs + 60)), {"text": _prompt(area, note, meta, (a, min(b, secs)))}], published=meta.get("published"))
        except YtError as e:
            if parts and ("offset" in str(e).lower() or "invalid" in str(e).lower()):
                break            # 영상이 끝났음
            raise
        parts.append(_clean(d))
        tin += use["in"]; tout += use["out"]; model = use["model"]
        if not d.get("sections"):
            break
        time.sleep(3)
    merged, use = gemini([{"text": "아래는 한 유튜브 영상을 1시간씩 나눠 정리한 JSON 들입니다. 겹치는 것을 합쳐 영상 전체 하나로 다시 정리하세요. "
                                   "sections 는 모두 이어 붙이고(시각 순서), summary·one_line·concepts·areas 는 전체 기준으로 새로.\n"
                                   + _prompt(area, note, meta) + "\n\n" + json.dumps(parts, ensure_ascii=False)[:400000]}],
                         low_res=False)
    return _clean(merged), {"in": tin + use["in"], "out": tout + use["out"], "model": model or use["model"], "chunks": len(parts)}


def _areas(a: Any) -> dict:
    """{'금융': {'score': 0.9, 'why', 'focus'}, …} 모양으로 다듬기 (숫자만 와도 받음)."""
    out = {}
    if not isinstance(a, dict):
        return out
    for k, v in a.items():
        if k not in AREA_HINT:
            continue
        if isinstance(v, (int, float, str)):
            v = {"score": v}
        if not isinstance(v, dict):
            continue
        try:
            sc = max(0.0, min(float(v.get("score")), 1.0))
        except (TypeError, ValueError):
            continue
        out[k] = {"score": round(sc, 2), "why": str(v.get("why") or "")[:300], "focus": str(v.get("focus") or "")[:500]}
    return out


def video_info(vid: str) -> dict:
    """영상 페이지에서 길이·생방송 여부·올린 날 (키 없음). 못 읽으면 빈 dict — 요약은 그래도 진행.
    2026-10-12 실제 페이지로 확인: "lengthSeconds" · "isLiveContent"(생방송이었던 영상) · "isLiveNow"(지금 방송 중) · "isUpcoming"(예정) · "publishDate"."""
    import httpx
    try:
        r = httpx.get(watch_url(vid), headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) orchestra/1.0",
                                               "Accept-Language": "ko-KR,ko;q=0.9", "Cookie": "CONSENT=YES+1; SOCS=CAI"}, timeout=20, follow_redirects=True)
        h = r.text if r.status_code < 400 else ""
    except httpx.HTTPError:
        return {}
    if not h:
        return {}

    def g(pat: str) -> Optional[str]:
        m = re.search(pat, h)
        return m.group(1) if m else None
    secs = g(r'"lengthSeconds":"(\d+)"')
    out = {"secs": int(secs) if secs else None, "live": g(r'"isLiveContent":(true|false)') == "true",
           "live_now": g(r'"isLiveNow":(true|false)') == "true", "upcoming": g(r'"isUpcoming":(true|false)') == "true",
           "published": g(r'"publishDate":"([^"]+)"')}
    if out["live_now"] or out["upcoming"] or not out["secs"]:
        out["secs"] = None              # 생방송 중엔 길이가 0
    return out


def _clean(d: Any) -> dict:
    if not isinstance(d, dict):
        raise YtError("Gemini 답이 예상한 모양이 아닙니다")
    lst = lambda k: [x for x in (d.get(k) or []) if x] if isinstance(d.get(k), list) else []   # noqa: E731
    out = {k: lst(k) for k in ("concepts", "sections", "claims", "numbers", "questions")}
    out["tickers"] = sorted({str(t).strip().upper() for t in lst("tickers") if str(t).strip()})[:30]
    out["tags"] = [str(t).strip() for t in lst("tags") if str(t).strip()][:12]
    out["extra"] = d.get("extra") if isinstance(d.get("extra"), dict) else {}
    out["areas"] = _areas(d.get("areas"))
    if isinstance(d.get("charts"), list):   # v35 장표 시각 (charts.py 가 그림을 받아 읽음) — 칸이 없던 예전 요약과 구별하려고 빈 목록도 남김
        out["charts"] = [x for x in d["charts"] if isinstance(x, dict) and x.get("t")][:30]
    for k in ("title_ko", "speaker", "one_line", "summary", "caution"):
        out[k] = str(d.get(k) or "").strip()
    try:
        out["duration_min"] = float(d.get("duration_min")) if d.get("duration_min") not in (None, "") else None
    except (TypeError, ValueError):
        out["duration_min"] = None
    if not out["summary"]:
        raise YtError("Gemini 답에 요약이 없습니다")
    return out


# ---------------------------------------------------------------- 넣기 · 처리 · 읽기

def add(url: str, area: str, note: Optional[str] = None, created_by: str = "byeong", redo: bool = False,
        channel_ref: Optional[int] = None) -> dict:
    """대기열에 넣음. area = '자동'(Gemini 가 분야마다 관련도) 또는 분야 하나(그 분야 렌즈는 꼭 만듦).
    같은 영상이 이미 있으면 새로 보지 않고, 고른 분야 렌즈만 더함(redo 면 다시 봄)."""
    area = area or AUTO
    if area not in AREAS and area != AUTO:
        raise YtError(f"분야는 {[AUTO] + AREAS} 중 하나")
    vid = video_id(url)
    from app.modules.youtube import lenses as L
    L._conn()   # want 칸 마련
    have = _q("SELECT * FROM yt_notes WHERE video_id = ? ORDER BY (state = '완료') DESC, id LIMIT 1", (vid,))
    if have:
        h = have[0]
        if area != AUTO:
            L.add_want(h["id"], area)
            if h["state"] == "완료" and not redo:
                L.ensure(h["id"], area)
        if redo or h["state"] == "실패":
            _x("UPDATE yt_notes SET state = '대기', error = NULL, tries = 0, next_try = NULL, note = COALESCE(?, note), updated_at = ? WHERE id = ?",
               (note or None, _now(), h["id"]))
        elif note and note != h.get("note"):
            _x("UPDATE yt_notes SET note = ?, updated_at = ? WHERE id = ?", (note, _now(), h["id"]))
        return {**get(h["id"], full=False), "existed": True}
    nid = _x("INSERT INTO yt_notes (video_id, url, area, note, created_by, channel_ref, want) VALUES (?, ?, ?, ?, ?, ?, ?)",
             (vid, watch_url(vid), area, (note or "").strip() or None, created_by, channel_ref,
              json.dumps([area], ensure_ascii=False) if area != AUTO else None))
    return {**get(nid, full=False), "existed": False}


def _secs_of(t: Any) -> Optional[int]:
    """'mm:ss' · 'h:mm:ss' · 숫자(초) → 초."""
    if isinstance(t, (int, float)):
        return int(t)
    m = re.match(r"^\s*(\d+):(\d{1,2})(?::(\d{1,2}))?", str(t or ""))
    if not m:
        return None
    a, b, c3 = int(m.group(1)), int(m.group(2)), m.group(3)
    return a * 3600 + b * 60 + int(c3) if c3 is not None else a * 60 + b


def coverage(d: dict, secs: Optional[float]) -> Optional[float]:
    """요약의 구간이 영상 길이를 얼마나 덮나 (0~1). 마지막 구간 시작 + 구간 평균 길이 ≈ 덮은 끝.
    길이를 모르거나 짧은 영상이면 None (따지지 않음)."""
    if not secs or secs < COVER_FROM_MIN * 60:
        return None
    ts = sorted(t for t in (_secs_of((x or {}).get("t")) for x in (d.get("sections") or []) if isinstance(x, dict)) if t is not None)
    if not ts:
        return 0.0
    gap = (ts[-1] - ts[0]) / (len(ts) - 1) if len(ts) > 1 else 0
    return round(min(1.0, (ts[-1] + gap) / secs), 3)


def _late(when_h: float = LATE_H) -> str:
    return (datetime.now() + timedelta(hours=when_h)).strftime("%Y-%m-%d %H:%M:%S")


def claim_recheck() -> Optional[dict]:
    """v29.6: 덜 된 요약 중 다시 볼 때가 된 것 하나 (상태는 '완료' 그대로 — 화면엔 지금 요약이 계속 보임)."""
    c = _conn()
    try:
        with c:
            if hold_others():   # v47: 아침 우선 채널 차례·몫을 지키는 동안은 다시 보기를 미룸
                return None
            rows = c.execute("SELECT * FROM yt_notes WHERE state = '완료' AND recheck_at IS NOT NULL AND recheck_at <= ? ORDER BY recheck_at LIMIT 20",
                             (_now(),)).fetchall()
            sh = share_used()
            r = next((x for x in rows if _share_ok(x["area"], {share_area(y["area"], y["channel_ref"]) for y in rows}, x["channel_ref"], sh)), None)   # 하루 몫 안에서만
            if not r:
                return None
            c.execute("UPDATE yt_notes SET recheck_at = NULL, rechecks = rechecks + 1, updated_at = ? WHERE id = ?", (_now(), r["id"]))
            out = dict(r)
            out["rechecks"] = int(out.get("rechecks") or 0) + 1
            out["recheck"] = True
            return out
    finally:
        c.close()


def recheck_backfill(days: int = 3) -> int:
    """서버가 켜질 때: 최근 완료 영상 중 덮은 정도를 아직 안 잰 것을 재고, 덜 됐으면 다시 볼 때를 잡음 (이미 3시간 지났으면 곧바로)."""
    n = 0
    for r in _q("SELECT id, data, duration_min, done_at, rechecks FROM yt_notes WHERE state = '완료' AND coverage IS NULL AND recheck_at IS NULL "
                "AND done_at >= datetime('now', 'localtime', ?)", (f"-{days} days",)):
        try:
            d = json.loads(r["data"] or "{}")
        except ValueError:
            continue
        cov = coverage(d, (r["duration_min"] or 0) * 60)
        if cov is not None and cov < COVER_MIN and int(r["rechecks"] or 0) < RECHECK_MAX:
            base = datetime.strptime(r["done_at"], "%Y-%m-%d %H:%M:%S") if r.get("done_at") else datetime.now()
            at = max(base + timedelta(hours=LATE_H), datetime.now())
            _x("UPDATE yt_notes SET coverage = ?, recheck_at = ? WHERE id = ?", (cov, at.strftime("%Y-%m-%d %H:%M:%S"), r["id"]))
            n += 1
        else:
            _x("UPDATE yt_notes SET coverage = ? WHERE id = ?", (cov if cov is not None else -1, r["id"]))
    return n


def revive_late_failures() -> int:
    """v29.6: 예전 규칙으로 3번 만에 '실패'가 된 영상(비공개·없는 영상·키 문제 제외) → 3시간 간격 다시 시도 대기열로."""
    rows = _q("SELECT id, error, tries FROM yt_notes WHERE state = '실패'")
    n = 0
    for r in rows:
        msg = r.get("error") or ""
        if any(k in msg for k in _FINAL) or int(r.get("tries") or 0) >= MAX_TRIES + LATE_ROUNDS:
            continue
        _x("UPDATE yt_notes SET state = '대기', next_try = ? WHERE id = ?", (_now(), r["id"]))
        n += 1
    return n


# ---- v47 우선 채널 (병철 2026-11-13 '무료 LLM 을 1. wepoll 2. 김단테 3. 모건스탠리 로 우선순위를 배정하고,
#      꼭 아침 7시 부근에 하는 wepoll 생방송이 그 당일 조간에 정리돼 있으면 좋겠어')
# 낱말: 우선 채널 = 영상 대기열에서 늘 먼저 보는 구독 채널(순서대로). 맨 앞 채널(위폴)의 '아침 생방송'은 조간 신문이 기다린다.
# - 순서: yt_meta 'priority' [{name, match(채널 제목·주소에 대는 정규식)}] — 없으면 PRIORITY_DEFAULT. 구독(yt_channels)의 제목·핸들·주소에 맞는 것이 그 순위.
# - 아침 길 비우기: 한국 시각 MORNING_LANE(5~11시) 동안 맨 앞 채널의 오늘 생방송 요약이 끝날 때까지, 우선 채널이 아닌 영상·다시 보기·장표 찾기·장표 읽기는 쉰다
#   (Gemini 무료 한도는 분당 요청 수 + 모델마다 하루 요청 수 + 하루 영상 8시간 — 아침에 한도가 비어 있어야 갓 끝난 생방송을 바로 본다).
#   9시 30분까지 생방송도 대기 영상도 안 보이면(방송 없는 날) 길을 푼다.
# - 저녁부터 남겨 두기: Gemini 하루 한도는 미국 서부 자정(한국 16~17시)에 풀린다. 그 뒤 우선 채널이 아닌 일이 RESERVE_MIN 분을 남기고 다 쓰면 다음 날 아침까지 쉰다.
PRIORITY_KEY = "priority"
PRIORITY_DEFAULT = [{"name": "위폴", "match": r"wepoll|위폴"}, {"name": "김단테", "match": r"김단테|내일은\s*투자왕"}, {"name": "모건스탠리", "match": r"morgan\s*stanley"},
                    {"name": "골드만삭스", "match": r"goldman\s*sachs|골드만"}]   # v55 병철 '골드만삭스·김단테 같은 다른 경제채널도 신문에'
MORNING_LANE = (5, 11)
LANE_GIVE_UP = 9.5         # 이 시각까지 맨 앞 채널의 생방송·대기 영상이 안 보이면 길을 푼다
RESERVE_MIN = 150
# 남겨 두기는 '요청 수'로도 센다 — 2026-11-13 확인: 한도가 풀린 직후(17시) 장표 읽기 14번이 Gemini 모델 4개를 돌려 쓰고, 다음 날 05:49 김단테·12:21 위폴이 모두 한도에 막힘
# (무료 한도는 모델마다 하루 요청 수가 따로 있고 작다. 자막 경로는 유튜브가 이 컴퓨터 주소를 막아 못 씀 → Gemini 가 못 보면 요약이 없다).
# 한도가 풀린 뒤부터 다음 날 아침 맨 앞 채널 방송이 끝날 때까지, 우선 채널이 아닌 Gemini 요청(장표·다시 보기·다른 영상·글 정리 대타)은 OTHERS_CALLS_CAP 번까지만.
OTHERS_CALLS_CAP = int(os.environ.get("ORCHESTRA_YT_OTHERS_CALLS") or 18)   # v56: 20 → 18 — 2026-11-19 실제 한도는 모델마다 하루 20번인데 3.7·latest 는 3.8 몫, 3.5 는 3.6 몫으로 세어 하루 ≈ 40번
CALLS_KEY = "gemini_calls"
_tl = threading.local()    # 지금 이 스레드가 우선 채널 영상을 보는 중인가 (process 가 켬)
PRIORITY_RETRY_S = 600     # 우선 채널 영상이 한도에 막히면 1시간이 아니라 10분 뒤 다시 (다른 Gemini 모델이 비어 있을 수 있음)
NO_RANK = 99


GOLDMAN = {"name": "골드만삭스", "match": r"goldman\s*sachs|골드만"}
GOLDMAN_FLAG = "prio_goldman_v59"


def priority() -> list[dict]:
    p = _meta_get(PRIORITY_KEY)
    if isinstance(p, list) and p and all(isinstance(x, dict) and x.get("match") for x in p):
        out = [{"name": str(x.get("name") or x["match"]), "match": str(x["match"])} for x in p]
        return ensure_goldman(out)
    return [dict(x) for x in PRIORITY_DEFAULT]


def ensure_goldman(items: list[dict]) -> list[dict]:
    """v59: 저장된 우선 채널 목록에 골드만삭스(이미 구독)가 없으면 맨 뒤에 한 번 더함. 한 번만(yt_meta 표시) — 병철이 뒤에 빼면 그대로 둠."""
    def hit(x: dict) -> bool:
        try:
            return bool(re.search(x["match"], "Goldman Sachs 골드만삭스 @GoldmanSachs", re.I))
        except re.error:
            return False
    if any(hit(x) for x in items):
        return items
    try:
        if _meta_get(GOLDMAN_FLAG):
            return items
        items = items + [dict(GOLDMAN)]
        _meta_set(PRIORITY_KEY, items)
        _meta_set(GOLDMAN_FLAG, _now())
    except Exception:   # noqa: BLE001 — 저장이 막혀도 이번 목록엔 넣음
        items = items + [dict(GOLDMAN)]
    return items


def set_priority(items: list[dict]) -> list[dict]:
    out = []
    for x in items or []:
        m = str((x or {}).get("match") or "").strip()
        if not m:
            continue
        try:
            re.compile(m)
        except re.error:
            raise YtError(f"우선 채널 '{m}' 은 정규식으로 읽을 수 없습니다")
        out.append({"name": str(x.get("name") or m).strip()[:40], "match": m[:120]})
    _meta_set(PRIORITY_KEY, out)
    return priority()


def prio_map() -> dict:
    """{구독 번호(channel_ref): 순위 0부터}. 우선 채널이 아닌 구독은 없음."""
    try:
        chans = _q("SELECT id, title, handle, url FROM yt_channels")
    except Exception:   # noqa: BLE001 — 구독 표가 아직 없음
        return {}
    out = {}
    for rank, p in enumerate(priority()):
        for c in chans:
            hay = " ".join(str(c.get(k) or "") for k in ("title", "handle", "url"))
            if c["id"] not in out and re.search(p["match"], hay, re.I):
                out[c["id"]] = rank
    return out


def prio_rank(channel_ref, pm: Optional[dict] = None) -> int:
    if channel_ref is None:
        return NO_RANK
    return (pm if pm is not None else prio_map()).get(channel_ref, NO_RANK)


def _count_call(model: str, hit: bool = False) -> None:
    """Gemini 요청 한 번을 적는다 (하루 한도가 풀린 뒤부터 다시 셈). hit = 한도(429)에 걸린 요청."""
    try:
        since = _reset_local().strftime("%Y-%m-%d %H")
        c = _meta_get(CALLS_KEY)
        if not isinstance(c, dict) or c.get("since") != since:
            c = {"since": since, "prio": 0, "others": 0, "hits": 0, "last_hit": None, "by": {}}
        if hit:
            c["hits"] = int(c.get("hits") or 0) + 1
            c["last_hit"] = _now()
        else:
            k = "prio" if getattr(_tl, "prio", False) else "others"
            c[k] = int(c.get(k) or 0) + 1
            c["by"][model] = int(c["by"].get(model) or 0) + 1
        _meta_set(CALLS_KEY, c)
    except Exception:   # noqa: BLE001 — 세기가 막혀도 요청은 그대로
        pass


def calls_since_reset() -> dict:
    c = _meta_get(CALLS_KEY)
    if not isinstance(c, dict) or c.get("since") != _reset_local().strftime("%Y-%m-%d %H"):
        return {"since": _reset_local().strftime("%Y-%m-%d %H"), "prio": 0, "others": 0, "hits": 0, "last_hit": None, "by": {}, "cap": OTHERS_CALLS_CAP}
    return {**c, "cap": OTHERS_CALLS_CAP}


def _reset_local() -> datetime:
    """Gemini 무료 하루 한도가 마지막으로 풀린 때(미국 서부 자정)를 이 컴퓨터 시각으로."""
    now = datetime.now()
    try:
        from zoneinfo import ZoneInfo
        la = datetime.now(ZoneInfo("America/Los_Angeles"))
        return now - timedelta(hours=la.hour, minutes=la.minute, seconds=la.second)
    except Exception:   # noqa: BLE001 — 시간대 자료가 없으면 한국 17시로
        t = now.replace(hour=17, minute=0, second=0, microsecond=0)
        return t if t <= now else t - timedelta(days=1)


def used_since_reset() -> float:
    """Gemini 하루 한도가 풀린 뒤 영상을 본 분 (자막으로 정리한 것은 뺌) + 장표 찾기."""
    t = _reset_local().strftime("%Y-%m-%d %H:%M:%S")
    m = float(_q("SELECT COALESCE(SUM(duration_min), 0) AS m FROM yt_notes WHERE done_at >= ? AND COALESCE(via, '') != '자막'", (t,))[0]["m"] or 0)
    try:
        m += float(_q("SELECT COALESCE(SUM(minutes), 0) AS m FROM yt_chart_scans WHERE how = 'scan' AND state = '완료' AND at >= ?", (t,))[0]["m"] or 0)
    except Exception:   # noqa: BLE001
        pass
    return m


def morning_pending() -> dict:
    """맨 앞 우선 채널(위폴)의 '이번 아침' 생방송이 어디까지 왔나 → {waiting, done, why, top}.
    이번 아침 = 지금이 11시 전이면 오늘, 지났으면 내일. 그 날 5시 뒤에 그 채널에서 들어온 영상이 요약까지 끝났으면 done,
    방송 중·예정으로 보였거나(channels.check 가 yt_meta 'live_seen' 에 적음) 대기 중이면 waiting."""
    now = datetime.now()
    day = now if now.hour < MORNING_LANE[1] else now + timedelta(days=1)
    start = day.replace(hour=MORNING_LANE[0], minute=0, second=0, microsecond=0).strftime("%Y-%m-%d %H:%M:%S")
    pm = prio_map()
    top = [ref for ref, rk in pm.items() if rk == 0]
    out = {"waiting": False, "done": False, "why": None, "top": (priority() or [{}])[0].get("name"), "note_ids": [], "done_at": None}
    if not top:
        return out
    notes = _q("SELECT id, state, title, done_at, error FROM yt_notes WHERE channel_ref IN (%s) AND created_at >= ? ORDER BY id" % ",".join("?" * len(top)), (*top, start))
    out["note_ids"] = [n["id"] for n in notes]
    done = [n for n in notes if n["state"] == "완료"]
    pend = [n for n in notes if n["state"] in ("대기", "도는 중")]
    live = _meta_get("live_seen") or {}
    live_now = [v for k, v in live.items() if k.isdigit() and int(k) in top and str((v or {}).get("at") or "") >= start]
    if done:
        out.update(done=True, done_at=max(n["done_at"] or "" for n in done), why=f"{out['top']} 아침 방송 요약 끝")
    elif pend:
        out.update(waiting=True, why=f"{out['top']} 아침 방송 요약을 기다리는 중" + (f" ({pend[0]['error'].split(' — ')[0].split('(')[0].strip()[:40]})" if pend[0].get("error") else ""))
    elif live_now and not notes:
        out.update(waiting=True, why=f"{out['top']} 생방송이 끝나기를 기다리는 중 ({str(live_now[0].get('at'))[11:16]} 에 방송 중·예정으로 보임)")
    return out


def note_live_seen(channel_ref: int, video_id: str, title: Optional[str]) -> None:
    live = _meta_get("live_seen") or {}
    live[str(channel_ref)] = {"at": _now(), "video_id": video_id, "title": (title or "")[:120]}
    _meta_set("live_seen", live)


def hold_others() -> Optional[str]:
    """우선 채널이 아닌 Gemini 일(영상 보기·다시 보기·장표)을 지금 쉬어야 하면 그 이유, 아니면 None."""
    now = datetime.now()
    h = now.hour + now.minute / 60
    if MORNING_LANE[0] <= h < MORNING_LANE[1]:
        mp = morning_pending()
        if mp["done"] or not prio_map():
            return None
        if mp["waiting"] or h < LANE_GIVE_UP:
            return f"아침 길 비우기 — {mp['why'] or (str(mp['top']) + ' 아침 생방송을 먼저 보려고 기다리는 중')}"
        return None
    reset = _reset_local()
    if (now - reset).total_seconds() < (24 - reset.hour + MORNING_LANE[0]) * 3600 and (h >= reset.hour or h < MORNING_LANE[0]) and prio_map():
        b = budget()
        if b["total"] > RESERVE_MIN and used_since_reset() >= b["total"] - RESERVE_MIN:
            return f"내일 아침 우선 채널 몫 {RESERVE_MIN}분을 남겨 두는 중 (Gemini 하루 한도는 {reset.strftime('%H:%M')} 에 풀렸고 그 뒤 {round(used_since_reset())}분을 봄)"
        n = int(calls_since_reset().get("others") or 0)
        if n >= OTHERS_CALLS_CAP:
            return f"내일 아침 우선 채널 몫을 남겨 두는 중 (Gemini 하루 한도가 {reset.strftime('%H:%M')} 에 풀린 뒤 다른 일이 {n}번 물음 — {OTHERS_CALLS_CAP}번까지만)"
    return None


# ---- 하루 몫 나누기
# v32(2026-10-14): 카드뉴스(레퍼런스) 절반 / 금융·보험 절반 으로 고정.
# v39(병철 2026-10-25 '제미나이가 영상을 볼 수 있는 시간을 전부 금융 쪽으로 돌리고, 전체 가용시간 배분을 내가 조절할 수 있게.
#     전체 480분이 있다고 하면 금융·보험·영화 등 분야마다 영상 시청 시간을 조절하는 식으로'):
# - 하루 전체 분(total)과 분야(AREAS)마다 몫(분)을 yt_meta 'budget' 에 저장 — 화면 유튜브 칸의 [하루 시청 시간 배분]에서 바꿈.
#   처음 값 = 전부 금융(병철 요청). total 의 처음 값은 .env ORCHESTRA_YT_DAILY_MIN(없으면 480 = Gemini 무료 하루 8시간).
# - 오늘 쓴 분 = 오늘 done_at 인 요약의 duration_min 을 그 영상의 (주)분야에 + 장표 찾기(charts scan)는 금융에.
# - 영상을 고를 때(claim_next·claim_recheck·charts.claim_scan): 그 분야 몫이 남아 있고 전체도 남아 있어야 봄. 몫 0분 분야는 보지 않음(대기로 남음).
# - '자동' 영상(아직 분야 판정 전)은 같은 구독 채널이 예전에 받은 분야로 짐작, 짐작이 안 되면 몫이 가장 큰 분야로 짐작해 그 몫이 남았을 때만 봄.
#   본 뒤에는 실제 분야 몫에 셈.
# - leftover(기본 켬): 밤 SHARE_LEFTOVER_HOUR(21)시 뒤, 몫이 남은 분야에 기다리는 영상이 없으면 몫을 다 쓴 다른 분야가 남은 전체 시간을 씀
#   (몫 0분 분야는 이때도 안 봄 — '그 분야는 보지 마'로 읽음).
SHARE_LEFTOVER_HOUR = 21
BUDGET_KEY = "budget"
BUDGET_MAX = 1440
SUBS_DEFAULT = {"금융": False}   # v40: 금융은 장표가 중요해 자막 대신을 기본으로 끔, 나머지 분야는 켬


def daily_minutes() -> float:
    try:
        return float((os.environ.get("ORCHESTRA_YT_DAILY_MIN") or "480").strip())
    except ValueError:
        return 480.0


def _meta_get(k: str):
    c = _conn()
    try:
        c.execute("CREATE TABLE IF NOT EXISTS yt_meta (k TEXT PRIMARY KEY, v TEXT)")
        r = c.execute("SELECT v FROM yt_meta WHERE k = ?", (k,)).fetchone()
        return json.loads(r[0]) if r and r[0] else None
    finally:
        c.close()


def _meta_set(k: str, v) -> None:
    c = _conn()
    try:
        with c:
            c.execute("CREATE TABLE IF NOT EXISTS yt_meta (k TEXT PRIMARY KEY, v TEXT)")
            c.execute("INSERT OR REPLACE INTO yt_meta (k, v) VALUES (?, ?)", (k, json.dumps(v, ensure_ascii=False)))
    finally:
        c.close()


def budget() -> dict:
    """{total, areas: {분야: 분}, leftover, updated_at}. 없으면 처음 값(전부 금융)."""
    b = _meta_get(BUDGET_KEY)
    if not isinstance(b, dict) or not isinstance(b.get("areas"), dict):
        total = daily_minutes()
        b = {"total": total, "areas": {a: (total if a == "금융" else 0) for a in AREAS}, "leftover": True, "updated_at": None}
    b["areas"] = {a: float(b["areas"].get(a) or 0) for a in AREAS}   # 분야가 늘면 0분으로
    subs = b.get("subs") if isinstance(b.get("subs"), dict) else {}
    b["subs"] = {a: bool(subs.get(a, SUBS_DEFAULT.get(a, True))) for a in AREAS}   # v40: 몫이 없으면 자막으로 대신
    b["quota_subs"] = bool(b.get("quota_subs", True))   # v41: Gemini 한도에 막히면 자막으로 먼저 (금융은 나중에 Gemini 가 다시 봄)
    b["total"] = float(b.get("total") or 0)
    b["leftover"] = bool(b.get("leftover", True))
    return b


def set_budget(total: float, areas: dict, leftover: bool = True, subs: Optional[dict] = None, quota_subs: Optional[bool] = None) -> dict:
    try:
        total = float(total)
        areas = {a: float(areas.get(a) or 0) for a in AREAS}
    except (TypeError, ValueError):
        raise YtError("분은 숫자로")
    if not 0 <= total <= BUDGET_MAX:
        raise YtError(f"하루 전체는 0~{BUDGET_MAX}분")
    if any(v < 0 for v in areas.values()):
        raise YtError("분야 몫은 0분 이상")
    if sum(areas.values()) > total + 0.01:
        raise YtError(f"분야 몫의 합({round(sum(areas.values()))}분)이 하루 전체({round(total)}분)보다 큽니다")
    old_subs = budget()["subs"]
    subs = {a: bool((subs or {}).get(a, old_subs[a])) for a in AREAS}
    b = {"total": round(total, 1), "areas": {a: round(v, 1) for a, v in areas.items()}, "leftover": bool(leftover), "subs": subs,
         "quota_subs": budget()["quota_subs"] if quota_subs is None else bool(quota_subs), "updated_at": _now()}
    _meta_set(BUDGET_KEY, b)
    try:   # 병철이 바꾼 배분을 기억 저장소에 메모로 (결정은 아님 — 설정 바꾸기)
        from app.core import memory
        memory.add_note(who="byeong", kind="메모", stage="유튜브",
                        body="유튜브 하루 시청 시간 배분: 전체 " + f"{round(total)}분 — "
                             + " · ".join(f"{a} {round(v)}분" for a, v in areas.items() if v) + (" · 21시 뒤 남은 시간 나눠 쓰기" if leftover else "")
                             + (" · 몫이 없으면 자막으로: " + ", ".join(a for a in AREAS if subs[a]) if any(subs.values()) else ""))
    except Exception:   # noqa: BLE001 — 메모가 안 돼도 설정은 그대로
        pass
    return share_used()


def _channel_guess() -> dict:
    """{channel_ref: 그 구독에서 받은 영상의 가장 흔한 분야}"""
    out: dict = {}
    for r in _q("SELECT channel_ref AS c, area, COUNT(*) AS n FROM yt_notes WHERE channel_ref IS NOT NULL AND area IN (%s) "
                "GROUP BY channel_ref, area ORDER BY n DESC" % ",".join("?" * len(AREAS)), tuple(AREAS)):
        out.setdefault(r["c"], r["area"])
    return out


def share_area(area: Optional[str], channel_ref=None, guess: Optional[dict] = None, b: Optional[dict] = None) -> str:
    """이 영상을 어느 분야 몫으로 볼까. '자동'이면 짐작."""
    if area in AREAS:
        return area
    g = (guess if guess is not None else _channel_guess()).get(channel_ref) if channel_ref else None
    if g:
        return g
    b = b or budget()
    return max(AREAS, key=lambda a: (b["areas"][a], a == "금융"))


def share_group(area: Optional[str]) -> str:   # 옛 이름 (v32) — 이제 분야 그대로
    return share_area(area)


def share_used() -> dict:
    """오늘 분야마다 본 영상 분 + 몫."""
    b = budget()
    used = {a: 0.0 for a in AREAS}
    guess = None
    subs_today = {a: 0 for a in AREAS}
    for r in _q("SELECT area, channel_ref, COALESCE(duration_min, 0) AS m, via FROM yt_notes WHERE done_at >= ?", (datetime.now().strftime("%Y-%m-%d 00:00:00"),)):
        if r["via"] == "자막":   # v40: 자막으로 정리한 영상은 시청 시간을 쓰지 않음
            if r["area"] in subs_today:
                subs_today[r["area"]] += 1
            continue
        if r["area"] not in AREAS and guess is None:
            guess = _channel_guess()
        used[share_area(r["area"], r["channel_ref"], guess or {}, b)] += float(r["m"] or 0)
    try:   # v35: 예전 금융 영상에서 장표만 찾느라 따로 본 분량도 금융 몫에
        from app.modules.youtube import charts as CH
        used["금융"] += CH.scan_minutes_today()
    except Exception:   # noqa: BLE001
        pass
    tot_used = sum(used.values())
    return {"used": {a: round(v, 1) for a, v in used.items()}, "caps": b["areas"], "daily": b["total"],
            "total_used": round(tot_used, 1), "total_left": round(max(b["total"] - tot_used, 0), 1),
            "unassigned": round(max(b["total"] - sum(b["areas"].values()), 0), 1), "leftover": b["leftover"],
            "leftover_hour": SHARE_LEFTOVER_HOUR, "updated_at": b.get("updated_at"), "subs": b["subs"], "subs_today": subs_today, "quota_subs": b["quota_subs"],
            "full": [a for a in AREAS if used[a] >= b["areas"][a]], "areas": AREAS,
            "priority": [p["name"] for p in priority()], "hold": _safe(hold_others), "morning": _safe(morning_pending), "calls": _safe(calls_since_reset)}


def _safe(fn):
    try:
        return fn()
    except Exception:   # noqa: BLE001 — 화면용 덧붙임이 몫 계산을 막지 않게
        return None


def _share_ok(area: Optional[str], waiting_areas: set, channel_ref=None, s: Optional[dict] = None) -> bool:
    s = s or share_used()
    a = share_area(area, channel_ref)
    if s["total_left"] <= 0 or s["caps"].get(a, 0) <= 0:
        return False
    if a not in s["full"]:
        return True
    if not s["leftover"] or datetime.now().hour < SHARE_LEFTOVER_HOUR:
        return False
    # 몫이 남은 분야에 기다리는 영상이 있으면 그쪽 먼저
    return not any(w not in s["full"] and s["caps"].get(w, 0) > 0 for w in waiting_areas)


def claim_next() -> Optional[dict]:
    c = _conn()
    try:
        with c:
            rows = c.execute("SELECT * FROM yt_notes WHERE state = '대기' AND (next_try IS NULL OR next_try <= ?) "
                             "ORDER BY (channel_ref IS NOT NULL), id LIMIT 60",   # 병철이 직접 넣은 것 먼저, 채널 구독은 뒤에
                             (_now(),)).fetchall()
            guess, sh = _channel_guess(), share_used()
            # v41: 몫이 큰 분야(지금은 금융)부터 → 그 안에서 직접 넣은 것 → 오래된 것
            pm, hold = prio_map(), hold_others()   # v47: 우선 채널(위폴 → 김단테 → 모건스탠리)이 늘 먼저 · 그 안에서는 새 영상 먼저
            rk = {x["id"]: prio_rank(x["channel_ref"], pm) for x in rows}
            rows = sorted(rows, key=lambda x: (rk[x["id"]], -x["id"] if rk[x["id"]] < NO_RANK else 0,
                                               -sh["caps"].get(share_area(x["area"], x["channel_ref"], guess), 0), x["channel_ref"] is not None, x["id"]))
            waiting = {share_area(x["area"], x["channel_ref"], guess) for x in rows}
            route, r = "subs", next((x for x in rows if x["via"] == "검열"), None)   # v40: Gemini 가 거부한 영상은 자막으로
            if not r:
                # v56: 쉬는 동안(아침 길 비우기 · 내일 아침 몫 남겨 두기)은 맨 앞 채널(위폴)만 — 2026-11-19 위폴이 기다리는 사이 골드만삭스·김단테가 하루 한도를 씀
                route, r = "video", next((x for x in rows if (not hold or rk[x["id"]] == 0)
                                          and _share_ok(x["area"], waiting, x["channel_ref"], sh)), None)   # 오늘 몫을 다 쓴 분야는 건너뜀 · 쉬는 동안은 우선 채널만
            if not r:   # v40: 몫이 없는 분야라도 '자막으로 대신'이 켜져 있으면 자막 경로로 (시청 시간을 안 씀)
                route, r = "subs", next((x for x in rows if x["via"] != "자막없음"
                                         and sh["subs"].get(share_area(x["area"], x["channel_ref"], guess))), None)
            if not r:
                return None
            c.execute("UPDATE yt_notes SET state = '도는 중', tries = tries + 1, updated_at = ? WHERE id = ?", (_now(), r["id"]))
            return dict(r, route=route)
    finally:
        c.close()


def process(r: dict) -> dict:
    """한 영상 요약 (일꾼 스레드)."""
    nid, vid = r["id"], r["video_id"]
    recheck = bool(r.get("recheck"))
    _tl.paid = prio_rank(r.get("channel_ref")) < NO_RANK   # v58: 우선 채널(위폴·김단테·모건스탠리·골드만삭스) 영상은 무료 키가 막히면 유료 키로
    _tl.prio = prio_rank(r.get("channel_ref")) == 0   # v47 → v56: 맨 앞 채널(위폴)만 '아껴 둔 몫'으로 셈 — 김단테·모건스탠리·골드만삭스는 다른 일과 같이 상한(OTHERS_CALLS_CAP) 안에서
    _tl.waterfall = _tl.paid   # v59: 우선 채널 영상은 Vertex → 유료 키 → 무료 키 → 자막
    try:
        return _process(r, nid, vid, recheck)
    finally:
        _tl.prio = False
        _tl.paid = False
        _tl.waterfall = False


def _subs_fallback(vid: str, r: dict, meta: dict):
    """v59 워터폴 ④: 자막만 받아 무료 LLM 이 요약 (Vertex·유료 키로 다시 새지 않게 워터폴을 끄고)."""
    from app.modules.youtube import lenses as L, textllm as TL
    with waterfall_lane(False), paid_lane(False):
        return TL.summarize_subs(vid, L.want_of(r) or [], r.get("note"), meta)


def _process(r: dict, nid: int, vid: str, recheck: bool) -> dict:
    try:
        meta = oembed(vid)
        if meta.get("private") or meta.get("missing"):
            raise YtError(meta["error"])
        if meta.get("title"):
            _x("UPDATE yt_notes SET title = ?, channel = ?, thumb_url = ? WHERE id = ?", (meta["title"], meta.get("channel"), meta.get("thumb_url"), nid))
        info = video_info(vid)
        if recheck and (info.get("live_now") or info.get("upcoming")):
            _x("UPDATE yt_notes SET recheck_at = ? WHERE id = ?", (_late(), nid))
            return get(nid, full=False)
        if info.get("live_now") or info.get("upcoming"):   # 방송 중·예정 — 끝나서 다시보기가 생기면 풀버전으로 (시도 횟수로 세지 않음)
            _x("UPDATE yt_notes SET state = '대기', error = ?, tries = ?, next_try = ?, updated_at = ? WHERE id = ?",
               ("생방송 중 — 끝나면 풀버전으로 정리합니다" if info.get("live_now") else "생방송 예정 — 끝나면 풀버전으로 정리합니다",
                max(0, int(r.get("tries") or 0)), (datetime.now() + timedelta(minutes=LIVE_WAIT_MIN)).strftime("%Y-%m-%d %H:%M:%S"), _now(), nid))
            return get(nid, full=False)
        meta.update({"secs": info.get("secs"), "live": info.get("live"), "published": info.get("published")})
        if not recheck and getattr(_tl, "waterfall", False):   # v59 신선도 게이트: 우선 채널 영상만 — 24시간(월요일 72시간) 넘음 · 이미 처리한 영상은 건너뜀
            from app.modules.youtube import freshness as FR
            fresh, why = FR.check(vid, info.get("published"), nid, channel=meta.get("channel"))
            if not fresh:
                _x("UPDATE yt_notes SET state = '실패', error = ?, next_try = NULL, updated_at = ? WHERE id = ?", (why, _now(), nid))
                return get(nid, full=False)
        from app.modules.youtube import lenses as L, textllm as TL
        via, upgrade = None, False
        if r.get("route") == "subs" or r.get("via") == "검열":       # v40: 시청 몫이 없어 / Gemini 가 거부해서 자막으로
            try:
                d, use = _subs_fallback(vid, r, meta)
                via = "자막"
            except TL.TextError as e:
                if "자막 없음" in str(e):   # 자막 경로는 막힘 → 시청 몫이 생기면 Gemini 가 봄 (시도 횟수로 안 셈)
                    _x("UPDATE yt_notes SET state = '대기', via = '자막없음', tries = ?, next_try = NULL, error = ?, updated_at = ? WHERE id = ?",
                       (max(0, int(r.get("tries") or 1) - 1), f"{e} — 이 분야에 시청 시간을 주면 Gemini 가 영상을 직접 봅니다", _now(), nid))
                    return get(nid, full=False)
                raise
        else:
            try:
                d, use = summarize(vid, L.want_of(r) or [], r.get("note"), meta)
            except YtError as e:
                if not recheck and not getattr(_tl, "waterfall", False) and _quota_like(str(e), r) and budget()["quota_subs"]:   # 우선 채널은 아래 v59 워터폴 ④
                    try:                    # v41: Gemini 한도에 막힘 → 요약이 늘 남도록 자막으로 먼저 (시청 시간을 안 씀)
                        d, use = _subs_fallback(vid, r, meta)
                        via, upgrade = "자막", share_area(r.get("area"), r.get("channel_ref")) == "금융"
                    except TL.TextError as e2:
                        if "자막 없음" in str(e2):
                            raise e from None          # 자막이 없으면 Gemini 한도가 풀리길 기다림
                        raise YtError(f"{e} · 자막으로도 아직 못 함: {e2}"[:600]) from None
                elif any(k in str(e) for k in _BLOCKED):
                    try:                        # v40: Gemini 가 내용 검열로 거부 → 자막을 다른 LLM 이 읽음
                        d, use = _subs_fallback(vid, r, meta)
                        via = "자막"
                    except TL.TextError as e2:
                        if "자막 없음" in str(e2):
                            raise YtError(f"{e} · 자막으로도 못 함: {e2}") from None
                        _x("UPDATE yt_notes SET via = '검열' WHERE id = ?", (nid,))   # 다음엔 영상 대신 바로 자막으로
                        raise YtError(f"Gemini 가 내용 때문에 거부해 자막으로 정리하려 했지만 — {e2}") from None
                elif not recheck and getattr(_tl, "waterfall", False) and not any(k in str(e) for k in _FINAL):
                    try:                        # v59 워터폴 ④: Vertex·유료 키·무료 키가 모두 막힘 → 자막을 무료 LLM 이
                        d, use = _subs_fallback(vid, r, meta)
                        via, upgrade = "자막", share_area(r.get("area"), r.get("channel_ref")) == "금융"
                        _wf_log("info", f"자막으로 정리 ({use.get('model')})", [_video_part(vid)], "subs")
                    except TL.TextError as e2:
                        _wf_log("error", f"자막도 못 함: {e2}", [_video_part(vid)], "subs")
                        if "자막 없음" in str(e2):
                            raise e from None
                        raise YtError(f"{e} · 자막으로도 아직 못 함: {e2}"[:600]) from None
                else:
                    raise
        if via == "자막":
            d.setdefault("charts", [])
            d["via"] = {"how": "자막", "model": use.get("model"), **(use.get("subs") or {})}
        if not d.get("duration_min") and info.get("secs"):
            d["duration_min"] = round(info["secs"] / 60, 1)
        if info.get("live"):
            d["live"] = True
        secs = info.get("secs") or (d.get("duration_min") or 0) * 60
        cov = coverage(d, secs)
        old = _q("SELECT data, coverage, rechecks FROM yt_notes WHERE id = ?", (nid,))
        if recheck and old and _q("SELECT via FROM yt_notes WHERE id = ?", (nid,))[0]["via"] != "자막":   # 다시 본 요약이 지난 것보다 덜 덮으면 지난 것을 그대로 둠 (자막 요약은 Gemini 로 바꿈)
            prev = old[0]["coverage"]
            if cov is not None and prev is not None and prev >= 0 and cov <= prev:
                more = int(old[0]["rechecks"] or 0) < RECHECK_MAX
                _x("UPDATE yt_notes SET recheck_at = ?, updated_at = ? WHERE id = ?", (_late() if more else None, _now(), nid))
                return get(nid, full=False)
        qa = (json.loads(old[0]["data"] or "{}").get("qa") if old else None) or []
        body = {k: v for k, v in d.items() if k not in ("title_ko", "one_line", "summary", "duration_min")}
        if via is None:
            body.pop("via", None)
        if info.get("published"):
            body["published"] = info["published"]
        body["qa"] = qa
        rechecks = int((old[0]["rechecks"] if old else 0) or 0)
        incomplete = cov is not None and cov < COVER_MIN and via is None   # 자막 정리는 영상을 다시 보지 않음
        if incomplete:
            body["incomplete"] = (f"영상 {round(secs / 60)}분 중 앞 {round(cov * secs / 60)}분 정도만 정리됨 — 갓 끝난 생방송이면 다시보기가 아직 덜 만들어졌을 수 있음"
                                  + (f" · {LATE_H}시간 뒤 다시 봄 ({rechecks + 1}/{RECHECK_MAX})" if rechecks < RECHECK_MAX else " · 다시 보기 횟수를 다 씀"))
        _x("UPDATE yt_notes SET state = '완료', error = NULL, next_try = NULL, title_ko = ?, one_line = ?, summary = ?, data = ?, duration_min = ?, "
           "model = ?, tokens_in = ?, tokens_out = ?, chunks = ?, updated_at = ?, done_at = ?, coverage = ?, recheck_at = ? WHERE id = ?",
           (d["title_ko"], d["one_line"], d["summary"], json.dumps(body, ensure_ascii=False), d["duration_min"], use["model"], use["in"], use["out"],
            use.get("chunks"), _now(), _now(), cov if cov is not None else -1,
            _late() if (incomplete and rechecks < RECHECK_MAX) or upgrade else None, nid))
        _x("UPDATE yt_notes SET via = ? WHERE id = ?", (via, nid))   # v40 (v41: 금융 자막 요약은 upgrade — 3시간 뒤 Gemini 가 다시 봐 장표까지)
        if recheck:              # 새 요약으로 분야 렌즈 1층을 다시 (더 깊게 판 층이 있는 렌즈는 그대로)
            L.redo_after_recheck(nid)
        L.plan(nid)              # 분야별 렌즈를 대기열에 (영상 한도는 더 쓰지 않음)
        try:                     # v35: 금융 영상이면 화면에 띄운 장표를 대기열에 (charts.py — 그림 받기·읽기는 일꾼이)
            from app.modules.youtube import charts as CH
            CH.enqueue_from_summary(nid)
        except Exception:   # noqa: BLE001 — 장표가 막혀도 요약은 그대로
            pass
        try:                     # v59: 우선 채널·금융 영상의 주장 → 근거 카드 (evidence_cards, 같은 주장은 한 번만)
            fin = float(((d.get("areas") or {}).get("금융") or {}).get("score") or 0)
            if getattr(_tl, "waterfall", False) or r.get("area") == "금융" or fin >= 0.5:
                from app.modules.youtube import evidence_link as EL
                EL.save_cards_later(nid)
        except Exception:   # noqa: BLE001 — 카드가 막혀도 요약은 그대로
            pass
        if not recheck:
            _remember(nid)
    except Exception as e:   # noqa: BLE001 — 한 영상이 망가져도 일꾼은 계속
        msg = str(e) if isinstance(e, YtError) else f"{type(e).__name__}: {e}"
        if recheck:   # 다시 보기가 실패해도 지금 요약은 그대로 — 남은 횟수가 있으면 3시간 뒤 또
            more = int(r.get("rechecks") or 0) < RECHECK_MAX or _resting(msg)
            _x("UPDATE yt_notes SET recheck_at = ?, updated_at = ? WHERE id = ?", (_late() if more else None, _now(), nid))
            return get(nid, full=False)
        state, tries, wait, msg = retry_plan(msg, int(r.get("tries") or 0))
        if state == "대기" and prio_rank(r.get("channel_ref")) < NO_RANK:
            wait = min(wait, PRIORITY_RETRY_S)
        _x("UPDATE yt_notes SET state = ?, error = ?, tries = ?, next_try = ?, updated_at = ? WHERE id = ?",
           (state, msg[:600], tries, (datetime.now() + timedelta(seconds=wait)).strftime("%Y-%m-%d %H:%M:%S") if state == "대기" else None, _now(), nid))
    return get(nid, full=False)


# ---------------------------------------------------------------- v37 시점 바로잡기 (이미 저장된 요약)
TIMEFIX_KEY = "timefix_v37"
TIMEFIX_REWATCH = (20, 51, 82)          # 요약 본문까지 '가상·미래 시나리오'로 읽은 영상 → 다시 봄 (140분)
TIMEFIX_TEXT = (5, 9, 17, 18, 19, 26, 48, 49, 50, 69)   # 주의·주장 칸 등만 틀림 → 글만 바로잡음 (#19 는 134분이라 글로)
# 2026-10-21 저장된 요약 81편을 정규식(가상·미래 시점·현직·별칭·코드명·사실이 아니…)으로 훑고, '가상 세계·가상 테스트' 같은 정상 표현을 손으로 걸러 고른 것.

TIMEFIX_PROMPT = """아래는 한 유튜브 영상을 Gemini 가 보고 정리한 JSON 의 일부입니다. 이 정리를 쓴 모델은 오늘 날짜를 몰라서,
영상 속 2025~2026년의 실제 사실(사람의 직함, 회사 상장·티커·실적, AI 모델 이름, 날짜)을 '가상·미래 시점·별칭·오류·사실이 아님'으로 잘못 고쳐 적은 곳이 있습니다.
그런 곳만 바로잡으세요: 영상이 말한 내용은 영상의 주장으로 그대로 두고, 모델의 옛 지식에서 나온 '틀렸다·가상이다' 판단은 지우거나 '영상 주장 — 따로 확인 필요'로 바꿉니다.
영상 안에서 스스로 밝힌 연출(예: 만든 사람이 'AI 로 만든 영상'이라고 말함)이라는 근거가 정리에 분명히 있으면 그 말은 남깁니다.
그 밖의 내용·문장·시각·숫자는 한 글자도 바꾸지 마세요.
JSON 하나로만: {{"one_line": …, "summary": …, "caution": …, "claims": [같은 모양], "changed": ["무엇을 왜 고쳤나 한 줄씩"]}}

[정리]
{body}"""


def queue_time_fix_once() -> dict:
    """서버를 켤 때 한 번만(yt_meta 표시): 고른 영상들을 다시 보기 · 글 바로잡기 대기열에. 렌즈 1층은 새 요약으로 다시."""
    from app.modules.youtube import lenses as L
    c = _conn()
    try:
        c.execute("CREATE TABLE IF NOT EXISTS yt_meta (k TEXT PRIMARY KEY, v TEXT)")
        if c.execute("SELECT 1 FROM yt_meta WHERE k = ?", (TIMEFIX_KEY,)).fetchone():
            return {}
        c.commit()
    finally:
        c.close()
    done = {"rewatch": [], "text": []}
    for nid in TIMEFIX_REWATCH:
        if _q("SELECT 1 FROM yt_notes WHERE id = ? AND state = '완료'", (nid,)):
            _x("UPDATE yt_notes SET state = '대기', tries = 0, next_try = NULL, error = ?, updated_at = ? WHERE id = ?",
               ("시점 바로잡기(v37) — 오늘 날짜를 알려 주고 영상을 다시 봄", _now(), nid))
            L.redo_after_recheck(nid)
            done["rewatch"].append(nid)
    for nid in TIMEFIX_TEXT:
        r = _q("SELECT data FROM yt_notes WHERE id = ? AND state = '완료'", (nid,))
        if r:
            d = json.loads(r[0]["data"] or "{}")
            d["time_fix"] = {"state": "대기", "at": _now()}
            _x("UPDATE yt_notes SET data = ? WHERE id = ?", (json.dumps(d, ensure_ascii=False), nid))
            done["text"].append(nid)
    _x("INSERT OR REPLACE INTO yt_meta (k, v) VALUES (?, ?)", (TIMEFIX_KEY, json.dumps(done)))
    return done


def claim_time_fix() -> Optional[int]:
    for r in _q("SELECT id, data FROM yt_notes WHERE state = '완료' AND data LIKE '%\"time_fix\"%'"):
        tf = (json.loads(r["data"] or "{}").get("time_fix") or {})
        if tf.get("state") == "대기" and (not tf.get("next_try") or tf["next_try"] <= _now()):
            return r["id"]
    return None


def process_time_fix(nid: int) -> dict:
    """저장된 요약의 one_line·summary·caution·claims 만 글로 바로잡음(영상 안 봄) → 렌즈 1층 다시."""
    from app.modules.youtube import lenses as L
    r = _q("SELECT one_line, summary, data FROM yt_notes WHERE id = ?", (nid,))[0]
    d = json.loads(r["data"] or "{}")
    body = {"one_line": r["one_line"], "summary": r["summary"], "caution": d.get("caution") or "", "claims": d.get("claims") or []}
    try:
        out, use = gemini([{"text": TIMEFIX_PROMPT.format(body=json.dumps(body, ensure_ascii=False))}], low_res=False, max_tokens=12000,
                          published=d.get("published"))
        if not isinstance(out, dict) or not str(out.get("summary") or "").strip():
            raise YtError("바로잡은 답에 요약이 없습니다")
        claims = out.get("claims") if isinstance(out.get("claims"), list) and len(out["claims"]) == len(body["claims"]) else body["claims"]
        d.update(caution=str(out.get("caution") or ""), claims=claims,
                 time_fix={"state": "완료", "at": _now(), "model": use.get("model"), "changed": [str(x) for x in out.get("changed") or []][:12],
                           "before": {"one_line": body["one_line"], "caution": body["caution"]}})
        _x("UPDATE yt_notes SET one_line = ?, summary = ?, data = ?, updated_at = ? WHERE id = ?",
           (str(out.get("one_line") or body["one_line"]), str(out["summary"]), json.dumps(d, ensure_ascii=False), _now(), nid))
        L.redo_after_recheck(nid)
        return {"id": nid, "changed": d["time_fix"]["changed"]}
    except Exception as e:   # noqa: BLE001
        msg = str(e) if isinstance(e, YtError) else f"{type(e).__name__}: {e}"
        tf = d.get("time_fix") or {}
        tries = int(tf.get("tries") or 0) + (0 if _resting(msg) else 1)
        wait = 3600 if "quota" in msg.lower() else max(RETRY_MIN * 60, int(_rest_left())) if _resting(msg) else RETRY_MIN * 60 * (1 + tries)
        d["time_fix"] = {**tf, "state": "대기" if tries < 6 else "실패", "tries": tries, "error": msg[:300],
                         "next_try": (datetime.now() + timedelta(seconds=wait)).strftime("%Y-%m-%d %H:%M:%S")}
        _x("UPDATE yt_notes SET data = ? WHERE id = ?", (json.dumps(d, ensure_ascii=False), nid))
        return {"id": nid, "error": msg}


def _remember(nid: int) -> None:
    """기억 저장소에 한 줄 (누가 무엇을 요약했나 — 다른 모듈에서도 검색되게)."""
    try:
        from app.core import memory
        from app.modules.chat import models as M
        r = get(nid, full=False)
        memory.add_note(who=M.who_for(f"gemini:{r.get('model')}") if r.get("model") else "claude", kind="수집",   # 요약을 쓴 것은 Gemini
                        stage="유튜브", body=f"[유튜브 · {_area_label(r)}] {r.get('title') or r['video_id']} — {r.get('one_line') or ''}"[:900],
                        basis=f"{r['watch_url']} (Gemini 요약 #{nid})")
    except Exception:   # noqa: BLE001 — 기억 저장소 규칙에 막혀도 요약은 저장됨
        pass


def _area_label(r: dict) -> str:
    try:
        from app.modules.youtube import lenses as L
        ls = L.brief_of_note(r["id"])
        return " · ".join(x["area"] for x in ls) or r["area"]
    except Exception:   # noqa: BLE001
        return r["area"]


def get(nid: int, full: bool = True) -> dict:
    r = _q("SELECT * FROM yt_notes WHERE id = ?", (nid,))
    if not r:
        raise YtNotFound(f"유튜브 요약 #{nid} 가 없습니다")
    out = _row(r[0], full)
    from app.modules.youtube import lenses as L
    out["lenses"] = L.of_note(nid) if full else L.brief_of_note(nid)
    return out


def listing(area: Optional[str] = None, q: Optional[str] = None, ticker: Optional[str] = None, limit: int = 60,
            channel: Optional[str] = None) -> dict:
    from app.modules.youtube import lenses as L
    L._conn()
    where, params = [], []
    if area:   # 그 분야가 주 분야이거나 그 분야 렌즈가 있는 영상 (한 영상이 여러 탭에 나옴)
        where.append("(area = ? OR EXISTS (SELECT 1 FROM yt_lenses l WHERE l.note_id = yt_notes.id AND l.area = ?))"); params += [area, area]
    # v41 채널 고르기 (병철 2026-10-25): 이 칸(분야)에 든 영상의 채널마다 편수 — 고르면 그 채널 영상만
    chans = [{"channel": r["channel"], "n": r["n"]} for r in _q(
        "SELECT channel, COUNT(*) AS n FROM yt_notes WHERE channel IS NOT NULL AND channel != ''"
        + (" AND " + " AND ".join(where) if where else "") + " GROUP BY channel ORDER BY n DESC, channel", tuple(params))]
    if channel:
        where.append("channel = ?"); params.append(channel)
    if q:
        where.append("(title LIKE ? OR title_ko LIKE ? OR one_line LIKE ? OR summary LIKE ? OR data LIKE ? OR note LIKE ? OR channel LIKE ?)")
        params += [f"%{q}%"] * 7
    if ticker:
        where.append("data LIKE ?"); params.append(f'%"{ticker.upper()}"%')
    rows = _q("SELECT * FROM yt_notes" + (" WHERE " + " AND ".join(where) if where else "")
              + " ORDER BY (state IN ('대기', '도는 중')) DESC, COALESCE(done_at, created_at) DESC LIMIT ?", (*params, limit))
    counts = L.counts()
    ok, why = ready()
    items = []
    for r in rows:
        x = _row(r, full=False)
        x["lenses"] = L.brief_of_note(r["id"])
        items.append(x)
    busy = any(r["state"] in ("대기", "도는 중") or any(l["state"] in ("대기", "도는 중") for l in r["lenses"]) for r in items)
    return {"items": items, "areas": AREAS, "counts": counts, "ready": ok, "why": why, "busy": busy, "share": share_used(), "channels": chans}


def set_note(nid: int, note: Optional[str] = None, area: Optional[str] = None) -> dict:
    """메모 고치기 · area = '이 분야로도 보기'(v29.3 — 분야를 바꾸는 대신 그 분야 렌즈를 더함)."""
    from app.modules.youtube import lenses as L
    r = get(nid, full=False)
    if note is not None:
        _x("UPDATE yt_notes SET note = ?, updated_at = ? WHERE id = ?", (note, _now(), nid))
    if area is not None:
        if area not in AREAS:
            raise YtError(f"분야는 {AREAS} 중 하나")
        if r["state"] == "완료":
            L.ensure(nid, area)
        else:
            L.add_want(nid, area)
    return get(nid)


def delete(nid: int) -> None:
    get(nid, full=False)
    from app.modules.youtube import lenses as L
    L.delete_of_note(nid)
    try:
        from app.modules.youtube import charts as CH
        CH.delete_note(nid)
    except Exception:   # noqa: BLE001
        pass
    _x("DELETE FROM yt_notes WHERE id = ?", (nid,))


def ask(nid: int, question: str, rewatch: bool = False) -> dict:
    """요약에 질문. 기본 = 저장한 요약·구간 내용으로 답(빠름, 영상 한도 안 씀). rewatch = Gemini 가 영상을 다시 보고."""
    question = (question or "").strip()
    if not question:
        raise YtError("질문을 적어 주세요")
    r = get(nid)
    if r["state"] != "완료" and not rewatch:
        raise YtError("아직 요약이 끝나지 않았습니다")
    d = r["data"] or {}
    lens_txt = {l["area"]: [x.get("body") for x in l["layers"]] for l in (r.get("lenses") or []) if l.get("layers")}
    known = json.dumps({"title": r.get("title"), "summary": r.get("summary"), **{k: d.get(k) for k in ("concepts", "sections", "claims", "numbers", "extra")},
                        "lenses": lens_txt}, ensure_ascii=False)[:80000]
    guide = ("병철의 질문에 한국어로 답하세요. 낯선 개념은 먼저 풀고, 논리 순서대로, 마지막에 한두 문장으로 큰 그림. "
             "영상에 나온 것과 당신이 덧붙이는 일반 지식을 구분해서('영상에서는 …', '일반적으로는 …'), 영상 시각(mm:ss)을 함께. 마크다운 가능.")
    if rewatch:
        parts = [_video_part(r["video_id"]), {"text": f"{guide}\n분야: {r['area']}\n질문: {question}"}]
        ans, use = gemini(parts, json_mode=False, max_tokens=12000)
    else:
        ans, use = gemini([{"text": f"{guide}\n아래는 이 영상을 정리해 둔 내용입니다(영상 자체는 보지 않음). 여기에 없는 내용이면 '정리본에는 없음 — [영상 다시 보고 답하기]'라고.\n"
                                    f"{known}\n\n질문: {question}"}], json_mode=False, max_tokens=8000, low_res=False)
    c = _conn()
    try:
        with c:
            row = c.execute("SELECT data FROM yt_notes WHERE id = ?", (nid,)).fetchone()
            dd = json.loads(row["data"] or "{}")
            dd.setdefault("qa", []).append({"q": question, "a": ans, "rewatch": bool(rewatch), "at": _now(), "model": use["model"]})
            c.execute("UPDATE yt_notes SET data = ?, updated_at = ? WHERE id = ?", (json.dumps(dd, ensure_ascii=False), _now(), nid))
    finally:
        c.close()
    return get(nid)


def reset_running() -> int:
    """서버가 켜질 때: 끊긴 '도는 중' → '대기' (렌즈도)."""
    c = _conn()
    try:
        with c:
            n = c.execute("UPDATE yt_notes SET state = '대기' WHERE state = '도는 중'").rowcount
    finally:
        c.close()
    from app.modules.youtube import lenses as L
    return n + L.reset_running()


def brief(r: dict) -> dict:
    """MCP·대화용 짧은 모양."""
    d = r.get("data") or {}
    return {"id": r["id"], "state": r["state"], "area": r["area"], "url": r["watch_url"], "title": r.get("title"), "channel": r.get("channel"),
            "title_ko": r.get("title_ko"), "one_line": r.get("one_line"), "summary": r.get("summary"), "duration_min": r.get("duration_min"),
            "concepts": d.get("concepts"), "sections": d.get("sections"), "claims": d.get("claims"), "numbers": d.get("numbers"),
            "tickers": d.get("tickers"), "tags": d.get("tags"), "extra": d.get("extra"), "questions": d.get("questions"),
            "caution": d.get("caution"), "note": r.get("note"), "error": r.get("error"), "qa": d.get("qa"), "areas": d.get("areas"),
            "lenses": [{"area": l["area"], "relevance": l.get("relevance"), "why": l.get("why"), "state": l["state"], "depth": l.get("depth"),
                        "layers": [{"depth": x.get("depth"), "focus": x.get("focus"), "body": x.get("body")} for x in (l.get("layers") or [])]}
                       for l in (r.get("lenses") or []) if isinstance(l, dict) and "layers" in l]}
