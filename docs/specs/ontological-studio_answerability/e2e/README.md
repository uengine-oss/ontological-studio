# answerability — 시험과 증거

| 무엇 | 명령 | 결과 |
|---|---|---|
| 단위 시험 | Studio 백엔드에 `patches/studio-backend/0001~0005` 와 `patches/studio-backend-tests/0005` 를 얹은 사본에서 `uv run --with pytest --with httpx python -m pytest -q backend/tests` | 1111 통과(새 95개). 0001~0004 만 얹은 사본에서도 나는 2 실패·10 오류는 그대로 |
| 앱 E2E (S3) | `ONTOLOGY_LITE_USER_DATA=<새 폴더> node scripts/e2e-grounding.js --dev` — Studio MCP 에 JSON-RPC 로 직접 | `results/e2e-grounding.txt` — S3 4/4 (2026-11-06) · `docs/benchmark/e2e/grounding-result.json` — 11/11 (2026-11-15, S3 4항목 포함. `answerability.advertising` 에 `query_candidates: []`, `next_step` 없음) |
| 0006 단위 시험 | 위 사본에 `0006`(본체·시험)까지 얹고 같은 명령 | 1207 통과(0006 이 더한 96개 포함). 2 실패·10 오류는 위와 같은 환경 문제 |
| 앱 E2E (S6) | `ONTOLOGY_LITE_USER_DATA=<새 폴더> node scripts/e2e-parity.js --dev` | `results/e2e-parity.txt` — S6 10/10 · `docs/benchmark/e2e/parity-result.json` 10/10 (2026-11-15) |
| 평가 세트 | `ONTOLOGY_LITE_USER_DATA=<새 폴더> node scripts/eval-answerability.js --dev --label after` — 37문항(`docs/benchmark/eval/answerability-ko.json`, 예제 온톨로지) | `results/eval-answerability-after.txt` — 개념어를 주면 37/37(0006 전 31/37), 질문만 주면 32/37(0006 전 28/37). **0010·0012 뒤로는 다시 돌리지 않았다** |
| 0021 단위 시험 (9회차 통합) | 백엔드 패치 0001~0021 과 시험 패치 0005~0021, 같은 명령 | 2026-11-15: **1,849 통과** · 실패 2 · 오류 10(같은 12개). 0021 이 더한 26개 — `backend/tests/modules/ontology_runtime/test_round9_hints.py`: 빈도의 꼴(인용한 값으로 거르는 질문 3가지 · 값 목록 클래스의 값 순위 5가지 · 글 속성의 순위 3가지 · 「top seller」는 빈도가 아님), 질문 글의 측정값 말(말이 품목뿐 3가지 · 거래의 반대편은 그대로 빠짐 · 측정값을 부른 말이 먼저), 간접으로 닿은 기록(설명으로 · 관계 한 번 · 항목 클래스는 아님), 장소마다 개체 수(`count_distinct`·`geo_level.path` 3가지 · 장소 열 하나 · 없는 단계는 없다고 · 금액을 말하면 개체 수가 아님). 고친 기존 시험 2개(`test_answer_shape_hints.py`·`test_ranking_and_stage_scope.py` — 개체 수 순위가 이제 `count_distinct` 를 싣는다) |
| 질문 글 단계·빈도·개체 수 (0021, 9회차 통합 실제 앱) | 이 저장소의 `runtime/`(백엔드 0021), 새 데이터 폴더(예제 적재 오류 0 · 노드 36 확인 뒤), 합성 주문·송장 초안(지어낸 값)에 agent-bridge `act` 로 `ontology_check_answerable`(통합 검증 폴더의 `verdict-check9.js`·`verdict-check3.js`·`rank-check.js`) | 「What is the total quantity for each product?」·「product 별 수량 합계는?」(말 `product` 하나) → `from_question` 단계 선택 `InvoicePart.quantity`·`OrderPart.quantity`, `answer_each`, `classes [Product, InvoicePart, OrderPart]`, `each_stage` · 「Which channel appears most often on orders?」 → `frequency [Order.channel]` · 「Which carriers are used most?」 → `frequency [OutboundShipment.carrier]` · 「Which product has the most clients?」 → `count_distinct`(`Client`, `Client.clientid`) · 「Which client placed the most orders?」 → `count_distinct`(`Order`, `Order.orderid`) · 7·8회차 경우(billed · sold · biggest client · longest delivery · popular channel · top client segments) 그대로. 간접 기록의 `direct_measures`·`geo_level` 은 합성 원천에 그런 꼴이 없어 단위 시험으로만 보였다. 결과는 저장소 밖(`gap-r9-verify/logs/verdict-check9.log` 등) |
| 0020 단위 시험 (8회차 통합) | 백엔드 패치 0001~0020 과 시험 패치 0005~0020, 같은 명령 | 2026-11-15: **1,823 통과** · 실패 2 · 오류 10(같은 12개). 0020 이 더한 41개 가운데 이 스펙의 것 — `backend/tests/modules/ontology_runtime/test_stage_flows.py`(14 — 흐름 판정 `_same_flow`·`_flow_groups`, 꾸밈말이 한쪽을 고름 4가지, 꾸밈말 없이도 두 쪽을 한 선택에 묶지 않음, 흐름과 단계 말을 함께, 한 흐름의 두 단계는 둘 다 3가지, 함께 닿는 거래 상대는 단계를 고르지 않음, 단계 말은 여전히 한 단계를 고름 2가지, 7회차 동의어 경우 그대로) · `test_ranking_frequency_geo.py` 의 `frequency`·`direct_measures`·`geo_level` 시험(`test_a_frequency_question_about_a_text_attribute_counts_whole_values` 4가지, `test_a_measure_held_by_the_record_itself_is_named_directly`, `test_no_direct_measure_when_the_record_has_no_such_column`, `test_the_named_place_level_is_the_grouping_column`, `test_no_place_level_hint_without_a_place_word`) |
| 흐름·빈도 (0020, 8회차 통합 실제 앱) | 이 저장소의 `runtime/`(백엔드 0020), 새 데이터 폴더, 합성 주문·송장 초안(지어낸 값)에 agent-bridge `act` 로 `ontology_check_answerable`(통합 검증 폴더의 `verdict-check3.js`) | 7회차 경우 그대로 — 「units … billed」 `preferred: InvoicePart` · 「units invoiced」 `measure_word: units`·`preferred: InvoicePart` · 「… sold」 `answer_each`·`each_stage` · 「biggest client」 두 기준. 새로 — 「Which channel is the most popular?」 → `frequency.properties: [Order.channel]`, `ranking` 없음 · 「Which are the top client segments?」 → `frequency.properties: [Client.segment]`, `ranking` 없음. 합성 원천에는 거래의 반대편·장소 단계 열이 없어 흐름 고르기·`side_words`·`geo_level` 은 단위 시험으로만 보였다. 결과는 저장소 밖(`gap-r8-verify/logs/verdict-check.log`) |
| 0019 단위 시험 (7회차 통합) | 백엔드 패치 0001~0019 와 시험 패치 0005~0019, 같은 명령 | 2026-11-15: **1,782 통과** · 실패 2 · 오류 10(같은 12개). 0019 가 더한 52개 가운데 이 스펙의 것 — `backend/tests/modules/ontology_runtime/test_ranking_and_stage_scope.py` 의 단계 말 시험(`test_a_stage_word_covered_any_way_selects_the_stage` 3가지, `test_a_class_synonym_that_is_not_in_the_class_name_selects_the_stage`, `test_a_synonym_on_one_stage_still_lists_the_other_stage`, `test_without_a_stage_word_every_stage_is_still_answered` 2가지, `test_the_product_class_touching_both_stages_picks_neither`) |
| 단계 선택 (0019, 7회차 통합 실제 앱) | 이 저장소의 `runtime/`(백엔드 0019), 새 데이터 폴더, 합성 주문·송장 초안(지어낸 값)에 agent-bridge `act` 로 `ontology_check_answerable`(통합 검증 폴더의 `verdict-check2.js`), 같은 초안에 답하는 턴(`turns.js`, 추가 문항 X2) | 「units of each product were billed」 → `preferred: InvoicePart`, `stage_words: [billed]` · 「units were invoiced per product」(개념어 「units invoiced」) → `measure_word: units`, `preferred: InvoicePart` · 「… were sold」 → `answer_each: true`, `stages: [InvoicePart.quantity, OrderPart.quantity]`, `each_stage` · X2 의 답은 송장 단계만(Belt XS 56 · Widget S 15 · Motor L 8 · Gear M 6). 결과는 저장소 밖(`gap-r7-verify/logs/verdict-check.log`, `gap-r7-verify/run/turns-r7int-extra.json`) |
| 0018 단위 시험 (6회차 통합) | 백엔드 패치 0001~0018 과 시험 패치 0005~0018, 같은 명령 | 2026-11-15: **1,730 통과** · 실패 2 · 오류 10(같은 12개). 0018 이 더한 21개 — `test_answer_shape_first_line.py`(단계마다·두 기준은 첫 줄에서, 머리말 뒤면 `where: first_line`, 판정의 `rule`). 6회차에 시험 픽스처 이름을 바꿨다(`sitecityid` → `homecityid`, `OrderLine` → `OrderPart`, `InvoiceLine` → `InvoicePart`, `expecteddeliverydate` → `promiseddeliverydate`) — 바꾸기 전후 1,709 · 2 · 10 그대로 |
| 0015~0017 단위 시험 (5회차 통합) | Studio 원본에 백엔드 패치 0001~0017 과 시험 패치 0005~0017 을 번호 순서로 얹은 사본에서 같은 명령 | 2026-11-15: **1,709 통과** · 실패 2 · 오류 10(원본부터 있던 것). 0017 이 더한 61개 — `test_answer_shape_hints.py` 24(판정의 `answer_shape`·기간 쌍·순위 말) · `test_measures_checked_by_values.py` 14 · `test_answer_shape_and_cli_missing.py` 22 · `test_answer_choices.py` 1 |
| 5회차 통합 앱 질의 (판정·답의 모양) | 이 저장소의 `runtime/`(엔진 0013 · 백엔드 0017), 개발 실행·새 데이터 폴더, 예제 15문항 × 3 + 합성 주문·출고·송장 11문항 × 3 | DEVELOPMENT.ko.md 「5회차 통합 검증」 — 결과는 저장소 밖(`gap-r5-verify/run/`) |
| 0010·0012 단위 시험 | Studio 원본에 백엔드 패치 0001~0012 와 시험 패치 0005~0012 를 번호 순서(같은 번호는 백엔드 → 시험)로 얹은 사본에서 `PYTHONPATH=<원본>/cliagents/src python -m pytest backend/tests` | DEVELOPMENT.ko.md 기록(2026-11-15): 전체 1,445 통과 · 실패 2 · 오류 10(원본부터 있던 것). 이 폴더에는 출력이 없다 — 이번에 다시 돌리지 않았다 |

