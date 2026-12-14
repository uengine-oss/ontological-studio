'use strict'
// One project's services (src/main/runtime.js) in a process of their own, forked by the project
// workers of src/main/mcp-gateway.js. Several projects run side by side this way — each worker has
// its own ports (<project>/ports.json), pid files (<project>/run) and logs; procs.js keeps one
// project's children per process. Server mode (src/server/index.js) runs every project so and
// proxies a signed-in person's requests to the worker of the project that person chose; the
// desktop app (src/main/index.js) runs the open project itself and, so, the projects MCP asks for
// besides it. The parent talks to the worker over the fork channel:
//   worker → parent  { type: 'phase', phase } · { type: 'ready', ports, graph } · { type: 'failed', error }
//                    { type: 'reply', id, result | error }
//   parent → worker  { type: 'call', id, fn: 'info' | 'translate', arg } · { type: 'shutdown' }
// The desktop app adds, in OG_WORKER (JSON — workerOptions in index.js):
//   root, resources   where the runtime is (a packaged app: not next to this file)
//   runDir, portsFile the default project's folder holds the app's own; in the background it gets others
//   avoidPorts        the app's ports — the open project's, also while it is not listening on them
//   lang              the app's language (lang.js)
//   reap              only stop what a crashed run left in the pid folder, then exit
//   secrets           the parent decrypts this project's kept secrets (the app's own, its datasources'
//                     keychain references) — this process has no keychain:
//                     worker → parent { type: 'secret', id, name } · parent → worker { type: 'secret-reply', id, value | error }
const fs = require('fs')
const net = require('net')
const path = require('path')
const procs = require('../main/procs')
const { PREFERRED } = require('../main/ports')
const { createRuntime, runtimePaths, dataDirs } = require('../main/runtime')
const { createProjects } = require('../main/projects')
const { version } = require('../../package.json')

const [userData, projectId] = process.argv.slice(2)
let opt = {}
try { opt = JSON.parse(process.env.OG_WORKER || '{}') } catch {}
delete process.env.OG_WORKER
// server mode: the key the gateway signs the calling person with (caller-user.js) — kept out of the environment
if (opt.userKey) require('../main/caller-user').setKey(opt.userKey)
// Electron's binary runs this file as Node; the services started here get the environment the app's own get
if (process.versions.electron) delete process.env.ELECTRON_RUN_AS_NODE
if (opt.lang) {
  process.env.ONTOLOGICAL_STUDIO_LANG = opt.lang
  require('../main/lang').init({ getLocale: () => opt.lang }, userData)
}
const ROOT = opt.root || path.resolve(__dirname, '..', '..')
const rt = runtimePaths(ROOT, opt.resources)
const projects = createProjects(userData)
const project = projects.get(projectId)
if (!project) { console.error(`없는 프로젝트입니다: ${projectId}`); process.exit(1) }
const dir = projects.dirOf(project.id)
// the shared studio.env stays the app's; ports and pid files are this project's, so projects can run together
const dirs = { ...dataDirs(dir, userData), runDir: opt.runDir || path.join(dir, 'run'), portsFile: opt.portsFile || path.join(dir, 'ports.json') }
fs.mkdirSync(dirs.logDir, { recursive: true })

const logFile = path.join(dirs.logDir, 'project.log')
function log(msg) {
  const line = `${new Date().toISOString()} ${msg}\n`
  fs.appendFileSync(logFile, line)
  process.stdout.write(`[${project.id}] ${line}`)
}

// which project Studio's MCP serves, and where the others are (ontology_mcp/projects.py — the
// `project` argument of its tools reaches another project through the MCP gateway, mcp-gateway.js)
process.env.OG_PROJECT_ID = project.id
process.env.OG_PROJECTS_ROOT = userData

