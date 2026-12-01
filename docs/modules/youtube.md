# 유튜브 요약(youtube)
(CLAUDE.md 에서 옮긴 세부 — 2026-10-14 토큰 절약. 이 모듈의 세부를 바꾸면 여기에 적는다)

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

## v32 하루 몫 나누기 · 레퍼런스 렌즈 (병철 2026-10-14 '하루 할당량의 절반은 카드뉴스 쪽으로, 나머지는 금융, 보험 쪽으로')
- store.SHARE_GROUPS: 카드뉴스(area 레퍼런스) / 금융·보험(나머지). daily_minutes = .env ORCHESTRA_YT_DAILY_MIN(기본 480분 = 무료 8시간), 몫마다 절반.
  share_used = 오늘 done_at 인 영상의 duration_min 합. claim_next·claim_recheck 는 몫이 남은 무리만 고름(_share_ok). 21시 뒤에는 남은 몫을 다른 무리가 써도 됨. listing 에 share.
- 레퍼런스 렌즈(lenses.py) 다시 씀: 카드뉴스 자료용 — core_idea, subject, explain, scenes, concepts, works(kind), links_to_find, themes, orchestra_themes, quotes, questions_left,
  image_ideas, counter, big_picture. AREA_HINT 레퍼런스도 카드뉴스 자료로. 화면 youtube.js 에 새 칸 이름·오늘 몫 표시(.ytcount).

- v39 에서 바뀜 → 아래 'v39 하루 시청 시간 배분'.

## v39 하루 시청 시간 배분 (병철 2026-10-25 '제미나이가 영상을 읽고 정리할 시간을 전부 금융 쪽으로, 전체 가용시간 배분을 내가 조절 — 전체 480분이면 금융·보험·영화 등 분야마다')
- store.budget()/set_budget(total, areas, leftover): yt_meta 'budget' = {total, areas{AREAS 분야: 분}, leftover, updated_at}. 처음 값 = 전부 금융(total 은 .env ORCHESTRA_YT_DAILY_MIN, 기본 480). 저장 때 byeong 메모(stage 유튜브).
- share_used: 오늘 done_at 요약의 duration_min 을 (주)분야에, 장표 찾기(charts scan)는 금융에. 응답 used·caps·daily·total_used·total_left·unassigned·full.
- _share_ok(area, waiting, channel_ref, s): 전체가 남고 그 분야 몫이 0보다 크고 아직 덜 썼으면 봄. 몫 0분 분야는 안 봄(대기로 남음). leftover 켜면 21시 뒤, 몫이 남은 분야에 기다리는 영상이 없을 때 다 쓴 분야가 남은 전체를 씀.
- '자동' 영상(판정 전)은 _channel_guess(같은 channel_ref 의 가장 흔한 분야)로, 없으면 몫이 가장 큰 분야로 짐작. share_group 은 옛 이름(이제 분야 그대로).
- API GET/PUT /api/youtube/budget. 화면 youtube.js 구독 칸 아래 <details class=ytbudget> — 하루 전체·분야마다 막대+숫자·오늘 쓴 막대·빠르게(전부 금융/반반/고르게)·밤 나눠 쓰기·[저장](합이 전체를 넘으면 막음). .ytcount 는 분야별 오늘 쓴/몫.
- 레퍼런스 = 영화·음악·책(카드뉴스) — 영화를 따로 나누는 분야는 없음(AREAS 그대로).

## v32.8 — 구독 목록이 비어 보이고 구독도 안 되던 문제 (2026-10-15)
병철 '구독은 아무것도 안되있다고하는데, 정작 구독을 추가하려니 구독이 안되는데?'
- 원인: 카드뉴스 자료 탭의 유튜브 칸은 분야 '레퍼런스'(+자동) 구독만 보여 줌. 21:15 에 네 갈래(김단테·ARBTY·알상무·위폴)를 모두 '금융'으로 바꾸자 이 칸에서 사라져 '아직 구독이 없습니다'가 됨. 같은 채널을 다시 넣으면 '이미 같은 갈래로 구독했습니다'(400) — 둘이 서로 모순처럼 보였다.
- 고침: GET /channels?others=1 이면 다른 분야 갈래도 others 로 — 화면은 '다른 분야로 구독한 채널' 아래에 같이 보여 주고 거기서 분야를 바꾸면 바로 옮겨 감. 중복 구독 오류는 채널 이름·갈래·번호·지금 분야·켜짐 여부와 고치는 법을 알려 줌.

