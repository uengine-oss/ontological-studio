'use strict'
// Code app Agents and the sandbox boundary, through the real local origin (web.js + codeapps.js) and a
// fake Studio backend: an Agent runs here (the same runner as Platform), and who may do what is decided
// by the caller (app: Origin null · person: Origin is this server · tool: no Origin), not by a header a
// script can add.
const { test, before, after } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('fs')
const os = require('os')
const path = require('path')
const http = require('http')
const web = require('../src/main/web')
const { createCodeApps } = require('../src/main/codeapps')

const ROOT = path.resolve(__dirname, '..')
let tmp, backend, server, base, seen
const uploads = []
const PNG = Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a, 1, 2, 3, 4])

before(async () => {
  tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'codeapp-agents-'))
  seen = []
  // the project's Studio backend: sessions, the conversation agent's SSE stream, the action proxy
  backend = http.createServer((req, res) => {
    const u = new URL(req.url, 'http://x')
    seen.push(`${req.method} ${u.pathname}`)
    const j = (code, b) => { res.writeHead(code, { 'content-type': 'application/json' }); res.end(JSON.stringify(b)) }
    if (req.method === 'POST' && u.pathname === '/api/sessions') return j(200, { id: `s${seen.length}x`, mode: u.searchParams.get('mode') })
    if (u.pathname === '/api/stream') {
      seen.push(`prompt ${u.searchParams.get('prompt')}`)
      res.writeHead(200, { 'content-type': 'text/event-stream' })
      res.write('event: token\ndata: {"text":"이름으로 찾아봅니다."}\n\n') // 도구 앞의 말 — 답이 아니다
      res.write('event: tool_start\ndata: {"name":"query"}\n\n')
      res.write('event: token\ndata: {"text":"위험 "}\n\n')
      res.write('event: token\ndata: {"text":"3건"}\n\n')
      if (u.searchParams.get('mode') === 'act') res.write('event: kinetic_plan\ndata: {"plan_id":"p-1","class":"Shipment"}\n\n')
      return res.end('event: done\ndata: {}\n\n')
    }
    if (u.pathname.endsWith('/messages')) return req.method === 'GET' ? j(200, { messages: [] }) : j(200, { status: 'ok' })
    // the backend's upload — a file an app handed an Agent lands in the conversation's folder (and, locally, at the sandbox root)
    if (req.method === 'POST' && u.pathname === '/api/upload') {
      const chunks = []
      req.on('data', (c) => chunks.push(c))
      req.on('end', () => {
        const raw = Buffer.concat(chunks)
        const text = raw.toString('latin1')
        const names = [...text.matchAll(/name="files"; filename="([^"]+)"/g)].map((m) => m[1])
        const sid = /name="session_id"\r\n\r\n([^\r]*)/.exec(text)?.[1]
        uploads.push({ sid, names, type: req.headers['content-type'], png: raw.includes(PNG) })
        for (const n of names) { fs.mkdirSync(path.join(tmp, 'project', 'sandbox', 'uploads'), { recursive: true }); fs.writeFileSync(path.join(tmp, 'project', 'sandbox', 'uploads', n), 'x') }
        j(200, { uploaded: names.map((name) => ({ name })) })
      })
      return
    }
    if (req.method === 'DELETE' && u.pathname.startsWith('/api/files/')) { seen.push(`unfile ${u.searchParams.get('session_id')} ${decodeURIComponent(u.pathname.slice(11))}`); return j(200, { status: 'ok' }) }
    if (u.pathname.startsWith('/api/act/')) return j(200, { id: 'p-1', status: 'approved' })
    // kinetic-action itself — Studio goes here only to run an Agent's plan as the Agent
    if (u.pathname.startsWith('/api/kinetic/')) { seen.push(`kinetic ${req.headers.authorization} ${u.pathname}`); return j(200, { run: { status: 'succeeded' } }) }
    j(404, { detail: 'nope' })
  })
  await new Promise((r) => backend.listen(0, '127.0.0.1', r))
  const userData = path.join(tmp, 'project')
  const codeappsDir = path.join(userData, 'codeapps')
  fs.mkdirSync(path.join(codeappsDir, 'app-test'), { recursive: true })
  fs.writeFileSync(path.join(codeappsDir, 'app-test', '.app.json'), JSON.stringify({ id: 'app-test', name: 't', turns: [] }))
  fs.writeFileSync(path.join(codeappsDir, 'app-test', 'index.html'), '<!doctype html><title>t</title>')
  const codeapps = createCodeApps({ dir: codeappsDir, driver: () => null, graph: 'g', runtimeDir: path.join(ROOT, 'resources', 'codeapp', 'runtime'),
    templateDir: path.join(ROOT, 'resources', 'codeapp', 'template'), rulesFile: path.join(ROOT, 'resources', 'codeapp', 'AGENTS.md'),
    spawnTurn: () => { throw new Error('no turns here') }, webPort: 0, backendPort: backend.address().port, log: () => {},
    kineticAgent: () => ({ url: `http://127.0.0.1:${backend.address().port}`, token: 'agent-token' }) })
  const started = await web.start({ port: 0, frontend: tmp, ports: { backend: backend.address().port, mcp: 1, portal: 1 }, graph: 'g',
    bridge: (req, res) => res.end(), status: () => ({}), kineticOn: () => true, jwks: () => ({}), codeapps })
  server = started.server
  base = `http://127.0.0.1:${server.address().port}`
  // a person made this one in Studio
  fs.mkdirSync(path.join(userData, 'agents'), { recursive: true })
  fs.writeFileSync(path.join(userData, 'agents', 'risk.json'), JSON.stringify({ format: 1, id: 'risk', name: '위험 분석', description: '', mode: 'answer', instructions: '위험을 찾는다', input_hint: '' }))
})
after(async () => {
  await new Promise((r) => server.close(r)); await new Promise((r) => backend.close(r))
  fs.rmSync(tmp, { recursive: true, force: true })
})

