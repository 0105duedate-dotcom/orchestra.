"""리포트 대결의 '검증된 의견' (v56, 병철 2026-11-19 '레포트 대결에서 레포트 뿐만 아니라 여러 매체에서 나오는 검증된 의견들도 종합해서 롱뷰 숏뷰 정리하는 식으로 가자.
롱 보고서와 롱뷰 의견들 종합하고, 숏 보고서랑 숏뷰 의견들 종합해서 대결하는 식으로. 의견들은 정확히 검증된 것으로 해야해').

낱말부터:
  의견 = 사람(애널리스트·운용역·이코노미스트 등)이 그 회사에 대해 '직접 한 말' — 기사 본문의 따옴표 안 말, 인터뷰 영상 자막의 말.
         기자가 요약한 문장·LLM 이 정리한 글은 의견이 아니다(누가 그렇게 말했는지 글자로 확인할 수 없으므로).
  롱뷰 = 그 회사 주가를 좋게 보는 말, 숏뷰 = 나쁘게 보는 말(비싸다·위험이 크다·실적이 꺾인다). 중립·회사 사람(경영진)의 말은 '심판석 참고'.
  검증 = LLM 을 믿지 않고 프로그램이 글자로 확인하는 것. 아래 일곱 가지를 모두 통과한 말만 대결에 올린다.

어디서 모으나 (원문을 직접 읽을 수 있는 곳만 — Google 뉴스 링크는 본문을 못 읽어 쓰지 않음):
  ① 종목 기사 — Yahoo Finance · Nasdaq 종목 피드 + ③ 호재·악재에 이미 모인 그 종목 기사(원문 주소가 있는 것). 본문을 받아 따옴표 안의 말을 프로그램이 모두 찾는다(briefing._candidates).
  ② 아침 신문 '말말말'(fin_briefing quotes) — 이미 원문 대조를 거친 발언 가운데 이 회사 얘기.
  ③ 금융 유튜브 — 요약이 끝난 영상(yt_notes) 가운데 이 회사가 나오는 것의 자막. 따옴표가 없으니 LLM 이 문장을 고르고, 자막에 글자 그대로 있는지 프로그램이 본다.

검증 일곱 가지 (하나라도 어긋나면 버리고, 버린 까닭을 센다 — 화면에 '검증에서 버린 말'):
  1 원문 그대로   : 그 말이 받아 온 본문·자막에 글자 그대로 있다 (대소문자·띄어쓰기·문장부호만 봐줌)
  2 말한 사람     : 이름이 있고('analyst' 같은 호칭 아님), 그 이름이 말 앞뒤 글·기사 첫머리·제목에 나온다
  3 소속·직함     : 소속이나 직함이 있고, 그 낱말이 문서에 나온다 (LLM 이 지어 붙인 소속을 거름)
  4 이 회사 얘기  : 말 또는 말 앞뒤 글에 회사 이름·종목 코드가 나온다 + LLM 도 이 회사 얘기라고 봄
  5 방향의 근거   : LLM 이 롱·숏을 매길 때 근거로 댄 구절(cue)이 그 말 안에 글자 그대로 있다
  6 번역 대조     : 한국어 번역·요지의 숫자·영문 이름이 원문(말 + 앞뒤 글)에 있다 (fidelity.problems)
  7 날짜          : OPINION_DAYS 일 안에 나온 글
  같은 말을 여러 매체가 실었으면 하나로 합치고 '실은 매체 수'를 남긴다. 한 사람의 말은 편마다 PER_PERSON 개까지.
"""
from __future__ import annotations

import re
import time
import urllib.parse
from datetime import timedelta
from typing import Callable, Optional

from app.modules.finance import fidelity, news

