## 1. 구현

- [x] 1.1 `src/main/kinetic.js` — `userEnvForKinetic`(studio.env → 실행기, 앱이 정하는 이름 뺌) · `secretsEnv(sec, user)`(예제 비밀 이름이 겹치면 사용자 값, 예제 서비스도 같은 값)
- [x] 1.2 `kinetic.start()` 가 studio.env 를 읽어 실행기 · 예제 서비스 환경에 넣고, 넘긴 이름 · 뺀 이름을 로그에(값 없이)
- [x] 1.3 `src/main/runtime.js` — `kinetic.start()` 에 로그 함수
- [x] 1.4 `resources/studio.env.example` — 낡은 실행기 설명 고침 · 「내 시스템의 인증 비밀」 절
- [x] 1.5 `docs/DEVELOPMENT.ko.md` 「액션」 절
- [x] 1.6 서버 모드는 넘기지 않음 — `server/index.js` `workerOptions` `server: true` → `worker.js` → `createRuntime({ server })` → `kinetic.start({ userEnv: false })`

## 2. 시험

- [x] 2.1 `test/kinetic-env.test.js` — 빼는 이름 · 예제 비밀 겹침 · 실행기와 예제 서비스가 받는 환경 · 로그에 값 없음 · studio.env 없을 때(`npm test` 25/25)
- [x] 2.3 서버 모드 워커로 띄워 실행기 환경에 studio.env 값이 없음을 확인(`e2e/server-mode/`) · WMS_BASIC 꼴(`e2e/wms-basic/`)
- [x] 2.2 창 없는 워커 + Chromium 화면 시험 `specs/kinetic-runtime-env/e2e/run_e2e.js` — 고치기 전(0.1.4) · 고친 뒤 · 실행 중 값 바꿈 · 다시 시작

## 3. 문서 · 영상

- [x] 3.1 스펙 델타 · design.md(구현 뒤)
- [x] 3.2 videos.md(구현 설명 · 데모 영상 계획)
