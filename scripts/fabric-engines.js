// Data fabric against outside databases: MySQL, Oracle, SQL Server (test servers from
// scripts/test-fabric-engines.sh), optionally public servers on the internet.
//   node scripts/fabric-engines.js <passwords.env> [--internet] [--packaged]   (ONTOLOGY_LITE_USER_DATA = data folder)
// Everything goes the way the 「데이터소스」 tab goes: the shell's fabric bridge → one fabric statement over
// Bolt → Ontological → mysql_fdw / oracle_fdw / tds_fdw. Writes docs/fabric-engines-result.json.
'use strict'
const path = require('path')
const fs = require('fs')
const { _electron: electron } = require('playwright-core')
const neo4j = require('neo4j-driver')

const ROOT = path.resolve(__dirname, '..')
const PW = Object.fromEntries(fs.readFileSync(process.argv[2], 'utf8').trim().split('\n').map((l) => l.split('=')))
const internet = process.argv.includes('--internet')
const sleep = (ms) => new Promise((r) => setTimeout(r, ms))

const SOURCES = [
  { name: 'mes', engine: 'mysql', host: '127.0.0.1', port: 33061, database: 'mes', user: 'fabric', password: PW.MYSQL_PW, table: 'work_order', node: 'WorkOrder', key: 'wo_no' },
  { name: 'qms', engine: 'oracle', host: '127.0.0.1', port: 15210, service: 'FREEPDB1', schema: 'QMS', user: 'qms', password: PW.ORA_PW, table: 'inspection', node: 'Inspection', key: 'insp_id' },
  { name: 'fin', engine: 'sqlserver', host: '127.0.0.1', port: 14330, database: 'finance', schema: 'dbo', user: 'fabric', password: PW.MSSQL_PW, table: 'invoice', node: 'Invoice', key: 'invoice_no' },
  ...(internet ? [
    // public read-only servers (EBI): MySQL with a self-signed certificate and ENUM columns,
    // PostgreSQL whose reader may not see pg_collation
    { name: 'rfam', engine: 'mysql', host: 'mysql-rfam-public.ebi.ac.uk', port: 4497, database: 'Rfam', user: 'rfamro', password: '', table: 'family', node: 'RfamFamily', key: 'rfam_acc', props: ['rfam_acc', 'rfam_id', 'description'] },
    { name: 'rnac', engine: 'postgres', host: 'hh-pgsql-public.ebi.ac.uk', port: 5432, database: 'pfmegrnargs', schema: 'rnacen', user: 'reader', password: 'NWDMCE5xdipIjRrp', table: 'rnc_database', node: 'RnacDatabase', key: 'id', props: ['id', 'display_name'] },
  ] : []),
]
// across databases, in graph `sample`: each outside table points at the sample ERP (PostgreSQL)
const RELS = [
  ['USES_ITEM', 'WorkOrder', 'item_id', 'Item', 'item_id'],
  ['INSPECTED_SUPPLIER', 'Inspection', 'supplier_id', 'Supplier', 'supplier_id'],
  ['BILLS', 'Invoice', 'po_id', 'PurchaseOrder', 'po_id'],
]
const QUERIES = [
  ['Oracle 검사 FAIL → ERP 협력사 → ERP 발주 → SQL Server 송장',
    "MATCH (i:Inspection)-[:INSPECTED_SUPPLIER]->(s:Supplier)<-[:ORDERED_FROM]-(po:PurchaseOrder)<-[:BILLS]-(inv:Invoice) WHERE i.result = 'FAIL' RETURN i.insp_id AS insp, i.note AS note, s.name AS supplier, po.po_id AS po, inv.invoice_no AS invoice, inv.status AS paid, inv.note AS inv_note",
    (rows) => rows.length === 1 && rows[0].note === '납땜 불량' && rows[0].invoice === 'INV-001' && rows[0].inv_note === '선적 지연 확인 후 지급'],
  ['MySQL 부품 대기 작업지시 → ERP 품목',
    "MATCH (w:WorkOrder)-[:USES_ITEM]->(it:Item) WHERE w.status = 'WAITING_PART' RETURN w.wo_no AS wo, w.note AS note, it.name AS item ORDER BY wo",
    (rows) => rows.length === 2 && rows[1].note === 'PCB 납땜 불량 로트 격리'],
]

