// Records the "action buttons in ontology apps" demo for real, on a fresh data folder (the sample
// ontology — golden questions, golden commands and the actions they made — is seeded at first start):
//   brief      — the sample ontology's golden questions and golden commands
//   dashboard  — @mention → widget with an 「액션」 button → bar per supplier → pick a bar → drawer:
//                the action and its golden command, target from the pick → plan (policy: one allowed,
//                one denied) → a person approves → execute → the chart beside it changes → 취소 → back
//   code app   — the coding agent (Claude Code via cliagents) writes an app with a button per row →
//                the button opens og.js act(): plan → approve → execute → the list shows the result
//   DEMO_USER_DATA=<new folder> node record.js        (DEMO_CAPTURE_DIR to capture elsewhere)
//   DEMO_LANG=en DEMO_USER_DATA=<new folder> node record.js   English edition: the app in English mode
//     (ONTOLOGICAL_STUDIO_LANG=en, English sample set), English prompts and checks, output in capture-en/.
//     Same scenes; facts.json also lists any Korean left on screen per scene (`korean`, `missing`).
// Output: capture/*.png + capture/frames.json + capture/facts.json (what the screens said, for the narration).
// Every scene checks that the screen shows what the narration says; a failed check stops with capture/FAIL-*.png.
'use strict'
const path = require('path')
const fs = require('fs')
const ROOT = path.resolve(__dirname, '..', '..')
const { _electron: electron } = require(path.join(ROOT, 'node_modules', 'playwright-core'))
const neo4j = require(path.join(ROOT, 'node_modules', 'neo4j-driver'))

const HERE = __dirname
const EN = process.env.DEMO_LANG === 'en'
const L = (ko, en) => (EN ? en : ko) // what the script types or looks for, per language
const CAP = process.env.DEMO_CAPTURE_DIR || path.join(HERE, EN ? 'capture-en' : 'capture')
const UD = process.env.DEMO_USER_DATA
if (!UD) throw new Error('DEMO_USER_DATA must point at a (new) data folder')
fs.mkdirSync(UD, { recursive: true })
const SCHEMA = L('공급망 운영 (예제)', 'Supply Chain Operations (Sample)')
// the sample's golden question and golden command (English: i18n/GLOSSARY.md)
const GQ = L('Shenzhen Goldline PCB 의 미결 발주는 무엇인가?', "What are Shenzhen Goldline PCB's open purchase orders?")
const GC = L('Shenzhen Goldline PCB 의 미결 발주를 모두 보류해 줘 (사유: PCB 납땜 불량 조사)',
  "Put all of Shenzhen Goldline PCB's open purchase orders on hold (reason: investigating the PCB soldering defect)")

const sleep = (ms) => new Promise((r) => setTimeout(r, ms)) // Node timer, not the page's
const t0 = Date.now()
const log = (...a) => console.log(`[${((Date.now() - t0) / 1000).toFixed(1).padStart(6)}]`, ...a)

fs.rmSync(CAP, { recursive: true, force: true })
fs.mkdirSync(CAP, { recursive: true })
const frames = {}
const facts = {}
let seq = 0

