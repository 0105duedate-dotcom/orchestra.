# evidence — 근거 카드 · 헬스 로그 · 다시 돌릴 일 (v59 Step 1, 2026-12-01)

유튜브·IB 리포트·장표·뉴스에서 나온 "주장"을 모두 같은 모양의 카드(Evidence Card)로 모아 두는 바닥.
이후 단계(수집기·종합·대결)가 이 위에 올라간다. 이번 단계는 저장소와 읽기 API 만 — 화면·수집기는 아직 없음.

- 코드: `app/modules/evidence/store.py`(로직) · `router.py`(API). main.py 에는 include 한 줄.
- 표는 store 가 처음 쓸 때 `CREATE TABLE IF NOT EXISTS` 로 만든다 (db.py 의 SCHEMA_VERSION 은 안 올림, 기존 데이터 그대로).

## 표
### evidence_cards — 주장 하나 = 카드 하나
| 칸 | 뜻 |
|---|---|
| ticker_list | JSON 배열 `["NVDA","AMD"]` (대문자로 맞춤) |
| source_type | youtube · ib_report · ib_public · news_quote · chart · manual |
| source_name | 채널·증권사·매체 이름 |
| published_at / collected_at | 원문이 나온 때 / 모은 때 |
| claim | 한 문장 주장 (비면 거절) |
| metrics | JSON — 숫자·목표가·배수 등 |
| stance | bull(오른다) · bear(내린다) · neutral · mixed |
| source_url_or_path | 원문 주소나 파일 |
| confidence | 0~1 (밖이면 잘라 맞춤) |
| dedup_key | UNIQUE. 기본 = sha1(출처 종류·출처 이름·주소·주장) — 띄어쓰기·대소문자만 다르면 같은 카드 |
| raw_excerpt | 짧은 원문 발췌 (500자까지) |

`evidence_card_tickers(card_id, ticker)` 는 티커별 조회를 빠르게 하는 보조 표.

### health_log — 수집기가 돌 때마다 한 줄
at · source(어느 수집기) · run_id · level(info=성공 · warn · error · discard=버림) · reason(원인) · detail(JSON).
`log_health()` 는 자기 자신이 실패해도 예외를 던지지 않는다 (로그 때문에 수집이 멈추지 않게). detail 에 키·토큰 같은 비밀값을 넣지 말 것.

### retry_queue — 실패한 일 다시 돌리기
source · job(JSON, 다시 돌릴 때 필요한 인자) · attempts · next_at · last_error · status(pending · done · dead).
실패할 때마다 기다림이 두 배: 1분 → 2분 → 4분 → 8분 … (최대 6시간). 5번 실패하면 dead(더 안 돌림).

## 함수
- `add_card(claim, source_type, tickers=, source_name=, published_at=, metrics=, stance=, source_url_or_path=, confidence=, raw_excerpt=, dedup_key=)` → `{"id", "created"}` (중복이면 기존 id, created=False)
- `cards_by_ticker(ticker, since=None, limit=50)` · `recent_cards(source_type=None, limit=50)` · `card_stats()`
- `log_health(source, level, reason=, detail=, run_id=)` · `pipeline_health(hours=24)` → 소스별 ok·warn·error·discard 개수, 최근 오류 20개, retry 상태별 개수
- `enqueue_retry(source, job, error=, next_at=)` · `due_retries(now=None, source=None)` · `mark_retry(id, ok, error=, now=)`

수집기에서 쓰는 모양 (한 소스가 실패해도 전체는 계속):
```python
try:
    ...수집...
    store.log_health("youtube", "info", run_id=rid)
except Exception as e:
    store.log_health("youtube", "error", reason=str(e)[:200], run_id=rid)
    store.enqueue_retry("youtube", {"video_id": vid}, error=str(e)[:200])
```

## API (읽기 전용)
- `GET /api/evidence/ticker/{ticker}?since=&limit=`
- `GET /api/evidence/recent?source_type=&limit=` (카드 + card_stats)
- `GET /api/evidence/health?hours=24`

