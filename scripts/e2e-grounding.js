// Scenarios S2 (relationship suggestions) and S3 (answerability check) — docs/benchmark/plan.md —
// against the real app.
//   ONTOLOGY_LITE_USER_DATA=<new folder> node scripts/e2e-grounding.js [--dev] [--keep]
// S2: the sample's three datasources (erp · wms · crm, no keys declared across them) measured by the
//     engine and judged by resources/relinfer, for a new graph `scm`; the suggestions are created and a
//     three-hop Cypher over them answers.
// S3: Studio MCP's ontology_check_answerable on the published sample ontology — a question it cannot
//     answer, the golden question, a question about a constant, and an unpublished schema.
// Results: docs/benchmark/e2e/grounding-result.json. --keep leaves the app running (for recording).
'use strict'
const path = require('path')
const fs = require('fs')
const { execFileSync } = require('child_process')
const { _electron: electron } = require('playwright-core')
const neo4j = require('neo4j-driver')

const ROOT = path.resolve(__dirname, '..')
const OUT = path.join(ROOT, 'docs', 'benchmark', 'e2e')
const dev = process.argv.includes('--dev')
const UD = process.env.ONTOLOGY_LITE_USER_DATA
if (!UD) throw new Error('ONTOLOGY_LITE_USER_DATA must point at a data folder')
const KC = process.env.ONTOLOGY_LITE_KEYCHAIN_NAME || `Ontological Studio Test ${path.basename(UD)}`
const APP = path.join(ROOT, 'dist', process.arch === 'arm64' ? 'mac-arm64' : 'mac', 'Ontological Studio.app', 'Contents', 'MacOS', 'Ontological Studio')
const result = { mode: dev ? 'dev' : 'packaged', checks: [], suggestions: null, answerability: {} }
const check = (name, ok, detail) => {
  result.checks.push({ name, ok: !!ok, detail })
  console.log(`${ok ? '✔' : '✘'} ${name}${detail !== undefined ? ' — ' + JSON.stringify(detail).slice(0, 400) : ''}`)
  if (!ok) throw new Error(`check failed: ${name}`)
}
const key = (r) => `${r.child_table}.${r.child_column}>${r.parent_table}.${r.parent_column}`

/** Streamable HTTP MCP, the least of it: initialize, then one tools/call. */
async function mcpCall(url, name, args) {
  let session = null
  const post = async (body) => {
    const r = await fetch(url, {
      method: 'POST', body: JSON.stringify(body),
      headers: { 'content-type': 'application/json', accept: 'application/json, text/event-stream', ...(session ? { 'mcp-session-id': session } : {}) },
    })
    session = r.headers.get('mcp-session-id') || session
    const text = await r.text()
    if (!body.id) return null
    const data = (r.headers.get('content-type') || '').includes('text/event-stream')
      ? text.split('\n').filter((l) => l.startsWith('data:')).map((l) => JSON.parse(l.slice(5))).find((m) => m.id === body.id)
      : JSON.parse(text)
    if (data.error) throw new Error(JSON.stringify(data.error))
    return data.result
  }
  await post({ jsonrpc: '2.0', id: 1, method: 'initialize', params: { protocolVersion: '2025-03-26', capabilities: {}, clientInfo: { name: 'e2e', version: '1' } } })
  await post({ jsonrpc: '2.0', method: 'notifications/initialized' })
  const res = await post({ jsonrpc: '2.0', id: 2, method: 'tools/call', params: { name, arguments: args } })
  const t = (res.content || []).find((c) => c.type === 'text')
  return res.structuredContent || (t ? JSON.parse(t.text) : res)
}

