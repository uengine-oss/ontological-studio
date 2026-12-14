// Scenario S7 — editing the schema graph keeps the drawing, and a class shows its behaviors
// (docs/specs/ontological-studio_graph-editing). Against the real app, on a new data folder:
// drag a node, change the schema the way the screen and the agent do, rename a class, reopen the tab,
// restart the app — every node stays where it was; a class lists its Cypher behaviors and actions in
// view and in edit, a Cypher behavior is edited, added and deleted in place, an action opens its editor.
//   ONTOLOGY_LITE_USER_DATA=<new folder> node scripts/e2e-graph-editing.js [--dev] [--en]
// --en: the English mode instead — the class detail, its behaviors and the Cypher editor show no Korean.
// Results: docs/specs/ontological-studio_graph-editing/e2e/results/ (result JSON + screenshots).
'use strict'
const path = require('path')
const fs = require('fs')
const { execFileSync } = require('child_process')
const { _electron: electron } = require('playwright-core')

const ROOT = path.resolve(__dirname, '..')
const OUT = path.join(ROOT, 'docs', 'specs', 'ontological-studio_graph-editing', 'e2e', 'results')
const dev = process.argv.includes('--dev')
const EN = process.argv.includes('--en')
const UD = process.env.ONTOLOGY_LITE_USER_DATA
if (!UD) throw new Error('ONTOLOGY_LITE_USER_DATA must point at a new data folder')
const KC = process.env.ONTOLOGY_LITE_KEYCHAIN_NAME || `Ontological Studio Test ${path.basename(UD)}`
const APP = path.join(ROOT, 'dist', process.arch === 'arm64' ? 'mac-arm64' : 'mac', 'Ontological Studio.app', 'Contents', 'MacOS', 'Ontological Studio')
const SCHEMA = EN ? 'Supply Chain Operations (Sample)' : '공급망 운영 (예제)'
const L = EN
  ? { card: 'Build Ontology', graph: 'Graph', edit: 'Edit', here: 'Edit here' }
  : { card: '온톨로지 구축', graph: '그래프', edit: '편집', here: '여기서 편집' }
const TOL = 1.5 // px: positions are stored rounded
const result = { mode: dev ? 'dev' : 'packaged', lang: EN ? 'en' : 'ko', checks: [] }
const sleep = (ms) => new Promise((r) => setTimeout(r, ms))
const check = (name, ok, detail) => {
  result.checks.push({ name, ok: !!ok, detail })
  console.log(`${ok ? '✔' : '✘'} ${name}${detail !== undefined ? ' — ' + JSON.stringify(detail).slice(0, 300) : ''}`)
  if (!ok) throw new Error(`check failed: ${name}`)
}
async function until(what, fn, ms = 60000) {
  const t0 = Date.now()
  for (;;) {
    const v = await fn().catch(() => null)
    if (v) return v
    if (Date.now() - t0 > ms) throw new Error(`timed out: ${what}`)
    await sleep(300)
  }
}
const env = () => {
  const e = { ...process.env, ONTOLOGY_LITE_USER_DATA: UD, ONTOLOGY_LITE_KEYCHAIN_NAME: KC, ONTOLOGICAL_STUDIO_LANG: EN ? 'en' : 'ko' }
  delete e.ELECTRON_RUN_AS_NODE
  return e
}
const launch = () => (dev ? electron.launch({ args: [ROOT], cwd: ROOT, env: env() }) : electron.launch({ executablePath: APP, env: env() }))

