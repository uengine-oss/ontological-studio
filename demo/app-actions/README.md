# 시연 영상 — 골든 퀘스천으로 묻고, 골든 커맨드로 만든 액션을 앱 버튼으로

`out/ontological-studio-앱-액션-버튼.mp4` (3:41, 1920×1080, 자막 트랙 포함) · `out/captions.srt` · `out/youtube.txt`(제목·설명·챕터)

온톨로지에 행위(액션)가 있으면 온톨로지 앱의 두 방식 — 대시보드와 코드 앱(바이브 코딩) — 모두에서 그 액션이 버튼이 된다.
버튼은 채팅의 계획 카드와 같은 길(계획 → 사람 승인 → 실행 → 취소·보상)로만 업무 시스템에 닿는다. 실제 실행 화면이다.

| # | 장면 | 화면이 보여 주는 것 (녹화 중 확인) |
|---|---|---|
| 1–2 | 홈 · 구축 브리프 | 예제 온톨로지의 Golden Question 「…미결 발주는 무엇인가?」와 Golden Command 「…미결 발주를 모두 보류해 줘」 |
| 3–4 | 온톨로지 앱 | 골든 퀘스천 예시 칩, `@PurchaseOrder` `@Shipment` → 위젯 2개, 위젯 머리마다 「액션 1」 |
| 5 | 고르기 | 발주 위젯을 협력사별 금액 막대(상태로 나눔)로 → S-KR-01 막대 클릭 = 대시보드 선택 |
| 6 | 서랍 | 발주 보류 액션 + 그것을 만든 골든 커맨드, 대상 `supplier_id = S-KR-01` 이 미리 채워짐, 보류 사유 입력 |
| 7 | 계획 | 허용 PO-008(OPEN) · 거부 PO-003(「조건 불충족: 미결 발주만」), 사람 승인 필요 — 원천은 아직 OPEN |
| 8 | 승인 · 실행 | 실행 성공 → 원천 ERP PO-008 ON_HOLD → 서랍 옆 막대가 CLOSED + ON_HOLD 로 다시 그려짐 |
| 9 | 취소 | 보상 완료(ERP releasePurchaseOrder) → PO-008 OPEN, 막대도 OPEN 으로 |
| 10–12 | 코드 앱 | 「3일 넘게 늦어진 @Shipment … 행마다 긴급 처리 버튼」 → Claude Code 102초 → 행마다 「긴급 처리」 |
| 13–14 | SDK 창 | `act()` 창: Golden Command · 대상 SHP-03 · 사유 → 계획(승인 대기) → 승인 · 실행(wms ✓ erp ✓), 원천 WMS URGENT |
| 15–16 | 결과 · 코드 | 창을 닫자 앱이 다시 읽어 SHP-03 처리 우선순위 「긴급」, `app.js` 의 `act({ class: 'Shipment', action: 'expediteShipment', … })` |

에이전트는 규칙(AGENTS.md 「액션」)대로 실행 경로를 curl 로 시험하지 않았다 — 보고에 그렇게 적었다.

## 다시 만들기

```bash
cd demo/app-actions
DEMO_USER_DATA=<새 빈 폴더> node record.js     # 실제 실행 (약 3분 30초), 장면마다 검증 — 실패하면 capture/FAIL-*.png
python3 gen_narration_elevenlabs.py --script narration.json --out-dir narration   # 안치윤 (ElevenLabs, 키는 ../../../.env)
python3 build_video.py                         # capture/ + narration/ → out/
```

영어판: `DEMO_LANG=en DEMO_USER_DATA=<새 빈 폴더> node record.js` — 앱을 영어 모드(`ONTOLOGICAL_STUDIO_LANG=en`, 영어 예제 세트)로 띄우고
영어 프롬프트·골든 커맨드·확인 문구로 같은 장면을 `capture-en/` 에 남긴다. `capture-en/facts.json` 의 `korean`·`missing` 에 화면에 남은 한국어가 장면별로 적힌다.
