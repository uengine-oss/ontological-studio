# 검증 — kinetic-studio-env (2026-12-13 07:52 · 단계 A+B)

## 요약
proposal · 스펙 델타(요구 4개) · design · tasks와 실제 코드(`src/main/kinetic.js` · `runtime.js` · `src/server/*` · `resources/studio.env.example` · `test/kinetic-env.test.js`)를 서로 맞춰 봤습니다. 모순 · 원칙 위반 · 꼭 필요한데 빠진 것은 없습니다.

가장 눈여겨볼 점은 두 가지입니다.
- 빼는 목록이 접두어 규칙(`LD_` · `PYTHON`)이라, `LD_API_KEY` 같은 사용자 비밀 이름도 함께 빠집니다.
- 빼는 목록 밖의 일반 이름(프록시 · 다른 LLM 키)은 실행기로 넘어갑니다. 이 부분은 design에 「위임 판단」으로 적혀 있습니다.

`openspec/config.yaml` · `openspec/schemas`가 저장소에 없어서, 헌법은 「사용자가 정한 원칙」과 `CLAUDE.md` 계열 문서만 기준으로 봤습니다.

## A. 요구사항
| # | 항목 | 근거(파일 · 요구) | 판정 | 조치 제안 |
|---|---|---|---|---|
| A1 | proposal 「What Changes」 5개와 스펙 요구 4개가 서로 맞음. 예제 이름이 겹치면 사용자 값이 이김(요구 3), 서버 모드는 넘기지 않음(요구 4) | proposal.md 「확인할 것」 · spec.md 요구 3 · 4 | ✅ | — |
| A1 | 요구 3 「셸 값보다 예제 값이 이김」과 합치는 순서 `pyEnv → passed → secretsEnv → KINETIC_*`가 서로 맞음 | spec.md 요구 3 · `src/main/kinetic.js:126` | ✅ | — |
| A1 | 요구 2는 빼는 이름을 「`studio.env.example`에 적힌 Studio 설정」이라고 정함. 코드는 예시에 없는 `ANTHROPIC_*` · `ER_RERANK_URL` · `ONTOLOGICAL_ADMIN_PROD_URL`도 뺌. 스펙의 「등」으로 덮이지만 목록의 기준이 둘(예시 파일과 코드 상수)임 | spec.md 요구 2 · `kinetic.js:76-78` | ⚠️ | 스펙 · design의 목록 설명을 「예시 파일 + 앱이 아는 Studio 설정」으로 맞춰 적기 |
| A2 | 흐름이 고루 덮여 있음: 성공(내 시스템 200), 빈 상태(예제 이름 없음 · studio.env 없음), 잘못된 꼴(`WMS_BASIC=abc`), 실행 중 값 바꿈 / 재시작, 서버 모드 | spec.md 각 Scenario · e2e `before/` · `after/` · `restart-*` · `wms-basic/` · `server-mode/` | ✅ | — |
| A2 | 이름이 빠지는 경우의 시나리오가 없음. 접두어 규칙 때문에 사용자 비밀 이름(`LD_API_KEY`, `PYTHONANYWHERE_TOKEN` 등)이 조용히 빠지고 로그에만 남음 | spec.md 요구 2 · `kinetic.js:76` | ⚠️ | 로그 · 연결 테스트 「없음: 이름」으로 알 수 있다는 것을 시나리오로 남기거나 `studio.env.example`에 「이 접두어로 시작하는 이름은 쓰지 말 것」을 적기 |
| A3 | 보안 · 개인정보: 값은 로그 · 응답 · 증빙 어디에도 없고 이름만 남음. 증빙의 값도 가려져 있음 | spec.md 요구 1 · `kinetic.js:108-111` · `e2e/after/kinetic-process-env.txt` | ✅ | — |
| A3 | 운영 문서: 새 환경 변수는 없음. 반영 시점(재시작)과 규칙을 `studio.env.example` 「내 시스템의 인증 비밀」 절과 `DEVELOPMENT.ko.md`에 적었음 | `resources/studio.env.example:29-35` · tasks 1.4 · 1.5 | ✅ | — |
| A3 | 여러 사용자: 서버 모드에서는 인증이 필요한 「내 시스템」을 studio.env로 쓸 수 없음. 0.1.4와 같은 동작이고, 「후속 change」로 까닭과 함께 적혀 있음 | spec.md 요구 4 · design 「고르지 않은 안」 · 「여러 사용자 · 여러 대」 | ⚠️ | 후속 change를 HANDOVER나 이슈에 남기기 |
| A4 | 기존 스펙이 0개(`openspec/specs/` 없음)라 충돌할 것도, MODIFIED 델타도 없음. ADDED만 있음 | Glob `openspec/**` | ✅ | — |
| A5 | 열린 다른 change가 없음(`openspec/changes/`에는 이 change만 있음) | Glob `openspec/changes/*` | ✅ | — |

