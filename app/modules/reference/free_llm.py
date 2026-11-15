"""OpenRouter 밖 무료 통로 (스키마 그대로, v23, 병철 요청 2026-10-11).

왜: OpenRouter 무료 모델은 하루 50번(충전 전)·요청 몰림으로 자주 막힌다. 그래서 회사 무료 API 에 직접 붙고(Gemini·Mistral·Groq),
    그것도 다 막히면 노트북의 Ollama(내려받은 모델, 0원·횟수 제한 없음)가 마지막 예비로 쓴다.
쓰는 곳: 영어 에세이 공장만 — ① 초고 작가 ② Jev 를 못 부를 때 분류를 대신(decide) ③ 주제 없는 글에 새 주제 이름 짓기(ask_json).
설정: config/ai_providers.json 'free_channels' (통로마다 base_url·key_env·prefer·avoid·budget). 키는 .env 에만.
모델 이름은 적어 두지 않고, 통로의 모델 목록(/models)에서 prefer 순서대로 고른다 — 새 판이 나오면 저절로 따라감(24시간마다 목록 새로 받음).
"""
from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path
from typing import Any, Optional

from app.core.db import DATA_DIR
from app.modules.chat import providers as P

MODELS_TTL = 24 * 3600
_AVAIL: dict[str, tuple[float, bool, str]] = {}      # Ollama 가 켜져 있나 (5분 보관)
STATE = Path(DATA_DIR) / "free_channels.json"        # {"seeded": [작가 키…], "chosen": {통로: 모델}}


class FreeError(Exception):
    pass


def channels() -> dict[str, dict]:
    return P.channels()


def is_channel(name: str) -> bool:
    return name in channels()


def is_local(name: str) -> bool:
    return bool((channels().get(name) or {}).get("local"))


def budget(name: str) -> dict:
    b = dict((channels().get(name) or {}).get("budget") or {})
    return {"source_chars": int(b.get("source_chars") or 9000), "style_chars": int(b.get("style_chars") or 7000),
            "max_tokens": int(b.get("max_tokens") or 6000)}


def _state() -> dict:
    try:
        return json.loads(STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save_state(d: dict) -> None:
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")


# ---------------------------------------------------------------- Ollama (노트북)

def _host(c: dict) -> str:
    h = (os.environ.get(c.get("host_env") or "OLLAMA_HOST") or "").strip() or c.get("host") or "http://127.0.0.1:11434"
    if not h.startswith("http"):
        h = "http://" + h
    return h.rstrip("/")


def _ollama_tags(c: dict, timeout: float = 5.0) -> list[str]:
    import httpx
    r = httpx.get(_host(c) + "/api/tags", timeout=timeout)
    r.raise_for_status()
    return [m.get("model") or m.get("name") for m in (r.json().get("models") or []) if m.get("model") or m.get("name")]


def _ollama_chat(c: dict, model: str, messages: list[dict], max_tokens: int, timeout_s: float, json_mode: bool = False) -> dict:
    import httpx
    body: dict[str, Any] = {"model": model, "messages": messages, "stream": False,
                            "options": {"num_ctx": int(c.get("num_ctx") or 16384), "num_predict": int(max_tokens)}}
    if c.get("think") is not None:
        body["think"] = bool(c["think"])     # qwen3 같은 '생각하는' 모델: 생각 글을 빼고 바로 쓰게
    if json_mode:
        body["format"] = "json"
    try:
        r = httpx.post(_host(c) + "/api/chat", json=body, timeout=httpx.Timeout(timeout_s, connect=5.0))
    except httpx.TimeoutException:
        raise P.ProviderError(f"Ollama 가 {int(timeout_s)}초 안에 다 쓰지 못했습니다 — 더 작은 모델을 받거나 budget 을 줄이세요.", 408)
    except httpx.HTTPError as e:
        raise P.ProviderError(f"Ollama 에 닿지 못했습니다 ({type(e).__name__}) — 노트북에서 Ollama 가 켜져 있는지 보세요.", 503)
    if r.status_code >= 400:
        raise P.ProviderError(f"Ollama 오류 {r.status_code}: {r.text[:300]}", r.status_code)
    d = r.json()
    return {"text": (d.get("message") or {}).get("content") or "",
            "usage": {"prompt_tokens": d.get("prompt_eval_count"), "completion_tokens": d.get("eval_count")}}


# ---------------------------------------------------------------- 통로 상태·모델 고르기

def usable(name: str) -> tuple[bool, str]:
    """(쓸 수 있나, 못 쓰면 이유)."""
    c = channels().get(name)
    if not c:
        return False, "설정에 없는 통로"
    if c.get("local"):
        hit = _AVAIL.get(name)
        if hit and time.time() - hit[0] < 300:
            return hit[1], hit[2]
        try:
            tags = _ollama_tags(c, timeout=3.0)
            res = (True, "") if tags else (False, "Ollama 는 켜져 있지만 받아 둔 모델이 없음 (명령창에서 ollama pull exaone3.5:7.8b 등)")
        except Exception:   # noqa: BLE001
            res = (False, "Ollama 가 꺼져 있거나 설치되지 않음 (ollama.com/download)")
        _AVAIL[name] = (time.time(), *res)
        return res
    if not P.has_key(name):
        return False, f".env 에 {c.get('key_env')} 없음"
    return True, ""


def models(name: str, refresh: bool = False) -> list[str]:
    c = channels()[name]
    if c.get("local"):
        return _ollama_tags(c)
    path = Path(DATA_DIR) / f"free_models_{name}.json"
    if not refresh:
        try:
            d = json.loads(path.read_text(encoding="utf-8"))
            if time.time() - float(d.get("at") or 0) < MODELS_TTL and d.get("models"):
                return d["models"]
        except (OSError, ValueError):
            pass
    data = P.get_json(name, "/models")
    items = data.get("data") if isinstance(data, dict) else data
    if not isinstance(items, list):
        items = (data or {}).get("models") or []
    ids = []
    for m in items:
        i = m.get("id") if isinstance(m, dict) else m
        if isinstance(i, str) and i:
            ids.append(i[7:] if i.startswith("models/") else i)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"at": time.time(), "models": ids}, ensure_ascii=False), encoding="utf-8")
    return ids


