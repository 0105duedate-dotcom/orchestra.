"""모델 목록 (스키마 v19): 통로가 파는 전체 모델(catalog) · 병철이 고른 내 모델(ai_models) · 이번 달 비용.

- catalog: OpenRouter 의 /models 를 하루 한 번 받아 data/ai_catalog_<통로>.json 에 보관. 도구 부르기를 지원하는 모델만 고를 수 있다
  (도구가 없으면 orchestra DB 를 읽고 쓸 수 없으므로).
- 내 모델: 처음 키가 생기면 config 의 featured 회사마다 가장 최근 모델을 하나씩 자동으로 넣는다(병철이 끄거나 지울 수 있음).
- 가격은 '100만 토큰당 달러'로 바꿔 보여 준다 (토큰 = 글자 조각, 한국어 한 글자 ≈ 1~2 토큰).
"""
from __future__ import annotations

import json
import re
import os
import time
from datetime import date
from pathlib import Path
from typing import Any, Optional

from app.core import authors
from app.core.db import DATA_DIR, get_conn
from app.modules.chat import providers as P

CATALOG_TTL = 24 * 3600
KEYINFO_TTL = 300
_KEYINFO: dict[str, tuple[float, Any]] = {}
CLAUDE_KEY = "claude"          # 노트북 Claude 구독 엔진 (v17)


class ModelError(Exception):
    pass


def _q(sql: str, params=()) -> list[dict]:
    conn = get_conn()
    try:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]
    finally:
        conn.close()


def _x(sql: str, params=()) -> None:
    conn = get_conn()
    try:
        with conn:
            conn.execute(sql, params)
    finally:
        conn.close()


def split_key(key: str) -> tuple[str, str]:
    """'openrouter:openai/gpt-6.1-sol' → ('openrouter', 'openai/gpt-6.1-sol')."""
    if key == CLAUDE_KEY:
        return CLAUDE_KEY, ""
    prov, sep, mid = (key or "").partition(":")
    if not sep or not mid:
        raise ModelError(f"모델 이름이 올바르지 않습니다: {key}")
    return prov, mid


def who_for(key: str) -> str:
    """대화 모델 → 이름표 (Claude 구독 = 'claude', 다른 모델 = 'ai:회사/모델')."""
    if key == CLAUDE_KEY:
        return "claude"
    prov, mid = split_key(key)
    ch = P.providers().get(prov) or P.channels().get(prov) or {}
    vendor = ch.get("vendor")
    if ch.get("local"):
        mid = mid.replace(":", "-")      # Ollama 'qwen3:8b' — 크기 꼬리를 살림 (ai_who 는 ':' 뒤를 버림)
    if vendor and "/" not in mid:
        mid = f"{vendor}/{mid}"
    return authors.ai_who(mid)


# ---------------------------------------------------------------- 전체 목록 (catalog)

def _per_m(v) -> Optional[float]:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return round(x * 1_000_000, 4) if x >= 0 else None


def _tools_guess(mid: str, cfg: dict) -> Optional[bool]:
    """v50: 목록에 도구 지원 표시가 없는 통로(NVIDIA NIM)는 이름으로 짐작 — config tools_match(정규식)에 맞고 avoid 에 안 걸리면 True."""
    pats = cfg.get("tools_match")
    if not pats:
        return None
    low = mid.lower()
    if any(w in low for w in cfg.get("avoid") or []):
        return False
    return any(re.search(x, low) for x in pats)


def _simplify(m: dict, prov: str) -> dict:
    mid = m.get("id", "")
    pr = m.get("pricing") or {}
    params = m.get("supported_parameters") or []
    cfg = P.providers().get(prov) or {}
    guess = _tools_guess(mid, cfg)
    if guess is not None:
        params = ["tools"] if guess else []
    if cfg.get("free") and not pr:
        pr = {"prompt": "0", "completion": "0"}
    name = (m.get("name") or "").strip()
    if ": " in name:              # 'OpenAI: GPT-6.1 Sol' → 'GPT-6.1 Sol' (회사는 따로 보여 줌)
        name = name.split(": ", 1)[1]
    return {"key": f"{prov}:{mid}", "provider": prov, "model_id": mid, "name": name or authors.pretty_model(mid),
            "company": authors.company_of(mid), "vendor": mid.split("/")[0] if "/" in mid else "",
            "context_length": m.get("context_length"), "price_in": _per_m(pr.get("prompt")), "price_out": _per_m(pr.get("completion")),
            "tools": "tools" in params, "created": m.get("created") or 0,
            "input": (m.get("architecture") or {}).get("input_modalities") or [],
            "description": (m.get("description") or "")[:300]}


