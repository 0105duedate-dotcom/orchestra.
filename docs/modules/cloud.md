# cloud — 클라우드 워커 · GCS DB 동기화 브리지 · 배포 (v62, 2026-12-02)

병철 텔레그램 요청: "로컬 PC 없이도 클라우드(GCP 영구 무료 규격)에서 매일 아침 신문 및 근거 수집이 무인 가동되도록".

## 한 줄 그림
노트북이 켜져 있으면 노트북이, 꺼져 있으면 구글 클라우드의 작은 무료 컴퓨터(VM)가 아침 신문·근거 수집을 돈다.
**한 번에 한 쪽만** 일한다 — 구글 저장소(GCS)에 '열쇠(임대, lease)' 파일을 두고 열쇠를 쥔 쪽만 정기 일을 한다.
열쇠를 넘길 때 DB 전체 사본(스냅숏)을 저장소에 올리고, 받는 쪽이 그 사본으로 자기 DB 를 바꾼다.
→ 두 DB 를 합치는(merge) 일이 없어서 아침 신문·호재악재·근거 카드·돈 장부(google_spend)가 한 줄로 이어진다.

## 역할 — 환경변수 `ORCHESTRA_CLOUD_ROLE`
| 값 | 어디 | 하는 일 |
|---|---|---|
| `local` (기본) | 노트북 | **예전 그대로.** 교대 없음, 저장소 안 씀 |
| `bridge` | 노트북 | 서버가 켜지면 열쇠를 달라고 함 → 워커가 하던 일을 끝내고 사본을 올리면 받아서 이어 일함. 서버가 꺼질 때 사본을 올리고 열쇠를 놓음 |
| `worker` | GCP VM | 노트북이 열쇠를 놓았거나 45분 소식이 없으면 열쇠를 잡고 일함. 노트북이 달라고 하면 넘김 |

문(`app/core/cloud_gate.jobs_allowed()`)을 보는 정기 일: 금융 받기·7시 호재악재·8시 내러티브·사전 정리·9시 아침 신문·21시 리포트 대결(finance scheduler 루프 전체) · IB 근거 수집(ib_collect) · 유튜브 요약(youtube worker). 화면 버튼으로 직접 시키는 일은 문을 보지 않는다.

## 코드
- `app/core/cloud_gate.py` — 역할·문 (다른 모듈 import 없음)
- `app/modules/cloud/storage.py` — `GcsBackend`(GCS JSON API, httpx) · `DirBackend`(폴더, 테스트·USB용). 쓰기에 세대 번호 조건(`ifGenerationMatch`)을 걸어 두 기계가 동시에 열쇠를 잡지 못함(`Conflict`).
  열쇠(토큰): VM 안이면 메타데이터 서버(키 파일 없음) → google-auth(깔려 있으면) → `gcloud auth print-access-token`. 토큰은 메모리에만, 오류 글에 넣지 않음.
- `app/modules/cloud/sync.py` — 스냅숏(SQLite 백업 API → gzip → `db/orchestra.db.gz`) · 되살리기(받기 → `PRAGMA quick_check` → 지금 DB 를 `data/backups/cloud_before_*.db.gz` 로 남김(최근 3개) → 백업 API 로 살아 있는 DB 에 덮어씀 → `init_db()`) · 상태 파일 `data/orchestra_cloud_state.json`(DB 밖 — 되살려도 '몇 번 사본까지 받았나'가 남음) · 무료 몫 장부.
- `app/modules/cloud/bridge.py` — 교대 한 차례(`tick`) · `push_now` · `release(park=)` · `claim` · `status`. 실패는 예외 없이 health_log 소스 `cloud.bridge`.
- `app/modules/cloud/worker.py` — 화면 없는 워커 `python -m app.modules.cloud.worker` (`--once` = 열쇠 한 차례만 보고 끝, 배포 확인용).
- `app/modules/cloud/router.py` — API. main.py 에는 include + lifespan 에 `cloud_bridge.start()/stop()` (local 이면 아무것도 안 함).

