# 설계 — 액션 실행기가 studio.env 의 사용자 값을 받게

구현을 마친 뒤 실제 코드에 맞춰 쓴 설계다(기본 갈래 A — 구현 먼저).

## 배경

- 시스템 등록에는 인증 비밀의 **환경변수 이름**만 남는다(`auth.secret_env`). 실행기(kinetic-action, 직접 모드)가 시스템을 부를 때
  `app/sysauth.py` 가 `os.environ[이름]` 을 읽어 헤더에 붙이고, 「연결 테스트」는 그 이름이 실행기 환경에 있는지(`missing_env`)를 본다.
- 0.1.4 의 `src/main/kinetic.js` `start()` 는 실행기를 `pyEnv()`(= 앱 프로세스 환경) + 예제 비밀 세 개(`ERP_API_KEY` · `WMS_BASIC` ·
  `CRM_TOKEN`) + 앱 설정(`KINETIC_*`)으로만 띄웠다. `studio.env` 는 Studio 백엔드(`services.studioEnv`)에만 들어갔다.
  Finder 로 띄운 앱의 프로세스 환경에는 사람이 셸에 둔 값도 없으므로, 사람이 비밀을 넣을 곳이 사실상 없었다.
- 튜토리얼 「시스템」 장(`demo/chapters/scripts/systems.json`)은 「여러분이 등록하는 시스템 — studio.env 에 `ERP_API_KEY=...`」라고 안내한다.
  이 이름은 예제 `sample-erp` 의 비밀 이름과 같다.

## 결정

```mermaid
flowchart LR
  ENV["studio.env<br/>(앱 데이터 폴더, 0600)"] -->|readUserEnv| F{"userEnvForKinetic<br/>앱이 정하는 이름인가?"}
  F -->|"KINETIC_* · PYTHON* · PATH · DYLD_* · LD_* · Studio 설정"| B["뺌 — 로그에 이름만"]
  F -->|그 밖의 이름| P["passed"]
  SEC["secrets.json<br/>예제 비밀(설치별)"] --> S["secretsEnv(sec, user)<br/>같은 이름이 studio.env 에 있으면 그 값"]
  ENV --> S
  P --> K["kinetic-action 환경<br/>pyEnv → passed → secretsEnv → KINETIC_*(앱)"]
  S --> K
  S --> SVC["예제 서비스 erp · wms · crm 환경<br/>pyEnv → secretsEnv → SAMPLE_DSN"]
  K -->|"sysauth: os.environ[secret_env]"| SYS["등록한 시스템"]
```

1. **studio.env 전체를 넘기고, 앱이 정하는 이름만 뺀다** (`kinetic.js` `RESERVED_FOR_KINETIC`, `userEnvForKinetic`).
   - 뺄 이름: `KINETIC_*`(실행기 DB · 토큰 검증 · 주소 · 직접 모드 · 조정값(`KINETIC_CONCURRENCY` 등) — 덮이면 상태가 다른 곳에 쌓이거나
     토큰 검증이 풀린다. 조정값도 앱이 정한다. Studio 쪽 `KINETIC_URL` · 토큰도 실행기와 무관), `PYTHON*`(해석기 · 모듈 경로 — 덮이면 실행기가 뜨지 않는다),
     `PATH`(Windows `Path` 포함), `DYLD_*` · `LD_*`(로더 주입), 그리고 `studio.env.example` 에 적힌 Studio 자신의 설정(에이전트 · `OPENAI_*` 등 LLM 키 ·
     `NEO4J_*` · 패브릭 SQL · 지도 서버 등, `STUDIO_SETTINGS`) — 실행기는 쓰지 않고, 시스템의 비밀 이름이 앱 키에 닿지 않게 한다.
     `test/kinetic-env.test.js` 가 예시 파일의 이름을 모두 읽어 이 목록이 빠짐없는지 본다(새 Studio 설정을 예시에 적으면 시험이 알린다).
   - 환경 합치는 순서: `pyEnv`(프로세스 환경 + 해석기 설정) → 넘긴 사용자 값 → 예제 비밀 → 앱의 `KINETIC_*`. 앱 값이 마지막이라 빼는 목록을
     놓쳐도 앱이 직접 넣는 이름은 사용자 값이 덮지 못한다.
   - 로그(`project.log`/`desktop.log`)에는 넘긴 이름과 뺀 이름만 쓴다. 값은 쓰지 않는다.
