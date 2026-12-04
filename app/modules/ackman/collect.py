"""에크먼 수집 파이프라인 (v65) — 깨지기 쉬운 통로(X 직접 긁기 · PSH 사이트 봇 크롤링)는 쓰지 않는다.

  A-1 SEC EDGAR 공식 API            → sec.py (13F · 13D → ackman_13f)
  A-2 구글 뉴스 RSS 에크먼 레이더   → 투자·매크로 발언만 (정치·대학·사회는 저장 전 폐기) → ackman_corpus(news_quote)
  A-3 유튜브 에크먼 자동 탐색기     → YouTube Data API v3 (.env YOUTUBE_API_KEY) 로 주 2회 탐색 + 처음 한 번 과거 장문 인터뷰 최대 15편
                                      ① 10분 미만 제외(CNBC·블룸버그 등 주요 금융 채널은 5분 이상) ② 제목·설명으로 비투자 영상 폐기
                                      ③ 이미 본 video_id 건너뜀 → 통과한 영상만 기존 유튜브 워터폴(Vertex → 유료 키 → 무료 키 → 자막)로 판독
  B   즉시 투입 (POST /api/ackman/add) : 유튜브 주소 · 기사 주소 · 복사한 X 스레드 글
  C   PDF 드롭박스 (inbox/ackman/)  : 주주서한·발표 덱 PDF → IB 판독기(ib_collect.read_document)를 다른 질문으로 재사용 → processed/ 로 옮김
갈래마다 격리 — 하나가 무너져도 나머지는 돈다. 성공·실패·폐기는 health_log(source='ackman.*').
v67: A-2·A-3·B 는 segments.py 로 세그먼트(시각·문단·문장)마다 라벨 → NOISE_* 만 버림 (섞인 영상·기사를 통째로 버리지 않음).
     C(inbox) 는 병철이 고른 1차 자료라 거르지 않고 꼭지 전부 저장 (쪽 범위 나눠 읽기 · 재시도 · 가벼운 모델 폴백).
"""
from __future__ import annotations

import json
import os
import re
import shutil
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Optional

from app.core.db import ROOT_DIR
from app.modules.ackman import llm as L
from app.modules.ackman import segments as SG
from app.modules.ackman import store as A

NEWS_QUERY = ('("Bill Ackman" OR "Pershing Square") (stock OR stake OR short OR Fed OR yields OR letter OR presentation) when:7d')
YT_QUERY = '"Bill Ackman" (interview OR CNBC OR Bloomberg OR "Pershing Square" OR investing)'
YT_API = "https://www.googleapis.com/youtube/v3"
INBOX_DIR = ROOT_DIR / "inbox" / "ackman"
DONE_DIR_NAME = "processed"
FILE_TYPES = {".pdf": "application/pdf", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}
MAX_FILE_MB = 18
MIN_SECS = 600            # 10분
MIN_SECS_MAJOR = 300      # 주요 금융 채널은 5분
BACKFILL_MAX = 15
SEARCH_EVERY_H = 84       # 주 2회 (3.5일)
NEWS_EVERY_H = 24
SEC_EVERY_H = 24

MAJOR_CHANNELS = ("cnbc", "bloomberg", "fox business", "yahoo finance", "reuters", "wall street journal", "wsj", "financial times",
                  "barron", "squawk", "marketwatch", "the economic club", "economic club of new york", "milken")
_POLITICS = re.compile(r"\b(politic\w*|election|elect\w*|trump|biden|harris|democrat\w*|republican\w*|gop|congress|senat\w*|israel\w*|gaza|"
                       r"hamas|antisemit\w*|harvard|universit\w*|campus|college|claudine gay|\bmit\b|upenn|penn\b|dei\b|diversity|"
                       r"immigra\w*|mamdani|mayor|plagiar\w*|neri oxman|free speech|woke|protest\w*|musk|x\.com|twitter feud)\b", re.I)
_INVEST = re.compile(r"\b(invest\w*|stock\w*|stake|short\w*|shares?|portfolio|pershing|hedge fund|fund\b|market\w*|fed\b|federal reserve|"
                     r"rates?\b|yield\w*|treasur\w*|bond\w*|econom\w*|inflation|recession|valuation|earnings|buy\w*|sell\w*|position|"
                     r"13f|activis\w*|ipo\b|closed-end|letter|presentation|chipotle|hilton|netflix|alphabet|google|amazon|uber|"
                     r"brookfield|howard hughes|fannie|freddie|nike|hertz|microsoft|meta\b|restaurant brands|canadian pacific|"
                     r"lowe'?s|universal music|psh|tariff\w*|mortgage|housing|bank\w*|credit|cds)\b", re.I)

SRC_NEWS = "ackman.news"
SRC_YT = "ackman.youtube"
SRC_ADD = "ackman.add"
SRC_INBOX = "ackman.inbox"

Fetch = Callable[[str], bytes]


def _E():
    from app.modules.evidence import store as E
    return E


def _rid() -> str:
    return "ack" + datetime.now().strftime("%m%d%H%M%S")


# ---------------------------------------------------------------- 거르기 (정치·대학·사회 폐기)
def prefilter(text: str) -> str:
    """규칙으로 먼저: 'keep'(투자 낱말만) · 'discard'(정치·사회 낱말만, 또는 둘 다 없음) · 'maybe'(둘 다 — LLM 에게)."""
    pol, inv = bool(_POLITICS.search(text or "")), bool(_INVEST.search(text or ""))
    if inv and not pol:
        return "keep"
    if pol and inv:
        return "maybe"
    return "discard"


FILTER_PROMPT = """아래는 빌 애크먼(Bill Ackman)·퍼싱 스퀘어(Pershing Square)에 관한 {kind} 목록입니다.
투자·종목·지분·숏·포트폴리오·시장·매크로(연준·금리·국채 수익률·경기) 이야기가 조금이라도 들어 있으면 keep=true 입니다
(정치·대학 이야기와 섞여 있어도 keep=true — 섞인 부분은 다음 단계에서 세그먼트로 나눠 정치·대학 부분만 버립니다).
정치·선거·대학·캠퍼스·사회 논쟁·개인사'만' 있을 때 keep=false 입니다.
JSON 하나로만: {{"items": [{{"i": 번호, "keep": true|false, "category": "macro|company|valuation|governance|post_mortem",
 "tickers": [미국 티커, 없으면 []], "summary_ko": "투자·매크로 부분만 한국어 한 문장 요약 (정치·대학 부분은 빼고, 지어내지 말 것)", "why": "짧은 이유"}}]}}
목록:
{rows}"""


