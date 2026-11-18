// Records the golden-command demo for real: a golden command with no action yet → the build agent
// makes the action from a registered system's API and verifies it → ask, plan, approve, execute →
// the change seen in the source through the fabric → cancel (compensation).
//   DEMO_USER_DATA=<empty folder> node record.js        (DEMO_CAPTURE_DIR to capture elsewhere)
//   DEMO_LANG=en …   the app in English mode (ONTOLOGICAL_STUDIO_LANG=en, English sample set), English
//                    prompts and checks → capture-en/ (same scenes as the Korean recording)
// The agent is the app's default (Claude Code via cliagents). The sample ontology comes with all
// three actions; before recording, 「발주 보류」(PurchaseOrder.holdPurchaseOrder) is removed through
// Studio's API so that the build makes it again from its golden command — that is what is shown.
// Output: capture/*.png + capture/frames.json. Every scene checks that the screen (and the systems
// behind it) show what the narration says; a failed check stops the run with capture/FAIL-*.png.
'use strict'
const path = require('path')
const fs = require('fs')
const ROOT = path.resolve(__dirname, '..', '..')
const { _electron: electron } = require(path.join(ROOT, 'node_modules', 'playwright-core'))
const neo4j = require(path.join(ROOT, 'node_modules', 'neo4j-driver'))

const HERE = __dirname
const EN = process.env.DEMO_LANG === 'en'
const CAP = process.env.DEMO_CAPTURE_DIR || path.join(HERE, EN ? 'capture-en' : 'capture')
const UD = process.env.DEMO_USER_DATA
if (!UD) throw new Error('DEMO_USER_DATA must point at a (new) data folder')
fs.mkdirSync(UD, { recursive: true })
// English: the English sample set's names and golden commands (i18n/GLOSSARY.md)
const SCHEMA = EN ? 'Supply Chain Operations (Sample)' : '공급망 운영 (예제)'
const COMMAND = EN
  ? "Put all of Shenzhen Goldline PCB's open purchase orders on hold (reason: investigating the PCB soldering defect)"
  : 'Shenzhen Goldline PCB 의 미결 발주를 모두 보류해 줘 (사유: PCB 납땜 불량 조사)'
const QUESTION = EN ? "What are Shenzhen Goldline PCB's open purchase orders?" : 'Shenzhen Goldline PCB 의 미결 발주는 무엇이야?'
const EXECUTE = EN ? 'Approved. Please execute it.' : '승인했어. 실행해 줘.'
const CANCEL = EN ? 'Cancel the purchase order hold you just placed (reason: investigation complete)' : '방금 한 발주 보류를 취소해 줘 (사유: 조사 완료)'
// on-screen text the script clicks or checks (English: ko-en.json's words)
const L = EN
  ? { systems: 'Systems', build: 'Build Ontology', act: 'Ask & Act', ds: 'Data Sources',
      erp: 'Purchasing ERP', sysNames: ['Purchasing ERP', 'Logistics WMS', 'Customer CRM'],
      ops6: /APIs \(operations\): 6/, oneSystem: /Systems: 1|sample-erp/, start: 'Start building with this brief',
      allowed2: /Allowed\s*2\b/, awaiting: /Awaiting approval/, approved: /Approved/, succeeded: 'Succeeded' }
  : { systems: '시스템 등록', build: '온톨로지 구축', act: '질의·액션', ds: '데이터소스',
      erp: '구매 ERP', sysNames: ['구매 ERP', '물류 WMS', '고객 CRM'],
      ops6: /API \(operation\) 6개/, oneSystem: /시스템 1개|sample-erp/, start: '이 브리프로 구축 시작',
      allowed2: /허용 2건/, awaiting: /승인 대기/, approved: /승인됨/, succeeded: '성공' }

const sleep = (ms) => new Promise((r) => setTimeout(r, ms)) // Node timer, not the page's
const t0 = Date.now()
const log = (...a) => console.log(`[${((Date.now() - t0) / 1000).toFixed(1).padStart(6)}]`, ...a)

fs.rmSync(CAP, { recursive: true, force: true })
fs.mkdirSync(CAP, { recursive: true })
const frames = {}
let seq = 0

