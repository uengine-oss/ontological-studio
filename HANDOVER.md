# 인수인계 — Ontological Studio (데스크톱, 이전 이름 Ontology Studio Lite)

> 작성 2026-10-24, 같은 날 2차 작업 반영. 이 문서는 다른 채팅에서 이 작업을 이어 하기 위한 요약이다.
> 구조·실행·실측·제한 사항의 상세는 [docs/DEVELOPMENT.ko.md](docs/DEVELOPMENT.ko.md) 에 있다. 이 문서는 "무엇을 왜 했고, 지금 어디까지 왔고, 다음에 무엇을 정해야 하는가"만 다룬다.

## 1. 요청과 결정

**1차 요청(2026-10-24):** "온톨로지 스튜디오를 실행하기 좋은 사이즈로 만들려면 neo4j 보다는 ontological db 에 데이터 패브릭 기능이 다 포함됐고, postgres 도 하나만 띄우면 데이터 샘플 db 도 되니 좀 더 가볍게 포장 가능하리라 보이니까 그렇게 하여 일렉트론화 해보자. 최소 사양을 확인하고."

이에 따라 정한 것:
- **그래프 저장소**: Neo4j 대신 Ontological DB 를 쓴다. 데이터 패브릭이 들어 있는 `exp/virtual-fabric` 판이다.
- **PostgreSQL 은 하나만** 띄운다. `ogstudio` DB 는 Ontological 저장소, `sample` DB 는 예제 원천(ERP·WMS·CRM)이다. 패브릭은 같은 인스턴스의 `sample` 을 postgres_fdw 로 읽는다.
- **Docker·Podman 은 쓰지 않는다.** PostgreSQL·확장·Bolt 는 소스 빌드해 앱 안에 넣고, Python 은 CPython 3.12 를 번들한다. 포털은 Electron 의 Node 로 실행한다.
- **빠진 서비스**: MindsDB, data-fabric(:8004), neo4j-text2sql(:8020). 이들이 하던 카탈로그 질의는 Electron main 안의 **패브릭 브리지**가 Bolt 패브릭 문장으로 대신 답한다.
- **계층 규칙**: Studio → Ontological 통로는 Bolt 와 관리 API 뿐이다. 설치 단계만 예외다. 메모 `ontological-layering` 참조.

**2차 요청(같은 날, 이어서):**
1. "데이터소스 기능은 ontological db 에 있으므로 데이터소스 탭도 지원해주면 좋겠어."
2. "UI 를 전반적으로 세련되게 … 온톨로지칼 포탈과 아예 일관성을 맞춰볼까?"
3. 타이틀바를 VS Code 처럼(신호등이 앱 상단 바 안에) → 이어서 "여러 개의 창을 써야 할 수 있다. 온톨로지칼 포탈과 스튜디오를 같이 탭으로 띄워둘 수 있어야" + 이음오피스 같은 탭형 타이틀바, "초기 포탈 입구도 이렇게(홈 화면)".
4. 참고 이미지(사슬처럼 맞물린 O + 둥근 사각)로 로고 변경 → 정정: "그건 기존 그림이니 똑같이 하면 안 되고, 우리는 **OL** 이어야 한다. 컬러도 지금 톤(녹색-보라)" → "L 이 너무 길다, O 높이에 맞추자" → "OL 말고 ㅇㅌ — 온톨의 ㅇ과 ㅌ" → 다시 "**OL 로 되돌리고, L 의 끝부분을 사선으로 잘라 달라**".
5. "일렉트론 시스템 트레이 아이콘에도 적용".
6. "예제(이음오피스)같이 로고를 박스에 채워 넣고 로고 폰트도 베껴서 … **무채색**으로".
7. "간단한 문서 기반으로 온톨로지 구축 과정과 질의 과정을 영상/음성 녹화 (음성은 일레븐랩스, .env 설정으로)".

이에 따라 정한 것:
- **데이터소스 탭은 패브릭 문장으로 직접 구현**한다(robo-data-frontend 대신 새 Vue 화면). 브리지에 쓰기 경로를 더했지만 *구조화된 요청 → 문장 하나*만 만든다. 임의 SQL·임의 Cypher 는 여전히 받지 않는다.
- 컬럼 타입이 필요해서 **Ontological 에 `SHOW COLUMNS FROM <ds>.<table>` 문장을 추가**했다. 원본 저장소는 그대로이고 `patches/ontological/` 패치로만 넣는다(회귀 테스트 포함).
- **디자인은 포털 쪽에 맞춘다**: 포털 팔레트(`#14171c` 계열, 청록 `#18b6a0`)를 Studio 토큰에 매핑, 이모지 아이콘 → 선 아이콘. Studio 원본은 고치지 않고 `overlay/` + `patches/studio-frontend/` 로 빌드 때 얹는다.
- **창 구조는 탭형**: 창의 바탕 페이지(셸 = 탭 줄 + 홈)에 탭마다 `WebContentsView` 를 겹친다. Studio 탭은 독립 인스턴스, 포털은 별도 탭. 새 창으로 분리 가능. 기본 타이틀바 없음(신호등이 탭 줄 안).
- **로고는 OL**: O(보라 `#7c6ff2`)와 L(청록 `#19b8a1`)이 같은 높이로 맞물린다. L 의 세로획이 O 안을 지나고, O 중심선 위에서는 O 가, 아래에서는 L 이 앞. L 가로획 끝은 45° 사선(위 모서리가 더 나감). 중간에 ㅇㅌ(ㅌ 가로획 셋을 엮은 안)도 그려 썼다가 사용자가 OL 로 되돌렸다. 원본 파일 하나(`src/renderer/brand-mark.svg`)를 모든 곳이 쓴다.
- **트레이**: 같은 로고를 메뉴 막대용 단색 템플릿으로(밝은/어두운 막대 자동). 창을 닫으면 앱이 끝나는 동작은 그대로 두었다.
- **무채색 브랜드**: 마크를 검은 둥근 박스에서 파내고, 워드마크는 이음오피스 로크업이 쓰는 서체와 같은 **Roboto Bold**(Apache-2.0)를 윤곽선으로 바꿔 쓴다. 이음오피스의 그림(마크)은 쓰지 않는다 — 형식(박스 + 워드마크)과 서체만 따랐다. 생성기 `scripts/make-brand.py`, 다크 테마는 `invert`.
- **시연 영상**: `demo/doc-build-ask/`. 벽시계로 녹화하지 않고 실제 실행 중 화면을 찍어, 장면 길이는 ElevenLabs 나레이션 실측 길이로 맞춘다(실행 구간은 배속 표기 타임랩스). 키와 목소리는 상위 `.env` 의 `ELEVENLABS_API_KEY`·`VOICE_ID`(키는 목소리 조회 권한이 없어 합성만 된다).

## 2. 현재 상태 — 동작함

