"""아침 신문 편집 데스크 (v68, 병철 텔레그램 요청 2026-12-04).

무엇을:
  1) 신문 시각 — MORNING_PAPER_TIME (기본 11:00, 한국 시각). paper.due · scheduler · cloud delivery 가 모두 이 값을 본다.
  2) 장표 근거 — 근거 카드(evidence_cards: 유튜브 · 공개 IB 피드 · IB 인용 레이더 · inbox/ib_reports PDF·그림)와
     우선 채널(위폴·김단테·모건스탠리·골드만삭스) 영상 장표를 Gemini 가 읽은 결과(yt_charts)를 한 모양으로 모음 (LLM 없이 조회만).
     → 신문 '장표 브리핑' 면 + 기사마다 [장표 근거 박스] (place_boxes 가 자리를 정함 — 모델이 고른 자리 먼저, 빈 기사는 규칙으로 채움).
  3) 밤사이 발언 재료 — 최근 24시간(월요일 72시간) IB 리서치 노트(등급 상향·하향, 목표가 변경, 핵심 논리) · 연준 인사의 발언 ·
     이름난 투자 대가·금융전문가(빌 에크먼·드러켄밀러·하워드 막스 …)의 코멘트만 골라 모은다 (LLM 없이 조회만).
     v70 (병철 2026-12-10): 예전 '밤 사이 애널리스트 & 금융전문가 의견' 표·코너는 신문에서 완전히 뺐다 — 이 재료는 조판 모델이
     관련 기사 본문 안에 근거·인용·반론으로 녹여 쓰고, 어느 기사에도 닿지 않는 단편 발언은 버린다 (따로 목록으로 남기지 않음).
     옛 '말말말'(밤사이 나온 말 전부)도 신문에서 뺐다 — 사전 정리(briefing quotes)는 리포트 대결의 검증된 의견 재료로 계속 모은다.
  4) 조판 모델 — 면마다 Vertex Gemini 4 Neon(추론 깊이 medium, 답 8192 토큰 이상) → 안 되면 Gemini 3.1 Pro Preview →
     Vertex 가 꺼졌거나(ENABLE_VERTEX) 상한·장애면 예전 무료 LLM 통로(Jev 배차 finance.paper). 돈은 vertex.generate 안의
     google_spend.allow/add (하루 $6 · 전체 $270 · 2027-02-28, Neon 단가 $3/$15 per 1M) 를 그대로 거친다. 결과는 Jev 실적 장부(conductor_calls)에.
규칙: 사라·팔라 없음. 결정 기록 없음. 계좌 금액·수량 없음. 소스 하나가 막혀도 신문은 낸다 (health_log 'finance.paper').
"""
from __future__ import annotations

import json
import os
import re
import time
from datetime import datetime, timedelta
from typing import Any, Optional

TS = "%Y-%m-%d %H:%M:%S"
DEFAULT_TIME = (11, 0)
PAPER_MODEL = "gemini-4-neon"
PAPER_FALLBACK = "gemini-3.1-pro-preview"
PAPER_THINKING = "medium"
MIN_OUT = 8192
CHART_MAX = 16          # 장표 근거 한 호 최대
ANALYST_MAX = 24        # 의견표 한 호 최대
BOX_MAX = 3             # 기사 하나의 장표 근거 박스 최대
TG_ANALYST_MAX = 8      # v75: 발언 재료 가운데 텔레그램 채널 글 최대 (IB·대가 발언을 밀어내지 않게)
CHART_SOURCES = ("ib_report", "chart", "news_quote", "ib_public", "youtube", "telegram_channel",   # v75 공개 금융 텔레그램 채널
                 "muse_link")   # v78 뮤즈 채널 (장표·요약 카드 — 등록 시각이 창 안이면 수집 시각과 상관없이 우선)
MUSE_MAX = 8            # v78: 장표 근거 가운데 뮤즈 카드 최대 (장표 카드 먼저, 다음 요약 카드)
KIND_KO = {"ib_report": "IB 리포트 PDF", "chart": "장표 그림(inbox)", "news_quote": "IB 인용 레이더", "ib_public": "공개 IB 피드",
           "youtube": "유튜브 근거 카드", "yt_chart": "유튜브 우선 채널 장표", "telegram_channel": "금융 텔레그램 채널",
           "muse_link": "뮤즈가 남긴 기사"}

