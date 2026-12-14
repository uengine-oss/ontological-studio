'use strict'
// Ontological Studio — Electron main.
// The services (PostgreSQL → Bolt → portal → Studio …) boot in runtime.js, shared with
// server mode (src/server/index.js); this file adds the window, tabs, menu and tray — and, for
// MCP, the projects that are not open: they run in the background when asked for (mcp-gateway.js).
const { app, BrowserWindow, Menu, shell, ipcMain, dialog, safeStorage } = require('electron')
const fs = require('fs')
const path = require('path')
const tabs = require('./tabs')
const tray = require('./tray')
const { createRuntime, runtimePaths, dataDirs } = require('./runtime')
const { createProjects } = require('./projects')
const { readUserEnv } = require('./services')
const { PREFERRED } = require('./ports')
const { createWorkers, createGateway } = require('./mcp-gateway')
const { createInterchange } = require('./interchange')
const credentials = require('./credentials')
const services = require('./services')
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
// Tests: a keychain entry of their own ("<name> Safe Storage"), not the installed app's.
if (process.env.ONTOLOGY_LITE_KEYCHAIN_NAME) app.setName(process.env.ONTOLOGY_LITE_KEYCHAIN_NAME)
// One instance per data folder (the lock follows userData): a second data folder — a demo,
// a test run — can run next to the everyday one; it allocates its own free ports.
if (!app.requestSingleInstanceLock()) { app.quit(); process.exit(0) }
const userData = app.getPath('userData')
lang.init(app, userData)
// Projects (projects.js): each its own data folder; the app's folder holds the shared settings
// and the default project. ONTOLOGICAL_STUDIO_PROJECT opens another one (recordings, tests).
const projects = createProjects(userData)
if (process.env.ONTOLOGICAL_STUDIO_PROJECT && projects.get(process.env.ONTOLOGICAL_STUDIO_PROJECT)) projects.setActive(process.env.ONTOLOGICAL_STUDIO_PROJECT)
let project = projects.get(projects.active())
// the default project's name is the app's own words (English mode); the others are the user's
const projectName = (p) => (p.id === projects.DEFAULT ? tr(p.name) : p.name)
let dirs = dataDirs(projects.dirOf(project.id), userData)

let win = null

fs.mkdirSync(path.join(userData, 'logs'), { recursive: true })
const logFile = path.join(userData, 'logs', 'desktop.log')
function log(msg) {
  const line = `${new Date().toISOString()} ${msg}\n`
  fs.appendFileSync(logFile, line)
  if (!app.isPackaged) process.stdout.write(line)
}

/** Windows still showing the boot page (at start, and while a project switch boots). */
function bootPages(js) {
  for (const w of tabs.windows()) {
    const wc = w.win.webContents
    if (!w.win.isDestroyed() && wc.getURL().startsWith('file:')) wc.executeJavaScript(js).catch(() => {})
  }
}

function makeRuntime() {
  // which project Studio's MCP serves, and where the others are (ontology_mcp/projects.py)
  process.env.OG_PROJECT_ID = project.id
  process.env.OG_PROJECTS_ROOT = userData
  return createRuntime({
    rt, dirs, log, sample: project.sample !== false, safeStorage,
    hooks: {
      onProgress(step, detail) {
        tray.update()
        bootPages(`window.setStep && setStep(${JSON.stringify(step)}, ${JSON.stringify(tr(detail || ''))})`)
      },
      async afterReady() {
        const first = tabs.windows()[0]
        tabs.ready({ ports: runtime.state.ports, graph: runtime.graph, project })
        if (first) await new Promise((resolve) => first.win.webContents.once('did-finish-load', resolve))
      },
    },
  })
}
let runtime = makeRuntime()
let st = runtime.state

// 파일 › 의미 모델 내보내기/가져오기: Apache Ossie YAML, resources/interchange/ossie.py — the open project's
const interchange = createInterchange({
  runScript: (input) => services.runStudioScript(rt, dirs, runtime.state.ports, runtime.state.sec, runtime.state.kineticEnv,
    path.join(rt.resources, 'interchange', 'ossie.py'), log, input),
  isReady: () => runtime.state.phase === 'ready',
  log,
})

