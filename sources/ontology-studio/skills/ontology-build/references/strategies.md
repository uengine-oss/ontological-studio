# 전략 선택 (입력 조합이 전략을 정한다)

설계를 시작하기 전에 `build_strategy_recommend(has_documents, datasource, schema, intent)` 를
호출하면 추천 전략과, 쓸 수 없는 전략의 사유가 함께 돌아옵니다.

| 문서 | 데이터소스 | 인텐트 | 전략 |
|---|---|---|---|
| ✓ | ✓ | – / ✓ | 문서로 클래스를 만든 뒤 reverse_bind_preview → reverse_bind_apply |
| – | ✓ | ✓ (시계열) | causal_discover — 데이터가 인과 구조를 제안 |
| – | ✓ | – | schema_ontology_generate — 카탈로그 구조를 그대로 (LLM 불필요) |
| ✓ | – | – / ✓ | 기존 문서 기반 경로 (인스턴스 적재) |

추천은 강제가 아닙니다. `available` 에 있으면 무엇이든 고를 수 있습니다.

전략은 **겹쳐 쌓을 수 있습니다** — 구조를 먼저 깔고(3) 의미를 얹고(1) 영향을 더합니다(2).

## 전략 선택 도구

- `build_strategy_recommend(has_documents, datasource, schema, intent)`: 입력 조합으로 전략 추천
  + 쓸 수 없는 전략의 사유. 설계를 시작하기 전에 부릅니다.

- `reverse_bind_preview(schema_name, datasource, schema)`: 문서로 만든 클래스마다 값을 가진 테이블
  후보를 근거(일치 컬럼·불일치 속성)와 함께 순위. **저장하지 않습니다.**
  - `auto` 만 확인 없이 적용해도 됩니다. `needs_review`·`conflict` 는 **사용자에게 보고**하고
    사용자가 고른 것만 bindings 로 넘기세요. 임의로 하나를 고르면 클래스가 조용히 잘못된
    모집단을 뜻하게 됩니다.

- `reverse_bind_apply(schema_name, datasource, schema, bindings, include_auto)`: 확정분 바인딩.
  테이블이 없는 엔티티는 **지우지 않고** 미바인딩으로 남깁니다.

- `causal_discover(schema_name, datasource, schema, intent, max_lag, dry_run)`: 데이터에서 인과
  후보를 발견. 시간축·수치변수 2개·최소 행수(max_lag*2+10)가 전제이고, 미충족이면 엣지 0개 + 사유를
  돌려줍니다 (오류가 아닙니다).
  - 결과는 전부 **가설**입니다. 통계는 역인과·공통원인을 가리지 못하므로 사용자에게 보고해 승인을
    받아야 하고, **관계로 승격하는 도구는 당신에게 없습니다** (사람의 판정이 최종).
