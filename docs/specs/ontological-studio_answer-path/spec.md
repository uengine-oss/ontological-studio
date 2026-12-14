# 답변 경로 — 지도와 판정 한 번, 원천 SQL, 작업 메모 (answer-path)

## Purpose

질의 에이전트가 수치 질문 하나에 도구를 네다섯 번 부르던 것을 줄인다. 예전 지도(`graph://schema`)는 클래스 30여 개에서 5만 자를 넘어 에이전트가
파일로 빼 두고 다시 읽었고, 판정·열 정보는 따로 받아야 했으며, 데스크톱에는 원천 SQL 경로가 없어 SQL 도구가 늘 501 로 실패했다. 이 스펙은
- 한 줄짜리 요약 지도와, 그 지도에 판정과 판정이 가리키는 클래스의 열 설명을 붙여 **한 번에** 주는 도구,
- 데이터소스의 원천 표를 읽기 전용으로 읽는 SQL 경로와, 실패했을 때 고칠 단서·그래프로 이어 갈 길을 주는 구조화된 결과,
- 답하는 모드에서 에이전트가 도구 사이에 쓴 작업 메모를 답에서 떼어 진행 줄로만 보이는 것,
- 이 순서로 답하게 하는 질의 스킬의 규칙
을 정한다. 단순 집계는 도구 **두 번**(지도+판정 → SQL 또는 Cypher)으로 끝나는 것이 목표다.

> **읽기 전용 경로의 구현 위치 (결정 2026-11-15, 반영)**: 원천 SQL 을 읽기 전용으로 실행하는 장치는 엔진 안(Bolt 뒤)에 있다 —
> 데이터 패브릭 문장 `QUERY FABRIC <SELECT>`(엔진 패치 `0010`). 데스크톱 셸의 브리지(`src/main/source-sql.js`, `text2sql/direct-sql`)는
> 그 문장을 Bolt 로 보내고 답을 text2sql 모양으로 돌려줄 뿐 PostgreSQL 에 붙지 않는다. 아래 「원천 SQL 은 읽기 전용 한 문장」 요구사항은
> 장치와 무관하게 쓴다. 실패 종류 ↔ 응답 코드 표는 지금의 표면(text2sql 호환 HTTP) 기준이다.

### Requirement: 요약 지도는 클래스·관계를 한 줄씩, 2만 자 안에

`ontology_graph_schema()`(MCP 리소스 `graph://schema/compact`)는 발행된 온톨로지를 클래스 한 줄, 관계 한 줄로 줘야 한다(SHALL):

    이름 | 바인딩 · sql <FROM 에 쓸 표> | key <키> | 설명 | syn: 동의어 | props: 속성:타입(원천 열이 다르면 속성=열)
         | state: 참/거짓·상태 속성(값 목록) | dates: 날짜 속성 (설명) | where: 늘 걸리는 조건 | behaviors: N
    From -NAME-> To on 자식 열 = 부모 열

- `sql` 은 원천 스키마가 있으면 `스키마.표`, 없으면 `데이터소스.표`. `props`+`state`+`dates` 가 그 표의 열 전부여야 한다(SHALL, 개인정보 열 제외)
  — 단순 집계 SQL 은 이 줄만 보고 쓸 수 있어야 한다.
- 참/거짓(`BOOLEAN`)과 이름·설명이 상태를 말하거나 값 목록(여덟 개 이하)이 있는 문자열 속성은 `state`, 날짜·시각은 설명과 함께 `dates` 로 따로
  둬야 한다(SHALL). 설명이 이름을 띄어 쓴 것뿐이면 싣지 않는다. 타입은 짧게(int·num·str), 참/거짓·날짜는 대문자.
- 응답에 `legend`, `state_hint`(상태는 state 의 속성으로, 기간은 dates 의 맞는 쌍으로, 단계가 다른 같은 측정값은 질문의 단계로), `detail` 안내,
  `counts`(classes · virtual_classes · relationships)를 실어야 한다(SHALL).
- 직렬화한 크기가 상한(기본 2만 자)을 넘으면 설명·동의어 → `props` 수(키·조인 열을 먼저 남기고 `state`·`dates` 는 그대로) → `state`·`dates` 를 이름만
  넷까지 → 클래스마다 속성 셋·설명 없이, 그래도 넘는 클래스는 이름만, 관계는 남는 자리만큼 — 순으로 줄이고, 줄인 사실을 `truncated` 에, 줄인
  속성 수를 줄 끝 「(+N more — ask with classes=[X])」로 남겨야 한다(SHALL).
- `classes=[…]`(열 개까지, 리소스 `graph://schema/classes/{이름들}`)는 그 클래스들의 상세 — 속성 정의 전체(설명·표본 값·제약, 개인정보 속성은 표본 값
  없음), 원천·키·`reads`, 닿는 관계(설명·조인), behavior 요약(템플릿 없음) — 를 줘야 한다(SHALL). 이름은 대소문자·밑줄을 가리지 않고 동의어로도 찾고,
  못 찾은 이름은 가까운 이름과 함께 `unknown` 에, 열 개를 넘는 것은 `truncated` 에 싣는다. `detail=true` 는 예전 전체 지도 그대로다.
