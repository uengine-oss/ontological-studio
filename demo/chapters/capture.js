// Runs the tutorial's Cypher in the real Ontological Portal (a fresh data folder) and captures each
// query twice: typed into the editor, and its result card. The chapter videos zoom into those.
//   DEMO_USER_DATA=<new folder> node capture.js            (capture/site/ from prepare.sh)
//   CAPTURE_LANG=en …                                       English mode, the English chapters → capture/q-en
// Output: capture/q/<slug>-<n>-edit.png and <slug>-<n>.png (strip + tab, as the window shows them)
//         + capture/q/index.json  { "<slug>#<n>": { edit, result, editBox, resultBox, query, graph, rows } }
// Boxes are in CSS pixels of the composed image (tab strip on top); `scale` is the device pixel ratio.
// Queries run in chapter order: virtual-graph makes PoLine, which cypher-relations uses.
'use strict'
const path = require('path')
const fs = require('fs')
const ROOT = path.resolve(__dirname, '..', '..')
const { _electron: electron } = require(path.join(ROOT, 'node_modules', 'playwright-core'))

const HERE = __dirname
const EN = process.env.CAPTURE_LANG === 'en'
const SRC = path.join(HERE, 'capture', 'site', 'tools', 'os-docs', EN ? 'src-en' : 'src')
const OUT = path.join(HERE, 'capture', EN ? 'q-en' : 'q')
const UD = process.env.DEMO_USER_DATA
if (!UD) throw new Error('DEMO_USER_DATA must point at a (new) data folder')
fs.mkdirSync(UD, { recursive: true })
const W = 1280, H = 720, STRIP = 38

// which ```cypher blocks of each chapter run (index among that chapter's cypher blocks), and where
const PLAN = [
  ['ontology-basics', [0]],
  ['virtual-graph', [0, 1, 2, 3, 4, 6]], // 5 drops PoLine again — later chapters use it
  ['cypher-basics', 'all'],
  ['cypher-relations', 'all'],
  ['cypher-advanced', [0, 1, 2, 3, { n: 4, graph: 'tut' }, { n: 5, graph: 'tut' }, { n: 6, graph: 'tut' }, { n: 7, graph: 'tut' }]],
  ['ask', [0]],
  ['actions-run', [0]],
]

const sleep = (ms) => new Promise((r) => setTimeout(r, ms))
const t0 = Date.now()
const log = (...a) => console.log(`[${((Date.now() - t0) / 1000).toFixed(1).padStart(6)}]`, ...a)
const cypherBlocks = (slug) => [...fs.readFileSync(path.join(SRC, `${slug}.md`), 'utf8').matchAll(/```cypher\n([\s\S]*?)```/g)].map((m) => m[1].trim())

