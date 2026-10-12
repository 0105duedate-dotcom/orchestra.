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
"""
from __future__ import annotations

import json
import os
import re
import time
import urllib.parse
from datetime import datetime, timedelta
from typing import Any, Optional

from app.core.db import get_conn

AREAS = ["금융", "레퍼런스", "보험", "문제 정의", "기타"]
STATES = ("대기", "도는 중", "완료", "실패")
MAX_TRIES = 3
RETRY_MIN = 10
CHUNK_S = 3600            # 너무 긴 영상은 1시간씩
MAX_CHUNKS = 6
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

AREA_GUIDE = {
    "금융": ("투자·경제 영상입니다. 말하는 사람이 누구인지(직함·소속·이해관계)를 먼저 밝히고, 사실(발표된 숫자·사건)과 의견(해석)과 전망(앞으로)을 "
            "claims 의 kind 로 나누세요. 회사·지표 숫자는 언제 기준인지 함께. 종목 티커는 tickers 에(미국은 영문 티커, 한국은 6자리 코드). "
            "영상이 '사라/팔라'고 하면 그 말을 영상의 주장으로만 옮기고 당신의 추천으로 쓰지 마세요. 광고·협찬·보유 종목 언급은 caution 에. "
            "extra = {\"views\": [{\"subject\": 회사·업종·지표, \"stance\": \"긍정|중립|부정|혼합\", \"why\": 한 문장}], \"macro\": [거시 이야기 한 줄씩]}"),
    "보험": ("보험·계리 영상입니다. 계리 개념(위험률·요율·책임준비금·IFRS17·K-ICS·GLM·IBNR·Chain-Ladder 등)이 나오면 concepts 에서 기초부터 "
            "(무엇을 재는가 → 왜 필요한가 → 어떻게 계산하나 순서로) 풀어 주세요. 영상에 나온 식·예시 숫자는 그대로. "
            "extra = {\"stage\": 상품개발 실무 단계(상품기획·위험률 산출·요율 산출·책임준비금·수익성 분석·상품심사) 중 해당하는 것 목록, "
            "\"formulas\": [{\"name\", \"formula\", \"meaning\"}], \"practice\": [혼자 해 볼 연습 문제 1~3개]}"),
    "레퍼런스": ("영화·철학·음악·책 같은 인문 영상입니다. 핵심 주장과 그 생각이 펼쳐지는 순서, 예로 든 작품, 남기는 질문을 정리하세요. "
               "원문 문장을 길게 옮기지 말고 짧게(한 문장 이하) 인용. "
               "extra = {\"media\": \"영화|철학|음악|책|기타\", \"works\": [언급한 작품·사상가], \"themes\": [다른 매체와 이어질 내용 주제 2~4개], "
               "\"card_news\": {\"title\": 카드뉴스 제목, \"cards\": [카드 4~6장의 한 줄씩 흐름]}}"),
    "문제 정의": ("사회 문제 영상입니다. 보험으로 풀 수 있는 문제인지 보려는 것이라, "
               "extra = {\"victim\": 누가 피해를 입나, \"loss\": 무엇을 잃나, \"freq_severity\": 얼마나 자주·크게, \"cost_bearer\": 지금 누가 비용을 내나, "
               "\"why_unsolved\": 왜 시장이 아직 못 풀었나, \"insurable_hint\": 보험으로 다룰 단서와 걸림돌} 를 채우세요."),
    "기타": "일반 영상입니다. 무엇을 말하는지, 왜 그런지, 무엇을 배울 수 있는지 정리하세요. extra = {} 여도 됩니다.",
}

OUT_SHAPE = """JSON 하나로만 답하세요 (한국어, 쉬운 말):
{"title_ko": 영상 제목의 한국어 뜻(이미 한국어면 그대로),
 "speaker": 말하는 사람·채널이 어떤 곳인지 한 줄,
 "duration_min": 영상 길이(분, 숫자),
 "one_line": 한 줄 요약,
 "summary": 5~10문장 요약 — 낯선 개념을 먼저 풀고, 영상의 논리를 순서대로 따라가 큰 그림으로 마무리,
 "concepts": [{"term": 용어, "explain": 기초부터 2~4문장}],
 "sections": [{"t": "mm:ss" 또는 "h:mm:ss" (영상 전체 기준 시작 시각), "heading": 소제목, "detail": 3~6문장}] — 영상 흐름 전체를 덮게,
 "claims": [{"claim": 주장, "evidence": 영상이 든 근거(없으면 '근거 없음'), "kind": "사실|의견|전망", "t": "mm:ss"}],
 "numbers": [{"what": 무엇의 숫자, "value": 값과 단위, "when": 기준 시점, "t": "mm:ss"}],
 "tickers": [회사 티커],
 "tags": [주제어 3~8개],
 "extra": 분야별 칸(아래 안내),
 "questions": [영상만으로는 확인되지 않아 더 찾아볼 것],
 "caution": 광고·과장·틀렸을 수 있는 대목(없으면 빈 글자)}"""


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

def _key() -> Optional[str]:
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


def _model() -> str:
    """무료 통로 설정(config ai_providers.json free_channels.gemini prefer)대로 가장 새 Flash. 목록을 못 받으면 기본값."""
    try:
        from app.modules.reference import free_llm as FL
        from app.modules.chat import models as M
        mid = FL.choose("gemini")
        if mid and not M.cooling(mid):
            return mid
        if mid:
            raise YtError(f"Gemini({mid}) 가 잠시 쉬는 중입니다 — {M.cooling(mid)}")
    except YtError:
        raise
    except Exception:   # noqa: BLE001
        pass
    return os.environ.get("ORCHESTRA_YT_MODEL") or "gemini-flash-latest"


class _HttpErr(Exception):
    def __init__(self, status: int, msg: str):
        super().__init__(msg)
        self.status = status


def _post(model: str, body: dict, timeout: float) -> dict:
    import httpx
    url = f"{GEMINI_BASE}/models/{model}:generateContent"
    try:
        r = httpx.post(url, headers={"x-goog-api-key": _key() or "", "Content-Type": "application/json"}, json=body,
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
        raise _HttpErr(r.status_code, str(msg)[:600])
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


def gemini(parts: list[dict], *, json_mode: bool = True, max_tokens: int = 24000, low_res: bool = True,
           timeout: float = 900, model: Optional[str] = None) -> tuple[Any, dict]:
    """Gemini 한 번 → (JSON 이면 dict, 아니면 글, {in, out, model})."""
    ok, why = ready()
    if not ok:
        raise YtError(why)
    model = model or _model()
    cfg: dict = {"maxOutputTokens": max_tokens, "temperature": 0.3}
    if json_mode:
        cfg["responseMimeType"] = "application/json"
    if low_res:
        cfg["mediaResolution"] = "MEDIA_RESOLUTION_LOW"
    body = {"contents": [{"role": "user", "parts": parts}], "generationConfig": cfg}
    for attempt in (1, 2):
        try:
            resp = _post(model, body, timeout)
            break
        except _HttpErr as e:
            low = str(e).lower()
            if attempt == 1 and e.status == 400 and "mediaresolution" in low.replace("_", ""):
                cfg.pop("mediaResolution", None)        # 그 모델이 낮은 화질 설정을 모르면 빼고 다시
                continue
            if e.status == 429 or e.status >= 500:   # 너무 긴 영상(400) 등은 모델 탓이 아니라 쉬게 하지 않음
                _cool(model, e)
            raise YtError(_friendly(e)) from None
    text, use = _text_of(resp)
    use["model"] = model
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
        return "Gemini 무료 한도에 걸렸습니다(분당 요청 또는 하루 유튜브 8시간) — 조금 뒤 다시 합니다. 원문: " + m[:160]
    if s in (500, 502, 503, 504):
        return "Gemini 가 지금 바쁩니다 — 조금 뒤 다시 합니다. 원문: " + m[:160]
    if s in (401, 403) and ("api key" in low or "permission" in low):
        return "Gemini 키가 틀렸거나 권한이 없습니다 (.env GEMINI_API_KEY)"
    if s == 400 and ("private" in low or "unavailable" in low or "not supported" in low and "video" in low):
        return "이 영상은 Gemini 가 볼 수 없습니다(비공개·일부 공개·연령 제한·지역 제한일 수 있음). 원문: " + m[:160]
    return f"Gemini 오류 {s}: {m[:300]}"


def _cool(model: str, e: "_HttpErr") -> None:
    try:
        from app.modules.chat import models as M, providers as P
        sw = P.switch_reason(e.status, str(e))
        if sw:
            M.cool(model, min(sw[1], 15 * 60) if e.status != 429 else sw[1], sw[0])
    except Exception:   # noqa: BLE001
        pass


def _rest_left() -> float:
    """쉬는 Gemini 모델이 풀리기까지 남은 초 (가장 긴 것)."""
    try:
        from app.modules.chat import models as M
        return max([v[0] - time.monotonic() for k, v in M._COOL.items() if "gemini" in k] or [0])
    except Exception:   # noqa: BLE001
        return 0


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
    who = f"제목: {meta.get('title') or '?'} / 채널: {meta.get('channel') or '?'}"
    seg = f"\n이번에는 영상의 {_hms(part[0])}~{_hms(part[1])} 구간만 봅니다(타임스탬프는 영상 전체 기준으로)." if part else ""
    return ("당신은 병철(응용통계학과, 보험 계리·상품개발 지망, 개념을 먼저 자세히 풀고 논리 순서대로 큰 그림으로 설명하는 것을 좋아함)을 위해 "
            "이 유튜브 영상을 보고 정리합니다. 영상 화면의 글자·표·그래프도 함께 읽으세요. 지어내지 말고 영상에 나온 것만, 모르면 모른다고.\n"
            f"{who}{seg}\n분야: {area} — {AREA_GUIDE.get(area, AREA_GUIDE['기타'])}\n"
            + (f"병철 메모(특히 볼 것): {note}\n" if note else "") + OUT_SHAPE)


def _hms(s: int) -> str:
    s = int(s)
    return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60}:{s % 60:02d}"


def _video_part(vid: str, start: Optional[int] = None, end: Optional[int] = None) -> dict:
    p: dict = {"file_data": {"file_uri": watch_url(vid)}}
    if start is not None:
        p["video_metadata"] = {"start_offset": f"{int(start)}s", "end_offset": f"{int(end)}s"}
    return p


def summarize(vid: str, area: str, note: Optional[str], meta: dict) -> tuple[dict, dict]:
    """→ (요약 dict, {in, out, model, chunks})."""
    try:
        d, use = gemini([_video_part(vid), {"text": _prompt(area, note, meta)}])
        use["chunks"] = 1
        return _clean(d), use
    except YtError as e:
        secs = _too_long(str(e))
        if not secs:
            raise
    # 너무 긴 영상: 1시간씩 잘라 보고 합침
    n = min(MAX_CHUNKS, max(2, -(-secs // CHUNK_S)))
    parts, tin, tout, model = [], 0, 0, None
    for i in range(n):
        a, b = i * CHUNK_S, (i + 1) * CHUNK_S
        try:
            d, use = gemini([_video_part(vid, a, b), {"text": _prompt(area, note, meta, (a, b))}])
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
                                   "sections 는 모두 이어 붙이고(시각 순서), summary·one_line·concepts 는 전체 기준으로 새로.\n"
                                   + _prompt(area, note, meta) + "\n\n" + json.dumps(parts, ensure_ascii=False)[:400000]}],
                         low_res=False)
    return _clean(merged), {"in": tin + use["in"], "out": tout + use["out"], "model": model or use["model"], "chunks": len(parts)}


def _clean(d: Any) -> dict:
    if not isinstance(d, dict):
        raise YtError("Gemini 답이 예상한 모양이 아닙니다")
    lst = lambda k: [x for x in (d.get(k) or []) if x] if isinstance(d.get(k), list) else []   # noqa: E731
    out = {k: lst(k) for k in ("concepts", "sections", "claims", "numbers", "questions")}
    out["tickers"] = sorted({str(t).strip().upper() for t in lst("tickers") if str(t).strip()})[:30]
    out["tags"] = [str(t).strip() for t in lst("tags") if str(t).strip()][:12]
    out["extra"] = d.get("extra") if isinstance(d.get("extra"), dict) else {}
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
    """대기열에 넣음 (같은 영상·같은 분야가 있으면 그것을 돌려주고, redo 면 다시 요약)."""
    if area not in AREAS:
        raise YtError(f"분야는 {AREAS} 중 하나")
    vid = video_id(url)
    have = _q("SELECT * FROM yt_notes WHERE video_id = ? AND area = ?", (vid, area))
    if have:
        h = have[0]
        if redo or h["state"] == "실패":
            _x("UPDATE yt_notes SET state = '대기', error = NULL, tries = 0, next_try = NULL, note = COALESCE(?, note), updated_at = ? WHERE id = ?",
               (note or None, _now(), h["id"]))
        elif note and note != h.get("note"):
            _x("UPDATE yt_notes SET note = ?, updated_at = ? WHERE id = ?", (note, _now(), h["id"]))
        return {**get(h["id"], full=False), "existed": True}
    nid = _x("INSERT INTO yt_notes (video_id, url, area, note, created_by, channel_ref) VALUES (?, ?, ?, ?, ?, ?)",
             (vid, watch_url(vid), area, (note or "").strip() or None, created_by, channel_ref))
    return {**get(nid, full=False), "existed": False}


def claim_next() -> Optional[dict]:
    c = _conn()
    try:
        with c:
            r = c.execute("SELECT * FROM yt_notes WHERE state = '대기' AND (next_try IS NULL OR next_try <= ?) "
                          "ORDER BY (channel_ref IS NOT NULL), id LIMIT 1",   # 병철이 직접 넣은 것 먼저, 채널 구독은 뒤에
                          (_now(),)).fetchone()
            if not r:
                return None
            c.execute("UPDATE yt_notes SET state = '도는 중', tries = tries + 1, updated_at = ? WHERE id = ?", (_now(), r["id"]))
            return dict(r)
    finally:
        c.close()


def process(r: dict) -> dict:
    """한 영상 요약 (일꾼 스레드)."""
    nid, vid = r["id"], r["video_id"]
    try:
        meta = oembed(vid)
        if meta.get("private") or meta.get("missing"):
            raise YtError(meta["error"])
        if meta.get("title"):
            _x("UPDATE yt_notes SET title = ?, channel = ?, thumb_url = ? WHERE id = ?", (meta["title"], meta.get("channel"), meta.get("thumb_url"), nid))
        d, use = summarize(vid, r["area"], r.get("note"), meta)
        old = _q("SELECT data FROM yt_notes WHERE id = ?", (nid,))
        qa = (json.loads(old[0]["data"] or "{}").get("qa") if old else None) or []
        body = {k: v for k, v in d.items() if k not in ("title_ko", "one_line", "summary", "duration_min")}
        body["qa"] = qa
        _x("UPDATE yt_notes SET state = '완료', error = NULL, next_try = NULL, title_ko = ?, one_line = ?, summary = ?, data = ?, duration_min = ?, "
           "model = ?, tokens_in = ?, tokens_out = ?, chunks = ?, updated_at = ?, done_at = ? WHERE id = ?",
           (d["title_ko"], d["one_line"], d["summary"], json.dumps(body, ensure_ascii=False), d["duration_min"], use["model"], use["in"], use["out"],
            use.get("chunks"), _now(), _now(), nid))
        _remember(nid)
    except Exception as e:   # noqa: BLE001 — 한 영상이 망가져도 일꾼은 계속
        msg = str(e) if isinstance(e, YtError) else f"{type(e).__name__}: {e}"
        resting = "쉬는 중" in msg            # 모델이 쉬는 중이면 시도 횟수로 세지 않고 풀릴 때까지 기다림
        tries = int(r.get("tries") or 0) + (0 if resting else 1)
        again = resting or (_retryable(msg) and tries < MAX_TRIES)
        wait = max(RETRY_MIN * 60, _rest_left()) if resting else RETRY_MIN * 60
        _x("UPDATE yt_notes SET state = ?, error = ?, tries = ?, next_try = ?, updated_at = ? WHERE id = ?",
           ("대기" if again else "실패", msg[:600], tries,
            (datetime.now() + timedelta(seconds=wait)).strftime("%Y-%m-%d %H:%M:%S") if again else None, _now(), nid))
    return get(nid, full=False)


def _remember(nid: int) -> None:
    """기억 저장소에 한 줄 (누가 무엇을 요약했나 — 다른 모듈에서도 검색되게)."""
    try:
        from app.core import memory
        from app.modules.chat import models as M
        r = get(nid, full=False)
        memory.add_note(who=M.who_for(f"gemini:{r.get('model')}") if r.get("model") else "claude", kind="수집",   # 요약을 쓴 것은 Gemini
                        stage="유튜브", body=f"[유튜브 · {r['area']}] {r.get('title') or r['video_id']} — {r.get('one_line') or ''}"[:900],
                        basis=f"{r['watch_url']} (Gemini 요약 #{nid})")
    except Exception:   # noqa: BLE001 — 기억 저장소 규칙에 막혀도 요약은 저장됨
        pass


def get(nid: int, full: bool = True) -> dict:
    r = _q("SELECT * FROM yt_notes WHERE id = ?", (nid,))
    if not r:
        raise YtNotFound(f"유튜브 요약 #{nid} 가 없습니다")
    return _row(r[0], full)


def listing(area: Optional[str] = None, q: Optional[str] = None, ticker: Optional[str] = None, limit: int = 60) -> dict:
    where, params = [], []
    if area:
        where.append("area = ?"); params.append(area)
    if q:
        where.append("(title LIKE ? OR title_ko LIKE ? OR one_line LIKE ? OR summary LIKE ? OR data LIKE ? OR note LIKE ? OR channel LIKE ?)")
        params += [f"%{q}%"] * 7
    if ticker:
        where.append("data LIKE ?"); params.append(f'%"{ticker.upper()}"%')
    rows = _q("SELECT * FROM yt_notes" + (" WHERE " + " AND ".join(where) if where else "")
              + " ORDER BY (state IN ('대기', '도는 중')) DESC, COALESCE(done_at, created_at) DESC LIMIT ?", (*params, limit))
    counts = {r["area"]: r["n"] for r in _q("SELECT area, COUNT(*) AS n FROM yt_notes GROUP BY area")}
    ok, why = ready()
    return {"items": [_row(r, full=False) for r in rows], "areas": AREAS, "counts": counts, "ready": ok, "why": why,
            "busy": any(r["state"] in ("대기", "도는 중") for r in rows)}


def set_note(nid: int, note: Optional[str] = None, area: Optional[str] = None) -> dict:
    get(nid, full=False)
    if area is not None and area not in AREAS:
        raise YtError(f"분야는 {AREAS} 중 하나")
    try:
        _x("UPDATE yt_notes SET note = COALESCE(?, note), area = COALESCE(?, area), updated_at = ? WHERE id = ?", (note, area, _now(), nid))
    except Exception as e:   # noqa: BLE001 — 같은 영상이 그 분야에 이미 있음
        raise YtError("그 분야에 이미 같은 영상 요약이 있습니다") from e
    return get(nid)


def delete(nid: int) -> None:
    get(nid, full=False)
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
    known = json.dumps({"title": r.get("title"), "summary": r.get("summary"), **{k: d.get(k) for k in ("concepts", "sections", "claims", "numbers", "extra")}},
                       ensure_ascii=False)[:60000]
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
    """서버가 켜질 때: 끊긴 '도는 중' → '대기'."""
    c = _conn()
    try:
        with c:
            return c.execute("UPDATE yt_notes SET state = '대기' WHERE state = '도는 중'").rowcount
    finally:
        c.close()


def brief(r: dict) -> dict:
    """MCP·대화용 짧은 모양."""
    d = r.get("data") or {}
    return {"id": r["id"], "state": r["state"], "area": r["area"], "url": r["watch_url"], "title": r.get("title"), "channel": r.get("channel"),
            "title_ko": r.get("title_ko"), "one_line": r.get("one_line"), "summary": r.get("summary"), "duration_min": r.get("duration_min"),
            "concepts": d.get("concepts"), "sections": d.get("sections"), "claims": d.get("claims"), "numbers": d.get("numbers"),
            "tickers": d.get("tickers"), "tags": d.get("tags"), "extra": d.get("extra"), "questions": d.get("questions"),
            "caution": d.get("caution"), "note": r.get("note"), "error": r.get("error"), "qa": d.get("qa")}
