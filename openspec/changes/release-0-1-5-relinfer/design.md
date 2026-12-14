# 설계 — 0.1.5: feat/golden-augment 를 0.1.4 위로 (구현 뒤 실제에 맞춰 씀)

## 맥락

`feat/golden-augment` 는 0.1.3(ceee337)에서 갈라져 한 번도 푸시되지 않았고, 그사이 main 은 30 커밋(0.1.4: 프로젝트 · 서버 모드 · 코드 앱
Agent · Platform 발행 · 커넥터 13종 · 접속 정보별 서버 공유 …)을 더했다. 두 쪽 모두 **번호 붙은 패치 열**(엔진 · Studio 백엔드 · 화면)을 따로
늘려 번호가 겹치고, 엔진은 바탕 자체가 달랐다(가지: exp/virtual-fabric 9df7acc + 9b88b3a, main: ontological-db main 42bb77b).

원칙: **두 쪽이 다르게 하는 곳은 main(0.1.4)의 동작을 지키고, 가지의 기능은 그 위에 더한다.** 결정마다 아래에 적는다.

```mermaid
flowchart LR
  subgraph engine["patches/ontological (42bb77b 위)"]
    M1["0001–0011 main\n(0010 접속 정보별 서버 공유 · 0011 og_connectors)"] --> G1["0012–0022 가지\n(옛 0005–0015, 하나씩 다시 얹음)"] --> N1["0023 새로\nOracle · og_mysql 원천 표 정보"]
  end
  subgraph backend["patches/studio-backend (sources/ontology-studio 위)"]
    M2["0001–0017 main\n(정확히 들어가게 다시 만듦)"] --> G2["0018–0036 가지\n(옛 0005–0023)"] --> N2["0037 새로\nbehavior 실행기 하나"]
  end
  subgraph frontend["patches/studio-frontend"]
    M3["0001–0023 main\n(0003 은 가지 판)"] --> G3["0024–0028 가지\n(옛 0010–0015)"]
  end
```

패치를 다시 만드는 법은 HANDOVER 3장 그대로다. 버리는 git 저장소에 바탕(가지의 바탕 / main 의 바탕)을 커밋하고, 가지의 패치를 하나씩
main 열 위로 cherry-pick 해 충돌을 풀고, 커밋마다 `git diff` 를 패치로 꺼냈다. 그 뒤 **열 전체를 원본 위에 `patch -p1 --forward` 로 처음부터
얹어** 어긋남 · 퍼지 · `.orig` 가 없는지와 결과가 같은지 확인했다(엔진: 42bb77b, Studio: `sources/ontology-studio`). 가지에서 들여온 빌드
스크립트의 「어긋나면 멈춤」 검사가 main 의 열에도 걸리므로 main 의 Studio 패치도 스냅숏에 맞춰 다시 만들었다(내용은 같다).

## 결정

