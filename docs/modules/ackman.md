# 빌 에크먼(Pershing Square) 단독 투자 애널리스트 — v65 (2026-12-03)

병철 요청: "별도 챗봇 UI 없이 기존 gemini_chat 어댑터·DB·인박스·공용 MCP·텔레그램 리모컨에 편입. 크롤링이 깨지는 통로(X 직접 스크래핑,
PSH 사이트 봇 크롤링)는 빼고 접근성이 확실한 3-트랙으로."

## 큰 그림 — 자료가 흘러가는 길

```
[Track A-1] SEC EDGAR 공식 API ──────────────→ ackman_13f (분기 보유·비중·신규/증액/감액/전량 매도 · 13D)
[Track A-2] 구글 뉴스 RSS ─┐
[Track A-3] 유튜브 API ────┼─ 거르기(정치·대학·사회 폐기) ─→ ackman_corpus (+ FTS5 전문 검색)
[Track B]   POST /api/ackman/add ─┤                              ↑ 시드: 대표 성공·실패 사례 8건
[Track C]   inbox/ackman PDF ─────┘
                                   ↓
          ackman_analyst.py: 근거 카드 + orchestra 숫자 + 코퍼스 + 13F → Gemini 4 Neon(추론 high)
                                   ↓
         8대 원칙 Pass/Watch/Fail · Long/Pass/Short 렌즈 · 촉매 · 과거 언행 대조 · 킬 스위치 → ackman_analyses
                                   ↓
   00 AI 대화(모든 모델의 도구) · 공용 MCP · ④ 기업 보고서 · ⑤ 보고서 대결 · 텔레그램 /ackman
```

## 낱낱의 개념

- **13F**: 1억 달러 넘게 굴리는 미국 기관이 분기마다 SEC 에 내는 '보유 주식 목록'. 분기 끝 45일 안에 나와서 늦지만 정확하다.
  여기서는 직전 분기와 CUSIP(종목 고유 번호)로 맞대어 new(신규) · increase(증액) · decrease(감액) · same · exit(전량 매도)를 매긴다.
  평가액 단위는 2023-01-03 이전 공시가 천 달러, 그 뒤는 달러. 정정 공시(13F-HR/A)는 같은 분기가 겹쳐 넣지 않는다.
- **13D**: 한 회사 지분 5%를 넘게 가지며 경영에 관여할 뜻이 있을 때 내는 공시 (행동주의의 신호). 헤더의 SUBJECT COMPANY 이름 · 본문의 CUSIP · 지분율(%)을 최선으로 읽는다.
- **FTS5**: SQLite 안의 전문 검색 색인. 한국어 조사가 붙어도 찾히게 `trigram`(세 글자 조각) 토크나이저를 먼저 쓰고, 없으면 `unicode61`, FTS5 자체가 없으면 LIKE.
  검색어의 조사(에서·를·은 …)를 뗀 꼴도 함께 찾는다 ('밸리언트에서' → '밸리언트').
- **추론 깊이(thinkingLevel)**: Gemini 3·4 가 답하기 전에 얼마나 오래 '생각'할지. 거르기는 low, 분석은 high (생각한 토큰도 출력 단가로 셈).

## 표 (모두 CREATE TABLE IF NOT EXISTS — app/modules/ackman/store.py)

| 표 | 칸 |
|---|---|
| ackman_corpus | id, source_type(letter·deck·interview·news_quote·post_mortem), published_at, title, ticker_list(JSON), category(macro·company·valuation·governance·post_mortem), outcome(win·loss·ongoing·na), summary, key_quotes(JSON), source_url_or_path, origin(seed·news·youtube·add·inbox), dedup_key(UNIQUE), created_at |
| ackman_corpus_fts | FTS5 (title, summary, key_quotes, ticker_list) — 트리거로 corpus 와 함께 바뀜 |
| ackman_13f | filing_type, accession, filed_at, period, issuer, title_of_class, cusip, ticker, shares, value_usd, weight, put_call, change, shares_prev, change_pct, percent_of_class, source_url — UNIQUE(accession, cusip, put_call) |
| ackman_seen | key(yt:영상 · news:주소 · url:주소 · file:sha1) → status(queued·done·discard·failed), info, tries, error |
| ackman_meta | 마지막 실행 시각 · SEC 회사 이름표(하루 한 번) · 유튜브 백필 끝남 |
| ackman_analyses | ticker, created_at, model, usd, verdict, result(JSON) |

