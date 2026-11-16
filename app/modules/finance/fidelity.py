"""v52 원문 대조 (병철 요청 2026-11-16 '기사 원문이랑 요약본 내용 차이가 날 때가 있어 — 앞으로 이런 부분 없도록').

무료 LLM 이 쓴 문장이 원문(기사 제목·요약, 신문 재료)과 어긋나는지 프로그램이 직접 본다. LLM 을 믿지 않고 글자로 대조하는 검사라
'다르게 썼을 수 있는 것'만 잡는다(뜻이 미묘하게 달라진 것까지 다 잡지는 못함). 걸리는 경우:
  ① 숫자: 문장의 숫자가 원문에 없다 (반올림 · 만/억/조 단위로 줄인 것은 같은 숫자로 봄 — 3.75 ↔ 3.75%, 1,036만 ↔ 10,363,699)
  ② 이름: 문장의 영문 이름(3글자 이상)이 원문에 없다 — 'Kimberly Fed' 처럼 다른 재료의 이름이 섞인 것 (FOMC·CPI 같은 흔한 약어는 봐줌)
  ③ 연도: 원문은 '2028년 말' 처럼 연도를 적었는데 문장은 '내년·올해' 로 바꿨다
  ④ 방향: 원문은 '인상'(올림)만 말하는데 문장은 '인하'(내림)라고 썼다 — 상승/하락 · 증가/감소 · 확대/축소 · 강세/약세 도 같은 식
"""
from __future__ import annotations

import json
import re
from typing import Iterable

NUM = re.compile(r"(?<![A-Za-z])\d+(?:,\d{3})*(?:\.\d+)?")
LATIN = re.compile(r"[A-Z][A-Za-z&'\-]{2,}")   # 대문자로 시작하는 영문 낱말 = 이름
COMMON_LATIN = {
    "fed", "fomc", "cpi", "ppi", "pce", "gdp", "ism", "pmi", "nfp", "jolts", "ecb", "boj", "boe", "pboc", "opec", "imf", "wto", "sec", "doj", "ftc", "fda", "irs",
    "ai", "etf", "etfs", "ipo", "eps", "ceo", "cfo", "coo", "cto", "gpu", "gpus", "cpu", "hbm", "dram", "nand", "tsmc", "usa", "us", "eu", "uk", "usd", "krw", "jpy", "eur", "cny",
    "wti", "vix", "s&p", "nasdaq", "dow", "nyse", "m&a", "yoy", "qoq", "mom", "bp", "bps", "esg", "api", "saas", "ev", "evs", "llm", "capex", "ebitda", "guidance",
    "the", "and", "for", "inc", "corp", "ltd",
}
REL_YEAR = re.compile(r"내년|올해|금년|내후년|작년|지난해|재작년")
YEAR = re.compile(r"(?<!\d)20\d\d(?!\d)")
# (올림 쪽, 내림 쪽) — 한국어 줄기 + 영어 줄기
DIRS = [
    (("인상", "올리", "올린", "올릴", "상향", "hike", "raise", "raising", "tighten"), ("인하", "내리", "내린", "내릴", "낮추", "낮춘", "낮출", "하향", "rate cut", "cuts", "cut ", "lower", "easing", "ease")),
    (("상승", "올랐", "오르", "급등", "반등", "rise", "rose", "rall", "gain", "surge", "jump", "climb", "higher", "soar", "record high"), ("하락", "내렸", "떨어", "급락", "밀렸", "fall", "fell", "drop", "slid", "slump", "declin", "tumbl", "plung", "sink")),
    (("증가", "늘어", "늘었", "늘린", "increase", "grew", "grow"), ("감소", "줄어", "줄었", "줄인", "decrease", "shrink", "shrank")),
    (("확대", "expand", "widen"), ("축소", "shrink", "narrow")),
    (("강세", "strength", "stronger"), ("약세", "weak", "weaker")),
]
SCALES = (1, 100, 1e3, 1e4, 1e6, 1e8, 1e9, 1e12)

# 영어 원문의 달·분기·숫자 낱말 → 숫자 (December → 12월, Q3 → 3분기, three years → 3년)
_MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12,
          "first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5, "twice": 2, "double": 2, "triple": 3, "half": 0.5, "dozen": 12,
          "한": 1, "두": 2, "세": 3, "네": 4, "다섯": 5, "여섯": 6}
_UNIT_EN = {"trillion": 1e12, "tn": 1e12, "t": 1e12, "billion": 1e9, "bn": 1e9, "b": 1e9, "million": 1e6, "mn": 1e6, "mln": 1e6, "m": 1e6, "thousand": 1e3, "k": 1e3}
_EN_AMT = re.compile(r"(\d+(?:,\d{3})*(?:\.\d+)?)\s*(trillion|billion|million|thousand|tn|bn|mln|mn|t|b|m|k)\b", re.I)
_KO_UNIT = {"조": 1e12, "억": 1e8, "천만": 1e7, "백만": 1e6, "만": 1e4, "천": 1e3}
_KO_AMT = re.compile(r"(?:\d+(?:,\d{3})*(?:\.\d+)?\s*(?:조|억|천만|백만|만|천)\s*)+")
_KO_PART = re.compile(r"(\d+(?:,\d{3})*(?:\.\d+)?)\s*(조|억|천만|백만|만|천)")
_CONVERT = re.compile(r"\(\s*약\s*[^()]*?원\s*\)|약\s*\d[\d,\.]*\s*(?:조|억|만)?\s*(?:\d[\d,\.]*\s*(?:억|만)\s*)*원")   # '(약 3,500억 원)' — 원화로 바꿔 적은 것은 대조하지 않음


