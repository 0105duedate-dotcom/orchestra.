"""금융 자료 자동 새로 받기.

서버가 켜져 있으면 30분마다 확인해서, 새벽 4시가 지났는데 오늘 아직 안 받았으면 한 번 받는다
(노트북이 새벽에 꺼져 있었으면 켜진 뒤 첫 확인 때). 미국 주요 지수 종가는 3시간마다 따로 확인한다
(미국 장이 끝나고 FRED·토스에 종가가 올라오는 시각이 날마다 조금씩 달라서) — 이때 지수 캔들(ETF 일봉)과
내 계좌(토스증권 보유 종목)도 함께 새로 받는다(v20). 끄기: .env ORCHESTRA_FIN_AUTO=0
화면의 [새로 받기]도 같은 run() 을 뒤에서 돌린다 (한 번에 하나만).
"""
import os
import threading
from datetime import datetime
from typing import Optional

from app.modules.finance import collect, corr_daily, markets, news, optimizer, portfolio, store

state = {"enabled": False, "running": None, "last_result": None, "last_error": None}
_lock = threading.Lock()
_stop = threading.Event()
_thread: Optional[threading.Thread] = None

PARTS = {"all": collect.refresh_all, "macro": collect.refresh_macro,
         "prices": collect.refresh_prices, "companies": collect.refresh_companies,
         "consensus": collect.refresh_consensus, "indices": markets.refresh_market_all,
         "candles": portfolio.refresh_extras, "markets": markets.refresh_all,
         "optuni": optimizer.nightly, "corrdaily": corr_daily.run}   # optuni = ⑦ 구성기 후보(S&P 500·SPY·국채 ETF) 일봉 이어 받기 (v24, 처음 받기는 화면 버튼)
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


def _due() -> bool:
    now = datetime.now()
    if now.hour < 4:
        return False
    last = (store.get_setting("last_refresh") or {}).get("at", "")
    return last[:10] != now.strftime("%Y-%m-%d")


def _indices_due() -> bool:
    last = (store.get_setting("indices_at") or {}).get("at")
    if not last:
        return True
    try:
        return (datetime.now() - datetime.strptime(last, "%Y-%m-%d %H:%M:%S")).total_seconds() > INDEX_EVERY_HOURS * 3600
    except ValueError:
        return True


def _loop() -> None:
    _stop.wait(20)  # 서버가 다 뜬 뒤에
    while not _stop.is_set():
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
        try:   # v43: 보유 종목 호재·악재 정리 — 아침 7시·저녁 7시 뒤 한 번씩, 자기 잠금으로 따로 돈다
            if news.due():
                news.run_background()
        except Exception as e:
            state["last_error"] = f"호재·악재: {type(e).__name__}: {e}"
        _stop.wait(30 * 60)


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
