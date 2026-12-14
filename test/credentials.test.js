'use strict'
// Credentials keeper (src/main/credentials.js). Plain Node: safeStorage is a stand-in that
// encrypts with AES (the real one is the OS keychain — scripts/e2e.js covers it in the app).
// Vault: set OG_TEST_VAULT_ADDR (+ OG_TEST_VAULT_ROLE_ID / OG_TEST_VAULT_SECRET_ID, written by
// scripts/test-vault.sh against an OpenBao dev server) to run the Vault cases; skipped otherwise.
//   node --test test/credentials.test.js
const test = require('node:test')
const assert = require('node:assert/strict')
const fs = require('fs')
const os = require('os')
const path = require('path')
const crypto = require('crypto')
const { createKeeper, render, sanitize } = require('../src/main/credentials')

const KEY = crypto.randomBytes(32)
const fakeSafeStorage = (available = true) => ({
  isEncryptionAvailable: () => available,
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
})
const tmp = () => fs.mkdtempSync(path.join(os.tmpdir(), 'og-cred-'))
const mode = (f) => fs.statSync(f).mode & 0o777

test('render: passfile escapes : and \\, option file quotes, bare password otherwise', () => {
  assert.equal(render('postgres', { user: 'ro:x' }, 'p:w\\d'), '*:*:*:ro\\:x:p\\:w\\\\d\n')
  const cnf = render('mysql', { host: 'db', port: 3306, user: 'ro', database: 'erp' }, 'a"b\\c')
  assert.match(cnf, /^\[client\]\nhost="db"\nport=3306\nuser="ro"\npassword="a\\"b\\\\c"\ndatabase="erp"\ndefault-character-set=utf8mb4\n$/)
  assert.equal(render('sqlserver', { user: 'sa' }, 'Pw1!'), 'Pw1!\n')
  assert.equal(render('oracle', { user: 'scott' }, 'tiger'), 'tiger\n')
  assert.throws(() => render('postgres', { user: 'u' }, 'two\nlines'), /줄바꿈/)
})

test('render by file kind: a bare password file may hold a key over several lines (og_connectors)', () => {
  // the engine names the file (SHOW CREDENTIALS `file`); its extension says what the connector reads
  assert.equal(render('pw', { user: 'ro' }, 'tiger'), 'tiger\n')
  assert.equal(render('pw', {}, '-----BEGIN PRIVATE KEY-----\nabc\n-----END PRIVATE KEY-----'), '-----BEGIN PRIVATE KEY-----\nabc\n-----END PRIVATE KEY-----\n')
  assert.throws(() => render('cnf', { host: 'h', user: 'u' }, 'a\nb'), /줄바꿈/)
  assert.throws(() => render('mysql', { host: 'h', user: 'u' }, 'a\nb'), /줄바꿈/)
})

test('PostgreSQL takes inline passwords where a connector cannot read a file (Oracle on Windows)', () => {
  const pg = require('../src/main/postgres')
  const k = { encrypted: () => true }
  assert.equal(pg.inlinePasswordsFor(k), 'refuse')
  assert.equal(pg.inlinePasswordsFor(k, { inlineEngines: ['oracle'] }), 'allow')
  assert.equal(pg.inlinePasswordsFor({ encrypted: () => false }), 'allow')
})

test('sanitize follows the engine (og_ds_ + ASCII alnum lowercased, else _)', () => {
  assert.equal(sanitize('ERP-2'), 'erp_2')
  assert.equal(sanitize('wms'), 'wms')
})

test('prepare keeps the password encrypted and writes the connector file 0600', async () => {
  const dir = tmp()
  const k = createKeeper({ userData: dir, safeStorage: fakeSafeStorage() })
  const ref = await k.prepare('erp', 'postgres', { user: 'fabric_ro' }, 's3cret:1')
  assert.equal(ref, 'keychain:ds/erp')
  const store = fs.readFileSync(path.join(dir, 'credentials.json'), 'utf8')
  assert.ok(!store.includes('s3cret'), 'the store holds ciphertext only')
  const f = path.join(dir, 'run', 'creds', 'og_ds_erp.pgpass')
  assert.equal(fs.readFileSync(f, 'utf8'), '*:*:*:fabric_ro:s3cret\\:1\n')
  if (process.platform !== 'win32') {
    assert.equal(mode(f), 0o600)
    assert.equal(mode(path.dirname(f)), 0o700)
    assert.equal(mode(path.join(dir, 'credentials.json')), 0o600)
  }
  assert.equal(await k.resolve(ref), 's3cret:1')
})

test('materialize writes what SHOW CREDENTIALS asks for and fails closed', async () => {
  const dir = tmp()
  const k = createKeeper({ userData: dir, safeStorage: fakeSafeStorage() })
  await k.prepare('erp', 'postgres', { user: 'ro' }, 'pw-erp')
  await k.prepare('crm', 'mysql', { user: 'ro', host: 'h', port: 3306 }, 'pw-crm')
  k.clear()
  const bad = path.join(k.dir, 'og_ds_gone.pw')
  fs.mkdirSync(k.dir, { recursive: true }); fs.writeFileSync(bad, 'stale\n')
  const rows = [
    { name: 'erp', engine: 'postgres', credentials: 'keychain:ds/erp', user: 'ro', file: path.join(k.dir, 'og_ds_erp.pgpass') },
    { name: 'crm', engine: 'mysql', credentials: 'keychain:ds/crm', user: 'ro', host: 'h', port: '3306', database: 'crm', file: path.join(k.dir, 'og_ds_crm.cnf') },
    { name: 'gone', engine: 'sqlserver', credentials: 'keychain:ds/gone', user: 'sa', file: bad },
    { name: 'old', engine: 'postgres', credentials: 'inline', user: 'u' },
    { name: 'odd', engine: 'postgres', credentials: 'ldap:x', user: 'u' },
  ]
  const r = await k.materialize(rows)
  assert.deepEqual(r.written, ['erp', 'crm'])
  assert.deepEqual(r.inline, ['old'])
  assert.deepEqual(r.failed.map((f) => f.name), ['gone', 'odd'])
  assert.ok(!fs.existsSync(bad), 'a secret that cannot be read leaves no stale file')
  assert.match(fs.readFileSync(rows[1].file, 'utf8'), /password="pw-crm"\ndatabase="crm"/)
  assert.deepEqual(k.status().last.written, ['erp', 'crm'])
})

test('forget removes the keychain item and the file; clear removes the run folder', async () => {
  const dir = tmp()
  const k = createKeeper({ userData: dir, safeStorage: fakeSafeStorage() })
  const ref = await k.prepare('wms', 'postgres', { user: 'ro' }, 'pw')
  k.forget('wms', 'postgres', ref)
  assert.ok(!fs.existsSync(k.fileFor('wms', 'postgres')))
  await assert.rejects(k.resolve(ref), /키체인에 'ds\/wms' 이 없습니다/)
  await k.prepare('wms', 'postgres', { user: 'ro' }, 'pw')
  k.clear()
  assert.ok(!fs.existsSync(k.dir))
})

test('no encryption on this machine: keychain refs are refused, not stored in clear', async () => {
  const dir = tmp()
  const k = createKeeper({ userData: dir, safeStorage: fakeSafeStorage(false) })
  assert.equal(k.encrypted(), false)
  await assert.rejects(k.prepare('erp', 'postgres', { user: 'u' }, 'pw'), /안전하게 보관할 수 없습니다/)
  assert.ok(!fs.existsSync(path.join(dir, 'credentials.json')))
})

test("the app's own secrets: secrets.json in clear is moved into the keeper and deleted", () => {
  const pg = require('../src/main/postgres')
  const dir = tmp()
  fs.writeFileSync(path.join(dir, 'secrets.json'), JSON.stringify({ pgPassword: 'old-pg', fabricPassword: 'old-fab' }), { mode: 0o600 })
  const k = createKeeper({ userData: dir, safeStorage: fakeSafeStorage() })
  const sec = pg.secrets(dir, k)
  assert.equal(sec.pgPassword, 'old-pg')
  assert.ok(!fs.existsSync(path.join(dir, 'secrets.json')))
  assert.ok(!fs.readFileSync(path.join(dir, 'credentials.json'), 'utf8').includes('old-pg'))
  sec.kineticKey = 'k'
  pg.saveSecrets(dir, sec, k)
  assert.equal(pg.secrets(dir, k).kineticKey, 'k')
  // without encryption it stays a file (and a new one is made when there is none)
  const dir2 = tmp()
  const s2 = pg.secrets(dir2, createKeeper({ userData: dir2, safeStorage: fakeSafeStorage(false) }))
  assert.ok(s2.pgPassword && fs.existsSync(path.join(dir2, 'secrets.json')))
})

const V = process.env.OG_TEST_VAULT_ADDR
test('vault: AppRole login, KV v2 read, a missing field or path is an error', { skip: !V && 'OG_TEST_VAULT_ADDR not set' }, async () => {
  const env = { VAULT_ADDR: V, VAULT_ROLE_ID: process.env.OG_TEST_VAULT_ROLE_ID, VAULT_SECRET_ID: process.env.OG_TEST_VAULT_SECRET_ID }
  const dir = tmp()
  const k = createKeeper({ userData: dir, safeStorage: null, env })
  assert.equal(k.vault.configured, true)
  assert.equal(await k.resolve('vault:secret/ontological/erp#password'), 'from-vault:pw')
  assert.equal(await k.resolve('vault:secret/ontological/erp#user'), 'fabric_ro')
  await assert.rejects(k.resolve('vault:secret/ontological/erp#nope'), /'nope' 가 없습니다/)
  await assert.rejects(k.resolve('vault:secret/ontological/missing#password'), /HTTP 404/)
  const ref = await k.prepare('erpv', 'postgres', { user: 'fabric_ro' }, 'vault:secret/ontological/erp#password')
  assert.equal(ref, 'vault:secret/ontological/erp#password')
  assert.equal(fs.readFileSync(k.fileFor('erpv', 'postgres'), 'utf8'), '*:*:*:fabric_ro:from-vault\\:pw\n')
  assert.ok(!fs.existsSync(path.join(dir, 'credentials.json')), 'a Vault secret is never copied into the store')
  const bad = createKeeper({ userData: tmp(), env: { ...env, VAULT_SECRET_ID: 'wrong' } })
  await assert.rejects(bad.resolve('vault:secret/ontological/erp#password'), /Vault 로그인 실패/)
})
