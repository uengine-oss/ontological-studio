# relationship-suggest — 시험과 증거

| 무엇 | 명령 | 결과 |
|---|---|---|
| 엔진 회귀 16번 (측정 문장) | `bash vendor/ontological/tests/run.sh` (시험 서버) | `results/engine-16-fabric-profile.txt` — 전체 17/17 (2026-11-06). 2026-11-15 5회차 통합 현재 엔진 회귀는 27개(백업 왕복 포함, 엔진 0013 — 26번 `26_fabric_source_catalog.sql` 이 `SHOW TABLES` 의 `kind`·`primary_key`, `SHOW COLUMNS`·`SHOW COLUMN STATS` 의 `primary_key` 를 본다)이고 모두 통과했다 — 이 폴더에는 다시 돌린 출력이 없다 |
| 판단 모듈 단위 시험 (처음 판) | `runtime/studio/python/bin/python3 -I resources/relinfer/test_relinfer.py` | `results/unit-relinfer.txt` — 26 통과 |
| 판단 모듈 단위 시험 (relinfer 1.3.0) | `cd resources/relinfer && ../../runtime/studio/python/bin/python3 -B -m unittest -v test_relinfer` | `results/unit-relinfer-1.3.0.txt` — **89 통과** (2026-11-15 이 스펙을 쓰며 다시 돌림). relinfer 1.4.0(고정 커밋 24c052c 복사본): 2026-11-15 4회차 통합에서 **91 통과**, 개발용 점수 87.8% · 85.3%(`--mirror hard` 도 같음). **relinfer 1.6.0(고정 커밋 eaed1e8)**: 2026-11-15 5회차 통합에서 `cd resources/relinfer && ../../runtime/studio/python/bin/python3 -m unittest test_relinfer` **110 통과**, `python3 test/relinfer-score.py` 143/139/122 → 87.8% · 85.3%, `--mirror hard` 도 같다(복사본 = 고정 커밋은 `test/relinfer-vendored.test.js` 2) |
| 앱 E2E (S2) | `ONTOLOGY_LITE_USER_DATA=<새 폴더> node scripts/e2e-grounding.js --dev` | `results/e2e-grounding.txt` — S2 5/5 (2026-11-06) · `docs/benchmark/e2e/grounding-result.json` — **11/11** (2026-11-15 5회차 통합에서 다시 돌림 — 엔진 0013·relinfer 1.6.0 빌드, 잰 제안 9개 그대로, S2 7항목 + S3 4항목). 잰 제안 **9개**(같은 이름 5 · 다른 이름 2 · `code_values` 2), 확인 못 한 후보 5, 0.23 s |
| 화면에서 아홉 (4회차 통합) | 실제 앱 데이터소스 탭 「관계 제안」, 새 그래프 `scm`, 창 1280×720 (통합 검증 폴더 `ui-check.js`) | 표 `table.fds-suggest` 9행, 그 가운데 `crm.sales_order.sku_code`·`wms.stock_daily.sku_code → erp.item.item_id`(「이름 code_values」) · 「거른 후보」 첫 칸 305 px |
| 레거시 모더나이저 | robo-data-catalog `feat/fk-inference-v2`: `python -m unittest discover -s tests -t .`, `python -m tests.live_postgres` | 16 통과 · 실제 PostgreSQL 에서 7개 (relinfer 1.3.0 이전 판 기준 — 아래 「남은 것」) |
| 브리지 옵션·결과 전달 | `node --test test/fabric-suggest.test.js` | 6 통과 — 출력은 `../../ontological-studio_answer-path/e2e/results/node-direct-sql-and-suggest.txt`(direct-sql 시험과 함께). `node --test test/*.test.js` 전체는 2026-11-15 5회차 통합에서 **39개 중 38 통과** · 1 건너뜀(Vault; deploy-variant 3 포함) |
| 「확인 못 한 후보」 화면 (2026-11-15) | 실제 앱에서 제안 받기 → 펼치기 → 하나 고르기 → 초안 계획 (검증 단계 스크립트, 저장소 밖) | 6/6 — 접혀 있음, 5개, 고르면 하나 늘어남, 초안에 실림, 안 고른 것은 빠짐. 영어 모드에서 번역 안 된 글 0 |
| 예제 측정 시간 (2026-11-15) | 브리지 `POST /fabric/relationships/suggest` (erp·wms·crm) | 0.15~0.23 s (relinfer `elapsed_ms` 113~141: catalog 62~93 · stats 29~34 · checks 4~13 · judging 2~3). `grounding-result.json` 의 한 번: `elapsed_ms` 102, `checks` 10 |
| 개발용 점수 | `python3 test/relinfer-score.py` (픽스처 `test/fixtures/relinfer-dev/`) | 조율용 — 스펙 시나리오의 증거로 쓰지 않는다. 수치는 DEVELOPMENT.ko.md |

