# orchestra
개인용 로컬 웹사이트. Python 64비트 + FastAPI + SQLite. 5개월간 모듈을 하나씩 추가한다.

## 모듈
- finance: 거시 선행·후행 관계, 섹터 상대강도(거시×혁신), 해외상장사 분기 실적 궤적, 기업 관계 그래프 (스키마 v7, v9, v10, v11)
  - 코드: app/modules/finance/ — collect.py(FRED·토스증권·Alpha Vantage·Stooq·SEC 받기), analysis.py(통계, 표준 라이브러리만), store.py(조회·가이던스·가중치·관계·견해), scheduler.py(하루 한 번), router.py
  - 출처(.env, 설정법 config/금융_API_설정방법.txt): FRED_API_KEY 있으면 FRED 공식 API(없으면 키 없는 CSV — 2026-09 막힘 확인).
    가격은 TOSS_CLIENT_ID·TOSS_CLIENT_SECRET(토스증권 Open API 일봉→월말 종가, 처음 15년·이후 1년) → ALPHAVANTAGE_API_KEY → Stooq(막힘) 순
    collect.source_status() 가 쓰는 출처를 알려 줌(키 값은 절대 내보내지 않음). 네트워크 오류는 모두 FinanceError 로
  - 견해(fin_views, v9): 거시/섹터/기업 × 기관·애널리스트·관점(긍정/중립/부정/혼합)·요약·숫자·출처·링크·기준일.
    Claude 가 커넥터(Bigdata.com·Pinegap·FactSet 등)나 웹 검색으로 읽고 MCP add_market_view 로 넣음(원문 복사 금지, 요약). 화면 각 칸 아래 표시
  - 설정 config/finance.json (거시 지표·섹터 ETF·관심 기업). 미국 10-Q 공시 기업만 (외국 20-F 는 분기 숫자 없음)
  - .env SEC_USER_AGENT=이름 이메일 이 있어야 SEC 가 받아 줌. 자동 받기: 새벽 4시 이후 하루 한 번 (ORCHESTRA_FIN_AUTO=0 이면 끔)
  - 테이블 fin_series·fin_obs(월별) · fin_companies·fin_quarters(분기, derived=누적값에서 빼서 만든 값) · fin_guidance · fin_edges · fin_settings
  - 실적 발표 표(스키마 v10, reports.py): fin_reports 한 줄 = 회사가 발표한 분기 하나 (회사의 회계연도 fy·fq 기준, 달력 분기 아님)
    발표 수치 = 그 분기를 처음 보고한 10-Q/10-K 의 값(SEC companyfacts 를 접수번호 accn + 보고 기간 끝으로 골라냄, 나중에 고친 값 아님)
    4분기 = 1년 − 3분기 보고서의 9개월 누적(derived). 실적발표일 = 분기 끝~10-Q 제출 사이 마지막 8-K 항목 2.02 제출 시각(미국 동부, 장전/장중/장후)
    주식분할: 발표 당시 희석 주식 수가 2·3·5·10·20배로 뛰면 분할로 보고 split_factor 로 지금 기준 EPS 계산 (주식 수 없으면 순이익÷EPS)
    매출 태그 순서 RevenuesNetOfInterestExpense(은행) → Revenues → RevenueFromContract… / 순이익 NetIncomeLoss → ProfitLoss(AVGO)
    매출 태그 후보는 rev_alts(v11)에 모두 남기고, Alpha Vantage 재무제표와 0.5% 안으로 맞는 태그를 회사 전체에 씀(XOM → 판매수입 기준)
    SEC 원본 숫자가 없을 때만 AV 재무제표 값을 prov(v11)로 임시 표시 '(AV)'. 토스증권 화면과 대조(2026-09-23): 매출·순이익은 15개 중 XOM 외 모두 일치,
    영업이익은 자료 회사가 매각 이익 등을 달리 넣어 INTC·MRVL·GOOGL·NVDA·MSFT 일부 분기가 다름(SEC 원본이 회사 공시 그대로)
    10-Q 전 발표(은행)·companyfacts 에 숫자가 아직 없는 서류(2026-08 XOM 2분기)도 줄은 만들고 notes 에 적음
    Alpha Vantage(무료 키 하루 25번 → config alphavantage_daily 기본 20, fin_settings av_budget 로 셈, 호출 간격 13초):
    EARNINGS(조정 EPS·EPS 컨센서스·발표일) · EARNINGS_ESTIMATES(매출 컨센서스·다음 분기) · INCOME_STATEMENT(대조) · EARNINGS_CALENDAR(예정일)
    응답은 fin_av_cache 에 보관, reports.apply_av 가 네트워크 없이 합침. 받을 순서는 reports.av_plan (처음·새 실적 후 우선, 같은 날 두 번 안 받음)
    EARNINGS_ESTIMATES 의 옛 EPS 는 분할 전 기준이라 과거 분기 EPS 컨센서스는 EARNINGS 의 estimatedEPS 를 쓴다
    검증(verdict): 두 출처 일치(SEC vs AV 재무제표 1% 안) / 정의 차이 / 확인 필요(EPS×주식≠순이익, 이익>매출, 컨센서스와 25% 넘게 차이) / 대조 전
    지수 편입: 위키백과 S&P 500·Nasdaq-100 표(30일마다, fin_settings index_members). 토스증권 Open API 에는 실적·컨센서스가 없음(2026-09 확인)
    API /companies/{t}/reports · POST /companies/{t}/verify, 새로 받기 part=consensus. 화면 ③ 위 '실적 발표 — 회계연도 기준' 표
  - 거시 그래프: 2010년 이전은 6개월 평균 한 점, 이후 월별 (화면만, 계산은 월별)
  - 6a: 변환(yoy 등) → ADF 단위근(-2.86) → 교차상관 ±12개월 + 본페로니 보정 → 그랜저(참고용). 6c 혁신 강도는 '대리지표일 뿐' 경고 고정
    변환은 A·B 따로(mode, mode_b). auto = 단위가 %·%p 면 원래 값, 아니면 전년 대비 % (analysis.suggest_mode). 차트는 기본 좌우 두 축(실제 값, chart.a_raw/b_raw), 0~1 눌러 담기·B 축 뒤집기 선택
  - 관계(fin_edges)는 항상 '후보'로 생김. 채택·기각은 store.decide_edge() 하나뿐, 화면 버튼에서만, 근거 필수 → byeong 결정 note
    '공시'는 출처 링크 필수. 가장 강한 근거는 10-K 고객 집중도(매출 10% 이상)
  - 혁신 가중치 변경도 화면에서만, 근거 필수 → byeong 결정 note
  - MCP: finance_status, refresh_finance, list_finance_series, macro_lead_lag(_table), company_quarters, company_reports, verify_company, add_finance_company,
    add_guidance, sector_strength, add_edge_candidate(항상 후보), list_edges, add_market_view, list_market_views. 결정·가중치 도구는 MCP에 만들지 않는다
