# Studio MCP — 프로젝트 지정 (`project` 파라미터)

읽기 전용 Studio MCP `ontology-studio-search`(기본 프로젝트 :27810 `/mcp`) 연결 하나로 **어느 프로젝트든** 조회한다.
툴마다 선택 인자 `project`(프로젝트 id 또는 이름)를 받고, 연결 단위 기본값(`?project=` 또는 `X-OG-Project` 헤더)도 받는다.
`project` 를 주지 않으면 예전과 같은 결과(그 MCP 프로세스의 프로젝트)가 나온다.
데스크톱 앱에서 :27810 은 **열려 있는 프로젝트**의 MCP 이고, 열려 있지 않은 프로젝트도 모두 조회된다 — 앱이 그 프로젝트를 창 없이 띄워 답한다(2.4).

내부 CLI 에이전트용 `agent_bridge_mcp`(`/mcp/agent-bridge/<mode>`)는 대상이 아니다. 자기 세션의 프로젝트 안에서만 쓰기 때문이다.

---

## 1. 사용 흐름 매뉴얼

### 1.1 MCP 클라이언트에 연결

| 방법 | 주소·설정 | 언제 |
|---|---|---|
| 툴마다 지정 | `http://127.0.0.1:27810/mcp` | 한 연결로 여러 프로젝트를 오갈 때 |
| URL 로 연결 기본값 | `http://127.0.0.1:27810/mcp?project=p-d7f93d` | 클라이언트가 한 프로젝트만 볼 때 (가장 간단) |
| 헤더로 연결 기본값 | `X-OG-Project: 통신사` | URL 을 못 바꾸는 클라이언트 (한글 이름 가능) |

Claude Code 예:

```bash
claude mcp add --transport http og-telecom "http://127.0.0.1:27810/mcp?project=p-d7f93d"
claude mcp add --transport http og-studio  http://127.0.0.1:27810/mcp      # 툴마다 project 지정
```

### 1.2 프로젝트 목록 확인 → 지정해서 조회

1. `ontology_list_projects` 로 id·이름·실행 여부·접근 허용 여부를 본다.
2. 조회 툴에 `project` 를 넣는다. id 와 이름 모두 받는다.
3. 결과의 `_project` 로 어느 프로젝트에서 답했는지 확인한다(`via`: `argument` | `connection` — 어디서 프로젝트를 정했는지.
   다른 프로젝트로 넘긴 호출도 이 둘 중 하나로 보인다. `forwarded` 는 넘겨받은 쪽 MCP 가 붙이는 값이고 보낸 쪽이 덮어쓴다).
4. 꺼져 있던 프로젝트는 게이트웨이가 띄운 뒤 답한다(서버 모드·데스크톱 앱 모두). 첫 호출은 4~12초, 그 뒤는 0.2초 안팎이다.
   데스크톱 앱은 열린 프로젝트 말고 **동시에 2개까지** 띄워 두고(프로젝트마다 메모리 약 0.8 GB), 30분 동안 호출이 없으면 내린다(1.5).

### 1.3 curl 로 직접 (streamable HTTP)

```bash
U=http://127.0.0.1:27810/mcp
H=(-H 'Content-Type: application/json' -H 'Accept: application/json, text/event-stream')

# ① 세션 열기 → 응답 헤더 mcp-session-id
curl -s -D /tmp/h.txt "${H[@]}" $U -d '{"jsonrpc":"2.0","id":1,"method":"initialize",
  "params":{"protocolVersion":"2025-03-26","capabilities":{},"clientInfo":{"name":"cli","version":"0"}}}'
SID=$(grep -i mcp-session-id /tmp/h.txt | awk '{print $2}' | tr -d '\r')
curl -s "${H[@]}" -H "mcp-session-id: $SID" $U -d '{"jsonrpc":"2.0","method":"notifications/initialized"}'

# ② 프로젝트 목록
curl -s "${H[@]}" -H "mcp-session-id: $SID" $U \
  -d '{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"ontology_list_projects","arguments":{}}}'

# ③ 지정해서 조회
curl -s "${H[@]}" -H "mcp-session-id: $SID" $U \
  -d '{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"ontology_graph_cypher",
       "arguments":{"query":"MATCH (n) RETURN count(n) AS c","project":"한우식당"}}}'
```

③ 응답(`content[0].text`):

```json
{"rows":[{"c":9726}],"row_count":1,"truncated":false,"_project":{"id":"p-b830c2","name":"한우식당","via":"argument"}}
```

리소스: `resources/read {"uri":"graph://projects/한우식당/schema"}`. 연결 기본값이 있으면 `graph://schema` 도 그 프로젝트를 읽는다.

