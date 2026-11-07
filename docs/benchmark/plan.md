# NVIDIA Auto Ontology 벤치마킹 — 원천 암호 보관 · 관계 제안 · 답변 가능 판정

2026-11-06 시작. 사용자 지시: Auto Ontology의 강점을 Ontological DB·Studio로 가져오고, 레거시 모더나이저의 조인 탐지도 고쳐 다시 살리며,
두 제품을 실제로 써 보며 기능별로 비교하는 벤치마킹 영상을 만들어 홈페이지의 Ontological DB·Studio 페이지에 올린다.
비교 근거는 `~/Downloads/NVIDIA Auto Ontology 비교 분석 (Ontological DB·Studio).pdf` 와 NVIDIA 소스(`NVIDIA/auto-ontology` @2a24f5d) 대조.

## 1. 대조표

| 개념 | NVIDIA | 우리 (이미 있음) | 이번에 할 것 |
|---|---|---|---|
| 원천 자격 증명 보관 | Vault(KV v1, AppRole)이면 PG 에 없음, 아니면 평문 JSON | `og_create_datasource` 가 `CREATE USER MAPPING … password` 평문(pg_user_mapping·WAL), 카탈로그는 `password` 키만 제거, 생성 문장을 리터럴 SQL 로 SPI 실행, tds_fdw DEBUG3 가 암호 출력, `secrets.json` 평문 | 참조 저장 + PG 밖 펼침(passfile·mysql_default_file·password_file) + OS 키체인 + Vault/OpenBao(KV v2) + 암호 바꾸기 문장 + 기존 암호 이전 |
| 원천 프로파일 | 표당 1000행, is_unique·상위 5·날짜 형식 | `SHOW COLUMNS`(타입·NULL·KEY)만 | `SHOW COLUMN STATS FROM ds.table` (행·NULL 비율·고유 수·유일·상위 값·표본) |
| 키 없는 조인 추론 | LLM FK 표시 + 임베딩 top3+3 + LLM 선택, 대상 유일 필수, 접합 테이블 | 레거시 모더나이저 `robo-data-catalog` 의 이름 ≥0.95 + 25개 일치율 ≥0.8 — **호출부 없음**, 대상 유일성 없음, 대체 경로 방향 반대 | 공통 알고리즘 `relinfer`(결정적 핵심 + 선택적 LLM): 대상 유일 필수, 자식→부모 일치율 ≥0.8, 적은 종류 값 거름, 접합 테이블, 근거 기록. 엔진 `SHOW VALUE OVERLAP`. 데이터소스 탭 「관계 제안」, 레거시 모더나이저 재연결 |
| 답변 가능 판정 | `check_answerable`: LLM 개체 추출 → 벡터 → coverage 0~1 | 스킬 프롬프트("답 못 하면 이유")와 `resolve_entity` 판정뿐 | MCP `ontology_check_answerable`: 상태 5가지, 골든 퀘스천 일치, 관계 경로, 미발행 안내. 서버는 LLM 호출 없음 |
| 실행·문서·여러 DB·앱 | 없음 | 있음 | 벤치마킹 영상에서 보여 줌 |

## 2. 시나리오 (시험 = 녹화 = 스펙 = 튜토리얼)

**S1 원천 암호 보관** (`fabric-secrets`)
1. 데이터소스 탭에서 ERP 원천(PostgreSQL)을 연결한다. 암호는 OS 키체인에 들어가고 DB 에는 참조(`keychain:erp`)만 남는다.
2. `SHOW DATASOURCES` 의 자격 증명 칸이 `keychain` 이다. 사용자 매핑에는 암호가 없다(점검 화면 「암호 저장 위치」).
3. 원천 쪽 암호를 바꾸고 「암호 바꾸기」로 새 암호를 넣는다. 가상 노드를 지우지 않고 그대로 읽힌다.
4. 앱을 끄면 펼친 파일이 사라지고, 다시 켜면 키체인에서 다시 펼쳐 읽힌다.
5. (서버판) OpenBao/Vault 에 넣은 암호(`vault:kv/ontological/erp`)로 같은 원천이 열린다. 읽지 못하면 "자격 증명을 읽을 수 없음"으로 멈춘다.