2. **예제 비밀 이름이 겹치면 사용자 값이 이기고, 예제 서비스도 같은 값으로 띄운다** (`secretsEnv(sec, user)`).
   튜토리얼이 예제와 같은 `ERP_API_KEY` 를 「내 시스템」 예시로 쓰므로, 겹침은 드문 일이 아니라 따라 하면 생기는 일이다.
   예제 서비스와 실행기가 같은 함수로 값을 받으므로 둘은 늘 맞는다 — 예제 시스템도, `$ERP_API_KEY` 로 등록한 내 시스템도 동작한다.
3. **읽는 때는 실행기 시작 때 한 번.** 실행기는 프로세스 환경을 시작 때 받는다. 앱 재시작 · 프로젝트 전환(서비스 재시작)에서 다시 읽는다.
   데스크톱이 MCP 를 위해 띄우는 백그라운드 프로젝트 워커도 같은 `runtime.js` → `kinetic.start()` 를 지나므로 같은 규칙이다.
4. **서버 모드에서는 넘기지 않는다** (`server/index.js` `workerOptions` 의 `server: true` → `worker.js` → `createRuntime({ server })` →
   `kinetic.start({ userEnv: false })`). 서버 모드는 여러 사람이 쓰고 `studio.env` 에는 앱 자체의 키(LLM 키 등)도 있다. 여러 사람 환경에서
   시스템 등록 권한과 시스템 비밀을 어디에 둘지는 아직 정하지 않았으므로, 서버 모드는 0.1.4 의 동작(넘기지 않음)을 그대로 둔다.
   데스크톱은 한 사람이 그 파일의 주인이라 넘긴다.
5. `studio.env.example` 의 낡은 설명(「kinetic-action 은 이 패키지에 없다」)을 고치고 「내 시스템의 인증 비밀」 절을 더했다.
   이미 설치된 사람의 `studio.env` 는 바뀌지 않으므로 `docs/DEVELOPMENT.ko.md` 「액션」 절에도 같은 내용을 적었다.

### 시작 흐름

```mermaid
sequenceDiagram
  participant R as runtime.js boot()
  participant K as kinetic.start()
  participant E as services.readUserEnv
  participant P as procs.start
  R->>K: start(rt, dirs, ports, sec, { sample, log, userEnv: !server })
  alt 데스크톱 (userEnv true)
    K->>E: studio.env
    E-->>K: { 이름: 값 }
    K->>K: userEnvForKinetic → passed · blocked
    K->>R: log(넘긴 이름 · 뺀 이름)
  else 서버 모드 (userEnv false)
    K->>R: log(서버 모드 — 넘기지 않음)
  end
  K->>P: erp · wms · crm (pyEnv + secretsEnv(sec, user) + SAMPLE_DSN)
  K->>P: kinetic (pyEnv + passed + secretsEnv(sec, user) + KINETIC_*)
```

### 모듈

```mermaid
classDiagram
  class kinetic_js {
    +userEnvForKinetic(user) passed, blocked
    +secretsEnv(sec, user) 예제 비밀
    +start(rt, dirs, ports, sec, opts)
    RESERVED_FOR_KINETIC
    SAMPLE_SECRETS
  }
  class runtime_js {
    +createRuntime(rt, dirs, log, hooks, sample, server)
  }
  class worker_js {
    OG_WORKER.server
  }
  class server_index_js {
    workerOptions() userKey, server
  }
  class services_js {
    +readUserEnv(file)
  }
  server_index_js --> worker_js : fork
  worker_js --> runtime_js : createRuntime
  runtime_js --> kinetic_js : start
  kinetic_js --> services_js : readUserEnv
```

### 배포

배포 모양은 바뀌지 않는다 — 새 프로세스 · 포트 · 파일이 없고, 실행기 · 예제 서비스를 띄우는 환경만 바뀐다. 다음 패키지(`npm run dist` · CI)에 함께 나간다.

## 고르지 않은 안