OPINION_DAYS = 60
ART_MAX = 14              # 본문을 받아 읽는 기사 수
ART_FETCH_CHARS = 16000
CAND_PER_DOC = 10         # 기사 하나에서 LLM 에 묻는 따옴표 말 후보 수
CAND_TOTAL = 48
BATCH = 8                 # LLM 한 번에 묻는 후보 수
VIDEO_MAX = 3
VIDEO_WIN = 700           # 자막에서 회사 이름 앞뒤로 읽는 글자 수
VIDEO_CHARS = 4200
PER_SIDE = 8              # 편마다 대결에 올리는 의견 수
PER_PERSON = 2
VIEWS = ("롱", "숏", "중립")
REASONS = {"verbatim": "원문에 글자 그대로 없음", "who": "말한 사람 이름 확인 안 됨", "org": "소속·직함 확인 안 됨", "company": "이 회사 얘기가 아님",
           "cue": "롱·숏 근거 구절이 말 안에 없음", "fidelity": "번역의 숫자·이름이 원문과 어긋남", "llm": "LLM 이 고르지 않음(시장과 무관·누가 말했는지 모름)",
           "dup_person": "같은 사람의 말이 이미 충분함", "korean": "한국어로 정리되지 않음"}
GENERIC = re.compile(r"^(the\s+)?(analysts?|strategists?|economists?|investors?|officials?|executives?|spokes\w+|ceo|cfo|chairman|president|management|company|he|she|they|"
                     r"애널리스트|전문가|관계자|연구원|대표|회장|진행자|기자)$", re.I)


def _flat(s: str) -> str:
    """대조용 — 영문 소문자·숫자·한글만 남김 (briefing._flat 은 한글을 지워 자막 대조에 못 씀)."""
    return re.sub(r"[^0-9a-z가-힣]+", "", (s or "").lower())


def _verbatim(quote: str, hay_flat: str) -> bool:
    pieces = [p for p in (_flat(p) for p in re.split(r"\.\.\.|…|\[[^\]]*\]", quote or "")) if p]
    return bool(pieces) and all(len(p) >= 12 and p in hay_flat for p in pieces)


def keywords(sym: str, name: str) -> dict:
    """회사를 가리키는 말 — {words: 소문자 이름들, ticker: 정규식}. 'Palantir Technologies' → palantir technologies · palantir."""
    words = set()
    en = None
    try:
        en = news._english_name(sym)
    except Exception:   # noqa: BLE001
        pass
    for n in (name, en):
        n = (n or "").strip()
        if not n or n.upper() == sym:
            continue
        words.add(n.lower())
        first = re.split(r"[\s,]+", n)[0]
        if len(first) >= 4 and first.lower() not in ("the", "first", "general", "united", "american", "international"):
            words.add(first.lower())
    return {"words": sorted(words, key=len, reverse=True), "ticker": re.compile(rf"(?<![A-Za-z]){re.escape(sym)}(?![A-Za-z])"), "en": en, "sym": sym}


def mentions(text: str, kw: dict) -> int:
    low = (text or "").lower()
    return sum(low.count(w) for w in kw["words"]) + len(kw["ticker"].findall(text or ""))


# ---------------------------------------------------------------- ① 종목 기사 본문

