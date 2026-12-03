"""Vertex AI 통로 (v58, 병철 2026-11-30 — 90일 클라우드 크레딧 ₩402,977 을 '4일 기업 분석'·무거운 글 추론에).

왜 Vertex 인가: AI Studio 키(generativelanguage) 요금은 90일 체험 크레딧에서 빠지지 않고, Vertex AI(aiplatform) 호출은 빠진다.
그래서 유튜브 영상 보기는 그대로 AI Studio 키(무료 → 우선 채널만 유료 키), 무거운 글 일은 Jev 배차표의 'vertex' 통로가 맡는다.

인증 = 키가 아니라 Google 계정 로그인(ADC). 노트북에서 한 번:
    gcloud auth application-default login
    gcloud auth application-default set-quota-project <VERTEX_PROJECT>
→ %APPDATA%\\gcloud\\application_default_credentials.json (refresh_token) 이 생기고, 여기서 그것으로 1시간짜리 접근 토큰을 받아 쓴다.
  (추가 패키지 없이 httpx 만. 서비스 계정 파일(GOOGLE_APPLICATION_CREDENTIALS)이면 google-auth 가 깔려 있을 때만.)

.env:
    ENABLE_VERTEX=true|false        원클릭 스위치 — false 면 배차표에서 빠지고 다른 통로(구독 Claude·무료 LLM)로 자동 복귀
    VERTEX_PROJECT=finance-0105     크레딧이 걸린 Google Cloud 프로젝트 ID
    VERTEX_LOCATION=global          global(한도 여유) 또는 us-central1 등
    VERTEX_MODELS=gemini-2.5-pro    쉼표로 여러 개 — 앞에서부터, 없어진 모델(404)이면 다음
    VERTEX_BUDGET_USD · VERTEX_DAY_USD · VERTEX_UNTIL  → core/google_spend.py
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
from pathlib import Path
from typing import Any, Optional

TOKEN_URL = "https://oauth2.googleapis.com/token"
_TOK: dict = {"token": None, "exp": 0.0}
_LOCK = threading.Lock()
_GONE: dict[str, float] = {}     # 없어진 모델 → 다시 볼 때 (time)


class VertexError(Exception):
    def __init__(self, msg: str, status: int = 0):
        super().__init__(msg)
        self.status = status


# ---------------------------------------------------------------- 설정
def enabled() -> bool:
    return (os.environ.get("ENABLE_VERTEX") or "false").strip().lower() in ("1", "true", "yes", "on")


def project() -> str:
    return (os.environ.get("VERTEX_PROJECT") or "").strip()


def location() -> str:
    return (os.environ.get("VERTEX_LOCATION") or "global").strip()


def models() -> list[str]:
    raw = os.environ.get("VERTEX_MODELS") or "gemini-2.5-pro"
    return [m.strip() for m in raw.split(",") if m.strip()]


# v65 (병철 2026-12-03): Gemini 4 는 '명시 호출 전용' — AI 대화 드롭다운에서 고르거나 에크먼 모듈이 models_first 로 콕 집을 때만.
# VERTEX_MODELS 에 넣어도 기본 순서(Jev 배차·IB·유튜브·감독 검수)에는 끼지 않는다 (크레딧 보호).
EXPLICIT_ONLY = re.compile(r"^gemini-4-")
THINKING_OK = re.compile(r"^gemini-(3|4)")     # thinkingLevel 을 아는 세대 (2.5 는 thinkingBudget 이라 보내지 않음)


def explicit_only(model: str) -> bool:
    return bool(EXPLICIT_ONLY.match(model or ""))


def live_models() -> list[str]:
    now = time.time()
    return [m for m in models() if _GONE.get(m, 0) < now and not explicit_only(m)]


def thinking_config(model: str, level: Optional[str]) -> Optional[dict]:
    """추론 깊이 (low · medium · high) — Gemini 3·4 만. 모르는 값·옛 모델이면 None."""
    lv = (level or "").strip().lower()
    if lv not in ("low", "medium", "high") or not THINKING_OK.match(model or ""):
        return None
    return {"thinkingLevel": lv}


def _thinking_rejected(status: int, msg: str) -> bool:
    return status == 400 and "thinking" in (msg or "").lower()


def _adc_path() -> Optional[Path]:
    p = (os.environ.get("GOOGLE_APPLICATION_CREDENTIALS") or "").strip()
    if p:
        return Path(p)
    base = os.environ.get("APPDATA")   # 윈도우
    cands = [Path(base) / "gcloud" / "application_default_credentials.json"] if base else []
    cands.append(Path.home() / ".config" / "gcloud" / "application_default_credentials.json")
    return next((c for c in cands if c.exists()), cands[0] if cands else None)


def ready() -> tuple[bool, str]:
    """스위치·프로젝트·로그인·금액 상한을 모두 보고 → (쓸 수 있다, 안 되는 까닭)."""
    if not enabled():
        return False, "ENABLE_VERTEX=false (꺼 둠)"
    if not project():
        return False, ".env 에 VERTEX_PROJECT 가 없음"
    p = _adc_path()
    if not p or not p.exists():
        return False, "Google 로그인(ADC)이 없음 — 노트북에서 'gcloud auth application-default login' 을 한 번 실행"
    if not live_models():
        return False, "VERTEX_MODELS 의 모델이 모두 없어졌다고 나옴(404) — 모델 이름을 바꿔 주세요"
    from app.core import google_spend as GS
    return GS.allow("vertex")


# ---------------------------------------------------------------- 토큰
def _token() -> str:
    with _LOCK:
        if _TOK["token"] and _TOK["exp"] - 120 > time.time():
            return _TOK["token"]
        p = _adc_path()
        try:
            cred = json.loads(Path(p).read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError) as e:
            raise VertexError(f"Google 로그인 파일을 읽지 못함 ({type(e).__name__}) — gcloud auth application-default login") from None
        if cred.get("type") == "authorized_user":
            import httpx
            r = httpx.post(TOKEN_URL, data={"grant_type": "refresh_token", "client_id": cred.get("client_id"),
                                            "client_secret": cred.get("client_secret"), "refresh_token": cred.get("refresh_token")}, timeout=30)
            if r.status_code >= 400:
                raise VertexError(f"Google 접근 토큰을 받지 못함 {r.status_code}: {r.text[:200]} — 로그인을 다시 하세요", r.status_code)
            j = r.json()
            _TOK.update(token=j["access_token"], exp=time.time() + float(j.get("expires_in") or 3600))
            return _TOK["token"]
        try:   # 서비스 계정 등 — google-auth 가 있을 때만
            import google.auth  # type: ignore
            import google.auth.transport.requests  # type: ignore
            creds, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/cloud-platform"])
            creds.refresh(google.auth.transport.requests.Request())
            _TOK.update(token=creds.token, exp=time.time() + 3000)
            return _TOK["token"]
        except ImportError:
            raise VertexError(f"로그인 파일 종류({cred.get('type')})는 google-auth 패키지가 필요 — 'gcloud auth application-default login'(사용자 로그인)을 쓰세요") from None


def _url(model: str) -> str:
    loc = location()
    host = "aiplatform.googleapis.com" if loc == "global" else f"{loc}-aiplatform.googleapis.com"
    return f"https://{host}/v1/projects/{project()}/locations/{loc}/publishers/google/models/{model}:generateContent"


# ---------------------------------------------------------------- 부르기
def vertex_parts(parts: list) -> list[dict]:
    """v59: AI Studio 모양 parts(file_data · video_metadata · text · inline_data) → Vertex 모양(camelCase, 영상은 mimeType 필수).
    유튜브 주소도 Vertex 가 직접 봄 (fileData.fileUri)."""
    out = []
    for p in parts or []:
        if not isinstance(p, dict):
            continue
        q: dict = {}
        if p.get("text") is not None:
            q["text"] = p["text"]
        fd = p.get("file_data") or p.get("fileData")
        if fd:
            q["fileData"] = {"fileUri": fd.get("file_uri") or fd.get("fileUri"), "mimeType": fd.get("mime_type") or fd.get("mimeType") or "video/mp4"}
        vm = p.get("video_metadata") or p.get("videoMetadata")
        if vm:
            q["videoMetadata"] = {"startOffset": vm.get("start_offset") or vm.get("startOffset"), "endOffset": vm.get("end_offset") or vm.get("endOffset")}
        idata = p.get("inline_data") or p.get("inlineData")
        if idata:
            q["inlineData"] = {"mimeType": idata.get("mime_type") or idata.get("mimeType"), "data": idata.get("data")}
        if q:
            out.append(q)
    return out


def generate(prompt: str, rule: str = "", *, max_tokens: int = 16000, json_mode: bool = True, timeout: float = 420,
             what: str = "", parts: Optional[list] = None, low_res: bool = False,
             models_first: Optional[list[str]] = None, thinking_level: Optional[str] = None,
             strict: bool = False) -> tuple[Any, dict]:
    """글 → (JSON dict 또는 글, {in, out, model, usd}). 모델이 없어졌으면(404) 다음 모델, 금액 상한·스위치는 ready() 가 막음.
    v59: parts(유튜브 영상 등 AI Studio 모양)를 주면 그것을 보내고 prompt 는 뒤에 덧붙임 · low_res = 영상 낮은 화질(토큰 1/3).
    v60: models_first = 이 모델들을 먼저 (가벼운 분류는 gemini-2.5-flash) — 안 되면 VERTEX_MODELS 순서 그대로.
    v65: thinking_level = 추론 깊이(low·medium·high, Gemini 3·4 만 — 거부되면 빼고 한 번 더) · strict = models_first 만 (가벼운 일이 비싼 Pro 로 새지 않게).
         Gemini 4(gemini-4-*)는 models_first 로 콕 집을 때만 쓴다 (live_models 에서 빠짐)."""
    import httpx
    from app.core import google_spend as GS
    ok, why = ready()
    if not ok:
        raise VertexError(f"Vertex 를 쓸 수 없음 — {why}")
    cfg: dict = {"maxOutputTokens": max_tokens, "temperature": 0.3}
    if json_mode:
        cfg["responseMimeType"] = "application/json"
    if low_res:
        cfg["mediaResolution"] = "MEDIA_RESOLUTION_LOW"
    sent = vertex_parts(parts) if parts else []
    if prompt or not sent:
        sent.append({"text": prompt})
    body = {"contents": [{"role": "user", "parts": sent}], "generationConfig": cfg}
    if rule:
        body["systemInstruction"] = {"parts": [{"text": rule}]}
    last = None
    order = [m for m in (models_first or []) if _GONE.get(m, 0) < time.time()]
    if not strict:
        order += [m for m in live_models() if m not in order]
    for model in order:
        b = body
        tc = thinking_config(model, thinking_level)
        if tc:
            b = {**body, "generationConfig": {**cfg, "thinkingConfig": tc}}
        try:
            r = httpx.post(_url(model), json=b, timeout=httpx.Timeout(timeout, connect=20),
                           headers={"Authorization": f"Bearer {_token()}", "x-goog-user-project": project(),
                                    "Content-Type": "application/json"})
            if tc and r.status_code == 400 and _thinking_rejected(400, r.text):   # 추론 깊이를 모르는 모델 → 빼고 한 번 더
                r = httpx.post(_url(model), json=body, timeout=httpx.Timeout(timeout, connect=20),
                               headers={"Authorization": f"Bearer {_token()}", "x-goog-user-project": project(),
                                        "Content-Type": "application/json"})
        except httpx.HTTPError as e:
            raise VertexError(f"Vertex 에 연결하지 못함: {type(e).__name__}: {e}") from None
        if r.status_code == 401:
            _TOK.update(token=None, exp=0)
        if r.status_code >= 400:
            try:
                msg = (r.json().get("error") or {}).get("message") or r.text
            except ValueError:
                msg = r.text
            last = VertexError(f"Vertex {model} {r.status_code}: {str(msg)[:400]}", r.status_code)
            if r.status_code == 404:
                _GONE[model] = time.time() + 86400
                continue
            raise last
        j = r.json()
        cands = j.get("candidates") or []
        if not cands:
            raise VertexError(f"Vertex {model} 가 답하지 않음 ({(j.get('promptFeedback') or {}).get('blockReason')})")
        parts = (cands[0].get("content") or {}).get("parts") or []
        text = "".join(p.get("text") or "" for p in parts if not p.get("thought"))
        u = j.get("usageMetadata") or {}
        tin = int(u.get("promptTokenCount") or 0)
        tout = int(u.get("candidatesTokenCount") or 0) + int(u.get("thoughtsTokenCount") or 0)
        cost = GS.add("vertex", model, tin, tout, what)
        use = {"in": tin, "out": tout, "model": f"vertex:google/{model}", "usd": cost, "finish": cands[0].get("finishReason")}
        if not text.strip():
            raise VertexError(f"Vertex {model} 답이 비었음 (끝난 이유 {use['finish']})")
        if not json_mode:
            return text.strip(), use
        from app.modules.reference import free_llm as FL
        try:
            return FL._json_from(text), use
        except ValueError:
            raise VertexError(f"Vertex {model} 답이 JSON 이 아님 (끝난 이유 {use['finish']})") from None
    raise last or VertexError("VERTEX_MODELS 에 쓸 모델이 없음" if not strict else f"고른 모델({', '.join(models_first or [])})을 쓸 수 없음")


def list_models() -> list[str]:
    """이 프로젝트에서 부를 수 있는 Google 게시 모델 이름 (gemini 만). 404 가 날 때 무엇이 있는지 보려고."""
    import httpx
    loc = location()
    host = "aiplatform.googleapis.com" if loc == "global" else f"{loc}-aiplatform.googleapis.com"
    out, token = [], None
    for _ in range(5):
        r = httpx.get(f"https://{host}/v1beta1/publishers/google/models", params={"pageSize": 200, **({"pageToken": token} if token else {})},
                      headers={"Authorization": f"Bearer {_token()}", "x-goog-user-project": project()}, timeout=30)
        if r.status_code >= 400:
            raise VertexError(f"모델 목록 {r.status_code}: {r.text[:300]}", r.status_code)
        j = r.json()
        out += [m.get("name", "").rsplit("/", 1)[-1] for m in j.get("publisherModels") or []]
        token = j.get("nextPageToken")
        if not token:
            break
    return sorted({m for m in out if m.startswith("gemini")})


def status(probe: bool = False) -> dict:
    """화면·점검용. probe=True 면 아주 짧게 실제로 불러 봄 (몇 원)."""
    ok, why = ready()
    out = {"enabled": enabled(), "project": project() or None, "location": location(), "models": models(),
           "live_models": live_models(), "adc": str(_adc_path() or ""), "ready": ok, "why": why}
    if probe and ok:
        t0 = time.time()
        try:
            body, use = generate('{"ok": true} 를 그대로 JSON 으로 답하세요.', "JSON 하나로만 답하세요.", max_tokens=2048, what="점검")
            out["probe"] = {"ok": True, "s": round(time.time() - t0, 1), "answer": body, "use": use}
        except VertexError as e:
            out["probe"] = {"ok": False, "error": str(e)[:400]}
    if probe and enabled() and project():
        try:
            out["available"] = list_models()
        except Exception as e:   # noqa: BLE001
            out["available_error"] = str(e)[:300]
    return out
