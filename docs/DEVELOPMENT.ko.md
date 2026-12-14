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

예외는 설치 단계(initdb, `CREATE DATABASE`, `CREATE EXTENSION`, 그래프·`_Entity` 루트 타입 생성, 예제 DB 적재)뿐이며,
ontology-studio 의 `scripts/ontological-entrypoint.sh` 가 컨테이너에서 하던 일과 같다 (`src/main/postgres.js`).
Studio 의 SQL 도구가 쓰는 **읽기 전용 원천 SQL** 도 Bolt 의 패브릭 문장이다 — `QUERY FABRIC SELECT …`(엔진 패치 `0010`, §5 「원천 SQL」).
예전에는 셸이 PostgreSQL 에 슈퍼유저로 붙어 로그인 롤을 만들어 실행했다(2026-11-15 까지의 유일한 예외, 이제 없음).

### 배포 구성 `DEPLOY_VARIANT` (5회차, 백엔드 패치 0016)
이 패키지는 **Ontological DB 구성**이다. 메인 프로세스가 Studio 백엔드와 MCP 에 `DEPLOY_VARIANT=ontological` 을 넘기고
(`src/main/services.js` `studioEnv`), `studio.env` 나 앱을 띄운 쉘의 환경변수로는 바꿀 수 없다(`test/deploy-variant.test.js`).
백엔드는 기동할 때 그래프 저장소의 실제 능력을 확인해 설정과 다르면 **기동을 멈추고** 이유를 낸다(`/api/system/capabilities` 에 능력 표).
Studio 백엔드를 앱 없이 **서버로 따로 배포**할 때는 값이 `ontological`(기본) · `neo4j-mindsdb`(Neo4j + MindsDB 구성 — 에이전트 도구와 MCP 다리가
`neo4j_graph_cypher`·`mindsdb_query_sql` 로 갈라진다, 패치 0015·0016) · `auto`(저장소를 보고 정함) 중 하나이고, 모르는 값은 시작 오류다.
데스크톱 앱은 늘 첫째 값만 쓴다.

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
  프롬프트에 Ontological 이 받는 Cypher 범위(함수 목록 — `head`·`last`·`tail` 포함, 목록 자르기 `xs[1..3]`, 노드마다 라벨,
  WHERE 의 라벨 술어 `WHERE n:Label` 도 됨 등)를 적어 둔다. 포털 자동완성(`lite-cypher.js`)과 코드 앱 규칙(`resources/codeapp/AGENTS.md`)도 같은 범위다.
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
- 브리지는 구조화된 요청 하나에서 문장 하나만 만든다(식별자 검사, 값은 파라미터). 임의 Cypher 는 받지 않는다. SQL 은 Studio 의
  SQL 도구가 보내는 `text2sql/direct-sql` 하나만 **읽기 전용**으로 받아 엔진의 `QUERY FABRIC` 문장으로 보낸다(§5 「원천 SQL」).
  MindsDB 문장(`POST /api/query`) 등 그 밖의 것은 여전히 501.
- 안전장치는 엔진 것이다: 가상 노드가 읽고 있는 데이터소스 해제, 관계가 잇고 있는 노드 삭제는 엔진이 거절하고, 화면은 그 메시지를 한국어 안내로 바꿔 원문과 함께 보인다.
- 원천 엔진: PostgreSQL · MySQL/MariaDB · Oracle · SQL Server(아래 「바깥 데이터베이스」). 연결 폼은 엔진마다 필요한 칸을 바꾼다
  (Oracle 은 서비스 이름·소유자 스키마). 데이터소스 이름은 엔진 규칙대로 영문 소문자·숫자·밑줄.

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
- 다시 재기(새 엔진): `bash scripts/test-connectors.sh` — 컨테이너 `lite-conn-*` 를 띄워 데이터를 넣고, runtime/pg 로 만든 임시 PostgreSQL(:27499,
  `.cache/connectors-test`)에서 `scripts/connectors/fabric-engines.sql`(엔진마다 CREATE DATASOURCE·SHOW·가상 노드·Cypher·원천 간 관계·REFRESH·DROP)을 돌린다.
  앱의 DB 는 건드리지 않는다. `--down` 은 컨테이너 삭제.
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

### 원천 암호 보관 · 관계 제안 · 답변 가능 판정 (NVIDIA Auto Ontology 벤치마킹, 2026-11-06)
NVIDIA Auto Ontology 와 비교해 가져온 세 가지. 계획·결정은 `docs/benchmark/plan.md`, 스펙은 `docs/specs/ontological-studio_*`.

- **원천 암호 보관** (`src/main/credentials.js`, 엔진 패치 `0005`, fdw 패치 `patches/fdw/`)
  - 데이터소스는 암호 대신 참조를 가진다: `PARAMETERS = {…, credentials: 'keychain:ds/erp'}` 또는 `'vault:<마운트>/<경로>#<필드>'`.
    엔진은 사용자 매핑에 사용자만 넣고, 커넥터는 `ontological.fabric_credentials_dir`(PostgreSQL 시작 인자) 아래 파일에서 암호를 읽는다 —
    PostgreSQL 은 `passfile`(서버 옵션, 매핑은 `password_required 'false'`), MySQL 은 `mysql_default_file`, SQL Server·Oracle 은
    이 패키지가 fdw 에 더한 `password_file`(매핑 옵션). 파일 이름은 `og_ds_<이름>.<pgpass|cnf|pw>`.
  - 보관자: 원천 암호와 앱의 비밀값(이전의 `secrets.json`)을 Electron safeStorage(macOS 키체인 · Windows DPAPI)로 암호화해
    `<userData>/credentials.json` 에 둔다. 시작할 때 `SHOW CREDENTIALS` 대로 `<userData>/run/creds/`(0700)에 파일(0600)을 쓰고 끝날 때 지운다.
    읽지 못한 참조는 파일을 남기지 않는다 — 그 데이터소스만 오류. Vault·OpenBao 는 studio.env 의 `VAULT_ADDR` + `VAULT_ROLE_ID`·`VAULT_SECRET_ID`
    (또는 `VAULT_TOKEN`, `VAULT_NAMESPACE`, `VAULT_AUTH_PATH`)로 KV v2 를 읽는다. Vault 본체는 BUSL 이라 싣지 않는다.
  - 예전 데이터소스(암호가 사용자 매핑에 있는 것)는 시작할 때 키체인으로 옮기고 `VACUUM FULL pg_user_mapping`. 옮기기 전 값은 WAL·백업에 남을 수
    있으니 원천 암호를 한 번 바꾸기를 권한다.
  - 문장: `ALTER DATASOURCE erp SET CREDENTIALS = {user: …, credentials: …}` (서버·외부 테이블 그대로 — 가상 노드 유지), `SHOW CREDENTIALS`
    (쓸 파일 목록, 비밀 없음), `SHOW DATASOURCES` 의 `credentials` 칸. 생성 문장의 매개변수는 SQL 글자가 아니라 `$1` 로 간다(실패 로그에 안 찍힘).
  - macOS: 서명이 바뀐 새 판이 처음 키체인 항목을 읽을 때 「허용」 창이 뜬다(애드혹 서명). 시험은 `ONTOLOGY_LITE_KEYCHAIN_NAME` 으로 따로 된 항목을 쓰고 지운다.
  - **참조만 받기** (6회차, 엔진 패치 `0014` 의 `ontological.fabric_inline_passwords`): 앱이 데이터소스를 만드는 길 — 데이터소스 탭(브리지의
    `CREATE DATASOURCE`·`ALTER DATASOURCE … SET CREDENTIALS`), 첫 실행 예제 시드(`fabric.cypher` 의 `credentials: $cred`), 예전 평문 데이터소스 옮기기
    (`credentialsAtStart`) — 는 모두 참조를 보낸다(Studio 백엔드의 데이터소스 API 는 읽기만, `studio.env` 는 데이터소스를 만들지 않음). 그래서 보관자가
    암호화할 수 있으면 PostgreSQL 을 `-c ontological.fabric_inline_passwords=refuse` 로 띄운다(`src/main/postgres.js` `inlinePasswordsFor`·`serverSettings`,
    Windows 는 `pg_ctl -o`). 포털의 Cypher 창이나 Bolt 클라이언트가 `password:` 를 직접 넣으면 아무것도 만들지 않고 SQLSTATE 42501(Bolt
    `Neo.ClientError.Security.Forbidden`)로 거절된다 — 참조를 넘기라는 말과 함께. 슈퍼유저만 바꿀 수 있고(`PGC_SUSET`), 이미 평문으로 있는 데이터소스는 그대로
    읽히며 시작할 때 옮긴다. 보관자가 암호화할 수 없는 PC(키체인 없음)에서만 `allow` — 예전처럼 평문으로 저장(경고) — 이고, 시작 로그
    「credentials: 데이터소스 암호 직접 넣기 …」와 `GET /fabric-bridge/fabric/credentials` 의 `inline_passwords` 가 이번 실행의 값을 말한다. 실행 중 키체인을
    잃어 브리지가 평문으로 보내야 할 때는 엔진에 보내지 않고 403 과 이유를 낸다. 시험: `node --test test/inline-passwords.test.js`(6 — 앱과 같은 argv 로
    띄운 버리는 PostgreSQL 에서 거절 · 참조로 만들기 · 평문 SET CREDENTIALS 거절 · 로그에 암호 없음), `scripts/e2e-credentials.js`(27, 실제 앱).
- **관계 제안** (엔진 패치 `0006`, `resources/relinfer/`, 데이터소스 탭 「관계 제안」)
  - 엔진은 재기만 한다: `SHOW COLUMN STATS FROM ds.t [SAMPLE n]`, `SHOW VALUE OVERLAP FROM ds.t(c) IN ds.u(d) [SAMPLE n]`.
  - 판단은 `relinfer.py`(표준 라이브러리만): 부모 유일 + 자식 값 80% 이상 + 이름 규칙(약어 포함), 상태·수량·날짜 열 제외, 값만의 근거는 신뢰도 0.6 상한,
    접합 테이블, 역할이 여럿인 FK. LLM(이 앱의 CLI 에이전트 한 턴)은 선택. 이 모듈의 집은 레거시 모더나이저의 robo-data-catalog
    (`relinfer/`, `POST /robo/schema/infer-relationships` — Robo Architect 도 이 길로 쓴다)이고, `resources/relinfer` 는 그 고정 커밋의
    복사본이다(아래 「relinfer 는 robo-data-catalog 에서 온다」).
  - 예제 erp·wms·crm 에서 9개를 찾는다(2026-11-15 실제 앱, 새 그래프) — 같은 이름 다섯, `wms.shipment.ref_po_no → erp.purchase_order.po_id`
    처럼 DB 도 이름도 다른 둘, 품목 코드 `code_values` 둘(`crm.sales_order.sku_code`·`wms.stock_daily.sku_code → erp.item.item_id`).
- **답변 가능 판정** (백엔드 패치 `patches/studio-backend/0005`, 시험 패치 `patches/studio-backend-tests/0005`)
  - MCP `ontology_check_answerable(question, mentions, schema_name)` — LLM 없이 상태 5가지(answerable · partially_answerable ·
    not_yet_answerable · needs_clarification · not_published), 골든 퀘스천 일치, 3단계 안의 관계 경로, 상수의 인스턴스 확인.
    질의 스킬 둘이 스키마를 읽은 뒤 먼저 부른다. 설정은 `ANSWERABILITY_*` 환경변수(선택).
  - 시험 패치는 빌드에 쓰지 않는다(빌드는 `tests/` 를 복사하지 않음) — 백엔드 단위 시험을 돌릴 사본에 얹는다.
- **용어집·인증·값 확인·Cypher behavior** (백엔드 패치 `0006`, 시험 패치 `0006` — NVIDIA auto-ontology 를 읽고 메운 것)
  - 동의어(`glossary_set`)와 인증(`glossary_certify`)은 `ontology_glossary` 표에 두고 발행할 때 레지스트리로 간다 —
    발행 전에는 판정에 안 쓰인다. REST `GET/PUT /api/schemas/{id}/glossary`, `PUT /api/schemas/{id}/certification`.
  - 판정의 값 확인: 같은 값 → 대소문자 → 설명에 적어 둔 값(`documented`) → 가까운 값(값 20개 이하) → 없는 값. 데이터에 없는
    이름은 골든 퀘스천 속 이름과 가까우면 되묻는다. `certified_only` 는 인자 또는 `ANSWERABILITY_CERTIFIED_ONLY`.
  - `behavior_create(..., cypher_template=…)` 와 MCP `ontology_run_behavior` — 예제 시드가 `Shipment.late_inbound_shipments`
    와 동의어·인증을 넣는다(`resources/sample/seed_ontology.py` 의 `seed_glossary`).
  - 패치를 고칠 때: 0001~0005 를 얹은 사본(a)과 0006 까지 얹은 사본(b)을 두고 b 를 고친 뒤 `diff -ruN a b` 로 다시 만든다
    (`tests` 는 따로). 새로 만든 패치를 a 의 복사본에 얹어 b 와 같은지 확인한다.
- **그래프 편집: 노드 자리 유지와 클래스의 행위** (프런트 패치 `patches/studio-frontend/0010`, 백엔드 패치·시험 패치 `0007`,
  스펙 `docs/specs/ontological-studio_graph-editing/`)
  - 그래프는 노드 자리를 보기·스키마 필터마다 기억한다(창의 localStorage `ontology-graph-positions:v1:<보기>:<필터>`,
    포트가 고정이라 앱을 다시 켜도 남는다). 데이터가 바뀌면 지우고 다시 그리지 않고 제자리에서 고친다(`syncCytoscape`) —
    새 노드만 이웃 곁 빈자리(`placeNewNodes`), 이름이 바뀐 노드는 옛 자리. 자동 배치는 기억이 없을 때와 배치 방식 선택·⟲ 「다시 배치」 때만.
  - 클래스 자세히 보기·편집에 「행위」: 스키마가 싣는 behavior + `GET /api/schema/classes/{c}/actions`. Cypher behavior 는 그 자리에서
    편집(`GET/PUT /api/schema/classes/{c}/behaviors/{n}` — 0007 이 PUT 에 `cypher_template`·`synonyms`, 템플릿을 주는 GET 을 더했다),
    SQL behavior·액션은 「정보」 탭 클래스 편집기를 그 탭·그 항목으로 연다(AppShell `openClassEditor`).
  - 패치를 고칠 때: 프런트는 Studio 원본 + `overlay/` + 0001~0009 를 얹은 사본(a)과 그 복사본(b)을 두고 b 의 `src` 를 고친 뒤
    `diff -ruN a/src b/src` 로 0010 을 다시 만든다(만든 패치를 a 의 복사본에 얹어 b 와 같은지 확인). 백엔드 0007 은 위 0006 과 같은 방식(사본 b→c).