# 이름난 투자 대가·금융전문가 (영문·한글) — 이 이름이 나온 발언만 의견표에 (일반 커뮤니티·화제성 코멘트는 뺌)
GURUS = {
    "Bill Ackman": ("ackman", "애크먼", "에크먼"), "Stanley Druckenmiller": ("druckenmiller", "드러켄밀러"),
    "Howard Marks": ("howard marks", "하워드 막스", "하워드 마크스"), "Warren Buffett": ("buffett", "버핏"),
    "David Tepper": ("tepper", "테퍼"), "Seth Klarman": ("klarman", "클라만"), "Michael Burry": ("burry", "버리"),
    "Ray Dalio": ("dalio", "달리오"), "Carl Icahn": ("icahn", "아이칸"), "Dan Loeb": ("loeb", "로브"),
    "David Einhorn": ("einhorn", "아인혼"), "Cathie Wood": ("cathie wood", "캐시 우드"), "Jeremy Grantham": ("grantham", "그랜섬"),
    "George Soros": ("soros", "소로스"), "Jeffrey Gundlach": ("gundlach", "건들락"), "Mohamed El-Erian": ("el-erian", "엘에리언", "엘-에리언"),
    "Larry Fink": ("larry fink", "래리 핑크"), "Paul Tudor Jones": ("tudor jones", "튜더 존스"), "Ken Griffin": ("ken griffin", "켄 그리핀"),
    "Jamie Dimon": ("dimon", "다이먼"), "Ed Yardeni": ("yardeni", "야데니"), "Tom Lee": ("tom lee", "톰 리"),
    "Mike Wilson": ("mike wilson", "마이크 윌슨"), "David Kostin": ("kostin", "코스틴"), "Bill Gross": ("bill gross", "빌 그로스"),
}
IB_HOUSES = ("goldman", "morgan stanley", "jpmorgan", "j.p. morgan", "jp morgan", "bank of america", "bofa", "citi", "ubs", "barclays",
             "deutsche", "jefferies", "wells fargo", "bernstein", "evercore", "piper", "raymond james", "mizuho", "nomura", "hsbc", "bnp",
             "macquarie", "rbc", "cowen", "keybanc", "wedbush", "needham", "oppenheimer", "truist", "stifel", "bmo", "baird", "canaccord",
             "rosenblatt", "loop capital", "bernstein", "blackrock", "pimco", "vanguard", "schwab", "invesco", "state street",
             "골드만", "모건스탠리", "모건 스탠리", "jp모건", "제이피모건", "뱅크오브아메리카", "씨티", "바클레이즈", "도이치", "제프리스", "웰스파고",
             "번스타인", "노무라", "미즈호", "맥쿼리", "블랙록")


# ---------------------------------------------------------------- 1) 신문 시각

def paper_time() -> tuple[int, int]:
    """MORNING_PAPER_TIME ('HH:MM', 한국 시각) → (시, 분). 비었거나 틀리면 11:00."""
    raw = (os.environ.get("MORNING_PAPER_TIME") or "").strip()
    m = re.fullmatch(r"(\d{1,2}):(\d{2})", raw)
    if m and 0 <= int(m.group(1)) <= 23 and 0 <= int(m.group(2)) <= 59:
        return int(m.group(1)), int(m.group(2))
    return DEFAULT_TIME


def time_label() -> str:
    h, m = paper_time()
    return f"{h:02d}:{m:02d}"


def window_hours(now: datetime) -> int:
    """의견표 창 — 월요일은 주말을 넘어 72시간, 그 밖은 24시간."""
    return 72 if now.weekday() == 0 else 24


# ---------------------------------------------------------------- 공용

def _health(level: str, reason: str) -> None:
    try:
        from app.modules.evidence import store as ev
        ev.log_health("finance.paper", level, reason=reason[:300])
    except Exception:   # noqa: BLE001
        pass


def _q(sql: str, params=()) -> list[dict]:
    from app.core.db import get_conn
    c = get_conn()
    try:
        return [dict(r) for r in c.execute(sql, params).fetchall()]
    finally:
        c.close()


def _has(table: str) -> bool:
    try:
        return bool(_q("SELECT name FROM sqlite_master WHERE name = ?", (table,)))
    except Exception:   # noqa: BLE001
        return False


def _j(v, default):
    if isinstance(v, (dict, list)):
        return v
    try:
        return json.loads(v) if v else default
    except (TypeError, ValueError):
        return default


def _clean(s, n: int) -> str:
    return re.sub(r"\s+", " ", str(s or "")).strip()[:n]


def _numbers(metrics: Any) -> list[str]:
    """metrics(dict) → ['목표가: 180', …] (이름·값 그대로, 빈 값은 뺌)."""
    if not isinstance(metrics, dict):
        return []
    ko = {"target": "목표가", "target_from": "종전 목표가", "rating": "등급", "action": "조치", "eps": "EPS", "pe": "PER"}
    out = []
    for k, v in metrics.items():
        if k in ("ib", "publisher", "company") or v in (None, "", [], {}):
            continue
        out.append(f"{ko.get(k, k)}: {_clean(v if not isinstance(v, (dict, list)) else json.dumps(v, ensure_ascii=False), 80)}")
    return out[:6]