def _ver(mid: str) -> tuple:
    nums = [float(x) for x in re.findall(r"\d+(?:\.\d+)?", mid)[:3]]
    return tuple(nums) + ((1,) if "latest" in mid else (0,))


def choose(name: str, ids: Optional[list[str]] = None) -> Optional[str]:
    c = channels()[name]
    ids = models(name) if ids is None else ids
    avoid = [a.lower() for a in c.get("avoid") or []]
    ok = [i for i in ids if not any(a in i.lower() for a in avoid)]
    for pat in c.get("prefer") or []:
        hits = [i for i in ok if re.search(pat, i, re.I)]
        if hits:
            return sorted(hits, key=_ver, reverse=True)[0]
    return sorted(ok, key=_ver, reverse=True)[0] if ok else None


def status(refresh: bool = False) -> list[dict]:
    """화면·검토용: 통로마다 키·켜짐·고른 모델·한도 메모."""
    out = []
    for name, c in channels().items():
        ok, why = usable(name)
        model, err = None, None
        if ok:
            try:
                model = choose(name, models(name, refresh=refresh))
            except Exception as e:   # noqa: BLE001
                err = f"{type(e).__name__}: {e}"[:200]
        out.append({"name": name, "label": c.get("label", name), "local": bool(c.get("local")), "usable": ok and not err and bool(model),
                    "why": err or why or (None if model else "고를 모델이 없음"), "model": model, "key_env": c.get("key_env"),
                    "signup": c.get("signup"), "budget": budget(name)})
    return out


# ---------------------------------------------------------------- 부르기

def chat(name: str, model: str, messages: list[dict], max_tokens: int, timeout_s: Optional[float] = None,
         json_mode: bool = False) -> dict:
    c = channels()[name]
    if c.get("local"):
        return _ollama_chat(c, model, messages, max_tokens, float(timeout_s or c.get("timeout_s") or 1800), json_mode)
    over = {"response_format": {"type": "json_object"}} if json_mode else None
    return P.stream(name, model, messages, None, max_tokens=max_tokens, timeout_s=float(timeout_s or 300), body_override=over)


THINK_TAGS = ("think", "thought", "thinking", "reasoning", "reflection")


def clean(text: str) -> str:
    """생각 글을 걷어낸다 — <think>·<thought>·<thinking>·<reasoning>·<reflection> (v51.2: Gemma 4 는 <thought> 로 1만 자를 앞에 붙임).
    닫는 표시가 없으면 여는 표시부터 첫 JSON 앞까지를 버린다."""
    t = text or ""
    for tag in THINK_TAGS:
        t = re.sub(rf"<{tag}>.*?</{tag}>", "", t, flags=re.S | re.I)
    for tag in THINK_TAGS:
        m = re.search(rf"<{tag}>", t, re.I)
        if m:
            rest = t[m.end():]
            j = re.search(r"```(?:json)?\s*\{|^\s*\{", rest, re.M)
            t = t[:m.start()] + (rest[j.start():] if j else "")
    return t.strip()