## v32.8 (이어서) — 멈춰 있던 렌즈·판정, 다른 분야 요약 보기, 오늘 본 시간 계속 갱신 (2026-10-15)
병철 '요약한 영상이 미표기되는 버그 … 오늘 본 영상 시간 표시해주는 것도 지속적으로 업데이트되게끔, 그리고 버그 있다면 버그 수정해줘'
- 미표기: 분야 칸(카드뉴스 = 레퍼런스)은 그 분야이거나 그 분야 렌즈가 있는 영상만 — 금융 구독 영상은 금융 칸에. 칸마다 '다른 분야 요약도 보기' 체크를 둠.
- 버그 1: 10/12 Gemini 2.5-flash 404(모델 바뀜) 때 분야 판정이 실패한 6편(#1~5·9)이 '기타' 렌즈 대기로 영영 멈춰 있었음 — needs_areas 가 '곧 풀릴 오류'만 다시 했기 때문. 이제 _FINAL(비공개·키 없음 등)이 아니면 다시 판정(한 실행에서 3번 실패하면 그 실행 동안은 건너뜀).
- 버그 2: 같은 404·'바쁨'으로 7번 다 써서 '실패'로 끝난 렌즈 14개 — revive_fixable_once(yt_meta 'revive_v328' 표시로 한 번만)로 다시 대기.
- 오늘 본 영상 시간: 일이 없을 때도 30초마다(일이 돌면 6초) 새로 받음, 구독 칸이 열려 있으면 그 숫자도. 칸이 가려지면 쉬고 다시 보이면 바로 새로 받음.
- 버그 3 (진짜 원인): store.gemini 가 3.8-flash 가 바쁘면(503 → 잠시 쉼) 다음 순위 2.5-flash 를 골랐는데, 2.5 는 새 사용자에게 404(없어진 모델)라 렌즈·판정이 계속 404 로 실패. 이제 404 'no longer available' 이면 그 모델을 하루 쉬게 하고, 바쁨·404 면 같은 요청 안에서 다음 모델로 바로 다시(최대 3번). revive 표시는 'revive_v328b' — 404 로 3시간 대기 중이던 렌즈도 바로 다시.

## v35 장표 → 투자 연결 (병철 2026-10-19 '경제 유튜브에서 나오는 장표들이나 그래프들을 확인해서 투자에 연결할 수 있도록 — 특정 영상의 특정 그래프에 대한 설명을, 그 이미지와 내용까지. 거시 변수면 거시경제로, 개별 종목·섹터면 그 섹터 내부의 기업 심층분석에 덧붙이는 식으로')
- 코드 charts.py · 화면 static/yt_charts.js(window.ytCharts: cardHtml · mountNote · mountMacro · mountDossier) · 표 yt_charts(한 줄 = 장표 하나, UNIQUE note_id+t) · yt_chart_scans(영상마다 장표를 어떻게 찾았나)
- 1) 장표 시각: store.OUT_SHAPE 에 charts [{t, end, title, said}](최대 15, 경제와 무관하면 []) — 요약 때 같은 한 번 보기라 영상 한도를 더 안 씀. _clean 은 charts 칸이 있으면 빈 목록도 남김(예전 요약과 구별).
  process() 끝에 charts.enqueue_from_summary(nid): 금융 관련도(area 금융 또는 areas.금융 ≥ FIN_MIN 0.35)면 대기열, 아니면 scans '건너뜀'. 6초 안 중복은 건너뜀.
  예전 요약(charts 칸 없음) = '장표 찾기'(scan: SCAN_PROMPT 로 영상을 한 번 더 봄, 2.5시간 넘으면 1시간씩) — 분량은 store.share_used 의 금융·보험 몫에 더함(scan_minutes_today), claim_scan 도 _share_ok.
  서버 켤 때 backfill_recent: 최근 3일 · 주 분야 금융 · 금융 관련도 0.9+ · 숫자 6개+ · 2시간 이하 · 최근 것부터 4편·180분까지(인터뷰 번역 영상처럼 장표가 없는 것은 빠지게). 나머지는 카드의 [장표 찾기].
- 2) 그림: grab_frames = yt-dlp download_ranges(t−1 ~ t+10초, 내려간 시각을 알면 그 안 최대 14초) 1080p 이하 영상만 + force_keyframes_at_cuts, deno 실행기, ffmpeg 은 reels._ffmpeg →
  ffmpeg fps=4/구간 · 가로 최대 1600 으로 4장. 받은 조각은 지움(data/yt_charts/_work). 접속 방식 3가지(기본·tv/web_safari·android_vr)를 차례로.
- 3) 읽기: Gemini(이미지 inline_data 4장, low_res 아님) + CHART_PROMPT(영상 제목·채널·올린 날·그 무렵 sections 2개·힌트·병철 메모 · orchestra 지표 목록 M:시장 지표(markets.items)·S:FRED 월별(fin_series macro) ·
  GICS 섹터 한국어 · 심층 분석 회사). 답 = best(가장 온전한 그림) · is_chart · title · chart_type · scope 거시/섹터/종목/기타 · theme(THEMES 12) · what(보이는 것) · reading(읽히는 것) · said(영상에서 한 말) ·
  invest {meaning, chain, up, down, check, counter, links[{ticker, why}]} · numbers · macro[{name, series}] · sectors · tickers · as_of · source. 사라·팔라 금지, 그림에 안 보이는 숫자 금지.
  is_chart false → state '아님'(그림 안 남김). 고른 그림 = data/yt_charts/{영상}_{초}_{id}.jpg. 실패는 store.retry_plan 그대로(10분 ×3 → 3시간 ×4).
- 4) 잇기(읽을 때 계산 — 심층 분석 회사가 늘면 저절로): _row → dossiers = invest.links·tickers 중 심층 분석 회사(직접) + scope 섹터·종목이면 같은 GICS 섹터 심층 분석 회사(같은 섹터).
  거시 values = series_value(id, 영상 올린 날) — orchestra DB 만(네트워크 없음): 지금 값 · 영상 날 값 · 그 뒤 변화(금리는 bp).
- 일꾼: worker._chart_step = 장표 찾기 → 장표 하나, 요약·분야 판정·렌즈 다음 차례. 병철이 넣은 장표 먼저. 서버 켤 때 charts.reset_running · backfill_recent.
- 병철이 고치기: PATCH title·scope·theme·sectors·tickers·what·reading → edited 에 남고, [다시 읽기]를 해도 고친 칸은 그대로.
- API /api/youtube/charts(?scope&ticker&sector&theme&q&values) · /charts/dossier/{t} · /charts/{cid}(GET·PATCH·DELETE) · /charts/{cid}/image · POST /charts/{cid}/redo ·
  GET·POST /{nid}/charts {t, note} · POST /{nid}/charts/scan — '/{nid}' 보다 먼저. 영상 지우면 charts.delete_note(그림 파일도).