**S2 관계 제안** (`relationship-suggest`)
1. 키가 선언되지 않은 원천(예제 ERP·WMS·CRM, postgres_fdw 는 FK 를 들여오지 않음)에서 「관계 제안」을 누른다.
2. 후보 표: 자식 → 부모, 근거(표본 일치 25/25, 부모 유일, 이름 일치), 신뢰도. 거른 후보와 이유(예: `status` ↔ `status` 는 적은 종류 값).
3. 후보를 승인하면 가상 관계가 생기고(dry-run 으로 실제 문장 표시), 그 관계로 Cypher 가 바로 된다.

**S3 답변 가능 판정** (`answerability`)
1. 질의 탭에서 "지난 분기 광고비는?" → 불가(광고 개념 없음, 가장 가까운 후보 표시)로 끝나고 지어내지 않는다.
2. "3일 넘게 늦어진 입고 선적은 어느 협력사 건이야?" → 답변 가능(골든 퀘스천 일치, 경로 Shipment→PurchaseOrder→Supplier) → 답.
3. 발행하지 않은 온톨로지에 물으면 "먼저 발행하세요".

**S4 레거시 모더나이저 FK 추론** (`robo-data-catalog`)
1. `/schema/enrich-metadata` 에 `infer_fk: true` → 이름이 다른 FK(`customer_no → customer.id` 같은)까지 근거와 함께 `FK_TO_TABLE` 로 저장, 오탐(id↔id, 상태 값) 없음.

**S5 벤치마킹 영상** (`benchmark-auto-ontology`)
같은 예제 업무 DB(ERP·WMS·CRM)를 Auto Ontology 와 Ontological Studio 에 각각 연결해, 설치 → 온톨로지 생성 → 관계 → 질문·답변 가능 판정 → 근거 →
(우리만) 여러 DB 조인·문서 구축·액션·앱 → 자격 증명 보관 순으로 나란히 보여 준다.

## 3. 단계

| 단계 | 내용 | 저장소 |
|---|---|---|
| P1 | 암호 노출 즉시 수정: 생성 문장을 매개변수로, 비밀 키 이름 가리기 확대, tds_fdw 암호 로그 제거 | desktop `patches/ontological/0005`, `patches/fdw/` |
| P2 | 원천 암호 보관: 엔진 `secret` 참조·`ontological.fabric_credentials_dir`·`ALTER DATASOURCE … SET CREDENTIALS`·`SHOW DATASOURCES` 자격 증명 칸, fdw `password_file`(tds·oracle), 앱 키체인·펼침기·이전, `secrets.json` 암호화, Vault/OpenBao 제공자 | desktop |
| P3 | 관계 제안: 엔진 `SHOW COLUMN STATS`·`SHOW VALUE OVERLAP`, `relinfer` 공통 모듈, 데이터소스 탭 화면 | desktop |
| P3b | 레거시 모더나이저 재연결 | `ontologic/robo-data-catalog` `feat/fk-inference-v2` |
| P4 | 답변 가능 판정 MCP 도구·스킬 | desktop `patches/studio-backend/`, skills 패치 |
| P5 | 영상(기능 3편 + 벤치마킹 1편), 튜토리얼 장, 제품 페이지(Ontological DB·Studio, 영문) | demo/, 사이트 |

## 4. 결정 (사용자: "나머지도 니 뜻대로")

- 원본 저장소(ontological-fabric, ontology-studio)는 고치지 않고 이 저장소의 `patches/`·`overlay/` 로 넣는다(HANDOVER 규칙). 레거시 모더나이저는 별도 제품이라 자기 저장소 기능 브랜치.
- 데스크톱 보관소는 Electron safeStorage(macOS 키체인·Windows DPAPI). Vault 서버를 앱에 넣지 않는다(무겁고, Vault 본체는 BUSL-1.1). 서버판은 Vault API(KV v2, AppRole)로 고객 Vault/OpenBao 에 붙고, 시험은 OpenBao dev 컨테이너로 한다.
- 펼침 파일: `<userData>/run/creds/`(0700), 파일 0600, 앱 종료 때 지움. PostgreSQL 은 `passfile`, MySQL 은 `mysql_default_file`, SQL Server·Oracle 은 우리가 빌드하는 fdw 에 `password_file` 패치.
- 인라인 `password` 는 하위 호환으로 받되 자격 증명 칸에 `inline` 으로 드러내고, 앱은 시작할 때 키체인으로 옮긴다.
- 읽지 못하면 조용히 넘어가지 않는다(NVIDIA 는 연결이 사라짐) — "자격 증명을 읽을 수 없음".
- 관계 추론은 LLM 없이도 돈다(NVIDIA 는 임베딩 키가 없으면 건너뜀). LLM(cliagents 한 턴)은 이름이 다른 FK 후보를 고를 때만 쓴다.
- 답변 가능 판정은 NVIDIA 의 coverage 수치 대신 상태 5가지(answerable · partially_answerable · not_yet_answerable · needs_clarification · not_published)를 쓴다 — 구축 때 골든 퀘스천 상태 이름과 같게.
- 벤치마킹은 NVIDIA 기본 모델(Nemotron NIM)로 돌린다. 임베딩 차원이 2048 로 고정이라 OpenAI 키로 바꾸면 기본 구성이 아니게 된다 — NVIDIA API 키(`nvapi-`)는 사용자 계정이 필요하다.