def _article_links(sym: str, kw: dict, since: str) -> tuple[list[dict], list[str]]:
    out, notes, seen = [], [], set()
    feeds = [("Yahoo Finance", f"https://feeds.finance.yahoo.com/rss/2.0/headline?s={urllib.parse.quote(sym)}&region=US&lang=en-US"),
             ("Nasdaq", f"https://www.nasdaq.com/feed/rssoutbound?symbol={urllib.parse.quote(sym)}")]
    rows = []
    for label, url in feeds:
        try:
            rows += [{**x, "feed": label} for x in news._rss(url, "yahoo" if "yahoo" in url else "feed")]
        except Exception as e:   # noqa: BLE001
            notes.append(f"{label} 피드: {str(e)[:60]}")
        time.sleep(0.3)
    try:   # ③ 호재·악재에 이미 모인 그 종목 기사 (원문 주소가 바로 있는 것만)
        news._conn().close()
        c = news._conn()
        try:
            for r in c.execute("SELECT url, title, publisher, published FROM fin_news WHERE symbol = ? AND day >= ? AND same_as IS NULL AND url NOT LIKE '%news.google.com%' "
                               "AND source != 'sec' ORDER BY COALESCE(strength, 0) DESC, published DESC LIMIT 30", (sym, since[:10])).fetchall():
                rows.append({**dict(r), "feed": "호재·악재"})
        finally:
            c.close()
    except Exception as e:   # noqa: BLE001
        notes.append(f"호재·악재 기사: {str(e)[:60]}")
    for x in rows:
        k = news._title_key(x.get("title") or "")
        if len(k) < 10 or k in seen or "news.google.com" in (x.get("url") or "") or (x.get("published") and x["published"] < since):
            continue
        seen.add(k)
        out.append(x)
    # 회사 이름이 제목에 있는 것 → 의견이 나올 법한 제목(analyst·says·bull·bear …) 먼저
    hint = re.compile(r"analyst|says|said|bull|bear|downgrade|upgrade|price target|overvalued|valuation|warn|short|sell|buy|rating|interview|목표가|전망|평가", re.I)
    out.sort(key=lambda x: x.get("published") or "", reverse=True)
    out.sort(key=lambda x: (not mentions(x.get("title") or "", kw), not hint.search(x.get("title") or "")))
    return out, notes


def _article_docs(sym: str, kw: dict, since: str) -> tuple[list[dict], list[str]]:
    from app.modules.reference import reading
    links, notes = _article_links(sym, kw, since)
    docs = []
    for x in links:
        if len(docs) >= ART_MAX:
            break
        try:
            r = reading.fetch_web_text(x["url"], max_chars=ART_FETCH_CHARS, timeout=20)
        except Exception as e:   # noqa: BLE001 — 막힌 사이트는 건너뜀
            notes.append(f"{x.get('publisher') or x['feed']}: {str(e)[:50]}")
            continue
        text = r.get("text") or ""
        if len(text) < 600 or mentions(text, kw) < 2:      # 이 회사 얘기가 거의 없는 글
            continue
        docs.append({"kind": "기사", "title": x.get("title") or r.get("title") or "", "url": r.get("url") or x["url"], "publisher": r.get("site") or x.get("publisher") or x["feed"],
                     "published": x.get("published"), "text": text})
    return docs, notes


# ---------------------------------------------------------------- ③ 금융 유튜브 자막

def _video_docs(sym: str, kw: dict, since: str) -> tuple[list[dict], list[str]]:
    from app.modules.finance import duel
    from app.modules.youtube import textllm
    notes, docs = [], []
    if not duel._has("yt_notes"):
        return docs, notes
    like = [f"%{w}%" for w in kw["words"][:3]] + [f"%{sym}%"]
    cond = " OR ".join("(COALESCE(title,'') || ' ' || COALESCE(title_ko,'') || ' ' || COALESCE(summary,'') || ' ' || COALESCE(data,'')) LIKE ?" for _ in like)
    rows = duel._q(f"SELECT video_id, url, title, title_ko, channel, done_at FROM yt_notes WHERE state = '완료' AND area = '금융' AND COALESCE(done_at, created_at) >= ? AND ({cond}) "
                   "ORDER BY COALESCE(done_at, created_at) DESC LIMIT 8", (since, *like))
    for v in rows:
        if len(docs) >= VIDEO_MAX:
            break
        try:
            subs = textllm.fetch_subs(v["video_id"])
        except Exception as e:   # noqa: BLE001 — 자막 없음
            notes.append(f"{v.get('channel') or '유튜브'} 자막: {str(e)[:40]}")
            continue
        full = " ".join(t for _s, t in subs["items"])
        low = full.lower()
        hits = sorted({m.start() for w in kw["words"] for m in re.finditer(re.escape(w), low)} | {m.start() for m in kw["ticker"].finditer(full)})
        if not hits:
            continue
        spans = []
        for h in hits:   # 회사 이름 앞뒤만 읽음 (영상 전체를 다 주지 않음)
            a, b = max(0, h - VIDEO_WIN), min(len(full), h + VIDEO_WIN)
            if spans and a <= spans[-1][1]:
                spans[-1][1] = b
            else:
                spans.append([a, b])
        text = " … ".join(full[a:b] for a, b in spans)[:VIDEO_CHARS]
        docs.append({"kind": "영상", "title": v.get("title_ko") or v.get("title") or "", "title_orig": v.get("title") or "", "url": v["url"], "publisher": v.get("channel") or "유튜브",
                     "published": (v.get("done_at") or "")[:16], "text": text, "full": full, "auto_subs": bool(subs.get("generated")), "lang": subs.get("lang")})
    return docs, notes


