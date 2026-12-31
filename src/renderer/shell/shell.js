'use strict'
// Shell page: the tab strip (in the title bar) and the home launcher.
// Tabs live in the main process (src/main/tabs.js); this page draws them and asks
// for changes through window.liteShell (preload). The home reads the same /api the
// Studio tabs use — this page is served from the same origin.
const S = window.liteShell
// server mode (src/server/index.js): this page is the home in a plain browser — no tab strip, no
// preload; projects go through /app/projects, and pages open in this browser tab
const WEB = !S
if (WEB) document.body.classList.add('web')

const ICONS = {
  home: '<path d="M4 10.5L12 4l8 6.5"/><path d="M6.5 9v10.5h11V9"/><path d="M10 19.5v-5h4v5"/>',
  build: '<circle cx="6" cy="6" r="2.4"/><circle cx="18" cy="6" r="2.4"/><circle cx="12" cy="18" r="2.4"/><path d="M8.4 6h7.2M7.1 8.1l3.8 7.8M16.9 8.1l-3.8 7.8"/>',
  act: '<path d="M20 14.5a2 2 0 0 1-2 2H9l-5 4V5.5a2 2 0 0 1 2-2h12a2 2 0 0 1 2 2z"/><path d="M8.5 8.5h7M8.5 12h4.5"/>',
  board: '<rect x="3.5" y="3.5" width="7" height="9" rx="1.5"/><rect x="13.5" y="3.5" width="7" height="5" rx="1.5"/><rect x="13.5" y="11.5" width="7" height="9" rx="1.5"/><rect x="3.5" y="15.5" width="7" height="5" rx="1.5"/>',
  quality: '<path d="M12 3l7 3v5.2c0 4.4-2.9 8.1-7 9.8-4.1-1.7-7-5.4-7-9.8V6z"/><path d="M9 12l2.2 2.2L15.5 10"/>',
  datasources: '<ellipse cx="12" cy="6" rx="7" ry="3"/><path d="M5 6v6c0 1.7 3.1 3 7 3s7-1.3 7-3V6"/><path d="M5 12v6c0 1.7 3.1 3 7 3s7-1.3 7-3v-6"/>',
  systems: '<path d="M9 2.5v5M15 2.5v5"/><path d="M6.5 7.5h11v3.5a5.5 5.5 0 0 1-11 0z"/><path d="M12 16.5v5"/>',
  browser: '<rect x="3" y="4" width="18" height="16" rx="2.2"/><path d="M7 9.5l3 2.5-3 2.5M12.5 15h4.5"/>',
  node: '<circle cx="12" cy="12" r="6.5"/><circle cx="12" cy="12" r="2"/>',
  gear: '<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.6 1.6 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.6 1.6 0 0 0-1.8-.3 1.6 1.6 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.6 1.6 0 0 0-1-1.5 1.6 1.6 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.6 1.6 0 0 0 .3-1.8 1.6 1.6 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.6 1.6 0 0 0 1.5-1 1.6 1.6 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.6 1.6 0 0 0 1.8.3H9a1.6 1.6 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.6 1.6 0 0 0 1 1.5 1.6 1.6 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.6 1.6 0 0 0-.3 1.8V9a1.6 1.6 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.6 1.6 0 0 0-1.5 1z"/>',
  clock: '<circle cx="12" cy="12" r="8.5"/><path d="M12 7.5V12l3 2"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  close: '<path d="M6 6l12 12M18 6L6 18"/>',
  window: '<rect x="3.5" y="5" width="17" height="14" rx="2"/><path d="M3.5 9h17"/><path d="M14 13.5h3.5M15.75 11.75v3.5"/>',
  sun: '<circle cx="12" cy="12" r="4"/><path d="M12 2.5v2M12 19.5v2M2.5 12h2M19.5 12h2M5.3 5.3l1.4 1.4M17.3 17.3l1.4 1.4M5.3 18.7l1.4-1.4M17.3 6.7l1.4-1.4"/>',
  moon: '<path d="M20 14.2A8 8 0 0 1 9.8 4a8 8 0 1 0 10.2 10.2z"/>',
  search: '<circle cx="11" cy="11" r="6.5"/><path d="M16 16l4.5 4.5"/>',
  arrow: '<path d="M7 17L17 7M9 7h8v8"/>',
  folder: '<path d="M3.5 7.5a2 2 0 0 1 2-2h4l2 2.5h7a2 2 0 0 1 2 2v7.5a2 2 0 0 1-2 2h-13a2 2 0 0 1-2-2z"/>',
  logs: '<path d="M6 3.5h8.5L19 8v12.5H6z"/><path d="M14 3.5V8h5M9 12h7M9 15.5h7M9 19h4"/>',
  dot: '<circle cx="12" cy="12" r="2.5"/>',
  project: '<path d="M12 3.5l8.5 4.25L12 12 3.5 7.75z"/><path d="M3.5 12L12 16.25 20.5 12"/><path d="M3.5 16.25L12 20.5l8.5-4.25"/>',
  check: '<path d="M5 12.5l4.5 4.5L19 7.5"/>',
  edit: '<path d="M4 20h4L19 9l-4-4L4 16z"/><path d="M13.5 6.5l4 4"/>',
  trash: '<path d="M4.5 7h15M9.5 7V4.5h5V7M6.5 7l1 13h9l1-13"/>',
  chev: '<path d="M7 10l5 5 5-5"/>',
}
const icon = (n, cls = 'ic') => `<svg class="${cls}" viewBox="0 0 24 24" aria-hidden="true">${ICONS[n] || ICONS.dot}</svg>`
const esc = (s) => String(s ?? '').replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[c])
const $ = (id) => document.getElementById(id)