- 발행된 것이 없으면 발행하라는 `note` 를 준다.

#### Scenario: 클래스 40개
- **WHEN** 클래스 40개·관계 80개의 합성 스키마로 요약 지도를 만든다
- **THEN** 2만 자 이하이고, 줄마다 키와 조인 열이 남아 있다

#### Scenario: 예제 온톨로지의 지도
- **WHEN** 「공급망 운영 (예제)」가 발행된 앱에서 `ontology_graph_schema()` 를 부른다
- **THEN** 2만 자보다 훨씬 작고(0010 때 실측 3,282자), `PurchaseOrder` 줄의 `state` 에 `status(OPEN/CLOSED/ON_HOLD)`, `dates` 에 `order_date (발주일)` 이 있다

#### Scenario: 클래스 상세
- **WHEN** `ontology_graph_schema(classes=["shipment"])` 를 부른다
- **THEN** 대소문자가 달라도 `Shipment` 의 상세(속성 설명, 닿는 관계, behavior 요약)가 오고, behavior 의 Cypher 템플릿은 없다

### Requirement: 지도와 판정과 초점을 한 번에

`ontology_graph_schema(question, mentions)` 는 판정(`answerability`, `ontological-studio_answerability` 「판정은 지도 도구 안에서도 한 번에 온다」)을
맨 앞에, 그 판정이 가리키는 클래스(경로 → 덮인 말의 첫 일치·인스턴스 → 상태·측정값·기간 단서 → 조회 후보 순, 넷까지)의 `focus` 를 다음에, 요약 지도를
그 뒤에 줘야 한다(SHALL). `focus` 는 지도 줄에 없는 것만 — 설명이 이름 이상을 말하는 열(값 목록은 여덟까지)과 behavior(이름·설명·매개변수 이름) —
이고 6,000자를 넘지 않아야 한다(SHALL). 열 설명을 읽지 못해도 지도와 판정은 준다. `ontology_get_datasource_schema` 는 지도·`focus` 에 없는 것(behavior
매개변수, 열의 뜻)이 필요할 때만 부르는 도구라고 설명돼야 한다(SHALL).

#### Scenario: 골든 퀘스천을 한 번의 지도 호출로
- **WHEN** "3일 넘게 늦어진 입고 선적은 어느 협력사 건이야?" 를 `mentions=["입고 선적", "협력사"]` 와 함께 지도 도구에 준다
- **THEN** 응답은 `answerability`(상태 `answerable`) → `focus`(경로의 클래스들의 열 설명, 선적의 behavior `late_inbound_shipments` 포함) → 요약 지도 순이다

### Requirement: 원천 SQL 은 읽기 전용 한 문장

Studio 의 SQL 도구(`ontology_query_datasource_sql`, 개체 찾기, 품질 점검)가 보내는 문장은 데이터 패브릭이 원천 표를 들여온 외부 테이블 위에서만 실행돼야
한다(SHALL). 원천에 새 연결을 열지 않고, 패브릭 커넥터가 가진 자격으로 읽는다. 장치가 어디에 있든 다음을 지켜야 한다(SHALL):
- **한 문장, 조회만**: `SELECT` 또는 `WITH` 로 시작하는 한 문장. 세미콜론으로 이은 둘째 문장, 쓰기 낱말(INSERT · UPDATE · DELETE · MERGE · TRUNCATE ·
  DROP · ALTER · CREATE · GRANT · REVOKE · COPY · CALL · EXEC · EXECUTE · LOAD · INTO), 맞지 않는 괄호·닫히지 않은 문자열·주석은 실행 전에 거절한다.
  문자열·따옴표 이름·주석 안의 낱말은 세지 않는다.
- **쓰기가 두 겹으로 막힌다**: 읽기 전용 트랜잭션에서 실행하고 늘 되돌리며(데이터를 바꾸는 `WITH` 는 하위 질의로 감싸 막음), 실행하는 역할은 슈퍼유저가
  아니고 로그인할 수 없고 암호가 없으며 어느 역할에도 속하지 않고 데이터소스 외부 테이블의 SELECT 권한만 가진다(새 데이터소스·다시 들여온 표는
  나타날 때마다 부여). 문장 안에서 다른 역할로 바꿀 수 없다.
- **데이터소스 표 말고는 아무것도**: 데이터소스 외부 테이블이 아닌 관계(카탈로그 `pg_*`·`information_schema`, 엔진의 `og_catalog`·`og_data`, 로컬 표)와
  `pg_*`·`og_*` 함수는 거절한다(중첩 질의 안에서도). 엔진 내부로 가는 일반 SQL 통로가 되지 않는다.
- **시간 제한**: 문장마다 시간 제한(기본 60초, `SOURCE_SQL_TIMEOUT_SECONDS`) — 요청은 그보다 짧게만 청할 수 있다. 넘으면 그 문장을 실제로 취소한다.
- **크기 제한**: 행 상한(기본 1,000, `SOURCE_SQL_MAX_ROWS` — 넘으면 `truncated: true`), 결과 전체 64 MB 상한(넘으면 받기를 멈추고 거절).
- **부른 쪽이 떠나면 멈춘다**: 요청이 끊기면 문장을 취소한다.
- 값은 숫자는 숫자로(15자리를 넘는 정수·소수는 문자열), 날짜는 원천의 글자 그대로 돌려준다. 이름을 한정하지 않은 표는 요청한 데이터소스의(없으면
  모든 데이터소스의) 표에서 찾는다.