def view_of(stance: Optional[str], action: Optional[str] = None) -> str:
    """여러 모양의 입장 → Long · Short · Neutral."""
    s = str(stance or "").strip().lower()
    if s in ("bull", "긍정", "낙관", "호재", "long", "매수", "buy", "overweight", "outperform"):
        return "Long"
    if s in ("bear", "부정", "비관", "악재", "short", "매도", "sell", "underweight", "underperform"):
        return "Short"
    a = str(action or "").lower()
    if re.search(r"upgrade|raise|상향|올림", a):
        return "Long"
    if re.search(r"downgrade|cut|lower|하향|내림", a):
        return "Short"
    return "Neutral"


def _guru(text: str) -> Optional[str]:
    low = (text or "").lower()
    for name, keys in GURUS.items():
        if any(k in low for k in keys):
            return name
    return None


# v70: 연준 인사 — 이름·기관이 나온 발언만 발언 재료에 (Williams·Cook 처럼 흔한 이름은 기관 말이 함께 있을 때만)
FED_KEYS = ("federal reserve", "fomc", "연준", "연방준비", "powell", "파월", "waller", "월러", "jefferson", "제퍼슨", "bowman", "보우먼",
            "goolsbee", "굴스비", "kashkari", "카시카리", "bostic", "보스틱", "mary daly", "메리 데일리", "lorie logan", "로리 로건", "hammack", "해맥",
            "musalem", "무살렘", "schmid", "슈미드", "barkin", "바킨", "harker", "하커", "miran", "미란")


def _fed(text: str) -> bool:
    low = (text or "").lower()
    return any(k in low for k in FED_KEYS) or bool(re.search(r"(?<![a-z])fed(?![a-z])", low))


def _ib(text: str) -> bool:
    low = (text or "").lower()
    return any(h in low for h in IB_HOUSES)


# ---------------------------------------------------------------- 2) 장표 근거

