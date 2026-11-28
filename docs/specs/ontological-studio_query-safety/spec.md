# 질의 안전 — 문장 시간 제한, 진짜 취소, 에이전트 가두기와 마감 (query-safety)

## Purpose

가상 노드 위의 패턴은 원천 시스템에 보내는 질의다. 관계 하나를 빠뜨린 `MATCH (a:Customer), (b:Shipment) RETURN count(*)` 같은 카티전 곱은
원천이 끝낼 때까지 — 몇 시간이고 — 백엔드와 원천 연결을 붙잡았고, 백엔드를 죽여야 멈췄다. 에이전트 턴은 그 결과를 기다리며 멈춰 있었다.
또 구축 에이전트는 모든 권한을 건너뛴 채 돌아, 앱의 소스를 읽고 웹을 검색하고 사용자의 Claude 메모리에 이 앱에 대해 써 넣었다.
이 스펙은 엔진의 문장 시간 제한과 실제 취소(원천까지), 백엔드의 도구 호출·턴 마감, 에이전트를 세션 폴더와 Studio 도구 안에 가두는 것을 정한다.
세 겹이다: 엔진 제한(기본 2분) < 도구 마감(기본 150초) < 턴 마감(기본 15분).
원천 SQL 도구의 행 상한(하위 질의·CTE 안의 `LIMIT`)도 여기서 정한다(7회차, 백엔드 패치 0019).

### Requirement: 엔진의 문장 시간 제한 `og.statement_timeout`

모든 Cypher 문장과 패브릭 문장(측정·미리보기 포함)은 `og.statement_timeout` 아래에서 돌아야 한다(SHALL). 설정이 없으면 2분이다. 값은 밀리초 숫자
(`120000`) 또는 단위(`ms`·`s`·`min`·`h`·`d`, `'30s'`·`'2min'`)이고 `0` 은 제한 없음이다. 기간이 아닌 값(`'soon'`)은 조용히 바꾸지 않고 오류여야
한다(SHALL). 넘으면 PostgreSQL 의 `statement_timeout` 과 같은 방식으로 취소돼야 하고(SHALL, SQLSTATE 57014 "canceling statement due to statement timeout"),
가상 노드면 postgres_fdw 가 원천 쪽 질의도 취소해야 한다(SHALL). 같은 최상위 문장 안에서 다시 걸어도(PL/pgSQL 반복, 여러 질의를 부르는 액션) 마감을
늦추지 않고, 이미 걸린 더 엄격한 `statement_timeout` 을 느슨하게 하지 않아야 한다(SHALL — 이른 마감이 이긴다). 어느 역할이든 자기 세션·트랜잭션에
설정할 수 있고(`SET og.statement_timeout = '30s'`, `ALTER DATABASE … SET …`), `og_statement_timeout()` 은 지금 제한을 밀리초로 돌려준다.
취소된 다음 문장은 같은 세션에서 자기 제한으로 돌아야 한다(SHALL).

#### Scenario: 카티전 곱이 1초에 끊긴다
- **GIVEN** `og.statement_timeout = '1s'` 와 원천 표 둘(2,000행 · 5,000행)을 읽는 가상 노드
- **WHEN** `MATCH (a:Item), (b:Line), (c:Line) RETURN count(*)` 를 돌린다
- **THEN** 15초 안에 "statement timeout" 으로 취소되고, 원천 쪽에서 일하는 질의가 남지 않으며, 같은 세션의 다음 질의(관계로 이은 count)는 5,000 을 돌려준다

#### Scenario: 더 엄격한 제한은 그대로
- **WHEN** `og.statement_timeout = '10min'`, `statement_timeout = '1s'` 로 같은 카티전 곱을 돌린다
- **THEN** 1초 쪽에서 취소된다

### Requirement: Bolt 에서의 시간 제한과 진짜 취소

