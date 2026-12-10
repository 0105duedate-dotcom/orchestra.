"""tools/serve.py 가 묶이는 주소 (v75: 0.0.0.0:8000, 외부 접속 허용)."""
import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def serve():
    pytest.importorskip("msvcrt")   # 윈도 전용 실행기
    spec = importlib.util.spec_from_file_location("orchestra_serve", ROOT / "tools" / "serve.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)    # 가져오기만 — main() 은 부르지 않으므로 서버는 안 뜸
    return mod


def test_default_binds_all_interfaces_port_8000(serve):
    assert serve.bind_address({}) == ("0.0.0.0", 8000)
    assert (serve.DEFAULT_HOST, serve.DEFAULT_PORT) == ("0.0.0.0", 8000)


def test_env_override(serve):
    assert serve.bind_address({"ORCHESTRA_HOST": "127.0.0.1", "ORCHESTRA_PORT": "8001"}) == ("127.0.0.1", 8001)


@pytest.mark.parametrize("bad", ["", "abc", "0", "70000", "  "])
def test_bad_port_falls_back(serve, bad):
    assert serve.bind_address({"ORCHESTRA_PORT": bad}) == ("0.0.0.0", 8000)


def test_blank_host_falls_back(serve):
    assert serve.bind_address({"ORCHESTRA_HOST": "  "})[0] == "0.0.0.0"


def test_uvicorn_run_uses_bind(serve):
    src = (ROOT / "tools" / "serve.py").read_text(encoding="utf-8")
    assert "host=HOST, port=PORT" in src
