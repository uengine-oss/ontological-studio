// App and tray icons from the one-colour brand artwork (src/renderer/brand-box*.svg, made by
// scripts/make-brand.py), rendered by Electron itself — no SVG rasteriser needed.
//   env -u ELECTRON_RUN_AS_NODE npx electron scripts/make-icon.js [--preview <dir>]   (npm run icon)
// Writes
//   build/icon.png                       1024², macOS icon grid (824² tile, radius 185) — electron-builder
//   resources/tray/trayTemplate{,@2x}.png  menu bar icon: one colour (black + alpha), macOS tints it
//   resources/tray/tray{,@2x}.png          the same in colour, for platforms without template images
//   build/dmg-background{,@2x}.png         the installer window (540×380pt): drag the app onto Applications
'use strict'
const { app, BrowserWindow } = require('electron')
const fs = require('fs')
const path = require('path')

const ROOT = path.resolve(__dirname, '..')
const read = (f) => fs.readFileSync(path.join(ROOT, 'src', 'renderer', f), 'utf8')
const BOX = read('brand-box.svg')          // black box, mark cut out
const BOX_SMALL = read('brand-box-small.svg') // wider gaps, for menu bar sizes
const LOCKUP = read('brand-lockup.svg')
// DMG window, points; icon centres must match electron-builder.yml (dmg.contents)
const DMG = { w: 540, h: 380, app: [140, 200], apps: [400, 200] }
// menu bar: 18pt square
const TRAY_H = 18
const TRAY_W = 18

let win = null
async function render(html, width, height = width) {
  // one window for every render: closing the last window would start the app's quit
  if (!win) win = new BrowserWindow({ show: false, width, height, transparent: true, frame: false, webPreferences: { offscreen: true } })
  win.setContentSize(width, height)
  await win.loadURL(`data:text/html;charset=utf-8,${encodeURIComponent(html)}`)
  await new Promise((r) => setTimeout(r, 300))
  const img = await win.webContents.capturePage({ x: 0, y: 0, width, height })
  return img.resize({ width, height, quality: 'best' }) // capture is at device scale
}

const page = (body, bg = 'transparent', css = '') => `<!doctype html><html><head><style>
  html,body{margin:0;width:100%;height:100%;background:${bg};overflow:hidden}
  /* the app icon is the box itself on the macOS tile grid (824² at 100,100; the box's corner
     is the tile's): a white plate under it turns the cut-out mark white */
  .tile{position:absolute;left:100px;top:100px;width:824px;height:824px}
  .tile .plate{position:absolute;inset:24px;border-radius:160px;background:#fff}
  .tile svg{position:absolute;inset:0;width:824px;height:824px}
  .row{display:flex;gap:0;height:100%} .row div{flex:1;display:grid;place-items:center} .row svg{width:70%}
  .fit svg{display:block;width:100%;height:100%}
  ${css}
</style></head><body>${body}</body></html>`

/** The small box at w×h: drawn 8× larger and scaled down, for clean edges at menu bar sizes.
 *  `inverted` draws it white (for dark taskbars on platforms without template images). */
async function trayPng(w, h, { inverted }) {
  const S = 8
  const css = inverted ? '.fit{filter:invert(1)}' : ''
  const img = await render(page(`<div class="fit" style="width:${w * S}px;height:${h * S}px">${BOX_SMALL}</div>`, 'transparent', css), w * S, h * S)
  return img.resize({ width: w, height: h, quality: 'best' }).toPNG()
}

app.whenReady().then(async () => {
  try {
    fs.mkdirSync(path.join(ROOT, 'build'), { recursive: true })
    fs.writeFileSync(path.join(ROOT, 'build', 'icon.png'), (await render(page(`<div class="tile"><div class="plate"></div>${BOX}</div>`), 1024)).toPNG())
    const tray = path.join(ROOT, 'resources', 'tray')
    fs.mkdirSync(tray, { recursive: true })
    // template: black + alpha — macOS tints it; the cut-out mark stays see-through
    for (const [name, inverted] of [['trayTemplate', false], ['tray', true]]) {
      fs.writeFileSync(path.join(tray, `${name}.png`), await trayPng(TRAY_W, TRAY_H, { inverted }))
      fs.writeFileSync(path.join(tray, `${name}@2x.png`), await trayPng(TRAY_W * 2, TRAY_H * 2, { inverted }))
    }
    // installer window: lockup, an arrow from the app to Applications, one line of instruction
    const dmgHtml = (k) => page(`
      <div style="position:absolute;inset:0;background:linear-gradient(#ffffff,#f1f3f6)"></div>
      <div style="position:absolute;left:${32 * k}px;top:${30 * k}px;height:${30 * k}px">${LOCKUP.replace('<svg', `<svg style="height:${30 * k}px;width:auto"`)}</div>
      <svg style="position:absolute;left:0;top:0" width="${DMG.w * k}" height="${DMG.h * k}" viewBox="0 0 ${DMG.w} ${DMG.h}">
        <path d="M${DMG.app[0] + 62} ${DMG.app[1]} H${DMG.apps[0] - 70}" stroke="#18b6a0" stroke-width="3" stroke-linecap="round"/>
        <path d="M${DMG.apps[0] - 82} ${DMG.app[1] - 10} L${DMG.apps[0] - 68} ${DMG.app[1]} L${DMG.apps[0] - 82} ${DMG.app[1] + 10}" fill="none" stroke="#18b6a0" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"/>
      </svg>
      <div style="position:absolute;left:0;right:0;top:${296 * k}px;text-align:center;font:600 ${14 * k}px -apple-system,'Apple SD Gothic Neo',sans-serif;color:#20252e">Applications 폴더로 끌어 놓으면 설치됩니다</div>
      <div style="position:absolute;left:0;right:0;top:${322 * k}px;text-align:center;font:${11.5 * k}px -apple-system,'Apple SD Gothic Neo',sans-serif;color:#6b7684">Apple Silicon · macOS 13 이상 · 첫 실행에 데이터베이스를 준비합니다</div>`, '#ffffff')
    for (const [k, name] of [[1, 'dmg-background.png'], [2, 'dmg-background@2x.png']]) {
      fs.writeFileSync(path.join(ROOT, 'build', name), (await render(dmgHtml(k), DMG.w * k, DMG.h * k)).toPNG())
    }
    const i = process.argv.indexOf('--preview')
    if (i > 0) {
      const dir = process.argv[i + 1]
      const html = page(`<div class="row"><div style="background:#14171c"><div style="width:70%;filter:invert(1)">${LOCKUP}</div></div><div style="background:#ffffff"><div style="width:70%">${LOCKUP}</div></div></div>`)
      fs.writeFileSync(path.join(dir, 'brand-preview.png'), (await render(html, 1024)).toPNG())
    }
    console.log(`build/icon.png, build/dmg-background{,@2x}.png, resources/tray/{trayTemplate,tray}{,@2x}.png (${TRAY_W}×${TRAY_H}pt)`)
  } catch (e) { console.error(e); process.exitCode = 1 }
  app.quit()
})
