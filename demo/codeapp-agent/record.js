// Records "a code app Agent, from making it to using it" for real, as one continuous screen recording (no narration):
//   1 the gallery's Agent list → 「＋ 새 Agent」 → name · id · instructions · input hint → save
//   2 open it → 「시험」: the answer shows as it is generated (og.agent stream), the run lands in 「사용 이력」
//   3 the app maker in code mode: "supplier list; pick one → call the supplier-risk Agent" → the coding agent writes it
//   4 the app: pick a supplier → 「위험 분석」 → the Agent's answer streams into the app
//   5 the code (one agent(…) call) · 「사용 이력」: the trial and the app's call, with the app id, per person
// The desktop app (Electron, this checkout's runtime/) on a fresh data folder (the sample ontology is seeded at first
// start), under an X server it does not own: run it with DISPLAY set to an Xvfb of RES (record.sh does that).
//   DEMO_USER_DATA=<new folder> DISPLAY=:97 node record.js
// Output: capture/raw.mp4 (the whole screen, real time) + capture/timeline.json (captions, the stretches to speed up,
// what the screens said) → build_video.py. A failed check stops with capture/FAIL-*.png.
'use strict'
const path = require('path')
const fs = require('fs')
const { spawn } = require('child_process')
const ROOT = path.resolve(__dirname, '..', '..')
const { _electron: electron } = require(path.join(ROOT, 'node_modules', 'playwright-core'))

const HERE = __dirname
const CAP = process.env.DEMO_CAPTURE_DIR || path.join(HERE, 'capture')
const UD = process.env.DEMO_USER_DATA
if (!UD) throw new Error('DEMO_USER_DATA must point at a (new) data folder')
if (!process.env.DISPLAY) throw new Error('DISPLAY must point at an Xvfb (record.sh)')
const RES = { w: 1920, h: 1080 }
const SCALE = 1.5 // 1280×720 of UI, drawn at 1920×1080
fs.mkdirSync(UD, { recursive: true })
fs.rmSync(CAP, { recursive: true, force: true })
fs.mkdirSync(CAP, { recursive: true })

const AGENT = {
  id: 'supplier-risk',
  name: '협력사 위험 분석가',
  description: '협력사 하나의 미결 발주·지연 선적을 조회해 위험을 짧게 정리',
  instructions: [
    '앱이 넘긴 협력사(이름 또는 supplier_id)의 미결 발주(PurchaseOrder)와 늦어진 선적(Shipment)을 온톨로지에서 조회한다.',
    '답은 한국어 마크다운으로, 다음 순서로 짧게:',
    '1. 한 줄 결론 — 위험 수준(높음·보통·낮음)과 이유',
    '2. 근거 표 — 발주 번호 · 상태 · 금액 · 관련 선적 · 지연일 (최대 5행)',
    '3. 권하는 조치 2가지',
    '숫자는 조회한 값만 쓴다. 조회 결과가 없으면 없다고 답한다.',
  ].join('\n'),
  input_hint: '협력사 이름 또는 supplier_id',
}
const SUPPLIER = 'Shenzhen Goldline PCB'
const APP_NAME = '협력사 위험 보기'
const BUTTON = '위험 분석'

const sleep = (ms) => new Promise((r) => setTimeout(r, ms))
const t0 = Date.now()
const log = (...a) => console.log(`[${((Date.now() - t0) / 1000).toFixed(1).padStart(6)}]`, ...a)

// ── the recording's timeline: captions and the stretches build_video.py speeds up ──
let recStart = 0
let ffmpeg = null
const timeline = { captions: [], fast: [], facts: {} }
const now = () => (Date.now() - recStart) / 1000
/** a caption from now until the next one (or `sec`) */
function caption(text, sec = null) {
  const c = timeline.captions
  if (c.length && c[c.length - 1].to == null) c[c.length - 1].to = now()
  c.push({ from: now(), to: sec ? now() + sec : null, text })
  log(`  ▸ ${text}`)
}
const endCaption = () => { const c = timeline.captions; if (c.length && c[c.length - 1].to == null) c[c.length - 1].to = now() }
/** while fn runs, the video plays `speed` times as fast (with a badge saying so) */
async function fast(speed, fn) {
  const from = now()
  try { return await fn() } finally { timeline.fast.push({ from, to: now(), speed }) }
}

