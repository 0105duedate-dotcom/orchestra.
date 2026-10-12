"""무료 모델 초고 작가 (스키마 v21, 병철 요청 2026-10-10).

- 작가 = OpenRouter 의 무료 모델(':free', 0달러) + (v23) OpenRouter 밖 무료 통로(Gemini·Mistral·Groq 무료 API, 마지막 예비로 노트북 Ollama — free_llm.py).
  essay_writers 표에 목록(처음엔 회사마다 최신 무료 모델을 자동으로 몇 개, 키가 있는 무료 통로마다 하나씩).
  키 = '통로:모델' (openrouter:… / gemini:… / mistral:… / groq:… / ollama:…). Ollama 는 늘 맨 뒤(무료 API 가 다 막혔을 때).
- 하루에 drafts_per_day 편: 주제(조합)마다 다른 모델이 쓴다(한 번에 같은 모델이 두 편 쓰지 않음, 가장 덜 쓴 모델부터).
- 쓸 때마다 노트북이 조합의 원문 링크를 새로 읽어 건넨다(저장소엔 원문이 없음). 링크가 없는 구성품(인스타 게시물 등)은 저장된 설명을 쓴다.
- 문체 흡수: 모든 작가의 지시문에 같은 문체 장부(켜진 규칙·버릇 숫자·자주 바꾼 말·AI 초고→병철 고친 문장 예시·병철의 메모)와
  병철이 다 고친 글 발췌를 넣는다. 병철이 고칠수록 장부가 자라고, 다음 초고부터 모든 모델이 같이 읽는다.
- 일의 순서: ① 병철이 '다시 써 줘'를 누른 AI 글 ② 병철이 요청한 초고 ③ 공장이 만든 새 조합.
"""
from __future__ import annotations

import json
import re
import time
from typing import Any, Optional

from app.core import authors
from app.core.db import get_conn
from app.modules.chat import models as M
from app.modules.chat import providers as P
from app.modules.reference import drafts, essays, free_llm as FL, reading, store, themes

PROV = "openrouter"


class WriterError(ValueError):
    pass


def _q(sql: str, params=()) -> list[dict]:
    conn = get_conn()
    try:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]
    finally:
        conn.close()


def _x(sql: str, params=()) -> None:
    conn = get_conn()
    try:
        with conn:
            conn.execute(sql, params)
    finally:
        conn.close()


def wcfg() -> dict:
    return essays.config().get("writers") or {}


# ---------------------------------------------------------------- 작가 목록

def is_free(m: dict) -> bool:
    return m["model_id"].endswith(":free") or ((m.get("price_in") or 0) == 0 and (m.get("price_out") or 0) == 0
                                              and m.get("price_in") is not None)


def writers(include_off: bool = True) -> list[dict]:
    rows = _q("SELECT * FROM essay_writers " + ("" if include_off else "WHERE enabled = 1 ") + "ORDER BY sort, added_at")
    for r in rows:
        r["who"] = M.who_for(r["key"])
        r["label"] = r["label"] or authors.pretty_model(M.split_key(r["key"])[1])
    return rows


def free_catalog(q: str = "") -> list[dict]:
    cat = M.catalog(PROV).get("models", [])
    mine = {w["key"] for w in writers()}
    blocked = M.app_only()
    words = [w for w in q.lower().split() if w]
    out = []
    for m in cat:
        if not is_free(m) or (m.get("context_length") or 0) < int(wcfg().get("min_context") or 32000) or m["model_id"] in blocked:
            continue
        if "text" not in (m.get("input") or ["text"]):
            continue
        hay = f"{m['model_id']} {m['name']} {m['company']}".lower()
        if words and not all(w in hay for w in words):
            continue
        out.append({**m, "mine": m["key"] in mine})
    out.sort(key=lambda m: -(m.get("created") or 0))
    return out


def add_writer(key: str, label: Optional[str] = None) -> dict:
    prov, mid = M.split_key(key)
    if prov != PROV and not FL.is_channel(prov):
        raise WriterError(f"모르는 통로: {prov} — openrouter 또는 config/ai_providers.json free_channels 의 이름.")
    m = next((x for x in M.catalog(prov).get("models", []) if x["model_id"] == mid), None) if prov == PROV else None
    if m and not is_free(m):
        raise WriterError(f"{mid} 는 무료 모델이 아닙니다 — 초고 작가는 무료 모델만 (돈이 들지 않게).")
    n = (_q("SELECT COALESCE(MAX(sort), 0) AS s FROM essay_writers")[0]["s"] or 0) + 10
    _x("INSERT INTO essay_writers (key, label, sort, context_length) VALUES (?, ?, ?, ?) ON CONFLICT(key) DO UPDATE SET enabled = 1",
       (key, (label or "").strip() or (m["name"] if m else None), n, m["context_length"] if m else None))
    return next(w for w in writers() if w["key"] == key)


