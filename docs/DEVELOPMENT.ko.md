# Ontological Studio — 개발자 문서

소개·내려받기·튜토리얼·영상은 저장소 첫 화면([README.md](../README.md), 영어)에 있다. 이 문서는 구성·빌드·실측·검증·제한 사항을 다룬다.

Ontological Studio 는 Ontology Studio 를 **Neo4j 없이**, **Docker/Podman 없이** 돌리는 Electron 데스크톱 앱이다(macOS Apple Silicon·Intel, Windows x64).
그래프 저장소는 Ontological DB(데이터 패브릭 내장)이고, PostgreSQL 은 **하나만** 띄운다.
그 하나가 Ontological 의 저장소이면서 예제 업무 데이터(ERP·WMS·CRM)를 담은 원천 DB 이기도 하다.

![홈 — 무엇을 하고 싶으신가요?](00-home.png)

## 라이선스

**GNU AGPL v3 + 제7조 추가 조건** (`LICENSE`, `LICENSE-ADDITIONAL-TERMS.md` / `.ko.md`), 상표는 `TRADEMARKS.md` / `.ko.md`,
제3자 구성 요소는 `THIRD_PARTY_NOTICES.md`. Copyright © 2026 유엔진솔루션즈.

- 코드는 누구나 쓰고 고치고 배포할 수 있다(AGPL — 고친 것을 배포하거나 네트워크 서비스로 쓰면 소스도 공개).
- **개발사 표시를 지우거나 바꿀 수 없다**: 유엔진 로고·Ontological Studio 로고와 「유엔진솔루션즈 개발」 문구(www.uengine.org
  링크)를, 고친 판이나 다른 제품에 통합한 경우에도 그대로 둔다. 이 앱에서는 탭 줄 오른쪽(모든 탭 위)·Studio 레일 아래·
  포털 레일 아래에 유엔진 로고(링크, 문구는 툴팁), 부팅 화면·정보(About) 창에 문구까지 있다.
- 이름·로고는 상표 정책을 따른다 — 대한민국에서는 영리 사용(판매·SaaS·SI·제안서·공공 입찰 등)에 서면 계약이 필요하다.
- 이 조건 없이 쓰려면(화이트라벨·OEM 등) 상용 라이선스.

창은 **탭형**이다. 타이틀바가 곧 탭 줄이고, 첫 탭은 홈(입구)이다. Studio 의 각 화면과 Ontological 포털을
탭으로 나란히 띄우고, 탭을 새 창으로 떼어 낼 수 있다(§1 「창과 탭」).
화면은 Ontological 포털과 같은 디자인(팔레트·청록 강조색·선 아이콘·작은 대문자 라벨·데이터는 고정폭 글꼴)으로 맞췄다(§1 「화면」).

![데이터소스 탭 — Ontological 데이터 패브릭](04-datasource-tab.png)

## 1. 구성

```
Electron main (Ontological Studio.app)
 ├─ 창(TabWindow, src/main/tabs.js) — 기본 타이틀바 없음, 신호등이 앱의 38px 탭 줄 안에 놓인다
 │    ├─ 셸 페이지  /lite-shell/   탭 줄 + 홈(입구)            ← 창 자신의 webContents
 │    └─ 탭마다 WebContentsView   Studio 인스턴스(/?view=… · ?session=… · ?ds=…) 또는 포털(:27474)
 ├─ PostgreSQL 16.15  (자식 프로세스, 127.0.0.1 TCP 만, 유닉스 소켓 없음)
 │    ├─ DB ogstudio   ← Ontological 확장(ontological + vector) + 원천 커넥터 postgres_fdw · mysql_fdw · oracle_fdw · tds_fdw
 │    │                  그래프 `ontology` = Studio 가 온톨로지를 만드는 곳, 그래프 `sample` = 예제의 가상 노드·관계
 │    └─ DB sample     ← 예제 업무 데이터: 스키마 erp / wms / crm (읽기 전용 롤 fabric_ro, 서비스 롤 sample_svc)
 │          ▲  postgres_fdw 루프백 (같은 인스턴스)
 │          └─ CREATE DATASOURCE erp|wms|crm … / CREATE VIRTUAL NODE … (데이터는 복사하지 않음)
 ├─ ontological-bolt   Bolt 게이트웨이 (Rust, 6~7 MB RSS) → ogstudio
 ├─ ontological portal Ontological 콘솔 + 관리 API(/api/cypher, /api/schema-change …)
 │                     Electron 자신의 Node 로 실행 (ELECTRON_RUN_AS_NODE=1, Node 별도 번들 없음)
 ├─ Studio backend     FastAPI (번들 CPython 3.12) — NEO4J_URI=bolt://…ontological-bolt
 ├─ Studio MCP         ontology_mcp (HTTP) — 질의응답·보드가 경유하는 표준 MCP (툴마다 `project` 로 다른 프로젝트 조회 가능)
 ├─ kinetic-action     액션 실행기 (FastAPI + MCP, 직접 모드: 등록 시스템의 base_url 을 직접 부르고 인증을 붙인다)
 │                     계획 → 정책(CEL) → 사람 승인 → 단계 실행(사가) → 실패 시 역순 보상 · 취소. 상태는 <userData>/kinetic.db
 ├─ 예제 시스템 3개    sample-erp(X-API-Key) · sample-wms(Basic) · sample-crm(Bearer) — FastAPI, 각자 DB sample 의 자기 스키마만 고친다
 └─ 로컬 origin (main 프로세스 안의 http 서버)
      /             Studio SPA (VITE_GRAPH_CONSOLE=ontological 빌드, 이 패키지의 overlay·patch 포함)
      /lite-shell/  셸 페이지 (src/renderer/shell — 같은 origin 이라 /api·테마 설정을 함께 쓴다)
      /api, /mcp    → backend / MCP 리버스 프록시 (SSE 그대로 통과)
      /app/*        portal-info · status
      /fabric-bridge, /api/gateway/{data-fabric,text2sql}
                    → **패브릭 브리지**: Studio 가 data-fabric/text2sql 서비스에 묻던 카탈로그
                      질문(데이터소스·테이블·컬럼·샘플)을 Bolt 패브릭 문장으로 답한다
      /fabric-bridge/fabric/*
                    → 「데이터소스」 탭: 데이터소스 연결·해제·새로 읽기, 가상 노드·관계 생성·삭제 (아래)
      /kinetic-idp/jwks.json
                    → kinetic-action 이 토큰을 검증하는 공개키. 앱이 설치별 RSA 키로 Studio·에이전트 토큰을 발급한다
```

없어진 것: Neo4j, MindsDB, data-fabric(:8004)·neo4j-text2sql(:8020) 서비스, Docker/Podman VM.

### 계층 규칙
Studio 는 Ontological 내부(SQL 함수·og_catalog)를 직접 건드리지 않는다. 통로는 두 개뿐이다.

- **Bolt** — Studio backend/MCP(neo4j 드라이버), 패브릭 브리지·첫 실행 시드(neo4j-driver JS).
  패브릭은 `SHOW DATASOURCES`, `SHOW TABLES FROM erp`, `CREATE VIRTUAL NODE …`, `MATCH …` **문장**으로만 다룬다.
- **관리 API** — `ONTOLOGICAL_ADMIN_DEV_URL` = 포털.
- **그래프가 Neo4j에 있는 프로젝트** — Bolt는 사용자의 Neo4j로 가고 포털은 없다. 데이터소스 문장은 패브릭 브리지가
  `og_fabric`을 직접 호출한다(`src/main/fabric-direct.js`, `SELECT fabric.run($1, $2)`). 아래 「그래프 저장소」 참고.

예외는 설치 단계(initdb, `CREATE DATABASE`, `CREATE EXTENSION`, 그래프·`_Entity` 루트 타입 생성, 예제 DB 적재)뿐이며,
ontology-studio 의 `scripts/ontological-entrypoint.sh` 가 컨테이너에서 하던 일과 같다 (`src/main/postgres.js`).

### 창과 탭
- **홈(입구)** — "무엇을 하고 싶으신가요?" 카드 8개(온톨로지 구축 · 질의·액션 · 데이터소스 · Ontological Portal ·
  앱 빌더 · 품질 검수 · 시스템 등록 · 설정)와 최근 항목 표(대화 · 온톨로지 · 대시보드 · 데이터소스, 종류별 거르기·검색).
  카드에는 상태 배지가 붙는다(쓸 수 있는 에이전트 없음 → 「에이전트 설정 필요」, kinetic 없음 → 「별도 서비스」). 왼쪽 아래는 Ontological 연결과 에이전트(Claude Code / Codex / 내장).
- **탭** — 카드·최근 항목·링크가 새 탭을 연다. Studio 탭은 독립된 Studio 인스턴스라 각자 다른 화면·대화를 들고 있고,
  포털 탭은 포털 그대로다. 탭 제목은 Studio 의 현재 화면을 따라간다. 홈의 행을 누르면 그 대화(`?session=`)나
  그 데이터소스(`?ds=`)로 바로 연다(`patches/studio-frontend` 의 AppShell 시작 화면 처리).
- **창** — 탭 오른쪽 클릭 「새 창으로 분리」(다시 읽지 않고 옮긴다), 탭 줄의 새 창 버튼(⌘N).
- **단축키** — ⌘T 홈 · ⌘W 탭 닫기(홈에서는 창 닫기) · ⌘1 홈, ⌘2~8 탭, ⌘9 마지막 탭 · ⌃Tab/⌃⇧Tab · ⌘R 탭 새로고침 · ⌥⌘I 탭 개발자 도구.
  가운데 클릭으로 탭 닫기.
- **테마** — 탭 줄의 해/달 버튼. 같은 origin 의 `localStorage['os-theme']` 하나를 셸과 모든 Studio 탭이 같이 쓰고, 바뀌면 열린 탭이 즉시 따라간다.
- preload(`src/preload/index.js`)가 `window.liteShell` 만 노출한다. 탭 조작은 그 창의 셸 페이지가 부를 때만,
  설정 파일·로그 열기는 정해진 대상만 받는다(main 이 보낸 쪽을 확인).

### 프로젝트 — 데이터가 서로 분리된 작업 단위
데이터소스 · 가상 노드 · 온톨로지 · 대화 · 품질 검수 · 대시보드 · 코드 앱 · 발행본 · 시스템 등록 · 액션 계획/실행 기록이
모두 **프로젝트별 데이터 폴더**에 따로 저장된다(`src/main/projects.js`). 한 프로젝트의 것은 다른 프로젝트에서 보이지 않는다.

| 위치 | 내용 |
|---|---|
| `<userData>/projects.json` | 프로젝트 목록 `{ active, projects: [{ id, name, description, sample, created_at }] }` |
| `<userData>/` | **기본 프로젝트**(`default`) — 프로젝트 기능 이전의 데이터 폴더 그대로. 옮기지 않는다 |
| `<userData>/projects/<id>/` | 그 밖의 프로젝트: `pgdata`(PostgreSQL 클러스터 — 그래프·데이터소스), `sessions.db`, `boards/`, `codeapps/`, `releases/`, `kinetic.db`, `sandbox/`, `secrets.json`, `logs/` |
| `<userData>/` 공용 | `studio.env`(에이전트·키), `settings.json`(언어), `ports.json`, `run/`(pid — 어느 프로젝트의 고아든 회수), `logs/desktop.log`·`server.log` |

- **한 번에 하나**가 돈다(포트는 앱 것). 프로젝트를 바꾸면 열린 탭을 닫고, 서비스를 멈춘 뒤 다른 폴더로 다시 띄운다
  (`index.js` `switchProject`, `tabs.reset` → 부팅 화면에 프로젝트 이름). 이미 만든 프로젝트는 3~5초, 처음 여는 프로젝트는 initdb 를 포함해 5초 남짓.
- **화면**: 홈 왼쪽 위 프로젝트 선택(전환 · 이름/설명 바꾸기 · 삭제 · 새 프로젝트), 탭 줄 오른쪽의 프로젝트 칩(어느 탭에서든 지금 프로젝트), 메뉴 「프로젝트」.
  Studio 안에서는 레일 맨 위 로고가 홈으로 가는 링크이고(데스크톱: 홈 탭, 서버 모드: `/lite-shell/`), 그 아래 프로젝트 버튼으로 바로 전환한다
  (`overlay/studio-frontend/src/lite/ProjectSwitcher.vue`·`project-nav.js`, 패치 `0010`). Studio 탭은 목록·전환만 할 수 있고 만들기·삭제는 홈에서.
  삭제는 main 의 확인 창을 거치고, 기본 프로젝트와 지금 열린 프로젝트는 지울 수 없다. preload `liteShell.projects(op, arg)` 는 셸 페이지만 부를 수 있다(탭·코드 앱은 못 부름).
- **예제 포함**(새 프로젝트 대화상자): 켜면 예제 데이터소스(erp·wms·crm)·예제 시스템 3개·「공급망 운영 (예제)」를 첫 시작에 만든다.
  끄면(기본) 예제 시스템 프로세스도 띄우지 않는 빈 프로젝트다(`createRuntime({ sample })`). 기본 프로젝트는 예제 포함.
- **그래프 저장소**(새 프로젝트 대화상자): Ontological DB(기본) 또는 사용자가 운영하는 Neo4j. 아래 절 참고. 만든 뒤에는 바꿀 수 없다.
- 특정 프로젝트로 띄우기: `ONTOLOGICAL_STUDIO_PROJECT=<id>`(녹화·시험).
- **서버 모드 — 접속자마다 자기 프로젝트**: 고른 프로젝트는 사람마다 따로다(쿠키 `og_project` — 두 리스너가 같이 씀, 계정별로 `<userData>/project-choices.json`).
  프로젝트마다 워커 프로세스(`src/server/worker.js`, 자기 포트 `<프로젝트>/ports.json`·pid `<프로젝트>/run`)가 돌고, 공개 리스너가 그 사람의 워커로 넘긴다.
  기본 프로젝트 워커는 늘 돈다(앱의 원래 포트 27900·27687·27810 — 이 PC 의 다른 서비스가 부르는 곳). 다른 프로젝트는 누가 고를 때 뜨고(그동안 "준비하는 중" 페이지),
  `STUDIO_PROJECT_IDLE_MINUTES`(30) 동안 요청이 없으면 멈춘다. 처음 접속하는 사람은 `STUDIO_PROJECT` 또는 `projects.json` active 의 프로젝트를 연다.
  전환은 로그인한 누구나(자기 것만 바뀐다), 만들기·이름 바꾸기·삭제는 Process GPT 관리자만, 홈 화면에서만(`/app/projects`, 코드 앱 `/apps/*` 은 Referer 로 거른다).
  삭제는 이름을 다시 입력해야 하고, 그 프로젝트의 워커를 멈춘 뒤 지운다. 서버 잠금 파일은 `<userData>/server.pid`.
  명령줄: `node src/server/index.js project list | create "<이름>" [--sample] [--open] | open <id> | remove <id>`(remove 는 서버를 멈춘 상태).
