// Screens for three tutorial chapters, taken in the real app (dev run, a NEW data folder):
//   credentials            — 원천 암호 보관: storage badges, the 「암호 보관」 box, connecting a source by
//                            keychain reference, the source's password changing, 「암호 바꾸기」, a
//                            datasource made the old way (DB 평문) and how a restart moves it
//   suggest-relationships  — 관계 제안: erp · wms · crm measured for a new graph `scm`, the evidence table,
//                            the rejected candidates, the relationships created, a three-hop query over them
//   answerability          — 답변 가능 판정: ontology_check_answerable called over MCP (JSON kept for the
//                            video slides) and the 질의·액션 agent calling it before it answers
//
//   DEMO_USER_DATA=<new folder> SITE_DIR=<homepage clone> node capture_grounding.js
//   CAPTURE_LANG=en …           English mode (English questions; images under en/docs/…/img, raws in capture/extra-en)
//   SHOTS=credentials,suggest,answer   only these parts (default: all, in that order)
//   KEEP=1                      leave the app running at the end
//
// Window 1280×720 (tab strip 38 + tab), light theme, each shot = the shell's strip on top of the active
// tab, as the window shows it. Raw PNGs (device pixels) → capture/extra[-en]/<name>.png (the chapter
// videos crop them with "cap:"), WebP 1600 px wide → <SITE_DIR>/[en/]docs/ontological-studio/img/<name>.webp
// and the same into capture/site (what build.py reads). capture/extra[-en]/grounding-report.json lists
// the Korean still on each English screen and what the agent answered.
// The keychain entry is ONTOLOGY_LITE_KEYCHAIN_NAME (default "Ontological Studio Test chapters"); delete it
// afterwards: security delete-generic-password -s "Ontological Studio Test chapters Safe Storage"
'use strict'
const path = require('path')
const fs = require('fs')
const { execFileSync } = require('child_process')
const ROOT = path.resolve(__dirname, '..', '..')
const { _electron: electron } = require(path.join(ROOT, 'node_modules', 'playwright-core'))
const neo4j = require(path.join(ROOT, 'node_modules', 'neo4j-driver'))

const HERE = __dirname
const EN = process.env.CAPTURE_LANG === 'en'
const UD = process.env.DEMO_USER_DATA
if (!UD) throw new Error('DEMO_USER_DATA must point at a (new) data folder')
const KC = process.env.ONTOLOGY_LITE_KEYCHAIN_NAME || 'Ontological Studio Test chapters'
const RAW = path.join(HERE, 'capture', EN ? 'extra-en' : 'extra')
const IMG = (site) => path.join(site, EN ? 'en' : '', 'docs', 'ontological-studio', 'img')
const OUTS = [...new Set([process.env.SITE_DIR, path.join(HERE, 'capture', 'site')].filter(Boolean))].map(IMG)
const PARTS = new Set((process.env.SHOTS || 'credentials,suggest,answer').split(',').map((s) => s.trim()))
const PSQL = path.join(ROOT, 'runtime', 'pg', 'bin', 'psql')
const W = 1280, H = 720, STRIP = 38

// what the chapters type (src/credentials.md · suggest-relationships.md · answerability.md, and src-en)
const T = EN ? {
  ds: 'Data Sources', act: 'Ask & Act', portal: 'Ontological Portal',
  ask1: 'What was our advertising spend last quarter?', ask1Mentions: ['advertising spend'],
  ask2: 'Which inbound shipments are more than 3 days late, and which supplier are they for?', ask2Mentions: ['inbound shipments', 'supplier'],
  ask3: 'What are the open purchase orders of supplier S-KR-01?', ask3Mentions: ['S-KR-01', 'supplier', 'purchase orders'],
} : {
  ds: '데이터소스', act: '질의·액션', portal: 'Ontological Portal',
  ask1: '지난 분기 광고비는?', ask1Mentions: ['광고비'],
  ask2: '3일 넘게 늦어진 입고 선적은 어느 협력사 건이야?', ask2Mentions: ['입고 선적', '협력사'],
  ask3: 'S-KR-01 협력사의 미결 발주는?', ask3Mentions: ['S-KR-01', '협력사', '발주'],
}
const HOP = `MATCH (sh:Shipment)-[:REF_PO]->(po:PurchaseOrder)-[:SUPPLIER]->(s:Supplier)
WHERE sh.delay_days > 3
RETURN sh.shipment_no, sh.delay_days, po.po_id, s.name`

