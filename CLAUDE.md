# orchestra
개인용 로컬 웹사이트. Python 64비트 + FastAPI + SQLite. 5개월간 모듈을 하나씩 추가한다.

## 모듈 (요약만 — 세부 규칙·스키마·결정 이력은 docs/modules/<모듈>.md. 그 모듈을 고치거나 깊이 다룰 때만 Read 하고, 세부 변경 기록도 거기에 적는다)
- finance(지수·캔들·포트폴리오(v51 히트맵: 정규장은 조회 시각 현재가 · 장외는 최근 정규장 종가)·상관(+매일 상관 기록 v35)·보유 종목 호재·악재 v43(+재탕 거르기·주가를 움직인 핵심 호재·악재 v44)·섹터 강도·분기 실적·심층 분석(+기업 관계 목록 v43 — 관계 그래프 화면은 없앰)(+구루의 눈 v39: 빌 애크먼 기준 평가)·거시 선행후행·거시경제 장표·기간 성과 v42: 기준일 대비 매매·실현손익·시간가중 vs 지수·섹터 내러티브 v44·v52 원문 대조 fidelity.py(사건 요약·신문 문장의 숫자·이름·연도·방향을 원문과 맞춤)·아침 신문 v44: 매일 9시 기업·섹터·거시 종합 — 아침 흐름 7시 호재·악재 → 8시 내러티브 → 8:15·8:40 사전 정리(v45 briefing: 밤사이 미국 시장·전문가 코멘트·한국 아침 방송을 다른 무료 LLM 들이) → 9시 신문(v45: 시세판·내 계좌는 지난 거래일 종가 closes.py · 신문 판형 · 사진은 검사한 금융 장표만 · v46: finviz 등락률로 다시 그린 시장 지도 heatmap.py · 밤사이 사건 전부 · 발언 그대로(본문 따옴표·자막) · 면마다 따로 쓰는 기사). · v47(2026-11-13): 신문을 호재·악재·혼조로 모아 읽기 · 말말말 맥락 · 히트맵 맨 위 · 엇갈린 보도 펼치기 · 내러티브 수명 narrative.persistence · 위폴 아침 생방송을 10:15 까지 기다리고 늦으면 추가판 · ⑨ 리포트 대결 duel.py(매수 리포트 vs 매도 리포트, 저녁 21시). v49(2026-11-15): 리포트 대결을 쟁점 중심(내 쟁점 → 핵심 근거 → 논박 → 방어 → 심판)으로, 글은 구독 Claude 먼저(textllm.claude_once) · 무료 통로 nvidia·cerebras·cohere 는 키만 넣으면 낌. v48(2026-11-15): 휴장일(한국 달력 closes.is_kr_trading_day)에는 신문·사전 정리를 쉬고 다음 거래일 호가 휴장일 소식까지 · 산업면은 섹터마다 접는 칸 + 이야기 설명 팝업. v56(2026-11-19): 리포트 대결 = 롱 진영(매수 리포트 + 검증된 롱뷰 의견) vs 숏 진영 — opinions.py 가 기사 본문·말말말·유튜브 자막에서 사람이 직접 한 말을 일곱 가지로 검증, 진영 종합(camp) 뒤 대결. v55(2026-11-18): 말말말 사람마다 한 카드 · 방송가 면(paper.shows — 위폴은 미국 증시 요약 | 전문가 초대석 두 꼭지 + 영상 장표를 시각으로 배정, 다른 금융 채널도) · 장표는 우선 채널·새 영상부터 읽음 · 골드만삭스 구독. v57(2026-11-25): 금융 탭 메뉴를 다섯으로 새로 짬 — ① 아침 신문 ② 포트폴리오 히트맵 ③ 기업 분석·포트폴리오 구성(build.py: 1단계 해자·패러다임 시나리오·장기 호재악재·배당재무·업황 → 2단계 배수×이익×기간 기대 수익 vs 지수 → 기간별(3·6·9·12·24개월) 상관 → 전제·비중 조절 검토 신호, 결정은 화면 버튼만 · v57.4 4일 분석은 병철이 [4일 분석 주문]한 종목만, 그날·고른 날부터 · v69 종목마다 [▶ 4일 분석 주문]·더하면서 바로 주문, 티커 대신 기업 이름(한글·영문)으로도 더함 company_search.resolve) ④ 기업 보고서(=심층 분석) ⑤ 보고서 대결. v61 rebalance.py: 포트폴리오 3단계 비중 찾기(기대 수익×상관 효율적 투자선, 투자 근거 약화·깨짐이 기대 수익·상한을 바꿈) · 상관 전제(매수 결정 때 짝마다) vs 최근 3개월 경보 · 글 전제 확인 날짜 경보. v63 report_hunt.py: 레포트 논리 찾기(기사 본문·한경 컨센서스 PDF·구독 Claude 웹 검색 → 원문 대조한 논리 줄+출처를 fin_views.logic 에, 숏 쪽 따로, 20시) · 옛 화면은 지우지 않고 메뉴 맨 아래 '숨긴 화면'에, 시장 지표·지수 캔들·바구니 실험실 칸은 class fin-old 로 가림) · v68 paper_desk.py: 신문 11:00(MORNING_PAPER_TIME)·조판 Vertex Gemini 4 Neon(medium) → 3.1 Pro → 무료·장표 브리핑+기사마다 [장표 근거 박스]·'말말말' 빼고 '밤 사이 애널리스트 & 금융전문가 의견' 표 · v70 paper_charts.py: 장표를 기사 본문에 펼친 채로(그림·표·막대)+장표 해설(Neon)·IB 반영 바·[GS] 출처 배지·의견 코너 없앰(발언은 기사 본문에 녹임) · v71 portfolio_optimizer.py: ③ 4단계 권장 비중 지도(트리맵, 하한3%·상한25%·Ledoit–Wolf·배당 총수익·인덱스 풀 VOO·QQQ·SCHD·TLT·KODEX200) + 상관 전제 vs 현재(portfolio_corr_baseline/daily 60·252일, 이탈 경고 텔레그램) · v72 상관 추적 지수 보정(기본)·추적 종목 직접 고르기·행렬 위/신호 아래 · v74 paper_gate.py 수집 완료 게이트(자동 신문은 미국장 스냅숏·근거 카드·장표/IB 가 기준(GATE_*) 이상일 때만 조판, HOLD 면 재수집·재검사 후 보류 알림, /news --force 만 건너뜀) → docs/modules/finance.md
- 화면 공통(명암·스크롤바·접기)·dashboard(v50: = AI 대화 하나, claude.ai 모양 chat_claude.css) → docs/modules/ui.md
- reference(카드뉴스 자료 — 영화·인디음악에서 시작해 애니·책·시·소설·산문을 엮는 자료, AI 는 자료만·글은 병철이 씀 · 카드뉴스 그림 · 이미지 모음 · 단상 · 인스타 두 겹 · 화면 배치) → docs/modules/reference.md
- 영어 에세이 공장 — v32(2026-10-14)부터 멈추고 자료함에 보관만 → docs/modules/essay_factory.md
- chat / AI 대화(Claude 구독 엔진 + 다른 회사 모델(OpenRouter · v50 NVIDIA NIM 무료 · v60 Gemini 3.1 Pro/Flash(Vertex)·CLI 드롭다운, gemini_chat.py · v65 Gemini 4 Neon·Argon·Hydrogen·Carbon(Vertex) — Jev 자동 제외·추론 깊이 대화 medium/심층 high), Jev 자동 고르기) → docs/modules/chat.md
- ackman(v65): 빌 에크먼 단독 애널리스트 — app/modules/ackman/ (코퍼스 ackman_corpus+FTS5 · ackman_13f · SEC EDGAR 13F/13D · 구글 뉴스 레이더 · 유튜브 탐색기(YOUTUBE_API_KEY) · POST /api/ackman/add · inbox/ackman PDF · ackman_analyst.py 8대 원칙 Pass/Watch/Fail → Long/Pass/Short 렌즈, Gemini 4 Neon → 3.1 Pro) · MCP query_ackman_corpus/run_ackman_analysis · ④·⑤ 화면 fin_ackman.js · v66 렌즈 자동 닫힘 고침 · ③ 하위 메뉴 퍼싱 스퀘어·컨센서스(superinvestors.py: 버핏·드러켄밀러·테퍼·클라만·버리 13F → −100~+100, fin_lens.js) · ④ 기업 찾기(company_search.py) · 텔레그램 /ackman /ackman_add /ingest_ackman · v67 inbox 서한 거르기 없이 전량(꼭지 section·쪽 범위·재시도·가벼운 모델) · 인터뷰·기사 세그먼트 정제(segments.py: INVESTMENT·MACRO·COMPANY·GOVERNANCE 남김 / NOISE_* 버림) · 컨센서스 37명 → docs/modules/ackman.md
- Jev 배차(v51, app/modules/chat/conductor.py): 모든 LLM 일(글 정리 text_llm(task=)·free_llm.ask_json(task=)·대화 자동 고르기)을 Jev 가 모델 명단·체급·실적(표 conductor_calls)을 보고 맡김. 새 LLM 일은 task 이름을 달고 conductor.TASKS 에 한 줄 → docs/modules/chat.md v51
- 자율 감독·텔레그램 리모컨(v60): scripts/auto_supervisor.py(빌드 단계 Claude 구현 → Gemini 검수) + supervisor_ops.py(/news /ask /ingest /health /ticker, 자연어 의도 분류) · v73 Claude 한도면 Gemini CLI 가 작업자 자동 인계(/worker auto|claude|gemini) → docs/COLLAB_PROTOCOL.md
- 클라우드 워커(v62, app/modules/cloud): GCP 무료 VM(e2-micro)이 노트북이 꺼진 동안 아침 신문·근거 수집을 돎 — GCS 열쇠(lease) 쥔 쪽만 정기 일(core/cloud_gate), 넘길 때 DB 스냅숏 통째 교대. ORCHESTRA_CLOUD_ROLE 기본 local = 예전 그대로 · 배포 deploy/gcp/ · v66 Cloud Run Job(role job, cloud/runjob.py, 평일 08:50 깨어나 신문 → delivery.py 장표 HTML 을 GCS papers/·텔레그램, media.py 장표 그림 동기화, deploy_runjob.sh) → docs/modules/cloud.md
- 구글 유료 사용(v58): 유튜브 우선 채널은 무료 키가 막히면 유료 키(GEMINI_PAID_API_KEY, 매달 $10) · 무거운 글 추론은 Jev 의 Vertex 통로(90일 크레딧, ENABLE_VERTEX 스위치) · 금액 장부·상한 app/core/google_spend.py → docs/modules/youtube.md v58 · chat.md v58
- judgment 판단 사슬 → docs/modules/judgment.md
- evidence(v59): 근거 카드 evidence_cards(유튜브·IB 리포트·장표·뉴스 주장을 한 모양, dedup_key 로 중복 막음)·health_log(수집 성공·오류·폐기 원인)·retry_queue(지수 백오프, 5회면 dead) · API /api/evidence/* · 테스트는 tests/ pytest(임시 DB) · Step 3 ib_collect.py: 공개 IB 피드·뉴스 속 IB 인용·inbox\ib_reports PDF·장표 → 카드(소스 목록 config/ib_sources.json, 원본은 _done 으로 옮김) · Step 4 공용 MCP 도구 get_pipeline_health·get_evidence_by_ticker·ingest_ib_inbox·retry_failed_jobs(Gemini CLI 도 같은 서버, 역할 분담 docs/COLLAB_PROTOCOL.md) · Step 5 종목 근거 카드를 ③ 기업 분석·④ 보고서·⑤ 대결(롱=bull/숏=bear) 화면에 참고 자료로(static/fin_evidence.js, 결정은 버튼만) · 통합 dry-run scripts/evidence_dryrun.py(가짜 소스, 한 소스 고장 내도 끝까지) · v75 tg_channels.py 공개 금융 텔레그램 채널(t.me/s 미리보기 → 4분류로 홍보 버림 → 장표 Gemini 판독 → source_type telegram_channel 카드 → 신문 본문, ib_collect.run_all 갈래 · 텔레그램 /tg_add /tg_remove /tg_list) · v77 link_drop.py 넣은 기사·원문 링크(메타 뮤즈·병철: API POST /api/evidence/links · MCP add_paper_links · 텔레그램 /link · inbox/paper_links · 신문 화면 칸) → 읽기·무료 LLM 정리(원문 대조) → link_drop 카드 → 11시 신문 '넣은 자료' 구획 → docs/modules/evidence.md
- muse(v78): 뮤즈 채널 muse.links — 뮤즈가 남긴 기사 링크(화면 ① 위 칸 · API /api/muse/links · 텔레그램 /muse /muse_list, 선택 MUSE_TELEGRAM_CHAT_ID 는 이 두 명령만) → 본문·HTML 표·장표 그림(data/muse_charts) Gemini 판독(Vertex → 유료 키) → muse_link 카드 → 신문 관련 기사 본문에 장표째 [Muse]+장표 해설 · 게이트 집계 포함 → docs/modules/muse.md
- youtube 요약(Gemini, 하루 몫 절반 카드뉴스 · 절반 금융·보험, v35 화면 장표 그림 → 거시경제·심층 분석에 잇기, v47 우선 채널 위폴 → 김단테 → 모건스탠리 · 아침 길 비우기 · Gemini 요청 남겨 두기) · v51.1 렌즈는 필요할 때(요청·아침 신문·심층 분석 직전 run_now, 그 밖은 3시간에 하나) · v54 노트북 잠 막기(core/awake.py)·끝난 생방송 영상 페이지로 확인 → docs/modules/youtube.md
- problem: 사회 문제 후보 수집 → 보험가능성 1차 판정 → 채택은 사용자가 결정
  - 코드: app/modules/problem/ (store.py 로직, router.py API), 화면 static/problem.js, 테이블 problems·insurability (스키마 v3)
  - 상태 변경은 store.decide() 하나뿐이고 화면 버튼에서만 부른다. 근거 필수, 결과는 byeong의 결정 note로 남는다
  - MCP: add_problem_candidate(항상 '후보') / set_insurability / list_problems. 결정 도구는 MCP에 만들지 않는다
- insurance: 보험 상품개발 실무 단계별 학습, 요율 산출 실습 · v64 신기술 위험 보험 레이더(AI·자율주행·드론·로봇 보험 상품을 구글 뉴스에서 매일 찾아 후보로, 원문 대조, 상태는 화면 버튼만, MCP tech_insurance_list/scan/add) → docs/modules/insurance.md

## 기억 저장소 (모든 모듈의 바닥)
- notes 테이블. 반드시 app/core/memory.py 함수로만 읽고 쓴다
- who: byeong | claude | meta | ai:<회사>/<모델>   (meta는 수집 전용, 판단하지 않음. ai: = AI 대화 탭의 다른 회사 모델, v19 — app/core/authors.py)
- kind: 질문 | 제안 | 결정 | 반박 | 메모 | 결론 | 수집
- stage: 모듈 이름
- kind=결정 은 사용자만 내린다. 자동 코드가 사용자 이름으로 결정을 기록하면 안 된다

## 업데이트 적용 (병철 요청 2026-09-26, tools/apply_update.py · 업데이트.bat)
- Claude 가 코드를 C:\orchestra 에 올린 뒤: MCP apply_update(message, restart_server, restart_app) 한 번 →
  따로 떨어진 프로세스(가상환경 실행기를 거치지 않은 pythonw, 작업 묶음에서 떨어져 나옴)가 git add -A·commit(-F, data\update_message.txt)
  → 서버 다시 켜기(server.pid 의 pythonw 끄고 tools\serve.py 다시, 브라우저는 안 엶) → (restart_app) Claude 데스크톱 앱 다시 켜기
  (claude.exe 중 resources\app.asar 가 있거나 --type= 도우미를 거느린 것만 끔 — Claude Code 명령줄은 건드리지 않음,
  시작 메뉴 Get-StartApps 'Claude' 로 다시 켬, 없으면 exe). 앱은 맨 마지막(노트북 연결이 1~2분 끊김)
- 단계: 커밋 → (--deps) requirements.txt 설치 → 서버 → (--app) 앱. 결과 data\update_result.json(job·단계마다 ok/오류·커밋) · logs\update.log, MCP update_status. push 는 하지 않음
- 화면 파일(static)만 바꿨으면 restart_server·restart_app 모두 False(브라우저 새로고침), app/ 파이썬이면 둘 다 True(MCP 서버도 같은 코드를 읽음)
- 병철이 손으로: C:\orchestra\업데이트.bat 더블클릭(전부) / '업데이트.bat noapp'(앱은 그대로). 끝나면 브라우저를 엶
- 서버 지킴이(v30.9): 데스크톱 앱의 MCP 프로세스가 5분마다 서버를 보고 꺼져 있으면 켬(stop.bat 으로 끄면 data\server_off 가 남아 안 켬). logs\update.log 에 '[서버 지킴이]'
- 노트북의 리눅스 셸(device_bash)에서 git 을 쓰면 잠금 파일을 못 지워 .git\index.lock 이 남는다 — 읽기만, git --no-optional-locks

## 규칙
- MCP 도구 결과는 mcp_server.py 의 _compact_convert 가 들여쓰기·null 없는 한 덩어리 JSON 으로 보낸다(2026-10-14 토큰 절약). 목록 도구는 기본을 요약·개수 제한으로, 자세히는 detail/limit 인자로
- CLAUDE.md 에는 요약·규칙만. 모듈 세부·변경 이력은 docs/modules/<모듈>.md 에 적는다 (CLAUDE.md 는 모든 실행마다 통째로 읽혀 토큰이 든다)
- 계층 분리: 수집(modules/*/collect.py) / 모듈 로직 / 저장(core) / API / 화면(static)
- 새 모듈은 app/modules/<이름>/router.py 로 만들고 main.py에는 include만 추가
- 비밀값은 .env에만. 코드·화면·git에 절대 노출 금지
- 기존 API를 깨지 말 것. 스키마를 바꿀 땐 기존 데이터를 보존하는 마이그레이션으로
- 차트는 CDN의 Chart.js, 그래프는 cytoscape.js 사용
- 사용자는 머신러닝을 모른다. ML 관련 설명은 아주 기초적인 수준으로
- 작업이 끝나면: 서버 실행 확인 → 무엇이 바뀌었는지 한국어로 짧게 설명 → git commit
  (오케스트라 대화창 안에서는 커밋하지 않고 병철에게 화면의 [업데이트 적용]을 누르라고 안내 — 서버가 다시 켜지면 대화가 끊김)