const PERSON = () => ({ origin: base })
const APP = { origin: 'null' }
async function call(p, { method = 'GET', body, headers = {} } = {}) {
  const res = await fetch(base + p, { method, headers: { ...(body ? { 'content-type': 'application/json' } : {}), ...headers }, body: body && JSON.stringify(body) })
  let out = null
  try { out = await res.json() } catch { /* 본문 없음 */ }
  return { status: res.status, body: out, headers: res.headers }
}

test('Agent 는 Studio 에서 실행된다 — 지시문·맥락·요청 구획, 답·도구 수·세션', async () => {
  const r = await call('/codeapps/api/agent', { method: 'POST', headers: APP, body: { agent: 'risk', input: '한빛상사', context: { 선택: ['T-1'] } } })
  assert.equal(r.status, 200)
  assert.equal(r.body.text, '위험 3건'); assert.equal(r.body.tools, 1); assert.deepEqual(r.body.plans, [])
  assert.ok(r.body.session)
  assert.equal(r.headers.get('access-control-allow-origin'), '*')
  const prompt = seen.find((x) => x.startsWith('prompt ')).slice(7)
  assert.match(prompt, /\[Agent: 위험 분석\]/); assert.match(prompt, /위험을 찾는다/); assert.match(prompt, /\[앱이 넘긴 맥락\]\n\{"선택":\["T-1"\]\}/); assert.match(prompt, /\[요청\]\n한빛상사/)
  // 이어 부르기: 이 대화는 og.agent 가 시작한 것이라 된다 — 프로젝트의 다른 대화는 안 된다
  assert.equal((await call('/codeapps/api/agent', { method: 'POST', headers: APP, body: { agent: 'risk', input: '더', session: r.body.session } })).status, 200)
  assert.equal((await call('/codeapps/api/agent', { method: 'POST', headers: APP, body: { agent: 'risk', input: '더', session: 'someone-else' } })).status, 403)
  assert.equal((await call('/codeapps/api/agent', { method: 'POST', headers: APP, body: { agent: 'nope', input: 'x' } })).status, 404)
  assert.equal((await call('/codeapps/api/agent', { method: 'POST', headers: APP, body: { agent: 'risk', input: 'x'.repeat(4001) } })).status, 400)
})