const C = { teal: '#18b6a0', blue: '#4c8bf5', amber: '#e0a33e', violet: '#8d8ff5', pink: '#e06c9f', green: '#3fbf86', slate: '#93a1b3' }
const VIEW_LABEL = { build: '온톨로지 구축', act: '질의·액션', board: '앱 빌더', quality: '품질 검수', datasources: '데이터소스', systems: '시스템 등록', browser: 'Ontological Portal' }
const LABEL_VIEW = Object.fromEntries(Object.entries(VIEW_LABEL).map(([k, v]) => [v, k]))

const CARDS = [
  { title: '온톨로지 구축', desc: '문서와 데이터소스에서 클래스·관계를 만듭니다.', icon: 'build', c: 'teal', target: { kind: 'studio', view: 'build' }, llm: true },
  { title: '질의·액션', desc: '온톨로지에 묻고, 지시하면 액션을 계획·실행합니다.', icon: 'act', c: 'blue', target: { kind: 'studio', view: 'act' }, llm: true },
  { title: '데이터소스', desc: '원천 DB 를 연결하고 가상 노드로 노출합니다.', descNeo4j: '원천 DB를 연결하고 테이블을 조회합니다.', icon: 'datasources', c: 'amber', target: { kind: 'studio', view: 'datasources' } },
  { title: 'Ontological Portal', desc: 'Cypher 콘솔 · 스키마 지도 · 시점 조회.', icon: 'browser', c: 'green', target: { kind: 'portal' } },
  { title: '앱 빌더', desc: '대시보드나 코드 앱을 말로 만듭니다.', icon: 'board', c: 'violet', target: { kind: 'studio', view: 'board' } },
  { title: '품질 검수', desc: '구축이 남긴, 사람이 판단할 것.', icon: 'quality', c: 'pink', target: { kind: 'studio', view: 'quality' } },
  { title: '시스템 등록', desc: '키네틱 액션이 부를 서비스.', icon: 'systems', c: 'slate', target: { kind: 'studio', view: 'systems' }, kinetic: true },
  { title: '설정', desc: 'studio.env — 에이전트 · LLM 키.', icon: 'gear', c: 'slate', action: 'settings' },
]
const FILTERS = [
  { key: 'all', label: '전체', side: '최근 항목', icon: 'clock' },
  { key: 'schema', label: '온톨로지', icon: 'node' },
  { key: 'session', label: '대화', icon: 'act' },
  { key: 'board', label: '앱', icon: 'board' },
  { key: 'datasource', label: '데이터소스', icon: 'datasources' },
]

let tabState = { active: 'home', tabs: [] }
let info = {}
// the open project's graph is in a Neo4j (src/main/graph-store.js): no portal, no virtual nodes
const onNeo4j = () => !!(info.store && info.store.kind === 'neo4j')
let items = []
let filter = 'all'
let query = ''

