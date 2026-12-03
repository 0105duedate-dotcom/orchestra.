"""신기술 위험 보험 레이더 — 수집 (v64, 2026-12-03).

흐름 (하루 한 번, INS_TECH_HOURS — 기본 24시간, 0 = 끔. 서버 켜고 10분 뒤 첫 번째):
  1) 구글 뉴스 RSS 검색 (config/tech_insurance_sources.json "queries": 영어·한국어 검색어마다 기술 분야 꼬리표)
  2) 규칙 거르기: 제목+요약에 '보험 낱말'이 없으면 버림. 기술 분야·출시 낱말(launch·출시 …)을 규칙으로 표시해 기사 표에 저장
  3) 출시 낱말이 있는 기사만 무료 글 정리 LLM(Jev 배차 일 'insurance.tech_product')에게 묶어 보내
     '이 기사가 특정 보험 상품의 출시·판매를 알리나 → 상품 이름·보험사·보장 종류·국가·한 줄 요약'을 JSON 으로 받음
  4) 원문 대조(fidelity): LLM 이 준 보험사·상품 이름이 기사 제목·요약에 실제로 없으면 보험사는 비우고(확인 필요),
     상품 이름도 없으면 '<보험사> <분야> 보험' 꼴로만. 숫자(한도)는 원문에 있는 숫자만 남김
  5) 같은 상품은 store.upsert_product 가 합침(출처 늘어남). 상태는 언제나 '후보' — 확인·관심·제외는 화면 버튼(병철)

LLM 이 막히면 기사는 '대기'로 남고 다음 번에 다시 정리. 결과·오류는 근거 파이프라인 health_log(source 'ins.tech')에도 남김.
"""
from __future__ import annotations

import json
import os
import re
import threading
import urllib.parse
from datetime import datetime
from typing import Any, Optional

from app.core.db import ROOT_DIR
from app.modules.insurance import store as S

CONFIG_PATH = ROOT_DIR / "config" / "tech_insurance_sources.json"
SRC = "ins.tech"
LLM_BATCH = 12          # 한 번에 LLM 에 보내는 기사 수
LLM_MAX_PER_RUN = 120    # 한 번 돌 때 정리할 기사 상한

INS_WORDS = ("insurance", "insurer", "insure", "underwrit", "coverage", "policy", "policies", "reinsur", "lloyd's", "mga",
             "보험", "담보", "특약", "보상", "손보", "생보", "공제")
LAUNCH_WORDS = ("launch", "introduc", "unveil", "debut", "rolls out", "roll out", "rolled out", "new product", "new policy",
                "new coverage", "offers", "now available", "partners", "partnership", "announce", "available",
                "출시", "선보", "개발", "판매", "신설", "도입", "내놓", "첫 ", "최초", "전용보험", "협약")
TECH_WORDS = {
    "av": ("autonomous", "self-driving", "driverless", "robotaxi", "robo-taxi", "waymo", "adas", "level 4", "자율주행", "무인택시", "로보택시"),
    "drone": ("drone", "uav", "evtol", "air taxi", "urban air mobility", "uam", "advanced air mobility", "드론", "도심항공", "uam"),
    "robot": ("robot", "humanoid", "cobot", "로봇", "휴머노이드"),
    "ai": ("artificial intelligence", " ai ", "ai-", "ai ", "genai", "generative", "llm", "chatbot", "agentic", "ai agent",
           "machine learning", "algorithm", "인공지능", "생성형", "챗봇", "ai"),
    "other": ("quantum", "satellite", "space", "blockchain", "crypto", "smart contract", "양자", "위성", "우주"),
}
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"


# ---------------------------------------------------------------- 설정 · 받기

def config() -> dict:
    try:
        return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def google_news_url(q: str, lang: str = "en") -> str:
    if lang == "ko":
        return f"https://news.google.com/rss/search?q={urllib.parse.quote(q)}&hl=ko&gl=KR&ceid=KR:ko"
    return f"https://news.google.com/rss/search?q={urllib.parse.quote(q)}&hl=en-US&gl=US&ceid=US:en"


