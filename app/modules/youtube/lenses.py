"""유튜브 분야 렌즈 (v29.3, 병철 요청 2026-10-12 '영상 요약을 금융·레퍼런스·보험 등으로 분할해 정리, 종류마다 생각의 깊이를 더할 수 있게,
한 영상에도 금융·레퍼런스 등 여러 요소가 있으니 그것도 고려').

개념 — 렌즈(lens)
  - 같은 영상도 보는 눈에 따라 다른 것이 보입니다. 엔비디아 리스크 영상을 금융 눈으로 보면 '투자 논리·숫자·확인할 지표'가,
    보험 눈으로 보면 '데이터센터 정전·공급망 지연이라는 위험을 어떻게 값으로 매기나'가 보입니다. 이 '분야별 눈'을 렌즈라고 부릅니다.
  - 흐름: ① 영상은 한 번만 봅니다(store.summarize — 영상 한도를 씀) → 공통 정리 + 분야마다 관련도(0~1)·이유·볼 대목
          ② 관련도가 LENS_MIN(0.35) 넘는 분야(최대 3개) + 병철이 고른 분야마다 렌즈 하나 — 글만 읽고 생각하므로 영상 한도를 쓰지 않습니다
          ③ 렌즈마다 분야의 틀(FRAMES)로 깊게: 금융 = 논리 사슬·사실/의견/전망·2차 효과·반대 논리·확인할 지표 /
             보험 = 개념 사다리·위험으로 보기·요율·준비금·자본·연습 문제 / 레퍼런스 = 사유의 흐름·이어질 주제·글 방향·카드뉴스 /
             문제 정의 = 피해·손실·빈도·심도·보험가능성 다섯 조건
          ④ [더 깊게]: 앞 층을 받아 한 층 더(당연하게 여긴 전제 의심 → 2·3차 효과 → 반대 증거 → 다른 분야와 연결 → 다음 질문). 층(layers)이 쌓입니다.
  - 렌즈는 orchestra DB 와 이어 생각합니다: 금융 = 같은 종목을 다룬 다른 영상의 논리·심층 분석 요약·견해, 레퍼런스 = 주제 색인,
    보험·문제 정의 = 문제 후보 목록. 그래서 영상이 쌓일수록 렌즈가 '이전과 무엇이 다른가'를 말할 수 있습니다.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timedelta
from typing import Any, Optional

from app.modules.youtube import store

LENS_AREAS = ["금융", "레퍼런스", "보험", "문제 정의"]
LENS_MIN = 0.35
LENS_MAX_AUTO = 3
MAX_DEPTH = 6

SCHEMA = """
CREATE TABLE IF NOT EXISTS yt_lenses (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    note_id     INTEGER NOT NULL,              -- yt_notes.id
    area        TEXT NOT NULL,                 -- 금융 · 레퍼런스 · 보험 · 문제 정의 · 기타
    relevance   REAL,                          -- 영상을 볼 때 매긴 관련도 0~1
    why         TEXT,                          -- 왜 이 분야와 닿나 (한 줄)
    focus       TEXT,                          -- 이 분야로 볼 대목
    forced      INTEGER NOT NULL DEFAULT 0,    -- 1 = 병철이 이 분야로 보라고 함 (관련도와 상관없이)
    state       TEXT NOT NULL DEFAULT '대기',   -- 대기 · 도는 중 · 완료 · 실패
    error       TEXT,
    tries       INTEGER NOT NULL DEFAULT 0,
    next_try    TEXT,
    pending     TEXT,                          -- [더 깊게] 때 병철이 적은 초점 (다음 층이 다룸)
    layers      TEXT NOT NULL DEFAULT '[]',    -- [{depth, focus, at, model, body}] — 1층 = 분야 틀, 2층부터 = 더 깊게
    created_at  TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    updated_at  TEXT,
    UNIQUE (note_id, area)
);
CREATE INDEX IF NOT EXISTS yt_lenses_area ON yt_lenses(area, state);
"""

COMMON = ("병철(응용통계학과, 보험 계리·상품개발 지망)을 위해 씁니다. 병철은 낯선 개념을 먼저 자세히 풀고, 그 개념들을 논리 순서대로 밟아 나가 "
          "마지막에 큰 그림으로 묶는 설명을 좋아합니다. 쉬운 한국어로. 영상이 말한 것('영상: …')과 당신이 덧붙이는 분석·일반 지식('분석: …')을 섞지 말고 구분하세요. "
          "영상 정리에 없는 사실을 지어내지 마세요. 시각(mm:ss)이 있으면 함께.")

FRAMES: dict[str, tuple[str, str]] = {
    "금융": ("금융 렌즈 — 투자·경제의 눈. 이 영상의 투자 논리를 사슬로 풀고, 사실과 의견·전망을 가르고, 맞다면 무엇이 따라오는지(2차 효과), "
            "틀릴 수 있는 이유, 맞았는지 확인할 지표·시점까지. 사라·팔라는 쓰지 않습니다(영상이 그렇게 말하면 '영상의 주장'으로만). "
            "orchestra 에 같은 종목을 다룬 다른 영상·심층 분석·견해가 있으면 이번 영상이 그것과 같은지 다른지 짚으세요.",
            """{"thesis": 이 영상의 핵심 논리 한 문단,
 "concepts": [{"term", "explain": 이 논리를 따라가려면 먼저 알아야 할 개념, 기초부터 2~4문장}],
 "chain": [{"step": "전제|근거|추론|결론", "text", "t"}],
 "facts": [영상이 든 사실·숫자 (언제 기준)], "opinions": [해석·의견], "forecasts": [앞으로에 대한 말],
 "companies": [{"ticker", "name", "role": 이 논리에서 맡은 역할, "stance": "긍정|중립|부정|혼합", "check": 확인할 것}],
 "macro": [거시 고리 — 금리·환율·경기·정책이 이 논리와 어떻게 이어지나],
 "second_order": [이 논리가 맞다면 누가 이득·손해를 보나 (2차·3차 효과)],
 "counter": [반대 논리·약점·영상이 빠뜨린 것],
 "checkpoints": [{"what": 무엇을 보면, "when": 언제, "means": 그게 무슨 뜻인지}],
 "orchestra": [orchestra 에 쌓인 자료와 비교 — 같거나 다른 점 (없으면 빈 목록)],
 "big_picture": 큰 그림 2~3문장}"""),
    "보험": ("보험 렌즈 — 계리·상품개발의 눈. 영상이 보험 영상이 아니어도, 이야기 속 '위험'을 찾아 보험의 언어(무엇이 사고인가·얼마나 자주·얼마나 크게·서로 함께 터지나)로 옮기고, "
            "상품개발 실무 단계(상품기획 → 위험률 산출 → 요율 산출 → 책임준비금 → 수익성 분석 → 상품심사)와 IFRS17·K-ICS 관점에서 생각해 보세요. "
            "계리 개념은 기초부터 사다리처럼(무엇을 재나 → 왜 필요한가 → 어떻게 계산하나).",
            """{"risk_story": 이 영상 속 위험을 보험의 말로 한 문단,
 "concept_ladder": [{"term", "explain": 기초 → 실무 순서로 2~4문장}],
 "risk_view": {"insured_event": 무엇을 사고로 볼까, "exposure": 무엇을 단위로 셀까, "frequency": 얼마나 자주, "severity": 얼마나 크게, "correlation": 한꺼번에 터질 위험(집적)},
 "pricing": [위험률·요율을 정한다면 필요한 자료와 방법 (예: GLM 변수, 경험 자료, 신뢰도)],
 "reserving_capital": [책임준비금·IFRS17(CSM·위험조정)·K-ICS(요구자본) 관점에서 걸리는 점],
 "stages": [상품개발 실무 단계 중 이 영상이 닿는 곳과 이유],
 "formulas": [{"name", "formula", "meaning"}],
 "practice": [{"q": 혼자 해 볼 연습 문제, "hint": 풀이 방향}],
 "product_idea": 이 위험으로 생각해 볼 상품 아이디어(없으면 빈 글자),
 "counter": [보험으로 다루기 어려운 이유·걸림돌],
 "big_picture": 큰 그림 2~3문장}"""),
    "레퍼런스": ("레퍼런스 렌즈 — 카드뉴스 자료의 눈 (v32, 병철 2026-10-14: 카드뉴스는 영화 또는 인디음악에서 시작해 애니·철학/인문학 책, "
               "또는 시·소설·산문으로 엮인다. 병철이 직접 글을 쓰므로 초고가 아니라 자세하고 정확한 자료를). 이 영상이 다루는 작품(영화·음악·애니·책·시)을 "
               "자세히 설명하고, 영상이 짚는 장면·대목과 해석, 엮을 만한 다른 작품(영상에서 실제로 언급된 것 먼저), 생각할 거리를 뽑으세요. "
               "노래 가사는 옮기지 말고 풀어서. 원문 문장은 한 문장 이하로만 인용. orchestra 주제 색인에 맞는 주제가 있으면 그 이름을 그대로 쓰세요.",
            """{"core_idea": 이 영상의 해석을 한 문단으로,
 "subject": {"kind": "영화|음악|애니|책|시|기타", "title": 다루는 작품, "creator": 감독·가수·작가},
 "explain": 그 작품의 자세한 설명 (줄거리·가사가 그리는 장면·핵심 개념, 영상에 나온 것만, 6~10문장),
 "scenes": [{"scene": 영상이 짚은 장면·대목, "t": 영상 시각, "reading": 영상의 해석}],
 "concepts": [{"term", "explain"}],
 "works": [{"name": 언급한 작품·사상가, "kind": "애니|책|시|소설|산문|영화|음악|사상가", "why": 왜 나왔나·어떻게 이어지나}],
 "links_to_find": [{"kind": "애니|책(철학)|책(인문학)|시|소설|산문", "title": 엮어 볼 만한 작품 (영상 밖이라도 실제로 있는 것), "why": 어디서 맞닿나}],
 "themes": [다른 매체로 이어질 주제],
 "orchestra_themes": [orchestra 주제 색인 중 맞는 주제 이름 (없으면 빈 목록)],
 "quotes": [{"text": 한 문장 이하 (가사 제외), "t"}],
 "questions_left": [영상이 남기는 질문],
 "image_ideas": [카드뉴스 배경으로 쓸 실제 사진·장면 아이디어 (AI 그림 말고)],
 "counter": [다르게 볼 수 있는 점],
 "big_picture": 큰 그림 2~3문장}"""),
    "문제 정의": ("문제 정의 렌즈 — 사회 문제와 보험가능성의 눈. 이 영상에서 '누군가 손해를 보는데 아직 아무도 제대로 풀지 못한 문제'를 찾고, "
               "보험으로 다룰 수 있는지 다섯 조건(우연성·측정 가능성·역선택·도덕적 해이·집적 위험·감당할 보험료)으로 따져 보세요. "
               "orchestra 문제 후보 목록과 겹치면 그 제목을 쓰세요.",
            """{"problem": 문제 한 줄,
 "concepts": [{"term", "explain"}],
 "victim": 누가 피해를 입나, "loss": 무엇을 잃나, "freq_severity": 얼마나 자주·크게, "cost_bearer": 지금 누가 비용을 내나, "why_unsolved": 왜 아직 못 풀었나,
 "insurability": [{"test": "우연성|측정 가능성|역선택|도덕적 해이|집적 위험|보험료 감당", "verdict": "통과|걸림|모름", "why"}],
 "similar": [orchestra 문제 후보 중 겹치는 것 (없으면 빈 목록)],
 "evidence_needed": [후보로 올리려면 더 찾아볼 자료],
 "candidate": 문제 후보로 올릴 만한가 — 한 문장과 이유,
 "big_picture": 큰 그림 2~3문장}"""),
    "기타": ("일반 렌즈 — 무엇을 배울 수 있나. 핵심 생각을 개념부터 풀고 논리 순서로, 병철의 다른 관심(금융·보험·인문)과 이어질 고리를 짚으세요.",
            """{"core_idea", "concepts": [{"term", "explain"}], "flow": [{"step", "text", "t"}], "lessons": [배울 점],
 "links": [{"area": "금융|보험|레퍼런스|문제 정의", "link": 어떻게 이어지나}], "counter": [다르게 볼 점], "big_picture"}"""),
}

DEEPER = """{"restated": 이번 층에서 파고드는 물음 한 문장 (병철의 초점이 있으면 그것),
 "assumptions": [{"assumption": 앞 층이 당연하게 여긴 전제, "doubt": 그 전제가 틀린다면}],
 "deeper": [{"point": 한 층 더 들어간 생각, "reasoning": 논리 단계를 밟아 3~6문장}],
 "evidence": [{"for_or_against": "지지|반대", "what": 어떤 자료·사례가 이 생각을 받치거나 무너뜨리나}],
 "connections": [{"area": "금융|보험|레퍼런스|문제 정의", "link": 다른 분야의 눈으로 보면}],
 "next_questions": [다음에 물을 것],
 "big_picture": 이번 층까지의 큰 그림 2~3문장}"""


# ---------------------------------------------------------------- DB

_MIG = False


def _conn():
    global _MIG
    c = store._conn()
    c.executescript(SCHEMA)
    if not _MIG:
        cols = {r[1] for r in c.execute("PRAGMA table_info(yt_notes)")}
        if "want" not in cols:   # 병철이 '이 분야로도 봐 달라'고 한 분야들 (JSON)
            c.execute("ALTER TABLE yt_notes ADD COLUMN want TEXT")
            c.commit()
        _MIG = True
    return c


def _q(sql, params=()):
    c = _conn()
    try:
        return [dict(r) for r in c.execute(sql, params).fetchall()]
    finally:
        c.close()


def _x(sql, params=()):
    c = _conn()
    try:
        with c:
            return c.execute(sql, params).lastrowid
    finally:
        c.close()


def _row(r: dict) -> dict:
    r["layers"] = json.loads(r.get("layers") or "[]")
    r["depth"] = len(r["layers"])
    return r


def of_note(nid: int) -> list[dict]:
    return [_row(r) for r in _q("SELECT * FROM yt_lenses WHERE note_id = ? ORDER BY forced DESC, COALESCE(relevance, 0) DESC, id", (nid,))]


def brief_of_note(nid: int) -> list[dict]:
    return [{"area": r["area"], "relevance": r["relevance"], "state": r["state"], "forced": bool(r["forced"]), "depth": len(json.loads(r["layers"] or "[]"))}
            for r in _q("SELECT area, relevance, state, forced, layers FROM yt_lenses WHERE note_id = ? ORDER BY forced DESC, COALESCE(relevance, 0) DESC, id", (nid,))]


def get(lid: int) -> dict:
    r = _q("SELECT * FROM yt_lenses WHERE id = ?", (lid,))
    if not r:
        raise store.YtNotFound(f"렌즈 #{lid} 가 없습니다")
    return _row(r[0])


def want_of(note: dict) -> list[str]:
    try:
        w = json.loads(note.get("want") or "[]")
        return [a for a in w if a in store.AREAS]
    except (TypeError, ValueError):
        return []


def add_want(nid: int, area: str) -> None:
    n = _q("SELECT want FROM yt_notes WHERE id = ?", (nid,))
    if not n:
        return
    w = want_of(n[0])
    if area in store.AREAS and area not in w:
        w.append(area)
        _x("UPDATE yt_notes SET want = ? WHERE id = ?", (json.dumps(w, ensure_ascii=False), nid))


# ---------------------------------------------------------------- 어느 분야로 볼까

def plan(nid: int) -> list[str]:
    """영상 정리(areas)를 보고 렌즈를 만든다: 병철이 고른 분야 + 관련도 LENS_MIN 넘는 분야(최대 LENS_MAX_AUTO). 하나도 없으면 '기타'."""
    note = store.get(nid)
    d = note.get("data") or {}
    areas = d.get("areas") or {}
    forced = want_of(note)
    auto = [a for a, v in sorted(areas.items(), key=lambda kv: -float((kv[1] or {}).get("score") or 0))
            if a in LENS_AREAS and float((areas[a] or {}).get("score") or 0) >= LENS_MIN][:LENS_MAX_AUTO]
    pick = list(dict.fromkeys(forced + auto)) or ["기타"]
    if auto:   # 예전에 판정 없이 만든 '기타' 렌즈(아직 안 끝난 것)는 치움
        _x("DELETE FROM yt_lenses WHERE note_id = ? AND area = '기타' AND forced = 0 AND state != '완료'", (nid,))
    for a in pick:
        v = areas.get(a) or {}
        _x("INSERT OR IGNORE INTO yt_lenses (note_id, area, relevance, why, focus, forced) VALUES (?, ?, ?, ?, ?, ?)",
           (nid, a, _f(v.get("score")), (v.get("why") or "")[:400] or None, (v.get("focus") or "")[:600] or None, 1 if a in forced else 0))
        if a in forced:
            _x("UPDATE yt_lenses SET forced = 1 WHERE note_id = ? AND area = ?", (nid, a))
    # 주 분야 = 관련도가 가장 높은 분야 (화면의 기본 칸)
    top = max(((a, _f((areas.get(a) or {}).get("score")) or 0) for a in LENS_AREAS), key=lambda t: t[1], default=(None, 0))
    primary = top[0] if top[1] >= LENS_MIN else (forced[0] if forced else "기타")
    _x("UPDATE yt_notes SET area = ? WHERE id = ?", (primary, nid)) if not _clash(nid, primary) else None
    return pick


def _clash(nid: int, area: str) -> bool:
    """옛 UNIQUE(video_id, area) 때문에 같은 영상의 다른 줄이 그 분야를 쓰고 있으면 주 분야를 바꾸지 않음."""
    r = _q("SELECT video_id FROM yt_notes WHERE id = ?", (nid,))
    return bool(r and _q("SELECT 1 FROM yt_notes WHERE video_id = ? AND area = ? AND id != ?", (r[0]["video_id"], area, nid)))


def _f(x) -> Optional[float]:
    try:
        return max(0.0, min(float(x), 1.0))
    except (TypeError, ValueError):
        return None


def ensure(nid: int, area: str) -> dict:
    """병철이 '이 분야로도 보기'를 누름 — 관련도와 상관없이 렌즈를 만든다(이미 있으면 그대로, 실패였으면 다시)."""
    if area not in store.AREAS:
        raise store.YtError(f"분야는 {store.AREAS} 중 하나")
    note = store.get(nid)
    add_want(nid, area)
    v = ((note.get("data") or {}).get("areas") or {}).get(area) or {}
    _x("INSERT OR IGNORE INTO yt_lenses (note_id, area, relevance, why, focus, forced) VALUES (?, ?, ?, ?, ?, 1)",
       (nid, area, _f(v.get("score")), (v.get("why") or "")[:400] or None, (v.get("focus") or "")[:600] or None))
    _x("UPDATE yt_lenses SET forced = 1, state = CASE WHEN state = '실패' THEN '대기' ELSE state END, error = CASE WHEN state = '실패' THEN NULL ELSE error END "
       "WHERE note_id = ? AND area = ?", (nid, area))
    return _row(_q("SELECT * FROM yt_lenses WHERE note_id = ? AND area = ?", (nid, area))[0])


def deepen(nid: int, area: str, focus: Optional[str] = None) -> dict:
    """[더 깊게] — 다음 층을 대기열에 (초점을 적으면 그것을 파고듦)."""
    rows = _q("SELECT * FROM yt_lenses WHERE note_id = ? AND area = ?", (nid, area))
    if not rows:
        ensure(nid, area)
        rows = _q("SELECT * FROM yt_lenses WHERE note_id = ? AND area = ?", (nid, area))
    r = _row(rows[0])
    if r["state"] in ("대기", "도는 중"):
        raise store.YtError("이 렌즈는 아직 생각하는 중입니다 — 끝나면 다시 눌러 주세요")
    if r["depth"] >= MAX_DEPTH:
        raise store.YtError(f"{MAX_DEPTH}층까지만 쌓습니다 — 새 초점으로 질문하기를 써 보세요")
    _x("UPDATE yt_lenses SET state = '대기', pending = ?, error = NULL, tries = 0, next_try = NULL, updated_at = ? WHERE id = ?",
       ((focus or "").strip() or None, store._now(), r["id"]))
    return get(r["id"])


# ---------------------------------------------------------------- orchestra 맥락 (렌즈가 이어 생각할 자료)

def _safe(fn, default):
    try:
        return fn()
    except Exception:   # noqa: BLE001 — 표가 없거나 모양이 달라도 렌즈는 돈다
        return default


def context(area: str, note: dict) -> dict:
    d = note.get("data") or {}
    tickers = [t for t in (d.get("tickers") or []) if t][:8]
    out: dict[str, Any] = {}
    if area == "금융" and tickers:
        out["names"] = _safe(lambda: {r["ticker"]: r["name"] for r in _q(
            f"SELECT ticker, name FROM fin_names WHERE ticker IN ({','.join('?' * len(tickers))})", tickers)}, {})
        out["dossiers"] = _safe(lambda: [{"ticker": r["ticker"], "as_of": r["as_of_period"], "summary": (r["summary"] or "")[:700]} for r in _q(
            f"SELECT v.ticker, v.as_of_period, v.summary FROM fin_dossier_versions v WHERE v.state = '완성' AND v.ticker IN ({','.join('?' * len(tickers))}) "
            "AND v.n = (SELECT MAX(n) FROM fin_dossier_versions w WHERE w.ticker = v.ticker AND w.state = '완성')", tickers)], [])
        out["views"] = _safe(lambda: [{"target": r["target"], "house": r["house"], "stance": r["stance"], "summary": (r["summary"] or "")[:240], "as_of": r["as_of"]}
                                      for r in _q(f"SELECT target, house, stance, summary, as_of FROM fin_views WHERE scope = '기업' AND target IN "
                                                  f"({','.join('?' * len(tickers))}) ORDER BY COALESCE(as_of, created_at) DESC LIMIT 8", tickers)], [])
    if area == "금융":
        out["other_videos"] = _safe(lambda: _other_lenses("금융", note, tickers, "thesis"), [])
    if area == "레퍼런스":
        out["themes"] = _safe(lambda: [f"{r['name']} — {(r['description'] or '')[:80]}" for r in _q("SELECT name, description FROM ref_themes ORDER BY name LIMIT 80")], [])
        out["other_videos"] = _safe(lambda: _other_lenses("레퍼런스", note, [], "core_idea"), [])
    if area in ("보험", "문제 정의"):
        out["problems"] = _safe(lambda: [f"[{r['status']}] {r['title']}" for r in _q("SELECT title, status FROM problems ORDER BY id DESC LIMIT 30")], [])
        out["other_videos"] = _safe(lambda: _other_lenses(area, note, [], "risk_story" if area == "보험" else "problem"), [])
    return {k: v for k, v in out.items() if v}


def _other_lenses(area: str, note: dict, tickers: list[str], key: str) -> list[dict]:
    """같은 분야 렌즈가 끝난 다른 영상 (금융은 같은 종목이 나온 것 먼저) — 최근 5개의 핵심 한 줄."""
    rows = _q("SELECT l.layers, n.id, n.title, n.done_at, n.data FROM yt_lenses l JOIN yt_notes n ON n.id = l.note_id "
              "WHERE l.area = ? AND l.state = '완료' AND n.id != ? ORDER BY n.done_at DESC LIMIT 40", (area, note["id"]))
    scored = []
    for r in rows:
        try:
            body = (json.loads(r["layers"] or "[]") or [{}])[0].get("body") or {}
            nt = set((json.loads(r["data"] or "{}").get("tickers") or []))
        except (ValueError, TypeError, AttributeError):
            continue
        hit = len(nt & set(tickers))
        if tickers and not hit and area == "금융" and len(scored) >= 3:
            continue
        scored.append((hit, r["done_at"] or "", {"id": r["id"], "title": r["title"], "tickers": sorted(nt & set(tickers)) or None,
                                                 "key": str(body.get(key) or body.get("big_picture") or "")[:400]}))
    scored.sort(key=lambda t: (-t[0], t[1]), reverse=False)
    return [s[2] for s in scored[:5]]


# ---------------------------------------------------------------- 생각하기

def _notes_text(note: dict) -> str:
    d = note.get("data") or {}
    base = {"title": note.get("title"), "channel": note.get("channel"), "title_ko": note.get("title_ko"), "speaker": d.get("speaker"),
            "one_line": note.get("one_line"), "summary": note.get("summary"), "concepts": d.get("concepts"), "sections": d.get("sections"),
            "claims": d.get("claims"), "numbers": d.get("numbers"), "tickers": d.get("tickers"), "caution": d.get("caution"),
            "extra_old": d.get("extra") or None}
    return json.dumps({k: v for k, v in base.items() if v}, ensure_ascii=False)[:60000]


def _prompt(lens: dict, note: dict) -> str:
    area = lens["area"]
    guide, shape = FRAMES.get(area, FRAMES["기타"])
    ctx = context(area, note)
    layers = lens["layers"]
    head = (f"{COMMON}\n\n{guide}\n\n"
            f"[영상 정리 — Gemini 가 영상을 보고 쓴 것]\n{_notes_text(note)}\n\n"
            + (f"[이 분야와 닿는 이유] {lens.get('why') or '-'} / 볼 대목: {lens.get('focus') or '-'}\n" if lens.get("why") or lens.get("focus") else "")
            + (f"[병철 메모] {note.get('note')}\n" if note.get("note") else "")
            + (f"[orchestra 에 쌓인 자료]\n{json.dumps(ctx, ensure_ascii=False)[:12000]}\n" if ctx else ""))
    if not layers:
        return head + f"\nJSON 하나로만 답하세요:\n{shape}"
    prev = json.dumps([{"depth": x.get("depth"), "focus": x.get("focus"), "body": x.get("body")} for x in layers], ensure_ascii=False)[:30000]
    focus = lens.get("pending") or ""
    return (head + f"\n[지금까지 쌓은 층]\n{prev}\n\n"
            f"이제 {len(layers) + 1}층입니다 — 앞 층을 되풀이하지 말고 한 층 더 깊게 들어가세요. "
            + (f"병철의 초점: '{focus}' — 이것을 중심으로. " if focus else "병철이 초점을 주지 않았으니, 앞 층에서 가장 약하거나 가장 중요한 고리를 골라 파고드세요. ")
            + "순서: 당연하게 여긴 전제를 의심 → 2·3차 효과 → 받치거나 무너뜨리는 증거 → 다른 분야의 눈으로 → 다음 질문 → 큰 그림.\n"
            f"JSON 하나로만 답하세요:\n{DEEPER}")


# ---------------------------------------------------------------- v51.1 필요할 때 (병철 2026-11-15 '유튜브 렌즈가 제일 중요한 기능 · 자주 스캔할 필요 없어 ·
# 내가 요청할 때, 아침 신문에 유튜브 자료를 추가할 때, 기업분석 레포트에 자료 기입할 때 세 가지가 원활하도록')
# 일꾼은 '급한 렌즈'만 바로 돌리고, 그 밖의 렌즈는 IDLE_EVERY_MIN 분에 하나씩만(무료 LLM 요청 한도를 아낌).
# 급한 렌즈 = ① 병철이 요청(분야를 직접 고름 forced · 직접 넣은 영상 channel_ref 없음 · [더 깊게] pending)
#            ② 아침 신문 — 우선 채널(위폴·김단테·모건스탠리) 영상의 금융 렌즈, 들어온 지 30시간 안
#            ③ 기업 분석 — 심층 분석 대상 회사(fin_dossiers)의 티커가 요약에 나온 영상의 금융 렌즈
# 그리고 신문·기업 분석이 쓰기 직전에 run_now 로 그 자리에서 마저 돌린다(시간 한도 안에서).
import os as _os
IDLE_EVERY_MIN = float(_os.environ.get("ORCHESTRA_YT_LENS_IDLE_MIN") or 180)


def _dossier_tickers() -> list[str]:
    try:
        return [r["ticker"] for r in _q("SELECT ticker FROM fin_dossiers WHERE ticker IS NOT NULL")][:40]
    except Exception:   # noqa: BLE001
        return []


def _urgent_sql() -> tuple[str, list]:
    conds = ["l.forced = 1", "n.channel_ref IS NULL", "l.pending IS NOT NULL"]
    params: list = []
    try:
        pm = store.prio_map()
    except Exception:   # noqa: BLE001
        pm = {}
    if pm:
        conds.append("(l.area = '금융' AND n.channel_ref IN (%s) AND n.created_at >= ?)" % ",".join(str(int(k)) for k in pm))
        params.append((datetime.now() - timedelta(hours=30)).strftime("%Y-%m-%d %H:%M:%S"))
    tks = _dossier_tickers()
    if tks:
        conds.append("(l.area = '금융' AND (" + " OR ".join("n.data LIKE ?" for _ in tks) + "))")
        params += [f'%"{t}"%' for t in tks]
    return "(" + " OR ".join(conds) + ")", params


def claim_next(urgent_only: bool = False) -> Optional[dict]:
    c = _conn()
    try:
        with c:
            extra, params = _urgent_sql() if urgent_only else ("1", [])
            r = c.execute("SELECT l.* FROM yt_lenses l JOIN yt_notes n ON n.id = l.note_id WHERE l.state = '대기' AND n.state = '완료' "
                          "AND (l.next_try IS NULL OR l.next_try <= ?) "
                          # 분야 판정을 다시 기다리는 영상의 임시 '기타' 렌즈는 건너뜀 (판정이 끝나면 치워짐 — 한도를 아낌)
                          "AND NOT (l.area = '기타' AND l.forced = 0 AND (n.data NOT LIKE '%\"areas\"%' OR n.data LIKE '%\"areas_error\"%')) "
                          f"AND {extra} "
                          "ORDER BY l.forced DESC, (l.area = '금융') DESC, l.id DESC LIMIT 1", [store._now()] + params).fetchone()
            if not r:
                return None
            c.execute("UPDATE yt_lenses SET state = '도는 중', tries = tries + 1, updated_at = ? WHERE id = ?", (store._now(), r["id"]))
            return _row(dict(r))
    finally:
        c.close()


def _claim(lid: int) -> Optional[dict]:
    """그 렌즈를 지금 이 스레드가 맡음 (일꾼과 겹치지 않게 '대기'일 때만)."""
    c = _conn()
    try:
        with c:
            n = c.execute("UPDATE yt_lenses SET state = '도는 중', tries = tries + 1, updated_at = ? WHERE id = ? AND state = '대기'",
                          (store._now(), lid)).rowcount
            if not n:
                return None
            return _row(dict(c.execute("SELECT * FROM yt_lenses WHERE id = ?", (lid,)).fetchone()))
    finally:
        c.close()


def run_now(note_ids: list[int], area: str = "금융", budget_s: float = 240, make: bool = False, max_n: int = 4) -> dict:
    """신문·기업 분석이 쓰기 직전에: 이 영상들의 그 분야 렌즈가 아직이면 그 자리에서 돌린다 (budget_s 초·max_n 개까지, 새것부터).
    make=True 면 렌즈가 없을 때 만든다(병철이 고른 분야로 적지는 않음). → {done, failed, skipped, waiting}"""
    import time as _t
    t0, out = _t.time(), {"done": [], "failed": [], "skipped": [], "waiting": []}
    for nid in list(dict.fromkeys(int(x) for x in note_ids if x))[:max_n * 3]:
        rows = _q("SELECT l.id, l.state FROM yt_lenses l JOIN yt_notes n ON n.id = l.note_id WHERE l.note_id = ? AND l.area = ? AND n.state = '완료'", (nid, area))
        if not rows and make:
            _x("INSERT OR IGNORE INTO yt_lenses (note_id, area, forced) VALUES (?, ?, 0)", (nid, area))
            rows = _q("SELECT id, state FROM yt_lenses WHERE note_id = ? AND area = ?", (nid, area))
        if not rows or rows[0]["state"] == "완료":
            continue
        if rows[0]["state"] == "도는 중":
            out["waiting"].append(nid)
            continue
        if len(out["done"]) + len(out["failed"]) >= max_n or _t.time() - t0 > budget_s:
            out["skipped"].append(nid)
            continue
        lens = _claim(rows[0]["id"])
        if not lens:
            continue
        r = process(lens)
        (out["done"] if r.get("state") == "완료" else out["failed"]).append(nid)
    return out


def fin_brief(nid: int) -> Optional[dict]:
    """신문 자료용: 끝난 금융 렌즈의 핵심 (논리·사슬·반대·확인할 것)."""
    rows = _q("SELECT layers FROM yt_lenses WHERE note_id = ? AND area = '금융' AND state = '완료'", (nid,))
    try:
        layers = json.loads(rows[0]["layers"] or "[]") if rows else []
    except ValueError:
        layers = []
    if not layers:
        return None
    b = layers[0].get("body") or {}
    def _t(x, n):
        x = x if isinstance(x, str) else json.dumps(x, ensure_ascii=False) if x else ""
        return x[:n]
    return {"thesis": _t(b.get("thesis"), 500), "chain": _t(b.get("chain"), 500), "counter": _t(b.get("counter"), 300),
            "checkpoints": _t(b.get("checkpoints"), 300), "big_picture": _t(b.get("big_picture"), 300)}


def process(lens: dict) -> dict:
    lid = lens["id"]
    try:
        note = store.get(lens["note_id"])
        from app.modules.youtube import textllm   # v40: Mistral → Groq → (마지막 예비) Gemini — 영상 보기와 요청 한도를 나눠 쓰지 않게
        body, use = textllm.text_llm(_prompt(lens, note), max_tokens=16000, published=(note.get("data") or {}).get("published"), task="youtube.lens")
        if not isinstance(body, dict) or not body:
            raise store.YtError("렌즈 답이 비었습니다")
        cur = get(lid)
        layers = cur["layers"] + [{"depth": len(cur["layers"]) + 1, "focus": lens.get("pending"), "at": store._now(), "model": use["model"], "body": body}]
        _x("UPDATE yt_lenses SET state = '완료', error = NULL, next_try = NULL, pending = NULL, layers = ?, updated_at = ? WHERE id = ?",
           (json.dumps(layers, ensure_ascii=False), store._now(), lid))
    except Exception as e:   # noqa: BLE001
        msg = str(e) if isinstance(e, store.YtError) else f"{type(e).__name__}: {e}"
        state, tries, wait, msg = store.retry_plan(msg, int(lens.get("tries") or 0))   # v29.6: 3번 뒤엔 3시간 간격
        _x("UPDATE yt_lenses SET state = ?, error = ?, tries = ?, next_try = ?, updated_at = ? WHERE id = ?",
           (state, msg[:600], tries,
            (datetime.now() + timedelta(seconds=wait)).strftime("%Y-%m-%d %H:%M:%S") if state == "대기" else None, store._now(), lid))
    return get(lid)


def redo_after_recheck(nid: int) -> int:
    """v29.6: 영상을 다시 봐서 요약이 바뀌면, 1층뿐인 렌즈(·실패한 렌즈)는 새 요약으로 다시 씀. 더 깊게 판 층이 있는 렌즈는 그대로."""
    n = 0
    for r in _q("SELECT id, layers, state FROM yt_lenses WHERE note_id = ?", (nid,)):
        try:
            depth = len(json.loads(r["layers"] or "[]"))
        except ValueError:
            depth = 0
        if r["state"] == "실패" or depth <= 1:
            _x("UPDATE yt_lenses SET state = '대기', layers = '[]', error = NULL, tries = 0, next_try = NULL, updated_at = ? WHERE id = ?",
               (store._now(), r["id"]))
            n += 1
    return n


def revive_late_failures() -> int:
    """v29.6: 예전 규칙으로 '실패'가 된 렌즈(곧 풀릴 오류) → 다시 대기."""
    n = 0
    for r in _q("SELECT id, error, tries FROM yt_lenses WHERE state = '실패'"):
        if int(r.get("tries") or 0) < store.MAX_TRIES + store.LATE_ROUNDS and not any(k in (r.get("error") or "") for k in store._FINAL):
            _x("UPDATE yt_lenses SET state = '대기', next_try = ? WHERE id = ?", (store._now(), r["id"]))
            n += 1
    return n


# ---------------------------------------------------------------- 예전 영상 (분야 판정 없이 저장된 것) — 저장한 정리로 판정 (영상 다시 안 봄)

AREAS_SHAPE = """{"areas": {"금융": {"score": 0~1, "why": 왜 닿나 한 줄, "focus": 이 분야로 볼 대목(시각 포함)},
           "레퍼런스": {...}, "보험": {...}, "문제 정의": {...}}}"""
AREAS_GUIDE = ("분야마다 이 영상이 얼마나 쓸모 있는지 0~1 로: 금융 = 투자·경제·기업·시장·거시 / 레퍼런스 = 영화·철학·음악·책·인문·글감·사유 / "
               "보험 = 위험·보험·계리·건강·재해·책임 / 문제 정의 = 누군가 손해를 보는데 아직 안 풀린 사회 문제. "
               "한 영상이 여러 분야에 닿을 수 있습니다(예: 엔비디아 리스크 → 금융 0.9, 보험 0.4). 억지로 높이지 말고, 거의 안 닿으면 0.1 이하.")


def transient(msg: str) -> bool:
    """곧 풀릴 오류 (Gemini 쉬는 중 · 바쁨 · 한도 · 연결) — 실패로 세지 않음."""
    return store._resting(msg) or any(k in msg for k in ("바쁩니다", "한도", "연결하지 못함", "쉬는 중"))


def needs_areas(skip=()) -> Optional[int]:
    """분야 판정이 없는 완료 영상 (v29.3 첫날: Gemini 가 쉬는 동안 '판정 실패'로 넘어간 것도 다시).
    v32.8: 곧 풀릴 오류만이 아니라 되풀이해 봐야 같은 결과인 오류(비공개·키 없음)가 아닌 모든 판정 실패를 다시 —
    10월 12일 Gemini 모델 바뀜(2.5-flash 404) 때 판정에 실패한 6편이 '기타' 렌즈 대기로 영영 멈춰 있었음. skip = 이번 실행에서 3번 실패한 것."""
    r = _q("SELECT id, data FROM yt_notes WHERE state = '완료' ORDER BY id")
    for x in r:
        if x["id"] in skip:
            continue
        try:
            d = json.loads(x["data"] or "{}")
        except ValueError:
            continue
        err = d.get("areas_error") or ""
        if "areas" not in d or (not d["areas"] and err and not any(k in err for k in store._FINAL)):
            return x["id"]
    return None


def revive_fixable_once() -> int:
    """v32.8 한 번만: 이미 고친 원인(Gemini 2.5-flash 404 모델 바뀜)이나 '바쁨'으로 끝까지 '실패'가 된 렌즈 → 처음부터 다시 대기."""
    c = _conn()
    try:
        c.execute("CREATE TABLE IF NOT EXISTS yt_meta (k TEXT PRIMARY KEY, v TEXT)")
        if c.execute("SELECT 1 FROM yt_meta WHERE k = 'revive_v328b'").fetchone():
            return 0
        n = 0
        for r in c.execute("SELECT id, error FROM yt_lenses WHERE state = '실패' OR (state = '대기' AND error LIKE '%no longer available%')").fetchall():
            if not any(k in (r["error"] or "") for k in store._FINAL):
                c.execute("UPDATE yt_lenses SET state = '대기', tries = 0, next_try = NULL, error = NULL, updated_at = ? WHERE id = ?",
                          (store._now(), r["id"]))
                n += 1
        c.execute("INSERT INTO yt_meta (k, v) VALUES ('revive_v328b', ?)", (str(n),))
        c.commit()
        return n
    finally:
        c.close()


def classify_saved(nid: int) -> list[str]:
    note = store.get(nid)
    from app.modules.youtube import textllm   # v40
    ans, _ = textllm.text_llm(f"{AREAS_GUIDE}\n\n[영상 정리]\n{_notes_text(note)}\n"
                              + (f"[병철 메모] {note.get('note')}\n" if note.get("note") else "")
                              + f"\nJSON 하나로만:\n{AREAS_SHAPE}", max_tokens=4000, task="youtube.classify")
    areas = store._areas(ans.get("areas") if isinstance(ans, dict) else None)
    c = _conn()
    try:
        with c:
            row = c.execute("SELECT data FROM yt_notes WHERE id = ?", (nid,)).fetchone()
            d = json.loads(row["data"] or "{}")
            d["areas"] = areas
            d.pop("areas_error", None)
            c.execute("UPDATE yt_notes SET data = ? WHERE id = ?", (json.dumps(d, ensure_ascii=False), nid))
    finally:
        c.close()
    return plan(nid)


def mark_areas_failed(nid: int, msg: str) -> None:
    """판정에 계속 실패하면 같은 영상을 계속 붙잡지 않게 빈 판정 + 기타 렌즈."""
    c = _conn()
    try:
        with c:
            row = c.execute("SELECT data FROM yt_notes WHERE id = ?", (nid,)).fetchone()
            d = json.loads(row["data"] or "{}")
            d["areas"] = {}
            d["areas_error"] = msg[:300]
            c.execute("UPDATE yt_notes SET data = ? WHERE id = ?", (json.dumps(d, ensure_ascii=False), nid))
    finally:
        c.close()
    plan(nid)


def reset_running() -> int:
    c = _conn()
    try:
        with c:
            return c.execute("UPDATE yt_lenses SET state = '대기' WHERE state = '도는 중'").rowcount
    finally:
        c.close()


def counts() -> dict:
    """분야마다 그 분야 렌즈가 있는(또는 주 분야인) 영상 수."""
    out = {}
    for a in store.AREAS:
        out[a] = _q("SELECT COUNT(*) AS n FROM yt_notes n WHERE n.area = ? OR EXISTS (SELECT 1 FROM yt_lenses l WHERE l.note_id = n.id AND l.area = ?)",
                    (a, a))[0]["n"]
    return out


def delete_of_note(nid: int) -> None:
    _x("DELETE FROM yt_lenses WHERE note_id = ?", (nid,))