## 설정값 (환경변수 없음 — 코드 상수)
`MAX_ATTEMPTS=5` · `BACKOFF_BASE_SEC=60` · `BACKOFF_MAX_SEC=21600` · `EXCERPT_MAX=500` (store.py 맨 위)

## 테스트
프로젝트 첫 pytest. `.venv/Scripts/python.exe -m pytest -q tests`
- `tests/conftest.py` 가 app 을 import 하기 전에 `ORCHESTRA_DB` 를 임시 파일로 바꾸고, 테스트마다 `db.DB_PATH` 를 새 임시 DB 로 바꾼다 → 실제 `data/orchestra.db` 는 안 건드림.
- 네트워크·유료 API 를 부르지 않는다.

## v59 Step 2 — 유튜브가 채우는 카드 · 헬스 로그 소스 이름
- `source_type='youtube'` 카드는 app/modules/youtube/evidence_link.py 가 만든다 (우선 채널 영상 · 금융 영상의 요약이 끝날 때). 자세히는 docs/modules/youtube.md v59.
- health_log 소스: `youtube.waterfall`(워터폴 단계마다 성공 info · 막힘 warn · 자막도 못 함 error) · `youtube.freshness`(건너뛴 영상 discard) · `youtube.evidence`(카드 몇 장 · 실패).

## v59 Step 3 — 글로벌 IB 리서치 & 장표 Inbox (2026-12-01)
코드 `app/modules/evidence/ib_collect.py` · 소스 목록 `config/ib_sources.json` · 테스트 `tests/test_ib_collect.py`.
세 갈래가 모두 같은 모양의 근거 카드가 된다.

1. **공개 피드** → `source_type='ib_public'`. `public_feeds` 목록(이름 · kind · url 또는 q · enabled).
   - kind `rss` = RSS·Atom 주소 그대로 · `google_news` = 구글 뉴스 RSS 검색어(q, 예: `site:goldmansachs.com/insights`) · `page` = 웹 페이지 한 장(og:title·설명).
   - 처음 넣은 것: Goldman Sachs Insights · Morgan Stanley Thoughts on the Market · BlackRock Weekly Commentary · J.P. Morgan Insights (모두 google_news — 회사 RSS 주소가 자주 바뀌어서). 직접 RSS/페이지 줄은 `enabled:false` 로 넣어 둠(주소 확인 뒤 켜기).
   - 글 하나 = 카드 하나 (제목 + 요약 첫 문장). 티커는 `(NVDA)` · `$NVDA` · `NASDAQ:NVDA` · 회사 이름(`company_tickers`)으로 찾음. 확신도 0.5.
2. **비공개 IB 인용 레이더** → `source_type='news_quote'`. `quote_radar.queries` 의 검색어(`(Goldman Sachs OR …) ("price target" OR upgrade OR downgrade) when:1d`)를 구글 뉴스로.
   - 기사 제목에서 규칙으로: 증권사(`ib_names` 별칭) · 종목 · 목표가(“to $250 from $220”) · 의견(upgrade·downgrade·목표가 상향/하향·개시·유지) · 투자의견(overweight 등). 증권사 + (의견 또는 목표가)가 없으면 버림(개수만 health_log).
   - 규칙이 종목·목표가를 못 찾으면 무료 글 정리 LLM(Jev 일 `evidence.ib_quote`, cheap, Gemini 안 씀)에 한 번 묻는다 — 막히면 규칙 결과 그대로. 끄기: `ORCHESTRA_IB_QUOTE_LLM=0`.
   - metrics = {ib, action, rating, target, target_from, company, publisher}. 여러 매체가 같은 소식을 전해도 (증권사·종목·의견·목표가·날짜)가 같으면 카드 하나.
   - 증권사 의견은 '그 증권사가 그렇게 말했다'는 기록일 뿐 — 사라·팔라가 아님.