def llm_filter(items: list[dict], kind: str) -> dict[int, dict]:
    """[{i, text}] → {i: {keep, category, tickers, summary_ko}}. LLM 이 막히면 {} (부른 쪽이 규칙만으로)."""
    if not items:
        return {}
    rows = "\n".join(f"{it['i']}. {it['text'][:500]}" for it in items[:40])
    body = L.opt(L.light_json, FILTER_PROMPT.format(kind=kind, rows=rows), what=f"에크먼 {kind} 거르기", task="ackman.filter")
    if not body:
        return {}
    data = body[0] if isinstance(body, tuple) else body
    out = {}
    for r in (data.get("items") if isinstance(data, dict) else data) or []:
        try:
            out[int(r.get("i"))] = r
        except (TypeError, ValueError, AttributeError):
            continue
    return out


def _cat(v: Any, text: str = "") -> str:
    v = str(v or "").strip().lower()
    if v in A.CATEGORIES:
        return v
    low = (text or "").lower()
    if re.search(r"mistake|lesson|lost|loss|실수|반성|손실|손절", low):
        return "post_mortem"
    if re.search(r"\bfed\b|rates?|yield|treasur|inflation|econom|recession|금리|연준|국채|경기|매크로|물가", low):
        return "macro"
    if re.search(r"board|proxy|activis|governance|ceo|이사회|행동주의|지배구조|경영진", low):
        return "governance"
    if re.search(r"valuation|multiple|cheap|undervalued|p/?e|배수|밸류|저평가", low):
        return "valuation"
    return "company"


# ---------------------------------------------------------------- A-2 구글 뉴스 레이더
def news_fetch(url: str) -> bytes:
    from app.modules.evidence import ib_collect as IB
    return IB._fetch(url)


def run_news(get: Optional[Fetch] = None, run_id: Optional[str] = None) -> dict:
    from app.modules.evidence import ib_collect as IB
    E = _E()
    get = get or news_fetch
    out = {"seen": 0, "kept": 0, "discarded": 0, "made": 0}
    items = IB.parse_feed(get(IB.google_news_url(NEWS_QUERY)))
    fresh = [it for it in items if not A.seen("news:" + it["url"])]
    out["seen"] = len(fresh)
    pre = {i: prefilter(f"{it['title']} {it.get('summary') or ''}") for i, it in enumerate(fresh)}
    ask = [{"i": i, "text": f"{it['title']} — {it.get('summary') or ''} ({it.get('publisher') or ''})"}
           for i, it in enumerate(fresh) if pre[i] != "discard"]
    dec = llm_filter(ask, "뉴스 제목")
    out["segmented"] = 0
    for i, it in enumerate(fresh):
        d = dec.get(i)
        keep = pre[i] == "keep" if d is None else bool(d.get("keep")) and pre[i] != "discard"
        key = "news:" + it["url"]
        text = f"{it['title']} — {it.get('summary') or ''}".strip(" —")
        seg_log, clean = None, ""
        if pre[i] == "maybe" and (keep or d is None):
            # v67: 투자와 정치·대학이 섞인 기사 → 문장 세그먼트로 나눠 NOISE_* 만 버림 (기사 통째로 버리거나 통째로 담지 않음)
            res = SG.refine(SG.split_sentences(text), "뉴스 기사(제목·요약)")
            seg_log = {"labels": res["labels"], "items": res["log"]}
            out["segmented"] += 1
            if res["kept"]:
                keep, clean = True, " ".join(s["text"] for s in res["kept"])
            elif res["llm"] or not (d and d.get("keep")):
                keep = False          # 분류 모델이 전부 노이즈라 했거나, 모델 없이 규칙으로도 투자 문장을 못 찾음
            E.log_health(SRC_NEWS, "info", f"섞인 기사 세그먼트 정제{'' if keep else '(남은 것 없음 → 아래에서 폐기)'}: {SG.summary_line(res)} — {it['title'][:100]}",
                         {"url": it["url"]}, run_id=run_id)
        if not keep:
            out["discarded"] += 1
            A.mark(key, "news", "discard", {"title": it["title"]})
            E.log_health(SRC_NEWS, "discard", f"비투자(정치·대학·사회) 기사 폐기: {it['title'][:120]}", {"url": it["url"]}, run_id=run_id)
            continue
        out["kept"] += 1
        r = A.add_entry(it["title"], "news_quote", summary=str((d or {}).get("summary_ko") or clean or it.get("summary") or it["title"]),
                        published_at=it.get("published"), tickers=(d or {}).get("tickers") or IB.find_tickers(clean or text, {}),
                        category=_cat((d or {}).get("category"), clean or text), outcome="na",
                        key_quotes=[], source_url_or_path=it["url"], origin="news", dedup_key="news:" + it["url"], segments=seg_log)
        out["made"] += int(r["created"])
        A.mark(key, "news", "done", {"title": it["title"], "corpus_id": r["id"]})
    E.log_health(SRC_NEWS, "info", f"뉴스 {out['seen']}건 → 저장 {out['made']} · 폐기 {out['discarded']}", run_id=run_id)
    A.meta_set("last_news", A.now())
    return out


# ---------------------------------------------------------------- A-3 유튜브 탐색기
def _yt_key() -> str:
    k = (os.environ.get("YOUTUBE_API_KEY") or "").strip()
    if not k:
        raise RuntimeError(".env 에 YOUTUBE_API_KEY 가 없음 (YouTube Data API v3 키)")
    return k


def yt_get(path: str, params: dict) -> dict:
    """YouTube Data API 한 번. 오류 글에서 키는 지운다. 테스트는 이 함수를 바꾼다."""
    import httpx
    key = _yt_key()
    r = httpx.get(f"{YT_API}/{path}", params={**params, "key": key}, timeout=30)
    if r.status_code >= 400:
        msg = r.text.replace(key, "***")[:300]
        raise RuntimeError(f"YouTube API {r.status_code}: {msg}")
    return r.json()


