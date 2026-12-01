"""v59 Step 2 — 유튜브 워터폴(Vertex → 유료 키 → 무료 키 → 자막) · 신선도 게이트 · 근거 카드 · 돈 안전장치.
네트워크·유료 API 없이 가짜 응답과 임시 DB 로만 돈다."""
import json
from datetime import datetime, timedelta

import pytest

from app.core import google_spend as GS
from app.modules.chat import vertex as V
from app.modules.evidence import store as E
from app.modules.youtube import evidence_link as EL
from app.modules.youtube import freshness as FR
from app.modules.youtube import store as S
from app.modules.youtube import textllm as TL

SUMMARY = {"title_ko": "오늘 시장", "one_line": "엔비디아 실적 기대", "summary": "엔비디아 데이터센터 매출이 늘 것이라는 영상.",
           "claims": [{"claim": "NVDA 데이터센터 매출이 다음 분기 30% 성장할 것", "evidence": "회사 가이던스", "kind": "전망", "t": "1:00"},
                      {"claim": "금리 인하가 늦어지면 기술주 하락 위험", "evidence": "근거 없음", "kind": "의견", "t": "2:00"}],
           "numbers": [{"what": "데이터센터 매출 성장", "value": "30%", "when": "다음 분기", "t": "1:00"}],
           "tickers": ["NVDA"], "sections": [{"t": "0:00", "heading": "시작", "detail": "…"}], "areas": {"금융": {"score": 0.9}}}


def _resp(d=SUMMARY):
    return {"candidates": [{"content": {"parts": [{"text": json.dumps(d, ensure_ascii=False)}]}, "finishReason": "STOP"}],
            "usageMetadata": {"promptTokenCount": 1000, "candidatesTokenCount": 200}}


@pytest.fixture(autouse=True)
def fresh_tables(monkeypatch):
    """모듈마다 '한 번만 만든 표' 표시가 있어, 테스트마다 새 임시 DB 에서 다시 만들게 되돌림."""
    from app.modules.youtube import lenses as L
    monkeypatch.setattr(S, "_MIGRATED", False)
    monkeypatch.setattr(GS, "_READY", False)
    for k in ("YT_PAID_MONTH_USD", "YT_PAID_DAY_USD", "VERTEX_BUDGET_USD", "VERTEX_DAY_USD", "VERTEX_UNTIL"):
        monkeypatch.delenv(k, raising=False)
    if hasattr(L, "_MIGRATED"):
        monkeypatch.setattr(L, "_MIGRATED", False)


@pytest.fixture
def lanes(monkeypatch):
    """세 길을 모두 가짜로. calls 에 어느 길을 탔는지 쌓임. 각 길의 결과는 state 로 바꿈."""
    state = {"vertex_ready": (True, ""), "vertex": "ok", "paid_ok": (True, ""), "paid": "ok", "free": "ok"}
    calls = []

    monkeypatch.setattr(V, "ready", lambda: state["vertex_ready"])

    def fake_generate(prompt, rule="", **kw):
        calls.append("vertex")
        assert kw.get("parts"), "Vertex 에 영상 parts 가 가야 함"
        if state["vertex"] != "ok":
            raise V.VertexError("Vertex gemini-3.1-pro-preview 429: Resource exhausted", 429)
        return dict(SUMMARY), {"in": 10, "out": 5, "model": "vertex:google/gemini-3.1-pro-preview", "usd": 0.01}
    monkeypatch.setattr(V, "generate", fake_generate)
    monkeypatch.setattr(S, "paid_ok", lambda: state["paid_ok"])
    monkeypatch.setattr(S, "_key", lambda paid=False: "FAKE-PAID" if paid else "FAKE-FREE")
    monkeypatch.setattr(S, "_model", lambda paid=False: "gemini-test")
    monkeypatch.setattr(S, "_cool", lambda *a, **k: None)
    monkeypatch.setattr(S, "_gone", lambda *a, **k: None)

    def fake_post(model, body, timeout, paid=False):
        lane = "paid" if paid else "free"
        calls.append(lane)
        if state[lane] != "ok":
            raise S._HttpErr(429, "You exceeded your current quota. Quota exceeded for metric: generate_content_free_tier_requests, limit: 20, per day")
        return _resp()
    monkeypatch.setattr(S, "_post", fake_post)
    return state, calls


def _ask():
    with S.waterfall_lane(True):
        return S.gemini([S._video_part("abcdefghijk"), {"text": "요약"}])


def _steps():
    return [json.loads(r["detail"])["step"] for r in _health(S.WATERFALL_SRC)]


