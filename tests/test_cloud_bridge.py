"""v62 클라우드 워커 · GCS DB 동기화 브리지 — 네트워크 없이 폴더 통로(DirBackend)와 가짜 HTTP 로만.

노트북과 워커를 '서로 다른 DB 파일 + 같은 가짜 버킷 폴더'로 흉내 낸다.
"""
import gzip
import json
import re
import sqlite3
from pathlib import Path

import httpx
import pytest

from app.core import cloud_gate, db
from app.modules.cloud import bridge, storage, sync
from app.modules.evidence import store as ev

ROOT = Path(__file__).resolve().parents[1]
T0 = 1_800_000_000.0


class Machine:
    def __init__(self, base: Path, role: str):
        self.dir = base / role
        self.dir.mkdir(parents=True, exist_ok=True)
        self.db = self.dir / "orchestra.db"
        self.role = role

    def use(self, mp):
        mp.setattr(db, "DB_PATH", self.db)
        mp.setenv("ORCHESTRA_CLOUD_ROLE", self.role)
        if not self.db.exists():
            db.init_db()

    def rows(self, sql):
        c = sqlite3.connect(self.db)
        try:
            return c.execute(sql).fetchall()
        finally:
            c.close()


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    for k in ("CLOUD_BUCKET", "CLOUD_WORKER_FRESH", "CLOUD_MONTH_OPS_A", "CLOUD_PUSH_MIN"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(bridge, "STATE", {"last": None, "error": None, "lease": None, "parked": False, "since": T0})
    monkeypatch.setenv("CLOUD_DRAIN_MAX_SEC", "0")
    cloud_gate.set_holding(False)
    yield
    cloud_gate.set_holding(False)


@pytest.fixture
def world(tmp_path, monkeypatch):
    bucket = storage.DirBackend(tmp_path / "bucket")
    laptop = Machine(tmp_path, "bridge")
    worker = Machine(tmp_path, "worker")
    return bucket, laptop, worker


def _note(body):
    c = db.get_conn()
    with c:
        c.execute("INSERT INTO notes (who, kind, body, stage) VALUES ('byeong', '메모', ?, 'cloud')", (body,))
    c.close()


def _lease(bucket):
    data, _ = bucket.read(bridge.LEASE)
    return json.loads(data) if data else {}


# ---------------------------------------------------------------- 기본은 예전 그대로
def test_default_role_local_changes_nothing(monkeypatch):
    monkeypatch.delenv("ORCHESTRA_CLOUD_ROLE", raising=False)
    assert cloud_gate.role() == "local"
    assert cloud_gate.jobs_allowed()            # 문이 늘 열림
    assert bridge.tick() == {"action": "off"}
    bridge.start()
    assert bridge._thread is None or not bridge._thread.is_alive()


def test_bridge_without_bucket_keeps_gate_closed(monkeypatch):
    monkeypatch.setenv("ORCHESTRA_CLOUD_ROLE", "bridge")
    assert bridge.tick()["action"] == "no_bucket"
    assert not cloud_gate.jobs_allowed()


# ---------------------------------------------------------------- 통로
def test_dir_backend_generation_precondition(tmp_path):
    b = storage.DirBackend(tmp_path)
    assert b.read("x.json") == (None, 0)
    g = b.write("x.json", b"1", if_generation=0)
    assert g == 1
    with pytest.raises(storage.Conflict):
        b.write("x.json", b"2", if_generation=0)       # 그새 누가 썼다
    assert b.write("x.json", b"2", if_generation=1) == 2
    assert b.read("x.json") == (b"2", 2)


def test_gcs_backend_http_shapes_and_no_token_leak():
    seen = []

    def handler(req: httpx.Request):
        seen.append(req)
        assert req.headers["Authorization"] == "Bearer SECRET-TOKEN-123"
        if req.method == "GET" and "missing" in str(req.url):
            return httpx.Response(404)
        if req.method == "GET":
            return httpx.Response(200, content=b'{"owner":"worker"}', headers={"x-goog-generation": "77"})
        if "ifGenerationMatch=5" in str(req.url):
            return httpx.Response(412)
        if "boom" in str(req.url):
            return httpx.Response(500, text="Bearer SECRET-TOKEN-123 internal")
        return httpx.Response(200, json={"generation": "78"})

    b = storage.GcsBackend("my-bucket", "orchestra/", client=httpx.Client(transport=httpx.MockTransport(handler)),
                           token=lambda: "SECRET-TOKEN-123")
    assert b.read("missing.json") == (None, 0)
    assert b.read("lease.json") == (b'{"owner":"worker"}', 77)
    assert "orchestra%2Flease.json" in str(seen[-1].url)
    assert b.write("lease.json", b"{}", if_generation=0) == 78
    assert "ifGenerationMatch=0" in str(seen[-1].url)
    with pytest.raises(storage.Conflict):
        b.write("lease.json", b"{}", if_generation=5)
    with pytest.raises(storage.StorageError) as ei:
        b.write("boom.json", b"{}")
    assert "SECRET" not in str(ei.value)          # 오류 글에 토큰이 새지 않음


def test_from_env(monkeypatch, tmp_path):
    assert storage.from_env() is None
    monkeypatch.setenv("CLOUD_BUCKET", f"dir:{tmp_path}")
    assert isinstance(storage.from_env(), storage.DirBackend)
    monkeypatch.setenv("CLOUD_BUCKET", "gs://orch-bkt")
    monkeypatch.setenv("CLOUD_PREFIX", "x")
    b = storage.from_env()
    assert isinstance(b, storage.GcsBackend) and b.bucket == "orch-bkt" and b.prefix == "x/"


# ---------------------------------------------------------------- 스냅숏
def test_snapshot_roundtrip_and_backup(world, monkeypatch):
    bucket, laptop, worker = world
    laptop.use(monkeypatch)
    _note("노트북에서 쓴 메모")
    sync.push(bucket, 1, "local")
    raw = gzip.decompress(bucket.read(sync.SNAP)[0])
    assert raw[:15] == b"SQLite format 3"

    worker.use(monkeypatch)
    _note("워커의 옛 메모")
    r = sync.restore(bucket, 1)
    assert r["seq"] == 1 and r["backup"]
    bodies = [x[0] for x in worker.rows("SELECT body FROM notes WHERE stage='cloud'")]
    assert bodies == ["노트북에서 쓴 메모"]
    assert Path(r["backup"]).exists()            # 덮어쓰기 전 DB 는 backups 에 남음
    assert sync.load_state()["seq"] == 1
    assert not sync.db_changed()                 # 받은 직후엔 '바뀜' 아님 (바로 다시 올리지 않게)


def test_restore_rejects_broken_snapshot(world, monkeypatch):
    bucket, laptop, worker = world
    worker.use(monkeypatch)
    _note("지켜야 할 메모")
    bucket.write(sync.SNAP, gzip.compress(b"not a database at all" * 100))
    with pytest.raises(Exception):
        sync.restore(bucket, 3)
    assert worker.rows("SELECT body FROM notes WHERE stage='cloud'") == [("지켜야 할 메모",)]


def test_usage_counter_and_slowdown(world, monkeypatch):
    bucket, laptop, worker = world
    laptop.use(monkeypatch)
    monkeypatch.setenv("CLOUD_MONTH_OPS_A", "3")
    assert bridge._push_min() == 180               # 노트북 기본 3시간
    sync.count(ops_a=3, down=10)
    u = sync.usage()
    assert u["ops_a"] == 3 and u["ops_a_over"]
    assert bridge._push_min() == 360               # 무료 몫을 넘으면 6시간에 한 번으로


# ---------------------------------------------------------------- 교대
def test_full_handoff_laptop_to_worker_and_back(world, monkeypatch):
    bucket, laptop, worker = world

    # 1) 노트북이 처음 켜짐 → 빈 임대를 잡고 바탕 스냅숏을 바로 올림
    laptop.use(monkeypatch)
    _note("내 포트폴리오 설정")
    r = bridge.tick(T0, bucket)
    assert r["action"] == "acquired" and r["first_push"]["ok"]
    assert cloud_gate.jobs_allowed()
    assert _lease(bucket)["owner"] == "local" and _lease(bucket)["seq"] == 1

    # 2) 워커는 노트북이 살아 있는 동안 쉼
    worker.use(monkeypatch)
    assert bridge.tick(T0 + 60, bucket)["action"] == "idle"
    assert not cloud_gate.jobs_allowed()

    # 3) 노트북이 꺼지며 놓음 → 워커가 잡고 스냅숏을 받음
    laptop.use(monkeypatch)
    cloud_gate.set_holding(True)
    _note("끄기 직전 메모")
    out = bridge.release(bucket, reason="서버 끔", drain=False)
    assert out["ok"] and out["push"]["seq"] == 2
    worker.use(monkeypatch)
    r = bridge.tick(T0 + 120, bucket)
    assert r == {"action": "acquired", "pulled": True}
    assert cloud_gate.jobs_allowed()
    assert {b for (b,) in worker.rows("SELECT body FROM notes WHERE stage='cloud'")} == {"내 포트폴리오 설정", "끄기 직전 메모"}

    # 4) 워커가 아침 신문을 만듦
    c = db.get_conn()
    with c:
        c.execute("CREATE TABLE IF NOT EXISTS fin_paper_t (day TEXT PRIMARY KEY, story TEXT)")
        c.execute("INSERT INTO fin_paper_t VALUES ('2026-12-02', '아침 신문')")
    c.close()
    ev.log_health("cloud.test", "info", reason="워커 근거 수집")

    # 5) 노트북이 다시 켜짐 → 돌려 달라고 함 (아직 문은 닫힘)
    laptop.use(monkeypatch)
    cloud_gate.set_holding(False)
    assert bridge.tick(T0 + 200, bucket)["action"] == "asked"
    assert not cloud_gate.jobs_allowed()
    assert _lease(bucket)["want"] == "local"

    # 6) 워커가 다음 차례에 스냅숏을 올리고 놓음
    worker.use(monkeypatch)
    cloud_gate.set_holding(True)
    r = bridge.tick(T0 + 260, bucket)
    assert r["action"] == "released" and r["push"]["seq"] == 3
    assert not cloud_gate.jobs_allowed()
    # 놓은 뒤에도 노트북이 오는 중이면 워커는 다시 잡지 않음
    assert bridge.tick(T0 + 300, bucket)["action"] == "yield"

    # 7) 노트북이 잡고 워커의 신문·근거를 받음
    laptop.use(monkeypatch)
    r = bridge.tick(T0 + 320, bucket)
    assert r == {"action": "acquired", "pulled": True}
    assert cloud_gate.jobs_allowed()
    assert laptop.rows("SELECT story FROM fin_paper_t") == [("아침 신문",)]
    assert laptop.rows("SELECT count(*) FROM health_log WHERE source='cloud.test'") == [(1,)]
    assert "want" not in _lease(bucket)


def test_worker_takes_over_when_laptop_silent(world, monkeypatch):
    bucket, laptop, worker = world
    laptop.use(monkeypatch)
    assert bridge.tick(T0, bucket)["action"] == "acquired"     # 그리고 노트북이 덮개를 닫아 소식이 끊김
    worker.use(monkeypatch)
    assert bridge.tick(T0 + 30 * 60, bucket)["action"] == "idle"          # 아직 45분 안
    r = bridge.tick(T0 + 46 * 60, bucket)
    assert r["action"] == "acquired" and r["pulled"]
    assert _lease(bucket)["owner"] == "worker"
    assert ev.pipeline_health(24 * 365 * 10)["sources"]["cloud.bridge"]["warn"] >= 1   # '이어받음' 경고


def test_worker_never_starts_on_empty_bucket(world, monkeypatch):
    bucket, laptop, worker = world
    worker.use(monkeypatch)
    assert bridge.tick(T0, bucket)["action"] == "no_snapshot"     # 보유 종목도 없는 빈 DB 로 일하지 않음
    assert not cloud_gate.jobs_allowed()
    assert _lease(bucket) == {}


def test_holder_renews_heartbeat_and_pushes_when_due(world, monkeypatch):
    bucket, laptop, worker = world
    laptop.use(monkeypatch)
    bridge.tick(T0, bucket)
    seq = _lease(bucket)["seq"]
    monkeypatch.setattr(sync, "db_changed", lambda: False)
    assert bridge.tick(T0 + 60, bucket)["action"] == "hold"
    assert bridge.tick(T0 + 16 * 60, bucket)["action"] == "heartbeat"
    assert _lease(bucket)["heartbeat"] == T0 + 16 * 60
    monkeypatch.setattr(sync, "db_changed", lambda: True)
    monkeypatch.setattr(sync, "load_state", lambda: {"seq": seq, "last_push_at": T0 - 4 * 3600})
    monkeypatch.setattr(sync, "push", lambda b, s, by: {"bytes": 1, "seq": s})
    r = bridge.tick(T0 + 17 * 60, bucket)
    assert r["action"] == "pushed" and _lease(bucket)["seq"] == seq + 1


def test_release_park_and_claim(world, monkeypatch):
    bucket, laptop, worker = world
    laptop.use(monkeypatch)
    bridge.tick(T0, bucket)
    out = bridge.release(bucket, reason="화면", drain=False, park=True)
    assert out["ok"] and not cloud_gate.jobs_allowed()
    assert bridge.tick(T0 + 60, bucket)["action"] == "parked"    # 맡긴 뒤엔 스스로 다시 잡지 않음
    worker.use(monkeypatch)
    assert bridge.tick(T0 + 120, bucket)["action"] == "acquired"


def test_storage_failure_never_raises_and_is_logged(world, monkeypatch):
    bucket, laptop, worker = world
    laptop.use(monkeypatch)

    class Down:
        def read(self, name):
            raise storage.StorageError("연결 끊김")

    r = bridge.tick(T0, Down())
    assert r["action"] == "error"
    assert not cloud_gate.jobs_allowed()
    assert ev.pipeline_health()["sources"]["cloud.bridge"]["error"] == 1


def test_laptop_offline_too_long_runs_locally(world, monkeypatch):
    bucket, laptop, worker = world
    laptop.use(monkeypatch)
    monkeypatch.setitem(bridge.STATE, "since", 0)          # 켠 지 오래됨, 한 번도 닿지 못함

    class Down:
        def read(self, name):
            raise storage.StorageError("핫스팟 끊김")

    bridge.tick(T0, Down())
    assert cloud_gate.jobs_allowed()                       # 아침 신문은 노트북에서라도


def test_busy_lists_running_jobs(monkeypatch):
    from app.modules.finance import paper
    monkeypatch.setitem(paper.STATE, "running", True)
    assert "paper" in bridge.busy()


# ---------------------------------------------------------------- 정기 일 루프가 문을 봄
def test_job_loops_check_gate():
    for rel in ("app/modules/finance/scheduler.py", "app/modules/evidence/ib_collect.py", "app/modules/youtube/worker.py"):
        src = (ROOT / rel).read_text(encoding="utf-8")
        assert "cloud_gate.jobs_allowed()" in src, rel


def test_api_status_and_local_guard(monkeypatch):
    from fastapi.testclient import TestClient
    from app.main import app
    monkeypatch.delenv("ORCHESTRA_CLOUD_ROLE", raising=False)
    c = TestClient(app)          # lifespan 은 돌리지 않음 (with 없이)
    s = c.get("/api/cloud/status").json()
    assert s["role"] == "local" and s["jobs_allowed"] is True
    assert c.post("/api/cloud/push").status_code == 400
    assert c.get("/api/evidence/health").status_code == 200       # 기존 API 그대로


def test_worker_once_without_bucket(monkeypatch, capsys):
    from app.modules.cloud import worker
    monkeypatch.setenv("ORCHESTRA_CLOUD_ROLE", "worker")
    monkeypatch.setattr(worker, "load_dotenv", lambda *a, **k: None)
    assert worker.main(["--once"]) == 1             # 버킷이 없으면 실패로 알림 (일은 시작 안 함)
    monkeypatch.setenv("CLOUD_WORKER_JOBS", "finance, youtube,bogus")
    assert worker.jobs() == ["finance", "youtube"]


# ---------------------------------------------------------------- 배포 파일
def test_deploy_files_free_tier_and_no_secrets():
    d = ROOT / "deploy" / "gcp"
    names = {p.name for p in d.iterdir()}
    assert {"deploy.sh", "setup_vm.sh", "push_code.sh", "update_worker.sh", "orchestra-worker.service", "worker.env.example"} <= names
    dep = (d / "deploy.sh").read_text(encoding="utf-8")
    assert "e2-micro" in dep and "pd-standard" in dep and "us-central1" in dep
    for sh in ("deploy.sh", "push_code.sh", "update_worker.sh", "setup_vm.sh"):     # 노트북 .env 를 읽거나 보내는 줄이 없음
        assert not re.search(r"(cat|source|cp|scp|\.)\s[^\n]*[\s/\"']\.env\b", (d / sh).read_text(encoding="utf-8")), sh
    svc = (d / "orchestra-worker.service").read_text(encoding="utf-8")
    assert "app.modules.cloud.worker" in svc and "EnvironmentFile=/etc/orchestra/worker.env" in svc
    for line in (d / "worker.env.example").read_text(encoding="utf-8").splitlines():
        if re.match(r"^[A-Z_]*(KEY|TOKEN|SECRET)[A-Z_]*=", line):
            assert line.split("=", 1)[1].strip() == "", line        # 양식에 값 없음
    assert "ENABLE_VERTEX=0" in (d / "worker.env.example").read_text(encoding="utf-8")
