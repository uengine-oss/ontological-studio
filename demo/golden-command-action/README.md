# 시연 영상 — 골든 커맨드로 액션 만들고 실행하기

`out/ontology-studio-lite-골든-커맨드-액션.mp4` (약 3분, 1920×1080, 자막 트랙 포함) · `out/captions.srt`

골든 커맨드(이 온톨로지로 할 수 있어야 할 지시) 하나에 액션이 없는 상태에서 시작한다. 구축 에이전트(Claude Code)가
등록된 시스템(예제 구매 ERP)의 API 로 액션을 만들고 dry-run 으로 검증한 뒤, 질의·액션 탭에서 묻고 · 계획 · 사람 승인 ·
실행 · 데이터소스 탭에서 원천 변화 확인 · 취소(보상)까지 실제로 돌린 화면이다.

| # | 장면 | 화면이 보여 주는 것 (녹화 중 확인) |
|---|---|---|
| 1 | 홈 | 최근 항목에 「공급망 운영 (예제)」 |
| 2 | 시스템 등록 | 예제 시스템 3개, 구매 ERP 상세: operation 6개(holdPurchaseOrder·releasePurchaseOrder 포함), X-API-Key 인증 |
| 3–5 | 구축 소스·대상·의도 | 소스 = 시스템 sample-erp, 대상 = 예제 온톨로지(추가), 골든 커맨드 「…미결 발주를 모두 보류해 줘」에 액션 없음 |
| 6–7 | 구축 (빨리 보기) | 실제 약 4분. 끝나면 holdPurchaseOrder: ERP 보류 단계 + 해제 보상, 정책 scm_operator·OPEN 만 |
| 8 | 검증 | dry-run 허용 2건(PO-001·PO-002), 사람 승인 필요, 보고서의 Golden Command 표 |
| 9 | 질의 | 답에 PO-001·PO-002 |
| 10 | 계획 | 계획 카드: holdPurchaseOrder, 허용 2건, 승인 대기 — 원천은 아직 OPEN |
| 11 | 승인·실행 | 승인됨 → "실행해 줘" → 실행 성공 |
| 12 | 패브릭 | 데이터소스 탭 erp.purchase_order 미리보기: PO-001·002 ON_HOLD (ERP 서비스가 자기 테이블을 고쳤고, 가상 노드가 그대로 읽음) |
| 13–14 | 취소 | "취소해 줘" → 보상 → 원천 OPEN, 미리보기에 ON_HOLD 없음 |

## 다시 만들기

```bash
cd demo/golden-command-action
python3 gen_narration_elevenlabs.py --script narration.json --out-dir narration   # 목소리: 안치윤 (ElevenLabs, 키는 ../../../.env)
DEMO_USER_DATA=<새 빈 폴더> node record.js     # 실제 실행 (약 7분), 장면마다 검증 — 실패하면 capture/FAIL-*.png
python3 build_video.py                         # capture/ + narration/ → out/
```

- `record.js` 는 새 데이터 폴더로 앱(소스 체크아웃, `electron .`)을 띄운다. 첫 시작이 예제 온톨로지·시스템을 만든 뒤,
  **녹화 전에** Studio API 로 `PurchaseOrder.holdPurchaseOrder` 를 지우고 다시 발행한다 — 구축이 그 액션을 골든 커맨드에서 다시 만드는 장면을 위해서다.
- 에이전트는 앱 기본값(Claude Code, cliagents)이다. LLM 이라 액션 모양이 달라질 수 있어 단계·보상·정책·dry-run 결과를 확인하고, 다르면 멈춘다.
- 영어판: `DEMO_LANG=en DEMO_USER_DATA=<새 빈 폴더> node record.js` — 영어 모드(`ONTOLOGICAL_STUDIO_LANG=en`)로 띄워 첫 시작이 영어 예제(Supply Chain Operations (Sample))를 만들고,
  GLOSSARY 의 골든 퀘스천·커맨드로 같은 장면을 찍어 `capture-en/` 에 둔다(번역 못 한 화면 글자는 `capture-en/missing.json`).
- 구축 보고서에 `quality_checkup` 백엔드 오류(GROUP BY)가 같이 보인다 — Ontological 호환 결함으로 실제로 난 것이다(HANDOVER 5절).
