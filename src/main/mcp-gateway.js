'use strict'
// MCP reaches every project, not only the one that is open — shared by the desktop app (index.js)
// and server mode (src/server/index.js).
//
// Studio's MCP (ontology_mcp) runs once per project, each on its project's own port. A tool call
// with `project` (or an MCP URL with ?project=) for another project is forwarded by that MCP to
// the gateway here, which starts the project if it is stopped, keeps it from idling out while the
// call runs, and proxies to its MCP (ontology_mcp/projects.py).
//
//   createWorkers  projects running in a process of their own (src/server/worker.js: the same
//                  services, no window, own ports, pid files and logs). Server mode runs every
//                  project this way. The desktop runs the open project itself (`open`) and only
//                  what MCP asks for besides it here — at most `max` at a time (each costs about
//                  0.8 GB), the least recently used one stopping first.
//   createGateway  the listener. 127.0.0.1 only and without sign-in, like the MCP ports
//                  themselves; its port is in <data>/mcp-gateway.json, where projects.py reads it.
//     GET  /projects                 { workers: [{ id, name, phase }] }
//     GET  /projects/<id>/ready      starts it, waits until ready (?timeout= s, max 600) → { id, name, phase, error }
//     *    /projects/<id>/mcp[/...]  → that project's MCP (/mcp[/...])
const fs = require('fs')
const path = require('path')
const http = require('http')
const { fork } = require('child_process')
const { proxy } = require('./web')

/**
 * script          the worker (src/server/worker.js), forked with [userData, project id]
 * idleMs          a worker nobody used for this long stops (memory)
 * max             how many run at once; one more stops the least recently used that is not in a call
 * keep(id)        true: never stopped for idling or for room
 * open()          projects the caller runs itself, never as a worker: [{ id, name, phase, ports, error }],
 *                 phase 'starting' | 'ready' | 'error' | 'stopping' (the desktop's open project, and
 *                 both sides of a project switch)
 * workerOptions(id)  what the worker needs to know besides its project (worker.js; null: nothing)
 * forkOptions(id)    child_process.fork options (Electron: its own binary as Node)
 * onExit(w)       a worker's process ended while the pool was not shutting down
 * secretFor(id, name)  a worker asks for one of its project's kept secrets (worker.js `secrets`): the
 *                 plain value, or throw. `id` is the project the worker was started for — never one the
 *                 worker names. Without it the worker is told no.
 */
