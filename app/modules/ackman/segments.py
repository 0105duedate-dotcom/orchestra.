"""에크먼 인터뷰·기사 세그먼트 정제 (v67, 병철 2026-12-04 텔레그램 요청).

한 영상·한 기사 안에 투자 이야기와 대학·정치·사회 이야기가 섞여 나올 때, 통째로 버리거나 통째로 담지 않고
  1단계 split   : 주제·타임스탬프 세그먼트로 먼저 나눈다
                  - 유튜브: 요약기가 돌려준 sections[{t, heading, detail}] (영상 시각 기준) + claims(그가 한 말) 하나하나
                  - 기사·글: 문단 → 너무 길면 문장 묶음(약 900자)
  2단계 label   : 세그먼트마다 라벨
                  남김  INVESTMENT · MACRO · COMPANY · GOVERNANCE
                  버림  NOISE_POLITICS · NOISE_CAMPUS · NOISE_OTHER
                  분류 모델 = Vertex Gemini 4 Hydrogen → Flash (llm.light_json, strict — 비싼 Pro 로 새지 않음, 돈은 vertex 장부·상한)
                  → 막히면 무료 LLM(Jev 'ackman.segment') → 그래도 막히면 낱말 규칙.
  → NOISE_* 만 정밀하게 버리고 남은 세그먼트만 코퍼스에 넣는다. 무엇을 왜 버렸는지는 segments 칸(JSON)과 health_log 에 남는다.
주의: inbox/ackman 에 병철이 직접 넣은 서한·보고서는 이 정제를 거치지 않는다 (이미 골라 넣은 1차 자료 → 전량 저장).
"""
from __future__ import annotations

import re
from typing import Any

from app.modules.ackman import llm as L

KEEP_LABELS = ("INVESTMENT", "MACRO", "COMPANY", "GOVERNANCE")
NOISE_LABELS = ("NOISE_POLITICS", "NOISE_CAMPUS", "NOISE_OTHER")
LABELS = KEEP_LABELS + NOISE_LABELS
LABEL_CATEGORY = {"MACRO": "macro", "COMPANY": "company", "GOVERNANCE": "governance", "INVESTMENT": "valuation"}
MAX_SEGS = 60
SEG_CHARS = 900

# 낱말 규칙 (LLM 이 막혔을 때만) — 한글은 조사가 붙으므로 낱말 경계 없이
_CAMPUS = re.compile(r"\b(harvard|universit\w*|campus|college|claudine gay|\bmit\b|upenn|penn\b|students?|professor\w*|plagiar\w*|"
                     r"neri oxman|dei\b|diversity|antisemit\w*)\b|하버드|대학|캠퍼스|총장|학생|교수|표절|반유대", re.I)
_POLITICS = re.compile(r"\b(politic\w*|election\w*|elect\w*|trump|biden|harris|democrat\w*|republican\w*|gop|congress|senat\w*|"
                       r"israel\w*|gaza|hamas|immigra\w*|mamdani|mayor|free speech|woke|protest\w*|vote\w*|voting|candidate\w*|"
                       r"musk|twitter feud)\b|정치|선거|대선|트럼프|바이든|해리스|민주당|공화당|의회|상원|하원|이스라엘|가자|하마스|이민|"
                       r"맘다니|후보|투표|시위", re.I)
_MACRO = re.compile(r"\b(fed\b|federal reserve|rates?\b|yield\w*|treasur\w*|bonds?\b|inflation|recession|econom\w*|tariff\w*|"
                    r"mortgage|housing|cds|hedge\w*|deficit|dollar)\b|금리|연준|국채|수익률|물가|인플레|경기|침체|관세|모기지|헤지|달러|재정",
                    re.I)
_GOV = re.compile(r"\b(board|proxy|activis\w*|governance|ceo|management team|shareholder\w*|spin-?off)\b|이사회|위임장|행동주의|"
                  r"지배구조|경영진|주주|분할", re.I)
_COMPANY = re.compile(r"\b(chipotle|hilton|netflix|alphabet|google|amazon|uber|brookfield|howard hughes|fannie|freddie|nike|hertz|"
                      r"microsoft|meta\b|restaurant brands|canadian pacific|lowe'?s|universal music|herbalife|valeant|target|"
                      r"earnings|revenue|margin\w*|free cash flow|business)\b|치폴레|힐튼|넷플릭스|알파벳|구글|아마존|우버|브룩필드|"
                      r"하워드 휴즈|패니|프레디|나이키|허츠|마이크로소프트|허벌라이프|밸리언트|실적|매출|이익|현금흐름|사업|기업|회사", re.I)
_INVEST = re.compile(r"\b(invest\w*|stocks?|stake|short\w*|shares?|portfolio|pershing|hedge fund|fund\b|markets?\b|valuation|"
                     r"buy\w*|sell\w*|position\w*|13f|ipo\b|closed-end|psh|bank\w*|credit|multiple|undervalued|cheap)\b|"
                     r"투자|주식|종목|지분|매수|매도|공매도|숏|포트폴리오|시장|밸류|저평가|배수|퍼싱|펀드|포지션", re.I)