- **Studio MCP 의 프로젝트 지정**: 읽기 전용 MCP(:27810 `/mcp`) 툴 8개가 선택 인자 `project`(id 또는 이름)를 받고, 연결 기본값은
  `?project=<id>` 또는 헤더 `X-OG-Project` 로 준다. 우선순위는 툴 인자 > 연결 기본값 > 그 MCP 의 프로젝트(기존 동작)이고, 주지 않으면 결과가 예전과 같다.
  다른 프로젝트 호출은 MCP 게이트웨이(`127.0.0.1:27811`, `STUDIO_MCP_GATEWAY_PORT`, `src/main/mcp-gateway.js`)가 그 프로젝트 워커를 띄워 넘긴다.
  서버 모드와 데스크톱 앱이 같은 코드를 쓴다. 데스크톱 앱은 열린 프로젝트를 앱 포트로 직접 돌리고, MCP 가 찾는 **열려 있지 않은 프로젝트**만
  창 없는 백그라운드 워커(`src/server/worker.js`, 자기 포트·pid 폴더)로 띄운다 — 동시에 2개까지(`STUDIO_MCP_BACKGROUND_PROJECTS`, 하나에 약 0.8 GB,
  넘으면 가장 오래 안 쓴 것부터 정지), `STUDIO_PROJECT_IDLE_MINUTES`(30) 동안 호출이 없으면 정지. 그 프로젝트로 앱을 전환하면 워커를 먼저 내리고,
  앱을 끝내면 모두 내린다. 데스크톱 설정은 studio.env, 게이트웨이 포트가 쓰이고 있으면 빈 포트(`<userData>/mcp-gateway.json`).
  목록은 새 툴 `ontology_list_projects`, 범위 제한은 studio.env `MCP_ALLOWED_PROJECTS`(기본 `*`). 패치 `studio-backend/0008`.
  스펙·사용 흐름·에러 코드는 [`mcp-project-scope.ko.md`](mcp-project-scope.ko.md).


### 그래프 저장소 — Ontological DB 또는 Neo4j
프로젝트를 만들 때 고른다. Neo4j는 사용자가 운영하는 서버(5.15 이상, Community 가능, APOC 불필요)에 **접속만** 한다. 설치·백업은 하지 않는다.
이 프로젝트의 PostgreSQL에는 `og_fabric`(데이터 패브릭)만 설치되고, 그래프·온톨로지 발행본·적재한 엔터티는 Neo4j에 저장된다.

| 항목 | Neo4j 프로젝트에서 달라지는 것 | 코드 |
|---|---|---|
| 접속 정보 | 주소·계정·데이터베이스는 `projects.json`, 비밀번호는 프로젝트 폴더의 `secrets.json`(0600). 저장된 비밀번호는 저장한 주소와 계정에만 보낸다 | `src/main/graph-store.js`, `projects.js` |
| 만들기 전 확인 | 버전, 쓰기 권한(트랜잭션을 되돌린다), 이미 있는 노드 수. 데이터가 있으면 확인을 받는다. 프로젝트마다 데이터베이스 하나 | `graph-store.js` `check`·`requested` |
| 기동 | Neo4j 접속을 먼저 확인하고, 실패하면 이유를 표시하고 기동하지 않는다. Bolt 게이트웨이와 포털은 띄우지 않는다 | `runtime.js` |
| 데이터소스 | 목록·등록·갱신·삭제·미리보기는 `og_fabric` 직접 호출. SQL 조회(`FABRIC_BRIDGE_SQL`)가 기본으로 켜진다. 가상 노드·가상 관계 없음 | `fabric-direct.js`, `fabric-bridge.js` |
| 원천 테이블 적재 | 발행한 온톨로지의 클래스와 관계를 원천에서 묶음으로 적재한다. 바인딩은 유지하고 클래스마다 조회 위치(원천·적재본)를 정한다. 아래 「원천 테이블 적재」 | `src/main/neo4j-load.js`, 화면 `src/lite/FabricLoadPanel.vue`, 백엔드 `patches/studio-backend/0029` |
| 상위 클래스 조회 | 노드에 상위 클래스의 라벨을 함께 붙인다(기준 온톨로지가 있는 스키마). 상위 클래스를 바꾸거나 발행하면 다시 맞춘다 | 백엔드 `ontology/graph_store.py` |
| 전체 삭제 | Studio가 만든 라벨의 노드와 `ont_pub_*` 제약만 삭제한다. 다른 프로그램의 데이터는 유지한다 | 〃 |
| 시점 조회 | `as_of`, `known_at`을 오류로 거부한다(Neo4j는 조건을 무시하고 현재 값을 반환한다) | 〃 |
| 읽기 전용 질의 | 파일·주소를 읽거나 문자열로 받은 질의를 실행하는 프로시저와 APOC 함수를 거부한다(에이전트, 코드 앱) | 〃, `codeapps.js` |
| 없는 기능 | Ontological Portal, Platform 발행, 릴리스 배포, 가상 노드 바인딩(`fabric:<그래프>`) — 화면에서 숨기고 API는 안내 오류를 낸다 | `web.js`, `src/lite/graph-store.js` |

- 화면은 하나의 빌드다. 셸이 `index.html`에 `<meta name="graph-store" content="neo4j">`를 넣고, SPA가 그 값을 읽는다.
- 서버 모드에서 Neo4j의 주소와 계정은 관리자에게만 보인다. 접속 정보를 바꾸면 그 프로젝트의 워커를 멈추고, 다음 접속에서 새 주소로 기동한다.
- 명령행: `NEO4J_PASSWORD=… node src/server/index.js project create "<이름>" [--sample] --neo4j bolt://host:7687 [--user neo4j] [--database neo4j]`.
  비밀번호는 인자로 받지 않는다. 주소 변경은 `project neo4j <id> --neo4j …`.
- 프로젝트를 삭제해도 Neo4j의 데이터는 삭제하지 않는다.
- 연결 방법, 연동 확인용 조회문과 정답, 적재 시간: [Neo4j 연동](neo4j-mode.ko.md)
- 시험: `NEO4J_TEST_URI=bolt://… NEO4J_TEST_PASSWORD=… node --test --test-concurrency=1 test/graph-store.test.js test/neo4j-load.test.js test/backend-graph-store.test.js`
  — 마지막 시험은 그 데이터베이스의 **모든 데이터를 삭제**하므로 시험용 Neo4j만 지정한다. 지정하지 않으면 접속이 필요 없는 항목만 검사한다.

**원천 테이블 적재**(`src/main/neo4j-load.js`) — 사용법과 실측 시간은 [Neo4j 연동](neo4j-mode.ko.md) §4, §5.

- **무엇을**: `fabric.mapped_*`(연결 정보)에서 클래스와 관계마다 SELECT를 만든다(`plan()`). 관계의 조건은 사람이 온톨로지에 쓴 SQL이므로, 열과 상수의 비교만 남기고 다시 조립한다(`relationCondition()`). 함수 호출이나 하위 질의가 있으면 제외하고 사유를 표시한다.
- **읽기**: `fabric-sql.js` `each()` — 읽기 전용 역할의 커서로 5,000행씩, 쓰는 동안 다음 묶음을 읽는다. 취소하면 실행 중인 질의를 중단한다.
- **쓰기**: `_source_id` 색인으로 기존 노드를 찾은 뒤 자기 것은 갱신하고 없는 것은 만든다. 5,000행이 한 트랜잭션이고 4개를 동시에 쓴다. 메시지는 1,000행씩 나눈다(변환하는 동안 화면 요청이 대기하기 때문이다). 다시 적재하는 관계만 `MERGE`로 하나씩 쓴다.
- **표식**: 노드와 관계의 `_load`(클래스 또는 관계마다 고유), `_load_run`(실행 번호). 재적재의 마지막에 이전 실행 번호의 것만 삭제한다. 적재 시각·행 수·조회 위치는 같은 데이터베이스의 `(:_OntologyLoad)`에 있어 데이터와 어긋나지 않는다.
- **API**(`/fabric-bridge/fabric/loads`): `GET` 목록, `GET …/job` 진행, `POST …/estimate` 행 수와 예상 시간, `POST` 실행(`accept` 없이 100만 행을 넘으면 `confirm`으로 거부), `POST …/cancel`, `PUT …/read` 조회 위치, `DELETE` 적재본 삭제. 적재 중에는 그 데이터소스를 갱신하거나 해제할 수 없다(409).
- **백엔드**(`graph_store.py`): `loaded()`(클래스의 적재본), `stored_classes()`·`match_stored()`(적재본이 아닌 노드가 있는 클래스). 스키마 조회, 이름 검색, 그래프 화면은 적재한 행을 읽지 않는다. `db.schema.nodeTypeProperties()`는 모든 노드를 읽으므로(100만 노드에 4초) 적재본이 있으면 호출하지 않는다.
- **복합 키**: Neo4j 프로젝트에서 발행하면 복합 키 클래스의 고유 제약을 모든 키에 만든다. 이전에 첫 번째 키에만 만든 제약은 다시 발행할 때 교체한다.
- **소켓 지연**: `graph-store.js` `connect()`가 TCP 지연을 끈다. 드라이버가 메시지를 1,400바이트씩 나누어 보내 매 요청에 40ms가 더해졌다(1,000행 요청 47ms → 3ms).

### Platform 으로 발행 — 이 프로젝트를 Ontologic Platform 에 올리기
Studio 는 만드는 곳이고, 만든 것을 사람들이 쓰는 곳은 서버 제품 **Ontologic Platform** 이다. 지금 열린 프로젝트를 Platform 이 불러올 수 있게
올리는 일을 앱이 한다(전에는 Platform 저장소의 명령줄 도구 `tools/run ogp_publish` 뿐이어서, 앱만 설치한 사람은 올릴 수 없었다).
**로그인은 없다** — Studio 는 개인용이라 Process GPT 계정을 쓰지 않는다. 올릴 Supabase 의 주소와 그 Supabase 의 키(화면의 「토큰」)를 받아 그 키로 올린다.

- **화면**: Studio 레일의 프로젝트 버튼 › 「Platform 으로 발행…」(`overlay/studio-frontend/src/lite/PlatformPublishDialog.vue`·`platform-publish.js`,
  진입은 `ProjectSwitcher.vue`). 올리는 곳(Supabase 주소 · 토큰 · 프로젝트 키 · 발행자 — 「저장」), 올라가는 것(Studio 에서 발행한
  온톨로지 — 체크를 끄면 빠진다), 지난 발행, 「전체 다시 올리기」, 진행 단계와 결과(순번 · 전체/바뀐 것만 · 크기 · Storage 위치) 또는 실패 사유.
  토큰 칸은 비밀번호 입력이고, 저장한 뒤에는 「저장됨」과 「바꾸기」·「지우기」만 보인다(값은 화면으로 돌아오지 않는다).
- **올리는 것**: 발행본 `.ogpp`(`ogp-project/3`) — 처음은 전체, 다음부터는 지난 발행과 비교해 바뀐 것만, 바뀐 것이 없으면 올리지 않는다.
  Supabase Storage 버킷 `ontologic-projects` 의 `<프로젝트 키>/<시각>-s<순번>-<f|d>-<해시 12자>.ogpp` — 두 마디다. 조직 폴더는 두지 않는다(사용자 결정:
  여러 조직이 나눠 쓰는 SaaS 가 아니다). 원천 데이터와 접속 비밀번호는 들어가지 않는다.
  **Platform 쪽 조건**: Platform 이 이 두 마디 배치를 목록에 보여 주는 판이어야 하고, Platform 저장소의 버킷 정책 `supabase/002_…` 가 그 Supabase 에
  적용돼 있어야 Platform 관리자에게 이 발행본이 보인다(Platform 쪽 작업 — 이 저장소 밖).
- **토큰**: 그 Supabase 의 `service_role`(새 이름 secret) 키. Storage 를 부를 때마다(프로젝트 폴더 목록 · 다시 맞추기용 내려받기 · 올리기)
  `apikey` 와 `Authorization: Bearer` 로 보낸다. `/auth/v1` 은 부르지 않는다. 이 키는 버킷 정책(RLS)을 건너뛰고 그 Supabase 전체에 넓은 권한을
  가지므로 — 공개(anon · publishable) 키로는 정책에 막혀 올라가지 않는다 — 비밀로 다룬다: 앱 데이터 폴더의 0600 파일에만 두고(`secrets.json` 과
  같은 방식), 발행 도구에는 환경 변수 `OGP_PUBLISH_TOKEN` 으로만 건네며(도구가 읽으면서 지워 psql·git 에게 넘어가지 않는다), 명령줄 · 로그 ·
  API 응답에 싣지 않는다(응답은 `token_set` 뿐). 토큰은 넣을 때의 주소에 묶인다 — 주소만 바꿔 저장하면 저장된 토큰은 버린다.
- **발행자**: manifest `published_by` 로 Platform 에 보이는 이름이다(자유 입력, 기본값은 이 PC 의 사용자 이름).
- **발행 도구는 Platform 것**: `resources/platform-publish/ogp_*` 는 Platform `tools/` 의 사본이다(해시 규칙·정규화·delta 규칙이 Platform 의
  검증과 같아야 하므로 JS 로 다시 쓰지 않는다). 출처와 파일별 sha256 은 그 폴더의 `SOURCE.md`, 다시 가져오기는 `scripts/fetch-platform-publish.sh`
  (복사 + `patches/platform-publish/`). 고친 것은 둘 — `0001` manifest `studio` 에 앱 버전을 더한다(패키지 앱에는 git 이 없어 `commit` 은 null),
  `0002` 로그인(이메일·비밀번호 · `/auth/v1/token` · `server.env` 읽기)과 조직 폴더를 걷어내고 토큰 · `--published-by` · `<키>/<이름>` 배치로 바꾼다. 발행본에 들어가는
  것은 그대로다. `studio_publish.py` 는 이 패키지의 것으로, 도구를 부르고 앱이 읽을 한 줄 JSON(단계 · 결과 · 실패 코드와 문장)만 더한다.
