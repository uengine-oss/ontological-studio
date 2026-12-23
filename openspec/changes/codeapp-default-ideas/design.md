# 설계 — 앱 빌더: 기본은 코드 앱 · 모델 · 골든 퀘스천 · 골든 커맨드로 앱 아이디어 추천

- 상태: 구현됨(검수 대기) · 받은 곳: 채팅 2026-12-23
- 스펙: `specs/codeapp-default-ideas/spec.md` · 시험: `test/codeapp-ideas.test.js`, `e2e/run_e2e.js`
- 구현을 마친 뒤 실제 코드에 맞춰 쓴 설계다(채팅 요청 — 곧바로 구현).

## 배경

- 「앱 빌더」(Studio 메뉴 📊, 0018 패치로 「대시보드」에서 이름이 바뀜)의 「말로 만드는 온톨로지 앱」(`overlay/…/lite/board/AppMaker.vue`)은
  [대시보드 | 코드 앱] 가운데 **대시보드가 기본**이었다(`mode = ref('board')`). 화면을 열 때마다 대시보드로 돌아가, 사용자가 그냥 만들면 늘 대시보드
  앱이 나왔다(요청: 「자꾸 대시보드 앱만 만들어진다」).
- 입력창 아래의 골든 퀘스천 칩이 유일한 도움이었다. 무엇을 만들지는 사람이 떠올려야 했고, 골든 커맨드(구축 브리프에 적은 「실행할 수 있어야
  하는 지시」)와 그 액션은 이 화면에 전혀 보이지 않았다.
- 재료는 이미 있다: Studio `GET /api/schemas` 가 모델마다 목적 · 골든 퀘스천 · 골든 커맨드 · 클래스 · 관계를 주고(`session_store.list_schemas`),
  `codeapps.js` 가 발행된 액션과 각 액션의 `golden_command` 를 이미 읽어 코드 앱 에이전트의 프롬프트에 넣고 있다(`actionList` · `withGolden`).

## 결정

1. **기본은 코드 앱.** `mode = ref('code')`, 단추 순서 「코드 앱 | 대시보드」. 마지막 선택은 기억하지 않는다(요청의 「기본」 — 열 때마다 코드 앱).
2. **추천은 코드 앱과 같은 CLI 에이전트가 한다.** 새 LLM 설정을 두지 않고, `code_app_turn.py` 에 `mode: "ideas"` 를 더했다 — Claude Code 는
   `--tools ""`(도구 없음) · `--no-session-persistence`, Codex 는 `--sandbox read-only`. 프롬프트에 모델의 목적, 번호 붙인 골든 퀘스천 · 골든 커맨드,
   클래스(설명 · 건수 · 속성 · 예시 한 행), 관계, 그 모델의 액션(골든 커맨드 포함)을 넣고 JSON 하나로 답하게 한다. **어떤 앱을 낼지는 에이전트의
   판단**이다 — 템플릿 · 규칙 · 낱말 표가 없다(메모리 「정규식 · 하드코드 금지」).
3. **답은 모양만 지킨다**(`parseIdeas`). 최대 4개, 이름과 요청이 없는 것은 뺀다. 질문 · 명령은 번호(또는 그 문장 그대로)로 받아 모델의 문장으로
   돌려놓고, 모델에 없는 번호 · 클래스는 뺀다. 뜻을 고치지 않는다.
4. **모델마다 저장하고 지문이 같으면 다시 묻지 않는다.** `<프로젝트>/codeapps/.ideas.json` 에 `{ 모델 이름: { fingerprint, lang, agent, generated_at,
   ideas | error } }`. 지문은 목적 · 골든 퀘스천 · 골든 커맨드 · 클래스와 **모델 정의의** 속성(`/api/schemas`) · 관계 · 액션(+골든 커맨드) · 화면 언어의
   sha256 앞 16자리 — 건수, 예시 값, 예시 노드 하나가 가진 키는 넣지 않는다(데이터가 늘거나 바뀔 때마다 에이전트를 부르지 않게). 프롬프트에는
   그래프의 실제 키를 그대로 넣는다(앱이 읽을 것이므로). 파일은 임시 파일에 쓰고 이름을 바꾼다. 실패도 저장해 같은 모델이면 저절로 다시 돌지 않는다. 「다시 추천」은 `POST`.
5. **첫 추천이 기본.** 추천이 도착했을 때 요청 칸이 비었거나 추천으로 채운 그대로면 첫 아이디어를 골라 이름과 요청을 채운다. 요청 안의 `@클래스` 는
   `PromptComposer.setContent` 가 멘션 후보와 이름이 같은 것만 칩으로 바꾼다(가장 긴 이름부터, 그 모델의 클래스 먼저). 사람이 쓴 문장은 덮어쓰지 않는다.