# ---------------------------------------------------------------- ② 아침 신문 말말말

def _briefing_quotes(kw: dict, since: str) -> list[dict]:
    from app.modules.finance import duel
    if not duel._has("fin_briefing"):
        return []
    out = []
    for r in duel._q("SELECT day, body, sources FROM fin_briefing WHERE kind = 'quotes' AND body IS NOT NULL AND day >= ? ORDER BY day DESC", (since[:10],)):
        body, srcs = duel._j(r["body"], {}) or {}, duel._j(r["sources"], []) or []
        for q in body.get("quotes") or []:
            ctx = " ".join(str(q.get(k) or "") for k in ("context", "about", "doc_title", "topic"))
            if not q.get("quote") or not mentions(q["quote"] + " " + ctx, kw):
                continue
            s = next((x for x in srcs if x.get("n") == q.get("n")), {})
            out.append({"quote": q["quote"], "ctx": ctx, "who_hint": q.get("who"), "org_hint": q.get("org"), "role_hint": q.get("role"),
                        "doc": {"kind": "말말말", "title": q.get("doc_title") or s.get("title") or "", "url": s.get("url"), "publisher": s.get("publisher") or "아침 신문 말말말",
                                "published": s.get("published") or r["day"], "text": q["quote"] + " " + ctx, "auto_subs": q.get("auto_subs"), "pre": True}})
    return out


# ---------------------------------------------------------------- LLM 에 묻기 (누가 · 롱/숏 · 번역)