### 열쇠 파일 `lease.json`
`{owner: local|worker|'', heartbeat, seq(마지막 사본 번호), want:'local', want_at}`.
- 쥔 쪽: 노트북은 3시간·워커는 1시간마다(DB 가 바뀌었을 때만) 사본을 올리고 seq+1 · 15분마다 살아 있음 표시.
- 워커가 빈 저장소(seq 0)를 보면 일하지 않음 — 보유 종목·설정이 없는 빈 DB 로 신문을 만들지 않게. 노트북이 처음 열쇠를 잡으면 바로 첫 사본을 올림.
- 노트북이 GCS 에 30분 동안 한 번도 닿지 못하면(핫스팟 끊김) 노트북에서 그냥 일한다. 다시 닿았는데 그새 워커가 쥐었으면 노트북 일을 멈추고 돌려받는다 (그 사이 노트북 DB 는 backups 에 남음).

## API
- `GET /api/cloud/status` — 역할 · 열쇠 · 쥐고 있나 · 마지막 올리기/받기 · 무료 몫 사용량 · 도는 일
- `POST /api/cloud/push` — 지금 사본 올리기 (쥔 쪽만)
- `POST /api/cloud/release` — [클라우드에 맡기기] 노트북을 덮기 전에: 사본 올리고 열쇠를 워커에게. 노트북은 다시 잡지 않고 쉼
- `POST /api/cloud/claim` — [다시 노트북이 맡기]
`local` 역할에서 push·release·claim 은 400.

## 새 환경변수 (모두 코드 기본값 — .env 에 안 넣으면 예전 그대로)
| 이름 | 기본 | 뜻 |
|---|---|---|
| `ORCHESTRA_CLOUD_ROLE` | local | local · bridge · worker |
| `CLOUD_BUCKET` | (없음) | GCS 버킷 이름 (`gs://` 생략 가능) · `dir:경로` 면 폴더 |
| `CLOUD_PREFIX` | orchestra/ | 버킷 안 폴더 |
| `CLOUD_TICK_SEC` | 120 | 열쇠 확인 간격 |
| `CLOUD_LEASE_MIN` | 45 | 이만큼 소식 없으면 상대가 이어받음 |
| `CLOUD_HEARTBEAT_MIN` | 15 | 살아 있음 표시 간격 |
| `CLOUD_PUSH_MIN` | 노트북 180 · 워커 60 | 정기 사본 올리기 간격 (핫스팟 데이터 아끼려 노트북은 길게) |
| `CLOUD_DRAIN_MAX_SEC` | 600 | 넘기기 전에 하던 일 끝나기를 기다리는 최대 초 |
| `CLOUD_OFFLINE_OPEN_MIN` | 30 | 노트북이 저장소에 못 닿을 때 그냥 일하기까지 |
| `CLOUD_KEEP_BACKUPS` | 3 | `cloud_before_*` 백업 개수 |
| `CLOUD_MONTH_OPS_A` | 4000 | 한 달 쓰기 횟수가 넘으면 정기 올리기를 6시간에 한 번으로 |
| `CLOUD_MONTH_DOWN_GB` | 20 | 한 달 받은 양 경고선 |
| `CLOUD_WORKER_JOBS` | finance,evidence,youtube | 워커가 켤 일 |
| `CLOUD_WORKER_FRESH` | 0 | 1 이면 빈 저장소에서도 워커가 일함 (보통 쓰지 않음) |

## 돈 — 무료 규격 안에서
- VM: **e2-micro 1대 · us-central1 · 표준 디스크 30GB** (Always Free). 다른 리전·더 큰 기계는 돈이 든다 — `deploy.sh` 가 무료 리전(us-west1·us-central1·us-east1)이 아니면 멈춤.
- GCS: 미국 리전 5GB · 쓰기 5,000회/달 · 읽기 50,000회/달 · 북미→밖 100GB/달 무료. 사본 하나 ≈ DB(지금 약 170MB) gzip → 수십 MB, 덮어쓰기라 하나만 남음(버전 보관 끔).
  셈: 열쇠 확인은 각자 2분마다(읽기 ≈ 2만회/달) · 쓰기는 쥔 쪽 15분 표시 + 1시간 사본 ≈ 3,600회/달. 장부는 상태 파일 `usage`, 넘으면 느려짐.