- **의미 모델 주고받기** — 파일 메뉴 「의미 모델 내보내기/가져오기 (Ossie YAML)…」(`src/main/interchange.js`), 변환은
  `resources/interchange/ossie.py`(Studio 인터프리터로 실행, stdin/stdout JSON). 형식: `docs/interchange/ossie-format.md`.
- 시험: 엔진 15·16번(2026-11-15 7회차 통합 현재 엔진 회귀 31개(백업 왕복 포함) — `vendor/ontological/tests/run.sh`, 17~22번은 시간 제한·날짜·우산 라벨·toInteger·
  가상 노드 Cypher 빈칸·넓은 라벨, 23번은 `QUERY FABRIC`, 24·25번은 Neo4j 의미·Neo4j 5 문법(0012), 26번은 원천 목록의 종류·기본 키(0013), 27~29번은 그래프 안의 쓰기·
  `CALL { … }` 하위 질의와 함수·암호 직접 넣기 설정(0014), 30번은 타입 없는 관계 패턴(0015)), Bolt 시험 `tests/bolt-timeout`(15) · `bolt-cypher-gaps`(19) · `bolt-context`(9) ·
  `bolt-concurrency`(9, 지연·병렬 생성) · `bolt-fabric-query`(21, `QUERY FABRIC` — 원천 계정이 암호로 로그인해야 하므로 시험 서버의 pg_hba 가
  `og_fabric_pw` 에 scram 을 묻게 둔다, 엔진 회귀 15·23번과 같다) · `bolt-multibyte`(9, 0011 — 질의 첫머리의 여러 바이트 글자) · `bolt-params`(12, 0012 — 맵·날짜 파라미터·경로·`UNWIND … MERGE`) ·
  `bolt-subqueries`(19, 0014 — `CALL { … }`·쓰기 몸·`IN TRANSACTIONS` 거절·함수) · `bolt-untyped-virtual`(15, 0015 — 타입 없는 관계 패턴; neo4j 드라이버 5 이상이 있어야 해 앱 번들의 파이썬 `runtime/studio/python/bin/python3 -I` 로 돌린다) · `tests/fabric-mysql-catalog`(8, 0014 — MySQL 원천의 `kind`·`primary_key`; `OG_TEST_MYSQL_HOST`
  ·`_PORT`·`_USER`·`_PASSWORD`·`_DATABASE`, `OG_TEST_MYSQL_CONTAINER` 면 그 컨테이너에 표를 만든다 — 없으면 이유를 대고 0 으로 끝남, PostgreSQL 은
  `MARIADB_TLS_DISABLE_PEER_VERIFICATION=1` 로 띄운다), 게이트웨이
  Rust 단위 시험(`cd vendor/ontological/bolt && cargo test --release`, 21 — 툴체인은 `bash -c 'source scripts/env.sh; …'` 로, zsh 에서
  `source` 하면 `ROOT` 를 못 찾는다),
  `node --test test/*.test.js`(credentials · fabric-direct-sql · fabric-suggest · relinfer-vendored · bolt-env · deploy-variant · inline-passwords — 45개, Vault 1개는
  `OG_TEST_VAULT_ADDR` 없으면 건너뜀; fabric-direct-sql 의 DB 부분은 `QUERY FABRIC` 을 아는 엔진이 있어야 돈다 — `runtime/` 이 그 전 판이면
  이유를 대고 건너뛴다. 엔진 사본으로 돌리려면 `OG_TEST_PG_BIN=<사본>/pg/bin OG_TEST_BOLT=<사본>/bin/bolt-b`),
  `cd resources/relinfer && ../../runtime/studio/python/bin/python3 -m unittest test_relinfer`(110, relinfer 1.6.0), `node --test test/relinfer-vendored.test.js`(2, 복사본 = 고정한 robo-data-catalog 커밋), `test/relinfer-score.py`(개발용 픽스처 점수 — 2026-11-15 전체 맞은 비율 87.8% · 찾은 비율 85.3%),
  실행 중인 앱에 붙는 `python3 test/from-tables-sample.py`(19항목), `node scripts/e2e-tab-title.js --dev`(11항목), `bash scripts/test-vault.sh`(OpenBao 개발 서버),
  `runtime/studio/python/bin/python3 -I resources/interchange/test_ossie.py`(29),
  `node scripts/e2e-credentials.js --dev`(21항목), `node scripts/e2e-grounding.js --dev`(11항목), `node scripts/e2e-parity.js --dev`(10항목),
  `node scripts/e2e-graph-editing.js --dev [--en]`(18항목, 영어 모드 3항목 — 앱을 한 번 다시 켠다).
  4회차 통합(2026-11-15, `runtime/` 07:23 빌드)에서 다시 돌린 것: `e2e.js --dev` 통과 · grounding 11 · parity 10 · graph-editing 18 · 영어 3 ·
  tab-title 11 · steering claude-code 8 · codex 8 · deepagents 8(각본 모델) · 영어 9 · `i18n-check.js` 8화면 번역 못 한 글 0 · 남은 한글 0 ·
  `from-tables-sample.py` 19 — 모두 통과. 이번에 돌리지 않은 것: `e2e-credentials.js`, `test-vault.sh`, `test_ossie.py`, `eval-answerability.js`.
  결과는 `docs/benchmark/e2e/`. 판정 평가 세트: `node scripts/eval-answerability.js --dev --label <이름>`(37문항, `docs/benchmark/eval/`).
  백엔드 단위 시험은 Studio 원본(`backend/tests` 포함)에 백엔드 패치 0001~0018 과 시험 패치 0005~0018 을 번호 순서(같은 번호는 백엔드 →
  시험)로 얹은 사본에서 `PYTHONPATH=<cliagents>/src python -m pytest backend/tests` — 0014 부터 `PYTHONPATH` 는 고정 커밋의 cliagents
  (`$CLIAGENTS_SRC`, `git archive $CLIAGENTS_REV src` 로 꺼낸 것)여야 한다 — 원본 서브모듈의 cliagents 에는 `open_turn` 이 없다.
  2026-11-15(4회차 통합) **1,514 통과 · 실패 2 · 오류 10**(실패·오류는 원본에서부터 있던 것: `test_no_direct_graph_access`·
  `test_no_sqlite_dependency`, `test_distribution` 의 마켓플레이스 파일 없음 — 0013 까지 1,485, 0014 가 28, 4회차 통합의 `not_accepted` 시험 1).
  0015(구성 2 지키기, 2026-11-15) 뒤 **1,539 통과**(+25: `test_variant_guard.py` 11 · `test_time_travel_guard.py` 14), 실패·오류는 위와 같다.
  0016(배포 구성 설정·기동 때 능력 확인·엔진 글 나누기·MCP 분리, 2026-11-15) 뒤 **1,648 통과**(+109: `test_capabilities.py` 31 ·
  `test_variant_bridges.py` 21 · `test_variant_agent_session.py` 14 · `test_engine_text_guard.py` 30 · `test_reads_notation.py` 13,
  고친 시험 2: 지도 줄의 `reads:` 표기), 실패·오류는 위와 같다. 데스크톱 쪽 `node --test test/deploy-variant.test.js`(3).
  0017(5회차 — 답의 모양·두 클래스에 걸친 기간·값으로 확인한 측정값 메모·CLI 실행 파일 없음·질문의 언어, 2026-11-15) 뒤
  **1,709 통과**(+61: `test_answer_shape_hints.py` 24 · `test_measures_checked_by_values.py` 14 ·
  `test_answer_shape_and_cli_missing.py` 22 · `test_answer_choices.py` 1, 고친 시험 7: 측정값 메모가 값 확인 없이 식을 적지 않음),
  실패·오류는 위와 같다(사슬 0001~0017 을 오프셋·퍼즈 없이 얹은 사본에서).
  0018(6회차 — 답의 모양 확인을 첫 줄에서, 2026-11-15) 뒤 **1,730 통과**(+21: `test_answer_shape_first_line.py` 21), 실패·오류는 위와 같다
  (같은 12개, 사슬 0001~0018). 6회차의 픽스처 이름 바꾸기(아래 「시험 픽스처·예시 이름」) 전후로 1,709 · 2 · 10 그대로였다.
  작업 중 지시 E2E: `node scripts/e2e-steering.js --dev`(위 「작업 중 지시」).
- **패치는 오프셋·퍼즈 없이 얹힌다.** BSD `patch`(macOS)는 오프셋·퍼즈로 얹힌 파일 곁에 `*.orig` 를 남기는데, 그것이 런타임·`sources/` 로
  실려 갔다. `fetch-sources.sh`·`build-studio.sh`·`build-frontend.sh` 는 이제 이 패키지의 패치가 남긴 `*.orig`·`*.rej` 를 보면 멈춘다
  (`fetch-sources.sh` 가 얹는 다른 브랜치의 호환 수정 `9b88b3a` 는 오프셋으로 얹히므로 그 `*.orig` 만 지운다). 앞 번호 패치를 고치면 같은 파일을
  고치는 뒷 패치의 줄 번호가 밀리므로 그 패치들도 다시 만든다(줄 번호만 바뀐다 — 사본 a/b 를 차례로 쌓아 `diff -uN` 으로, 다시 얹어 같은지 확인).
- **시험 픽스처·예시 이름**: 시험과 코드 주석의 예시는 지어낸 이름(`tradeitems`·`siteprofiles`·`basecityid` 처럼)을 쓴다. 6회차에 널리 알려진 예제
  DB 의 표·열을 닮은 이름을 바꿨다 — `OrderLine`/`orderlines`/`orderlineid` → `OrderPart`/`orderparts`/`orderpartid`, `InvoiceLine` → `InvoicePart`,
  `sitecityid` → `homecityid`, `expecteddeliverydate` → `promiseddeliverydate`(질문도 "promised delivery date"), `workorderlines` → `workorderparts`
  (백엔드 패치 0010 주석, 시험 패치 0008 · 0010 · 0012 · 0017, 엔진 0014 의 MySQL 시험, 합성 주문·송장 원천). 줄 수를 바꾸지 않는 바꾸기라 사슬은
  그대로 오프셋·퍼즈 없이 얹히고 시험 결과도 같다. `tozoneid` 는 relinfer 시험(`resources/relinfer/test_relinfer.py`, robo-data-catalog 의 고정 커밋 복사본)에
  있어 여기서 고치지 않는다(robo-data-catalog 에서 바꾼 뒤 `sync-relinfer.sh`). 평가에 쓰는
  공개 예제 DB 의 표·열 이름을 픽스처·프롬프트·스킬에 넣지 않는다(`docs/design/nvidia-gap-closure.md` 「평가 분리」). 개발용 점수 픽스처
  `test/fixtures/relinfer-dev/`(Pagila·Chinook·Northwind·AdventureWorks·예제)는 평가 세트가 아니라 조율용이라 예외다.

### NVIDIA Auto Ontology 비교 뒤 메운 것 (2026-11-14 · 15, `docs/design/nvidia-gap-closure.md`)
- **관계 제안 정확도** (`resources/relinfer/`, 스펙 `docs/specs/ontological-studio_relationship-suggest/`): 이력·사본·뷰 표
  (`archive_of`·`view_of`, 다른 데이터소스의 1:1 사본은 `mirror`)와 감사 열(`audit_column`)은 관계의 끝에서 빼고, 붙여 쓴 이름은
  카탈로그 낱말로 잘라 읽고(`name_parts`), 1:1 확장 표는 부모로 고르지 않는다(`extension_of`). 측정 예산은 열마다 공평하게(기본 600).
  값이 비어 있는 자식 열이라도 이름이 부모 키를 강하게 가리키면 신뢰도 0.3 안팎의 **`unverified`** 로 따로 내놓는다 — 데이터소스 탭은
  「확인 못 한 후보」로 접어 두고 사람이 고른 것만 관계·초안에 넣는다. 표마다 `key_candidates` 는 비어 있을 수 있다(그 표는 가상 노드를
  못 만든다고 표 이름을 대어 알린다). 결과에 `timing`(catalog·stats·graphs·checks·llm·judging ms). 브리지는 `options` 를 그대로 넘기고
  모르는 키는 400(`SUGGEST_OPTIONS`). 개발용 픽스처 `test/fixtures/relinfer-dev/` 와 점수 스크립트 `test/relinfer-score.py`.
  relinfer 1.3.0: 이름 근거 없는 정수 측정값 열(이름에 측정 낱말이 있고 값이 퍼진 열)은 1, 2, 3… 으로 매긴 키에 "들어가는" 것만으로
  잇지 않는다(거절 사유 `value_only_serial` — 화면 「측정값 열 — 1, 2, 3… 으로 매긴 키에 우연히 들어감」). 재 봤지만 근거가 약한 것은
  `unverified` 에 `evidence.review`(`low_cardinality` — 값 종류가 적은 코드 열이 작은 참조 표에 모두 들어감, `tiny_table` — 행 3개
  이하 표의 값 하나)와, 다른 표에도 값이 다 들어가면 `evidence.alternatives`(`표.열` 목록)를 달고 신뢰도 0.2~0.25 로 나온다 — 데이터소스 탭은
  「확인 못 한 후보」 안에서 근거 칸에 「검토: …」와 「다른 후보 …」(앞 세 개 + 나머지 수)를 보이고 설명 한 줄을 더한다.
  relinfer 1.4.0(4회차): 값 종류가 적은 식별자 이름 열(흔히 역할 접두사 + 어느 표에도 없는 이름, `<역할><무엇>id`)의 값을 1, 2, 3… 으로
  매긴 작은 참조 표 **여럿**이 모두 담을 수 있으면, 값으로는 가를 수 없어 예전에는 아무 데도 내놓지 않았다 — 이제 재지 않고
  `unverified` 에 `evidence.review: "ambiguous_lookup"`(신뢰도 0.15)로 싣는다. 부모는 이름 조각이 가장 가까운 표, 나머지는
  `evidence.alternatives`(가까운 순, 열마다 5개까지 — 넘는 수는 `detail` 에), 한 번 실행에 20개까지(넘는 수는 `notes`). `relationships`
  에는 절대 들어가지 않는다. 개발용 5종에서 1건(chinook — 첫 부모가 선언 FK), `--mirror hard` 에서도 1건, 점수 그대로(87.8% · 85.3%).
  화면 문구 「검토: 1, 2, 3… 으로 매긴 작은 참조 표 여럿에 맞음(재지 않음)」.
  relinfer 1.6.0(5회차, robo-data-catalog `eaed1e8`): 그런 열을 1, 2, 3 … 이 아닌 키(틈 있는 수·코드)의 참조 표에 먼저 재어
  어느 것도 값을 다 담지 못하면 예전에는 `low_cardinality` 로 버렸다 — 값을 다 담을 수 있는 1, 2, 3 … 키의 참조 표는 재지도
  않은 채. 이제 그런 표가 하나 남으면 재어 다 담으면 `unverified`(`review: low_cardinality`), 여럿이면 재지 않고
  `ambiguous_lookup`(잰 표는 `detail` 에). `relationships` 에는 들어가지 않는다. 개발용 점수 그대로(87.8% · 85.3%, `--mirror hard`
  도), 시험 110개.
