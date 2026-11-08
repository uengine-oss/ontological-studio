// Scenario S6 — what Ontological Studio took from NVIDIA Auto Ontology on top of S1–S3 (docs/benchmark/plan.md):
// synonyms and certification (Studio patch 0006 glossary), literal probes, a verified Cypher behavior, and
// Apache Ossie YAML export/import from the 파일 menu. Against the real app, on a new data folder.
//   ONTOLOGY_LITE_USER_DATA=<new folder> node scripts/e2e-parity.js [--dev]
// Results: docs/benchmark/e2e/parity-result.json (+ the exported YAML next to it).
'use strict'
const path = require('path')
const fs = require('fs')
const { execFileSync } = require('child_process')
const { _electron: electron } = require('playwright-core')

const ROOT = path.resolve(__dirname, '..')
const OUT = path.join(ROOT, 'docs', 'benchmark', 'e2e')
const dev = process.argv.includes('--dev')
const UD = process.env.ONTOLOGY_LITE_USER_DATA
if (!UD) throw new Error('ONTOLOGY_LITE_USER_DATA must point at a new data folder')
const KC = process.env.ONTOLOGY_LITE_KEYCHAIN_NAME || `Ontological Studio Test ${path.basename(UD)}`
const APP = path.join(ROOT, 'dist', process.arch === 'arm64' ? 'mac-arm64' : 'mac', 'Ontological Studio.app', 'Contents', 'MacOS', 'Ontological Studio')
const SCHEMA = '공급망 운영 (예제)'
const result = { mode: dev ? 'dev' : 'packaged', checks: [] }
const check = (name, ok, detail) => {
  result.checks.push({ name, ok: !!ok, detail })
  console.log(`${ok ? '✔' : '✘'} ${name}${detail !== undefined ? ' — ' + JSON.stringify(detail).slice(0, 300) : ''}`)
  if (!ok) throw new Error(`check failed: ${name}`)
}

function mcpClient(url) {
  let session = null
  let id = 0
  const post = async (body) => {
    const r = await fetch(url, { method: 'POST', body: JSON.stringify(body),
      headers: { 'content-type': 'application/json', accept: 'application/json, text/event-stream', ...(session ? { 'mcp-session-id': session } : {}) } })
    session = r.headers.get('mcp-session-id') || session
    const text = await r.text()
    if (body.id === undefined) return null
    const data = (r.headers.get('content-type') || '').includes('text/event-stream')
      ? text.split('\n').filter((l) => l.startsWith('data:')).map((l) => JSON.parse(l.slice(5))).find((m) => m.id === body.id)
      : JSON.parse(text)
    if (data.error) throw new Error(JSON.stringify(data.error))
    return data.result
  }
  return {
    async init() {
      await post({ jsonrpc: '2.0', id: ++id, method: 'initialize', params: { protocolVersion: '2025-03-26', capabilities: {}, clientInfo: { name: 'e2e', version: '1' } } })
      await post({ jsonrpc: '2.0', method: 'notifications/initialized' })
    },
    async call(name, args) {
      const res = await post({ jsonrpc: '2.0', id: ++id, method: 'tools/call', params: { name, arguments: args } })
      const t = (res.content || []).find((c) => c.type === 'text')
      return res.structuredContent || (t ? JSON.parse(t.text) : res)
    },
  }
}

async function waitFor(fn, ms = 120000) {
  const t0 = Date.now()
  for (;;) { const v = await fn(); if (v) return v; if (Date.now() - t0 > ms) return null; await new Promise((r) => setTimeout(r, 500)) }
}

