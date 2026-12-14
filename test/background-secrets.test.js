'use strict'
// A project the desktop app runs in the background (MCP asked for a project that is not open) runs in a
// worker process without the keychain. Its kept secrets — the app's own (the PostgreSQL superuser) and its
// datasources' keychain references — are decrypted by the app's main process and handed over the fork
// channel (src/server/worker.js `secrets`, src/main/mcp-gateway.js `secretFor`, src/main/index.js).
// The app-level check (a project that is not open, read through MCP) is scripts/e2e-background-project.js.
//   node --test test/background-secrets.test.js
const test = require('node:test')
const assert = require('node:assert/strict')
const fs = require('fs')
const os = require('os')
const path = require('path')
const crypto = require('crypto')
const { createKeeper } = require('../src/main/credentials')
const pg = require('../src/main/postgres')
const { createWorkers } = require('../src/main/mcp-gateway')

const KEY = crypto.randomBytes(32)
const safeStorage = {
  isEncryptionAvailable: () => true,
  encryptString(s) {
    const iv = crypto.randomBytes(12)
    const c = crypto.createCipheriv('aes-256-gcm', KEY, iv)
    const body = Buffer.concat([c.update(s, 'utf8'), c.final()])
    return Buffer.concat([iv, c.getAuthTag(), body])
  },
  decryptString(b) {
    const d = crypto.createDecipheriv('aes-256-gcm', KEY, b.subarray(0, 12))
    d.setAuthTag(b.subarray(12, 28))
    return Buffer.concat([d.update(b.subarray(28)), d.final()]).toString('utf8')
  },
}
const tmp = () => fs.mkdtempSync(path.join(os.tmpdir(), 'og-bgsec-'))

test('a keeper without the keychain reads through the remote, keeps nothing on disk and stores nothing', async () => {
  const dir = tmp()
  // what the app made while the project was open: its own secrets and a datasource's password, encrypted
  const app = createKeeper({ userData: dir, safeStorage })
  app.putApp({ pgPassword: 'pg-secret-1', fabricPassword: 'f' })
  await app.prepare('erp', 'postgres', { user: 'erp_ro' }, 'source-pw-1')
  app.clear()
  const asked = []
  const worker = createKeeper({ userData: dir, remote: { get: async (name) => { asked.push(name); return app.resolve(`keychain:${name}`) } } })
  assert.equal(worker.encrypted(), false)
  assert.equal(worker.canRead(), true)
  await worker.ready()
  assert.deepEqual(pg.secrets(dir, worker), { pgPassword: 'pg-secret-1', fabricPassword: 'f' })
  assert.equal(fs.existsSync(path.join(dir, 'secrets.json')), false, 'no secrets.json written in clear')
  assert.equal(pg.inlinePasswordsFor(worker), 'refuse')
  // the connector's file, from the reference SHOW CREDENTIALS reports
  const r = await worker.materialize([{ name: 'erp', engine: 'postgres', credentials: 'keychain:ds/erp', user: 'erp_ro' }])
  assert.deepEqual(r.written, ['erp'])
  assert.equal(fs.readFileSync(worker.fileFor('erp', 'postgres'), 'utf8'), '*:*:*:erp_ro:source-pw-1\n')
  assert.deepEqual(asked, ['app/secrets', 'ds/erp'])
  // only reads: a new password is not stored by a worker; the kept one can be registered again (the sample after a port change)
  await assert.rejects(() => worker.prepare('crm', 'postgres', { user: 'u' }, 'x'), /보관할 수 없습니다/)
  await assert.rejects(() => worker.prepare('erp', 'postgres', { user: 'erp_ro' }, 'another-pw'), /보관할 수 없습니다/)
  assert.equal(await worker.prepare('erp', 'postgres', { user: 'erp_ro' }, 'source-pw-1'), 'keychain:ds/erp')
  // a name the store does not keep is not asked for
  await assert.rejects(() => worker.resolve('keychain:ds/none'), /없습니다/)
  assert.deepEqual(asked, ['app/secrets', 'ds/erp'])
  worker.clear()
  // the store still holds only ciphertext
  const store = fs.readFileSync(path.join(dir, 'credentials.json'), 'utf8')
  assert.ok(!store.includes('source-pw-1') && !store.includes('pg-secret-1'))
})

