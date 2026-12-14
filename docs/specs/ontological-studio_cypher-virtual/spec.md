# 가상 노드 위의 Cypher (cypher-virtual)

## Purpose

표에서 올린 클래스(데이터 패브릭 가상 노드)를 질의 에이전트가 Cypher 로 물으면, 에이전트가 흔히 쓰는 꼴이 엔진에서 실패했다 — 날짜 함수가 없고,
`:_Entity:Customer` 가 아무것도 맞히지 못하고, `sum(toInteger(x))`·`sum(a * b)` 가 형 오류로, 목록 자르기·`head()`·`WHERE n:A` 가 문법 오류로, 끝에
라벨이 없는 가상 관계가 "needs both ends labelled" 로, `active = 1` 이 `boolean = integer` 로 실패했고, 형 오류는 Bolt 에서 `DatabaseNotFound` 로 보였다.
클래스가 수백 개가 되자 우산 라벨 `:_Entity` 하나가 PostgreSQL 한도에 걸렸고, Bolt 문장마다 100 ms 가 붙었고, 여러 세션이 함께 스키마를 바꾸면 실패했다.
이 스펙은 엔진(`patches/ontological/0007`~`0009`)이 이것들을 어떻게 다루는지 정한다. 저장 노드에도 같은 꼴이 같은 뜻이어야 한다.
6회차(엔진 패치 0014)에 한 그래프 안의 쓰기, `CALL { … }` 하위 질의, Neo4j 가 가진 함수 몇 개와 형 처리(`id()` 정수, `keys()`·`properties()`,
목록 안의 null, 쓰기를 건넌 참/거짓)를 더했다.
7회차(엔진 패치 0015)에는 두 가상 노드 라벨 사이의 타입 없는 관계 패턴(`-[r]->`, `-[r]-`)과 여러 타입(`[r:A|B]`)이 맞는 가상·저장 관계를 모두 읽게 하고,
잇지 못하는 홉은 0행이 아니라 오류로 거절하게 했다.

### Requirement: 날짜와 기간

`date()`(오늘), `date('2016-01-31')`, `date({year, month, day})`, `datetime()`(지금), `datetime('…')`(그 시각 — 지금이 아님), `localdatetime(…)`,
`duration('P30D')`·`duration({days: 30})`, `timestamp()` 와 필드 `.year` `.quarter` `.month` `.week` `.day` `.ordinalDay` `.dayOfWeek` `.hour` `.minute`
`.second` `.millisecond` `.epochSeconds` `.epochMillis` 가 돼야 한다(SHALL). 날짜 상수는 계획할 때 바뀌어, 가상 노드의 원천 날짜 열과의 비교는 원천으로
내려가야 한다(SHALL, `o.placed >= date('2016-01-01')` → 원천에 `placed >= '2016-01-01'`). `date()`(오늘)와 필드 접근은 행이 온 뒤 엔진에서 계산한다.
`WITH` 를 건넌 날짜 값·`UNWIND` 한 문자열·매개변수(`date($cut)`)·날짜를 문자열로 가진 원천 열도 날짜로 비교된다. 맵의 `year` 키는 키 그대로다.
날짜 ± 기간은 날짜이고, 두 날짜의 차 `date(b) - date(a)` 는 정수 일수다. 날짜가 아닌 문자열(`date('soon')`)은 조용한 null 이 아니라 오류여야 한다(SHALL).
`duration.between`·`duration.inDays` 같은 `duration.*` 함수는 없다(에이전트 도구 설명이 그렇게 알린다).

#### Scenario: 원천 날짜 열 비교
- **WHEN** 가상 노드 `Order` 에 `MATCH (o:Order) WHERE o.placed >= date('2016-01-01') RETURN o.order_id` 를 묻는다
- **THEN** 2016-01-01 이후 주문 셋이 오고, 원천에 보낸 문장에 `placed >= '2016-01-01'` 가 있다

#### Scenario: 날짜 필드와 기간
- **WHEN** `RETURN date('2024-03-01') - duration({days: 1}) AS a, date('2024-01-31') + duration('P1M') AS b` 와 `o.placed.year = 2016` 을 묻는다
- **THEN** `a`·`b` 모두 `2024-02-29` 이고, 연도 조건은 원천 행 가운데 2016년 것만 남긴다

### Requirement: 가상 타입 곁의 우산 라벨

