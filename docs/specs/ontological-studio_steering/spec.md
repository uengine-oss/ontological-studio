# 작업 중 지시 — 어느 에이전트든 전달되고, 어떻게 됐는지 말한다 (steering)

## Purpose

구축과 「질의·액션」 대화에서는 에이전트가 일하는 동안에도 입력란에 지시를 보낼 수 있다(「작업 중 지시」 — 예: "그 표 말고 보관 표로").
예전에는 Claude Code 만 이 지시를 실제로 받았다. Codex 와 내장 에이전트(deepagents)는 `delivered: false` 를 돌려주고 화면은 아무것도
보이지 않아, 사용자는 지시가 읽혔는지 알 수 없었다. Claude Code 경로에도 알려진 결함이 있었다 — 지시를 다음 출력 줄이 올 때에야 써서 오래
조용한 도구 동안 붙잡아 두었고, 마지막 답 직후 도착한 지시는 "전달됨"이라 해 놓고 프로세스와 함께 버렸고, 모든 지시가 진행 중인 도구를 끊었다.

이 스펙은 작업 중 지시가 세 에이전트 종류 모두에서 공용 라이브러리 cliagents 의 조향(steering) API 를 거쳐 전달되고, 지시마다
「전달됨 · 다음 단계에 반영 · 반영됨 · 이 에이전트는 진행 중 지시를 받지 못함」 같은 상태가 말풍선에 보이며, 받은 지시는 반영되거나
「반영되지 못함」으로 끝나지 조용히 사라지지 않는 것을 정한다. 설계는 process-gpt 에이전트 SDK 의 `SteeringInbox` 와 deepagents 의
`SteeringMiddleware` 를 따랐다.

구현: 백엔드 패치 `patches/studio-backend/0014`(`agent_session/steering.py`·`steering_middleware.py`·`cliagents_backend.py`·`service.py`·`api.py`),
시험 패치 `patches/studio-backend-tests/0014`, 프런트 패치 `patches/studio-frontend/0014`, cliagents 는 고정 커밋
(`scripts/env.sh` `CLIAGENTS_REV` — uengine-oss/cliagents `feat/steerable-turns` + 프로세스 관리 병합), 영어 사전 `src/renderer/i18n/ko-en.json`.

### Requirement: 작업 중 지시는 에이전트마다 그 에이전트가 받을 수 있는 방식으로 간다

`POST /api/agent/steer?session_id=…&mode=…` 의 지시는 지금 그 대화에서 도는 턴에 전달되어야 한다(SHALL). 경로는 에이전트 종류마다 다르되
모두 cliagents 조향 API(`SteerInbox` · `SteerResult` · `open_turn`)를 쓴다.

| 에이전트 | 방식(`steering`) | 지시가 들어가는 때 |
|---|---|---|
| Claude Code (`AGENT_BACKEND=cliagents`) | `live` | 받는 즉시 실행 중인 CLI 의 표준 입력(`--input-format stream-json`)에 쓴다 — CLI 가 다음 도구 경계에서 같은 턴에 접어 넣는다 |
| Codex (`EXTERNAL_AGENT_ID=codex`) | `resume` | 지금 실행이 끝나면 같은 세션을 `codex exec resume <session> -- <지시>` 로 이어 간다 |
| 내장 에이전트 (`AGENT_BACKEND=deepagents`) | `next_step` | 다음 모델 호출 직전(`SteeringMiddleware.before_model`). 모델이 도구 없이 답해 턴을 끝내려던 참이면 그 지시를 넣고 모델로 한 번 더 돌려보낸다(`after_model` → `jump_to: model`) |

진행 중인 도구는 기본으로 끊지 않아야 한다(SHALL) — 지시는 그 도구가 끝난 다음 안전한 지점에 들어간다. `interrupt: true` 를 준 지시만 지금
단계를 멈춘다(Claude Code 는 `control_request` interrupt, Codex 는 Ctrl-C 뒤 재개). 내장 에이전트는 도구를 멈추지 않는다.

#### Scenario: Claude Code 가 도구를 쓰는 중에 지시를 받는다
- **WHEN** Claude Code 로 도는 질의 턴에서 도구가 돌고 있을 때 「답의 첫 줄을 "[지시 반영]" 으로 시작해」라고 보낸다
- **THEN** 응답은 `delivered: true`, `state: "delivered"`, `steering: "live"` 다
- **AND** 같은 턴의 마지막 답이 그 지시를 따른다(첫 줄이 「[지시 반영]」)