test('without a remote (server mode) a worker keeps working as before: secrets.json in its folder', () => {
  const dir = tmp()
  const k = createKeeper({ userData: dir })
  assert.equal(k.canRead(), false)
  const s = pg.secrets(dir, k)
  assert.ok(s.pgPassword)
  assert.deepEqual(pg.secrets(dir, k), s)
  assert.equal(pg.inlinePasswordsFor(k), 'allow')
})

test('the gateway answers a worker for its own project only, on that worker\'s channel', async () => {
  const dir = tmp()
  const script = path.join(dir, 'fake-worker.js')
  // asks for two secrets, one naming another project in the message (ignored: the parent uses its own record)
  fs.writeFileSync(script, `
const fs = require('fs'), path = require('path')
const [userData, id] = process.argv.slice(2)
const got = []
process.on('message', (m) => {
  if (m.type !== 'secret-reply') return
  got.push(m)
  if (got.length === 2) { fs.writeFileSync(path.join(userData, 'got-' + id + '.json'), JSON.stringify(got)); process.send({ type: 'ready', ports: {} }) }
})
process.send({ type: 'secret', id: 1, name: 'ds/erp', project: 'other' })
process.send({ type: 'secret', id: 2, name: '../../etc' })
setInterval(() => {}, 1000)
`)
  const calls = []
  const projects = { get: (id) => ({ id, name: id }), dirOf: (id) => path.join(dir, id) }
  const pool = createWorkers({
    userData: dir, projects, log: () => {}, script, idleMs: 60000,
    secretFor: async (id, name) => {
      calls.push([id, name])
      if (!/^(app\/secrets|ds\/[a-z_][a-z0-9_]*)$/.test(name)) throw new Error('보관된 암호의 이름이 아닙니다')
      return `value-of-${id}-${name}`
    },
  })
  try {
    pool.start('p-one')
    const file = path.join(dir, 'got-p-one.json')
    for (let i = 0; i < 100 && !fs.existsSync(file); i++) await new Promise((r) => setTimeout(r, 50))
    const got = JSON.parse(fs.readFileSync(file, 'utf8'))
    assert.deepEqual(calls, [['p-one', 'ds/erp'], ['p-one', '../../etc']])
    assert.equal(got.find((m) => m.id === 1).value, 'value-of-p-one-ds/erp')
    assert.match(got.find((m) => m.id === 2).error, /이름이 아닙니다/)
    assert.equal(got.find((m) => m.id === 2).value, undefined)
  } finally { await pool.stopAll() }
})

test('a gateway without secretFor tells the worker no', async () => {
  const dir = tmp()
  const script = path.join(dir, 'w.js')
  fs.writeFileSync(script, `
const fs = require('fs'), path = require('path')
const [userData, id] = process.argv.slice(2)
process.on('message', (m) => { if (m.type === 'secret-reply') { fs.writeFileSync(path.join(userData, 'r.json'), JSON.stringify(m)); process.send({ type: 'ready', ports: {} }) } })
process.send({ type: 'secret', id: 7, name: 'app/secrets' })
setInterval(() => {}, 1000)
`)
  const pool = createWorkers({ userData: dir, projects: { get: (id) => ({ id, name: id }), dirOf: (id) => dir }, log: () => {}, script, idleMs: 60000 })
  try {
    pool.start('p')
    const file = path.join(dir, 'r.json')
    for (let i = 0; i < 100 && !fs.existsSync(file); i++) await new Promise((r) => setTimeout(r, 50))
    const m = JSON.parse(fs.readFileSync(file, 'utf8'))
    assert.equal(m.id, 7)
    assert.equal(m.value, undefined)
    assert.match(m.error, /풀어 주지 않습니다/)
  } finally { await pool.stopAll() }
})