def _fetch(url: str) -> bytes:
    """주소 하나 받기 (테스트는 이 함수를 가짜로 바꾼다)."""
    from app.modules.finance import collect
    return collect._get(url, ua=UA, timeout=30, headers={"Accept": "application/rss+xml, application/xml;q=0.9, */*;q=0.5"})


def _parse(raw: bytes) -> list[dict]:
    from app.modules.evidence import ib_collect as IB   # RSS·Atom 읽기는 IB 수집기와 같은 함수
    return IB.parse_feed(raw)


def _log(level: str, reason: str, detail: Any = None, run_id: Optional[str] = None) -> None:
    try:
        from app.modules.evidence import store as E
        E.log_health(SRC, level, reason, detail, run_id=run_id)
    except Exception:   # noqa: BLE001 — 로그가 안 돼도 수집은 계속
        pass


# ---------------------------------------------------------------- 규칙

def _low(text: str) -> str:
    return f" {(text or '').lower()} "


def has_insurance(text: str) -> bool:
    t = _low(text)
    return any(w in t for w in INS_WORDS)


def is_launch(text: str) -> bool:
    t = _low(text)
    return any(w in t for w in LAUNCH_WORDS)


def guess_tech(text: str, hint: Optional[str] = None) -> Optional[str]:
    """자율주행·드론·로봇을 AI 보다 먼저 본다(자율주행 기사에도 AI 낱말이 자주 섞임). 없으면 검색어 꼬리표."""
    t = _low(text)
    for k in ("av", "drone", "robot", "ai", "other"):
        words = TECH_WORDS[k]
        if k == "ai":
            if re.search(r"(?<![a-z])ai(?![a-z])", t) or any(w in t for w in words if w.strip() != "ai"):
                return "ai"
            continue
        if any(w in t for w in words):
            return k
    return hint if hint in S.TECH_KEYS else None


# ---------------------------------------------------------------- 1·2) 기사 모으기

def collect_query(item: dict, run_id: Optional[str] = None, per_query: int = 20) -> dict:
    q, lang, hint = item.get("q") or "", item.get("lang") or "en", item.get("tech")
    raw = _fetch(google_news_url(q, lang))
    rows = _parse(raw)[:per_query]
    new = skipped = 0
    for r in rows:
        text = f"{r['title']} {r.get('summary') or ''}"
        if not has_insurance(text):
            skipped += 1
            continue
        aid = S.add_article(url=r["url"], title=r["title"], summary=r.get("summary"), published=r.get("published"),
                            publisher=r.get("publisher"), query=q, lang=lang, tech=guess_tech(text, hint),
                            launch_like=is_launch(text))
        new += 1 if aid else 0
    return {"q": q, "got": len(rows), "new": new, "not_insurance": skipped}


def run_queries(run_id: Optional[str] = None) -> dict:
    cfg = config()
    per = int(cfg.get("per_query") or 20)
    out = {"ok": [], "errors": []}
    for item in cfg.get("queries") or []:
        try:
            out["ok"].append(collect_query(item, run_id, per))
        except Exception as e:   # noqa: BLE001 — 검색어 하나가 실패해도 나머지는 계속
            msg = f"{type(e).__name__}: {str(e)[:200]}"
            out["errors"].append({"q": item.get("q"), "error": msg})
            _log("error", f"검색 실패 '{item.get('q')}': {msg}", run_id=run_id)
    return out


# ---------------------------------------------------------------- 3·4) LLM 정리 + 원문 대조

