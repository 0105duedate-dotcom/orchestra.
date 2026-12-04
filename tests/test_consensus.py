"""v66 컨센서스(유명 투자자 13F) · 티커·기업명 검색 · ③ 연동 줄 · 화면 버그 고침 (네트워크·유료 API 없음)."""
import json
from pathlib import Path

import pytest

from app.modules.ackman import sec as SEC
from app.modules.ackman import store as A
from app.modules.ackman import superinvestors as SI
from app.modules.evidence import store as E

STATIC = Path(__file__).resolve().parents[1] / "app" / "static"


@pytest.fixture(autouse=True)
def fresh(temp_db):
    from app.core import db
    db.init_db(temp_db)
    SI._READY.clear()
    yield


def _table(rows):
    body = "".join(f"<infoTable><nameOfIssuer>{n}</nameOfIssuer><titleOfClass>COM</titleOfClass><cusip>{c}</cusip><value>{v}</value>"
                   f"<shrsOrPrnAmt><sshPrnamt>{s}</sshPrnamt><sshPrnamtType>SH</sshPrnamtType></shrsOrPrnAmt>{pc}</infoTable>"
                   for n, c, v, s, pc in rows)
    return f'<informationTable xmlns="http://www.sec.gov/edgar/document/thirteenf/informationtable">{body}</informationTable>'.encode()


BRK_SUBS = {"filings": {"recent": {
    "form": ["13F-HR", "13F-HR/A", "13F-HR", "4"],
    "accessionNumber": ["0000950123-26-000300", "0000950123-26-000250", "0000950123-26-000200", "x"],
    "filingDate": ["2026-11-14", "2026-09-01", "2026-08-14", "2026-01-01"],
    "reportDate": ["2026-09-30", "2026-06-30", "2026-06-30", ""]}}}
Q2 = _table([("APPLE INC", "037833100", 9000, 900, ""), ("MERCK AND CO INC", "58933Y105", 1000, 100, "")])
Q3 = _table([("APPLE INC", "037833100", 6000, 600, ""), ("UBER TECHNOLOGIES INC", "90353T100", 2000, 200, ""),
             ("UBER TECHNOLOGIES INC", "90353T100", 50, 5, "<putCall>Put</putCall>")])


def fake(url: str) -> bytes:
    if url == SEC.TICKERS_URL:
        return json.dumps({"0": {"ticker": "AAPL", "title": "Apple Inc."}, "1": {"ticker": "MRK", "title": "Merck & Co., Inc."},
                           "2": {"ticker": "UBER", "title": "Uber Technologies, Inc."}}).encode()
    if url.endswith("CIK0001067983.json"):
        return json.dumps(BRK_SUBS).encode()
    if "CIK" in url and url.endswith(".json") and "submissions" in url:
        raise RuntimeError("SEC 403 (테스트: 다른 투자자는 막힘)")
    if url.endswith("000095012326000200/index.json"):
        return json.dumps({"directory": {"item": [{"name": "primary_doc.xml"}, {"name": "q2table.xml"}]}}).encode()
    if url.endswith("000095012326000300/index.json"):
        return json.dumps({"directory": {"item": [{"name": "primary_doc.xml"}, {"name": "infotable.xml"}]}}).encode()
    if url.endswith("q2table.xml"):
        return Q2
    if url.endswith("infotable.xml"):
        return Q3
    raise AssertionError(f"모르는 주소 {url}")