#### Scenario: Codex 는 실행이 끝난 뒤 같은 세션으로 이어 간다
- **WHEN** Codex 로 도는 턴에서 도구가 돌고 있을 때 지시를 보낸다
- **THEN** 응답은 `state: "queued"`, `steering: "resume"` 이다
- **AND** 첫 실행이 끝나면 같은 세션을 지시를 프롬프트로 해서 다시 실행하고, 첫 실행의 답은 작업 메모가 되며 마지막 답은 지시를 따른다
- **AND** `-` 로 시작하는 지시도 옵션으로 읽히지 않는다(위치 인자는 `--` 뒤)

#### Scenario: 내장 에이전트는 다음 모델 호출 전에 받는다
- **WHEN** 내장 에이전트의 도구가 도는 동안(또는 모델이 답을 쓰는 동안) 지시를 보낸다
- **THEN** 응답은 `state: "queued"`, `steering: "next_step"` 이다
- **AND** 다음 모델 호출의 마지막 메시지가 그 지시이고, 모델이 끝내려던 참이었으면 모델이 한 번 더 불려 지시를 따른 답을 낸다

### Requirement: 응답은 전달 상태를 말한다

`/api/agent/steer` 는 `false` 하나가 아니라 상태를 돌려주어야 한다(SHALL): `state` 는 `delivered`(지금 에이전트의 입력에 들어감) ·
`queued`(받았고 다음 단계에 들어감) · `unsupported`(이 에이전트는 진행 중 지시를 받지 못함) · `no_active_turn`(도는 턴이 없거나 끝나 가는 중 —
끝난 뒤 다시 보내야 함) · `empty` · `failed` · `awaiting_human_input` 중 하나다. 함께 `delivered`(예전 호출자를 위한 참/거짓 — 받았으면 참),
`steering`(`live`·`resume`·`next_step`·`none`), `agent`, `reason`(cliagents `SteerReason`), 받았으면 `directive_id` 를 준다.
본문에 `client_id` 를 주면 같은 `client_id` 의 재전송은 새로 쌓지 않고 처음의 `directive_id` 에 `duplicate: true` 를 준다(SHALL).
CLI 에이전트의 막 시작하는 턴(CLI 가 뜨는 중)에 온 지시는 최대 5초 기다렸다가 그 턴에 전달한다. 이 끝점은 이벤트 루프를 막지 않는다(일반 `def`).

#### Scenario: 도는 턴이 없다
- **WHEN** 아무 턴도 돌지 않는 대화에 지시를 보낸다
- **THEN** `delivered: false`, `state: "no_active_turn"` 이다 — 받아 놓고 아무도 읽지 않는 일은 없다

#### Scenario: 재전송
- **WHEN** 같은 `client_id` 로 같은 지시를 두 번 보낸다
- **THEN** 두 번째 응답은 첫 번째와 같은 `directive_id` 에 `duplicate: true` 이고, 받음 이벤트는 한 번만 나간다

### Requirement: 받은 지시는 반영되거나 「반영되지 못함」으로 끝난다

턴의 스트림(SSE)은 지시마다 `steer` 이벤트 `{state, directive_id, client_id, text, reason?, detail?}` 를 보내야 한다(SHALL):
`accepted`(받음) → `applied`(에이전트의 다음 판단에 들어감) 또는 `rejected`(받았지만 반영할 수 없음, 이유와 함께). 받음은 반영이 아니다 —
`applied` 는 지시가 실제로 에이전트 앞에 놓인 때에만 나간다. 턴이 끝나 갈 때는 받는 문(inbox)을 입력보다 먼저 닫아, 그 뒤의 지시는
`no_active_turn` 으로 거절되어야 한다(SHALL). 턴이 닫히거나 끝날 때 아직 넣지 못한 지시는 `rejected`(`steer_failed`)로 알린다.
대화마다 받는 문은 하나이고 턴마다 새 토큰으로 열린다 — 끝난 턴의 늦은 닫기가 다음 턴을 닫지 않고, 앞 턴에 남은 지시가 다음 턴에 들어가지 않는다.

#### Scenario: 취소된 턴에 남은 지시
- **WHEN** Codex 턴에 지시를 보내 `queued` 를 받은 뒤, 첫 실행이 끝나기 전에 턴을 멈춘다
- **THEN** 스트림에 그 `client_id` 의 `rejected`(`reason: "steer_failed"`)가 오고, 이어서 멈춤 오류(`code: "cancelled"`)가 온다

#### Scenario: 내장 에이전트의 턴이 끝난다
- **WHEN** 내장 에이전트가 도구 없이 답했고 기다리는 지시가 없다
- **THEN** 받는 문이 닫히고, 그 뒤의 지시는 `no_active_turn` 으로 거절된다

