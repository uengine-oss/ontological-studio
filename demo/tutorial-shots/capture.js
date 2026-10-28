// Retakes the tutorial's screenshots (uengine.org/en/docs/ontological-studio, img/<name>.webp) in the
// app's English mode: a fresh data folder (seeded with the English sample set), the tutorial's steps in
// chapter order, each screenshot saved under its tutorial name. The demo-* images come from the demo
// recordings and are not taken here.
//   DEMO_USER_DATA=<new folder> SHOTS_OUT=<site>/en/docs/ontological-studio/img node capture.js
//   SHOTS_KO=<site>/docs/ontological-studio/img   the Korean originals — each output gets the same pixel size
//   SHOTS_CHAPTERS=datasource,virtual-graph       only these chapters (a rerun on the same data folder)
// Window: 1280×800 (tab strip 38 + the tab 1280×762) at the screen's scale (2× on a Retina Mac), scaled
// down to the Korean originals' size (1600×952 for a tab, 1600×1000 for home) as WebP quality 85 (Pillow).
// Studio tabs in the light theme, as in the Korean images (the portal is always dark).
// Steps that need the agent (natural-language query, ask, plan/execute/cancel, dashboard proposal, code
// app) wait for it — minutes. Raw PNGs and capture/report.json (the Korean left on each screen: page
// text, input values and placeholders, and what translate.js could not translate) go to capture/.
'use strict'
const path = require('path')
const fs = require('fs')
const { execFileSync } = require('child_process')
const ROOT = path.resolve(__dirname, '..', '..')
const { _electron: electron } = require(path.join(ROOT, 'node_modules', 'playwright-core'))
const neo4j = require(path.join(ROOT, 'node_modules', 'neo4j-driver'))

const HERE = __dirname
const CAP = path.join(HERE, 'capture')
const OUT = process.env.SHOTS_OUT || path.join(HERE, 'out')
const KO = process.env.SHOTS_KO || ''
const UD = process.env.DEMO_USER_DATA
if (!UD) throw new Error('DEMO_USER_DATA must point at a (new) data folder')
const ONLY = process.env.SHOTS_CHAPTERS ? new Set(process.env.SHOTS_CHAPTERS.split(',').map((s) => s.trim())) : null
fs.mkdirSync(UD, { recursive: true })
fs.mkdirSync(CAP, { recursive: true })
fs.mkdirSync(OUT, { recursive: true })

const W = 1280, H = 800
const SCHEMA = 'Supply Chain Operations (Sample)'
// what the tutorial types (src-en/*.md)
const Q_DELAYED = `MATCH (sh:Shipment)-[:SHIPS]->(po:PurchaseOrder)-[:ORDERED_FROM]->(s:Supplier)
WHERE sh.delay_days > 0
RETURN sh.shipment_no, sh.ship_status, sh.delay_days, po.po_id, s.name
ORDER BY sh.delay_days DESC`
const Q_GRAPH = `MATCH (sh:Shipment)-[r:SHIPS]->(po:PurchaseOrder)-[o:ORDERED_FROM]->(s:Supplier)
WHERE sh.delay_days > 3
RETURN sh, r, po, o, s`
const Q_SQL = `MATCH (po:PurchaseOrder)-[:ORDERED_FROM]->(s:Supplier)
WHERE po.status = 'OPEN'
RETURN s.name AS supplier, count(po) AS open_orders, sum(po.amount_usd) AS open_amount
ORDER BY open_amount DESC`
const Q_EXPLAIN = `EXPLAIN FABRIC
MATCH (sh:Shipment)-[:SHIPS]->(po:PurchaseOrder)-[:ORDERED_FROM]->(s:Supplier)
WHERE sh.delay_days > 3
RETURN sh.shipment_no, s.name`
const Q_NL = 'Which inbound shipments are more than 3 days late, and which supplier and purchase order are they for?'
const Q_OF_ITEM = 'CREATE VIRTUAL RELATIONSHIP OF_ITEM IN sample FROM PoLine(item_id) TO Item(item_id)'
const Q_TIME = 'MATCH (e:Employee) RETURN e.name, e.salary'
const Q_URGENT = `MATCH (sh:Shipment) WHERE sh.delay_days > 3
RETURN sh.shipment_no, sh.delay_days, sh.priority`
const ASK = Q_NL
const COMMAND = 'Expedite the inbound shipments that are more than 3 days late (reason: risk of production disruption)'
const EXECUTE = 'Execute it'
const CANCEL = 'Cancel what you just did'
const HR_SQL = `SELECT og_create_graph('hr');
SELECT og_create_type('hr', 'Employee', 'entity');
SELECT og_add_property('hr', 'Employee', 'name', 'string'),
       og_add_property('hr', 'Employee', 'salary', 'int');
SELECT og_enable_temporal('hr', 'Employee');
BEGIN;
SET LOCAL og.valid_from = '2021-01-01';
SELECT og_cypher('hr', $$CREATE (:Employee {name: 'Haneul Kim', salary: 4000})$$);
COMMIT;
BEGIN;
SET LOCAL og.valid_from = '2024-01-01';
SELECT og_cypher('hr', $$MATCH (e:Employee {name: 'Haneul Kim'}) SET e.salary = 4600$$);
COMMIT;
BEGIN;
SET LOCAL og.valid_from = '-infinity';
SELECT og_cypher('hr', $$MATCH (e:Employee {name: 'Haneul Kim'}) SET e.salary = 4700$$);
COMMIT;
`

