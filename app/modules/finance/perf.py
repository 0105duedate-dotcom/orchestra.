"""금융 ② 기간 성과 — 기준일 계좌에서 무엇을 바꿨고, 얼마를 실현했고, 지수보다 잘했나 (v42, 병철 요청 2026-11-04).

'2026.10.15 매입금액을 기준으로 포트폴리오를 어떻게 수정했는지, 얼만큼의 실현손익을 거뒀는지,
 내 기간 수익률과 지수의 수익률을 비교'.

재료
- fin_portfolio_days: 하루 한 줄 계좌 기록(종목마다 수량·평균 매입가·현재가). 기록끼리 수량 차이 = 그 사이에 사고판 것.
- fin_ohlc: 종목·SPY·QQQ 일봉 종가(토스 수정주가).
- (있으면) 토스증권 주문 내역 GET /api/v1/orders?status=CLOSED — 진짜 체결가·수수료. 읽기만, 주문은 절대 내지 않는다.
  막히면(권한·연결) 기록만으로 '추정'한다.

계산
1. 미국 거래일 d 마다 '그날 장이 끝난 뒤의 보유' = 장 마감(동부 16:00 → 한국 05:00/06:00) 뒤 가장 먼저 남은 기록.
2. 사고판 값(흐름 F):  산 것 = 매입금액 변화(평균가 × 수량, 이동평균이라 그대로 체결 금액) / 판 것 = 토스 체결가, 없으면 그날 종가(추정).
3. 실현손익 = 판 수량 × (판 값 − 판 직전 평균 매입가). 평균 매입가는 팔아도 안 바뀐다(이동평균법).
4. 시간가중수익률(TWR): 하루 수익률 r = (오늘 평가 − 오늘 흐름) ÷ 어제 평가 − 1 을 곱해 쌓는다.
   돈을 더 넣거나 뺀 것은 수익이 아니므로 빼고 '고른 종목이 낸 수익'만 본다 — 지수 수익률과 같은 잣대.
5. 손익 금액 = 지금 평가 − 기준 평가 − 순매수 = 실현손익 + 평가손익 변화.
6. '그대로 뒀다면' = 기준일 수량을 끝까지 들고 있었을 때. 지수 = SPY(S&P 500)·QQQ(나스닥 100) 종가.

규칙: 사라·팔라는 판단은 쓰지 않는다. 계좌 정보는 MCP 로 내보내지 않는다.
"""
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from typing import Optional

from app.modules.finance import collect, portfolio
from app.modules.finance.collect import FinanceError

BASE_DEFAULT = "2026-10-15"
BENCH = (("SPY", "S&P 500 (SPY)"), ("QQQ", "나스닥 100 (QQQ)"))
ORDERS_RECHECK_MIN = 60
NOTE = ("시간가중수익률 = 돈을 더 넣거나 뺀 효과를 빼고, 종목 고르기·사고팔기만의 수익률(지수와 같은 잣대). "
        "달러 기준 = 주가만, 원화 기준 = 그날 환율로 바꾼 값(환율 효과 포함). 배당은 넣지 않았습니다. "
        "판 값에 '추정'이 붙은 것은 토스 체결 내역을 못 받아 그날 종가로 계산한 것입니다. 과거 결과일 뿐 추천이 아닙니다.")


# ---------------------------------------------------------------- 미국 장 시간 (한국 시각)

def _nth_sunday(y: int, m: int, n: int) -> date:
    d = date(y, m, 1)
    d += timedelta(days=(6 - d.weekday()) % 7)
    return d + timedelta(weeks=n - 1)


def _dst(d: date) -> bool:
    """미국 서머타임: 3월 둘째 일요일 ~ 11월 첫째 일요일."""
    return _nth_sunday(d.year, 3, 2) <= d < _nth_sunday(d.year, 11, 1)


def close_kst(d: date) -> datetime:
    """그 거래일 장 마감(동부 16:00)의 한국 시각."""
    return datetime(d.year, d.month, d.day) + timedelta(hours=16 + (13 if _dst(d) else 14))


