'use strict'
// Server mode sign-in: the Process GPT account (Supabase Auth), single sign-on through its cookie.
//
// Process GPT (process-gpt-vue3) writes the Supabase session into `access_token` /
// `refresh_token` cookies (host-only on an IP or plain host, `.process-gpt.io` on that domain).
// Cookies do not separate ports, so a Studio served from the same host receives them. Here:
//
//   access_token  →  signature against Supabase's JWKS (ES256/RS256), or SUPABASE_JWT_SECRET (HS256)
//                 →  aud/role `authenticated`, not expired
//                 →  membership: rpc my_membership() is `approved` (the same gate Process GPT's
//                    router applies), tenant in STUDIO_AUTH_TENANTS when set
//                 →  Studio's own session cookie (HMAC, HttpOnly)
//
// Studio never refreshes the Supabase session itself: refresh tokens rotate, and a second
// consumer of the same refresh token would make Supabase revoke Process GPT's session. Instead
// its session outlives the hour-long access token, and is dropped as soon as the access_token
// cookie is gone (signed out in Process GPT) or belongs to another session (signed in again).
const crypto = require('crypto')

const COOKIE = 'og_studio_session'
const b64url = (buf) => Buffer.from(buf).toString('base64url')
const fromB64url = (s) => Buffer.from(s, 'base64url')

function parseCookies(header) {
  const out = {}
  for (const part of String(header || '').split(';')) {
    const i = part.indexOf('=')
    if (i < 0) continue
    const k = part.slice(0, i).trim()
    if (k && !(k in out)) out[k] = decodeURIComponent(part.slice(i + 1).trim())
  }
  return out
}

function decodeJwt(token) {
  const parts = String(token || '').split('.')
  if (parts.length !== 3) return null
  try {
    return { header: JSON.parse(fromB64url(parts[0])), payload: JSON.parse(fromB64url(parts[1])), signed: `${parts[0]}.${parts[1]}`, sig: fromB64url(parts[2]) }
  } catch { return null }
}

const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c])

/**
 * cfg:
 *   supabaseUrl        server-side Supabase URL (JWKS, membership RPC)
 *   publishableKey     Supabase publishable/anon key — the `apikey` of the membership RPC
 *   jwtSecret          optional, legacy HS256 projects
 *   membership         'approved' (default) | 'off'
 *   tenants            [] = any tenant
 *   loginUrl(req)      Process GPT's sign-in page as the browser reaches it
 *   sessionHours       Studio session lifetime
 *   secret             HMAC key for Studio's session cookie
 */