// ── opening things ──
function openTarget(target) {
  if (S) return S.openTab(target)
  if (target.kind === 'portal') return getJSON('/app/portal-info').then((i) => i && window.open(i.url, '_blank'))
  // a code app runs sandboxed (no cookies) — the server gives the address to open it at (server mode: a signed key)
  if (target.kind === 'app') {
    return getJSON(`/codeapps/api/apps/${encodeURIComponent(target.app)}/launch`)
      .then((l) => { location.href = `${(l && l.url) || `/apps/${encodeURIComponent(target.app)}/`}?theme=${document.documentElement.dataset.theme === 'light' ? 'light' : 'dark'}` })
  }
  const q = new URLSearchParams()
  for (const k of ['view', 'session', 'ds']) if (target[k]) q.set(k, target[k])
  location.href = `/?${q}`
}

// ── tab strip ──
function tabIcon(t) {
  if (t.kind === 'portal') return 'browser'
  if (t.kind === 'app') return 'board'
  return LABEL_VIEW[t.title] || t.view || 'build'
}
function renderTabs() {
  const home = `<div class="tab home${tabState.active === 'home' ? ' active' : ''}" data-id="home" role="tab" title="홈 (⌘1)">${icon('home')}<span class="tab-title">홈</span></div>`
  const rest = tabState.tabs.map((t, i) => `
    <div class="tab${tabState.active === t.id ? ' active' : ''}" data-id="${t.id}" role="tab" title="${esc(t.title)}${i < 8 ? ` (⌘${i + 2})` : ''}">
      ${t.loading ? '<span class="spin"></span>' : icon(tabIcon(t))}
      <span class="tab-title">${esc(t.title)}</span>
      <button class="tab-x" data-close="${t.id}" title="닫기 (⌘W)">${icon('close')}</button>
    </div>`).join('')
  $('tabs').innerHTML = home + rest
  document.body.classList.toggle('at-home', tabState.active === 'home')
  document.title = tabState.active === 'home' ? 'Ontological Studio' : (tabState.tabs.find((t) => t.id === tabState.active)?.title || 'Ontology Studio Lite')
}
$('tabs').addEventListener('mousedown', (e) => {
  if (e.button !== 0 || e.target.closest('[data-close]')) return
  const tab = e.target.closest('.tab')
  if (tab && S) S.tabs.activate(tab.dataset.id)
})
$('tabs').addEventListener('click', (e) => {
  const x = e.target.closest('[data-close]')
  if (x && S) S.tabs.close(x.dataset.close)
})
$('tabs').addEventListener('auxclick', (e) => { // middle click closes, as in a browser
  const tab = e.target.closest('.tab')
  if (e.button === 1 && tab && tab.dataset.id !== 'home' && S) S.tabs.close(tab.dataset.id)
})
$('tabs').addEventListener('contextmenu', (e) => {
  const tab = e.target.closest('.tab')
  if (tab && tab.dataset.id !== 'home' && S) { e.preventDefault(); S.tabs.menu(tab.dataset.id) }
})
$('new-tab').innerHTML = icon('plus')
$('new-tab').addEventListener('click', () => S && S.tabs.activate('home'))
$('btn-window').innerHTML = icon('window')
$('btn-window').addEventListener('click', () => S && S.newWindow())

// ── theme (shared with Studio through localStorage 'os-theme') ──
function theme() { return document.documentElement.dataset.theme === 'light' ? 'light' : 'dark' }
function paintThemeButton() { $('btn-theme').innerHTML = icon(theme() === 'dark' ? 'sun' : 'moon') }
$('btn-theme').addEventListener('click', () => {
  const next = theme() === 'dark' ? 'light' : 'dark'
  document.documentElement.dataset.theme = next
  try { localStorage.setItem('os-theme', next) } catch {}
  paintThemeButton()
})
window.addEventListener('storage', (e) => {
  if (e.key === 'os-theme' && (e.newValue === 'light' || e.newValue === 'dark')) { document.documentElement.dataset.theme = e.newValue; paintThemeButton() }
})
paintThemeButton()

// ── home ──
function renderCards() {
  $('cards').innerHTML = CARDS.map((c, i) => {
    if (WEB && c.action) return '' // studio.env and the folders are the server's
    if (onNeo4j() && c.target && c.target.kind === 'portal') return ''
    const badges = []
    if (c.llm && info.llmConfigured === false) badges.push('<span class="badge warn">에이전트 설정 필요</span>')
    if (c.kinetic && info.kineticConfigured === false) badges.push('<span class="badge">별도 서비스</span>')
    return `<button class="card" data-card="${i}" style="--c:${C[c.c]}">
      <span class="card-icon">${icon(c.icon)}</span>
      <span class="card-title">${esc(c.title)} ${badges.join('')}</span>
      <span class="card-desc">${esc((onNeo4j() && c.descNeo4j) || c.desc)}</span>
      <span class="card-go">${icon('arrow')}</span>
    </button>`
  }).join('')
}
$('cards').addEventListener('click', (e) => {
  const el = e.target.closest('[data-card]')
  if (!el) return
  const c = CARDS[Number(el.dataset.card)]
  if (c.action) S && S.open(c.action)
  else openTarget(c.target)
})

