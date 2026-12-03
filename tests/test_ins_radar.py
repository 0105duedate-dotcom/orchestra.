"""v64 신기술 위험 보험 레이더 — 가짜 RSS · 가짜 LLM 과 임시 DB 로만 돈다 (네트워크 없음)."""
import pytest

from app.modules.insurance import collect as C
from app.modules.insurance import store as S

RSS = """<?xml version="1.0"?><rss version="2.0"><channel><title>t</title>
<item><title>Cowbell launches standalone AI liability insurance for SMEs - Insurance Business</title>
<link>https://news.example/a1</link><source url="https://ib.com">Insurance Business</source>
<description>Cowbell AI Liability Insurance covers AI agents acting without approval.</description>
<pubDate>Tue, 10 Nov 2026 01:00:00 GMT</pubDate></item>
<item><title>Survey: 91 percent of firms plan to use AI - Reuters</title>
<link>https://news.example/a2</link><source url="https://reuters.com">Reuters</source><pubDate>Tue, 10 Nov 2026 02:00:00 GMT</pubDate></item>
<item><title>Insurers weigh new exclusions for generative AI - FT</title>
<link>https://news.example/a3</link><source url="https://ft.com">FT</source><pubDate>Tue, 10 Nov 2026 03:00:00 GMT</pubDate></item>
<item><title>삼성화재, 자율주행 전용보험 출시 - SBS Biz</title>
<link>https://news.example/a4</link><source url="https://sbs.co.kr">SBS Biz</source><pubDate>Wed, 13 May 2026 04:00:00 GMT</pubDate></item>
</channel></rss>""".encode()


def test_rules():
    assert C.has_insurance("New AI liability insurance") and not C.has_insurance("AI chip sales soar")
    assert C.guess_tech("Waymo robotaxi insurance with AI") == "av"
    assert C.guess_tech("AI agent coverage") == "ai"
    assert C.guess_tech("Drone insurance", "ai") == "drone"
    assert C.is_launch("삼성화재, 자율주행 전용보험 출시")


def test_dedup_merges_sources():
    p1, c1 = S.upsert_product(name="Cowbell AI Liability Insurance", insurer="Cowbell", tech="ai", sources=["u1"])
    p2, c2 = S.upsert_product(name="Cowbell AI Liability", insurer="Cowbell Inc.", tech="ai", sources=["u2"], summary="요약")
    assert c1 and not c2 and p1["id"] == p2["id"]
    assert p2["sources"] == ["u1", "u2"] and p2["summary"] == "요약" and p2["status"] == "후보"


def test_status_only_valid():
    p, _ = S.upsert_product(name="X", insurer="Y")
    assert S.set_status(p["id"], "관심", "프로토타입 참고")["status"] == "관심"
    with pytest.raises(S.RadarRuleError):
        S.set_status(p["id"], "채택")


def test_pipeline_with_fake_llm(monkeypatch):
    monkeypatch.setattr(C, "_fetch", lambda url: RSS)
    monkeypatch.setattr(C, "config", lambda: {"queries": [{"q": "x", "lang": "en", "tech": "ai"}], "seed": []})

    def fake_ask(prompt):
        lines = [l for l in prompt.splitlines() if l[:2].rstrip(".").isdigit()]
        items = []
        for l in lines:
            i = int(l.split(".")[0])
            if "Cowbell" in l:
                items.append({"i": i, "is_product": True, "product": "Cowbell AI Liability Insurance", "insurer": "Cowbell",
                              "tech": "ai", "coverage": "배상책임", "country": "미국", "summary_ko": "AI 에이전트 사고를 보장"})
            elif "삼성화재" in l:   # 보험사 이름을 지어내도(가짜 'Samsung Fire') 원문 대조로 걸러져야 한다
                items.append({"i": i, "is_product": True, "product": "자율주행 전용보험", "insurer": "Samsung Fire",
                              "tech": "av", "coverage": "자동차", "summary_ko": "한도 500억 보장"})
            else:
                items.append({"i": i, "is_product": False})
        return {"items": items}
    monkeypatch.setattr(C, "_ask", fake_ask)
    out = C.run_all()
    assert out["collect"]["ok"][0]["new"] == 3          # 설문 기사는 보험 낱말이 없어 버림
    assert out["organize"]["new_products"] == 2
    names = {p["name"]: p for p in S.list_products()}
    assert names["자율주행 전용보험"]["insurer"] is None     # 지어낸 보험사는 비움
    assert names["자율주행 전용보험"]["summary"] is None     # 원문에 없는 숫자(500억) 요약은 버림
    assert names["Cowbell AI Liability Insurance"]["tech"] == "ai"
    # 두 번째로 돌면 같은 기사는 다시 넣지 않는다
    assert C.run_all()["collect"]["ok"][0]["new"] == 0


def test_seed_only_once():
    seed = [{"name": "A", "insurer": "B", "tech": "ai", "sources": ["s"]}]
    assert S.seed_if_empty(seed) == 1 and S.seed_if_empty(seed) == 0


def test_same_insurer_close_month_merges():
    a, _ = S.upsert_product(name="KB드론배상책임보험", insurer="KB손보", tech="drone", coverage="배상책임", launched="2026-11", sources=["1"])
    b, c = S.upsert_product(name="개인용 드론보험 개정", insurer="KB손해보험", tech="drone", coverage="배상책임", launched="2026-12", sources=["2"])
    d, c2 = S.upsert_product(name="Drone Liability Policy", insurer="KB Insurance", tech="drone", coverage="배상책임", launched="2026-11", sources=["3"])
    assert not c and not c2 and a["id"] == b["id"] == d["id"] and len(d["sources"]) == 3
    e, c3 = S.upsert_product(name="UAM 보험", insurer="KB손보", tech="drone", coverage="재물", launched="2026-11")
    assert c3                                                   # 보장 종류가 다르면 다른 상품


def test_reset_keeps_user_choices():
    p1, _ = S.upsert_product(name="A", insurer="X", tech="ai", coverage="배상책임")
    p2, _ = S.upsert_product(name="B", insurer="Y", tech="av", coverage="자동차")
    S.set_status(p2["id"], "관심")
    aid = S.add_article(url="u", title="t", launch_like=True)
    S.mark_article(aid, "완료", p1["id"])
    assert S.reset_pipeline_if_old() is True and S.reset_pipeline_if_old() is False
    names = [p["name"] for p in S.list_products()]
    assert names == ["B"] and S.pending_articles()[0]["id"] == aid


def test_anatomy_and_overview():
    p, _ = S.upsert_product(name="A", insurer="X")
    with pytest.raises(S.RadarRuleError):
        S.set_anatomy(p["id"], {"frame": "단독"})               # one_line 없음
    with pytest.raises(S.RadarRuleError):
        S.set_anatomy(p["id"], {"one_line": "x", "zzz": 1})     # 모르는 칸
    q = S.set_anatomy(p["id"], {"one_line": "AI 배상", "parts": [{"name": "BI", "party": "3자", "what": "신체"}]}, summary="새 요약")
    assert q["anatomy"]["parts"][0]["name"] == "BI" and q["summary"] == "새 요약" and q["status"] == "후보"
    assert S.list_products()[0]["anatomy"]["one_line"] == "AI 배상"
    o = S.set_overview({"concepts": [{"term": "보험사고", "plain": "p"}]})
    assert S.get_overview()["concepts"][0]["term"] == "보험사고" and o["updated"]