- dashboard: app/modules/dashboard/router.py (/api/dashboard, 읽기만) + static/dashboard.js. 첫 화면
- reference: 인스타 인기 게시물을 '디자인'과 '내용' 두 겹으로 저장하고, 디자인끼리 모으고, 다른 주제끼리 내용을 이어 새 게시물로 재조립한다
  - 주제: 영화 · 철학 · 음악 · 책 (db.REF_TOPICS). Meta가 3일마다 주제별 인기순 10개(총 40개)를 JSON 으로 준다
  - 코드: app/modules/reference/ — collect.py(JSON·엑셀 수집), store.py(저장·검색·무작위 조합), links.py(디자인 모음·내용 연결·연결 조합),
    reading.py(웹 글 읽기·저장), themes.py(내용 주제 색인·저장한 조합·주제 지도), router.py
  - 테이블 refs(design_desc·content_desc·keywords·rank·batch·seen_count·medium·site 등) · ref_axes · ref_links(design/content/insight) (스키마 v6, v8)
  - 수집: C:\orchestra\inbox\<수집일>\ 에 .json(통합 1개 또는 주제별 여러 개, 파일 이름으로 주제 짐작) + 이미지. 양식 inbox\_양식\목록.json.
    Meta 다운로드 링크: 화면 '링크로 받기' / MCP fetch_meta_links / tools/fetch_meta.py (collect.fetch_to_inbox). JSON 붙여넣기도 됨
    자동 가져오기(watcher.py): 서버가 켜져 있으면 5분마다 ① 다운로드·문서 폴더(.env ORCHESTRA_WATCH_DIRS)의 Meta JSON(이름+내용 검사, 7일 이내)을
    inbox\<받은 날짜>\ 로 옮기고, Google Drive 동기화 폴더(ORCHESTRA_DRIVE_DIR, 없으면 X:\내 드라이브\orchestra_meta 자동 탐색)에서는
    복사만(data\drive_seen.json 으로 중복 방지) ② 1분간 안 바뀐 묶음을 가져옴. 오류 시 _가져오기_오류.txt, 끄기 .env ORCHESTRA_AUTO_IMPORT=0
    가져오면 inbox\_가져옴\ 으로 옮김
    who=meta 로 저장, 새로 들어오면 meta/수집 note. 이미 있는 게시물(같은 링크·이미지)은 새로 만들지 않고 순위·재등장 횟수만 갱신
  - 인스타그램 직접 수집(instagram.py): 공식 Graph API 해시태그 인기 게시물(top_media). .env IG_USER_ID·IG_ACCESS_TOKEN 이 있으면
    watcher 가 IG_COLLECT_DAYS(기본 3)일마다 주제별 좋아요 순 10개 + 이미지를 inbox 로 모아 가져옴. 해시태그 config/instagram_hashtags.json(7일 30개 한도)
    config 의 "계정"(주제별 지켜볼 프로페셔널 계정)은 비즈니스 디스커버리로 최근 30일 게시물을 후보에 더함(게시자 이름 남음).
    설정 방법 config/인스타그램_API_설정방법.txt. 캡션 해시태그 → 키워드. 디자인·내용 설명은 Claude가 채움
  - 연결: 가져올 때 자동 계산(links.update_links) — 글자 2~3조각 TF-IDF 코사인 + 키워드 자카드. 내용 연결은 서로 다른 주제끼리만
    자동 연결은 글자가 겹쳐야 찾으므로, 뜻으로 이어지는 연결은 Claude가 MCP add_insight_link 로 이유와 함께 단다(조합에서 더 무겁게 쓰임)
  - 디자인 모음: links.design_groups (대표 뽑기 방식, 줄줄이 이어지는 거대 묶음 방지)
  - 조합: links.linked_combination(연결을 따라, 이유·디자인 참고 포함) / store.make_combinations(무작위). 서로 다른 주제 3개 이상 × 주제당 1~2개
  - 이미지 사본은 data/references/ (git 제외, 개인 참고용, 외부 공유 금지)
  - 글(스키마 v8): refs.medium = 게시물 | 글. 글 = Claude 가 읽은 웹 인문학·철학 글 (source='web', site=실린 곳).
    원문 전체는 저장하지 않는다: 링크 + Claude 가 쓴 요약(content_desc) + 300자 이하 인용(caption) + 키워드
    reading.py: fetch_web_text(노트북에서 본문 뽑기, 표준 라이브러리) / save_reading / 읽어 줘 대기열(data/reading_queue.json)
    읽을 곳 config/reading_sources.json. 브라우저: 크롬 확장은 미연결, 데스크톱 앱 브라우저 창으로 읽을 수 있음(사이트마다 허용)
  - 내용 주제 색인(themes.py): ref_themes(이름·설명·큰 주제) · ref_theme_items(게시물/글 ↔ 주제, 이유, 비중 1/0.5)
    종류(영화·철학·음악·책)=매체, 주제=무엇을 말하나. 서로 다른 종류가 3개 이상 모인 주제 = '글감'
  - 저장한 조합: ref_combos(제목·종합 설명 synthesis·글쓰기 방향 angle·상태 후보/채택/보관) · ref_combo_items(구성품 + 역할 role) · ref_combo_themes
    채택·보관은 화면 버튼에서만(채택은 byeong 결정 note). Claude 는 save_combination / describe_combination
  - 주제 지도: themes.graph → 화면 static/ref_index.js (cytoscape, 중심을 고르면 동심원). API /api/references/themes·saved-combos·map·reading
  - MCP: reading_plan, fetch_web_text, save_reading, list_themes, view_theme, set_theme, merge_themes, index_reference,
    list_unindexed_references, save_combination, describe_combination, list_saved_combinations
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
