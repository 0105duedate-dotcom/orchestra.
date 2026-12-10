"""v78 — 뮤즈 채널 muse.links: 링크 받기 → 본문·표·장표 판독(가짜 Gemini) → muse_link 근거 카드 → 게이트·신문 본문 인라인 · 텔레그램 리모컨.
네트워크·유료 API 없이 가짜 fetch · 가짜 Gemini · 임시 DB · 임시 data 폴더로만 돈다."""
import base64
import json
import struct
import sys
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from app.core import db
from app.modules.evidence import store as E
from app.modules.muse import links as M

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

ART = "https://news.example.com/fed-cut"
IMG = "https://news.example.com/img/cpi_chart.png"
LOGO = "https://news.example.com/img/site_logo.png"
REAL_GEMINI = M._gemini


def png(w=800, h=400, pad=7000) -> bytes:
    return b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\x0dIHDR" + struct.pack(">II", w, h) + b"\x08\x02\x00\x00\x00" + b"\x00" * pad


SMALL = png(120, 40, 7000)
HTML = f"""<html><head><title>Fed cut</title><meta property="og:title" content="Fed's Waller backs January cut">
<meta property="og:site_name" content="Example News"><meta property="article:published_time" content="2026-12-10T22:00:00Z"></head>
<body><article>
<p>Federal Reserve Governor Christopher Waller said on Wednesday that a 25 basis point cut in January is likely. Inflation is moving back toward 2% and the labor market is cooling, Waller said.</p>
<p>Nvidia shares rose 3.5% after the remarks while Treasury yields fell to 4.05%. Analysts said the path for rates is now clearer than at any point this year.</p>
<img src="/img/site_logo.png" alt="logo">
<figure><img src="/img/cpi_chart.png" alt="CPI chart" width="800" height="400"><figcaption>US CPI inflation chart</figcaption></figure>
<table><caption>Rate path</caption><tr><th>Month</th><th>Rate</th></tr><tr><td>Dec</td><td>4.25%</td></tr><tr><td>Jan</td><td>4.00%</td></tr></table>
</article></body></html>""".encode("utf-8")


def fake_fetch(fail=()):
    def f(url, timeout=25, limit=M.HTML_MAX):
        if any(x in url for x in fail):
            raise RuntimeError("응답 403 (유료벽·로그인 필요일 수 있음)")
        if url == IMG:
            return url, "image/png", png()
        if url == LOGO:
            return url, "image/png", SMALL
        return url, "text/html; charset=utf-8", HTML
    return f


def fake_gemini(prompt, imgs, what):
    assert "img1" in prompt and len(imgs) == 1   # 로고는 걸러지고 차트 하나만
    return ({"title_ko": "월러 '1월 인하 가능성'", "summary": "연준 월러 이사가 1월 25bp 인하 가능성을 말했다. 엔비디아가 3.5% 올랐다.",
             "stance": "bull", "tickers": ["NVDA", "bad ticker!"], "logic": ["물가 둔화 → 인하"],
             "points": [{"claim": "엔비디아 주가가 3.5% 올랐다", "tickers": ["NVDA"], "stance": "bull"},
                        {"claim": "국채 금리가 3.10% 로 떨어졌다", "stance": "neutral"}],   # 원문에 없는 숫자 → 버림
             "charts": [{"ref": "img1", "is_chart": True, "title": "미국 CPI", "claim": "미국 물가 상승률이 2%대로 내려오고 있다",
                         "note": "미국 CPI 가 석 달째 내려 2%대에 가까워졌다. 금리 인하 기대를 받치는 자료다.", "tickers": [],
                         "chart_table": {"title": "CPI", "headers": ["월", "CPI"], "rows": [["10월", "3.0%"], ["11월", "2.7%"]], "source": "BLS"}},
                        {"ref": "img9", "is_chart": False, "title": "사진"}]}, "vertex")