def _catalog_path(prov: str) -> Path:
    return Path(DATA_DIR) / f"ai_catalog_{prov}.json"


def catalog(prov: str = "openrouter", refresh: bool = False) -> dict:
    """통로가 파는 모델 전체 (하루 한 번 새로). 네트워크가 안 되면 받아 둔 것."""
    path = _catalog_path(prov)
    cached = None
    if path.exists():
        try:
            cached = json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            cached = None
    fresh = cached and time.time() - cached.get("fetched_at", 0) < CATALOG_TTL
    if refresh or not fresh:
        p = P.get(prov)
        if p.get("catalog"):
            try:
                raw = P.get_json(prov, p["catalog"], auth=bool(p.get("catalog_auth")))
                items = [_simplify(m, prov) for m in (raw.get("data") or []) if m.get("id")]
                cached = {"provider": prov, "fetched_at": time.time(), "models": items}
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps(cached, ensure_ascii=False), encoding="utf-8")
                try:   # v27: 목록을 새로 받으면 '내 모델'에 적어 둔 가격도 같이 새로 (전에는 넣을 때 값 그대로 남았음)
                    refresh_prices(prov)
                except Exception:
                    pass
            except P.ProviderError as e:
                if not cached:
                    return {"provider": prov, "fetched_at": None, "models": [], "error": str(e)}
                cached["error"] = str(e)
    return cached or {"provider": prov, "fetched_at": None, "models": []}


def search_catalog(prov: str = "openrouter", q: str = "", company: str = "", tools_only: bool = True, limit: int = 60) -> dict:
    cat = catalog(prov)
    words = [w for w in (q or "").lower().split() if w]
    mine = {m["key"] for m in my_models(include_off=True)}
    blocked = app_only()
    from app.modules.chat import probe
    hidden = 0
    out = []
    for m in cat.get("models", []):
        if tools_only and not m["tools"]:
            continue
        if company and m["vendor"] != company:
            continue
        hay = f"{m['model_id']} {m['name']} {m['company']}".lower()
        if words and not all(w in hay for w in words):
            continue
        bad = "앱 전용" if m["model_id"] in blocked else probe.is_bad(m["model_id"])
        if bad:   # v22 병철: 안 되는 모델은 아예 드러냄
            hidden += 1
            continue
        out.append({**m, "mine": m["key"] in mine, "app_only": False, "unusable": None})
    out.sort(key=lambda m: (bool(m["unusable"]), -m["created"]))
    vendors = sorted({m["vendor"] for m in cat.get("models", []) if m["tools"] and m["vendor"]})
    return {"models": out[:limit], "total": len(out), "hidden_unusable": hidden, "fetched_at": cat.get("fetched_at"), "error": cat.get("error"),
            "vendors": [{"vendor": v, "company": authors.company_of(v + "/x")} for v in vendors]}


# ---------------------------------------------------------------- 내 모델

def my_models(include_off: bool = False) -> list[dict]:
    rows = _q("SELECT * FROM ai_models " + ("" if include_off else "WHERE enabled = 1 ") + "ORDER BY sort, added_at")
    for r in rows:
        r["who"] = who_for(r["key"])
        r["label"] = r["label"] or authors.pretty_model(r["model_id"])
    return rows


def names() -> dict:
    """이름표 → 병철이 붙인 이름 (authors.label 에 넘김)."""
    out = {}
    for r in _q("SELECT key, model_id, label FROM ai_models"):
        try:
            out[who_for(r["key"])] = r["label"] or authors.pretty_model(r["model_id"])
        except (ModelError, ValueError):
            pass
    return out


def get_model(key: str) -> dict:
    r = _q("SELECT * FROM ai_models WHERE key = ?", (key,))
    if not r:
        raise ModelError(f"내 모델 목록에 없는 모델입니다: {key} — '모델 찾기'에서 먼저 넣어 주세요.")
    r[0]["who"] = who_for(key)
    r[0]["label"] = r[0]["label"] or authors.pretty_model(r[0]["model_id"])
    return r[0]


