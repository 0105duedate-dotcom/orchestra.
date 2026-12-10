"""금융 자료 자동 새로 받기.

서버가 켜져 있으면 30분마다 확인해서, 새벽 4시가 지났는데 오늘 아직 안 받았으면 한 번 받는다
(노트북이 새벽에 꺼져 있었으면 켜진 뒤 첫 확인 때). 미국 주요 지수 종가는 3시간마다 따로 확인한다
(미국 장이 끝나고 FRED·토스에 종가가 올라오는 시각이 날마다 조금씩 달라서) — 이때 지수 캔들(ETF 일봉)과
내 계좌(토스증권 보유 종목)도 함께 새로 받는다(v20). 끄기: .env ORCHESTRA_FIN_AUTO=0
v44 아침 흐름: 7시 뒤 호재·악재 정리(news) → 8시 뒤 섹터 내러티브 살피기(narrative) → 아침 신문(paper — v68 부터 MORNING_PAPER_TIME, 기본 11:00).
  셋은 같은 무료 LLM 을 쓰므로 겹치지 않게 차례로 돌고(narrative.due·paper.due 가 앞의 것이 도는 동안 기다림), 9시에는 정각에 맞춰 깬다(_wait).
화면의 [새로 받기]도 같은 run() 을 뒤에서 돌린다 (한 번에 하나만).
"""
import os
import threading
from datetime import datetime
from typing import Optional

from app.core import cloud_gate
from app.modules.finance import briefing, collect, corr_daily, duel, markets, narrative, news, optimizer, paper, portfolio, portfolio_optimizer, report_hunt, store

state = {"enabled": False, "running": None, "last_result": None, "last_error": None}
_lock = threading.Lock()
_stop = threading.Event()
_thread: Optional[threading.Thread] = None

PARTS = {"all": collect.refresh_all, "macro": collect.refresh_macro,
         "prices": collect.refresh_prices, "companies": collect.refresh_companies,
         "consensus": collect.refresh_consensus, "indices": markets.refresh_market_all,
         "candles": portfolio.refresh_extras, "markets": markets.refresh_all,
         "optuni": optimizer.nightly, "corrdaily": corr_daily.run,
         "poptcorr": portfolio_optimizer.run_daily}   # poptcorr = v71 전제 상관 vs 일일 상관(60·252거래일) 기록 + 이탈 경고
# optuni = ⑦ 구성기 후보(S&P 500·SPY·국채 ETF) 일봉 이어 받기 (v24, 처음 받기는 화면 버튼)
# corrdaily = 매일 상관계수 기록 (v35, 아침 7시 뒤 하루 한 번 — 미국 장 마감 뒤)
# indices = 지수 종가 + 지수 캔들(ETF 일봉) + 내 계좌 (v20) + 시장 지표(지수·원자재·환율·금리, v23)
INDEX_EVERY_HOURS = 3