- 이 컴퓨터 안에서 JSON 으로 부른 요청만 받고, 웹 페이지가 보낸 요청(`Origin`·`Sec-Fetch-Site` 가 붙은 것 — 이 앱 origin 의 `/apps/` 포함)은
  받지 않는다. 그 밖의 SQL(MindsDB 문장 등)은 여전히 받지 않는다.
- **이 실행의 토큰 아래에서만**: 데스크톱 앱은 켤 때마다 무작위 토큰을 만들어 Studio 백엔드에 주는 SQL 주소(`TEXT2SQL_BASE_URL` =
  `…/fabric-bridge/k/<토큰>`)에만 싣고, 그 아래로 온 요청만 SQL 경로로 받아야 한다(SHALL). 토큰이 없는 경로(`/fabric-bridge/text2sql/direct-sql`,
  SPA 의 `/api/gateway/text2sql/direct-sql`)와 틀린 토큰은 404 다. 백엔드는 고치지 않는다(주소에 토큰이 들어 있을 뿐).

실패는 종류마다 구별돼야 한다(SHALL). 지금의 표면(text2sql 호환 HTTP, 본문 `error_message` 에 원인, 원천 오류면 `code`·`position`):

| 실패 | 응답 |
|---|---|
| 문장 거절(한 문장 SELECT/WITH 아님, 쓰기 낱말, 괄호·문자열·주석), 잘못된 데이터소스 이름, 문장 자체의 DB 오류(SQLSTATE) | 400 |
| 이 컴퓨터 밖에서 부름 · 웹 페이지가 부름 · 데이터소스 외부 테이블이 아닌 것을 읽거나 `pg_*` 함수를 부르려 함(권한, 42501) | 403 |
| 없는 데이터소스 · 이 실행의 토큰이 없거나 틀린 경로 | 404 |
| POST 아님 | 405 |
| 시간 제한 초과(57014 또는 마감) | 408 |
| 결과가 64 MB 를 넘음 | 413 |
| JSON 아님 | 415 |
| 부른 쪽이 떠남 | 499 |
| 그 밖의 SQL(MindsDB 문장 등) | 501 |
| 외부 테이블 뒤의 원천이 실패(08·HV) | 502 |
| 경로가 없음 · 엔진이 `QUERY FABRIC` 을 모름 · 원천이 로그인을 거절(28) · 연결 과다(53) · 종료 중(57P) · 데이터소스 목록을 못 읽음 · 응답 없음 | 503 |

Studio 백엔드는 4xx 의 원인 문장을 그대로 실어야 하고, 5xx·404·405·연결 실패는 「경로를 쓸 수 없음」으로 읽어야 하며, 서버가 문장을 끝낼 시간보다
조금 더(시간 제한 + 5초) 기다리고, 서버의 `truncated` 표시를 믿어야 한다(SHALL).

#### Scenario: 데이터소스 표를 SQL 로 읽는다
- **WHEN** 원천 SQL 경로에 두 데이터소스의 외부 테이블을 잇는 `SELECT … GROUP BY …` 한 문장을 보낸다(이름을 한정한 표와 한정하지 않은 표 모두)
- **THEN** 행과 열 이름이 text2sql 과 같은 모양으로 오고, 수치는 숫자로, 날짜는 원천의 글자 그대로 온다

#### Scenario: 쓰기 문장
- **WHEN** `DELETE FROM erp.supplier` 나 `SELECT 1; DROP TABLE x` 를 보낸다
- **THEN** 실행 전에 400 으로 거절되고 원천은 바뀌지 않는다
- **AND** 검사를 지나는 문장이라도(예: 함수로 쓰기를 꾀함) 읽기 전용 트랜잭션과 역할 권한이 쓰기를 막는다

#### Scenario: 토큰 없이 부른다
- **GIVEN** 실행 중인 앱(백엔드의 `TEXT2SQL_BASE_URL` 은 `…/fabric-bridge/k/<토큰>`)
- **WHEN** 이 컴퓨터의 다른 프로그램이 토큰 없이, 또는 틀린 토큰으로 SQL 경로에 SELECT 를 보낸다
- **THEN** 404 다
- **AND** 같은 문장을 토큰 아래로 보내면 답하고, 토큰 아래라도 `Origin` 을 단 요청은 403 이다

#### Scenario: 끝나지 않는 문장
- **WHEN** 시간 제한을 넘는 문장을 보낸다
- **THEN** 408 이 오고, 그 문장은 데이터베이스와 원천 양쪽에서 멈춰 있다

### Requirement: SQL 이 실패하면 고칠 단서와 그래프로 이어 갈 길을 준다

