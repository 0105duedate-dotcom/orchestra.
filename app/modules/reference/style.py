"""문체 분석 — Claude 가 쓴 초고와 병철이 고친 글을 비교하고, 글의 버릇을 숫자로 잰다 (표준 라이브러리만).

머신러닝 모델을 훈련하는 것이 아니다. 하는 일은 세 가지:
  1) 두 글을 문장 단위로 맞춰 보고 무엇을 그대로 두고·지우고·보태고·고쳤는지 (compare)
  2) 고친 문장 안에서 바뀐 말 — 'X 를 Y 로' 같은 치환 쌍 (substitutions)
  3) 문장 길이·끝맺음·접속어·강조어·1인칭 같은 버릇을 센 숫자 (metrics)
이 결과와 병철의 메모를 Claude 가 읽고 '문체 장부'(ref_style_rules)에 규칙으로 적는다. 다음 초고를 쓸 때 장부를 먼저 읽는다.
'고친 정도'(edit_ratio)가 글마다 줄어들면 초고가 병철 문체에 가까워지고 있다는 뜻이다.
"""
import re
import statistics
from collections import Counter
from difflib import SequenceMatcher

SLIDE_SEP = re.compile(r"^\s*-{3,}\s*$", re.M)          # 인스타 판: 카드(슬라이드) 사이를 --- 한 줄로 나눈다
PUNCT = "\"'“”‘’()[]{}<>「」『』《》〈〉.,!?…·:;~—–-"

CONNECTIVES = ["그러나", "하지만", "그런데", "그리고", "또한", "게다가", "즉", "결국", "따라서", "그래서", "그러므로",
               "물론", "오히려", "다만", "한편", "말하자면", "요컨대", "그렇다면", "그러니", "그러니까", "왜냐하면"]
INTENSIFIERS = ["매우", "정말", "너무", "굉장히", "아주", "무척", "몹시", "엄청", "대단히", "참으로", "진정으로"]
HEDGES = ["아마", "어쩌면", "아마도", "것 같다", "것 같은", "듯하다", "듯한", "지도 모른다", "셈이다", "편이다"]
FIRST_PERSON = {"나", "나는", "내가", "나의", "나를", "나에게", "나도", "나만", "내", "우리", "우리는", "우리가", "우리의",
                "우리를", "우리에게", "우리도", "필자는", "필자가"}
PASSIVE_TAILS = ("되었다", "된다", "되는", "되어", "됐다", "되고", "되며", "되지", "받는다", "받았다", "당한다", "당했다",
                 "어졌다", "여졌다", "어진다", "여진다", "해졌다", "해진다")

METRIC_LABEL = {   # 화면·도구에서 쓰는 이름
    "chars": "글자 수", "sentences": "문장 수", "paragraphs": "문단 수",
    "avg_sentence": "문장 평균 길이(글자)", "sd_sentence": "문장 길이 들쭉날쭉(표준편차)",
    "short_share": "짧은 문장(20자 미만) 비율 %", "long_share": "긴 문장(70자 넘음) 비율 %",
    "sentences_per_paragraph": "문단당 문장 수",
    "end_da": "끝맺음 '~다' %", "end_yo": "끝맺음 '~요' %", "end_q": "물음으로 끝냄 %",
    "end_noun": "명사·명사형으로 끝냄 %", "geosida": "'~것이다'로 끝냄 %",
    "connectives": "접속어 (1,000자당)", "intensifiers": "강조어 (1,000자당)", "hedges": "얼버무림 (1,000자당)",
    "first_person": "1인칭 나·우리 (1,000자당)", "passive": "피동 표현 (1,000자당)",
    "commas": "쉼표 (문장당)", "dashes": "줄표 — (1,000자당)", "ellipsis": "말줄임 … (1,000자당)",
    "quotes": "따옴표 (1,000자당)", "latin": "영어 낱말 (1,000자당)",
}
# 두 글을 견줄 때 보여 줄 순서
KEY_METRICS = ["avg_sentence", "sd_sentence", "short_share", "long_share", "sentences_per_paragraph", "end_da", "end_yo",
               "end_q", "end_noun", "geosida", "connectives", "intensifiers", "hedges", "first_person", "passive",
               "commas", "dashes", "ellipsis", "quotes", "latin"]


