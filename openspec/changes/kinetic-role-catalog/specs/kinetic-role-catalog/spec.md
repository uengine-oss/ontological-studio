## ADDED Requirements

### Requirement: 실행 역할 목록은 설정을 따른다

데스크톱 앱이 Studio 에 넘기는 실행 역할 목록(`KINETIC_ROLE_CATALOG` — 구축 에이전트가 액션 정책 `roles` 에 쓸 수 있는 이름과 뜻)은 SHALL 다음 가운데 먼저 있는 것을 따른다:
1. 그 프로젝트 데이터 폴더의 `kinetic-roles.json`(JSON 배열 — `{"role", "description", "claims"}` 또는 역할 이름 글자),
2. `studio.env` 의 `KINETIC_ROLES`(`역할=설명` 을 `;` 나 줄바꿈으로 나눈 글, 또는 같은 JSON 배열),
3. 둘 다 없으면 예제의 `scm_operator`(공급망 운영 담당 — 0.1.4 와 같음).
목록은 Studio 가 뜰 때 읽으며, 고친 값은 앱을 다시 시작하거나 프로젝트를 다시 열 때 들어간다. 어느 출처의 어떤 역할을 썼는지 프로젝트 로그에 남는다.

#### Scenario: studio.env 로 정원 관리 역할을 정함

- **GIVEN** `studio.env` 에 `KINETIC_ROLES=quota_manager=정원 관리 책임자 — 정원 증감 계획을 승인한다; plan_officer=부대계획 담당 — 정원 증감 계획 초안을 올린다` 가 있다
- **WHEN** 앱을 시작하고 골든 커맨드가 있는 구축 브리프로 구축 프롬프트를 만들면
- **THEN** 프롬프트의 `[실행 역할]` 절에 `quota_manager` · `plan_officer` 와 그 설명이 있고 `scm_operator` 는 없다(0.1.4 는 `scm_operator` 하나)
- **AND** 프로젝트 로그에 `실행 역할(studio.env KINETIC_ROLES): quota_manager, plan_officer` 가 남는다

#### Scenario: 프로젝트의 kinetic-roles.json 이 먼저

- **GIVEN** 같은 `studio.env` 에 더해, 프로젝트 데이터 폴더에 `kinetic-roles.json` 으로 `org_planner` · `quota_manager` 가 있다
- **WHEN** 그 프로젝트를 다시 열면
- **THEN** 실행 역할은 `org_planner` · `quota_manager` 이고 로그의 출처는 `kinetic-roles.json` 이다

#### Scenario: 아무것도 정하지 않음

- **WHEN** `kinetic-roles.json` 도 `KINETIC_ROLES` 도 없으면
- **THEN** 실행 역할 목록 · 두 토큰의 역할이 0.1.4 와 같다 — 목록 `scm_operator`, Studio 토큰 `kinetic_admin` · `kinetic_approver` · `scm_operator`, 에이전트 토큰 `scm_operator`

### Requirement: 잘못 적은 역할은 앱을 멈추지 않는다

역할 설정을 읽을 때 앱은 SHALL NOT 멈춘다. 데스크톱 토큰에는 클레임 값이 없으므로 적힌 `claims` 는 목록에서 빼고 까닭을 로그에 남긴다. 역할 이름은 영문으로 시작하는 영문 · 숫자 · `_ . : -`(64자까지)여야 하고, 실행기의 관리 역할(`kinetic_admin` · `kinetic_approver`)은
실행 역할로 받지 않으며, 같은 이름은 처음 것만 쓴다. 맞지 않는 항목은 빼고 까닭을 프로젝트 로그에 남기며, 남는 역할이 없거나 JSON 이 깨진 출처는 건너뛰고 다음 출처를 쓴다.

#### Scenario: 깨진 kinetic-roles.json

- **GIVEN** `kinetic-roles.json` 이 JSON 이 아니고 `studio.env` 에 `KINETIC_ROLES=plan_officer=부대계획 담당` 이 있다
- **WHEN** 앱을 시작하면
- **THEN** 실행 역할은 `plan_officer`(출처 `studio.env KINETIC_ROLES`)이고, 로그에 「kinetic-roles.json: JSON 이 아닙니다」가 남는다

#### Scenario: 클레임을 적은 역할

- **GIVEN** `kinetic-roles.json` 에 `{"role": "quota_manager", "description": "정원 관리 책임자", "claims": ["org_unit"]}` 가 있다
- **WHEN** 앱을 시작하면
- **THEN** 실행 역할 목록에는 `quota_manager` 가 클레임 없이 들어가고(구축 에이전트에게 클레임을 보이지 않음), 로그에 「클레임은 데스크톱 토큰에 값이 없어 뺌: quota_manager (org_unit)」가 남는다 —
  데스크톱 토큰에는 클레임 값이 없어 그 클레임으로 범위를 건 정책은 아무에게도 맞지 않기 때문이다

#### Scenario: 쓸 수 없는 이름만 적음

- **GIVEN** `KINETIC_ROLES=정원 담당; kinetic_admin` 만 있다
- **WHEN** 앱을 시작하면
- **THEN** 실행 역할은 기본값 `scm_operator` 이고, 로그에 두 항목을 뺀 까닭이 남는다

### Requirement: 데스크톱 토큰은 실행 역할을 갖는다

데스크톱 앱이 만드는 두 토큰은 SHALL 실행 역할 목록의 역할을 모두 가진다 — Studio 토큰(`lite-user`, 화면의 사람)은 `kinetic_admin` · `kinetic_approver` 와 함께,
에이전트 토큰(`lite-agent`, 채팅 에이전트)은 그 역할들만. 두 토큰은 목록과 상관없이 `scm_operator` 도 늘 가진다(호환 역할) — 예제 온톨로지의 정책과
역할을 정하기 전에 만든 정책이 그대로 동작해야 한다(SHALL). 데스크톱은 한 사람이 계획 · 승인 · 실행을 모두 하므로 역할이 더 있어도 넓어지는 권한이 없다.

#### Scenario: 정원 관리 역할 정책의 액션을 계획

- **GIVEN** 실행 역할이 `quota_manager` · `plan_officer` 이고, 정책 역할이 `quota_manager` 인 액션이 발행돼 있다
- **WHEN** 채팅 에이전트 신원으로 dry-run 하거나 화면의 액션 편집 › 「계획 만들기 (dry-run)」을 누르면
- **THEN** 대상이 허용된다(시험: 허용 2건 · 거부 0건) — 0.1.4 는 「쓸 권한이 없습니다」로 거부

#### Scenario: 예제 정책은 그대로

- **GIVEN** 실행 역할을 `quota_manager` · `plan_officer` 로 정했다
- **WHEN** 예제 온톨로지의 골든 커맨드(정책 역할 `scm_operator`)를 dry-run 하면
- **THEN** 예전처럼 허용된다(긴급 출하 2 · 발주 보류 2 · 고객 안내 1)