def _summary(part: str, res: dict) -> dict:
    if part == "all":
        errs = res["macro"]["errors"] + res["prices"]["errors"] + res["companies"]["errors"]
        got = {"거시": len(res["macro"]["series"]), "가격": len(res["prices"]["series"]),
               "기업": len(res["companies"]["companies"]),
               "컨센서스": f"{len((res.get('consensus') or {}).get('done') or [])}번 받음, "
                           f"남은 일 {(res.get('consensus') or {}).get('left')}"}
    elif part == "poptcorr":
        errs = res.get("errors", [])
        got = {"일일 상관 줄": res.get("rows", 0), "전제 이탈 경고": res.get("alerts", 0)}
    elif part == "corrdaily":
        errs = res.get("errors", [])
        got = {"상관 기록": sum(d.get("added", 0) for d in res.get("done") or []), "묶음": len(res.get("done") or [])}
    else:
        errs = res.get("errors", [])
        got = {part: len(res.get("series") or res.get("companies") or res.get("done") or {})}
    if part in ("all", "prices"):
        got["가격 출처"] = (res.get("prices") or res).get("source")
    return {"part": part, "at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "got": got, "errors": errs}


def run(part: str = "all") -> dict:
    """지금 받기 (호출한 스레드에서). 이미 도는 중이면 오류."""
    if part not in PARTS:
        raise collect.FinanceError(f"part 는 {list(PARTS)} 중 하나")
    if not _lock.acquire(blocking=False):
        raise collect.FinanceError(f"이미 받는 중입니다 ({state['running']}).")
    try:
        state["running"] = part
        res = PARTS[part]()
        state["last_result"] = _summary(part, res)
        state["last_error"] = None
        return state["last_result"]
    except Exception as e:
        state["last_error"] = f"{type(e).__name__}: {e}"
        raise
    finally:
        state["running"] = None
        _lock.release()


def run_background(part: str = "all") -> None:
    if part not in PARTS:
        raise collect.FinanceError(f"part 는 {list(PARTS)} 중 하나")
    if state["running"]:
        raise collect.FinanceError(f"이미 받는 중입니다 ({state['running']}).")

    def go():
        try:
            run(part)
        except Exception:
            pass  # state 에 남음
    threading.Thread(target=go, name=f"finance-{part}", daemon=True).start()


OFFLINE_MIN_ERRORS = 5      # v53: 이만큼 이상이 '인터넷 끊김' 오류면 끊긴 채로 받은 것으로 봄
OFFLINE_RERUN_MIN = {"all": 30, "indices": 15}


def _offline_rerun(part: str, at: str, errors) -> bool:
    """v53: 핫스팟이 끊긴 채로 받아 대부분 실패한 받기 — 연결이 돌아오면 다음 날·3시간을 기다리지 않고 다시."""
    from app.core import net
    if net.count_offline(errors) < OFFLINE_MIN_ERRORS:
        return False
    try:
        age = (datetime.now() - datetime.strptime(at or "", "%Y-%m-%d %H:%M:%S")).total_seconds()
    except ValueError:
        return False
    return age > OFFLINE_RERUN_MIN[part] * 60 and net.online()


def _due() -> bool:
    now = datetime.now()
    if now.hour < 4:
        return False
    lr = store.get_setting("last_refresh") or {}
    last = lr.get("at", "")
    return last[:10] != now.strftime("%Y-%m-%d") or _offline_rerun("all", last, lr.get("errors"))


def _indices_due() -> bool:
    last = (store.get_setting("indices_at") or {}).get("at")
    if not last:
        return True
    lr = state.get("last_result") or {}
    if lr.get("part") == "indices" and _offline_rerun("indices", lr.get("at"), lr.get("errors")):
        return True
    try:
        return (datetime.now() - datetime.strptime(last, "%Y-%m-%d %H:%M:%S")).total_seconds() > INDEX_EVERY_HOURS * 3600
    except ValueError:
        return True


def _loop() -> None:
    _stop.wait(20)  # 서버가 다 뜬 뒤에
    while not _stop.is_set():
        if not cloud_gate.jobs_allowed():   # v62: 클라우드 교대 — 다른 기계(노트북/워커)가 임대를 쥔 동안은 쉼
            _stop.wait(60)
            continue
        try:   # 장외(주간거래·장전)로 미리 생긴 미국 봉 지우기 — 상단 지수·캔들은 끝난 정규장까지만 (2026-11-05)
            collect.purge_unfinished_us()
        except Exception as e:
            state["last_error"] = f"장외 봉 지우기: {type(e).__name__}: {e}"
        try:
            if _due() and not state["running"]:
                run("all")
                run("candles")
                try:
                    run("optuni")
                except Exception as e:
                    state["last_error"] = f"구성기 일봉: {type(e).__name__}: {e}"
            elif _indices_due() and not state["running"]:
                run("indices")
        except Exception as e:
            state["last_error"] = f"{type(e).__name__}: {e}"
        try:   # v35: 매일 상관계수 기록 — 다른 받기와 따로 (실패해도 다음 확인 때 다시)
            if corr_daily.due() and not state["running"]:
                run("corrdaily")
        except Exception as e:
            state["last_error"] = f"상관 기록: {type(e).__name__}: {e}"
        try:   # v71: 전제 상관 vs 일일 상관 (60·252거래일) — 아침 7시 뒤 하루 한 번, 경고가 있으면 텔레그램
            if portfolio_optimizer.daily_due() and not state["running"]:
                run("poptcorr")
        except Exception as e:
            state["last_error"] = f"일일 상관(v71): {type(e).__name__}: {e}"
        try:   # v43: 보유 종목 호재·악재 정리 — 아침 7시·저녁 7시 뒤 한 번씩, 자기 잠금으로 따로 돈다
            if news.due():
                news.run_background()
        except Exception as e:
            state["last_error"] = f"호재·악재: {type(e).__name__}: {e}"
        try:   # v44: 섹터 내러티브 — 아침 8시·저녁 8시 뒤 한 번씩 (호재·악재 정리가 도는 동안은 기다림)
            if narrative.due():
                narrative.run_background()
        except Exception as e:
            state["last_error"] = f"내러티브: {type(e).__name__}: {e}"
        try:   # v45: 아침 사전 정리 — 8:15 밤사이 미국 시장·전문가 코멘트, 8:40 한국 아침 방송·매체 (갈래마다 다른 무료 LLM, 신문보다 먼저)
            if briefing.due():
                briefing.run_background()
        except Exception as e:
            state["last_error"] = f"아침 사전 정리: {type(e).__name__}: {e}"
        try:   # v44: 아침 신문 — 9시 (위 둘이 돌고 있으면 끝나기를 45분까지 기다림)
            if paper.due():
                paper.run_background(gate=True)   # v74: 오늘 첫 호는 수집 완료 게이트(paper_gate)를 통과해야만 조판
        except Exception as e:
            state["last_error"] = f"아침 신문: {type(e).__name__}: {e}"
        try:   # v66: 다 쓴 아침 신문을 텔레그램으로 (PAPER_TELEGRAM — 기본은 클라우드 워커만, app/modules/cloud/delivery.py)
            from app.modules.cloud import delivery
            delivery.maybe()
        except Exception as e:
            state["last_error"] = f"신문 배달: {type(e).__name__}: {e}"
        try:   # v63: 레포트 논리 찾기 — 저녁 8시 뒤 하루 한 번 (9시 대결 전에 새 레포트가 들어가게)
            if report_hunt.due():
                report_hunt.run_background()
        except Exception as e:
            state["last_error"] = f"레포트 논리 찾기: {type(e).__name__}: {e}"
        try:   # v47: 리포트 대결 — 저녁 9시 뒤 하루 한 번, 새 리포트가 들어온 보유 종목만 (2개까지)
            todo = duel.due()
            if todo:
                duel.run_background(todo)
        except Exception as e:
            state["last_error"] = f"리포트 대결: {type(e).__name__}: {e}"
        _stop.wait(_wait())


def _wait() -> float:
    """다음 확인까지 쉬는 초. 보통 30분. 아침 신문 9시에는 정각에 맞춰 깨고, 앞의 모으기가 돌고 있어 차례를 기다릴 때는 2분마다 본다."""
    try:
        if news.STATE["running"] or narrative.STATE["running"] or briefing.STATE["running"] or paper.waiting():
            return 120
        h = news._kst().hour
        if 7 <= h <= paper.paper_desk.paper_time()[0] or (h < 15 and briefing.prio_waiting()):   # v68: 신문 시각(MORNING_PAPER_TIME, 기본 11:00)까지   # v45: 아침 흐름 동안은 5분마다 본다 · v47: 위폴 아침 방송 요약을 기다리는 동안에도(늦으면 추가판)
            return max(30, min(300, paper.seconds_to_next()))
        return max(30, min(30 * 60, paper.seconds_to_next()))
    except Exception:   # noqa: BLE001
        return 30 * 60


def start() -> None:
    global _thread
    if os.environ.get("ORCHESTRA_FIN_AUTO", "1").strip() in ("0", "false", "off", "no"):
        return
    state["enabled"] = True
    _stop.clear()
    _thread = threading.Thread(target=_loop, name="finance-daily", daemon=True)
    _thread.start()


def stop() -> None:
    _stop.set()
