"""v73 감독관 이중 작업자 — Claude 한도 → Gemini CLI 인계 · 둘 다 한도 → 대기 · 쿨다운 끝 → Claude 복귀
(임시 파일, 네트워크·LLM·git·텔레그램 없음 — 작업자 실행은 가짜 함수)."""
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import auto_supervisor as SUP  # noqa: E402

OK_TEXT = "구현 완료 보고 " * 50
FMT = "%Y-%m-%d %H:%M:%S"


def _sup(tmp_path, monkeypatch, status="RUNNING"):
    monkeypatch.setattr(SUP, "TASKS_FILE", tmp_path / "build_tasks.json")
    monkeypatch.setattr(SUP, "STATE_FILE", tmp_path / "build_state.json")
    monkeypatch.setattr(SUP, "log", lambda *a, **k: None)
    monkeypatch.setattr(SUP, "git", lambda *a, **k: "abc123\n")
    tasks = [{"id": "s1", "title": "첫 단계", "goal": "목표"}, {"id": "s2", "title": "둘째 단계", "goal": "목표2"}]
    (tmp_path / "build_tasks.json").write_text(json.dumps({"tasks": tasks}), encoding="utf-8")
    s = SUP.Supervisor(None)
    s.st.set(status=status, step=0, revise=0, fails=0, base_head="abc123")
    said = []
    monkeypatch.setattr(s, "say", lambda t: said.append(t))
    return s, said


def _calls(monkeypatch, claude, gemini):
    """가짜 작업자 — 부른 순서를 기록."""
    seen = []

    def fake_claude(prompt, timeout=0, probe=False):
        seen.append(("claude", prompt, probe))
        return dict(claude)

    def fake_gemini(prompt, timeout=0, probe=False):
        seen.append(("gemini", prompt, probe))
        return dict(gemini)

    monkeypatch.setattr(SUP, "run_claude", fake_claude)
    monkeypatch.setattr(SUP, "run_gemini_worker", fake_gemini)
    return seen


LIMIT = {"ok": False, "rate_limited": True, "reset": None, "text": "", "error": "You've hit your usage limit"}
OK = {"ok": True, "rate_limited": False, "text": OK_TEXT, "error": ""}


# ---------------------------------------------------------------- 판별
def test_detects_auth_vs_rate():
    assert SUP.is_auth_error("OAuth session expired, please run /login")
    assert SUP.is_auth_error("API Error: 401 authentication_error")
    assert not SUP.is_auth_error("Claude AI usage limit reached|1765400000")
    assert SUP.is_rate_limited("Claude AI usage limit reached|1765400000")


def test_run_claude_auth_error_not_rate(monkeypatch):
    monkeypatch.setattr(SUP, "find_claude", lambda: "claude")
    out = json.dumps({"type": "result", "is_error": True, "result": "OAuth session expired. Please run /login · try again"})
    monkeypatch.setattr(SUP, "sh", lambda *a, **k: (1, out, ""))
    r = SUP.run_claude("x")
    assert r.get("auth_error") and not r.get("rate_limited")


def test_run_gemini_worker_quota_and_ok(monkeypatch):
    monkeypatch.setattr(SUP, "find_gemini", lambda: "gemini")
    seen = {}

    def fake_sh(args, timeout=0, input_text=None, env=None):
        seen["args"], seen["env"] = args, env
        return (1, "", "Error: 429 RESOURCE_EXHAUSTED quota exceeded")
    monkeypatch.setattr(SUP, "sh", fake_sh)
    monkeypatch.setenv("GEMINI_PAID_API_KEY", "secret-should-not-pass")
    r = SUP.run_gemini_worker("작업")
    assert r["rate_limited"] and not r["ok"]
    assert "--yolo" in seen["args"] and "-p" in seen["args"]
    assert "GEMINI_PAID_API_KEY" not in seen["env"]   # 유료 키는 넘기지 않음
    monkeypatch.setattr(SUP, "sh", lambda *a, **k: (0, OK_TEXT, ""))
    assert SUP.run_gemini_worker("작업")["ok"]


def test_gemini_prompt_has_context_and_rules():
    p = SUP.gemini_worker_prompt("본래 프롬프트", " M app/x.py", " app/x.py | 3 +++")
    assert "본래 프롬프트" in p and "M app/x.py" in p and "app/x.py | 3" in p
    assert ".env" in p and "git push" in p and "삭제 금지" in p


