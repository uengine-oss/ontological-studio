'use strict'
// Who is calling a project's worker — for the code app Agent's run history and its conversations' owner.
//
// The desktop app has one person (LOCAL). In server mode the gateway (src/server/index.js · codeapp-gate.js)
// signs the signed-in person into HEADER on every request it forwards to a project's worker, after dropping
// whatever the browser sent; the worker checks it with a key it got in OG_WORKER (worker.js deletes that from
// its environment, so the services and coding agents it starts never see the key). No header in server mode:
// a local tool (og-api) — null.
const crypto = require('crypto')

const HEADER = 'x-studio-user'
const LOCAL = Object.freeze({ sub: 'local', email: '', name: '', admin: true })
let key = null

/** worker.js — the gateway's key; none on the desktop */
function setKey(k) { key = k ? Buffer.from(String(k), 'base64') : null }

const mac = (k, data) => crypto.createHmac('sha256', k).update(data).digest('base64url')

/** the gateway — the header value for a signed-in person */
function signUser(user, k) {
  const data = Buffer.from(JSON.stringify({ sub: String(user.sub || ''), email: user.email || '', name: user.name || '', admin: !!user.admin })).toString('base64url')
  return `${data}.${mac(Buffer.from(String(k), 'base64'), data)}`
}

/** the worker — { sub, email, name, admin } · LOCAL on the desktop · null when nobody signed this request */
function userOf(req) {
  if (!key) return LOCAL
  const [data, got] = String(req.headers[HEADER] || '').split('.')
  if (!data || !got) return null
  const want = Buffer.from(mac(key, data))
  const have = Buffer.from(got)
  if (want.length !== have.length || !crypto.timingSafeEqual(want, have)) return null
  try { const u = JSON.parse(Buffer.from(data, 'base64url').toString('utf8')); return u && u.sub ? u : null } catch { return null }
}

module.exports = { HEADER, LOCAL, setKey, signUser, userOf }
