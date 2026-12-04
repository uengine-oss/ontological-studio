'use strict'
// Code app agents — reusable agents a project defines once and any of its code apps calls with
// og.agent(id, input). They run here too, on this project's own Studio backend (the conversation
// agent that already runs for the project — no process per Agent), by the same code Ontologic Platform
// runs them with (codeapp-agent-run.js) — so trying an Agent in Studio is trying it as Platform will.
//
//   <project>/agents/<id>.json   { format: 1, id, name, description, mode: answer|act, instructions, input_hint }
//
//   /codeapps/api/agents            GET  the list an app sees (no instructions) — og.agents()
//   /codeapps/api/agent             POST run one — og.agent(); Accept: text/event-stream → AG-UI events as it goes
//   /codeapps/api/agent-defs        GET  full definitions (the editor, the code app agent)
//   /codeapps/api/agent-defs/<id>   PUT save · DELETE
//   /codeapps/api/agent-runs        GET  run history — the person's own; ?all=1 everyone's (an admin; the desktop's one person)
//
// Each run belongs to the person who called it (caller-user.js — server mode signs it in at the gateway; the desktop
// has one person): its conversation can only be continued by them, one turn at a time, two of theirs run at a time
// (TOTAL for the project — more wait in line, codeapp-agent-run.js), and it lands in <codeapps>/.agent-runs.jsonl (newest last, cut to KEEP lines) with what was asked and
// answered in short (codeapp-agent-run.js PREVIEW).
//
// Who may do what is decided by the caller (codeapps.js callerOf), never by what a prompt says:
//   app     (a code app — sandboxed, Origin: null)  agents · agent only
//   person  (Studio's own screen — Origin is this server)  everything
//   tool    (no Origin — the code app agent's og-api tool) creates Agents and changes the ones it
//           created in this run of Studio; never a person's Agent (other apps may call it), never deletes.
//
// The rules match Platform's import check (tools/ogp_bundle agent_problems — P6): the publisher
// refuses a project whose agents break them, so the editor refuses them first.
const fs = require('fs')
const path = require('path')
const http = require('http')
const { createAgentRun, respond, publicAgent, uploadForm, BODY_LIMIT } = require('./codeapp-agent-run')
const { userOf } = require('./caller-user')

const ID = /^[a-z0-9][a-z0-9-]{0,62}$/
const SESSION_ID = /^[\w-]{1,64}$/
const MODES = ['answer', 'act']
const LIMITS = { name: 80, description: 500, instructions: 6000, input_hint: 200 }
const TOTAL = 4 // Agent runs at a time in one project — they share its one conversation backend; the rest wait in line
const KEEP = 2000 // history lines kept
// a run the code app agent tried with og-api agent-run (no person behind it)
const BUILDER = Object.freeze({ sub: 'builder', email: '', name: '코드 앱 에이전트', admin: false })

/** problems of one definition — empty when it is fine */
function problems(a) {
  const out = []
  if (!a || typeof a !== 'object') return ['정의가 객체가 아닙니다']
  if (typeof a.id !== 'string' || !ID.test(a.id)) out.push('id 는 영문 소문자·숫자·- 로 63자 이하입니다')
  if (!MODES.includes(a.mode)) out.push('모드는 질의(answer) 또는 액션 계획(act)입니다')
  if (!String(a.name || '').trim()) out.push('이름을 적어 주세요')
  if (!String(a.instructions || '').trim()) out.push('지시문을 적어 주세요')
  for (const [k, n] of Object.entries(LIMITS)) if (a[k] != null && (typeof a[k] !== 'string' || a[k].length > n)) out.push(`${k} 는 ${n}자 이하입니다`)
  return out
}

const httpError = (status, code, message) => { throw Object.assign(new Error(message), { status, code }) }

