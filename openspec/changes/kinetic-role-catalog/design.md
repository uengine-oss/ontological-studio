# 설계 — 실행 역할 목록을 설정으로

구현을 마친 뒤 실제 코드에 맞춰 쓴 설계다(기본 갈래 A — 구현 먼저).

## 배경

- 액션 정책은 `roles`(누가 이 액션을 계획할 수 있나)를 가진다. 역할은 원래 IdP 의 것이라 실행기도 Studio 도 모른다. 그래서 Studio 백엔드는
  `KINETIC_ROLE_CATALOG`(JSON `[{"role", "description", "claims"}]`)를 받아 구축 프롬프트의 `[실행 역할]` 절로 에이전트에게 보이고, 에이전트는
  그 이름만 쓴다(`agent_session/service.py`, `skills/ontology-build/references/golden-commands.md` — 지어낸 이름은 정책이 아무에게도 맞지 않는다).
- 데스크톱에는 IdP 가 없어 앱이 토큰을 만든다(`kinetic.js` `token`). 0.1.4 는 목록을 `scm_operator`(공급망 예제) 하나로 고정했고, Studio 토큰에
  그 역할을, 에이전트 토큰에 `scm_operator` 를 넣었다. 그래서 정원 관리처럼 다른 업무를 구축해도 정책 역할은 `scm_operator` 였다(튜토리얼 I-13).

## 결정

```mermaid
flowchart TD
  F["프로젝트 폴더 kinetic-roles.json"] -->|있고 역할이 남으면| RC["roleCatalog(dirs)<br/>{ roles, source, rejected }"]
  F -->|없음 · 깨짐 · 남는 역할 없음| E["studio.env KINETIC_ROLES"]
  E -->|있고 역할이 남으면| RC
  E -->|없음 · 남는 역할 없음| D["기본값 scm_operator"]
  D --> RC
  RC --> LOG["프로젝트 로그: 출처 · 역할 · 뺀 까닭"]
  RC --> SE["studioEnv(ports, sec, roles)"]
  SE --> CAT["KINETIC_ROLE_CATALOG = roles<br/>→ 구축 프롬프트 [실행 역할]"]
  SE --> ST["lite-user: kinetic_admin · kinetic_approver · roles · scm_operator"]
  SE --> AT["lite-agent: roles · scm_operator"]
```

1. **설정 두 자리 + 기본값** (`kinetic.js` `roleCatalog(dirs)`).
   - 프로젝트 데이터 폴더의 `kinetic-roles.json` — 프로젝트 = 데이터 폴더이므로(9차 결정) 프로젝트마다 다른 업무의 역할을 둘 자리는 그 폴더다.
     형식은 Studio 가 이미 받는 `KINETIC_ROLE_CATALOG` 와 같은 JSON 이라 새 형식을 만들지 않았다.
   - `studio.env` 의 `KINETIC_ROLES` — 앱 전체(모든 프로젝트). 한 줄로 쓰기 쉽게 `역할=설명; 역할=설명` 꼴을 받고, JSON 도 받는다(`parseRoles`).
   - 둘 다 없으면 0.1.4 의 `scm_operator` 그대로.
2. **두 토큰이 목록을 따른다** (`studioEnv(ports, sec, roles)`, `tokenRoles`). 0.1.4 는 에이전트 토큰이 `scm_operator` 로 박혀 있어, 목록만 바꾸면
   에이전트가 고른 역할로 만든 정책을 에이전트가 쓰지 못한다 — 목록 · 사람 토큰 · 에이전트 토큰이 한 곳(`roles`)에서 나오게 했다.
3. **`scm_operator` 는 호환 역할로 늘 토큰에** — 예제 온톨로지(`seed_ontology.py`)와 이 설정 전에 만든 정책은 `scm_operator` 를 요구한다. 데스크톱은
   한 사람이 계획 · 승인 · 실행을 모두 하므로(7차 결정) 그 사람의 토큰에 역할이 하나 더 있어도 넓어지는 권한이 없다. 목록(`KINETIC_ROLE_CATALOG`)에는
   넣지 않는다 — 에이전트에게는 설정한 역할만 보인다.
4. **잘못 적은 값은 멈추지 않는다** — 이름 꼴(영문 시작 · 영문 · 숫자 · `_ . : -` · 64자)과 관리 역할(`kinetic_admin` · `kinetic_approver`)과 겹침을
   거르고, 뺀 까닭을 로그에 남긴다. 남는 역할이 없거나 JSON 이 깨진 출처는 다음 출처로 넘어간다. 역할 이름의 뜻은 보지 않는다(꼴만 — 구조 규칙).
   **클레임은 뺀다** — 형식은 `KINETIC_ROLE_CATALOG` 처럼 `claims` 를 받지만, 데스크톱 토큰에는 클레임 값이 없어 에이전트가 클레임으로 범위를 건 정책
   (`target.unit == actor.org_unit` 등)은 아무에게도 맞지 않는다. 그래서 목록에서 지우고 까닭을 로그에 남긴다(`roleCatalog`). 클레임 값을 받아 토큰에 넣는 것은
   사람별 신원(SSO)과 함께 정할 일이라 하지 않았다.
