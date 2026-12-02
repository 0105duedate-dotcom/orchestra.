"""v63 레포트 논리 찾기 — 네트워크·LLM 없이 '대조'와 '저장'만 본다."""
from app.core import db
from app.modules.finance import report_hunt as R

HAY = ("Morgan Stanley analyst Keith Weiss kept an Overweight rating on Microsoft, saying Azure growth of 39% shows AI demand is "
       "broadening beyond OpenAI. He added that capex intensity remains a risk to margins.")


def test_check_points_keeps_only_verbatim_and_faithful():
    pts = [{"quote": "saying Azure growth of 39% shows AI demand is broadening beyond OpenAI", "ko": "애저 성장률 39%는 AI 수요가 OpenAI 밖으로 넓어진다는 근거"},
           {"quote": "Azure growth of 45% shows demand", "ko": "애저 45% 성장"},                       # 원문에 없는 문장
           {"quote": "capex intensity remains a risk to margins", "ko": "설비투자 부담이 이익률에 위험"},
           {"quote": "saying Azure growth of 39% shows AI demand is broadening beyond OpenAI", "ko": "애저 성장률 40%"}]   # 숫자가 어긋난 풀이
    got, drop = R.check_points(pts, HAY)
    assert [p["quote"][:12] for p in got] == ["saying Azure", "capex intens"]
    assert all(p["checked"] for p in got)
    assert drop.get("원문에 글자 그대로 없음") == 1


def test_unreadable_page_is_kept_but_marked():
    got, _ = R.check_points([{"quote": "capex intensity remains a risk to margins", "ko": "설비투자 부담이 이익률에 위험"}], None)
    assert got and got[0]["checked"] is False


def test_house_names():
    assert R._house_in("Morgan Stanley", HAY.lower())
    assert R._house_in("메리츠증권", "메리츠 증권 리서치센터")
    assert R._house_in("KB증권", "kb 증권 황수욱")
    assert not R._house_in("Jefferies", HAY.lower())


def test_parse_hankyung_list_and_titles():
    html = ('<table><tbody><tr class="first"><td class="first txt_number">2026-10-23</td><td>시장</td><td class="text_l">'
            '<a href="/analysis/downpdf?report_idx=653241" target="_blank">[메타 플랫폼스] Muse의 업사이드는 어디까지일까?</a></td>'
            '<td>박제민</td><td>SK증권</td><td><a href="/analysis/downpdf?report_idx=653241"><img src="x"></a></td></tr></tbody></table>')
    rows = R.parse_hk_list(html)
    assert rows == [{"date": "2026-10-23", "kind": "시장", "title": "[메타 플랫폼스] Muse의 업사이드는 어디까지일까?", "author": "박제민", "house": "SK증권", "idx": "653241"}]
    assert R._title_has(rows[0]["title"], "메타") and not R._title_has("메타버스 산업 점검", "메타")
    assert R.kr_names("GOOGL", "알파벳 A")[:1] == ["알파벳"]


def test_save_needs_logic_and_skips_duplicates(temp_db):
    db.init_db(temp_db)
    pts, _ = R.check_points([{"quote": "capex intensity remains a risk to margins", "ko": "설비투자 부담이 이익률에 위험"}], HAY)
    rep = {"house": "Morgan Stanley", "stance": "혼합", "date": "2026-11-30", "headline_ko": "비중확대 유지, 위험도 지적", "points": pts}
    first = R.save("MSFT", rep, "기사 본문", "기사 본문 — 테스트", "https://example.com/a", "claude")
    assert first and first["points"] == 1
    assert R.save("MSFT", rep, "기사 본문", "기사 본문 — 테스트", "https://example.com/a", "claude") is None      # 같은 기관·같은 날
    assert R.save("MSFT", {**rep, "points": []}, "기사 본문", "s", "https://example.com/b", "claude") is None      # 논리 없으면 넣지 않음
    assert R.save("MSFT", {**rep, "date": "2026-12-03"}, "기사 본문", "s", "https://example.com/c", "claude") is None   # 같은 기관·같은 관점 7일 안 = 같은 레포트
    assert R.save("MSFT", {**rep, "house": "Yahoo Finance", "date": "2026-11-01"}, "기사 본문", "s", "https://example.com/d", "claude") is None   # 매체는 기관이 아님
    row = R._q("SELECT logic, origin, key_numbers FROM fin_views WHERE id = ?", (first["id"],))[0]
    assert row["origin"] == "기사 본문" and "capex" in row["logic"]


def test_dates():
    assert R._date("Nov 3, 2026", None) == "2026-11-03"
    assert R._date("2026. 11. 3", None) == "2026-11-03"
    assert R._date("", "2026-10-01 09:00") == "2026-10-01"