3. **로컬 inbox** → `source_type='ib_report'`(리포트 PDF) 또는 `'chart'`(그래프·표 그림). 폴더 `C:\orchestra\inbox\ib_reports\` (없으면 만듦)에 PDF·PNG·JPG 를 넣으면 된다.
   - Gemini 가 파일을 직접 보고 낸 곳 · 날짜 · 주장(최대 15) · 종목 · 숫자 · 입장 · 확신도 · 원문 발췌를 JSON 으로 돌려준다.
   - 통로 순서 `IB_INBOX_LANES` (기본 `free,vertex`): ① 무료 키 → ② Vertex(`vertex.generate` — ENABLE_VERTEX 스위치 · google_spend 하루 $6·전체 $270·2027-02-28 자동). `paid`(AI Studio 유료 키, google_spend `yt_paid` 상한 확인 후)는 직접 넣을 때만.
   - **원본은 지우지 않는다.** 끝난 파일은 `inbox\ib_reports\_done\` 으로 옮김(같은 이름이 있으면 뒤에 시각). 표 `ib_inbox_files`(sha1 = 내용 지문 · 상태 done/failed/skipped · 카드 수 · 통로)로 같은 내용 파일은 다시 읽지 않고 _done 으로만.
   - 실패한 파일은 그 자리에 남고 retry_queue 차례(1분→2분→…, 5번이면 dead)에만 다시 읽는다. 18MB 넘는 파일은 건너뜀(나눠서 넣기). 레퍼런스 inbox 감시기는 `ib_reports` 폴더를 무시한다.

**격리**: 피드·검색어·파일 하나하나가 따로 try — 하나가 실패해도 나머지는 계속. 실패는 health_log(error) + retry_queue(같은 일이 pending 이면 또 넣지 않음). `run_all()` 은 갈래(다시 돌리기·공개·인용·inbox) 하나가 통째로 무너져도 다음 갈래를 돈다.
health_log 소스 이름: `ib.public` · `ib.quote` · `ib.inbox` (+ 갈래 통째 실패 `ib.retries` 등).

**언제**: 서버가 켜지고 5분 뒤, 그 뒤 `IB_COLLECT_HOURS`(기본 6)시간마다. 0 이면 끔. 손으로: `POST /api/evidence/ib/run` · 상태 `GET /api/evidence/ib/status`(마지막 결과 · inbox 에 남은 파일).

새 환경변수 (모두 코드 기본값이 있어 .env 에 안 넣어도 됨): `IB_COLLECT_HOURS=6` · `IB_INBOX_LANES=free,vertex` · `ORCHESTRA_IB_QUOTE_LLM=1`.
코드 상수: `PER_FEED=15` · `MAX_FILE_MB=18` · 인용 검색어마다 `quote_radar.per_query`(40).

남은 한계: 구글 뉴스 검색 결과는 제목만 있어 공개 피드 카드가 얕다(본문은 안 읽음) · 인용 레이더는 영어 제목 규칙 위주라 한국어 기사·특이한 문장은 놓칠 수 있음 · 회사 이름→티커 표(`company_tickers`)는 손으로 늘려야 함 · 화면은 아직 없음(API 만).

## v59 Step 4 — 공용 MCP 도구 & 협업 프로토콜 (2026-12-01)
Claude 와 Gemini CLI 가 같은 MCP 서버(`app/mcp_server.py`)로 파이프라인을 보고 돌린다. 역할·감독 흐름·텔레그램 명령·금지 사항·돈 안전장치는 `docs/COLLAB_PROTOCOL.md`.

- MCP 도구 4개 (결과는 `_compact_convert` 한 덩어리 JSON, 기본 요약):
  - `get_pipeline_health(hours=24, detail=False)` — `store.pipeline_health` + `card_stats` + IB 수집 상태·inbox 에 남은 파일. 요약은 최근 오류 5건·많이 나온 티커 5개.
  - `get_evidence_by_ticker(ticker, limit=20, detail=False)` — `cards_by_ticker` + 입장별 개수. 요약 카드 = id·날짜·종류·출처·입장·확신도·주장 200자·주소.
  - `ingest_ib_inbox()` — `ib_collect.run_inbox()` 를 바로. `ib_collect._LOCK` 을 기다리지 않고 잡아 보고, 정기 수집이 돌고 있으면 `{"busy": true}`.
  - `retry_failed_jobs(limit=10)` — `ib_collect.run_retries(limit=)` (limit 인자를 새로 붙임, 기본 None = 예전처럼 전부). 결과에 줄 상태(`queue`)·아직 차례인 일 수(`still_due`).
- 도구가 통째로 실패하면 health_log 소스 `mcp.<도구 이름>` 에 error 를 남기고 ToolError.
- 결정·돈 쓰는 설정 변경 도구는 없다. 돈이 드는 경로(inbox 판독의 Vertex·유료 키)는 기존처럼 `read_document` 안에서 스위치·google_spend 를 거친다.
- Gemini CLI 설정 예시 `docs/gemini_settings.example.json` (비밀값 없음 — 서버가 .env 를 스스로 읽음, `apply_update`·`record_my_decision` 은 `excludeTools`).
- 테스트 `tests/test_mcp_evidence.py` — 4개 도구를 함수로 직접 부름 · 기존 도구 140개의 이름·인자가 `tests/mcp_tools_snapshot.json`(Step 4 직전) 그대로인지 · 예시 설정에 비밀값이 없는지. **새 MCP 도구를 더할 때는 이 스냅숏 파일에도 한 줄 넣어야 테스트가 통과한다** (도구가 몰래 생기거나 인자가 바뀌는 것을 막는 장치).

## v59 Step 5 — 종목 근거 연동 & 통합 Dry-run (2026-12-01)
### 화면에 잇기 (카드는 자료일 뿐 — 결정은 여전히 화면 버튼에서만)
- 공용 화면 파일 `app/static/fin_evidence.js` → `window.finEvidence.mount(el, ticker)`(한 줄 목록) · `mountCamps(el, ticker, ev)`(롱/숏 두 칸). 카드마다 입장(오른다·내린다·중립·엇갈림) · 출처 종류·이름 · 날짜 · 확신도 · 원문 링크(파일이면 파일 이름). 스타일은 fin_build.css 끝 `.ev-*`.
- ③ 기업 분석: 종목 화면 '이 종목의 전제' 칸 아래 **투자 근거 자료 — 근거 카드** + 포트폴리오 구성 2단계 전제 목록의 종목마다 접는 칸(펼칠 때 읽음).
- ④ 기업 보고서: '근거 카드 — 이 회사에 대한 주장' 접는 칸 (index.html `dz-evidence`).
- ⑤ 보고서 대결: '근거 카드 — 진영별 참고 자료' — 롱 진영 = bull, 숏 진영 = bear, 그 밖 = neutral·mixed. **대결 글(LLM 재료)에는 넣지 않았다** (돈·글 흐름 그대로, 옆에 놓고 비교하는 자료).
- 확신도 = 출처가 숫자·근거를 얼마나 분명히 댔나이지, 주장이 맞을 확률이 아니다.

### API · 함수 (새 필드만 더함 — 기존 모양 그대로)
- `GET /api/evidence/ticker/{t}` 에 `counts`(입장별 개수) 추가.
- `store.evidence_for(ticker, limit=40)` → `{ticker, total, counts, long, short, other}` · 읽기가 실패해도 예외 없이 빈 묶음(+error). `store.stance_counts(cards)`.
- `GET /api/finance/duel/{symbol}` 응답에 `evidence` 추가 (`duel.evidence()` — 근거 표가 망가져도 대결 화면은 그대로).

### 통합 Dry-run — `scripts/evidence_dryrun.py`
모든 근거 수집기를 **가짜 소스**로 한 번씩: IB 공개 피드 · 인용 레이더 · inbox 판독 (실제 정기 수집과 같은 `ib_collect.run_all`) → 유튜브 요약 → 카드(`evidence_link.save_cards`) → 다시 돌리기(`run_retries`).
일부러 소스 하나를 고장 내고(`--fail ib.public|ib.quote|ib.inbox|youtube.evidence|branch|none`, 기본 ib.public) 확인하는 것:
끝까지 돎 · 고장 낸 소스가 health_log 에 error · 나머지 소스는 info 이고 error 없음 · 다른 소스로 카드가 생김 · 종목 묶음이 롱·숏으로 나뉨.
- 안전망: 돌리는 동안 socket 연결 · Vertex `generate` · Gemini `_post` 를 막아 둔다 — 실수로 인터넷·돈 드는 호출을 하면 바로 실패로 드러남.
- 혼자 돌리면 임시 폴더에 새 DB(`ORCHESTRA_DB`)를 만들어 쓴다. 실제 `data/orchestra.db` 경로면 거절.
- 돌리기: `.venv\Scripts\python.exe scripts\evidence_dryrun.py --fail ib.inbox` (끝 줄 '결과: 통과', 종료 코드 0).
- 테스트: `tests/test_evidence_dryrun.py` (여섯 가지 고장 모두 · retry_queue · 실제 DB 거절 · evidence_for · API·대결 응답 모양 · 화면 파일 연결).

새 환경변수 없음. 남은 한계: 화면은 최근 40장까지만 보임(오래된 카드는 API limit 으로) · 같은 소식이 다른 출처 이름으로 들어오면 카드가 둘 · dry-run 은 유튜브 영상 판독(워터폴) 자체는 다루지 않음(tests/test_youtube_waterfall.py 가 따로 확인).

## v62 — 클라우드 워커 (2026-12-02)
health_log 소스 `cloud.bridge`(노트북↔워커 열쇠 교대·사본 올리기/받기·저장소 오류) · `cloud.worker`(워커에서 일 시작 실패). 자세히는 docs/modules/cloud.md.

## v70 — IB 유입 점검·보수 · 기관별 집계 (2026-12-10, 병철 텔레그램 요청)
DB 를 보니 ① 공개 피드(구글 뉴스 검색)가 2023·2025년 옛 글을 새 카드로 넣고 ② 같은 제목·같은 사건이 주소·매체만 달리 여러 번 ③ 기관과 상관없는 일반 기사('$500 million deal')가 들어왔다.
- 신선도 게이트: 평일 24시간 · 월요일 72시간 + 여유 12시간(FRESH_SLACK_H)보다 오래된 글은 버림 (ib.public · ib.quote 모두, 게시 시각이 없으면 둠).
- 같은 제목(대소문자·문장부호 무시) 막기 · 인용 레이더 열쇠 = 증권사·(티커→회사 이름→제목)·조치·날짜 ('news_quote.v70' — 목표가 숫자를 빼 같은 사건을 매체마다 따로 넣지 않음).
- 구글 뉴스 검색 피드는 기관 이름이 글에 있어야 · 인용은 '목표가·의견·커버리지' 말 없이 달러 숫자만 있으면 버림 · 'X upgraded by Barclays' 는 Barclays · 'Adjusts PT … Keeps Buy' 는 목표가 하향/상향.
- 버린 까닭은 health_log 에 개수로(옛 기사 · 같은 제목 · 같은 사건 다른 매체 · 기관 무관).
- evidence/houses.py: 기관 약호(GS·MS·JPM·BofA·UBS·BLK·Citi·BARC·JEF·BERN·WFC·DB·EVR·MIZ·NOM) · intake(hours) 기관별 새 IB 카드 수.
  `/api/evidence/health` 에 `ib_houses`(새 필드, 예전 필드 그대로) · MCP get_pipeline_health 의 `ib_houses` · 텔레그램 /health 에 '🏦 IB 신규 수집 … GS n · MS n …'(0건이면 ⚠).
- 2026-12-10 실제 DB(읽기만): 최근 24시간 IB 카드 215장(인용 203 · 공개 피드 12) — GS 14 · MS 42 · JPM 17 · BofA 2 · UBS 19 · BLK 2 · Wells Fargo 71(헬스케어 커버리지 개시 묶음) …, 기관 모름 0.
- `/api/evidence/cards/{id}/file`: inbox 리포트·장표 원본(신문 본문 그림용, inbox 밖 경로 거절).
- 테스트 시계: ib_collect._clock 을 바꿔 끼움(tests/test_ib_collect.py · scripts/evidence_dryrun.py 는 가짜 기사 날짜 2026-12-01 에 맞춤).

## v75 — 공개 금융 텔레그램 채널 수집 (telegram.channels, 2026-12-10, 병철 텔레그램 요청)
코드 `app/modules/evidence/tg_channels.py` · 채널 목록 `config/telegram_channels.json` · 테스트 `tests/test_tg_channels.py`.
- **수집**: 텔레그램 로그인 없이 공개 채널 웹 미리보기 `https://t.me/s/<채널아이디>` 를 읽는다(필요하면 `?before=` 로 3쪽까지).
  최근 24시간(월요일 72시간) 글만 — 글 · 쓴 시각(한국 시각으로 바꿈) · 글 주소 `https://t.me/<채널>/<번호>` · 첨부 그림 주소(글마다 3장까지).
  이미 처리한 (채널, 글 번호)는 표 `tg_channel_posts`(status carded·discarded·failed, 카드 수, 받은 그림 경로)로 건너뜀.
