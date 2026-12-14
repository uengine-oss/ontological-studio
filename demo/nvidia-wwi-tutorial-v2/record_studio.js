// 2nd edition (after the fixes) — the Studio side of the NVIDIA Auto Ontology quickstart on the same Wide World
// Importers database, with the current build: connect it (datasource tab) → relationship suggestions (views and
// history tables recognised, 「확인 못 한 후보」) → 「온톨로지 초안 만들기」 (one click, pending review) → the draft's
// graph → the tutorial's questions in 질의·액션, each in its own tab. Everything runs for real; the frames are
// pictures only — the video's timing comes from the narration (build_video.py).
//   DEMO_USER_DATA=<new folder> WWI_RO_PASS_FILE=<file> node record_studio.js
//   QUESTIONS_ONLY=1 ONLY=q1en,q2 …   re-shoot only those questions in the same data folder (setup frames kept)
// Output: capture/studio/*.png + capture/studio/frames.json + capture/studio/facts.json (what the screens said)
// Logical window 1280×720 at device scale 1.5 → 1920×1080 frames (large text).
'use strict'
const path = require('path')
const fs = require('fs')
const ROOT = path.resolve(__dirname, '..', '..')
const { _electron: electron } = require(path.join(ROOT, 'node_modules', 'playwright-core'))

const HERE = __dirname
const CAP = path.join(HERE, 'capture', 'studio')
const UD = process.env.DEMO_USER_DATA
if (!UD) throw new Error('DEMO_USER_DATA must point at a new data folder')
const PASS = fs.readFileSync(process.env.WWI_RO_PASS_FILE || '/Users/uengine/worktrees/wwi-studio/wwi_ro.pass', 'utf8').trim()
const SOURCE = { host: '127.0.0.1', port: 28930, database: 'wideworldimporters', user: 'wwi_ro' } // the NVIDIA run's PostgreSQL
const SCHEMAS = ['application', 'purchasing', 'sales', 'warehouse', 'website']
const SCALE = 1.5
const QUESTIONS = [
  ['q1en', 'What was revenue for the USB food flash drive - sushi roll in Pennsylvania in June 2015?', /588\.8/],
  ['q1ko', '2015년 6월 펜실베이니아에서 USB food flash drive - sushi roll 의 매출은 얼마였나?', /588\.8/],
  ['q2', 'Which products drive the most revenue and highest customer count?', /Air cushion machine/i],
  ['roas', 'What was return on ad spend for the sushi roll flash drive in June 2015?', /광고|ad spend|advertis/i],
]

const sleep = (ms) => new Promise((r) => setTimeout(r, ms)) // Node timer, not the page's
const t0 = Date.now()
const log = (...a) => console.log(`[${((Date.now() - t0) / 1000).toFixed(1).padStart(6)}]`, ...a)
const ONLY_Q = process.env.QUESTIONS_ONLY === '1'
const GRAPH_ONLY = process.env.GRAPH_ONLY === '1' // with QUESTIONS_ONLY=1: re-shoot the graph scene only
const ONLY = (process.env.ONLY || '').split(',').filter(Boolean)
if (!ONLY_Q) {
  if (fs.existsSync(UD)) throw new Error(`${UD} exists — the recording starts from a new data folder`)
  fs.rmSync(CAP, { recursive: true, force: true })
}
fs.mkdirSync(CAP, { recursive: true })
const keep = (f) => (ONLY_Q && fs.existsSync(path.join(CAP, f)) ? JSON.parse(fs.readFileSync(path.join(CAP, f), 'utf8')) : {})
const frames = keep('frames.json')
const facts = keep('facts.json')
const asked = QUESTIONS.filter(([id]) => !ONLY.length || ONLY.includes(id))
if (!GRAPH_ONLY) for (const [id] of asked) delete frames[`s-${id}`]
let seq = ONLY_Q ? Math.max(0, ...fs.readdirSync(CAP).map((f) => parseInt(f, 10)).filter((n) => n > 0)) : 0