Bolt 게이트웨이는 드라이버의 트랜잭션 시간 제한(`tx_timeout`, `Query(…, timeout=…)`·`begin_transaction(timeout=…)`)을 그 트랜잭션의 엔진 제한으로
넘기고, 없으면 게이트웨이 설정 `OG_BOLT_STATEMENT_TIMEOUT`(`300s`·`2min`·`120000`·`0`), 그것도 없으면 엔진 기본(2분)을 써야 한다(SHALL). 제한을 넘은
문장은 `Neo.ClientError.Transaction.TransactionTimedOut` 과, 제한(초)과 고칠 방법(노드마다 라벨, 관계로 패턴을 이음 — 쉼표 패턴은 카티전 곱, 일찍
거르기, LIMIT, 또는 더 긴 시간 제한)을 담은 메시지로 실패해야 하고(SHALL), 세션은 `RESET` 뒤 이어져야 한다(SHALL). 문장은 다음 경우에도 데이터베이스와
원천에서 실제로 멈춰야 한다(SHALL):

| 사건 | Bolt 답 |
|---|---|
| 시간 제한 초과 | `FAILURE Neo.ClientError.Transaction.TransactionTimedOut` |
| 클라이언트가 연결을 닫거나 끊김(드라이버가 이미 PULL 을 보낸 뒤라도) | 답할 곳 없음 — 질의가 멈춤 |
| 실행 중 `RESET` | `FAILURE Neo.TransientError.Transaction.Terminated`, 이어서 `IGNORED`, `SUCCESS` |
| 바깥에서 백엔드 취소(`pg_cancel_backend`) | `FAILURE Neo.TransientError.Transaction.Terminated` |
| 게이트웨이 자체가 죽음 | PostgreSQL 이 2초 안팎에 알아챔(`client_connection_check_interval`, Windows 제외) |

게이트웨이는 엔진이 제한을 넘기고 몇 초(5초) 뒤에도 끝나지 않으면 스스로 취소한다(보조 장치).
게이트웨이는 `OG_BOLT_STATEMENT_TIMEOUT` 을 제 프로세스 환경에서만 읽으므로, 데스크톱 앱은 사용자 설정 파일(`studio.env`)의 값을 게이트웨이를 띄울 때
그 환경에 넣어야 한다(SHALL). 설정이 없거나 비어 있으면 넣지 않는다(엔진 기본 2분). 바꾼 값은 앱을 다시 켜면 반영된다.

#### Scenario: studio.env 의 시간 제한
- **GIVEN** 데이터 폴더의 `studio.env` 에 `OG_BOLT_STATEMENT_TIMEOUT=300s`
- **WHEN** 앱을 켠다
- **THEN** Bolt 게이트웨이 프로세스의 환경에 `OG_BOLT_STATEMENT_TIMEOUT=300s` 가 있다
- **AND** 그 줄이 없거나 비어 있으면 게이트웨이 환경에 그 변수가 없다(앱을 띄운 셸에 있던 값은 그대로 이어진다)

#### Scenario: 드라이버의 시간 제한
- **WHEN** 파이썬 드라이버가 `Query(카티전 곱, timeout=2)` 를 보낸다
- **THEN** 10초 안에 `TransactionTimedOut` 이 오고 메시지에 `og.statement_timeout` 과 "cartesian" 이 있으며, `pg_stat_activity` 에 그 질의가 남지 않고, 같은 세션의 다음 질의는 답한다

#### Scenario: 클라이언트가 사라진다
- **WHEN** 카티전 곱을 실행 중인 클라이언트 프로세스를 강제로 죽인다
- **THEN** 몇 초 안에 그 질의(게이트웨이 쪽과 원천 쪽)가 `pg_stat_activity` 에서 사라진다

#### Scenario: RESET
- **WHEN** 카티전 곱을 보내고 1초 뒤 `RESET` 을 보낸다
- **THEN** 답은 `FAILURE`·`IGNORED`·`SUCCESS` 순이고 남은 질의가 없다

### Requirement: SQL 도구의 행 상한 — 하위 질의·CTE 안의 LIMIT 은 그대로, 맨 바깥은 항상 상한 아래 (0019)