## 스펙 시나리오 ↔ 시험

| 시나리오 | 시험 |
|---|---|
| 상태 값은 키처럼 보이지 않는다 / 실제 참조 | 엔진 16번 |
| 예제 업무 DB 세 곳에서 관계를 제안받는다 | e2e-grounding: `S2 same-name references`, `S2 references across datasources`, `S2 no status…`, `S2 every suggestion has a unique parent` · 아홉이라는 수는 `grounding-result.json` 의 `suggestions.relationships`(9)와 위 「화면에서 아홉」 |
| 제안대로 만든 관계로 두 DB 를 잇는 질의 | e2e-grounding: `S2 three hops over suggested relationships` |
| 화면이 뷰·이력 표를 원본과 함께 보인다 | 단위 `CopiesTests.*`, `MirrorViewTests.test_catalog_kind_still_wins` — 화면은 자동 시험 없음(예제에는 뷰·이력 표가 없다) |
| 예제의 빈 열 후보 | e2e-grounding: `S2 every table entry lists its key candidates`, `grounding-result.json` 의 `suggestions.unverified`(5개) · 「확인 못 한 후보」 화면 검증 6/6 |
| 다른 데이터소스에 원본을 비추는 표 | 단위 `MirrorViewTests.test_projection_view_nullable`·`test_view_schema_sorts_first_and_says_not_null`·`test_full_copy_in_a_smaller_schema`·`test_mirror_checks_reuse_and_budget` · 브리지 `the judgement comes back as relinfer made it (unverified links, mirrors, timing)`. 「사본 …」 화면 문구는 자동 시험 없음 |
| 키만 같은 1:1 표는 사본이 아니다 | 단위 `MirrorViewTests.test_related_tables_sharing_references_are_not_copies`, `test_mutual_copies_never_reject_both` |
| 인구 열과 일련번호 키 | 단위 `ValueOnlySerialTests.*` (3) |
| 예제의 일별 재고 표 | `grounding-result.json` 의 `suggestions.no_key`(`wms.stock_daily`) · 단위 `MeasureAndKeyCandidateTests.test_key_candidates` |
| 선언된 키가 날짜 열이다 | 단위 `TinyTableTests.test_declared_key_always_first` |
| 판매 주문의 품목 코드 | `grounding-result.json` 의 `crm.sales_order.sku_code>erp.item.item_id`(`code_values`, 0.41) · 단위 `CodeReferenceTests.test_code_reference` |
| 코드 하나가 부모에 없다 | 단위 `CodeReferenceTests.test_code_reference_needs_every_value` |
| 작은 참조 표를 가리키는 역할 열 | 단위 `RolePrefixTests.*` (4) |
| 이전 주문 | 단위 `SelfReferenceTests.*` (2) |
| 나중에야 채워지기 시작한 열 | 단위 `SparseAndEmptyTests.*` (5) |
| 빈 번호로 매긴 운송 방식 표 | 단위 `LookupReviewTests.*` (5) |
| 화면에서 검토 후보를 본다 | **자동 시험 없음** — 예제 데이터에는 검토 후보가 생기지 않는다. 화면 코드는 `overlay/studio-frontend/src/lite/FabricDataSourcePanel.vue` 의 `REVIEWS`·`alternativesLabel` |
| 행 하나짜리 설정 표 | 단위 `TinyTableTests.*` (6) |
| 묶어 재도 하나씩 잰 것과 같다 | 단위 `RoundTests.*` (3), `SuggestRunnerTests.test_parallel_matches_relinfer` |
| 예제 세 데이터소스의 측정 시간 | 위 「예제 측정 시간」(2026-11-15, 수동 측정) |
| 실제 PostgreSQL 의 예제 업무 DB | robo-data-catalog `tests/live_postgres.py` |

## 남은 것

- 레거시 모더나이저 시나리오는 이제 「데스크톱과 같은 아홉 관계」다(데스크톱이 예제에서 아홉을 제안함을 4회차 통합에서 실제 앱으로 확인). robo-data-catalog 의
  `tests/live_postgres.py` 가 아홉을 저장하는지는 이번에 돌려 보지 않았다(그 저장소의 시험이 아직 일곱을 기대하면 그쪽에서 고쳐야 한다).