# ---------------------------------------------------------------- 전환
def test_claude_limit_switches_to_gemini(tmp_path, monkeypatch):
    s, said = _sup(tmp_path, monkeypatch)
    seen = _calls(monkeypatch, LIMIT, OK)
    res = s.run_worker("프롬프트")
    assert res["ok"] and res["worker"] == "gemini"
    assert [c[0] for c in seen] == ["claude", "gemini"]
    assert "프롬프트" in seen[1][1] and "직전 진행 맥락" in seen[1][1]
    cd = datetime.strptime(s.st["claude_cooldown_until"], FMT)
    assert timedelta(minutes=55) < cd - datetime.now() <= timedelta(minutes=61)   # 해제 시각 모르면 +60분
    assert any("⚡️ 클로드 사용량 한도 도달 → Gemini CLI로 작업자를 자동 전환" in m for m in said)
    assert s.st["active_worker"] == "gemini"
    # 쿨다운 중 다음 실행은 Claude 를 부르지 않고 바로 Gemini
    seen.clear()
    assert s.run_worker("다음 단계")["worker"] == "gemini"
    assert [c[0] for c in seen] == ["gemini"]


def test_claude_limit_uses_parsed_reset(tmp_path, monkeypatch):
    s, _ = _sup(tmp_path, monkeypatch)
    reset = datetime.now() + timedelta(hours=3)
    _calls(monkeypatch, dict(LIMIT, reset=reset), OK)
    s.run_worker("p")
    assert s.st["claude_cooldown_until"] == reset.strftime(FMT)


def test_both_limited_waits_rate_limit(tmp_path, monkeypatch):
    s, said = _sup(tmp_path, monkeypatch)
    monkeypatch.setattr(SUP, "file_hash", lambda p: "h")
    monkeypatch.setattr(SUP, "remote_refs", lambda: "")
    _calls(monkeypatch, LIMIT, {"ok": False, "rate_limited": True, "text": "", "error": "quota"})
    s.run_step()
    assert s.st["status"] == "WAITING_RATE_LIMIT"
    until = datetime.strptime(s.st["rate_until"], FMT)
    assert timedelta(minutes=14) < until - datetime.now() <= timedelta(minutes=15, seconds=5)
    assert any("모두 한도" in m for m in said)


def test_auth_error_waits_for_user_not_gemini(tmp_path, monkeypatch):
    s, said = _sup(tmp_path, monkeypatch)
    monkeypatch.setattr(SUP, "file_hash", lambda p: "h")
    monkeypatch.setattr(SUP, "remote_refs", lambda: "")
    seen = _calls(monkeypatch, {"ok": False, "rate_limited": False, "auth_error": True, "text": "", "error": "OAuth session expired"}, OK)
    s.run_step()
    assert s.st["status"] == "WAITING_FOR_USER"
    assert [c[0] for c in seen] == ["claude"]
    assert not s.st["claude_cooldown_until"]
    assert any("재로그인" in m for m in said)


def test_cooldown_over_returns_to_claude(tmp_path, monkeypatch):
    s, said = _sup(tmp_path, monkeypatch)
    s.st.set(claude_cooldown_until=(datetime.now() - timedelta(minutes=1)).strftime(FMT), active_worker="gemini")
    seen = _calls(monkeypatch, OK, OK)
    res = s.run_worker("p")
    assert res["worker"] == "claude" and [c[0] for c in seen] == ["claude"]
    assert s.st["claude_cooldown_until"] is None and s.st["active_worker"] == "claude"
    assert any("다시 Claude" in m for m in said)


def test_rate_wait_tick_during_cooldown_probes_gemini_only(tmp_path, monkeypatch):
    s, said = _sup(tmp_path, monkeypatch, status="WAITING_RATE_LIMIT")
    s.st.set(rate_until=SUP.now_s(), claude_cooldown_until=(datetime.now() + timedelta(hours=1)).strftime(FMT))
    seen = _calls(monkeypatch, OK, OK)
    s.rate_wait_tick()
    assert [c[0] for c in seen] == ["gemini"] and s.st["status"] == "RUNNING"


def test_rate_wait_tick_after_cooldown_claude_back(tmp_path, monkeypatch):
    s, said = _sup(tmp_path, monkeypatch, status="WAITING_RATE_LIMIT")
    s.st.set(rate_until=SUP.now_s(), claude_cooldown_until=(datetime.now() - timedelta(minutes=1)).strftime(FMT))
    seen = _calls(monkeypatch, OK, LIMIT)
    s.rate_wait_tick()
    assert [c[0] for c in seen] == ["claude"]
    assert s.st["status"] == "RUNNING" and s.st["claude_cooldown_until"] is None


