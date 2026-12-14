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
- 서버 모드(:27080): 홈을 브라우저에 열고 관리자가 프로젝트를 만들고 바꾼다. 로그인 없는 시험 서버(:28080)에서 Chromium 으로 전환·전환 중 페이지·
  만들고 열기·이름 확인 삭제를 확인했고, 실제 서비스(`ontological-studio.service`)를 새 코드로 다시 시작했다(기존 데이터 = 기본 프로젝트).

- **서버(:27080) 데이터 분리 (2026-11-12)**: 기본 프로젝트를 서비스 정지 상태에서 통째로 복사한 뒤 복사본에서 남의 것을 걷어냈다(기본 프로젝트는 그대로 — 사용자 선택 「복사만」).
  「통신사」(`p-d7f93d`): 그래프 telecom, 데이터소스 telecom_fm·gis·nms(MySQL :3306)·oss·tts(PostgreSQL :5432), 온톨로지 「통신 선로 장애 인지」「통신선로」, 대화 3, 코드 앱 「지역별 장비 로그」, 시스템 등록 없음.
  「한우식당」(`p-b830c2`): 그래프 hansoban + sample(processgpt 가상 노드 4개만), 데이터소스 hansoban·processgpt(:54322), 온톨로지 「한우 식당」「Process-GPT 실행 이력」(사용자 선택: 기본에도 남기고 복사),
  대화 33, 업로드 CSV 9개, 시스템 process-gpt 와 startCarrierReview 계획 14건. 공유 라벨(Supplier·ClientCompany·Engineer·SolutionModule)은 남는 스키마의 추출 실행이 만든 인스턴스만 남겼다
  — 그래서 이 복사본의 Process-GPT 이력에서 누리(IT 서비스) 엔지니어·고객사 쪽 연결은 끊긴다. 그래프 삭제는 Cypher 문장이 없어 엔진 관리 함수 `og_drop_graph` 를 썼다(일회성 이전 작업).
  strategy-service 의 Process-GPT 이력 갱신은 그때 열려 있는 프로젝트(보통 기본)에만 쌓인다.

- **서버 모드를 접속자별 프로젝트로 (2026-11-12)**: 전에는 서버 전체가 한 프로젝트였고 바꾸면 모두가 바뀌었다. 이제 프로젝트마다 워커 프로세스(`src/server/worker.js`)가 돌고
  사람마다 고른 프로젝트로 요청이 간다(쿠키 + 계정별 기억). procs.js 가 프로세스 전역 상태라 한 프로세스에 여러 런타임을 두지 않고 프로세스로 나눴다. 기본 프로젝트 워커는 원래 포트로 늘 돈다.
  시험 서버(:28080)에서 두 브라우저가 동시에 다른 프로젝트(Studio·패브릭·포털 모두)를 쓰는 것, 유휴 정지, 종료 시 잔여 프로세스 0 을 확인하고 :27080 을 다시 시작했다.
  메모리: 열린 프로젝트마다 ~0.8 GB.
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
- **코드 앱 Agent P0 — Studio 에서 실행 · 승인은 화면이 · 앱 샌드박스 (2026-11-20)**: 「앱 생성 에이전트 아키텍처 분석」 문서와 비교한 뒤 사용자 결정
  ("Platform에서 사용까지 고려", "6번도 테스트를 해야하므로 동작해야함", 단독으로 연 앱은 「B」 승인 팝업). n×m 부하 걱정에 대한 답: Agent 는 정의(데이터)이고
  실행은 이미 떠 있는 프로젝트 백엔드의 한 턴이라 상주 단위는 프로젝트 워커(≈0.8 GB)뿐이다.
  - 실행기 하나 `src/main/codeapp-agent-run.js` — Studio(`codeapp-agents.js`)와 Platform(`server/proxy/agents.js` 가 sync 사본 `agent-run.cjs` 사용)이 같이 쓴다.
    Studio 「Agent」 편집기에 「시험」(저장된 정의로 실행).
  - 앱은 샌드박스(CSP `sandbox`, 미리보기 iframe `sandbox`), 서버는 Origin 으로 호출자를 가른다(`callerOf`: 앱 null · 화면 같은 Origin · 도구 없음).
    `Sec-Fetch-Mode` 판정은 Studio·Platform 모두 없앴다(헤더 하나로 통과되던 것). 승인 창 `runtime/og-approve.js` 는 CodeAppView·Platform 앱 화면이 그리고,
    단독 탭은 `/apps/_approve/` 팝업(데스크톱은 `tabs.js` 가 자식 창으로 허용). 서버 모드는 쿠키 대신 경로 열쇠 `src/server/codeapp-gate.js`.
  - 코드 앱 에이전트의 `curl` 을 `og-api`(`resources/codeapp/og-api.py`)로 바꿨다. 규칙(AGENTS.md)은 턴마다 다시 쓴다.
  - 검증: Studio `npm test` 7개(새로 만듦), Platform `npm test` 124개, 두 화면 빌드, Chromium 으로 샌드박스 앱 → 화면 승인 창·단독 탭 팝업 승인·실행
    (앱의 approve 직접 호출 403, no-cors execute 는 백엔드에 닿지 않음, 부모 DOM 접근 거부, 인라인 스크립트 차단). 실제 LLM·kinetic 으로 act Agent 계획 →
    승인 E2E(Platform T013)는 아직. `runtime/frontend` 는 다시 빌드하지 않았다(실행 중인 :27080 이 새 /launch 경로 없이 깨지지 않게) — 재시작과 함께
    `scripts/build-frontend.sh`. Platform `codeapp-runtime/` 은 손으로 복사했다 — Studio 커밋 후 SOURCES 고정·sync(Platform tasks T019).
  - 남은 위험: Codex 공급자(`--full-auto`)는 og-api 제한 밖.
- **코드 앱 Agent P1 — 사람 단위 실행·사용 이력 (2026-11-20)**: 사용자 요청 "사용자 단위로 Agent 사용 이력이 보이는게 좋겠음".
  - 서버 모드에서 워커는 부른 사람을 몰랐다 → 게이트웨이가 서명한 머리글(`src/main/caller-user.js`, 키는 기동마다 새로 만들어 OG_WORKER 로만 — 환경 변수에 남기지 않음,
    앱 열쇠 경로는 열쇠의 사람). 데스크톱은 한 사람(`local`), og-api 는 「코드 앱 에이전트」(`builder`).
  - 실행은 부른 사람의 것: 대화는 그 사람만 잇고(`.agent-sessions.json` `{mode, owner}`), 동시 실행은 사람당 2 · 프로젝트 4(`codeapp-agent-run.js` `total`).
  - 실행기가 `agent.done`/`agent.fail` 에 요청 300자·답 600자·걸린 시간·도구 수·계획 id 를 남긴다 → Studio `codeapps/.agent-runs.jsonl`(2000줄 유지)·`GET /codeapps/api/agent-runs`,
    Platform 감사 `audit_event`·`GET /api/ontologies/:oid/agent-runs`. 화면: Studio 「Agent」 아래 「사용 이력」, Platform 「Agent 기록」(`#/agents/<oid>`). 내 것만, 관리자는 「모든 사람」.
  - 바뀐 결정: 전에는 Platform 감사에 Agent 입력의 글자 수만 남겼다. 이제 앞부분이 남는다(관리자 감사 API 에서도 보임).
  - 검증: Studio `npm test` 9개, Platform 125개, 두 화면 빌드. 작업 수준 요구가 생기면 Platform 쪽 워커 계층 강등·앱별 할당량(P1 나머지)을 이어서.
- **코드 앱 Agent 스트리밍 · 여러 사람 동시 (2026-11-20)**: PDF 검토의 1번(og.agent 스트리밍) + 사용자 "동시에 여러 사용자가 보낼 경우도 고려(채팅 세션)".
  - `og.agent(id, 입력, { onText, onEvent, signal })` — `Accept: text/event-stream` 이면 실행기가 AG-UI 모양 이벤트(RUN_STARTED · TEXT_MESSAGE_* ·
    TOOL_CALL_START/END(이름·설명만, 인자·결과는 안 감) · CUSTOM queued/plan · RUN_FINISHED · RUN_ERROR)를 흘린다(`codeapp-agent-run.js` `respond`, Studio·Platform 같은 코드).
    옵션 없이 부르면 전처럼 JSON 한 번. Studio 「Agent」 시험도 스트림(답이 생성되는 대로 마크다운으로, 조회 중·대기 중 표시, 「멈춤」).
  - 여러 사람: 한 대화는 한 턴씩(409 `busy` — 백엔드 `agent_runs` 가 거절하기 전에), 사람당 2, 그룹(Studio 프로젝트 4 · Platform 온톨로지
    `OGP_AGENT_RUNS_PER_ONTOLOGY`=4)이 차면 **줄을 선다**(먼저 온 순서, 최대 8명·60초, 넘으면 429). 앱을 닫으면(연결 끊김) 줄에서 빠지거나 백엔드 턴을 멈춘다(`/api/agent/stop`).
  - 저장한 턴은 백엔드에서 놓아 준다(`DELETE /api/agent/runs`) — 전에는 Agent 턴이 1시간 「가져갈 턴」으로 남아 「질의」에서 그 대화를 열면 다시 붙을 수 있었다.
  - 검증: Studio `npm test` 11개, Platform 128개, Studio 화면 빌드, og.js 스트림 파서(조각난 청크) 따로 확인. 실제 LLM 으로는 아직 안 돌려 봄.
