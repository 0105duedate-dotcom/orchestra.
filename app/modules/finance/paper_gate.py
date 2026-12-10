"""아침 신문 수집 완료 게이트 (v74, 병철 텔레그램 요청 2026-12-10 '자료가 기준만큼 모였을 때만 조간신문을 자동으로').

무엇을: 자동 신문(로컬 scheduler · 클라우드 runjob)이 Gemini 4 Neon 조판을 부르기 **전에** 자료가 충분히 모였는지 본다.
  check_newspaper_readiness() → {"verdict": "PASS" | "HOLD", "checks": [...항목별 필요·확보 건수...], "missing": [누락 사유]}
  검사 항목 (기준은 환경변수, 아래 기본값 — .env 에 넣으면 바뀜):
    GATE_REQUIRE_MARKET_SNAPSHOT=true  미국장 시황 스냅숏: 마지막으로 끝난 미국 정규장(주말·미국 휴장일 건너뜀)의 지수 종가가 DB 에 있나
    GATE_MIN_EVIDENCE_CARDS=5          최근 24시간(월요일은 72시간) 안에 모인 근거 카드 수
    GATE_MIN_CHART_OR_IB_CARDS=1       그중 유튜브 근거(youtube.evidence)·IB(ib.public/ib.quote)·inbox 리포트·장표 카드 + 유튜브 장표(yt_charts 완료) 수
                                       (v78: 뮤즈 링크 muse_link 카드도 둘 다에 — 창 안에 등록된 링크는 수집 시각이 창 밖이어도 셈)
    GATE_RETRY_COUNT=2                 HOLD 면 다시 모아 보는 횟수
    GATE_RETRY_INTERVAL_MIN=20         그 간격(분)
흐름 run_gated(): 검사 → PASS 면 조판(paper.build) · HOLD 면 모자란 소스만 다시 모으고 간격 뒤 재검사 (최대 GATE_RETRY_COUNT 번)
  → 끝까지 HOLD 면 신문을 만들지 않고(fin_paper 줄 = 날짜별 완료 표시도 안 씀) 텔레그램으로 [YYYY-MM-DD 조간신문 발행 보류] + 항목별 건수·원인.
  그날은 자동으로 다시 시도하지 않는다(화면 [만들기] · 텔레그램 /news --force 로는 낼 수 있음).
돈: 검사는 DB 만 읽는다(LLM·유료 API 호출 없음). HOLD 면 조판(Neon) 자체를 부르지 않아 토큰·비용이 들지 않는다.
기록: 표 paper_gate_log (판정마다 한 줄) — /health · GET /api/finance/paper/gate 가 최근 판정을 보여 준다. 오류는 health_log 'finance.paper_gate'.
"""
from __future__ import annotations

import json
import os
import threading
import time
from datetime import date, datetime, timedelta
from typing import Any, Callable, Optional

from app.core.db import get_conn

TS = "%Y-%m-%d %H:%M:%S"
SRC = "finance.paper_gate"
CHART_IB_TYPES = ("youtube", "ib_public", "news_quote", "ib_report", "chart",   # youtube.evidence · ib.public · ib.quote · ib.inbox
                  "muse_link")   # v78: 뮤즈가 남긴 기사 링크 (muse.links)
