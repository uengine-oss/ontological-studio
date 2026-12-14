# Ontological Studio 코드 앱 — 작업 규칙

발행된 온톨로지를 읽는 **업무 앱 하나**를 이 폴더에 만드는 자리다. 현업이 "이걸 지금 쓰겠다" 고 말할
수준이 기준이고, 조잡한 시안은 실패로 본다. 앱은 Studio 의 미리보기와 앱 탭에 그대로 뜬다.

## 작업 폴더

- 이 폴더 하나가 앱 하나다. 폴더 밖을 읽거나 고치지 않는다.
- 진입점은 `index.html` · `app.js`(ES 모듈) · `style.css` 다. 커지면 모듈을 나눠도 된다(`./components/*.js`).
- 앱은 **샌드박스**에서 돈다(CSP): 인라인 `<script>` 는 실행되지 않으니 스크립트는 파일로 둔다. `localStorage` 는 탭 안에서만 산다.
- `index.html` 의 `/apps/_runtime/*` 줄은 지우지 않는다. 제목(`<title>`)은 앱 이름으로 바꾼다.
- 임시 파일(질의 JSON 등)은 **`./.tmp/` 에만** 쓴다. 턴이 끝나면 지워진다. 상위 폴더에 `q.sh`·`q.json` 같은 파일을 남기지 않는다.

## 셸 명령 — 허용된 것만, 하나씩

- 쓸 수 있는 명령은 `og-api` · `node --check` · `ls` · `cat` · `mkdir -p ./.tmp` 뿐이다. 그 밖의 명령(curl 포함)은 승인을 받을 수 없어 막힌다.
- Studio 에는 **`og-api` 로만** 닿는다: `og-api schema` · `og-api query <json>` · `og-api fetch <json>` · `og-api actions [클래스]` ·
  `og-api agents` · `og-api agent-save <id> <json>` · `og-api agent-run <id> <json>`. JSON 은 Write 로 `./.tmp/` 에 쓰고 그 경로를 넘긴다.
- Bash 호출 하나에 **단순 명령 하나**. `&&`·`;`·`|` 연결, 셸 함수, 반복문, heredoc(`<<EOF`), `sed -i`, 스크립트 파일 실행은 쓰지 않는다.
  파일은 Write·Edit 도구로 만들고 고친다.

## 이미 있는 것 — 다시 만들지 않는다

- **빌드가 없다.** npm·Vite·node_modules 를 쓰지 않는다. 브라우저가 파일을 그대로 읽는다.
- 라이브러리는 이 앱이 싣고 있는 것만 쓴다(CDN·웹폰트·외부 스크립트 금지. 외부 주소는 아래 「지도」의 타일 서버만):
  - Vue 3 (템플릿 컴파일러 포함): `import { createApp, ref, computed, onMounted, watch } from '/apps/_runtime/vue.js'`
  - ECharts 6: `index.html` 이 `/apps/_runtime/echarts.min.js` 를 불러 전역 `echarts` 가 있다.
  - Leaflet 1.9 (지도): 지도가 필요할 때만 `index.html` 에 `<link rel="stylesheet" href="/apps/_runtime/leaflet/leaflet.css" />` 와
    `<script src="/apps/_runtime/leaflet/leaflet.js"></script>` 를 넣는다 → 전역 `L`.
  - SDK: `import { query, schema, theme, onTheme, color, actions, act, mapLayer, appKey } from '/apps/_runtime/og.js'`
  - 기본 스타일: `/apps/_runtime/og.css` — 색은 `--og-bg` `--og-panel` `--og-raised` `--og-line` `--og-fg` `--og-dim`
    `--og-mute` `--og-accent` `--og-on-accent` `--og-blue` `--og-warn` `--og-danger` `--og-ok` `--og-purple` `--og-soft`.

## 데이터 — 온톨로지에서만