`ontology_query_datasource_sql` 이 원천에서 실패하면 예외가 아니라 결과로 `status`(`sql_failed` — 문장이 실패, `sql_unavailable` — 경로가 없거나 꺼짐),
`error`(원문 그대로), `sql`, 그 문장이 읽은 표의 `classes`, `next: {tool: "ontology_graph_cypher", classes, hint}` 를 줘야 한다(SHALL). `hint` 는 같은
클래스를 Cypher 로 MATCH 해 이어 가라고(가상 노드 위 클래스는 원천을 그 자리에서 읽는다), 문장이 실패한 경우엔 SQL 을 고쳐도 된다고 말하고, 영어
모드면 영어다. 문장이 실패했으면 원천 오류에서 한 번에 고칠 단서 `fix` 를 붙여야 한다(SHALL):
- 없는 열 → 가까운 열 이름(밑줄을 뺀 같은 이름 포함)과, 그 문장이 읽은 표들의 실제 열 `columns`(개인정보 열 제외, 「속성 이름이 아니라 열 이름」)
- GROUP BY 누락 → 그 열을 GROUP BY 에 넣거나 집계로 감싸라
- 없는 표 → 가까운 바인딩 표 이름, 「지도의 `sql` 이름을 그대로」
- 타입이 안 맞는 비교·없는 함수·형식이 안 맞는 값·문법 오류 → 형 변환·표준 함수·값 형식·PostgreSQL 문법 안내
바인딩 검사가 실행 전에 거절한 문장도 `error` 와 고칠 방법(`fix`)을 줘야 한다(SHALL). 실패를 「데이터가 없다」로 바꾸지 않는다.

#### Scenario: 틀린 열 이름
- **WHEN** 바인딩된 표의 열 `issuedquantity` 를 `issued_quantity` 로 잘못 써서 SQL 을 보내고 원천이 "column does not exist" 로 답한다
- **THEN** `status: sql_failed` 와 함께 `fix` 가 가까운 열 `issuedquantity` 를 들고, `columns` 에 그 표의 실제 열(이름:타입)이 있으며, `next.tool` 은 `ontology_graph_cypher` 다

#### Scenario: SQL 경로가 없다
- **WHEN** 원천 SQL 경로가 꺼져 있거나 응답하지 않는다
- **THEN** `status: sql_unavailable`, `next.tool` 은 `ontology_graph_cypher` 이고 `next.classes` 에 그 문장이 읽던 클래스가 있다

### Requirement: 바인딩된 표만 — 문장을 낱말로 읽어 판단한다

SQL 도구·behavior 템플릿의 표 허용 검사는 문장을 PostgreSQL 이 읽는 대로 낱말로 잘라(문자열 `'…'`·`E'…'`·`$태그$…$태그$`, 큰따옴표 이름, 주석,
`{{자리}}`) 질의 안의 FROM·JOIN 자리에서만 표를 읽어야 한다(SHALL). `EXTRACT(YEAR FROM d)`·`SUBSTRING(x FROM 1)`·`TRIM(… FROM …)`·`OVERLAY`·
`IS DISTINCT FROM`·`LATERAL`·`ROWS FROM (…)`·하위 질의 별칭·CTE 이름은 표가 아니다. FROM 자리의 함수는 집합을 돌려주는 안전한 함수(`unnest`·
`generate_series`·JSON 펼치기 …)만 허락하고, 문장 어디서든 SQL 문자열을 실행하거나 다른 DB·서버 파일에 닿는 함수(`query_to_xml`·`dblink`·
`pg_read_file`·`lo_import` …)는 거절해야 한다(SHALL). 바인딩 밖의 표는 표마다 가까운 바인딩 표와 그 클래스를 들어 거절하고(SHALL), 낱말로 자를 수
없는 문장은 예전 패턴으로 읽어 더 많이 거절하는 쪽으로 떨어진다.

#### Scenario: 날짜에서 연도를 뽑는 집계
- **WHEN** `SELECT EXTRACT(YEAR FROM order_date) AS y, sum(amount_usd) FROM erp.purchase_order GROUP BY 1` 을 보낸다
- **THEN** `order_date` 는 표로 읽히지 않고 문장은 허락된다

#### Scenario: 함수로 표 검사를 건너려 한다
- **WHEN** FROM 자리나 SELECT 목록에 `query_to_xml('select …', …)` 을 쓴다
- **THEN** 실행 전에 거절되고 그 이유가 함수 이름과 함께 온다

### Requirement: 이름 찾기는 SQL 이 안 되면 그래프로 찾는다

개체 찾기(`ontology_resolve_entity`)의 원천 단계에서 SQL 경로가 없거나 그 문장이 실패하면, 같은 원천을 그 클래스의 가상 노드로(Cypher, 이름·키 열의
부분 일치) 읽어야 한다(SHALL). 그렇게 찾은 후보는 `via: graph` 로, SQL 오류는 함께 기록한다. 가상 노드가 없거나 그래프 조회도 실패하면 예외 없이
그 오류를 단계 기록에 남겨야 한다(SHALL) — 실패를 후보 0건으로 삼키지 않는다. SQL 이 답하면 그래프에는 묻지 않는다.

#### Scenario: SQL 경로 없이 이름을 찾는다
- **WHEN** 원천 SQL 경로가 없는 채로, 표에서 올린(가상 노드 위) 클래스의 인스턴스를 이름으로 찾는다
- **THEN** 가상 노드에서 그 이름이 후보로 오고, 단계 기록에 `via: graph` 와 SQL 오류가 있다

