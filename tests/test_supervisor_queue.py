"""v67 감독관 작업 큐 브리핑 · /queue · /cancel · 단계 전환 알림 (임시 파일, 네트워크·LLM·git 없음)."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import auto_supervisor as SUP  # noqa: E402


def _sup(tmp_path, monkeypatch, status="RUNNING", step=0, titles=("첫 단계", "둘째 단계", "셋째 단계")):
    monkeypatch.setattr(SUP, "TASKS_FILE", tmp_path / "build_tasks.json")
    monkeypatch.setattr(SUP, "STATE_FILE", tmp_path / "build_state.json")
    monkeypatch.setattr(SUP, "log", lambda *a, **k: None)
    monkeypatch.setattr(SUP, "git", lambda *a, **k: "abc123\n")
    tasks = [{"id": f"s{i + 1}", "title": t, "goal": f"{t} 목표 설명"} for i, t in enumerate(titles)]
    (tmp_path / "build_tasks.json").write_text(json.dumps({"tasks": tasks}), encoding="utf-8")
    s = SUP.Supervisor(None)
    s.st.set(status=status, step=step, revise=1, fails=0)
    said = []
    monkeypatch.setattr(s, "say", lambda t: said.append(t))
    return s, said


def _tasks(tmp_path):
    return json.loads((tmp_path / "build_tasks.json").read_text(encoding="utf-8"))["tasks"]


def test_code_task_briefing_while_running(tmp_path, monkeypatch):
    s, said = _sup(tmp_path, monkeypatch, status="RUNNING", step=1)
    s.handle("/code 차트 범례 위치 수정")
    msg = said[-1]
    assert "📋 작업 큐 접수 완료" in msg and "코드 작업으로 접수" in msg
    assert "▶️ 현재 진행 중: [Step 2/4] 둘째 단계" in msg
    assert "RUNNING" in msg and "재작업 1/" in msg
    assert "⏳ 대기 중인 작업 (총 2건)" in msg
    assert "1. [Step 3] 셋째 단계" in msg
    lines = [l for l in msg.splitlines() if "[Step 4]" in l]
    assert lines and lines[0].rstrip().endswith("🆕")


def test_code_task_briefing_starts_immediately_when_done(tmp_path, monkeypatch):
    s, said = _sup(tmp_path, monkeypatch, status="DONE", step=3)
    s.handle("/code 버튼 색 바꿔")
    msg = said[-1]
    assert "📋 작업 큐 접수 완료" in msg
    assert "즉시 실행 시작: [Step 4/4]" in msg and "🆕" in msg
    assert "대기 중인 작업 없음" in msg
    assert s.st["status"] == "RUNNING" and s.st["step"] == 3


def test_queue_command_details(tmp_path, monkeypatch):
    s, said = _sup(tmp_path, monkeypatch, status="WAITING_RATE_LIMIT", step=0)
    s.st.set(started_step=0, step_started="2026-12-04 00:00:00", rate_until="2026-12-04 09:00:00")
    s.handle("/queue")
    msg = said[-1]
    assert "지나간 단계 0/3건" in msg and "대기 2건" in msg
    assert "[Step 1/3] 첫 단계" in msg and "WAITING_RATE_LIMIT" in msg
    assert "경과" in msg and "시작 2026-12-04 00:00:00" in msg
    assert "내용: 첫 단계 목표 설명" in msg
    assert "1. [Step 2] 둘째 단계" in msg and "2. [Step 3] 셋째 단계" in msg
    assert "/cancel" in msg


def test_status_includes_queue(tmp_path, monkeypatch):
    s, said = _sup(tmp_path, monkeypatch, step=1)
    monkeypatch.setattr(s, "spend_text", lambda: "지출 OK")
    s.handle("/status")
    msg = said[-1]
    assert "📊 상태" in msg and "📋 작업 큐" in msg and "[Step 3] 셋째 단계" in msg and "지출 OK" in msg


def test_natural_language_queue_query(tmp_path, monkeypatch):
    for status in ("RUNNING", "DONE"):
        s, said = _sup(tmp_path, monkeypatch, status=status, step=0 if status == "RUNNING" else 3)
        for q in ("작업 목록", "대기열 보여줘"):
            said.clear()
            s.handle(q)
            assert said and "📋 작업 큐" in said[-1], (status, q)
        assert not s.st["feedback"]   # 빌드 중 지시로 저장되지 않음
    assert not SUP.is_queue_query("작업 목록 화면에 버튼 추가해 줘")
    assert not SUP.is_queue_query("/queue")


def test_cancel_pending_only(tmp_path, monkeypatch):
    s, said = _sup(tmp_path, monkeypatch, status="RUNNING", step=1, titles=("a", "b", "c", "d"))
    s.handle("/cancel 1")                      # 끝난 단계
    assert "이미 끝난" in said[-1] and len(_tasks(tmp_path)) == 4
    s.handle("/cancel 2")                      # 지금 단계
    assert "진행 중" in said[-1] and len(_tasks(tmp_path)) == 4
    s.handle("/cancel 9")
    assert "없습니다" in said[-1]
    s.handle("/cancel")
    assert "예: /cancel" in said[-1]
    s.handle("/cancel 3")                      # 대기 → 뺌
    assert [t["title"] for t in _tasks(tmp_path)] == ["a", "b", "d"]
    assert "뺐습니다" in said[-1] and s.st["step"] == 1


def test_cancel_protects_current_while_busy_even_if_paused(tmp_path, monkeypatch):
    s, said = _sup(tmp_path, monkeypatch, status="PAUSED", step=0)
    s.busy = True
    s.handle("/cancel 1")
    assert "진행 중" in said[-1] and len(_tasks(tmp_path)) == 3


def test_next_line_after_pass(tmp_path, monkeypatch):
    s, said = _sup(tmp_path, monkeypatch, status="RUNNING", step=0)
    s.advance("PASS")
    line = s.next_line()
    assert line.startswith("⏭️ 다음 대기 작업 시작: [Step 2/3] 둘째 단계") and "(남은 대기 1건)" in line
    s.advance("PASS")
    s.advance("PASS")
    assert s.st["status"] == "DONE" and "없음" in s.next_line()


def test_skip_reports_next_line(tmp_path, monkeypatch):
    s, said = _sup(tmp_path, monkeypatch, status="RUNNING", step=0)
    monkeypatch.setattr(SUP, "git", lambda *a, **k: "")
    s.handle("/skip")
    assert "⏭️ 다음 대기 작업 시작: [Step 2/3]" in said[-1]


def test_fmt_elapsed():
    assert SUP.fmt_elapsed(None) == "알 수 없음"
    assert SUP.fmt_elapsed(SUP.now_s()).endswith("초")