def iso_secs(d: str) -> int:
    m = re.fullmatch(r"P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", d or "")
    if not m:
        return 0
    dd, h, mi, s = (int(x or 0) for x in m.groups())
    return dd * 86400 + h * 3600 + mi * 60 + s


def is_major(channel: str) -> bool:
    low = (channel or "").lower()
    return any(c in low for c in MAJOR_CHANNELS)


def long_enough(secs: int, channel: str) -> bool:
    return secs >= (MIN_SECS_MAJOR if is_major(channel) else MIN_SECS)


def yt_search(backfill: bool = False, get: Optional[Callable[[str, dict], dict]] = None) -> list[dict]:
    """→ [{video_id, title, description, channel, published, secs}] (길이까지 붙인 후보)."""
    get = get or yt_get
    params = {"part": "snippet", "q": YT_QUERY, "type": "video", "maxResults": 50, "relevanceLanguage": "en"}
    if backfill:
        params.update(order="viewCount", videoDuration="long")
    else:
        params.update(order="date", publishedAfter=(datetime.now(timezone.utc) - timedelta(days=8)).strftime("%Y-%m-%dT%H:%M:%SZ"))
    res = get("search", params)
    cands = []
    for it in res.get("items") or []:
        vid = (it.get("id") or {}).get("videoId")
        sn = it.get("snippet") or {}
        if vid:
            cands.append({"video_id": vid, "title": sn.get("title") or "", "description": sn.get("description") or "",
                          "channel": sn.get("channelTitle") or "", "published": (sn.get("publishedAt") or "")[:19].replace("T", " ")})
    if cands:
        det = get("videos", {"part": "contentDetails,snippet", "id": ",".join(c["video_id"] for c in cands)})
        info = {v["id"]: v for v in det.get("items") or []}
        for c in cands:
            v = info.get(c["video_id"]) or {}
            c["secs"] = iso_secs((v.get("contentDetails") or {}).get("duration") or "")
            c["description"] = ((v.get("snippet") or {}).get("description") or c["description"])[:1500]
    return cands


def screen_videos(cands: list[dict], run_id: Optional[str] = None, limit: Optional[int] = None) -> dict:
    """① 길이 ② 제목·설명 거르기(규칙 → LLM) ③ 중복 video_id → 통과분은 ackman_seen(queued)."""
    E = _E()
    out = {"candidates": len(cands), "short": 0, "dup": 0, "offtopic": 0, "queued": 0}
    left = []
    for c in cands:
        if A.seen("yt:" + c["video_id"]):
            out["dup"] += 1
            continue
        if not long_enough(int(c.get("secs") or 0), c.get("channel") or ""):
            out["short"] += 1
            A.mark("yt:" + c["video_id"], "yt", "discard", {"title": c["title"], "why": "short", "secs": c.get("secs")})
            E.log_health(SRC_YT, "discard", f"짧은 영상 제외({int(c.get('secs') or 0) // 60}분, {c.get('channel')}): {c['title'][:100]}",
                         {"video": c["video_id"]}, run_id=run_id)
            continue
        left.append(c)
    pre = {i: prefilter(f"{c['title']} {c['description'][:600]}") for i, c in enumerate(left)}
    dec = llm_filter([{"i": i, "text": f"{c['title']} | {c['channel']} | {c['description'][:300]}"}
                      for i, c in enumerate(left) if pre[i] != "discard"], "유튜브 영상 제목·설명")
    for i, c in enumerate(left):
        d = dec.get(i)
        # v67: 투자와 정치·대학이 섞인 영상(maybe)은 통째로 버리지 않고 대기열로 — 판독 뒤 세그먼트 정제가 노이즈만 버린다.
        #      투자 낱말이 전혀 없는 영상(discard)이나, 모델이 '투자 이야기가 전혀 없다'고 한 영상만 여기서 폐기.
        keep = False if pre[i] == "discard" else (True if d is None else bool(d.get("keep")))
        if not keep:
            out["offtopic"] += 1
            A.mark("yt:" + c["video_id"], "yt", "discard", {"title": c["title"], "why": "offtopic"})
            E.log_health(SRC_YT, "discard", f"비투자 영상 폐기: {c['title'][:120]}", {"video": c["video_id"]}, run_id=run_id)
            continue
        if limit is not None and out["queued"] >= limit:
            break
        A.mark("yt:" + c["video_id"], "yt", "queued", {**c, "category": (d or {}).get("category"), "mixed": pre[i] == "maybe"})
        out["queued"] += 1
    return out


def run_youtube_search(backfill: bool = False, get=None, run_id: Optional[str] = None) -> dict:
    cands = yt_search(backfill, get)
    out = screen_videos(cands, run_id, limit=BACKFILL_MAX if backfill else None)
    if backfill:
        A.meta_set("yt_backfill_done", A.now())
    A.meta_set("last_yt_search", A.now())
    _E().log_health(SRC_YT, "info", f"유튜브 {'백필' if backfill else '정기'} 탐색: 후보 {out['candidates']} → 대기 {out['queued']} "
                    f"(짧음 {out['short']} · 중복 {out['dup']} · 비투자 {out['offtopic']})", run_id=run_id)
    return out


def summarize_video(vid: str, note: str) -> tuple[dict, dict]:
    """기존 유튜브 워터폴로 영상 한 편 → (요약 dict, use). Vertex → 유료 키 → 무료 키, 셋 다 막히면 자막 + 무료 LLM."""
    from app.modules.youtube import store as S
    meta = S.oembed(vid)
    if meta.get("private") or meta.get("missing"):
        raise RuntimeError(meta.get("error") or "볼 수 없는 영상")
    info = S.video_info(vid)
    meta.update({"secs": info.get("secs"), "live": info.get("live"), "published": info.get("published")})
    with S.waterfall_lane(True):
        try:
            d, use = S.summarize(vid, ["금융"], note, meta)
            use["via"] = "영상"
        except Exception as e:   # noqa: BLE001 — 워터폴 ④ 자막
            d, use = S._subs_fallback(vid, {"note": note, "area": "금융", "want": json.dumps(["금융"], ensure_ascii=False)}, meta)
            use = dict(use or {}, via="자막", video_error=str(e)[:200])
    d["_meta"] = {"title": meta.get("title"), "channel": meta.get("channel"), "published": meta.get("published")}
    return d, use