const DROP_ROLE = "DO $$BEGIN IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'erp2_ro') THEN DROP OWNED BY erp2_ro; DROP ROLE erp2_ro; END IF; END$$"

const sleep = (ms) => new Promise((r) => setTimeout(r, ms))
const t0 = Date.now()
const log = (...a) => console.log(`[${((Date.now() - t0) / 1000).toFixed(1).padStart(6)}]`, ...a)
const expect = (what, ok, detail) => { if (!ok) throw new Error(`check failed: ${what} ${detail ? JSON.stringify(detail) : ''}`); log(`  ✓ ${what}`) }

// raw PNG → WebP 1600 px wide, quality 85
const PY = `
import sys
from PIL import Image
im = Image.open(sys.argv[1]).convert('RGB')
w = 1600; h = round(im.height * w / im.width)
im = im.resize((w, h), Image.LANCZOS)
for out in sys.argv[2:]:
    im.save(out, 'WEBP', quality=85, method=6)
print(f'{w}x{h}')
`

/** Streamable HTTP MCP, the least of it (as scripts/e2e-grounding.js): initialize, then one tools/call. */
async function mcpCall(url, name, args) {
  let session = null
  const post = async (body) => {
    const r = await fetch(url, {
      method: 'POST', body: JSON.stringify(body),
      headers: { 'content-type': 'application/json', accept: 'application/json, text/event-stream', ...(session ? { 'mcp-session-id': session } : {}) },
    })
    session = r.headers.get('mcp-session-id') || session
    const text = await r.text()
    if (!body.id) return null
    const data = (r.headers.get('content-type') || '').includes('text/event-stream')
      ? text.split('\n').filter((l) => l.startsWith('data:')).map((l) => JSON.parse(l.slice(5))).find((m) => m.id === body.id)
      : JSON.parse(text)
    if (data.error) throw new Error(JSON.stringify(data.error))
    return data.result
  }
  await post({ jsonrpc: '2.0', id: 1, method: 'initialize', params: { protocolVersion: '2025-03-26', capabilities: {}, clientInfo: { name: 'capture', version: '1' } } })
  await post({ jsonrpc: '2.0', method: 'notifications/initialized' })
  const res = await post({ jsonrpc: '2.0', id: 2, method: 'tools/call', params: { name, arguments: args } })
  const t = (res.content || []).find((c) => c.type === 'text')
  return res.structuredContent || (t ? JSON.parse(t.text) : res)
}

// a rerun of some parts keeps what the other parts recorded
const REPORT = path.join(RAW, 'grounding-report.json')
const report = { lang: EN ? 'en' : 'ko', shots: {}, answers: {}, ...(fs.existsSync(REPORT) ? JSON.parse(fs.readFileSync(REPORT, 'utf8')) : {}) }