가상 타입 하나 곁에 그 타입이 아래에 놓이지 않은 상위 타입(애플리케이션의 우산 라벨 `_Entity`)이 있으면, 그 라벨은 제쳐 두고 가상 타입으로
읽어야 한다(SHALL) — 노드 패턴, 가상 관계의 양 끝, `WHERE n:_Entity` 모두. 우산 라벨 하나만 쓰면 여전히 그것이 저장한 것을 뜻한다. 우산이 아닌 것 —
없는 라벨, 하위 타입 없는 다른 구체 타입, 두 번째 가상 타입 — 은 여전히 아무것도 맞히지 않고, 가상 관계 위에서는 오류가 아니라 빈 결과여야 한다(SHALL).
`OPTIONAL MATCH` 의 불가능한 홉은 빈 질의가 아니라 null 을 남긴다.

#### Scenario: 우산 라벨을 단 가상 관계
- **WHEN** `MATCH (o:_Entity:Order)-[:PLACED_BY]->(c:_Entity:Customer {name: 'Acme'}) RETURN sum(o.amount)` 를 묻는다
- **THEN** Acme 의 주문 금액 합 12 가 온다

### Requirement: 수 변환과 집계 안의 산술

`toInteger()` 는 수를 0 쪽으로 자르고(2.5 → 2, -2.5 → -2), 수로 읽히는 문자열은 읽고, 그 밖은 null 이어야 한다(SHALL). `toFloat()` 도 같은 규칙,
`toString()` 은 운반된 값의 JSON 철자가 아니라 문자열이다. 정수 열의 `toInteger` 는 그대로 형 변환이라 원천으로 내려간다. 그래서 `sum(toInteger(x))`
가 텍스트 열·`WITH`·`UNWIND`·매개변수 어디서 온 `x` 든 돼야 한다(SHALL).
`WITH`·`UNWIND` 로 건넌 값이나 선언되지 않은 속성처럼 형을 모르는 값은 산술이나 `sum`/`avg` 가 수를 필요로 하는 자리에서 수로 읽어야 한다(SHALL) —
`WITH o RETURN sum(o.qty * o.price)` 와 `WITH o.qty * o.price AS v RETURN sum(v)` 둘 다. 정수끼리는 정수 나눗셈(`7 / 2` 는 3), 나머지는 정확히.
`WITH` 로 건넌 노드는 타입을 지니므로 속성도 제 타입이다. `+` 는 문자열이면 잇고 목록이면 붙인다. 형을 모르는 값의 `min`/`max` 는 수는 값으로,
문자열은 글자로 비교한다. 날짜·기간은 SQL 연산자 그대로다.

#### Scenario: 텍스트 수량 열의 합
- **WHEN** 수량을 `'3'`·`' 4 '`·`'n/a'`·`'5.8'`·null 로 가진 원천 텍스트 열에 `sum(toInteger(l.qty_text))` 를 묻는다
- **THEN** 12 가 오고(5.8 → 5, n/a → null) 오류가 없다

#### Scenario: WITH 뒤의 집계 안 산술
- **WHEN** `MATCH (l:Loan) WITH l.days * l.fee AS v RETURN sum(v), avg(v), min(v), max(v)` 를 묻는다
- **THEN** 32 · 8 · 5 · 11 이 온다(예전: `function sum(jsonb) does not exist`)

### Requirement: 목록 자르기와 head·last·tail

`xs[a..b]`(앞은 포함, 뒤는 빼고, 음수는 끝에서), `xs[..b]`, `xs[a..]`, `xs[-1..]`, 범위 밖은 빈 목록, null 경계는 null, 그리고 `head()`·`last()`·`tail()`
(빈 목록이면 null·null·빈 목록)이 돼야 한다(SHALL). `collect(x)[..3]` 처럼 집계를 자르는 투영도 묶음을 지킨다. 목록 원소를 형이 있는 값과 비교하면
그 형으로 읽는다(`head(ns) = 'Ana'`).

#### Scenario: 처음 둘
- **WHEN** `MATCH (m:Member) WITH m ORDER BY m.name RETURN collect(m.name)[0..2]` 를 묻는다
- **THEN** `["Ana", "Ben"]` 이 온다

### Requirement: 식 안의 라벨 술어

`WHERE n:A`, `NOT n:A`, `n:A:B`(모두 가짐), `n:A|B`(어느 하나), 그리고 `RETURN n:A AS is_a` 가 돼야 한다(SHALL). 술어는 타입 계층에 대해 컴파일할 때
정해진다 — `n:A` 는 `A` 와 그 하위 타입에서 참이고, 가상 노드 위에서는 상수로 접혀 행마다 계산하지 않는다. 가상 타입 곁의 우산 라벨은 `MATCH` 와
같이 참이다. 목록 컴프리헨션의 `WHERE x:Member | x.name` 의 `|` 는 투영이다. `OPTIONAL MATCH` 로 null 인 노드의 술어는 거짓이 아니라 null 이다.

#### Scenario: 다른 타입이 아닌 것
- **WHEN** `MATCH (l:Loan) WHERE NOT l:Member RETURN count(l)` 를 묻는다
- **THEN** 대출 다섯 건 모두가 온다