- **relinfer 는 robo-data-catalog 에서 온다** (2026-11-15): 관계 찾기는 Robo Architect 에도 따로 공급되므로 코드의 집은 레거시 모더나이저의
  robo-data-catalog `relinfer/` 다(브랜치 `feat/relationship-inference`). 코어 하나(`relinfer.py`)와 측정 어댑터 둘 — `fabric.py`(Bolt 위
  `SHOW COLUMN STATS`·`SHOW VALUE OVERLAP`, 예전 `suggest.py` 의 측정·판단을 그대로 옮긴 것)와 `sql.py`(같은 측정을 robo-data-fabric SQL 로,
  엔진이 없는 Robo Architect 용) — 이고, 카탈로그는 `POST /robo/schema/infer-relationships` 로 내놓는다. 이 앱의 `resources/relinfer` 는 그
  고정 커밋의 복사본이다: `__init__.py` · `relinfer.py` · `fabric.py` · `suggest.py`(fabric 어댑터의 명령 입구, 브리지가 실행) ·
  `test_relinfer.py` · `README.md`, 그리고 `UPSTREAM.json`(저장소·커밋·파일별 sha256). `sql.py` 와 `dev/`(점수 스크립트·픽스처)는 가져오지 않는다.
  - 바꾸는 법: robo-data-catalog 에서 고치고 그쪽 시험(`cd relinfer && python3 -m unittest`, `python3 relinfer/dev/score.py`)을 돌려 커밋한 뒤,
    여기서 `bash scripts/sync-relinfer.sh <커밋>`(= `npm run sync:relinfer -- <커밋>`) → 이 앱의 시험. 여기서 직접 고치지 않는다.
  - 어긋남 막기: `scripts/check-relinfer.js` 가 복사본을 `UPSTREAM.json` 의 해시와, 카탈로그 체크아웃(`RELINFER_SRC`, 기본
    `/Users/uengine/ontologic/robo-data-catalog`)이 있으면 그 커밋의 파일과 바이트 단위로 대조하고, 목록에 없는 `.py` 가 있어도 실패한다.
    `node --test test/relinfer-vendored.test.js`, `scripts/build-all.sh`, `scripts/win/build-windows.sh`(체크아웃 없음 — 해시만),
    `npm run pack`·`npm run dist` 가 이것을 돌린다. `RELINFER_REQUIRE_SOURCE=1` 이면 체크아웃이 없을 때도 실패한다.
  - `test/relinfer-score.py` · `test/fixtures/relinfer-dev/` 는 이 복사본을 채점하는 사본이다. 기준판은 robo-data-catalog `relinfer/dev/`
    (같은 수: 143/139/122, 87.8% · 85.3%, `--mirror hard` 도 같음).
- **표 → 클래스 한 번에·초안** (백엔드 패치 `0008`, `0010`): `POST /api/schemas/{id}/classes/from-tables` 와 구축 MCP `classes_from_tables`
  (하위 타입 선언 → 가상 노드 → 클래스 정의 → 가상 관계 → 발행, 멱등), 데이터소스 탭 「온톨로지 초안 만들기」(`POST /api/schemas/draft`,
  계획을 먼저 보이고 확인 뒤 만듦, 검토 대기·미인증). 클래스 이름은 낱말 경계대로(`purchase_order` → `PurchaseOrder`), 띄어 쓴 이름·단복수·
  원래 표 이름이 동의어로, 「po line — 자동 초안(…)」 같은 설명이 붙는다(`ontology/naming.py`, LLM 없음).
  계획의 「뺀 관계」에는 사람이 고르지 않은 제안이 `not_accepted`(「고르지 않은 제안」, 세부는 신뢰도)로 실린다 — 예전에는 사유 코드만 있고
  나오지 않았다(0008, 시험 `test_draft_lists_the_suggestions_nobody_chose`). 「만들기」 뒤에는 화면이 계획을 다시 세우지 않고 확인한 계획을
  「적용 완료」로 두고 줄마다 결과(만듦·고침·이미 있음·실패)를 보인다 — 예전에는 곧바로 다시 세운 계획이 「클래스 0개 · 관계 0개 / 이미 있음」
  으로 보였다(`FabricDataSourcePanel.vue`, 응답이 `nothing` 이면 다시 세운다). 거른 후보·뺀 표 같은 이유 표의 첫 칸은 최소 16em
  (긴 세부에 눌려 글자가 세로로 쌓이던 것 — 1280×720 에서 확인).
  **자동 낱말 `auto_vocabulary`**(0013 — REST 본문·MCP `classes_from_tables` 인자): 동의어를 준 항목(표·속성)은 늘 준 그대로(자동 낱말을
  섞지 않는다). 주지 않으면 요청에 동의어가 하나도 없을 때만 참 — 사람이 검토한 낱말을 함께 보낸 요청의 다른 항목에는 자동 동의어를 붙이지
  않는다. `true`·`false` 로 정할 수 있고, 초안 만들기는 `true` 로 부른다. 결과에 `auto_vocabulary` 가 실린다.
  **측정값 메모**(0013): 새 클래스의 자동 설명(초안이 준 것, 또는 from-tables 가 쓴 것)에, 그 표에 금액·수량 열이 여럿이면
  「측정값(lineamount, linetotal, taxamount, quantity, unitprice): quantity × unitprice → lineamount(세전으로 보임); linetotal ≈ lineamount +
  taxamount(세후로 보임) · 이름으로 본 관계 — 값으로 확인하지 않음」처럼 열과 이름으로 드러나는 관계를 붙인다(`naming.measures_note`,
  결정적, 영어 모드는 영어). 사람이 쓴 설명에는 붙이지 않는다. 답변 경로의 `focus` 가 이것을 `measures` 로 싣는다.
- **답변 경로** (백엔드 패치 `0010`): `ontology_graph_schema` 기본은 요약형(클래스 40개에서도 2만 자 이하, 예제 3,282자), 상세는 클래스 지정.
  답변 관문이 「개념 없음」이어도 이름·열로 찾을 수 있으면 조회한다.
- **답변 경로 한 번에** (백엔드 패치 `0012`, 프런트 `0012`): `ontology_graph_schema(question, mentions)` 한 번이 판정(`answerability` —
  `ontology_check_answerable` 과 같은 것, 참/거짓 상태 속성 `state_properties`·기간의 날짜 쌍 `durations`·단계가 다른 같은 측정값
  `measure_choices`·조회 후보) + 판정이 가리키는 클래스의 열 설명·값·behavior(`focus`) + 요약 지도를 준다. 지도 줄이 SQL 표 이름(`sql`)과
  열 전부(props·state·dates, `속성=열`)·늘 걸리는 조건(`where:`)을 실어서 단순 집계는 **도구 두 번**(지도+판정 → SQL 또는 Cypher)으로 끝난다
  (스킬 `ontologic-agentic-rag` 의 「순서」·호출 예산). SQL 도구의 표 허용은 문장을 낱말로 읽어 판단하고(`ontology/sql_refs.py`), 실패하면
  `fix`(가까운 열·표, 형 변환)와 `columns` 를 돌려준다. 초안 이름 자르기·비슷한 말에 쓰는 일반 업무 낱말 목록 `ontology/common_words.py`
  (낱말 약 1,300개 — 명사·형용사·동사·약어·불규칙 과거분사·기능어·합성어 — 와 비슷한 말 묶음 47개, 관련 말 21개, 모두 일반 지식).
  Cypher 도구 설명이 이 엔진의 방언을 알린다(날짜 차이는 `date(b) - date(a)` 일수, `duration.*` 없음, 관계 없는 행은 같은 질의의
  `OPTIONAL MATCH` 로 함께 세기). 답에 인용하는 데이터 값은 저장된 그대로(번역하지 않음).
  답하는 모드(`answer`·`answer_nods`·`act`)에서 에이전트가 **도구를 부르기 전에 쓴 글은 작업 메모**다 — SSE `status` 로 가고, 질의 화면은
  진행 중에만 답 위의 한 줄(`data-testid="agent-status-line"`, 기울임)로 보인다. 답은 에이전트의 마지막 메시지 하나(`done.text`)다.
  예전에는 "Both are materialized; Cypher aggregation in graph." 같은 메모가 답 앞에 붙었다.
  실측(2026-11-15, 예제 온톨로지, Claude Code, 질문 12개 · 한국어 8 · 영어 4): 도구 호출 중앙값 2회(1~3), 질문당 중앙값 12.6~12.8 s
  (한국어) · 11.8 s(영어 모드), `ontology_get_datasource_schema`·`ontology_check_answerable`·파일 읽기 0회, 답 앞에 붙은 메모 0건. 같은 세 질문이
  이전 판에서 4~5회 · 12.9~17.6 s, 이번 판 2회 · 11.3~13.4 s. 시험 스크립트·결과는 통합 검증 폴더(`/Users/uengine/worktrees/gap-r3-verify/verify/`).
- **답하는 턴을 가볍게 · 고르는 단서 4회차** (백엔드 패치 `0013`, 시험 패치 `0013`, `docs/design/nvidia-gap-closure.md` 「4회차」)
  - 답하는 모드(`answer`·`answer_nods`·`act`)의 Claude Code 턴만(`cliagents_backend.answer_turn_options`): `--tools Read`(내장 도구는
    Read 하나 — 기본 30여 개가 요청마다 약 4.4만 토큰이었다), `ENABLE_TOOL_SEARCH=false`(도구가 많아 Studio MCP 도구가 미뤄져 첫 요청이
    `ToolSearch` 왕복이었다 — 첫 도구 3.7 s → 2.1 s), `--effort low`, `--exclude-dynamic-system-prompt-sections`. 옵션은 그 CLI 의
    `--help` 에 있는 것만 넘긴다(옛 판은 모르는 옵션이면 턴 전체를 거절). 환경 블록은 작업 폴더 기준 상대 경로라 시스템 프롬프트가
    대화마다 같다(프롬프트 캐시를 대화 사이에 그대로 읽음). 되돌리기: studio.env `AGENT_CLI_ANSWER_TOOLS=default`,
    `AGENT_CLI_ANSWER_EFFORT=`(비움) 또는 `medium`, `AGENT_CLI_ANSWER_TOOL_SEARCH=`(비움). 구축 모드는 그대로.
  - 스킬 `ontologic-agentic-rag` 1.4.0 「답의 모양」: 첫 줄이 답, 근거 한 줄(읽은 방식 포함), 여러 행이면 짧은 표, 질의문은 달라고 할 때만.
    답이 600~900자 → 350~400자, 답 쓰기 6.6 s → 4.4 s.
  - `ontology_graph_schema(question, mentions)`: 판정이 `answerable` 이고 지도가 6천 자를 넘으면 판정이 가리키는 클래스(경로·덮인 말·
    상태·측정값·기간 쌍, 10개까지)의 줄과 그 클래스에 닿는 관계만 싣고 나머지는 `other_classes` 에 이름만(`trimmed` 에 안내). 클래스 43개
    (예제 7 + 합성 주문 6 + 합성 설비 30)에서 지도만 19,555자 → 한 번에 받는 응답 2.8~6.2k 자. 판정이 그 밖이면 지도 전체.
  - 판정의 단서: `durations` 는 사건 말을 원형으로(payment·paid, shipment·shipped, delivery·delivered) 맞추고, 한정어(expected·requested·
    promised·due …)가 붙은 날짜는 질문이 그 말을 쓸 때만, 기록 시각은 빼고, 질문이 말하는 클래스 → 관계 한 번 건넌 이웃 순, 사건 말이 셋
    이상이면 주어 낱말(“orders”)을 빼고, 「늦었나」는 예정 → 실제, 순서는 질문에 나온 대로(`suggested_pair`, 행에 `qualifier`·`related_class`).
    `measure_choices` 는 말 안의 단계 말(“invoiced quantity”)을 남기고, 단계 말이 없으면 `answer_each: true` — 스킬: 단계마다 나란히.
    금액 정의가 여럿이면(초안의 측정값 메모 → `focus.measures`) 온톨로지가 정의하지 않은 한 각 정의의 값을 같은 무게로 나란히.
  - 실측(2026-11-15, 내 사본 앱 · 빈 포트, Claude Code 2.1.325 · 모델은 기본값 그대로, 질문마다 새 대화, 3회씩): 예제 15문항 중앙값
    전 13.4 s → 후 8.5 s(첫 도구 3.9 → 2.2 s, 도구 사이 2.4 → 1.9 s, 답 쓰기 6.6 → 4.4 s, 맞음 45/45 → 45/45). 합성 주문·송장 초안(7문항, 금액 정의·기간·단계) 13.7 → 8.1 s, 맞음 18/21 → 20/21(전: 세금 포함 금액만 결론 1 · 송장 단계만 결론 2, 후: 단계 둘을 표로만 나란히 쓰고 첫 줄은 제목인 1). 합성 설비 30표 초안(6문항) 13.5 → 8.2 s, 18/18 → 18/18. 같은 질문의 Claude Code 요청: 전 4번(첫 요청은 `ToolSearch`)·요청마다 입력 약 4.4만 토큰·대화마다 약 1.95만 토큰을 캐시에 새로 씀, 후 3번·약 2.5만 토큰·새로 쓰는 것 약 0.7천 토큰.
    도구 호출 평균 1.9~2.05회. 시험 스크립트·결과 `/Users/uengine/worktrees/gap-r4-tune/run/`(turns.js · aggregate.js · turns-*.json).
  - 4회차 통합 실측(2026-11-15, 이 저장소의 `runtime/` 07:23 빌드 — 엔진 0011 · 백엔드 0014 · SPA 0014, 개발 실행 · 새 데이터 폴더 · 한국어 모드,
    Claude Code 2.1.325 · 모델 기본값, 질문마다 새 대화, 예제 15문항(한국어 11 · 영어 4) × 3회 = 45턴): **맞음 45/45**, 질문당 중앙값 **8.6 s**
    (한국어 8.5 · 영어 8.65, 최대 10.7), 첫 도구 호출 2.5 s, 도구 사이 1.9 s, 답 쓰기 3.8 s, 도구 호출 중앙값 2회(평균 1.87 — 지도+판정
    `ontology_graph_schema` 45 · `ontology_graph_cypher` 39, SQL·데이터소스 스키마·판정 단독·파일 읽기 0, 답할 수 없는 질문 둘은 1회), 답 중앙값
    364자, 작업 메모 47개가 모두 진행 줄로만 가고 답에 붙은 것 0. 맞음의 기준값은 `resources/sample/sample.sql` 을 따로 띄운 PostgreSQL 에 넣어 SQL 로
    다시 계산해 대조했다(15문항의 기대값 모두 일치). 3회차 통합(12.8 s · 2회)·4회차 조율 사본(8.5 s)과 견주면 조율 결과가 통합 빌드에서도 그대로다.
    스크립트·결과 `/Users/uengine/worktrees/gap-r4-verify/run/`(turns.js · summarize.js · turns-r4int.json), 기대값 `expected.sql`·`expected.txt`.
