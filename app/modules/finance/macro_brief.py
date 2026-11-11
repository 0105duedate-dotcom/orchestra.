"""거시경제 분야별 자료함 · 주간 정리 (v38, 병철 요청 2026-10-21 '유튜브에서 추출한 장표뿐 아니라 각 거시분야에 맞는 장표들을 모아서, 요약 및 정리하게도'
— 모을 것: 공식 기관 자료 · 증권사·기관 리포트 장표 / 정리: Claude 정기 작업(매주)).

한 분야(theme) = 금리·통화정책 · 물가 · 고용·소비 · 성장·경기 · 환율·달러 · 원자재·에너지 · 유동성·신용 · 주식시장 전체 · 정책·지정학
 (유튜브 장표의 theme 과 같은 이름 — charts.THEMES 중 거시 9개).
자료(macro_items) — Claude 정기 작업이 웹·커넥터에서 찾아 add_macro_item 으로 넣음:
 · 공식: FOMC 성명·점도표, BLS CPI·고용, BEA GDP·PCE, EIA, 한국은행 등 기관 발표. 미국 정부 기관 그림은 공공 저작물이라 image_url 을 주면 서버가 받아 둠(data/macro_imgs).
 · 리포트: 증권사·기관 리포트의 견해와 장표 내용 — 남의 저작물이라 그림은 받지 않고 Claude 의 말로 요약(인용 300자 이하) + 출처.
정리(macro_briefs) — 분야마다 한 주(월요일 기준) 한 판: 한 줄(headline) · 본문(개념 먼저 → 지금 숫자 → 공식·리포트·유튜브가 각각 무엇을 말하나 → 엇갈리는 곳 → 큰 그림) ·
 신호(signals: 무엇이 · 지금 · 방향 · 왜) · 다음에 볼 것(watch: 날짜 있는 발표) · 쓴 자료(item_ids · chart_ids · sources). 같은 주에 다시 쓰면 그 주 판을 바꿈, 지난 주 판은 남음.
숫자 바탕: orchestra 가 이미 받는 지표(시장 지표 M:… 일별 · FRED S:… 월별)의 지금 값과 1주·1달 전 — plan 이 줌.
사라·팔라는 쓰지 않는다. 영상·리포트의 주장은 주장으로, 공식 숫자는 기준 시점과 함께.
"""
from __future__ import annotations

import json
import re
import threading
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Optional

from app.core.db import DATA_DIR, get_conn
from app.modules.finance.collect import FinanceError, _kst_now

IMG_DIR = Path(DATA_DIR) / "macro_imgs"
KINDS = ("공식", "리포트")
THEMES = ("금리·통화정책", "물가", "고용·소비", "성장·경기", "환율·달러", "원자재·에너지", "유동성·신용", "주식시장 전체", "정책·지정학")

