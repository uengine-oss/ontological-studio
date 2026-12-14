# 할 일

## 1. 합치기

- [x] 1.1 `feat/golden-augment`(aedb5d1, 미푸시)를 origin/main(9732c9a, 0.1.4) 위로 `git merge` — `exp/nvidia-backend` 는 넣지 않음
- [x] 1.2 엔진 패치 열: main 0001–0011 뒤에 가지의 0005–0015 를 하나씩 다시 얹어(42bb77b + main 열 위 cherry-pick) 0012–0022 로 새 번호, 모두 `patch -p1` 로 정확히 들어감(어긋남 · 퍼지 0)
- [x] 1.3 Studio 백엔드 패치 열: main 0001–0017 은 스냅숏(`sources/ontology-studio`)에 정확히 들어가게 다시 만들고, 가지의 0005–0023 → 0018–0036(시험 패치 `patches/studio-backend-tests` 같은 번호)
- [x] 1.4 Studio 화면 패치 열: main 0001–0023(0003 은 가지 판) 뒤에 가지의 0010–0015 → 0024–0028
- [x] 1.5 Electron 쪽: main 이 `src/main/runtime.js` 로 옮긴 기동에 가지의 자격 증명 보관자 · `QUERY FABRIC` SQL 경로 · 관계 제안 · Ossie 내보내기를 옮김, 브리지 · 데이터소스 탭 · 사전 병합
- [x] 1.6 `sources/` — `scripts/snapshot-sources.sh` 로 다시 만듦(엔진은 42bb77b + 패치 24개), `sources/ontology-studio` 는 0.1.4 스냅숏 + cliagents 9adb52b
- [x] 1.7 relinfer 판 확인 — 가지의 사본이 robo-data-catalog `eaed1e8`(1.6.0)로 가장 새 판(`feat/relationship-inference`). 규칙은 바꾸지 않음

## 2. 부딪친 곳 정리(설계 → design.md)

- [x] 2.1 behavior 실행 도구 둘(`ontology_invoke_behavior` · `ontology_run_behavior`) — 실행기 하나로(백엔드 0037)
- [x] 2.2 MCP 서버는 0.1.4 의 프로젝트 범위 도구 그대로, 가지의 배포 구성(Neo4j + MindsDB) 등록은 에이전트 다리에만
- [x] 2.3 자격 증명 파일은 데이터소스 이름으로 — 접속 정보별 서버 공유(0010)와 함께, og_connectors · databricks_fdw 가 `password_file` 을 읽음
- [x] 2.4 Windows 의 Oracle 은 0.1.4 와 같은 연결 방식(공식 oracle_fdw 에 `password_file` 이 없음)
- [x] 2.6 열리지 않은 프로젝트(백그라운드 워커)의 보관 암호를 앱 메인 프로세스가 풀어 줌 — D18, `secretFor` · `worker.js secrets` · `credentials.js remote`
- [x] 2.5 엔진 0023 — Oracle · og_mysql_fdw 원천의 표 종류 · 기본 키(관계 제안이 기댐)

## 3. 시험

- [x] 3.1 relinfer 단위 110개 · 개발용 점수(5개 데이터 143 선언 중 122 맞음)
- [x] 3.2 `npm test` 66개(통과 65 · 건너뜀 1 — Vault 서버 없음)
- [x] 3.3 Studio 백엔드 시험(4d6844d 시험 + 가지 시험 패치 + 0037) 1906개 — 통과 1887 · 실패 18 은 모두 main 이나 가지에서도 실패하던 것(환경)
- [x] 3.4 화면 빌드(vite) · `scripts/build-studio.sh`(패치 정확히 들어감 확인) · 런타임 전체
- [x] 3.5 개발 실행 E2E 6종 — 기본 · 자격 증명 S1(27) · 관계 제안 + 답 가능성 S2·S3(11) · Ossie S6(10) · 그래프 편집 S7(18) · 질의 탭 제목
- [x] 3.6 패키지(macOS arm64, 이 PC) E2E — 기본 · S1 · S2·S3, 영어 모드 남은 한글 0(8개 화면)
- [x] 3.7 실습 원천(조직 · 정원 관리, Oracle 5 · PostgreSQL 2 · MySQL 2)에서 관계 제안 — 정답지와 대조(verify.md)
- [x] 3.10 `scripts/e2e-background-project.js` — 열리지 않은 두 번째 프로젝트를 MCP 로, 키체인 참조 원천 읽기(개발 · 패키지 12/12), `test/background-secrets.test.js` 4개, `npm test` · S1 · 기본 E2E 다시
- [ ] 3.8 CI(macOS arm64 · Intel, Windows) — `gh workflow run` 이 계정 결제 · 지출 한도 때문에 시작되지 않음(run 49274198516 · 49274204111). 결제가 풀리면 다시 돌린다
- [ ] 3.9 조향(e2e-steering) · 골든 퀘스천 제안 화면 구동(drive.js --ui) — 실제 CLI 턴이 필요해 이번에는 돌리지 않음(단위 시험은 통과)

## 4. 문서 · 출시 준비

- [x] 4.1 버전 0.1.5(package.json · lock), 제3자 고지 다시 만듦
- [x] 4.2 HANDOVER 0.1.5 절, DEVELOPMENT 패치 목록
- [x] 4.3 스펙 델타(relationship-suggest · fabric-secrets · ontology-behaviors · build-sources), verify.md, record.md
- [ ] 4.4 main 병합 · 릴리스 — 오케스트레이터 몫(이 change 는 준비까지)