def test_rate_wait_tick_both_still_limited(tmp_path, monkeypatch):
    s, _ = _sup(tmp_path, monkeypatch, status="WAITING_RATE_LIMIT")
    s.st.set(rate_until=SUP.now_s(), claude_cooldown_until=None)
    _calls(monkeypatch, LIMIT, LIMIT)
    s.rate_wait_tick()
    assert s.st["status"] == "WAITING_RATE_LIMIT" and s.st["claude_cooldown_until"]
    assert datetime.strptime(s.st["rate_until"], FMT) > datetime.now() + timedelta(minutes=14)


# ---------------------------------------------------------------- 수동 고정 · /status
def test_worker_command_and_fixed_modes(tmp_path, monkeypatch):
    s, said = _sup(tmp_path, monkeypatch)
    s.handle("/worker gemini")
    assert s.st["worker_mode"] == "gemini" and "gemini" in said[-1]
    seen = _calls(monkeypatch, OK, OK)
    assert s.run_worker("p")["worker"] == "gemini" and [c[0] for c in seen] == ["gemini"]
    s.handle("/worker claude")
    seen = _calls(monkeypatch, LIMIT, OK)
    res = s.run_worker("p")
    assert res["rate_limited"] and res["worker"] == "claude" and [c[0] for c in seen] == ["claude"]   # 고정이면 인계 없음
    s.handle("/worker 이상한값")
    assert s.st["worker_mode"] == "claude" and "auto" in said[-1]
    s.handle("/worker auto")
    assert s.st["worker_mode"] == "auto"


def test_status_shows_worker_and_cooldown(tmp_path, monkeypatch):
    s, said = _sup(tmp_path, monkeypatch)
    monkeypatch.setattr(s, "spend_text", lambda: "지출")
    s.st.set(active_worker="gemini", claude_cooldown_until=(datetime.now() + timedelta(minutes=90)).strftime(FMT))
    s.handle("/status")
    msg = said[-1]
    assert "작업자: Gemini CLI" in msg and "모드 auto" in msg
    assert "클로드 쿨다운" in msg and "남은 1시간 30분" in msg


def test_push_trace_forces_need_user(tmp_path, monkeypatch):
    s, said = _sup(tmp_path, monkeypatch)
    monkeypatch.setattr(SUP, "file_hash", lambda p: "h")
    refs = iter(["before", "after"])
    monkeypatch.setattr(SUP, "remote_refs", lambda: next(refs))
    monkeypatch.setattr(SUP, "run_tests", lambda: {"ok": True, "text": "ok"})
    monkeypatch.setattr(SUP, "gemini_review", lambda p, w: ({"verdict": "PASS", "summary": "s"}, "가짜"))
    _calls(monkeypatch, LIMIT, OK)
    committed = []
    monkeypatch.setattr(s, "commit", lambda *a: committed.append(a) or "sha")
    s.run_step()
    assert s.st["status"] == "WAITING_FOR_USER" and not committed


def test_gemini_step_passes_review_and_commits(tmp_path, monkeypatch):
    s, said = _sup(tmp_path, monkeypatch)
    monkeypatch.setattr(SUP, "file_hash", lambda p: "h")
    monkeypatch.setattr(SUP, "remote_refs", lambda: "same")
    monkeypatch.setattr(SUP, "run_tests", lambda: {"ok": True, "text": "ok"})
    monkeypatch.setattr(SUP, "gemini_review", lambda p, w: ({"verdict": "PASS", "summary": "s"}, "가짜"))
    monkeypatch.setattr(SUP, "safety_checks", lambda *a: [{"check": "x", "ok": True, "detail": ""}])
    _calls(monkeypatch, LIMIT, OK)
    committed = []
    monkeypatch.setattr(s, "commit", lambda title, body: committed.append(title) or "sha12345")
    s.run_step()
    assert committed and "Gemini CLI 작업" in committed[0]
    assert s.st["step"] == 1 and any("작업자: Gemini CLI" in m for m in said)


def test_gemini_step_failing_tests_is_not_committed(tmp_path, monkeypatch):
    s, said = _sup(tmp_path, monkeypatch)
    monkeypatch.setattr(SUP, "file_hash", lambda p: "h")
    monkeypatch.setattr(SUP, "remote_refs", lambda: "same")
    monkeypatch.setattr(SUP, "run_tests", lambda: {"ok": False, "text": "1 failed"})
    monkeypatch.setattr(SUP, "gemini_review", lambda p, w: ({"verdict": "PASS", "summary": "s"}, "가짜"))
    monkeypatch.setattr(SUP, "safety_checks", lambda *a: [{"check": "x", "ok": True, "detail": ""}])
    _calls(monkeypatch, LIMIT, OK)
    committed = []
    monkeypatch.setattr(s, "commit", lambda *a: committed.append(a) or "sha")
    s.run_step()
    assert not committed and s.st["revise"] == 1