def _prompt(name: str, sym: str, batch: list[dict]) -> str:
    parts = []
    for i, c in enumerate(batch, 1):
        d = c["doc"]
        head = f"[{i}] 〔{d['kind']} · {d.get('publisher') or ''} · {(d.get('published') or '')[:10]} · 「{d.get('title') or ''}」〕"
        if c.get("quote"):
            parts.append(f"{head}\n    말: \"{c['quote']}\"\n    앞뒤 글: …{c['ctx']}…" + (f"\n    (먼저 확인된 말한 사람: {c['who_hint']} {c.get('org_hint') or ''})" if c.get("who_hint") else ""))
        else:   # 자막 — 말을 골라 와야 함
            parts.append(f"{head}\n    자막(회사 이름이 나오는 대목만): {d['text']}")
    return (f"당신은 증권 리서치 보조입니다. 종목: {name} ({sym}). 아래는 기사 본문의 '따옴표 안의 말'과 앞뒤 글, 또는 금융 방송 자막입니다.\n"
            f"할 일: 사람이 {name} 에 대해 직접 한 말을 가려, 그 말이 {name} 주가를 좋게 보는지(롱) 나쁘게 보는지(숏)를 매깁니다. 지어내지 말고, 글에 있는 것만 씁니다.\n"
            "- c: 후보 번호\n"
            "- quote: 따옴표 말 후보는 비워 둡니다(원문은 프로그램이 이미 가지고 있음). 자막 후보는 자막에 있는 문장을 한 글자도 바꾸지 말고 그대로(1~2문장, 280자 이내) — 고르면 프로그램이 자막과 대조합니다\n"
            "- who: 말한 사람 이름(글에 적힌 표기 그대로). 기자·진행자의 말이거나 누가 말했는지 글로 알 수 없으면 그 후보는 돌려주지 마세요\n"
            "- org: 소속(글에 적힌 표기 그대로), role: 직함(글에 있으면) — 글에 없으면 빈 문자열(지어 붙이지 마세요)\n"
            f"- about: 이 말이 {name}(회사·주가·실적·사업)에 대한 말이면 true, 시장 전체·다른 회사 얘기면 false\n"
            f"- view: 롱 | 숏 | 중립 — 말한 사람의 낙관·비관이 아니라, 이 말의 내용이 {name} 주가에 좋은 얘기인지(롱) 나쁜 얘기인지(숏). 섞였거나 판단을 미루면 중립\n"
            "- cue: 그 방향을 드러내는 구절을 '말' 안에서 글자 그대로 옮김(원문 언어 그대로, 3~12낱말). 중립이면 빈 문자열\n"
            "- insider: 말한 사람이 이 회사의 경영진·직원이면 true\n"
            "- ko: 말의 충실한 한국어 번역 (보태거나 빼지 않음 — 대명사가 가리키는 것만 [대괄호]로)\n"
            "- point: 이 사람이 무엇을 근거로 무엇을 주장하는지 쉬운 한국어 1~2문장 (낯선 말은 괄호로 풀기)\n"
            "- context: 어떤 자리·어떤 얘기 끝에 나온 말인지 한 문장 (글에 있는 대로)\n"
            "시장과 상관없는 말, 홍보 문구, 인사말은 돌려주지 않습니다. 사거나 팔라는 말을 보태지 마세요.\n\n"
            + "\n\n".join(parts) + "\n\n"
            'JSON 으로만: {"items": [{"c": 1, "quote": "", "who": "", "org": "", "role": "", "about": true, "view": "중립", "cue": "", "insider": false, "ko": "", "point": "", "context": ""}]}')


def _ko(s: str) -> bool:
    s = s or ""
    if len(s) < 40:
        return True
    ko, en = len(re.findall(r"[가-힣]", s)), len(re.findall(r"[A-Za-z]", s))
    return ko >= 0.2 * (ko + en)


def _word_in(phrase: str, hay_low: str) -> bool:
    ws = [w for w in re.findall(r"[a-z]{3,}|[가-힣]{2,}", (phrase or "").lower()) if w not in ("the", "and", "inc", "corp", "llc", "group")]
    return bool(ws) and any(w in hay_low for w in ws)