- **4분류 사전 거르기 [분석 / 사실 / 전달 / 홍보]** — 규칙(낱말·수치·길이·전달 표시)이라 돈이 안 든다. [홍보](광고·리딩방·가입 권유·인사·짧은 잡담)는 카드로 만들지 않고 버림(개수만 기록).
  ※ 요청에 '기존 4분류 필터'라고 했지만 코드에 같은 이름의 필터가 없어 이번에 같은 네 갈래로 새로 만들었다 (`tg_channels.classify`).
- **장표 판독**: 그림은 `inbox/ib_reports/_telegram/<채널>/<번호>_<n>.jpg|png|webp` 에 받아 둔다(지우지 않음 · inbox 판독기는 `_` 폴더를 건너뜀).
  판독은 IB inbox 와 같은 `ib_collect.read_document`(Gemini 멀티모달) — 통로 `TG_CHART_LANES`(기본 `vertex,paid`):
  Vertex 먼저(ENABLE_VERTEX 스위치 · google_spend 하루 $6·전체 $270·2027-02-28) → 유료 키(google_spend `yt_paid` 매달 $10). 상한이면 그 통로는 건너뜀.
  한 번 돌 때 최대 `TG_CHART_MAX`(기본 10)장 — 넘친 그림의 글은 표에 적지 않아 다음 차례(창 안이면)에 다시 읽음. `TG_CHART_READ=0` 이면 판독 끔(글 카드만).
