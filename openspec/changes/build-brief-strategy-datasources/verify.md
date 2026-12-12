# 검증 — build-brief-strategy-datasources (2026-12-13 07:22 · 단계 A+B)

## 요약
proposal · 스펙 델타 · design · tasks를 실제 패치와 함께 읽었습니다. 패치는 `patches/studio-backend/0018…`, `patches/studio-frontend/0024…`입니다. 앞선 패치 `0021`, 브리지(`src/main/fabric-bridge.js`), 영어 사전, 시험(`test/backend/build_strategy_targets_check.py`), 원본 `causal_client.py` · `schema_ontology.py`도 맞춰 봤습니다. 07:19 검증에서 나온 ⚠️ 셋은 모두 반영됐습니다(422 → `res.ok` 검사, 요약 문구 「충족하는 것이 없습니다」, 목록 읽기가 두 번 나가는 까닭을 design에 적음). 남은 것은 ⚠️ 둘입니다. 하나는 글자를 칠 때마다 카탈로그를 최대 20번 읽을 수 있는 점이고, 다른 하나는 목록 읽기가 두 곳에 있는 점입니다.

## A. 요구사항
| # | 항목 | 근거(파일 · 요구) | 판정 | 조치 제안 |
|---|---|---|---|---|
| A1 | proposal 「What Changes」와 델타 두 요구가 같은 말을 함. 위임 판단(백엔드도 고침)의 결과와 까닭은 design 「고르지 않은 안」에 있음 | proposal.md · spec.md 「스키마가 하나뿐인 데이터소스는…」 · 「「권장 전략」은 고른 데이터소스를 모두…」 | ✅ | — |
| A1 | 아래 셋이 스펙 문장 · 시나리오 · 코드에서 같음. 상한 문구(「고른 스키마 N개 가운데 앞의 20개에…」, `len(with_schema) > len(checks)`), 요약 문구(읽지 못한 스키마도 셈, `join_reasons`), 짝 정리(빈 이름 빼기 · 겹침 빼기 · 스키마 없는 짝 빼기, `pair_targets`) | spec.md 「스키마를 많이 고름」 · 「고른 스키마 둘 다…」 · 0018 `build_strategy.py` | ✅ | — |
| A2 | 시나리오가 갖춰짐. 정상 흐름(9개 고르기, 문서와 함께, 데이터소스만, 둘째만 충족, 모두 미충족, 30개, 한 쌍 호환, 영어)과 예외 흐름(다시 빼기, 목록 읽기 실패와 다시 읽기, 불러온 브리프, 통계 서비스 없음, 요청 실패, 카탈로그 오류, 늦게 온 답)이 모두 있음 | spec.md | ✅ | — |
| A2 | 요청 실패 시 카드를 감추는 동작이 코드와 맞음. 2xx가 아니면 `{ error }`, 연결 오류는 catch, 늦은 답은 `strategySeq`로 버림 | 0024 `useOntologyStudio.js` `recommendBuildStrategy` · `refreshStrategy` | ✅ | — |
| A3 | 성능 · 한도: 요청마다 카탈로그 읽기는 최대 20번이고, 통계 서비스가 없으면 읽지 않음. 다만 요청은 글자를 칠 때마다 나가고 debounce가 없음. 그래서 통계 서비스가 있는 환경에서는 글자 하나에 카탈로그를 20번까지 읽을 수 있음(예전에는 1번). 서버 모드에 domain-layer가 붙는지는 확인 못 함 | design.md 「바꾼 것 · 늦게 온 답」 · 「여러 사용자 · 여러 대」 · 0024 `watch(... props.intent)` | ⚠️ | 의도 입력에 debounce(예: 300ms)를 두거나, 서버 모드에 통계 서비스가 없다는 근거를 design에 적기 |
| A3 | 보안 · 개인정보: 예외 문구가 화면에 나가지만, 브리지가 127.0.0.1에 있고 응답에 비밀번호를 넣지 않는다는 근거가 design에 있음. 변경 문서 · e2e 결과 · `scripts/e2e-brief-strategy.js`에서 이메일 · 개인 경로 · 비밀값은 Grep으로 찾지 못함 | design.md 「오류 문구」 · openspec/changes/…/e2e | ✅ | — |
| A3 | 다국어 · 설정: 새 문구 5개가 사전에 있음. 새 환경 변수는 없고, 상한 20은 코드 상수임 | src/renderer/i18n/ko-en.json:1748,1780,1824,1896,1932 · spec.md 「영어 모드」 | ✅ | — |
| A4 | 기존 스펙이 없음(`openspec/specs/*/spec.md` 0개). 새 capability `build-brief-strategy`에 ADDED만 있어 MODIFIED 누락이나 충돌이 없음 | openspec/ | ✅ | — |
| A5 | archive를 뺀 다른 열린 change가 없음 | openspec/changes/ | ✅ | — |

