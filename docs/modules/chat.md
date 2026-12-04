# AI 대화창(chat) — Claude 엔진·여러 회사 모델·Jev 자동 고르기
(CLAUDE.md 에서 옮긴 세부 — 2026-10-14 토큰 절약. 이 모듈의 세부를 바꾸면 여기에 적는다)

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

- 토큰 절약(2026-10-14, 병철 요청 '토큰 사용 효율 최적화'):
  ① 세션 갈아타기 engine.maybe_new_session(dispatch.send·start_failover 에서 claude_text 직전): 직전 Claude 답과 세부 모델이 다르거나(캐시가 모델마다 따로)
     세션 누계 ≥ SESSION_COST_MAX($3, .env ORCHESTRA_SESSION_COST_MAX) 또는 세션 안 답 ≥ SESSION_RUNS_MAX(10) 이면 session_id 를 비우고 시스템 한 줄.
     앞 대화는 claude_text 가 병철 말·Claude 답(각 2,500자, 합 12,000자)으로 넘김. 예전 thread 2 는 세션 누계 $22.8 까지 이어 말하고 있었음.
  ② chat_runs.result: cost_usd = 이번 실행 몫(예전엔 세션 누계였음), cost_session = 누계, session_id, tokens_in(입력+캐시)·tokens_cached·tokens_out. 화면 실행 줄에 '읽음 Nk(캐시 %) · 씀 Nk'.
  ③ autoroute effort_cap(기본 high): 자동 고르기는 노력 'max' 를 쓰지 않음(병철이 모델을 콕 집은 requested 는 예외). config router.effort_cap 으로 바꿈.
