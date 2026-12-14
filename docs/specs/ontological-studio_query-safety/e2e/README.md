# query-safety — 시험과 증거

| 무엇 | 명령 | 결과 |
|---|---|---|
| 엔진 회귀 17번 (`og.statement_timeout`) | 엔진 패치 `patches/ontological/0007` 의 `engine/tests/sql/17_statement_timeout.sql` — `PGHOST=127.0.0.1 PGPORT=<시험 서버> PGUSER=og bash vendor/ontological/tests/run.sh` | 2026-11-15 4회차 통합: 빌드한 `runtime/pg` 의 새 시험 서버에서 엔진 회귀 **24/24** 통과. 출력은 이 저장소에 없다(통합 검증 폴더 `logs/`) |
| Bolt 시간 제한·취소 | `tests/bolt-timeout/run.py`(+ `client.py`, 패치 0007) — 버리는 DB 를 만들고 게이트웨이를 띄워 루프백 데이터소스의 카티전 곱을 보낸다. psql·cargo·neo4j 드라이버 필요, `OG_BOLT_BIN` 으로 빌드된 게이트웨이 사용 가능 | 같은 날 `runtime/bin/ontological-bolt` 로 **15/15** |
| 앱이 게이트웨이에 넘기는 시간 제한 | `node --test test/bolt-env.test.js`(3) · 실제 앱: 데이터 폴더 `studio.env` 에 `OG_BOLT_STATEMENT_TIMEOUT=300s` 를 두고 켠 뒤 게이트웨이 프로세스 환경(`ps eww`)을 본다(통합 검증 폴더 `ui-check.js`) | 3/3 · 실제 앱에서 게이트웨이 환경에 `OG_BOLT_STATEMENT_TIMEOUT=300s` (2026-11-15) |
| 엔진 단위(Rust) | 0007 `engine/src/cypher/timeout.rs` 의 `parse_ms` 단위 시험(`units`) | 엔진 빌드 시 `cargo test` — 이 폴더에 출력 없음 |
| 백엔드 단위 시험 | Studio 원본에 백엔드 패치 0001~0014 와 시험 패치 0005~0014 를 번호 순서로 얹은 사본에서 `PYTHONPATH=<cliagents 고정 커밋>/src python -m pytest backend/tests` | 2026-11-15 4회차 통합: 1,514 통과 · 실패 2 · 오류 10(원본부터 있던 것). 이 폴더에는 출력이 없다 |
| 그 가운데 이 스펙의 시험 | 시험 패치 `0009` `backend/tests/modules/agent_session/test_cli_confinement.py`(13개 함수, 하나는 3가지로 매개변수화) · `test_deadlines.py`(22) · `test_sandbox_read.py`(3, 하나는 5가지로 매개변수화) | 위 전체 실행에 포함 |
| SQL 도구의 행 상한 (0019, 7회차) | 시험 패치 0019 `backend/tests/modules/ontology/test_sql_limit_in_subqueries.py`(하위 질의·CTE·괄호로 묶은 `UNION` 안의 `LIMIT`, 바깥 끝 `LIMIT n`, 그 밖의 바깥 행 절은 감쌈, 문자열·따옴표 이름 안의 낱말, 하위 질의 안의 테이블 허용 검사, behavior 템플릿) · `test_datasource_exec.py` `test_adhoc_sql_keeps_the_system_cap_over_a_caller_written_limit` · `ontology_mcp/test_runtime_adapters.py` `test_scoped_sql_caller_cannot_raise_the_cap` — 2026-11-15 7회차 통합의 전체 실행 **1,782 통과** · 실패 2 · 오류 10(원본부터 있던 같은 12개)에 포함 | 모두 통과 |
| SQL 도구의 행 상한 (실제 앱) | 7회차 통합: 이 저장소의 `runtime/`, 새 데이터 폴더, 합성 주문 초안(지어낸 값), agent-bridge `act` 의 `ontology_query_datasource_sql`(통합 검증 폴더의 `sql-check.js`, `engine-check.js`) | 기준마다 `LIMIT 1` 하위 질의 둘 → `status: ok`, 한 행(`Motor L` · `Belt XS`), 실행된 문장 끝 `… AS by_quantity LIMIT 500` · 바깥 `LIMIT 100000` → `LIMIT 500` · `LIMIT 2 OFFSET 1` → `SELECT * FROM (…) AS capped_rows LIMIT 500`(행 2개). 상한 500 은 `DATASOURCE_MAX_ROWS` 의 기본값이다. 결과는 저장소 밖(`gap-r7-verify/logs/sql-check.log`) |

## 스펙 시나리오 ↔ 시험

