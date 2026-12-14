# steering — 시험과 증거

| 무엇 | 명령 | 결과 |
|---|---|---|
| 앱 E2E (한국어) | `ONTOLOGY_LITE_USER_DATA=<새 폴더> node scripts/e2e-steering.js --dev --root <스테이지 사본> --agents claude-code,codex,deepagents --scripted-llm` — 실제 앱(Playwright `_electron`)에서 질의·액션 탭에 질문을 보내고, 도구가 도는 동안 「답의 첫 줄을 "[지시 반영]" 으로 시작해」를 보낸다. 끝점의 응답·말풍선 상태·답을 보고, 이어서 받지 못한 지시(끝점 응답을 `unsupported` 로 바꿔 끼움)를 본다 | `result.json` — claude-code 8/8 · codex 8/8 · deepagents 8/8, 그림 `<agent>-1-sent.png`·`-2-done.png`·`-3-refused.png` |
| 앱 E2E (영어 모드) | 같은 명령에 `--en --agents claude-code`, 새 폴더 | `result-en.json` — 9/9, 그림 `claude-code-en-*.png` |
| 백엔드 단위 시험 | 백엔드 패치 0001~0012·0014 와 시험 패치 0005~0012·0014 를 번호 순서로 얹은 사본에서 `PYTHONPATH=<cliagents 고정 커밋>/src python -m pytest backend/tests` | 1,473 통과 · 실패 2 · 오류 10 (0014 전 1,445 — 실패·오류는 원본부터 있던 것). 0013 까지 얹고 0014 를 얹으면 1,513 통과 · 같은 실패 2 · 오류 10. 4회차 통합(0014 를 0013 위로 다시 만들고 0008 에 시험 1개를 더한 사슬)에서 **1,514 통과** · 같은 실패 2 · 오류 10 |
| 4회차 통합 다시 실행 | 이 폴더의 `runtime/`(2026-11-15 07:23 빌드: 엔진 0011 · 백엔드 0014 · SPA 0014)로 같은 두 명령(`--root` 없음) | `result.json` — claude-code 8/8 (턴 7.8초) · codex 8/8 (33.1초) · deepagents 8/8 (8.8초, 각본 모델), `result-en.json` — 9/9 |
| cliagents | `/Users/uengine/worktrees/cliagents-steer` 에서 `python -m pytest tests` | 154 통과 · 3 건너뜀 (가짜 CLI 로 실제 프로세스를 돌린다) |

2026-11-15 실행 — 스테이지 사본(`/Users/uengine/worktrees/studio-steer-0014/app`: 이 폴더의 `src/` 사본 + 0001~0012·0014 를 얹은 Studio 백엔드 +
고정 커밋 cliagents + 0001~0012·0014 를 얹은 SPA, `runtime/` 의 PostgreSQL·포털·kinetic 은 이 폴더 것). 이 폴더의 `runtime/` 은 다시 빌드하지
않았다. Claude Code 2.1.325, codex-cli 0.162.1. 영어 모드 실행(`result-en.json`)은 같은 날 그 직전 스테이지에서 했다 — 그 뒤 바뀐 것은
구축 모드의 글을 블록 단위로 내보내는 것뿐이라(질의·액션 경로는 같음) 다시 돌리지 않았다.

| 에이전트 | 끝점 응답 | 말풍선 | 턴 길이 | 답이 지시를 따랐나 |
|---|---|---|---|---|
| Claude Code | `delivered` · `live` | 전달됨 → 반영됨 | 12.8초 | 예 — 첫 줄 「[지시 반영]」, 같은 턴에 접어 넣음 |
| Codex | `queued` · `resume` | 다음 단계에 반영 → 반영됨 | 28.6초 | 예 — 같은 세션을 재개한 실행의 답 |
| 내장 에이전트 | `queued` · `next_step` | 다음 단계에 반영 → 반영됨 | 8.9초 | 예 — **각본 모델**(아래) |

**내장 에이전트는 진짜 LLM 이 아니다.** 이 PC 에 설치된 앱의 `studio.env` 는 `OPENAI_API_KEY`·`OPENAI_BASE_URL` 이 비어 있어 내장 에이전트가
설정되어 있지 않다. 그래서 `--scripted-llm` 으로 시험 프로세스 안에 OpenAI 호환 대역(127.0.0.1, 빈 포트)을 띄워 앱의 `OPENAI_BASE_URL` 로 주었다:
첫 호출은 도구 하나(`ontology_graph_schema`), 다음 호출은 8초 뒤 평범한 답, 요청에 작업 중 지시 메시지가 들어 있으면 「[지시 반영]」으로 시작하는 답.
`result.json` 의 `model_calls` 가 그 순서다 — 도구 → 평범한 답(그동안 지시 도착) → **지시가 든 셋째 호출**. 즉 모델이 끝내려던 답 뒤에
`SteeringMiddleware.after_model` 이 모델로 되돌린 경로를 실제 앱(화면 → 끝점 → 받는 문 → 미들웨어 → 스트림 → 말풍선)에서 지났다. 모델의 판단은 시험하지 않았다.
`--llm-env <studio.env>` 를 주면 그 파일의 LLM 설정으로 진짜 모델에 돌린다(값은 찍지 않고, 끝나면 시험 폴더의 `studio.env` 에서 지운다).

## 스펙 시나리오 ↔ 시험

