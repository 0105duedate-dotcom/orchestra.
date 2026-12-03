"""v67 ⑤ 보고서 대결 [전체 펼치기·접기] — 화면 코드 정적 검사 (노트북에 node 가 없어 JS 를 직접 돌리지 않음).

고친 것: 버튼이 쟁점 칸만 여닫고(처음부터 펼쳐져 있어 '펼치기'는 변화 없음) 심판·진영·약한 고리·재료 칸은 접을 수 없었음.
이제 모든 큰 칸이 details(data-dlk) 이고, #dl-box 에 한 번 단 위임 처리가 그 칸들을 함께 여닫는다.
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
JS = (ROOT / "app" / "static" / "fin_duel.js").read_text(encoding="utf-8")
CSS = (ROOT / "app" / "static" / "fin_daily.css").read_text(encoding="utf-8")
HTML = (ROOT / "app" / "static" / "index.html").read_text(encoding="utf-8")


def _func(name: str) -> str:
    """function name(...) { ... } 본문 (중괄호 짝 맞춤)."""
    i = JS.index(f"function {name}(")
    j = JS.index("{", i)
    depth = 0
    for k in range(j, len(JS)):
        if JS[k] == "{":
            depth += 1
        elif JS[k] == "}":
            depth -= 1
            if depth == 0:
                return JS[j:k + 1]
    raise AssertionError(f"{name} 본문이 닫히지 않음")


def test_all_sections_are_foldable_details():
    # 심판 · 진영 · 약한 고리 는 secBox(details.dl-sec), 재료는 sec:material
    for key in ("judge", "camps", "weak"):
        assert re.search(rf'secBox\("{key}"', JS), key
    assert 'data-dlk="sec:material"' in JS
    assert 'data-dlk="sec:${key}"' in JS
    # 재료 칸이 예전 fold.js 패널(div data-fold)로 남아 있지 않음 — details 로 열고 닫음
    assert 'data-fold="duel-material"' not in JS
    m = JS[JS.index("function materialBox("):JS.index("// v49 쟁점 중심 대결")]
    assert m.count("<details") == 1 and m.count("</details>") == 1


def test_fold_all_covers_every_details_except_input():
    body = _func("foldAll")
    assert 'querySelectorAll("details")' in body          # 쟁점만이 아니라 모든 칸
    assert "dl-mine" in body                              # 내가 보는 쟁점 입력 칸은 제외
    assert "setFold(" in body and "el.open = open" in body  # 상태 기억 + 실제로 여닫음


def test_buttons_use_delegation_bound_once():
    # 다시 그릴 때마다 버튼마다 다는 옛 방식이 아니라 init 에서 #dl-box 에 한 번
    assert 'querySelectorAll("#dl-box [data-dlfold]")' not in JS
    init = _func("init")
    assert '$("dl-box").addEventListener("click", onBoxClick)' in init
    click = _func("onBoxClick")
    assert "[data-dlfold]" in click and "foldAll(" in click
    assert '"open"' in click


def test_foldbar_rendered_once_in_head_even_without_duel():
    draw = _func("draw")
    assert "foldBar(" in draw                              # 대결 유무와 상관없이 머리 아래
    assert "${foldBar}" not in _func("duelBox")            # 쟁점 칸 위에 따로 그리던 것 없앰
    assert JS.count('data-dlfold="open"') == 1 and JS.count('data-dlfold="close"') == 1


def test_toggle_state_persisted_for_sections():
    draw = _func("draw")
    assert 'querySelectorAll("#dl-box details[data-dlk]")' in draw and "setFold(el.dataset.dlk, el.open)" in draw
    assert 'isOpen(`sec:${key}`)' in JS and 'isOpen("sec:material")' in JS


def test_css_and_cache_bust():
    assert ".dl-sec > summary" in CSS and ".dl-sec[open] > summary .dl-tw" in CSS
    assert "fin_duel.js?v=67a" in HTML and "fin_daily.css?v=67a" in HTML


def test_js_braces_balanced():
    # 아주 거친 문법 점검: 따옴표·템플릿 밖 괄호 짝은 전체 파일에서 맞아야 함
    for a, b in ("()", "[]"):
        assert JS.count(a) == JS.count(b), (a, b)
