'use strict'
// Code apps — an ontology app written as code by the CLI coding agent (cliagents: Claude Code
// or Codex), the way ainaru-portal's QuickApp has OpenHands write one. The app is a folder of
// static files (no build): Vue and ECharts come from resources/codeapp/runtime, data comes from
// the ontology through og.js → POST /codeapps/api/query, a read-only Cypher endpoint over Bolt.
//
//   <userData>/codeapps/<id>/            the app (index.html · app.js · style.css …)
//   <userData>/codeapps/<id>/.app.json   name, prompt, turns, agent session id
//
//   /codeapps/api/apps            GET list · POST create {name, text, resources}
//   /codeapps/api/apps/<id>       GET (meta + files) · DELETE
//   /codeapps/api/apps/<id>/turns POST {text, resources} — starts the agent
//   /codeapps/api/apps/<id>/stop  POST (Studio's screen) — stops the running turn, the CLI and all it started; the files stay as they are
//   /codeapps/api/apps/<id>/events?from=n   SSE: the running (or last) turn's events
//   /codeapps/api/apps/<id>/file?path=      source of one file
//   /codeapps/api/apps/<id>/launch          GET {url} — where the screen opens the app (server mode: a cap address)
//   /codeapps/api/ideas?schema=   GET (Studio's screen) — app ideas for one ontology model, recommended by the same CLI
//                                 agent from the model's intent, golden questions, golden commands, classes, relationships
//                                 and actions: {status: ready|running|error|empty, ideas, …}. Kept per model in
//                                 .ideas.json and asked again only when the model changed (its fingerprint)
//                                 POST {schema} — ask again (「다시 추천」)
//   /codeapps/api/query           POST {cypher, params} → {columns, rows}
//   /codeapps/api/fetch           POST {class, filters, limit, order_by, descending, group_by} → {rows, count}
//                                 a virtual class (bound to a source table, no instances in the graph) through
//                                 Studio's /api/schema/classes/<class>/fetch — Cypher sees 0 of them.
//   /codeapps/api/schema          GET classes · properties · relationships
//   /codeapps/api/agents · agent · agent-defs   the project's code app agents (codeapp-agents.js) —
//                                 og.agents() lists them, og.agent() runs one on this project's backend.
//   /codeapps/api/act/*           the ontology's actions, through Studio's action proxy (/api/act/*):
//                                 actions · plans · plans/by-ids · plan · approve · execute · run · compensate.
//   /apps/_runtime/*              og.js · og-approve.js · og.css · vue.js · echarts.min.js
//   /apps/_approve/               the approval page an app opened on its own (no screen around it) pops up
//   /apps/<id>/*                  the app itself (preview iframe and app tabs)
//
// An app is code an agent wrote, so it runs sandboxed (CSP `sandbox`: an opaque origin — no cookies,
// no storage, no reach into Studio's page) and the server tells it apart by its Origin (callerOf):
//   app     Origin: null — reads (query · fetch · schema · agents · agent) and plans actions, nothing else
//   person  Origin is this server — Studio's own screens: approving, executing and cancelling an action
//           happen only here, in og-approve.js drawn by the screen around the app (CodeAppView) or by
//           /apps/_approve/ — og.js act() asks for it with postMessage and gets the result back.
//   tool    no Origin — local programs: the code app agent's og-api tool (resources/codeapp/og-api.py).
const fs = require('fs')
const path = require('path')
const lang = require('./lang')
// What the agent writes in: its progress notes and report, and every text in the app. English mode
// overrides the rules' Korean (resources/codeapp/AGENTS.md).
const REPLY_LANG = () => (lang.lang === 'en'
  ? 'Language: English — write your progress notes and report in English, and every text in the app (titles, labels, buttons, messages, number units) in English, whatever the rules file says about Korean.'
  : '진행 설명과 보고는 한국어로 씁니다.')
// The language the recommended ideas are written in (names, summaries, the request they put in the box).
const IDEA_LANG = () => (lang.lang === 'en'
  ? 'Language: English — write every name, summary, feature and prompt in English (class names stay as they are).'
  : '모든 글은 한국어로 쓴다(클래스 이름은 그대로).')
const crypto = require('crypto')
const neo4j = require('neo4j-driver')
const { createAgentDefs } = require('./codeapp-agents')
const { userOf } = require('./caller-user')

const META = '.app.json'
const HIDDEN = new Set([META, 'CLAUDE.md', 'AGENTS.md'])
// app ideas per ontology model: { <model name>: { fingerprint, lang, agent, generated_at, ideas | error } }
const IDEAS_FILE = '.ideas.json'
const IDEAS_WORK = '.ideas-work'   // the agent's working folder while it recommends (no tools: nothing is written there)
const MAX_IDEAS = 4
// Keys an app needs for an outside service (a map key, a client-side SDK key …).
//   og-needs.json  the agent declares them: { keys: [{ name, label, help, link }] } — names and how to get one, never values
//   .app.json      app_keys: { name: value } — a person types them on the app's screen; the source
//   og-keys.json   { format, keys: [{ name, value }] } — the copy the app reads (og.js appKey) and that publishing carries
//                  to Platform with the app's files, so Platform needs no setting of its own
// Whatever the app reads, its viewer's browser can read: these are keys meant for a browser (bound to a domain), never a
// server secret. The values file is a list of {name, value}, so a key's own name (`…-token`) does not trip the publisher's
// secret scan (find_secrets looks at object keys) — the scan is for server secrets, which never go here.
const KEYS_FILE = 'og-keys.json'
const NEEDS_FILE = 'og-needs.json'
const KEY_NAME = /^[a-z][a-z0-9-]{0,31}$/
const KEY_VALUE = /^[A-Za-z0-9._~+/=:-]{1,500}$/
const SYSTEM_PROPS = new Set(['_id', '_type', '_source_id', '_parent_source_id', 'created_at', 'updated_at', 'embedding'])
const MAX_ROWS = 5000
// a virtual class's rows per /fetch call (Studio caps it again at DATASOURCE_MAX_ROWS)
const MAX_FETCH_ROWS = 5000
// A turn's events stay in memory while it runs (SSE replay); a long run of tokens or big tool inputs
// (Write carries the whole file) must not grow the main process without bound.
const MAX_EVENTS = 2000
const MAX_ARG_CHARS = 2000
const MAX_FILE_CHARS = 400000
const MIME = { '.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8', '.css': 'text/css; charset=utf-8', '.json': 'application/json', '.geojson': 'application/geo+json', '.svg': 'image/svg+xml', '.png': 'image/png' }

// ── who is calling ───────────────────────────────────────────────────
// An app document is sandboxed (APP_CSP), so its requests carry `Origin: null`; a browser sends Origin
// on every POST · PUT · DELETE and no page can forge it. Studio's own screens send this server's origin
// (server mode: the public listener rewrites its own to this one). A same-origin GET carries no Origin: the
// browser still says where it came from in Sec-Fetch-Site (a sandboxed app's is cross-site). Neither: a local program.
function callerOf(req) {
  const o = req.headers.origin
  if (!o) {
    const site = req.headers['sec-fetch-site']
    return site === 'cross-site' || site === 'same-site' ? 'app' : site === 'same-origin' ? 'person' : 'tool'
  }
  if (o === 'null') return 'app'
  try { if (new URL(o).host === req.headers.host) return 'person' } catch { /* 이상한 Origin */ }
  return 'app' // another site: no more than an app
}

/** The /codeapps/api routes a code app may call (path without /codeapps/api). Approve · execute · compensate are not among them. */
function appRoute(method, p) {
  if (method === 'GET') return ['/schema', '/agents', '/act/health', '/act/actions'].includes(p) || /^\/act\/(plans|runs)\/[\w-]+$/.test(p)
  if (method === 'POST') return ['/query', '/fetch', '/agent', '/act/plans', '/act/plans/by-ids'].includes(p)
  return false
}
const APP_CORS = { 'access-control-allow-origin': '*', 'access-control-allow-methods': 'GET, POST', 'access-control-allow-headers': 'content-type', 'access-control-max-age': '600', vary: 'origin' }