6. **고른 아이디어는 첫 턴에 간다.** 만들기 이벤트에 `idea` 를 실어(패치 0025 — BoardPanel 의 `makeApp` · `makeCodeApp`), `POST /apps` 가
   `.app.json` 의 `idea` 로 남기고(`cleanIdea` — 알려진 칸만, 길이 제한), 첫 턴 프롬프트에 「## 고른 앱 아이디어」 절(답할 골든 퀘스천 · 실행할 골든
   커맨드 · 「사람의 요청이 다르면 사람의 요청을 따른다」)을 넣는다. 코드를 쓰는 턴의 도구 · 규칙(AGENTS.md)은 그대로다.
7. **Studio 화면만.** `/codeapps/api/ideas` 는 `callerOf(req) === 'person'` 일 때만 받는다 — 샌드박스 앱(Origin null)과 og-api(Origin 없음)는 403.
   추천은 에이전트를 돌리는 일이라 앱 코드나 코드 앱 에이전트가 비용을 일으키지 못하게 한다.
8. **화면은 막히지 않는다.** 추천은 백그라운드에서 돌고(화면은 2초마다 묻는다, 기다린 초를 보인다), 실패하면 까닭 + 「아래에 직접 적어 만들 수도
   있습니다」. 클래스가 없는 모델은 에이전트를 부르지 않는다(`empty`).

### 구조

```mermaid
classDiagram
  class AppMaker {
    <<module>>
    mode = 'code'
    idea
    pickIdea(idea)
    onIdeas(ideas)
    make()
    emits make + idea
  }
  class AppIdeas {
    <<module>>
    schema
    status: running|ready|error|empty
    load(refresh)
    emits pick · loaded
  }
  class PromptComposer {
    <<module>>
    setContent(text, nodes)
  }
  class BoardPanel {
    <<module>>
    makeApp(e) · makeCodeApp(e)  (patch 0025)
  }
  class codeapps_js_front {
    <<module>>
    getIdeas(schema) · refreshIdeas(schema)
    createApp(name,text,resources,idea)
  }
  class codeapps_js_main {
    <<service>>
    GET/POST /codeapps/api/ideas
    ideaSource · ideaFingerprint · ideaPrompt
    runIdeas · parseIdeas · cleanIdea · ideaBlock
    POST /apps + idea
    startTurn()
  }
  class code_app_turn_py {
    <<service>>
    mode ideas: --tools "" · no session
    mode turn: 파일 도구 + og-api
  }
  class ideas_json {
    <<table>>
    .ideas.json  모델 이름 → fingerprint · ideas | error
  }
  class app_json {
    <<table>>
    .app.json  idea
  }
  class StudioBackend {
    <<service>>
    GET /api/schemas
    GET /api/act/actions
    GET /api/schema/classes/c/actions
  }
  AppMaker *-- AppIdeas
  AppMaker *-- PromptComposer
  AppMaker ..> BoardPanel : make
  AppIdeas ..> codeapps_js_front
  BoardPanel ..> codeapps_js_front
  codeapps_js_front ..> codeapps_js_main : HTTP 같은 origin
  codeapps_js_main ..> StudioBackend
  codeapps_js_main ..> code_app_turn_py : spawnTurn() stdin JSON
  codeapps_js_main --> ideas_json
  codeapps_js_main --> app_json
```

### 흐름

```mermaid
sequenceDiagram
  participant P as 사람(앱 빌더)
  participant M as AppMaker · AppIdeas
  participant S as codeapps.js (main)
  participant B as Studio 백엔드
  participant A as code_app_turn.py → Claude Code
  P->>M: 앱 빌더를 연다 (코드 앱이 기본)
  M->>S: GET /ideas?schema=공급망 운영 (예제)
  S->>B: GET /api/schemas · /api/act/actions
  S->>S: 지문 계산 · .ideas.json 확인
  alt 같은 지문의 추천이 있다
    S-->>M: ready · ideas
  else 없다 · 모델이 바뀌었다
    S->>A: mode ideas, 프롬프트(목적 · GQ · GC · 클래스 · 관계 · 액션)
    S-->>M: running · started_at
    loop 2초마다
      M->>S: GET /ideas
      S-->>M: running
    end
    A-->>S: final(JSON)
    S->>S: parseIdeas → .ideas.json
    opt 답에 아이디어가 없다 · 에이전트 없음 · 시간 초과
      S->>S: error 저장 (같은 지문이면 다시 돌지 않음)
    end
    M->>S: GET /ideas
    S-->>M: ready · ideas (또는 error)
  end
  M->>M: 비었으면 첫 아이디어 → 이름 · 요청(@칩)
  P->>M: 「코드로 앱 만들기 →」
  M->>S: POST /apps {name, text, resources, idea}
  S->>S: .app.json idea = cleanIdea(idea)
  M->>S: POST /apps/{id}/turns
  S->>A: 첫 턴 프롬프트 + 「고른 앱 아이디어」 절(답할 GQ · 실행할 GC)
  A-->>S: 앱 파일 · 보고
```