### Requirement: 끝에 라벨이 없는 가상 관계

가상 관계(선언된 키로 하는 조인) 위에서 라벨 없는 끝은 관계에서 타입을 얻어야 한다(SHALL): `(o:Order)-[:PLACED_BY]->(c)`, 방향 없는
`(c)-[:PLACED_BY]-(o:Order)`(라벨 있는 끝이 정함), `WITH` 로 건넌 노드(`MATCH (c:Customer) WITH c MATCH (c)<-[:PLACED_BY]-(o)`, `LIMIT` 뒤에도,
`OPTIONAL MATCH` 에서도). 양 끝 모두 라벨이 없고 방향도 없는 홉만 거절하되, "Label one end, or give the hop a direction" 처럼 고칠 방법을 말해야 한다(SHALL).
관계가 잇지 않는 타입 사이의 가상 홉(`(a:X)-[:R]->(b:Y)` 인데 R 이 X·Y 를 잇지 않음)은 키 비교 형 오류가 아니라 0행이어야 한다(SHALL).
이 요구는 타입을 하나 지정한 홉에 적용한다. 타입이 없거나 여럿인 홉은 아래 「타입 없는 관계 패턴과 여러 타입」·「잇지 못하는 타입 없는 홉」을 따른다.

#### Scenario: 건너온 노드에서 다시 홉
- **WHEN** `MATCH (m:Member) WITH m MATCH (m)<-[:BORROWED_BY]-(l) RETURN count(l)` 를 묻는다
- **THEN** 대출 다섯 건이 센다

#### Scenario: 아무 끝에도 라벨이 없다
- **WHEN** `MATCH (a)-[:BORROWED_BY]-(b) RETURN count(*)` 를 묻는다
- **THEN** 「Label one end, or give the hop a direction」을 담은 오류로 거절된다

### Requirement: 참/거짓과 0/1

참/거짓 형이 없는 원천은 플래그를 0/1 로 가지므로, 참/거짓 값과 0·1 의 비교(`=`, `<>`, `IN [0, 1]`)는 `true`/`false` 와의 비교로 읽어야 한다(SHALL).
참/거짓을 다른 수와 비교하면 1·0 으로 읽어(`active = 2` 는 늘 거짓), 0/1 수 열을 `true` 와 비교하면 1 과 비교한다. 상수 0·1 은 참/거짓 값 자체가 되어
비교는 원천에 `active = true` 로 내려간다. `WITH` 로 건넌 값과 저장 노드에서도 같다. null 은 어느 쪽도 아니다.

#### Scenario: 활성 회원
- **WHEN** 원천 boolean 열에 `MATCH (m:Member) WHERE m.active = 1 RETURN collect(m.name)` 를 묻는다
- **THEN** `["Ana"]` 가 오고, 컴파일된 SQL 에는 `p_active = true` 가 있다

### Requirement: `id` 는 Neo4j 처럼 일반 속성이다

`n.id` 는 가상 타입이든 저장 타입이든 `id` 라는 속성(가상 타입은 원천의 `id` 열)이어야 한다(SHALL) — 그래서 `{id: 1}` 과 그 열로 조인하는 가상 관계가
맞고, `CREATE (n:L {id:'x'})` 뒤 `MATCH (n:L {id:'x'})` 가 그 노드를 찾는다. 속성을 두지 않았으면 `n.id` 는 null 이다. 노드 식별자는 `id(n)`,
`elementId(n)`, `n._id` 로만 읽는다(엔진 패치 0012, 2026-11-15 결정: 엔진은 Studio 판 하나로, `id` 는 Neo4j 의미).

#### Scenario: 저장 타입의 id 속성
- **WHEN** `CREATE (l:Lock {id: 'singleton'})` 뒤 `MATCH (l:Lock {id: $id}) RETURN l.id, id(l) <> 0` 을 `$id = 'singleton'` 으로 묻는다
- **THEN** `'singleton'` 과 `true` 가 오고, 오류가 없다

#### Scenario: 키가 id 인 지점 표
- **WHEN** 키가 `id` 인 가상 타입에 `MATCH (b:Branch {id: 1}) RETURN b.city, b.id` 와 `id(b) <> b.id` 를 묻는다
- **THEN** 지점 1 의 도시가 오고 `b.id` 는 1, `id(b)` 는 그와 다른 노드 식별자다

### Requirement: Bolt 오류 코드는 SQLSTATE 로 정한다

Bolt 게이트웨이는 PostgreSQL 오류를 SQLSTATE 가 있으면 그것으로, 엔진 자신의 오류(XX000)는 메시지로 Neo4j 코드에 대응시켜야 한다(SHALL). 메시지는
그대로 전한다(에이전트가 그것으로 다시 시도한다).