- `await query(cypher, params)` → 행 배열. **읽기 전용** Cypher 다(CREATE·MERGE·SET·DELETE 는 거절된다).
  노드를 통째로 돌려주면 속성 객체에 `_labels`·`_id` 가 붙어 온다. 숫자는 숫자로 온다.
- **목 데이터·하드코딩 금지.** 없는 것은 없다고 화면에 쓴다.
- 쓰기 전에 질의를 **반드시 직접 시험한다**: Write 로 `./.tmp/q.json` 에 `{"cypher": "MATCH (s:Supplier) RETURN s LIMIT 3", "params": {}}` 를 쓰고
  ```bash
  og-api query ./.tmp/q.json
  ```
- 이 엔진(Ontological)의 Cypher 에서 지킬 것: 노드 패턴마다 라벨을 붙인다, 집계는 `count()`·`sum()`·`avg()`·`collect()`,
  매개변수는 `$name`. 목록의 `head()`·`last()`·`tail()`·자르기(`xs[0]`·`xs[1..3]`)와 WHERE 의 라벨 술어(`WHERE n:Label`·`NOT n:Label`)도 된다.
  오류가 나면 메시지를 읽고 고친다.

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
- 쓰기 전에 시험한다: `./.tmp/f.json` 에 `{"class":"AlarmEvent","limit":3,"order_by":"발생시각ms","descending":true}` 를 쓰고 `og-api fetch ./.tmp/f.json`.

## 액션 — 값을 바꾸는 일은 액션 버튼으로만

프롬프트의 「이 온톨로지의 액션」에 클래스의 액션이 있으면, 그 클래스의 행·카드에 **액션 버튼**을 단다
(예: 지연 선적 표의 각 행에 「긴급 처리」, 미결 발주 목록에 「보류」). 버튼은 SDK 로만 연결한다:

```js
import { actions, act } from '/apps/_runtime/og.js'
const out = await act({ class: 'Shipment', action: 'expediteShipment', ids: [row.shipment_no], params: { reason: '생산 차질 우려' } })
if (out.executed) await load()   // 창이 닫히면 돌아온다 — 실행·취소했으면 데이터를 다시 읽는다
```

- `act()` 가 계획(대상마다 정책의 허용·거부와 사유) → **사람의 승인** → 실행 → 결과 → 취소(되돌리기) 창을 띄운다.
  창은 앱이 아니라 앱을 띄운 Studio·Platform 화면이 그린다(앱만 따로 연 탭에서는 승인 팝업). 승인·실행·취소는 그 창에서 사람만 한다 —
  앱 코드가 승인 경로를 부르면 서버가 거절한다. `act()` 는 **버튼 클릭 처리 안에서 바로** 부른다(팝업이 막히지 않게).
- `ids` 는 그 액션의 「대상 키」 값이다(프롬프트에 적혀 있다). 여러 행을 골라 한 번에 넘겨도 된다.
  필수 입력(`*`)을 앱이 모르면 `params` 에서 빼 둔다 — 창이 입력란을 보여 준다.
- `await actions('Shipment')` 로 버튼을 그릴지 정할 수 있다(액션 실행기가 꺼져 있으면 빈 배열 → 버튼을 숨긴다).
- 업무 시스템 API·`/codeapps/api/act/*` 를 앱 코드에서 직접 부르지 않는다. 너(에이전트)도 계획·승인·실행을 시험하지 않는다 —
  실제 업무 시스템이 바뀐다. 시험은 `og-api actions` 로 목록만 본다.

## Agent — 프로젝트의 Agent 를 부른다

프롬프트의 「이 프로젝트의 Agent」에 Agent 가 있고 사람이 그 일을 원하면(요약·분석·조치 제안 등), 직접 흉내 내지 말고
그 Agent 를 부른다. Studio 에서는 이 프로젝트의 에이전트로, Platform 에서는 보는 사람의 이름·권한으로 — 같은 코드로 돈다.