async function launch() {
  const env = { ...process.env, ONTOLOGY_LITE_USER_DATA: UD, ONTOLOGY_LITE_KEYCHAIN_NAME: KC, ONTOLOGICAL_STUDIO_LANG: EN ? 'en' : 'ko' }
  delete env.ELECTRON_RUN_AS_NODE
  const app = await electron.launch({ args: [ROOT], cwd: ROOT, env })
  const shell = await app.firstWindow()
  const deadline = Date.now() + 300000
  while (!shell.url().includes('/lite-shell/') && Date.now() < deadline) await sleep(250)
  if (!shell.url().includes('/lite-shell/')) throw new Error('UI did not load: ' + shell.url())
  await app.evaluate(({ BrowserWindow }, [w, h]) => BrowserWindow.getAllWindows()[0].setContentSize(w, h), [W, H])
  await shell.locator('#rows tr').first().waitFor({ timeout: 300000 })
  if (await shell.evaluate(() => document.documentElement.dataset.theme) === 'dark') await shell.locator('#btn-theme').click()
  const status = await shell.evaluate(() => fetch('/app/status').then((r) => r.json()))
  // the app's own secrets, from the keychain, inside the main process (the capture needs the superuser) — never printed
  const b64 = JSON.parse(fs.readFileSync(path.join(UD, 'credentials.json'), 'utf8')).items['app/secrets']
  const sec = JSON.parse(await app.evaluate(({ safeStorage }, b) => safeStorage.decryptString(Buffer.from(b, 'base64')), b64))
  const driver = neo4j.driver(`bolt://127.0.0.1:${status.ports.bolt}`, neo4j.auth.basic('og', sec.pgPassword))
  const cypher = async (q, params = {}, db = 'sample') => {
    const s = driver.session({ database: db })
    try { return (await s.run(q, params)).records.map((r) => r.toObject()) } finally { await s.close() }
  }
  const psql = (db, sql) => execFileSync(PSQL, ['-h', '127.0.0.1', '-p', String(status.ports.pg), '-U', 'og', '-d', db, '-X', '-q', '-t', '-A', '-c', sql],
    { env: { ...process.env, PGPASSWORD: sec.pgPassword } }).toString().trim()
  await sleep(1500)
  log(`app up (ports: web ${status.ports.web}, pg ${status.ports.pg}, mcp ${status.ports.mcp})`)

  const pages = {}
  const tabIds = () => shell.evaluate(async () => (await window.liteShell.tabs.get()).tabs.map((t) => t.id))
  /** The card's tab — the one already open, or a new one; brought to the front. */
  const tab = async (title, urlPart) => {
    if (pages[title]) {
      await shell.evaluate((id) => window.liteShell.tabs.activate(id), pages[title].id)
      await sleep(1200)
      return pages[title].page
    }
    const before = new Set(app.windows())
    const ids = new Set(await tabIds())
    await shell.evaluate(() => window.liteShell.tabs.activate('home'))
    await sleep(500)
    await shell.locator('.card').filter({ has: shell.locator('.card-title', { hasText: title }) }).first().click()
    for (let i = 0; i < 150; i++) {
      const p = app.windows().find((x) => !before.has(x) && x.url().includes(urlPart))
      if (p) {
        await p.waitForLoadState('networkidle').catch(() => {})
        await sleep(1500)
        let id = null // the new tab's id — the shell may not have made it active yet
        for (let k = 0; k < 50 && !id; k++) { id = (await tabIds()).find((x) => !ids.has(x)) || null; if (!id) await sleep(100) }
        pages[title] = { page: p, id }
        await shell.evaluate((x) => window.liteShell.tabs.activate(x), id)
        await sleep(600)
        return p
      }
      await sleep(200)
    }
    throw new Error(`no tab for ${title}`)
  }
  /** Korean still on an English screen: text, input values, placeholders. */
  const korean = async (page) => {
    const found = new Set()
    for (const fr of page.frames()) {
      const r = await fr.evaluate(() => {
        const re = /[가-힣]/, out = []
        if (!document.body) return out
        for (const l of document.body.innerText.split('\n')) if (re.test(l)) out.push(l.trim())
        for (const el of document.querySelectorAll('input, textarea')) {
          if (re.test(el.value || '')) out.push(`[value] ${el.value}`)
          if (re.test(el.placeholder || '')) out.push(`[placeholder] ${el.placeholder}`)
        }
        for (const el of document.querySelectorAll('[title]')) if (re.test(el.title)) out.push(`[title] ${el.title}`)
        return out
      }).catch(() => [])
      r.forEach((l) => found.add(l.slice(0, 240)))
    }
    return [...found]
  }
  const snap = async (name, page) => {
    const strip = await shell.screenshot({ clip: { x: 0, y: 0, width: W, height: STRIP } })
    const body = await page.screenshot()
    const png = await shell.evaluate(async ([a, b]) => {
      const load = (s) => new Promise((ok) => { const i = new Image(); i.onload = () => ok(i); i.src = `data:image/png;base64,${s}` })
      const top = await load(a), tab = await load(b)
      const c = document.createElement('canvas'); c.width = tab.width; c.height = top.height + tab.height
      const g = c.getContext('2d'); g.drawImage(top, 0, 0); g.drawImage(tab, 0, top.height)
      return c.toDataURL('image/png').split(',')[1]
    }, [strip.toString('base64'), body.toString('base64')])
    const raw = path.join(RAW, `${name}.png`)
    fs.writeFileSync(raw, Buffer.from(png, 'base64'))
    const size = execFileSync('python3', ['-c', PY, raw, ...OUTS.map((d) => path.join(d, `${name}.webp`))]).toString().trim()
    const left = EN ? await korean(page) : []
    report.shots[name] = { size, korean: left }
    log(`  📷 ${name} ${size}${left.length ? `  ⚠ Korean: ${JSON.stringify(left).slice(0, 300)}` : ''}`)
  }
  const close = async () => { await driver.close().catch(() => {}); await app.close() }
  return { app, shell, status, sec, cypher, psql, tab, snap, close }
}