function renderSide() {
  const count = (k) => (k === 'all' ? items.length : items.filter((x) => x.type === k).length)
  $('side-nav').innerHTML = FILTERS.map((f) => `<button class="side-item${filter === f.key ? ' active' : ''}" data-filter="${f.key}">${icon(f.icon)}<span>${f.side || f.label}</span><span class="n">${count(f.key)}</span></button>`).join('')
  $('seg').innerHTML = FILTERS.map((f) => `<button class="${filter === f.key ? 'active' : ''}" data-filter="${f.key}">${f.label}</button>`).join('')
  $('side-quick').innerHTML = [
    ...(onNeo4j() ? [] : [['portal', 'browser', 'Ontological Portal']]),
    ...(WEB ? [] : [['logs', 'logs', '로그 폴더'], ['data', 'folder', '데이터 폴더']]),
  ].map(([k, ic, label]) => `<button class="side-item" data-quick="${k}">${icon(ic)}<span>${label}</span><span class="go">${icon('arrow')}</span></button>`).join('')
  $('side-quick-label').hidden = !$('side-quick').childElementCount
}
for (const id of ['side-nav', 'seg']) {
  $(id).addEventListener('click', (e) => {
    const b = e.target.closest('[data-filter]')
    if (b) { filter = b.dataset.filter; renderSide(); renderRows() }
  })
}
$('side-quick').addEventListener('click', (e) => {
  const b = e.target.closest('[data-quick]')
  if (!b) return
  if (b.dataset.quick === 'portal') openTarget({ kind: 'portal' })
  else if (!S) return
  else S.open(b.dataset.quick)
})
$('search-icon').outerHTML = icon('search')
$('q').addEventListener('input', (e) => { query = e.target.value.trim().toLowerCase(); renderRows() })

function when(v) {
  if (v == null || v === '') return null
  const n = typeof v === 'number' ? (v < 1e12 ? v * 1000 : v) : Date.parse(v)
  return Number.isFinite(n) ? n : null
}
function fmtDate(ms) {
  if (!ms) return '—'
  const d = new Date(ms), now = new Date()
  const hm = `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`
  if (d.toDateString() === now.toDateString()) return `오늘 ${hm}`
  if (d.getFullYear() === now.getFullYear()) return `${d.getMonth() + 1}월 ${d.getDate()}일`
  return `${d.getFullYear()}. ${d.getMonth() + 1}. ${d.getDate()}.`
}

function renderRows() {
  const list = items
    .filter((x) => filter === 'all' || x.type === filter)
    .filter((x) => !query || `${x.name} ${x.info}`.toLowerCase().includes(query))
  $('rows').innerHTML = list.map((x, i) => `
    <tr data-row="${items.indexOf(x)}" style="--c:${C[x.c]}">
      <td><span class="name">${icon(x.icon)}${esc(x.name)}</span></td>
      <td class="kind">${esc(x.kind)}</td>
      <td class="info">${esc(x.info)}</td>
      <td class="date">${fmtDate(x.date)}</td>
    </tr>`).join('')
  $('empty').hidden = list.length > 0
  $('empty').textContent = items.length ? '조건에 맞는 항목이 없습니다.' : '아직 만든 것이 없습니다. 위에서 시작하세요.'
  $('count').textContent = `${FILTERS.find((f) => f.key === filter).label} · ${list.length}개`
}
$('rows').addEventListener('click', (e) => {
  const tr = e.target.closest('[data-row]')
  if (tr) openTarget(items[Number(tr.dataset.row)].target)
})