| 항목 | 상태 |
|---|---|
| 프로젝트 | `/Users/uengine/uengine-platform/ontology-studio-desktop` (**git 저장소 아님**, 커밋 이력 없음) |
| 패키지 | `dist/mac-arm64/Ontology Studio Lite.app`, `dist/Ontology Studio Lite-0.1.0-arm64-mac.zip` (macOS arm64, 서명·공증 없음, **앱 아이콘 있음**) |
| E2E | 패키지 앱으로 통과. 홈 → 카드로 「온톨로지 구축」·「데이터소스」·「Ontological Portal」 탭 3개를 동시에 열고 각 탭에서 검증(SHOW COLUMNS 타입·KEY, 폼으로 가상 노드 생성 → 9행 → 삭제로 원복, 포털 3-hop 질의 4행 = Bolt 4행), 액션 레이어(kinetic 연결·예제 시스템 3개·예제 온톨로지·expediteShipment 계획 2건 승인 대기). 종료 후 잔여 프로세스 0. `docs/e2e-result.json` + 스크린샷 `00`~`05` |
| 실측 (M4 Max, 1차) | zip 177 MB, .app 497 MB(2차 후에도 같음), 데이터 79 MB. 기동 5.4~6.0 s. 유휴 RSS 816 MB → `docs/measurements.json`. **탭 구조 이후 다시 재지 않았다**(Studio 탭 하나 ≈ 렌더러 하나) |
| 권장 최소 사양 | Apple Silicon M1+, RAM 4 GB(권장 8 GB), 디스크 1 GB(권장 2 GB), macOS 13+ |

기존 저장소는 하나도 수정·커밋·푸시하지 않았다. 실행 중인 다른 서비스도 건드리지 않았다(앱은 127.0.0.1:27432~27900 만 사용).

### 3차 — 에이전트 기본값과 액션 레이어 (2026-10-24)
- **에이전트 기본은 cliagents + Claude Code** — ONTOLOGIC Studio 데스크톱과 같은 규칙(`services.resolveAgent`). 이 PC 의 CLI 가 Studio 스킬로 구축·질의·액션을 돌리고, Studio 도구는 agent-bridge MCP 로 쓴다. 키가 필요 없다. CLI 가 없으면 deepagents 로 내려가고 홈에 이유를 보인다. Finder 로 띄운 앱의 짧은 PATH 를 보정한다. 메뉴 「런타임 › 에이전트」로 바꾸면 Studio 프로세스 둘만 다시 띄운다. 이전 Lite 는 deepagents 고정이었고 첫 시연 영상도 OpenAI 경로였다. Claude Code 로 문서 구축→발행→질의를 키 없이 다시 돌려 통과(초안 51초·구축 361초·발행 50초·답 30초).
- **kinetic-action 내장** (`src/main/kinetic.js`, `scripts/build-kinetic.sh`): Studio 와 같은 CPython 3.12 에 별도 site 폴더(`runtime/kinetic/site`). 직접 모드(api-gateway·Java 없음), 상태는 `<userData>/kinetic.db`. IdP 대신 앱이 RSA 키로 토큰을 발급하고 JWKS 를 로컬 origin 에 둔다. Studio 와 나란히 기동.
- **예제 시스템 3개** (`resources/sample/services/`, 테이블·계정 `services.sql`): ERP(X-API-Key)·WMS(Basic)·CRM(Bearer), 각자 DB sample 의 자기 스키마만 고친다 → 액션 결과가 패브릭에 그대로 보인다. 첫 시작에 자동 등록, 포트가 바뀌면 등록 주소 갱신.
- **예제 온톨로지 「공급망 운영 (예제)」** (`resources/sample/seed_ontology.py`): Studio 코드로 클래스 7·관계 6·인스턴스(패브릭에서 읽음)·액션 3(긴급 출하 처리 2단계 사가, 발주 보류, 고객 안내)·골든 퀘스천 3·골든 커맨드 4, 발행 후 dry-run 검증. 표시 파일 `pgdata/.ontology-lite-sample-ontology`(지우면 다음 시작에 다시 만든다 — 같은 이름 스키마가 있으면 그것을 고친다).
- **예전 설치 업그레이드**: `.ontology-lite-services` 표시가 없으면 services.sql → 예제 데이터소스 재등록(새 컬럼을 들이려고; REFRESH 는 새 테이블만 들인다) → 시스템 등록 → 예제 온톨로지. 기본 데이터 폴더에서 실제로 돌았다.
- **실측**: 질의·액션 탭에서 Claude Code 로 계획 39초 → 승인 → 실행 16초(두 선적 WMS·ERP 성공, 패브릭 URGENT) → 취소 13초(역순 보상). 외부 시스템(Swagger Petstore 공개 API) 연결 테스트·조회 성공, 외부 PostgreSQL(EBI RNAcentral 공개 DB) 118개 테이블 가져와 가상 노드로 읽음 — 이 과정에서 `pg_collation` 권한 문제로 Ontological 패치 `0002`(import_collate 'false') 추가.
- 프런트 패치 `0003`: 질의·액션 입력 예시를 예제 온톨로지 것으로, 계획 카드 대상 표에서 `created_at` 같은 내부 속성 열 숨김.
- **바깥 데이터베이스(데이터 패브릭 엔진)**: MySQL/MariaDB(mysql_fdw + MariaDB Connector/C + OpenSSL), Oracle(oracle_fdw + Instant Client 23 Basic Light), SQL Server(tds_fdw + FreeTDS)를 `scripts/build-fdw.sh` 로 `.cache/fdw` 에서 빌드해 runtime/pg 에 넣는다. 엔진에는 `oracle`·`sqlserver` 분기·`mariadb` 별칭·커넥터 문자셋·가져오기 옵션(패치 0003). 브리지·데이터소스 탭 연결 폼이 엔진별 칸을 안다. 실측: Docker 의 MySQL 8.0·Oracle 23ai Free·Azure SQL Edge(SQL Server 2022 이미지는 Rosetta 없이 못 뜸), 인터넷의 EBI MySQL·PostgreSQL. Oracle 검사→ERP 협력사→ERP 발주→SQL Server 송장 한 Cypher 141 ms, 한글 정상. 다시 재기: `bash scripts/test-fabric-engines.sh [--internet|--down]`(컨테이너 이름 lite-test-*, 비밀번호 `.cache/fabric-engines/pw.env`). MySQL 원격 TLS 는 MySQL 클라이언트처럼 검증 없이 암호화(`MARIADB_TLS_DISABLE_PEER_VERIFICATION`, postgres 프로세스 env).
- **골든 커맨드 영상** `demo/golden-command-action/`: 시드된 예제에서 「발주 보류」 액션을 API 로 지운 뒤, 구축(소스=시스템 sample-erp, 대상=예제 온톨로지)에서 Claude Code 가 골든 커맨드로 액션(ERP 보류 + 해제 보상, 정책 OPEN·scm_operator)을 만들고 dry-run 검증 → 질의 → 계획·승인·실행 → 데이터소스 탭에서 ERP 원천 ON_HOLD → 취소로 OPEN. 시험 실행에서 구축 264초.
- 시연 영상 나레이션 목소리를 안치윤(ElevenLabs voice `1PdAOcPlPTz12RwMyFVp`)으로 바꿔 첫 영상을 다시 만들었다(2:56). 대본 12장면은 실제 동작에 맞게 고쳤다(에이전트는 관계를 따라가기보다 노드의 사실을 찾아 맞춘다).