def _parse(t: str) -> Optional[datetime]:
    try:
        return datetime.strptime(t[:19], "%Y-%m-%d %H:%M:%S")
    except (TypeError, ValueError):
        return None


def _parse_any(v) -> Optional[datetime]:
    """토스 시각 → 한국 시각(시간대 없음). ISO(+09:00/Z) · epoch(초/밀리초)."""
    if v in (None, ""):
        return None
    try:
        if isinstance(v, (int, float)) or str(v).isdigit():
            x = float(v)
            x = x / 1000 if x > 1e11 else x
            return datetime.fromtimestamp(x, timezone.utc).replace(tzinfo=None) + timedelta(hours=9)
        s = str(v).replace("Z", "+00:00")
        t = datetime.fromisoformat(s)
        if t.tzinfo is not None:
            t = t.astimezone(timezone.utc).replace(tzinfo=None) + timedelta(hours=9)
        return t
    except (TypeError, ValueError, OSError):
        return None


# ---------------------------------------------------------------- 재료

def _snapshots() -> list[dict]:
    out = []
    for r in portfolio._q("SELECT day, taken_at, source, summary, items FROM fin_portfolio_days ORDER BY day"):
        t = _parse(r["taken_at"])
        if not t:
            continue
        s = json.loads(r["summary"] or "{}")
        items = {}
        for it in json.loads(r["items"] or "[]"):
            sym = str(it.get("symbol") or "").upper()
            if sym and (it.get("qty") or 0) > 0:
                items[sym] = it
        out.append({"day": r["day"], "taken": t, "source": r["source"], "summary": s, "items": items, "fx": s.get("fx")})
    return out


def _toss_fills(since: date, force: bool = False) -> dict:
    """토스 주문 내역(체결된 것) — 1시간 보관. → {fills, error, checked}"""
    meta = portfolio._setting("perf:orders") or {}
    try:
        fresh = (datetime.now() - datetime.strptime(meta.get("checked") or "", "%Y-%m-%d %H:%M:%S")).total_seconds() < ORDERS_RECHECK_MIN * 60
    except ValueError:
        fresh = False
    if fresh and not force and (meta.get("since") or "9999") <= since.isoformat():
        return meta
    if not collect.toss_ready():
        return {"fills": [], "error": "토스증권 키 없음", "checked": portfolio._now()}
    fills, err = [], None
    try:
        accounts = [a for a in collect.fetch_toss_accounts() if a.get("accountSeq") is not None]
        accounts = [a for a in accounts if (a.get("accountType") or "BROKERAGE") == "BROKERAGE"] or accounts
        for a in accounts:
            cursor, pages = None, 0
            while pages < 30:
                params = {"status": "CLOSED"}
                if cursor:
                    params["cursor"] = cursor
                res = collect._toss_get_account("/api/v1/orders", a["accountSeq"], params).get("result") or {}
                orders = res.get("orders") if isinstance(res, dict) else res
                orders = orders or []
                oldest = None
                for o in orders:
                    ex = o.get("execution") or {}
                    q = portfolio._f(ex.get("filledQuantity") or o.get("filledQuantity") or o.get("executedQuantity"))
                    px = portfolio._f(ex.get("averageFilledPrice") or o.get("executionAveragePrice") or o.get("averageFilledPrice"))
                    t = _parse_any(ex.get("filledAt") or o.get("filledAt") or o.get("orderedAt"))
                    to = _parse_any(o.get("orderedAt")) or t
                    if to and (oldest is None or to < oldest):
                        oldest = to
                    side = str(o.get("side") or o.get("orderSide") or "").upper()
                    side = "BUY" if ("BUY" in side or "매수" in side or side == "BID") else "SELL" if ("SELL" in side or "매도" in side or side == "ASK") else ""
                    if not (q and q > 0 and px and t and side):
                        continue
                    fills.append({"symbol": str(o.get("symbol") or "").upper(), "side": side, "qty": q, "price": px,
                                  "fee": (portfolio._f(ex.get("commission")) or 0) + (portfolio._f(ex.get("tax")) or 0),
                                  "currency": (o.get("currency") or "").upper(), "at": t.strftime("%Y-%m-%d %H:%M:%S")})
                cursor = res.get("nextCursor") if isinstance(res, dict) else None
                pages += 1
                if not (isinstance(res, dict) and res.get("hasNext") and cursor) or (oldest and oldest.date() < since - timedelta(days=3)):
                    break
    except FinanceError as e:
        err = f"토스 주문 내역을 받지 못함 — {e}"
    except Exception as e:   # noqa: BLE001 — 주문 내역은 덤, 없어도 기록으로 계산
        err = f"토스 주문 내역을 받지 못함 — {type(e).__name__} {e}"
    meta = {"fills": fills, "error": err, "checked": portfolio._now(), "since": since.isoformat()}
    portfolio._set_setting("perf:orders", meta)
    return meta


