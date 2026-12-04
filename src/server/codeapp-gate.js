'use strict'
// Server mode — code apps reached with a signed key in the path instead of cookies.
//
// An app runs sandboxed (codeapps.js APP_CSP — an opaque origin), so the browser sends it no cookies.
// The screen asks /codeapps/api/apps/<id>/launch (signed in) for /apps/c/<cap>/: the key names the
// person, the project and the app, lives CAP_HOURS, and reaches that app's files and the routes an app
// may call (codeapps.js appRoute) — never approving, Studio's screens or another project.
// Same design as Ontologic Platform (server/proxy/codeapps.js).
//
//   GET  /codeapps/api/apps/<id>/launch   (signed in) → { url: '/apps/c/<cap>/' }
//   GET  /apps/_runtime/*                 the SDK — no data, no sign-in (the app's modules load it cross-origin)
//   *    /apps/c/<cap>/*                  the app's files · /apps/c/<cap>/api/* → that project's /codeapps/api/*
const crypto = require('crypto')
const { appRoute } = require('../main/codeapps')

const CAP_HOURS = 8
const CORS = { 'access-control-allow-origin': '*', 'access-control-allow-methods': 'GET, POST', 'access-control-allow-headers': 'content-type', vary: 'origin' }
const b64 = (b) => Buffer.from(b).toString('base64url')

/**
 * secret() → the server's HMAC secret; projects · workers · worker(id) · track · proxy as in index.js
 * signUser(user) → the worker's caller header (caller-user.js) for the person the key names
 */
function createCodeAppGate({ secret, projects, workers, worker, track, proxy, DEFAULT, signUser = null, userHeader = 'x-studio-user' }) {
  // who opened which key: the name and e-mail stay here, not in the URL (a restart forgets them — the history keeps the sub)
  const people = new Map()
  const key = () => crypto.createHmac('sha256', secret()).update('studio-codeapp-cap').digest()
  const json = (res, status, body) => { res.writeHead(status, { 'content-type': 'application/json; charset=utf-8', 'cache-control': 'no-store', ...CORS }); res.end(JSON.stringify(body)) }

  function sign(body) {
    const data = b64(JSON.stringify(body))
    return `${data}.${b64(crypto.createHmac('sha256', key()).update(data).digest())}`
  }
  function verify(cap) {
    const [data, mac] = String(cap || '').split('.')
    if (!data || !mac) return null
    const want = crypto.createHmac('sha256', key()).update(data).digest()
    const got = Buffer.from(mac, 'base64url')
    if (got.length !== want.length || !crypto.timingSafeEqual(got, want)) return null
    try {
      const body = JSON.parse(Buffer.from(data, 'base64url').toString('utf8'))
      return body && body.e > Date.now() ? body : null
    } catch { return null }
  }

  /** After sign-in: where the screen opens a code app (project() — this person's). True when handled. */
  function launch(req, res, p, project, sub = req.user ? req.user.sub : '') {
    const m = /^\/codeapps\/api\/apps\/([a-z0-9-]{4,64})\/launch$/.exec(p)
    if (!m || req.method !== 'GET') return false
    const cap = sign({ s: sub, p: project(), a: m[1], e: Date.now() + CAP_HOURS * 3600e3 })
    if (sub && req.user) people.set(sub, req.user)
    json(res, 200, { url: `/apps/c/${cap}/`, expires_in: CAP_HOURS * 3600 })
    return true
  }

  /** Before sign-in: /apps/_runtime/* and /apps/c/<cap>/*. True when handled. */
  function gate(req, res) {
    const p = req.url.split('?')[0]
    const q = req.url.slice(p.length)
    if (p.startsWith('/apps/_runtime/')) {
      if (req.method !== 'GET') { res.writeHead(405, CORS); res.end(); return true }
      const w = workers.get(DEFAULT)
      if (!w || w.phase !== 'ready') { json(res, 503, { error: '준비하는 중입니다.' }); return true }
      proxy(req, res, w.ports.web)
      return true
    }
    const m = /^\/apps\/c\/([\w-]+\.[\w-]+)(\/.*)?$/.exec(p)
    if (!m) return false
    const cap = verify(m[1])
    if (!cap || !projects.get(cap.p)) { res.writeHead(401, { 'content-type': 'text/plain; charset=utf-8', ...CORS }); res.end('앱 열쇠가 만료되었습니다. Studio 에서 앱을 다시 여세요.'); return true }
    if (req.method === 'OPTIONS') { res.writeHead(204, { ...CORS, 'access-control-max-age': '600' }); res.end(); return true }
    const rest = m[2] || '/'
    let to
    if (rest.startsWith('/api/')) {
      if (!appRoute(req.method, rest.slice(4))) { json(res, 403, { error: '앱에서는 쓸 수 없는 경로입니다.', code: 'app_forbidden' }); return true }
      // which app called (the run history) is the key's, not what the app put in the address
      const qs = new URLSearchParams(q.slice(1))
      if (rest === '/api/agent') qs.set('app', cap.a)
      to = `/codeapps${rest}${qs.toString() ? `?${qs}` : ''}`
    } else {
      if (req.method !== 'GET') { res.writeHead(405, CORS); res.end(); return true }
      to = `/apps/${encodeURIComponent(cap.a)}${rest}${q}`
    }
    const w = worker(cap.p)
    if (w.phase !== 'ready') { json(res, 503, { error: w.phase === 'error' ? `프로젝트를 시작하지 못했습니다: ${w.error || ''}` : '프로젝트를 준비하는 중입니다.' }); return true }
    // the worker must see an app (Origin: null) whatever the client sent — the routes for apps only
    req.headers.origin = 'null'
    delete req.headers[userHeader]
    if (signUser && cap.s) req.headers[userHeader] = signUser({ ...(people.get(cap.s) || {}), sub: cap.s, admin: false })
    track(w, res)
    proxy(req, res, w.ports.web, () => to)
    return true
  }

  return { launch, gate, sign, verify }
}

module.exports = { createCodeAppGate, CAP_HOURS }