### 2차에서 바뀐 것 (요약)
- **데이터소스 탭** (`overlay/studio-frontend/src/lite/FabricDataSourcePanel.vue`): 데이터소스 목록·연결(CREATE DATASOURCE)·새로 읽기·해제, 테이블별 컬럼/타입/NOT NULL/KEY, 미리보기, 「가상 노드로 노출」 폼(속성 선택·이름 바꾸기), 가상 그래프 지도(데이터소스별 열), 관계 만들기·삭제. 실행 전에 브리지 dry-run 으로 **실제 실행될 문장**을 보여 주고, 실행 기록을 남긴다. 엔진의 거절 메시지는 한국어 안내 + 원문으로 보인다.
- **브리지** (`src/main/fabric-bridge.js`): `/fabric-bridge/fabric/*` GET(overview·tables·columns·preview)과 POST/DELETE(datasource·refresh·virtual-node·virtual-relationship). 식별자 검사, 값은 Bolt 파라미터(비밀번호 포함), `{dry:true}` 지원. 데이터소스 이름은 엔진 규칙대로 소문자.
- **Ontological 패치** (`patches/ontological/0001-fabric-show-columns.patch`): `SHOW COLUMNS FROM ds.table` → column·type·nullable·key. `scripts/fetch-sources.sh` 가 적용한다.
- **포털 디자인 테마** (`lite-theme.css`, `LiteIcon.vue`), 부팅 화면 재디자인, 레일 상태 배지 정리.
- **탭형 셸** (`src/main/tabs.js`, `src/preload/index.js`, `src/renderer/shell/`): 홈(카드 8개 + 최근 항목 표 + 연결·에이전트 상태), 탭, 새 창 분리, 단축키, 테마 동기화. Studio 는 `?view=`·`?session=`·`?ds=` 로 원하는 화면에서 시작한다(AppShell 패치).
- **OL 로고·앱 아이콘·트레이** (`src/renderer/brand-mark.svg`, `scripts/make-icon.js` → `build/icon.png` + `resources/tray/*`, `npm run icon`; 트레이 메뉴 `src/main/tray.js`).
- **이 PC 의 다른 서비스로 새는 기본 주소 차단**: `KINETIC_URL`·`KINETIC_MCP_URL`·`ER_RERANK_URL` 기본값이 :9000/:8095 였는데, 이 PC 의 :9000 에 다른 Java 서비스가 떠 있어 「시스템 등록」이 거기서 `bearer token required` 를 받고 있었다. 이제 studio.env 에 넣지 않으면 막히고, 「시스템 등록」은 "Lite 에 없음" 안내를 보인다.
- 정적 파일 캐시: 해시가 붙은 `/assets/*` 만 영구 캐시, 나머지(셸·로고·index)는 매번 재검증 — 업데이트 뒤 옛 셸이 남지 않게.
- 도구 이름표: 채팅의 그래프 도구 배지가 `NEO4J` 로 고정돼 있던 것을 Lite 빌드에서는 `ONTOLOGICAL` 로(`patches/studio-frontend/0002-…`), 초기화 메뉴의 "Neo4j 데이터"도 "Ontological 데이터"로. 실제 경로는 처음부터 Studio 온톨로지 MCP → Bolt → Ontological 이었다.
- 단일 인스턴스 잠금을 데이터 폴더 지정 **뒤로** 옮겼다 — 데이터 폴더가 다르면 따로 뜬다(시연·테스트를 평소 앱 옆에서).
- **예제 가상 노드를 그래프 `sample` 로 분리**: 같은 `ontology` 그래프에 있던 예제의 `Supplier` 등 가상 타입이 문서로 만든 클래스와 이름이 부딪혀 적재(WRITE_FAILED)와 발행(`cannot create index on relation`)이 실패했다(시연 녹화 중 발견). 시드는 `IN sample`, 예전 설치는 첫 기동 때 옮김(`.ontology-lite-fabric-sample-graph` 표시), 브리지·데이터소스 탭·E2E 는 그래프를 인식한다.
- 포트가 바뀌었을 때의 예제 데이터소스 재등록 버그 둘을 고쳤다: 관계 정리 필터가 `Type.prop` 형식을 몰라 노드 삭제가 거절되던 것, 그리고 실패해도 "새 포트" 표시를 먼저 써 두어 다음 기동이 재등록을 건너뛰던 것.

### 4차 — 이름·포털·설치 프로그램 (2026-10-24)
- **이름 Ontological Studio** (포털의 이름과 같다). 앱·창·트레이·부팅·홈·로크업(`make-brand.py` WORD)·DMG·appId(`org.uengine.ontological-studio`).
  데이터 폴더는 `~/Library/Application Support/Ontological Studio` — 옛 `Ontology Studio Lite` 폴더는 첫 기동에 옮긴다(그 앱이 실행 중이면 그대로 씀, `index.js` migrateUserData).
  내부 식별자(`lite-shell`, `liteShell`, `ONTOLOGY_LITE_*`, 표시 파일 `.ontology-lite-*`, 프로젝트 폴더 이름)는 바꾸지 않았다.
- **포털 추가물** (`overlay/portal/web/lite/`, `patches/portal/0001`, `scripts/build-portal.sh`): 박스 로고, 자연어 → Cypher(cliagents 한 턴,
  `src/main/nl2cypher.js` + `resources/agent_turn.py`, 그래프에서 시험 실행 + 1회 고침), Cypher 자동완성·구문 색(`lite-cypher.js`).
  가상 관계의 양 끝은 포털 `/api/schema` 에 없어서(roles 빈 배열) 패브릭 `SHOW VIRTUAL RELATIONSHIPS` 로 채운다 — 이것이 없으면 에이전트가 끝을 지어내 실패했다.
- **macOS 설치 프로그램** `dist/Ontological Studio-0.1.0-arm64.dmg` (Applications 로 끌어 놓기, 배경 `build/dmg-background*.png`). 서명·공증 없음(인증서 없음) —
  첫 실행은 「그래도 열기」. 앱 안 실행 파일은 격리 표시가 있어도 막히지 않음을 실측했다.
