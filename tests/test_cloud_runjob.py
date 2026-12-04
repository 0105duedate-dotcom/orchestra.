"""v66 Cloud Run Job 장표 아침 신문 · 텔레그램 배달 · 장표 그림 동기화 — 네트워크 없이 (폴더 통로 · httpx.MockTransport).

노트북과 Job 을 '서로 다른 DB 파일 + 같은 가짜 버킷 폴더'로 흉내 낸다 (test_cloud_bridge 와 같은 방식).
"""
import json
import re
import sqlite3
from datetime import datetime
from pathlib import Path

import httpx
import pytest

from app.core import cloud_gate, db
from app.modules.cloud import bridge, delivery, media, runjob, storage
from app.modules.finance import paper, store

ROOT = Path(__file__).resolve().parents[1]
TOKEN = "123456:SECRET-TOKEN-xyz"
DAY = "2026-12-03"


class Machine:
    def __init__(self, base: Path, role: str):
        self.dir = base / role
        self.dir.mkdir(parents=True, exist_ok=True)
        self.db = self.dir / "orchestra.db"
        self.role = role

    def use(self, mp):
        mp.setattr(db, "DB_PATH", self.db)
        mp.setattr(db, "DATA_DIR", self.dir)
        mp.setenv("ORCHESTRA_CLOUD_ROLE", self.role)
        mp.setattr(bridge, "STATE", {"last": None, "error": None, "lease": None, "parked": False, "since": 0.0})
        cloud_gate.set_holding(False)
        if not self.db.exists():
            db.init_db()

    def rows(self, sql):
        c = sqlite3.connect(self.db)
        try:
            return c.execute(sql).fetchall()
        finally:
            c.close()


@pytest.fixture(autouse=True)
def clean(monkeypatch, tmp_path, temp_db):
    for k in ("CLOUD_BUCKET", "CLOUD_WORKER_FRESH", "PAPER_TELEGRAM", "PAPER_TELEGRAM_CHAT_ID", "RUNJOB_STEPS", "RUNJOB_MAX_MIN",
              "RUNJOB_FORCE", "TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID", "CLOUD_MEDIA"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("CLOUD_DRAIN_MAX_SEC", "0")
    monkeypatch.setattr(db, "DATA_DIR", tmp_path)
    monkeypatch.setattr(delivery, "STATE", {"running": False, "last": None})
    monkeypatch.setattr(runjob, "_trading_day", lambda: True)
    cloud_gate.set_holding(False)
    db.init_db()   # 서버가 켤 때처럼 (fin_settings · health_log)
    yield
    cloud_gate.set_holding(False)
    delivery._http = None


@pytest.fixture
def world(tmp_path, monkeypatch):
    bucket = storage.DirBackend(tmp_path / "bucket")
    monkeypatch.setattr(storage, "from_env", lambda: bucket)
    return bucket, Machine(tmp_path, "bridge"), Machine(tmp_path, "job")


def _note(body):
    c = db.get_conn()
    with c:
        c.execute("INSERT INTO notes (who, kind, body, stage) VALUES ('meta', '메모', ?, 'cloud')", (body,))
    c.close()


def _lease(bucket):
    data, _ = bucket.read(bridge.LEASE)
    return json.loads(data) if data else {}


STORY = {"headline": "엔비디아 실적 앞두고 반도체 강세", "one_line": "반도체가 끌고 금리는 쉬었다.",
         "lead": "밤사이 나스닥이 올랐다.\n반도체가 앞장섰다.",
         "companies": [{"symbol": "NVDA", "title": "실적 앞둔 엔비디아", "body": "지난 거래일 2% 올랐다."}],
         "sectors": [{"etf": "SMH", "title": "반도체", "body": "반도체 ETF 가 올랐다."}],
         "macro": {"title": "금리", "body": "10년물 금리는 그대로."}, "watch": ["12/05 고용 보고서"],
         "figures": [{"id": "own:moves", "place": "lead", "caption": "내 종목 등락"}]}


def _paper(day=DAY, story=STORY, tries=1, yt=True):
    figs = [{"id": "own:moves", "kind": "own", "type": "bars", "title": "내 종목 등락률", "unit": "%",
             "series": [{"label": "엔비디아", "value": 2.1}, {"label": "애플", "value": -0.8}], "source": "orchestra"},
            {"id": "own:index", "kind": "own", "type": "lines", "title": "지수 60일", "series": [{"label": "S&P 500", "values": [100, 101, 103]}], "source": "FRED"}]
    if yt:
        figs.append({"id": "yt:7", "kind": "yt", "title": "금리 장표", "source": "위폴 영상 화면", "url": "https://youtu.be/x?t=5s", "reading": "금리가 내림"})
    data = {"day": day, "cutoff": f"{day} 09:00:00", "since": "2026-12-02 09:00:00", "holdings": [], "figures": figs,
            "indices": [{"name": "S&P 500", "close": 6100.5, "change_pct": 0.8, "date": "2026-12-02"}],
            "heatmap": {"as_of": "2026-12-02", "avg": 0.5, "breadth": {"up": 300, "down": 200}, "source": "finviz",
                        "sectors": [{"name": "기술", "perf": 1.2, "pull_up": [{"t": "NVDA"}], "pull_down": []}]},
            "calendar": [{"date": "2026-12-05", "what": "고용 보고서"}]}
    c = paper._conn()
    with c:
        c.execute("INSERT OR REPLACE INTO fin_paper (day, cutoff, since, data, story, model, error, tries, made_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                  (day, data["cutoff"], data["since"], json.dumps(data, ensure_ascii=False), json.dumps(story, ensure_ascii=False) if story else None,
                   "groq/test", None, tries, f"{day} 09:01:00", f"{day} 09:01:00"))
    c.close()