def add_model(key: str, label: Optional[str] = None) -> dict:
    prov, mid = split_key(key)
    P.get(prov)
    m = next((x for x in catalog(prov).get("models", []) if x["model_id"] == mid), None)
    if m and not m["tools"]:
        raise ModelError(f"{mid} 는 도구 부르기를 지원하지 않아 orchestra 자료를 읽고 쓸 수 없습니다 — 다른 모델을 고르세요.")
    if unusable(mid):
        raise ModelError(f"{mid} 는 지금 orchestra 에서 쓸 수 없습니다 ({unusable(mid)}).")
    if mid in app_only():
        raise ModelError(f"{mid} 는 OpenRouter 가 특정 코딩 에이전트 앱에서만 쓰게 막아 둔 모델이라 orchestra 에서는 쓸 수 없습니다.")
    who_for(key)   # 이름표로 바꿀 수 있는지 확인
    n = (_q("SELECT COALESCE(MAX(sort), 0) AS s FROM ai_models")[0]["s"] or 0) + 10
    _x("INSERT INTO ai_models (key, provider, model_id, label, company, sort, context_length, price_in, price_out, tools) "
       "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(key) DO UPDATE SET enabled = 1",
       (key, prov, mid, (label or "").strip() or (m["name"] if m else None), authors.company_of(mid), n,
        m["context_length"] if m else None, m["price_in"] if m else None, m["price_out"] if m else None, 1))
    return get_model(key)


def update_model(key: str, **f) -> dict:
    if not _q("SELECT 1 FROM ai_models WHERE key = ?", (key,)):
        raise ModelError(f"내 모델 목록에 없는 모델입니다: {key}")
    sets, vals = [], []
    for k in ("label", "enabled", "sort", "note"):
        if f.get(k) is not None:
            sets.append(f"{k} = ?")
            vals.append(f[k])
    if sets:
        _x(f"UPDATE ai_models SET {', '.join(sets)} WHERE key = ?", (*vals, key))
    r = _q("SELECT * FROM ai_models WHERE key = ?", (key,))[0]
    r["who"] = who_for(key)
    return r


def delete_model(key: str) -> None:
    _x("DELETE FROM ai_models WHERE key = ?", (key,))
    mark_seeded("ai_models")   # 병철이 손으로 뺐으면 다시 자동으로 채우지 않는다 (2026-10-11 버그: 전부 빼면 처음처럼 다시 들어옴)


# ---------------------------------------------------------------- 처음 한 번만 자동으로 채우기 표시

def _flags_path() -> Path:
    return Path(DATA_DIR) / "ai_seeded.json"


def seeded(name: str) -> bool:
    try:
        return bool(json.loads(_flags_path().read_text(encoding="utf-8")).get(name))
    except (OSError, ValueError):
        return False


def mark_seeded(name: str, value: bool = True) -> None:
    p = _flags_path()
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        d = {}
    d[name] = value
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")


# ---------------------------------------------------------------- 잠시 막힌 모델 쉬게 하기 (v22, 429·제공사 바쁨 등)
_COOL: dict[str, tuple[float, str]] = {}   # 모델 id → (풀리는 때 monotonic, 이유). 서버를 다시 켜면 비워짐


def cool(model_id: str, seconds: float, why: str) -> None:
    _COOL[model_id] = (time.monotonic() + seconds, why)


def cooling(model_id: str) -> Optional[str]:
    v = _COOL.get(model_id)
    if not v:
        return None
    if v[0] <= time.monotonic():
        _COOL.pop(model_id, None)
        return None
    return v[1]


# ---------------------------------------------------------------- 특정 앱에서만 쓰게 막힌 모델 (v22, 2026-10-11 Inkling Small 무료 판)

def app_only() -> set[str]:
    try:
        return set(json.loads(_flags_path().read_text(encoding="utf-8")).get("app_only") or [])
    except (OSError, ValueError):
        return set()


def mark_app_only(model_id: str) -> None:
    p = _flags_path()
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        d = {}
    d["app_only"] = sorted(set(d.get("app_only") or []) | {model_id})
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")


def unusable(model_id: str) -> Optional[str]:
    """대화창에서 못 쓰는 모델이면 이유: 앱 전용 · 미리 시험(probe)에서 도구 부르기가 안 됨."""
    if model_id in app_only():
        return "앱 전용"
    from app.modules.chat import probe
    return probe.is_bad(model_id)


def hide_everywhere(model_id: str, why: str) -> None:
    """시험에서 안 된 모델: 내 모델에 켜져 있으면 끈다(지우지 않음 — 다시 되면 병철이 켤 수 있게)."""
    _x("UPDATE ai_models SET enabled = 0, note = ? WHERE model_id = ? AND enabled = 1", (f"자동으로 끔: {why}"[:200], model_id))


