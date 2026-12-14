'use strict'
// 액션 실행기(kinetic-action)가 studio.env 의 사용자 값을 받는지 — 「시스템 등록」의 인증 환경 변수($ERP_API_KEY 등)는
// 실행기 환경에서 읽힌다(kinetic-action app/sysauth.py). 앱이 정하는 값(KINETIC_* · PYTHON* · PATH · DYLD_/LD_)은
// studio.env 가 덮지 못하고, 예제 시스템의 비밀 이름을 studio.env 에 쓰면 예제 서비스도 같은 값으로 뜬다.
// 프로세스는 띄우지 않는다 — procs.start 를 가로채 넘긴 환경만 본다.
const test = require('node:test')
const assert = require('node:assert')
const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')

const procs = require('../src/main/procs')
const kinetic = require('../src/main/kinetic')

const SEC = { erpApiKey: 'sample-erp', wmsBasic: 'kinetic:sample-wms', crmToken: 'sample-crm', svcPassword: 'svc', pgPassword: 'pg', kineticInternal: 'internal' }

test('userEnvForKinetic — 사용자 값은 넘기고 앱이 정하는 이름은 뺀다', () => {
  const { passed, blocked } = kinetic.userEnvForKinetic({
    ERP_API_KEY: 'k', PLAN_SVC_API_KEY: 'p', HTTPS_PROXY: 'http://proxy:3128', OPENAI_API_KEY: 'o', AGENT_BACKEND: 'cliagents',
    KINETIC_URL: 'http://x', KINETIC_DB_URL: 'sqlite:////tmp/x.db', PYTHONPATH: '/evil', PYTHONHOME: '/evil', PATH: '/evil', Path: '/evil',
    DYLD_INSERT_LIBRARIES: '/evil.dylib', LD_PRELOAD: '/evil.so',
  })
  assert.deepStrictEqual(passed, { ERP_API_KEY: 'k', PLAN_SVC_API_KEY: 'p', HTTPS_PROXY: 'http://proxy:3128' })
  assert.deepStrictEqual(blocked.sort(), ['AGENT_BACKEND', 'DYLD_INSERT_LIBRARIES', 'KINETIC_DB_URL', 'KINETIC_URL', 'LD_PRELOAD', 'OPENAI_API_KEY', 'PATH', 'PYTHONHOME', 'PYTHONPATH', 'Path'])
  assert.deepStrictEqual(kinetic.userEnvForKinetic({}), { passed: {}, blocked: [] })
})

