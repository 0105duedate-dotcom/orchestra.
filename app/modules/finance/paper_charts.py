"""아침 신문 — 기사 본문 속 장표 · 장표 해설 · IB 출처 배지·반영 바 (v70, 병철 텔레그램 요청 2026-12-10).

1) 장표를 본문에 바로 (누르지 않아도 펼쳐진 채로):
   기사마다 붙은 장표 근거(story.boxes — paper_desk.place_boxes 가 정한 자리)를 '실제 장표' 모양으로 바꿔 story.inline[자리] 에 둔다.
     - 그림이 있는 것 → type 'img'
         · inbox/ib_reports 의 PNG·JPG (근거 카드의 원본 파일, /api/evidence/cards/{id}/file)
         · 유튜브 우선 채널 장표 그림 (사람이 안 나온다고 검사를 통과한 것만 — fin_paper_pics)
     - 수치 자료 → type 'table' (진짜 <table>) + 막대 (series — 화면이 SVG 로 그림)
         · IB 인용 레이더(목표가·의견 변경)는 기사 자리마다 한 장의 '목표가·의견 비교' 표 + 목표가 변화율 막대
         · 그 밖의 근거 카드 수치(PDF 리포트 등) → [항목 | 값] 표
     - 그림·수치 모두 없으면 type 'fact' (주장 한 줄 + 출처)
   어느 기사에도 안 붙은 장표 근거는 '장표 브리핑' 면(자리 chart_brief)에 같은 모양으로.
2) 장표 해설 — 모든 본문 장표(위 inline + 신문 그림 figures) 바로 아래에 2~3문장 '이 장표가 보여 주는 핵심 변화와 투자 시사점'.
   한 번에 Vertex Gemini 4 Neon(→ 3.1 Pro) 에 맡김 (paper_desk.vertex_write — google_spend.allow/add 상한을 그대로 거침).
   Vertex 가 꺼졌거나 막히면 무료 통로(Jev 배차 finance.paper), 그것도 안 되면 규칙으로 만든 요약 — 해설 칸은 늘 있다.
   해설 문장도 재료 대조(fidelity) — 재료에 없는 숫자·이름이 든 문장은 뺀다. 사라·팔라 문장은 버린다.
3) IB 출처 — 기사 본문에서 IB 이름이 나온 문장 끝에 [GS] · [MS] 배지 (evidence.houses.badge_text),
   신문 머리 아래 'IB 반영: Goldman Sachs(2) · Morgan Stanley(1) …' 바 (story.ib_bar) — 최근 창(평일 24·월 72시간) 신규 유입이 0 이면 경고.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Optional

from app.modules.evidence import houses as H

MIME = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".pdf": "application/pdf", ".webp": "image/webp"}
IMG_EXT = (".png", ".jpg", ".jpeg", ".webp")
FILE_KINDS = ("ib_report", "chart", "telegram_channel",   # v75: 텔레그램 채널 장표 그림 (inbox/ib_reports/_telegram/…)
              "muse_link")                               # v78: 뮤즈 기사 장표 그림 (data/muse_charts/…)
BRIEF_PLACE = "chart_brief"
BRIEF_MAX = 10
NOTE_MAX = 40            # 해설을 한 번에 맡길 장표 수 상한
NOTE_CHARS = 420
TEXT_KEYS = ("lead", "companies", "sectors", "macro", "wallstreet", "broadcast", "market_map", "chart_brief")
ACT_KO = {"upgrade": "의견 상향", "downgrade": "의견 하향", "initiate": "분석 개시", "raise_target": "목표가 상향",
          "cut_target": "목표가 하향", "reiterate": "의견 유지"}
_ADVICE = re.compile(r"(매수|매도)\s*(추천|권유|하세요|하라)|사세요|파세요|비중을?\s*(늘리|줄이)(세요|라)")


# ---------------------------------------------------------------- 원본 파일 (inbox 그림·PDF)

def _q(sql: str, params=()) -> list[dict]:
    from app.core.db import get_conn
    c = get_conn()
    try:
        return [dict(r) for r in c.execute(sql, params).fetchall()]
    finally:
        c.close()


def _inbox_dir() -> Path:
    from app.modules.evidence import ib_collect
    return Path(ib_collect.INBOX_DIR)


def _resolve(rel: str) -> Optional[Path]:
    """카드에 적힌 'inbox/ib_reports/_done/파일' → 실제 파일 (inbox 밖이면 None). v78: 'data/muse_charts/파일' 은 그 폴더 안만."""
    rel = str(rel or "").replace("\\", "/")
    if not rel or rel.startswith("http"):
        return None
    if rel.startswith("data/muse_charts/"):
        from app.modules.muse import links as muse
        return muse.resolve(rel)
    base = _inbox_dir().resolve()
    name = rel.split("inbox/ib_reports/", 1)[-1]
    p = (base / name).resolve()
    try:
        p.relative_to(base)
    except ValueError:
        return None
    if p.is_file() and p.suffix.lower() in MIME:
        return p
    return None


def card_file_path(card_id: int) -> Optional[Path]:
    try:
        rows = _q("SELECT source_type, source_url_or_path FROM evidence_cards WHERE id = ?", (int(card_id),))
    except Exception:   # noqa: BLE001
        return None
    if not rows or rows[0]["source_type"] not in FILE_KINDS:
        return None
    return _resolve(rows[0]["source_url_or_path"])


def _yt_pic_ok(ref: int) -> bool:
    try:
        r = _q("SELECT ok FROM fin_paper_pics WHERE src = 'yt' AND ref = ?", (int(ref),))
        return bool(r and r[0]["ok"])
    except Exception:   # noqa: BLE001
        return False


# ---------------------------------------------------------------- 카드 → 장표 모양

def _metrics(x: dict) -> dict:
    """카드의 수치 — metrics(v70 부터 실림) 또는 옛 'numbers' 글('목표가: 600')에서."""
    m = x.get("metrics")
    if isinstance(m, dict) and m:
        return m
    back = {"목표가": "target", "종전 목표가": "target_from", "등급": "rating", "조치": "action"}
    out = {}
    for s in x.get("numbers") or []:
        k, _, v = str(s).partition(": ")
        if v:
            out[back.get(k, k)] = v
    return out


def _num(v) -> Optional[float]:
    try:
        return float(str(v).replace(",", "").replace("$", "").strip())
    except (TypeError, ValueError):
        return None


def _money(v) -> str:
    f = _num(v)
    return "–" if f is None else f"${f:,.2f}".rstrip("0").rstrip(".")


def _quote_row(x: dict) -> tuple[list[str], Optional[dict]]:
    m = _metrics(x)
    code = H.card_house(x) or ""
    who = ", ".join(x.get("tickers") or []) or str(m.get("company") or x.get("title") or "–")
    t, f = _num(m.get("target")), _num(m.get("target_from"))
    chg = f"{(t / f - 1) * 100:+.1f}%" if t and f else "–"
    row = [f"{H.NAME.get(code, x.get('source') or '')}" + (f" [{code}]" if code else ""), who, ACT_KO.get(str(m.get("action") or ""), str(m.get("action") or "–")),
           str(m.get("rating") or "–"), (f"{_money(f)} → {_money(t)}" if f else _money(t)) if t else "–", chg]
    bar = {"label": f"{code or (x.get('source') or '')[:6]} {who}"[:18], "value": round((t / f - 1) * 100, 2)} if t and f else None
    return row, bar


def quote_spec(cards: list[dict]) -> dict:
    rows, series = [], []
    for x in cards:
        r, b = _quote_row(x)
        rows.append(r)
        if b:
            series.append(b)
    hs = [h for h in dict.fromkeys(H.card_house(x) for x in cards) if h]
    return {"type": "table", "title": "IB 목표가 · 투자의견 변화", "columns": ["기관", "종목", "조치", "투자의견", "목표가 (종전 → 새)", "변화"],
            "rows": rows, "series": series, "unit": "%", "source": " · ".join(H.NAME.get(h, h) for h in hs) or "IB 인용 레이더",
            "kind_ko": "IB 인용 레이더 (구글 뉴스 속 증권사 의견)", "as_of": max((x.get("as_of") or "" for x in cards), default="") or None,
            "url": next((x.get("url") for x in cards if x.get("url")), None), "ids": [x["id"] for x in cards], "houses": hs,
            "claims": [x.get("claim") or "" for x in cards]}


def card_spec(x: dict) -> dict:
    base = {"title": x.get("title") or x.get("kind_ko") or "장표", "source": x.get("source") or "", "kind_ko": x.get("kind_ko") or "",
            "as_of": x.get("as_of"), "url": x.get("url"), "ids": [x["id"]], "houses": [h for h in [H.card_house(x)] if h],
            "claims": [x.get("claim") or ""], "claim": x.get("claim") or "", "tickers": x.get("tickers") or []}
    kind = x.get("kind")
    if kind == "yt_chart":
        try:
            ref = int(str(x["id"]).split(":", 1)[1])
        except (ValueError, IndexError):
            ref = 0
        if ref and _yt_pic_ok(ref):
            return {**base, "type": "img", "img": f"/api/youtube/charts/{ref}/image", "img_ref": f"yt:{ref}"}
    tg_table = x.get("chart_table") if kind in ("telegram_channel", "muse_link") and isinstance(x.get("chart_table"), dict) else {}
    if kind == "muse_link":   # v78: 뮤즈 장표 — [Muse] 배지 · 판독한 해설을 해설 재료로 · 표는 {headers, rows} 모양
        base["badge"] = "Muse"
        base["reading"] = x.get("reading") or ""
        if tg_table and tg_table.get("headers") and not tg_table.get("columns"):
            tg_table = {"columns": tg_table["headers"], "rows": tg_table.get("rows") or []}
    if tg_table and tg_table.get("columns") and tg_table.get("rows"):   # v75: 텔레그램 장표를 Gemini 가 읽은 표 — 그림 아래에도 함께
        base["table"] = {"columns": tg_table["columns"][:10], "rows": [r[:10] for r in tg_table["rows"][:12]]}
    if kind in FILE_KINDS and x.get("path"):
        p = _resolve(x["path"])
        try:
            n = int(str(x["id"]).split(":", 1)[1])
        except (ValueError, IndexError):
            n = 0
        if p and n and p.suffix.lower() in IMG_EXT:
            return {**base, "type": "img", "img": f"/api/evidence/cards/{n}/file", "img_ref": f"ev:{n}"}
        if p and n and p.suffix.lower() == ".pdf":
            base["file"] = f"/api/evidence/cards/{n}/file"
    if kind == "news_quote" and (_metrics(x).get("target") or _metrics(x).get("action")):
        return {**quote_spec([x]), "claim": x.get("claim") or ""}
    if base.get("table"):   # v75: 그림 파일이 없는 텔레그램 장표 — 판독한 표를 진짜 표로
        t = base.pop("table")
        return {**base, "type": "table", "columns": t["columns"], "rows": t["rows"], "series": [], "unit": ""}
    m = _metrics(x)
    rows = [[str(k), str(v if not isinstance(v, (dict, list)) else json.dumps(v, ensure_ascii=False))[:80]]
            for k, v in m.items() if k not in ("ib", "publisher", "company") and v not in (None, "", [], {})]
    if not rows:
        rows = [[s.partition(": ")[0], s.partition(": ")[2]] for s in x.get("numbers") or [] if ": " in s]
    if rows:
        series = [{"label": r[0][:14], "value": _num(re.sub(r"[%배]|bp", "", r[1]))} for r in rows]
        series = [s for s in series if s["value"] is not None]
        return {**base, "type": "table", "columns": ["항목", "값"], "rows": rows[:8],
                "series": series if 2 <= len(series) <= 8 and all("%" in r[1] for r in rows[:len(series)]) else [], "unit": "%"}
    return {**base, "type": "fact"}


def build_inline(story: dict, data: dict) -> dict:
    """story.boxes(자리 → 장표 근거 id) → {자리: [장표 모양 …]}. IB 인용 레이더는 자리마다 한 표로 묶는다. 남은 근거는 chart_brief 자리로."""
    cc = {x["id"]: x for x in data.get("chart_cards") or []}
    out: dict[str, list[dict]] = {}
    used: set[str] = set()
    for place, ids in (story.get("boxes") or {}).items():
        xs = [cc[i] for i in ids or [] if i in cc]
        quotes = [x for x in xs if x.get("kind") == "news_quote" and (_metrics(x).get("target") or _metrics(x).get("action"))]
        specs = [quote_spec(quotes)] if len(quotes) > 1 else []
        for x in xs:
            if len(quotes) > 1 and x in quotes:
                continue
            specs.append(card_spec(x))
        used |= {x["id"] for x in xs}
        if specs:
            out[place] = specs
    rest = [x for x in cc.values() if x["id"] not in used]
    if rest:
        quotes = [x for x in rest if x.get("kind") == "news_quote" and (_metrics(x).get("target") or _metrics(x).get("action"))]
        specs = [quote_spec(quotes)] if quotes else []
        specs += [card_spec(x) for x in rest if x not in quotes]
        out[BRIEF_PLACE] = specs[:BRIEF_MAX]
    n = 0
    for place, specs in out.items():
        for s in specs:
            n += 1
            s["cid"] = f"ic{n}"
            s["place"] = place
    return out


# ---------------------------------------------------------------- 장표 해설

def _digest(s: dict) -> str:
    if s.get("type") == "table":
        body = " / ".join(" | ".join(r) for r in (s.get("rows") or [])[:8])
    elif s.get("kind") == "own":
        body = "; ".join(f"{x.get('label')} {x.get('value') if x.get('value') is not None else (x.get('values') or [None])[-1]}" for x in (s.get("series") or [])[:12])
    else:
        body = s.get("reading") or s.get("what") or s.get("claim") or ""
    extra = " · ".join(c for c in (s.get("claims") or []) if c)[:400] if s.get("type") == "table" else ""
    return re.sub(r"\s+", " ", f"{body} {('/ 주장: ' + extra) if extra else ''}").strip()[:700]


def rule_note(s: dict) -> str:
    """모델 해설을 못 받았을 때 — 자료에서 바로 만든 두 문장 (숫자는 자료 그대로)."""
    if s.get("type") == "table" and s.get("columns", [None])[0] == "기관":
        rows = s.get("rows") or []
        up = sum(1 for r in rows if r[5].startswith("+") or "상향" in r[2])
        dn = sum(1 for r in rows if r[5].startswith("-") or "하향" in r[2])
        top = max((r for r in rows if r[5] != "–"), key=lambda r: abs(_num(r[5].rstrip("%")) or 0), default=None)
        a = f"증권사 의견 {len(rows)}건 가운데 올린 쪽 {up}건 · 내린 쪽 {dn}건입니다."
        b = f" 변화가 가장 큰 것은 {top[0]}의 {top[1]} ({top[4]}, {top[5]})입니다." if top else ""
        return a + b + " 목표가는 증권사의 '주장'이므로 근거(실적·수요 전망)를 기사 본문에서 함께 확인하세요."
    if s.get("kind") == "own":
        ser = [x for x in s.get("series") or [] if isinstance(x.get("value"), (int, float))]
        if ser:
            hi, lo = max(ser, key=lambda x: x["value"]), min(ser, key=lambda x: x["value"])
            return f"가장 높은 것은 {hi['label']} {hi['value']:+.2f}{s.get('unit') or ''}, 가장 낮은 것은 {lo['label']} {lo['value']:+.2f}{s.get('unit') or ''}입니다. {s.get('what') or ''}".strip()
        return s.get("what") or "orchestra 가 가진 숫자로 그린 장표입니다."
    if s.get("badge") == "Muse" and len((s.get("reading") or "").strip()) >= 20:   # v78: 뮤즈 장표는 판독 때 받은 2~3줄 해설
        return s["reading"].strip()[:NOTE_CHARS]
    claim = (s.get("reading") or s.get("claim") or s.get("what") or "").strip()
    src = s.get("source") or "출처"
    return (f"{src} 자료 — {claim[:220]}" if claim else f"{src} 자료입니다.") + " 자료가 말하는 방향이 내 종목·섹터와 이어지는지 본문과 함께 확인하세요."


NOTE_PROMPT = """당신은 아침 신문의 장표 담당 기자입니다. 아래 장표마다 '장표 해설'을 한국어 2~3문장으로 쓰세요.
- 1문장: 이 장표가 보여 주는 핵심 변화(무엇이 얼마나 바뀌었나 — 숫자는 아래 자료에 있는 그대로만).
- 2~3문장: 투자 시사점(이 변화가 시장·업종·종목에 무엇을 뜻하는지, 다음에 확인할 것). '사라·팔라·비중을 늘려라' 같은 말은 쓰지 않습니다.
- 자료에 없는 숫자·이름·사건을 지어내지 마세요. 증권사·방송의 말은 '주장'으로(…라고 봤다).
JSON 으로만: {"notes": [{"id": "ic1", "note": "..."}]}

