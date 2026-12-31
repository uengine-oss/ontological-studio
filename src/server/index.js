'use strict'
// Ontological Studio — server mode. The same services as the desktop app (src/main/runtime.js),
// run by plain Node with no window, reached from a browser after signing in with the Process GPT
// account (src/main/auth.js).
//
//   node src/server/index.js            (or: npm run server)
//
// Inside, everything stays as in the desktop app: every process listens on 127.0.0.1 and the
// local origin (web.js) is the one the services call each other through. Two listeners are added
// in front, and only these face the network — both behind sign-in:
//   STUDIO_PORT          Studio (the SPA, /api, data fabric, code apps)   → the local origin
//   STUDIO_PORTAL_PORT   Ontological portal (graph console)               → the portal
// and one on 127.0.0.1 only, for the services of this machine: the MCP project gateway
// (STUDIO_MCP_GATEWAY_PORT, 27811) that Studio's MCP forwards a call for another project through.
// Settings: <data>/server.env (made from resources/server.env.example on the first start); the
// environment overrides it. Data: $ONTOLOGICAL_STUDIO_USER_DATA, default ~/.local/share/ontological-studio.
//
// Projects (src/main/projects.js), each person their own: the project someone chose (home or the
// Studio rail) is kept per person — cookie og_project, and per account in <data>/project-choices.json —
// and their requests go to that project's services. Each project runs in a worker process of its
// own (worker.js, own ports); the default project's always runs (its ports are the ones other
// services on this machine call), the others start when someone opens them and stop after
// STUDIO_PROJECT_IDLE_MINUTES (30) without requests. Making, renaming and deleting a project need a
// Process GPT admin (/app/projects). From the command line:
//   node src/server/index.js project list
//   node src/server/index.js project create "<name>" [--sample] [--open]
//        [--neo4j bolt://host:7687 [--user neo4j] [--database neo4j] [--accept-data]]
//        its graph in a Neo4j you run (src/main/graph-store.js); password: NEO4J_PASSWORD, or typed when asked
//   node src/server/index.js project neo4j <id> --neo4j … [--user …] [--database …]   (that address or account changed)
//   node src/server/index.js project open <id>          (the one people start in; STUDIO_PROJECT overrides)
//   node src/server/index.js project remove <id>        (server stopped)
const fs = require('fs')
const os = require('os')
const path = require('path')
const http = require('http')
const crypto = require('crypto')
const { runtimePaths } = require('../main/runtime')
const { createProjects, DEFAULT } = require('../main/projects')
const graphStore = require('../main/graph-store')
const { readUserEnv } = require('../main/services')
const { proxy } = require('../main/web')
const { createCodeAppGate } = require('./codeapp-gate')
const { HEADER: USER_HEADER, signUser } = require('../main/caller-user')
const { createWorkers, createGateway } = require('../main/mcp-gateway')
const { createAuth } = require('../main/auth')
const { withActivity } = require('./activity')
const { version } = require('../../package.json')

const ROOT = path.resolve(__dirname, '..', '..')
const rt = runtimePaths(ROOT)
const userData = path.resolve(process.env.ONTOLOGICAL_STUDIO_USER_DATA || process.env.ONTOLOGY_LITE_USER_DATA
  || path.join(process.env.XDG_DATA_HOME || path.join(os.homedir(), '.local', 'share'), 'ontological-studio'))
const projects = createProjects(userData)
if (process.argv[2] === 'project') return void require('./project-cli')({ projects, userData, op: process.argv[3], args: process.argv.slice(4) })
// the project people start in (no choice of their own yet)
const startProject = () => {
  const want = process.env.STUDIO_PROJECT || process.env.ONTOLOGICAL_STUDIO_PROJECT
  return (want && projects.get(want)) ? want : projects.active()
}
if (!projects.get(startProject())) { console.error(`없는 프로젝트입니다: ${startProject()} (node src/server/index.js project list)`); process.exit(1) }
fs.mkdirSync(path.join(userData, 'logs'), { recursive: true })