def _norm(s: Any) -> str:
    return re.sub(r"\s+", " ", str(s or "")).strip()


def _text_of(c: Any) -> str:
    if isinstance(c, dict):
        return _norm(c.get("text") or c.get("claim") or c.get("quote") or "")
    return _norm(c)


# ---------------------------------------------------------------- 1단계: 나누기
def split_text(text: str, max_chars: int = SEG_CHARS) -> list[dict]:
    """글 → [{i, t:'', heading:'', text, kind:'para'}]. 빈 줄 문단 → 길면 문장 묶음."""
    paras = [p for p in re.split(r"\n\s*\n|\r\n\s*\r\n", text or "") if _norm(p)]
    if len(paras) <= 1:
        paras = [p for p in re.split(r"\n+", text or "") if _norm(p)] or paras
    segs: list[str] = []
    for p in paras:
        p = _norm(p)
        if len(p) <= max_chars:
            segs.append(p)
            continue
        cur = ""
        for s in re.split(r"(?<=[.!?。])\s+", p):
            if not s:
                continue
            if cur and len(cur) + len(s) + 1 > max_chars:
                segs.append(cur)
                cur = ""
            cur = (cur + " " + s).strip()
        if cur:
            segs.append(cur)
    return [{"i": i, "t": "", "heading": "", "text": s, "kind": "para"} for i, s in enumerate(segs[:MAX_SEGS])]


def split_sentences(text: str) -> list[dict]:
    """짧은 글(뉴스 제목+요약) → 문장 하나씩."""
    parts = [_norm(s) for s in re.split(r"(?<=[.!?。])\s+|\s+[—–]\s+|\s*;\s*", text or "") if _norm(s)]
    return [{"i": i, "t": "", "heading": "", "text": s, "kind": "sentence"} for i, s in enumerate(parts[:MAX_SEGS])]


def split_video(d: dict) -> list[dict]:
    """유튜브 요약 dict → 타임스탬프 세그먼트(sections) + 그가 한 말(claims). sections 가 없으면 summary 를 문단·문장으로."""
    segs: list[dict] = []
    for s in d.get("sections") or []:
        if not isinstance(s, dict):
            continue
        txt = _norm(" ".join(str(s.get(k) or "") for k in ("heading", "detail")))
        if txt:
            segs.append({"t": str(s.get("t") or ""), "heading": _norm(s.get("heading")), "text": txt, "kind": "section"})
    if not segs:
        for p in split_text(d.get("summary") or ""):
            segs.append({"t": "", "heading": "", "text": p["text"], "kind": "para"})
    for c in d.get("claims") or []:
        txt = _text_of(c)
        if txt:
            segs.append({"t": str(c.get("t") or "") if isinstance(c, dict) else "", "heading": "", "text": txt, "kind": "claim"})
    for i, s in enumerate(segs[:MAX_SEGS]):
        s["i"] = i
    return segs[:MAX_SEGS]


# ---------------------------------------------------------------- 2단계: 라벨
def rule_label(text: str, default_keep: bool = False) -> tuple[str, str]:
    """낱말 규칙 → (라벨, 이유). 투자 낱말만 → 남김 라벨 · 정치·대학 낱말만 → NOISE_* ·
    둘 다(섞임) → NOISE_OTHER(LLM 없이는 가르지 못하니 보수적으로 버림) · 둘 다 없음 → default_keep 이면 INVESTMENT, 아니면 NOISE_OTHER."""
    t = text or ""
    campus, pol = bool(_CAMPUS.search(t)), bool(_POLITICS.search(t))
    mac, gov, comp, inv = bool(_MACRO.search(t)), bool(_GOV.search(t)), bool(_COMPANY.search(t)), bool(_INVEST.search(t))
    invest = mac or gov or comp or inv
    if invest and not (campus or pol):
        if mac and not comp:
            return "MACRO", "rule:macro"
        if gov and not mac:
            return "GOVERNANCE", "rule:governance"
        if comp:
            return "COMPANY", "rule:company"
        return "INVESTMENT", "rule:invest"
    if invest:
        return "NOISE_OTHER", "rule:mixed(LLM 없음 — 보수적으로 버림)"
    if campus:
        return "NOISE_CAMPUS", "rule:campus"
    if pol:
        return "NOISE_POLITICS", "rule:politics"
    return ("INVESTMENT", "rule:default") if default_keep else ("NOISE_OTHER", "rule:no-invest-words")