- **main**: `src/main/platform-publish.js`(`runtime.js` 가 만들고 `web.js` 가 `/platform-publish/api/*` 로 건다).
  `settings`(GET · POST — `token` 은 문자열이면 바꾸기, `null` 이면 지우기) · `status`(올라갈 온톨로지 · 지난 발행) · `publish` · `job`(진행 단계).
  런타임 Python 으로 도구를 띄운다(`OGP_STUDIO_RUNTIME` = psql 위치, `OGP_STUDIO_PORTS` = 지금 떠 있는 엔진 포트, `OGP_STUDIO_PROJECT_NAME`,
  `OGP_STUDIO_VERSION`). 바꾸기·발행 요청은 Studio 화면에서 온 것만 받는다: Referer 가 Studio 화면이고(코드 앱 `/apps/*` 은 403), 브라우저가
  출처를 말하면 same-origin 이어야 하며, 본문은 JSON(`content-type: application/json` — 다른 사이트의 페이지가 미리 묻지 않고는 보낼 수 없는 요청)이어야 한다.
  서버 모드를 따로 다루지 않는다(예전의 `server.env` 고정 · 로그인한 사람의 이메일은 없앴다).

| 위치 | 내용 |
|---|---|
| `<userData>/platform-publish.json` (0600) | 올리는 곳: Supabase 주소 · 발행자 |
| `<userData>/platform-publish-secrets.json` (0600) | 토큰과 그 토큰을 넣은 주소. 화면·응답·로그로 나가지 않는다 |
| `<프로젝트>/platform-publish/project.json` | 이 프로젝트의 키, 빼고 올릴 온톨로지, 마지막으로 올린 것(순번 · 위치 · 크기) |
| `<프로젝트>/platform-publish/state/<키>/head.ogps` | 도구의 상태(마지막으로 발행했거나 받아 온 것) — 다음 발행을 이것과 비교한다. Storage 의 체인과 다르면 도구가 Storage 것으로 다시 맞춘다(Platform 이 낸 단계가 끼어 있으면 멈추고 받아오게 한다) |
| `<프로젝트>/platform-publish/state/<키>/chain/` | 받아 둔 발행본(받아오기·발행 전 확인이 다시 받지 않게) |

- **프로젝트 키**: 보관함에서 이 프로젝트의 폴더 이름이자 Platform 이 프로젝트를 알아보는 이름. 조직 폴더가 없으므로 **그 Supabase 에 올리는 모든 프로젝트
  가운데 하나뿐이어야 한다** — 같으면 한 체인에 섞인다. 한번 발행한 뒤에는 바꾸지 않는다. 기본값은 Studio 프로젝트 id 지만, 누구에게나 있는 기본 프로젝트
  (`default`)에는 기본값을 주지 않는다: 첫 발행 전에 사람이 키를 넣어야 하고(「프로젝트 키를 넣으세요.」, API `no_key`), 칸에는 프로젝트 이름에서 영문·숫자·_-
  로 옮길 수 있는 만큼을 제안으로 채운다(`key_suggestion` — 한글 이름이면 빈칸).
- **실패 문장**(도구의 `code`): 토큰 없음 `no_token` · Supabase 가 키를 거절 401/403 `bad_token` · 공개 키라 정책에 막힘 `no_permission` ·
  보관함 없음 `no_bucket` · 키 없음 · 올바르지 않음 `no_key`·`bad_key`·`bad_path` · 닿지 못함 `unreachable` · Supabase 가 아닌 주소 `bad_url`.
  바뀐 것이 없으면 실패가 아니라 「바뀐 것이 없어 올리지 않았습니다」.
- 계층 규칙의 예외: 도구는 엔진의 `og_catalog`(패브릭 정의)를 psql 읽기 전용 트랜잭션으로 직접 읽는다 — Platform 도구가 그렇게 만들어져 있고,
  발행본이 같아야 해서 그대로 둔다. 쓰기는 없다.
- 검증(2026-11-18, Linux — 시험용 데이터 폴더의 데스크톱 앱을 Xvfb 에서 실행, Supabase 는 Storage 를 흉내 낸 시험 서버): 같은 프로젝트를
  Platform CLI 와 이 경로로 파일로만 만들어 파일 13개 sha256 과 `state_hash` 가 같음(manifest 는 `studio`·`published_by`·`hash` 만 다름),
  Platform `ogp_import validate` 통과, 전체 → 바뀐 것 없음 → delta → 로컬 상태를 지운 뒤 다시 맞추기 → 전체 다시 올리기, 시험 서버에서 내려받은
  체인 검증 통과, 요청마다 두 헤더에 토큰 · 경로 `ontologic-projects/<키>/<이름>`, 401 · 403 · 보관함 없음 · 닿지 못함의 문장, 기본 프로젝트의 키 요구.
  **실제 Supabase 에 실제 키로 올리는 것과, Platform 이 두 마디 배치를 받아 가는 것은 해 보지 않았다.** macOS · Windows 패키지 실행도 확인하지 못했다.

#### Platform 에서 받아오기 — Platform 이 갱신한 데이터를 이 프로젝트에 합치기
체인(Storage 의 `<프로젝트 키>/…`)에 쓰는 쪽이 둘이 됐다. Studio 는 개인 PC 라 늘 켜져 있지 않으므로, 날마다 바뀌는 자료(법령 개정 등)는 늘 떠 있는
**Platform 이 스스로 갱신해 같은 체인에 「데이터만 바뀐」 발행본을 잇는다**(Platform specs/012 — manifest `origin.kind = "platform"`, 발행자 `platform:<작업 이름>`).
Studio 는 그것을 받아 온 뒤에 이어서 일한다.

- **왜 받아야 하나**: 발행은 「지금 그래프」와 체인 머리의 차이를 올린다. 받지 않고 발행하면 이 PC 의 예전 값이 Platform 의 새 값을 덮는다. 그래서 받지 않은
  Platform 단계가 있으면 발행은 올리지 않고 `behind`(409)로 끝난다(`studio_publish.py` 가 도구의 `storage_base` 앞에서 확인한다 — 예전에는 체인을 받아
  「지난 발행 상태」만 다시 맞추고 그대로 올렸다. Studio 만 낸 단계는 지금도 그렇게 한다).
- **화면**: 「Platform 으로 발행」 창에 「Platform 에서 바뀐 것」(단계 · 작업 이름 · 클래스 · 시각)과 **받아오기**. 그동안 발행 버튼은 막힌다. 양쪽이 같은 것을
  다르게 고쳤으면 충돌 목록과 「Platform 것으로 받기」·「내 것을 두고 받기」. 「지난 발행」에는 받아 온 머리가 「Platform 에서 받아옴」으로 보인다.
- **받아오기 = 3방향 병합**(`resources/platform-publish/studio_pull.py`): 기준 B = 이 PC 가 마지막으로 발행했거나 받은 상태(`head.ogps`), 원격 R = 체인 머리의 상태,
  지금 L = 그래프(발행 도구가 읽는 범위 — 발행된 온톨로지의 저장 클래스 노드와 그 사이 관계). 노드·관계마다 R = B 면 둔다(이 PC 에서 고친 것은 다음 발행에 올라간다),
  L = B 면 원격 것으로 바꾼다, 셋이 다르면 충돌. 기준이 없으면(이 PC 에서 처음 · 상태 파일을 잃음) 원격에만 있는 것은 받고 이 PC 에만 있는 것은 두고 값이 다른 것은 충돌이다.
  받은 발행본은 `<프로젝트>/platform-publish/state/<키>/chain/` 에 보관해 다시 받지 않는다.
- **쓰기는 Bolt 로만**(계층 규칙 그대로): Studio 백엔드의 `batch_ingest` 와 같은 모양 — `_source_id` · `created_at` · `updated_at`, 트랜잭션 메타데이터
  `actor: platform-pull` · `source: platform-publish:s<순번>`. `_source_id` 가 없는 노드(발행 키 `studio:<내부 id>`)는 발행 도구와 같은 식으로 찾는다. 묶음이 실패하면
  하나씩 다시 써서 안 되는 것만 가린다(유일 제약 등). **다 쓴 뒤에만 기준을 원격 머리로 옮긴다** — 하나라도 못 쓰면 `write_failed` 이고 기준은 그대로라서, 고친 뒤
  다시 받으면 남은 것만 쓴다. 정의(스키마·앱·Agent)는 받지 않는다(Platform 은 정의를 바꾸지 않는다). 새로 받은 노드의 임베딩은 다음 적재(`batch_ingest`) 때 채워진다.
- **API**(`src/main/platform-publish.js`): `GET /platform-publish/api/remote` → `{ head, local, behind, pull, steps }`(엔진을 읽지 않는다) ·
  `POST …/pull { prefer?: 'remote' | 'local' }` → `{ head, applied, conflicts, kept_local, skipped }` 또는 409 `conflicts`(목록과 함께). `publish` 의 `behind` 응답에는 `remote` 가 실린다.
- 검증(2026-11-24, Linux — 데모 「위험물 관리 법률」 데이터 사본을 Xvfb 의 데스크톱 앱으로, Storage 는 시험 서버, Platform 은 시험 인스턴스): Platform 이 낸 s3·s4 가
  창에 보이고 발행이 막힘 → 받아오기(노드 +1 ~2, 관계 +1, 8초) → 그래프 확인 → 발행 「바뀐 것 없음」 → Platform s5 와 같은 노드를 이 PC 에서도 고친 뒤 받아오기 → 충돌 1건,
  「내 것을 두고 받기」 → 발행 s6 에 이 PC 의 변경 2건만. `npm test` 의 `test/platform-pull.test.js`(25항목, 엔진 없이). macOS · Windows 패키지는 확인하지 못했다.
- 프런트를 시험할 때: `FRONTEND_OUT=<폴더> bash scripts/build-frontend.sh` + `ONTOLOGICAL_STUDIO_FRONTEND=<폴더>` — 돌고 있는 Studio 가 서빙하는 `runtime/frontend` 를 건드리지 않는다.

### 액션 (키네틱 레이어)과 예제 시스템

질의만이 아니라 지시도 된다. 「질의·액션」 탭에서 "3일 넘게 늦어진 입고 선적을 긴급 처리해 줘 (사유: 생산 차질 우려)"라고 하면
에이전트가 액션 계획을 세우고(대상 2건, 정책 판정), 사람이 계획 카드에서 **승인**한 뒤 "실행해"라고 하면 실행된다.
"방금 한 처리를 취소해 줘"는 성공한 단계를 역순으로 되돌린다(보상).

- **예제 시스템** (`resources/sample/services/`, `src/main/kinetic.js`) — 실제 회사 시스템처럼 각자 다른 인증을 요구한다.
  | 시스템 | 하는 일 (operationId) | 인증 |
  |---|---|---|
  | `sample-erp` 구매 ERP | 발주 보류·해제(`holdPurchaseOrder`·`releasePurchaseOrder`), 협력사 납기 독촉·철회(`createExpediteRequest`·`withdrawExpediteRequest`) | X-API-Key |
  | `sample-wms` 물류 WMS | 선적 조회·우선순위 변경(`setShipmentPriority`) | Basic |
  | `sample-crm` 고객 CRM | 고객 안내 발송·철회(`createNotice`·`withdrawNotice`) | Bearer |
  
  서비스는 예제 업무 DB 의 자기 스키마(erp/wms/crm)만 고친다. 패브릭은 같은 테이블을 읽으므로 **액션 결과가 가상 노드와
  「데이터소스」 탭에 그대로 보인다**(예: `wms.shipment.priority` 가 URGENT). 첫 시작에 kinetic-action 에 자동 등록되고
  (`시스템 등록` 화면에서 볼 수 있다), 비밀 값은 설치별로 만들어 `secrets.json` 에 두고 kinetic-action 환경변수로만 넘긴다.
- **예제 온톨로지 「공급망 운영 (예제)」** (`resources/sample/seed_ontology.py`) — 첫 시작에 Studio 의 코드(session_store ·
  batch_ingest · publish · action_dry_run)로 만든다. 인스턴스는 패브릭(그래프 `sample` 의 가상 노드)에서 Bolt 로 읽어 적재한다.
  클래스 7개(Supplier·Item·PurchaseOrder·Shipment·Customer·SalesOrder·Claim), 관계 6개, 액션 3개, 골든 퀘스천 3개, 골든 커맨드 4개.
  | 액션 | 단계 (보상) | 되쓰기 |
  |---|---|---|
  | `Shipment.expediteShipment` 긴급 출하 처리 | WMS 우선순위 URGENT (이전 값으로) → ERP 협력사 납기 독촉 (철회) | priority |
  | `PurchaseOrder.holdPurchaseOrder` 발주 보류 | ERP 보류 (해제) | status |
  | `Customer.notifyCustomer` 고객 안내 | CRM 안내 발송 (철회) | — |
  
  정책: 역할 `scm_operator`(에이전트 토큰), 입고 끝난 선적·미결 아닌 발주는 제외. 모든 계획은 사람 승인이 필요하다(`confirm_threshold` 0).
  골든 커맨드 3개는 시드 때 dry-run 으로 검증해 둔다(빌드 보고서의 검증 표시).
- **신원** — 이 패키지에는 IdP 가 없다. 앱이 RSA 키 하나(`secrets.json`)로 토큰을 발급하고 공개키를 `/kinetic-idp/jwks.json` 에 둔다.
  Studio(승인·시스템 등록) `lite-user`: kinetic_admin·kinetic_approver, 에이전트 `lite-agent`: scm_operator. 토큰 수명 30일(시작할 때마다 새로).