- **Windows**: GitHub Actions(Windows 러너)로 하기로 정함(사용자 선택). 저장소 **`uengine-oss/ontological-studio`(비공개)** 를 만들고
  이 폴더를 그대로 올렸다(이제 git 저장소다, main). 워크플로 `.github/workflows/windows.yml` → `scripts/win/build-windows.sh` → 패키지 E2E → 아티팩트.
  CI 가 다른 비공개 저장소에 접근하지 않도록 빌드 원천을 `sources/` 에 스냅숏으로 담는다(`scripts/snapshot-sources.sh`, `sources/SOURCES.md` —
  ontological 은 이미 patches/ontological 이 적용된 상태라 CI 에서 다시 적용하지 않는다). 원천이 바뀌면 스냅숏을 다시 만들어 커밋.
  Windows 이식(코드): PostgreSQL 은 `pg_ctl` 로 시작·종료(관리자 권한이면 postgres.exe 가 거부, SIGINT 없음), `python.exe`·`.exe` 경로,
  고아 회수는 PowerShell 명령줄, CLI 탐지 PATHEXT, 창은 titleBarOverlay, Studio 로컬 샌드박스용 `bash.exe`(busybox-w32), 연결 폼은 설치된 커넥터만.
  **러너에서 패키지 E2E 통과**(run 40096093621: 첫 화면 31.5초, Bolt·패브릭 가상 노드 9행·예제 시스템 3·kinetic 계획 생성). 아티팩트 `ontological-studio-windows`(200 MB, NSIS 설치 파일).
  Windows 에서 `bash` 는 python.exe 옆에 둔다 — CreateProcess 가 PATH 보다 먼저 System32(WSL 의 bash.exe)를 본다.

### 5차 — 온톨로지 앱(「대시보드」) (2026-10-24)
- 사용자 지적: "대시보드 생성 기능이 아예 동작을 안 한다", "낮밤 모드가 여기만 안 먹는다", "ainaru-portal 의 드래그-앤-드롭·멘션 UI 를 완전히 참고".
- 원인과 수정: MCP `ontology_graph_cypher` 가 없었다 → `MCP_ALLOW_DATASOURCE_EXPANSION=true`(services.js). 「0속성」·`created_at` 시간축 → backend `0001`.
  구성안이 비어 있던 것 → backend `0002`(에이전트 CLI 를 스레드에서 읽음 — 같은 프로세스의 agent-bridge MCP 가 막혀 Claude Code 가 30초 연결 시간 초과).
- 화면: 갤러리 맨 위 「말로 만드는 온톨로지 앱」(자원 트리 + `@` 멘션 입력 + 골든 퀘스천 예시 + 앱 만들기), 편집 화면의 AI 입력창도 멘션 입력, 팔레트에 속성 펼치기,
  위젯 머리 `@`. ainaru 의 `PromptComposer`·`ResourceTree` 를 옮겨 테마 토큰으로 칠하고 `@` 자동완성을 더했다(docs/DEVELOPMENT.ko.md 「온톨로지 앱」).
- 테마: 보드의 다크 고정 색 → `--bd-*` 토큰(`lite-theme.css`), 차트는 `tc()` + 테마 변경 시 다시 그림. 라이트·다크 모두 스크린샷으로 확인.
- 검증(개발 실행, Playwright): `@Purch` → 후보 → Enter 칩, 트리에서 끌어 놓기, 앱 만들기 → 위젯 2개 1초 → 구성안 50~62초 → 적용 → 막대 차트.
  팔레트 클래스·속성 → AI 입력창 칩, 속성 → 캔버스 위젯, 백스페이스로 칩 통째 삭제, 테마 전환 시 차트 재렌더.
- 손대지 않은 것: 구성안의 "적용"은 여전히 사람 몫(원래 설계). 위젯의 규칙 배지(O1 등)·추천 사유는 축을 바꿔도 처음 추천 그대로 남는다.

### 6차 — 코드 앱 · 영상 · 웹사이트 (2026-10-24)
- 사용자: "아이나루같이 앱의 코드를 생성하는 기능도 있나? 없다면 추가하고 영상". → **코드 앱**(docs/DEVELOPMENT.ko.md 「온톨로지 앱」). 홈 카드 이름은 「온톨로지 앱」.
- 영상(모두 YouTube 일부 공개, 안치윤 목소리): ① 문서로 구축·질의 https://youtu.be/qRZ8bE8Ffsg ② 골든 커맨드·액션 https://youtu.be/np3Q9484lYo
  ③ 온톨로지 앱(대시보드·코드 앱) https://youtu.be/Lq4ZL_8vMtk — `demo/ontology-app/`(record.js 가 새 데이터 폴더에서 실제로 돌리고 장면마다 화면을 검사, facts.json 에 화면이 말한 값).
- 설치 파일 배포: 공개 저장소 **`uengine-oss/ontological-studio-releases`**(README + 릴리스 자산 `Ontological-Studio-mac-arm64.dmg`, `Ontological-Studio-Setup-win-x64.exe`,
  웹사이트는 `releases/latest/download/<파일>` 로 링크). 소스 저장소를 공개로 바꾸는 것은 사용자가 허락했지만 자동 모드 권한에 막혀 사용자가 직접 해야 한다
  (`gh repo edit uengine-oss/ontological-studio --visibility public --accept-visibility-change-consequences`). 바꾸면 릴리스 저장소는 없애도 된다.
- 웹사이트(uengine-new.github.io): `contents/ontologystudio.html` 제품 내용을 이 앱 기준으로 교체, Ontological DB 소개 페이지 추가.

### 7차 — 앱의 액션 버튼 (2026-10-26)
- 사용자: "바이브로 생성되는 앱과 온톨로지 앱은 온톨로지에 행위가 있다면 행위 버튼도 연결될 수 있다. 영상 찍고 추가한다." + 골든 퀘스천·골든 커맨드 두 개념을 영상 제목·설명에 함께.
- 대시보드: 위젯 머리 「액션 N」 → 오른쪽 서랍(`WidgetActions.vue`, 패치 `0007`): 액션 + 그것을 만든 골든 커맨드, 대상(대시보드 선택이 미리 채워짐), 입력 →
  `KineticPlanCard` 로 승인·실행·취소. 실행·취소가 끝나면 위젯을 다시 읽는다. 표 위젯의 행 클릭도 선택이 된다.
- 코드 앱: `og.js` `actions()`·`act()`(SDK 가 그리는 확인 창), `codeapps.js` `/codeapps/api/act/*`(허용 경로만, 승인·실행·취소는 브라우저 fetch 만),
  에이전트 프롬프트에 액션·골든 커맨드, `AGENTS.md` 「액션」 규칙(버튼은 act() 로, 실행 경로는 시험 금지).
- **행위자 결정**: Studio 토큰(`lite-user`)에 `scm_operator` 를 더했다 — 이 화면의 사람이 계획·승인·실행을 모두 한다(데스크톱 단일 사용자). 이전에는 화면에서
  액션 목록이 비어 있었다(정책 역할 없음). 여러 사람·SSO 가 생기면 요청자 토큰으로 바꿔야 한다(Studio api.py 의 TODO(SSO) 와 같은 자리).