async function main() {
  const env = { ...process.env, ONTOLOGY_LITE_USER_DATA: UD, ONTOLOGICAL_STUDIO_LANG: EN ? 'en' : 'ko' }
  delete env.ELECTRON_RUN_AS_NODE
  // DEMO_APP: the installed build instead of this checkout; DEMO_SCALE: device scale of the pictures
  const flags = [...(process.env.DEMO_SCALE ? [`--force-device-scale-factor=${process.env.DEMO_SCALE}`] : []), ...(process.platform === 'linux' ? ['--no-sandbox'] : [])]
  const app = await electron.launch(process.env.DEMO_APP ? { executablePath: process.env.DEMO_APP, args: flags, env } : { args: [...flags, ROOT], cwd: ROOT, env })
  const shell = await app.firstWindow()
  let tab = null // the active tab's page (null = home)
  const pages = {} // tab title → page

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
    if (ok) return log(`  ✓ ${what}`)
    await (tab || shell).screenshot({ path: path.join(CAP, `FAIL-${scene}.png`) }).catch(() => {})
    throw new Error(`scene ${scene}: ${what}`)
  }
  const api = (m, u, b) => shell.evaluate(async ([m, u, b]) => {
    const r = await fetch(u, { method: m, headers: { 'content-type': 'application/json' }, body: b ? JSON.stringify(b) : undefined })
    return { status: r.status, body: await r.json().catch(() => null) }
  }, [m, u, b])
  const openCard = async (title, urlPart) => {
    const before = new Set(app.windows())
    await shell.locator('.tab.home').click()
    await shell.locator('.card').filter({ has: shell.locator('.card-title', { hasText: title }) }).first().click()
    for (let i = 0; i < 150; i++) {
      const p = app.windows().find((x) => !before.has(x) && x.url().includes(urlPart))
      if (p) { await p.waitForLoadState('networkidle'); await sleep(1500); pages[title] = p; return p }
      await sleep(200)
    }
    throw new Error(`no tab for ${title}`)
  }
  const switchTo = async (title) => {
    await shell.locator('.tab', { hasText: title }).first().click()
    await sleep(1000)
    tab = pages[title]
  }
  const waitIdle = async (p, scene, everyMs, maxMs) => {
    const start = Date.now()
    let last = 0
    await sleep(3000)
    while (Date.now() - start < maxMs) {
      if (scene && Date.now() - last >= everyMs) { last = Date.now(); await snap(scene) }
      if (!(await p.locator('.btn-stop').count())) break
      await sleep(1000)
    }
    return (Date.now() - start) / 1000
  }
  const send = async (p, text) => {
    await p.locator('textarea').last().fill(text)
    await sleep(500)
    await p.locator('.btn-send').click()
  }
  const lastReply = (p) => p.evaluate(() => [...document.querySelectorAll('.msg-assistant')].pop()?.innerText || '')
  const holdAction = async () => {
    const r = await api('GET', '/api/schema/classes/PurchaseOrder/actions')
    return ((r.body && r.body.actions) || []).find((a) => a.name === 'holdPurchaseOrder') || null
  }
  // the ERP's own table, read through the fabric (graph `sample`, virtual node over erp.purchase_order)
  let driver = null
  const poStatus = async () => {
    const s = driver.session({ database: 'sample' })
    try {
      const r = await s.run("MATCH (po:PurchaseOrder) WHERE po.supplier_id = 'S-CN-01' RETURN po.po_id AS po, po.status AS status ORDER BY po")
      return Object.fromEntries(r.records.map((x) => [x.get('po'), x.get('status')]))
    } finally { await s.close() }
  }

  try {
    while (!shell.url().includes('/lite-shell/')) await sleep(200)
    await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows()[0].setContentSize(1280, 720))
    await shell.locator('#rows tr').first().waitFor({ timeout: 30000 })
    const status = await api('GET', '/app/status')
    const sec = JSON.parse(fs.readFileSync(path.join(UD, 'secrets.json'), 'utf8'))
    driver = neo4j.driver(`bolt://127.0.0.1:${status.body.ports.bolt}`, neo4j.auth.basic('og', sec.pgPassword))

    // ── preparation (not recorded): take 「발주 보류」 out so that the build makes it again ──
    const sch = (await api('GET', '/api/schemas')).body.schemas.find((s) => s.name === SCHEMA)
    if (!sch) throw new Error('sample ontology missing — first start did not seed it')
    if (await holdAction()) {
      await api('DELETE', `/api/schema/classes/PurchaseOrder/actions/holdPurchaseOrder?schema_name=${encodeURIComponent(SCHEMA)}`)
      const pub = await api('POST', `/api/schema/${sch.id}/publish`)
      log('prep: holdPurchaseOrder removed, republished', pub.body && pub.body.status)
    }
    const before = await poStatus()
    if (before['PO-001'] !== 'OPEN' || before['PO-002'] !== 'OPEN') throw new Error(`PO-001/002 must start OPEN: ${JSON.stringify(before)}`)
    await sleep(1500)
    log('shell ready')

    // 1 — home
    await check(1, 'sample ontology in the recent list', (await shell.locator('#rows tr', { hasText: SCHEMA }).count()) > 0)
    await snap(1)

    // 2 — the registered systems, then 구매 ERP's operations and auth
    tab = await openCard(L.systems, 'view=systems')
    const sysText = await tab.locator('body').innerText()
    await check(2, 'three sample systems listed', L.sysNames.every((t) => sysText.includes(t)))
    await snap(2)
    await tab.getByText(L.erp, { exact: false }).first().click()
    await sleep(1500)
    const erpText = await tab.locator('body').innerText()
    await check(2, 'ERP detail: 6 operations, hold/release, API key auth',
      L.ops6.test(erpText) && erpText.includes('holdPurchaseOrder') && erpText.includes('releasePurchaseOrder') && erpText.includes('X-API-Key'))
    await snap(2)

    // 3 — build: the system as the source
    tab = await openCard(L.build, 'view=build')
    const build = tab
    await build.locator('.datasource-chip', { hasText: 'sample-erp' }).first().click()
    await sleep(700)
    await check(3, 'sample-erp selected', L.oneSystem.test(await build.locator('body').innerText()))
    await snap(3)

    // 4 — the existing ontology as the target
    await build.locator('.btn-step-next').click(); await sleep(1000)
    const sel = build.locator('select').filter({ has: build.locator('option', { hasText: SCHEMA }) }).first()
    await sel.selectOption(await sel.locator('option', { hasText: SCHEMA }).first().getAttribute('value'))
    await sleep(800)
    await snap(4)

    // 5 — the brief: golden questions and golden commands; the hold command has no action yet
    await build.locator('.btn-step-next').click()
    for (let i = 0; i < 30; i++) {
      if (await build.evaluate((c) => [...document.querySelectorAll('input')].some((x) => x.value === c), COMMAND)) break
      await sleep(500)
    }
    await sleep(800)
    await build.evaluate((c) => {
      const el = [...document.querySelectorAll('input')].find((x) => x.value === c)
      el.scrollIntoView({ block: 'center' })
      el.style.outline = '2px solid #18b6a0'; el.style.outlineOffset = '2px'
    }, COMMAND)
    await sleep(600)
    await check(5, 'hold command in the brief, no action for it yet', !(await holdAction()))
    await snap(5)
    await build.evaluate((c) => { const el = [...document.querySelectorAll('input')].find((x) => x.value === c); el.style.outline = '' }, COMMAND)

    // 6–7 — the build, for real: frames every 6 s, split in two halves afterwards
    await build.getByRole('button', { name: L.start }).click()
    log('build started')
    const buildSec = await waitIdle(build, 'build', 6000, 25 * 60 * 1000)
    log(`build finished in ${buildSec.toFixed(0)} s`)
    const bf = frames.build.frames
    const half = Math.ceil(bf.length / 2)
    frames[6] = { frames: bf.slice(0, half), real_sec: buildSec * half / bf.length, real_offset: 0 }
    frames[7] = { frames: bf.slice(half), real_sec: buildSec * (bf.length - half) / bf.length, real_offset: buildSec * half / bf.length }
    delete frames.build
    await sleep(2500)
    const act = await holdAction()
    await check(7, 'holdPurchaseOrder created', !!act)
    const step = (act.steps || [])[0] || {}
    await check(7, `step ERP holdPurchaseOrder, compensation releasePurchaseOrder (${step.operation_id} / ${step.compensation && step.compensation.operation_id})`,
      step.operation_id === 'holdPurchaseOrder' && step.compensation && step.compensation.operation_id === 'releasePurchaseOrder')
    const pol = JSON.stringify(act.policy || [])
    await check(7, `policy: scm_operator, OPEN orders only (${pol})`, pol.includes('scm_operator') && /OPEN/.test(pol))

    // 8 — verified by dry-run: 2 targets, needs approval; the report's golden command table
    const vs = act.verify_summary || {}
    await check(8, `dry-run verified: ${vs.allowed} targets, approval ${vs.requires_approval}`, !!act.verified_at && vs.allowed === 2 && vs.requires_approval === true)
    const reportOk = await build.evaluate(() => {
      const msg = [...document.querySelectorAll('.msg-assistant')].pop()
      const head = msg && [...msg.querySelectorAll('*')].find((e) => e.childElementCount === 0 && /Golden Command/.test(e.textContent))
      if (!head) return false
      head.scrollIntoView({ block: 'start' })
      return true
    })
    await check(8, 'report shows the golden command table', reportOk)
    await sleep(800)
    await snap(8)

    // 9 — ask in a new tab
    tab = await openCard(L.act, 'view=act')
    const actTab = tab
    await actTab.locator('textarea').last().fill(QUESTION)
    await sleep(700)
    await snap(9)
    await actTab.locator('.btn-send').click()
    const askSec = await waitIdle(actTab, 9, 4000, 8 * 60 * 1000)
    frames[9].real_sec = askSec
    await sleep(2000)
    const answer = await lastReply(actTab)
    fs.writeFileSync(path.join(CAP, 'answer.txt'), answer)
    await check(9, 'answer names PO-001 and PO-002', answer.includes('PO-001') && answer.includes('PO-002'))
    await actTab.locator('.msg-assistant').last().scrollIntoViewIfNeeded()
    await snap(9)

    // 10 — the golden command: a plan that waits for a person
    await send(actTab, COMMAND)
    const planSec = await waitIdle(actTab, null, 0, 8 * 60 * 1000)
    log(`planned in ${planSec.toFixed(0)} s`)
    await sleep(1500)
    const card = actTab.locator('[data-testid=kinetic-plan-card]').last()
    await check(10, 'plan card shown', (await card.count()) > 0)
    const cardText = await card.innerText()
    await check(10, 'plan: holdPurchaseOrder, 2 allowed, awaiting approval',
      cardText.includes('holdPurchaseOrder') && L.allowed2.test(cardText) && L.awaiting.test(cardText))
    await card.scrollIntoViewIfNeeded()
    await sleep(600)
    await snap(10)
    const same = await poStatus()
    await check(10, 'nothing changed yet', same['PO-001'] === 'OPEN' && same['PO-002'] === 'OPEN')

    // 11 — approve (a person), then ask to run it
    await actTab.locator('[data-testid=kinetic-approve]').last().click()
    await sleep(2000)
    await check(11, 'plan approved', L.approved.test(await card.innerText()))
    await snap(11)
    await send(actTab, EXECUTE)
    const runSec = await waitIdle(actTab, null, 0, 8 * 60 * 1000)
    log(`executed in ${runSec.toFixed(0)} s`)
    await sleep(2000)
    const runStatus = await actTab.locator('[data-testid=kinetic-run-status]').last().innerText().catch(() => '')
    await check(11, `run status ${L.succeeded} (${runStatus})`, runStatus.includes(L.succeeded))
    await actTab.locator('[data-testid=kinetic-run]').last().scrollIntoViewIfNeeded()
    await sleep(600)
    await snap(11)

    // 12 — the ERP's table through the fabric
    const after = await poStatus()
    await check(12, `ERP: PO-001/002 ON_HOLD (${JSON.stringify(after)})`, after['PO-001'] === 'ON_HOLD' && after['PO-002'] === 'ON_HOLD')
    tab = await openCard(L.ds, 'view=datasources')
    const ds = tab
    await ds.locator('.fds-ds', { hasText: 'erp' }).first().click(); await sleep(800)
    await ds.locator('.fds-table', { hasText: 'purchase_order' }).first().click()
    await ds.locator('.fds-rows').waitFor({ timeout: 15000 }); await sleep(1500)
    const previewText = await ds.locator('.fds-rows').innerText()
    await check(12, 'preview shows ON_HOLD', (previewText.match(/ON_HOLD/g) || []).length >= 2)
    await snap(12)

    // 13 — cancel: compensation
    await switchTo(L.act)
    await send(actTab, CANCEL)
    const cancelSec = await waitIdle(actTab, null, 0, 8 * 60 * 1000)
    log(`cancelled in ${cancelSec.toFixed(0)} s`)
    await sleep(2000)
    const undone = await poStatus()
    await check(13, `ERP: PO-001/002 OPEN again (${JSON.stringify(undone)})`, undone['PO-001'] === 'OPEN' && undone['PO-002'] === 'OPEN')
    await actTab.locator('.msg-assistant').last().scrollIntoViewIfNeeded()
    await snap(13)

    // 14 — the same table, read again
    await switchTo(L.ds)
    await ds.locator('.fds-table', { hasText: 'supplier' }).first().click(); await sleep(1200) // read the table again
    await ds.locator('.fds-table', { hasText: 'purchase_order' }).first().click()
    await ds.locator('.fds-rows').waitFor({ timeout: 15000 }); await sleep(2000)
    const again = await ds.locator('.fds-rows').innerText()
    await check(14, 'preview shows no ON_HOLD', !/ON_HOLD/.test(again))
    await snap(14)

    fs.writeFileSync(path.join(CAP, 'frames.json'), JSON.stringify(frames, null, 1))
    log('done', Object.entries(frames).map(([k, v]) => `${k}:${v.frames.length}`).join(' '))
  } finally {
    if (driver) await driver.close().catch(() => {})
    // English mode: the Korean each screen could not translate (translate.js) → capture-en/missing.json
    if (EN) {
      const missing = {}
      for (const w of app.windows()) {
        const m = await w.evaluate(() => (window.osI18n ? window.osI18n.missing() : [])).catch(() => [])
        if (m.length) missing[w.url().replace(/^https?:\/\/[^/]+/, '')] = m
      }
      fs.writeFileSync(path.join(CAP, 'missing.json'), JSON.stringify(missing, null, 1))
    }
    await app.close()
  }
}

main().catch((e) => { console.error(e); process.exit(1) })