- **바깥 시스템·데이터소스** — 둘 다 된다(실측). kinetic-action 은 직접 모드라 등록한 base_url 을 그대로 부른다:
  공개 API(Swagger Petstore)를 등록해 연결 테스트(스펙 19개 operation, health 200, 207 ms)와 조회 호출이 됐다.
  데이터소스는 postgres_fdw 로 네트워크 너머 PostgreSQL 에 붙는다: EBI RNAcentral 공개 DB 에서 118개 테이블을 들여와
  가상 노드로 읽었다. 이때 원천 계정이 `pg_collation` 을 못 읽어 가져오기가 실패해서, 이 패키지가 Ontological 에
  `import_collate 'false'` 패치를 더했다(`patches/ontological/0002`). 외부 MySQL 은 아직 안 된다(아래 제한 사항).
- studio.env 에 `KINETIC_URL` 을 넣으면 내장 실행기 대신 그 서비스를 쓴다(토큰도 직접 넣는다).

### Ontological 포털 — 로고 · 자연어 질의 · Cypher 자동완성
포털(Ontological 의 그래프 콘솔)은 원본 그대로 싣고, 이 앱의 것만 더한다(`overlay/portal/web/lite/`,
`patches/portal/0001` 이 index.html 에서 불러온다, `scripts/build-portal.sh`).

- **로고**: 레일의 ◎ 대신 이 앱의 박스 마크(다크에서 반전), 파비콘도 같다.
- **자연어 → Cypher** (`lite-nl.js` → preload `liteShell.nl2cypher` → `src/main/nl2cypher.js`): 질의 칸에 Cypher 대신 말로 쓰면
  (첫 단어가 Cypher 키워드가 아니면, 또는 ✨ · ⇧⌘Enter) 고른 그래프의 스키마(포털 `/api/schema` + 패브릭의
  `SHOW VIRTUAL RELATIONSHIPS` 로 가상 관계의 양 끝·조인 키)와 함께 **CLI 에이전트(cliagents: Claude Code · Codex) 한 턴**
  (`resources/agent_turn.py`, Studio 대시보드와 같은 호출 — 도구·MCP 없음)에 묻는다. 돌아온 Cypher 는 그래프에서 한 번 실행해
  보고(Bolt, 읽기), 실패하면 엔진 메시지를 주고 한 번 고치게 한 뒤 포털이 실행한다. 쓰기 문장은 실행하지 않고 칸에만 둔다.
  프롬프트에 Ontological 이 받는 Cypher 범위(함수 목록, 노드마다 라벨, WHERE 의 라벨 술어 금지 등)를 적어 둔다.
  실측: 「3일 넘게 늦어진 입고 선적은 어느 협력사의 어느 발주 건이야?」 12.8 초,
  「납땜 불량으로 검사에 불합격한 협력사의 미지급 송장은?」(Oracle·PostgreSQL·SQL Server 가상 노드를 잇는 질의) 30 초.
  앱 밖(브라우저)에서는 이 기능만 꺼지고 포털은 원래대로다.
- **Cypher 자동완성·구문 색** (`lite-cypher.js`, 브라우저에서도 동작): `(n:` → 노드 라벨, `[r:` → 관계 타입, `n.` → n 의 라벨의 속성(타입 표시),
  그 밖에는 키워드·Ontological 이 아는 함수·질의 안의 변수. ↑↓ · Tab/Enter · Esc · Ctrl+Space. 색은 textarea 아래에 같은 상자의
  `<pre>` 를 깔아 칠하므로 포털의 기존 키(히스토리 ↑↓, ⌘Enter)는 그대로다.

### 온톨로지 앱 (「앱 빌더」) — 멘션으로 만들기 · 낮/밤 테마
Studio 의 보드(`features/board`)를 그대로 쓰고, 만드는 방식을 ainaru-portal 퀵 앱 화면처럼 바꿨다
(`overlay/studio-frontend/src/lite/board/`, `patches/studio-frontend/0004`·`0005`, `patches/studio-backend/0001`·`0002`).

- **말로 만들기** (갤러리 맨 위 `AppMaker.vue`): 왼쪽 자원 트리(모델 › 클래스 › 속성, `MentionTree.vue`)에서 문장 안으로 끌어다 놓거나
  `+`, 또는 입력창에서 `@` 를 치면 후보가 뜬다(↑↓ · Enter/Tab · Esc). 고른 자원은 `@이름` 칩으로 문장 안에 남는다
  (`PromptComposer.vue` — ainaru 의 비제어 contenteditable 그대로, 한글 조합 중 Enter 는 확정으로만 읽음). 모델의 골든 퀘스천이 예시 칩으로 붙는다.
  「앱 만들기」 → 멘션한 클래스(와 멘션한 속성의 클래스)마다 엔진이 위젯을 바로 정하고(결정적, 1초 안팎), 남은 말이 있으면 에이전트(cliagents)가
  구성안(패치)을 낸다. 구성안은 오른쪽 「AI 로 고치기」에 diff 로 뜨고 **사람이 「적용」을 눌러야** 반영된다.
  실측: 「@PurchaseOrder 를 공급사별 금액 합계로 보고, @Shipment 는 상태별 건수로 보여 줘」 → 위젯 2개 즉시, 구성안 50~62초
  (축 supplier_id·합계 / ship_status·건수, 종류 선 → 막대).
- **편집 화면**: 「AI 로 고치기」 입력창도 같은 멘션 입력창이다 — 클래스·속성·위젯을 `@` 로, 왼쪽 팔레트의 클래스나 펼친 속성(▸)을 끌어다 놓아도 된다.
  위젯 머리의 `@` 는 그 위젯을 멘션한다. 속성을 캔버스에 놓으면 그 클래스의 위젯이 생긴다. 보낼 때 「[사람이 고른 자원]」 블록과 대시보드 id 를 붙인다.
- **코드 앱** (ainaru 퀵 앱처럼 에이전트가 앱 코드를 쓴다 — `src/main/codeapps.js`, `resources/code_app_turn.py`, `resources/codeapp/`,
  `overlay/…/lite/board/CodeAppView.vue`·`CodeAppList.vue`·`codeapps.js`, `patches/studio-frontend/0006`): 입력창에서 「코드 앱」을 고르고 만들면
  CLI 코딩 에이전트(cliagents: Claude Code · Codex)가 `<userData>/codeapps/<id>/` 에서 Vue 앱(`index.html`·`app.js`·`style.css`, 빌드 없음)을 쓴다.
  - 데이터: 앱은 `/apps/_runtime/og.js` 의 `query(cypher)` 로 **읽기 전용** Cypher 를 부른다(`POST /codeapps/api/query` → Bolt, 쓰기 절은 403).
    라이브러리(Vue 3.5 · ECharts 6)와 테마 토큰(`og.css`, Studio 의 낮/밤 설정을 따름)도 앱이 싣고 있어 오프라인에서 뜬다.
  - 에이전트: 규칙은 `resources/codeapp/AGENTS.md`(턴마다 앱 폴더에 CLAUDE.md·AGENTS.md 로 다시 씀). Claude Code 는 파일 도구와 `og-api`·`node --check` 만 쓰고
    사용자 설정의 훅·MCP 는 물려받지 않는다. 첫 턴은 앱이 정한 `--session-id`, 이어서 고칠 때는 `--resume`.
    `og-api`(`resources/codeapp/og-api.py`, `code_app_turn.py` 가 앱 폴더 밖 임시 폴더에 두고 PATH 맨 앞에)는 `/codeapps/api` 의 정해진 경로만 부른다
    (schema · query · fetch · actions · agents · agent-save · agent-run). curl 은 없다 — 아무 주소·헤더로 승인 경로를 부를 수 있어서.
  - **샌드박스**: 앱 문서는 CSP `sandbox`(불투명 origin — 쿠키·저장소 없음, Studio 화면에 손대지 못함, 인라인 스크립트 안 됨)로 나가고 미리보기 iframe 에도
    `sandbox` 를 단다(Platform 과 같은 정책 `APP_CSP`). 서버는 Origin 으로 부른 쪽을 가른다(`codeapps.js` `callerOf`): `null` = 앱(읽기·Agent·계획까지,
    `appRoute`), 이 서버 = Studio 화면(승인·실행·취소, Agent 정의 수정·삭제), 없음 = 로컬 도구(og-api — Agent 만들기·자기 것 고치기). `web.js` 는
    Origin `null`·`Sec-Fetch-Site: cross-site` 요청을 앱 경로 밖에서 403. og.js 가 localStorage 를 메모리 저장소로 바꾸고 테마는 `?theme=`·postMessage 로 받는다.
    서버 모드는 앱에 쿠키가 없으므로 `/codeapps/api/apps/<id>/launch` 가 `/apps/c/<열쇠>/`(사람·프로젝트·앱, 8시간, `src/server/codeapp-gate.js`)를 준다.
  - 화면: 왼쪽 대화(질의 시험·파일 작성이 흐름, 멘션 입력으로 이어서 고치기), 오른쪽 미리보기(파일이 바뀔 때마다 다시 뜸)·파일, 「앱 탭으로 열기」
    (셸 API 가 없는 탭, `tabs.js` kind `app`). 홈의 최근 항목에도 뜬다.
  - 실측: 「협력사 리스크 보드」 2분 22초(질의 3개 시험 → 파일 3개 17 KB), 「3일 넘는 지연은 빨간 배지·맨 위에 미결 합계」 고치기 68초.
- **액션 버튼** (온톨로지에 행위가 있으면 — `overlay/…/lite/board/WidgetActions.vue`, `patches/studio-frontend/0007`, `codeapps.js` `/codeapps/api/act/*`,
  `resources/codeapp/runtime/og.js` `actions()`·`act()`): 골든 커맨드로 만든 액션이 대시보드와 코드 앱의 버튼이 된다. 둘 다 채팅의 계획 카드와 같은 길
  (Studio `/api/act/*` → kinetic-action: 계획(dry-run, 대상마다 정책) → **사람 승인** → 실행 → 취소·보상)로만 업무 시스템에 닿는다.
  - 대시보드: 발행된 액션이 있는 클래스의 위젯 머리에 「액션 N」. 누르면 오른쪽 서랍 — 액션과 그것을 만든 **골든 커맨드**, 대상 조건(차트 막대·표 행을 누른
    대시보드 선택이 미리 채워짐, 구조화 where 만), 입력(필수 *) → 계획 카드(`KineticPlanCard` 그대로: 승인 · 실행 · 취소). 실행·취소가 끝날 때마다 위젯을
    다시 읽어 서랍 옆 차트가 바로 바뀐다. 표 위젯의 행도 누르면 선택이 된다(같은 패치).
  - 코드 앱: 에이전트 프롬프트에 「이 온톨로지의 액션」(대상 키 · 입력 · 골든 커맨드)이 들어가고, 규칙(`AGENTS.md` 「액션」)이 행·카드에 버튼을 달아
    `act({ class, action, ids, params })` 로 잇게 한다. 승인 창(계획 표 · 승인 · 실행 결과의 단계 · 취소, `runtime/og-approve.js`)은 **앱이 아니라 앱을
    띄운 화면이 그린다**: og.js 가 postMessage(`og/act.request`)로 부탁하면 CodeAppView 가 그리고, 앱만 따로 연 탭(데스크톱 앱 탭·서버 모드 새 탭)에서는
    승인 팝업 `/apps/_approve/`(Studio 자신의 페이지, `frame-ancestors 'none'`)이 그려 `og/act.result` 를 돌려준다. 닫히면 `{ executed, cancelled }` 로
    앱이 다시 읽는다. `/codeapps/api/act/*` 는 액션 경로 몇 개만 통과시키고, 승인·실행·취소는 Studio 화면(Origin 이 이 서버)에서만 받는다 — 앱 코드도
    og-api 도 403 `host_only`. 대화 에이전트가 세운 계획(Platform `ogp-agent:`)은 창이 「내 이름으로 계획」으로 다시 세운다.
  - **코드 앱 Agent** (`src/main/codeapp-agents.js`, `codeapp-agent-run.js`, `<project>/agents/<id>.json`): `og.agent(id, 입력)` 이 Studio 에서도 돈다 —
    이 프로젝트의 Studio 백엔드 `/api/stream`(answer|act) 한 턴, Platform 과 **같은 실행기**(`codeapp-agent-run.js`, Platform 은 sync 로
    `server/proxy/codeapp-runtime/agent-run.cjs` 로 받는다). Agent 는 프로세스가 아니라 정의(데이터)라 m 개여도 상주 비용이 없다 — 상주 단위는 프로젝트 워커.
    이어 부르기는 og.agent 가 시작한 대화만(`codeapps/.agent-sessions.json`), 동시 2개·180초. 「Agent」 편집기에 저장한 정의로 바로 부르는 「시험」이 있다.
    실행은 부른 사람의 것이다(`caller-user.js` — 서버 모드는 게이트웨이가 서명한 머리글, 데스크톱은 한 사람): 대화는 그 사람만 잇고, 사람당 2 · 프로젝트 4개까지,
    「사용 이력」(`codeapps/.agent-runs.jsonl`, `GET /codeapps/api/agent-runs` — 내 것, 관리자는 `?all=1`)에 요청·답 앞부분·걸린 시간이 남는다.
    스트리밍: `og.agent(…, { onText, onEvent })` 는 `Accept: text/event-stream` 으로 AG-UI 모양 이벤트를 받는다(`respond`). 여러 사람이 한꺼번에 부르면
    한 대화는 한 턴씩(409 busy), 프로젝트 4개가 차면 줄(최대 8·60초, CUSTOM `queued`), 넘치면 429. 부른 쪽이 끊기면 턴을 멈춘다.
    파일 첨부: `og.agent(id, 입력, { files: [File] })` — 앱이 사람이 올린 스캔본·사진·PDF·글 파일을 Agent 에 그대로 넘긴다. 앱에는 OCR 이 없다 —
    Agent(모델)가 그림을 직접 읽는다. 실행기(`readFiles`)가 종류를 **내용으로** 확인하고(PNG·JPEG·GIF·WebP·PDF, 글은 txt·md·csv·json) 3개·하나 5MB·합쳐 8MB 로 제한한 뒤,
    호스트의 `backend.attach` 가 Studio 백엔드의 올리기(`POST /api/upload`, 그 대화의 `uploads/`)로 놓고 프롬프트의 `[첨부 파일]` 구획에 경로를 적는다
    (에이전트의 작업 폴더가 그 대화의 폴더라 `uploads/<이름>` 을 자기 Read 로 연다 — 저장 이름은 실행기가 정한 `agent-<실행>-<n>.<종류>`, 앱이 준 이름은 프롬프트·이력에만).
    턴이 끝나면 `backend.detach` 가 치운다(대화 폴더는 백엔드 `DELETE /api/files/…`, 로컬 샌드박스가 루트에 따로 두는 사본은 직접). 이력·감사에는 이름과 크기만 남는다.
    본문은 JSON 안의 base64 라 `/codeapps/api/agent` 만 한도가 크다(`BODY_LIMIT` ≈ 11.7MB). 서버 모드 게이트웨이는 본문을 그대로 흘려보낸다. og-api(코딩 에이전트의 시험)는 파일을 넘기지 않는다.
  - **코드 앱 생성 멈춤**: `POST /codeapps/api/apps/<id>/stop`(Studio 화면만) → `code_app_turn.py` 가 CLI 의 프로세스 그룹을 끝낸다(Windows `taskkill /T`). 턴은 `stopped: true`, 파일은 그대로.
    시험: `npm test`(`test/codeapp-agents.test.js` — 가짜 백엔드로 실행·호출자 규칙·승인 경계·CSP·서버 모드 열쇠·사람별 이력).
  - 행위자: 데스크톱의 한 사람이 운영자이자 승인자다 — Studio 토큰(`lite-user`)에 예제 정책 역할(`scm_operator`)을 더했다(`kinetic.js`). 계획·승인·실행 모두 이 신원.
  - 실측(`demo/app-actions`): S-KR-01 막대 → 허용 PO-008 · 거부 PO-003(미결 발주만) → 승인 · 실행 → ERP ON_HOLD, 차트 다시 그림 → 취소 → OPEN.
    코드 앱 「지연 선적 조치」 102초, 행마다 「긴급 처리」 → SHP-03 WMS URGENT · ERP 독촉 → 앱이 다시 읽어 「긴급」.
