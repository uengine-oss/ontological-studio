// Two 질의·액션 tabs must be told apart by their tab titles: the view name, then the first question of the
// conversation in that tab (overlay/studio-frontend/src/lite/tab-bridge.js). Each tab opened from the home card
// is a conversation of its own, with no 「+」 to press (patches/studio-frontend/0011), and once asked its address
// carries ?session=<that conversation>. Against the real app, new data folder.
//   ONTOLOGY_LITE_USER_DATA=<new folder> node scripts/e2e-tab-title.js [--dev]
'use strict'
const path = require('path')
const { _electron: electron } = require('playwright-core')

const ROOT = path.resolve(__dirname, '..')
const dev = process.argv.includes('--dev')
const UD = process.env.ONTOLOGY_LITE_USER_DATA
if (!UD) throw new Error('ONTOLOGY_LITE_USER_DATA must point at a new data folder')
const APP = path.join(ROOT, 'dist', process.arch === 'arm64' ? 'mac-arm64' : 'mac', 'Ontological Studio.app', 'Contents', 'MacOS', 'Ontological Studio')
const QUESTIONS = ['3일 넘게 늦어진 입고 선적은 어느 협력사 건이야?', 'PCB 납땜 불량 클레임은 어느 고객의 주문에서 나왔나?']
const sleep = (ms) => new Promise((r) => setTimeout(r, ms))
const checks = []
const check = (name, ok, detail) => {
  checks.push({ name, ok: !!ok, detail })
  console.log(`${ok ? '✔' : '✘'} ${name}${detail !== undefined ? ' — ' + JSON.stringify(detail) : ''}`)
  if (!ok) throw new Error(`check failed: ${name}`)
}

async function main() {
  const env = { ...process.env, ONTOLOGY_LITE_USER_DATA: UD, ONTOLOGICAL_STUDIO_LANG: 'ko', ONTOLOGY_LITE_KEYCHAIN_NAME: `Ontological Studio Test ${path.basename(UD)}` }
  delete env.ELECTRON_RUN_AS_NODE
  const app = dev ? await electron.launch({ args: [ROOT], cwd: ROOT, env }) : await electron.launch({ executablePath: APP, env })
  try {
    const shell = await app.firstWindow()
    while (!shell.url().includes('/lite-shell/')) await sleep(200)
    await shell.locator('#rows tr').first().waitFor({ timeout: 60000 })
    const titles = async () => shell.$$eval('.tab:not(.home) .tab-title', (els) => els.map((e) => e.textContent.trim()))
    const tips = async () => shell.$$eval('.tab:not(.home)', (els) => els.map((e) => e.getAttribute('title')))
    const sessions = []
    for (const [i, q] of QUESTIONS.entries()) {
      const before = new Set(app.windows())
      await shell.locator('.tab.home').click()
      await shell.locator('.card').filter({ has: shell.locator('.card-title', { hasText: '질의·액션' }) }).first().click()
      let tab = null
      for (let k = 0; k < 150 && !tab; k++) { tab = app.windows().find((x) => !before.has(x) && x.url().includes('view=act')); if (!tab) await sleep(200) }
      await tab.waitForLoadState('networkidle')
      await sleep(800)
      // A tab from the home card is a new conversation of its own — nothing to press for it.
      const shown = await tab.locator('.msg-user').count()
      check(`tab ${i + 1} opens as a new, empty conversation`, shown === 0, shown)
      const empty = (await titles())[i]
      check(`tab ${i + 1} before asking reads only the view`, empty === '질의·액션', empty)
      await tab.locator('textarea').last().fill(q)
      await tab.locator('.btn-send').click()
      await tab.locator('.msg-user').first().waitFor()
      await sleep(1200)
      await tab.locator('.btn-stop').click().catch(() => {}) // the answer is not what this test is about
      const t = (await titles())[i]
      check(`tab ${i + 1} shows the start of its question`, t.startsWith('질의·액션 · ') && q.startsWith(t.slice('질의·액션 · '.length).replace(/…$/, '')), t)
      // The first message made it a conversation on the server; the tab's address now names it.
      let session = ''
      for (let k = 0; k < 25 && !session; k++) { session = new URL(tab.url()).searchParams.get('session') || ''; if (!session) await sleep(200) }
      check(`tab ${i + 1} address names its conversation`, !!session && session !== 'default' && !session.startsWith('pending_'), tab.url())
      sessions.push(session)
    }
    check('each tab is its own conversation', sessions[0] !== sessions[1], sessions)
    const all = await titles()
    check('the two tabs read differently', all[0] !== all[1], all)
    const tt = await tips()
    check('the tooltip carries the title', tt.every((x, i) => x.startsWith(all[i])), tt)
  } finally {
    await app.close()
  }
}

main().catch((e) => { console.error(e); process.exit(1) })