| SQLSTATE | Neo4j 코드 |
|---|---|
| `3D000`(데이터베이스 없음) | `Neo.ClientError.Database.DatabaseNotFound` |
| `42883` `42804` `42846` `42725` `22P02` `2202E`(형식이 맞지 않음) | `Neo.ClientError.Statement.TypeError` |
| `22012` `22003`(0으로 나눔, 범위 넘음) | `Neo.ClientError.Statement.ArithmeticError` |
| `42501` | `Neo.ClientError.Security.Forbidden` |
| `42P01` `42703`(컴파일된 SQL 이 없는 관계·열을 가리킴) | `Neo.DatabaseError.Statement.ExecutionFailed` |
| `57014` 시간 제한 / 취소 | `Neo.ClientError.Transaction.TransactionTimedOut` / `Neo.TransientError.Transaction.Terminated` (`ontological-studio_query-safety`) |

| 엔진 메시지 | Neo4j 코드 |
|---|---|
| `graph '…' does not exist`, `database "…" does not exist` | `Neo.ClientError.Database.DatabaseNotFound` |
| `not supported` / `expected` / `unknown label` / `unknown function` / `is not defined` | `Neo.ClientError.Statement.SyntaxError` |
| `permission denied` | `Neo.ClientError.Security.Forbidden` |
| 그 밖의 `does not exist`(`type '…' does not exist` 등) | `Neo.ClientError.Statement.SemanticError` |
| 그 외 | `Neo.ClientError.Statement.ArgumentError` |

`DatabaseNotFound` 는 데이터베이스·그래프가 없을 때만이어야 한다(SHALL) — 예전에는 `function sum(jsonb) does not exist` 같은 형 오류도 그것이었다.

#### Scenario: 형 오류와 없는 그래프
- **WHEN** 드라이버로 `WHERE m.active = date('2024-01-01')` 와 `sum(m.name * 2)` 를 보내고, 없는 데이터베이스로 `RETURN 1` 을 보낸다
- **THEN** 앞의 둘은 `Neo.ClientError.Statement.TypeError`, 뒤의 것은 `Neo.ClientError.Database.DatabaseNotFound` 이고, 실패 뒤 세션은 이어진다

### Requirement: 넓은 라벨 — 하위 타입 수백 개

라벨은 그 타입과 모든 하위 타입을 맞히고, 아주 많은 타입 위의 라벨(애플리케이션의 모든 클래스를 덮는 우산 라벨)은 생성 뷰 하나로 읽는다. 타입·속성
수가 PostgreSQL 한도를 넘어도 돼야 한다(SHALL): 노드 JSON·맵·목록·`RETURN` 목록은 50쌍씩 나눠 이어 함수 인자 100개 한도를 넘지 않고, 뷰의 속성 열이
200개를 넘으면 둘 이상의 타입이 함께 가진 속성만 열로 두고 나머지는 행의 JSON(`__ext`)에서 읽는다(뷰 이름 `og_data.vp_<id>`, 예전 뷰와 섞이지 않음).
그 속성도 선언 타입으로 읽혀야 한다(SHALL, `n.qty + 1`, `sum(n.qty)`). 한 타입만의 `MATCH (n:Type)` 는 그대로다. `count(n)` 은 노드 JSON 을 만들지
않는다. 스키마 변경은 생성 뷰를 지우고 다음 질의가 다시 만든다.

#### Scenario: 하위 타입 280개
- **GIVEN** 우산 라벨 아래 저장 타입 280개(각자 속성 여섯 + 공통 `name`, 속성 열 1,681개)
- **WHEN** `MATCH (n:_Entity) RETURN count(n)` 와 묶인 속성의 집계·`STARTS WITH` 를 묻는다
- **THEN** 280 과 맞는 값이 오고(예전: "cannot pass more than 100 arguments to a function"), 타입 하나를 더하면 281 이다

### Requirement: Bolt 문장의 고정 지연이 없다

게이트웨이가 문장마다 고정 시간을 더하지 않아야 한다(SHALL) — 문장 감시 스레드는 잠들지 않고 기다렸다가 문장이 끝나면 깨운다. `RETURN 1` 이
데이터베이스가 답하는 시간 수준이어야 한다.

#### Scenario: RETURN 1
- **WHEN** 드라이버로 `RETURN 1` 을 서른 번 보낸다
- **THEN** 중앙값이 25 ms 보다 훨씬 작다(실측 106 ms → 0.7 ms, neo4j-driver JS 108 → 0.9 ms)

### Requirement: 여러 세션의 동시 스키마 변경

