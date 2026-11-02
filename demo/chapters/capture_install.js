// 1장(설치와 첫 실행) 영상용 화면: 새 데이터 폴더로 띄워 첫 실행 부팅 화면을 단계마다, 이어서 홈 화면.
//   DEMO_USER_DATA=<새 폴더> node capture_install.js      → capture/extra/boot-*.png · home.png
//   CAPTURE_LANG=en …                                      영어 모드 → capture/extra-en
'use strict'
const path = require('path')
const fs = require('fs')
const ROOT = path.resolve(__dirname, '..', '..')
const { _electron: electron } = require(path.join(ROOT, 'node_modules', 'playwright-core'))

const EN = process.env.CAPTURE_LANG === 'en'
const OUT = path.join(__dirname, 'capture', EN ? 'extra-en' : 'extra')
const UD = process.env.DEMO_USER_DATA
if (!UD) throw new Error('DEMO_USER_DATA must point at a (new) data folder')
const sleep = (ms) => new Promise((r) => setTimeout(r, ms))

async function main() {
  fs.mkdirSync(OUT, { recursive: true })
  for (const f of fs.readdirSync(OUT)) if (/^boot-|^home/.test(f)) fs.rmSync(path.join(OUT, f))
  const env = { ...process.env, ONTOLOGY_LITE_USER_DATA: UD, ONTOLOGICAL_STUDIO_LANG: EN ? 'en' : 'ko' }
  delete env.ELECTRON_RUN_AS_NODE
  const app = await electron.launch({ args: [ROOT], cwd: ROOT, env })
  try {
    const win = await app.firstWindow()
    await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows()[0].setContentSize(1280, 720))
    // 부팅 화면: 글자가 바뀔 때만 한 장씩
    let last = '', n = 0
    while (!win.url().includes('/lite-shell/')) {
      const text = await win.evaluate(() => document.body.innerText).catch(() => '')
      if (text && text !== last) {
        last = text
        await win.screenshot({ path: path.join(OUT, `boot-${String(++n).padStart(2, '0')}.png`) }).catch(() => {})
        console.log(`boot-${n}: ${text.replace(/\s+/g, ' ').slice(0, 100)}`)
      }
      await sleep(250)
    }
    await win.locator('#rows tr').first().waitFor({ timeout: 300000 })
    if (await win.evaluate(() => document.documentElement.dataset.theme) === 'dark') await win.locator('#btn-theme').click()
    await sleep(2500)
    await win.screenshot({ path: path.join(OUT, 'home.png') })
    console.log('home:', (await win.evaluate(() => document.body.innerText)).replace(/\s+/g, ' ').slice(0, 300))
  } finally {
    await app.close()
  }
}
main().catch((e) => { console.error(e); process.exit(1) })