def _json_from(text: str) -> Any:
    """글에서 JSON 을 꺼낸다: 통째로 → ```json 블록(마지막부터) → 글 안의 온전한 {…} 가운데 가장 긴 것 (v51.2 — 앞에 생각 글이 붙어도)."""
    t = clean(text)
    s0 = re.sub(r"^```(?:json)?\s*|\s*```$", "", t.strip())
    try:
        return json.loads(s0)
    except ValueError:
        pass
    for blk in reversed(re.findall(r"```(?:json)?\s*(\{.*?\})\s*```", t, re.S)):
        try:
            return json.loads(blk)
        except ValueError:
            continue
    dec, best, tried = json.JSONDecoder(), None, 0
    for m in re.finditer(r"\{", t):
        if tried >= 400:
            break
        tried += 1
        try:
            obj, end = dec.raw_decode(t, m.start())
        except ValueError:
            continue
        if isinstance(obj, dict) and (best is None or end - m.start() > best[1]):
            best = (obj, end - m.start())
            if end - m.start() > len(t) * 0.5:
                break
    if best:
        return best[0]
    raise ValueError("JSON 을 찾지 못함")


def order(kind: str = "classify") -> list[str]:
    """분류·이름 짓기에 쓸 통로 순서 (설정 free_classifier_order, 쓸 수 있는 것만)."""
    names = [n for n in (P.config().get("free_classifier_order") or []) if n in channels()]
    names += [n for n, c in channels().items() if n not in names and c.get(kind)]
    return [n for n in names if channels()[n].get(kind, True) and usable(n)[0]]


def ask_json(system: str, user: str, max_tokens: int = 2000, kind: str = "classify", task: Optional[str] = None) -> tuple[Any, str]:
    """JSON 답을 받는다 → (답, 이름표 who). v51: 배차가 켜져 있으면 Jev 가 이 일(task)에 맞는 모델을 고른다(textllm.text_llm 과 같은 길).
    배차가 꺼졌거나 고장 나면 예전처럼 통로를 차례로."""
    from app.modules.chat import models as M
    try:
        from app.modules.chat import conductor as C
        if C.enabled():
            from app.modules.youtube import textllm as T
            body, use = T.text_llm(f"{system}\n\n{user}", max_tokens=max_tokens, use_gemini=True, task=task or f"reference.{kind}")
            return body, _who(use)
    except Exception:   # noqa: BLE001 — 아래 예전 길
        pass
    errors = []
    for name in order(kind):
        try:
            mid = choose(name)
        except Exception as e:   # noqa: BLE001
            errors.append(f"{name}: {e}")
            continue
        if not mid or M.cooling(mid):
            continue
        msgs = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        try:
            try:
                r = chat(name, mid, msgs, max_tokens, json_mode=True)
            except P.ProviderError as e:
                if e.status == 400 and not is_local(name):     # json 모드를 안 받는 모델
                    r = chat(name, mid, msgs, max_tokens)
                else:
                    raise
            return _json_from(r.get("text") or ""), M.who_for(f"{name}:{mid}")
        except P.ProviderError as e:
            sw = P.switch_reason(e.status, str(e))
            if sw:
                M.cool(mid, sw[1], sw[0])
            errors.append(f"{name}: {str(e)[:160]}")
        except ValueError as e:
            errors.append(f"{name}: JSON 이 아닌 답 ({e})"[:160])
    raise FreeError("무료 LLM 을 부르지 못했습니다 — " + ("; ".join(errors) if errors else
                    "쓸 수 있는 무료 통로가 없음 (.env 에 GEMINI_API_KEY 등, 또는 Ollama — config/무료_LLM_설정방법.txt)"))


def _who(use: dict) -> str:
    """배차로 답한 모델 → 이름표 (claude | ai:회사/모델)."""
    from app.modules.chat import models as M
    unit = str((use or {}).get("unit") or "")
    if unit.startswith("claude"):
        return "claude"
    name, _, mid = str((use or {}).get("model") or unit).partition(":")
    if unit == "gemini" and not mid:
        name, mid = "gemini", name
    try:
        return M.who_for(f"{'gemini' if name == 'gemma' else name}:{mid}")
    except Exception:   # noqa: BLE001
        return "ai:unknown/model"


# ---------------------------------------------------------------- Jev 대신 분류 (같은 질문 → 같은 모양의 답)

