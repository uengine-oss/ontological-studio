// NVIDIA side: the Auto Ontology quickstart (README steps 4–6) on its web screens — connection, semantic compilation,
// the terms it made, the graph, then the tutorial's questions in Chat. Runs against the native run of
// /Users/uengine/worktrees/os-nvidia-backend/nvidia-backend (run/start.sh); the model behind it is whatever that run's
// shim serves (gpt-4.1 for the measured run — no NVIDIA key).
//   CHROME_PATH=<chrome for testing> node record_nvidia.js
// Output: capture/nvidia/*.png + frames.json + facts.json
'use strict'
const path = require('path')
const fs = require('fs')
const ROOT = path.resolve(__dirname, '..', '..')
const { chromium } = require(path.join(ROOT, 'node_modules', 'playwright-core'))

const HERE = __dirname
const CAP = path.join(HERE, 'capture', 'nvidia')
const BASE = process.env.AO_URL || 'http://localhost:3100'
const RUN = process.env.NV_RUN || '/Users/uengine/worktrees/nv-run'
const QUESTIONS = [
  ['q1en', 'What was revenue for the USB food flash drive - sushi roll in Pennsylvania in June 2015?'],
  ['q1ko', '2015년 6월 펜실베이니아에서 USB food flash drive - sushi roll 의 매출은 얼마였나?'],
  ['q2', 'Which products drive the most revenue and highest customer count?'],
  ['roas', 'What was return on ad spend for the sushi roll flash drive in June 2015?'],
]
const sleep = (ms) => new Promise((r) => setTimeout(r, ms))
const t0 = Date.now()
const log = (...a) => console.log(`[${((Date.now() - t0) / 1000).toFixed(1).padStart(6)}]`, ...a)
fs.rmSync(CAP, { recursive: true, force: true })
fs.mkdirSync(CAP, { recursive: true })
const frames = {}
const facts = {}
let seq = 0

;(async () => {
  const browser = await chromium.launch({ headless: true, executablePath: process.env.CHROME_PATH,
    args: ['--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist'] })
  const context = await browser.newContext({ viewport: { width: 1280, height: 720 }, deviceScaleFactor: 1.5 })
  const page = await context.newPage()
  const snap = async (scene) => {
    const name = `${String(++seq).padStart(4, '0')}.png`
    await page.screenshot({ path: path.join(CAP, name) })
    ;(frames[scene] || (frames[scene] = { frames: [] })).frames.push({ full: name })
  }
  const body = () => page.innerText('body').catch(() => '')
  try {
    // ── sign in ──
    await page.goto(BASE + '/login')
    await page.fill('input[type=email]', process.env.AO_EMAIL || 'admin@example.com')
    await page.fill('input[type=password]', fs.readFileSync(path.join(RUN, 'adminpass.txt'), 'utf8').trim())
    await page.keyboard.press('Enter')
    await page.waitForURL((u) => !u.pathname.startsWith('/login'), { timeout: 30000 })
    await sleep(2000)

    // ── the connection and the compilation (README step 4) ──
    for (const [scene, p] of [['n-connect', '/settings/connections'], ['n-compile', '/settings/semantic-compilation']]) {
      await page.goto(BASE + p); await sleep(4000); await snap(scene)
    }
    // ── the terms the compilation made ──
    await page.goto(BASE + '/terms'); await sleep(5000); await snap('n-terms')
    const termsText = await body()
    facts.terms_text = termsText.slice(0, 3000)
    const search = page.locator('input[placeholder*="earch"]').last()
    if (await search.count()) { await search.fill('Archived'); await sleep(3000); await snap('n-terms'); await search.fill(''); await sleep(1500) }
    // ── the graph ──
    await page.goto(BASE + '/exploration'); await sleep(9000); await snap('n-graph')
    const gs = page.locator('input[placeholder*="Search terms"]').first()
    if (await gs.count()) { await gs.fill('Invoice'); await sleep(2500); await page.keyboard.press('Enter'); await sleep(6000); await snap('n-graph') }

    // ── Chat (README step 5–6) ──
    for (const [id, q] of QUESTIONS) {
      const scene = `n-${id}`
      await page.goto(BASE + '/chat'); await sleep(2500)
      await page.locator('button', { hasText: 'New Chat' }).first().click().catch(() => {})
      await sleep(1500)
      const box = page.locator('textarea').first()
      await box.fill(q); await sleep(800); await snap(scene)
      const ts = Date.now()
      await box.press('Enter')
      await sleep(4000)
      let last = 0
      while (Date.now() - ts < 10 * 60 * 1000) {
        if (Date.now() - last >= 4000) { last = Date.now(); await snap(scene) }
        const idle = await page.locator('button[aria-label="Send message"]').count()
        if (idle) break
        await sleep(1000)
      }
      const sec = (Date.now() - ts) / 1000
      frames[scene].real_sec = sec
      await sleep(3000)
      await snap(scene)
      const text = await body()
      const sqlEl = page.locator('pre, code').filter({ hasText: /SELECT/i }).last()
      const sql = (await sqlEl.count()) ? await sqlEl.innerText() : ''
      if (await sqlEl.count()) { await sqlEl.scrollIntoViewIfNeeded(); await sleep(1200); await snap(scene) }
      facts[id] = { seconds: sec, text: text.slice(-3000), sql }
      log(id, `${sec.toFixed(0)} s`, sql.replace(/\s+/g, ' ').slice(0, 160))
    }
  } finally {
    fs.writeFileSync(path.join(CAP, 'frames.json'), JSON.stringify(frames, null, 1))
    fs.writeFileSync(path.join(CAP, 'facts.json'), JSON.stringify(facts, null, 1))
    await browser.close()
  }
})().catch((e) => { console.error(e); process.exit(1) })