def chart_cards(since: str, cutoff: str, holdings: set, now: Optional[datetime] = None) -> list[dict]:
    """이번 호의 장표 근거 — 근거 카드(수치가 있는 것 먼저) + 우선 채널 영상 장표 판독. 실패한 소스는 건너뜀."""
    now = now or datetime.strptime(cutoff, TS)
    floor = min(since, (now - timedelta(hours=window_hours(now) + 12)).strftime(TS))
    items: list[dict] = []
    try:   # 우선 채널 영상 장표 (Gemini 가 그림을 읽은 결과)
        if _has("yt_charts") and _has("yt_notes"):
            try:
                from app.modules.youtube import store as YS
                pm, names = YS.prio_map(), [p["name"] for p in YS.priority()]
            except Exception:   # noqa: BLE001
                pm, names = {}, []
            if pm:
                rows = _q("SELECT c.id, c.t, c.title, c.chart_type, c.what, c.reading, c.as_of, c.source, c.tickers, c.theme, c.done_at, "
                          "n.channel, n.channel_ref, n.url FROM yt_charts c JOIN yt_notes n ON n.id = c.note_id "
                          "WHERE c.state = '완료' AND c.done_at > ? AND c.done_at <= ? AND n.channel_ref IN (%s) ORDER BY c.done_at DESC LIMIT 40"
                          % ",".join(str(int(k)) for k in pm), (floor, cutoff))
                for r in rows:
                    if (r.get("chart_type") or "").strip() in ("슬라이드 글", "기타", "지도", ""):
                        continue
                    rank = pm.get(r["channel_ref"], 99)
                    nums = re.findall(r"[-+]?\d[\d,.]*\s*(?:%|bp|배|조|억|달러|원|\$)?", f"{r.get('reading') or ''}")
                    items.append({"id": f"ytc:{r['id']}", "kind": "yt_chart", "kind_ko": KIND_KO["yt_chart"],
                                  "source": f"{r.get('channel') or (names[rank] if rank < len(names) else '유튜브')} 영상 화면"
                                            + (f" (원자료 {r['source']})" if r.get("source") else ""),
                                  "title": _clean(r.get("title") or r.get("chart_type"), 120), "claim": _clean(r.get("reading") or r.get("what"), 360),
                                  "numbers": [n.strip() for n in nums if len(n.strip()) > 1][:6], "tickers": _j(r.get("tickers"), [])[:6],
                                  "stance": "neutral", "theme": r.get("theme"), "as_of": r.get("as_of"), "at": r.get("done_at"),
                                  "url": f"{r['url']}{'&' if '?' in (r['url'] or '') else '?'}t={int(r['t'] or 0)}s" if r.get("url") else None,
                                  "_rank": 0 + rank})
    except Exception as e:   # noqa: BLE001
        _health("warn", f"장표 근거(유튜브 장표) 못 읽음: {type(e).__name__}: {e}")
    try:   # 근거 카드 (IB 리포트 PDF · 장표 그림 · IB 인용 레이더 · 공개 IB 피드 · 유튜브)
        if _has("evidence_cards"):
            rows = _q("SELECT * FROM evidence_cards WHERE source_type IN (%s) AND collected_at > ? AND collected_at <= ? ORDER BY collected_at DESC LIMIT 200"
                      % ",".join("?" * len(CHART_SOURCES)), (*CHART_SOURCES, floor, cutoff))
            rows = [r for r in rows if r["source_type"] != "muse_link"]
            try:   # v78: 뮤즈 카드 — 최근 창 안에 '등록된' 링크의 장표·요약 카드 (수집 시각이 창 밖이어도), 장표 먼저
                from app.modules.muse import links as _muse
                fresh = _muse.fresh_card_ids((now - timedelta(hours=window_hours(now))).strftime(TS))
                if fresh:
                    mrows = _q("SELECT * FROM evidence_cards WHERE id IN (%s) AND collected_at <= ?" % ",".join(str(int(i)) for i in fresh), (cutoff,))
                    kinds = {r["id"]: (_j(r.get("metrics"), {}) or {}).get("kind") for r in mrows}
                    mrows = [r for r in mrows if kinds.get(r["id"]) in ("chart", "summary")]
                    mrows.sort(key=lambda r: (kinds.get(r["id"]) != "chart", -int(r["id"])))
                    rows = mrows[:MUSE_MAX] + rows
            except Exception as e:   # noqa: BLE001
                _health("warn", f"장표 근거(뮤즈) 못 읽음: {type(e).__name__}: {e}")
            for r in rows:
                met = _j(r.get("metrics"), {})
                muse = r["source_type"] == "muse_link"
                tg = r["source_type"] == "telegram_channel" or muse
                tg_meta: dict = met if tg and isinstance(met, dict) else {}
                if muse:   # v78: 뮤즈 카드 — 꼬리표는 수치 칸에서 빼고, 표(chart_table)·그림 경로·해설은 따로
                    from app.modules.muse.links import META_KEYS as _MM
                    met = {k: v for k, v in tg_meta.items() if k not in _MM}
                elif tg:   # v75: 텔레그램 카드 — 꼬리표(글 주소·분류·그림 경로·표)는 수치 칸에서 빼고, 표는 chart_table 로 따로
                    from app.modules.evidence.tg_channels import META_KEYS as _TGM
                    met = {k: v for k, v in tg_meta.items() if k not in _TGM and k != "lane"}
                nums = _numbers(met)
                if r["source_type"] == "youtube" and not nums:
                    continue   # 유튜브 카드는 수치가 있는 것만 (주장만 있는 것은 방송가 면에)
                if tg and not muse and not nums and not (tg_meta.get("chart_table") or tg_meta.get("image_path")) and tg_meta.get("category") != "분석":
                    continue   # 텔레그램 글 카드는 수치·장표가 있거나 '분석' 글만 장표 근거로 (나머지는 발언 재료로만)
                items.append({"id": f"ev:{r['id']}", "kind": r["source_type"], "kind_ko": KIND_KO.get(r["source_type"], r["source_type"]),
                              "source": _clean(r.get("source_name") or (met.get("ib") if isinstance(met, dict) else "") or KIND_KO.get(r["source_type"]), 80),
                              "title": _clean(met.get("company") if isinstance(met, dict) and met.get("company") else "", 80),
                              "claim": _clean(r.get("claim"), 360), "numbers": nums, "tickers": _j(r.get("ticker_list"), [])[:6],
                              "stance": r.get("stance") or "neutral", "theme": None, "as_of": (r.get("published_at") or "")[:10] or None,
                              "at": r.get("collected_at"), "url": r.get("source_url_or_path") if str(r.get("source_url_or_path") or "").startswith("http")
                              else (tg_meta.get("link") if tg else None),
                              # v70: 본문 장표(paper_charts) — 목표가 표·막대를 그릴 수치 · inbox 그림 파일 자리
                              "metrics": {k: v for k, v in met.items() if k not in ("publisher",)} if isinstance(met, dict) else {},
                              "path": r.get("source_url_or_path") if r["source_type"] in ("ib_report", "chart", "telegram_channel", "muse_link") and not str(r.get("source_url_or_path") or "").startswith("http") else None,
                              **({"chart_table": tg_meta.get("chart_table") or {}, "title": _clean(tg_meta.get("chart_title") or "", 80),
                                  "as_of": (tg_meta.get("as_of") or r.get("published_at") or "")[:10] or None} if tg else {}),
                              **({"muse": True, "reading": tg_meta.get("note") or "", "url": tg_meta.get("link") or r.get("source_url_or_path"),
                                  "title": _clean(tg_meta.get("chart_title") or tg_meta.get("title") or "", 80)} if muse else {}),
                              "_rank": {"ib_report": 1, "chart": 1, "news_quote": 2, "ib_public": 3, "youtube": 4,
                                        "telegram_channel": 2 if tg_meta.get("image_path") else 4,
                                        "muse_link": 0}.get(r["source_type"], 5)})
    except Exception as e:   # noqa: BLE001
        _health("warn", f"장표 근거(근거 카드) 못 읽음: {type(e).__name__}: {e}")
    seen, out = set(), []
    items.sort(key=lambda x: (not x.get("muse"), not (set(x["tickers"]) & holdings), not x["numbers"], x["_rank"], -(datetime.strptime(x["at"], TS).timestamp() if _ts_ok(x["at"]) else 0)))
    for x in items:
        k = (x["source"], x["claim"][:80])
        if k in seen or x["id"] in seen:
            continue
        seen.add(k)
        seen.add(x["id"])
        x.pop("_rank", None)
        out.append(x)
        if len(out) >= CHART_MAX:
            break
    # 종류가 한쪽으로 쏠리지 않게 — 종류마다 적어도 하나는 (남은 자리가 있으면)
    return out


