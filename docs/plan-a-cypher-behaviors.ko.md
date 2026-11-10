# (a)안 — Studio 의 원천 조회를 SQL 에서 가상 노드 Cypher 로

브랜치: `feat/cypher-behaviors` (기반 `fix/fabric-linux-sql-bridge`). 작성 2026-11-10.

## 목표

가상 클래스(원천에 바인딩된 클래스)의 조회·검증·골든 퀘스천 답을 **패브릭 가상 노드 위 Cypher** 로 한다.
브리지의 SQL 경로(`FABRIC_BRIDGE_SQL`)를 끈 상태에서 구축 → behavior → 실행 검증이 끝까지 된다.

- 계층 규칙(HANDOVER §6)을 지킨다: Studio 는 Bolt(Cypher)와 패브릭 문장만 쓴다.
- 기존 SQL behavior 는 그대로 둔다(`behavior_type = 'sql'`). 새 종류 `'cypher'` 를 더한다 — 이 판별자는 원래
  "두 번째 종류"를 위해 만들어 둔 것이다(`session_store.class_behaviors.behavior_type`).

## 현황 (조사 결과)

| 영역 | 파일 | SQL 의존 |
|---|---|---|
| 실행 계층 | `ontology/datasource_exec.py` (788줄) | 템플릿 렌더(`{{param}}` → 리터럴), 테이블 범위 검사, `run_direct_sql`, MindsDB 문장 |
| 구축 도구 | `ontology/tools.py` | `datasource_query_preview`, `class_bind_datasource`(스모크), `behavior_create/invoke`, `datasource_sql_query`, `datasource_view_create/drop` — 13곳 |
| REST | `ontology/datasource_api.py` | 바인딩 검증, behavior preview/invoke — 2곳 |
| 런타임 | `ontology_runtime/entity_resolution.py`(5), `ontology_mcp/runtime_adapters.py`(2), `quality/expectations.py`(2), `ontology/causal_ontology.py`(1) | `run_direct_sql` |
| 저장·발행 | `agent_session/session_store.py`, `ontology/publish.py`, `ontology_runtime/graph_schema.py` | `sql_template` 컬럼·발행 속성 |
| 화면 | `frontend/src/features/ontology/DataSourceBindingPanel.vue` | SQL 템플릿 편집 |
| 스킬 | `skills/ontology-build/references/datasource-binding.md` 외 | "SQL 템플릿을 쓴다" |

엔진(Ontological Cypher) 실측 — 통신 데이터셋 그래프 `telecom`:

| 패턴 | 지금 |
|---|---|
| 집계·정렬·`$param`·관계 없는 값 조인 | 됨 |
| `date()` · `duration()` · 날짜 산술 | 없음 |
| `head()` | 없음 (상류 main 에는 있음) |
| 배열 속성 `UNWIND` | 안 됨 — 원천 `integer[]` 가 문자열 속성으로 매핑됨 |
| `WHERE NOT a:Label`, 패턴 술어 | 상류 main 에 있음 |

## 단계

### P0. 엔진을 상류 최신으로 — 완료 (269acae)
- `uengine-oss/ontological-db` main(42bb77b, 스냅숏보다 30커밋 앞) 위로 `patches/ontological/0001~0006` 을 rebase.
  충돌 3건(0003 엔진 목록, 0004 collect NULL, 0005 50쌍 초과) 해결.
- `fetch-sources.sh` 기준을 `exp/virtual-fabric + 9b88b3a` 에서 `ontological-db main` 으로 바꾸고 `sources/ontological` 스냅숏 갱신.
- 완료 조건: 빌드, 엔진 SQL 테스트, 데이터셋 소스 5 + 가상 노드 13 재등록, 미리보기·관계 생성 검사 통과.

### P1. 엔진 Cypher 보강 — 완료 (patches/ontological 0007, 상류 PR 대상)
- 시간: `date()`, `datetime()`(인자), `duration('P1D')`, `date/datetime ± duration`, `date.truncate`, `.year/.month/.day` 접근.
- 배열: 원천 `int[]`/`text[]` → 배열 속성(`int8[]`/`text[]`) 매핑, `UNWIND n.arr`, `x IN n.arr`.
- 완료 조건: 골든 퀘스천 21개 중 시간·배열 문항(H16·H17 등)이 Cypher 로 정답.
- 결과: `date()`·`date({timezone})`·`date('…')`·`datetime(…)`·`localdatetime(…)`·`duration('P1D'|{days…})`·
  `date.truncate`·`datetime.truncate`, `date ± duration` 은 date, 문자열 `+` 는 이어붙이기, 원천 배열 → jsonb 리스트
  속성(UNWIND·IN·size), `$p IN list` 타입 유지, 쓰기 절 `datetime('…')` 이 지금 시각을 넣던 결함.
  엔진 회귀 17개 통과(`15_temporal_and_lists.sql` 추가). 통신 데이터 실측: KST 어제 티켓 16건, 케이블 31 경유 회선 26건 — 원천 SQL 과 일치.
- 엔진에 아직 없는 것: 시각 값의 `.year`/`.month` 접근(대신 `date.truncate`·문자열 비교), `duration.between`.