async function main() {
  fs.mkdirSync(OUT, { recursive: true })
  const env = { ...process.env, ONTOLOGY_LITE_USER_DATA: UD, ONTOLOGY_LITE_KEYCHAIN_NAME: KC, ONTOLOGICAL_STUDIO_LANG: 'ko' }
  delete env.ELECTRON_RUN_AS_NODE
  const t0 = Date.now()
  const app = dev ? await electron.launch({ args: [ROOT], cwd: ROOT, env }) : await electron.launch({ executablePath: APP, env })
  const shell = await app.firstWindow()
  while (!shell.url().includes('/lite-shell/') && Date.now() - t0 < 300000) await shell.waitForTimeout(250)
  const status = await shell.evaluate(() => fetch('/app/status').then((r) => r.json()))
  result.bootMs = Date.now() - t0
  const web = `http://127.0.0.1:${status.ports.web}`
  const b64 = JSON.parse(fs.readFileSync(path.join(UD, 'credentials.json'), 'utf8')).items['app/secrets']
  const sec = JSON.parse(await app.evaluate(({ safeStorage }, b) => safeStorage.decryptString(Buffer.from(b, 'base64')), b64))
  const driver = neo4j.driver(`bolt://127.0.0.1:${status.ports.bolt}`, neo4j.auth.basic('og', sec.pgPassword))
  const cypher = async (q, params = {}, db = 'ontology') => {
    const s = driver.session({ database: db })
    try { return (await s.run(q, params)).records.map((r) => r.toObject()) } finally { await s.close() }
  }
  const api = async (method, p, body) => {
    const r = await fetch(web + '/fabric-bridge/fabric' + p, { method, headers: { 'content-type': 'application/json' }, body: body ? JSON.stringify(body) : undefined })
    const j = await r.json().catch(() => ({}))
    if (!r.ok) throw Object.assign(new Error(j.error || `HTTP ${r.status}`), { body: j })
    return j
  }
  try {
    // ── S2 ──
    await cypher('CREATE GRAPH scm').catch(() => {})
    const s = await api('POST', '/relationships/suggest', { datasources: ['erp', 'wms', 'crm'], graph: 'scm' })
    result.suggestions = { relationships: s.relationships.map((r) => ({ ...r, key: key(r) })), unverified: (s.unverified || []).map(key), rejected: s.rejected.length, junctions: s.junctions, checks: s.checks, elapsed_ms: s.elapsed_ms }
    const got = new Set(s.relationships.map(key))
    console.log('suggested:\n  ' + s.relationships.map((r) => `${key(r)}  ${Math.round(r.confidence * 100)}%  ${r.evidence.name_rule} ${r.evidence.matched}/${r.evidence.sampled}`).join('\n  '))
    const declared = ['erp.purchase_order.supplier_id>erp.supplier.supplier_id', 'erp.po_line.po_id>erp.purchase_order.po_id',
      'erp.po_line.item_id>erp.item.item_id', 'crm.sales_order.cust_no>crm.customer.cust_no', 'crm.claim.so_no>crm.sales_order.so_no']
    check('S2 same-name references found', declared.every((k) => got.has(k)), declared.filter((k) => !got.has(k)))
    const across = ['wms.shipment.ref_po_no>erp.purchase_order.po_id', 'wms.shipment.vendor_code>erp.supplier.supplier_id']
    check('S2 references across datasources, under other names', across.every((k) => got.has(k)), across.filter((k) => !got.has(k)))
    const traps = s.relationships.filter((r) => /status|severity|qty|country|_date|^eta$|priority/.test(r.child_column))
    check('S2 no status, quantity or date column suggested', traps.length === 0, traps.map(key))
    check('S2 every suggestion has a unique parent and ≥80% of child values in it',
      s.relationships.every((r) => r.evidence.parent_unique && r.evidence.ratio >= 0.8), s.relationships.filter((r) => !(r.evidence.parent_unique && r.evidence.ratio >= 0.8)).map(key))
    // key_candidates may be empty now (no declared key and nothing unique in the sample): such a table
    // cannot get a virtual node of its own, so a relationship that needs one is left out, as the tab does
    check('S2 every table entry lists its key candidates (possibly none)',
      Object.values(s.tables || {}).every((t) => Array.isArray(t && t.key_candidates)),
      Object.entries(s.tables || {}).filter(([, t]) => !Array.isArray(t && t.key_candidates)).map(([n]) => n))
    // create the suggested ones in scm, the way the tab does: nodes for both ends, then the relationship
    const nodes = {}
    const pascal = (t) => t.split('.').pop().split(/_+/).map((w) => w[0].toUpperCase() + w.slice(1)).join('')
    const keyOf = (t, k) => k || ((s.tables || {})[t]?.key_candidates || [])[0] || null
    const noKey = []
    for (const r of s.relationships) {
      const ends = [[r.child_table, null], [r.parent_table, r.parent_column]]
      const missing = ends.filter(([t, k]) => !nodes[t] && !keyOf(t, k)).map(([t]) => t)
      if (missing.length) { noKey.push({ relationship: key(r), tables: missing }); continue }
      for (const [t, k] of ends) {
        if (nodes[t]) continue
        await api('POST', '/virtual-nodes', { label: pascal(t), source: t, key: keyOf(t, k), graph: 'scm' })
        nodes[t] = pascal(t)
      }
      await api('POST', '/virtual-relationships', { name: r.suggested_name, graph: 'scm', from: { node: nodes[r.child_table], property: r.child_column }, to: { node: nodes[r.parent_table], property: r.parent_column } })
    }
    result.suggestions.no_key = noKey
    if (noKey.length) console.log('left out (a table with no key candidate):\n  ' + noKey.map((x) => `${x.relationship}  [${x.tables.join(', ')}]`).join('\n  '))
    const needed = [...declared, ...across].filter((k) => noKey.some((x) => x.relationship === k))
    check('S2 the expected relationships could be created (both ends have a key)', needed.length === 0, needed)
    const rels = await cypher('SHOW VIRTUAL RELATIONSHIPS IN scm', {}, 'scm')
    const hop = await cypher(`MATCH (sh:Shipment)-[:REF_PO]->(po:PurchaseOrder)-[:SUPPLIER]->(s:Supplier) WHERE sh.delay_days > 3 RETURN sh.shipment_no AS shipment, po.po_id AS po, s.name AS supplier ORDER BY shipment`, {}, 'scm')
    result.suggestions.created = rels.map((r) => `${r.relationship} ${r.from} → ${r.to}`)
    check('S2 three hops over suggested relationships, across two databases', hop.length > 0, hop)

    // ── S3 ──
    const mcp = `http://127.0.0.1:${status.ports.mcp}/mcp`
    const ask = async (question, mentions = [], schema_name = '') => mcpCall(mcp, 'ontology_check_answerable', { question, mentions, schema_name })
    const ad = await ask('지난 분기 광고비는?', ['광고비'])
    result.answerability.advertising = ad
    check('S3 no advertising data: not_yet_answerable, with the uncovered term', ad.status === 'not_yet_answerable' && JSON.stringify(ad.uncovered).includes('광고'), { status: ad.status, uncovered: ad.uncovered })
    const gq = await ask('3일 넘게 늦어진 입고 선적은 어느 협력사 건이야?', ['입고 선적', '협력사'])
    result.answerability.golden = gq
    check('S3 the golden question: answerable, through the golden behavior or the graph path', gq.status === 'answerable', { status: gq.status, route: gq.route, golden: gq.golden_match, path: gq.path })
    const pc = await ask('S-KR-01 협력사의 미결 발주는?', ['S-KR-01', '협력사', '발주'])
    result.answerability.constant = pc
    check('S3 a constant is looked up among instances', pc.status !== 'not_yet_answerable', { status: pc.status, mentions: pc.mentions && pc.mentions.map((m) => [m.text, m.covered, m.instance]) })
    const np = await ask('지연된 선적은?', ['선적'], 'no-such-schema')
    result.answerability.unpublished = np
    check('S3 an unpublished schema says so', np.status === 'not_published', { status: np.status, reason: np.reason })
    result.answerability.elapsed = [ad, gq, pc, np].map((x) => x.elapsed_ms)
  } finally {
    await driver.close().catch(() => {})
    if (!process.argv.includes('--keep')) await app.close()
    else console.log(`app left running: ${web}`)
  }
  result.totalMs = Date.now() - t0
}

main()
  .then(() => { result.ok = true })
  .catch((e) => { result.ok = false; result.error = String(e && e.stack || e); console.error(e) })
  .finally(() => {
    fs.writeFileSync(path.join(OUT, 'grounding-result.json'), JSON.stringify(result, null, 2))
    if (!process.argv.includes('--keep') && process.platform === 'darwin') {
      try { execFileSync('security', ['delete-generic-password', '-s', `${KC} Safe Storage`], { stdio: 'ignore' }) } catch {}
    }
    console.log(result.ok ? `S2+S3 passed (${result.checks.length} checks)` : 'S2+S3 FAILED')
    if (!process.argv.includes('--keep')) process.exit(result.ok ? 0 : 1)
  })
