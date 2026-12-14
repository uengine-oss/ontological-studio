// End-to-end check against the real Electron window (Playwright _electron).
//   node scripts/e2e.js            -> packaged app in dist/mac-arm64 (Intel: dist/mac)
//   node scripts/e2e.js --dev      -> electron . (sources)
// Saves screenshots + e2e-result.json in docs/.
//
// The window is a shell (tab strip + home); Studio and the Ontological portal open as
// tabs (WebContentsViews), each its own Playwright page. Screenshots are composed in
// the shell page: its strip on top, the active tab below — what the window shows.
'use strict'
const path = require('path')
const fs = require('fs')
const { _electron: electron } = require('playwright-core')
const neo4j = require('neo4j-driver')

const ROOT = path.resolve(__dirname, '..')
const DOCS = path.join(ROOT, 'docs')
const dev = process.argv.includes('--dev')
const APP = process.platform === 'win32'
  ? path.join(ROOT, 'dist', 'win-unpacked', 'Ontological Studio.exe')
  : path.join(ROOT, 'dist', process.arch === 'arm64' ? 'mac-arm64' : 'mac', 'Ontological Studio.app', 'Contents', 'MacOS', 'Ontological Studio')

const QUERY = `MATCH (sh:Shipment)-[:SHIPS]->(po:PurchaseOrder)-[:ORDERED_FROM]->(s:Supplier)
WHERE sh.delay_days > 0
RETURN sh.shipment_no AS shipment, sh.ship_status AS status, sh.delay_days AS delay, po.po_id AS po, s.name AS supplier
ORDER BY delay DESC`

async function snap(shell, tab, name) {
  const top = (await shell.screenshot()).toString('base64')
  const body = tab ? (await tab.screenshot()).toString('base64') : null
  const png = await shell.evaluate(async ([top, body]) => {
    const load = (b) => new Promise((resolve) => { const i = new Image(); i.onload = () => resolve(i); i.src = `data:image/png;base64,${b}` })
    const a = await load(top)
    const c = document.createElement('canvas'); c.width = a.width; c.height = a.height
    const g = c.getContext('2d'); g.drawImage(a, 0, 0)
    if (body) g.drawImage(await load(body), 0, Math.round(38 * a.width / window.innerWidth))
    return c.toDataURL('image/png').split(',')[1]
  }, [top, body])
  fs.writeFileSync(path.join(DOCS, name), Buffer.from(png, 'base64'))
}

