'use strict'
// Ontological Studio — Electron main.
// The services (PostgreSQL → Bolt → portal → Studio …) boot in runtime.js, shared with
// server mode (src/server/index.js); this file adds the window, tabs, menu and tray.
const { app, BrowserWindow, Menu, shell, ipcMain } = require('electron')
const fs = require('fs')
const path = require('path')
const tabs = require('./tabs')
const tray = require('./tray')
const { createRuntime, runtimePaths, dataDirs } = require('./runtime')
const lang = require('./lang')
const { tr } = lang

// ── where things live ──
const ROOT = app.isPackaged ? process.resourcesPath : path.resolve(__dirname, '..', '..')
const rt = runtimePaths(ROOT, app.isPackaged ? path.join(process.resourcesPath, 'resources') : path.join(ROOT, 'resources'))
// License, additional terms (developer credit), trademark policy, third-party notices — electron-builder.yml
const LEGAL = app.isPackaged ? path.join(process.resourcesPath, 'legal') : ROOT
// The app was called "Ontology Studio Lite"; its data folder follows the name once. Not while
// that app still runs from it (its PostgreSQL holds the folder) — then this run uses it in place.
let migrated = ''
function migrateUserData() {
  const now = app.getPath('userData')
  const old = path.join(app.getPath('appData'), 'Ontology Studio Lite')
  // "has data" = a database. The new folder may already exist with only Electron's own files
  // (any earlier start under the new name creates it) — those give way to the old folder's.
  const hasData = (d) => fs.existsSync(path.join(d, 'pgdata'))
  if (hasData(now) || !hasData(old)) return
  const alive = (f) => { try { return process.kill(Number(fs.readFileSync(f, 'utf8').split('\n')[0]), 0) } catch { return false } }
  if (alive(path.join(old, 'pgdata', 'postmaster.pid')) || alive(path.join(old, 'run', 'postgres.pid'))) {
    app.setPath('userData', old); migrated = `이전 이름의 데이터 폴더를 그대로 씁니다(그 앱이 실행 중): ${old}`
    return
  }
  try {
    if (!fs.existsSync(now)) fs.renameSync(old, now)
    else {
      for (const name of fs.readdirSync(old)) {
        fs.rmSync(path.join(now, name), { recursive: true, force: true })
        fs.renameSync(path.join(old, name), path.join(now, name))
      }
      fs.rmdirSync(old)
    }
    migrated = `데이터 폴더를 새 이름으로 옮겼습니다: ${old} → ${now}`
  } catch (e) {
    app.setPath('userData', old); migrated = `데이터 폴더를 옮기지 못해 이전 위치를 씁니다: ${e.message}`
  }
}
const customUserData = process.env.ONTOLOGICAL_STUDIO_USER_DATA || process.env.ONTOLOGY_LITE_USER_DATA
if (customUserData) app.setPath('userData', customUserData)
else migrateUserData()
// One instance per data folder (the lock follows userData): a second data folder — a demo,
// a test run — can run next to the everyday one; it allocates its own free ports.
if (!app.requestSingleInstanceLock()) { app.quit(); process.exit(0) }
const userData = app.getPath('userData')
lang.init(app, userData)
const dirs = dataDirs(userData)

let win = null

fs.mkdirSync(dirs.logDir, { recursive: true })
const logFile = path.join(dirs.logDir, 'desktop.log')
function log(msg) {
  const line = `${new Date().toISOString()} ${msg}\n`
  fs.appendFileSync(logFile, line)
  if (!app.isPackaged) process.stdout.write(line)
}

const runtime = createRuntime({
  rt, dirs, log,
  hooks: {
    onProgress(step, detail) {
      tray.update()
      if (win && !win.isDestroyed() && win.webContents.getURL().startsWith('file:')) {
        win.webContents.executeJavaScript(`window.setStep && setStep(${JSON.stringify(step)}, ${JSON.stringify(tr(detail || ''))})`).catch(() => {})
      }
    },
    async afterReady() {
      tabs.ready({ ports: runtime.state.ports, graph: runtime.graph })
      await new Promise((resolve) => win.webContents.once('did-finish-load', resolve))
    },
  },
})
const st = runtime.state

function createWindow() {
  win = new tabs.TabWindow().win
}

/**
 * Menu choice: the runtime restarts Studio's two processes with the new agent; open Studio
 * tabs are then reloaded so they reconnect.
 */
async function switchAgent(choice) {
  if (await runtime.switchAgent(choice)) {
    for (const w of tabs.windows()) {
      for (const t of w.tabs) if (t.target.kind === 'studio') t.view.webContents.reload()
      w.win.webContents.executeJavaScript('typeof load === "function" && load()').catch(() => {})
    }
  }
  buildMenu()
}

function agentMenu() {
  const found = runtime.detectAgentClis()
  const want = runtime.readUserEnv()
  const backend = (want.AGENT_BACKEND || 'cliagents').toLowerCase()
  const id = want.EXTERNAL_AGENT_ID === 'codex' ? 'codex' : 'claude-code'
  const item = (key, label, enabled) => ({
    label, type: 'radio', enabled: enabled && !runtime.isSwitching(),
    checked: key === 'deepagents' ? backend !== 'cliagents' : backend === 'cliagents' && id === key,
    click: () => switchAgent(key),
  })
  return [
    item('claude-code', `Claude Code${found['claude-code'] ? '' : tr(' (설치 안 됨)')}`, !!found['claude-code']),
    item('codex', `Codex${found.codex ? '' : tr(' (설치 안 됨)')}`, !!found.codex),
    item('deepagents', tr('내장 에이전트 (OpenAI 호환 키)'), true),
  ]
}