def _hints(text: str) -> str:
    """원문에 숨은 숫자를 꺼내 적는다 (달·분기·숫자 낱말·금액 단위)."""
    low = text.lower()
    out = []
    for i, m in enumerate(_MONTHS, 1):
        if re.search(rf"\b{m}[a-z]*\.?\b", low):
            out.append(str(i))
    for w, v in _WORDS.items():
        if re.search(rf"(?<![a-z가-힣]){w}(?![a-z])", low):
            out.append(str(v))
    for q, (a, b) in enumerate((("jan", "mar"), ("apr", "jun"), ("jul", "sep"), ("oct", "dec")), 1):   # July-Sept → 3분기
        if re.search(rf"\b{a}[a-z]*\.?\s*[-–~to ]+\s*{b}[a-z]*", low):
            out.append(str(q))
    out += re.findall(r"\b(?:q|fy|h)(\d)\b", low) + re.findall(r"\b(\d)q\b", low)
    for a, u in _EN_AMT.findall(text):
        try:
            out.append(str(float(a.replace(",", "")) * _UNIT_EN[u.lower()]))
        except (ValueError, KeyError):
            pass
    for m in _KO_AMT.finditer(text):
        out.append(str(_ko_value(m.group(0))))
    return " ".join(out)


def _ko_value(s: str) -> float:
    return sum(float(a.replace(",", "")) * _KO_UNIT[u] for a, u in _KO_PART.findall(s))


def _num_vals(text: str) -> set:
    """원문 숫자들을 비교하기 좋게 — 절댓값 · 단위로 줄인 값 · 소수 0~2자리로 반올림한 값."""
    out = set()
    for m in NUM.findall(text):
        try:
            v = abs(float(m.replace(",", "")))
        except ValueError:
            continue
        for s in SCALES:
            x = v / s
            for d in (0, 1, 2):
                out.add(round(x, d))
        out.add(round(v * 100, 2))   # 0.0375 → 3.75 (비율을 % 로)
    return out


def _num_ok(m: str, vals: set) -> bool:
    try:
        v = abs(float(m.replace(",", "")))
    except ValueError:
        return True
    d = len(m.split(".")[1]) if "." in m else 0
    return round(v, min(d, 2)) in vals


class Source:
    """대조할 원문 (여러 글을 하나로)."""

    def __init__(self, texts: Iterable[str], extra: Iterable[str] = ()):
        """extra = 숫자만 대조에 쓰는 글 (기사가 나온 날짜·시각 — '11월 16일' 같은 날짜를 허락하되 연도 판단에는 안 씀)."""
        self.text = " ".join(t for t in texts if t)
        self.low = self.text.lower()
        self.vals = _num_vals(self.text + " " + _hints(self.text) + " " + " ".join(x for x in extra if x))
        self.years = set(YEAR.findall(self.text))
        self.rel = set(REL_YEAR.findall(self.text))


def problems(sentence: str, src: Source, directions: bool = True) -> list[str]:
    """문장이 원문과 어긋나 보이는 점들 (없으면 빈 목록)."""
    out = []
    s = _CONVERT.sub(" ", sentence or "")
    bad = []
    for m in _KO_AMT.finditer(s):   # '2억 5천만 달러' 는 한 덩어리 값(2.5억)으로 대조
        v = _ko_value(m.group(0))
        if not any(round(v / k, 2) in src.vals for k in SCALES):
            bad.append(m.group(0).strip())
    s = _KO_AMT.sub(" ", s)
    bad += [m for m in NUM.findall(s) if not _num_ok(m, src.vals)]
    if bad:
        out.append("원문에 없는 숫자 " + ", ".join(dict.fromkeys(bad)))
    names = [w for w in LATIN.findall(s) if w.lower() not in COMMON_LATIN and w.lower().strip("'-") not in src.low]
    if names:
        out.append("원문에 없는 이름 " + ", ".join(dict.fromkeys(names)))
    rel = set(REL_YEAR.findall(s))
    if rel and src.years and not (rel & src.rel):
        out.append(f"원문은 {'·'.join(sorted(src.years))}년이라고 적었는데 '{'·'.join(sorted(rel))}'로 바꿈")
    if directions:
        sl = s.lower()
        for up, down in DIRS:
            s_up, s_dn = any(w in sl for w in up), any(w in sl for w in down)
            o_up, o_dn = any(w in src.low for w in up), any(w in src.low for w in down)
            if s_dn and not s_up and o_up and not o_dn:
                out.append(f"원문은 '{up[0]}' 쪽인데 '{down[0]}' 쪽으로 씀")
            elif s_up and not s_dn and o_dn and not o_up:
                out.append(f"원문은 '{down[0]}' 쪽인데 '{up[0]}' 쪽으로 씀")
    return out


SENT = re.compile(r"(?<=[.!?。])\s+|(?<=다\.)|(?<=요\.)|\n")


def filter_text(text: str, src: Source) -> tuple[str, list[dict]]:
    """긴 글에서 재료와 어긋나는 문장(숫자·이름)을 뺀다 → (고친 글, [{문장, 이유}]). 문단(줄바꿈)은 지킨다."""
    if not text:
        return text, []
    dropped, paras = [], []
    for para in text.split("\n"):
        keep = []
        for sent in re.split(r"(?<=[.!?])\s+", para):
            if not sent.strip():
                continue
            why = problems(sent, src, directions=False)
            if why:
                dropped.append({"sentence": sent.strip()[:300], "why": " · ".join(why)})
            else:
                keep.append(sent)
        paras.append(" ".join(keep))
    return "\n".join(p for p in paras if p.strip()) if any(p.strip() for p in paras) else "", dropped


def data_source(data: dict) -> Source:
    return Source([json.dumps(data, ensure_ascii=False, default=str)])
