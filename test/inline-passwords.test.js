'use strict'
// Datasource passwords by reference only (round 6): PostgreSQL starts with ontological.fabric_inline_passwords =
// refuse (patches/ontological/0014) wherever the credentials keeper can encrypt — every path that makes a
// datasource in this app sends a reference (the datasource tab through the fabric bridge, the sample seed, the
// move of an older inline datasource) — and the engine then refuses an inline password from anywhere else.
//   node --test test/inline-passwords.test.js
// The settings and the bridge need nothing. The last test starts a throwaway PostgreSQL with this app's own
// argv (postgres.serverArgs) and a Bolt gateway: runtime/pg/bin and runtime/bin/ontological-bolt, or
// OG_TEST_PG_BIN / OG_TEST_BOLT. It is skipped, with the reason, when they are missing or predate 0014.
const test = require('node:test')
const assert = require('node:assert/strict')
const { EventEmitter } = require('events')
const { spawn, execFileSync } = require('child_process')
const crypto = require('crypto')
const fs = require('fs')
const net = require('net')
const os = require('os')
const path = require('path')
const neo4j = require('neo4j-driver')
const pg = require('../src/main/postgres')
const { render } = require('../src/main/credentials')
const { createBridge } = require('../src/main/fabric-bridge')

const ROOT = path.join(__dirname, '..')
const PG_BIN = process.env.OG_TEST_PG_BIN || path.join(ROOT, 'runtime', 'pg', 'bin')
const BOLT = process.env.OG_TEST_BOLT || path.join(ROOT, 'runtime', 'bin', 'ontological-bolt')
const HAVE_RUNTIME = fs.existsSync(path.join(PG_BIN, 'initdb')) && fs.existsSync(BOLT)
const keeperThat = (encrypts) => ({
  encrypted: () => encrypts, vault: { configured: false },
  status: () => ({ encrypted: encrypts }), prepare: async () => 'keychain:ds/x',
})

test('refuse where the keeper can encrypt, allow only where it cannot', () => {
  assert.equal(pg.inlinePasswordsFor(keeperThat(true)), 'refuse')
  assert.equal(pg.inlinePasswordsFor(keeperThat(false)), 'allow')
  assert.equal(pg.inlinePasswordsFor(null), 'allow')
})

test('the setting goes on the server command line with the credentials folder', () => {
  const args = pg.serverArgs('/d', 27432, { credDir: '/run/creds', inlinePasswords: 'refuse' })
  assert.deepEqual(args, ['-D', '/d', '-p', '27432', '-c', 'unix_socket_directories=', '-c', 'listen_addresses=127.0.0.1',
    '-c', 'ontological.fabric_credentials_dir=/run/creds', '-c', 'ontological.fabric_inline_passwords=refuse'])
  assert.ok(pg.serverArgs('/d', 1).includes('ontological.fabric_inline_passwords=allow'))
  assert.throws(() => pg.serverSettings({ inlinePasswords: 'off' }), /allow \| refuse/)
})

test('the app starts PostgreSQL with what the keeper allows', () => {
  // the services boot in runtime.js (shared with server mode since 0.1.4); the desktop app hands it safeStorage
  const src = fs.readFileSync(path.join(ROOT, 'src', 'main', 'runtime.js'), 'utf8')
  assert.match(src, /s\.inlinePasswords = pg\.inlinePasswordsFor\(keeper, \{ inlineEngines \}\)/)
  assert.match(src, /pg\.start\(rt, dirs\.dataDir, ports\.pg, keeper\.dir, \{ inlinePasswords: s\.inlinePasswords \}\)/)
  assert.match(fs.readFileSync(path.join(ROOT, 'src', 'main', 'index.js'), 'utf8'), /safeStorage,\n/)
})

function call(bridge, method, where, body) {
  return new Promise((resolve) => {
    const req = new EventEmitter()
    req.method = method
    req.headers = { host: '127.0.0.1:39999', 'content-type': 'application/json' }
    const res = { code: 0, on() {}, writeHead(code) { this.code = code }, end(text) { resolve({ status: this.code, body: JSON.parse(text) }) } }
    bridge(req, res, where).catch((e) => resolve({ status: 0, body: { error: e.message } }))
    process.nextTick(() => { req.emit('data', body ? JSON.stringify(body) : ''); req.emit('end') })
  })
}
const noEngine = () => { throw new Error('no engine in this test') }
const NEW_DS = { name: 'src2', engine: 'postgres', host: '127.0.0.1', port: 5432, database: 'd', schema: 's', user: 'u', password: 'pw-not-inline' }