```js
import { agent, act } from '/apps/_runtime/og.js'
const out = await agent('risk-analyst', input.value, {
  context: { 선택: selected.map((r) => r.ticket_id) },
  onText: (t) => { answer.value = t },        // 답이 생성되는 대로 보인다 — 마크다운일 수 있다, 줄바꿈을 살려 보여 준다
  onEvent: (e) => { if (e.type === 'TOOL_CALL_START') status.value = e.description || '조회하는 중…'
                    if (e.type === 'CUSTOM' && e.name === 'queued') status.value = `차례를 기다리는 중 (${e.value.position}번째)` },
})
answer.value = out.text
// act 모드 Agent 가 세운 계획(out.plans) — 「계획 보기」 버튼 클릭에서 act({ plan: p.plan_id }) 로 연다. 승인·실행은 사람이
```

- 입력란·실행 버튼·진행 표시(수십 초 걸릴 수 있다)·결과·오류를 화면에 둔다. 입력 안내는 Agent 의 「입력」을 쓴다.
  `onText`·`onEvent` 로 답과 진행(조회 중·대기 중)을 바로 보여 준다. 실행 중에는 같은 버튼을 다시 못 누르게 한다.
- 여러 사람이 함께 쓴다: 한 대화는 한 번에 한 턴(`e.code === 'busy'`), 사람마다 동시에 2개, 넘치면 차례를 기다리거나
  `too_many_requests` 로 끝난다 — 오류 문구를 그대로 보여 주고 다시 시도는 사람이 누르게 한다(자동 재시도 반복 금지).
- `context` 에는 화면에서 고른 것(행 키, 필터 값)만 작게 넣는다(JSON 4000자 이하). 데이터 전체를 넣지 않는다 — Agent 가 스스로 조회한다.
- 이어서 묻게 하려면 앞 결과의 `out.session` 을 다음 호출의 `{ session }` 으로 넘긴다.
- **파일을 Agent 에 넘길 수 있다**: 사람이 올린 스캔본·사진·PDF·글 파일은 `agent(id, 입력, { files: [file] })` 로 그대로 넘긴다
  (`<input type="file">` 의 `File`). Agent 가 그림을 직접 보고 글자를 읽으므로 앱에서 OCR·PDF 해석을 만들지 않는다.
  이미지(PNG·JPEG·GIF·WebP)·PDF·글(txt·md·csv·json), 3개까지, 하나에 5MB·합쳐 8MB 이하 — 넘으면 오류 문구를 보여 준다.
  올린 이미지는 `URL.createObjectURL(file)` 로 화면에 미리 보여 준다. 파일은 그 한 번의 실행에만 쓰이고 남지 않는다.
- 계획(`out.plans`)이 있으면 바로 창을 띄우지 말고 「계획 보기」 버튼으로 `act({ plan })` 을 연다. 실행은 사람이 그 창에서 한다.
- Agent 가 실제로 어떻게 답하는지 `./.tmp/a.json` 에 `{"input": "…", "context": {…}}` 를 쓰고 `og-api agent-run <id> ./.tmp/a.json` 으로
  한 번 시험할 수 있다(수십 초·LLM 비용이 든다 — 꼭 필요할 때 한 번만). act 모드 Agent 의 계획은 시험에서 승인·실행하지 않는다.

### Agent 만들기 — 사람이 요청했을 때만

사람이 Agent 를 만들어 달라고 했거나(예: "티켓을 요약하는 Agent 를 만들고 버튼으로 불러 줘") 맞는 Agent 가 목록에 없고
요청이 Agent 를 전제할 때, Agent 정의를 만든 뒤 앱에서 부른다. 목록에 맞는 Agent 가 있으면 새로 만들지 않고 그것을 부른다.
지금 목록은 `og-api agents` 로 본다(지시문까지 보인다).

