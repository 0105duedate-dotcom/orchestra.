# 협업 프로토콜 — Claude(구현) · Gemini(검수) · 병철(결정)

v59 Step 4 (2026-12-01). 금융 근거 파이프라인을 셋이 나눠 맡는 규칙. 감독 코드는 `scripts/auto_supervisor.py`, 단계 목록은 `scripts/build_tasks.json`.

## 1. 누가 무엇을 하나

| 누구 | 하는 일 | 하지 않는 일 |
|---|---|---|
| **Claude** (Worker — 로컬 `claude -p`, 구독 로그인) | build_tasks.json 의 단계를 코드로 구현 · tests/ 에 pytest 추가 · docs/modules/*.md 에 기록 | 커밋·push · 파일 삭제 · .env 읽기/고치기 · 결정(kind=결정) 기록 · apply_update |
| **Gemini** (Supervisor — Vertex AI, 안 되면 `gemini -p` CLI) | 변경(diff)·테스트 결과·안전 점검을 읽고 PASS / REVISE / NEED_USER 판정 · 수정 지시 쓰기 | 코드 고치기 · 결정 · 돈 쓰는 설정 바꾸기 |
| **병철** (사람) | 텔레그램으로 시작·멈춤·승인 · 막힌 질문에 답 · 투자·채택 결정은 화면 버튼으로 | — |

- **결정은 병철만.** 근거 카드·IB 의견·Gemini 판정은 모두 *자료*일 뿐 "사라·팔라"가 아니다. MCP 에는 결정 도구(문제 채택 등)를 만들지 않는다.
- Claude 와 Gemini 는 **같은 MCP 서버**(`app/mcp_server.py`, 이름 `orchestra-memory`)를 쓴다 → 같은 데이터를 보고 같은 말로 이야기한다.

## 2. 감독 흐름 (단계 하나)

```
병철 /resume
  → Claude 가 단계 구현 (한도에 걸리면 WAITING_RATE_LIMIT — 풀리면 같은 단계부터 자동 재개)
  → 자동 안전 점검 + 테스트 (pytest -q tests · compileall · import app.main)
  → Gemini 판정
       PASS      → 로컬 git 커밋 (push 없음) → 텔레그램 요약 → 다음 단계
       REVISE    → 수정 지시를 붙여 Claude 다시 (단계당 3번까지, 넘으면 NEED_USER)
       NEED_USER → 텔레그램으로 질문 → WAITING_FOR_USER (병철 답을 기다림)
```

- 상태는 `scripts/build_state.json` 에 매번 저장 → 컴퓨터를 껐다 켜도 이어서 한다.
- Claude 실행이 3번 연속 실패하면 멈추고 병철에게 묻는다.
- 기록: `logs/supervisor.log`. 점검만: `scripts\run_supervisor.bat check` (CLI·Vertex 점검 + 텔레그램 ping).

자동 안전 점검 (하나라도 실패하면 Gemini 가 REVISE):
- `.env` 가 그대로인가 (파일 지문 비교)
- 돈 상한 기본값이 코드에 그대로인가 (아래 4절)
- `ENABLE_VERTEX` 스위치 · `VERTEX_MODELS` 순서
- git 이 추적하는 파일이 지워지지 않았나
- Worker 가 직접 커밋하지 않았나
- (v73) 원격 ref 가 그대로인가 — 작업자 실행 전후 `git for-each-ref refs/remotes` 비교, 바뀌면 push 흔적으로 보고 NEED_USER

### 2-1. 이중 작업자 — Claude 우선, 한도면 Gemini CLI 가 이어받음 (v73, 2026-12-10)

```
auto(기본): Claude 실행
  ├ 인증 만료(OAuth session expired · /login · 401) → WAITING_FOR_USER "재로그인 필요" (Gemini 로 넘기지 않음)
  ├ 사용량 한도(usage/rate limit · 429 · try again · reset …)
  │    → build_state.json claude_cooldown_until = 메시지의 해제 시각 (없으면 지금 + 60분)
  │    → 텔레그램 "⚡️ 클로드 사용량 한도 도달 → Gemini CLI로 작업자를 자동 전환해 계속 진행합니다."
  │    → 같은 프롬프트 + git status · git diff --stat(이번 단계 시작 이후)를 `gemini --yolo -p` 에 넘겨 이어서 구현·테스트
  │         └ Gemini CLI 도 한도/실패 → 그때만 WAITING_RATE_LIMIT (15분마다 다시 떠봄)
  └ 쿨다운이 끝나기 전 다음 단계·재작업도 Gemini CLI. 끝나면 다시 Claude 가 1순위 (텔레그램 🔋 알림)
```

- Gemini CLI 가 한 단계도 **같은** 자동 안전 점검(.env 지문·삭제·직접 커밋·원격 ref)·전체 테스트·Gemini 검수(Vertex 3.1 Pro 우선)를 통과해야 로컬 커밋된다 (커밋 제목 끝에 `(Gemini CLI 작업)`).
- Gemini CLI 프롬프트 맨 위에 금지 사항(.env · git push/commit/reset… · 파일 삭제)을 적고, 실행 환경에서 텔레그램 토큰·`GEMINI_PAID_API_KEY` 같은 유료 키는 빼고 넘긴다. Gemini CLI 는 구독/무료 로그인으로 돌아 google_spend 장부에 들어가지 않는다.
- 한도 대기 중 다시 떠볼 때: 쿨다운 중이면 Gemini CLI 만 가볍게(pong), 쿨다운이 끝났으면 Claude 먼저.
- 새 설정(코드 기본값, `.env` 에 넣지 않아도 됨): `SUPERVISOR_CLAUDE_COOLDOWN_MIN`(해제 시각을 모를 때 쿨다운 분, 기본 60) · `SUPERVISOR_GEMINI_WORKER_ARGS`(Gemini CLI 실행 옵션, 기본 `--yolo` = 묻지 않고 파일 수정·명령 실행).
- build_state.json 새 칸: `worker_mode`(auto·claude·gemini) · `active_worker` · `claude_cooldown_until`.
- 테스트: `tests/test_supervisor_failover.py` (가짜 작업자 — 한도 → Gemini 전환, 둘 다 한도 → 대기, 쿨다운 끝 → Claude 복귀, 인증 만료 → 재로그인, push 흔적 → 커밋 안 함).

## 3. 텔레그램 명령

`.env` 의 `TELEGRAM_CHAT_ID` 에서 온 글만 받는다 (외부 서버·웹훅 없이 Long-Polling).

| 명령 | 뜻 |
|---|---|
| `/status` | 지금 상태 · 몇 단계 · 재작업 횟수 · (v73) 작업자(Claude / Gemini CLI)·모드·클로드 쿨다운 남은 시간 · 구글 지출(오늘/누적/상한) |
| `/worker auto\|claude\|gemini` | (v73) 작업자 고르기 — auto(기본, Claude 우선·한도면 Gemini CLI 자동 인계) · claude(Claude 만, 한도면 예전처럼 기다림) · gemini(Gemini CLI 만). 인자 없이 보내면 지금 설정 |
| `/pause` | 일시 정지 (돌고 있는 일은 끝까지 마치고 멈춤) |
| `/resume` | 재개 (처음엔 Step 1 부터) · 대기 중이면 같은 단계를 다시 · 한도 대기면 바로 다시 떠봄 |
| `/approve` | 기다리던 사안을 승인 → 지금 변경을 커밋하고 다음 단계 |
| `/skip` | 이번 단계 건너뛰기 |
| `/help` · `ping` | 도움말 · 연결 확인 (pong) |
| 그 밖의 글 (빌드 중) | 병철 지시 — 이번 단계 Claude 실행의 **최우선 지시**로 붙는다 |

### 3-1. 운영 모드 (v60, 2026-12-01) — build_tasks.json 이 모두 끝난(DONE) 뒤

즉시 실행 명령 (scripts/supervisor_ops.py, 빌드 중에도 쓸 수 있음). 무거운 일은 웹 서버(127.0.0.1:8000) 안에서 돈다.

| 명령 | 하는 일 |
|---|---|
| `/news` | 알림 → IB 수집(`POST /api/evidence/ib/run`, 근거 카드) → 아침 신문 다시 만들기(`POST /api/finance/paper/run?force=true`) → 1면 머리기사·요약·수집/실패 건수 회신. 화면 금융 ① 아침 신문에 바로 보임 |
| `/ask <질문>` | Gemini(Vertex 3.1 Pro → 3 → 2.5, 불가 시 `gemini -p`)가 최근 신문·근거 카드·헬스 로그를 보고 답 |
| `/ingest` | `inbox/ib_reports` 의 PDF·장표만 판독(`POST /api/evidence/ib/inbox`) → 근거 카드 · 추출한 주장 회신 |
| `/health` | 소스별 성공·실패·폐기 · 재시도 큐 · 최근 실패 · 카드 수 · inbox 대기 · 오늘 구글 지출 |
| `/ticker <티커>` | 그 종목 근거 카드(입장·출처·날짜·주장) |
| `/ackman <티커>` | (v65) 에크먼 렌즈 — `POST /api/ackman/analyze/{티커}?wait=true` → 퍼싱 8대 원칙 Pass/Watch/Fail · Long/Pass/Short · 촉매 · 과거 사례 대조 · 킬 스위치. 24시간 안이면 저장된 결과. 자연어 '에크먼 + 티커 + 분석'도 바로 이것 |
| `/ackman_add <URL 또는 글>` | (v65) 유튜브 주소(대기열 → 워터폴 판독) · 기사 주소(본문 → 추출) · 복사한 X 스레드 글 → 에크먼 코퍼스 |
| `/ingest_ackman` | (v65) `inbox/ackman` 의 주주서한·발표 덱 PDF 판독 → 코퍼스, 원본은 `inbox/ackman/processed` 로 |
| `/tg_add <채널아이디 또는 t.me/링크>` · `/tg_remove <채널아이디>` · `/tg_list` | (v75) 공개 금융 텔레그램 수집 채널 관리 — `config/telegram_channels.json` (docs/modules/evidence.md v75) |
| `/code <할 일>` | (v66.1) 의도 분류 없이 바로 코드 작업 — build_tasks.json 에 `adhoc` 단계로 붙여 Claude 구현 → Gemini 검수. v66.2: 빌드 중이어도 지시로 섞지 않고 맨 뒤 새 단계로 줄 세움(지금 단계 다음 차례) |
| `/queue` | (v67) 작업 큐 — 지나간 단계 수 · 지금 단계(Step 번호·상태 RUNNING/WAITING_RATE_LIMIT/WAITING_FOR_USER/PAUSED·재작업·연속 실패·경과 시간·내용 앞부분) · 남은 대기 단계 전부(순번·제목). 짧은 글 '작업 목록' · '대기열 보여줘' 도 같음(고쳐·추가 같은 말이 섞이면 코드 작업으로 둠). `/status` 끝에도 같은 큐가 붙음 |
| `/cancel <Step번호>` | (v67) 대기 중인 단계만 build_tasks.json 에서 뺌 — 이미 끝난 단계·지금 도는 단계는 🔒 거절. 뒤 단계 번호가 하나씩 당겨짐 |
| 일반 글 (DONE) | (v66.1) 먼저 **코드 작업 우선 규칙**(`code_priority`): 개발 지시 낱말(버그·고쳐·구현·DOM·폴링·아코디언·드롭다운·.py 등, 또는 '화면/버튼/메뉴…' + '추가/수정/개선…')이 있거나 100자 이상의 긴 지시면 에크먼·티커·Gemini 분류보다 먼저 CODE_TASK. 단 '고칠 수 있니?' 처럼 묻기만 하거나, 개발 낱말 없이 물음으로 끝나는 긴 글은 질문으로 둔다. 그다음 Gemini(3.8 Flash 우선, 안 되면 낱말 규칙)가 의도 분류 RUN_NEWS · INGEST_IB · QUERY_TICKER · ASK_GEMINI · CHECK_HEALTH · CODE_TASK → 앞의 다섯은 바로 실행, **CODE_TASK 만** build_tasks.json 에 `adhoc` 단계로 붙여 Claude 구현 → Gemini 검수 → 로컬 커밋(push 없음) → app/·config/ 를 바꿨으면 웹 서버만 다시 켬 |

- 감독 코드(auto_supervisor.py · supervisor_ops.py)가 바뀌면 쉬는 틈에 스스로 다시 켠다 (상태는 build_state.json 에서 이어감).
- v65: DONE 상태에서 build_tasks.json 에 단계가 새로 붙으면 감독이 알아서 이어 간다 (`base_head` = 그때 HEAD).
  단계에 `"prebuilt": {"base", "paths", "report"}` 가 있으면 첫 시도는 Claude 를 다시 부르지 않고 base 이후 그 파일들의 diff 를 Gemini 가 검수
  (대화창의 Claude 세션이 이미 구현·커밋한 묶음). REVISE 면 그때부터 보통처럼 Claude 가 고침. `"restart_on_done": true` 단계가 통과하면 웹 서버를 다시 켬.
- v66.1: 티커 찾기(`find_tickers`)는 개발·웹 약어(DOM · API · CSS · HTML · JS · HTTP · SQL · UI · UX · GPU …, `DEV_STOPWORDS`)를 티커로 보지 않는다 (RSS · MCP · LLM · JSON · URL · PDF 포함).
- v66.2: '버그 · 수정 · 개선 · 추가해 · 고쳐 · 메뉴' 중 하나만 있어도(명사 짝 없이) `code_priority` 가 코드 작업으로 먼저 분류 — 종목 조회·에크먼·Gemini 분류보다 앞. '고칠 수 있니?' 처럼 100자 미만 물음은 질문으로 둔다.
- v67 큐 브리핑: 코드 작업(/code · 자연어 CODE_TASK)을 build_tasks.json 에 붙이면 바로 '📋 작업 큐 접수 완료' — ▶️ 지금 단계(없으면 '즉시 실행 시작') + ⏳ 대기 목록(방금 받은 것 🆕)을 회신.
  단계가 통과(PASS)·승인·건너뛰기로 넘어가면 '⏭️ 다음 대기 작업 시작: [Step M/전체] 제목 (남은 대기 K건)' 한 줄을 붙임.
  경과 시간은 build_state.json 의 `started_step` · `step_started`(그 단계를 처음 시작한 시각, 재작업·재시도 동안은 이어서 잼). 새 환경변수 없음.
- `scripts/supervisor_announce.txt` 가 있으면 켤 때 그 글을 한 번 보내고 지운다.

## 4. 돈 안전장치 (바꾸지 않는다)

| 무엇 | 상한 | 어디서 |
|---|---|---|
| Vertex AI (90일 크레딧) | 스위치 `ENABLE_VERTEX` 가 켜져야만 · 하루 $6 · 전체 $270 · 2027-02-28 자동 종료 | `app/core/google_spend.py` · `app/modules/chat/vertex.py` |
| Gemini 유료 키 `GEMINI_PAID_API_KEY` | 매달 $10 | `app/core/google_spend.py` (`yt_paid`) |
| Vertex 모델 순서 | 3.1 Pro Preview → 3 Pro Preview → 2.5 Pro (`VERTEX_MODELS`) | `.env` |

- 돈이 드는 새 호출은 **반드시** `google_spend.allow()` 로 먼저 묻고, 끝나면 `google_spend.add()` 로 적는다.
- 상한을 바꾸는 MCP 도구·화면 버튼은 만들지 않는다. 바꾸려면 병철이 `.env` 를 직접 고친다.
- 지금 얼마 썼나: MCP `google_spend_status` · 텔레그램 `/status`. 실제 청구는 Google Cloud 콘솔이 정답(장부는 토큰×단가 어림).

## 5. 금지 사항

- **.env** 읽기·고치기 금지 (Worker 의 도구 허용 목록에서 막아 둠). 새 설정은 코드 기본값 + `docs/modules/<모듈>.md` 에 적는다.
- **git push** 금지 (감독도 하지 않음 — 커밋은 로컬만). Worker 는 git commit·reset·checkout·clean·rm·restore 도 금지.
- **파일 삭제** 금지 (rm·del·Remove-Item 막음). 옛 코드·화면도 지우지 않고 숨긴다. inbox 원본은 `_done` 으로 옮길 뿐.
- 비밀값(키·토큰)은 코드·로그·health_log·화면·문서에 넣지 않는다.
- 결정(kind=결정)을 자동 코드나 AI 가 병철 이름으로 기록하지 않는다.
- `apply_update`(서버·앱 다시 켜기)는 무인 Worker 가 부르지 않는다.
- 스키마는 `CREATE TABLE IF NOT EXISTS` · `ALTER TABLE ... ADD COLUMN` 으로만 바꾼다(기존 데이터 보존).
- 테스트는 네트워크·유료 API 없이(가짜 응답·임시 DB) 돈다.

## 6. 공용 MCP 도구 — 근거 파이프라인

Claude 데스크톱 앱은 이미 `orchestra-memory` 를 쓴다. Gemini CLI 에서도 쓰려면 `docs/gemini_settings.example.json` 의
`mcpServers` 부분을 `%USERPROFILE%\.gemini\settings.json` 에 붙여 넣는다 (비밀값은 넣지 않음 — 서버가 시작할 때 `C:\orchestra\.env` 를 스스로 읽는다).
예시는 `apply_update`·`record_my_decision` 을 Gemini 쪽에서 빼 두었고(`excludeTools`), `trust: false` 라 도구를 쓸 때마다 확인을 받는다.

| 도구 | 하는 일 | 돈 |
|---|---|---|
| `get_pipeline_health(hours=24, detail=False)` | 수집기별 성공·경고·실패·폐기 개수, 최근 오류(요약 5건/자세히 20건), 다시 돌릴 일 줄(pending·done·dead), 카드 수, inbox 에 남은 파일 | 없음 |
| `get_evidence_by_ticker(ticker, limit=20, detail=False)` | 그 종목의 근거 카드(새것부터) + 입장(bull/bear…)별 개수. 요약은 주장 200자·출처·날짜, detail 이면 숫자·원문 발췌까지 | 없음 |
| `ingest_ib_inbox()` | `inbox\ib_reports` 의 PDF·그림을 지금 읽어 카드로. 파일 하나가 실패해도 계속 | 통로가 `IB_INBOX_LANES` 에 따라 Vertex 를 쓸 수 있음 → 스위치·google_spend 상한을 거침 |
| `retry_failed_jobs(limit=10)` | 실패해서 줄 선 일 중 차례가 된 것을 limit 개까지 다시 돌림 (또 실패하면 1분→2분→4분… 뒤로, 5번이면 포기 dead) | inbox 파일이면 위와 같음 |

- 결과는 `_compact_convert` 규칙(들여쓰기·null 없는 한 덩어리 JSON)이고 기본은 요약, 자세히는 `detail`/`limit`.
- IB 수집이 이미 돌고 있으면 `ingest_ib_inbox`·`retry_failed_jobs` 는 기다리지 않고 `{"busy": true}` 로 바로 돌아온다.
- 도구가 통째로 실패하면 health_log 에 `mcp.<도구 이름>` 소스로 error 를 남긴다.

권장 순서 (Gemini 검수·Claude 점검 공통): `get_pipeline_health` 로 상태 → 실패가 쌓였으면 `retry_failed_jobs` → inbox 에 파일이 남았으면 `ingest_ib_inbox` → 종목을 볼 때 `get_evidence_by_ticker`.
