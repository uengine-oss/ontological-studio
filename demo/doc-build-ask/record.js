// Records the demo for real: build an ontology from one document, then ask it a question.
//   DEMO_USER_DATA=<empty or scratch dir with studio.env> node record.js
//   DEMO_LANG=en …   the app in English mode (ONTOLOGICAL_STUDIO_LANG=en), the English document,
//                    prompts and checks → capture-en/ (same scenes as the Korean recording)
// The app runs from this checkout (electron .) with its own data folder, at 1280×720 logical
// (captured at the display's scale — the video is built at 1920×1080 by build_video.py).
// Output: capture/*.png + capture/frames.json — pictures only; timing comes from the narration.
// Every scene checks that the screen shows what the narration says; a failed check stops the
// run and leaves capture/FAIL-*.png.
'use strict'
const path = require('path')
const fs = require('fs')
const ROOT = path.resolve(__dirname, '..', '..')
const { _electron: electron } = require(path.join(ROOT, 'node_modules', 'playwright-core'))

const HERE = __dirname
const EN = process.env.DEMO_LANG === 'en'
// DEMO_CAPTURE_DIR: capture somewhere else (a check run must not replace the video's frames)
const CAP = process.env.DEMO_CAPTURE_DIR || path.join(HERE, EN ? 'capture-en' : 'capture')
const DOC_NAME = EN ? 'supplier-quality-2026-09' : '협력사-품질-현황'
const DOC = path.join(HERE, `${DOC_NAME}.md`)
const UD = process.env.DEMO_USER_DATA
if (!UD || !fs.existsSync(path.join(UD, 'studio.env'))) throw new Error('DEMO_USER_DATA must point at a folder with studio.env (agent: a coding CLI by default, or an LLM key)')
const QUESTION = EN
  ? 'Which finished product does the part with the soldering defect go into, and who is the contact at its supplier?'
  : '납땜 불량이 난 부품은 어느 완제품에 들어가고, 그 협력사의 담당자는 누구인가?'
const SCHEMA = EN ? 'Supplier Quality Ontology' : '협력사 품질 온톨로지'
const PUBLISH = EN ? 'Publish this ontology so that it can be used for questions.' : '이 온톨로지를 발행해 줘. 질의에서 쓸 수 있게.'
const SAMPLE = 'Supply Chain Operations (Sample)' // English: taken out before recording (see the preparation below)
const GO_AHEAD = 'Go ahead and build it from this document alone.'
// the brief's Golden Question inputs — not the Golden Command list below them (same item class; the
// app added it after the Korean recording, and `.golden-question-item input` last would be a command)
const GQ = '.build-brief-field:not([data-testid="brief-golden-commands"]) .golden-question-item input'
// on-screen text the script clicks or checks (English: ko-en.json's words)
const L = EN
  ? { build: 'Build Ontology', act: 'Ask & Act', addQ: /Add question|\+ Add/, start: 'Start building with this brief',
      entity: 'Entity', schema: 'Schema', published: /publish/i, failed: /fail/i, contact: /Minsu Kim|Kim Minsu/ }
  : { build: '온톨로지 구축', act: '질의·액션', addQ: /질문 추가|\+ 추가/, start: '이 브리프로 구축 시작',
      entity: '엔티티', schema: '스키마', published: /발행/, failed: /실패/, contact: /김민수/ }

const sleep = (ms) => new Promise((r) => setTimeout(r, ms)) // Node timer, not the page's
const t0 = Date.now()
const log = (...a) => console.log(`[${((Date.now() - t0) / 1000).toFixed(1).padStart(6)}]`, ...a)

fs.rmSync(CAP, { recursive: true, force: true })
fs.mkdirSync(CAP, { recursive: true })
const frames = {} // scene → { frames: [...], real_sec }
let seq = 0