| # | 부딪친 곳 | 정한 것 | 까닭 |
|---|---|---|---|
| D1 | 엔진 바탕(9df7acc vs 42bb77b) | main 의 42bb77b + main 0001–0011 을 바탕으로, 가지의 엔진 패치를 그 위에 다시 얹음 | 0.1.4 가 출시한 엔진 |
| D2 | 원천 암호 참조(가지 0005) × 접속 정보별 서버 공유(main 0010) | 자격 증명 파일 이름을 **서버가 아니라 데이터소스 이름**으로(`og_ds_<이름>.<종류>`), 서버 공유 키에서는 파일 경로를 뺌 — 같은 계정이면 참조로 만든 데이터소스도 서버를 함께 씀 | main 의 서버 공유와 그 위의 조인 넘김을 지킴 |
| D3 | MySQL · SQL Server 가 main 에서 og_connectors(Rust)로 바뀜 | `og_connectors` · `databricks_fdw` 가 사용자 매핑의 `password_file` 을 읽음(`core.rs password_from_file`, `lib.rs user_mapping`). 앱은 MySQL 데이터소스를 만들 때 두 꼴(`.cnf` · `.pw`)을 다 써 두고, 엔진이 고른 커넥터의 파일을 SHOW CREDENTIALS 의 `file` 로 다시 쓴다. 한 줄이 아닌 키(서비스 계정 JSON · PEM)는 `.pw` 에만 | 모든 OS 에서 Rust 커넥터를 쓰기로 한 0.1.4 결정을 지킴 |
| D4 | 예전 평문 데이터소스 옮기기(가지: 서버 이름 `og_ds_` 로 찾음) | `og_catalog.datasource.server_name` 으로 데이터소스 → 사용자 매핑을 찾음(`pg.inlineMappings`) | 0.1.4 데이터 폴더의 서버 이름은 `og_src_<해시>` |
| D5 | Windows 의 Oracle | Windows 빌드는 oracle_fdw 공식 배포본이라 `password_file` 이 없다 → Windows 의 Oracle 데이터소스는 0.1.4 와 같은 연결 방식(참조 대상이 아님)이고, 그 PC 의 PostgreSQL 은 참조만 받는 설정을 켜지 않는다. 다른 엔진은 참조 | 0.1.4 에서 되던 Oracle 연결을 Windows 에서 잃지 않음 |
| D6 | 기동 코드: main 은 `runtime.js`(서버 모드와 함께), 가지는 `index.js` 에 더함 | 가지의 보관자 · `QUERY FABRIC` SQL 경로 · 관계 제안 · 토큰 경로를 `runtime.js` 로 옮김. `safeStorage` 는 데스크톱만 넘김(서버 모드는 예전처럼) | main 구조 |
| D7 | Studio 의 SQL 경로: main `FABRIC_BRIDGE_SQL=true` 일 때 `fabric-sql.js`(og_fabric_sql 역할 · Databricks 통째 실행), 가지 `QUERY FABRIC`(source-sql.js) | `FABRIC_BRIDGE_SQL=true` 면 main 경로, 아니면 가지 경로. 두 경로 모두 실행마다 만든 토큰 주소(`/k/<token>/`) 아래에서만 | 0.1.4 설정을 쓰던 사람은 같은 동작 |
| D8 | behavior: main(0006 · 0017) 은 가상 클래스 위 Cypher 를 `sql_template` 에 두고 `ontology_invoke_behavior` 로 실행, 가지(0006 · 0007)는 `cypher_template` 열과 `ontology_run_behavior` | 둘 다 둔다. 실행기는 하나로 — `invoke_behavior` 가 바인딩 없는 클래스 · 그래프 Cypher behavior 를 `run_behavior` 로 넘기고, `run_behavior` 는 0.1.4 꼴(`fabric`)을 `invoke_behavior` 로 넘김(백엔드 0037). 스킬은 `ontology_invoke_behavior` 를 먼저 | 0.1.4 에 만든 behavior 가 그대로 돈다 |
| D9 | MCP 검색 서버: main 0008(프로젝트 범위 · 비동기 · `ontology_list_projects`) vs 가지 0016(배포 구성마다 도구 이름) | 서버는 main 그대로(Ontological 만). 가지의 Neo4j + MindsDB 도구 이름은 에이전트 다리(answer_n4m · act_n4m)에만 남음 — 데스크톱 앱은 그 구성으로 돌지 않는다 | main 구조, 데스크톱 범위 |
| D10 | 동기 도구를 루프 밖에서: main 0011 `run_off_the_loop`(진행 알림) vs 가지 0009 `_off_the_loop` | main 것 | 진행 알림이 있어야 CLI 가 300초에 끊지 않음 |
| D11 | 턴 멈춤: main `ctx.procs` vs 가지 `_Stop`(사유 · 턴 마감) | 가지 것(같은 일을 더 넓게) + main 의 실시간 토큰 계량은 cliagents `USAGE` 이벤트로 이어 붙임 | 기능 손실 없음 |
| D12 | 원천 SQL 행 상한: main 「LIMIT 금지」 vs 가지 `cap_rows`(하위 질의 · CTE 안 LIMIT 허용) | SQL 은 가지 것, 가상 노드 Cypher 는 main 것 | 둘 다 지킴 |
| D13 | 그래프 화면: main 0015(클래스 액션 목록 · 「액션 편집」) vs 가지 0010(속성 · 행위 목록 — 행위에 액션 포함 · 노드 자리 기억) | 가지의 「행위」 목록 하나(액션 포함)에 main 의 「액션 편집」 단추, 편집 창 열기는 가지의 `openClassEditor` 하나로. 그래프 부수기는 main 의 `destroyCy`(알림 켜고 부숨) + 가지의 자리 저장 | 중복 목록 없이 두 기능 |
| D14 | `AGENTS.md`(코드 앱 규칙): 가지가 `curl` 예를 다시 넣음 | main 의 `og-api` 규칙 유지, 가지의 Cypher 함수 안내만 | 0.1.4 의 코드 앱 실행 경계 |
| D15 | Studio 원천: env.sh 는 개발 체크아웃이 있으면 그것을 씀 | 늘 `sources/ontology-studio`(스냅숏). 개발 체크아웃(4d6844d)은 스냅숏의 품질 파일과 달라 패치가 정확히 들어가지 않음. `ONTOLOGY_STUDIO_SRC` 로 바꿀 수 있음 | CI 와 같은 원천 |
| D16 | `uv export --locked` 가 cliagents 9adb52b 의 dev 의존성 변화로 실패 | `--frozen`(Studio 의 잠금 파일 그대로, 실행 의존성은 같다) | |
| D17 | 스킬 버전: ontology-brief-draft main 1.0.1 · 가지 1.1.0 | 1.1.1 | 둘 다의 변경 |
| D18 | 열리지 않은 프로젝트(MCP 가 부르면 게이트웨이가 띄우는 백그라운드 워커, `src/server/worker.js` — Node 로 돌아 키체인이 없음)는 키체인에 보관된 것을 풀지 못했다: 앱 자신의 비밀값(PostgreSQL 슈퍼유저)까지 못 읽어 시작조차 못 했고, 예제 데이터소스를 다시 등록할 때 직접 넣은 암호가 거절됐다 | 워커는 자기 프로젝트의 보관 항목을 **앱의 메인 프로세스에 물어** 받는다(포크 채널). 아래 「백그라운드 프로젝트의 보관 암호」 | 0.1.4 에서는 열리지 않은 프로젝트도 MCP 로 읽혔다 |

