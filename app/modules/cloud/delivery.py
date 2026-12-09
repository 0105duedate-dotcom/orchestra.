"""아침 신문 배달 (v66) — 그날 호를 장표가 든 HTML 한 장으로 만들어 저장소(GCS)에 두고 텔레그램으로 보낸다.

무엇을:
  render_html(day) — fin_paper 한 호 → 파일 하나로 열리는 HTML (인터넷 없이 열림). 직접 그린 장표(내 종목 등락 · 지수 60일 · 섹터 ETF)와
                     시장 지도 섹터 막대는 SVG 로, 검사를 통과한 유튜브·공식 기관 장표 그림은 파일을 base64 로 박아 넣는다.
  deliver(day)     — ① 저장소 papers/<day>.html · papers/latest.html (CLOUD_BUCKET 이 있을 때) ② 텔레그램: 요약 글 + HTML 파일 + 장표 그림 몇 장.
                     같은 날은 한 번만 (fin_settings 'paper_delivered' — DB 스냅숏에 같이 실려서 노트북·워커·Job 이 두 번 보내지 않음).
  due()            — finance scheduler 가 30분(아침엔 5분)마다 묻는다: 오늘 호가 다 써졌거나(또는 더 기다려도 안 될 때) 아직 안 보냈으면 True.
누가 보내나: 환경변수 PAPER_TELEGRAM (기본: 클라우드(worker·job)는 1, 노트북(local·bridge)은 0 — 예전 그대로).
돈: 텔레그램·GCS 쓰기만 (LLM 호출 없음). 비밀값: TELEGRAM_BOT_TOKEN 은 오류 글에서 *** 로 지운다.
규칙: 사라·팔라 없음(신문 그대로) · 계좌 금액은 신문 재료에도 없다(등락률·비중 순서만).
"""
from __future__ import annotations

import base64
import html
import json
import os
from datetime import datetime
from typing import Optional

import httpx

from app.core import cloud_gate

KEY = "paper_delivered"
FAIL_KEY = "paper_delivery_fail"
MAX_FAILS = 3
KEEP = 40                  # 배달 기록을 남기는 날 수
LATE_HOUR = 11             # (옛 값 — v68 부터는 late_hour(): 신문 시각 + LATE_AFTER_H)
LATE_AFTER_H = 2           # v68: 신문 시각(MORNING_PAPER_TIME, 기본 11:00)에서 이만큼 지나면 못 쓴 면이 남아도 있는 그대로 보냄


def late_hour() -> int:
    from app.modules.finance import paper_desk
    return min(23, paper_desk.paper_time()[0] + LATE_AFTER_H)
TG_LIMIT = 3900
STATE = {"running": False, "last": None}

_http: Optional[httpx.Client] = None   # 테스트가 MockTransport 로 바꿔 끼움


def _client() -> httpx.Client:
    return _http or httpx.Client(timeout=httpx.Timeout(60, connect=15))


def _token() -> str:
    return (os.environ.get("TELEGRAM_BOT_TOKEN") or "").strip()


def _chat() -> str:
    return (os.environ.get("PAPER_TELEGRAM_CHAT_ID") or os.environ.get("TELEGRAM_CHAT_ID") or "").strip()


def enabled() -> bool:
    v = (os.environ.get("PAPER_TELEGRAM") or "").strip().lower()
    if v:
        return v not in ("0", "off", "false", "no")
    return cloud_gate.role() in ("worker", "job")


def _log(level: str, reason: str) -> None:
    try:
        from app.modules.evidence import store as ev
        ev.log_health("cloud.deliver", level, reason=reason[:300])
    except Exception:   # noqa: BLE001
        pass


def _hide(s: str) -> str:
    t = _token()
    return s.replace(t, "***") if t else s


def _row(day: Optional[str] = None) -> Optional[dict]:
    from app.modules.finance import paper
    r = paper._q("SELECT * FROM fin_paper WHERE day = ?", (day,)) if day else paper._q("SELECT * FROM fin_paper ORDER BY day DESC LIMIT 1")
    if not r:
        return None
    r = dict(r[0])
    r["data"] = paper._j(r["data"], {}) or {}
    r["story"] = paper._j(r["story"], None)
    r["edition"] = paper._q("SELECT COUNT(*) n FROM fin_paper WHERE day <= ?", (r["day"],))[0]["n"]
    return r