test('the datasource tab sends a reference, never the password', async () => {
  const b = createBridge(noEngine, 'ontology', { keeper: keeperThat(true), inlinePasswords: 'refuse' })
  const r = await call(b, 'POST', '/fabric/datasources', { ...NEW_DS, dry: true })
  assert.equal(r.status, 200, JSON.stringify(r.body))
  assert.match(r.body.statement, /credentials: 'keychain:ds\/src2'/)
  assert.ok(!r.body.statement.includes('pw-not-inline') && !/password:/.test(r.body.statement))
})

test('a keeper that cannot encrypt under refuse is a 403 with the reason, not an inline password', async () => {
  const b = createBridge(noEngine, 'ontology', { keeper: keeperThat(false), inlinePasswords: 'refuse' })
  const r = await call(b, 'POST', '/fabric/datasources', { ...NEW_DS, dry: true })
  assert.equal(r.status, 403)
  assert.match(r.body.error, /참조로만/)
  // where the run allows it (no keychain on this PC) the password goes inline, as before
  const old = createBridge(noEngine, 'ontology', { keeper: keeperThat(false), inlinePasswords: 'allow' })
  const r2 = await call(old, 'POST', '/fabric/datasources', { ...NEW_DS, dry: true })
  assert.equal(r2.status, 200)
  assert.match(r2.body.statement, /password: '••••'/)
})

function freePort() {
  return new Promise((resolve, reject) => {
    const s = net.createServer()
    s.once('error', reject)
    s.listen(0, '127.0.0.1', () => { const { port } = s.address(); s.close(() => resolve(port)) })
  })
}
const waitPort = async (port, ms = 20000) => {
  const end = Date.now() + ms
  for (;;) {
    const ok = await new Promise((r) => { const s = net.connect(port, '127.0.0.1', () => { s.end(); r(true) }); s.on('error', () => r(false)) })
    if (ok) return
    if (Date.now() > end) throw new Error(`nothing listens on ${port}`)
    await new Promise((r) => setTimeout(r, 100))
  }
}