## B. 설계
| # | 항목 | 근거(파일 · 모듈) | 판정 | 조치 제안 |
|---|---|---|---|---|
| B1 | studio.env 파서는 새로 만들지 않고 Studio 백엔드와 같은 `services.readUserEnv`를 다시 씀 | `kinetic.js:66,105` · `services.js` | ✅ | — |
| B1 | 실행기 쪽(`sysauth.py`, 연결 테스트의 `missing_env`)은 고치지 않고 기존 동작을 그대로 씀. Process GPT 본판에는 실행기가 없다는 근거가 적혀 있음 | design 「재사용」 | ✅ | — |
| B2 | 「앱 값을 마지막에」 방식이라 빼는 목록을 놓쳐도 앱이 직접 넣는 `KINETIC_*`는 덮이지 않음. 예제 서비스와 실행기가 같은 `secretsEnv`를 써서 상태를 다루는 곳이 하나임 | `kinetic.js:97-98,118,126-131` | ✅ | — |
| B2 | 외부 실행기(`KINETIC_URL`)일 때는 `kinetic.start`를 부르지 않아 대상에서 빠짐. 스펙과 맞음 | `runtime.js:141,165` | ✅ | — |
| B3 | 이번 change의 정규식은 환경 변수 **이름**(구조)에만 쓰이고, 사람 말의 뜻을 읽는 코드는 없음 | `kinetic.js:76-79` | ✅ | — |
| B3 | design 형식: sequenceDiagram · classDiagram · 「배포 모양은 바뀌지 않는다」 · 「여러 사용자 · 여러 대」 절이 모두 있음 | design.md | ✅ | — |
| B3 | 서버 모드에서 넘기지 않는 것을 화면이 아니라 서버 경로(`workerOptions.server: true` → `worker.js` → `createRuntime` → `userEnv:false`)가 정하고, 시험으로 확인함 | `src/server/index.js:147` · `src/server/worker.js:63` · `runtime.js:165` · `test/kinetic-env.test.js:97` | ✅ | — |
| B3 | 빼는 목록 밖의 이름(`HTTPS_PROXY` · `SSL_CERT_FILE`, 예시에 없는 다른 LLM 키)은 실행기로 넘어감. 그래서 프록시 값이 실행기의 내부 호출(JWKS 127.0.0.1)에 걸릴 수 있음. design 「보안」에 「위임 판단」으로 적혀 있음 | design.md 「보안」 마지막 항목 | ⚠️ | `NO_PROXY`에 127.0.0.1을 앱이 더하는지 확인하거나, 그 위험을 문서에 한 줄 적기 |
| B3 | 「채팅 에이전트 도구에는 시스템 등록이 없다」(`kinetic/mcp_tools.py`)는 이 저장소에 해당 파일이 없어 확인할 수 없음 | design.md 「보안」 | ⚠️ | 확인 못 함 — 실행기 소스의 버전 · 경로를 design에 인용하기 |
| B4 | 요구 1~4가 design 결정 1~4와 tasks 1.1~2.3에 하나씩 대응함. 설계가 요구에 없는 일을 하지 않음 | design.md 「결정」 · tasks.md | ✅ | — |
| B4 | 「빼는 목록이 예시 파일과 맞는가」를 시험이 지킴(예시에 새 설정을 적으면 시험이 알림) | `test/kinetic-env.test.js:28` | ✅ | — |

## 고칠 것
없음

## 사람에게 물을 것
없음

판정: 통과

<!-- spec-check · 2026-12-13 07:52 · 단계 all · 모델 opus · 73초 · docs=8105dbaaa644d819 · 이 파일은 spec-check.py 가 씀 — 손으로 판정을 바꾸지 않는다 -->
