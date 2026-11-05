# answerability — 시험과 증거

| 무엇 | 명령 | 결과 |
|---|---|---|
| 단위 시험 | Studio 백엔드에 `patches/studio-backend/0001~0005` 와 `patches/studio-backend-tests/0005` 를 얹은 사본에서 `uv run --with pytest --with httpx python -m pytest -q backend/tests` | 1111 통과(새 95개). 0001~0004 만 얹은 사본에서도 나는 2 실패·10 오류는 그대로 |
| 앱 E2E (S3) | `ONTOLOGY_LITE_USER_DATA=<새 폴더> node scripts/e2e-grounding.js --dev` — Studio MCP 에 JSON-RPC 로 직접 | `results/e2e-grounding.txt` — S3 4/4 |

| 시나리오 | 시험 |
|---|---|
| 데이터가 없는 질문 | e2e-grounding: `S3 no advertising data` |
| 골든 퀘스천 | e2e-grounding: `S3 the golden question` |
| 질문 속 상수 | e2e-grounding: `S3 a constant is looked up among instances` |
| 발행되지 않은 스키마 | e2e-grounding: `S3 an unpublished schema says so` |
| 판정이 불가이면 멈춘다 | 스킬 문서(`skills/ontologic-agentic-rag/SKILL.md`, `skills/ontology-answer/SKILL.md`) — 채팅 녹화로 확인 예정 |