- **낮/밤 테마**: 보드는 원래 다크 고정 색 155곳이었다 → `--bd-*` 토큰(`lite-theme.css`)으로 바꿔 앱 테마를 따른다. 차트(ECharts, 캔버스라 CSS 변수를 못 읽음)는
  옵션을 만들 때 테마 색을 고르고(`charts/palette.js` `tc()`), 테마가 바뀌면 다시 그린다(`WidgetChart.vue`).
- **백엔드 수정** (`patches/studio-backend/`): `0001` 발행 스키마의 관리용 속성(`created_at` 등) 제외·속성 조회 대체 경로(보드에 「0속성」·적재 시각 축이 나오던 것),
  `0002` 보드의 에이전트 호출을 이벤트 루프 밖(스레드)에서 — 안 그러면 같은 서버의 agent-bridge MCP 가 답하지 못해 Claude Code 가 도구 연결 30초 시간 초과로
  끝났다(구성안이 비어 있던 원인). 같은 패치에서 축을 범주로 바꾼 시계열 위젯은 종류를 막대로 바꾸는 단계를 패치에 보탠다(diff 에 보임).
  `0011` 오래 걸리는 도구: agent-bridge 가 동기 도구를 스레드에서 돌리고 20초마다 MCP 진행 알림을 보낸다(`AGENT_BRIDGE_HEARTBEAT_SECONDS`) — 안 그러면 도구 하나가
  백엔드 전체를 멈추고, Claude Code 는 300초 무응답으로 호출을 버린다. 도구는 `shared.progress.report(done, total, 말)` 로 진행을 알리고 `cancelled()` 로 부른 쪽이
  떠났는지 본다. 문서 추출(`extract_triples`)은 모델 호출을 4개씩 동시에 돌린다(`QUALITY_EXTRACT_CONCURRENCY`, 1~16). 검사: `npm test` 의 `backend-long-tools`.

### 「데이터소스」 탭
Studio 의 데이터소스 메뉴는 원래 robo-data-frontend(MindsDB·robo-analyzer 필요)를 iframe 으로 끼웠다.
Lite 에서는 데이터 패브릭이 Ontological 안에 있으므로, 이 패키지가 만든 Vue 화면
(`overlay/studio-frontend/src/lite/FabricDataSourcePanel.vue`)이 패브릭을 직접 다룬다.

| 화면 | 하는 일 | 보내는 패브릭 문장 (Bolt) |
|---|---|---|
| 데이터소스 목록 · 연결 | PostgreSQL 원천 연결(이름·호스트·포트·DB·스키마·계정) | `SHOW DATASOURCES`, `CREATE DATASOURCE … WITH ENGINE = 'postgres', PARAMETERS = {…}` |
| 데이터소스 상세 | 테이블 목록, 새로 읽기, 해제 | `SHOW TABLES FROM erp`, `REFRESH DATASOURCE erp`, `DROP DATASOURCE erp` |
| 테이블 상세 | 컬럼·타입·NOT NULL·KEY, 미리보기 20행 | `SHOW COLUMNS FROM erp.item`(이 패키지가 추가), `MATCH (n:Item) RETURN n LIMIT 20` |
| 가상 노드로 노출 | 노드 타입 이름·KEY·속성 선택/이름 바꾸기 | `CREATE VIRTUAL NODE PoLine FROM erp.po_line KEY po_line_id PROPERTIES (…, qty AS quantity)` |
| 가상 그래프 | 데이터소스별 지도, 노드·관계 목록·삭제, 관계 만들기 | `SHOW VIRTUAL NODES`, `SHOW VIRTUAL RELATIONSHIPS`, `CREATE VIRTUAL RELATIONSHIP …`, `DROP VIRTUAL …` |

- 화면은 문장을 조립하지 않는다. 브리지에 `dry: true` 로 물어 **실제로 실행될 문장**을 미리 보여 주고, 실행한 문장과 결과를 아래 「실행한 문장」에 남긴다. 비밀번호는 Bolt 파라미터로만 가고 화면에는 `'••••'` 로 보인다.
- 브리지는 구조화된 요청 하나에서 문장 하나만 만든다(식별자 검사, 값은 파라미터). 임의 SQL·임의 Cypher 는 받지 않는다(`POST /api/query` 등은 여전히 501).
- 안전장치는 엔진 것이다: 가상 노드가 읽고 있는 데이터소스 해제, 관계가 잇고 있는 노드 삭제는 엔진이 거절하고, 화면은 그 메시지를 한국어 안내로 바꿔 원문과 함께 보인다.
- 원천 엔진: PostgreSQL · MySQL/MariaDB · Oracle · SQL Server(아래 「바깥 데이터베이스」). 연결 폼은 엔진마다 필요한 칸을 바꾼다
  (Oracle 은 서비스 이름·소유자 스키마). 데이터소스 이름은 엔진 규칙대로 영문 소문자·숫자·밑줄.

### 온톨로지의 연결 정보와 가상 노드 자동 생성
발행한 온톨로지의 연결 정보(클래스↔테이블, 속성↔열, 관계의 조인 열)를 `og_fabric`에도 저장한다. 기준은 그래프의 발행본이고,
패브릭은 사본이다. 설계와 형식은 [계획 문서](plan-fabric-split-neo4j.ko.md) §10.

| 구성 요소 | 하는 일 |
|---|---|
| `backend/…/ontology/fabric_mapping.py` | 발행·발행 취소·「전체 삭제」 직후와 백엔드 시작 때 발행 번호를 비교해 다른 것만 저장 |
| `src/main/fabric-mapping.js` | 저장·조회 경로 `GET/PUT/DELETE /fabric/mappings`. `og_fabric` 0.2.0의 함수를 호출 |
| `src/main/fabric-virtual.js` | Ontological DB에서만. 연결 정보로 그래프 `src_<온톨로지 ID>`에 가상 노드·관계를 생성. 목록과 제외 사유는 `GET /fabric/mapped-nodes` |

- 새 버전을 설치하면 프로젝트를 시작할 때 `ALTER EXTENSION og_fabric UPDATE`를 실행한다. 실패해도 기존 기능은 동작하고 다음 시작에 다시 시도한다.
- 데이터소스나 `mindsdb` 뷰를 바꾸는 경로를 추가할 때는 `virtuals.without(<데이터소스>, 작업)`으로 실행하고 `virtuals.schedule()`을 호출한다. 그러지 않으면 자동 생성된 노드가 변경을 막는다.
- 온톨로지 그래프의 「엔티티」 보기(`backend/…/ontology/virtual_graph.py`)도 조인 키를 같은 함수(`fabric_mapping.joins_of`)로 해석한다. 행만으로 판정할 수 없는 조인은 선을 그리지 않고 `GET /api/graph`의 `excluded`에 이유를 넣는다.
- 시험: `node --test test/fabric-virtual.test.js test/backend-fabric-mapping.test.js test/backend-virtual-graph.test.js`, 확장은 `bash scripts/test-og-fabric.sh`.

### 바깥 데이터베이스 — 데이터 패브릭 엔진
데이터 패브릭은 원천을 복사하지 않고 그 자리에서 읽는다. 원천이 어디 있든(같은 PC·사내망·인터넷) 접속만 되면 된다.
| 엔진 (`ENGINE =`) | 커넥터 · 클라이언트 | 매개변수 | 실측 (2026-10-24) |
|---|---|---|---|
| `postgres` | postgres_fdw | host·port·database·schema·user·password | 예제 DB, EBI RNAcentral 공개 DB(인터넷) 118개 테이블 |
| `mysql` (`mariadb`) | mysql_fdw 2.9.3 + MariaDB Connector/C 3.4(LGPL) + OpenSSL 3.5 | host·port·database·user·password | MySQL 8.0(Docker), EBI Rfam 공개 MySQL(인터넷) 64개 테이블 |
| `oracle` | oracle_fdw 2.9.0 + Oracle Instant Client 23 Basic Light | host·port·service·schema(소유자, 보통 대문자)·user·password | Oracle Database 23ai Free(Docker) |
| `sqlserver` (`mssql`) | tds_fdw 2.0.5 + FreeTDS 1.5(LGPL), TDS 7.2 | host·port·database·schema(기본 dbo)·user·password | Azure SQL Edge(Docker, SQL Server 엔진·같은 TDS) |
| `timescaledb` | postgres_fdw (postgres 와 같은 경로) | postgres 와 같음 | TimescaleDB pg16(Docker) 하이퍼테이블 10만 행·연속 집계 |
| `sqlite` | og_connectors `og_sqlite_fdw`(rusqlite, SQLite 내장) | file(서버 PC 의 경로) | 파일 하나(한글·JSON·BLOB·뷰) |
| `mongodb` | og_connectors `og_mongodb_fdw`(공식 Rust 드라이버) | host·port·database·user·password·tls (또는 uri) | MongoDB 7(Docker) |
| `influxdb` | og_connectors `og_influxdb_fdw`(HTTP, InfluxQL `/query`) | host·port·database(버킷)·token·tls | InfluxDB 2.7(Docker) 3만 점 |
| `clickhouse` | og_connectors `og_clickhouse_fdw`(HTTP) | host·port·database·user·password·tls | ClickHouse 24.8(Docker) 100만 행 |
| `snowflake` | og_connectors `og_snowflake_fdw`(SQL API v2, PAT 또는 키 쌍 JWT) | account·warehouse·database·schema·user·token 또는 private_key·role | 모의 서버(`scripts/connectors/snowflake-mock.py`) — **실계정 미검증** |
| `bigquery` | og_connectors `og_bigquery_fdw`(REST, 서비스 계정 JSON) | project·dataset·credentials(JSON)·location | bigquery-emulator(Docker) — **실계정 미검증** |
| `elasticsearch` · `opensearch` | og_connectors `og_elastic_fdw`(HTTP, `_search`·PIT/scroll) | host·port·index 패턴·user·password·tls·tls_verify | Elasticsearch 8.15·OpenSearch 2.17(Docker, HTTPS 자체 서명) |

- **og_connectors** (`fdw/og_connectors`, pgrx + 패치한 supabase-wrappers, Rust 만으로 빌드 — C 클라이언트 라이브러리가 없어 Linux·macOS·Windows 에서 같은
  코드): 위 8개 엔진 + `og_mysql_fdw`·`og_sqlserver_fdw`. 2026-12-04 부터 엔진은 **모든 OS 에서** MySQL·SQL Server 에 뒤의 둘을 쓴다
  (og_connectors 가 없을 때만 mysql_fdw·tds_fdw; MindsDB 엔드포인트는 mysql_fdw 가 있으면 그것). 이전에 C 커넥터로 만든 데이터소스는 그대로
  C 커넥터를 쓴다(해제 후 다시 연결하면 Rust 판). 조건·정렬·LIMIT·집계·GROUP BY 를 원천으로 넘기되, 원천 결과가 PostgreSQL 과 다를 수 있는 것은
  넘기지 않는다(대소문자 무시 콜레이션의 텍스트 `<>`·DISTINCT 등 — 텍스트 `=`·`IN` 은 넘기고 PostgreSQL 이 한 번 더 거른다).
  **조인 넘김**(`src/pushdown.rs`, databricks_fdw 의 것을 방언별로 일반화): 같은 서버 테이블끼리의 JOIN(INNER·LEFT·RIGHT·FULL — MySQL 은 FULL 없음,
  EXISTS·NOT EXISTS)과 그 위의 GROUP BY·집계·HAVING·ORDER BY·LIMIT 을 한 문장으로. 조인은 PostgreSQL 이 다시 검사하지 않으므로 정확한 것만 —
  MySQL·SQL Server 의 텍스트 비교·묶기는 이진 콜레이션 + 길이 비교(`text_eq`·`text_group`), 텍스트 정렬·실수 정렬·산술·함수는 넘기지 않음.
  대상: MySQL/MariaDB·SQL Server·SQLite·Snowflake·BigQuery(ClickHouse·Elasticsearch 는 아직 안 넘김). 끄기 `SET og_connectors.pushdown = off`.
  실측(MySQL 8.4, 10만 행, ms): 조인 10만 행 C 598~633 / Rust 280~305 / 넘김 끔 330~336, 조인+GROUP BY 102~106 / 100~102 / 208~235,
  조인+ORDER BY LIMIT 10 44~46 / 45~48 / 273~294. 원천의 실행 계획이 나쁘면(인덱스 없는 조건) 작은 표에서 넘김이 더 느린 경우도 있다(26→95).
  Cypher(같은 MySQL 원천 안 관계 + 조건, 4만 행): 넘김 203~212 ms / 끔 305~321 ms. Cypher 의 `count(r)` 집계는 엔진이 계산해 넘김과 무관(1.2~1.6 s).
  빌드: `bash scripts/build-connectors.sh [stage|install]`(모든 OS 공통, `build-all.sh` 가 부른다). 엔진 분기는 `patches/ontological/0011`.