def _store():
    from app.modules.finance import store
    return store


def delivered(day: str) -> Optional[dict]:
    return (_store().get_setting(KEY) or {}).get(day)


# ---------------------------------------------------------------- HTML
_e = lambda s: html.escape(str(s if s is not None else ""))   # noqa: E731


def _paras(text) -> str:
    return "".join(f"<p>{_e(p)}</p>" for p in str(text or "").split("\n") if p.strip())


def _pc(v) -> str:
    try:
        return f"{float(v):+.2f}%"
    except (TypeError, ValueError):
        return "–"


def svg_bars(series: list[dict], unit: str = "%", w: int = 560) -> str:
    """가로 막대 (0 기준 좌우). series = [{label, value, ref?}]"""
    rows = [s for s in series if isinstance(s.get("value"), (int, float))][:24]
    if not rows:
        return ""
    m = max(abs(s["value"]) for s in rows) or 1.0
    h, mid, half = 22 * len(rows) + 8, w * 0.62, w * 0.3
    out = [f'<svg viewBox="0 0 {w} {h}" width="100%" role="img" xmlns="http://www.w3.org/2000/svg" font-size="12">',
           f'<line x1="{mid}" y1="0" x2="{mid}" y2="{h}" stroke="#999"/>']
    for i, s in enumerate(rows):
        y, v = 4 + i * 22, s["value"]
        bw = abs(v) / m * half
        x = mid if v >= 0 else mid - bw
        color = "#888" if s.get("ref") else ("#d9534f" if v >= 0 else "#2b6cb0")   # 한국식: 오름 빨강 · 내림 파랑
        out.append(f'<text x="4" y="{y + 14}">{_e(str(s.get("label"))[:22])}</text>'
                   f'<rect x="{x:.1f}" y="{y + 3}" width="{max(bw, 1):.1f}" height="14" fill="{color}"/>'
                   f'<text x="{w - 4}" y="{y + 14}" text-anchor="end">{v:+.2f}{_e(unit)}</text>')
    out.append("</svg>")
    return "".join(out)


def svg_lines(series: list[dict], w: int = 560, h: int = 200) -> str:
    """선 그래프. series = [{label, values[]}]"""
    ss = [s for s in series if len([v for v in s.get("values") or [] if isinstance(v, (int, float))]) >= 2][:4]
    if not ss:
        return ""
    allv = [v for s in ss for v in s["values"] if isinstance(v, (int, float))]
    lo, hi = min(allv), max(allv)
    span = (hi - lo) or 1.0
    colors = ("#d9534f", "#2b6cb0", "#2f855a", "#805ad5")
    out = [f'<svg viewBox="0 0 {w} {h + 24}" width="100%" role="img" xmlns="http://www.w3.org/2000/svg" font-size="12">']
    for k, s in enumerate(ss):
        vals = [v for v in s["values"] if isinstance(v, (int, float))]
        n = len(vals) - 1
        pts = " ".join(f"{i / n * (w - 10) + 5:.1f},{h - (v - lo) / span * (h - 10) - 5:.1f}" for i, v in enumerate(vals))
        out.append(f'<polyline fill="none" stroke="{colors[k]}" stroke-width="2" points="{pts}"/>'
                   f'<text x="{5 + k * 150}" y="{h + 18}" fill="{colors[k]}">{_e(s.get("label"))} {vals[-1]:.1f}</text>')
    out.append("</svg>")
    return "".join(out)


def _img_b64(fig: dict) -> Optional[str]:
    """검사를 통과한 장표 그림 파일 → data: 주소. 파일이 없으면(클라우드에서 그림을 못 받음) None."""
    try:
        kind, ref = fig["id"].split(":", 1)
        if kind == "yt":
            from app.modules.youtube import charts as YC
            p = YC.image_path(int(ref))
        elif kind == "macro":
            from app.modules.finance import macro_brief
            p = macro_brief.image_path(int(ref))
        else:
            return None
        raw = p.read_bytes()
        if len(raw) > 2_500_000:
            return None
        mime = "image/png" if raw[:4] == b"\x89PNG" else "image/jpeg"
        return f"data:{mime};base64," + base64.b64encode(raw).decode("ascii")
    except Exception:   # noqa: BLE001
        return None