VIDEO_NOTE = ("빌 애크먼(퍼싱 스퀘어) 인터뷰·발표. 그의 투자 논리(종목·밸류에이션·매크로·지배구조), 숫자, 과거 실수에 대한 반성, "
              "그가 직접 한 말(정확한 문장)을 중심으로. sections 는 주제가 바뀔 때마다 시각(t)과 함께 나누고, "
              "정치·대학·사회 이야기가 나오면 투자 이야기와 한 섹션에 섞지 말고 따로 짧은 섹션으로 두기 (뒤에서 그 섹션만 걸러냄).")


def entry_from_video(vid: str, d: dict, info: dict, res: Optional[dict] = None) -> dict:
    """v67: 판독 결과를 세그먼트(시각별 sections + 그가 한 말 claims)로 나눠 NOISE_* 를 버리고 남은 것만 코퍼스 한 줄로.
    남은 세그먼트가 없으면 {"id": None, "created": False, "discarded": True}."""
    m = d.get("_meta") or {}
    title = info.get("title") or m.get("title") or d.get("title_ko") or vid
    res = res or SG.refine(SG.split_video(d), "인터뷰 영상", default_keep=True)
    body = [s for s in res["kept"] if s.get("kind") != "claim"]
    if not body:
        return {"id": None, "created": False, "discarded": True, "segments": res}
    noisy = bool(res["dropped"])
    one = d.get("one_line") if d.get("one_line") and not noisy else ""      # 한 줄 요약에 정치 이야기가 섞였을 수 있어 노이즈가 있으면 뺌
    summary = (one + "\n" if one else "") + SG.joined(body)
    quotes = [s["text"] for s in res["kept"] if s.get("kind") == "claim"][:8]
    cat = info.get("category") if info.get("category") in A.CATEGORIES else SG.main_category(body, _cat(None, summary))
    r = A.add_entry(title, "interview", summary=summary, published_at=info.get("published") or m.get("published"), tickers=d.get("tickers"),
                    category=_cat(cat, summary), outcome="na", key_quotes=quotes,
                    source_url_or_path=f"https://www.youtube.com/watch?v={vid}", origin="youtube", dedup_key="yt:" + vid,
                    segments={"labels": res["labels"], "items": res["log"]})
    return {**r, "segments": res}


def process_videos(limit: int = 2, run_id: Optional[str] = None, summarize: Callable = None) -> dict:
    """대기 중인 영상 몇 편을 판독해 코퍼스로. 실패는 3번까지 다시 (그 뒤 failed)."""
    E = _E()
    summarize = summarize or summarize_video
    out = {"done": 0, "failed": 0, "ids": []}
    for r in A.queued("yt", limit):
        vid = r["key"].split(":", 1)[1]
        try:
            d, use = summarize(vid, VIDEO_NOTE)
            got = entry_from_video(vid, d, r["info"])
            seg = got.get("segments") or {}
            if got.get("discarded"):
                A.mark(r["key"], "yt", "discard", {**r["info"], "why": "all_noise", "labels": seg.get("labels")})
                out["discarded"] = out.get("discarded", 0) + 1
                E.log_health(SRC_YT, "discard", f"영상 세그먼트가 모두 노이즈 → 저장 안 함: {SG.summary_line(seg)} — {r['info'].get('title', '')[:80]}",
                             {"video": vid}, run_id=run_id)
                continue
            A.mark(r["key"], "yt", "done", {**r["info"], "corpus_id": got["id"], "via": use.get("via"), "model": use.get("model"),
                                            "labels": seg.get("labels")})
            out["done"] += 1
            out["ids"].append(got["id"])
            E.log_health(SRC_YT, "info", f"영상 판독 → 코퍼스 #{got['id']} ({use.get('via')}, {use.get('model')}) · {SG.summary_line(seg)}: "
                         f"{r['info'].get('title', '')[:80]}", {"video": vid}, run_id=run_id)
        except Exception as e:   # noqa: BLE001 — 한 편이 망가져도 다음 편은 계속
            fails = int(r.get("tries") or 0) + 1
            A.mark(r["key"], "yt", "queued" if fails < 3 else "failed", None, f"{type(e).__name__}: {str(e)[:300]}", bump=True)
            out["failed"] += 1
            E.log_health(SRC_YT, "error", f"영상 판독 실패({fails}/3) {vid}: {type(e).__name__}: {str(e)[:250]}", {"video": vid}, run_id=run_id)
    return out


# ---------------------------------------------------------------- B 즉시 투입
EXTRACT_PROMPT = """아래는 빌 애크먼(Bill Ackman, 퍼싱 스퀘어)이 쓰거나 말한 글, 또는 그에 관한 기사입니다 ({hint}).
글에 실제로 있는 것만 뽑아 JSON 하나로 답하세요 (지어내지 말 것):
{{"is_investing": true|false (투자·종목·시장·매크로 이야기면 true, 정치·대학·사회 이야기뿐이면 false),
 "title": "한국어 제목 (짧게)", "published": "YYYY-MM-DD 또는 \\"\\"",
 "tickers": [미국 티커], "category": "macro|company|valuation|governance|post_mortem",
 "outcome": "win|loss|ongoing|na" (이미 끝난 투자의 결과를 말할 때만 win/loss),
 "summary": "한국어 3~6문장 요약 — 그의 논리·숫자·근거",
 "key_quotes": ["원문 그대로 짧은 인용 (영어면 영어 그대로, 글자 하나도 바꾸지 말 것) 최대 5개"]}}
글:
{text}"""


def _norm_space(s: str) -> str:
    return re.sub(r"\s+", " ", s or "").strip()