def _health(source):
    conn = E._conn()
    try:
        return [dict(r) for r in conn.execute("SELECT * FROM health_log WHERE source = ? ORDER BY id", (source,))]
    finally:
        conn.close()


# ---------------------------------------------------------------- 워터폴
def test_waterfall_vertex_first(lanes):
    state, calls = lanes
    d, use = _ask()
    assert calls == ["vertex"] and use["vertex"] and d["one_line"] == SUMMARY["one_line"]
    assert _health(S.WATERFALL_SRC)[-1]["level"] == "info"


def test_waterfall_vertex_refused_goes_paid(lanes):
    state, calls = lanes
    state["vertex"] = "fail"
    d, use = _ask()
    assert calls == ["vertex", "paid"] and use.get("paid")
    rows = _health(S.WATERFALL_SRC)
    assert rows[0]["level"] == "warn" and "Vertex 실패" in rows[0]["reason"]
    assert GS.spent("yt_paid") > 0          # 유료 키 금액은 google_spend.add 로 장부에


def test_waterfall_vertex_switched_off_logs_reason(lanes):
    state, calls = lanes
    state["vertex_ready"] = (False, "ENABLE_VERTEX=false (꺼 둠)")
    _ask()
    assert calls == ["paid"]
    assert "ENABLE_VERTEX=false" in _health(S.WATERFALL_SRC)[0]["reason"]


def test_waterfall_paid_blocked_goes_free(lanes):
    state, calls = lanes
    state["vertex"] = "fail"
    state["paid"] = "fail"
    d, use = _ask()
    assert calls[0] == "vertex" and "paid" in calls and calls[-1] == "free"
    assert not use.get("paid") and _steps()[-1] == "free"
    assert GS.spent("yt_paid") == 0


def test_waterfall_paid_over_cap_skipped(lanes):
    state, calls = lanes
    state["vertex_ready"] = (False, "오늘 상한 $6.00 에 닿음")
    state["paid_ok"] = (False, "이번 달 상한 $10.00 에 닿음")
    _ask()
    assert calls == ["free"]
    reasons = " / ".join(r["reason"] for r in _health(S.WATERFALL_SRC))
    assert "오늘 상한 $6.00" in reasons and "이번 달 상한 $10.00" in reasons


def test_waterfall_all_fail_raises_quota(lanes):
    state, calls = lanes
    state.update(vertex="fail", paid="fail", free="fail")
    with pytest.raises(S.YtError) as ei:
        _ask()
    assert "한도에 걸렸" in str(ei.value)


def test_non_priority_never_uses_vertex(lanes):
    state, calls = lanes
    S.gemini([S._video_part("abcdefghijk"), {"text": "요약"}])   # 워터폴 표시 없음 = 예전 길
    assert "vertex" not in calls


def _note(channel_ref=1, vid="abcdefghijk"):
    return S._x("INSERT INTO yt_notes (video_id, url, area, channel_ref, state) VALUES (?, ?, '금융', ?, '도는 중')",
                (vid, S.watch_url(vid), channel_ref))


@pytest.fixture
def proc(monkeypatch, lanes):
    """_process 를 네트워크 없이 — 영상 페이지·oEmbed·렌즈·장표·기억 저장소는 가짜."""
    from app.modules.youtube import charts as CH, lenses as L
    pub = {"v": datetime.now().strftime("%Y-%m-%d")}
    monkeypatch.setattr(S, "prio_map", lambda: {1: 0})
    monkeypatch.setattr(S, "oembed", lambda vid: {"title": "위폴 아침", "channel": "위폴", "thumb_url": None})
    monkeypatch.setattr(S, "video_info", lambda vid: {"secs": 600, "live": False, "live_now": False, "upcoming": False, "published": pub["v"]})
    monkeypatch.setattr(L, "plan", lambda nid: [])
    monkeypatch.setattr(L, "want_of", lambda r: [])
    monkeypatch.setattr(L, "redo_after_recheck", lambda nid: 0)
    monkeypatch.setattr(CH, "enqueue_from_summary", lambda nid: None)
    monkeypatch.setattr(S, "_remember", lambda nid: None)
    monkeypatch.setattr(EL, "ASYNC", False)
    monkeypatch.setenv("ORCHESTRA_YT_EVIDENCE_LLM", "0")
    return pub