async function main() {
  fs.rmSync(OUT, { recursive: true, force: true })
  fs.mkdirSync(OUT, { recursive: true })
  const env = { ...process.env, ONTOLOGY_LITE_USER_DATA: UD, ONTOLOGICAL_STUDIO_LANG: EN ? 'en' : 'ko' }
  delete env.ELECTRON_RUN_AS_NODE
  const app = await electron.launch({ args: [ROOT], cwd: ROOT, env })
  const shell = await app.firstWindow()
  const index = {}
  try {
    while (!shell.url().includes('/lite-shell/')) await sleep(200)
    await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows()[0].setContentSize(1280, 720))
    await shell.locator('#rows tr').first().waitFor({ timeout: 300000 })
    if (await shell.evaluate(() => document.documentElement.dataset.theme) === 'dark') await shell.locator('#btn-theme').click()
    const status = await shell.evaluate(async () => (await fetch('/app/status')).json())
    await sleep(1500)

    const before = new Set(app.windows())
    await shell.locator('.tab.home').click()
    await shell.locator('.card').filter({ has: shell.locator('.card-title', { hasText: 'Ontological Portal' }) }).first().click()
    let portal = null
    for (let i = 0; i < 150 && !portal; i++) {
      portal = app.windows().find((x) => !before.has(x) && x.url().includes(`:${status.ports.portal}/`)) || null
      if (!portal) await sleep(200)
    }
    if (!portal) throw new Error('no portal tab')
    await portal.waitForLoadState('networkidle')
    await portal.locator('#editor').waitFor({ timeout: 30000 })
    const scale = await portal.evaluate(() => window.devicePixelRatio)

    const snap = async (file) => {
      const strip = await shell.screenshot({ clip: { x: 0, y: 0, width: W, height: STRIP } })
      const tab = await portal.screenshot()
      const png = await shell.evaluate(async ([a, b, strip]) => {
        const load = (s) => new Promise((ok) => { const i = new Image(); i.onload = () => ok(i); i.src = `data:image/png;base64,${s}` })
        const top = await load(a), body = await load(b)
        const c = document.createElement('canvas'); c.width = body.width; c.height = top.height + body.height
        const g = c.getContext('2d'); g.drawImage(top, 0, 0); g.drawImage(body, 0, top.height)
        return c.toDataURL('image/png').split(',')[1]
      }, [strip.toString('base64'), tab.toString('base64'), STRIP])
      fs.writeFileSync(path.join(OUT, file), Buffer.from(png, 'base64'))
    }
    const box = (sel) => portal.evaluate((sel) => {
      const el = document.querySelector(sel); if (!el) return null
      const r = el.getBoundingClientRect()
      return [r.left, r.top, r.width, Math.min(r.height, window.innerHeight - r.top)]
    }, sel).then((b) => b && [b[0], b[1] + STRIP, b[2], b[3]])
    let graph = null
    const useGraph = async (g) => {
      if (g === graph) return
      // a graph made by CREATE GRAPH appears in the list after a reload
      if (!(await portal.locator(`#graph-select option[value="${g}"]`).count())) { await portal.reload(); await portal.locator('#editor').waitFor(); await sleep(1000) }
      await portal.locator('#graph-select').selectOption(g)
      await sleep(800)
      graph = g
    }
    const runText = async (q) => {
      await portal.locator('#editor').fill(q)
      await portal.locator('#run-btn').click()
    }

    for (const [slug, which] of PLAN) {
      const blocks = cypherBlocks(slug)
      const items = which === 'all' ? blocks.map((_, n) => ({ n })) : which.map((w) => (typeof w === 'number' ? { n: w } : w))
      for (const it of items) {
        const q = blocks[it.n]
        if (!q) throw new Error(`${slug}: no cypher block ${it.n}`)
        await useGraph(it.graph || 'sample')
        await runText(':clear')
        await sleep(300)
        await portal.locator('#editor').fill(q)
        await portal.evaluate(() => document.querySelector('#editor').dispatchEvent(new Event('input')))
        await sleep(500)
        const key = `${slug}#${it.n}`, base = `${slug}-${it.n}`
        await snap(`${base}-edit.png`)
        const editBox = await box('#editor-wrap')
        await portal.locator('#run-btn').click()
        // done when the card has a status line (rows · ms, or failed)
        for (let i = 0; i < 150; i++) {
          if (await portal.evaluate(() => { const f = document.querySelector('#stream .frame'); return !!(f && f.querySelector('.status').textContent.trim()) })) break
          await sleep(200)
        }
        await sleep(900)
        await portal.evaluate(() => { document.querySelector('#stream').scrollTop = 0; window.scrollTo(0, 0) })
        await snap(`${base}.png`)
        const resultBox = await box('#stream .frame')
        const st = await portal.evaluate(() => document.querySelector('#stream .frame .status').textContent.trim())
        index[key] = { edit: `${base}-edit.png`, result: `${base}.png`, editBox, resultBox, scale, query: q, graph: it.graph || 'sample', status: st }
        log(`${key.padEnd(22)} ${st.slice(0, 60)}`)
        if (/failed/.test(st)) log(`  ! ${key} failed`)
      }
    }
  } finally {
    fs.writeFileSync(path.join(OUT, 'index.json'), JSON.stringify(index, null, 1))
    await app.close()
  }
}
main().catch((e) => { console.error(e); process.exit(1) })
