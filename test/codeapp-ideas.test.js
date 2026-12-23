'use strict'
// App ideas (추천 앱) — through the real local origin (web.js + codeapps.js) and the real turn script
// (resources/code_app_turn.py, mode "ideas") driving a fake CLI, with a fake Studio backend for the model
// definition (/api/schemas) and the actions. What is checked: the agent is asked with no tools and is given the
// model's intent, golden questions, golden commands and actions; its answer becomes ideas kept per model and asked
// again only when the model changes (or 「다시 추천」); only Studio's screen may ask; a picked idea reaches the
// code app's first turn.
const { test, before, after } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('fs')
const http = require('http')
const os = require('os')
const path = require('path')
const { spawn, spawnSync } = require('child_process')
const web = require('../src/main/web')
const { createCodeApps, parseIdeas, cleanIdea } = require('../src/main/codeapps')

const ROOT = path.resolve(__dirname, '..')
const PY = process.env.PYTHON || 'python3'
const skip = process.platform === 'win32' || spawnSync(PY, ['--version']).status !== 0 ? 'POSIX 와 python3 가 필요하다' : false
let tmp, server, backend, base, calls, answerFile

const MODEL = {
  name: '공급망 운영',
  intent: '늦어지는 입고를 먼저 찾아 처리한다',
  description: '',
  golden_questions: ['3일 넘게 늦어진 입고 선적은 어느 공급사 것인가?', { question: '공급사별 발주 금액은?' }],
  golden_commands: ['3일 넘게 늦어진 입고 선적을 긴급 처리해 줘'],
  classes: [
    { class_name: 'Shipment', description: '입고 선적', properties: [{ name: 'status' }, { name: 'eta' }], binding_kind: 'materialized' },
    { class_name: 'PurchaseOrder', description: '발주', properties: ['amount', 'supplier'], binding_kind: 'materialized' },
  ],
  relationships: [{ name: 'FOR_ORDER', from_class: 'Shipment', to_class: 'PurchaseOrder', description: '' }],
}
const ACTIONS = [{ class: 'Shipment', action: 'expediteShipment', description: '선적을 긴급 처리한다', key_property: 'id', parameters: { properties: {} } }]

const ANSWER = {
  ideas: [
    { name: '지연 입고 관제', summary: '구매 담당이 아침마다 늦어진 입고를 보고 바로 긴급 처리한다',
      features: ['지연 선적 표', '공급사별 지연 막대', '긴급 처리 버튼'], questions: [1], commands: [1],
      classes: ['Shipment', 'PurchaseOrder', 'Ghost'], prompt: '@Shipment 가운데 3일 넘게 늦어진 것을 공급사별로 보여 주고\n긴급 처리 버튼을 달아 줘' },
    { name: '공급사 발주 현황', summary: '공급사별 발주 금액', features: [], questions: ['공급사별 발주 금액은?', 9], commands: [],
      classes: ['PurchaseOrder'], prompt: '@PurchaseOrder 금액을 공급사별로' },
    { name: '이름만 있는 것', summary: '', prompt: '' },
  ],
}

// The graph as Neo4j would answer schema(): one example node per class and a count. The keys of that one node
// are what the data happens to have — changing them (or the count) must not ask the agent again.
const GRAPH = { count: 3, example: { Shipment: { id: 'S-1', status: 'late', eta: '2026-12-01' }, PurchaseOrder: { id: 'P-1', amount: 10 } } }
const fakeDriver = () => ({
  session: () => ({
    run: (cypher) => {
      let rows = []
      if (cypher.startsWith('CALL db.labels()')) rows = Object.keys(GRAPH.example).map((label) => ({ label }))
      else {
        const m = cypher.match(/^MATCH \(n:`(\w+)`\) (WITH n LIMIT 1 RETURN n|RETURN count\(n\) AS c)$/)
        if (m) rows = m[2].startsWith('WITH') ? [{ n: GRAPH.example[m[1]] }] : [{ c: GRAPH.count }]
      }
      const recs = rows.map((r) => ({ toObject: () => r }))
      return { async * [Symbol.asyncIterator] () { yield * recs }, keys: async () => Object.keys(rows[0] || {}) }
    },
    close: async () => {},
  }),
})

const until = async (fn, ms = 10000) => { const end = Date.now() + ms; for (;;) { const v = await fn(); if (v) return v; if (Date.now() > end) return null; await new Promise((r) => setTimeout(r, 50)) } }
const runs = () => (fs.existsSync(calls) ? fs.readFileSync(calls, 'utf8').trim().split('\n').filter(Boolean).map((l) => JSON.parse(l)) : [])