// ── 데이터소스 tab helpers ──
const until = async (what, fn, maxMs = 30000, every = 300) => {
  const start = Date.now()
  while (Date.now() - start < maxMs) { if (await fn().catch(() => false)) return true; await sleep(every) }
  throw new Error(`timed out: ${what}`)
}
const pickDs = async (ds, name) => { await ds.locator('.fds-side .fds-ds', { has: ds.locator('.fds-ds-name', { hasText: new RegExp(`^${name}\\b`) }) }).first().click(); await sleep(900) }
const pickTable = async (ds, name) => {
  await ds.locator('.fds-tables .fds-table', { has: ds.locator('.fds-table-name', { hasText: new RegExp(`^${name}$`) }) }).first().click()
  await sleep(600)
  await until(`preview of ${name}`, () => ds.evaluate(() => !document.querySelector('.fds-detail .fds-empty') || !/…|\.\.\./.test(document.querySelector('.fds-detail .fds-empty').textContent)), 30000)
  await sleep(900)
}
const reloadTab = async (ds) => { await ds.reload(); await ds.waitForLoadState('networkidle').catch(() => {}); await sleep(1800) }

async function credentials(a) {
  log('credentials')
  const ds = await a.tab(T.ds, 'view=datasources')
  // a rerun on the same data folder: back to the sample's three datasources
  for (const st of ['DROP VIRTUAL NODE Erp2Supplier IN sample', 'DROP DATASOURCE erp2', 'DROP DATASOURCE legacy']) await a.cypher(st).then(() => log(`  (rerun) ${st}`)).catch(() => {})
  await reloadTab(ds)
  await until('storage box', () => ds.locator('.fds-keeper').count().then((n) => n > 0))
  await pickDs(ds, 'erp')
  expect('three datasources, all by keychain reference', (await ds.locator('.fds-side .fds-cred-keychain').count()) === 3)
  await a.snap('credentials-badges', ds)

  // a source with its own account and password: a read-only role in the app's sample DB, schema erp
  a.psql('sample', DROP_ROLE)
  a.psql('sample', "CREATE ROLE erp2_ro LOGIN PASSWORD 'first-pw'; GRANT USAGE ON SCHEMA erp TO erp2_ro; GRANT SELECT ON ALL TABLES IN SCHEMA erp TO erp2_ro")
  await ds.locator('.fds-side-head .fds-btn-icon').click()
  const m = ds.locator('.fds-modal-back .fds-modal')
  await m.waitFor()
  const field = (i) => m.locator('.fds-form-grid input.fds-mono:not([type=password])').nth(i)
  await field(0).fill('erp2')       // name
  await field(1).fill('erp')        // schema
  await field(2).fill('127.0.0.1')  // host
  await field(3).fill(String(a.status.ports.pg))
  await field(4).fill('sample')     // database
  await field(5).fill('erp2_ro')    // user
  await m.locator('input[type=password]').fill('first-pw')
  await until('statement with the reference', () => m.innerText().then((t) => /credentials: 'keychain:ds\/erp2'/.test(t)))
  expect('the statement shown has no password', !(await m.innerText()).includes('first-pw'))
  await sleep(600)
  await a.snap('credentials-connect', ds)
  await m.locator('footer .fds-btn-primary').click()
  await until('erp2 in the list', () => ds.locator('.fds-side .fds-ds-name', { hasText: /^erp2\b/ }).count().then((n) => n > 0), 30000)
  await sleep(1200)

  // expose erp2.supplier through the form (chapter virtual-graph explains it)
  await pickDs(ds, 'erp2')
  await pickTable(ds, 'supplier')
  const form = ds.locator('.fds-card-accent')
  await form.locator('.fds-form input').first().fill('Erp2Supplier')
  await form.locator('.fds-form select').nth(0).selectOption('sample')
  await form.locator('.fds-form select').nth(1).selectOption('supplier_id')
  await until('node statement', () => form.innerText().then((t) => /CREATE VIRTUAL NODE Erp2Supplier/.test(t)))
  await form.locator('.fds-form-actions .fds-btn-primary').click()
  await until('erp2.supplier preview', () => ds.locator('.fds-rows tbody tr').count().then((n) => n > 0), 30000)
  await sleep(1200)
  const rows = await ds.locator('.fds-rows tbody tr').count()
  expect('erp2 connected by keychain reference, Erp2Supplier reads', rows === 5 && (await ds.locator('.fds-head .fds-cred-keychain').count()) === 1, { rows })
  await a.snap('credentials-connected', ds)

  // the source's administrator changes the password; open connections are cut, the next read logs in again
  a.psql('sample', "ALTER ROLE erp2_ro PASSWORD 'second-pw'; SELECT count(pg_terminate_backend(pid)) FROM pg_stat_activity WHERE usename = 'erp2_ro'")
  await pickTable(ds, 'item'); await pickTable(ds, 'supplier')
  const failed = await ds.locator('.fds-detail .fds-empty').last().innerText().catch(() => '')
  expect('the old password is refused', /connect|password|암호|인증/i.test(failed), failed.slice(0, 160))
  report.credentialsFailure = failed
  await a.snap('credentials-failed', ds)
  await ds.locator('.fds-head-actions .fds-btn').first().click()
  const c = ds.locator('.fds-modal-back .fds-modal[aria-label]').last()
  await c.waitFor()
  await c.locator('input[type=password]').fill('second-pw')
  await until('ALTER statement', () => c.innerText().then((t) => /ALTER DATASOURCE erp2 SET CREDENTIALS/.test(t) && /keychain:ds\/erp2/.test(t)))
  await sleep(600)
  await a.snap('credentials-change', ds)
  await c.locator('footer .fds-btn-primary').click()
  await until('dialog closed', () => c.count().then((n) => n === 0), 30000)
  await pickTable(ds, 'item'); await pickTable(ds, 'supplier')
  expect('the same virtual node reads again', (await ds.locator('.fds-rows tbody tr').count()) === 5)
  await ds.locator('.fds-log-toggle').click().catch(() => {})
  await sleep(700)
  await a.snap('credentials-after', ds)
  await ds.locator('.fds-log-toggle').click().catch(() => {})

  // a datasource made the old way: the password in the user mapping
  await a.cypher(`CREATE DATASOURCE legacy WITH ENGINE = 'postgres', PARAMETERS = {host: '127.0.0.1', port: $port, database: 'sample', schema: 'crm', user: 'fabric_ro', password: $pw}`,
    { port: neo4j.int(a.status.ports.pg), pw: a.sec.fabricPassword })
  await reloadTab(ds)
  await pickDs(ds, 'legacy')
  expect('legacy shows DB 평문 and the box warns', (await ds.locator('.fds-head .fds-cred-inline').count()) === 1 && (await ds.locator('.fds-keeper.warn').count()) === 1)
  await a.snap('credentials-inline', ds)
}

