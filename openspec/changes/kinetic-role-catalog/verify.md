# 검증 — kinetic-role-catalog (2026-12-13 08:05 · 단계 A+B)

## 요약
proposal, 스펙 델타, design, tasks를 읽고 실제 코드와 맞춰 보았습니다. 본 코드는 `src/main/kinetic.js` `parseRoles`·`roleCatalog`·`tokenRoles`·`studioEnv`, `runtime.js:162-168`, `services.readUserEnv`, `src/server/worker.js`, `docs/DEVELOPMENT.ko.md`, `resources/studio.env.example`, 백엔드 `kinetic/client.py` `role_catalog` 입니다.

- **해결된 지적:** 지난 검증의 ❌는 claims를 에이전트에게 보이지만 토큰에는 값이 없다는 것이었습니다. 지금은 스펙 시나리오 「클레임을 적은 역할」과 `roleCatalog`가 claims를 빼고 로그에 남기므로 해결됐습니다.
- **남은 것:** 스펙은 `studio.env`에서 「줄바꿈으로 나눈 글」을 받는다고 하지만, 실제로는 쓸 수 없는 조건입니다(⚠️). 그 밖에는 주의 정도의 지적만 있습니다.

## A. 요구사항
| # | 항목 | 근거(파일 · 요구) | 판정 | 조치 제안 |
|---|---|---|---|---|
| A1 | proposal과 스펙이 같은 말을 함: 출처 순서, 기본 `scm_operator`, 호환 역할이 토큰에만 들어가고 목록에는 없음, 앱이 멈추지 않음 | proposal 「What Changes」 ↔ spec 「실행 역할 목록은 설정을 따른다」·「데스크톱 토큰은 실행 역할을 갖는다」, design 결정 3 | ✅ | — |
| A1 | `studio.env` `KINETIC_ROLES`를 「줄바꿈으로 나눈 글」로 쓸 수 없음. `readUserEnv`가 한 줄에 키 하나씩 읽기 때문(지난 검증의 ⚠️가 그대로 남음) | spec 「실행 역할 목록은 설정을 따른다」 2항, `src/main/services.js:37-39`, `docs/DEVELOPMENT.ko.md:240` | ⚠️ | studio.env에서는 `;`만 쓴다고 스펙과 문서를 고침. 줄바꿈 나눔은 `parseRoles` 안의 일로만 둠 |
| A2 | 각 요구에 관찰할 수 있는 결과와 시나리오가 있음: studio.env, 프로젝트 파일 우선, 설정 없음, 깨진 JSON, claims, 쓸 수 없는 이름만 있음, 정원 관리 정책 dry-run, 예제 정책 유지 | spec 요구 3개·시나리오 8개, `test/kinetic-roles.test.js`, e2e `after*/result.json` | ✅ | — |
| A2 | claims 처리가 정해짐: 목록에서 빼고 까닭을 로그에 남김 | spec 「잘못 적은 역할은 앱을 멈추지 않는다」 › 「클레임을 적은 역할」, `kinetic.js:79-85` | ✅ | — |
| A2 | 빈 상태와 중복이 다뤄짐: 빈 배열이면 「역할이 없음」으로 다음 출처, 같은 이름은 처음 것만. 설정은 시작할 때만 읽으므로 동시 수정 흐름은 해당 없음 | `kinetic.js:61-70,94-108` | ✅ | — |
| A3 | 권한: 서버 모드에서는 프로젝트 공용 토큰이 설정한 역할을 모두 가짐. 사람별 역할(SSO)은 범위 밖으로, 까닭과 함께 적혀 있음 | proposal 「범위 밖」, design 「여러 사용자 · 여러 대」(`TODO(SSO)` 후속) | ⚠️ | 후속 SSO 작업과의 연결만 유지 |
| A3 | 보안: CLI 에이전트가 `cwd: dirs.userData`에서 돌아서, `kinetic-roles.json`을 써서 다음 시작 때 자기 토큰에 역할을 더할 수 있는지는 확인 못 함 | `services.js:178,181,198,210`, `kinetic.js:196` | ⚠️ | 에이전트가 프로젝트 폴더 바로 아래에 쓸 수 있는지 확인하고, 할 수 있다면 「모든 계획은 사람 승인」이 막는다는 근거를 design에 한 줄 적음 |
| A3 | 운영 설정·문서: `KINETIC_ROLES`의 기본값, 꼴, 재시작 필요가 예시 파일과 개발 문서에 있음 | `resources/studio.env.example:28-32`, `docs/DEVELOPMENT.ko.md:236-247` | ✅ | — |
| A4 | 기존 스펙과 충돌 없음: `openspec/specs/` 0개, MODIFIED 델타 없음 | `openspec/specs/` | ✅ | — |
| A5 | 열린 다른 change 없음 | `openspec/changes/`(이 change 하나) | ✅ | — |