- 화면: 영상 카드(금융 관련 영상) '화면의 장표 · 그래프 → 투자로 잇기' — 장표 카드 + [장표 찾기] + '이 시각 장표 읽기'(12:34) · 금융 ⑧ 거시경제 · 유튜브 장표(fin 화면, 거시=주제별 · 섹터=섹터별 · 종목=티커별,
  localStorage ytcharts:macro) · ⑤ 심층 분석 '유튜브 장표 — 이 회사 · 같은 섹터'(fin_dossier.js 가 mountDossier). 카드의 심층 분석 칩 → window.finDossier.open(t).
- MCP list_youtube_charts · get_youtube_chart · add_youtube_chart(note_id, at, wait_s) · dossier_facts 에 youtube_charts(직접·같은 섹터, 출처 규칙). 장표는 영상 제작자 저작물 — 개인 공부용, 출처 링크 늘.
- v35.1~35.3 (2026-10-20 실제로 돌려 보고 고친 것): ① 직접 넣은 장표(병철·Claude)가 장표 찾기보다 먼저(claim_chart manual_only) ② 영상만 1080p 로 따로 받기는 모든 접속에서 실패
  ('Requested format is not available' · 'page needs to be reloaded' · ffmpeg 오류) → reels._download(릴스에서 검증된 방식) 그대로 ③ backfill 한도에 이미 기다리는 장표 찾기도 셈
  ④ store._rest_left 가 쉬는 모델 중 '가장 긴' 것을 기다려, 없어진 2.5-flash(하루 쉼) 때문에 잠깐 바쁜 것도 하루 뒤로 밀림(렌즈 10·장표 14) → '가장 짧은' 것,
  서버 켤 때 store.revive_long_rests 가 '쉬는 중'으로 1시간 넘게 밀린 영상·렌즈·장표를 10분 뒤로. 첫 실제 결과: 김단테 'AI 펀드 청산?' 11:36 메타 Muse Spark Open 슬라이드 → 섹터(정보기술·커뮤니케이션), GOOGL·MSFT 직접.

## v37 시점 규칙 — Gemini 가 오늘 날짜를 몰라 영상을 잘못 읽던 문제 (병철 2026-10-21 '제미나이가 며칠째 유튜브영상을 잘못 읽는데 문제점 찾고 해결해')
- 원인: 어느 프롬프트에도 오늘 날짜·영상 올린 날이 없었다. Gemini 는 학습한 때의 세상에 멈춰 있어 영상 속 2025~2026년 실제 일을 고쳐 적음 —
  #50 '연준 의장 케빈 워시 → 현직은 파월이라 오류' · #82 스페이스X 2026년 3분기 실적 '가상 자료'(한 줄 요약까지) · #20 코스피 영상 전체를 '2026년 10월 가상 시나리오' ·
  #17 SNDK '가상의 티커' · #18 'Claude Fable 5.1 가상' · #19 메타 Muse 대담을 '딥페이크 가상 대담' · #5·#9·#26·#49·#69 2026년 날짜를 '미래 시점 가정'. 렌즈(반대 논리 칸)도 이를 이어받음.
  요약 81편 중 13편(정규식으로 훑고 '가상 세계' 같은 정상 표현은 손으로 거름). 토큰 양은 영상 길이에 맞아 영상을 못 본 것은 아님.
- 고침: store.time_rule(published) 를 store.gemini() 가 모든 요청 맨 앞에 붙임(요약·나눠 보기·합치기·렌즈·분야 판정·질문·장표·장표 찾기) — 오늘 날짜(한국)·올린 날,
  '당신 지식과 달라도 틀렸다·가상·미래·별칭이라 하지 말고 영상 주장으로, 주의 칸은 광고·협찬·이해관계·과장·근거 없음·영상이 스스로 밝힌 연출만'. 요약 프롬프트에도 올린 날.
- 이미 저장된 것(queue_time_fix_once, yt_meta 'timefix_v37' 로 한 번만): 본문까지 틀린 #20·#51·#82 = 다시 봄(140분, 금융·보험 몫) ·
  #5·9·17·18·19·26·48·49·50·69 = 글만 바로잡기(process_time_fix — one_line·summary·caution·claims, 주장 수가 다르면 claims 는 원래대로, 고친 것 data.time_fix.changed·before) —
  둘 다 렌즈 1층을 새 요약으로 다시(redo_after_recheck, 더 깊게 판 층은 그대로). 일꾼 순서: 영상 → 시점 바로잡기 → 분야 판정·렌즈 → 장표. 화면 카드에 '시점 바로잡음' 접는 칸.
- v37.1 ⑧ 거시경제 화면 칸이 저절로 열리던 버그(병철 2026-10-21 '물가를 보는데 주식시장 전체가 켜져'): 읽는 중인 장표(62)가 있으면 15초마다 innerHTML 로 통째로 다시 그리며
  칸을 늘 open 으로 그렸음. 고침(yt_charts.js): keepUI 로 그림(같으면 안 그림·연 칸/스크롤/적던 글 유지) · 칸마다 열고 닫은 것 localStorage ytcharts:open(키 = 탭|칸, data-key — 거시·섹터에 같은 이름 칸이 있어도 섞이지 않게) ·
  처음 보는 칸은 하나뿐이거나 고른 주제·맨 앞 칸만 열림 · 칸 순서 고정(거시 = THEMES 순, 섹터·종목 = 가나다) · 자동 새로 고침 20초·보일 때만 · 검색칸 적는 중엔 안 덮음 · 주제 목록은 바뀔 때만 다시 ·
  영상 카드 장표 칸(8초)도 keepUI(시각 입력칸 글이 지워지던 것) · ⑤ 심층 분석 장표 칸 버튼이 처음 연 회사에 묶여 있던 것(el._reload).