function renderStatus(neo) {
  const ok = neo && neo.status === 'connected'
  const a = info.agent || {}
  const cli = a.backend === 'cliagents'
  const sub = a.note || (cli ? '이 PC 의 CLI 가 Studio 스킬로 구축·질의합니다' : 'OpenAI 호환 LLM 으로 구축·질의합니다')
  $('hello-sub').textContent = onNeo4j()
    ? 'Studio · 데이터 패브릭 · 키네틱 액션은 이 컴퓨터에서 실행되고, 그래프는 연결한 Neo4j에 저장됩니다.'
    : 'Studio · Ontological DB(데이터 패브릭) · PostgreSQL · 키네틱 액션 — 모두 이 컴퓨터 안에서 돕니다.'
  const graph = onNeo4j() ? `데이터베이스 ${esc(info.store.database)}${info.store.version ? ` · 버전 ${esc(info.store.version)}` : ''}` : `그래프 ${esc(info.graph || 'ontology')} · PostgreSQL 16 · 127.0.0.1`
  $('status').innerHTML = `
    <div class="status-row"><span class="dot ${ok ? 'ok' : 'bad'}"></span><div><b>${onNeo4j() ? 'Neo4j' : 'Ontological'}</b> ${ok ? '연결됨' : '연결 안 됨'}<small>${graph}</small></div></div>
    <div class="status-row"><span class="dot ${a.ready && !a.note ? 'ok' : 'warn'}"></span><div><b>에이전트</b> ${esc(a.ready ? a.label || '' : '사용할 수 없음')}<small>${esc(sub)}</small></div>${a.ready ? '' : '<button data-settings>설정</button>'}</div>`
}
$('status').addEventListener('click', (e) => { if (e.target.closest('[data-settings]') && S) S.open('settings') })

// ── virtual nodes and relationships being made from the ontologies (src/main/fabric-virtual.js) ──
// Minutes for a large source, in the background: said while it goes on, and when it stopped halfway.
const WORK_NOTE = '온톨로지의 클래스와 관계를 Cypher로 조회할 수 있도록 생성하고 있습니다. 다른 작업은 계속할 수 있습니다. 아직 생성되지 않은 관계는 조회 결과가 0건으로 표시될 수 있습니다.'
const WORK_STOPPED = '생성되지 않은 관계는 조회 결과가 0건으로 표시될 수 있습니다. 다음에 프로젝트를 시작하거나 온톨로지를 발행하면 이어서 생성합니다.'
let workTimer = null
async function watchWork() {
  clearTimeout(workTimer)
  const r = document.hidden ? undefined : await getJSON('/app/mapped-nodes')
  if (r) {
    const w = r.working, stopped = (r.failed || []).join(', ')
    $('work').hidden = $('strip-work').hidden = !w && !stopped
    $('work').classList.toggle('stopped', !w)
    $('work').title = $('strip-work').title = w ? WORK_NOTE : WORK_STOPPED
    if (w) {
      $('work').innerHTML = `<b>가상 노드·관계 생성 중</b><small>${esc(w.name)}</small><progress max="${w.total}" value="${w.done}"></progress><small>${w.done} / ${w.total}</small>`
      $('strip-work').textContent = `가상 노드·관계 생성 중 ${w.done} / ${w.total}`
    } else if (stopped) {
      $('work').innerHTML = `<b>가상 노드·관계 생성 중단</b><small>${esc(stopped)}</small>`
      $('strip-work').textContent = '가상 노드·관계 생성 중단'
    }
  }
  workTimer = setTimeout(watchWork, r && r.working ? 3000 : 20000)
}
document.addEventListener('visibilitychange', () => { if (!document.hidden) watchWork() })
watchWork()