# 분야마다: 무엇을 보나(개념) · 찾아볼 공식 자료 · orchestra 가 가진 지표
GUIDE = {
    "금리·통화정책": {"about": "중앙은행이 돈의 값(기준금리)을 어떻게 움직이나, 시장은 앞으로를 어떻게 보나(국채 금리·장단기 금리차)",
                    "official": ["FOMC 성명·의사록·경제전망(SEP 점도표) — federalreserve.gov", "연준 의장·위원 연설", "한국은행 금융통화위원회 결정문·의사록", "미 재무부 국채 금리(treasury.gov)"],
                    "series": ["S:FEDFUNDS", "M:US3M", "M:US2Y", "M:US10Y", "M:US30Y", "M:US10Y2Y", "M:KR3Y", "M:KR10Y"]},
    "물가": {"about": "물건·서비스 값이 얼마나 빨리 오르나(인플레이션) — 금리 결정의 가장 큰 재료",
            "official": ["BLS 소비자물가(CPI)·생산자물가(PPI) — bls.gov", "BEA 개인소비지출 물가(PCE) — bea.gov", "미시간대 기대인플레이션", "통계청 소비자물가동향"],
            "series": ["S:CPIAUCSL", "S:PPIACO", "M:WTI", "M:BRENT"]},
    "고용·소비": {"about": "일자리와 임금이 늘고 사람들이 돈을 쓰나 — 미국 경제의 약 70% 가 소비",
               "official": ["BLS 고용보고서(Employment Situation)·JOLTS — bls.gov", "노동부 주간 신규 실업수당 청구", "인구조사국 소매판매(census.gov)", "콘퍼런스보드 소비자신뢰"],
               "series": ["S:UNRATE"]},
    "성장·경기": {"about": "경제 전체가 커지나 줄어드나(GDP), 앞으로 꺾이나(선행 지표)",
               "official": ["BEA 국내총생산(GDP) — bea.gov", "ISM 제조업·서비스업 PMI", "연준 산업생산(G.17)", "애틀랜타 연은 GDPNow", "한국은행 GDP 속보"],
               "series": ["S:INDPRO", "S:NEWORDER", "M:COPPER"]},
    "환율·달러": {"about": "달러 가치와 원/달러 환율 — 미국 금리차·위험 회피·무역이 움직임. 미국 자산을 가진 사람에게는 원화 수익률을 바꿈",
               "official": ["연준 H.10 환율", "한국은행 외환시장 동향·외환보유액", "미 재무부 환율보고서"],
               "series": ["M:USDKRW", "M:DXY", "M:USDJPY", "M:USDCNY"]},
    "원자재·에너지": {"about": "유가·구리·금 — 물가와 경기의 앞선 신호, 지정학 위험의 통로",
                  "official": ["EIA 주간 석유 재고·단기 에너지 전망(STEO) — eia.gov", "OPEC 월간 석유시장 보고서", "IEA 석유시장 보고서"],
                  "series": ["M:WTI", "M:BRENT", "M:NATGAS", "M:GOLD", "M:SILVER", "M:COPPER"]},
    "유동성·신용": {"about": "시장에 돈이 얼마나 도나(연준 대차대조표·지급준비금), 빌리기 쉬운가(신용 스프레드·대출 태도)",
                 "official": ["연준 H.4.1(대차대조표)·H.8(은행 자산·부채)", "연준 대출 담당자 설문(SLOOS)", "하이일드·투자등급 신용 스프레드(FRED)", "한국은행 금융안정보고서"],
                 "series": ["M:VIX", "M:US10Y2Y"]},
    "주식시장 전체": {"about": "지수 수준과 이익 전망·밸류에이션(PER), 쏠림",
                  "official": ["S&P 500 이익 추정·실적 시즌 집계(FactSet Earnings Insight 등)", "거래소·지수 회사 발표"],
                  "series": ["M:SPX", "M:COMP", "M:NDX", "M:DJI", "M:RUT", "M:SOX", "M:KOSPI", "M:KOSDAQ", "M:VIX"]},
    "정책·지정학": {"about": "재정·관세·선거·전쟁·규제 — 다른 모든 분야를 한꺼번에 흔드는 바깥 충격",
                 "official": ["백악관·재무부·USTR(관세) 발표", "의회예산처(CBO) 재정 전망", "정책 불확실성 지수"],
                 "series": ["S:USEPUINDXM"]},
}
RULES = [
    "사라·팔라·비중 같은 투자 판단은 쓰지 않는다 — 강세·약세 논리를 나란히 놓고 판단은 병철이 한다.",
    "공식 숫자는 기관·발표일·기준 기간과 함께. 리포트·유튜브의 말은 '누가 무엇을 주장'으로.",
    "원문을 옮기지 않는다 — Claude 의 말로 요약, 인용은 한 대목 300자 이하. 리포트 그림은 받지 않는다(공식 기관 그림만 image_url).",
    "본문 순서: 낯선 개념을 먼저 풀고 → 지금 숫자(orchestra 지표·공식 발표) → 공식·리포트·유튜브가 각각 말하는 것 → 서로 엇갈리는 곳 → 큰 그림. 병철은 머신러닝을 모르니 쉬운 말로.",
    "오늘 날짜를 기준으로 쓴다 — 최근 사실(직함·발표)이 학습 지식과 달라도 출처를 확인해 그대로 적는다.",
]