def verified_quotes(quotes: Any, text: str) -> list[str]:
    """원문에 글자 그대로 있는 인용만 남긴다 (공백 차이는 봐줌) — 지어낸 인용을 막으려고."""
    src = _norm_space(text).lower()
    out = []
    for q in quotes or []:
        qs = _norm_space(str(q)).strip('"“”')
        if len(qs) >= 8 and qs.lower() in src:
            out.append(qs[:400])
    return out[:5]


def extract_entry(text: str, hint: str, source: str, *, source_type: str, origin: str, published: Optional[str] = None,
                  title_hint: Optional[str] = None) -> dict:
    """글 → (v67) 문단 세그먼트 정제(NOISE_* 만 버림) → LLM 추출 → 코퍼스 한 줄. LLM 이 막히면 규칙으로 (제목·앞부분 요약)."""
    E = _E()
    res = SG.refine(SG.split_text(text), hint, default_keep=True)
    seg_log = {"labels": res["labels"], "items": res["log"]}
    if not res["kept"]:
        E.log_health(SRC_ADD, "discard", f"세그먼트가 모두 노이즈(정치·대학·사회) → 저장 안 함: {SG.summary_line(res)} — {(title_hint or text)[:100]}",
                     {"source": source[:200]})
        return {"id": None, "created": False, "discarded": True, "labels": res["labels"]}
    if res["dropped"]:
        text = "\n\n".join(s["text"] for s in res["kept"])      # 투자·매크로·기업·지배구조 문단만 남긴 글로 추출
        E.log_health(SRC_ADD, "info", f"섞인 글 세그먼트 정제: {SG.summary_line(res)} — {(title_hint or text)[:80]}", {"source": source[:200]})
    body = L.opt(L.light_json, EXTRACT_PROMPT.format(hint=hint, text=text[:60000]), what=f"에크먼 자료 추출 {hint}",
                 task="ackman.extract")
    d = (body[0] if isinstance(body, tuple) else body) if body else None
    if isinstance(d, dict) and d.get("is_investing") is False and prefilter(text[:4000]) != "keep":
        E.log_health(SRC_ADD, "discard", f"투자 이야기가 아니라 저장하지 않음: {(title_hint or text)[:100]}", {"source": source[:200]})
        return {"id": None, "created": False, "discarded": True}
    if not isinstance(d, dict):
        d = {}
    title = str(d.get("title") or title_hint or _norm_space(text)[:80]).strip() or "에크먼 자료"
    r = A.add_entry(title, source_type, summary=str(d.get("summary") or _norm_space(text)[:800]),
                    published_at=str(d.get("published") or published or "")[:10] or None,
                    tickers=d.get("tickers") or [], category=_cat(d.get("category"), text),
                    outcome=str(d.get("outcome") or "na"), key_quotes=verified_quotes(d.get("key_quotes"), text),
                    source_url_or_path=source, origin=origin, dedup_key=A.make_key(origin, source if source.startswith("http") else text[:2000]),
                    segments=seg_log)
    return {**r, "llm": bool(body), "labels": res["labels"]}


YT_URL = re.compile(r"(?:youtube\.com/(?:watch\?v=|shorts/|live/|embed/)|youtu\.be/)([A-Za-z0-9_-]{11})")


def add(url: Optional[str] = None, text: Optional[str] = None, title: Optional[str] = None, source_type: Optional[str] = None,
        fetch_text: Optional[Callable[[str], dict]] = None) -> dict:
    """Track B — 유튜브 주소는 대기열에 넣고 바로 한 편 판독(뒤에서), 기사 주소는 본문을 읽어 추출, 글(X 스레드 등)은 바로 추출."""
    E = _E()
    url = (url or "").strip()
    text = (text or "").strip()
    if not url and re.match(r"^https?://\S+$", text):
        url, text = text, ""
    if not url and not text:
        raise ValueError("url 또는 text 중 하나를 주세요")
    if url:
        m = YT_URL.search(url)
        if m:
            vid = m.group(1)
            s = A.seen("yt:" + vid)
            if s and s["status"] == "done":
                return {"kind": "youtube", "video_id": vid, "status": "already", "corpus_id": (s.get("info") or {}).get("corpus_id")}
            A.mark("yt:" + vid, "yt", "queued", {"title": title or "", "manual": True, "category": None})
            started = start_videos_background()
            E.log_health(SRC_ADD, "info", f"유튜브 즉시 투입: {vid}", {"video": vid})
            return {"kind": "youtube", "video_id": vid, "status": "queued", "started": started}
        if A.seen("url:" + url) and (A.seen("url:" + url) or {}).get("status") == "done":
            return {"kind": "article", "status": "already", "corpus_id": (A.seen("url:" + url).get("info") or {}).get("corpus_id")}
        if fetch_text is None:
            from app.modules.reference import reading as R
            fetch_text = R.fetch_web_text
        page = fetch_text(url)
        body = page.get("text") or page.get("body") or page.get("content") or ""
        if len(body.strip()) < 200:
            raise ValueError("본문을 읽지 못했습니다 (로그인·자바스크립트 페이지) — 본문을 복사해 text 로 넣어 주세요")
        r = extract_entry(body, "기사", url, source_type=source_type if source_type in A.SOURCE_TYPES else "news_quote",
                          origin="add", published=page.get("published"), title_hint=title or page.get("title"))
        if r.get("id"):
            A.mark("url:" + url, "url", "done", {"corpus_id": r["id"]})
        return {"kind": "article", **r}
    st = source_type if source_type in A.SOURCE_TYPES else "news_quote"
    r = extract_entry(text, "복사한 글(X 스레드 등)", "text:" + A.make_key(text[:4000])[:16], source_type=st, origin="add", title_hint=title)
    return {"kind": "text", **r}