- Gemini·Vertex: **워커도 같은 DB 의 `google_spend` 장부를 이어 쓴다** (교대라서 장부가 하나) → Vertex 하루 $6·전체 $270·2027-02-28, 유료 키 매달 $10 상한이 두 기계를 합쳐 그대로. 그래도 워커 양식(`worker.env.example`)은 `ENABLE_VERTEX=0` · 유료 키 빈칸으로 시작.

## 배포 (`deploy/gcp/`, 노트북 Git Bash + Google Cloud SDK 로그인 뒤)
1. `deploy/gcp/worker.env.example` 을 `%USERPROFILE%\.orchestra\worker.env` 로 복사해 키를 채운다 (git 폴더 밖 · 이 스크립트들은 노트북 `.env` 를 읽지 않는다).
2. `bash deploy/gcp/deploy.sh <프로젝트ID> <버킷이름>` — 버킷(us-central1, 버전 보관 끔) · 서비스 계정(이 버킷만 objectAdmin, 키 파일 없음) · `git archive HEAD` 코드 묶음 업로드(.env 가 섞이면 멈춤) · e2-micro VM · worker.env 를 VM `/etc/orchestra/worker.env`(600) 로 · `setup_vm.sh`(스왑 2GB · 한국 시각 · python venv · requirements · systemd `orchestra-worker`).
3. 노트북 `.env` 에 `ORCHESTRA_CLOUD_ROLE=bridge` · `CLOUD_BUCKET=<버킷>` 을 넣고 서버를 다시 켠다 → 첫 사본이 올라가고 워커가 대기.
4. 코드를 고친 뒤(커밋 후): `bash deploy/gcp/update_worker.sh <버킷>`.
확인: `gcloud compute ssh orchestra-worker --zone=us-central1-a --command='sudo journalctl -u orchestra-worker -n 50'` · 노트북 `GET /api/cloud/status` · MCP `get_pipeline_health` 의 `cloud.bridge`.

## 테스트
`tests/test_cloud_bridge.py` (네트워크 없음 — 폴더 통로와 `httpx.MockTransport`):
기본 local 은 그대로 · 세대 번호 충돌 · GCS 요청 모양·오류 글에 토큰 없음 · 사본 왕복·백업·깨진 사본 거절 · 노트북→워커→노트북 교대 전체(아침 신문·health_log 가 돌아옴) · 45분 침묵 뒤 이어받기 · 빈 저장소에서 워커 안 일함 · 살아 있음 표시·정기 올리기 · 맡기기/다시 맡기 · 저장소 고장에도 예외 없음 · 오프라인 30분 뒤 노트북 단독 · 루프 3곳이 문을 봄 · API · 배포 파일(무료 규격·비밀값 없음).
같이 고친 것: `tests/mcp_tools_snapshot.json` 에 v61 에서 생긴 MCP 도구 `build_optimize`·`build_corr_premise` 두 줄 (스냅숏 갱신 누락으로 전체 테스트가 실패하던 것).

## 남은 한계
- 열쇠를 넘기는 순간 받는 쪽 DB 는 통째로 바뀐다. 워커가 쥔 동안 노트북에서 직접 쓴 것(화면 버튼·Claude 데스크톱 MCP 메모)은 돌려받을 때 덮이고 `data/backups/cloud_before_*.db.gz` 에만 남는다 → 노트북을 켜면 1~2분(열쇠가 넘어올 때까지) 기다렸다 쓰기. `/api/cloud/status` 의 holding 이 true 면 노트북 차례.
- 노트북이 강제로 꺼지면(업데이트 재시작 제외 — 같은 노트북이 바로 다시 쥠) 마지막 사본(최대 3시간 전) 뒤의 노트북 변경은 워커가 이어받을 때 빠진다 (노트북이 다시 잡을 때 backups 에 남음).
- 워커에는 Claude 구독 엔진이 없다 → 리포트 대결 등 'Claude 먼저' 글은 무료 LLM 통로로 넘어간다. 토스증권이 접속 IP 를 묶어 두었으면 VM 에서 내 계좌·지수 받기가 막힐 수 있다(그때는 지난 값으로 신문). 유튜브는 데이터센터 IP 라 자막·영상 받기가 더 자주 막힐 수 있다(health_log `youtube.waterfall`).
- 레퍼런스 inbox·IB 리포트 inbox 폴더는 노트북에만 있다 (워커에서는 빈 채로 지나감).
- 화면 버튼은 아직 없다 (API 만).