SCHEMA = """
CREATE TABLE IF NOT EXISTS macro_items (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    theme      TEXT NOT NULL,
    kind       TEXT NOT NULL,              -- 공식 · 리포트
    source     TEXT NOT NULL,              -- 기관·증권사 이름
    title      TEXT NOT NULL,
    published  TEXT,                       -- 발표일 YYYY-MM-DD
    url        TEXT NOT NULL,
    points     TEXT NOT NULL,              -- Claude 가 요약한 핵심 (마크다운)
    numbers    TEXT,                       -- JSON [{what, value, when}]
    image_url  TEXT, image TEXT,           -- 공식 기관 그림 (받아 둔 파일 이름)
    added_by   TEXT NOT NULL DEFAULT 'claude',
    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    UNIQUE (theme, url)
);
CREATE INDEX IF NOT EXISTS macro_items_theme ON macro_items(theme, published);
CREATE TABLE IF NOT EXISTS macro_briefs (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    theme      TEXT NOT NULL,
    week       TEXT NOT NULL,              -- 그 주 월요일 (한국 날짜)
    headline   TEXT NOT NULL,
    body       TEXT NOT NULL,
    signals    TEXT,                       -- JSON [{what, now, direction, why}]
    watch      TEXT,                       -- JSON [{when, what, why}]
    item_ids   TEXT, chart_ids TEXT, sources TEXT,   -- JSON
    values_at  TEXT,                       -- JSON 쓸 때의 지표 값 스냅숏
    created_by TEXT NOT NULL DEFAULT 'claude',
    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    UNIQUE (theme, week)
);
"""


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


def _j(v, d):
    try:
        return json.loads(v) if v else d
    except (TypeError, ValueError):
        return d


def week_of(day: Optional[datetime] = None) -> str:
    d = (day or _kst_now()).date()
    return (d - timedelta(days=d.weekday())).isoformat()


def _theme(t: str) -> str:
    t = (t or "").strip()
    if t not in THEMES:
        raise FinanceError(f"분야는 {' · '.join(THEMES)} 중 하나")
    return t


# ---------------------------------------------------------------- 지표 값 (orchestra DB 만)

def indicator_values(theme: str) -> list[dict]:
    from app.modules.youtube import charts
    out = []
    for sid in GUIDE[theme]["series"]:
        v = charts.series_value(sid)
        if not v or not v.get("last"):
            continue
        sp = v.get("spark") or []
        monthly = sid.startswith("S:")

        def back(n):
            return sp[-1 - n] if len(sp) > n else None
        w1, m1 = (back(1), back(1)) if monthly else (back(5), back(21))   # 월별은 '지난달'만
        rate = (v.get("unit") or "") in ("%", "%p")

        def ch(old):
            if old in (None, 0):
                return None
            return round((v["last"]["value"] - old) * 100) if rate else round((v["last"]["value"] / old - 1) * 100, 2)
        out.append({"id": sid, "name": v["name"], "unit": v.get("unit"), "date": v["last"]["date"], "value": v["last"]["value"],
                    "chg_w": None if monthly else ch(w1), "chg_m": ch(m1), "chg_unit": "bp" if rate else "%",
                    "freq": "월별" if monthly else "일별", "spark": sp[-40:]})
    return out


# ---------------------------------------------------------------- Claude 정기 작업이 쓰는 것

def plan(theme: Optional[str] = None) -> dict:
    """정기 작업 차례: 분야마다 이번 주 정리가 있나 · 지난 정리 · 그 뒤 들어온 유튜브 장표 · 지표 값 · 이번 주 모은 자료 · 찾아볼 공식 자료."""
    from app.modules.youtube import charts
    wk = week_of()
    themes = [_theme(theme)] if theme else list(THEMES)
    out = []
    for t in themes:
        last = _q("SELECT id, week, headline, created_at, body, watch FROM macro_briefs WHERE theme = ? ORDER BY week DESC LIMIT 1", (t,))
        last = last[0] if last else None
        since = (last or {}).get("created_at") or "2000-01-01"
        yt = [charts.brief(c) for c in charts.listing(scope="거시", theme=t, limit=40)["items"] if (c.get("done_at") or "") > since or not last]
        items = _q("SELECT id, kind, source, title, published, url FROM macro_items WHERE theme = ? AND created_at >= ? ORDER BY published DESC",
                   (t, (datetime.strptime(wk, "%Y-%m-%d")).strftime("%Y-%m-%d 00:00:00")))
        row = {"theme": t, "about": GUIDE[t]["about"], "done_this_week": bool(last and last["week"] == wk),
               "last": {k: last[k] for k in ("week", "headline", "created_at")} | {"watch": _j(last["watch"], [])} if last else None,
               "youtube_new": yt[:12], "items_this_week": items, "official_to_check": GUIDE[t]["official"]}
        if theme:   # 한 분야만 물으면 지표 값·지난 본문까지
            row["indicators"] = indicator_values(t)
            row["last_body"] = (last or {}).get("body")
        out.append(row)
    due = [r["theme"] for r in out if not r["done_this_week"]]
    return {"week": wk, "today": _kst_now().strftime("%Y-%m-%d"), "due": due, "themes": out, "rules": RULES,
            "how": "분야마다: macro_brief_plan(theme) 로 지표·장표·지난 정리를 읽고 → 공식 자료 1~3건·리포트 1~3건을 찾아 add_macro_item → save_macro_brief."}