## v40 글 정리는 Gemini 밖 무료 LLM · 자막 경로 (병철 2026-10-25 '레퍼런스가 실제로 정리되지 않아 — 다른 LLM 이 유튜브를 읽게', '둘 다 해')
- 진단(2026-10-25): 레퍼런스 영상의 첫 정리(Gemini 가 봄)는 거의 다 완료. 막힌 것은 렌즈 — 81개 대기(레퍼런스 25, 10/14 부터), 오류 '모두 잠시 쉬는 중 — 요청이 몰려 막힘'
  = 영상 보기·장표·렌즈가 GEMINI_API_KEY 하나의 요청 수 한도를 나눠 씀. #90(28년 후 결말 해석)은 PROHIBITED_CONTENT(내용 검열)로 6번 거부.
- textllm.py text_llm(prompt): 통로 순서 config ai_providers.json 'youtube_text_order'(기본 mistral → groq → gemini). Groq 는 프롬프트 6000자 이하만(무료 분당 토큰 작음).
  쉬는 통로(M.cooling)는 건너뜀, 429 면 쉬게. 모두 막히면 '글 정리 모델이 모두 잠시 쉬는 중' (retry_plan 이 횟수로 안 셈). 모델 이름은 'mistral:mistral-large-latest' 처럼 남음.
  쓰는 곳: lenses.process(렌즈·더 깊게) · lenses.classify_saved(예전 영상 분야 판정) · 자막 정리. API GET /api/youtube/text-models.
- 자막 경로: youtube-transcript-api(requirements) — 한국어 → 영어 → 일본어 → 아무거나, 업로더 자막 먼저. 30초씩 '[m:ss] 글' 로 묶어 text_llm(OUT_SHAPE 그대로, charts=[]).
  60000자 넘으면 묶음마다 정리 후 합침(최대 6묶음). 200자 미만(노래 영상)은 '자막 없음'.
  - 언제: claim_next 에서 시청 몫으로 볼 영상이 없을 때, budget.subs[분야](기본 금융 끔·나머지 켬, 배분 패널 '몫 없으면 자막') 켜진 분야의 대기 영상 → route 'subs'.
    Gemini 가 _BLOCKED(PROHIBITED_CONTENT·SAFETY·BLOCKLIST·RECITATION)로 거부 → 그 자리에서 자막으로, 자막도 쉬는 중이면 via='검열'(다음엔 바로 자막).
  - yt_notes.via: NULL(Gemini 가 봄) · '자막'(시청 시간에 안 셈, 다시 보기 안 함, data.via = {how, model, lang, generated, chars}) · '자막없음'(시청 몫이 생기면 Gemini 가) · '검열'.
  - 화면: 카드에 '자막으로 정리' 표시, 배분 패널 분야마다 '몫 없으면 자막' 체크 · '오늘 자막 n편'.
- v40.1(같은 날, 배포 후 점검): Mistral 은 모델을 바꿔도 계정 전체가 429 'Rate limit exceeded'(code 1300) — 무료 한도 소진으로 보임(console.mistral.ai 에서 확인).
  Groq gpt-oss-120b 는 json 모드에서 json_validate_failed, qwen3.8-27b 는 되지만 무료 분당 토큰이 작아 6000자 이하만.
  → 순서 mistral → gemma(Gemini 키의 gemma-4-31b/26b — Flash 와 무료 한도가 따로) → openrouter(:free — nemotron-3-ultra · gemma-4-31b · nemotron-3-super) → groq → gemini flash.
  통로 안에서 모델 3개까지(textllm.candidates), json 모드를 못 받으면 json 없이 다시, 오류에 원문(raw) 함께. 점검 GET /api/youtube/text-models?probe=true.
  확인: 렌즈 #110·#137(금융) 이 gemma-4-26b-a4b-it 로 완료(항목 13개 모두), 한 개에 약 80~90초. 자막: 5Xlq-lHjHtg(인터뷰) 한국어 자동 자막 4368자, 9obv5U0BWsI(커버곡) 자막 없음.

