# 검증 — kinetic-role-catalog (2026-12-13 08:08 · 단계 A+B)

## 요약
proposal · 스펙 델타(요구 3개) · design · tasks 를 읽었고, 구현(`src/main/kinetic.js` · `runtime.js` · `services.js` · `src/server/worker.js`)과 시험 · 문서(`resources/studio.env.example` · `docs/DEVELOPMENT.ko.md`)를 Grep 으로 맞춰 봤다. 기존 스펙도 열린 다른 change 도 없어서 부딪칠 곳이 없다. ❌ 는 없다. 주의할 점이 셋 있다. 외부 실행기(`KINETIC_URL`)를 쓸 때 이 설정을 무시한다는 결정이 스펙에 없다. design 이 가리키는 `TODO(SSO)` 자리가 코드에 없다. 서버 모드에서는 여러 사람이 같은 역할 토큰을 함께 쓴다(범위 밖으로 적혀 있음).

## A. 요구사항
| # | 항목 | 근거(파일 · 요구) | 판정 | 조치 제안 |
|---|---|---|---|---|
| A1 | proposal 과 스펙이 같은 말을 함 | proposal 「What Changes」(설정 두 자리 · 기본 `scm_operator` · 호환 역할은 목록에 넣지 않음) ↔ spec 「실행 역할 목록은 설정을 따른다」 · 「데스크톱 토큰은 실행 역할을 갖는다」 | ✅ | — |
| A1 | 요구끼리 모순 없음 | 「잘못 적은 역할은 앱을 멈추지 않는다」에서 클레임만 빼고 역할은 남긴다. 시나리오 「클레임을 적은 역할」, `kinetic.js:79-85` 와 같다 | ✅ | — |
| A1 | 파일 형식을 스펙보다 넓게 받음 | spec 요구 1은 `kinetic-roles.json` 을 「JSON 배열」이라고 한다. 그런데 `kinetic.js:95` 는 `[` 로 시작하지 않는 글도 `[...]` 로 감싸 읽는다(객체 하나, 쉼표로 나눈 글자) | ⚠️ | 스펙에 「배열이 아니어도 감싸서 읽음」을 적거나, 배열만 받도록 맞춘다 |
| A2 | 시나리오와 관찰 가능한 결과 | 요구 3개 모두 GIVEN/WHEN/THEN 과 로그 문구 · 허용 건수가 있다. 빈 상태(「아무것도 정하지 않음」), 실패(「깨진 kinetic-roles.json」 · 「쓸 수 없는 이름만 적음」), 같은 이름 두 번(요구 2 본문)이 있다 | ✅ | — |
| A2 | 외부 실행기일 때의 흐름이 스펙에 없음 | design 결정 5와 `runtime.js:162-168` 은 `KINETIC_URL` 이 있으면 이 설정을 쓰지 않는다. spec 에는 이 경우의 시나리오가 없다 | ⚠️ | 「외부 실행기면 역할 설정은 쓰지 않음(로그 없음)」 시나리오를 더한다 |
| A2 | 설명에 `;` 가 든 글 꼴 | `kinetic.js:56` 은 `;` 로 나눈다. `studio.env.example:34` 와 DEVELOPMENT 242줄에는 「설명에 ; 가 있으면 JSON」이라고 적혀 있다 | ✅ | — |
| A3 | 운영 설정 · 문서 | 새 환경 변수 `KINETIC_ROLES` 가 기본값(비우면 `scm_operator`) · 형식 · 재시작 안내와 함께 `resources/studio.env.example:32-36` 과 `docs/DEVELOPMENT.ko.md:236-247` 에 있다 | ✅ | — |
| A3 | 권한 · 여러 사용자(서버 모드) | 서버 모드 워커(`src/server/worker.js:46,62`)도 같은 `createRuntime` 을 지나 프로젝트 공용 토큰을 만든다. 그래서 여러 사람이 설정한 역할과 `kinetic_admin`/`kinetic_approver` 를 함께 갖는다. proposal 「범위 밖」 · design 「여러 사용자 · 여러 대」에 까닭이 적혀 있다 | ⚠️ | 범위 밖으로 둔 것을 유지한다. 서버 모드 문서에 「역할을 정해도 사람별로 나뉘지 않음」을 한 줄 적는다 |
| A3 | 실패 · 복구 | 읽기 실패나 깨진 JSON 이면 다음 출처로 가고 로그를 남긴다(`kinetic.js:87-109`, `runtime.js:165-166`) | ✅ | — |
| A4 | 기존 스펙과의 충돌 | `openspec/specs/` 에 스펙이 없다(0개). MODIFIED 델타도 없다 | ✅ | — |
| A5 | 열린 다른 change 와 겹침 | `openspec/changes/` 에 이 change 하나뿐이다 | ✅ | — |