/** The project's Studio backend, as codeapp-agent-run.js wants it. */
function studioBackend(port, { sandboxDir = '' } = {}) {
  function request(method, p, query, body) {
    const qs = new URLSearchParams(query || {}).toString()
    return { host: '127.0.0.1', port, method, path: p + (qs ? `?${qs}` : ''),
             headers: body === undefined ? {} : { 'content-type': 'application/json' } }
  }
  function call(method, p, query, body) {
    return new Promise((resolve, reject) => {
      const r = http.request(request(method, p, query, body), (res) => {
        const chunks = []
        res.on('data', (c) => chunks.push(c))
        res.on('end', () => {
          const text = Buffer.concat(chunks).toString('utf8')
          if (res.statusCode >= 400) return reject(Object.assign(new Error(`Studio 백엔드가 오류를 돌려줬습니다 (${res.statusCode})`), { status: 502, code: 'worker_error' }))
          try { resolve(text ? JSON.parse(text) : null) } catch { resolve(null) }
        })
      })
      r.setTimeout(60000, () => r.destroy(new Error('timeout')))
      r.on('error', (e) => reject(Object.assign(new Error(`Studio 백엔드에 닿지 못했습니다: ${e.message}`), { status: 502, code: 'worker_unavailable' })))
      if (body !== undefined) r.write(JSON.stringify(body))
      r.end()
    })
  }
  function stream(prompt, sid, mode, onEvent, timeoutMs, signal) {
    return new Promise((resolve, reject) => {
      const r = http.request(request('GET', '/api/stream', { prompt, session_id: sid, mode }), (res) => {
        if (res.statusCode >= 400) { res.resume(); return reject(Object.assign(new Error(`Studio 백엔드가 오류를 돌려줬습니다 (${res.statusCode})`), { status: 502, code: 'worker_error' })) }
        res.setEncoding('utf8')
        let buf = ''
        const flush = (block) => {
          let type = 'message'; const data = []
          for (const line of block.split('\n')) {
            if (line.startsWith('event:')) type = line.slice(6).trim()
            else if (line.startsWith('data:')) data.push(line.slice(5).replace(/^ /, ''))
          }
          if (!data.length) return
          let d = data.join('\n')
          try { d = JSON.parse(d) } catch { /* 글자 그대로 */ }
          onEvent(type, d)
        }
        res.on('data', (c) => {
          buf += c.replace(/\r\n/g, '\n')
          let i
          while ((i = buf.indexOf('\n\n')) >= 0) { flush(buf.slice(0, i)); buf = buf.slice(i + 2) }
        })
        res.on('end', () => { if (buf.trim()) flush(buf); resolve() })
        res.on('error', (e) => reject(Object.assign(new Error(`Studio 백엔드와 연결이 끊겼습니다: ${e.message}`), { status: 502, code: 'worker_unavailable' })))
      })
      r.setTimeout(timeoutMs, () => r.destroy(new Error('timeout')))
      signal?.addEventListener('abort', () => r.destroy(new Error('cancelled')), { once: true })
      r.on('error', (e) => reject(e.message === 'timeout'
        ? Object.assign(new Error('시간 안에 답하지 못했습니다'), { status: 504, code: 'timeout' })
        : Object.assign(new Error(`Studio 백엔드에 닿지 못했습니다: ${e.message}`), { status: 502, code: 'worker_unavailable' })))
      r.end()
    })
  }
  /** files an app handed an Agent → the conversation's own uploads folder, through the backend that owns the layout */
  function attach(sid, mode, files) {
    const form = uploadForm(sid, files)
    return new Promise((resolve, reject) => {
      const r = http.request({ host: '127.0.0.1', port, method: 'POST', path: '/api/upload',
        headers: { 'content-type': form.contentType, 'content-length': form.body.length } }, (res) => {
        const chunks = []
        res.on('data', (c) => chunks.push(c))
        res.on('end', () => {
          if (res.statusCode >= 400) return reject(Object.assign(new Error(`파일을 Agent 에 넘기지 못했습니다 (${res.statusCode})`), { status: 502, code: 'worker_error' }))
          let saved = []
          try { saved = JSON.parse(Buffer.concat(chunks).toString('utf8')).uploaded || [] } catch { /* 이름은 우리가 정한 그대로 */ }
          // the agent's working folder is the conversation's folder — its uploads are at uploads/<name>
          resolve(files.map((f, i) => { const name = saved[i]?.name || f.name; return { name, path: `uploads/${name}` } }))
        })
      })
      r.setTimeout(60000, () => r.destroy(new Error('timeout')))
      r.on('error', (e) => reject(Object.assign(new Error(`Studio 백엔드에 닿지 못했습니다: ${e.message}`), { status: 502, code: 'worker_unavailable' })))
      r.end(form.body)
    })
  }
  async function detach(sid, mode, attached) {
    for (const f of attached) {
      await call('DELETE', `/api/files/${encodeURIComponent(f.name)}`, { session_id: sid }).catch(() => {})
      // the local sandbox keeps a second copy at its root (the build agent's /workspace/uploads) — ours to remove too
      if (sandboxDir && /^agent-[\w.-]+$/.test(f.name)) fs.rmSync(path.join(sandboxDir, 'uploads', f.name), { force: true })
    }
  }
  return {
    async createSession(title, mode) { return (await call('POST', '/api/sessions', { title, mode }))?.id || '' },
    stream, attach, detach,
    stop: (sid, mode) => call('POST', '/api/agent/stop', { session_id: sid, mode }),
    async readMessages(sid, mode) { return (await call('GET', `/api/sessions/${sid}/messages`, { mode }))?.messages || [] },
    saveMessages: (sid, mode, messages) => call('PUT', `/api/sessions/${sid}/messages`, { mode }, messages),
    claim: (sid, mode) => call('DELETE', '/api/agent/runs', { session_id: sid, mode }),
  }
}

