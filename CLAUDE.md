# orchestra
개인용 로컬 웹사이트. Python 64비트 + FastAPI + SQLite. 5개월간 모듈을 하나씩 추가한다.

## 모듈
- finance: 거시 선행·후행 관계, 섹터 상대강도(거시×혁신), 해외상장사 분기 실적 궤적, 기업 관계 그래프
- reference: Meta가 만든 인스타 게시물 엑셀을 자연어 분류축으로 재정렬
- problem: 사회 문제 후보 수집 → 보험가능성 1차 판정 → 채택은 사용자가 결정
  - 코드: app/modules/problem/ (store.py 로직, router.py API), 화면 static/problem.js, 테이블 problems·insurability (스키마 v3)
  - 상태 변경은 store.decide() 하나뿐이고 화면 버튼에서만 부른다. 근거 필수, 결과는 byeong의 결정 note로 남는다
  - MCP: add_problem_candidate(항상 '후보') / set_insurability / list_problems. 결정 도구는 MCP에 만들지 않는다
- insurance: 보험 상품개발 실무 단계별 학습, 요율 산출 실습

## 기억 저장소 (모든 모듈의 바닥)
- notes 테이블. 반드시 app/core/memory.py 함수로만 읽고 쓴다
- who: byeong | claude | meta   (meta는 수집 전용, 판단하지 않음)
- kind: 질문 | 제안 | 결정 | 반박 | 메모 | 결론 | 수집
- stage: 모듈 이름
- kind=결정 은 사용자만 내린다. 자동 코드가 사용자 이름으로 결정을 기록하면 안 된다

## 규칙
- 계층 분리: 수집(modules/*/collect.py) / 모듈 로직 / 저장(core) / API / 화면(static)
- 새 모듈은 app/modules/<이름>/router.py 로 만들고 main.py에는 include만 추가
- 비밀값은 .env에만. 코드·화면·git에 절대 노출 금지
- 기존 API를 깨지 말 것. 스키마를 바꿀 땐 기존 데이터를 보존하는 마이그레이션으로
- 차트는 CDN의 Chart.js, 그래프는 cytoscape.js 사용
- 사용자는 머신러닝을 모른다. ML 관련 설명은 아주 기초적인 수준으로
- 작업이 끝나면: 서버 실행 확인 → 무엇이 바뀌었는지 한국어로 짧게 설명 → git commit
