// Studio side of the NVIDIA Auto Ontology quickstart, followed step by step on the same Wide World Importers database:
// connect it (datasource tab) → relationship suggestions → the reviewed ontology (review/build_b.py: 31 classes on
// virtual nodes, 69 relationships) → the tutorial's questions in the query tab. Everything runs for real; the frames
// are pictures only — the video's timing comes from the narration (build_video.py).
//   DEMO_USER_DATA=<new folder> WWI_RO_PASS_FILE=<file> node record_studio.js
// Output: capture/studio/*.png + capture/studio/frames.json + capture/studio/facts.json (what the screens said)
'use strict'
const path = require('path')
const fs = require('fs')
const { execFileSync } = require('child_process')
const ROOT = path.resolve(__dirname, '..', '..')
const { _electron: electron } = require(path.join(ROOT, 'node_modules', 'playwright-core'))

const HERE = __dirname
const CAP = path.join(HERE, 'capture', 'studio')
const UD = process.env.DEMO_USER_DATA
if (!UD) throw new Error('DEMO_USER_DATA must point at a new data folder')
const PASS = fs.readFileSync(process.env.WWI_RO_PASS_FILE || '/Users/uengine/worktrees/wwi-studio/wwi_ro.pass', 'utf8').trim()
const SOURCE = { host: '127.0.0.1', port: 28930, database: 'wideworldimporters', user: 'wwi_ro' } // the NVIDIA run's PostgreSQL
const SCHEMAS = ['application', 'purchasing', 'sales', 'warehouse', 'website']
const SCHEMA = 'Wide World Importers'
const QUESTIONS = [
  ['q1en', 'What was revenue for the USB food flash drive - sushi roll in Pennsylvania in June 2015?', /588\.8/],
  ['q1ko', '2015년 6월 펜실베이니아에서 USB food flash drive - sushi roll 의 매출은 얼마였나?', /588\.8/],
  ['q2', 'Which products drive the most revenue and highest customer count?', /Air cushion machine/],
  ['roas', 'What was return on ad spend for the sushi roll flash drive in June 2015?', /광고|ad spend|advertis/i],
]

const sleep = (ms) => new Promise((r) => setTimeout(r, ms)) // Node timer, not the page's
const t0 = Date.now()
const log = (...a) => console.log(`[${((Date.now() - t0) / 1000).toFixed(1).padStart(6)}]`, ...a)
// QUESTIONS_ONLY=1: the data folder already holds the reviewed ontology — keep the setup scenes' frames and
// re-shoot only the questions
const ONLY_Q = process.env.QUESTIONS_ONLY === '1'
if (!ONLY_Q) fs.rmSync(CAP, { recursive: true, force: true })
fs.mkdirSync(CAP, { recursive: true })
const keep = (f) => (ONLY_Q && fs.existsSync(path.join(CAP, f)) ? JSON.parse(fs.readFileSync(path.join(CAP, f), 'utf8')) : {})
const frames = keep('frames.json')
const facts = keep('facts.json')
for (const k of Object.keys(frames)) if (/^s-(q1en|q1ko|q2|roas)$/.test(k)) delete frames[k]
let seq = ONLY_Q ? Math.max(0, ...fs.readdirSync(CAP).map((f) => parseInt(f, 10)).filter((n) => n > 0)) : 0

