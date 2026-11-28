// Steering a running turn (patches/studio-backend/0014, patches/studio-frontend/0014, spec
// docs/specs/ontological-studio_steering): in 질의·액션 the user types while the agent works. The
// message must reach the agent — Claude Code at once, Codex when its run ends and the session
// resumes, the built-in agent (deepagents) before its next model call — or say why it cannot, and
// its bubble shows which. Against the real app, new data folder; one launch per agent kind.
//   ONTOLOGY_LITE_USER_DATA=<new folder> node scripts/e2e-steering.js [--dev] [--root <app folder>]
//       [--agents claude-code,codex,deepagents] [--llm-env <studio.env with OPENAI_*> | --scripted-llm] [--en]
// --root runs a stage copy of this folder (runtime/ built elsewhere) instead of this one.
// deepagents needs an LLM. --llm-env: only OPENAI_API_KEY · OPENAI_BASE_URL · MAJOR_MODEL · MINOR_MODEL
// are copied, never printed, and taken out of the test folder's studio.env again at the end.
// --scripted-llm: no LLM at all — a local OpenAI-compatible stand-in (127.0.0.1, a free port, this
// process) that calls one tool, answers slowly, and answers with the marker once a steer reached
// it. It proves the wiring (endpoint → inbox → SteeringMiddleware → stream → bubble), not a model.
// Results and screenshots: docs/specs/ontological-studio_steering/e2e/. The test keychain entry
// ("<ONTOLOGY_LITE_KEYCHAIN_NAME> Safe Storage") is deleted at the end.
'use strict'
const path = require('path')
const fs = require('fs')
const { execFileSync } = require('child_process')
const http = require('http')
const { _electron: electron } = require('playwright-core')

const ROOT = path.resolve(__dirname, '..')
const arg = (name, dflt) => { const i = process.argv.indexOf(name); return i > 0 ? process.argv[i + 1] : dflt }
const dev = process.argv.includes('--dev')
const en = process.argv.includes('--en')
const APP_ROOT = path.resolve(arg('--root', ROOT))
const AGENTS = arg('--agents', 'claude-code').split(',').map((s) => s.trim()).filter(Boolean)
const LLM_ENV = arg('--llm-env', '')
const SCRIPTED = process.argv.includes('--scripted-llm')
let scriptedUrl = ''
const UD = process.env.ONTOLOGY_LITE_USER_DATA
if (!UD) throw new Error('ONTOLOGY_LITE_USER_DATA must point at a new data folder')
const KC = process.env.ONTOLOGY_LITE_KEYCHAIN_NAME || `Ontological Studio Test ${path.basename(UD)}`
const OUT = path.join(ROOT, 'docs', 'specs', 'ontological-studio_steering', 'e2e')
const APP = path.join(ROOT, 'dist', process.arch === 'arm64' ? 'mac-arm64' : 'mac', 'Ontological Studio.app', 'Contents', 'MacOS', 'Ontological Studio')
const sleep = (ms) => new Promise((r) => setTimeout(r, ms))
const LLM_KEYS = ['OPENAI_API_KEY', 'OPENAI_BASE_URL', 'MAJOR_MODEL', 'MINOR_MODEL']

const Q = {
  ko: '3일 넘게 늦어진 입고 선적은 어느 협력사 건이야? 선적 번호와 늦어진 일수도 같이 알려 줘.',
  en: 'Which supplier do the inbound shipments delayed by more than 3 days belong to? Include the shipment numbers and the days late.',
}
const MARK = '[지시 반영]'
const STEER = {
  ko: `답의 첫 줄을 반드시 "${MARK}" 로 시작하고, 그다음 줄에 협력사 이름만 한 줄로 써 줘.`,
  en: `Start the first line of your answer with "${MARK}" and then give only the supplier names on one line.`,
}
// What the bubble may say right after sending, per agent kind, before the agent took it in.
const FIRST = {
  'claude-code': { ko: ['전달됨', '반영됨'], en: ['Delivered', 'Applied'], state: 'delivered', steering: 'live' },
  codex: { ko: ['다음 단계에 반영', '반영됨'], en: ['Applies at the next step', 'Applied'], state: 'queued', steering: 'resume' },
  deepagents: { ko: ['다음 단계에 반영', '반영됨'], en: ['Applies at the next step', 'Applied'], state: 'queued', steering: 'next_step' },
}
const APPLIED = { ko: '반영됨', en: 'Applied' }
const LABELS = ['보내는 중', '받음', '전달됨', '다음 단계에 반영', '반영됨', '반영되지 못함', '이 에이전트는 진행 중 지시를 받지 못함',
  '받을 단계가 없음 — 끝난 뒤 다시 보내세요', '질문에 먼저 답하세요', '전달 실패']