def _closes(symbols: list[str]) -> dict[str, dict[str, float]]:
    def one(s):
        try:
            rows = portfolio.ensure_ohlc(s, 1)["rows"]
        except Exception:   # noqa: BLE001 — 없는 종목은 기록의 현재가로
            rows = portfolio.ohlc_rows(s)
        return s, {r[0]: r[4] for r in rows if r[4]}
    with ThreadPoolExecutor(max_workers=4) as ex:
        return dict(ex.map(one, symbols))


def _price_at(closes: dict, d: str) -> Optional[float]:
    if d in closes:
        return closes[d]
    prior = [k for k in closes if k <= d]
    return closes[max(prior)] if prior else None


# ---------------------------------------------------------------- 본 계산

def performance(base: str = BASE_DEFAULT, refresh_orders: bool = False) -> dict:
    snaps = _snapshots()
    if not snaps:
        raise FinanceError("계좌 기록이 아직 없습니다 — 먼저 '내 계좌'를 불러와 주세요.")
    try:
        base_d = date.fromisoformat(base)
    except ValueError:
        raise FinanceError("기준일은 YYYY-MM-DD") from None
    after = [s for s in snaps if s["day"] >= base]
    if not after:
        raise FinanceError(f"{base} 뒤의 계좌 기록이 없습니다.")
    b = after[0]

    syms = sorted({k for s in snaps if s["day"] >= base for k in s["items"]})
    closes = _closes(syms + [x for x, _ in BENCH])
    spy = closes.get("SPY") or {}
    tdays = sorted(spy)
    if not tdays:
        raise FinanceError("SPY 일봉이 없어 거래일을 알 수 없습니다 — 잠시 뒤 다시 열어 주세요.")

    # 기준 거래일 d0 = 기준 기록 전에 끝난 마지막 장
    done = [d for d in tdays if close_kst(date.fromisoformat(d)) <= b["taken"]]
    if not done:
        raise FinanceError("기준 기록 전의 거래일 종가가 없습니다.")
    d0 = done[-1]
    sessions = [d for d in tdays if d > d0]

    def snap_for(d: str) -> dict:
        c = close_kst(date.fromisoformat(d))
        later = [s for s in snaps if s["taken"] >= c and s["day"] >= b["day"]]
        return later[0] if later else snaps[-1]

    fx_by_day = sorted((s["taken"], s["fx"]) for s in snaps if s.get("fx"))

    def fx_at(d: str) -> Optional[float]:
        c = close_kst(date.fromisoformat(d))
        prior = [f for t, f in fx_by_day if t <= c + timedelta(hours=18)]
        return prior[-1] if prior else (fx_by_day[0][1] if fx_by_day else None)

    orders = _toss_fills(base_d - timedelta(days=1), refresh_orders)
    manual = portfolio._setting("perf:prices") or {}
    fills = [(t, f) for f in orders.get("fills") or [] if (t := _parse(f["at"]))]

    def fills_between(t_from: datetime, t_to: datetime) -> dict[tuple, dict]:
        """앞 기록 ~ 이번 기록 사이에 체결된 것 (주간거래·장전·장후 포함) → (symbol, side) 로 합침."""
        out: dict[tuple, dict] = {}
        for t, f in fills:
            if t_from < t <= t_to:
                g = out.setdefault((f["symbol"], f["side"]), {"qty": 0.0, "amt": 0.0, "fee": 0.0})
                g["qty"] += f["qty"]; g["amt"] += f["qty"] * f["price"]; g["fee"] += f.get("fee") or 0
        return out

    def usd(amount: float, it: dict, d: str) -> float:
        if (it.get("currency") or "USD").upper() == "KRW":
            fx = fx_at(d)
            return amount / fx if fx else 0.0
        return amount

    def px(sym: str, d: str, snap: dict) -> Optional[float]:
        p = _price_at(closes.get(sym) or {}, d)
        if p is None:
            it = snap["items"].get(sym) or {}
            p = it.get("last") or it.get("avg")
        return p

    # ---- 거래일마다
    hold = {k: dict(v) for k, v in b["items"].items()}
    base_hold = {k: dict(v) for k, v in b["items"].items()}
    V0 = sum(usd(it["qty"] * (px(s, d0, b) or 0), it, d0) for s, it in hold.items())
    fx0 = fx_at(d0)
    series = [{"d": d0, "twr": 100.0, "twr_krw": 100.0, "hold": 100.0, "value": V0, "flow": 0.0,
               **{x: 100.0 for x, _ in BENCH}}]
    trades, realized = [], {}
    prevV, prevVK, twr, twr_k = V0, V0 * (fx0 or 0), 1.0, 1.0
    prev_sn = b
    for d in sessions:
        sn = snap_for(d)
        new = sn["items"]
        flow = 0.0
        win = fills_between(prev_sn["taken"], sn["taken"]) if sn is not prev_sn else {}
        prev_sn = sn
        for sym in sorted(set(hold) | set(new)):
            a, n = hold.get(sym), new.get(sym)
            qa, qn = (a or {}).get("qty") or 0.0, (n or {}).get("qty") or 0.0
            dq = qn - qa
            if abs(dq) < 1e-9:
                continue
            it = n or a
            close = px(sym, d, sn)
            side = "BUY" if dq > 0 else "SELL"
            tf = win.get((sym, side))
            fee = 0.0
            key = f"{sym}|{d}|{side}"
            seen = [p for p in (close, (a or {}).get("last"), (n or {}).get("last")) if p]
            if manual.get(key):
                price, how = float(manual[key]), "직접 적음"
            elif tf and tf["qty"] > 0:
                price, how, fee = tf["amt"] / tf["qty"], "토스 체결", tf["fee"]
            elif dq > 0:
                ca = (a or {}).get("avg", 0) * qa
                cn = (n or {}).get("avg", 0) * qn
                price = (cn - ca) / dq if dq else None
                how = "매입금액 변화"
                if not price or (close and not (0.7 * close < price < 1.3 * close)):
                    price, how = close, "그날 종가(추정)"
            else:
                price, how = close, "그날 종가(추정)"
            price = price or 0.0
            amt = dq * price   # 산 것 +, 판 것 −
            flow += usd(amt + fee, it, d)   # 수수료는 산 쪽이든 판 쪽이든 내 돈이 더 들어간 것 → 수익률에서 빠짐
            tr = {"session": d, "record": sn["day"], "symbol": sym, "name": it.get("name") or sym, "side": side,
                  "qty": round(abs(dq), 6), "qty_before": qa, "qty_after": qn, "price": round(price, 4),
                  "currency": (it.get("currency") or "USD").upper(), "amount": round(abs(amt), 2), "price_from": how,
                  "fee": round(fee, 2) if fee else None, "avg_before": (a or {}).get("avg"), "close": close, "key": key,
                  "range": [round(min(seen), 2), round(max(seen), 2)] if seen else None}
            # 추정인데 기록 사이 가격(종가 · 앞뒤 기록의 장외 현재가)이 3% 넘게 벌어지면 실제 체결가를 적어 달라고 표시
            tr["check"] = bool("추정" in how and seen and min(seen) > 0 and max(seen) / min(seen) - 1 > 0.03)
            if dq < 0:
                avg_b = (a or {}).get("avg") or 0
                rp = abs(dq) * (price - avg_b) - fee
                tr["realized"] = round(rp, 2)
                tr["realized_rate"] = round((price / avg_b - 1) * 100, 2) if avg_b else None
                tr["realized_usd"] = round(usd(rp, it, d), 2)
                fxd = fx_at(d)
                tr["realized_krw"] = round(rp * fxd) if tr["currency"] == "USD" and fxd else round(rp) if tr["currency"] == "KRW" else None
                r = realized.setdefault(sym, {"usd": 0.0, "krw": 0.0, "qty": 0.0, "name": tr["name"]})
                r["usd"] += tr["realized_usd"]; r["krw"] += tr["realized_krw"] or 0; r["qty"] += abs(dq)
            trades.append(tr)
        hold = {k: dict(v) for k, v in new.items()}
        V = sum(usd(it["qty"] * (px(s, d, sn) or 0), it, d) for s, it in hold.items())
        fx = fx_at(d) or fx0 or 0
        if prevV > 0:
            twr *= (V - flow) / prevV
        VK, FK = V * fx, flow * fx
        if prevVK > 0:
            twr_k *= (VK - FK) / prevVK
        VH = sum(usd(it["qty"] * (px(s, d, sn) or 0), it, d) for s, it in base_hold.items())
        row = {"d": d, "twr": round(twr * 100, 3), "twr_krw": round(twr_k * 100, 3), "hold": round(VH / V0 * 100, 3) if V0 else None,
               "value": round(V, 2), "flow": round(flow, 2), "fx": fx}
        for x, _ in BENCH:
            c0, c1 = _price_at(closes.get(x) or {}, d0), _price_at(closes.get(x) or {}, d)
            row[x] = round(c1 / c0 * 100, 3) if c0 and c1 else None
        series.append(row)
        prevV, prevVK = V, VK

    last = series[-1]
    dN = last["d"]
    snN = snap_for(dN) if sessions else b

    def mdd(key):
        peak, worst = None, 0.0
        for r in series:
            v = r.get(key)
            if v is None:
                continue
            peak = v if peak is None or v > peak else peak
            worst = min(worst, v / peak - 1)
        return round(worst * 100, 2)

    flows = sum(r["flow"] for r in series)
    buys = sum(usd(t["amount"], t, t["session"]) for t in trades if t["side"] == "BUY")
    sells = sum(usd(t["amount"], t, t["session"]) for t in trades if t["side"] == "SELL")
    profit = last["value"] - V0 - flows
    real_usd = sum(r["usd"] for r in realized.values())
    real_krw = sum(r["krw"] for r in realized.values())

    # ---- 종목별: 기준 → 지금
    def weight_map(items, d, snap):
        vals = {s: usd(it["qty"] * (px(s, d, snap) or 0), it, d) for s, it in items.items()}
        tot = sum(vals.values()) or 1
        return vals, {s: v / tot * 100 for s, v in vals.items()}
    v_b, w_b = weight_map(b["items"], d0, b)
    v_n, w_n = weight_map(snN["items"], dN, snN)
    rows = []
    for sym in sorted(set(b["items"]) | set(snN["items"]) | set(realized), key=lambda s: -(v_n.get(s, 0) + v_b.get(s, 0))):
        a, n = b["items"].get(sym), snN["items"].get(sym)
        qa, qn = (a or {}).get("qty") or 0.0, (n or {}).get("qty") or 0.0
        if qa == 0 and qn > 0:
            what = "새로 삼"
        elif qa > 0 and qn == 0:
            what = "모두 팜"
        elif qn > qa + 1e-9:
            what = "늘림"
        elif qn < qa - 1e-9:
            what = "줄임"
        else:
            what = "그대로"
        if qa == 0 and qn == 0:
            what = "사고 팜"   # 기준 뒤에 사서 다 판 종목
        it = n or a or {"name": (realized.get(sym) or {}).get("name", sym)}
        pN = px(sym, dN, snN) if n else None
        rows.append({"symbol": sym, "name": it.get("name") or sym, "change": what, "qty_base": qa, "qty_now": qn,
                     "weight_base": round(w_b.get(sym, 0), 2), "weight_now": round(w_n.get(sym, 0), 2),
                     "avg_base": (a or {}).get("avg"), "avg_now": (n or {}).get("avg"), "price_now": pN,
                     "unrealized_usd": round(usd(qn * (pN - n["avg"]), n, dN), 2) if n and pN and n.get("avg") else None,
                     "realized_usd": round(realized[sym]["usd"], 2) if sym in realized else None,
                     "realized_krw": round(realized[sym]["krw"]) if sym in realized else None,
                     "trades": sum(1 for t in trades if t["symbol"] == sym)})

    unreal_b = sum(usd(it["qty"] * ((px(s, d0, b) or 0) - (it.get("avg") or 0)), it, d0) for s, it in b["items"].items())
    unreal_n = sum(usd(it["qty"] * ((px(s, dN, snN) or 0) - (it.get("avg") or 0)), it, dN) for s, it in snN["items"].items())
    bs, ns = b["summary"], snN["summary"]
    ests = sum(1 for t in trades if "추정" in t["price_from"])
    return {
        "base": {"day": b["day"], "taken_at": b["taken"].strftime("%Y-%m-%d %H:%M"), "session": d0,
                 "cost_krw": bs.get("cost_krw"), "value_krw": bs.get("value_krw"), "fx": bs.get("fx"),
                 "cost_usd": round(sum(usd((it.get("avg") or 0) * it["qty"], it, d0) for it in b["items"].values()), 2),
                 "value_usd": round(V0, 2), "n": len(b["items"])},
        "end": {"session": dN, "record": snN["day"], "value_usd": last["value"], "fx": last.get("fx") or fx0,
                "cost_krw": ns.get("cost_krw"), "value_krw": ns.get("value_krw"), "n": len(snN["items"])},
        "returns": {"twr_usd": round(last["twr"] - 100, 2), "twr_krw": round(last["twr_krw"] - 100, 2),
                    "hold_usd": round(last["hold"] - 100, 2) if last.get("hold") is not None else None,
                    **{x: (round(last[x] - 100, 2) if last.get(x) is not None else None) for x, _ in BENCH},
                    "mdd_twr": mdd("twr"), **{f"mdd_{x}": mdd(x) for x, _ in BENCH}},
        "money": {"profit_usd": round(profit, 2), "realized_usd": round(real_usd, 2), "realized_krw": round(real_krw),
                  "unrealized_change_usd": round(unreal_n - unreal_b, 2), "unrealized_base_usd": round(unreal_b, 2),
                  "unrealized_now_usd": round(unreal_n, 2), "bought_usd": round(buys, 2), "sold_usd": round(sells, 2),
                  "net_in_usd": round(flows, 2),
                  "buy_fees_usd": round(sum(usd(t["fee"] or 0, t, t["session"]) for t in trades if t["side"] == "BUY"), 2)},
        "bench": [{"symbol": x, "label": lb} for x, lb in BENCH],
        "series": series, "holdings": rows, "trades": trades[::-1],
        "orders": {"error": orders.get("error"), "checked": orders.get("checked"), "fills": len(orders.get("fills") or [])},
        "estimated_trades": ests, "check_trades": sum(1 for t in trades if t.get("check")),
        "days": [s["day"] for s in snaps], "note": NOTE,
    }


def set_price(key: str, price: Optional[float]) -> dict:
    """매매 한 건의 실제 체결가(그 종목 통화, 1주 값)를 직접 적는다. key = '티커|거래일|BUY/SELL'. 비우면 지움."""
    parts = (key or "").split("|")
    if len(parts) != 3 or parts[2] not in ("BUY", "SELL"):
        raise FinanceError("key 는 '티커|YYYY-MM-DD|BUY/SELL'")
    try:
        date.fromisoformat(parts[1])
    except ValueError:
        raise FinanceError("거래일은 YYYY-MM-DD") from None
    m = portfolio._setting("perf:prices") or {}
    if price is None:
        m.pop(key, None)
    else:
        if not (0 < price < 10_000_000):
            raise FinanceError("체결가는 0 보다 큰 숫자")
        m[key] = round(float(price), 6)
    portfolio._set_setting("perf:prices", m)
    return m