const logFile = path.join(userData, 'logs', 'server.log')
function log(msg) {
  const line = `${new Date().toISOString()} ${msg}\n`
  fs.appendFileSync(logFile, line)
  process.stdout.write(line)
}

// ── settings ──
const serverEnv = path.join(userData, 'server.env')
if (!fs.existsSync(serverEnv)) {
  fs.copyFileSync(path.join(rt.resources, 'server.env.example'), serverEnv)
  fs.chmodSync(serverEnv, 0o600)
}
const conf = { ...readUserEnv(serverEnv), ...pick(process.env) }
function pick(env) {
  const out = {}
  for (const [k, v] of Object.entries(env)) if (/^(STUDIO_|SUPABASE_|PROCESS_GPT_)/.test(k)) out[k] = v
  return out
}
const HOST = conf.STUDIO_HOST || '0.0.0.0'
const UI_PORT = Number(conf.STUDIO_PORT || 27080)
const PORTAL_PORT = Number(conf.STUDIO_PORTAL_PORT || 27074)
const authOn = (conf.STUDIO_AUTH || 'supabase').toLowerCase() !== 'off'
const publicMcp = /^(1|true|yes|on)$/i.test(conf.STUDIO_PUBLIC_MCP || '')
const IDLE_MS = Number(conf.STUDIO_PROJECT_IDLE_MINUTES || 30) * 60000

// One server per data folder. (Not in run/: that is the default project's pid folder, which its worker reaps.)
const lockFile = path.join(userData, 'server.pid')
try {
  const pid = Number(fs.readFileSync(lockFile, 'utf8'))
  if (pid && pid !== process.pid) { process.kill(pid, 0); console.error(`이미 실행 중입니다 (pid ${pid}, 데이터 ${userData})`); process.exit(1) }
} catch {}
fs.writeFileSync(lockFile, String(process.pid))

// ── where the browser is ──
const proto = (req) => (req.headers['x-forwarded-proto'] || (req.socket.encrypted ? 'https' : 'http')).split(',')[0].trim()
const hostname = (req) => { try { return new URL(`http://${req.headers.host}`).hostname } catch { return 'localhost' } }
const uiOrigin = (req) => (conf.STUDIO_PUBLIC_URL || `${proto(req)}://${hostname(req)}:${UI_PORT}`).replace(/\/$/, '')
const portalOrigin = (req) => (conf.STUDIO_PORTAL_PUBLIC_URL || `${proto(req)}://${hostname(req)}:${PORTAL_PORT}`).replace(/\/$/, '')

function authSecret() {
  const f = path.join(userData, 'auth-secret')
  if (!fs.existsSync(f)) fs.writeFileSync(f, crypto.randomBytes(32).toString('hex'), { mode: 0o600 })
  return fs.readFileSync(f, 'utf8').trim()
}

const auth = authOn && createAuth({
  supabaseUrl: (conf.SUPABASE_URL || 'http://127.0.0.1:54321').replace(/\/$/, ''),
  publishableKey: conf.SUPABASE_PUBLISHABLE_KEY || conf.SUPABASE_ANON_KEY || '',
  jwtSecret: conf.SUPABASE_JWT_SECRET || '',
  membership: (conf.STUDIO_AUTH_MEMBERSHIP || 'approved').toLowerCase(),
  tenants: (conf.STUDIO_AUTH_TENANTS || '').split(',').map((s) => s.trim()).filter(Boolean),
  loginUrl: (req) => conf.PROCESS_GPT_LOGIN_URL || `${proto(req)}://${hostname(req)}:8088/auth/login`,
  sessionHours: Number(conf.STUDIO_SESSION_HOURS || 12),
  secret: authSecret(),
}, (m) => log(`[auth] ${m}`))