# ---------------------------------------------------------------- 점수
def test_position_score_directions():
    long_new = SI.position_score([{"put_call": "", "change": "new", "weight": 0.10}])
    assert long_new["score"] == 35 + 30 + 25 and long_new["label"] == "강한 롱"
    cut = SI.position_score([{"put_call": "", "change": "decrease", "weight": 0.01}])
    assert 0 < cut["score"] < long_new["score"]
    assert SI.position_score([{"put_call": "", "change": "exit", "weight": 0}])["score"] == -50
    put = SI.position_score([{"put_call": "Put", "change": "new", "weight": 0.05}])
    assert put["score"] <= -75 and put["label"] == "강한 숏"
    assert SI.position_score([{"put_call": "Call", "change": "same", "weight": 0.0}])["score"] == 45
    assert SI.position_score([{"put_call": "Put", "change": "exit"}])["score"] == 20      # 풋 정리 = 숏 신호가 사라짐
    short_talk = SI.position_score([], [{"stance": "bear"}, {"stance": "bear"}, {"stance": "bear"}])
    assert short_talk["score"] == -50 and "공개 숏 발언" in short_talk["reasons"][0]
    none = SI.position_score([], [])
    assert none["score"] is None and none["reasons"] == []
    assert SI.position_score([{"put_call": "", "change": "new", "weight": 1.0}] * 3)["score"] == 100   # -100~+100 로 자름


# ---------------------------------------------------------------- 수집 (투자자 하나가 막혀도 계속)
def test_run_collects_and_isolates_failures():
    out = SI.run(get=fake)
    assert out["investors"]["buffett"]["filings"] == 2 and "ackman" not in out["investors"]
    assert any("druckenmiller" in e for e in out["errors"]) and any("burry" in e for e in out["errors"])
    assert E.pipeline_health(1)["sources"]["superinvestor.sec"]["error"] >= 4
    rows = {(r["ticker"], r["put_call"]): r for r in SI.q("SELECT * FROM superinvestor_13f WHERE period = '2026-09-30'")}
    assert rows[("AAPL", "")]["change"] == "decrease"
    assert rows[("UBER", "")]["change"] == "new" and rows[("UBER", "Put")]["change"] == "new"
    assert rows[("MRK", "")]["change"] == "exit"
    assert SI.run(get=fake, only=["buffett"])["investors"]["buffett"]["filings"] == 0    # 같은 공시는 다시 넣지 않음
    assert A.meta_get("last_superinvestors")


def test_consensus_combines_13f_ackman_and_evidence():
    SI.run(get=fake, only=["buffett"])
    # 에크먼은 ackman_13f 에서 읽는다
    A.x("INSERT INTO ackman_13f (filing_type, accession, filed_at, period, issuer, cusip, ticker, shares, value_usd, weight, put_call, change,"
        " collected_at) VALUES ('13F-HR', 'acc1', '2026-11-14', '2026-09-30', 'UBER', '90353T100', 'UBER', 10, 100, 0.2, '', 'increase', ?)", (A.now(),))
    E.add_card("Michael Burry says Uber is overvalued and he is short", "news_quote", tickers=["UBER"], source_name="Reuters", stance="bear",
               source_url_or_path="https://example.com/burry")
    c = SI.consensus("uber")
    by = {i["key"]: i for i in c["investors"]}
    assert by["ackman"]["holds"] and by["ackman"]["change"] == "increase" and by["ackman"]["score"] > 60
    assert by["buffett"]["holds"] and by["buffett"]["options"][0]["put_call"] == "Put"
    assert by["burry"]["score"] == -25 and by["burry"]["cards"][0]["stance"] == "bear" and not by["burry"]["holds"]
    assert by["klarman"]["score"] is None and by["klarman"]["label"] == "보유·발언 없음"
    assert c["n_signals"] == 3 and c["consensus"] == round(sum(by[k]["score"] for k in ("ackman", "buffett", "burry")) / 3)
    assert -100 <= c["consensus"] <= 100
    mrk = {i["key"]: i for i in SI.consensus("MRK")["investors"]}["buffett"]
    assert mrk["change"] == "exit" and mrk["score"] == -50
    with pytest.raises(ValueError):
        SI.consensus("")


def test_consensus_api_and_collect_track():
    from app.modules.ackman import router as R
    assert R.consensus("AAPL")["ticker"] == "AAPL"
    keys = {i["key"] for i in R.superinvestors()["investors"]}
    assert {"buffett", "ackman", "druckenmiller", "tepper", "klarman", "burry"} <= keys and len(keys) >= 30   # v67: 37명
    from fastapi import HTTPException
    with pytest.raises(HTTPException):
        R.consensus("TOO-LONG-TICKER-X")


