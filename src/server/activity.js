'use strict'
// Server mode: keep Process GPT's idle timer aware of work done in Studio.
//
// Process GPT signs a browser out after 30 idle minutes (process-gpt-vue3 useIdleTimeout) and
// clears the access_token cookie, and Studio's session follows that cookie (src/main/auth.js).
// Its timer counts only what happens on its own origin — Studio, the portal and code apps are
// other ports, so someone working here for half an hour was signed out of both. Every page served
// here now reports the person's activity in the cookie that timer also reads, `pg_last_activity`
// (milliseconds), shared across ports like access_token (and across *.process-gpt.* on that domain,
// the same rule as Process GPT's getBaseDomain).

const COOKIE = 'pg_last_activity'

const SCRIPT = `<script>(()=>{try{
const h=location.hostname.replace(/^www\\./,''),p=h.split('.');
const d=h.includes('process-gpt')?(p[0]==='process-gpt'?h:p.slice(1).join('.')):'';
const scope=d?'; domain=.'+d+'; Secure':'';let last=0;
const mark=()=>{const n=Date.now();if(n-last<5000)return;last=n;document.cookie='${COOKIE}='+n+'; path=/; SameSite=Lax'+scope};
for(const e of ['mousemove','mousedown','click','keydown','scroll','touchstart','wheel'])document.addEventListener(e,mark,{passive:true,capture:true});
}catch(e){}})()</script>`

function inject(html) {
  return /<head[^>]*>/i.test(html) ? html.replace(/<head[^>]*>/i, (m) => m + SCRIPT) : SCRIPT + html
}

const headerOf = (headers, name) => {
  for (const [k, v] of Object.entries(headers || {})) if (k.toLowerCase() === name) return v
  return undefined
}

/**
 * Wraps a handler so the HTML pages it answers (a browser's GET navigations) carry the activity
 * script. Everything else — assets, API calls, event streams, compressed or non-200 responses —
 * passes through untouched.
 */
function withActivity(handler) {
  return (req, res) => {
    if (req.method !== 'GET' || !String(req.headers.accept || '').includes('text/html')) return handler(req, res)
    // the portal (proxied) would otherwise send gzip, which cannot be edited here
    delete req.headers['accept-encoding']

    const { writeHead, write, end } = res
    let state = 'undecided' // → 'hold' (buffer and inject) | 'pass'
    let held = null
    const chunks = []

    const decide = (status, headers) => {
      const type = String(headerOf(headers, 'content-type') || res.getHeader('content-type') || '')
      const encoded = headerOf(headers, 'content-encoding') || res.getHeader('content-encoding')
      if (status === 200 && /text\/html/i.test(type) && !encoded) {
        state = 'hold'
        held = { status, headers: { ...(headers || {}) } }
      } else state = 'pass'
    }

    res.writeHead = function (status, a, b) {
      if (state === 'undecided') decide(status, (a && typeof a === 'object' && a) || (b && typeof b === 'object' && b) || null)
      if (state === 'pass') return writeHead.apply(res, arguments)
      return res
    }
    const take = (chunk, enc) => { if (chunk != null && typeof chunk !== 'function') chunks.push(Buffer.isBuffer(chunk) ? chunk : Buffer.from(chunk, typeof enc === 'string' ? enc : 'utf8')) }
    res.write = function (chunk, enc, cb) {
      if (state === 'undecided') decide(res.statusCode, null)
      if (state === 'pass') return write.apply(res, arguments)
      take(chunk, enc)
      const done = typeof enc === 'function' ? enc : cb
      if (done) process.nextTick(done)
      return true
    }
    res.end = function (chunk, enc, cb) {
      if (state === 'undecided') decide(res.statusCode, null)
      if (state === 'pass') return end.apply(res, arguments)
      take(chunk, enc)
      const body = inject(Buffer.concat(chunks).toString('utf8'))
      const headers = held.headers
      for (const k of Object.keys(headers)) if (k.toLowerCase() === 'content-length') delete headers[k]
      res.removeHeader('content-length')
      writeHead.call(res, held.status, headers)
      const done = [chunk, enc, cb].find((x) => typeof x === 'function')
      return end.call(res, body, done)
    }
    return handler(req, res)
  }
}

module.exports = { withActivity, COOKIE }
