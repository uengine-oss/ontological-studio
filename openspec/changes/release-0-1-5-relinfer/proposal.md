# Ontological Studio 0.1.5: 관계 제안 · 답 가능성 · 원천 암호 · 골든 제안 출시

## 요청

> (앞선 확인 결과: 관계 제안(relinfer) · 답할 수 있는지 · 원천 암호 보관 · 골든 퀘스천 제안 등이 2026-11-06~11-29 로컬 브랜치(feat/benchmark-grounding → feat/steering-tab-title → feat/golden-augment)에만 있고 main · 릴리스 0.1.3 · 0.1.4 에 들어가지 않았는데 사이트 튜토리얼 22~24장 · 제품 페이지 · 블로그는 그 기능을 소개함. 선택지 1 = 브랜치를 합쳐 0.1.5 로 출시 / 2 = 튜토리얼에 「다음 판에서 제공」 표시)
> 
> 사용자: 1

- 받은 때: 2026-12-14 08:21 · 받은 곳: 채팅
- 유형: 기능 추가

## 해석한 의도

사이트가 소개하는데 출시본에 없는 기능을 실제로 출시한다. 로컬에만 있는 `feat/golden-augment`(= feat/benchmark-grounding + feat/steering-tab-title + 11-28 작업 트리 스냅숏 + 골든 퀘스천 제안)를 0.1.4 의 main 위로 합치고, 시험을 통과시킨 뒤 **Ontological Studio 0.1.5** 로 내보낸다(macOS arm64 · Intel DMG, Windows 설치 파일 — CI). `exp/nvidia-backend`(NVIDIA Auto Ontology 를 백엔드로 쓰는 실험)는 넣지 않는다.

## Why

- 공개 튜토리얼 22 원천 암호 보관 · 23 관계 제안 받기 · 24 답할 수 있는지 먼저 보기, 제품 페이지(메타데이터 증강 · 관계 제안 · SHOW COLUMN STATS/VALUE OVERLAP), NVIDIA 비교 교재 · 블로그가 0.1.4 에 없는 기능을 보여 준다 — 받은 사람은 따라 할 수 없다.
- 조직 · 정원 관리 실습 4장 · 3일 교재 Day 3 가 우리 차별 기능(표본 기반 관계 추론 등) 대신 Claude Code 를 쓴 이유가 이것이다.

## What Changes

- 브랜치 `feat/release-0-1-5-relinfer`(origin/main 기준)에 feat/golden-augment 를 합침 — 패치 번호 충돌(엔진 · 백엔드 · 프런트 패치 열)을 정리하고, `sources/` 스냅숏 다시 만들기, 버전 0.1.5, CHANGELOG · HANDOVER.
- 단위 · E2E 시험(relinfer · 답 가능성 · 자격 증명 · 그래프 편집 · 골든 제안 · 기존 0.1.4 E2E) 통과, 조직 · 정원 관리 실습 원천(Oracle · PostgreSQL · MySQL)으로 관계 제안 확인.
- main 병합 → CI 3종 → `uengine-oss/ontological-studio-releases` v0.1.5(세 파일이 다 붙은 뒤 Latest).
- 사이트: 튜토리얼 22~24장 등에 「0.1.5 부터」 표시가 필요하면 반영.

## 범위 밖

- exp/nvidia-backend.
- 골든 증강 실험에서 찾은 결함 수정(별도 change).

## 확인할 것 · 위임 판단

- 합치는 중 기능끼리 부딪치면 main(0.1.4)의 동작을 지키고 차이를 기록한다.
- 출시(공개 릴리스)는 사용자 「1」 선택으로 승인된 것으로 본다. 시험이 깨지면 출시하지 않고 보고한다.
