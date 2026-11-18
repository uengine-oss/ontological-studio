// Records the promo video's own scenes for real (the rest comes from the other demo recordings):
// first start, home, the sample ontology, data sources and the virtual graph, the portal (Cypher
// table, graph, EXPLAIN FABRIC, natural language → Cypher), and a question in 질의·액션.
//   DEMO_USER_DATA=<new folder> node record.js
//   DEMO_APP=<packaged executable>   run the installed build instead of this checkout (electron .)
//   DEMO_SCALE=1.5                   device scale: 1280×720 logical → 1920×1080 pictures
// Output: capture/*.png + capture/frames.json (scene → frames). Every scene checks what it shows;
// a failed check stops the run and leaves capture/FAIL-<scene>.png.
'use strict'
const path = require('path')
const fs = require('fs')
const ROOT = path.resolve(__dirname, '..', '..')
const { _electron: electron } = require(path.join(ROOT, 'node_modules', 'playwright-core'))

const HERE = __dirname
const CAP = process.env.DEMO_CAPTURE_DIR || path.join(HERE, 'capture')
const UD = process.env.DEMO_USER_DATA
if (!UD) throw new Error('DEMO_USER_DATA must point at a (new) data folder')
fs.mkdirSync(UD, { recursive: true })
const SCALE = Number(process.env.DEMO_SCALE || 1.5)
const W = 1280, H = 720

const Q_DELAYED = `MATCH (sh:Shipment)-[:SHIPS]->(po:PurchaseOrder)-[:ORDERED_FROM]->(s:Supplier)
WHERE sh.delay_days > 0
RETURN sh.shipment_no, sh.ship_status, sh.delay_days, po.po_id, s.name
ORDER BY sh.delay_days DESC`
const Q_GRAPH = `MATCH (sh:Shipment)-[r:SHIPS]->(po:PurchaseOrder)-[o:ORDERED_FROM]->(s:Supplier)
WHERE sh.delay_days > 3
RETURN sh, r, po, o, s`
const Q_EXPLAIN = `EXPLAIN FABRIC
MATCH (sh:Shipment)-[:SHIPS]->(po:PurchaseOrder)-[:ORDERED_FROM]->(s:Supplier)
WHERE sh.delay_days > 3
RETURN sh.shipment_no, s.name`
const Q_NL = '3일 넘게 늦어진 입고 선적은 무엇이고, 어느 협력사의 어느 발주 건인가?'
const ASK = '3일 넘게 늦어진 입고 선적은 어느 협력사 건이고, 그 협력사의 미결 발주는 무엇인가?'

const sleep = (ms) => new Promise((r) => setTimeout(r, ms)) // Node timer, not the page's
const t0 = Date.now()
const log = (...a) => console.log(`[${((Date.now() - t0) / 1000).toFixed(1).padStart(6)}]`, ...a)

fs.rmSync(CAP, { recursive: true, force: true })
fs.mkdirSync(CAP, { recursive: true })
const frames = {} // scene → { frames: [...] }
let seq = 0

