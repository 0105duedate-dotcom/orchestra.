# orchestra
개인용 로컬 웹사이트. Python 64비트 + FastAPI + SQLite. 5개월간 모듈을 하나씩 추가한다.

## 모듈
- finance: 미국 주요 지수(+캔들), 내 포트폴리오·종목 간 상관, 섹터 상대강도(거시×혁신), 해외상장사 분기 실적 궤적, 기업 관계 그래프, 기업 심층 분석, 거시 선행·후행(서버·MCP 만) (스키마 v7, v9~v16, v20)
  - 코드: app/modules/finance/ — collect.py(FRED·토스증권·Alpha Vantage·Stooq·SEC 받기), analysis.py(통계, 표준 라이브러리만), store.py(조회·가이던스·가중치·관계·견해), scheduler.py(하루 한 번 + 지수 3시간마다), router.py
  - 출처(.env, 설정법 config/금융_API_설정방법.txt): FRED_API_KEY 있으면 FRED 공식 API(없으면 키 없는 CSV — 2026-09 막힘 확인).
    가격은 TOSS_CLIENT_ID·TOSS_CLIENT_SECRET(토스증권 Open API 일봉→월말 종가, 처음 15년·이후 1년) → ALPHAVANTAGE_API_KEY → Stooq(막힘) 순
    collect.source_status() 가 쓰는 출처를 알려 줌(키 값은 절대 내보내지 않음). 네트워크 오류는 모두 FinanceError 로
  - 견해(fin_views, v9): 거시/섹터/기업 × 기관·애널리스트·관점(긍정/중립/부정/혼합)·요약·숫자·출처·링크·기준일.
    Claude 가 커넥터(Bigdata.com·Pinegap·FactSet 등)나 웹 검색으로 읽고 MCP add_market_view 로 넣음(원문 복사 금지, 요약). 화면 각 칸 아래 표시
  - 설정 config/finance.json (거시 지표·섹터 ETF·관심 기업). 미국 10-Q 공시 기업만 (외국 20-F 는 분기 숫자 없음)
  - .env SEC_USER_AGENT=이름 이메일 이 있어야 SEC 가 받아 줌. 자동 받기: 새벽 4시 이후 하루 한 번 (ORCHESTRA_FIN_AUTO=0 이면 끔)
  - 테이블 fin_series·fin_obs(월별) · fin_companies·fin_quarters(분기, derived=누적값에서 빼서 만든 값) · fin_guidance · fin_edges·fin_pairs·fin_names · fin_daily(지수 일별) · fin_settings
  - 실적 발표 표(스키마 v10, reports.py): fin_reports 한 줄 = 회사가 발표한 분기 하나 (회사의 회계연도 fy·fq 기준, 달력 분기 아님)
    발표 수치 = 그 분기를 처음 보고한 10-Q/10-K 의 값(SEC companyfacts 를 접수번호 accn + 보고 기간 끝으로 골라냄, 나중에 고친 값 아님)
    4분기 = 1년 − 3분기 보고서의 9개월 누적(derived). 실적발표일 = 분기 끝~10-Q 제출 사이 마지막 8-K 항목 2.02 제출 시각(미국 동부, 장전/장중/장후)
    주식분할: 발표 당시 희석 주식 수가 2·3·5·10·20배로 뛰면 분할로 보고 split_factor 로 지금 기준 EPS 계산 (주식 수 없으면 순이익÷EPS)
    매출 태그 순서 RevenuesNetOfInterestExpense(은행) → Revenues → RevenueFromContract… / 순이익 NetIncomeLoss → ProfitLoss(AVGO)
    매출 태그 후보는 rev_alts(v11)에 모두 남기고, Alpha Vantage 재무제표와 0.5% 안으로 맞는 태그를 회사 전체에 씀(XOM → 판매수입 기준)
    SEC 원본 숫자가 없을 때만 AV 재무제표 값을 prov(v11)로 임시 표시 '(AV)'. 토스증권 화면과 대조(2026-09-23): 매출·순이익은 15개 중 XOM 외 모두 일치,
    영업이익은 자료 회사가 매각 이익 등을 달리 넣어 INTC·MRVL·GOOGL·NVDA·MSFT 일부 분기가 다름(SEC 원본이 회사 공시 그대로)
    10-Q 전 발표(은행)·companyfacts 에 숫자가 아직 없는 서류(2026-08 XOM 2분기)도 줄은 만들고 notes 에 적음
    Alpha Vantage(무료 키 하루 25번 → config alphavantage_daily 기본 20, fin_settings av_budget 로 셈, 호출 간격 13초, 'premium' 문구는 그 호출만 실패):
    EARNINGS_ESTIMATES(앞으로의 추정치) · INCOME_STATEMENT(대조) · EARNINGS_CALENDAR(예정일). EARNINGS 는 부르지 않음
    응답은 fin_av_cache 에 보관, reports.apply_av 가 네트워크 없이 합침. 받을 순서는 reports.av_plan (처음·새 실적 후 우선, 같은 날 두 번 안 받음)
    컨센서스(v12, fin_estimates): 지난 분기 컨센서스는 두지 않는다(병철 요청 2026-09). 아직 발표 안 된 기간만 —
    다음 분기·그다음 분기(발표 예정일 포함) · 이번 회계연도(진행 중) · 다음 회계연도. 평균·최고~최저·애널리스트 수·30/90일 전 평균·30일 올림/내림 수
    fin_reports 의 eps_adj·eps_est·rev_est 열은 v12 부터 비워 둠(옛 열, 쓰지 않음). 화면 ③ '앞으로의 컨센서스 — 추정치' 표(다음 회계연도 줄 강조)
    검증(verdict): 두 출처 일치(SEC vs AV 재무제표 1% 안) / 정의 차이 / 확인 필요(EPS×주식≠순이익 15% 넘게, 이익>매출) / 대조 전
    지수 편입: 위키백과 S&P 500 표(30일마다, fin_settings index_members). Nasdaq-100 위키 표는 2026-09 사라짐 → QQQ 보유 종목(AV ETF_PROFILE 한 번)
    토스증권 Open API 에는 실적·컨센서스가 없음(2026-09 확인)
    법인 바뀐 회사: collect.PRIOR_CIKS(XOM 2026 새 CIK 0002115436 ← 옛 0000034088). 옛 CIK 의 분기(새 CIK 첫 분기 이전)를 합쳐 notes '옛 법인' 표시
    API /companies/{t}/reports(reports·estimates·next_announce) · POST /companies/{t}/verify, 새로 받기 part=consensus
  - 거시 그래프: 2010년 이전은 6개월 평균 한 점, 이후 월별 (화면만, 계산은 월별)
  - 미국 주요 지수(v14, fin_daily 일별 종가): 나스닥 종합 NASDAQCOM·S&P 500 SP500·다우 DJIA = FRED 일별(키 있으면 API, 없으면 CSV),
    러셀 2000 = IWM ETF 종가로 대신(FRED 2019년에 러셀 뺌, 토스 Open API 는 코스피·코스닥만, AV INDEX_DATA 는 유료) — 화면·MCP 에 '대신' 표시 필수.
    collect.refresh_indices: 최근 약 14개월 일별 → fin_daily, 하루 한 번 월별 계열(fin_series kind=macro, '(월평균)'/'(IWM 월말)')도 만들어 거시 선행·후행에 들어감.
    미국 동부 16:15 전이면 오늘 줄은 버림(장중 값 방지). 서버가 3시간마다(scheduler INDEX_EVERY_HOURS) 확인, fin_settings indices_at.
    store.index_quotes: 종가·전일 대비·1개월(21거래일 전)·올해(지난해 마지막 종가 대비)·60거래일 선. 화면 금융 탭 맨 위 네 칸(한국식: 오름 빨강·내림 파랑) — v20 부터 칸 안은 작은 캔들(ETF 일봉 40개), 누르면 바로 아래 '지수 캔들'이 그 지수로.
    config finance.json "indices" 로 목록 바꿀 수 있음. API GET /indices, 새로 받기 part=indices
  - ① 내 포트폴리오 · 상관 + 맨 위 지수 캔들(v20, 병철 요청 2026-10-10, portfolio.py · 화면 static/fin_portfolio.js). ① 거시 선행·후행 화면은 이때 뺐다
    (병철: '거시경제 대시보드 제거' — /macro/* API·MCP macro_lead_lag 는 그대로, 지운 화면은 커밋 f94341a 의 index.html·finance.js 에 있음)
    - fin_ohlc(symbol, date, 시가·고가·저가·종가·거래량): 토스증권 /api/v1/candles adjusted=true(미국은 5% 넘는 분할 등만 고침), 200개씩 과거로.
      portfolio.ensure_ohlc(symbol, years): 처음은 years 해까지, 그다음은 3시간마다 최근 것만(fin_settings 'ohlc:티커' = checked·from·error). 미국 16:15(동부)·국내 15:40 전 오늘 봉은 버림
      토스 키 없으면 Alpha Vantage(최근 100일)·Stooq. 없는 종목은 '토스증권에 없는 종목'
    - 캔들: 지수 자체의 시가·고가·저가는 무료 출처가 없음(FRED 종가만·토스 미국 지수 없음·AV 지수 유료) → 지수를 따라가는 ETF 로 '대신'
      (collect.INDEX_DEFAULT candle: 나스닥 종합 ONEQ·S&P 500 SPY·다우 DIA·러셀 IWM, 화면에 '지수 자체가 아니라 ○○ ETF' 고정 문구, 맨 위 숫자는 FRED 지수 종가 그대로).
      portfolio.candles(symbol, tf d/w/m, n): 주봉 = ISO 주(월~금), 월봉 = 달. 이동평균 5·10·20·60·120·200 = 그 봉 종가의 단순 평균, 전체 기간으로 계산한 뒤 자름.
      받는 해 TF_YEARS d 3·w 10·m 25. 지수 ETF 는 25년치(처음 1~2분, index_candles 가 비면 뒤에서 받기 시작). Chart.js 막대 두 겹(꼬리=고가~저가, 몸통=시가~종가)+선+거래량, 플러그인 없음
    - 내 계좌: 토스증권 Open API GET /api/v1/accounts → /api/v1/holdings(머리말 X-Tossinvest-Account=accountSeq) — 읽기만, 주문 API 는 절대 부르지 않음.
      환율 /api/v1/exchange-rate midRate(없으면 FRED DEXKOUS), 1시간 보관(fin_settings usdkrw). 계좌 번호는 끝 4자리만(****1234).
      fin_portfolio_days(day=한국 날짜 하나에 한 줄, source toss/manual, summary·items JSON) → 계좌 수익률 추이. 30분 넘었으면 화면을 열 때 새로, 3시간마다 scheduler 도.
      계좌 조회가 막히면(401·403 권한, 키 없음) 화면 '보유 종목 직접 적기'(fin_settings portfolio_manual: 티커·수량·평균단가·통화) → 최근 종가로 평가.
      히트맵: 넓이 = 평가금액(원화 환산), 색 = FINVIZ 색(v22 병철 요청: 오름 초록·내림 빨강, 7단계 #f63538 #bf4045 #8b444e #414554 #35764e #2f9e4f #30cc5a 를 RGB 보간,
      총 수익률 ±30%·오늘 ±3% 에서 끝 색, 칸 글자 흰색). 카드·표의 숫자는 그대로 한국식(오름 빨강). squarified treemap 을 JS 로 직접. 칸·표 줄을 누르면 그 종목 캔들
      계좌 정보는 MCP 로 내보내지 않음(다른 회사 모델도 MCP 를 씀)
    - 상관계수 실험실: 종목 모음(내 계좌 ★·관심 기업·직접 넣은 종목 fin_settings corr_extra) ↔ 바구니(최대 20, 브라우저 localStorage corr:basket)를 HTML 드래그로.
      바구니 칩/표 머리 위에 놓으면 서로 바꿈(모음에서 오면 그 자리 종목을 밀어냄), 밖으로 끌어내면 빠짐, 누르기만 해도 넣고 빼기. 저장한 바구니 fin_settings corr_baskets
      portfolio.correlation: 모든 종목이 함께 거래된 날만, 일간 로그 수익률의 표본 공분산 → 상관 행렬·연 변동성(×√252)·기간 수익률·평균 상관·가장 닮은/따로 노는 짝.
      비중별(같은 비중·내 계좌 비중·직접·최소 분산) 바구니 변동성·종목 변동성 평균·분산 비율·위험 기여도(wᵢ(Σw)ᵢ/wᵀΣw).
      최소 분산 = 공매도 없이 한 종목 최대 cap 아래 wᵀΣw 최소(FISTA 투영 경사 하강 + 상한 있는 단체 투영). '추천 아님' 문구 고정(portfolio.NOT_ADVICE)
      correlation_pair: 굴러가는 20/60/120일 상관 + 처음=100 가격. 국내·미국 섞이면 시차 때문에 상관이 낮게 나온다고 표시
      공유 지수 빼고 보기(v22, 병철 요청 2026-10-11 '지수가 오르면 다 같이 오르니 그 몫을 빼야 유의미'): adjust = raw | excess(r − 지수) | beta(r − α − β·지수, 기본).
      지수(portfolio.shared_benchmark, bench=auto): 미국 종목이 모두 나스닥 100(fin_universe.indexes NDX100) → QQQ, 아니면 SPY(밖 종목이 있어도 가장 넓은 시장),
      국내 → 069500(KODEX 200, 코스피 200 대신), 섞이면 종목마다 자기 나라 지수. 모두 같은 GICS 섹터면 섹터 ETF 힌트(GICS_ETF). bench 에 ETF 티커를 주면 모두 그것.
      ETF 일봉도 ensure_ohlc(토스). 상관 행렬만 조정 수익률, 비중·바구니 변동성은 늘 원래 수익률. 결과에 matrix_raw·avg_corr_raw·beta·r2(%)·idio_vol(고유 변동성)·
      pairs_market(지수를 빼자 상관이 가장 많이 준 짝 = 시장 탓). pair 는 bench='A지수,B지수'로 표와 같은 기준, beta 모드 누적 그래프는 r − β·m(α 남김, 상관은 같음).
      화면 [원래 수익률|지수 빼기|베타 보정] + 기준 지수 고르기(GET /corr/bench), 칸에 '원래 0.xx' 작게. localStorage corr:adjust·corr:bench. MCP price_correlation 에 adjust·bench
    - API /index-candles · /candles · /portfolio(refresh=auto|now|no) · PUT /portfolio/manual · /corr · /corr/pair · /corr/pool · POST·DELETE /corr/extra · PUT /corr/baskets.
      scheduler: part indices = 지수 종가 + 지수 캔들 + 계좌(portfolio.refresh_market), candles = 캔들·계좌만(하루 한 번 all 뒤에도)
  - 시장 지표 띠(v23, 병철 요청 2026-10-11, markets.py · 화면 static/fin_markets.js·fin_markets.css): 금융 탭 맨 위 '지수 · 원자재 · 환율 · 금리' 칸 → 누르면 아래 큰 차트(fin_portfolio CandleBox, 심볼 'M:아이디')
    병철은 '토스증권 API 로 지수·원자재·환율·미국채 일봉을 받으면 된다'고 했으나, 2026-10 공식 문서상 토스 시장 지표 일봉(/api/v1/market-indicators/{심볼}/candles)은
    8개 심볼(KOSPI·KOSDAQ·KR_BOND_* 국고채)뿐이고 해외 지수·원자재·미국채는 없음, 환율은 /exchange-rate 현재값만. 그래서 항목마다 출처를 앞에서부터:
    toss_ind(토스 진짜 지표, 하루 한 번 후보 심볼 47개를 실제로 물어봄 — markets.toss_catalog, fin_settings toss_ind_catalog. 토스가 열면 자동 전환)
    → etf(따라가는 ETF 토스 일봉, '대신' 표시 — GLD·SLV·USO·UNG·CPER·SPY·ONEQ·QQQ·DIA·IWM·SOXX) → fred(일별 값만 → 선 + 이동평균, 화면 line=true).
    항목 MARKETS(config finance.json "markets" 로 바꿀 수 있음): 지수 9(코스피·코스닥·S&P·나스닥 종합·나스닥 100·다우·러셀·반도체·VIX) · 원자재 7 · 환율 4(원/달러 DEXKOUS·달러 지수 DTWEXBGS·엔·위안) ·
    금리 7(미국채 3개월·2·10·30년 DGS*, 10년−2년 T10Y2Y, 국고채 3·10년 토스). 금리는 변화를 bp 로. 저장 fin_ohlc 키 'TI:심볼'·'FRED:아이디'·ETF 티커(공용), fin_settings 'ohlc:키'.
    3시간마다 scheduler part indices(markets.refresh_market_all = 지수 종가·캔들·계좌 + 시장 지표). API GET /markets · /markets/candles?id&tf&n · POST /markets/refresh?probe. MCP market_indicators(읽기만)
  - ① 바구니 실험실 + 화면 배치(v25, 병철 요청 2026-10-11 '상관계수 실험실에서 파생 — 바구니 종목 비중을 능동적으로 조절, 기준 지수 S&P 500, 3·6·9·12·24개월 상회/하회, ⑦을 ①에 통합, 레퍼런스처럼 왼쪽 목록'):
    금융 하위 화면 목록 = 레퍼런스와 같은 .rlayout/.rside 왼쪽 세로 목록(①~⑥, ⑦ 없음 — 자동 구성 패널들은 ① #fv-portfolio 안 '자동 구성' 아래로, finance.js 가 ① 을 열 때 finoptim 도 보냄).
    실험실(fin_portfolio.js lab): 왼쪽 .bpool = 찾기 칸 + 내 계좌·관심 기업·직접 넣은·저장한 바구니·S&P 500 섹터별(/corr/pool sp500 = optimizer.universe) — 끌어서/눌러서 바구니로.
    바구니 줄마다 비중 막대(0~100, 0.5)·숫자·−/+(1%p)·위험 기여. 한 종목을 바꾸면 나머지가 지금 비율대로 늘거나 줄어 합 100 (setW). 비중 한 번에: 같은 비중 / 최소 분산(/corr sets.minvar, 한 종목 최대) / 내 계좌 비중.
    localStorage corr:w(%, 종목별) · corr:range · corr:showstocks · corr:poolopen (옛 corr:custom·corr:wmode 는 처음 한 번 이어 씀). 줄 위에 놓기 = 그 종목과 바꾸기(비중 이어받음), 아래 점선 칸 = 더하기.
    가격: GET /basket/prices?symbols=&months=24 (portfolio.basket_prices — 종목 + SPY 종가를 SPY 거래일에 맞춤, 빈 날 앞 값 5일까지) 를 바구니가 바뀔 때만 한 번 받고,
    비중이 바뀌면 화면에서 바로: 기간 첫날(달력으로 N개월 전 이후 첫 거래일)에 비중대로 사서 그대로 들고 간 값 vs SPY(처음 = 100) 선 그래프, 기간별 표(수익·차이 상회/하회·최대 낙폭 덜/더 빠짐·변동성),
    최근 252거래일 로그 수익률 공분산으로 바구니 변동성·분산 비율·위험 기여. 기준 지수는 늘 S&P 500(BASKET_BENCH = SPY) — 상관 표의 '뺄 지수'(c-bench)와 따로. 상관 표(/corr)는 바구니·기간·보는 방식·한 종목 최대가 바뀔 때만.
    저장한 바구니는 weights(%) 까지. 자동 구성 결과 [바구니에 담기] = window.finLab.load(큰 비중 20종목, 비중).
    고친 것(v25 '직접 조건 맞출 때 업데이트가 안 됨'): ⑦ 막대·스위치·성향을 바꿔도 [구성하기]를 다시 눌러야만 바뀌던 것 → 0.9초 뒤 자동 계산(autoRun) / 직접 맞춘 조건이 결과에 '중간'으로 적히던 것 → '직접'(optimizer._params) /
    직접 정하기 숫자가 칸을 벗어나야 반영되던 것 → input 때마다 / 바구니에서 빠진 종목의 짝 그래프가 열려 있던 것 → 닫음.
  - ① 바구니 실험실 v27(병철 요청 2026-10-11 '계좌 총액을 적고 그 안에서 종목 선택, 비중은 주식 수로, 주식 수 · 금액 · 비율 순, 머신러닝 부분 제거'):
    계좌 총액(#c-acct, 원/달러 — localStorage corr:total·corr:cur) 안에서 종목마다 주식 수(corr:sh, −/+ 한 주 · 숫자 칸, '미국 주식 소수점' 켜면 0.01주).
    줄 = 종목·1주 값(최근 종가, 미국은 × USDKRW — /basket/prices 의 fx·currency) | 주식 수 | 금액 | 비율(총액 대비) | 위험 기여, 맨 아래 현금 = 총액 − 담은 금액(음수면 빨강 경고, + 는 남은 현금으로 못 사면 꺼짐).
    한 번에: 같은 금액으로 채우기 / 최소 분산으로 채우기(/corr sets.minvar) = allocate(목표 비중 → 내림 → 남은 돈으로 목표보다 가장 모자란 종목에 한 주씩) / 내 계좌 수량 그대로 / 모두 0주.
    성과 그래프·기간표는 금액 비율로 그대로 들고 간 값, '남은 현금도 계좌 수익에 넣기'(corr:cashin, 기본 켬)면 현금 0% 를 섞은 계좌 전체. 새로 담은 종목 = 남은 현금 안에서 총액/n, 줄 위에 놓아 바꾼 종목 = 앞 종목 금액을 이어받음.
    저장한 바구니 = weights(%) + shares + total + cur (v25 비중만 있는 바구니는 지금 총액 안에서 주식 수로 나눔). [내 계좌 종목 모두] = 보유 수량 그대로 + 총액 = 평가금액.
    '자동 구성'(옛 ⑦) 화면은 v27 에서 뺌(병철: 머신러닝 부분은 불필요 — fin_optim.js·fin_optim.css 는 index.html 에서 안 읽음, optimizer.py·/optimizer API·scheduler optuni 는 남김 — S&P 500 일봉 이어 받기용).
    ML 실험(워크포워드, 2026-10-11 Cowork 세션)은 앱에 넣지 않았고 노트북 사본 data/ml_export 도 지움.
  - 대화창 자동 허락(v27, 병철 '로컬에서 돌리는 기업분석 요청에서 계속 내 허락을 받게 되는데 자동화'): app/modules/chat/autoallow.py · data/chat_autoallow.json.
    종류 edit(C:\orchestra 안 파일 고치기) · bash(명령) · read(밖 파일 읽기), 대화마다 + 새 대화 기본값. 대화창 머리 아래 #ch-auto 칸, 허락 카드 [허락 + 이 대화에서 계속](POST /approvals/{id} always).
    켜도 묻는 것 = DANGER_CMD(지우기·git push/reset/commit/clean·설치·프로세스 끄기·레지스트리 등) · orchestra.db 를 mode=ro 없이 여는 명령 · record_my_decision · 다른 MCP. 막는 것(engine.policy deny)은 그대로.
    자동으로 허락한 것도 chat_approvals 에 state '허락' + reason '자동 허락 — …'(표의 state CHECK 때문) — 대화 칸에 건수. 노트북 Claude 의 도구 결과(~/.claude/projects/*/tool-results)·임시 폴더 읽기는 늘 묻지 않음.
  - 답하다 끊길 때 다른 모델이 이어 답하기(v28, 병철 요청 2026-10-11 'Jev 혹은 OpenRouter 가 답하는 중에 토큰을 소진해 답을 못할 때, 그 기억을 넘겨받은 채로 다른 모델이'):
    providers.switch_reason 이 잔액·키 한도 소진(402·credits·key limit → CREDIT_OUT, 6시간 쉼) · 대화가 너무 김(400/413 context → CONTEXT_OUT, 더 길게 읽는 모델만 후보 — autoroute.failover)도 바꿈.
    ai_engine._run: 끊기면 지금까지 쓴 글(partial 6000자) · 쓴 도구와 결과(최근 10개, 결과 1500자) · 이미 한 쓰기(writes)를 make_handoff 로 묶어 _switch → dispatch.start_failover(…, handoff).
    다음 모델은 마지막 사용자 말 뒤에 handoff_text('앞 모델이 여기까지 … 같은 도구를 다시 부르지 말고 이어서')를 받음. 쓰기를 이미 했어도 넘김(예전엔 writes==0 일 때만).
    finish=length(답 길이 한도)면 같은 모델이 '이어 쓰세요'로 2번까지 이어 씀. Claude(engine.py): max_turns 에 걸리면 같은 세션 resume 로 CONT_TEXT 2번까지,
    구독 사용량 한도면 이번 run 의 메시지로 handoff 를 만들어 OpenRouter/무료 모델로(after_fail). 넘긴 기억은 메시지 meta.failover.handoff 에 남음.
  - 심층 분석 다 쓰면 바로 알림(v28, 병철 '기업심층분석이 완료된 후 웹사이트에 저장하는 작업이 완료 직후 바로'): dossier.finish_version → announce_finished:
    그 종목을 적은 열린 우편함 요청(대기·처리 중)의 대화에 'cowork' 메시지(금융 ⑤ 링크 + 한눈에 요약 + 아직 쓰는 중인 종목). 요청한 종목이 다 끝나면 answer_mailbox 를 '(자동) …'으로
    바로 답함(Cowork 가 나중에 자기 답으로 덮어쓸 수 있게 store.answer_mailbox 는 '(자동)' 답만 바꿔 쓰기 허용).
  - LLM 가격(v27 점검 2026-10-11): OpenRouter 100만 토큰당 = pricing × 1e6 (실제 값과 대조해 맞음), 답 비용 = usage.cost(실제), Claude 구독 run 의 total_cost_usd 는 API 환산값이라 화면·합계에 안 씀(auth=api 일 때만).
    고친 것: 1달러 아래 가격이 소수 둘째 자리에서 잘리던 것($0.042 → 0.04) → 유효숫자, 0 = '무료' / 목록을 새로 받을 때 '내 모델' 가격도 새로(refresh_prices) / Jev(대화 자동 고르기 · 에세이 분류) 비용을 이번 달 합계·한도에 넣음.
  - 자동 구성 = 옛 ⑦ 포트폴리오 구성기(v24 — v25 부터 ① 안, 병철 요청 2026-10-11 '포트폴리오 이론으로 적당한 변동성·하방·상단 수익률', optimizer.py · 화면 static/fin_optim.js·fin_optim.css):
    병철이 정한 틀 — 고를 곳 = S&P 500 편입 종목(fin_universe indexes S&P500, 위키 BRK-B → 토스 BRK.B) + SPY + 국채 ETF BIL·SHY·IEF·TLT 까지만.
    하방 = 바구니 CVaR 95%(가장 나쁜 5% 날 평균 손실) ≤ SPY CVaR × down(기본 1.0 'S&P 500 보다 더 빠지지 않게', 막대로 0.5~1.5). 상단 = 기대 수익 ≥ S&P 500 기대 + excess(기본 3%p — 병철 'S&P 500 기준 3%' 를 이렇게 해석).
    목표 = 성향 3단계(PRESETS 안정·중간·공격) + 막대 직접. 일봉 = portfolio.ensure_ohlc(5.6년, 토스 수정주가), [후보 일봉 받기] 뒤에서(처음 15~25분, optimizer.job 진행률),
    한 번 받은 뒤엔 scheduler 하루 한 번 part optuni(optimizer.nightly). 기대 수익 = 무위험(FRED:DGS3MO) + β×erp(시장 위험 프리미엄 기본 5%p) + trust(기본 0.4)×α(과거 초과 성과)
    — 처음엔 과거 평균 섞기였으나 1년 평균이 음수인 해엔 'S&P+3%' 가 국채만으로 채워지는 문제 → 시장 모형 + α 수축으로 바꿈(SPY 기대 = 무위험 + erp 로 고정).
    공분산 ×252, 대각 쪽 10% 수축. 후보 = 섹터마다 (μ−무위험)/변동성 상위 per_sector(5) + SPY·국채. 효율적 투자선 = γ 14개(10^-0.6~10^2.6) '기대 − γ/2 분산' 최대
    (FISTA 투영 경사 상승: 주식 상한 max_w, SPY·국채 fund_max 60%, 섹터 sector_max·국채 min_bond 는 매번 _repair 로 맞춤 — 정확한 투영은 아님) + 하방 경계 근처 5번 이분.
    고르기: 하방 한도 안 & 목표 넘음 → 변동성 최소(목표 달성) / 하방 안에서 기대 최대(상단 목표 미달) / 가장 덜 빠지는 점(하방 한도 초과). 0.5% 미만 비중은 빼고 다시 맞춤.
    결과 = 카드(기대·변동성·CVaR·최대 낙폭·하락/상승 포착률·기간 실제 수익 vs SPY), 효율적 투자선 점그림, 계산 기간 누적선, 섹터 띠, 비중표(μ·과거 연 수익·α·β·변동성·위험 기여), fin_settings opt_last.
    워크포워드 백테스트(뒤에서): 63거래일마다 그때까지의 lookback 만으로 다시 정하고 그대로 들고 감(값 따라 비중 흐름), 1~3년, fin_settings opt_backtest.
    고정 문구 optimizer.NOT_ADVICE(추천 아님·생존 편향·거래 비용 없음). [상관 실험실 바구니로 저장] = corr_baskets 에 큰 비중 20개 + weights.
    API GET /optimizer · POST /optimizer/data · POST /optimizer/run(OptParams) · POST /optimizer/backtest {params, years}. 계좌 정보는 쓰지 않음, MCP 도구 없음
    v24.1(병철 2026-10-11 '지수펀드 포함/미포함 선택, 목표는 지수보다 덜 빠지고 더 버는 포트폴리오'): include_index(기본 켬, 끄면 SPY 를 후보에서만 뺌 — 비교 기준·rm 은 그대로 SPY),
    mdd_check(기본 켬 — 하방 한도에 최대 낙폭 ≤ SPY 낙폭 × down 도), pick safe(목표 넘는 것 중 변동성 최소)/max(하방 안 & 목표 넘는 것 중 기대 최대). 세 값은 성향을 바꿔도 유지.
    결과 goal {less_drop(CVaR·MDD 둘 다 ≤ SPY), more_earn(기대 ≥ SPY+excess), beat_index_hist} → 화면 배지. 백테스트 goal {less_drop, more_earn(누적), win_ret·win_drop(63일 구간 승률 %), win_down_months(지수 내린 구간에서 나았던 %)}
    + 구간마다 seg_ret·seg_spy·seg_mdd·seg_mdd_spy. 일봉 있는 주식 < MIN_STOCKS(30) 이면 계산 거부, 80% 미만이면 warning 문구.
  - 6a: 변환(yoy 등) → ADF 단위근(-2.86) → 교차상관 ±12개월 → 네 관문 판정 → 그랜저(참고용). 6c 혁신 강도는 '대리지표일 뿐' 경고 고정
    네 관문(2026-09 병철 요청으로 보수적으로): ① 자기상관 보정 — 유효 표본 수(Pyper·Peterman 1998) + t 분포 + 본페로니(25개 시차)
    ② 사전 백색화 — A 에 AR(1~4, AIC) 맞춰 A·B 둘 다 걸러낸 뒤 같은 방향·기준 넘음(시차 ±1 허용) ③ 앞·뒤 절반 같은 방향·절반 이상 크기 ④ |r|≥0.3
    판정 verdict: 넷 다 = 뚜렷함(significant), 2~3개 + ①·② 중 하나 = 약함, 나머지 = 우연일 수 있음. 가짜 자료 시험: 서로 무관한 AR(0.98) 60쌍 → 뚜렷함 0, 약함 1
    그랜저는 두 지표가 ADF 통과했을 때만, p<0.01 (analysis.GRANGER_ALPHA). t 임계값은 lru_cache
    변환은 A·B 따로(mode, mode_b). auto = 단위가 %·%p 면 원래 값, 아니면 전년 대비 % (analysis.suggest_mode). 차트는 기본 좌우 두 축(실제 값, chart.a_raw/b_raw), 0~1 눌러 담기·B 축 뒤집기 선택
  - 관계(fin_edges, v13 에서 다시 만듦): 종류 공급·경쟁·파트너·합작·투자 + item(무엇을, 필수).
    화살표 = 물건·돈이 흐르는 쪽: 공급 = src 가 dst 에 item 을 판다 (MU→NVDA 'HBM 메모리'), 투자 = src 가 dst 주식을 산다(워런트 포함).
    경쟁·파트너·합작은 방향 없음(중복 검사도 양방향). 옛 규칙('src 에게 dst 가 무엇인가')의 '공급'은 v13 이관 때 두 끝을 바꿨고 '고객'은 '공급'이 됨
    같은 두 회사가 여러 줄 가능(엔비디아→메타 GPU 공급 + 메타 자체 칩 MTIA 와 경쟁). store.company_relations(t) = 상대마다 역할(고객·공급사·경쟁사·제휴·투자)
    회사 한국어 이름: fin_names(v13) → store.KNOWN_NAMES → fin_companies.name → 티커. 문장: store.edge_sentence ('마이크론 → 엔비디아 · 공급 : HBM')
    관계는 항상 '후보'로 생김. 채택·기각은 store.decide_edge() 하나뿐, 화면 버튼에서만, 근거 필수 → byeong 결정 note.
    Claude 는 후보의 설명(item·why·note·출처·위치·시점·신뢰도)만 update_edge_candidate 로 고칠 수 있음(두 회사·종류·상태는 못 바꿈).
    이미 채택·기각된 관계는 비어 있는 item·why 만 채울 수 있음(결정·병철이 본 내용은 그대로). 화면 PATCH(by=byeong)는 상태와 상관없이 설명 수정
    why(v14): 왜 이 관계인가 — 쉬운 말 한두 문장(공급: 왜 이 회사에서 사나, 경쟁: 어디서 왜 부딪히나, 제휴·투자: 왜 손잡나). MCP 에선 필수(10자 이상).
    fin_pairs(v14, a<b): 두 회사 사이 관계 전체를 한두 문장으로(예: 메타 ↔ 엔비디아 '지금은 고객, 일부는 대체자'). set_pair_summary, 없으면 why 를 이어 붙인 자동 요약.
    store.relation_pairs: 두 회사 선을 하나로 묶음(kinds, flow ab/ba/both, mixed=종류 둘 이상). relation_explanations(center, only_mixed) → 화면 맨 아래 '관계 설명'
    '공시'는 출처 링크 필수. 가장 강한 근거는 10-K 고객 집중도(매출 10% 이상)·공급사·경쟁 문단
    범위(v15, fin_universe, 병철 요청 2026-09): 관계도는 S&P 500·나스닥 100 회사끼리만. 위키백과 S&P 500 표(이름·GICS 섹터·세부 업종·CIK) +
    나스닥 100(위키 표 없으면 QQQ 보유 종목) → collect._save_universe (30일마다, 목록이 비면 바로). 같은 회사 다른 주식은 CIK 로 묶어 긴 티커(GOOGL·FOXA·NWSA)
    나스닥 100 에만 있는 회사의 섹터는 collect.EXTRA_SECTORS (없으면 '업종 모름'). store.norm_ticker(GOOG→GOOGL), store.universe(), research_coverage()
    Claude 의 add_edge_candidate 는 두 끝이 범위 안일 때만 받음(병철이 화면에서 올리는 것은 제한 없음). 범위 목록이 비어 있으면 거르지 않음
    graph/relation_explanations: scope=in(기본, 범위 밖 회사가 낀 관계 숨김)/all, sector(한국어 GICS 섹터, 한쪽 끝이라도), 전체 보기는 관계 많은 150곳까지
    관계 탐구(v12, fin_edge_research): Claude 정기 작업 '기업 관계 탐구 (매일 아침)'. edge_research_plan(8) 이 같은 세부 업종끼리 묶어 줌 —
    안 본 관심 기업이 든 업종 → 안 본 회사가 많은 업종 → 같은 섹터 다른 업종으로 채움, 다 봤으면 오래전에 본 순. cluster(섹터·업종·peers)·coverage(진행률)
    10-K 고객·공급·경쟁 문단, Bigdata.com, 웹 검색을 보고 add_edge_candidate(why 포함) → set_pair_summary(여러 겹이면) → log_edge_research.
    edge_research_plan 의 missing_item·missing_why 도 채움. 규칙은 store.EDGE_RULES. 화면: 범위·섹터 고르기, 탐구 기록 위 진행률 막대
    그래프: 두 회사 = 선 하나(여러 겹은 굵은 검은 선 '공급+경쟁', 양쪽 흐름이면 양쪽 화살표, 투자는 마름모, 추정은 점선). 선을 누르면 작은 카드(요약·관계마다 왜),
    좁은 화면은 그래프 아래에 펼침. 카드의 링크 → 맨 아래 '관계 설명'(data-fold edge-explain, 여러 겹 먼저, 모두 펼치기·접기, 8쌍 넘으면 fold.js 로 접힘)
    중심을 고르고 1단계면 중심과 직접 이어진 선만 그림(별 모양), 2단계부터 이웃끼리도
    고른 회사만 펼쳐 보기(v22, 병철 요청 2026-10-11, 화면 static/fin_graph.js): 전체 관계도는 <details id=e-fullwrap> 에 접어 둠(열 때만 그림).
    왼쪽 회사 모음(GET /graph/pool = store.focus_pool: 심층 분석 → 관심 기업 → 유의미한 관계 많은 순)을 오른쪽 큰 칸에 끌어 놓으면(누르기도 됨, 최대 6, localStorage graph:centers)
    GET /graph/focus(store.focus_graph, scope 기본 all): 고른 회사와 직접 이어진 관계만, 유의미 = 채택 또는 공시 근거 또는 고른 회사끼리(약한 관계도 켜면 후보·추정까지),
    점수(채택4·공시3·여러 겹2·관심1·왜1·줄 수) 순 회사마다 per_center(12)곳. 이웃마다 중심에서 본 역할 → side: 공급사 left · 고객 right · 경쟁사 bottom · 제휴·합작·투자 top.
    한 회사 = 역할 자리 preset 을 가운데 한 점에서 펼치는 애니메이션 + 자리 이름, 여러 회사 = 가로 한 줄 + 둘 이상과 얽힌 회사는 그 사이 세로줄(shared).
    회사를 누르면 그 회사도 펼침, 선 = 관계 카드, 아래 역할별 목록. 맨 아래 '관계 설명'도 고른 회사들을 따름(relations-explain center 쉼표 여러 개). finUI.showGraph = 여기에 펼침
  - 기업 심층 분석(v16, dossier.py, 화면 static/fin_dossier.js '⑤ 기업 심층 분석'): 병철 요청 2026-09. 병철이 채팅에서 '○○ 심층 분석해줘'라고 할 때만
    (Claude 가 스스로 고르지 않음), 미국 공시 기업만(10-Q 분기 숫자 없으면 거절). 시간이 걸려도 철저히.
    fin_dossiers(ticker, status 분석 중/멈춤, note=요청 때 관심사, peers=동종 회사 JSON) · fin_dossier_versions(판: n, trigger 요청/실적/다시,
    state 작성 중/완성, as_of_period·as_of_end=기준 분기, summary=한눈에 요약, changes=지난 판과 달라진 것, facts=그때 숫자 스냅숏 JSON) ·
    fin_dossier_sections(판마다 9칸: business 사업 구조·매출 구성 / financials 재무제표 흐름 / industry 업종 특성 / moat 기술적 해자 /
    relations 다른 기업과의 관계 / management 경영진·자본 배분 / analysts 애널리스트 보고서 / risks 리스크와 반대 논리 / valuation 밸류에이션·체크포인트,
    body 마크다운, delta, sources JSON, carried=지난 판에서 그대로 가져옴)
    흐름: add_dossier → dossier_facts(숫자·컨센서스·관계·견해·지난 판·칸 안내·규칙) → start_dossier_version → save_dossier_section ×9(150자 이상)
    → finish_dossier_version(요약, 2판부터 changes 필수). 요청·다시 판은 9칸 모두 새로, 실적 판은 dossier.MUST_ON_REPORT(재무·애널리스트·리스크·밸류에이션) 새로.
    숫자는 dossier.py 가 계산: financials(분기 흐름·YoY·마진·비용 비율·현금 전환·재고일수·매출채권 회수일수·순현금, TTM, 회계연도, signals=설명이 필요한 변화),
    valuation(시가총액=최근 종가×표지 발행 주식 수(없으면 희석 주식 수), PER·선행 PER(다음 FY EPS 컨센서스)·PSR·EV/EBITDA·FCF 수익률,
    과거 분기 말 PER·PSR — 그때 주가 × 그때 주식 수(분할 전 주가와 짝), 동종 회사 최대 6곳). 주가 = fin_daily 'PX:티커'(토스 일봉 3년, 4일 넘으면 새로)
    SEC 새 지표(v16 collect.METRIC_TAGS): sga·sbc·da·buyback·dividends(흐름), cash·st_invest·debt·equity·receivables(잔액, INSTANT),
    shares_out(dei EntityCommonStockSharesOutstanding, 표지 날짜 기준, 여러 종류 주식은 합산). 없으면 dossier.ensure_company 가 바로 받음
    관계 예외: 한쪽이 심층 분석 회사면 Claude 도 범위 밖 회사(TSMC 등)와의 관계를 올릴 수 있음(store.dossier_tickers). 전체 관계도(scope=in)는 그대로,
    ⑤ 화면의 관계 칸은 그 회사 중심 scope=all(작은 별 그래프 + 설명 목록), [④ 관계 그래프에서 보기] = window.finUI.showGraph
    실적 뒤 자동 갱신: 심층 분석 회사는 fin_companies 에 들어가 매일 SEC 로 새로 받음 → dossier_plan 의 due(새 분기 숫자가 지난 판 기준 분기보다 뒤,
    작성 중인 판, 완성 판 없음, 120일 넘음) → Claude 정기 작업 'orchestra 심층 분석 갱신 (실적 뒤)'. 화면에서 멈춤이면 건너뜀
    화면: 목록 카드 → 판 고르기 · 한눈에 요약 · 달라진 것 · 칸 바로 가기 · 숫자(그래프 4개·TTM 표·회계연도 표) · 밸류에이션 표·PER 추이 ·
    동종 회사 바꾸기 · 관계 · 9칸(접기). 등록·글쓰기는 채팅(MCP)으로만, 화면은 멈춤·동종 회사·지우기(두 번 누름)
    API GET /dossiers, GET/PATCH/DELETE /dossiers/{t}. MCP add_dossier, set_dossier, list_dossiers, dossier_plan, dossier_facts,
    start_dossier_version, save_dossier_section, finish_dossier_version, get_dossier. 사라·팔라 판단은 쓰지 않음(dossier.RULES)
    미루기 금지(v29.4, 병철 2026-10-12 '다음 판 같은 소리 하지 말고 매번 다 채워'): dossier.DEFER_WORDS('다음 판'·'확인하지 못'·'채울 것' 등)가
    든 칸은 save_section 이 거절. 출처가 막히면 다른 출처로 끝까지, 회사가 공시하지 않으면 '공시하지 않음'과 이유.
    고친 버그(v29.4, SPCX): ① 주식 종류(A·B주)를 '종류 축'으로만 적은 회사는 companyfacts 에 표지 발행 주식 수(dei)가 없어 2분기 가중평균
    58.6억 주로 시가총액이 절반 아래(9,533억)로 나옴 → collect.cover_shares 가 최근 10-Q·10-K 본문(inline XBRL)의
    dei:EntityCommonStockSharesOutstanding 을 종류마다 더함(parse_cover_shares, 최근 2건, 이미 있으면 안 받음), METRICS_V 27 로 올려 한 번씩 다시 받음
    ② 1년치(TTM)가 없으면 EV 가 시가총액과 같던 것 → 최근 분기 말 잔액으로 ③ TTM 없을 때 valuation.run_rate(최근 분기 × 4: PSR·EV/EBITDA, 화면에 '연환산' 줄)
    ④ 실적 표에 지난해 분기가 없으면 같은 서류의 비교 기간 값으로 YoY(yoy_from) ⑤ ETF 자료의 이름 'n/a' 는 이름으로 안 씀(store.company_names·_save_universe)
    ⑥ 새로 등록한 회사는 연간 컨센서스가 없어 선행 PER 이 비던 것 → dossier.ensure_consensus(facts 때, 없으면 Alpha Vantage 최대 3번, 같은 날 두 번 안 부름)
  - 혁신 가중치 변경도 화면에서만, 근거 필수 → byeong 결정 note
  - MCP: finance_status, refresh_finance, list_finance_series, macro_lead_lag(_table), company_quarters, company_reports, verify_company, add_finance_company,
    add_guidance, sector_strength, add_edge_candidate(항상 후보, why 필수), update_edge_candidate, set_pair_summary, company_relations, list_edges,
    edge_research_plan, log_edge_research, add_market_view, list_market_views, us_index_quotes, 심층 분석 9개(위),
    price_candles·price_correlation(v20, 읽기만 — 계좌 비중은 빼고 돌려줌).
    결정·가중치 도구는 MCP에 만들지 않는다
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
- reference 화면 배치(병철 요청 2026-10-11): 왼쪽 목록(nav#r-views.rside, 무리: 영어 에세이 공장 = 영어 에세이·초고·문체 장부 / 인스타그램(Meta) = 게시물·내용 연결 /
  카드뉴스 = 영화 게시물(v30)·이미지 모음(v28) / 자료 = 유튜브 요약(v29) / 엮기 = 주제 색인·저장한 조합·주제 지도 / 기록 = 판단 사슬) + 오른쪽 화면(.rmain). 처음 들어오면 '영어 에세이'(reference.js view 기본값).