### 1.4 권장 질의 순서

```
ontology_list_projects ─► ontology_list_schemas(project) ─► ontology_get_schema(project, …)
                                                         └► ontology_query(project, 질문)            자연어 질의
                                                         └► ontology_resolve_entity / ontology_graph_cypher(project, …)
```

### 1.5 접근 범위 제한 (운영)

`<userData>/studio.env` (서버 모드: `~/.local/share/ontological-studio/studio.env`) — 모든 프로젝트가 함께 쓴다.

```bash
MCP_ALLOWED_PROJECTS=default,p-d7f93d     # 기본값 * (전부). 자기 프로젝트는 항상 허용
```

게이트웨이·백그라운드 프로젝트 설정은 데스크톱 앱이면 같은 `studio.env`, 서버 모드면 `server.env` 에 둔다(환경 변수가 우선). 시작할 때 한 번 읽는다.

```bash
STUDIO_MCP_GATEWAY_PORT=27811             # 게이트웨이 포트 (기본 27811). 데스크톱 앱은 이 포트가 쓰이고 있으면 빈 포트를 잡는다
STUDIO_PROJECT_IDLE_MINUTES=30            # 호출이 없는 프로젝트를 내리기까지 (기본 30분)
STUDIO_MCP_BACKGROUND_PROJECTS=2          # 데스크톱 앱만: 열린 프로젝트 말고 동시에 띄울 프로젝트 수 (기본 2, 0 이면 띄우지 않음)
```

바꾼 뒤 서버 모드는 `sudo systemctl restart ontological-studio`, 데스크톱 앱은 앱을 다시 시작한다.
게이트웨이 상태는 `curl -s http://127.0.0.1:27811/projects` (실제 포트는 `<userData>/mcp-gateway.json`).

### 1.6 문제 해결

| 증상 (`error_code`) | 원인 | 조치 |
|---|---|---|
| `project_not_found` | id·이름 오타 | 응답의 `available_projects` 또는 `ontology_list_projects` 확인 |
| `project_ambiguous` | 대소문자·공백 무시 매칭에 여러 개가 걸림 | `candidates` 중 id 로 지정 |
| `project_forbidden` | `MCP_ALLOWED_PROJECTS` 밖 | studio.env 에 추가 후 재시작 |
| `project_not_running` | 게이트웨이에 닿지 않는데(앱이 게이트웨이를 열지 못했거나 `mcp-gateway.json` 이 낡음) 꺼진 프로젝트 지정 | 앱(서버)을 다시 시작. `logs/desktop.log` 의 「MCP 프로젝트 게이트웨이」 줄 확인 |
| `project_unavailable` | 게이트웨이가 대상을 띄우지 못함. 메시지에 원인과 그 프로젝트의 로그 폴더가 나온다. 데스크톱 앱: 백그라운드 프로젝트가 모두 호출 처리 중이라 자리가 없음, `STUDIO_MCP_BACKGROUND_PROJECTS=0`, 앱 종료 중 | 로그 폴더의 `project.log`·`mcp.log` 확인. 자리가 없으면 잠시 뒤 다시 호출하거나 개수를 늘림 |
| `project_forward_failed` | 전달 중 전송 실패 또는 원격 툴 오류 | 대상 프로젝트 `logs/mcp.log` |
| `project_mismatch` | 전달 헤더 id ≠ 받은 프로젝트 (포트 재사용 등) | 다시 호출 (게이트웨이가 포트를 새로 찾음) |
| `project_scope_unavailable` | `projects.json` 없음 (앱 밖 단독 실행) | `OG_PROJECTS_ROOT` 지정 또는 project 없이 호출 |

---

## 2. 스펙

### 2.1 툴·리소스

| 대상 | `project` | 비고 |
|---|---|---|
| ontology_query | 선택 | 진행 로그·progress 알림도 전달 |
| ontology_list_entities, ontology_list_schemas, ontology_get_schema | 선택 | |
| ontology_resolve_entity, ontology_graph_cypher, ontology_get_datasource_schema, ontology_query_datasource_sql | 선택 | 데이터소스 확장 툴 (`MCP_ALLOW_DATASOURCE_EXPANSION=true`) |
| **ontology_list_projects** (신규) | 없음 | `current`, `connection_default`, `auto_start`, `projects[]`(id, name, description, sample, created_at, initialized, running, phase, is_current, allowed), `usage` |
| 리소스 `graph://schema` | 연결 기본값 | |
| 리소스 템플릿 **`graph://projects/{project}/schema`** (신규) | URI | |
| 프롬프트 `ontologic_agentic_rag` | — | 변경 없음 |