- **og_fabric 시험**: `CRATES=og_fabric bash scripts/build-connectors.sh stage` 뒤 `bash scripts/test-og-fabric.sh`(다른 서버 불필요, 덤프·복원 포함),
  `bash scripts/test-connectors.sh --fabric`(원천 13종 실제 서버, 정답 대조). 둘 다 runtime/pg 에서 `ontological` 을 뺀 사본(:27498, `.cache/og-fabric-test`)에서 돈다.
- 다시 재기(새 엔진): `bash scripts/test-connectors.sh` — 컨테이너 `lite-conn-*` 를 띄워 데이터를 넣고, runtime/pg 로 만든 임시 PostgreSQL(:27499,
  `.cache/connectors-test`)에서 `scripts/connectors/fabric-engines.sql`(엔진마다 CREATE DATASOURCE·SHOW·가상 노드·Cypher·원천 간 관계·REFRESH·DROP)을 돌린다.
  앱의 DB 는 건드리지 않는다. `--down` 은 컨테이너 삭제. `TEST_PG=<PostgreSQL 위치>` 로 다른 빌드를 지정하면 그 엔진으로 돌고, `og_fabric` 이 있으면 함께 설치한다
  (데이터소스를 `og_fabric` 에 맡기는 엔진 — 패브릭 분리 2단계, `ontological-db` 의 `work/fabric-split`).
- 한글: 네 엔진 모두 원천의 한글이 그대로 온다(MySQL utf8mb4, Oracle AL32UTF8·NVARCHAR2, SQL Server NVARCHAR — 엔진이 커넥터의 문자셋을 정해 둔다).
- **여러 DB 를 한 질의로**: 바깥 테이블도 가상 노드가 되고, 가상 관계로 예제 ERP 와 이을 수 있다. 실측 질의 —
  Oracle 수입검사(FAIL, 「납땜 불량」) → ERP 협력사 → ERP 발주 → SQL Server 미지급 송장(「선적 지연 확인 후 지급」)을 한 Cypher 로 141 ms.
- 이 패키지가 Ontological 에 더한 것(`patches/ontological/0002`·`0003`): `oracle`·`sqlserver` 엔진, `mariadb` 별칭,
  원천 가져오기 옵션(postgres `import_collate 'false'` — 카탈로그 권한이 좁은 계정, mysql `import_enum_as_text` — ENUM 컬럼),
  커넥터 문자셋, SQL Server 는 TDS 7.2(7.3 이상에서는 DATE·DATETIME2 가 FreeTDS 고정 형식 문자열로 와서 PostgreSQL 날짜로 읽히지 않는다 —
  7.2 에서는 서버가 ISO 문자열로 보낸다. SQL Server 2005 이상·Azure SQL 이 7.2 를 쓴다). MySQL 원격 서버의 TLS 인증서는 MySQL 클라이언트 기본값처럼 **검증하지 않고 암호화만** 한다
  (`MARIADB_TLS_DISABLE_PEER_VERIFICATION`, Connector/C 3.4 는 기본이 검증이라 자체 서명 인증서 서버가 거절됐다).
- 이 패키지가 mysql_fdw 에 더한 것(`patches/mysql_fdw/0001`, 2026-11-18 — `build-fdw.sh`·`build-fdw-linux.sh` 가 적용, 안 맞으면 빌드 중단):
  조인을 원천으로 내려보낸 조회가 열을 하나도 가져오지 않을 때(`SELECT true FROM <조인 뷰> LIMIT 1`, `EXISTS (…)` — 원천 질의는
  `SELECT NULL FROM …`) 결과 바인드 배열을 0칸으로 잡아 배열 밖을 읽던 결함. 같은 질의가 통과하거나, `failed to bind the MySQL query:`
  로 실패하거나, 엔진 프로세스가 죽었다(signal 11, `libmariadb` `mthd_stmt_fetch_to_bind`). 한 MySQL 원천의 테이블을 조인한 뷰 위의
  가상 노드 클래스를 발행(타입 선언)할 때 걸린다. 실측(Linux, MariaDB 11.4): 고치기 전 `EXISTS` 10/10 엔진 종료·다른 조회 뒤 열 없는
  조회 20/20 실패 → 고친 뒤 모두 정상, 보통 조회 결과는 같음. 데스크톱 앱(macOS)은 `build-fdw.sh` 로 다시 빌드해 패키징한 판부터 들어간다
  (패치는 같은 원본 REL-2_9_3 에 맞지만 **macOS 빌드는 아직 돌려 보지 않았다**). Ontologic Platform 이 이 저장소에서 빌드하는 Linux 실행부는
  `build-fdw-linux.sh` 가 적용한다. Windows 판에는 mysql_fdw 가 없다(og_mysql_fdw 가 대신한다).
  `0002`(2026-12-04): 부호 없는 정수 열을 넉넉한 형으로 — `information_schema` 의 DATA_TYPE 에는 `unsigned` 가 없어 원래 규칙이 맞지 않았고,
  `INT UNSIGNED` 가 int, `BIGINT UNSIGNED` 가 bigint 로 들어와 범위를 넘는 값에서 읽기가 실패했다(이제 bigint·numeric(20)).
  또 `SET` 열이 하나라도 있으면 테이블 전체를 들여오지 않았다(경고만) — 이제 그 열을 text('a,c')로.
- 다시 재 보기: `bash scripts/test-fabric-engines.sh` — 테스트 서버 셋(MySQL·Oracle·SQL Server)을 Docker 로 띄워 데이터를 넣고,
  새 데이터 폴더로 앱을 띄워 연결·컬럼·가상 노드·미리보기·여러 DB 질의를 확인한다(`docs/fabric-engines-result.json`).
  `--internet` 은 EBI 공개 서버까지, `--down` 은 컨테이너 삭제. SQL Server 2022 이미지는 amd64 전용이라 Docker Desktop 의
  Rosetta 옵션이 꺼져 있으면 Azure SQL Edge 로 대신한다.
- Oracle Instant Client 는 Oracle 의 무료 배포 조건으로 함께 싣는다(Basic Light: 영문 메시지, UTF-8·Latin 문자셋). 다른 클라이언트
  라이브러리는 LGPL(MariaDB Connector/C, FreeTDS)·Apache-2.0(OpenSSL) — 동적 라이브러리로 싣는다.

### 화면 (Ontological 포털과 같은 디자인)
- `overlay/studio-frontend/src/lite/lite-theme.css` — 포털의 토큰(`#14171c`·`#191d24`·`#20252e`·`#2c333e`, 강조 `#18b6a0`·`#4c8bf5`)을 Studio 토큰에 매핑. 강조색 버튼은 포털처럼 어두운 글자, 그라데이션 제목 제거, 탭·배지·스크롤바 정리. 라이트 테마는 같은 체계의 밝은 판(포털 자체는 다크 전용이라 라이트에서도 포털 영역은 어둡다).
- `LiteIcon.vue` — 레일의 이모지(🏗 💬 📊 …)를 포털과 같은 선 아이콘(24px 격자, 1.6 획)으로 교체.
- 부팅 화면(`src/renderer/boot.html`)도 같은 팔레트, 단계별 소요 시간 표시.
- **브랜드(무채색)** — O 와 L 이 맞물린 마크(L 가로획 끝은 45° 사선)를 검은 둥근 박스에서 **파낸** 형태와,
  박스 + "Ontology Studio" 워드마크(Roboto Bold, Apache-2.0, 윤곽선으로 변환)의 로크업. 한 색(검정 + 투명)이라
  다크 테마에서는 CSS `invert` 로 뒤집는다. `scripts/make-brand.py --font Roboto-Bold.ttf` 가
  `src/renderer/brand-box.svg`(레일·파비콘) · `brand-box-small.svg`(틈을 넓힌 작은 크기용) · `brand-lockup.svg`(홈·부팅)를 만들고,
  `build-frontend.sh` 가 SPA public 으로 복사한다. `npm run icon` 이 앱 아이콘 `build/icon.png`(검은 타일에 흰 마크)와
  메뉴 막대 아이콘 `resources/tray/`(18pt 박스, 단색 템플릿 `trayTemplate` + 다른 OS 용 흰색 `tray`)를 그린다.
  색 있는 마크(`brand-mark.svg`)는 기하 원본으로 남겨 두었다.
- **메뉴 막대(트레이)** — `src/main/tray.js`. 상태(시작 단계·실행 중·실패)와 에이전트, 홈 열기 · 포털 탭 · 데이터소스 탭 · 새 창, studio.env · 로그 열기, 종료.
  창을 닫으면 앱도 종료한다(트레이에 남겨 백그라운드로 돌리지는 않는다).
- Studio 원본은 고치지 않는다. `scripts/build-frontend.sh` 가 원본을 `.cache/build/frontend` 로 복사한 뒤
  `overlay/studio-frontend/`(새 파일)를 덮고 `patches/studio-frontend/*.patch`(기존 파일 변경: AppShell 의 아이콘·데이터소스 패널 선택, main.js 의 테마 import)를 적용해 빌드한다. 패치가 안 맞으면 빌드가 멈춘다.

### 소스 출처 (원본 저장소는 수정하지 않음)
| 구성요소 | 출처 | 방법 |
|---|---|---|
| Ontological 엔진·Bolt·포털 | `/Users/uengine/ontological-fabric` (exp/virtual-fabric, 9df7acc) + ontology-studio/ontological-db 의 `9b88b3a`(Studio 용 Neo4j 호환 수정) + 이 패키지의 `patches/ontological/*.patch`(`SHOW COLUMNS` 문장과 회귀 테스트) | `git archive` + `git apply` + `patch` → `vendor/ontological` |
| PostgreSQL 16.15, pgvector 0.8.7 | 공식 소스 tarball | 소스 빌드 (ICU·OpenSSL·readline 없음 → macOS 시스템 라이브러리 외 의존 없음) |
| Ontology Studio backend·skills·cliagents·frontend | `/Users/uengine/ontologic/ontology-studio` (feat/kinetic-action-layer) | 복사 후 빌드 (`uv export --locked`). SPA 는 `overlay/` + `patches/studio-frontend/` 를 얹어 빌드 |
| 예제 데이터 | Ontological virtual_fabric 튜토리얼 (erp.sql + wms_crm.sql 을 PostgreSQL 스키마로 이식) | `resources/sample/sample.sql` |
| Platform 발행 도구 (`ogp_publish` 와 그것이 쓰는 `ogp_export`·`ogp_bundle`·`ogp_import/chain`·`validate`) | Ontologic Platform 저장소 `tools/` (2026-11-18 작업 폴더 — 파일별 sha256 은 `resources/platform-publish/SOURCE.md`) + `patches/platform-publish/*.patch` | `scripts/fetch-platform-publish.sh` 가 복사 후 패치 → `resources/platform-publish/` |

## 2. 실행

### 설치 (macOS)
`dist/Ontological Studio-<버전>-arm64.dmg`(Intel Mac 에서 빌드하면 x64)를 열고 앱을 Applications 폴더로 끌어 놓는다. 같은 내용의
`…-mac.zip` 도 있다. 개발 중에는 `open "dist/mac-arm64/Ontological Studio.app"`.

- **ad hoc 서명만 있고 공증은 없다**(Apple Developer ID 인증서가 없음, `scripts/adhoc-sign.js` 가 afterPack 에서 번들 전체를 서명).
  인터넷에서 받은 DMG 의 앱을 처음 열면 macOS 가 「확인할 수 없습니다」로 막는다 — 시스템 설정 › 개인정보 보호 및 보안 › 「그래도 열기」
  (macOS 14 이하는 우클릭 › 열기도 된다). 한 번 허용하면 다음부터는 그냥 열린다. 번들 서명이 깨져 있으면 이 길이 없고 「손상되었기 때문에」가 뜬다.
  앱 안의 PostgreSQL·Python·Bolt 등은 격리 표시가 붙어 있어도 막히지 않는다(실측: 런타임 실행 파일·라이브러리 전부에
  `com.apple.quarantine` 을 붙이고 띄워도 정상 기동). 그래도 막히면 `xattr -dr com.apple.quarantine "/Applications/Ontological Studio.app"`.
- 배포용으로는 Developer ID 서명 + 공증(notarytool)을 해야 한다 — 인증서·계정이 생기면 `electron-builder.yml` 의
  `mac.identity`·`hardenedRuntime`·`notarize` 만 켜면 된다(안의 실행 파일도 모두 서명 대상).
- Intel Mac 판은 Intel Mac 에서 같은 명령(`npm run build:runtime && npm run dist`)으로 빌드한다(런타임 전체가 x86_64 로 다시 빌드된다).
- DMG 창 배경은 `npm run icon` 이 `build/dmg-background{,@2x}.png` 로 그린다(로크업 + Applications 로 가는 화살표).

### 설치 (Windows x64)
`Ontological Studio Setup <버전>.exe`(NSIS, 현재 사용자 설치 — 관리자 권한 없이). GitHub Actions 가 만든다:
이 저장소의 `.github/workflows/windows.yml` → `scripts/win/build-windows.sh`
(Windows 러너: MSVC · Rust · Node · uv) → 패키지 E2E → 아티팩트 `ontological-studio-windows`.
- 런타임: PostgreSQL 16.15(EDB 바이너리) + pgvector(nmake) + Ontological 확장(pgrx, MSVC) · Bolt(.exe) · 포털 · CPython 3.12(uv) ·
  Studio · kinetic-action · busybox-w32 의 `bash.exe`(Studio 로컬 샌드박스가 `bash -lc` 를 요구한다).
