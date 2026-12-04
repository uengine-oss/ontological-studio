// Records "two Agents for telecom fault detection" for real, as one continuous screen recording (narrated later):
//   1 the project 「통신 장애 탐지」 and its live code app 「선로·장비 실시간 현황」 (FM alarm log, every 5 s)
//   2 「＋ 새 Agent」 ×2 — 오류 감지 에이전트 (answer: groups the alarms, judges cause and impact)
//                       — 조치 에이전트 (act: plans the matching action; a person approves)
//   3 the code app, asked in code mode: 「오류 분석」 on each alarm row → the detector; 「조치 계획」 → the responder
//   4 a fiber cut comes in (the dataset's log generator, FIBER_CUT on DEMO_CABLE, L00130) — new LOS alarms in the live app
//   5 「오류 분석」 on the new alarm → the verdict streams into the drawer
//   6 「조치 계획」 → a plan → 「계획 보기」 → the act window: a person runs it → a trouble ticket in TTS
//   7 「사용 이력」 — both Agents' runs, from the app
// The desktop app (Electron, this checkout's runtime/) on a copy of the base folder made by prepare.sh, under an X
// server it does not own: record.sh runs Xvfb and copies the base.
//   DEMO_USER_DATA=<copy of the base> DISPLAY=:97 node record.js
// The log generator (~/dataset/stream_logs.py) writes the alarms to the telecom MariaDB (src_fm) — the source the
// project reads — and stops by itself after the injected fault has cleared. The action writes a real ticket (src_tts).
// Output: capture/raw.mp4 (the whole screen, real time) + capture/timeline.json (scenes, the stretches to speed up,
// what the screens said) → narration → build_video.py. A failed check stops with capture/FAIL-*.png.
'use strict'
const path = require('path')
const fs = require('fs')
const { spawn, execFileSync } = require('child_process')
const ROOT = path.resolve(__dirname, '..', '..')
const { _electron: electron } = require(path.join(ROOT, 'node_modules', 'playwright-core'))

const HERE = __dirname
const CAP = process.env.DEMO_CAPTURE_DIR || path.join(HERE, 'capture')
const UD = process.env.DEMO_USER_DATA
if (!UD) throw new Error('DEMO_USER_DATA must point at a copy of the base folder (prepare.sh)')
if (!process.env.DISPLAY) throw new Error('DISPLAY must point at an Xvfb (record.sh)')
const DATASET = process.env.DEMO_DATASET || path.join(process.env.HOME, 'dataset')
const PY = path.join(DATASET, 'services', '.venv', 'bin', 'python')
const RES = { w: 1920, h: 1080 }
const SCALE = 1.5 // 1280×720 of UI, drawn at 1920×1080
fs.rmSync(CAP, { recursive: true, force: true })
fs.mkdirSync(CAP, { recursive: true })

