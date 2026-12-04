'use strict'
// Publishing the running project to Ontologic Platform — the server product where people use what
// was built here. The package (.ogpp, ogp-project/3: the whole project the first time, then only
// what changed) is built and uploaded by Platform's own publisher, which ships in
// resources/platform-publish (SOURCE.md there) and runs on the runtime's Python. It reads this
// project's data folder and engine (read-only) and puts the package in the Storage bucket
// `ontologic-projects` of the Supabase the person names, as <key>/…, where a Platform admin picks
// it up. There is no sign-in: the person gives the Supabase address and a Supabase key (the
// "token"), and every Storage call carries that key. The key is a secret with wide rights on that
// Supabase — it is kept in its own 0600 file, reaches the publisher in its environment only, and is
// never on a command line, in a log or in a response (the screen learns `token_set`, nothing more).
//
//   <root>/platform-publish.json               where to: Supabase URL, publisher name
//   <root>/platform-publish-secrets.json       the token (0600, like secrets.json) and the address it was given for
//   <project>/platform-publish/project.json    this project's key on Platform, ontologies left out, the last upload
//   <project>/platform-publish/state/<key>/    the publisher's own state (head.ogps — what the next publish is compared with)
//
//   /platform-publish/api/settings   GET · POST { supabase_url, token, published_by, key, exclude }
//                                    token: a string replaces it, '' or null clears it; it is never sent back
//   /platform-publish/api/status     GET → the settings + { ontologies, unpublished, last, job, error }
//   /platform-publish/api/publish    POST { exclude?, key?, full? }
//                                    → { unchanged } | { sequence, kind, object, size, counts, … } · 4xx { error, code }
//   /platform-publish/api/job        GET → { job: { stage, started_at } | null } — the publish or pull in progress
//   /platform-publish/api/remote     GET → { head, local, behind, pull, steps } — what is on Storage that this PC has not taken
//   /platform-publish/api/pull       POST { prefer?: 'remote' | 'local' } → { applied, conflicts, … } | { unchanged }
//                                    409 { code: 'conflicts', conflicts, count } — ask which side to keep, then send prefer
//
// The chain on Storage has two writers now: this app, and Ontologic Platform, which adds data-only steps of
// its own (a scheduled agent that keeps law texts current, say — Platform specs/012). Before publishing, the
// steps Platform added have to be merged into this project's graph ("Platform 에서 받아오기",
// resources/platform-publish/studio_pull.py); publishing without them is refused (code `behind`), because it
// would upload this PC's older values over Platform's.
//
// The token belongs to one address: saving another Supabase address without a token forgets the
// saved one, so a key is never sent to a server it was not typed for.
//
// The project key is the folder in the bucket, and nothing else separates one person's projects
// from another's there: it must be unique in that Supabase. Every installation has a project
// `default`, so that one gets no key by itself — the person types one before its first publish
// (`key_suggestion`: the project's name, as far as it can be written in a key).
const fs = require('fs')
const os = require('os')
const path = require('path')
const { spawn } = require('child_process')
const services = require('./services')
const { createProjects, DEFAULT } = require('./projects')
const { version } = require('../../package.json')

const BUCKET = 'ontologic-projects'
const KEY = /^[A-Za-z0-9_-]{1,64}$/
const STATUS_TIMEOUT = 60000
// a first publish of a large graph reads every node over Bolt and uploads tens of MB
const PUBLISH_TIMEOUT = 30 * 60000

const toolDir = (rt) => path.join(rt.resources, 'platform-publish')

/**
 * The publisher's environment: its own modules only (it needs none of Studio's), psql from this
 * runtime, the ports of the engine that is running now, and what the manifest says about this app.
 */
function toolEnv(rt, ports) {
  const env = {
    ...services.baseEnv(),
    PATH: services.augmentedPath(), // git — the manifest's studio.commit, from a source checkout only
    PYTHONPATH: toolDir(rt), PYTHONUNBUFFERED: '1', PYTHONDONTWRITEBYTECODE: '1', PYTHON_DOTENV_DISABLED: '1',
    OGP_STUDIO_RUNTIME: rt.root, OGP_STUDIO_SRC: path.dirname(rt.root), OGP_STUDIO_VERSION: version,
  }
  if (ports) env.OGP_STUDIO_PORTS = JSON.stringify(ports)
  for (const k of ['OGP_PUBLISH_TOKEN', 'OGP_PUBLISH_STATE']) delete env[k]
  return env
}

