// Ontological Studio — 코드 앱 SDK. 에이전트가 만든 앱은 이것 하나로 온톨로지를 읽는다.
//
//   import { query, fetchClass, theme, onTheme, color } from '/apps/_runtime/og.js'
//   const rows = await query('MATCH (s:Supplier) RETURN s.name AS name LIMIT 10')
//   const logs = await fetchClass('AlarmEvent', { orderBy: '발생시각ms', descending: true })   // 가상 클래스
//
// query 는 읽기 전용 Cypher 다(쓰기 절은 서버가 거절한다). 노드는 속성 객체로 오고 `_labels`·`_id` 가
// 붙는다. 앱은 샌드박스(불투명 origin)에서 돈다 — 쿠키·저장소가 없고 Studio·Platform 화면에 손대지 못한다.
// localStorage·sessionStorage 는 이 탭 안에서만 사는 메모리 저장소로 바뀐다. 테마는 앱을 띄운 화면이 알려 준다.
//
// 값을 바꾸는 일은 온톨로지의 **액션**으로만 한다. act() 가 계획 → 사람의 승인 → 실행 → 결과 → 취소 창을 띄운다.
// 그 창은 앱이 아니라 앱을 띄운 Studio·Platform 화면이 그린다(앱만 따로 열었으면 승인 팝업) — 앱 코드는 승인을 누를 수 없다:
//
//   import { actions, act } from '/apps/_runtime/og.js'
//   const list = await actions('Shipment')                     // 이 클래스에 발행된 액션
//   const out = await act({ class: 'Shipment', action: 'expediteShipment', ids: ['SH-1001'], params: { reason: '…' } })
//   if (out.executed) reload()                                 // 창이 닫히면 돌아온다 — 바뀌었으면 다시 읽는다
//
// 프로젝트의 **Agent**(Studio 「Agent」에서 정의)는 agent() 로 부른다. Studio 에서는 이 프로젝트의 에이전트로,
// Platform 에서는 보는 사람의 이름·권한으로 — 같은 코드로 돈다. act 모드 Agent 는 계획만 세운다:
//
//   import { agents, agent, act } from '/apps/_runtime/og.js'
//   const list = await agents()                                // [{ id, name, description, mode, input_hint }]
//   const out = await agent('risk-analyst', '한빛상사', { context: { 선택: ids } })   // { text, plans, session }
//   await act({ plan: out.plans[0].plan_id })                  // 사람이 확인하며 승인·실행
//   await agent('risk-analyst', '한빛상사', { onText: (t) => { box.textContent = t } })  // 답이 생성되는 대로 보인다

// 샌드박스 문서는 저장소를 읽기만 해도 SecurityError 다 — 앱 코드보다 먼저(og.js 는 앱 모듈이 먼저 불러온다) 메모리 저장소로 바꾼다.
for (const k of ['localStorage', 'sessionStorage']) {
  try { window[k].length } catch {
    const m = new Map()
    const st = { get length() { return m.size }, key: (i) => [...m.keys()][i] ?? null, getItem: (x) => (m.has(String(x)) ? m.get(String(x)) : null),
      setItem: (x, v) => { m.set(String(x), String(v)) }, removeItem: (x) => { m.delete(String(x)) }, clear: () => m.clear() }
    try { Object.defineProperty(window, k, { value: st, configurable: true }) } catch { /* 그대로 */ }
  }
}

