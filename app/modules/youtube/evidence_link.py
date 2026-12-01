"""유튜브 요약 → 근거 카드 (v59 Step 2).

영상 요약(yt_notes.data)의 주장(claims)·숫자(numbers)·티커(tickers)에서 '주장 하나 = 카드 하나'를 뽑아
evidence store.add_card(source_type='youtube', source_url_or_path=영상 주소)로 저장한다. 같은 영상·같은 주장은 dedup_key 로 한 번만.

뽑는 법
  1) 글 정리 LLM(Jev 배차 일 'youtube.evidence', 무료 모델 위주)에게 요약 JSON 을 주고 카드 목록을 받는다.
  2) LLM 이 막히거나 답이 이상하면 규칙으로 뽑는다 — 주장 문장에 나온 티커, 같은 시각의 숫자,
     낱말로 본 입장(오름·호재 = bull / 내림·위험 = bear / 둘 다 = mixed), 확신도는 사실 0.7 · 의견 0.5 · 전망 0.4 (근거가 없으면 -0.15).
돈 드는 호출은 하지 않는다(Vertex·유료 키 안 씀). 실패해도 요약은 그대로 — 결과는 health_log 에.
"""
from __future__ import annotations

import json
import os
import re
import threading
from typing import Any, Optional

SOURCE = "youtube.evidence"
ASYNC = True          # 일꾼을 붙잡지 않게 뒤에서 (테스트는 False)
MAX_CARDS = 20

_BULL = ("상승", "오를", "오른", "성장", "호재", "매수", "긍정", "증가", "확대", "개선", "강세", "반등", "상향", "수혜", "회복", "beat", "upside", "bull")
_BEAR = ("하락", "내릴", "떨어", "감소", "악재", "위험", "리스크", "매도", "둔화", "약세", "우려", "부진", "하향", "축소", "침체", "downside", "bear")
_KIND_CONF = {"사실": 0.7, "의견": 0.5, "전망": 0.4}

EXTRACT_PROMPT = """아래는 한 금융 유튜브 영상을 정리한 JSON 입니다. 투자 판단의 '근거 카드'로 쓸 주장을 뽑으세요.
규칙: 영상에 나온 것만(지어내지 말 것), 주장 하나 = 카드 하나, 최대 {n}개, 한국어 한 문장. 사라·팔라는 영상의 주장으로만.
JSON 하나로만 답하세요:
{{"cards": [{{"claim": 한 문장 주장, "tickers": [관련 티커 — 요약의 tickers 안에서, 없으면 []],
  "metrics": {{숫자 이름: 값과 단위}} (주장에 딸린 숫자만, 없으면 {{}}), "stance": "bull|bear|neutral|mixed",
  "confidence": 0~1 (근거가 분명한 사실일수록 높게, 근거 없는 전망은 낮게), "t": "mm:ss" (영상 시각, 모르면 "")}}]}}
영상 정리:
"""


def _stance(text: str) -> str:
    low = (text or "").lower()
    up = any(k in low for k in _BULL)
    down = any(k in low for k in _BEAR)
    return "mixed" if up and down else "bull" if up else "bear" if down else "neutral"


def _tickers_in(text: str, tickers: list[str]) -> list[str]:
    up = (text or "").upper()
    hit = [t for t in tickers if t and re.search(r"(?<![A-Z0-9])" + re.escape(t) + r"(?![A-Z0-9])", up)]
    if hit:
        return hit
    return list(tickers) if 0 < len(tickers) <= 2 else []


def heuristic(d: dict) -> list[dict]:
    """요약 dict → 카드 후보 목록 (LLM 없이)."""
    tickers = [str(t).strip().upper() for t in (d.get("tickers") or []) if str(t).strip()]
    nums = [n for n in (d.get("numbers") or []) if isinstance(n, dict)]
    out = []
    for c in d.get("claims") or []:
        if not isinstance(c, dict) or not str(c.get("claim") or "").strip():
            continue
        claim, ev, t = str(c["claim"]).strip(), str(c.get("evidence") or "").strip(), str(c.get("t") or "").strip()
        conf = _KIND_CONF.get(str(c.get("kind") or "").strip(), 0.5)
        if not ev or "근거 없음" in ev:
            conf -= 0.15
        metrics = {str(n.get("what") or f"숫자{i}")[:60]: str(n.get("value") or "")[:60]
                   for i, n in enumerate(nums) if t and str(n.get("t") or "").strip() == t and n.get("value")}
        if t:
            metrics["t"] = t
        out.append({"claim": claim, "tickers": _tickers_in(claim + " " + ev, tickers), "metrics": metrics,
                    "stance": _stance(claim), "confidence": round(max(0.05, min(conf, 1.0)), 2), "excerpt": ev,
                    "kind": c.get("kind")})
    return out[:MAX_CARDS]