def _note(n: Optional[dict]) -> str:
    """v70 장표 해설 블록 — 모든 본문 장표 바로 아래."""
    if not n or not n.get("note"):
        return ""
    return f"<div class='cnote'><b>장표 해설</b> {_e(n['note'])} <small>— {_e(n.get('by') or '')}</small></div>"


def _figure(fig: dict, caption: str = "", note: Optional[dict] = None) -> str:
    if fig.get("kind") == "own":
        pic = svg_lines(fig.get("series") or []) if fig.get("type") == "lines" else svg_bars(fig.get("series") or [], fig.get("unit") or "")
    else:
        src = _img_b64(fig)
        pic = f'<img src="{src}" alt="{_e(fig.get("title"))}">' if src else ""
    if not pic:
        return ""
    cap = caption or fig.get("reading") or fig.get("what") or ""
    return (f'<figure><figcaption><b>{_e(fig.get("title"))}</b></figcaption>{pic}'
            f'<figcaption>{_e(cap)}<br><small>출처: {_e(fig.get("source"))}' + (f' · <a href="{_e(fig.get("url"))}">원본</a>' if fig.get("url") else "")
            + "</small></figcaption>" + _note(note) + "</figure>")


def _inline_img(spec: dict) -> Optional[str]:
    """본문 장표 그림 → data: 주소 (inbox 그림 ev:n · 유튜브 장표 yt:n). 못 읽으면 None."""
    ref = str(spec.get("img_ref") or "")
    try:
        if ref.startswith("ev:"):
            from app.modules.finance import paper_charts
            p = paper_charts.card_file_path(int(ref[3:]))
            if not p:
                return None
            raw = p.read_bytes()
            if len(raw) > 2_500_000:
                return None
            mime = "image/png" if raw[:4] == b"\x89PNG" else "image/jpeg"
            return f"data:{mime};base64," + base64.b64encode(raw).decode("ascii")
        if ref.startswith("yt:"):
            return _img_b64({"id": ref})
    except Exception:   # noqa: BLE001
        return None
    return None


def inline_chart(spec: dict) -> str:
    """v70 기사 본문 속 장표 한 장 (story.inline) — 그림 · 표(+막대) · 주장 한 줄, 그리고 장표 해설."""
    body = ""
    if spec.get("type") == "img":
        src = _inline_img(spec)
        body = f'<img src="{src}" alt="{_e(spec.get("title"))}">' if src else f"<blockquote>{_e(spec.get('claim'))}</blockquote>"
    elif spec.get("type") == "table":
        head = "".join(f"<th>{_e(c)}</th>" for c in spec.get("columns") or [])
        rows = "".join("<tr>" + "".join(f"<td>{_e(c)}</td>" for c in r) + "</tr>" for r in spec.get("rows") or [])
        body = f"<table><tr>{head}</tr>{rows}</table>" + (svg_bars(spec["series"], spec.get("unit") or "") if spec.get("series") else "")
    else:
        body = f"<blockquote>{_e(spec.get('claim'))}</blockquote>"
    src = f"<small>자료: {_e(spec.get('source'))}" + (f" · {_e(spec['kind_ko'])}" if spec.get("kind_ko") else "") + (f" · {_e(spec['as_of'])} 기준" if spec.get("as_of") else "") \
        + (f' · <a href="{_e(spec["url"])}">원문</a>' if spec.get("url") else "") + "</small>"
    return (f"<figure><figcaption><b>{_e(spec.get('title') or '장표')}</b></figcaption>{body}<figcaption>{src}</figcaption>"
            + _note({"note": spec.get("note"), "by": spec.get("note_by")}) + "</figure>")