에이전트가 쓴 원천 SQL(`ontology_query_datasource_sql` — 바인딩 검사를 거치는 경로와 거치지 않는 경로 모두)의 결과 행 수 상한은 언제나 시스템이 정한 값
이어야 한다(SHALL): `limit` 인자와 `DATASOURCE_MAX_ROWS` 가운데 작은 값(`effective_limit`, behavior 는 그 `max_rows` 까지). 호출한 쪽이 문장 안에 쓴 `LIMIT`
으로 그 상한을 넘길 수 없어야 한다(SHALL). 이 범위에서 문장을 거절하지 않고 다음과 같이 처리한다(`datasource_exec.cap_rows`):

- 괄호 안 — 하위 질의·CTE 본문·괄호로 묶은 `UNION` 가지 — 의 `LIMIT` 은 그대로 둔다(각 기준의 상위 N, 「기준마다 `ORDER BY … LIMIT 1`」). 맨 바깥에
  `LIMIT <상한>` 을 붙인다.
- 맨 바깥 문장 끝이 `LIMIT n` 하나면 `LIMIT min(n, 상한)` 으로 바꾼다(순서·뜻 그대로).
- 맨 바깥의 그 밖의 행 절 — `LIMIT … OFFSET …`, `OFFSET` 만, `FETCH FIRST … ROWS ONLY`, `LIMIT ALL` — 은 문장 전체를 하위 질의로 감싸
  (`SELECT * FROM (<문장>) AS capped_rows LIMIT <상한>`) 상한을 적용한다.
- 문자열(`'LIMIT 5'`)·따옴표 이름(`"limit"`) 안의 낱말은 절이 아니다.
- 바인딩된 테이블만 허용하는 검사(`ontological-studio_answer-path`)는 하위 질의 안에서도 동일하게 적용한다.

behavior 의 SQL 템플릿은 맨 바깥 상한을 시스템이 붙이므로, 맨 바깥의 `LIMIT`·`FETCH` 만 「SQL 템플릿의 맨 바깥에 LIMIT을 넣을 수 없습니다」로 거절하고
하위 질의 안의 `LIMIT` 은 받아야 한다(SHALL). 엔진의 `QUERY FABRIC` 행 상한(`max_rows`, 기본 1,000)은 이와 별개로 유지한다. 에이전트가 보는 도구 설명과
질의·구축 스킬의 참조 글은 「결과 행 수 상한은 `limit` 인자로 — 하위 질의·CTE 안의 `LIMIT` 은 된다」고 말한다.

#### Scenario: 기준마다 LIMIT 1 하위 질의 둘
- **WHEN** 답하는 에이전트가 SQL 도구에 `SELECT (SELECT … ORDER BY sum(op.linetotal) DESC LIMIT 1) AS by_amount, (SELECT … ORDER BY sum(op.quantity) DESC LIMIT 1) AS by_quantity` 한 문장을 보낸다
- **THEN** 거절되지 않고 `status: ok` 로 두 기준의 1위가 한 행에 온다(합성 주문 초안: `Motor L` · `Belt XS`), 실행된 문장의 끝에는 `LIMIT <상한>` 이 붙어 있다

#### Scenario: 상한보다 큰 바깥 LIMIT
- **WHEN** 문장 끝에 상한의 열 배인 `LIMIT` 을 쓴다
- **THEN** 실행되는 문장의 끝은 `LIMIT <상한>` 이다 — `LIMIT 1` 처럼 상한보다 작으면 그대로다

#### Scenario: 바깥 OFFSET
- **WHEN** `SELECT clientid FROM orderparts ORDER BY clientid LIMIT 5 OFFSET 5` 를 보낸다
- **THEN** 문장은 `SELECT * FROM (…) AS capped_rows LIMIT <상한>` 으로 감싸여 실행된다

#### Scenario: behavior 템플릿
- **WHEN** behavior 템플릿에 `SELECT * FROM (SELECT productid FROM orderparts ORDER BY quantity DESC LIMIT 3) t` 와 `SELECT productid FROM orderparts LIMIT 3` 을 준다
- **THEN** 앞의 것은 허용하고, 뒤의 것은 「맨 바깥」을 명시하는 오류로 거절된다