def _valid(cards: Any, tickers: list[str]) -> list[dict]:
    if isinstance(cards, dict):
        cards = cards.get("cards")
    if not isinstance(cards, list):
        return []
    out = []
    for c in cards:
        if not isinstance(c, dict) or not str(c.get("claim") or "").strip():
            continue
        st = str(c.get("stance") or "").strip().lower()
        try:
            conf = max(0.0, min(float(c.get("confidence")), 1.0))
        except (TypeError, ValueError):
            conf = None
        tk = [str(t).strip().upper() for t in (c.get("tickers") or []) if str(t).strip()] if isinstance(c.get("tickers"), list) else []
        metrics = c.get("metrics") if isinstance(c.get("metrics"), dict) else {}
        if str(c.get("t") or "").strip():
            metrics = {**metrics, "t": str(c["t"]).strip()}
        out.append({"claim": str(c["claim"]).strip()[:400], "tickers": [t for t in tk if not tickers or t in tickers] or tk[:3],
                    "metrics": metrics, "stance": st if st in ("bull", "bear", "neutral", "mixed") else _stance(c["claim"]),
                    "confidence": conf, "excerpt": None})
    return out[:MAX_CARDS]


def extract(d: dict, use_llm: bool = True) -> tuple[list[dict], str]:
    """→ (카드 후보, 'llm:<모델>' | 'rule')."""
    tickers = [str(t).strip().upper() for t in (d.get("tickers") or []) if str(t).strip()]
    if use_llm and (os.environ.get("ORCHESTRA_YT_EVIDENCE_LLM") or "1").strip() != "0" and d.get("claims"):
        try:
            from app.modules.youtube import textllm as TL
            small = {k: d.get(k) for k in ("one_line", "summary", "claims", "numbers", "tickers", "speaker") if d.get(k)}
            body, use = TL.text_llm(EXTRACT_PROMPT.format(n=MAX_CARDS) + json.dumps(small, ensure_ascii=False)[:20000],
                                    max_tokens=6000, published=d.get("published"), use_gemini=False, task="youtube.evidence")
            got = _valid(body, tickers)
            if got:
                return got, f"llm:{(use or {}).get('model') or '?'}"
        except Exception:   # noqa: BLE001 — 글 정리 LLM 이 막히면 규칙으로
            pass
    return heuristic(d), "rule"


def save_cards(nid: int, use_llm: bool = True) -> dict:
    """요약 #nid 에서 카드를 뽑아 저장 → {made, existed, how}. 실패해도 예외를 밖으로 내지 않음."""
    from app.modules.evidence import store as E
    from app.modules.youtube import store as S
    try:
        rows = S._q("SELECT id, video_id, channel, title, data, state FROM yt_notes WHERE id = ?", (nid,))
        if not rows or rows[0]["state"] != "완료":
            return {"made": 0, "existed": 0, "how": None}
        r = rows[0]
        d = json.loads(r["data"] or "{}")
        cards, how = extract(d, use_llm)
        made = existed = 0
        url = S.watch_url(r["video_id"])
        for c in cards:
            try:
                got = E.add_card(c["claim"], "youtube", tickers=c.get("tickers"), source_name=r.get("channel"),
                                 published_at=d.get("published"), metrics=c.get("metrics") or {}, stance=c.get("stance") or "neutral",
                                 source_url_or_path=url, confidence=c.get("confidence"), raw_excerpt=c.get("excerpt"))
                made += int(got["created"])
                existed += int(not got["created"])
            except ValueError:
                continue
        E.log_health(SOURCE, "info" if cards else "discard",
                     f"근거 카드 {made}장 새로 (이미 있음 {existed}) — {how}" if cards else "요약에 뽑을 주장이 없음",
                     {"note_id": nid, "video_id": r["video_id"]}, run_id=r["video_id"])
        return {"made": made, "existed": existed, "how": how}
    except Exception as e:   # noqa: BLE001 — 카드가 막혀도 요약·일꾼은 계속
        E.log_health(SOURCE, "error", f"근거 카드 만들기 실패: {type(e).__name__}: {str(e)[:300]}", {"note_id": nid})
        return {"made": 0, "existed": 0, "how": None, "error": str(e)[:300]}


def save_cards_later(nid: int) -> None:
    if not ASYNC:
        save_cards(nid)
        return
    threading.Thread(target=save_cards, args=(nid,), daemon=True, name=f"yt-evidence-{nid}").start()
