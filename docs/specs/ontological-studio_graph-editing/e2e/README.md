# graph-editing — 시험과 증거

| 무엇 | 명령 | 결과 |
|---|---|---|
| 앱 E2E (S7) | `ONTOLOGY_LITE_USER_DATA=<새 폴더> node scripts/e2e-graph-editing.js --dev` — 실제 마우스로 노드를 끌고, 앱을 한 번 다시 켠다 | `results/e2e-graph-editing.txt`, `results/graph-editing-result.json` — 18/18, 그림 `results/0*.png` |
| 영어 모드 | `ONTOLOGY_LITE_USER_DATA=<새 폴더> node scripts/e2e-graph-editing.js --dev --en` | `results/graph-editing-en-result.json` — 3/3, 그림 `results/en-0*.png` |
| 4회차 통합 (2026-11-15) | 위 두 명령, 이 폴더의 `runtime/`(엔진 0011 · 백엔드 0014 · SPA 0014) | 18/18 · 영어 3/3 — 결과 파일·그림은 이 실행의 것으로 바뀌었다. 영어 모드는 첫 실행이 4초 만에 `Target page … has been closed` 로 끝났고(작업 세션이 그 순간 다시 시작됨), 다시 돌려 3/3 |
| 백엔드 단위 시험 (REST) | 백엔드 시험 패치 0001~0007 을 얹은 사본에서 `pytest backend/tests/modules/ontology/test_glossary_store.py -k rest` | 3 통과 (전체 1209 통과 — 실패 2·오류 10 은 시험 사본에 마켓플레이스 파일이 없어 나는 기존 것) |
| 회귀 | `node scripts/e2e-parity.js --dev` (S6) | 10/10 |

| 시나리오 | 시험 |
|---|---|
| 끌어 놓은 뒤 스키마를 고친다 | S7 `drag: …`, `schema change: every node …`, `… did not jump`, `… still selected, with its new property` |
| 다른 탭에 다녀오거나 앱을 다시 켠다 | S7 `tab switch: …`, `restart: …` |
| 에이전트가 클래스를 더한다 | S7 `schema change: the new class sits next to its neighbor, on free ground` |
| Carrier 를 Forwarder 로 | S7 `rename: …` (2) |
| Shipment 의 행위 | S7 `view: Shipment lists its Cypher behavior …` |
| 액션이 있는 클래스 | S7 `the sample has actions to show`, `view: <클래스> lists its actions` |
| Cypher behavior 를 그 자리에서 고친다 | S7 `edit: the behaviors are in the class edit form`, `edit: description saved, …`, `behavior edits: nothing moved` |
| Cypher behavior 를 더하고 지운다 | S7 `edit: a new Cypher behavior …`, `edit: deleting removes it from the store` |
| 액션은 편집기로 | S7 `action: ✎ opens the 정보 tab editor on that action` |
| REST 로 Cypher behavior | `test_rest_saves_a_cypher_behavior_and_reads_it_back_with_its_template`, `test_rest_reading_an_unknown_behavior_is_an_error_value` |
| 영어 모드의 클래스 자세히 보기 | S7 `--en` (3) |