// ── MCP reaches every project (mcp-gateway.js) ──
// The app runs one project — the open one, on the app's ports. Studio's MCP forwards a call for
// any other project to the gateway here, which runs that project in the background (the worker of
// server mode: no window, ports and pid files of its own) and stops it again when nobody has
// called it for a while. Settings, read at start from studio.env (the environment overrides):
//   STUDIO_MCP_BACKGROUND_PROJECTS  how many run next to the open one — 2; each costs about 0.8 GB, 0: none
//   STUDIO_PROJECT_IDLE_MINUTES     a background project stops after this long without a call — 30
//   STUDIO_MCP_GATEWAY_PORT         the gateway's port — 27811; taken: a free one (<userData>/mcp-gateway.json)
const conf = { ...readUserEnv(path.join(userData, 'studio.env')), ...process.env }
const setting = (name, fallback) => { const n = Number(conf[name]); return conf[name] !== undefined && conf[name] !== '' && n >= 0 ? n : fallback }
let switchingTo = null // the project a switch is moving to, until the app's runtime is that project's
/** The projects the app runs itself, for the gateway: the open one, or both sides of a switch. */
function openProjects() {
  const mine = { id: project.id, name: project.name, open: true }
  if (quitting) return [{ ...mine, phase: 'stopping' }]
  if (switchingTo) return [{ ...mine, phase: 'stopping' }, ...(switchingTo.id === project.id ? [] : [{ id: switchingTo.id, name: switchingTo.name, phase: 'starting', open: true }])]
  return [{ ...mine, phase: ['ready', 'error'].includes(st.phase) ? st.phase : 'starting', ports: st.ports, error: st.lastError }]
}
// The default project's folder is the app's own — its ports.json and run/ are the open project's,
// whichever that is. In the background the default project keeps those two elsewhere.
const backgroundDir = (id) => (id === projects.DEFAULT ? path.join(userData, 'mcp-background') : projects.dirOf(id))
const appPorts = () => { try { return Object.values(JSON.parse(fs.readFileSync(path.join(userData, 'ports.json'), 'utf8'))) } catch { return [] } }
// A background project's worker has no keychain (it runs as Node): it asks here, over its fork channel, for one
// secret of its own project's store — the app's own secrets (its PostgreSQL superuser …) or a datasource's
// keychain reference. The gateway passes the project the worker was started for; only names that store keeps,
// decrypted with this process's safeStorage. The value goes back on that channel only and is never logged.
const KEPT_NAME = /^(app\/secrets|ds\/[a-z_][a-z0-9_]*)$/
async function secretFor(id, name) {
  if (!KEPT_NAME.test(name)) throw new Error('보관된 암호의 이름이 아닙니다')
  if (!projects.get(id)) throw new Error('없는 프로젝트입니다')
  const keeper = credentials.createKeeper({ userData: projects.dirOf(id), safeStorage, log })
  if (!keeper.encrypted()) throw new Error('이 PC 에서는 키체인을 쓸 수 없습니다')
  return keeper.resolve(`keychain:${name}`)
}
const background = createWorkers({
  userData, projects, log, script: path.join(__dirname, '..', 'server', 'worker.js'),
  idleMs: setting('STUDIO_PROJECT_IDLE_MINUTES', 30) * 60000,
  max: Math.floor(setting('STUDIO_MCP_BACKGROUND_PROJECTS', 2)),
  open: openProjects,
  workerOptions: (id) => ({
    root: ROOT, resources: rt.resources, lang: lang.lang,
    runDir: path.join(backgroundDir(id), 'run'), portsFile: path.join(backgroundDir(id), 'ports.json'),
    // the open project's ports stay the app's, also while nothing listens on them (a project switch)
    avoidPorts: [...new Set([...Object.values(PREFERRED), ...appPorts(), ...Object.values(st.ports || {}), gateway.port()])].filter(Boolean),
    secrets: true, // its kept secrets come from here (secretFor) — the worker runs as Node, without the keychain
  }),
  secretFor,
  // Electron's own binary as Node, like the portal (services.js). The worker writes its own
  // <project>/logs/project.log; what it could not (a crash before that) lands there too.
  forkOptions: (id) => {
    const logDir = path.join(projects.dirOf(id), 'logs')
    fs.mkdirSync(logDir, { recursive: true })
    const err = fs.openSync(path.join(logDir, 'project.log'), 'a')
    setImmediate(() => fs.closeSync(err)) // the fork that follows has its own copy by then
    return { execPath: process.execPath, env: { ...process.env, ELECTRON_RUN_AS_NODE: '1' }, stdio: ['ignore', 'ignore', err, 'ipc'], windowsHide: true }
  },
})
const gateway = createGateway({ workers: background, projects, file: path.join(userData, 'mcp-gateway.json'), port: setting('STUDIO_MCP_GATEWAY_PORT', 27811) || 27811, fallback: true })

function bootRuntime() {
  log(`프로젝트 ${project.name} (${project.id}) — ${dirs.userData}`)
  // what a crashed run left of this project as a background one would still hold its data folder
  return background.reap(project.id).then(() => runtime.boot()).catch(async (err) => {
    runtime.fail(err)
    tray.update()
    bootPages(`window.setError && setError(${JSON.stringify(String(err.message || err))}, ${JSON.stringify(dirs.logDir)})`)
  })
}

/**
 * Open another project: every tab belongs to the running one, so they close; the services stop
 * and boot again on the other project's folder while the windows show the boot page.
 */
