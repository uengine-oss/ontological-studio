# 설계 — 구축 브리프 권장 전략이 고른 데이터소스를 보게

구현을 마친 뒤 실제에 맞춰 쓴 설계다(변경 · 근거 · 고르지 않은 안).

## 원인

```mermaid
sequenceDiagram
    participant U as 사용자
    participant P as 브리프 화면 (OntologyBuildBriefPanel.vue)
    participant H as useOntologyStudio.js
    participant B as Studio 백엔드 /api/build-strategy/recommend
    participant F as 패브릭 브리지 /api/datasources/<ds>/schemas
    U->>P: 데이터소스 칩 9개를 한 번씩 누름
    P->>H: toggle-datasource → { name, schemas: [] }
    P->>F: 스키마 목록 (데이터소스마다)
    F-->>P: [{ name: <ds> }] — 늘 하나, 데이터소스와 같은 이름
    Note over P: 스키마 칩은 보이지만 따로 눌러야 schemas 에 들어감
    U->>P: 3단계에서 구축 의도 입력
    P->>P: selectedSchemaTargets = (ds, schema) 짝 → 0개
    P->>B: 0.1.4 — 짝의 첫째만, 없으면 datasource="" 
    B-->>P: has_datasource=false → 「문서 기반 — 바인딩할 데이터소스가 없습니다」(문서 없으면 카드 없음)
```

- 패브릭 데이터소스는 Oracle 스키마 · PostgreSQL 스키마 · MySQL 데이터베이스 하나를 가리키고, 브리지는 그것을 「데이터소스와 같은 이름의 스키마 하나」로 답한다(`src/main/fabric-bridge.js`). 원래 Studio(MindsDB 데이터소스 하나에 스키마 여럿)를 위해 만든 「데이터소스 → 스키마」 두 번 고르기가 Lite 에서는 같은 이름을 두 번 누르는 일이 됐다.
- 권장 요청은 두 군데가 좁았다. 화면은 짝의 첫째만 보냈고(9개를 골라도 하나), 짝이 없으면 데이터소스가 없다고 물었다. 백엔드는 `datasource` 하나만 받았다.
- 구축 프롬프트(`_compose_build_prompt`)는 `buildDatasources` 의 이름을 그대로 쓰므로 구축 자체는 데이터소스를 썼다 — 틀린 것은 화면의 안내뿐.

## 바꾼 것

```mermaid
flowchart LR
    subgraph 화면[patches/studio-frontend/0024]
      T[데이터소스 칩] -->|스키마 목록이 하나 · 아직 고른 스키마 없음| S[그 스키마도 함께 고름]
      ST[strategyTargets<br/>고른 데이터소스 모두<br/>스키마마다 / 없으면 데이터소스만] --> R[recommendBuildStrategy targets]
      R --> C[카드: 권장 · 대상 데이터소스 N개 · 스키마별 까닭]
    end
    subgraph 백엔드[patches/studio-backend/0018]
      Q["GET /api/build-strategy/recommend<br/>datasource=…&schema=… 여러 번"] --> PT[pair_targets<br/>위치로 짝 · 겹침 · 빈 이름 정리]
      PT --> TS[시계열 검사: 고른 스키마 차례로<br/>하나라도 되면 멈춤]
      TS --> REC[build_strategy.recommend<br/>판단 표 그대로]
      REC --> OUT[inputs.datasources · targets · timeseries_checks]
    end
    R --> Q
    OUT --> C
```

