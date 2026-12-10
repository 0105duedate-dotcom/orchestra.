# muse — 뮤즈 채널 (muse.links, v78 · 2026-12-11 병철 텔레그램 요청 Step 32)

뮤즈(Muse)가 "신문에 꼭 넣어 달라"며 기사 링크를 남기는 전용 통로. 기사 본문·표·장표 그림을 읽어 근거 카드로 만들고,
다음 아침 신문의 **관련 기사 본문 안에 장표째(펼친 채) [Muse] 배지와 '장표 해설'을 달아** 싣는다. 따로 목록 코너는 만들지 않는다.
(v77 '넣은 자료'(evidence/link_drop.py)는 글 요약만 하는 무료 통로 — 그대로 둠. 뮤즈 채널은 장표까지 읽는 Gemini 통로.)

코드 `app/modules/muse/links.py`(로직) · `router.py`(API) · 표 `muse_links`, `muse_charts` (CREATE TABLE IF NOT EXISTS — 기존 데이터 그대로) · 테스트 `tests/test_muse_links.py`.

## 넣는 길
- 화면: 금융 ① 아침 신문 위 '🎙 뮤즈 채널' 칸 — 주소 + 한 줄 메모 + [바로 판독] · 상태(⏳대기 · 🔄판독 중 · ✅완료 · ⚠실패) · 뽑은 장표 그림·표 미리보기 · 지우기·다시.
  유료벽이면 '본문·장표 직접 붙이기'에 본문 글과 장표 그림(png·jpg·webp 최대 6장)을 붙이면 그것으로 판독.
- API
  - `POST /api/muse/links` `{"url", "note", "by"(기본 muse), "text"(붙인 본문), "images":[{"data": base64}], "process": true}`
  - `GET /api/muse/links?status=pending|processing|done|failed&limit=&full=` (요약·논리·주장·장표 미리보기 · counts)
  - `POST /api/muse/links/ingest` (대기 링크 지금 판독, `?background=false` 면 끝까지 기다림)
  - `DELETE /api/muse/links/{id}` (링크만 지움 — 이미 만든 근거 카드·그림은 남김)
  - 덤: `POST /api/muse/links/{id}/attach`(유료벽 폴백 붙이기) · `/retry` · `GET /api/muse/charts/{id}/image`
- 텔레그램: `/muse <기사 URL> [메모] [--later]` (기본 바로 판독, --later 면 다음 정기 수집 때) · `/muse_list`
  - `.env` 에 `MUSE_TELEGRAM_CHAT_ID`(선택)를 넣으면 뮤즈의 대화방에서도 `/muse`·`/muse_list`·`/help` **만** 받는다.
    `/code`·`/news` 같은 시스템 제어는 기존 `TELEGRAM_CHAT_ID`(병철)만. 뮤즈가 링크를 남기면 병철에게도 한 줄 알림.

## 처리 (링크 하나씩 따로 — 하나가 실패해도 다음 링크·신문은 계속)
1. 읽기(돈 안 듦): 본문 글 · 본문 속 HTML `<table>` · 차트처럼 보이는 그림(로고·광고·아이콘·작은 그림·가로 띠 배너·svg·gif 는 이름·크기로 거름, 최대 4장) → `data/muse_charts/`.
2. 판독: Gemini 멀티모달 — `MUSE_LANES` 기본 `vertex,paid`.
   Vertex(ENABLE_VERTEX · 하루 $6 · 전체 $270 · 2027-02-28 장부 그대로) → 유료 키(`google_spend.allow('yt_paid')` 먼저, 매달 $10). max_output_tokens 8192.
   둘 다 막히면 무료 LLM 요약(link_drop.digest) + HTML 표는 그대로 장표로 → 그래도 신문엔 실림.
   주장은 원문 대조(숫자가 원문에 없으면 버림).
3. 카드 `source_type='muse_link'`: 요약 카드(= `evidence_card_id`) + 주장 카드 + 장표 카드
   (metrics: `chart_table {title, headers, rows, source}` · `image_path` · `note`(장표 해설 2~3줄) · `curated=True`).
   뮤즈가 직접 고른 자료라 텔레그램 채널의 [홍보] 자동 폐기를 거치지 않는다.
4. 실패(접속 실패·유료벽·본문 없음): `status='failed'` + `error_message` + health_log(소스 `muse.links`) + retry_queue(지수 백오프, 5번이면 dead).
   30분 넘게 '판독 중'에 멈춘 것(서버 꺼짐)은 다음 차례에 대기로 되돌림.

## 어디서 도나
- 아침 신문 조판 직전(`paper.build` — /news · 로컬 스케줄러 · 게이트 재수집 모두 이 길) · IB 수집 `ib_collect.run_all` 일곱째 갈래 `muse`(6시간마다).
- 클라우드 Cloud Run Job: `RUNJOB_STEPS` 기본에 `muse`(telegram 다음, paper 앞). 장표 그림은 `cloud/media.py` 가 `muse_charts` 표를 보고 GCS `media/muse_charts/` 로 오르내림.
  (요청서의 scripts/morning_autopilot.py · cloud/morning_newspaper_job.py 는 이 저장소에 없음 — 같은 일을 하는 paper.build · cloud/runjob.py 에 넣음)

## 신문·게이트
- 수집 완료 게이트(`paper_gate`): `muse_link` 카드를 근거 카드 수와 장표·IB 카드 수 둘 다에 셈. 최근 24시간(월요일 72시간) 안에 **등록된** 링크의 카드는 수집 시각이 창 밖이어도 신선한 것으로 셈(`fresh_card_ids`).
- `paper_desk.chart_cards`: 뮤즈 장표가 맨 앞(최대 `MUSE_MAX`=8). `place_boxes`: 자리가 차 있어도 관련 기사(종목 → 거시 → 월가 → 1면)에 하나 더 넣어 '남은 장표' 코너로 밀리지 않게.
- 조판 재료 '[뮤즈 자료 …]' 구획: "따로 코너로 쓰지 말고 관련 기사 본문에 녹이고, 장표 id 는 그 기사 boxes 에" 지시.
- 화면(fin_paper.js): 본문 장표 제목 옆·장표 해설 옆에 보라색 [Muse] 배지. 해설은 Neon 이 쓴 것, 못 받으면 판독 때 받은 2~3줄.
- `/health`(텔레그램)와 `GET /api/evidence/health` 의 `muse_links`: 대기·판독 중·완료·실패 건수.

## 새 환경변수 (모두 코드 기본값 — .env 에 안 넣어도 됨)
`MUSE_LINKS=1`(0 이면 판독 쉼, 받기만) · `MUSE_READ=1`(0 이면 Gemini 판독 대신 무료 요약) · `MUSE_LANES=vertex,paid`(free 도 가능) ·
`MUSE_MAX=20`(한 번에 판독할 링크 수) · `MUSE_TELEGRAM_CHAT_ID`(비어 있으면 뮤즈 대화방 없음).

## 남은 한계
- 자바스크립트로만 그려지는 차트·로그인 뒤 기사는 못 읽음 → 화면에서 본문·그림을 붙여 넣어야 함.
- 그림이 장표인지는 이름·크기 규칙 + Gemini 의 `is_chart` 판단이라 가끔 사진이 섞이거나 장표를 놓칠 수 있음.
- 클라우드에서 판독하려면 그 DB 스냅숏에 링크가 들어 있어야 함(노트북에서 남긴 직후 스냅숏이 오르기 전이면 다음 차례).