- 이미지 모음(v28, 병철 요청 2026-10-11 '인스타그램·카드뉴스에 자주 쓰는 배경 이미지, 글 주제·내용과 맞아떨어지는 이미지를 모으는 파이프라인'):
  app/modules/reference/images.py · 표 ref_images(스스로 만듦) · 미리보기 data/ref_images/(640px) · 채택한 원본 data/ref_images/picked/ · 화면 static/ref_images.js(#r-images).
  순서: 주제(주제 색인 ref_themes 또는 직접 적은 글) → free_llm.ask_json 이 영어 검색어 3개(배경이면 BG_STYLES 같은 단순한 배경 모양) → 찾기 Openverse(키 없음,
  license_type=commercial,modification 만) + Pexels(PEXELS_API_KEY)·Unsplash(UNSPLASH_ACCESS_KEY)·Pixabay(PIXABAY_API_KEY) 는 .env 에 키가 있을 때만 → 미리보기 받기 →
  Gemini(무료 통로, 그림을 봄)가 6장씩 한 번에 0~10점 + 이유 + 글자 얹을 빈 자리(그림에 글자·로고 있으면 4점 이하, 429 면 25초 쉬고 한 번 더) → 후보/채택/버림.
  인스타그램·페이스북 게시물 그림은 긁지 않는다. CC BY 류는 attribution(저작자 표시 문구)을 게시할 때 함께.
  API /api/references/images(목록) · POST images/collect(뒤에서, 409=도는 중) · GET images/job · PATCH images/{id} {state} · POST images/{id}/judge · GET images/{id}/thumb|original
  ('/{ref_id}' 보다 먼저 등록해야 함). 하루 한 번: essay_scheduler.run_day 마지막 단계 '이미지' = images.daily(이미지가 적은 주제 2개 × 내용·배경).
  v29(병철 2026-10-12 '인스타그램의 디자인 모음 및 가져오기는 메타가 활용 불가능하니 지워도 될 듯'): '디자인 모음 · 가져오기' 화면(#r-design·#r-import·#r-drop, 이미지 올리기·Ctrl+V)을 화면에서 뺌.
  서버 API(/import·/fetch·/inbox·/design-groups·/watcher)·inbox 자동 가져오기·MCP 도구는 그대로(지운 화면은 커밋 a23f7f9 의 index.html·reference.js).
  '읽어 줘 대기열'(#r-readq)은 영어 에세이 화면 위 칸(#r-readqp)으로 옮김. 찾기·거르기·수집 묶음(#r-filter)·주제 조합(#r-combo)은 '게시물' 화면에만. 좁은 화면은 왼쪽 목록이 위 가로줄로
  v29.5(병철 2026-10-12 '이미지가 겹치는 게 너무 잦다 — 이전 이미지를 뺀 나머지만'): 원인 = 겹침 거르기가 같은 주제·용도 안에서만, 검색은 늘 첫 쪽,
  LLM 이 쉬면 모든 주제가 같은 기본 배경 검색어 → 68장 중 서로 다른 그림 16장. 이제 ① 이미 모은 그림은 주제·용도·상태(버림 포함) 상관없이 다시 안 받음
  (출처 번호 · 미리보기 sha256 · dHash 64비트 해밍 ≤ 6 = 다른 곳·크기로 올라온 같은 사진, ref_images.phash 칸 — Pillow 필요, requirements 에 pillow)
  ② 새 그림이 모자라면 MAX_PAGES(5)쪽까지 넘김 ③ make_queries 가 그 주제에 쓴 검색어를 LLM 에 알려 다른 각도를 받고, LLM 이 없으면 덜 쓴 배경 모양 + 주제에 묶인 글의 영어 낱말
  v29.5.1: 한 번 모으기가 6분 넘게 걸려(미리보기를 한 장씩 받음) '안 돈다'고 보였음 → 미리보기 6개씩 동시에 받기, 찾기 시간 SEARCH_BUDGET_S(150초) 상한,
  collect(progress=…) 가 단계(① 검색어 ② n쪽 찾는 중·새 그림 k/24 ③ Gemini 보는 중)를 _IMG_JOB.stage 로 → 화면에 표시
  ④ 처음 열 때(_conn 첫 호출) 예전 중복은 채택한 것·처음 것만 남기고 후보는 '버림'(fit_reason '중복 — #id 와 같은 그림'). collect 결과에 skipped_seen·pages
- 단상(v29.5, 병철 요청 2026-10-12 '내가 따로 쓴 단상들을 저장하고, 그 문체를 학습해서 초안'): app/modules/reference/musings.py · 화면 static/ref_musings.js(레퍼런스 '내 글 > 단상', #r-musings)
  표(스스로 만듦): ref_musings(title·body·written_on·tags JSON·source 직접/붙여넣기/파일·chars) · ref_musing_rules(category·rule·example·켜짐/꺼짐·created_by) · ref_musing_learns
  넣기: 한 편씩 / 여러 편 '---' 로 나눠 붙여넣기(각 편 첫 줄 '제목: …' '날짜: …') / .txt·.md·.docx 파일. 같은 본문은 거절
  문체(머신러닝 아님): ① 버릇 숫자 style.mean_metrics ② 자주 쓰는 말(단상 둘 이상에 나온 두 어절) ③ 규칙 — free_llm.ask_json 이 단상(최근부터 14,000자)을 읽고 8~14개
  (규칙 + 실제 예문). 다시 배우면 모델이 적은 켜진 규칙만 바꾸고 병철이 적거나 고친 규칙(created_by byeong)·꺼 둔 규칙은 남김. 3편 이상 + 새 단상 3편마다 저절로(뒤에서)
  초안: musings.draft(prompt, 단상|에세이, continue_ids, writer) → 영어 에세이 공장의 무료 작가(essay_writer.pick/_call, 막히면 다음) 가 DRAFT_GUIDE + style_section
  (요약·규칙·버릇 숫자·자주 쓰는 말) + 견본 단상(부탁과 2글자 조각 코사인으로 가장 닮은 것 + 최근 것, 원문) + 이어 쓸 단상을 읽고 씀 → drafts.save_claude_version(form 에세이,
  request_note '[단상 문체 · 형식] 부탁') → '초고' 화면에서 고치고 워드 저장. 단상 규칙은 essay_writer.style_block·ai_engine._style_hint 에도 들어감.
  API /api/references/musings (GET 목록 · POST · /bulk · /file · /style · /learn · /job · /draft · /rules · /{id} PATCH·DELETE) — '/{ref_id}' 보다 먼저.
  MCP musing_style(읽기만, query 주면 닮은 단상 견본). AI 는 단상을 대신 쓰거나 저장하지 않는다
- 영화 게시물(v30, 병철 요청 2026-10-14 '레퍼런스 게시물 구조 — 각각의 LLM 들도 따라야 할 규칙'): app/modules/reference/filmpost.py · 화면 static/ref_filmposts.js(레퍼런스 '카드뉴스 > 영화 게시물', #r-filmposts)
  규칙(filmpost.RULES — 한 곳에만, rules_text()로 모든 지시문에 들어감: 조사·구성 Gemini, 초고 무료 작가, AI 대화 모델 ai_engine._style_hint, Claude 대화창 engine.system_append,
  MCP filmpost_rules): ① 시작은 영화(최근 1년 안 개봉작 또는 평단이 찬사한 고전, 생각할 거리가 많은 것) ② 영화의 생각할 거리(철학적 질문·현실 비판, 근거 장면, 스포일러 표시)
  ③ 그것을 담은 고전 문학·철학 책 인용으로 연결(300자 이하, 책·저자·장/쪽·번역본, 지어내지 않음 — 불확실하면 요약+확신 '하') ④ 음악 = 배경음악이면서 생각할 거리와 맞는 국내 음악
  (가사 옮기지 않음, 실제로 있는 곡만) ⑤ 이미지 = 영화 장면·포스터·앨범 표지·책 표지(출처·크레디트, 저작물이라 게시 전 확인) ⑥ 조사 = Gemini 로 유튜브·웹 글 ⑦ 카드 순서.
  표 ref_filmposts(스스로 만듦): film_title·film_year·film_kind 최신/고전·film_why·film JSON·title·note(병철 관심)·state 후보/진행 중/완성/멈춤/채택/보관·step·tries·error·
  research JSON{videos(note_id)·articles·themes·intent·sources(구글 검색 근거)·queries}·questions·books·music(pick = 배경음악, verified·korean)·images(file = data/ref_images 사본)·
  outline·caption·hashtags·warnings(check_rules)·models·piece_id(ref_pieces 인스타)·decision_note_id.
  단계(step, advance — 서버가 10분마다 essay_scheduler._loop → kick_if_due, 화면 버튼은 kick, MCP 는 ping_server 로 서버에 알림): 조사(ask = Gemini generateContent + tools google_search,
  JSON 모드와 못 켜서 글에서 JSON 꺼냄, groundingChunks → sources. 영화 정보·평단·생각할 거리 후보·평론 글 / yt_search = 유튜브 검색 결과 페이지(키 없음, videoRenderer: 제목·채널·길이·조회수)에서
  제목에 영화 이름이 든 4~60분 해석·리뷰 영상 조회수 순, 채널 겹치지 않게 3편 → youtube store.add(분야 '레퍼런스', created_by ai:google/모델)) → 영상 기다림(최대 WAIT_MIN 90분)
  → 구성(Gemini + 검색: 생각할 거리·책 인용(300자 넘으면 자름)·국내 음악 4곡·그림 바람·카드 6~9·캡션·해시태그, 유튜브 요약 본문+레퍼런스 렌즈를 재료로)
  → 음악·이미지(check_song: 한국 iTunes Search(키 없음) 제목·가수 일치 → 앨범·연도·장르·600px 앨범 표지 + 유튜브 검색 제목 일치 → verified, korean = 가수 한글 또는 K-장르 /
  wiki_film = 위키백과 ko→en 검색 + REST summary 대표 그림(설명에 영화/film) / 예고편 = 유튜브 검색 '예고편' 5분 이하·제목에 영화 이름 → i.ytimg maxresdefault /
  book_cover = Google Books(한국어판 먼저) → Open Library. 그림은 images._save_thumb 로 640px 사본) → 초고(essay_writer 무료 작가 pick/_call, DRAFT_GUIDE + rules_text + style_block,
  카드 '---' 3개 이상·500자 이상 → drafts.save_claude_version(form 인스타, standalone=True — 에세이 없이 카드 게시물만, request_note '[영화 게시물 #id]') → 완성.
  초고 화면에서 '다시 써 줘'를 누르면 tick 이 같은 구성으로 새 판(병철 판·메모 반영). 실패 3번이면 멈춤(쉬는 중·한도는 횟수 안 셈).
  하루 한 번(run_day 마지막 '영화 게시물' = daily): 후보 < 3 이면 suggest(5)(Gemini + 검색, 최신·고전 섞어, 이미 다룬 영화 빼고), 진행 중이 없으면 후보 하나 시작. 끄기 .env ORCHESTRA_FILMPOST_AUTO=0.
  채택·보관은 화면에서만(채택 = 완성만, 병철 결정 note). AI 는 save_filmpost_part 로 칸만 고침(인용 300자 초과·확인 안 되는 음악 거절, 상태 못 바꿈).
  API /api/references/filmposts(GET 목록·규칙·job·can · POST 시작 · /suggest · /job · /tick · /{id} GET·PATCH(state·basis·note·music_pick)·DELETE · /{id}/begin · /{id}/redo {step} ·
  /{id}/image/{n}) — '/{ref_id}' 보다 먼저. MCP filmpost_rules · list_filmposts · get_filmpost · start_filmpost · save_filmpost_part (AI 대화 CORE 에 앞의 넷)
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
    읽을 곳 config/reading_sources.json (20곳, 2026-09 영화·음악·책 사이트 추가). 브라우저: 크롬 확장은 미연결, 데스크톱 앱 브라우저 창으로 읽을 수 있음(사이트마다 허용)
    정기 작업: 'orchestra 인문학 글 읽기 (매일)' → v21부터 '영어 에세이 검토'(새 주제 제안·대기열만, 직접 수집 안 함) / 'orchestra 레퍼런스 정리 (3일마다)' 는 가져오기·설명·색인·조합만(읽기 없음)
    정기 작업은 노트북 도구(orchestra-memory)를 쓰므로 반드시 '이 컴퓨터 필요'(requires_local_device)로 만든다 — 클라우드 전용이면 도구가 없음
    reading_plan: recent_readings 80개(주소 포함, 다시 읽지 않게) · readings_by_topic
  - 내용 주제 색인(themes.py): ref_themes(이름·설명·큰 주제) · ref_theme_items(게시물/글 ↔ 주제, 이유, 비중 1/0.5)
    종류(영화·철학·음악·책)=매체, 주제=무엇을 말하나. 서로 다른 종류가 3개 이상 모인 주제 = '글감'
  - 저장한 조합: ref_combos(제목·종합 설명 synthesis·글쓰기 방향 angle·상태 후보/채택/보관) · ref_combo_items(구성품 + 역할 role) · ref_combo_themes
    채택·보관은 화면 버튼에서만(채택은 byeong 결정 note). Claude 는 save_combination / describe_combination
  - 주제 지도: themes.graph → 화면 static/ref_index.js (cytoscape, 중심을 고르면 동심원). API /api/references/themes·saved-combos·map·reading
  - MCP: reading_plan, fetch_web_text, save_reading, list_themes, view_theme, set_theme, merge_themes, index_reference,
    list_unindexed_references, save_combination, describe_combination, list_saved_combinations
  - 초고와 문체 장부(v15, drafts.py·style.py, 화면 static/ref_drafts.js '초고'·'문체 장부'): 병철 요청 2026-09
    하루 한 편: 조합(글감) → 에세이·칼럼(2,000~3,000자) → 같은 내용을 인스타 게시물(카드 5~10장, 카드 사이 '---', 마지막 '캡션:')로 다시 엮음 = 글 두 편
    ref_pieces(form 에세이/인스타, 인스타는 parent_id=에세이, status 요청/초고/고치는 중/다 고침/보관, rewrite_requested) ·
    ref_piece_versions(n, author claude/byeong — 번갈아 쌓임. 병철 판은 Claude 가 정리(reviewed_at)하기 전까지 같은 줄을 고쳐 씀) ·
    ref_piece_comments(quote = 고른 부분, comment, 열림/반영/닫힘) · ref_style_rules(문체 장부: form 비면 공통, category, rule, examples, evidence, source, 켜짐/꺼짐)
    Claude 는 '요청'된 글이나 병철이 '메모대로 다시 써 줘'를 누른 글에만 새 판을 씀(고치는 중인 글을 덮지 않음). 새 판을 쓰면 열린 메모는 '반영'
    학습 = 머신러닝이 아님: style.compare 가 Claude 판과 병철 판을 문장 단위로 맞춤(같음/고침/나눔/합침/지움/보탬, 고친 문장은 어절 단위),
    치환 쌍(자주 바꾼 말), 버릇 숫자(문장 길이·끝맺음·~것이다·접속어·강조어·얼버무림·1인칭·피동 등). '고친 정도' edit_ratio 추이가 내려가면 가까워지는 것
    Claude 정기 작업 'orchestra 초고 쓰기 (매일)' → v21부터 '초고 검토': draft_plan → reviews(style_diff → add_style_rule/reinforce_style_rule → mark_style_reviewed)만.
    새 글·다시 쓰기는 무료 모델 작가(아래 '영어 에세이 공장')
    병철은 화면에서: 조합 카드 [초고 요청]/[초고 보기], 두 칸(Claude 초고 | 내가 고친 글) 나란히, 글자 골라 메모, 저장·다 고침·다시 써 줘·보관, 비교,
    문체 장부(규칙 켜기/끄기·직접 적기, 버릇 숫자, 자주 바꾼 말, 추이)
    MCP: draft_plan, get_draft, save_draft, style_profile, style_diff, add_style_rule, reinforce_style_rule, mark_style_reviewed
- problem: 사회 문제 후보 수집 → 보험가능성 1차 판정 → 채택은 사용자가 결정
  - 코드: app/modules/problem/ (store.py 로직, router.py API), 화면 static/problem.js, 테이블 problems·insurability (스키마 v3)
  - 상태 변경은 store.decide() 하나뿐이고 화면 버튼에서만 부른다. 근거 필수, 결과는 byeong의 결정 note로 남는다
  - MCP: add_problem_candidate(항상 '후보') / set_insurability / list_problems. 결정 도구는 MCP에 만들지 않는다
- insurance: 보험 상품개발 실무 단계별 학습, 요율 산출 실습

- chat: 오케스트라 안의 Claude 대화창(v17, 병철 요청 2026-09-26) — 화면 static/chat.js, v22 부터 대시보드 아래 대화창(v19 부터 여러 회사 모델, 아래 'AI 대화'), 코드 app/modules/chat/
  - 엔진(engine.py): 노트북의 Claude Code 를 Agent SDK(claude-agent-sdk, requirements.txt — 윈도우 휠에 claude.exe 가 들어 있음)로 부름.
    인증 기본 = 병철의 Claude 구독 로그인(%USERPROFILE%\.claude\.credentials.json 또는 .env CLAUDE_CODE_OAUTH_TOKEN). 구독 모드에선 ANTHROPIC_API_KEY 를
    빈 값으로 넘겨 API 요금이 나가지 않게 함. .env ORCHESTRA_CHAT_AUTH=api 면 ANTHROPIC_API_KEY(종량제). 로그인: tools\claude_login.bat
    (Anthropic 도움말 2026-06: 본인 프로젝트에서 본인 구독으로 Agent SDK 사용 가능, 남에게 제공하는 제품에 구독 로그인은 금지 — 정책 바뀌면 api 로)
  - Claude 실행 파일(v22, 2026-10-11): 윈도우 .venv 의 claude-agent-sdk 0.2.160 은 claude.exe 가 빠진 py3-none-any 판이라 대화창 Claude 가 한 번도 돌지 못했음(CLINotFoundError).
    engine.find_cli: .env ORCHESTRA_CLAUDE_CLI → SDK _bundled → PATH claude.exe → %USERPROFILE%\.local\bin\claude.exe(공식 설치) → %APPDATA%\Claude\claude-code\<판>\claude.exe
    (데스크톱 앱이 받아 둔 것, 가장 새 판) 순으로 찾아 ClaudeAgentOptions(cli_path=…)로 넘김. 없으면 tools\claude_install.bat(공식 install.ps1 → 로그인) 안내.
    status 의 cli_from 이 어디서 찾았는지 알려 줌
  - 한 번 답 = 따로 스레드(윈도우는 ProactorEventLoop) + ClaudeSDKClient. cwd=C:\orchestra, setting_sources=['project'](CLAUDE.md 읽음),
    MCP 는 orchestra-memory 를 이름 'orchestra' 로(strict), system_prompt = claude_code 프리셋 + engine.system_append(병철 소개·규칙·thread_id).
    이어 말하기 = chat_threads.session_id 로 resume (세션을 못 찾으면 새로 시작하고 알림). 답은 글자가 오는 대로(StreamEvent) DB 에 쌓고 화면이 1초마다 가져감.
    창 없는 서버가 claude.exe 를 띄울 때 까만 창이 안 뜨게 anyio.open_process 에 CREATE_NO_WINDOW 를 끼움
  - 도구 권한(engine.policy, PreToolUse 훅 + can_use_tool): 읽기·검색·웹·orchestra 도구 = 바로 / 파일 고치기·명령 실행·record_my_decision·다른 MCP =
    병철이 화면에서 [허락](chat_approvals, 15분 넘으면 하지 않음, 거절 이유는 Claude 에게 전달) / .env 등 비밀값, C:\orchestra 밖·data·.git·.venv·logs 고치기,
    환경변수 보는 명령, MCP apply_update·우편함 처리 도구 = 막음. 허락·거절은 대화에 system 줄로 남음
  - 대화창에서 고친 코드는 Claude 가 커밋하지 않음 — 화면 [업데이트 적용](POST /api/chat/apply-update → tools/apply_update.py: 커밋 → 패키지 설치 → 서버 → (선택) 앱)
  - Cowork 우편함(chat_mailbox): 오래 걸리는 조사(심층 분석·관계 탐구·커넥터가 필요한 것)는 대화창 Claude 가 MCP queue_for_cowork 로,
    또는 병철이 [Cowork 에 맡기기]로 넣음 → Cowork 정기 작업 'orchestra 대화창 우편함 (매시간)'이 mailbox_plan → claim_mailbox → 조사 → answer_mailbox
    → 같은 대화에 'Cowork 답'(role=cowork, 자료 목록)으로 달림. 3시간 넘게 '처리 중'이면 다시 차례
  - 테이블(v17): chat_threads(title, session_id, model, archived) · chat_messages(role user/assistant/tool/error/cowork/system, body, meta JSON) ·
    chat_runs(도는 중/끝/실패/멈춤, result JSON: 걸린 시간·오간 횟수·모델) · chat_approvals · chat_mailbox. 서버가 켜질 때 '도는 중'은 '실패'로 정리
  - API /api/chat: status · threads(GET/POST, PATCH 이름·모델·보관, DELETE) · threads/{id}?after= · send(to_cowork) · stop · approvals/{id} ·
    mailbox/{id}/cancel · apply-update · update-status. MCP: queue_for_cowork(대화창용), mailbox_plan·claim_mailbox·answer_mailbox(Cowork 정기 작업용)
  - Cowork 채팅과 대화·기억이 이어지지 않음. 모델 고르기: 기본/Sonnet/Opus/Haiku(대화마다)

- AI 대화 — 여러 회사 모델(v19, 병철 요청 2026-10-10): 'Claude 와 대화' 탭을 'AI 대화'로. Claude 구독 엔진 + OpenRouter(키 하나로 여러 회사)
  - 목적: 병철과 Claude 가 쌓은 orchestra DB 를 다른 회사 모델(GPT·Gemini·Grok·DeepSeek·Qwen 등)도 읽고, 자기 이름표로 더 쌓게. 한 모델 / 여럿 함께(최대 4, 같은 질문에 나란히)
  - 이름표(app/core/authors.py): who·created_by = byeong | claude | meta | 'ai:<회사>/<모델>'(OpenRouter 모델 이름 소문자, ':free' 같은 꼬리 뺌).
    v19 이관이 20개 테이블의 CHECK 를 "기존 셋 OR GLOB 'ai:*'" 로 넓힘(writable_schema — 테이블을 다시 만들지 않음, db._loosen_who_checks).
    MCP 도구는 authors.current() 로 쓴 이를 정함: 따로 뜬 MCP 서버(Cowork·데스크톱 앱) = 'claude', 대화창이 다른 모델 대신 부를 때 = authors.acting('ai:…').
    모든 쓰기 경로의 이름표 검사는 authors.valid / is_ai(Claude 든 다른 모델이든 AI 쪽 판). 판단 사슬: AI 판 = who != byeong, 고치기(amend)는 쓴 모델만.
    화면 글자는 app.js 의 window.whoLabel/whoClass(/api/chat/names — 병철이 붙인 이름), CSS .who.ai/.name.ai(금색). /api/notes 응답 who 는 str, /api/meta who_filter 에 'ai'
  - 통로(app/modules/chat/providers.py, config/ai_providers.json): OpenAI 방식 /chat/completions 스트리밍(SSE). 지금은 openrouter 하나(.env OPENROUTER_API_KEY).
    body.provider = {data_collection: deny(.env ORCHESTRA_AI_DATA_COLLECTION=allow 로 풂), require_parameters: true}, usage.include, max_tokens 8000.
    새 통로 = json 에 한 칸(base_url·key_env·vendor). 오류는 providers.friendly 가 한국어로(401 키·402 잔액·키 한도·404 조건 맞는 제공사 없음·429·5xx·문맥 초과)
  - 모델(models.py): ai_models(key '통로:회사/모델', label, company, enabled, sort, 가격 100만 토큰당 달러, context_length, tools).
    catalog = OpenRouter /models 를 data/ai_catalog_openrouter.json 에 24시간 보관, 도구(tools) 지원 모델만 넣을 수 있음. 키가 처음 생기면 featured 회사마다 최신 도구 모델 하나(Claude 는 뺌).
    비용: 답마다 chat_runs.result.cost_usd(OpenRouter usage.cost, 없으면 가격×토큰 어림 estimated). 이번 달 합이 ORCHESTRA_AI_MONTHLY_USD(기본 10)를 넘으면 새 답 시작 안 함·도중이면 멈춤.
    키 잔액 /key 를 5분 보관(키 값은 절대 내보내지 않음)
  - 도구 다리(tools.py): 같은 프로세스에서 app.mcp_server 의 MCP 도구를 그대로 부름(규칙이 Claude 와 같음: 판단 필수·후보만·결정 금지).
    모델에게는 CORE 15개 + orchestra_find_tools(찾기·인자 설명) + orchestra_call(부르기)만 보여 줌(89개 설명 전부는 7만 자라 비쌈). $ref 풀고 Optional 은 한 타입으로.
    DENY: apply_update, 우편함 처리 3개, record_my_decision, 대량 수집(instagram_collect_now·fetch_meta_links·import_*·refresh_finance), 초고·문체 장부 4개(Claude 몫).
    쓰기 도구(add_·save_·record_·propose_·set_·update_… 접두어)는 ai_writes 에 누가·무엇을·결과(성공/실패) 남김
  - 엔진(ai_engine.py): 한 모델 = 한 run(chat_runs.engine='openrouter', model=키, turn_id=병철 말 id). 스레드에서 스트리밍 → 도구 부르기 → 결과 돌려주기, 최대 14번,
    마지막 번은 tool_choice none. reasoning_details 는 다음 요청에 되돌려 줌. 지시문 = 병철 소개 + orchestra 지도 + Claude 와 같은 규칙 + 이름표·thread_id.
    앞 내용(history): 내 답 = assistant, 다른 모델·Claude·Cowork 답 = 다음 병철 말 앞 '[참고 — 다른 모델의 답: 이름]'(하나 2,000자, 병철이 고른 답 표시),
    같은 차례의 다른 모델 답은 넣지 않음, 전체 4만 자(오래된 것부터 뺌, 합치기 전에)
  - 나눠 주기(dispatch.py): send(tid, text, models, claude_model) — 검사(최대 4·켜짐·키) → participants 기억 → 병철 말 1개 → 모델마다 시작.
    Claude 구독 엔진은 자기 세션만 기억하므로 지난 Claude 답 뒤의 다른 모델·Cowork 답을 이번 말 앞에 붙여 보냄(claude_text). engine.start_claude/stop_run, engine.stop = 모두 멈춤
  - 테이블(v19): chat_runs 에 engine·model·turn_id, chat_threads.participants(JSON, 비면 None), ai_models, ai_writes, chat_picks(turn_id → '이 답이 낫다' run)
  - API /api/chat: send 에 models[], GET threads/{id} 에 runs·active·picks(순서: 도는 것 → 메시지 → run), POST runs/{id}/stop, POST turns/{id}/pick,
    GET/POST models, PATCH/DELETE models/{key:path}, GET models/catalog, POST models-refresh-prices, GET usage, GET ai-writes, GET names
  - 화면(static/chat.js): [한 모델|여럿 함께] + 모델 칩(회사 색), Claude 를 고르면 세부 모델 선택, 여럿이면 차례마다 칸을 나란히(좁은 화면은 세로) — 칸마다 도구·비용·[멈춤]·[이 답이 낫다].
    [모델 관리]: 키·잔액·이번 달 비용(모델별)·고른 횟수·내 모델(켜기·이름·빼기)·모델 찾기(회사·이름, 넣기)·다른 모델이 쓴 것. 전역 CSS 'header' 가 sticky 라 칸 머리는 div(.chcolhead)
  - 앱 전용 모델(v22, 2026-10-11): OpenRouter 가 일부 무료 모델(예: thinkingmachines/inkling-small:free)을 openrouter.ai/apps 의 에이전트 앱에서만 쓰게 막음
    (403 'only available on agentic harnesses'). 다른 앱 행세(머리말 위조)는 하지 않는다 — providers.is_app_only → APP_ONLY_MSG,
    models.block_app_only: data/ai_seeded.json 'app_only' 에 적고 내 모델에서 끔, 켜진 OpenRouter 모델이 없으면 다른 회사의 최신 무료 도구 모델 하나를 대신 넣음.
    heal_app_only(overview 때)가 예전 실패 기록도 정리. 모델 찾기에 '앱 전용 — 못 씀', add_model 거절, 영어 에세이 작가도 같은 오류면 끄고 free_catalog 에서 뺌
  - 막히면 다른 모델로(v22, 병철 요청 2026-10-11): 다른 회사 모델이 답하다 providers.switch_reason 에 걸리면(429 요청 몰림·하루 한도, 5xx 바쁨, 404 서비스 없음,
    403 거절, 앱 전용) 그 모델을 models.cool 로 쉬게 하고(15분·하루 한도 6시간·바쁨 5분·없음 1시간, 서버 메모리) ai_engine._switch →
    autoroute.failover: 후보 = 다른 무료 도구 모델(내 모델 먼저, 목록에서 채워 최대 5, 쉬는·앱 전용·이번 차례에 쓴 것·typesafe 제외) + 이번 차례에 안 쓴 구독 Claude
    (자동이 고른 칸이 Claude 면 그 세부 모델, 아니면 Haiku). Jev choice 로 하나 고름(못 부르면 목록 순서) → dispatch.start_failover 가 같은 병철 말에 다시 답.
    한 차례 최대 MAX_SWITCH(3)번, 이미 도구로 저장(writes)한 뒤 실패면 바꾸지 않음(두 번 저장 방지). 대화에 system 줄 '○○ 이 막혀 ○○ 로 바꿔 다시 묻습니다'.
    자동 고르기(_free_model·_resolve)도 쉬는 모델·앱 전용 모델을 건너뜀
  - 무료 모델 미리 시험(v22, chat/probe.py, data/ai_probe.json): 서버가 켜지면 20초 뒤 + 6시간마다, 무료 도구 모델마다 대화창과 같은 모양(도구 1개+tool_choice+
    max_tokens+require_parameters)으로 짧게 물음 → ok / loose(tool_choice 빼면 됨 → providers.stream 이 늘 뺌) / bad(드러냄, 사흘 뒤 다시) / unknown(429 등, 다음에).
    대화 중 404 도 같은 처리(tool_choice 빼고 한 번 더 → 안 되면 bad). models.unusable = 앱 전용 or bad → 자동 고르기·막힘 대신 후보·대신 넣기·모델 찾기 목록에서 빠짐,
    내 모델에 켜져 있으면 끔(hide_everywhere). 초고 작가는 도구를 안 쓰므로 bad 라도 그대로(앱 전용만 끔). 무료 후보는 시험 ok 인 것부터.
    ORCHESTRA_AI_DATA_COLLECTION=allow 여도 404 가 나는 것은 데이터 정책이 아니라 도구 조건 때문 — friendly 문구도 그렇게 고침
  - 자료를 볼까 + DB 압축본(v22, 병철 요청 2026-10-11): 자동(Jev)이 tools(자료 필요?)와 분야 5개(기억·금융·레퍼런스·문제·판단, digest.AREA_JEV) 예/아니오를 함께 물음.
    need = tools ≥ db_min(0.5) 또는 한 분야 ≥ 0.8 또는 코드 수정 → route.db {need, p, areas, area_p}, 이유 줄에 '자료: 금융 압축본 + 도구' / '안 봄(바로 답)'.
    need=False → 다른 회사 모델은 light_prompt + 도구 없음(빠르고 쌈), Claude 는 말 앞에 '도구 없이 바로 답해도 됨'. need=True → digest.build(areas)
    (chat/digest.py: 분야마다 숫자·이름·최근 것 ~1,500자, 10분 보관, 계좌는 넣지 않음)를 지시문(Claude 는 말 앞)에 붙이고 도구도 줌.
    병철이 모델을 직접 고르면 route 가 없으므로 늘 도구 + 압축본 전체. 막혀서 바꿔 물을 때도 같은 route.db 를 따름
  - 설정 안내 config/OpenRouter_설정방법.txt (가입·충전·키 한도·개인정보·.env). 시험: 가짜 OpenRouter SSE 서버로 끝에서 끝까지(스크래치패드 or/)
  - 자동 고르기(v21 보완, 병철 요청 2026-10-11, autoroute.py): 병철이 따로 고르지 않으면 '자동'(키 auto)이 기본(autoroute.default_keys —
    models 도 participants 도 없으면 ['auto'], OpenRouter 키가 없으면 Claude). 칩으로 직접 고르면 그것이 '특별한 요청'(대화마다 participants 로 기억, Jev 안 부름).
    화면은 브라우저에 기억한 예전 고르기를 쓰지 않음 — 새 대화·고른 적 없는 대화 = 자동.
    보낼 때 Jev 가 병철 말(+최근 대화 1,500자)을 읽고 level·effort(score, 칸 설명 = 표의 jev 문장들) · code·tools(noul) ·
    ask(choice: 글 안에서 'Opus 로 답해줘'처럼 모델을 콕 집었나, 확신 request_min 0.8 이상이면 그 모델 — 주제로만 말한 건 아님)
    칸 표 = config ai_providers.json router.levels [{name, target, jev, below?}] — 칸을 늘리려면 한 줄 더(쉬운 칸부터 순서), 코드는 그대로(Jev 질문·화면 안내가 따라감).
    지금 표: 기초 free · 보통 claude:haiku · 어려움 claude:sonnet · 아주 어려움 claude:opus. 점수는 반올림으로 칸(below 를 주면 그 문턱).
    target: free(도구 쓰는 ':free' 모델 자동 — 내 모델 → 없으면 목록에서 골라 넣음) · 'openrouter:회사/모델:free' · claude · claude:haiku|sonnet|opus.
    router.allow = 자동이 고를 수 있는 종류, 지금 ["free","claude"] = 무료 LLM + 구독 Claude 만(병철 결정). 유료 OpenRouter 모델 칸은 allow 에 "paid" 를 넣어야 쓰임.
    고른 칸을 쓸 수 없으면 위 칸 → 없으면 아래 칸 → 그래도 없으면 Claude 기본. 코드를 고쳐야 하면(code≥0.6) Claude 만 → 최소 code_min(claude:sonnet).
    efforts [{name low|medium|high|xhigh|max, jev}] → Claude Agent SDK ClaudeAgentOptions.effort(설치된 SDK 에 없으면 뺌, engine.effort_supported).
    Jev 를 못 부르면 대화의 Claude 기본으로(fallback). 결정은 병철 말 meta.route(target·requested·why, 화면 '.chroute' 한 줄).
    Claude 를 따로 함께 골랐으면 같은 Claude 는 한 번만. 대화의 Claude 기본 모델(thread.model)은 바꾸지 않음. GET /route-preview, GET /models 의 router(칸 표 요약)
  - 대표 모델 자동 채우기는 처음 한 번만(data/ai_seeded.json 'ai_models'·'essay_writers'). 병철이 하나라도 빼면 다시 채우지 않음
    (2026-10-11 버그: 전부 빼면 처음처럼 다시 들어옴). 다시 넣기는 [모델 관리] → [대표 모델 다시 넣기](POST /models-seed)

- 영어 에세이 공장(v21, 병철 요청 2026-10-10): 예전엔 Claude 가 글 찾기·색인·초고를 다 했지만, 이제 모으기 → Jev 분류 → 조합 → 무료 모델 초고 → 병철이 고침 → 워드 저장.
  Claude 는 검토만(문체 장부 정리·작가별 고친 정도 점검·새 주제 제안). 화면: 레퍼런스 탭 '영어 에세이'(static/ref_essays.js)
  - 설정 config/essay_pipeline.json: sources(name·home·feed·medium — feed 없으면 home 에서 RSS/Atom 자동 찾기), collect_per_day·per_source·index_per_day·
    drafts_per_day·run_after_hour(6)·min_words(900), jev(model·max_chars 60000·keep_threshold·theme_threshold), writers(auto_pick·min_context 32000·
    allow_data_collection — 무료 모델은 대개 학습 허용 제공사라 true 여야 돌아감·max_tokens·source_chars 9000), docx_dir(비면 C:\orchestra\글모음, .env ORCHESTRA_DOCX_DIR)
  - 모으기(essays.collect): 피드에서 링크·제목만 → essays(status 새로). LLM 없음. 이미 essays·refs 에 있는 주소는 건너뜀
  - Jev(app/modules/chat/jev.py): OpenRouter Decisions API POST /api/alpha/decisions (config ai_providers.json decisions_url), model typesafe/jev-1.13,
    body {model, state, questions{이름: {type noul|choice|score, instructions, criteria}}} → answers(noul 확률·choice+probabilities·score 위치)·usage.cost.
    글을 쓰지 않음(선택만), 입력 토큰만 과금(편당 1원 안쪽), 입력 한도 32K 토큰. 질문 40개까지 한 요청, 거절되면 12개씩 나눔
  - 분류(essays.index_one): 원문을 잠깐 읽어(reading.fetch_web_text) min_words 미만이면 Jev 없이 건너뜀 → 질문 keep·medium(영화/철학/음악/책/기타)·depth·fit + 주제(ref_themes)마다 theme_<id> 예/아니오.
    담을 글 = refs(글, created_by 'ai:typesafe/jev-1.13', content_desc·caption 없음, description 은 꼬리표 '영어 에세이 · … — 원문은 링크에서 (요약 없음)')
    + 주제 색인(이유 'Jev 90%'). 원문·요약은 저장하지 않음(병철 결정). Jev 는 새 주제를 못 만듦 → Claude 가 essay_review_plan.no_theme 보고 set_theme → essay_reclassify
  - 조합(essays.make_combos): 한 주제에 서로 다른 매체 3개 이상이면 매체마다 최고점(Jev 확률×(1+fit)×(1+depth/2), 영어 에세이 우선, 모자라면 예전 '글') → ref_combos(created_by Jev 이름표)
  - 초고(essay_writer.py): 작가 = essay_writers(무료 ':free' 모델만, 키가 생기면 회사마다 최신 하나씩 자동). 일 순서 = 다시 써 줘(처음 쓴 모델이) → 병철 요청 → 새 조합.
    한 번에 같은 모델이 두 편 안 씀(주제마다 다른 모델, 가장 덜 쓴 모델부터), 실패(429 하루 한도 등)면 다음 모델. 원문은 쓸 때마다 새로 읽음(끊기면 essays 끊김).
    지시문 = GUIDE(2,000~3,000자, 요약 나열 금지, 인용 300자 이하·출처, 지어내기 금지, 끝에 참고한 글) + style_block(켜진 규칙·버릇 숫자·자주 바꾼 말·AI→병철 고친 예시·메모·
    병철이 다 고친 글 2편 발췌) — 모든 작가가 같은 장부를 읽음(문체 흡수). 판 author = 'ai:회사/모델', drafts.save_claude_version(author=…)
  - drafts.py: 작성자 일반화(AI 판 = author != byeong), style_profile.by_model(모델마다 병철이 고친 정도), export_docx(다 고침 때 자동 + [워드로 저장]) — python-docx
  - 자동(essay_scheduler.py): 서버가 10분마다 확인, run_after_hour 지나고 오늘 안 돌았으면 모으기→분류→조합→초고(essay_runs kind 하루). 끄기 .env ORCHESTRA_ESSAY_AUTO=0. 키 없으면 모으기만
  - 테이블(v21): essays(url·title·site·status 새로/분류됨/건너뜀/끊김/오류·words·medium·keep_p·depth·fit·themes JSON·jev 줄인 답·cost_usd·ref_id) · essay_writers · essay_runs
  - API /api/references/essays(목록·현황·job) · POST essays/jobs {step 모으기|분류|조합|초고|하루}(뒤에서) · essays/{id}/skip · essays/writers(GET/POST, PATCH/DELETE {key:path}, catalog) ·
    POST pieces/{id}/docx. MCP essay_review_plan · essay_reclassify (Claude 검토용). AI 대화 모델 지시문에도 켜진 문체 규칙(ai_engine._style_hint)
  - 흐름 도식(병철 요청 2026-10-11, essays.pipeline → GET /essays 의 pipeline, 화면 ref_essays.js drawFlow): 맨 위 한 줄 막대 = 모은 글 전체가 어디 있나
    (분류 기다림·담음 조합 전·조합에 들어감·걸러짐) + 단계 6칸(① 모으기 ② 분류(Jev·무료 LLM) = 글 단위 · ③ 조합 = 조합 단위 · ④ 초고(무료 모델) ⑤ 병철 고침 ⑥ 다 고침(워드) = 초고 단위).
    큰 숫자 = 지금 그 단계에 머문 수(다음으로 가면 빠짐), 작은 글 = 누적(모두 N편 모음·걸러짐·조합 수·워드 파일 수). 도는 단계는 테두리가 숨 쉼.
    ①② 누르면 아래 목록이 그 상태로, ③ → '저장한 조합', ④⑤⑥ → '초고'. 공장의 초고 = 무료 모델(ai:) 판이 있거나 Jev 조합에서 나왔거나 '요청'인 에세이
  - 시험: 가짜 OpenRouter(피드·글·Decisions·무료 모델)로 끝에서 끝까지(스크래치패드 or/t_e2e20.py)
  - OpenRouter 없이도(v23, 병철 요청 2026-10-11 — 'LLM 도 구축도 무료로'): 스키마 변경 없음
    - 무료 통로 config ai_providers.json free_channels (대화창 providers 와 따로 — P.channels(), P.get 은 둘 다 찾음): gemini(GEMINI_API_KEY, OpenAI 호환
      generativelanguage…/v1beta/openai) · mistral(MISTRAL_API_KEY, 무료 Experiment) · groq(GROQ_API_KEY, 분당 토큰이 작아 groq/compound 먼저) ·
      ollama(local, 키 없음, 노트북 127.0.0.1:11434 네이티브 /api/chat — num_ctx·think:false·format json) · _예시_cerebras(2026-09부터 카드 필요라 꺼 둠).
      모델 이름은 적지 않음: 통로 /models(24시간 data/free_models_<통로>.json, Ollama 는 /api/tags)에서 prefer 정규식 순서·avoid 로 고르고 버전 숫자 큰 것.
      budget(source_chars·style_chars·max_tokens)은 통로마다. 안내 config/무료_LLM_설정방법.txt
    - app/modules/reference/free_llm.py: usable(키·Ollama 켜짐 5분 보관) · choose · status · chat · clean(<think> 걷기) · ask_json(free_classifier_order 순서,
      429 등은 M.cool) · decide(Jev 와 같은 질문 → 같은 모양 답, LLM 이 매긴 0~1 — 보정 확률 아님, who 를 함께) ·
      sync_writers(쓸 수 있는 통로마다 작가 하나 '통로:모델', data/free_channels.json seeded — 병철이 뺀 작가는 다시 안 넣음, 새 모델을 고르면 예전 자동 작가는 끔)
    - 초고(essay_writer): ready(키·켜짐·쉬는 중 아님)인 작가만, Ollama 는 늘 맨 뒤(무료 API 가 모두 막혔을 때). 작가마다 budget 으로 원문·장부를 잘라 지시문을 만듦.
      429·바쁨은 switch_reason 으로 M.cool, 413(너무 큼)은 6시간 쉼. 한 번에 최대 5 작가 시도. 같은 날 같은 모델이 두 편 안 쓰는 규칙은 그대로
    - Jev(jev.py): channels() = TypeSafe 직접(.env TYPESAFE_API_KEY, config jev_direct: POST api.typesafe.ai/v1/systemone, model jev-latest,
      usage 에 cost 가 없어 input_tokens×0.042/1M) → OpenRouter. 키·잔액·한도 오류면 다음 통로. decide(prov=None) 기본이 이 순서(AI 대화 자동 고르기도 따름)
    - 분류(essays._classify): Jev → 안 되면 free_llm.decide (essay_pipeline jev.free_fallback·free_max_chars). 그 글의 refs·주제 색인 이름표 = 그 모델,
      essays.jev 에 _by. 조합(ref_combos) 이름표는 여전히 Jev 이름표(todo 가 그것으로 찾음)
    - 주제 짓기(essays.propose_themes, 단계 '주제', essay_runs kind 주제): 분류됨·주제 없는 글 최대 12편의 앞부분을 무료 LLM 이 읽고 2편 이상 묶는
      새 주제(최대 3, 기존과 같으면 existing) → themes.ensure_theme(이름표 = 그 모델) → 그 글들을 바로 다시 분류. Claude 는 essay_review_plan.ai_themes 를 보고 합치기·고치기만
    - 하루(essay_scheduler): 모으기 → 분류(can_classify 아니면 건너뜀) → 주제(무료 LLM 없으면 건너뜀) → 조합 → 초고. OpenRouter 키 검사 없앰
    - API: GET essays 에 can{jev, free, classify, themes}, GET essays/channels(?refresh), jobs step '주제', GET essays/writers 가 sync_writers 도 부름.
      화면: [②-1 주제 짓기], '무료 통로' 표(쓸 수 있나·못 쓰는 이유·키 받는 곳·고른 모델·건네는 양), 맨 위 Jev 통로 줄
    - 시험: 가짜 서버(Gemini·Mistral /models·SSE, Ollama /api/tags·/api/chat, TypeSafe /v1/systemone)로 노트북 리눅스 셸의 복사본에서 끝에서 끝까지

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

- 유튜브 요약(v29, 병철 요청 2026-10-12 '유튜브만 제미나이로 요약 및 DB 저장 — 금융, 레퍼런스, 보험 등 전반적으로 모두'): app/modules/youtube/(store.py · worker.py · router.py) · 화면 static/youtube.js
  - Gemini 원래 API generateContent(GEMINI_BASE/models/{모델}:generateContent, 머리말 x-goog-api-key = .env GEMINI_API_KEY)에 parts [{file_data:{file_uri: 유튜브 주소}}, {text}] —
    Gemini 가 공개 영상을 직접 봄(자막·영상 저장 안 함). 무료 하루 8시간 분량, 비공개·일부 공개 안 됨. generationConfig: responseMimeType JSON, mediaResolution LOW(1초≈100토큰, 모르는 모델이면 빼고 다시), maxOutputTokens 24000(생각 토큰 몫까지).
    모델 = free_llm.choose('gemini')(config free_channels.gemini prefer, 쉬는 중이면 기다림). 너무 긴 영상(입력 토큰 초과 400) = 1시간씩 video_metadata start/end_offset 으로 나눠 보고(최대 6) 글로 합침.
  - 표 yt_notes(스스로 만듦, UNIQUE video_id+area): area 금융·레퍼런스·보험·문제 정의·기타 · note(병철 메모) · state 대기/도는 중/완료/실패 · tries·next_try ·
    title_ko·one_line·summary · data JSON(concepts·sections(t,heading,detail)·claims(kind 사실/의견/전망)·numbers·tickers·tags·extra(분야별 칸: AREA_GUIDE)·questions·caution·qa) · model·tokens·chunks.
    제목·채널·썸네일 = YouTube oEmbed(키 없음, 401/403 = 비공개 → 실패). 완료되면 기억 저장소에 '수집' 한 줄(who = ai:google/<모델>, stage 유튜브).
  - 일꾼(worker.py): 서버 안 스레드 하나, 15초마다(넣으면 바로 깨움) '대기'를 하나씩. 429·바쁨·연결 오류는 10분 뒤 다시(최대 3번), 모델이 쉬는 중이면 횟수로 세지 않고 풀릴 때까지.
    429·5xx 만 모델을 쉬게 함(너무 긴 영상 400 은 아님). 서버가 켜질 때 '도는 중' → '대기'. 끄기 .env ORCHESTRA_YT_AUTO=0. MCP 프로세스에서는 돌리지 않음(넣기만)
  - 질문(ask): 기본 = 저장한 정리본만 주고 답(빠름, 영상 한도 안 씀) / rewatch = 영상을 다시 보고. data.qa 에 쌓임
  - API /api/youtube(목록 ?area&q&ticker) · POST(url·area·note·redo) · GET/PATCH(note·area)/DELETE /{id} · POST /{id}/redo · POST /{id}/ask {question, rewatch}
  - 화면: window.ytUI.mount(el, 분야|null). 금융 ⑦ 유튜브 요약(#fv-youtube) · 레퍼런스 '자료 → 유튜브 요약'(#r-youtube) · 문제 정의 접는 칸 · 보험 탭 칸 · 대시보드 '유튜브 요약'(모든 분야, 접힘) —
    data-yt-area 를 단 칸은 youtube.js 가 저절로(details 는 처음 열 때). 카드 → 요약·개념 풀이·구간별 내용(시각 링크 &t=)·주장과 근거·숫자·분야 칸·메모·질문
  - MCP add_youtube_video(url, area, note, wait_s) · get_youtube_note · search_youtube_notes(query, area, ticker) · ask_youtube_note — AI 대화 CORE 에 add_youtube_video·search_youtube_notes
  - 채널 구독(v29.1, 병철 '자동으로 내가 지정한 채널의 영상을 읽고 정리', channels.py): 채널마다 공개 RSS https://www.youtube.com/feeds/videos.xml?channel_id=UC…(키 없음, 최근 15개).
    채널 주소(@핸들·/channel/UC…·/c/·/user/·그 채널 영상 주소 → oEmbed author_url)를 채널 페이지 canonical/externalId 로 UC 번호로 바꿈(resolve).
    표 yt_channels(channel_id UNIQUE, area, note→영상 메모, keywords 제목 거르기 쉼표, skip_shorts(링크 /shorts/), per_check 1~5, enabled, last_check·last_error·last_new) ·
    yt_channel_videos(채널·영상마다 넣음/건너뜀 + 이유, note_id). 구독할 때 피드의 기존 영상은 '구독하기 전' 건너뜀, 최근 backfill(0~5)편만 바로.
    확인(check): 처음 보는 영상 → 거르기 → 최근 것부터 per_check 편, 나머지 '한 번 확인에 n편까지' 건너뜀. 하루 채널 영상 합계 DAILY_MAX(.env ORCHESTRA_YT_DAILY_MAX, 기본 12)를 넘으면
    '본 것'으로 적지 않고 내일. 일꾼이 5분마다 due(마지막 확인이 CHECK_EVERY_H(.env ORCHESTRA_YT_CHANNEL_HOURS, 기본 3)시간 넘은 켜진 채널)를 확인. yt_notes.channel_ref(ALTER 로 더함),
    대기열은 병철이 직접 넣은 것 먼저. API /api/youtube/channels(GET ?area · POST · PATCH/DELETE /{cid} · POST /{cid}/check · GET /{cid}/videos — '/{nid}' 보다 먼저).
    RSS 는 2025-12부터 몇 시간씩 404 를 주는 일이 잦음(Google 포럼, 2026-10-12 실제로 404 확인) → feed() 가 막히면 채널 /channel/UC…/videos 페이지에서
    "lockupViewModel" 덩어리마다 videoId·lockupMetadataViewModel 제목(위에서부터 = 최신, 쇼츠는 따로 탭이라 안 들어옴, 올린 날짜 없음)을 읽음(via page, 예전 videoRenderer·videoId 순서도 예비).
    둘 다 막히면 _Down — 구독은 해 두고 primed=0, 처음 읽힐 때 _prime(구독 전 영상 건너뜀 + backfill 편). 제목 없는 새 영상은 oEmbed 로 제목.
    화면: youtube.js 칸마다 '구독 채널'(접힘) — 구독 칸·채널 카드(지금 확인·끄기·본 영상·구독 끊기, 끊어도 요약은 남음), 영상 카드에 '채널 자동'. MCP add_youtube_channel · list_youtube_channels
  - 분야 렌즈(v29.3, 병철 요청 2026-10-12 '영상 요약을 금융·레퍼런스·보험 등으로 분할해 정리, 종류마다 생각의 깊이를, 한 영상에 여러 분야'): lenses.py · 표 yt_lenses
    (note_id·area UNIQUE, relevance·why·focus·forced, state, pending=더 깊게 초점, layers JSON [{depth, focus, at, model, body}]).
    영상은 한 번만 봄(store.summarize, 영상 한도) → 공통 정리 + data.areas {분야: score 0~1, why, focus} → lenses.plan: 병철이 고른 분야(yt_notes.want JSON) + score ≥ LENS_MIN(0.35)
    최대 3 → 렌즈마다 FRAMES(금융 논리 사슬·사실/의견/전망·2차 효과·반대 논리·확인 지표 / 보험 개념 사다리·위험으로 보기·요율·준비금·자본·연습 /
    레퍼런스 사유의 흐름·이어질 주제·글 방향·카드뉴스 / 문제 정의 다섯 조건 / 기타) 로 글만 읽고 생각(영상 한도 안 씀). orchestra 맥락: 금융 = 같은 종목 다른 영상 thesis·
    심층 분석 요약·fin_views, 레퍼런스 = ref_themes, 보험·문제 = problems. [더 깊게] = 층(DEEPER: 전제 의심 → 깊게 → 증거 → 다른 분야 → 다음 질문), 최대 6층.
    yt_notes 는 이제 한 영상 = 한 줄(같은 영상을 다른 분야로 넣으면 렌즈만 더함). area 열 = 주 분야(관련도 최고), '자동' = 아직 안 봄. 목록 ?area = 주 분야이거나 그 분야 렌즈가 있는 영상.
    예전 영상(areas 없음)은 일꾼이 저장한 정리로 분야 판정(classify_saved, 영상 다시 안 봄). PATCH area = 렌즈 더하기, redo 는 자동으로.
    무료 하루 한도(429 quota)는 시도 횟수로 세지 않고 1시간마다 다시(_resting), 예전 한도 실패는 서버 켤 때 revive_quota_failures 로 '대기'.
    API POST /{nid}/lens {area} · POST /{nid}/lens/{area}/deepen {focus}. MCP add_youtube_lens · deepen_youtube_lens, add_youtube_video area '자동' 기본.
  - 구독 갈래(v29.3, 병철 '채널의 특정 재생목록만 읽고 정리하거나 생방송 풀버전을 정리할 수 있게 구체적으로'): yt_channels 를 다시 만듦(id 유지) —
    UNIQUE(channel_id, source, playlist_id), source videos(동영상 탭 → RSS) · streams(라이브 탭 = 생방송 다시보기) · all(RSS → 두 탭) · playlist(재생목록 페이지 → RSS),
    playlist_id·playlist_title, max_min(이보다 긴 영상 건너뜀, 길이 배지를 알 때), area '자동' 기본. 탭·재생목록 페이지 = lockupViewModel(videoId·제목·길이 배지 'h:mm:ss'),
    길이 배지 없는 라이브 = 방송 중·예정 → '본 것'으로 안 적고 끝난 뒤. 같은 채널의 다른 갈래가 넣은 영상·재생목록 갈래가 맡는 영상은 겹쳐 넣지 않음(_siblings, 재생목록 갈래 먼저 확인).
    채널 재생목록 목록 = /channel/UC…/playlists 의 contentId(PL…, 2026 은 13자처럼 짧은 것도 있음) · GET /api/youtube/channels/playlists?url · MCP list_youtube_playlists.
    영상 처리 전 store.video_info(영상 페이지: lengthSeconds·isLiveContent·isLiveNow·isUpcoming·publishDate): 방송 중·예정이면 30분 뒤 다시(횟수 안 셈),
    LONG_S(150분)보다 길면 처음부터 1시간씩 나눠 보고 합침(생방송 풀버전), 생방송이었던 영상은 잡담·대기를 건너뛰고 촘촘히 구간을 나누라고 지시.
  - 미진한 영상 다시(v29.6, 병철 2026-10-13 '위폴 생방송이 요약이 안 된다 — 갓 나와서 그런 거라면 3시간 뒤 다시'): 원인 = 위폴 105분 생방송(#14)을 끝나고 곧바로 봐서
    구간이 85분에서 끊김(다시보기가 덜 만들어졌을 때). ① store.retry_plan(영상·렌즈 공통): 쉬는 중·하루 한도 = 횟수 안 셈 · 곧 풀릴 오류 10분 간격 MAX_TRIES(3)번 →
    그 뒤 3시간 간격 LATE_ROUNDS(4)번 · 비공개·없는 영상·키 문제(_FINAL) = 바로 실패. 서버 켤 때 revive_late_failures(영상·렌즈)가 예전 '실패'를 되살림.
    ② yt_notes.coverage·recheck_at·rechecks(ALTER): store.coverage = (마지막 구간 시작 + 구간 평균 길이) ÷ 영상 길이(20분 이상만) — COVER_MIN(0.9) 아래면
    data.incomplete 문구 + recheck_at = 3시간 뒤(RECHECK_MAX 2번). 상태는 '완료' 그대로(지금 요약이 보임), 일꾼이 claim_next 없을 때 claim_recheck → process(recheck):
    덜 덮으면 지난 요약 유지, 더 덮으면 바꾸고 lenses.redo_after_recheck(1층뿐·실패 렌즈를 새 요약으로 다시, 더 깊게 판 렌즈는 그대로), 기억 저장소 줄은 다시 안 씀.
    서버 켤 때 recheck_backfill(최근 3일 완료 중 coverage 를 안 잰 것). 화면: 카드 '덜 됨 · 시각 다시 봄', 펼치면 ⚠ 문구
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
- 노트북의 리눅스 셸(device_bash)에서 git 을 쓰면 잠금 파일을 못 지워 .git\index.lock 이 남는다 — 읽기만, git --no-optional-locks

## 규칙
- 계층 분리: 수집(modules/*/collect.py) / 모듈 로직 / 저장(core) / API / 화면(static)
- 새 모듈은 app/modules/<이름>/router.py 로 만들고 main.py에는 include만 추가
- 비밀값은 .env에만. 코드·화면·git에 절대 노출 금지
- 기존 API를 깨지 말 것. 스키마를 바꿀 땐 기존 데이터를 보존하는 마이그레이션으로
- 차트는 CDN의 Chart.js, 그래프는 cytoscape.js 사용
- 사용자는 머신러닝을 모른다. ML 관련 설명은 아주 기초적인 수준으로
- 작업이 끝나면: 서버 실행 확인 → 무엇이 바뀌었는지 한국어로 짧게 설명 → git commit
  (오케스트라 대화창 안에서는 커밋하지 않고 병철에게 화면의 [업데이트 적용]을 누르라고 안내 — 서버가 다시 켜지면 대화가 끊김)