def _fake_chart(tmp_path, monkeypatch):
    from app.modules.youtube import charts as YC
    img = tmp_path / "chart7.jpg"
    img.write_bytes(b"\xff\xd8\xff\xe0fakejpeg")
    monkeypatch.setattr(YC, "image_path", lambda cid: img if cid == 7 else (_ for _ in ()).throw(FileNotFoundError()))


class FakeTelegram:
    def __init__(self, fail=None):
        self.calls, self.fail = [], fail

    def __call__(self, req: httpx.Request):
        method = req.url.path.rsplit("/", 1)[-1]
        self.calls.append((method, req))
        if self.fail and method in self.fail:
            return httpx.Response(401, json={"ok": False, "error_code": 401, "description": "Unauthorized"})
        return httpx.Response(200, json={"ok": True, "result": {"message_id": len(self.calls)}})


def _telegram(monkeypatch, fail=None):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", TOKEN)
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "42")
    fake = FakeTelegram(fail)
    delivery._http = httpx.Client(transport=httpx.MockTransport(fake))
    return fake


# ---------------------------------------------------------------- 역할
def test_job_role_is_separate_lease_owner(monkeypatch):
    monkeypatch.setenv("ORCHESTRA_CLOUD_ROLE", "job")
    assert cloud_gate.role() == "job" and bridge.me() == "job"
    assert not cloud_gate.jobs_allowed()               # 임대를 잡기 전에는 닫힘
    monkeypatch.setenv("ORCHESTRA_CLOUD_ROLE", "worker")
    assert bridge.me() == "worker"
    monkeypatch.delenv("ORCHESTRA_CLOUD_ROLE")
    assert bridge.me() == "local" and cloud_gate.jobs_allowed()


# ---------------------------------------------------------------- 노트북 → Job → 노트북 (로컬 DB 동기화)
def test_job_full_cycle_syncs_back_to_laptop(world, monkeypatch):
    bucket, laptop, job = world
    laptop.use(monkeypatch)
    _note("노트북에서 쓴 메모")
    assert bridge.tick(backend=bucket)["action"] == "acquired"           # 첫 스냅숏 올림
    bridge.release(bucket, reason="노트북 덮음", drain=False)
    assert _lease(bucket)["owner"] == ""
    seq0 = _lease(bucket)["seq"]

    job.use(monkeypatch)
    seen = {}

    def fake_paper():
        seen["note"] = job.rows("SELECT body FROM notes WHERE body = '노트북에서 쓴 메모'")
        _paper()
        return {"day": DAY, "story": True}
    monkeypatch.setattr(runjob, "RUNNERS", {**runjob.RUNNERS, "paper": fake_paper, "deliver": lambda: {"sent": ["summary"]}})
    rep = runjob.run_once(["paper", "deliver"])
    assert rep["action"] == "ran" and rep["ok"], rep
    assert seen["note"]                                               # 노트북 DB 를 받아서 일함
    assert rep["steps"]["paper"]["ok"] and rep["release"]["ok"]
    lease = _lease(bucket)
    assert lease["owner"] == "" and lease["released_by"] == "job" and lease["seq"] > seq0
    assert json.loads(bucket.read("runs/latest.json")[0])["action"] == "ran"

    laptop.use(monkeypatch)
    r = bridge.tick(backend=bucket)
    assert r["action"] == "acquired" and r["pulled"]                  # 노트북이 켜지면 Job 의 사본을 받음
    assert laptop.rows(f"SELECT day FROM fin_paper WHERE day = '{DAY}'")   # Job 이 만든 신문이 노트북 DB 로


