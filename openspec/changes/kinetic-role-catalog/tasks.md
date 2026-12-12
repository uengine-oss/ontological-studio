## 1. 구현

- [x] 1.1 `src/main/kinetic.js` — `parseRoles`(안쪽 함수 — 글 · JSON, 이름 꼴 · 관리 역할 · 겹침 거름, 클레임 뺌), `roleCatalog(dirs)`(프로젝트 `kinetic-roles.json` > `studio.env` `KINETIC_ROLES` > 기본 `scm_operator`), `tokenRoles`(호환 `scm_operator` 늘 포함)
- [x] 1.2 `studioEnv(ports, sec, roles)` — `KINETIC_ROLE_CATALOG` · Studio 토큰 · 에이전트 토큰이 같은 `roles` 를 따름
- [x] 1.3 `src/main/runtime.js` — 시작 때 역할을 읽고 출처 · 역할 · 뺀 까닭을 로그에
- [x] 1.4 `resources/studio.env.example` · `docs/DEVELOPMENT.ko.md` 「실행 역할」

## 2. 시험

- [x] 2.1 `test/kinetic-roles.test.js` — 형식 · 잘못 적은 값 · 출처 순서 · 깨진 파일 · 토큰 역할(기본은 0.1.4 와 같음) (`npm test` 26/26)
- [x] 2.2 창 없는 워커 + Chromium `specs/kinetic-role-catalog/e2e/run_e2e.js` — 고치기 전(0.1.4) · studio.env · 프로젝트 파일, 구축 프롬프트 [실행 역할] · 토큰 · 에이전트 dry-run · 화면 dry-run
- [x] 2.3 예제 온톨로지 골든 커맨드 dry-run 이 역할을 정한 뒤에도 허용(호환 역할)

## 3. 문서 · 영상

- [x] 3.1 스펙 델타 · design.md(구현 뒤)
- [x] 3.2 videos.md
