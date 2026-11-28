# 원천 암호 보관 (fabric-secrets)

## Purpose

데이터 패브릭이 바깥 업무 DB 에 접속할 때 쓰는 암호를 데이터베이스 안에 두지 않는다. 데이터소스는 암호 대신 **참조**
(`keychain:ds/erp`, `vault:secret/ontological/erp#password`)를 가지고, 원천 커넥터는 앱이 실행 중에만 쓰는 파일에서
암호를 읽는다. 암호 자체는 OS 키체인(macOS 키체인 · Windows DPAPI)이나 고객의 Vault·OpenBao 에 있다.
NVIDIA Auto Ontology 는 Vault 를 켜지 않으면 원천 접속 정보를 DB 에 평문으로 두고, Vault 를 읽지 못하면 그 연결이
조용히 사라진다. 이 스펙은 기본이 참조이고, 읽지 못하면 오류로 드러나게 한다.

### Requirement: 데이터소스는 암호 대신 참조를 가진다

데이터소스를 만들 때 앱은 암호를 OS 키체인에 암호화해 넣고 생성 문장에는 참조만 담아 보내야 한다(SHALL).
사용자 매핑·카탈로그·감사 기록·PostgreSQL 로그에는 암호가 남지 않아야 한다(SHALL). 화면이 미리 보여 주는 문장에도
참조가 보이고 암호는 보이지 않아야 한다(SHALL).

#### Scenario: 새 원천을 연결한다
- **WHEN** 사용자가 데이터소스 탭에서 ERP 원천(PostgreSQL)을 사용자·암호와 함께 연결한다
- **THEN** 실행될 문장은 `credentials: 'keychain:ds/erp2'` 를 담고 암호를 담지 않는다
- **AND** 연결된 데이터소스에는 「키체인 보관」 배지가 붙는다
- **AND** 그 원천의 테이블을 가상 노드로 노출해 읽을 수 있다

#### Scenario: 데이터베이스 어디에도 암호가 없다
- **WHEN** 예제 데이터소스 셋(erp · wms · crm)이 준비된 앱에서 사용자 매핑을 조회한다
- **THEN** `password=` 를 가진 사용자 매핑은 0개다
- **AND** 앱 데이터 폴더의 보관 파일에는 암호문만 있고 평문 암호가 없다
- **AND** PostgreSQL 로그에 암호 문자열이 나타나지 않는다

### Requirement: 키체인을 쓸 수 있으면 암호를 직접 넣은 데이터소스는 엔진이 거절한다

앱이 데이터소스를 만드는 길은 모두 참조를 보낸다 — 데이터소스 탭(패브릭 브리지의 `CREATE DATASOURCE`·`ALTER DATASOURCE … SET CREDENTIALS`), 첫 실행의
예제 시드(`fabric.cypher`), 예전 평문 데이터소스를 옮기는 시작 단계. Studio 백엔드의 데이터소스 API 는 읽기만 하고 `studio.env` 는 데이터소스를
만들지 않는다. 그러므로 앱은 보관자가 암호화할 수 있으면(macOS 키체인 · Windows DPAPI) PostgreSQL 을 `-c ontological.fabric_inline_passwords=refuse`
로 띄워야 한다(SHALL, `src/main/postgres.js` `inlinePasswordsFor`·`serverSettings`, 엔진 패치 0014). 그러면 다른 데서 온 `password:` — 포털의 Cypher 창,
Bolt 클라이언트 — 는 아무것도 만들거나 바꾸지 않고 SQLSTATE 42501(Bolt `Neo.ClientError.Security.Forbidden`)로 거절되고, 참조를 넘기라는 말을
받아야 한다(SHALL). 빈 암호와 참조는 거절하지 않는다. 이 설정은 슈퍼유저만 바꿀 수 있다(`PGC_SUSET`). 이미 평문으로 있는 데이터소스는 그대로 읽히고
시작 단계가 옮긴다. 보관자가 암호화할 수 없는 PC 에서만 `allow`(예전처럼 평문 저장, 경고)이고, 시작 로그가 그렇다고 말한다. 화면 `GET /fabric/credentials`
의 `inline_passwords` 가 이번 실행의 값이다. 브리지가 그런데도 평문으로 보내야 하는 경우(실행 중 키체인을 잃음)는 엔진에 보내지 않고 403 과 이유를 낸다.

#### Scenario: Bolt 로 암호를 직접 넣는다
- **GIVEN** 키체인이 있는 PC 에서 띄운 앱(`SHOW ontological.fabric_inline_passwords` 가 `refuse`)
- **WHEN** Bolt 로 `CREATE DATASOURCE inlinepw … PARAMETERS = {…, user: 'fabric_ro', password: $pw}` 를 보낸다
- **THEN** `Neo.ClientError.Security.Forbidden` 와 「a password given inline is refused here …」로 거절되고, 데이터소스·외부 서버가 생기지 않으며
- **AND** SQL 로 같은 문장(`og_fabric`)을 부르면 SQLSTATE 42501 이고, PostgreSQL 로그에 그 암호가 없다