async function afterRestart(a) {
  const ds = await a.tab(T.ds, 'view=datasources')
  await until('storage box', () => ds.locator('.fds-keeper').count().then((n) => n > 0))
  await pickDs(ds, 'legacy')
  expect('legacy moved to the keychain on restart', (await ds.locator('.fds-head .fds-cred-keychain').count()) === 1 && (await ds.locator('.fds-keeper.warn').count()) === 0)
  expect('no password left in the user mappings', a.psql('ogstudio', "SELECT count(*) FROM pg_user_mapping WHERE array_to_string(umoptions, ',') LIKE '%password=%'") === '0')
  await a.snap('credentials-migrated', ds)
  // leave the sample's three datasources for the next part (as the chapter tells the reader)
  for (const st of ['DROP VIRTUAL NODE Erp2Supplier IN sample', 'DROP DATASOURCE erp2', 'DROP DATASOURCE legacy']) await a.cypher(st).catch((e) => log(`  ! ${st}: ${e.message}`))
  a.psql('sample', DROP_ROLE)
}

async function portalRun(a, p, graph, q) {
  if (!(await p.locator(`#graph-select option[value="${graph}"]`).count())) { await p.reload(); await p.locator('#editor').waitFor(); await sleep(1500) }
  if ((await p.locator('#graph-select').inputValue()) !== graph) { await p.locator('#graph-select').selectOption(graph); await sleep(1200) }
  await p.locator('#editor').fill(':clear'); await p.locator('#run-btn').click(); await sleep(400)
  await p.locator('#editor').fill(q)
  await p.evaluate(() => document.querySelector('#editor').dispatchEvent(new Event('input')))
  await sleep(300)
  await p.locator('#run-btn').click()
  await until(`result of ${q.slice(0, 30)}`, () => p.evaluate(() => { const f = document.querySelector('#stream .frame'); return !!(f && f.querySelector('.status').textContent.trim()) }), 60000)
  await sleep(1200)
  await p.evaluate(() => { document.querySelector('#stream').scrollTop = 0; window.scrollTo(0, 0) })
  return p.evaluate(() => document.querySelector('#stream .frame .status').textContent.trim())
}