def _ts_ok(s) -> bool:
    try:
        datetime.strptime(str(s), TS)
        return True
    except ValueError:
        return False


# ---------------------------------------------------------------- 3) 밤사이 발언 재료 (v70: 따로 싣지 않고 기사 본문에 녹임)

def analysts(cutoff: str, briefing_data: Optional[dict] = None, now: Optional[datetime] = None) -> dict:
    """→ {hours, since, rows:[{who, org, kind, target, view, action, numbers, logic, source, url, at}]}. 조회·정리만 (LLM 없음)."""
    now = now or datetime.strptime(cutoff, TS)
    hours = window_hours(now)
    since = (now - timedelta(hours=hours)).strftime(TS)
    rows: list[dict] = []
    try:   # IB 리서치 노트 — 근거 카드 (IB 인용 레이더 · 공개 IB 피드 · IB 리포트 PDF)
        if _has("evidence_cards"):
            for r in _q("SELECT * FROM evidence_cards WHERE source_type IN ('news_quote','ib_public','ib_report') AND collected_at > ? AND collected_at <= ? "
                        "ORDER BY collected_at DESC LIMIT 120", (since, cutoff)):
                met = _j(r.get("metrics"), {}) or {}
                who = _clean(met.get("ib") or r.get("source_name") or "IB", 60)
                tick = _j(r.get("ticker_list"), [])
                rows.append({"who": who, "org": _clean(met.get("publisher") or "", 60) if r["source_type"] == "news_quote" else "",
                             "kind": "IB 리서치", "target": ", ".join(tick[:3]) or _clean(met.get("company") or "시장·거시", 60),
                             "view": view_of(r.get("stance"), met.get("action")), "action": _clean(met.get("action") or "", 40),
                             "numbers": " · ".join(_numbers(met)) or "–", "logic": _clean(r.get("claim"), 300),
                             "source": KIND_KO.get(r["source_type"], r["source_type"]), "at": r.get("published_at") or r.get("collected_at"),
                             "url": r.get("source_url_or_path") if str(r.get("source_url_or_path") or "").startswith("http") else None})
    except Exception as e:   # noqa: BLE001
        _health("warn", f"의견표(IB 카드) 못 읽음: {type(e).__name__}: {e}")
    try:   # v75: 공개 금융 텔레그램 채널 — 4분류에서 '분석'·'사실'로 남은 글·장표 판독 (홍보는 수집 때 이미 버림). 기사 본문에 녹일 재료
        if _has("evidence_cards"):
            for r in _q("SELECT * FROM evidence_cards WHERE source_type = 'telegram_channel' AND collected_at > ? AND collected_at <= ? "
                        "ORDER BY collected_at DESC LIMIT 40", (since, cutoff)):
                met = _j(r.get("metrics"), {}) or {}
                if met.get("category") not in ("분석", "사실") or sum(1 for x in rows if x["kind"] == "텔레그램 채널") >= TG_ANALYST_MAX:
                    continue
                from app.modules.evidence.tg_channels import META_KEYS as _TGM
                tick = _j(r.get("ticker_list"), [])
                nums = _numbers({k: v for k, v in met.items() if k not in _TGM and k != "lane"})
                rows.append({"who": _clean(r.get("source_name") or "텔레그램 채널", 60), "org": "", "kind": "텔레그램 채널",
                             "target": ", ".join(tick[:3]) or "시장·거시", "view": view_of(r.get("stance")),
                             "action": "장표" if met.get("kind") == "chart" else _clean(met.get("category"), 10),
                             "numbers": " · ".join(nums) or "–", "logic": _clean(r.get("claim"), 300),
                             "source": "금융 텔레그램 채널", "at": r.get("published_at") or r.get("collected_at"), "url": met.get("link")})
    except Exception as e:   # noqa: BLE001
        _health("warn", f"의견표(텔레그램 채널) 못 읽음: {type(e).__name__}: {e}")
    try:   # 애널리스트·기관 견해 (fin_views — 레포트 논리 찾기 등)
        if _has("fin_views"):
            for r in _q("SELECT scope, target, house, analyst, stance, summary, key_numbers, url, as_of, created_at FROM fin_views "
                        "WHERE created_at > ? AND created_at <= ? AND COALESCE(house, '') <> '' ORDER BY id DESC LIMIT 40", (since, cutoff)):
                rows.append({"who": _clean(r.get("house"), 60), "org": _clean(r.get("analyst") or "", 60), "kind": "IB 리서치",
                             "target": _clean(r.get("target") or r.get("scope"), 60), "view": view_of(r.get("stance")), "action": "",
                             "numbers": _clean(r.get("key_numbers") or "–", 200), "logic": _clean(r.get("summary"), 300),
                             "source": "애널리스트 견해", "at": r.get("as_of") or r.get("created_at"), "url": r.get("url")})
    except Exception as e:   # noqa: BLE001
        _health("warn", f"의견표(fin_views) 못 읽음: {type(e).__name__}: {e}")
    try:   # 빌 에크먼 — 에크먼 코퍼스(뉴스 레이더·직접 넣은 글)
        if _has("ackman_corpus"):
            for r in _q("SELECT title, ticker_list, summary, source_url_or_path, published_at, created_at FROM ackman_corpus "
                        "WHERE created_at > ? AND created_at <= ? ORDER BY id DESC LIMIT 10", (since, cutoff)):
                tick = _j(r.get("ticker_list"), [])
                rows.append({"who": "Bill Ackman", "org": "Pershing Square", "kind": "투자 대가", "target": ", ".join(tick[:3]) or "시장·거시",
                             "view": "Neutral", "action": "", "numbers": " · ".join(re.findall(r"[-+]?\$?\d[\d,.]*\s*(?:%|억|조|달러|bp)?", r.get("summary") or "")[:4]) or "–",
                             "logic": _clean(r.get("summary") or r.get("title"), 300), "source": "에크먼 코퍼스", "at": r.get("published_at") or r.get("created_at"),
                             "url": r.get("source_url_or_path") if str(r.get("source_url_or_path") or "").startswith("http") else None})
    except Exception as e:   # noqa: BLE001
        _health("warn", f"의견표(에크먼 코퍼스) 못 읽음: {type(e).__name__}: {e}")
    try:   # 사전 정리본 가운데 IB 애널리스트·이름난 투자 대가의 말만 (원문 대조를 마친 말) — 일반 코멘트는 뺌
        bf = briefing_data or {}
        qb = (bf.get("quotes") or {}).get("body") or {}
        src = {s.get("n"): s for s in (bf.get("quotes") or {}).get("sources") or []}
        for x in qb.get("quotes") or []:
            hay = f"{x.get('who') or ''} {x.get('org') or ''} {x.get('role') or ''}"
            g = _guru(hay)
            fed = not g and _fed(hay)
            if not g and not fed and not _ib(hay):
                continue
            s = src.get(x.get("n")) or {}
            rows.append({"who": g or _clean(x.get("who"), 60), "org": _clean(x.get("org") or x.get("role") or "", 60),
                         "kind": "투자 대가" if g else "연준" if fed else "IB 리서치", "target": _clean(x.get("topic") or "시장", 60),
                         "view": view_of(x.get("tone") or x.get("stance")), "action": "",
                         "numbers": " · ".join(re.findall(r"[-+]?\$?\d[\d,.]*\s*(?:%|bp|배|달러|조|억)?", x.get("quote") or "")[:4]) or "–",
                         "logic": _clean(x.get("ko") or x.get("quote"), 300), "source": "발언 원문 대조", "at": x.get("when") or s.get("published"),
                         "url": s.get("url")})
        eb = (bf.get("experts") or {}).get("body") or {}
        esrc = {s.get("n"): s for s in (bf.get("experts") or {}).get("sources") or []}
        for v in eb.get("voices") or []:
            hay = f"{v.get('who') or ''} {v.get('org') or ''}"
            g = _guru(hay)
            fed = not g and _fed(hay)
            if not g and not fed and not _ib(hay):
                continue
            rows.append({"who": g or _clean(v.get("who") or v.get("org"), 60), "org": _clean(v.get("org") or "", 60), "kind": "투자 대가" if g else "연준" if fed else "IB 리서치",
                         "target": _clean(v.get("topic") or "시장", 60), "view": view_of(v.get("stance")), "action": "", "numbers": "–",
                         "logic": _clean(v.get("said"), 300), "source": "전문가 코멘트 정리", "at": None, "url": (esrc.get(v.get("n")) or {}).get("url")})
    except Exception as e:   # noqa: BLE001
        _health("warn", f"의견표(사전 정리본) 못 읽음: {type(e).__name__}: {e}")
    seen, out = set(), []
    rows.sort(key=lambda r: (r["kind"] not in ("투자 대가", "연준"), r["numbers"] == "–", r["view"] == "Neutral"))
    for r in rows:
        k = (r["who"].lower(), r["target"].lower(), r["logic"][:60])
        if k in seen or not r["logic"]:
            continue
        seen.add(k)
        out.append(r)
        if len(out) >= ANALYST_MAX:
            break
    for i, r in enumerate(out, 1):
        r["id"] = f"an:{i}"
    return {"hours": hours, "since": since, "rows": out}