def collect(sym: str, name: str, ask: Callable, prefers: list[str], progress: Optional[Callable] = None) -> dict:
    """→ {bull: [...], bear: [...], bench: [...], check: {...}}. ask(prompt, prefers, label, max_tokens) → (raw, model)."""
    from app.modules.finance import briefing
    say = progress or (lambda s: None)
    since = (news._kst() - timedelta(days=OPINION_DAYS)).strftime("%Y-%m-%d %H:%M")
    kw = keywords(sym, name)
    say(f"{sym} 의견 모으기 — 기사 본문 받는 중")
    arts, notes = _article_docs(sym, kw, since)
    say(f"{sym} 의견 모으기 — 유튜브 자막 받는 중")
    vids, n2 = _video_docs(sym, kw, since)
    notes += n2
    cands: list[dict] = []
    for d in arts:   # 따옴표 안의 말을 프로그램이 모두 찾고, 말이나 앞뒤 글에 회사 이름이 나오는 것만 후보로
        got = [c for c in briefing._candidates(d["text"]) if mentions(c["quote"] + " " + c["ctx"], kw)]
        cands += [{**c, "doc": d} for c in got[:CAND_PER_DOC]]
    cands = cands[:CAND_TOTAL]
    cands += _briefing_quotes(kw, since)[:12]
    cands += [{"quote": "", "ctx": "", "doc": d} for d in vids]
    check = {"docs": {"기사": len(arts), "영상": len(vids)}, "candidates": sum(1 for c in cands if c.get("quote")), "videos": len(vids),
             "dropped": {}, "notes": notes[:10], "days": OPINION_DAYS, "models": []}
    drop = lambda why: check["dropped"].__setitem__(why, check["dropped"].get(why, 0) + 1)
    kept: list[dict] = []
    batches = [cands[i:i + BATCH] for i in range(0, len(cands), BATCH)]
    for bi, batch in enumerate(batches, 1):
        try:
            raw, model = ask(_prompt(name, sym, batch), prefers, f"{sym} 의견 검증 {bi}/{len(batches)}", 5000)
        except Exception as e:   # noqa: BLE001 — 한 묶음이 막혀도 나머지로
            check["notes"].append(f"의견 묶음 {bi}: {str(e)[:80]}")
            continue
        check["models"].append(model)
        answered = set()
        for it in (raw.get("items") if isinstance(raw, dict) else None) or []:
            if not isinstance(it, dict):
                continue
            try:
                c = batch[int(it.get("c")) - 1] if int(it.get("c")) >= 1 else None
            except (TypeError, ValueError, IndexError):
                c = None
            if not c:
                continue
            answered.add(id(c))
            v = _verify(c, it, kw)
            if isinstance(v, str):
                drop(v)
            else:
                kept.append(v)
        for c in batch:
            if c.get("quote") and id(c) not in answered:
                drop("llm")
    check["models"] = sorted(set(check["models"]))
    return {**_arrange(kept, drop), "check": {**check, "kept": len(kept), "dropped_text": {REASONS.get(k, k): n for k, n in check["dropped"].items()}}}


def _verify(c: dict, it: dict, kw: dict):
    """검증 일곱 가지 → 통과하면 의견 dict, 아니면 버린 까닭(REASONS 의 키)."""
    d = c["doc"]
    # 1 원문 그대로
    if c.get("quote"):
        quote = c["quote"]          # 기사: 프로그램이 본문에서 찾은 그대로 · 말말말: 아침에 원문 대조를 마친 말
    else:
        quote = re.sub(r"\s+", " ", str(it.get("quote") or "")).strip().strip('"“”')
        if not quote or len(quote) > 300 or not _verbatim(quote, _flat(d.get("full") or d["text"])):
            return "verbatim"
    ctx = c.get("ctx") or ""
    if not ctx:   # 자막: 고른 문장 앞뒤를 자막에서 떼어 옴
        full = d.get("full") or d["text"]
        i = full.find(quote[:30])
        ctx = full[max(0, i - 260): i + len(quote) + 260] if i >= 0 else quote
    lead = (d.get("text") or "")[:600]
    hay_low = " ".join([d.get("title") or "", d.get("title_orig") or "", d.get("publisher") or "", lead, ctx]).lower()
    # 2 말한 사람
    who = news._clean(str(it.get("who") or c.get("who_hint") or ""), 60)
    if not who or GENERIC.match(who.strip()) or not (_word_in(who, hay_low) or (c.get("who_hint") and _word_in(who, c["who_hint"].lower()))):
        return "who"
    # 3 소속·직함
    org, role = news._clean(str(it.get("org") or c.get("org_hint") or ""), 80), news._clean(str(it.get("role") or c.get("role_hint") or ""), 80)
    doc_low = ((d.get("full") or d.get("text") or "") + " " + hay_low).lower()
    if not ((org and _word_in(org, doc_low)) or (role and _word_in(role, doc_low)) or (d.get("pre") and (org or role))):
        return "org"
    # 4 이 회사 얘기
    if it.get("about") is False or not mentions(quote + " " + ctx, kw):
        return "company"
    # 5 방향의 근거
    view = str(it.get("view") or "").strip()
    view = view if view in VIEWS else "중립"
    cue = re.sub(r"\s+", " ", str(it.get("cue") or "")).strip().strip('"“”')
    if view != "중립" and not (cue and len(_flat(cue)) >= 6 and _flat(cue) in _flat(quote)):
        return "cue"
    # 6 번역 대조
    ko, point, context = (news._clean(str(it.get(k) or ""), n) for k, n in (("ko", 700), ("point", 420), ("context", 300)))
    if not (_ko(ko) and _ko(point)):
        return "korean"
    src = fidelity.Source([quote, ctx, d.get("title") or "", lead], extra=[d.get("published") or ""])
    if ko and (fidelity.problems(ko, fidelity.Source([quote]), directions=False) or _strict_nums(ko, quote)):   # 번역은 '그 말'만 옮긴 것 — 말 원문과만 대조
        return "fidelity"
    if point and fidelity.problems(point, src, directions=False):
        point = ""                  # 요지가 원문과 어긋나면 요지만 버리고 말(원문·번역)은 남김
    if context and fidelity.problems(context, src, directions=False):
        context = ""
    insider = bool(it.get("insider")) or (org and any(w in org.lower() for w in kw["words"]))
    return {"who": who, "org": org, "role": role, "quote": quote, "ko": ko, "point": point, "context": context, "view": view, "cue": cue if view != "중립" else "",
            "insider": bool(insider), "kind": d["kind"], "title": news._clean(d.get("title") or "", 160), "url": d.get("url"), "publisher": d.get("publisher"),
            "published": d.get("published"), "auto_subs": bool(d.get("auto_subs")), "outlets": [d.get("publisher")] if d.get("publisher") else [],
            "checks": ["원문 그대로" + (" (아침 말말말 때 대조)" if d.get("pre") else " (자동 자막)" if d.get("auto_subs") else ""), "말한 사람", "소속·직함", "이 회사 얘기",
                       "방향 근거" if view != "중립" else "중립", "번역 대조", f"{OPINION_DAYS}일 안"]}


