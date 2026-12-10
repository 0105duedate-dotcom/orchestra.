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
  - v50(병철 2026-11-15 '대시보드에 오늘의 상태는 제거하고 LLM 화면만 · 클로드랑 똑같이 UI'): 대시보드 = AI 대화 하나(메뉴 이름 '00 AI 대화', 주소는 #dashboard 그대로).
    모듈 카드·유튜브 칸(유튜브는 금융·레퍼런스·문제·보험 화면에 따로 있음)을 뺌. dashboard.js 는 index.html 에서 뺐고(파일·/api/dashboard 는 남김).
    화면은 claude.ai 모양 — static/chat_claude.css(#tab-dashboard 안에만) + index.html 의 .clapp 골격: 왼쪽 사이드바(새 대화 · 최근 항목 · 병철/설정, 접기 ↔ 열기, 820px 아래는 덮어 열림),
    가운데 768px 기둥(내 말 = 오른쪽 회백 말풍선, 답 = 말풍선 없는 글 + 마우스를 올리면 복사), 맨 아래 둥근 입력 상자(+ 메뉴: Cowork·자동 허락 / 모델 고르기 펼침 / 주황 보내기 ↔ 멈추기).
    빈 대화는 인사(시간대별) + 입력 상자 + 제안 단추가 가운데. [새 대화]는 서버에 빈 대화를 만들지 않고 첫 말을 보낼 때 생김. Enter = 보내기, Shift+Enter = 줄바꿈(한글 조합 중 Enter 는 안 보냄).
    모델 관리·엔진 상태·업데이트 적용은 사이드바 아래 [병철 · 설정]의 <dialog id="cl-settings">. 색: 밝음 #faf9f5/#f5f4ed, 어두움 #262624/#1f1e1d, 강조 #c6613f. 상표 그림(로고)은 쓰지 않음.
    머리 메뉴 높이는 chat.js 가 재서 --hdr 로(.clapp 높이 = 100dvh − 머리). main 의 폭·여백은 main:has(> #tab-dashboard:not([hidden])) 로 풂.
    입력 칸은 Claude 화면처럼 맨 아래 둥근 상자(sticky, 쓰는 만큼 늘어남). 최근 기억 저장소 칸·기억 카드는 뺌 — 기억 저장소는 바닥에서 돌아가고, 머리 메뉴 오른쪽 '기억 저장소' 탭에서 봄

## v64.2 (2026-12-03) 05 정보 탭
- 유튜브 요약 모음 탭(#info). 보험 탭의 유튜브 칸을 여기로 옮김. 문제 정의 탭의 유튜브 칸은 그대로

## v75 (2026-12-10) 서버를 외부에서도 접속 (텔레그램 요청)
- tools/serve.py 가 127.0.0.1 대신 0.0.0.0:8000 에 묶임 → 같은 네트워크의 다른 기기(jbc 호스트)가 http://<노트북 IP>:8000 로 들어옴. 노트북 안에서는 예전 주소 127.0.0.1:8000 그대로(start.bat·업데이트.bat·apply_update·supervisor_ops 안 바뀜)
- 새 환경변수(선택): ORCHESTRA_HOST(기본 0.0.0.0, 되돌리려면 127.0.0.1) · ORCHESTRA_PORT(기본 8000, 이상한 값이면 8000)
- 주의: 화면에 로그인이 없으므로 믿는 네트워크에서만. 윈도 방화벽이 처음 한 번 '허용' 을 물을 수 있음
- 테스트 tests/test_serve_bind.py
