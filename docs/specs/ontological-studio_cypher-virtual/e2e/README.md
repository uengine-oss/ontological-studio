# cypher-virtual — 시험과 증거

엔진 패치가 시험을 함께 싣는다(`patches/ontological/0007`~`0015`). 엔진 회귀는 `vendor/ontological/engine/tests/sql/*.sql`, Bolt 시험은
`vendor/ontological/tests/bolt-*/run.py` 다(빌드가 패치를 얹은 뒤의 자리).

| 무엇 | 명령 | 결과 |
|---|---|---|
| 엔진 회귀 | `PGHOST=127.0.0.1 PGPORT=<시험 서버> PGUSER=og bash vendor/ontological/tests/run.sh` — 각 파일은 `ON_ERROR_STOP`, 기대 오류 없이 루프백 데이터소스 위 가상 노드로 확인 | 2026-11-15 7회차 통합(엔진 0015까지): 빌드한 `runtime/pg` 로 새로 띄운 시험 서버에서 **31/31 통과**(30번이 0015, 백업 왕복 포함). 6회차 통합(엔진 0014까지): **30/30 통과**(27~29번이 0014). 5회차 통합(엔진 0013까지): 빌드한 `runtime/pg` 로 새로 띄운 시험 서버에서 **27/27 통과**(백업 왕복 포함 — 17~22번이 이 작업, 23번 `QUERY FABRIC`, 24·25번 0012, 26번 0013). 4회차 통합은 24/24. 출력은 이 저장소에 두지 않았다(통합 검증 폴더 `logs/engine-regression.log`) |
| Bolt 시험 | `python3 vendor/ontological/tests/<이름>/run.py` (psql·cargo·neo4j 드라이버, `OG_BOLT_BIN` 이면 빌드된 게이트웨이 — bolt-context 는 늘 `cargo run`) | 같은 날 `runtime/bin/ontological-bolt` 로: bolt-cypher-gaps **19** · bolt-concurrency **9** · bolt-context **9** · bolt-timeout **15** · bolt-fabric-query **21** · bolt-multibyte **9** · bolt-params **12**(0012), 모두 통과. 6회차 통합(엔진 0014): 위 일곱이 같은 수로 다시 통과 + bolt-subqueries **19**(0014) + `tests/fabric-mysql-catalog` **8**(0014, 버리는 MySQL 8.0 컨테이너 — 시험이 테이블을 만들고 컨테이너는 끝나고 지움). 7회차 통합(엔진 0015): 위 여덟과 fabric-mysql-catalog 가 같은 수로 다시 통과 + bolt-untyped-virtual **15**(0015). bolt-untyped-virtual 은 neo4j 드라이버 5 이상이 있어야 돈다(`Relationship.element_id`) — 시스템 `python3` 의 4.4 드라이버로는 첫 검사에서 `AttributeError` 로 멈추므로 앱 번들의 파이썬(`runtime/studio/python/bin/python3 -I`, 드라이버 6.1)으로 돌렸다 |
| 게이트웨이 단위(Rust) | `bolt/src/session.rs` 의 `error_code_tests`(0008) · `plan_prefix_tests`(0011: `plan_prefixes_are_stripped`, `multibyte_characters_in_the_first_bytes_do_not_panic`) 외 | `cd vendor/ontological/bolt && cargo test --release` — 21 통과(2026-11-15 5회차 통합; 4회차는 19). 6·7회차는 돌리지 않았다(0014·0015 는 `bolt/` 를 바꾸지 않음) |
| 앱 위에서 | `python3 test/from-tables-sample.py`(tables-to-classes) — 테이블에서 올린 가상 노드 클래스에 세 홉·정수 키·우산 라벨 질의 | `docs/benchmark/e2e/from-tables-result.json` 19/19(7회차 통합에서 다시 19/19) |
| 앱 위에서 (0015) | 7회차 통합: 실제 앱(이 저장소의 `runtime/`, 새 데이터 폴더, 빈 포트)에 합성 주문 원천(`trade`, 지어낸 값)을 데이터소스 탭 브리지로 참조 연결 → 관계 제안 8 → 초안(클래스 8 · 관계 8), 답하는 에이전트의 Cypher 도구(agent-bridge `act`, `ontology_graph_cypher`)로 질의 — 통합 검증 폴더의 `engine-check.js` | `(a:OrderPart)-[r:ORDER_PART_PRODUCT]->(b:Product)` 11 · 타입 없는 `-[r]->` 11(`type(r)` = `ORDER_PART_PRODUCT`) · 방향 없는 `(a:OrderPart)-[r]-(b:Order)` 11 · `(b:Product)<-[r]-(a)` 는 `Neo.ClientError.Statement.ArgumentError`(「… needs both ends labelled: its relationships 'PRODUCT', 'ORDER_PART_PRODUCT' …」). 결과는 저장소 밖(`gap-r7-verify/logs/engine-check.log`) |