- **카드** `source_type='telegram_channel'` (근거 카드 표의 종류 CHECK 에 새로 넣음 — 옛 DB 는 처음 열 때 표를 다시 만들어 카드를 그대로 옮김, 개수가 다르면 되돌림):
  - 글 카드: 주장 = 글 첫 줄(들) · 주소 = 글 주소 · metrics = channel·message_id·link·category·kind(text)·views · 확신도 분석 0.5 · 사실 0.55 · 전달 0.4.
  - 장표 카드: 주장 = 판독한 핵심 논리 · 주소 = 로컬 그림 경로 · metrics = 수치들 + link·image_path·chart_table(columns, rows)·chart_title·as_of·origin·kind(chart).
- **격리**: 채널 하나가 막히면 health_log(소스 `telegram.channels`, detail.channel) + retry_queue(kind channel) 하고 다음 채널. 그림 판독 실패는 글 카드는 남기고 kind post 로 다시 돌림.
- **언제**: IB 수집 `ib_collect.run_all` 의 다섯째 갈래 `telegram` → 서버 정기 수집(IB_COLLECT_HOURS, 기본 6시간) · 텔레그램 `/news`(`POST /api/evidence/ib/run`) · 신문 게이트 재수집이 모두 포함.
  Cloud Run Job(`app/modules/cloud/runjob.py`)은 차례 `telegram` 을 news 뒤·paper 앞에 넣음. 끄기 `TG_COLLECT=0`.
  (요청 글의 `scripts/morning_autopilot.py` · `cloud/morning_newspaper_job.py` 는 이 저장소에 없다 — 실제 자리는 서버 정기 수집·paper_gate 재수집과 cloud/runjob.py.)
