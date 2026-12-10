"""근거 파이프라인 통합 Dry-run (v59 Step 5, 2026-12-01).

모든 근거 수집기를 '가짜 소스'로 한 번씩 돌린다 — 실제 인터넷·Gemini·Vertex·유료 키는 한 번도 부르지 않는다.
  ① IB 공개 피드(ib.public)  ② IB 인용 레이더(ib.quote)  ③ inbox 리포트·장표 판독(ib.inbox)
  ④ 다시 돌리기(retry_queue)  ⑤ 유튜브 요약 → 근거 카드(youtube.evidence)
그리고 일부러 소스 하나를 고장 내(--fail) 나머지가 끝까지 돌고 health_log 에 그 실패가 남는지 확인한다.

혼자 돌리기 (실제 data/orchestra.db 는 건드리지 않음 — 임시 폴더에 새 DB):
    .venv\\Scripts\\python.exe scripts\\evidence_dryrun.py               (기본: 공개 피드 하나를 고장)
    .venv\\Scripts\\python.exe scripts\\evidence_dryrun.py --fail ib.inbox
고장 낼 수 있는 것: ib.public · ib.quote · ib.inbox · youtube.evidence · branch(공개 피드 갈래 통째) · none
pytest 에서는 tests/test_evidence_dryrun.py 가 run() 을 직접 부른다.
"""
from __future__ import annotations

import argparse
import contextlib
import json
import os
import socket
import sys
import tempfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
FAIL_CHOICES = ("ib.public", "ib.quote", "ib.inbox", "youtube.evidence", "branch", "none")

# ---------------------------------------------------------------- 가짜 소스
RSS_OK = b"""<?xml version="1.0"?><rss version="2.0"><channel><title>t</title>
<item><title>Goldman Sachs: AI capex cycle still has room to run</title><link>https://dryrun.example/gs/ai-capex</link>
<description>We expect hyperscaler spending to keep growing. Nvidia (NVDA) remains the main beneficiary.</description>
<pubDate>Tue, 01 Dec 2026 03:00:00 GMT</pubDate></item></channel></rss>"""

NEWS_OK = b"""<?xml version="1.0"?><rss version="2.0"><channel>
<item><title>Morgan Stanley raises Nvidia (NVDA) price target to $250 from $220 - Investing.com</title>
<link>https://dryrun.example/news/1</link><source url="https://investing.com">Investing.com</source><pubDate>Tue, 01 Dec 2026 01:00:00 GMT</pubDate></item>
<item><title>JPMorgan downgrades Nvidia (NVDA) to underweight, sees downside - Reuters</title>
<link>https://dryrun.example/news/2</link><source url="https://reuters.com">Reuters</source><pubDate>Tue, 01 Dec 2026 02:00:00 GMT</pubDate></item>
</channel></rss>"""

DOC_OK = {"doc_type": "ib_report", "source_name": "Dryrun Securities", "published": "2026-11-28",
          "cards": [{"claim": "엔비디아 데이터센터 매출이 2027년 40% 늘 것", "tickers": ["NVDA"], "metrics": {"성장률": "40%"},
                     "stance": "bull", "confidence": 0.7, "excerpt": "DC revenue +40%"}]}

YT_SUMMARY = {"one_line": "엔비디아 실적 기대", "summary": "엔비디아 데이터센터 매출이 늘 것이라는 영상.",
              "claims": [{"claim": "NVDA 데이터센터 매출이 다음 분기 30% 성장할 것", "evidence": "회사 가이던스", "kind": "전망", "t": "1:00"},
                         {"claim": "금리 인하가 늦어지면 NVDA 하락 위험", "evidence": "근거 없음", "kind": "의견", "t": "2:00"}],
              "numbers": [{"what": "데이터센터 매출 성장", "value": "30%", "t": "1:00"}], "tickers": ["NVDA"],
              "published": "2026-12-01"}

FEEDS = [{"name": "Dryrun GS Insights", "kind": "rss", "url": "https://dryrun.example/feed/ok.rss"},
         {"name": "Dryrun Broken Feed", "kind": "rss", "url": "https://dryrun.example/feed/broken.rss"}]
QUERIES = ["dryrun ok query", "dryrun broken query"]


class DryrunNetworkBlocked(RuntimeError):
    pass


def _no_network(*a, **k):
    raise DryrunNetworkBlocked("dry-run: 실제 네트워크 호출 금지")


def _no_money(*a, **k):
    raise DryrunNetworkBlocked("dry-run: 돈 드는 호출(Gemini·Vertex·유료 키) 금지")


def _health_rows(after_id: int) -> list[dict]:
    from app.modules.evidence import store as E
    conn = E._conn()
    try:
        return [dict(r) for r in conn.execute("SELECT id, source, level, reason FROM health_log WHERE id > ? ORDER BY id", (after_id,))]
    finally:
        conn.close()