| 엔진 회귀 파일 | 패치 | 다루는 것 |
|---|---|---|
| `17_statement_timeout.sql` | 0007 | 시간 제한(`ontological-studio_query-safety`) |
| `18_cypher_temporal.sql` | 0007 | `date()`·`datetime()`·`duration()`·필드, 원천으로 내려가는 날짜 비교, `date('soon')` 오류 |
| `19_virtual_umbrella_labels.sql` | 0007 | `:_Entity:X` 가상 타입, 우산이 아닌 라벨은 빈 결과, OPTIONAL 의 불가능한 홉 |
| `20_cypher_to_integer.sql` | 0007 | `toInteger`·`toFloat`·`toString`, `sum(toInteger(x))` |
| `21_cypher_virtual_gaps.sql` | 0008 | 집계 안 산술, 목록 자르기, head/last/tail, 라벨 술어, 끝 라벨 없는 가상 홉, `id` 열, boolean 과 0/1 |
| `22_wide_unions.sql` | 0009 | 60속성 타입·150원소 목록, 저장 타입 280개 우산(1,681열), 가상 타입 40개 우산(120열), 엇갈린 끝 타입의 가상 홉 0행 |
| `24_cypher_neo4j_semantics.sql` | 0012 | `id` 는 평범한 속성, 라벨 없는 `MATCH` 의 그래프 범위, `UNWIND … MERGE`, 쓰기 앞의 `WITH` 별칭, `size()`, 맵 파라미터 속성 |
| `25_cypher_neo4j5_syntax.sql` | 0012 | `EXISTS {}`·`COUNT {}`·`COLLECT {}`, `FOREACH`, `reduce`, `startNode`, `randomUUID`, `OPTIONAL MATCH` 연쇄, `nodes(p)` |
| `26_fabric_source_catalog.sql` | 0013 | `SHOW TABLES` 의 `kind`·`primary_key`, `SHOW COLUMNS` 의 `primary_key`, 암호를 직접 넣은 데이터소스의 경고 |
| `27_cypher_graph_isolation.sql` | 0014 | `_id` 를 가진 맵 파라미터가 다른 그래프에 닿지 않음(SET·CREATE·DELETE 거절, 패턴은 0행), `id(n) = $id` 정수 비교, `keys()`·`properties()` 에 `_id`·`_type`·`_src`·`_dst` 없음, UNWIND 묶음 안의 중복 키·라벨 없는 관계 패턴·패턴의 DETACH DELETE·쓰기 뒤 읽기 |
| `28_cypher_call_subqueries.sql` | 0014 | `CALL { … }`(들여오기·범위 절·행마다·빈 몸의 집계·OPTIONAL CALL·`ORDER BY … LIMIT`·`UNION`·중첩·쓰기 몸·단위 하위 질의·`IN TRANSACTIONS` 거절), `range`·`left`·`right`·`ltrim`·`rtrim`·`reverse`·`sign`·`nullIf`·`isEmpty`·`toBoolean`, `point()` 거절 |
| `29_fabric_inline_password_setting.sql` | 0014 | `ontological.fabric_inline_passwords` — `refuse` 면 직접 넣은 암호의 CREATE/ALTER 거절(42501), 참조·빈 암호는 그대로, 슈퍼유저 아닌 역할은 끌 수 없음, `ALTER DATABASE … SET` |
| `30_cypher_untyped_virtual_relationships.sql` | 0015 | 타입 없는 홉 = 타입 준 홉들의 합(행·관계 식별자·`type(r)`), 같은 두 노드 사이의 두 타입, 방향(거꾸로 0 · 다른 끝 · 방향 없음 · 자기 자신을 잇는 관계), `[r:A|B]`(맞지 않는·없는 타입은 빠짐, 라벨 없는 끝이 타입을 얻음), 저장 관계와 가상 관계 함께(`r.times`), 저장 관계가 가상 노드에 닿음, 두 홉 연속, 라벨 없는 패턴은 저장 그래프, `OPTIONAL MATCH`(셈·null 행·`WHERE`·묶인 두 노드), `WITH`, 경로 변수, 패턴 술어, `COUNT {}`, 한 MATCH 안에서 같은 관계 두 번 안 씀, 거절 넷(한 끝만 라벨 둘 · `[r:A|B]` 출발 타입이 다름 · 가변 길이 둘 · 가상 타입의 속성 거르기), 타입 없는 홉의 속성 거르기 0행 |

