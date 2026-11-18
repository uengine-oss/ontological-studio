# Ontological Studio 코드 앱 — 작업 규칙

발행된 온톨로지를 읽는 **업무 앱 하나**를 이 폴더에 만드는 자리다. 현업이 "이걸 지금 쓰겠다" 고 말할
수준이 기준이고, 조잡한 시안은 실패로 본다. 앱은 Studio 의 미리보기와 앱 탭에 그대로 뜬다.

## 작업 폴더

- 이 폴더 하나가 앱 하나다. 폴더 밖을 읽거나 고치지 않는다.
- 진입점은 `index.html` · `app.js`(ES 모듈) · `style.css` 다. 커지면 모듈을 나눠도 된다(`./components/*.js`).
- `index.html` 의 `/apps/_runtime/*` 줄은 지우지 않는다. 제목(`<title>`)은 앱 이름으로 바꾼다.
- 임시 파일(질의 JSON 등)은 **`./.tmp/` 에만** 쓴다. 턴이 끝나면 지워진다. 상위 폴더에 `q.sh`·`q.json` 같은 파일을 남기지 않는다.

## 셸 명령 — 허용된 것만, 하나씩

- 쓸 수 있는 명령은 `curl` · `node --check` · `ls` · `cat` · `mkdir -p ./.tmp` 뿐이다. 그 밖의 명령은 승인을 받을 수 없어 막힌다.
- Bash 호출 하나에 **단순 명령 하나**. `&&`·`;`·`|` 연결, 셸 함수, 반복문, heredoc(`<<EOF`), `sed -i`, 스크립트 파일 실행은 쓰지 않는다.
  파일은 Write·Edit 도구로 만들고 고친다.

## 이미 있는 것 — 다시 만들지 않는다

- **빌드가 없다.** npm·Vite·node_modules 를 쓰지 않는다. 브라우저가 파일을 그대로 읽는다.
- 라이브러리는 이 앱이 싣고 있는 것만 쓴다(외부 네트워크·CDN·웹폰트 금지 — 오프라인에서도 떠야 한다):
  - Vue 3 (템플릿 컴파일러 포함): `import { createApp, ref, computed, onMounted, watch } from '/apps/_runtime/vue.js'`
  - ECharts 6: `index.html` 이 `/apps/_runtime/echarts.min.js` 를 불러 전역 `echarts` 가 있다.
  - SDK: `import { query, schema, theme, onTheme, color, actions, act } from '/apps/_runtime/og.js'`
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
  따옴표가 복잡한 질의는 Write 로 `./.tmp/q.json` 에 `{"cypher": "...", "params": {...}}` 를 쓰고
  `curl -s {{QUERY_URL}} -H 'content-type: application/json' -d @./.tmp/q.json` 으로 보낸다.
- 이 엔진(Ontological)의 Cypher 에서 지킬 것: 노드 패턴마다 라벨을 붙인다, `head()` 와 `WHERE NOT a:Label` 은 없다,
  집계는 `count()`·`sum()`·`avg()`·`collect()`, 매개변수는 `$name`. 오류가 나면 메시지를 읽고 고친다.

### 가상 클래스 — `fetchClass()` 로 읽는다

프롬프트에 「가상 클래스」로 적힌 클래스는 원천 시스템의 테이블에 바인딩돼 있어 **그래프에 인스턴스가 없다**.
`query()` 로 `MATCH (x:AlarmEvent)` 를 하면 늘 0건이다. 이런 클래스는 SDK 의 `fetchClass()` 로 읽는다 — 원천을
그 자리에서 읽으므로 실시간으로 늘어나는 데이터도 그대로 보인다.

```js
import { fetchClass } from '/apps/_runtime/og.js'
const recent = await fetchClass('AlarmEvent', { orderBy: '발생시각ms', descending: true, limit: 500 })
const lastHour = await fetchClass('AlarmEvent', { filters: { 발생시각ms: { gte: Date.now() - 3600e3 } }, groupBy: ['장비ID'] })
// lastHour = [{ 장비ID: 100208, _count: 3 }, …]
```

- `filters` 는 속성 이름 → 값(같음) 또는 `{gte, gt, lte, lt}`(범위). `groupBy` 를 주면 묶음마다 한 행과 건수 `_count`.
  `orderBy` 는 속성 이름(묶을 때는 `_count` 도 된다). 한 번에 최대 500행(Studio 상한) — 전체 건수는 `groupBy` 로 센다.
- 관계가 없으면 키 속성 값으로 클래스끼리 잇는다(예: AlarmEvent.장비ID = NetworkEquipment.장비ID).
- 쓰기 전에 시험한다:
  ```bash
  curl -s {{FETCH_URL}} -H 'content-type: application/json' -d '{"class":"AlarmEvent","limit":3,"order_by":"발생시각ms","descending":true}'
  ```

## 액션 — 값을 바꾸는 일은 액션 버튼으로만

프롬프트의 「이 온톨로지의 액션」에 클래스의 액션이 있으면, 그 클래스의 행·카드에 **액션 버튼**을 단다
(예: 지연 선적 표의 각 행에 「긴급 처리」, 미결 발주 목록에 「보류」). 버튼은 SDK 로만 연결한다:

```js
import { actions, act } from '/apps/_runtime/og.js'
const out = await act({ class: 'Shipment', action: 'expediteShipment', ids: [row.shipment_no], params: { reason: '생산 차질 우려' } })
if (out.executed) await load()   // 창이 닫히면 돌아온다 — 실행·취소했으면 데이터를 다시 읽는다
```

- `act()` 가 계획(대상마다 정책의 허용·거부와 사유) → **사람의 승인** → 실행 → 결과 → 취소(되돌리기) 창을 띄운다.
  승인·실행·취소는 그 창에서 사람이 누른다. 앱이 대신 누르거나 창을 흉내 내지 않는다.
- `ids` 는 그 액션의 「대상 키」 값이다(프롬프트에 적혀 있다). 여러 행을 골라 한 번에 넘겨도 된다.
  필수 입력(`*`)을 앱이 모르면 `params` 에서 빼 둔다 — 창이 입력란을 보여 준다.
- `await actions('Shipment')` 로 버튼을 그릴지 정할 수 있다(액션 실행기가 꺼져 있으면 빈 배열 → 버튼을 숨긴다).
- 업무 시스템 API·`/codeapps/api/act/*` 를 앱 코드에서 직접 부르지 않는다. 너(에이전트)도 계획·승인·실행을 curl 로
  시험하지 않는다 — 실제 업무 시스템이 바뀐다. 시험은 `curl -s {{ACTIONS_URL}}` 로 목록만 본다.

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