| 시나리오 | 시험 |
|---|---|
| Claude Code 가 도구를 쓰는 중에 지시를 받는다 | E2E claude-code `the endpoint answers with a delivery state (delivered)`, `the answer follows the steer`; 단위 `test_claude_code_takes_a_steer_mid_turn_and_answers_with_it`(가짜 CLI, 실제 프로세스), `test_a_steer_reaches_the_running_cliagents_turn` |
| Codex 는 실행이 끝난 뒤 같은 세션으로 이어 간다 | E2E codex 같은 항목; 단위 `test_codex_takes_a_steer_by_resuming_its_session`(실제 프로세스 — 둘째 실행이 `exec resume … -- <session> "- 보관 표만 세어 줘"`), `test_codex_resumes_its_own_session_and_keeps_positionals_behind_dashes`, `test_a_resume_steered_agent_says_queued_not_delivered` |
| 내장 에이전트는 다음 모델 호출 전에 받는다 | E2E deepagents(각본 모델); 단위 `test_a_steer_sent_during_a_tool_reaches_the_next_model_call`, `test_a_steer_queued_as_the_model_answers_sends_it_back_once_more`(실제 LangChain 에이전트 + 각본 채팅 모델) |
| 도는 턴이 없다 | `test_no_running_turn_is_refused_so_the_caller_sends_it_after`, `test_after_the_turn_a_steer_is_refused`, `test_without_a_running_turn_a_steer_is_refused`, `test_the_endpoint_answers_an_idle_conversation_with_a_state` |
| 재전송 | `test_a_retried_client_id_is_reported_as_the_same_steer` (CLI 쪽은 cliagents `test_a_duplicate_client_id_is_one_steer`) |
| 취소된 턴에 남은 지시 | `test_a_steer_left_when_the_turn_is_cut_short_is_reported_not_dropped`(실제 프로세스), `test_a_steer_never_applied_is_reported_when_the_turn_ends` |
| 내장 에이전트의 턴이 끝난다 | `test_with_nothing_queued_the_turn_ends_and_later_steers_are_refused`, `test_closing_at_the_end_of_a_turn_hands_back_a_steer_that_slipped_in`, `test_a_late_end_from_a_finished_turn_does_not_close_the_next_one` |
| 전달됨에서 반영됨으로 | E2E claude-code `the steering bubble shows its state at once`, `the bubble says the steer was applied` |
| 다음 단계에 반영 | E2E codex·deepagents 같은 항목 |
| 받지 못한 지시 | E2E 세 에이전트 `a refused steer says so on its bubble and goes back to the composer` (끝점 응답을 바꿔 끼운 화면 시험); 단위 `test_a_refusal_says_why_rather_than_a_bare_false`(5), `test_an_unsteerable_agent_is_reported_as_unsupported` |
| 영어 모드 | E2E `--en` `the label reads in English`, 세 에이전트 `every steering label has an English entry` |
| 지시 전의 답은 메모가 된다 | `test_the_answer_before_a_steer_becomes_a_working_note`, `test_in_process_steers_reach_the_stream_and_the_answer_is_the_one_after` |
| 턴을 닫으면 에이전트가 띄운 프로세스도 끝난다 | cliagents `test_closing_a_turn_takes_the_processes_its_agent_started`(그룹 없이 띄우면 실패하는 것을 확인함); 단위 `test_a_finished_turn_is_closed`, `test_an_abandoned_turn_is_closed`, `test_a_turn_that_raises_is_still_closed` |
| (스트림 형식) | `test_steer_events_reach_the_stream_with_their_state`, `test_cli_steer_events_keep_their_fields_on_the_stream`, `test_the_endpoint_passes_client_id_and_interrupt_through` |

돌연변이 확인: `after_model` 의 `@hook_config(can_jump_to=["model"])` 를 빼면 `test_a_steer_queued_as_the_model_answers_sends_it_back_once_more` 가,
답변 모드의 「지시 뒤의 답」을 빼면 `test_in_process_steers_reach_the_stream_and_the_answer_is_the_one_after` 가 실패한다.

## 시험하지 않은 것

- 진짜 LLM 으로 도는 내장 에이전트(위 — 이 PC 에 설정 없음). 각본 모델로 배선만 확인했다.
- `interrupt: true` — 화면은 보내지 않는다. 끝점이 넘기는 것(`test_the_endpoint_passes_client_id_and_interrupt_through`)과 cliagents 자체 시험만 있다.
- 화면에서 실제로 `no_active_turn` 이 나는 경합(턴이 끝나 가는 순간의 지시)과 CLI 턴이 막 뜨는 동안의 5초 기다림 — 단위 시험만.
- 앱을 다시 켠 뒤 말풍선 상태가 남는지, 구축 모드 대화의 지시(같은 코드 경로이나 E2E 는 질의·액션만), AskUserQuestion 답(헤드리스 Claude Code 는 이 도구를 주지 않음).
- 0013 과 함께 얹은 앱 — 0013+0014 는 단위 시험만(1,513 통과). E2E 는 0001~0012+0014 스테이지에서 했다.
- 패키지 앱(`dist/`), Windows. `scripts/i18n-check.js` 는 다시 돌리지 않았다(홈 카드 화면만 보며 지시 말풍선은 나오지 않음) — 대신 E2E 가 상태 이름마다 `osI18n.missing()` 을 본다.
