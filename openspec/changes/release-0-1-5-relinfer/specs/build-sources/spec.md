## ADDED Requirements

### Requirement: 패치 열은 원천 위에 정확히 들어간다

엔진(`patches/ontological`) · Studio 백엔드(`patches/studio-backend`) · 화면(`patches/studio-frontend`) 패치 열은 각자의 원천(ontological-db
42bb77b, `sources/ontology-studio`) 위에 번호 순서대로 어긋남 · 퍼지 없이 들어가야 한다(SHALL). 하나라도 어긋나면 빌드가 멈춘다(SHALL).
`sources/ontological` 은 `scripts/snapshot-sources.sh` 가 만든 결과(원천 + 패치 열)와 같아야 한다(SHALL).

#### Scenario: 처음부터 다시 얹는다

- **WHEN** ontological-db 42bb77b 를 풀고 `patches/ontological/*.patch` 24개를 `patch -p1 --forward` 로 차례로 얹는다
- **THEN** `.orig` · `.rej` 가 없고 엔진 · Bolt · 포털이 `sources/ontological` 과 같다

### Requirement: Studio 는 커밋된 스냅숏으로 빌드한다

`scripts/build-studio.sh` · `build-frontend.sh` 는 기본으로 `sources/ontology-studio` 를 원천으로 써야 한다(SHALL) — CI 와 같은 원천.
다른 체크아웃은 `ONTOLOGY_STUDIO_SRC` 로 고른다.

#### Scenario: 개발 PC 의 빌드

- **GIVEN** 이 PC 에 Studio 개발 체크아웃이 있다
- **WHEN** `bash scripts/build-studio.sh` 를 환경 변수 없이 돌린다
- **THEN** 스냅숏으로 빌드되고 백엔드 패치 40개 · 화면 패치 31개가 정확히 들어간다
