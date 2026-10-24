# Ontological Studio 코드 앱 — 작업 규칙

발행된 온톨로지를 읽는 **업무 앱 하나**를 이 폴더에 만드는 자리다. 현업이 "이걸 지금 쓰겠다" 고 말할
수준이 기준이고, 조잡한 시안은 실패로 본다. 앱은 Studio 의 미리보기와 앱 탭에 그대로 뜬다.

## 작업 폴더

- 이 폴더 하나가 앱 하나다. 폴더 밖을 읽거나 고치지 않는다.
- 진입점은 `index.html` · `app.js`(ES 모듈) · `style.css` 다. 커지면 모듈을 나눠도 된다(`./components/*.js`).
- `index.html` 의 `/apps/_runtime/*` 줄은 지우지 않는다. 제목(`<title>`)은 앱 이름으로 바꾼다.

## 이미 있는 것 — 다시 만들지 않는다

- **빌드가 없다.** npm·Vite·node_modules 를 쓰지 않는다. 브라우저가 파일을 그대로 읽는다.
- 라이브러리는 이 앱이 싣고 있는 것만 쓴다(외부 네트워크·CDN·웹폰트 금지 — 오프라인에서도 떠야 한다):
  - Vue 3 (템플릿 컴파일러 포함): `import { createApp, ref, computed, onMounted, watch } from '/apps/_runtime/vue.js'`
  - ECharts 6: `index.html` 이 `/apps/_runtime/echarts.min.js` 를 불러 전역 `echarts` 가 있다.
  - SDK: `import { query, schema, theme, onTheme, color } from '/apps/_runtime/og.js'`
  - 기본 스타일: `/apps/_runtime/og.css` — 색은 `--og-bg` `--og-panel` `--og-raised` `--og-line` `--og-fg` `--og-dim`
    `--og-mute` `--og-accent` `--og-on-accent` `--og-blue` `--og-warn` `--og-danger` `--og-ok` `--og-purple` `--og-soft`.

## 데이터 — 온톨로지에서만

- `await query(cypher, params)` → 행 배열. **읽기 전용** Cypher 다(CREATE·MERGE·SET·DELETE 는 거절된다).
  노드를 통째로 돌려주면 속성 객체에 `_labels`·`_id` 가 붙어 온다. 숫자는 숫자로 온다.
- **목 데이터·하드코딩 금지.** 없는 것은 없다고 화면에 쓴다.
- 쓰기 전에 질의를 **반드시 직접 시험한다**:
  ```bash
  curl -s {{QUERY_URL}} -H 'content-type: application/json' -d '{"cypher":"MATCH (s:Supplier) RETURN s LIMIT 3"}'
  ```
- 이 엔진(Ontological)의 Cypher 에서 지킬 것: 노드 패턴마다 라벨을 붙인다, `head()` 와 `WHERE NOT a:Label` 은 없다,
  집계는 `count()`·`sum()`·`avg()`·`collect()`, 매개변수는 `$name`. 오류가 나면 메시지를 읽고 고친다.

## 화면

- 문구는 한국어, 업무 용어로. 숫자는 천 단위 구분, 금액·날짜는 읽기 쉽게.
- **낮/밤 두 테마**에서 모두 읽혀야 한다. 색은 `--og-*` 변수로만 칠한다. ECharts 에는 `color('fg')` 처럼 값을 넘기고,
  `onTheme(() => chart.setOption(...))` 로 테마가 바뀌면 다시 칠한다.
- 데스크톱 너비(1000~1600px)에서 정돈되게. 불러오는 중·빈 결과·오류를 각각 보여 준다.

## 말

진행 중에 하는 말과 끝의 보고는 **모두 한국어**로 쓴다(이 대화는 화면에 그대로 보인다). 문법은 `node --check app.js` 로 확인할 수 있다.

## 보고

끝나면 무엇을 만들었는지, 어떤 클래스·관계를 읽는지 한국어로 3~6줄로 보고한다.
못 한 것은 못 했다고 쓴다. 질의가 실패한 채로 "완료" 라고 하지 않는다.