### P2. Studio — Cypher behavior — 완료 (patches/studio-backend 0006)
- 바인딩: `class_bind_fabric(class, graph, label, column_map…)` — 클래스 → 가상 노드 라벨. 행이 없으면 SQL 바인딩과 같은 `virtual`.
- behavior: `behavior_type='cypher'`, 템플릿은 Cypher + Bolt 매개변수(`$name`). 문자열 렌더링이 없어져 주입 위험이 준다.
  - 검사: 읽기 전용(쓰기 절·CALL 금지), 바인딩된 라벨만 참조, 매개변수 선언 일치, `LIMIT` 은 시스템이 붙임.
  - 생성 시 실제 실행(LIMIT 1)으로 검증 — 지금 SQL 과 같은 계약.
- 실행: `datasource_exec.run_cypher(graph, query, params)` (Studio 의 Bolt 드라이버).
- `behavior_invoke`, REST preview/invoke, MCP 어댑터, 엔티티 해석, 품질 기대값, 인과 — 바인딩 종류에 따라 분기.
- 완료 조건: `FABRIC_BRIDGE_SQL` 끈 상태에서 구축 에이전트가 바인딩·behavior 생성·검증까지 501 없이 끝냄.
- 결과 (`patches/studio-backend/0006-fabric-cypher-behaviors.patch`, 새 모듈 `ontology/fabric_cypher.py`):
  - 바인딩은 새 도구 없이 `class_bind_datasource("…", "fabric:<그래프>", "<라벨>")` — 컬럼은 가상 노드 속성으로 검증.
  - behavior 는 Cypher 템플릿(`{{param}}` → 타입이 있는 Cypher 리터럴, 기준 별칭 `n`), `behavior_type='cypher'` 로 저장·발행.
    Bolt `$param` 대신 리터럴 렌더를 택했다 — 기존 SQL 렌더러의 값 검사를 그대로 쓰고, 미리보기에 실제 실행 문장이 보인다.
  - 검사: 읽기 전용 절만, 바인딩된 라벨만, 선언된 매개변수만, `LIMIT` 은 시스템이, 생성 시 실행 검증.
    엔진이 별칭이 패턴 변수와 같을 때(`count(*) AS n`) 집계를 틀리게 하므로 그 질의는 거부한다.
  - SQL 을 만드는 내부 경로(엔티티 조회·해석, 인과 프레임)는 단일 테이블 SQL → Cypher 번역(`sql_to_cypher`)으로,
    품질 규칙은 Cypher 집계(`compile_cypher`)로. 실행은 Studio 의 Bolt 드라이버(읽기 세션, 시간 상한).
  - `datasource_list` 에 패브릭 그래프·라벨, `datasource_describe("fabric:<g>")` 에 속성·샘플.
  - 런타임 실측(통신 그래프): 바인딩 2, behavior 생성·호출(케이블 31 경유 회선, KST 어제 티켓), 거부 3종(SQL·쓰기·범위 밖),
    엔티티 조회, 미리보기·ad-hoc, 품질 4규칙, 인과 프레임 — 모두 브리지 SQL 경로를 거치지 않음.

### P3. 키 맞춤 = 뷰 노드
- MindsDB 뷰(`datasource_view_create`) 대신 패브릭 뷰 노드: `CREATE VIRTUAL NODE X IN g KEY k AS SELECT …`.
  브리지에 구조화된 쓰기 경로 + dry-run 추가, Studio 도구 `fabric_view_node_create`.
- 관계: `CREATE VIRTUAL RELATIONSHIP` (타입 검사는 0006 에서 이미 함).

### P4. 화면·스킬
- `DataSourceBindingPanel.vue`: Cypher 템플릿 편집·미리보기 (overlay/patch).
- 스킬 문서: 바인딩/behavior 작성 규칙을 Cypher 로, 엔진이 지원하는 함수 목록 명시.

### P5. 검증
- 통신 데이터셋 21문항을 Cypher behavior 로 → `eval/expected_answers.json` 과 비교.
- 예제(공급망) e2e 회귀, `FABRIC_BRIDGE_SQL` 끈 상태 기본값으로.

## 일정 (1인)

| 단계 | 기간 |
|---|---|
| P0 | 1~2일 |
| P1 | 4~6일 |
| P2 | 6~8일 |
| P3 | 2일 |
| P4 | 2~3일 |
| P5 | 2일 |
| 합계 | 약 3~4.5주 |

## 저장소

| 저장소 | 쓰임 | 접근 |
|---|---|---|
| `uengine-oss/ontological-studio` | 이 패키지 (브랜치·패치) | 읽기·쓰기(로컬), push 는 요청 시 |
| `uengine-oss/ontological-db` | 엔진 — P0 기준, P1 상류 PR | 읽기 됨(`~/upstream/ontological-db`). push 권한 필요 |
| `uengine-oss/ontology-studio` (`feat/kinetic-action-layer` 4d6844d) | Studio — P2~P4 를 상류에 반영할 곳 | 읽기 됨(`~/upstream/ontology-studio`). push 권한 필요 |
| `ontological-fabric` (스냅숏의 원래 출처) | — | 찾을 수 없음. `ontological-db` main 에 합쳐진 것으로 보임(dc9cbd9 "virtual fabric") |