### Requirement: 답하는 모드에서 도구 앞의 글은 작업 메모, 답은 마지막 메시지

답하는 모드(`answer`·`answer_nods`·`act`)에서 바깥 CLI 에이전트가 **도구를 부르기 전에** 쓴 글은 작업 메모로 떼어 SSE `status`(300자까지)로 보내야
하고, 답은 그 턴의 마지막 메시지 하나여야 한다(SHALL) — 스트림의 `done.text` 와 대화 기록에 저장되는 답 모두. 질의 화면은 작업 메모를 턴이 진행
중인 동안에만 답 위의 한 줄(기울임, 툴팁 「작업 메모」, `data-testid="agent-status-line"`)로 보여야 하고, 답에는 넣지 않아야 한다(SHALL).
구축 모드는 진행 설명이 곧 기록이므로 예전처럼 모두 남긴다.

#### Scenario: 영어 작업 메모가 답 앞에 붙지 않는다
- **WHEN** 에이전트가 "Both are materialized; Cypher aggregation in graph." 라고 쓰고 도구를 부른 뒤 한국어 답을 낸다
- **THEN** 그 영어 문장은 진행 중에 진행 줄로만 보이고, 끝난 답과 저장된 대화에는 한국어 답만 있다

### Requirement: 답의 모양 확인 — 판정이 요구한 것은 답에, 「첫 줄:」은 첫 줄에

판정(`ontology_check_answerable`, 지도+판정 `ontology_graph_schema`)은 답에 꼭 들어갈 것을 `answer_shape` 로 실어야 한다(SHALL, 백엔드 패치 0017):
`lines`(답의 「첫 줄:」·「근거 줄:」) 와 `required` — 단계 말이 없는 같은 측정값의 단계마다 값(`each_stage`, `stages`), 금액과 수량으로 갈리는
순위의 금액 기준·수량 기준(`both_bases` — 언제 요구하는지는 아래 「순위의 기준」, 전체 행에서 매기는지는 「두 기준은 각각 전체 행에서」), 기간의 날짜 쌍(`date_pair`, `pair`). 답하는 모드(`answer`·`answer_nods`·`act`)의 CLI 턴이 끝나면
백엔드는 그 턴의 판정 도구 결과에서 `required` 를 모아 마지막 답을 보고, 빠진 것이 있으면 같은 대화를 이어 **한 번만** 고쳐 쓰게 해야 한다(SHALL,
진행 줄 「답 확인: …」, `AGENT_ANSWER_SHAPE_CHECK=0` 이면 끔, 구축 모드는 하지 않음). 고친 답도 모자라면 그대로 둔다.

단계마다·두 기준은 판정이 「첫 줄:」이라고 한 줄이므로 **답의 첫 줄**(글자나 숫자가 있는 첫 줄 — 빈 줄·`---`·코드 울타리·표의 `|---|` 는
건너뜀)에서 찾아야 한다(SHALL, 백엔드 패치 0018). 제목·머리말·도입 문장("Biggest depends on the basis:", "기준에 따라 다릅니다.") 뒤 둘째 줄에
둔 답, 기준 하나씩 두 줄에 나눈 답은 모자란 답이다. 답 어딘가에는 있지만 첫 줄에 없으면 고쳐 쓰게 하는 말이 「첫 줄로 옮기기 · 그 앞에 제목·머리말·
도입 문장을 두지 않는다」를 말해야 한다(SHALL, `where: "first_line"`). 날짜 쌍은 근거 줄이라 답 어느 줄에 있어도 된다. 판정의 `answer_shape.rule`
과 질의 스킬(`ontologic-agentic-rag` 1.5.1 「답의 모양」, `ontology-answer` 1.1.1)도 첫 줄 앞에 머리말을 두지 말라고 말한다.

#### Scenario: 머리말 뒤에 둔 두 기준
- **GIVEN** 판정이 `both_bases` 를 요구한다("Who is our biggest client?")
- **WHEN** 에이전트의 마지막 답이 "Biggest depends on the basis:" 다음 줄에 「By amount: … · by orders: …」를 둔다
- **THEN** 백엔드는 같은 대화를 이어 한 번 고쳐 쓰게 하고, 그 지시는 첫 줄로 옮기고 머리말을 두지 말라고 말하며, 고친 답이 턴의 답이 된다

#### Scenario: 첫 줄에 있으면 그대로
- **WHEN** 답의 첫 줄이 「**By amount: Bramble Tools (1,155) · by orders: Aster Foods (4)**」이고 날짜 쌍은 다음 근거 줄에 있다
- **THEN** 고쳐 쓰기는 없다(턴은 한 번)

### Requirement: 순위의 기준 — 금액과 수량으로 실제로 갈릴 때만 두 기준 (0019·0020·0021)

판정(`ontology_check_answerable`, 지도+판정 `ontology_graph_schema`)의 `ranking` 은 질문에 순위의 기준이 명시되지 않은 순위에만 실려야 하고, 두 기준
(`ambiguous: true`, `answer_shape.both_bases`)은 금액과 수량으로 실제로 갈리는 순위에만 요구해야 한다(SHALL). 5회차의 규칙은 순위 말만 보면 기간·개수·
이름으로 명시한 측정값에도 두 기준을 요구했다. 규칙은 다음과 같다(LLM 없음, 결정적):