#### Scenario: 암호를 직접 넣어 암호를 바꾼다
- **WHEN** 키체인 참조로 만든 erp2 에 Bolt 로 `ALTER DATASOURCE erp2 SET CREDENTIALS = {user: …, password: $pw}` 를 보낸다
- **THEN** 같은 코드로 거절되고, erp2 는 `keychain:ds/erp2` 로 그대로 읽힌다

### Requirement: 원천 암호가 바뀌면 가상 노드를 지우지 않고 암호만 바꾼다

「암호 바꾸기」는 서버와 외부 테이블을 그대로 두고 로그인 정보만 바꿔야 한다(SHALL). 그 데이터소스 위의 가상 노드와
가상 관계는 그대로 남아 다시 읽혀야 한다(SHALL).

#### Scenario: 원천 관리자가 암호를 바꾼다
- **GIVEN** 가상 노드 `Erp2Supplier` 가 데이터소스 erp2 를 읽고 있다
- **WHEN** 원천에서 erp2 계정의 암호가 바뀌고 기존 연결이 끊긴다
- **THEN** 다음 질의는 원천 인증 실패로 오류가 난다
- **WHEN** 사용자가 「암호 바꾸기」에 새 암호를 넣는다
- **THEN** `ALTER DATASOURCE erp2 SET CREDENTIALS = {…, credentials: 'keychain:ds/erp2'}` 가 실행되고
- **AND** 같은 가상 노드가 다시 같은 행 수를 읽는다

### Requirement: 커넥터가 읽는 파일은 실행 중에만 있다

앱은 시작할 때 키체인이나 Vault 에서 암호를 꺼내 커넥터 파일(소유자만 읽기, 0600)을 쓰고, 끝날 때 지워야 한다(SHALL).
참조를 읽지 못한 데이터소스에는 파일을 남기지 않고, 그 데이터소스는 오류를 내야 한다(SHALL). 다른 데이터소스는
영향받지 않아야 한다(SHALL).

#### Scenario: 껐다 켠다
- **WHEN** 앱을 끈다
- **THEN** 커넥터 파일 폴더가 사라진다
- **WHEN** 다시 켠다
- **THEN** 키체인에서 다시 펼친 파일로 모든 데이터소스가 다시 읽힌다

#### Scenario: 키체인 항목을 잃었다
- **GIVEN** erp2 의 키체인 항목이 없어졌다
- **WHEN** 앱을 켠다
- **THEN** 보관 상태에 erp2 가 실패로 표시되고 erp2 의 파일은 없다
- **AND** erp2 를 읽는 질의는 오류를 내고, erp 를 읽는 질의는 그대로 된다

### Requirement: 예전 방식의 평문 암호는 시작할 때 옮긴다

참조가 생기기 전에 만든 데이터소스(암호가 사용자 매핑에 있는 것)는 앱이 시작할 때 키체인으로 옮기고, 사용자 매핑
테이블을 다시 써서 옛 행이 남지 않게 해야 한다(SHALL). 앱 자신의 비밀값 파일(`secrets.json`)도 키체인으로 옮기고
평문 파일을 지워야 한다(SHALL).

#### Scenario: 평문 데이터소스가 있는 채로 켠다
- **GIVEN** 데이터소스 legacy 가 사용자 매핑에 암호를 가진 채(「DB 평문」 배지) 있다 — 예전 판이 만든 것(시험은 거절 설정을 그 세션에서만 `allow` 로 둔
  슈퍼유저 세션에서 만든다)
- **WHEN** 앱을 다시 켠다
- **THEN** legacy 의 자격 증명은 `keychain:ds/legacy` 가 되고
- **AND** `password=` 를 가진 사용자 매핑은 0개다

### Requirement: Vault·OpenBao 에 있는 암호를 참조할 수 있다

studio.env 에 Vault 주소와 AppRole(또는 토큰)이 있으면 데이터소스는 `vault:<마운트>/<경로>#<필드>` 를 참조로 가질 수
있어야 한다(SHALL). Vault 의 값은 앱의 보관 파일에 복사하지 않아야 한다(SHALL). 로그인에 실패하거나 경로·필드가 없으면
오류로 알려야 한다(SHALL).

#### Scenario: Vault 경로로 연결한다
- **GIVEN** OpenBao 개발 서버의 `secret/ontological/erp` 에 password 가 있고, 앱에 읽기만 허용된 AppRole 이 있다
- **WHEN** 데이터소스를 `vault:secret/ontological/erp#password` 로 연결한다
- **THEN** 커넥터 파일에 그 암호가 쓰이고, 앱의 보관 파일은 만들어지지 않는다
- **AND** 틀린 secret_id 로는 「Vault 로그인 실패」가 난다