def block_app_only(key: str) -> Optional[dict]:
    """그 모델을 '앱 전용'으로 적고 내 모델에서 끈다. 켜진 다른 회사 모델이 하나도 안 남으면
    도구를 지원하는 가장 최근 무료 모델(다른 회사) 하나를 대신 넣는다 — 넣은 모델을 돌려줌."""
    prov, mid = split_key(key)
    mark_app_only(mid)
    if _q("SELECT 1 FROM ai_models WHERE key = ?", (key,)):
        _x("UPDATE ai_models SET enabled = 0, note = ? WHERE key = ?", ("OpenRouter 가 특정 앱에서만 쓰게 막은 모델 — 자동으로 끔", key))
    if _q("SELECT 1 FROM ai_models WHERE enabled = 1 AND provider = ?", (prov,)):
        return None
    blocked, vendor = app_only(), mid.split("/")[0]
    for m in sorted(catalog(prov).get("models", []), key=lambda m: -(m.get("created") or 0)):
        if (m["tools"] and m["model_id"] not in blocked and not unusable(m["model_id"]) and m["vendor"] != vendor and (m.get("context_length") or 0) >= 32000
                and (m.get("price_in") or 0) == 0 and (m.get("price_out") or 0) == 0 and m["model_id"] != "openrouter/free"
                and not any(w in m["model_id"] for w in ("guard", "safety", "embed", "audio", "image", "lyria", "omni"))):
            try:
                return add_model(m["key"])
            except ModelError:
                continue
    return None


def refresh_prices(prov: str = "openrouter") -> None:
    cat = {m["model_id"]: m for m in catalog(prov).get("models", [])}
    for r in _q("SELECT key, model_id FROM ai_models WHERE provider = ?", (prov,)):
        m = cat.get(r["model_id"])
        if m:
            _x("UPDATE ai_models SET price_in = ?, price_out = ?, context_length = ?, tools = ? WHERE key = ?",
               (m["price_in"], m["price_out"], m["context_length"], 1 if m["tools"] else 0, r["key"]))


def seed_defaults(prov: str = "openrouter", force: bool = False) -> list[str]:
    """처음 한 번만(키가 생겼고 내 모델이 비어 있을 때): 대표 회사마다 도구를 지원하는 가장 최근 모델 하나씩.
    한 번 채웠거나 병철이 모델을 뺀 적이 있으면 다시 채우지 않는다 — 화면 [대표 모델 넣기](force)로만."""
    if not P.has_key(prov):
        return []
    if _q("SELECT 1 FROM ai_models LIMIT 1"):
        if not seeded("ai_models"):
            mark_seeded("ai_models")
        if not force:
            return []
    elif seeded("ai_models") and not force:
        return []
    mark_seeded("ai_models")
    cat = catalog(prov).get("models", [])
    added = []
    for vendor in P.config().get("featured") or []:
        cands = [m for m in cat if m["vendor"] == vendor and m["tools"] and ":" not in m["model_id"]
                 and not any(w in m["model_id"] for w in ("preview", "beta", "-exp", "guard", "embed", "audio", "image", "search", "realtime"))]
        if not cands:
            continue
        cands.sort(key=lambda m: -m["created"])
        try:
            add_model(cands[0]["key"])
            added.append(cands[0]["key"])
        except (ModelError, P.ProviderError):
            pass
    return added


def seed_provider(prov: str, force: bool = False) -> list[str]:
    """v50: 통로마다 따로 처음 한 번 — config 의 seed(정규식 순서)에 맞는 도구 모델을 seed_n 개 '내 모델'에 넣음 (NVIDIA NIM).
    한 번 넣으면 다시 넣지 않음(data/ai_seeded.json 'ai_models:<통로>'). 병철이 빼도 다시 들어오지 않는다."""
    p = P.providers().get(prov) or {}
    pats, flag = p.get("seed") or [], f"ai_models:{prov}"
    if not pats or not P.has_key(prov) or (seeded(flag) and not force):
        return []
    cat = [m for m in catalog(prov).get("models", []) if m["tools"]]
    if not cat:
        return []   # 목록을 아직 못 받음 — 다음에 다시
    mark_seeded(flag)
    added, used = [], set()
    for pat in pats:
        if len(added) >= int(p.get("seed_n") or 4):
            break
        cands = [m for m in cat if re.search(pat, m["model_id"].lower()) and m["key"] not in used and not unusable(m["model_id"])]
        if not cands:
            continue
        cands.sort(key=lambda m: (-len(re.findall(r"\d+", m["model_id"])), m["model_id"]), reverse=False)
        cands.sort(key=lambda m: [int(x) for x in re.findall(r"\d+", m["model_id"])][:3], reverse=True)   # 숫자(판)가 큰 것부터
        try:
            add_model(cands[0]["key"])
            added.append(cands[0]["key"]); used.add(cands[0]["key"])
        except (ModelError, P.ProviderError):
            pass
    return added