test('studio.env.example 의 앱 설정은 모두 실행기에 넘기지 않는다 (「내 시스템의 인증 비밀」 절의 예시만 넘김)', () => {
  const text = fs.readFileSync(path.join(__dirname, '..', 'resources', 'studio.env.example'), 'utf8')
  const mine = text.slice(text.indexOf('# 내가 등록한 시스템의 인증 비밀'))
  const ownNames = new Set([...mine.split(/\n\s*\n/)[0].matchAll(/^#?\s*([A-Z][A-Z0-9_]*)=/gm)].map((m) => m[1]))
  assert.deepStrictEqual([...ownNames], ['ERP_API_KEY'])
  const names = [...new Set([...text.matchAll(/^#?\s*([A-Z][A-Z0-9_]*)=/gm)].map((m) => m[1]))].filter((n) => !ownNames.has(n))
  assert.ok(names.length >= 10, names.join(','))
  const { passed } = kinetic.userEnvForKinetic(Object.fromEntries(names.map((n) => [n, 'x'])))
  assert.deepStrictEqual(Object.keys(passed), [], `앱 설정이 실행기로 넘어감: ${Object.keys(passed).join(', ')}`)
})

test('secretsEnv — 예제 비밀은 설치별 값, studio.env 에 같은 이름이 있으면 그 값', () => {
  assert.deepStrictEqual(kinetic.secretsEnv(SEC), { ERP_API_KEY: 'sample-erp', WMS_BASIC: 'kinetic:sample-wms', CRM_TOKEN: 'sample-crm' })
  assert.deepStrictEqual(kinetic.secretsEnv(SEC, { ERP_API_KEY: 'mine' }), { ERP_API_KEY: 'mine', WMS_BASIC: 'kinetic:sample-wms', CRM_TOKEN: 'sample-crm' })
})

test('start — 실행기와 예제 서비스가 받는 환경', async (t) => {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'kinetic-env-'))
  t.after(() => fs.rmSync(tmp, { recursive: true, force: true }))
  fs.writeFileSync(path.join(tmp, 'studio.env'), [
    '# 내 시스템 비밀',
    'PLAN_SVC_API_KEY=plan-secret',
    'ERP_API_KEY="my-erp-key"',
    'KINETIC_DB_URL=sqlite:////tmp/elsewhere.db',
    'KINETIC_SVC_DIRECT=0',
    'PYTHONPATH=/evil',
    'EMPTY_ONE=',
  ].join('\n'))
  const started = {}
  t.mock.method(procs, 'start', (name, command, args, opts) => { started[name] = opts.env; return { pid: 1 } })
  t.mock.method(procs, 'waitFor', async () => {})
  const lines = []
  const rt = { root: path.join(tmp, 'runtime'), resources: path.join(tmp, 'resources'), studioPython: path.join(tmp, 'py') }
  const dirs = { userData: tmp, userEnv: path.join(tmp, 'studio.env') }
  const ports = { pg: 1, web: 2, bolt: 3, kinetic: 4, erp: 5, wms: 6, crm: 7 }
  await kinetic.start(rt, dirs, ports, SEC, { superuser: 'og', graph: 'ontology', sample: true, log: (l) => lines.push(l) })

  const k = started.kinetic
  assert.strictEqual(k.PLAN_SVC_API_KEY, 'plan-secret', '내 시스템의 비밀이 실행기에 들어간다')
  assert.strictEqual(k.ERP_API_KEY, 'my-erp-key', 'studio.env 의 ERP_API_KEY 가 예제 값을 이긴다')
  assert.strictEqual(k.KINETIC_DB_URL, `sqlite:///${path.join(tmp, 'kinetic.db')}`, '실행기 DB 는 앱이 정한다')
  assert.strictEqual(k.KINETIC_SVC_DIRECT, '1', '직접 모드는 앱이 정한다')
  assert.ok(!String(k.PYTHONPATH).includes('/evil'), 'PYTHONPATH 는 앱이 정한다')
  assert.ok(!('EMPTY_ONE' in k), '빈 값은 넘기지 않는다')
  assert.strictEqual(k.WMS_BASIC, 'kinetic:sample-wms')
  // 예제 ERP 는 실행기와 같은 키로 뜬다 — 예제 시스템도 계속 동작
  assert.strictEqual(started.erp.ERP_API_KEY, 'my-erp-key')
  assert.strictEqual(started.wms.WMS_BASIC, 'kinetic:sample-wms')
  assert.ok(!('PLAN_SVC_API_KEY' in started.erp), '예제 서비스에는 예제 비밀만')
  // 로그에는 이름만, 값은 남기지 않는다
  const log = lines.join('\n')
  assert.match(log, /PLAN_SVC_API_KEY/)
  assert.match(log, /뺌: .*KINETIC_DB_URL/)
  assert.ok(!/plan-secret|my-erp-key/.test(log), '비밀 값은 로그에 없다')
})

test('start — studio.env 가 없어도 예전처럼 뜬다', async (t) => {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'kinetic-env-'))
  t.after(() => fs.rmSync(tmp, { recursive: true, force: true }))
  const started = {}
  t.mock.method(procs, 'start', (name, command, args, opts) => { started[name] = opts.env; return { pid: 1 } })
  t.mock.method(procs, 'waitFor', async () => {})
  const rt = { root: path.join(tmp, 'runtime'), resources: path.join(tmp, 'resources'), studioPython: path.join(tmp, 'py') }
  await kinetic.start(rt, { userData: tmp, userEnv: path.join(tmp, 'studio.env') }, { pg: 1, web: 2, bolt: 3, kinetic: 4 }, SEC,
    { superuser: 'og', graph: 'ontology', sample: false })
  assert.deepStrictEqual(Object.keys(started), ['kinetic'])
  assert.strictEqual(started.kinetic.ERP_API_KEY, 'sample-erp')
})

test('start — 서버 모드(userEnv: false)는 studio.env 를 실행기에 넘기지 않는다', async (t) => {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'kinetic-env-'))
  t.after(() => fs.rmSync(tmp, { recursive: true, force: true }))
  fs.writeFileSync(path.join(tmp, 'studio.env'), 'OPENAI_API_KEY=app-secret\nPLAN_SVC_API_KEY=plan-secret\nERP_API_KEY=my-erp-key\n')
  const started = {}
  t.mock.method(procs, 'start', (name, command, args, opts) => { started[name] = opts.env; return { pid: 1 } })
  t.mock.method(procs, 'waitFor', async () => {})
  const lines = []
  const rt = { root: path.join(tmp, 'runtime'), resources: path.join(tmp, 'resources'), studioPython: path.join(tmp, 'py') }
  await kinetic.start(rt, { userData: tmp, userEnv: path.join(tmp, 'studio.env') }, { pg: 1, web: 2, bolt: 3, kinetic: 4, erp: 5, wms: 6, crm: 7 }, SEC,
    { superuser: 'og', graph: 'ontology', sample: true, log: (l) => lines.push(l), userEnv: false })
  const k = started.kinetic
  assert.notStrictEqual(k.OPENAI_API_KEY, 'app-secret')
  assert.notStrictEqual(k.PLAN_SVC_API_KEY, 'plan-secret')
  assert.strictEqual(k.ERP_API_KEY, 'sample-erp', '예제 비밀은 설치별 값 그대로')
  assert.strictEqual(started.erp.ERP_API_KEY, 'sample-erp')
  assert.match(lines.join('\n'), /서버 모드/)
})
