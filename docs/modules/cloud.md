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
