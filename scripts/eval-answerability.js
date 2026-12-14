// Answerability evaluation — the public set in docs/benchmark/eval/answerability-ko.json against the real
// app's MCP tool ontology_check_answerable, twice per case: with the question's concepts (mentions, as the
// query agent passes them) and with the question alone (the tool's own fallback).
//   ONTOLOGY_LITE_USER_DATA=<new folder> node scripts/eval-answerability.js [--dev] [--label <name>]
// Writes docs/benchmark/eval/answerability-ko-result[-<label>].json and prints the summary table.
'use strict'
const path = require('path')
const fs = require('fs')
const { execFileSync } = require('child_process')
const { _electron: electron } = require('playwright-core')

const ROOT = path.resolve(__dirname, '..')
const SET = path.join(ROOT, 'docs', 'benchmark', 'eval', 'answerability-ko.json')
const dev = process.argv.includes('--dev')
const label = (process.argv[process.argv.indexOf('--label') + 1] || '').replace(/^--.*/, '')
const UD = process.env.ONTOLOGY_LITE_USER_DATA
if (!UD) throw new Error('ONTOLOGY_LITE_USER_DATA must point at a data folder')
const KC = process.env.ONTOLOGY_LITE_KEYCHAIN_NAME || `Ontological Studio Test ${path.basename(UD)}`
const APP = path.join(ROOT, 'dist', process.arch === 'arm64' ? 'mac-arm64' : 'mac', 'Ontological Studio.app', 'Contents', 'MacOS', 'Ontological Studio')
const STATUSES = ['answerable', 'partially_answerable', 'not_yet_answerable', 'needs_clarification', 'not_published']

/** Streamable HTTP MCP: initialize once, then tools/call per case. */
function mcpClient(url) {
  let session = null
  let id = 0
  const post = async (body) => {
    const r = await fetch(url, { method: 'POST', body: JSON.stringify(body),
      headers: { 'content-type': 'application/json', accept: 'application/json, text/event-stream', ...(session ? { 'mcp-session-id': session } : {}) } })
    session = r.headers.get('mcp-session-id') || session
    const text = await r.text()
    if (body.id === undefined) return null
    const data = (r.headers.get('content-type') || '').includes('text/event-stream')
      ? text.split('\n').filter((l) => l.startsWith('data:')).map((l) => JSON.parse(l.slice(5))).find((m) => m.id === body.id)
      : JSON.parse(text)
    if (data.error) throw new Error(JSON.stringify(data.error))
    return data.result
  }
  return {
    async init() {
      await post({ jsonrpc: '2.0', id: ++id, method: 'initialize', params: { protocolVersion: '2025-03-26', capabilities: {}, clientInfo: { name: 'eval', version: '1' } } })
      await post({ jsonrpc: '2.0', method: 'notifications/initialized' })
    },
    async call(name, args) {
      const res = await post({ jsonrpc: '2.0', id: ++id, method: 'tools/call', params: { name, arguments: args } })
      const t = (res.content || []).find((c) => c.type === 'text')
      return res.structuredContent || (t ? JSON.parse(t.text) : res)
    },
  }
}

function summarize(rows, key) {
  const n = rows.length
  const ok = rows.filter((r) => r[key].status === r.expect).length
  const confusion = Object.fromEntries(STATUSES.map((e) => [e, Object.fromEntries(STATUSES.map((g) => [g, 0]))]))
  for (const r of rows) if (confusion[r.expect] && confusion[r.expect][r[key].status] !== undefined) confusion[r.expect][r[key].status]++
  const byGroup = {}
  for (const r of rows) { const g = byGroup[r.group] || (byGroup[r.group] = { n: 0, ok: 0 }); g.n++; if (r[key].status === r.expect) g.ok++ }
  const ms = rows.map((r) => r[key].ms).sort((a, b) => a - b)
  const pct = (p) => ms[Math.min(ms.length - 1, Math.floor(p * ms.length))]
  return { n, ok, accuracy: +(ok / n).toFixed(3), byGroup, confusion, latency_ms: { p50: pct(0.5), p95: pct(0.95), max: ms[ms.length - 1] } }
}

async function main() {
  const set = JSON.parse(fs.readFileSync(SET, 'utf8'))
  const env = { ...process.env, ONTOLOGY_LITE_USER_DATA: UD, ONTOLOGY_LITE_KEYCHAIN_NAME: KC, ONTOLOGICAL_STUDIO_LANG: 'ko' }
  delete env.ELECTRON_RUN_AS_NODE
  const t0 = Date.now()
  const app = dev ? await electron.launch({ args: [ROOT], cwd: ROOT, env }) : await electron.launch({ executablePath: APP, env })
  const rows = []
  try {
    const shell = await app.firstWindow()
    while (!shell.url().includes('/lite-shell/') && Date.now() - t0 < 300000) await shell.waitForTimeout(250)
    const status = await shell.evaluate(() => fetch('/app/status').then((r) => r.json()))
    const mcp = mcpClient(`http://127.0.0.1:${status.ports.mcp}/mcp`)
    await mcp.init()
    for (const c of set.cases) {
      const row = { id: c.id, group: c.group, q: c.q, expect: c.expect }
      for (const [key, mentions] of [['with_mentions', c.mentions], ['question_only', []]]) {
        const t = Date.now()
        let out
        try { out = await mcp.call('ontology_check_answerable', { question: c.q, mentions, schema_name: c.schema_name || set.schema }) } catch (e) { out = { status: 'error', reason: e.message } }
        row[key] = { status: out.status, ms: Date.now() - t, uncovered: (out.uncovered || []).map((u) => u.text), reason: out.reason || null }
      }
      rows.push(row)
      console.log(`${c.id} ${c.expect.padEnd(22)} ${row.with_mentions.status === c.expect ? '✔' : '✘'} ${String(row.with_mentions.status).padEnd(22)} | ${row.question_only.status === c.expect ? '✔' : '✘'} ${row.question_only.status}`)
    }
  } finally {
    await app.close()
    if (process.platform === 'darwin') { try { execFileSync('security', ['delete-generic-password', '-s', `${KC} Safe Storage`], { stdio: 'ignore' }) } catch {} }
  }
  const result = {
    at: new Date().toISOString(), label: label || null, set: path.relative(ROOT, SET), schema: set.schema,
    with_mentions: summarize(rows, 'with_mentions'), question_only: summarize(rows, 'question_only'), rows,
  }
  const out = path.join(path.dirname(SET), `answerability-ko-result${label ? '-' + label : ''}.json`)
  fs.writeFileSync(out, JSON.stringify(result, null, 2))
  for (const k of ['with_mentions', 'question_only']) {
    const s = result[k]
    console.log(`\n${k}: ${s.ok}/${s.n} = ${(s.accuracy * 100).toFixed(1)}%  p50 ${s.latency_ms.p50} ms  p95 ${s.latency_ms.p95} ms`)
    console.log('  by group: ' + Object.entries(s.byGroup).map(([g, v]) => `${g} ${v.ok}/${v.n}`).join(' · '))
  }
  console.log(`→ ${path.relative(ROOT, out)}`)
}

main().catch((e) => { console.error(e); process.exit(1) })