def _strict_nums(ko: str, quote: str) -> list[str]:
    """번역에 나온 두 자리 이상 숫자가 말 원문에 숫자로 있나 — fidelity 의 달 이름 힌트('market' 의 mar → 3)에 기대지 않는 엄격한 대조.
    '12억 달러'(= 1.2 billion)처럼 단위를 바꾼 금액은 fidelity 가 이미 봤으므로 여기서는 만·억·조가 붙지 않은 숫자만 본다."""
    qv = fidelity._num_vals(quote + " " + " ".join(f"{float(a.replace(',', '')) * fidelity._UNIT_EN[u.lower()]}" for a, u in fidelity._EN_AMT.findall(quote)))
    body = fidelity._KO_AMT.sub(" ", fidelity._CONVERT.sub(" ", ko))
    return [m for m in fidelity.NUM.findall(body) if len(m.replace(",", "").split(".")[0]) >= 2 and not fidelity._num_ok(m, qv)]


def _arrange(kept: list[dict], drop: Callable) -> dict:
    """같은 말 합치기(실은 매체 수) → 편 나누기(롱 → bull · 숏 → bear · 중립·회사 사람 → bench) → 한 사람 PER_PERSON 개 · 편마다 PER_SIDE 개."""
    merged: dict[str, dict] = {}
    for o in kept:
        k = _flat(o["quote"])[:90]
        if k in merged:
            for p in o["outlets"]:
                if p not in merged[k]["outlets"]:
                    merged[k]["outlets"].append(p)
            continue
        merged[k] = o
    out = {"bull": [], "bear": [], "bench": []}
    per: dict[tuple, int] = {}
    order = sorted(merged.values(), key=lambda o: (-len(o["outlets"]), o["kind"] == "영상", -(int(re.sub(r"\D", "", (o.get("published") or "0")[:10]) or 0))))
    for o in order:
        side = "bench" if o["insider"] or o["view"] == "중립" else "bull" if o["view"] == "롱" else "bear"
        key = (side, o["who"].lower())
        if per.get(key, 0) >= PER_PERSON:
            drop("dup_person")
            continue
        if len(out[side]) >= PER_SIDE:
            continue
        per[key] = per.get(key, 0) + 1
        out[side].append(o)
    return out