- **신문**: `paper_desk.chart_cards` 가 텔레그램 카드를 장표 근거로(그림·수치·'분석' 글만) → 기사 본문 인라인 장표(`paper_charts.card_spec`: 그림이면 img + 판독 표, 그림이 없으면 진짜 표, 출처 링크 = 글 주소).
  `paper_desk.analysts` 발언 재료에 '텔레그램 채널'(분석·사실 글, 한 호 최대 `TG_ANALYST_MAX`=8) — 조판 모델(Gemini 4 Neon)이 관련 기사 본문에 근거·인용으로 녹임. 따로 목록 코너는 없음.
  `/api/evidence/cards/{id}/file` 이 텔레그램 그림도 돌려줌(inbox 밖 경로 거절은 그대로).
- **/health**: '📡 telegram.channels (최근 24시간) 수집 · 카드 · 홍보 버림 · 실패' + 채널마다 한 줄 (`tg_channels.health_lines`). `/api/evidence/health` 에 `telegram_channels`(새 필드).
- **채널 관리**: 텔레그램 `/tg_add <@아이디|t.me/링크> [보일 이름]` · `/tg_remove <아이디>` · `/tg_list` (scripts/supervisor_ops.tg_*) — 설정 파일만 고침(.env 는 읽기만).
  API: `GET /api/evidence/tg/channels` · `POST /api/evidence/tg/channels` (channel, name) · `DELETE /api/evidence/tg/channels/{아이디}` · `POST /api/evidence/tg/run` · `GET /api/evidence/tg/status`.
  비공개 초대 링크(`t.me/+…`, joinchat)는 받지 않는다(미리보기가 없음).