def update_writer(key: str, enabled: Optional[bool] = None, label: Optional[str] = None) -> dict:
    if not _q("SELECT 1 FROM essay_writers WHERE key = ?", (key,)):
        raise WriterError(f"작가 목록에 없는 모델: {key}")
    if enabled is not None:
        _x("UPDATE essay_writers SET enabled = ? WHERE key = ?", (1 if enabled else 0, key))
    if label is not None:
        _x("UPDATE essay_writers SET label = ? WHERE key = ?", (label.strip() or None, key))
    return next(w for w in writers() if w["key"] == key)


def delete_writer(key: str) -> None:
    _x("DELETE FROM essay_writers WHERE key = ?", (key,))
    M.mark_seeded("essay_writers")   # 손으로 뺐으면 다시 자동으로 채우지 않음


def seed_writers() -> list[str]:
    """작가가 하나도 없고 키가 있으면: 회사마다 가장 최근 무료 모델 하나씩, auto_pick 개까지."""
    if not P.has_key(PROV):
        return []
    if _q("SELECT 1 FROM essay_writers LIMIT 1"):
        if not M.seeded("essay_writers"):
            M.mark_seeded("essay_writers")
        return []
    if M.seeded("essay_writers"):
        return []
    M.mark_seeded("essay_writers")
    picked, vendors = [], set()
    for m in free_catalog():
        if m["vendor"] in vendors or any(w in m["model_id"] for w in ("vision", "-vl", "guard", "embed", "audio", "image", "coder")):
            continue
        try:
            add_writer(m["key"])
        except WriterError:
            continue
        picked.append(m["key"])
        vendors.add(m["vendor"])
        if len(picked) >= int(wcfg().get("auto_pick") or 4):
            break
    return picked


# ---------------------------------------------------------------- 문체 (모든 작가가 같이 읽음)

def style_block(max_chars: int = 7000) -> str:
    sp = drafts.style_profile("에세이", examples=6)
    common = [r for r in drafts.list_rules(None) if r["status"] == "켜짐" and not r.get("form")]
    rules = sp["rules"] + [r for r in common if r["id"] not in {x["id"] for x in sp["rules"]}]
    out = ["## 병철의 문체 장부 (반드시 따른다)"]
    if rules:
        out += [f"- [{r['category']}] {r['rule']}" for r in rules[:30]]
    else:
        out.append("- (아직 규칙이 없음 — 아래 예시와 기본 지침을 따른다)")
    moves = [n for n in sp["numbers"] if n["direction"] != "비슷"]
    if moves:
        out.append("## 버릇 숫자 (병철이 고친 글 기준)")
        out += [f"- {n['label']}: {n['direction']} (AI 초고 {n['claude']} → 병철 {n['byeong']})" for n in moves[:10]]
    if sp["substitutions"]:
        out.append("## 병철이 자주 바꾼 말 (왼쪽 대신 오른쪽)")
        out += [f"- '{s['from']}' → '{s['to']}'" for s in sp["substitutions"][:15]]
    if sp["examples"]:
        out.append("## 고친 문장 예시 (AI 초고 → 병철)")
        out += [f"- {e['claude'][:160]}\n  → {e['byeong'][:160]}" for e in sp["examples"]]
    notes = [c for c in sp["past_comments"] if c.get("comment")][:8]
    if notes:
        out.append("## 병철이 남긴 메모")
        out += [f"- {('「' + c['quote'][:60] + '」 ') if c.get('quote') else ''}{c['comment'][:160]}" for c in notes]
    try:   # v29.5: 병철이 따로 쓴 단상에서 배운 문체도 함께 (모든 작가가 같은 목소리를 흡수)
        from app.modules.reference import musings
        ms = musings.style_section(max_rules=12, with_numbers=True)
        if ms:
            out.append(ms)
    except Exception:   # noqa: BLE001
        pass
    done = _q("""SELECT v.body, p.title FROM ref_piece_versions v JOIN ref_pieces p ON p.id = v.piece_id
                 WHERE v.author = 'byeong' AND p.form = '에세이' AND p.status = '다 고침' ORDER BY v.updated_at DESC LIMIT 2""")
    if done:
        out.append("## 병철이 다 고친 글 (문체 견본 — 내용은 따라 하지 않는다)")
        out += [f"《{d['title']}》\n{d['body'][:2200]}" for d in done]
    text = "\n".join(out)
    return text[:max_chars]