## v41 요약이 늘 남게 · 심층 분석에 녹이기 (병철 2026-10-25 '어느 순간부터 요약글이 안 나와 — 핵심을 파악하고 투자의견에 연결, 심층분석서에 녹여지도록, 녹여지더라도 영상에 요약글은 기록되게')
- 진단: 금융 영상 6편(#87·96·97·98·99·105, 위폴·김단테·알상무 구독)이 10/22~ 'Gemini 무료 한도(exceeded your current quota)'로 1시간씩 밀리기만 함.
  하루 시청 분은 100~300분으로 480분 한참 아래 — 막힌 것은 무료 키의 하루 '요청 수'. 그리고 대기열이 직접 넣은 영상(레퍼런스·문제 정의) 먼저라 구독 금융 영상이 뒤로.
- claim_next: 몫이 큰 분야(지금 금융) → 직접 넣은 것 → 오래된 것 순.
- 한도 대신(_quota_like: quota 오류, 또는 '쉬는 중'인데 넣은 지 2시간 넘음) + budget.quota_subs(기본 켬, 배분 패널 체크) → 그 자리에서 자막 정리(textllm).
  금융이면 upgrade — recheck_at = 3시간 뒤, 다시 볼 때 Gemini 가 영상을 봐 요약을 바꾸고 장표까지(자막 요약은 덮는 비율과 상관없이 바꿈). 자막이 없으면 한도가 풀리길 기다림.
- textllm 자막 묶음 18000자(Gemma 무료 분당 토큰), 최대 10묶음.
- dossier_link.py: videos(ticker) = 요약 tickers 또는 금융 렌즈 companies 에 그 티커가 있는 완료 영상 — 요약·주장(시각 링크)·숫자·주의·about_this(렌즈가 본 이 회사의 역할·긍정/부정·확인)·
  렌즈(논리·사슬·2차 효과·반대·확인할 지표·더 깊게). API GET /api/youtube/dossier-videos/{ticker}. 영상 요약은 yt_notes 에 그대로 — 여기선 읽기만.
- 심층 분석 연결은 docs/modules/finance.md v41.
- v41.1: 첫 확인 — #96(김단테) 자막+gemma-4-26b 로 요약(426자), recheck 18:37(Gemini 로 올림). #87·#97(위폴 2시간 생방송)은 18000자 묶음에 Gemma 가 빈 답 →
  묶음 10000자·최대 16묶음, 묶음 정리는 _merge 가 프로그램으로 합침(구간·주장·숫자 이어 붙임, 개념·티커·태그 중복 제거, 분야는 최고 점수) + 전체 한 줄·요약만 짧게 한 번 더(실패하면 묶음 요약을 이어 붙인 것).
- v41.3(병철 2026-10-25 '채널을 고르고, 그 채널 영상 요약만 볼 수 있도록 구획'): GET /api/youtube 에 channel= (yt_notes.channel 과 같은 것만) · 응답에 channels [{channel, n}]
  (그 칸 분야 안에서 채널마다 편수, channel 거르기 전). 화면 youtube.js: 찾기 줄 아래 '채널' 칩(모든 채널 N · 채널 N…) → 고르면 .ytchpane.bychan 테두리 구획 + 머리줄(채널 이름 · 편수 · [모든 채널로]).
  모든 mount(금융 ⑦·레퍼런스·보험·대시보드)에 같이 붙음.
- v47 우선 채널(병철 2026-11-13 '무료 LLM 을 1. wepoll 2. 김단테 3. 모건스탠리로 우선순위를 배정하고, 꼭 아침 7시 부근에 하는 wepoll 생방송이 그 당일 조간에 정리돼 있으면 좋겠어'): store.py
  - 왜: 2026-11-13 확인 — Gemini 무료 한도(모델마다 하루 요청 수가 따로, 미국 서부 자정 = 한국 16~17시에 풀림)가 풀린 직후 장표 읽기 14번이 모델 4개를 돌려 쓰고,
    다음 날 05:49 김단테 · 12:21 위폴이 모두 한도에 막힘(전날 위폴도 18:06 에야 요약). 자막 경로는 유튜브가 이 컴퓨터 주소를 막아(IpBlocked) 못 쓰므로 Gemini 가 못 보면 요약이 없다.
    또 구독 확인이 5~9시에만 20분 간격이라, 9시쯤 끝나는 위폴 생방송은 다음 3시간 확인(12:21)에야 대기열에 들어갔다.
  - 순서: yt_meta 'priority' [{name, match(구독 제목·핸들·주소에 대는 정규식)}] — 없으면 PRIORITY_DEFAULT(위폴 → 김단테 → 모건스탠리). prio_map() {구독 번호: 순위} · set_priority(). 화면에서 바꾸는 칸은 아직 없음.
    claim_next 는 우선 채널을 순위대로 맨 앞에(그 안에서는 새 영상부터) — 직접 넣은 영상보다도 먼저.
  - 아침 길 비우기 hold_others(): 한국 5~11시(MORNING_LANE) 동안 맨 앞 채널(위폴)의 '이번 아침' 영상 요약이 끝날 때까지(morning_pending — 그날 5시 뒤 그 채널에서 들어온 영상이 완료면 done,
    방송 중·예정으로 보였거나 대기 중이면 waiting) 우선 채널이 아닌 Gemini 일은 쉰다: 다른 영상(claim_next) · 다시 보기(claim_recheck) · 장표 찾기(charts.claim_scan) · 장표 읽기와 분야 판정(worker) ·
    신문 그림 검사(paper._pic_ok) · 글 정리의 Gemini 대타(textllm.text_llm — 다른 통로가 하나라도 있으면 Gemini 를 먼저 쓰지도 대타로 쓰지도 않음). 렌즈는 글 LLM 이라 그대로.
    9:30(LANE_GIVE_UP)까지 생방송도 대기 영상도 안 보이면(방송 없는 날) 푼다.
  - 저녁부터 남겨 두기: 한도가 풀린 때(_reset_local — zoneinfo America/Los_Angeles 자정, 시간대 자료가 없으면 한국 17시)부터 다음 날 5시까지, 우선 채널이 아닌 Gemini 요청이 OTHERS_CALLS_CAP(기본 20번,
    .env ORCHESTRA_YT_OTHERS_CALLS)에 닿거나 본 영상이 전체 − RESERVE_MIN(150분)에 닿으면 쉰다. 요청 수는 gemini() 가 yt_meta 'gemini_calls'{since, prio, others, hits, by 모델}에 셈
    (process 가 우선 채널 영상을 보는 스레드에 표시 _tl.prio). 20번은 어림값 — 실제 무료 한도가 바뀌면 고친다.
  - 생방송: channels.check 가 우선 채널의 방송 중·예정 영상을 보면 note_live_seen(yt_meta 'live_seen'). MORNING 5~9 → 5~11시(금융 채널 20분마다), 위폴이 방송 중으로 보였고 아직 대기열에 없으면 일꾼이 돌 때마다(5분) 확인.
    우선 채널은 하루 편수 한도(DAILY_MAX)와 상관없이 넣음. 한도에 막혀도 1시간이 아니라 10분 뒤 다시(PRIORITY_RETRY_S). gemini() 는 429 에도 그 모델을 쉬게 하고 다음 모델로 넘어감(전에는 404·5xx 만).
  - 화면: 유튜브 칸 머리줄에 '먼저 보는 채널 … · Gemini 요청(한도 풀린 뒤) 우선 채널 n번 · 그 밖 n번 · ⏸ 쉬는 까닭'(share_used 의 priority · calls · hold · morning). 신문 쪽 기다리기·추가판은 docs/modules/finance.md v47.
  - 남은 위험: 갓 끝난 생방송은 다시보기가 덜 만들어져 Gemini 가 앞부분만 보는 날이 있음(coverage < 0.9 → 3시간 뒤 다시 보기, 아침 길이 풀린 뒤). Gemini 한도가 아침에 실제로 남는지는 며칠 지켜봐야 함.

## v51.1 렌즈는 필요할 때 (병철 2026-11-15 '유튜브 렌즈가 제일 중요한 기능이야. 자주 스캔할 필요 없어. 내가 요청할 때, 아침 신문에 유튜브 관련 자료를 추가할 때, 기업분석 레포트에 자료 기입할 때 세가지가 원활하도록')
- 일꾼(worker._lens_step): lenses.claim_next(urgent_only=True) 를 바로, 그 밖의 렌즈는 lenses.IDLE_EVERY_MIN(기본 180분, .env ORCHESTRA_YT_LENS_IDLE_MIN)에 하나만.
  급한 렌즈(_urgent_sql) = ① 요청: forced(분야를 직접 고름) · channel_ref 없음(직접 넣은 영상) · pending([더 깊게]) ② 신문: 우선 채널(prio_map) 영상의 금융 렌즈, 들어온 지 30시간 안
  ③ 기업 분석: fin_dossiers 티커가 요약 data 에 나온 영상의 금융 렌즈. 순서: forced → 금융 → 새것.
- lenses.run_now(note_ids, area, budget_s, make, max_n): 쓰는 쪽이 직접 그 자리에서 돌림(_claim — '대기'일 때만 맡아 일꾼과 안 겹침, '도는 중'이면 waiting).
  lenses.fin_brief(nid) = 금융 렌즈 1층의 thesis·chain·counter·checkpoints·big_picture (잘라서).
- 아침 신문: briefing._videos(kr_morning 8:40) → _with_lenses(앞 영상 5편 중 3편, 300초) + 자료 줄에 '[금융 렌즈] 핵심 논리·사슬·반대 논리·확인할 것'.
  paper._extras(9시 신문) → 영상 4편 중 2편 180초 + '[새로 정리된 금융 유튜브]' 줄에 렌즈 논리·확인할 것.
- 기업 분석: dossier_link.note_ids(ticker) · prepare(ticker)(make=True — 금융 렌즈가 없으면 만듦, 병철의 want 에는 안 적음) · prepare_background(tickers)(스레드 하나).
  dossier.plan() 이 이번에 쓸 회사들을 뒤에서 미리 돌리고, dossier.facts() 의 _youtube_facts 가 쓰기 직전에 하나 더(60초) — 남은 것이 있으면 youtube_videos.lens_pending.
- 렌즈 모델: Jev 배차 일 youtube.lens 를 '가장 중요' — weight quality, 구독 Claude 도 후보(드물게 도니까). docs/modules/chat.md v51.1.

## v53 인터넷 끊김 (2026-11-17)
- store.retry_plan: 오류가 '인터넷 끊김'(core/net.is_offline_error)이면 횟수로 세지 않고 10분 뒤 다시 — 핫스팟이 끊길 때마다 3시간씩 밀리고 횟수가 줄던 것(11-16 위폴 생방송 요약이 5번 실패).
- store.revive_offline_waits(): 서버가 켜질 때 끊김으로 '대기'·'실패'가 된 영상의 횟수를 돌려주고 바로 다시.
- channels.check: 채널 피드를 끊김으로 못 읽으면 3시간이 아니라 10분 뒤 다시 확인(아침 생방송을 놓치지 않게).

## v54 (2026-11-18) 위폴 아침 생방송을 당일에 — 노트북 잠 막기 · 끝난 방송 바로 알아보기
병철: '매번 당일 위폴 생방송이 업로드되지 못한다, 업로드되게 해봐'
- 진단: 11-18 서버 기록이 00:45 → 03:13 → 07:22 → 11:21 → 12:08 로 몇 시간씩 비어 있었고 5분마다 도는 서버 지킴이도 조용 = 노트북 절전.
  07:22 에 잠깐 깨어 위폴 방송을 '방송 중'(live_seen)으로 본 뒤 다시 잠들고, 12:08 에 깨어서야 대기열에 넣음 → 14:40 요약 → 9시 신문·10:15 추가판 모두 놓침.
  11-13 · 11-16 · 11-17 도 위폴이 10:58~19:30 에야 들어옴.
- ① app/core/awake.py: 서버가 켜져 있는 동안 SetThreadExecutionState(ES_CONTINUOUS|ES_SYSTEM_REQUIRED) 를 1분마다 — 윈도우가 저절로 재우지 않음(화면은 꺼짐).
  전원 연결이면 늘, 배터리면 5:00~11:30 만. 덮개 닫기·직접 절전은 막지 못함. 끄기: .env ORCHESTRA_KEEP_AWAKE=0. main.py lifespan 에서 켬.
- ② channels._confirm_live: 라이브 탭은 '길이 표시 없음 = 방송 중'으로 보는데, 긴 방송은 끝난 뒤 한동안 길이 표시가 없을 수 있음.
  우선 채널은 '방송 중'으로 보인 영상(한 번에 3편까지)의 영상 페이지를 열어 isLiveNow·isUpcoming 이 false 이고 길이가 있으면 끝난 것으로 보고 바로 대기열에.

## v56 (2026-11-19) 위폴 생방송 — 이번엔 요약 단계에서 막힘 · 아침엔 위폴만 · 긴 방송은 30분씩
병철: '이번에는 왜 생방송이 안 들어온 거야?'
- 진단: v54 덕에 노트북은 밤새 깨어 있었고(서버 기록 매시간), 08:49 까지 방송 중으로 지켜보다 08:59 대기열(#274 '탈동조화')에 넣음 — 감지는 정상.
  막힌 곳은 Gemini 요약: 어제 17시 한도 리셋 뒤 성공 23번 · 거절(429) 262번. 위폴 2시간 방송은 한 번에 ≈ 60만 입력 토큰인데 08:59~11:26 내내 거절,
  그 사이 짧은 영상(골드만삭스 20분 09:26 · 김단테 4.5분 09:50)은 성공 → '한 번에 보내는 양' 한도(분당 입력 토큰)로 보임(원문을 잘라 버려 확정 못 함).
  자막 대신 경로도 유튜브가 집 IP 를 막아(IpBlocked) 못 씀. 또 v55 에서 골드만삭스를 우선 채널에 넣어, 아침 길 비우기 중에도 우선 채널 전부(김단테·골드만)가 Gemini 를 씀.
- ① 아침 길 비우기('아침 길 비우기 — …') 동안 claim_next 는 맨 앞 채널(순위 0, 위폴)만. 저녁의 '내일 아침 몫 남겨 두기'는 예전대로 우선 채널 전부.
- ② summarize: 40분(SPLIT_OVER_S) 넘는 영상이 한 번에 보내다 '분당 입력 토큰'(또는 이름 모를) 한도에 걸리면 30분(PIECE_S)씩 나눠 봄(조각 사이 65초) → 합치기(글만).
  끝낸 조각은 yt_meta 'pieces:<영상>' 에 남겨 다음 시도는 남은 조각부터, 이 영상은 다음부터 바로 나눔. '하루 요청' 한도면 나누지 않음(요청만 늘어서).
- ③ 거절 원문: _post 가 600 → 1500자, quota_of() 로 'Quota exceeded for metric … limit …' 을 '분당 입력 토큰 250000' 처럼 읽어 오류 글에 [ ] 로 붙임.
  429 마다 yt_meta 'gemini_429' 에 최근 30건(시각·모델·영상·구간·한도·원문) — 다음에 어느 한도인지 바로 확인.
- v56 덧붙임 — 같은 날 실제 원인 확인(고친 뒤 첫 재시도의 429 원문): 'Generate content requests **per day** limit exceeded on Free Tier — limit: 20 · retry in 5h22m'.
  분당 토큰이 아니라 **모델마다 하루 20번**이 바닥난 것. 게다가 3.7-flash·flash-latest 는 3.8-flash 몫, 3.5-flash 는 3.6-flash 몫으로 세어 실제 하루 ≈ 40번.
  누가 썼나: 우선 채널 전부가 '아껴 둔 몫(prio)'으로 세어 밤사이 상한 없이(김단테·모건스탠리·골드만삭스), 장표, 그리고 응답이 끊긴 요청(Google 은 셈 · orchestra 는 안 셈).
  글 정리(Jev)가 쓴 Gemini 는 4번(모두 실패)뿐.
  고침: _tl.prio = 맨 앞 채널(위폴)만 · 쉬는 동안(아침 길 비우기·내일 아침 몫 남겨 두기) claim_next 는 위폴만 · 끊긴 요청(timeout)도 셈 ·
  OTHERS_CALLS_CAP 20 → 18 · quota_of 가 description 의 'per day' 로 하루/분당을 가름('하루 요청 20') → 그때는 30분 나눠 보기를 하지 않음.
  11-19 위폴(#274)은 하루 한도가 풀리는 17시 뒤 맨 먼저 요약 → 오늘 호 방송면은 열 때 다시 세어 들어감.

## v58 우선 채널 유료 키 (병철 2026-11-30 'Gemini Pro 구독으로 유튜브 요약·금융 시스템 개선')
- 까닭: 무료 키 하나를 영상·장표·렌즈가 나눠 써서 위폴 2시간 방송(≈60만 토큰)이 아침 내내 429. Google AI Pro 구독에 매달 $10(₩13,433) 클라우드 크레딧이 딸려 와 AI Studio 유료 키(.env GEMINI_PAID_API_KEY)에 씀.
- store.gemini → _gemini_lane(paid): 스레드 표시 _tl.paid(= paid_lane()) 가 켜진 일만 유료 키 후보. process(우선 채널 전부 — 위폴·김단테·모건스탠리·골드만삭스), charts.process_scan·process_chart(우선 채널 영상의 장표).
- YT_PAID_MODE: fallback(기본) = 무료 키 먼저, '한도·쉬는 중·바쁨·세 번 실패'면 같은 자리에서 유료 키로 한 번 / first = 유료 먼저 / off.
- 유료 키 요청은 무료 한도 세기(gemini_calls)에 넣지 않고, 쉬게 하는 표시는 'paid:<모델>' 로 따로. 모델 고정은 ORCHESTRA_YT_PAID_MODEL.
- 금액: core/google_spend.py 장부(표 google_spend, lane yt_paid) — 토큰 × 단가 어림(3.6~3.8 Flash 소개가 $0.75/$3.75, 2026-12-31 뒤 $1.5/$9 로 어림). 상한 YT_PAID_MONTH_USD 10 · YT_PAID_DAY_USD 0.8(한 번 몫 여유 0.15). 넘으면 유료 키를 안 씀(무료 키 길만).
- 점검: GET /api/youtube/paid · MCP google_spend_status. 실제 청구는 Google Cloud 콘솔.

## v59 Step 2 (2026-12-01) 우선 채널 워터폴 · 신선도 게이트 · 근거 카드
자동 감독 Step 2/5 '유튜브 한도 우회 & 신선도 게이트'.
- **워터폴(우선 채널 영상 요약만 — 위폴·김단테·모건스탠리·골드만삭스)**: 무료 키 한도에 막혀도 요약이 끊기지 않게 '돈 드는 순서'로 한 단계씩 내려감.
  ① Vertex AI — ENABLE_VERTEX 켬 + google_spend.allow('vertex') 통과일 때만(chat/vertex.ready()), 모델은 VERTEX_MODELS 순서 그대로(없어진 모델 404 면 다음).
     vertex.generate 에 parts(유튜브 주소 fileData·videoMetadata)·low_res 를 더함 — Vertex 도 유튜브 주소를 직접 봄. 금액은 google_spend.add('vertex').
  ② 유료 키 GEMINI_PAID_API_KEY — paid_ok()(키 있음 · YT_PAID_MODE≠off · google_spend.allow('yt_paid')).
  ③ 무료 키(예전 길). ④ 셋 다 막히면 자막만 받아 무료 LLM 이 요약(textllm.summarize_subs, 금융이면 3시간 뒤 다시 보기로 올림 — v41 upgrade 그대로).
  자막 정리 중엔 워터폴·유료 키를 꺼서 글 정리가 Vertex·유료 키로 새지 않음. 단계마다 성공·막힌 까닭을 근거 카드 헬스 로그(health_log, 소스 youtube.waterfall)에.
  코드: store.waterfall_lane · _waterfall · _vertex_lane · _subs_fallback. process() 가 우선 채널 영상이면 켬(_tl.waterfall). 장표(charts)는 예전 v58 유료 키 길 그대로.
  우선 채널이 아닌 영상은 Vertex 를 절대 안 탐(예전 길 그대로).
- **유료 키 하루 상한** YT_PAID_DAY_USD 코드 기본값 0.8 → **1.5**달러 (매달 YT_PAID_MONTH_USD 10 그대로). .env 에 적으면 그 값이 이김.
- **신선도 게이트**(freshness.py, 우선 채널 영상 · 다시 보기 아님): 영상 페이지의 올린 때(publishDate)가 24시간 넘으면 건너뜀 — **월요일엔 72시간**(주말 영상).
  같은 video_id 가 다른 줄에서 이미 '완료'면 건너뜀. 건너뛴 영상은 상태 '실패' + 까닭('신선도 게이트…' / '이미 처리한 영상…') — _FINAL 에 넣어 되살리지 않음.
  올린 때를 모르면 막지 않음, 날짜만 있으면 그날 23:59 로 봄(넉넉하게). 돈 드는 길을 타기 전에 거름. 까닭은 health_log(youtube.freshness, discard).
- **요약 → 근거 카드**(evidence_link.py): 우선 채널·금융 영상 요약이 끝나면 뒤 스레드에서 주장 하나 = 카드 하나(최대 20) —
  종목(tickers)·주장·숫자(metrics, 영상 시각 t 포함)·입장(bull/bear/neutral/mixed)·확신도(0~1) → evidence store.add_card(source_type='youtube', source_url_or_path=영상 주소, source_name=채널).
  먼저 글 정리 LLM(Jev 배차 일 youtube.evidence, 가볍게 · Gemini·Vertex 안 씀), 막히면 규칙(낱말로 입장, 사실 0.7 · 의견 0.5 · 전망 0.4, 근거 없으면 −0.15).
  같은 영상·같은 주장은 dedup_key 로 한 번만. 끄기: ORCHESTRA_YT_EVIDENCE_LLM=0(규칙만).
- **골드만삭스**: 저장된 우선 채널 목록(yt_meta priority)에 골드만삭스가 없으면 맨 뒤에 한 번 더함(yt_meta prio_goldman_v59 표시 — 병철이 뒤에 빼면 그대로).
- 새 환경변수(코드 기본값, .env 에 없어도 됨): YT_PAID_DAY_USD=1.5 · ORCHESTRA_YT_EVIDENCE_LLM=1.
- 테스트: tests/test_youtube_waterfall.py (가짜 응답 · 임시 DB) — 워터폴 전환(Vertex 거부 → 유료 → 무료 → 자막) · 신선도(평일 24h · 월요일 72h · 중복) · google_spend 기본값·allow/add · Vertex 영상 parts·모델 순서.