def test_process_all_lanes_fail_falls_to_subs(lanes, proc, monkeypatch):
    state, calls = lanes
    state.update(vertex="fail", paid="fail", free="fail")
    seen = {}

    def fake_subs(vid, area, note, meta):
        seen["waterfall"] = getattr(S._tl, "waterfall", False)
        return dict(SUMMARY), {"in": 1, "out": 1, "model": "mistral:fake", "subs": {"lang": "ko"}}
    monkeypatch.setattr(TL, "summarize_subs", fake_subs)
    nid = _note()
    r = S.process(S._q("SELECT * FROM yt_notes WHERE id = ?", (nid,))[0])
    assert r["state"] == "완료"
    assert S._q("SELECT via FROM yt_notes WHERE id = ?", (nid,))[0]["via"] == "자막"
    assert seen["waterfall"] is False          # 자막 정리 중엔 Vertex·유료 키로 새지 않음
    assert _steps()[-1] == "subs"
    assert set(calls) == {"vertex", "paid", "free"}
    # 근거 카드도 만들어짐
    cards = E.recent_cards(source_type="youtube")
    assert cards and all(c["source_url_or_path"] == S.watch_url("abcdefghijk") for c in cards)


def test_process_priority_uses_vertex_and_makes_cards(lanes, proc):
    state, calls = lanes
    nid = _note()
    r = S.process(S._q("SELECT * FROM yt_notes WHERE id = ?", (nid,))[0])
    assert r["state"] == "완료" and calls == ["vertex"]
    nv = E.cards_by_ticker("NVDA")
    assert any("30%" in json.dumps(c["metrics"], ensure_ascii=False) for c in nv)
    bull = [c for c in nv if "성장" in c["claim"]][0]
    assert bull["stance"] == "bull" and bull["source_name"] == "위폴" and 0 < bull["confidence"] <= 1
    # 같은 요약을 다시 카드로 만들어도 늘지 않음 (dedup)
    before = E.card_stats()["total"]
    EL.save_cards(nid, use_llm=False)
    assert E.card_stats()["total"] == before


# ---------------------------------------------------------------- 신선도 게이트
MON = datetime(2026, 11, 30, 9, 0)    # 월요일
TUE = datetime(2026, 12, 1, 9, 0)     # 화요일


def test_window_weekday_and_monday():
    assert MON.weekday() == 0 and FR.window_hours(MON) == 72 and FR.window_hours(TUE) == 24


def test_gate_weekday_24h():
    ok, _ = FR.check("aaaaaaaaaaa", (TUE - timedelta(hours=23)).isoformat(), now=TUE)
    assert ok
    ok, why = FR.check("aaaaaaaaaaa", (TUE - timedelta(hours=25)).isoformat(), now=TUE)
    assert not ok and "24시간" in why
    rows = _health(FR.SOURCE)
    assert rows[-1]["level"] == "discard" and "신선도 게이트" in rows[-1]["reason"]


def test_gate_monday_72h():
    assert FR.check("bbbbbbbbbbb", (MON - timedelta(hours=60)).isoformat(), now=MON)[0]   # 토요일 영상
    ok, why = FR.check("bbbbbbbbbbb", (MON - timedelta(hours=73)).isoformat(), now=MON)
    assert not ok and "72시간" in why


def test_gate_date_only_and_unknown():
    assert FR.check("ccccccccccc", "2026-11-30", now=TUE)[0]          # 어제 날짜만 → 그날 23:59 로 봄
    assert not FR.check("ccccccccccc", "2026-11-28", now=TUE)[0]
    assert FR.check("ccccccccccc", None, now=TUE)[0]                  # 모르면 막지 않음
    assert FR.parse_published("2026-11-30T05:00:00-08:00") is not None


def test_gate_duplicate_skip():
    a = _note(vid="ddddddddddd")
    S._x("UPDATE yt_notes SET state = '완료' WHERE id = ?", (a,))
    b = S._x("INSERT INTO yt_notes (video_id, url, area, channel_ref, state) VALUES ('ddddddddddd', 'u', '보험', 1, '대기')")
    ok, why = FR.check("ddddddddddd", TUE.isoformat(), note_id=b, now=TUE)
    assert not ok and "이미 처리한 영상" in why
    assert FR.check("ddddddddddd", TUE.isoformat(), note_id=a, now=TUE)[0]   # 자기 자신은 중복 아님
    assert _health(FR.SOURCE)[-1]["level"] == "discard"