# ---------------------------------------------------------------- 나누기

def paragraphs(text: str) -> list[str]:
    text = SLIDE_SEP.sub("\n\n", text or "")
    return [p.strip() for p in re.split(r"\n\s*\n", text.strip()) if p.strip()]


def sentences(text: str) -> list[str]:
    """문장으로 나눈다: 줄바꿈과, 마침표·물음표·느낌표·말줄임 뒤 빈칸."""
    out = []
    for para in paragraphs(text):
        for line in para.split("\n"):
            line = line.strip()
            if not line:
                continue
            out += [x.strip() for x in re.split(r"(?<=[.!?…])[\"'”’)\]]*\s+", line) if x.strip()]
    return out


def _tokens(s: str) -> list[str]:
    return s.split()


def _bare(tok: str) -> str:
    return tok.strip(PUNCT)


def _jong(ch: str) -> int:
    """한글 음절의 받침 번호 (없으면 0, 한글이 아니면 -1). ㅁ = 16."""
    code = ord(ch) - 0xAC00
    return code % 28 if 0 <= code < 11172 else -1


def ending(sentence: str) -> str:
    """문장 끝맺음 종류: 다 / 요 / 물음 / 명사 / 기타."""
    s = sentence.strip()
    if s.endswith("?") or s.endswith("？"):
        return "물음"
    last = _bare(s.split()[-1]) if s.split() else ""
    if not last:
        return "기타"
    ch = last[-1]
    if ch == "다":
        return "다"
    if ch == "요":
        return "요"
    if ch in "까냐니":
        return "물음"
    if _jong(ch) == 16 or ch in "음함됨짐기":   # ~음·~함 명사형
        return "명사"
    if _jong(ch) >= 0 and ch not in "지죠네군야라고며서면데":  # 한글인데 흔한 어미가 아니면 명사로 끝낸 것으로
        return "명사"
    return "기타"


# ---------------------------------------------------------------- 버릇 재기

def _per_k(n: int, chars: int) -> float:
    return round(1000 * n / chars, 2) if chars else 0.0