# ---------------------------------------------------------------- 재료 글 (paper._brief 에 붙음)

def brief_lines(data: dict) -> list[str]:
    L = []
    try:   # v77: 넣은 자료 (메타 뮤즈·병철이 넣은 기사·원문 링크 정리) — 맨 앞에
        from app.modules.evidence import link_drop
        L += link_drop.brief_lines(data.get("links") or [])
    except Exception as e:   # noqa: BLE001
        _health("warn", f"넣은 자료 구획 못 만듦: {type(e).__name__}: {e}")
    try:   # v78: 뮤즈 자료 (뮤즈가 남긴 기사 — 요약·논리·장표 id) — 관련 기사 본문에 녹이고 장표는 그 기사 boxes 로
        from app.modules.muse import links as muse
        L += muse.brief_lines(data.get("muse") or [])
    except Exception as e:   # noqa: BLE001
        _health("warn", f"뮤즈 자료 구획 못 만듦: {type(e).__name__}: {e}")
    cc = data.get("chart_cards") or []
    if cc:
        L.append("\n[장표 근거 — 유튜브 우선 채널 장표 판독 · IB 리포트 PDF · 공개 IB 피드 · IB 인용 레이더 · 금융 텔레그램 채널 장표·글 · 뮤즈가 남긴 기사 장표에서 뽑은 수치 (id 로 가리킴, 모두 그 출처의 '주장·자료'). "
                 "[Muse] 표시 장표는 관련 기사 boxes 에 꼭 넣을 것]")
        for x in cc:
            L.append(f"- id {x['id']} [{x['kind_ko']} · {x['source']}]" + (" [Muse]" if x.get("muse") else "") + (f" 「{x['title']}」" if x.get("title") else "") + f" {x['claim']}"
                     + (f" / 수치: {' · '.join(x['numbers'])}" if x.get("numbers") else "") + (f" / 종목 {', '.join(x['tickers'])}" if x.get("tickers") else "")
                     + (f" / 기준 {x['as_of']}" if x.get("as_of") else ""))
    an = (data.get("analysts") or {}).get("rows") or []
    if an:
        from app.modules.evidence.houses import house_of
        L.append(f"\n[밤사이 발언 재료 — 최근 {(data.get('analysts') or {}).get('hours', 24)}시간 연준 인사 · IB 애널리스트 · 이름난 투자 대가 · 금융 텔레그램 채널이 한 말·의견 (모두 '주장'). "
                 "따로 목록·코너로 쓰지 말고, 그 이슈를 다루는 기사 본문 안에 근거·인용·반론으로 녹일 것 — 어느 기사에도 닿지 않는 말은 버릴 것]")
        for r in an:
            code = house_of(f"{r['who']} {r.get('org') or ''}")
            L.append(f"- {r['id']} [{r['kind']}] {r['who']}" + (f" ({r['org']})" if r.get("org") else "") + (f" 〔배지 [{code}]〕" if code else "")
                     + f" | {r['target']} | {r['view']}" + (f" · {r['action']}" if r.get("action") else "")
                     + f" | 수치 {r['numbers']} | 논리: {r['logic']}")
    return L


