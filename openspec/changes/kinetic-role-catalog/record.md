# 기록 — kinetic-role-catalog

- 2026-12-13 · 원인: `src/main/kinetic.js` `roleCatalog()` 가 `scm_operator` 하나를 돌려주고, 에이전트 토큰도 `['scm_operator']` 로 박혀 있음.
  구축 프롬프트의 `[실행 역할]`(Studio `agent_session/service.py`)은 이 목록만 보여 주므로 정원 관리 온톨로지에도 공급망 역할이 들어감(튜토리얼 I-13).
- 2026-12-13 · 수정: 역할 출처를 프로젝트 `kinetic-roles.json` > `studio.env` `KINETIC_ROLES` > 기본 `scm_operator` 로, 목록 · 두 토큰이 같은 역할을 따름.
  `scm_operator` 는 예제 · 예전 정책을 위해 토큰에 늘 함께(목록에는 설정한 역할만). 잘못 적은 값은 빼고 로그.
- 2026-12-13 · 검증 1회차(고칠 것 1): `claims` 를 데스크톱에서 어떻게 할지 — 토큰에 클레임 값이 없으므로 목록에서 빼고 로그에 남기게 고침, 시나리오 · 시험 추가.
- 2026-12-13 · 시험: `npm test` 26/26(새 7개). 화면 시험은 녹화 중인 화면을 피해 창 없는 워커(`src/server/worker.js`, 0.1.4 런타임 사본 · 데이터 폴더 따로 ·
  기본 포트 피함) + 헤드리스 Chromium. 고치기 전 판은 `src/` 가 origin/main 그대로인 다른 작업 트리로 같은 studio.env 를 넣어 띄움.

## 시험 증빙 (`specs/kinetic-role-catalog/e2e/`)

`run_e2e.js <코드 작업 트리> <데이터 폴더> <그림 폴더> [--role r] [--before]` — `role_check.py` 를 Studio 백엔드와 같은 환경에서 돌려(구축 프롬프트의
`[실행 역할]`, 예제 `Shipment` 에 정책 역할이 r 인 시험 액션 `expediteShipmentRoleTest` 추가 · 발행 · 에이전트 dry-run), 화면에서 그 액션의 「계획 만들기 (dry-run)」.

| 폴더 · 파일 | 무엇 |
|---|---|
| `before/01-roles-evidence.png` | 0.1.4 — studio.env 에 `KINETIC_ROLES` 가 있어도 `[실행 역할]` 은 `scm_operator` 하나, 에이전트 토큰 `scm_operator`, `quota_manager` 정책 액션 dry-run **「쓸 권한이 없습니다」** |
| `before/02-action-policy.png` · `before/03-dry-run-card.png` | 0.1.4 화면 — 정책 `quota_manager` 액션의 「계획 만들기」 → **권한 없음 오류** |
| `before/backend-process-roles.txt` | 0.1.4 로 뜬 Studio 백엔드 프로세스의 목록 · 토큰 역할(`scm_operator` 만) |
| `after/01-roles-evidence.png` | 고친 뒤(studio.env) — `[실행 역할]` 에 `quota_manager` · `plan_officer` 와 설명, 토큰에 그 역할 + 호환 `scm_operator`, 에이전트 dry-run **허용 2 · 거부 0** |
| `after/02-action-policy.png` · `after/03-dry-run-card.png` | 고친 뒤 화면 — 같은 액션 「계획 만들기」 → **허용 2건 · 거부 0건 · 작성 lite-user** |
| `after/backend-process-roles.txt` | 실제로 뜬 Studio 백엔드 프로세스의 `KINETIC_ROLE_CATALOG` · 토큰 역할 · 프로젝트 로그 줄 |
| `after/sample-ontology-dry-run.txt` | 역할을 정한 데이터 폴더의 첫 시작 — 예제 골든 커맨드 dry-run 그대로 허용(2 · 2 · 1) |
| `after-project-file/` | 프로젝트 폴더에 `kinetic-roles.json`(`org_planner` · `quota_manager` — 클레임 `org_unit` 을 적음)을 두고 다시 엶 — 출처 `kinetic-roles.json` 이 studio.env 보다 먼저, 클레임은 빼고 로그(「클레임은 데스크톱 토큰에 값이 없어 뺌」), `org_planner` 정책 액션 허용 2 |
| `*/result.json` · `*/evidence.html` | 각 실행의 원자료 · 판정(고치기 전은 판정 없이 본 것만) |

## 확인하지 못한 것

- 실제 LLM 구축 대화로 에이전트가 새 역할을 정책에 쓰는지는 돌리지 않았다(비용 · 시간) — 에이전트가 받는 프롬프트 절과 그 역할의 정책이 실행 가능한지까지 확인했다.
- Electron 창 · macOS 패키지 · Windows CI 로는 돌리지 않았다(녹화 중인 화면을 피해 창 없는 워커만).
- 검증 · 2026-12-13 08:02 · 단계 A+B · 고칠 것 1 · 물을 것 0 → 곧바로 구현하는 change — 계획 검토 없이: 고칠 것은 구현자가 고치고, 물을 것은 오케스트레이터가 사용자에게 (verify.md)
- 검증 · 2026-12-13 08:05 · 단계 A+B · 통과 (verify.md)
- 검증 · 2026-12-13 08:08 · 단계 A+B · 통과 (verify.md)

## 검수 요청

- 검수 요청 · 2026-12-13 08:10