- 질문이 금액 말(amount · revenue · spend · cost · 매출 · 금액 …)로 기준을 말하면 `ranking` 이 없다.
- 기간 말과 순위 말이 함께 있으면(「highest lead time」·「longest delivery time」·「지연이 가장 긴」) 기간을 기준으로 매기는 순위다 — `basis: "duration"`,
  `aggregate: "average"`, `ambiguous: false`. 주체(공급처·고객·운송사 …)마다 행이 여럿이면 **평균** 기간으로 매기고 근거 줄에 「평균」이라고 밝히도록
  `rule` 이 지시해야 한다(SHALL). 두 기준은 요구하지 않는다.
- 무엇의 개수로 매기는 순위 — 「the most <개체>」·「the largest number of <개체>」·「가장 많은 <개체>」의 <개체>가 클래스로 닿으면 `basis: "count_distinct"`,
  `entity`(그 클래스), `key`(그 클래스의 키), `ambiguous: false` — 그 키의 `COUNT(DISTINCT …)` 로 매기며 금액·수량의 두 기준을 적용하지 않는다(0021, 「which <장소> has
  the most <개체>」도). 질문이 그 말 외에 금액 말을 쓰면 내지 않는다. 0020 까지는 이 순위에 `ranking` 이 없었다.
- 수량·건수 말(quantity · units · how many · 몇 건 …)과 질문이 측정값을 이름으로 명시한 순위(덮인 말의 첫 일치가 수치 속성 — 「largest by floor area」)에는
  `ranking` 이 없다 — 그 기준 하나만 적용한다.
- 빈도 말(most common · most popular · frequent · how often · 가장 흔한 · 자주 · 인기 …)이나 장소 말(country · region · state · city · town · continent ·
  국가 · 나라 · 지역 · 도시 · 대륙 …)이 있거나, 덮인 말의 첫 일치가 글 속성(「top payment methods」의 결제 방식)이거나 이름에 장소 단계가 들어 있는 것이면
  `ranking` 이 없다(0020) — 장소의 순위와 글 속성 값의 빈도에는 두 기준을 요구하지 않는다. 질문이 금액·수량을 말하면(「the biggest sales amount」)
  예전처럼 그 기준 하나를 쓴다. 글 속성 값을 세는 방법은 `ontological-studio_answerability` 의 `frequency` 가 정한다.
- 그 밖에 기준 말이 없는 순위 말(biggest · top seller · best seller · 가장 큰 · 상위 …)은 질문의 클래스 → 관계 한 번 → 두 번 순으로 살펴보고, 측정값(키·참조 열이
  아닌 수치 속성 가운데 이름이 금액·단가·수량을 말하는 것)이 처음 나오는 거리에서 기준을 정한다. 금액(또는 단가)과 수량을 **한 클래스가 함께** 가지면(주문 항목·
  송장 항목처럼 항목 단위의 사실) `ambiguous: true` 와 `bases`(금액 열·수량 열)·`answer_shape.both_bases`, 금액 열만 있으면 `basis: "amount"`, 수량 열만
  있으면 `basis: "quantity"` 하나(근거 줄에 「금액 기준」·「수량 기준」으로 밝힌다)를 적용하고, 둘 다 없으면 `ranking` 이 없다.
- `ranking.classes` — 질문의 클래스에서 측정값 클래스까지 거치는 클래스(여섯까지) — 는 `focus` 와 줄인 지도에 그 클래스의 지도 줄 전체로 실려야 한다(SHALL). 관계를 두 번
  건너 도달한 측정값 클래스가 줄인 지도에서 빠져 에이전트가 지도를 한 번 더 요청하는 일을 막는다.

#### Scenario: 금액과 수량으로 갈리는 순위
- **GIVEN** 고객 → 주문 → 주문 항목(금액 `linetotal`·단가 `unitprice`·수량 `quantity`)로 이어지는 합성 주문 초안
- **WHEN** "Who is our biggest client?" 의 판정을 받는다
- **THEN** `ranking` 은 `ambiguous: true`, `classes: ["Order", "OrderPart"]` 이고 `answer_shape.required` 에 `both_bases` 가 있다

#### Scenario: 기간으로 매기는 순위
- **WHEN** 같은 초안에 "Which client has the longest delivery time?" 를 묻는다
- **THEN** `ranking` 은 `basis: "duration"`, `aggregate: "average"`, `ambiguous: false` 이고 두 기준은 요구하지 않는다
- **AND** 답은 고객별 평균 배송 기간으로 순위를 매겨 1위(Bramble Tools, 평균 11.5일)를 제시하고 「평균」이라고 밝힌다

#### Scenario: 무엇의 개수로 매기는 순위
- **WHEN** 같은 초안에 "Which client placed the most orders?" 를 묻는다
- **THEN** `ranking` 은 `basis: "count_distinct"`, `entity: "Order"`, `key: "Order.orderid"` 이고 두 기준을 요구하지 않으며, 답은 주문 건수로 매긴 1위(Aster Foods, 4건)다

