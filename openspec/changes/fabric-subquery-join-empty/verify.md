# 검증 — fabric-subquery-join-empty (2026-12-13 07:13 · 단계 A+B)

## 요약
proposal · 스펙 델타 · design · tasks를 읽었습니다. 구현된 패치(`fdw/vendor/supabase-wrappers-0.2.4.patch`의 `src/scan.rs`), 점검 스크립트 두 개, 문서 12절도 맞춰 보았습니다. 원인, 고친 곳, 회귀 시험, 문서가 서로 맞습니다. 걸리는 원칙 위반은 없습니다. SQL Server와 원천 간 단언을 아직 돌리지 못했습니다(tasks 3.2.1 미완). MongoDB · InfluxDB · databricks_fdw도 따로 확인하지 않았습니다. 이 두 가지는 주의할 점으로 남깁니다.

## A. 요구사항
| # | 항목 | 근거(파일 · 요구) | 판정 | 조치 제안 |
|---|---|---|---|---|
| A1 | proposal 「What Changes」와 스펙 델타의 원인 · 수정 · 회귀 시험 · 문서가 같은 말을 함 | proposal.md 24–32행 ↔ spec.md 「하위 쿼리 값과 비교하는 원천 조건은 그 값을 계산한 뒤 원천에 보낸다」 | ✅ | — |
| A1 | 「결과는 파생 테이블 조인과 같다」(SHALL)와 「푸시다운 유지」(SHALL)가 부딪치지 않음. 같은 요구의 시나리오 「조건은 원천에서 거른다」(716행, `Rows Removed by Filter` 없음)가 둘 다 맞음을 보임 | spec.md 3–8, 29–32행 | ✅ | — |
| A2 | 실패 흐름(원천 질의 시작 실패 → 오류, 세션 유지), 빈 상태(NULL 하위 쿼리, `LIMIT 0`), 같은 일을 다시 할 때(중첩 반복 · ReScan)가 시나리오로 있음 | spec.md 「첫 행에서 원천 질의를 시작하지 못하면 오류로 끝난다」 · 「예전부터 맞던 모양은 그대로」 | ✅ | — |
| A2 | 시나리오 행 수(713 · 716 · 445 …)는 실습 원천 `org-quota-lab` 에서만 재현됨. 스펙도 이 점을 밝히고, 원천 없이 도는 회귀는 SQLite 점검에 맡긴다고 적음 | spec.md 51행 | ⚠️ | 원천 데이터가 바뀌면 숫자도 바뀝니다. 「파생 테이블 모양과 같다」를 판정 기준으로 두고, 숫자는 증빙으로만 읽히게 하면 좋습니다 |
| A3 | 아직 돌려 보지 못한 원천이 있음. SQL Server · 원천 간 단언은 tasks 3.2.1 미완, MongoDB · InfluxDB · databricks_fdw는 스펙에 「따로 확인하지 않았다」고 밝힘 | tasks.md 19행, spec.md 9–10행, design.md 137–139행 | ⚠️ | 병합 전이나 CI(Linux)에서 `test-connectors.sh` 전체를 돌린 결과를 record.md에 남기기 |
| A3 | 새 설정 `CHECK_PG_PORT`(기본 27599)는 점검 스크립트 전용이라 앱의 환경 변수가 아님. 스크립트 머리말(`scripts/check-connectors-load.sh:10`)과 문서 12절 「확인」에 기본값과 함께 적혀 있음 | spec.md 「점검 포트를 바꿀 수 있다」 | ✅ | — |
| A3 | 권한 · 여러 사용자 · 개인정보: 실행기 안의 시점 문제라 해당 없음. 공개 저장소에 둘 것: change 폴더에서 이메일 · 비밀값을 Grep 했고 나온 것 없음 | design.md 「여러 사용자 · 여러 대」 | ✅ | — |
| A3 | 이미 배포된 0.1.4에서 피하는 법을 문서로 남김 | docs/fabric-troubleshooting.ko.md 188–189행 | ✅ | — |
| A3 | proposal은 「다음 릴리스 노트에 이 수정을 적는다」고 하지만 tasks에 그 항목이 없음 | proposal.md 50행, tasks.md | ⚠️ | tasks에 릴리스 노트 항목을 더하기 |
| A4 | 기존 스펙이 0개(`openspec/specs/*/spec.md` 없음)라 충돌 · 중복 없음. 델타는 모두 ADDED | spec.md 1행 | ✅ | — |
| A5 | 열린 다른 change가 없음(`openspec/changes/` 에는 이 change만 있음) | Glob 결과 | ✅ | — |

## B. 설계
| # | 항목 | 근거(파일 · 모듈) | 판정 | 조치 제안 |
|---|---|---|---|---|
| B1 | 이미 관리하던 틀 패치 파일에 더했음. 커넥터 셋(`sql.rs` · `mongo.rs` · `influx.rs`)마다 따로 고치는 길은 고르지 않았음 | `fdw/vendor/supabase-wrappers-0.2.4.patch` 94–111, 193–212행; design.md 「고르지 않은 안」 | ✅ | — |
| B1 | 회귀 시험은 기존 두 점검에 더했음. `fabric-engines.sql`은 기존 단언 꼴 `1 / (count(*) = n)::int` 를 그대로 씀. 새 빌드 단계는 없음 | `scripts/check-connectors-load.sh:38-57`, `scripts/connectors/fabric-engines.sql:70-95` | ✅ | — |
| B2 | 시작 전 ReScan은 바로 돌아가고, 시작하지 않은 스캔이면 `end_scan` 을 부르지 않음. 시작에 실패하면 상태를 버림. 기존 지문 · ReScan 계약은 그대로 | 패치 250–253, 262–263, 205–211행 | ✅ | — |
| B2 | `PARAM_EXTERN`(`$1`)은 예전처럼 `BeginForeignScan` 에서 시작함. 집계 푸시다운은 기존 `upper.rs` 규칙대로 하지 않음 | design.md 「결정」 69–71행; 패치 97–98행 | ✅ | — |
| B3 | design 형식: sequenceDiagram · classDiagram · 「배포 구성은 바뀌지 않는다」 · 「여러 사용자 · 여러 대」 절이 모두 있음. `openspec/config.yaml` · `schemas/` 는 저장소에 없어 그 규칙과는 맞춰 보지 못함 | design.md 33–55, 73–103, 126–133행 | ✅ | — |
| B3 | 뜻을 정규식 · 낱말로 읽는 코드가 없음. 브리지에서 문장을 다시 쓰는 길은 정규식 금지 규칙을 들어 버렸음. 바뀐 것은 구조 판정(`ParamKind::PARAM_EXEC`)뿐 | design.md 114행; 패치 94–100행 | ✅ | — |
| B4 | 요구와 설계가 맞음. 스캔 시작 시점, 푸시다운 유지, 시작 실패 시 오류, 점검 FAIL/ok/건너뛰기, 문서 12절이 모두 설계와 구현에 있음. 설계가 요구 밖의 일을 하지는 않음 | spec.md 세 요구 ↔ design.md 「결정」 · 「재사용한 것」; 문서 169–191행 | ✅ | — |

## 고칠 것
없음

## 사람에게 물을 것
없음

판정: 통과

<!-- spec-check · 2026-12-13 07:13 · 단계 all · 모델 opus · 51초 · docs=6ed37e8263b1ea15 · 이 파일은 spec-check.py 가 씀 — 손으로 판정을 바꾸지 않는다 -->
