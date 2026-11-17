"""시장 지도 — finviz 종가 히트맵 (v46, 병철 요청 2026-11-12 '섹터 정리는 finviz 종가 히트맵으로').

무엇을: S&P 500 종목마다 지난 거래일 하루 등락률을 finviz 지도(finviz.com/map.ashx?t=sec)가 쓰는 값 그대로 받아(/api/map_perf.ashx?t=sec — 종목: 등락률 %),
  섹터별로 묶어 '어느 섹터가 오르고 내렸나 · 그 안에서 누가 끌었나'를 낸다. 아침 신문의 산업면 머리 그림과 섹터 정리 기사의 재료.
  그림은 finviz 화면을 떠 오는 것이 아니라 그 숫자로 orchestra 가 다시 그린 지도(화면 fin_paper.js 가 SVG 로) — 색 = finviz 등락률, 칸 크기 = S&P 500 안 비중.
  비중: SPY ETF 보유 내역(운용사 SSGA 가 매일 올리는 xlsx — Ticker · Weight · Sector). 3일마다 다시 받고 fin_settings 'spy_weights' 에 둔다. 못 받으면 칸 크기를 같게.
  섹터 이름: SSGA 파일의 Sector → 없으면 fin_universe(GICS). 한국어 이름은 narrative.SECTORS.
장중에 만들면(미국 정규장이 열려 있는 동안) finviz 값은 그 순간 값이라 live=True 로 표시한다 — 아침 9시(한국)에는 장이 끝난 뒤라 종가.
"""
from __future__ import annotations

import io
import json
import re
import zipfile
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta
from typing import Optional

from app.core.db import get_conn
from app.modules.finance import collect, news
from app.modules.finance import portfolio as P

PERF_URL = "https://finviz.com/api/map_perf.ashx?t=sec"
MAP_URL = "https://finviz.com/map.ashx?t=sec"
SPY_URL = "https://www.ssga.com/us/en/intermediary/library-content/products/fund-data/etfs/us/holdings-daily-us-en-spy.xlsx"
WEIGHT_DAYS = 3
SECTOR_KO = {"Information Technology": "기술", "Communication Services": "통신서비스", "Consumer Discretionary": "경기소비재", "Consumer Staples": "필수소비재",
             "Energy": "에너지", "Financials": "금융", "Health Care": "헬스케어", "Industrials": "산업재", "Materials": "소재", "Real Estate": "부동산",
             "Utilities": "유틸리티"}
SAME_CO = {"GOOG": "GOOGL", "GOOGL": "GOOG", "FOX": "FOXA", "FOXA": "FOX", "NWS": "NWSA", "NWSA": "NWS"}
_NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}


def _norm(t: str) -> str:
    return (t or "").strip().upper().replace(".", "-").replace("/", "-")


def fetch_perf() -> dict[str, float]:
    raw = collect._get(PERF_URL, ua=news.UA_BROWSER, timeout=25, headers={"Accept": "application/json", "Referer": MAP_URL})
    nodes = (json.loads(raw) or {}).get("nodes") or {}
    return {_norm(k): float(v) for k, v in nodes.items() if isinstance(v, (int, float))}


def _xlsx_rows(raw: bytes) -> list[list[str]]:
    """xlsx 첫 시트의 줄들 (표준 라이브러리만으로)."""
    z = zipfile.ZipFile(io.BytesIO(raw))
    shared = []
    if "xl/sharedStrings.xml" in z.namelist():
        for si in ET.fromstring(z.read("xl/sharedStrings.xml")).findall("m:si", _NS):
            shared.append("".join(t.text or "" for t in si.iter("{%s}t" % _NS["m"])))
    sheet = next(n for n in sorted(z.namelist()) if n.startswith("xl/worksheets/sheet"))
    rows = []
    for row in ET.fromstring(z.read(sheet)).iter("{%s}row" % _NS["m"]):
        cells = {}
        for c in row.findall("m:c", _NS):
            col = re.sub(r"\d", "", c.get("r") or "")
            v, t = c.find("m:v", _NS), c.get("t")
            if t == "s" and v is not None:
                val = shared[int(v.text)]
            elif t == "inlineStr":
                val = "".join(x.text or "" for x in c.iter("{%s}t" % _NS["m"]))
            else:
                val = v.text if v is not None else ""
            cells[col] = (val or "").strip()
        if cells:
            width = max(_col(k) for k in cells) + 1
            rows.append([cells.get(_letter(i), "") for i in range(width)])
    return rows


def _col(letters: str) -> int:
    n = 0
    for ch in letters:
        n = n * 26 + (ord(ch) - 64)
    return n - 1


def _letter(i: int) -> str:
    s = ""
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        s = chr(65 + r) + s
    return s