/** The shell, its ports, and the 온톨로지 구축 tab (Studio build view) with the sample schema in the graph. */
async function open(app) {
  const t0 = Date.now()
  const shell = await app.firstWindow()
  while (!shell.url().includes('/lite-shell/') && Date.now() - t0 < 300000) await shell.waitForTimeout(250)
  const status = await shell.evaluate(() => fetch('/app/status').then((r) => r.json()))
  const before = new Set(app.windows())
  await shell.evaluate(() => window.liteShell.tabs.activate('home'))
  await sleep(500)
  await shell.locator('.card').filter({ has: shell.locator('.card-title', { hasText: L.card }) }).first().click()
  const page = await until('build tab', async () => app.windows().find((x) => !before.has(x) && x.url().includes('view=build')))
  await page.waitForLoadState('networkidle').catch(() => {})
  await page.setViewportSize({ width: 1500, height: 940 }).catch(() => {})
  await page.locator('.right-tab-btn', { hasText: L.graph }).click()
  const sel = page.locator('.graph-schema-bar select')
  await until('schema in the graph filter', async () => (await sel.locator('option', { hasText: SCHEMA }).count()) > 0, 300000)
  await sel.selectOption({ label: SCHEMA })
  await until('graph drawn', () => page.evaluate(() => document.querySelector('.cy-container')?.__cy?.nodes().length > 0))
  await sleep(2500) // the first layout animates; its end is what gets remembered
  return { shell, page, web: `http://127.0.0.1:${status.ports.web}` }
}

const cyEval = (page, fn, arg) => page.evaluate(([src, a]) => {
  const cy = document.querySelector('.cy-container').__cy
  return new Function('cy', 'a', src)(cy, a) // eslint-disable-line no-new-func
}, [fn, arg])
const positions = (page) => cyEval(page, `return Object.fromEntries(cy.nodes().map((n) => [n.id(), { ...n.position() }]))`)
const viewport = (page) => cyEval(page, `return { zoom: cy.zoom(), pan: { ...cy.pan() } }`)
const tap = (page, id) => cyEval(page, `cy.getElementById(a).emit('tap'); return true`, id)
const moved = (a, b) => Object.keys(a).filter((id) => b[id] && Math.hypot(a[id].x - b[id].x, a[id].y - b[id].y) > TOL)
const shot = (page, name) => page.screenshot({ path: path.join(OUT, `${name}.png`) })
const api = async (web, method, p, body) => {
  const r = await fetch(web + p, { method, headers: { 'content-type': 'application/json' }, body: body ? JSON.stringify(body) : undefined })
  return r.json()
}

/** Lines of the class detail that still carry Hangul (the English mode translates the screen, not the data). */
const hangul = (page) => page.locator('.node-detail').evaluate((el) =>
  [...new Set(el.innerText.split('\n').map((l) => l.trim()).filter((l) => /[가-힣]/.test(l)))]
    .concat([...el.querySelectorAll('input, textarea')].map((x) => x.placeholder).filter((t) => /[가-힣]/.test(t || ''))))

async function english() {
  fs.mkdirSync(OUT, { recursive: true })
  const t0 = Date.now()
  const app = await launch()
  try {
    const { page, web } = await open(app)
    await tap(page, 'class:Shipment')
    await page.locator('.node-detail [data-testid="class-behaviors"] .behavior-item').first().waitFor({ timeout: 10000 })
    await sleep(800)
    const view = await hangul(page)
    check('en: the class detail and its behaviors have no Korean', view.length === 0, view)
    await page.screenshot({ path: path.join(OUT, 'en-01-class-behaviors-view.png') })
    await page.locator(`.node-detail .node-detail-header-actions button[title="${L.edit}"]`).click()
    await page.locator(`[data-testid="class-behaviors-edit"] .behavior-edit-row[data-behavior="late_inbound_shipments"] button[title="${L.here}"]`).click()
    const editor = page.locator('[data-testid="cypher-behavior-editor"]')
    await until('template loaded', async () => /MATCH \(sh:Shipment\)/.test(await editor.locator('textarea').inputValue()))
    await page.locator('[data-testid="cypher-behavior-save"]').click()
    await until('saved', async () => (await editor.locator('.behavior-msg').count()) && (await editor.locator('.behavior-msg').innerText()).length > 0)
    await sleep(500)
    const edit = await hangul(page)
    check('en: the edit form, the Cypher editor and its message have no Korean', edit.length === 0,
      { left: edit, message: await editor.locator('.behavior-msg').innerText() })
    await page.screenshot({ path: path.join(OUT, 'en-02-cypher-editor.png') })
    const withAction = []
    for (const cls of await cyEval(page, `return cy.nodes().map((n) => n.data('label'))`)) {
      const out = await api(web, 'GET', `/api/schema/classes/${cls}/actions`)
      if ((out.actions || []).length) withAction.push(cls)
    }
    await page.locator('.node-edit-actions .btn-cancel-node').first().click()
    await tap(page, `class:${withAction[0]}`)
    await until('action listed', async () => (await page.locator('.node-detail .behavior-item').count()) > 0)
    await sleep(500)
    const action = await hangul(page)
    check('en: an action summary has no Korean', action.length === 0, action)
  } finally {
    await app.close()
    if (process.platform === 'darwin') { try { execFileSync('security', ['delete-generic-password', '-s', `${KC} Safe Storage`], { stdio: 'ignore' }) } catch {} }
  }
  result.totalMs = Date.now() - t0
}