const send = (m) => { try { if (process.connected) process.send(m) } catch {} }
// secrets of this project, decrypted by the parent (the desktop app's main process has the keychain); the
// parent answers for this worker's own project only. Kept in memory by the keeper (credentials.js).
const asked = new Map()
let askSeq = 0
const secretSource = opt.secrets ? {
  get: (name) => new Promise((resolve, reject) => {
    if (!process.connected) return reject(new Error('앱과의 연결이 없어 보관된 암호를 풀 수 없습니다'))
    const id = ++askSeq
    const t = setTimeout(() => { asked.delete(id); reject(new Error(`보관된 암호를 앱에서 받지 못했습니다 (${name})`)) }, 20000)
    asked.set(id, { resolve, reject, t })
    send({ type: 'secret', id, name: String(name) })
  }),
} : null
const runtime = createRuntime({ rt, dirs, log, sample: project.sample !== false, secretSource, hooks: { onProgress: (phase) => send({ type: 'phase', phase }) } })

process.on('message', async (m) => {
  if (!m || typeof m !== 'object') return
  if (m.type === 'shutdown') return exit(0)
  if (m.type === 'secret-reply') {
    const a = asked.get(m.id)
    if (!a) return
    asked.delete(m.id); clearTimeout(a.t)
    return typeof m.value === 'string' ? a.resolve(m.value) : a.reject(new Error(m.error || '보관된 암호를 받지 못했습니다'))
  }
  if (m.type !== 'call') return
  try {
    let result
    if (m.fn === 'info') result = runtime.info(version)
    else if (m.fn === 'translate') result = await runtime.translate(m.arg)
    else throw new Error(`unknown call ${m.fn}`)
    send({ type: 'reply', id: m.id, result })
  } catch (e) {
    send({ type: 'reply', id: m.id, error: String(e.message || e) })
  }
})

let exiting = false
async function exit(code) {
  if (exiting) return
  exiting = true
  await runtime.shutdown().catch((e) => log(`shutdown: ${e.message}`))
  // stopped while still booting: the boot went on and may have started more since
  for (let left = procs.running(); left.length; left = procs.running()) await Promise.all(left.map((p) => procs.stop(p.name, 10000)))
  process.exit(code)
}
for (const sig of ['SIGINT', 'SIGTERM']) process.on(sig, () => exit(0))
// the parent went away (crashed, SIGKILL): do not leave the services behind
process.on('disconnect', () => exit(0))

/**
 * Ports of its own for a project running next to the app's open one: a remembered port that is
 * among `avoid` (or none yet) becomes a free one, and runtime.js takes the file as the saved ports.
 */
async function ownPorts(file, avoid) {
  for (const k of Object.keys(PREFERRED)) delete process.env[`ONTOLOGY_LITE_${k.toUpperCase()}_PORT`] // those name the app's ports
  let saved = {}
  try { saved = JSON.parse(fs.readFileSync(file, 'utf8')) } catch {}
  const taken = new Set(avoid)
  const free = () => new Promise((resolve, reject) => {
    const s = net.createServer()
    s.once('error', reject)
    s.listen(0, '127.0.0.1', () => { const p = s.address().port; s.close(() => resolve(p)) })
  })
  for (const k of Object.keys(PREFERRED)) {
    while (!saved[k] || taken.has(saved[k])) saved[k] = await free()
    taken.add(saved[k])
  }
  fs.mkdirSync(path.dirname(file), { recursive: true })
  fs.writeFileSync(file, JSON.stringify(saved, null, 2))
}

if (opt.reap) procs.reapOrphans(rt.root, log).catch((e) => log(`reap: ${e.message}`)).finally(() => process.exit(0))
else {
  log(`프로젝트 ${project.name} (${project.id}) — ${dir}`)
  Promise.resolve(opt.avoidPorts && ownPorts(dirs.portsFile, opt.avoidPorts)).then(() => runtime.boot()).then(() => {
    send({ type: 'ready', ports: runtime.state.ports, graph: runtime.graph })
  }).catch((err) => {
    runtime.fail(err)
    send({ type: 'failed', error: String(err && err.message || err) })
  })
}
