'use strict'
// Stopping a code app turn in the middle — through the real local origin (web.js + codeapps.js) and the real
// turn script (resources/code_app_turn.py) driving a fake CLI that starts a child of its own: 「멈춤」 must end
// the CLI and everything it started (not only the Python wrapper), and the turn is recorded as stopped.
const { test, before, after } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('fs')
const os = require('os')
const path = require('path')
const { spawn, spawnSync } = require('child_process')
const web = require('../src/main/web')
const { createCodeApps } = require('../src/main/codeapps')

const ROOT = path.resolve(__dirname, '..')
const PY = process.env.PYTHON || 'python3'
const skip = process.platform === 'win32' || spawnSync(PY, ['--version']).status !== 0 ? 'POSIX 와 python3 가 필요하다' : false
let tmp, server, base, pids

const alive = (pid) => { try { process.kill(pid, 0); return true } catch { return false } }
const until = async (fn, ms = 8000) => { const end = Date.now() + ms; while (!fn()) { if (Date.now() > end) return false; await new Promise((r) => setTimeout(r, 50)) } return true }

before(async () => {
  if (skip) return
  tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'codeapp-stop-'))
  // cliagents stand-in: the "CLI" is a shell script that prints, starts a child and waits
  const stub = path.join(tmp, 'stub')
  fs.mkdirSync(path.join(stub, 'cliagents'), { recursive: true })
  fs.writeFileSync(path.join(stub, 'cliagents', '__init__.py'), [
    'import os',
    'class Surface:\n    TERMINAL = "terminal"',
    'class _P:\n    def resolve_executable(self):\n        return os.environ["FAKE_CLI"]',
    'class registry:\n    @staticmethod\n    def resolve(agent_id, surface=None):\n        return _P()',
  ].join('\n') + '\n')
  pids = path.join(tmp, 'pids')
  const cli = path.join(tmp, 'fake-cli')
  fs.writeFileSync(cli, `#!/bin/sh\necho "앱을 쓰는 중"\nsleep 300 &\necho $! >> '${pids}'\necho $$ >> '${pids}'\nsleep 300\n`)
  fs.chmodSync(cli, 0o755)

  const dir = path.join(tmp, 'codeapps')
  fs.mkdirSync(path.join(dir, 'app-stop'), { recursive: true })
  fs.writeFileSync(path.join(dir, 'app-stop', '.app.json'), JSON.stringify({ id: 'app-stop', name: 's', session_id: 'x', turns: [] }))
  const codeapps = createCodeApps({ dir, driver: () => null, graph: 'g', runtimeDir: path.join(ROOT, 'resources', 'codeapp', 'runtime'),
    templateDir: path.join(ROOT, 'resources', 'codeapp', 'template'), rulesFile: path.join(ROOT, 'resources', 'codeapp', 'AGENTS.md'),
    spawnTurn: () => spawn(PY, [path.join(ROOT, 'resources', 'code_app_turn.py')], { env: { ...process.env, PYTHONPATH: stub, FAKE_CLI: cli, EXTERNAL_AGENT_ID: 'codex' } }),
    webPort: 0, backendPort: 0, log: () => {} })
  const started = await web.start({ port: 0, frontend: tmp, ports: { backend: 1, mcp: 1, portal: 1 }, graph: 'g',
    bridge: (req, res) => res.end(), status: () => ({}), kineticOn: () => false, jwks: () => ({}), codeapps })
  server = started.server
  base = `http://127.0.0.1:${server.address().port}`
})
after(async () => {
  if (skip) return
  await new Promise((r) => server.close(r))
  fs.rmSync(tmp, { recursive: true, force: true })
})

const call = async (p, { method = 'GET', body, origin = base } = {}) => {
  const res = await fetch(base + p, { method, headers: { ...(origin ? { origin } : {}), ...(body ? { 'content-type': 'application/json' } : {}) }, body: body && JSON.stringify(body) })
  return { status: res.status, body: await res.json().catch(() => null) }
}

test('「멈춤」: CLI 와 그것이 띄운 것까지 끝나고, 턴은 실패가 아니라 멈춤으로 남는다', { skip }, async () => {
  assert.equal((await call('/codeapps/api/apps/app-stop/stop', { method: 'POST' })).status, 409) // 도는 것이 없다
  assert.equal((await call('/codeapps/api/apps/app-stop/turns', { method: 'POST', body: { text: '표를 그려 줘' } })).status, 200)
  assert.ok(await until(() => fs.existsSync(pids) && fs.readFileSync(pids, 'utf8').trim().split('\n').length >= 2), 'CLI 가 시작하지 않았다')
  const [child, cliPid] = fs.readFileSync(pids, 'utf8').trim().split('\n').map(Number)
  assert.ok(alive(child) && alive(cliPid))
  assert.equal((await call('/codeapps/api/apps/app-stop/stop', { method: 'POST', origin: 'null' })).status, 403) // 앱은 못 한다
  assert.equal((await call('/codeapps/api/apps/app-stop/stop', { method: 'POST', origin: null })).status, 403) // 도구(og-api)도
  assert.deepEqual((await call('/codeapps/api/apps/app-stop/stop', { method: 'POST' })).body, { stopping: true })
  assert.ok(await until(() => !alive(child) && !alive(cliPid)), 'CLI 가 띄운 것이 남았다')
  let app
  assert.ok(await (async () => { for (let i = 0; i < 100; i++) { app = (await call('/codeapps/api/apps/app-stop')).body; if (!app.running) return true; await new Promise((r) => setTimeout(r, 50)) } return false })())
  const last = app.turns.at(-1)
  assert.equal(last.ok, false); assert.equal(last.stopped, true)
  const list = (await call('/codeapps/api/apps')).body.apps.find((a) => a.id === 'app-stop')
  assert.equal(list.stopped, true)
  // 저장된 이벤트에 'stopped' 가 있고, 실패 문구는 없다
  const meta = JSON.parse(fs.readFileSync(path.join(tmp, 'codeapps', 'app-stop', '.app.json'), 'utf8'))
  const kinds = meta.turns.at(-1).events.map((e) => e.kind)
  assert.ok(kinds.includes('stopped')); assert.ok(!kinds.includes('error'), kinds.join(','))
  // 멈춘 뒤 다음 턴을 보낼 수 있다
  fs.rmSync(pids, { force: true })
  assert.equal((await call('/codeapps/api/apps/app-stop/turns', { method: 'POST', body: { text: '이어서' } })).status, 200)
  assert.ok(await until(() => fs.existsSync(pids) && fs.readFileSync(pids, 'utf8').trim().split('\n').length >= 2))
  assert.equal((await call('/codeapps/api/apps/app-stop/stop', { method: 'POST' })).status, 200)
  const again = fs.readFileSync(pids, 'utf8').trim().split('\n').map(Number)
  assert.ok(await until(() => again.every((p) => !alive(p))))
})