#### Scenario: 금액만 가진 클래스
- **GIVEN** 질문의 클래스 자체가 금액 열 하나만 가진 온톨로지
- **WHEN** 기준 말 없이 가장 큰 것이 무엇인지 묻는다
- **THEN** `ranking` 은 `basis: "amount"` 하나이고 두 기준은 요구하지 않는다

#### Scenario: 장소의 순위와 글 속성 값의 순위 (0020)
- **WHEN** 장소 클래스와 거래 클래스가 있는 지어낸 온톨로지에 "Which town is our biggest market?", "Which country is the biggest?", "Which are the top payment methods?" 를 묻는다
- **THEN** 셋 모두 `ranking` 이 없고 `both_bases` 를 요구하지 않으며, 마지막 질문에는 `frequency` 가 있다

#### Scenario: 가장 많은 고객이 있는 나라 (0021)
- **WHEN** 사는 쪽·파는 쪽 온톨로지에 "Which country has the most patrons?" 를 묻는다
- **THEN** `ranking` 은 `basis: "count_distinct"`, `entity: "Patron"`, `key: "Patron.patronid"`, `ambiguous: false` 이고, `geo_level` 의 `columns.country` 의 첫째가 `Town.countryname`, `path` 가 `["Patron", "Town"]` 이다
- **AND** "Which country has the most fee amount from members?" 처럼 금액을 말하면 `count_distinct` 가 아니다

### Requirement: 두 기준은 각각 전체 행에서 매긴다 (0019)

`ambiguous` 순위의 판정 `rule` 과 질의 스킬(`ontologic-agentic-rag` 1.6.0, `ontology-answer` 1.1.2)은 두 기준을 **각각 전체 행에서 따로** 매기도록 — 한
문장에서 기준마다 `RANK() OVER (ORDER BY …)`, 또는 기준마다 `ORDER BY … LIMIT 1` 하위 질의로 — 지시해야 한다(SHALL). 한 기준의 상위 N 안에서 다른
기준의 1위를 고르거나, 한쪽을 「조회하지 않음」으로 남기는 답은 모자란 답이다.

답 확인(`agent_session/answer_shape.py`)은 두 기준이 첫 줄에 있어도, 답에 한 기준을 전체 행에서 매기지 않았다고 밝히는 글 — 「not looked up」·
「not queried」·「among the top 5」·「within the top 3」·「조회하지 않음」·「상위 5개 안에서」 같은 글 — 이 있으면 `both_bases` 를 `where: "all_rows"` 로
모자란 것으로 판정하고, 같은 대화를 이어 **한 번만** 고쳐 쓰게 해야 한다(SHALL). 이 지시는 기준마다 전체 행에서 매기는 방법(기준마다 `RANK() OVER`, 또는
기준마다 `LIMIT 1` 하위 질의)을 안내하고 「전체 행에서 매기지 않은 기준을 다시 조회하세요」로 끝난다(영어 모드면 영어). 첫 줄을 먼저 확인한다 — 두 기준이
첫 줄에 없으면 예전처럼 `where: "first_line"`(또는 `"answer"`)이다. 원천 SQL 도구가 하위 질의 안의 `LIMIT` 을 허용하는 규칙은
`ontological-studio_query-safety` 「SQL 도구의 행 상한」을 따른다.

#### Scenario: 둘째 기준을 첫 기준의 상위 안에서만 매긴다
- **GIVEN** 판정이 `both_bases` 를 요구한다("Who is our biggest client?")
- **WHEN** 답의 첫 줄에 금액 기준 1위와 수량 기준 1위가 있지만, 근거 줄이 수량 기준 1위를 「금액 상위 5개 안에서」 골랐다고 말한다
- **THEN** 백엔드는 `where: "all_rows"` 로 같은 대화를 이어 한 번 고쳐 쓰게 하고, 그 지시는 기준마다 전체 행에서 매기라고 말한다

#### Scenario: 두 기준을 각각 전체 행에서 매긴다
- **WHEN** 답의 첫 줄에 두 기준의 1위가 있고, 근거 줄이 기준마다 전체 행에서 매겼다고 말한다
- **THEN** 고쳐 쓰기는 없다

### Requirement: 질의 스킬의 답하는 순서와 규칙

MCP 경로 질의 스킬(`ontologic-agentic-rag`)은 다음을 따라야 한다(SHALL):
- **순서와 예산** — 질문마다 `ontology_graph_schema(question, mentions)` 한 번, 그다음 수치·집계는 곧바로 `ontology_query_datasource_sql`(`sql` 표가 없는
  저장 클래스는 같은 집계를 `ontology_graph_cypher` 한 번). 단순 집계는 2회, 고치기 한 번까지 3회, 관계를 여러 번 건너는 질문도 5회 안에.
  `ontology_get_datasource_schema` 는 지도·`focus` 에 없는 것이 필요할 때만, `classes=[X]` 는 줄이 잘렸을 때만.
- **SQL** — 한 문장, 결과 행 수 상한은 `limit` 인자로(하위 질의·CTE 안의 `LIMIT` 은 된다 — `ontological-studio_query-safety` 「SQL 도구의 행 상한」), DB 가 집계, 속성과 열이 다르면 열 이름, `where:` 는 SQL 에도 넣고 모집단으로 밝힘, 관계가 없는 행은
  같은 문장의 `LEFT JOIN` 으로 함께 셈, 실패하면 `fix` 를 보고 한 번 고치고 그래도 안 되면 `next` 대로 Cypher.