def test_process_stale_video_skipped_without_paid_calls(lanes, proc):
    state, calls = lanes
    proc["v"] = (datetime.now() - timedelta(days=5)).strftime("%Y-%m-%d")
    nid = _note()
    r = S.process(S._q("SELECT * FROM yt_notes WHERE id = ?", (nid,))[0])
    assert r["state"] == "실패" and "신선도 게이트" in (r["error"] or "")
    assert calls == []                                   # 돈 드는 길을 한 번도 안 탐
    assert S.retry_plan(r["error"], 0)[0] == "실패"       # 되살리지 않음


# ---------------------------------------------------------------- 돈 안전장치 · 우선 채널
def test_google_spend_defaults(monkeypatch):
    for k in ("YT_PAID_MONTH_USD", "YT_PAID_DAY_USD", "VERTEX_BUDGET_USD", "VERTEX_DAY_USD", "VERTEX_UNTIL"):
        monkeypatch.delenv(k, raising=False)
    c = GS.caps()
    assert c["vertex"] == {"total": 270.0, "day": 6.0, "until": "2027-02-28"}
    assert c["yt_paid"] == {"month": 10.0, "day": 1.5}


def test_google_spend_allow_add(monkeypatch):
    for k in ("YT_PAID_MONTH_USD", "YT_PAID_DAY_USD", "VERTEX_BUDGET_USD", "VERTEX_DAY_USD", "VERTEX_UNTIL"):
        monkeypatch.delenv(k, raising=False)
    assert GS.allow("vertex")[0] and GS.allow("yt_paid")[0]
    GS.add("yt_paid", "gemini-3.8-flash", 2_000_000, 10_000, "test")   # ≈ $1.54 (소개 가격) 이상
    ok, why = GS.allow("yt_paid")
    assert not ok and "오늘 상한 $1.50" in why
    GS.add("vertex", "gemini-2.5-pro", 2_000_000, 100_000, "test")   # long: 2.5×2 + 15×0.1 = $6.5
    ok, why = GS.allow("vertex")
    assert not ok and "$6.00" in why


def test_vertex_generate_with_video_parts_records_spend(monkeypatch):
    """vertex.generate 가 영상 parts 를 Vertex 모양으로 바꾸고, VERTEX_MODELS 순서대로(404 면 다음), 금액은 google_spend 에."""
    monkeypatch.setenv("VERTEX_MODELS", "gemini-3.1-pro-preview,gemini-3-pro-preview,gemini-2.5-pro")
    monkeypatch.setattr(V, "ready", lambda: (True, ""))
    monkeypatch.setattr(V, "_token", lambda: "TOKEN")
    monkeypatch.setattr(V, "project", lambda: "proj")
    V._GONE.clear()
    tried = []

    class R:
        def __init__(self, code, j):
            self.status_code, self._j, self.text = code, j, json.dumps(j)

        def json(self):
            return self._j

    def fake_post(url, json=None, **kw):
        model = url.split("/models/")[1].split(":")[0]
        tried.append(model)
        part = json["contents"][0]["parts"][0]
        assert part["fileData"]["fileUri"].endswith("abcdefghijk") and part["fileData"]["mimeType"] == "video/mp4"
        assert json["generationConfig"]["mediaResolution"] == "MEDIA_RESOLUTION_LOW"
        if model == "gemini-3.1-pro-preview":
            return R(404, {"error": {"message": "not found"}})
        return R(200, _resp())
    import httpx
    monkeypatch.setattr(httpx, "post", fake_post)
    body, use = V.generate("", "rule", parts=[S._video_part("abcdefghijk")], low_res=True)
    assert tried == ["gemini-3.1-pro-preview", "gemini-3-pro-preview"]
    assert use["model"] == "vertex:google/gemini-3-pro-preview" and GS.spent("vertex") > 0
    V._GONE.clear()


def test_goldman_added_once_to_saved_priority():
    S._meta_set(S.PRIORITY_KEY, [{"name": "위폴", "match": "wepoll|위폴"}])
    names = [p["name"] for p in S.priority()]
    assert names == ["위폴", "골드만삭스"]
    S.set_priority([{"name": "위폴", "match": "wepoll|위폴"}])   # 병철이 뒤에 빼면 그대로
    assert [p["name"] for p in S.priority()] == ["위폴"]
    assert any(p["name"] == "골드만삭스" for p in S.PRIORITY_DEFAULT)


def test_evidence_heuristic():
    cards = EL.heuristic(SUMMARY)
    assert len(cards) == 2
    assert cards[0]["tickers"] == ["NVDA"] and cards[0]["metrics"]["데이터센터 매출 성장"] == "30%"
    assert cards[1]["stance"] == "bear" and cards[1]["confidence"] < cards[0]["confidence"] + 0.2