def decide(state: dict, questions: dict, max_text: int = 14000) -> dict:
    """jev.decide 와 같은 질문 묶음을 무료 LLM 에게 JSON 으로 물어 같은 모양({answers, cost_usd 0, who})으로 돌려준다.
    Jev 처럼 '보정된 확률'은 아니다 — LLM 이 스스로 매긴 0~1 값. 그래서 Jev 를 쓸 수 있으면 Jev 가 먼저."""
    lines = []
    for qid, q in questions.items():
        t = q.get("type")
        crit = q.get("criteria")
        if t == "noul":
            lines.append(f'"{qid}": number 0..1 = probability that YES. {q["instructions"]} YES = {crit["true"]} / NO = {crit["false"]}')
        elif t == "choice":
            opts = "; ".join(f'"{k}" = {v}' for k, v in crit.items())
            lines.append(f'"{qid}": one of [{", ".join(json.dumps(k, ensure_ascii=False) for k in crit)}]. {q["instructions"]} Options: {opts}')
        elif t == "score":
            lv = "; ".join(f"{i} = {v}" for i, v in enumerate(crit))
            lines.append(f'"{qid}": number 0..{len(crit) - 1} (decimals allowed). {q["instructions"]} Levels: {lv}')
    system = ("You are a careful classifier. Read the document and answer every question. Reply with ONE JSON object only, "
              "no prose, with exactly these keys:\n" + "\n".join(lines))
    doc = dict(state)
    if isinstance(doc.get("text"), str):
        doc["text"] = doc["text"][:max_text]
    user = "DOCUMENT:\n" + json.dumps(doc, ensure_ascii=False)
    raw, who = ask_json(system, user, max_tokens=1500 + 12 * len(questions))   # 생각하는 모델은 생각에도 토큰을 씀
    if not isinstance(raw, dict):
        raise FreeError("분류 답이 JSON 객체가 아닙니다.")
    answers: dict[str, Any] = {}
    for qid, q in questions.items():
        v = raw.get(qid)
        t = q.get("type")
        try:
            if t == "noul":
                p = 1.0 if v is True else 0.0 if v is False else float(v)
                answers[qid] = {"type": "noul", "noul": max(0.0, min(1.0, p))}
            elif t == "choice":
                c = str(v) if v is not None else None
                if c not in q["criteria"]:
                    c = next((k for k in q["criteria"] if c and k.lower() == c.lower()), None)
                if c is not None:
                    answers[qid] = {"type": "choice", "choice": c, "confidence": 0.8, "probabilities": {c: 0.8}}
            elif t == "score":
                answers[qid] = {"type": "score", "score": max(0.0, min(float(len(q["criteria"]) - 1), float(v)))}
        except (TypeError, ValueError):
            continue
    return {"answers": answers, "cost_usd": 0.0, "input_tokens": 0, "raw": [], "who": who}


# ---------------------------------------------------------------- 초고 작가 자동 채우기

def sync_writers() -> list[str]:
    """쓸 수 있는 통로마다 고른 모델을 초고 작가(essay_writers)로 넣는다(통로마다 하나).
    병철이 뺀 작가는 다시 넣지 않는다(seeded 에 남김). 통로가 더 새 모델을 고르면 새 것을 넣고 예전 자동 작가는 끈다."""
    from app.core.db import get_conn
    from app.core import authors
    st = _state()
    seeded = set(st.get("seeded") or [])
    chosen = dict(st.get("chosen") or {})
    added = []
    conn = get_conn()
    try:
        for name, c in channels().items():
            if not usable(name)[0]:
                continue
            try:
                mid = choose(name)
            except Exception:   # noqa: BLE001
                continue
            if not mid:
                continue
            key = f"{name}:{mid}"
            old = chosen.get(name)
            chosen[name] = mid
            if key in seeded:
                continue
            seeded.add(key)
            label = f"{authors.pretty_model(mid.replace(':', ' '))} · {c.get('label', name).split(' (')[0]}"
            sort = 900 if c.get("local") else 500
            with conn:
                conn.execute("INSERT INTO essay_writers (key, label, sort) VALUES (?, ?, ?) ON CONFLICT(key) DO NOTHING",
                             (key, label[:60], sort))
                if old and old != mid:
                    conn.execute("UPDATE essay_writers SET enabled = 0 WHERE key = ?", (f"{name}:{old}",))
            added.append(key)
    finally:
        conn.close()
    st["seeded"], st["chosen"] = sorted(seeded), chosen
    _save_state(st)
    return added
