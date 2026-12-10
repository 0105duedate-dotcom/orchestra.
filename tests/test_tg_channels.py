"""v75 — 공개 금융 텔레그램 채널(telegram.channels) 수집 → 4분류 거르기 → 장표 판독 → 근거 카드 → 신문 · /health · /tg_* 명령.
네트워크·유료 API 없이 가짜 t.me/s 페이지 · 가짜 Gemini 응답 · 임시 DB · 임시 설정 파일로만 돈다."""
import json
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

import pytest

from app.core import db
from app.modules.evidence import ib_collect as IB
from app.modules.evidence import store as E
from app.modules.evidence import tg_channels as TG

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

NOW = datetime(2026, 12, 8, 9, 0)      # 화요일 09:00 (한국) → 창 24시간 = 12-07 09:00 부터
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 64


def post_html(ch, mid, iso, text="", photo=None, forwarded=False):
    fw = '<div class="tgme_widget_message_forwarded_from">Forwarded from X</div>' if forwarded else ""
    ph = (f'<a class="tgme_widget_message_photo_wrap 1 2" href="https://t.me/{ch}/{mid}" '
          f"style=\"width:100px;background-image:url('{photo}')\"></a>") if photo else ""
    tx = f'<div class="tgme_widget_message_text js-message_text" dir="auto">{text}</div>' if text else ""
    return (f'<div class="tgme_widget_message_wrap js-widget_message_wrap"><div class="tgme_widget_message text_not_supported_wrap js-widget_message" '
            f'data-post="{ch}/{mid}" data-view="x">{fw}{ph}{tx}<div class="tgme_widget_message_footer">'
            f'<span class="tgme_widget_message_views">1.2K</span><a class="tgme_widget_message_date" href="https://t.me/{ch}/{mid}">'
            f'<time datetime="{iso}" class="time">09:00</time></a></div></div></div>')


def page(ch, posts, title="마켓 인사이트"):
    return (f'<html><head><meta property="og:title" content="{title}"></head><body>' + "".join(posts) + "</body></html>").encode("utf-8")


CH = "mkt_insight"
PAGE = page(CH, [
    post_html(CH, 100, "2026-12-06T20:00:00+00:00", "어제 글 (창 밖) 미국 CPI 3.1% 기록"),                       # KST 12-07 05:00 → 창 밖
    post_html(CH, 101, "2026-12-07T03:00:00+00:00",
              "엔비디아(NVDA) 실적 전망: 데이터센터 수요 때문에 매출이 40% 늘 것으로 예상. 따라서 마진 우려는 과도하다는 판단."),  # 분석
    post_html(CH, 102, "2026-12-07T04:00:00+00:00", "🔥 무료 리딩방 오픈! 가입 문의는 오픈채팅으로"),                 # 홍보
    post_html(CH, 103, "2026-12-07T05:00:00+00:00", "좋은 아침입니다"),                                            # 잡담 → 홍보
    post_html(CH, 104, "2026-12-07T06:00:00+00:00", "미국 11월 CPI 2.9% 발표 (예상 3.0%)", photo="https://cdn4.telesco.pe/file/abc.jpg"),  # 사실 + 장표
])


