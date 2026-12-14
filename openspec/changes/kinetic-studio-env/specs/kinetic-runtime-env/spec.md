## ADDED Requirements

### Requirement: 액션 실행기는 studio.env 의 사용자 값을 받는다

앱이 띄우는 액션 실행기(kinetic-action)는 SHALL 시작할 때 앱 데이터 폴더의 `studio.env` 에 적힌 값을 자기 환경에 받는다.
그래서 「시스템 등록」 ④ 인증의 「환경변수 이름」에 적은 이름(`$PLAN_SVC_API_KEY` 등)의 값이 시스템 호출 때 쓰여야 한다(SHALL).
비밀 값은 등록 정보 · 화면 · 응답 · 로그에 남지 않아야 하며(SHALL NOT), 로그에는 넘긴 이름과 뺀 이름만(값 없이) 남는다.
실행기는 시작할 때 한 번 읽으므로 `studio.env` 를 고친 값은 앱을 다시 시작하거나 프로젝트를 다시 열 때 들어간다.
`studio.env` 에 `KINETIC_URL` 이 있어 앱이 실행기를 띄우지 않는 경우(외부 실행기)는 이 요구의 대상이 아니다.

#### Scenario: 내 시스템의 API 키

- **GIVEN** `studio.env` 에 `PLAN_SVC_API_KEY=<키>` 가 있고, 시스템 `plan-svc` 가 인증 「API 키 · X-API-Key ← $PLAN_SVC_API_KEY」로 등록돼 있으며
  그 시스템은 키가 맞아야 200 을 준다
- **WHEN** 앱을 시작한 뒤 「시스템 등록」 › `plan-svc` 상세에서 `listPlans` 를 「조회」하면
- **THEN** 조회 결과가 HTTP 200 이다(0.1.4 는 401)
- **AND** 「편집」 › ⑥ 「연결 테스트」의 환경변수 줄이 「필요한 이름이 모두 있습니다」다(0.1.4 는 「없음: PLAN_SVC_API_KEY」)

#### Scenario: 로그에는 이름만

- **WHEN** 실행기가 `studio.env` 값을 하나 이상 받아(또는 앱이 정하는 이름을 하나 이상 빼고) 시작하면
- **THEN** 프로젝트 로그에 `kinetic-action: studio.env 값 N개를 실행기 환경에 넣음 (이름, …)` 줄이 남고, 값은 어디에도 남지 않는다

#### Scenario: 고친 값은 다시 시작할 때

- **GIVEN** 실행기가 떠 있는 동안 `studio.env` 의 값을 고쳤다
- **WHEN** 앱을 다시 시작하거나 프로젝트를 다시 열면
- **THEN** 실행기가 새 값으로 시작한다(떠 있는 동안에는 시작할 때의 값을 쓴다)

### Requirement: 앱이 정하는 실행기 설정은 studio.env 가 덮지 못한다

앱이 실행기를 위해 정하는 이름은 `studio.env` 에 있어도 실행기 환경에 넘어가지 않아야 한다(SHALL NOT, MUST 앱 값 유지).
그 이름은 `KINETIC_` 로 시작하는 이름(실행기 DB · 토큰 검증 · 주소 · 직접 모드 · 조정값, Studio 쪽 `KINETIC_URL` 등), `PYTHON` 으로 시작하는 이름(해석기 설정),
`PATH`, `DYLD_` · `LD_` 로 시작하는 이름(로더), 그리고 `studio.env.example` 에 적힌 Studio 자신의 설정(에이전트 · `OPENAI_*` 등 LLM 키 · 패브릭 SQL 등)이다. 넘기지 않은 이름은 프로젝트 로그에 「앱이 정하는 이름이라 뺌」으로 이름만 남는다.

#### Scenario: 실행기 DB 를 옮기려는 값

- **GIVEN** `studio.env` 에 `KINETIC_DB_URL=sqlite:////tmp/elsewhere.db` 와 `PYTHONPATH=/tmp/x` 가 있다
- **WHEN** 앱이 실행기를 띄우면
- **THEN** 실행기의 `KINETIC_DB_URL` 은 앱이 정한 `<프로젝트 데이터 폴더>/kinetic.db` 이고, `PYTHONPATH` 는 앱의 실행기 경로다
- **AND** `/tmp/elsewhere.db` 는 만들어지지 않는다

#### Scenario: Studio 자신의 설정