async function suggest(a) {
  log('suggest-relationships')
  // a new graph with no relationships yet — in the portal, as the chapter does
  const p = await a.tab(T.portal, `:${a.status.ports.portal}/`)
  await p.locator('#editor').waitFor({ timeout: 30000 })
  const existing = await a.cypher('SHOW VIRTUAL RELATIONSHIPS IN scm', {}, 'scm').catch(() => null)
  if (existing) { // a rerun: drop what the last run made in scm
    for (const r of existing) await a.cypher(`DROP VIRTUAL RELATIONSHIP ${r.relationship} IN scm`, {}, 'scm').catch(() => {})
    for (const n of await a.cypher('SHOW VIRTUAL NODES IN scm', {}, 'scm').catch(() => [])) await a.cypher(`DROP VIRTUAL NODE ${n.node} IN scm`, {}, 'scm').catch(() => {})
  }
  const made = await portalRun(a, p, 'sample', 'CREATE GRAPH scm')
  log(`  CREATE GRAPH scm → ${made}`)

  const ds = await a.tab(T.ds, 'view=datasources')
  await reloadTab(ds)
  await ds.locator('.fds-suggest-entry').click()
  await sleep(800)
  const picks = await ds.locator('.fds-suggest-form input[type=checkbox][value]').evaluateAll((els) => els.map((e) => [e.value, e.checked]))
  expect('datasources erp · wms · crm checked', ['erp', 'wms', 'crm'].every((n) => picks.some(([v, c]) => v === n && c)) && picks.length === 3, picks)
  await ds.locator('.fds-suggest-form select').selectOption('scm')
  await sleep(500)
  await a.snap('suggest-relationships-form', ds)
  await ds.locator('.fds-suggest-form .fds-btn-primary').click()
  await until('suggestions', () => ds.locator('table.fds-suggest tbody tr').count().then((n) => n > 1), 120000)
  await sleep(1200)
  const sug = await ds.evaluate(() => [...document.querySelectorAll('table.fds-suggest tbody tr')].map((tr) => [...tr.querySelectorAll('td')].map((td) => td.querySelector('input:not([type=checkbox])') ? td.querySelector('input').value : td.querySelector('input[type=checkbox]') ? (td.querySelector('input').checked ? '[x]' : '[ ]') : td.innerText.trim())))
  report.suggestions = sug
  log('  ' + sug.map((r) => r.join(' | ')).join('\n  '))
  expect('seven relationships suggested', sug.length === 7, sug.length)
  await a.snap('suggest-relationships-result', ds)
  // the two across databases are below 70% and not ticked: tick them
  for (const cb of await ds.locator('table.fds-suggest tbody input[type=checkbox]').all()) if (!(await cb.isChecked())) await cb.check()
  await sleep(500)
  await ds.locator('.fds-rejected summary').click()
  await sleep(500)
  await ds.evaluate(() => { const b = document.querySelector('.fds-suggest-body'); b.scrollTop = b.scrollHeight }) // the end: the reasons other than "no values"
  await sleep(700)
  report.rejected = await ds.evaluate(() => [...document.querySelectorAll('.fds-rejected tr')].slice(0, 60).map((tr) => tr.innerText.replace(/\s+/g, ' ').trim()))
  await a.snap('suggest-relationships-rejected', ds)
  await ds.locator('.fds-rejected summary').click()
  await sleep(400)
  await ds.evaluate(() => { document.querySelector('.fds-suggest-body').scrollTop = 0 })
  await sleep(500)
  await a.snap('suggest-relationships-chosen', ds)
  await ds.locator('.fds-form-actions .fds-btn-primary').click()
  await until('seven relationships made', async () => (await a.cypher('SHOW VIRTUAL RELATIONSHIPS IN scm', {}, 'scm')).length === 7, 120000, 800)
  await sleep(2000)
  await ds.evaluate(() => { const b = document.querySelector('.fds-suggest-body'); b.scrollTop = b.scrollHeight })
  await sleep(700)
  await a.snap('suggest-relationships-created', ds)
  report.created = (await a.cypher('SHOW VIRTUAL RELATIONSHIPS IN scm', {}, 'scm')).map((r) => `${r.relationship} ${r.from} → ${r.to}`)
  await pickDs(ds, 'scm')
  await sleep(2500)
  await a.snap('suggest-relationships-graph', ds)

  await a.tab(T.portal, `:${a.status.ports.portal}/`) // to the front: the strip shows the portal tab
  const st = await portalRun(a, p, 'scm', HOP)
  report.hop = { status: st, rows: (await a.cypher(HOP, {}, 'scm')).map((r) => Object.fromEntries(Object.entries(r).map(([k, v]) => [k, neo4j.isInt(v) ? v.toNumber() : v]))) }
  log(`  three hops: ${st} ${JSON.stringify(report.hop.rows)}`)
  expect('three hops across two databases answer', report.hop.rows.length > 0)
  await a.snap('suggest-relationships-query', p)
}