async function main() {
  const env = { ...process.env, ONTOLOGY_LITE_USER_DATA: UD, ONTOLOGICAL_STUDIO_LANG: EN ? 'en' : 'ko' }
  delete env.ELECTRON_RUN_AS_NODE
  // DEMO_APP: the installed build instead of this checkout; DEMO_SCALE: device scale of the pictures
  const flags = [...(process.env.DEMO_SCALE ? [`--force-device-scale-factor=${process.env.DEMO_SCALE}`] : []), ...(process.platform === 'linux' ? ['--no-sandbox'] : [])]
  const app = await electron.launch(process.env.DEMO_APP ? { executablePath: process.env.DEMO_APP, args: flags, env } : { args: [...flags, ROOT], cwd: ROOT, env })
  const shell = await app.firstWindow()
  let tab = null // the active tab's page (null = home)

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
    const p = tab || shell
    await p.screenshot({ path: path.join(CAP, `FAIL-${scene}.png`) }).catch(() => {})
    throw new Error(`scene ${scene}: ${what}`)
  }
  const text = (p, sel) => p.locator(sel).first().innerText().catch(() => '')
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

  try {
    while (!shell.url().includes('/lite-shell/')) await sleep(200)
    await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows()[0].setContentSize(1280, 720))
    await shell.locator('#rows tr').first().waitFor({ timeout: 20000 })
    await sleep(1500)
    // ── English preparation (not recorded): a new data folder gets the English sample ontology, whose
    // instances share this document's names (Ningbo Magnetics, Daesung Cable, PCB board, Power cable …)
    // — the build agent then stops to ask whether to merge with it, holds the document's links as
    // possible duplicates, and the graph cannot answer the question. The Korean recording was made
    // before the app had a sample ontology: withdraw it, delete its instances and then the schema
    // (the sample data sources stay, as they were there in the Korean recording) ──
    if (EN) {
      const api = (m, u) => shell.evaluate(async ([m, u]) => {
        const r = await fetch(u, { method: m })
        return { status: r.status, body: await r.json().catch(() => null) }
      }, [m, u])
      const sample = (((await api('GET', '/api/schemas')).body || {}).schemas || []).find((x) => x.name === SAMPLE)
      if (sample) {
        const un = await api('DELETE', `/api/schema/${sample.id}/publish`)
        const ent = await api('DELETE', `/api/schemas/${sample.id}/entities`)
        const del = await api('DELETE', `/api/schemas/${sample.id}`)
        log('prep: sample ontology withdrawn and deleted', JSON.stringify([un.body && un.body.status, ent.body, del.body && del.body.status]))
        await shell.evaluate(() => window.dispatchEvent(new Event('focus'))) // the home list reloads on focus
        await sleep(2500)
      }
    }
    log('shell ready')

    // 1 — home
    await check(1, 'home cards', (await shell.locator('.card').count()) === 8)
    await snap(1)

    // 2 — the document, opened inside the build tab
    tab = await openCard(L.build, 'view=build')
    await tab.locator('input[type=file]').first().setInputFiles(DOC)
    await tab.locator('.build-upload-chip').first().waitFor({ timeout: 15000 })
    await tab.locator('.sidebar-rehandle').click().catch(() => {})
    await sleep(800)
    const label = tab.locator('.file-panel-label')
    if (await label.count() && !(await tab.locator('.file-panel-item').count())) await label.click()
    await tab.locator('.file-panel-item', { hasText: DOC_NAME }).first().click()
    await tab.locator('.fv-md').waitFor({ timeout: 15000 })
    await sleep(800)
    await check(2, 'document shown', (await text(tab, '.fv-md')).includes('QI-0903'))
    await snap(2)
    await tab.locator('.fv-close').click()
    await tab.locator('.sidebar-toggle').click().catch(() => {})
    await sleep(600)

    // 3 — source uploaded, then the target schema name
    await check(3, 'file chip', (await text(tab, '.build-upload-chip')).includes(DOC_NAME))
    await snap(3)
    await tab.locator('.btn-step-next').click(); await sleep(600)
    await tab.locator('.build-brief-input').fill(SCHEMA); await sleep(600)
    await snap(3)

    // 4 — the agent drafts intent + golden questions from the document
    await tab.locator('.btn-step-next').click()
    const td = Date.now()
    for (let i = 0; i < 300; i++) {
      const st = await tab.locator('[data-brief-status]').getAttribute('data-brief-status')
      if (st === 'ready' || st === 'error') break
      if (i % 3 === 0) await snap(4)
      await sleep(1000)
    }
    frames[4].real_sec = (Date.now() - td) / 1000
    await sleep(800)
    const draft = await tab.evaluate(() => ({
      intent: document.querySelector('.build-brief-field textarea')?.value || '',
      questions: [...document.querySelectorAll('.golden-question-item input')].map((i) => i.value).filter(Boolean),
    }))
    await check(4, `agent draft (${draft.questions.length} questions)`, draft.intent.length > 20 && draft.questions.length >= 2)
    await snap(4)

    // 5 — our own question, added to the golden questions
    const empty = tab.locator(GQ).last()
    if (await empty.inputValue()) await tab.getByRole('button', { name: L.addQ }).first().click().catch(() => {})
    await tab.locator(GQ).last().fill(QUESTION)
    await tab.locator(GQ).last().scrollIntoViewIfNeeded()
    await sleep(800)
    const qs = await tab.evaluate((sel) => [...document.querySelectorAll(sel)].map((i) => i.value), GQ)
    await check(5, 'our question in the brief', qs.includes(QUESTION))
    await snap(5)

    // 6–8 — the build, for real: frames every 6 s, split in two halves afterwards
    await tab.getByRole('button', { name: L.start }).click()
    log('build started')
    let buildSec = await waitIdle(tab, 'build', 6000, 25 * 60 * 1000)
    // English: if the agent ends its turn with questions instead of building, tell it to go ahead
    // (the exchange stays in the build frames)
    const schemaBuilt = async () => ((await tab.evaluate(() => fetch('/api/schemas').then((r) => r.json()))).schemas || []).some((s) => s.name === SCHEMA)
    for (let n = 0; EN && n < 2 && !(await schemaBuilt()); n++) {
      log('the agent asked instead of building — telling it to go ahead')
      await tab.locator('textarea').last().fill(GO_AHEAD); await sleep(500)
      await tab.locator('.btn-send').click()
      buildSec += await waitIdle(tab, 'build', 6000, 25 * 60 * 1000)
    }
    log(`build finished in ${buildSec.toFixed(0)} s`)
    const bf = frames.build.frames
    const half = Math.ceil(bf.length / 2)
    frames[6] = { frames: bf.slice(0, half), real_sec: buildSec * half / bf.length, real_offset: 0 }
    frames[7] = { frames: bf.slice(half), real_sec: buildSec * (bf.length - half) / bf.length, real_offset: buildSec * half / bf.length }
    delete frames.build
    await sleep(2500)
    const schemas = await tab.evaluate(() => fetch('/api/schemas').then((r) => r.json()))
    const built = (schemas.schemas || []).find((s) => s.name === SCHEMA)
    await check(8, `schema "${SCHEMA}" exists`, !!built)
    const report = tab.locator('.build-quality, .build-commands, [data-testid^="build-report"]').last()
    if (await report.count()) await report.scrollIntoViewIfNeeded()
    await sleep(800)
    await snap(8)

    // 9 — the ontology: schema, then the instances
    await tab.locator('.right-panel select').first().selectOption({ label: SCHEMA }).catch(() => {})
    await sleep(2500)
    await snap(9)
    await tab.locator('.right-panel button', { hasText: L.entity }).first().click().catch(() => {})
    await sleep(4000)
    await snap(9)

    // 10 — publishing is a person's call: asked for in the build conversation
    await tab.locator('.right-panel button', { hasText: L.schema }).first().click().catch(() => {})
    await tab.locator('textarea').last().fill(PUBLISH)
    await sleep(600)
    await tab.locator('.btn-send').click()
    const pubSec = await waitIdle(tab, 10, 4000, 5 * 60 * 1000)
    await sleep(2000)
    const pubReply = await tab.evaluate(() => [...document.querySelectorAll('.msg-assistant')].pop()?.innerText || '')
    await check(10, `published (${pubSec.toFixed(0)} s)`, L.published.test(pubReply) && !L.failed.test(pubReply.slice(0, 200)))
    // the scene shows the agent at work: the schema_publish call and its plan, not the
    // final reply (which renders as another build-report card)
    frames[10].frames = frames[10].frames.slice(-1)

    // 11 — ask in a new tab
    tab = await openCard(L.act, 'view=act')
    await tab.locator('textarea').last().fill(QUESTION)
    await sleep(800)
    await snap(11)

    // 12–13 — the answer, for real
    await tab.locator('.btn-send').click()
    const ansSec = await waitIdle(tab, 12, 3000, 10 * 60 * 1000)
    frames[12].real_sec = ansSec
    log(`answered in ${ansSec.toFixed(0)} s`)
    await sleep(2500)
    const answer = await tab.evaluate(() => [...document.querySelectorAll('.msg-assistant')].pop()?.innerText || '')
    fs.writeFileSync(path.join(CAP, 'answer.txt'), answer)
    await check(13, `answer names SC-100 and ${L.contact.source}`, /SC-?100/.test(answer) && L.contact.test(answer))
    // English: the answer runs longer than the panel — show where it starts (the answer), not its tail
    if (EN) await tab.evaluate(() => [...document.querySelectorAll('.msg-assistant')].pop()?.scrollIntoView({ block: 'start' }))
    else await tab.locator('.msg-assistant').last().scrollIntoViewIfNeeded()
    await snap(13)

    // 14 — back home: the new ontology and conversation are in the recent list
    tab = null
    await shell.locator('.tab.home').click()
    await sleep(2500)
    await check(14, 'recent list has the ontology', (await shell.locator('#rows tr', { hasText: SCHEMA }).count()) > 0)
    await snap(14)

    fs.writeFileSync(path.join(CAP, 'frames.json'), JSON.stringify(frames, null, 1))
    log('done', Object.entries(frames).map(([k, v]) => `${k}:${v.frames.length}`).join(' '))
  } finally {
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