스키마 변경(타입 계층 번호 다시 매기기, 스키마 버전 올리기와 생성 뷰 지우기)은 데이터베이스마다 한 번에 하나여야 하고(SHALL, 트랜잭션 advisory lock),
같은 생성 뷰를 동시에 만들려는 세션은 하나만 만들고 나머지는 기다려 써야 한다(SHALL). 그래서 여러 세션이 클래스·가상 노드·가상 관계를 함께 만들어도
`type_label_pkey` 중복이나 교착 없이 모두 만들어져야 한다(SHALL). (남은 것: 다른 세션의 스키마 변경이 커밋되는 순간 막 컴파일된 읽기 질의가
`relation "og_data.v_N" does not exist` 로 한 번 실패할 수 있다 — 다시 보내면 된다.)

#### Scenario: 여덟 세션이 함께 만든다
- **WHEN** 세션 여덟이 표 열둘의 클래스(우산 아래 선언 → 가상 노드)를, 이어서 가상 관계를 나란히 만든다
- **THEN** 오류가 없고 가상 노드·관계가 모두 있으며, 두 홉 조인과 우산 라벨 count 가 맞고, 아직 없는 뷰를 함께 읽는 세션 열여섯이 모두 같은 답을 받는다

### Requirement: 질의 첫머리의 여러 바이트 글자

Bolt 게이트웨이는 질의 첫머리에서 `EXPLAIN`·`PROFILE`(과 `EXPLAIN FABRIC`)을 찾을 때 글자 경계가 아닌 바이트 위치에서 문자열을 자르지 않아야
한다(SHALL). 첫 몇 바이트에 여러 바이트 글자가 있는 질의(한국어 주석 `// 소스 …`, 한국어 이름, 이모지)는 보통의 질의처럼 답하거나 문법 오류로
답해야 하고(SHALL), 세션이 끊기지 않아야 한다(SHALL). 예전에는 그 자리에서 세션 스레드가 패닉해 클라이언트는 연결이 끊겼다(엔진 패치 0011).

#### Scenario: 한국어 주석으로 시작하는 질의
- **WHEN** `// 소스 확인: 물건 수` 다음 줄에 `MATCH (n:Thing) RETURN count(n) AS n` 을 보낸다
- **THEN** 3 이 오고, 같은 세션의 다음 질의도 답한다

#### Scenario: 이모지·한국어 이름·EXPLAIN 뒤의 한국어
- **WHEN** `//🙂🙂` 주석, `WITH '🙂' AS face …`, `WITH {수량: 3} AS m RETURN m.수량`, `EXPLAIN //소스` 뒤의 MATCH, 한국어 글자만 있는 문장을 차례로 보낸다
- **THEN** 앞의 넷은 값(EXPLAIN 은 행 없는 계획)으로, 마지막은 `Neo.ClientError.Statement.SyntaxError` 로 답하고 연결은 끊기지 않는다

### Requirement: 쓰기와 읽기는 질의의 그래프 안에서만 (0014)

노드·관계를 가리키는 값이 `_id` 를 가진 맵(`WITH $m AS n …`, `$m = {_id: …}`, `UNWIND [$m] AS n`)이어도, 질의는 그 세션의 그래프에 있는 요소에만
닿아야 한다(SHALL). 다른 그래프의 요소는 `SET`·`CREATE`(그 요소에 관계를 다는 것)·`MERGE`·`DELETE` 가 「… is not a node or relationship of this
graph」로 거절하고 아무것도 바꾸지 않으며, 패턴(`MATCH (n)-->(x)`, `WHERE id(n) = $i`)에서는 아무것도 맞히지 않는다. 예전에는 그 번호의 요소를
어느 그래프에서든 고치고 지우고 걸어 나갔다. `id(n)` 은 정수여서 `WHERE id(n) = $id` 가 정수 파라미터와 비교된다(예전: `bigint = text`).

#### Scenario: 다른 그래프의 노드를 가리키는 맵
- **GIVEN** 그래프 `iso_far` 의 노드 하나와, 그 `id()` 를 `_id` 로 가진 맵 파라미터 `$m`
- **WHEN** 그래프 `iso` 의 세션에서 `WITH $m AS n SET n.hacked = true`, `WITH $m AS n DETACH DELETE n`, `WITH $m AS n MATCH (n)-[r]->(x) RETURN count(x)` 를 보낸다
- **THEN** 앞의 둘은 거절되고 `iso_far` 의 노드는 그대로이며, 셋째는 0 이다

### Requirement: `CALL { … }` 하위 질의 (0014)

`CALL { … }` 은 들어오는 행마다 한 번 돌아야 한다(SHALL). 들여오기는 몸의 첫 `WITH a, b`(변수만, 또는 `WITH *`)나 Neo4j 5 의 범위 절
`CALL (a, b) { … }`·`CALL (*) { … }` 이고, 몸 안에서는 들여온 변수만 보인다. 몸이 바깥에 이미 있는 이름을 돌려주거나 없는 이름을 들여오면 거절한다.

