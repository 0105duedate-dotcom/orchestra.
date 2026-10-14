# 판단 사슬(judgment)
(CLAUDE.md 에서 옮긴 세부 — 2026-10-14 토큰 절약. 이 모듈의 세부를 바꾸면 여기에 적는다)

- judgment: 판단 사슬(v18, 병철 요청 2026-09-27) — app/modules/judgment/(store.py 사슬·장부·계획·타임라인, relations.py 관계 7칸 검토, router.py), 화면 static/judgment.js
  - 목적: ① Claude 가 수집·제안하는 모든 것에 판단 이유를 논리 순서로 남기고 ② 병철의 채택·기각·수정·보류·다시 생각·메모와 근거를 읽어 판단 장부(규칙)를 쌓고
    ③ 탭마다 시간에 따른 Claude 판 ↔ 병철 판을 도식화 ④ 수집은 분야마다 2~4건으로 줄이고 깊게. 학습은 머신러닝이 아님(기록을 읽고 규칙을 적음)
  - jd_rounds: 대상(subject_type 관계·견해·조합·글·연결·문제, subject_key — 관계는 'A|B' 알파벳 순)마다 n 번째 판. who claude/byeong.
    Claude 판 = recommendation(채택·기각·수정·보류, 관계는 없음) · confidence(상·중·하) · summary · steps [{kind 전제/근거/추론/반론/결론/확인할 것, text, source}]
    (근거·반론·결론 필수, 4단계 이상 — store.check_steps). 병철 판 = action · basis · agree(직전 Claude 권고와 같은 정도: 같음 1, 수정 0.5, 다름 0) · lesson(Claude 가 배운 것)
    상태(store.state_of): 마지막 판이 Claude = 확인 대기 / 병철의 다시 생각·수정 = Claude 차례 / 그 밖 = 확정. 메모는 상태를 바꾸지 않음. legacy=1 은 v18 이관 때 옮긴 예전 기록
  - 병철 판 반영(store._apply): 조합 채택/기각/보류 → themes.set_combo_status(채택/보관/후보), 문제 → problem.decide, 연결 기각 → 연결 지움, 글·견해는 기록만.
    기각·수정·보류·다시 생각은 근거 필수. 예전 버튼(조합 채택·문제 결정·관계 한 줄 결정)도 record_external 로 사슬에 남음(관계 검토가 기다리는 중이면 메모로)
  - 관계 검토(relations.py): 두 회사 A<B 사이 7칸 supply_ab·supply_ba·compete·partner·jv·invest_ab·invest_ba 를 모두 있음/없음/모름 + 확신 + 이유,
    있음이면 item·why·evidence(공시면 주소) + overall(입체적 종합 판단) + steps. 올리면 있음 칸은 fin_edges 후보로도 올라감(있으면 빈 설명만 보탬).
    병철은 ④ '확인할 관계 검토'(또는 ⑥)에서 칸마다 채택(맞음)·기각(틀림)·수정(고쳐서) 또는 'Claude 판단대로 모두 확정' → fin_edges 상태 반영 + 결정 note 한 개.
    없음/모름 칸을 기각·수정하면 item 을 받아 병철 이름으로 관계를 만들고 채택. pair_plan: 다시 생각한 쌍 → 후보가 기다리는 쌍 → 이번 업종 묶음의 쌍
  - 판단 장부 jd_rules(domain, category, rule, examples [{round_id,text}], strength, source 불일치/근거/메모/병철, 켜짐/꺼짐). 화면에서 끄기·지우기·직접 적기
  - MCP: judgment_plan(분야: to_review·rethink·rules·stats·how), mark_judgment_reviewed, add_judgment_rule, reinforce_judgment_rule, record_judgment,
    judgment_chain, pair_review_plan, propose_relation_review, amend_judgment(병철이 답하기 전 자기 판의 잘못을 고침 — body.amended 에 언제·왜, 화면에 '✎ 고침'). 수집 도구 save_reading·add_market_view·save_combination·add_insight_link·add_problem_candidate 는
    judgment 가 필수(없으면 거절). 결정 도구는 MCP 에 없음(화면에서만)
  - 초고 작업의 next_combo 는 판단 사슬에서 Claude 가 수정·기각을 권하고 병철 답을 기다리는 조합, 병철이 다시 생각·수정을 요청한 조합을 건너뜀(drafts._held_by_judgment)
  - 노트북 리눅스 셸(device_bash)에서 data/orchestra.db 에 쓰면 'disk I/O error'(마운트된 윈도 폴더의 잠금) — DB 쓰기는 반드시 서버·MCP 도구로
  - 화면: 금융 ⑥ 판단 사슬 · ④ 맨 위 '확인할 관계 검토' · 레퍼런스 '판단 사슬' · 문제 정의 맨 위. 일치율·주별 막대, 확인할 판단 카드, 두 줄 타임라인(SVG: Claude 줄/병철 줄,
    같은 대상의 판을 곡선으로 이음, 초고 판=네모·심층 분석 판=마름모도 함께), 점을 누르면 사슬, 판단 장부. API /api/judgment/(overview·pending·timeline·chain·decide·rules)