async function main() {
  const env = { ...process.env, ONTOLOGY_LITE_USER_DATA: UD, ONTOLOGICAL_STUDIO_LANG: L('ko', 'en') }
  delete env.ELECTRON_RUN_AS_NODE
  // DEMO_APP: the installed build instead of this checkout; DEMO_SCALE: device scale of the pictures
  const flags = [...(process.env.DEMO_SCALE ? [`--force-device-scale-factor=${process.env.DEMO_SCALE}`] : []), ...(process.platform === 'linux' ? ['--no-sandbox'] : [])]
  const app = await electron.launch(process.env.DEMO_APP ? { executablePath: process.env.DEMO_APP, args: flags, env } : { args: [...flags, ROOT], cwd: ROOT, env })
  const shell = await app.firstWindow()
  let tab = null // the active tab's page (null = home)
  let driver = null

  // English edition: the Korean lines on screen and what the translator lacked (osI18n.missing), per scene
  const missing = new Set()
  const korean = async (scene) => {
    for (const p of [shell, ...(tab ? [tab] : [])]) {
      for (const fr of p.frames()) {
        const r = await fr.evaluate(() => ({
          lines: (document.body ? document.body.innerText : '').split('\n').filter((l) => /[가-힣]/.test(l)),
          missing: window.osI18n ? window.osI18n.missing() : [] })).catch(() => null)
        if (!r) continue
        r.missing.forEach((m) => missing.add(m))
        if (!r.lines.length) continue
        const k = facts.korean || (facts.korean = {})
        k[scene] = [...new Set([...(k[scene] || []), ...r.lines.map((l) => l.trim().slice(0, 200))])]
      }
    }
  }

  const snap = async (scene) => {
    if (EN) await korean(scene)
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
    if (ok) return log(`  ✓ ${what}`)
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
  /** Repeated frames while `busy()` holds — a time-lapse; returns the real seconds it took. */
  const lapse = async (scene, busy, everyMs, maxMs) => {
    const start = Date.now()
    let last = 0
    while (Date.now() - start < maxMs) {
      if (scene && Date.now() - last >= everyMs) { last = Date.now(); await snap(scene) }
      if (!(await busy())) break
      await sleep(1000)
    }
    return (Date.now() - start) / 1000
  }
  const until = async (what, fn, maxMs = 30000) => {
    const start = Date.now()
    while (Date.now() - start < maxMs) { if (await fn()) return true; await sleep(400) }
    throw new Error(`timed out: ${what}`)
  }
  const mention = async (p, typed) => {
    await p.keyboard.type(typed)
    await p.getByTestId('mention-popup').waitFor({ timeout: 5000 })
    await sleep(400)
    await p.keyboard.press('Enter')
  }
  const previewFrame = (p) => p.frames().find((f) => /\/apps\/app-[0-9a-f]+\//.test(f.url()))
  // English edition: the coding agent lays the app out differently each run; when the table sits below the fold,
  // bring the row of `id` into view — its table header at the top — and, if the cell holding `needle` (the button,
  // the priority) is cut off on the right of a sideways-scrolling table, scroll it in, but never past the id cell.
  const showRow = (fr, id, needle) => fr.evaluate(([id, needle]) => {
    const has = (el, t) => (el.innerText || '').toLowerCase().includes(t.toLowerCase())
    const rows = [...document.querySelectorAll('tr, li, .row, .card, article')].filter((r) => has(r, id) && has(r, needle))
    const row = rows[rows.length - 1]
    if (!row) return false
    const head = row.closest('table') && row.closest('table').querySelector('thead')
    ;(head || row).scrollIntoView({ block: 'start', inline: 'nearest' })
    window.scrollBy(0, -12)
    const leaves = [...row.querySelectorAll('button, span, td, div, a')].filter((e) => !e.querySelector('button, span, td, div, a'))
    const cell = leaves.find((e) => has(e, needle) && !has(e, id))
    const idCell = leaves.find((e) => has(e, id))
    let sc = row.parentElement
    while (sc && sc !== document.body && !(sc.scrollWidth > sc.clientWidth + 2 && /(auto|scroll)/.test(getComputedStyle(sc).overflowX))) sc = sc.parentElement
    if (!sc || sc === document.body) sc = document.scrollingElement
    sc.scrollLeft = 0
    if (cell) {
      const box = sc === document.scrollingElement ? { left: 0, right: window.innerWidth } : sc.getBoundingClientRect()
      const cut = cell.getBoundingClientRect().right - box.right
      const room = idCell ? idCell.getBoundingClientRect().left - box.left - 4 : cut + 8
      if (cut > 0) sc.scrollLeft = Math.max(0, Math.min(cut + 8, room))
    }
    return true
  }, [id, needle]).catch(() => false)
  const highlight = (p, sel, on = true) => p.evaluate(([s, on]) => {
    for (const el of document.querySelectorAll(s)) { el.style.outline = on ? '3px solid #18b6a0' : ''; el.style.outlineOffset = on ? '3px' : '' }
  }, [sel, on])
  // the business systems' own tables, read through the fabric (graph `sample`)
  const source = async (cypher) => {
    const s = driver.session({ database: 'sample' })
    try { return (await s.run(cypher)).records.map((r) => r.toObject()) } finally { await s.close() }
  }
  const poStatus = async () => Object.fromEntries((await source("MATCH (po:PurchaseOrder) WHERE po.supplier_id = 'S-KR-01' RETURN po.po_id AS po, po.status AS st")).map((r) => [r.po, r.st]))
  const shipPriority = async (no) => ((await source(`MATCH (s:Shipment) WHERE s.shipment_no = '${no}' RETURN s.priority AS p`))[0] || {}).p
  /** The board's bar chart: the S-KR-01 bars, their series names (statuses) and a point inside one. */
  const barInfo = (b, cat) => b.evaluate((cat) => {
    const host = document.querySelector('[data-testid="widget-PurchaseOrder"] .echart-host'); const c = host && host.__chart
    if (!c) return null
    const opt = c.getOption(); const cats = (opt.xAxis && opt.xAxis[0] && opt.xAxis[0].data) || []
    const i = cats.indexOf(cat)
    const val = (d) => (d && typeof d === 'object' ? d.value : d)
    const series = opt.series.map((s, k) => ({ k, name: s.name, v: i >= 0 && s.data ? val(s.data[i]) : null })).filter((s) => s.v)
    if (!series.length) return { cats, series }
    const lay = c.getModel().getSeriesByIndex(series[0].k).getData().getItemLayout(i)
    const r = host.getBoundingClientRect()
    return { cats, series, x: r.left + lay.x + lay.width / 2, y: r.top + lay.y + lay.height / 2 }
  }, cat)

  try {
    while (!shell.url().includes('/lite-shell/')) await sleep(200)
    await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows()[0].setContentSize(1280, 720))
    await shell.locator('#rows tr', { hasText: SCHEMA }).first().waitFor({ timeout: 300000 })
    if (await shell.evaluate(() => document.documentElement.dataset.theme) !== 'dark') await shell.locator('#btn-theme').click()
    const status = await shell.evaluate(async () => (await fetch('/app/status')).json())
    const sec = JSON.parse(fs.readFileSync(path.join(UD, 'secrets.json'), 'utf8'))
    driver = neo4j.driver(`bolt://127.0.0.1:${status.ports.bolt}`, neo4j.auth.basic('og', sec.pgPassword))
    const po0 = await poStatus()
    if (po0['PO-003'] !== 'CLOSED' || po0['PO-008'] !== 'OPEN') throw new Error(`S-KR-01 orders must start CLOSED/OPEN: ${JSON.stringify(po0)}`)
    await sleep(1500)
    log('shell ready')

    // 1 — home
    await check(1, 'sample ontology in recent items', (await shell.locator('#rows tr', { hasText: SCHEMA }).count()) > 0)
    await snap(1)

    // 2 — the brief: golden questions (to answer) and golden commands (to do)
    tab = await openCard(L('온톨로지 구축', 'Build Ontology'), 'view=build')
    const build = tab
    await build.locator('.datasource-chip', { hasText: 'sample-erp' }).first().click(); await sleep(700)
    await build.locator('.btn-step-next').click(); await sleep(1000)
    const sel = build.locator('select').filter({ has: build.locator('option', { hasText: SCHEMA }) }).first()
    await sel.selectOption(await sel.locator('option', { hasText: SCHEMA }).first().getAttribute('value'))
    await sleep(800)
    await build.locator('.btn-step-next').click()
    await until('brief loaded', () => build.evaluate((c) => [...document.querySelectorAll('input')].some((x) => x.value === c), GC))
    await sleep(800)
    await build.evaluate(([q, c]) => {
      const qi = [...document.querySelectorAll('input')].find((x) => x.value === q)
      const ci = [...document.querySelectorAll('input')].find((x) => x.value === c)
      for (const el of [qi, ci]) { el.style.outline = '3px solid #18b6a0'; el.style.outlineOffset = '2px' }
      qi.scrollIntoView({ block: 'start' }); window.scrollBy(0, -60)
    }, [GQ, GC])
    await sleep(800)
    facts.brief = (await build.locator('body').innerText()).replace(/\s+/g, ' ').slice(0, 1500)
    await check(2, 'golden question and golden command in the brief', facts.brief.includes('Golden') || facts.brief.includes('골든'))
    await snap(2)
    await build.evaluate((gc) => { const c = [...document.querySelectorAll('input')].find((x) => x.value === gc); c && c.scrollIntoView({ block: 'center' }) }, GC)
    await sleep(800)
    await snap(2)

    // 3 — the app maker: golden questions as examples, @PurchaseOrder
    const b = await openCard(L('온톨로지 앱', 'Ontology Apps'), 'view=board'); tab = b
    b.on('dialog', (d) => d.accept()) // 취소 asks "이 실행을 취소할까요?"
    await b.getByTestId('app-maker').waitFor({ timeout: 20000 })
    await b.getByTestId('tree-PurchaseOrder').waitFor({ timeout: 20000 })
    await check(3, 'golden questions as examples', (await b.locator('.am-ex').count()) > 0)
    await b.getByTestId('app-name').fill(L('발주 조치판', 'Purchase Order Actions'))
    await b.getByTestId('app-prompt').click()
    await mention(b, '@Purch')
    await b.keyboard.type(' ')
    await mention(b, '@Shipm')
    await sleep(600)
    await snap(3)

    // 4 — the widget comes with an 「액션」 button (the class has a published action)
    await b.getByTestId('app-make').click()
    await until('widgets', async () => (await b.locator('.grid-stack-item').count()) >= 2)
    await sleep(3000)
    const actBtn = b.getByTestId('actions-PurchaseOrder')
    await check(4, 'action buttons on both widgets', (await actBtn.count()) === 1 && L(/액션 1/, /Actions 1/).test(await actBtn.innerText()) && (await b.getByTestId('actions-Shipment').count()) === 1)
    await highlight(b, '.widget-act')
    await snap(4)
    await highlight(b, '.widget-act', false)

    // 5 — bars per supplier, split by status; pick S-KR-01
    await b.locator('[data-testid="widget-PurchaseOrder"] .widget-title').click(); await sleep(1000)
    const selWith = (txt) => b.locator('.br-inspector select').filter({ has: b.locator(`option:text-is("${txt}")`) })
    await selWith('bar').first().selectOption('bar'); await sleep(1800)
    const axes = b.locator('.br-inspector select').filter({ has: b.locator('option', { hasText: 'supplier_id' }) })
    await axes.first().selectOption(await axes.first().locator('option', { hasText: 'supplier_id' }).getAttribute('value')); await sleep(1800)
    const met = b.locator('.br-inspector select').filter({ has: b.locator('option', { hasText: L('건수', '(count)') }) })
    if (await met.count()) { await met.first().selectOption({ label: 'amount_usd' }); await sleep(1200) }
    await selWith('sum').first().selectOption('sum'); await sleep(2500)
    let bar = await barInfo(b, 'S-KR-01')
    facts.barsBefore = bar.series
    await check(5, `S-KR-01 bars OPEN+CLOSED ${JSON.stringify(bar.series)}`, bar.series.map((s) => s.name).sort().join() === 'CLOSED,OPEN')
    await snap(5)
    await b.mouse.click(bar.x, bar.y)
    await until('selection', async () => L(/S-KR-01 선택|선택\s*S-KR-01/, /Selected S-KR-01|Select\s*S-KR-01/).test(await b.locator('.board-main').innerText()))
    await sleep(2000)
    await snap(5)

    // 6 — the drawer: the action, the golden command it came from, the target from the pick
    await actBtn.click()
    await b.getByTestId('widget-actions').waitFor()
    await b.getByTestId('wa-gc-holdPurchaseOrder').waitFor({ timeout: 10000 })
    const drawer = await b.getByTestId('widget-actions').innerText()
    await check(6, 'target prefilled from the pick', /supplier_id = S-KR-01/.test(drawer))
    await b.getByTestId('wa-param-reason').click()
    await b.keyboard.type(L('협력사 납기 재협의', 'Renegotiating delivery dates with the supplier'))
    await sleep(800)
    await snap(6)

    // 7 — the plan: the policy decides per order
    await b.getByTestId('wa-plan').click()
    await b.getByTestId('kinetic-plan-card').waitFor({ timeout: 30000 })
    await sleep(1500)
    const plan = (await b.getByTestId('kinetic-plan-card').innerText()).replace(/\s+/g, ' ')
    facts.plan = plan.slice(0, 600)
    await check(7, 'PO-008 allowed, PO-003 denied, needs approval', (EN ? /Allowed 1\b/i.test(plan) && /denied 1\b/i.test(plan) && /approval/i.test(plan)
      : /허용 1건/.test(plan) && /거부 1건/.test(plan) && /승인 필요/.test(plan)) && /PO-008/.test(plan) && /PO-003/.test(plan))
    await check(7, 'source not changed yet', (await poStatus())['PO-008'] === 'OPEN')
    await snap(7)

    // 8 — a person approves, then runs it; the chart beside the drawer changes
    await b.getByTestId('kinetic-approve').click()
    await b.getByTestId('kinetic-execute').waitFor({ timeout: 15000 })
    await sleep(800)
    await snap(8)
    await b.getByTestId('kinetic-execute').click()
    await until('run done', async () => { const t = await b.getByTestId('kinetic-run-status').innerText().catch(() => ''); return t && t !== '실행 중' && t !== 'Running' })
    facts.run = await b.getByTestId('kinetic-run-status').innerText()
    await check(8, `run succeeded (${facts.run})`, facts.run === L('성공', 'Succeeded'))
    await until('source ON_HOLD', async () => (await poStatus())['PO-008'] === 'ON_HOLD')
    await until('chart shows ON_HOLD', async () => ((await barInfo(b, 'S-KR-01')) || { series: [] }).series.some((s) => s.name === 'ON_HOLD'), 20000)
    await sleep(1500)
    facts.barsAfter = (await barInfo(b, 'S-KR-01')).series
    facts.poAfter = await poStatus()
    await snap(8)

    // 9 — 취소: compensation puts it back
    await b.getByTestId('kinetic-compensate').click()
    await until('compensated', async () => L(/보상|취소/, /Compensat|Cancel/).test(await b.getByTestId('kinetic-run-status').innerText().catch(() => '')))
    await until('source OPEN', async () => (await poStatus())['PO-008'] === 'OPEN')
    await until('chart back', async () => !((await barInfo(b, 'S-KR-01')) || { series: [{ name: 'ON_HOLD' }] }).series.some((s) => s.name === 'ON_HOLD'), 20000)
    await sleep(1500)
    facts.cancel = await b.getByTestId('kinetic-run-status').innerText()
    facts.poCancel = await poStatus()
    await b.getByTestId('kinetic-compensations').scrollIntoViewIfNeeded().catch(() => {})
    await snap(9)
    await b.getByTestId('wa-close').click(); await sleep(800)

    // 10 — code mode: an app with a button per row
    await b.getByTestId('board-back').click()
    await b.getByTestId('app-maker').waitFor({ timeout: 20000 }); await sleep(1500)
    await b.getByTestId('app-mode-code').click()
    await b.getByTestId('app-name').fill(L('지연 선적 조치', 'Late Shipment Actions'))
    await b.getByTestId('app-prompt').click()
    await b.keyboard.type(L('3일 넘게 늦어진 ', 'Show each '))
    await mention(b, '@Shipm')
    await b.keyboard.type(L(' 을 지연일이 큰 순으로 협력사·발주 번호·처리 우선순위와 함께 보여 주고, 행마다 긴급 처리 버튼을 달아 줘',
      'that is more than 3 days late, most days late first, with its supplier, purchase order number and handling priority, and put an Expedite button on each row'))
    await sleep(800)
    await check(10, 'code mode on', (await b.getByTestId('app-make').innerText()).includes(L('코드로', 'as code')))
    await snap(10)

    // 11 — the coding agent at work (time-lapse)
    await b.getByTestId('app-make').click()
    await b.getByTestId('codeapp-view').waitFor({ timeout: 30000 })
    await sleep(8000)
    const buildSec = await lapse(11, async () => (await b.getByTestId('codeapp-running').count()) > 0, 20000, 20 * 60 * 1000)
    frames[11].real_sec = buildSec
    facts.buildSec = buildSec
    const state = await b.getByTestId('codeapp-state').innerText().catch(() => '')
    await check(11, `built: ${state}`, L(/완료/, /Done/).test(state))
    facts.thread = (await b.getByTestId('codeapp-thread').innerText()).slice(-3000)

    // 12 — the app: a button per row
    await sleep(5000)
    let fr = previewFrame(b)
    facts.preview = (await fr.locator('body').innerText()).replace(/\s+/g, ' ').slice(0, 2000)
    const URGENT_BTN = L('긴급', 'Expedite')
    const rowBtn = fr.locator('button', { hasText: URGENT_BTN })
    await check(12, `rows with ${URGENT_BTN} buttons (${await rowBtn.count()})`, (await rowBtn.count()) >= 2 && /SHP-0[23]/.test(facts.preview))
    if (EN && await showRow(fr, 'SHP-03', URGENT_BTN)) await sleep(800)
    await snap(12)

    // 13 — press it for SHP-03: og.js act() — the golden command, the target, then the plan
    const row = fr.locator('tr, li, .row, .card, article').filter({ hasText: 'SHP-03' }).filter({ has: fr.locator('button', { hasText: URGENT_BTN }) }).last()
    await row.locator('button', { hasText: URGENT_BTN }).first().click()
    await fr.locator('.og-act [data-do=plan]').waitFor({ timeout: 10000 })
    await until('action loaded', async () => !(await fr.locator('.og-act [data-do=plan]').isDisabled()))
    const reason = fr.locator('.og-act input[data-param=reason]')
    if ((await reason.count()) && !(await reason.inputValue())) { await reason.click(); await fr.locator('.og-act input[data-param=reason]').pressSequentially(L('통관 지연으로 생산 차질 우려', 'Customs delay puts production at risk')) }
    await sleep(800)
    facts.actForm = (await fr.locator('.og-act').innerText()).replace(/\s+/g, ' ')
    await check(13, 'dialog shows the golden command', /Golden Command/.test(facts.actForm))
    await snap(13)
    await fr.locator('.og-act [data-do=plan]').click()
    await fr.locator('.og-act [data-do=approve]').waitFor({ timeout: 30000 })
    await sleep(800)
    const appPlan = (await fr.locator('.og-act').innerText()).replace(/\s+/g, ' ')
    await check(13, 'plan for SHP-03 waits for approval', /SHP-03/.test(appPlan) && L(/승인 대기/, /Awaiting approval/).test(appPlan))
    await snap(13)

    // 14 — approve, run: WMS and ERP steps
    await fr.locator('.og-act [data-do=approve]').click()
    await fr.locator('.og-act [data-do=execute]').waitFor({ timeout: 15000 })
    await fr.locator('.og-act [data-do=execute]').click()
    await fr.locator('.og-act [data-do=cancel]').waitFor({ timeout: 60000 })
    await sleep(800)
    facts.appRun = (await fr.locator('.og-act').innerText()).replace(/\s+/g, ' ')
    await check(14, 'run succeeded with both steps', L(/성공/, /Succeeded/).test(facts.appRun) && /wms ✓/.test(facts.appRun) && /erp ✓/.test(facts.appRun))
    await check(14, 'WMS priority URGENT at the source', (await shipPriority('SHP-03')) === 'URGENT')
    await snap(14)

    // 15 — close: the app reads again and shows the new priority
    await fr.locator('.og-act [data-do=close]').first().click()
    await until('list shows URGENT', async () => L(/SHP-03[^]*URGENT|URGENT[^]*SHP-03|긴급/, /SHP-03[^]*URGENT|URGENT[^]*SHP-03|SHP-03[^]*Urgent/).test((await fr.locator('body').innerText())), 20000)
    await sleep(2500)
    facts.preview2 = (await fr.locator('body').innerText()).replace(/\s+/g, ' ').slice(0, 2000)
    await check(15, 'URGENT shown in the app', L(/URGENT/, /URGENT|Urgent/).test(facts.preview2))
    if (EN && await showRow(fr, 'SHP-03', 'urgent')) await sleep(800)
    await snap(15)

    // 16 — the code: one SDK call
    await b.getByTestId('codeapp-tab-files').click(); await sleep(2000)
    const files = await b.locator('.ca-flist li').allInnerTexts()
    let code = await b.getByTestId('codeapp-code').innerText()
    if (!/act\(/.test(code)) {
      for (const f of files) {
        await b.locator('.ca-flist li', { hasText: f.split(/\s/)[0] }).first().click(); await sleep(800)
        code = await b.getByTestId('codeapp-code').innerText()
        if (/act\(/.test(code)) break
      }
    }
    facts.files = files
    await check(16, 'app code calls act()', /\bact\(/.test(code) && /og\.js/.test(code))
    await b.getByTestId('codeapp-code').evaluate((el) => {
      const i = el.innerText.indexOf('act(')
      if (i < 0) return
      const lines = el.innerText.slice(0, i).split('\n').length
      el.scrollTop = Math.max(0, (lines - 6) * 18)
      const sc = el.closest('.ca-code, pre') || el; sc.scrollTop = Math.max(0, (lines - 6) * 18)
    })
    await sleep(800)
    await snap(16)
    await b.getByTestId('codeapp-tab-preview').click(); await sleep(1500)
    await snap(17)

    fs.writeFileSync(path.join(CAP, 'frames.json'), JSON.stringify(frames, null, 1))
    fs.writeFileSync(path.join(CAP, 'facts.json'), JSON.stringify(facts, null, 1))
    if (EN) log('Korean on screen:', Object.entries(facts.korean || {}).map(([k, v]) => `${k}:${v.length}`).join(' ') || 'none', '· missing:', missing.size)
    log('done', Object.entries(frames).map(([k, v]) => `${k}:${v.frames.length}`).join(' '))
  } finally {
    if (EN) facts.missing = [...missing]
    fs.writeFileSync(path.join(CAP, 'facts.json'), JSON.stringify(facts, null, 1))
    if (driver) await driver.close().catch(() => {})
    await app.close()
  }
}

main().catch((e) => { console.error(e); process.exit(1) })