- 영상 `demo/app-actions/out/ontological-studio-앱-액션-버튼.mp4`(3:41, 안치윤) + `youtube.txt`(제목·설명·챕터). **YouTube 업로드는 사용자가 한다.**
- 개발 실행으로 검증(새 데이터 폴더, Playwright Electron). 패키지(`npm run dist`)·Windows CI 는 이번에 다시 만들지 않았다 — 다음 릴리스 때 반영된다.
- **0.1.1 릴리스 (2026-10-26)**: `package.json` 0.1.1 → `scripts/build-frontend.sh` + `npm run dist`(macOS), main 푸시로 Windows CI(run 40256184729, 패키지 E2E 통과).
  macOS 패키지는 새 데이터 폴더로 `scripts/e2e.js` 통과 + 위젯 「액션 1」·`/codeapps/api/act/actions` 200 확인. `uengine-oss/ontological-studio-releases` v0.1.1(Latest)에
  `Ontological-Studio-mac-arm64.dmg`·`Ontological-Studio-Setup-win-x64.exe` — 웹사이트의 `releases/latest/download/…` 링크가 그대로 새 판을 가리킨다.
- **한눈에 보기 영상** `demo/overview/`(3:26, 21장면, 실제 캡처 재사용 — README). 튜토리얼 사이트 https://www.uengine.org/docs/ontological-studio/ (원본 uengine-new.github.io `tools/os-docs/`).
- 남은 것: 승인 화면이 실행자와 같은 사람(분리 없음). `act()` 의 브라우저 판정은 헤더 하나라 의도적 우회까지 막지는 못한다(에이전트 규칙 + 사람 승인이 실제 방어선).

### 8차 — 영어 모드 · 라이선스 · 0.1.2 (2026-10-26 ~ 10-28)
- **macOS 「손상되었기 때문에 열 수 없습니다」**: `identity: null` 이라 실행 파일에 링커 서명만 있었다. `scripts/adhoc-sign.js`(afterPack)가 번들 전체를 ad hoc 서명 →
  「그래도 열기」가 뜬다. 대시보드·발행본은 번들 밖 userData 로(`BOARD_STORAGE_DIR`·`ONTOLOGY_RELEASE_DIR`).
- **튜토리얼 장별 영상**(0~21장, 한·영): `demo/chapters/`(README). 재생목록 KR `PLe1ESnWKzd-s` / EN `PLGO5TfttbwsI`.
- **영어 모드**: `ONTOLOGICAL_STUDIO_LANG` > settings.json `language`(보기 › 언어) > OS 언어. 화면은 런타임 번역기 `src/renderer/i18n/translate.js` + `ko-en.json`
  (`scripts/i18n-add.py` 로 추가, `scripts/i18n-check.js` 로 남은 한글 검사), 에이전트는 백엔드 패치 0004 의 `STUDIO_LANG=en`, 영문 예제는 새 데이터 폴더를
  영어로 처음 띄울 때 `resources/sample/sample-en.sql` + `seed_ontology.py` `_l()`.
- **라이선스**: GNU AGPL v3 + 제7조 추가 조건(`LICENSE-ADDITIONAL-TERMS(.ko).md` — 개발사 표시 유지, 출처 거짓 표시 금지, 상표), 상표 정책 `TRADEMARKS(.ko).md`
  (대한민국 조항은 표장에만). 개발사 표시 「유엔진솔루션즈 개발」+ www.uengine.org 링크: 탭 줄·Studio/포털 레일·시작 화면·정보 창. 도움말 › 라이선스와 오픈소스 고지.
  제3자 고지는 `scripts/third-party-notices.py` → `legal/third-party/` + `THIRD_PARTY_NOTICES.md`(`npm run dist` 가 먼저 돌린다).
- **0.1.2 릴리스 (2026-10-28)**: `npm run build:runtime` 전체 재빌드 → `npm run dist`. 패키지로 `scripts/e2e.js`(한국어, 새 데이터 폴더) 통과,
  `scripts/i18n-check.js`(영어) 8개 화면 남은 한글 0. v0.1.1 릴리스 설명·릴리스 저장소 README 는 영어로 바꿨다.
  웹사이트 링크가 `releases/latest/download/<파일>` 이라 **세 파일(arm64·x64·Windows)이 모두 붙기 전에는 초안으로 둔다** — 하나라도 빠진 채 Latest 가 되면 그 버튼이 404.
- 남은 것: **Windows 빌드는 제3자 고지를 만들지 않는다**(`scripts/win/build-windows.sh` 가 electron-builder 를 바로 부름 → 저장소의 macOS 용 `THIRD_PARTY_NOTICES.md` 만
  들어가고 `legal/third-party/` 원문은 없다). `third-party-notices.py` 는 macOS 배치(`bin/python3`, `lib/python3.*`, `*-apple-darwin`)를 가정한다.
  Intel x64 DMG 는 Intel Mac 에서 빌드해야 한다.

### 9차 — 프로젝트 (2026-11-12)
- 사용자: "프로젝트 기능을 두어 프로젝트별로 데이터셋 관리, 시스템 관리 등 모든 기능을 프로젝트별로 사용할 수 있고, 데이터가 분리된다."
- **결정: 프로젝트 = 데이터 폴더 하나**. Studio·kinetic·Ontological 의 상태가 이미 모두 `dirs.userData` 아래에 있으므로, 각 원본에 테넌트 개념을
  패치로 넣는 대신 폴더째 나눴다 — 패치 없이 모든 기능이 분리된다. 대가: 한 번에 한 프로젝트만 돌고 전환에 3~5초(서비스 재시작).
  기존 데이터 폴더가 그대로 「기본 프로젝트」라 옮기는 작업이 없다. 상세는 docs/DEVELOPMENT.ko.md 「프로젝트」.
- 검증(Linux, 임시 데이터 폴더): 런타임만으로 A 에 노드 작성 → B 에서 0건 → A 에서 다시 1건, 전환 후 같은 웹 포트 재사용.
  Electron(xvfb + Playwright): 홈에서 새 프로젝트(빈) 만들고 열기 → 부팅 화면에 이름 → 최근 항목 0 → 기본 프로젝트로 돌아가 예제 4개 그대로. 영어 모드 화면 확인.
- 남은 것: 두 프로젝트를 동시에 띄우기(창마다 다른 프로젝트)는 하지 않았다 — 하려면 프로젝트별 포트 묶음과 서비스 묶음이 필요하다(메모리 ×2).
  프로젝트 내보내기/가져오기(폴더 압축)는 없다.