SEGMENT_PROMPT = """아래는 빌 애크먼(Bill Ackman, 퍼싱 스퀘어)의 {kind}을(를) 주제·시간 단위로 나눈 세그먼트입니다.
세그먼트마다 라벨 하나를 붙이세요 (내용을 보고 판단, 지어내지 말 것):
- INVESTMENT : 투자 철학·포트폴리오·포지션·밸류에이션·시장 일반
- MACRO      : 연준·금리·국채·물가·경기·관세·주택·헤지 같은 거시 경제
- COMPANY    : 특정 기업·종목의 사업·실적·논리
- GOVERNANCE : 이사회·경영진·행동주의·위임장·주주 가치
- NOISE_POLITICS : 정치·선거·정당·외교·이스라엘/가자·이민·정치인 비판
- NOISE_CAMPUS   : 하버드 등 대학·캠퍼스·총장·DEI·표절 논란
- NOISE_OTHER    : 개인사·가십·소셜미디어 다툼 등 투자와 무관한 것
한 세그먼트 안에 투자와 정치가 함께 있으면 '투자 내용이 중심'일 때만 투자 쪽 라벨, 아니면 NOISE_*.
JSON 하나로만: {{"segments": [{{"i": 번호, "label": "위 일곱 가지 중 하나", "why": "짧은 이유"}}]}}
세그먼트:
{rows}"""


def classify(segs: list[dict], kind: str = "인터뷰", default_keep: bool = False) -> list[dict]:
    """세그먼트마다 label·why·by(llm 모델 이름 | rule) 를 붙여 돌려준다. LLM 이 빠뜨린 세그먼트는 규칙으로."""
    if not segs:
        return []
    rows = "\n".join(f"{s['i']}. {('[' + s['t'] + '] ') if s.get('t') else ''}{s['text'][:700]}" for s in segs)
    got = L.opt(L.light_json, SEGMENT_PROMPT.format(kind=kind, rows=rows), what=f"에크먼 {kind} 세그먼트 분류", task="ackman.segment")
    body, who = (got if isinstance(got, tuple) else (got, "")) if got else (None, "")
    lab: dict[int, dict] = {}
    items = (body.get("segments") or body.get("items")) if isinstance(body, dict) else body if isinstance(body, list) else None
    for r in items or []:
        try:
            lb = str(r.get("label") or "").strip().upper()
            if lb in LABELS:
                lab[int(r.get("i"))] = {"label": lb, "why": str(r.get("why") or "")[:160]}
        except (TypeError, ValueError, AttributeError):
            continue
    out = []
    for s in segs:
        d = lab.get(s["i"])
        if d:
            out.append({**s, **d, "by": f"llm:{who}" if who else "llm"})
        else:
            lb, why = rule_label(s["text"], default_keep)
            out.append({**s, "label": lb, "why": why, "by": "rule"})
    return out


def refine(segs: list[dict], kind: str = "인터뷰", default_keep: bool = False) -> dict:
    """나눈 세그먼트 → 라벨 → {kept, dropped, labels(개수), llm(분류 모델이 돌았나), log(코퍼스 segments 칸에 남길 짧은 기록)}."""
    lab = classify(segs, kind, default_keep)
    kept = [s for s in lab if s["label"] in KEEP_LABELS]
    dropped = [s for s in lab if s["label"] not in KEEP_LABELS]
    counts: dict[str, int] = {}
    for s in lab:
        counts[s["label"]] = counts.get(s["label"], 0) + 1
    log = [{"i": s["i"], "t": s.get("t") or "", "kind": s.get("kind"), "label": s["label"], "by": s["by"],
            "text": s["text"][:160]} for s in lab]
    return {"kept": kept, "dropped": dropped, "labels": counts, "llm": any(s["by"].startswith("llm") for s in lab), "log": log}


def main_category(kept: list[dict], fallback: str = "company") -> str:
    """남은 세그먼트 라벨 가운데 가장 많은 것 → 코퍼스 category."""
    n: dict[str, int] = {}
    for s in kept:
        if s.get("kind") == "claim":
            continue
        c = LABEL_CATEGORY.get(s["label"])
        if c:
            n[c] = n.get(c, 0) + 1
    return max(n, key=lambda k: n[k]) if n else fallback


def joined(kept: list[dict], kinds: tuple = ("section", "para", "sentence"), limit: int = 6000) -> str:
    """남은 세그먼트를 '[시각] 소제목 — 내용' 줄로 이어 붙임 (claims 는 빼고)."""
    lines = []
    for s in kept:
        if s.get("kind") not in kinds:
            continue
        head = f"[{s['t']}] " if s.get("t") else ""
        lines.append(head + s["text"])
    return "\n".join(lines)[:limit]


def summary_line(res: dict) -> str:
    c = res.get("labels") or {}
    noise = sum(v for k, v in c.items() if k.startswith("NOISE"))
    return f"세그먼트 {sum(c.values())}개 → 남김 {len(res.get('kept') or [])} · 버림 {noise} ({', '.join(f'{k} {v}' for k, v in sorted(c.items()))})"