const APP_NAME = '선로·장비 실시간 현황'
const CABLE = process.env.DEMO_CABLE || 'L00130'
const AGENTS = [
  {
    id: 'fault-detector',
    name: '오류 감지 에이전트',
    description: '경보 로그를 묶어 장애 원인·영향을 판정',
    mode: 'answer',
    instructions: [
      '앱이 넘긴 경보 로그(장비·경보 코드·선로·발생 시각)를 출발점으로 장애를 판정한다.',
      '1. AlarmEvent 에서 같은 선로·같은 장비의 앞뒤 30분 경보를 조회해 하나의 사건으로 묶는다.',
      '2. 원인을 정한다 — 선로 양 끝 장비에 LOS·LINK_DOWN 이 함께 나면 선로 절단, 한 장비의 CARD_FAIL 이면 카드 고장.',
      '3. 영향을 조회한다 — 그 선로를 지나는 서비스 회선 수, 서비스 중단 회선, 가입자 수, 이중화 여부.',
      '4. 그 대상에 이미 열린 장애 티켓이 있는지 본다.',
      '답은 한국어 마크다운으로 20줄 이내:',
      '- 첫 줄: **판정: 원인 (대상)** 과 심각도',
      '- 근거 경보 표: 시각 · 장비 · 경보 · 등급 · 포트 (최대 5행)',
      '- 영향: 회선 수 · 서비스 중단 · 가입자 수 · 이중화',
      '- 기존 티켓: 있음(번호) / 없음',
      '- 권하는 조치 한 줄 (예: 선로 절단 티켓 접수 · L00031)',
      '숫자는 조회한 값만 쓴다.',
    ].join('\n'),
    input_hint: '경보 (장비·경보 코드·선로·시각)',
  },
  {
    id: 'fault-responder',
    name: '조치 에이전트',
    description: '오류 판정을 받아 장애 티켓·출동 액션을 계획',
    mode: 'act',
    instructions: [
      '앱이 넘긴 오류 판정(원인·대상·영향)을 받아 맞는 액션 하나를 계획한다. 실행은 사람이 승인한 뒤에만 일어난다.',
      '- 선로 절단 → Cable 의 reportCableCut (대상: 선로 code, content: 원인과 영향 한 줄, detail: 양 끝 장비)',
      '- 장비 카드 고장 → NetworkElement 의 reportCardFailure (slot 포함)',
      '- 대상에 이미 열린 장애 티켓이 있으면 새 티켓 대신 TroubleTicket 의 dispatchFieldWorkOrder',
      '계획하기 전에 대상이 실제로 있는지, 열린 티켓이 없는지 확인한다. 판정이 불분명하면 계획하지 않고 이유를 쓴다.',
      '실행은 사람이 앱의 승인 창(「계획 보기」)에서 한다 — 「실행해」라고 답하라고 쓰지 않는다.',
      '답은 한국어로 3줄 이내: 무엇을 왜 계획했는지, 승인 창에서 실행하면 어느 시스템에 무엇이 기록되는지.',
    ].join('\n'),
    input_hint: '오류 감지 에이전트의 판정',
  },
]
const REQUEST = '미해소 알람과 실시간 로그의 경보 행마다 「오류 분석」 버튼을 달아 주세요. 누르면 화면 오른쪽에 서랍이 열리고, 오류 감지 에이전트에 그 경보(장비·경보 코드·포트·선로·발생 시각)를 넘겨 판정이 생성되는 대로 보여 줍니다. 판정이 끝나면 서랍 아래 「조치 계획」 버튼으로 조치 에이전트에 판정을 넘기고, 계획이 오면 「계획 보기」 버튼으로 승인 창을 엽니다.'

const sleep = (ms) => new Promise((r) => setTimeout(r, ms))
const t0 = Date.now()
const log = (...a) => console.log(`[${((Date.now() - t0) / 1000).toFixed(1).padStart(6)}]`, ...a)

// ── the recording's timeline: scenes (narrated one by one) and the stretches build_video.py speeds up ──
let recStart = 0
let ffmpeg = null
const timeline = { scenes: [], fast: [], facts: {} }
const now = () => (Date.now() - recStart) / 1000
/** a new scene from now until the next one */
function scene(n, title, shows) {
  const s = timeline.scenes
  if (s.length && s[s.length - 1].to == null) s[s.length - 1].to = now()
  s.push({ scene: n, title, shows, from: now(), to: null })
  log(`  ▸ ${n} ${title}`)
}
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

// the dataset's live log generator: FM alarms into MariaDB src_fm (no tickets — those come from the action)
function startGenerator() {
  const g = spawn(PY, ['stream_logs.py', 'run', '--mariadb', '--fault-rate', '0', '--tick', '1', '--run-minutes', '45'],
    { cwd: DATASET, detached: true, stdio: ['ignore', fs.openSync(path.join(CAP, 'generator.log'), 'a'), fs.openSync(path.join(CAP, 'generator.log'), 'a')] })
  g.unref() // it outlives the recording: the injected fault clears ~20 min later, then it stops (--run-minutes)
  return g
}
const inject = () => execFileSync(PY, ['stream_logs.py', 'inject', 'FIBER_CUT', '--target', CABLE, '--duration-min', '12', '--wait'],
  { cwd: DATASET, encoding: 'utf8' }).trim()