새 단위 시험 파일(시험 패치):
- `0010` `backend/tests/modules/ontology_runtime/test_answerability_candidates.py` — 8개
- `0012` `backend/tests/modules/ontology_runtime/test_answer_path_hints.py` — 19개 함수(일부는 매개변수화), `test_answer_path_surface.py` — 13개 함수(판정이 지도 안에 오는 것 포함),
  `test_answerability.py`·`test_glossary_answerability.py` 에 하나씩

## 스펙 시나리오 ↔ 시험

| 시나리오 | 시험 |
|---|---|
| 데이터가 없는 질문 | e2e-grounding: `S3 no advertising data` · `grounding-result.json` 의 `answerability.advertising`(`query_candidates: []`) |
| 골든 퀘스천 | e2e-grounding: `S3 the golden question` |
| 질문 속 상수 | e2e-grounding: `S3 a constant is looked up among instances` |
| 발행되지 않은 스키마 | e2e-grounding: `S3 an unpublished schema says so` |
| 후보가 없으면 멈춘다 | 판정 쪽은 e2e-grounding `S3 no advertising data` + 단위 `test_unrelated_terms_still_stop_without_candidates`. **에이전트가 실제로 멈추는지는 자동 시험 없음** — 스킬 문서(`skills/ontologic-agentic-rag/SKILL.md`, `skills/ontology-answer/SKILL.md`, 패치 0012)뿐 |
| 후보가 있으면 조회해 확인한다 | 판정 쪽은 단위 `test_not_found_verdict_carries_name_part_candidates_and_says_querying_is_allowed`, `test_a_generic_noun_without_a_term_gets_query_candidates_and_a_next_step`. **에이전트의 조회·답 문구는 자동 시험 없음** — 스킬 문서뿐 |
| 붙여 쓴 열 이름의 낱말 | 단위 `test_not_found_verdict_carries_name_part_candidates_and_says_querying_is_allowed` |
| 이름을 바꿔 올린 열 | 단위 `test_source_column_names_are_searched_too` |
| 관련 없는 말 | 단위 `test_unrelated_terms_still_stop_without_candidates` |
| 흔한 업무 말은 관련 말로 후보를 찾고 다음 단계를 준다 | 단위 `test_a_generic_noun_without_a_term_gets_query_candidates_and_a_next_step` (그 밖에 `test_partially_answerable_names_candidates_for_the_uncovered_part`, `test_certified_only_offers_only_certified_candidates`, `test_constants_get_no_schema_candidates`, `test_hangul_mentions_match_hangul_synonyms_by_containment`) |
| supplier 를 vendor 로 읽는다 | 단위 `test_a_near_synonym_that_equals_a_term_covers_it_and_is_reported_as_an_assumption`, `test_a_near_synonym_is_matched_on_the_head_word_only`, `test_near_synonyms_can_be_switched_off`, `test_english_letter_pieces_alone_never_cover_a_term` |
| 반품된 출고 건 | 단위 `test_a_state_word_points_at_the_boolean_and_names_the_lookalike_reference_column`, `test_a_korean_state_word_reaches_an_english_draft_through_common_business_words`, `test_a_negated_state_word_filters_the_same_boolean_to_false` |
| 요청에서 승인까지 걸린 날 | 단위 `test_a_duration_question_gets_the_date_pair_named_by_its_event_words` |
| 출고 수량과 요청 수량 | 단위 `test_the_same_measure_at_two_stages_is_returned_with_both_candidates_and_the_stage_word`, `test_a_class_word_or_a_key_column_is_not_a_measure_choice` |
| billed 는 송장 단계 | 단위(0019) `test_a_stage_word_covered_any_way_selects_the_stage`(「billed」) · 위 「단계 선택 (0019 …)」 |
| 말 전체가 어디에도 닿지 않는다 | 단위(0019) `test_a_stage_word_covered_any_way_selects_the_stage`(개념어 「units invoiced」) · 위 「단계 선택 (0019 …)」(`measure_word: units`) |
| 단계를 말하지 않은 질문 | 단위(0019) `test_without_a_stage_word_every_stage_is_still_answered`, `test_the_product_class_touching_both_stages_picks_neither` · 위 「단계 선택 (0019 …)」 |
| 두 단계가 함께 닿는 거래 상대 (0020) | 단위(0020) `test_two_stages_of_one_flow_are_both_answered_when_nothing_names_a_stage`(3가지), `test_a_shared_counterparty_does_not_pick_the_header_stage`, `test_a_stage_word_still_picks_one_stage_of_the_flow`(2가지) |
| 거래 상대가 한쪽을 가리킨다 | 단위(0020) `test_the_flow_test_separates_opposite_sides_from_stages`, `test_a_modifier_naming_one_side_keeps_the_other_side_out`(4가지) |
| 꾸밈말이 없어도 두 쪽은 한 선택에 묶이지 않는다 | 단위(0020) `test_opposite_sides_never_become_stages_of_one_choice` |
| 흐름과 단계를 함께 말한다 | 단위(0020) `test_a_side_and_a_stage_word_together_pick_the_stage_on_that_side` |
| 가장 흔한 결제 방식 | 단위(0020) `test_a_frequency_question_about_a_text_attribute_counts_whole_values`(4가지) · 위 「흐름·빈도 (0020 …)」(`Order.channel`·`Client.segment`) |
| 예약에 바로 있는 금액 | 단위(0020) `test_a_measure_held_by_the_record_itself_is_named_directly`, `test_no_direct_measure_when_the_record_has_no_such_column`. 실제 앱에서 본 시험은 없다 |
| 나라별 | 단위(0020) `test_the_named_place_level_is_the_grouping_column`, `test_no_place_level_hint_without_a_place_word`. 실제 앱에서 본 시험은 없다 |
| 인용한 값으로 거르는 질문은 빈도가 아니다 (0021) | 단위(0021) `test_a_quoted_filter_value_does_not_make_a_frequency_question`(3가지) |
| 값 목록 클래스의 값 순위 (0021) | 단위(0021) `test_a_ranking_over_the_values_of_a_value_list_is_a_frequency_without_two_bases`(5가지), `test_a_ranking_over_a_text_attribute_is_a_frequency`(3가지), `test_a_top_seller_is_not_a_frequency_and_amount_versus_quantity_keeps_two_bases` · 위 「질문 글 단계·빈도·개체 수 (0021 …)」(`Order.channel`·`OutboundShipment.carrier`) |
| 관계 한 번 건넌 기록의 금액 (0021) | 단위(0021) `test_a_record_one_relationship_away_names_its_stored_amount`, `test_line_items_are_not_a_direct_measure`, `test_a_record_reached_through_its_description_names_its_stored_amount`. 실제 앱에서 본 시험은 없다 |
| 장소 단계 열이 하나뿐이거나 없다 (0021) | 단위(0021) `test_the_place_level_is_found_with_only_one_level_column`, `test_a_missing_place_level_is_said_rather_than_swapped`. 실제 앱에서 본 시험은 없다 |
| 말이 품목 하나뿐이다 | 단위(0021) `test_the_question_text_brings_both_stages_into_the_verdict`(3가지 — `focus` 포함), `test_a_named_measure_mention_still_comes_first` |
| 질문 글에서도 거래의 반대편은 빠진다 | 단위(0021) `test_the_question_text_does_not_bring_back_opposite_sides` |
| 실제 앱의 합성 거래 초안 | 위 「질문 글 단계·빈도·개체 수 (0021 …)」 |
| 단서가 없는 질문 | 단위 `test_no_state_word_no_state_hint`, `test_a_question_without_a_duration_gets_no_date_hint` |
| 한 번의 호출 | 단위 `test_one_call_returns_the_verdict_first_then_focus_then_the_map`, `test_mentions_may_come_as_a_json_string`, `test_without_a_question_the_map_is_unchanged_and_a_failed_verdict_keeps_the_map`. 예제에서 「`ontology_check_answerable` 0회」는 DEVELOPMENT.ko.md 의 실측(2026-11-15, 질문 12개) — 그 스크립트·결과는 저장소 밖 통합 검증 폴더에 있다 |
| 동의어로 묻는다 | e2e-parity: `synonym: 공급사 → Supplier, answerable` |
| 인증된 용어만으로 답하라고 한다 | e2e-parity: `certified_only: an uncertified property is not used` |
| 저장된 값 · 적어 둔 값 · 오타 값 | e2e-parity: `literal: NORMAL …` · `literal: URGENT is documented …` · `literal: URGNET → ask back …` |
| 오타 이름 | 평가 세트 C02(`Shenzen Goldline PCB 의 발주` → needs_clarification), 단위 시험 `test_misspelled_name_asks_back_with_the_name_the_model_knows` |
| 늦어진 입고 선적 | e2e-parity: `golden question routes to the certified behavior` · `behavior runs: …` |

시나리오의 합성 온톨로지(사업장·자산·작업 요청·부품 출고 …)는 시험 패치가 이 시험을 위해 만든 것이다 — 예제 온톨로지에는 참/거짓 상태
속성·같은 측정값의 두 단계가 없어서, 그 단서들은 예제로 자동 시험하지 않는다.