- **코드 앱 생성 「멈춤」 (2026-11-20)**: 사용자 "Studio에서 생성 중간에 멈춰줄수도 있어야함". 코드 앱 화면에서 작업 중이면 「보내기」 자리에 「멈춤」.
  - `POST /codeapps/api/apps/<id>/stop`(Studio 화면만 — 앱·og-api 는 403). `code_app_turn.py` 가 CLI 를 자기 프로세스 그룹으로 띄우고 SIGTERM 을 받으면
    그룹째(og-api·node 등까지) 끝낸 뒤 `stopped` 를 남긴다(5초 뒤 SIGKILL). Windows 는 `taskkill /T /F`. 턴은 `ok: false, stopped: true` — 화면은 「실패」가 아니라 「멈춤」.
  - 고친 버그: 전에는 앱 삭제·Studio 종료 때 `child.kill()` 이 파이썬 래퍼만 죽여 CLI(Claude Code·Codex)가 남아 계속 파일을 고칠 수 있었다. 20분 제한도 같은 문제(CLI 만, 그 자식은 남음).
    지운 앱의 턴이 끝날 때 `.app.json` 을 쓰다 예외가 나던 것도 막았다.
  - 파일은 멈춘 때 그대로 남는다(되돌리지 않음) — 다음 턴에서 이어 고친다. 검증: `test/codeapp-stop.test.js`(진짜 턴 스크립트 + 자식을 띄우는 가짜 CLI).
- **Platform 에서 받아오기 (2026-11-24)**: 사용자 — 「Platform 에서 배치성으로 데이터 업데이트(매일 법령 같은 것을 체크하는 배치성 에이전트). Studio 는 늘 켜져 있지 않으니
  늘 떠 있는 Platform 에서 발행하고, 이후 Studio 에서도 그 부분을 업데이트 받아 최신본으로 작업」. Platform 쪽(작업·발행)은 Platform 저장소 specs/012 · HANDOVER.
  Studio 가 할 일은 둘이다 — 받기, 그리고 받지 않은 채 덮어쓰지 않기. 상세는 docs/DEVELOPMENT.ko.md 「Platform 에서 받아오기」.
  - 정한 것: 새 통로 없이 **같은 발행 체인**을 양쪽이 쓴다(Platform 단계는 `origin.kind = platform`). 받아오기는 3방향 병합이고 충돌은 사람에게 묻는다
    (「Platform 것으로」·「내 것을 두고」). 받지 않은 Platform 단계가 있으면 발행을 막는다(`behind`). 사용자에게 따로 묻지 않고 기존 구조에 맞춰 정한 것이다.
  - 넣은 것: `resources/platform-publish/studio_pull.py`(새), `studio_publish.py`(`remote`·`pull` 모드, 발행 전 확인, 상태의 `origin`), `src/main/platform-publish.js`
    (`/remote`·`/pull`, `behind` 응답), `PlatformPublishDialog.vue`·`platform-publish.js`·`LiteIcon.vue`(download), 사전 `ko-en.json`, 시험 `test/platform-pull.test.js` +
    `test/platform-publish/pull_check.py`, 그리고 돌고 있는 Studio 를 건드리지 않고 화면을 시험하는 길(`FRONTEND_OUT` · `ONTOLOGICAL_STUDIO_FRONTEND`).
    `ogp_*` 사본은 바꾸지 않았다(SOURCE.md 의 표 그대로).
  - 검증: `npm test` 16개. 실제 데스크톱 앱(Xvfb)으로 받아오기 · 받은 뒤 「바뀐 것 없음」 · 충돌 해결 뒤 발행(이 PC 변경만)까지 — 데이터는 데모 사본, Storage 는 시험 서버.
  - **지금 상태**: 발행 도구(파이썬)는 부를 때마다 새로 뜨므로 돌고 있는 Studio 서버(:27080)도 이미 새 `studio_publish.py` 로 발행한다(발행 전 확인 포함). main(JS)과 화면은
    재시작·`scripts/build-frontend.sh` 전까지 예전 것이다 — 그동안 Platform 이 단계를 내면 발행은 `behind` 문장으로 멈추지만 받아오기 버튼은 없다(재시작하면 생긴다).
    macOS · Windows 패키지 미확인. 실제 Supabase 로는 해 보지 않았다.
  - 남은 것: 다른 Studio PC 가 올린 **정의**(스키마·앱) 변경은 받지 않는다(예전과 같다 — 이 PC 의 다음 발행이 이긴다). 받은 노드의 임베딩은 다음 적재 때.