async function main() {
  const env = { ...process.env }; delete env.ELECTRON_RUN_AS_NODE
  env.ONTOLOGICAL_STUDIO_LANG = env.ONTOLOGICAL_STUDIO_LANG || 'ko' // the checks below read Korean labels
  if (process.env.ONTOLOGY_LITE_USER_DATA) env.ONTOLOGY_LITE_USER_DATA = process.env.ONTOLOGY_LITE_USER_DATA
  // a keychain entry of the test's own, never the installed app's (src/main/credentials.js); removed at the end
  env.ONTOLOGY_LITE_KEYCHAIN_NAME = env.ONTOLOGY_LITE_KEYCHAIN_NAME || 'Ontological Studio Test e2e'
  const t0 = Date.now()
  const app = dev
    ? await electron.launch({ args: [ROOT], cwd: ROOT, env })
    : await electron.launch({ executablePath: APP, env })
  const result = { mode: dev ? 'dev' : 'packaged', checks: {} }
  try {
    const shell = await app.firstWindow()
    // boot screen (file://) -> shell (http://127.0.0.1:<port>/lite-shell/)
    const deadline = Date.now() + 240000
    while (!shell.url().includes('/lite-shell/') && Date.now() < deadline) await shell.waitForTimeout(200)
    if (!shell.url().includes('/lite-shell/')) throw new Error('UI did not load: ' + shell.url())
    await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows()[0].setContentSize(1440, 900))
    await shell.waitForLoadState('networkidle')
    result.uiReadyMs = Date.now() - t0
    const status = await shell.evaluate(() => fetch('/app/status').then((r) => r.json()))
    result.status = status
    await shell.locator('#rows tr').first().waitFor({ timeout: 15000 })
    await shell.waitForTimeout(800)
    result.checks.homeRows = await shell.locator('#rows tr').count()
    await snap(shell, null, '00-home.png')

    // Studio backend -> Bolt -> Ontological; Studio catalog -> fabric bridge -> Bolt -> fabric
    result.checks.neo4jStatus = await shell.evaluate(() => fetch('/api/neo4j/status').then((r) => r.json()))
    result.checks.datasources = await shell.evaluate(() => fetch('/api/datasources').then((r) => r.json()))
    result.checks.sample = await shell.evaluate(() => fetch('/api/datasources/wms/tables/shipment/sample?limit=3').then((r) => r.json()))

    // home card -> a new tab; returns that tab's page
    const known = new Set()
    const openCard = async (title, urlPart) => {
      for (const p of app.windows()) known.add(p)
      await shell.locator('.tab.home').click()
      await shell.locator('.card').filter({ has: shell.locator('.card-title', { hasText: title }) }).first().click()
      for (let i = 0; i < 150; i++) {
        const p = app.windows().find((x) => !known.has(x) && x.url().includes(urlPart))
        if (p) { await p.waitForLoadState('networkidle'); await p.waitForTimeout(1200); return p }
        await shell.waitForTimeout(200)
      }
      throw new Error(`no tab for ${title}`)
    }

    // 온톨로지 구축 › 소스: fabric data sources listed by Studio — pick erp
    const build = await openCard('온톨로지 구축', 'view=build')
    await snap(shell, build, '01-studio-home.png')
    await build.locator('.datasource-chip', { hasText: 'erp' }).first().click()
    await build.locator('.datasource-schema-chip').first().waitFor({ timeout: 15000 }).catch(() => {})
    await build.locator('.datasource-schema-chip').first().click().catch(() => {})
    await build.waitForTimeout(2000)
    await snap(shell, build, '02-studio-datasource-erp.png')

    // 데이터소스 탭 — Ontological 데이터 패브릭을 직접 다룬다 (SHOW COLUMNS · 가상 노드 · 관계)
    const ds = await openCard('데이터소스', 'view=datasources')
    await ds.locator('.fds-ds', { hasText: 'erp' }).first().click()
    await ds.locator('.fds-table', { hasText: 'purchase_order' }).first().click()
    await ds.locator('.fds-rows').waitFor({ timeout: 15000 })
    result.checks.columns = await ds.evaluate(() => fetch('/fabric-bridge/fabric/datasources/erp/tables/purchase_order/columns').then((r) => r.json()))
    await ds.waitForTimeout(500)
    await snap(shell, ds, '04-datasource-tab.png')
    // expose an unmapped table through the form, read it, then put things back as they were
    await ds.locator('.fds-table', { hasText: 'po_line' }).first().click()
    await ds.getByRole('button', { name: '가상 노드 만들기' }).waitFor({ timeout: 15000 })
    await ds.waitForTimeout(500)
    await ds.getByRole('button', { name: '가상 노드 만들기' }).click()
    await ds.locator('.fds-rows').waitFor({ timeout: 15000 })
    result.checks.virtualNodeRows = await ds.locator('.fds-rows tbody tr').count()
    await ds.locator('.fds-ds', { hasText: 'sample' }).first().click()
    await ds.waitForTimeout(800)
    await snap(shell, ds, '05-virtual-graph.png')
    const drop = await ds.evaluate(() => fetch('/fabric-bridge/fabric/virtual-nodes/PoLine?graph=sample', { method: 'DELETE' }).then((r) => r.json()))
    result.checks.virtualNodeDropped = drop.result
    // 액션 레이어: kinetic-action · 예제 시스템 3개 · 예제 온톨로지 「공급망 운영 (예제)」
    result.checks.kinetic = await ds.evaluate(() => fetch('/api/act/health').then((r) => r.json()))
    result.checks.systems = await ds.evaluate(() => fetch('/api/act/systems').then((r) => r.json()).then((l) => l.map((s) => s.name)))
    result.checks.sampleSchema = await ds.evaluate(() => fetch('/api/schemas').then((r) => r.json()).then((j) => (j.schemas || []).some((s) => s.name === '공급망 운영 (예제)')))
    // code apps (codeapps.js): the read-only query endpoint the generated apps use, and its runtime
    result.checks.codeapps = await ds.evaluate(async () => {
      const q = (cypher) => fetch('/codeapps/api/query', { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ cypher }) })
      const read = await (await q('MATCH (s:Supplier) RETURN count(s) AS n')).json()
      const write = await q("MATCH (s:Supplier) SET s.name = 'x' RETURN s")
      const sdk = await fetch('/apps/_runtime/og.js')
      return { suppliers: read.rows && read.rows[0] ? read.rows[0].n : null, writeStatus: write.status, sdk: sdk.status }
    })
    {
      // a plan only (nothing runs): kinetic-action selects the targets in the Ontological graph
      const kinetic = require(path.join(ROOT, 'src', 'main', 'kinetic.js'))
      const sec = await appSecrets(app, status.userData || defaultUserData())
      const r = await fetch(`http://127.0.0.1:${status.ports.kinetic}/api/kinetic/plans`, { method: 'POST',
        headers: { authorization: `Bearer ${kinetic.token(sec, 'lite-e2e', ['scm_operator'])}`, 'content-type': 'application/json' },
        body: JSON.stringify({ class: 'Shipment', action: 'expediteShipment', where: [{ prop: 'delay_days', op: '>', value: 3 }], params: { reason: 'e2e' } }) })
      const plan = await r.json()
      result.checks.plan = { status: plan.status, allowed: (plan.allowed || []).map((t) => t.key) }
    }

    // Ontological Portal as its own tab, next to Studio — fabric query typed into the console
    const portal = await openCard('Ontological Portal', `:${status.ports.portal}/`)
    await portal.locator('#editor').waitFor({ timeout: 30000 })
    // the sample's virtual types live in their own graph
    await portal.locator('#graph-select').selectOption('sample')
    await portal.waitForTimeout(800)
    await portal.locator('#editor').fill(QUERY)
    await portal.locator('#run-btn').click()
    await portal.waitForTimeout(3000)
    await snap(shell, portal, '03-portal-fabric-query.png')
    result.checks.tabs = await shell.evaluate(() => window.liteShell.tabs.get())

    // Same question straight over Bolt with the Neo4j driver
    const sec = await appSecrets(app, status.userData || defaultUserData())
    const d = neo4j.driver(`bolt://127.0.0.1:${status.ports.bolt}`, neo4j.auth.basic('og', sec.pgPassword))
    const s = d.session({ database: 'sample' })
    const r = await s.run(QUERY)
    result.checks.bolt = r.records.map((x) => { const o = x.toObject(); for (const k in o) if (neo4j.isInt(o[k])) o[k] = o[k].toNumber(); return o })
    await s.close(); await d.close()
    const cols = result.checks.columns.columns || []
    result.ok = result.checks.neo4jStatus.status === 'connected' && ['erp', 'wms', 'crm'].every((n) => (result.checks.datasources.datasources || []).some((d) => d.name === n)) && result.checks.bolt.length === 4
      && result.checks.homeRows >= 3 && (result.checks.tabs.tabs || []).length === 3
      && cols.length === 5 && cols.find((c) => c.name === 'po_id')?.primary_key === true && cols.some((c) => /numeric/.test(c.type))
      && result.checks.virtualNodeRows > 0 && /dropped/.test(result.checks.virtualNodeDropped || '')
      && result.checks.kinetic.reachable === true && result.checks.systems.length >= 3 && result.checks.sampleSchema
      && result.checks.plan.status === 'awaiting_approval' && result.checks.plan.allowed.length === 2
      && result.checks.codeapps.suppliers > 0 && result.checks.codeapps.writeStatus === 403 && result.checks.codeapps.sdk === 200
  } finally {
    const tq = Date.now()
    await app.close()
    result.quitMs = Date.now() - tq
    fs.writeFileSync(path.join(DOCS, 'e2e-result.json'), JSON.stringify(result, null, 2))
    console.log(JSON.stringify({ ok: result.ok, uiReadyMs: result.uiReadyMs, quitMs: result.quitMs, bolt: result.checks.bolt && result.checks.bolt.length, homeRows: result.checks.homeRows, tabs: result.checks.tabs && result.checks.tabs.tabs.map((t) => t.title), virtualNodeRows: result.checks.virtualNodeRows, systems: result.checks.systems, plan: result.checks.plan, codeapps: result.checks.codeapps }, null, 2))
  }
}
// The app's own secrets (superuser, signing key): encrypted in credentials.json since the keychain
// keeper (src/main/credentials.js), decrypted in the app's main process; secrets.json only where
// the app runs without encryption.
async function appSecrets(app, userData) {
  const store = path.join(userData, 'credentials.json')
  const b64 = fs.existsSync(store) ? (JSON.parse(fs.readFileSync(store, 'utf8')).items || {})['app/secrets'] : undefined
  if (b64 === undefined) return JSON.parse(fs.readFileSync(path.join(userData, 'secrets.json'), 'utf8'))
  return JSON.parse(await app.evaluate(({ safeStorage }, b) => safeStorage.decryptString(Buffer.from(b, 'base64')), b64))
}
function defaultUserData() {
  return process.platform === 'win32' ? path.join(process.env.APPDATA, 'Ontological Studio') : path.join(process.env.HOME, 'Library', 'Application Support', 'Ontological Studio')
}
// the test's keychain entry goes with the test
const dropTestKeychain = () => {
  if (process.platform !== 'darwin') return
  try { require('child_process').execFileSync('security', ['delete-generic-password', '-s', `${process.env.ONTOLOGY_LITE_KEYCHAIN_NAME || 'Ontological Studio Test e2e'} Safe Storage`], { stdio: 'ignore' }) } catch {}
}
main().then(dropTestKeychain, (e) => { dropTestKeychain(); console.error(e); process.exit(1) })
