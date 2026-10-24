# 시연 영상 — 문서 한 장에서 온톨로지까지

`협력사-품질-현황.md` 한 장을 올려 온톨로지를 구축하고, 발행한 뒤, 여러 단계를 거쳐야 답이 나오는 질문을 던진다.
전부 실제 실행이다. 화면은 실행 중에 찍고, 영상의 시간은 나레이션 길이로 정한다(벽시계 녹화가 아니다).

```bash
# 0) 녹화용 데이터 폴더: 비어 있는 폴더에 studio.env(OPENAI_API_KEY=…) 하나만 둔다
# 1) 나레이션 — ElevenLabs. 키와 목소리는 /Users/uengine/uengine-platform/.env 의 ELEVENLABS_API_KEY, VOICE_ID
python3 gen_narration_elevenlabs.py --script narration.json --out-dir narration
# 2) 녹화 — 앱을 이 체크아웃에서(electron .) 그 데이터 폴더로 띄워 장면마다 캡처·검증 → capture/
DEMO_USER_DATA=<폴더> node record.js
# 3) 합성 — 장면 길이 = 나레이션 실측, 실행 구간은 배속 표기 타임랩스, 자막은 프레임에 그리고 SRT 도 넣는다 → out/
python3 build_video.py
```

| 장면 | 화면 | 검증 |
|---|---|---|
| 1 | 홈 | 카드 8개 |
| 2 | 문서(파일 보기) | 본문에 QI-0903 |
| 3 | 소스·대상 | 파일 칩, 스키마 이름 |
| 4 | 에이전트 초안 | 의도 + 질문 2개 이상 |
| 5 | 우리 질문 추가 | 질문 목록에 포함 |
| 6–7 | 구축(타임랩스) | — |
| 8 | 구축 보고 | `/api/schemas` 에 스키마 |
| 9 | 온톨로지 그래프 | — |
| 10 | 발행 (대화로 지시) | 답에 「발행」 |
| 11–13 | 질의(새 탭)·답 | 답에 SC-100 · 김민수 |
| 14 | 홈 최근 항목 | 목록에 스키마 |

검증이 실패하면 녹화가 멈추고 `capture/FAIL-<장면>.png` 가 남는다.
발행 장면이 있는 이유: 이 Studio 판에는 발행 버튼이 없고, 문서만으로 구축하면 에이전트가 발행하지 않는다(HANDOVER 5장 3번).