## B. 설계
| # | 항목 | 근거(파일 · 모듈) | 판정 | 조치 제안 |
|---|---|---|---|---|
| B1 | 형식 · 파서를 다시 씀 | 목록 형식은 Studio 백엔드 `kinetic/client.py:51-65` `role_catalog()` 와 같은 JSON 이다. `studio.env` 는 `services.readUserEnv` 로 읽는다(`kinetic.js:101`). 백엔드 · 프롬프트 · 스킬은 고치지 않았다 | ✅ | — |
| B1 | 두 번째 구현 없음 | `roleCatalog` 는 0.1.4 의 같은 함수를 넓힌 것이다. 토큰 발급은 기존 `token()`(`kinetic.js:139`)을 그대로 쓴다 | ✅ | — |
| B2 | 상태를 한 곳에서 다룸 | 목록 · Studio 토큰 · 에이전트 토큰이 모두 `studioEnv(ports, sec, roles)` 하나에서 나온다(`kinetic.js:188-198`). 코드 앱 · 시드 · 에이전트 턴도 같은 `s.kineticEnv` 를 쓴다(`runtime.js:145,200,264`) | ✅ | — |
| B2 | 기존 계약 유지 | 기본 토큰 역할이 0.1.4 와 같은지 시험으로 확인한다(`test/kinetic-roles.test.js:86-90`). `services.studioEnv` 에서 사용자 `KINETIC_URL` 이 이기는 규칙(`services.js:135`)도 바뀌지 않았다 | ✅ | — |
| B3 | design 형식 | classDiagram · sequenceDiagram · 「배포 모양은 바뀌지 않는다」 · 「여러 사용자 · 여러 대」 절 · 「위임 판단」 절이 모두 있다 | ✅ | — |
| B3 | 뜻을 규칙으로 읽지 않음 | `ROLE_NAME` 정규식(`kinetic.js:35`)과 `;`/줄바꿈 나눔(`:56`)은 이름 꼴 · 구분자만 보는 구조 규칙이다. 관리 역할 두 개를 거르는 것은 시스템 이름 비교이고, 사람 말의 뜻을 판정하지 않는다 | ✅ | — |
| B3 | 상태 위치 · 여러 대 | 설정은 프로젝트 데이터 폴더와 `studio.env` 에 있는 파일이고, 시작할 때 워커마다 한 번 읽는다. 앱 메모리에 따로 공유하는 상태는 없다 | ✅ | — |
| B3 | 공개 저장소 내용 | 예시 도메인(「정원 관리 · 부대계획 담당」)이 스펙 · 문서 · 시험 · `kinetic.js:43` 주석에 들어 있다. 사람 · 고객 이름이나 비밀값은 아니다. 실제 고객 업무에서 왔는지는 확인 못 함 | ⚠️ | 고객 업무에서 온 예시라면 중립 예시로 바꾼다 |
| B4 | 요구가 설계에 다 있음 | 요구 1은 결정 1 · 5, 요구 2는 결정 4, 요구 3은 결정 2 · 3이 맡는다. tasks 1.1~2.3 이 모두 대응한다 | ✅ | — |
| B4 | design 이 가리키는 자리가 없음 | design 「여러 사용자 · 여러 대」는 「`TODO(SSO)` 와 같은 자리의 후속 일」이라고 하는데, `src/` 를 Grep 해도 `SSO` 가 하나도 나오지 않는다 | ⚠️ | 실제 표시 위치(파일 · 줄)를 적거나 문구를 고친다 |

## 고칠 것
없음

## 사람에게 물을 것
없음

판정: 통과

<!-- spec-check · 2026-12-13 08:08 · 단계 all · 모델 opus · 75초 · docs=c827dccf833b98b4 · 이 파일은 spec-check.py 가 씀 — 손으로 판정을 바꾸지 않는다 -->