def _fetch_image(url: str, iid: int) -> Optional[str]:
    """공식 기관 그림만 받음 (https · 이미지 · 5MB 이하). 실패해도 자료는 남김."""
    import httpx
    if not re.match(r"^https://", url or ""):
        return None
    try:
        r = httpx.get(url, timeout=30, follow_redirects=True, headers={"User-Agent": "orchestra/1.0 (personal study)"})
        ct = r.headers.get("content-type", "")
        if r.status_code != 200 or not ct.startswith("image/") or len(r.content) > 5_000_000:
            return None
        ext = {"image/png": ".png", "image/jpeg": ".jpg", "image/gif": ".gif", "image/webp": ".webp", "image/svg+xml": ".svg"}.get(ct.split(";")[0].strip(), ".img")
        IMG_DIR.mkdir(parents=True, exist_ok=True)
        name = f"{iid}{ext}"
        (IMG_DIR / name).write_bytes(r.content)
        return name
    except Exception:   # noqa: BLE001
        return None


def add_item(theme: str, kind: str, source: str, title: str, url: str, points: str, published: Optional[str] = None,
             numbers: Optional[list] = None, image_url: Optional[str] = None, by: str = "claude") -> dict:
    theme = _theme(theme)
    if kind not in KINDS:
        raise FinanceError(f"종류는 {KINDS} 중 하나")
    if not re.match(r"^https?://", url or ""):
        raise FinanceError("url 은 http(s) 주소 — 출처 없이 넣지 않습니다")
    if len((points or "").strip()) < 80:
        raise FinanceError("points 는 80자 이상 — 무엇을 보여 주고 숫자가 무엇이며 왜 중요한지")
    if kind == "리포트" and image_url:
        image_url = None     # 리포트 그림은 받지 않음 (저작물)
    if published and not re.match(r"^\d{4}-\d{2}-\d{2}$", published):
        raise FinanceError("published 는 YYYY-MM-DD")
    nums = [x for x in (numbers or []) if isinstance(x, dict)][:15]
    old = _q("SELECT id FROM macro_items WHERE theme = ? AND url = ?", (theme, url))
    if old:
        iid = old[0]["id"]
        _x("UPDATE macro_items SET kind = ?, source = ?, title = ?, published = ?, points = ?, numbers = ?, image_url = ? WHERE id = ?",
           (kind, source.strip()[:120], title.strip()[:300], published, points.strip(), json.dumps(nums, ensure_ascii=False), image_url, iid))
    else:
        iid = _x("INSERT INTO macro_items (theme, kind, source, title, published, url, points, numbers, image_url, added_by) VALUES (?,?,?,?,?,?,?,?,?,?)",
                 (theme, kind, source.strip()[:120], title.strip()[:300], published, url, points.strip(), json.dumps(nums, ensure_ascii=False), image_url, by))
    if image_url and kind == "공식":
        img = _fetch_image(image_url, iid)
        _x("UPDATE macro_items SET image = ? WHERE id = ?", (img, iid))
    return get_item(iid)