async function getJSON(u) {
  try { const r = await fetch(u, { cache: 'no-store' }); return r.ok ? await r.json() : null } catch { return null }
}
async function load() {
  const [sessions, schemas, boards, fabric, neo, inf, codeapps] = await Promise.all([
    getJSON('/api/sessions'), getJSON('/api/schemas'), getJSON('/api/board/dashboards'),
    getJSON('/fabric-bridge/fabric/overview'), getJSON('/api/neo4j/status'), S ? S.info().catch(() => ({})) : getJSON('/app/info'),
    getJSON('/codeapps/api/apps'),
  ])
  info = inf || {}
  const next = []
  for (const s of (sessions && sessions.sessions) || []) {
    // Studio's first conversation is the 'default' session; list it once something happened in it.
    if (!s || !s.id || (s.id === 'default' && !s.schema_name && (!s.title || s.title === '새 대화'))) continue
    // older sessions carry no mode; one that targets a schema is a build conversation
    const build = s.mode === 'build' || (!s.mode && !!s.schema_name)
    next.push({ type: 'session', name: s.title || '새 대화', kind: build ? '구축 대화' : '질의·액션 대화', info: s.schema_name || '', date: when(s.updated_at || s.created_at), icon: build ? 'build' : 'act', c: build ? 'teal' : 'blue', target: { kind: 'studio', view: build ? 'build' : 'act', session: s.id } })
  }
  for (const s of (schemas && schemas.schemas) || []) {
    const n = s.class_count ?? s.classes_count ?? (Array.isArray(s.classes) ? s.classes.length : null)
    next.push({ type: 'schema', name: s.name || s.id, kind: '온톨로지', info: n != null ? `클래스 ${n}` : (s.description || ''), date: when(s.updated_at || s.created_at), icon: 'node', c: 'teal', target: { kind: 'studio', view: 'build' } })
  }
  for (const b of (boards && (boards.dashboards || boards.items)) || []) {
    next.push({ type: 'board', name: b.title || b.name || b.id, kind: '대시보드', info: b.schema_name || b.schema || '', date: when(b.updated_at || b.created_at), icon: 'board', c: 'violet', target: { kind: 'studio', view: 'board' } })
  }
  // code apps (src/main/codeapps.js) open as their own tab
  for (const a of (codeapps && codeapps.apps) || []) {
    next.push({ type: 'board', name: a.name, kind: '코드 앱', info: a.running ? '에이전트 작업 중' : `수정 ${a.turns}회`, date: when(a.updated_at), icon: 'board', c: 'violet', target: { kind: 'app', app: a.id, title: a.name } })
  }
  const nodes = (fabric && fabric.virtual_nodes) || []
  for (const d of (fabric && fabric.datasources) || []) {
    const n = nodes.filter((x) => String(x.source).startsWith(`${d.name}.`)).length
    next.push({ type: 'datasource', name: d.name, kind: '데이터소스', info: onNeo4j() ? `${d.engine} · 테이블 ${d.table_count}` : `${d.engine} · 테이블 ${d.table_count} · 노드 ${n}`, date: null, icon: 'datasources', c: 'amber', target: { kind: 'studio', view: 'datasources', ds: d.name } })
  }
  next.sort((a, b) => (b.date || 0) - (a.date || 0))
  items = next
  renderCards(); renderSide(); renderRows(); renderStatus(neo)
}

// ── projects (src/main/projects.js): each its own data; one runs at a time ──
let proj = { active: null, running: null, projects: [] }
const running = () => proj.projects.find((p) => p.id === proj.running)

async function loadProjects() {
  if (S && !S.projects) return
  try { proj = (S ? await S.projects('list') : await getJSON('/app/projects')) || proj } catch { return }
  renderProject()
}
async function projOp(op, arg = {}) {
  if (S) return S.projects(op, arg)
  const r = await fetch('/app/projects', { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ op, ...arg }) })
  const body = await r.json().catch(() => ({}))
  if (!r.ok) throw new Error(body.error || `HTTP ${r.status}`)
  return body
}
const message = (err) => String(err.message || err).replace(/^.*?Error: /, '')
// server mode: the choice is this person's (a cookie); a project nobody had open starts first —
// the server answers with a page that reloads itself until it is up, then this home comes back
const afterSwitch = () => { if (WEB) setTimeout(() => location.reload(), 400) }
const manage = () => proj.canManage !== false
function renderProject() {
  const p = running()
  $('proj').hidden = !p
  $('strip-proj').hidden = !p
  $('hello-proj').innerHTML = p ? `${icon('project')}${esc(p.name)}` : ''
  if (!p) return
  document.title = `${p.name} — Ontological Studio`
  $('proj-btn').innerHTML = `<span class="proj-mark">${icon('project')}</span><span class="proj-txt"><small>프로젝트</small><b>${esc(p.name)}</b></span><span class="chev">${icon('chev')}</span>`
  $('strip-proj').innerHTML = `${icon('project')}<span>${esc(p.name)}</span>`
  $('proj-list').innerHTML = proj.projects.map((x) => `
    <div class="proj-row" data-proj="${esc(x.id)}">
      <span class="chk-ic">${x.id === proj.running ? icon('check') : ''}</span>
      <span class="t"><b>${esc(x.name)}</b><small>${x.store === 'neo4j' ? 'Neo4j · ' : ''}${esc(x.description || (x.sample ? '예제 데이터 포함' : '빈 프로젝트'))}${x.initialized ? '' : ' · 아직 열지 않음'}</small></span>
      <span class="acts"${manage() ? '' : ' hidden'}>
        <button data-proj-edit="${esc(x.id)}" title="이름 · 설명 바꾸기">${icon('edit')}</button>
        ${x.id === 'default' || x.id === proj.running ? '' : `<button class="del" data-proj-del="${esc(x.id)}" title="삭제">${icon('trash')}</button>`}
      </span>
    </div>`).join('')
  $('proj-new').innerHTML = `${icon('plus')}<span>새 프로젝트</span>`
  $('proj-new').hidden = !manage()
  $('proj-note').hidden = !WEB
  $('proj-note').textContent = manage() ? '프로젝트는 접속한 사람마다 따로 고릅니다.' : '새 프로젝트 · 이름 바꾸기 · 삭제는 관리자만 할 수 있습니다.'
}
function togglePop(open = $('proj-pop').hidden) {
  $('proj-pop').hidden = !open
  $('proj').classList.toggle('open', open)
  if (open) loadProjects()
}
$('proj-btn').addEventListener('click', () => togglePop())
$('strip-proj').addEventListener('click', () => { if (S) S.tabs.activate('home'); togglePop(true) })
document.addEventListener('mousedown', (e) => { if (!$('proj-pop').hidden && !e.target.closest('#proj') && !e.target.closest('#strip-proj')) togglePop(false) })
document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && !$('proj-pop').hidden) togglePop(false) })