- 이어서(같은 날): Studio 레일 로고 = 홈 링크, 로고 아래 프로젝트 버튼으로 Studio 안에서 바로 전환(패치 `studio-frontend/0010`). 데스크톱(xvfb)·서버 모드(:28080) 확인 후 :27080 재시작.
- **엔티티 그래프에 가상 클래스 행 (2026-11-12)**: 구축 화면 그래프 「엔티티」 보기는 저장된 `_Entity` 노드만 그려서, 가상 클래스로만 된
  온톨로지(통신)는 빈 화면이었다. `patches/studio-backend/0007-…` 의 `virtual_graph.py` 가 `/api/graph` 에 범위(클래스·스키마·전체) 안
  가상 클래스의 **최신 행**(첫 date-time 속성, 없으면 date, 없으면 키 내림차순)을 더하고, 스키마 관계의 `join_key` 로 한 단계 이웃 행을
  읽어 선으로 잇는다(클래스 선택 시 양방향, 스키마 전체는 참조 방향만). `entity_fetch` 필터가 값 목록(OR 묶음, ≤200)을 받는다.
  화면(`patches/studio-frontend/0011-…`): 가상 노드는 점선 테두리, 범례, 편집·삭제·이웃 탐색 없음. 통신정보 전체 465노드/750선 ~1.1 s.
- **Platform 으로 발행을 Studio 안으로 (2026-11-18)**: 사용자 결정 — Studio 는 개인 PC 의 데스크톱 앱으로만 쓰고, 서버 제품 Ontologic Platform 으로 올리는 일도
  Studio 에서 한다("서버로 올리는걸 Studio쪽으로 구현해야지"). 전에는 Platform 저장소의 `tools/run ogp_publish` 뿐이라 앱만 설치한 사람은 올릴 수 없었다.
  발행 도구는 다시 쓰지 않고 Platform `tools/` 의 사본을 앱에 넣었다(`resources/platform-publish/`, 출처 `SOURCE.md`, 갱신 `scripts/fetch-platform-publish.sh`,
  변경은 `patches/platform-publish/` 의 둘 — `0001` manifest `studio.version`, `0002` 로그인·조직 폴더 없이 토큰으로). main `src/main/platform-publish.js`
  (`/platform-publish/api/*`), 화면은 레일의 프로젝트 버튼 › 「Platform 으로 발행…」(`PlatformPublishDialog.vue`). 상세는 docs/DEVELOPMENT.ko.md 「Platform 으로 발행」.
  - **로그인 없음 (같은 날 사용자 결정)**: 처음에는 Process GPT 이메일·비밀번호로 로그인해 올렸으나 사용자가 거절했다 — Studio 는 개인용이라 Process GPT 로그인을
    두지 않는다("Publish할 Supabase url/Token 받도록", 발행 전용 토큰과 Supabase 키 가운데 "Supabase로 해야할듯"). 지금은 화면에서 Supabase 주소 · 토큰(그 Supabase 의
    `service_role`/secret 키) · 프로젝트 키 · 발행자를 받아 그 키로 Storage 에 올린다. 이메일·비밀번호 · `/auth/v1` 호출 · 서버 모드 특례
    (`server` 플래그, `server.env` 고정, 로그인한 사람의 이메일)는 코드에서 없앴다. 토큰은 `<userData>/platform-publish-secrets.json`(0600)에만 두고 도구에는
    환경 변수로만 건넨다 — 응답 · 로그 · 명령줄에 없다. `published_by` 는 자유 입력 「발행자」(기본: OS 사용자 이름)다.
  - **조직 폴더 없음 (같은 날 사용자 결정)**: "조직방식으로 할 필요는 없음. 어차피 외부 사용자들이 공유해서 사용 할 SaaS서비스 방식이 아님." 올리는 곳은
    `ontologic-projects/<프로젝트 키>/<이름>.ogpp` 두 마디다(Platform CLI 는 `<조직>/<키>/…`). 그래서 프로젝트 키가 그 Supabase 에서 하나뿐이어야 하고, 기본 프로젝트
    (`default`)는 첫 발행 전에 사람이 키를 넣어야 한다. **Platform 은 이 배치를 목록에 보여 주는 판이어야 하고, Platform 저장소의 버킷 정책 `supabase/002_…` 가
    적용돼 있어야 관리자에게 보인다**(Platform 쪽 작업).
  - 검증은 Linux 에서 시험용 데이터 폴더의 **데스크톱 앱(Electron, Xvfb)** 과 Storage 를 흉내 낸 시험 서버로 했다: Platform CLI 와 같은 발행본(파일 13개 sha256 ·
    `state_hash` 일치), Platform 검증기 통과, 전체 → 바뀐 것 없음 → delta → 다시 맞추기, 두 헤더의 토큰과 경로 `<키>/<이름>`, 401 · 403 · 보관함 없음 · 닿지 못함의
    문장, 영어 모드. **실제 Supabase 에 실제 키로 올리는 것과 Platform 이 받아 가는 것은 해 보지 않았다** — 사용자가 화면에 주소와 `service_role` 키를 넣고 한 번
    발행해 Platform 관리자 화면의 목록에 뜨는지 봐야 한다. **운영 중인 Studio(:27080)의 `runtime/frontend` 는 다시 빌드하지 않았다 — `bash scripts/build-frontend.sh`
    를 돌리고 서비스를 다시 시작해야 화면에 나온다.** macOS · Windows 패키지에서는 실행해 보지 못했다.
  - 도구가 `og_catalog` 를 psql(읽기 전용)로 직접 읽는 것은 6장 계층 규칙의 예외다(Platform 도구 그대로). 정할 것: `service_role` 키를 PC 에 두는 대신 Platform 이
    발행 전용 토큰을 내주게 할지(지금 키는 그 Supabase 전체 권한이다), 프로젝트 키가 겹치는 것을 막을 방법(지금은 사람이 지킨다), 메뉴 「프로젝트」에도 항목을 둘지,
    Platform 쪽 CLI(여전히 이메일 로그인 · 조직 폴더)를 이 사본과 어떻게 맞춰 갈지.
- **MCP 는 열려 있지 않은 프로젝트도 모두 (2026-11-18)**: 사용자 요구 "MCP에서는 열려있는 프로젝트가 아니라도 모두 사용가능해야함". 데스크톱 앱에는 MCP 프로젝트
  게이트웨이가 없어 열린 프로젝트 말고는 `project_not_running` 이었다. 서버 모드의 워커·게이트웨이를 `src/main/mcp-gateway.js` 로 옮겨 두 모드가 함께 쓰고,
  데스크톱 앱(`src/main/index.js`)은 MCP 가 찾는 프로젝트를 창 없는 백그라운드 워커로 띄운다(동시에 2개 `STUDIO_MCP_BACKGROUND_PROJECTS`, 30분 유휴 정지,
  전환·삭제·종료 때 정리). 상세·검증은 `docs/mcp-project-scope.ko.md` 2.4·4. Linux(xvfb + Electron)에서 확인했고 macOS·Windows 패키지는 아직이다.
  패치 `studio-backend/0008` 은 안내 문구만 바뀌었다 — **`runtime/` 은 다시 빌드하지 않았으므로** 다음 `scripts/build-studio.sh` 때 반영된다(동작은 지금 런타임 그대로 된다).
  운영 중인 서버 모드(:27080)는 다시 시작하지 않았다 — 새 워커부터 새 `worker.js` 를 쓰고, `src/server/index.js` 는 다음 재시작 때 바뀐다.