// Shell actions (title bar buttons, home cards, tray menu). Fixed targets only.
function shellOpen(what) {
  if (what === 'settings') return shell.openPath(dirs.userEnv).then(() => true)
  if (what === 'logs') return shell.openPath(dirs.logDir).then(() => true)
  if (what === 'data') return shell.openPath(userData).then(() => true)
  if (what === 'portal' && st.ports) return shell.openExternal(`http://127.0.0.1:${st.ports.portal}/`).then(() => true)
  return Promise.resolve(false)
}

/** The window the user is in (or the first one), brought forward. */
function frontWindow() {
  const w = tabs.focused() || new tabs.TabWindow()
  if (w.win.isMinimized()) w.win.restore()
  w.win.show(); w.win.focus()
  return w
}

// Ontological portal: natural language → Cypher, through the CLI agent (src/main/nl2cypher.js)
ipcMain.handle('lite:nl2cypher', (_e, req) => runtime.translate(req))

tabs.wireIpc({
  open: shellOpen,
  info: () => runtime.info(app.getVersion()),
})

function buildMenu() {
  const tpl = [
    { role: 'appMenu' },
    { role: 'editMenu' },
    { label: tr('탭'), submenu: tabs.menuItems() },
    { label: tr('보기'), submenu: [{ role: 'resetZoom' }, { role: 'zoomIn' }, { role: 'zoomOut' }, { type: 'separator' }, { role: 'togglefullscreen' },
      { type: 'separator' }, { label: tr('언어'), submenu: [['ko', '한국어'], ['en', 'English']].map(([code, label]) => (
        { label, type: 'radio', checked: lang.lang === code, click: () => switchLanguage(code) })) }] },
    { label: tr('런타임'), submenu: [
      { label: tr('Ontological 포털 탭 열기'), click: () => { const w = BrowserWindow.getFocusedWindow(); const tw = tabs.windows().find((x) => x.win === w) || tabs.windows()[0]; if (st.ports && tw) tw.open({ kind: 'portal' }) } },
      { label: tr('Ontological 포털을 브라우저에서 열기'), click: () => st.ports && shell.openExternal(`http://127.0.0.1:${st.ports.portal}/`) },
      { type: 'separator' },
      { label: tr('에이전트'), submenu: agentMenu() },
      { type: 'separator' },
      { label: tr('설정 파일 열기 (studio.env)'), click: () => shell.openPath(dirs.userEnv) },
      { label: tr('로그 폴더 열기'), click: () => shell.openPath(dirs.logDir) },
      { label: tr('데이터 폴더 열기'), click: () => shell.openPath(userData) },
    ] },
    { role: 'windowMenu' },
    { role: 'help', submenu: [
      { label: tr('라이선스와 오픈소스 고지'), click: () => shell.openPath(LEGAL) },
      { label: tr('유엔진솔루션즈 웹사이트 (www.uengine.org)'), click: () => shell.openExternal('https://www.uengine.org') },
    ] },
  ]
  Menu.setApplicationMenu(Menu.buildFromTemplate(tpl))
}

/** Menu 보기 › 언어: saved in the data folder, the app restarts in that language. */
function switchLanguage(code) {
  if (code === lang.lang) return
  lang.save(code)
  app.relaunch()
  app.quit()
}

let stopping = null
function shutdown() {
  tray.destroy()
  return runtime.shutdown()
}

app.on('second-instance', () => {
  const w = tabs.windows()[0]
  if (w) { if (w.win.isMinimized()) w.win.restore(); w.win.focus() }
})
app.on('window-all-closed', () => app.quit())
app.on('before-quit', (e) => {
  if (stopping === 'done') return
  e.preventDefault()
  shutdown().finally(() => { stopping = 'done'; app.quit() })
})
for (const sig of ['SIGINT', 'SIGTERM']) process.on(sig, () => app.quit())

app.whenReady().then(() => {
  // the About panel carries the developer credit too (LICENSE-ADDITIONAL-TERMS.md §1)
  app.setAboutPanelOptions({
    applicationName: 'Ontological Studio', applicationVersion: app.getVersion(),
    copyright: 'Copyright © 2026 uEngine Solutions (유엔진솔루션즈)\nGNU AGPL v3 with additional terms — see Help › ' + tr('라이선스와 오픈소스 고지'),
    credits: tr('유엔진솔루션즈 개발') + ' — https://www.uengine.org', website: 'https://www.uengine.org',
  })
  // the packaged app gets its icon from the bundle; `npm start` would show Electron's
  if (!app.isPackaged && process.platform === 'darwin') app.dock.setIcon(path.join(ROOT, 'build', 'icon.png'))
  buildMenu()
  createWindow()
  tray.create({
    resources: rt.resources,
    phase: () => st.phase,
    agent: () => st.agent,
    home: () => frontWindow().activate('home'),
    open: (target) => frontWindow().open(target),
    newWindow: () => new tabs.TabWindow(),
    shellOpen,
    quit: () => app.quit(),
  })
  win.webContents.once('did-finish-load', () => {
    if (migrated) log(migrated)
    runtime.boot().catch(async (err) => {
      runtime.fail(err)
      tray.update()
      if (win && !win.isDestroyed()) {
        win.webContents.executeJavaScript(`window.setError && setError(${JSON.stringify(String(err.message || err))}, ${JSON.stringify(dirs.logDir)})`).catch(() => {})
      }
    })
  })
})