## 스펙 시나리오 ↔ 시험

| 시나리오 | 시험 |
|---|---|
| 원천 날짜 열 비교 | 18번(`placed >= date('2016-01-01')` 3행, `og_fabric_explain` 의 `remote:` 문장에 `placed >= '2016-01-01'`) |
| 날짜 필드와 기간 | 18번(`date ± duration`, `.year in WHERE`). **`date(b) - date(a)` 가 정수 일수인 것을 직접 보는 엔진 회귀는 없다** — 에이전트 도구 설명·스킬의 안내와 백엔드 단위 `test_the_cypher_tool_says_how_this_engine_does_date_arithmetic` 뿐 |
| 우산 라벨을 단 가상 관계 | 19번(양 끝 우산 → 12, 먼 끝 우산 → 3, `:_Entity` 단독 → 1) · from-tables-sample `FtSupplier 가 _Entity 하위 타입(5행)` |
| 텍스트 수량 열의 합 | 20번 |
| WITH 뒤의 집계 안 산술 | 21번 §1 · bolt-cypher-gaps `1  sum()/max() of a value carried through WITH` 외 3 |
| 처음 둘 | 21번 §2·§3 · bolt-cypher-gaps `2 …`(2), `3  head(), last(), tail()` |
| 다른 타입이 아닌 것 | 21번 §4 · bolt-cypher-gaps `4 …`(3) |
| 건너온 노드에서 다시 홉 · 아무 끝에도 라벨이 없다 | 21번 §5 · bolt-cypher-gaps `5 …`(3) · 엇갈린 끝 타입 0행은 22번 §3 |
| 활성 회원 | 21번 §6 · bolt-cypher-gaps `6  boolean = 1`, `6  stored boolean = 0` |
| 키가 id 인 지점 표 | 21번 §5b. Bolt 시험은 없다 |
| 형 오류와 없는 그래프 | bolt-cypher-gaps `6  boolean = date is a TypeError`, `6  a string read as a number is a TypeError`, `the session goes on after a failure`, `a graph that does not exist is still DatabaseNotFound` · Rust `error_code_tests` |
| 하위 타입 280개 | 22번 §2 |
| RETURN 1 | bolt-concurrency `1  RETURN 1 costs well under the old 100 ms tick`, `1  a statement with a result stream is as quick` · 실측 수치는 DEVELOPMENT.ko.md |
| 여덟 세션이 함께 만든다 | bolt-concurrency `2 …`(2), `3 …`(4), `4  sessions racing to build the same view all answer alike` · DEVELOPMENT.ko.md 실측(8세션, 클래스·가상 노드 30 · 가상 관계 60, 오류 0) |
| 한국어 주석으로 시작하는 질의 | bolt-multibyte `1  a query opening with a Korean comment is answered`, `9  the same session still answers` · Rust `multibyte_characters_in_the_first_bytes_do_not_panic` |
| 다른 그래프의 노드를 가리키는 맵 | 27번 |
| 선반마다 상자 수와 합 · 범위 절과 OPTIONAL CALL · 차례로 도는 쓰기 몸 · IN TRANSACTIONS | 28번 · bolt-subqueries(19). 스펙 문장의 질의는 6회차 통합의 `runtime/` 엔진으로 따로 실행해 값을 확인했다 |
| 함수 값 · 목록 안의 null | 28번(함수), 27번·bolt-subqueries(목록 안의 null·쓰기를 건넌 참/거짓) · 스펙의 `UNWIND [1, null, 3]` 은 같은 엔진으로 따로 실행(2 · 1) |
| 이모지·한국어 이름·EXPLAIN 뒤의 한국어 | bolt-multibyte `2 …`~`8 …`(emoji 주석·emoji 값·한국어 값·한국어 키·한국어만 있는 문장은 SyntaxError·EXPLAIN/PROFILE 뒤 주석) · 고치기 전 게이트웨이(0010 판)로 같은 시험을 돌리면 첫 질의에서 `ConnectionResetError`/`ServiceUnavailable` |
| 타입 없는 홉은 타입을 준 홉들의 합 | 30번 §untyped = union of typed · §direction · §type alternatives · bolt-untyped-virtual `(a:A)-[r]->(b:B) returns the rows of every typed hop`, `the same relationships: element ids and types as typed`, `two types between one pair are two relationships`, `type(r) is each row's own type`, `incoming, from the other end`, `against the relationships' direction: none`, `undirected (a:A)-[r]-(b:B)`, `anonymous undirected (a:A)--(b:B)`, `[r:A|B]` |
| 저장 관계와 가상 관계가 함께 | 30번 §stored and virtual together · bolt-untyped-virtual `a stored edge beside a virtual relationship` |
| 실제 앱의 답변 도구 | 위 「앱 위에서 (0015)」(7회차 통합 실제 앱, 11행) |
| 한 끝에만 라벨이 있다 | 30번 §what cannot be joined is said · bolt-untyped-virtual `an unlabelled end at a virtual node is a client error, not 0 rows`, `the session goes on after a failure` · 위 「앱 위에서 (0015)」의 `(b:Product)<-[r]-(a)` |
| 가상 노드의 타입 없는 가변 길이 | 30번(`-[*1..2]->`, `[:A|B*1..2]`) · bolt-untyped-virtual `an untyped variable-length hop at a virtual node is refused` |