---

# v66 (2026-12-03) — Cloud Run Job 장표 아침 신문 · 텔레그램 배달 · 장표 그림 동기화

병철 텔레그램 요청: "Cloud Run Jobs 기반 클라우드 무인 장표 조간신문 워커, GCS 저장 및 텔레그램 자동 배달, Always Free 배포 스크립트, 로컬 DB 동기화 브리지".

## 한 줄 그림
VM(늘 켜진 작은 컴퓨터) 대신 **아침에 한 번 깨어났다 꺼지는 일꾼(Cloud Run Job)** 도 쓸 수 있다. 평일 08:50(한국)에 구글이 깨움 →
노트북이 꺼져 있으면 열쇠(lease)를 잡고 DB 사본·장표 그림을 받아 → 호재·악재 → 내러티브 → 사전 정리 → **9시 신문** → **HTML 한 장(장표 포함)을 저장소와 텔레그램으로** → 새 DB 사본을 올리고 열쇠를 놓고 꺼짐.
노트북이 켜지면 v62 교대 그대로 그 사본을 받아 이어 간다(= 로컬 DB 동기화). 노트북이 켜져 열쇠를 쥐고 있으면 Job 은 아무것도 안 하고 끝.

## 역할 `ORCHESTRA_CLOUD_ROLE=job`
- 열쇠 주인 이름이 `job` 이라 VM 워커(`worker`)와 겹치지 않는다. 노트북에 양보·빈 저장소면 안 일함 규칙은 워커와 같음 (`bridge._cloud`).
- Job 은 중간에 사본을 올리지 않고(끝날 때 한 번) 차례 사이마다 열쇠를 다시 본다 — 노트북이 돌려 달라고 하면 하던 차례만 끝내고 넘김.

## 코드
- `app/modules/cloud/runjob.py` — `python -m app.modules.cloud.runjob` (`--dry` = 저장소만 확인). 차례 `RUNJOB_STEPS`. 한 차례가 실패해도 다음으로(health_log `cloud.runjob`). 휴장일엔 사전 정리·신문·배달을 쉼. 실행 기록 → 저장소 `runs/latest.json`.
- `app/modules/cloud/delivery.py` — `render_html`(인터넷 없이 열리는 HTML: 1면·시세판·월가·시장 지도(섹터 막대 SVG)·경제·방송가·내 종목·산업·장표·오늘 볼 것·일정 · 직접 그린 장표는 SVG, 검사 통과한 유튜브·공식 기관 그림은 파일을 박아 넣음) ·
  `deliver`(저장소 `papers/<날>.html`·`papers/latest.html` + 텔레그램: 요약 글 → HTML 파일 → 장표 그림 몇 장) · `due`/`maybe`(finance scheduler 가 부름). 같은 날은 한 번만 — 기록 `fin_settings.paper_delivered`(DB 사본에 실려 노트북·워커·Job 이 두 번 안 보냄), 실패는 `paper_delivery_fail`(3번까지 다시). 토큰은 오류 글에서 `***`.
- `app/modules/cloud/media.py` — DB 사본에는 그림 파일이 없어서: 사본을 올릴 때 최근 7일 장표 그림(`data/yt_charts` · `data/macro_imgs`) 중 안 올린 것만 `media/` 에, 받을 때 없는 것만 받음. 목록 `media/index.json`. 실패해도 신문은 그림 없이 나옴(health_log `cloud.media`).
- `bridge.py` 는 사본 올리기·받기 뒤에 `media` 를 부르는 것만 더함. `finance/scheduler.py` 는 신문 뒤 `delivery.maybe()` 한 줄.