PROMPT = """You read short news items (title + snippet) about insurance and new technology.
For EACH item decide: does it report a SPECIFIC insurance product / coverage / policy for risks from a new technology
(AI, generative AI, AI agents, autonomous vehicles, drones/eVTOL, robots, quantum, etc.) being launched, introduced,
offered or sold by a named insurer, MGA, reinsurer or insurtech? General opinion pieces, surveys, exclusions, insurers
USING AI internally, or market commentary are NOT products.
The INSURED RISK must be harm caused BY the technology (AI errors/hallucinations/agent actions, autonomous-vehicle accidents,
drone/eVTOL crashes, robot damage, etc.). NOT products: telecom or subscription bundles where AI is a perk, phone/device
insurance, ordinary products merely sold or underwritten with AI, or a product only mentioned in passing.
If several items describe the same product, give each one the same product and insurer spelling.

Return JSON only: {"items": [{"i": <number>, "is_product": true|false, "product": "<product name exactly as written in the text, or empty>",
"insurer": "<insurer/MGA name exactly as written, or empty>", "partner": "<co-developer/reinsurer as written, or empty>",
"tech": "ai|av|drone|robot|other", "coverage": "배상책임|성능보증|사이버|운영중단·비용|자동차|재물|복합|기타",
"country": "<country in Korean, e.g. 미국, 한국, 영국, 중국, or empty>",
"summary_ko": "<one Korean sentence: who is covered against what; use only facts in the text>"}]}
Never invent names or numbers. Copy names character for character from the text.

Items:
"""


def _appears(name: str, text: str) -> bool:
    """이름이 원문에 실제로 있나 — 대소문자·공백 무시, 앞 낱말 하나만 맞아도 인정하지 않음."""
    if not name:
        return False
    a = re.sub(r"\s+", " ", name.lower()).strip()
    b = re.sub(r"\s+", " ", text.lower())
    return len(a) >= 2 and a in b


def check_item(x: dict, art: dict) -> Optional[dict]:
    """LLM 한 줄 → 원문과 맞춘 상품 dict (상품이 아니면 None)."""
    if not isinstance(x, dict) or not x.get("is_product"):
        return None
    text = f"{art['title']} {art.get('summary') or ''}"
    insurer = str(x.get("insurer") or "").strip()
    insurer = insurer if _appears(insurer, text) else ""
    partner = str(x.get("partner") or "").strip()
    partner = partner if _appears(partner, text) else ""
    product = str(x.get("product") or "").strip()
    tech = x.get("tech") if x.get("tech") in S.TECH_KEYS else (art.get("tech") or "other")
    if not _appears(product, text):
        if not insurer:
            return None            # 보험사도 상품 이름도 원문에 없으면 상품으로 세우지 않음 (기사로만 남김)
        product = f"{insurer} {dict(S.TECHS)[tech].split('(')[0]} 보험"
    summary = str(x.get("summary_ko") or "").strip()[:300]
    # 요약 속 숫자가 원문에 없으면 그 숫자를 지운 요약 대신 요약 자체를 버림 (숫자를 지어낸 요약은 믿지 않음)
    for num in re.findall(r"\d[\d,.]*", summary):
        if num.replace(",", "") not in text.replace(",", ""):
            summary = ""
            break
    cov = x.get("coverage") if x.get("coverage") in S.COVERAGES else "기타"
    country = str(x.get("country") or "").strip()[:20] or None
    return {"name": product, "insurer": insurer or None, "partner": partner or None, "tech": tech, "coverage": cov,
            "country": country, "summary": summary or None, "launched": (art.get("published") or "")[:7] or None}


def _ask(prompt: str) -> Any:
    """무료 글 정리 LLM (테스트는 이 함수를 가짜로 바꾼다)."""
    from app.modules.youtube import textllm as TL
    body, _ = TL.text_llm(prompt, max_tokens=4000, use_gemini=False, task="insurance.tech_product")
    return body