- **서비스 재시작 · 시연 영상 「코드 앱 Agent」 (2026-11-20)**: `scripts/build-frontend.sh` 후 `ontological-studio`·`ontologic-platform` 재시작(Platform 은 `npm run build:web`).
  영상 `demo/codeapp-agent/out/codeapp-agent.mp4`(2:04, 나레이션 없음 — 실제 화면 녹화, 기다림만 빠르게). 녹화가 실제 화면에서 찾아낸 것(고침):
  - 「사용 이력」이 Studio 화면에서 403 — 같은 origin GET 에는 Origin 이 없어 도구로 보았다. `callerOf` 가 `Sec-Fetch-Site: same-origin` 이면 사람.
  - 이력의 「앱」이 늘 비었다 — og.js 가 앱 id 를 안 보냈다. 데스크톱은 주소의 앱 id, 서버 모드는 게이트웨이가 열쇠의 앱으로 덮어쓴다.
  - 답 앞에 에이전트의 혼잣말(「…찾아봅니다」)이 붙었다 — 도구 호출 사이마다 별도 메시지(AG-UI TEXT_MESSAGE_START/END), 답은 마지막 메시지. og.js `onText` 도 메시지마다 새로.
  - 시험 실행·「사용 이력」의 답(이어서 요청도)을 「질의·액션」 채팅과 같은 마크다운으로(`lite/board/markdown.js` — 원문 HTML 은 글자로, 링크는 http(s)·# 만). Platform 「Agent 기록」도.
- **act 모드 Agent 의 계획을 앱에서 실행 (2026-11-20)**: 시연 영상 「통신 장애 Agent」(`demo/telecom-agents/`) 녹화에서 드러났다 — 조치 에이전트가 세운 계획을
  앱의 「계획 보기」 창에서 「실행」하면 kinetic-action 이 「plan 작성자만 실행할 수 있습니다」로 거절했다. 계획의 작성자는 에이전트 신원(`lite-agent`,
  KINETIC_AGENT_TOKEN)인데 창의 실행은 Studio 토큰(`lite-user`)으로 갔다. 채팅은 사람이 말하면 에이전트가 자기 계획을 실행하므로 문제가 없었다.
  이제 `codeapps.js` 의 실행 경로가, 그 계획이 **부른 사람 자신의** Agent 실행에서 나왔으면(`codeapp-agents.js plannedFor` — 사용 이력의 plans) kinetic-action 에
  에이전트 토큰으로 직접 실행한다(`runtime.js kineticAgent`). 승인·실행·취소가 Studio 화면에서만 되는 것(앱·도구 403)은 그대로. 시험 `test/codeapp-agents.test.js`.
  **Platform 은 아직**: `server/kinetic/routes.js` 가 대화 에이전트 계획의 승인을 일부러 막고(「화면에서 내 이름으로 다시 계획하세요」) 실행도 작성자만이라,
  act 모드 Agent 의 「계획 보기」→실행이 Platform 에서는 안 된다 — 여러 사람이 쓰는 서버라 설계 결정이 필요하다(예: 같은 계획을 보는 사람 이름으로 다시 계획해 실행).
- **코드 앱 Agent 에 파일 첨부 (2026-11-23)**: 소개 영상 「위험물 관리 법률」(`demo/hazmat-law/`)의 앱이 인허가증 **스캔본(PNG)** 을 받아야 했다 — 코드 앱은
  샌드박스라 OCR 라이브러리를 실을 수 없고, og.agent 는 글(4,000자)만 받았다. 사용자 결정: 기능 추가. `og.agent(id, 입력, { files })` → 실행기가 검증(종류는 내용으로,
  3개·5MB·합 8MB) → 그 대화의 `uploads/` 에 놓고(`backend.attach`) 프롬프트에 경로 → Agent 가 자기 Read 로 그림을 읽는다 → 턴이 끝나면 치운다(`backend.detach`).
  바뀐 곳: `src/main/codeapp-agent-run.js`(Platform 과 같이 쓰는 실행기 — `readFiles`·`uploadForm`·`composePrompt` 의 `[첨부 파일]`·`BODY_LIMIT`), `codeapp-agents.js`(attach·detach),
  `codeapps.js`(본문 한도·샌드박스 폴더), `resources/codeapp/runtime/og.js`(`files`), `resources/codeapp/AGENTS.md`(코딩 에이전트 규칙). Platform: `server/proxy/agents.js`·`studio.js`·
  `allowlist.js`(게이트웨이 전용 경로 `POST /api/upload`·`DELETE /api/files/agent-*` — 브라우저 통로로는 여전히 404)·`codeapps.js`, `codeapp-runtime/agent-run.cjs`·`og.js` 는 손으로 복사.
  검증: Studio `npm test` 14개, Platform 148개, 실제 데스크톱 앱(Xvfb)에서 PNG 를 넘겨 Agent 가 문서 제목·허가 번호·품명을 읽음(8초), 실행 뒤 첨부 파일 0개(`demo/hazmat-law/verify-attach.js`).
  남은 것: 백엔드는 다시 빌드하지 않았다(파이썬 변경 없음). 운영 Platform(:29080)·Studio 서버(:27080)는 재시작하지 않았다 — 재시작 전까지 운영은 예전 실행기(파일을 무시, 본문 64KB)다.
  Codex 공급자·내장 에이전트(deepagents)가 이미지 Read 를 하는지는 보지 않았다(Claude Code 만 확인). 앱 채팅(Platform `chat()`)은 본문 한도가 그대로 64KB 라 파일을 못 넘긴다.
- **동일 개체 판정 — 번호가 다른 이름은 다른 대상 (2026-11-23)**: 법령 19종(문서만)으로 구축하던 중 `quality_checkup` 이 끝나지 않았다(20분 넘게, 백엔드 CPU 100%).
  `quality/identity.py` 가 클래스 안의 모든 쌍에 글자 유사도(difflib)를 재는데, 파서가 붙인 이름이 「…시행령 제22조제1호」·「…제25조제1호」처럼 번호만 달라 fuzzy 0.95~0.97 —
  자동 기준(0.95)을 넘어 **SAME_AS 가 1만 5천 건 넘게 자동으로 생기고 있었다**(조·항·호 9,750개). 고침: 정규화한 두 이름의 숫자 열이 다르면 0점(`number_mismatch`), `normalize_name` 은 캐시
  (5,000개 클래스의 1,250만 쌍 7초). 회사 이름 표기 차이(「현대차증권 주식회사」↔「현대차증권」)·같은 번호(「1공장」↔「제1공장」)는 전과 같다.
  `patches/studio-backend/0010-identity-names-with-different-numbers.patch` + `runtime/studio/app/backend/…/identity.py` 에 바로 적용(`.pyc` 는 unchecked-hash 라 다시 컴파일해야 반영된다 —
  `python -m compileall --invalidation-mode unchecked-hash <파일>`). 남은 것: 같은 번호의 법·시행령 조문(「위험물안전관리법 제6조」↔「…시행령 제6조」, 0.88)은 여전히 검수 제안으로 간다 —
  구조 파서로 넣은 노드를 동일 개체 판정에서 뺄지(적재 경로 표식이 없어 지금은 못 가른다)는 Studio 쪽 결정. 클래스당 5,000개만 보는 상한도 그대로. Platform 고정 실행부는 구축을 하지 않아 영향 없다.
- **오래 걸리는 도구 — 루프 밖 실행·진행 알림, 추출은 동시에 (2026-11-23)**: 영상 구축에서 `extract_triples` 가 2청크짜리 발췌본에 772초 걸렸고, 그동안 백엔드가 통째로 멈췄으며
  (FastMCP 는 동기 도구를 이벤트 루프에서 그대로 부른다 — `quality_report`·`graph_stats` 시간 초과), Claude Code CLI 는 300초 무응답으로 호출을 버렸다
  (「sent no response or progress for 300s」 — CLI 의 `CLAUDE_CODE_MCP_TOOL_IDLE_TIMEOUT`, Studio 값이 아니다). 고침(`patches/studio-backend/0011-…`, runtime 에 바로 적용·pyc 재컴파일):
  ① `agent_bridge_mcp/server.py` — 모든 모드의 동기 도구를 스레드에서 돌리고 20초마다(`AGENT_BRIDGE_HEARTBEAT_SECONDS`) MCP 진행 알림을 보낸다. 도구 이름·설명·인자 스키마는 그대로.
  CLI 는 진행 알림을 받으면 무응답 시계를 되돌린다(시험 서버로 확인: 제한 30초에 40초짜리 도구 — 알림 있으면 완료, 없으면 중단). ② `shared/progress.py`(새 파일) — 도구가 `report()` 로 알리고
  `cancelled()` 로 부른 쪽이 떠났는지 묻는다. ③ `quality/extraction.py` — 모델 호출(청크×표본)을 4개씩 동시에(`QUALITY_EXTRACT_CONCURRENCY`, 1~16), 합치기·적재는 청크 순서대로라 결과는 같다.
  `max_chunks` 로 잘리면 통계에 `truncated`·`chunks_total` (전에는 말없이 버렸다 — 도구는 50청크≈9만 자까지), 취소되면 남은 호출을 걸지 않는다.
  확인: `npm test`(`test/backend-long-tools.test.js` → `test/backend/long_tools_check.py` 21항목, DB 불필요), 실제 앱 + 실제 CLI(`demo/hazmat-law/verify-extract.js`, 무응답 제한 60초로 조여서):
  같은 발췌본 772초 → 255초, 끊김 없음, 도는 동안 백엔드 응답 128회 최대 16ms. 답변 모드 질의 1회도 정상.
  남은 것: **호출 하나가 여전히 약 2분**(표본마다 `claude -p` 한 턴, `board.ask._call_cli`) — 법령 19종 전체는 525청크×3 = 1,575회라 4개씩 돌려도 13시간쯤이다.
  더 줄이려면 결정이 필요하다: 동시 실행 수(API 과부하 529 를 한 번 겪었다), 표본 수 3→1(자기일관성 신호를 잃는다 — 검수 정책), 추출 전용 빠른 모델, CLI 대신 API 직접 호출,
  구조 문서는 의무 문구가 있는 조문만(구축 에이전트가 이미 발췌본을 만든다). 동기 도구가 이제 겹쳐 돌 수 있다(전에는 루프가 사실상 한 줄로 세웠다 — 내장 에이전트 경로는 원래 스레드).
  운영 Studio(:27080)·Platform(:29080)도 같은 `runtime/` 을 쓰므로 프로젝트 백엔드가 새로 뜰 때부터 이 코드로 돈다. 패치 사슬을 처음부터 다시 적용해 보면 `ontology_mcp/projects.py`·`server.py` 가
  runtime 과 다르다(이번 변경과 무관, 확인 필요).
- **소개 영상 「위험물 관리 법률」 (2026-11-23)**: `demo/hazmat-law/out/ontologic-위험물-관리-법률.mp4`(5분 54초, 안치윤) — 법령 19종(문서만) → 골든 퀘스천 → 구축 → 질의 →
  Agent·코드 앱(인허가증 스캔본 → 적용 법규) → Platform 으로 발행 → Platform 에서 가져오기·질의·앱. 과정·숫자·다시 만들기는 `demo/hazmat-law/README.md`, 시나리오 `scenario.md`.
  사용자 결정: 문서만으로 시작(데이터소스·시스템·액션 없음), 인허가증은 스캔본 PNG(→ 위 「Agent 에 파일 첨부」). 프로젝트는 Studio 서버(:27080) `p-1870d3`, 운영 Platform `o-43d6a4` v1
  (LLM 키 미입력 — 질의·Agent 는 키를 넣어야 돈다, 공개 범위 restricted).
  이 촬영에서 드러난 제품 쪽 일: ① 동일 개체 판정(위) ② 구축 에이전트의 「의무 추출」(`extract_triples`)이 두 번 불렸고(발췌본 둘, 각 2청크 — 백엔드에서 772초·639초) 두 번 다 300초에 끊겼다.
  300초는 Studio 값이 아니라 Claude Code CLI 의 MCP 도구 무응답 제한이고, 도는 동안 백엔드 전체가 멈췄다(그 사이 로그도 비어 있다) → 고침: 아래 「오래 걸리는 도구」.
  법령 같은 구조 문서에서 이 단계를 건너뛰게 할지는 남은 결정 ③ 데스크톱에 임베딩 제공자가 없으면 의미 검색이 실패하고 답에 그 말이 적힌다 ④ 검수 탭에 같은 대상 확인 967건·값 충돌 783건이 남는다(에이전트에 기각 도구 없음)
  ⑤ 질의 화면의 추천 질문 칩이 예제(공급망) 문장으로 고정 ⑥ Platform 활성화 193초 동안 진행 표시가 없다 ⑦ Platform 가져오기 목록에서 `<키>/<파일>` 두 단계 발행본은 파일 이름 줄이 빈다.
- **「통신 장애 탐지」(`p-69c1d4`)를 다계층으로 (2026-11-25)**: 사용자 요청 — IP 장비·전송 장비 경보로 장애 구간을 찾고, 광선로 문제로 확인되면
  우회 경로를 운영자에게 낸다. 코드는 이 저장소가 아니라 데이터셋(`~/dataset`)에 있다(상세는 `~/dataset/README.md` 「목적: 장애 구간을 찾고 우회한다」).
  - 데이터: 관로 구간·공유위험(`ducts`·`line_ducts`, 경로 겹침에서 뽑음) · 광채널(`optical_channels`·`och_hops`) · IP 링크(`ip_links`) · 연계(예비) 케이블 27조.
    원천은 GIS `TB_DUCT_SECT`·`TB_CBL_DUCT`, NMS `och_trail`·`och_route`·`ip_link`. 기존 DB 는 지우지 않고 더했다(`generate_dataset.py --upgrade`, `load_db.py --upgrade`).
    로그 생성기는 세 계층으로 번지고(라우터·트랜스폰더 경보에는 선로 번호가 없다) 장애 유형에 `DUCT_DAMAGE`·`PORT_FAIL`, 장애가 아닌 작업·BFD 순간 단절이 섞인다.
  - 계산: `netsim/rca.py`(확정/보류/기각 판정, OTDR 로 위치) · `netsim/pce.py`(공유위험을 피한 우회 — 파장 재구성/여유 코어). 서비스 operation
    `analyzeIncidents`·`traceAlarmToCable`·`planDetour`(telecom-fault), `createDetourOrder`(telecom-ops). `eval/evaluate_rca.py`: 첫 경보 5분 뒤 241건 모두 확정, 우회 77/77.
  - 프로젝트: `~/dataset/register_multilayer.py`(재실행 안전) — 클래스 DuctSection·OpticalChannel·IpLink, 관계 7개, 인스턴스 700·관계 1,629, 액션
    `Cable.requestDetour`·`OpticalChannel.rerouteChannel`·`DuctSection.reportDuctDamage`, Agent 두 개의 지침. 워커는 `curl 'http://127.0.0.1:27811/projects/p-69c1d4/ready?timeout=600'` 로 띄운다.
    확인: 오류 감지 에이전트가 선로 번호 없는 라우터 LINK_DOWN 하나에서 관로 구간 D00070 손상(케이블 3조, 용산구국사 고립)까지 판정, 조치 에이전트가 우회 2건을 계획.
  - 남은 것: 그래프의 TroubleTicket 은 TTS 복제본이라 새 티켓이 안 보인다 — `register_multilayer.py --only-tickets` 를 돌려야 출동 지시 대상으로 잡힌다(가상 클래스로 바꾸는 것이 근본 해결).
    코드 앱 「선로·장비 실시간 현황」(같은 날 이어서): 케이블을 실제 경로(`Cable.route_json`)로 그리고, 계층·공유위험 탭, OTDR 절단 위치 표지(최근 72시간 미해소 경보 기준),
    「오류 분석」→「조치 계획」→「계획 보기」 서랍, 우회 경로(제안) 표시를 넣었다. 워커 주소로 직접 열면 Agent 호출이 401 이라 Studio 로그인 화면에서의 버튼 실행·승인 창은 확인하지 못했다.
    임베딩: `studio.env` 에 `OPENAI_API_KEY` 를 넣은 뒤 인스턴스 1,954건을 채웠다(등록 스크립트가 끝에 빠진 것을 채운다). 평가 질문 28개(H18~H24 다계층) 중 26 통과 — G3 은 전일 데이터 없음, H10 은 시연 때 생긴 티켓 없는 장애·수동 티켓 때문. 백업: `~/p-69c1d4.bak-20261125`, `~/dataset/output/network.db.bak-20261125`, `~/dataset-code-backup-20261125.tgz`.
  - Platform 반영 · 로그 생성기 주기(같은 날 이어서, 사용자 요청): 티켓 동기화 뒤 s5 발행(delta 185KB — 클래스 11·관계 24·액션 6·인스턴스 1,955·관계 9,679) →
    운영 Platform `o-a9f8c8` **v5 활성**. 첫 활성화는 `PASSES_THROUGH.from_km` 에 정수·실수가 섞여 Platform 엔진 열이 text 로 굳으면서 검증에서 막혔다 —
    Platform `tools/ogp_import/history.py` 를 고치고 그 데이터 공간의 열을 엔진 스키마 변경으로 되돌렸다(Platform HANDOVER 2026-11-25 항목).
    발행은 워커 웹 포트에 `POST /platform-publish/api/publish`(`content-type: application/json`, `Referer: http://127.0.0.1:<web>/`)로 했다.
    로그 생성기는 `--fault-rate 6 --fault-duration-scale 0.15 --pm-interval 5 --syslog-per-day 48 --run-minutes 720` 으로 다시 띄웠다(전: 장애 시간당 1건, PM 15분, 일상 로그 장비당 하루 6건, 180분).
    장애는 평균 10분에 1건, 지속 시간은 0.15배(평균 35분)라 동시에 걸려 있는 장애는 전과 비슷하게 3~5건이다. 12시간 뒤 스스로 멈춘다(systemd 유닛 아님 — `~/dataset/README.md` 의 명령으로 다시 띄운다).
- **「통신 장애 탐지」 장애 분석 기록 (2026-11-25)**: 사용자 요청 — 코드 앱의 장애 분석을 온톨로지에 남긴다. 결정: **자동 저장**(승인 없음) + 운영자 확정 표시(맞음/틀림, 사람 승인).
  코딩은 Opus 5.5 에이전트. 코드는 `~/dataset`(`netsim/pgsql.py` `ANALYSIS_DDL`, `services/ops.py` `/analyses*`, `register_multilayer.py`).
  - 저장: TTS `src_tts.trbl_analysis`(번호 `ANL-YYMM-#####`), telecom-ops `createFaultAnalysis`·`confirmFaultAnalysis`·`unconfirm…`·`withdraw…`·`listFaultAnalyses`.
    온톨로지에는 가상 클래스 `FaultAnalysis`(바인딩 `telecom_tts.trbl_analysis`, 철회 제외) + 관계 `ANALYZES_*`·`FOR_TICKET`(join_key). 데이터소스는 `REFRESH DATASOURCE` 로 새 표만 더했다.
  - 액션은 판정 대상 클래스 다섯(Cable·DuctSection·NetworkElement·Site·IpLink, 키 `code`)에: `recordFaultAnalysis`(대상 1건 승인 없음) · `confirmAnalysis`(`anl_no` 파라미터, 항상 승인).
    `FaultAnalysis` 에 직접 못 붙인 이유 — kinetic 은 그래프에서 대상을 찾는데 가상 클래스는 노드가 없고, 같은 이름의 fabric 가상 노드를 두면 발행이 UNIQUE 제약에서 실패한다.
  - `fault-detector` 를 mode `act` 로: 지난 기록 조회(맞음=선례, 틀림=경고) → 판정 → `recordFaultAnalysis` 한 번 계획·실행 → 끝줄 `분석 기록: ANL-…`. 실제 실행 1회로 확인(ANL-2611-00008, L00118).
    자동 실행은 에이전트 지침이 `ontology-act` 스킬의 「명시적 확인 없이 execute_plan 금지」를 덮는 데 기대고 있다 — 저장 실패가 잦으면 스킬에 예외를 명시한다.
  - 코드 앱: 감지 결과의 끝줄을 상태 줄로, 감지 에이전트 계획에는 「계획 보기」 없음, 서랍에 「맞음으로 확정」·「틀림으로 정정」, 선로·장비·국사 상세에 「분석 이력」 탭, 헤더 「미확정 분석 · 7일」.
  - 안 한 것: 확정 액션의 실제 승인·실행, Studio 로그인 화면에서의 버튼 실행, Platform 재발행(에이전트 모드·클래스·액션이 바뀌었다).
- **참고 모델 1단계 (2026-11-25, 런타임 반영·서버 재시작함)**: 사용자 요청 — 구축 입력은 의도·골든 퀘스천·적재할 소스뿐이라 TM Forum 같은 표준·메타모델 문서를
  "참고"로 줄 자리가 없었다(올리면 적재 대상이 된다). 결정: 앱은 참고 문서를 싣지 않고 웹 조사도 하지 않는다 — **사용자가 올린 문서로만** 참고 카드를 만든다.
  1단계는 스키마 저장 구조를 바꾸지 않는다. 코딩은 사용자 지시로 Opus 5.5 에이전트가 했다.
  - 화면 `patches/studio-frontend/0017-reference-model-documents.patch` + `overlay/…/lite/file-roles.js`·`FileRoleToggle.vue`: 업로드 파일마다 「적재 대상 / 참고 자료」,
    구축 1단계에 참고 자료 칸. 구축 요청은 `documents`(적재 대상)와 `reference_documents` 로 나눠 보내고, 의도 초안에는 참고 자료를 보내지 않는다. 참고 자료만으로는 구축을 시작할 수 없다.
  - 백엔드·스킬 `patches/studio-backend/0012-reference-model-documents.patch`: 역할은 업로드 폴더 밖 `upload_roles.json`(`PUT /api/files/{이름}/role`, 업로드 `role` 필드),
    참고 자료는 문서 색인에서 빠지고 프롬프트에 `[참고 모델]` 로 나간다(매 턴 역할 표로 바로잡음). 스킬 `ontology-build` Phase 1 에 정합 단계 —
    `references/reference-models.md`: 참고 카드 `_reference_cards.json`(원문 위치·인용 필수) → 클래스·관계마다 `_schema_design.json` 의 `alignments`·`reference_gaps` →
    설명 끝 `정합: 파일 · 개념 (같음|비슷함|넓음|좁음)` → 리포트 「참고 모델 정합」 절(충돌 목록 포함). 카드에 없는 표준 인용 금지.
  - 확인: 두 패치 모두 깨끗한 트리에 적용, `test/backend/reference_models_check.py` 49/49, 참고 자료 없는 요청의 프롬프트는 이전과 동일, 화면은 흉내 낸 응답으로 동작·캡처.
  - 반영(같은 날): `runtime/studio/app` 에 0012 적용 + 바뀐 파일 pyc 재컴파일(`compileall -f --invalidation-mode unchecked-hash` — 안 하면 옛 pyc 가 쓰인다) +
    화면을 별도 폴더에 빌드해 `runtime/frontend` 로 rsync + `ontological-studio.service` 재시작. 교체 전 파일 `~/ontological-studio-runtime-backup-20261125/`.
    시험 구축 1회(프로젝트 「참고 모델 시험」 `p-66c43d`, 소스 CSV 5개 + 참고 자료 IETF RFC 8345 YANG 2개, 약 5분): 참고 카드 11개(인용·줄 번호 원문과 일치),
    클래스 4·관계 3 모두 정합 기록(`SUPPORTING_LINK`·`SOURCE_NODE`·`DEST_NODE` 는 표준 이름 채택), 설명 끝 `정합:` 줄, 리포트 「참고 모델 정합」 절과 빠진 것 3건,
    참고 자료는 그래프에 적재되지 않음, 골든 퀘스천 3개 통과. Platform 은 구축 모드를 막아 두므로 반영할 것 없음(런타임 사본은 2단계 때 갱신).
  - 남은 것: Studio 로그인 화면에서 역할 전환·구축을 사람이 한 번 눌러 보는 확인, 영어 모드 화면, Docker 샌드박스. 내장 에이전트(deepagents)는 여러 대화의 업로드가 한 폴더에 보이는 기존 한계가 있다.
    2단계: 참고 카드 저장소, 클래스·관계의 정합 속성, 화면 표시, 질의 쪽 노출.
- **Databricks JOIN 넘김 + LIMIT 버그 수정 (2026-12-02, 런타임 반영함)**: 조사 — 같은 데이터소스 안의 JOIN 을 postgres_fdw·mysql_fdw 는 원천으로 넘기지만
  databricks_fdw 는 테이블마다 전부 가져와 로컬에서 조인했다(`kr_tts` 안의 행동 하나가 약 58만 행 전송, 8~27초 / Databricks 직접 실행 2초).
  - `fdw/databricks_fdw/src/pushdown.rs`(새 파일): 같은 FDW 서버의 JOIN(INNER·LEFT·RIGHT·FULL, 3개 이상 포함)과 그 위의 GROUP BY·집계·HAVING,
    JOIN 이 쿼리 전체일 때의 ORDER BY·LIMIT 을 원격 문장 하나로 보낸다. `EXPLAIN VERBOSE` 에 `Remote SQL` 로 보인다.
    supabase-wrappers 에 JOIN 콜백이 없어 `fdw_routine_hook` 으로 플래너·실행 콜백을 덧씌우고, 우리 계획이 아니면 원래 콜백으로 넘긴다.
    정확히 옮길 수 있는 식만 넘긴다 — 열·상수·비교·LIKE/ILIKE·IN·AND/OR/NOT·IS NULL·정수 넓히기 형변환, COUNT/SUM/MIN/MAX, 실수형 AVG
    (정수 AVG 는 PG 가 numeric 이라 끝자리가 달라 넘기지 않음). 산술·함수·CASE·파라미터가 있으면 그 JOIN 은 예전처럼 로컬에서 한다.
  - 기존 버그 2건도 고쳤다(운영에서 틀린 답이 나오던 것): ① JOIN 쿼리의 LIMIT 이 각 테이블 스캔에 따로 넘어가 `a JOIN b … LIMIT 5` 가 각 테이블 앞 5행끼리 조인됐다
    (실측: 0행 반환). 이제 테이블이 하나뿐이고 조건·ORDER BY 가 모두 넘어갈 때만 LIMIT 을 넘긴다(`fdw/vendor` 패치). ② `LIMIT n OFFSET m` 이 OFFSET 을 두 번 적용했다.
  - 확인: 별도 시험 클러스터에서 실제 워크스페이스로 6개 쿼리를 기존 방식과 대조해 모두 같은 결과(Q3·Q4 는 120~210초 → 2~3초), RIGHT·FULL·EXISTS·prepared·시간 초과 후 세션 정상.
    반영: `runtime/pg/lib/postgresql/databricks_fdw.so` 교체(이름 바꾸기 방식, 이전 파일 `.cache/databricks_fdw.so.bak-20261202`). 새 연결부터 적용된다.
  - 한계: 넘김은 **같은 FDW 서버** 안에서만 된다(PG 가 서버 OID 로 판단). → 아래 「접속 정보별 서버 공유」로 해결.
    쿼리가 취소돼도 Databricks 쪽 문장은 계속 돈다(기존과 같음). databricks_fdw 는 아직 빌드 스크립트·git 에 없다(`fdw/` 미추적) — 빌드는
    `cd fdw/databricks_fdw && CARGO_HOME=… RUSTUP_HOME=… PGRX_HOME=…(.cache 아래) cargo build --release --offline`.
- **접속 정보별 FDW 서버 공유 (2026-12-02, 런타임 반영함)**: 데이터소스마다 서버(`og_ds_<이름>`)를 만들던 것을, 접속 정보
  (FDW·서버 옵션·PUBLIC 사용자 매핑 = 엔진·호스트·포트·DB/웨어하우스·계정·비밀번호)가 같으면 서버 하나(`og_src_<해시>`)를 함께 쓰게 했다.
  데이터소스 이름·로컬 스키마(`kr_oss.*`)·가상 타입은 그대로이고 밑의 서버만 공유한다. 그래서 같은 원천의 데이터소스를 넘나드는 JOIN 이 원천으로 넘어간다
  (Databricks 같은 웨어하우스, MySQL 같은 서버의 다른 database, PostgreSQL 같은 DB 의 다른 schema).
  - 엔진 패치 `patches/ontological/0010-fabric-one-server-per-connection.patch`(`fabric/mod.rs`·`sqlish.rs`): 등록은 접속 정보로 서버를 찾아 재사용하고,
    삭제·재등록·REFRESH·쓰기 막기 트리거·SHOW TABLES/COLUMNS/ROWS/DATASOURCES·의존 가상 타입 검사는 서버가 아니라 **스키마**(이름, `og_ext_<이름>__*`)로 데이터소스를 가린다.
    서버는 마지막 데이터소스가 지워질 때 함께 지운다.
  - 기존 데이터소스 이전: `og_fabric_share_servers()`(슈퍼유저) — 외부 테이블의 서버를 카탈로그에서 바꿔 끼워 뷰·가상 타입·권한을 그대로 둔다(PG 에 `ALTER FOREIGN TABLE … SERVER` 가 없음).
    다시 실행해도 안전. 설치본에는 `scripts/migrations/ontological-0002-shared-fabric-servers.sql` 로 함수를 넣고 실행한다(**프로젝트 DB 마다**).
  - 확인: 운영 DB 복사본에서 이전 전후 뷰 399·매핑 68·트리거 76·외부 테이블 권한 동일, 등록·재사용·단일 가져오기·재등록·삭제(서버 유지/마지막이면 제거) 시험.
    `kr_oss.svc_path_hop × kr_ran.bts` 집계 84초 → 3.3초(결과 28,146행 동일), `telecom_fm × telecom_nms`(MySQL)·`telecom_tts × telecom_oss`(PG) 도 원격 한 문장.
    반영: 기본 프로젝트·`br-1f80f9` 이전 완료, `ontological.so` 교체 후 서비스 재시작. 백업 `.cache/backup-20261202054103`(이전 .so·SQL·두 DB 덤프).
    `2-ce24ea` 프로젝트는 꺼져 있어 이전 안 함 — 켠 뒤 마이그레이션 SQL 실행.
  - 남은 문제(이번 변경과 별개, 기존부터): ① Cypher 의 `WHERE a.x = b.y` 는 `IS NOT DISTINCT FROM` 으로 컴파일돼(`cypher/compile.rs` BinOp::Eq) 해시·머지 조인도,
    원천 JOIN 넘김도 안 되고 Nested Loop 가 된다. ② mysql_fdw 가 MySQL ENUM 열의 ORDER BY 를 원천에 넘기는데 MySQL 은 ENUM 을 정의 순서로 정렬해
    `ORDER BY ne_type` 결과 순서가 틀린다(단일 테이블에서도 동일).
- **databricks_fdw 넘김 결함 3건 수정 + 통신장애_br 행동 6개 재작성 (2026-12-03, 런타임 반영함)**: 사용자 요청 — MindsDB 비교
  (`docs/mindsdb-vs-ontological-query.ko.md`)에서 찾은 세 가지. 코드는 `fdw/databricks_fdw/src/pushdown.rs`·`lib.rs`(여전히 git 미추적, 수정 전 소스 `.cache/backup-dbxfdw-src-20261203/`).
  - ① 원격 JOIN 의 열 순서: SELECT 는 경로 생성 때의 `joinrel->reltarget` 순서인데 GetForeignPlan 이 GROUP BY 처리 뒤 바뀐 `rel->reltarget` 으로
    `fdw_scan_tlist` 를 만들어 값이 밀렸다(`top_tickets_by_impacted_circuits` 오류, 형이 맞으면 조용히 틀린 값). 이제 경로의 `pathtarget` 을 쓰고, `fdw_private` 에 열 수를 넣어 다르면 오류.
  - ② LIMIT 이 있으면 넘김 경로가 정렬 비용에 밀려 로컬 Merge Join 이 되던 것: 쿼리 순서(`query_pathkeys`, GROUP BY 위는 `sort_pathkeys`)를 Databricks 가 똑같이 내는 형이면
    ORDER BY(+상수 LIMIT/OFFSET)를 넣은 정렬된 경로를 추가로 낸다. 문자열은 정렬 규칙이 C 일 때만(`lc_collate_is_c`, 운영 DB 는 C), 그 밖의 collatable 형은 제외.
    기존 `order_limit`(정렬 없음 표시로 ORDER BY LIMIT 을 넘기던 것)은 이것으로 바꿨고 같은 형 제한이 걸린다.
  - ③ 넘김 범위: 세미/안티 조인(`EXISTS`·`IN (서브쿼리)`·`NOT EXISTS` → `[NOT] EXISTS (SELECT 1 …)`; 안쪽을 참조하는 조건은 등가류에서 온 것까지 EXISTS 안으로),
    정수·실수 `+ - *`, 검색형 `CASE`, 정수→문자열 CAST. 웨어하우스가 ANSI 모드(정수 넘침 오류)임을 확인하고 넣었다 — 워크스페이스에서 ANSI 를 끄면 산술 넘김은 뜻이 달라진다.
  - 새 설정 `databricks_fdw.pushdown`(기본 on, USERSET): off 면 넘김 이전처럼 테이블별로 가져와 로컬에서 조인. 대조 기준이자 비상 스위치. FDW 를 그 연결에서 처음 쓰기 전에는 SHOW 가 모른다고 나온다(SET 은 됨).
  - 행동(`br-1f80f9`, 스키마 `ed19aca59039`) 6개를 같은 뜻의 넘김 가능 SQL 로: DISTINCT 서브쿼리 조인 → EXISTS, NOT IN → NOT EXISTS(svc_no·och_no NULL 0건),
    `CAST(obj_ref AS INTEGER)` → `CAST(CBL_SN AS TEXT) = obj_ref`(CB 50,227건 모두 정수 표기), top_tickets 는 ROUND(EXTRACT) 를 집계 밖으로. MCP `behavior_create` 로 저장(실행 검증 통과) 후
    `POST /api/schema/ed19aca59039/publish`(발행 전 발행본=세션 DB 확인). 세션 DB 백업 `.cache/br-1f80f9-sessions.db.bak-20261203`.
  - 확인: 별도 시험 클러스터(런타임 PG 복사본, 같은 웨어하우스)에서 pushdown off 결과와 대조 — 원래 행동 10개(Studio 형태·LIMIT 감싼 형태)·재작성 6개·회귀 10개 모두 같음
    (bypass_cables 는 동률 순서만 다름). 운영 invoke 2회: 행동 10개 1.5~7.4초(수정 전 2~48초, top_tickets 는 오류였음).
    반영: `runtime/pg/lib/postgresql/databricks_fdw.so` 이름 바꾸기 교체, 이전 파일 `.cache/databricks_fdw.so.bak-20261203`. 새 연결부터.
  - 남은 것: 넘김 경로 비용이 행 폭을 안 봐서 조인 결과가 넓어지는 질의는 넘김이 더 느릴 수 있다(원래 top_tickets SQL 18~22초 vs 로컬 10~13초).
    `unprotected_backhaul_ratio_by_sido`(DISTINCT 매핑)·`recovery_time_by_cause`(단일 테이블 EXTRACT)는 그대로. MindsDB 컨테이너(`robo-mindsdb`)에 비교용 Databricks 패키지를 설치해 둠.
- **자연어 질의 측정 — Studio vs MindsDB 에이전트 (2026-12-03)**: `docs/br-natural-language-queries.ko.md`(Studio 11문항 SQL·시간), `docs/br-nl-studio-vs-mindsdb.ko.md`(같은 문항 MindsDB 비교·교차 실행).
  - 찾은 것: ① Studio 에이전트 SQL 범위 검사가 보조 테이블(`extra_tables` 의 `"kr_nms.och_route"`)을 스키마째 허용 목록에 넣고 SQL 쪽은 스키마를 떼어 비교해 `och_route`·`tb_cbl_duct` 를 거부(`datasource_exec.allowed_tables`, 2026-12-04 수정).
    ② 에이전트 SQL 은 CTE·DISTINCT 서브쿼리·NOT IN 이 많아 databricks_fdw 넘김이 안 돼 16~77초 — MindsDB 는 단일 데이터소스면 문장 전체를 넘겨 1~2초. 문장 전체 넘김이 다음 개선 후보.
  - MindsDB 컨테이너(`robo-mindsdb`) 수정(측정용, 백업 `.bak-20261203`): pydantic-ai `models/anthropic.py`(claude-opus-5/sonnet-5 는 tool_choice auto),
    `/mindsdb/mindsdb/interfaces/agents/utils/sql_toolkit.py`(Databricks 테이블 목록 열 이름 소문자화 — 실행 코드는 `/venv` 가 아니라 `/mindsdb/mindsdb`). 데이터소스 `kr_fm…kr_tts` 등록해 둠. 에이전트는 삭제.
  - 측정용 Studio 대화 `[측정] …` 11개가 br-1f80f9 대화 목록에 남아 있음.
- **자연어 질의 개선 P1~P7 (2026-12-04, 런타임 반영함)**: 사용자 요청 — `docs/br-nl-improvements.ko.md` 의 개선안을 순서대로 모두. 결과·실측은 그 문서 4장.
  - P1 행동 실행 도구 `ontology_invoke_behavior(class_name, behavior_name, arguments, limit)` — MCP(`ontology_mcp/server.py`·`runtime_adapters.invoke_behavior`)와 답변 에이전트 도구(`mcp_answer_tools.py`).
    바인딩 SQL 템플릿에 인자를 넣어 `run_direct_sql` 로 실행. 안내문(ontologic-agentic-rag SKILL·two-step-retrieval)은 「행동이 맞으면 먼저 실행, 없을 때만 SQL」.
  - P2 문장 통째 넘김: FDW `databricks_fdw_remote_query(server, sql)`(`fdw/databricks_fdw/src/remote.rs`, 확장 0.2.0, SELECT/WITH 한 문장만·쓰기 낱말·주석 거부, 취소·시간초과 시 Databricks 문장도 취소).
    브리지 `fabric-sql.js` `remote()`·`remoteCatalog()`(GET `/text2sql/remote-catalog`), 실행 권한은 `og_fabric_sql` 만(`setup()` 이 `ALTER EXTENSION … UPDATE` 후 부여).
    Studio `ontology/remote_sql.py`(sqlglot 27.29.0, `build-studio.sh` 가 설치): 테이블이 모두 한 Databricks 서버면 PG → Databricks 로 바꿔 실행, 거부·오류면 기존 경로(시간 초과는 되돌리지 않음).
    시간대(KST 벽시계)·DECIMAL 정밀도·EXTRACT·재귀 CTE(정밀도 통일·배열 덧붙임)·출력 열 이름(브리지 normalize 와 같은 철자)까지 맞춤. 응답에 `executed_on: "warehouse"`.
  - P3 단일 테이블의 여러 열 `OR`·`LIKE` 조건을 원격 WHERE 로(`pushdown.rs` `get_paths`). 함께 고친 기존 결함: 일부 조건만 넘길 수 있는데 집계를 넘겨 전체 행을 세던 것
    (`count(*) … WHERE a OR b` 가 80만 건) — vendor `upper.rs` 가 조건을 모두 넘길 수 있을 때만 집계 넘김(`qual_pushable`, 패치 `fdw/vendor/supabase-wrappers-0.2.4.patch` 재생성).
  - P4 `allowed_tables` 가 보조 테이블도 스키마 떼고 비교. P5 HTTP 대기 = 문장 상한 + 15초, 시간 초과는 「실행 시간 초과(N초) — 범위를 좁히거나…」+`timed_out`. P6·P7 안내문(한 번에 SQL 하나, 키가 주어지면 resolve_entity 생략).
  - 반영: `.so` 교체(이전 `.cache/databricks_fdw.so.bak-20261204`), 확장 스크립트 `runtime/pg/share/postgresql/extension/databricks_fdw--0.2.0.sql`·`--0.1.0--0.2.0.sql`, 백엔드 패치 `patches/studio-backend/0017-behavior-invoke-and-warehouse-sql.patch`.
    `fdw/` 는 여전히 git 미추적.
  - 끄기: Studio 환경 `DATASOURCE_REMOTE_SQL=false`(문장 넘김), PG `SET databricks_fdw.pushdown = off`(경로 넘김 전체).
  - 확인: PG 경로 vs 원천 실행 대조 47건(행동 10 + 측정 SQL 37) — 결과 같음 44, LIMIT 경계 동률 순서만 다름 1, PG 쪽만 실패 2(300초 초과 1·에이전트 SQL 의 PG 형 오류 1 — 원천은 2~3초에 성공), 열 이름 42/42 같음. 합계 PG 746.6초 → 원천 66.3초.
    자연어 11문항 총 795.1초 → 325.2초(MindsDB 545.8초). 측정 대화 `[측정-개선후] …` 12개가 br-1f80f9 목록에 남아 있음.
  - 남은 것: MindsDB 방언 SQL(`TIMESTAMPDIFF` 등) 3건은 변환 안 함(기존 경로). 여러 서버·여러 원천에 걸친 SQL 은 기존 경로.
- **0.1.4 릴리스 (2026-12-07)**: 커넥터 13종 + 0.1.3 이후 main 의 기능(프로젝트·코드 앱 Agent·Platform 발행/되받기·자연어 질의 개선). 처음으로 **세 설치 파일을 모두 CI 로** 만들었다.
  - Windows CI 가 frippery.org 403(러너 IP 차단, 캐시 만료 후 드러남, run 47272347966)으로 깨져 있었다 → busybox-w32 를 버전 고정(FRP-6354, sha256)하고
    소스 저장소의 **`build-deps` 릴리스**(시험판, Latest 아님 — busybox exe + 그 버전 소스 tgz)에서 `gh release download` 로 받는다. `get()` 는 실패한 URL 을 표시하고 403/5xx 도 재시도.
  - 커넥터를 Windows 에서 빌드하며 고친 것: `build-connectors.sh` 의 curl.exe·cargo 경로(`MSYS_NO_PATHCONV` 라 `/d/a/…` 가 그대로 감), MSVC bindgen 의 enum 이 i32 라
    supabase-wrappers `ImportSchemaType` 판별값에 `as u32`(vendor 패치에 추가). macOS 는 og_connectors·databricks_fdw 에 `.cargo/config.toml`(`-undefined dynamic_lookup`).
  - **macOS CI 새로 만듦** `.github/workflows/macos.yml`: macos-15(arm64)·macos-15-intel(x64)에서 `build-all.sh` → `npm run dist` → E2E. 캐시는 툴체인·다운로드만(타깃 폴더는 수 GB).
    Intel DMG 는 0.1.1 이후 처음. main 푸시(md·docs·demo 제외)와 수동 실행으로 돈다. 한 번에 약 1시간 반(Intel), 50분(arm64).
  - 두 워크플로 모두 E2E 뒤 `scripts/check-connectors-load.sh` 가 패키지의 PostgreSQL 로 커넥터마다 `CREATE EXTENSION`(Windows: postgres_fdw·og_connectors·databricks_fdw·oracle_fdw, macOS: + mysql_fdw·tds_fdw).
  - 릴리스: main 929a96c 의 run 47778282351(Windows)·47778282408(macOS) 아티팩트 → `uengine-oss/ontological-studio-releases` v0.1.4(Latest), 웹사이트 Intel 버튼도 `releases/latest`.
  - 넣지 않은 것: `patches/studio-backend/0018`(10억 건 5·8홉 SQL 변환 수정)·`0019`·`studio-frontend/0024` 는 그때 커밋되지 않은 다른 작업이라 0.1.4 에 없다.
- **0.1.5 준비 — feat/golden-augment 를 0.1.4 위로 (2026-12-14, 가지 `feat/release-0-1-5-relinfer`, 초안 PR)**: 사용자 선택 「가지를 합쳐 0.1.5 로」.
  사이트 튜토리얼 22~24장 · 제품 페이지가 소개하던 관계 제안 · 답 가능성 · 원천 암호 참조가 처음 출시본에 들어간다. 상세 · 결정 · 증빙은
  `openspec/changes/release-0-1-5-relinfer/`(design.md D1–D17, verify.md).
  - 넣은 것: 관계 제안(`resources/relinfer` = robo-data-catalog `eaed1e8` 1.6.0, 브리지 `POST /fabric/relationships/suggest`, 데이터소스 탭 「관계 제안」),
    답 가능성 판정(MCP `ontology_check_answerable`), 원천 암호를 키체인/Vault 참조로(`src/main/credentials.js`, 엔진 `fabric_inline_passwords`),
    용어집 · 인증 · 값 확인 · 그래프 Cypher behavior(`ontology_run_behavior`), Ossie YAML(파일 메뉴), 그래프 노드 자리 기억 · 클래스의 행위 목록,
    질의 탭은 새 대화, 작업 중 지시를 cliagents 조향 API 로(cliagents 9adb52b), 골든 퀘스천 저장 · 제안, `QUERY FABRIC` 원천 SQL 경로, NVIDIA 대비 보완(엔진 Neo4j 의미 · 하위 질의 등, 백엔드 답의 모양 확인 등).
  - 패치 번호: 엔진 가지 0005–0015 → **0012–0022**(42bb77b + main 0001–0011 위로 다시 얹음) + 새 **0023**(Oracle · og_mysql 원천 표 종류 · 기본 키), 백엔드 0005–0023 → **0018–0036**
    (시험 패치 같은 번호) + 새 **0037**(behavior 실행기 하나), 화면 0010–0015 → **0024–0028**. main 의 열도 스냅숏에 정확히 들어가게 다시 만들었다(빌드가 어긋남을 멈춤).
  - main 을 지킨 곳: MCP 서버(프로젝트 범위) · `run_off_the_loop` · 접속 정보별 서버 공유(자격 증명 파일은 데이터소스 이름으로) · 모든 OS 의 Rust 커넥터(og_connectors · databricks_fdw 가
    `password_file` 을 읽게 함) · `FABRIC_BRIDGE_SQL` 경로 · 코드 앱 `og-api` 규칙 · 그래프 「액션 편집」. Windows 의 Oracle 은 0.1.4 와 같은 연결 방식(공식 oracle_fdw).
  - 빌드: Studio 는 늘 `sources/ontology-studio`(env.sh — 개발 체크아웃과 품질 파일이 다름, `ONTOLOGY_STUDIO_SRC` 로 바꿈), `uv export --frozen`.
    `sources/ontological` 은 `snapshot-sources.sh` 로(ontological-db 를 42bb77b 로 둔 클론을 `ONTOLOGICAL_DB_SRC` 로).
  - 시험: relinfer 110 · `npm test` 70(건너뜀 1) · Studio 백엔드 1906(새 실패 0) · 개발 E2E 6종 · 이 PC 의 arm64 패키지 E2E 3종 · 영어 모드 남은 한글 0.
    열리지 않은 프로젝트 MCP E2E 12/12(개발 · 패키지). 실습 원천(조직 · 정원 관리 9개 데이터소스)에서 관계 제안 5개 모두 정답(공통코드 조회 · 조인 키 · 같은 이름 `c002` 함정은 relinfer 규칙 몫 — verify.md).
  - 열리지 않은 프로젝트(MCP 가 부르면 게이트웨이가 띄우는 백그라운드 워커 — Node 라 키체인이 없음)는 보관된 것을 앱 메인 프로세스에 물어 받는다
    (`src/main/index.js secretFor` · `mcp-gateway.js` `secret` 메시지 · `src/server/worker.js` `secrets` · `credentials.js` `remote`). 워커의 프로젝트 것만,
    값은 메모리 · 그 채널에만. 합친 직후에는 그런 프로젝트가 시작조차 못 했다(앱 비밀값을 풀지 못함). 시험 `scripts/e2e-background-project.js`(실습
    PostgreSQL 읽기 전용 계정 또는 `BG_PG_*`) · `test/background-secrets.test.js`.
  - **남은 것**: CI 가 계정 결제 · 지출 한도로 시작되지 않았다(run 49274198516 · 49274204111) — 풀리면 `gh workflow run macos.yml/windows.yml --ref feat/release-0-1-5-relinfer`,
    세 설치 파일과 패키지 E2E 를 확인한 뒤 main 병합 · 릴리스. 조향 · 골든 제안 화면은 실제 CLI 턴으로 아직 안 돌림.
- **데이터 패브릭 커넥터 13종 (2026-12-04, 런타임 반영함)**: 사용자 요청 — 많이 쓰는 DB 커넥터를 기존 포함 10개 이상, Linux·macOS·Windows 모두.
  기존 5(PostgreSQL·MySQL/MariaDB·Oracle·SQL Server·Databricks) + 새 8(TimescaleDB·SQLite·MongoDB·InfluxDB·ClickHouse·Snowflake·BigQuery·Elasticsearch/OpenSearch). 전체 정리: `docs/fabric-connectors.ko.md`.
  - 새 확장 `og_connectors`(`fdw/og_connectors`, pgrx + 패치한 supabase-wrappers, **C 라이브러리 없이 Rust 만** → 세 OS 같은 코드): FDW 10개
    (sqlite·mongodb·influxdb·clickhouse·snowflake·bigquery·elastic + `og_mysql_fdw`·`og_sqlserver_fdw`). TimescaleDB 는 postgres_fdw 별칭.
  - 엔진(`patches/ontological/0011`): 새 엔진 분기, `mysql`·`sqlserver` 는 C 커넥터(mysql_fdw·tds_fdw)가 없을 때만 og_* 로 → Windows 도 같은 `ENGINE =`.
    브리지 `fabric-bridge.js` ENGINES 14개, `runtime.js` 설치된 확장으로 엔진 목록, 데이터소스 탭 연결 폼(엔진 묶음·비밀 키 입력란·TLS 선택).
  - vendor supabase-wrappers 에 `group_by_pushable` 추가(패치 재생성). 대소문자 무시 콜레이션 원천은 결과가 PostgreSQL 과 같도록 넘김을 제한(문제 정리 10번).
  - 빌드: `scripts/build-connectors.sh`(모든 OS, `build-all.sh`·`win/build-windows.sh` 가 부름). Linux C 커넥터는 `build-fdw-linux.sh` 가 이제 oracle_fdw(+Instant Client 23
    Basic Light 144 MB·libaio)·tds_fdw(+FreeTDS, DATETIME 형식 파일)까지. Windows 는 oracle_fdw 공식 배포 DLL + Instant Client, MySQL·SQL Server 는 og_*.
  - 함께 고친 C 커넥터 결함: mysql_fdw 가 `INT/BIGINT UNSIGNED` 를 좁은 형으로, `SET` 열이 있는 테이블은 아예 건너뜀(`patches/mysql_fdw/0002`),
    `YEAR`·`TINYBLOB` 은 `type does not exist`(엔진 임시 도메인), Linux tds_fdw 의 DATETIME 문자열 형식(FreeTDS locales.conf).
  - 사용자 결정(2026-12-04): **모든 OS 에서 Rust 커넥터** — 엔진이 MySQL·SQL Server 에 og_mysql_fdw·og_sqlserver_fdw 를 늘 씀(MindsDB 엔드포인트만 mysql_fdw 우선).
    그 대신 잃던 조인 넘김을 og_connectors 에 이식(`fdw/og_connectors/src/pushdown.rs`, databricks_fdw 것을 방언별 일반화, 끄기 `og_connectors.pushdown`).
    넘김 켬/끔 결과 대조 24건 모두 같음. 실측은 DEVELOPMENT.ko.md 「og_connectors」. C 커넥터(mysql_fdw·tds_fdw)는 기존 데이터소스용으로 계속 빌드·탑재.
  - 시험: `bash scripts/test-connectors.sh`(컨테이너 `lite-conn-*`, 임시 PG :27499). Snowflake·BigQuery 는 **실계정 미검증**(모의 서버·에뮬레이터) — 사용자가 계정을 나중에 줌.
    **Windows·macOS 빌드는 이 PC 에서 돌려 보지 않았다**(Windows 는 CI, `fdw/` 가 git 에 들어가야 함).
  - 반영: `runtime/pg` 의 ontological.so(이전 `.cache/backup-connectors-20261204/`), og_connectors.so(19.3 MB), databricks_fdw.so(같은 소스 재빌드, 5.3→4.2 MB — `cargo pgrx package` 의 --no-gc-sections 모듈 대신 일반 빌드 모듈을 씀), oracle_fdw·tds_fdw·lib/oracle·share/freetds. 커밋 안 함.
- **채팅에 응답·도구 소요시간 표시 (2026-12-02)**: 답마다 「응답 소요 N초」(질문 보낸 때 → 답 끝), 도구 카드마다 실행 소요시간
  (실행 중이면 경과 시간). 토큰 사용량 줄에 함께 나온다(토큰이 없는 에이전트도 시간은 나옴). 메시지에 `startedAt`·`elapsedMs`,
  도구 단계에 `startedAt`·`endedAt` 로 저장돼 새로 고쳐도 남는다. 시각은 서버가 SSE 이벤트마다 넣는 `at`(ms)으로 잰다 — 버퍼를 다시
  받아도(다른 화면에서 돌아옴) 실제 시간이 남는다. 패치 `patches/studio-frontend/0022-chat-shows-reply-and-tool-durations.patch`,
  `patches/studio-backend/0016-sse-events-carry-server-time.patch`. 이전 답(이 패치 전)에는 시간이 없다.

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
8. **배포 준비**: 서명·공증(Apple Developer ID · Windows 코드 서명) 없음. 설치 파일 세 개(arm64·Intel DMG, Windows NSIS)는 모두 CI 가 만든다(아래 「0.1.4 릴리스」).
9. **크기 줄이기**: 대부분이 Electron 233 MB · Python 201 MB · kinetic 의존성 101 MB 다(앱 619 MB, zip 199 MB).
10. **디자인 잔여**: 「품질 검수」 등 일부 화면 안쪽의 안내용 이모지는 그대로다(보드는 5차에서 테마를 따른다). 로고는 무채색(검정 박스 + 파낸 마크)이고 강조색은 포털의 청록이다. 트레이에 남겨 창 없이 백그라운드로 돌릴지(지금은 창을 닫으면 종료)도 정하지 않았다.
11. **이 PC 정리(선택)**: `.cache` 2.3 GB, `node_modules` 564 MB, `dist` 650 MB, `runtime` 280 MB.
12. **버전 관리**: `uengine-oss/ontological-studio`(비공개, main). `sources/` 스냅숏은 원천이 바뀔 때 `scripts/snapshot-sources.sh` 로 다시 만든다.

## 6. 하지 말 것
- 원본 저장소(`ontological-fabric`, `ontologic/ontology-studio`, `ontological-db`)를 직접 고치거나 커밋하지 않는다. 바꿀 것은 `patches/`·`overlay/` 나 이 프로젝트에서 한다.
- Studio 가 Ontological 내부 SQL(`og_catalog` 등)을 직접 부르게 만들지 않는다(계층 규칙). 브리지도 패브릭 **문장**만 보낸다.
- 브리지에 임의 SQL/Cypher 실행 경로를 열지 않는다. 새 쓰기 기능은 "구조화된 요청 → 문장 하나 + dry-run" 모양으로 더한다.
  - 예외(사용자 결정, 2026-12-04, 개선안 P2): 위 SQL 기능이 켜져 있고 SQL 의 테이블이 모두 한 Databricks 서버에 있으면, Studio 가 범위 검사 후 Databricks SQL 로 변환한 **읽기 전용 SELECT 한 문장**을 `databricks_fdw_remote_query` 로 원천에 보낸다(`fabric-sql.js` `remote()`, 함수 실행 권한은 `og_fabric_sql` 에만, 호출자 SQL 에 함수 이름이 있으면 거부). 실패하면 기존 외부 테이블 경로로 실행. 끄기: Studio 환경 `DATASOURCE_REMOTE_SQL=false`.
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