- 읽기만 하는 몸은 행마다의 상관 조인이다 — 몸이 돌려주는 행마다 바깥 행과 이어지고, 몸이 아무 행도 안 주면 그 바깥 행은 빠진다. 몸 안의
  `ORDER BY … LIMIT` 은 바깥 행마다이고, 몸 안의 집계는 빈 것 위에서도 한 행을 준다(`count()` 는 0). 읽기 몸에 `RETURN` 이 없으면 거절한다.
- 쓰는 몸은 바깥 행마다 차례로 돌고, 앞선 실행이 쓴 것을 다음 실행이 본다. `RETURN` 없는 몸(단위 하위 질의)은 행을 그대로 두고, 들여온 노드에
  쓴 것은 하위 질의 뒤에서 보인다.
- `OPTIONAL CALL { … }` 은 몸이 아무것도 주지 않는 바깥 행을 null 로 남긴다(읽기·쓰기 모두).
- 몸 안의 `UNION` / `UNION ALL`(같은 열을 돌려주는 가지), 하위 질의 안의 하위 질의, 바깥 행 없이 한 번 도는 하위 질의(`CALL { MATCH … RETURN max(…) AS m } MATCH …`).
- `CALL { … } IN TRANSACTIONS` 는 문법 단계에서 거절하고 아무것도 쓰지 않는다 — 한 문장은 한 트랜잭션이다(묶음마다 따로 보내거나 `IN TRANSACTIONS`
  를 뺀다). 쓰기가 있는 질의의 바깥 `UNION` 도 거절한다(하위 질의 안의 `UNION` 은 된다).

#### Scenario: 선반마다 상자 수와 합
- **GIVEN** 상자 둘(1·2)을 가진 선반 a, 빈 선반 b, 상자 하나(5)를 가진 선반 c
- **WHEN** `MATCH (s:Shelf) CALL { WITH s MATCH (s)-[:HOLDS]->(b) RETURN count(b) AS n, sum(b.v) AS total } RETURN s.name, n, total` 를 묻는다
- **THEN** a 2·3, b 0·null, c 1·5 가 온다 — 빈 선반도 한 행(집계)이다

#### Scenario: 범위 절과 OPTIONAL CALL
- **WHEN** 같은 데이터에 `CALL (s) { MATCH (s)-[:HOLDS]->(b) RETURN b.v AS v }` 와 그 `OPTIONAL CALL` 판을 묻는다
- **THEN** 앞의 것은 a 1 · a 2 · c 5(빈 선반 b 는 빠짐), 뒤의 것은 b 가 null 로 더해진 네 행이다

#### Scenario: 차례로 도는 쓰기 몸
- **WHEN** `UNWIND [1, 1, 1] AS i CALL { WITH i MERGE (t:Tally {k: i}) ON CREATE SET t.hits = 1 ON MATCH SET t.hits = t.hits + 1 RETURN t.hits AS h } RETURN collect(h)` 를 묻는다
- **THEN** `[1, 2, 3]` 이 온다 — 실행마다 앞선 실행이 쓴 것을 본다

#### Scenario: IN TRANSACTIONS
- **WHEN** `UNWIND [1] AS i CALL { WITH i CREATE (:Never) } IN TRANSACTIONS OF 10 ROWS` 를 보낸다
- **THEN** 거절되고 `:Never` 노드는 0 개다

### Requirement: 더한 함수와 형 (0014)

`range(from, to[, step])`(양 끝 포함, 빈 범위는 빈 목록), `left`·`right`·`ltrim`·`rtrim`, `reverse`(목록·문자열), `sign`(정수), `nullIf(v, w)`,
`isEmpty`(목록·맵·문자열), `toBoolean` 이 Neo4j 와 같은 값을 줘야 한다(SHALL) — `RETURN`·`WITH`·`SET`·`UNWIND range(0, size(x) - 1)` 어디서든.
`keys(n)` 은 요소의 속성만(`_id`·`_type` 없이), `properties(r)` 은 `_src`·`_dst` 없이 속성만 준다. 목록(`UNWIND` 한 목록, 컴프리헨션의 목록)의 JSON null
원소와 쓰기를 건넌 null 은 Cypher 의 null 이다 — `count(x)` 가 세지 않고 `x IS NULL` 이 참이다. 쓰기를 건넌 참/거짓은 참/거짓으로 남고, 운반된 값과
형이 정해진 열을 비교·대입할 때는 그 열의 형으로 읽는다. `point()`·`point.distance()`·점 파라미터는 이름을 대어 거절한다.