const result = { mode: dev ? 'dev' : 'packaged', root: APP_ROOT === ROOT ? '.' : 'stage copy', lang: en ? 'en' : 'ko', runs: {} }
let current = null
const check = (name, ok, detail) => {
  current.checks.push({ name, ok: !!ok, detail })
  console.log(`${ok ? '✔' : '✘'} [${current.agent}] ${name}${detail !== undefined ? ' — ' + JSON.stringify(detail).slice(0, 300) : ''}`)
  if (!ok) throw new Error(`check failed: ${name}`)
}

function readEnv(file) {
  if (!file || !fs.existsSync(file)) return {}
  const out = {}
  for (const line of fs.readFileSync(file, 'utf8').split('\n')) {
    const m = line.match(/^\s*([A-Z0-9_]+)\s*=\s*(.*)\s*$/)
    if (m) out[m[1]] = m[2].replace(/^["']|["']$/g, '')
  }
  return out
}

/** studio.env for this agent: the backend choice, plus the LLM keys only the built-in agent needs. */
function writeStudioEnv(agent) {
  const file = path.join(UD, 'studio.env')
  const keep = Object.entries(readEnv(file)).filter(([k]) => !['AGENT_BACKEND', 'EXTERNAL_AGENT_ID', ...LLM_KEYS].includes(k))
  const lines = keep.map(([k, v]) => `${k}=${v}`)
  if (agent === 'deepagents') {
    const llm = SCRIPTED ? { OPENAI_API_KEY: 'scripted', OPENAI_BASE_URL: scriptedUrl, MAJOR_MODEL: 'scripted-model', MINOR_MODEL: 'scripted-model' } : readEnv(LLM_ENV)
    const missing = LLM_KEYS.slice(0, 2).filter((k) => !llm[k])
    if (missing.length) return false
    lines.push('AGENT_BACKEND=deepagents')
    for (const k of LLM_KEYS) if (llm[k]) lines.push(`${k}=${llm[k]}`)
  } else {
    lines.push('AGENT_BACKEND=cliagents', `EXTERNAL_AGENT_ID=${agent}`)
  }
  fs.mkdirSync(UD, { recursive: true })
  fs.writeFileSync(file, lines.join('\n') + '\n', { mode: 0o600 })
  return true
}

function scrubStudioEnv() {
  const file = path.join(UD, 'studio.env')
  if (!fs.existsSync(file)) return
  const keep = Object.entries(readEnv(file)).filter(([k]) => !LLM_KEYS.includes(k))
  fs.writeFileSync(file, keep.map(([k, v]) => `${k}=${v}`).join('\n') + '\n', { mode: 0o600 })
}

async function runAgent(agent) {
  current = result.runs[agent] = { agent, checks: [], started: new Date().toISOString() }
  if (agent === 'deepagents') current.llm = SCRIPTED ? 'scripted local stand-in (not a real LLM)' : 'from --llm-env'
  if (!writeStudioEnv(agent)) {
    current.skipped = 'no LLM settings for the built-in agent (--llm-env with OPENAI_API_KEY and OPENAI_BASE_URL, or --scripted-llm)'
    console.log(`- [${agent}] skipped: ${current.skipped}`)
    return
  }
  const lang = en ? 'en' : 'ko'
  const env = { ...process.env, ONTOLOGY_LITE_USER_DATA: UD, ONTOLOGY_LITE_KEYCHAIN_NAME: KC, ONTOLOGICAL_STUDIO_LANG: lang }
  delete env.ELECTRON_RUN_AS_NODE
  const app = dev ? await electron.launch({ args: [APP_ROOT], cwd: APP_ROOT, env }) : await electron.launch({ executablePath: APP, env })
  const shots = []
  const shot = async (page, name) => {
    const file = path.join(OUT, `${agent}${en ? '-en' : ''}-${name}.png`)
    await page.screenshot({ path: file }).catch(() => {})
    shots.push(path.relative(ROOT, file))
  }
  try {
    const shell = await app.firstWindow()
    while (!shell.url().includes('/lite-shell/')) await sleep(200)
    await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows()[0].setContentSize(1280, 800))
    await shell.locator('#rows tr').first().waitFor({ timeout: 600000 })
    // the agent this launch runs with (services.resolveAgent), as the home shows it
    const label = await shell.evaluate(() => document.body.innerText)
    current.home_agent = (label.match(/(Claude Code|Codex|내장 에이전트|Built-in agent)/) || [])[0] || null

    const before = new Set(app.windows())
    await shell.locator('.tab.home').click()
    const card = en ? 'Ask & Act' : '질의·액션'
    await shell.locator('.card').filter({ has: shell.locator('.card-title', { hasText: card }) }).first().click()
    let tab = null
    for (let k = 0; k < 150 && !tab; k++) { tab = app.windows().find((x) => !before.has(x) && x.url().includes('view=act')); if (!tab) await sleep(200) }
    check('the question/action tab opens', !!tab)
    await tab.waitForLoadState('networkidle').catch(() => {})
    await sleep(800)

    const t0 = Date.now()
    await tab.locator('textarea').last().fill(Q[lang])
    await tab.locator('.btn-send').click()
    // Wait for the agent to be working on a tool: the moment a steer is worth the most.
    await tab.locator('.btn-steer').waitFor({ timeout: 60000 })
    await tab.locator('.msg-assistant .tool-activity').first().waitFor({ timeout: 300000 })
    current.tool_started_after_ms = Date.now() - t0
    check('a turn is running with a tool call in flight', await tab.locator('.btn-steer').isVisible())

    const steerResponse = tab.waitForResponse((r) => r.url().includes('/api/agent/steer'), { timeout: 30000 })
    await tab.locator('textarea').last().fill(STEER[lang])
    await tab.locator('.btn-steer').click()
    const answer = await (await steerResponse).json()
    current.steer_response = { delivered: answer.delivered, state: answer.state, steering: answer.steering, agent: answer.agent, reason: answer.reason }
    check(`the endpoint answers with a delivery state (${FIRST[agent].state})`,
      answer.delivered === true && answer.state === FIRST[agent].state && answer.steering === FIRST[agent].steering, current.steer_response)

    const bubble = tab.locator('.msg-steering').last()
    await bubble.waitFor({ timeout: 10000 })
    const state = bubble.locator('.steer-state')
    await state.waitFor({ timeout: 10000 })
    let first = (await state.innerText()).trim()
    for (let k = 0; k < 50 && !FIRST[agent][lang].includes(first); k++) { await sleep(100); first = (await state.innerText()).trim() }
    current.first_label = first
    check('the steering bubble shows its state at once', FIRST[agent][lang].includes(first), first)
    await shot(tab, '1-sent')

    // The turn goes on with the steer and ends; the bubble then says it was applied.
    await tab.locator('.btn-send').waitFor({ timeout: 900000 })
    current.turn_ms = Date.now() - t0
    await sleep(1000)
    const last = (await state.innerText()).trim()
    current.final_label = last
    current.final_state = await state.getAttribute('data-steer-state')
    check('the bubble says the steer was applied', last === APPLIED[lang] && current.final_state === 'applied', { last, state: current.final_state })
    const replies = await tab.locator('.msg-assistant').allInnerTexts()
    const reply = (replies[replies.length - 1] || '').trim()
    current.answer_head = reply.slice(0, 400)
    current.answer_follows_steer = reply.includes(MARK)
    check('the answer follows the steer', current.answer_follows_steer, reply.slice(0, 200))
    await shot(tab, '2-done')

    // A refusal is shown too, and the text goes back to the composer to send after the turn. The
    // endpoint's answer is substituted here (route) — the backend's refusals are unit-tested; this
    // checks what the screen does with one.
    await tab.locator('textarea').last().fill(Q[lang])
    await tab.locator('.btn-send').click()
    await tab.locator('.btn-steer').waitFor({ timeout: 60000 })
    await tab.route('**/api/agent/steer**', (route) => route.fulfill({ json: { delivered: false, state: 'unsupported', reason: 'unsupported', agent: agent, steering: 'none' } }))
    const refusedText = en ? 'Please refuse this one.' : '이건 거절되는 지시입니다.'
    await tab.locator('textarea').last().fill(refusedText)
    await tab.locator('.btn-steer').click()
    const refused = tab.locator('.msg-steering').last().locator('.steer-state')
    await refused.waitFor({ timeout: 10000 })
    const refusedLabel = (await refused.innerText()).trim()
    const draft = await tab.locator('textarea').last().inputValue()
    current.refusal = { label: refusedLabel, draft_restored: draft === refusedText }
    check('a refused steer says so on its bubble and goes back to the composer',
      refusedLabel === (en ? "This agent can't take instructions while it works" : '이 에이전트는 진행 중 지시를 받지 못함') && draft === refusedText, current.refusal)
    await shot(tab, '3-refused')
    await tab.unroute('**/api/agent/steer**')
    await tab.locator('.btn-stop').click().catch(() => {})
    await tab.locator('.btn-send').waitFor({ timeout: 120000 }).catch(() => {})

    // English mode: the labels are translated, nothing Korean left on them.
    const missing = await tab.evaluate((labels) => ((window.osI18n && window.osI18n.missing()) || []).filter((m) => labels.includes(m)), LABELS)
    check('every steering label has an English entry', missing.length === 0, missing)
    if (en) check('the label reads in English', !/[가-힣]/.test(last), last)
  } finally {
    current.screenshots = shots
    current.finished = new Date().toISOString()
    await app.close().catch(() => {})
  }
}

/**
 * The scripted stand-in for an OpenAI-compatible chat endpoint (`/v1/chat/completions`, no streaming —
 * Studio asks for none with a custom base URL). First call: one tool call. Next: a slow plain answer,
 * so a steer can arrive while the model "thinks". Once the steering message is in the request: the
 * answer that follows it, starting with the marker.
 */
function startScriptedLlm() {
  const calls = []
  const server = http.createServer((req, res) => {
    let raw = ''
    req.on('data', (c) => { raw += c })
    req.on('end', async () => {
      if (!req.url.endsWith('/chat/completions')) { res.writeHead(404); res.end('{}'); return }
      const body = JSON.parse(raw || '{}')
      const msgs = body.messages || []
      const text = (m) => (typeof m.content === 'string' ? m.content : (m.content || []).map((p) => p.text || '').join(''))
      const isSteer = (m) => m.role === 'user' && /\[(작업 중에 사용자가 보낸 지시|Instruction the user sent while you were working)\]/.test(text(m))
      // only this question's part of the thread (질의·액션 keeps one thread across questions)
      const asked = msgs.reduce((at, m, i) => (m.role === 'user' && !isSteer(m) ? i : at), -1)
      const now = msgs.slice(asked + 1)
      const steered = now.some(isSteer)
      const tools = body.tools || []
      const used = now.some((m) => m.role === 'tool')
      const message = { role: 'assistant', content: null }
      let finish = 'stop'
      if (steered) {
        message.content = `${MARK}\nShenzhen Goldline PCB`
      } else if (!used && tools.length) {
        const tool = tools.find((t) => /graph_schema/.test(t.function.name)) || tools[0]
        const props = (tool.function.parameters || {}).properties || {}
        const args = Object.fromEntries((tool.function.parameters?.required || []).map((k) => [k, props[k]?.type === 'array' ? [] : 'inbound shipments']))
        message.tool_calls = [{ id: `call_${calls.length + 1}`, type: 'function', function: { name: tool.function.name, arguments: JSON.stringify(args) } }]
        finish = 'tool_calls'
      } else {
        await sleep(8000)
        message.content = '늦어진 입고 선적은 2건입니다.'
      }
      calls.push({ steered, tool: message.tool_calls ? message.tool_calls[0].function.name : null, at: Date.now() })
      res.writeHead(200, { 'content-type': 'application/json' })
      res.end(JSON.stringify({ id: `chatcmpl-${calls.length}`, object: 'chat.completion', created: Math.floor(Date.now() / 1000), model: body.model,
        choices: [{ index: 0, message, finish_reason: finish }], usage: { prompt_tokens: 1, completion_tokens: 1, total_tokens: 2 } }))
    })
  })
  return new Promise((resolve) => server.listen(0, '127.0.0.1', () => resolve({ server, calls, url: `http://127.0.0.1:${server.address().port}/v1` })))
}

async function main() {
  fs.mkdirSync(OUT, { recursive: true })
  const failures = []
  const scripted = SCRIPTED ? await startScriptedLlm() : null
  if (scripted) scriptedUrl = scripted.url
  try {
    for (const agent of AGENTS) {
      try { await runAgent(agent) } catch (e) { failures.push(`${agent}: ${e.message}`); current.error = e.message; console.error(e.message) }
    }
  } finally {
    if (scripted) {
      if (result.runs.deepagents) result.runs.deepagents.model_calls = scripted.calls.map((c) => ({ steered: c.steered, tool: c.tool }))
      scripted.server.close()
    }
    scrubStudioEnv()
    if (process.platform === 'darwin') { try { execFileSync('security', ['delete-generic-password', '-s', `${KC} Safe Storage`], { stdio: 'ignore' }) } catch {} }
    const file = path.join(OUT, `result${en ? '-en' : ''}.json`)
    const prev = fs.existsSync(file) ? JSON.parse(fs.readFileSync(file, 'utf8')) : { runs: {} }
    fs.writeFileSync(file, JSON.stringify({ ...prev, ...result, runs: { ...prev.runs, ...result.runs }, updated: new Date().toISOString() }, null, 1))
  }
  if (failures.length) { console.error(failures.join('\n')); process.exit(1) }
}

main().catch((e) => { console.error(e); process.exit(1) })