- Windows 에서 다른 점(코드): PostgreSQL 을 `pg_ctl` 로 띄우고 내린다(관리자 권한으로는 postgres.exe 가 안 뜨고, SIGINT 가 없다),
  `python.exe`·`.exe` 경로, 고아 회수는 PowerShell 로 명령줄 확인, CLI 탐지는 PATHEXT(`claude.cmd`), 창은 titleBarOverlay(오른쪽 창 버튼).
- 아직 Windows 에 없는 것: MySQL·Oracle·SQL Server 커넥터(연결 폼이 이 설치에 없는 엔진을 흐리게 보인다). 서명이 없어 처음 실행 때
  SmartScreen 의 「추가 정보 › 실행」이 필요하다. Claude Code 를 Windows 에서 쓰려면 Git for Windows(bash)가 필요하다(Claude Code 의 요구).
- 빌드 원천: CI 는 다른 비공개 저장소에 접근하지 않는다 — `sources/` 에 빌드가 쓰는 원천의 정확한 커밋을 담아 둔다
  (`scripts/snapshot-sources.sh`, 출처는 `sources/SOURCES.md`). 원천을 올리면 스냅숏을 다시 만들어 커밋한다.
부팅 화면이 단계(PostgreSQL → 첫 실행 준비 → Ontological → Studio)를 보여 준 뒤 홈(입구)으로 바뀐다.
첫 실행에는 예제 DB 를 만들고 패브릭에 등록한다(`resources/sample/fabric.cypher`, Bolt 로 전송).
종료(⌘Q·창 닫기)하면 backend·MCP → portal·bolt → PostgreSQL(SIGINT, fast shutdown + checkpoint) 순으로 내린다.

**에이전트**(온톨로지 구축·질의 대화)는 ONTOLOGIC Studio 데스크톱과 같은 규칙을 따른다. 기본은
`AGENT_BACKEND=cliagents` 이고, 이 PC 의 코딩 CLI(Claude Code, 또는 Codex)가 Studio 의 스킬(`skills/`)을
받아 실행한다. Studio 도구는 백엔드에 붙은 agent-bridge MCP(`/mcp/agent-bridge/<mode>/`)로 쓴다. CLI 가 자기
로그인을 쓰므로 API 키가 필요 없다. Finder 로 띄운 앱은 PATH 가 짧아서 `/opt/homebrew/bin`·`~/.local/bin`·
`~/.claude/local` 등을 덧붙여 찾는다. CLI 가 없으면 내장 에이전트(deepagents)로 실행하고 그 이유를 홈에 보여 준다.
내장 에이전트는 `studio.env` 의 `OPENAI_API_KEY`(또는 `OPENAI_BASE_URL`)가 있어야 대화가 된다.
에이전트는 메뉴 **런타임 › 에이전트** 에서 바꾼다. 바꾸면 `studio.env` 에 쓰고 Studio 백엔드·MCP 만 다시 띄운다.
스캔 문서 OCR·임베딩·품질 추출은 cliagents 에서도 OpenAI 키로 직접 부르므로, 키가 없으면 그 기능만 동작하지 않는다.
그래프·패브릭 조회는 에이전트 없이 동작한다.

### 데이터·포트
| 항목 | 위치/값 |
|---|---|
| 사용자 데이터 | `~/Library/Application Support/Ontological Studio/`, Windows `%APPDATA%\Ontological Studio` (`ONTOLOGICAL_STUDIO_USER_DATA` · 예전 `ONTOLOGY_LITE_USER_DATA` 로 변경). 예전 이름(Ontology Studio Lite)의 데이터 폴더는 첫 실행 때 옮긴다 |
| PostgreSQL 데이터 | `<userData>/pgdata` |
| 비밀번호 | `<userData>/secrets.json` (0600, 설치별 무작위 생성 — superuser `og`, 읽기 전용 `fabric_ro`, 서비스 `sample_svc`, 예제 시스템 키, kinetic 서명 키) |
| 액션 상태 | `<userData>/kinetic.db` (kinetic-action: 시스템 등록·계획·실행·감사 로그, SQLite) |
| 로그 | `<userData>/logs/` (desktop · postgres · bolt · portal · backend · mcp · kinetic · erp · wms · crm, `boot-timings.json`) |
| 포트 (선호값, 사용 중이면 빈 포트로) | PG 27432 · Bolt 27687 · 포털 27474 · backend 27800 · MCP 27810 · MCP 게이트웨이 27811 · UI 27900 · kinetic 27830 · ERP 27841 · WMS 27842 · CRM 27843 — 한 번 정해지면 `ports.json` 에 고정. `ONTOLOGY_LITE_<이름>_PORT` 로 지정 가능. 예제 시스템 포트가 바뀌면 등록 주소를 고친다 |

모두 `127.0.0.1` 에만 바인딩한다. PostgreSQL 인증은 scram-sha-256.

### 개발 실행 / 빌드
```bash
npm install
npm run build:runtime     # = scripts/build-all.sh (약 1분, 툴체인 캐시가 있을 때)
                          #   fetch-sources → build-toolchain(rust·cargo-pgrx, .cache/ 안에만 설치)
                          #   → build-postgres → build-ontological → fix-dylibs → build-fdw → build-studio → build-kinetic
bash scripts/build-frontend.sh   # SPA 만 다시 빌드 (오버레이·패치 포함, 수 초) — 화면 작업할 때
npm start                 # electron . (runtime/ 를 그대로 사용)
npm run dist              # 제3자 고지 → electron-builder → dist/ 의 DMG·zip (ad hoc 서명)
npm run e2e               # Playwright(_electron)로 패키지 앱 검증 + docs/ 스크린샷
npm run measure           # 실측 → docs/measurements.json
python3 scripts/make-brand.py --font <Roboto-Bold.ttf>   # 로고 SVG (박스·로크업)
npm run icon              # brand-box*.svg → build/icon.png (앱 아이콘) + resources/tray/ (메뉴 막대)
```
빌드는 `~/.cargo`, `~/.rustup`, `~/.pgrx`, Homebrew 를 건드리지 않는다(`scripts/env.sh`).
쉘에 `ELECTRON_RUN_AS_NODE=1` 이 있으면 `env -u ELECTRON_RUN_AS_NODE npm start` 로 실행한다.

## 3. 실측 (2026-10-24, Apple M4 Max · 128 GB · macOS 26.0.1, 패키지 앱)

`scripts/measure.py` — 앱 프로세스 트리 전체(Electron 4개 + 자식 전부)의 RSS, 60초 구간 CPU 시간 차분, du.

### 디스크
| 항목 | 크기 |
|---|---|
| 다운로드(zip) | **177 MB** |
| 설치(.app) | **497 MB** — Electron 233 MB · Python 런타임+의존성 201 MB · PostgreSQL+확장 27 MB · SPA 3 MB · Bolt 2 MB · 포털 1 MB |
| 첫 실행 후 데이터 | **79 MB** (pgdata 72 MB, 대부분 WAL 세그먼트와 템플릿 DB) |

### 기동 시간 (프로세스 시작 → 첫 화면 로드 완료 · 탭 구조 이전에 잰 값)
| | 첫 실행(빈 데이터) | 이후 실행 |
|---|---|---|
| P 코어 (기본) | **6.0 s** (PG 0.7 · 확장/예제 DB 0.3 · Ontological 0.2 · 패브릭 시드 0.1 · Studio 4.2) | **5.4 s** |
| E 코어만 (`taskpolicy -b`, 저사양 근사) | 20.2 s | 17.5 s |

대부분은 Studio backend(파이썬 import)가 차지한다. DB 계층(PostgreSQL+Bolt+포털)은 1초 안에 준비된다.

### 메모리(RSS)·CPU — 화면 로드 후 60초 유휴
| 프로세스 | 수 | RSS (이후 실행) | RSS (첫 실행) |
|---|---|---|---|
| Electron main / renderer / GPU / network | 4 | 156 / 130 / 69 / 45 MB | 162 / 191 / 88 / 46 MB |
| Studio backend (python) | 1 | 192 MB | 197 MB |
| Studio MCP (python) | 1 | 106 MB | 106 MB |
| Ontological portal (node) | 1 | 64 MB | 65 MB |
| Ontological Bolt | 1 | **7 MB** | 7 MB |
| PostgreSQL (postmaster + backend/worker) | 8 | 49 MB | 112 MB (11) |
| **합계** | 16 | **816 MB** | 973 MB |
| 기동 중 최대 | | 834 MB | 878 MB |
| 유휴 CPU (전체) | | **0.2 %** | 6.1 % (첫 60초: Chromium 캐시 생성) |

RSS 는 공유 라이브러리 페이지를 프로세스마다 중복 계산하므로 실제 점유는 이보다 작다.
부하: 3-hop 패브릭 질의(PG 원천 3개 테이블 조인)를 Bolt 로 200회 — p50 2.0 ms, p95 3.2 ms, 이후 RSS 변화 없음.
종료: 0.3~0.5 s, 남은 프로세스 0.

### 권장 최소 사양
| | 최소 | 권장 | 근거 |
|---|---|---|---|
| CPU | Apple Silicon (M1 이상, arm64) | M1 이상 | E 코어만으로도 20 s 안에 기동 |
| RAM | **4 GB** | **8 GB** | 앱 전체 유휴 0.8 GB·최대 0.9 GB. 문서 추출·에이전트 대화(LLM 응답·PDF 파싱)와 macOS 자체 몫을 더한 값 |
| 디스크 | **1 GB** 여유 | 2 GB 이상 | 앱 0.5 GB + 데이터 0.08 GB + 업로드 문서·그래프 증가분 |
| OS | macOS 13 이상 (빌드 대상) | — | 실측은 macOS 26 |
| 네트워크 | 불필요 (LLM 기능만 필요) | — | 모든 포트 127.0.0.1 |

비교: 같은 저장소의 기존 데스크톱(`ontology-studio/desktop`, Podman + Neo4j + MindsDB…)은 DMG 2.3 GB,
Podman VM 기본 6 GB, 문서상 권장 RAM 16 GB / 최소 8 GB 이다.

## 4. 검증 (E2E)

`npm run e2e` (Playwright `_electron` 로 패키지 앱을 띄움) 결과 — `docs/e2e-result.json`:

- Studio 화면 로드 (`docs/01-studio-home.png`) — 「온톨로지 구축 › 소스」에 패브릭 데이터소스 crm · erp · wms 표시
- `GET /api/neo4j/status` → `connected` (Studio backend → Bolt → Ontological)
- `GET /api/datasources` → 3개, `…/wms/tables/shipment/sample` → 실제 행 (Studio → 패브릭 브리지 → Bolt → postgres_fdw → sample DB)
- erp 선택 시 스키마(테이블 4개)와 「테이블 구조로 바로 생성」 노출 (`docs/02-studio-datasource-erp.png`)
- 첫 화면은 홈(`docs/00-home.png`) — 최근 항목에 패브릭 데이터소스 3개. 이후는 모두 홈 카드로 연 탭에서 한다
  (구축 · 데이터소스 · 포털 세 탭이 동시에 열려 있는 것까지 확인. 스크린샷은 셸의 탭 줄과 활성 탭을 합성한 창 모습).
- **포털 탭**에서 그래프 `sample` 을 골라 다음 질의를 입력·실행 → 4행 (`docs/03-portal-fabric-query.png`), 같은 질의를 Bolt(neo4j-driver)로 다시 보내 같은 4행 확인
  ```cypher
  MATCH (sh:Shipment)-[:SHIPS]->(po:PurchaseOrder)-[:ORDERED_FROM]->(s:Supplier)
  WHERE sh.delay_days > 0
  RETURN sh.shipment_no, sh.ship_status, sh.delay_days, po.po_id, s.name ORDER BY sh.delay_days DESC
  ```
- 「데이터소스」 탭 (`docs/04-datasource-tab.png`, `docs/05-virtual-graph.png`):
  `SHOW COLUMNS` 로 erp.purchase_order 컬럼 5개(타입 `numeric(12,2)` 등, `po_id` KEY), 노출 안 된 erp.po_line 을 화면의 폼으로
  가상 노드로 만들어 9행 미리보기, 이어서 `DROP VIRTUAL NODE` 로 되돌림.
- 액션 레이어: `/api/act/health` 연결됨(신원 lite-user), `/api/act/systems` 에 sample-erp·wms·crm, 스키마 「공급망 운영 (예제)」 존재,
  kinetic-action 에 `Shipment.expediteShipment`(지연 > 3일) 계획을 만들면 SHP-02·SHP-03 두 건이 승인 대기(실행은 하지 않음).
- 실행까지(별도 실측, 개발 실행): 질의·액션 탭에서 Claude Code 에이전트가 계획(39초) → 계획 카드에서 승인 → "실행해"(16초):
  두 선적 모두 WMS·ERP 단계 성공, 패브릭에서 priority URGENT 확인 → "취소해 줘"(13초): 역순 보상, NORMAL 로 복귀·ERP 독촉 WITHDRAWN.
- 종료 후 남은 프로세스 없음. zip 을 다른 경로에 풀어 실행해도 동작(재배치 확인, 바이너리에 빌드 경로 참조 없음).

## 5. 제한 사항

- **원천 DB 에 임의 SQL 을 보내는 경로는 없다.** Studio 의 text2sql `direct-sql`·MindsDB 문장(`POST /api/query`)은
  브리지가 501 로 거절한다. 따라서 「데이터소스 기반 가상 클래스」처럼 SQL 을 직접 실행하던 Studio 기능은 동작하지 않는다.
  Ontological 에서는 원천 조회를 가상 노드(Cypher)로 한다. 이 경로를 Studio 에 붙이려면 Studio 쪽 변경(가상 노드 질의) 또는
  Ontological 의 공식 SQL 게이트웨이(`sql-gateway/`) 사용 여부를 정해야 한다.
- 컬럼 정보는 이 패키지가 Ontological 에 더한 `SHOW COLUMNS FROM <ds>.<table>` 로 모든 테이블에 대해 준다(원천 타입·NOT NULL,
  KEY 는 가상 노드의 키). 원천의 PK·FK 는 postgres_fdw 가 들여오지 않으므로 없다.