### Requirement: 에이전트는 세션 폴더와 Studio 도구 안에서만 돈다

Claude Code 로 도는 구축·질의 에이전트 턴은 기본으로 갇혀야 한다(SHALL):
- 작업 폴더는 세션 폴더이고 권한 모드는 `acceptEdits` — 작업 폴더(와 `AGENT_CLI_ADD_DIRS` 로 준 폴더) 안의 읽기·편집만 진행되고, 그 밖은 물을 사람이
  없으므로 거절된다(`bypassPermissions` 를 쓰지 않는다).
- Studio MCP 도구만 미리 허락(`--allowedTools mcp__ontology-studio`).
- 명령·코드·웹 도구(Bash · BashOutput · KillShell · KillBash · PowerShell · Monitor · WebSearch · WebFetch)와 사용자의 메모리(`~/.claude/projects/*/memory/**`
  읽기·편집, `~/.claude/CLAUDE.md` 읽기, `~/.claude/**` 편집)와 세션 폴더의 `./.claude/**` 편집은 거절(`--disallowedTools`, 거절 규칙은 어느 모드보다 앞선다).
- 사용자의 설정 파일을 읽지 않는다(`--setting-sources project` — 사용자 허락 규칙·훅·플러그인·CLAUDE.md 가 들어오지 않음), 자동 메모리 끔
  (`--settings {"autoMemoryEnabled": false}`, 환경 `CLAUDE_CODE_DISABLE_AUTO_MEMORY=1`). MCP 설정은 그 턴의 것만(`--strict-mcp-config`).
- 이 플래그들은 프롬프트보다 앞에 오고, 대화를 이어 가는 `--resume` 은 그대로 된다.
가두기는 진단용으로만 끌 수 있어야 한다(SHALL): `AGENT_CLI_CONFINE=0`(`false`·`off`·`no`)이면 예전처럼 모든 권한을 건너뛴다. `AGENT_CLI_SETTING_SOURCES`
로 설정 출처를, `AGENT_CLI_ADD_DIRS`(경로 구분자로 여럿)로 더 쓸 폴더를 줄 수 있다. 데스크톱 앱에서는 `studio.env` 에 적으면 백엔드 환경으로 간다.
Codex 턴에는 Claude 플래그를 주지 않는다. 첨부 문서를 읽는 구축 흐름은 깨지지 않아야 한다(SHALL — 올린 파일은 세션 폴더에 있다).

#### Scenario: 기본으로 갇힌 턴
- **WHEN** 구축 모드 턴이 Claude Code 로 시작된다
- **THEN** 실행 인자에 `--permission-mode acceptEdits`, `--allowedTools mcp__ontology-studio`, Bash·WebSearch·WebFetch 와 메모리 경로를 담은 `--disallowedTools`, `--setting-sources project` 가 있고 `bypassPermissions` 는 없다

#### Scenario: 진단을 위해 끈다
- **WHEN** `AGENT_CLI_CONFINE=0` 으로 턴을 시작한다
- **THEN** `--permission-mode bypassPermissions` 이고 허락·거절 목록이 없다

### Requirement: 도구 호출 마감 — 시간 초과는 결과로, 턴은 이어진다

