"""인터넷 연결 확인 (v53, 병철 2026-11-17 '핫스팟으로 인한 문제들 해결하자').

핫스팟을 쓰던 동안 연결이 잠깐씩 끊겨, 그 사이의 받기·요약·기사 쓰기가 '실패'로 기록되고
다음 시도가 3시간(유튜브)·45분(신문)·다음 날(전체 받기) 뒤로 밀렸다. 연결이 끊겨서 생긴 실패는 따로 알아보고
연결이 돌아오면 금방 다시 하게 하려고 쓰는 도구.
"""
from __future__ import annotations

import socket
import threading
import time

# 연결이 끊겼을 때 나는 오류 글 (윈도우 getaddrinfo 11001 · requests NameResolutionError · httpx ConnectError 등)
OFFLINE_MARKS = ("getaddrinfo failed", "Errno 11001", "Errno 11002", "NameResolutionError", "Name or service not known",
                 "Temporary failure in name resolution", "nodename nor servname", "Failed to resolve", "Network is unreachable",
                 "WinError 10051", "WinError 10065", "No route to host")
_cache = {"at": 0.0, "ok": True}


def is_offline_error(msg) -> bool:
    """오류 글이 '인터넷이 끊겨서' 생긴 것인가 (서버가 거절한 것·한도 등과 구별)."""
    s = str(msg or "")
    return any(k in s for k in OFFLINE_MARKS)


def count_offline(msgs) -> int:
    return sum(1 for m in (msgs or []) if is_offline_error(m))


def online(timeout: float = 4.0, cache_s: float = 60.0) -> bool:
    """지금 인터넷이 되나 — 이름 찾기(DNS) 한 번. 1분 동안은 결과를 다시 씀."""
    now = time.time()
    if now - _cache["at"] < cache_s:
        return _cache["ok"]
    box = {"ok": False}

    def go():
        try:
            socket.getaddrinfo("www.google.com", 443)
            box["ok"] = True
        except OSError:
            box["ok"] = False
    t = threading.Thread(target=go, daemon=True)
    t.start()
    t.join(timeout)
    _cache.update(at=now, ok=bool(box["ok"]))
    return _cache["ok"]