// ── project workers (worker.js, run by src/main/mcp-gateway.js) ──
// Projects nobody used for a while stop (memory); the default one and the start project stay.
let exiting = false
// the key this run signs the calling person with on what it forwards to a worker (caller-user.js) — new each start
const USER_KEY = crypto.randomBytes(32).toString('base64')
const pool = createWorkers({
  userData, projects, log, script: path.join(__dirname, 'worker.js'), idleMs: IDLE_MS,
  workerOptions: () => ({ userKey: USER_KEY }),
  keep: (id) => id === DEFAULT || id === startProject(),
  // the default project's services are what other services on this machine call: keep them up
  onExit: (w) => { if (w.id === DEFAULT && !w.stopping) setTimeout(() => { if (!exiting && !workers.has(DEFAULT)) startWorker(DEFAULT) }, 5000) },
})
const { workers, start: startWorker, worker, stop: stopWorker, call, track } = pool

// ── MCP project gateway (127.0.0.1 only, src/main/mcp-gateway.js) ──
// Studio's MCP (ontology_mcp) runs once per project, each on its project's own port. A tool call
// with `project` (or an MCP URL with ?project=) for another project is forwarded by that MCP to
// this gateway, which starts the project's worker if it is stopped, keeps it from idling out while
// the call runs, and proxies to its MCP (ontology_mcp/projects.py). Loopback only and without
// sign-in, like the MCP ports themselves; the port is in <data>/mcp-gateway.json.
const GATEWAY_PORT = Number(conf.STUDIO_MCP_GATEWAY_PORT || 27811)
const gateway = createGateway({ workers: pool, projects, file: path.join(userData, 'mcp-gateway.json'), port: GATEWAY_PORT })

// ── whose project ──
// The choice lives in a cookie (both listeners share it: cookies are per host, not per port) and
// per account on the server, so a new browser of the same person opens the same project.
const CHOICE = 'og_project'
const choicesFile = path.join(userData, 'project-choices.json')
let choices = {}
try { choices = JSON.parse(fs.readFileSync(choicesFile, 'utf8')) } catch {}
function rememberChoice(user, id) {
  if (!user || !user.sub) return
  choices[user.sub] = { project: id, email: user.email || '', at: new Date().toISOString() }
  try { fs.writeFileSync(choicesFile, JSON.stringify(choices, null, 2)) } catch (e) { log(`project-choices.json: ${e.message}`) }
}
function cookieOf(req, name) {
  for (const part of String(req.headers.cookie || '').split(';')) {
    const i = part.indexOf('=')
    if (i > 0 && part.slice(0, i).trim() === name) { try { return decodeURIComponent(part.slice(i + 1).trim()) } catch { return '' } }
  }
  return ''
}
function projectOf(req) {
  const c = cookieOf(req, CHOICE)
  if (c && projects.get(c)) return c
  const mine = req.user && choices[req.user.sub]
  if (mine && projects.get(mine.project)) return mine.project
  return startProject()
}
const choiceCookie = (req, id) => `${CHOICE}=${encodeURIComponent(id)}; Path=/; HttpOnly; SameSite=Lax; Max-Age=31536000${proto(req) === 'https' ? '; Secure' : ''}`

/**
 * /app/projects — GET the list (with this person's project); POST { op: switch (anyone) | create | update | remove |
 * check-store (admins) }. check-store: can Studio work with this Neo4j, and what is in it already (graph-store.js).
 */