before(async () => {
  if (skip) return
  tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'codeapp-ideas-'))
  const stub = path.join(tmp, 'stub')
  fs.mkdirSync(path.join(stub, 'cliagents'), { recursive: true })
  fs.writeFileSync(path.join(stub, 'cliagents', '__init__.py'), [
    'import os',
    'class Surface:\n    TERMINAL = "terminal"',
    'class _P:\n    def resolve_executable(self):\n        return os.environ["FAKE_CLI"]',
    'class registry:\n    @staticmethod\n    def resolve(agent_id, surface=None):\n        return _P()',
  ].join('\n') + '\n')
  // The fake Claude Code: records its arguments, answers in stream-json — the ideas from answerFile, a turn with "done"
  calls = path.join(tmp, 'calls.jsonl')
  answerFile = path.join(tmp, 'answer.txt')
  fs.writeFileSync(answerFile, '```json\n' + JSON.stringify(ANSWER) + '\n```')
  const cli = path.join(tmp, 'fake-claude')
  fs.writeFileSync(cli, `#!${process.execPath}
const fs = require('fs')
const argv = process.argv.slice(2)
fs.appendFileSync(${JSON.stringify(calls)}, JSON.stringify({ argv, cwd: process.cwd() }) + '\\n')
const ideas = argv.includes('--tools')
const text = ideas ? fs.readFileSync(${JSON.stringify(answerFile)}, 'utf8') : 'done'
setTimeout(() => {
  console.log(JSON.stringify({ type: 'assistant', message: { content: [{ type: 'text', text: ideas ? '고르는 중' : '쓰는 중' }] } }))
  console.log(JSON.stringify({ type: 'result', result: text, is_error: false, duration_ms: 5 }))
}, 150)
`)
  fs.chmodSync(cli, 0o755)

  backend = http.createServer((req, res) => {
    const send = (b) => { res.writeHead(200, { 'content-type': 'application/json' }); res.end(JSON.stringify(b)) }
    if (req.url === '/api/schemas') return send({ schemas: [MODEL, { name: '빈 모델', classes: [], relationships: [] }] })
    if (req.url === '/api/act/actions') return send(ACTIONS)
    if (req.url === '/api/schema/classes/Shipment/actions') return send({ actions: [{ class: 'Shipment', name: 'expediteShipment', golden_command: MODEL.golden_commands[0] }] })
    res.writeHead(404); res.end('{}')
  })
  await new Promise((r) => backend.listen(0, '127.0.0.1', r))

  const dir = path.join(tmp, 'codeapps')
  const codeapps = createCodeApps({ dir, driver: fakeDriver, graph: 'g', runtimeDir: path.join(ROOT, 'resources', 'codeapp', 'runtime'),
    templateDir: path.join(ROOT, 'resources', 'codeapp', 'template'), rulesFile: path.join(ROOT, 'resources', 'codeapp', 'AGENTS.md'),
    spawnTurn: () => spawn(PY, [path.join(ROOT, 'resources', 'code_app_turn.py')], { env: { ...process.env, PYTHONPATH: stub, FAKE_CLI: cli, EXTERNAL_AGENT_ID: 'claude-code' } }),
    webPort: 0, backendPort: backend.address().port, log: () => {} })
  const started = await web.start({ port: 0, frontend: tmp, ports: { backend: 1, mcp: 1, portal: 1 }, graph: 'g',
    bridge: (req, res) => res.end(), status: () => ({}), kineticOn: () => false, jwks: () => ({}), codeapps })
  server = started.server
  base = `http://127.0.0.1:${server.address().port}`
})
after(async () => {
  if (skip) return
  await new Promise((r) => server.close(r))
  await new Promise((r) => backend.close(r))
  fs.rmSync(tmp, { recursive: true, force: true })
})

const call = async (p, { method = 'GET', body, origin = base } = {}) => {
  const res = await fetch(base + p, { method, headers: { ...(origin ? { origin } : {}), ...(body ? { 'content-type': 'application/json' } : {}) }, body: body && JSON.stringify(body) })
  return { status: res.status, body: await res.json().catch(() => null) }
}
const ideasOf = (schema = MODEL.name) => call(`/codeapps/api/ideas?schema=${encodeURIComponent(schema)}`)
const settled = (schema) => until(async () => { const r = await ideasOf(schema); return r.body.status !== 'running' && r.body })