def ib_bar(data: dict, st: dict) -> str:
    """v70 'IB 반영: Goldman Sachs(2) · …' 한 줄 — 최근 창 신규 유입 0 이면 경고."""
    b = st.get("ib_bar") if isinstance(st.get("ib_bar"), dict) else None
    if not b:
        return ""
    items = " · ".join(f"{_e(x['name'])}({int(x.get('used') or 0)})" for x in b.get("items") or [])
    warn = " <span class='warn'>⚠ 신규 유입 0건</span>" if b.get("warn") else ""
    return f"<p class='ibbar'><b>IB 반영:</b> {items} <small>· 최근 {_e(b.get('hours') or 24)}시간 새 IB 자료 {int(b.get('intake_total') or 0)}건</small>{warn}</p>"


def _heatmap(hm: Optional[dict]) -> str:
    if not hm or not hm.get("sectors"):
        return ""
    b = hm.get("breadth") or {}
    pic = svg_bars([{"label": s["name"], "value": s["perf"]} for s in hm["sectors"]])
    lines = "".join(f"<li>{_e(s['name'])} {_pc(s['perf'])} — 끌어올림 {_e(', '.join(x['t'] for x in s.get('pull_up') or []) or '–')}"
                    f" · 끌어내림 {_e(', '.join(x['t'] for x in s.get('pull_down') or []) or '–')}</li>" for s in hm["sectors"][:11])
    return (f'<section><h2>시장 지도 (S&amp;P 500 섹터, {_e(hm.get("as_of") or "")})</h2>'
            f'<p>오른 종목 {b.get("up", 0)} · 내린 종목 {b.get("down", 0)} · 가중 평균 {_pc(hm.get("avg"))}</p>{pic}<ul>{lines}</ul>'
            f'<small>출처: {_e(hm.get("source"))}</small></section>')


def _board(data: dict) -> str:
    cells = []
    for c in (data.get("indices") or []) + (data.get("markets") or []):
        val = c.get("close")
        if val is None:
            continue
        chg = _pc(c.get("change_pct")) if c.get("change_pct") is not None else (f"{c['change']:+.2f}" if c.get("change") is not None else "")
        cells.append(f"<tr><td>{_e(c.get('name'))}</td><td>{val:,.2f}</td><td>{_e(chg)}</td><td>{_e(c.get('date') or '')}</td></tr>")
    return ("<section><h2>시세판 (지난 거래일 종가)</h2><table><tr><th>이름</th><th>종가</th><th>등락</th><th>날짜</th></tr>"
            + "".join(cells) + "</table></section>") if cells else ""


CSS = ("body{font-family:'Noto Serif KR','Apple SD Gothic Neo',serif;max-width:760px;margin:auto;padding:16px;line-height:1.7;color:#222;background:#fbfaf6}"
       "h1{font-size:28px;border-bottom:3px double #222;margin:4px 0}h2{font-size:19px;border-bottom:1px solid #aaa;margin-top:28px}"
       "h3{font-size:16px;margin-bottom:2px}figure{margin:14px 0;padding:8px;border:1px solid #ddd;background:#fff}figure img{max-width:100%}"
       "table{border-collapse:collapse;width:100%;font-size:14px}td,th{border-bottom:1px solid #e3e3e3;padding:3px 6px;text-align:left}"
       ".mast{display:flex;justify-content:space-between;font-size:13px;color:#555}.one{font-size:17px;font-weight:bold;background:#f1efe6;padding:8px}"
       "small{color:#666}.evbox{border:1px solid #b9b2a0;background:#f6f3ea;padding:6px 10px;margin:10px 0;font-size:14px}"
       ".evbox b.h{display:block;font-size:13px;letter-spacing:.05em}.L{color:#b4402a}.S{color:#2a4fb4}.N{color:#666}"
       ".cnote{background:#f6f1e1;border-left:4px solid #b08a2e;padding:6px 10px;margin-top:6px;font-size:14px}"
       ".ibbar{border-top:1px solid #aaa;border-bottom:1px solid #aaa;padding:4px 0;font-size:14px}.warn{background:#b3261e;color:#fff;padding:0 6px;border-radius:3px}")