- **답의 모양 · 두 클래스에 걸친 기간 · 값으로 확인한 측정값 · 질문의 언어 5회차** (백엔드 패치 `0017`, 시험 패치 `0017`,
  `docs/design/nvidia-gap-closure.md` 「5회차」)
  - 판정(`check_answerable`)이 `answer_shape`(`lines` · `required`: 단계마다 `each_stage`, 두 순위 기준 `both_bases`, 날짜 쌍
    `date_pair`)를 싣는다. 답하는 턴이 끝나면 `cliagents_backend` 가 그 턴의 판정 도구 결과에서 요구를 모아 마지막 답을 보고, 빠졌으면
    같은 대화를 이어 **한 번만** 고쳐 쓰게 한다(`agent_session/answer_shape.py`, 진행 줄 「답 확인: …」, 끄기 `AGENT_ANSWER_SHAPE_CHECK=0`).
  - **첫 줄에서 확인**(6회차, 백엔드 패치 `0018`, 시험 패치 `0018` 21개): 5회차 확인은 답 전체에서 찾아, 머리말 한 문장 뒤 둘째 줄에 두 기준을 둔 답도 통과시켰다
    (5회차 통합 실측의 31/33 — 엄격한 판정기가 틀렸다고 본 둘). 이제 단계마다(`each_stage`)·두 순위 기준(`both_bases`)은 답의 첫 줄(`answer_shape.first_line` — 글자나
    숫자가 있는 첫 줄, `---`·코드 울타리·표의 `|---|` 는 건너뜀)에서 본다. 답에는 있지만 첫 줄에 없으면 빠진 것의 `where: "first_line"` 과 함께 「첫 줄로 옮기기 · 그 앞에
    제목·머리말·도입 문장을 두지 않는다」로 고쳐 쓰게 한다. 날짜 쌍은 근거 줄이라 어느 줄이든 된다. 판정의 `answer_shape.rule` 과 스킬(`ontologic-agentic-rag` 1.5.1,
    `ontology-answer` 1.1.1)도 첫 줄 앞에 머리말을 두지 말라고 말한다. 스펙 `docs/specs/ontological-studio_answer-path` 「답의 모양 확인」.
  - 기간: 같은 클래스이거나 관계로 이어진 날짜 **쌍**을 질문의 사건 말로 매긴다(이웃 클래스 전부, 덮인 클래스가 없으면 그 온톨로지 전부,
    「늦었나」는 예정 → 실제, 한정어뿐인 `dueon` 도). 다른 클래스면 `pair_join`(지도 관계 줄 그대로 `on x = y`)·`evidence`.
    순위 말(biggest·top·가장 큰 …)에 기준 말이 없으면 `ranking`. 단서는 질문이 가리키는 온톨로지(스키마) 안에서만 찾는다.
  - 측정값 메모: `from_tables` 가 새 클래스의 표를 `QUERY FABRIC`(구성 2 는 원천 SQL 도구 경로)으로 200행 · 5 s 까지 읽어 식을 재고
    맞는 식만 「값으로 확인 n/n행」으로 적는다(`naming.measures_note(sample=…)`). 지도 줄에 `measures:` 칸, 4회차 판 메모는 식을 빼고 보인다.
  - CLI 실행 파일이 없으면(자동 업데이트) `AGENT_CLI_MISSING_WAIT_SECONDS`(기본 20)까지 기다려 한 번 더, 그래도 없으면 오류
    `agent_cli_missing` 과 `done.status: failed`(「실패」). 질문의 언어가 화면 언어와 다르면 시스템 프롬프트 끝에 「답 언어」 단락.
  - 실측(합성 주문·출고·송장 11문항 × 3): 맞음 23/33 → 33/33, 영어 질문에 영어 답 2/24 → 24/24, 중앙값 9.9 → 8.2 s; 예제 15문항 × 3:
    45/45 → 45/45, 8.2 → 7.8 s(부하가 더 높은 때). 스크립트·결과 `/Users/uengine/worktrees/gap-r5-tune/run/`.
- **5회차 통합 검증** (2026-11-15, 이 저장소의 `runtime/` 16:2x 빌드 — 엔진 0013 · 백엔드 0017 · SPA 0014 · relinfer 1.6.0, `sources/` 는
  `snapshot-sources.sh` 로 다시 만듦). 사슬은 오프셋·퍼즈 없이 얹히고(9b88b3a 호환 수정만 알려진 오프셋) `.orig`·`.rej` 없음.
  - 시험 개수(모두 통과, 실패 0): `node --test test/*.test.js` **39**(38 통과 · 1 건너뜀 = Vault) · relinfer 단위 **110** · `relinfer-score.py` 143/139/122 =
    **87.8% · 85.3%**(`--mirror hard` 도 같음) · 엔진 회귀 **27**(백업 왕복 포함) · Bolt `bolt-timeout` **15** · `cypher-gaps` **19** · `context` **9** ·
    `concurrency` **9** · `fabric-query` **21** · `multibyte` **9** · `params` **12** · Rust `cargo test --release` **21** · 백엔드 단위 **1,709 통과 · 실패 2 · 오류 10**
    (실패·오류는 이전과 같은 원본부터 있던 것 12개, 새 실패 0) · `from-tables-sample.py` **19/19** · e2e: `e2e.js` 통과 · grounding **11** · parity **10** ·
    graph-editing **18** · 영어 **3** · tab-title **11** · steering claude-code **8** · codex **8** · deepagents **8**(각본 모델) · 영어 **9** ·
    `i18n-check.js` 8화면 번역 못 한 글 0 · 남은 한글 0. 이번에 돌리지 않은 것: `e2e-credentials.js` · `test-vault.sh` · `test_ossie.py` · `eval-answerability.js`.
  - 0012 의 `id` 변화는 실제 앱에서 문제 없음(위 e2e 와 from-tables 가 모두 통과, 코드에 `n.id` 를 식별자로 읽는 곳 없음). 그래프 비우기(`POST /api/neo4j/clear-all` →
    `MATCH (n) DETACH DELETE n`)는 이제 `ontology` 그래프만 비운다: `sample` 그래프에 심은 저장 노드 2개와 가상 노드(Supplier 5 · Shipment 8)는 그대로, `ontology` 그래프에
    심은 같은 라벨의 노드 2개는 지워졌다.
  - 측정값 메모의 값 확인(`QUERY FABRIC`)은 백엔드의 Bolt 사용자가 PostgreSQL 슈퍼유저(`og`)라 허용된다 — 합성 주문·송장 원천 초안에서 「값으로 확인 11/11행」·「짐작한 식은
    값과 맞지 않음(0/11행)」이 나왔다. `og_source_reader` 멤버 부여 같은 추가 조치는 필요 없었다(슈퍼유저가 아닌 사용자로 백엔드를 띄우면 `GRANT og_source_reader TO …` 가 필요 — 엔진 문서).
  - 답하는 턴 실측(Claude Code 2.1.325 · 모델 기본값, 새 데이터 폴더·`runtime/`, 질문마다 새 대화, 기대값은 원천 SQL): 예제 15문항 × 3 = 45턴 **45/45**, 영어 질문에 영어 답 12/12,
    중앙값 **10.9 s**(첫 도구 3.4 · 도구 사이 2.7 · 답 쓰기 4.6 s), 도구 호출 평균 1.87회, 답 고쳐 쓰기 0 — **1분 부하 중앙값 21.6(최대 30.2)**. 합성 주문·출고·송장 11문항 × 3 = 33턴 **31/33**
    (엄격한 판정기가 「첫 줄에 두 기준」을 요구하는데 둘은 첫 줄에 머리말이 하나 붙은 답 — 값·두 기준은 모두 맞음), 영어 답 24/24, 기간 쌍·조인을 답에 밝힘 12/12, 중앙값 **13.2 s**(3.9 · 3.7 · 5.1 s),
    도구 호출 평균 2.0, 답 고쳐 쓰기 0, 부하 중앙값 29.4(최대 45.2). 부하가 가라앉은 뒤 한 번씩 더(예제 15 · 합성 11): 15/15 · **12.8 s** · 부하 15.5 / 10/11 · **13.2 s** · 부하 10.3(같은 머리말 유형 1).
    조율 사본의 45/45 · 7.8 s · 33/33 · 8.2 s 만큼 빠르지 않았다 — 도구 실행은 0.1~0.2 s 그대로이고 모델이 생각하는 구간(첫 도구 · 도구 사이 · 답 쓰기)이 1.5~2배라, 같은 기계의 부하 · 모델 서비스 지연이
    원인으로 보이나 이번에 가려내지는 못했다(조율 사본과 같은 코드). 스크립트·결과 `/Users/uengine/worktrees/gap-r5-verify/run/`(turns.js · aggregate.js · turns-r5int*.json).