## 시드 (config/ackman_seed.json — 서버 켤 때 한 번, dedup_key = seed:<key>)

실패·반성: 밸리언트(2015~2017, 약 40억 달러 손실) · 허벌라이프 숏(2012~2018) · 넷플릭스 3개월 손절(2022) · 타깃(2007~2009 레버리지 단일 종목 펀드·위임장 대결 패배).
성공: 치폴레(2016 매수 → 경영진 교체) · 힐튼(2018 Q4, 자산 경량) · 캐나디언 퍼시픽(2011~2016 위임장 대결, 약 26억 달러) · 2020 CDS 헤지(약 2,700만 → 약 26억 달러).
금액·날짜는 공개 보도 기준 어림값이고 key_quotes 는 '요지(의역)'다 — 원문 인용은 서한 PDF 를 inbox 에 넣으면 판독기가 원문 그대로 더한다.

## 수집 (app/modules/ackman/collect.py · sec.py) — 갈래마다 격리, health_log source = ackman.*

| 갈래 | 언제 | 무엇을 |
|---|---|---|
| A-1 SEC | 하루 한 번 | submissions JSON → 13F-HR(처음 8분기, 그 뒤 새 것만) · SC 13D/SCHEDULE 13D. `.env SEC_USER_AGENT="이름 이메일"` 권장 (없으면 기본값 + health_log 경고). 요청 사이 0.15초 |
| A-2 뉴스 | 하루 한 번 | `("Bill Ackman" OR "Pershing Square") (stock OR stake OR short OR Fed OR yields OR letter OR presentation) when:7d` → 규칙(정치·사회 낱말만이면 폐기, 투자 낱말만이면 통과, 섞이면 LLM) → Gemini 4 Hydrogen → Flash(Vertex, strict) → 무료 LLM. LLM 이 막히면 섞인 기사는 보수적으로 폐기 |
| A-3 유튜브 | 3.5일마다(주 2회) + 처음 한 번 백필 15편 | YouTube Data API v3 (`YOUTUBE_API_KEY`) search(+videos 길이) → ① 10분 미만 제외(CNBC·블룸버그·폭스 비즈니스·야후 파이낸스 등은 5분 이상) ② 제목·설명 거르기 ③ 본 video_id 건너뜀 → 대기열. 한 번에 `ACKMAN_YT_PER_RUN`(기본 2)편씩 기존 워터폴(Vertex → 유료 키 → 무료 키 → 자막)로 판독, 실패는 3번까지 |
| B 즉시 | 요청 때 | `POST /api/ackman/add {url | text, title?, source_type?}` — 유튜브 주소는 대기열 + 바로 판독 시작, 기사는 본문을 읽어 추출, 글(X 스레드)은 바로 추출. 인용은 **원문에 글자 그대로 있는 것만** 남김 |
| C PDF | 6시간마다 · `POST /api/ackman/inbox` · /ingest_ackman | `inbox/ackman/*.pdf|png|jpg` → IB 판독기(ib_collect.read_document)를 에크먼 질문으로 재사용 → 종목·주제마다 한 줄 → `inbox/ackman/processed/` 로 (지우지 않음, 같은 내용은 sha1 로 건너뜀) |

정기 실행: `.env ACKMAN_COLLECT_HOURS`(기본 6, 0 = 끔) — 서버 켜고 10분 뒤 첫 확인, 갈래마다 '할 때가 됐나'를 따로 봄. 클라우드 워커 임대(cloud_gate) 를 따름.

## 판단 엔진 (app/modules/ackman/ackman_analyst.py)