async function main() {
  fs.mkdirSync(OUT, { recursive: true })
  const env = { ...process.env, ONTOLOGY_LITE_USER_DATA: UD, ONTOLOGY_LITE_KEYCHAIN_NAME: KC, ONTOLOGICAL_STUDIO_LANG: 'ko' }
  delete env.ELECTRON_RUN_AS_NODE
  const t0 = Date.now()
  const app = dev ? await electron.launch({ args: [ROOT], cwd: ROOT, env }) : await electron.launch({ executablePath: APP, env })
  try {
    const shell = await app.firstWindow()
    while (!shell.url().includes('/lite-shell/') && Date.now() - t0 < 300000) await shell.waitForTimeout(250)
    const status = await shell.evaluate(() => fetch('/app/status').then((r) => r.json()))
    const web = `http://127.0.0.1:${status.ports.web}`
    const mcp = mcpClient(`http://127.0.0.1:${status.ports.mcp}/mcp`)
    await mcp.init()
    const ask = (question, mentions, extra = {}) => mcp.call('ontology_check_answerable', { question, mentions, schema_name: SCHEMA, ...extra })

    // ── glossary: synonyms and certification, published ──
    const schemas = await (await fetch(`${web}/api/schemas`)).json()
    const sample = (schemas.schemas || schemas).find((s) => s.name === SCHEMA)
    const gl = await (await fetch(`${web}/api/schemas/${sample.id}/glossary`)).json()
    const entries = gl.glossary || gl.entries || gl
    const supplier = entries.find((e) => e.kind === 'class' && /Supplier$/.test(e.key))
    check('glossary: Supplier has its synonyms and is certified', supplier && supplier.synonyms.includes('공급사') && supplier.certified, supplier)
    const syn = await ask('공급사별 발주 금액', ['공급사', '발주 금액'])
    const synMatch = (syn.mentions || []).find((m) => m.text === '공급사')
    check('synonym: 공급사 → Supplier, answerable', syn.status === 'answerable' && synMatch && synMatch.matches.some((x) => x.signal === 'synonym' && x.class === 'Supplier'),
      { status: syn.status, match: synMatch && synMatch.matches[0] })

    // ── certification enforced on request ──
    const plain = await ask('안전재고가 가장 많은 품목은?', ['안전재고', '품목'])
    const strict = await ask('안전재고가 가장 많은 품목은?', ['안전재고', '품목'], { certified_only: true })
    check('certified_only: an uncertified property is not used', plain.status === 'answerable' && strict.status !== 'answerable',
      { default: plain.status, certified_only: strict.status, uncertified: strict.uncertified })

    // ── literal probes ──
    const exact = await ask('우선순위가 NORMAL 인 선적', ['우선순위', 'NORMAL', '선적'])
    const lit = (exact.literals || []).find((l) => l.text === 'NORMAL')
    check('literal: NORMAL is a stored Shipment.priority value', exact.status === 'answerable' && lit && lit.status === 'exact', lit)
    // The sample's shipments are all NORMAL; URGENT is one of the values the model lists ("NORMAL/HIGH/URGENT").
    const doc = await ask('우선순위가 URGENT 인 선적', ['우선순위', 'URGENT', '선적'])
    const docLit = (doc.literals || []).find((l) => l.text === 'URGENT')
    check('literal: URGENT is documented though no row has it yet', doc.status === 'answerable' && docLit && docLit.status === 'documented', docLit)
    const typo = await ask('우선순위가 URGNET 인 선적', ['우선순위', 'URGNET', '선적'])
    const near = (typo.literals || []).find((l) => l.text === 'URGNET')
    check('literal: URGNET → ask back, suggesting URGENT', typo.status === 'needs_clarification' && near && (near.suggestions || []).includes('URGENT'), near)

    // ── verified Cypher behavior ──
    const golden = await ask('3일 넘게 늦어진 입고 선적은 어떤 것이고, 어느 협력사의 어느 발주 건인가?', ['입고 선적', '협력사', '발주'])
    check('golden question routes to the certified behavior', golden.route === 'behavior' && golden.behavior && golden.behavior.name === 'late_inbound_shipments' && golden.behavior.certified,
      { route: golden.route, behavior: golden.behavior })
    const run = await mcp.call('ontology_run_behavior', { class_name: 'Shipment', behavior_name: 'late_inbound_shipments', params: { min_days: 3 }, schema_name: SCHEMA })
    const rows = run.rows || run.result || []
    check('behavior runs: late shipments with their orders and suppliers', rows.length >= 2 && rows.every((r) => r.delay_days > 3 && r.supplier && r.po), rows.slice(0, 3))
    result.behavior_rows = rows

    // ── Ossie YAML: export from the 파일 menu, then import NVIDIA's native file as a new schema ──
    const exported = path.join(OUT, 'sample.ossie.yaml')
    fs.rmSync(exported, { force: true })
    await app.evaluate(({ dialog }, [file, schema]) => {
      global.__dialogs = []
      dialog.showMessageBox = async (a, b) => {
        const o = b || a; global.__dialogs.push({ title: o.title, message: o.message, detail: o.detail, buttons: o.buttons })
        const i = (o.buttons || []).findIndex((t) => t === schema || t.endsWith(': ' + global.__target))
        return { response: i >= 0 ? i : 0 }
      }
      dialog.showSaveDialog = async () => ({ canceled: false, filePath: file })
      dialog.showOpenDialog = async () => ({ canceled: false, filePaths: [global.__open] })
    }, [exported, SCHEMA])
    const clickFile = (n) => app.evaluate(({ Menu }, i) => { const f = Menu.getApplicationMenu().items.find((m) => m.submenu && m.submenu.items.some((x) => /Ossie/.test(x.label))); f.submenu.items.filter((x) => /Ossie/.test(x.label))[i].click() }, n)
    await clickFile(0)
    const yaml = await waitFor(() => fs.existsSync(exported) && fs.readFileSync(exported, 'utf8'))
    check('export: an Ossie file with the sample datasets, relationships and our extension',
      yaml && /^version: "?0\.2\.0\.dev0"?/m.test(yaml) && /^- name: supplier\n {2}source: erp\.erp\.supplier$/m.test(yaml) && /relationships:/.test(yaml) && /x-ontological/.test(yaml) && /공급사/.test(yaml),
      { bytes: yaml && yaml.length })
    const fixture = path.join(ROOT, 'resources', 'interchange', 'fixtures', 'retail.auto_ontology.yaml')
    await app.evaluate((_, f) => { global.__open = f; global.__target = '' }, fixture)
    const before = ((await (await fetch(`${web}/api/schemas`)).json()).schemas || []).length
    await clickFile(1)
    // The schema appears before its classes are all written — the report dialog marks the end of the import.
    await waitFor(() => app.evaluate(() => global.__dialogs.some((d) => /^(가져왔습니다|가져오지 못했습니다)$/.test(d.title))))
    const after = await waitFor(async () => {
      const list = (await (await fetch(`${web}/api/schemas`)).json()).schemas || []
      return list.length > before && list
    })
    const imported = after && after.find((s) => !schemas.schemas.some((o) => o.id === s.id))
    const detail = imported && await (await fetch(`${web}/api/schemas/${imported.id}`)).json()
    const dialogs = await app.evaluate(() => global.__dialogs)
    result.dialogs = dialogs.map((d) => d.title)
    check("import: NVIDIA's native YAML becomes a new schema with classes", imported && detail && ['Customer', 'SalesOrder'].every((c) => (detail.classes || []).some((x) => x.class_name === c)),
      { schema: imported && imported.name, classes: detail && (detail.classes || []).map((c) => c.class_name) })
  } finally {
    await app.close()
    if (process.platform === 'darwin') { try { execFileSync('security', ['delete-generic-password', '-s', `${KC} Safe Storage`], { stdio: 'ignore' }) } catch {} }
  }
  result.totalMs = Date.now() - t0
}

main()
  .then(() => { result.ok = true })
  .catch((e) => { result.ok = false; result.error = String(e && e.stack || e); console.error(e) })
  .finally(() => {
    fs.writeFileSync(path.join(OUT, 'parity-result.json'), JSON.stringify(result, null, 2))
    console.log(result.ok ? `S6 passed (${result.checks.length} checks)` : 'S6 FAILED')
    process.exit(result.ok ? 0 : 1)
  })