### Requirement: 지시 말풍선은 상태를 보인다

작업 중에 보낸 지시는 대화에 「작업 중 지시」 말풍선으로 남고, 그 옆에 상태를 보여야 한다(SHALL). 상태는 끝점의 응답과 스트림의 `steer`
이벤트로 바뀌며 앞으로만 간다(늦게 온 `accepted` 가 `applied` 를 되돌리지 않음). 말풍선과 이벤트는 화면이 보낸 `client_id` 로 맞춘다.

| 상태 | 한국어 | English |
|---|---|---|
| 보내는 중 | 보내는 중 | Sending |
| accepted | 받음 | Received |
| delivered | 전달됨 | Delivered |
| queued | 다음 단계에 반영 | Applies at the next step |
| applied | 반영됨 | Applied |
| rejected | 반영되지 못함 | Not applied |
| unsupported | 이 에이전트는 진행 중 지시를 받지 못함 | This agent can't take instructions while it works |
| no_active_turn | 받을 단계가 없음 — 끝난 뒤 다시 보내세요 | No step is running to take it — send it again when this ends |
| awaiting_human_input | 질문에 먼저 답하세요 | Answer the question first |
| failed | 전달 실패 | Couldn't send |

받지 못한 지시(`delivered: false`)는 말풍선에 이유를 보이고, 그 글을 입력란에 돌려놓아 턴이 끝난 뒤 다시 보낼 수 있어야 한다(SHALL — 입력란이
비어 있을 때). 지시가 반영되면 그 턴의 답에 「사용자 지시를 반영해 방향을 바꿉니다...」 진행 상태를 보인다. 영어 모드에서는 모든 상태 이름이
사전(`ko-en.json`)으로 번역된다.

#### Scenario: 전달됨에서 반영됨으로
- **WHEN** Claude Code 턴에 지시를 보낸다
- **THEN** 말풍선은 곧 「전달됨」(이미 반영됐으면 「반영됨」)이고, 턴이 끝나면 「반영됨」이다

#### Scenario: 다음 단계에 반영
- **WHEN** Codex 또는 내장 에이전트 턴에 지시를 보낸다
- **THEN** 말풍선은 「다음 단계에 반영」이고, 지시가 들어가면 「반영됨」이 된다

#### Scenario: 받지 못한 지시
- **WHEN** 끝점이 `unsupported` 로 답한다
- **THEN** 말풍선은 「이 에이전트는 진행 중 지시를 받지 못함」이고 보낸 글이 입력란에 돌아와 있다

#### Scenario: 영어 모드
- **WHEN** 영어 모드에서 Claude Code 턴에 지시를 보낸다
- **THEN** 말풍선은 「Delivered」 다음 「Applied」이고, 상태 이름에 한글이 남지 않는다

### Requirement: 답변 모드의 답은 지시 뒤에 쓴 답이다

질의·답변 모드에서 지시가 반영된 턴의 답(`done.text`)은 지시 뒤에 에이전트가 쓴 답이어야 한다(SHALL). CLI 에이전트는 마지막 결과가 답이고,
지시 전의 답(`partial_result`)은 작업 메모로 보인다. 내장 에이전트는 지시가 반영된 뒤에 쓴 글이 답이다(그 뒤에 쓴 글이 없으면 전체).
구축 모드는 예전처럼 그 턴의 글을 모두 이어 둔다.

#### Scenario: 지시 전의 답은 메모가 된다
- **WHEN** 에이전트가 「모든 표를 봤습니다」라고 답한 뒤 지시 「보관 표만」을 받아 「보관 표만 봤습니다」라고 다시 답한다
- **THEN** 답은 「보관 표만 봤습니다」이고, 앞의 답은 작업 메모로 보인다

### Requirement: CLI 와 그것이 띄운 프로세스는 턴과 함께 끝난다

CLI 에이전트의 턴은 cliagents `open_turn` 으로 돈다. CLI 는 제 프로세스 그룹을 이끌고, 턴을 닫으면(끝, 연결 끊김, 예외, 시간 제한, 취소)
그룹 전체가 SIGTERM → SIGKILL 로 끝나야 한다(SHALL) — 에이전트가 띄운 셸·MCP 서버가 남지 않는다. Claude Code 경로의 권한 제한(confinement)·MCP 설정·
세션 이어 가기·Codex 의 `--output-last-message` 답은 예전과 같다.

#### Scenario: 턴을 닫으면 에이전트가 띄운 프로세스도 끝난다
- **WHEN** 자식 프로세스를 띄운 에이전트의 턴을 닫는다
- **THEN** 그 자식 프로세스도 몇 초 안에 사라진다
