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
