"""클라우드 워커와 노트북 중 '지금 일할 차례인가' 문 (v62, app/modules/cloud).

ORCHESTRA_CLOUD_ROLE (기본 local):
  local  — 예전 그대로. 이 기계가 언제나 일한다 (문이 늘 열림).
  bridge — 노트북. GCS 의 임대(lease)를 쥐고 있을 때만 정기 일(금융 받기·아침 신문·근거 수집·유튜브 요약)을 돈다.
  worker — 클라우드 VM. 임대를 쥐고 있을 때만 일한다 (노트북이 꺼져 있을 때).
  job    — v66 Cloud Run Job (하루 한 번 깨어나 아침 신문을 만들고 텔레그램으로 보낸 뒤 꺼짐, app/modules/cloud/runjob.py).
           임대 주인 이름이 'job' 이라 VM 워커와 겹치지 않는다.
정기 일 루프(finance scheduler · ib_collect · youtube worker)는 jobs_allowed() 가 False 면 그 차례를 건너뛴다.
이 파일은 다른 모듈을 import 하지 않는다 (어디서나 가볍게 부를 수 있게).
"""
import os

ROLES = ("local", "bridge", "worker", "job")
_holding = False


def role() -> str:
    r = (os.environ.get("ORCHESTRA_CLOUD_ROLE") or "local").strip().lower()
    return r if r in ROLES else "local"


def jobs_allowed() -> bool:
    return role() == "local" or _holding


def set_holding(v: bool) -> None:
    global _holding
    _holding = bool(v)


def holding() -> bool:
    return _holding
