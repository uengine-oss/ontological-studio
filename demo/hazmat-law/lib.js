// 촬영 공통부 — 「위험물 관리 법률」 소개 영상 (Studio 데스크톱 앱 + Platform 웹).
//
// 화면은 Xvfb(1920×1080) 전체를 ffmpeg x11grab 으로 끊김 없이 찍는다: capture/<stage>/raw.mp4
// 마커:   capture/<stage>/marks.jsonl {t, kind, ...}   t = 벽시계 초,  kind = start | scene | end | lapse | real | cut | uncut | note
//   start  녹화 시작(이 시각이 raw.mp4 의 0초)
//   scene  장면 시작(id). 다음 scene/end 까지가 그 장면.
//   lapse  여기부터 빨리 보기(에이전트가 일하는 구간), real 로 다시 실속도.
//   cut    여기부터 버림(반복 입력·기다림 등), uncut 으로 다시 씀.
// 화면이 말한 값: capture/<stage>/facts.json  (나레이션은 이 값만 쓴다)
// 촬영이 끝나면 `python3 toframes.py <stage>` 가 raw.mp4 를 build_video.py 가 읽는 프레임(f/*.jpg + frames.jsonl)으로 푼다.
//
// 실행은 run.sh 로:  bash run.sh <script.js> [인자…]   (Xvfb 를 띄우고 DISPLAY 를 준다)
'use strict'
const path = require('path')
const fs = require('fs')
const { spawn } = require('child_process')

const HERE = __dirname
const ROOT = path.resolve(HERE, '..', '..')
const PW = require(path.join(ROOT, 'node_modules', 'playwright-core'))
const RES = { w: 1920, h: 1080 }
const SCALE = 1.5 // 화면은 1280×720 CSS px, 1920×1080 으로 그린다
const sleep = (ms) => new Promise((r) => setTimeout(r, ms))
const T0 = Date.now()
const log = (...a) => console.log(`[${((Date.now() - T0) / 1000).toFixed(1).padStart(7)}]`, ...a)

// 화면에 보이는 커서 — 조작은 CDP 로 페이지에 직접 가므로 X 커서는 움직이지 않는다. DOM 으로 그린다.
const CURSOR = `(() => {
  if (window.top !== window) return
  // 모달 <dialog>(top layer) 위에도 보이도록 popover 로 올린다 — 움직일 때마다 다시 올려 맨 위에 둔다
  const top = (el) => { try { if (el.matches(':popover-open')) el.hidePopover(); el.showPopover() } catch {} }
  const base = { position: 'fixed', left: '0', top: '0', inset: 'auto', margin: '0', padding: '0', border: '0', background: 'transparent', overflow: 'visible', pointerEvents: 'none' }
  const install = () => {
    if (!document.documentElement || document.getElementById('__demo_cursor')) return
    const c = document.createElement('div'); c.id = '__demo_cursor'; c.setAttribute('popover', 'manual')
    c.innerHTML = '<svg width="24" height="24" viewBox="0 0 24 24"><path d="M3 2l7.5 19 2.6-7.9L21 10.5z" fill="#fff" stroke="#111" stroke-width="1.4" stroke-linejoin="round"/></svg>'
    Object.assign(c.style, base, { left: '0', top: '0', width: '24px', height: '24px', zIndex: 2147483647, visibility: window.__chide ? 'hidden' : '',
      transform: 'translate(' + (window.__cx || 640) + 'px,' + (window.__cy || 360) + 'px)', transition: 'transform 0.55s cubic-bezier(.3,.7,.3,1)', filter: 'drop-shadow(0 2px 3px rgba(0,0,0,.45))' })
    const r = document.createElement('div'); r.id = '__demo_ring'; r.setAttribute('popover', 'manual')
    Object.assign(r.style, base, { width: '30px', height: '30px', marginLeft: '-15px', marginTop: '-15px', borderRadius: '50%', boxSizing: 'border-box',
      border: '3px solid #19b8a1', zIndex: 2147483646, opacity: '0' })
    document.documentElement.appendChild(r); document.documentElement.appendChild(c)
    top(r); top(c)
  }
  window.__demoMove = (x, y, ms) => { install(); window.__cx = x; window.__cy = y; const c = document.getElementById('__demo_cursor'); if (!c) return
    if (document.querySelector('dialog[open]')) top(c)
    c.style.transition = 'transform ' + (ms / 1000) + 's cubic-bezier(.3,.7,.3,1)'; c.style.transform = 'translate(' + (x - 3) + 'px,' + (y - 2) + 'px)' }
  window.__demoClick = (x, y) => { install(); const r = document.getElementById('__demo_ring'); if (!r) return; r.style.left = x + 'px'; r.style.top = y + 'px'
    if (document.querySelector('dialog[open]')) { top(r); top(document.getElementById('__demo_cursor')) }
    r.animate([{ opacity: 0.95, transform: 'scale(.4)' }, { opacity: 0, transform: 'scale(1.5)' }], { duration: 520, easing: 'ease-out' }) }
  window.__demoHide = (h) => { window.__chide = !!h; install(); const c = document.getElementById('__demo_cursor'); if (c) c.style.visibility = h ? 'hidden' : '' }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', install); else install()
})()`