# ---------------------------------------------------------------- 글감 (원문을 새로 읽음)

def sources_for(combo: dict) -> list[dict]:
    srcs = []
    limit = int(wcfg().get("source_chars") or 9000)
    for it in combo["items"]:
        link = it.get("permalink")
        text, ok = None, False
        if link and "instagram.com" not in link:
            try:
                page = reading.fetch_web_text(link, max_chars=limit)
                text, ok = page.get("text") or "", True
            except store.ReferenceRuleError as e:
                _x("UPDATE essays SET status = '끊김', error = ?, checked_at = datetime('now', 'localtime') WHERE url = ?",
                   (str(e)[:300], link))
        if not ok:
            text = "\n".join(x for x in (it.get("content_desc"), it.get("description"), it.get("caption"))
                             if x and not x.startswith("영어 에세이 ·")) or None   # 공장 글의 꼬리표는 글감이 아님
        if text:
            srcs.append({"title": it.get("title"), "topic": it.get("topic"), "site": it.get("site"), "author": it.get("author"),
                         "link": link, "role": it.get("role"), "text": text, "full": ok})
    return srcs


GUIDE = """너는 병철의 에세이 초고를 쓰는 작가다. 병철은 이 초고를 직접 고쳐 자기 글로 완성한다.
- 한국어 에세이·칼럼 한 편, 2,000~3,000자. 첫 줄은 '제목: …', 빈 줄 뒤에 본문.
- 아래 글감(영어 에세이·작품)을 엮되 요약을 나열하지 않는다. 하나의 물음을 따라 생각을 밀고 가고, 글감은 그 물음을 비추는 장면·근거로 쓴다.
- 원문을 옮기지 않는다: 직접 인용은 한 대목 300자 이하로 두세 번까지, 누구의 어느 글인지 밝힌다. 나머지는 네 말로.
- 글감에 없는 사실·숫자를 지어내지 않는다. 모르면 쓰지 않는다.
- 맨 끝에 '참고한 글:' 아래 글감의 제목과 링크를 한 줄씩.
- 아래 '병철의 문체 장부'를 모두 지킨다. 문체 견본의 내용은 가져오지 말고 말투·호흡만 따른다."""


def build_messages(combo: Optional[dict], srcs: list[dict], style: str, rewrite: Optional[dict] = None,
                   request_note: Optional[str] = None) -> list[dict]:
    parts = []
    if combo:
        parts.append(f"# 글감 묶음: {combo['title']}")
        if combo.get("themes"):
            parts.append("주제: " + ", ".join(t["name"] for t in combo["themes"]))
        if combo.get("synthesis"):
            parts.append("묶음 설명: " + combo["synthesis"])
        if combo.get("angle"):
            parts.append("방향: " + combo["angle"])
    if request_note:
        parts.append(f"병철의 부탁: {request_note}")
    for i, s in enumerate(srcs, 1):
        parts.append(f"\n## 글감 {i} — {s['topic'] or ''} · {s['title'] or ''} ({s['site'] or ''}{', ' + s['author'] if s.get('author') else ''})\n"
                     f"링크: {s['link'] or '(없음)'}\n{'원문' if s['full'] else '저장된 설명'}:\n{s['text']}")
    if rewrite:
        parts.append("\n# 다시 쓰기\n병철이 아래 메모대로 다시 써 달라고 했다. 병철이 직접 고친 판이 있으면 그 고침을 살린다.")
        parts.append(f"## 지난 초고\n{rewrite['ai'][:6000]}")
        if rewrite.get("mine"):
            parts.append(f"## 병철이 고친 판\n{rewrite['mine'][:6000]}")
        if rewrite.get("comments"):
            parts.append("## 병철의 메모\n" + "\n".join(f"- {('「' + c['quote'][:80] + '」 ') if c.get('quote') else ''}{c['comment']}"
                                                   for c in rewrite["comments"]))
    return [{"role": "system", "content": GUIDE + "\n\n" + style}, {"role": "user", "content": "\n".join(parts)}]


def parse_draft(text: str, fallback_title: str) -> tuple[str, str]:
    t = (text or "").strip()
    t = re.sub(r"^```\w*\n|\n```$", "", t)
    m = re.match(r"^\s*(?:#+\s*)?(?:제목\s*[:：]\s*)?(.+?)\s*\n", t)
    title = fallback_title
    if m and len(m.group(1)) <= 80:
        title = m.group(1).strip().strip("*# ")
        t = t[m.end():].strip()
    return title or fallback_title, t