async function projectsApi(req, res) {
  const canManage = !auth || !!(req.user && req.user.admin)
  const mine = projectOf(req)
  const state = () => {
    const w = workers.get(mine)
    const l = projects.list()
    // where a project's Neo4j is, is for those who manage projects
    if (!canManage) l.projects = l.projects.map(({ neo4j, ...p }) => p)
    return { ...l, running: mine, phase: w ? w.phase : 'stopped', open: [...workers.keys()], canManage, personal: true }
  }
  if (req.method === 'GET') return json(res, 200, state())
  if (req.method !== 'POST') return json(res, 405, { error: 'GET, POST' })
  // code apps (/apps/*) share this origin and must not reach this. Switching also from Studio
  // (the rail's project switcher); making, renaming and deleting from the home page only.
  let from = ''
  try { from = new URL(req.headers.referer || '').pathname } catch {}
  let body
  try { body = await readJson(req) } catch { return json(res, 400, { error: 'JSON' }) }
  const studio = from === '/' || from.startsWith('/lite-shell/')
  if (!studio || (body.op !== 'switch' && !from.startsWith('/lite-shell/'))) return json(res, 403, { error: '홈 화면에서만 할 수 있습니다.' })
  if (body.op !== 'switch' && !canManage) return json(res, 403, { error: '프로젝트는 관리자만 만들고 고칠 수 있습니다.' })
  const by = req.user ? req.user.email : ''
  const choose = (id) => {
    worker(id) // start it now: the page that follows waits on it
    rememberChoice(req.user, id)
    log(`프로젝트 선택: ${projects.get(id).name} (${id})${by ? ` — ${by}` : ''}`)
    return { 'set-cookie': choiceCookie(req, id) }
  }
  try {
    if (body.op === 'check-store') {
      const checked = await graphStore.requested(projects, { ...body, accept: true }, body.id ? projects.get(String(body.id)) : null)
      return json(res, 200, checked ? checked.found : {})
    }
    if (body.op === 'create') {
      const checked = await graphStore.requested(projects, body)
      const p = projects.create({ name: body.name, description: body.description, sample: !!body.sample, neo4j: checked && checked.conn })
      log(`프로젝트 생성: ${p.name} (${p.id}${p.sample ? ', 예제 포함' : ''}${p.neo4j ? `, Neo4j ${p.neo4j.uri}/${p.neo4j.database}` : ''})${by ? ` — ${by}` : ''}`)
      return json(res, 200, p, body.open ? choose(p.id) : {})
    }
    if (body.op === 'update') {
      const before = projects.get(String(body.id))
      if (!before) throw new Error('없는 프로젝트입니다.')
      const checked = await graphStore.requested(projects, body, before)
      const p = projects.update(before.id, { name: body.name, description: body.description, neo4j: checked && checked.conn })
      if (checked) {
        // it runs on the address it started with: stop it, and whoever opens it next starts it on the new one
        log(`프로젝트 Neo4j 접속 정보 변경: ${p.name} (${p.id}) — ${p.neo4j.uri}/${p.neo4j.database}${by ? ` — ${by}` : ''}`)
        await stopWorker(workers.get(p.id))
      }
      return json(res, 200, p)
    }
    if (body.op === 'switch') {
      const id = String(body.id)
      if (!projects.get(id)) throw new Error('없는 프로젝트입니다.')
      return json(res, 200, { switched: id }, choose(id))
    }
    if (body.op === 'remove') {
      const p = projects.get(String(body.id))
      if (!p) throw new Error('없는 프로젝트입니다.')
      if (p.id === DEFAULT) throw new Error('기본 프로젝트는 지울 수 없습니다.')
      if (p.id === startProject()) throw new Error('처음 접속하는 사람이 여는 프로젝트는 지울 수 없습니다.')
      if (body.confirm !== p.name) throw new Error('삭제하려면 프로젝트 이름을 그대로 입력하세요.')
      // people who had it open fall back to the start project (projectOf)
      await stopWorker(workers.get(p.id))
      projects.remove(p.id)
      for (const [sub, c] of Object.entries(choices)) if (c.project === p.id) delete choices[sub]
      try { fs.writeFileSync(choicesFile, JSON.stringify(choices, null, 2)) } catch {}
      log(`프로젝트 삭제: ${p.name} (${p.id})${by ? ` — ${by}` : ''}`)
      return json(res, 200, { removed: p.id })
    }
    return json(res, 400, { error: `unknown op ${body.op}` })
  } catch (e) { return json(res, 400, { error: e.message, ...(e.code === 'store_in_use' ? { code: e.code } : {}) }) }
}

