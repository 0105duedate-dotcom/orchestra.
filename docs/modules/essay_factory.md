# 영어 에세이 공장
**v32(2026-10-14) 멈춤·보관**: 병철 '현재 모아둔 에세이는 남기지만 더 이상 수집하지는 말고, 자료함에만 보관하자'. essay_scheduler.run_day 는 이제 카드뉴스 자료(filmpost.daily)만 돈다.
화면 '자료함 > 영어 에세이 (보관)' — 작업 버튼·초고 작가 칸은 숨김, 모은 글 목록만. 아래는 멈추기 전의 기록.
(CLAUDE.md 에서 옮긴 세부 — 2026-10-14 토큰 절약. 이 모듈의 세부를 바꾸면 여기에 적는다)

- 영어 에세이 공장(v21, 병철 요청 2026-10-10): 예전엔 Claude 가 글 찾기·색인·초고를 다 했지만, 이제 모으기 → Jev 분류 → 조합 → 무료 모델 초고 → 병철이 고침 → 워드 저장.
  Claude 는 검토만(문체 장부 정리·작가별 고친 정도 점검·새 주제 제안). 화면: 레퍼런스 탭 '영어 에세이'(static/ref_essays.js)
  - 설정 config/essay_pipeline.json: sources(name·home·feed·medium — feed 없으면 home 에서 RSS/Atom 자동 찾기), collect_per_day·per_source·index_per_day·
    drafts_per_day·run_after_hour(6)·min_words(900), jev(model·max_chars 60000·keep_threshold·theme_threshold), writers(auto_pick·min_context 32000·
    allow_data_collection — 무료 모델은 대개 학습 허용 제공사라 true 여야 돌아감·max_tokens·source_chars 9000), docx_dir(비면 C:\orchestra\글모음, .env ORCHESTRA_DOCX_DIR)
  - 모으기(essays.collect): 피드에서 링크·제목만 → essays(status 새로). LLM 없음. 이미 essays·refs 에 있는 주소는 건너뜀
  - Jev(app/modules/chat/jev.py): OpenRouter Decisions API POST /api/alpha/decisions (config ai_providers.json decisions_url), model typesafe/jev-1.13,
    body {model, state, questions{이름: {type noul|choice|score, instructions, criteria}}} → answers(noul 확률·choice+probabilities·score 위치)·usage.cost.
    글을 쓰지 않음(선택만), 입력 토큰만 과금(편당 1원 안쪽), 입력 한도 32K 토큰. 질문 40개까지 한 요청, 거절되면 12개씩 나눔
  - 분류(essays.index_one): 원문을 잠깐 읽어(reading.fetch_web_text) min_words 미만이면 Jev 없이 건너뜀 → 질문 keep·medium(영화/철학/음악/책/기타)·depth·fit + 주제(ref_themes)마다 theme_<id> 예/아니오.
    담을 글 = refs(글, created_by 'ai:typesafe/jev-1.13', content_desc·caption 없음, description 은 꼬리표 '영어 에세이 · … — 원문은 링크에서 (요약 없음)')
    + 주제 색인(이유 'Jev 90%'). 원문·요약은 저장하지 않음(병철 결정). Jev 는 새 주제를 못 만듦 → Claude 가 essay_review_plan.no_theme 보고 set_theme → essay_reclassify
  - 조합(essays.make_combos): 한 주제에 서로 다른 매체 3개 이상이면 매체마다 최고점(Jev 확률×(1+fit)×(1+depth/2), 영어 에세이 우선, 모자라면 예전 '글') → ref_combos(created_by Jev 이름표)
  - 초고(essay_writer.py): 작가 = essay_writers(무료 ':free' 모델만, 키가 생기면 회사마다 최신 하나씩 자동). 일 순서 = 다시 써 줘(처음 쓴 모델이) → 병철 요청 → 새 조합.
    한 번에 같은 모델이 두 편 안 씀(주제마다 다른 모델, 가장 덜 쓴 모델부터), 실패(429 하루 한도 등)면 다음 모델. 원문은 쓸 때마다 새로 읽음(끊기면 essays 끊김).
    지시문 = GUIDE(2,000~3,000자, 요약 나열 금지, 인용 300자 이하·출처, 지어내기 금지, 끝에 참고한 글) + style_block(켜진 규칙·버릇 숫자·자주 바꾼 말·AI→병철 고친 예시·메모·
    병철이 다 고친 글 2편 발췌) — 모든 작가가 같은 장부를 읽음(문체 흡수). 판 author = 'ai:회사/모델', drafts.save_claude_version(author=…)
  - drafts.py: 작성자 일반화(AI 판 = author != byeong), style_profile.by_model(모델마다 병철이 고친 정도), export_docx(다 고침 때 자동 + [워드로 저장]) — python-docx
  - 자동(essay_scheduler.py): 서버가 10분마다 확인, run_after_hour 지나고 오늘 안 돌았으면 모으기→분류→조합→초고(essay_runs kind 하루). 끄기 .env ORCHESTRA_ESSAY_AUTO=0. 키 없으면 모으기만
  - 테이블(v21): essays(url·title·site·status 새로/분류됨/건너뜀/끊김/오류·words·medium·keep_p·depth·fit·themes JSON·jev 줄인 답·cost_usd·ref_id) · essay_writers · essay_runs
  - API /api/references/essays(목록·현황·job) · POST essays/jobs {step 모으기|분류|조합|초고|하루}(뒤에서) · essays/{id}/skip · essays/writers(GET/POST, PATCH/DELETE {key:path}, catalog) ·
    POST pieces/{id}/docx. MCP essay_review_plan · essay_reclassify (Claude 검토용). AI 대화 모델 지시문에도 켜진 문체 규칙(ai_engine._style_hint)
  - 흐름 도식(병철 요청 2026-10-11, essays.pipeline → GET /essays 의 pipeline, 화면 ref_essays.js drawFlow): 맨 위 한 줄 막대 = 모은 글 전체가 어디 있나
    (분류 기다림·담음 조합 전·조합에 들어감·걸러짐) + 단계 6칸(① 모으기 ② 분류(Jev·무료 LLM) = 글 단위 · ③ 조합 = 조합 단위 · ④ 초고(무료 모델) ⑤ 병철 고침 ⑥ 다 고침(워드) = 초고 단위).
    큰 숫자 = 지금 그 단계에 머문 수(다음으로 가면 빠짐), 작은 글 = 누적(모두 N편 모음·걸러짐·조합 수·워드 파일 수). 도는 단계는 테두리가 숨 쉼.
    ①② 누르면 아래 목록이 그 상태로, ③ → '저장한 조합', ④⑤⑥ → '초고'. 공장의 초고 = 무료 모델(ai:) 판이 있거나 Jev 조합에서 나왔거나 '요청'인 에세이
  - 시험: 가짜 OpenRouter(피드·글·Decisions·무료 모델)로 끝에서 끝까지(스크래치패드 or/t_e2e20.py)
  - OpenRouter 없이도(v23, 병철 요청 2026-10-11 — 'LLM 도 구축도 무료로'): 스키마 변경 없음
    - 무료 통로 config ai_providers.json free_channels (대화창 providers 와 따로 — P.channels(), P.get 은 둘 다 찾음): gemini(GEMINI_API_KEY, OpenAI 호환
      generativelanguage…/v1beta/openai) · mistral(MISTRAL_API_KEY, 무료 Experiment) · groq(GROQ_API_KEY, 분당 토큰이 작아 groq/compound 먼저) ·
      ollama(local, 키 없음, 노트북 127.0.0.1:11434 네이티브 /api/chat — num_ctx·think:false·format json) · _예시_cerebras(2026-09부터 카드 필요라 꺼 둠).
      모델 이름은 적지 않음: 통로 /models(24시간 data/free_models_<통로>.json, Ollama 는 /api/tags)에서 prefer 정규식 순서·avoid 로 고르고 버전 숫자 큰 것.
      budget(source_chars·style_chars·max_tokens)은 통로마다. 안내 config/무료_LLM_설정방법.txt
    - app/modules/reference/free_llm.py: usable(키·Ollama 켜짐 5분 보관) · choose · status · chat · clean(<think> 걷기) · ask_json(free_classifier_order 순서,
      429 등은 M.cool) · decide(Jev 와 같은 질문 → 같은 모양 답, LLM 이 매긴 0~1 — 보정 확률 아님, who 를 함께) ·
      sync_writers(쓸 수 있는 통로마다 작가 하나 '통로:모델', data/free_channels.json seeded — 병철이 뺀 작가는 다시 안 넣음, 새 모델을 고르면 예전 자동 작가는 끔)
    - 초고(essay_writer): ready(키·켜짐·쉬는 중 아님)인 작가만, Ollama 는 늘 맨 뒤(무료 API 가 모두 막혔을 때). 작가마다 budget 으로 원문·장부를 잘라 지시문을 만듦.
      429·바쁨은 switch_reason 으로 M.cool, 413(너무 큼)은 6시간 쉼. 한 번에 최대 5 작가 시도. 같은 날 같은 모델이 두 편 안 쓰는 규칙은 그대로
    - Jev(jev.py): channels() = TypeSafe 직접(.env TYPESAFE_API_KEY, config jev_direct: POST api.typesafe.ai/v1/systemone, model jev-latest,
      usage 에 cost 가 없어 input_tokens×0.042/1M) → OpenRouter. 키·잔액·한도 오류면 다음 통로. decide(prov=None) 기본이 이 순서(AI 대화 자동 고르기도 따름)
    - 분류(essays._classify): Jev → 안 되면 free_llm.decide (essay_pipeline jev.free_fallback·free_max_chars). 그 글의 refs·주제 색인 이름표 = 그 모델,
      essays.jev 에 _by. 조합(ref_combos) 이름표는 여전히 Jev 이름표(todo 가 그것으로 찾음)
    - 주제 짓기(essays.propose_themes, 단계 '주제', essay_runs kind 주제): 분류됨·주제 없는 글 최대 12편의 앞부분을 무료 LLM 이 읽고 2편 이상 묶는
      새 주제(최대 3, 기존과 같으면 existing) → themes.ensure_theme(이름표 = 그 모델) → 그 글들을 바로 다시 분류. Claude 는 essay_review_plan.ai_themes 를 보고 합치기·고치기만
    - 하루(essay_scheduler): 모으기 → 분류(can_classify 아니면 건너뜀) → 주제(무료 LLM 없으면 건너뜀) → 조합 → 초고. OpenRouter 키 검사 없앰
    - API: GET essays 에 can{jev, free, classify, themes}, GET essays/channels(?refresh), jobs step '주제', GET essays/writers 가 sync_writers 도 부름.
      화면: [②-1 주제 짓기], '무료 통로' 표(쓸 수 있나·못 쓰는 이유·키 받는 곳·고른 모델·건네는 양), 맨 위 Jev 통로 줄
    - 시험: 가짜 서버(Gemini·Mistral /models·SSE, Ollama /api/tags·/api/chat, TypeSafe /v1/systemone)로 노트북 리눅스 셸의 복사본에서 끝에서 끝까지