- 「온톨로지 구축」의 「테이블 구조로 바로 생성」(`/api/schema/generate-from-catalog`)은 동작하지 않는다. 이 기능은 패브릭이 아니라
  그래프 안의 카탈로그 노드 `(:Table)-[:HAS_COLUMN]->(:Column)`(전체판에서는 robo-analyzer 가 씀)를 읽는데 Lite 에는 그 노드가 없다.
  빈 상태에서 그 Cypher 는 Ontological 에서 `operator does not exist: text = jsonb` 로 실패한다(엔진 호환 결함).
- 데이터소스 엔진은 PostgreSQL·MySQL/MariaDB·Oracle·SQL Server. MindsDB(엔진은 안다)·그 밖의 DB(DB2·Snowflake 등)는 커넥터가 없다.
  실제 SQL Server 2022 는 이 PC(Rosetta 꺼짐)에서 못 띄워 Azure SQL Edge 로 쟀다.
- 예제의 가상 노드·관계는 그래프 `sample` 에 있다(데이터소스는 전역). Studio 가 온톨로지를 만드는 `ontology` 그래프에 두었더니
  문서로 만든 `Supplier` 클래스가 읽기 전용 가상 `Supplier` 와 부딪혀 적재·발행이 실패했다. 예전 설치는 첫 기동 때 자동으로 옮긴다.
  포털에서 예제를 보려면 그래프 선택에서 `sample` 을 고른다. 「데이터소스」 탭은 그래프별로 보여 주고, 노출할 그래프를 고르게 한다.
- 데이터소스는 생성 당시 PostgreSQL 포트를 기억한다. 포트는 고정되지만, 다른 프로그램이 그 포트를 차지해 바뀌면
  예제 가상 노드·데이터소스를 지우고 다시 등록한다(사용자가 그 데이터소스에 만든 가상 노드도 지워짐).
- 코드 분석 화면(robo-data-frontend, robo-analyzer/catalog)은 넣지 않았다. 「데이터소스」 메뉴는 위의 패브릭 화면으로 바뀌었다.
- 키네틱 실행기는 직접 모드로만 돈다 — Spring api-gateway(Java)는 넣지 않았다. 시스템 인증은 kinetic-action 이 붙인다(api_key·basic·bearer·
  OAuth2 client credentials·login_token). 게이트웨이의 경로 정책·레이트 리밋은 없다. `ER_RERANK_URL` 기본값은 이 PC 의 다른 서비스에 닿지 않도록 막아 둔다.
- **클래스 이름은 온톨로지(스키마)를 넘어 전역이다**(Studio 의 설계). 예제 온톨로지와 사용자가 만든 온톨로지에 같은 이름의 클래스(예: Supplier)가
  있으면 인스턴스가 한 라벨에 섞이고, 한쪽이 발행한 유일 키와 겹치는 인스턴스는 적재되지 않는다(실측: 문서로 만든 '대성케이블'이 이미 있는 폴더에서
  예제 Supplier S-KR-02 가 건너뛰어짐 — 시드 로그에 남는다). 액션 대상은 조건(where)에 맞는 노드만이라 예제 액션은 영향받지 않았다.
- 종료가 3~4초 걸린다 — Studio 백엔드가 kinetic-action 으로 이어진 연결 하나를 정리하느라 graceful shutdown 상한(3초)까지 기다린다.
- **발행 버튼이 없다.** 이 Studio 판의 화면에는 스키마 발행 기능이 없고, 구축 에이전트는 Golden Command 가 있을 때만
  `schema_publish` 를 부른다. 문서로만 구축하면 질의 쪽 `graph://schema` 가 "발행된 온톨로지가 없다"고 답한다.
  지금은 구축 대화창에 "발행해 줘"라고 지시하면 에이전트가 발행한다(시연 영상도 이 방법).
- 데이터 폴더(`ONTOLOGY_LITE_USER_DATA`)마다 인스턴스가 하나씩 뜬다. 다른 폴더로 띄우면 평소 쓰는 앱 옆에서 따로 돌고, 빈 포트를 잡는다.
- 「품질 검수」 등 일부 화면 안쪽의 안내용 이모지(🎉 등)는 그대로 두었다. 레일·상단 탭의 아이콘만 바꿨다.
- Studio 탭 하나가 렌더러 프로세스 하나다(유휴 약 130 MB 안팎). §3 의 메모리 실측은 탭 구조 이전(Studio 한 화면) 값이며 다시 재지 않았다.
  지금은 시작 화면이 홈(가벼운 셸 페이지)이라 처음 띄운 상태는 그보다 작고, 탭을 열 때마다 늘어난다.
- 운영 DB(배포 대상)가 따로 없다. `ONTOLOGICAL_ADMIN_PROD_URL` 은 기본적으로 연결되지 않는 주소이므로 개발→운영 배포 기능은 비활성.
- 에이전트 대화는 Claude Code·Codex CLI 가 있으면 키 없이 된다. 없으면 `studio.env` 에 키를 넣는다. `load_dotenv()` 가 설치 위치 위쪽의
  `.env` 를 줍지 않도록 `PYTHON_DOTENV_DISABLED=1` 로 실행한다.
- macOS(Apple Silicon·Intel)·Windows x64 를 빌드한다. Developer ID 서명·공증과 Windows 코드 서명은 없다. Linux 는 같은 구조로 가능하지만(PG·확장·Bolt 재빌드 필요) 하지 않았다.
- 크기의 대부분은 Electron(233 MB)과 파이썬 런타임(201 MB; cryptography·Pillow·pdf 파서 등), kinetic-action 의존성(101 MB, 같은 CPython 위의
  별도 site 폴더)이다. 앱 619 MB · zip 199 MB. 더 줄이려면 이것들을 손봐야 한다.

## 6. 파일

```
src/main/index.js         부팅 순서·메뉴·종료, 셸 동작(설정·로그 열기, 상태 정보)
src/main/tabs.js          탭형 창: 셸 페이지 + 탭별 WebContentsView, 새 창 분리, 단축키, IPC
src/preload/index.js      window.liteShell (탭 조작·셸 동작 — main 이 보낸 쪽을 확인)
src/main/postgres.js      initdb·기동·설치 단계(확장·그래프·예제 DB)
src/main/services.js      Bolt·포털·Studio backend/MCP 기동, 패브릭 시드(Bolt), 에이전트 선택(cliagents/deepagents)
src/main/kinetic.js       kinetic-action·예제 시스템 기동, 서명 키·토큰·JWKS, 예제 시스템 등록
src/main/fabric-bridge.js data-fabric/text2sql 호환 카탈로그 + 데이터소스 탭 쓰기(/fabric/*), 모두 Bolt 패브릭 문장
src/main/web.js           로컬 origin (SPA·프록시·브리지, JWKS)
src/main/procs.js         자식 프로세스·준비 대기·고아 회수
src/main/mcp-gateway.js   프로젝트 워커(시작·유휴 정지·동시 실행 수)와 MCP 프로젝트 게이트웨이 — 데스크톱 앱·서버 모드 공용
src/main/ports.js         포트 할당 (선호 → 빈 포트, 고정)
src/renderer/boot.html    부팅 화면
src/renderer/shell/       셸 페이지: 탭 줄(타이틀바) + 홈(입구) — index.html · shell.css · shell.js
src/renderer/brand-*.svg  로고: box·box-small·lockup (make-brand.py 생성, 무채색), brand-mark.svg 는 색 있는 기하 원본
src/main/tray.js          메뉴 막대 아이콘과 메뉴
resources/tray/           트레이 아이콘 (npm run icon 으로 생성)
resources/sample/         sample.sql (예제 업무 DB), services.sql (예제 시스템 테이블·계정), fabric.cypher (첫 실행 패브릭 문장),
                          services/ (예제 시스템 erp·wms·crm, FastAPI), seed_ontology.py (예제 온톨로지·액션·골든 커맨드)
overlay/studio-frontend/  Studio SPA 에 얹는 새 파일: src/lite/{FabricDataSourcePanel.vue, LiteIcon.vue, lite-theme.css, tab-bridge.js, nav-history.js},
                          src/lite/board/{AppMaker.vue, PromptComposer.vue, MentionTree.vue, mentions.js, CodeAppView.vue, CodeAppList.vue, codeapps.js, WidgetActions.vue} (온톨로지 앱)
patches/studio-frontend/  Studio SPA 기존 파일 변경 (0001 AppShell·main.js: 아이콘·데이터소스 패널·탭 연결, 0002 도구 배지 이름,
                          0003 질의·액션 예시를 예제 온톨로지 것으로·계획 카드에서 내부 속성 열 숨김, 0004 보드 낮/밤 테마,
                          0005 보드 멘션 입력·앱 만들기·팔레트 속성, 0006 코드 앱, 0007 위젯 액션 버튼·표 행 선택,
                          0013 구축·질의·액션 대화가 화면을 잠그지 않고 「진행 중」 표시 — 다른 화면에 다녀오거나 새로 고쳐도 이어서 받음,
                          0014 바인딩 편집 창이 열릴 때 그 위치로 스크롤 — 긴 스키마 목록 아래 화면 밖에 열려 ⛁ 가 안 되는 것처럼 보이던 것,
                          0015 그래프에서 클래스를 고르면 액션 목록(이름·버전)과 「액션 편집」 — 정보 탭 편집 창을 액션 탭으로 바로 연다,
                          0016 브라우저 뒤로·앞으로가기: 레일 화면·앱 빌더(갤러리/대시보드/코드 앱)·품질 검수 탭을 기록에 남김 — src/lite/nav-history.js,
                          데스크톱 셸은 마우스 뒤로·앞으로 버튼과 Alt+←/→ (맥 ⌘[ ⌘]),
                          0018 레일 메뉴 「대시보드」 → 「앱 빌더」(화면 이름만 — 그 안에서 만드는 대시보드는 그대로 대시보드))
patches/studio-backend/   Studio 백엔드 변경 (0001 스키마 속성·보드 프로파일, 0002 보드 에이전트를 이벤트 루프 밖에서·축 따라 위젯 종류,
                          0009 대화 턴을 SSE 연결과 떼어 서버에서 돌림: 이벤트 버퍼·/api/stream/attach?from=n·/api/agent/runs·/api/agent/stop(CLI 종료),
                          0011 동기 도구를 루프 밖에서 + 진행 알림, 추출 모델 호출 동시 실행,
                          0017 행동 실행 도구 ontology_invoke_behavior · 한 Databricks 서버만 쓰는 SQL 을 원천에서 통째로
                          실행(ontology/remote_sql.py, sqlglot) · 보조 테이블 범위 검사 · 시간 초과 메시지 · 질의 안내문,
                          0024 적재 클래스 entity_fetch 의 범위 조건·묶음·없는 속성 오류,
                          0025 entity_search(MCP ontology_list_entities 의 criteria)도 같은 조건·행 수. 검사: npm test 의 backend-materialized-fetch)
fdw/databricks_fdw/       Databricks 커넥터(pgrx). pushdown.rs 조인·단일 테이블 OR 조건 넘김, remote.rs 원격 1문장 실행 함수
                          databricks_fdw_remote_query(0.2.0, sql/ 의 갱신 스크립트), fdw/vendor 는 supabase-wrappers 패치본
fdw/og_fabric/            데이터 패브릭 확장(pgrx, 모든 객체가 `fabric` 스키마). 데이터소스 등록·가져오기·갱신·삭제, 쓰기 거부,
                          CREATE/DROP/REFRESH DATASOURCE · SHOW DATASOURCES/TABLES/COLUMNS/ROWS 문장(fabric.run · fabric.translate).
                          다른 확장은 fabric.source_table(테이블 → 데이터소스·시간대)로 읽는다.
                          그래프 엔진(ontological) 없이 설치·동작한다. 엔진 패치 0017 부터 데이터소스는 이 확장이 맡고,
                          기존 프로젝트 DB 의 등록 정보는 프로젝트를 열 때 옮긴다(src/main/postgres.js migrateFabric)
patches/ontological/      Ontological 엔진 변경 (0001 SHOW COLUMNS + 회귀 테스트, 0002 원천 가져오기 옵션, 0003 oracle·sqlserver 엔진·문자셋)
resources/studio.env.example
scripts/                  build-*.sh (build-frontend.sh = SPA 만, build-fdw.sh = 바깥 DB 커넥터), fix-dylibs.sh, e2e.js, measure.py, make-icon.js, make-brand.py
                          test-fabric-engines.sh + fabric-engines.js + fabric-engines/*.sql (바깥 DB 실측)
demo/doc-build-ask/       시연 영상: 문서 한 장 → 구축 → 발행 → 질의 (record.js · ElevenLabs 나레이션 · build_video.py)
demo/golden-command-action/ 시연 영상: 골든 커맨드 → 구축 에이전트가 액션 생성·검증 → 질의 → 승인·실행 → 패브릭에서 확인 → 취소
demo/ontology-app/        시연 영상: @멘션 → 대시보드(위젯·구성안·적용·테마) → 코드 앱(에이전트가 코드 작성·미리보기·고치기·파일·앱 탭)
demo/app-actions/        시연 영상: 골든 퀘스천·골든 커맨드 → 위젯 「액션」 버튼(고르기·정책·승인·실행·차트 갱신·취소) → 코드 앱의 act() 버튼
src/main/codeapps.js      코드 앱: 저장소·에이전트 턴(SSE)·읽기 전용 질의·/apps 정적 제공
resources/codeapp/        코드 앱 규칙(AGENTS.md)·시작 틀·런타임(og.js · og.css · vue.js · echarts.min.js)
src/main/platform-publish.js  Platform 으로 발행: 설정(토큰은 0600 파일)·올라갈 것·발행 API(/platform-publish/api), 발행 도구 실행
resources/platform-publish/   Platform 발행 도구 사본(ogp_* — SOURCE.md) + 앱이 부르는 진입점 studio_publish.py + Platform 에서 받아오기 studio_pull.py
patches/platform-publish/     발행 도구 사본에 얹는 변경 (0001 manifest studio 에 앱 버전, 0002 로그인 없이 토큰으로), scripts/fetch-platform-publish.sh 가 적용
build/icon.png            앱 아이콘 (npm run icon 으로 생성)
docs/                     스크린샷, e2e-result.json, measurements.json
```
