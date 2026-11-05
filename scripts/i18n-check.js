// English mode check: starts the app in English (fresh data folder), opens every home card as a tab
// and reports the Korean still on screen — what the translator could not translate
// (osI18n.missing()) and any Hangul left in the page text. Screenshots in docs/i18n/.
//   I18N_USER_DATA=<new folder> node scripts/i18n-check.js [--dev]
'use strict'
const path = require('path')
const fs = require('fs')
const { _electron: electron } = require('playwright-core')

const ROOT = path.resolve(__dirname, '..')
const OUT = path.join(ROOT, 'docs', 'i18n')
const UD = process.env.I18N_USER_DATA
if (!UD) throw new Error('I18N_USER_DATA must point at a (new) data folder')
const dev = process.argv.includes('--dev')
const APP = path.join(ROOT, 'dist', process.arch === 'arm64' ? 'mac-arm64' : 'mac', 'Ontological Studio.app', 'Contents', 'MacOS', 'Ontological Studio')
const CARDS = ['Build Ontology', 'Ask & Act', 'Data Sources', 'Ontological Portal', 'Ontology Apps', 'Quality Review', 'Systems']
const sleep = (ms) => new Promise((r) => setTimeout(r, ms))
const HANGUL = /[가-힣]/

async function korean(page) {
  return page.evaluate((src) => {
    const re = new RegExp(src)
    const missing = (window.osI18n && window.osI18n.missing()) || []
    const left = [...new Set(document.body.innerText.split('\n').map((l) => l.trim()).filter((l) => re.test(l)))]
    return { lang: window.osI18n && window.osI18n.lang, missing, left }
  }, HANGUL.source).catch((e) => ({ error: e.message }))
}

async function main() {
  fs.mkdirSync(OUT, { recursive: true })
  const env = { ...process.env, ONTOLOGY_LITE_USER_DATA: UD, ONTOLOGICAL_STUDIO_LANG: 'en', ONTOLOGY_LITE_KEYCHAIN_NAME: process.env.ONTOLOGY_LITE_KEYCHAIN_NAME || 'Ontological Studio Test i18n' }
  delete env.ELECTRON_RUN_AS_NODE
  const app = dev ? await electron.launch({ args: [ROOT], cwd: ROOT, env }) : await electron.launch({ executablePath: APP, env })
  const report = {}
  try {
    const shell = await app.firstWindow()
    while (!shell.url().includes('/lite-shell/')) await sleep(200)
    await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows()[0].setContentSize(1280, 720))
    await shell.locator('#rows tr').first().waitFor({ timeout: 300000 })
    await sleep(2500)
    await shell.screenshot({ path: path.join(OUT, '00-home.png') })
    report.home = await korean(shell)
    for (const [i, title] of CARDS.entries()) {
      const before = new Set(app.windows())
      await shell.locator('.tab.home').click()
      await shell.locator('.card').filter({ has: shell.locator('.card-title', { hasText: title }) }).first().click()
      let tab = null
      for (let k = 0; k < 150 && !tab; k++) { tab = app.windows().find((x) => !before.has(x)) || null; if (!tab) await sleep(200) }
      if (!tab) { report[title] = { error: 'no tab' }; continue }
      await tab.waitForLoadState('networkidle').catch(() => {})
      await sleep(3500)
      await tab.screenshot({ path: path.join(OUT, `${String(i + 1).padStart(2, '0')}-${title.replace(/\W+/g, '-').toLowerCase()}.png`) })
      report[title] = await korean(tab)
    }
  } finally {
    fs.writeFileSync(path.join(OUT, 'report.json'), JSON.stringify(report, null, 1))
    await app.close()
  }
  for (const [k, v] of Object.entries(report)) {
    console.log(`${k}: lang=${v.lang} missing=${(v.missing || []).length} left=${(v.left || []).length}${v.error ? ' ' + v.error : ''}`)
    for (const l of (v.left || []).slice(0, 8)) console.log('   ·', l.slice(0, 100))
  }
}
main().catch((e) => { console.error(e); process.exit(1) })
