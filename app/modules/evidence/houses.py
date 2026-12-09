"""IB 기관 이름표 (v70, 병철 텔레그램 요청 2026-12-10 'IB 소식 유입 점검 · 지면 내 가시성').

한 곳에서 정한다:
  - 기관 약호(GS · MS · JPM · BofA · UBS · BLK …)와 영어·한글 별칭
  - house_of(글)      : 글에 처음 나온 기관의 약호 (없으면 None)
  - intake(hours)     : 최근 hours 시간 동안 새로 모인 IB 근거 카드 수를 기관별로 (/health · 신문 IB 반영 바)
  - badge_text(글)    : IB 이름이 나온 문장 끝에 [GS] 같은 출처 배지를 붙임 (신문 기사 본문)
LLM 없음 · 돈 안 듦. 조회만.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timedelta
from typing import Optional

TS = "%Y-%m-%d %H:%M:%S"

# (약호, 정식 이름, 별칭들) — 앞에 있을수록 지면 바에서 먼저
HOUSES: list[tuple[str, str, tuple[str, ...]]] = [
    ("GS", "Goldman Sachs", ("goldman sachs", "goldman", "골드만삭스", "골드만 삭스", "골드만")),
    ("MS", "Morgan Stanley", ("morgan stanley", "모건스탠리", "모건 스탠리")),
    ("JPM", "JPMorgan", ("jpmorgan", "j.p. morgan", "jp morgan", "jp모건", "제이피모건", "jp 모건")),
    ("BofA", "Bank of America", ("bank of america", "bofa", "뱅크오브아메리카", "뱅크 오브 아메리카")),
    ("UBS", "UBS", ("ubs",)),
    ("BLK", "BlackRock", ("blackrock", "블랙록")),
    ("Citi", "Citi", ("citigroup", "citi", "씨티그룹", "씨티")),
    ("BARC", "Barclays", ("barclays", "바클레이즈")),
    ("JEF", "Jefferies", ("jefferies", "제프리스")),
    ("BERN", "Bernstein", ("bernstein", "번스타인")),
    ("WFC", "Wells Fargo", ("wells fargo", "웰스파고", "웰스 파고")),
    ("DB", "Deutsche Bank", ("deutsche bank", "도이치방크", "도이체방크", "도이치뱅크")),
    ("EVR", "Evercore", ("evercore", "에버코어")),
    ("MIZ", "Mizuho", ("mizuho", "미즈호")),
    ("NOM", "Nomura", ("nomura", "노무라")),
]
CORE = ("GS", "MS", "JPM", "BofA", "UBS", "BLK")      # 늘 보여 주는 기관 (0건이어도)
NAME = {c: n for c, n, _ in HOUSES}
CODES = tuple(c for c, _, _ in HOUSES)
IB_SOURCES = ("news_quote", "ib_public", "ib_report", "chart")

_PATS: list[tuple[str, re.Pattern]] = []
for _c, _n, _al in HOUSES:
    for _a in sorted(set((_n.lower(),) + _al), key=len, reverse=True):
        if re.search(r"[a-z]", _a):   # 영어 — 낱말 경계
            _PATS.append((_c, re.compile(r"(?<![a-z0-9])" + re.escape(_a) + r"(?![a-z0-9])")))
        else:                          # 한글 — 뒤에 조사가 붙으므로 앞만 경계
            _PATS.append((_c, re.compile(r"(?<![가-힣])" + re.escape(_a))))


def houses_in(text: str) -> list[str]:
    """글에 나온 기관 약호들 (나온 순서, 겹침 없이)."""
    low = (text or "").lower()
    hits = []
    for code, pat in _PATS:
        m = pat.search(low)
        if m:
            hits.append((m.start(), code))
    out = []
    for _, code in sorted(hits):
        if code not in out:
            out.append(code)
    return out


def house_of(text: str) -> Optional[str]:
    h = houses_in(text)
    return h[0] if h else None


def window_hours(now: datetime) -> int:
    """신선도 창 — 월요일은 주말을 넘어 72시간, 그 밖은 24시간."""
    return 72 if now.weekday() == 0 else 24


def card_house(card: dict) -> Optional[str]:
    """근거 카드 하나의 기관 — metrics.ib → source_name → 주장 글 순서."""
    met = card.get("metrics")
    if isinstance(met, str):
        try:
            met = json.loads(met)
        except ValueError:
            met = {}
    for s in ((met or {}).get("ib") if isinstance(met, dict) else None, card.get("source_name"), card.get("source")):
        h = house_of(str(s or ""))
        if h:
            return h
    if card.get("source_type") in ("ib_report", "chart") or card.get("kind") in ("ib_report", "chart"):
        return house_of(str(card.get("claim") or ""))
    return None


def intake(hours: Optional[int] = None, now: Optional[datetime] = None) -> dict:
    """최근 hours 시간(없으면 평일 24 · 월요일 72) 동안 새로 모인 IB 근거 카드 — 기관별·종류별 개수.
    → {hours, since, total, by_house: {GS: n …(CORE 는 0 이어도)}, by_source: {news_quote: n …}, unknown}"""
    now = now or datetime.now()
    hours = int(hours or window_hours(now))
    since = (now - timedelta(hours=hours)).strftime(TS)
    by_house = {c: 0 for c in CORE}
    by_src: dict[str, int] = {}
    unknown = 0
    try:
        from app.core.db import get_conn
        c = get_conn()
        try:
            rows = c.execute("SELECT source_type, source_name, metrics, claim FROM evidence_cards WHERE source_type IN (%s) AND collected_at > ? AND collected_at <= ?"
                             % ",".join("?" * len(IB_SOURCES)), (*IB_SOURCES, since, now.strftime(TS))).fetchall()
        finally:
            c.close()
    except Exception:   # noqa: BLE001 — 표가 없거나 못 읽으면 0
        rows = []
    for r in rows:
        r = dict(r)
        by_src[r["source_type"]] = by_src.get(r["source_type"], 0) + 1
        h = card_house(r)
        if h:
            by_house[h] = by_house.get(h, 0) + 1
        else:
            unknown += 1
    return {"hours": hours, "since": since, "total": len(rows), "by_house": by_house, "by_source": by_src, "unknown": unknown}


def intake_line(x: dict) -> str:
    """'GS 3 · MS 0 · …' 한 줄 (CORE 먼저, 그다음 많은 순)."""
    bh = x.get("by_house") or {}
    keys = list(CORE) + sorted((k for k in bh if k not in CORE), key=lambda k: -bh[k])
    return " · ".join(f"{k} {bh.get(k, 0)}" for k in keys)


# ---------------------------------------------------------------- 기사 본문 배지
_BADGE = re.compile(r"\[(%s)\]" % "|".join(re.escape(c) for c in CODES))
_SENT = re.compile(r"(?<=[.!?。])(\s+)")


def _badge_sentence(s: str) -> str:
    codes = [c for c in houses_in(_BADGE.sub("", s)) if f"[{c}]" not in s]
    if not codes:
        return s
    tag = "".join(f"[{c}]" for c in codes)
    m = re.search(r"([.!?。…]+[\"'”’)\]]*)\s*$", s)
    if m:
        return s[:m.start()].rstrip() + " " + tag + s[m.start():]
    return s.rstrip() + " " + tag


def badge_text(text: str) -> str:
    """IB 이름이 나온 문장마다 끝(마침표 앞)에 [GS] 같은 출처 배지. 이미 붙어 있으면 그대로. 줄바꿈은 지킨다."""
    if not text or not isinstance(text, str):
        return text
    out = []
    for line in text.split("\n"):
        parts = _SENT.split(line)
        out.append("".join(p if i % 2 else _badge_sentence(p) for i, p in enumerate(parts)))
    return "\n".join(out)


def badges_used(text: str) -> dict[str, int]:
    """글 안 배지 개수 — 배지가 붙은 문장 수를 기관별로."""
    n: dict[str, int] = {}
    for m in _BADGE.finditer(text or ""):
        n[m.group(1)] = n.get(m.group(1), 0) + 1
    return n