### 화면 (`patches/studio-frontend/0024-build-brief-strategy-sees-every-datasource.patch`)
- `onToggleDatasource`: 고르는 클릭이고, 스키마 목록을 받은 뒤에도 그 데이터소스가 골라져 있고, 목록이 정확히 하나이며, 아직 고른 스키마가 없으면 `toggle-datasource-schema` 를 한 번 낸다. 상태를 바꾸는 길은 예전과 같은 이벤트 하나라서 구축 프롬프트 · 초안 · 「기존 스키마의 소스 불러오기」가 받는 모양(`{ name, schemas }`)이 그대로다.
- `strategyTargets`: 고른 데이터소스 모두 — 스키마를 고른 것은 스키마마다, 아닌 것은 `schema: ''` 하나. 「테이블 구조로 바로 생성」은 스키마 하나가 꼭 있어야 하므로 예전 `selectedSchemaTargets`(짝만)를 그대로 쓴다. 이제 패브릭 데이터소스는 칩 한 번에 짝이 생겨 그 목록에도 나온다.
- 늦게 온 답: 칩을 누를 때마다 · 글자를 칠 때마다 요청이 나간다(예전과 같음). 순번(`strategySeq`)을 두어 마지막 요청의 답만 카드에 쓴다 — 9개를 빠르게 고르면 요청 20번 가까이가 엇갈려 올 수 있다.
- 카드: 「대상 데이터소스 N개」와 이름 여섯 개(나머지 「외 N개」). 이름은 응답의 `inputs.datasources`(백엔드가 실제로 본 것)를 쓰고, 답이 오기 전에는 고른 것. 인과 발견을 여러 스키마에서 못 하면 스키마별 까닭을 따로 한 줄씩.
- 스키마 목록이 빈 배열이면 「스키마를 불러오는 중...」을 멈추고 「스키마 목록을 받지 못했습니다 — 데이터소스 전체를 씁니다」(받기 전 `undefined` 와 받은 뒤 `[]` 를 가른다). `loadDatasourceSchemas` 는 읽기 실패도 `[]` 로 돌려주고, 패브릭 데이터소스는 스키마가 늘 하나이므로 빈 목록은 사실상 실패다 — 그래서 문구를 실패로 적고, 빈 목록은 담아 두지 않은 것처럼 다루어 그 데이터소스를 다시 고르면 다시 읽는다(고르는 클릭에서만 — 빼는 클릭은 읽지 않는다).

- 권장 요청이 2xx 가 아니면(FastAPI 422 `{detail}` · 서버 모드 프록시 503) `recommendBuildStrategy` 가 `{ error }` 로 바꿔 카드를 감춘다 — 예전에는 `{detail}` 이 이름 없는 빈 카드로 보일 수 있었다. 구축 시작은 카드와 상관없다.
- 스키마 목록 읽기는 두 곳(`0021` 의 「불러온 데이터소스」 watch, 이 패치의 고르는 클릭)에서 일어날 수 있어 칩 한 번에 두 번 나갈 수 있다. 앞선 패치부터 있던 일이고 읽기가 가벼워(브리지의 `SHOW TABLES` 한 번) 그대로 둔다.

### 백엔드 (`patches/studio-backend/0018-build-strategy-recommend-takes-every-datasource.patch`)

```mermaid
classDiagram
    class build_strategy {
      <<module · 순수 함수>>
      +MAX_TIMESERIES_TARGETS = 20
      +pair_targets(datasources, schemas) list~target~
      +datasource_names(targets) list~str~
      +join_reasons(reasons) str
      +timeseries_over_targets(targets, health, read_catalog, catalog_empty, max_lag, limit) dict
      +check_timeseries_ready(catalog, max_lag) dict
      +recommend(has_documents, has_datasource, has_intent, timeseries_ready, timeseries_reason) dict
    }
    class datasource_api {
      <<FastAPI · 화면이 부름>>
      +GET /api/build-strategy/recommend(datasource[], schema[], has_documents, intent, max_lag)
    }
    class tools {
      <<구축 에이전트 도구>>
      +build_strategy_recommend(has_documents, datasource, schema, intent, max_lag)
    }
    class causal_client { +health() }
    class schema_ontology { +read_catalog(datasource, schema) +CatalogEmpty }
    datasource_api ..> build_strategy : pair_targets · timeseries_over_targets · recommend
    tools ..> build_strategy : pair_targets([ds],[schema]) · timeseries_over_targets · recommend
    datasource_api ..> causal_client : health 를 넘김
    datasource_api ..> schema_ontology : read_catalog 를 넘김
    tools ..> causal_client
    tools ..> schema_ontology
```