def test_job_skips_when_laptop_holds(world, monkeypatch):
    bucket, laptop, job = world
    laptop.use(monkeypatch)
    bridge.tick(backend=bucket)
    job.use(monkeypatch)
    ran = []
    monkeypatch.setattr(runjob, "RUNNERS", {k: (lambda k=k: ran.append(k) or {}) for k in runjob.RUNNERS})
    rep = runjob.run_once()
    assert rep["action"] == "skip" and rep["lease"] == "idle" and not ran
    assert _lease(bucket)["owner"] == "local"


def test_job_never_works_on_empty_bucket(world, monkeypatch):
    bucket, _, job = world
    job.use(monkeypatch)
    rep = runjob.run_once(["paper"])
    assert rep["action"] == "skip" and rep["lease"] == "no_snapshot"


def test_job_without_bucket(monkeypatch):
    monkeypatch.setenv("ORCHESTRA_CLOUD_ROLE", "job")
    rep = runjob.run_once(["paper"])
    assert rep["action"] == "no_bucket" and not rep["ok"]


def _seed(bucket, laptop, monkeypatch):
    laptop.use(monkeypatch)
    bridge.tick(backend=bucket)
    bridge.release(bucket, reason="덮음", drain=False)


def test_job_step_failure_does_not_stop_others_and_holiday_skip(world, monkeypatch):
    bucket, laptop, job = world
    _seed(bucket, laptop, monkeypatch)
    job.use(monkeypatch)
    ran = []

    def boom():
        raise RuntimeError("뉴스 막힘")
    monkeypatch.setattr(runjob, "RUNNERS", {**{k: (lambda k=k: ran.append(k) or {}) for k in runjob.RUNNERS}, "news": boom})
    monkeypatch.setattr(runjob, "_trading_day", lambda: False)
    rep = runjob.run_once(["news", "narrative", "briefing", "paper", "deliver"])
    assert rep["steps"]["news"]["ok"] is False and "뉴스 막힘" in rep["steps"]["news"]["error"]
    assert ran == ["narrative"]                                       # 휴장일: 사전 정리·신문·배달은 쉼
    assert all(rep["steps"][k] == {"skip": "휴장일"} for k in ("briefing", "paper", "deliver"))
    assert not rep["ok"] and _lease(bucket)["owner"] == ""
    hl = job.rows("SELECT source, level FROM health_log WHERE source = 'cloud.runjob'")
    assert ("cloud.runjob", "error") in hl


def test_job_skips_optional_steps_when_out_of_time(world, monkeypatch):
    bucket, laptop, job = world
    _seed(bucket, laptop, monkeypatch)
    job.use(monkeypatch)
    monkeypatch.setenv("RUNJOB_MAX_MIN", "1")
    t = iter(range(0, 10_000, 100))
    ran = []
    monkeypatch.setattr(runjob, "RUNNERS", {k: (lambda k=k: ran.append(k) or {}) for k in runjob.RUNNERS})
    rep = runjob.run_once(["paper", "deliver", "all"], clock=lambda: float(next(t)))
    assert ran == ["paper", "deliver"] and rep["steps"]["all"] == {"skip": "시간 모자람"}


def test_job_hands_back_when_laptop_asks(world, monkeypatch):
    bucket, laptop, job = world
    _seed(bucket, laptop, monkeypatch)
    job.use(monkeypatch)
    ran = []

    def first():
        ran.append("indices")
        data, gen = bucket.read(bridge.LEASE)          # 그새 노트북이 켜져 돌려 달라고 함
        bucket.write(bridge.LEASE, json.dumps({**json.loads(data), "want": "local", "want_at": __import__("time").time()}).encode(), if_generation=gen)
        return {}
    monkeypatch.setattr(runjob, "RUNNERS", {**{k: (lambda k=k: ran.append(k) or {}) for k in runjob.RUNNERS}, "indices": first})
    rep = runjob.run_once(["indices", "paper", "deliver"])
    assert ran == ["indices"] and "임대를 넘김" in rep["stopped"]
    assert _lease(bucket)["owner"] == "" and not cloud_gate.holding()


# ---------------------------------------------------------------- 장표 신문 HTML
def test_render_html_has_charts_and_no_advice(tmp_path, monkeypatch):
    _fake_chart(tmp_path, monkeypatch)
    _paper()
    page = delivery.render_html(DAY)
    assert "엔비디아 실적 앞두고 반도체 강세" in page and "제 1호" in page
    assert page.count("<svg") >= 3                       # 내 종목 막대 · 지수 선 · 시장 지도 섹터
    assert "data:image/jpeg;base64," in page              # 검사 통과 장표 그림을 박아 넣음
    assert "사거나 팔라는 뜻이 아니며" in page
    assert "<script" not in page