## API (모두 새로, 옛 것 그대로)
- `GET /api/cloud/paper.html?day=` — 텔레그램으로 가는 것과 같은 HTML
- `GET /api/cloud/delivery` — 배달 켜짐·텔레그램 키 있음(참/거짓만)·보낸 기록
- `POST /api/cloud/deliver?day=&force=` — [텔레그램으로 보내기] (노트북에서 손으로)
- `GET /api/cloud/runjob` — Job 마지막 실행 기록

## 새 환경변수 (코드 기본값 — .env 에 안 넣으면 예전 그대로)
| 이름 | 기본 | 뜻 |
|---|---|---|
| `PAPER_TELEGRAM` | 클라우드(worker·job) 1 · 노트북 0 | 다 쓴 신문을 텔레그램으로 보낼지 |
| `PAPER_TELEGRAM_CHAT_ID` | (TELEGRAM_CHAT_ID) | 신문만 다른 대화방으로 |
| `PAPER_TG_PHOTOS` | 3 | 같이 보낼 장표 그림 장수 (최대 10) |
| `RUNJOB_STEPS` | indices,candles,news,narrative,briefing,paper,deliver,all | Job 차례 |
| `RUNJOB_MAX_MIN` | 45 | 이 분이 지나면 덜 중요한 일(all·candles)은 건너뜀 |
| `RUNJOB_FORCE` | 0 | 1 이면 휴장일에도 신문 |
| `ORCHESTRA_ENV_FILE` | (없음) | Job 이 읽는 키 파일 경로 (Secret Manager 를 `/secrets/worker.env` 로 붙임) |
| `CLOUD_MEDIA` · `CLOUD_MEDIA_DAYS` | 1 · 7 | 장표 그림 동기화 켜기 · 며칠 치 |

## 배포 `bash deploy/gcp/deploy_runjob.sh <프로젝트ID> <버킷>` (처음·코드 고친 뒤 모두 같은 명령)
1. `$HOME/.orchestra/worker.env` 를 채운다(양식 `worker.env.example` — 이번에 `TELEGRAM_BOT_TOKEN`·`TELEGRAM_CHAT_ID`·`PAPER_TELEGRAM` 칸 추가). git 폴더 안이면 멈춤. 노트북 `.env` 는 읽지 않음.
2. 스크립트가 만드는 것: 버킷(버전 끔 · `papers/` 60일·`media/` 30일 자동 정리) · 비밀 `orchestra-worker-env`(키 파일 한 판, 옛 판은 없앰 — 무료 6판) · 서비스 계정 `orchestra-job`(이 버킷·이 비밀·이 Job 만) ·
   `git archive HEAD` 코드 + `deploy/gcp/runjob/Dockerfile`(가벼운 `requirements-job.txt`) 로 Job `orchestra-paper` · 이미지 최근 2개만 · Cloud Scheduler `orchestra-paper-morning`(평일 08:50 한국).
3. 노트북 `.env` 에 `ORCHESTRA_CLOUD_ROLE=bridge` · `CLOUD_BUCKET=<버킷>` → 서버 다시 켜기 → 첫 사본. 시험: `gcloud run jobs execute orchestra-paper --region=us-central1 --wait`.
VM 워커(v62)와 Job 은 함께 둘 수도, 하나만 둘 수도 있다(둘 다면 열쇠를 쥔 쪽만 일함). 돈을 더 아끼려면 Job 만.