## 3. 소스 출처 (재빌드 시 기준)

| 구성 | 경로 | 브랜치 / 커밋 (작성 시점) |
|---|---|---|
| Ontological 엔진·Bolt·포털 | `uengine-oss/ontological-db` (`ONTOLOGICAL_DB_SRC`) | `main` @ `42bb77b` (2026-11-10 갱신 — virtual fabric 과 Neo4j 호환 수정이 상류에 합쳐짐. 예전 기준 `exp/virtual-fabric@9df7acc + 9b88b3a`) |
| 엔진 카탈로그 이전 | `scripts/migrations/ontological-*.sql` | 확장 버전이 0.1.0 그대로라 설치된 DB 는 스스로 바뀌지 않는다. 새 `.so` 를 넣고 한 번 실행 |
| 이 패키지의 Ontological 변경 | `patches/ontological/*.patch` | SHOW COLUMNS + `engine/tests/sql/14_fabric_statements.sql` 검사 |
| Ontology Studio (backend·frontend·skills·cliagents) | `/Users/uengine/ontologic/ontology-studio` | `feat/kinetic-action-layer` @ `4d6844d` |
| 이 패키지의 Studio SPA 변경 | `overlay/studio-frontend/` (새 파일), `patches/studio-frontend/*.patch` (AppShell.vue·main.js) | `scripts/build-frontend.sh` 가 얹는다. 패치가 안 맞으면 빌드가 멈춘다 |
| PostgreSQL 16.15, pgvector 0.8.7 | 공식 tarball | `.cache/` 안에서 소스 빌드 |
| 예제 데이터 | virtual_fabric 튜토리얼 이식 | `resources/sample/sample.sql`, `fabric.cypher` |

- `vendor/` 는 생성물이다(`fetch-sources.sh` 가 매번 지우고 다시 만든다). 손으로 바꿀 것은 `patches/` 에 둔다.
- 패브릭(데이터소스) 쪽에서 겪은 오류와 조치·예방(원천 고유 타입, 타입 다른 관계, 미리보기 501, 복합키, 시간대, `.so` 교체 절차)은 [`docs/fabric-troubleshooting.ko.md`](docs/fabric-troubleshooting.ko.md) 에 모았다. 패치는 `patches/ontological/0006-…`.
- 패치를 다시 만들 때: 원본을 `git archive` 로 풀어 두 벌(a/b)을 만들고 b 를 고친 뒤 `diff -ruN a b`. 1차·2차 모두 이렇게 만들었다.

## 4. 이어서 작업하는 법

```bash
cd /Users/uengine/uengine-platform/ontology-studio-desktop
env -u ELECTRON_RUN_AS_NODE npm start      # 개발 실행 (runtime/ 사용)
bash scripts/build-frontend.sh              # Studio SPA 만 다시 빌드 (수 초) — 화면 작업은 이것으로
npm run build:runtime                       # 전부 재빌드 (툴체인 캐시 있으면 ~1분)
npm run icon                                # brand-mark.svg → build/icon.png + resources/tray/
npm run dist                                # .app + zip
npm run e2e && npm run measure              # 검증 · 실측 갱신
open "dist/mac-arm64/Ontology Studio Lite.app"
```
- **실행 주의**:
  - 이 PC 의 쉘에는 `ELECTRON_RUN_AS_NODE=1` 이 걸려 있다. 빼지 않으면 Electron 이 Node 로 떠서 창이 안 뜬다.
  - 화면 확인은 별도 데이터 폴더로 띄우면 사용자 데이터를 건드리지 않는다: `ONTOLOGY_LITE_USER_DATA=<임시폴더> node scripts/e2e.js --dev`.
  - `--remote-debugging-port=9333` 은 쓰지 말 것 — 이 PC 의 다른 Chrome(다른 작업)이 9333 을 쓰고 있다.
  - 탭은 `WebContentsView` 라 `page.screenshot()` 하나로는 창 전체가 안 찍힌다. e2e 의 `snap()` 처럼 셸(탭 줄)과 활성 탭을 합성한다. `screencapture -l` 은 화면 기록 권한이 없어 실패한다.
- **데이터와 초기화**:
  - 사용자 데이터는 `~/Library/Application Support/Ontology Studio Lite/` 에 있다(pgdata, logs, `secrets.json`, `ports.json`). 처음부터 다시 보려면 이 폴더를 지운다.
  - 같은 위치의 `Ontology Studio/`(Lite 아님)는 기존 Podman 데스크톱 것이다. 건드리지 않는다.
  - 패키지 E2E 는 기본 데이터 폴더를 쓴다. 가상 노드 `PoLine` 을 만들었다가 지워 원래대로 둔다.
- **로그**: `<userData>/logs/` 의 desktop·postgres·bolt·portal·backend·mcp 로그와 `boot-timings.json`.
- **에이전트**: 기본은 cliagents + Claude Code — ONTOLOGIC Studio 데스크톱(`ontology-studio/desktop/src/main/studio.js` `resolveAgentBackend`)과 같은 규칙이다(`services.resolveAgent`). 이 PC 의 CLI 가 Studio 스킬로 구축·질의를 실행하고, Studio 도구는 agent-bridge MCP 로 쓴다. 키가 필요 없다. CLI 가 없으면 내장 에이전트(deepagents, `OPENAI_API_KEY` 필요)로 내려가고 홈에 이유를 보인다. 메뉴 「런타임 › 에이전트」로 바꾸면 Studio 프로세스 둘만 다시 띄운다. 예전 Lite 는 기본이 deepagents 여서 키 없이는 대화가 안 됐고, 시연 영상도 그 경로(OpenAI)로 찍었다. 상위 폴더의 `.env` 를 집어 오지 않도록 `PYTHON_DOTENV_DISABLED=1` 로 실행한다(의도한 동작).

## 5. 다음에 정할 것 / 남은 일 (우선순위 순)

1. **원천 데이터에 SQL 을 직접 보내던 Studio 기능을 어떻게 할지**(가장 큰 공백, 그대로).
   - 막힌 경로: Studio 의 text2sql `direct-sql`, MindsDB 문장(`POST /api/query`) → 브리지 501. 「데이터소스 기반 가상 클래스」 등이 동작하지 않는다.
   - 선택지 (a) Studio 를 Ontological **가상 노드(Cypher)** 질의로 바꾼다(계층 규칙에 맞다). (b) Ontological 의 `sql-gateway/` 를 붙인다.
   - → 사용자 결정이 필요하다. 데이터소스 탭이 생겨 (a) 쪽 재료(가상 노드 생성·미리보기)는 갖춰졌다.