def organize(run_id: Optional[str] = None, limit: int = LLM_MAX_PER_RUN) -> dict:
    if (os.environ.get("ORCHESTRA_INS_TECH_LLM") or "1").strip() == "0":
        return {"skipped": "ORCHESTRA_INS_TECH_LLM=0"}
    arts = S.pending_articles(limit)
    made = merged = not_product = failed = 0
    for k in range(0, len(arts), LLM_BATCH):
        batch = arts[k:k + LLM_BATCH]
        prompt = PROMPT + "\n".join(f"{i}. {a['title']} — {(a.get('summary') or '')[:300]}" for i, a in enumerate(batch))
        try:
            body = _ask(prompt)
        except Exception as e:   # noqa: BLE001 — LLM 이 막히면 '대기'로 두고 다음 번에
            failed += len(batch)
            _log("warn", f"LLM 정리 실패(다음에 다시): {type(e).__name__}: {str(e)[:200]}", run_id=run_id)
            break
        items = body.get("items") if isinstance(body, dict) else None
        seen = set()
        for x in items if isinstance(items, list) else []:
            try:
                i = int(x.get("i"))
                art = batch[i]
            except (TypeError, ValueError, IndexError, AttributeError):
                continue
            seen.add(i)
            prod = check_item(x, art)
            if prod is None:
                S.mark_article(art["id"], "상품아님")
                not_product += 1
                continue
            p, created = S.upsert_product(**prod, sources=[art["url"]], origin="pipeline")
            S.mark_article(art["id"], "완료", p["id"])
            made += created
            merged += not created
        for i, art in enumerate(batch):     # LLM 이 빠뜨린 기사는 '실패'(다시 하지 않음 — 같은 답이 또 나올 가능성)
            if i not in seen:
                S.mark_article(art["id"], "실패")
    return {"new_products": made, "merged": merged, "not_product": not_product, "llm_failed": failed}


# ---------------------------------------------------------------- 한 번 돌기 · 정기

_LOCK = threading.Lock()
state: dict = {"running": False, "last": None, "last_at": None}


def run_all() -> dict:
    if not _LOCK.acquire(blocking=False):
        return {"busy": True}
    state["running"] = True
    rid = "ins" + datetime.now().strftime("%m%d%H%M%S")
    try:
        out: dict = {"run_id": rid}
        try:
            out["reset"] = S.reset_pipeline_if_old()
            out["seeded"] = S.seed_if_empty(config().get("seed") or [])
        except Exception as e:   # noqa: BLE001
            out["seeded"] = f"오류 {e}"
        out["collect"] = run_queries(rid)
        try:
            out["organize"] = organize(rid)
        except Exception as e:   # noqa: BLE001
            out["organize"] = {"error": str(e)[:300]}
            _log("error", f"정리 실패: {e}", run_id=rid)
        new = sum(x["new"] for x in out["collect"]["ok"])
        _log("info" if not out["collect"]["errors"] else "warn",
             f"새 기사 {new} · 새 상품 {out['organize'].get('new_products', 0)} · 검색 실패 {len(out['collect']['errors'])}",
             {"run": rid}, run_id=rid)
        state.update(last=out, last_at=datetime.now().strftime(S.TS))
        return out
    finally:
        state["running"] = False
        _LOCK.release()


def run_background() -> bool:
    if state["running"]:
        return False
    threading.Thread(target=run_all, daemon=True, name="ins-tech").start()
    return True


_stop = threading.Event()
_thread: Optional[threading.Thread] = None


def _hours() -> float:
    try:
        return float(os.environ.get("INS_TECH_HOURS") or 24)
    except ValueError:
        return 24.0


def _loop() -> None:
    if _stop.wait(600):
        return
    while not _stop.is_set():
        from app.core import cloud_gate
        if not cloud_gate.jobs_allowed():   # v62: 다른 기계가 임대를 쥔 동안은 쉼
            if _stop.wait(120):
                return
            continue
        try:
            run_all()
        except Exception:   # noqa: BLE001
            pass
        if _stop.wait(max(1.0, _hours()) * 3600):
            return


def start() -> None:
    global _thread
    try:
        S.seed_if_empty(config().get("seed") or [])   # 화면을 열자마자 볼 수 있게 seed 는 켤 때 바로
    except Exception:   # noqa: BLE001
        pass
    if _hours() <= 0 or (_thread and _thread.is_alive()):
        return
    _stop.clear()
    _thread = threading.Thread(target=_loop, daemon=True, name="ins-tech-loop")
    _thread.start()


def stop() -> None:
    _stop.set()