function createAuth(cfg, log = () => {}) {
  const sessionMs = (cfg.sessionHours || 12) * 3600 * 1000
  let jwks = { at: 0, keys: new Map() }

  async function keyFor(kid) {
    const fresh = Date.now() - jwks.at < 10 * 60 * 1000
    if (!jwks.keys.has(kid) && !(fresh && jwks.keys.size)) {
      const r = await fetch(`${cfg.supabaseUrl}/auth/v1/.well-known/jwks.json`)
      if (!r.ok) throw new Error(`JWKS ${r.status}`)
      const keys = new Map()
      for (const k of (await r.json()).keys || []) {
        try { keys.set(k.kid, { alg: k.alg, key: crypto.createPublicKey({ key: k, format: 'jwk' }) }) } catch {}
      }
      jwks = { at: Date.now(), keys }
    }
    return jwks.keys.get(kid)
  }

  /** A verified Supabase access token's claims, or a reason it is not one. */
  async function verifyAccessToken(token) {
    const t = decodeJwt(token)
    if (!t) return { reason: 'no-token' }
    const { alg, kid } = t.header
    let ok = false
    if (alg === 'HS256') {
      if (!cfg.jwtSecret) return { reason: 'bad-token' }
      const mac = crypto.createHmac('sha256', cfg.jwtSecret).update(t.signed).digest()
      ok = mac.length === t.sig.length && crypto.timingSafeEqual(mac, t.sig)
    } else if (alg === 'ES256' || alg === 'RS256') {
      const k = await keyFor(kid)
      if (!k) return { reason: 'bad-token' }
      ok = crypto.verify('sha256', Buffer.from(t.signed), alg === 'ES256' ? { key: k.key, dsaEncoding: 'ieee-p1363' } : k.key, t.sig)
    }
    if (!ok) return { reason: 'bad-token' }
    const c = t.payload
    const aud = Array.isArray(c.aud) ? c.aud : [c.aud]
    if (!aud.includes('authenticated') || c.role !== 'authenticated') return { reason: 'bad-token' }
    if (!c.exp || c.exp * 1000 < Date.now() - 30 * 1000) return { reason: 'expired' }
    return { claims: c }
  }

  async function membershipOf(token) {
    if (cfg.membership === 'off') return { status: 'approved' }
    if (!cfg.publishableKey) throw new Error('SUPABASE_PUBLISHABLE_KEY 가 설정되지 않아 가입 승인 여부를 확인할 수 없습니다')
    const r = await fetch(`${cfg.supabaseUrl}/rest/v1/rpc/my_membership`, {
      method: 'POST', body: '{}',
      headers: { apikey: cfg.publishableKey, authorization: `Bearer ${token}`, 'content-type': 'application/json' },
    })
    if (!r.ok) throw new Error(`my_membership ${r.status}`)
    return r.json()
  }

  function sign(body) {
    const data = b64url(JSON.stringify(body))
    return `${data}.${b64url(crypto.createHmac('sha256', cfg.secret).update(data).digest())}`
  }

  function unsign(value) {
    const [data, mac] = String(value || '').split('.')
    if (!data || !mac) return null
    const want = crypto.createHmac('sha256', cfg.secret).update(data).digest()
    const got = fromB64url(mac)
    if (got.length !== want.length || !crypto.timingSafeEqual(got, want)) return null
    try { return JSON.parse(fromB64url(data)) } catch { return null }
  }

  const secureFlag = (req) => ((req.headers['x-forwarded-proto'] || '').split(',')[0].trim() === 'https' || req.socket.encrypted ? '; Secure' : '')

  function sessionCookie(req, body) {
    return `${COOKIE}=${sign(body)}; Path=/; HttpOnly; SameSite=Lax; Max-Age=${Math.floor(sessionMs / 1000)}${secureFlag(req)}`
  }
  const clearCookie = (req) => `${COOKIE}=; Path=/; HttpOnly; SameSite=Lax; Max-Age=0${secureFlag(req)}`

  /**
   * Who is asking: { user } (and `setCookie` when a session was just made from the access
   * token), or { reason } — no-token · expired · bad-token · not-approved · tenant · error.
   */
  async function identify(req) {
    const cookies = parseCookies(req.headers.cookie)
    const token = cookies.access_token
    const sess = unsign(cookies[COOKIE])
    const tok = decodeJwt(token)
    if (sess && sess.exp > Date.now() && tok && tok.payload.sub === sess.sub && (tok.payload.session_id || null) === (sess.sid || null)) {
      return { user: sess }
    }
    if (!token) return { reason: 'no-token' }
    try {
      const v = await verifyAccessToken(token)
      if (!v.claims) return { reason: v.reason }
      const c = v.claims
      const m = await membershipOf(token)
      if (m.status !== 'approved') return { reason: 'not-approved', detail: m.status }
      const tenant = m.tenant_id || (c.app_metadata && c.app_metadata.tenant_id) || null
      if (cfg.tenants && cfg.tenants.length && !cfg.tenants.includes(tenant)) return { reason: 'tenant', detail: tenant }
      const meta = c.user_metadata || {}
      const user = {
        sub: c.sub, sid: c.session_id || null, email: c.email || '', name: meta.name || meta.full_name || meta.username || c.email || '',
        tenant, role: m.role || null, admin: !!m.is_admin, exp: Date.now() + sessionMs,
      }
      log(`sign-in ${user.email} (tenant ${tenant || '-'}${user.admin ? ', admin' : ''})`)
      return { user, setCookie: sessionCookie(req, user) }
    } catch (e) {
      log(`sign-in check failed: ${e.message}`)
      return { reason: 'error', detail: e.message }
    }
  }

  const REASONS = {
    'no-token': 'Process GPT 에 로그인되어 있지 않습니다.',
    expired: 'Process GPT 로그인 세션이 만료되었습니다. Process GPT 화면을 한 번 열면 세션이 갱신됩니다.',
    'bad-token': 'Process GPT 로그인 정보를 확인할 수 없습니다. Process GPT 에서 다시 로그인해 주세요.',
    'not-approved': '이 계정은 아직 가입 승인이 되지 않았습니다. Process GPT 관리자에게 승인을 요청하세요.',
    tenant: '이 조직(테넌트)의 계정으로는 Ontological Studio 를 쓸 수 없습니다.',
    error: '로그인 확인 중 오류가 났습니다. 잠시 후 다시 시도해 주세요.',
  }

  /** `next` must stay on this host (any port: the UI and the portal listeners) — no open redirect. */
  function safeNext(req, next) {
    try {
      const u = new URL(next, `http://${req.headers.host}`)
      const host = String(req.headers.host || '').split(':')[0]
      if ((u.protocol === 'http:' || u.protocol === 'https:') && u.hostname === host) return u.href
    } catch {}
    return '/'
  }

  function loginPage(req, res, reason) {
    const url = new URL(req.url, `http://${req.headers.host}`)
    const next = safeNext(req, url.searchParams.get('next') || '/')
    const login = cfg.loginUrl(req)
    res.writeHead(200, { 'content-type': 'text/html; charset=utf-8', 'cache-control': 'no-store' })
    res.end(`<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Ontological Studio — 로그인</title>
<style>
:root{--bg:#f4f5f7;--card:#fff;--fg:#1d2330;--mute:#5d6778;--line:#dfe3ea;--accent:#13a08d}
@media (prefers-color-scheme:dark){:root{--bg:#14171c;--card:#1b1f26;--fg:#e6eaf0;--mute:#93a1b3;--line:#2a313b}}
body{margin:0;min-height:100vh;display:grid;place-items:center;background:var(--bg);color:var(--fg);font:14px/1.6 -apple-system,'Apple SD Gothic Neo','Noto Sans KR',sans-serif;padding:16px;box-sizing:border-box}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:32px;max-width:420px;width:100%;box-sizing:border-box}
h1{font-size:18px;margin:0 0 4px}p{color:var(--mute);margin:8px 0}
a.btn{display:block;text-align:center;background:var(--accent);color:#fff;text-decoration:none;border-radius:8px;padding:10px 14px;margin-top:20px;font-weight:600}
#msg{min-height:1.6em}.small{font-size:12px}
</style>
<div class="card">
  <h1>Ontological Studio</h1>
  <p>Process GPT 계정으로 로그인합니다. Process GPT 에 이미 로그인되어 있으면 바로 들어갑니다.</p>
  <p id="msg">${esc(REASONS[reason] || '')}</p>
  <a class="btn" id="go" href="${esc(login)}" target="_blank" rel="noopener">Process GPT 로그인 열기</a>
  <p class="small">로그인 창이 새로 열립니다. 로그인을 마치면 그 창은 저절로 닫히고 이 화면이 원래 보던 곳으로 넘어갑니다.</p>
</div>
<script>
const next = ${JSON.stringify(next).replace(/</g, '\\u003c')}
const reasons = ${JSON.stringify(REASONS).replace(/</g, '\\u003c')}
// 로그인 창은 팝업으로 연다 — 이 화면이 창 핸들을 쥐고 있어야 로그인이 끝났을 때 그 창을 닫을 수 있다.
// (Process GPT 의 로그인 후 이동은 자기 사이트 안의 경로만 받아서 Studio 로 돌려보낼 수 없다.)
let popup = null, timer = null
document.getElementById('go').addEventListener('click', (e) => {
  const w = 480, h = 720
  popup = window.open(e.currentTarget.href, 'pgpt_login',
    'popup,width=' + w + ',height=' + h + ',left=' + Math.max(0, (screen.availWidth - w) / 2) + ',top=' + Math.max(0, (screen.availHeight - h) / 2))
  if (!popup) return            // 팝업이 막히면 링크대로 새 탭(이때는 그 탭을 직접 닫는다)
  e.preventDefault()
  popup.focus()
  check()
})
async function check() {
  clearTimeout(timer)
  try {
    const r = await fetch('/auth/session', { credentials: 'same-origin', cache: 'no-store' })
    if (r.ok) {
      try { if (popup && !popup.closed) popup.close() } catch {}
      return location.replace(next)
    }
    const j = await r.json().catch(() => ({}))
    if (j.reason) document.getElementById('msg').textContent = popup && j.reason === 'no-token' ? '로그인 창에서 로그인을 마쳐 주세요…' : (reasons[j.reason] || '')
  } catch {}
  timer = setTimeout(check, popup ? 1200 : 2000)
}
document.addEventListener('visibilitychange', () => { if (!document.hidden) check() })
timer = setTimeout(check, 2000)
</script></html>`)
  }

  function json(res, status, body, headers = {}) {
    res.writeHead(status, { 'content-type': 'application/json; charset=utf-8', 'cache-control': 'no-store', ...headers })
    res.end(JSON.stringify(body))
  }

  /** Studio's own /auth/* (on the UI listener). Returns true when it answered. */
  async function routes(req, res) {
    const p = new URL(req.url, 'http://x').pathname
    if (p === '/auth/login') {
      const who = await identify(req)
      if (who.user) {
        const next = safeNext(req, new URL(req.url, `http://${req.headers.host}`).searchParams.get('next') || '/')
        res.writeHead(302, { location: next, ...(who.setCookie ? { 'set-cookie': who.setCookie } : {}) })
        res.end()
      } else loginPage(req, res, who.reason)
      return true
    }
    if (p === '/auth/session' || p === '/auth/me') {
      const who = await identify(req)
      if (!who.user) json(res, 401, { reason: who.reason })
      else {
        const { sub, email, name, tenant, role, admin } = who.user
        json(res, 200, { sub, email, name, tenant, role, admin }, who.setCookie ? { 'set-cookie': who.setCookie } : {})
      }
      return true
    }
    if (p === '/auth/logout') {
      // Process GPT owns the sign-in; signing out there ends Studio's session too (its cookie goes).
      res.writeHead(302, { location: cfg.loginUrl(req), 'set-cookie': clearCookie(req) })
      res.end()
      return true
    }
    return false
  }

  /**
   * Gate for a public listener. `loginBase(req)` = where /auth/login lives as the browser sees
   * it ('' on the UI listener, the UI's origin on the portal listener).
   */
  function gate(handler, { loginBase = () => '' } = {}) {
    return async (req, res) => {
      if (await routes(req, res).catch(() => false)) return
      const who = await identify(req)
      if (!who.user) {
        const accept = String(req.headers.accept || '')
        if (req.method === 'GET' && accept.includes('text/html')) {
          const next = `${(req.headers['x-forwarded-proto'] || 'http').split(',')[0].trim()}://${req.headers.host}${req.url}`
          res.writeHead(302, { location: `${loginBase(req)}/auth/login?next=${encodeURIComponent(next)}` })
          return res.end()
        }
        return json(res, 401, { error: '로그인이 필요합니다.', reason: who.reason })
      }
      if (who.setCookie) res.setHeader('set-cookie', who.setCookie)
      // who is asking, for the services behind — never what the browser claims
      for (const h of Object.keys(req.headers)) if (h.startsWith('x-og-user')) delete req.headers[h]
      req.headers['x-og-user-id'] = who.user.sub
      req.headers['x-og-user-email'] = encodeURIComponent(who.user.email)
      req.headers['x-og-user-tenant'] = who.user.tenant || ''
      req.user = who.user
      return handler(req, res)
    }
  }

  return { gate, identify, routes, verifyAccessToken }
}

module.exports = { createAuth, parseCookies }
