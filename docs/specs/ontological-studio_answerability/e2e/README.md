# answerability — 시험과 증거

| 무엇 | 명령 | 결과 |
|---|---|---|
| 단위 시험 | Studio 백엔드에 `patches/studio-backend/0001~0005` 와 `patches/studio-backend-tests/0005` 를 얹은 사본에서 `uv run --with pytest --with httpx python -m pytest -q backend/tests` | 1111 통과(새 95개). 0001~0004 만 얹은 사본에서도 나는 2 실패·10 오류는 그대로 |
| 앱 E2E (S3) | `ONTOLOGY_LITE_USER_DATA=<새 폴더> node scripts/e2e-grounding.js --dev` — Studio MCP 에 JSON-RPC 로 직접 | `results/e2e-grounding.txt` — S3 4/4 |
| 0006 단위 시험 | 위 사본에 `0006`(본체·시험)까지 얹고 같은 명령 | 1207 통과(0006 이 더한 96개 포함). 2 실패·10 오류는 위와 같은 환경 문제 |
| 앱 E2E (S6) | `ONTOLOGY_LITE_USER_DATA=<새 폴더> node scripts/e2e-parity.js --dev` | `results/e2e-parity.txt` — S6 10/10 |
| 평가 세트 | `ONTOLOGY_LITE_USER_DATA=<새 폴더> node scripts/eval-answerability.js --dev --label after` — 37문항(`docs/benchmark/eval/answerability-ko.json`) | `results/eval-answerability-after.txt` — 개념어를 주면 37/37(0006 전 31/37), 질문만 주면 32/37(0006 전 28/37) |

| 시나리오 | 시험 |
|---|---|
| 데이터가 없는 질문 | e2e-grounding: `S3 no advertising data` |
| 골든 퀘스천 | e2e-grounding: `S3 the golden question` |
| 질문 속 상수 | e2e-grounding: `S3 a constant is looked up among instances` |
| 발행되지 않은 스키마 | e2e-grounding: `S3 an unpublished schema says so` |
| 동의어로 묻는다 | e2e-parity: `synonym: 공급사 → Supplier, answerable` |
| 인증된 용어만으로 답하라고 한다 | e2e-parity: `certified_only: an uncertified property is not used` |
| 저장된 값 · 적어 둔 값 · 오타 값 | e2e-parity: `literal: NORMAL …` · `literal: URGENT is documented …` · `literal: URGNET → ask back …` |
| 오타 이름 | 평가 세트 C02(`Shenzen Goldline PCB 의 발주` → needs_clarification), 단위 시험 `test_misspelled_name_asks_back_with_the_name_the_model_knows` |
| 늦어진 입고 선적 | e2e-parity: `golden question routes to the certified behavior` · `behavior runs: …` |
| 판정이 불가이면 멈춘다 | 스킬 문서(`skills/ontologic-agentic-rag/SKILL.md`, `skills/ontology-answer/SKILL.md`) — 채팅 녹화로 확인 예정 |