### 2.2 해석 규칙

1. **우선순위: 툴 인자 `project` > 연결 기본값(URL `?project=` > 헤더 `X-OG-Project`) > 이 MCP 프로세스의 프로젝트.**
2. 매칭: 정확한 id → 정확한 이름 → 대소문자·연속 공백 무시 id/이름. latin-1 로 깨진 헤더 값과 URI 퍼센트 인코딩은 복원한다.
3. 대상이 자기 프로젝트면 그 자리에서 실행한다. 아니면 그 프로젝트 MCP 에 같은 툴을 호출한다(`project` 는 빼고).
   - 게이트웨이 `127.0.0.1:27811` 경유(서버 모드·데스크톱 앱). 꺼진 프로젝트는 띄우고, 호출 중에는 유휴 정지를 막는다.
   - 게이트웨이에 닿지 않으면 실행 중인 프로젝트 포트로 직접.
4. 전달 호출에는 `X-OG-Project-Forwarded: <id>` 가 붙는다. 받는 쪽은 id 가 자기 것이 아니면 거부하고 다시 전달하지 않는다.
5. 접근: `MCP_ALLOWED_PROJECTS` (기본 `*`, 쉼표 구분 id). 자기 프로젝트는 항상 허용.
6. 프로젝트를 지정한 호출 결과에는 `"_project": {"id","name","via"}` 가 붙는다. 지정하지 않은 호출 결과는 예전과 바이트 단위로 같다.

### 2.3 에러 형식

기존 관례대로 `isError=false`, 결과 안에:

```json
{"error": "<한국어 메시지>", "error_code": "project_not_found", "project": "<입력값>", "available_projects": [ ... ]}
```

`error_code` 와 추가 필드는 1.6 표 참고 (`project_not_found`·`project_forbidden` → `available_projects`, `project_ambiguous` → `candidates`).

### 2.4 게이트웨이 (`src/main/mcp-gateway.js` — 서버 모드와 데스크톱 앱이 같은 코드)

127.0.0.1 에만, 로그인 없이 연다(신뢰 경계는 기존 :27810 과 같음). 기동 시 `<userData>/mcp-gateway.json` (`{port, pid}`) 기록, 종료 시 삭제.

| 경로 | 동작 |
|---|---|
| `GET /projects` | 실행 중인 프로젝트와 phase (데스크톱: 열린 프로젝트는 `open: true`) |
| `GET /projects/<id>/ready` | 필요하면 워커를 띄우고 준비될 때까지 대기 |
| `* /projects/<id>/mcp` | 그 프로젝트 MCP 로 프록시 |

프로젝트를 띄우는 단위는 두 모드 모두 워커 프로세스 `src/server/worker.js`(그 프로젝트의 서비스 전체, 창 없음, 자기 포트·pid 폴더·로그)다.

| | 서버 모드 | 데스크톱 앱 |
|---|---|---|
| 누가 띄우나 | 모든 프로젝트가 워커 (기본 프로젝트는 항상) | 열린 프로젝트는 앱이 직접, **MCP 가 찾는 나머지만** 백그라운드 워커 |
| 동시 실행 | 제한 없음 | 열린 것 + 백그라운드 2개(`STUDIO_MCP_BACKGROUND_PROJECTS`). 넘으면 가장 오래 안 쓴 것부터 내린다. 호출 처리 중인 것은 내리지 않는다 |
| 유휴 정지 | `STUDIO_PROJECT_IDLE_MINUTES` (30분). 기본·시작 프로젝트 제외 | 같은 설정. 백그라운드 프로젝트 전부 대상 |
| 포트 | 프로젝트 폴더의 `ports.json` | 열린 프로젝트는 앱 포트(`<userData>/ports.json`, MCP 27810). 백그라운드는 `<프로젝트>/ports.json` — 앱 포트와 기본 선호 포트는 쓰지 않는다 |
| pid 폴더 | `<프로젝트>/run` | 백그라운드는 `<프로젝트>/run` (기본 프로젝트만 `<userData>/mcp-background/` 의 `run`·`ports.json` — 그 폴더의 것은 앱이 쓰므로) |
| 게이트웨이 포트 | 27811 고정(못 열면 게이트웨이 없이 계속) | 27811, 쓰이고 있으면 빈 포트 |

데스크톱 앱의 수명 주기:

- **프로젝트 전환**: 옮겨 갈 프로젝트가 백그라운드로 떠 있으면 그 워커를 먼저 내린 뒤 앱이 연다(PostgreSQL 데이터 폴더는 한 번에 한 곳만 연다).
  그 워커에서 처리 중이던 MCP 호출은 끊긴다. 전환 뒤에는 방금까지 열려 있던 프로젝트를 게이트웨이가 백그라운드로 띄워 답한다.
- **앱 종료**: 게이트웨이를 닫고 백그라운드 워커를 모두 내린 뒤 끝난다. 앱이 강제로 죽으면 워커가 스스로 내려간다(부모와의 채널이 끊김).
  그래도 남은 프로세스는 pid 파일로 찾아 다음 시작 때, 그리고 그 프로젝트를 열기 전에 정리한다.
- **삭제·이름 변경**: 삭제는 워커를 내린 뒤 폴더를 지운다. 이름을 바꿔도 워커는 그대로 돈다(id 기준).
- **에이전트 변경**(메뉴 런타임 › 에이전트): 백그라운드 워커를 내린다 — 다음 호출 때 새 설정으로 뜬다.
- 백그라운드 프로젝트는 창·탭이 없고 MCP 로만 쓴다. 로그는 그 프로젝트의 `logs/`(`project.log` 등), 띄우고 내린 기록은 `logs/desktop.log`.

### 2.5 백그라운드 프로젝트의 보관 암호 (데스크톱, 0.1.5)

데스크톱 앱의 백그라운드 워커는 Electron 바이너리를 Node 로 띄우므로 키체인(safeStorage)이 없다. 워커는 자기 프로젝트의 보관 항목(앱 비밀값
`app/secrets`, 데이터소스 참조 `ds/<이름>`)을 포크 채널로 앱 메인 프로세스에 묻는다 — `{ type: 'secret', id, name }` → `{ type: 'secret-reply', id, value | error }`.
메인은 그 워커를 띄운 프로젝트 id 로만 그 폴더의 `credentials.json` 을 풀어 그 채널로 돌려준다(`src/main/index.js` `secretFor`). 값은 워커 메모리에만
있고 기록 · `secrets.json` 에 남지 않는다. 서버 모드 워커는 묻지 않는다(키체인 없음, 전과 같음). 시험: `scripts/e2e-background-project.js`.

## 3. 구현

| 파일 | 구분 | 내용 |
|---|---|---|
| `runtime/studio/app/backend/src/modules/ontology_mcp/projects.py` | 신규 | `self_project_id`(OG_PROJECT_ID 또는 SESSION_DB_PATH 위치로 추론), `read_registry`, `find_project`, `is_allowed`, `route`(우선순위·검증·전달 가드), `_endpoint`(게이트웨이 → 직접 포트), `forward_tool`, `forward_resource`, `list_projects` |
| `runtime/studio/app/backend/src/modules/ontology_mcp/server.py` | 수정 | `ProjectArg`, `_scoped`(로컬/전달 분기), 8개 툴 async 래퍼 + `project`, `ontology_list_projects`, 스키마 리소스·템플릿 |
| `patches/studio-backend/0008-mcp-project-scope.patch` | 신규 | 위 두 파일. `scripts/build-studio.sh` 가 적용 |
| `src/main/mcp-gateway.js` | 신규 (11-18) | `createWorkers`(워커 시작·정지·유휴 정지·동시 실행 수·준비 대기), `createGateway`(리스너와 `mcp-gateway.json`). 서버 모드와 데스크톱 앱 공용 |
| `src/server/index.js` | 수정 | 위 모듈로 워커와 게이트웨이를 만든다 (동작은 그대로) |
| `src/server/worker.js` | 수정 | 워커에 `OG_PROJECT_ID`, `OG_PROJECTS_ROOT` 전달. 데스크톱 앱이 넘기는 옵션(`OG_WORKER`: 런타임 위치, pid 폴더·포트 파일, 피할 포트, 언어, 남은 프로세스 정리만) |
| `src/main/index.js` | 수정 (11-18) | 데스크톱 앱의 게이트웨이와 백그라운드 프로젝트 — 전환·삭제·종료 때 워커 정리 |

런타임은 `unchecked-hash` pyc 를 쓴다. 런타임 소스를 직접 고쳤다면
`python -m compileall --invalidation-mode unchecked-hash` 를 다시 돌려야 반영된다.

## 4. 검증 (2026-11-13, 실서비스 :27810)