function createWorkers({ userData, projects, log, script, idleMs, max = Infinity, keep = () => false, open = () => [],
  workerOptions = () => null, forkOptions = () => ({}), onExit = () => {}, secretFor = null }) {
  const workers = new Map() // project id → { id, name, child, phase, ports, error, inflight, waiting, lastUsed, calls }
  const stops = new Map() // project id → its worker still stopping (PostgreSQL holds the data folder until it is gone)
  let exiting = false

  function spawn(id, extra) {
    const opt = workerOptions(id)
    const fo = forkOptions(id)
    return fork(script, [userData, id], {
      stdio: ['ignore', 'inherit', 'inherit', 'ipc'], ...fo,
      ...(opt || extra ? { env: { ...(fo.env || process.env), OG_WORKER: JSON.stringify({ ...opt, ...extra }) } } : {}),
    })
  }

  function start(id) {
    const p = projects.get(id)
    const w = { id, name: p.name, child: null, phase: 'starting', ports: null, error: null, inflight: 0, waiting: 0, lastUsed: Date.now(), calls: new Map(), seq: 0 }
    workers.set(id, w)
    log(`프로젝트 시작: ${p.name} (${id})`)
    // one PostgreSQL data folder cannot be opened twice: the worker before must be gone first
    const before = stops.get(id)
    if (before) before.then(() => { if (workers.get(id) === w) launch(w) })
    else launch(w)
    return w
  }

  function launch(w) {
    const { id } = w
    let child
    try { child = w.child = spawn(id) } catch (e) {
      w.gone = `프로젝트 프로세스를 띄우지 못했습니다 (${e.code || e.message})`
      if (workers.get(id) === w) workers.delete(id)
      return log(`${w.gone}: ${w.name} (${id})`)
    }
    child.on('message', (m) => {
      if (!m || typeof m !== 'object') return
      if (m.type === 'phase') w.step = m.phase // boot step, for the log only
      else if (m.type === 'ready') { w.phase = 'ready'; w.ports = m.ports; log(`프로젝트 준비 완료: ${w.name} (${id}) — web :${m.ports.web}`) }
      else if (m.type === 'failed') { w.phase = 'error'; w.error = m.error; log(`프로젝트를 시작하지 못했습니다: ${w.name} (${id}) — ${m.error}`) }
      else if (m.type === 'reply') {
        const c = w.calls.get(m.id)
        if (c) { w.calls.delete(m.id); m.error ? c.reject(new Error(m.error)) : c.resolve(m.result) }
      } else if (m.type === 'secret') {
        // this worker's own project (w.id), whatever the message says; the value goes back on this channel only
        const reply = (r) => { try { if (child.connected) child.send({ type: 'secret-reply', id: m.id, ...r }) } catch {} }
        Promise.resolve()
          .then(() => { if (!secretFor) throw new Error('이 앱은 보관된 암호를 풀어 주지 않습니다'); return secretFor(id, String(m.name || '')) })
          .then((value) => reply({ value: String(value) }), (e) => reply({ error: String(e && e.message || e) }))
      }
    })
    const ended = (why) => {
      if (w.ended) return
      w.ended = true
      for (const c of w.calls.values()) c.reject(new Error('프로젝트가 멈췄습니다.'))
      // not stopped by us: whoever waits for it gets the reason (whenReady) instead of one start after another
      if (!w.stopping) w.gone = `프로젝트 프로세스가 ${w.phase === 'starting' ? '시작하는 중에 ' : ''}종료됐습니다 (${why})`
      if (workers.get(id) === w) workers.delete(id)
      if (exiting) return
      log(`프로젝트 프로세스 종료: ${w.name} (${id}) ${why}`)
      onExit(w)
    }
    child.on('exit', (code, sig) => ended(`code=${code}${sig ? ` ${sig}` : ''}`))
    // it could not be started at all — no 'exit' follows
    child.on('error', (e) => { if (child.pid === undefined) ended(e.code || e.message) })
  }

  const busy = (w) => w.inflight > 0 || w.waiting > 0

  /** Room for one more worker (max): the least recently used one that is not in a call stops. False: all are in use. */
  function makeRoom() {
    while (workers.size >= max) {
      const [lru] = [...workers.values()].filter((w) => !busy(w) && !keep(w.id)).sort((a, b) => a.lastUsed - b.lastUsed)
      if (!lru) return false
      log(`동시에 띄우는 프로젝트 수(${max})를 넘어 멈춤: ${lru.name} (${lru.id})`)
      stop(lru)
    }
    return true
  }

  /**
   * The running (or starting) worker of a project; starts it when nobody has it open. A failed one
   * is retried. Null when there is no room for it (max, and every worker is in a call).
   */
  function worker(id) {
    let w = workers.get(id)
    if (w && w.phase === 'error' && Date.now() - w.lastUsed > 15000) { stop(w); w = null }
    if (!w) {
      if (!makeRoom()) return null
      w = start(id)
    }
    w.lastUsed = Date.now()
    return w
  }

  function stop(w, timeoutMs = 45000) {
    if (!w) return Promise.resolve()
    w.stopping = true
    if (workers.get(w.id) === w) workers.delete(w.id)
    if (!w.child) return stops.get(w.id) || Promise.resolve() // not forked yet: it waited for the one before
    if (!w.stopped) {
      const done = w.stopped = new Promise((resolve) => {
        if (w.ended || w.child.exitCode !== null || w.child.signalCode) return resolve()
        const t = setTimeout(() => { try { w.child.kill('SIGKILL') } catch {} }, timeoutMs)
        w.child.once('exit', () => { clearTimeout(t); resolve() })
        try { w.child.send({ type: 'shutdown' }) } catch { try { w.child.kill('SIGTERM') } catch {} }
      })
      stops.set(w.id, done)
      done.then(() => { if (stops.get(w.id) === done) stops.delete(w.id) })
    }
    return w.stopped
  }

  /** The project's worker stopped and gone — also one that was already on its way down. */
  const release = (id) => stop(workers.get(id)).then(() => stops.get(id))

  /** Every worker, and those already on their way down; no new one starts after this. */
  function stopAll() {
    exiting = true
    return Promise.all([...[...workers.values()].map((w) => stop(w)), ...stops.values()])
  }

  function call(w, fn, arg, timeoutMs = 300000) {
    return new Promise((resolve, reject) => {
      const id = ++w.seq
      const t = setTimeout(() => { w.calls.delete(id); reject(new Error('응답이 없습니다.')) }, timeoutMs)
      w.calls.set(id, { resolve: (v) => { clearTimeout(t); resolve(v) }, reject: (e) => { clearTimeout(t); reject(e) } })
      try { w.child.send({ type: 'call', id, fn, arg }) } catch (e) { w.calls.delete(id); clearTimeout(t); reject(e) }
    })
  }

  /** Count a proxied request as use of its project (idle stop waits for long streams to end). */
  function track(w, res) {
    w.inflight++; w.lastUsed = Date.now()
    res.once('close', () => { w.inflight--; w.lastUsed = Date.now() })
  }

  // Projects nobody used for a while stop (memory); those kept (keep) and those in a call stay.
  setInterval(() => {
    for (const w of [...workers.values()]) {
      if (keep(w.id) || busy(w) || Date.now() - w.lastUsed < idleMs) continue
      log(`쓰지 않아 멈춤: ${w.name} (${w.id})`)
      stop(w)
    }
  }, Math.min(60000, Math.max(1000, idleMs / 2))).unref()

  /**
   * The project, once it is ready or has failed: its worker (started if it was stopped), or what
   * `open` says when the caller runs it itself. `{ phase: 'error', error }` when it cannot run.
   */
  function whenReady(id, timeoutMs) {
    const until = Date.now() + timeoutMs
    const failed = (error, refused = true) => ({ id, phase: 'error', error, refused }) // refused: not for anything in its logs
    let w = null // the worker this call waits on: not stopped for idling or for room meanwhile
    const hold = (next) => { if (w) w.waiting--; w = next || null; if (w) w.waiting++ }
    return new Promise((done) => {
      const resolve = (r) => { hold(null); done(r) }
      const tick = () => {
        const late = Date.now() > until
        const mine = open().find((o) => o.id === id)
        if (mine) {
          hold(null)
          if (mine.phase === 'ready' || mine.phase === 'error' || late) return resolve(mine)
          return setTimeout(tick, 250)
        }
        if (exiting) return resolve(failed('종료하는 중입니다.'))
        if (!projects.get(id)) return resolve(failed(`없는 프로젝트입니다: ${id}`))
        const cur = workers.get(id)
        if (w && !cur && w.gone) return resolve(failed(w.gone, false))
        // the first look may restart a failed worker (worker()); after that only wait on it
        const next = w && cur ? cur : worker(id)
        hold(next)
        if (!next) {
          if (max < 1) return resolve(failed('열려 있지 않은 프로젝트를 띄우지 않도록 설정되어 있습니다 (STUDIO_MCP_BACKGROUND_PROJECTS=0).'))
          if (late) return resolve(failed(`동시에 띄우는 프로젝트 ${max}개가 모두 호출을 처리하는 중입니다 (STUDIO_MCP_BACKGROUND_PROJECTS).`))
          return setTimeout(tick, 250)
        }
        next.lastUsed = Date.now()
        if (next.phase === 'ready' || next.phase === 'error' || late) return resolve(next)
        setTimeout(tick, 250)
      }
      tick()
    })
  }

  /**
   * Stops what a crashed run of this project's worker left behind (the pid files in its run folder)
   * — a running worker does that itself when it starts; this is for the caller about to open the
   * project on its own (the desktop: the folder's PostgreSQL must be gone first).
   */
  function reap(id) {
    if (stops.has(id)) return stops.get(id).then(() => reap(id))
    if (workers.has(id)) return Promise.resolve()
    const runDir = (workerOptions(id) || {}).runDir || path.join(projects.dirOf(id), 'run')
    let left = []
    try { left = fs.readdirSync(runDir).filter((f) => f.endsWith('.pid')) } catch {}
    if (!left.length) return Promise.resolve()
    log(`이전 실행이 남긴 프로세스 정리: ${id} (${left.join(', ')})`)
    const done = new Promise((resolve) => {
      const child = spawn(id, { reap: true })
      child.on('exit', resolve)
      child.on('error', resolve)
    })
    stops.set(id, done) // a worker asked for meanwhile starts after this
    done.then(() => { if (stops.get(id) === done) stops.delete(id) })
    return done
  }

  /** What is running, the caller's own projects first — for GET /projects. */
  const list = () => [...open(), ...workers.values()].map((w) => ({ id: w.id, name: (projects.get(w.id) || w).name, phase: w.phase, ...(w.open ? { open: true } : {}) }))

  return { workers, start, worker, stop, release, stopAll, call, track, whenReady, reap, list, max }
}