def evidence_box(data: dict, ids: list) -> str:
    """v68 [장표 근거 박스] — 기사 옆에 붙는 장표·차트 수치 (출처 포함)."""
    cc = {x["id"]: x for x in data.get("chart_cards") or []}
    rows = [cc[i] for i in ids or [] if i in cc]
    if not rows:
        return ""
    li = "".join(f"<li><b>{_e(x.get('source'))}</b> <small>{_e(x.get('kind_ko'))}{(' · 기준 ' + _e(x['as_of'])) if x.get('as_of') else ''}</small><br>"
                 f"{_e(x.get('title') + ' — ' if x.get('title') else '')}{_e(x.get('claim'))}"
                 + (f"<br><small>수치: {_e(' · '.join(x.get('numbers') or []))}</small>" if x.get("numbers") else "")
                 + (f" <a href=\"{_e(x['url'])}\">원문</a>" if x.get("url") else "") + "</li>" for x in rows)
    return f"<div class='evbox'><b class='h'>[장표 근거 박스]</b><ul>{li}</ul></div>"


def analysts_table(data: dict, st: dict) -> str:
    """v68 '밤 사이 애널리스트 & 금융전문가 의견' — [전문가/기관 | 대상 자산·종목 | 핵심 의견 | 근거 수치]."""
    a = data.get("analysts") or {}
    rows = a.get("rows") or []
    art = st.get("analysts") if isinstance(st.get("analysts"), dict) else None
    if not rows and not art:
        return ""
    cls = {"Long": "L", "Short": "S"}
    tr = "".join(f"<tr><td><b>{_e(r.get('who'))}</b>{('<br><small>' + _e(r['org']) + '</small>') if r.get('org') else ''}</td><td>{_e(r.get('target'))}</td>"
                 f"<td class='{cls.get(r.get('view'), 'N')}'><b>{_e(r.get('view'))}</b>{(' · ' + _e(r['action'])) if r.get('action') else ''}<br><small>{_e(r.get('logic'))}</small></td>"
                 f"<td>{_e(r.get('numbers'))}</td></tr>" for r in rows)
    return (f"<section><h2>밤 사이 애널리스트 &amp; 금융전문가 의견" + (f" — {_e(art.get('title'))}" if art and art.get("title") else "") + "</h2>"
            + (_paras(art["body"]) if art and art.get("body") else "")
            + (f"<table><tr><th>전문가/기관</th><th>대상 자산·종목</th><th>핵심 의견</th><th>근거 수치</th></tr>{tr}</table>" if tr else "")
            + f"<small>최근 {a.get('hours', 24)}시간 IB 리서치 노트·투자 대가 코멘트만 — 모두 '주장'이며 사거나 팔라는 뜻이 아닙니다.</small></section>")


def chart_brief(data: dict, st: dict) -> str:
    """v68 장표 브리핑 — 장표 근거 전체 + 모델이 쓴 브리핑 글."""
    cc = data.get("chart_cards") or []
    art = st.get("chart_brief") if isinstance(st.get("chart_brief"), dict) else None
    if not cc and not art:
        return ""
    if isinstance(st.get("inline"), dict):   # v70: 어느 기사에도 안 실린 장표만 — 실제 장표 + 해설
        xs = st["inline"].get("chart_brief") or []
        if not xs and not art:
            return ""
        return (f"<section><h2>장표 브리핑" + (f" — {_e(art.get('title'))}" if art and art.get("title") else "") + "</h2>"
                + (_paras(art["body"]) if art and art.get("body") else "") + "".join(inline_chart(x) for x in xs) + "</section>")
    return (f"<section><h2>장표 브리핑" + (f" — {_e(art.get('title'))}" if art and art.get("title") else "") + "</h2>"
            + (_paras(art["body"]) if art and art.get("body") else "") + evidence_box(data, [x["id"] for x in cc]) + "</section>")