function startRecording() {
  const out = path.join(CAP, 'raw.mp4')
  ffmpeg = spawn('ffmpeg', ['-y', '-loglevel', 'error', '-f', 'x11grab', '-draw_mouse', '0', '-video_size', `${RES.w}x${RES.h}`, '-framerate', '30',
    '-i', `${process.env.DISPLAY}.0+0,0`, '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '18', '-pix_fmt', 'yuv420p', out], { stdio: ['pipe', 'inherit', 'inherit'] })
  recStart = Date.now() + 300 // ffmpeg's own start
}
async function stopRecording() {
  if (!ffmpeg) return
  const done = new Promise((r) => ffmpeg.once('close', r))
  ffmpeg.stdin.write('q')
  await done
}

async function main() {
  const env = { ...process.env, ONTOLOGY_LITE_USER_DATA: UD, ONTOLOGICAL_STUDIO_LANG: 'ko' }
  delete env.ELECTRON_RUN_AS_NODE
  const app = await electron.launch({ args: [`--force-device-scale-factor=${SCALE}`, '--no-sandbox', ROOT], cwd: ROOT, env })
  const shell = await app.firstWindow()
  let tab = null

  const check = async (scene, what, ok) => {
    if (ok) return log(`  ✓ ${what}`)
    await (tab || shell).screenshot({ path: path.join(CAP, `FAIL-${scene}.png`) }).catch(() => {})
    throw new Error(`scene ${scene}: ${what}`)
  }
  const until = async (what, fn, maxMs = 30000) => {
    const start = Date.now()
    while (Date.now() - start < maxMs) { if (await fn()) return true; await sleep(400) }
    throw new Error(`timed out: ${what}`)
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
  // no pointer on the recording (clicks are dispatched to the page) — mark what is about to be pressed instead
  const press = async (loc, { hold = 650 } = {}) => {
    await loc.scrollIntoViewIfNeeded().catch(() => {})
    await loc.evaluate((el) => { el.dataset.demoOutline = el.style.outline; el.style.outline = '3px solid #18b6a0'; el.style.outlineOffset = '3px' })
    await sleep(hold)
    await loc.evaluate((el) => { el.style.outline = el.dataset.demoOutline || ''; el.style.outlineOffset = '' }).catch(() => {})
    await loc.click()
  }
  const type = async (loc, text, delay = 28) => { await loc.click(); await loc.pressSequentially(text, { delay }) }
  const mention = async (p, typed) => {
    await p.keyboard.type(typed, { delay: 60 })
    await p.getByTestId('mention-popup').waitFor({ timeout: 5000 })
    await sleep(500)
    await p.keyboard.press('Enter')
  }
  const previewFrame = (p) => p.frames().find((f) => /\/apps\/app-[0-9a-f]+\//.test(f.url()))
  let web = null // this run's local origin — the run history, as Studio's screen reads it
  const runs = async () => (await (await fetch(`${web}/codeapps/api/agent-runs`, { headers: { origin: web } })).json())

  try {
    while (!shell.url().includes('/lite-shell/')) await sleep(200)
    await app.evaluate(({ BrowserWindow }) => { const w = BrowserWindow.getAllWindows()[0]; w.setPosition(0, 0); w.setContentSize(1280, 720) })
    await shell.locator('#rows tr', { hasText: '공급망 운영 (예제)' }).first().waitFor({ timeout: 600000 })
    if (await shell.evaluate(() => document.documentElement.dataset.theme) !== 'dark') await shell.locator('#btn-theme').click()
    const status = await shell.evaluate(async () => (await fetch('/app/status')).json())
    web = `http://127.0.0.1:${status.ports.web}`
    await sleep(1500)
    log('shell ready — recording')
    startRecording()
    await sleep(1200)

    // 0 — home → the ontology apps (the code app gallery, with the project's Agents under it)
    caption('Ontological Studio · 코드 앱 Agent — 만들고, 시험하고, 앱에서 부르기')
    await sleep(3500)
    caption('「온톨로지 앱」 갤러리 아래에 이 프로젝트의 Agent 목록이 있습니다')
    tab = await openCard('온톨로지 앱', 'view=board')
    const b = tab
    await b.getByTestId('app-maker').waitFor({ timeout: 20000 })
    await b.getByTestId('agent-list').scrollIntoViewIfNeeded()
    await sleep(2500)

    // 1 — a new Agent
    caption('＋ 새 Agent — 이름, 코드 앱이 부를 id, 하는 일, 지시문')
    await press(b.getByTestId('agent-new'))
    await b.getByTestId('agent-form').waitFor()
    await sleep(600)
    await type(b.getByTestId('agent-name'), AGENT.name, 45)
    await type(b.getByTestId('agent-id'), AGENT.id, 45)
    await type(b.locator('[data-testid=agent-form] input[placeholder^="무엇을 하는"]'), AGENT.description, 18)
    caption('지시문은 앱에 보이지 않습니다 — 앱은 id 로 부르고 답만 받습니다')
    await b.getByTestId('agent-instructions').click()
    await fast(3, () => b.getByTestId('agent-instructions').pressSequentially(AGENT.instructions, { delay: 8 }))
    await type(b.locator('[data-testid=agent-form] input[placeholder^="예: 고객"]'), AGENT.input_hint, 30)
    await sleep(1500)
    await press(b.getByTestId('agent-save'))
    await b.getByTestId(`agent-${AGENT.id}`).waitFor({ timeout: 10000 })
    await check(1, 'saved', true)
    caption('저장했습니다 — 프로젝트의 모든 코드 앱이 함께 쓰는 Agent')
    await sleep(2500)

    // 2 — try it: the answer grows as it comes
    caption('열어서 「시험」 — 앱이 부르는 것과 같은 길입니다')
    await press(b.getByTestId(`agent-${AGENT.id}`))
    await b.getByTestId('agent-trial').waitFor()
    await b.getByTestId('agent-trial').scrollIntoViewIfNeeded()
    await type(b.getByTestId('agent-trial-input'), SUPPLIER, 40)
    await sleep(600)
    await press(b.getByTestId('agent-trial-run'))
    caption('조회 단계가 표시되고, 답이 생성되는 대로 바로 보입니다')
    await b.getByTestId('agent-trial-live').waitFor({ timeout: 20000 })
    const trialSec = await fast(4, async () => {
      const s = Date.now()
      let firstText = false
      while (Date.now() - s < 240000) {
        if (await b.getByTestId('agent-trial-out').count()) break
        if (!firstText && (await b.locator('[data-testid=agent-trial-live] .markdown-body').count())) { firstText = true; log('  first tokens') }
        await b.locator('[data-testid=agent-trial-live]').evaluate((el) => el.scrollIntoView({ block: 'end' })).catch(() => {})
        await sleep(500)
      }
      return (Date.now() - s) / 1000
    })
    const trialOut = await b.getByTestId('agent-trial-out').innerText().catch(() => '')
    const trialErr = await b.locator('[data-testid=agent-form] .ag-err').innerText().catch(() => '')
    await check(2, `trial answered (${Math.round(trialSec)} s) ${trialErr}`, trialOut.length > 40 && !trialErr)
    timeline.facts.trial = trialOut.slice(0, 1500)
    timeline.facts.trialSec = trialSec
    await b.getByTestId('agent-trial-out').scrollIntoViewIfNeeded()
    caption(`답 — 도구 호출 수와 함께 (실제 ${Math.round(trialSec)}초)`)
    await sleep(4000)
    await press(b.locator('[data-testid=agent-form] .ag-actions button', { hasText: '취소' }))
    await sleep(800)

    // 3 — the app maker, code mode: an app that calls the Agent
    caption('이제 이 Agent 를 부르는 코드 앱을 만듭니다')
    await b.getByTestId('app-maker').scrollIntoViewIfNeeded()
    await sleep(800)
    await press(b.getByTestId('app-mode-code'))
    await type(b.getByTestId('app-name'), APP_NAME, 45)
    await b.getByTestId('app-prompt').click()
    await mention(b, '@Suppl')
    await b.keyboard.type(` 목록을 왼쪽에 보여 주고, 하나를 고르고 「${BUTTON}」 버튼을 누르면 협력사 위험 분석가 Agent 를 불러 답을 오른쪽에 나오는 대로 보여 줘`, { delay: 22 })
    await sleep(1500)
    await check(3, 'code mode on', (await b.getByTestId('app-make').innerText()).includes('코드로'))
    caption('코딩 에이전트(Claude Code)가 앱을 씁니다 — 프로젝트의 Agent 목록을 함께 받습니다')
    await press(b.getByTestId('app-make'))
    await b.getByTestId('codeapp-view').waitFor({ timeout: 30000 })
    const buildSec = await fast(12, async () => {
      const s = Date.now()
      await sleep(5000)
      while (Date.now() - s < 20 * 60000) {
        if (!(await b.getByTestId('codeapp-running').count())) break
        await b.getByTestId('codeapp-thread').evaluate((el) => { el.scrollTop = el.scrollHeight }).catch(() => {})
        await sleep(1000)
      }
      return (Date.now() - s) / 1000
    })
    const state = await b.getByTestId('codeapp-state').innerText().catch(() => '')
    await check(3, `built: ${state} (${Math.round(buildSec)} s)`, /완료/.test(state))
    timeline.facts.buildSec = buildSec
    timeline.facts.thread = (await b.getByTestId('codeapp-thread').innerText()).slice(-2500)
    caption(`앱 완성 (실제 ${Math.floor(buildSec / 60)}분 ${Math.round(buildSec % 60)}초)`)
    await sleep(4000)

    // 4 — use it: pick a supplier, press the button, the answer streams into the app
    let fr = previewFrame(b)
    await until('preview', async () => (fr = previewFrame(b)) && /Goldline/.test(await fr.locator('body').innerText().catch(() => '')), 30000)
    caption(`앱에서 협력사를 고르고 「${BUTTON}」`)
    const pick = fr.getByText(SUPPLIER, { exact: false }).first()
    const sel = fr.locator('select').filter({ has: fr.locator('option', { hasText: SUPPLIER }) }).first()
    if (await sel.count()) await sel.selectOption({ label: await sel.locator('option', { hasText: SUPPLIER }).first().innerText() })
    else await press(pick)
    await sleep(1000)
    const before = (await runs()).total
    await press(fr.locator('button', { hasText: BUTTON }).first())
    caption('앱 안에서도 답이 생성되는 대로 바로 보입니다 — og.agent(…, { onText })')
    const useSec = await fast(4, async () => {
      const s = Date.now()
      while (Date.now() - s < 240000) {
        if ((await runs()).total > before) break
        await sleep(800)
      }
      return (Date.now() - s) / 1000
    })
    await sleep(2500)
    const last = (await runs()).items[0]
    await check(4, `the app called the Agent: ${last && last.ok} ${last && last.app}`, last && last.ok && last.agent === AGENT.id && /^app-/.test(last.app || ''))
    timeline.facts.app = (await fr.locator('body').innerText()).slice(0, 2500)
    timeline.facts.useSec = useSec
    caption(`답이 끝났습니다 (실제 ${Math.round(useSec)}초)`)
    await sleep(4500)

    // 5 — the code: one agent() call
    caption('앱 코드에는 Agent 를 부르는 한 줄 — 지시문은 없습니다')
    await press(b.getByTestId('codeapp-tab-files'))
    await sleep(1200)
    let code = await b.getByTestId('codeapp-code').innerText()
    if (!/agent\(/.test(code)) {
      for (const f of await b.locator('.ca-flist li').allInnerTexts()) {
        await b.locator('.ca-flist li', { hasText: f.split(/\s/)[0] }).first().click(); await sleep(800)
        code = await b.getByTestId('codeapp-code').innerText()
        if (/agent\(/.test(code)) break
      }
    }
    await check(5, 'app code calls agent()', /\bagent\(/.test(code) && code.includes(AGENT.id))
    await b.getByTestId('codeapp-code').evaluate((el) => {
      const i = el.innerText.search(/await agent\(|\bagent\(/)
      const lines = el.innerText.slice(0, i).split('\n').length
      const sc = el.closest('.ca-code, pre') || el
      el.scrollTop = Math.max(0, (lines - 8) * 18); sc.scrollTop = el.scrollTop
    })
    await sleep(5000)

    // 6 — the run history: the trial and the app's call
    caption('「사용 이력」 — 누가, 어느 앱에서, 무엇을 묻고 무엇을 받았는지')
    await press(b.getByTestId('codeapp-back'))
    await b.getByTestId('agent-runs').waitFor({ timeout: 10000 })
    await b.locator('[data-testid=agent-runs] button', { hasText: '새로고침' }).click()
    await sleep(1200)
    await b.getByTestId('agent-runs').scrollIntoViewIfNeeded()
    await sleep(2000)
    const rows = b.locator('[data-testid=agent-runs] tbody tr')
    await check(6, 'two runs in the history', (await rows.count()) >= 2)
    await press(rows.first())
    await sleep(800)
    await b.locator('.ag-run-detail').scrollIntoViewIfNeeded()
    await sleep(5000)
    timeline.facts.history = (await b.getByTestId('agent-runs').innerText()).slice(0, 2000)
    caption('Platform 에 발행하면 같은 정의가 보는 사람의 이름·권한으로 돕니다', 5)
    await sleep(5500)
    endCaption()
    log('done')
  } finally {
    await stopRecording().catch(() => {})
    timeline.duration = now()
    fs.writeFileSync(path.join(CAP, 'timeline.json'), JSON.stringify(timeline, null, 1))
    await app.close().catch(() => {})
  }
}

main().catch((e) => { console.error(e); process.exit(1) })