- **GIVEN** `studio.env` 에 `AGENT_BACKEND` · `OPENAI_API_KEY` 등 `studio.env.example` 의 Studio 설정이 있다
- **WHEN** 앱이 실행기를 띄우면
- **THEN** 그 이름들은 실행기 환경에 들어가지 않고 로그의 「뺌」 목록에 이름만 남는다(Studio 백엔드는 지금처럼 받는다)

### Requirement: 예제 시스템과 같은 비밀 이름을 써도 둘 다 동작한다

`studio.env` 에 예제 시스템의 비밀 이름이 있으면 그 값이 실행기에 들어가야 하고(SHALL), 앱은 그 예제 서비스도 같은 값으로 띄워
예제 시스템 호출이 계속 성공해야 한다(SHALL). 예제 시스템(`sample-erp` · `sample-wms` · `sample-crm`)의 비밀 이름(`ERP_API_KEY` · `WMS_BASIC` ·
`CRM_TOKEN`)은 튜토리얼이 「내 시스템」의 예시로도 쓰기 때문이다. 그 이름이 `studio.env` 에 없으면 지금처럼 설치별로 만든 값(`secrets.json`)을 쓴다 —
앱 프로세스 환경(터미널에서 띄울 때의 셸 값)에 같은 이름이 있어도 예제 값이 이긴다(0.1.4 와 같음). 예제 이름은 `studio.env` 로만 바꾼다.
`WMS_BASIC` 은 실행기의 Basic 인증과 같이 `user:password` 꼴이어야 예제 WMS 가 받는다.

#### Scenario: 튜토리얼 팁 그대로 — $ERP_API_KEY 로 등록한 내 시스템

- **GIVEN** `studio.env` 에 `ERP_API_KEY=<내 키>` 가 있고, 시스템 `my-erp` 가 「X-API-Key ← $ERP_API_KEY」로 등록돼 있다
- **WHEN** `my-erp` 의 `listPlans` 와 예제 `sample-erp` 의 `listExpediteRequests` 를 「조회」하면
- **THEN** 둘 다 HTTP 200 이다(0.1.4 는 `my-erp` 가 401 — 실행기가 예제 키를 보냄)

#### Scenario: studio.env 에 예제 비밀 이름이 없을 때

- **WHEN** `studio.env` 에 `ERP_API_KEY` · `WMS_BASIC` · `CRM_TOKEN` 이 없으면
- **THEN** 예제 서비스와 실행기는 예전처럼 `secrets.json` 의 설치별 값으로 뜨고 예제 액션이 그대로 동작한다

#### Scenario: WMS_BASIC 을 user:password 꼴이 아니게 적었을 때

- **GIVEN** `studio.env` 에 `WMS_BASIC=abc`(콜론 없음)가 있다
- **WHEN** 앱을 시작하면
- **THEN** 실행기와 예제 WMS 서비스가 같은 `abc` 를 받는다 — 예제 WMS 는 비밀번호 칸이 빈 값이라 `sample-wms` 호출을 401 로 거절하고,
  로그에는 `WMS_BASIC` 이름만 남는다(값 없음). 이 이름을 내 시스템에 쓸 때도 Basic 인증의 값 꼴은 `user:password` 다

### Requirement: 서버 모드에서는 studio.env 를 실행기에 넘기지 않는다

서버 모드(`src/server/index.js` 의 프로젝트 워커)는 SHALL NOT `studio.env` 의 값을 실행기 환경에 넘긴다(0.1.4 와 같은 동작).
서버 모드는 여러 사람이 쓰고 `studio.env` 에는 앱 자체의 키도 있으므로, 여러 사람 환경에서 시스템 비밀을 누가 어디에 두는지는 따로 정한다.
데스크톱 앱이 MCP 를 위해 띄우는 백그라운드 프로젝트 워커는 데스크톱이므로 넘긴다.

#### Scenario: 서버 모드 워커

- **GIVEN** `studio.env` 에 `PLAN_SVC_API_KEY=<키>` 가 있다
- **WHEN** 서버 모드 워커(`server: true`)로 프로젝트를 띄우면
- **THEN** 실행기 프로세스 환경에 `PLAN_SVC_API_KEY` 가 없고, 프로젝트 로그에 「서버 모드 — studio.env 값은 실행기에 넘기지 않음」이 남는다
- **AND** 예제 서비스와 실행기는 `secrets.json` 의 예제 비밀로 뜬다
