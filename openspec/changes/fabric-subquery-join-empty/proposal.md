# 여러 원천 조인의 = (SELECT MAX) 하위 쿼리가 빈 결과

## 요청

> (튜토리얼 예행 중 발견) 구축 에이전트 보고 — 여러 원천(Oracle · PostgreSQL · MySQL 외부 테이블)을 잇는 데이터 패브릭 SQL(FABRIC_BRIDGE_SQL=true)에서 조인 조건에 `= (SELECT MAX(...))` 하위 쿼리를 쓰면 결과가 오류 없이 비어 버린다. 파생 테이블 조인으로 바꾸면 된다(에이전트가 스스로 우회). 재현 확인이 필요하다(튜토리얼 이슈 I-15).
> 
> 사용자 결정(2026-12-13): 튜토리얼 녹화와 병행해 결함 수정 change 로 따로 고친다(결함 수정 change 병행).

- 받은 때: 2026-12-13 06:39 · 받은 곳: 채팅
- 유형: 결함 수정

## 해석한 의도

데이터 패브릭 SQL(FABRIC_BRIDGE_SQL=true)로 여러 원천의 외부 테이블을 잇는 질의에서, 조인 조건에 `= (SELECT MAX(...))` 하위 쿼리를 쓰면 오류 없이 빈 결과가 나온다는 구축 에이전트 보고가 있다. 오류 없이 틀린(빈) 답이 나오는 것은 사용자가 알아챌 수 없어 위험하다. 먼저 최소 사례로 재현하고, 원인이 어디(브리지 · FDW 푸시다운 · Ontological 엔진 패치)인지 밝혀, 우리 코드면 고치고 제3자 FDW 면 근본 원인과 안전한 우회 · 방어를 남긴다.

## Why

질의 결과가 틀려도 에러가 없으면 구축 에이전트 · 사람 모두 「데이터가 없다」고 잘못 결론 내린다. 튜토리얼 실습 원천(Oracle · PostgreSQL · MySQL)에서 학습자도 겪을 수 있다(튜토리얼 이슈 I-15).

## What Changes

(구현 뒤 실제에 맞춤 — 2026-12-13)

- **재현**: 실습 원천으로 최소 사례를 만들었다. MySQL(og_connectors 의 `og_mysql_fdw`) 외부 테이블 쪽 조건이 상관 없는 스칼라 하위 쿼리 값과 비교되면
  (`=`·`<`·`<=`, 날짜 · 숫자) 오류 없이 0행이다. Oracle(oracle_fdw) · PostgreSQL(postgres_fdw) 쪽 조건, 상관 하위 쿼리, 브리지의 문장 정규화는 원인이 아니다.
- **원인**: og_connectors 가 올라탄 supabase-wrappers 0.2.4 가 `BeginForeignScan` 에서 실행 파라미터를 평가하고 바로 원천 질의를 보낸다 — 그때는
  InitPlan 이 아직 초기화되지 않아 파라미터 자리의 0(날짜면 2000-01-01)이 원천으로 간다.
- **수정**: 이 저장소가 이미 관리하는 틀 패치 `fdw/vendor/supabase-wrappers-0.2.4.patch` 에 「실행 파라미터 조건이 있는 스캔은 첫 행에서 시작」을 더했다
  (조건 푸시다운은 그대로). og_connectors 의 모든 원천(MySQL · SQL Server · SQLite · MongoDB · InfluxDB …)과 databricks_fdw 가 함께 고쳐진다.
- **회귀 시험**: `scripts/check-connectors-load.sh`(CI 가 패키지마다 돌림)에 서버 없이 SQLite 로 이 모양을 확인하는 단계, `scripts/connectors/fabric-engines.sql`
  에 SQLite · MySQL · SQL Server · 원천 간 조인 확인.
- **문서**: `docs/fabric-troubleshooting.ko.md` 12절(증상 · 원인 · 조치 · 0.1.4 에서 피하는 법).

## 범위 밖

- 제3자 FDW(postgres_fdw · oracle_fdw · C 판 mysql_fdw) 원본 수정 — 이번 원인은 그쪽이 아니다. supabase-wrappers 는 og_connectors(이 저장소의 커넥터)의
  바탕 틀로, 이 저장소가 이미 `fdw/vendor/supabase-wrappers-0.2.4.patch` 로 고쳐 쓰고 있어 같은 패치 파일에 더했다(상류 판 올리기는 하지 않음).
- 파생 테이블 조인처럼 이미 되는 모양의 성능 개선.
- 이미 배포된 0.1.4 설치본 — 고친 커넥터는 다음 패키지부터 들어간다. 그 전에는 문서의 우회(파생 테이블 조인)를 쓴다. 튜토리얼 본문 수정은 이 change 밖.

## 확인할 것

- 원천 간 조인이 아니라 한 원천 안에서도 나는지, 어느 엔진에서 나는지.
- 우회가 다른 질의(푸시다운으로 빨라지던 것)의 성능을 크게 해치지 않는지.
  - 확인함: 한 원천 안에서도 난다(MySQL). Oracle · PostgreSQL 은 나지 않는다. 고친 뒤에도 조건은 원천으로 가며(EXPLAIN — 원천이 716행만 돌려줌),
    상관 하위 쿼리의 결과는 전후 같다(726).

위임 판단: 원인이 제3자 FDW 일 때의 방어 방식(설정 · 브리지 · 안내 중 무엇)은 안전성 · 성능을 보고 구현자가 정한다.
→ (구현 뒤) 해당 없음 — 원인이 이 저장소가 패치로 관리하는 og_connectors 의 틀(supabase-wrappers)이라 그 패치에서 고쳤다. 이미 설치된 0.1.4 는 문서의 우회를 쓰고,
다음 릴리스 노트에 이 수정을 적는다.