| 시나리오 | 시험 |
|---|---|
| 카티전 곱이 1초에 끊긴다 | 엔진 17번(1초 제한 두 형태의 카티전 곱, 원천 쪽 `pg_stat_activity` 0, 다음 문장 5,000, 패브릭 문장도 같은 제한, `'soon'` 거절, 단위 `2min`·`1500`·`0`) |
| 더 엄격한 제한은 그대로 | 엔진 17번(`og.statement_timeout = '10min'` + `statement_timeout = '1s'`) |
| 드라이버의 시간 제한 | bolt-timeout: `cartesian product ends at the driver's timeout`, `the error says what to do`, `nothing is left running, here or at the source`, `the same session answers the next query`, `an explicit transaction's timeout applies to its statements`, `OG_BOLT_STATEMENT_TIMEOUT sets the gateway's limit` |
| 클라이언트가 사라진다 | bolt-timeout: `a client that disconnects takes its query with it (pg_stat_activity)`, `a gateway that dies takes its queries with it (pg_stat_activity)` |
| RESET | bolt-timeout: `RESET interrupts a running query (FAILURE, IGNORED, SUCCESS)`, `and leaves nothing running` |
| studio.env 의 시간 제한 | node `studio.env OG_BOLT_STATEMENT_TIMEOUT reaches the gateway`, `without it the gateway gets no limit of its own (the engine default applies)`, `studio.env wins over a value the app itself was started with; "0" (no limit) is passed as is` · 실제 앱의 게이트웨이 환경(위 표). 그 값이 게이트웨이의 제한이 되는 것은 bolt-timeout `OG_BOLT_STATEMENT_TIMEOUT sets the gateway's limit` |
| 기준마다 LIMIT 1 하위 질의 둘 | 단위(0019) `test_a_limit_inside_a_subquery_or_cte_is_accepted_and_the_cap_is_added`(3가지) · 위 「SQL 도구의 행 상한 (실제 앱)」 |
| 상한보다 큰 바깥 LIMIT | 단위(0019) `test_a_trailing_top_level_limit_is_kept_below_the_cap`, `test_adhoc_sql_keeps_the_system_cap_over_a_caller_written_limit`, `test_scoped_sql_caller_cannot_raise_the_cap` · 실제 앱(`LIMIT 100000` → `LIMIT 500`) |
| 바깥 OFFSET | 단위(0019) `test_other_top_level_row_clauses_are_wrapped_under_the_cap`(`LIMIT 5 OFFSET 5` · `OFFSET 5` · `FETCH FIRST 3 ROWS ONLY` · `LIMIT ALL`) · 실제 앱(`LIMIT 2 OFFSET 1`) |
| behavior 템플릿 | 단위(0019) `test_a_behavior_template_may_limit_a_subquery_but_not_the_whole_statement` |
| 기본으로 갇힌 턴 | 단위 `test_a_turn_is_confined_by_default`, `test_commands_the_web_and_the_users_memory_are_denied`, `test_the_users_settings_and_auto_memory_do_not_load`, `test_the_workspace_is_the_working_directory_and_holds_what_the_build_reads`, `test_extra_folders_and_setting_sources_can_be_given`, `test_confined_flags_come_before_the_prompt_and_resume_still_works`, `test_codex_turns_are_not_given_claude_flags` |
| 진단을 위해 끈다 | 단위 `test_confinement_can_be_switched_off_for_diagnosis`(`0`·`false`·`off`) |
| 끝나지 않는 Cypher 도구 | 단위 `test_a_call_past_its_deadline_returns_a_timeout_result_and_does_not_wait`, `test_cypher_tools_answer_within_the_deadline`, `test_the_query_helper_closes_its_bolt_connection_when_the_deadline_passes`, `test_abort_bolt_session_shuts_the_socket_and_kills_the_connection`, `test_mcp_answer_tools_answer_within_the_deadline`, `test_the_timeout_result_is_in_english_in_english_mode`, `test_the_decorator_keeps_the_tool_schema`, `test_zero_switches_the_deadline_off_and_runs_inline`, `test_bridge_serves_blocking_tools_from_a_worker_thread`, `test_bridge_tool_schemas_are_unchanged` (그 밖의 `test_deadlines.py` 항목) |
| 15분을 넘긴 턴 | 단위 `test_a_turn_past_its_deadline_ends_the_stream_with_a_timeout_event`, `test_a_turn_past_its_deadline_is_stopped_and_says_so`, `test_invoke_raises_when_the_turn_runs_out_of_time`, `test_cancel_stops_the_running_turn`, `test_a_cli_reported_turn_timeout_keeps_its_code_on_the_stream`, `test_stop_running_agent_is_a_no_op_for_backends_that_cannot_stop`, `test_defaults_are_a_little_over_the_engine_limit_and_fifteen_minutes` |
| 줄 목록으로 온 파일 | 단위 `test_returns_text_for_every_shape`, `test_long_text_is_cut`, `test_backend_error_is_reported` |

## 남은 것

- 실제 앱에서 구축 에이전트가 갇힌 채로 첨부 문서를 읽고 구축을 끝내는지, 세션 밖 파일·웹을 실제로 거절당하는지를 보는 앱 E2E 는 없다(단위 시험은
  실행 인자만 본다).
- (4회차 통합에서 고침) 예전에는 데스크톱 앱이 게이트웨이에 `OG_BOLT_STATEMENT_TIMEOUT` 을 주지 않아 엔진 기본 2분만 쓰였다 — 이제 `studio.env` 의 값을 넘긴다.
- 엔진의 Bolt 시험 출력(`tests/bolt-*`)과 엔진 회귀 출력은 이 저장소에 남아 있지 않다.