- `datasource: list[str] = Query([])`, `schema: list[str] = Query([])` — 같은 이름을 여러 번 받아 위치로 짝짓는다. 한 쌍만 보내는 예전 화면 · 다른 호출자는 길이 1인 목록이 되어 그대로 된다.
- 순수 함수를 `build_strategy.py` 에 더했다(서비스 없이 시험 가능 — 그 모듈의 원칙): `pair_targets`(빈 이름 빼기 · 겹침 빼기 · 같은 데이터소스가 스키마와 함께 있으면 스키마 없는 항목 빼기), `datasource_names`, `join_reasons`(까닭 하나는 그대로, 여럿은 「고른 스키마 N개 가운데 … 충족하는 것이 없습니다」 한 줄 — 읽지 못한 스키마도 세므로 「모두 충족하지 않음」이라 하지 않는다), `timeseries_over_targets`(통계 서비스 · 카탈로그 읽기는 인자로 받는다).
- 시계열 검사(`timeseries_over_targets`): 통계 서비스 확인은 한 번, 카탈로그는 고른 순서대로 읽다가 충족하면 멈추고, 한 번에 최대 `MAX_TIMESERIES_TARGETS`(20)개까지만 읽는다 — 칩을 누를 때마다 요청이 나가므로 충족하는 것이 없을 때의 최악을 막는다. 고른 것이 더 많은데 읽은 것이 모두 안 되면 까닭은 「고른 스키마 N개 가운데 앞의 20개에 … 없습니다」로, 고른 수와 읽은 수를 함께 말한다. 카탈로그 오류는 그 스키마의 까닭이 된다. 데스크톱 앱에는 통계 서비스(domain-layer)가 없어 카탈로그를 읽지 않고 「통계 서비스에 연결할 수 없습니다」 하나로 끝난다 — 데이터소스가 9개여도 비용이 늘지 않는다.
- 이 검사는 예전에 HTTP API 와 에이전트 도구 `build_strategy_recommend` 에 따로 적혀 있었다(검증에서 지적 — 이 change 가 API 만 여러 대상으로 늘리면 둘이 더 달라진다). 이제 둘 다 `timeseries_over_targets` 를 부른다. 도구는 여전히 데이터소스 · 스키마 하나를 받고(에이전트는 자기가 고른 대상 하나로 묻는다), 바뀐 것은 하나 — 카탈로그 읽기의 일반 오류가 도구 전체의 `error` 대신 인과 발견의 까닭이 된다(화면과 같은 동작).
- `build_strategy.recommend`(어느 입력에 어느 전략)는 바꾸지 않았다 — `has_datasource` 를 「하나라도 있으면」으로 넣는 것만 달라졌다.
- 오류 문구: 「카탈로그를 읽을 수 없습니다: <예외>」는 예전에도 화면에 나가던 문구다. 카탈로그는 같은 PC 의 패브릭 브리지(127.0.0.1)로 읽으므로 예외에 원천 DB 의 계정 · 비밀번호가 실리지 않는다(브리지는 비밀번호를 Bolt 파라미터로만 쓰고 응답에 넣지 않는다).

### 영어 모드
스키마별 까닭을 한 문자열로 이어 붙이지 않은 까닭: 런타임 번역기(`translate.js`)는 화면의 글 조각을 사전으로 바꾸므로, 이어 붙인 「a.s: 까닭1 / b.t: 까닭2」는 번역되지 않는다. 요약 한 줄은 사전 패턴 하나로, 스키마별 까닭은 각자 기존 사전 항목으로 번역된다. 새 사전 항목 5개(패턴 4 · 정확히 1).

## 고르지 않은 안