test('추천: 도구 없이 묻고, 모델 · 골든 퀘스천 · 골든 커맨드 · 액션을 주고, 답을 아이디어로 돌려준다', { skip }, async () => {
  const first = await ideasOf()
  assert.equal(first.status, 200)
  assert.equal(first.body.status, 'running')
  assert.deepEqual([first.body.questions, first.body.commands, first.body.classes, first.body.actions], [2, 1, 2, 1])
  const done = await settled()
  assert.equal(done.status, 'ready', JSON.stringify(done))
  assert.equal(done.ideas.length, 2) // 이름 · 요청이 없는 셋째는 뺀다
  const [a, b] = done.ideas
  assert.equal(a.name, '지연 입고 관제')
  assert.deepEqual(a.questions, [MODEL.golden_questions[0]]) // 번호 → 문장
  assert.deepEqual(a.commands, [MODEL.golden_commands[0]])
  assert.deepEqual(a.classes, ['Shipment', 'PurchaseOrder']) // 모델에 없는 Ghost 는 뺀다
  assert.equal(a.prompt, '@Shipment 가운데 3일 넘게 늦어진 것을 공급사별로 보여 주고 긴급 처리 버튼을 달아 줘')
  assert.deepEqual(b.questions, ['공급사별 발주 금액은?']) // 문장 그대로도 받고, 없는 번호(9)는 뺀다
  // 에이전트에게 간 것
  const [run] = runs()
  const prompt = run.argv[run.argv.indexOf('-p') + 1]
  for (const s of [MODEL.intent, MODEL.golden_questions[0], '공급사별 발주 금액은?', MODEL.golden_commands[0], 'Shipment.expediteShipment', '(:Shipment)-[:FOR_ORDER]->(:PurchaseOrder)'])
    assert.ok(prompt.includes(s), `프롬프트에 없음: ${s}`)
  assert.equal(run.argv[run.argv.indexOf('--tools') + 1], '') // 도구 없음
  assert.ok(run.argv.includes('--no-session-persistence'))
  assert.ok(!run.argv.includes('--allowed-tools'))
  assert.ok(run.cwd.endsWith(path.join('codeapps', '.ideas-work')))
})

test('추천은 모델마다 남고, 모델이 바뀌거나 「다시 추천」일 때만 다시 묻는다', { skip }, async () => {
  const before = runs().length
  const again = await ideasOf()
  assert.equal(again.body.status, 'ready')
  assert.equal(runs().length, before) // 같은 모델 — 다시 묻지 않는다
  // 골든 퀘스천이 하나 늘면 다시 묻는다
  MODEL.golden_questions.push('이번 주 들어올 선적은?')
  try {
    assert.equal((await ideasOf()).body.status, 'running')
    assert.equal((await settled()).status, 'ready')
    assert.equal(runs().length, before + 1)
  } finally { MODEL.golden_questions.pop() }
  // 「다시 추천」 — 모델이 같아도 새로
  const n = runs().length
  const r = await call('/codeapps/api/ideas', { method: 'POST', body: { schema: MODEL.name } })
  assert.equal(r.body.status, 'running')
  assert.equal((await settled()).status, 'ready')
  assert.equal(runs().length, n + 1)
  const kept = JSON.parse(fs.readFileSync(path.join(tmp, 'codeapps', '.ideas.json'), 'utf8'))
  assert.ok(kept[MODEL.name].fingerprint && kept[MODEL.name].ideas.length === 2)
})

test('데이터만 바뀌면(건수 · 예시 노드의 키) 다시 묻지 않는다 — 지문은 모델의 정의로', { skip }, async () => {
  const before = runs().length
  const saved = JSON.parse(JSON.stringify(GRAPH))
  try {
    GRAPH.count = 40
    GRAPH.example.Shipment = { id: 'S-9', status: 'late', eta: '2026-12-09', carrier: 'KR-EXP', delay_days: 9 }
    const r = await ideasOf()
    assert.equal(r.body.status, 'ready', JSON.stringify(r.body))
    assert.equal(runs().length, before)
  } finally { Object.assign(GRAPH, saved) }
  // 모델의 정의에 속성이 늘면 다시 묻는다
  MODEL.classes[0].properties.push({ name: 'carrier' })
  try {
    assert.equal((await ideasOf()).body.status, 'running')
    assert.equal((await settled()).status, 'ready')
    assert.equal(runs().length, before + 1)
  } finally { MODEL.classes[0].properties.pop() }
})

test('추천은 Studio 화면만 받는다 — 앱(Origin null) · 도구(og-api) 는 403', { skip }, async () => {
  assert.equal((await call(`/codeapps/api/ideas?schema=${encodeURIComponent(MODEL.name)}`, { origin: 'null' })).status, 403)
  assert.equal((await call(`/codeapps/api/ideas?schema=${encodeURIComponent(MODEL.name)}`, { origin: null })).status, 403)
  assert.equal((await call('/codeapps/api/ideas', { method: 'POST', body: { schema: MODEL.name }, origin: null })).status, 403)
})

test('클래스가 없는 모델은 묻지 않고, 없는 모델은 404', { skip }, async () => {
  const n = runs().length
  assert.equal((await ideasOf('빈 모델')).body.status, 'empty')
  assert.equal((await ideasOf('없는 모델')).status, 404)
  assert.equal(runs().length, n)
})

