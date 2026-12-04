'use strict'
// Opening a code app whose last turn already finished (or after a restart) replays that turn from .app.json.
// The request must appear exactly once — whether the stored events start with it (the usual case) or the
// 400-event slice cut it away on a long turn.
const { test, before, after } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('fs')
const os = require('os')
const path = require('path')
const { createCodeApps } = require('../src/main/codeapps')

const ROOT = path.resolve(__dirname, '..')
let tmp, codeapps

const writeApp = (id, events) => {
  fs.mkdirSync(path.join(tmp, id), { recursive: true })
  fs.writeFileSync(path.join(tmp, id, '.app.json'), JSON.stringify({ id, name: 'r', session_id: 'x', turns: [
    { text: '앞 요청', resources: [], ok: true, report: '앞 보고' },
    { text: '표를 그려 줘', resources: [], ok: true, report: '다 했습니다', events },
  ] }))
}

// a fake req/res pair: collects the SSE `data:` lines
const replay = async (id) => {
  let out = ''
  await new Promise((resolve) => {
    const res = { writeHead() {}, setHeader() {}, write(s) { out += s; return true }, end(s) { if (s) out += s; resolve() } }
    const req = { method: 'GET', url: `/codeapps/api/apps/${id}/events?from=0`, headers: {}, on() {}, socket: { remoteAddress: '127.0.0.1' } }
    codeapps.handle(req, res, `/apps/${id}/events?from=0`)
  })
  return out.split('\n\n').filter((c) => c.startsWith('data: ')).map((c) => JSON.parse(c.slice(6)))
}

before(() => {
  tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'codeapp-replay-'))
  codeapps = createCodeApps({ dir: tmp, driver: () => null, graph: 'g', runtimeDir: path.join(ROOT, 'resources', 'codeapp', 'runtime'),
    templateDir: path.join(ROOT, 'resources', 'codeapp', 'template'), rulesFile: path.join(ROOT, 'resources', 'codeapp', 'AGENTS.md'),
    spawnTurn: () => { throw new Error('no agent runs here') }, webPort: 0, backendPort: 0, log: () => {} })
})
after(() => fs.rmSync(tmp, { recursive: true, force: true }))

const check = (evs) => {
  assert.equal(evs.filter((e) => e.kind === 'user').length, 1, JSON.stringify(evs))
  assert.equal(evs[0].kind, 'user'); assert.equal(evs[0].text, '표를 그려 줘')
  assert.deepEqual(evs.at(-1), { kind: 'done', ok: true, replay: true })
}

test('저장된 이벤트가 요청으로 시작하면 요청은 한 번만 재생된다', async () => {
  writeApp('app-a', [{ kind: 'user', text: '표를 그려 줘', resources: [] }, { kind: 'token', text: '그립니다' }, { kind: 'final', text: '다 했습니다' }])
  const evs = await replay('app-a')
  check(evs)
  assert.deepEqual(evs.map((e) => e.kind), ['user', 'token', 'final', 'done'])
})

test('긴 턴에서 요청이 잘려 나갔어도 요청은 한 번 재생된다', async () => {
  writeApp('app-b', [{ kind: 'token', text: '…이어서' }, { kind: 'final', text: '다 했습니다' }])
  const evs = await replay('app-b')
  check(evs)
  assert.deepEqual(evs.map((e) => e.kind), ['user', 'token', 'final', 'done'])
})