## 엔진 0023 (새로)

실습 원천으로 관계 제안을 돌리자 Oracle · MySQL 표에 `kind` · `primary_key` 가 비어 있었다. relinfer 는 키가 없는 표의 열이 다른 표 열의
부분 집합이면 뷰로 보고 뺀다 — 열 이름이 번호(`C001`…)인 이 원천에서는 거의 모든 표가 빠져 9개 데이터소스에서 관계 1개만 나왔다.

- Oracle: 원천 표 정보 읽기가 아예 없었다(PostgreSQL · MySQL 만). oracle_fdw 의 `IMPORT FOREIGN SCHEMA` 가 기본 키 열에 `key 'true'` 를
  붙이므로 키는 왕복 없이 읽고, 종류는 `ALL_OBJECTS`(질의 외부 테이블, 되돌리는 하위 트랜잭션)에서, 이름은 가져오기처럼 접는다.
- MySQL(og_mysql_fdw): 새 서버에서 처음 만든 데이터소스만 비었다. 커넥터 판별 질의가 읽기 전용 SPI 라 문장 시작 때 스냅숏을 보고, 방금 만든
  서버를 못 봐 mysql_fdw 꼴 옵션으로 외부 테이블을 만들었다(`foreign table option 'table' is required`). 읽기-쓰기 SPI 로 바꿈.

