// A project that is NOT open, queried through MCP, reads its keychain-referenced datasource (0.1.5).
// MCP reaches a project besides the open one through the gateway, which runs it in a background worker
// (src/server/worker.js, Node — no keychain). The worker gets its project's kept secrets from the app's
// main process over the fork channel (mcp-gateway.js `secretFor`), never from a file.
//   ONTOLOGY_LITE_USER_DATA=<new folder> node scripts/e2e-background-project.js [--dev]
// 1  a second project with the sample (its datasources erp · wms · crm by keychain reference) is created and
//    opened; a datasource of its own (a PostgreSQL the test names — BG_PG_HOST/PORT/DATABASE/SCHEMA/USER, password
//    BG_PG_PASSWORD; default: the org-quota lab's read-only account on 127.0.0.1:15432) is connected by reference
//    and a virtual node BgRows over BG_PG_TABLE goes into its graph
// 2  back to the default project — the second one is no longer open
// 3  MCP (the open project's endpoint) → ontology_graph_cypher with project=<second>: the gateway starts it in
//    the background (its sample datasources registered again on the worker's port, with the kept references) and
//    the virtual node reads the source through its reference: as many rows as while it was open
// 4  nothing decrypted left on disk or in the logs: no secrets.json in its folder, neither its PostgreSQL
//    superuser password nor the sample source password in its project.log or the app's desktop.log
// Results: docs/specs/ontological-studio_fabric-secrets/e2e/results/background-project-result.json
'use strict'
const path = require('path')
const fs = require('fs')
const { _electron: electron } = require('playwright-core')
const neo4j = require('neo4j-driver')
const SRC = {
  host: process.env.BG_PG_HOST || '127.0.0.1', port: Number(process.env.BG_PG_PORT || 15432), database: process.env.BG_PG_DATABASE || 'unitplan',
  schema: process.env.BG_PG_SCHEMA || 'plan', user: process.env.BG_PG_USER || 'fabric_ro', password: process.env.BG_PG_PASSWORD || process.env.LAB_RO_PASSWORD,
  table: process.env.BG_PG_TABLE || 'tb41', key: process.env.BG_PG_KEY || 'c001',
}
if (!SRC.password) throw new Error('BG_PG_PASSWORD (or LAB_RO_PASSWORD) names the source password')

const ROOT = path.resolve(__dirname, '..')
const OUT = path.join(ROOT, 'docs', 'specs', 'ontological-studio_fabric-secrets', 'e2e', 'results')
const dev = process.argv.includes('--dev')
const UD = process.env.ONTOLOGY_LITE_USER_DATA
if (!UD) throw new Error('ONTOLOGY_LITE_USER_DATA must point at a new data folder')
const KC = process.env.ONTOLOGY_LITE_KEYCHAIN_NAME || 'Ontological Studio Test background'
const APP = process.platform === 'win32'
  ? path.join(ROOT, 'dist', 'win-unpacked', 'Ontological Studio.exe')
  : path.join(ROOT, 'dist', process.arch === 'arm64' ? 'mac-arm64' : 'mac', 'Ontological Studio.app', 'Contents', 'MacOS', 'Ontological Studio')

const result = { mode: dev ? 'dev' : 'packaged', checks: {}, steps: {} }
let failed = 0
function check(name, ok, detail) {
  result.checks[name] = { ok: !!ok, detail }
  if (!ok) failed++
  console.log(`${ok ? '✔' : '✘'} ${name}${detail !== undefined ? ' — ' + JSON.stringify(detail).slice(0, 300) : ''}`)
}
const sleep = (ms) => new Promise((r) => setTimeout(r, ms))