/**
 * workers   createWorkers()
 * file      <data>/mcp-gateway.json — { port, pid }, removed when the gateway closes
 * port      preferred port; `fallback`: any free one when it is taken (the desktop — server mode's
 *           gateway may hold it on the same machine)
 */
function createGateway({ workers: pool, projects, file, port, fallback = false }) {
  let server = null

  function json(res, status, body) {
    res.writeHead(status, { 'content-type': 'application/json; charset=utf-8', 'cache-control': 'no-store' })
    res.end(JSON.stringify(body))
  }
  // a boot error names its log by file only: say which project's folder
  const why = (id, w) => (!w.error ? null : w.refused ? w.error : `${String(w.error).split('\n')[0]} — 로그 폴더: ${path.join(projects.dirOf(id), 'logs')}`)

  async function handler(req, res) {
    const u = new URL(req.url, 'http://127.0.0.1')
    if (u.pathname === '/projects' || u.pathname === '/projects/') return json(res, 200, { workers: pool.list() })
    const m = u.pathname.match(/^\/projects\/([^/]+)(\/ready|\/mcp(?:\/.*)?)$/)
    if (!m) return json(res, 404, { error: 'not found' })
    const id = decodeURIComponent(m[1])
    const p = projects.get(id)
    if (!p) return json(res, 404, { error: `없는 프로젝트입니다: ${id}`, error_code: 'project_not_found' })
    if (m[2] === '/ready') {
      const secs = Math.min(Math.max(Number(u.searchParams.get('timeout')) || 240, 1), 600)
      const w = await pool.whenReady(id, secs * 1000)
      return json(res, w.phase === 'ready' ? 200 : 503, { id, name: p.name, phase: w.phase, error: why(id, w) })
    }
    const w = await pool.whenReady(id, 240000)
    if (w.phase !== 'ready') return json(res, 503, { error: `프로젝트 「${p.name}」 가 준비되지 않았습니다: ${why(id, w) || w.phase}`, error_code: 'project_unavailable' })
    if (pool.workers.get(id) === w) pool.track(w, res)
    return proxy(req, res, w.ports.mcp, (url) => url.replace(/^\/projects\/[^/]+/, ''))
  }

  function listenOn(p) {
    const s = http.createServer((req, res) => handler(req, res).catch((e) => {
      if (res.headersSent) return res.destroy()
      json(res, 500, { error: String(e && e.message || e) })
    }))
    s.keepAliveTimeout = 5000
    return new Promise((resolve, reject) => { s.once('error', reject); s.listen(p, '127.0.0.1', () => resolve(s)) })
  }

  /** Opens the gateway and writes its file; resolves to the port. A failure leaves no file behind. */
  async function listen() {
    try {
      try { server = await listenOn(port) } catch (e) { if (!fallback) throw e; server = await listenOn(0) }
      fs.writeFileSync(file, JSON.stringify({ port: server.address().port, pid: process.pid }))
      return server.address().port
    } catch (e) {
      try { fs.rmSync(file, { force: true }) } catch {}
      throw e
    }
  }

  function close() {
    try { if (server) server.close() } catch {}
    try { if (JSON.parse(fs.readFileSync(file, 'utf8')).pid === process.pid) fs.rmSync(file) } catch {}
  }

  return { handler, listen, close, port: () => (server && server.address() ? server.address().port : null) }
}

module.exports = { createWorkers, createGateway }