@pytest.fixture(autouse=True)
def setup(monkeypatch, tmp_path):
    monkeypatch.setattr(db, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(M, "_READY", set())
    from app.core import google_spend as GS
    monkeypatch.setattr(GS, "_READY", False)   # 장부 표 '만들었음' 표시가 다음 테스트의 새 임시 DB 로 새지 않게
    monkeypatch.setattr(M, "_fetch", fake_fetch())
    monkeypatch.setattr(M, "_gemini", fake_gemini)
    for k in ("MUSE_LINKS", "MUSE_MAX", "MUSE_READ", "MUSE_LANES"):
        monkeypatch.delenv(k, raising=False)


def test_submit_normalizes_dedups_and_status():
    r = M.submit(ART + "?utm_source=x", note="1면 감")
    assert r["ok"] and not r["duplicate"] and r["status"] == "pending" and r["url"] == ART
    r2 = M.submit(ART, note="한 번 더")
    assert r2["duplicate"] and r2["id"] == r["id"]
    assert M.get(r["id"])["submitted_by"] == "muse" and "한 번 더" in M.get(r["id"])["note"]
    assert not M.submit("not a url")["ok"]
    assert M.counts() == {"pending": 1, "processing": 0, "done": 0, "failed": 0}


def test_extract_tables_and_images():
    doc = M.parse_html(HTML.decode(), ART)
    assert doc["tables"][0]["headers"] == ["Month", "Rate"] and doc["tables"][0]["rows"][1] == ["Jan", "4.00%"]
    assert [x["url"] for x in doc["images"]] == [IMG]   # logo 는 이름으로 걸러짐
    assert M.img_size(png(640, 320)) == (640, 320)


def test_process_makes_cards_and_saves_chart():
    lid = M.submit(ART)["id"]
    res = M.run()
    assert res["processed"] == 1 and res["ok"] == 1
    row = M.list_links()[0]
    assert row["status"] == "done" and row["title_ko"].startswith("월러") and row["evidence_card_id"]
    assert [p["claim"] for p in row["points"]] == ["엔비디아 주가가 3.5% 올랐다"]
    assert row["tickers"] == ["NVDA"]
    charts = row["charts"]
    img = next(c for c in charts if c["kind"] == "img")
    tbl = next(c for c in charts if c["kind"] == "table")   # 모델이 빠뜨린 HTML 표는 원래 표 그대로
    assert img["table"]["headers"] == ["월", "CPI"] and tbl["table"]["rows"][0] == ["Dec", "4.25%"]
    assert (db.DATA_DIR / "muse_charts" / f"{lid}_img1.png").is_file()
    assert M.chart_file(img["id"]) == (db.DATA_DIR / "muse_charts" / f"{lid}_img1.png").resolve()
    c = E._conn()
    try:
        rows = [dict(r) for r in c.execute("SELECT * FROM evidence_cards WHERE source_type = 'muse_link'").fetchall()]
    finally:
        c.close()
    ch = [r for r in rows if json.loads(r["metrics"]).get("kind") == "chart" and json.loads(r["metrics"]).get("image_path")][0]
    met = json.loads(ch["metrics"])
    assert met["image_path"] == f"data/muse_charts/{lid}_img1.png" and met["curated"] is True and met["chart_table"]["source"] == "BLS"


def test_paywall_fails_isolated_then_manual_fallback(monkeypatch):
    monkeypatch.setattr(M, "_fetch", fake_fetch(fail=("paywall",)))
    bad = M.submit("https://paywall.example.com/a")["id"]
    good = M.submit(ART)["id"]
    res = M.run()
    assert res["processed"] == 2 and res["ok"] == 1 and res["failed"][0]["id"] == bad
    row = M.get(bad)
    assert row["status"] == "failed" and "403" in row["error_message"]
    assert M.get(good)["status"] == "done"
    assert any(r["job"].get("id") == bad for r in E.due_retries(now=datetime.now() + timedelta(days=1), source=M.SRC))
    c = E._conn()
    try:
        assert c.execute("SELECT COUNT(*) FROM health_log WHERE source = 'muse.links' AND level = 'error'").fetchone()[0] >= 1
    finally:
        c.close()
    # 폴백: 본문 글 + 장표 그림을 손으로 붙이면 다시 대기 → 판독
    monkeypatch.setattr(M, "_gemini", lambda p, imgs, w: ({"title_ko": "붙인 기사", "summary": "붙여 넣은 본문으로 정리했다.", "charts": [
        {"ref": "img1", "is_chart": True, "title": "붙인 장표", "claim": "붙인 장표 핵심", "note": "해설 두 줄."}]}, "paid"))
    r = M.attach_manual(bad, "Paywalled article body text " * 20, [{"data": "data:image/png;base64," + base64.b64encode(png()).decode()}])
    assert r["ok"] and r["images"] == 1 and M.get(bad)["status"] == "pending"
    assert M.run()["ok"] == 1
    v = M.list_links(status="done")
    assert any(x["id"] == bad and x["manual"] and x["charts"] for x in v)


def test_gemini_down_falls_back_to_free_digest(monkeypatch):
    from app.modules.evidence import link_drop as LD

    def boom(*a, **k):
        raise RuntimeError("Gemini 통로가 모두 막힘")
    monkeypatch.setattr(M, "_gemini", boom)
    monkeypatch.setattr(LD, "_ask", lambda s, u: ({"title_ko": "무료 정리", "summary": "무료 모델 요약.", "stance": "neutral", "tickers": [], "points": []}, "ai:free"))
    M.submit(ART)
    assert M.run()["ok"] == 1
    x = M.list_links()[0]
    assert x["fallback"] and any(c["kind"] == "table" for c in x["charts"])


def test_gemini_waterfall_respects_switches(monkeypatch):
    """돈 드는 통로: Vertex 는 vertex.generate(안에서 ENABLE_VERTEX·google_spend) · 유료 키는 google_spend.allow('yt_paid') 먼저."""
    from app.modules.chat import vertex as V
    from app.core import google_spend as GS
    calls = []

    def v_gen(*a, **k):
        calls.append(("vertex", k.get("max_tokens")))
        raise RuntimeError("ENABLE_VERTEX 꺼짐")
    monkeypatch.setattr(V, "generate", v_gen)
    monkeypatch.setattr(GS, "allow", lambda kind: (calls.append(("allow", kind)) or (False, "이달 $10 상한")))
    with pytest.raises(RuntimeError) as ei:
        REAL_GEMINI("p", [], "test")
    assert ("vertex", 8192) in calls and ("allow", "yt_paid") in calls and "상한" in str(ei.value)


def test_delete_and_retry():
    lid = M.submit(ART)["id"]
    assert M.retry(lid)["ok"]
    assert M.delete(lid)["ok"] and M.get(lid) is None
    assert not M.delete(lid)["ok"]


def test_api_routes(monkeypatch):
    from fastapi.testclient import TestClient
    from app.main import app
    monkeypatch.setattr(M, "run_background", lambda limit=None: False)   # 테스트에서는 뒤에서 돌리지 않음
    cl = TestClient(app)
    r = cl.post("/api/muse/links", json={"url": ART, "note": "메모"})
    assert r.status_code == 200 and r.json()["status"] == "pending"
    lid = r.json()["id"]
    assert cl.post("/api/muse/links", json={"url": "nope"}).status_code == 400
    g = cl.get("/api/muse/links?status=pending").json()
    assert g["counts"]["pending"] == 1 and g["links"][0]["id"] == lid
    assert cl.get("/api/muse/links?status=bogus").status_code == 400
    ing = cl.post("/api/muse/links/ingest?background=false").json()
    assert ing["ok"] == 1
    lk = cl.get("/api/muse/links").json()["links"][0]
    img = next(c for c in lk["charts"] if c["image"])
    assert cl.get(img["image"]).status_code == 200
    assert cl.delete(f"/api/muse/links/{lid}").status_code == 200
    assert cl.delete(f"/api/muse/links/{lid}").status_code == 404


def test_gate_counts_muse_and_fresh_registration(monkeypatch):
    from app.modules.finance import paper_gate as G
    lid = M.submit(ART)["id"]
    M.run()
    now = datetime.now() + timedelta(hours=1)
    # 카드 수집 시각을 창 밖으로 밀어도, 링크 등록이 창 안이면 신선한 것으로 센다
    c = E._conn()
    with c:
        c.execute("UPDATE evidence_cards SET collected_at = ? WHERE source_type = 'muse_link'", ((now - timedelta(days=5)).strftime(M.TS),))
    c.close()
    checks = G._evidence_checks(now, {**G.DEFAULTS, "min_evidence_cards": 1, "min_chart_or_ib_cards": 1})
    ev = next(x for x in checks if x["key"] == "evidence")
    assert ev["ok"] and ev["have"] >= 1
    assert all(x["ok"] for x in checks if x.get("required"))
    assert "muse_link" in G.CHART_IB_TYPES
    assert M.fresh_card_ids((now - timedelta(hours=24)).strftime(M.TS))
    assert M.window_hours(datetime(2026, 12, 14)) == 72 and M.window_hours(datetime(2026, 12, 15)) == 24
    assert lid


def test_paper_inline_with_muse_badge_and_note(monkeypatch):
    from app.modules.finance import paper_charts as PC
    from app.modules.finance import paper_desk as PD
    M.submit(ART, note="꼭 1면")
    M.run()
    now = datetime.now() + timedelta(minutes=5)
    cc = PD.chart_cards("2000-01-01 00:00:00", now.strftime(M.TS), set(), now=now)
    mu = [x for x in cc if x.get("muse")]
    assert mu and cc[0].get("muse")   # 뮤즈 장표가 맨 앞
    chart = next(x for x in mu if x.get("path"))
    assert not any("image_path" in n or "chart_table" in n or "curated" in n for n in chart["numbers"])
    spec = PC.card_spec(chart)
    assert spec["type"] == "img" and spec["badge"] == "Muse" and spec["table"]["columns"] == ["월", "CPI"]
    assert PC.rule_note(spec).startswith("미국 CPI")   # 판독 때 받은 2~3줄 해설
    # 자리가 꽉 찼어도 뮤즈 장표는 관련 기사 본문으로 (별도 코너 chart_brief 로 밀리지 않음)
    filler = [{"id": f"ev:9{i}", "tickers": [], "numbers": ["x: 1"]} for i in range(5)]
    data = {"chart_cards": filler + mu, "holdings": []}
    story = {"macro": "거시 기사", "lead": {"title": "1면"}}
    boxes = PD.place_boxes(story, data, picks=[{"place": "macro", "id": f"ev:9{i}"} for i in range(3)])
    placed = {i for v in boxes.values() for i in v}
    assert all(x["id"] in placed for x in mu)
    # 신문 재료: 뮤즈 자료 구획 (코너 금지 · 본문에 녹임 · 장표 id)
    items = M.paper_items("2000-01-01 00:00:00", now.strftime(M.TS), now=now)
    assert items and items[0]["charts"]
    txt = "\n".join(PD.brief_lines({"muse": items, "chart_cards": cc}))
    assert "뮤즈 자료" in txt and "[Muse]" in txt and "본문 안에" in txt
    # 화면: 장표 해설 아래 [Muse] 배지
    js = (ROOT / "app" / "static" / "fin_paper.js").read_text(encoding="utf-8")
    assert 's.badge === "Muse"' in js and "/api/muse" in js


def test_ib_run_all_and_runjob_include_muse(monkeypatch):
    from app.modules.cloud import media, runjob
    from app.modules.evidence import ib_collect as IB
    assert runjob.DEFAULT_STEPS.index("muse") < runjob.DEFAULT_STEPS.index("paper")
    monkeypatch.setattr(M, "run", lambda run_id=None, limit=None: {"processed": 2, "ok": 1, "failed": [{"id": 3}]})
    assert runjob.RUNNERS["muse"]() == {"processed": 2, "ok": 1, "failed": 1}
    for n in ("run_retries", "run_public", "run_quotes", "run_inbox", "_run_telegram", "_run_links"):
        monkeypatch.setattr(IB, n, lambda *a, **k: {})
    out = IB.run_all()
    assert out.get("muse", {}).get("processed") == 2
    assert any(s[0] == "muse_charts" for s in media.SOURCES)


def test_health_and_supervisor_commands(monkeypatch):
    import supervisor_ops as OPS
    monkeypatch.setattr(M, "run", lambda *a, **k: {"processed": 1, "ok": 1, "failed": []})
    out = OPS.muse_add(f"{ART} 연준 장표 꼭 --later", by="muse")
    assert "🎙 남김" in out and "다음 정기 수집" in out
    assert M.get(1)["note"] == "연준 장표 꼭" and M.get(1)["via"] == "telegram"
    assert "예:" in OPS.muse_add("주소 없음")
    out2 = OPS.muse_add(ART)
    assert "이미 있음" in out2 and "판독 1/1" in out2
    assert "muse.links — 대기 1" in OPS.muse_list()
    assert "🎙 muse.links" in OPS.health_report(24)
    from fastapi.testclient import TestClient
    from app.main import app
    assert TestClient(app).get("/api/evidence/health").json()["muse_links"]["pending"] == 1


def test_muse_chat_only_allows_muse_commands(tmp_path, monkeypatch):
    import auto_supervisor as SUP
    monkeypatch.setattr(SUP, "log", lambda *a, **k: None)
    tg = SUP.Telegram("t", "111")
    up = lambda cid, t: {"message": {"chat": {"id": cid}, "text": t}}   # noqa: E731
    assert tg.origin(up(111, "/code x"), muse_chat="222") == ("admin", "/code x")
    assert tg.origin(up(222, "/muse u"), muse_chat="222") == ("muse", "/muse u")
    assert tg.origin(up(333, "/muse u"), muse_chat="222") == (None, None)
    assert tg.origin(up(222, "/muse u"), muse_chat="") == (None, None)   # 변수가 없으면 뮤즈 대화방도 없음
    assert SUP.muse_command("/muse https://a.b") == "/muse" and SUP.muse_command("/muse_list@bot") == "/muse_list"
    assert SUP.muse_command("/code 지워") is None and SUP.muse_command("/news") is None
    # handle_muse: 시스템 명령은 거절, 관리자 handle 은 부르지 않음
    monkeypatch.setattr(SUP, "TASKS_FILE", tmp_path / "build_tasks.json")
    monkeypatch.setattr(SUP, "STATE_FILE", tmp_path / "build_state.json")
    (tmp_path / "build_tasks.json").write_text(json.dumps({"tasks": []}), encoding="utf-8")
    s = SUP.Supervisor(None)
    sent = []
    s.tg = type("T", (), {"send_to": lambda self, c, m: sent.append((c, m))})()
    monkeypatch.setattr(s, "handle", lambda t: pytest.fail("관리자 명령으로 넘어가면 안 됨"))
    assert s.handle_muse("/code rm -rf", chat="222") is None
    assert "만 쓸 수 있습니다" in sent[-1][1] and sent[-1][0] == "222"
    src = (ROOT / "scripts" / "auto_supervisor.py").read_text(encoding="utf-8")
    assert 'cmd == "/muse"' in src and 'cmd == "/muse_list"' in src and "MUSE_TELEGRAM_CHAT_ID" in src
