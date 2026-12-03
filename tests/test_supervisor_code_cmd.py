"""v66.1 감독관 /code 명령 · 코드 작업 우선 분류 (임시 파일, 네트워크·LLM·git 없음)."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import auto_supervisor as SUP  # noqa: E402


def _sup(tmp_path, monkeypatch, status="DONE"):
    monkeypatch.setattr(SUP, "TASKS_FILE", tmp_path / "build_tasks.json")
    monkeypatch.setattr(SUP, "STATE_FILE", tmp_path / "build_state.json")
    monkeypatch.setattr(SUP, "log", lambda *a, **k: None)
    monkeypatch.setattr(SUP, "git", lambda *a, **k: "abc123\n")
    (tmp_path / "build_tasks.json").write_text(json.dumps({"tasks": [{"id": "s1", "title": "첫 단계"}]}), encoding="utf-8")
    s = SUP.Supervisor(None)
    s.st.set(status=status, step=1)
    said = []
    monkeypatch.setattr(s, "say", lambda t: said.append(t))
    return s, said


def test_code_command_queues_task(tmp_path, monkeypatch):
    s, said = _sup(tmp_path, monkeypatch)
    s.handle("/code 기업보고서 상단에 티커 검색창 추가")
    tasks = json.loads((tmp_path / "build_tasks.json").read_text(encoding="utf-8"))["tasks"]
    assert len(tasks) == 2 and tasks[-1]["adhoc"] and "검색창" in tasks[-1]["goal"]
    assert s.st["status"] == "RUNNING" and s.st["step"] == 1
    assert "코드 작업으로 접수" in said[-1]


def test_code_command_needs_text(tmp_path, monkeypatch):
    s, said = _sup(tmp_path, monkeypatch)
    s.handle("/code")
    assert "예: /code" in said[-1]
    assert len(json.loads((tmp_path / "build_tasks.json").read_text(encoding="utf-8"))["tasks"]) == 1


def test_code_command_during_build_becomes_feedback(tmp_path, monkeypatch):
    s, said = _sup(tmp_path, monkeypatch, status="RUNNING")
    s.handle("/code 버튼 색 바꿔")
    assert s.st["feedback"][-1]["text"] == "버튼 색 바꿔" and "최우선 지시" in said[-1]


def test_route_text_code_before_ackman(tmp_path, monkeypatch):
    s, said = _sup(tmp_path, monkeypatch)
    import supervisor_ops as OPS
    monkeypatch.setattr(OPS, "gemini", lambda *a, **k: (_ for _ in ()).throw(AssertionError("부르면 안 됨")))
    got = []
    monkeypatch.setattr(s, "queue_code_task", lambda task, orig: got.append(task))
    monkeypatch.setattr(s, "spawn", lambda *a, **k: got.append(("spawn",) + a[:1]))
    s.route_text("에크먼 렌즈 MRK 분석 패널이 폴링 때 DOM 재렌더링으로 닫히는 버그 고쳐 줘")
    assert got and isinstance(got[0], str) and "DOM" in got[0]