// An app document: opaque origin (no cookies, no storage, no reach into Studio), requests to this
// server only, framed only by Studio. The same policy as Ontologic Platform (server/proxy/codeapps.js).
// vue.js (full build) compiles string templates with Function, hence 'unsafe-eval'. Popups (act() on
// an app opened on its own → /apps/_approve/) leave the sandbox so the approval page is Studio's own.
//
// Map servers are the one way out: a map app needs tiles (images) and, for vector layers or a WMS/WFS,
// data from the map server. studio.env CODEAPP_MAP_HOSTS names the origins an app may load them from —
// images and fetch only, never scripts (a map SDK that wants a <script> from its server stays out; the
// app draws with the Leaflet this package ships, /apps/_runtime/leaflet/). Anything an app shows can
// leave through those requests, so the list is the people running Studio's to make, not the agent's.
// CARTO needs a key (without one its tiles carry an "API KEY REQUIRED" mark, 2026-12): a person puts it in per app
// (app key `carto`), and og.js mapTiles draws VWorld instead while there is none.
const DEFAULT_MAP_HOSTS = [
  'https://api.vworld.kr', 'https://xdworld.vworld.kr', // VWorld (국토교통부 공간정보 오픈플랫폼) — Korean labels
  'https://tile.openstreetmap.org', 'https://*.tile.openstreetmap.org', // OpenStreetMap
  'https://basemaps.cartocdn.com', 'https://*.basemaps.cartocdn.com', // CARTO — with the app's key (?key=)
]
// an origin: scheme, host (optionally `*.` in front), port — no path, quote or space that could add to the policy
const MAP_HOST = /^https?:\/\/(\*\.)?[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)*(:\d{1,5})?$/i
/** studio.env CODEAPP_MAP_HOSTS → origins. Unset: the defaults. `none`: no map server. Bad entries are dropped and returned. */
function parseMapHosts(value) {
  if (value === undefined || value === null) return { hosts: DEFAULT_MAP_HOSTS.slice(), rejected: [] }
  const words = String(value).split(/[\s,]+/).map((w) => w.trim().replace(/\/+$/, '')).filter(Boolean)
  if (words.length === 1 && words[0].toLowerCase() === 'none') return { hosts: [], rejected: [] }
  const hosts = []
  const rejected = []
  for (const w of words) {
    if (w.toLowerCase() === 'default') hosts.push(...DEFAULT_MAP_HOSTS)
    else if (MAP_HOST.test(w)) hosts.push(w.toLowerCase())
    else rejected.push(w)
  }
  return { hosts: [...new Set(hosts)], rejected }
}
function appCsp(mapHosts = []) {
  const extra = mapHosts.length ? ' ' + mapHosts.join(' ') : ''
  return [
    'sandbox allow-scripts allow-popups allow-popups-to-escape-sandbox allow-modals allow-downloads allow-forms',
    "default-src 'self'", "script-src 'self' 'unsafe-eval'", "style-src 'self' 'unsafe-inline'",
    `img-src 'self' data: blob:${extra}`, "font-src 'self' data:", `connect-src 'self'${extra}`,
    "frame-ancestors 'self'", "base-uri 'none'", "form-action 'none'", "object-src 'none'",
  ].join('; ')
}
const APP_CSP = appCsp()
// The approval page is Studio's own (cookies in server mode) and is never framed — nobody can lay it under a click.
const APPROVE_CSP = "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'; object-src 'none'"
const APPROVE_PAGE = `<!doctype html>
<html lang="ko" data-theme="dark"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>액션 승인</title><link rel="stylesheet" href="/apps/_runtime/og.css"></head>
<body><script type="module" src="/apps/_runtime/og-approve-page.js"></script></body></html>
`

// ── read-only Cypher ─────────────────────────────────────────────────
// Writing clauses are refused before the query reaches the engine; string literals and comments
// are blanked first so a value such as 'SET' does not count.
const WRITE = /\b(CREATE|MERGE|DELETE|DETACH|SET|REMOVE|DROP|FOREACH|LOAD\s+CSV)\b|\bCALL\s+(dbms|og_|apoc\.(create|merge|refactor|periodic))/i
function isWrite(cypher) {
  const bare = String(cypher)
    .replace(/\/\/[^\n]*/g, ' ').replace(/\/\*[\s\S]*?\*\//g, ' ')
    .replace(/'(?:\\.|[^'\\])*'|"(?:\\.|[^"\\])*"|`[^`]*`/g, "''")
  return WRITE.test(bare)
}

/** Bolt values → plain JSON: integers as numbers, nodes as their properties (+ _labels, _id). */
function plain(v) {
  if (v === null || v === undefined) return null
  if (neo4j.isInt(v)) return v.inSafeRange() ? v.toNumber() : v.toString()
  if (Array.isArray(v)) return v.map(plain)
  if (v instanceof neo4j.types.Node) {
    const out = {}
    for (const [k, x] of Object.entries(v.properties)) if (!SYSTEM_PROPS.has(k)) out[k] = plain(x)
    out._labels = v.labels.filter((l) => !l.startsWith('_'))
    out._id = v.elementId
    return out
  }
  if (v instanceof neo4j.types.Relationship) return { ...plain(v.properties), _type: v.type, _id: v.elementId }
  if (v instanceof neo4j.types.Path) return v.segments.map((s) => ({ start: plain(s.start), rel: plain(s.relationship), end: plain(s.end) }))
  if (typeof v === 'object' && typeof v.toString === 'function' && v.constructor && v.constructor.name !== 'Object') {
    // temporal and spatial values
    return v.toString()
  }
  if (typeof v === 'object') { const o = {}; for (const [k, x] of Object.entries(v)) o[k] = plain(x); return o }
  return v
}

/** Long tool inputs (Write's content, Edit's strings) cut short — the screen shows the path, the command, the pattern. */
function slim(ev) {
  if (ev.kind !== 'tool_start' || !ev.args || typeof ev.args !== 'object') return ev
  const args = {}
  for (const [k, v] of Object.entries(ev.args)) {
    const s = typeof v === 'string' ? v : JSON.stringify(v)
    args[k] = s && s.length > MAX_ARG_CHARS ? (typeof v === 'string' ? v.slice(0, MAX_ARG_CHARS) + '…' : `(${s.length}자 생략)`) : v
  }
  return { ...ev, args }
}

/**
 * Ends a turn's process and everything under it. code_app_turn.py runs the CLI in its own process group and,
 * on SIGTERM, ends that group (og-api, node … included) and reports 'stopped'; SIGKILL if it has not gone
 * in 10 s. Windows has no signals to catch: taskkill /T ends the tree at once.
 */
function killTree(child) {
  if (!child || child.exitCode !== null || child.signalCode !== null) return
  if (process.platform === 'win32') {
    try { require('child_process').spawn('taskkill', ['/pid', String(child.pid), '/T', '/F'], { windowsHide: true, stdio: 'ignore' }) } catch { child.kill() }
    return
  }
  child.kill('SIGTERM')
  const hard = setTimeout(() => { if (child.exitCode === null && child.signalCode === null) child.kill('SIGKILL') }, 10000)
  hard.unref?.()
  child.once('close', () => clearTimeout(hard))
}

// ── app ideas: the agent's answer → ideas the screen can show ────────
const clip = (v, n) => (typeof v === 'string' ? v.replace(/\s+/g, ' ').trim().slice(0, n) : '')
/** A golden question or command as stored (a sentence, or {question|text}) → its sentence. */
const sentenceOf = (q) => (typeof q === 'string' ? q : (q && (q.question || q.command || q.text)) || '').trim()

/** The JSON object in an agent's final text: the whole text, a ```json block, or the outermost {…}. */
function jsonIn(text) {
  const s = String(text || '').trim()
  const fence = /```(?:json)?\s*([\s\S]*?)```/.exec(s)
  for (const c of [s, fence && fence[1], s.slice(s.indexOf('{'), s.lastIndexOf('}') + 1)]) {
    if (!c) continue
    try { return JSON.parse(c) } catch { /* 다음 후보 */ }
  }
  return null
}

/**
 * The agent's answer → at most MAX_IDEAS ideas. Golden questions and commands are referred to by number (1-based)
 * or by their exact sentence and come back as the sentences; classes the model does not have are dropped.
 * The judgment (which apps, which questions) is the agent's — this only keeps the answer to what the model has.
 */
function parseIdeas(text, { questions = [], commands = [], classes = [] } = {}) {
  const raw = jsonIn(text)
  const list = Array.isArray(raw) ? raw : raw && Array.isArray(raw.ideas) ? raw.ideas : null
  if (!list) throw new Error('에이전트의 답에서 아이디어(JSON)를 찾지 못했습니다.')
  const known = new Set(classes.map((c) => c.name || c))
  const pick = (refs, from) => {
    const out = []
    for (const r of Array.isArray(refs) ? refs : []) {
      const n = Number(r)
      const s = Number.isInteger(n) && n >= 1 && n <= from.length ? from[n - 1] : from.find((x) => typeof r === 'string' && x === r.trim())
      if (s && !out.includes(s)) out.push(s)
    }
    return out
  }
  const ideas = []
  for (const x of list) {
    if (!x || typeof x !== 'object') continue
    const name = clip(x.name, 40)
    const prompt = clip(x.prompt, 1500)
    if (!name || !prompt) continue
    ideas.push({
      id: `idea-${ideas.length + 1}`, name, summary: clip(x.summary, 240), prompt,
      features: (Array.isArray(x.features) ? x.features : []).map((f) => clip(f, 140)).filter(Boolean).slice(0, 5),
      questions: pick(x.questions, questions), commands: pick(x.commands, commands),
      classes: [...new Set((Array.isArray(x.classes) ? x.classes : []).map(String).filter((c) => known.has(c)))].slice(0, 12),
    })
    if (ideas.length >= MAX_IDEAS) break
  }
  if (!ideas.length) throw new Error('에이전트가 낸 아이디어에 이름과 요청 문장이 없습니다.')
  return ideas
}