let switchingProject = false
async function switchProject(id) {
  const next = projects.get(id)
  if (!next) throw new Error('없는 프로젝트입니다.')
  if (id === project.id && st.phase !== 'error') return true
  if (switchingProject || runtime.isSwitching() || !['ready', 'error'].includes(st.phase)) throw new Error('지금은 프로젝트를 바꿀 수 없습니다 — 시작이 끝난 뒤 다시 하세요.')
  switchingProject = true
  try {
    log(`프로젝트 전환: ${project.id} → ${id}`)
    projects.setActive(id)
    tabs.reset(projectName(next))
    // MCP may be running the next project in the background: one PostgreSQL data folder cannot be
    // opened twice, so that worker stops first (the gateway starts none for it from here on)
    switchingTo = next
    await Promise.all([runtime.shutdown(), background.release(id)])
    if (quitting) return false
    project = next
    dirs = dataDirs(projects.dirOf(id), userData)
    runtime = makeRuntime()
    st = runtime.state
    switchingTo = null
    buildMenu()
    tray.update()
    bootRuntime()
    return true
  } finally {
    switchingTo = null
    switchingProject = false
  }
}

/** The home's project panel (shell page only — tabs.js). */
async function projectAction(op, arg = {}) {
  if (op === 'list') return { ...projects.list(), running: project.id, switching: switchingProject }
  if (op === 'create') {
    const p = projects.create({ name: arg.name, description: arg.description, sample: !!arg.sample })
    log(`프로젝트 생성: ${p.name} (${p.id}${p.sample ? ', 예제 포함' : ''})`)
    buildMenu()
    if (arg.open) switchProject(p.id).catch((e) => log(`프로젝트 전환 실패: ${e.message}`))
    return p
  }
  if (op === 'update') { const p = projects.update(String(arg.id), arg); buildMenu(); return p }
  if (op === 'switch') { switchProject(String(arg.id)).catch((e) => log(`프로젝트 전환 실패: ${e.message}`)); return true }
  if (op === 'remove') {
    const p = projects.get(String(arg.id))
    if (!p) throw new Error('없는 프로젝트입니다.')
    const w = tabs.focused()
    const { response } = await dialog.showMessageBox(w ? w.win : undefined, {
      type: 'warning', buttons: [tr('삭제'), tr('취소')], defaultId: 1, cancelId: 1,
      message: tr('프로젝트를 삭제할까요?'),
      detail: `${p.name}\n\n${tr('이 프로젝트의 데이터소스·온톨로지·대화·앱·시스템 등록·실행 기록이 모두 지워집니다. 되돌릴 수 없습니다.')}`,
    })
    if (response !== 0) return false
    await background.release(p.id) // MCP may be running it in the background
    projects.remove(p.id)
    log(`프로젝트 삭제: ${p.name} (${p.id})`)
    buildMenu()
    return true
  }
  throw new Error(`unknown op ${op}`)
}

function createWindow() {
  win = new tabs.TabWindow().win
}

/**
 * Menu choice: the runtime restarts Studio's two processes with the new agent; open Studio
 * tabs are then reloaded so they reconnect.
 */
async function switchAgent(choice) {
  if (await runtime.switchAgent(choice)) {
    // background projects read the agent when they start: the next call starts them with the new one
    for (const w of [...background.workers.values()]) background.stop(w)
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
  if (what === 'data') return shell.openPath(dirs.userData).then(() => true)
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
  info: () => ({ ...runtime.info(app.getVersion()), project: { id: project.id, name: project.name, sample: project.sample !== false } }),
  projects: projectAction,
})

function projectMenu() {
  const { projects: list } = projects.list()
  return [
    ...list.map((p) => ({ label: projectName(p), type: 'radio', checked: p.id === project.id, enabled: !switchingProject,
      click: () => switchProject(p.id).catch((e) => dialog.showErrorBox(tr('프로젝트'), e.message)) })),
    { type: 'separator' },
    { label: tr('새 프로젝트…'), click: () => { const w = frontWindow(); w.activate('home'); w.win.webContents.executeJavaScript('window.openProjectDialog && openProjectDialog()').catch(() => {}) } },
    { label: tr('프로젝트 폴더 열기'), click: () => shell.openPath(dirs.userData) },
  ]
}

function buildMenu() {
  const tpl = [
    { role: 'appMenu' },
    { label: tr('파일'), submenu: interchange.menuItems() },
    { role: 'editMenu' },
    { label: tr('프로젝트'), submenu: projectMenu() },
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
      { label: tr('데이터 폴더 열기'), click: () => shell.openPath(dirs.userData) },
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
let quitting = false
function shutdown() {
  quitting = true
  tray.destroy()
  gateway.close()
  return Promise.all([runtime.shutdown(), background.stopAll()])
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
    bootRuntime()
  })
  gateway.listen()
    .then((port) => log(`MCP 프로젝트 게이트웨이 http://127.0.0.1:${port}/projects/<id>/mcp — 열려 있지 않은 프로젝트는 백그라운드로 ${background.max}개까지`))
    .catch((e) => log(`MCP 프로젝트 게이트웨이를 열지 못했습니다 (${e.code || e.message}) — MCP 의 project 지정은 열린 프로젝트에만 닿습니다.`))
  // background projects a crashed run left running (the open one's: bootRuntime)
  for (const p of projects.list().projects) if (p.id !== project.id) background.reap(p.id)
})