## 돈 — 무료 규격 안에서 (스크립트 안전장치: 무료 리전만 · CPU 1 이하 · 메모리 2Gi 이하 · 한 번 3600초 이하 · 다시 시도 0)
- Cloud Run: 한 달 무료 vCPU 약 50시간·메모리(2GiB 기준) 약 50시간. 하루 한 번 최대 50분 × 평일 22일 ≈ 18시간.
- Cloud Scheduler 무료 3개 중 1개 · Secret Manager 무료 6판 중 1판(하루 1번 읽기) · Artifact Registry 무료 0.5GB(이미지 2개만 남김) · Cloud Build 무료 시간 안(배포할 때만).
- GCS: v62 장부 그대로(쓰기 횟수 `usage`). Job 하루 쓰기 ≈ 열쇠 몇 번 + 사본 1 + 신문 2 + 기록 1 + 새 그림.
- LLM: Job 도 같은 DB 의 `google_spend` 장부를 이어 쓴다 → Vertex 하루 $6·전체 $270·2027-02-28, 유료 키 매달 $10 상한 그대로. 양식은 `ENABLE_VERTEX=0`·유료 키 빈칸.

## 테스트 `tests/test_cloud_runjob.py` (네트워크 없음)
job 역할 · 노트북→Job→노트북 한 바퀴(노트북 DB 를 받아 신문을 만들고 노트북이 다시 받음) · 노트북이 쥐고 있으면 쉼 · 빈 저장소·버킷 없음 · 한 차례 실패·휴장일 · 시간 모자람 · 노트북이 돌려 달라면 넘김 ·
HTML(장표 SVG·그림·사라팔라 없음·기사 없는 날) · 텔레그램 보내기(요약·파일·그림, 저장소, 같은 날 한 번) · 실패 3번·토큰 숨김(오류 글·health_log) · due 규칙(노트북 기본 꺼짐) · 그림 동기화 왕복·경로 탈출 거름 · API · 배포 파일(무료 규격·비밀값 없음).

## 남은 한계
- Job 은 08:50 에 한 번 돈다 — 위폴 아침 생방송 요약을 10:15 까지 기다리는 '추가판'은 없다(노트북·VM 워커는 있음). 유튜브 요약은 Job 에서 돌지 않는다(노트북이 만든 장표 그림을 받아 씀).
- Job 이 도는 동안(최대 50분) 노트북을 켜면 노트북은 Job 이 끝나 열쇠를 놓을 때까지 기다린다(v62 와 같은 규칙).
- 텔레그램 HTML 파일은 휴대폰에서 '브라우저로 열기'로 봐야 장표가 보인다. 저장소의 `papers/` 는 비공개(공개 주소 없음).
- 배포 스크립트는 실제 GCP 에서 돌려 보지 못했다(테스트는 파일 모양만 확인) — 처음 돌릴 때 gcloud 출력 확인 필요.

## v68 (2026-12-04, 병철 텔레그램 요청) — 신문 11시
- Cloud Scheduler `orchestra-paper-morning` 기본을 **매일 11:00 한국 시각**(`0 11 * * *`, `--time-zone=Asia/Seoul`)으로. 주말·휴장일은 runjob 이 사전 정리·신문·배달을 쉰다(호재·악재·지수는 돎).
  매일 깨므로 한 달 최대 약 30회 × 50분 ≈ 25시간 — 무료 50시간 안. 평일만 원하면 `RUNJOB_SCHEDULE="0 11 * * 1-5"` 로 배포.
  **GCP 쪽 시각은 `bash deploy/gcp/deploy_runjob.sh <프로젝트ID> <버킷>` 을 다시 돌려야 바뀐다**(이 저장소 변경만으로는 안 바뀜).
- 배달 `delivery.due`: '11시가 지나면 있는 그대로' → **신문 시각 + 2시간(`late_hour()`, 기본 13시)**. 신문 시각은 `MORNING_PAPER_TIME`(finance.md v68).
- 클라우드 HTML(`render_html`)에 장표 브리핑 · 기사마다 [장표 근거 박스] · '밤 사이 애널리스트 & 금융전문가 의견' 표를 더함. 옛 '말말말'은 클라우드 HTML 에 원래 없었음.
- `worker.env.example` 에 `MORNING_PAPER_TIME=11:00` · `PAPER_MODEL` · `PAPER_FALLBACK_MODEL` 칸(값 없는 양식 — Vertex 는 여전히 `ENABLE_VERTEX=0` 이 기본).
- 위폴 아침 생방송(10:15 까지 기다림)은 이제 신문(11:00) 전에 끝나 Job 판에도 보통 실린다.