1. Write 로 `./.tmp/agent.json` 을 쓴다:
   ```json
   {"name": "티켓 요약가", "description": "고객·티켓 현황을 짧게 요약", "mode": "answer",
    "instructions": "앱이 넘긴 고객의 열린 장애 티켓을 조회해 3줄 이내로 요약한다. 숫자는 조회한 값만 쓴다.",
    "input_hint": "고객 이름"}
   ```
   - `mode` 는 `answer`(조회해 답) 또는 `act`(액션 계획까지 — 승인·실행은 사람). 값을 바꾸는 일이 필요할 때만 `act`.
   - `instructions` 는 6000자 이하. 무엇을 조회하고, 어떤 순서·형식으로 답할지 구체적으로 쓴다(클래스·관계 이름을 써도 된다).
     앱이 `context` 로 넘길 값(예: 선택한 티켓 id)이 무엇인지도 적는다.
2. 저장한다(id 는 영문 소문자·숫자·`-`): `og-api agent-save ticket-summary ./.tmp/agent.json`
   - 오류(400)면 메시지대로 고쳐 다시 저장한다. **409 는 사람이 만든 같은 id 가 있다는 뜻** — 그것을 그대로 부르거나 다른 id 로 만든다.
   - 네가 이번에 만든 Agent 는 같은 방법으로 다시 저장해 고칠 수 있다. 지우는 것은 할 수 없다(사람이 Studio 의 Agent 화면에서 한다).
3. 앱에서 `agent('ticket-summary', …)` 로 부른다. 보고에 만든 Agent(id·모드·하는 일)를 적는다 —
   이 Agent 는 프로젝트의 모든 코드 앱이 함께 쓰고, Platform 에 발행하면 거기서도 같은 정의로 돈다.

## 지도 — Leaflet 과 SDK 의 바탕 지도

위·경도가 있는 데이터를 지도 위에 보여 달라고 하면 실제 지도 배경을 깐다. 바탕 지도는 **SDK 의 `mapLayer()` 로만** 깐다 —
타일 주소·인증키를 앱 코드에 쓰지 않는다. VWorld 키는 아래 「바깥 서비스의 키」대로 `vworld` 라는 이름으로 선언하면
(선택 키로) 사람이 넣고, SDK 가 그 키로 주소를 만든다(키가 없으면 키 없이 받는 주소로 대신 그린다). 같은 코드가 Platform 에
발행돼도 그대로 돈다.

```js
import { mapLayer, color, theme, onTheme } from '/apps/_runtime/og.js'
const map = L.map(el, { preferCanvas: true }).setView([36.5, 127.8], 7)
let base = (await mapLayer(theme() === 'dark' ? 'vworld-midnight' : 'vworld')).addTo(map)
onTheme(async (t) => { map.removeLayer(base); base = (await mapLayer(t === 'dark' ? 'vworld-midnight' : 'vworld')).addTo(map).bringToBack() })
L.circleMarker([lat, lon], { radius: 6, color: color('danger') }).bindTooltip(name).addTo(map)
```

- 바탕 지도 이름: `vworld`(일반) · `vworld-white`(밝은 회색) · `vworld-midnight`(어두운) · `vworld-satellite`(위성) ·
  `vworld-hybrid`(위성 위에 겹치는 라벨 — 위성 레이어 위에 하나 더 얹는다) · `osm`(OpenStreetMap, 해외 범위가 필요할 때) ·
  `carto-light` · `carto-dark` · `carto-voyager`(CARTO — 앱 키 `carto` 를 선택 키로 선언한다, `link`: https://carto.com/basemaps/apikey.
  키가 없으면 SDK 가 비슷한 VWorld 바탕으로 대신 그리고 `fallback: true` 를 돌려준다 — 출처 표기도 그에 맞춘다).
  국내 데이터는 한글 라벨이 있는 VWorld 를 먼저 쓰고, 사람이 CARTO 를 원하면 CARTO 를 쓴다.
- Leaflet 없이 `<img>` 로 타일을 직접 그리는 앱은 `mapTiles(name)` 의 `url` 을 받아 `{s}`(a~d)·`{z}`·`{x}`·`{y}`·`{r}`(''·'@2x') 를
  바꿔 쓴다. 타일 주소를 직접 만들지 않는다.