class Rec {
  /** stage: 촬영 폴더 이름 (capture/<stage>). 같은 이름으로 다시 찍으면 지우고 새로 만든다. */
  constructor(stage) {
    if (!process.env.DISPLAY) throw new Error('DISPLAY 가 없다 — bash run.sh <script> 로 실행')
    this.stage = stage
    this.dir = path.join(HERE, 'capture', stage)
    fs.rmSync(this.dir, { recursive: true, force: true })
    fs.mkdirSync(this.dir, { recursive: true })
    this.facts = {}
    this.ffmpeg = null
  }

  // ── 녹화 ──
  async startVideo() {
    const out = path.join(this.dir, 'raw.mp4')
    this.ffmpeg = spawn('ffmpeg', ['-y', '-loglevel', 'error', '-f', 'x11grab', '-draw_mouse', '0', '-video_size', `${RES.w}x${RES.h}`, '-framerate', '30',
      '-i', `${process.env.DISPLAY}.0+0,0`, '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '17', '-pix_fmt', 'yuv420p', '-g', '30', out], { stdio: ['pipe', 'inherit', 'inherit'] })
    await sleep(350) // ffmpeg 가 첫 프레임을 잡기까지
    this.mark('start')
    await sleep(300)
  }
  async stopVideo() {
    if (!this.ffmpeg) return
    const done = new Promise((r) => this.ffmpeg.once('close', r))
    this.ffmpeg.stdin.write('q')
    await done
    this.ffmpeg = null
  }
  mark(kind, extra = {}) {
    fs.appendFileSync(path.join(this.dir, 'marks.jsonl'), JSON.stringify({ t: Date.now() / 1000, kind, ...extra }) + '\n')
    log(`— ${kind}`, extra.id || extra.text || '')
  }
  scene(id, title) { this.mark('scene', { id, title }) }
  async end() { await sleep(400); this.mark('end') }
  lapse() { this.mark('lapse') }
  real() { this.mark('real') }
  cut() { this.mark('cut') }
  uncut() { this.mark('uncut') }
  note(text) { this.mark('note', { text }) }
  fact(k, v) { this.facts[k] = v; fs.writeFileSync(path.join(this.dir, 'facts.json'), JSON.stringify(this.facts, null, 2)) }
  /** 화면 한 장(확인용) — capture/<stage>/<name>.png. 그 페이지의 내용만 찍힌다(데스크톱 앱의 탭 줄은 raw.mp4 에만). */
  async shot(page, name) { await page.screenshot({ path: path.join(this.dir, `${name}.png`) }).catch(() => {}) }
  async fail(page, what) {
    if (page) {
      await page.screenshot({ path: path.join(this.dir, 'FAIL.png') }).catch(() => {})
      fs.writeFileSync(path.join(this.dir, 'FAIL.html'), await page.content().catch(() => ''))
    }
    throw new Error(what)
  }

  // ── 앱 띄우기 ──
  /** Studio 데스크톱 앱(Electron, 이 체크아웃의 runtime/)을 그 데이터 폴더로. { app, shell } */
  async launchStudio(userData) {
    if (!userData) throw new Error('DEMO_USER_DATA (Studio 데이터 폴더)가 필요하다')
    const env = { ...process.env, ONTOLOGY_LITE_USER_DATA: userData, ONTOLOGICAL_STUDIO_LANG: 'ko' }
    delete env.ELECTRON_RUN_AS_NODE
    const app = await PW._electron.launch({ args: [`--force-device-scale-factor=${SCALE}`, '--no-sandbox', ROOT], cwd: ROOT, env })
    this.app = app
    app.on('window', (p) => this.adopt(p))
    const shell = await app.firstWindow()
    await this.adopt(shell)
    while (!shell.url().includes('/lite-shell/')) await sleep(200)
    await app.evaluate(({ BrowserWindow }, s) => { const w = BrowserWindow.getAllWindows()[0]; w.setMenuBarVisibility(false); w.setPosition(0, 0); w.setContentSize(s.w, s.h) },
      { w: Math.round(RES.w / SCALE), h: Math.round(RES.h / SCALE) })
    await shell.locator('.card').first().waitFor({ timeout: 600000 })
    if (await shell.evaluate(() => document.documentElement.dataset.theme) !== 'dark') await shell.locator('#btn-theme').click().catch(() => {})
    this.shell = shell
    return { app, shell }
  }
  /** 홈 카드로 탭을 연다 (title: 카드 제목, urlPart: 새 탭 주소에 들어 있는 글자 — 예 'view=build'). 새 탭의 Page. */
  async openCard(title, urlPart, { show = true } = {}) {
    const { app, shell } = this
    const before = new Set(app.windows())
    if (!(await shell.locator('.tab.home.active').count())) await shell.locator('.tab.home').click()
    const card = shell.locator('.card').filter({ has: shell.locator('.card-title', { hasText: title }) }).first()
    if (show) await this.click(shell, card); else await card.click()
    for (let i = 0; i < 200; i++) {
      const p = app.windows().find((x) => !before.has(x) && x.url().includes(urlPart))
      if (p) { await p.waitForLoadState('networkidle').catch(() => {}); await this.adopt(p); await sleep(1200); return p }
      await sleep(200)
    }
    throw new Error(`탭이 열리지 않음: ${title}`)
  }
  /** Platform 등 웹 화면: Xvfb 에 창 테두리 없는 Chromium 을 꽉 채워 띄운다. { browser, ctx, page } */
  async launchWeb(url, { cookies = [] } = {}) {
    const exe = process.env.DEMO_CHROME || path.join(process.env.HOME, '.cache/ms-playwright/chromium-1248/chrome-linux64/chrome')
    const browser = await PW.chromium.launch({ headless: false, executablePath: exe,
      args: ['--no-sandbox', `--force-device-scale-factor=${SCALE}`, `--window-size=${RES.w},${RES.h}`, '--window-position=0,0', '--kiosk', '--hide-scrollbars',
        '--disable-infobars', '--no-first-run', '--lang=ko-KR'] })
    const ctx = await browser.newContext({ viewport: null, locale: 'ko-KR', timezoneId: 'Asia/Seoul' })
    if (cookies.length) await ctx.addCookies(cookies)
    await ctx.addInitScript(CURSOR)
    const page = await ctx.newPage()
    page.on('dialog', (d) => { log('  dialog:', d.message().slice(0, 120)); d.accept().catch(() => {}) })
    this.browser = browser
    await page.goto(url, { waitUntil: 'networkidle' })
    return { browser, ctx, page }
  }
  /** 그 페이지에 보이는 커서를 단다 (새로 고침 뒤에도). */
  async adopt(page) {
    await page.addInitScript(CURSOR).catch(() => {})
    await page.evaluate(CURSOR).catch(() => {})
    if (!page.__demoDialog) { page.__demoDialog = true; page.on('dialog', (d) => { log('  dialog:', d.message().slice(0, 120)); d.accept().catch(() => {}) }) }
  }
  async close() {
    await this.stopVideo().catch(() => {})
    if (this.app) await this.app.close().catch(() => {})
    if (this.browser) await this.browser.close().catch(() => {})
  }

  // ── 조작 (커서가 보이게). page 는 그 요소가 있는 Page (iframe 안 요소도 그 Page 를 준다) ──
  async point(page, loc, ms = 550) {
    loc = loc.first()
    await loc.scrollIntoViewIfNeeded().catch(() => {})
    const b = await loc.boundingBox()
    if (!b) throw new Error('no box')
    const x = b.x + Math.min(b.width / 2, 60), y = b.y + b.height / 2
    await page.evaluate(([x, y, ms]) => window.__demoMove && window.__demoMove(x, y, ms), [x, y, ms]).catch(() => {})
    await sleep(ms + 120)
    return { x, y }
  }
  async click(page, loc, { pause = 450, move = 550 } = {}) {
    loc = loc.first()
    await loc.waitFor({ state: 'visible', timeout: 30000 })
    const { x, y } = await this.point(page, loc, move)
    await page.evaluate(([x, y]) => window.__demoClick && window.__demoClick(x, y), [x, y]).catch(() => {})
    await sleep(120)
    await loc.click()
    await sleep(pause)
  }
  async type(page, loc, text, { delay = 55, clear = true } = {}) {
    loc = loc.first()
    await this.click(page, loc, { pause: 150 })
    if (clear) await loc.fill('').catch(() => {})
    if (delay > 0) await loc.pressSequentially(text, { delay }); else await loc.fill(text)
    await sleep(350)
  }
  async hideCursor(page, hide = true) { await page.evaluate((h) => window.__demoHide && window.__demoHide(h), hide).catch(() => {}) }
  async until(what, fn, maxMs = 60000, every = 500) {
    const s = Date.now()
    while (Date.now() - s < maxMs) {
      if (await fn().catch(() => false)) return true
      await sleep(every)
    }
    throw new Error(`timed out: ${what}`)
  }
}

module.exports = { Rec, sleep, log, HERE, ROOT, RES, SCALE, PW }
