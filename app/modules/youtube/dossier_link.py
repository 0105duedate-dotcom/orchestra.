"""유튜브 영상 → 기업 심층 분석 (v41, 병철 2026-10-25 '영상을 요약해서 길게 보지 않아도 핵심을 파악하고, 그 내용을 투자의견에 연결 —
심층분석서에 녹여지도록, 녹여지더라도 영상에 요약글은 기록되게').

전에는 심층 분석에 영상 화면의 '장표'(charts.for_dossier)만 들어갔다. 이제 영상 자체 — 요약·주장·숫자·금융 렌즈(투자 논리 사슬·
회사별 역할·확인할 지표) — 를 회사별로 모아 넘긴다. 영상 요약은 yt_notes 에 그대로 남고, 여기서는 읽기만 한다.
쓰는 곳: finance.dossier.facts()['youtube_videos'](Claude 가 '유튜브 영상의 논리와 투자 연결' 칸을 쓸 때) · dossier.plan(새 영상이 나온 회사 → trigger '영상')
        · 화면 ⑧ 심층 분석 '유튜브 영상 — 이 회사' 칸 (GET /api/youtube/dossier-videos/{ticker}).
어떤 영상이 '이 회사 영상'인가: Gemini 요약의 tickers 에 있거나, 금융 렌즈의 companies 에 그 티커가 있음.
"""
from __future__ import annotations

import json
from typing import Optional

from app.modules.youtube import store as S


def _norm(t: str) -> str:
    from app.modules.finance.store import norm_ticker
    return norm_ticker(t)


def _fin_lens(nid: int) -> Optional[dict]:
    rows = S._q("SELECT layers, updated_at FROM yt_lenses WHERE note_id = ? AND area = '금융' AND state = '완료'", (nid,))
    if not rows:
        return None
    try:
        layers = json.loads(rows[0]["layers"] or "[]")
    except ValueError:
        return None
    if not layers:
        return None
    b = layers[0].get("body") or {}
    deeper = [{"depth": x.get("depth"), "focus": x.get("focus"), "big_picture": (x.get("body") or {}).get("big_picture")} for x in layers[1:]]
    return {"body": b, "model": layers[0].get("model"), "deeper": deeper}


def _at(vid: str, t) -> Optional[str]:
    s = S._secs_of(t)
    return f"https://www.youtube.com/watch?v={vid}&t={int(s)}s" if s is not None else None


def videos(ticker: str, limit: int = 15, since: Optional[str] = None) -> list[dict]:
    """이 회사가 나오는 요약 끝난 영상 (최근 것부터)."""
    tk = _norm(ticker)
    out = []
    rows = S._q("SELECT id, video_id, title, title_ko, channel, one_line, summary, data, done_at, model, via, duration_min FROM yt_notes "
                "WHERE state = '완료' AND (data LIKE ? OR id IN (SELECT note_id FROM yt_lenses WHERE area = '금융' AND layers LIKE ?)) "
                "ORDER BY COALESCE(json_extract(data, '$.published'), done_at) DESC LIMIT 200",
                (f'%"{tk}"%', f'%"{tk}"%'))
    for r in rows:
        d = json.loads(r["data"] or "{}")
        lens = _fin_lens(r["id"])
        lb = (lens or {}).get("body") or {}
        comp = [c for c in (lb.get("companies") or []) if isinstance(c, dict) and _norm(str(c.get("ticker") or "")) == tk]
        if tk not in [_norm(str(x)) for x in d.get("tickers") or []] and not comp:
            continue
        pub = d.get("published")
        if since and (pub or r["done_at"] or "") < since:
            continue
        claims = [{"claim": c.get("claim"), "evidence": c.get("evidence"), "kind": c.get("kind"), "t": c.get("t"), "url": _at(r["video_id"], c.get("t"))}
                  for c in (d.get("claims") or []) if isinstance(c, dict)][:10]
        nums = [{"what": n.get("what"), "value": n.get("value"), "when": n.get("when"), "t": n.get("t")}
                for n in (d.get("numbers") or []) if isinstance(n, dict)][:10]
        out.append({
            "note_id": r["id"], "title": r["title_ko"] or r["title"], "channel": r["channel"], "speaker": d.get("speaker"),
            "published": pub, "summarized_at": r["done_at"], "minutes": r["duration_min"],
            "url": f"https://www.youtube.com/watch?v={r['video_id']}", "how": "자막" if r["via"] == "자막" else "영상",
            "one_line": r["one_line"], "summary": r["summary"], "claims": claims, "numbers": nums, "caution": d.get("caution"),
            "about_this": comp,     # 금융 렌즈가 이 회사를 어떻게 봤나 (role · stance · check)
            "lens": ({"thesis": lb.get("thesis"), "chain": lb.get("chain"), "second_order": lb.get("second_order"),
                      "counter": lb.get("counter"), "checkpoints": lb.get("checkpoints"), "big_picture": lb.get("big_picture"),
                      "model": lens.get("model"), "deeper": lens.get("deeper")} if lens else None),
        })
        if len(out) >= limit:
            break
    return out