async function main() {
  const env = { ...process.env, ONTOLOGY_LITE_USER_DATA: UD, ONTOLOGICAL_STUDIO_LANG: 'ko' }
  delete env.ELECTRON_RUN_AS_NODE
  const app = await electron.launch({ args: [`--force-device-scale-factor=${SCALE}`, '--no-sandbox', ROOT], cwd: ROOT, env })
  const shell = await app.firstWindow()
  let tab = null

  const check = async (n, what, ok) => {
    if (ok) return log(`  ✓ ${what}`)
    await (tab || shell).screenshot({ path: path.join(CAP, `FAIL-${n}.png`) }).catch(() => {})
    throw new Error(`scene ${n}: ${what}`)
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
  // the preview's frame is replaced when the app reloads — read through the current one
  const bodyText = async () => { for (let i = 0; i < 10; i++) { const t = await tab.frameLocator('iframe[data-testid=codeapp-preview]').locator('body').innerText({ timeout: 2000 }).catch(() => null); if (t != null) return t; await sleep(500) } return '' }
  let web = null
  const runs = async () => (await (await fetch(`${web}/codeapps/api/agent-runs`, { headers: { origin: web } })).json())
  let generator = null

  try {
    while (!shell.url().includes('/lite-shell/')) await sleep(200)
    await app.evaluate(({ BrowserWindow }) => { const w = BrowserWindow.getAllWindows()[0]; w.setPosition(0, 0); w.setContentSize(1280, 720) })
    await shell.locator('#rows tr', { hasText: APP_NAME }).first().waitFor({ timeout: 600000 })
    if (await shell.evaluate(() => document.documentElement.dataset.theme) !== 'dark') await shell.locator('#btn-theme').click()
    const status = await shell.evaluate(async () => (await fetch('/app/status')).json())
    web = `http://127.0.0.1:${status.ports.web}`
    generator = startGenerator()
    // what the cut will hit (the inventory and fault APIs the systems are registered from) — for the scene notes and the narration
    const api = async (u) => (await fetch(`http://127.0.0.1:${u}`)).json()
    const c = await api(`28101/cables/${CABLE}`)
    const imp = await api(`28102/impact-analysis?cable=${CABLE}`)
    timeline.facts.cable = { code: CABLE, ...Object.fromEntries(['cable_name', 'layer', 'a_site_name', 'z_site_name', 'a_ne_name', 'z_ne_name', 'route_len_km'].map((k) => [k, (c.cable || c)[k]])) }
    timeline.facts.impactApi = { impact_counts: imp.impact_counts, outage_subscribers: imp.outage_subscribers, total: imp.total }
    await sleep(2500)
    log('shell ready — recording')
    startRecording()
    await sleep(1200)

    // 1 — the project and its live app
    scene(1, 'intro', '홈 화면. 프로젝트 「통신 장애 탐지」(선로·장비·경보·장애 티켓). 최근 항목에 코드 앱 「선로·장비 실시간 현황」.')
    await sleep(5000)
    tab = await openCard('온톨로지 앱', 'view=board')
    const b = tab
    await b.getByTestId('agent-list').waitFor({ timeout: 20000 })
    scene(2, 'live-app', '코드 앱 「선로·장비 실시간 현황」: 서울 지도 위 국사·선로, 미해소 알람(치명·주요·경미 수), 5초마다 갱신되는 실시간 로그(FM 경보).')
    await press(b.locator('.cl-card', { hasText: APP_NAME }).first())
    await b.getByTestId('codeapp-view').waitFor({ timeout: 30000 })
    const fr = b.frameLocator('iframe[data-testid=codeapp-preview]') // follows the frame across reloads
    await until('preview', async () => /미해소 알람/.test(await fr.locator('body').innerText({ timeout: 2000 }).catch(() => '')), 40000)
    await sleep(9000)
    timeline.facts.liveApp = (await bodyText()).slice(0, 1200)
    await press(b.getByTestId('codeapp-back'))
    await b.getByTestId('agent-list').waitFor({ timeout: 10000 })

    // 2 — two Agents
    const makeAgent = async (a, n) => {
      await b.getByTestId('agent-list').scrollIntoViewIfNeeded()
      await press(b.getByTestId('agent-new'))
      await b.getByTestId('agent-form').waitFor()
      await sleep(500)
      await type(b.getByTestId('agent-name'), a.name, 45)
      await b.getByTestId('agent-id').fill('')
      await type(b.getByTestId('agent-id'), a.id, 40)
      await type(b.locator('[data-testid=agent-form] input[placeholder^="무엇을 하는"]'), a.description, 20)
      await press(b.locator(`[data-testid=agent-form] input[type=radio][value=${a.mode}]`), { hold: 900 })
      await b.getByTestId('agent-instructions').click()
      await fast(4, () => b.getByTestId('agent-instructions').pressSequentially(a.instructions, { delay: 6 }))
      await type(b.locator('[data-testid=agent-form] input[placeholder^="예: 고객"]'), a.input_hint, 25)
      await sleep(1200)
      await press(b.getByTestId('agent-save'))
      await b.getByTestId(`agent-${a.id}`).waitFor({ timeout: 10000 })
      await check(n, `saved ${a.id}`, true)
      await sleep(1500)
    }
    scene(3, 'detector', '「＋ 새 Agent」: 이름 「오류 감지 에이전트」, id fault-detector, 모드 「질의」, 지시문(같은 선로·장비의 앞뒤 30분 경보를 묶고, 원인·영향(회선·가입자·이중화)·기존 티켓을 판정, 권하는 조치 한 줄), 입력 안내. 저장.')
    await makeAgent(AGENTS[0], 3)
    scene(4, 'responder', '「＋ 새 Agent」: 「조치 에이전트」, id fault-responder, 모드 「액션 계획」(계획까지만, 실행은 사람 승인). 지시문: 선로 절단 → 선로 절단 티켓 접수(reportCableCut), 카드 고장 → 카드 고장 티켓, 열린 티켓이 있으면 현장 출동 작업지시. 저장 — Agent 목록에 둘.')
    await makeAgent(AGENTS[1], 4)
    await b.locator('[data-testid=agent-form] .ag-actions button', { hasText: '취소' }).click().catch(() => {})
    await b.getByTestId('agent-list').scrollIntoViewIfNeeded()
    await sleep(2500)

    // 3 — the app, in code mode: buttons that call the two Agents
    scene(5, 'wire', '코드 앱을 다시 열고 고칠 점을 말로: 경보 행마다 「오류 분석」 → 오류 감지 에이전트, 판정이 끝나면 「조치 계획」 → 조치 에이전트, 계획이 오면 「계획 보기」로 승인 창. 코딩 에이전트(Claude Code)가 앱 코드를 고친다.')
    await press(b.locator('.cl-card', { hasText: APP_NAME }).first())
    await b.getByTestId('codeapp-view').waitFor({ timeout: 30000 })
    await sleep(1500)
    await b.getByTestId('codeapp-input').click()
    await fast(3, () => b.keyboard.type(REQUEST, { delay: 14 }))
    await sleep(1200)
    await press(b.getByTestId('codeapp-send'))
    await b.getByTestId('codeapp-running').waitFor({ timeout: 20000 })
    const buildSec = await fast(16, async () => {
      const s = Date.now()
      await sleep(4000)
      while (Date.now() - s < 20 * 60000) {
        if (!(await b.getByTestId('codeapp-running').count())) break
        await b.getByTestId('codeapp-thread').evaluate((el) => { el.scrollTop = el.scrollHeight }).catch(() => {})
        await sleep(1000)
      }
      return (Date.now() - s) / 1000
    })
    const state = await b.getByTestId('codeapp-state').innerText().catch(() => '')
    await check(5, `edited: ${state} (${Math.round(buildSec)} s)`, /완료/.test(state))
    timeline.facts.buildSec = buildSec
    timeline.facts.report = (await b.getByTestId('codeapp-thread').innerText()).slice(-2500)
    await sleep(3500)

    // 4 — a fiber cut comes in
    const cab = timeline.facts.cable
    scene(6, 'fault', `선로 ${CABLE}(${cab.a_site_name}–${cab.z_site_name})에 절단이 발생. 몇 초 뒤 실시간 로그와 미해소 알람 맨 위에 양 끝 장비(${cab.a_ne_name}, ${cab.z_ne_name})의 신호 끊김 경보(메트로 선로는 LOS·보호 절체, 액세스 선로는 LINK_DOWN)가 들어오고 알림이 뜬다. 각 행에 「오류 분석」 버튼.`)
    await until('preview after edit', async () => /오류 분석/.test(await fr.locator('body').innerText({ timeout: 2000 }).catch(() => '')), 40000)
    await sleep(2500)
    timeline.facts.inject = inject()
    log('  ' + timeline.facts.inject)
    // the cable was quiet before the cut (DEMO_CABLE), so any alarm row on it is the new fault — the newest is on top
    const losRow = () => fr.locator('tr', { hasText: CABLE }).filter({ has: fr.getByRole('button', { name: '오류 분석' }) }).first()
    await until('new alarm in the app', async () => (await losRow().count().catch(() => 0)) > 0, 60000)
    await check(6, 'the fault shows in the live app', true)
    await sleep(6000)
    timeline.facts.alarms = (await bodyText()).slice(0, 1500)

    // 5 — the detector
    scene(7, 'detect', '새 경보의 「오류 분석」 → 오른쪽 서랍. 오류 감지 에이전트가 경보를 조회해 판정이 생성되는 대로 보인다.')
    const before = (await runs()).total
    await press(losRow().getByRole('button', { name: '오류 분석' }))
    const plan = fr.getByRole('button', { name: '조치 계획' })
    const detectSec = await fast(5, async () => {
      const s = Date.now()
      await sleep(3000)
      while (Date.now() - s < 300000 && await plan.isDisabled().catch(() => true)) await sleep(800)
      return (Date.now() - s) / 1000
    })
    const det = (await runs()).items.find((r) => r.agent === 'fault-detector')
    await check(7, `detector answered (${Math.round(detectSec)} s)`, (await runs()).total > before && det && det.ok)
    timeline.facts.detectSec = detectSec
    timeline.facts.verdict = det.answer
    const drawer = fr.locator('aside, .drawer, [class*=drawer]').filter({ hasText: '판정' }).first()
    scene(8, 'verdict', '판정 결과: 선로 절단(대상 선로), 근거 경보 표(양 끝 장비의 경보), 영향(회선·서비스 중단·가입자·이중화), 기존 티켓 없음, 권하는 조치.')
    for (let i = 0; i < 6; i++) {
      await drawer.evaluate((el) => { const sc = [el, ...el.querySelectorAll('*')].find((x) => x.scrollHeight > x.clientHeight + 20 && /(auto|scroll)/.test(getComputedStyle(x).overflowY)); if (sc) sc.scrollBy({ top: 160, behavior: 'smooth' }) }).catch(() => {})
      await sleep(1700)
    }
    await sleep(1500)

    // 6 — the responder, then a person runs the plan
    scene(9, 'plan', '「조치 계획」 → 조치 에이전트가 판정을 받아 액션을 계획한다 — 선로 절단 장애 티켓 접수(reportCableCut). 아직 아무것도 바뀌지 않았다. 「계획 보기」 버튼.')
    await press(plan)
    const show = fr.getByRole('button', { name: '계획 보기' })
    const planSec = await fast(4, async () => {
      const s = Date.now()
      await show.waitFor({ timeout: 300000 })
      return (Date.now() - s) / 1000
    })
    const resp = (await runs()).items.find((r) => r.agent === 'fault-responder')
    await check(9, `responder planned (${Math.round(planSec)} s): ${resp && resp.plans}`, resp && resp.ok && (resp.plans || []).length > 0)
    timeline.facts.planSec = planSec
    timeline.facts.responder = resp.answer
    await show.scrollIntoViewIfNeeded()
    await sleep(3500)
    scene(10, 'approve', '「계획 보기」 → 승인 창: 액션(선로 절단 장애 티켓 접수), 대상 선로, 정책 판정(허용). 사람이 실행 → 장애 티켓 시스템(TTS)에 티켓이 생긴다. 결과에 티켓 번호.')
    await press(show)
    // the window is drawn by Studio's board page (og-approve.js, open shadow root), not by the app
    const og = b.locator('[data-testid=og-act]')
    await og.waitFor({ timeout: 20000 })
    await until('plan loaded', async () => (await og.locator('[data-do=approve], [data-do=execute]').count()) > 0, 30000)
    await sleep(3500)
    timeline.facts.planWindow = (await og.innerText()).replace(/\s+/g, ' ')
    if (await og.locator('[data-do=approve]').count()) {
      await press(og.locator('[data-do=approve]'))
      await og.locator('[data-do=execute]').waitFor({ timeout: 20000 })
      await sleep(1200)
    }
    await press(og.locator('[data-do=execute]'))
    await og.locator('[data-do=cancel], [data-do=close]').first().waitFor({ timeout: 90000 })
    await sleep(2000)
    const result = (await og.innerText()).replace(/\s+/g, ' ')
    timeline.facts.runWindow = result
    const ticket = (result.match(/TKT-\d{4}-[A-Z0-9]+/) || [])[0] || null
    timeline.facts.ticket = ticket
    await check(10, `executed — ticket ${ticket}`, /성공|완료|실행됨/.test(result))
    await sleep(5000)
    await og.locator('[data-do=close]').first().click().catch(() => {})
    await sleep(2500)

    // 7 — the history
    scene(11, 'history', '갤러리의 「사용 이력」: 오류 감지 에이전트와 조치 에이전트의 실행이 앱 id 와 함께, 요청·답 앞부분·걸린 시간·계획 번호.')
    await press(b.getByTestId('codeapp-back'))
    await b.getByTestId('agent-runs').waitFor({ timeout: 10000 })
    await b.locator('[data-testid=agent-runs] button', { hasText: '새로고침' }).click()
    await sleep(1200)
    await b.getByTestId('agent-runs').scrollIntoViewIfNeeded()
    await sleep(2500)
    const rows = b.locator('[data-testid=agent-runs] tbody tr')
    await check(11, 'both runs in the history', (await rows.count()) >= 2)
    await press(rows.first())
    await sleep(800)
    await b.locator('.ag-run-detail').scrollIntoViewIfNeeded()
    await sleep(5000)
    timeline.facts.history = (await b.getByTestId('agent-runs').innerText()).slice(0, 2000)
    scene(12, 'outro', '마무리: 같은 화면 — 두 Agent 는 프로젝트의 모든 코드 앱이 함께 쓰고, Platform 에 발행하면 보는 사람의 이름·권한으로 돈다.')
    await sleep(6000)
    timeline.scenes[timeline.scenes.length - 1].to = now()
    log('done')
  } finally {
    await stopRecording().catch(() => {})
    timeline.duration = now()
    fs.writeFileSync(path.join(CAP, 'timeline.json'), JSON.stringify(timeline, null, 1))
    await app.close().catch(() => {})
    if (generator && !timeline.facts.inject) { try { process.kill(-generator.pid) } catch {} ; log('log generator stopped (no fault injected)') }
    else if (generator) log(`log generator (pid ${generator.pid}) keeps running until the fault clears — capture/generator.log`)
  }
}
main().catch((e) => { console.error(e); process.exit(1) })