- v41.5(2026-10-29 병철 '로그인이 필요합니다 … 해결해봐'): 실제 오류 = 'Failed to authenticate: OAuth session expired and could not be refreshed'(실행 #39·#40, 그 전 #37·#38 은 initialize 시간 초과).
  엔진이 노트북 Claude Code(%USERPROFILE%\.local\bin\claude.exe)와 ~/.claude/.credentials.json 을 같이 써서, 한쪽이 열쇠를 새로 받으면 다른 쪽 refresh 열쇠가 무효가 되는 일이 생김.
  → tools\claude_token.bat(claude setup-token, 1년 열쇠) + tools\save_claude_token.py(.env CLAUDE_CODE_OAUTH_TOKEN 에 넣음, 화면에 안 보임).
  engine.oauth_token() 이 .env 를 매번 읽어 _env 에 CLAUDE_CODE_OAUTH_TOKEN 으로 넘김(서버 다시 켤 필요 없음). 없으면 예전처럼 공유 로그인.
  friendly_error: 전용 열쇠가 있으면 '열쇠 만료 → claude_token.bat 다시', 없으면 claude_token.bat 권함(+원래 오류 문구). status 에 own_token.
- v46(2026-11-12 병철 'Jev 가 모델을 제대로 고르지 못한다'): 기록(병철 말 meta.route 34건)을 보니 Jev 점수 자체보다 점수를 쓰는 규칙에 구멍이 셋.
  ① 최신 정보: tools 질문이 '저장된 자료'만 물어, 최근 사건·시세 질문(#444 앤트로픽 오피스 → MS 해자)이 '안 봄(바로 답)'으로 가 Claude 가 검색 없이 기억으로 답함.
     → Jev 질문 fresh(noul). fresh ≥ fresh_min(0.5) 이면 route.db.web=True·need=True.
  ② 잇는 말: '다시 시도해봐'·'진행해'·'3' 을 그 말만 보고 매겨 같은 일인데 Opus → Haiku 로 내려감(#413 → #426).
     → Jev 질문 follow(noul) + state.previous_request(autoroute._prev).
  ③ 모델 흔들림: 반올림 경계(1.5·2.5) 근처에서 말마다 모델이 바뀌고, 바뀔 때마다 engine.maybe_new_session 이 세션을 새로 시작.
     → 한 칸 내려가는 점수가 경계에서 sticky_margin(0.3) 안쪽이고 앞 말이 sticky_minutes(30) 안이면 앞 칸 유지. 올라가는 쪽은 막지 않음. 잇는 말에는 쓰지 않음.
  문턱은 config router 에 같은 이름으로 적으면 바뀜(기본은 autoroute.DEFAULT).
- v46.1(2026-11-12 병철 '이어받더라도 단순히 같은 모델로 하면 안 되지 · 검색이 필요하면 검색 모델과 설명 모델을 분리'):
  ② 다시: 잇는 말(follow ≥ follow_min 0.6 — 실제 Jev: '다시 시도해봐'·'진행해' 0.98, '고마워' 0.39, 앞 말이 follow_hours 24 안)이면 앞 모델을 베끼지 않고 Jev 를 한 번 더 부름 —
     request = '앞 부탁 + 이번 말'(지금 실제로 할 일을 매기라는 머리말) 로 수준·노력·자료·fresh 를 전부 새로 받음. route.followed, 이유 줄 '앞 부탁과 묶어 다시 매김'.
     두 번째 Jev 를 못 부르면 이번 말만 본 답 그대로.
  검색 담당 / 설명 모델 나누기: web 이고 router.split_search(기본 True)·코드 수정 아님(code < 0.6)이면 route.search = {model, label}(router.search_target, 기본 claude:haiku).
     칸(target)은 수준대로 둠 — 기초 칸이면 무료 모델이 설명(v46 의 '무료 → Claude 로 올리기'는 없앰).
     dispatch.send → start_search: engine.start_claude(stage='search', then=…) — 대화 세션과 따로 도는 한 번짜리(resume 없음·thread.session_id 안 건드림),
       지시문 engine.search_system(사실·날짜·출처만, 해석 금지), 도구는 WebSearch·WebFetch 만(_pol 이 나머지 거절, SDK tools·allowed_tools), CLAUDE.md·MCP 안 읽음, 노력 low, max_turns 15.
       chat_runs.result.stage='search' (engine.is_search_run — session_stats·_last_claude_turn 에서 뺌).
     끝나면 engine._then → dispatch.after_search: search_block(검색 정리 ≤ 8,000자 + '이 자료로 답하라')을 병철 말 뒤에 붙여
       route.key 가 Claude 면 start_claude(분야 압축본이 있으면 앞에), 다른 모델이면 ai_engine.start(extra=…)(분야 압축본이 없으면 light_prompt·도구 없음).
       검색 실행은 설명 모델을 시작한 뒤에 끝냄(화면이 중간에 '끝'으로 보지 않게). 자료를 못 가져오면 예전처럼 Claude 가 db_preamble 의 'WebSearch 먼저' 표시와 함께 직접.
     막혀서 바꿔 물을 때(start_failover)도 search_block 을 같이 넘김. 병철이 [멈춤]을 누르면 설명으로 넘어가지 않음.
     화면: 한 차례에 실행이 둘(검색 정리 칸 · 설명 칸)로 나란히 보이고, 시작할 때 system 줄 '검색과 설명을 나눕니다'.
- v50(2026-11-15 병철 '엔비디아 API 만 했고 … 클로드랑 똑같이 UI'): ① 화면을 claude.ai 모양으로(자세히는 docs/modules/ui.md v50). 요소 id 는 그대로라 chat.js 의 동작은 같음 —
     바뀐 것: 보내기/멈추기 단추를 글자 대신 숨김·보임, 빈 대화 = cl-main.empty, 모델 칩은 입력 상자의 [모델 ▾] 펼침 안 목록(✓ 표시, 한 모델이면 고르면 닫힘),
     답 아래 복사(data-copy), [새 대화]는 첫 말을 보낼 때 대화 생성, Enter 보내기, openMgr = 설정 창.
  ② NVIDIA NIM 을 대화창 통로로(config ai_providers.json providers.nvidia, .env NVIDIA_API_KEY): 목록 /models(키 필요 — catalog_auth)에 도구 지원·가격이 없어
     models._tools_guess 가 tools_match 정규식(kimi-k2·deepseek-v3·qwen3·gpt-oss·llama-3.3-70b 등, avoid 는 뺌)으로 도구 모델을 짐작, free=true 면 가격 0.
     models.seed_provider: 키가 생기면 한 번만(ai_seeded.json 'ai_models:nvidia') seed 순서로 seed_n(4)개를 '내 모델'에. 이름표 = ai:<회사>/<모델>(OpenRouter 로 같은 모델을 쓰면 같은 이름표).
     설정 창 '모델 찾기'에 통로 고르기(ch-cat-prov). 자동(Jev) 고르기 칸 표는 그대로(무료 칸은 OpenRouter ':free' — NVIDIA 는 병철이 직접 고를 때만).
     엔진(ai_engine·providers.stream)은 통로를 가리지 않아 고치지 않음. 짐작이 틀린 모델은 도구를 부를 때 404/400 → 기존 막힘 처리(쉬게·다른 모델로).
  ③ 실제 시험(2026-11-15, 질문 'list_problems 로 후보 몇 개'): NVIDIA 통로로 도구를 불러 맞게 답함 = Nemotron 3 Ultra(7초) · GLM 5.3 Flash(38초) · Mistral Large 4(35초).
     Kimi K2.6 = 404(도구 받는 곳 없음 → probe bad, 꺼 둠) · DeepSeek V4.1 Flash = 도구를 부른 뒤 답이 멈춤(꺼 둠). 내 모델에는 켜진 셋만.
     처음 짐작 규칙이 실제 이름(deepseek-v4.1·glm-5.3·mistral-large-4·nemotron-3-ultra)과 달라 tools_match·seed 를 고침.
- v51 Jev 배차(2026-11-15 병철 '쓸 수 있는 모든 모델 Jev 가 사용할 수 있게 · 다른 모든 기능에 가용한 LLM 들 전부 JEV 가 선별해서 접근 · 적합하게 조정'):
  app/modules/chat/conductor.py — 모든 LLM 일의 길목. config ai_providers.json "conductor"(enabled·chat·ttl_min 180·reject_min 30·bands·tasks·profiles).
  ① 명단: text_pool(일) = 구독 Claude(그 일의 tasks.claude 가 true 일 때만 — 기본은 리포트 대결만) · textllm._order() 통로마다 candidates 2개(쉬는 모델 빼고, groq 는 6,000자 넘는 글 빼고) · Gemini.
     chat_pool(allow) = Claude Haiku/Sonnet/Opus · 내 모델(도구 지원, 키 있음, 무료 — 유료는 allow 에 paid 가 있어야) · OpenRouter 무료 도구 후보 3.
     체급·특징 PROFILES(정규식 → tier 1~5, 영어 설명) — config profiles 로 덮어씀. Opus 5 · Sonnet/Nemotron Ultra/Mistral Large/GLM 5/Kimi/DeepSeek 4 · Haiku/Gemma/Gemini/Qwen 3 · 작은 모델 2.
  ② 실적 장부: 표 conductor_calls(task, unit, ok, secs, why) — conductor 가 CREATE IF NOT EXISTS(새 표라 기존 자료 그대로). 글 정리는 _text_llm_jev 가 부를 때마다,
     대화는 store.finish_run(끝/실패, 멈춤은 뺌)이 일 'chat' 으로 적음. 60일 넘은 줄은 가끔 지움.
  ③ 일 목록 TASKS: finance.news · news_key · narrative · briefing · paper · duel / youtube.lens · subs · classify / reference.musing · image · classify / generic.
     일마다 ko(화면 이름) · desc(Jev 가 읽는 영어 설명) · weight(quality|balanced|cheap) · claude.
  ④ rank(task): Jev choice(모델마다 '이름: 특징. 체급. 이 일의 실적 n/N. 최근 1시간 실패. 10분 안 부른 수 = 바쁨') → 확률 순서 + 나머지는 체급·성공률 순(heuristic).
     같은 일은 ttl_min 동안 결정을 다시 씀 — 1등이 최근 1시간에 두 번 실패했거나 명단에 새 모델이 생기면 바로 다시 물음. Jev 를 못 부르면 heuristic. 결정은 data/conductor.json.
     prefer(예전 통로 지정)는 'program_hint'(부하를 나누려는 힌트)로만 건넴. reject(일, 모델, 이유) = 실패로 적고 그 일에서 reject_min 분 뺌 —
     리포트 대결(한국어 아님·빈 답)과 신문(짧음·빈 답)이 씀 → 같은 일을 다시 부르면 다음 모델.
  ⑤ 연결: textllm.text_llm(task=…) → 배차가 켜져 있으면 _text_llm_jev(순서대로 최대 7개 모델, Claude 는 claude_once, Gemini 는 S.gemini — 위폴 시간에는 빼고), 꺼졌거나 고장 나면 _text_llm_order(예전).
     free_llm.ask_json(task=…) → 같은 길(system+user 를 한 글로), 이름표는 free_llm._who. 일 이름을 단 곳: news·news_key·narrative·briefing(둘)·paper·duel·lenses(둘)·자막(셋)·images·musings.
     대화 autoroute: Jev 질문 묶음에 'model'(choice, 명단 전체)을 함께 넣고(한 번에), 수준 칸이 정해지면 bands[칸 이름] 체급 안에서 확률이 가장 높은 모델(chat_pick).
     콕 집은 부탁·코드 수정(Claude 만)은 건너뜀, 못 고르면 예전 칸의 target. kind_of: 무료 통로(providers.<이름>.free) 모델도 'free'. 이유 줄에 'Jev 배차 ○○(%)'.
     bands 기본: 기초 1~4 · 보통 3~4 · 어려움 4~5 · 아주 어려움 5(=Opus).
  ⑥ 화면: 설정 창 'Jev 배차' — 일마다 고른 때·방법(Jev / 순서)·순서 4위까지·[다시], 모델 실적(부른 수·쓸 만한 답 %·걸린 시간·최근 실패), [모두 다시 고르게]. API GET /api/chat/conductor · POST /conductor/forget?task=.
  Jev 한 번 ≈ 0.01원 안팎, 일마다 3시간에 한 번쯤이라 하루 수십 번.
- v51.1(2026-11-15 병철 '작동 안 하는 LLM 은 작업에서 최후순위'): conductor.broken(uid, stats) = ① 최근 2번 넘게 불러 한 번도 성공 없음 ② 마지막 실패가 오래갈 것(404·없는 모델·제공사 없음·401/403·키)
  ③ 끝에서부터 3번 이어서 실패 ④ models.unusable. rank() 는 안 되는 모델을 Jev 후보에서 빼고, 최종 순서에서도 맨 뒤로(_demote — Jev 결정을 다시 쓸 때도).
  대화 chat_pick 도 칸 안에서 안 되는 모델을 뺌(다 안 되면 그대로). 화면 '모델 실적'에 '맨 뒤로: 까닭'(빨강), 안 되는 모델이 표 아래로.
  stats 에 last_ok·streak(끝에서 이어진 실패). 렌즈 = 가장 중요한 일(youtube.lens weight quality · claude true). 글 정리 명단: 통로마다 후보 3개(NVIDIA 4), 시험 창구 POST /api/chat/conductor/try {task, prompt, max_tokens}.
  NVIDIA 글 정리 순서(free_channels.nvidia.prefer): nemotron-3-ultra → mistral-large-4 → glm → nemotron-3-super → gemma-4 …, kimi·deepseek 는 avoid.
  v51.1 보완: broken 은 '진짜 실패'만 센다 — 요청 몰림·잠시 쉼(429·503·시간 초과·한도, conductor.TRANSIENT)은 빼고(그런 모델은 models.cool 로 명단에서 잠시 빠질 뿐),
  ① 최근 3일 진짜 실패 2번 이상·성공 없음(3일이 지나면 저절로 다시 앞으로) ② 마지막이 없는 모델·권한 ③ 진짜 실패 3번 연속. 처음 판정은 429 두 번도 '안 됨'으로 묶어 영영 못 돌아올 뻔했음.
  첫 확인(18:51): 렌즈 일 → Jev 가 구독 Claude 88% → 7초 만에 한국어 렌즈. 맨 뒤 = OpenRouter Nemotron Ultra :free(404)·NVIDIA Kimi(404)·NVIDIA GLM 5.3(글 정리 2번 실패).
- v51.2 빈 답 고침(2026-11-15 병철 '해결해봐'): 원인 = Gemma 4 가 본문 앞에 <thought>…(1만 자, 닫는 표시 없을 때도)를 붙이는데 free_llm.clean 은 <think> 만 걷어 냈고,
  _json_from 은 '\{.*\}' 욕심 찾기라 생각 글 속 중괄호부터 잡아 깨짐 → '빈 답'. 고침: clean 이 think·thought·thinking·reasoning·reflection 을 모두(닫는 표시 없으면 첫 JSON 앞까지) 걷고,
  _json_from = 통째로 → ```json 블록(마지막부터) → 글 안의 온전한 {…} 중 가장 긴 것(raw_decode). textllm._try: 본문이 비면 생각 칸(providers._stream 이 이제 reasoning_content·reasoning 을 thinking 으로 모음)의 JSON.
  빈 답 오류에 끝난 이유·글/생각 길이·쓴 토큰·앞부분이 남음. 같은 때 Nemotron 3 Ultra(NVIDIA, 19~20초)·GLM 5.3(90초)은 호재·악재 일에 실제로 성공 —
  아까의 빈 답은 이 해석 버그 탓으로 보고, 실적 장부의 'JSON 이 아닌 답' 실패 줄을 지움(모델 탓이 아님). 시험 창구 conductor/try 에 only(모델 하나만).

## v58 Vertex AI 통로 + ENABLE_VERTEX 스위치 (병철 2026-11-30, 90일 클라우드 크레딧 ₩402,977 ≈ $300, 2027-03-01 만료)
- 까닭: AI Studio 키 요금은 체험 크레딧에서 빠지지 않고 Vertex(aiplatform) 호출은 빠짐 → 무거운 글 추론을 Vertex Pro 로.
- app/modules/chat/vertex.py: 인증 = ADC(노트북에서 'gcloud auth application-default login' + 'set-quota-project'), %APPDATA%\gcloud\application_default_credentials.json 의 refresh_token 으로 접근 토큰(httpx 만, 새 패키지 없음). 머리말 x-goog-user-project.
  REST generateContent(global 이면 aiplatform.googleapis.com). VERTEX_MODELS 앞에서부터, 404 면 하루 빼고 다음. 답은 JSON(responseMimeType), systemInstruction = 시점 규칙.
- 배차: conductor PROFILES '^vertex:' 체급 5, TASKS 에 "vertex": True 인 일만 명단에 — finance.build(기업 분석 1단계 초안)·finance.duel·finance.paper·finance.narrative·youtube.lens. textllm._text_llm_jev 의 ch == "vertex" 가 부름. 이름표 ai:google/<모델>.
- 스위치·상한: ENABLE_VERTEX=false 면 ready() 가 막아 명단에서 빠짐 → 구독 Claude·무료 통로로 자동 복귀. core/google_spend lane vertex — VERTEX_BUDGET_USD 270 · VERTEX_DAY_USD 6 · VERTEX_UNTIL 2027-02-28 지나면 꺼짐.
- 4일 기업 분석 본체(build_plan·save_build_step)는 Cowork 예약 작업의 Claude 가 하므로 이 통로를 쓰지 않음 — 서버 안 LLM 일만.
- 점검: GET /api/youtube/paid?probe=true · MCP google_spend_status(probe_vertex) · /api/youtube/text-models 에 vertex 줄.

## v59 Step 2 (2026-12-01)
- Jev 일 youtube.evidence(유튜브 요약 → 근거 카드, cheap · 구독 Claude·Vertex 안 씀) 추가. vertex.generate 에 parts·low_res(유튜브 영상을 Vertex 가 직접 봄 — 우선 채널 워터폴 ①, docs/modules/youtube.md v59).
- v59 Step 3: Jev 일 evidence.ib_quote(IB 의견 기사 제목 → 종목·목표가, cheap · Gemini 안 씀) 추가 — docs/modules/evidence.md Step 3.

## v60 (2026-12-01) — AI 대화 드롭다운에 Gemini (별도 챗봇 없음)
- 병철 요청: '00 AI 대화' 의 다중 모델 목록에 Gemini 를 추가 모델로. 같은 대화·앞 내용·지시문·orchestra 압축본(digest)·도구를 그대로 씀.
- 통로 3개 (config/ai_providers.json providers, kind 로 구분 · 키 대신 준비 확인 gemini_chat.kind_ready):
  - google_vertex · `Gemini 3.1 Pro (Vertex)` — ENABLE_VERTEX 켜짐 + 로그인(ADC) + 금액 상한 안일 때만 '키 있음'. 404 면 VERTEX_MODELS 순서(3 Pro → 2.5 Pro).
  - google_fast · `Gemini 3.8 Flash (Vertex / Paid)` — 요청은 2.5 Flash 였으나 2026-12 새 사용자에게 닫혀(404) 3.8 → 3.5 → 2.5 순서. Vertex 먼저, 안 되면 AI Studio 유료 키.
    (2026-12-01 점검: 유료 키 단독 경로는 429 '무료 등급 한도' — 키의 결제 설정 문제, 코드는 정상 도달)
  - gemini_cli · `Gemini CLI (Pro 구독)` — 노트북의 `gemini -p`, 도구 없이 글만. 지금은 CLI 가 설치돼 있지 않아 '키 없음'.
- 코드: app/modules/chat/gemini_chat.py — OpenAI 모양(messages·tools·tool_calls) ↔ Gemini(contents·functionDeclarations·functionCall), 스트리밍(streamGenerateContent?alt=sse),
  JSON Schema → Gemini Schema($ref 풀기·anyOf → nullable), Gemini 3 생각 서명(thoughtSignature) 이어 붙이기, 답 길이 최소 8192.
  providers.stream/has_key 가 kind 를 보고 여기로 보냄. 처음 한 번 models.seed_gemini() 가 '내 모델'에 세 줄을 넣음(병철이 빼면 다시 안 넣음).
- 돈: google_spend.allow → add (Vertex 'vertex' 하루 $6·전체 $270·2027-02-28 / 유료 키 'yt_paid' 매달 $10). 대화창 '다른 모델 월 한도'(OpenRouter 달러)에는 0 으로 넣음 (cost 0, usage.google_usd 에 실제 어림).
- Jev 자동 고르기에는 안 들어감 (providers manual_only → conductor 후보에서 뺌) — 크레딧은 병철이 드롭다운에서 고를 때만.
- 모든 대화 모델 공통: digest 금융 칸에 근거 카드 한 줄, 바로 보이는 도구에 get_evidence_by_ticker · get_pipeline_health.
- vertex.generate(models_first=[...]) 추가 — 가벼운 일(텔레그램 의도 분류)은 Flash 먼저.


## v65 (2026-12-03) Gemini 4 전 모델 — 00 AI 대화 드롭다운
- 병철 요청: 'Gemini 4 Neon · Argon · Hydrogen · Carbon (Vertex) 를 드롭다운에, 3.1 Pro 와 똑같이 — Jev 자동에서는 빼고'.
- models.GEMINI4_MODELS → seed_gemini() 가 플래그 `ai_models:gemini4` 로 한 번만 넣음 (v60 세 모델을 이미 넣은 사람에게도 따로).
  키: `google_vertex:google/gemini-4-neon|argon|hydrogen|carbon`, 이름 `Gemini 4 Neon (Vertex)` 등. 같은 google_vertex 통로라
  ENABLE_VERTEX=false 면 회색(키 없음), 고르면 30개 도구·대화 기록·자료 요약(digest)을 그대로 공유.
- 크레딧 보호: vertex.EXPLICIT_ONLY(`gemini-4-*`)는 live_models() 에서 빠짐 → VERTEX_MODELS 에 넣어도 Jev 배차·IB·유튜브·감독 검수의 기본 순서에 안 낌.
  드롭다운에서 고르거나 vertex.generate(models_first=[...]) 로 콕 집을 때만 (에크먼 모듈). google_vertex 는 원래 manual_only.
- 추론 깊이(thinkingLevel): gemini_chat.thinking_level — 일반 대화 medium, 병철 말에 '심층·깊이·분석해·deep' 등이 있거나 에크먼 분석 도구가 오간 차례면 high.
  .env `GEMINI4_THINKING=low|medium|high` 로 고정 가능. 모델이 thinkingLevel 을 거부(400)하면 빼고 한 번 더. 404 면 VERTEX_MODELS 순서(3.1 Pro …).
  vertex.generate 에도 thinking_level · strict(models_first 만) 인자 추가 — 기존 호출은 그대로.
- 단가(100만 토큰당 입력/출력, core/google_spend PRICES 맨 위): neon $3/$15 · argon $4/$20 · hydrogen $1.5/$7.5 · carbon $4/$20 (모르는 gemini-4 는 $4/$20).
  Vertex 장부·상한(하루 $6 · 전체 $270 · 2027-02-28)에 함께 묶임. 답 길이 최소 8192 토큰 그대로.
- 바로 보이는 도구(CORE)에 query_ackman_corpus · run_ackman_analysis — 드롭다운의 모든 모델이 대화 중 에크먼 렌즈를 부름 (docs/modules/ackman.md).
- conductor.TASKS 에 ackman.filter · ackman.extract · ackman.analysis (Vertex 가 막혔을 때 무료·구독 모델로 물러날 자리).

## v69.3 (2026-12-04, 병철 'vertex 키가 없다고 제미나이 모델을 사용할 수 없는데') — Gemini 가 막힌 진짜 까닭을 보여 줌
- 실제 원인은 키가 아니라 Vertex 하루 상한(VERTEX_DAY_USD $6, 여유 몫 $1 포함 비교) — 그날 01시 에크먼 inbox PDF·유튜브 3.1 Pro 로 $5.13 를 써서 하루 내내 막힘. 화면은 has_key=false 만 보고 '키 없음'이라 적었음.
- providers.ready_why(name) — 쓸 수 없는 까닭 한 줄. /api/chat/models · /status 의 providers 에 why 를 더함(has_key 뜻은 그대로).
- chat.js(?v=69c): key_env 가 없는 통로(Gemini Vertex·Flash·CLI)는 '키 없음' 대신 '지금 못 씀 (오늘 상한 $6.00 에 닿음 …)', 모델 칩 툴팁도 같은 까닭.
- 장부의 '오늘'은 노트북 날짜(한국 자정)에 넘어감.