$('proj-list').addEventListener('click', async (e) => {
  const ed = e.target.closest('[data-proj-edit]')
  if (ed) { togglePop(false); return openProjectDialog(proj.projects.find((x) => x.id === ed.dataset.projEdit)) }
  const del = e.target.closest('[data-proj-del]')
  if (del) {
    try {
      if (S) { if (await S.projects('remove', { id: del.dataset.projDel })) await loadProjects() }
      else {
        // the desktop asks in a main-process dialog; here the name typed back is the confirmation
        const p = proj.projects.find((x) => x.id === del.dataset.projDel)
        const typed = prompt(`프로젝트 「${p.name}」 와 그 데이터(데이터소스·온톨로지·대화·앱·시스템 등록·실행 기록)를 모두 지웁니다. 되돌릴 수 없습니다.\n${p.store === 'neo4j' ? 'Neo4j 데이터베이스에 저장된 데이터는 삭제하지 않습니다.\n' : ''}지우려면 프로젝트 이름을 입력하세요.`)
        if (typed == null) return
        await projOp('remove', { id: p.id, confirm: typed.trim() })
        await loadProjects()
      }
    } catch (err) { alert(String(err.message || err).replace(/^.*?Error: /, '')) }
    return
  }
  const row = e.target.closest('[data-proj]')
  if (!row || row.dataset.proj === proj.running) return togglePop(false)
  const target = proj.projects.find((x) => x.id === row.dataset.proj)
  if (tabState.tabs.length && !confirm(`「${target.name}」 프로젝트를 엽니다.\n열려 있는 탭 ${tabState.tabs.length}개는 닫힙니다.`)) return
  togglePop(false)
  try { await projOp('switch', { id: row.dataset.proj }); afterSwitch() } catch (err) { alert(String(err.message || err).replace(/^.*?Error: /, '')) }
})
$('proj-new').addEventListener('click', () => { togglePop(false); openProjectDialog() })