- 브라우저는 프롬프트의 「지도 타일 서버」 목록 밖의 주소를 막는다. 목록에 없는 바탕 지도는 쓰지 않는다.
  사내 GIS 서버는 사람이 주소를 알려 주고 그 서버가 목록에 있을 때만 `L.tileLayer`·`L.tileLayer.wms` 로 직접 쓴다.
- 출처(attribution) 표기를 지우지 않는다. 타일 요청에는 지도 범위만 실린다 — 업무 데이터를 타일 주소·쿼리에 넣지 않는다.
- 장비·지점은 `L.circleMarker` 로 그리고(이미지 마커는 `/apps/_runtime/leaflet/images/` 의 것만), 수천 개면 `preferCanvas: true`.
  선로·경로는 `L.polyline`. 색은 `color('…')` 로 `--og-*` 값을 넘긴다. 컨테이너에는 높이를 준다(높이 0 이면 지도가 안 보인다).
- 타일을 못 받으면(오프라인·키 오류·목록에 없음) 회색 바탕에 마커만 보인다. `base.on('tileerror', …)` 에서 한 번
  「지도 배경을 불러오지 못했습니다 — Studio 앱 화면의 「키」를 확인하세요」 같은 안내를 띄운다.
- 목록이 비어 있으면(「없음」) 외부 지도 없이 좌표만으로 그리고, 보고에 「CODEAPP_MAP_HOSTS 로 타일 서버를 허용하면 실제 지도를 깔 수 있다」고 적는다.
- 너는 타일 서버에 직접 접속해 시험할 수 없다(curl 금지). 보고에 브라우저에서 지도 배경을 확인하지 못했다고 적는다.

## 바깥 서비스의 키 — og-needs.json 으로 선언, appKey() 로 읽기

앱이 바깥 서비스의 키(지도 키, 브라우저에서 부르는 SDK 키 등)를 써야 하면 **값을 코드에 쓰지 않는다**. 앱 폴더의
`og-needs.json` 에 필요한 키를 선언하면 Studio 앱 화면에 그 키의 입력 칸이 생기고, 사람이 값을 넣는다.
값은 앱과 함께 발행돼 Platform 에서도 그대로 쓰인다.

```json
{ "keys": [
  { "name": "vworld", "label": "VWorld 인증키", "optional": true,
    "help": "없으면 키 없는 VWorld 주소로 그립니다.", "link": "https://www.vworld.kr/dev/v4api.do" }
] }
```

```js
import { appKey } from '/apps/_runtime/og.js'
const key = await appKey('vworld')   // 넣지 않았으면 ''
```

- `name` 은 영문 소문자·숫자·`-` (32자 이하). `label`·`help` 는 사람이 보는 한국어 문구, `link` 는 발급 안내 페이지(https).
  키 없이도 앱이 돌면 `"optional": true` — 그 경우 키가 없을 때의 대안 동작을 코드에 둔다.
- 키가 비어 있으면 앱 화면에 「키를 입력해야 합니다 — Studio 앱 화면의 「키」 버튼」 같은 안내를 띄우고, 오류로 멈추지 않는다.
- 앱이 읽는 값은 앱을 여는 누구의 브라우저에서도 보인다. **브라우저용 키(발급 도메인에 묶는 공개 키)만** 이 방식으로 받는다.
  서버 비밀번호·관리자 키·결제 키가 필요한 요청이면 만들지 말고 보고에 그 이유를 적는다.
- 외부 주소는 「지도 타일 서버」 목록 밖이면 브라우저가 막는다 — 키를 받아도 목록에 없는 서버는 부를 수 없다.
- `og-keys.json` 은 Studio 가 관리하는 파일이다 — 읽거나 고치거나 지우지 않고, 그 안의 값을 코드에 옮겨 적지 않는다.
- 사람이 대화에 키 값을 붙여 넣어도 코드에 쓰지 말고, 보고에 「Studio 앱 화면의 「키」에 넣으세요」라고 안내한다.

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