def render_html(day: Optional[str] = None, row: Optional[dict] = None) -> Optional[str]:
    r = row or _row(day)
    if not r:
        return None
    from app.modules.finance import paper
    data, st = r["data"], r["story"] or {}
    figs = {f["id"]: f for f in data.get("figures") or []}
    placed = {}
    for f in st.get("figures") or []:
        if isinstance(f, dict) and f.get("id") in figs and f.get("place"):
            placed.setdefault(f["place"], (figs[f["id"]], f.get("caption") or ""))

    fig_notes = st.get("fig_notes") if isinstance(st.get("fig_notes"), dict) else {}

    def pics(place: str) -> str:
        x = placed.get(place)
        return _figure(x[0], x[1], fig_notes.get(x[0]["id"])) if x else ""

    out = [f"<!doctype html><html lang='ko'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'>"
           f"<title>orchestra 아침 신문 {_e(r['day'])}</title><style>{CSS}</style></head><body>",
           f"<div class='mast'><span>제 {r['edition']}호 · {_e(r['day'])}</span><span>마감 {_e(str(r['cutoff'])[11:16])} (한국 시각)"
           + (f" · {_e(r.get('model'))}" if r.get("model") else "") + "</span></div>",
           f"<h1>{_e(st.get('headline') or 'orchestra 아침 신문')}</h1>"]
    out.append(ib_bar(data, st))   # v70 IB 반영 바 (머리 아래 한 줄)
    if st.get("one_line"):
        out.append(f"<p class='one'>{_e(st['one_line'])}</p>")
    boxes = st.get("boxes") or {}
    inline = st.get("inline") if isinstance(st.get("inline"), dict) else None

    def box(place: str) -> str:
        if inline is not None:   # v70: 기사 본문 속 실제 장표 + 장표 해설
            return "".join(inline_chart(x) for x in inline.get(place) or [])
        return evidence_box(data, boxes.get(place) or [])

    if st.get("lead"):
        out.append(f"<section>{_paras(st['lead'])}{pics('lead')}{box('lead')}</section>")
    elif not st:
        out.append("<p><b>오늘은 기사를 쓰지 못해 재료만 싣습니다.</b></p>")
    out.append(_board(data))
    for key, title in (("wallstreet", "월가"), ("market_map", "시장 지도 읽기"), ("macro", "경제"), ("broadcast", "아침 방송가")):
        a = st.get(key)
        if isinstance(a, dict) and a.get("body"):
            out.append(f"<section><h2>{title} — {_e(a.get('title'))}</h2>{_paras(a['body'])}{pics(key)}{box(key)}"
                       + (_heatmap(data.get("heatmap")) if key == "market_map" else "") + "</section>")
    if not (isinstance(st.get("market_map"), dict) and st["market_map"].get("body")):
        out.append(_heatmap(data.get("heatmap")))
    out.append(chart_brief(data, st))       # v68 장표 브리핑
    # v70 (병철 2026-12-10): '밤 사이 애널리스트 & 금융전문가 의견' 표는 신문에서 뺌 — 발언은 기사 본문에 녹임 (analysts_table 은 부르지 않음)
    comps = [c for c in st.get("companies") or [] if isinstance(c, dict)]
    if comps:
        out.append("<section><h2>내 종목</h2>" + "".join(
            f"<h3>{_e(c.get('symbol'))} — {_e(c.get('title'))}</h3>{_paras(c.get('body'))}{pics('company:' + str(c.get('symbol')))}{box('company:' + str(c.get('symbol')))}" for c in comps) + "</section>")
    secs = [s for s in st.get("sectors") or [] if isinstance(s, dict)]
    if secs:
        out.append("<section><h2>산업</h2>" + "".join(
            f"<h3>{_e(s.get('etf'))} — {_e(s.get('title'))}</h3>{_paras(s.get('body'))}{pics('sector:' + str(s.get('etf')))}{box('sector:' + str(s.get('etf')))}" for s in secs) + "</section>")
    shown = {f[0]["id"] for f in placed.values()}
    shown |= {x.get("img_ref") for xs in (inline or {}).values() if isinstance(xs, list) for x in xs if x.get("img_ref")}
    rest = "".join(_figure(f, "", fig_notes.get(f["id"])) for f in data.get("figures") or [] if f["id"] not in shown)
    if rest:
        out.append(f"<section><h2>장표</h2>{rest}</section>")
    if st.get("watch"):
        out.append("<section><h2>오늘 볼 것</h2><ul>" + "".join(f"<li>{_e(w)}</li>" for w in st["watch"]) + "</ul></section>")
    cal = data.get("calendar") or []
    if cal:
        out.append("<section><h2>일정</h2><ul>" + "".join(f"<li>{_e(c.get('date'))} {_e(c.get('what'))}</li>" for c in cal[:12]) + "</ul></section>")
    out.append(f"<hr><small>{_e(paper.NOT_ADVICE)}</small></body></html>")
    return "".join(x for x in out if x)