async function answer(a) {
  log('answerability')
  const mcp = `http://127.0.0.1:${a.status.ports.mcp}/mcp`
  const call = (question, mentions, schema_name = '') => mcpCall(mcp, 'ontology_check_answerable', { question, mentions, schema_name })
  const res = {
    advertising: await call(T.ask1, T.ask1Mentions),
    golden: await call(T.ask2, T.ask2Mentions),
    constant: await call(T.ask3, T.ask3Mentions),
    unpublished: await call(T.ask2, T.ask2Mentions, 'no-such-schema'),
  }
  fs.writeFileSync(path.join(RAW, 'answerability.json'), JSON.stringify(res, null, 1))
  for (const [k, v] of Object.entries(res)) log(`  MCP ${k}: ${v.status} — ${v.reason || ''}`)
  expect('advertising: not_yet_answerable', res.advertising.status === 'not_yet_answerable')
  expect('golden question: answerable', res.golden.status === 'answerable')

  const p = await a.tab(T.act, 'view=act')
  await p.locator('textarea').last().waitFor({ timeout: 30000 })
  await sleep(2500)
  const ask = async (text, name) => {
    const n0 = await p.locator('.msg-assistant').count()
    await p.locator('textarea').last().fill(text)
    await sleep(400)
    await p.locator('.btn-send').click()
    const start = Date.now()
    await until('reply started', () => p.locator('.msg-assistant').count().then((n) => n > n0), 60000)
    await sleep(3000)
    while (Date.now() - start < 10 * 60000) { if (!(await p.locator('.btn-stop').count())) break; await sleep(1000) }
    await sleep(2500)
    const msg = p.locator('.msg-assistant').last()
    const reply = await msg.innerText()
    const tools = await msg.locator('.tool-activity-item code').allInnerTexts().catch(() => [])
    report.answers[name] = { question: text, seconds: Math.round((Date.now() - start) / 1000), tools, reply }
    log(`  ${name}: ${report.answers[name].seconds}s, tools ${JSON.stringify(tools)}`)
    // the tool panel: open it, open the check's result
    const summary = msg.locator('.tool-activity-summary')
    if (await summary.count()) {
      if (!(await msg.locator('.tool-activity-list').isVisible())) await summary.click()
      await sleep(600)
      const item = msg.locator('.tool-activity-item', { has: p.locator('code', { hasText: 'ontology_check_answerable' }) }).first()
      if (await item.count()) {
        const res = item.locator('.tool-result-detail summary')
        if (await res.count()) await res.click()
        await sleep(500)
        await item.evaluate((el) => el.scrollIntoView({ block: 'start' }))
        await sleep(800)
        await a.snap(`${name}-tool`, p)
        if (await res.count()) await res.click()
      } else log('  ! no ontology_check_answerable card in the tool panel')
      await summary.click(); await sleep(500)
    } else log('  ! no tool panel on this reply')
    // the answer: from its first line
    await msg.evaluate((el) => { const t = el.querySelector('.msg-body > :not(.tool-activity)') || el; t.scrollIntoView({ block: 'start' }) })
    await sleep(800)
    await a.snap(`${name}-answer`, p)
    return reply
  }
  await ask(T.ask1, 'answerability-notyet')
  await ask(T.ask2, 'answerability-golden')
}

async function main() {
  fs.mkdirSync(UD, { recursive: true })
  fs.mkdirSync(RAW, { recursive: true })
  OUTS.forEach((d) => fs.mkdirSync(d, { recursive: true }))
  let a = await launch()
  try {
    if (PARTS.has('credentials')) {
      await credentials(a)
      await a.close()
      log('restart (the inline datasource moves to the keychain)')
      a = await launch()
      await afterRestart(a)
    }
    if (PARTS.has('suggest')) await suggest(a)
    if (PARTS.has('answer')) await answer(a)
    report.ok = true
  } finally {
    fs.writeFileSync(REPORT, JSON.stringify(report, null, 1))
    if (!process.env.KEEP) await a.close().catch(() => {})
  }
}
main().catch((e) => { console.error(e); process.exit(1) })
