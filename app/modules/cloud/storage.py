"""GCS(구글 클라우드 저장소) 통로 — 작은 JSON(임대) 읽기·쓰기와 큰 파일(DB 스냅숏) 올리기·받기.

두 가지 통로가 같은 모양이다:
  GcsBackend — 진짜 GCS (JSON API, httpx). 버킷은 CLOUD_BUCKET, 안쪽 폴더는 CLOUD_PREFIX(기본 orchestra/).
  DirBackend — 폴더 하나 (테스트용 · USB·NAS 폴더로 대신 쓸 때). CLOUD_BUCKET='dir:C:\\경로'.
쓰기에는 '세대 번호(generation)'를 맞춰야만 쓰게 하는 조건을 붙일 수 있다 → 두 기계가 동시에 임대를 잡지 못한다.

열쇠(토큰) 얻는 순서: ① GCP VM 안이면 메타데이터 서버(서비스 계정, 키 파일 없음)
  ② google-auth 가 깔려 있으면 그 기본 자격 ③ gcloud 명령(gcloud auth print-access-token).
토큰은 메모리에만 두고 로그·오류 글에 넣지 않는다.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Optional
from urllib.parse import quote

import httpx

API = "https://storage.googleapis.com"
META_TOKEN = "http://metadata.google.internal/computeMetadata/v1/instance/service-accounts/default/token"


class StorageError(Exception):
    pass


class Conflict(StorageError):
    """세대 번호가 맞지 않음 — 그새 다른 기계가 먼저 썼다."""


# ---------------------------------------------------------------- 폴더 통로
class DirBackend:
    kind = "dir"

    def __init__(self, root: Path):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    def _p(self, name: str) -> Path:
        p = self.root / name
        p.parent.mkdir(parents=True, exist_ok=True)
        return p

    def _gen(self, name: str) -> int:
        g = self._p(name + ".gen")
        try:
            return int(g.read_text().strip() or 0) if g.exists() and self._p(name).exists() else 0
        except ValueError:
            return 0

    def read(self, name: str) -> tuple[Optional[bytes], int]:
        with self._lock:
            p = self._p(name)
            return (p.read_bytes(), self._gen(name)) if p.exists() else (None, 0)

    def write(self, name: str, data: bytes, if_generation: Optional[int] = None) -> int:
        with self._lock:
            cur = self._gen(name)
            if if_generation is not None and int(if_generation) != cur:
                raise Conflict(f"{name}: 세대 {cur} ≠ {if_generation}")
            tmp = self._p(name + ".tmp")
            tmp.write_bytes(data)
            os.replace(tmp, self._p(name))
            self._p(name + ".gen").write_text(str(cur + 1))
            return cur + 1

    def upload(self, name: str, path: Path) -> int:
        return self.write(name, Path(path).read_bytes())

    def download(self, name: str, path: Path) -> int:
        """받은 바이트 수. 없으면 StorageError."""
        p = self._p(name)
        if not p.exists():
            raise StorageError(f"{name} 없음")
        shutil.copyfile(p, path)
        return Path(path).stat().st_size

    def describe(self) -> str:
        return f"dir:{self.root}"


# ---------------------------------------------------------------- 토큰
_tok = {"value": None, "until": 0.0, "via": None}
_tok_lock = threading.Lock()


def _gcloud_exe() -> Optional[str]:
    return shutil.which("gcloud") or shutil.which("gcloud.cmd")


def access_token(client: Optional[httpx.Client] = None) -> str:
    with _tok_lock:
        if _tok["value"] and time.time() < _tok["until"]:
            return _tok["value"]
        errs = []
        try:   # ① GCP VM 안 — 메타데이터 서버
            c = client or httpx.Client(timeout=2)
            r = c.get(META_TOKEN, headers={"Metadata-Flavor": "Google"}, timeout=2)
            if r.status_code == 200:
                j = r.json()
                _tok.update(value=j["access_token"], until=time.time() + int(j.get("expires_in") or 300) - 120, via="metadata")
                return _tok["value"]
        except Exception as e:   # noqa: BLE001
            errs.append(f"metadata {type(e).__name__}")
        try:   # ② google-auth (깔려 있을 때만)
            import google.auth                      # type: ignore
            import google.auth.transport.requests   # type: ignore
            cred, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/devstorage.read_write"])
            cred.refresh(google.auth.transport.requests.Request())
            _tok.update(value=cred.token, until=time.time() + 50 * 60, via="google-auth")
            return _tok["value"]
        except Exception as e:   # noqa: BLE001
            errs.append(f"google-auth {type(e).__name__}")
        exe = _gcloud_exe()   # ③ gcloud 명령 (노트북에 Google Cloud SDK 를 깔고 gcloud auth login 한 뒤)
        if exe:
            try:
                out = subprocess.run([exe, "auth", "print-access-token"], capture_output=True, text=True, timeout=60)
                tok = (out.stdout or "").strip().splitlines()[-1] if out.returncode == 0 and out.stdout.strip() else ""
                if tok:
                    _tok.update(value=tok, until=time.time() + 45 * 60, via="gcloud")
                    return tok
                errs.append(f"gcloud 종료 코드 {out.returncode}")
            except Exception as e:   # noqa: BLE001
                errs.append(f"gcloud {type(e).__name__}")
        else:
            errs.append("gcloud 없음")
        raise StorageError("GCS 열쇠를 얻지 못함 (" + " · ".join(errs) + ")")


def token_via() -> Optional[str]:
    return _tok["via"]


# ---------------------------------------------------------------- GCS 통로
class GcsBackend:
    kind = "gcs"

    def __init__(self, bucket: str, prefix: str = "orchestra/", client: Optional[httpx.Client] = None, token=None):
        self.bucket = bucket
        self.prefix = prefix
        self.client = client or httpx.Client(timeout=httpx.Timeout(30, read=300))
        self._token = token or (lambda: access_token())

    def _h(self, extra: Optional[dict] = None) -> dict:
        return {"Authorization": f"Bearer {self._token()}", **(extra or {})}

    def _obj(self, name: str) -> str:
        return f"{API}/storage/v1/b/{self.bucket}/o/{quote(self.prefix + name, safe='')}"

    @staticmethod
    def _fail(r: httpx.Response, what: str) -> None:
        if r.status_code == 412:
            raise Conflict(f"{what}: 세대가 바뀜")
        if r.status_code >= 400:
            raise StorageError(f"{what}: HTTP {r.status_code}")   # 본문·헤더는 넣지 않음 (토큰·버킷 정보 노출 방지)

    def read(self, name: str) -> tuple[Optional[bytes], int]:
        r = self.client.get(self._obj(name), params={"alt": "media"}, headers=self._h())
        if r.status_code == 404:
            return None, 0
        self._fail(r, f"읽기 {name}")
        return r.content, int(r.headers.get("x-goog-generation") or 0)

    def write(self, name: str, data: bytes, if_generation: Optional[int] = None) -> int:
        params = {"uploadType": "media", "name": self.prefix + name}
        if if_generation is not None:
            params["ifGenerationMatch"] = str(int(if_generation))   # 0 = 아직 없어야 함
        r = self.client.post(f"{API}/upload/storage/v1/b/{self.bucket}/o", params=params, content=data,
                             headers=self._h({"Content-Type": "application/octet-stream"}))
        self._fail(r, f"쓰기 {name}")
        try:
            return int(r.json().get("generation") or 0)
        except Exception:   # noqa: BLE001
            return 0

    def upload(self, name: str, path: Path) -> int:
        with open(path, "rb") as f:
            r = self.client.post(f"{API}/upload/storage/v1/b/{self.bucket}/o",
                                 params={"uploadType": "media", "name": self.prefix + name}, content=f,
                                 headers=self._h({"Content-Type": "application/gzip"}))
        self._fail(r, f"올리기 {name}")
        try:
            return int(r.json().get("generation") or 0)
        except Exception:   # noqa: BLE001
            return 0

    def download(self, name: str, path: Path) -> int:
        n = 0
        with self.client.stream("GET", self._obj(name), params={"alt": "media"}, headers=self._h()) as r:
            if r.status_code == 404:
                raise StorageError(f"{name} 없음")
            if r.status_code >= 400:
                raise StorageError(f"받기 {name}: HTTP {r.status_code}")
            with open(path, "wb") as f:
                for chunk in r.iter_bytes(1 << 20):
                    f.write(chunk)
                    n += len(chunk)
        return n

    def describe(self) -> str:
        return f"gs://{self.bucket}/{self.prefix}"


# ---------------------------------------------------------------- 고르기
def from_env() -> Optional[object]:
    """CLOUD_BUCKET 이 비면 None (동기화 꺼짐)."""
    b = (os.environ.get("CLOUD_BUCKET") or "").strip()
    if not b:
        return None
    if b.startswith("dir:"):
        return DirBackend(Path(b[4:]))
    prefix = (os.environ.get("CLOUD_PREFIX") or "orchestra/").strip()
    if prefix and not prefix.endswith("/"):
        prefix += "/"
    return GcsBackend(b.removeprefix("gs://").strip("/"), prefix)