# ---------------------------------------------------------------- 텔레그램
def summary_text(r: dict) -> str:
    st = r["story"] or {}
    lines = [f"📰 orchestra 아침 신문 {r['day']} (제 {r['edition']}호)", ""]
    lines.append(st.get("headline") or "오늘은 기사를 쓰지 못해 재료만 — 첨부 HTML 을 여세요")
    if st.get("one_line"):
        lines += ["", "▶ " + st["one_line"]]
    if st.get("lead"):
        lines += ["", st["lead"][:1500]]
    comps = [c for c in st.get("companies") or [] if isinstance(c, dict) and c.get("title")]
    if comps:
        lines += ["", "내 종목"] + [f"· {c.get('symbol')} — {c['title']}" for c in comps[:12]]
    if st.get("watch"):
        lines += ["", "오늘 볼 것"] + [f"· {w}" for w in st["watch"][:5]]
    try:   # v71: 상관관계 전제 이탈 경고가 있으면 함께 (없으면 아무것도 안 붙음)
        from app.modules.finance import portfolio_optimizer
        warn = portfolio_optimizer.alert_lines(5)
        if warn:
            lines += [""] + warn
    except Exception:   # noqa: BLE001 — 경고를 못 읽어도 신문은 그대로
        pass
    lines += ["", "사거나 팔라는 뜻이 아닙니다 · 전문은 첨부 HTML (장표 포함)"]
    return "\n".join(lines)[:TG_LIMIT]


def _tg(method: str, data: dict, files: Optional[dict] = None) -> dict:
    url = f"https://api.telegram.org/bot{_token()}/{method}"
    c = _client()
    try:
        r = c.post(url, data=data, files=files) if files else c.post(url, json=data)
        try:
            j = r.json()
        except Exception:   # noqa: BLE001
            j = {"ok": False, "description": f"HTTP {r.status_code}"}
        if not j.get("ok"):
            raise RuntimeError(f"텔레그램 {method} 실패: {j.get('error_code') or r.status_code} {str(j.get('description') or '')[:120]}")
        return j.get("result") or {}
    except httpx.HTTPError as e:
        raise RuntimeError(_hide(f"텔레그램 {method} 연결 실패: {type(e).__name__}: {e}")) from None
    finally:
        if c is not _http:
            c.close()


def _photos(r: dict, n: int) -> list[tuple[bytes, str]]:
    out = []
    for f in r["data"].get("figures") or []:
        if len(out) >= n or f.get("kind") == "own":
            continue
        src = _img_b64(f)
        if src:
            out.append((base64.b64decode(src.split(",", 1)[1]), f"{f.get('title') or ''} — {f.get('source') or ''}"[:900]))
    return out


def send_telegram(r: dict, page: str) -> list[str]:
    if not _token() or not _chat():
        raise RuntimeError("TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID 가 없음")
    sent = []
    _tg("sendMessage", {"chat_id": _chat(), "text": summary_text(r), "disable_web_page_preview": True})
    sent.append("summary")
    _tg("sendDocument", {"chat_id": _chat(), "caption": f"아침 신문 {r['day']} 전문 (장표 포함, 브라우저로 열기)"},
        files={"document": (f"orchestra_paper_{r['day']}.html", page.encode("utf-8"), "text/html")})
    sent.append("html")
    try:
        n = int(os.environ.get("PAPER_TG_PHOTOS") or 3)
    except ValueError:
        n = 3
    for raw, cap in _photos(r, max(0, min(n, 10))):
        try:
            _tg("sendPhoto", {"chat_id": _chat(), "caption": cap}, files={"photo": ("chart.jpg", raw, "image/jpeg")})
            sent.append("photo")
        except Exception as e:   # noqa: BLE001 — 그림 한 장이 막혀도 신문은 이미 갔음
            _log("warn", _hide(f"장표 그림 보내기 실패: {e}"))
    return sent