- **6회차 통합 검증** (2026-11-15, 이 저장소의 `runtime/` 18:12 빌드 — 엔진 0014 · 백엔드 0018 · SPA 0014 · relinfer 1.6.0(`eaed1e8`), `sources/` 는
  `snapshot-sources.sh` 로 다시 만듦). 사슬은 오프셋·퍼즈 없이 얹히고(9b88b3a 호환 수정만 알려진 오프셋) `.orig`·`.rej` 없음. 빌드 64 s(엔진은 증분 컴파일 43 s),
  번들의 `.pyc`(unchecked-hash) 141개가 모두 패치를 얹은 원본과 같은 해시. 바뀐 것: 엔진 패치 0014(위 「엔진 0014」), 백엔드 패치 0018 + 시험 0018(위 「답의 모양」),
  데스크톱 — PostgreSQL 을 `ontological.fabric_inline_passwords=refuse` 로(위 「원천 암호 보관」의 「참조만 받기」, `src/main/postgres.js`·`index.js`·`fabric-bridge.js`,
  `test/inline-passwords.test.js`, `scripts/e2e-credentials.js`), 시험 픽스처 이름(위 「시험 픽스처·예시 이름」).
  - 시험 개수(모두 통과, 새 실패 0 — 「새」는 이번에 더한 시험): `node --test test/*.test.js` **45**(44 통과 · 1 건너뜀 = Vault; 새 `inline-passwords` 6, DB 부분 포함) ·
    relinfer 단위 **110** · `relinfer-score.py` 143/139/122 = **87.8% · 85.3%**(`--mirror hard` 도 같음) · 엔진 회귀 **30**(새 27·28·29번, 백업 왕복 포함) · Bolt `bolt-timeout` **15** ·
    `cypher-gaps` **19** · `context` **9** · `concurrency` **9** · `fabric-query` **21** · `multibyte` **9** · `params` **12** · 새 `bolt-subqueries` **19** · 새 `fabric-mysql-catalog` **8**
    (버리는 MySQL 8.0 컨테이너, 끝나고 지움) · 백엔드 단위 **1,730 통과 · 실패 2 · 오류 10**(새 21, 실패·오류는 원본부터 있던 같은 12개) · `from-tables-sample.py` **19/19** ·
    e2e: `e2e.js` 통과 · `e2e-credentials.js` **27**(새 6 — 이번에는 돌림) · grounding **11** · parity **10** · graph-editing **18** · 영어 **3** · tab-title **11** ·
    steering claude-code **8** · codex **8** · deepagents **8**(각본 모델) · 영어 **9** · `i18n-check.js` 8화면 번역 못 한 글 0 · 남은 한글 0 · Rust `cargo test --release` **21**(게이트웨이는 0014 가
    바꾸지 않음). 이번에 돌리지 않은 것: `test-vault.sh`, `test_ossie.py`, `eval-answerability.js`. 1분 부하는 시험 내내 12~36.
  - 실제 앱에서 참조만 받기: 시작 로그 「credentials: 데이터소스 암호 직접 넣기 거절(참조만) (ontological.fabric_inline_passwords=refuse)」, 예제 셋과 데이터소스 탭으로
    연결한 합성 원천이 모두 `keychain:ds/<이름>`, Bolt 로 보낸 `password:` 의 CREATE·SET CREDENTIALS 는 `Neo.ClientError.Security.Forbidden`(SQL 로는 42501)으로 거절되고
    아무것도 생기지 않음, PostgreSQL 로그에 암호 없음(e2e-credentials).
  - 답하는 턴 실측(Claude Code 2.1.325 · 모델 기본값, 내 앱 인스턴스 — 새 데이터 폴더 `gap-r6-verify/ud-turns` · 빈 포트 2971x, 질문마다 새 대화, 기대값은 원천 SQL).
    합성 원천은 5회차와 같은 행을 이름만 바꿔(`orderparts`·`invoiceparts`·`promiseddeliverydate`) 데이터소스 탭 브리지로 참조(`keychain:ds/trade`) 연결 → 관계 제안 8 →
    초안(클래스 8 · 관계 8, `OrderPart` 「… 값으로 확인 11/11행」 · `InvoicePart` 「… 8/8행」 — 5회차와 같음), T6 은 "promised delivery date" 로 묻는다.

    | | 예제 15문항 × 3 | 합성 11문항 × 3 |
    |---|---|---|
    | 맞음 · 영어 질문에 영어 답 | **45/45** · 12/12 | **33/33** · 24/24 (기간 쌍·조인을 답에 밝힘 12/12) |
    | 질문당 중앙값(최대) | **10.2 s**(14.7) | **11.1 s**(13.5) |
    | 첫 도구 · 도구 사이 · 답 쓰기 · 도구 실행 | 3.0 · 2.8 · 4.3 · 0.1 s | 2.9 · 3.2 · 4.6 · 0.1 s |
    | 도구 호출 평균 · 답 중앙값 | 1.87 · 402자 | 2.0 · 646자 |
    | 답 고쳐 쓰기(answer_shape 확인, 첫 줄) | 0 | 0 |
    | 1분 부하 중앙값(최대) | 17.8 (25.7) | 9.9 (18.3) |

    5회차 통합(같은 판정기, 이름을 바꾸기 전의 같은 합성 원천): 예제 45/45 · 10.9 s(부하 21.6), 합성 31/33 · 13.2 s(부하 29.4) — 틀린 둘은 첫 줄 앞 머리말이었다. 이번에는
    두 기준·두 단계 문항(T1~T5) 15턴 모두 첫 줄에 기준·단계를 실었고(머리말 없이 굵은 첫 줄; T2#1 은 같은 줄 안에 한 문장을 앞세움 — 첫 줄 확인은 통과), 고쳐 쓰기가 한 번도
    필요 없었다 — 스킬의 「첫 줄 앞에 머리말 없음」 문장과 첫 줄 확인 중 어느 쪽 덕인지는 이 실측으로 가를 수 없다(확인은 단위 시험 21개로만 보였다). 조율 사본(5회차 7.8 · 8.2 s)
    보다 여전히 느린 것은 모델이 생각하는 구간이다(도구 실행 0.1 s). 스크립트·결과 `/Users/uengine/worktrees/gap-r6-verify/run/`(turns.js · trade-questions.js · trade.sql ·
    aggregate.js · turns-r6int-*.json · go.load), 로그 `gap-r6-verify/logs/`.
- **순위 기준의 범위 · 동의어로 덮인 단계 · 하위 질의 LIMIT · 측정값 확인의 표본 7회차** (백엔드 패치 `0019`, 시험 패치 `0019`, 엔진 `0015`,
  `docs/design/nvidia-gap-closure.md` 「7회차」 — 6회차 평가의 일반 유형만 받아 개발용·합성 데이터에서 조율, 속도 일은 사용자 지시로 이번에 하지 않음)
  - 판정의 `ranking`: 두 기준(`ambiguous: true` · `answer_shape.both_bases`)은 금액 열과 수량 열을 **한 클래스가 함께** 가질 때만(질문의 클래스 → 관계 한 번 →
    두 번, 측정값이 처음 나오는 거리). 기간 말 + 순위 말(「highest lead time」, 「지연이 가장 긴」)은 `basis: "duration"`·`aggregate: "average"`(주체마다 평균, 밝힘),
    「the most customers」·이름 댄 측정값(「largest by floor area」)은 단서 없음, 금액만·수량만이면 `basis: "amount"`·`"quantity"` 하나. `ranking.classes`(측정값까지 건너는
    클래스)가 focus 와 줄인 지도에 들어간다(관계 두 번 건넌 측정값 클래스가 지도에서 빠져 지도를 한 번 더 묻던 것). 두 기준은 **각각 전체 행에서** — 판정 줄·스킬
    (`ontologic-agentic-rag` 1.6.0, `ontology-answer` 1.1.2), 답 확인이 「not looked up」·「among the top N」·「조회하지 않음」·「상위 N 안에서」를 보면 `where: "all_rows"` 로 한 번 고쳐 쓰게.
  - `measure_choices`: 측정값 말의 첫 일치가 클래스여도, 말 전체가 어디에도 안 닿아도(「units invoiced」 — 안의 측정값 낱말로 다시, 역할이 맞는 속성만), 한 단계만
    동의어로 점수가 높아도(같은 이름 측정값의 다른 단계 클래스를 후보로) 단계 선택을 낸다. 단계 말은 질문 낱말의 굴절형·흔한 비슷한 말(billed → bill ↔ invoice), 다른 말이
    덮은 클래스(그 단계이거나 관계 한 번으로 닿는 단계가 하나뿐 — 덮은 방식 무관), 한 단계의 동의어로 덮인 측정값 말에서 — `stage_via`.
  - SQL 도구(`datasource_exec.cap_rows`): 하위 질의·CTE 안의 `LIMIT` 은 그대로, 맨 바깥에 상한. 바깥 끝 `LIMIT n` → `min(n, 상한)`, 그 밖의 바깥 `LIMIT`·`OFFSET`·`FETCH` 는
    감싸서 상한. behavior 템플릿은 바깥 LIMIT 만 거절. 도구 설명·스킬 참조 글도 그렇게.
  - 측정값 메모: 표본은 금액 열 중 하나라도 값이 있는 행만(열 이름은 따옴표로), 통화 글(`money` 의 「$20.00」, 「(12.00)」)을 수로, 읽은 행에 쓸 값이 없으면 「값으로 확인하지
    못함 — N행을 읽었지만 …」(예전 「맞는 것이 없음(0행 읽음)」), 60 % 이상에서 맞는 식은 몫과 나머지 행의 종류(「값으로 확인 73/100행(73 % · 나머지 27행은
    netamount·taxamount 가 모두 0 — 다른 종류의 행)」), 지도 줄은 「(값 확인 73/100, 73%)」. 0018 판 앱에서 합성 장부 초안의 두 클래스가 「0행 읽음」을 그대로 재현했다.
  - 엔진 0015: 타입 없는 관계 패턴(`(a:A)-[r]->(b:B)`, `-[r]-`, `[r:R1|R2]`)이 두 가상 노드 라벨 사이에서 0행이던 것 — `Compiler::join_rel` 이 타입이 하나일 때만 가상
    조인을 쓰고 나머지는 저장 인접 목록(가상 관계가 없음)을 읽었다. 이제 라벨·방향에 맞는 가상 관계를 모두(저장 관계도) 한 조인으로 묶고 `type(r)` 은 행마다의
    실제 타입, 한쪽 끝만 라벨이면 0행 대신 오류. 시험: 엔진 회귀 30번, Bolt `bolt-untyped-virtual`(15).
  - 시험(모두 통과, 새 실패 0): 백엔드 단위 **1,782 통과 · 실패 2 · 오류 10**(새 52 — 실패·오류는 원본부터 있던 같은 12개) · 엔진 회귀 **31** · Bolt `bolt-timeout` 15 ·
    `cypher-gaps` 19 · `context` 9 · `concurrency` 9 · `fabric-query` 21 · `multibyte` 9 · `params` 12 · `subqueries` 19 · 새 `untyped-virtual` 15. 사슬은 오프셋·퍼즈 없이(9b88b3a 만 알려진
    오프셋). 답하는 턴 1회(사본 앱): 예제 15/15 · 11.6 s, 합성 11/11 · 15.1 s(도구 2.0회), 추가 3/3 — 숫자와 견줌은 설계 문서 「7회차」. 돌리지 않은 것: e2e 전부, 3회 반복,
    `fabric-mysql-catalog`, Rust `cargo test`(게이트웨이 소스는 그대로), `runtime/` 다시 빌드(사본 앱에 스테이지 설치 — 실제 빌드는 통합 때).
- **7회차 통합 검증** (2026-11-15, 이 저장소의 `runtime/` 21:06 빌드 — 엔진 0015 · 백엔드 0019 · SPA 0014 · relinfer 1.6.0(`eaed1e8`), `sources/` 는
  `snapshot-sources.sh` 로 다시 만듦). 사슬 87개가 오프셋·퍼즈 없이 얹히고(9b88b3a 호환 수정만 알려진 오프셋) `.orig`·`.rej` 없음. 빌드 61 s, 번들의
  `.pyc`(unchecked-hash) 141개가 모두 패치를 얹은 원본과 해시가 같음, 엔진 라이브러리·게이트웨이의 애드혹 서명 유효, 번들의 백엔드·스킬은 사슬 사본과 같다.
  - 시험 수(모두 통과, 새 실패 0): `node --test test/*.test.js` **45**(44 통과 · 1 건너뜀 = Vault) · relinfer 단위 **110** · 엔진 회귀 **31**(새 30번,
    백업 왕복 포함) · Bolt `bolt-timeout` **15** · `cypher-gaps` **19** · `context` **9** · `concurrency` **9** · `fabric-query` **21** · `multibyte` **9** ·
    `params` **12** · `subqueries` **19** · 새 `untyped-virtual` **15** · `fabric-mysql-catalog` **8**(임시 MySQL 8.0 컨테이너, 종료 후 삭제) · 백엔드 단위
    **1,782 통과 · 실패 2 · 오류 10**(원본부터 있던 동일한 12개 — 6회차와 이름까지 같음) · `from-tables-sample.py` **19/19** · e2e: `e2e.js` 통과 ·
    `e2e-credentials.js` **27** · grounding **11** · parity **10** · graph-editing **18** · 영어 **3** · tab-title **11** · steering claude-code **8** · codex **8** ·
    deepagents **8**(각본 모델) · 영어 **9** · `i18n-check.js` 8화면 번역 못 한 글 0 · 남은 한글 0. 실행하지 않은 항목: Rust `cargo test`(0015 는 `bolt/` 를
    바꾸지 않음), `relinfer-score.py`, `test-vault.sh`, `test_ossie.py`, `eval-answerability.js`, 답하는 턴의 3회 반복.
  - **`bolt-untyped-virtual` 은 neo4j 파이썬 드라이버 5 이상에서만 실행된다**(`Relationship.element_id`). 다른 Bolt 시험처럼 시스템 `python3`(이 PC 는
    드라이버 4.4.12)로 실행하면 첫 검사에서 `AttributeError: … has no attribute 'element_id'` 로 멈춘다. 앱 번들의 파이썬(드라이버 6.1)으로 실행한다:
    `runtime/studio/python/bin/python3 -I vendor/ontological/tests/bolt-untyped-virtual/run.py`.
  - 실제 앱(내 앱 인스턴스 — 새 데이터 폴더 `gap-r7-verify/ud-turns`, 빈 포트 2995x)에서 확인한 0015·0019: 조율 때와 동일한 합성 원천 `trade`·`books` 를
    데이터소스 탭 브리지로 참조(`keychain:ds/…`, 브리지의 `inline_passwords: refuse`) 연결 → 초안 `trade`(클래스 8 · 관계 8)·`books`(`LedgerEntry`
    「… 값으로 확인 73/100행(73% · 나머지 27행은 netamount·taxamount 가 모두 0 — 다른 종류의 행)」 · `FeeEntry` 「… 12/12행」). 답하는 에이전트의 Cypher
    도구로 `(a:OrderPart)-[r]->(b:Product)` 11행(타입을 지정한 홉과 같음), `(b:Product)<-[r]-(a)` 는 「needs both ends labelled」 오류. SQL 도구로 기준마다
    `LIMIT 1` 하위 질의 둘 → 한 행(바깥 질의 끝에 `LIMIT 500`), 바깥 `LIMIT 100000` → `LIMIT 500`, `LIMIT 2 OFFSET 1` → `capped_rows` 로 감쌈. 판정:
    「Who is our biggest client?」 `ambiguous`·`classes [Order, OrderPart]`, 「longest delivery time」 `duration`·`average`, 「the most orders」 단서 없음,
    「units … billed」 `preferred: InvoicePart`, 개념어 「units invoiced」 `measure_word: units`.
  - 답하는 턴(Claude Code · 모델 기본값, 질문마다 새 대화, **1회씩** — 사용자 지시에 따라 가볍게 실행, 기대값은 원천 SQL):

    | | 예제 15 | 합성 11 | 추가 3 |
    |---|---|---|---|
    | 맞음 · 영어 질문에 영어 답 | **15/15** · 4/4 | **11/11** · 8/8 (기간 쌍·조인을 밝힘 4/4) | **3/3** |
    | 질문당 중앙값(최대) | 14.3 s (18.1) | 15.8 s (17.1) | 13.7 s |
    | 첫 도구 · 도구 사이 · 답 쓰기 | 4.5 · 3.9 · 5.9 s | 4.8 · 5.3 · 5.3 s | 4.4 · 4.2 · 4.6 s |
    | 도구 호출 평균 · 답 중앙값 | 1.87 · 382자 | 2.0 · 622자 | 2.0 · 605자 |
    | 답 고쳐 쓰기 | 0 | 0 | 0 |
    | 1분 부하 중앙값(최대) | 13.0 (28.7) | 15.6 (23.6) | 9.0 |

    맞음은 6회차 통합(3회씩)의 45/45 · 33/33 과 같은 비율이다(회귀 0). 기준이 두 개인 문항 넷(T1~T3 · T11)은 모두 SQL 한 문장에서 기준마다 `RANK()` 로 전체 행의 순위를
    매겼다(0019 의 규칙). 속도는 1회 실측값이며 부하가 달라 비교하지 않는다. 스크립트·결과 `/Users/uengine/worktrees/gap-r7-verify/`(build-runtime.sh ·
    chain-check.sh · engine-tests.sh · backend-unit.sh · run-e2e.sh · pyc-check.py, `run/` 의 turns.js · go.sh · verdict-check2.js · engine-check.js · sql-check.js ·
    turns-r7int-*.json, `logs/`).
- **0019 의 두 행동 되돌리기 · 금액 열끼리의 합 · 장소·빈도 순위 8회차** (백엔드 패치 `0020`, 시험 패치 `0020`, `docs/design/nvidia-gap-closure.md` 「8회차」 —
  7회차 통합 평가의 일반 유형만 받아 지어낸 고정물·합성 원천에서 조율)
  - 단계 선택(`measure_choices`)은 **한 흐름의 단계**에만: 후보를 `_flow_groups`(`_same_flow` — 관계 세 번 안, 두 클래스에 모두 바로 붙은 차원은 지나지
    않음)로 묶고, 거래의 반대편(사는 쪽·파는 쪽 — 품목으로만 이어짐)은 질문의 꾸밈말(거래 상대·방향 말 → `side_words`)이 가리키는 흐름 하나, 없으면 첫 일치의
    흐름. 흐름 안에서 단계를 고르는 말은 질문 낱말(줄 낱말 line·item·part … 제외)과, 다른 말이 덮은 **그 단계만의** 위쪽 클래스(`_exclusive_owner`) —
    두 단계가 함께 닿는 거래 상대·차원은 고르지 않는다. 역할 거르기는 역할을 알면서 다를 때만. 아무것도 단계를 정하지 않으면 `answer_each`.
  - 순위: 빈도 말·장소 말, 또는 덮인 말의 첫 일치가 글 속성·장소 이름이면 `ranking` 없음(두 기준 아님). 판정에 `frequency`(글 속성 값 — 값 전체로 셈),
    `direct_measures`(질문이 부른 기록에 바로 있는 금액·수량 열 — focus 에도), `geo_level`(질문이 이름 댄 장소 단계의 열과 다른 단계). 스킬
    `ontologic-agentic-rag` 1.7.0 · `ontology-answer` 1.1.3.
  - 측정값 메모: 금액 열끼리 두·세 열의 합과 두 열의 차(합 먼저, 같은 관계는 하나만), 장부 금액 낱말(fee·charge·freight·balance·debit·credit …), 드라이버 값의 꼴
    (Decimal · 고정 소수 글 · 감싼 값). 「값으로 확인하지 못함」의 이유는 실제 것 — 시험할 식 없음 · 수가 있는 행 없음 · 열이 결과에 없음 · 필요한 열이 다 있는 행 없음.
    실제 앱에서 PostgreSQL·SQL Server(버리는 Azure SQL Edge) 지어낸 장부 원천의 두 클래스가 0019 판 「200행을 읽었지만 … 수가 있는 행이 없음」 → 0020 판 「… 160/200행(80% …)」.
  - 시험: 백엔드 단위 **1,823 통과 · 실패 2 · 오류 10**(새 41 — `test_stage_flows` 14 · `test_ranking_frequency_geo` 14 · `test_measures_sums_and_reasons` 13, 실패·오류는 원본부터 있던 같은 12개).
    답하는 턴 1회(사본 앱): 예제 15/15, 합성 11/11, 추가 3/3. 돌리지 않은 것: e2e, 3회 반복, 엔진 시험(엔진 그대로), `runtime/` 다시 빌드.
- **8회차 통합 검증** (2026-11-15, 이 저장소의 `runtime/` 22:29 빌드 — 엔진 0015 그대로 · 백엔드 0020 · SPA 0014 · relinfer 1.6.0(`eaed1e8`)). 사슬 90개가
  오프셋·퍼즈 없이 얹히고(9b88b3a 호환 수정만 알려진 오프셋) `.orig`·`.rej` 없음. 빌드 63 s(7회차와 같은 순서 — 엔진은 변경이 없어 증분
  빌드), 번들의 `.pyc` 141개는 모두 패치를 얹은 원본과 해시가 같고, 엔진 라이브러리·게이트웨이의 애드혹 서명 유효, 번들의 백엔드·스킬(`ontologic-agentic-rag`
  1.7.0 · `ontology-answer` 1.1.3)은 사슬 사본과 같음. `sources/` 는 다시 만들지 않음 — 엔진 패치·원천 커밋이 그대로여서 스냅숏의 engine·bolt·portal 이
  패치를 얹은 트리와 같고, 백엔드 패치는 Windows 빌드도 `patches/` 에서 얹는다.
  - 시험 개수(모두 통과, 새 실패 0): 백엔드 단위 **1,823 통과 · 실패 2 · 오류 10**(원본부터 있던 동일한 12개 — 7회차와 이름까지 같음) · 엔진 회귀 **31** ·
    Bolt `bolt-timeout` **15** · `cypher-gaps` **19** · `context` **9** · `concurrency` **9** · `fabric-query` **21** · `multibyte` **9** · `params` **12** ·
    `subqueries` **19** · `untyped-virtual` **15**(앱 번들의 파이썬) · `node --test test/*.test.js` **45**(44 통과 · 1 건너뜀 = Vault) · `from-tables-sample.py` **19/19** · e2e: `e2e.js` 통과 ·
    `e2e-credentials.js` **27** · grounding **11** · parity **10** · graph-editing **18** · 영어 **3** · tab-title **11** · steering claude-code **8** · codex **8** ·
    deepagents **8**(각본 모델) · 영어 **9** · `i18n-check.js` 8화면 번역 못 한 글 0 · 남은 한글 0. 돌리지 않은 것: `fabric-mysql-catalog`·Rust `cargo test`(엔진
    그대로), relinfer 시험, `test-vault.sh`, `test_ossie.py`, `eval-answerability.js`, 답하는 턴의 3회 반복.
  - 실제 앱(내 앱 인스턴스 — 새 데이터 폴더 `gap-r8-verify/ud-turns`, 빈 포트 2995x)의 측정값 확인: 조율 쪽의 지어낸 장부 원천을 PostgreSQL(`numeric(19,4)`·
    `money`, 버리는 시험 서버)과 SQL Server(`decimal(19,4)`·`money`, 버리는 Azure SQL Edge 컨테이너 — 종료 후 지움)에 두고 데이터소스 탭 브리지로 참조 연결 →
    초안. 두 원천 모두 `Posting` 「totalvalue = subtotalvalue + freightcharge — 값으로 확인 160/200행(80% · 나머지 40행은 맞지 않음)」 · `Remittance`
    「grossvalue = basevalue + feeamount — 값으로 확인 167/200행(84% · 나머지 33행은 맞지 않음)」. 7회차 원천(`books`·`trade`)의 메모는 그대로. 판정: 7회차와
    같음, 「Which channel is the most popular?」 → `frequency: [Order.channel]`, 「Which are the top client segments?」 → `frequency: [Client.segment]`(둘 다
    `ranking` 없음). SQL Server 원천에 데이터를 넣을 때는 Microsoft 도구 이미지의 `sqlcmd` 를 쓰고 암호는 환경 변수(`SQLCMDPASSWORD`, 스크립트 변수는
    `--env-file`)로만 넘긴다.
  - 답하는 턴(Claude Code · 모델 기본값, 질문마다 새 대화, **1회씩**, 기대값은 원천 SQL):

    | | 예제 15 | 합성 11 | 추가 3 |
    |---|---|---|---|
    | 맞음 · 영어 질문에 영어 답 | **15/15** · 4/4 | **11/11** · 8/8 (기간 쌍·조인을 밝힘 4/4) | **3/3** |
    | 질문당 중앙값(최대) | 14.4 s (24.1) | 16.3 s (18.8) | 14.4 s (17.3) |
    | 도구 호출 평균 · 답 중앙값 | 1.87 · 344자 | 2.0 · 607자 | 2.0 · 632자 |
    | 답 고쳐 쓰기 | 0 | 0 | 0 |
    | 1분 부하 중앙값(최대) | 9.8 (18.4) | 9.0 (12.5) | 7.5 (7.7) |

    맞음은 7회차 통합(1회씩)의 15/15 · 11/11 · 3/3 과 같다(회귀 0). 두 기준 문항 넷(T1~T3 · T11)은 여전히 기준마다 `RANK()` 로 전체 행의 순위를 매겼다. 속도는 1회 실측이므로 견주지 않는다. 스크립트·결과 `/Users/uengine/worktrees/gap-r8-verify/`(build-runtime.sh · chain-check.sh · engine-all.sh · backend-unit.sh · run-e2e.sh · pyc-check.py,
    `run/` 의 turns.js · go.sh · add-ds.py · redraft.sh · verdict-check3.js · ledger-pg.sql · ledger-mssql.sql · turns-r8int-*.json, `logs/`).
- **빈도의 꼴 · 질문 글의 측정값 말 · 간접으로 닿은 기록 · 개체 수 순위 9회차** (백엔드 패치 `0021`, 시험 패치 `0021`, `docs/design/nvidia-gap-closure.md` 「9회차」 —
  8회차 통합 평가의 일반 유형만 받아 지어낸 고정물에서 조율)
  - `frequency`: 말 목록이 아니라 **꼴**(순위·최상급·top N·「… appear/occur/used most」·「the most <복수>」·「가장 많이 쓰인」·「상위 N」)이 글 속성의 값 위에 있고, 그
    말을 뺀 나머지에 금액·수량이 없으면. 값 목록 클래스(키 + 이름 글 열 하나)는 이름이 분류 낱말이거나 빈도 말과 함께일 때 그 이름 열. 인용한 값이 걸린 속성은 거르는
    조건이라 빼고, 「건수」만·「top seller」·「the most <개체 클래스>」는 빈도가 아니다. 빈도면 `ranking` 을 내지 않는다(두 기준 없음).
  - `measure_choices`: 말에서 단계 선택이 하나도 안 나오면 질문 글의 측정값 말로 한 번 더(주어에서 관계 세 번 안, 흐름 묶기 그대로) — `from_question`·`classes`(focus·지도에).
  - `direct_measures`: 속성으로 닿은 클래스, 덮지 못한 말의 이름·동의어·설명 후보 클래스, 관계 한 번 건넌 클래스(그 클래스의 줄 클래스는 빼고, `via`)까지.
  - `ranking.basis: "count_distinct"`(`entity`·`key`) — 「the most <개체>」·「largest number of <개체>」·「가장 많은 <개체>」. `geo_level` 은 낱말 꼴로, 열 하나여도, 가까운
    열부터, 세는 개체에서 장소 열까지의 `path`, 단계 열이 없으면 없다고. 스킬 `ontologic-agentic-rag` 1.8.0 · `ontology-answer` 1.1.4.
  - 시험: 백엔드 단위 **1,849 통과 · 실패 2 · 오류 10**(새 `test_round9_hints` 26 — 0020 판에서 18개 실패, 바뀐 기존 시험 2, 실패·오류는 원본부터 있던 같은 12개).
    답하는 턴 1회: 예제 15/15(새 데이터 폴더 — 첫 폴더는 부하 150 아래 예제 적재가 엔진의 알려진 경쟁으로 노드 셋을 못 실어 11/15), 합성 11/11, 추가 3/3.
- **9회차 통합 검증** (2026-11-15, 이 저장소의 `runtime/` 23:50 빌드 — 엔진 0015 그대로 · 백엔드 0021 · SPA 0014 · relinfer 1.6.0(`eaed1e8`)). 사슬 93개가
  오프셋·퍼즈 없이 얹히고(9b88b3a 호환 수정만 알려진 오프셋) `.orig`·`.rej` 없음. 빌드 73 s(8회차와 같은 순서, 1분 부하 110~160), 번들의 `.pyc` 141개가 모두 패치를
  얹은 원본과 해시가 같고, 엔진 라이브러리·게이트웨이의 애드혹 서명은 유효함, 번들의 백엔드·스킬(`ontologic-agentic-rag` 1.8.0 · `ontology-answer` 1.1.4)은 사슬
  사본과 같음. `sources/` 는 8회차처럼 그대로임(엔진 패치·원천 커밋이 같음).
  - 시험 개수(모두 통과, 새 실패 0): 백엔드 단위 **1,849 통과 · 실패 2 · 오류 10**(원본부터 있던 동일한 12개 — 8회차와 이름까지 같음) · 엔진 회귀 **31** ·
    Bolt `bolt-timeout` **15** · `cypher-gaps` **19** · `context` **9** · `concurrency` **9** · `fabric-query` **21** · `multibyte` **9** · `params` **12** ·
    `subqueries` **19** · `untyped-virtual` **15**(앱 번들의 파이썬) · `node --test test/*.test.js` **45**(44 통과 · 1 건너뜀 = Vault) · `from-tables-sample.py` **19/19** ·
    e2e: `e2e.js` 통과 · `e2e-credentials.js` **27** · grounding **11** · parity **10** · graph-editing **18** · 영어 **3** · tab-title **11** · steering claude-code **8** ·
    codex **8** · deepagents **8**(각본 모델) · 영어 **9** · `i18n-check.js` 8화면 번역 못 한 글 0 · 남은 한글 0. 돌리지 않은 것: `fabric-mysql-catalog`·Rust
    `cargo test`(엔진 그대로), relinfer 시험, `test-vault.sh`, `test_ossie.py`, `eval-answerability.js`, 답하는 턴의 3회 반복.
  - **예제 적재 경쟁 확인**: 새 데이터 폴더마다 첫 기동 뒤 `logs/desktop.log` 의 「예제 온톨로지: {…}」 줄(`nodes` · `ingest_errors`)을 확인했다(통합 검증 폴더의
    `seed-check.py`). 이번 검증의 새 폴더 11개(e2e 10 · 답하는 턴 1)가 모두 노드 36 · 관계 35 · `ingest_errors` 0이었고, 답하는 턴 폴더는 그래프에서도 발주 8 ·
    선적 8 · 협력사 5 · 발주→협력사 8을 확인했다 — 다시 적재할 필요는 없었다(0/11). 당시 1분 부하는 10~35로, 조율 쪽이 경쟁을 본 150 근처보다 낮았다.
  - 실제 앱(내 앱 인스턴스 — 새 데이터 폴더 `gap-r9-verify/ud-turns`, 빈 포트 2995x)의 판정, 합성 주문·송장 초안: 말 `product` 하나의 「total quantity for each
    product」·「product 별 수량 합계」 → `from_question` 단계 선택(`InvoicePart`·`OrderPart`, `answer_each`, `classes [Product, InvoicePart, OrderPart]`) ·
    「Which channel appears most often on orders?」 → `frequency [Order.channel]` · 「Which carriers are used most?」 → `frequency [OutboundShipment.carrier]` ·
    「Which product has the most clients?」 → `count_distinct`(`Client.clientid`) · 「Which client placed the most orders?」 → `count_distinct`(`Order.orderid`) ·
    7·8회차와 같음. 측정값 메모(`books`·`trade`)도 그대로.
  - 답하는 턴(Claude Code · 모델 기본값, 질문마다 새 대화, **1회씩**, 기대값은 원천 SQL):

    | | 예제 15 | 합성 11 | 추가 3 |
    |---|---|---|---|
    | 맞음 · 영어 질문에 영어 답 | **15/15** · 4/4 | **11/11** · 8/8 (기간 쌍·조인을 밝힘 4/4) | **3/3** |
    | 질문당 중앙값(최대) | 16.2 s (24.7) | 14.8 s (28.6) | 12.0 s (17.6) |
    | 도구 호출 평균 · 답 중앙값 | 1.87 · 363자 | 2.0 · 614자 | 2.0 · 579자 |
    | 답 고쳐 쓰기 | 0 | 0 | 0 |
    | 1분 부하 중앙값(최대) | 8.2 (12.9) | 6.0 (6.3) | 5.6 (6.2) |

    맞음은 8회차 통합(1회씩)의 15/15 · 11/11 · 3/3과 같다(회귀 0). 두 기준을 적용한 문항 넷(T1~T3 · T11)은 여전히 기준마다 `RANK()`. 추가 X1은 첫 줄에서 「delivery time」을 출고 → 배송(평균 7.5일)으로 읽고 주문 → 배송(평균 11.5일)을 두 번째로 들었다 — 7·8회차는 주문 → 배송이 첫 줄이었다(1위 Bramble Tools 는 두 해석에서 같고 판정기는 맞음). X3 「the most orders」는 이제 판정이 `count_distinct`(답은 건수 4 그대로). 속도는 1회만 실측했으므로 견주지 않는다. 스크립트·결과 `/Users/uengine/worktrees/gap-r9-verify/`(build-runtime.sh · chain-check.sh · engine-all.sh · backend-unit.sh · run-e2e.sh · pyc-check.py ·
    seed-check.py, `run/` 의 turns.js · go.sh · verdict-check9.js · verdict-check3.js · rank-check.js · sample-check.js · turns-r9int-*.json, `logs/`).
- **작업 중 지시 — 세 에이전트 모두** (백엔드 패치 `0014`, 시험 패치 `0014`, 프런트 `0014`, 스펙 `docs/specs/ontological-studio_steering/`)
  - 일하는 에이전트에게 보낸 지시는 cliagents 조향 API 로 간다: Claude Code 는 실행 중인 CLI 의 stdin 으로 바로(`live`, 다음 도구 경계에서
    같은 턴에 접힘), Codex 는 실행이 끝나면 같은 세션을 `exec resume … -- <session> <지시>` 로(`resume`), 내장 에이전트(deepagents)는
    대화마다의 `SteerInbox` 를 `SteeringMiddleware` 가 다음 모델 호출 앞에 넣는다(끝내려던 답이면 모델로 한 번 더, `next_step`).
    진행 중인 도구는 끊지 않는다(`interrupt: true` 만 멈춤).
  - `POST /api/agent/steer` 본문 `{text, client_id, interrupt}` → `state`(`delivered`·`queued`·`unsupported`·`no_active_turn`·`empty`·`failed`) ·
    `steering` · `directive_id` (+ 예전 `delivered` 참/거짓). 스트림의 `steer` 이벤트(`accepted`·`applied`·`rejected`)로 말풍선이 「전달됨 ·
    다음 단계에 반영 · 반영됨 · 반영되지 못함 · 이 에이전트는 진행 중 지시를 받지 못함」을 보인다. 받지 못한 지시는 입력란으로 돌아간다.
  - CLI 턴은 이제 Studio 가 프로세스를 직접 돌리지 않고 cliagents `open_turn` 이 돌린다(`cliagents_backend._run_turn` — argv 는 그대로 여기서
    만들고, Claude Code 에 `--include-partial-messages` 를 더함). CLI 는 제 프로세스 그룹을 이끌고 턴과 함께 그룹째 끝난다.
  - cliagents 는 Studio 원본의 서브모듈이 아니라 고정 커밋(`scripts/env.sh` `CLIAGENTS_SRC`·`CLIAGENTS_REV`, uengine-oss/cliagents
    `feat/steerable-turns` + 프로세스 관리 병합 — 아직 푸시 안 함). `build-studio.sh` 가 그 커밋을 `git archive` 로 넣고,
    `snapshot-sources.sh` 도 그 커밋을 `sources/` 에 넣는다(2026-11-15 4회차에 `sources/` 를 다시 만들었다 — 아래 「설치 (Windows x64)」).
  - 0014 는 0012 위에서 만들어져 0013 위에서는 오프셋·퍼즈(`cliagents_backend.py`)로 얹혔다 — 4회차 통합에서 0013 위로 다시 만들었다
    (3-방향 병합 결과와 같음, 0013 의 답하는 턴 옵션 `answer_turn_options` 는 `_TurnContext.cli_args`·`cli_env` 로 그대로 실린다).
  - E2E `node scripts/e2e-steering.js --dev [--root <스테이지 사본>] [--agents claude-code,codex,deepagents] [--scripted-llm | --llm-env <studio.env>] [--en]`
    — 2026-11-15 세 에이전트 각 8/8, 영어 9/9 (내장 에이전트는 이 PC 에 LLM 설정이 없어 각본 모델로 배선만 — 스펙의 e2e/README).
- **에이전트 가두기·마감** (백엔드 패치 `0009`, 프런트 `0011`): 구축·질의 에이전트는 세션 폴더와 Studio 도구만, Cypher 도구 마감 150초·턴 15분,
  홈 카드로 연 질의 탭은 새 대화.
- **엔진** (`patches/ontological/0007`~`0009`): 질의 시간 제한(`og.statement_timeout`, 원천까지 취소), `date()`·`datetime()`, `:_Entity:X`,
  `sum(toInteger(x))` (0007) · 집계 안 산술식, 목록 자르기·`head`/`last`/`tail`, WHERE 라벨 술어, 끝 라벨 없는 가상 관계, boolean=0/1,
  SQLSTATE 로 정한 Bolt 오류 코드, 원천에 `id` 열이 있는 가상 타입의 `n.id` 는 그 열(`id(n)`·`n._id` 는 노드 식별자) (0008) ·
  아래 0009 · 원천 SQL 을 패브릭 문장 `QUERY FABRIC` 으로(0010, §5 「원천 SQL」 — 셸이 PostgreSQL 에 직접 붙던 마지막 경로를 없앰) ·
  게이트웨이가 질의 첫머리의 `EXPLAIN`/`PROFILE` 을 볼 때 문자열을 바이트 7(·6)에서 잘라, 그 자리에 여러 바이트 글자가 걸치면
  (`// 소스 …` 같은 한국어 주석, `WITH '🙂' …`) 세션 스레드가 패닉하고 클라이언트는 연결이 끊겼다 — 바이트로 비교하게 고침(0011, Bolt 시험
  `bolt-multibyte` 9항목 · Rust 단위 2개. 고치기 전 게이트웨이에서는 첫 질의에 연결이 끊김).
  - 게이트웨이의 문장 시간 제한 `OG_BOLT_STATEMENT_TIMEOUT`(`300s`·`5min`·`120000`·`0`)은 게이트웨이 프로세스의 환경에서만 읽힌다 — 앱은 이제
    `studio.env` 의 값을 게이트웨이를 띄울 때 넘긴다(`src/main/services.js` `boltEnv`, 비우면 엔진 기본 2분, 앱을 다시 켜야 반영). 에이전트의
    Cypher 도구 마감 `AGENT_TOOL_TIMEOUT_SECONDS`(기본 150)는 이보다 조금 길게 둔다. 시험 `test/bolt-env.test.js`(3), 실제 앱에서 게이트웨이
    프로세스 환경 확인(4회차 통합).
- **엔진 0009** — 셋 다 이 앱에서 실제로 걸리던 것이다.
  - **넓은 라벨**: `_Entity` 아래 클래스가 30여 개를 넘자 `MATCH (n:_Entity)` 가 「cannot pass more than 100 arguments to a function」으로
    실패했다(노드 JSON 이 하위 타입 전체의 속성으로 `jsonb_build_object` 한 번). 수백 개면 뷰 자체가 PostgreSQL 의 1664열 한도를 넘는다.
    이제 JSON 은 50쌍씩 나눠 잇고(목록·맵·RETURN 도), 뷰의 속성 열이 200개를 넘으면 두 타입 이상이 함께 가진 속성만 열로 두고 나머지는
    `__ext` 에 담는다(`og_data.vp_<id>` — 예전 뷰와 이름이 달라 섞이지 않는다). 그 속성도 선언 타입대로 읽힌다(`n.qty + 1`, `sum()`). 실측:
    하위 타입 280개·속성 1,681개에서 동작, 300개·901열 `count(*)` 233 ms → 15 ms. `count(n)` 은 노드 JSON 을 만들지 않는다.
  - **Bolt 문장마다 100 ms**: 문장 감시 스레드(0007)가 100 ms 씩 잠들고 문장 끝이 그 잠을 기다렸다. 이제 깨운다.
    `RETURN 1` 106 ms → 0.7 ms(파이썬 드라이버, neo4j-driver JS 108 → 0.9 ms), 표 30개 from-tables 11.9 s → 1.4 s(문장 134개).
  - **여러 세션의 동시 스키마 변경**: 타입 계층 번호 다시 매기기가 `type_label_pkey` 중복으로, 이어서 생성 뷰 지우기가 교착으로 실패했다.
    스키마 변경을 데이터베이스마다 한 번에 하나로(트랜잭션 advisory lock), 같은 뷰를 동시에 만드는 세션은 하나만 만들고 나머지는 기다려 쓴다.
    8세션 병렬로 클래스·가상 노드 30 · 가상 관계 60 생성 오류 0. from-tables 는 직렬 그대로 둔다(이제 1.4 s, 엔진이 스키마 변경을 어차피 하나씩 한다).
  - 엇갈린 끝 타입의 가상 관계(`(a:X)-[:R]->(b:Y)` 인데 R 이 X·Y 를 잇지 않음)는 키 비교 형식 오류 대신 0행.
  - 남은 것: 다른 세션의 스키마 변경이 커밋되는 순간 막 컴파일된 읽기 질의가 `relation "og_data.v_N" does not exist` 로 한 번 실패할 수 있다
    (변경이 생성 뷰를 지운다. 다시 보내면 된다 — 이전부터 있던 경쟁).
- **엔진 0012 · 0013** (5회차, 2026-11-15) — Neo4j 의미를 더 가깝게, 원천 목록에 종류·기본 키.
  - **0012 Cypher**: `id` 는 평범한 속성이다(Neo4j 와 같다 — 노드 내부 식별자가 아니다. 식별자는 `id(n)`·`elementId(n)`·`n._id`). 라벨 없는
    `MATCH (n)` 은 그 세션의 그래프로만 좁혀진다 — `MATCH (n) DETACH DELETE n` 은 다른 그래프를 지우지 않는다(Studio `ontology/api.py` 의
    그래프 비우기가 이 문장을 쓴다). `UNWIND … MERGE` 의 매칭, 쓰기 앞의 `WITH` 별칭, `size()`, 맵 파라미터 속성·`coalesce` 목록·`nodes(p)`,
    Bolt 날짜·시각 파라미터, `EXISTS {}`·`COUNT {}`·`COLLECT {}` 하위 질의, `FOREACH`, `reduce`, `startNode`, `randomUUID`, `OPTIONAL MATCH` 연쇄.
    시험: 엔진 회귀 24·25번, Bolt 시험 `bolt-params`(12).
  - **0013 원천 목록**: `SHOW TABLES FROM ds` 에 `kind`(`table`·`view`·`materialized`·`foreign`)와 `primary_key`(기본 키 열 목록), `SHOW COLUMNS` 과
    `SHOW COLUMN STATS` 의 열마다 `primary_key`(참/거짓 — `key` 와 따로). 데이터소스를 암호를 직접 넣어 만들면(참조 `credentials:` 없이) 결과에
    「WARNING: the password is stored inline …」이 붙는다. 시험: 엔진 회귀 26번.
  - **Studio 쪽 영향 확인**: 백엔드·프런트·셸·코드 앱 규칙에 노드의 `n.id` 를 내부 식별자로 읽는 곳이 없다(그래프 화면은 `elementId`, 품질 모듈은
    `elementId`, SQL 별칭의 `s.id` 는 Cypher 가 아님). 실제 앱 확인은 아래 「5회차 통합 검증」.

- **엔진 0014** (6회차, 2026-11-15, 엔진 사본 `/Users/uengine/worktrees/gap-r5-engine/b` 에서 만든 것) — 0012 를 검토하며 찾은 것과 Neo4j 에 있던 빈칸.
  - **다른 그래프로 새는 쓰기**: `_id` 를 가진 맵 파라미터(`WITH $m AS n SET n.x = 1`, `$m = {_id: …}`)가 그 번호의 요소를 어느 그래프에서든 고치고(SET),
    관계를 달고(CREATE), 지우고(DELETE), 걸어 나갔다(MATCH). 이제 질의의 그래프 요소에만 닿는다 — 다른 그래프 것은 「… is not a node or relationship of this
    graph」로 거절, 패턴에서는 0행. `id(n)` 은 정수(`WHERE id(n) = $id` 가 되던 `bigint = text` 오류 없음), `keys()`·`properties()` 는 속성만(`_id`·`_type`·
    `_src`·`_dst` 없이), `UNWIND`·컴프리헨션 목록의 JSON null 은 Cypher 의 null, 쓰기를 건넌 참/거짓은 참/거짓, 운반된 값과 형이 정해진 열은 그 열의 형으로.
  - **`CALL { … }` 하위 질의**: 들여오기(`WITH a, b`, `CALL (a, b) { … }`, `CALL (*)`), 행마다의 상관 조인(빈 몸은 그 행을 빼고, 몸 안의 집계는 빈 것 위에서도 한 행),
    몸 안의 `ORDER BY … LIMIT`·`UNION`·중첩, `OPTIONAL CALL`, 쓰는 몸(행마다 차례로, 앞의 실행이 쓴 것을 봄, `RETURN` 없는 단위 하위 질의), `IN TRANSACTIONS` 는 거절.
    함수 `range`·`left`·`right`·`ltrim`·`rtrim`·`reverse`·`sign`·`nullIf`·`isEmpty`·`toBoolean`, `point()` 는 이름을 대어 거절. 스펙 `docs/specs/ontological-studio_cypher-virtual`.
  - **MySQL 원천의 `kind`·기본 키**: `SHOW TABLES`·`SHOW COLUMNS`·`SHOW COLUMN STATS` 의 `kind`·`primary_key` 를 MySQL·MariaDB 원천에서도 `information_schema`(`TABLES.TABLE_TYPE`,
    `KEY_COLUMN_USAGE` 의 `PRIMARY`)로 읽는다(0013 은 PostgreSQL 만).
  - **`ontological.fabric_inline_passwords = allow | refuse`**(슈퍼유저만, `PGC_SUSET`): `refuse` 면 `password:` 를 직접 넣은 `CREATE DATASOURCE`·`ALTER DATASOURCE … SET
    CREDENTIALS` 를 아무것도 만들지 않고 42501 로 거절한다(빈 암호·참조는 그대로). 앱이 쓰는 방식은 위 「원천 암호 보관」의 「참조만 받기」.
  - 시험: 엔진 회귀 27(그래프 안의 쓰기·`id()`·`keys()`)·28(`CALL`·함수)·29(설정)번, Bolt `bolt-subqueries`(19), `tests/fabric-mysql-catalog`(8, MySQL 이 있을 때).
    Studio 쪽 영향(빌드한 `runtime/` 에서 찾아 봄): 백엔드·스킬·셸·코드 앱 규칙에 `CALL { … }`·`keys(n)` 을 쓰는 질의는 없다. `properties(n)` 은 MCP 의
    `ontology_mcp/adapters.py` `_fetch_entities_by_labels` 한 곳 — 이제 `_id`·`_type` 없이 오지만 그 결과에서 그 둘을 읽는 곳이 없다(식별자는 `elementId(n)`).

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
  `sources/ontological` 은 `patches/ontological` 까지 얹은 트리라 Windows 빌드는 엔진 패치를 다시 얹지 않는다 — 엔진 패치를 더하거나 고치면
  스냅숏도 다시 만들어야 Windows 판에 들어간다. 2026-11-15(7회차 통합)에 엔진 패치 0015 까지 반영해 다시 만들었다(엔진 `engine/src/cypher/compile.rs`·`fabric/mod.rs` 와 회귀 30번, `bolt/` 는 그대로, Studio 원본
`4d6844d`·cliagents `9adb52b`·kinetic-action `935e168` 그대로).
그 전 2026-11-15(6회차 통합)에 엔진 패치 0014 까지로 다시 만들었다(엔진 `engine/src` 6개 — `cypher/ast.rs`·`compile.rs`·
`eval.rs`·`mod.rs`·`parser.rs`, `fabric/mod.rs` — 와 회귀 27~29번, `bolt/` 는 그대로, Studio 원본 `4d6844d`·cliagents `9adb52b`·kinetic-action `935e168` 그대로).
그 전 2026-11-15(4회차 통합) 스냅숏은 엔진 패치 0011 까지와 고정 cliagents `9adb52b` 다
  (바뀐 것: 엔진 `engine/src` 13개·새 파일 2개(`cypher/timeout.rs`·`fabric/query.rs`)·회귀 17~23번, `bolt/src` 2개, cliagents 9e630a3 →
  9adb52b(`turns.py`·`steering.py`·`execution.py` 등). Studio 원본 `4d6844d`·kinetic-action `935e168` 은 그대로). Windows CI 에서는 아직
  빌드해 보지 않았다.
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
                          #   fetch-sources → check-relinfer → build-toolchain(rust·cargo-pgrx, .cache/ 안에만 설치)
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

- **원천 SQL — 읽기 전용 한 문장만** (브리지 `text2sql/direct-sql` → `src/main/source-sql.js` → Bolt → 엔진 패치 `0010` 의 패브릭 문장
  `QUERY FABRIC`, 백엔드 패치 `0011`). Studio 의 SQL 도구(`ontology_query_datasource_sql`, 개체 찾기, 품질 점검)가 보내는 SELECT 한 문장을,
  패브릭이 원천 표를 들여온 외부 테이블(`erp.purchase_order` 등, Ontological DB 안)에 실행한다. 셸은 다른 패브릭 문장과 같은 Bolt 드라이버로
  `QUERY FABRIC WITH {datasource: $datasource, max_rows: $max_rows, max_bytes: $max_bytes} <SELECT>` 를 보낼 뿐 PostgreSQL 에 붙지 않고,
  롤·암호도 갖지 않는다. 원천에 새 연결을 열지 않는다 — 패브릭 커넥터가 가진 자격으로 읽는다. 엔진이 지키는 것(`engine/src/fabric/query.rs`):
  ① 문장 검사(한 문장, SELECT/WITH, 쓰기 낱말 없음 — 셸도 같은 검사를 먼저 해 한국어로 400), ② 롤 `og_source_reader`(로그인 불가·암호 없음,
  슈퍼유저 아님, 어느 롤에도 속하지 않음, 데이터소스 외부 테이블의 SELECT 만 — `CREATE`/`REFRESH DATASOURCE` 때와 문장마다 모자란 것을 엔진이
  부여)로, 그 안에서 `SET ROLE`·`session_authorization` 이 막히는 보안 제한 전환, ③ 읽을 수 있는 관계는 데이터소스 외부 테이블뿐이고
  `pg_*`·`og_*` 함수는 부를 수 없음(카탈로그·`og_catalog`·`og_data`·`information_schema`·로컬 표, 중첩 질의 안에서도 — 42501, 403),
  ④ 읽기 전용 하위 트랜잭션에 늘 되돌림, 하위 질의로 감싸 데이터를 바꾸는 WITH 를 막음, ⑤ 시간 제한은 문장의 것(`og.statement_timeout` —
  셸이 드라이버의 트랜잭션 시간 제한으로 기본 60초를 준다, 원천까지 취소), 행 상한(기본 1000, `truncated`)·64 MB 상한(엔진이 54000, 413).
  오류는 메시지 끝에 SQLSTATE 를 싣고(`… [SQLSTATE 42703, position 8]`) 셸이 그것으로 예전과 같은 HTTP 코드를 정한다. 부른 쪽이 떠나면
  세션을 닫아 RESET 으로 취소한다(동시 4개). 브라우저 페이지(`Origin`·`Sec-Fetch-Site` 를 단 요청 — `/apps/` 의 에이전트 앱 포함)는 403.
  그리고 앱이 켤 때마다 만드는 무작위 토큰 아래에서만 답한다: Studio 백엔드의 `TEXT2SQL_BASE_URL` 이
  `http://127.0.0.1:<web>/fabric-bridge/k/<토큰>` 이라 백엔드는 고칠 것 없이 `…/k/<토큰>/text2sql/direct-sql` 로 부르고, 토큰 없는 경로
  (`/fabric-bridge/text2sql/direct-sql`, SPA 의 `/api/gateway/text2sql/direct-sql`)·틀린 토큰은 404(`src/main/fabric-bridge.js`
  `directSqlToken`, 상수 시간 비교). 같은 토큰 아래의 다른 경로(카탈로그 읽기)도 답한다. 토큰은 그 실행의 백엔드 환경에만 있다.
  `studio.env` 의 `SOURCE_SQL_TIMEOUT_SECONDS`·`SOURCE_SQL_MAX_ROWS`. 도구 쪽에서는 발행된 가상 바인딩 클래스의
  표만 쓸 수 있고(그 밖의 표는 거절), 실패하면 `status: sql_failed`(문장 오류)·`sql_unavailable`(경로 없음)와 함께
  `next: {tool: "ontology_graph_cypher", classes, hint}` — 같은 클래스를 Cypher 로 이어 가라는 안내 — 를 돌려준다.
  MindsDB 문장(`POST /api/query`) 등 그 밖의 SQL 은 여전히 501 이다. 엔진의 `og_fabric_query()` SQL 함수가 없는 예전 데이터 폴더에서도
  (확장 스크립트는 다시 돌지 않는다) 문장은 라이브러리만으로 동작한다. 실측(2026-11-15, 같은 데이터·작은 SELECT 한 행, 브리지 경유 500회 × 2):
  예전 경로(요청마다 리더 롤로 새로 로그인) 중앙값 11.4~11.6 ms · p95 14.7~19.1 ms → `QUERY FABRIC` 2.6~2.8 ms · 3.2~4.1 ms
  (문장만 Bolt 로 1.1~1.2 ms, 나머지는 브리지의 `SHOW DATASOURCES` 와 세션).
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
src/main/fabric-bridge.js data-fabric/text2sql 호환 카탈로그 + 데이터소스 탭 쓰기(/fabric/*), 모두 Bolt 패브릭 문장 · 관계 제안(relinfer)
src/main/source-sql.js    text2sql direct-sql: 데이터소스 외부 테이블 위 읽기 전용 SELECT 한 문장을 Bolt 의 QUERY FABRIC 으로 (§5 「원천 SQL」)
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
resources/relinfer/       robo-data-catalog relinfer/ 의 고정 커밋 복사본(UPSTREAM.json · scripts/sync-relinfer.sh — 여기서 고치지 않는다):
                          relinfer.py (판단, 표준 라이브러리만) · fabric.py (Bolt 패브릭 어댑터) · suggest.py (브리지가 부름) · test_relinfer.py
test/                     node --test 시험(*.test.js — inline-passwords: 키체인이 있으면 PostgreSQL 을 참조만 받게 띄우기(6회차), bolt-env: studio.env 의 게이트웨이 시간 제한, deploy-variant: 앱이 DEPLOY_VARIANT=ontological 을 넘기고 studio.env 가 못 바꿈), relinfer-score.py · relinfer-dev-extract.py ·
                          fixtures/relinfer-dev/ (개발용 점수),
                          from-tables-sample.py (실행 중인 앱에 표 → 클래스)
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
                          0018 레일 메뉴 「대시보드」 → 「앱 빌더」(화면 이름만 — 그 안에서 만드는 대시보드는 그대로 대시보드),
                          0.1.5 에 합친 feat/golden-augment: 0024 그래프 노드 자리 유지·클래스 속성·행위(행위·액션 한 목록, 「액션 편집」 그대로),
                          0025 홈 카드로 연 질의 탭은 새 대화, 0026 답하는 모드의 작업 메모를 진행 줄로, 0027 작업 중 지시 말풍선의 전달 상태,
                          0028 골든 퀘스천 보강 제안(질문 3개 미만일 때 「질문 제안 받기」)·질문별 출처;
                          0003 은 질의·액션 빈 화면 예시를 발행된 온톨로지의 골든 퀘스천·골든 커맨드로)
patches/studio-backend/   Studio 백엔드 변경 (0001 스키마 속성·보드 프로파일, 0002 보드 에이전트를 이벤트 루프 밖에서·축 따라 위젯 종류,
                          0009 대화 턴을 SSE 연결과 떼어 서버에서 돌림: 이벤트 버퍼·/api/stream/attach?from=n·/api/agent/runs·/api/agent/stop(CLI 종료),
                          0011 동기 도구를 루프 밖에서 + 진행 알림, 추출 모델 호출 동시 실행,
                          0017 행동 실행 도구 ontology_invoke_behavior · 한 Databricks 서버만 쓰는 SQL 을 원천에서 통째로
                          실행(ontology/remote_sql.py, sqlglot) · 보조 테이블 범위 검사 · 시간 초과 메시지 · 질의 안내문,
                          0.1.5 에 합친 feat/golden-augment(옛 번호 0005~0023 → 0018~0036): 0018 답변 가능 판정, 0019 용어집·인증·값 확인·Cypher behavior,
                          0020 behavior REST 의 Cypher 템플릿, 0021 표 → 클래스·온톨로지 초안, 0022 에이전트 가두기·턴 마감, 0023 요약 스키마 도구,
                          0024 원천 SQL 실패의 구조화된 결과, 0025 지도+판정 한 번, 0026 답하는 턴 가볍게, 0027 작업 중 지시를 cliagents 조향 API 로,
                          0028·0029 배포 구성 글(engine_text) — MCP 서버는 0.1.4 의 프로젝트 범위 도구 그대로(Ontological 만),
                          0030~0034 답의 모양 확인·순위·단계·측정값 단서, 0035 새 온톨로지의 골든 퀘스천 저장, 0036 골든 퀘스천 보강 제안
                          — 시험은 patches/studio-backend-tests/ (같은 번호, 빌드에 안 씀))
fdw/databricks_fdw/       Databricks 커넥터(pgrx). pushdown.rs 조인·단일 테이블 OR 조건 넘김, remote.rs 원격 1문장 실행 함수
                          databricks_fdw_remote_query(0.2.0, sql/ 의 갱신 스크립트), fdw/vendor 는 supabase-wrappers 패치본
patches/ontological/      Ontological 엔진 변경 (0001 SHOW COLUMNS + 회귀 테스트, 0002 원천 가져오기 옵션, 0003 oracle·sqlserver 엔진·문자셋, …,
                          0010 접속 정보별 서버 공유, 0011 og_connectors 엔진; 0.1.5 에 합친 feat/golden-augment(옛 0005~0015 → 0012~0022):
                          0012 원천 암호 참조(자격 증명 파일은 데이터소스 이름으로 — 서버 공유와 함께), 0013 원천 측정 SHOW COLUMN STATS·SHOW VALUE OVERLAP,
                          0014 질의 시간 제한·날짜·우산 라벨, 0015 산술·목록 자르기·라벨 술어, 0016 넓은 라벨 뷰·Bolt 지연, 0017 QUERY FABRIC,
                          0018 Bolt 여러 바이트 글자, 0019 Neo4j 의미, 0020 SHOW TABLES kind·primary_key, 0021 CALL {} 하위 질의·fabric_inline_passwords,
                          0022 타입 없는 가상 관계 패턴)
resources/studio.env.example
scripts/                  build-*.sh (build-frontend.sh = SPA 만, build-fdw.sh = 바깥 DB 커넥터), fix-dylibs.sh, e2e.js, measure.py, make-icon.js, make-brand.py
                          sync-relinfer.sh + check-relinfer.js (resources/relinfer ← robo-data-catalog 고정 커밋, 어긋나면 빌드·시험 실패)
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