def brief(v: dict) -> dict:
    """dossier_facts 용 (조금 짧게)."""
    lens = v.get("lens") or {}
    return {k: v[k] for k in ("note_id", "title", "channel", "speaker", "published", "url", "how", "one_line", "summary", "caution", "about_this")} | {
        "claims": v["claims"][:6], "numbers": v["numbers"][:6],
        "lens_thesis": lens.get("thesis"), "lens_chain": lens.get("chain"), "lens_counter": lens.get("counter"),
        "lens_checkpoints": lens.get("checkpoints")}


def note_ids(ticker: str, limit: int = 12) -> list[int]:
    """이 회사가 요약(tickers)에 나온 영상 번호 (새것부터) — 금융 렌즈가 아직 없어도."""
    tk = _norm(ticker)
    rows = S._q("SELECT id, data FROM yt_notes WHERE state = '완료' AND data LIKE ? "
                "ORDER BY COALESCE(json_extract(data, '$.published'), done_at) DESC LIMIT 60", (f'%"{tk}"%',))
    out = []
    for r in rows:
        try:
            d = json.loads(r["data"] or "{}")
        except ValueError:
            continue
        if tk in [_norm(str(x)) for x in d.get("tickers") or []]:
            out.append(r["id"])
        if len(out) >= limit:
            break
    return out


def prepare(ticker: str, budget_s: float = 120, max_n: int = 2) -> dict:
    """v51.1 (병철 '기업분석 레포트에 자료 기입할 때 원활하도록'): 이 회사 영상의 금융 렌즈가 없거나 대기면 그 자리에서 돌림 (새 영상부터)."""
    from app.modules.youtube import lenses as YL
    return YL.run_now(note_ids(ticker), "금융", budget_s=budget_s, make=True, max_n=max_n)


def prepare_background(tickers: list[str]) -> None:
    """다음 판을 쓸 회사들의 렌즈를 뒤에서 미리 (dossier.plan 이 부름). 한 번에 하나의 스레드만."""
    import threading
    global _prep_thread
    if _prep_thread and _prep_thread.is_alive():
        return
    def run():
        for t in tickers[:8]:
            try:
                prepare(t, budget_s=600, max_n=4)
            except Exception:   # noqa: BLE001
                continue
    _prep_thread = threading.Thread(target=run, daemon=True, name="dossier-lens-prep")
    _prep_thread.start()


_prep_thread = None


def newest(ticker: str) -> Optional[str]:
    """이 회사 영상 가운데 가장 늦게 요약된 때."""
    vs = videos(ticker, limit=1)
    return max((x["summarized_at"] or "" for x in vs), default=None) if vs else None


RULE = ("유튜브 영상은 그 채널·사람의 주장이다. 요약·주장을 옮길 때는 채널·날짜·시각 링크를 출처로 달고, 숫자는 공시·원자료로 확인한 뒤에 쓴다. "
        "영상이 무엇을 말했나(핵심 논리) → 이 회사에 어떻게 닿나(about_this·lens_chain) → 심층 분석의 숫자·애널리스트 견해와 맞나 어긋나나 → "
        "그렇다면 무엇을 확인해야 하나(lens_checkpoints) 순서로. 사라·팔라는 쓰지 않는다. how='자막' 영상은 화면을 보지 않고 자막으로 정리한 것.")