새 환경변수 (모두 코드 기본값 — .env 에 안 넣어도 됨): `TELEGRAM_PUBLIC_CHANNELS`(쉼표, 선택) · `TG_COLLECT=1` · `TG_CHART_LANES=vertex,paid` · `TG_CHART_MAX=10` · `TG_CHART_READ=1`.
코드 상수: `MAX_PAGES=3` · `IMG_PER_POST=3` · `IMG_MAX_BYTES=8MB` (tg_channels.py 맨 위).

- 2026-12-10 22:40 병철 지시로 첫 채널 `@globaletfi`(https://t.me/s/globaletfi) 를 `add_channel` 로 넣음 (config/telegram_channels.json).

남은 한계: 목록은 /tg_add 로 넣은 채널만 모음 · 4분류는 규칙이라 애매한 글은 '전달'로 넘어가기 쉬움 · 웹 미리보기를 꺼 둔 채널은 못 읽음 ·
Cloud Run Job 에서 받은 그림은 컨테이너가 꺼지면 사라짐(cloud/media.py 는 data/ 아래 그림만 동기화) · 화면(설정 칸)은 아직 없음(텔레그램 명령·API 만).

## v77 — 넣은 기사·원문 링크 → 아침 신문 (links.drop, 2026-12-10, 병철 텔레그램 요청)
'메타 뮤즈'(밤새 자료를 찾는 에이전트)나 병철이 기사·원문 주소를 넣으면 읽고 정리해 다음 아침 신문에 싣는 통로.
코드 `app/modules/evidence/link_drop.py` · 표 `link_drops` (CREATE TABLE IF NOT EXISTS) · 테스트 `tests/test_link_drop.py`.
- **넣는 길 (모두 같은 함수 `submit`)** — 같은 주소(utm 꼬리·#조각 무시)는 한 번만, 메모(note)를 같이 넣을 수 있음:
  - API `POST /api/evidence/links` `{"urls": [...] | "url": "…" | "text": "주소가 섞인 글", "note": "…", "by": "muse"}` → 바로 뒤에서 읽기 시작
  - MCP `add_paper_links(urls, note, by)` · 텔레그램 `/link <주소…> [메모]` · `/links` 목록
  - 파일: `inbox/paper_links/*.txt|md|url|json` (주소 없는 줄 = 메모) → 처리 뒤 `_done/` 으로 옮김 (지우지 않음)
  - 화면: 금융 ① 아침 신문 위 '📎 넣은 자료 링크' 칸 (넣기 · 최근 20개 상태)
  - 목록 `GET /api/evidence/links?status=queued|done|failed&full=` · 지금 처리 `POST /api/evidence/links/run` · 다시 `POST /api/evidence/links/{id}/retry`
- **읽기**: 노트북이 주소를 열어 본문을 뽑음(reference/reading.fetch_web_text, 돈 안 듦). 못 열면(유료벽·PDF·자바스크립트 전용) 메모가 40자 이상이면 메모만으로 정리(확신도 0.35, 신문에 '메모로 정리' 표시), 아니면 다음 차례에 다시 — 3번(MAX_ATTEMPTS) 실패면 failed.
- **정리**: 무료 LLM (Jev 배차 일 `evidence.link_drop` — Vertex·유료 키·Claude 구독을 쓰지 않음) → 한국어 제목·요약·핵심 주장(최대 6).
  원문 대조: 주장 속 숫자가 원문에 없으면 그 주장을 버리고, 따옴표 인용은 원문에 글자 그대로 있을 때만 남김. LLM 이 모두 막히면 규칙 정리(원문 설명·첫 문단).
- **카드** `source_type='link_drop'` (근거 카드 종류에 새로 넣음 — 옛 DB 는 v75 와 같은 방식으로 표를 다시 만들어 카드 그대로 옮김): 요약 카드 1장 + 주장 카드들. metrics = link·title·site·drop_id·by·kind(summary|point)·speaker·quote. ③·④·⑤ 의 종목 근거에도 자동으로 보임.
- **신문**: 조판 직전 `paper.build` 가 밀린 링크를 처리 → `gather` 가 지난 호 뒤 정리된 링크(최대 15)를 `data.links` 로 → 재료 맨 앞 '[넣은 자료 …]' 구획이 **모든 면**에 들어가 "관련 기사 본문에 반드시 반영 · 매체 이름 밝히기" 지시. `counts.links`.
  그 밖에 IB 수집 `ib_collect.run_all` 여섯째 갈래 `links`(6시간마다 · /news · 게이트 재수집)에서도 처리.
- **실패 격리**: 링크·파일 하나가 실패해도 다음은 계속 — health_log 소스 `links.drop`.
- 신문 시각은 그대로 `MORNING_PAPER_TIME` 코드 기본 **11:00** (finance.md v68 · 테스트로 확인).

새 환경변수 (코드 기본값 — .env 에 안 넣어도 됨): `LINK_DROP=1`(0 이면 처리 쉼, 받기만) · `LINK_DROP_MAX=30`(한 번에 처리할 링크 수).
코드 상수: `MAX_ATTEMPTS=3` · `TEXT_MAX=14000` · `NOTE_MIN_FALLBACK=40` · `POINTS_MAX=6` · `PAPER_MAX=15` (link_drop.py 맨 위).

남은 한계: 로그인·자바스크립트로만 보이는 글과 PDF 는 본문을 못 읽음(메모가 있으면 메모로) · 메타 뮤즈가 노트북 서버에 닿으려면 API(같은 컴퓨터)·MCP·텔레그램·inbox 폴더 중 하나를 써야 함 ·
Cloud Run Job 이 신문을 만드는 날은 그 DB 스냅숏에 든 링크만 실림 · 무료 LLM 이 모두 막히면 요약이 짧음(규칙 정리).

## v78 — 근거 카드 종류 `muse_link` (뮤즈 채널, 2026-12-11)
뮤즈가 남긴 기사의 본문·표·장표를 Gemini 로 판독한 카드 — 자세한 것은 docs/modules/muse.md. 옛 표는 v75 와 같은 방식(_migrate_source_types)으로 데이터 그대로 옮김.
`ib_collect.run_all` 일곱째 갈래 `muse` · `/api/evidence/health` 에 `muse_links` 건수.