## 5회차 통합에서 확인한 것 (0012 — Studio 가 `n.id` 를 내부 식별자로 쓰지 않는다)

- 빌드한 `runtime/` 의 백엔드·스킬·프런트·셸·코드 앱 규칙에서 노드의 `n.id` 를 식별자로 읽는 곳이 없다(그래프 화면·품질 모듈은 `elementId`).
  실제 앱(개발 실행, 새 데이터 폴더)에서 e2e(`e2e.js`·grounding·parity·graph-editing·from-tables-sample)가 모두 통과했다 — 아래 DEVELOPMENT.ko.md 「5회차 통합 검증」.
- 라벨 없는 `MATCH (n) DETACH DELETE n`(백엔드 `ontology/api.py` 의 그래프 비우기)은 이제 그 세션의 그래프만 지운다 — 같은 앱에서 `ontology` 그래프를 비워도 `sample` 그래프(예제 가상 노드)는 그대로다.
- 이 폴더의 스펙 문장 「저장 타입에서 `n.id` 는 예전처럼 식별자다」(위 `id` 열 요구)는 0012 로 달라졌다: 저장 타입에서도 `id` 는 평범한 속성이고 식별자는 `id(n)`·`elementId(n)`·`n._id` 다. 스펙 본문은 이번 통합에서 고치지 않았다.

## 남은 것

- 스키마 변경이 커밋되는 순간 막 컴파일된 읽기가 `relation "og_data.v_N" does not exist` 로 한 번 실패할 수 있는 경쟁은 시험하지 않는다(엔진 문서와 같다).
- (0015) 「남은 한계」 가운데 시험이 보는 것은 방향 없는 같은 타입 홉의 수(30번 — 타입 준 홉과 같은 3)와 거절뿐이다. 라벨 없는 끝 곁의 저장 타입이 가상 관계를 따라가지 않는다는 것, 그때의 컴파일러 메모가 결과에 실리지 않는다는 것은 엔진 코드(`engine/src/cypher/compile.rs` 의 `notes` — 쓰는 곳이 컴파일러 밖에 없음)에서 읽었다. 타입 없는 합집합이 타입 준 홉보다 느리다는 것은 엔진 문서(`docs/cypher.md`)의 설명이고, 이 통합에서는 재지 않았다.