장표 목록 (id | 실린 기사 | 제목 | 출처 | 자료):
"""


def _note_items(inline: dict, figures: list[dict]) -> list[dict]:
    items = [s for specs in inline.values() for s in specs]
    for f in figures or []:
        items.append({**f, "cid": f"fig:{f['id']}", "place": "그림"})
    return items[:NOTE_MAX]


def _ask(prompt: str) -> tuple[Optional[dict], str]:
    """Neon(→3.1 Pro) — 꺼졌거나 막히면 무료 통로. 둘 다 안 되면 (None, 까닭)."""
    from app.modules.finance import paper_desk
    try:
        body, use = paper_desk.vertex_write(prompt, max_tokens=paper_desk.MIN_OUT, what="아침 신문 장표 해설")
        if isinstance(body, dict) and isinstance(body.get("notes"), list):
            return body, str((use or {}).get("model") or "vertex").split(":", 1)[-1].replace("google/", "")
        return None, "Vertex 답에 해설이 없음"
    except Exception as e:   # noqa: BLE001 — Vertex 꺼짐·상한·장애 → 무료 통로
        why = str(e)[:160]
    try:
        from app.modules.youtube import textllm
        body, use = textllm.text_llm(prompt, max_tokens=5000, use_gemini=True, prefer="gemini", task="finance.paper")
        if isinstance(body, dict) and isinstance(body.get("notes"), list):
            return body, str((use or {}).get("model") or "free")
    except Exception as e:   # noqa: BLE001
        why = f"{why} / 무료: {str(e)[:120]}"
    return None, why


def chart_notes(inline: dict, figures: list[dict], data: dict, titles: Optional[dict] = None) -> tuple[dict, dict]:
    """→ (해설 {cid: 글}, 쓴 곳 {cid: 모델 | '규칙 요약'}). 모든 장표에 해설이 붙는다 (못 받은 것은 규칙 요약)."""
    items = _note_items(inline, figures)
    if not items:
        return {}, {}
    titles = titles or {}
    lines = [f"- {s['cid']} | {titles.get(s.get('place'), s.get('place'))} | {s.get('title') or ''} | {s.get('source') or ''}"
             + (f" (기준 {s['as_of']})" if s.get("as_of") else "") + f" | {_digest(s)}" for s in items]
    got, model = _ask(NOTE_PROMPT + "\n".join(lines))
    notes, by = {}, {}
    try:
        from app.modules.finance import fidelity
        src = fidelity.data_source(data)
    except Exception:   # noqa: BLE001
        fidelity, src = None, None
    for x in (got or {}).get("notes") or []:
        if not isinstance(x, dict):
            continue
        cid, txt = str(x.get("id") or "").strip(), re.sub(r"\s+", " ", str(x.get("note") or "")).strip()[:NOTE_CHARS]
        if not txt or _ADVICE.search(txt):
            continue
        if fidelity and src is not None:
            try:
                txt, _ = fidelity.filter_text(txt, src)
            except Exception:   # noqa: BLE001
                pass
        if txt.strip():
            notes[cid], by[cid] = txt.strip(), model
    for s in items:
        if s["cid"] not in notes:
            notes[s["cid"]], by[s["cid"]] = rule_note(s), "규칙 요약"
    return notes, by


# ---------------------------------------------------------------- IB 배지 · 반영 바

def badge_story(story: dict) -> None:
    for k in TEXT_KEYS:
        v = story.get(k)
        if isinstance(v, str):
            story[k] = H.badge_text(v)
        elif isinstance(v, dict) and isinstance(v.get("body"), str):
            v["body"] = H.badge_text(v["body"])
        elif isinstance(v, list):
            for x in v:
                if isinstance(x, dict) and isinstance(x.get("body"), str):
                    x["body"] = H.badge_text(x["body"])


def _story_text(story: dict) -> str:
    out = []
    for k in TEXT_KEYS:
        v = story.get(k)
        if isinstance(v, str):
            out.append(v)
        elif isinstance(v, dict):
            out.append(str(v.get("body") or ""))
        elif isinstance(v, list):
            out += [str(x.get("body") or "") for x in v if isinstance(x, dict)]
    return "\n".join(out)


def ib_bar(story: dict, data: dict) -> dict:
    """오늘 신문에 실제 반영된 IB — 기관마다 (본문 배지 문장 수 + 본문 장표에 실린 그 기관 근거 수). 신규 유입(최근 창)도 함께."""
    used = H.badges_used(_story_text(story))
    cards = {x["id"]: x for x in data.get("chart_cards") or []}
    seen = set()
    for specs in (story.get("inline") or {}).values():
        if not isinstance(specs, list):
            continue
        for s in specs:
            for i in s.get("ids") or []:
                if i in seen or i not in cards:
                    continue
                seen.add(i)
                h = H.card_house(cards[i])
                if h:
                    used[h] = used.get(h, 0) + 1
    ink = data.get("ib_intake") or {}
    inh = ink.get("by_house") or {}
    codes = list(H.CORE) + [c for c in H.CODES if c not in H.CORE and (used.get(c) or 0) > 0]
    items = [{"code": c, "name": H.NAME[c], "used": int(used.get(c, 0)), "intake": int(inh.get(c, 0))} for c in codes]
    return {"items": items, "used_total": sum(used.values()), "intake_total": int(ink.get("total") or 0), "hours": ink.get("hours"),
            "warn": not ink.get("total"), "known": bool(ink)}


def attach(story: dict, data: dict) -> dict:
    """write_story 끝에서 한 번 — 본문 장표 · 장표 해설 · IB 배지 · IB 반영 바. 실패해도 신문은 낸다 (빈 값으로)."""
    from app.modules.finance import paper_desk
    titles = {"lead": "1면", "wallstreet": "밤사이 뉴욕", "macro": "경제", "broadcast": "방송가", BRIEF_PLACE: "장표 브리핑"}
    for c in story.get("companies") or []:
        titles[f"company:{c.get('symbol')}"] = f"기업 {c.get('symbol')}"
    for s in story.get("sectors") or []:
        titles[f"sector:{s.get('etf')}"] = f"산업 {s.get('etf')}"
    try:
        story["inline"] = build_inline(story, data)
    except Exception as e:   # noqa: BLE001
        story["inline"] = {}
        paper_desk._health("warn", f"본문 장표 만들기 실패: {type(e).__name__}: {e}")
    try:
        notes, by = chart_notes(story["inline"], data.get("figures") or [], data, titles)
    except Exception as e:   # noqa: BLE001
        notes, by = {}, {}
        paper_desk._health("warn", f"장표 해설 실패: {type(e).__name__}: {e}")
    for specs in story["inline"].values():
        for s in specs:
            s["note"] = notes.get(s["cid"]) or rule_note(s)
            s["note_by"] = by.get(s["cid"]) or "규칙 요약"
    story["fig_notes"] = {k[4:]: {"note": v, "by": by.get(k)} for k, v in notes.items() if k.startswith("fig:")}
    for f in data.get("figures") or []:   # 해설 칸은 그림마다 반드시
        story["fig_notes"].setdefault(f["id"], {"note": rule_note(f), "by": "규칙 요약"})
    try:
        badge_story(story)
    except Exception as e:   # noqa: BLE001
        paper_desk._health("warn", f"IB 배지 실패: {type(e).__name__}: {e}")
    try:
        story["ib_bar"] = ib_bar(story, data)
    except Exception as e:   # noqa: BLE001
        story["ib_bar"] = None
        paper_desk._health("warn", f"IB 반영 바 실패: {type(e).__name__}: {e}")
    return story