# ---------------------------------------------------------------- 쓰기

def ready(w: dict) -> bool:
    """지금 이 작가를 부를 수 있나 (키·Ollama 켜짐·잠시 쉬는 중 아님)."""
    prov, mid = M.split_key(w["key"])
    if M.cooling(mid):
        return False
    if prov == PROV:
        return P.has_key(PROV)
    return FL.usable(prov)[0] if FL.is_channel(prov) else False


def _local(w: dict) -> bool:
    return FL.is_local(M.split_key(w["key"])[0])


def pick(exclude: set) -> Optional[dict]:
    """가장 덜 쓴 작가부터. 노트북 Ollama 는 늘 맨 뒤(무료 API 가 모두 막혔을 때만)."""
    cands = [w for w in writers(include_off=False) if w["key"] not in exclude and ready(w)]
    cands.sort(key=lambda w: (_local(w), w["drafts"], w["last_at"] or "", w["sort"]))
    return cands[0] if cands else None


def budget_for(w: dict) -> dict:
    prov = M.split_key(w["key"])[0]
    if prov == PROV:
        return {"source_chars": int(wcfg().get("source_chars") or 9000), "style_chars": 7000,
                "max_tokens": int(wcfg().get("max_tokens") or 6000)}
    return FL.budget(prov)


def _call(w: dict, messages: list[dict], b: dict) -> dict:
    prov, mid = M.split_key(w["key"])
    if prov != PROV:
        return FL.chat(prov, mid, messages, b["max_tokens"])
    over = {"provider": {"data_collection": "allow" if wcfg().get("allow_data_collection", True) else "deny",
                         "require_parameters": False}}
    return P.stream(prov, mid, messages, None, max_tokens=b["max_tokens"], timeout_s=300, body_override=over)


def _trim(srcs: list[dict], n: int) -> list[dict]:
    return [{**s, "text": (s["text"] or "")[:n]} for s in srcs]


def write(task: dict, used: set, tries: int = 5) -> dict:
    """task = {"kind": 다시 쓰기/요청/새 조합, "combo_id", "piece_id", "prefer"} → 초고 한 편."""
    combo = themes.get_combo(task["combo_id"]) if task.get("combo_id") else None
    srcs = sources_for(combo) if combo else []
    if combo and len([s for s in srcs if s["full"]]) < 1 and len(srcs) < 2:
        raise WriterError(f"조합 #{combo['id']} 의 글감을 읽지 못했습니다 (링크가 끊겼을 수 있음).")
    rewrite = None
    if task["kind"] == "다시 쓰기":
        g = drafts.get_piece(task["piece_id"], with_compare=False)
        vs = g["version_list"]
        ai = next((v for v in reversed(vs) if v["author"] != "byeong"), None)
        mine = next((v for v in reversed(vs) if v["author"] == "byeong" and (not ai or v["n"] > ai["n"])), None)
        rewrite = {"ai": ai["body"] if ai else "", "mine": mine["body"] if mine else None,
                   "comments": [c for c in g["comment_list"] if c["status"] == "열림"]}
    styles: dict[int, str] = {}
    errors = []
    order = []
    if task.get("prefer"):
        pw = next((w for w in writers(include_off=False) if w["who"] == task["prefer"]), None)
        if pw and pw["key"] not in used and ready(pw):
            order.append(pw)
    for _ in range(tries):
        w = order.pop(0) if order else pick(used | {e["key"] for e in errors})
        if not w:
            break
        t0 = time.monotonic()
        b = budget_for(w)
        if b["style_chars"] not in styles:
            styles[b["style_chars"]] = style_block(b["style_chars"])
        messages = build_messages(combo, _trim(srcs, b["source_chars"]), styles[b["style_chars"]], rewrite, task.get("note"))
        try:
            r = _call(w, messages, b)
            title, body = parse_draft(FL.clean(r.get("text") or ""), (combo or {}).get("title") or "초고")
            if len(body) < 600:
                raise WriterError(f"답이 너무 짧습니다 ({len(body)}자)")
        except (P.ProviderError, WriterError) as e:
            mid = M.split_key(w["key"])[1]
            sw = P.switch_reason(getattr(e, "status", None), str(e))
            if sw:                                        # 429·바쁨 등 → 그 모델을 잠시 쉬게 (오늘 다른 초고에서도 건너뜀)
                M.cool(mid, sw[1], sw[0])
            elif getattr(e, "status", None) == 413:      # 한 번에 건네는 양이 그 통로 무료 한도보다 큼
                M.cool(mid, 6 * 3600, "요청이 너무 큼")
            _x("UPDATE essay_writers SET fails = fails + 1, last_error = ? WHERE key = ?", (str(e)[:300], w["key"]))
            if P.is_app_only(str(e)):   # 특정 앱 전용 무료 모델 → 작가에서 끄고 다시 고르지 않음 (v22)
                M.mark_app_only(M.split_key(w["key"])[1])
                _x("UPDATE essay_writers SET enabled = 0 WHERE key = ?", (w["key"],))
            errors.append({"key": w["key"], "error": str(e)})
            continue
        note = (f"{w['label']} (무료{' · 노트북' if _local(w) else ''}) · 글감 {len(srcs)}편(원문 {sum(1 for s in srcs if s['full'])}) · "
                f"{round(time.monotonic() - t0)}초 · 토큰 {((r.get('usage') or {}).get('prompt_tokens') or 0)}→"
                f"{((r.get('usage') or {}).get('completion_tokens') or 0)}")
        saved = drafts.save_claude_version(body, "에세이", title, combo_id=task.get("combo_id"), piece_id=task.get("piece_id"),
                                           note=note, author=w["who"])
        _x("UPDATE essay_writers SET drafts = drafts + 1, last_at = datetime('now', 'localtime'), last_error = NULL WHERE key = ?",
           (w["key"],))
        used.add(w["key"])
        return {"ok": True, "kind": task["kind"], "piece_id": saved["id"], "title": saved["title"], "writer": w["label"],
                "who": w["who"], "errors": errors}
    raise WriterError("쓸 수 있는 무료 모델이 없었습니다: " + "; ".join(f"{e['key']}: {e['error'][:120]}" for e in errors) if errors
                      else "지금 부를 수 있는 무료 작가가 없습니다 — 키가 있는 통로가 없거나 모두 잠시 막힘 "
                           "(config/무료_LLM_설정방법.txt, '초고 작가'에서 확인).")


