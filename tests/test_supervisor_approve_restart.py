"""v76.1 /approve 승인 커밋 뒤 서버 다시 켜기 — 'amzn 빼기 Not Found'(서버가 옛 코드로 떠 있음) 재발 막기. 네트워크·git·LLM 없음."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import auto_supervisor as SUP  # noqa: E402


def _sup(tmp_path, monkeypatch, task_extra, porcelain):
    monkeypatch.setattr(SUP, "TASKS_FILE", tmp_path / "build_tasks.json")
    monkeypatch.setattr(SUP, "STATE_FILE", tmp_path / "build_state.json")
    monkeypatch.setattr(SUP, "log", lambda *a, **k: None)
    monkeypatch.setattr(SUP, "git", lambda *a, **k: porcelain if a[:1] == ("status",) else "abc123\n")
    restarts = []
    monkeypatch.setattr(SUP, "restart_server", lambda: restarts.append(1))
    tasks = [{"id": "s1", "title": "히트맵 빼기", "goal": "g", **task_extra}, {"id": "s2", "title": "다음", "goal": "g"}]
    (tmp_path / "build_tasks.json").write_text(json.dumps({"tasks": tasks}), encoding="utf-8")
    s = SUP.Supervisor(None)
    s.st.set(status="WAITING_FOR_USER", step=0, pending={"kind": "REVIEW"}, last_summary="요약")
    monkeypatch.setattr(s, "say", lambda t: None)
    monkeypatch.setattr(s, "commit", lambda title, body: "deadbeefcafe")
    return s, restarts


def test_approve_adhoc_app_change_restarts_server(tmp_path, monkeypatch):
    s, restarts = _sup(tmp_path, monkeypatch, {"adhoc": True}, " M app/modules/finance/router.py\n M docs/modules/finance.md\n")
    s.handle("/approve")
    assert restarts == [1] and s.st["step"] == 1


def test_approve_docs_only_no_restart(tmp_path, monkeypatch):
    s, restarts = _sup(tmp_path, monkeypatch, {"adhoc": True}, " M docs/modules/finance.md\n")
    s.handle("/approve")
    assert restarts == [] and s.st["step"] == 1


def test_approve_restart_on_done(tmp_path, monkeypatch):
    s, restarts = _sup(tmp_path, monkeypatch, {"restart_on_done": True}, " M docs/x.md\n")
    s.handle("/approve")
    assert restarts == [1]


def test_touches_app():
    assert SUP._touches_app(" M app/static/fin_portfolio.js\n")
    assert SUP._touches_app("?? config/ib_sources.json\n")
    assert not SUP._touches_app(" M scripts/build_tasks.json\n M tests/x.py\n")
    assert not SUP._touches_app("")


def test_static_not_found_hint():
    js = (ROOT / "app" / "static" / "fin_portfolio.js").read_text(encoding="utf-8")
    code = js[js.index("async function removeExtra"):js.index("async function saveManual")]
    assert "not found" in code and "업데이트 적용" in code
    assert code.count("{") == code.count("}") and code.count("(") == code.count(")") and code.count("`") % 2 == 0