DEFAULTS = {"require_market_snapshot": True, "min_evidence_cards": 5, "min_chart_or_ib_cards": 1, "retry_count": 2, "retry_interval_min": 20}
# 뉴욕증권거래소 하루 종일 휴장일 (주말이 아닌 날만) — 미국장 스냅숏의 '기대 날짜'를 셀 때 건너뜀. 더 필요하면 GATE_US_HOLIDAYS=YYYY-MM-DD,...
US_HOLIDAYS = {
    "2026-01-01", "2026-01-19", "2026-02-16", "2026-04-03", "2026-05-25", "2026-06-19", "2026-07-03", "2026-09-07", "2026-11-26", "2026-12-25",
    "2027-01-01", "2027-01-18", "2027-02-15", "2027-03-26", "2027-05-31", "2027-06-18", "2027-07-05", "2027-09-06", "2027-11-25", "2027-12-24",
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS paper_gate_log (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    day      TEXT NOT NULL,              -- 신문 날짜 (한국)
    at       TEXT NOT NULL,              -- 판정 시각
    verdict  TEXT NOT NULL,              -- PASS | HOLD | FORCE (게이트 건너뜀)
    attempt  INTEGER NOT NULL DEFAULT 0, -- 0 = 첫 검사, 1.. = 재시도
    final    INTEGER NOT NULL DEFAULT 0, -- 1 = 그날 마지막 판정 (재시도 끝)
    via      TEXT,                       -- auto(scheduler) · job(클라우드) · telegram · manual
    result   TEXT NOT NULL               -- JSON (항목별 건수·누락 사유)
);
CREATE INDEX IF NOT EXISTS paper_gate_log_day ON paper_gate_log(day, at);
"""

STATE: dict[str, Any] = {"waiting": False, "attempt": None, "next_at": None, "last": None}
_lock = threading.Lock()


# ---------------------------------------------------------------- 설정
def _env_bool(name: str, default: bool) -> bool:
    v = (os.environ.get(name) or "").strip().lower()
    return default if not v else v not in ("0", "false", "off", "no")


def _env_int(name: str, default: int, lo: int = 0) -> int:
    try:
        return max(lo, int(float((os.environ.get(name) or "").strip())))
    except ValueError:
        return default


def config() -> dict:
    return {"require_market_snapshot": _env_bool("GATE_REQUIRE_MARKET_SNAPSHOT", DEFAULTS["require_market_snapshot"]),
            "min_evidence_cards": _env_int("GATE_MIN_EVIDENCE_CARDS", DEFAULTS["min_evidence_cards"]),
            "min_chart_or_ib_cards": _env_int("GATE_MIN_CHART_OR_IB_CARDS", DEFAULTS["min_chart_or_ib_cards"]),
            "retry_count": _env_int("GATE_RETRY_COUNT", DEFAULTS["retry_count"]),
            "retry_interval_min": _env_int("GATE_RETRY_INTERVAL_MIN", DEFAULTS["retry_interval_min"], lo=1)}


def _kst() -> datetime:
    from app.modules.finance import news
    return news._kst()


def _health(level: str, reason: str, detail: Any = None) -> None:
    try:
        from app.modules.evidence import store as ev
        ev.log_health(SRC, level, reason=reason[:300], detail=detail)
    except Exception:   # noqa: BLE001
        pass


def _conn():
    c = get_conn()
    c.executescript(SCHEMA)
    return c


# ---------------------------------------------------------------- 검사 항목
def window_hours(now: datetime) -> int:
    """근거 카드를 셀 시간 창 — 월요일은 주말을 건너 72시간, 그 밖은 24시간."""
    return 72 if now.weekday() == 0 else 24


def _us_holidays() -> set[str]:
    extra = {x.strip() for x in (os.environ.get("GATE_US_HOLIDAYS") or "").split(",") if x.strip()}
    return US_HOLIDAYS | extra


def expected_us_session(now: datetime) -> str:
    """지금(한국 시각) 기준 마지막으로 끝난 미국 정규장 날짜 (주말·미국 휴장일 건너뜀)."""
    from app.modules.finance import perf
    hol = _us_holidays()
    d = now.date()
    for _ in range(15):
        if d.weekday() < 5 and d.isoformat() not in hol and perf.close_kst(d) <= now:
            return d.isoformat()
        d -= timedelta(days=1)
    return d.isoformat()


def _market_check(now: datetime, cfg: dict) -> dict:
    exp = expected_us_session(now)
    item = {"key": "market", "label": "미국장 시황 스냅숏", "need": f"{exp} 종가", "required": cfg["require_market_snapshot"]}
    try:
        from app.modules.finance import store
        dates = [i.get("date") for i in store.index_quotes(spark_days=1)["indices"] if i.get("date") and i.get("close") is not None]
        have = max(dates) if dates else None
        fresh = [d for d in dates if d >= exp]
        item.update(have=f"{have or '없음'} ({len(fresh)}/{len(dates)}개 지수 최신)", count=len(fresh), ok=bool(fresh))
        if not fresh:
            item["why"] = (f"미국 지수 종가가 {have} 에 멈춤 — {exp} 마감 종가가 아직 안 들어옴" if have else "미국 지수 종가가 DB 에 하나도 없음")
    except Exception as e:   # noqa: BLE001
        item.update(have="읽기 실패", count=0, ok=False, why=f"지수 종가를 읽지 못함 ({type(e).__name__})")
    if not cfg["require_market_snapshot"]:
        item["ok"] = True   # 필수가 아니면 참고로만
    return item


def _count(sql: str, params=()) -> int:
    c = get_conn()
    try:
        return int(c.execute(sql, params).fetchone()[0] or 0)
    except Exception:   # noqa: BLE001 — 표가 아직 없으면 0
        return 0
    finally:
        c.close()


def _evidence_checks(now: datetime, cfg: dict) -> list[dict]:
    from app.modules.evidence import store as ev
    ev._conn().close()   # 표가 없으면 만든다
    hrs = window_hours(now)
    since = (now - timedelta(hours=hrs)).strftime(TS)
    total = _count("SELECT COUNT(*) FROM evidence_cards WHERE collected_at >= ? AND length(trim(claim)) > 0", (since,))
    ph = ",".join("?" * len(CHART_IB_TYPES))
    by: dict[str, int] = {}
    c = get_conn()
    try:
        for r in c.execute(f"SELECT source_type, COUNT(*) FROM evidence_cards WHERE collected_at >= ? AND source_type IN ({ph}) GROUP BY source_type",
                           (since, *CHART_IB_TYPES)):
            by[r[0]] = int(r[1])
    except Exception:   # noqa: BLE001
        pass
    finally:
        c.close()
    yt = _count("SELECT COUNT(*) FROM yt_charts WHERE state = '완료' AND COALESCE(done_at, updated_at, created_at) >= ?", (since,))
    if yt:
        by["yt_charts"] = yt
    # v78: 뮤즈 링크 — 창 안에 '등록된' 링크의 카드는 수집 시각이 창 밖이어도 신선한 것으로 (우선 보존)
    try:
        from app.modules.muse import links as muse
        ids = muse.fresh_card_ids(since)
        if ids:
            ph2 = ",".join(str(int(i)) for i in ids)
            old = _count(f"SELECT COUNT(*) FROM evidence_cards WHERE id IN ({ph2}) AND collected_at < ?", (since,))
            if old:
                total += old
                by["muse_link"] = by.get("muse_link", 0) + old
    except Exception as e:   # noqa: BLE001
        _health("warn", f"뮤즈 링크 신선도 집계 실패: {type(e).__name__}: {e}")
    chart_ib = sum(by.values())
    ev_item = {"key": "evidence", "label": f"근거 카드 (최근 {hrs}시간)", "need": cfg["min_evidence_cards"], "have": total, "count": total,
               "required": True, "ok": total >= cfg["min_evidence_cards"]}
    if not ev_item["ok"]:
        ev_item["why"] = f"근거 카드 {total}장 < 기준 {cfg['min_evidence_cards']}장 (최근 {hrs}시간에 새로 모인 카드가 적음)"
    ci_item = {"key": "chart_ib", "label": f"장표·IB 자료 (최근 {hrs}시간)", "need": cfg["min_chart_or_ib_cards"], "have": chart_ib, "count": chart_ib,
               "by_source": by, "required": True, "ok": chart_ib >= cfg["min_chart_or_ib_cards"]}
    if not ci_item["ok"]:
        ci_item["why"] = (f"유튜브 장표·IB 피드·IB 인용·inbox 리포트가 {chart_ib}건 < 기준 {cfg['min_chart_or_ib_cards']}건")
    return [ev_item, ci_item]


def check_newspaper_readiness(now: Optional[datetime] = None, cfg: Optional[dict] = None) -> dict:
    """조판 전에 자료가 기준만큼 모였는지 → {verdict PASS|HOLD, checks, missing[누락 사유], day, at, window_hours}. DB 만 읽음."""
    now = now or _kst()
    cfg = cfg or config()
    checks: list[dict] = []
    try:
        checks.append(_market_check(now, cfg))
    except Exception as e:   # noqa: BLE001
        checks.append({"key": "market", "label": "미국장 시황 스냅숏", "ok": not cfg["require_market_snapshot"], "count": 0,
                       "why": f"검사 실패 ({type(e).__name__})", "required": cfg["require_market_snapshot"]})
    try:
        checks += _evidence_checks(now, cfg)
    except Exception as e:   # noqa: BLE001
        _health("error", f"근거 카드 검사 실패: {type(e).__name__}: {e}")
        checks += [{"key": "evidence", "label": "근거 카드", "ok": False, "count": 0, "why": f"검사 실패 ({type(e).__name__})", "required": True},
                   {"key": "chart_ib", "label": "장표·IB 자료", "ok": False, "count": 0, "why": f"검사 실패 ({type(e).__name__})", "required": True}]
    missing = [c["why"] for c in checks if not c["ok"] and c.get("why")]
    verdict = "PASS" if all(c["ok"] for c in checks) else "HOLD"
    return {"verdict": verdict, "day": now.strftime("%Y-%m-%d"), "at": now.strftime(TS), "window_hours": window_hours(now),
            "checks": checks, "missing": missing, "config": cfg}


# ---------------------------------------------------------------- 기록
def record(res: dict, attempt: int = 0, final: bool = False, via: str = "auto") -> None:
    try:
        c = _conn()
        try:
            with c:
                c.execute("INSERT INTO paper_gate_log (day, at, verdict, attempt, final, via, result) VALUES (?,?,?,?,?,?,?)",
                          (res.get("day") or _kst().strftime("%Y-%m-%d"), res.get("at") or _kst().strftime(TS), res.get("verdict") or "?",
                           int(attempt), 1 if final else 0, via, json.dumps(res, ensure_ascii=False, default=str)))
                c.execute("DELETE FROM paper_gate_log WHERE day < date('now', '-120 days')")
        finally:
            c.close()
    except Exception as e:   # noqa: BLE001
        _health("warn", f"게이트 기록 실패: {type(e).__name__}: {e}")
    STATE["last"] = {k: res.get(k) for k in ("verdict", "day", "at", "missing")} | {"attempt": attempt, "final": final, "via": via}


def last(day: Optional[str] = None) -> Optional[dict]:
    """가장 최근 판정 (day 를 주면 그날 것)."""
    try:
        c = _conn()
        try:
            sql = "SELECT * FROM paper_gate_log" + (" WHERE day = ?" if day else "") + " ORDER BY id DESC LIMIT 1"
            r = c.execute(sql, (day,) if day else ()).fetchone()
        finally:
            c.close()
    except Exception:   # noqa: BLE001
        return None
    if not r:
        return None
    out = dict(r)
    try:
        out["result"] = json.loads(out["result"])
    except ValueError:
        out["result"] = {}
    return out


def held_today(day: Optional[str] = None) -> bool:
    """오늘 자동 신문이 재시도 끝에 최종 HOLD 로 멈췄나 (그날은 자동으로 다시 시도하지 않음)."""
    day = day or _kst().strftime("%Y-%m-%d")
    r = last(day)
    return bool(r and r["final"] and r["verdict"] == "HOLD")


# ---------------------------------------------------------------- 다시 모으기 (모자란 소스만)
def recollect(res: dict) -> dict:
    """HOLD 의 누락 항목에 해당하는 수집기만 다시 돌린다. 하나가 실패해도 다음으로 (health_log)."""
    bad = {c["key"] for c in res.get("checks") or [] if not c.get("ok")}
    done: dict[str, Any] = {}
    if "market" in bad:
        from app.modules.finance import scheduler
        for part in ("indices", "candles"):
            try:
                r = scheduler.run(part)
                done[part] = {"ok": True, "errors": len(r.get("errors") or [])}
            except Exception as e:   # noqa: BLE001
                done[part] = {"ok": False, "error": f"{type(e).__name__}: {str(e)[:120]}"}
                _health("warn", f"재수집 {part} 실패: {type(e).__name__}: {e}")
    if bad & {"evidence", "chart_ib"}:
        try:
            from app.modules.evidence import ib_collect
            r = ib_collect.run_all()
            done["ib"] = {"ok": True}
        except Exception as e:   # noqa: BLE001
            done["ib"] = {"ok": False, "error": f"{type(e).__name__}: {str(e)[:120]}"}
            _health("warn", f"재수집 IB 실패: {type(e).__name__}: {e}")
    _health("info", f"게이트 HOLD → 다시 모음: {', '.join(done) or '없음'}", detail=done)
    return done


# ---------------------------------------------------------------- 보류 알림
def hold_text(res: dict, attempts: int) -> str:
    lines = [f"[{res.get('day')} 조간신문 발행 보류]",
             f"자료가 기준만큼 모이지 않아 오늘 신문을 만들지 않았습니다 (검사 {attempts}번, 조판 호출 없음 — 비용 0)."]
    for c in res.get("checks") or []:
        mark = "✅ 충족" if c.get("ok") else "❌ 미충족"
        need = c.get("need")
        lines.append(f"{mark} {c.get('label')}: 확보 {c.get('have', c.get('count'))}" + (f" / 기준 {need}" if need is not None else ""))
        if c.get("by_source"):
            lines.append("    종류별: " + ", ".join(f"{k} {v}" for k, v in sorted(c["by_source"].items())))
    if res.get("missing"):
        lines.append("누락 원인:")
        lines += [f"  - {m}" for m in res["missing"]]
    lines.append("강제로 내려면 텔레그램 /news --force (지금 모인 자료로 발행) · 기준은 .env GATE_* 로 조절")
    return "\n".join(lines)


def notify_hold(res: dict, attempts: int) -> Optional[str]:
    """텔레그램이 설정돼 있으면 보류 알림 (하루 한 번). → 'sent' | None."""
    try:
        from app.modules.cloud import delivery
        if not delivery._token() or not delivery._chat():
            return None
        delivery._tg("sendMessage", {"chat_id": delivery._chat(), "text": hold_text(res, attempts)[:3900], "disable_web_page_preview": True})
        return "sent"
    except Exception as e:   # noqa: BLE001
        msg = f"{type(e).__name__}: {str(e)[:150]}"
        try:
            from app.modules.cloud import delivery
            msg = delivery._hide(msg)
        except Exception:   # noqa: BLE001
            pass
        _health("warn", f"보류 알림 실패: {msg}")
        return None


# ---------------------------------------------------------------- 게이트를 거친 조판
def run_gated(build: Optional[Callable[[], dict]] = None, *, via: str = "auto",
              check: Callable[[], dict] = check_newspaper_readiness,
              recollect_fn: Callable[[dict], Any] = recollect,
              sleep: Callable[[float], None] = time.sleep,
              notify: Callable[[dict, int], Any] = notify_hold,
              cfg: Optional[dict] = None) -> dict:
    """검사 → PASS 면 build() (조판) · HOLD 면 간격 뒤 모자란 소스만 다시 모으고 재검사 (최대 retry_count 번).
    끝까지 HOLD 면 build 를 부르지 않고 보류 기록 + 알림. → {verdict, attempts, gate, build?, notified?}"""
    cfg = cfg or config()
    if build is None:
        from app.modules.finance import paper
        build = paper.build
    if not _lock.acquire(blocking=False):
        return {"verdict": "BUSY", "attempts": 0, "why": "게이트가 이미 도는 중"}
    try:
        tries = int(cfg["retry_count"])
        res: dict = {}
        for attempt in range(tries + 1):
            if attempt:
                STATE.update(waiting=True, attempt=attempt,
                             next_at=(datetime.now() + timedelta(minutes=cfg["retry_interval_min"])).strftime(TS))
                sleep(cfg["retry_interval_min"] * 60)
                try:
                    recollect_fn(res)
                except Exception as e:   # noqa: BLE001
                    _health("warn", f"재수집 실패: {type(e).__name__}: {e}")
            res = check()
            last_try = attempt == tries
            record(res, attempt, final=res["verdict"] == "PASS" or last_try, via=via)
            if res["verdict"] == "PASS":
                STATE.update(waiting=False, attempt=None, next_at=None)
                _health("info", f"게이트 PASS (시도 {attempt + 1}번째) → 조판")
                return {"verdict": "PASS", "attempts": attempt + 1, "gate": res, "build": build()}
            _health("warn", f"게이트 HOLD (시도 {attempt + 1}/{tries + 1}): " + " · ".join(res.get("missing") or [])[:250])
        STATE.update(waiting=False, attempt=None, next_at=None)
        sent = notify(res, tries + 1)
        return {"verdict": "HOLD", "attempts": tries + 1, "gate": res, "notified": sent}
    finally:
        STATE.update(waiting=False)
        _lock.release()


def status_line(day: Optional[str] = None) -> str:
    """/health 한 줄 — 최근 게이트 판정과 누락 사유."""
    r = last(day)
    if not r:
        return "🚦 신문 게이트: 아직 판정 기록 없음"
    res = r.get("result") or {}
    counts = " · ".join(f"{c.get('label')} {c.get('count', 0)}" + ("" if c.get("ok") else "✗") for c in res.get("checks") or [])
    head = {"PASS": "✅ PASS", "HOLD": "⏸ HOLD", "FORCE": "⏩ FORCE(게이트 건너뜀)"}.get(r["verdict"], r["verdict"])
    tail = " (최종)" if r["final"] and r["verdict"] == "HOLD" else ""
    s = f"🚦 신문 게이트 {r['day']} {str(r['at'])[11:16]} {head}{tail} · {r.get('via') or ''} 시도 {int(r['attempt']) + 1} — {counts}"
    if r["verdict"] == "HOLD" and res.get("missing"):
        s += "\n   누락: " + " / ".join(res["missing"])[:400]
    if STATE.get("waiting"):
        s += f"\n   재시도 대기 중 ({STATE.get('attempt')}번째, {str(STATE.get('next_at'))[11:16]} 에 다시 봄)"
    return s
