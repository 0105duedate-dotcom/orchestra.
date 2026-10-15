# 레퍼런스(reference) — 화면 배치·카드뉴스 자료(옛 영화 게시물)·카드뉴스 그림·이미지 모음·단상·인스타 두 겹
(CLAUDE.md 에서 옮긴 세부 — 2026-10-14 토큰 절약. 이 모듈의 세부를 바꾸면 여기에 적는다)

- reference 화면 배치 v32(2026-10-14): 카드뉴스 = 카드뉴스 자료(filmposts)·이미지 모음·유튜브 요약 / 자료함 = 단상·영어 에세이(보관)·주제 색인·저장한 조합·주제 지도·인스타 게시물·내용 연결 /
  기록 = 판단 사슬. 초고·문체 장부는 메뉴에서 뺌(#r-drafts·#r-style 칸과 ref_drafts 코드는 남음). 처음 들어오면 '카드뉴스 자료'. 아래 줄은 그 전(v29) 배치.
- reference 화면 배치(병철 요청 2026-10-11): 왼쪽 목록(nav#r-views.rside, 무리: 영어 에세이 공장 = 영어 에세이·초고·문체 장부 / 인스타그램(Meta) = 게시물·내용 연결 /
  카드뉴스 = 영화 게시물(v30)·이미지 모음(v28) / 자료 = 유튜브 요약(v29) / 엮기 = 주제 색인·저장한 조합·주제 지도 / 기록 = 판단 사슬) + 오른쪽 화면(.rmain). 처음 들어오면 '영어 에세이'(reference.js view 기본값).
- 이미지 모음(v28, 병철 요청 2026-10-11 '인스타그램·카드뉴스에 자주 쓰는 배경 이미지, 글 주제·내용과 맞아떨어지는 이미지를 모으는 파이프라인'):
  app/modules/reference/images.py · 표 ref_images(스스로 만듦) · 미리보기 data/ref_images/(640px) · 채택한 원본 data/ref_images/picked/ · 화면 static/ref_images.js(#r-images).
  순서: 주제(주제 색인 ref_themes 또는 직접 적은 글) → free_llm.ask_json 이 영어 검색어 3개(배경이면 BG_STYLES 같은 단순한 배경 모양) → 찾기 Openverse(키 없음,
  license_type=commercial,modification 만) + Pexels(PEXELS_API_KEY)·Unsplash(UNSPLASH_ACCESS_KEY)·Pixabay(PIXABAY_API_KEY) 는 .env 에 키가 있을 때만 → 미리보기 받기 →
  Gemini(무료 통로, 그림을 봄)가 6장씩 한 번에 0~10점 + 이유 + 글자 얹을 빈 자리(그림에 글자·로고 있으면 4점 이하, 429 면 25초 쉬고 한 번 더) → 후보/채택/버림.
  인스타그램·페이스북 게시물 그림은 긁지 않는다. CC BY 류는 attribution(저작자 표시 문구)을 게시할 때 함께.
  API /api/references/images(목록) · POST images/collect(뒤에서, 409=도는 중) · GET images/job · PATCH images/{id} {state} · POST images/{id}/judge · GET images/{id}/thumb|original
  ('/{ref_id}' 보다 먼저 등록해야 함). 하루 한 번: essay_scheduler.run_day 마지막 단계 '이미지' = images.daily(이미지가 적은 주제 2개 × 내용·배경).
  v29(병철 2026-10-12 '인스타그램의 디자인 모음 및 가져오기는 메타가 활용 불가능하니 지워도 될 듯'): '디자인 모음 · 가져오기' 화면(#r-design·#r-import·#r-drop, 이미지 올리기·Ctrl+V)을 화면에서 뺌.
  서버 API(/import·/fetch·/inbox·/design-groups·/watcher)·inbox 자동 가져오기·MCP 도구는 그대로(지운 화면은 커밋 a23f7f9 의 index.html·reference.js).
  '읽어 줘 대기열'(#r-readq)은 영어 에세이 화면 위 칸(#r-readqp)으로 옮김. 찾기·거르기·수집 묶음(#r-filter)·주제 조합(#r-combo)은 '게시물' 화면에만. 좁은 화면은 왼쪽 목록이 위 가로줄로
  v29.5(병철 2026-10-12 '이미지가 겹치는 게 너무 잦다 — 이전 이미지를 뺀 나머지만'): 원인 = 겹침 거르기가 같은 주제·용도 안에서만, 검색은 늘 첫 쪽,
  LLM 이 쉬면 모든 주제가 같은 기본 배경 검색어 → 68장 중 서로 다른 그림 16장. 이제 ① 이미 모은 그림은 주제·용도·상태(버림 포함) 상관없이 다시 안 받음
  (출처 번호 · 미리보기 sha256 · dHash 64비트 해밍 ≤ 6 = 다른 곳·크기로 올라온 같은 사진, ref_images.phash 칸 — Pillow 필요, requirements 에 pillow)
  ② 새 그림이 모자라면 MAX_PAGES(5)쪽까지 넘김 ③ make_queries 가 그 주제에 쓴 검색어를 LLM 에 알려 다른 각도를 받고, LLM 이 없으면 덜 쓴 배경 모양 + 주제에 묶인 글의 영어 낱말
  v29.5.1: 한 번 모으기가 6분 넘게 걸려(미리보기를 한 장씩 받음) '안 돈다'고 보였음 → 미리보기 6개씩 동시에 받기, 찾기 시간 SEARCH_BUDGET_S(150초) 상한,
  collect(progress=…) 가 단계(① 검색어 ② n쪽 찾는 중·새 그림 k/24 ③ Gemini 보는 중)를 _IMG_JOB.stage 로 → 화면에 표시
  ④ 처음 열 때(_conn 첫 호출) 예전 중복은 채택한 것·처음 것만 남기고 후보는 '버림'(fit_reason '중복 — #id 와 같은 그림'). collect 결과에 skipped_seen·pages
- 단상(v29.5, 병철 요청 2026-10-12 '내가 따로 쓴 단상들을 저장하고, 그 문체를 학습해서 초안'): app/modules/reference/musings.py · 화면 static/ref_musings.js(레퍼런스 '내 글 > 단상', #r-musings)
  표(스스로 만듦): ref_musings(title·body·written_on·tags JSON·source 직접/붙여넣기/파일·chars) · ref_musing_rules(category·rule·example·켜짐/꺼짐·created_by) · ref_musing_learns
  넣기: 한 편씩 / 여러 편 '---' 로 나눠 붙여넣기(각 편 첫 줄 '제목: …' '날짜: …') / .txt·.md·.docx 파일. 같은 본문은 거절
  문체(머신러닝 아님): ① 버릇 숫자 style.mean_metrics ② 자주 쓰는 말(단상 둘 이상에 나온 두 어절) ③ 규칙 — free_llm.ask_json 이 단상(최근부터 14,000자)을 읽고 8~14개
  (규칙 + 실제 예문). 다시 배우면 모델이 적은 켜진 규칙만 바꾸고 병철이 적거나 고친 규칙(created_by byeong)·꺼 둔 규칙은 남김. 3편 이상 + 새 단상 3편마다 저절로(뒤에서)
  초안: musings.draft(prompt, 단상|에세이, continue_ids, writer) → 영어 에세이 공장의 무료 작가(essay_writer.pick/_call, 막히면 다음) 가 DRAFT_GUIDE + style_section
  (요약·규칙·버릇 숫자·자주 쓰는 말) + 견본 단상(부탁과 2글자 조각 코사인으로 가장 닮은 것 + 최근 것, 원문) + 이어 쓸 단상을 읽고 씀 → drafts.save_claude_version(form 에세이,
  request_note '[단상 문체 · 형식] 부탁') → '초고' 화면에서 고치고 워드 저장. 단상 규칙은 essay_writer.style_block·ai_engine._style_hint 에도 들어감.
  API /api/references/musings (GET 목록 · POST · /bulk · /file · /style · /learn · /job · /draft · /rules · /{id} PATCH·DELETE) — '/{ref_id}' 보다 먼저.
  MCP musing_style(읽기만, query 주면 닮은 단상 견본). AI 는 단상을 대신 쓰거나 저장하지 않는다
- 영화 게시물(v30, 병철 요청 2026-10-14 '레퍼런스 게시물 구조 — 각각의 LLM 들도 따라야 할 규칙'): app/modules/reference/filmpost.py · 화면 static/ref_filmposts.js(레퍼런스 '카드뉴스 > 영화 게시물', #r-filmposts)
  규칙(filmpost.RULES — 한 곳에만, rules_text()로 모든 지시문에 들어감: 조사·구성 Gemini, 초고 무료 작가, AI 대화 모델 ai_engine._style_hint, Claude 대화창 engine.system_append,
  MCP filmpost_rules): ① 시작은 영화(최근 1년 안 개봉작 또는 평단이 찬사한 고전, 생각할 거리가 많은 것) ② 영화의 생각할 거리(철학적 질문·현실 비판, 근거 장면, 스포일러 표시)
  ③ 그것을 담은 고전 문학·철학 책 인용으로 연결(300자 이하, 책·저자·장/쪽·번역본, 지어내지 않음 — 불확실하면 요약+확신 '하') ④ 음악 = 배경음악이면서 생각할 거리와 맞는 국내 음악
  (가사 옮기지 않음, 실제로 있는 곡만) ⑤ 이미지 = 영화 장면·포스터·앨범 표지·책 표지(출처·크레디트, 저작물이라 게시 전 확인) ⑥ 조사 = Gemini 로 유튜브·웹 글 ⑦ 카드 순서.
  표 ref_filmposts(스스로 만듦): film_title·film_year·film_kind 최신/고전·film_why·film JSON·title·note(병철 관심)·state 후보/진행 중/완성/멈춤/채택/보관·step·tries·error·
  research JSON{videos(note_id)·articles·themes·intent·sources(구글 검색 근거)·queries}·questions·books·music(pick = 배경음악, verified·korean)·images(file = data/ref_images 사본)·
  outline·caption·hashtags·warnings(check_rules)·models·piece_id(ref_pieces 인스타)·decision_note_id.
  단계(step, advance — 서버가 10분마다 essay_scheduler._loop → kick_if_due, 화면 버튼은 kick, MCP 는 ping_server 로 서버에 알림): 조사(ask = Gemini generateContent + tools google_search,
  JSON 모드와 못 켜서 글에서 JSON 꺼냄, groundingChunks → sources. 영화 정보·평단·생각할 거리 후보·평론 글 / yt_search = 유튜브 검색 결과 페이지(키 없음, videoRenderer: 제목·채널·길이·조회수)에서
  제목에 영화 이름이 든 4~60분 해석·리뷰 영상 조회수 순, 채널 겹치지 않게 3편 → youtube store.add(분야 '레퍼런스', created_by ai:google/모델)) → 영상 기다림(최대 WAIT_MIN 90분)
  → 구성(Gemini + 검색: 생각할 거리·책 인용(300자 넘으면 자름)·국내 음악 4곡·그림 바람·카드 6~9·캡션·해시태그, 유튜브 요약 본문+레퍼런스 렌즈를 재료로)
  → 음악·이미지(check_song: 한국 iTunes Search(키 없음) 제목·가수 일치 → 앨범·연도·장르·600px 앨범 표지 + 유튜브 검색 제목 일치 → verified, korean = 가수 한글 또는 K-장르 /
  wiki_film = 위키백과 ko→en 검색 + REST summary 대표 그림(설명에 영화/film) / 예고편 = 유튜브 검색 '예고편' 5분 이하·제목에 영화 이름 → i.ytimg maxresdefault /
  book_cover = Google Books(한국어판 먼저) → Open Library. 그림은 images._save_thumb 로 640px 사본) → 초고(essay_writer 무료 작가 pick/_call, DRAFT_GUIDE + rules_text + style_block,
  카드 '---' 3개 이상·500자 이상 → drafts.save_claude_version(form 인스타, standalone=True — 에세이 없이 카드 게시물만, request_note '[영화 게시물 #id]') → 완성.
  초고 화면에서 '다시 써 줘'를 누르면 tick 이 같은 구성으로 새 판(병철 판·메모 반영). 실패 3번이면 멈춤(쉬는 중·한도는 횟수 안 셈).
  하루 한 번(run_day 마지막 '영화 게시물' = daily): 후보 < 3 이면 suggest(5)(Gemini + 검색, 최신·고전 섞어, 이미 다룬 영화 빼고), 진행 중이 없으면 후보 하나 시작. 끄기 .env ORCHESTRA_FILMPOST_AUTO=0.
  채택·보관은 화면에서만(채택 = 완성만, 병철 결정 note). AI 는 save_filmpost_part 로 칸만 고침(인용 300자 초과·확인 안 되는 음악 거절, 상태 못 바꿈).
  API /api/references/filmposts(GET 목록·규칙·job·can · POST 시작 · /suggest · /job · /tick · /{id} GET·PATCH(state·basis·note·music_pick)·DELETE · /{id}/begin · /{id}/redo {step} ·
  /{id}/image/{n}) — '/{ref_id}' 보다 먼저. MCP filmpost_rules · list_filmposts · get_filmpost · start_filmpost · save_filmpost_part (AI 대화 CORE 에 앞의 넷)
  v30.1~v30.6: ask 는 검색 429/400 이면 그 모델만 _SEARCH_COOL(1h/24h) → 다른 모델로 검색 → 그래도 안 되면 검색 없이(JSON 모드). 403/404/429/5xx 는 Y._cool 후 다음 모델.
  검색 근거(grounded) 없이 쓴 답의 글 주소·책 출처는 지우고 '확인 안 됨'. 최신 후보는 recent_pool(위키백과 '{y} in film'·한국 박스오피스 1위 목록·한국 영화 목록, 연락처 UA)로 거르고
  연도가 [올해-1, 올해] 밖이면 버림. 쉬는 중·한도·429·바쁩니다 는 실패 횟수에 안 셈.
  v30.7 웹 글(키 없음): _step_research 가 먼저 read_articles(['영화 X 평론', 'X 해석 철학 의미', '<영문 제목> film review essay']) — web_search = DuckDuckGo HTML(POST html.duckduckgo.com/html,
  a.result__a 의 uddg) → 안 되면 Bing(li.b_algo h2 a), 유튜브·SNS 제외 → reading.fetch_web_text 로 본문 400자 이상인 5편 읽어 RESEARCH_PROMPT '찾아 읽은 글'에 넣음.
  검색 근거가 없으면 실제로 읽은 글 주소만 남기고, 답에 빠진 읽은 글은 read=True 로 덧붙임(화면 '본문 읽음'). research.web_read 에 읽은 목록.
  v30.8: 확신 '하' 인용은 요지로 내림(unverified_quote) · 음악 카드는 확인된 배경음악으로 바꿈 · 포스터는 제목이 영화와 같은 위키 문서만(시상식 그림 막음) ·
  책 표지 원제·저자 성으로 · 앨범 표지 못 찾으면 곡 영상 대표 그림 · 무료 작가가 모두 막히면 Gemini 가 초고 · research.web_log(엔진별 검색 결과 수)
  v30.9(병철 2026-10-14 같은 규칙 다시 — '다 채워'): ① 인용 원문 확인 verify_books — 인용마다 original(원어 또는 널리 쓰이는 영어 번역 그대로)을 받고
  그 조각(앞·가운데·뒤 36자, 글자·숫자만)이 구텐베르크 전문(gutendex, 키 없음, 저자 성 일치) 또는 웹 검색("앞 8단어")으로 찾은 글 본문에 있으면 check 확인됨·확신 상·verified_url.
  못 찾으면(확신 상이 아니면) 요지로 내리고 repair_quote(Gemini 에게 같은 책의 실제 대목 2~3개 → 확인된 첫 대목으로 인용 채움, 카드의 '(요지)'도 바꿈).
  상인데 못 찾음 = check '못 찾음' 경고(판본 차이). ② 음악: 확인되는 국내 곡이 하나도 없으면 repair_music(Gemini 6곡 × 2번, 못 찾은 곡은 빼라고 알림)
  ③ 초고 검사 draft_problems — 따옴표(" “ 「 『) 속 18자 넘는 문장은 책 인용·원문·근거 장면·곡 이름에 있어야 함(지어낸 인용이면 그 초고 버리고 다음 작가),
  영화 제목·배경음악 곡 제목이 있어야 함 ④ 조사에 영화 위키백과 문서 본문(wiki_film_text, 한국어→영어, 같은 해 ±1 영화만)을 읽은 글 맨 앞에
  ⑤ DuckDuckGo GET 도 시도 · 확인할 때 페이지는 태그만 지운 전체 글자(_page_text), 구텐베르크 저자는 음역 차이를 넘게(_same_name), 책마다 check_log · MCP check_quote(원문·책·저자 → found·log)
  v30.9.1: 노트북 서버의 httpx 요청에 DuckDuckGo 가 0건 → urllib GET(_ddg_get)을 먼저, Bing 결과의 bing.com/ck 건너가기 주소를 진짜 주소로 풂(_bing_real — 안 풀면 모든 결과가 한 주소로 겹쳐 1편만 읽혔음)
  v30.9.2~3: 인용 확인 순서 = Google Books 본문 검색("앞·가운데 7단어", 그 저자의 책이 나오면 확인) → 위키인용집(en·ko) → 웹 검색 → 구텐베르크 → 웹 검색(가운데).
  웹 검색(DuckDuckGo·Bing)은 노트북 IP 에서 빈 쪽·1건만 주는 때가 많아 API 를 먼저. MCP check_quote 는 quick(웹 글 2편까지, 노트북 연결 60초 제한)
  v30.9.4: 위키문헌(en, 저작권 끝난 번역본) 본문 검색 추가 · Google Books 429 면 4초 뒤 한 번 더(.env GOOGLE_BOOKS_API_KEY 가 있으면 씀, 없어도 됨) · 확인용 검색은 SNS 요약문도 증거로
  v30.9.5: 같은 문장 판정 = 조각 셋 중 둘 이상(_win_ok) — 위키문헌·위키인용집은 검색에 걸린 문서의 그려진 글자(action=render — 위키문헌 장은 Page: 를 끌어와 raw 에 본문이 없음)까지 맞춰 봄(앞부분만 같은 다른 번역본을 확인으로 치지 않게)
  v30.9.6: 앞 단계부터 다시 한 게시물의 초고 — drafts.save_claude_version(ai_redo=True)는 병철이 손대지 않은 AI 초고(상태 초고·마지막 판 AI)에 새 판을 더함. 병철이 고치는 중이면 덮지 않고 끝냄
  v30.9.7: 확인용 쪽 읽기는 urllib 먼저(위키미디어가 노트북의 httpx 요청을 403 으로 막음), 영어 구절은 Bing 영어 시장(en/US)으로
  v30.9.8: 초고 검사에 한자·일본 글자 섞임(예: Gemini 의 '全体주의') 추가, DRAFT_GUIDE '한국어로만' · 마지막 Gemini 초고는 검사에 걸리면 걸린 점을 알려 주고 한 번 더
  v30.9.9: Gemini 연결 끊김·읽기 시간 초과(상태 0)는 그 단계를 실패로 끝내지 않고 다음 Gemini 모델로(식히지 않음), 한 번 부르기 7분 상한(구성이 10분 멈춘 뒤 실패했음)
  v30.9.10: 확인된 국내 곡이 있으면 못 찾은 후보는 음악 목록에서 빼고 research.music_dropped 에(화면 경고가 가짜 곡으로 차지 않게, save_filmpost_part 도 같음) ·
  책에 title_en(원제) — Google Books 가 한도(429)일 때 Open Library 가 원제로 표지를 찾게 · research.media_log · 원문(영어)으로 확인한 한국어 인용에 출판 번역자 이름(예: 김선형)만 적혀 있으면 '원문에서 옮김 (출판 번역: … — 문장은 다를 수 있음)'으로 (AI 가 옮긴 문장을 번역자 문장처럼 쓰지 않게)
  v30.9.11: 영화 장면(예고편 대표 그림)에서 같은 이름의 뮤지컬·연극·리뷰 영상과 다른 해(±1 밖) 영상을 뺌 ⑥ save_filmpost_part 는 결과를 짧게(바뀐 칸·경고), 책 인용엔 original 필수 → check '대기' → 서버 tick 이 먼저 verify_pending,
  음악·카드를 고치면 음악 카드가 배경음악과 맞게, 채택·보관은 못 고침 ⑦ MCP redo_filmpost(id, 조사|구성|음악·이미지|초고) — 고친 칸을 살리려면 음악·이미지부터
  ⑧ 서버 지킴이(mcp_server._server_watchdog): 데스크톱 앱이 켜져 있으면 5분마다 서버를 보고 꺼져 있으면 apply_update.restart_server
  (stop.bat 이 data\server_off 를 남기면 켜지 않음, serve.py 가 켜질 때 지움, 업데이트 중·3분 안에 다른 지킴이가 켰으면 건너뜀, .env ORCHESTRA_SERVER_WATCHDOG=0 끄기)
- 카드뉴스(v31, 병철 요청 2026-10-14 '레퍼런스 칸에서 실제로 인스타그램 카드뉴스를 — 이미지, 이미지 위의 글, 하단의 설명, 음악 삽입까지. 안 되면 복사·약간 수정으로 간단히 올릴 수 있게'):
  app/modules/reference/cardnews.py · 화면 static/ref_cardnews.js·ref_cardnews.css(영화 게시물 상세의 [카드뉴스 만들기] → 따로 띄운 작업대 — 목록이 몇 초마다 다시 그려져도 고치던 칸이 안 지워지게)
  · 표 ref_filmpost_cards(fid·settings JSON{version, handle, credits, cards:[{tpl 표지|글|인용|음악|마무리, img 그림 번호|없음, pos 아래|가운데|위, dim 0~0.85, head, body}]}·rendered JSON{files, caption, music, export_dir})
  그리기 = Pillow 1080×1350(4:5) PNG: 초고(가장 최근 판 또는 고른 판)의 '---' 카드 → plan(첫 카드 표지=포스터, 따옴표 인용+책이 맞으면 인용=책 표지+명조 인용문+해설,
  배경음악 제목이 든 카드 음악=앨범 그림, 마지막 마무리, 나머지 글=예고편 장면을 돌려 씀) → 카드마다 병철 설정으로 덮어씀 → 공통 장식(계정 표시·n/N·스포일러 띠·그림 출처 줄).
  배경 그림은 원본 주소에서 큰 그림을 받아 data/cards/_src(미리보기 640px 는 흐림), 유튜브 4:3 그림의 검은 띠는 잘라냄. 글이 넘치면 글자를 줄이고 그래도 넘치면 줄임표.
  글꼴: .env ORCHESTRA_CARD_FONT(·_BOLD) → config/fonts/*.ttf·otf → 윈도우 맑은 고딕(굵게)·바탕(인용) → Noto CJK.
  결과 data/cards/<id>/card_01.png… · caption.txt(초고 캡션 + 🎵 배경음악 줄 + 해시태그 + 그림 출처) · cards.zip(+music.txt).
  음악: 인스타 음악은 앱 안 허가 음원에서만(웹·공식 게시 API 에 음악 넣기 없음, 다른 음원을 영상에 넣으면 저작권으로 막힘) → '앱에서 음악 추가 → 검색어' 안내·복사.
  올리기: 공식 게시 API 는 공개 주소 그림만 받아 노트북 그림은 못 올림 → zip 받기 / 구글 드라이브 동기화 폴더(X:\내 드라이브\orchestra_cards, .env ORCHESTRA_CARDS_DIR)로 보내기
  (없으면 C:\orchestra\exports\cards — .gitignore, 탐색기 창을 엶) → 휴대폰 인스타 앱에서 여러 장 + 음악 + 캡션 붙여 넣기.
  API /api/references/filmposts/{id}/cards (GET 계획·설정·결과 · PUT 설정 · POST /render · POST /export · GET /file/{card_NN.png|cards.zip|caption.txt}?dl=1). MCP render_cardnews.
  같이 고침: 음악 확인이 '…- Topic' 채널이면 누구 곡이든 통과하던 것(김광진 「태어나줘서 고마워」가 박정민의 같은 제목 곡으로 확인됨) → 가수 이름이 제목·채널에 있어야 함.
  영화 장면은 예고편 대표 그림(채널이 얹은 글씨가 많음) 대신 유튜브가 영상에서 뽑아 둔 장면 1·2·3(maxres/sd/hq{n}).
- reference: 인스타 인기 게시물을 '디자인'과 '내용' 두 겹으로 저장하고, 디자인끼리 모으고, 다른 주제끼리 내용을 이어 새 게시물로 재조립한다
  - 주제: 영화 · 철학 · 음악 · 책 (db.REF_TOPICS). Meta가 3일마다 주제별 인기순 10개(총 40개)를 JSON 으로 준다
  - 코드: app/modules/reference/ — collect.py(JSON·엑셀 수집), store.py(저장·검색·무작위 조합), links.py(디자인 모음·내용 연결·연결 조합),
    reading.py(웹 글 읽기·저장), themes.py(내용 주제 색인·저장한 조합·주제 지도), router.py
  - 테이블 refs(design_desc·content_desc·keywords·rank·batch·seen_count·medium·site 등) · ref_axes · ref_links(design/content/insight) (스키마 v6, v8)
  - 수집: C:\orchestra\inbox\<수집일>\ 에 .json(통합 1개 또는 주제별 여러 개, 파일 이름으로 주제 짐작) + 이미지. 양식 inbox\_양식\목록.json.
    Meta 다운로드 링크: 화면 '링크로 받기' / MCP fetch_meta_links / tools/fetch_meta.py (collect.fetch_to_inbox). JSON 붙여넣기도 됨
    자동 가져오기(watcher.py): 서버가 켜져 있으면 5분마다 ① 다운로드·문서 폴더(.env ORCHESTRA_WATCH_DIRS)의 Meta JSON(이름+내용 검사, 7일 이내)을
    inbox\<받은 날짜>\ 로 옮기고, Google Drive 동기화 폴더(ORCHESTRA_DRIVE_DIR, 없으면 X:\내 드라이브\orchestra_meta 자동 탐색)에서는
    복사만(data\drive_seen.json 으로 중복 방지) ② 1분간 안 바뀐 묶음을 가져옴. 오류 시 _가져오기_오류.txt, 끄기 .env ORCHESTRA_AUTO_IMPORT=0
    가져오면 inbox\_가져옴\ 으로 옮김
    who=meta 로 저장, 새로 들어오면 meta/수집 note. 이미 있는 게시물(같은 링크·이미지)은 새로 만들지 않고 순위·재등장 횟수만 갱신
  - 인스타그램 직접 수집(instagram.py): 공식 Graph API 해시태그 인기 게시물(top_media). .env IG_USER_ID·IG_ACCESS_TOKEN 이 있으면
    watcher 가 IG_COLLECT_DAYS(기본 3)일마다 주제별 좋아요 순 10개 + 이미지를 inbox 로 모아 가져옴. 해시태그 config/instagram_hashtags.json(7일 30개 한도)
    config 의 "계정"(주제별 지켜볼 프로페셔널 계정)은 비즈니스 디스커버리로 최근 30일 게시물을 후보에 더함(게시자 이름 남음).
    설정 방법 config/인스타그램_API_설정방법.txt. 캡션 해시태그 → 키워드. 디자인·내용 설명은 Claude가 채움
  - 연결: 가져올 때 자동 계산(links.update_links) — 글자 2~3조각 TF-IDF 코사인 + 키워드 자카드. 내용 연결은 서로 다른 주제끼리만
    자동 연결은 글자가 겹쳐야 찾으므로, 뜻으로 이어지는 연결은 Claude가 MCP add_insight_link 로 이유와 함께 단다(조합에서 더 무겁게 쓰임)
  - 디자인 모음: links.design_groups (대표 뽑기 방식, 줄줄이 이어지는 거대 묶음 방지)
  - 조합: links.linked_combination(연결을 따라, 이유·디자인 참고 포함) / store.make_combinations(무작위). 서로 다른 주제 3개 이상 × 주제당 1~2개
  - 이미지 사본은 data/references/ (git 제외, 개인 참고용, 외부 공유 금지)
  - 글(스키마 v8): refs.medium = 게시물 | 글. 글 = Claude 가 읽은 웹 인문학·철학 글 (source='web', site=실린 곳).
    원문 전체는 저장하지 않는다: 링크 + Claude 가 쓴 요약(content_desc) + 300자 이하 인용(caption) + 키워드
    reading.py: fetch_web_text(노트북에서 본문 뽑기, 표준 라이브러리) / save_reading / 읽어 줘 대기열(data/reading_queue.json)
    읽을 곳 config/reading_sources.json (20곳, 2026-09 영화·음악·책 사이트 추가). 브라우저: 크롬 확장은 미연결, 데스크톱 앱 브라우저 창으로 읽을 수 있음(사이트마다 허용)
    정기 작업: 'orchestra 인문학 글 읽기 (매일)' → v21부터 '영어 에세이 검토'(새 주제 제안·대기열만, 직접 수집 안 함) / 'orchestra 레퍼런스 정리 (3일마다)' 는 가져오기·설명·색인·조합만(읽기 없음)
    정기 작업은 노트북 도구(orchestra-memory)를 쓰므로 반드시 '이 컴퓨터 필요'(requires_local_device)로 만든다 — 클라우드 전용이면 도구가 없음
    reading_plan: recent_readings 80개(주소 포함, 다시 읽지 않게) · readings_by_topic
  - 내용 주제 색인(themes.py): ref_themes(이름·설명·큰 주제) · ref_theme_items(게시물/글 ↔ 주제, 이유, 비중 1/0.5)
    종류(영화·철학·음악·책)=매체, 주제=무엇을 말하나. 서로 다른 종류가 3개 이상 모인 주제 = '글감'
  - 저장한 조합: ref_combos(제목·종합 설명 synthesis·글쓰기 방향 angle·상태 후보/채택/보관) · ref_combo_items(구성품 + 역할 role) · ref_combo_themes
    채택·보관은 화면 버튼에서만(채택은 byeong 결정 note). Claude 는 save_combination / describe_combination
  - 주제 지도: themes.graph → 화면 static/ref_index.js (cytoscape, 중심을 고르면 동심원). API /api/references/themes·saved-combos·map·reading
  - MCP: reading_plan, fetch_web_text, save_reading, list_themes, view_theme, set_theme, merge_themes, index_reference,
    list_unindexed_references, save_combination, describe_combination, list_saved_combinations
  - 초고와 문체 장부(v15, drafts.py·style.py, 화면 static/ref_drafts.js '초고'·'문체 장부'): 병철 요청 2026-09
    하루 한 편: 조합(글감) → 에세이·칼럼(2,000~3,000자) → 같은 내용을 인스타 게시물(카드 5~10장, 카드 사이 '---', 마지막 '캡션:')로 다시 엮음 = 글 두 편
    ref_pieces(form 에세이/인스타, 인스타는 parent_id=에세이, status 요청/초고/고치는 중/다 고침/보관, rewrite_requested) ·
    ref_piece_versions(n, author claude/byeong — 번갈아 쌓임. 병철 판은 Claude 가 정리(reviewed_at)하기 전까지 같은 줄을 고쳐 씀) ·
    ref_piece_comments(quote = 고른 부분, comment, 열림/반영/닫힘) · ref_style_rules(문체 장부: form 비면 공통, category, rule, examples, evidence, source, 켜짐/꺼짐)
    Claude 는 '요청'된 글이나 병철이 '메모대로 다시 써 줘'를 누른 글에만 새 판을 씀(고치는 중인 글을 덮지 않음). 새 판을 쓰면 열린 메모는 '반영'
    학습 = 머신러닝이 아님: style.compare 가 Claude 판과 병철 판을 문장 단위로 맞춤(같음/고침/나눔/합침/지움/보탬, 고친 문장은 어절 단위),
    치환 쌍(자주 바꾼 말), 버릇 숫자(문장 길이·끝맺음·~것이다·접속어·강조어·얼버무림·1인칭·피동 등). '고친 정도' edit_ratio 추이가 내려가면 가까워지는 것
    Claude 정기 작업 'orchestra 초고 쓰기 (매일)' → v21부터 '초고 검토': draft_plan → reviews(style_diff → add_style_rule/reinforce_style_rule → mark_style_reviewed)만.
    새 글·다시 쓰기는 무료 모델 작가(아래 '영어 에세이 공장')
    병철은 화면에서: 조합 카드 [초고 요청]/[초고 보기], 두 칸(Claude 초고 | 내가 고친 글) 나란히, 글자 골라 메모, 저장·다 고침·다시 써 줘·보관, 비교,
    문체 장부(규칙 켜기/끄기·직접 적기, 버릇 숫자, 자주 바꾼 말, 추이)
    MCP: draft_plan, get_draft, save_draft, style_profile, style_diff, add_style_rule, reinforce_style_rule, mark_style_reviewed

## v32 카드뉴스 자료 (병철 요청 2026-10-14)
병철의 말: '결국 내가 만들고 싶은 것은 인스타그램 카드뉴스야. 배경사진, 글, 음악이 필요해. 글의 구조는 영화로 시작해서 비슷한 주제의 애니, 책(철학 혹은 인문학)
… 인디음악에서 시작해서 비슷한 주제인 서정적인 시, 소설, 산문 등의 문학으로 끝맺을 수도 있어. 네가 도와줘야 하는 것은 내가 글을 쓸 수 있도록 … 자세한 설명 … 그에 걸맞는
이미지(인공지능 느낌이 나지 않는)를 찾는 거야. 초고 같은 것은 필요없어. LLM 들 전부 이 정보를 찾도록 다시 구축해줘.'
- 영화 게시물 → '카드뉴스 자료'. 표 ref_filmposts 는 그대로 + 칸 seed_kind(영화·음악, 기본 영화)·seed_artist·dossier(JSON)·links(JSON) — _conn 이 ALTER 로 한 번 더함(옛 자료 보존).
- 단계 STEPS = 조사 → 영상 기다림 → 엮기 → 음악·이미지 → 끝. 옛 이름 LEGACY_STEPS(구성→엮기, 초고→끝). 초고 단계(DRAFT_GUIDE·_step_draft)는 지움 — AI 는 글을 쓰지 않음.
- RULES 9개(목적·시작점·영화 설명·음악 설명·엮기·인용과 저작권·이미지(AI 금지)·배경음악·조사) — rules_text() 를 Gemini·AI 대화(engine·ai_engine)·MCP 가 모두 읽음.
- 조사: 영화 = RESEARCH_PROMPT(작품 정보·반응·생각할 거리·평론·의도) / 음악 = RESEARCH_PROMPT_MUSIC(곡·가수 위키·인터뷰 영상, 가사 원문 금지).
- 엮기(_step_link): LINK_PROMPT(영화) — dossier{overview, plot, plot_spoiler, scenes[], context, reception, intent} + links(애니 1~3 · 책(철학)/책(인문학) 1~3, 필요하면 문학)
  / LINK_PROMPT_MUSIC — dossier{overview, artist, album, lyrics_reading(원문 없이), sound, intent, reception} + links(시·소설·산문 2~4, 저작권 끝난 시만 몇 행 인용).
  link = {kind, title, title_en, creator, year, where_to_read, about, meet, differ, quote, original, translator, where, summary, confidence, for_card}. 애니 말고는 verify_books 로 원문 확인.
  + music 후보 + photo_keywords(실제 사진 검색어).
- 음악·이미지(_step_media): 곡 확인(check_song) + 공식 가사 페이지 lyrics_links(벅스·멜론·지니·바이브 곡 쪽을 웹 검색으로 — 가사는 옮기지 않음).
  그림: 영화 = 포스터(위키)·예고편 장면 / 음악 = 앨범 1200px·곡 영상 장면·가수 사진(위키) / 엮은 작품 = 애니·영화 포스터(work_poster)·책 표지·작가 사진(link=작품 제목) /
  분위기 '사진' = images.collect(queries=photo_keywords) 에서 fit≥5·ai_like=0 만. images.py: Openverse category=photograph, AI_WORDS 로 AI 그림 거름, 판정에 ai_like(같으면 fit≤1).
- check_rules: 설명 빈칸 · 엮기 종류(영화=애니+철학/인문학 책, 음악=시·소설·산문) · 인용 확인 · 음악 · 가사 링크 · 그림 · 사진.
- daily(run_day 의 유일한 일 — 에세이 모으기 멈춤): 후보 < 4 면 suggest(6, '섞어' 영화+인디음악, 음악은 check_song 으로 실재 확인), 진행 중이 없으면 영화·음악 번갈아 하나 시작.
- API: POST /filmposts {film, year, note, seed_kind, artist} · POST suggest {kind 섞어·영화·음악·최신·고전} · redo {step 조사·엮기·음악·이미지}.
  MCP: filmpost_rules · list/get_filmpost · start_filmpost(seed_kind, artist) · save_filmpost_part(questions·links·music·dossier·title, books→links) · check_quote · redo_filmpost · render_cardnews.
- 카드뉴스 그림 v32(cardnews.py · ref_cardnews.js): 초고 대신 병철이 쓴 카드. 처음 열면 skeleton(p) = 표지 → 생각(쓸 거리 = 생각할 거리) → 엮은 작품마다 한 장(인용 있으면 '인용' 틀,
  쓸 거리 = about·meet·differ) → 음악 → 마무리, 머리말·본문 빈칸. 설정 ref_filmpost_cards.settings = {v:32, cards:[{tpl, head, body, img, link, pos, dim, spoiler, hint}], caption, hashtags, handle, credits}
  (v31 의 초고 기준 설정은 버림). 글이 빈 '글'·'마무리' 카드는 안 그림(rendered.index = 그린 카드 번호). 인용 틀 = links[link].quote(확인된 번역) + 표지 + 병철 본문은 해설.
  작업대: 카드 더하기·빼기·옮기기·틀·인용 작품·배경·위치·어둡게·스포일러, 캡션·해시태그 직접 씀 → 저장/그리기 → 완성 캡션(캡션+배경음악+해시태그+그림 출처) 복사·zip·드라이브.

## v32.1 줄글 참고 글 · 자료 대화창 (병철 2026-10-15)
병철: '내가 참고할 수 있게 긴 줄글로 알려줘, 다 종합해서 … 카드뉴스 자료란에 내가 추가적으로 요청하는 자료 알려줄 수 있도록 채팅창도 … 항상 기본값은 줄글'.
- RULES 10 '기본은 줄글' — 모든 AI 가 병철에게 보이는 자료·답은 문단 줄글(목록·표는 병철이 원할 때만). chat/engine.py 지시문에도.
- 단계 STEPS 에 '줄글'(음악·이미지 뒤): _step_brief — _material_text(p)(시작점·dossier·장면·생각할 거리·엮은 작품(확인된 인용만 인용, 나머지 요지)·음악·그림·조사)를
  BRIEF_PROMPT 로 Gemini(검색 없이 — 자료 밖 사실 금지) 4,000~7,000자 줄글 → _plain_prose(머리·글머리표 걷음) → 칸 brief·brief_at. 1,500자 미만이면 실패로 다시.
  화면 상세 맨 위 '참고 글'(복사), 바탕 자료(①~⑤)는 접힘. '줄글 다시' 버튼 = redo('줄글'). MCP save_filmpost_part(part='brief') 로 Claude 가 직접 써도 됨.
- 자료 대화창: 표 ref_filmpost_chat(id, fid, q, a, state 대기/도는 중/완료/실패, who, sources, error, appended). POST /filmposts/{fid}/chat {q} → 뒤에서 _chat_answer
  (CHAT_PROMPT = 규칙 + 자료 + 참고 글 앞부분 + 앞선 대화 4개 + 질문, Gemini 구글 검색, 줄글). Gemini 혼잡·한도면 '대기'로 두고 tick(10분)이 chat_pending 으로 다시.
  /chat/{cid}/retry · /append(답을 참고 글 끝에 '(더 찾아본 것 — 질문)' 으로 덧붙임) · DELETE. get() 에 chat. MCP ask_filmpost(질문 넣기) · answer_filmpost(Claude 가 답).
  화면: 상세 맨 아래 대화창(Ctrl+Enter), 목록이 다시 그려져도 쓰던 질문·포커스 유지, 답을 기다리는 동안 5초마다 새로 봄.

## v32.3 내 이미지 올리기 · 사진 위 글 · 글꼴 고르기 (병철 2026-10-15)
병철: '내가 따로 저장한 이미지들을 업로드 할 수 있도록, 그 이미지 위에 텍스트 넣을 수 있도록 … 그 글꼴도 선택할 수 있게'.
- 올리기: POST /filmposts/{fid}/myimages {files:[{name, data(base64), credit}]} (화면은 한 장씩) → filmpost.add_my_images: EXIF 돌림 반영,
  원본 2400px → data/cards/_src/mine_<sha>.jpg, 미리보기 640px → 이미지 모음 폴더 같은 이름. 자료 images 끝에 {kind '내 이미지', mine, src_file, credit}.
  PATCH /myimages/{n} {credit,title} · DELETE /myimages/{n}(자료에서만 뺌, 파일은 남김 — cardnews.shift_images 가 카드의 그림 번호를 당김).
  '음악·이미지 다시' 를 해도 mine 그림은 남음. cardnews._src_image 는 src_file 먼저. 출처 줄은 병철이 적은 credit 만.
- 빈 자료: POST /filmposts {…, manual:true} → 칸 manual=1, 바로 '완성'(조사 없음·규칙 점검 없음) — 화면 '자료 찾기 없이 (내 이미지·글로만)' → 작업대가 바로 열림.
- 틀 '사진 글'(_tpl_photo): 그림 위에 머리말·본문, 위치·어둡게 + 글꼴·크기(작게·보통·크게·아주 크게)·정렬(왼쪽·가운데·오른쪽)·색(흰색·검정·노랑 — 검정이면 그림을 밝게 깖).
  '글'·'마무리' 도 글 모양을 고르면 사진 글 틀로 그림. 글이 다 비면 사진만.
- 글꼴: cardnews.font_list() — data/fonts(병철이 올린 글꼴) · config/fonts · 내 글꼴 폴더(%LOCALAPPDATA%\Microsoft\Windows\Fonts) · 윈도우 글꼴 폴더(한글 글꼴 이름만)
  에서 '가한' 이 실제로 그려지는 글꼴만. id = '파일이름#번호'. 카드 font(카드마다) · settings.font(모든 카드). GET/POST /api/references/cardfonts,
  /cardfonts/{id}/sample(글꼴 미리 보기 그림). 글꼴 올리기는 .ttf·.otf·.ttc, 한글 없으면 거절.
- 한 장 미리 보기: POST /filmposts/{fid}/cards/preview {card, n, total, settings} → JPEG(저장 안 함). render 는 _ctx·_draw_card 로 나눔.
- v32.4 (병철 2026-10-15 '머릿글과 본문의 크기를 각자 조절 · 상단 중단 하단에 각각 글을 삽입'): 사진 글 = 상단·중단·하단 칸마다 머리글·본문
  (카드 칸 top_head·top_body·mid_head·mid_body·bot_head·bot_body, 예전 head/body 는 '글 위치' 칸으로). 크기는 head_size·body_size 따로(아주 작게~가장 크게 8단계, 예전 size 는 둘 다).
  칸이 여럿이면 높이를 나눠 쓰고 사진을 고르게 어둡게. 화면은 사진 글에서 '글 위치' 대신 세 칸을 보여 줌.

## v32.5 릴스 영상 (병철 2026-10-15 '릴스도 만들 수 있도록 영화를 대표할 짧은 영상도 준비해줘')
- app/modules/reference/reels.py · 화면 static/ref_reels.js(자료 상세 [릴스 영상 만들기] → 따로 띄운 창, ref_cardnews.css 의 rl-*).
- 재료: 자료 그림의 page_url 이 유튜브인 것(예고편·곡 영상) + research.reel_sources(예고편·영상 더 찾기 = filmpost.yt_search, 붙여 넣은 주소 = oEmbed).
- 대표 장면: 표 ref_reel_hints — Gemini 가 유튜브 주소를 직접 보고(HINT_PROMPT, filmpost.ask parts=file_data) 5~15초 구간 4개(글자 화면·결말 피함, spoiler 표시).
- 만들기: 표 ref_filmpost_reels(대기→만드는 중→완료/실패), 한 번에 하나(_LOCK). yt-dlp download_ranges 로 구간(앞뒤 1초)만 → ffmpeg(imageio-ffmpeg):
  '전체'=흐린 같은 영상 위 원래 비율, '꽉'=가운데 자르기, 1080×1920·30fps·H.264, 빠르기 0.5~1.5, 서서히(fade), 소리 끄기(-an).
  글 = text_layer(카드뉴스의 SIZES·COLORS·글꼴·상단·중단·하단, 인스타 화면 위 230px·아래 420px 피함, 글 뒤 반투명 띠) + 아래 출처 줄. 결과 data/reels/<fid>/reel_<id>.mp4.
- 최대 60초. requirements.txt 에 yt-dlp · imageio-ffmpeg (업데이트 적용 때 깔림). 유튜브가 바뀌어 받기가 실패하면 yt-dlp 를 올려야 함(pip install -U yt-dlp).
- v32.6 (병철 '4:5 규격에 맞게 … 해상도도 좋지 못하고, 옆에 다른 영상들이 같이 나오는게 이상해 … 릴스겸, 게시물겸 … 화질과 규격, 특정 구간의 영상만'):
  출력 4:5 1080×1350(RW,RH), 흐린 배경 모드 없앰 → '꽉'(4:5 로 자름, crop_x·crop_y 0~1, zoom 1~3) · '검은 바탕'(원래 비율 + 검은 띠).
  구간 불러오기 = 표 ref_reel_clips: 고른 구간 앞뒤 MARGIN(4초)까지 format_sort res:2160 로 가장 좋은 화질 → H.264 crf14 mp4(clip_<id>.mp4, 화면 재생용·만들기 원본).
  화면: 유튜브 미리 보기(끝나면 다른 영상이 뜸) 대신 받은 조각을 직접 재생 — '지금 = 시작/끝', 0.1초 이동, 구간만 재생, 원본 위 4:5 네모, 옆 캔버스가 4:5 결과를 실시간으로.
  만들기: 조각에서 -ss 정확히 잘라 crop→lanczos 1080×1350, libx264 slow crf16 High, 30fps, 소리 192k. 영상 보는 칸은 목록 새로 고침 때 다시 그리지 않음.

## v32.7 — 릴스 소리 켬/끔·mp3 (2026-10-15)
병철 '소리가 onoff가 무의미해, 소리는 어찌해도 off만 되는데? mp3다운로드하면 mp4가 나오고.'
- 원인: 소리 칸이 둘(미리 보기 '소리 들으며 보기' = 구간만 재생에만 적용, 결과 '소리 끄기' = 기본 체크)이라 미리 보기를 켜도 결과는 늘 소리 없음. mp3 받기는 없었고 '받기'는 mp4 뿐.
- 소리 칸을 하나의 설정(form.mute)으로: 화면 두 곳의 '소리 켬'·'원본 소리 넣기', 재생 막대 스피커 단추가 서로 같이 움직이고 미리 보기 영상에 바로 반영. 기본은 소리 켬(mute false). MCP make_reel 의 mute 기본도 False.
- '소리만 받기 (mp3)': GET /filmposts/{fid}/reels/{rid}/audio → reels.audio_path — 소리를 넣은 영상이면 그 소리, 소리 끄고 만든 영상이면 받아 둔 조각(없으면 새로 받음)에서 같은 구간(빠르기·서서히 반영)을 libmp3lame 320k 로. reel_{rid}.mp3 로 저장, 지우기·다시 만들기 때 같이 지움.

## v32.9 — 조사 영상: 해석 · 비하인드 · 흐름 (2026-10-15)
병철 '하나의 게시물 혹은 릴스를 만들 때, 더욱 풍부한 유튜브 리뷰 내지는 해석 영상, 게시물의 구조 흐름을 만드는데 도움이 될 수 있도록 하는 영상을 찾도록 해.'
- 예전: 검색어 3개 → 조회수 순 3편 (줄거리 몰아보기·리액션이 올라오고, 흐름 참고 영상은 따로 없었음).
- filmpost._pick_videos: 역할 셋(해석 3 · 비하인드 1 · 흐름 2, 합 5편, 합계 150분 안)으로 검색어를 따로(한국어 + 원제 영어 + 감독 이름),
  점수 = 역할 말 + 길이(8~35분) + 조회수(로그) − 몰아보기·결말포함·리액션·쇼츠·예고편. 채널 겹치지 않게.
- 유튜브 요약에 넣을 때 메모(ROLE_LOOK)가 역할마다 다름 — 흐름 영상은 '어떻게 열고·어떤 순서로 끌고 가·어떻게 맺나'를 구간별로.
- _video_material 에 역할 + 흐름 영상의 구간 순서, _material_text 에 영상 자료(예전엔 줄글·대화에 빠져 있었음), 줄글 순서에 '흐름 참고' 대목.
- 이미 만든 자료: [해석·흐름 영상 더 찾기] (POST /filmposts/{fid}/videos/more, MCP more_filmpost_videos) — 있는 영상·채널은 건너뜀.