test('started the app\'s way, the engine refuses an inline password and takes a reference', { skip: HAVE_RUNTIME ? false : `${PG_BIN}/initdb or ${BOLT} not built` }, async (t) => {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'og-inline-pw-'))
  const superPw = crypto.randomBytes(12).toString('hex')
  const sourcePw = crypto.randomBytes(12).toString('hex')
  const credDir = path.join(tmp, 'creds')
  fs.mkdirSync(credDir, { mode: 0o700 })
  const pwfile = path.join(tmp, 'pw')
  fs.writeFileSync(pwfile, superPw, { mode: 0o600 })
  execFileSync(path.join(PG_BIN, 'initdb'), ['-D', path.join(tmp, 'data'), '-U', 'og', '--auth=scram-sha-256', `--pwfile=${pwfile}`, '-E', 'UTF8', '--locale=C', '--no-instructions'], { stdio: 'ignore' })
  fs.rmSync(pwfile)
  const port = await freePort()
  const boltPort = await freePort()
  const logFile = path.join(tmp, 'postgres.log')
  const out = fs.openSync(logFile, 'a')
  const server = spawn(path.join(PG_BIN, 'postgres'), pg.serverArgs(path.join(tmp, 'data'), port, { credDir, inlinePasswords: 'refuse' }), { stdio: ['ignore', out, out] })
  fs.closeSync(out)
  const su = (database, sql) => execFileSync(path.join(PG_BIN, 'psql'), ['-h', '127.0.0.1', '-p', String(port), '-U', 'og', '-d', database, '-XAtq', '-v', 'ON_ERROR_STOP=1', '-c', sql],
    { env: { ...process.env, PGPASSWORD: superPw }, encoding: 'utf8', stdio: ['ignore', 'pipe', 'pipe'] }).trim()
  let gateway = null
  let driver = null
  t.after(async () => {
    if (driver) await driver.close().catch(() => {})
    if (gateway) { gateway.kill('SIGTERM'); await new Promise((r) => { gateway.once('exit', r); setTimeout(r, 5000).unref() }) }
    server.kill('SIGINT')
    await new Promise((r) => { server.once('exit', r); setTimeout(r, 10000).unref() })
    fs.rmSync(tmp, { recursive: true, force: true })
  })
  for (let i = 0; ; i++) {
    try { su('postgres', 'SELECT 1'); break } catch (e) { if (i > 100) throw e; await new Promise((r) => setTimeout(r, 100)) }
  }
  su('postgres', 'CREATE DATABASE src')
  su('postgres', 'CREATE DATABASE fabric')
  su('src', `CREATE SCHEMA shop; CREATE TABLE shop.crate (crate_id int PRIMARY KEY, label text);
    INSERT INTO shop.crate VALUES (1, 'north'), (2, 'south');
    CREATE ROLE src_ro LOGIN PASSWORD '${sourcePw}'; GRANT USAGE ON SCHEMA shop TO src_ro; GRANT SELECT ON ALL TABLES IN SCHEMA shop TO src_ro;`)
  su('fabric', 'CREATE EXTENSION ontological CASCADE')
  su('fabric', "SELECT og_create_graph('ontology')")
  assert.equal(su('fabric', 'SHOW ontological.fabric_inline_passwords'), 'refuse')
  gateway = spawn(BOLT, [], {
    stdio: 'ignore',
    env: { ...process.env, OG_BOLT_LISTEN: `127.0.0.1:${boltPort}`, OG_BOLT_PGHOST: '127.0.0.1', OG_BOLT_PGPORT: String(port), OG_BOLT_PGDATABASE: 'fabric', OG_BOLT_GRAPH: 'ontology' },
  })
  await waitPort(boltPort)
  driver = neo4j.driver(`bolt://127.0.0.1:${boltPort}`, neo4j.auth.basic('og', superPw), { maxConnectionPoolSize: 2 })
  const run = async (q, params = {}) => {
    const s = driver.session()
    try { return (await s.run(q, params)).records.map((r) => r.toObject()) } finally { await s.close() }
  }
  const head = (name) => `CREATE DATASOURCE ${name} WITH ENGINE = 'postgres', PARAMETERS = {host: '127.0.0.1', port: $port, database: 'src', schema: 'shop', user: 'src_ro', `

  // inline: refused before anything is made
  let refused = null
  try { await run(head('inl') + 'password: $pw}', { port: neo4j.int(port), pw: sourcePw }) } catch (e) { refused = e }
  if (!refused && su('fabric', "SELECT vartype FROM pg_settings WHERE name = 'ontological.fabric_inline_passwords'") !== 'enum') {
    t.skip(`the engine in ${PG_BIN} predates ontological.fabric_inline_passwords (patches/ontological/0014) — rebuild runtime/ or set OG_TEST_PG_BIN`)
    return
  }
  assert.ok(refused, 'an inline password was stored')
  assert.equal(refused.code, 'Neo.ClientError.Security.Forbidden', refused.message)
  assert.match(refused.message, /refused here \(ontological\.fabric_inline_passwords = refuse\)/)
  assert.ok(!refused.message.includes(sourcePw))
  // the SQLSTATE behind the Bolt code: 42501 (insufficient_privilege), also for a SQL caller (a placeholder password)
  assert.equal(su('fabric', `DO $$ BEGIN
      PERFORM og_fabric('CREATE DATASOURCE inl2 WITH ENGINE = ''postgres'', PARAMETERS = {host: ''127.0.0.1'', port: ${port}, database: ''src'', user: ''src_ro'', password: ''placeholder''}');
      RAISE EXCEPTION 'not refused';
    EXCEPTION WHEN insufficient_privilege THEN RAISE NOTICE 'refused';
    END $$; SELECT 'refused 42501'`), 'refused 42501')
  assert.deepEqual((await run('SHOW DATASOURCES')).map((d) => d.name), [])
  assert.equal(su('fabric', "SELECT count(*) FROM pg_foreign_server WHERE srvname LIKE 'og_ds_%'"), '0')

  // a reference: the keeper's file in the credentials folder, the statement names it
  fs.writeFileSync(path.join(credDir, 'og_ds_ref.pgpass'), render('postgres', { user: 'src_ro' }, sourcePw), { mode: 0o600 })
  await run(head('ref') + "credentials: 'keychain:ds/ref'}", { port: neo4j.int(port) })
  await run('CREATE VIRTUAL NODE Crate FROM ref.crate KEY crate_id')
  assert.equal(neo4j.integer.toNumber((await run('MATCH (c:Crate) RETURN count(c) AS n'))[0].n), 2)
  assert.equal(su('fabric', "SELECT count(*) FROM pg_user_mapping WHERE array_to_string(umoptions, ',') LIKE '%password=%'"), '0')

  // changing the credentials inline is refused too, and the datasource keeps working
  refused = null
  try { await run("ALTER DATASOURCE ref SET CREDENTIALS = {user: 'src_ro', password: $pw}", { pw: sourcePw }) } catch (e) { refused = e }
  assert.equal(refused && refused.code, 'Neo.ClientError.Security.Forbidden')
  await run("ALTER DATASOURCE ref SET CREDENTIALS = {user: 'src_ro', credentials: 'keychain:ds/ref'}")
  assert.equal(neo4j.integer.toNumber((await run('MATCH (c:Crate) RETURN count(c) AS n'))[0].n), 2)

  // the refused password reached neither the catalog nor the server log
  assert.ok(!fs.readFileSync(logFile, 'utf8').includes(sourcePw))
})
