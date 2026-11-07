# ossie-interchange — 시험과 증거

| 무엇 | 명령 | 결과 |
|---|---|---|
| 변환 단위 시험 | `runtime/studio/python/bin/python3 -I resources/interchange/test_ossie.py` | 29 통과 |
| 앱 E2E (S6) | `ONTOLOGY_LITE_USER_DATA=<새 폴더> node scripts/e2e-parity.js --dev` — 파일 메뉴 항목을 누르고 대화상자는 시험이 대신 답한다 | `results/e2e-parity.txt` — S6 10/10, 내보낸 파일 `docs/benchmark/e2e/sample.ossie.yaml` |

| 시나리오 | 시험 |
|---|---|
| 예제 온톨로지를 내보낸다 | e2e-parity: `export: an Ossie file …` |
| NVIDIA 파일을 새 스키마로 | e2e-parity: `import: NVIDIA's native YAML becomes a new schema with classes` |