# ---------------------------------------------------------------- 티커·기업명 검색
def _seed_names():
    from app.core.db import get_conn
    c = get_conn()
    with c:
        c.execute("INSERT INTO fin_universe (ticker, name, sector, indexes) VALUES ('MRK', 'Merck & Co.', 'Health Care', 'S&P500')")
        c.execute("INSERT INTO fin_universe (ticker, name, sector, indexes) VALUES ('AAPL', 'Apple Inc.', 'Information Technology', 'S&P500')")
        c.execute("INSERT INTO fin_universe (ticker, name, sector, indexes) VALUES ('APA', 'APA Corporation', 'Energy', 'S&P500')")
        c.execute("INSERT INTO fin_names (ticker, name) VALUES ('MRK', '머크')")
        c.execute("INSERT INTO fin_dossiers (ticker, status, created_by) VALUES ('MRK', '분석 중', 'byeong')")
    c.close()


def test_company_search_ticker_and_names_case_insensitive():
    from app.modules.finance import company_search as CS
    _seed_names()
    assert CS.search("mrk")[0]["ticker"] == "MRK"
    assert CS.search("MRK")[0]["dossier"] is True
    assert CS.search("머크")[0]["ticker"] == "MRK"
    assert CS.search("merck")[0]["ticker"] == "MRK"
    assert CS.search("APPLE")[0]["ticker"] == "AAPL"
    assert [c["ticker"] for c in CS.search("ap")][:2] == ["APA", "AAPL"]       # 티커 앞글자 맞음이 이름보다 먼저
    assert CS.search("없는회사이름") == []
    assert [c["ticker"] for c in CS.search("")] == ["MRK"]                       # 검색어 없으면 내 회사들만
    from app.modules.finance import router as FR
    assert FR.company_search("aapl", 5)["items"][0]["name_en"] == "Apple Inc."


def test_company_link_survives_missing_parts():
    from app.modules.finance import company_search as CS
    _seed_names()
    A.save_analysis("MRK", {"verdict": "Long", "conviction": 0.6, "score": {"Pass": 5, "Watch": 2, "Fail": 1}, "summary_ko": "요약"}, "gemini-4-neon", 0.01)
    d = CS.link("mrk")
    assert d["ticker"] == "MRK" and d["dossier"]["status"] == "분석 중" and d["ackman"]["verdict"] == "Long"
    assert d["consensus"]["score"] is None and d["evidence"]["bull"] == 0 and d["errors"] == []
    with pytest.raises(ValueError):
        CS.link("")


# ---------------------------------------------------------------- 화면 (브라우저 없이 코드 모양만 확인)
def test_screens_keep_open_state_and_new_menus():
    duel = (STATIC / "fin_duel.js").read_text(encoding="utf-8")
    ak = (STATIC / "fin_ackman.js").read_text(encoding="utf-8")
    build = (STATIC / "fin_build.js").read_text(encoding="utf-8")
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    lens = (STATIC / "fin_lens.js").read_text(encoding="utf-8")
    # ① 5초 새로고침이 에크먼 렌즈 칸을 닫던 것: 같은 종목이면 칸 DOM 을 떼었다 다시 끼움 + 열림 기억
    assert "replaceWith(n)" in duel and "panelOpen.ackman" in duel and 'data-sym="${esc(det.symbol)}"' in duel
    assert "keepUI" in ak and "orchestra.ackman.open" in ak and "data-akk" in ak
    # ③ 쟁점마다 열기/닫기 + 전체 펼치기/접기
    assert "dl-tbtn" in duel and "전체 펼치기" in duel and "전체 접기" in duel
    # ② 기업 보고서 맨 위 검색
    assert 'id="dz-q"' in html and "/company-search?q=" in (STATIC / "fin_dossier.js").read_text(encoding="utf-8")
    # ④ 퍼싱 스퀘어 · 컨센서스 하위 메뉴
    assert 'data-t="ps"' in build and 'data-t="cs"' in build and "fin_lens.js" in html
    assert "mountPershing" in ak and "/api/ackman/consensus/" in lens and "cs-track" in lens
