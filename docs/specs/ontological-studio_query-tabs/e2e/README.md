# query-tabs — 시험과 증거

| 무엇 | 명령 | 결과 |
|---|---|---|
| 앱 E2E | `ONTOLOGY_LITE_USER_DATA=<새 폴더> node scripts/e2e-tab-title.js [--dev]` — 실제 앱(Playwright `_electron`, 한국어 모드)에서 홈 카드로 질의 탭 둘을 열고 각각 예제 질문을 보낸 뒤 답은 멈춘다(답은 이 시험의 대상이 아니다). 사이드바 「+」를 누르지 않는다 | 11항목 통과(2026-11-15 4회차 통합에서 다시 돌림). **결과 파일은 없다** — 이 스크립트는 콘솔에만 찍는다 |
| 빈 화면 예시 (4회차 통합) | 실제 앱(개발 실행, 새 데이터 폴더)에서 질의 탭을 열어 예시 단추를 읽고, 레지스트리 모델(`_OntologyModel`)의 골든 퀘스천·커맨드를 비우거나 하나로 바꾼 뒤 새 탭을 다시 연다(끝나면 되돌림). 통합 검증 폴더의 `ui-check.js` | 예제가 발행돼 있으면 그 골든 퀘스천 셋 + 첫 골든 커맨드 · 비우면 예시 0개 · 하나로 바꾸면 그 하나만 · 입력 안내 「질문하거나 지시하세요.」 — 4항목 통과 |

## 스펙 시나리오 ↔ 시험

| 시나리오 | 시험 (e2e-tab-title 항목) |
|---|---|
| 질의 탭 둘 | `tab 1 opens as a new, empty conversation`, `tab 2 opens as a new, empty conversation`, `each tab is its own conversation` |
| 두 탭이 다르게 읽힌다 | `tab N before asking reads only the view`(2), `tab N shows the start of its question`(2), `the two tabs read differently`, `the tooltip carries the title` |
| 첫 질문 뒤의 주소 | `tab N address names its conversation`(2) |
| 예제 온톨로지가 발행돼 있다 | 위 「빈 화면 예시」 — `2e the act screen shows the published sample ontology's golden questions and first command`, `2e the input hint names nothing from the sample` |
| 다른 온톨로지의 골든 퀘스천 | 위 「빈 화면 예시」 — `2e no golden questions in what is published → no examples`, `2e another ontology's golden question is what shows`. 레지스트리를 직접 고쳐 흉내 낸 것이고, 실제로 다른 온톨로지를 발행해서 본 것은 아니다 |

## 시험하지 않은 것

- 최근 목록에서 `?session=` 으로 특정 대화를 여는 것, 탭을 다시 불러와 같은 대화로 돌아오는 것.
- 32자에서 자르는 것 자체 — 시험의 질문 둘은 28자·31자라 잘리지 않는다(시험은 「질문의 앞부분」으로 맞는지만 본다). 0.3초 간격, 영어 모드의 보기 이름도 보지 않는다.
- `tab-bridge.js` 의 주석은 "전체 질문이 탭의 툴팁"이라고 하지만, 툴팁은 셸(`src/renderer/shell/shell.js`)이 탭 제목(잘린 질문)과 단축키로 만든다 —
  스펙은 코드대로 적었다. 시험은 「툴팁이 제목으로 시작한다」만 본다.
