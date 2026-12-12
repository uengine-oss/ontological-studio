## 1. 원인

- [x] 1.1 0.1.4 그대로(runtime · 화면)에 실습 원천 9개를 등록해 재현 — 문서 3개 + 데이터소스 9개 → 「문서 기반 — 바인딩할 데이터소스가 없습니다」, 문서 없이는 카드 없음
- [x] 1.2 원인: 패브릭 데이터소스의 하나뿐인 스키마를 따로 눌러야 짝이 생김 + 권장 요청이 짝의 첫째만 보냄 + 백엔드가 데이터소스 하나만 받음

## 2. 고침

- [x] 2.1 `patches/studio-frontend/0024` — 하나뿐인 스키마 함께 고르기 · 고른 데이터소스 모두 보내기 · 카드에 대상 데이터소스 · 늦게 온 답 막기 · 빈 스키마 목록 문구
- [x] 2.2 `patches/studio-backend/0018` — `datasource`·`schema` 여러 번 · `pair_targets` · 스키마마다 시계열 검사 · `inputs.datasources/targets/timeseries_checks`
- [x] 2.3 영어 모드 사전 5줄 · `scripts/e2e.js` 의 스키마 칩 클릭 보정 · 개발 문서
- [x] 2.4 검증(spec-check) 지적 반영 — 시계열 검사를 `timeseries_over_targets` 로 모아 에이전트 도구도 같이 씀 · 카탈로그 읽기 최대 20 · 스키마 목록 실패 문구와 다시 읽기 · design 의 classDiagram · 배포

## 3. 시험

- [x] 3.1 `npm test` — `backend-build-strategy`(파이썬 검사 21개 · 사전) 포함 21개 통과
- [x] 3.2 창 없는 화면 검사 `scripts/e2e-brief-strategy.js` — 데이터소스만 / 문서 + 데이터소스 / 영어 모드 통과, 0.1.4 재현 기록
- [x] 3.3 스크린샷 · 결과 JSON → `specs/build-brief-strategy/e2e/`