const sleep = (ms) => new Promise((r) => setTimeout(r, ms)) // Node timer, not the page's
const t0 = Date.now()
const log = (...a) => console.log(`[${((Date.now() - t0) / 1000).toFixed(1).padStart(6)}]`, ...a)

// raw PNG → <OUT>/<name>.webp at the Korean original's size (or the default), quality 85
const PY = `
import sys, os
from PIL import Image
raw, out, ko, w, h = sys.argv[1], sys.argv[2], sys.argv[3], int(sys.argv[4]), int(sys.argv[5])
if ko and os.path.exists(ko):
    w, h = Image.open(ko).size
im = Image.open(raw).convert('RGB')
if im.size != (w, h):
    im = im.resize((w, h), Image.LANCZOS)
im.save(out, 'WEBP', quality=85, method=6)
print(f'{os.path.basename(out)} {w}x{h}')
`

async function main() {
  const env = { ...process.env, ONTOLOGY_LITE_USER_DATA: UD, ONTOLOGICAL_STUDIO_LANG: 'en' }
  delete env.ELECTRON_RUN_AS_NODE
  const app = await electron.launch({ args: [ROOT], cwd: ROOT, env })
  const shell = await app.firstWindow()
  const pages = {} // card title → { page, id }
  const report = fs.existsSync(path.join(CAP, 'report.json')) ? JSON.parse(fs.readFileSync(path.join(CAP, 'report.json'), 'utf8')) : {}
  let driver = null

  /** The Korean a screen still shows: text, input values, placeholders, titles — in every frame. */
  const korean = async (page) => {
    const found = new Set()
    for (const fr of page.frames()) {
      const r = await fr.evaluate(() => {
        const re = /[가-힣]/
        const out = []
        const body = document.body
        if (!body) return out
        for (const l of body.innerText.split('\n')) if (re.test(l)) out.push(l.trim())
        for (const el of document.querySelectorAll('input, textarea')) {
          if (re.test(el.value || '')) out.push(`[value] ${el.value}`)
          if (re.test(el.placeholder || '')) out.push(`[placeholder] ${el.placeholder}`)
        }
        for (const el of document.querySelectorAll('select option:checked')) if (re.test(el.textContent)) out.push(`[select] ${el.textContent.trim()}`)
        // contenteditable composers show data-placeholder through CSS while they are empty
        for (const el of document.querySelectorAll('[data-placeholder]')) if (re.test(el.dataset.placeholder) && !el.textContent.trim()) out.push(`[placeholder] ${el.dataset.placeholder}`)
        return out
      }).catch(() => [])
      r.forEach((l) => found.add(l.slice(0, 240)))
    }
    return [...found]
  }
  const snap = async (name, page) => {
    const raw = path.join(CAP, `${name}.png`)
    await (page || shell).screenshot({ path: raw })
    const left = await korean(page || shell)
    report[name] = { korean: left }
    const def = name === 'home' ? [1600, 1000] : [1600, 952]
    const res = execFileSync('python3', ['-c', PY, raw, path.join(OUT, `${name}.webp`), KO ? path.join(KO, `${name}.webp`) : '', String(def[0]), String(def[1])]).toString().trim()
    log(`  📷 ${res}${left.length ? `  ⚠ Korean: ${JSON.stringify(left).slice(0, 300)}` : ''}`)
    fs.writeFileSync(path.join(CAP, 'report.json'), JSON.stringify(report, null, 1))
  }
  const until = async (what, fn, maxMs = 30000, every = 400) => {
    const start = Date.now()
    while (Date.now() - start < maxMs) { if (await fn().catch(() => false)) return true; await sleep(every) }
    throw new Error(`timed out: ${what}`)
  }
  const expect = (what, ok) => { if (!ok) throw new Error(`check failed: ${what}`); log(`  ✓ ${what}`) }
  const activeId = () => shell.evaluate(async () => (await window.liteShell.tabs.get()).active)
  /** The card's tab — the one already open, or a new one; brought to the front. */
  const tab = async (title, urlPart) => {
    if (pages[title]) {
      await shell.evaluate((id) => window.liteShell.tabs.activate(id), pages[title].id)
      await sleep(1200)
      return pages[title].page
    }
    const before = new Set(app.windows())
    await shell.evaluate(() => window.liteShell.tabs.activate('home'))
    await sleep(500)
    await shell.locator('.card').filter({ has: shell.locator('.card-title', { hasText: title }) }).first().click()
    for (let i = 0; i < 150; i++) {
      const p = app.windows().find((x) => !before.has(x) && x.url().includes(urlPart))
      if (p) {
        await p.waitForLoadState('networkidle').catch(() => {})
        await sleep(1500)
        pages[title] = { page: p, id: await activeId() }
        return p
      }
      await sleep(200)
    }
    throw new Error(`no tab for ${title}`)
  }
  // ── agent conversations (Build / Ask & Act) ──
  const waitIdle = async (p, maxMs) => {
    const start = Date.now()
    await sleep(3000)
    while (Date.now() - start < maxMs) {
      if (!(await p.locator('.btn-stop').count())) break
      await sleep(1000)
    }
    await sleep(1500)
    return (Date.now() - start) / 1000
  }
  const send = async (p, text) => {
    await p.locator('textarea').last().fill(text)
    await sleep(400)
    await p.locator('.btn-send').click()
  }
  const lastReply = (p) => p.evaluate(() => [...document.querySelectorAll('.msg-assistant')].pop()?.innerText || '')
  const toBottom = (p) => p.evaluate(() => {
    for (const el of document.querySelectorAll('*')) if (el.scrollHeight > el.clientHeight + 4 && /auto|scroll/.test(getComputedStyle(el).overflowY) && el.querySelector('.msg-assistant')) el.scrollTop = el.scrollHeight
  })
  // ── the portal ──
  const portal = async () => tab('Ontological Portal', `:${status.ports.portal}/`)
  const useGraph = async (p, g) => {
    if (!(await p.locator(`#graph-select option[value="${g}"]`).count())) { await p.reload(); await p.locator('#editor').waitFor(); await sleep(1500) }
    if ((await p.locator('#graph-select').inputValue()) !== g) { await p.locator('#graph-select').selectOption(g); await sleep(1500) }
  }
  /** Runs one query in a clean stream; resolves when the card has its status line. */
  const runQuery = async (p, q, { nl = false } = {}) => {
    await p.locator('#editor').fill(':clear')
    await p.locator('#run-btn').click()
    await sleep(400)
    await p.locator('#editor').fill(q)
    await p.evaluate(() => document.querySelector('#editor').dispatchEvent(new Event('input')))
    await sleep(300)
    await p.locator('#run-btn').click()
    await until(`result of ${q.slice(0, 40)}`, () => p.evaluate(() => { const f = document.querySelector('#stream .frame'); return !!(f && f.querySelector('.status').textContent.trim()) }), nl ? 5 * 60000 : 60000, 300)
    await sleep(1200)
    await p.evaluate(() => { document.querySelector('#stream').scrollTop = 0; window.scrollTo(0, 0) })
    return p.evaluate(() => document.querySelector('#stream .frame .status').textContent.trim())
  }
  const fabric = async (graph, cypher) => {
    const s = driver.session({ database: graph })
    try { return (await s.run(cypher)).records.map((r) => r.toObject()) } finally { await s.close() }
  }
  const priorities = async () => Object.fromEntries((await fabric('sample', "MATCH (sh:Shipment) WHERE sh.shipment_no IN ['SHP-02','SHP-03'] RETURN sh.shipment_no AS no, sh.priority AS p")).map((r) => [r.no, r.p]))

  let status = null
  const chapters = [
    // ── 2 · A tour of the app ──
    ['tour', async () => {
      await snap('home')
    }],
    // ── 3 · What is an ontology? (also 12 · Step 1) ──
    ['ontology-basics', async () => {
      const b = await tab('Build Ontology', 'view=build')
      await b.locator('.btn-step-next').waitFor({ timeout: 30000 })
      await sleep(4000) // the schema graph settles
      await snap('build-source', b)
    }],
    // ── 5 · Connecting data sources ──
    ['datasource', async () => {
      const ds = await tab('Data Sources', 'view=datasources')
      await ds.locator('.fds-ds', { hasText: 'crm' }).first().click(); await sleep(800)
      await ds.locator('.fds-table', { hasText: 'claim' }).first().click()
      await ds.locator('.fds-rows').waitFor({ timeout: 15000 }); await sleep(1200)
      expect('crm.claim preview: 3 rows', (await ds.locator('.fds-rows tbody tr').count()) === 3)
      await snap('ds-list', ds)
      await ds.locator('.fds-ds', { hasText: 'erp' }).first().click(); await sleep(800)
      await ds.locator('.fds-table', { hasText: 'expedite_request' }).first().click(); await sleep(1500)
      await snap('ds-erp', ds)
    }],
    // ── 6 · Virtual nodes and virtual relationships ──
    ['virtual-graph', async () => {
      // a rerun on the same data folder: put erp.po_line back to "not exposed"
      for (const st of ['DROP VIRTUAL RELATIONSHIP OF_ITEM IN sample', 'DROP VIRTUAL RELATIONSHIP IN_ORDER IN sample', 'DROP VIRTUAL NODE PoLine IN sample']) {
        await fabric('sample', st).then(() => log(`  (rerun) ${st}`)).catch(() => {})
      }
      const ds = await tab('Data Sources', 'view=datasources')
      await ds.reload(); await ds.waitForLoadState('networkidle'); await sleep(1500)
      await ds.locator('.fds-ds', { hasText: 'erp' }).first().click(); await sleep(800)
      await ds.locator('.fds-table', { hasText: 'po_line' }).first().click(); await sleep(1200)
      const form = ds.locator('.fds-card-accent')
      await form.locator('.fds-form input').first().fill('PoLine')
      await form.locator('.fds-form select').nth(0).selectOption('sample')
      await form.locator('.fds-form select').nth(1).selectOption('po_line_id')
      await sleep(1500) // the statement preview (dry run)
      expect('statement preview', /CREATE VIRTUAL NODE PoLine IN sample FROM erp\.po_line KEY po_line_id/.test(await form.innerText()))
      await snap('ds-form', ds)
      await ds.getByRole('button', { name: 'Create virtual node' }).click()
      await ds.locator('.fds-rows').waitFor({ timeout: 20000 }); await sleep(1500)
      expect('PoLine preview: 9 rows', (await ds.locator('.fds-rows tbody tr').count()) === 9)
      await snap('ds-created', ds)
      await ds.locator('.fds-ds', { hasText: 'sample' }).first().click(); await sleep(1500)
      await snap('vgraph', ds)
      // the relationship form: IN_ORDER, PoLine.po_id → PurchaseOrder.po_id
      const rel = ds.locator('.fds-form-rel')
      await rel.scrollIntoViewIfNeeded()
      await rel.locator('input').first().fill('IN_ORDER')
      await rel.locator('select').nth(0).selectOption('PoLine'); await sleep(500)
      await rel.locator('select').nth(1).selectOption('po_id')
      await rel.locator('select').nth(2).selectOption('PurchaseOrder'); await sleep(500)
      await rel.locator('select').nth(3).selectOption('po_id')
      await sleep(1500)
      await ds.evaluate(() => document.querySelector('.fds-form-rel').closest('.fds-card').scrollIntoView({ block: 'end' }))
      await sleep(800)
      await snap('vrel-form', ds)
      // OF_ITEM typed in the portal (graph sample), then IN_ORDER created from the form
      const p = await portal()
      await p.locator('#editor').waitFor({ timeout: 30000 })
      await useGraph(p, 'sample')
      const st = await runQuery(p, Q_OF_ITEM)
      expect(`OF_ITEM created (${st})`, !/fail/i.test(st))
      await tab('Data Sources', 'view=datasources')
      await ds.getByRole('button', { name: 'Create relationship' }).click()
      await until('IN_ORDER listed', async () => (await ds.locator('.fds-rel-chip', { hasText: 'IN_ORDER' }).count()) > 0 && (await ds.locator('.fds-rel-chip', { hasText: 'OF_ITEM' }).count()) > 0, 20000)
      await sleep(1200)
      await ds.evaluate(() => {
        const head = [...document.querySelectorAll('.fds-card-label')].find((e) => e.textContent.trim() === 'Relationships')
        if (head) head.closest('.fds-card').scrollIntoView({ block: 'start' })
        const sc = document.querySelector('.fds-scroll'); if (sc) sc.scrollTop -= 8
      })
      await sleep(800)
      await snap('vgraph-after', ds)
    }],
    // ── 7 · Cypher basics ──
    ['cypher-basics', async () => {
      const p = await portal()
      await p.locator('#editor').waitFor({ timeout: 30000 })
      await useGraph(p, 'sample')
      const st = await runQuery(p, Q_DELAYED)
      expect(`4 rows (${st})`, /^4 rows/.test(st))
      await snap('portal-query', p)
    }],
    // ── 8 · Following relationships ──
    ['cypher-relations', async () => {
      const p = await portal()
      await useGraph(p, 'sample')
      const st = await runQuery(p, Q_GRAPH)
      expect(`2 rows (${st})`, /^2 rows/.test(st))
      await sleep(3000) // the force layout settles
      await snap('portal-graph', p)
    }],
    // ── 9 · Advanced Cypher ──
    ['cypher-advanced', async () => {
      const p = await portal()
      await useGraph(p, 'sample')
      let st = await runQuery(p, Q_SQL)
      expect(`SQL query (${st})`, /^\d+ rows/.test(st))
      await p.locator('#stream .frame .tabs .tab', { hasText: 'SQL' }).first().click(); await sleep(800)
      await snap('portal-sql', p)
      st = await runQuery(p, Q_EXPLAIN)
      expect(`EXPLAIN FABRIC (${st})`, /^3 rows/.test(st))
      await snap('portal-explain', p)
      log('  natural-language query (agent)…')
      const tq = Date.now()
      st = await runQuery(p, Q_NL, { nl: true })
      await until('NL explanation', async () => ((await p.locator('#nl-bar').innerText().catch(() => '')) || '').trim().length > 10, 60000)
      await sleep(1500)
      log(`  NL answered in ${((Date.now() - tq) / 1000).toFixed(0)} s: ${st}`)
      await snap('portal-nl', p)
    }],
    // ── 10 · Time travel ──
    ['time-travel', async () => {
      const have = await fabric('hr', 'MATCH (e:Employee) RETURN count(e) AS n').then((r) => r[0] && Number(r[0].n)).catch(() => 0)
      if (!have) {
        const sec = JSON.parse(fs.readFileSync(path.join(UD, 'secrets.json'), 'utf8'))
        const out = execFileSync(path.join(ROOT, 'runtime', 'pg', 'bin', 'psql'), ['-h', '127.0.0.1', '-p', String(status.ports.pg), '-U', 'og', '-d', 'ogstudio', '-v', 'ON_ERROR_STOP=1', '-q'], { input: HR_SQL, env: { ...process.env, PGPASSWORD: sec.pgPassword } }).toString()
        log('  hr graph made', out.replace(/\s+/g, ' ').slice(0, 120))
      }
      const p = await portal()
      await p.reload(); await p.locator('#editor').waitFor(); await sleep(1500)
      await useGraph(p, 'hr')
      if (await p.locator('#time-bar.hidden').count()) await p.locator('#time-btn').click()
      await sleep(800)
      await p.locator('#tb-valid').fill('2022-06-01')
      await p.evaluate(() => document.querySelector('#tb-valid').dispatchEvent(new Event('input')))
      await sleep(800)
      const st = await runQuery(p, Q_TIME)
      const cell = await p.locator('#stream .frame .body').innerText()
      expect(`salary 4000 at 2022-06-01 (${st}; ${cell.replace(/\s+/g, ' ')})`, /4000/.test(cell))
      await snap('portal-time', p)
      // leave the portal as the next chapters expect it: no point in time, graph sample
      await p.locator('#tb-clear').click().catch(() => {})
      await p.locator('#time-btn').click().catch(() => {})
      await useGraph(p, 'sample')
    }],
    // ── 11 · Golden Questions and Golden Commands · 12 · Building (target, Info tab) ──
    ['golden', async () => {
      const b = await tab('Build Ontology', 'view=build')
      await b.reload(); await b.waitForLoadState('networkidle'); await sleep(3000)
      await b.locator('.btn-step-next').click(); await sleep(1500)
      await snap('build-target', b)
      const sel = b.locator('select').filter({ has: b.locator('option', { hasText: SCHEMA }) }).first()
      await sel.selectOption(await sel.locator('option', { hasText: SCHEMA }).first().getAttribute('value'))
      await sleep(800)
      await b.locator('.btn-step-next').click()
      await until('sample brief loaded', () => b.evaluate((c) => [...document.querySelectorAll('input')].some((x) => x.value === c), COMMAND))
      await sleep(1500)
      await snap('build-intent', b)
      await b.evaluate(() => {
        const ta = document.querySelector('.build-brief-field textarea') || document.querySelector('textarea')
        ta.scrollIntoView({ block: 'start' })
        let el = ta.parentElement
        while (el && !(el.scrollHeight > el.clientHeight + 4 && /auto|scroll/.test(getComputedStyle(el).overflowY))) el = el.parentElement
        if (el) el.scrollTop -= 12
      })
      await sleep(1000)
      await snap('build-gc', b)
      await b.locator('.right-tab-btn', { hasText: 'Info' }).click()
      await sleep(2000)
      // the sample's classes (instance counts) and relationships, expanded
      const group = b.locator('.schema-group', { has: b.locator('.schema-group-name', { hasText: SCHEMA }) }).first()
      if (!(await group.locator('.schema-group-body').count())) await group.locator('.schema-group-name').click()
      await group.locator('.schema-rel').first().waitFor({ timeout: 10000 })
      await sleep(1200)
      expect('7 classes, 6 relationships', (await group.locator('.schema-class-name').count()) === 7 && (await group.locator('.schema-rel').count()) === 6)
      // the English sample's classes carry descriptions and properties, so the list is long: show its end —
      // the last classes with their counts, + Add class, the 6 relationships and + Add relationship
      await group.evaluate((g) => { const body = g.querySelector('.schema-group-body'); (body.lastElementChild || body).scrollIntoView({ block: 'end' }) })
      await sleep(1000)
      await snap('build-schema', b)
      await b.locator('.right-tab-btn', { hasText: 'Graph' }).click().catch(() => {})
    }],
    // ── 12 · Building — Quality Review ──
    ['build', async () => {
      const q = await tab('Quality Review', 'view=quality')
      await sleep(1500)
      const sel = q.locator('select').filter({ has: q.locator('option', { hasText: SCHEMA }) }).first()
      if (await sel.count()) { await sel.selectOption(await sel.locator('option', { hasText: SCHEMA }).first().getAttribute('value')); await sleep(2000) }
      await snap('quality', q)
    }],
    // ── 13 · Asking questions ──
    ['ask', async () => {
      const a = await tab('Ask & Act', 'view=act')
      await a.locator('textarea').last().waitFor({ timeout: 30000 })
      await sleep(3000)
      await snap('qa-start', a)
      log('  asking (agent)…')
      await send(a, ASK)
      const sec = await waitIdle(a, 10 * 60000)
      const answer = await lastReply(a)
      fs.writeFileSync(path.join(CAP, 'qa-answer.txt'), answer)
      log(`  answered in ${sec.toFixed(0)} s`)
      expect('answer names SHP-02 and SHP-03', /SHP-02/.test(answer) && /SHP-03/.test(answer))
      await sleep(4000) // the graph highlights the nodes in the answer
      await toBottom(a); await sleep(800)
      await snap('qa-answer', a)
    }],
    // ── 14 · Registering business systems ──
    ['systems', async () => {
      const s = await tab('Systems', 'view=systems')
      await sleep(2500)
      await snap('systems', s)
      await s.getByText('Purchasing ERP', { exact: false }).first().click()
      await sleep(2500)
      expect('ERP detail: holdPurchaseOrder', /holdPurchaseOrder/.test(await s.locator('body').innerText()))
      await snap('system-erp', s)
      // back to the list, as a reader would leave it
      await s.getByText('List', { exact: true }).first().click().catch(() => {})
    }],
    // ── 16 · Running actions — plan, approve, execute, cancel ──
    ['actions-run', async () => {
      const before = await priorities()
      expect(`SHP-02/03 start NORMAL (${JSON.stringify(before)})`, before['SHP-02'] === 'NORMAL' && before['SHP-03'] === 'NORMAL')
      const a = await tab('Ask & Act', 'view=act')
      log('  planning (agent)…')
      await send(a, COMMAND)
      let sec = await waitIdle(a, 10 * 60000)
      log(`  planned in ${sec.toFixed(0)} s`)
      const card = a.locator('[data-testid=kinetic-plan-card]').last()
      await card.waitFor({ timeout: 20000 })
      const cardText = await card.innerText()
      expect('plan: expediteShipment, 2 allowed, awaiting approval', /expediteShipment/.test(cardText) && /Allowed\s*2\b/.test(cardText) && /Awaiting approval/.test(cardText))
      await toBottom(a); await sleep(800)
      await snap('qa-plan', a)
      await a.locator('[data-testid=kinetic-approve]').last().click()
      await until('approved', async () => /Approved/.test(await card.innerText()), 15000)
      await sleep(1500)
      await toBottom(a); await sleep(600)
      await snap('qa-approved', a)
      log('  executing (agent)…')
      await send(a, EXECUTE)
      sec = await waitIdle(a, 10 * 60000)
      log(`  executed in ${sec.toFixed(0)} s`)
      const run = await a.locator('[data-testid=kinetic-run-status]').last().innerText().catch(() => '')
      expect(`run succeeded (${run})`, /Succeeded/.test(run))
      await until('WMS URGENT', async () => { const p = await priorities(); return p['SHP-02'] === 'URGENT' && p['SHP-03'] === 'URGENT' }, 20000)
      await toBottom(a); await sleep(800)
      await snap('qa-executed', a)
      // the source, read through the fabric
      const p = await portal()
      await useGraph(p, 'sample')
      const st = await runQuery(p, Q_URGENT)
      expect(`portal: URGENT (${st})`, /^2 rows/.test(st) && ((await p.locator('#stream .frame .body').innerText()).match(/URGENT/g) || []).length === 2)
      await snap('portal-urgent', p)
      await tab('Ask & Act', 'view=act')
      log('  cancelling (agent)…')
      await send(a, CANCEL)
      sec = await waitIdle(a, 10 * 60000)
      log(`  cancelled in ${sec.toFixed(0)} s`)
      await until('WMS NORMAL again', async () => { const q = await priorities(); return q['SHP-02'] === 'NORMAL' && q['SHP-03'] === 'NORMAL' }, 30000)
      await sleep(1500)
      await toBottom(a); await sleep(800)
      await snap('qa-cancelled', a)
    }],
    // ── 17 · Dashboard apps ──
    ['dashboard', async () => {
      const b = await tab('Ontology Apps', 'view=board')
      await b.getByTestId('app-maker').waitFor({ timeout: 20000 })
      await b.getByTestId('tree-PurchaseOrder').waitFor({ timeout: 20000 })
      await sleep(1500)
      await snap('app-maker', b)
      await b.getByTestId('app-mode-board').click().catch(() => {})
      await b.getByTestId('app-name').fill('Supply Chain Overview')
      await b.getByTestId('app-prompt').click()
      await b.keyboard.type('Show ')
      await b.keyboard.type('@Purch')
      await b.getByTestId('mention-popup').waitFor({ timeout: 5000 }); await sleep(800)
      await snap('app-mention', b)
      await b.keyboard.press('Enter')
      await b.keyboard.type(' as the total amount by supplier, and show ')
      await b.getByTestId('tree-Shipment').dragTo(b.getByTestId('app-prompt'))
      await b.keyboard.type(' as a count by status')
      await sleep(800)
      const chips = await b.getByTestId('app-prompt').evaluate((el) => [...el.querySelectorAll('.chip')].map((c) => c.dataset.name))
      expect(`two chips ${chips}`, chips.join(',') === 'PurchaseOrder,Shipment')
      await snap('app-prompt', b)
      await b.getByTestId('app-make').click()
      await until('two widgets', async () => (await b.locator('.grid-stack-item').count()) >= 2, 20000, 300)
      await sleep(3500)
      await snap('dash-widgets', b)
      log('  dashboard proposal (agent)…')
      const tq = Date.now()
      await until('proposal', async () => !(await b.locator('.ap-busy').count()) && (await b.getByTestId('ask-apply').count()) > 0, 10 * 60000, 1000)
      await sleep(1500)
      log(`  proposal in ${((Date.now() - tq) / 1000).toFixed(0)} s`)
      fs.writeFileSync(path.join(CAP, 'dash-proposal.txt'), await b.locator('.ap-result').last().innerText())
      await snap('dash-proposal', b)
      await b.getByTestId('ask-apply').click()
      await sleep(5000)
      await snap('dash-applied', b)
      const save = b.getByRole('button', { name: 'Save', exact: true })
      if (await save.count()) { await save.first().click().catch(() => {}); await sleep(1500) }
    }],
    // ── 18 · Code apps ──
    ['code-app', async () => {
      const b = await tab('Ontology Apps', 'view=board')
      if (!(await b.getByTestId('app-maker').count())) { await b.getByTestId('board-back').click().catch(() => {}); await b.getByTestId('app-maker').waitFor({ timeout: 20000 }) }
      await sleep(1500)
      const mention = async (typed, name) => {
        await b.keyboard.type(typed)
        await b.getByTestId('mention-popup').waitFor({ timeout: 5000 })
        await sleep(500)
        // the class of that name in the sample (the first row is the exact name)
        await b.keyboard.press('Enter')
        await sleep(300)
        const last = await b.getByTestId('app-prompt').evaluate((el) => [...el.querySelectorAll('.chip')].pop()?.dataset.name)
        expect(`chip ${name}`, last === name)
      }
      await b.getByTestId('app-mode-code').click()
      await b.getByTestId('app-name').fill('Delayed Shipments Board')
      await b.getByTestId('app-prompt').click()
      await b.keyboard.type('Build a board that lists the delayed ')
      await mention('@Shipment', 'Shipment')
      await b.keyboard.type(' records by delay days, showing the ')
      await mention('@PurchaseOrder', 'PurchaseOrder')
      await b.keyboard.type(' and ')
      await mention('@Supplier', 'Supplier')
      await b.keyboard.type(' name for each shipment in its row. At the top, show cards for the number of delayed shipments and the total amount of open purchase orders.')
      await sleep(1000)
      await snap('code-prompt', b)
      log('  code app (coding agent)…')
      const tq = Date.now()
      await b.getByTestId('app-make').click()
      await b.getByTestId('codeapp-view').waitFor({ timeout: 30000 })
      // the agent at work: about 45 s in, while it is still testing queries and writing files
      await until('agent working', async () => Date.now() - tq > 45000 || !(await b.getByTestId('codeapp-running').count()), 90000, 1000)
      if ((await b.getByTestId('codeapp-running').count()) > 0) await snap('code-working', b)
      await until('code app done', async () => !(await b.getByTestId('codeapp-running').count()), 20 * 60000, 2000)
      log(`  code app built in ${((Date.now() - tq) / 1000).toFixed(0)} s: ${await b.getByTestId('codeapp-state').innerText().catch(() => '')}`)
      await sleep(6000)
      fs.writeFileSync(path.join(CAP, 'code-thread.txt'), await b.getByTestId('codeapp-thread').innerText())
      await b.getByTestId('codeapp-thread').evaluate((el) => { let s = el; while (s && !(s.scrollHeight > s.clientHeight + 4)) s = s.parentElement; if (s) s.scrollTop = s.scrollHeight })
      await sleep(800)
      await snap('code-preview', b)
      await b.getByTestId('codeapp-tab-files').click(); await sleep(1500)
      const js = b.locator('.ca-flist li', { hasText: 'app.js' })
      if (await js.count()) { await js.first().click(); await sleep(1200) }
      fs.writeFileSync(path.join(CAP, 'code-app.js.txt'), await b.getByTestId('codeapp-code').innerText())
      await snap('code-files', b)
      await b.getByTestId('codeapp-tab-preview').click().catch(() => {})
    }],
  ]

  try {
    while (!shell.url().includes('/lite-shell/')) await sleep(200)
    await app.evaluate(({ BrowserWindow }, [w, h]) => BrowserWindow.getAllWindows()[0].setContentSize(w, h), [W, H])
    await shell.locator('#rows tr', { hasText: SCHEMA }).first().waitFor({ timeout: 300000 })
    if (await shell.evaluate(() => document.documentElement.dataset.theme) !== 'light') await shell.locator('#btn-theme').click()
    status = await shell.evaluate(async () => (await fetch('/app/status')).json())
    const sec = JSON.parse(fs.readFileSync(path.join(UD, 'secrets.json'), 'utf8'))
    driver = neo4j.driver(`bolt://127.0.0.1:${status.ports.bolt}`, neo4j.auth.basic('og', sec.pgPassword))
    await sleep(2500)
    log('shell ready', JSON.stringify(status.ports))
    for (const [name, fn] of chapters) {
      if (ONLY && !ONLY.has(name)) continue
      log(`── ${name}`)
      await fn()
    }
    log('done')
  } finally {
    // what translate.js could not translate, per page
    const missing = {}
    for (const w of app.windows()) {
      const m = await w.evaluate(() => (window.osI18n ? window.osI18n.missing() : [])).catch(() => [])
      if (m.length) missing[w.url().replace(/^https?:\/\/[^/]+/, '')] = m
    }
    report._missing = missing
    fs.writeFileSync(path.join(CAP, 'report.json'), JSON.stringify(report, null, 1))
    if (driver) await driver.close().catch(() => {})
    await app.close()
  }
}

main().catch((e) => { console.error(e); process.exit(1) })