#### Scenario: 함수 값
- **WHEN** `RETURN range(1, 5) AS r, range(10, 0, -3) AS r2, range(1, 0) AS r3, left('hello', 2) AS l, right('hello', 3) AS rt` 를 묻는다
- **THEN** `[1, 2, 3, 4, 5]` · `[10, 7, 4, 1]` · `[]` · `'he'` · `'llo'` 가 온다

#### Scenario: 목록 안의 null
- **WHEN** `UNWIND [1, null, 3] AS x RETURN count(x) AS c, sum(CASE WHEN x IS NULL THEN 1 ELSE 0 END) AS nulls` 를 묻는다
- **THEN** 2 와 1 이 온다

### Requirement: 타입 없는 관계 패턴과 여러 타입 — 맞는 관계를 모두 읽는다 (0015)

두 끝에 라벨이 있는 홉에 타입이 없거나(`(c:Crate)-[r]->(d:Depot)`, `(c:Crate)-[r]-(d:Depot)`, `(c:Crate)-->(d:Depot)`) 타입을 여러 개 지정했으면
(`[r:A|B]`), 그 홉은 두 끝의 라벨과 방향에 맞는 모든 가상 관계와 저장 관계를 합친 것이어야 한다(SHALL, Neo4j 와 같은 뜻). 타입을 하나씩 준 홉들의
행을 합친 것과 같은 행 — 같은 관계 식별자, 같은 양 끝 — 이 오고, `type(r)` 은 행마다 그 관계의 실제 타입이어야 한다(SHALL). 같은 두 노드 사이에
타입이 둘이면 관계도 둘이다. 예전에는 타입이 하나일 때만 가상 조인을 쓰고 나머지는 저장 인접 목록(가상 관계는 거기에 없다)을 읽어, 타입을 준 홉이
행을 돌려주는 자리에서도 0행이었다.

- 방향은 관계의 방향을 따른다 — 거꾸로 쓴 홉(`(c:Crate)<-[r]-(d:Depot)`)은 0행, 다른 끝에서 쓴 홉(`(d:Depot)<-[r]-(c:Crate)`)과 방향 없는 홉은
  같은 관계를 읽는다. 한 타입이 자기 자신을 잇는 관계의 수는 타입을 준 홉과 같다.
- `[r:A|B]` 는 A 와 B 의 합집합이다. 두 끝에 맞지 않는 타입·없는 타입은 빠진다. 이름으로 지정한 타입이 모두 가상이고 라벨 없는 끝의 타입이 같으면 그 끝은
  그 타입을 얻는다(타입 하나일 때처럼).
- 저장 관계와 가상 관계가 같은 두 라벨 사이에 함께 있으면 둘 다 온다. 관계 속성(`r.times`)은 저장 관계의 행에서만 값이 있다.
- `OPTIONAL MATCH`(맞는 관계가 없는 노드는 null 한 행), 묶인 두 노드 사이의 홉, `WITH` 로 건넌 노드, 경로 변수(`relationships(p)`), 패턴 술어
  (`WHERE NOT (d)<--(:Crate)`), `COUNT { … }`, 타입 없는 홉을 둘 이은 패턴에서도 같다. 한 `MATCH` 안에서 같은 관계를 두 번 쓰지 않는다.
- 라벨이 하나도 없는 패턴(`MATCH (a)-[r]->(b)`)은 예전처럼 저장 그래프를 읽는다.

#### Scenario: 타입 없는 홉은 타입을 준 홉들의 합
- **GIVEN** 가상 노드 `Crate`·`Depot` 와 그 사이의 가상 관계 둘 `STORED_AT`(3행)·`LAST_SEEN_AT`(4행)
- **WHEN** `MATCH (c:Crate)-[r]->(d:Depot) RETURN type(r) AS t, count(*) AS n` 를 묻는다
- **THEN** `LAST_SEEN_AT` 4 · `STORED_AT` 3 이 오고, 행과 관계 식별자는 두 타입의 홉을 따로 질의하여 합친 것과 같다
- **AND** `(c:Crate)-[r]-(d:Depot)`, `(c:Crate)--(d:Depot)`, `[r:STORED_AT|LAST_SEEN_AT]` 도 7 이고 `(c:Crate)<-[r]-(d:Depot)` 는 0 이다

#### Scenario: 저장 관계와 가상 관계가 함께
- **GIVEN** 저장 타입 `Inspector` 에서 `Depot` 로 가는 가상 관계 `ASSIGNED_TO` 와 저장 관계 `VISITED {times: 2}` 하나
- **WHEN** `MATCH (i:Inspector)-[r]->(d:Depot) RETURN i.name, type(r), d.name, r.times` 를 묻는다
- **THEN** `ASSIGNED_TO` 두 행(`r.times` null)과 `VISITED` 한 행(`r.times` 2)이 온다