function createAgentDefs({ dir, sessionsFile, runsFile = path.join(path.dirname(sessionsFile), '.agent-runs.jsonl'), backendPort, sandboxDir = '', log = () => {} }) {
  const file = (id) => path.join(dir, `${id}.json`)
  const byBuilder = new Set() // ids the code app agent created in this run
  const runner = createAgentRun({ fail: httpError, limits: { group: TOTAL } })

  function list() {
    if (!fs.existsSync(dir)) return []
    const out = []
    for (const f of fs.readdirSync(dir).filter((x) => x.endsWith('.json')).sort()) {
      try { out.push(JSON.parse(fs.readFileSync(path.join(dir, f), 'utf8'))) } catch { /* 깨진 파일은 발행이 알린다 */ }
    }
    return out
  }

  function save(id, body) {
    const prev = fs.existsSync(file(id)) ? JSON.parse(fs.readFileSync(file(id), 'utf8')) : null
    const now = new Date().toISOString()
    const a = { format: 1, id, name: String(body.name || '').trim(), description: String(body.description || '').trim(), mode: body.mode,
                instructions: String(body.instructions || '').trim(), input_hint: String(body.input_hint || '').trim(),
                created_at: prev?.created_at || now, updated_at: now }
    const bad = problems(a)
    if (bad.length) throw Object.assign(new Error(bad.join(' · ')), { status: 400 })
    fs.mkdirSync(dir, { recursive: true })
    fs.writeFileSync(file(id), JSON.stringify(a, null, 2))
    return a
  }

  function remove(id) {
    fs.rmSync(file(id), { force: true })
  }

  // conversations og.agent started — only those can be continued with { session } (a project's own
  // chats are not an app's to read), and only by the person who started them (Platform: the same).
  // { <sid>: { mode, owner } } — an entry from before owners (a bare mode) is the project's.
  const sessionsOf = (user) => ({
    read() { try { return JSON.parse(fs.readFileSync(sessionsFile, 'utf8')) } catch { return {} } },
    check(sid) {
      const e = SESSION_ID.test(sid) && this.read()[sid]
      const own = typeof e === 'string' ? { mode: e } : e
      if (!own || (own.owner && own.owner !== user.sub)) httpError(403, 'forbidden', '이어 갈 수 없는 대화입니다 — session 없이 새로 부르세요')
      return own
    },
    record(sid, mode) {
      const all = this.read()
      all[sid] = { mode, owner: user.sub }
      fs.mkdirSync(path.dirname(sessionsFile), { recursive: true })
      fs.writeFileSync(sessionsFile, JSON.stringify(all))
    },
  })

  // ── run history ──
  let lines = null // cached count, to know when to cut
  function remember(kind, d, user) {
    if (kind === 'agent.run') return // the start; done or fail follows
    const row = { at: new Date().toISOString(), ok: kind === 'agent.done', user: { sub: user.sub, email: user.email || '', name: user.name || '' }, ...d }
    try {
      fs.mkdirSync(path.dirname(runsFile), { recursive: true })
      fs.appendFileSync(runsFile, JSON.stringify(row) + '\n')
      lines = lines === null ? readRuns().length : lines + 1
      if (lines > KEEP * 1.2) { const keep = readRuns().slice(-KEEP); fs.writeFileSync(runsFile, keep.map((r) => JSON.stringify(r)).join('\n') + '\n'); lines = keep.length }
    } catch (e) { log(`run history: ${e.message}`) }
  }
  function readRuns() {
    let raw = ''
    try { raw = fs.readFileSync(runsFile, 'utf8') } catch { return [] }
    const out = []
    for (const l of raw.split('\n')) if (l) { try { out.push(JSON.parse(l)) } catch { /* 반쯤 쓴 줄 */ } }
    return out
  }
  /** newest first · mine unless all (an admin) · { items, total } */
  function runs(user, { all = false, agent = '', limit = 50, offset = 0 } = {}) {
    let rows = readRuns().reverse()
    if (!(all && user.admin)) rows = rows.filter((r) => r.user && r.user.sub === user.sub)
    if (agent) rows = rows.filter((r) => r.agent === agent)
    return { items: rows.slice(offset, offset + limit), total: rows.length }
  }

  /** whether this person's own Agent run (act mode) made the plan — then its execution is theirs to start (codeapps.js) */
  function plannedFor(planId, user) {
    return !!user && readRuns().some((r) => r.ok && r.user && r.user.sub === user.sub && (r.plans || []).includes(planId))
  }

  /** opts: { onEvent, signal } — streaming and the caller going away (codeapp-agent-run.js respond) */
  async function run(body, app, user, { onEvent = null, signal = null } = {}) {
    if (!backendPort) httpError(503, 'not_ready', 'Studio 백엔드가 아직 준비되지 않았습니다')
    if (!user) httpError(401, 'unauthenticated', '누가 부르는지 모릅니다 — Studio 에서 앱을 다시 여세요')
    return runner.run({ body, defs: list().filter((a) => !problems(a).length), key: `user:${user.sub}`, app, backend: studioBackend(backendPort, { sandboxDir }), onEvent, signal,
      sessions: sessionsOf(user),
      audit: (kind, d) => {
        log(`${kind} ${d.agent}${d.app ? ` · 앱 ${d.app}` : ''}${d.code ? ` · ${d.code}` : ''}`)
        remember(kind, d, user)
      } })
  }

  /** for the code app agent's prompt: what it may call with og.agent */
  function block() {
    const all = list().filter((a) => !problems(a).length)
    if (!all.length) return ''
    const lines = ['', '## 이 프로젝트의 Agent — og.agent(id, 입력) 로 부를 수 있다 (CLAUDE.md 「Agent」)']
    for (const a of all) lines.push(`- ${a.id} (${a.mode === 'act' ? '액션 계획' : '질의'}) — ${a.name}${a.description ? `: ${a.description}` : ''}${a.input_hint ? `\n    입력: ${a.input_hint}` : ''}`)
    return lines.join('\n') + '\n'
  }

  /** the HTTP routes under /codeapps/api — true when handled. who: 'app' | 'person' | 'tool' (codeapps.js callerOf) */
  async function handle(req, res, url, { json, body, who }) {
    const p = url.pathname
    const user = who === 'tool' ? BUILDER : userOf(req)
    if (p === '/agents' && req.method === 'GET') { json(res, 200, list().filter((a) => !problems(a).length).map(publicAgent)); return true }
    if (p === '/agent' && req.method === 'POST') {
      const app = String(url.searchParams.get('app') || '') || null
      let b
      try { b = await body(req, BODY_LIMIT) } catch (e) { json(res, e.status || 500, { error: e.message }); return true } // files ride in the body
      await respond(req, res, (opts) => run(b, app, user, opts), { json })
      return true
    }
    if (who === 'app') return false // definitions and history are not the app's
    if (p === '/agent-runs' && req.method === 'GET') {
      if (who !== 'person' || !user) { json(res, 403, { error: 'Agent 사용 이력은 Studio 화면에서 봅니다.' }); return true }
      const q = url.searchParams
      json(res, 200, { ...runs(user, { all: q.get('all') === '1', agent: q.get('agent') || '', limit: Math.min(Number(q.get('limit')) || 50, 200), offset: Math.max(0, Number(q.get('offset')) || 0) }),
        me: { sub: user.sub, admin: !!user.admin } })
      return true
    }
    if (p === '/agent-defs' && req.method === 'GET') { json(res, 200, list()); return true }
    const m = /^\/agent-defs\/([^/]+)$/.exec(p)
    if (!m) return false
    const id = decodeURIComponent(m[1])
    if (!ID.test(id)) { json(res, 400, { error: 'id 는 영문 소문자·숫자·- 로 63자 이하입니다' }); return true }
    const person = who === 'person'
    if (req.method === 'PUT') {
      const exists = fs.existsSync(file(id))
      if (!person && exists && !byBuilder.has(id)) {
        json(res, 409, { error: `이미 있는 Agent «${id}» 입니다 — 다른 앱도 쓸 수 있어 여기서 바꾸지 않습니다. 그대로 부르거나 새 id 로 만드세요.`, code: 'exists' }); return true
      }
      const saved = save(id, await body(req))
      if (!person && !exists) byBuilder.add(id)
      json(res, 200, saved); return true
    }
    if (req.method === 'DELETE') {
      if (!person) { json(res, 403, { error: 'Agent 삭제는 Studio 의 Agent 화면에서 사람이 합니다.' }); return true }
      remove(id); byBuilder.delete(id); json(res, 200, { deleted: id }); return true
    }
    return false
  }

  return { list, save, remove, block, handle, run, runs, plannedFor, stats: runner.stats }
}

module.exports = { createAgentDefs, problems }