async function main() {
  const env = { ...process.env, ONTOLOGY_LITE_USER_DATA: UD, ONTOLOGICAL_STUDIO_LANG: 'ko',
    ONTOLOGY_LITE_KEYCHAIN_NAME: `Ontological Studio Test ${path.basename(UD)}` }
  delete env.ELECTRON_RUN_AS_NODE
  const app = await electron.launch({ args: [ROOT], cwd: ROOT, env })
  const shell = await app.firstWindow()
  let tab = null

  const snap = async (scene) => {
    const n = String(++seq).padStart(4, '0')
    const f = frames[scene] || (frames[scene] = { frames: [] })
    if (tab) {
      const strip = `${n}-strip.png`, t = `${n}-tab.png`
      await shell.screenshot({ path: path.join(CAP, strip), clip: { x: 0, y: 0, width: 1280, height: 38 } })
      await tab.screenshot({ path: path.join(CAP, t) })
      f.frames.push({ strip, tab: t })
    } else {
      const full = `${n}-full.png`
      await shell.screenshot({ path: path.join(CAP, full) })
      f.frames.push({ full })
    }
  }
  const check = async (scene, what, ok) => {
    if (ok) return log(`  ✓ ${scene}: ${what}`)
    await (tab || shell).screenshot({ path: path.join(CAP, `FAIL-${scene}.png`) }).catch(() => {})
    throw new Error(`scene ${scene}: ${what}`)
  }
  const openCard = async (title, urlPart) => {
    const before = new Set(app.windows())
    await shell.locator('.tab.home').click()
    await shell.locator('.card').filter({ has: shell.locator('.card-title', { hasText: title }) }).first().click()
    for (let i = 0; i < 150; i++) {
      const p = app.windows().find((x) => !before.has(x) && x.url().includes(urlPart))
      if (p) { await p.waitForLoadState('networkidle'); await sleep(1500); return p }
      await sleep(200)
    }
    throw new Error(`no tab for ${title}`)
  }
  const waitIdle = async (p, scene, everyMs, maxMs) => {
    const start = Date.now()
    let last = 0
    await sleep(3000)
    while (Date.now() - start < maxMs) {
      if (Date.now() - last >= everyMs) { last = Date.now(); await snap(scene) }
      if (!(await p.locator('.btn-stop').count())) break
      await sleep(1000)
    }
    return (Date.now() - start) / 1000
  }
  const api = (p, m, u, body) => p.evaluate(async ([m, u, body]) => {
    const r = await fetch(u, { method: m, headers: { 'content-type': 'application/json' }, body: body ? JSON.stringify(body) : undefined })
    return { status: r.status, body: await r.json().catch(() => null) }
  }, [m, u, body])

  try {
    while (!shell.url().includes('/lite-shell/')) await sleep(200)
    await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows()[0].setContentSize(1280, 720))
    await shell.locator('#rows tr').first().waitFor({ timeout: 30000 })
    await sleep(1500)
    const ports = JSON.parse(fs.readFileSync(path.join(UD, 'ports.json'), 'utf8'))
    // preparation, not filmed: the bundled example ontology has Customer and Supplier classes that would take
    // WWI's class names (Studio class names are global)
    const sample = (((await api(shell, 'GET', '/api/schemas')).body || {}).schemas || []).find((x) => x.name === '공급망 운영 (예제)')
    if (sample) for (const u of [`/api/schema/${sample.id}/publish`, `/api/schemas/${sample.id}/entities`, `/api/schemas/${sample.id}`]) await api(shell, 'DELETE', u)
    await shell.evaluate(() => window.dispatchEvent(new Event('focus')))
    await sleep(2500)
    log('shell ready', JSON.stringify(ports))

    if (!ONLY_Q) {
    // ── home ──
    await snap('s-home')

    // ── connect: one schema through the dialog, filmed; the other four the same way through the same endpoint ──
    tab = await openCard('데이터소스', 'view=datasources')
    await tab.locator('button[title="데이터소스 연결"]').first().click()
    const modal = tab.locator('.fds-modal')
    await modal.waitFor()
    // labels carry hints ("이름 … 스키마 이름이 됩니다"), so match where the label starts
    const field = (label) => modal.locator('label', { hasText: new RegExp(`^\\s*${label}`) }).locator('input').first()
    await field('이름').fill('sales')
    await field('스키마').fill('sales')
    await field('호스트').fill(SOURCE.host)
    await field('포트').fill(String(SOURCE.port))
    await modal.locator('label.span2').nth(1).locator('input').fill(SOURCE.database)
    await field('사용자').fill(SOURCE.user)
    await field('비밀번호').fill(PASS)
    await sleep(1200)
    await snap('s-connect')
    const tc = Date.now()
    await modal.locator('button.fds-btn-primary', { hasText: '연결' }).click()
    await modal.waitFor({ state: 'detached', timeout: 60000 })
    facts.connect_sales_sec = (Date.now() - tc) / 1000
    for (const s of SCHEMAS.filter((x) => x !== 'sales')) {
      const r = await api(tab, 'POST', '/fabric-bridge/fabric/datasources', { name: s, engine: 'postgres', schema: s, ...SOURCE, port: String(SOURCE.port), password: PASS })
      await check('s-connect', `datasource ${s}: ${r.body && r.body.result}`, r.status === 200)
    }
    await tab.reload(); await tab.waitForLoadState('networkidle'); await sleep(2000)
    await tab.locator('.fds-ds', { hasText: 'sales' }).first().click()
    await sleep(1500)
    await tab.locator('text=invoicelines').first().click().catch(() => {})
    await sleep(2500)
    await snap('s-connect')
    const ov = (await api(tab, 'GET', '/fabric-bridge/fabric/overview')).body
    facts.tables = ov.datasources.filter((d) => SCHEMAS.includes(d.name)).reduce((a, d) => a + d.table_count, 0)
    await check('s-connect', `51 tables connected (${facts.tables})`, facts.tables === 51)

    // ── relationship suggestions, as the app ships them ──
    await tab.locator('.fds-suggest-entry').click()
    await sleep(1500)
    // every datasource starts checked: keep the five WWI schemas, leave the app's example ERP/WMS/CRM out
    const picks = tab.locator('.fds-suggest-form label.fds-radio:has(input[type=checkbox][value])')
    for (let i = 0; i < await picks.count(); i++) {
      const box = picks.nth(i).locator('input')
      const name = await box.getAttribute('value')
      if (SCHEMAS.includes(name)) await box.check(); else await box.uncheck()
    }
    await sleep(800)
    await snap('s-suggest')
    const ts = Date.now()
    await tab.locator('.fds-suggest-form button.fds-btn-primary').click()
    await tab.locator('table.fds-suggest').waitFor({ timeout: 10 * 60 * 1000 })
    facts.suggest_sec = (Date.now() - ts) / 1000
    await sleep(1500)
    await snap('s-suggest')
    facts.suggest_summary = await tab.locator('.fds-suggest-body > p.fds-sub').first().innerText()
    facts.suggest_rows = await tab.locator('table.fds-suggest tbody tr').count()
    log('suggest:', facts.suggest_summary, facts.suggest_rows)
    // a wrong parent the review has to fix, and the reason a key pair was never measured
    const wrong = tab.locator('table.fds-suggest tbody tr', { hasText: 'customertransactions.invoiceid' }).first()
    if (await wrong.count()) { await wrong.scrollIntoViewIfNeeded(); await sleep(800); await snap('s-suggest') }
    await tab.locator('details.fds-rejected summary').click()
    await sleep(800)
    const budget = tab.locator('details.fds-rejected tr', { hasText: 'invoicelines.invoiceid' }).first()
    if (await budget.count()) { await budget.scrollIntoViewIfNeeded(); await sleep(800); await snap('s-suggest') }

    // ── the person's review, applied: 31 classes on virtual nodes, 69 relationships, published (not filmed:
    //    a script does the clicks; review/build_b.py lists every decision) ──
    const tb = Date.now()
    const built = execFileSync('python3', ['-I', path.join(HERE, 'review', 'build_b.py'), `http://127.0.0.1:${ports.backend}`,
      `http://127.0.0.1:${ports.web}/fabric-bridge`, `http://127.0.0.1:${ports.portal}`, path.join(HERE, 'review', 'wwi-columns.json')]).toString()
    const b = JSON.parse(built)
    facts.review = { classes: b.classes.length, relationships: b.relationships.length, virtual_nodes: b.virtual_nodes.length,
      virtual_relationships: b.virtual_relationships.length, seconds: (Date.now() - tb) / 1000 }
    await check('s-graph', `review applied ${JSON.stringify(facts.review)}`, b.classes.length === 31 && b.virtual_relationships.length === 69)
    // the classes read the source through their virtual nodes, and are _Entity subtypes (entity lookup sees them)
    const cy = async (q) => (await fetch(`http://127.0.0.1:${ports.portal}/api/cypher`, { method: 'POST',
      headers: { 'content-type': 'application/json' }, body: JSON.stringify({ graph: 'ontology', query: q }) })).json()
    const probe = await cy("MATCH (s:_Entity:StateProvince) WHERE s.stateprovincename = 'Pennsylvania' RETURN s.stateprovinceid AS id")
    await check('s-graph', `StateProvince as _Entity reads the source ${JSON.stringify(probe && probe.rows)}`, probe && probe.rows && probe.rows[0] && probe.rows[0].id === 39)
    tab = await openCard('온톨로지 구축', 'view=build')
    await tab.locator('.right-panel select').first().selectOption({ label: SCHEMA }).catch(() => {})
    await sleep(4000)
    await snap('s-graph')
    }

    // ── the tutorial's questions, each in a new query tab ──
    for (const [id, q, expect] of QUESTIONS) {
      tab = await openCard('질의·액션', 'view=act')
      if (!(await tab.locator('.sidebar-new').isVisible().catch(() => false))) await tab.locator('.sidebar-rehandle').click().catch(() => {})
      await tab.locator('.sidebar-new').click()
      await sleep(1200)
      await tab.locator('.sidebar-toggle').click().catch(() => {})
      await sleep(800)
      await check(`s-${id}`, 'a new conversation (no earlier messages)', (await tab.locator('.msg-assistant').count()) === 0)
      await tab.locator('textarea').last().fill(q)
      await sleep(800)
      await snap(`s-${id}`)
      await tab.locator('.btn-send').click()
      const sec = await waitIdle(tab, `s-${id}`, 4000, 10 * 60 * 1000)
      frames[`s-${id}`].real_sec = sec
      await sleep(2500)
      const answer = await tab.evaluate(() => [...document.querySelectorAll('.msg-assistant')].pop()?.innerText || '')
      facts[id] = { seconds: sec, answer: answer.slice(0, 4000) }
      await check(`s-${id}`, `answer matches ${expect} (${sec.toFixed(0)} s)`, expect.test(answer))
      await tab.evaluate(() => [...document.querySelectorAll('.msg-assistant')].pop()?.scrollIntoView({ block: 'start' }))
      await sleep(800)
      await snap(`s-${id}`)
      // and the evidence further down
      await tab.evaluate(() => { const m = [...document.querySelectorAll('.msg-assistant')].pop(); const s = m && m.closest('[class*=scroll], .messages, .chat-messages'); if (s) s.scrollBy(0, 420) })
      await sleep(800)
      await snap(`s-${id}`)
    }
    fs.writeFileSync(path.join(CAP, 'frames.json'), JSON.stringify(frames, null, 1))
    fs.writeFileSync(path.join(CAP, 'facts.json'), JSON.stringify(facts, null, 1))
    log('done', Object.entries(frames).map(([k, v]) => `${k}:${v.frames.length}`).join(' '))
  } finally {
    fs.writeFileSync(path.join(CAP, 'frames.json'), JSON.stringify(frames, null, 1))
    fs.writeFileSync(path.join(CAP, 'facts.json'), JSON.stringify(facts, null, 1))
    await app.close()
  }
}

main().catch((e) => { console.error(e); process.exit(1) })
