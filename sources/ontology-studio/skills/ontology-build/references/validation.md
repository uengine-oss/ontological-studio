# 검증과 최종 리포트 (Phase 3)

## 1. 그래프 상태 확인

`graph_stats` 도구로 전체 그래프 상태를 확인합니다 (클래스별 노드 수, 관계 유형별 수).

`virtual_classes` 항목은 Neo4j 노드가 없는 가상 클래스입니다. **노드 수 0은 정상입니다.**

## 2. 각 골든 퀘스천을 해소 경로에 따라 실제로 실행한다

- **graph 로 답하는 질문** → `neo4j_cypher` 로 실제 Cypher 실행
  (읽기 전용 검증에서는 MATCH / WITH / RETURN 만 사용하세요. CALL 은 차단됩니다.)
- **behavior 로 답하는 질문** → **`behavior_invoke` 로 실제 SQL 실행.** 반드시 실제 행
  (`row_count > 0`)을 확인하세요.
- **hybrid 질문** → Cypher 결과의 키 값을 `behavior_invoke` 의 인자로 넘겨 두 결과가 실제로
  연결되는지 확인하세요.

**경로 설명만으로는 불충분합니다.** 실제로 실행해야 검증입니다.

## 3. 판정

- **PASS**: 질문에 답할 수 있는 노드/관계 또는 실제 행이 존재
- **FAIL**: 누락된 클래스, 관계, 데이터를 식별. **`row_count` 가 0이면 FAIL 입니다.**

## 4. FAIL 이 있으면

- **스키마 갭** → Phase 1 로 돌아가 클래스/관계 추가
- **데이터 갭** → Phase 2 로 돌아가 추가 파싱 또는 파서 수정
- **behavior 갭** → `base_conditions` 가 너무 좁지 않은지, 조인·필터가 맞는지
  `datasource_query_preview` 로 확인한 뒤 behavior 수정

최대 3회 반복합니다.

## 5. 검색 힌트 파일 생성 (질의 응답 모드를 위한 피드백)

현재 그래프의 스키마와 데이터를 분석하여 execute 로 `<출력경로>/_search_hints.json` 저장:

```json
{"classes": ["클래스명"],
 "searchable_properties": {"클래스명": ["title", "content", "name"]},
 "sample_queries": [{"description": "설명", "cypher": "MATCH ..."}],
 "keyword_fields": ["title", "content", "name"],
 "virtual_classes": [{"class": "SalesOrder", "datasource": "erp", "table": "orders",
                      "behaviors": ["orders_by_customer"]}],
 "question_routing": [{"question": "Q", "resolution": "graph|behavior|hybrid",
                       "behavior": "SalesOrder.orders_by_customer"}]}
```

이 파일은 질의 응답 에이전트가 최적 검색 전략을 자동으로 결정하는 데 사용됩니다.

## 6. 최종 리포트

사람이 읽는 한국어 요약을 먼저 작성하고, 마지막에 아래 형식의 JSON 코드 블록을 **반드시**
포함하세요.

````
```ontology_build_report
{
  "intent": "사용자 구축 의도",
  "summary": "이번 구축/개선으로 무엇을 맞췄는지 한 줄 요약",
  "next_action": "사용자에게 요청할 다음 검토 액션 또는 남은 한계",
  "golden_questions": [
    {
      "question": "Golden Question 원문",
      "answer": "현재 온톨로지가 제공하도록 만든 답변 또는 답변 초안",
      "status": "answerable | partially_answerable | not_yet_answerable",
      "confidence": "high | medium | low",
      "resolution": "graph | behavior | hybrid",
      "evidence_row_count": 0
    }
  ],
  "golden_commands": [
    {
      "command": "골든 커맨드 원문",
      "class": "Equipment",
      "action": "setMaintenanceMode",
      "steps": ["mes", "cmms", "aps"],
      "verified": true,
      "note": "dry-run plan 허용 3건 · 거부 1건(담당 공장 아님) — 또는 '앞 액션의 보상으로 실현'"
    }
  ]
}
```
````

리포트에는 노드/관계 통계, 각 골든 퀘스천별 Cypher 쿼리와 답변 경로, 검증 결과(PASS/FAIL)를
함께 담습니다.

`golden_commands` 는 골든 커맨드가 주어졌을 때만 넣습니다 (`references/golden-commands.md`).

**`question` 은 사용자가 입력한 골든 퀘스천과 동일한 문장을 유지하세요.** 다듬으면 사용자는 자기
질문이 검증됐는지 알 수 없습니다.