def test_render_html_without_story_and_missing_picture(monkeypatch):
    _paper(story=None, yt=True)                           # 기사 못 씀 · 그림 파일 없음(클라우드에서 못 받음)
    page = delivery.render_html(DAY)
    assert "재료만" in page and "data:image" not in page
    assert delivery.render_html("1999-01-01") is None


# ---------------------------------------------------------------- 텔레그램 배달
def test_deliver_sends_summary_html_photo_and_stores(tmp_path, monkeypatch):
    bucket = storage.DirBackend(tmp_path / "bucket")
    _fake_chart(tmp_path, monkeypatch)
    _paper()
    fake = _telegram(monkeypatch)
    r = delivery.deliver(DAY, backend=bucket)
    assert r["ok"] and r["sent"] == ["summary", "html", "photo"], r
    methods = [m for m, _ in fake.calls]
    assert methods == ["sendMessage", "sendDocument", "sendPhoto"]
    msg = json.loads(fake.calls[0][1].content)
    assert msg["chat_id"] == "42" and "엔비디아 실적" in msg["text"] and len(msg["text"]) <= delivery.TG_LIMIT
    assert b"orchestra_paper_2026-12-03.html" in fake.calls[1][1].content
    assert bucket.read(f"papers/{DAY}.html")[0].startswith(b"<!doctype html>")
    assert bucket.read("papers/latest.html")[0]
    assert delivery.delivered(DAY)["sent"] == ["summary", "html", "photo"]
    again = delivery.deliver(DAY, backend=bucket)          # 같은 날은 한 번
    assert again.get("already") and len(fake.calls) == 3


def test_deliver_failure_hides_token_and_counts(monkeypatch):
    _paper()
    _telegram(monkeypatch, fail={"sendMessage"})
    monkeypatch.setenv("ORCHESTRA_CLOUD_ROLE", "job")
    r = delivery.deliver(DAY)
    assert not r["ok"] and "401" in r["error"] and TOKEN not in json.dumps(r, ensure_ascii=False)
    assert not delivery.delivered(DAY)
    assert store.get_setting(delivery.FAIL_KEY)[DAY] == 1
    now = datetime(2026, 12, 3, 9, 30)
    assert delivery.due(now)                              # 3번까지는 다시
    for _ in range(2):
        delivery.deliver(DAY)
    assert not delivery.due(now)
    c = sqlite3.connect(db.DB_PATH)
    rows = c.execute("SELECT reason FROM health_log WHERE source = 'cloud.deliver'").fetchall()
    c.close()
    assert rows and all(TOKEN not in (x[0] or "") for x in rows)


def test_deliver_network_error_hides_token(monkeypatch):
    _paper()
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", TOKEN)
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "42")

    def down(req):
        raise httpx.ConnectError(f"cannot reach {req.url}")
    delivery._http = httpx.Client(transport=httpx.MockTransport(down))
    r = delivery.deliver(DAY)
    assert not r["ok"] and TOKEN not in r["error"] and "***" in r["error"]


def test_due_rules(monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", TOKEN)
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "42")
    now = datetime(2026, 12, 3, 9, 30)
    monkeypatch.delenv("ORCHESTRA_CLOUD_ROLE", raising=False)
    _paper()
    assert not delivery.enabled() and not delivery.due(now)     # 노트북 기본은 예전 그대로 (안 보냄)
    monkeypatch.setenv("PAPER_TELEGRAM", "1")
    assert delivery.due(now)
    monkeypatch.delenv("PAPER_TELEGRAM")
    monkeypatch.setenv("ORCHESTRA_CLOUD_ROLE", "worker")
    assert delivery.enabled() and delivery.due(now)
    _paper(story={**STORY, "missing": ["경제면"]}, tries=1)       # 못 쓴 면이 남음 → 다시 쓰기를 기다림
    assert not delivery.due(now)
    assert not delivery.due(datetime(2026, 12, 3, 11, 5))      # v68: 신문이 11:00 이라 11시대엔 아직 다시 쓰기를 기다림
    assert delivery.due(datetime(2026, 12, 3, 13, 5))          # 신문 시각 + 2시간(13시)이 지나면 있는 그대로
    _paper(story={**STORY, "missing": ["경제면"]}, tries=paper.STORY_TRIES)
    assert delivery.due(now)
    assert not delivery.due(datetime(2026, 12, 4, 9, 30))      # 그날 호가 없음
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN")
    assert not delivery.due(now)