function readJson(file) {
  try { return JSON.parse(fs.readFileSync(file, 'utf8')) || {} } catch { return {} }
}
function writeJson(file, value) {
  fs.mkdirSync(path.dirname(file), { recursive: true })
  const tmp = `${file}.tmp`
  fs.writeFileSync(tmp, JSON.stringify(value, null, 2), { mode: 0o600 })
  fs.chmodSync(tmp, 0o600) // a leftover .tmp keeps its old mode
  fs.renameSync(tmp, file)
}

/** A project name as a key: what [A-Za-z0-9_-] can keep of it ('' when nothing is left — a Korean name). */
function slug(name) {
  return String(name || '').normalize('NFKD').replace(/[\u0300-\u036f]/g, '').replace(/[^A-Za-z0-9_-]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 64).toLowerCase()
}

function osUser() {
  try { return os.userInfo().username || '' } catch { return '' }
}

const fail = (status, message, code) => Object.assign(new Error(message), { status, ...(code ? { code } : {}) })

function createPlatformPublish({ rt, dirs, ports, ready = () => true, log }) {
  const projectId = dirs.userData === dirs.root ? DEFAULT : path.basename(dirs.userData)
  const settingsFile = path.join(dirs.root, 'platform-publish.json')
  const secretsFile = path.join(dirs.root, 'platform-publish-secrets.json')
  const projectFile = path.join(dirs.userData, 'platform-publish', 'project.json')
  const stateDir = path.join(dirs.userData, 'platform-publish', 'state')
  let job = null // the publish in progress: { stage, started_at, child }
  const children = new Set()

  const cleanUrl = (v) => String(v || '').trim().replace(/\/+$/, '')
  const cleanList = (v) => (Array.isArray(v) ? [...new Set(v.map((x) => String(x).trim()).filter((x) => x && x.length <= 200))].slice(0, 500) : [])

  /** The saved token — only for the address it was saved with. Stays in this module: settings() says whether there is one. */
  function token(url) {
    const sec = readJson(secretsFile)
    return typeof sec.token === 'string' && sec.token && cleanUrl(sec.supabase_url) === url ? sec.token : ''
  }

  function settings() {
    const saved = readJson(settingsFile)
    const proj = readJson(projectFile)
    const p = createProjects(dirs.root).get(projectId)
    const url = cleanUrl(saved.supabase_url)
    return {
      supabase_url: url,
      token_set: !!token(url),
      // free text, shown on Platform as who published
      published_by: typeof saved.published_by === 'string' ? saved.published_by : osUser(),
      key: KEY.test(proj.key || '') ? proj.key : projectId === DEFAULT ? '' : projectId,
      key_suggestion: projectId === DEFAULT && p ? slug(p.name) : '',
      exclude: cleanList(proj.exclude),
      bucket: BUCKET,
      project: { id: projectId, name: p ? p.name : projectId },
    }
  }

  function save(b) {
    const saved = readJson(settingsFile)
    const proj = readJson(projectFile)
    const before = cleanUrl(saved.supabase_url)
    if (b.supabase_url !== undefined) {
      const url = cleanUrl(b.supabase_url)
      if (url && !/^https?:\/\/[^\s/]+/i.test(url)) throw fail(400, 'Supabase 주소는 http:// 또는 https:// 로 시작해야 합니다.', 'bad_url')
      saved.supabase_url = url
    }
    if (b.published_by !== undefined) saved.published_by = String(b.published_by || '').replace(/\s+/g, ' ').trim().slice(0, 100)
    if (b.key !== undefined) {
      if (!KEY.test(String(b.key))) throw fail(400, '프로젝트 키는 영문·숫자·_- 64자 이하입니다.', 'bad_key')
      proj.key = String(b.key)
    }
    if (b.exclude !== undefined) proj.exclude = cleanList(b.exclude)
    const url = cleanUrl(saved.supabase_url)
    if (b.token !== undefined) {
      const t = b.token === null ? '' : String(b.token).trim()
      if (t.length > 4096 || /\s/.test(t)) throw fail(400, '토큰이 올바르지 않습니다 — Supabase 키를 그대로 붙여 넣으세요.', 'bad_token')
      writeJson(secretsFile, t ? { supabase_url: url, token: t } : {})
    } else if (url !== before && fs.existsSync(secretsFile)) {
      writeJson(secretsFile, {}) // typed for the other address
    }
    writeJson(settingsFile, { supabase_url: url, ...(typeof saved.published_by === 'string' ? { published_by: saved.published_by } : {}) })
    writeJson(projectFile, proj)
  }

  /**
   * Runs the bundled publisher (resources/platform-publish/studio_publish.py) and resolves to its
   * last line: { ok: true, result } or { ok: false, code, message }. Its stage lines go to onStage.
   */
  function runTool(mode, args, { token: secret, onStage, timeoutMs } = {}) {
    return new Promise((resolve) => {
      const env = toolEnv(rt, ports)
      // the name as the app shows it — projects.json exists only once a project was made or changed
      env.OGP_STUDIO_PROJECT_NAME = (createProjects(dirs.root).get(projectId) || {}).name || projectId
      if (secret) env.OGP_PUBLISH_TOKEN = secret // the environment of this one process — not its arguments
      const child = spawn(services.python(rt), [path.join(toolDir(rt), 'studio_publish.py'), mode,
        '--studio-data', dirs.root, '--project', projectId, '--state-dir', stateDir, ...args],
        { cwd: dirs.userData, env, windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'] })
      children.add(child)
      let buf = '', last = null, stderr = '', timedOut = false, settled = false
      const line = (l) => {
        try {
          const m = JSON.parse(l)
          if (m && typeof m.ok === 'boolean') last = m
          else if (m && m.stage && onStage) onStage(m)
        } catch { /* not ours */ }
      }
      const timer = setTimeout(() => { timedOut = true; child.kill() }, timeoutMs)
      const done = (code) => {
        if (settled) return
        settled = true
        clearTimeout(timer)
        children.delete(child)
        if (buf.trim()) line(buf)
        if (last) return resolve(last)
        // the publisher reports through stdout; anything else is the interpreter failing to start it
        for (const l of stderr.trim().split('\n').slice(-3)) if (l) log(`  studio_publish.py: ${l.slice(0, 300)}`)
        resolve(timedOut
          ? { ok: false, code: 'timeout', message: '발행이 시간 안에 끝나지 않아 멈췄습니다.' }
          : { ok: false, code: 'failed', message: `발행 도구를 실행하지 못했습니다 (exit ${code}).` })
      }
      child.stdout.setEncoding('utf8')
      child.stdout.on('data', (d) => {
        buf += d
        let i
        while ((i = buf.indexOf('\n')) >= 0) { line(buf.slice(0, i)); buf = buf.slice(i + 1) }
      })
      child.stderr.on('data', (d) => { stderr = (stderr + d).slice(-2000) })
      child.on('error', (e) => { stderr += String(e.message || e); done(-1) })
      child.on('close', done)
    })
  }

  /** What would go (ontologies published in Studio) and what went last, for the dialog. */
  async function status() {
    const st = settings()
    const r = await runTool('status', st.key ? ['--key', st.key] : [], { timeoutMs: STATUS_TIMEOUT })
    const res = r.ok ? r.result : {}
    const head = res.head || null
    const saved = readJson(projectFile).last
    return {
      ...st,
      ontologies: res.published ? res.published.map((o) => ({ ...o, excluded: st.exclude.includes(o.schema_id) || st.exclude.includes(o.name) })) : null,
      unpublished: res.unpublished || [],
      // the object name and size are this app's own note of the upload; the rest is the publisher's state
      // `origin: 'platform'` — the head is a step Platform published and this PC pulled, not one this PC published
      last: head ? { sequence: head.sequence, kind: head.kind, at: head.created_at, by: head.published_by, hash: head.hash, counts: head.counts, origin: head.origin || 'studio',
                     ...(saved && saved.hash === head.hash ? { object: saved.object, size: saved.size } : {}) } : null,
      job: job ? { stage: job.stage, kind: job.kind || 'publish', started_at: job.started_at } : null,
      error: r.ok ? (res.error ? res.error.message : null) : r.message,
    }
  }

  async function publish(b) {
    if (job) throw fail(409, '이미 발행하는 중입니다.', 'busy')
    const st = settings()
    if (!st.supabase_url) throw fail(400, 'Supabase 주소를 먼저 넣으세요.', 'no_settings')
    const secret = token(st.supabase_url)
    if (!secret) throw fail(400, '토큰이 없습니다 — Supabase 키를 넣으세요.', 'no_token')
    const key = b.key !== undefined ? String(b.key) : st.key
    if (!key) throw fail(400, '프로젝트 키를 넣으세요.', 'no_key')
    const exclude = b.exclude !== undefined ? cleanList(b.exclude) : st.exclude
    save({ key, exclude }) // remembered for the next time
    job = { stage: 'start', started_at: new Date().toISOString() }
    try {
      const r = await runTool('publish', ['--key', key, '--supabase-url', st.supabase_url, '--published-by', st.published_by,
        ...exclude.flatMap((x) => ['--exclude', x]), ...(b.full ? ['--full'] : [])],
        { token: secret, onStage: (m) => { if (job) job.stage = m.stage }, timeoutMs: PUBLISH_TIMEOUT })
      if (!r.ok) {
        log(`Platform 발행 실패 (${projectId} → ${key}): ${r.code}`)
        // behind: Platform added steps this PC has not taken — the screen offers to pull them (r.remote says which)
        throw Object.assign(fail(r.code === 'behind' ? 409 : 400, r.message, r.code), r.remote ? { extra: { remote: r.remote } } : {})
      }
      const out = r.result
      if (out.unchanged) {
        log(`Platform 발행 (${projectId} → ${key}): 바뀐 것 없음`)
        return { unchanged: true, key }
      }
      const object = String(out.uploaded || '').replace(`${BUCKET}/`, '')
      const last = { sequence: out.sequence, kind: out.kind, hash: out.hash, size: out.size, object, bucket: BUCKET, key,
        at: new Date().toISOString(), by: st.published_by, counts: out.counts, ontologies: out.ontologies, excluded: out.excluded }
      writeJson(projectFile, { ...readJson(projectFile), last })
      log(`Platform 발행 (${projectId} → ${key}): s${out.sequence} ${out.kind} ${out.size} bytes → ${BUCKET}/${object}`)
      return { ...last, files: out.files, ...(out.notes ? { notes: out.notes } : {}) }
    } finally {
      job = null
    }
  }

  const storageArgs = (st) => ['--key', st.key, '--supabase-url', st.supabase_url]

  /** What Storage has that this PC has not taken: the steps since this PC's last publish or pull. No engine needed. */
  async function remote() {
    const st = settings()
    const secret = st.supabase_url && token(st.supabase_url)
    if (!secret || !st.key) return { configured: false, head: null, behind: 0, pull: false, steps: [] }
    const r = await runTool('remote', storageArgs(st), { token: secret, timeoutMs: STATUS_TIMEOUT })
    if (!r.ok) throw fail(400, r.message, r.code)
    return { configured: true, ...r.result }
  }

  /** Merge the steps Platform added into this project's graph. prefer: which side wins where both changed the same thing. */
  async function pull(b) {
    if (job) throw fail(409, '이미 발행하거나 받아오는 중입니다.', 'busy')
    const st = settings()
    if (!st.supabase_url) throw fail(400, 'Supabase 주소를 먼저 넣으세요.', 'no_settings')
    const secret = token(st.supabase_url)
    if (!secret) throw fail(400, '토큰이 없습니다 — Supabase 키를 넣으세요.', 'no_token')
    if (!st.key) throw fail(400, '프로젝트 키를 넣으세요.', 'no_key')
    const prefer = b.prefer === 'remote' || b.prefer === 'local' ? b.prefer : null
    job = { stage: 'start', kind: 'pull', started_at: new Date().toISOString() }
    try {
      const r = await runTool('pull', [...storageArgs(st), ...st.exclude.flatMap((x) => ['--exclude', x]), ...(prefer ? ['--prefer', prefer] : [])],
        { token: secret, onStage: (m) => { if (job) job.stage = m.stage }, timeoutMs: PUBLISH_TIMEOUT })
      if (!r.ok) {
        const { ok: _ok, message, code, ...extra } = r
        log(`Platform 에서 받아오기 (${projectId} ← ${st.key}): ${code}${extra.count ? ` ${extra.count}건` : ''}`)
        throw Object.assign(fail(code === 'conflicts' ? 409 : 400, message, code), { extra })
      }
      const out = r.result
      if (out.unchanged) return { unchanged: true, head: out.head }
      const a = out.applied || {}
      log(`Platform 에서 받아오기 (${projectId} ← ${st.key}): s${out.head.sequence} 까지 — 노드 +${a.create || 0} ~${a.update || 0} -${a.delete || 0}, 관계 +${a.link || 0} ~${a.relink || 0} -${a.unlink || 0}` +
        (out.conflicts ? `, 충돌 ${out.conflicts}건(${out.prefer === 'remote' ? 'Platform 것으로' : '이 PC 것을 둠'})` : ''))
      return out
    } finally {
      job = null
    }
  }

  // ── HTTP ─────────────────────────────────────────────────────────────
  const json = (res, code, body) => { res.writeHead(code, { 'content-type': 'application/json; charset=utf-8', 'cache-control': 'no-store' }); res.end(JSON.stringify(body)) }
  const body = (req) => new Promise((resolve, reject) => {
    let s = ''
    req.on('data', (d) => {
      s += d
      if (s.length > 256 << 10) { s = ''; req.destroy(); reject(fail(413, '요청 본문이 너무 큽니다.')) }
    })
    req.on('end', () => { try { resolve(s ? JSON.parse(s) : {}) } catch { resolve({}) } })
  })

  /**
   * Changes and publishing come from the Studio screen only: not from a code app (/apps/* shares this
   * origin), and not from another site's page. A browser that says where a request comes from must say
   * same-origin (it does not say on a plain-http address other than localhost), and the body must be
   * sent as JSON — never a request another site's page can make without asking first (a preflight,
   * which nothing here answers).
   */
  function fromStudio(req) {
    let from = ''
    try { from = new URL(req.headers.referer || '').pathname } catch {}
    const site = req.headers['sec-fetch-site']
    return (from === '/' || from.startsWith('/lite-shell/')) && (site === undefined || site === 'same-origin')
      && /^application\/json\b/i.test(req.headers['content-type'] || '')
  }

  async function handle(req, res, u) {
    const p = new URL(u, 'http://x').pathname
    try {
      if (req.method !== 'GET' && !fromStudio(req)) throw fail(403, 'Platform 발행은 Studio 화면에서만 할 수 있습니다.')
      if (p === '/settings' && req.method === 'GET') return json(res, 200, settings())
      if (p === '/settings' && req.method === 'POST') { save(await body(req)); return json(res, 200, settings()) }
      if (p === '/job' && req.method === 'GET') return json(res, 200, { job: job ? { stage: job.stage, kind: job.kind || 'publish', started_at: job.started_at } : null })
      if (p === '/remote' && req.method === 'GET') return json(res, 200, await remote())
      if (p !== '/status' && p !== '/publish' && p !== '/pull') return json(res, 404, { error: 'not found' })
      if (!ready()) throw fail(503, '아직 시작하는 중입니다.')
      if (p === '/status' && req.method === 'GET') return json(res, 200, await status())
      if (p === '/publish' && req.method === 'POST') return json(res, 200, await publish(await body(req)))
      if (p === '/pull' && req.method === 'POST') return json(res, 200, await pull(await body(req)))
      return json(res, 405, { error: 'GET, POST' })
    } catch (e) {
      return json(res, e.status || 500, { error: e.message, ...(e.code ? { code: e.code } : {}), ...(e.extra || {}) })
    }
  }

  function stopAll() { for (const c of children) c.kill() }

  return { handle, stopAll, settings, status, remote, pull }
}

module.exports = { createPlatformPublish, toolEnv, toolDir }