## B. 설계
| # | 항목 | 근거(파일 · 모듈) | 판정 | 조치 제안 |
|---|---|---|---|---|
| B1 | 형식은 백엔드 `KINETIC_ROLE_CATALOG`를 그대로 씀. 백엔드, 프롬프트, 스킬은 고치지 않음 | `sources/ontology-studio/backend/src/modules/kinetic/client.py:51-58`, design 「재사용」 | ✅ | — |
| B1 | studio.env는 기존 `services.readUserEnv`로 읽음. 두 번째 env 파서가 없음 | `kinetic.js:101`, `services.js:34` | ✅ | — |
| B1 | 「Process GPT 본판에 다시 쓸 구현이 없다」는 이 저장소만으로는 확인 못 함 | design 「재사용」 | ⚠️ | 찾아본 곳(경로나 검색어)을 한 줄 덧붙임 |
| B2 | 목록, 사람 토큰, 에이전트 토큰이 모두 한 값(`roles`)에서 나옴. 외부 실행기(`KINETIC_URL`)일 때는 쓰지 않아서 상태를 두 곳에서 다루지 않음 | `runtime.js:162-168`, `kinetic.js:188-198` | ✅ | — |
| B2 | 서버 워커와 프로젝트 다시 열기가 모두 `createRuntime().boot()`를 지나 같은 출처를 읽음 | `src/server/worker.js:62,117`, `src/main/index.js:158` | ✅ | — |
| B3 | 정규식(`ROLE_NAME`)과 `;`·줄바꿈 나눔은 이름의 꼴만 봄. 역할이나 사람 말의 뜻을 코드로 읽지 않음 | `kinetic.js:35,56`, design 결정 4 | ✅ | — |
| B3 | design에 flowchart, classDiagram, sequenceDiagram, 「배포 모양은 바뀌지 않는다」, 「여러 사용자 · 여러 대」 절과 위임 판단이 있음. 상태는 프로젝트 폴더 파일이라 워커마다 따로 읽음 | `design.md` 「결정」·「시작 흐름」·「모듈」·「배포」·「여러 사용자 · 여러 대」·「위임 판단」 | ✅ | — |
| B4 | 결정 1~5가 요구 3개와 하나씩 맞고, claims 처리도 결정 4와 `roleCatalog`에 들어감. tasks 2.1~2.3 시험이 요구를 덮음 | design 「결정」, `tasks.md`, `test/kinetic-roles.test.js:53-63` | ✅ | — |
| B4 | 코드가 스펙보다 넓게 받음: `kinetic-roles.json`이 배열이 아니어도 `[...]`로 감싸 받음. 요구와 어긋나지는 않음 | `kinetic.js:95` | ✅ | — |

## 고칠 것
없음

## 사람에게 물을 것
없음

판정: 통과

<!-- spec-check · 2026-12-13 08:05 · 단계 all · 모델 opus · 76초 · docs=b8dee16f132cfd8a · 이 파일은 spec-check.py 가 씀 — 손으로 판정을 바꾸지 않는다 -->