async function main() {
  fs.mkdirSync(OUT, { recursive: true })
  const env = { ...process.env, ONTOLOGY_LITE_USER_DATA: UD, ONTOLOGY_LITE_KEYCHAIN_NAME: KC, ONTOLOGICAL_STUDIO_LANG: 'ko' }
  delete env.ELECTRON_RUN_AS_NODE
  const t0 = Date.now()
  let pDir = null
  const app = dev ? await electron.launch({ args: [ROOT], cwd: ROOT, env }) : await electron.launch({ executablePath: APP, env })
  try {
    const shell = await app.firstWindow()
    while (!shell.url().includes('/lite-shell/') && Date.now() - t0 < 300000) await shell.waitForTimeout(250)
    const first = await shell.evaluate(() => fetch('/app/status').then((r) => r.json()))
    const web = `http://127.0.0.1:${first.ports.web}`
    const status = () => fetch(web + '/app/status').then((r) => r.json()).catch(() => ({}))
    const readyIn = async (folder, ms) => {
      const until = Date.now() + ms
      for (;;) {
        const s = await status()
        if (s.phase === 'ready' && s.userData === folder) return s
        if (Date.now() > until) throw new Error(`not ready in ${folder}: ${JSON.stringify(s).slice(0, 300)}`)
        await sleep(500)
      }
    }
    const bridge = async (method, p, body) => {
      const r = await fetch(web + '/fabric-bridge/fabric' + p, { method, headers: { 'content-type': 'application/json' }, body: body ? JSON.stringify(body) : undefined })
      const j = await r.json().catch(() => ({}))
      if (!r.ok) throw new Error(`${method} ${p}: ${j.error || r.status}`)
      return j
    }

    // 1 — the second project, opened
    const p = await shell.evaluate(() => window.liteShell.projects('create', { name: '백그라운드 시험', sample: true, open: true }))
    pDir = path.join(UD, 'projects', p.id) // projects.js dirOf
    let t = Date.now()
    await readyIn(pDir, 600000)
    result.steps.openSecondMs = Date.now() - t
    const creds = await bridge('GET', '/credentials')
    const erp = (creds.datasources || []).find((d) => d.name === 'erp')
    check('the second project\'s sample datasource keeps a keychain reference', erp && erp.credentials === 'keychain:ds/erp', erp)
    await bridge('POST', '/datasources', { name: 'bgsrc', engine: 'postgres', host: SRC.host, port: SRC.port, database: SRC.database, schema: SRC.schema, user: SRC.user, password: SRC.password })
    const own = ((await bridge('GET', '/credentials')).datasources || []).find((d) => d.name === 'bgsrc')
    check('its own datasource keeps a keychain reference', own && own.credentials === 'keychain:ds/bgsrc', own)
    await bridge('POST', '/virtual-nodes', { label: 'BgRows', source: `bgsrc.${SRC.table}`, key: SRC.key, properties: [SRC.key], graph: 'ontology' })
    const secrets = JSON.parse(await app.evaluate(({ safeStorage }, b) => safeStorage.decryptString(Buffer.from(b, 'base64')),
      JSON.parse(fs.readFileSync(path.join(pDir, 'credentials.json'), 'utf8')).items['app/secrets']))
    // the same count while the project is open (Bolt, its own superuser)
    const st2 = await status()
    const driver = neo4j.driver(`bolt://127.0.0.1:${st2.ports.bolt}`, neo4j.auth.basic('og', secrets.pgPassword))
    let expected
    try {
      const sess = driver.session({ database: 'ontology' })
      try { expected = (await sess.run('MATCH (s:BgRows) RETURN count(s) AS n')).records[0].get('n').toNumber() } finally { await sess.close() }
    } finally { await driver.close() }
    result.steps.expectedRows = expected
    check('while open, the virtual node reads the source', expected > 0, expected)

    // 2 — back to the default project
    await shell.evaluate(() => window.liteShell.projects('switch', { id: 'default' })).catch(() => {})
    t = Date.now()
    const back = await readyIn(UD, 300000)
    result.steps.switchBackMs = Date.now() - t
    check('the default project is the open one again', back.userData === UD)

    // 3 — MCP, the open project's endpoint, a tool call for the second project
    const U = `http://127.0.0.1:${back.ports.mcp}/mcp`
    const H = { 'content-type': 'application/json', accept: 'application/json, text/event-stream' }
    const rpcBody = async (r) => {
      const text = await r.text()
      const line = text.split('\n').find((l) => l.startsWith('data: ')) // SSE or plain JSON
      return JSON.parse(line ? line.slice(6) : text)
    }
    let r = await fetch(U, { method: 'POST', headers: H, body: JSON.stringify({ jsonrpc: '2.0', id: 1, method: 'initialize', params: { protocolVersion: '2025-03-26', capabilities: {}, clientInfo: { name: 'e2e', version: '0' } } }) })
    const sid = r.headers.get('mcp-session-id')
    await rpcBody(r)
    const HS = { ...H, ...(sid ? { 'mcp-session-id': sid } : {}) }
    await fetch(U, { method: 'POST', headers: HS, body: JSON.stringify({ jsonrpc: '2.0', method: 'notifications/initialized' }) })
    t = Date.now()
    r = await fetch(U, { method: 'POST', headers: HS, body: JSON.stringify({ jsonrpc: '2.0', id: 2, method: 'tools/call', params: { name: 'ontology_graph_cypher', arguments: { query: 'MATCH (s:BgRows) RETURN count(s) AS n', project: p.id } } }) })
    const call = await rpcBody(r)
    result.steps.mcpCallMs = Date.now() - t
    const text = call.result && call.result.content && call.result.content[0] && call.result.content[0].text
    let payload = null
    try { payload = JSON.parse(text) } catch { payload = { raw: text, error: call.error } }
    result.mcp = payload
    const rows = payload && (payload.rows || payload.records || payload.results || payload.data)
    const n = Array.isArray(rows) && rows[0] ? (rows[0].n ?? (Array.isArray(rows[0]) ? rows[0][0] : undefined)) : undefined
    check('MCP answered from the second project, not the open one', payload && payload._project && payload._project.id === p.id, payload && payload._project)
    check('the not-open project reads its keychain-referenced datasource', result.steps.expectedRows > 0 && Number(n) === result.steps.expectedRows, { n, expected: result.steps.expectedRows, error: payload && payload.error })
    const gw = await fetch(`http://127.0.0.1:${JSON.parse(fs.readFileSync(path.join(UD, 'mcp-gateway.json'), 'utf8')).port}/projects`).then((x) => x.json()).catch(() => null)
    const bg = gw && Array.isArray(gw.workers) && gw.workers.find((x) => x.id === p.id)
    check('it ran in the background (the gateway\'s worker)', bg && bg.phase === 'ready', bg)

    // 4 — nothing decrypted on disk or in the logs
    check('no secrets.json written in its folder', !fs.existsSync(path.join(pDir, 'secrets.json')))
    const plog = fs.readFileSync(path.join(pDir, 'logs', 'project.log'), 'utf8')
    const dlog = fs.readFileSync(path.join(UD, 'logs', 'desktop.log'), 'utf8')
    const leaked = [secrets.pgPassword, secrets.fabricPassword, SRC.password].filter((s) => s && (plog.includes(s) || dlog.includes(s)))
    check('no decrypted secret in its project.log or the app\'s desktop.log', leaked.length === 0, { found: leaked.length })
    check('the worker said where its secrets came from', /앱이 풀어 줌/.test(plog))
    check('the worker registered the sample again with the kept references (its own port)', !/프로젝트를 시작하지 못했습니다|BOOT FAILED/.test(plog), plog.split('\n').filter((l) => /예제 데이터소스를 다시 등록|BOOT FAILED/.test(l)).slice(-2))
  } finally {
    await app.close().catch(() => {})
  }
  // the app quit stops the background worker, which removes its connectors' files
  if (pDir) check('after quit, the background project\'s connector files are gone', !fs.existsSync(path.join(pDir, 'run', 'creds')))
  result.ms = Date.now() - t0
  fs.writeFileSync(path.join(OUT, 'background-project-result.json'), JSON.stringify(result, null, 2))
  console.log(failed ? `background project: ${failed} check(s) failed` : `background project passed (${Object.keys(result.checks).length} checks)`)
  process.exit(failed ? 1 : 0)
}
main().catch((e) => { console.error(e); process.exit(1) })