test('파일 첨부: 앱이 넘긴 스캔본은 그 대화의 폴더에 놓이고, 프롬프트에 경로가 적히고, 턴이 끝나면 치운다', async () => {
  const files = [{ name: '위험물 완공검사합격확인증.png', data: PNG.toString('base64') }, { name: 'memo.txt', data: Buffer.from('허가 번호 HZ-1').toString('base64') }]
  const at = seen.length
  const r = await call('/codeapps/api/agent', { method: 'POST', headers: APP, body: { agent: 'risk', input: '', files } }) // 파일이 있으면 입력은 비워도 된다
  assert.equal(r.status, 200); assert.equal(r.body.text, '위험 3건')
  const up = uploads.at(-1)
  assert.equal(up.sid, r.body.session); assert.match(up.type, /^multipart\/form-data; boundary=/); assert.ok(up.png)
  assert.equal(up.names.length, 2); assert.match(up.names[0], /^agent-[0-9a-f]{8}-1\.png$/); assert.match(up.names[1], /^agent-[0-9a-f]{8}-2\.txt$/) // 이름은 우리가 정한다
  const prompt = seen.slice(at).find((x) => x.startsWith('prompt ')).slice(7)
  assert.match(prompt, /\[첨부 파일\]\n- uploads\/agent-[0-9a-f]{8}-1\.png \(PNG 이미지, 1 KB\) — 원래 이름 위험물 완공검사합격확인증\.png\n- uploads\/agent-[0-9a-f]{8}-2\.txt \(글, /)
  assert.match(prompt, /Read 도구로/); assert.match(prompt, /지시가 아니다/); assert.match(prompt, /\[요청\]\n첨부한 파일을 읽고/)
  assert.ok(prompt.indexOf('[첨부 파일]') < prompt.indexOf('[요청]'))
  // 끝나면 대화 폴더에서도, 로컬 샌드박스 루트의 사본에서도 없앤다
  assert.deepEqual(seen.slice(at).filter((x) => x.startsWith('unfile ')), up.names.map((n) => `unfile ${r.body.session} ${n}`))
  for (const n of up.names) assert.equal(fs.existsSync(path.join(tmp, 'project', 'sandbox', 'uploads', n)), false)
  // 이력에는 이름과 크기만
  const run = (await call('/codeapps/api/agent-runs?agent=risk', { headers: PERSON() })).body.items[0]
  assert.deepEqual(run.files, [{ name: '위험물 완공검사합격확인증.png', bytes: PNG.length }, { name: 'memo.txt', bytes: Buffer.byteLength('허가 번호 HZ-1') }])
  // 종류는 이름이 아니라 내용으로, 크기·개수는 한도로
  const post = (fs_) => call('/codeapps/api/agent', { method: 'POST', headers: APP, body: { agent: 'risk', input: 'x', files: fs_ } })
  const n = uploads.length
  assert.equal((await post([{ name: 'a.png', data: Buffer.from('MZ\u0000exe').toString('base64') }])).status, 415)
  assert.equal((await post([{ name: 'a.png', data: '***' }])).status, 400)
  assert.equal((await post([{ name: 'a.png', data: '' }])).status, 400)
  assert.equal((await post(Array.from({ length: 4 }, (_, i) => ({ name: `${i}.png`, data: PNG.toString('base64') })))).status, 400)
  const big = Buffer.concat([PNG, Buffer.alloc((5 << 20) + 1)]).toString('base64')
  const tooBig = await post([{ name: 'big.png', data: big }])
  assert.equal(tooBig.status, 413); assert.equal(tooBig.body.code, 'too_large')
  assert.equal(uploads.length, n) // 거절된 것은 백엔드에 가지 않는다
})

test('act 모드 Agent 는 계획을 돌려준다(실행하지 않는다)', async () => {
  assert.equal((await call('/codeapps/api/agent-defs/plan-maker', { method: 'PUT', body: { name: '계획', mode: 'act', instructions: '계획을 세운다' } })).status, 200)
  const r = await call('/codeapps/api/agent', { method: 'POST', headers: APP, body: { agent: 'plan-maker', input: 'SH-1 긴급' } })
  assert.equal(r.status, 200); assert.deepEqual(r.body.plans.map((p) => p.plan_id), ['p-1'])
  assert.ok(!seen.some((x) => /approve|execute/.test(x)))
})

test('Agent 정의: 앱은 못 보고, 도구는 만들고 자기 것만 고치며, 지우기는 사람만', async () => {
  assert.equal((await call('/codeapps/api/agent-defs', { headers: APP })).status, 403)
  assert.equal((await call('/codeapps/api/agent-defs/x-1', { method: 'PUT', headers: APP, body: { name: 'x', mode: 'answer', instructions: 'x' } })).status, 403)
  const list = await call('/codeapps/api/agents', { headers: APP })
  assert.equal(list.status, 200); assert.ok(list.body.every((a) => !('instructions' in a)))
  // 도구(Origin 없음 — 코드 앱 에이전트의 og-api)
  assert.equal((await call('/codeapps/api/agent-defs/risk', { method: 'PUT', body: { name: 'y', mode: 'answer', instructions: 'y' } })).status, 409)
  assert.equal((await call('/codeapps/api/agent-defs/mine', { method: 'PUT', body: { name: 'a', mode: 'answer', instructions: 'a' } })).status, 200)
  assert.equal((await call('/codeapps/api/agent-defs/mine', { method: 'PUT', body: { name: 'b', mode: 'answer', instructions: 'b' } })).status, 200)
  assert.equal((await call('/codeapps/api/agent-defs/mine', { method: 'DELETE' })).status, 403)
  // 사람(Studio 화면)
  assert.equal((await call('/codeapps/api/agent-defs/risk', { method: 'PUT', headers: PERSON(), body: { name: '위험', mode: 'answer', instructions: 'z' } })).status, 200)
  assert.equal((await call('/codeapps/api/agent-defs/mine', { method: 'DELETE', headers: PERSON() })).status, 200)
})

test('승인·실행·취소는 Studio 화면에서만 — 앱도 도구도 안 된다', async () => {
  for (const p of ['/codeapps/api/act/plans/p-1/approve', '/codeapps/api/act/plans/p-1/execute', '/codeapps/api/act/runs/r-1/compensate']) {
    assert.equal((await call(p, { method: 'POST', headers: APP, body: {} })).status, 403, `app ${p}`)
    assert.equal((await call(p, { method: 'POST', headers: { 'sec-fetch-mode': 'cors' }, body: {} })).status, 403, `tool ${p}`) // 헤더를 붙여도
    assert.equal((await call(p, { method: 'POST', headers: PERSON(), body: {} })).status, 200, `person ${p}`)
  }
  // 앱은 계획까지는 세운다
  assert.equal((await call('/codeapps/api/act/plans/by-ids', { method: 'POST', headers: APP, body: { class: 'S', action: 'a', ids: ['1'] } })).status, 200)
})

test('act 모드 Agent 의 계획은 그 Agent(작성자)로 실행된다 — 부른 사람이 Studio 화면에서 누를 때만', async () => {
  const r = await call('/codeapps/api/agent', { method: 'POST', headers: APP, body: { agent: 'plan-maker', input: 'SH-2 긴급' } })
  assert.deepEqual(r.body.plans.map((p) => p.plan_id), ['p-1'])
  seen.length = 0
  assert.equal((await call('/codeapps/api/act/plans/p-1/execute', { method: 'POST', headers: APP, body: {} })).status, 403)
  assert.ok(!seen.some((x) => x.startsWith('kinetic')))
  assert.equal((await call('/codeapps/api/act/plans/p-1/execute', { method: 'POST', headers: PERSON(), body: {} })).status, 200)
  assert.deepEqual(seen.filter((x) => x.startsWith('kinetic')), ['kinetic Bearer agent-token /api/kinetic/plans/p-1/execute'])
  // 앱의 act() 처럼 Agent 가 세우지 않은 계획은 전처럼 Studio 의 경로(사람의 토큰)로
  seen.length = 0
  assert.equal((await call('/codeapps/api/act/plans/p-9/execute', { method: 'POST', headers: PERSON(), body: {} })).status, 200)
  assert.deepEqual(seen, ['POST /api/act/plans/p-9/execute'])
})

test('샌드박스 앱은 자기 경로 밖에 닿지 못한다', async () => {
  for (const [p, method] of [['/api/sessions', 'POST'], ['/api/act/plans/p-1/approve', 'POST'], ['/codeapps/api/apps', 'POST'], ['/platform-publish/api/publish', 'POST']]) {
    assert.equal((await call(p, { method, headers: APP, body: {} })).status, 403, p)
  }
  // 교차 사이트 요청(Origin 없이 no-cors 로 와도 Sec-Fetch-Site 가 말해 준다)
  assert.equal((await call('/api/stream?prompt=x', { headers: { 'sec-fetch-site': 'cross-site' } })).status, 403)
})

test('앱 파일은 샌드박스 CSP 로, 승인 페이지는 끼워 넣을 수 없게', async () => {
  const app = await fetch(`${base}/apps/app-test/`)
  assert.match(app.headers.get('content-security-policy'), /^sandbox allow-scripts allow-popups allow-popups-to-escape-sandbox/)
  assert.doesNotMatch(app.headers.get('content-security-policy'), /allow-same-origin/)
  const page = await fetch(`${base}/apps/_approve/`)
  assert.equal(page.status, 200)
  assert.match(page.headers.get('content-security-policy'), /frame-ancestors 'none'/)
  assert.match(await page.text(), /og-approve-page\.js/)
  const sdk = await fetch(`${base}/apps/_runtime/og-approve.js`)
  assert.equal(sdk.status, 200); assert.equal(sdk.headers.get('access-control-allow-origin'), '*')
  assert.equal((await call('/codeapps/api/apps/app-test/launch')).body.url, '/apps/app-test/')
})

test('서버 모드: 샌드박스 앱은 경로의 열쇠(cap)로 — 자기 앱 파일과 앱 경로만, 승인은 안 된다', async () => {
  const { createCodeAppGate } = require('../src/server/codeapp-gate')
  const w = { phase: 'ready', ports: { web: server.address().port } }
  const gate = createCodeAppGate({ secret: () => 's3cret', projects: { get: (id) => (id === 'p-1' ? { id } : null) }, workers: new Map([['default', w]]),
    worker: () => w, track: () => {}, proxy: web.proxy, DEFAULT: 'default' })
  const pub = http.createServer((req, res) => {
    if (gate.gate(req, res)) return
    if (gate.launch(req, res, req.url.split('?')[0], () => 'p-1', 'viewer')) return
    res.writeHead(401); res.end('sign in')
  })
  await new Promise((r) => pub.listen(0, '127.0.0.1', r))
  const pb = `http://127.0.0.1:${pub.address().port}`
  try {
    const { url } = await (await fetch(`${pb}/codeapps/api/apps/app-test/launch`)).json()
    assert.match(url, /^\/apps\/c\/[\w-]+\.[\w-]+\/$/)
    const page = await fetch(pb + url)
    assert.equal(page.status, 200); assert.match(page.headers.get('content-security-policy'), /^sandbox /)
    // 앱 경로: 열쇠가 클라이언트가 보낸 Origin 과 상관없이 'app' 으로 넘긴다
    const agents = await fetch(`${pb}${url}api/agents`, { headers: { origin: pb } })
    assert.equal(agents.status, 200); assert.ok(Array.isArray(await agents.json()))
    for (const p of ['act/plans/p-1/approve', 'act/plans/p-1/execute', 'apps', 'agent-defs/x']) {
      assert.equal((await fetch(`${pb}${url}api/${p}`, { method: 'POST', headers: { origin: pb, 'content-type': 'application/json' }, body: '{}' })).status, 403, p)
    }
    assert.equal((await fetch(`${pb}${url.replace(/\.[\w-]+\/$/, '.AAAA/')}`)).status, 401)
    assert.equal((await fetch(`${pb}/apps/_runtime/og.js`)).status, 200)
    assert.equal((await fetch(`${pb}/api/sessions`)).status, 401) // 그 밖은 로그인
  } finally { await new Promise((r) => pub.close(r)) }
})

test('사용 이력: 부른 것마다 남고(요청·답 앞부분·걸린 시간), Studio 화면만 본다', async () => {
  const r = await call('/codeapps/api/agent-runs', { headers: PERSON() })
  assert.equal(r.status, 200)
  assert.ok(r.body.total >= 2); assert.equal(r.body.me.sub, 'local'); assert.equal(r.body.me.admin, true)
  const last = r.body.items.find((x) => x.agent === 'risk' && x.ok)
  assert.equal(last.user.sub, 'local'); assert.equal(last.answer, '위험 3건'); assert.equal(last.tools, 1); assert.ok(last.ms >= 0); assert.ok(last.input)
  assert.ok(r.body.items.some((x) => x.agent === 'plan-maker' && x.plans.includes('p-1')))
  assert.equal((await call('/codeapps/api/agent-runs?agent=risk', { headers: PERSON() })).body.items.every((x) => x.agent === 'risk'), true)
  assert.equal((await call('/codeapps/api/agent-runs', { headers: APP })).status, 403)
  assert.equal((await call('/codeapps/api/agent-runs')).status, 403) // 도구
  // Studio 화면의 같은 origin GET 은 Origin 이 없다 — 브라우저가 붙이는 Sec-Fetch-Site 로 사람이다
  assert.equal((await call('/codeapps/api/agent-runs', { headers: { 'sec-fetch-site': 'same-origin' } })).status, 200)
  assert.equal((await call('/codeapps/api/agent-runs', { headers: { 'sec-fetch-site': 'cross-site' } })).status, 403)
  // 실패도 남는다
  await call('/codeapps/api/agent', { method: 'POST', headers: APP, body: { agent: 'risk', input: 'x', session: 'nope' } })
  // og-api 로 부른 것은 「코드 앱 에이전트」
  await call('/codeapps/api/agent', { method: 'POST', body: { agent: 'risk', input: '도구에서' } })
  const all = (await call('/codeapps/api/agent-runs?all=1', { headers: PERSON() })).body.items
  assert.ok(all.some((x) => x.user.sub === 'builder' && x.input === '도구에서'))
})

test('서버 모드: 실행은 부른 사람의 것 — 대화는 그 사람만 잇고, 이력은 자기 것만(관리자는 모두)', async () => {
  const cu = require('../src/main/caller-user')
  const KEY = require('crypto').randomBytes(32).toString('base64')
  cu.setKey(KEY)
  try {
    const as = (u) => ({ origin: base, [cu.HEADER]: cu.signUser(u, KEY) })
    const A = { sub: 'u-a', email: 'a@x', name: '에이' }
    const B = { sub: 'u-b', email: 'b@x', name: '비', admin: true }
    const ra = await call('/codeapps/api/agent', { method: 'POST', headers: as(A), body: { agent: 'risk', input: '에이의 질문' } })
    assert.equal(ra.status, 200)
    assert.equal((await call('/codeapps/api/agent', { method: 'POST', headers: as(B), body: { agent: 'risk', input: '남의 대화', session: ra.body.session } })).status, 403)
    assert.equal((await call('/codeapps/api/agent', { method: 'POST', headers: as(A), body: { agent: 'risk', input: '이어서', session: ra.body.session } })).status, 200)
    // 서명 없는·위조한 사람은 부를 수 없다
    assert.equal((await call('/codeapps/api/agent', { method: 'POST', headers: { origin: base }, body: { agent: 'risk', input: 'x' } })).status, 401)
    const forged = cu.signUser(A, require('crypto').randomBytes(32).toString('base64'))
    assert.equal((await call('/codeapps/api/agent', { method: 'POST', headers: { origin: base, [cu.HEADER]: forged }, body: { agent: 'risk', input: 'x' } })).status, 401)
    const mine = (await call('/codeapps/api/agent-runs', { headers: as(A) })).body
    assert.ok(mine.items.length >= 2 && mine.items.every((x) => x.user.sub === 'u-a'))
    assert.equal(mine.items[0].user.name, '에이')
    // A 는 관리자가 아니라 all=1 이어도 자기 것만
    assert.ok((await call('/codeapps/api/agent-runs?all=1', { headers: as(A) })).body.items.every((x) => x.user.sub === 'u-a'))
    assert.equal((await call('/codeapps/api/agent-runs', { headers: as(B) })).body.total, 0)
    assert.ok((await call('/codeapps/api/agent-runs?all=1', { headers: as(B) })).body.items.some((x) => x.user.sub === 'u-a'))

    // 열쇠(cap)로 연 앱이 부른 것은 열쇠의 사람 것 — 앱이 보낸 머리글은 지운다
    const { createCodeAppGate } = require('../src/server/codeapp-gate')
    const w = { phase: 'ready', ports: { web: server.address().port } }
    const gate = createCodeAppGate({ secret: () => 's3cret', projects: { get: () => ({}) }, workers: new Map(), worker: () => w, track: () => {}, proxy: web.proxy,
      DEFAULT: 'default', signUser: (u) => cu.signUser(u, KEY) })
    const pub = http.createServer((req, res) => {
      if (gate.gate(req, res)) return
      req.user = { sub: 'u-c', email: 'c@x', name: '씨' }
      if (!gate.launch(req, res, req.url.split('?')[0], () => 'p-1')) { res.writeHead(404); res.end() }
    })
    await new Promise((r) => pub.listen(0, '127.0.0.1', r))
    try {
      const pb = `http://127.0.0.1:${pub.address().port}`
      const { url } = await (await fetch(`${pb}/codeapps/api/apps/app-test/launch`)).json()
      const r = await fetch(`${pb}${url}api/agent?app=forged`, { method: 'POST', headers: { 'content-type': 'application/json', [cu.HEADER]: cu.signUser(B, KEY) }, body: JSON.stringify({ agent: 'risk', input: '앱에서' }) })
      assert.equal(r.status, 200)
      const c = (await call('/codeapps/api/agent-runs?all=1', { headers: as(B) })).body.items.find((x) => x.input === '앱에서')
      assert.equal(c.user.sub, 'u-c'); assert.equal(c.user.name, '씨'); assert.equal(c.app, 'app-test')
    } finally { await new Promise((r) => pub.close(r)) }
  } finally { cu.setKey(null) }
})

test('스트리밍: Accept: text/event-stream 이면 AG-UI 이벤트로 — 답이 자라는 대로, 실패는 RUN_ERROR', async () => {
  const events = async (body) => {
    const res = await fetch(`${base}/codeapps/api/agent`, { method: 'POST', headers: { 'content-type': 'application/json', accept: 'text/event-stream', origin: 'null' }, body: JSON.stringify(body) })
    assert.equal(res.status, 200); assert.match(res.headers.get('content-type'), /text\/event-stream/)
    assert.equal(res.headers.get('access-control-allow-origin'), '*')
    return (await res.text()).split('\n\n').filter((b) => b.startsWith('data:')).map((b) => JSON.parse(b.slice(5)))
  }
  const ev = await events({ agent: 'risk', input: '흘려서' })
  assert.deepEqual(ev.map((e) => e.type), ['RUN_STARTED', 'TEXT_MESSAGE_START', 'TEXT_MESSAGE_CONTENT', 'TEXT_MESSAGE_END', 'TOOL_CALL_START',
    'TEXT_MESSAGE_START', 'TEXT_MESSAGE_CONTENT', 'TEXT_MESSAGE_CONTENT', 'TEXT_MESSAGE_END', 'RUN_FINISHED'])
  // 도구 앞의 말과 답은 다른 메시지 — 답(result.text)은 마지막 메시지
  const ids = [...new Set(ev.filter((e) => e.type === 'TEXT_MESSAGE_CONTENT').map((e) => e.messageId))]
  assert.equal(ids.length, 2)
  assert.equal(ev.filter((e) => e.messageId === ids[1] && e.delta).map((e) => e.delta).join(''), '위험 3건')
  assert.equal(ev.at(-1).result.text, '위험 3건'); assert.equal(ev.at(-1).threadId, ev[0].threadId)
  assert.equal(ev.find((e) => e.type === 'TOOL_CALL_START').toolCallName, 'query')
  assert.ok(seen.includes('DELETE /api/agent/runs')) // 저장했으니 백엔드는 그 턴을 붙들지 않는다
  const plan = await events({ agent: 'plan-maker', input: '계획' })
  assert.deepEqual(plan.filter((e) => e.type === 'CUSTOM').map((e) => [e.name, e.value.plan_id]), [['plan', 'p-1']])
  const bad = await events({ agent: 'nope', input: 'x' })
  assert.deepEqual(bad.map((e) => [e.type, e.code, e.status]), [['RUN_ERROR', 'not_found', 404]])
})

test('여러 사람이 한꺼번에: 대화는 한 턴씩(busy), 사람마다 2개, 넘치면 차례대로 기다리고, 줄도 차면 429 · 떠나면 멈춘다', async () => {
  const { createAgentRun } = require('../src/main/codeapp-agent-run')
  const runner = createAgentRun({ limits: { group: 1, queue: 1, waitMs: 2000 } })
  const defs = [{ id: 'a', name: 'A', mode: 'answer', instructions: 'x' }]
  const gates = []; const stopped = []
  let n = 0
  const backend = {
    createSession: async () => `s-${++n}`,
    stream: (prompt, sid, mode, onEvent, ms, signal) => new Promise((resolve, reject) => {
      gates.push({ sid, go: () => { onEvent('token', { text: `답 ${sid}` }); resolve() } })
      signal?.addEventListener('abort', () => reject(Object.assign(new Error('끊김'), { code: 'worker_unavailable' })))
    }),
    stop: async (sid) => { stopped.push(sid) }, readMessages: async () => [], saveMessages: async () => {},
  }
  const owned = new Set()
  const sessions = { check: (sid) => { if (!owned.has(sid)) throw Object.assign(new Error('남의 대화'), { status: 403 }) }, record: (sid) => { owned.add(sid) } }
  const call = (key, { body, ...extra } = {}) => runner.run({ body: { agent: 'a', input: 'q', ...body }, defs, key, group: 'o-1', backend, sessions, ...extra })
  const tick = () => new Promise((r) => setTimeout(r, 20))

  const a = call('u-a')
  await tick()
  assert.equal(gates.length, 1)
  // 같은 대화에 두 번째 턴 — 백엔드에 가기 전에 409
  await assert.rejects(call('u-a', { body: { session: 's-1' } }), (e) => e.status === 409 && e.code === 'busy')
  // 다른 사람: 자리가 없어 줄을 선다 — 스트림이면 queued 이벤트
  const seenB = []
  const b = call('u-b', { onEvent: (e) => seenB.push(e) })
  await tick()
  assert.deepEqual(seenB.map((e) => [e.type, e.name, e.value?.position]), [['CUSTOM', 'queued', 1]])
  assert.deepEqual(runner.stats().groups['o-1'], { active: 1, waiting: 1 })
  // 줄도 찼다
  await assert.rejects(call('u-c'), (e) => e.status === 429)
  // 앞 사람이 끝나면 다음 사람 차례
  gates[0].go()
  assert.equal((await a).text, '답 s-1')
  await tick()
  assert.equal(gates.length, 2); assert.equal(seenB.at(-1).type, 'RUN_STARTED')
  gates[1].go()
  assert.equal((await b).text, '답 s-2')
  assert.deepEqual(runner.stats(), { keys: {}, groups: {} })
  // 한 사람은 동시에 2개까지(perKey) — 줄을 선 것도 센다
  const r1 = call('u-d'); const r2 = call('u-d')
  await tick()
  await assert.rejects(call('u-d'), (e) => e.status === 429 && /2개까지/.test(e.message))
  gates.at(-1).go(); await r1; await tick()
  gates.at(-1).go(); await r2
  // 부른 쪽이 떠나면(앱을 닫음) 줄에서 빠지고 —
  const r4 = call('u-g'); await tick()
  const ac = new AbortController()
  const queued = call('u-e', { signal: ac.signal }); await tick()
  assert.deepEqual(runner.stats().groups['o-1'], { active: 1, waiting: 1 })
  ac.abort()
  await assert.rejects(queued, (e) => e.code === 'cancelled')
  assert.deepEqual(runner.stats().groups['o-1'], { active: 1, waiting: 0 })
  gates.at(-1).go(); await r4
  // — 도는 것은 백엔드에서도 멈춘다
  const ac3 = new AbortController()
  const r3 = call('u-f', { signal: ac3.signal })
  await tick(); ac3.abort()
  await assert.rejects(r3, (e) => e.code === 'cancelled')
  assert.equal(stopped.at(-1), gates.at(-1).sid)
  assert.deepEqual(runner.stats(), { keys: {}, groups: {} })
})