async function main() {
  const env = { ...process.env, ONTOLOGY_LITE_USER_DATA: UD, ONTOLOGICAL_STUDIO_LANG: 'ko',
    ONTOLOGY_LITE_KEYCHAIN_NAME: `Ontological Studio Test ${path.basename(UD)}` }
  delete env.ELECTRON_RUN_AS_NODE
  const app = await electron.launch({ args: [`--force-device-scale-factor=${SCALE}`, ROOT], cwd: ROOT, env })
  const shell = await app.firstWindow()
  let tab = null

  const snap = async (scene, note) => {
    const n = String(++seq).padStart(4, '0')
    const f = frames[scene] || (frames[scene] = { frames: [] })
    if (tab) {
      const strip = `${n}-strip.png`, t = `${n}-tab.png`
      await shell.screenshot({ path: path.join(CAP, strip), clip: { x: 0, y: 0, width: 1280, height: 38 } })
      await tab.screenshot({ path: path.join(CAP, t) })
      f.frames.push({ strip, tab: t, ...(note ? { note } : {}) })
    } else {
      const full = `${n}-full.png`
      await shell.screenshot({ path: path.join(CAP, full) })
      f.frames.push({ full, ...(note ? { note } : {}) })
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
  const api = (p, m, u, body) => p.evaluate(async ([m, u, body]) => {
    const r = await fetch(u, { method: m, headers: { 'content-type': 'application/json' }, body: body ? JSON.stringify(body) : undefined })
    return { status: r.status, body: await r.json().catch(() => null) }
  }, [m, u, body])
  const scrollTo = async (loc) => { await loc.scrollIntoViewIfNeeded(); await sleep(900) }
  // put an element near the top of its scroll container (scrollIntoViewIfNeeded only makes it visible)
  const toTop = async (loc, offset = 70) => {
    await loc.evaluate((el, off) => {
      let s = el.parentElement
      while (s && !(s.scrollHeight > s.clientHeight + 4 && /(auto|scroll)/.test(getComputedStyle(s).overflowY))) s = s.parentElement
      if (s) s.scrollTop += el.getBoundingClientRect().top - s.getBoundingClientRect().top - off
    }, offset)
    await sleep(900)
  }

  try {
    while (!shell.url().includes('/lite-shell/')) await sleep(200)
    await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows()[0].setContentSize(1280, 720))
    await shell.locator('#rows tr').first().waitFor({ timeout: 60000 })
    await sleep(1500)
    const ports = JSON.parse(fs.readFileSync(path.join(UD, 'ports.json'), 'utf8'))
    if (!ONLY_Q) {
      // preparation, not filmed: the bundled example ontology has Customer and Supplier classes that would take
      // WWI's class names (Studio class names are global)
      const sample = (((await api(shell, 'GET', '/api/schemas')).body || {}).schemas || []).find((x) => x.name === '공급망 운영 (예제)')
      if (sample) for (const u of [`/api/schema/${sample.id}/publish`, `/api/schemas/${sample.id}/entities`, `/api/schemas/${sample.id}`]) await api(shell, 'DELETE', u)
      await shell.evaluate(() => window.dispatchEvent(new Event('focus')))
      await sleep(2500)
    }
    log('shell ready', JSON.stringify(ports))

    if (!ONLY_Q) {
    // ── home ──
    await snap('s-home')
    facts.frame_px = await shell.evaluate(() => [window.innerWidth, window.innerHeight, window.devicePixelRatio])
    log('home frame', JSON.stringify(facts.frame_px))

    // ── connect: one schema through the dialog, filmed; the other four the same way through the same endpoint ──
    tab = await openCard('데이터소스', 'view=datasources')
    await tab.locator('button[title="데이터소스 연결"]').first().click()
    const modal = tab.locator('.fds-modal')
    await modal.waitFor()
    const field = (label) => modal.locator('label', { hasText: new RegExp(`^\\s*${label}`) }).locator('input').first()
    await field('이름').fill('sales')
    await field('스키마').fill('sales')
    await field('호스트').fill(SOURCE.host)
    await field('포트').fill(String(SOURCE.port))
    await modal.locator('label.span2').nth(1).locator('input').fill(SOURCE.database)
    await field('사용자').fill(SOURCE.user)
    await field('비밀번호').fill(PASS)
    await check('s-connect', 'password field is masked', (await field('비밀번호').getAttribute('type')) === 'password')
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
    facts.studio_graph = ov.graph
    await check('s-connect', `51 tables connected (${facts.tables})`, facts.tables === 51)

    // ── relationship suggestions, default settings; measured for the Studio graph the draft is built in ──
    await tab.locator('.fds-suggest-entry').click()
    await sleep(1500)
    const picks = tab.locator('.fds-suggest-form label.fds-radio:has(input[type=checkbox][value])')
    for (let i = 0; i < await picks.count(); i++) {
      const box = picks.nth(i).locator('input')
      const name = await box.getAttribute('value')
      if (SCHEMAS.includes(name)) await box.check(); else await box.uncheck()
    }
    await tab.locator('.fds-suggest-form select').first().selectOption(ov.graph)
    await sleep(800)
    await snap('s-suggest', 'form')
    const ts = Date.now()
    await tab.locator('.fds-suggest-form button.fds-btn-primary').click()
    await tab.locator('table.fds-suggest').waitFor({ timeout: 10 * 60 * 1000 })
    facts.suggest_wall_sec = (Date.now() - ts) / 1000
    await sleep(1500)
    facts.suggest_summary = await tab.locator('.fds-suggest-body > p.fds-sub').first().innerText()
    facts.suggest_rows = await tab.locator('table.fds-suggest tbody tr').count()
    facts.suggest_checked = await tab.locator('table.fds-suggest tbody input[type=checkbox]:checked').count()
    log('suggest:', facts.suggest_summary, facts.suggest_rows, 'checked', facts.suggest_checked)
    await check('s-suggest', `64 measured relationships (${facts.suggest_rows})`, facts.suggest_rows === 64)
    await snap('s-suggest', 'result')
    // an important key, shown in the list: invoice lines → invoices
    const il = tab.locator('table.fds-suggest tbody tr', { hasText: 'invoicelines.invoiceid' }).first()
    if (await il.count()) { await toTop(il, 160); await snap('s-suggest', 'invoicelines.invoiceid') }
    // views and history tables: recognised, never ends of a relationship, never draft classes
    const notes = tab.locator('details.fds-rejected', { hasText: '뷰·이력 표' }).first()
    facts.table_notes_summary = await notes.locator('summary').innerText()
    if (!(await notes.getAttribute('open'))) await notes.locator('summary').click()
    await sleep(600)
    await toTop(notes.locator('summary'))
    await snap('s-tables', 'views and history tables')
    facts.table_notes = await notes.locator('p.fds-note').allInnerTexts()
    // the unverified candidates: child column empty, so nothing could be measured
    const unv = tab.locator('details.fds-rejected', { hasText: '확인 못 한 후보' }).first()
    await notes.locator('summary').click() // close the long list again
    await sleep(500)
    facts.unverified_summary = await unv.locator('summary').innerText()
    await unv.locator('summary').click()
    await sleep(700)
    await toTop(unv.locator('summary'))
    facts.unverified_rows = await unv.locator('table.fds-unverified tbody tr').allInnerTexts()
    facts.unverified_checked = await unv.locator('table.fds-unverified tbody input[type=checkbox]:checked').count()
    await snap('s-unverified', 'unverified')
    log('unverified:', facts.unverified_summary, JSON.stringify(facts.unverified_rows))
    const rej = tab.locator('details.fds-rejected', { hasText: '거른 후보' }).first()
    facts.rejected_summary = await rej.locator('summary').innerText()
    await rej.locator('summary').click()
    await sleep(600)
    const audit = rej.locator('tr', { hasText: '감사 열' }).first()
    if (await audit.count()) { await toTop(audit, 140); await snap('s-unverified', 'rejected: audit columns') }
    await rej.locator('summary').click()
    await sleep(400)
    await unv.locator('summary').click()
    await sleep(400)

    // ── 「온톨로지 초안 만들기」: the plan first, then one click makes it ──
    const draftBtn = tab.locator('button', { hasText: '온톨로지 초안 만들기' })
    await scrollTo(draftBtn)
    await snap('s-draft', 'button')
    await draftBtn.click()
    const counts = tab.locator('p.fds-draft-counts')
    await counts.waitFor({ timeout: 120000 })
    await sleep(1200)
    facts.draft_plan = await counts.innerText()
    await toTop(tab.locator('section.fds-draft'), 20)
    await snap('s-draft', 'plan')
    log('draft plan:', facts.draft_plan)
    const make = tab.locator('section.fds-draft button.fds-btn-primary')
    facts.draft_button = await make.innerText()
    await scrollTo(make)
    await snap('s-draft', 'make button')
    const td = Date.now()
    const resp = tab.waitForResponse((r) => r.url().includes('/api/schemas/draft') && r.request().method() === 'POST' &&
      (r.request().postData() || '').includes('"apply":true'), { timeout: 10 * 60 * 1000 })
    await make.click()
    const res = await resp
    facts.draft_apply_wall_sec = (Date.now() - td) / 1000
    const body = await res.json().catch(() => ({}))
    facts.draft_apply = { status: body.status, target: body.target, published: body.result && body.result.published &&
      { status: body.result.published.status, classes: body.result.published.classes, relationships: body.result.published.relationships },
      classes_created: ((body.result || {}).classes || []).filter((c) => c.status === 'created').length,
      relationships_created: ((body.result || {}).relationships || []).filter((c) => c.status === 'created').length }
    const result = tab.locator('.fds-draft-result')
    await result.waitFor({ timeout: 120000 })
    await sleep(1500)
    facts.draft_result = await result.innerText()
    await toTop(tab.locator('section.fds-draft'), 20)
    await snap('s-draft', 'result')
    await scrollTo(result)
    await snap('s-draft', 'result note')
    log('draft:', JSON.stringify(facts.draft_apply), facts.draft_apply_wall_sec, 's')
    await check('s-draft', `31 classes · 64 relationships, published (${facts.draft_apply.classes_created}/${facts.draft_apply.relationships_created})`,
      facts.draft_apply.classes_created === 31 && facts.draft_apply.relationships_created === 64 && facts.draft_apply.published && facts.draft_apply.published.status === 'ok')

    // what the draft wrote down for a class (name, synonyms, description), read back for the facts file
    const schemas = ((await api(tab, 'GET', '/api/schemas')).body || {}).schemas || []
    facts.schemas = schemas.map((s) => s.name)
    // the classes read the source through their virtual nodes
    const cy = async (q) => (await fetch(`http://127.0.0.1:${ports.portal}/api/cypher`, { method: 'POST',
      headers: { 'content-type': 'application/json' }, body: JSON.stringify({ graph: 'ontology', query: q }) })).json()
    const probe = await cy("MATCH (s:_Entity:StateProvince) WHERE s.stateprovincename = 'Pennsylvania' RETURN s.stateprovinceid AS id")
    facts.probe_pennsylvania = probe && probe.rows
    log('probe', JSON.stringify(probe && probe.rows))

    }

    if (!ONLY_Q || GRAPH_ONLY) {
    // ── the draft's graph in 온톨로지 구축: the panel widened, then what the draft wrote down and what waits for review ──
    delete frames['s-graph']; delete frames['s-info']; delete frames['s-review']
    tab = await openCard('온톨로지 구축', 'view=build')
    await sleep(2500)
    // widen the graph panel: drag its handle to the left
    const hb = await tab.locator('.right-panel-resize-handle').boundingBox()
    if (hb) {
      await tab.mouse.move(hb.x + hb.width / 2, hb.y + 300); await tab.mouse.down()
      await tab.mouse.move(380, hb.y + 300, { steps: 8 }); await tab.mouse.up()
    }
    await sleep(3500)
    await tab.locator('.right-panel [title*="맞춤"], .right-panel [title*="fit" i]').first().click().catch(() => {})
    await sleep(2500)
    await snap('s-graph', 'graph')
    // what the draft wrote down for each class: the info tab (description, properties; virtual = reads the source)
    await tab.locator('.right-tab-btn', { hasText: '정보' }).click()
    await sleep(2000)
    await tab.locator('.schema-group-name').first().click()
    await sleep(1500)
    const cls = tab.locator('.schema-class', { has: tab.locator('.schema-class-name', { hasText: /^InvoiceLine$/ }) }).first()
    if (await cls.count()) await toTop(cls, 10)
    await snap('s-info', 'InvoiceLine in the info tab')
    const custom = tab.locator('.schema-class', { has: tab.locator('.schema-class-name', { hasText: /^Customer$/ }) }).first()
    if (await custom.count()) { await toTop(custom, 10); await snap('s-info', 'Customer in the info tab') }
    facts.info_classes = await tab.locator('.schema-class-name').allInnerTexts().catch(() => [])
    facts.info_desc_count = await tab.locator('.schema-class-desc').count()
    facts.info_desc_samples = (await tab.locator('.schema-class-desc').allInnerTexts().catch(() => [])).slice(0, 8)
    // synonyms are not on this screen: read them from the backend for the facts file
    const sch = (await api(tab, 'GET', '/api/schema')).body || {}
    const classes = sch.classes || (sch.schema && sch.schema.classes) || []
    facts.api_schema_keys = Object.keys(sch)
    facts.classes_api = classes.length
    facts.classes_with_synonyms = classes.filter((c) => (c.synonyms || []).length).length
    facts.classes_with_description = classes.filter((c) => c.description).length
    facts.synonym_samples = classes.filter((c) => (c.synonyms || []).length).slice(0, 6).map((c) => [c.class_name || c.name, c.synonyms])
    facts.certified_flags = classes.slice(0, 40).map((c) => [c.class_name || c.name, c.certified ?? c.certification ?? c.status ?? null])
    log('info:', facts.info_desc_count, 'descriptions;', facts.classes_with_synonyms, '/', facts.classes_api, 'with synonyms')
    }

    // ── the tutorial's questions, each in a new 질의·액션 tab (a new conversation of its own) ──
    for (const [id, q, expect] of GRAPH_ONLY ? [] : asked) {
      tab = await openCard('질의·액션', 'view=act')
      await sleep(1000)
      await check(`s-${id}`, 'a new conversation (no earlier messages)', (await tab.locator('.msg-assistant').count()) === 0)
      await tab.locator('textarea').last().fill(q)
      await sleep(800)
      await snap(`s-${id}`, 'question')
      const ta = Date.now()
      await tab.locator('.btn-send').click()
      // progress frames while the agent works
      await sleep(2500)
      let last = 0
      while (Date.now() - ta < 10 * 60 * 1000) {
        if (Date.now() - last >= 3000) { last = Date.now(); await snap(`s-${id}`, 'working') }
        if (!(await tab.locator('.btn-stop').count())) break
        await sleep(700)
      }
      const sec = (Date.now() - ta) / 1000
      frames[`s-${id}`].real_sec = sec
      await sleep(2000)
      const answer = await tab.evaluate(() => [...document.querySelectorAll('.msg-assistant')].pop()?.innerText || '')
      facts[id] = { question: q, seconds: sec, expected: String(expect), matches_expected: expect.test(answer), answer: answer.slice(0, 6000) }
      log(`${id}: ${sec.toFixed(1)} s, matches ${expect}: ${expect.test(answer)}`)
      if (!answer.trim()) await check(`s-${id}`, 'an answer arrived', false)
      await tab.evaluate(() => [...document.querySelectorAll('.msg-assistant')].pop()?.scrollIntoView({ block: 'start' }))
      await sleep(900)
      await snap(`s-${id}`, 'answer top')
      // and further down (evidence)
      for (let k = 0; k < 2; k++) {
        const moved = await tab.evaluate(() => {
          const m = [...document.querySelectorAll('.msg-assistant')].pop()
          let s = m && m.parentElement
          while (s && !(s.scrollHeight > s.clientHeight + 4 && /(auto|scroll)/.test(getComputedStyle(s).overflowY))) s = s.parentElement
          if (!s) return false
          const before = s.scrollTop; s.scrollTop += Math.round(s.clientHeight * 0.6); return s.scrollTop !== before
        })
        if (!moved) break
        await sleep(900)
        await snap(`s-${id}`, `answer more ${k + 1}`)
      }
      fs.writeFileSync(path.join(CAP, 'facts.json'), JSON.stringify(facts, null, 1))
    }
    log('done', Object.entries(frames).map(([k, v]) => `${k}:${v.frames.length}`).join(' '))
  } finally {
    fs.writeFileSync(path.join(CAP, 'frames.json'), JSON.stringify(frames, null, 1))
    fs.writeFileSync(path.join(CAP, 'facts.json'), JSON.stringify(facts, null, 1))
    await app.close()
  }
}

main().catch((e) => { console.error(e); process.exit(1) })
