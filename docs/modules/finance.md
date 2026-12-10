# 금융(finance)
(CLAUDE.md 에서 옮긴 세부 — 2026-10-14 토큰 절약. 이 모듈의 세부를 바꾸면 여기에 적는다)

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
    v38.1 버그 고침(병철 2026-10-25 '상단 지수가 최신 거래일로 안 바뀜, 나스닥일 때도 S&P 일 때도'): FRED 는 지수마다 올리는 때가 달라(S&P 500 은 1~2일 늦는 일이 잦음) 칸마다 날짜가 어긋났음. store._fill_lag_from_etf: FRED 마지막 날 뒤(최대 7거래일)를 candle ETF(토스 fin_ohlc) 종가 등락률로 이어 붙임 — 저장하지 않고 보여 줄 때만 계산, FRED 가 올리면 진짜 값으로. 응답에 estimated(날짜들)·fred_date·estimate_note, 화면 날짜 줄에 '(추정 · FRED m/d까지)'. 지난 1년 검증 오차 중앙값 SPY 0.03%·ONEQ 0.04%·DIA 0.02%.
    v42.1(병철 2026-11-05 '상단 지수 추이는 이전 거래일 정규장으로만 — 한국 낮이면 미국은 장외'): 토스는 장전·장후·주간거래(한국 낮)도 거래돼서,
      아직 정규장이 열리지 않은 날짜의 봉을 미리 만든다(11/5 한국 14시 = 동부 00시에 SPY 11/5 봉 거래량 5.4만 — 정규장 날 봉은 수천만). 예전엔 동부 '오늘'만 버려서 이 봉이 저장돼
      상단 칸(_fill_lag_from_etf 추정)·캔들·러셀(IWM fin_daily)·PX:ALAB 등이 장외 값으로 움직였음.
      collect.us_last_done() = 마지막으로 끝난 정규장 날짜(동부 16:15 전이면 동부 어제) → fetch_ohlc(_drop_unfinished)·fetch_daily_closes·fetch_prices_toss 가 그 뒤 날짜를 버림.
      collect.purge_unfinished_us(): 이미 저장된 그 뒤 미국 봉(fin_ohlc 미국 종목·ETF, fin_daily RUSSELL2000·PX:미국)을 지움 — scheduler 루프가 켤 때·30분마다 부름. 국내·'TI:'·'FRED:' 키는 그대로.
      대조(2026-11-05): 끝난 날 토스 일봉 = Alpha Vantage 정규장 일봉(SPY 11/2~11/4 시가·고가·저가·종가 같음), FRED 지수 ÷ ETF 종가 비율 ±0.05% 안 → 끝난 봉은 정규장 값, 문제는 안 끝난 날 봉뿐.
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
  - 구루의 눈 v39(병철 요청 2026-10-25 '매수하려는 종목을 다른 구루들은 어떻게 평가하는지, 가치를 부여하는 방식·종목을 고르는 원칙을 찾아 심층분석에 덧붙이는 기능 —
    우선 빌 애크먼 방식으로, 지금까지 한 것과 앞으로 할 종목분석에', gurus.py · 표 fin_guru_reviews(모듈이 CREATE IF NOT EXISTS) · 화면 fin_dossier.js drawGurus):
    GURUS[키] = 이름·펀드·스타일·about·principles(키·제목·what=그 사람의 말과 사례·check=무엇으로 대 보나)·valuation(how·years 4·exit_pe_ref 20·hurdles 15/20)·sells·avoids·sources.
    애크먼 원칙 9개: simple 단순·예측 가능 / fcf 잉여현금흐름 / moat 지배적 지위·진입 장벽 / roic 자본 수익률·재투자 적음 / extrinsic 바깥 위험 / balance 재무 상태 /
    management 경영진·지배구조 / valuation 기대 수익률 / catalyst 싼 이유를 고칠 수 있나. 출처: Pershing Square Holdco DRS/A 'Our Core Investment Strategy',
    PSH 2025 연차 보고서(산 배수·기대 EPS 성장·'연 20~30%+'·힐튼 매도 이유), 2012 Big Think 강연, 2025-05-22 투자자 통화(아마존), 13F Q2 2026.
    한 평가 = 회사 × 구루 × 가장 최근 완성 판(UNIQUE ticker·guru·dossier_n): headline(대조 결과 한 줄) · actual(그 구루가 실제로 한 일 — 13F·서한·발언, 날짜) ·
    holding(보유 중/판 적 있음/보유·발언 없음/발언만 있음) · checklist(원칙마다 ○△✕? + 이유 30자+) · scenarios(기준 주당 값 eps_next_fy·eps_ttm·fcf_per_share·
    fcf_after_sbc_per_share × (1+g)^년 × 출구 배수 → 연 수익률, 계산은 run_scenarios, 애크먼은 2개 이상) · body 600자+ · sources · scorecard(쓸 때 숫자 스냅숏).
    scorecard = 예측 가능성(YoY 음수 횟수·영업이익률 표준편차) · 현금(FCF·FCF÷순이익·주식보상 뺀 FCF) · 투하자본이익률 근사 · 순현금·순부채÷EBITDA·주식 수 변화 · 밸류에이션.
    hurdle_growth = 출구 20배로 연 15%·20%를 내려면 필요한 연 성장률. 거절: 원칙 빠짐 · 사라·팔라 말 · 미루는 말('찾지 못'은 사실이라 허용).
    plan = 완성 판에 평가가 없거나 지난 판 기준이면 due → dossier_plan.guru_due, finish_dossier_version.guru_next(판이 끝나면 바로 이어 씀).
    정기 작업 '기업 심층 분석 갱신(실적 뒤)'·'대화창 우편함'이 이어서 씀. API GET /dossiers/{t}/gurus?n · MCP guru_plan, guru_facts, save_guru_review, get_guru_review.
    구루 추가 = GURUS 에 한 항목(GuruKey Literal 도 늘림) — 화면 탭·계획이 따라옴.
  - 혁신 가중치 변경도 화면에서만, 근거 필수 → byeong 결정 note
  - MCP: finance_status, refresh_finance, list_finance_series, macro_lead_lag(_table), company_quarters, company_reports, verify_company, add_finance_company,
    add_guidance, sector_strength, add_edge_candidate(항상 후보, why 필수), update_edge_candidate, set_pair_summary, company_relations, list_edges,
    edge_research_plan, log_edge_research, add_market_view, list_market_views, us_index_quotes, 심층 분석 9개(위),
    price_candles·price_correlation(v20, 읽기만 — 계좌 비중은 빼고 돌려줌).
    결정·가중치 도구는 MCP에 만들지 않는다
  - ① 바구니 실험실 v33 세부 그룹(병철 요청 2026-10-17 '계좌 안의 세부그룹 — 빅테크 폴더를 만들고 그 안에 종목을 넣으면 세부그룹의 비중이 나오게. 경기방어·기술주·고베타 등으로'):
    그룹 = 바구니 종목에 붙는 이름표(localStorage corr:groups [{id,name}] · corr:gof {종목: id}) — 주식 수·성과 계산은 그대로. 바구니 위 #c-gtools: 새 그룹(추천 이름 datalist) ·
    [섹터로 나누기](S&P 500 섹터, 목록 밖 종목은 그룹 없음) · [β 로 나누기](최근 1년 SPY 대비 β: ≥1.2 고베타 · 0.8~1.2 시장 · <0.8 저베타) · [그룹 모두 지우기].
    바구니 표는 그룹마다 머리 줄(이름 바로 고치기 · 금액 · 계좌 비중 · 위험 기여 합 · ×) 아래에 종목, 마지막에 '그룹 없음'. 종목 줄의 그룹 칸에서 고르거나 머리 줄로 끌어 놓기(목록에서 끌면 바구니에 넣으면서).
    표 아래 #c-gsum: 그룹 비중 막대(현금 빗금) + 표(종목 수 · 금액 · 계좌 비중 · 주식 중 비중 · 위험 기여 · β(금액 가중) · 그룹만의 연 변동성 · 고른 기간 수익).
    riskStats 가 C(공분산)·beta(종목 β)·idx 를 함께 돌려줌. 그래프에 '그룹별 선도'(corr:showgroups). 저장한 바구니에 groups·gof 도 (BasketIn · save_baskets).
    v33.1(병철 '그룹 접기 기능도'): 그룹 머리 줄 ▾/▸ 로 그 그룹 종목 줄 접기(줄은 hidden 으로 남아 숫자 계산 그대로, 머리 줄에 합계), [모두 접기]·[모두 펼치기], localStorage corr:gfold.
  - ① 포트폴리오끼리 비교 v34(병철 요청 2026-10-17 '포트폴리오끼리 수익률 비교'): 바구니 실험실 아래 <details id="c-cmp"> (열 때만 계산).
    고르기(localStorage corr:cmpsel) = 지금 바구니 · 내 계좌(실제 — 평가금액 value_krw 비율, 큰 20종목) · 저장한 바구니(주식 수 × 최근 종가 × 환율 = 금액 비율, 주식 수 없으면 weights, 남은 현금은 '남은 현금도 계좌 수익에 넣기'를 따름).
    포트폴리오마다 /basket/prices(20종목까지)를 따로 받아(SPY 거래일이라 날짜가 같음) 3·6·9·12·24개월 수익(기간마다 가장 높은 것 굵게) + 고른 기간(corr:cmprange)의 최대 낙폭·변동성·β(하루 로그 수익률, SPY 대비)·수익/변동성, S&P 500 줄, 처음 = 100 그래프.
    계산은 그 기간 첫날에 지금 금액 비율대로 사서 들고 감(리밸런싱·거래 비용 없음). 바구니 줄을 바꾸거나 저장·지우면 열려 있을 때 다시.
  - ① 매일 상관 기록 v35(병철 요청 2026-10-19 '종목 간 상관계수 업데이트를 매일 부탁할게', corr_daily.py · 화면 static/fin_corrdaily.js · 표 fin_corr_daily):
    묶음 = 내 계좌(평가금액 큰 20종목 + 직접 적은 보유) · 저장한 바구니마다(corr_baskets). 거래일 하나 × 창 3m(63)·1y(252) × raw·beta 한 줄(PRIMARY KEY set_key·end·period·adjust).
    계산은 portfolio.correlation 과 같음(일간 로그 수익률, 함께 거래된 날, shared_benchmark auto, 베타 보정 = 그 창의 시장 모형 잔차) — 2026-10-19 대조: 같은 날 값 일치(−0.0158 / −0.016).
    처음(또는 묶음 종목이 바뀐 뒤 처음) = 지난 BACKFILL 60거래일을 그날까지의 가격만으로 거슬러 계산, 그 뒤엔 최근 5거래일 중 빠진 날만. 800일 넘은 줄 지움.
    scheduler: 아침 RUN_HOUR(7)시 뒤 하루 한 번(fin_settings corr_daily_at.day) — part 'corrdaily'(다른 받기와 따로, 실패해도 30분 뒤 확인 때 다시).
    history: 평균 상관 흐름 · 1주(5거래일)·1달(21거래일) 전과 견줘 가장 많이 바뀐 짝 12개(±BIG_MOVE 0.2 굵게, 최근 60거래일 작은 선) · 종목별 평균 상관 변화·β. headline = 묶음마다 한 줄.
    화면 ① 바구니 실험실 '매일 상관 기록'(<details id=c-daily>, 열 때만 · localStorage corr:daily) · API GET /corr/daily?set&period&adjust · POST /corr/daily/run.
    MCP corr_daily_history(basket, period, adjust) — 계좌 묶음은 내보내지 않음.
  - ⑧ 거시경제 · 유튜브 장표 v35: 금융 왼쪽 목록 '시장 · 산업' 아래(#fv-macro, yt_charts.js mountMacro) — 자세한 것은 docs/modules/youtube.md v35. v20 에 뺀 거시 선행·후행 화면과는 별개.
  - ① 내 계좌 원화 기준 · 달러 기준 v36(병철 요청 2026-10-21 '자산을 평가할 때 달러 기준으로 보기, 원화 기준으로 보기'): portfolio.with_basis · buy_fx_of · set_buy_fx, 화면 #pf-basis(localStorage pf:basis)
    원화 기준 = 매입(달러) × 살 때 환율, 평가 = 지금 환율 → 원화 손익 = 주가 효과 (평가−매입)(달러)×지금 환율 + 환율 효과 매입(달러)×(지금 − 살 때 환율). 달러 기준 = 주가만(국내 종목은 지금 환율로 나눔).
    살 때 환율: 토스 보유 종목 API 에 매수 환율 칸이 없음 → 계좌 하나일 때 토스 계좌 수익률(profitLoss.rate, 매수 당시 환율 기준 — 2026-10 기록에서 사고팔지 않은 날 같은 값 1,347.0)로
    (평가(원) ÷ (1+수익률) − 국내 매입) ÷ 미국 매입(달러) 를 거꾸로 계산(지금 환율의 ±30% 밖이면 버림). 직접 적은 값(fin_settings portfolio_buy_fx, PUT /portfolio/buyfx) 먼저, 없으면 오늘 환율(환율 효과 0).
    종목별 원화 수익률·환율 효과는 계좌 평균 매수 환율로 '추정'. 저장한 하루 줄을 읽을 때 계산 → 예전 줄도 history 에 pl_rate_krw·pl_rate_usd·buy_fx. 수익률 추이 그래프는 고른 기준 + 다른 기준 점선.
    v36 전에는 카드의 계좌 수익률(토스, 매수 환율)과 손익 금액(지금 환율로 매입·평가)이 서로 다른 기준이었음(−0.64% 옆에 +134,851원) — 이제 원화 기준 카드에서 둘 다 매수 환율.
  - ⑧ 거시 분야별 주간 정리 v38(병철 요청 2026-10-21 '유튜브 장표뿐 아니라 각 거시분야에 맞는 장표들을 모아서 요약 및 정리' — 출처: 공식 기관 자료 · 증권사·기관 리포트, 정리: Claude 정기 작업 매주):
    macro_brief.py · 화면 static/fin_macro.js(yt_charts.js mountMacro 의 '거시' 탭이 부름) · 표 macro_items(theme·kind 공식/리포트·source·title·published·url·points·numbers·image_url/image, UNIQUE theme+url) ·
    macro_briefs(theme·week=그 주 월요일(KST)·headline·body·signals·watch·item_ids·chart_ids·sources·values_at, UNIQUE theme+week — 같은 주는 바꿈, 지난 주 판은 남음).
    분야 9개(THEMES = 유튜브 장표 theme 중 거시) · GUIDE[분야] = about(개념) · official(찾아볼 공식 자료) · series(orchestra 지표: M:시장 지표 · S:FRED 월별 → indicator_values 지금 값·1주·1달 변화).
    공식 기관 그림만 image_url 로 서버가 받아 둠(data/macro_imgs, https·image/*·5MB) — 리포트 그림은 받지 않음(저작물, 요약만). save_brief 거절: 본문 400자 미만 · 자료/장표 없음 · 사라·팔라 문구.
    API GET /macro-brief(?theme&days) · /macro-brief/brief?theme&week · /macro-brief/items/{id}/image · DELETE /macro-brief/items/{id} ('/macro/*' 는 거시 선행·후행이 씀).
    MCP macro_brief_plan(theme) · add_macro_item · save_macro_brief. 화면: 9분야 칸이 늘 그 순서(정리 배지·한 줄) → 칸 안 주간 정리(지난 주 고르기) · 지표 칩 · 공식 자료 · 리포트 · 유튜브 장표.
    정기 작업 'orchestra 거시경제 주간 정리 (월요일 아침)'(trig_01MkL4u25iwKKxicpnMqWKbD, 매주 월 07:45 KST, 자동 승인): macro_brief_plan → due 분야마다 공식 1~3 · 리포트 1~3 add_macro_item → save_macro_brief, 검색 45번 이하.
    첫 정리(2026-10-21, 손으로 시험): 물가 — BLS 9월 CPI(1년 3.7%·근원 2.6%) · TD(10월 냉각 예상) · MUFG(9월 미리 보기, 실제가 더 높았음) · 위폴 PPI 장표 #21.
  - ⑤ 심층 분석 v41 유튜브 영상 칸(병철 요청 2026-10-25 '영상 요약을 투자의견에 연결 — 심층분석서에 녹여지도록'):
    10번째 칸 youtube '유튜브 영상의 논리와 투자 연결'(SECTIONS). facts()['youtube_videos'] = youtube.dossier_link.videos(티커) brief 12개 + rule(dossier_facts 도 그대로).
    trigger '영상'(TRIGGERS, MCP start_dossier_version Literal) — MUST_ON_VIDEO = youtube 칸만 새로. plan(): 지난 완성 판에 youtube 칸이 없는데 영상이 있음 / 지난 판 뒤 새 영상 → due '영상'(맨 뒤).
    finish 는 10칸 모두 있어야 함 — 영상이 없는 회사(MRK)는 다음 판에서 '다룬 영상 없음 + 같은 섹터 장표'로 채움. 화면: '유튜브 영상 — 이 회사' 칸(fin_dossier.js drawVideos, 장표 칸 위) — 한 줄·이 회사·요약·투자 논리·사슬·주장·반대·확인할 지표.
    정기 작업 '기업 심층 분석 갱신'(trig_01V7eiAG37GSQ2kHnkz4qUgk) 지시문에 10칸·영상 판(한 번에 최대 4곳 더) 추가.
    v41.2(병철 2026-10-25 '영상들을 낱개로 병렬로 보여 주지 말고, 통합해 하나의 보고서로 쭉 읽히게 — 애널리스트 보고서처럼'): youtube 칸 이름 '유튜브 종합 보고서 — 영상들이 말하는 이 회사',
    지침 = 영상 나열 금지, ①요약 ②핵심 논지 ③촉매 ④강세 vs 약세 ⑤숫자로 맞춰 보기 ⑥거시·섹터 흐름 ⑦확인할 것 ⑧큰 그림, 1,500~3,000자, 근거는 문장 안 '(채널, 날짜, [시각](링크))'.
    화면: 영상별 요약 칸은 칸 목록 아래 '출처 영상'으로 내려가 접힘. 정기 작업 영상 판 한 번에 최대 8곳.
    v22 스키마: fin_dossier_versions.trigger CHECK 에 '영상' (core/db.py _migrate_to_22, 표를 새로 만들어 옮김 — 판 17·칸 153 그대로 확인).
    v41.3(병철 2026-10-25 '구루의 눈에서 좌우로 원칙과 내용을 보는 게 불편 — 원칙마다 준수 정보와 내용은 눌러서 팝업'): fin_dossier.js 원칙 표(판정|원칙|이 회사는) →
    원칙 목록(판정 기호 + 원칙 이름 + '자세히 ›') · 누르면 <dialog> 팝업(판정 이름 · 이 원칙이 뜻하는 것(what) · 이 회사는(why, md) · 앞/다음 원칙 버튼 · ←→ 키 · Esc).
    <dialog> 를 못 쓰는 브라우저면 <details> 열고 닫기로. 서버·자료는 그대로.
    v41.4: 구루 팝업 ←→ 키가 첫 원칙에서만 되던 것 — innerHTML 을 새로 그리면 초점이 빠져 dialog keydown 이 안 옴 → document keydown(팝업 열렸을 때만) + 그릴 때마다 .gpop 에 초점.
  - ① 기간 성과 v42(병철 요청 2026-11-04 '2026.10.15 매입금액 기준으로 포트폴리오를 어떻게 수정했는지, 실현손익, 내 기간 수익률과 지수 비교'):
    perf.py · 화면 static/fin_perf.js · 내 계좌 칸 안 <details id="pf-perf"> (열 때만 계산, localStorage pf:perf = base·open). 표 바꿈 없음.
    재료 = fin_portfolio_days 하루 기록(수량·평균가) + fin_ohlc 종가(종목·SPY·QQQ, ensure_ohlc 1년). 기준 = 기준일(BASE_DEFAULT 2026-10-15) 이후 첫 기록, 평가는 그 기록 전에 끝난 미국 장 종가(10/15 기록 → 10/14 종가).
    거래일 d 의 보유 = 장 마감(동부 16:00 → KST 05:00 서머타임 / 06:00, perf._dst 직접 계산) 뒤 첫 기록. 수량 차이 = 매매.
    체결가 순서: 직접 적음(fin_settings perf:prices 'SYM|d|BUY/SELL', PUT /portfolio/perf/price) → 토스 체결(GET /api/v1/orders?status=CLOSED, cursor, 1시간 보관 perf:orders — 읽기만, 못 받으면 오류만 표시)
      → 산 것 = 매입금액(avg×qty) 변화 ÷ 수량(종가 ±30% 밖이면 종가) → 판 것 = 그날 종가(추정). 추정 범위 = [종가, 앞뒤 기록 현재가] — 3% 넘게 벌어지면 ⚠(check).
      주의: 토스 기록의 현재가는 장전·장후 가격(예 10/29 GOOGL 실적 뒤 280 vs 10/28 종가 325) — 그래서 평가는 기록 현재가가 아니라 종가로 다시 계산.
    실현 = 판 수량 × (판 값 − 판 직전 평균가) − 수수료(원화 = 그날 기록 환율). 시간가중 r = (V − 흐름)/V어제 − 1 (달러, 원화 = 그날 환율 곱). 손익 = V끝 − V기준 − 순매수 = 실현 + 평가손익 변화(검산 일치).
    그대로 뒀다면 = 기준 수량 고정. 최대 낙폭. 배당 없음. API GET /portfolio/perf?base&refresh_orders. MCP 없음(계좌 정보).
    토스 체결 짝짓기 = 앞 기록 ~ 이번 기록 사이에 체결된 것(종목·매수/매도별 합침). 거래일 기준으로 짝지으면 주간거래·장전 체결(한국 낮)이 하루 어긋나서 바꿈.
    첫 계산(2026-11-04, 토스 체결 31건 · 기준 뒤 16건 모두 체결가): 10/14→11/02 시간가중 −11.43%(달러) · SPY −2.27% · QQQ −6.57% · 그대로 뒀다면 −12.40%
      · 실현 −$326.88(−438,613원, 큰 것 GOOGL 10/29 장전 288.35 매도 −$230.74) · 손익 −$994.40 = 실현 + 평가 변화 −$661.80 − 살 때 수수료 $5.72 (검산 일치).
  - ④ 보유 종목 호재 · 악재 v43(병철 요청 2026-11-11 '내가 보유한 종목들에 대해서 매일 추가된 호재 및 악재를 정리해주는 시스템', news.py · 화면 static/fin_news.js · 표 fin_news·fin_news_days(모듈이 CREATE IF NOT EXISTS)):
    대상 = news.holdings(): 최근 계좌 기록(수량 > 0) + 직접 적은 보유, ETF 는 뺌(KNOWN_ETF · 이름 ETF/KODEX… · config finance.json "news_skip").
    모으기(키 없음, 노트북 서버가 직접 — 클라우드·노트북 리눅스 셸에선 막힘): 미국 = SEC submissions(8-K 항목 번호 → SEC_8K_ITEMS 한국어, 10-Q·10-K·S-3·424B·13D/G, 9.01 은 뺌, 링크 = 서류 본문)
      · Yahoo RSS(feeds.finance.yahoo.com/rss/2.0/headline?s=) · Google 뉴스 RSS 영어('"영어 이름" stock when:2d', 이름 = fin_universe·fin_companies 에서 Inc. 등 뗌) · 한국어('"토스 이름" (주가 OR 실적 OR 주식) when:2d').
      국내 종목 = Google 한국어만. 출처마다 최신 15개, 브라우저 UA. 제목 앞 60자(영숫자·한글)로 겹침 제거, UNIQUE(symbol, url).
    하루 = 처음 본 한국 날짜(day) — '그날 새로 들어온 소식'. 기사 시각은 published(한국 시각). 처음은 3일, 그 뒤엔 지난 정리 6시간 전부터.
    나누기: youtube.textllm.text_llm(무료 LLM 통로, 종목마다 한 번, 미분류 최근 3일 30개까지) → 기사마다 tone 호재/악재/중립/무관 · strength 1~3 · topic(TOPICS 12) · title_ko · why · same_as(같은 사건 묶음),
      + headline(그날 이미 정리한 소식 포함 한두 문장 → fin_news_days). 모두 막히면 '미분류'로 두고 다음 정리 때 다시. 사라·팔라 문구는 버림. 원문은 옮기지 않음(제목·짧은 요약만).
    언제: scheduler 루프가 news.due()(RUN_HOURS 7·19시, fin_settings news_at.slot) 면 news.run_background() — 미분류가 남으면(무료 LLM 한도) 1시간 뒤 다시, 정리 때마다 6번까지(news_at.pending·retries). 종목마다 30개씩 3번까지 묻는다 — 자기 잠금, 다른 받기와 따로. 화면 [지금 모으기] POST /news/run.
    API GET /news?days(news.overview: 날짜 × 종목 good·bad·neutral·unsorted·other(무관 수)·headline, 같은 사건은 대표 아래 also, week = 최근 7일 호재·악재 수와 강도 합).
    화면: 금융 왼쪽 '내 돈' 아래 ④(옛 ④ 관계 그래프 자리). 최근 7일 칩(누르면 그 종목만) · 날짜마다 종목 카드(한 줄 요약 · 호재|악재 두 칸 · 중립/미분류 접기), 보기·강도·기간은 localStorage news:prefs.
      심층 분석이 있는 회사 이름 → window.finDossier.open. 계좌 종목이 드러나므로 MCP 도구는 만들지 않음. 120일 넘은 줄 지움.
  - 관계 그래프 화면 없앰 v43(병철 2026-11-11 '기업관계는 구조도는 제거하고, 그 관계만 기업분석 안에 삽입'): ④ 기업 관계(fv-graph · fin_graph.js · finance.js 의 그래프·관계 설명·후보·탐구 기록 화면) 지움 —
    지운 화면은 커밋 3c6401b 의 index.html·finance.js·fin_graph.js 에 있음. 표 fin_edges·fin_pairs, /graph·/edges·/relations-explain API, MCP 관계 도구, 정기 '기업 관계 탐구'는 그대로.
    ⑤ 심층 분석의 관계 칸 = 그림 없이 역할별 목록(fin_dossier.js drawRelations: 여러 겹 → 공급사 → 고객 → 경쟁사 → 제휴·합작 → 투자, /graph?center&scope=all), 줄마다 왜·근거,
    후보는 그 자리에서 무엇을·왜 고치기(PATCH /edges/{id}) · 근거 적고 채택/기각(POST /edges/{id}/decision — store.decide_edge, byeong 결정 note) · '후보도' 끄기 · 관계 직접 넣기(POST /edges, 후보로).
    칸 바로 가기에 '관계 목록'. 심층 분석이 없는 회사의 관계는 화면에서 볼 곳이 없음(MCP company_relations 로는 봄).
  - 화면 번호 다시 매김 v44(병철 2026-11-11 '금융 탭의 좌측 메뉴 위부터 아래까지 숫자 순서 수정해'): 왼쪽 메뉴의 위→아래 순서가 곧 번호.
    오늘 ① 아침 신문(paper) · 내 돈 ② 내 포트폴리오·바구니(portfolio) ③ 보유 종목 호재·악재(news) · 시장·산업 ④ 섹터 상대강도(sector) ⑤ 섹터 내러티브(narrative) ⑥ 거시경제(macro)
    · 기업 ⑦ 분기 실적 궤적(company) ⑧ 기업 심층 분석(dossier) ⑨ 리포트 대결(duel, v47) · 기록 ⑩ 판단 사슬(judgment) · 자료 ⑪ 유튜브 요약(youtube) — v47 에서 ⑨ 가 들어와 판단 사슬·유튜브가 하나씩 밀림. 처음 열리는 화면은 그대로 ② 내 포트폴리오.
    옛 번호 → 새 번호: ①포트폴리오→② · ②섹터→④ · ③실적→⑦ · ④호재·악재→③ · ⑤심층→⑧ · ⑥판단→⑨ · ⑦유튜브→⑩ · ⑧거시→⑥.
    **이 문서의 v43 까지 글에 나오는 번호는 옛 번호**(위 표로 읽는다). 코드 주석·화면 글·MCP 도구 설명의 '지금 화면' 번호는 새 번호로 고쳤고,
    없어진 화면의 이름표(옛 ④ 기업 관계 그래프, 옛 ⑦ 포트폴리오 구성기)는 그대로 둠. 화면을 더하거나 옮기면 index.html #f-views 와 이 표를 함께 고친다.
  - v56 리포트 대결 = 롱 진영 vs 숏 진영(병철 2026-11-19 '리포트 뿐만 아니라 여러 매체에서 나오는 검증된 의견들도 종합해서 롱뷰 숏뷰 정리 — 롱 보고서와 롱뷰 의견들 종합,
    숏 보고서랑 숏뷰 의견들 종합해서 대결. 의견들은 정확히 검증된 것으로'):
    새 파일 opinions.py — 대결을 붙일 때마다(run 의 0단계) 그 종목 의견을 모음. 의견 = 사람이 그 회사에 대해 직접 한 말(기자 요약·LLM 글은 아님).
      어디서: ① Yahoo Finance · Nasdaq 종목 피드 + fin_news 의 원문 주소 있는 기사 → 본문(reading.fetch_web_text, ART_MAX 14건, 회사 이름 2번 이상) → 따옴표 안의 말을 프로그램이 찾음(briefing._candidates)
        ② 아침 말말말(fin_briefing quotes, 이미 원문 대조됨) 중 이 회사 얘기 ③ 금융 유튜브(yt_notes 완료·금융) 자막에서 회사 이름 앞뒤 700자 → LLM 이 문장을 고름. Google 뉴스 링크는 본문을 못 읽어 안 씀.
      LLM(진행자 통로 — 구독 Claude 먼저, 8개씩 묶어 물음)은 누가·소속·이 회사 얘기인가·롱|숏|중립·근거 구절(cue)·번역·요지만 답함. 통과 여부는 프로그램이 일곱 가지로(_verify):
        원문 그대로(자막은 한글까지 살린 _flat 대조) · 이름(호칭 아님, 앞뒤 글·첫머리·제목에 있음) · 소속·직함이 문서에 있음 · 회사 이름/코드가 말이나 앞뒤 글에 · cue 가 말 안에 글자 그대로
        · 번역 대조(fidelity.problems 를 말 원문과만 + _strict_nums: 두 자리 이상 숫자는 원문 숫자여야 — fidelity 의 달 힌트 'market'→mar→3→300 이 통과시키던 구멍을 막음) · 60일 안.
      같은 말은 합쳐 '실은 매체 수', 한 사람 편마다 2개, 편마다 8개. 롱 → bull · 숏 → bear · 중립·회사 사람(insider) → bench(심판석 참고). 버린 까닭은 material.opinion_check.dropped_text.
    duel.py: 편 이름 롱 편·숏 편, 기울기 '롱 쪽·숏 쪽'(옛 '매수 쪽·매도 쪽'은 OLD_LEANS 로 읽음), 재료 번호 O = 검증된 의견, rounds.v = 3.
      여는 주장에 camp(진영 종합: view · pillars[point, backers] · split) — backers 가 그 편의 R·O 가 아니면 지우고, 받침이 없는 논지는 버림(_shape_camp). 심판 프롬프트에 두 진영 종합 + 의견은 사실과 맞을 때만 무게.
      의견 모으기가 막혀도 리포트만으로 대결은 붙임(errors 에 남김). stale() 은 그대로 리포트 기준(의견만 바뀐 종목은 [다시 붙이기]).
    화면 fin_duel.js: '두 진영 종합' 칸(심판 정리 아래), 재료 칸에 편마다 '검증된 롱뷰/숏뷰 의견'(원문 · 번역 · 요지 · 방향 근거 구절 · ✓ 검증 딱지 · 원문 열기) + 심판석 참고 의견 + '검증에서 버린 말' 집계.
    점검(2026-11-19, DB 사본 + 가짜 LLM): 이름 없는 호칭·지어낸 소속·말 안에 없는 cue·원문에 없는 숫자 번역이 버려짐, 지어낸 backers(O9·상대 편 번호) 지워짐, 화면을 헤드리스 크롬으로 그려 확인.
      실제 피드·본문 읽기(Nasdaq 은 막힐 수 있음)와 구독 Claude 분류는 첫 실제 대결에서 처음 — 화면 맨 위 집계 줄의 '못 읽은 곳'으로 확인.
  - v49 리포트 대결 다시 짬(병철 2026-11-15 '① 번역이 안 된 부분 ② 대결의 질이 좋지 못함 — 팔란티어의 주요 쟁점은 매출 성장 지속 · 중간선거로 정부 매출 감소 가능성 · fwd PER 정당화 가능성인데,
    핵심 근거를 서로 논박하지 않고 각자 할 말만 함 ③ 더 많고 더 우수한 LLM 이 오케스트라에 접근할 방법'):
    duel.py v2(rounds.v = 2) — 쟁점 중심, LLM 여덟 번: ① 쟁점 정하기 _frame_prompt(진행자 — 병철이 적은 쟁점 fin_duel_issues 를 글자 그대로 맨 앞에, 나머지를 리포트에서 더해 ISSUE_MAX 5개까지, 쟁점마다 한국어·영어 검색어)
      → 쟁점마다 Google 뉴스 최근 45일 기사 5건(issue_news, 번호 X) → ② 여는 주장 2(쟁점마다 claim + '핵심 근거 하나' core + because) → ③ 논박 2(_attack_prompt — 자기 주장을 되풀이하지 말고 상대의 core 자체를: target·attack·ask·concede)
      → ④ 방어 2(_defend_prompt — 겨냥당한 곳과 물음에 직접 답, holds 버팀|흔들림|무너짐을 스스로) → ⑤ 심판(쟁점마다 bull_core·bear_core 상태, clash 실제로 부딪친 곳, evidence, lean, check + summary·blind).
      재료에 ⑧ 심층 분석 발췌(가장 새 완성본의 재무·가치평가·위험·사업·해자·애널리스트 칸 앞 1,500자씩, 번호 D)를 더함. 한국어가 아닌 답은 버리고 다음 통로에(_ko_ok — 50자 넘는 글의 한글 비율 20% 미만, 영어 검색어 find_en 은 빼고 봄.
      2026-11-14 팔란티어 대결의 매수 편 반박이 groq gpt-oss 의 영어 글이었음). 통로: 두 편·진행자·심판 모두 구독 Claude 가 먼저, 안 되면 mistral / gemma / openrouter (config finance.json "duel_prefer" 로 바꿈).
      내 쟁점: 표 fin_duel_issues(symbol, issues JSON) · PUT /duel/{symbol}/issues · 화면 '내가 보는 쟁점' 칸(한 줄에 하나, 5개까지). PLTR 은 병철이 채팅에서 말한 세 쟁점을 처음 한 번 넣어 둠(SEED_ISSUES).
      화면 fin_duel.js: 쟁점 하나 = 한 칸 — 편마다 답 → 핵심 근거(심판이 본 상태 딱지) → 상대의 논박(겨냥한 곳·물음) → 방어(스스로 본 상태), 맨 아래 심판. 예전 방식(v 없음) 대결은 '다시 붙이기' 안내만.
      알려진 빈틈: 정부 부문 매출처럼 fin_reports 에 없는 숫자는 심층 분석 발췌·쟁점 기사에 있을 때만 쓸 수 있음(없으면 심판의 blind 에 뜸).
    더 많은 LLM(v49): youtube/textllm.py — ① claude_once(): AI 대화창과 같은 구독 엔진(claude-agent-sdk + CLAUDE_CODE_OAUTH_TOKEN)을 도구 없이 한 번 불러 JSON 을 받음. text_llm(prefer="claude") 인 곳만 씀(지금은 리포트 대결),
      구독 사용량을 쓰므로 기본 순서에는 없음. 모델은 config ai_providers.json "text_claude_model"(없으면 구독 기본). ② _order(): free_channels 에 더한 통로 가운데 키가 있는 것은 순서에 안 적어도 Gemini 앞에 저절로 낌.
      ③ config free_channels 에 nvidia(NVIDIA_API_KEY) · cerebras(CEREBRAS_API_KEY) · cohere(COHERE_API_KEY)를 더함 — 키를 .env 에 넣으면 호재·악재·내러티브·사전 정리·신문·렌즈가 모두 쓰게 됨(config/무료_LLM_설정방법.txt 6번).
      아직 실제로 불러 보지 못함(키가 없음 · claude_once 는 노트북에서만 돎) — 첫 대결의 '쓴 모델' 줄에서 확인.
  - v48(병철 2026-11-15 '휴장일에는 신문 작성하지 마, 대신 휴장일 이후 첫 거래일에는 휴장일에 있던 이슈까지 전부 확인 … 내러티브의 지속 기간과 설명을 통합해 섹터별로 구분하고 열고 닫기 …
    구체적인 설명은 팝업창으로 … 수명 글이 줄 중간에서 끊기지 않게'):
    휴장일: closes.is_kr_trading_day(d) — 한국 증시가 쉬는 날(토·일 + KR_HOLIDAYS 손으로 적은 공휴일·연말 휴장, 2026-12 ~ 2027) 이 아니면 거래일. 임시공휴일 등은 config finance.json
      "kr_holidays"(더함) · "kr_trading_days"(뺌). closed_days_before(d) = 바로 앞에 이어진 휴장일들. ※ '휴장일'을 한국 달력으로 읽었다 — 토요일 아침(미국 금요일 장 마감 뒤)에도 신문을 내지 않고 월요일 호가 담는다.
      paper.due()·waiting(): 오늘이 휴장일이고 오늘 호가 없으면 내지 않음(화면 [오늘 호 지금 만들기]로는 낼 수 있음). briefing.due()·waiting(): 휴장일에는 사전 정리도 쉼. 호재·악재(news)·내러티브(narrative)·유튜브는 날마다 그대로 모음.
    휴장 뒤 첫 거래일: paper 의 since = 지난 호 마감(바닥 4일 → BREAK_MAX_DAYS 7일), data.after_break{days, since}. briefing._since = 평소 범위(_since_base)와 지난 신문 마감 가운데 더 이른 때부터.
      Google 뉴스 검색을 when:1d → when:{_span_days}d, 검색어마다·갈래마다 자료 수를 두 배로. 사전 정리·사건·신문 프롬프트에 '휴장일(○~○) 동안의 일도 날짜를 밝혀 빠짐없이'(_break_note). 신문 머리에 '휴장일 동안의 소식 포함'.
    산업면(fin_paper.js sectorBlocks): 따로 있던 '내러티브 수명' 상자와 섹터 기사를 합쳐 섹터 하나 = <details class="ppsec">(이름줄을 누르면 접고 펼침, 상태는 브라우저에 기억 ppsec:<ETF>, [모두 펼치기]·[모두 접기]).
      이름줄에 ETF 5거래일 · 우호/비우호/혼조/잠잠 개수. 안에 섹터 기사 → 우호 · 비우호 · 혼조 · 잠잠해진 이야기(수명 목록에는 있는데 이번 호 기록이 없는 것). 이야기 한 줄 = 이름 버튼 + 흐름·열기 + 띠,
      수명은 그 아래 따로 한 줄(.pplifeline — 테두리 딱지를 없애 줄 중간에서 꺾이지 않음). 이름을 누르면 <dialog id="pp-dlg"> 팝업: 무슨 이야기인가(summary) · 그날 기록(today) · 수명 · 근거 링크.
      narr_life.sector_names(ETF → 한국어 이름)를 서버가 실어 줌. ⑤ 섹터 내러티브는 맨 위 수명 패널을 없애고 카드마다 수명 한 줄(lifeOf).
  - v47(병철 2026-11-13 '모든 호재 악재 혼조를 각 종류마다 모아서 … 말말말은 발췌라 맥락을 이해 못 하겠어 … 히트맵을 우선으로 … 엇갈린 보도는 최신을 게시하되 반대 보도도 누르면 …
    내러티브가 얼마나 지속되고 있는지, 사라졌다 다시 생긴 것도 … 무료 LLM 을 1 wepoll 2 김단테 3 모건스탠리, 7시 부근 wepoll 생방송이 꼭 당일 조간에 … 매수리포트와 매도리포트의 대결은 신문 말고 따로'):
    화면 번호: 기업 묶음에 ⑨ 리포트 대결(duel)이 들어와 판단 사슬 ⑨→⑩ · 유튜브 요약 ⑩→⑪ (index.html #f-views).
    신문 화면(fin_paper.js · fin_daily.css, 주소 ?v=47a):
      - 종류별로 모아 읽기 trio(): 밤사이 사건 = 호재 | 악재 | 혼조·불확실(dir 엇갈림·불확실) 세 단, 말말말 = 호재로 읽히는 말 → 악재 → 혼조(위아래), 기업면 = '주가를 올린 호재/내린 악재'와 새 소식을 호재·악재 두 단(ppduo),
        섹터 내러티브 = 우호 → 비우호 → 혼조 묶음. (style.css 의 .who 너비 3px 가 말말말 직함을 한 낱말씩 꺾던 것도 고침)
      - 히트맵을 시세판 바로 아래 '시장 지도 — 오늘의 분위기'로 올림(지도 읽기 기사 market_map 도 함께). 산업면에는 섹터 ETF 그래프 + 내러티브 수명 + 섹터 기사.
      - 엇갈린 보도: 사건 머리는 가장 새 보도, 그 아래 <details class="ppalt clash"> 를 누르면 versions(보도 갈래마다 시각·방향·근거 링크, 새 것부터). 엇갈리지 않은 묶음도 '같은 사건을 다룬 다른 보도 N건 보기'.
      - 아침 방송가: 우선 채널 방송(channels)을 순위 딱지와 함께 먼저, 그 밖의 방송·매체, 오늘 한국장에서 볼 것. 추가판이면 '추가판 HH:MM' 줄, 위폴이 못 들어갔으면 그 사실을 적음.
    briefing.py:
      - 발언 그대로에 맥락: 후보마다 앞뒤 글 QUOTE_CTX 170→260자 + 기사 첫머리 QUOTE_LEAD 500자를 주고, about(그 기사가 다루는 일 2문장 — 한 기사에 한 번) · who_is(누구이고 왜 무게가 있나) ·
        context(어떤 자리·어떤 얘기 끝에) · ko(대명사가 가리키는 것을 [대괄호]로) · point(그 말로 주장하는 바 2문장) · means(시장에는 무슨 뜻) · tone(호재|악재|혼조 — 말한 사람의 낙관·비관 stance 와 따로)을 받음.
        후보는 기사마다 QUOTE_CANDS 12개를 QUOTE_BATCH 6개씩 나눠 물음(프롬프트가 groq 6,000자 안에 들게). 'the chairman'·'he' 처럼 이름이 아닌 호칭뿐이면 버림(GENERIC_WHO). 화면은 한 사람이 한 기사에서 한 말을 한 카드로.
        옛 호(맥락 칸 없음)는 그대로 보이고 '사전 정리 다시'를 누르라는 줄이 뜸.
      - 사건 편집 데스크 _desk: 묶인 보도를 버리지 않고 versions 로 둠. conflicts 가 가리킨 보도가 다른 묶음에 있으면 그 묶음을 통째로 합치고, 가장 새 보도(when)를 머리로(what·why·dir·when·latest_n),
        conflict = 무엇이 다른지 한 문장(번호 괄호는 지움). desk.conflicts = 엇갈린 사건 수.
      - 한국 아침 방송 kr_morning: _videos 가 우선 채널(youtube.store.prio_map — 위폴 0 · 김단테 1 · 모건스탠리 2) 영상을 맨 앞에, 요약 1,400자 · 주장 10개 · 방송 순서(sections 14개)까지 줌(★n순위 표시).
        body 에 channels[{who, prio, rank, title, said(6~9문장, 방송 순서대로), takeaways, n}] · priority(자료에 든 우선 채널 영상) · top_ok(위폴 오늘 아침 방송이 들어갔나).
      - 위폴 아침 생방송 기다리기: 방송은 한국 7시대에 시작해 9시쯤 끝남(2026-11 영상들의 올린 시각 08:44~08:59 KST = 끝난 시각). youtube.store.morning_pending 이 waiting 이면
        kr_morning 을 PRIORITY_WAIT_UNTIL(10:15)까지 미룸(prio_waiting · waiting). 그보다 늦게 들어오면 LATE_UNTIL(15시) 전까지 kr_morning 을 다시 씀(top_ok 가 false 이고 요약이 끝났을 때, 5분 간격).
    paper.py: WAIT_MIN 75→80(10:15 + 여유). 추가판 _late_broadcast: 신문에 실린 kr_morning 에는 top_ok 가 없는데 새 정리본에는 있으면 due() 가 다시 깨워(SUPPLEMENT_UNTIL 15시 전)
      build() 가 data.briefing.kr_morning 을 바꿔 끼우고 data.supplement{at, what} 을 적은 뒤 '산업 · 경제 · 방송가' 면만 다시 씀(write_story 는 다시 쓰다 실패하면 먼저 쓴 글을 그대로 둠).
      재료에 narr_life(내러티브 수명) · 내러티브마다 life{status, text}. _brief 에 '[내러티브 수명]' 구획 · 사건의 엇갈린 보도 표시 · 발언의 자리·요지 · 우선 채널 방송(★). 섹터 기사는 수명을 밝히게, 방송가 기사는 우선 채널 순서대로 6~10문장.
      새 그림 검사(_pic_ok)는 youtube.store.hold_others() 동안 미룸(Gemini 요청을 아낌). scheduler: 7~11시와 위폴을 기다리는 동안(15시 전) 5분마다 확인.
    narrative.py persistence() — 내러티브 수명(계산만): 기록일 = fin_narr_log 에 한 줄이라도 있는 날. 내러티브마다 first_day · last_day · n_days(언급된 날) · span_logs · streak(마지막 언급에서 거슬러 기록일을 거르지 않고 이어진 날)
      · runs(끊긴 구간 수) · gap · away · flips(방향이 바뀐 횟수) · strip(최근 30기록일 띠) · status: 다시 등장(기록일 RETURN_GAP 2일 넘게 끊겼다가 최근 RETURN_RECENT 5기록일 안에 돌아옴) | 이어짐 | 새로 등장 | 잠잠 | 식음(14일).
      life_line() = 한 구절. overview() 에 life 를 실어 ⑤ 섹터 내러티브 맨 위 '이야기의 수명' 패널에도 보임. 기록이 2026-11-11 부터라 며칠 동안은 '다시 등장'이 안 나옴(화면에 밝힘).
    ⑨ 리포트 대결 duel.py · fin_duel.js · 표 fin_duels(대결 한 번 = 한 줄, material · rounds JSON, 400일): 보유 종목(ETF 제외)마다 fin_views(scope 기업)를 매수 편(관점 긍정) · 매도 편(부정) · 심판석 참고(중립·혼합)로 나눔
      (REPORT_DAYS 240일 안, 편마다 6건, 리포트 뒤 주가 since_pct = 그날 종가 → 최근 종가). 재료 번호 R(리포트) · N(fin_news 최근 30일 호재/악재 7건씩) · F(사실: 주가 1·3·6개월 · fin_reports 최근 4분기 매출·이익률·EPS · 다음 실적 발표).
      무료 LLM 다섯 번: 여는 주장 2(매수 편 mistral · 매도 편 gemma — thesis · points[{claim, because, src}] · weak) → 반박 2(rebuttals[{to, reply, src, concede}] · strongest)
      → 심판 1(openrouter — issues[{issue, bull, bear, evidence, lean: 매수 쪽|매도 쪽|팽팽|아직 모름, check}] · summary · blind · tally). 한 편에 리포트가 없으면 기사만으로 세우고 no_reports.
      언제: 화면 [이 종목 대결 붙이기] · [새 리포트가 들어온 종목 붙이기](stale = 양쪽 리포트가 있는데 아직 안 붙였거나, 마지막 대결의 latest_view_id 보다 새 견해가 들어온 종목) · 자동 저녁 21시 뒤 하루 한 번 2종목까지(scheduler).
      API GET /duel · GET /duel/{symbol}?id= · POST /duel/{symbol}/run · POST /duel/run. 규칙: 사라·팔라 없음(_ADVICE 로 거름), '누가 이겼다'가 아니라 쟁점마다 근거의 기울기와 확인할 것, 결정 기록 없음, MCP 도구 없음(계좌 종목).
      매도 리포트가 없는 종목(2026-11-13: MSFT · GOOGL · META · MRK)은 Claude 에게 '○○ 매도 리포트 찾아줘'(MCP add_market_view, stance 부정)로 더해야 제대로 된 대결이 됨.
    유튜브 우선 채널·아침 길 비우기·Gemini 요청 남겨 두기는 docs/modules/youtube.md v47.
    점검(2026-11-13, DB 사본 + LLM 흉내): _desk 묶기·엇갈림 합치기, make_quotes(이름 없는 호칭 버림·맥락 칸 저장), kr_morning channels, persistence, 신문·대결 화면을 헤드리스 크롬으로 그려 확인. 실제 무료 LLM 으로 도는 것은 다음 아침 호에서 처음.
  - 조간 신문 v46(병철 2026-11-12 '기사의 정보가 빈약해 — 섹터 정리는 finviz 종가 히트맵으로, 야간에 있던 주식 시장에 영향을 미칠 만한 사건들 전부, 미국에서 누군가가 시장에 대해 남긴 코멘트를 그대로 · 인터뷰에서 한 말들 전부'):
    시장 지도 heatmap.py: finviz 지도가 쓰는 종목별 하루 등락률(/api/map_perf.ashx?t=sec) + SPY 보유 비중(SSGA 가 매일 올리는 xlsx, 3일마다 · fin_settings spy_weights) →
      build() = 섹터마다 perf(비중 평균)·weight·오른 종목 수·끌어올린/끌어내린 종목·tiles. 그림은 finviz 화면을 떠 오지 않고 그 숫자로 다시 그린 지도(fin_paper.js heatmap SVG, 색 = 등락률 · 칸 크기 = 비중),
      누르면 finviz 원래 지도. 미국 장이 열려 있을 때 만들면 live=True('장중'). 신문 '산업'면 머리 그림 + 섹터 표 + 기사 story.market_map. 비중을 못 받으면 칸 크기를 같게.
    밤사이 사건 briefing 'events': EVENT_GROUPS 3분야(macro 경제지표·연준·금리·환율·원자재 / policy 정책·정치·지정학·규제 / corp 기업 실적·가이던스·인수합병·제품·시간외) —
      분야마다 Google 뉴스 RSS 검색어(+ corp 는 CNBC·Yahoo·MarketWatch 직접 피드) 50건까지, 4,000자씩 잘라(CHUNK_CHARS — 프롬프트가 짧아야 groq 도 받음) 묶음마다 먼저 쓸 통로를 돌려(ROTATE) 물음.
      사건 = {what, cat(EVENT_CATS), why, dir 호재/악재/엇갈림/불확실, who, when(근거 기사 가운데 가장 늦은 시각), n[]}. 근거 번호가 없는 것은 버림.
      v46.2 편집 데스크 _desk: 분야·묶음이 달라 따로 뽑힌 같은 사건을 LLM 한 번으로 묶고(근거 번호 합침, merged = 묶인 수) 시장에 큰 것부터 세움, 엇갈린 보도는 conflict. 못 묶으면 새 것부터 그대로.
    발언 그대로 briefing 'quotes'(experts 를 대신함 — experts 는 quotes 가 없을 때만 화면에): 문서 = ARTICLE_FEEDS(CNBC 4갈래 · Yahoo Finance · MarketWatch · 연준 연설) 본문(reading.fetch_web_text)
      + QUOTE_CHANNELS(CNBC Television · Bloomberg Television · Yahoo Finance, config finance.json "quote_channels") 영상 영어 자막(textllm.fetch_subs). 제목이 시장 글(MARKET_HINT)이고 생활·개인 재무 글(SKIP_HINT)이 아닌 것, '누가 말했다' 냄새(QUOTE_HINT) 먼저.
      v46.2: 기사는 본문 14,000자에서 따옴표 안의 말(30~300자, 낱말 5개 이상)을 프로그램이 모두 찾고(_candidates — 그대로임이 보장됨) LLM 은 후보마다 누가(who·org·role)·번역(ko)·맥락·stance·topic 만 붙임(기사당 후보 8개, 24편까지).
      자막·연설문은 따옴표가 없어 LLM 이 고르고 _verbatim(문서에 그대로 있나)으로 검사, 닫는 따옴표 뒤 글은 잘라 냄. 어느 쪽이든 who 가 문서에 있어야 함(_named). 한 대목 300자까지, 같은 말은 한 번.
      2026-11-12 확인: 영상 자막은 youtube-transcript-api 가 IpBlocked 로 막혀 0편(기사 본문에서만 나옴) — 풀리면 저절로 들어옴.
    언제: events 7:30 · quotes 7:35(30분까지) · us_wrap 7:45 · kr_morning 8:40. 모든 통로가 쉬면 40초 쉬고 다시(_ask, 갈래마다 BUDGET_MIN 안에서).
    기사 분량 v46.2: 한 번에 다 쓰게 하니 글이 짧아져(머리기사 700자) 면마다 따로 씀 — paper.PARTS: front(1면 머리기사, openrouter) · night(밤사이 뉴욕·시장 지도, gemma) · biz(기업면, mistral) · econ(산업·경제·방송가, openrouter).
      면마다 필요한 재료 구획만, 구획마다 글자 수를 정해 줌(BRIEF_CAPS · _trim — 재료 3만 자를 통째로 여러 번 주면 무료 LLM 분당 한도 429 에 걸림). 지시문에 '문장 수를 꼭 채우라'.
      쓴 글자 수가 min_chars 에 못 미치면 다른 통로(alt)에 한 번 더 묻고 더 긴 쪽을 실음(gemma 는 문장 수를 줘도 700~900자로 줄여 씀). 못 쓴 면은 story.missing — 같은 재료(for_cutoff)면 다음에는 그 면만 다시 쓰고,
      45분 뒤 자동으로 다시(STORY_TRIES 까지). 머리기사 10~14문장 · 종목 6~9문장 · 뉴욕 증시·경제 7~10문장 · 시장 지도 6~9문장. front 를 못 쓰면 기사 없음(재료만),
      다른 면을 못 쓰면 story.missing 에 적고 그 면만 재료로. model 칸에는 쓴 모델을 모두.
    그 밖: [만들기]를 누르면 아직 안 돌린 사전 정리부터 하고 신문을 씀 · 토스가 지난 거래일 봉을 못 준 종목은 closes.yahoo_sessions 로 메움.
  - 조간 신문 v45(병철 2026-11-11 '① 내 계좌는 거래일 종가 기준 ② 상단 지표는 전부 지난 거래일 종가 ③ 실제 신문과 유사하게, 사진도 — 금융데이터·통계 장표만, 인물만 나온 것은 금지
    ④ 9시에 내는 이유 = 그 전에 한국 방송·유튜브의 미국 시장 정리·전문가 초빙 방송과 밤사이 미국 전문가 코멘트를 확인하려는 것 — 신문 전에 유튜브·매체 정리본을 다른 LLM 들이 미리 처리'):
    종가판 closes.py: 기준일 ref_us(끝난 지난 미국 정규장 — SPY 일봉 · perf.close_kst) · ref_kr(끝난 지난 한국 장 15:30). board() = 미국 지수(store.index_quotes, ETF 로 이은 추정은 '추정' 표시)
      · 코스피·코스닥·원/달러(토스 일봉, 장중 봉 뺌) · 미국채 2년·10년·금리차(미 재무부 일별 수익률 곡선 CSV — FRED 는 하루 늦음) · VIX ^VIX · 필라델피아 반도체 ^SOX · 달러 인덱스 DX-Y.NYB
      · WTI CL=F · 브렌트 BZ=F · 금 GC=F (Yahoo 일봉 chart API — 선물은 '(선물)'이라고 이름에 적음, 달러는 FRED 넓은 범위 지수가 아니라 ICE 달러 인덱스). 재무부·Yahoo 가 막히면 markets 의 FRED·토스 값으로 대신하고
      날짜가 기준일보다 오래면 late=True(화면 † 와 '○일 종가', LLM 재료에 '기준일보다 오래된 값'). account(sessions) = 계좌 기록의 수량 × 종목 일봉 지난 거래일 종가 →
      하루 등락률 Σ수량×(종가−전 종가)/Σ수량×전 종가 · 매수가 대비 Σ수량×종가/Σ수량×평균 매수가−1(통화 기준, 환율 변동 제외) · 종목별 종가·등락·매수가 대비·비중. 금액·수량은 내보내지 않음.
      수량은 계좌를 마지막으로 읽은 때 것(장 마감 뒤 매매가 있으면 어긋남). paper._companies 가 일봉을 먼저 받고(fetch=True) 이 값을 씀 — 예전 호(basis 없음)는 화면이 '기록 시각'으로 보여 줌.
    아침 사전 정리 briefing.py · 표 fin_briefing(day × kind): us_wrap 밤사이 미국 시장(뉴욕 증시 마감 기사 + 종가판 숫자 → headline·summary·drivers·movers, 먼저 쓸 통로 gemma)
      · experts 미국 전문가 코멘트(전략가·애널리스트·연준 인사 발언 기사 → voices[who·org·said·stance 낙관/신중/비관/중립·topic·n]·summary, mistral)
      · kr_morning 한국 아침 방송·매체(어제 15시 뒤 끝난 금융 유튜브 요약 yt_notes + 한국 아침 시황 기사 → headline·summary·points[who·what·n]·kr_watch·split, openrouter).
      자료 = Google 뉴스 RSS(QUERIES, when:1d, 제목·요약만, 미국 것은 지난 미국 장 마감 3시간 전 뒤 것) 40건까지. textllm.text_llm(prefer=…) — 그 통로가 쉬면 나머지 순서로(누가 썼는지 model 칸).
      검사 _shape: 근거 번호 n 이 있어야 하고, 발언·points 는 who/org 의 낱말이 그 자료 글(제목·요약·채널·출연자)에 실제로 있어야 함(_named — 지어낸 발언 버림), 사라·팔라 문구 버림.
      언제: us_wrap·experts 8:15, kr_morning 8:40(오늘 4시 뒤 들어온 금융 영상이 아직 요약 중이면 9:10 까지 기다림). 호재·악재·내러티브가 도는 동안은 기다림. 못 쓴 갈래 10분 뒤 다시(4번).
      paper.due 는 briefing.waiting() 이면 기다림(WAIT_MIN 45분까지). scheduler 는 7~10시에 5분마다 확인. 유튜브: channels.due 가 5~9시에 금융·자동 채널을 20분마다 확인(MORNING).
      API GET /briefing?day · POST /briefing/run?force. 화면 [사전 정리 다시].
    신문 재료에 briefing(정리본) · figures(그림) 추가. 기사 story 에 wallstreet{title,body} · broadcast{title,body} · figures[{id, place, caption}] 추가(place = lead·wallstreet·macro·broadcast·company:종목·sector:ETF, 목록에 있는 id 만).
    그림 figures(): ① own — orchestra 숫자로 직접 그리는 장표(own:moves 내 종목 지난 거래일 등락 막대 · own:index S&P 500·나스닥 60거래일 선 · own:sectors 섹터 ETF 20거래일 막대, 화면이 SVG 로 그림)
      ② yt — yt_charts '완료' 중 chart_type 이 슬라이드 글·기타·지도가 아닌 것(최근 3일, 내 종목이 나온 것 먼저) ③ macro — macro_items 의 공식 기관 그림(최근 7일).
      ②③은 싣기 전에 _pic_ok 가 Gemini 로 한 장씩 봄(is_chart 이고 person 이 아니어야 — 구석의 작은 화면 속 사람도 탈락). 결과는 fin_paper_pics(src, ref, ok, why)에 남겨 다시 묻지 않음.
      검사를 못 하면(한도) 그 그림은 그 호에 싣지 않음. 한 호에 바깥 그림 4장까지(PIC_MAX), 새 검사 8장까지.
    화면 fin_paper.js · fin_daily.css(신문 판형): 제호(양쪽 귀 = 오늘 한 줄 · 내 계좌 종가 기준) → 시세판(지난 거래일 종가, † = 늦은 값) → 1면 머리기사(큰 제목 · 부제 · 사진 · 첫 글자 크게) + 옆단(오늘 볼 것 · 일정)
      → 면 '밤사이·아침'(밤사이 뉴욕 | 아침 방송가, 아래 말말말 3단) → '기업'(등락 그래픽 + 2단 기사) → '산업' → '경제' → '오늘의 장표'(남은 그림) → 시세표(종가·하루·지수 대비·매수가 대비·비중).
      index.html 의 fin_daily.css · fin_paper.js · fin_news.js 주소에 ?v= 를 붙임(브라우저가 옛 파일을 쥐고 있어서 — 화면 파일을 고치면 이 값을 바꾼다). 신문 머리를 <header> 로 쓰면 style.css 의 header{sticky} 에 걸림 → div.
    점검(2026-11-11 저녁, 직접 돌림): 종가판 16칸 모두 기준일(미국 11/10 · 한국 11/11) · 사전 정리 3갈래가 서로 다른 모델(gemma · groq gpt-oss · gemini)로 끝남 · 유튜브 장표 2장은 사람이 보여 탈락(싣지 않음).
  - 호재·악재 v44(병철 2026-11-11 '이미 과거에 제기된 내용이면 모으지 말고, 주가 상승에 기여했다고 평가되는 호재와 하락에 기여했다고 평가되는 악재를 핵심 호재 악재로 정리'): news.py
    재탕 거르기(두 겹): ① _save_new — 제목(_title_key 60자)이 그 종목의 최근 45일(TITLE_DAYS) 소식과 같으면 LLM 에 묻지 않고 tone '재탕' + repeat_of(SEC 공시는 제목이 틀에 박혀 있어 뺌).
      ② classify — 프롬프트에 '이미 정리한 과거 소식'(_past: 최근 30일 PAST_DAYS · 대표 기사 40개 PAST_MAX, P번호)을 주고 기사마다 old=P번호(같은 사실·주장을 다시 전함) → '재탕' + repeat_of.
      같은 주제라도 새 숫자·새 결정·새 사건이면 새 소식(old 0). 대표가 재탕이면 그 아래 same_as 묶음도 재탕. 무관은 그대로 무관.
      화면·집계·한 줄 요약에서 빠지고, 종목 카드에 '재탕이라 뺌 N' + 펼치면 무엇을 뺐고 먼저 나온 소식이 무엇인지(잘못 뺐는지 확인용).
    핵심 호재·악재(attribute — run 끝에 한 번, 모든 종목을 LLM 한 번에): _sessions(종목 일봉 fin_ohlc · 기준 지수 SPY/국내 069500, 끝난 장만)에서 '크게 움직인 날'
      (등락 ±1.5% MOVE_MIN 이면서 지수보다 같은 방향 0.7%p EXCESS_MIN 이상, 또는 등락 ±1% 이면서 지수보다 1.5%p 이상)을 찾고, _match 로 소식을 거래일과 짝지음
      (소식 뒤 처음 끝난 정규장 — perf.close_kst. 갈래 '주가 움직임' 기사는 직전에 끝난 장도, 20시간 안). 오른 날엔 호재·내린 날엔 악재 후보(최근 10일, 대표 기사, 거래일마다 12개까지)를
      _key_prompt 로 물어 '그 움직임에 기여했다고 평가할 수 있는 것'(거래일마다 3개까지 KEY_PER_SESSION)만 key=1 · key_why · key_by(모델) · tday · move · excess · key_at.
      LLM 이 막히면 규칙(강도 2 이상 2개)으로 임시 key_by='규칙' — 3시간 뒤부터 다음 정리 때 다시 묻는다. 크게 움직인 날과 안 맞은 소식은 key=0 으로 결론, 다음 장이 안 끝난 소식은 다음에.
      새로 따질 소식이 없으면 LLM 을 안 부름. '기여했다고 평가'는 시각이 맞고 기사들이 이유로 꼽는다는 뜻이지 인과 증명이 아님(KEY_NOTE 를 화면에 적음).
    칸 더함(ALTER, 기존 줄 보존 — news._conn 의 NEW_COLS): fin_news.repeat_of · tday · move · excess · key · key_why · key_by · key_at. news_at 에 key(고른 수·방법)·done[].old(재탕 수).
    API GET /news 에 key(key_view: 종목마다 최근 7거래일 등락 sessions + 주가를 올린 호재 good · 내린 악재 bad) · key_note, days[].symbols[].repeats.
    화면 ③ 맨 위 '핵심 호재 · 악재' 칸(등락 띠 — 굵은 칸이 크게 움직인 날 · 두 칸 목록 · 거래일 등락과 왜 · 고른 방법). 스타일 fin_daily.css.
    v44.1(2026-11-11 점검): ① paper._conn·narrative._conn 이 news._conn 을 먼저 불러 fin_news 새 칸을 더함(서버를 켠 뒤 ③ 을 안 열면 신문이 'no such column: key_why' 로 멈췄음).
      ② 이름만 같은 다른 회사(META ← '메타랩스')가 핵심 호재로 뽑힌 것을 확인 — _key_prompt 에 '이름만 비슷한 다른 회사는 고르지 말 것', 화면 핵심 줄마다 [이 회사 소식 아님]
      (POST /news/{id}/irrelevant → news.mark_irrelevant: 그 소식과 same_as 묶음을 tone '무관' · key 0 · key_by '직접'). 이미 쓰인 그날 한 줄 요약(fin_news_days)은 그대로 남음.
  - 섹터 내러티브 v44(병철 2026-11-11 '현재 시장에서 도는 내러티브를 여러 기사들이나 보고서를 보고서 지속적으로 업데이트하는 프로그램 … 내가 보유하고 있는 종목이 포함된 섹터에 대해서'): narrative.py
    내러티브 = 시장이 어떤 섹터를 사고파는 이유로 되풀이하는 이야기(단발 소식 아님). 방향 stance 우호/비우호/혼조 · 흐름 trend 강해짐/유지/약해짐/뒤집힘/새로 등장 · 열기 heat 1~3.
    섹터: my_sectors — 계좌 종목(ETF 뺌)의 GICS 섹터(fin_universe.sector → SECTORS 의 ETF 코드, 없으면 fin_companies.sector, config finance.json "narrative_sectors": {"종목": "XLK"} 가 먼저). 모르면 unknown 으로 화면에 적음.
    자료(gather, 섹터마다 45개까지): Google 뉴스 RSS(SECTORS 의 en·kr 검색어 + 세부 업종 SUB_QUERIES + config "narrative_queries": {"XLK": {"en": [], "kr": []}}, 검색어마다 10개, when:2d, 제목만)
      + 보유 종목 소식(fin_news 강도 2 이상 호재·악재) + 애널리스트 견해(fin_views 그 사이 것) + 유튜브 장표(yt_charts 의 sectors·tickers 가 닿는 것, 영상 속 주장으로 표시).
    update_sector: 섹터마다 LLM 한 번(textllm). 추적 중인 내러티브(최근 60일 · 최근 기록 3개)와 다른 섹터의 내러티브 이름을 함께 줘서 같은 이야기를 새로 만들지 않게(한 내러티브가 여러 섹터에 걸칠 수 있음 — 기록은 섹터마다).
      답: id(기존 번호 또는 0) · name · summary · stance · trend · heat · today(그날 어떻게 움직였나) · evidence(자료 번호) · tickers. 근거 없는 것·사라팔라 문구는 버림, 근거 1개면 heat 1, 새 것은 이름·설명 필수.
      같은 날 다시 살피면 그날 기록에 잇고(today 덧붙임 · 근거 합침 · heat 큰 쪽).
    표 fin_narratives(id · name · summary · sectors JSON · tickers JSON · first_day · last_day) · fin_narr_log(narrative_id × sector × day: stance · trend · heat · today · sources JSON · model). 400일. 14일 조용하면 화면에서 '식음'.
    언제: scheduler — narrative.due()(RUN_HOURS 8·20시, fin_settings narr_at.slot, 호재·악재 정리가 도는 동안은 기다림, LLM 이 막힌 섹터가 있으면 1시간 뒤 4번까지). 섹터 ETF 일봉도 이때 받음(ensure_ohlc).
    API GET /narratives?days(섹터마다 narratives: latest · history · strip 14일 띠 · cooled · other_sectors, etf_moves = ETF 5·20거래일 vs SPY, queries) · POST /narratives/run.
    화면 ⑤(fin_narrative.js): 섹터 패널 → 내러티브 카드(이름 · 방향 배지 · 흐름 · 열기 · 14일 띠 · 설명 · 오늘 기록 · 근거 링크 · 지난 기록 펼치기), 식은 이야기는 접어 둠. MCP 도구 없음(계좌 종목이 드러남).
  - 아침 신문 v44(병철 2026-11-11 '매일 추합된 정보들 — 기업·섹터·거시경제 — 을 신문처럼 쭉 읽기 편하게 매일 아침 9시에 그 이전까지의 정보 종합해서'): paper.py
    한 호 = 재료(data, LLM 없이 조회) + 기사(story, 무료 LLM 한 번). 범위 = 지난 호 마감(since, 없으면 24시간 전 · 4일 넘게 비었으면 4일 전) ~ 이번 마감(cutoff = 만든 시각, 보통 09:00).
    재료 gather: 시세판(store.index_quotes 지수 + markets.overview 의 MARKET_IDS + 계좌 하루 등락률 — 금액·수량은 넣지 않음) · 보유 종목마다(최근 5거래일 등락 · fin_news_days 한 줄 ·
      핵심 호재·악재(key_at 이 범위 안) · 새 호재·악재 강한 것 4개씩과 개수 · 재탕·미분류 수 · 다음 실적 발표) · narrative.recent(범위 안에 적히거나 고쳐진 기록) ·
      거시(macro_briefs 분야별 최신 한 줄 45일 안 · macro_items 새 자료 · watch 중 10일 안 날짜) · 금융 유튜브 요약(yt_notes) · 새 견해(fin_views) · 일정(실적 발표 14일 안 + watch) · counts.
    기사 write_story: _brief 로 재료를 줄글로 → headline · lead(1면 5~7문장) · one_line · companies[{symbol,title,body}] · sectors[{etf,title,body}] · macro{title,body} · watch[].
      쓰는 법 = 낯선 말은 풀고 '무슨 일 → 왜 중요한가 → 큰 그림' 순서, 재료 밖 사실·숫자 금지, 오래된 시세는 날짜를 밝힘, 사라·팔라 문구가 든 글은 버림(_ADVICE).
      LLM 이 막히면 story 없이 내고(화면이 재료를 같은 틀에 앉힘) 45분 뒤부터 기사만 다시(STORY_TRIES 4번, 재료는 그대로).
    언제: scheduler._wait 가 9시 정각(09:00:20)에 맞춰 깨움 → paper.due(): 9시가 지났고 오늘 호가 없으면 — 단, 호재·악재 정리·내러티브 살피기가 돌고 있거나 밀려 있으면 45분까지 기다림(그동안 2분마다 확인).
      노트북이 9시에 꺼져 있었으면 켜진 뒤(모으기 → 신문) 낸다 — 마감은 실제 만든 시각. 아침 흐름: 7시 호재·악재 → 8시 내러티브 → 9시 신문.
    표 fin_paper(day PK · cutoff · since · data · story · model · error · tries · made_at · updated_at), 400일.
    API GET /paper?day(비우면 최근 호: paper{data, story, edition 호수} + days 목록) · POST /paper/run?force(오늘 호가 있으면 기사만 다시, force=true 면 지금까지의 정보로 재료부터).
    화면 ①(fin_paper.js · fin_daily.css): 제호 '오케스트라 조간' · 시세판 · 1면 머리기사(두 단) · 왼쪽 기업 기사(등락 · 기사 · 핵심 · 새 소식 펼치기) / 오른쪽 오늘 볼 것 · 거시경제 · 일정 · 견해 · 영상 · 아래 섹터 이야기.
      지난 호 ◀ ▶ · 날짜 고르기 · [오늘 호 지금 만들기 / 다시 만들기]. MCP 도구 없음(계좌 종목이 담김).

## v51 내 계좌 히트맵 — 정규장 / 장외 가격 기준 (병철 2026-11-15)
- 요청: '정규장일 때는 조회 시각 기준으로 총 수익률과 오늘 수익률을, 애프터·프리마켓 등 장외 시간에는 가장 최신 거래일 정규장 종가로 히트맵을'.
- portfolio.py: market_is_regular(US 동부 9:30~16:00 평일 · KR 9:00~15:30 한국 거래일) · apply_price_basis(items) — refresh_holdings 에서 _finish 전에 부름.
  정규장 종목 = 토스 현재가·수익률 그대로. 장외 종목 = news._sessions(끝난 정규장 일봉)의 마지막 종가로 현재가·평가·총 수익률·오늘 수익률(그 종가 ÷ 그 전 거래일 종가) 다시 계산.
  일봉이 마감 직후라 아직 없으면 ensure_ohlc(force) 한 번(30분에 한 번까지) → 미국 종목은 Yahoo 일봉 → 그래도 없으면 토스 값 그대로(price_basis.missing).
  계좌 수익률(계좌 하나) = (1 + 토스 수익률) × 새 평가 ÷ 토스 평가 − 1 — 살 때 환율 거꾸로 계산(buy_fx_of)이 그대로 맞게. 종가로 바꾼 종목이 있으면 오늘 수익률은 종목 합(_finish).
  summary.price_basis = {mode: live|close|mixed, at, close_dates, live[], closed[], missing[]}. 종목에는 price_basis · close_date · close_src · last_toss(토스 현재가).
- 새로 받는 간격: 정규장 종목이 있으면 5분, 모두 장외면 30분. 장이 열리거나 닫혀 기준(mode)이 바뀌면 바로 새로.
- 화면 ②(fin_portfolio.js): 출처 줄에 '정규장 — 조회 시각 현재가 기준' / '장외 — MM-DD 정규장 종가 기준' 표시.
- 미국 휴장일 달력은 없음(그날은 토스 현재가 = 지난 종가라 결과는 같음).
- v51 덧붙임: ensure_ohlc 가 지난 받기에 실패(인증·네트워크)했으면 3시간이 아니라 RECHECK_FAIL_MIN(10분) 뒤 다시 받는다 — 18:21 인증 실패가 '확인함'으로 굳어 지수 캔들에 401 이 3시간 남던 것.
- v51 덧붙임(2026-11-16): 토스 토큰 403 = 허용 IP 문제 → collect._toss_token 이 '키 확인' 대신 '허용 IP 관리에 지금 공인 IP x.x.x.x 추가' 로 안내(_public_ip: ipify → checkip.amazonaws). 400·401 만 키 확인 문구.

## v52 원문 대조 (병철 2026-11-16 '기사 원문이랑 요약본 내용 차이 — 앞으로 이런 부분 없도록')
- 사례: 밤사이 사건에 '연준(Kimberly Fed)이 내년도 최종 금리 목표치를 3.75%까지' ← 원문은 알리안츠 "연준, 금리 세 번 더 올린 뒤 2028년 말 3.75%까지 인하". '…추가 금리 인하 가능성' ← 원문은 12월 인상 확률 90%.
- fidelity.py: problems(문장, Source) — ① 원문에 없는 숫자(반올림·만/억/조·$13B=130억·December=12월·Q3/July-Sept=3분기·세 번=3 은 같게 봄, '(약 …원)' 환산은 안 봄)
  ② 원문에 없는 영문 이름(대문자로 시작, FOMC·CPI 등 흔한 약어 제외) ③ 원문은 20xx년인데 '내년·올해'로 바꿈 ④ 올림/내림·상승/하락·증가/감소·확대/축소·강세/약세 방향을 뒤집음.
- briefing._check_events: 밤사이 사건 what 을 근거 기사(제목·요약)와 대조 → 걸린 것만 모아 LLM 에 문제·원문을 주고 한 번 고쳐 쓰기 → 다시 대조 → 그래도 걸리면 원문 제목 그대로(fidelity='원문 제목').
  why 는 원문에 없는 숫자가 있으면 비움. 결과 body.fidelity {checked, flagged, rewritten, headline, examples}. (지난 4호 91건에 돌리면 7건 — 대부분 실제로 어긋난 것)
- paper._check_story: 기사(1면·종목·섹터·경제·월가·방송가·시장 지도·오늘 볼 것) 문장의 숫자·영문 이름을 이번 호 재료 전체와 대조해 없는 것이 든 문장은 뺌 → story.fidelity {dropped, examples}. 지난 3호에서 뺀 문장 0.
- 한계: 글자 대조라 뜻이 미묘하게 바뀐 것(주체 바꿈 등)은 다 못 잡음. 사건 요약 단계에서 먼저 맞추는 것이 핵심.

## v53 인터넷 끊김에 강하게 (병철 2026-11-17 '공유기를 설치했어 — 핫스팟으로 인한 문제들 해결하자')
- app/core/net.py: is_offline_error(오류 글 — getaddrinfo 11001 · NameResolutionError 등) · count_offline · online()(DNS 한 번, 1분 캐시).
- 신문(paper.due): 그날 호의 재료 오류·기사 오류에 '끊김'이 있으면 연결이 돌아온 뒤 OFFLINE_RETRY_MIN(10분) 간격으로 재료부터 다시(force) — STORY_TRIES + OFFLINE_REBUILDS(6)번까지.
- 받기(scheduler): 전체 받기·지수 받기 오류의 OFFLINE_MIN_ERRORS(5)개 이상이 '끊김'이면 연결이 돌아온 뒤 30분(전체)·15분(지수) 뒤 다시 — 전엔 다음 날·3시간 뒤.
- 토스 403 은 끊김이 아니라 허용 IP 문제(v51 덧붙임 문구). 공유기 공인 IP 59.6.97.200 (2026-11-17).
- v53.1 (2026-11-17 '히트맵 등락률이 실제랑 다르다'): 토스가 공유기 IP 를 막은 동안 화면이 11-15 기록(11-13 종가)을 그대로 그림. portfolio.reprice_stale —
  계좌를 새로 받지 못했거나(오류) 마지막 기록이 오늘 것이 아니면, 수량·평균 단가는 그 기록대로 두고 가격만 최근 정규장 종가(토스 일봉 → Yahoo, apply_price_basis(force_close))로 다시.
  계좌 수익률 = (1 + 기록의 수익률) × 지금 평가 ÷ 기록의 평가 − 1. summary.stale_holdings = 그 기록 시각 → 화면 출처 줄에 '⚠ 보유 수량은 … 기록' 표시.
- v53.2 (2026-11-17 '머크 +0.41%·마이크로소프트 −0.53% 라는데 어제 실제로 그러지 않았다'): finviz 지도(heatmap.py)는 미국 동부 04:00(한국 18:00)부터 프리마켓 등락률로 바뀜.
  노트북이 꺼져 있어 신문이 18:13 에 만들어진 날 그 값이 '11-16 종가'로 실림. heatmap.check_perf — finviz 값을 fin_ohlc 일봉의 지난 정규장 등락률과 대조(30종목 이상),
  차이 중앙값 > 0.15%p 면 일봉으로 다시 계산(지도 종목의 80% 이상 일봉이 있을 때), 아니면 지도를 싣지 않음(FinanceError). 정상 호(11-12·13·16)는 차이 0.00 으로 그대로.

## v55 신문 — 말말말 사람마다 한 카드 · 방송가(채널별 방송, 꼭지·장표) · 골드만삭스 (병철 2026-11-18)
병철: '신문에서 인물 별로 이야기를 하나로 뭉치면 — 호재 칸에 인물별로, 악재 칸에 인물별로. 위폴은 미국 증시 요약과 전문가 초대석 두 가지 — 둘 다 살려서.
영상에서 나오는 장표들도. 위폴 뿐 아니라 골드만삭스·김단테 같은 다른 경제채널도 신문에'
- 말말말(fin_paper.js personGroups): 호재·악재·혼조 칸 안에서 사람마다 카드 하나(같은 성 + 한쪽 이름이 다른 쪽에 들어 있으면 같은 사람 — 'Colello' = 'Brian Colello'),
  이름은 이 호 전체에서 가장 온전한 표기로. 말마다 배경(새 기사일 때만)·자리·번역·원문·요지·시장에는·출처. 말이 많은 사람부터. 예전엔 '사람+기사'마다 카드였음.
- 방송가 — 채널별 방송 (paper.shows · split_parts, data.shows{items, more, at}):
  방송 = since 뒤 요약이 끝난 금융 영상(+우선 채널) SHOW_MAX 10편, 우선 채널 먼저. 지난 호에 실린 방송(note_id)은 다시 안 실음.
  꼭지 = 제목 마지막 괄호의 출연자 이름(○○○ 과장·위원·실장·대표…)이 처음 나오는 방송 순서부터 '전문가 초대석', 앞은 '미국 증시 요약'(바이킹스·버디버디가 없으면 '시장 정리');
  이름으로 못 찾으면 '버디버디·대담·초대·합류·인터뷰' 꼭지 제목, 그래도 없으면 꼭지 하나('방송 정리'). 점검: 위폴 4편(11-16~18) 모두 맞게 나뉨(45:00 서영재 합류 · 42:19 버디버디 강재구 등).
  재료는 LLM 이 새로 쓰지 않음 — yt_notes.data.sections(Gemini 가 영상을 보고 쓴 방송 순서) 그대로, 시각을 누르면 그 대목부터 영상.
  장표 = 그 영상의 yt_charts(완료 · 그림 있음 · PIC_TYPES_NO 아님 · fin_paper_pics 에서 떨어진 것 아님)를 영상 속 시각 t 로 꼭지에 배정(꼭지마다 12장).
  ※ v45 의 '사람이 보이면 싣지 않음' 검사(_pic_ok)는 방송면 장표에는 걸지 않음 — 장표 읽기가 이미 '장표인 화면'만 완료로 두고, 위폴 화면은 구석에 출연자가 늘 보여 다 떨어지기 때문.
  사전 정리 kr_morning 의 우선 채널 풀이(said·takeaways)는 url 이 같은 방송 카드 머리로 옮기고, 아침 방송가 글에서는 뺌.
  오늘 호는 view() 때마다 shows 를 다시 세어 바뀌었으면 fin_paper.data 에 저장(늦게 끝난 방송·장표가 들어오고, 다음 호가 같은 방송을 거름). 방송면에 실린 장표는 '오늘의 장표'에서 뺌.
- 장표 읽는 순서(youtube/charts.claim_chart): 직접 넣은 것 → 우선 채널 순위 → 새 영상 → 영상 안 앞에서부터 (예전엔 오래된 것부터라 밀린 56장 뒤에 그날 위폴 장표가 섰음).
  아침 길 비우기 중에는 여전히 쉼(위폴 요약에 Gemini 몫을 몰아줌) — 위폴 요약이 끝나면 풀리고 그날 위폴 장표부터 읽음.
- 골드만삭스 유튜브(@GoldmanSachs, 채널 #10, 금융, 60분 넘는 영상 건너뜀) 구독 · 우선 채널 4순위(youtube/store.PRIORITY_DEFAULT: 위폴 → 김단테 → 모건스탠리 → 골드만삭스).
- 화면 주소 fin_daily.css?v=55a · fin_paper.js?v=55a. 헤드리스 크롬으로 11-18 호(실제 DB 사본)를 그려 확인.

## v57 금융 탭 새로 짬 — ③ 기업 분석 · 포트폴리오 구성 (2026-11-25)
병철 요청: '금융 탭 새로 구축하자. 그동안의 기능들은 남겨두고, 보이는 것 부분만 가리자 — 1. 아침신문 2. 포트폴리오 히트맵 3. 기업 분석 및 포트폴리오 구성
4. 기업 보고서(지금의 기업 심층 분석) 5. 보고서 대결'. 3번 = 기업 분석(1단계 종목 선택: 해자 · 패러다임(여러 시나리오, 기업가·유명 투자자의 언행) · 장기 호재·악재 ·
배당 및 재무구조 · 업황 및 특성 / 2단계 합리적 기대 수익: 배수 · 기간 및 수익률 — 지수와 비교) + 포트폴리오 구성(1단계 3·6·9·12·24개월 매수 결정 종목 상관 /
2단계 전제 — 투자 근거 약화·상관 약화 시 비중 조절 신호).
- 화면 번호(새): ① 아침 신문(paper) ② 포트폴리오 히트맵(portfolio) ③ 기업 분석 · 포트폴리오 구성(build) ④ 기업 보고서(dossier) ⑤ 보고서 대결(duel).
  옛 ③ 호재·악재 ④ 섹터 상대강도 ⑤ 섹터 내러티브 ⑥ 거시경제 ⑦ 분기 실적 ⑩ 판단 사슬 ⑪ 유튜브 요약 = index.html #f-oldviews '숨긴 화면 (예전 메뉴)'에 접어 둠(번호 없음, 누르면 그대로 열림).
  화면에서만 가린 칸(class fin-old, fin_build.css): 시장 지표(markets) · 지수 캔들(ix-candle) · ② 안의 바구니 실험실(corr-lab — 상관은 ③ 포트폴리오 구성으로). 기능·API·MCP·정기 작업은 모두 그대로.
  처음 열리는 화면은 그대로 ②. 맨 위 지수 띠 · 자료 칸은 남김. 옛 문서·코드 주석의 ①~⑪ 번호는 v44 번호(위 표로 읽음).
- 서버 build.py (표 fin_picks · fin_pick_steps · fin_pick_expect · fin_premises · fin_premise_log — 모듈이 CREATE IF NOT EXISTS, 기존 표는 건드리지 않음):
  - 종목 stage: 분석 중 | 매수 결정 | 보류 | 뺌. decide() 는 화면 버튼에서만(MCP 없음) — 근거 5자 이상, 매수 결정은 기간 3·6·9·12·24개월 필수, 계획 비중(선택),
    기억 저장소 who=byeong kind=결정 stage=finance, 매수 결정 때 종가를 decided_price 로(초과 수익 전제의 출발점).
  - 1단계 STEPS 다섯 칸: summary(8자+) · body(150자+, 마크다운) · data(관점마다 모양 — paradigm {scenarios[name, prob 합 100으로 맞춤, path, means, signposts, voices[who, role, said, did, date, url]]} ·
    catalysts {items[dir 호재|악재, what, when, size 1~3, watch]} · moat {kinds, strength, trend} · industry {cycle, growth}) · sources. 사라·팔라 말(BANNED)은 거절.
    dividend 칸의 숫자 dividend_facts(): 배당 수익률 · 배당 성향(순이익·FCF) · 주주 환원 수익률 · 환원÷FCF · 순현금 · 순부채/EBITDA · 주식 수 변화 · ROIC 근사 (gurus.scorecard + dossier.financials).
    facts(): 배당·재무 + 심층 분석 칸 발췌 + 최근 6개월 호재·악재(fin_news) + 검증된 사람의 말(가장 최근 fin_duels 의 opinions) + rules.
    my_note = 병철 메모(칸마다). 화면에서 본문을 직접 쓰면 created_by byeong.
  - '있는 자료로 빈 관점 초안' draft(): textllm.text_llm(task='finance.build', prefer claude — conductor.TASKS 에 한 줄) · 웹 없음 · 패러다임 voices 는 O 번호로만 골라
    프로그램이 검증된 말 원문으로 채움(지어낸 발언이 들어갈 길을 막음). 깊은 분석은 채팅에서 MCP(build_facts → save_build_step).
  - 2단계 compute_expect(): 그때 주가 = 기준 값(eps_next_fy · eps_ttm · fcf_per_share · sales_per_share) × (1+연 성장)^(개월/12) × 그때 배수.
    기간 수익 = 그때/지금 − 1 + 배당 수익률 × 기간, 확률 가중 기대, 지수 = (1+지수 연 기대)^(개월/12) − 1, 초과 = 기대 − 지수, 성장 몫·배수 몫을 나눠 보여 줌,
    역산(hurdle_growth: 배수를 지금대로 두면 지수만큼 벌려면 연 몇 % 성장이 필요한가).
    anchors(): ① 지금 배수 ② 자기 과거 PER·PSR 범위 ③ 동종 회사(심층 분석 peers, 버튼으로) ④ PEG 1(다음 FY EPS 성장 5~60% 일 때) ⑤ 역산. ANCHOR_READS = 화면의 개념 설명.
    index_reference(months): SPY 일봉으로 같은 길이 보유 수익률 분포(25%·가운데·75%·최악·최고·장기 연평균) — 지수 연 기대 수익률을 정할 참고값.
    화면 시작값: 과거 배수 범위(선행 PER 이면 지금 선행/후행 비율로 환산) 바닥·가운데·천장 × 컨센서스 EPS 성장(음수면 매출 성장). 패러다임 시나리오가 있으면 그 이름·확률로.
  - 포트폴리오 1단계 build_corr(): 매수 결정 종목(+선택: 보유 종목)을 기간 순으로 portfolio.correlation → 기간 묶음 평균 상관 · 0.7 넘는 짝(같은 기간 묶음 표시).
  - 2단계 전제 fin_premises: kind 투자 근거 | 상관, ticker NULL = 포트폴리오 전체. 숫자 전제 METRICS: rev_growth · op_margin · fcf_margin · fwd_pe · pe · div_yield · net_debt_ebitda ·
    excess_since(결정한 날부터 SPY 대비 %p) · drawdown · corr_pair(arg 상대 종목, 3개월) · group_corr(arg 개월, 3개월 평균 상관). op >= | <= + threshold.
    판정 _judge: 어기면 깨짐, 기준에 10%(WARN_BAND) 안쪽이면 약화, 아니면 유지. 화면을 열 때 6시간 지났으면 뒤에서 다시 잼(check_background), 버튼으로도.
    글로 된 전제는 set_status(Claude MCP 또는 화면) — why 필수, fin_premise_log 에 이력.
    signals(): 약화·깨짐 전제 → '비중 조절 검토 신호'(강 = 깨짐, 약 = 약화) + 자동 신호 corr_drift(매수 결정 종목 평균 상관이 1년보다 최근 3개월에 +0.15 이상).
- API /api/finance/build/*: meta · picks(GET·POST) · picks/{t}(GET·DELETE) · decide · facts · steps/{step}(PUT) · steps/{step}/note · draft · anchors(?peers) · expect/preview · expect(PUT)
  · index-ref · corr · premises(POST) · premises/{id}/status · premises/{id}/check · premises/{id}(DELETE) · signals · check.
- MCP: build_plan · add_build_pick(늘 '분석 중') · build_facts · save_build_step · save_build_expect · add_build_premise · set_build_premise_status · build_signals. 결정 도구는 없음.
- 화면 fin_build.js · fin_build.css(?v=57a): 위 띠 [기업 분석 | 포트폴리오 구성] + 신호 개수. 기업 분석 = 왼쪽 종목 목록(관점 점 다섯 · 기대 수익(지수 대비) · ⚠ 약화 수) /
  오른쪽 결정 칸 → 1단계 다섯 칸(패러다임 시나리오 카드·확률 막대·발언, 호재|악재 두 단, 해자·업황 딱지, 배당·재무 표) → 2단계(개념 설명 → 배수 기준 표 → 입력 → 결과표·막대) → 이 종목의 전제.
  fin_dossier.js 가 window.finMd(마크다운 그리기)를 내줌. window.finBuild.open(t).
- 점검(2026-11-25, DB 사본): 종목 6개 결정·상관(기간 묶음)·숫자 전제 6종 판정·신호·초안 프롬프트 모양, 헤드리스 크롬으로 ③ 두 화면을 그려 확인. 구독 Claude 초안(draft)은 첫 실제 실행에서 처음.
- v57.1(2026-11-25, 병철 '종목 분석 작업을 도식화 — 지금 어느 단계에 있는지, 가로축으로 길게'): ③ 기업 분석 맨 위(종목 목록 위, 가로 폭 전체)에 고른 종목의 흐름도 #bd-flowbox.
  칸 = 종목 추가 → 1단계 다섯 관점(n/5 막대) → 2단계 기대 수익(기대·지수 대비) → 결정 | 포트폴리오 구성: 기간별 상관(매수 결정 종목이 둘 이상이면 끝남) → 전제와 신호(약화·깨짐이면 빨강 '신호').
  상태 = 끝남(초록) · 지금 여기(처음 끝나지 않은 칸, 금색) · 아직 · 기다림 · 신호. 보류·뺌이면 결정 칸에서 멈춤. 칸을 누르면 그 칸으로 내려가거나(포트폴리오 상관은 탭 전환). fin_build.js flowSteps/flowBar · ?v=57b.
- v57.2(2026-11-25, 병철 '앞으로 한 기업을 4일 분석한다고 생각하고, 매일 업무 시간을 구획해서 업무를 완료해. 각종 이해관계 및 지정학적 리스크부터 …
  기대 수익 측면에서도 다른 전문가들은 배수·기대수익률을 어떻게 보는지 정리. 페이지가 너무 세로로 길어 — 각 단계마다 끊어서'):
  - 새 칸 둘(STEP_GROUP): stakes '이해관계·지정학 리스크'(1단계, data actors[who, kind, interest, leverage 1~3, dir 유리|불리|양면] · geo[risk, region, prob, impact, watch]),
    experts '전문가들이 보는 배수·기대 수익률'(2단계, data views[who, house, date, method, multiple, target, implied_return, horizon, stance, url] · consensus{low, median, high, n, as_of}).
    1단계는 이제 여섯 칸(S1_KEYS). RULES: Claude 자신의 목표가는 금지, 애널리스트·투자자의 목표가·배수는 출처와 함께 옮김 · 정확성과 지금의 유효성 먼저 · 13F 는 옵션을 다 담지 않음.
  - 4일 일정 fin_pick_plans(ticker, start_date, days JSON, state): PLAN_TEMPLATE 평일 4일 — 1일차 회사 자체(자료·해자·배당재무·이해관계자 지도·대조),
    2일차 세상과 위험(지정학 모으기·이해관계·지정학 완성·업황·패러다임·대조), 3일차 시간과 남의 눈(호재악재·전문가 배수·유튜브 녹이기·대조),
    4일차 숫자와 결정 준비(2단계 계산·전제 초안·전 칸 사실 대조·요약). 블록 상태 대기|진행|끝|건너뜀(set_block, 병철은 화면 고르기로).
    today_work(): 진행 중 일정의 오늘(과 밀린) 블록 — 없으면 '분석 중'이고 일정 없는 가장 오래된 종목으로 새 일정을 연다.
    MCP build_today · build_block_done · build_make_plan. API /build/picks/{t}/plan(GET·POST) · /plan/{day}/{block}(PUT) · /build/today.
    예약 작업(claude.ai 예약, 평일 아침)이 build_today 로 오늘 몫을 한다.
  - 화면(?v=57c): 흐름도 칸 = 탭(한 번에 한 단계 bd-sec: 일정 · 1단계 · 2단계 · 결정 · 전제, 상관은 포트폴리오 탭). 흐름도 줄 오른쪽에 일차 칩(오늘 금색·밀림 빨강).
    1단계 하위 탭(관점 여섯 개 — 한 번에 하나, 본문은 64vh 안에서 스크롤), 2단계 하위 탭(개념 · 배수 기준 · 전문가들 · 시나리오 계산), 포트폴리오 구성도 1단계·2단계 하위 탭.
    일정 탭 = 4일 칸(블록마다 시각·할 일·상태 고르기·메모 두 줄).
- v57.4(2026-11-27, 병철 '새로 등록된 종목이 있어서 내가 주문을 하면 그때부터 쭉 기업 분석하는 작업 4일 분량으로 작업하도록 예약기능'):
  종목을 더하기만 해서는 4일 일정이 열리지 않는다('주문 기다림'). today_work(start_next=False 기본)는 waiting_order 로 알려만 줌.
  build.order_plan(t, start) = 4일 분석 주문 — start 비우면 오늘(한국 날짜)부터 바로(오늘 몫은 다음 예약 실행 때), 미래 날짜면 그날부터(예약, works.reserved, 60일 안).
  진행 중이면 거절, 끝난 일정은 새로 짬(다시 분석), '뺌'은 거절. order_many(tickers=None → 기다리는 종목 전부). cancel_plan = 한 블록도 손대지 않은 일정만 지움.
  API POST /build/picks/{t}/order · DELETE /build/picks/{t}/plan · POST /build/order. 화면(?v=57d): 목록 배지 '주문 기다림'·'예약 MM/DD',
  목록 위 [모두 4일 분석 주문](시작일 고르기), 일정 탭 [4일 분석 주문]·[주문 취소]·끝난 뒤 [다시 4일 분석 주문]. 예약 작업 'orchestra 기업 분석 블록' 안내문도 주문한 종목만 하도록 고침.

## v59 Step 3 (2026-12-01) 글로벌 IB 리서치 & 장표 Inbox
공개 IB 리서치 피드(ib_public) · 뉴스 속 IB 목표가·의견 인용(news_quote) · inbox\ib_reports 의 PDF·장표(ib_report·chart)를 근거 카드로 — 자세히는 docs/modules/evidence.md Step 3. 소스 목록 config/ib_sources.json.

## v59 Step 5 (2026-12-01) 종목 근거 카드 연동
③ 기업 분석(종목 '전제와 신호' 칸 아래 + 포트폴리오 구성 2단계의 종목별 접는 칸) · ④ 기업 보고서(‘근거 카드’ 접는 칸) · ⑤ 보고서 대결(‘근거 카드 — 진영별 참고 자료’: 롱 = bull · 숏 = bear · 그 밖 = 중립·엇갈림)에서
그 종목 근거 카드(출처·날짜·입장·확신도·원문 링크)를 본다. 화면 공용 파일 `static/fin_evidence.js`(window.finEvidence), API 는 `/api/evidence/ticker/{t}` 재사용.
`duel.detail` 응답에 새 필드 `evidence`({long, short, other, counts}) — 기존 필드는 그대로. 카드는 대결 글(LLM)에 넣지 않는다(참고 자료만, 결정은 화면 버튼).
자세히는 docs/modules/evidence.md v59 Step 5.


## v61 (2026-12-01) 포트폴리오 비중 조절 — rebalance.py (병철: 기준 ① 상관 ② 투자 근거 약화)
- ③ 포트폴리오 구성에 **3단계 · 비중 찾기** (/api/finance/build/optimize, MCP build_optimize): 기대 수익 μ = 시장 값(무위험 + β×ERP 5%p) + 믿음(기본 0.5) × (2단계 기대 수익(연) − 시장 값).
  투자 근거 전제 중 가장 나쁜 상태가 약화 → 믿음 절반, 깨짐 → 믿음 0 + 비중 상한(계획 비중 또는 같은 비중 몫). 위험 = 일간 로그 공분산×252, 대각으로 10% 수축, 기간 1y | mix(1y·3m 반씩) | 3m.
  optimizer._solve 로 γ 를 바꿔 효율적 투자선 → 샤프 최대 · S&P 500 위험 안(연 변동성 ≤ SPY) · 최소 분산 · 같은 비중 · 계획 비중, 점마다 portfolio._tolerance. SPY 후보(최대 60%) 선택.
- **상관 전제** 표 fin_corr_premise(짝 a<b, 1년 베타 보정 r·원래 r_raw, active) + fin_corr_premise_avg(평균). decide('매수 결정') 때 뒤에서 새 짝만 더함(있는 짝은 그대로), 화면 버튼은 모든 짝을 지금 값으로(옛 줄 active=0).
  전제가 하나도 없으면 첫 신호 계산 때 '처음 기준(자동)'. 최근 3개월 베타 보정과 견줘 |차이| ≥ 0.15 이고 SE=√((1−r₀²)²/252+(1−r₁²)²/63) 의 2배↑ 약 · 3배↑(오름) 강.
  평균: 베타 보정 평균 +0.10↑ → 상관 신호, 원래 평균만 +0.15↑ → '시장 동조화'(참고). 옛 corr_drift(원래 수익률 1y vs 3m) 신호는 signals 에서 뺌(함수는 남김) — 시장 하락에도 울렸음.
- **확인할 때**: 글로 된 전제의 text·watch 날짜(YYYY-MM-DD / YYYY-MM = 그 달 말 / YYYY년 M월) 중 만든 뒤 ~ 오늘 지났는데 그 뒤 상태를 안 적은 것 → level '확인'. 14일 안 = signals.upcoming.
- signals 응답: level 강·약·확인·참고, drift 키 대신 corr{market, missing, baseline} · upcoming. 테스트 tests/test_rebalance.py.

## v61.1 (2026-12-01) 토스 401 · 토스 앱과 수익률 괴리
- 원인 ①: .env 를 시작할 때 한 번만 읽어(load_dotenv), 키를 재발급해 .env 를 고쳐도 켜져 있던 웹 서버·MCP 서버는 옛 키로 토큰을 받다 401. → collect._reload_env: .env 수정 시각이 바뀌면 다시 읽음, 키가 바뀌면 옛 토큰 버림.
- 원인 ②: 웹 서버·MCP 서버·상관 계산 스레드(3개)가 토큰을 따로 받아 서로의 토큰을 무효로 만들 수 있었고 401 재시도가 한 번뿐이라 일봉·계좌 조회가 가끔 실패(MRK 등) → 가격이 하루 늦게 남음.
  → 토큰을 data/toss_token.json 하나로 같이 씀(키 해시 cred 로 구분, 스레드 잠금), 401 이면 파일에 다른 곳이 받은 새 토큰이 있으면 그걸로, 없을 때만 새로 — 두 번까지. tests/test_toss_token.py.
- 괴리 ③(설계): 장외에는 v51 대로 정규장 종가 기준, 토스 앱은 장전·장후·주간거래 현재가 — 11-27 은 2.2%p 차이. 히트맵 위 줄에 '토스 앱 현재가로 보면 ≈ x% (차이 = 정규장 마감 뒤 가격 움직임)'을 함께 적음(last_toss).

## v63 (2026-12-02) 레포트 논리 찾기 report_hunt.py — 리포트 대결의 레포트가 적고 숏 편이 비던 문제
- 병철 요청: '논리 없이 상향 하향만 쓰는 건 아니고, 레포트들의 논리를 어느 경로든 찾아서 출처를 밝혀서 삽입' + 한국 증권사 레포트 · 숏 쪽 전용 통로.
- 원인: 대결은 fin_views(손으로 넣은 견해)만 읽었음 — 3개월 동안 기업 57건, 부정 7건. 근거 카드(목표가 상향·하향 186건)는 제목뿐이고 Google 뉴스 주소라 본문을 못 읽어 대결에 안 넣음(지금도 안 넣음 — 논리가 없으므로).
- 세 경로 → fin_views 에 넣음 (칸 두 개 추가: logic = 논리 줄 JSON [{quote, ko, url, outlet, checked}], origin = 경로. 기존 줄은 비어 있음):
  ① 기사 본문 — opinions._article_links(야후·나스닥 종목 피드·호재악재의 원문 주소) 중 제목에 애널리스트·목표가·공매도 말이 있는 글 8개 → Jev(task finance.reports)가 레포트·논리 문장 뽑기.
  ② 한경 컨센서스 — /analysis/list?sdate&edate&search_text=한글이름 (KR_NAMES + 보유 이름 + config finance.json "report_kr_names") → 제목에 이름이 든 것(메타버스 제외) → /analysis/downpdf PDF(Referer 필요할 수 있음) → pypdf 로 10쪽 글자 → 같은 뽑기. 네이버 리서치는 stock.naver.com(자바스크립트 앱)으로 옮겨 못 씀.
  ③ 구독 Claude 웹 검색 — textllm.claude_once(web=True): WebSearch·WebFetch 만, 45턴, 15분. 실마리 = 근거 카드의 목표가·의견 변경 제목 + Google 뉴스 숏 쪽 검색(하향·공매도 보고서·적정가치) 제목. 숏 쪽을 따로 찾으라고 지시, 못 찾으면 tried 에 검색어.
- 대조(check_points): quote 가 본문에 글자 그대로(opinions._verbatim, 조각 12자 이상) · ko 가 한국어이고 숫자·이름이 quote 와 맞음(fidelity + _strict_nums) · 기관 이름이 글에 있음.
  ③은 Claude 가 준 주소를 노트북에서 다시 열어 대조 — 열리면 문장이 있어야 남고, 못 열면(유료·JS) checked=false '원문 대조 못 함'으로 남김. 논리 줄 0개면 레포트를 넣지 않음.
- 중복: 같은 종목·같은 기관·같은 날(또는 같은 주소). created_by = claude 또는 ai:<모델>. 결정은 만들지 않음.
- 언제: 저녁 20시 뒤 하루 한 번(scheduler) — 대결(21시)은 찾는 동안 기다림 · 화면 ⑤ 보고서 대결 [레포트 논리 찾기](종목) · [모든 보유 종목 레포트 논리 찾기]. API GET/POST /api/finance/duel/hunt · POST /duel/{sym}/hunt. 지난 결과 fin_settings report_hunt_last.
- 대결 글: _rep_line 이 논리 줄(풀이 + 원문 + 매체 + 대조 여부)을 레포트마다 붙임. 화면 report() 가 논리 줄·'이 문장이 실린 곳'·✓ 원문 대조를 보여 줌.
- requirements.txt 에 pypdf. 테스트 tests/test_report_hunt.py.

## 리포트 대결 — 쟁점 열고 닫기 (2026-12-03, 화면만)
- 쟁점 칸(fin_duel.js `dl-issue2`)을 `<details>` 로 — 제목줄(쟁점 번호·물음·기울기)을 누르면 접고 펼침. 접으면 롱·숏 편의 답(claim)만 한 줄씩 보임(`.dl-peek`).
- 쟁점 칸들 위에 [모두 펼치기] [모두 접기].
- 접힌 상태는 브라우저 localStorage `orchestra.duel.folded` 에 '대결 id:쟁점 번호' 로 기억(기본 펼침, 최대 400개) — 5초 새로고침·종목 바꿈·다시 열기에도 유지. 서버·API 변화 없음.

## v66 (2026-12-04, 병철 텔레그램 요청) — ④ 기업 찾기 · ⑤ 쟁점 열고 닫기 · ③ 퍼싱 스퀘어·컨센서스
- ④ 기업 보고서 맨 위 **기업 찾기**: 티커(MRK·aapl) 또는 기업명(영문·한글, 대소문자 무시)을 적으면 아래 목록 카드를 바로 거르고 자동완성 목록(↑↓ Enter Esc)을 띄움.
  고르면 그 회사 보고서로, 보고서가 없으면 채팅으로 요청하라고 안내. API `GET /api/finance/company-search?q=&limit=` (app/modules/finance/company_search.py —
  후보 = 보고서 · ③ 목록 · 보유 · S&P500/나스닥100 범위, 한국어 이름 = fin_names · KNOWN_NAMES · 계좌 종목 이름). q 가 비면 '내 회사들'.
- ⑤ 보고서 대결: 쟁점 제목 줄 오른쪽에 [열기 ▾ / 닫기 ▴] · 맨 위(심판 정리 위)에 [전체 펼치기] [전체 접기]. 접은 상태는 대결 id:쟁점마다 기억(기존),
  5초 새로고침 때 근거 카드·에크먼 렌즈 칸은 DOM 을 그대로 지킴(렌즈 자동 닫힘 고침 — docs/modules/ackman.md v66).
- ③ 기업 분석 · 포트폴리오 구성: 탭 [기업 분석 | 포트폴리오 구성 | 퍼싱 스퀘어 | 컨센서스] + 종목 머리 연동 줄(`/api/finance/company-link/{t}` — ④ 최신 판 · 에크먼 · 컨센서스 · 근거 카드).
  자세한 것은 docs/modules/ackman.md v66.

## v67 (2026-12-04, 병철 텔레그램 '리포트대결의 전체 펼치기 접기가 실제로 안 됨') — ⑤ 전체 펼치기·접기 고침 (화면만)
- 원인: 버튼이 쟁점 칸만 여닫았고 쟁점은 처음부터 펼쳐져 있어 [전체 펼치기]는 아무 변화가 없었음. 심판 정리·두 진영 종합·약한 고리·재료(긴 목록)·근거 카드·에크먼 렌즈는
  접을 수 없어 [전체 접기]를 눌러도 화면이 그대로 길어 보였음. 버튼도 다시 그릴 때마다 새로 다는 방식이라 대결이 없을 땐 아예 없었음.
- 고침(fin_duel.js): 심판·진영·약한 고리·재료 칸을 `<details class="dl-sec" data-dlk="sec:이름">` 로(제목을 누르면 하나씩도 여닫음, 예전 fold.js [접기] 대신).
  [전체 펼치기·접기] 줄은 종목 머리 바로 아래 하나(대결이 없어도 나옴). `foldAll()` 이 #dl-box 안의 모든 칸(쟁점·위 칸들·근거 카드·에크먼 렌즈)을 함께 여닫음 —
  '내가 보는 쟁점' 입력 칸과 근거·렌즈 안쪽 작은 칸은 그대로. 클릭은 init 에서 #dl-box 에 한 번 단 위임(onBoxClick)이라 5초 새로고침에도 안 끊김.
  상태는 같은 localStorage `orchestra.duel.folded`(칸은 `sec:이름` 키). 근거 딱지(R1·O2…)를 누르면 접힌 재료 칸을 먼저 펼침. 근거 카드·렌즈는 열면 읽기만(돈 드는 실행 없음).
- 캐시 번호 fin_duel.js·fin_daily.css ?v=67a. 서버·API 변화 없음. 테스트 tests/test_duel_fold.py(화면 코드 정적 검사).

## v67.1 (2026-12-04, 병철 텔레그램 '하나증권에서 산 종목이 정규장에 실시간으로 안 움직임') — 다른 계좌 종목도 정규장 현재가
- 원인: 토스 계좌 종목은 계좌 조회가 현재가(lastPrice)를 주지만, '다른 계좌 보유'(직접 적은 하나증권 종목, merge_extra)는 정규장에도 늘 최근 정규장 종가로만 계산했다.
- 고침: `collect.fetch_live_quote(종목)` — 정규장 중에는 아직 안 끝난 오늘 일봉의 종가 = 지금 가격. 토스 일봉 5개에서 '진행 중인 봉' 종가를 현재가로, 그 앞 끝난 봉 종가를 전일 종가로.
  토스가 안 되면 Yahoo 시세(regularMarketPrice·chartPreviousClose, 한국 종목은 .KS→.KQ). 같은 종목은 60초 안에 다시 묻지 않음(LIVE_TTL). 말이 안 되는 값(±60% 넘게)은 버림. 무료 호출만(돈 드는 호출 없음).
- `portfolio.merge_extra`: 토스에 없는 종목이고 그 시장이 정규장이면 현재가(price_basis "live"), 못 구하면 예전처럼 최근 정규장 종가. 토스에도 있는 종목은 예전처럼 토스 가격을 따름.
  summary.price_basis 에 다른 계좌 종목도 넣음(live·closed·close_dates·mode, extra_live = 현재가로 그린 다른 계좌 종목).
- `compute_manual`(토스 키·계좌가 없을 때 직접 적은 것만): 정규장이면 같은 현재가.
- 화면(fin_portfolio.js): 정규장 종목이 있으면(mode live·mixed) 5분마다 조용히 다시 불러옴 — 화면이 안 보이거나 '직접 적기' 칸이 열려 있으면 건너뜀.
- 테스트 tests/test_portfolio_live.py (가짜 토스·Yahoo 응답, 7개).

## v67.2 (2026-12-04, 병철 텔레그램 같은 요청 다시 — '하나증권 종목이 정규장에 실시간으로 안 움직임') — 남은 구멍 셋
- 실제 확인(한국 04시 = 미국 정규장): 하나증권 종목 6개(META·JEPQ·AMZN·PLTR·MSFT·GOOGL) 모두 현재가(live)로 계산됨. 토스에도 있는 5개는 토스 현재가(5분마다 새로), JEPQ 는 fetch_live_quote.
- 구멍 1 (화면): 장이 열리기 전(예: 23시)에 화면을 열면 기준이 '종가'라 자동 새로고침 타이머를 아예 안 달았다 → 23:30 정규장이 열려도 화면을 다시 열기 전까지 안 움직임.
  고침(fin_portfolio.js): 늘 타이머를 닮 — 정규장 종목이 있으면 1분, 장외면 5분. 화면이 안 보이거나 '직접 적기' 칸이 열려 있으면 건너뜀(예전 그대로).
  서버 호출은 늘지 않음: 다른 계좌 현재가는 종목마다 60초 묶음(LIVE_TTL), 토스 계좌 조회는 정규장 5분 / 장외 30분 그대로.
- 구멍 2 (서버 `portfolio()`): 토스 계좌 조회가 막히면(IP 차단·키 오류) 다른 계좌 종목만 따로 계산(compute_manual)해 토스 보유가 사라졌다.
  고침: 토스 기록이 있으면 마지막 토스 보유를 다시 계산(reprice_stale)한 뒤 다른 계좌를 합침(merge_extra). 오류 문구는 화면에 그대로.
- 구멍 3 (`apply_price_basis(force_close=True)`, 토스 계좌를 못 받았을 때): 정규장이어도 늘 종가였다 → 정규장인 종목은 fetch_live_quote 현재가(price_basis "live", live_src, last_toss = 지난 토스 값), 못 구하면 예전처럼 종가.
- 남은 한계: 토스·다른 계좌 둘 다 가진 종목은 토스 계좌 값(최대 5분 전)을 따른다. 미국 휴장일은 달력이 없어 '정규장'으로 볼 수 있지만 그날은 현재가 = 지난 종가라 결과는 같다.
- 테스트 tests/test_portfolio_live.py 에 4개 더(11개).

## v68 (2026-12-04, 병철 텔레그램 요청) — 아침 신문 11시 · Gemini 4 Neon 조판 · 장표 근거 · '말말말' → 애널리스트 & 금융전문가 의견
- **시각**: 새 환경변수 `MORNING_PAPER_TIME`(코드 기본 `11:00`, 한국 시각). paper.due·seconds_to_next·waiting, scheduler(아침엔 신문 시각까지 5분마다 확인),
  클라우드 배달(delivery.late_hour = 신문 시각 + 2시간 → 13시가 지나면 못 쓴 면이 남아도 보냄)이 모두 이 값을 본다. 앞의 흐름(7시 호재·악재 → 8시 내러티브 → 사전 정리)은 그대로.
  위폴 아침 생방송은 10:15 까지 기다리던 것이 이제 신문 전에 끝나 보통 1판에 실린다. `.env` 는 손대지 않았다 — 다른 시각을 쓰려면 병철이 `.env` 에 `MORNING_PAPER_TIME=HH:MM`.
  윈도우 절전 해제 스크립트(scripts/register_morning_task.ps1)는 저장소에 없어 만들지 않았다(노트북 잠 막기는 core/awake.py 그대로).
- **조판 모델**(새 파일 `app/modules/finance/paper_desk.py`): 면마다 Vertex **Gemini 4 Neon**(추론 깊이 medium, 답 칸 8192 토큰 이상) → 안 되면 **Gemini 3.1 Pro Preview** →
  Vertex 가 꺼졌거나(ENABLE_VERTEX)·하루/전체 상한·장애면 예전 무료 통로(Jev 배차 finance.paper). 돈은 vertex.generate 안의 google_spend.allow/add 를 그대로 거침
  (Neon 단가 $3 입력 / $15 출력 per 1M 토큰 — 하루 $6 · 전체 $270 · 2027-02-28 상한 그대로). 한 번 부를 때마다 Jev 실적 장부(conductor_calls, 일 이름 finance.paper)에 성공·실패가 남음.
  Neon 이 쓴 면이 너무 짧으면(min_chars) 무료 통로에도 한 번 맡겨 긴 쪽을 싣는다. 환경변수(코드 기본값): `PAPER_MODEL=gemini-4-neon` · `PAPER_FALLBACK_MODEL=gemini-3.1-pro-preview` ·
  `PAPER_USE_VERTEX=1`(0 이면 신문은 무료 통로만). 대략 한 호에 다섯 면 × 한 번 ≈ $1 안팎(재료 길이에 따라).
- **장표 근거**(data.chart_cards, LLM 없이 조회): 우선 채널(위폴·김단테·모건스탠리·골드만삭스) 영상 장표를 Gemini 가 읽은 결과(yt_charts) + 근거 카드
  (IB 리포트 PDF·inbox 장표 ib_report/chart · IB 인용 레이더 news_quote · 공개 IB 피드 ib_public · 수치가 있는 유튜브 카드). 내 종목 · 수치 있는 것 · PDF 먼저, 한 호 16개까지.
  → 새 면 **장표 브리핑**(desk 면 글 chart_brief + 근거 전체 목록) · 기사마다 **[장표 근거 박스]**(story.boxes: 모델이 고른 자리(picks) 먼저, 빈 기사는 규칙 —
  내 종목 → 그 기업 기사, 종목 없음/거시 → 경제, 그 밖 종목 → 월가, 1면은 수치 있는 근거 둘). 박스는 출처·기준일·수치·원문 링크를 함께.
- **'말말말'(밤사이 나온 말 전부) 삭제**: 신문 재료(_brief)·면 프롬프트·화면(fin_paper.js voices)·클라우드 HTML 에서 뺌. 사전 정리의 '발언 그대로' 갈래(briefing quotes)는
  리포트 대결의 검증된 의견(opinions.py ②) 재료라 계속 모은다(신문에는 안 실림 — 빠져도 '사전 정리본이 빠진 갈래'에 안 뜸).
- **새 코너 '밤 사이 애널리스트 & 금융전문가 의견'**(data.analysts, 최근 24시간 · 월요일 72시간): IB 카드(news_quote·ib_public·ib_report) · fin_views(증권사 견해) ·
  에크먼 코퍼스 · 원문 대조를 마친 발언 가운데 IB 이름이나 이름난 투자 대가(paper_desk.GURUS — 에크먼·드러켄밀러·하워드 막스·버핏·테퍼·클라만·버리 등)가 말한 것만.
  표 [전문가/기관 | 대상 자산·종목 | 핵심 의견(Long/Short/Neutral) | 근거 수치] + 핵심 논리 한 줄 — 숫자·이름은 모은 그대로, LLM(desk 면)은 머리글(analysts)만 씀.
- 면 구성(PARTS): front · night · biz · econ + **desk(장표 브리핑 · 애널리스트 의견)**. 재료 대조(fidelity)는 새 면에도 똑같이.
- 클라우드: Cloud Scheduler 기본 `0 11 * * *`(Asia/Seoul, deploy/gcp/deploy_runjob.sh) — 주말·휴장일은 코드가 신문을 쉰다. 배포 스크립트를 다시 돌려야 GCP 쪽 시각이 바뀜.
- 테스트 tests/test_paper_v67.py (14개 — 시각·Neon 호출 모양·3.1 Pro 폴백·Vertex 꺼짐·장부 단가·말말말 제거·장표 근거·의견표·클라우드 HTML·화면 틀).

## v69 (2026-12-04) ③ 기업 분석 — 종목 하나씩 4일 분석 주문 · 기업 이름으로 더하기
병철: '기업 분석을 개별로 4일 계획으로 시행할 수 있게, 티커가 아니라 기업이름으로 써도 등록되도록'.
- 이름 → 티커: company_search.resolve(q) — ① 티커 그대로 ② 이름이 딱 맞음(한글·영문, 대소문자·띄어쓰기·Inc/Corp 꼬리 무시) ③ 이름 일부가 하나뿐 ④ 목록 밖이면 웹(한글 = 네이버 증권 자동완성, 그 밖 = Yahoo 검색, 미국·한국만).
  후보가 여럿이면 candidates. '005930'·'005930.KS' 는 한 회사로. 웹에서 처음 찾은 회사 이름은 fin_names 에 적음(이름이 이미 있으면 안 건드림).
- build.add_pick(ticker=이름도 됨, order, start): order=True 면 더하자마자 그 종목만 order_plan. API POST /build/picks {ticker, note, order, start} · GET /build/resolve?q. MCP add_build_pick 도 이름을 받음(주문은 화면에서만).
- 화면(?v=69a): 입력칸 '티커 또는 기업 이름' + 자동완성(/company-search) · [더하고 바로 4일 분석 주문] 체크(기본 켬)+시작일 · 후보가 여럿이면 고르기 단추.
  목록의 '주문 기다림' 배지 → [▶ 4일 분석 주문] 단추(누르면 그 종목만 오늘부터). [모두 4일 분석 주문]은 그대로.
- v69.1(같은 날, 병철 '앤트로픽이 비상장으로 뜨는데?'): 관계도용 KNOWN_NAMES 의 '앤트로픽(비상장)'·'OpenAI(비상장)' 가짜 티커(ANTHROPIC·OPENAI)가 이름 검색에 걸려 등록됐음.
  resolve 가 이름에 '비상장'이 든 회사를 후보에서 빼고 unlisted 로 돌려주며, add_pick 은 '비상장이라 넣을 수 없음' 오류. 목록·웹 어디에도 없는 긴 이름을 티커로 받아 주던 마지막 길도 막음(짧은 티커 꼴만 예전처럼).
- v69.2(같은 날, 병철 '앤트로픽은 상장했잖아'): 앤트로픽은 2026-11-19 나스닥 ANT 로 상장. fin_names 의 '앤트로픽(비상장)'(임시 이름표 ANTHROPIC)이 낡았던 것.
  store.RENAMED_TICKERS{ANTHROPIC: (ANT, 앤트로픽)} + migrate_renamed_tickers() — 서버 켤 때 관계도(fin_edges·fin_pairs·fin_edge_research)·이름·기업 분석 목록·4일 일정을 새 티커로(되풀이해도 같음).
  TICKER_ALIASES ANTHROPIC→ANT. company_search.EXTRA_NAMES_EN{ANT: Anthropic}(지수 편입 전 영어 이름). '(비상장)' 표시가 걸려도 웹에서 상장 종목을 한 번 더 찾고, 못 찾을 때만 막음.
  remove_pick 이 4일 일정(fin_pick_plans)도 지움 · add_pick 은 새로 더할 때 남은 옛 일정을 치움(예전엔 종목을 빼도 일정이 남았음).
- v69.4(2026-12-10, 병철 '앤트로픽 기업분석이 막혀있어'): 이름·티커 문제는 v69.2 로 풀렸지만 ANT 는 SEC 재무가 0줄이었음 — 11-18 효력 발생 뒤 첫 10-Q 전(기한 2027-01 초)이라
  companyfacts(XBRL)가 텅 빔(424B4·S-1 에는 XBRL 재무가 없음) → financials·배수 기준(/anchors 400)·심층 분석이 모두 막힘.
  collect.prospectus_quarters(): config/prospectus_quarters/<티커>.json(투자설명서 분기 표, 출처 주소 포함)을 XBRL 에 분기 매출이 없을 때만 씀, derived=3,
  store 메모 'prospectus'. ANT.json = 424B4(2026-11-19) 'Quarterly Results of Operations' 2025Q1~2026Q3 매출·영업손익·순손익·주식보상 + 상장 직후 전 종류 주식 수 13,219,642,276.
  순손실은 전환사채·SAFE 공정가치 변동(비현금)이 커서 PER 무의미 — PSR 기준. 10-Q 가 들어오면 같은 분기는 SEC 값으로 덮어씀.

## v70 (2026-12-10, 병철 텔레그램 요청) — 아침 신문: 장표를 기사 본문에 바로 · 장표 해설 · IB 반영 바·출처 배지 · 발언 코너 제거
- **본문 장표 (누르지 않아도 펼친 채로)** — paper_charts.py(새 파일). 기사마다 붙은 장표 근거(story.boxes)를 실제 장표로 바꿔 story.inline[자리]:
  inbox/ib_reports 그림(PNG·JPG) · 검사를 통과한 유튜브 장표 → `<img>` (그림 주소 /api/evidence/cards/{id}/file — inbox 밖 경로는 거절) ·
  IB 목표가·의견 변화 → 진짜 `<table>`(기관 | 종목 | 조치 | 의견 | 목표가 종전→새 | 변화) + 변화율 SVG 막대 · 그 밖 수치 → [항목|값] 표 · 수치 없음 → 주장 한 줄.
  어느 기사에도 안 붙은 장표만 '장표 브리핑' 면에. 예전 [장표 근거 박스]는 v70 전 호에서만 보임.
- **장표 해설** — 모든 본문 장표(+신문 그림 figures) 바로 아래 2~3문장(핵심 변화 → 투자 시사점). 한 번에 Vertex Gemini 4 Neon(→3.1 Pro, paper_desk.vertex_write — google_spend 상한 그대로)
  → 막히면 무료 통로(Jev finance.paper) → 그것도 안 되면 규칙 요약. 해설도 재료 대조(fidelity), 사라·팔라 문장은 버림.
- **IB 반영 바** — 신문 머리 아래 'IB 반영: Goldman Sachs(2) · Morgan Stanley(1) · JPMorgan(0) · BofA(0) · UBS · BlackRock …'(숫자 = 오늘 신문 본문 배지 문장 + 본문 장표에 실린 그 기관 근거).
  최근 창(평일 24 · 월 72시간) 새 IB 자료가 0건이면 빨간 '⚠ 신규 유입 0건'. 재료 data.ib_intake(evidence/houses.intake), 결과 story.ib_bar.
- **출처 배지** — 기사 본문에서 IB 이름이 나온 문장 끝에 [GS]·[MS]·[JPM]… (houses.badge_text, 화면은 작은 배지로). 기관 약호는 evidence/houses.py 한 곳.
- **발언 코너 제거** — '밤 사이 애널리스트 & 금융전문가 의견' 면(PARTS desk 의 analysts 칸)·프롬프트·JSON 스키마·화면·클라우드 HTML 에서 뺌(옛 호에서도 안 보임).
  밤사이 발언 재료(연준 인사 v70 추가 · IB 애널리스트 · 투자 대가 — paper_desk.analysts)는 1면·뉴욕·기업·경제 면 재료로 나눠 주고,
  조판 프롬프트가 '그 이슈의 기사 본문 안에 근거·인용·반론으로 녹이고, 어느 기사에도 닿지 않는 말은 버리라'고 시킴. 숫자 data.counts.analysts 는 '본문에 녹인 발언 재료' 수.
- 새 환경변수 없음. 테스트 tests/test_paper_v70.py. 한계: 방송가 면 장표(영상 장면)와 시장 지도는 예전 설명 그대로(Neon 해설 없음) · 모델이 기관 이름을 안 쓰면 배지도 없음.

## v71 (2026-12-10, 병철 텔레그램 요청 · 자동 감독 Step 23) — 포트폴리오 최적화 엔진 portfolio_optimizer.py
요청에 적힌 `portfolio_optimizer.py` 는 저장소에 없어 새로 만듦(옛 optimizer.py · rebalance.py(3단계)는 그대로). 화면 static/fin_popt.js, ③ 포트폴리오 구성 메뉴에 두 칸 더함.
- **후보**: 보유 종목(평가금액 큰 20개, 토스+다른 계좌) + 매수 결정 종목(개별주 = Satellite) + 인덱스 펀드 풀(기본 VOO·QQQ·SCHD·TLT·069500 KODEX 200 = Core).
  풀과 '인덱스 전체 최소 비중'(기본 30%)은 화면에서 더하고 빼며 fin_settings `popt_settings` 에 남음. 알려진 ETF(SPY·JEPQ 등 INDEX_NAMES)는 보유해도 '인덱스'로 셈.
- **0% 배제**: 모든 후보에 하한 min_weight(기본 3%, 화면 1~10%)·상한 max_weight(기본 25%) — 합 1·상자 안 투영(project_box). 후보 수 × 하한이 100% 를 넘으면 하한을 자동으로 낮추고 알림.
  선형 바닥(인덱스 전체 최소 · 목표 배당)은 벌점 + 마지막 맞춤(enforce). 낼 수 없는 목표면 낼 수 있는 최대로 맞추고 notes 에 적음.
- **Ledoit–Wolf 수축**: 1년(252거래일) 일간 로그 수익률의 표본 공분산을 '같은 분산·상관 0' 쪽으로 δ 만큼 당김(δ 는 자료가 정함, 결과 shrinkage). 순수 파이썬(numpy 없음).
- **방법 넷**: 최대 샤프(γ 를 바꿔 가며 '기대 수익 − γ/2 분산' 최대 → 샤프 최고) · 최소 변동성 · 리스크 패리티(위험 몫 같게) · 상관 분산형(분산 비율 = Σwσ / 포트폴리오 σ 최대).
- **배당**: fin_div_yield(symbol, yield, src, note, at) — 최근 1년 배당 합 ÷ 지금 가격. yfinance 가 설치돼 있으면 그것, 없으면 같은 Yahoo 차트 주소(events=div)를 직접(requirements 에 넣지 않음).
  20시간에 한 번만 새로, 못 받으면 옛 값 또는 0% + health_log(source finance.popt). 25% 넘는 값은 특별 배당으로 보고 버림.
  총 기대 수익 = 가격 기대(무위험 + β×ERP 5%p − S&P 500 배당, 2단계 '기대 수익(연)'을 믿음(기본 0.5)만큼 섞음, 투자 근거 약화 → 믿음 절반 · 깨짐 → 0) + 그 종목 배당.
  옵션: 목표 최소 배당(화면 1~4% 슬라이더, 끄면 없음) · 배당 가중치(배당 1%p 를 기대 수익에 더 쳐 주는 배수, 0~3).
- **권장 비중 지도(트리맵)**: tiles[{ticker, name, kind 개별주|인덱스, current(후보 안에서 다시 100%), target, delta(권장−지금), div, state}].
  넓이 = 권장 비중(squarified), 색 = 지금 − 권장: +1.5%p 넘으면 붉게(과다) · ±1.5%p 안 초록(적정) · −1.5%p 밑 푸르게(부족), 차이가 클수록 진함. 인덱스는 굵은 테두리. 블록·툴팁에 티커 · 현재 → 권장 (Δ%p) · 배당 · 자산구분.
- **상관 두 겹** (표 portfolio_corr_baseline_snap · portfolio_corr_baseline(snap_id, a<b, rho, rho_manual, memo) · portfolio_corr_daily(day, window '60'|'252', a, b, rho)):
  ① 전제 = [전제 상관 스냅숏 저장] 때 후보 전체의 252거래일 원래 수익률 상관. 짝 칸을 눌러 손 보정(rho_manual)·메모 — 새 스냅숏에도 같은 짝이면 옮겨짐, [보정 지우기].
     전제가 하나도 없으면 첫 일일 기록 때 '처음 기준(자동)'. (v61 fin_corr_premise(베타 보정, 매수 결정 종목)는 2단계 신호용으로 그대로 — 둘은 별개)
  ② 일일 = scheduler part `poptcorr`(아침 7시 뒤 하루 한 번, corr_daily 다음) — 최근 60·252거래일 상관, 처음엔 20거래일 거슬러(추이 미니 차트용), 800일 지나면 지움.
  경고: |현재(60일) − 전제| ≥ 0.25 또는 전제 음(−) → 현재 양(+). 화면 맨 위 '상관관계 전제 이탈 경고' + 짝마다 SVG 추이(점선 = 전제).
  화면 3단 탭 [전제 상관관계] [현재 상관관계] [괴리(현재 − 전제) 히트맵], 현재 창 60/252 선택.
- **텔레그램**: 경고가 있으면 일일 기록 뒤 한 번(같은 날·같은 짝 묶음이면 다시 안 보냄, fin_settings popt_corr_tg) — 새 환경변수 `CORR_ALERT_TELEGRAM`(코드 기본 1, 0 이면 끔),
  TELEGRAM_BOT_TOKEN·TELEGRAM_CHAT_ID 가 있을 때만. 아침 신문 텔레그램 요약(delivery.summary_text)에도 경고 줄(최대 5짝)을 붙임 — 없으면 아무것도 안 붙음.
- API: GET /popt/meta · PUT /popt/pool {symbols, index_min %} · POST /popt/run {method, min_weight %, max_weight %, div_target %, div_weight, index_min %, include_index, trust}
  · GET /popt/corr?view=baseline|daily|diff&window=60|252 · POST /popt/corr/baseline · PUT /popt/corr/baseline/{a}/{b} {rho, memo, clear} · GET /popt/corr/pair/{a}/{b} · POST /popt/corr/daily.
- 돈: LLM·Vertex 호출 없음(Yahoo·토스 무료 자료만) — google_spend 상한 그대로. 결정(kind=결정)은 만들지 않음. MCP 도구는 더하지 않음.
- 테스트 tests/test_portfolio_optimizer.py (20개 — 투영·수축·바닥·네 방법 0% 배제·총수익·배당 목표·인덱스 최소·트리맵 색·배당 실패·부호 반전 경고·텔레그램 한 번·손 보정·API·화면 연결).
- 한계: 가격은 토스 일봉(없으면 Yahoo) — yfinance 패키지는 설치하지 않음. KODEX 200 과 미국 종목은 함께 거래된 날만 씀(양국 휴장일 빠짐). 원화·달러 환율 효과는 상관·위험에 넣지 않음.

## v72 (2026-12-10, 병철 텔레그램 요청 · 자동 감독 Step 24) — 상관 추적: 지수 보정 · 추적 종목 직접 고르기 · 행렬 위/신호 아래
병철: "상관관계 추적에도 지수 보정을, 투자 결정 안 한 종목까지 추적되는 건 권장 비중 지도 후보 때문 — 추적 종목은 마음대로 바꾸게, 추적표는 행렬 위·비중 조절 신호 아래."
- **지수 보정** (portfolio_optimizer.py): 종목마다 자기 나라 지수(미국 SPY · 국내 069500 KODEX 200)로 r − α − β×지수(portfolio.adjust_returns 'beta', 창마다 β 를 다시 잼)를 만든 뒤 상관.
  쉽게: 시장 전체가 같이 오르내려 생기는 상관을 걷어 낸 '종목끼리의 고유한 관계'. 지수와 R² ≥ 0.95 로 같이 움직이는 것(VOO 같은 인덱스 펀드·지수 자신)은 남는 게 잡음뿐이라 보정 상관에서 뺌(결과 beta_skipped).
  일일 기록은 원래·보정 둘 다 — portfolio_corr_daily.window 칸에 원래 '60'|'252', 보정 '60b'|'252b'(옛 행 그대로). 지수 일봉은 국내 종목이 있을 때만 KODEX 200 을 섞음(함께 거래된 날이 줄지 않게).
  전제 표 portfolio_corr_baseline 에 rho_beta · rho_manual_beta 칸을 ALTER ADD(옛 행 보존, 빈 칸은 다음 일일 기록 때 그날 1년 값으로 채움 — 원래 값·손 보정은 안 건드림). 손 보정은 방식마다 따로, 메모는 같이.
  경고·텔레그램·아침 신문 요약은 화면에서 고른 방식(fin_settings popt_corr_settings.adjust, **기본 지수 보정**)으로. 경고 줄에 방식 이름이 붙음.
- **추적 종목 직접 고르기**: fin_settings popt_corr_settings.symbols(2~30개). 없으면 예전처럼 권장 비중 지도 후보 전체. 화면 칩 ×·더하기 + 빠른 고르기 [매수 결정 종목만] [보유 + 결정](인덱스 빼고) [후보 전체(기본)].
  바꾸면 일일 상관을 뒤에서 다시 기록(새 종목은 20거래일 거슬러 추이까지), 전제에 없던 짝은 그날 1년 값으로 더함(있던 짝은 그대로). 경고·행렬은 추적 종목 안의 짝만. 스냅숏도 추적 종목만.
- **화면** (fin_popt.js '상관 전제 vs 현재'): 위에서부터 추적 종목 칸 → 탭·창·수익률(지수 보정|원래) → **행렬** → 짝 보정 칸 → **비중 조절 검토 신호(전제 이탈 경고)** → 설명. (예전엔 경고가 행렬 위)
- API (기존 그대로 + 더함): GET/PUT /popt/corr/track {symbols, reset, adjust, refresh} · GET /popt/corr …&adjust=raw|beta · PUT /popt/corr/baseline/{a}/{b} 에 adjust · GET /popt/corr/pair/{a}/{b}?adjust=.
- 새 환경변수 없음 · 돈 드는 호출 없음. 테스트 tests/test_popt_corr_track.py (10개), 기존 test_portfolio_optimizer.py 는 '원래 수익률' 방식으로 고정해 그대로 통과.
- 한계: 지수 보정의 β 는 창(60·252거래일) 안에서만 잼 — 창이 짧으면 흔들림. 국내·미국 종목 짝은 서로 다른 지수로 보정. 옛 스냅숏의 보정 전제는 '스냅숏 날' 값이 아니라 처음 채운 날 값(새로 [전제 상관 스냅숏 저장]하면 정확).

## v74 (2026-12-10, 병철 텔레그램 요청 · 자동 감독 Step 26) — 아침 신문 수집 완료 게이트 (paper_gate.py)
병철: "원하는 자료가 기준만큼 수집됐을 때만 조간신문을 자동 생성하고, 자료가 부족하면 신문을 만들지 않게."
- **무엇을**: 자동 신문이 Gemini 4 Neon 조판을 부르기 **전에** `paper_gate.check_newspaper_readiness()` 로 자료를 센다 → PASS / HOLD + 누락 사유. DB 만 읽음(LLM·돈 안 듦).
  1) 미국장 시황 스냅숏 — 마지막으로 끝난 미국 정규장(주말·NYSE 휴장일 건너뜀, 2026·2027 목록 내장 + `GATE_US_HOLIDAYS`)의 지수 종가가 DB(fin_daily, ETF 로 이은 추정 포함)에 있나
  2) 근거 카드 — 최근 24시간(월요일은 72시간) 안에 모인 evidence_cards 수
  3) 장표·IB — 그중 youtube(youtube.evidence)·ib_public(ib.public)·news_quote(ib.quote)·ib_report/chart(ib_inbox) 카드 + 유튜브 장표(yt_charts 완료)
- **환경변수(기본값 — .env 에 넣으면 바뀜)**: `GATE_REQUIRE_MARKET_SNAPSHOT=true` · `GATE_MIN_EVIDENCE_CARDS=5` · `GATE_MIN_CHART_OR_IB_CARDS=1` · `GATE_RETRY_COUNT=2` · `GATE_RETRY_INTERVAL_MIN=20` · (선택) `GATE_US_HOLIDAYS=YYYY-MM-DD,...`
- **흐름** `paper_gate.run_gated()`: 검사 → PASS 면 예전 그대로 조판(paper.build → 클라우드면 delivery 가 텔레그램 완료 알림) ·
  HOLD 면 20분 쉬고 → 모자란 소스만 다시 모음(시세 → scheduler indices·candles / 근거·장표 → ib_collect.run_all) → 재검사, 최대 2번.
  끝까지 HOLD 면 **조판을 부르지 않고**, fin_paper 줄(날짜별 완료 표시)도 안 쓰고, 텔레그램 `[YYYY-MM-DD 조간신문 발행 보류]` + 항목별 충족/미충족 건수·누락 원인. 그날은 자동으로 다시 시도 안 함.
- **어디에 걸렸나**: 로컬 scheduler → `paper.run_background(gate=True)` → `paper.build_gated()` · 클라우드 runjob `_paper` → `build_gated(via='job')` (HOLD 면 `_deliver` 는 건너뜀, `RUNJOB_PAPER_FORCE=1` 이면 게이트 건너뜀).
  이미 낸 호의 기사 다시 쓰기·추가판은 게이트를 이미 지난 것이라 그대로. 화면 [만들기]·`POST /paper/run` 은 병철이 직접 누른 것이라 게이트 없음(예전 그대로).
- **텔레그램**: `/news` = IB 수집 → 게이트 → PASS 때만 조판(HOLD 면 보류 글만). `/news --force`(또는 -f) 만 게이트를 건너뛰고 지금 모인 자료로 발행(판정은 FORCE 로 기록). `/health` 에 최근 게이트 판정(PASS/HOLD·누락 사유·재시도 대기) 한 줄.
- 표 `paper_gate_log`(CREATE IF NOT EXISTS, 판정마다 한 줄, 120일) · API `GET /api/finance/paper/gate[?check=true]` · health_log 'finance.paper_gate'.
- 돈 안전장치 그대로(새 유료 호출 없음 — HOLD 면 오히려 Neon 호출이 줄어듦). 테스트 tests/test_paper_gate.py (17개: PASS · 재시도 후 PASS · 최종 HOLD 때 조판 미호출 · 월요일 72시간 · 휴장일 · /news --force · /health).
- 한계: 미국 휴장일은 2026·2027 목록만(그 뒤는 GATE_US_HOLIDAYS). 재시도 대기(최대 40분) 동안 자동 신문은 그 스레드에서 기다림 — 클라우드 Job 은 RUNJOB_MAX_MIN(45분)과 겹치면 뒤의 덜 중요한 일(all·candles)을 건너뜀.

## v76 (2026-12-10, 병철 텔레그램 요청 · 자동 감독 Step 29) — 포트폴리오 히트맵에서 빼기
병철: "포트폴리오에서 히트맵에 추가기능뿐 아니라 삭제기능도."
- **화면**(② 내 계좌, '다른 계좌 종목 더하기' 줄): [히트맵에서 빼기] 버튼 — 티커만 적으면 그 종목 통째로(확인 창), 수량도 적으면 그만큼만 줄임(판 몫 — 평균 단가·살 때 환율은 그대로).
  그 아래 '직접 더한 종목:' 목록에 종목마다 ✕ 버튼(통째로 빼기).
- **API** `DELETE /api/finance/portfolio/manual/{symbol}[?qty=&currency=KRW|USD]` → `portfolio.remove_manual()` — 바뀐 직접 적은 목록(portfolio_manual 설정)을 돌려줌. 없는 종목·0 이하 수량은 400/422.
- 토스 계좌 보유는 증권사 기록이라 못 뺌(직접 더한 몫만 — 같은 종목이 토스에도 있으면 토스 몫은 타일에 남음). 기존 `PUT /portfolio/manual`(목록 통째 저장)·`POST /portfolio/manual/add` 그대로.
- 새 환경변수·스키마 변경·돈 드는 호출 없음. 테스트 tests/test_portfolio_manual_remove.py (6개).

## v76.1 (2026-12-10, 병철 텔레그램 · 자동 감독 Step 30) — '히트맵 빼기 AMZN → Not Found' 고침
- **원인**: 빼기 기능(v76)을 텔레그램 /approve 로 승인하면 감독이 커밋만 하고 웹 서버를 다시 켜지 않았다. 화면 파일(js)은 새것인데 서버는 옛 코드라 `DELETE /portfolio/manual/{symbol}` 경로가 없어 404 "Not Found".
- **고침**: scripts/auto_supervisor.py 의 /approve 도 PASS 와 똑같이 — 텔레그램 요청 단계(adhoc)가 app/·config/ 를 바꿨거나 묶음 마지막 단계(restart_on_done)면 커밋 뒤 `restart_server()` (판정 함수 `_touches_app` 하나를 둘이 같이 씀).
- **화면**: 그래도 서버가 옛 코드면 'Not Found' 대신 "[업데이트 적용]으로 서버를 다시 켠 뒤 다시 눌러 주세요" 안내.
- 참고: AMZN 이 토스 계좌 보유라면 여전히 못 뺌(400 "직접 더한 종목에 없습니다") — v76 규칙 그대로.
- 테스트 tests/test_supervisor_approve_restart.py (5개). 새 환경변수·스키마·돈 드는 호출 없음.

## v77 — 신문 '넣은 자료' 구획 (2026-12-10, 병철 텔레그램 요청 '메타 뮤즈가 밤새 찾은 자료를 신문에')
- 넣은 기사·원문 링크(evidence/link_drop.py — 자세한 것은 evidence.md v77)를 조판 직전 처리하고, `paper.gather` 의 `data.links` → `paper_desk.brief_lines` 맨 앞 '[넣은 자료 …]' 구획 → BRIEF_CAPS 모든 면(1면 4000 · 밤사이 3500 · 기업 4000 · 산업 4000 · 장표 1500자).
- 화면 ① 아침 신문 위 '📎 넣은 자료 링크' 칸 (fin_paper.js?v=76a).
- 신문 시각은 이미 `MORNING_PAPER_TIME` 기본 11:00 (v68) — 바꾸지 않음. .env 에 다른 값을 넣었다면 그 값이 우선.

## v78 — 뮤즈 채널 장표를 기사 본문에 (2026-12-11, 병철 텔레그램 요청)
- 조판 직전 `muse.run()` → `gather` 의 `data.muse` → 재료 '[뮤즈 자료 …]' 구획(코너 금지 · 관련 기사 본문에 녹이기). `counts.muse`.
- `chart_cards` 에 `muse_link`(맨 앞, 등록 24h·월 72h 안이면 수집 시각 무관) · `place_boxes` 가 뮤즈 장표를 꼭 기사 자리에 · `paper_charts.card_spec` badge 'Muse' · 화면 [Muse] 배지.
- 게이트 `CHART_IB_TYPES` 에 `muse_link`. 자세한 것은 docs/modules/muse.md.