// 앱 주소: Studio 데스크톱 /apps/<id>/ → /codeapps/api, Studio 서버 모드·Platform /apps/c/<열쇠>/ → 그 열쇠의 api
const CAP = (location.pathname.match(/^\/apps\/c\/[^/]+\//) || [])[0] || ''
const API = CAP ? `${CAP}api` : '/codeapps/api'
// 데스크톱에서는 어느 앱이 Agent 를 불렀는지 주소로 알린다(사용 이력의 「앱」) — 열쇠 경로는 서버가 열쇠에서 채운다
const APP_ID = CAP ? '' : (location.pathname.match(/^\/apps\/([a-z0-9-]{4,64})\//) || [])[1] || ''

/** 읽기 전용 Cypher → 행 배열. 실패하면 엔진의 메시지로 Error 를 던진다. */
export async function query(cypher, params = {}) {
  const res = await fetch(`${API}/query`, {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify({ cypher, params }),
  })
  let out = {}
  try { out = await res.json() } catch { /* 본문 없음 */ }
  if (!res.ok || out.error) throw new Error(out.error || `HTTP ${res.status}`)
  return out.rows || []
}

/**
 * 가상 클래스(원천 테이블에 바인딩된 클래스 — 그래프에 인스턴스가 없어 query() 로는 0건)의 행 배열.
 * Studio 가 바인딩을 원천 SQL 로 바꿔 읽는다. 속성 이름은 온톨로지 속성(한글일 수 있다).
 *
 *   await fetchClass('AlarmEvent', { orderBy: '발생시각ms', descending: true, limit: 200 })   // 최근 200건
 *   await fetchClass('AlarmEvent', { filters: { 발생시각ms: { gte: Date.now() - 3600e3 } } })  // 범위: gte·gt·lte·lt
 *   await fetchClass('AlarmEvent', { groupBy: ['장비ID'] })    // 묶음마다 한 행 + 건수 `_count`
 */
export async function fetchClass(cls, { filters = {}, limit = 500, orderBy = '', descending = false, groupBy = [] } = {}) {
  const res = await fetch(`${API}/fetch`, {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify({ class: cls, filters, limit, order_by: orderBy, descending, group_by: groupBy }),
  })
  let out = {}
  try { out = await res.json() } catch { /* 본문 없음 */ }
  if (!res.ok || out.error) throw new Error(out.error || `HTTP ${res.status}`)
  return out.rows || []
}

/** 발행된 온톨로지의 클래스·속성·관계 (앱이 스스로 둘러볼 때). */
export async function schema() {
  const res = await fetch(`${API}/schema`)
  if (!res.ok) throw new Error(`HTTP ${res.status}`)
  return res.json()
}

// ── Agent ────────────────────────────────────────────────────────────

/** 이 프로젝트의 Agent 목록 — 지시문은 오지 않는다. */
export async function agents() {
  const res = await fetch(`${API}/agents`)
  if (!res.ok) return []
  return res.json()
}

/**
 * Agent 를 부른다 → { agent, mode, session, text, plans: [{ plan_id, … }], tools }. 수십 초 걸릴 수 있다.
 *   opts.context: 앱이 넘기는 맥락(JSON 으로 4000자 이하) — 선택한 행, 필터 값 등
 *   opts.session: 앞 호출의 session — 같은 대화를 이어 간다(한 대화는 한 번에 하나씩 — 답하는 중이면 code 'busy')
 *   opts.files: Agent 가 직접 읽을 파일 — <input type="file"> 의 File(또는 Blob) 배열. 스캔본·사진(PNG·JPEG·GIF·WebP), PDF, 글(txt·md·csv·json).
 *     3개까지, 하나에 5MB·합쳐 8MB 이하. Agent 가 그림을 보고 글자를 읽는다 — 앱이 글자를 뽑아낼 필요가 없다. 파일이 있으면 input 은 비워도 된다
 *   opts.onText(지금까지의 답, 새 조각): 답이 생성되는 대로 — 주면 끝을 기다리지 않고 받는다. 도구를 부르기 전에 하는 말
 *     (「찾아봅니다」)은 다음 도구 호출에서 새 메시지로 바뀐다 — 끝의 답은 마지막 메시지(out.text)다
 *   opts.onEvent(e): 진행 이벤트 하나하나(AG-UI 모양) — e.type:
 *     RUN_STARTED · TEXT_MESSAGE_START · TEXT_MESSAGE_CONTENT {delta} · TEXT_MESSAGE_END · TOOL_CALL_START {toolCallName, description} · TOOL_CALL_END
 *     CUSTOM {name: 'queued', value: {position}} 다른 사람의 Agent 가 끝나길 기다리는 중 · CUSTOM {name: 'plan', value}
 *     RUN_FINISHED {result} · RUN_ERROR {message, code}
 *   opts.signal: AbortSignal — 멈추면(AbortError) 서버의 Agent 도 멈춘다
 * 실패하면 Error 를 던진다 — e.code: not_found · busy · too_many_requests(바쁨 — 잠시 뒤) · timeout · agent_error …
 */
export async function agent(id, input, { context, session, files, onText, onEvent, signal } = {}) {
  const live = !!(onText || onEvent)
  const sent = files && files.length ? await Promise.all([...files].map(encodeFile)) : null
  const res = await fetch(`${API}/agent${APP_ID ? `?app=${APP_ID}` : ''}`, {
    method: 'POST',
    headers: { 'content-type': 'application/json', ...(live ? { accept: 'text/event-stream' } : {}) },
    body: JSON.stringify({ agent: id, input, ...(context !== undefined ? { context } : {}), ...(session ? { session } : {}), ...(sent ? { files: sent } : {}) }),
    signal,
  })
  const failed = (message, code, status) => Object.assign(new Error(message), { code, status })
  if (!live || !/text\/event-stream/.test(res.headers.get('content-type') || '')) {
    let out = {}
    try { out = await res.json() } catch { /* 본문 없음 */ }
    if (!res.ok || out.error) throw failed(out.error || `HTTP ${res.status}`, out.code, res.status)
    if (live) { // 스트림을 못 하는 서버 — 끝에 한 번에
      if (out.text) onText?.(out.text, out.text)
      onEvent?.({ type: 'RUN_FINISHED', threadId: out.session, result: out })
    }
    return out
  }
  const reader = res.body.pipeThrough(new TextDecoderStream()).getReader()
  let buf = ''; let text = ''; let result = null
  const take = (block) => {
    const data = block.split('\n').filter((l) => l.startsWith('data:')).map((l) => l.slice(5).replace(/^ /, '')).join('\n')
    if (!data) return
    let e
    try { e = JSON.parse(data) } catch { return }
    if (e.type === 'RUN_ERROR') throw failed(e.message, e.code, e.status)
    if (e.type === 'TEXT_MESSAGE_START') text = ''
    if (e.type === 'TEXT_MESSAGE_CONTENT') { text += e.delta; try { onText?.(text, e.delta) } catch (x) { console.error(x) } }
    if (e.type === 'RUN_FINISHED') result = e.result
    try { onEvent?.(e) } catch (x) { console.error(x) }
  }
  for (;;) {
    const { value, done } = await reader.read()
    if (done) break
    buf += value.replace(/\r\n/g, '\n')
    let i
    while ((i = buf.indexOf('\n\n')) >= 0) { const block = buf.slice(0, i); buf = buf.slice(i + 2); take(block) }
  }
  if (buf.trim()) take(buf)
  if (!result) throw failed('Agent 의 답이 중간에 끊겼습니다', 'interrupted', 502)
  return result
}

/** File·Blob → { name, data: base64 } (이미 그 모양이면 그대로) */
async function encodeFile(f, i) {
  if (f && typeof f.data === 'string') return { name: String(f.name || `file-${i + 1}`), data: f.data }
  const bytes = new Uint8Array(await f.arrayBuffer())
  let bin = ''
  for (let at = 0; at < bytes.length; at += 0x8000) bin += String.fromCharCode.apply(null, bytes.subarray(at, at + 0x8000))
  return { name: String(f.name || `file-${i + 1}`), data: btoa(bin) }
}

// 앱을 띄운 화면이 테마를 알려 준다: 주소의 ?theme= 와 postMessage(og/theme). 샌드박스라 Studio 의 저장값은 못 읽는다.
let hostTheme = new URLSearchParams(location.search).get('theme')
function stored() {
  if (hostTheme) return hostTheme
  try { return localStorage.getItem('os-theme') } catch { return null }
}

/** 'light' | 'dark' — Studio 의 설정, 없으면 Studio 의 기본값(dark). */
export function theme() {
  const t = stored()
  return t === 'light' ? 'light' : 'dark'
}

const listeners = new Set()
function apply() {
  const t = theme()
  if (document.documentElement.dataset.theme !== t) {
    document.documentElement.dataset.theme = t
    for (const fn of listeners) { try { fn(t) } catch (e) { console.error(e) } }
  }
}

/** 테마가 바뀌면 불린다 — 차트처럼 색을 직접 칠한 것을 다시 그릴 때. 해제 함수를 돌려준다. */
export function onTheme(fn) {
  listeners.add(fn)
  return () => listeners.delete(fn)
}

/** og.css 의 색 토큰 값 (예: color('accent')). 캔버스 차트에 넘길 때 쓴다. */
export function color(name) {
  return getComputedStyle(document.documentElement).getPropertyValue(`--og-${name}`).trim()
}

// ── 앱 키 ────────────────────────────────────────────────────────────
// 앱이 쓰는 바깥 서비스의 키(지도 키, 브라우저용 SDK 키 …). 앱은 og-needs.json 에 필요한 키의 이름만 적고, 값은 사람이
// Studio 의 앱 화면(「키」)에서 넣는다. Studio 가 앱 폴더의 og-keys.json 에 쓰고, 발행하면 앱 파일과 함께 Platform 으로
// 간다 — 앱 코드에는 키가 없다. 앱이 읽는 값은 앱을 보는 브라우저도 읽는다: 도메인에 묶는 브라우저용 키만 넣는다.
let keysConf = null
function keysConfig() {
  if (!keysConf) {
    keysConf = fetch(new URL('og-keys.json', document.baseURI), { cache: 'no-store' })
      .then((r) => (r.ok ? r.json() : {}))
      .then((c) => Object.fromEntries((Array.isArray(c && c.keys) ? c.keys : [])
        .filter((k) => k && typeof k.name === 'string' && typeof k.value === 'string').map((k) => [k.name, k.value])))
      .catch(() => ({}))
  }
  return keysConf
}

/** Studio 앱 화면에서 넣어 둔 키 값(없으면 ''). 이름은 og-needs.json 에 적은 name */
export async function appKey(name) {
  const keys = await keysConfig()
  return keys[name] || ''
}

// ── 지도 ─────────────────────────────────────────────────────────────
// 키 이름 vworld — 있으면 VWorld 정식 주소, 없으면 키 없이 받는 주소로 그린다.
const VWORLD = { vworld: ['Base', 'png'], 'vworld-white': ['white', 'png'], 'vworld-midnight': ['midnight', 'png'],
  'vworld-satellite': ['Satellite', 'jpeg'], 'vworld-hybrid': ['Hybrid', 'png'] }
// CARTO 바탕 — 키 이름 carto. [스타일, 키가 없을 때 대신 쓸 VWorld 바탕]
const CARTO = { 'carto-light': ['light_all', 'vworld-white'], 'carto-dark': ['dark_all', 'vworld-midnight'],
  'carto-voyager': ['rastertiles/voyager', 'vworld'] }
const VWORLD_ATTR = '&copy; <a href="https://www.vworld.kr" target="_blank" rel="noopener">VWorld</a> (국토교통부)'

/**
 * 바탕 지도 하나의 타일 주소와 Leaflet 옵션 → { url, options, keyed }.
 * vworld(일반)·vworld-white·vworld-midnight·vworld-satellite·vworld-hybrid(위성 위 라벨)·osm
 * carto-light·carto-dark·carto-voyager — 앱 키 carto 가 있을 때(없으면 VWorld 로 대신, fallback: true)
 * 직접 그리는 앱(Leaflet 없이 <img>)은 url 의 {s}·{r} 을 바꿔 쓴다: {s} → a~d, {r} → '' 또는 '@2x'
 */
export async function mapTiles(name = 'vworld') {
  if (VWORLD[name]) {
    const [layer, ext] = VWORLD[name]
    const key = await appKey('vworld')
    const url = key
      ? `https://api.vworld.kr/req/wmts/1.0.0/${encodeURIComponent(key)}/${layer}/{z}/{y}/{x}.${ext}`
      : `https://xdworld.vworld.kr/2d/${layer}/service/{z}/{x}/{y}.${ext}`
    // 키는 발급 때 등록한 서비스 URL(도메인)에 묶인다 — 키를 쓸 때는 타일 요청에 출처(origin)만 싣는다. 앱 문서는
    // no-referrer 로 내보내지고(Platform), 경로 전체는 싣지 않는다(Platform 앱 주소에는 앱 열쇠가 들어 있다).
    return { url, keyed: !!key, options: { maxZoom: 19, attribution: VWORLD_ATTR, ...(key ? { referrerPolicy: 'origin' } : {}) } }
  }
  if (CARTO[name]) {
    const [style, fallback] = CARTO[name]
    const key = await appKey('carto')
    // 키가 없으면 CARTO 타일에 「API KEY REQUIRED」가 찍힌다 — 그때는 비슷한 VWorld 바탕으로 대신 그린다
    if (!key) return { ...(await mapTiles(fallback)), fallback: true }
    return { url: `https://{s}.basemaps.cartocdn.com/${style}/{z}/{x}/{y}{r}.png?key=${encodeURIComponent(key)}`, keyed: true,
      options: { maxZoom: 20, subdomains: 'abcd', referrerPolicy: 'origin',
        attribution: '&copy; <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap</a> contributors &copy; <a href="https://carto.com/attributions" target="_blank" rel="noopener">CARTO</a>' } }
  }
  if (name === 'osm') {
    return { url: 'https://tile.openstreetmap.org/{z}/{x}/{y}.png', keyed: false,
      options: { maxZoom: 19, attribution: '&copy; <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap</a> contributors' } }
  }
  throw new Error(`모르는 바탕 지도입니다: ${name} (vworld · vworld-white · vworld-midnight · vworld-satellite · vworld-hybrid · carto-light · carto-dark · carto-voyager · osm)`)
}

/** Leaflet 바탕 지도 레이어 — index.html 이 /apps/_runtime/leaflet/leaflet.js 를 불러 전역 L 이 있어야 한다 */
export async function mapLayer(name = 'vworld', options = {}) {
  if (!window.L) throw new Error('Leaflet 이 없습니다 — index.html 에 /apps/_runtime/leaflet/leaflet.js 를 넣으세요.')
  const t = await mapTiles(name)
  return window.L.tileLayer(t.url, { ...t.options, ...options })
}

apply()
window.addEventListener('storage', (e) => { if (e.key === 'os-theme') apply() })

// ── 앱을 띄운 화면(호스트)과의 약속 — postMessage ──────────────────────
//   앱 → 호스트  og/hello                       나 여기 있다(호스트가 og/host 로 답한다)
//   호스트 → 앱  og/host {version} · og/theme {theme}
//   앱 → 호스트  og/act.request {id, request}   승인 창을 그려 달라
//   호스트 → 앱  og/act.result {id, result}     창이 닫혔다 — { executed, cancelled, plan, run }
// 호스트가 없으면(앱만 따로 연 탭) 승인 팝업 /apps/_approve/ 이 같은 og/act.result 를 보낸다.
let host = false
const waiting = new Map() // id → { from, resolve }
const embedded = window.parent !== window
window.addEventListener('message', (e) => {
  const d = e.data
  if (!d || typeof d !== 'object') return
  if (embedded && e.source === window.parent) {
    if (d.type === 'og/host') host = true
    else if (d.type === 'og/theme' || d.type === 'ogp-theme') { hostTheme = d.theme === 'light' ? 'light' : 'dark'; apply() }
  }
  if (d.type === 'og/act.result' && waiting.has(d.id) && waiting.get(d.id).from === e.source) {
    const w = waiting.get(d.id)
    waiting.delete(d.id)
    w.resolve(d.result || { executed: false, cancelled: false, plan: null, run: null })
  }
})
if (embedded) window.parent.postMessage({ type: 'og/hello', version: 1 }, '*')


// ── 액션 ─────────────────────────────────────────────────────────────
// 앱은 업무 시스템을 직접 부르지 않는다. Studio 의 액션 경로(채팅의 계획 카드와 같은 길)로만:
// 계획(dry-run — 대상마다 정책이 허용·거부) → 사람의 승인 → 실행 → 취소(보상, 역순).

async function call(path, init) {
  const res = await fetch(`${API}/act${path}`, init && { ...init, headers: { 'content-type': 'application/json' } })
  let out = {}
  try { out = await res.json() } catch { /* 본문 없음 */ }
  if (!res.ok) {
    const d = out.detail || out
    throw new Error((d && (d.message || d.error)) || out.error || `HTTP ${res.status}`)
  }
  return out
}

/** 발행된 액션 — 클래스를 주면 그 클래스 것만. 액션 실행기가 없으면 빈 배열. */
export async function actions(className) {
  try { return await call(`/actions${className ? `?class=${encodeURIComponent(className)}` : ''}`) } catch { return [] }
}

/**
 * 액션 하나를 사람이 확인하며 실행하는 창을 띄운다.
 *   opts: { class, action, ids?: [대상 키 값…] | where?: [{prop, op, value}], params?: {…}, title? }
 *   또는 { plan: 계획 id } — Agent 가 세운 계획을 열어 승인·실행만 한다.
 *   ids 는 그 액션의 key_property 값이다(예: 선적 번호). 둘 다 없으면 정책이 모든 인스턴스를 거른다.
 * 창은 앱을 띄운 화면이 그리고(앱만 따로 열었으면 팝업 — 버튼 클릭 안에서 불러야 막히지 않는다),
 * 닫히면 { executed, cancelled, plan, run } 로 끝난다. 승인·실행·취소는 그 창에서 사람만 한다.
 */
export function act(opts) {
  const o = opts || {}
  // 창에 넘기는 것은 이 값들뿐(JSON) — 함수·DOM 은 건너가지 못한다
  const request = JSON.parse(JSON.stringify(o.plan ? { plan: String(o.plan), title: o.title }
    : { class: o.class, action: o.action, ids: o.ids, where: o.where, params: o.params, title: o.title }))
  const id = `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`
  const none = (error) => ({ executed: false, cancelled: false, plan: null, run: null, ...(error ? { error } : {}) })
  return new Promise((resolve) => {
    if (host) {
      waiting.set(id, { from: window.parent, resolve })
      window.parent.postMessage({ type: 'og/act.request', id, request }, '*')
      return
    }
    const hash = encodeURIComponent(JSON.stringify({ id, request, cap: CAP, theme: theme() }))
    const w = window.open(`/apps/_approve/#${hash}`, `og-act-${id}`, 'popup,width=780,height=680')
    if (!w) return resolve(none('승인 창(팝업)이 막혔습니다 — 이 사이트의 팝업을 허용하거나, Studio·Platform 화면 안에서 앱을 여세요.'))
    waiting.set(id, { from: w, resolve })
    // 결과 없이 창을 닫았으면 아무 일도 없었던 것이다
    const t = setInterval(() => {
      if (!w.closed) return
      clearInterval(t)
      setTimeout(() => { if (waiting.has(id)) { waiting.delete(id); resolve(none()) } }, 300)
    }, 500)
  })
}