2. **「테이블 구조로 바로 생성」은 여전히 동작하지 않는다 — 원인이 확인됐다.**
   - 이 기능(`/api/schema/generate-from-catalog`, LLM 불필요)은 패브릭이 아니라 그래프 안의 카탈로그 노드 `(:Table)-[:HAS_COLUMN]->(:Column)`·`REFERENCES`·`FK_TO_TABLE` 를 읽는다(`backend/src/modules/ontology/schema_ontology.py`). 전체판에서는 robo-analyzer 가 그 노드를 쓴다. Lite 에는 없다.
   - 빈 상태에서 그 Cypher 를 Ontological 이 `operator does not exist: text = jsonb` 로 실패시킨다(엔진의 Neo4j 호환 결함, 따로 고칠 거리).
   - 안: 셸이 `SHOW TABLES`/`SHOW COLUMNS` 로 그 카탈로그 노드를 Bolt 로 동기화(데이터소스 연결·새로 읽기 때). PK·FK 는 fdw 가 안 들여오므로 KEY 만 있다.
3. **발행 버튼이 없다.** 이 Studio 판 화면에는 스키마 발행이 없고, 구축 에이전트는 Golden Command 가 있을 때만 `schema_publish` 를 부른다. 문서로만 구축하면 질의가 "발행된 온톨로지가 없다"로 끝난다. 지금은 구축 대화에 "발행해 줘" 로 우회(시연 영상도 그렇게 찍음). 정할 것: 구축 끝에 자동 발행할지, 화면에 발행 버튼을 둘지(overlay/patch 로 가능).
4. **원천 엔진**: PostgreSQL·MySQL/MariaDB·Oracle·SQL Server 가 된다(3차). 남은 것 — 실제 SQL Server 2022 로 재기(Rosetta 켠 Docker 나 실서버), MindsDB·DB2·Snowflake 등 다른 엔진, MySQL TLS 검증을 데이터소스별로 켤지(지금은 전역 해제), Instant Client 배포 조건 법무 확인.
4-1. **클래스 이름 충돌**: Studio 의 클래스는 스키마를 넘어 전역이라, 예제 온톨로지와 사용자 온톨로지의 같은 이름 클래스(Supplier·Shipment 등)는 인스턴스가 섞이고, 발행된 유일 키와 겹치는 인스턴스는 적재되지 않는다(시드 로그에 남음). Studio 쪽 설계 문제 — 스키마별 라벨 네임스페이스가 필요하면 Studio 결정.
4-2. **Ontological 호환 결함(발견)**: `db.schema.visualization()` 이 없어 관계의 `observed_in_graph` 가 늘 false 로 보인다(엣지는 실제로 있다). `head()` 함수, `WHERE NOT a:Label` 도 지원하지 않는다.
4-3. **종료 3~4초**: Studio 백엔드가 kinetic 으로 이어진 연결 하나 때문에 graceful shutdown 상한(3초)까지 기다린다.
5. **탭 구조 이후 실측을 다시 해야 한다**(`npm run measure`). Studio 탭마다 렌더러 하나가 는다. 최소 사양 문구가 바뀔 수 있다.
6. **포털은 다크 전용**이라 라이트 테마에서도 포털 탭/화면은 어둡다. 맞추려면 포털 CSS 에 라이트 판을 패치로 넣어야 한다.
7. **운영 DB 가 없다.** 개발→운영 배포 기능은 꺼져 있다.
8. **배포 준비**: 서명·공증(Apple Developer ID · Windows 코드 서명) 없음. DMG(맥)·NSIS(Windows, CI 아티팩트)는 있다. Windows 판에는 MySQL·Oracle·SQL Server 커넥터가 아직 없다. Linux 판 없음.
9. **크기 줄이기**: 대부분이 Electron 233 MB · Python 201 MB · kinetic 의존성 101 MB 다(앱 619 MB, zip 199 MB).
10. **디자인 잔여**: 「품질 검수」 등 일부 화면 안쪽의 안내용 이모지는 그대로다(보드는 5차에서 테마를 따른다). 로고는 무채색(검정 박스 + 파낸 마크)이고 강조색은 포털의 청록이다. 트레이에 남겨 창 없이 백그라운드로 돌릴지(지금은 창을 닫으면 종료)도 정하지 않았다.
11. **이 PC 정리(선택)**: `.cache` 2.3 GB, `node_modules` 564 MB, `dist` 650 MB, `runtime` 280 MB.
12. **버전 관리**: `uengine-oss/ontological-studio`(비공개, main). `sources/` 스냅숏은 원천이 바뀔 때 `scripts/snapshot-sources.sh` 로 다시 만든다.

## 6. 하지 말 것
- 원본 저장소(`ontological-fabric`, `ontologic/ontology-studio`, `ontological-db`)를 직접 고치거나 커밋하지 않는다. 바꿀 것은 `patches/`·`overlay/` 나 이 프로젝트에서 한다.
- Studio 가 Ontological 내부 SQL(`og_catalog` 등)을 직접 부르게 만들지 않는다(계층 규칙). 브리지도 패브릭 **문장**만 보낸다.
- 브리지에 임의 SQL/Cypher 실행 경로를 열지 않는다. 새 쓰기 기능은 "구조화된 요청 → 문장 하나 + dry-run" 모양으로 더한다.
  - 예외(사용자 결정, 2026-11-10): `studio.env` `FABRIC_BRIDGE_SQL=true` 일 때만 Studio 의 SQL 기능(`text2sql/direct-sql`, MindsDB 식 뷰)을 브리지가 받는다. Ontological DB 안의 외부 테이블 위 읽기 전용 SELECT, 전용 역할 `og_fabric_sql`(`src/main/fabric-sql.js`). 기본은 꺼짐. 포털의 `OG_STUDIO_ALLOW_RAW_SQL` 은 슈퍼유저 SQL 이므로 켜지 않는다.
- 패키지에 없는 서비스의 기본 주소(:9000, :8095 등)를 열어 두지 않는다 — 이 PC 의 다른 서비스로 샌다.
- 참고로 받은 로고 그림을 그대로 쓰지 않는다(다른 제품의 것). 로고는 `src/renderer/brand-mark.svg` 하나만 고치고 `npm run icon` 으로 아이콘을 다시 만든다.
- 이 PC 에서 돌고 있는 다른 서비스와 포트를 건드리지 않는다:
  - Supabase 54321/5432x
  - process-gpt 8099/8888/8890/8895/8896/1192/5390
  - pgpt-pro 5180/8787
  - agent-share 8797
  - :9000 의 Java 서비스, :9333 의 Chrome 디버깅 포트
  - Docker 컨테이너

## 7. 새 채팅 첫 메시지 예시

```
/Users/uengine/uengine-platform/ontology-studio-desktop 의 HANDOVER.md 와 docs/DEVELOPMENT.ko.md 를 읽고
Ontology Studio Lite 작업을 이어서 하자. 먼저 5장 1번(원천 SQL 경로)과 2번(카탈로그 노드 동기화)을 같이 놓고 선택지를 비교해 줘.
```