1. 사실: 근거 카드(evidence_for 30장) · 구루의 눈 scorecard(SEC 재무·주가·컨센서스 숫자) · 심층 분석 최신 완성 판 요약(있으면).
2. 에크먼 기록: 코퍼스 검색(티커·회사 이름) + **반성(post_mortem)·성공(win) 사례는 늘 함께** + 13F/13D 줄 + 퍼싱 최신 포트폴리오 상위 15.
3. 8대 원칙: 단순·예측가능성 · 잉여현금흐름 · 시장 지배력 · 진입장벽 · 외부변수 저노출 · 재무건전성 · 경영진·지배구조 · 밸류에이션 → Pass / Watch / Fail + 이유 + 코퍼스 id.
4. 렌즈 의견 Long / Pass / Short + 확신 · 촉매 · 과거 언행 대조 · 퍼싱이 실제로 한 일 · 킬 스위치(조건·지표·기준값) · 기대 수익률 관점 · 더 필요한 자료.
- 모델: Gemini 4 Neon(Vertex, thinking high, 최대 16384 토큰) → 3.1 Pro Preview(high) → Vertex 를 못 쓰면 Jev 배차 'ackman.analysis'. 돈은 vertex 장부·상한.
- 답 검사(normalize): 원칙 8개를 정한 순서로, 모르는 등급은 Watch, 모르는 의견은 Pass, 자료에 없는 코퍼스 id 는 지움.
- 같은 종목은 24시간 안이면 저장된 결과(force 로 새로). 의견은 '에크먼의 기준으로 보면'이라는 렌즈 — 기억 저장소에 kind=결정 을 쓰지 않는다.

## 연결된 곳

- API `/api/ackman/`: status · corpus?q=&ticker=&category=&outcome= · corpus/{id} · 13f?ticker=&period=&kind=13F|13D · add · inbox · collect?track= · analyze/{t}?force=&wait= · analysis/{t} · analyses
- MCP(공용, Claude·Gemini CLI·대화창 모든 모델): `query_ackman_corpus(query, ticker?, category?, outcome?, limit, detail)` · `run_ackman_analysis(ticker, force, detail)` — 대화창 CORE 에 넣어 바로 보임.
- 화면: ④ 기업 보고서에 '에크먼 렌즈' 칸(dz-ackman) · ⑤ 보고서 대결에 '에크먼 렌즈 — 두 진영 옆에 놓고 비교'(통과 원칙 = 롱 편, 미달 원칙 = 숏 편) — static/fin_ackman.js.
- 텔레그램: `/ackman <티커>` · `/ackman_add <URL|글>` · `/ingest_ackman` · 자연어 '에크먼 + 티커 + 분석'.

## 새 .env 값 (모두 없어도 돎)
- `SEC_USER_AGENT` — "이름 이메일" (SEC 규칙). `YOUTUBE_API_KEY` — 이미 있음. `ACKMAN_COLLECT_HOURS`(6) · `ACKMAN_YT_PER_RUN`(2) · `GEMINI4_THINKING`(대화 추론 깊이 고정).

## 테스트
tests/test_ackman.py (코퍼스·FTS·SEC 가짜 공시·뉴스/유튜브 거르기·즉시 투입·PDF·분석 엔진·모델 순서) · tests/test_gemini4.py · tests/test_ackman_ops.py — 네트워크·유료 API 없음.

## v66 (2026-12-04, 병철 텔레그램 요청) — 렌즈 자동 닫힘 고침 · 컨센서스 · 퍼싱 스퀘어 메뉴

### 고친 버그: 에크먼 렌즈를 펼치면 몇 초 뒤 저절로 접힘
- 원인: ⑤ 보고서 대결은 일이 돌고 있으면 5초마다 `#dl-box` 를 통째로 다시 썼다(innerHTML). 그때 '에크먼 렌즈' 칸(`<details>`)이 닫힌 새 칸으로 바뀌었다.
  ④ 기업 보고서도 자료 받기가 끝나거나(3초 확인) 명암을 바꾸면 화면 전체를 다시 그렸다.
- 고침: ⑤ 는 같은 종목이면 근거 카드·에크먼 렌즈 칸의 DOM 을 떼었다가 그대로 다시 끼운다(열림·읽은 내용 유지, 쓰던 '내 쟁점' 글도 지킴).
  칸을 열었는지는 화면 밖 상태(panelOpen)에 두어 종목을 바꿔도 유지. fin_ackman.js 는 keepUI(받은 내용이 같으면 손대지 않음) + 칸마다(`data-akk`)
  열림을 이 브라우저(localStorage `orchestra.ackman.open`)에 기억 — 사용자가 닫기 전까지 열린 채.