async function main() {
  const env = { ...process.env, ONTOLOGY_LITE_USER_DATA: UD, ONTOLOGICAL_STUDIO_LANG: 'ko' }
  delete env.ELECTRON_RUN_AS_NODE
  const flags = [`--force-device-scale-factor=${SCALE}`, ...(process.platform === 'linux' ? ['--no-sandbox'] : [])]
  const app = await electron.launch(process.env.DEMO_APP
    ? { executablePath: process.env.DEMO_APP, args: flags, env }
    : { args: [...flags, ROOT], cwd: ROOT, env })
  const shell = await app.firstWindow()
  await app.evaluate(({ BrowserWindow }, [w, h]) => BrowserWindow.getAllWindows()[0].setContentSize(w, h), [W, H])
  let tab = null // the active tab's page (null = home or boot page)
  const pages = {} // card title → { page, id }

  // a tab is a view under the shell's tab strip: strip + tab, composed by build_video.py
  const snap = async (scene) => {
    const n = String(++seq).padStart(4, '0')
    const f = frames[scene] || (frames[scene] = { frames: [] })
    if (tab) {
      const strip = `${n}-strip.png`, t = `${n}-tab.png`
      await shell.screenshot({ path: path.join(CAP, strip), clip: { x: 0, y: 0, width: W, height: 38 } })
      await tab.screenshot({ path: path.join(CAP, t) })
      f.frames.push({ strip, tab: t })
    } else {
      const full = `${n}-full.png`
      await shell.screenshot({ path: path.join(CAP, full) })
      f.frames.push({ full })
    }
    fs.writeFileSync(path.join(CAP, 'frames.json'), JSON.stringify(frames, null, 1))
  }
  const check = async (scene, what, ok) => {
    if (ok) return log(`  ✓ ${what}`)
    await (tab || shell).screenshot({ path: path.join(CAP, `FAIL-${scene}.png`) }).catch(() => {})
    throw new Error(`scene ${scene}: ${what}`)
  }
  const until = async (what, fn, maxMs = 30000, every = 400) => {
    const start = Date.now()
    while (Date.now() - start < maxMs) { if (await fn().catch(() => false)) return true; await sleep(every) }
    throw new Error(`timed out: ${what}`)
  }
  const activeId = () => shell.evaluate(async () => (await window.liteShell.tabs.get()).active)
  const home = async () => { await shell.evaluate(() => window.liteShell.tabs.activate('home')); tab = null; await sleep(800) }
  /** The card's tab — the one already open, or a new one; brought to the front. */
  const open = async (title, urlPart) => {
    if (pages[title]) {
      await shell.evaluate((id) => window.liteShell.tabs.activate(id), pages[title].id)
      await sleep(1200)
      return (tab = pages[title].page)
    }
    const before = new Set(app.windows())
    await home()
    await shell.locator('.card').filter({ has: shell.locator('.card-title', { hasText: title }) }).first().click()
    for (let i = 0; i < 150; i++) {
      const p = app.windows().find((x) => !before.has(x) && x.url().includes(urlPart))
      if (p) {
        await p.waitForLoadState('networkidle').catch(() => {})
        await sleep(1500)
        pages[title] = { page: p, id: await activeId() }
        return (tab = p)
      }
      await sleep(200)
    }
    throw new Error(`no tab for ${title}`)
  }
  // ── the portal ──
  const useGraph = async (p, g) => {
    if (!(await p.locator(`#graph-select option[value="${g}"]`).count())) { await p.reload(); await p.locator('#editor').waitFor(); await sleep(1500) }
    if ((await p.locator('#graph-select').inputValue()) !== g) { await p.locator('#graph-select').selectOption(g); await sleep(1500) }
  }
  /** Runs one query in a clean stream; resolves to the result card's status line. */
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

  try {
    // boot — the first start on a new data folder: PostgreSQL, the sample DB, Bolt, Studio, actions
    let bootShots = 0
    while (!shell.url().includes('/lite-shell/')) {
      if (shell.url().startsWith('file:') && bootShots < 40) { await snap('boot').catch(() => {}); bootShots++ }
      await sleep(bootShots < 6 ? 2500 : 12000)
    }
    log(`booted (${bootShots} boot frames)`)
    await shell.locator('#rows tr').first().waitFor({ timeout: 60000 })
    await sleep(2500)

    // home — eight cards, the sample ontology among the recent items
    await check('home', 'home cards', (await shell.locator('.card').count()) === 8)
    await check('home', 'sample ontology in the recent list', /공급망 운영/.test(await shell.locator('#rows').innerText()))
    await snap('home')

    // the sample ontology: classes and relationships of 공급망 운영 (예제)
    const b = await open('온톨로지 구축', 'view=build')
    await b.locator('.btn-step-next').waitFor({ timeout: 30000 })
    await sleep(4000) // the schema graph settles
    await snap('ontology')

    // data sources — the sample's ERP · WMS · CRM, read where they are
    const ds = await open('데이터소스', 'view=datasources')
    await ds.locator('.fds-ds', { hasText: 'erp' }).first().click(); await sleep(800)
    await ds.locator('.fds-table', { hasText: 'purchase_order' }).first().click()
    await ds.locator('.fds-rows').waitFor({ timeout: 15000 }); await sleep(1200)
    await check('datasource', 'erp.purchase_order preview has rows', (await ds.locator('.fds-rows tbody tr').count()) > 0)
    await snap('datasource')
    await ds.locator('.fds-ds', { hasText: 'wms' }).first().click(); await sleep(800)
    await ds.locator('.fds-table', { hasText: 'shipment' }).first().click(); await sleep(1500)
    await snap('datasource')
    // the virtual graph of the sample: three systems as one graph
    await ds.locator('.fds-ds', { hasText: 'sample' }).first().click(); await sleep(2500)
    await snap('vgraph')

    // the portal — Cypher over the three systems
    const p = await open('Ontological Portal', ':')
    await p.locator('#editor').waitFor({ timeout: 30000 })
    await useGraph(p, 'sample')
    let st = await runQuery(p, Q_DELAYED)
    await check('cypher', `delayed shipments (${st})`, /^\d+ /.test(st) && !/^0 /.test(st))
    await snap('cypher')
    st = await runQuery(p, Q_GRAPH)
    await check('graph', `graph rows (${st})`, /^\d+ /.test(st) && !/^0 /.test(st))
    await sleep(3000) // the force layout settles
    await snap('graph')
    st = await runQuery(p, Q_EXPLAIN)
    await check('explain', `EXPLAIN FABRIC (${st})`, /^\d+ /.test(st))
    await snap('explain')
    log('  natural-language query (agent)…')
    const tq = Date.now()
    st = await runQuery(p, Q_NL, { nl: true })
    await until('NL explanation', async () => ((await p.locator('#nl-bar').innerText().catch(() => '')) || '').trim().length > 10, 60000)
    await sleep(1500)
    log(`  NL answered in ${((Date.now() - tq) / 1000).toFixed(0)} s: ${st}`)
    await snap('nl')

    // 질의·액션 — a question that needs three systems, answered with its evidence
    const a = await open('질의·액션', 'view=act')
    await a.locator('textarea').last().waitFor({ timeout: 30000 })
    await a.locator('textarea').last().fill(ASK)
    await sleep(600)
    await snap('ask')
    await a.locator('.btn-send').click()
    const ta = Date.now()
    await sleep(3000)
    for (let i = 0; i < 600 && (await a.locator('.btn-stop').count()); i++) {
      if (i % 8 === 0) await snap('ask-run')
      await sleep(1000)
    }
    await sleep(2000)
    const reply = await a.evaluate(() => [...document.querySelectorAll('.msg-assistant')].pop()?.innerText || '')
    log(`  answered in ${((Date.now() - ta) / 1000).toFixed(0)} s`)
    await check('answer', 'answer names a shipment', /SHP-/.test(reply))
    await a.evaluate(() => {
      for (const el of document.querySelectorAll('*')) if (el.scrollHeight > el.clientHeight + 4 && /auto|scroll/.test(getComputedStyle(el).overflowY) && el.querySelector('.msg-assistant')) el.scrollTop = el.scrollHeight
    })
    await sleep(1500)
    await snap('answer')
    fs.writeFileSync(path.join(CAP, 'facts.json'), JSON.stringify({ nl_status: st, answer: reply }, null, 1))

    // home again: what was made shows up among the recent items
    await home()
    await shell.evaluate(() => window.dispatchEvent(new Event('focus')))
    await sleep(2500)
    await snap('end')
    log('done')
  } finally {
    fs.writeFileSync(path.join(CAP, 'frames.json'), JSON.stringify(frames, null, 1))
    await app.close().catch(() => {})
  }
}

main().catch((e) => { console.error(e); process.exit(1) })