async function main() {
  if (EN) return english()
  fs.mkdirSync(OUT, { recursive: true })
  const t0 = Date.now()
  let app = await launch()
  let last = null
  try {
    let { page, web } = await open(app)
    page.on('dialog', (d) => d.accept())

    // ── 1. a person drags a node ──
    const start = await positions(page)
    const target = await cyEval(page, `
      const n = cy.getElementById('class:Supplier'); const r = n.renderedPosition()
      const box = cy.container().getBoundingClientRect()
      return { x: box.left + r.x, y: box.top + r.y, w: box.width, h: box.height, left: box.left, top: box.top }`)
    const dx = target.x + 170 < target.left + target.w - 40 ? 170 : -170
    const dy = target.y + 90 < target.top + target.h - 40 ? 90 : -90
    await page.mouse.move(target.x, target.y)
    await page.mouse.down()
    await page.mouse.move(target.x + dx, target.y + dy, { steps: 12 })
    await page.mouse.up()
    await sleep(600)
    const dragged = await positions(page)
    check('drag: Supplier moved, nothing else did', moved(start, dragged).join() === 'class:Supplier',
      { from: start['class:Supplier'], to: dragged['class:Supplier'] })
    const view = await viewport(page)
    await shot(page, '01-dragged')

    // ── 2. the schema changes: a class added the way the agent does (REST), a property added on screen ──
    await api(web, 'PUT', '/api/schema/classes', { name: 'Carrier', description: '운송사', properties: [{ name: 'carrier_id', type: 'string' }], schema_name: SCHEMA })
    await api(web, 'PUT', '/api/schema/relationships', { name: 'CARRIED_BY', from_class: 'Shipment', to_class: 'Carrier', description: '운송한 회사', properties: [], schema_name: SCHEMA })
    await tap(page, 'class:PurchaseOrder')
    await page.locator('.node-detail .node-detail-header-actions button[title="편집"]').click()
    await page.locator('.node-edit-form .node-edit-add-btn', { hasText: '+ 속성 추가' }).click()
    await page.locator('.node-edit-form .node-edit-prop-row .prop-input').last().fill('memo')
    await page.locator('.node-edit-form .node-edit-actions .btn-save-node', { hasText: /^저장$/ }).click()
    await until('Carrier drawn', () => cyEval(page, `return cy.getElementById('class:Carrier').length > 0`))
    await sleep(1200)
    const afterEdit = await positions(page)
    check('schema change: every node that was there is where it was', moved(dragged, afterEdit).length === 0,
      { moved: moved(dragged, afterEdit), nodes: Object.keys(dragged).length })
    const c = afterEdit['class:Carrier']
    const sh = afterEdit['class:Shipment']
    const nearest = Math.min(...Object.entries(afterEdit).filter(([id]) => id !== 'class:Carrier').map(([, p]) => Math.hypot(p.x - c.x, p.y - c.y)))
    check('schema change: the new class sits next to its neighbor, on free ground',
      Math.hypot(c.x - sh.x, c.y - sh.y) <= 400 && nearest >= 85, { carrier: c, shipment: sh, nearest: Math.round(nearest) })
    const view2 = await viewport(page)
    check('schema change: the screen did not jump (zoom and pan)',
      Math.abs(view2.zoom - view.zoom) < 1e-6 && Math.hypot(view2.pan.x - view.pan.x, view2.pan.y - view.pan.y) < TOL, { before: view, after: view2 })
    const poProps = await page.locator('.node-detail .node-section').first().innerText()
    check('schema change: the edited class still selected, with its new property', /PurchaseOrder/.test(await page.locator('.node-detail-label').innerText()) && /memo/.test(poProps))
    await shot(page, '02-after-schema-change')

    // ── 3. a class shows its behaviors: Cypher behavior and actions, in view ──
    const withActions = []
    const classNames = await cyEval(page, `return cy.nodes().map((n) => n.data('label'))`)
    for (const cls of classNames) {
      const out = await api(web, 'GET', `/api/schema/classes/${cls}/actions`)
      if ((out.actions || []).length) withActions.push({ cls, names: out.actions.map((a) => a.name) })
    }
    result.actions = withActions
    await tap(page, 'class:Shipment')
    const lib = page.locator('.node-detail [data-testid="class-behaviors"] .behavior-item[data-behavior="late_inbound_shipments"]')
    await lib.waitFor({ timeout: 10000 })
    const libText = await lib.innerText()
    check('view: Shipment lists its Cypher behavior, certified, with its parameter and golden question',
      /Cypher/.test(libText) && /인증/.test(libText) && /min_days/.test(libText), libText.replace(/\n/g, ' | '))
    await shot(page, '03-class-behaviors-view')
    check('the sample has actions to show', withActions.length > 0, withActions)
    const ac = withActions[0]
    await tap(page, `class:${ac.cls}`)
    await until('actions listed', async () => (await page.locator('.node-detail [data-testid="class-behaviors"] .behavior-item').count()) >= ac.names.length)
    const listed = await page.locator('.node-detail [data-testid="class-behaviors"] .behavior-item').evaluateAll((els) => els.map((e) => e.dataset.behavior))
    check(`view: ${ac.cls} lists its actions`, ac.names.every((n) => listed.includes(n)), { listed, expected: ac.names })

    // ── 4. and in edit: the list, a Cypher behavior edited in place ──
    await tap(page, 'class:Shipment')
    await page.locator('.node-detail .node-detail-header-actions button[title="편집"]').click()
    const rows = page.locator('[data-testid="class-behaviors-edit"] .behavior-edit-row')
    await rows.first().waitFor()
    check('edit: the behaviors are in the class edit form', (await rows.evaluateAll((els) => els.map((e) => e.dataset.behavior))).includes('late_inbound_shipments'))
    await page.locator('[data-testid="class-behaviors-edit"] .behavior-edit-row[data-behavior="late_inbound_shipments"] button[title="여기서 편집"]').click()
    const editor = page.locator('[data-testid="cypher-behavior-editor"]')
    await until('template loaded', async () => /MATCH \(sh:Shipment\)/.test(await editor.locator('textarea').inputValue()))
    const desc = '3일 넘게 늦은 입고 선적과 그 발주·협력사 (그래프에서 고침)'
    await editor.locator('input').nth(1).fill(desc)
    await shot(page, '04-cypher-editor')
    await page.locator('[data-testid="cypher-behavior-save"]').click()
    await until('saved', async () => /저장했습니다/.test(await editor.locator('.behavior-msg').innerText()))
    const saved = await api(web, 'GET', `/api/schema/classes/Shipment/behaviors/late_inbound_shipments?schema_name=${encodeURIComponent(SCHEMA)}`)
    check('edit: description saved, template untouched, still certified',
      saved.behavior.description === desc && /MATCH \(sh:Shipment\)/.test(saved.behavior.cypher_template) && saved.behavior.certified,
      { message: await editor.locator('.behavior-msg').innerText(), certified: saved.behavior.certified })

    // a new Cypher behavior, smoke-run on save, then deleted
    await page.locator('[data-testid="cypher-behavior-new"]').click()
    await editor.locator('input').nth(0).fill('shipment_total')
    await editor.locator('input').nth(1).fill('선적 건수')
    await editor.locator('textarea').fill('MATCH (n:Shipment) RETURN count(n) AS shipments')
    await page.locator('[data-testid="cypher-behavior-save"]').click()
    await until('new behavior saved', async () => /시험 실행을 통과/.test(await editor.locator('.behavior-msg').innerText()))
    await until('new behavior listed', async () => (await page.locator('[data-testid="class-behaviors-edit"] .behavior-edit-row[data-behavior="shipment_total"]').count()) === 1)
    check('edit: a new Cypher behavior is smoke-run and listed', true)
    await page.locator('[data-testid="class-behaviors-edit"] .behavior-edit-row[data-behavior="shipment_total"] button[title="삭제"]').click()
    await until('deleted', async () => (await page.locator('[data-testid="class-behaviors-edit"] .behavior-edit-row[data-behavior="shipment_total"]').count()) === 0)
    const gone = await api(web, 'GET', '/api/schema/classes/Shipment/behaviors/shipment_total')
    check('edit: deleting removes it from the store', Boolean(gone.error))
    const afterBehaviors = await positions(page)
    check('behavior edits: nothing moved', moved(afterEdit, afterBehaviors).length === 0, moved(afterEdit, afterBehaviors))
    await page.locator('.node-edit-actions .btn-cancel-node', { hasText: /^취소$/ }).click()

    // ── 5. rename: the renamed class keeps its place ──
    const carrierAt = afterBehaviors['class:Carrier']
    await tap(page, 'class:Carrier')
    await page.locator('.node-detail .node-detail-header-actions button[title="편집"]').click()
    await page.locator('.node-edit-form > input.node-edit-input').first().fill('Forwarder')
    await page.locator('.node-edit-form .node-edit-actions .btn-save-node', { hasText: /^저장$/ }).click()
    await until('renamed', () => cyEval(page, `return cy.getElementById('class:Forwarder').length > 0 && cy.getElementById('class:Carrier').length === 0`))
    await sleep(800)
    const renamed = await positions(page)
    const f = renamed['class:Forwarder']
    check('rename: the class keeps its place and stays selected',
      Math.hypot(f.x - carrierAt.x, f.y - carrierAt.y) <= TOL && /Forwarder/.test(await page.locator('.node-detail-label').innerText()), { carrier: carrierAt, forwarder: f })
    const others = Object.fromEntries(Object.entries(afterBehaviors).filter(([id]) => id !== 'class:Carrier'))
    check('rename: nothing else moved', moved(others, renamed).length === 0, moved(others, renamed))

    // ── 6. an action opens its editor (정보 tab, 액션, that action) ──
    await tap(page, `class:${ac.cls}`)
    await page.locator('.node-detail .node-detail-header-actions button[title="편집"]').click()
    await page.locator(`[data-testid="class-behaviors-edit"] .behavior-edit-row[data-behavior="${ac.names[0]}"] button[title="편집기에서 열기"]`).click()
    await until('action editor', async () => (await page.locator('.ds-panel .ds-tab.active').innerText()).includes('액션'))
    await until('the action is loaded', async () => (await page.locator('.ds-behavior-chip.active').innerText()).includes(ac.names[0]))
    check('action: ✎ opens the 정보 tab editor on that action', true, { cls: ac.cls, action: ac.names[0] })
    await shot(page, '05-action-editor')

    // ── 7. back to the graph (the panel was unmounted): the same drawing ──
    await page.locator('.right-tab-btn', { hasText: '그래프' }).click()
    await until('graph back', () => page.evaluate(() => document.querySelector('.cy-container')?.__cy?.nodes().length > 0))
    await sleep(800)
    const back = await positions(page)
    check('tab switch: every node where it was', moved(renamed, back).length === 0 && Object.keys(back).length === Object.keys(renamed).length,
      { moved: moved(renamed, back), nodes: Object.keys(back).length })
    last = back
  } finally {
    await app.close()
  }

  // ── 8. restart: the drawing comes back ──
  app = await launch()
  try {
    const { page } = await open(app)
    const again = await positions(page)
    check('restart: every node where it was', moved(last, again).length === 0 && Object.keys(again).length === Object.keys(last).length,
      { moved: moved(last, again), nodes: Object.keys(again).length })
    await shot(page, '06-after-restart')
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
    fs.writeFileSync(path.join(OUT, `graph-editing${EN ? '-en' : ''}-result.json`), JSON.stringify(result, null, 2))
    console.log(result.ok ? `S7${EN ? ' (en)' : ''} passed (${result.checks.length} checks)` : 'S7 FAILED')
    process.exit(result.ok ? 0 : 1)
  })