# ---------------------------------------------------------------- 배달
def publish(day: str, page: str, backend=None) -> Optional[str]:
    """저장소에 papers/<day>.html · papers/latest.html. 저장소가 없으면 None."""
    from app.modules.cloud import storage, sync
    backend = backend if backend is not None else storage.from_env()
    if backend is None:
        return None
    raw = page.encode("utf-8")
    backend.write(f"papers/{day}.html", raw)
    backend.write("papers/latest.html", raw)
    sync.count(ops_a=2, up=2 * len(raw))
    return f"{backend.describe()}/papers/{day}.html"


def _mark(key: str, day: str, value) -> None:
    s = _store()
    rec = s.get_setting(key) or {}
    rec[day] = value
    s.set_setting(key, {k: rec[k] for k in sorted(rec)[-KEEP:]})


def deliver(day: Optional[str] = None, force: bool = False, backend=None, telegram: bool = True) -> dict:
    """그날 호를 저장소에 두고 텔레그램으로 보낸다. 같은 날은 한 번 (force = 다시)."""
    r = _row(day)
    if not r:
        return {"ok": False, "why": "신문이 아직 없음"}
    day = r["day"]
    if not force and delivered(day):
        return {"ok": True, "day": day, "already": delivered(day)}
    STATE["running"] = True
    out = {"ok": False, "day": day}
    try:
        page = render_html(row=r)
        out["bytes"] = len(page.encode("utf-8"))
        try:
            out["stored"] = publish(day, page, backend)
        except Exception as e:   # noqa: BLE001 — 저장소가 막혀도 텔레그램은
            out["store_error"] = f"{type(e).__name__}: {str(e)[:120]}"
            _log("warn", f"신문 저장소에 올리기 실패: {out['store_error']}")
        if telegram:
            try:
                out["sent"] = send_telegram(r, page)
            except Exception as e:   # noqa: BLE001
                out["error"] = _hide(f"{type(e).__name__}: {str(e)[:200]}")
        ok = bool(out.get("sent")) or (not telegram and out.get("stored") is not None)
        out["ok"] = ok
        if ok:
            _mark(KEY, day, {"at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "by": cloud_gate.role(), "sent": out.get("sent"),
                             "stored": bool(out.get("stored")), "story": bool(r["story"])})
            _log("info", f"아침 신문 {day} 배달 ({', '.join(out.get('sent') or ['저장소만'])})")
        else:
            fails = (_store().get_setting(FAIL_KEY) or {}).get(day, 0) + 1
            _mark(FAIL_KEY, day, fails)
            _log("error", f"아침 신문 {day} 배달 실패 {fails}번째: {out.get('error') or out.get('store_error')}")
        return out
    finally:
        STATE.update(running=False, last=out)


def due(now: Optional[datetime] = None) -> bool:
    """오늘 호가 다 써졌거나(못 쓴 면 없음 · 쓰기 시도를 다 씀 · 신문 시각 + 2시간이 지남) 아직 안 보냈으면 True."""
    if STATE["running"] or not enabled() or not _token() or not _chat():
        return False
    from app.modules.finance import paper
    if paper.STATE.get("running"):
        return False
    now = now or paper._kst()
    day = now.strftime("%Y-%m-%d")
    r = paper._q("SELECT story, tries FROM fin_paper WHERE day = ?", (day,))
    if not r or delivered(day) or (_store().get_setting(FAIL_KEY) or {}).get(day, 0) >= MAX_FAILS:
        return False
    st = paper._j(r[0]["story"], None)
    whole = isinstance(st, dict) and not st.get("missing")
    return whole or r[0]["tries"] >= paper.STORY_TRIES or now.hour >= late_hour()


def maybe() -> Optional[dict]:
    """scheduler 가 부른다 (예외 없음)."""
    try:
        if not due():
            return None
        from app.modules.finance import paper
        return deliver(paper._kst().strftime("%Y-%m-%d"))
    except Exception as e:   # noqa: BLE001
        _log("error", _hide(f"배달 확인 실패: {type(e).__name__}: {str(e)[:150]}"))
        return None