def weights(force: bool = False) -> dict:
    """→ {at, w: {종목: 비중 %}, sector: {종목: 섹터}} — SPY 보유 내역. 3일마다 다시 받고, 못 받으면 먼저 받아 둔 것."""
    old = P._setting("spy_weights") or {}
    try:
        fresh = old.get("at") and (datetime.now() - datetime.strptime(old["at"], "%Y-%m-%d %H:%M:%S")).days < WEIGHT_DAYS
    except ValueError:
        fresh = False
    if old.get("w") and fresh and not force:
        return old
    try:
        rows = _xlsx_rows(collect._get(SPY_URL, ua=news.UA_BROWSER, timeout=40))
        hi = next(i for i, r in enumerate(rows) if "Ticker" in r and "Weight" in r)
        head = rows[hi]
        ti, wi, si = head.index("Ticker"), head.index("Weight"), (head.index("Sector") if "Sector" in head else None)
        w, sec = {}, {}
        for r in rows[hi + 1:]:
            if len(r) <= max(ti, wi) or not r[ti] or r[ti] in ("-", "CASH_USD"):
                continue
            try:
                w[_norm(r[ti])] = round(float(r[wi]), 5)
            except ValueError:
                continue
            if si is not None and len(r) > si and r[si] and r[si] not in ("-", "Unassigned"):
                sec[_norm(r[ti])] = r[si]
        if len(w) < 300:
            raise ValueError(f"종목이 {len(w)}개뿐")
        out = {"at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "w": w, "sector": sec, "error": None}
        P._set_setting("spy_weights", out)
        return out
    except Exception as e:   # noqa: BLE001 — 못 받으면 먼저 것(없으면 빈 것)
        return {**old, "w": old.get("w") or {}, "sector": old.get("sector") or {}, "error": f"SPY 비중: {type(e).__name__} {e}"[:160]}


def _us_open(now: datetime) -> bool:
    """미국 정규장이 지금 열려 있나 (공휴일은 모름 — 그날은 finviz 값이 어차피 지난 종가)."""
    from app.modules.finance import perf
    for back in (0, 1):
        d = (now - timedelta(days=back)).date()
        if d.weekday() < 5:
            close = perf.close_kst(d)
            if close - timedelta(hours=6, minutes=30) <= now < close:
                return True
    return False


# v53.2 (병철 2026-11-17 '머크 0.41% 상승, 마이크로소프트 -0.53% 하락이라 나오는데 어제 실제로 그러지 않았다'):
# finviz 지도는 미국 동부 04:00(한국 18:00, 서머타임 17:00)부터 '프리마켓 등락률'로 바뀐다. 아침 신문이 늦게(18:13) 만들어진 날
# 그 값이 '11-16 종가'로 실렸다. → finviz 값을 orchestra 일봉(fin_ohlc, 끝난 정규장)의 등락률과 대조해, 어긋나면 일봉으로 다시 계산한다.
CHECK_MIN_ANCHORS = 30      # 대조에 쓸 수 있는 종목이 이만큼은 있어야 판단
CHECK_MAX_MEDIAN = 0.15     # finviz − 일봉 등락률 차이의 중앙값이 이보다 크면(%p) finviz 값이 그날 종가가 아닌 것으로 봄
OWN_MIN_SHARE = 0.8         # 일봉으로 다시 계산하려면 지도 종목의 이만큼은 그날 일봉이 있어야 함


def own_moves(tickers, ref: Optional[str]) -> dict[str, float]:
    """ref(끝난 정규장 날) 종가 ÷ 그 전 거래일 종가 − 1 (%) — orchestra 일봉에 그날 값이 있는 종목만."""
    if not ref:
        return {}
    c = get_conn()
    try:
        prev = c.execute("SELECT MAX(date) FROM fin_ohlc WHERE symbol = 'SPY' AND date < ?", (ref,)).fetchone()[0]
        if not prev:
            return {}
        rows = c.execute("SELECT symbol, date, close FROM fin_ohlc WHERE date IN (?, ?)", (prev, ref)).fetchall()
    finally:
        c.close()
    by: dict[str, dict] = {}
    for r in rows:
        by.setdefault(_norm(r["symbol"]), {})[r["date"]] = r["close"]
    out = {}
    for t in tickers:
        d = by.get(t) or by.get(t.replace("-", "."))
        if d and d.get(ref) and d.get(prev):
            out[t] = round((d[ref] / d[prev] - 1) * 100, 2)
    return out


def check_perf(perf: dict[str, float], ref: Optional[str], live: bool) -> tuple[dict[str, float], Optional[str]]:
    """finviz 값이 ref 종가 등락률과 맞는지 보고, 아니면 일봉으로 바꾼다 → (쓸 값, 알림). 바꿀 수도 없으면 FinanceError."""
    if live or not ref:
        return perf, None
    own = own_moves(perf.keys(), ref)
    anchors = [t for t in perf if t in own]
    if len(anchors) < CHECK_MIN_ANCHORS:
        return perf, None
    diffs = sorted(abs(perf[t] - own[t]) for t in anchors)
    med = diffs[len(diffs) // 2]
    if med <= CHECK_MAX_MEDIAN:
        return perf, None
    if len(anchors) >= OWN_MIN_SHARE * len(perf):
        return ({t: own[t] for t in anchors},
                f"finviz 값이 {ref} 종가 등락률과 달라(프리마켓·장외 값으로 보임, 차이 중앙값 {med:.2f}%p) orchestra 일봉 종가로 다시 계산 — {len(anchors)}/{len(perf)}종목")
    raise collect.FinanceError(f"finviz 값이 {ref} 종가가 아니고(차이 중앙값 {med:.2f}%p — 프리마켓 값으로 보임) 일봉도 {len(anchors)}/{len(perf)}종목뿐이라 시장 지도를 싣지 않음")


def build(now: Optional[datetime] = None) -> dict:
    """→ {source, url, as_of, live, total, breadth, sectors[{name, en, perf, weight, n, up, down, top[], bottom[], tiles[{t, n, p, w}]}], errors[]}"""
    now = now or news._kst()
    perf = fetch_perf()
    live = _us_open(now)
    as_of = None
    try:
        from app.modules.finance import closes
        as_of = closes.refs(now)["us"]
    except Exception:   # noqa: BLE001
        pass
    perf, checked = check_perf(perf, as_of, live)
    ws = weights()
    w, wsec = ws.get("w") or {}, ws.get("sector") or {}
    c = get_conn()
    try:
        uni = {_norm(r["ticker"]): dict(r) for r in c.execute("SELECT ticker, name, sector FROM fin_universe").fetchall()}
    finally:
        c.close()
    has_w = sum(1 for t in perf if w.get(t)) >= len(perf) * 0.8
    groups: dict[str, list] = {}
    for t, p in perf.items():
        a = SAME_CO.get(t)   # 같은 회사의 다른 주식 종류(GOOG ↔ GOOGL)는 그 섹터를 따름
        sec = wsec.get(t) or (uni.get(t) or {}).get("sector") or (a and (wsec.get(a) or (uni.get(a) or {}).get("sector"))) or "기타"
        groups.setdefault(sec, []).append({"t": t, "n": (uni.get(t) or {}).get("name") or t, "p": round(p, 2), "w": round(w.get(t, 0.0), 4) if has_w else 1.0})
    sectors = []
    tot_w = sum(x["w"] for g in groups.values() for x in g) or 1.0
    for sec, tiles in groups.items():
        sw = sum(x["w"] for x in tiles) or 1.0
        tiles.sort(key=lambda x: -x["w"])
        by_p = sorted(tiles, key=lambda x: x["p"])
        big = [x for x in tiles if x["w"] >= sw * 0.01] or tiles      # 끌어 올린·내린 종목은 섹터 안 비중 1% 이상에서 (아주 작은 종목의 튀는 값 빼기)
        lead = sorted(big, key=lambda x: x["p"] * x["w"])
        sectors.append({"en": sec, "name": SECTOR_KO.get(sec, sec), "perf": round(sum(x["p"] * x["w"] for x in tiles) / sw, 2), "weight": round(sw / tot_w * 100, 1),
                        "n": len(tiles), "up": sum(x["p"] > 0 for x in tiles), "down": sum(x["p"] < 0 for x in tiles),
                        "top": [{"t": x["t"], "n": x["n"], "p": x["p"]} for x in by_p[::-1][:3]], "bottom": [{"t": x["t"], "n": x["n"], "p": x["p"]} for x in by_p[:3]],
                        "pull_up": [{"t": x["t"], "n": x["n"], "p": x["p"]} for x in lead[::-1][:3] if x["p"] > 0],
                        "pull_down": [{"t": x["t"], "n": x["n"], "p": x["p"]} for x in lead[:3] if x["p"] < 0], "tiles": tiles})
    sectors.sort(key=lambda s: -s["weight"])
    allp = [x for s in sectors for x in s["tiles"]]
    src = ("orchestra 일봉 종가 등락률 (finviz 가 프리마켓 값이라 대신)" if checked else "finviz S&P 500 지도 (등락률)") \
        + (" · SPY 보유 비중 (칸 크기)" if has_w else " — 비중을 못 받아 칸 크기는 같게")
    return {"source": src, "checked": checked,
            "url": MAP_URL, "as_of": as_of, "live": live, "made_at": now.strftime("%Y-%m-%d %H:%M"), "total": len(allp), "sized": has_w,
            "avg": round(sum(x["p"] * x["w"] for x in allp) / (sum(x["w"] for x in allp) or 1), 2),
            "breadth": {"up": sum(x["p"] > 0 for x in allp), "down": sum(x["p"] < 0 for x in allp), "flat": sum(x["p"] == 0 for x in allp)},
            "sectors": sectors, "errors": [ws["error"]] if ws.get("error") else []}