| 시나리오 | 결과 |
|---|---|
| tools/list | 9개. `ontology_list_projects` 외 8개에 선택 인자 `project` |
| project 없음 | cypher count 10,692, `_project` 없음. list_schemas 8그룹 |
| `project=한우식당` (꺼진 상태) | 자동 기동 후 count 9,726, 첫 호출 11.8초 |
| 헤더 `통신사_2` + 인자 `한우식당` | 인자 우선 (via=argument) |
| 헤더 `통신사` 만 | count 61 (via=connection) |
| `?project=p-b830c2` 로 `graph://schema` | 2 models / 44 classes (없으면 7 / 75) |
| `project:"nope"` | `project_not_found` + 4개 목록 |
| 다른 id 의 전달 헤더 | `project_mismatch` |
| ontology_query(한우식당), Python SDK | 17.9초, progress 8건 전달, 해당 프로젝트 범위 답 |
| 단위 테스트 12개 | 통과 (`runtime/studio/app` 에서 런타임 Python 으로 실행) |

### 데스크톱 앱 (2026-11-18, Linux xvfb + Electron 33, 시험용 데이터 폴더·포트 29550–29578, 예제 없는 프로젝트 5개)

| 시나리오 | 결과 |
|---|---|
| 기본 프로젝트를 연 채 `project=b-proj` (한 번도 연 적 없음) | 6.2~6.5초 뒤 그 프로젝트의 답, 두 번째 0.14~0.18초. `ontology_list_projects` 가 `stopped` → `ready` |
| 이름으로 `project=감마`, `?project=c-proj`, `graph://projects/b-proj/schema` | 각각 그 프로젝트의 답 (`via` = argument / connection) |
| 그동안 열린 프로젝트에 0.3초마다 호출 | 173~191회 모두 성공, 최대 129~162 ms |
| 세 번째 백그라운드 프로젝트 호출 (한도 2) | 가장 오래 안 쓴 것을 내리고 띄움. 둘 다 호출 처리 중이면 `project_unavailable`(자리 없음), 둘은 그대로 |
| 꺼진 프로젝트에 동시 호출 3건 | 시작 1번, postmaster 1개, 셋 다 같은 때(4.4~8.4초)에 답 |
| 띄울 수 없는 프로젝트 | 0.5초에 `project_unavailable` + 원인 + 로그 폴더. 워커가 뜨자마자 죽는 경우도 같은 에러(재시작 반복 없음) |
| 백그라운드로 떠 있는 프로젝트로 앱 전환 | 4.4~4.7초. 그 데이터 폴더의 postmaster 는 내내 1개(백그라운드 것이 내려간 뒤 앱 것이 뜸). 전환 뒤 이전 프로젝트는 게이트웨이로 4.5초 / 0.15초 |
| 워커가 도는 프로젝트 이름 변경 / 삭제 | 새 이름으로 조회됨 / 워커 정지 후 폴더 삭제, 이후 `project_not_found` |
| 유휴 정지 (15초로 줄여 시험) | 열린 스트림이 있는 40초 동안 유지, 닫은 뒤 18초에 정지. 다시 호출하면 4.5~5초에 답 |
| 앱 종료 (창 닫기 / SIGTERM, 백그라운드 프로젝트가 뜨는 도중 포함) | 남은 프로세스 0, pid 파일 0, `mcp-gateway.json` 삭제 |
| 이전 실행이 남긴 프로세스(pid 파일) | 앱 시작 때 정리 |
| 패키지 배치 흉내 (`resources/app.asar` 안의 워커, Electron 바이너리를 Node 로) | 워커 기동·조회·종료 정상, 영어 모드가 워커에 전달됨 |

macOS·Windows 의 실제 패키지 앱에서는 아직 돌려 보지 않았다.

## 5. 호환성·제약

- `project` 없는 호출은 경로·출력 모두 예전과 같다. 내부 에이전트·보드의 `mcp_answer_tools` 는 영향 없다.
- tools/list 가 8개 → 9개. Process GPT mcp-validator 기준값도 9개로.
- 사용자별 권한은 없다(:27810 에 사용자 신원이 없음). 인스턴스 단위 `MCP_ALLOWED_PROJECTS` 만.
- 데스크톱 앱에서 백그라운드 프로젝트는 하나에 메모리 약 0.8 GB 를 쓴다. 그래서 동시에 2개까지(설정 가능), 30분 안 쓰면 내린다.
  한도를 넘는 프로젝트를 번갈아 부르면 호출마다 내리고 띄우느라 4~6초씩 걸린다.
- 앱이 꺼져 있으면 MCP 도 없다. 백그라운드 프로젝트의 Studio 화면은 열 수 없다(앱에서 그 프로젝트로 전환해야 한다).
- 다른 프로젝트 호출은 호출마다 MCP 세션을 새로 맺는다(initialize 1회).