@pytest.fixture(autouse=True)
def setup(monkeypatch, tmp_path):
    monkeypatch.setattr(TG, "CONFIG_PATH", tmp_path / "config" / "telegram_channels.json")
    monkeypatch.setattr(IB, "INBOX_DIR", tmp_path / "inbox" / "ib_reports")
    monkeypatch.setattr(TG, "_clock", lambda: NOW)
    monkeypatch.delenv("TELEGRAM_PUBLIC_CHANNELS", raising=False)
    for k in ("TG_CHART_LANES", "TG_CHART_MAX", "TG_CHART_READ", "TG_COLLECT", "ENABLE_VERTEX"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(TG, "_READY", set())


def fake_fetch(pages, fail=()):
    def f(url, timeout=25):
        for c in fail:
            if c in url:
                raise OSError(f"막힘 {c}")
        if "telesco.pe" in url:
            return PNG
        for k, v in pages.items():
            if url.endswith(f"/s/{k}") or f"/s/{k}?" in url:
                return v
        raise OSError("모르는 주소 " + url)
    return f


CHART_BODY = {"is_chart": True, "title": "미국 CPI 추이", "as_of": "2026-11-30", "origin": "BLS",
              "claim": "미국 물가 상승률이 3%대에서 2.9%로 내려와 둔화 흐름", "tickers": [], "stance": "bull", "confidence": 0.7,
              "metrics": {"CPI": "2.9%", "예상": "3.0%"},
              "chart_table": {"columns": ["월", "CPI"], "rows": [["9월", "3.1%"], ["10월", "3.0%"], ["11월", "2.9%"]]}, "excerpt": "CPI YoY"}


def reader(calls):
    def f(data, mime, name, prompt=None, what=None, lanes=None, **kw):
        calls.append({"mime": mime, "lanes": lanes, "what": what})
        return dict(CHART_BODY), "vertex"
    return f


# ---------------------------------------------------------------- 채널 목록 · 명령

def test_normalize_forms():
    assert TG.normalize("@mkt_insight") == "mkt_insight"
    assert TG.normalize("https://t.me/s/mkt_insight") == "mkt_insight"
    assert TG.normalize("t.me/mkt_insight/123") == "mkt_insight"
    assert TG.normalize("https://t.me/+AbCdEf") is None and TG.normalize("t.me/joinchat/xyz") is None
    assert TG.normalize("ab") is None and TG.normalize("") is None


def test_add_remove_list_and_env(monkeypatch):
    assert TG.add_channel("https://t.me/mkt_insight")["created"]
    assert TG.add_channel("@MKT_insight")["created"] is False                        # 대소문자 무시, 한 줄
    monkeypatch.setenv("TELEGRAM_PUBLIC_CHANNELS", "envchan1, https://t.me/s/envchan1")
    names = [c["username"] for c in TG.list_channels()]
    assert names == ["mkt_insight", "envchan1"]
    assert not TG.remove_channel("envchan1")["ok"]                                   # .env 채널은 여기서 못 뺌
    assert TG.remove_channel("mkt_insight")["ok"]
    assert TG.channels() == ["envchan1"]
    saved = json.loads(TG.CONFIG_PATH.read_text(encoding="utf-8"))
    assert saved["channels"] == [] and "_설명" in saved


def test_supervisor_tg_commands():
    import supervisor_ops as OPS
    assert "@" in OPS.tg_add("") or "예:" in OPS.tg_add("")
    out = OPS.tg_add("t.me/mkt_insight 마켓 인사이트")
    assert "✅ @mkt_insight" in out and "https://t.me/s/mkt_insight" in out
    assert "@mkt_insight — 마켓 인사이트" in OPS.tg_list()
    assert "⚠" in OPS.tg_add("https://t.me/+private")
    assert "🗑 @mkt_insight" in OPS.tg_remove("mkt_insight")
    assert "⚠" in OPS.tg_remove("mkt_insight")
    assert "없습니다" in OPS.tg_list()


def test_auto_supervisor_routes_tg_commands():
    src = (ROOT / "scripts" / "auto_supervisor.py").read_text(encoding="utf-8")
    for c in ("/tg_add", "/tg_remove", "/tg_list"):
        assert f'cmd == "{c}"' in src


# ---------------------------------------------------------------- 파싱 · 4분류

def test_parse_page_fields():
    p = TG.parse_page(PAGE.decode("utf-8"), CH)
    assert p["title"] == "마켓 인사이트" and [x["message_id"] for x in p["posts"]] == [100, 101, 102, 103, 104]
    x = p["posts"][-1]
    assert x["link"] == "https://t.me/mkt_insight/104" and x["published"] == "2026-12-07 15:00:00"   # UTC → 한국 시각
    assert x["images"] == ["https://cdn4.telesco.pe/file/abc.jpg"] and x["views"] == "1.2K"


def test_classify_four_way():
    assert TG.classify("무료 리딩방 가입 문의는 오픈채팅")[0] == "홍보"
    assert TG.classify("좋은 아침입니다")[0] == "홍보"
    assert TG.classify("")[0] == "홍보"
    assert TG.classify("반도체 업황 전망: 재고 감소 때문에 가격 반등 가능성이 크다는 판단")[0] == "분석"
    assert TG.classify("미국 11월 CPI 2.9% 발표")[0] == "사실"
    assert TG.classify("오늘 장 마감 코멘트 공유합니다", forwarded=True)[0] == "전달"
    assert TG.classify("", has_image=True)[0] == "사실"


def test_window_monday_72h():
    assert TG.window_cutoff(datetime(2026, 12, 8, 9, 0)) == "2026-12-07 09:00:00"
    assert TG.window_cutoff(datetime(2026, 12, 7, 9, 0)) == "2026-12-04 09:00:00"   # 월요일 → 72시간


# ---------------------------------------------------------------- 수집 → 카드

def test_run_collects_filters_and_reads_chart(monkeypatch):
    TG.add_channel(CH)
    calls = []
    monkeypatch.setattr(TG, "_fetch", fake_fetch({CH: PAGE}))
    monkeypatch.setattr(IB, "read_document", reader(calls))
    out = TG.run(now=NOW)
    r = out["ok"][0]
    assert r["posts"] == 4 and r["new"] == 4 and r["discarded"] == 2 and r["failed"] == 0
    assert calls and calls[0]["lanes"] == ["vertex", "paid"] and calls[0]["mime"] == "image/png"   # Vertex 먼저 → 유료 키
    cards = E.recent_cards(source_type="telegram_channel", limit=20)
    texts = [c for c in cards if c["metrics"].get("kind") == "text"]
    charts = [c for c in cards if c["metrics"].get("kind") == "chart"]
    assert len(texts) == 2 and len(charts) == 1
    nv = next(c for c in texts if c["metrics"]["message_id"] == 101)
    assert nv["ticker_list"] == ["NVDA"] and nv["metrics"]["category"] == "분석" and nv["source_url_or_path"] == "https://t.me/mkt_insight/101"
    ch = charts[0]
    assert ch["metrics"]["chart_table"]["rows"][-1] == ["11월", "2.9%"] and ch["metrics"]["link"] == "https://t.me/mkt_insight/104"
    assert ch["source_url_or_path"] == "inbox/ib_reports/_telegram/mkt_insight/104_1.png"
    assert (IB.INBOX_DIR / "_telegram" / CH / "104_1.png").is_file()
    assert not any("리딩방" in c["claim"] or "좋은 아침" in c["claim"] for c in cards)
    assert IB.inbox_files() == []                                    # inbox 판독기는 _telegram 폴더를 건드리지 않음
    # 다시 돌리면 (채널, 글 번호) 중복 스킵 — 카드도 판독도 늘지 않음
    again = TG.run(now=NOW)["ok"][0]
    assert again["new"] == 0 and again["seen"] == 4 and len(calls) == 1
    assert len(E.recent_cards(source_type="telegram_channel", limit=20)) == 3
    st = TG.stats(24, now=datetime.now())
    row = st["channels"][0]
    assert row["username"] == CH and row["posts"] == 4 and row["cards"] == 3 and row["discarded"] == 2 and row["failed"] == 0


def test_channel_failure_isolated_and_queued(monkeypatch):
    TG.add_channel("broken_chan")
    TG.add_channel(CH)
    monkeypatch.setattr(TG, "_fetch", fake_fetch({CH: PAGE}, fail=("broken_chan",)))
    monkeypatch.setattr(IB, "read_document", reader([]))
    out = TG.run(now=NOW)
    assert [e["channel"] for e in out["errors"]] == ["broken_chan"] and out["ok"][0]["channel"] == CH
    q = E.due_retries(now=datetime(2030, 1, 1), source=TG.SRC)
    assert len(q) == 1 and q[0]["job"] == {"kind": "channel", "channel": "broken_chan"}
    TG.run(now=NOW)                                                  # 같은 일이 대기 중이면 또 넣지 않음
    assert len(E.due_retries(now=datetime(2030, 1, 1), source=TG.SRC)) == 1
    st = {x["username"]: x for x in TG.stats(24, now=datetime.now())["channels"]}
    assert st["broken_chan"]["failed"] >= 1 and st[CH]["failed"] == 0
    h = E.pipeline_health(24)["sources"][TG.SRC]
    assert h["error"] >= 1 and h["ok"] >= 1


def test_chart_read_failure_keeps_text_card_and_retries(monkeypatch):
    TG.add_channel(CH)
    monkeypatch.setattr(TG, "_fetch", fake_fetch({CH: PAGE}))

    def broken(*a, **k):
        raise RuntimeError("Gemini 통로가 모두 막힘 — vertex: ENABLE_VERTEX 꺼짐")
    monkeypatch.setattr(IB, "read_document", broken)
    r = TG.run(now=NOW)["ok"][0]
    assert r["failed"] == 1
    assert any(c["metrics"].get("message_id") == 104 for c in E.recent_cards(source_type="telegram_channel"))   # 글 카드는 남음
    q = E.due_retries(now=datetime(2030, 1, 1), source=TG.SRC)
    assert len(q) == 1 and q[0]["job"]["kind"] == "post" and q[0]["job"]["post"]["message_id"] == 104
    monkeypatch.setattr(IB, "read_document", reader([]))
    res = TG.run_retries(now=datetime(2030, 1, 1), budget=[5])
    assert res == {"done": 1, "failed": 0}
    assert any(c["metrics"].get("kind") == "chart" for c in E.recent_cards(source_type="telegram_channel"))


def test_chart_budget_defers(monkeypatch):
    TG.add_channel(CH)
    monkeypatch.setenv("TG_CHART_MAX", "0")
    calls = []
    monkeypatch.setattr(TG, "_fetch", fake_fetch({CH: PAGE}))
    monkeypatch.setattr(IB, "read_document", reader(calls))
    r = TG.run(now=NOW)["ok"][0]
    assert r["deferred"] == 1 and not calls
    monkeypatch.setenv("TG_CHART_MAX", "5")
    r2 = TG.run(now=NOW)["ok"][0]                                     # 미룬 글은 다음 차례에 판독
    assert r2["new"] == 1 and len(calls) == 1


def test_ib_run_all_includes_telegram_branch(monkeypatch):
    TG.add_channel(CH)
    monkeypatch.setattr(TG, "_fetch", fake_fetch({CH: PAGE}))
    monkeypatch.setattr(IB, "read_document", reader([]))
    monkeypatch.setattr(IB, "run_public", lambda **k: {"ok": [], "errors": []})
    monkeypatch.setattr(IB, "run_quotes", lambda **k: {"ok": [], "errors": []})
    monkeypatch.setattr(IB, "run_retries", lambda: {"done": 0, "failed": 0})
    monkeypatch.setattr(TG, "_clock", lambda: NOW)
    out = IB.run_all()
    assert out["telegram"]["ok"][0]["made"] == 3
    import supervisor_ops as OPS
    made, errs, detail = OPS._ib_counts(out)
    assert made == 3 and "텔레그램 채널 +3" in detail
    monkeypatch.setenv("TG_COLLECT", "0")
    assert IB.run_all()["telegram"] == {"skip": "TG_COLLECT=0"}


def test_health_report_shows_channels(monkeypatch):
    TG.add_channel(CH)
    TG.add_channel("broken_chan")
    monkeypatch.setattr(TG, "_fetch", fake_fetch({CH: PAGE}, fail=("broken_chan",)))
    monkeypatch.setattr(IB, "read_document", reader([]))
    TG.run(now=NOW)
    import supervisor_ops as OPS
    txt = OPS.health_report(24)
    assert "telegram.channels (최근 24시간)" in txt
    assert "@mkt_insight: 수집 4 · 카드 3 · 버림 2 · 실패 0" in txt and "⚠ @broken_chan" in txt


def test_runjob_has_telegram_step(monkeypatch):
    from app.modules.cloud import runjob
    assert runjob.DEFAULT_STEPS.index("telegram") < runjob.DEFAULT_STEPS.index("paper")
    monkeypatch.setattr(TG, "run", lambda: {"ok": [{"made": 2}], "errors": []})
    assert runjob.RUNNERS["telegram"]() == {"channels": 1, "cards": 2, "errors": 0}


# ---------------------------------------------------------------- 신문 연결

def test_paper_chart_cards_and_inline(monkeypatch):
    TG.add_channel(CH)
    monkeypatch.setattr(TG, "_fetch", fake_fetch({CH: PAGE}))
    monkeypatch.setattr(IB, "read_document", reader([]))
    TG.run(now=NOW)
    from app.modules.finance import paper_charts as PC
    from app.modules.finance import paper_desk as PD
    cut = (datetime.now()).strftime("%Y-%m-%d %H:%M:%S")
    since = "2000-01-01 00:00:00"
    cc = [x for x in PD.chart_cards(since, "2999-01-01 00:00:00", set(), now=datetime.now()) if x["kind"] == "telegram_channel"]
    chart = next(x for x in cc if x.get("path"))
    assert chart["kind_ko"] == "금융 텔레그램 채널" and chart["url"] == "https://t.me/mkt_insight/104"
    assert not any("link" in n or "chart_table" in n or "category" in n for n in chart["numbers"])
    spec = PC.card_spec(chart)
    assert spec["type"] == "img" and spec["img"].startswith("/api/evidence/cards/") and spec["table"]["rows"][0] == ["9월", "3.1%"]
    n = int(chart["id"].split(":")[1])
    assert PC.card_file_path(n) == (IB.INBOX_DIR / "_telegram" / CH / "104_1.png").resolve()
    # 그림 파일이 없으면 판독한 표를 진짜 표로
    spec2 = PC.card_spec({**chart, "path": None})
    assert spec2["type"] == "table" and spec2["columns"] == ["월", "CPI"]
    # 발언 재료 — 분석·사실 글이 기사 본문에 녹일 재료로 (홍보는 없음)
    an = PD.analysts(cut, {})
    tg = [r for r in an["rows"] if r["kind"] == "텔레그램 채널"]
    assert tg and all(r["url"].startswith("https://t.me/mkt_insight/") for r in tg)
    assert "금융 텔레그램 채널" in "\n".join(PD.brief_lines({"chart_cards": cc, "analysts": an}))


# ---------------------------------------------------------------- 옛 DB 마이그레이션

def test_migration_keeps_old_cards(tmp_path, monkeypatch):
    path = tmp_path / "old.db"
    old_types = ("youtube", "ib_report", "ib_public", "news_quote", "chart", "manual")
    monkeypatch.setattr(E, "SOURCE_TYPES", old_types)
    monkeypatch.setattr(db, "DB_PATH", path)
    E._READY.discard(str(path))
    got = E.add_card("옛 카드", "chart", tickers=["NVDA"])
    E.log_health("x", "info")
    monkeypatch.setattr(E, "SOURCE_TYPES", old_types + ("telegram_channel",))
    E._READY.discard(str(path))
    new = E.add_card("새 텔레그램 카드", "telegram_channel", tickers=["AMD"])
    assert new["created"]
    c = sqlite3.connect(path)
    assert c.execute("SELECT COUNT(*) FROM evidence_cards").fetchone()[0] == 2
    assert c.execute("SELECT ticker FROM evidence_card_tickers WHERE card_id = ?", (got["id"],)).fetchone()[0] == "NVDA"
    assert "telegram_channel" in c.execute("SELECT sql FROM sqlite_master WHERE name = 'evidence_cards'").fetchone()[0]
    c.close()
    assert [x["claim"] for x in E.cards_by_ticker("NVDA")] == ["옛 카드"]