### 배포

배포 변화 없음 — 데스크톱 앱(그리고 같은 `runtime.js` 를 쓰는 서버 모드 프로젝트 워커) 안의 main 프로세스 · 화면 · 턴 스크립트만 바뀐다. 새 포트 ·
새 프로세스 · 새 설정 없음.

## 고르지 않은 안

- **Studio 백엔드의 LLM(구축 · 대시보드 구성안이 쓰는 `agent_backend`)으로 추천** — 대시보드 「모델 전체로 자동 구성」이 그 길이다. 하지만
  데스크톱의 기본 에이전트는 CLI(Claude Code)이고 코드 앱도 그것으로 쓴다. 추천한 에이전트와 만드는 에이전트를 같게 두면 설정이 하나로 끝나고,
  CLI 가 없을 때 둘 다 같은 까닭으로 안내된다.
- **규칙으로 아이디어 만들기**(골든 커맨드마다 「<액션> 처리판」, 골든 퀘스천마다 「<클래스> 현황판」) — 뜻을 코드가 정하는 방식이라 금지(메모리
  no-regex-hardcode-use-skills). 모델마다 맞는 앱이 다르다.
- **추천 때 og-api 도구를 허용**(데이터를 직접 질의해 보고 고르기) — 느리고(턴 수만큼) 비용이 크다. 프롬프트의 건수 · 예시 한 행으로 충분했다
  (예제 모델 20~22초).
- **아이디어를 요청 문장에만 넣기**(구조 없이) — 첫 턴 에이전트가 답할 질문 · 실행할 명령을 문장에서 다시 찾아야 한다. 구조로 넘겨 「## 고른 앱 아이디어」
  절로 분명히 했다.
- **마지막 선택 종류 기억하기** — 요청은 「기본이 코드 앱」. 기억하면 대시보드를 한 번 고른 사람은 다시 대시보드 기본으로 돌아간다.

## 재사용

- `spawnTurn()` · `code_app_turn.py`(에이전트 찾기 · 프로세스 그룹 · 시간 제한 · 이벤트 어휘), `schema()` · `actionList()` · `withGolden()` —
  코드 앱 첫 턴 프롬프트가 쓰는 그대로.
- `PromptComposer` 의 칩 만들기(`makeChip` · `has`) · 멘션 후보(`candidatesFor`), 영어 모드 사전(`ko-en.json` exact · patterns).
- 시험 틀은 `test/codeapp-stop.test.js` 의 가짜 cliagents · 가짜 CLI 방식.

## 여러 사용자 · 여러 대

- 저장은 프로젝트 데이터 폴더(`codeapps/.ideas.json`)다 — 서버 모드에서 프로젝트마다 워커가 따로 돌고 각자 자기 폴더를 쓴다. 한 프로젝트를 여러
  사람이 열면 같은 추천을 본다(모델이 같으므로). 한 모델의 추천은 한 번에 하나만 돈다(`ideaRuns`) — 두 사람이 동시에 열어도 에이전트는 한 번.
  `ideaRuns` 는 그 워커의 메모리라, 이 보장은 「프로젝트마다 워커 하나」를 전제로 한다 — 한 프로젝트를 여러 워커가 같이 열게 되면 한 모델에
  추천이 둘 돌 수 있다(파일은 임시 파일 → 이름 바꾸기로 써서 깨지지는 않고, 나중에 끝난 쪽이 남는다).
- 앱을 끄면(`stopAll`) 돌던 추천도 끝나고 「추천을 멈췄습니다」로 남는다(다음에 「다시 추천」).

## 위험

- 추천 한 번에 CLI 에이전트 호출 한 번의 비용이 든다(처음 열 때 · 모델이 바뀔 때). 저장 · 지문으로 횟수를 줄였다.
- 에이전트 CLI 가 `--tools` · `--no-session-persistence` 를 모르는 옛 판이면 추천이 실패로 보인다 — 직접 쓰기는 그대로 된다. Claude Code 2.1.341 로
  확인했다.
- 예시 한 행이 프롬프트에 들어간다 — 코드 앱 첫 턴이 이미 넣는 것과 같은 범위다. PII 로 표시한 가상 클래스 열은 `schema()` 가 빼지만, 그래프에
  담긴(물질화한) 클래스의 속성에는 PII 표시가 없어 예시 값이 그대로 간다 — 에이전트(이 PC 의 CLI)에게 가는 범위는 코드 앱과 같다.
- 사람별 · 프로젝트별 「다시 추천」 횟수 상한은 없다(한 모델에 한 번에 하나만). 서버 모드에서 비용이 문제가 되면 쿨다운을 더한다.

## 위임 판단

- 아이디어 개수 3~4개(최대 4), 저장 위치(`codeapps/.ideas.json`), 첫 모델(골든 퀘스천이 가장 많은 것), 카드 배치(4열 · 고른 카드 아래 자세히)는
  구현자가 정했다.
