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
