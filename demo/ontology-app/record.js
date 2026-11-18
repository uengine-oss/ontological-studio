// Records the ontology-app demo for real, on a fresh data folder (the sample ontology is seeded at first start):
//   dashboard — mention resources (@ and drag from the tree) → widgets at once → the agent's proposal → apply → theme
//   code app  — the same composer in code mode → the coding agent (Claude Code via cliagents) writes the app →
//               preview · drill-down · an edit in words → files → the app in its own tab
//   DEMO_USER_DATA=<new folder> node record.js        (DEMO_CAPTURE_DIR to capture elsewhere)
//   DEMO_LANG=en DEMO_USER_DATA=<new folder> node record.js   English edition: the app in English mode
//     (ONTOLOGICAL_STUDIO_LANG=en, English sample set), English prompts and checks, output in capture-en/.
//     Same scenes; facts.json also lists any Korean left on screen per scene (`korean`, `missing`).
// Output: capture/*.png + capture/frames.json (+ capture/facts.json: what the screens said, for the narration).
// Every scene checks that the screen shows what the narration says; a failed check stops with capture/FAIL-*.png.
'use strict'
const path = require('path')
const fs = require('fs')
const ROOT = path.resolve(__dirname, '..', '..')
const { _electron: electron } = require(path.join(ROOT, 'node_modules', 'playwright-core'))