const esc = (s) => String(s).replace(/[&<>"]/g, '')
const WAIT_PAGE = (name) => `<!doctype html><meta charset="utf-8"><meta http-equiv="refresh" content="3"><title>Ontological Studio</title>
<body style="margin:0;height:100vh;display:grid;place-items:center;font:14px/1.6 -apple-system,'Apple SD Gothic Neo',sans-serif;background:#14171c;color:#93a1b3">
<div><h2 style="color:#e6eaf0;font-size:17px;font-weight:650;margin:0 0 6px">프로젝트를 준비하는 중입니다</h2>
<p style="margin:0">「${esc(name)}」 — 잠시 뒤 저절로 다시 엽니다.</p></div></body>`
const FAILED_PAGE = (name, error) => `<!doctype html><meta charset="utf-8"><title>Ontological Studio</title>
<body style="margin:0;height:100vh;display:grid;place-items:center;font:14px/1.6 -apple-system,'Apple SD Gothic Neo',sans-serif;background:#14171c;color:#93a1b3">
<div style="max-width:560px"><h2 style="color:#e6eaf0;font-size:17px;font-weight:650;margin:0 0 6px">프로젝트를 시작하지 못했습니다</h2>
<p style="margin:0 0 10px">「${esc(name)}」 — ${esc(error).slice(0, 300)}</p>
<p style="margin:0"><a style="color:#18b6a0" href="/app/projects/reset">기본 프로젝트로 돌아가기</a> · 잠시 뒤 다시 열면 다시 시도합니다.</p></div></body>`

const NO_PORTAL = '이 프로젝트의 그래프는 Neo4j에 있어 Ontological Portal을 사용하지 않습니다.'
const NO_PORTAL_PAGE = (name, home) => `<!doctype html><meta charset="utf-8"><title>Ontological Studio</title>
<body style="margin:0;height:100vh;display:grid;place-items:center;font:14px/1.6 -apple-system,'Apple SD Gothic Neo',sans-serif;background:#14171c;color:#93a1b3">
<div style="max-width:560px"><h2 style="color:#e6eaf0;font-size:17px;font-weight:650;margin:0 0 6px">Ontological Portal을 사용하지 않는 프로젝트입니다</h2>
<p style="margin:0 0 10px">「${esc(name)}」 — ${NO_PORTAL} Cypher 콘솔은 사용 중인 Neo4j의 Neo4j Browser를 이용하세요.</p>
<p style="margin:0"><a style="color:#18b6a0" href="${esc(home)}/lite-shell/">Studio 홈으로 이동</a></p></div></body>`

function json(res, status, body, headers = {}) {
  res.writeHead(status, { 'content-type': 'application/json; charset=utf-8', 'cache-control': 'no-store', ...headers })
  res.end(JSON.stringify(body))
}

function readJson(req, limit = 64 * 1024) {
  return new Promise((resolve, reject) => {
    let size = 0; const chunks = []
    req.on('data', (c) => { size += c.length; if (size > limit) { reject(new Error('too large')); req.destroy() } else chunks.push(c) })
    req.on('end', () => { try { resolve(JSON.parse(Buffer.concat(chunks).toString('utf8') || '{}')) } catch (e) { reject(e) } })
    req.on('error', reject)
  })
}

/**
 * This person's project worker, ready — or null after the response was written (still starting:
 * a page that reloads itself / 503; failed: the reason).
 */
function readyWorker(req, res) {
  const id = projectOf(req)
  const w = worker(id)
  if (w.phase === 'ready') return w
  const html = req.method === 'GET' && /text\/html/.test(req.headers.accept || '')
  if (w.phase === 'error') {
    if (html) { res.writeHead(503, { 'content-type': 'text/html; charset=utf-8' }); res.end(FAILED_PAGE(w.name, w.error || '')) }
    else json(res, 503, { error: `프로젝트 「${w.name}」 를 시작하지 못했습니다: ${w.error || ''}` })
    return null
  }
  if (html) { res.writeHead(503, { 'content-type': 'text/html; charset=utf-8', 'retry-after': '3' }); res.end(WAIT_PAGE(w.name)) }
  else json(res, 503, { error: '프로젝트를 준비하는 중입니다.' })
  return null
}

// code apps: a signed key in the path instead of cookies (codeapp-gate.js)
const capGate = createCodeAppGate({ secret: () => authSecret(), projects, workers, worker, track, proxy, DEFAULT,
  signUser: (u) => signUser(u, USER_KEY), userHeader: USER_HEADER })

// How far the virtual nodes and relationships of the project's ontologies are (fabric-virtual.js). Every open
// screen asks again and again, so asking neither starts a project nor keeps one from idling out.
function mappedNodes(req, res) {
  const w = workers.get(projectOf(req))
  if (req.method !== 'GET' || !w || w.phase !== 'ready') return json(res, 200, { working: null, failed: [] })
  req.url = '/app/mapped-nodes'
  return proxy(req, res, w.ports.web)
}

// Studio, as the browser sees it: this person's project's local origin, with what only made sense inside the app changed.
async function studioHandler(req, res) {
  const p = req.url.split('?')[0]
  if (p === '/app/projects') return projectsApi(req, res)
  if (p === '/app/mapped-nodes') return mappedNodes(req, res)
  // where the screen opens a code app: a key in the path (codeapp-gate.js) — the sandboxed app has no cookies
  if (capGate.launch(req, res, p, () => projectOf(req))) return
  // a project that does not start: back to the start project
  if (p === '/app/projects/reset') { res.writeHead(302, { location: '/lite-shell/', 'set-cookie': choiceCookie(req, startProject()) }); return res.end() }
  const w = readyWorker(req, res)
  if (!w) return
  // the portal is its own listener here, on this host (none for a project whose graph is in a Neo4j: web.js says so)
  if (p === '/app/portal-info' && projects.get(w.id).store !== graphStore.NEO4J) return json(res, 200, { url: portalOrigin(req), graph: 'ontology' })
  if (p === '/app/info') {
    const pr = projects.get(w.id)
    const info = await call(w, 'info').catch(() => ({}))
    return json(res, 200, { ...info, project: { id: pr.id, name: pr.name }, user: req.user ? { email: req.user.email, name: req.user.name, tenant: req.user.tenant, admin: !!req.user.admin } : null })
  }
  // the home (the desktop's launcher page, without the tab strip in a browser) is where / lands
  if (p === '/' && req.url === '/') { res.writeHead(302, { location: '/lite-shell/' }); return res.end() }
  // Studio's MCP serves real source rows to AI clients, and a browser session is no way to sign
  // one in. The services reach it on 127.0.0.1; from outside only on purpose (STUDIO_PUBLIC_MCP).
  if (p.startsWith('/mcp') && !publicMcp) return json(res, 404, { error: 'MCP 는 서버 밖으로 열려 있지 않습니다 (STUDIO_PUBLIC_MCP).' })
  // The local origin tells Studio's own screens (Origin = itself) from apps and tools (codeapps.js
  // callerOf); the proxy sends it the 127.0.0.1 Host, so this host's Origin becomes that one.
  const origin = req.headers.origin
  if (origin && origin !== 'null') {
    let same = false
    try { same = new URL(origin).host === req.headers.host } catch {}
    if (same) req.headers.origin = `http://127.0.0.1:${w.ports.web}`
  }
  // who this is, for the worker (code app Agent history) — never what the browser claims
  delete req.headers[USER_HEADER]
  if (req.user) req.headers[USER_HEADER] = signUser(req.user, USER_KEY)
  track(w, res)
  return proxy(req, res, w.ports.web)
}

// The portal, plus natural language → Cypher (the desktop does it over preload IPC; lite-nl.js asks here).
async function portalHandler(req, res) {
  const p = req.url.split('?')[0]
  if (p === '/lite/mapped-nodes') return mappedNodes(req, res)
  const mine = projects.get(projectOf(req))
  if (mine && mine.store === graphStore.NEO4J) {
    if (!/text\/html/.test(req.headers.accept || '')) return json(res, 404, { error: NO_PORTAL })
    res.writeHead(404, { 'content-type': 'text/html; charset=utf-8' })
    return res.end(NO_PORTAL_PAGE(mine.name, uiOrigin(req)))
  }
  const w = readyWorker(req, res)
  if (!w) return
  if (p === '/lite/nl2cypher') {
    if (req.method === 'GET') return json(res, 200, { nl2cypher: true })
    if (req.method !== 'POST') return json(res, 405, { error: 'POST' })
    try {
      const body = await readJson(req)
      return json(res, 200, await call(w, 'translate', { question: String(body.question || ''), graph: String(body.graph || '') }))
    } catch (e) { return json(res, 500, { error: e.message }) }
  }
  // The portal refuses an Origin that is not its own Host (its CSRF guard), and the proxy sends
  // it the 127.0.0.1 Host. Same check here against the public Host; only a request that passes
  // goes on with the Origin the portal will recognise.
  const origin = req.headers.origin
  if (origin) {
    let same = false
    try { same = new URL(origin).host === req.headers.host } catch {}
    if (same) req.headers.origin = `http://127.0.0.1:${w.ports.portal}`
  }
  track(w, res)
  return proxy(req, res, w.ports.portal)
}

function listen(name, port, handler) {
  const server = http.createServer(handler)
  server.keepAliveTimeout = 5000
  return new Promise((resolve, reject) => {
    server.once('error', (e) => reject(new Error(`${name} ${HOST}:${port} — ${e.code || e.message}`)))
    server.listen(port, HOST, () => resolve(server))
  })
}

const publicServers = []
async function main() {
  log(`Ontological Studio ${version} — 서버 모드, 데이터 ${userData}, 처음 여는 프로젝트 ${projects.get(startProject()).name} (${startProject()})`)
  if (!authOn) log('경고: STUDIO_AUTH=off — 로그인 없이 누구나 접속할 수 있습니다. 신뢰된 네트워크에서만 쓰세요.')
  else if (!conf.SUPABASE_PUBLISHABLE_KEY && !conf.SUPABASE_ANON_KEY && (conf.STUDIO_AUTH_MEMBERSHIP || 'approved') !== 'off') {
    log(`경고: SUPABASE_PUBLISHABLE_KEY 가 없어 가입 승인 여부를 확인할 수 없습니다 — 아무도 로그인하지 못합니다. ${serverEnv} 에 넣으세요.`)
  }
  // the default project first (it keeps the app's usual ports), then the start project if another
  const first = startWorker(DEFAULT)
  await new Promise((resolve, reject) => {
    const t = setInterval(() => {
      if (first.phase === 'ready') { clearInterval(t); resolve() }
      else if (first.phase === 'error') { clearInterval(t); reject(new Error(first.error)) }
    }, 200)
  })
  if (startProject() !== DEFAULT) worker(startProject())
  // signed in through Process GPT: its idle timer must see the work done here too (activity.js)
  const gate = (h, opts) => (auth ? auth.gate(withActivity(h), opts) : h)
  const studio = gate(studioHandler)
  publicServers.push(await listen('Studio', UI_PORT, (req, res) => capGate.gate(req, res) || studio(req, res)))
  publicServers.push(await listen('Ontological 포털', PORTAL_PORT, gate(portalHandler, { loginBase: uiOrigin })))
  log(`준비 완료 — Studio http://${HOST}:${UI_PORT}/ · 포털 http://${HOST}:${PORTAL_PORT}/ · 로그인 ${authOn ? 'Process GPT (Supabase)' : '없음'}`)
  // the MCP project gateway: not facing the network, so no sign-in; without it `project` reaches running projects only
  try {
    await gateway.listen()
    log(`MCP 프로젝트 게이트웨이 http://127.0.0.1:${GATEWAY_PORT}/projects/<id>/mcp`)
  } catch (e) {
    log(`MCP 프로젝트 게이트웨이를 열지 못했습니다 (:${GATEWAY_PORT} ${e.code || e.message}) — project 지정은 실행 중인 프로젝트에만 닿습니다.`)
  }
}

async function exit(code) {
  if (exiting) return
  exiting = true
  for (const s of publicServers) try { s.close() } catch {}
  gateway.close()
  await pool.stopAll()
  try { if (Number(fs.readFileSync(lockFile, 'utf8')) === process.pid) fs.rmSync(lockFile) } catch {}
  process.exit(code)
}
for (const sig of ['SIGINT', 'SIGTERM']) process.on(sig, () => exit(0))

main().catch((err) => {
  log(`시작하지 못했습니다: ${err && err.stack || err}`)
  exit(1)
})
