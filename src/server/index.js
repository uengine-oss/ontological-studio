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
// Settings: <data>/server.env (made from resources/server.env.example on the first start); the
// environment overrides it. Data: $ONTOLOGICAL_STUDIO_USER_DATA, default ~/.local/share/ontological-studio.
const fs = require('fs')
const os = require('os')
const path = require('path')
const http = require('http')
const crypto = require('crypto')
const { createRuntime, runtimePaths, dataDirs } = require('../main/runtime')
const { readUserEnv } = require('../main/services')
const { proxy } = require('../main/web')
const { createAuth } = require('../main/auth')
const { version } = require('../../package.json')

const ROOT = path.resolve(__dirname, '..', '..')
const rt = runtimePaths(ROOT)
const userData = path.resolve(process.env.ONTOLOGICAL_STUDIO_USER_DATA || process.env.ONTOLOGY_LITE_USER_DATA
  || path.join(process.env.XDG_DATA_HOME || path.join(os.homedir(), '.local', 'share'), 'ontological-studio'))
const dirs = dataDirs(userData)
fs.mkdirSync(dirs.logDir, { recursive: true })
fs.mkdirSync(dirs.runDir, { recursive: true })

const logFile = path.join(dirs.logDir, 'server.log')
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

// One server per data folder.
const lockFile = path.join(dirs.runDir, 'server.pid')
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

const runtime = createRuntime({ rt, dirs, log })
const st = runtime.state

function json(res, status, body) {
  res.writeHead(status, { 'content-type': 'application/json; charset=utf-8', 'cache-control': 'no-store' })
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

// Studio, as the browser sees it: the local origin, with what only made sense inside the app changed.
function studioHandler(req, res) {
  const p = req.url.split('?')[0]
  // the portal is its own listener here, on this host
  if (p === '/app/portal-info') return json(res, 200, { url: portalOrigin(req), graph: runtime.graph })
  if (p === '/app/info') return json(res, 200, { ...runtime.info(version), user: req.user ? { email: req.user.email, name: req.user.name, tenant: req.user.tenant } : null })
  // the tab strip and home launcher need the desktop window (preload); a browser goes to Studio itself
  if (p === '/lite-shell' || p.startsWith('/lite-shell/')) { res.writeHead(302, { location: '/' }); return res.end() }
  // Studio's MCP serves real source rows to AI clients, and a browser session is no way to sign
  // one in. The services reach it on 127.0.0.1; from outside only on purpose (STUDIO_PUBLIC_MCP).
  if (p.startsWith('/mcp') && !publicMcp) return json(res, 404, { error: 'MCP 는 서버 밖으로 열려 있지 않습니다 (STUDIO_PUBLIC_MCP).' })
  return st.handler(req, res)
}

// The portal, plus natural language → Cypher (the desktop does it over preload IPC; lite-nl.js asks here).
async function portalHandler(req, res) {
  const p = req.url.split('?')[0]
  if (p === '/lite/nl2cypher') {
    if (req.method === 'GET') return json(res, 200, { nl2cypher: true })
    if (req.method !== 'POST') return json(res, 405, { error: 'POST' })
    try {
      const body = await readJson(req)
      return json(res, 200, await runtime.translate({ question: String(body.question || ''), graph: String(body.graph || '') }))
    } catch (e) { return json(res, 500, { error: e.message }) }
  }
  // The portal refuses an Origin that is not its own Host (its CSRF guard), and the proxy sends
  // it the 127.0.0.1 Host. Same check here against the public Host; only a request that passes
  // goes on with the Origin the portal will recognise.
  const origin = req.headers.origin
  if (origin) {
    let same = false
    try { same = new URL(origin).host === req.headers.host } catch {}
    if (same) req.headers.origin = `http://127.0.0.1:${st.ports.portal}`
  }
  return proxy(req, res, st.ports.portal)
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
  log(`Ontological Studio ${version} — 서버 모드, 데이터 ${userData}`)
  if (!authOn) log('경고: STUDIO_AUTH=off — 로그인 없이 누구나 접속할 수 있습니다. 신뢰된 네트워크에서만 쓰세요.')
  else if (!conf.SUPABASE_PUBLISHABLE_KEY && !conf.SUPABASE_ANON_KEY && (conf.STUDIO_AUTH_MEMBERSHIP || 'approved') !== 'off') {
    log(`경고: SUPABASE_PUBLISHABLE_KEY 가 없어 가입 승인 여부를 확인할 수 없습니다 — 아무도 로그인하지 못합니다. ${serverEnv} 에 넣으세요.`)
  }
  await runtime.boot()
  const gate = (h, opts) => (auth ? auth.gate(h, opts) : h)
  publicServers.push(await listen('Studio', UI_PORT, gate(studioHandler)))
  publicServers.push(await listen('Ontological 포털', PORTAL_PORT, gate(portalHandler, { loginBase: uiOrigin })))
  log(`준비 완료 — Studio http://${HOST}:${UI_PORT}/ · 포털 http://${HOST}:${PORTAL_PORT}/ · 로그인 ${authOn ? 'Process GPT (Supabase)' : '없음'}`)
}

let exiting = false
async function exit(code) {
  if (exiting) return
  exiting = true
  for (const s of publicServers) try { s.close() } catch {}
  await runtime.shutdown().catch((e) => log(`shutdown: ${e.message}`))
  try { if (Number(fs.readFileSync(lockFile, 'utf8')) === process.pid) fs.rmSync(lockFile) } catch {}
  process.exit(code)
}
for (const sig of ['SIGINT', 'SIGTERM']) process.on(sig, () => exit(0))

main().catch((err) => {
  runtime.fail(err)
  exit(1)
})