| 안 | 고르지 않은 까닭 |
|---|---|
| 등록된 시스템이 쓰는 이름만 골라 넘기기(허용 목록) | 실행기 DB(`kinetic.db`, SQLite)를 앱(Node — Electron 33 에는 내장 sqlite 없음)이 읽어야 하고, 실행기가 뜬 뒤 등록한 시스템은 어차피 재시작해야 한다. 「studio.env 에 넣으면 된다」는 튜토리얼 안내와도 멀어진다 |
| 접두어를 둔 전용 칸(`KINETIC_SECRET_*` 만 넘김) | 튜토리얼 · 화면 자리글(`CMMS_API_KEY` 등)과 어긋나고, 사람이 이름을 두 번 바꿔 적어야 한다 |
| 예제 비밀 이름을 바꾸기(`OG_SAMPLE_ERP_API_KEY` 등) | 등록 이관이 필요하고, 튜토리얼 영상 · 장의 「`X-API-Key ← $ERP_API_KEY`」 화면과 달라진다 |
| 예제 값이 이기기 | 튜토리얼 팁 그대로 따라 한 사람의 시스템이 계속 401 — 이번 결함 그대로 |
| 실행기를 재시작하는 화면 단추 | 범위 밖(비밀 보관함 UI 와 함께 따로). 지금은 앱 재시작 |
| 서버 모드에서도 넘기고 시스템 등록만 관리자로 확인하기 | Studio 백엔드 · 게이트웨이의 권한 설계가 필요한 별도 일. 이번 결함(데스크톱 튜토리얼)의 범위를 넘는다 — 후속 change 로 |
| 서버 모드에서는 접두어 · 이름 목록(`KINETIC_PASS_ENV`)만 넘기기 | 새 설정이 생긴다 — 서버 모드의 시스템 비밀 다루기와 함께 후속에서 정한다 |

## 재사용

- `services.readUserEnv`(Studio 백엔드와 같은 파서 — 따옴표 벗기기 · 빈 값 무시가 같다).
- 실행기 쪽은 고치지 않았다(`sysauth.py` · 연결 테스트의 `missing_env` 가 이미 환경을 본다).
- 「사용자 값 → 앱 값을 마지막에」 순서는 Studio 백엔드 환경을 만드는 `services.studioEnv` 와 같은 방식이다.
- Process GPT 본판에는 kinetic-action 실행기가 없어(실행기는 Ontologic 의 것) 다시 쓸 구현이 없다.

## 여러 사용자 · 여러 대

- 데스크톱은 한 사람, `studio.env` 는 앱 전체(모든 프로젝트)가 함께 쓰는 파일이다(`dataDirs.userEnv` = 뿌리 폴더). 프로젝트마다 다른 비밀은
  지금 구조로는 이름을 달리해 넣는다.
- 서버 모드는 여러 사람이 쓰므로 `studio.env` 를 실행기에 넘기지 않는다(결정 4). 동작은 0.1.4 그대로다. 서버 모드의 시스템 비밀을 어떻게 다룰지는 후속으로 정한다.

## 보안

- 비밀은 실행기 프로세스 환경에만 있다. 등록 정보 · 연결 테스트 응답(이름만) · 로그(이름만)에는 값이 없다. 시험 증빙도 값을 가렸다.
- 실행기는 등록한 시스템의 `secret_env` 이름으로 자기 환경의 값을 읽는다. 데스크톱에서는 그 환경의 주인이 시스템을 등록하는 사람과 같고
  (0.1.4 에서도 터미널에서 띄우면 셸의 값이 실행기에 들어갔다), 채팅 에이전트의 도구에는 시스템 등록이 없다(`kinetic/mcp_tools.py`).
  서버 모드는 결정 4 로 0.1.4 그대로 둔다.
- 빼는 목록 밖의 이름은 모두 넘긴다 — 실행기 자신의 설정은 모두 `KINETIC_*` 라 막히지만, 라이브러리가 읽는 일반 이름(`HTTPS_PROXY` · `SSL_CERT_FILE` 등)은
  막지 않는다. 내 시스템이 프록시 · 사내 인증서 뒤에 있으면 필요한 값이고, 데스크톱에서는 그 파일의 주인이 같은 사람이다(위임 판단).