let editing = null // the project being renamed, or null for a new one
function openProjectDialog(p = null) {
  editing = p
  const neo = (p && p.neo4j) || {}
  $('proj-dlg-title').textContent = p ? '프로젝트 이름 · 설명' : '새 프로젝트'
  // the store is chosen when a project is made; later only a Neo4j's address and account change
  $('proj-store').hidden = !!p
  $('proj-store').querySelector('[value=ontological]').checked = true
  $('neo-uri').value = neo.uri || ''
  $('neo-user').value = neo.user || 'neo4j'
  $('neo-database').value = neo.database || ''
  $('neo-password').value = ''
  $('neo-password').placeholder = p ? '변경할 때만 입력' : ''
  showNeo(!!neo.uri)
  $('proj-dlg-sub').hidden = !!p
  $('proj-sample-row').hidden = !!p
  $('proj-ok').textContent = p ? '저장' : '만들고 열기'
  $('proj-name').value = p ? p.name : ''
  $('proj-desc').value = p ? p.description || '' : ''
  $('proj-sample').checked = false
  $('proj-err').hidden = true
  $('proj-ok').disabled = false
  if (S) S.tabs.activate('home')
  $('proj-dlg').showModal()
  $('proj-name').focus()
}
// ── a project's Neo4j: address, account, and what is there (projects op check-store) ──
const neoForm = () => ({ uri: $('neo-uri').value.trim(), user: $('neo-user').value.trim(), password: $('neo-password').value, database: $('neo-database').value.trim() })
function showNeo(on) {
  $('proj-neo').hidden = !on
  $('neo-uri').required = on
  $('neo-result').textContent = ''
  $('neo-result').className = ''
}
/** New project: Neo4j is chosen. Editing: its address, account, or password was changed. */
function neoWanted() {
  if ($('proj-neo').hidden) return false
  if (!editing) return true
  const f = neoForm(), was = editing.neo4j
  return !!f.password || f.uri !== was.uri || f.user !== was.user || (f.database || 'neo4j') !== was.database
}
async function checkNeo() {
  const out = $('neo-result')
  out.className = ''
  out.textContent = '접속하는 중…'
  try {
    const found = await projOp('check-store', { id: editing ? editing.id : undefined, store: 'neo4j', neo4j: neoForm() })
    out.className = 'ok'
    out.textContent = `Neo4j ${found.version} · ${found.nodes ? `노드 ${found.nodes.toLocaleString()}개` : '비어 있는 데이터베이스'}`
    return found
  } catch (err) { out.textContent = ''; throw err }
}
const neoInUse = (f) => [
  `이 데이터베이스에는 이미 노드가 ${f.nodes.toLocaleString()}개 있습니다.`,
  f.studioNodes ? `그중 ${f.studioNodes.toLocaleString()}개는 Studio가 저장한 노드입니다. 이 프로젝트의 그래프에 함께 표시되며, 같은 ID의 노드는 갱신됩니다.`
    : '기존 데이터는 변경하지 않으며, Studio가 저장하는 노드가 같은 데이터베이스에 추가됩니다.',
  '계속하시겠습니까?'].join('\n')
$('proj-store').addEventListener('change', (e) => { showNeo(e.target.value === 'neo4j'); if (e.target.value === 'neo4j') $('neo-uri').focus() })
$('neo-check').addEventListener('click', async () => {
  $('proj-err').hidden = true
  $('neo-check').disabled = true
  try { await checkNeo() } catch (err) { $('proj-err').textContent = message(err); $('proj-err').hidden = false } finally { $('neo-check').disabled = false }
})
window.openProjectDialog = openProjectDialog // menu 프로젝트 › 새 프로젝트… (index.js)
$('proj-cancel').addEventListener('click', () => $('proj-dlg').close())
$('proj-form').addEventListener('submit', async (e) => {
  e.preventDefault()
  const body = { name: $('proj-name').value, description: $('proj-desc').value }
  if (!editing && tabState.tabs.length && !confirm(`새 프로젝트를 엽니다.\n열려 있는 탭 ${tabState.tabs.length}개는 닫힙니다.`)) return
  $('proj-ok').disabled = true
  $('proj-err').hidden = true
  try {
    if (neoWanted()) {
      body.store = 'neo4j'
      body.neo4j = neoForm()
      const found = await checkNeo()
      // the first check of a new address: what is in the database already is the person's to decide about
      const moved = !editing || body.neo4j.uri !== editing.neo4j.uri || (body.neo4j.database || 'neo4j') !== editing.neo4j.database
      if (moved && found.nodes && !confirm(neoInUse(found))) { $('proj-ok').disabled = false; return }
      body.accept = true
    }
    if (editing) await projOp('update', { id: editing.id, ...body })
    else { await projOp('create', { ...body, sample: $('proj-sample').checked, open: true }); afterSwitch() }
    $('proj-dlg').close()
    loadProjects()
  } catch (err) {
    // ipcRenderer.invoke wraps the main's message: "Error invoking remote method 'lite:projects': Error: …"
    $('proj-err').textContent = message(err)
    $('proj-err').hidden = false
    $('proj-ok').disabled = false
  }
})

// ── wiring ──
renderCards(); renderSide(); renderRows()
if (S) {
  S.tabs.onChange((state) => {
    const wasHome = tabState.active === 'home'
    tabState = state
    renderTabs()
    if (state.active === 'home' && !wasHome) load()
  })
  S.tabs.get().then((state) => { if (state) { tabState = state; renderTabs() } })
  document.body.classList.add(`os-${S.platform}`)
S.isFullScreen().then((on) => document.body.classList.toggle('full', !!on))
  S.onFullScreen((on) => document.body.classList.toggle('full', on))
}
renderTabs()
load()
loadProjects()
window.addEventListener('focus', () => { if (tabState.active === 'home') { load(); loadProjects() } })