# ---------------------------------------------------------------- C PDF 드롭박스
READ_PROMPT = """첨부는 빌 애크먼의 퍼싱 스퀘어 주주서한(letter) · 연간/분기 보고서 · 투자 발표 덱(deck) 입니다.
병철이 직접 골라 넣은 1차 원천 자료이므로 아무것도 거르지 말고, 문서의 의미 있는 꼭지를 '전부' 빠짐없이 옮기세요 — 지어내지는 말 것.
꼭지(section) 종류: philosophy(투자 철학·원칙) · portfolio_review(포트폴리오 리뷰·성과·비중 변화) · company(개별 기업 논리) ·
macro(매크로 견해·금리·헤지) · risk(리스크·불확실성 설명) · governance(지배구조·행동주의·경영진) · post_mortem(실수·반성) · other(그 밖의 의미 있는 내용).
JSON 하나로만 답하세요:
{"doc_type": "letter" | "deck", "title": 문서 제목(원문), "published": "YYYY-MM-DD" 또는 "",
 "entries": [{"title": 한국어 제목, "section": 위 꼭지 종류 하나, "tickers": [미국 티커], "category": "macro|company|valuation|governance|post_mortem",
              "outcome": "win|loss|ongoing|na" (이미 끝난 투자의 결과를 서술할 때만 win/loss — 실수·반성 서술은 post_mortem+loss),
              "summary": 한국어 3~8문장 (논리·숫자·근거 빠짐없이), "key_quotes": [원문 그대로 짧은 인용, 최대 4개]}]}
종목 하나·주제 하나 = entry 하나, 최대 40개. 투자 철학·포트폴리오 리뷰·매크로·리스크·지배구조 논의도 모두 entry 로 (폐기 없음)."""
READ_PROMPT_LIGHT = """첨부는 빌 애크먼의 퍼싱 스퀘어 주주서한·보고서·발표 덱입니다 (가벼운 모델로 다시 읽기). 거르지 말고 꼭지마다 하나씩 옮기세요 — 지어내지 말 것.
JSON 하나로만: {"doc_type": "letter"|"deck", "title": 원문 제목, "published": "YYYY-MM-DD" 또는 "",
 "entries": [{"title": 한국어 제목, "section": "philosophy|portfolio_review|company|macro|risk|governance|post_mortem|other",
              "tickers": [티커], "category": "macro|company|valuation|governance|post_mortem", "outcome": "win|loss|ongoing|na",
              "summary": 한국어 2~5문장, "key_quotes": []}]}  entry 최대 25개."""
PAGES_PER_PASS = 20        # 긴 PDF 는 이 쪽수씩 나눠 여러 번 읽음 (한 번에 다 담다 답이 잘리거나 JSON 이 깨지는 것 막기)
MAX_PASSES = 8
MAX_ENTRIES = 200
SECTION_CATEGORY = {"philosophy": "valuation", "portfolio_review": "company", "company": "company", "macro": "macro",
                    "risk": "macro", "governance": "governance", "post_mortem": "post_mortem"}


def pdf_pages(data: bytes) -> int:
    """PDF 쪽수 어림 (/Type /Page 개수 — 압축된 PDF 면 0, 그땐 한 번에 읽음)."""
    return len(re.findall(rb"/Type\s*/Page(?![a-zA-Z])", data or b""))


def page_ranges(n: int, per: int = PAGES_PER_PASS) -> list[Optional[tuple[int, int]]]:
    if n <= per:
        return [None]
    return [(a, min(n, a + per - 1)) for a in range(1, n + 1, per)][:MAX_PASSES]


def _read_once(reader: Callable, data: bytes, mime: str, name: str, prompt: str, what: str, light: bool) -> tuple[dict, str]:
    kw = {"models_first": L.LIGHT_MODELS, "max_tokens": 8192} if light else {"max_tokens": 16384}
    try:
        body, lane = reader(data, mime, name, prompt=prompt, what=what, **kw)
    except TypeError:      # 옛 모양 판독기(prompt·what 만 받음)
        body, lane = reader(data, mime, name, prompt=prompt, what=what)
    if not isinstance(body, dict):
        raise RuntimeError("답이 JSON 이 아님")
    return body, f"{lane}{'·light' if light else ''}"


def read_with_retry(reader: Callable, data: bytes, mime: str, name: str, rng: Optional[tuple[int, int]] = None,
                    run_id: Optional[str] = None) -> tuple[dict, str, list[str]]:
    """한 덩어리(쪽 범위) 판독: ① 기본 판독 ② 같은 것 한 번 더 ③ 가벼운 모델(Hydrogen → Flash)로 짧게. → (답, 통로, 실패 기록). 모두 막히면 RuntimeError."""
    scope = f"\n\n이번에는 {rng[0]}~{rng[1]}쪽만 읽으세요 (다른 쪽은 따로 읽습니다)." if rng else ""
    errs: list[str] = []
    for attempt, light in ((1, False), (2, False), (3, True)):
        try:
            body, lane = _read_once(reader, data, mime, name, (READ_PROMPT_LIGHT if light else READ_PROMPT) + scope,
                                    f"에크먼 inbox {name}{f' p{rng[0]}-{rng[1]}' if rng else ''}{' (가벼운 모델)' if light else ''}", light)
            if body.get("entries") or attempt == 3:
                return body, lane, errs
            errs.append(f"{attempt}차: entries 가 비었음")
        except Exception as e:   # noqa: BLE001 — 다음 시도
            errs.append(f"{attempt}차: {type(e).__name__}: {str(e)[:200]}")
            _E().log_health(SRC_INBOX, "warn", f"{name}{f' {rng[0]}~{rng[1]}쪽' if rng else ''} 판독 {attempt}차 실패 → "
                            f"{ {1: '다시', 2: '가벼운 모델로'}.get(attempt, '포기')}: {str(e)[:200]}", {"file": name}, run_id=run_id)
    raise RuntimeError("판독 3번 모두 실패 — " + " / ".join(errs))


def inbox_files(folder: Optional[Path] = None) -> list[Path]:
    folder = folder or INBOX_DIR
    folder.mkdir(parents=True, exist_ok=True)
    (folder / DONE_DIR_NAME).mkdir(exist_ok=True)
    return sorted(p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in FILE_TYPES and not p.name.startswith(("_", ".", "~")))


def _move_done(p: Path) -> str:
    done = p.parent / DONE_DIR_NAME
    done.mkdir(parents=True, exist_ok=True)
    dest = done / p.name
    if dest.exists():
        dest = done / f"{p.stem}_{datetime.now():%Y%m%d%H%M%S}{p.suffix}"
    shutil.move(str(p), str(dest))
    return str(dest)