async function main() {
  const env = { ...process.env }; delete env.ELECTRON_RUN_AS_NODE
  // --packaged: the built app in dist/ (its relocated runtime/pg — the connectors' library paths)
  const app = process.argv.includes('--packaged')
    ? await electron.launch({ executablePath: path.join(ROOT, 'dist', process.arch === 'arm64' ? 'mac-arm64' : 'mac', 'Ontological Studio.app', 'Contents', 'MacOS', 'Ontological Studio'), env })
    : await electron.launch({ args: [ROOT], cwd: ROOT, env })
  const result = { sources: {}, queries: {} }
  let ok = true
  try {
    const shell = await app.firstWindow()
    while (!shell.url().includes('/lite-shell/')) await sleep(200)
    const B = (m, u, b) => shell.evaluate(async ([m, u, b]) => {
      const r = await fetch('/fabric-bridge/fabric' + u, { method: m, headers: { 'content-type': 'application/json' }, body: b ? JSON.stringify(b) : undefined })
      return { status: r.status, body: await r.json().catch(() => null) }
    }, [m, u, b])
    // start clean: what an earlier run left
    for (const [name] of RELS) await B('DELETE', `/virtual-relationships/${name}?graph=sample`)
    for (const s of SOURCES) await B('DELETE', `/virtual-nodes/${s.node}?graph=sample`)
    for (const s of SOURCES) await B('DELETE', `/datasources/${s.name}`)

    for (const s of SOURCES) {
      const { table, node, key, props, ...body } = s
      const t0 = Date.now()
      const c = await B('POST', '/datasources', body)
      const r = { engine: s.engine, host: s.host, create_ms: Date.now() - t0, create: c.status === 200 ? c.body.result : c.body && c.body.error }
      if (c.status === 200) {
        const cols = await B('GET', `/datasources/${s.name}/tables/${table}/columns`)
        r.columns = ((cols.body && (cols.body.columns || cols.body)) || []).map((x) => `${x.name} ${x.type}`)
        const v = await B('POST', '/virtual-nodes', { label: node, source: `${s.name}.${table}`, key, graph: 'sample', ...(props ? { properties: props } : {}) })
        r.virtual_node = v.status === 200 ? v.body.result : v.body && v.body.error
        const p = await B('GET', `/datasources/${s.name}/tables/${table}/preview?limit=3`)
        r.preview = (p.body && p.body.rows) || []
        r.ok = v.status === 200 && r.preview.length > 0
      } else r.ok = false
      ok = ok && r.ok
      result.sources[s.name] = r
      console.log(`${r.ok ? '✓' : '✗'} ${s.engine.padEnd(9)} ${s.name.padEnd(5)} ${r.create_ms}ms  ${r.create}  · ${r.preview ? r.preview.length : 0} rows`)
    }
    for (const [name, a, ap, b, bp] of RELS) {
      if (!SOURCES.some((s) => s.node === a)) continue
      const v = await B('POST', '/virtual-relationships', { name, from: { node: a, property: ap }, to: { node: b, property: bp }, graph: 'sample' })
      if (v.status !== 200) { ok = false; console.log(`✗ relationship ${name}: ${v.body && v.body.error}`) }
    }
    const status = await shell.evaluate(() => fetch('/app/status').then((r) => r.json()))
    const sec = JSON.parse(fs.readFileSync(path.join(status.userData, 'secrets.json'), 'utf8'))
    const d = neo4j.driver(`bolt://127.0.0.1:${status.ports.bolt}`, neo4j.auth.basic('og', sec.pgPassword))
    const ses = d.session({ database: 'sample' })
    for (const [label, cypher, expect] of QUERIES) {
      const t0 = Date.now()
      let rows = [], error = null
      try { rows = (await ses.run(cypher)).records.map((x) => x.toObject()) } catch (e) { error = e.message }
      const pass = !error && expect(rows)
      ok = ok && pass
      result.queries[label] = { ms: Date.now() - t0, rows, error, pass }
      console.log(`${pass ? '✓' : '✗'} ${label} (${Date.now() - t0}ms)`)
      for (const r of rows) console.log('    ', JSON.stringify(r))
      if (error) console.log('    ', error)
    }
    await ses.close(); await d.close()
  } finally {
    await app.close()
    result.ok = ok
    fs.writeFileSync(path.join(ROOT, 'docs', 'fabric-engines-result.json'), JSON.stringify(result, null, 2))
  }
  if (!ok) process.exit(1)
}

main().catch((e) => { console.error(e); process.exit(1) })