에이전트의 Cypher 도구(`neo4j_cypher`, `neo4j_cypher_readonly`, `graph_stats`, `behavior_invoke`, `ontology_run_behavior`)와 답변 모드의 MCP 도구 호출은
마감(`AGENT_TOOL_TIMEOUT_SECONDS`, 기본 150초 — 엔진 제한보다 조금 길어 보통은 엔진의 오류가 먼저 온다) 안에 답해야 한다(SHALL). 넘으면 기다리지
않고 도구 **결과**로 `{"error": "시간 초과: …", "timeout": true, "timeout_seconds", "tool", "hint"}` 를 돌려줘야 하고(SHALL), `hint` 는 범위를 좁혀
(시작 노드를 키·값으로 줄이기, LIMIT, 짧은 가변 길이 경로, 이어지지 않은 MATCH 피하기) 다시 하되 같은 질의를 그대로 보내지 말라고 말한다(영어 모드면
영어). 그때 그 호출이 쓰던 Bolt 연결을 닫아 서버가 클라이언트가 떠난 것을 알게 해야 한다(SHALL). 호출 안의 예외는 그대로 올라가고, 호출은 부른 쪽의
문맥(세션 폴더)을 지닌다. `0` 이하는 마감을 끈다. 도구의 이름·설명·매개변수(에이전트가 보는 도구 스키마)는 바뀌지 않아야 한다(SHALL). Studio 백엔드에
붙은 agent-bridge MCP 는 막히는 도구를 이벤트 루프 밖(작업 스레드)에서 돌려, 느린 호출 하나가 백엔드의 다른 요청·스트림을 얼리지 않아야 한다(SHALL).

#### Scenario: 끝나지 않는 Cypher 도구
- **GIVEN** 도구 마감을 짧게 둔다
- **WHEN** 에이전트의 Cypher 도구가 끝나지 않는 질의를 기다린다
- **THEN** 마감에 `timeout: true` 결과가 돌아오고, 그 호출의 Bolt 연결은 닫히며, 턴은 그 결과를 읽고 이어 간다

### Requirement: 턴 마감 — 넘으면 멈추고 스트림이 알린다

에이전트 턴 하나는 마감(`AGENT_TURN_TIMEOUT_SECONDS`, 기본 900초 = 15분, `0` 이하는 끔) 안에 끝나야 한다(SHALL). 넘으면 Studio 스트림이
`error_event`(`code: "turn_timeout"`, `timeout_seconds`, 「이 턴이 시간 제한(15분)을 넘겨 멈췄습니다. 이미 한 작업은 남아 있습니다. 범위를 좁혀 다시
요청하세요.」, 영어 모드면 영어)로 알리고, 바깥 CLI 에이전트의 프로세스(와 그 그룹)를 닫아 사용자가 끝났다고 들은 뒤에도 그래프를 바꾸지 않게 해야
한다(SHALL). 같은 마감이 한 번에 끝나는 호출(`invoke` — MCP `ontology_query`, 브리프 초안)에도 걸려야 한다(SHALL, 예외로 끝남). 프로세스를 닫은
탓의 종료 코드는 원인으로 보고하지 않는다. 멈출 수 없는 백엔드(내장 그래프)에서는 멈추기가 아무 일도 하지 않는다.

#### Scenario: 15분을 넘긴 턴
- **GIVEN** 턴 마감을 짧게 둔다
- **WHEN** 에이전트가 마감 안에 끝나지 않는다
- **THEN** 스트림에 `code: "turn_timeout"` 인 `error_event` 가 오고, 그 턴의 CLI 프로세스가 닫힌다

### Requirement: `sandbox_read` 는 늘 글을 돌려준다

갇힌 CLI 에이전트가 세션 밖 업로드를 읽는 유일한 문인 `sandbox_read(file_path, offset, limit)` 는 저장소 백엔드가 어떤 모양을 주든 글(text)을 돌려줘야
한다(SHALL): `{"content": "…"}` 면 그 내용, `{"content": [줄, …]}` 면 줄을 이은 것, 문자열이면 그대로, 없으면 빈 글. 3,000자를 넘으면 잘라 끝에
`... [truncated]` 를 붙이고, 백엔드가 오류를 주면 `{"error": "…"}` 를 돌려줘야 한다(SHALL). (예전에는 dict 를 그대로 돌려줘 MCP 층이 거절했다.)

#### Scenario: 줄 목록으로 온 파일
- **WHEN** 저장소가 파일을 `{"content": ["첫 줄", "둘째 줄"]}` 로 준다
- **THEN** `sandbox_read` 는 "첫 줄\n둘째 줄" 을 돌려준다