# ---------------------------------------------------------------- 4) 조판 모델 (Vertex Gemini 4 Neon → 3.1 Pro)

def vertex_on() -> tuple[bool, str]:
    if (os.environ.get("PAPER_USE_VERTEX") or "1").strip().lower() in ("0", "false", "off", "no"):
        return False, "PAPER_USE_VERTEX=0 (신문은 무료 통로만)"
    try:
        from app.modules.chat import vertex as V
        return V.ready()
    except Exception as e:   # noqa: BLE001
        return False, f"{type(e).__name__}: {e}"


def models() -> list[str]:
    m = (os.environ.get("PAPER_MODEL") or PAPER_MODEL).strip()
    f = (os.environ.get("PAPER_FALLBACK_MODEL") or PAPER_FALLBACK).strip()
    return list(dict.fromkeys(x for x in (m, f) if x))


def vertex_write(prompt: str, *, max_tokens: int, what: str) -> tuple[Any, dict]:
    """면 하나를 Vertex 로 → (JSON, use). Neon → 3.1 Pro 순서, 모두 막히면 RuntimeError (부른 쪽이 무료 통로로).
    돈: vertex.generate 가 google_spend.allow('vertex') 로 막고 add() 로 장부에 (Neon $3/$15 per 1M)."""
    ok, why = vertex_on()
    if not ok:
        raise RuntimeError(f"Vertex 건너뜀: {why}")
    from app.modules.chat import vertex as V
    tried = []
    for m in models():
        t0 = time.time()
        try:
            body, use = V.generate(prompt, "", max_tokens=max(int(max_tokens), MIN_OUT), json_mode=True, timeout=600, what=what[:120],
                                   models_first=[m], strict=True, thinking_level=PAPER_THINKING)
            _record(m, True, time.time() - t0)
            return body, {**use, "unit": f"google_vertex:google/{m}"}
        except Exception as e:   # noqa: BLE001 — 다음 모델로
            _record(m, False, time.time() - t0, str(e))
            tried.append(f"{m}: {str(e)[:160]}")
            if "상한" in str(e) or "ENABLE_VERTEX" in str(e):
                break
    _health("warn", "신문 Vertex 조판 실패 → 무료 통로: " + " / ".join(tried))
    raise RuntimeError(" / ".join(tried) or "Vertex 모델 없음")


