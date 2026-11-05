# relationship-suggest — 시험과 증거

| 무엇 | 명령 | 결과 |
|---|---|---|
| 엔진 회귀 16번 (측정 문장) | `bash vendor/ontological/tests/run.sh` (시험 서버) | `results/engine-16-fabric-profile.txt` — 전체 17/17 |
| 판단 모듈 단위 시험 | `runtime/studio/python/bin/python3 -I resources/relinfer/test_relinfer.py` | `results/unit-relinfer.txt` — 26 통과 |
| 앱 E2E (S2) | `ONTOLOGY_LITE_USER_DATA=<새 폴더> node scripts/e2e-grounding.js --dev` | `results/e2e-grounding.txt` — S2 5/5 |
| 레거시 모더나이저 | robo-data-catalog `feat/fk-inference-v2`: `python -m unittest discover -s tests -t .`, `python -m tests.live_postgres` | 16 통과 · 실제 PostgreSQL 에서 7개 |

| 시나리오 | 시험 |
|---|---|
| 상태 값은 키처럼 보이지 않는다 / 실제 참조 | 엔진 16번 |
| 예제 업무 DB 세 곳에서 관계를 제안받는다 | e2e-grounding: `S2 same-name references`, `S2 references across datasources`, `S2 no status…`, `S2 every suggestion has a unique parent` |
| 제안대로 만든 관계로 두 DB 를 잇는 질의 | e2e-grounding: `S2 three hops over suggested relationships` |
| 실제 PostgreSQL 의 예제 업무 DB | robo-data-catalog `tests/live_postgres.py` |