const HERE = __dirname
const EN = process.env.DEMO_LANG === 'en'
const L = (ko, en) => (EN ? en : ko) // what the script types or looks for, per language
const CAP = process.env.DEMO_CAPTURE_DIR || path.join(HERE, EN ? 'capture-en' : 'capture')
const UD = process.env.DEMO_USER_DATA
if (!UD) throw new Error('DEMO_USER_DATA must point at a (new) data folder')
fs.mkdirSync(UD, { recursive: true })
const SCHEMA = L('공급망 운영 (예제)', 'Supply Chain Operations (Sample)')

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
  const mention = async (p, typed) => {
    await p.keyboard.type(typed)
    await p.getByTestId('mention-popup').waitFor({ timeout: 5000 })
    await sleep(400)
    await p.keyboard.press('Enter')
  }
  const previewFrame = (p) => p.frames().find((f) => /\/apps\/app-[0-9a-f]+\//.test(f.url()))

  try {
    while (!shell.url().includes('/lite-shell/')) await sleep(200)
    await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows()[0].setContentSize(1280, 720))
    await shell.locator('#rows tr', { hasText: SCHEMA }).first().waitFor({ timeout: 240000 })
    // start dark; scene 7 switches to light
    if (await shell.evaluate(() => document.documentElement.dataset.theme) !== 'dark') await shell.locator('#btn-theme').click()
    await sleep(1500)
    log('shell ready')

    // 1 — home
    const APPS = L('온톨로지 앱', 'Ontology Apps')
    await check(1, `home card 「${APPS}」`, (await shell.locator('.card-title', { hasText: APPS }).count()) > 0)
    await snap(1)

    // 2 — the gallery: resource tree, composer, golden questions
    const b = await openCard(APPS, 'view=board'); tab = b
    await b.getByTestId('app-maker').waitFor({ timeout: 20000 })
    await b.getByTestId('tree-PurchaseOrder').waitFor({ timeout: 20000 })
    await check(2, 'golden questions as examples', (await b.locator('.am-ex').count()) > 0)
    await snap(2)

    // 3 — mention with @, drag from the tree
    await b.getByTestId('app-name').fill(L('공급망 현황판', 'Supply Chain Board'))
    await b.getByTestId('app-prompt').click()
    if (EN) await b.keyboard.type('Show ')
    await b.keyboard.type('@Purch')
    await b.getByTestId('mention-popup').waitFor({ timeout: 5000 }); await sleep(600)
    await snap(3)
    // the class itself, not whichever candidate comes first (a property such as PurchaseOrder.amount_usd can)
    await b.getByTestId('mention-popup').locator('li[data-kind="class"]', { hasText: 'PurchaseOrder' }).first().click()
    await b.keyboard.type(L('를 협력사별 금액 합계로 보고, ', 'as the total amount per supplier, and '))
    await b.getByTestId('tree-Shipment').dragTo(b.getByTestId('app-prompt'))
    await b.keyboard.type(L(' 는 상태별 건수로 보여 줘', 'as the count per status'))
    await sleep(800)
    const chips = await b.getByTestId('app-prompt').evaluate((el) => [...el.querySelectorAll('.chip')].map((c) => c.dataset.name))
    await check(3, `two chips ${chips}`, chips.join(',') === 'PurchaseOrder,Shipment')
    await snap(3)

    // 4 — dashboard: widgets at once
    const t4 = Date.now()
    await b.getByTestId('app-make').click()
    for (let i = 0; i < 40 && (await b.locator('.grid-stack-item').count()) < 2; i++) await sleep(500)
    facts.widgetsSec = (Date.now() - t4) / 1000
    await sleep(3500)
    const kinds = await b.locator('.widget-kind').allInnerTexts()
    await check(4, `two widgets ${kinds}`, kinds.length === 2)
    facts.firstKinds = kinds
    await snap(4)

    // 5 — the agent's proposal (time-lapse)
    const askSec = await lapse(5, async () => (await b.locator('.ap-busy').count()) > 0 || !(await b.locator('.ap-result').count()), 12000, 6 * 60 * 1000)
    facts.askSec = askSec
    const result = await b.locator('.ap-result').last().innerText()
    facts.proposal = result
    await check(5, 'proposal waits for approval', L(/승인 대기/, /Awaiting approval/).test(result) && (await b.getByTestId('ask-apply').count()) > 0)
    await snap(5)
    frames[5].real_sec = askSec

    // 6 — apply → bars; @ on a widget. The agent may split its proposal into one card per widget
    // (「패치 1 / 2」): apply each; an applied card drops its Apply button.
    const applies = b.getByTestId('ask-apply')
    for (let i = 0; i < 6 && (await applies.count()) > 0; i++) { await applies.first().click(); await sleep(1500) }
    facts.proposalCards = await b.locator('.ap-result').count()
    await sleep(3500)
    const after = await b.locator('.widget-kind').allInnerTexts()
    facts.appliedKinds = after
    await check(6, `applied ${after}`, after.every((k) => k === 'bar'))
    await snap(6)
    await b.locator('[data-testid^=mention-]').first().click()
    await sleep(800)
    await check(6, 'widget mention chip', (await b.getByTestId('ask-input').locator('.chip[data-kind=widget]').count()) === 1)
    await snap(6)
    await b.getByTestId('ask-input').evaluate((el) => { el.innerHTML = ''; el.dispatchEvent(new Event('input')) })

    // 7 — light / dark
    await snap(7)
    await shell.locator('#btn-theme').click()
    await sleep(2500)
    await check(7, 'light theme in the board', (await b.evaluate(() => document.documentElement.dataset.theme)) === 'light')
    await snap(7)

    // 8 — code mode
    await b.getByTestId('board-back').click()
    await b.getByTestId('app-maker').waitFor({ timeout: 20000 }); await sleep(1500)
    await b.getByTestId('app-mode-code').click()
    await b.getByTestId('app-name').fill(L('협력사 리스크 보드', 'Supplier Risk Board'))
    await b.getByTestId('app-prompt').click()
    // (a chip comes with a space after it: the English after a chip starts with a word)
    if (EN) await b.keyboard.type('Build a supplier risk board that shows each ')
    await mention(b, '@Suppli')
    await b.keyboard.type(L('별로 미결 ', 'with its open '))
    await mention(b, '@PurchaseO')
    await b.keyboard.type(L('금액과 늦어지는 ', 'amount and any late '))
    await b.getByTestId('tree-Shipment').dragTo(b.getByTestId('app-prompt'))
    await b.keyboard.type(L(' 를 한눈에 보는 협력사 리스크 보드를 만들어 줘. 협력사 카드를 누르면 그 협력사의 발주와 선적 목록이 열리게.',
      'at a glance. Clicking a supplier card should open that supplier\'s purchase orders and shipments.'))
    await sleep(800)
    await check(8, 'code mode on', (await b.getByTestId('app-make').innerText()).includes(L('코드로', 'as code')))
    await snap(8)

    // 9 — the coding agent at work (time-lapse), 10 — the app
    await b.getByTestId('app-make').click()
    await b.getByTestId('codeapp-view').waitFor({ timeout: 30000 })
    await sleep(8000)
    const buildSec = await lapse(9, async () => (await b.getByTestId('codeapp-running').count()) > 0, 20000, 20 * 60 * 1000)
    frames[9].real_sec = buildSec
    facts.buildSec = buildSec
    const state = await b.getByTestId('codeapp-state').innerText().catch(() => '')
    await check(10, `built: ${state}`, L(/완료/, /Done/).test(state))
    facts.thread = (await b.getByTestId('codeapp-thread').innerText()).slice(-3000)
    await sleep(5000)
    let fr = previewFrame(b)
    facts.preview = (await fr.locator('body').innerText()).replace(/\s+/g, ' ').slice(0, 2000)
    await check(10, 'preview shows the board', EN ? /Supplier/i.test(facts.preview) && /\$/.test(facts.preview)
      : /협력사/.test(facts.preview) && /\$|원|금액/.test(facts.preview))
    await snap(10)
    await fr.evaluate(() => window.scrollTo(0, 520)); await sleep(1200)
    await snap(10)

    // 11 — drill down: a supplier card
    await fr.evaluate(() => window.scrollTo(0, 0))
    const card = fr.getByText('Shenzhen Goldline PCB', { exact: false }).last()
    await card.scrollIntoViewIfNeeded(); await card.click(); await sleep(2500)
    const drill = (await fr.locator('body').innerText()).replace(/\s+/g, ' ')
    facts.drill = drill.slice(0, 2000)
    await check(11, 'orders of the supplier shown', /PO-00[12]/.test(drill))
    const po = fr.getByText(/PO-00[12]/).first()
    await po.scrollIntoViewIfNeeded(); await sleep(1200)
    await snap(11)

    // 12 — an edit in words (time-lapse), then the result
    await b.getByTestId('codeapp-input').click()
    await b.keyboard.type(L('지연이 3일 넘는 ', 'Mark every '))
    await mention(b, '@Shipm')
    await b.keyboard.type(L('은 빨간 배지로 강조하고, 맨 위에 전체 미결 금액 합계를 크게 보여 줘',
      'that is more than 3 days late with a red badge, and show the total open amount in large type at the top'))
    await sleep(600)
    await snap(12)
    await b.keyboard.press('Enter')
    await sleep(4000)
    const editSec = await lapse(12, async () => (await b.getByTestId('codeapp-running').count()) > 0, 15000, 12 * 60 * 1000)
    facts.editSec = editSec
    await check(12, 'edit done', L(/완료 · 수정 2회/, /Done · revisions: 2/).test(await b.getByTestId('codeapp-state').innerText()))
    await sleep(5000)
    fr = previewFrame(b)
    await fr.evaluate(() => window.scrollTo(0, 0)); await sleep(800)
    facts.preview2 = (await fr.locator('body').innerText()).replace(/\s+/g, ' ').slice(0, 2000)
    await snap(12)
    frames[12].real_sec = editSec

    // 13 — the files: real code
    await b.getByTestId('codeapp-tab-files').click(); await sleep(2000)
    const code = await b.getByTestId('codeapp-code').innerText()
    await check(13, 'app.js shown', /query\(/.test(code) && /\/apps\/_runtime\/og\.js/.test(code))
    facts.files = await b.locator('.ca-flist li').allInnerTexts()
    await snap(13)
    await b.getByTestId('codeapp-tab-preview').click(); await sleep(800)

    // 14 — the app in its own tab
    const before = new Set(app.windows())
    await b.getByTestId('codeapp-open-tab').click()
    let appTab = null
    for (let i = 0; i < 50 && !appTab; i++) { appTab = app.windows().find((x) => !before.has(x) && x.url().includes('/apps/')); await sleep(200) }
    await check(14, 'app tab opened', !!appTab)
    await appTab.waitForLoadState('networkidle'); await sleep(3500)
    tab = appTab
    await snap(14)

    fs.writeFileSync(path.join(CAP, 'frames.json'), JSON.stringify(frames, null, 1))
    if (EN) facts.missing = [...missing]
    fs.writeFileSync(path.join(CAP, 'facts.json'), JSON.stringify(facts, null, 1))
    if (EN) log('Korean on screen:', Object.entries(facts.korean || {}).map(([k, v]) => `${k}:${v.length}`).join(' ') || 'none', '· missing:', missing.size)
    log('done', Object.entries(frames).map(([k, v]) => `${k}:${v.frames.length}`).join(' '))
  } finally {
    await app.close()
  }
}

main().catch((e) => { console.error(e); process.exit(1) })