- 분석이 끝나면 `finackman` 이벤트 → 같은 종목을 띄운 ④·⑤·③ 이 함께 새로 그림.

### 컨센서스 — 유명 투자자 13F (app/modules/ackman/superinvestors.py)
- 표 `superinvestor_13f` (CREATE TABLE IF NOT EXISTS): investor, cik, accession, filed_at, period, issuer, cusip, ticker, shares, value_usd, weight, put_call,
  change(new·increase·same·decrease·exit), shares_prev, change_pct, source_url — UNIQUE(cik, accession, cusip, put_call).
- 투자자(코드 기본값, `config/superinvestors.json` 이 있으면 그것): 워런 버핏(Berkshire 0001067983) · 빌 애크먼(퍼싱 — ackman_13f 를 그대로 읽음, 다시 받지 않음) ·
  드러켄밀러(Duquesne Family Office 0001536411) · 테퍼(Appaloosa 0001656456) · 클라만(Baupost 0001061768) · 마이클 버리(Scion 0001649339).
- 수집: 에크먼 정기 수집의 갈래 `superinvestors` — 하루 한 번, 처음엔 최근 2분기, 그 뒤 새 13F 만. sec.py 의 정보 표 읽기·직전 분기 맞대기·티커 맞추기를 그대로 씀.
  투자자 하나가 막혀도 다음은 계속(health_log `superinvestor.sec`). SEC 공식 API 라 돈이 들지 않음. `POST /api/ackman/collect?track=superinvestors` 로 바로.
- 점수(투자자마다 −100 강한 숏 ~ 0 중립 ~ +100 강한 롱): 보통주 보유 +35(+ 그 투자자 포트폴리오 비중이 클수록 최대 +30) · 신규 +25 · 증액 +15 · 감액 −30 ·
  전량 매도 −50 · 풋옵션 −60 이하(신규·증액이면 −15 더) · 콜옵션 +45 이상 · 근거 카드에 이름이 나오는 롱 발언 +10(최대 +20) · 공개 숏 발언 −25(최대 −50).
  컨센서스 = 신호가 있는 투자자 점수의 평균. 13F 는 늦고(분기 끝 45일 뒤) 공매도는 안 보이므로 숏 쪽은 전량 매도·풋·발언으로만 잡는다.
- API: `GET /api/ackman/consensus/{t}` · `GET /api/ackman/superinvestors`(투자자별 최신 분기·줄 수).

### 화면 (③ 기업 분석 · 포트폴리오 구성의 하위 메뉴 — static/fin_lens.js)
- **퍼싱 스퀘어**: 종목 칩(보유 ● · ③ 목록 · ④ 보고서 회사) 또는 아무 티커 → 8대 원칙 채점 · Long/Pass/Short · 핵심 촉매 · 과거 언행 대조 · 킬 스위치 ·
  퍼싱의 실제 13F/13D. 분석이 없으면 [에크먼 렌즈로 보기] 가 바로 부름(기존 Vertex 장부·상한 그대로).
- **컨센서스**: 맨 위 가로 수직선(Short −100 ← 0 → +100 Long, 롱 = 빨강 · 숏 = 파랑) 위에 투자자별 점과 컨센서스 표지 → 아래 표(투자자 · 분기 · 비중 · 직전 분기 대비 · 옵션 · 공개 발언 · 점수).
- ③ 종목 머리의 **연동 줄**(`GET /api/finance/company-link/{t}`): ④ 보고서 최신 판·쓰는 중 · 에크먼 렌즈 의견 · 컨센서스 · 근거 카드 오른다/내린다.
  ④ 에서 판을 열거나(fincompany) 에크먼 분석이 끝나면(finackman) 바로 다시 읽는다.

테스트: tests/test_consensus.py (점수 방향 · 가짜 SEC 수집과 실패 격리 · 컨센서스 + 근거 카드 · 검색 · 연동 줄 · 화면 코드 모양).