def _record(model: str, ok: bool, secs: float, why: str = "") -> None:
    try:
        from app.modules.chat import conductor as C
        C.record("finance.paper", f"google_vertex:google/{model}", ok, secs, why[:200])
    except Exception:   # noqa: BLE001
        pass


# ---------------------------------------------------------------- [장표 근거 박스] 자리

def place_boxes(story: dict, data: dict, picks: Optional[list] = None) -> dict:
    """→ {자리: [장표 근거 id …]}. 모델이 고른 자리 먼저, 그다음 규칙: 내 종목 → company:종목 · 종목 없음/거시 → macro · 그 밖 종목 → wallstreet.
    글이 있는 기사마다 근거가 하나는 붙게(1면은 수치가 있는 근거 맨 앞 둘)."""
    cc = data.get("chart_cards") or []
    ids = {x["id"]: x for x in cc}
    holdings = {h["symbol"] for h in data.get("holdings") or []}
    written = {f"company:{c['symbol']}" for c in story.get("companies") or []} | {f"sector:{s['etf']}" for s in story.get("sectors") or []}
    written |= {k for k in ("macro", "wallstreet", "broadcast", "market_map") if story.get(k)}
    if story.get("lead"):
        written.add("lead")
    allowed = written | {"lead", "macro", "wallstreet"} | {f"company:{s}" for s in holdings}
    boxes: dict[str, list[str]] = {}

    def put(place: str, cid: str) -> bool:
        if place not in allowed or cid not in ids:
            return False
        lst = boxes.setdefault(place, [])
        if cid in lst or len(lst) >= BOX_MAX:
            return False
        lst.append(cid)
        return True

    for p in picks or []:
        if isinstance(p, dict):
            put(str(p.get("place") or "").strip(), str(p.get("id") or "").strip())
    for x in cc:
        mine = [t for t in x.get("tickers") or [] if t in holdings]
        if mine:
            for t in mine:
                put(f"company:{t}", x["id"])
        elif not x.get("tickers") or (x.get("theme") and "거시" in str(x.get("theme"))):
            put("macro", x["id"])
        else:
            put("wallstreet", x["id"])
    if cc and not boxes.get("lead"):
        for x in [y for y in cc if y.get("numbers")][:2] or cc[:1]:
            put("lead", x["id"])
    # v78: 뮤즈 장표는 별도 코너(chart_brief)로 밀려나지 않게 — 자리가 찼어도 관련 기사에 하나 더 (BOX_MAX + 2 까지)
    placed = {i for v in boxes.values() for i in v}
    for x in cc:
        if not x.get("muse") or x["id"] in placed:
            continue
        cands = [f"company:{t}" for t in x.get("tickers") or []] + ["macro", "wallstreet", "lead"]
        for place in cands:
            if place in written or (place in allowed and place in ("lead", "macro", "wallstreet")):
                lst = boxes.setdefault(place, [])
                if len(lst) < BOX_MAX + 2 and place in allowed:
                    lst.append(x["id"])
                    placed.add(x["id"])
                    break
    return {k: v for k, v in boxes.items() if v}