# ---------------------------------------------------------------- 비용

def monthly_limit() -> float:
    v = (os.environ.get("ORCHESTRA_AI_MONTHLY_USD") or "").strip()
    try:
        return float(v) if v else float(P.config().get("monthly_limit_usd_default") or 10)
    except ValueError:
        return 10.0


def month_cost(month: Optional[str] = None) -> dict:
    month = month or date.today().strftime("%Y-%m")
    rows = _q("SELECT model, result FROM chat_runs WHERE engine != 'claude' AND substr(started_at, 1, 7) = ?", (month,))
    by: dict[str, dict] = {}
    total = 0.0
    for r in rows:
        try:
            res = json.loads(r["result"]) if r["result"] else {}
        except ValueError:
            res = {}
        c = float(res.get("cost_usd") or 0)
        total += c
        b = by.setdefault(r["model"] or "?", {"model": r["model"], "cost_usd": 0.0, "runs": 0, "tokens_in": 0, "tokens_out": 0})
        b["cost_usd"] += c
        b["runs"] += 1
        b["tokens_in"] += int(res.get("tokens_in") or 0)
        b["tokens_out"] += int(res.get("tokens_out") or 0)
    # v27: Jev(TypeSafe, 유료 — 읽는 쪽 100만 토큰당 $0.042) 비용도 합계·한도에 넣는다 — 대화의 '자동' 고르기 + 레퍼런스 에세이 분류
    jev_chat, n_chat = 0.0, 0
    for r in _q("SELECT meta FROM chat_messages WHERE role = 'user' AND substr(created_at, 1, 7) = ? AND meta LIKE '%cost_usd%'", (month,)):
        try:
            c = float(((json.loads(r["meta"]) or {}).get("route") or {}).get("cost_usd") or 0)
        except (ValueError, TypeError, AttributeError):
            c = 0.0
        if c > 0:
            jev_chat += c
            n_chat += 1
    try:
        e = _q("SELECT COUNT(*) AS n, COALESCE(SUM(cost_usd), 0) AS c FROM essays WHERE cost_usd > 0 AND substr(indexed_at, 1, 7) = ?", (month,))[0]
    except Exception:   # 에세이 표가 없으면
        e = {"n": 0, "c": 0}
    for key, label, c, n in (("jev:route", "Jev — 대화 '자동' 모델 고르기", jev_chat, n_chat),
                             ("jev:essays", "Jev — 레퍼런스 에세이 분류", float(e["c"] or 0), int(e["n"] or 0))):
        if c > 0:
            by[key] = {"model": key, "label": label, "cost_usd": c, "runs": n, "tokens_in": 0, "tokens_out": 0, "jev": True}
            total += c
    for b in by.values():
        b["cost_usd"] = round(b["cost_usd"], 6 if b.get("jev") else 4)
    return {"month": month, "total_usd": round(total, 4), "limit_usd": monthly_limit(),
            "by_model": sorted(by.values(), key=lambda b: -b["cost_usd"]),
            "note": "Claude 구독(노트북 Claude)은 정액이라 여기 넣지 않음 · OpenRouter 는 답마다 OpenRouter 가 알려 준 실제 금액(usage.cost), 없으면 토큰 × 가격으로 어림"}


def key_info(prov: str = "openrouter") -> Optional[dict]:
    """통로 키의 잔액·한도 (5분 보관). 키 값은 내보내지 않는다."""
    p = P.providers().get(prov)
    if not p or not p.get("key_info") or not P.has_key(prov):
        return None
    hit = _KEYINFO.get(prov)
    if hit and time.time() - hit[0] < KEYINFO_TTL:
        return hit[1]
    try:
        d = (P.get_json(prov, p["key_info"], timeout_s=8) or {}).get("data") or {}
        info = {k: d.get(k) for k in ("limit", "limit_remaining", "limit_reset", "usage", "usage_daily", "usage_monthly", "is_free_tier")}
    except P.ProviderError as e:
        info = {"error": str(e)}
    _KEYINFO[prov] = (time.time(), info)
    return info