def test_scheduler_loop_calls_delivery():
    src = (ROOT / "app/modules/finance/scheduler.py").read_text(encoding="utf-8")
    assert "delivery.maybe()" in src


# ---------------------------------------------------------------- 장표 그림 동기화
def test_media_push_pull_roundtrip(tmp_path, monkeypatch):
    bucket = storage.DirBackend(tmp_path / "bucket")
    a, b = tmp_path / "a", tmp_path / "b"
    for d in (a, b):
        d.mkdir()
        monkeypatch.setattr(db, "DB_PATH", d / "o.db")
        c = sqlite3.connect(d / "o.db")
        c.execute("CREATE TABLE yt_charts (id INTEGER PRIMARY KEY, image TEXT, done_at TEXT)")
        c.execute("INSERT INTO yt_charts (image, done_at) VALUES ('11.jpg', datetime('now','localtime')), ('old.jpg', '2020-01-01 00:00:00'), ('../x.jpg', datetime('now','localtime'))")
        c.commit()
        c.close()
    (a / "yt_charts").mkdir()
    (a / "yt_charts" / "11.jpg").write_bytes(b"jpg11")
    (a / "yt_charts" / "old.jpg").write_bytes(b"old")
    monkeypatch.setattr(db, "DB_PATH", a / "o.db")
    monkeypatch.setattr(db, "DATA_DIR", a)
    assert media.push(bucket) == {"sent": 1, "bytes": 5}            # 최근 것만 · 경로 탈출 거름
    assert media.push(bucket)["sent"] == 0                           # 이미 올린 것은 다시 안 올림
    monkeypatch.setattr(db, "DB_PATH", b / "o.db")
    monkeypatch.setattr(db, "DATA_DIR", b)
    assert media.pull(bucket)["got"] == 1
    assert (b / "yt_charts" / "11.jpg").read_bytes() == b"jpg11"
    monkeypatch.setenv("CLOUD_MEDIA", "0")
    assert media.pull(bucket)["skipped"] == "off"


def test_media_failure_is_safe(monkeypatch):
    class Broken:
        def read(self, name):
            raise storage.StorageError("막힘")
    assert media.safe(Broken(), "push") == {"error": "StorageError"}


# ---------------------------------------------------------------- API · 배포 파일
def test_api_paper_html_and_delivery(monkeypatch):
    from fastapi.testclient import TestClient
    from app.main import app
    monkeypatch.delenv("ORCHESTRA_CLOUD_ROLE", raising=False)
    c = TestClient(app)
    assert c.get("/api/cloud/paper.html", params={"day": "1999-01-01"}).status_code == 404
    _paper()
    r = c.get("/api/cloud/paper.html", params={"day": DAY})
    assert r.status_code == 200 and "<svg" in r.text
    d = c.get("/api/cloud/delivery").json()
    assert d["enabled"] is False and "telegram" in d and isinstance(d["delivered"], dict)   # 노트북 기본은 안 보냄
    assert c.post("/api/cloud/deliver", params={"day": "1999-01-01"}).status_code == 404


def test_runjob_deploy_files_free_tier_and_no_secrets():
    d = ROOT / "deploy" / "gcp"
    sh = (d / "deploy_runjob.sh").read_text(encoding="utf-8")
    for must in ("--max-retries=0", "--parallelism=1", "us-central1", "Asia/Seoul", "--set-secrets", "orchestra-paper-morning",
                 "keepCount", "--no-versioning", "git -C \"$ROOT\" archive HEAD"):
        assert must in sh, must
    assert re.search(r'case "\$REGION" in us-west1\|us-central1\|us-east1', sh)
    assert re.search(r'case "\$MEM" in 512Mi\|1Gi\|2Gi', sh) and '-gt 3600' in sh
    assert not re.search(r"(cat|source|cp|scp|\.)\s[^\n]*[\s/\"']\.env\b", sh)      # 노트북 .env 를 읽거나 보내지 않음
    dock = (d / "runjob" / "Dockerfile").read_text(encoding="utf-8")
    assert "app.modules.cloud.runjob" in dock and "ORCHESTRA_CLOUD_ROLE=job" in dock and "test ! -e /app/.env" in dock
    req = (d / "runjob" / "requirements-job.txt").read_text(encoding="utf-8")
    assert "httpx" in req and "claude-agent-sdk" not in req
    ex = (d / "worker.env.example").read_text(encoding="utf-8")
    assert "TELEGRAM_BOT_TOKEN=\n" in ex and "ENABLE_VERTEX=0" in ex