- **여러 홉은 Cypher** — 세 클래스 이상을 잇는 질문은 판정의 `path` 로 `MATCH`. 이 엔진의 방언: 날짜 차이는 `date(b) - date(a)`(정수 일수),
  `duration.between`·`duration.inDays` 없음, 집계 안 산술·`toInteger`·`CASE`·`OPTIONAL MATCH` 가능(Cypher 도구 설명에도 같은 말이 있다).
- **모집단은 질문이 말한 그대로** — 질문에 없는 조건(연도·상태·상위 N)으로 좁힌 값을 결론으로 내지 않는다. 좁혀야 했다면 가정으로 밝힌다.
- **순위 기준은 정해진 규칙으로** — 매출·판매액·금액·sales·revenue 는 금액(금액 열, 없으면 수량×단가), 몇 개·수량·units 는 수량, 몇 건·건수·how many
  orders 는 행 수. 무엇으로 순위를 매겼는지 답에 적는다. 판정의 `ranking` 이 있으면 그것을 따른다 — `ambiguous` 면 금액 기준 1위와 수량 기준 1위를
  첫 줄에 나란히 제시하고, 두 기준 모두 전체 행에서 따로 매긴다; `basis: "duration"` 이면 주체마다 평균 기간으로 순위를 매기고, 「평균」이라고 밝힌다;
  `basis` 가 금액·수량 하나면 그 기준 하나로 순위를 매기고, 해당 기준을 밝힌다. 장소의 순위·빈도·건수 순위에는 두 기준을 쓰지 않는다. `basis: "count_distinct"` 면 그 개체 키의 `COUNT(DISTINCT …)`(`ranking.key`)로 매기며 금액·수량으로 매기지 않는다.
- **단계 고르기** — 같은 측정값이 업무 단계가 다른 클래스에 있으면 `measure_choices` 의 단계 말·`preferred` 로 고르고 어느 클래스를 썼는지 밝힌다.
  단계 말이 이름이 아니라 동의어·비슷한 말·굴절형으로 덮였어도 같다(`stage_words`·`stage_via`). 단계는 한 흐름의 단계뿐이고, 거래의 반대편에 있는 같은 이름의 측정값은 질문의 꾸밈말이 가리키는 쪽(`side_words`) 하나로 답한다. 질문 글에서 나온 단계 선택(`from_question`)도 같다 — `answer_each` 면 단계마다 나란히 답한다.
- **빈도** — 글 속성 값의 빈도는 값 전체를 센다(`GROUP BY` 그 열, 판정의 `frequency`) — 값을 낱말로 쪼개지 않는다(질문이 낱말을 물을 때만 쪼갠다). 인용한 값으로 거르는 질문(「… for 'X'」)은 빈도가 아니라 그 값으로 거른 집계다.
- **기록에 바로 있는 측정값** — 질문이 가리킨 기록에 바로 있는 금액·수량 열은 그대로 쓴다(판정의 `direct_measures`). 다른 클래스의 항목을 더해 다시 만들지
  않고, 그런 열이 없을 때만 항목에서 구하고 그렇게 구했다고 밝힌다.
- **장소 단계** — 질문에서 이름을 댄 단계의 열로 묶는다(판정의 `geo_level.columns`, 그 열까지 건너는 클래스는 `geo_level.path`). 더 좁거나 넓은 단계
  (`other_levels`)로 바꾸지 않고, 그 단계의 열이 없으면(`columns` 가 빔) 없다고 밝힌다.
- **상태 열** — 참/거짓 상태는 `state_properties` 의 `filter`(지도의 `state:`)로 거르고, 이름이 비슷한 참조 열이 채워졌는지(`IS NOT NULL`)로 짐작하지 않는다.
- **기간** — `durations.suggested_pair` 의 날짜 쌍, 쓴 쌍을 밝힌다.
- **데이터 값은 저장된 그대로** 인용한다(번역하지 않음, 뜻은 괄호에).
- **답은 마지막 메시지 하나** — 도구 앞에 계획·진행 상황을 글로 쓰지 않는다.
- **답의 길이** — 답 전체는 400자 안팎으로 쓰고, 테이블이 꼭 필요한 모양(여러 행·단계마다)일 때만 그보다 길게 쓴다(1.6.0).
내장 도구 경로 스킬(`ontology-answer`)도 상태 열·기간·단계·모집단·순위 기준·저장된 값·방언 규칙을 같은 말로 가져야 한다(SHALL).
현재 버전은 `ontologic-agentic-rag` 1.8.0, `ontology-answer` 1.1.4(0021).

#### Scenario: 예제 온톨로지의 질문들
- **WHEN** 예제 온톨로지에 한국어 질문 여덟·영어 모드 질문 넷을 Claude Code 에이전트로 묻는다
- **THEN** 질문당 도구 호출 중앙값은 2회(1~3)이고, `ontology_get_datasource_schema`·`ontology_check_answerable`·파일 읽기는 한 번도 없으며, 답 앞에 붙은 작업 메모는 0건이다