고친 뒤 9개 데이터소스에서 관계 5개(모두 정답), 틀린 것 0(verify.md).

## 백그라운드 프로젝트의 보관 암호 (D18)

```mermaid
sequenceDiagram
  participant MCP as MCP 클라이언트
  participant Open as 열린 프로젝트 (메인 프로세스, safeStorage)
  participant GW as 게이트웨이 (mcp-gateway.js)
  participant W as 워커 — 열리지 않은 프로젝트 (worker.js, Node)
  MCP->>Open: tools/call (project = 그 프로젝트)
  Open->>GW: 전달
  GW->>W: fork (OG_WORKER secrets: true)
  W->>GW: { type: secret, id, name: app/secrets }
  GW->>Open: secretFor(워커의 프로젝트 id, name)
  Open-->>W: { type: secret-reply, id, value } (그 워커의 채널로만)
  W->>W: PostgreSQL 시작 · SHOW CREDENTIALS → ds/<이름> 마다 같은 길로 받아 커넥터 파일(0600)
  W-->>MCP: 원천을 읽은 답
```

- 묻는 쪽은 그 앱이 포크한 워커뿐이다 — 포크 채널은 그 자식 프로세스만 가진다. 답하는 쪽(`secretFor`)은 **게이트웨이가 기록한 워커의 프로젝트
  id** 를 쓰고 메시지에 적힌 것은 보지 않는다. 그 프로젝트 폴더의 `credentials.json` 에 있는 이름(`app/secrets`, `ds/<데이터소스>`)만, 이 프로세스의
  safeStorage 로 풀어 그 채널로 돌려준다. 값은 기록하지 않는다(`desktop.log` · `project.log` 에 없음을 E2E 가 확인).
- 워커의 보관자는 읽기만 한다(`credentials.js` `remote`): 받은 값은 메모리에만 두고, `secrets.json` 을 만들지 않으며, 새 암호를 보관하지 않는다.
  예제 데이터소스는 워커의 포트가 달라 다시 등록되는데, 이미 보관된 참조가 바로 그 암호일 때만 그 참조를 다시 쓴다. 원천 커넥터가 읽는 파일은
  열린 프로젝트와 같은 실행 중 파일(0600)이고 워커가 멈출 때 지워진다.
- 서버 모드의 워커는 `secrets` 를 받지 않는다 — 전과 같이 자기 폴더의 `secrets.json`(서버에는 키체인이 없음).

## 고르지 않은 안

- 엔진 패치를 손으로 합친 `sources/` 를 그대로 커밋 — 다음 원천 갱신 때 다시 만들 수 없다. 패치 열을 다시 만들고 스냅숏 스크립트로 만듦.
- main 의 패치 번호 중복(0004 · 0003 · 0006 · 0008 · 0012 · 0014 · 0015 둘씩)을 정리 — 0.1.4 로 나간 이름이라 그대로 두고, 가지 것만 뒤에 붙임.
- Windows 에서 oracle_fdw 를 소스로 빌드해 `password_file` 패치 — MSVC 빌드 · Instant Client SDK 가 필요해 이번 범위를 넘음.

## 남은 위험

- CI 세 판(arm64 · Intel · Windows)을 이번에 돌리지 못했다(계정 결제). macOS arm64 패키지는 이 PC 에서 만들어 E2E 를 돌렸다.
- 예제 데이터소스가 포트가 바뀔 때마다 다시 등록되면서 그 위의 가상 노드(예제 원천 위에 사람이 만든 것 포함)가 지워진다 — 0.1.4 부터 있던 동작이고,
  열린 프로젝트와 백그라운드 워커의 포트가 달라 백그라운드로 돌 때마다 일어난다. 사용자 원천 위의 가상 노드는 그대로다.
- 조향(e2e-steering)과 골든 퀘스천 제안 화면은 실제 CLI 턴이 필요해 이번에 화면으로 돌리지 않았다(단위 시험 통과).
