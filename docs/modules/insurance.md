# insurance 모듈

## v64 신기술 위험 보험 레이더 (2026-12-03, 병철 '기술혁신에 따른 위험을 관리하는 보험을 찾는 정보 파이프라인')
보험 개발 프로토타입의 첫 재료: AI·자율주행·드론·로봇 위험을 이미 다루는 보험 상품을 매일 찾아 쌓는다.

- 코드: app/modules/insurance/ — store.py(표) · collect.py(수집·규칙·LLM 정리) · router.py(/api/insurance/tech) · 화면 static/ins_radar.js (04 보험 탭)
- 설정: config/tech_insurance_sources.json — queries(구글 뉴스 RSS 검색어, lang en|ko, tech 꼬리표) · seed(표가 비었을 때 한 번 넣는 첫 조사 10개)
- 표 (CREATE TABLE IF NOT EXISTS, 스키마 버전 안 올림)
  - ins_tech_products: 상품 한 줄. dedup_key = 보험사|상품 이름 정규화 → 같은 상품은 출처만 합침. tech(ai·av·drone·robot·other) · coverage(배상책임·성능보증·사이버·운영중단·비용·자동차·재물·복합·기타) · status(후보·확인·관심·제외) · origin(seed·pipeline·claude·byeong)
  - ins_tech_articles: 기사 한 줄(url 하나). launch_like(출시 낱말) · llm_state(대기·완료·상품아님·실패) · product_id
- 흐름: 검색 → '보험 낱말' 없는 기사 버림 → 출시 낱말 있는 기사만 Jev 배차 일 insurance.tech_product(무료 통로, use_gemini=False)로 상품 정리
  → 원문 대조: 보험사·협력사·상품 이름이 기사 제목·요약에 그대로 없으면 비움(상품 이름도 보험사도 없으면 상품을 세우지 않음), 요약 속 숫자가 원문에 없으면 요약을 버림
- 일정: INS_TECH_HOURS(기본 24, 0 = 끔), 서버 켜고 10분 뒤 첫 번째, cloud_gate 지킴. LLM 끄기 ORCHESTRA_INS_TECH_LLM=0. 결과·오류는 health_log source 'ins.tech'(get_pipeline_health 에 같이 보임)
- 상태(확인·관심·제외)는 화면 버튼만 (POST /api/insurance/tech/{id}/status). MCP 에는 상태 도구 없음
- MCP: tech_insurance_list · tech_insurance_scan(뒤에서 한 번) · add_tech_insurance_product(웹 조사 결과를 '후보'로, 출처 필수)
- 테스트: tests/test_ins_radar.py (가짜 RSS·가짜 LLM)

### v64.1 (같은 날) 첫 실제 수집 뒤 고침
- 첫 수집: 기사 138개 → KB손보 드론보험이 기사마다 이름이 달라 14줄로 쪼개짐, KT 'AI 구독+휴대폰 보험' 요금제를 AI 위험 보험으로 잘못 잡음
- 합치기: 자동 수집·Claude 상품은 보험사(정규화: 손보·손해·화재·Insurance 떼고 비교)·분야·보장 종류가 같고 발표 달이 두 달 안이면 같은 상품
- 프롬프트: '보험이 지키는 위험이 그 기술 때문에 생긴 피해여야' + 통신 요금제·단말 보험·AI 로 파는 일반 상품은 제외
- store.PIPELINE_VERSION(2): 올라가면 자동 수집 상품 중 병철이 손대지 않은 '후보'만 지우고 기사를 '대기'로 돌려 새 규칙으로 다시 정리 (seed·관심 등은 그대로)
- 한 번에 정리하는 기사 상한 48 → 120

### v64.2 (2026-12-03) 보험 탭은 보험만
- 보험 탭에 있던 '유튜브 요약 · 보험' 칸을 새 탭 05 정보(#info, section tab-info)로 옮김. 정보 탭 = 유튜브 요약(보험 칸은 열린 채로, '모든 분야' 칸은 접힌 채로)
- 보험 탭 제목 '04 · 보험' — 신기술 위험 보험 레이더 + 상품개발(준비 중)

### v64.3 (2026-12-03) 구조 해부
- ins_tech_products.anatomy(JSON, ALTER 로 추가): one_line · frame · who · trigger · parts[{name, party, what}] · exclusions · limits · basis · pricing · capacity · distribution · actuary · unknown · note · sources
- ins_tech_meta 'overview': 공통 개념 12개(concepts) + 큰 그림 5개(big_picture) — 보험 탭 '구조 해부 · 읽는 틀과 큰 그림'
- MCP set_tech_insurance_anatomy(product_id, anatomy, summary?) · set_tech_insurance_overview. 상태는 건드리지 않음
- 첫 해부 18개(같은 날, Claude 웹 조사): 공개 안 된 칸은 unknown 에. 겹친 줄(id 36 = id 1, id 33 = 업계 흐름 기사)은 note 로 안내, '제외'는 병철이