5. **읽는 때** — `runtime.js` boot 가 Studio 를 띄우기 전에 한 번(`s.kineticEnv`). 외부 실행기(`studio.env` 의 `KINETIC_URL`)를 쓰면 토큰 · 목록도
   그쪽에서 오므로(`KINETIC_STUDIO_TOKEN` 등) 이 설정은 쓰지 않는다. 서버 모드 · MCP 백그라운드 워커도 같은 `runtime.js` 를 지나 그 프로젝트의 설정을 따른다.

### 시작 흐름

```mermaid
sequenceDiagram
  participant R as runtime.js boot()
  participant K as kinetic.js
  participant S as services.startStudio
  participant B as Studio 백엔드 · MCP
  R->>K: roleCatalog(dirs)
  K-->>R: { roles, source, rejected }
  R->>R: log(실행 역할(출처): …) · log(뺀 까닭)
  R->>K: studioEnv(ports, sec, roles)
  K-->>R: KINETIC_URL · 토큰 둘 · KINETIC_ROLE_CATALOG
  R->>S: startStudio(…, kineticEnv)
  S->>B: 환경으로 넘김
  B->>B: 구축 프롬프트 [실행 역할] ← role_catalog()
```

### 모듈

```mermaid
classDiagram
  class kinetic_js {
    -parseRoles(value) roles, rejected
    +roleCatalog(dirs) roles, source, rejected
    -tokenRoles(roles) string[]
    +studioEnv(ports, sec, roles)
    ROLES_FILE = kinetic-roles.json
    SAMPLE_ROLE = scm_operator
  }
  class runtime_js {
    boot()
  }
  class services_js {
    +readUserEnv(file)
    +startStudio(rt, dirs, ports, sec, kineticEnv)
  }
  class client_py {
    +role_catalog()
  }
  runtime_js --> kinetic_js : roleCatalog · studioEnv
  kinetic_js --> services_js : readUserEnv
  runtime_js --> services_js : startStudio
  services_js ..> client_py : KINETIC_ROLE_CATALOG (환경)
```

### 배포

배포 모양은 바뀌지 않는다 — 새 프로세스 · 포트가 없고, 새 파일은 사람이 만들 때만 있는 `kinetic-roles.json` 하나다. 다음 패키지(`npm run dist` · CI)에 함께 나간다.

## 고르지 않은 안

| 안 | 고르지 않은 까닭 |
|---|---|
| studio.env 하나만 | `studio.env` 는 앱 전체가 함께 쓴다 — 예제 프로젝트(공급망)와 정원 관리 프로젝트를 한 앱에서 쓰면 역할이 섞인다 |
| projects.json 의 프로젝트 항목에 역할 칸 | 그 파일은 앱이 고치는 목록이고 고칠 화면이 없다. 손으로 고치다 깨지면 프로젝트 목록이 상한다 |
| 목록이 바뀌면 `scm_operator` 를 토큰에서 뺌 | 예제 온톨로지 · 이미 만든 정책의 액션이 갑자기 「권한 없음」이 된다. 사람 하나의 데스크톱에서 얻는 것이 없다 |
| 화면에서 역할 편집 | 범위 밖(요청은 「간단하게 · 문서화」) |
| 이미 만든 정책의 역할 이름을 새 목록으로 바꿔 줌 | 뜻을 보고 짝지어야 하는 일 — 사람이 액션 편집에서 고친다 |

## 재사용

- 형식은 Studio 백엔드의 `KINETIC_ROLE_CATALOG`(`kinetic/client.py` `role_catalog`)와 같고, 백엔드 · 구축 프롬프트 · 스킬은 고치지 않았다.
- `studio.env` 는 `services.readUserEnv`(같은 파서)로 읽는다.
- Process GPT 본판에는 이 데스크톱 토큰 발급이 없어(실행기와 토큰은 Ontologic 의 것) 다시 쓸 구현이 없다.

## 여러 사용자 · 여러 대

- 데스크톱은 한 사람 — 7차 결정(사람 토큰이 계획 · 승인 · 실행) 그대로다. 사람마다 다른 역할(SSO)은 범위 밖이다.
- 서버 모드는 프로젝트마다 워커가 따로 돌므로 프로젝트 폴더의 `kinetic-roles.json` 을 그 워커가 읽는다. 서버 모드의 토큰도 지금처럼 프로젝트 공용이다
  (사람별 역할은 `TODO(SSO)` 와 같은 자리의 후속 일).

## 위임 판단

- 설정 자리(프로젝트 파일 > studio.env > 기본값)와 형식(`역할=설명;` · JSON)은 proposal 이 「간단하게 · 문서화」 범위에서 구현자에게 맡겼다.
- `scm_operator` 를 호환 역할로 늘 토큰에 두는 것도 구현 때 정했다 — 예제와 예전 정책을 깨지 않으려는 것이다.