def process_pdf(p: Path, reader: Optional[Callable] = None, run_id: Optional[str] = None) -> dict:
    import hashlib
    E = _E()
    data = p.read_bytes()
    sha = hashlib.sha1(data).hexdigest()
    key = "file:" + sha
    s = A.seen(key)
    if s and s["status"] == "done":
        moved = _move_done(p)
        E.log_health(SRC_INBOX, "discard", f"{p.name}: 이미 읽은 파일과 같은 내용", {"file": p.name}, run_id=run_id)
        return {"file": p.name, "status": "duplicate", "moved_to": moved}
    if len(data) > MAX_FILE_MB * 1024 * 1024:
        E.log_health(SRC_INBOX, "discard", f"{p.name}: {MAX_FILE_MB}MB 넘음 — 나눠서 넣어 주세요", {"file": p.name}, run_id=run_id)
        return {"file": p.name, "status": "too_big"}
    if reader is None:
        from app.modules.evidence import ib_collect as IB
        reader = IB.read_document
    # v67: 병철이 직접 넣은 1차 자료 → 비투자 노이즈 거르기(세그먼트 정제) 없이 의미 있는 꼭지 전부 저장.
    #      긴 PDF 는 쪽 범위로 나눠 여러 번 읽고, 덩어리마다 ① 기본 ② 다시 ③ 가벼운 모델 순으로 자동 재시도.
    mime = FILE_TYPES[p.suffix.lower()]
    ranges = page_ranges(pdf_pages(data)) if mime == "application/pdf" else [None]
    bodies, lanes, fails = [], [], []
    for rng in ranges:
        try:
            body, lane, errs = read_with_retry(reader, data, mime, p.name, rng, run_id)
            bodies.append((rng, body))
            lanes.append(lane)
            if errs:
                fails.extend(errs)
        except Exception as e:   # noqa: BLE001 — 한 덩어리가 끝내 실패해도 다른 덩어리는 저장
            fails.append(f"{rng}: {str(e)[:300]}")
            if len(ranges) == 1:
                raise
    if not bodies:
        raise RuntimeError(f"모든 쪽 범위 판독 실패 — {' / '.join(fails)[:400]}")
    head = bodies[0][1]
    doc = str(head.get("doc_type") or "").lower()
    st = doc if doc in ("letter", "deck") else ("deck" if "deck" in p.name.lower() or "present" in p.name.lower() else "letter")
    published = str(next((b.get("published") for _, b in bodies if b.get("published")), "") or "")[:10] or None
    doc_title = str(next((b.get("title") for _, b in bodies if b.get("title")), "") or p.stem)
    rel = f"inbox/ackman/{DONE_DIR_NAME}/{p.name}"
    made = existed = 0
    sections: dict[str, int] = {}
    n = 0
    for k, (rng, body) in enumerate(bodies):
        for i, e in enumerate(body.get("entries") or []):
            if n >= MAX_ENTRIES:
                break
            if not isinstance(e, dict):
                continue
            summary = str(e.get("summary") or "").strip()
            title = str(e.get("title") or "").strip() or (f"{doc_title} — {summary[:40]}" if summary else "")
            if not title:
                continue      # 제목도 내용도 없는 빈칸만 건너뜀 (거르기가 아님)
            sec_v = str(e.get("section") or "").strip().lower()
            sec_v = sec_v if sec_v in A.SECTIONS else "other"
            cat = e.get("category") if e.get("category") in A.CATEGORIES else SECTION_CATEGORY.get(sec_v)
            r = A.add_entry(title, st, summary=summary, published_at=published, tickers=e.get("tickers") or [],
                            category=_cat(cat, summary), outcome=str(e.get("outcome") or "na"), key_quotes=e.get("key_quotes") or [],
                            source_url_or_path=rel + (f"#p{rng[0]}-{rng[1]}" if rng else ""), origin="inbox",
                            dedup_key=f"file:{sha}:{i}" if k == 0 else f"file:{sha}:{k}:{i}", section=sec_v)
            n += 1
            made += int(r["created"])
            existed += int(not r["created"])
            sections[sec_v] = sections.get(sec_v, 0) + 1
    if not n:
        # 꼭지를 하나도 못 뽑았어도 문서 자체는 남김 (전량 저장 — 폐기하지 않음)
        r = A.add_entry(doc_title, st, summary=str(head.get("summary") or f"{p.name} — 판독기가 꼭지를 나누지 못함. 원문 파일: {rel}"),
                        published_at=published, source_url_or_path=rel, origin="inbox", dedup_key=f"file:{sha}:doc", section="other")
        made += int(r["created"])
        existed += int(not r["created"])
        sections["other"] = 1
    lane = ", ".join(dict.fromkeys(lanes))
    moved = _move_done(p)
    A.mark(key, "file", "done", {"name": p.name, "entries": made + existed, "lane": lane, "moved_to": moved, "sections": sections,
                                 "passes": len(ranges), "retries": fails[:6]})
    E.log_health(SRC_INBOX, "info", f"{p.name}: {st} → 코퍼스 {made}줄 새로 (이미 {existed}) · 꼭지 {sections} · {len(ranges)}번에 나눠 읽음 · {lane}",
                 {"file": p.name, "retries": fails[:6]}, run_id=run_id)
    return {"file": p.name, "status": "done", "doc_type": st, "made": made, "existed": existed, "lane": lane, "moved_to": moved,
            "sections": sections, "passes": len(ranges)}


def run_inbox(folder: Optional[Path] = None, reader: Optional[Callable] = None, run_id: Optional[str] = None) -> dict:
    E = _E()
    out = {"ok": [], "errors": []}
    for p in inbox_files(folder):
        try:
            out["ok"].append(process_pdf(p, reader, run_id))
        except Exception as e:   # noqa: BLE001 — 한 파일이 망가져도 다음 파일 (원본은 inbox 에 그대로 남음)
            out["errors"].append({"file": p.name, "error": f"{type(e).__name__}: {str(e)[:300]}"})
            E.log_health(SRC_INBOX, "error", f"{p.name}: {type(e).__name__}: {str(e)[:300]}", {"file": p.name}, run_id=run_id)
    return out


