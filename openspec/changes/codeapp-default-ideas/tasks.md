## 1. 구현
- [x] 1.1 앱 빌더의 기본 종류를 코드 앱으로(단추 순서 「코드 앱 | 대시보드」, 마지막 선택은 기억하지 않음)
- [x] 1.2 `code_app_turn.py` 에 추천 모드(`mode: ideas` — 도구 없음 · 세션 남기지 않음 · 5분)
- [x] 1.3 `codeapps.js` 에 `/codeapps/api/ideas`(GET · POST) — 모델 · 골든 퀘스천 · 골든 커맨드 · 액션 · 관계를 모아 묻고, 모양만 지키고(`parseIdeas`), 모델마다 지문으로 저장
- [x] 1.4 추천은 Studio 화면만(앱 · og-api 는 403)
- [x] 1.5 화면: 「✦ 추천 앱」 카드(AppIdeas.vue) · 첫 추천이 기본으로 이름 · 요청(@클래스 칩) 채움 · 다른 카드 · 직접 쓰기 · 다시 추천
- [x] 1.6 고른 아이디어를 앱(.app.json)에 남기고 첫 턴 요청에 「고른 앱 아이디어」 절(답할 골든 퀘스천 · 실행할 골든 커맨드)로 넘김(패치 0025)
- [x] 1.7 영어 모드 사전(ko-en.json) · 영어로 쓰라는 지시

## 2. 검증
- [x] 2.1 단위 · HTTP 시험 `test/codeapp-ideas.test.js` 8건(가짜 CLI · 가짜 백엔드 · 가짜 그래프, 실제 web.js · codeapps.js · code_app_turn.py) — `npm test` 27/27
- [x] 2.2 실제 Studio 화면 시험(창 없는 워커 + 헤드리스 Chromium, 실제 Claude Code) `e2e/run_e2e.js --make` 10/10
- [x] 2.3 고치기 전 화면(0.1.4) 사진
- [x] 2.4 design.md Mermaid 그림 렌더 확인
- [x] 2.5 영어 모드 화면(추천 · 첫 추천 채움 · 다른 카드 · 직접 쓰기 · 대시보드 전환) 9/9
- [ ] 2.6 Codex 로 추천 · Electron 창 · 설치 꾸러미 · Windows 에서 확인

## 3. 문서 · 영상
- [x] 3.1 스펙 델타 · ADR(design.md) · 설명서(docs/DEVELOPMENT.ko.md)
- [x] 3.2 영상 두 편(데모 Zcx39b6KWOw 2:46 · 구현 설명 rS_y_vcaB9g 3:15) 유튜브 일부 공개 → record.md 「영상」