def _last_health_id() -> int:
    from app.modules.evidence import store as E
    conn = E._conn()
    try:
        return conn.execute("SELECT COALESCE(MAX(id), 0) FROM health_log").fetchone()[0]
    finally:
        conn.close()


# ---------------------------------------------------------------- 본체

def run(workdir: Path, fail: str = "ib.public") -> dict:
    """가짜 소스로 전체 수집을 한 번 → 보고서 dict. report['ok'] 가 True 면 통과.
    현재 app.core.db.DB_PATH 의 DB 에 쓴다 (부르는 쪽이 임시 DB 로 돌려 둘 것)."""
    if fail not in FAIL_CHOICES:
        raise ValueError(f"fail 은 {FAIL_CHOICES} 중 하나")
    from app.core import db
    from app.modules.chat import vertex as V
    from app.modules.evidence import ib_collect as IB
    from app.modules.evidence import store as E
    from app.modules.youtube import evidence_link as EL
    from app.modules.youtube import store as S

    if Path(db.DB_PATH).resolve() == (ROOT / "data" / "orchestra.db").resolve():
        raise RuntimeError("dry-run 은 실제 data/orchestra.db 에 쓰지 않는다 — ORCHESTRA_DB 를 임시 파일로")

    workdir = Path(workdir)
    inbox = workdir / "inbox" / "ib_reports"
    inbox.mkdir(parents=True, exist_ok=True)
    (inbox / "report_ok.pdf").write_bytes(b"%PDF-1.4 dryrun ok report")
    (inbox / "report_broken.pdf").write_bytes(b"%PDF-1.4 dryrun broken report")

    def fake_fetch(url: str) -> bytes:
        if "news.google.com" in url:
            if "broken" in url and fail == "ib.quote":
                raise TimeoutError("dry-run: 일부러 고장 낸 인용 검색어")
            return NEWS_OK
        if "dryrun.example/feed/" in url:
            if "broken" in url and fail == "ib.public":
                raise ConnectionError("dry-run: 일부러 고장 낸 공개 피드 (503)")
            return RSS_OK
        raise DryrunNetworkBlocked(f"dry-run: 모르는 주소 {url[:80]}")

    def fake_read(data: bytes, mime: str, name: str):
        if "broken" in name and fail == "ib.inbox":
            raise RuntimeError("dry-run: 일부러 고장 낸 리포트 판독 (Gemini 통로 모두 막힘 흉내)")
        return dict(DOC_OK, cards=[dict(c, claim=f"{c['claim']} ({name})") for c in DOC_OK["cards"]]), "free"

    real_extract = EL.extract

    def fake_extract(d, use_llm=True):
        if fail == "youtube.evidence":
            raise RuntimeError("dry-run: 일부러 고장 낸 유튜브 카드 뽑기")
        return real_extract(d, use_llm=False)

    def broken_branch(*a, **k):
        raise RuntimeError("dry-run: 공개 피드 갈래 통째로 고장")

    cfg = {"public_feeds": FEEDS, "quote_radar": {"enabled": True, "queries": QUERIES, "per_query": 10},
           "ib_names": IB.config().get("ib_names") or {}, "company_tickers": IB.config().get("company_tickers") or {}}

    start_id = _last_health_id()
    steps: dict = {}
    with contextlib.ExitStack() as st:
        P = lambda *a, **k: st.enter_context(mock.patch.object(*a, **k))   # noqa: E731
        st.enter_context(mock.patch.dict(os.environ, {"ORCHESTRA_IB_QUOTE_LLM": "0", "ORCHESTRA_YT_EVIDENCE_LLM": "0",
                                                      "IB_INBOX_LANES": "free",
                                                      "TG_COLLECT": "0"}))   # v75: 텔레그램 채널 갈래는 tests/test_tg_channels.py 가 따로 확인
        # 안전망: 어디서든 실제 인터넷·돈 드는 호출을 하면 바로 실패
        P(socket.socket, "connect", _no_network)
        P(socket, "create_connection", _no_network)
        P(V, "generate", _no_money)
        P(S, "_post", _no_money)
        # 가짜 소스
        P(IB, "_fetch", fake_fetch)
        # v70 신선도 게이트: 가짜 기사 날짜(2026-12-01)에 맞춘 시계 — 실제 날짜가 흘러도 dry-run 이 '옛 글'로 버리지 않게
        P(IB, "_clock", lambda: __import__("datetime").datetime(2026, 12, 1, 18, 0))
        P(IB, "config", lambda: cfg)
        P(IB, "INBOX_DIR", inbox)
        P(IB, "read_document", fake_read)
        P(EL, "extract", fake_extract)
        P(S, "_MIGRATED", False)
        if fail == "branch":
            P(IB, "run_public", broken_branch)

        # ①②③ IB 세 갈래 + 다시 돌리기 — 실제 정기 수집과 같은 run_all
        try:
            steps["ib_run_all"] = IB.run_all()
        except Exception as e:   # noqa: BLE001 — run_all 자체가 무너지면 실패로 보고
            steps["ib_run_all"] = {"crashed": f"{type(e).__name__}: {e}"}

        # ⑤ 유튜브 요약 → 근거 카드
        try:
            vid = "dryrunvid01"
            nid = S._x("INSERT INTO yt_notes (video_id, url, area, state, channel, data) VALUES (?, ?, '금융', '완료', ?, ?)",
                       (vid, S.watch_url(vid), "Dryrun 채널", json.dumps(YT_SUMMARY, ensure_ascii=False)))
            steps["youtube_evidence"] = EL.save_cards(nid, use_llm=False)
        except Exception as e:   # noqa: BLE001
            steps["youtube_evidence"] = {"crashed": f"{type(e).__name__}: {e}"}

        # ④ 다시 돌리기 — 먼 미래 시각으로 차례를 당겨 한 번 (고장 난 소스는 다시 실패해도 멈추지 않아야)
        try:
            from datetime import datetime
            steps["retries"] = IB.run_retries(now=datetime(2999, 1, 1))
        except Exception as e:   # noqa: BLE001
            steps["retries"] = {"crashed": f"{type(e).__name__}: {e}"}

    rows = _health_rows(start_id)
    by_src: dict = {}
    for r in rows:
        by_src.setdefault(r["source"], {}).setdefault(r["level"], 0)
        by_src[r["source"]][r["level"]] += 1
    stats = E.card_stats()
    want_fail_src = {"ib.public": "ib.public", "ib.quote": "ib.quote", "ib.inbox": "ib.inbox",
                     "youtube.evidence": "youtube.evidence", "branch": "ib.public", "none": None}[fail]

    checks = []

    def check(name: str, ok: bool, why: str = "") -> None:
        checks.append({"check": name, "ok": bool(ok), "why": why})

    check("run_all 이 끝까지 돎", "crashed" not in steps["ib_run_all"] and not steps["ib_run_all"].get("busy"),
          str(steps["ib_run_all"])[:200])
    check("유튜브 카드 단계가 예외 없이 끝남", "crashed" not in steps["youtube_evidence"], str(steps["youtube_evidence"])[:200])
    check("다시 돌리기가 예외 없이 끝남", "crashed" not in steps["retries"], str(steps["retries"])[:200])
    for src in ("ib.public", "ib.quote", "ib.inbox", "youtube.evidence"):
        if src == want_fail_src and fail in ("branch", "youtube.evidence"):   # 그 소스 전체가 고장 — 성공 기록이 없는 게 맞음
            continue
        check(f"{src} 성공 기록(info)", by_src.get(src, {}).get("info", 0) > 0, json.dumps(by_src.get(src, {})))
    if want_fail_src:
        check(f"고장 낸 {want_fail_src} 이 health_log 에 error 로 남음", by_src.get(want_fail_src, {}).get("error", 0) > 0,
              json.dumps(by_src.get(want_fail_src, {})))
    unexpected = [r for r in rows if r["level"] == "error" and r["source"] != want_fail_src]
    check("고장 내지 않은 소스에는 error 없음", not unexpected, "; ".join(f"{r['source']}: {r['reason']}"[:160] for r in unexpected[:5]))
    check("네트워크·돈 드는 호출 없음", not any("dry-run: 실제 네트워크" in (r["reason"] or "") or "돈 드는 호출" in (r["reason"] or "") for r in rows))
    check("다른 소스에서 카드가 만들어짐", stats["total"] > 0, json.dumps(stats.get("by_source", {})))
    ev = E.evidence_for("NVDA")
    check("종목 묶음이 롱·숏으로 나뉨 (NVDA)", ev["total"] > 0 and len(ev["long"]) > 0 and len(ev["short"]) > 0,
          json.dumps(ev["counts"]))
    return {"ok": all(c["ok"] for c in checks), "fail": fail, "checks": checks, "health": by_src,
            "cards": {"total": stats["total"], "by_source": stats["by_source"], "by_stance": stats["by_stance"]},
            "steps": steps}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="근거 파이프라인 통합 dry-run (가짜 소스 · 임시 DB · 네트워크 없음)")
    ap.add_argument("--fail", default="ib.public", choices=FAIL_CHOICES, help="일부러 고장 낼 소스")
    args = ap.parse_args(argv)
    tmp = Path(tempfile.mkdtemp(prefix="orchestra_dryrun_"))
    os.environ["ORCHESTRA_DB"] = str(tmp / "dryrun.db")   # app 을 import 하기 전에
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    rep = run(tmp, args.fail)
    for c in rep["checks"]:
        print(("통과 " if c["ok"] else "실패 ") + c["check"] + ("" if c["ok"] or not c["why"] else f" — {c['why']}"))
    print(f"소스별 기록: {json.dumps(rep['health'], ensure_ascii=False)}")
    print(f"카드: {json.dumps(rep['cards'], ensure_ascii=False)}")
    print("결과: " + ("통과" if rep["ok"] else "실패") + f" (고장 낸 소스: {rep['fail']}) · 임시 폴더 {tmp}")
    return 0 if rep["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