def metrics(text: str) -> dict:
    """글 하나의 버릇을 숫자로. 비율은 %, 빈도는 1,000자(빈칸 뺀 글자)당."""
    sents, paras = sentences(text), paragraphs(text)
    body = SLIDE_SEP.sub("", text or "")
    chars = len(re.sub(r"\s", "", body))
    lens = [len(s) for s in sents]
    ends = Counter(ending(s) for s in sents)
    toks = [_bare(t) for s in sents for t in _tokens(s)]
    n = len(sents) or 1
    joined = " ".join(sents)
    count = lambda words: sum(joined.count(w) for w in words)
    conn_count = sum(1 for s in sents for t in _tokens(s)[:2] if _bare(t) in CONNECTIVES)   # 문장 앞머리의 접속어
    return {
        "chars": chars, "sentences": len(sents), "paragraphs": len(paras),
        "avg_sentence": round(statistics.mean(lens), 1) if lens else 0.0,
        "sd_sentence": round(statistics.pstdev(lens), 1) if len(lens) > 1 else 0.0,
        "short_share": round(100 * sum(1 for x in lens if x < 20) / n, 1),
        "long_share": round(100 * sum(1 for x in lens if x > 70) / n, 1),
        "sentences_per_paragraph": round(len(sents) / (len(paras) or 1), 2),
        "end_da": round(100 * ends["다"] / n, 1), "end_yo": round(100 * ends["요"] / n, 1),
        "end_q": round(100 * ends["물음"] / n, 1), "end_noun": round(100 * ends["명사"] / n, 1),
        "geosida": round(100 * sum(1 for s in sents if re.search(r"것이다[.!…]*[\"”’]*$", s.strip())) / n, 1),
        "connectives": _per_k(conn_count, chars),
        "intensifiers": _per_k(sum(1 for t in toks if t in INTENSIFIERS), chars),
        "hedges": _per_k(count(HEDGES), chars),
        "first_person": _per_k(sum(1 for t in toks if t in FIRST_PERSON), chars),
        "passive": _per_k(sum(1 for t in toks if t.endswith(PASSIVE_TAILS)), chars),
        "commas": round(joined.count(",") / n, 2),
        "dashes": _per_k(sum(joined.count(c) for c in "—―–"), chars),
        "ellipsis": _per_k(joined.count("…") + joined.count("..."), chars),
        "quotes": _per_k(sum(joined.count(c) for c in "“‘「『") + joined.count('"') // 2, chars),
        "latin": _per_k(sum(1 for t in toks if re.search(r"[A-Za-z]{2,}", t)), chars),
        "top_connectives": Counter(_bare(t) for s in sents for t in _tokens(s)[:2] if _bare(t) in CONNECTIVES).most_common(5),
    }


# ---------------------------------------------------------------- 두 글 맞춰 보기

def _sim(a: str, b: str) -> float:
    return SequenceMatcher(None, a, b, autojunk=False).ratio()


def _align(A: list[str], B: list[str], th: float = 0.45) -> list[dict]:
    """바뀐 덩어리 안에서 문장을 순서대로 짝짓는다 (닮은 정도 합이 가장 크게). 한 문장을 둘로 나누거나(1:2)
    둘을 하나로 합친 것(2:1)도 '고침'으로 본다. 닮은 정도가 0.45 미만이면 지움·보탬."""
    n, m = len(A), len(B)
    cache: dict = {}

    def sim(i, di, j, dj):
        k = (i, di, j, dj)
        if k not in cache:
            cache[k] = _sim(" ".join(A[i:i + di]), " ".join(B[j:j + dj]))
        return cache[k]

    moves = ((1, 1), (1, 2), (2, 1))
    best = [[0.0] * (m + 1) for _ in range(n + 1)]
    choice = [[None] * (m + 1) for _ in range(n + 1)]
    for i in range(n, -1, -1):
        for j in range(m, -1, -1):
            if i == n and j == m:
                continue
            opts = []
            if i < n:
                opts.append((best[i + 1][j], ("del",)))
            if j < m:
                opts.append((best[i][j + 1], ("add",)))
            for di, dj in moves:
                if i + di <= n and j + dj <= m:
                    r = sim(i, di, j, dj)
                    if r >= th:   # 나누기·합치기는 1:1 짝 + 지움/보탬보다 확실히 나을 때만 (0.05 깎음)
                        score = r - (0.05 if di + dj > 2 else 0)
                        opts.append((best[i + di][j + dj] + score, ("edit", di, dj, r)))
            best[i][j], choice[i][j] = max(opts, key=lambda x: x[0])
    out, i, j = [], 0, 0
    while i < n or j < m:
        c = choice[i][j]
        if c[0] == "del":
            out.append({"op": "del", "a": A[i]})
            i += 1
        elif c[0] == "add":
            out.append({"op": "add", "b": B[j]})
            j += 1
        else:
            _, di, dj, r = c
            o = {"op": "edit", "a": " ".join(A[i:i + di]), "b": " ".join(B[j:j + dj]), "ratio": round(r, 3)}
            if dj > di:
                o["split"] = True    # 한 문장을 둘로 나눔
            elif di > dj:
                o["merge"] = True    # 두 문장을 하나로 합침
            out.append(o)
            i, j = i + di, j + dj
    return out


def word_diff(a: str, b: str) -> list[list[str]]:
    """고친 문장 안에서 낱말(어절) 단위로: [['eq'|'del'|'ins', 글자], …]."""
    ta, tb = _tokens(a), _tokens(b)
    out = []
    for tag, i1, i2, j1, j2 in SequenceMatcher(None, ta, tb, autojunk=False).get_opcodes():
        if tag == "equal":
            out.append(["eq", " ".join(ta[i1:i2])])
        else:
            if i2 > i1:
                out.append(["del", " ".join(ta[i1:i2])])
            if j2 > j1:
                out.append(["ins", " ".join(tb[j1:j2])])
    return out


def substitutions(ops: list[dict], max_words: int = 4) -> list[dict]:
    """고친 문장에서 짧게 바뀐 말: {'from': 'X', 'to': 'Y'} (지운 것은 to='', 보탠 것은 from='')."""
    out = []
    for o in ops:
        if o["op"] != "edit":
            continue
        ta, tb = _tokens(o["a"]), _tokens(o["b"])
        for tag, i1, i2, j1, j2 in SequenceMatcher(None, ta, tb, autojunk=False).get_opcodes():
            if tag == "equal" or (i2 - i1) > max_words or (j2 - j1) > max_words:
                continue
            fa, fb = " ".join(ta[i1:i2]).strip(PUNCT + " "), " ".join(tb[j1:j2]).strip(PUNCT + " ")
            if fa != fb and (fa or fb):
                out.append({"from": fa, "to": fb})
    return out


def compare(a_text: str, b_text: str) -> dict:
    """a = Claude 판, b = 병철 판. 문장마다 same/edit/del/add + 숫자 요약 + 치환 쌍 + 두 글의 버릇."""
    A, B = sentences(a_text), sentences(b_text)
    ops: list[dict] = []
    for tag, i1, i2, j1, j2 in SequenceMatcher(None, A, B, autojunk=False).get_opcodes():
        if tag == "equal":
            ops += [{"op": "same", "a": s, "b": s} for s in A[i1:i2]]
        elif tag == "delete":
            ops += [{"op": "del", "a": s} for s in A[i1:i2]]
        elif tag == "insert":
            ops += [{"op": "add", "b": s} for s in B[j1:j2]]
        else:
            ops += _align(A[i1:i2], B[j1:j2])
    for o in ops:
        if o["op"] == "edit":
            o["words"] = word_diff(o["a"], o["b"])
    # 고친 정도: 바뀐 글자 수 ÷ 두 글 평균 길이 (0 = 그대로, 1 = 모두 새로 씀)
    changed = 0.0
    for o in ops:
        if o["op"] == "del":
            changed += len(o["a"])
        elif o["op"] == "add":
            changed += len(o["b"])
        elif o["op"] == "edit":
            changed += (1 - o["ratio"]) * (len(o["a"]) + len(o["b"])) / 2
    base = (sum(map(len, A)) + sum(map(len, B))) / 2 or 1
    cnt = Counter(o["op"] for o in ops)
    ma, mb = metrics(a_text), metrics(b_text)
    return {
        "ops": ops,
        "summary": {"claude_sentences": len(A), "byeong_sentences": len(B), "same": cnt["same"], "edit": cnt["edit"],
                    "del": cnt["del"], "add": cnt["add"],
                    "kept_share": round(100 * cnt["same"] / (len(A) or 1), 1),
                    "edit_ratio": round(min(1.0, changed / base), 3)},
        "substitutions": substitutions(ops),
        "metrics": {"claude": ma, "byeong": mb},
        "shifts": metric_shifts(ma, mb),
    }


def metric_shifts(ma: dict, mb: dict, min_rel: float = 0.15) -> list[dict]:
    """버릇 차이가 뚜렷한 것만 (15% 넘게 달라진 것): 병철이 고치면서 늘리거나 줄인 버릇."""
    out = []
    for k in KEY_METRICS:
        a, b = ma.get(k) or 0.0, mb.get(k) or 0.0
        if a == b:
            continue
        rel = abs(b - a) / max(abs(a), abs(b), 1e-9)
        if rel >= min_rel and abs(b - a) >= 0.5:
            out.append({"metric": k, "label": METRIC_LABEL[k], "claude": a, "byeong": b,
                        "direction": "늘림" if b > a else "줄임"})
    return sorted(out, key=lambda x: -abs(x["byeong"] - x["claude"]) / max(abs(x["claude"]), abs(x["byeong"]), 1e-9))


def mean_metrics(texts: list[str]) -> dict:
    if not texts:
        return {}
    ms = [metrics(t) for t in texts]
    return {k: round(statistics.mean(m[k] for m in ms), 2) for k in KEY_METRICS}