def heal_app_only() -> list[str]:
    """예전에 '앱 전용' 오류로 실패한 모델이 아직 켜져 있으면 끈다 (대화창이 모델 목록을 읽을 때마다, 가벼운 조회 한 번)."""
    done = []
    for r in _q("SELECT DISTINCT model FROM chat_runs WHERE state = '실패' AND (error LIKE '%agentic harness%' OR error LIKE '%특정 앱에서만%' "
                "OR error LIKE '%정해 둔 코딩 에이전트%')"):
        k = r["model"] or ""
        if ":" in k and _q("SELECT 1 FROM ai_models WHERE key = ? AND enabled = 1", (k,)):
            block_app_only(k)
            done.append(k)
    return done


GEMINI_MODELS = [   # v60 (병철 2026-12-01): AI 대화 드롭다운의 Gemini — (키, 이름, 가격 in/out 100만 토큰당 $, 도구)
    ("google_vertex:google/gemini-3.1-pro-preview", "Gemini 3.1 Pro (Vertex)", 2.0, 12.0, 1),
    ("google_fast:google/gemini-3.8-flash", "Gemini 3.8 Flash (Vertex / Paid)", 0.75, 3.75, 1),   # 2.5 Flash 는 2026-12 새 사용자에게 닫힘(404)
    ("gemini_cli:google/gemini-cli", "Gemini CLI (Pro 구독)", 0.0, 0.0, 0),
]
GEMINI4_MODELS = [   # v65 (병철 2026-12-03): Gemini 4 전 모델 — 같은 Vertex 통로(크레딧·ENABLE_VERTEX), Jev 자동에서는 빠짐. 가격 = Vertex 표 (100만 토큰당 $)
    ("google_vertex:google/gemini-4-neon", "Gemini 4 Neon (Vertex)", 3.0, 15.0, 1),
    ("google_vertex:google/gemini-4-argon", "Gemini 4 Argon (Vertex)", 4.0, 20.0, 1),
    ("google_vertex:google/gemini-4-hydrogen", "Gemini 4 Hydrogen (Vertex)", 1.5, 7.5, 1),
    ("google_vertex:google/gemini-4-carbon", "Gemini 4 Carbon (Vertex)", 4.0, 20.0, 1),
]


def seed_gemini(force: bool = False) -> list[str]:
    """v60: Gemini 세 모델(+ v65 Gemini 4 네 모델)을 '내 모델'에 한 번만 넣는다 (병철이 빼면 다시 넣지 않음 — data/ai_seeded.json 'ai_models:gemini').
    가격은 화면 표시용 — 실제 돈은 google_spend 장부가 세고 막는다. 통로가 아직 안 되면(ENABLE_VERTEX 꺼짐 등) 드롭다운에 '키 없음'으로 보임."""
    added = []
    for flag, rows in (("ai_models:gemini", GEMINI_MODELS), ("ai_models:gemini4", GEMINI4_MODELS)):   # v65: Gemini 4 는 따로 한 번
        if seeded(flag) and not force:
            continue
        for key, label, pin, pout, tools in rows:
            prov, mid = split_key(key)
            if not P.providers().get(prov):
                continue
            n = (_q("SELECT COALESCE(MAX(sort), 0) AS s FROM ai_models")[0]["s"] or 0) + 10
            _x("INSERT INTO ai_models (key, provider, model_id, label, company, sort, context_length, price_in, price_out, tools) "
               "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(key) DO NOTHING",
               (key, prov, mid, label, authors.company_of(mid), n, 1_000_000, pin, pout, tools))
            added.append(key)
        mark_seeded(flag)
    return added


def overview() -> dict:
    try:
        heal_app_only()
    except Exception:   # 고치기에 실패해도 목록은 보여 줌
        pass
    try:
        seed_gemini()
    except Exception:   # noqa: BLE001
        pass
    provs = []
    for name, p in P.providers().items():
        why = P.ready_why(name)
        provs.append({"name": name, "label": p.get("label", name), "has_key": why is None, "key_env": p.get("key_env"),
                      "why": why, "key_info": key_info(name)})
    if any(x["has_key"] for x in provs):
        for x in provs:
            if x["has_key"]:
                try:
                    seed_defaults(x["name"])
                except Exception:
                    pass
                try:
                    seed_provider(x["name"])
                except Exception:
                    pass
    return {"providers": provs, "models": my_models(include_off=True), "usage": month_cost()}