def todo(n: int) -> list[dict]:
    tasks: list[dict] = []
    for p in _q("SELECT id, combo_id FROM ref_pieces WHERE rewrite_requested = 1 AND form = '에세이' ORDER BY id"):
        last_ai = _q("SELECT author FROM ref_piece_versions WHERE piece_id = ? AND author != 'byeong' ORDER BY n DESC LIMIT 1", (p["id"],))
        tasks.append({"kind": "다시 쓰기", "piece_id": p["id"], "combo_id": p["combo_id"],
                      "prefer": last_ai[0]["author"] if last_ai and last_ai[0]["author"].startswith("ai:") else None})
    for p in _q("SELECT id, combo_id, request_note FROM ref_pieces WHERE status = '요청' AND form = '에세이' ORDER BY id"):
        tasks.append({"kind": "요청", "piece_id": p["id"], "combo_id": p["combo_id"], "note": p["request_note"]})
    if len(tasks) < n:
        used = {r["combo_id"] for r in _q("SELECT DISTINCT combo_id FROM ref_pieces WHERE combo_id IS NOT NULL")}
        fresh = [r["id"] for r in _q("SELECT id FROM ref_combos WHERE created_by = ? AND status != '보관' ORDER BY id", (essays.jev_who(),))
                 if r["id"] not in used]
        if len(fresh) < n - len(tasks):
            essays.make_combos(limit=n)
            fresh = [r["id"] for r in _q("SELECT id FROM ref_combos WHERE created_by = ? AND status != '보관' ORDER BY id",
                                         (essays.jev_who(),)) if r["id"] not in used]
        tasks += [{"kind": "새 조합", "combo_id": c} for c in fresh]
    return tasks[:n]


def run(n: Optional[int] = None) -> dict:
    n = int(n or essays.config().get("drafts_per_day") or 2)
    FL.sync_writers()
    seed_writers()
    if not any(ready(w) for w in writers(include_off=False)):
        raise WriterError("부를 수 있는 무료 작가가 없습니다 — .env 에 GEMINI_API_KEY·MISTRAL_API_KEY·GROQ_API_KEY 중 하나, "
                          "또는 노트북에 Ollama (config/무료_LLM_설정방법.txt). OpenRouter 키도 됩니다.")
    used: set = set()
    done, errors = [], []
    for t in todo(n):
        try:
            done.append(write(t, used))
        except (WriterError, store.ReferenceRuleError, drafts.DraftError) as e:
            errors.append({"task": t, "error": str(e)})
    essays.log_run("초고", not errors, {"done": done, "errors": errors})
    return {"done": done, "errors": errors}
