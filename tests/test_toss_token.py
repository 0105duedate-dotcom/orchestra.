"""v61.1 토스 토큰을 프로세스·스레드가 같이 쓰고, 다른 곳이 새로 받아 401 이 나면 파일의 새 토큰으로 다시 (네트워크 없이)."""
import json

from app.modules.finance import collect as C


def _setup(monkeypatch, tmp_path):
    monkeypatch.setattr(C, "_TOKEN_FILE", tmp_path / "toss_token.json")
    monkeypatch.setenv("TOSS_CLIENT_ID", "id1")
    monkeypatch.setenv("TOSS_CLIENT_SECRET", "sec1")
    monkeypatch.setattr(C, "_reload_env", lambda: None)
    C._toss.update(token=None, exp=0.0, cred=None)
    issued = []

    def new():
        issued.append(f"t{len(issued) + 1}")
        return issued[-1], 9e12
    monkeypatch.setattr(C, "_toss_token_new", new)
    return issued


def test_token_shared_through_file(monkeypatch, tmp_path):
    issued = _setup(monkeypatch, tmp_path)
    assert C._toss_token() == "t1"
    C._toss.update(token=None, exp=0.0)            # 다른 프로세스라고 보고
    assert C._toss_token() == "t1" and issued == ["t1"]


def test_401_uses_token_another_process_got(monkeypatch, tmp_path):
    issued = _setup(monkeypatch, tmp_path)
    C._toss_token()                                  # 이 프로세스 t1
    (tmp_path / "toss_token.json").write_text(json.dumps({"token": "other", "exp": 9e12, "cred": C._cred_tag()}))
    calls = []

    def fake_get(url, headers=None, **k):
        calls.append(headers["Authorization"])
        if headers["Authorization"].endswith("t1"):
            raise C.FinanceError("401", 401)
        return b'{"result": {"candles": []}}'
    monkeypatch.setattr(C, "_get", fake_get)
    monkeypatch.setattr(C.time, "sleep", lambda s: None)
    assert C._toss_get("/api/v1/candles", {"symbol": "MRK"}) == {"result": {"candles": []}}
    assert calls == ["Bearer t1", "Bearer other"] and issued == ["t1"]


def test_key_change_drops_old_token(monkeypatch, tmp_path):
    issued = _setup(monkeypatch, tmp_path)
    C._toss_token()
    monkeypatch.setenv("TOSS_CLIENT_SECRET", "sec2")   # 키 재발급
    assert C._toss_token() == "t2" and issued == ["t1", "t2"]