def save_brief(theme: str, headline: str, body: str, signals: Optional[list] = None, watch: Optional[list] = None,
               item_ids: Optional[list] = None, chart_ids: Optional[list] = None, sources: Optional[list] = None, by: str = "claude") -> dict:
    theme = _theme(theme)
    if len((body or "").strip()) < 400:
        raise FinanceError("body 는 400자 이상 — 개념 → 지금 숫자 → 공식·리포트·유튜브가 말하는 것 → 엇갈리는 곳 → 큰 그림")
    if not (headline or "").strip():
        raise FinanceError("headline(한 줄)이 필요합니다")
    if re.search(r"(매수|매도)\s*(하세요|추천|권고)|사야|팔아야|비중(을)?\s*(늘리|줄이)세요", body):
        raise FinanceError("투자 판단(사라·팔라·비중)은 쓰지 않습니다 — 논리를 나란히 놓고 판단은 병철이")
    item_ids = [int(i) for i in item_ids or []]
    chart_ids = [int(i) for i in chart_ids or []]
    if not item_ids and not chart_ids:
        raise FinanceError("item_ids(add_macro_item 으로 넣은 자료) 나 chart_ids(유튜브 장표) 가 하나는 있어야 합니다")
    wk = week_of()
    vals = [{k: v.get(k) for k in ("id", "name", "unit", "date", "value")} for v in indicator_values(theme)]
    _x("INSERT INTO macro_briefs (theme, week, headline, body, signals, watch, item_ids, chart_ids, sources, values_at, created_by) VALUES (?,?,?,?,?,?,?,?,?,?,?) "
       "ON CONFLICT(theme, week) DO UPDATE SET headline = excluded.headline, body = excluded.body, signals = excluded.signals, watch = excluded.watch, "
       "item_ids = excluded.item_ids, chart_ids = excluded.chart_ids, sources = excluded.sources, values_at = excluded.values_at, "
       "created_by = excluded.created_by, created_at = datetime('now', 'localtime')",
       (theme, wk, headline.strip()[:200], body.strip(), json.dumps([s for s in signals or [] if isinstance(s, dict)][:12], ensure_ascii=False),
        json.dumps([w for w in watch or [] if isinstance(w, dict)][:12], ensure_ascii=False), json.dumps(item_ids), json.dumps(chart_ids),
        json.dumps([s for s in sources or []][:30], ensure_ascii=False), json.dumps(vals, ensure_ascii=False), by))
    try:
        from app.core import memory
        memory.add_note(who=by if by in ("claude", "byeong") or by.startswith("ai:") else "claude", kind="수집", stage="금융",
                        body=f"[거시 주간 정리 · {theme} · {wk}] {headline.strip()[:200]}", basis=f"금융 ⑥ 거시경제 — 자료 {len(item_ids)}건 · 유튜브 장표 {len(chart_ids)}개")
    except Exception:   # noqa: BLE001
        pass
    return get_brief(theme, wk)


# ---------------------------------------------------------------- 읽기

def _item_row(r: dict) -> dict:
    r["numbers"] = _j(r.get("numbers"), [])
    r["image_url_local"] = f"/api/finance/macro-brief/items/{r['id']}/image" if r.get("image") else None
    return r


def get_item(iid: int) -> dict:
    r = _q("SELECT * FROM macro_items WHERE id = ?", (iid,))
    if not r:
        raise FinanceError(f"자료 #{iid} 가 없습니다")
    return _item_row(r[0])


def _brief_row(r: dict) -> dict:
    for k in ("signals", "watch", "item_ids", "chart_ids", "sources", "values_at"):
        r[k] = _j(r.get(k), [])
    return r


def get_brief(theme: str, week: Optional[str] = None) -> Optional[dict]:
    r = _q("SELECT * FROM macro_briefs WHERE theme = ? " + ("AND week = ? " if week else "") + "ORDER BY week DESC LIMIT 1",
           (theme, week) if week else (theme,))
    return _brief_row(r[0]) if r else None


def overview(theme: Optional[str] = None, days: int = 45) -> dict:
    """화면 ⑥(거시경제): 분야마다 최신 정리 · 지난 판 목록 · 최근 자료 · 지표 값."""
    since = (_kst_now() - timedelta(days=days)).strftime("%Y-%m-%d")
    out = []
    for t in ([_theme(theme)] if theme else THEMES):
        weeks = [r["week"] for r in _q("SELECT week FROM macro_briefs WHERE theme = ? ORDER BY week DESC LIMIT 20", (t,))]
        items = [_item_row(r) for r in _q("SELECT * FROM macro_items WHERE theme = ? AND (COALESCE(published, substr(created_at, 1, 10)) >= ?) "
                                          "ORDER BY COALESCE(published, created_at) DESC LIMIT 30", (t, since))]
        out.append({"theme": t, "about": GUIDE[t]["about"], "brief": get_brief(t), "weeks": weeks, "items": items,
                    "indicators": indicator_values(t)})
    return {"week": week_of(), "themes": out}


def image_path(iid: int) -> Path:
    r = get_item(iid)
    p = IMG_DIR / (r.get("image") or "")
    if not r.get("image") or not p.exists():
        raise FinanceError("그림이 없습니다")
    return p


def delete_item(iid: int) -> None:
    r = get_item(iid)
    if r.get("image"):
        (IMG_DIR / r["image"]).unlink(missing_ok=True)
    _x("DELETE FROM macro_items WHERE id = ?", (iid,))
