# 화면 공통·대시보드
(CLAUDE.md 에서 옮긴 세부 — 2026-10-14 토큰 절약. 이 모듈의 세부를 바꾸면 여기에 적는다)

- 명암: app.js 가 <html data-theme="dark|light"> 를 쓴다. 다른 요소에 data-theme 속성을 쓰지 말 것 — closest("[data-theme]") 가 <html> 까지 잡음
  (2026-09-26 '저장한 조합' 채택 이유 칸을 누르면 주제 색인으로 넘어가던 버그. 주제 칩은 data-theme-id)
- 스크롤바(v21 보완, 병철 요청 2026-10-11): style.css 맨 위 --scroll-thumb(=muted 와 paper 사이)·--scroll-track·color-scheme(밝음/어두움)으로 모든 스크롤 막대를 화면 색에 맞춤.
  표준 scrollbar-color/scrollbar-width: thin, 예전 브라우저만 ::-webkit-scrollbar. 새 스크롤 칸에 따로 색을 주지 말 것(nav 처럼 숨기는 것만 예외)
- 접기(static/fold.js, 모든 탭): data-fold="이름" 패널은 머리줄 [접기]로 숨김(브라우저 localStorage 'fold:이름'에 기억).
  패널 머리줄(첫 .row)은 처음 HTML 에 있어야 함(나중에 채우면 [접기]가 안 붙음 — 지수 캔들은 f-candle-head 에 insertAdjacentHTML).
  줄이 8개 넘는 표·목록(.views, #notes 등 fold.js LISTS)은 7줄만 보이고 [나머지 N줄 보기]. 표에 data-nofold 면 제외. MutationObserver 로 알아서 붙음
- dashboard: app/modules/dashboard/router.py (/api/dashboard, 읽기만) + static/dashboard.js. 첫 화면
  - v22(병철 요청 2026-10-11): 모듈 카드(접기 dash-cards) + 그 아래 AI 대화창(chat.js, 'AI 대화' 탭은 없앰 — #chat 주소는 대시보드 대화창으로).
    입력 칸은 Claude 화면처럼 맨 아래 둥근 상자(sticky, 쓰는 만큼 늘어남). 최근 기억 저장소 칸·기억 카드는 뺌 — 기억 저장소는 바닥에서 돌아가고, 머리 메뉴 오른쪽 '기억 저장소' 탭에서 봄
