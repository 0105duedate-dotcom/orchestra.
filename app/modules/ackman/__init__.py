"""빌 애크먼(Pershing Square) 단독 투자 애널리스트 모듈 (v65, 병철 2026-12-03).

store.py           표(ackman_corpus + FTS5 · ackman_13f · ackman_seen · ackman_meta · ackman_analyses) · 시드 · 검색
sec.py             Track A-1 SEC EDGAR 공식 API (13F-HR · Schedule 13D) → ackman_13f
collect.py         Track A-2 구글 뉴스 레이더 · A-3 유튜브 탐색기 · B 즉시 투입 · C PDF 드롭박스 · 정기 실행
llm.py             Gemini 4 통로 (가벼운 거르기 = Hydrogen/Flash, 깊은 분석 = Neon → 3.1 Pro) — 돈은 google_spend 장부
ackman_analyst.py  에크먼 투자 판단 엔진 (8대 원칙 Pass/Watch/Fail · Long/Pass/Short 렌즈 의견 · 촉매 · 과거 언행 대조 · 킬 스위치)
router.py          /api/ackman/*
자세한 규칙: docs/modules/ackman.md
"""