/** The idea a person picked, as the screen sent it back — kept in .app.json and told to the agent on the first turn. */
function cleanIdea(x) {
  if (!x || typeof x !== 'object' || !clip(x.name, 40)) return null
  const list = (v, n, max) => (Array.isArray(v) ? v : []).map((s) => clip(s, n)).filter(Boolean).slice(0, max)
  return { name: clip(x.name, 40), summary: clip(x.summary, 240), features: list(x.features, 140, 5),
           questions: list(x.questions, 400, 20), commands: list(x.commands, 400, 20), classes: list(x.classes, 80, 12),
           ...(clip(x.schema, 120) ? { schema: clip(x.schema, 120) } : {}) }
}

function createCodeApps({ dir, driver, graph, runtimeDir, templateDir, rulesFile, spawnTurn, webPort, backendPort, kineticAgent = () => null, mapHosts = () => [], log }) {
  fs.mkdirSync(dir, { recursive: true })
  const running = new Map() // id → { events: [], done, listeners: Set, child }
  // the project's agents sit beside its code apps: <project>/agents (Platform's publisher reads them there)
  const agents = createAgentDefs({ dir: path.join(path.dirname(dir), 'agents'), sessionsFile: path.join(dir, '.agent-sessions.json'), backendPort,
    sandboxDir: path.join(path.dirname(dir), 'sandbox'), log: (m) => log(`code app agent: ${m}`) })

  const appDir = (id) => path.join(dir, id)
  const validId = (id) => /^[a-z0-9-]{4,64}$/.test(id) && fs.existsSync(path.join(appDir(id), META))
  const readMeta = (id) => JSON.parse(fs.readFileSync(path.join(appDir(id), META), 'utf8'))
  const writeMeta = (id, m) => fs.writeFileSync(path.join(appDir(id), META), JSON.stringify(m, null, 2))

  /** og-keys.json from .app.json — after a person saves keys, and after every turn (the agent must not be the one to change it). */
  function writeKeysFile(id, m = readMeta(id)) {
    const file = path.join(appDir(id), KEYS_FILE)
    const keys = m.app_keys && typeof m.app_keys === 'object' ? m.app_keys : {}
    if (!Object.keys(keys).length) { fs.rmSync(file, { force: true }); return }
    const list = Object.entries(keys).map(([name, value]) => ({ name, value }))
    fs.writeFileSync(file, JSON.stringify({ format: 'og-keys/1', keys: list }, null, 2) + '\n')
  }

  /** The keys the app declares (og-needs.json) — a bad entry is left out, not fatal: the agent wrote this file. */
  function keyNeeds(id) {
    let raw
    try { raw = JSON.parse(fs.readFileSync(path.join(appDir(id), NEEDS_FILE), 'utf8')) } catch { return [] }
    const out = []
    for (const k of Array.isArray(raw && raw.keys) ? raw.keys.slice(0, 20) : []) {
      if (!k || !KEY_NAME.test(String(k.name || '')) || out.some((x) => x.name === k.name)) continue
      const link = typeof k.link === 'string' && /^https:\/\/[^\s"'<>]{1,300}$/.test(k.link) ? k.link : ''
      out.push({ name: k.name, label: String(k.label || k.name).slice(0, 60), help: String(k.help || '').slice(0, 300), link,
                 optional: !!k.optional })
    }
    return out
  }

  function files(id) {
    const root = appDir(id)
    const out = []
    const walk = (d) => {
      for (const e of fs.readdirSync(d, { withFileTypes: true })) {
        if (e.name.startsWith('.') || HIDDEN.has(e.name) || (d === root && e.name === KEYS_FILE)) continue
        const p = path.join(d, e.name)
        if (e.isDirectory()) walk(p)
        else out.push({ path: path.relative(root, p).split(path.sep).join('/'), size: fs.statSync(p).size })
      }
    }
    walk(root)
    return out.sort((a, b) => a.path.localeCompare(b.path))
  }

  /** JSON numbers reach Bolt as Float (3 → 3.0), which an integer property or LIMIT rejects — whole numbers go as Integer. */
  function boltParams(v) {
    if (typeof v === 'number') return Number.isSafeInteger(v) ? neo4j.int(v) : v
    if (Array.isArray(v)) return v.map(boltParams)
    if (v && typeof v === 'object' && v.constructor === Object) return Object.fromEntries(Object.entries(v).map(([k, x]) => [k, boltParams(x)]))
    return v
  }

  // Records are streamed and the rest discarded at MAX_ROWS — awaiting run() would hold every
  // record of an unbounded query (MATCH (n) RETURN n on a large virtual node) in the main process.
  async function read(cypher, params = {}) {
    const s = driver().session({ database: graph, defaultAccessMode: neo4j.session.READ, fetchSize: 1000 })
    try {
      const result = s.run(cypher, boltParams(params))
      const rows = []
      let truncated = false
      for await (const rec of result) {
        if (rows.length >= MAX_ROWS) { truncated = true; break }
        rows.push(plain(rec.toObject()))
      }
      return { columns: await result.keys(), rows, ...(truncated ? { truncated: true } : {}) }
    } finally { await s.close().catch(() => {}) }
  }

  /** Classes (properties, count, one example), relationships with their ends — for the agent's prompt and og.schema(). */
  async function schema() {
    const labels = (await read('CALL db.labels() YIELD label RETURN label')).rows.map((r) => r.label).filter((l) => !l.startsWith('_'))
    const classes = []
    for (const label of labels) {
      const q = '`' + label.replace(/`/g, '') + '`'
      const [one, n] = await Promise.all([
        read(`MATCH (n:${q}) WITH n LIMIT 1 RETURN n`).catch(() => ({ rows: [] })),
        read(`MATCH (n:${q}) RETURN count(n) AS c`).catch(() => ({ rows: [{ c: null }] })),
      ])
      const example = one.rows[0] ? one.rows[0].n : null
      const properties = example ? Object.keys(example).filter((k) => !k.startsWith('_')) : []
      classes.push({ name: label, count: n.rows[0] ? n.rows[0].c : null, properties, example })
    }
    const rels = (await read('MATCH (a)-[r]->(b) RETURN DISTINCT labels(a) AS a, type(r) AS t, labels(b) AS b LIMIT 200').catch(() => ({ rows: [] }))).rows
      .map((r) => ({ from: (r.a || []).find((l) => !l.startsWith('_')), type: r.t, to: (r.b || []).find((l) => !l.startsWith('_')) }))
      .filter((r) => r.from && r.to)
    // The ontology's own relationships, edges or not: between virtual classes there are no edges in
    // the graph, and the app joins their rows itself — by the join key the relationship carries.
    const defs = (await read('MATCH (r:_OntologyRelationship) RETURN r.name AS name, r.from_class AS f, r.to_class AS t, r.description AS d, r.properties AS p').catch(() => ({ rows: [] }))).rows
    const byKey = new Map(defs.map((r) => [`${r.f}|${r.name}|${r.t}`, r]))
    for (const r of rels) r.description = (byKey.get(`${r.from}|${r.type}|${r.to}`) || {}).d || ''
    const seen = new Set(rels.map((r) => `${r.from}|${r.type}|${r.to}`))
    for (const [k, r] of byKey) {
      if (seen.has(k) || !r.f || !r.t || !r.name) continue
      let props = []
      try { props = JSON.parse(r.p || '[]') } catch { /* 깨진 속성 */ }
      const jk = Array.isArray(props) ? props.find((p) => p && p.name === 'join_key' && p.from_column && p.to_column) : null
      rels.push({ from: r.f, type: r.name, to: r.t, description: r.d || '', edges: false,
                  ...(jk ? { join: { from: jk.from_column, to: jk.to_column, ...(jk.condition ? { condition: jk.condition } : {}) } } : {}) })
    }
    // A virtual class has no instances in the graph: its properties come from the binding's column map,
    // its example from one row of the source.
    const bound = (await read('MATCH (b:_OntologyBinding) RETURN b.class_name AS name, b.column_map AS map').catch(() => ({ rows: [] }))).rows
    await Promise.all(bound.map(async (b) => {
      const c = classes.find((x) => x.name === b.name)
      if (!c) return
      let map = []
      try { map = JSON.parse(b.map || '[]') } catch { /* 깨진 매핑 */ }
      c.virtual = true
      c.count = null
      c.properties = map.filter((m) => !m.pii).map((m) => m.property || m.column)
      c.columnToProperty = Object.fromEntries(map.filter((m) => m.column).map((m) => [m.column, m.property || m.column]))
      const one = await fetchClass({ class: b.name, limit: 1 }).catch(() => null)
      c.example = one && one.rows[0] ? one.rows[0] : null
    }))
    // a join key names source columns; fetchClass() rows are keyed by property
    const propOf = (cls, col) => ((classes.find((x) => x.name === cls) || {}).columnToProperty || {})[col] || col
    for (const r of rels) if (r.join) r.join = { ...r.join, from: propOf(r.from, r.join.from), to: propOf(r.to, r.join.to) }
    for (const c of classes) delete c.columnToProperty
    return { graph, classes, relationships: rels }
  }

  /** A virtual class's rows through Studio (the binding becomes SQL on the source). */
  async function fetchClass({ class: cls, filters, limit, order_by, descending, group_by }) {
    if (!backendPort) throw Object.assign(new Error('Studio 백엔드에 연결되지 않았습니다.'), { status: 503 })
    const r = await fetch(`http://127.0.0.1:${backendPort}/api/schema/classes/${encodeURIComponent(cls)}/fetch`, {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ filters: filters || {}, limit: Math.min(Number(limit) || 500, MAX_FETCH_ROWS), order_by: order_by || '',
                             descending: !!descending, group_by: Array.isArray(group_by) ? group_by : group_by ? [group_by] : [] }),
    })
    const out = await r.json().catch(() => ({}))
    if (!r.ok || out.error || out.detail) throw Object.assign(new Error(out.error || out.detail || `HTTP ${r.status}`), { status: 400 })
    return { class: out.class, binding_kind: out.binding_kind, rows: out.entities || [], count: out.count || 0, ...(out.row_count >= 0 ? { row_count: out.row_count } : {}), ...(out.hint ? { hint: out.hint } : {}) }
  }

  function schemaBlock(s, mentioned) {
    const lines = []
    // a schema that could not be read is not an empty ontology — say so, or the agent reports "nothing published"
    if (s.error) lines.push(`(온톨로지를 읽지 못했습니다: ${s.error} — og-api schema 로 다시 읽어 보세요.)`)
    for (const c of s.classes) {
      const ex = c.example ? Object.fromEntries(Object.entries(c.example).filter(([k]) => !k.startsWith('_')).slice(0, 8)) : null
      lines.push(`- ${c.name}${mentioned.has(c.name) ? ' ★' : ''} (${c.virtual ? '가상 클래스 — fetchClass() 로 읽는다, query() 로는 0건' : `${c.count ?? '?'}건`}) 속성: ${c.properties.join(', ')}`
        + (ex ? `\n    예: ${JSON.stringify(ex)}` : ''))
    }
    lines.push('', '관계:')
    for (const r of s.relationships) {
      const join = r.join ? ` [간선 없음 — fetchClass 행을 ${r.from}.${r.join.from} = ${r.to}.${r.join.to}${r.join.condition ? ` (${r.join.condition})` : ''} 로 잇는다]`
        : r.edges === false ? ' [간선 없음]' : ''
      lines.push(`- (:${r.from})-[:${r.type}]->(:${r.to})${join}${r.description ? ` — ${r.description}` : ''}`)
    }
    return lines.join('\n')
  }

  /** The map servers this Studio lets apps reach — the rules (AGENTS.md) say how to draw a map with them. */
  function mapBlock() {
    const hosts = mapHosts()
    return hosts.length
      ? ['', '## 지도 타일 서버 (CODEAPP_MAP_HOSTS) — 앱이 이미지·fetch 로 닿을 수 있는 유일한 외부 주소', ...hosts.map((h) => `- ${h}`), '']
          .join('\n')
      : '\n## 지도 타일 서버: 없음 (CODEAPP_MAP_HOSTS=none) — 외부 지도 배경 없이 좌표만으로 그린다\n'
  }

  /** Which keys the app declares and whether a person has put each in — names only; values never go to the agent. */
  function keysBlock(id) {
    const needs = keyNeeds(id)
    if (!needs.length) return ''
    const have = readMeta(id).app_keys || {}
    return ['', '## 이 앱이 선언한 키 (og-needs.json) — 값은 사람이 Studio 화면에서 넣는다, appKey(name) 로 읽는다',
      ...needs.map((k) => `- ${k.name} (${k.label})${k.optional ? ' · 선택' : ''}: ${have[k.name] ? '입력됨' : '아직 비어 있음'}`), ''].join('\n')
  }

  function resourceBlock(resources) {
    if (!resources || !resources.length) return ''
    const lines = ['', '## 사람이 고른 자원 (★) — 재검토하지 말고 실제로 쓰세요']
    for (const r of resources) {
      const m = /^(class|prop|widget):(.*)$/.exec(r.ref || '')
      if (!m) continue
      if (m[1] === 'class') lines.push(`- 클래스 ${m[2].split('/').pop()}`)
      else if (m[1] === 'prop') lines.push(`- 속성 ${m[2].split('/').pop()}`)
    }
    return lines.length > 1 ? lines.join('\n') + '\n' : ''
  }

  const mentionedClasses = (resources) => new Set((resources || []).map((r) => {
    const m = /^(class|prop):[^/]*\/([^.]+)/.exec(r.ref || '')
    return m ? m[2] : null
  }).filter(Boolean))

  // ── actions (kinetic) ────────────────────────────────────────────────
  // An app never reaches a business system itself. It asks Studio's action proxy — the same path as
  // the chat's plan card: plan (dry-run, policy per target) → a person's approval → execute →
  // compensate. Only the routes below pass; approve · execute · compensate (the last column) only from
  // Studio's own screen (callerOf 'person'): neither the app's code nor the code app agent can.
  const ACT = [
    ['GET', /^\/act\/health$/, () => '/api/act/health', false],
    ['GET', /^\/act\/actions$/, (u) => `/api/act/actions${u.searchParams.get('class') ? `?class_name=${encodeURIComponent(u.searchParams.get('class'))}` : ''}`, false],
    ['POST', /^\/act\/plans$/, () => '/api/act/plans', false],
    ['POST', /^\/act\/plans\/by-ids$/, () => '/api/act/plans/by-ids', false],
    ['GET', /^\/act\/plans\/([\w-]+)$/, (u, m) => `/api/act/plans/${m[1]}`, false],
    ['POST', /^\/act\/plans\/([\w-]+)\/approve$/, (u, m) => `/api/act/plans/${m[1]}/approve`, true],
    ['POST', /^\/act\/plans\/([\w-]+)\/execute$/, (u, m) => `/api/act/plans/${m[1]}/execute`, true],
    ['GET', /^\/act\/runs\/([\w-]+)$/, (u, m) => `/api/act/runs/${m[1]}`, false],
    ['POST', /^\/act\/runs\/([\w-]+)\/compensate$/, (u, m) => `/api/act/runs/${m[1]}/compensate`, true],
  ]

  /** Adds each action's golden command (the build brief's sentence it realizes) from Studio's definitions. */
  async function withGolden(list) {
    const golden = {}
    for (const cls of [...new Set(list.map((a) => a.class))]) {
      try {
        const r = await fetch(`http://127.0.0.1:${backendPort}/api/schema/classes/${encodeURIComponent(cls)}/actions`)
        for (const d of ((r.ok && (await r.json()).actions) || [])) if (d.golden_command) golden[`${d.class}.${d.name}`] = d.golden_command
      } catch { /* 정의를 못 읽어도 액션은 쓴다 */ }
    }
    return list.map((a) => ({ ...a, golden_command: golden[`${a.class}.${a.action}`] || '' }))
  }

  async function act(req, res, url, who) {
    if (url.pathname === '/act/actions' && req.method === 'GET') {
      const cls = url.searchParams.get('class') || ''
      return json(res, 200, (await actionList()).filter((a) => !cls || a.class === cls))
    }
    for (const [method, re, to, person] of ACT) {
      const m = re.exec(url.pathname)
      if (!m || req.method !== method) continue
      if (person && who !== 'person') return json(res, 403, { error: '승인·실행·취소는 Studio 화면의 승인 창에서 사람이 합니다.', code: 'host_only' })
      if (!backendPort) return json(res, 503, { error: '액션 실행기에 연결되지 않았습니다.' })
      // A plan an act-mode Agent made (og.agent → out.plans) is the Agent's: kinetic-action runs a plan only for
      // its author. The person who called that Agent presses 「실행」 here, so it runs as the Agent — as in chat,
      // where the agent executes its plan once the person says so. Approval stays the person's (above, as before).
      const exec = /\/execute$/.test(url.pathname) && m[1]
      const ka = exec && agents.plannedFor(m[1], userOf(req)) && kineticAgent()
      if (ka) {
        try {
          const base = ka.url.replace(/\/+$/, '')
          const r = await fetch(`${base}${/\/api\/kinetic$/.test(base) ? '' : '/api/kinetic'}/plans/${encodeURIComponent(m[1])}/execute`,
            { method: 'POST', headers: { authorization: `Bearer ${ka.token}`, accept: 'application/json' } })
          log(`code app action: Agent plan ${m[1]} executed for ${userOf(req)?.sub} → ${r.status}`)
          res.writeHead(r.status, { 'content-type': r.headers.get('content-type') || 'application/json; charset=utf-8' })
          return res.end(await r.text())
        } catch (e) {
          return json(res, 502, { error: `액션 실행기에 닿지 못했습니다: ${e.message}` })
        }
      }
      const init = { method, headers: { 'content-type': 'application/json' } }
      if (method === 'POST') init.body = JSON.stringify(await body(req))
      try {
        const r = await fetch(`http://127.0.0.1:${backendPort}${to(url, m)}`, init)
        res.writeHead(r.status, { 'content-type': r.headers.get('content-type') || 'application/json; charset=utf-8' })
        return res.end(await r.text())
      } catch (e) {
        return json(res, 502, { error: `액션 실행기에 닿지 못했습니다: ${e.message}` })
      }
    }
    return json(res, 404, { error: '없는 액션 경로입니다.' })
  }

  /** Published actions, for the agent's prompt (empty when the action layer is off). */
  async function actionList() {
    if (!backendPort) return []
    try {
      const r = await fetch(`http://127.0.0.1:${backendPort}/api/act/actions`)
      return r.ok ? await withGolden(await r.json()) : []
    } catch { return [] }
  }

  function actionBlock(list) {
    if (!list.length) return ''
    const lines = ['', '## 이 온톨로지의 액션 — 앱에 버튼으로 연결할 수 있다 (CLAUDE.md 「액션」)']
    for (const a of list) {
      const ps = Object.entries((a.parameters && a.parameters.properties) || {})
        .map(([k, v]) => `${k}${((a.parameters.required || []).includes(k)) ? '*' : ''}(${v.description || v.type || ''})`)
      lines.push(`- ${a.class}.${a.action} — ${a.description}\n    대상 키: ${a.key_property} · 입력: ${ps.join(', ') || '없음'}`
        + (a.golden_command ? `\n    골든 커맨드: “${a.golden_command}”` : ''))
    }
    return lines.join('\n') + '\n'
  }

  /** The rules, fresh for every turn — an app made before a rule changed gets the new one (e.g. og-api for curl). */
  function writeRules(root) {
    const rules = fs.readFileSync(rulesFile, 'utf8')
    fs.writeFileSync(path.join(root, 'CLAUDE.md'), rules)   // Claude Code reads it from the working folder
    fs.writeFileSync(path.join(root, 'AGENTS.md'), rules)   // Codex too
  }

  // ── app ideas ────────────────────────────────────────────────────────
  // Before a person writes anything, the same CLI agent that writes code apps reads one ontology model — its
  // intent, golden questions (what it must answer), golden commands (what it must be able to do) and their
  // actions, classes and relationships — and recommends a few apps. Which apps is the agent's judgment; the
  // answer is kept per model and asked again only when the model changes (or a person asks: 「다시 추천」).
  const ideasFile = path.join(dir, IDEAS_FILE)
  const ideaRuns = new Map() // model name → { started_at, child }
  const readIdeas = () => { try { return JSON.parse(fs.readFileSync(ideasFile, 'utf8')) } catch { return {} } }
  const writeIdeas = (all) => {
    const tmp = `${ideasFile}.${process.pid}.tmp`
    fs.writeFileSync(tmp, JSON.stringify(all, null, 2))
    fs.renameSync(tmp, ideasFile)
  }

  /** The model's definition from Studio (/api/schemas: intent, golden questions and commands, classes, relationships). */
  async function modelDef(name) {
    if (!backendPort) throw Object.assign(new Error('Studio 백엔드에 연결되지 않았습니다.'), { status: 503 })
    const r = await fetch(`http://127.0.0.1:${backendPort}/api/schemas`)
    const out = await r.json().catch(() => ({}))
    if (!r.ok || out.error) throw Object.assign(new Error(out.error || `온톨로지 모델을 읽지 못했습니다 (HTTP ${r.status})`), { status: 502 })
    const all = out.schemas || []
    const m = name ? all.find((s) => s.name === name) : all[0]
    if (!m) throw Object.assign(new Error(name ? `그 온톨로지 모델이 없습니다: ${name}` : '온톨로지 모델이 없습니다.'), { status: 404 })
    return m
  }

  /** What the ideas are made of: the definition, its classes as the graph has them (count, one example) and its actions. */
  async function ideaSource(name) {
    const m = await modelDef(name)
    const names = new Set((m.classes || []).map((c) => c.class_name))
    const [g, actions] = await Promise.all([schema().catch(() => ({ classes: [] })), actionList()])
    const inGraph = new Map(g.classes.map((c) => [c.name, c]))
    const propNames = (ps) => (Array.isArray(ps) ? ps : []).map((p) => (typeof p === 'string' ? p : p && p.name)).filter(Boolean)
    const classes = (m.classes || []).map((c) => {
      const x = inGraph.get(c.class_name) || {}
      const virtual = !!x.virtual || c.binding_kind === 'virtual'
      // `properties` (for the prompt) prefers the graph's keys — what the app will actually read;
      // `defined` (for the fingerprint) is the model's own definition, so new data never asks again.
      return { name: c.class_name, description: c.description || '', virtual,
               properties: (x.properties && x.properties.length ? x.properties : propNames(c.properties)).slice(0, 24),
               defined: propNames(c.properties),
               count: virtual ? null : x.count ?? c.entity_count ?? null, example: x.example || null }
    })
    return {
      model: { name: m.name, intent: m.intent || '', description: m.description || '' },
      questions: (m.golden_questions || []).map(sentenceOf).filter(Boolean),
      commands: (m.golden_commands || []).map(sentenceOf).filter(Boolean),
      classes,
      relationships: (m.relationships || []).map((r) => ({ from: r.from_class, type: r.name, to: r.to_class, description: r.description || '' })),
      actions: actions.filter((a) => names.has(a.class)),
    }
  }

  /** Changes when the model's definition changes — not when the data does: counts, examples and the keys
   *  one example node happens to have are left out; the properties are the model's own (`defined`). */
  function ideaFingerprint(src) {
    const basis = {
      lang: lang.lang, model: src.model, questions: src.questions, commands: src.commands,
      classes: src.classes.map((c) => [c.name, [...(c.defined || [])].sort()]).sort(),
      relationships: src.relationships.map((r) => `${r.from}|${r.type}|${r.to}`).sort(),
      actions: src.actions.map((a) => `${a.class}.${a.action}|${a.golden_command || ''}`).sort(),
    }
    return crypto.createHash('sha256').update(JSON.stringify(basis)).digest('hex').slice(0, 16)
  }

  function ideaPrompt(src) {
    const numbered = (list) => list.map((s, i) => `${i + 1}. ${s}`)
    const cls = src.classes.map((c) => {
      const ex = c.example ? Object.fromEntries(Object.entries(c.example).filter(([k]) => !k.startsWith('_')).slice(0, 6)) : null
      return `- ${c.name}${c.description ? ` — ${c.description}` : ''} (${c.virtual ? '원천 테이블에서 바로 읽는 가상 클래스' : `${c.count ?? '?'}건`})`
        + ` 속성: ${c.properties.join(', ') || '(모름)'}` + (ex ? `\n    예: ${JSON.stringify(ex).slice(0, 400)}` : '')
    })
    const rels = src.relationships.map((r) => `- (:${r.from})-[:${r.type}]->(:${r.to})${r.description ? ` — ${r.description}` : ''}`)
    const acts = src.actions.map((a) => `- ${a.class}.${a.action} — ${a.description || ''}${a.golden_command ? ` (골든 커맨드: “${a.golden_command}”)` : ''}`)
    return [
      '# 할 일: 이 온톨로지 모델로 만들 코드 앱 아이디어를 3~4개 추천한다',
      '',
      '코드 앱은 에이전트가 이 온톨로지 위에 쓰는 정적 Vue 앱이다. 온톨로지를 읽기 전용으로 질의해 표 · 차트 · 지도로 보여 주고,',
      '온톨로지의 액션을 버튼으로 부를 수 있다(계획 → 사람 승인 → 실행). 데이터를 직접 바꾸지는 못한다.',
      '',
      '아래 모델의 목적, 골든 퀘스천(이 온톨로지가 답해야 하는 질문), 골든 커맨드(이 온톨로지가 실행할 수 있어야 하는 지시)와',
      '액션을 보고, 이 업무를 하는 사람이 날마다 열어 쓸 만한 앱을 고른다.',
      '- 아이디어마다 쓰는 사람과 여는 때(무엇을 판단하거나 처리하려고 여는지)가 서로 달라야 한다.',
      '- 가장 쓸모 있는 것을 첫째로 둔다. 골든 커맨드가 있으면 첫째 아이디어는 관련 골든 퀘스천에 답하는 화면과',
      '  그 커맨드를 실행하는 버튼을 한 화면에 묶는다.',
      '- 골든 퀘스천과 골든 커맨드가 아이디어들에 골고루 쓰이게 하고, 번호로 적는다.',
      '- 0건인 클래스에만 기대는 화면은 내지 않는다. 목록에 없는 클래스 · 속성 · 액션을 지어내지 않는다.',
      '- 도구를 쓰지 말고 아래 내용만으로 판단한다.',
      '',
      `## 모델: ${src.model.name}`,
      ...(src.model.intent ? [`목적: ${src.model.intent}`] : []),
      ...(src.model.description ? [`설명: ${src.model.description}`] : []),
      '', '## 골든 퀘스천', ...(src.questions.length ? numbered(src.questions) : ['(없음)']),
      '', '## 골든 커맨드', ...(src.commands.length ? numbered(src.commands) : ['(없음)']),
      '', '## 클래스', ...cls,
      '', '## 관계', ...(rels.length ? rels : ['(없음)']),
      '', '## 액션', ...(acts.length ? acts : ['(없음 — 이 모델에는 실행할 액션이 없다)']),
      '',
      '## 답 — JSON 하나만, 앞뒤에 다른 글 없이',
      '{"ideas": [{"name": "앱 이름(20자 이내)", "summary": "누가 무엇을 하려고 여는지 한 문장",',
      ' "features": ["화면에 있는 것 2~4개, 짧게"], "questions": [답하는 골든 퀘스천 번호], "commands": [실행하는 골든 커맨드 번호],',
      ' "classes": ["쓰는 클래스 이름"], "prompt": "코드 앱 에이전트에게 그대로 줄 요청 3~5문장, 한 줄로 — 쓰는 클래스는 @클래스이름 으로(예: @Shipment)"}]}',
      IDEA_LANG(),
    ].join('\n')
  }

  /** Asks the agent (code_app_turn.py, mode "ideas": no tools) and keeps the answer — or why there is none — per model. */
  function runIdeas(src, fingerprint) {
    const key = src.model.name
    if (ideaRuns.has(key)) return ideaRuns.get(key)
    const work = path.join(dir, IDEAS_WORK)
    fs.mkdirSync(work, { recursive: true })
    const run = { started_at: new Date().toISOString() }
    ideaRuns.set(key, run)
    let child
    try { child = spawnTurn() } catch (e) {
      ideaRuns.delete(key)
      throw Object.assign(new Error(`에이전트를 시작하지 못했습니다: ${e.message || e}`), { status: 500 })
    }
    run.child = child
    let buf = '', final = null, error = '', agent = '', stderr = ''
    child.stdout.setEncoding('utf8')
    child.stdout.on('data', (chunk) => {
      buf += chunk
      if (buf.length > 4 << 20 && buf.indexOf('\n') < 0) buf = ''
      let i
      while ((i = buf.indexOf('\n')) >= 0) {
        const line = buf.slice(0, i); buf = buf.slice(i + 1)
        let ev
        try { ev = JSON.parse(line) } catch { continue }
        if (ev.kind === 'final') final = ev.text || ''
        else if (ev.kind === 'error' && !error) error = ev.message || ''
        else if (ev.kind === 'token' && ev.agent) agent = ev.agent
      }
    })
    child.stderr.on('data', (d) => { stderr = (stderr + d).slice(-2000) })
    child.on('error', (e) => { error = error || String(e.message || e) })
    child.on('close', (code) => {
      ideaRuns.delete(key)
      const entry = { fingerprint, lang: lang.lang, agent, generated_at: new Date().toISOString(),
                      seconds: Math.round((Date.now() - Date.parse(run.started_at)) / 1000) }
      try {
        if (run.stopped) throw new Error('추천을 멈췄습니다.')
        if (!final && (error || code !== 0)) throw new Error(error || `에이전트가 끝나지 못했습니다 (exit ${code}) ${stderr.slice(-300)}`)
        entry.ideas = parseIdeas(final, src)
      } catch (e) {
        entry.error = String(error || e.message || e).slice(0, 600)
      }
      const all = readIdeas()
      all[key] = entry
      try { writeIdeas(all) } catch (e) { log(`code app ideas: ${IDEAS_FILE} — ${e.message}`) }
      log(`code app ideas: ${key} — ${entry.ideas ? `${entry.ideas.length} ideas` : `failed: ${entry.error}`} (${entry.seconds} s${agent ? `, ${agent}` : ''})`)
    })
    child.stdin.on('error', () => {})
    child.stdin.end(JSON.stringify({ mode: 'ideas', prompt: ideaPrompt(src), cwd: work, session_id: crypto.randomUUID(), resume: false, api_base: '' }))
    return run
  }

  /** The ideas for one model: kept ones while the model is the same, otherwise a new recommendation starts. */
  async function ideas(name, { refresh = false } = {}) {
    const busy = name && ideaRuns.get(name)
    if (busy) return { status: 'running', schema: name, started_at: busy.started_at }
    const src = await ideaSource(name)
    const key = src.model.name
    const basis = { schema: key, questions: src.questions.length, commands: src.commands.length, classes: src.classes.length, actions: src.actions.length }
    if (ideaRuns.has(key)) return { status: 'running', ...basis, started_at: ideaRuns.get(key).started_at }
    if (!src.classes.length) return { status: 'empty', ...basis }
    const fingerprint = ideaFingerprint(src)
    const have = readIdeas()[key]
    if (!refresh && have && have.fingerprint === fingerprint) {
      return have.ideas
        ? { status: 'ready', ...basis, ideas: have.ideas, agent: have.agent || '', generated_at: have.generated_at }
        : { status: 'error', ...basis, error: have.error || '', generated_at: have.generated_at }
    }
    const run = runIdeas(src, fingerprint)
    return { status: 'running', ...basis, started_at: run.started_at }
  }

  /** The picked idea, for the agent's first turn: what this app has to answer and to do. */
  function ideaBlock(idea) {
    if (!idea) return ''
    const lines = ['', `## 고른 앱 아이디어 — 「${idea.name}」 (온톨로지 모델 · 골든 퀘스천 · 골든 커맨드로 추천받은 것)`]
    if (idea.summary) lines.push(idea.summary)
    if (idea.features.length) lines.push('화면에 둘 것:', ...idea.features.map((f) => `- ${f}`))
    if (idea.questions.length) lines.push('', '이 앱이 화면에서 바로 답해야 하는 골든 퀘스천 — 질의를 og-api 로 시험해 답이 실제로 나오는지 확인한다:', ...idea.questions.map((q) => `- ${q}`))
    if (idea.commands.length) lines.push('', '이 앱에서 실행할 수 있어야 하는 골든 커맨드 — 아래 액션 목록에서 그 커맨드의 액션을 찾아 버튼으로 잇는다(CLAUDE.md 「액션」):', ...idea.commands.map((c) => `- ${c}`))
    lines.push('', '사람의 요청이 이 아이디어와 다르면 사람의 요청을 따른다.')
    return lines.join('\n') + '\n'
  }

  async function create({ name, text, resources, idea }) {
    const id = `app-${crypto.randomBytes(4).toString('hex')}`
    const root = appDir(id)
    fs.mkdirSync(root, { recursive: true })
    for (const f of fs.readdirSync(templateDir)) fs.copyFileSync(path.join(templateDir, f), path.join(root, f))
    writeRules(root)
    const now = new Date().toISOString()
    const title = (name || '').trim() || (text || '').replace(/@/g, '').trim().slice(0, 28) || lang.tr('새 앱')
    const picked = cleanIdea(idea)
    writeMeta(id, { id, name: title, prompt: text, resources: resources || [], ...(picked ? { idea: picked } : {}), created_at: now, updated_at: now,
                    session_id: crypto.randomUUID(), turns: [] })
    return { id, name: title }
  }

  function startTurn(id, { text, resources }) {
    if (running.get(id) && !running.get(id).done) throw Object.assign(new Error('에이전트가 아직 일하는 중입니다.'), { status: 409 })
    const meta = readMeta(id)
    const first = meta.turns.length === 0
    writeRules(appDir(id))
    // The turn is registered and answered at once: the prompt needs the ontology's schema and
    // actions, which can take seconds on a large graph, and until the reply the screen cannot
    // tell a request on its way from one that was lost. Progress and failure arrive as events.
    const turn = { text, resources: resources || [], started_at: new Date().toISOString(), events: [], dropped: 0, done: false, listeners: new Set() }
    running.set(id, turn)
    const push = (ev) => {
      ev = slim(ev)
      turn.events.push(ev)
      // keep the request (events[0]) and the latest ones; `dropped` keeps ?from= offsets valid
      if (turn.events.length > MAX_EVENTS) turn.dropped += turn.events.splice(1, turn.events.length - MAX_EVENTS).length
      for (const fn of turn.listeners) fn(ev)
    }
    turn.push = push
    push({ kind: 'user', text, resources: resources || [] })
    push({ kind: 'status', phase: 'preparing' })
    const finish = (code, final, stderr) => {
      if (turn.done) return
      if (!fs.existsSync(appDir(id))) { // deleted while it ran — nothing to record
        turn.done = true
        if (running.get(id) === turn) running.delete(id)
        turn.listeners.clear(); turn.events = []; turn.child = null
        return
      }
      const stopped = !!turn.stopping
      if (stopped && !turn.events.some((e) => e.kind === 'stopped')) push({ kind: 'stopped' })
      if (!stopped && code !== 0 && !turn.events.some((e) => e.kind === 'error')) push({ kind: 'error', message: `에이전트 실행이 끝나지 못했습니다 (exit ${code}) ${(stderr || '').slice(-300)}` })
      const m = readMeta(id)
      // only the last turn is replayed (events()); older turns keep their report, not their events
      for (const t of m.turns) delete t.events
      m.turns.push({ text, resources: resources || [], started_at: turn.started_at, finished_at: new Date().toISOString(),
                     ok: !stopped && code === 0, ...(stopped ? { stopped: true } : {}), report: final ? final.text : '', events: turn.events.filter((e) => e.kind !== 'status' && (e.kind !== 'token' || e.text)).slice(-400) })
      m.updated_at = new Date().toISOString()
      writeMeta(id, m)
      try { writeKeysFile(id, m) } catch (e) { log(`code app ${id}: ${KEYS_FILE} — ${e.message}`) }
      turn.done = true
      push({ kind: 'done', ok: !stopped && code === 0, ...(stopped ? { stopped: true } : {}) })
      // the turn is in .app.json now: free its events (a later events() replays from there)
      if (running.get(id) === turn) running.delete(id)
      turn.listeners.clear(); turn.events = []; turn.child = null
      log(`code app ${id}: turn ${m.turns.length} ${stopped ? 'stopped' : code === 0 ? 'ok' : 'failed'} (${Math.round((Date.now() - Date.parse(turn.started_at)) / 1000)} s)`)
    }
    Promise.all([schema().catch((e) => ({ classes: [], relationships: [], error: e.message })), actionList()]).then(([s, actions]) => {
      const prompt = first
        ? [`# 만들 앱: ${meta.name}`, '', '## 사람의 요청', text, resourceBlock(resources), ideaBlock(meta.idea),
           '## 발행된 온톨로지 (그래프 ' + graph + ')', schemaBlock(s, mentionedClasses(resources)), actionBlock(actions), agents.block(), mapBlock(), keysBlock(id), '',
           '규칙은 이 폴더의 CLAUDE.md(AGENTS.md)에 있습니다. 질의를 og-api 로 시험한 뒤 index.html · app.js · style.css 를 완성하세요. ' + REPLY_LANG()].join('\n')
        : [text, resourceBlock(resources), mapBlock(), keysBlock(id), '(같은 앱을 고칩니다. 바뀐 질의는 og-api 로 다시 시험하세요. ' + REPLY_LANG() + ')'].join('\n')
      if (turn.stopping) return finish(130, null, '') // stopped while the prompt was being made
      const child = spawnTurn()
      turn.child = child
      let buf = ''
      child.stdout.setEncoding('utf8')
      child.stdout.on('data', (chunk) => {
        buf += chunk
        // a line without an end (not one of ours) is dropped rather than kept growing
        if (buf.length > 4 << 20 && buf.indexOf('\n') < 0) buf = ''
        let i
        while ((i = buf.indexOf('\n')) >= 0) {
          const line = buf.slice(0, i); buf = buf.slice(i + 1)
          if (!line.trim()) continue
          try {
            const ev = JSON.parse(line)
            if (ev.kind === 'token' && !ev.text) continue
            push(ev)
          } catch { /* not ours */ }
        }
      })
      let stderr = ''
      child.stderr.on('data', (d) => { stderr = (stderr + d).slice(-2000) })
      child.on('error', (e) => { stderr += String(e.message || e) })
      child.on('close', (code) => finish(code, [...turn.events].reverse().find((e) => e.kind === 'final'), stderr))
      child.stdin.on('error', () => {})
      child.stdin.end(JSON.stringify({ prompt, cwd: appDir(id), session_id: meta.session_id, resume: !first, api_base: `http://127.0.0.1:${webPort}/codeapps/api` }))
      push({ kind: 'status', phase: 'started' })
    }).catch((e) => {
      if (turn.done) return
      push({ kind: 'error', message: `에이전트를 시작하지 못했습니다: ${e.message || e}` })
      finish(1, null, '')
    })
    return { started: true, started_at: turn.started_at }
  }

  /** The person's 「멈춤」: ends the running turn (finish() records it as stopped, not failed). */
  function stopTurn(id) {
    const turn = running.get(id)
    if (!turn || turn.done) throw Object.assign(new Error('멈출 작업이 없습니다.'), { status: 409 })
    if (!turn.stopping) {
      turn.stopping = true
      turn.push({ kind: 'status', phase: 'stopping' })
      if (turn.child) killTree(turn.child)
    }
    return { stopping: true }
  }

  // ── HTTP ─────────────────────────────────────────────────────────────
  const json = (res, code, body) => { res.writeHead(code, { 'content-type': 'application/json; charset=utf-8' }); res.end(JSON.stringify(body)) }
  const fromApp = (who, url, method) => who === 'app' && !appRoute(method, url.pathname)
  const body = (req, max = 1 << 20) => new Promise((resolve, reject) => {
    let s = ''
    req.on('data', (d) => {
      s += d
      if (s.length > max) { s = ''; req.destroy(); reject(Object.assign(new Error('요청 본문이 너무 큽니다.'), { status: 413 })) }
    })
    req.on('end', () => { try { resolve(s ? JSON.parse(s) : {}) } catch { resolve({}) } })
  })

  function events(req, res, id, from) {
    res.writeHead(200, { 'content-type': 'text/event-stream; charset=utf-8', 'cache-control': 'no-cache', connection: 'keep-alive' })
    const send = (ev) => res.write(`data: ${JSON.stringify(ev)}\n\n`)
    const turn = running.get(id)
    if (!turn) {
      // nothing in memory (the app was restarted): replay the last stored turn
      const last = readMeta(id).turns.slice(-1)[0]
      // the stored events start with the request unless the 400-event slice cut it — send it once either way
      if (last) {
        const evs = last.events || []
        const request = evs[0] && evs[0].kind === 'user' ? evs[0] : { kind: 'user', text: last.text, resources: last.resources }
        send(request)
        for (const e of evs) if (e !== request) send(e)
      }
      send({ kind: 'done', ok: last ? last.ok : true, replay: true })
      return res.end()
    }
    for (const e of turn.events.slice(Math.max(0, from - turn.dropped))) send(e)
    if (turn.done) return res.end()
    const fn = (ev) => { send(ev); if (ev.kind === 'done') res.end() }
    turn.listeners.add(fn)
    const ping = setInterval(() => res.write(': ping\n\n'), 15000)
    req.on('close', () => { turn.listeners.delete(fn); clearInterval(ping) })
  }

  async function handle(req, res, u) {
    const url = new URL(u, 'http://x')
    const parts = url.pathname.split('/').filter(Boolean) // ['apps', id, 'turns'] …
    const who = callerOf(req)
    // a sandboxed app reaches its routes cross-origin (CORS); the rest of /codeapps/api is not for it
    if (who === 'app') for (const [k, v] of Object.entries(APP_CORS)) res.setHeader(k, v)
    if (req.method === 'OPTIONS') { res.writeHead(204, appRoute('POST', url.pathname) || appRoute('GET', url.pathname) ? APP_CORS : {}); return res.end() }
    if (fromApp(who, url, req.method)) return json(res, 403, { error: '앱에서는 쓸 수 없는 경로입니다.', code: 'app_forbidden' })
    try {
      if (url.pathname === '/query' && req.method === 'POST') {
        const { cypher, params } = await body(req)
        if (!cypher || typeof cypher !== 'string') return json(res, 400, { error: 'cypher 가 없습니다.' })
        if (isWrite(cypher)) return json(res, 403, { error: '읽기 전용입니다 — CREATE·MERGE·SET·DELETE 같은 쓰기 절은 쓸 수 없습니다.' })
        try { return json(res, 200, await read(cypher, params || {})) } catch (e) { return json(res, 400, { error: String(e.message || e).replace(/^.*?ERROR:\s*/s, '').slice(0, 600) }) }
      }
      if (url.pathname === '/fetch' && req.method === 'POST') {
        const b = await body(req)
        if (!b.class || typeof b.class !== 'string') return json(res, 400, { error: 'class 가 없습니다.' })
        try { return json(res, 200, await fetchClass(b)) } catch (e) { return json(res, e.status || 400, { error: String(e.message || e).slice(0, 600) }) }
      }
      if (url.pathname === '/schema') return json(res, 200, await schema())
      if (url.pathname.startsWith('/act/')) return act(req, res, url, who)
      if (await agents.handle(req, res, url, { json, body, who })) return
      if (url.pathname === '/ideas') {
        // a recommendation runs the agent: only Studio's own screen asks for one (not an app, not og-api)
        if (who !== 'person') return json(res, 403, { error: '앱 추천은 Studio 화면에서 받습니다.' })
        if (req.method === 'POST') {
          const b = await body(req)
          return json(res, 200, await ideas(String(b.schema || ''), { refresh: true }))
        }
        return json(res, 200, await ideas(url.searchParams.get('schema') || ''))
      }
      if (parts[0] !== 'apps') return json(res, 404, { error: 'not found' })
      if (parts.length === 1) {
        if (req.method === 'POST') {
          const b = await body(req)
          return json(res, 200, await create({ name: b.name, text: b.text, resources: b.resources, idea: b.idea }))
        }
        const list = fs.readdirSync(dir).filter(validId).map((id) => {
          const m = readMeta(id)
          const t = running.get(id)
          const last = m.turns[m.turns.length - 1]
          return { id, name: m.name, updated_at: m.updated_at, turns: m.turns.length, running: !!(t && !t.done), ok: last ? last.ok : null, stopped: !!(last && last.stopped) }
        }).sort((a, b) => String(b.updated_at).localeCompare(String(a.updated_at)))
        return json(res, 200, { apps: list })
      }
      const id = parts[1]
      if (!validId(id)) return json(res, 404, { error: '그 앱이 없습니다.' })
      if (parts.length === 2) {
        if (req.method === 'DELETE') {
          const t = running.get(id); if (t && !t.done) { t.stopping = true; killTree(t.child) }
          running.delete(id)
          fs.rmSync(appDir(id), { recursive: true, force: true })
          return json(res, 200, { deleted: true })
        }
        const m = readMeta(id)
        const t = running.get(id)
        return json(res, 200, { ...m, key_needs: keyNeeds(id), turns: m.turns.map((x) => ({ text: x.text, resources: x.resources, ok: x.ok, stopped: !!x.stopped, report: x.report, started_at: x.started_at, finished_at: x.finished_at })),
                                running: !!(t && !t.done), running_since: t && !t.done ? t.started_at : null, files: files(id), url: `/apps/${id}/` })
      }
      if (parts[2] === 'keys' && req.method === 'PUT') {
        if (who !== 'person') return json(res, 403, { error: '키는 Studio 화면에서 사람이 넣습니다.' })
        const b = await body(req)
        const keys = {}
        for (const [k, v] of Object.entries(b && typeof b.keys === 'object' && b.keys ? b.keys : {})) {
          const val = String(v ?? '').trim()
          if (!val) continue
          if (!KEY_NAME.test(k)) return json(res, 400, { error: `키 이름이 올바르지 않습니다: ${k}` })
          if (!KEY_VALUE.test(val)) return json(res, 400, { error: `${k} 에 쓸 수 없는 글자가 있습니다(영문·숫자·. _ ~ + / = : - 만, 500자 이하).` })
          keys[k] = val
        }
        const m = readMeta(id)
        if (Object.keys(keys).length) m.app_keys = keys
        else delete m.app_keys
        writeMeta(id, m)
        writeKeysFile(id, m)
        return json(res, 200, { app_keys: keys, key_needs: keyNeeds(id) })
      }
      if (parts[2] === 'stop' && req.method === 'POST') {
        if (who !== 'person') return json(res, 403, { error: '멈춤은 Studio 화면에서 사람이 합니다.' })
        return json(res, 200, stopTurn(id))
      }
      if (parts[2] === 'turns' && req.method === 'POST') {
        const b = await body(req)
        if (!b.text || !String(b.text).trim()) return json(res, 400, { error: '무엇을 만들지 적어 주세요.' })
        return json(res, 200, await startTurn(id, { text: String(b.text), resources: b.resources || [] }))
      }
      if (parts[2] === 'launch') return json(res, 200, { url: `/apps/${id}/` })
      if (parts[2] === 'events') return events(req, res, id, Number(url.searchParams.get('from') || 0))
      if (parts[2] === 'file') {
        const rel = url.searchParams.get('path') || ''
        const file = path.join(appDir(id), path.normalize(rel).replace(/^(\.\.[/\\])+/, ''))
        if (!file.startsWith(appDir(id) + path.sep) || HIDDEN.has(path.basename(file)) || !fs.existsSync(file)) return json(res, 404, { error: '그 파일이 없습니다.' })
        return json(res, 200, { path: rel, text: head(file, MAX_FILE_CHARS) })
      }
      return json(res, 404, { error: 'not found' })
    } catch (e) {
      return json(res, e.status || 500, { error: e.message })
    }
  }

  /** /apps/_runtime/* and /apps/<id>/* — static, never cached (the agent rewrites files). */
  function serve(req, res, u) {
    const p = decodeURIComponent(new URL(u, 'http://x').pathname)
    const m = /^\/([^/]+)(\/.*)?$/.exec(p)
    if (!m) { res.writeHead(404); return res.end() }
    if (m[1] === '_approve') {
      res.writeHead(200, { 'content-type': MIME['.html'], 'cache-control': 'no-store', 'content-security-policy': APPROVE_CSP, 'x-frame-options': 'DENY' })
      return res.end(lang.inject(APPROVE_PAGE))
    }
    let root
    if (m[1] === '_runtime') root = runtimeDir
    else if (validId(m[1])) root = appDir(m[1])
    else { res.writeHead(404, { 'content-type': 'text/plain; charset=utf-8' }); return res.end('그 앱이 없습니다.') }
    if (!m[2]) { res.writeHead(302, { location: `/apps/${m[1]}/` }); return res.end() }
    let rel = m[2] === '/' ? '/index.html' : m[2]
    const file = path.join(root, path.normalize(rel).replace(/^(\.\.[/\\])+/, ''))
    if (!file.startsWith(root + path.sep) || HIDDEN.has(path.basename(file)) || path.basename(file).startsWith('.') || !fs.existsSync(file) || fs.statSync(file).isDirectory()) {
      res.writeHead(404, { 'content-type': 'text/plain; charset=utf-8' }); return res.end('없는 파일입니다.')
    }
    const runtime = m[1] === '_runtime'
    // modules load in CORS mode from the app's opaque origin, hence ACAO; the SDK revalidates (it changes with Studio)
    res.writeHead(200, { 'content-type': MIME[path.extname(file)] || 'application/octet-stream', 'access-control-allow-origin': '*',
      'cache-control': runtime ? (/^\/og[\w-]*\.(js|css)$/.test(rel) ? 'no-cache' : 'max-age=3600') : 'no-store',
      ...(runtime ? {} : { 'content-security-policy': appCsp(mapHosts()), 'x-content-type-options': 'nosniff' }) })
    // English mode: the SDK's dialogs and any Korean the app shows go through the translator
    if (path.extname(file) === '.html' && lang.lang === 'en') return res.end(lang.inject(fs.readFileSync(file, 'utf8')))
    fs.createReadStream(file).pipe(res)
  }

  /** The first `max` bytes of a file — an agent-written data dump is not read whole. */
  function head(file, max) {
    const fd = fs.openSync(file, 'r')
    try {
      const b = Buffer.alloc(Math.min(max, fs.fstatSync(fd).size))
      return b.toString('utf8', 0, fs.readSync(fd, b, 0, b.length, 0))
    } finally { fs.closeSync(fd) }
  }

  function stopAll() {
    for (const t of running.values()) if (!t.done) { t.stopping = true; killTree(t.child) }
    for (const r of ideaRuns.values()) if (r.child) { r.stopped = true; killTree(r.child) }
  }

  return { handle, serve, stopAll, schema, isWrite }
}

module.exports = { createCodeApps, isWrite, callerOf, appRoute, APP_CSP, appCsp, parseMapHosts, DEFAULT_MAP_HOSTS, parseIdeas, cleanIdea }