test('답에 JSON 이 없으면 까닭을 남기고, 같은 모델이면 그 까닭을 그대로 보인다(저절로 다시 돌지 않는다)', { skip }, async () => {
  const saved = fs.readFileSync(answerFile, 'utf8')
  fs.writeFileSync(answerFile, '좋은 앱을 몇 개 떠올려 봤습니다.')
  try {
    const n = runs().length
    await call('/codeapps/api/ideas', { method: 'POST', body: { schema: MODEL.name } })
    const done = await settled()
    assert.equal(done.status, 'error')
    assert.match(done.error, /아이디어\(JSON\)를 찾지 못했습니다/)
    assert.equal((await ideasOf()).body.status, 'error')
    assert.equal(runs().length, n + 1)
  } finally { fs.writeFileSync(answerFile, saved) }
  await call('/codeapps/api/ideas', { method: 'POST', body: { schema: MODEL.name } })
  assert.equal((await settled()).status, 'ready')
})

test('고른 아이디어는 앱에 남고, 첫 턴의 에이전트에게 답할 골든 퀘스천 · 실행할 골든 커맨드로 간다', { skip }, async () => {
  const { ideas } = (await ideasOf()).body
  const picked = { ...ideas[0], schema: MODEL.name, extra: 'x'.repeat(10) }
  const made = await call('/codeapps/api/apps', { method: 'POST', body: { name: picked.name, text: picked.prompt, resources: [], idea: picked } })
  assert.equal(made.status, 200)
  const meta = JSON.parse(fs.readFileSync(path.join(tmp, 'codeapps', made.body.id, '.app.json'), 'utf8'))
  assert.deepEqual(Object.keys(meta.idea).sort(), ['classes', 'commands', 'features', 'name', 'questions', 'schema', 'summary'])
  assert.deepEqual(meta.idea.commands, [MODEL.golden_commands[0]])
  const n = runs().length
  assert.equal((await call(`/codeapps/api/apps/${made.body.id}/turns`, { method: 'POST', body: { text: picked.prompt } })).status, 200)
  const run = await until(() => runs().length > n && runs()[n])
  assert.ok(run, '첫 턴이 시작하지 않았다')
  const prompt = run.argv[run.argv.indexOf('-p') + 1]
  assert.ok(run.argv.includes('--allowed-tools')) // 코드를 쓰는 턴은 원래 도구 그대로
  assert.ok(prompt.includes('## 고른 앱 아이디어 — 「지연 입고 관제」'))
  assert.ok(prompt.includes(`- ${MODEL.golden_questions[0]}`))
  assert.ok(prompt.includes(`- ${MODEL.golden_commands[0]}`))
  assert.ok(prompt.includes('사람의 요청이 이 아이디어와 다르면 사람의 요청을 따른다.'))
  // 아이디어 없이 만든 앱에는 그 절이 없다
  const plain = await call('/codeapps/api/apps', { method: 'POST', body: { name: 'p', text: '표', resources: [] } })
  assert.equal(JSON.parse(fs.readFileSync(path.join(tmp, 'codeapps', plain.body.id, '.app.json'), 'utf8')).idea, undefined)
  await until(async () => !(await call(`/codeapps/api/apps/${made.body.id}`)).body.running)
})

test('parseIdeas · cleanIdea: 모양만 지킨다(최대 넷, 번호 · 문장 · 모델의 클래스)', () => {
  const src = { questions: ['q1', 'q2'], commands: ['c1'], classes: [{ name: 'A' }] }
  const many = { ideas: Array.from({ length: 6 }, (_, i) => ({ name: `앱${i}`, prompt: `요청 ${i}`, questions: [2, 2, 'q1'], commands: [0, 1], classes: ['A', 'B'] })) }
  const out = parseIdeas('설명 먼저 ' + JSON.stringify(many) + ' 끝', src)
  assert.equal(out.length, 4)
  assert.deepEqual(out[0].questions, ['q2', 'q1'])
  assert.deepEqual(out[0].commands, ['c1'])
  assert.deepEqual(out[0].classes, ['A'])
  assert.deepEqual(parseIdeas(JSON.stringify([{ name: 'x', prompt: 'y' }]), src).map((x) => x.id), ['idea-1'])
  assert.throws(() => parseIdeas('없음', src), /JSON/)
  assert.throws(() => parseIdeas('{"ideas":[{"name":""}]}', src), /이름과 요청/)
  assert.equal(cleanIdea(null), null)
  assert.equal(cleanIdea({ summary: '이름 없음' }), null)
  assert.deepEqual(cleanIdea({ name: ' a ', questions: ['q', 3, ''], evil: 1 }), { name: 'a', summary: '', features: [], questions: ['q'], commands: [], classes: [] })
})