| 안 | 고르지 않은 까닭 |
|---|---|
| 화면만 고쳐 첫째 짝 대신 데이터소스 이름 하나만 보냄 | 「데이터소스가 있다」는 맞게 되지만 9개 중 하나만 보는 것은 그대로다. 시계열 검사도 첫째 하나뿐 |
| 화면이 대상마다 권장 API 를 따로 불러 화면에서 합침 | 요청이 N 배, 그리고 판단을 화면에 다시 쓰게 된다 — 원래 코드 주석이 막으려던 「화면과 에이전트의 판단이 갈라짐」 |
| 스키마 칩을 없애고 데이터소스 칩만 둠(Lite 전용) | 스키마가 여럿인 데이터소스(외부 Studio 백엔드 · 앞으로의 엔진)에서 고를 길이 사라지고, 「테이블 구조로 바로 생성」 · 역바인딩이 쓰는 스키마 값이 비게 된다 |
| 저장된 브리프를 불러올 때(「기존 스키마의 소스 불러오기」)도 하나뿐인 스키마를 채움 | 사용자가 저장한 선택을 말없이 바꾼다. 권장은 이제 스키마 없는 데이터소스도 세므로 불러온 브리프의 안내도 맞다 |
| 백엔드가 `targets` JSON 하나를 받음 | 같은 이름 여러 번이 FastAPI · `URLSearchParams` 의 기본이고, 예전 한 쌍 요청이 그대로 같은 꼴이다 |

## 여러 사용자 · 여러 대

- 권장 API 는 상태가 없다(요청의 입력만 본다). 서버 모드의 여러 사람 · 여러 프로젝트 워커에서도 같은 코드가 그대로 돈다.
- 권한 · 범위: 서버 모드에서 요청은 그 사람이 고른 프로젝트의 워커로만 간다(`src/server/index.js` 가 쿠키 · 계정의 프로젝트로 프록시). 워커의 Studio 백엔드는 자기 프로젝트의 Ontological DB(자기 데이터 폴더의 PostgreSQL)와 브리지만 알므로, 다른 프로젝트의 데이터소스 이름을 넣어도 그 프로젝트의 카탈로그를 읽을 수 없다 — 예전 한 쌍 요청과 같은 범위다.
- 데이터소스가 많을 때의 비용: 통계 서비스가 없으면 카탈로그를 읽지 않는다. 있으면 충족하는 스키마를 찾을 때까지, 최대 20개까지만 읽는다(예전에는 늘 1번).

## 배포

배포 구성은 바뀌지 않는다 — 새 프로세스 · 포트 · 설정 값 · 데이터 이전이 없다. 바뀌는 것은 빌드가 원천에 붙이는 패치 두 개(`scripts/build-frontend.sh` · `scripts/build-studio.sh` · `scripts/win/build-windows.sh` 가 `patches/studio-*/*.patch` 를 번호 순으로 붙임)와 영어 사전뿐이다. 다음 `npm run build:runtime` · `npm run dist`(macOS) · Windows CI 에서 반영된다. 이미 설치된 0.1.4 의 데이터 폴더는 그대로 쓴다.

```mermaid
flowchart LR
    SRC[sources/ontology-studio<br/>스냅숏] --> BF[build-frontend.sh<br/>overlay + patches/studio-frontend 0001…0024]
    SRC --> BS[build-studio.sh / win/build-windows.sh<br/>patches/studio-backend 0001…0018]
    BF --> RF[runtime/frontend]
    BS --> RS[runtime/studio/app]
    RF --> APP[앱 패키지 · 서버 모드]
    RS --> APP
```

## 재사용
- 스키마 칩의 상태 변경은 기존 `toggleBuildDatasourceSchema`(이벤트) 그대로.
- 판단 표 `build_strategy.recommend` · `check_timeseries_ready` · `schema_ontology.read_catalog` · `causal_client.health` 그대로.
- 화면 시험은 기존 `scripts/e2e.js` 와 같은 Playwright(`playwright-core`)를 창 없이(headless Chromium) 쓴다 — 돌고 있는 Studio(녹화 중인 것 포함)에 창을 띄우지 않으려고.