# ---------------------------------------------------------------- 함께 돌리기 · 정기 실행
_LOCK = threading.Lock()
_VLOCK = threading.Lock()
state: dict = {"running": False, "last": None, "last_at": None, "inbox_last": None, "inbox_last_at": None, "videos_running": False}


def _due(meta_key: str, hours: float) -> bool:
    last = A.meta_get(meta_key)
    if not last:
        return True
    try:
        return datetime.now() - datetime.strptime(str(last), A.TS) >= timedelta(hours=hours)
    except ValueError:
        return True


def run_all(force: bool = False, tracks: Optional[list[str]] = None, video_limit: Optional[int] = None) -> dict:
    """시드 → SEC → 뉴스 → 유튜브 탐색(주 2회 + 처음 백필) → 대기 영상 몇 편 → inbox. 갈래마다 격리."""
    if not _LOCK.acquire(blocking=False):
        return {"busy": True}
    from app.modules.ackman import sec
    E = _E()
    state["running"] = True
    rid = _rid()
    out: dict = {"run_id": rid}
    from app.modules.ackman import superinvestors as SI
    want = set(tracks or ["seed", "sec", "superinvestors", "news", "youtube", "videos", "inbox"])
    yt_ready = bool((os.environ.get("YOUTUBE_API_KEY") or "").strip())
    steps = [
        ("seed", True, lambda: A.seed()),
        ("sec", force or _due("last_sec", SEC_EVERY_H), lambda: sec.run(run_id=rid)),
        ("superinvestors", force or _due("last_superinvestors", SI.EVERY_H), lambda: SI.run(run_id=rid)),   # v66 컨센서스
        ("news", force or _due("last_news", NEWS_EVERY_H), lambda: run_news(run_id=rid)),
        ("youtube_backfill", yt_ready and not A.meta_get("yt_backfill_done"), lambda: run_youtube_search(True, run_id=rid)),
        ("youtube", yt_ready and (force or _due("last_yt_search", SEARCH_EVERY_H)), lambda: run_youtube_search(False, run_id=rid)),
        ("videos", True, lambda: process_videos(video_limit or _per_run(), rid)),
        ("inbox", True, lambda: run_inbox(run_id=rid)),
    ]
    try:
        for name, due, fn in steps:
            track = "youtube" if name.startswith("youtube") else name
            if track not in want or not due:
                continue
            try:
                out[name] = fn()
            except Exception as e:   # noqa: BLE001
                E.log_health(f"ackman.{track}", "error", f"{type(e).__name__}: {str(e)[:300]}", run_id=rid)
                out[name] = {"error": str(e)[:300]}
        if not yt_ready and "youtube" in want:
            out["youtube"] = {"skipped": ".env 에 YOUTUBE_API_KEY 가 없음"}
        state.update(last=out, last_at=A.now())
        return out
    finally:
        state["running"] = False
        _LOCK.release()


def _per_run() -> int:
    try:
        return max(0, int(os.environ.get("ACKMAN_YT_PER_RUN") or 2))
    except ValueError:
        return 2


def run_background(force: bool = False, tracks: Optional[list[str]] = None) -> bool:
    if state["running"]:
        return False
    threading.Thread(target=run_all, kwargs={"force": force, "tracks": tracks}, daemon=True, name="ackman-collect").start()
    return True


def _videos_now() -> None:
    if not _VLOCK.acquire(blocking=False):
        return
    state["videos_running"] = True
    try:
        process_videos(3)
    finally:
        state["videos_running"] = False
        _VLOCK.release()


def start_videos_background() -> bool:
    if state["videos_running"]:
        return False
    threading.Thread(target=_videos_now, daemon=True, name="ackman-videos").start()
    return True


def run_inbox_now() -> dict:
    if not _LOCK.acquire(blocking=False):
        return {"busy": True}
    state["running"] = True
    try:
        try:
            out = run_inbox()
        except Exception as e:   # noqa: BLE001
            out = {"ok": [], "errors": [{"file": "*", "error": str(e)[:300]}]}
        state.update(inbox_last=out, inbox_last_at=A.now())
        return out
    finally:
        state["running"] = False
        _LOCK.release()


def run_inbox_background() -> bool:
    if state["running"]:
        return False
    threading.Thread(target=run_inbox_now, daemon=True, name="ackman-inbox").start()
    return True


_stop = threading.Event()
_thread: Optional[threading.Thread] = None


def _hours() -> float:
    try:
        return float(os.environ.get("ACKMAN_COLLECT_HOURS") or 6)
    except ValueError:
        return 6.0


def _loop() -> None:
    if _stop.wait(600):          # 서버 켜고 10분 뒤 첫 번째 (아침 일과 겹치지 않게)
        return
    while not _stop.is_set():
        from app.core import cloud_gate
        if not cloud_gate.jobs_allowed():
            if _stop.wait(120):
                return
            continue
        try:
            run_all()
        except Exception:   # noqa: BLE001
            pass
        if _stop.wait(max(0.5, _hours()) * 3600):
            return


def start() -> None:
    """정기 실행 (.env ACKMAN_COLLECT_HOURS — 기본 6시간마다 확인, 0 이면 끔). 시드는 켤 때 바로."""
    global _thread
    try:
        A.seed()
    except Exception:   # noqa: BLE001
        pass
    if _hours() <= 0 or (_thread and _thread.is_alive()):
        return
    _stop.clear()
    _thread = threading.Thread(target=_loop, daemon=True, name="ackman-loop")
    _thread.start()


def stop() -> None:
    _stop.set()


def status() -> dict:
    return {"running": state["running"], "videos_running": state["videos_running"], "last_at": state["last_at"], "last": state["last"],
            "inbox": [p.name for p in inbox_files()], "inbox_dir": "inbox/ackman", "inbox_last": state["inbox_last"],
            "inbox_last_at": state["inbox_last_at"], "corpus": A.corpus_stats(), "seen": A.seen_counts(),
            "periods": A.periods()[:8], "last_runs": {k: A.meta_get(k) for k in ("last_sec", "last_superinvestors", "last_news", "last_yt_search", "yt_backfill_done")},
            "youtube_key": bool((os.environ.get("YOUTUBE_API_KEY") or "").strip())}