## B. 설계
| # | 항목 | 근거(파일 · 모듈) | 판정 | 조치 제안 |
|---|---|---|---|---|
| B1 | 스키마 자동 선택은 기존 `toggle-datasource-schema` 이벤트를 다시 씀. 판단 표 `recommend` · `check_timeseries_ready` · `read_catalog` · `health`도 그대로 씀 | 0024 `onToggleDatasource` · 0018 | ✅ | — |
| B1 | HTTP API와 에이전트 도구에 따로 있던 시계열 검사를 `timeseries_over_targets` 하나로 모음. 두 번째 구현을 없앤 것임 | 0018 `datasource_api.py` · `tools.py` · 시험 「에이전트 도구도…」 | ✅ | — |
| B2 | API 계약은 넓히기만 함(목록 파라미터, `inputs.datasources/targets/timeseries_checks`). 예전 한 쌍 요청은 길이 1 목록이 되고 시험이 있음. 상태 모양 `{ name, schemas }`도 그대로임 | 0018 · build_strategy_targets_check.py:78 | ✅ | — |
| B2 | 스키마 목록을 읽는 곳이 둘임. `0021`의 watch는 `!schemaOptions[name]`일 때, 0024 클릭은 고르는 클릭이고 목록이 비었을 때 읽음. 칩 한 번에 읽기가 두 번 나갈 수 있음. design에 까닭(가벼운 읽기, 앞선 패치부터 있던 일)이 적혀 있음 | patches/studio-frontend/0021…:176-185 · 0024 · design.md 「화면」 마지막 줄 | ⚠️ | 다음에 읽기를 함수 하나로 모으기(진행 중인 Promise를 함께 쓰기) |
| B3 | 뜻을 코드로 정하지 않음. 바뀐 코드는 목록 길이 · 빈 값 · 순번 · 위치 짝 같은 구조로만 판단함. 문구를 정규식 · `includes`로 읽는 runtime 코드는 없음(시험의 문구 단언은 검사용) | 0018 · 0024 | ✅ | — |
| B3 | design 형식이 갖춰짐: sequenceDiagram · classDiagram · 배포 그림과 「배포 구성은 바뀌지 않는다」 · 「여러 사용자 · 여러 대」 절. API에 상태가 없고, 서버 모드는 프로젝트 워커로만 프록시함. `openspec/config.yaml`과 `schemas/`는 저장소에 없음 | design.md | ✅ | — |
| B4 | 요구가 모두 설계와 패치에 있음: 자동 선택 · 다시 빼기 · 실패 문구와 다시 읽기(고르는 클릭만) · 모두 보내기 · 짝 정리 · 상한 20 · 스키마별 까닭 · 카드 N개와 「외 N개」 · 순번 · 한 쌍 호환 · 도구도 같은 검사. 불러온 브리프는 `0021` watch가 자동 선택 없이 목록만 읽어 스펙과 맞음. 「스키마 하나」라는 전제도 브리지 코드로 확인함 | spec.md ↔ design.md ↔ 0018 · 0024 · 0021 · src/main/fabric-bridge.js:244 | ✅ | — |
| B4 | 요구에 없는 동작은 찾지 못함. 도구에서 카탈로그 오류를 도구 전체 오류 대신 까닭으로 내는 변경은 스펙 「카탈로그 읽기 오류」에 들어 있음. 시험 수 21개도 proposal과 맞음 | tools.py · build_strategy_targets_check.py | ✅ | — |

## 고칠 것
없음

## 사람에게 물을 것
없음

판정: 통과

<!-- spec-check · 2026-12-13 07:22 · 단계 all · 모델 opus · 92초 · docs=a061b26a74715aca · 이 파일은 spec-check.py 가 씀 — 손으로 판정을 바꾸지 않는다 -->