#### Scenario: 실제 앱의 답변 도구
- **GIVEN** 합성 주문 원천으로 만든 초안(가상 노드 클래스 `OrderPart`·`Product`·`Order`)
- **WHEN** 답하는 에이전트의 Cypher 도구로 `MATCH (a:OrderPart)-[r]->(b:Product) RETURN type(r) AS t, count(*) AS n` 를 부른다
- **THEN** `ORDER_PART_PRODUCT` 11 이 온다 — 타입을 준 홉과 같다

### Requirement: 잇지 못하는 타입 없는 홉은 0행이 아니라 오류 (0015)

가상 관계는 두 끝의 키로 수행하는 조인이므로, 끝의 타입을 모르면 이을 수 없다. 그런 홉은 빈 결과가 아니라 고칠 방법을 안내하는 오류로 거절해야 한다(SHALL).
Bolt 에서는 클라이언트 오류(`Neo.ClientError.Statement.ArgumentError`)이고 세션은 이어져야 한다(SHALL).

- 타입 없는 홉의 한 끝에만 라벨이 있고 그 끝이 가상 관계를 가진 가상 노드 타입이면(`MATCH (c:Crate)-[r]->(x)`, `MATCH (x)-[r]-(d:Depot)`) —
  「a relationship without a type at the virtual node type 'Crate' needs both ends labelled」와 그 타입의 관계 이름(`'STORED_AT', 'LAST_SEEN_AT'`),
  고칠 방법(그 끝에 라벨 — `(a:Crate)-[r]-(b:Label)`, 또는 타입 이름 — `[r:STORED_AT]`)을 담아 거절한다.
- `[r:A|B]` 의 타입들이 라벨 없는 끝에서 서로 다른 타입을 가리키면 같은 까닭(「need both ends labelled」)으로 거절한다.
- 가상 관계를 가진 가상 노드에서 타입 없는 가변 길이 홉(`-[*1..2]->`)과 가상 타입의 `[:A|B*1..2]` 는 「cannot be traversed with a variable length
  yet」로 거절한다.
- 가상 타입만 댄 홉의 속성 거르기(`[r:A|B {x: 1}]`)는 「has no properties to match」로 거절한다 — 가상 관계에는 속성이 없다. 타입 없는 홉의 속성
  거르기(`-[r {x: 1}]->`)는 저장 관계만 본다.

남은 한계(엔진 패치 0015 시점, Neo4j 와 다른 점이거나 느린 점):
- 라벨 없는 끝의 반대쪽 끝이 **저장** 타입이면 타입 없는 홉은 예전처럼 저장 관계만 읽는다 — 그 타입의 가상 관계는 따라가지 않는다. 엔진은 따라가지 않은
  가상 관계의 이름을 컴파일러 메모에 남기지만, 그 메모는 지금 질의 결과나 Bolt 응답에 실리지 않는다.
- 한 타입에 속한 두 노드 사이의 방향 없는 홉(`MATCH (a:Depot)-[r]-(b:Depot)`)은 관계마다 한 행이다 — 타입을 준 홉과 같지만, Neo4j 는 양쪽 방향으로 두 번 센다.
- 타입 없는 홉과 `[r:A|B]` 는 (대안, 키) 하나의 조인이라 타입마다 조인을 하나씩 두지는 않지만, 원천에 한 문장으로 통째로 내려가는 것은 타입을 준 홉뿐이다.
  행이 많은 원천에서는 타입을 준 홉보다 여러 배 느리다 — 타입을 알면 지정하는 것이 빠르다. `OPTIONAL MATCH` 의 타입 없는 홉은 가까운 끝을 다시 읽어
  식별자로 맞추므로, 묶인 노드 하나에서 시작해도 양 끝 타입을 모두 읽는다.
- 타입 없는 가변 길이 홉은 저장 관계만 따라간다(가상 관계를 가진 가상 노드에서는 위처럼 거절).

#### Scenario: 한 끝에만 라벨이 있다
- **WHEN** 가상 노드 `Crate` 에서 `MATCH (c:Crate)-[r]->(x) RETURN count(*)` 를 묻는다
- **THEN** 0행이 아니라 「virtual node type 'Crate' needs both ends labelled」와 `'STORED_AT', 'LAST_SEEN_AT'` 를 담은 오류가 오고, 같은 세션의 다음 질의에는 응답한다

#### Scenario: 가상 노드의 타입 없는 가변 길이
- **WHEN** `MATCH (c:Crate)-[*1..2]->(d:Depot) RETURN count(*)` 를 묻는다
- **THEN** 「cannot be traversed with a variable length yet」로 거절된다
