# Studio MCP — 프로젝트 지정 (`project` 파라미터)

읽기 전용 Studio MCP `ontology-studio-search`(기본 프로젝트 :27810 `/mcp`) 연결 하나로 **어느 프로젝트든** 조회한다.
툴마다 선택 인자 `project`(프로젝트 id 또는 이름)를 받고, 연결 단위 기본값(`?project=` 또는 `X-OG-Project` 헤더)도 받는다.
`project` 를 주지 않으면 예전과 같은 결과(그 MCP 프로세스의 프로젝트)가 나온다.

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
3. 결과의 `_project` 로 어느 프로젝트에서 답했는지 확인한다(`via`: `argument` | `connection` | `forwarded`).
4. 꺼져 있던 프로젝트는 게이트웨이가 띄운 뒤 답한다. 첫 호출은 5~12초 걸린다.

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

`<userData>/studio.env` (서버 모드: `~/.local/share/ontological-studio/studio.env`)

```bash
MCP_ALLOWED_PROJECTS=default,p-d7f93d     # 기본값 * (전부). 자기 프로젝트는 항상 허용
STUDIO_MCP_GATEWAY_PORT=27811             # 다른 프로젝트로 넘길 게이트웨이 포트 (기본 27811)
```

바꾼 뒤 `sudo systemctl restart ontological-studio`. 게이트웨이 상태는 `curl -s http://127.0.0.1:27811/projects`.

### 1.6 문제 해결

| 증상 (`error_code`) | 원인 | 조치 |
|---|---|---|
| `project_not_found` | id·이름 오타 | 응답의 `available_projects` 또는 `ontology_list_projects` 확인 |
| `project_ambiguous` | 대소문자·공백 무시 매칭에 여러 개가 걸림 | `candidates` 중 id 로 지정 |
| `project_forbidden` | `MCP_ALLOWED_PROJECTS` 밖 | studio.env 에 추가 후 재시작 |
| `project_not_running` | 데스크톱 앱(게이트웨이 없음)에서 꺼진 프로젝트 지정 | 앱에서 그 프로젝트를 열거나 서버 모드 사용 |
| `project_unavailable` | 게이트웨이가 대상을 띄우지 못함 | 그 프로젝트의 `logs/` 확인 |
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
   - 서버 모드: 게이트웨이 `127.0.0.1:27811` 경유. 꺼진 프로젝트는 띄우고, 호출 중에는 유휴 정지를 막는다.
   - 게이트웨이가 없으면(데스크톱) 실행 중인 프로젝트 포트로 직접.
4. 전달 호출에는 `X-OG-Project-Forwarded: <id>` 가 붙는다. 받는 쪽은 id 가 자기 것이 아니면 거부하고 다시 전달하지 않는다.
5. 접근: `MCP_ALLOWED_PROJECTS` (기본 `*`, 쉼표 구분 id). 자기 프로젝트는 항상 허용.
6. 프로젝트를 지정한 호출 결과에는 `"_project": {"id","name","via"}` 가 붙는다. 지정하지 않은 호출 결과는 예전과 바이트 단위로 같다.

### 2.3 에러 형식

기존 관례대로 `isError=false`, 결과 안에:

```json
{"error": "<한국어 메시지>", "error_code": "project_not_found", "project": "<입력값>", "available_projects": [ ... ]}
```

`error_code` 와 추가 필드는 1.6 표 참고 (`project_not_found`·`project_forbidden` → `available_projects`, `project_ambiguous` → `candidates`).

### 2.4 게이트웨이 (서버 모드, `src/server/index.js`)

127.0.0.1 에만, 로그인 없이 연다(신뢰 경계는 기존 :27810 과 같음). 기동 시 `<userData>/mcp-gateway.json` 기록.

| 경로 | 동작 |
|---|---|
| `GET /projects` | 워커 목록과 phase |
| `GET /projects/<id>/ready` | 필요하면 워커를 띄우고 준비될 때까지 대기 |
| `* /projects/<id>/mcp` | 그 프로젝트 MCP 로 프록시 |

---

## 3. 구현

| 파일 | 구분 | 내용 |
|---|---|---|
| `runtime/studio/app/backend/src/modules/ontology_mcp/projects.py` | 신규 | `self_project_id`(OG_PROJECT_ID 또는 SESSION_DB_PATH 위치로 추론), `read_registry`, `find_project`, `is_allowed`, `route`(우선순위·검증·전달 가드), `_endpoint`(게이트웨이 → 직접 포트), `forward_tool`, `forward_resource`, `list_projects` |
| `runtime/studio/app/backend/src/modules/ontology_mcp/server.py` | 수정 | `ProjectArg`, `_scoped`(로컬/전달 분기), 8개 툴 async 래퍼 + `project`, `ontology_list_projects`, 스키마 리소스·템플릿 |
| `patches/studio-backend/0008-mcp-project-scope.patch` | 신규 | 위 두 파일. `scripts/build-studio.sh` 가 적용 |
| `src/server/index.js` | 수정 | MCP 게이트웨이 |
| `src/server/worker.js` | 수정 | 워커에 `OG_PROJECT_ID`, `OG_PROJECTS_ROOT` 전달 |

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

## 5. 호환성·제약

- `project` 없는 호출은 경로·출력 모두 예전과 같다. 내부 에이전트·보드의 `mcp_answer_tools` 는 영향 없다.
- tools/list 가 8개 → 9개. Process GPT mcp-validator 기준값도 9개로.
- 사용자별 권한은 없다(:27810 에 사용자 신원이 없음). 인스턴스 단위 `MCP_ALLOWED_PROJECTS` 만.
- 데스크톱 앱은 게이트웨이가 없어 꺼진 프로젝트는 `project_not_running`.
- 다른 프로젝트 호출은 호출마다 MCP 세션을 새로 맺는다(initialize 1회).