## 5. 2차 — NVIDIA 코드를 읽고 모자란 곳 메우기 (2026-11-07)

사용자 지시: "nvidia 코드를 읽어서 우리가 부족한 부분을 참고하여 보완". `NVIDIA/auto-ontology` @2a24f5d 를 읽고(실행·복사 없음,
Apache-2.0 출처는 코드 주석에) 우리에게 없던 것을 Studio 패치 0006 과 앱으로 넣었다.

| NVIDIA 에 있던 것 | 우리가 넣은 것 | 어디 |
|---|---|---|
| 용어집 동의어 | 클래스·속성·관계·behavior 동의어(한·영), 판정 `signal: synonym`, 발행 뒤에만 반영 | 0006, 도구 `glossary_set` · REST `/api/schemas/{id}/glossary` |
| 인증(배지) | 인증 + **강제**(`certified_only` 인자·환경변수) | 0006, 도구 `glossary_certify` · REST `/certification` |
| `db_probe/literal_check.py` | 같은 값 → 대소문자 → 가까운 값(값 20개 이하) + **모델이 적어 둔 값**(`documented`) + **오타 이름 되묻기**(골든 퀘스천 속 이름) | 0006 `answerability.py` |
| 검증된 계산식(SQL) | **Cypher behavior**(그래프 경로를 따라가는 계산) + MCP `ontology_run_behavior` | 0006 `cypher_behavior.py` |
| Apache Ossie YAML | 파일 메뉴 내보내기·가져오기(Ossie 와 NVIDIA 고유 YAML), 우리 개념은 `x-ontological` 확장 | `src/main/interchange.js`, `resources/interchange/ossie.py` |
| 공개 평가(BIRD·BEAVER) | 한국어 답변 가능 판정 평가 세트 37문항 | `docs/benchmark/eval/` |
| 커넥터 10종(DW 포함) | **안 함** — 외부 FDW 빌드가 이 환경의 실행 정책에 막힘 | — |
| 여러 사용자 SSO·RBAC | **안 함** — 데스크톱 단일 사용자 제품 범위 밖 | — |

**S6 따라잡기** (`e2e-parity.js`, 10/10): 동의어 「공급사」로 답변 가능 → `certified_only` 면 인증 안 된 「안전재고」는 안 덮임 →
NORMAL(저장된 값)·URGENT(적어 둔 값)·URGNET(되묻기, URGENT 제안) → 골든 퀘스천이 인증된 Cypher behavior 를 가리키고 실행하면
SHP-03·SHP-02 → 파일 메뉴로 예제 내보내기(Ossie) → NVIDIA 고유 YAML 가져오기(새 스키마 retail).

**평가 세트** (37문항, 기대 판정은 데이터를 보고 사람이 정함 — 우리가 만든 세트라 우리 쪽에 유리할 수 있다):

| | 0006 전 | 0006 후 |
|---|---|---|
| 개념어를 줄 때 | 31/37 (83.8%) — 동의어 0/4, 되묻기 0/2 | 37/37 (100%) |
| 질문만 줄 때 | 28/37 (75.7%) | 32/37 (86.5%) — 남은 5개는 질문에서 명사구를 뽑는 대체 규칙("수는"·"이번 주인"·"들어온"·"S-KR-01") |
