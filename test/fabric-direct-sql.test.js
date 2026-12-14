'use strict'
// text2sql direct-sql through the bridge (src/main/fabric-bridge.js → src/main/source-sql.js → Bolt →
// the engine's QUERY FABRIC statement). A throwaway PostgreSQL with the Ontological extension and a Bolt
// gateway stand in for the app's: a "source" database, and in the fabric database the datasources
// erp and wms made with CREATE DATASOURCE over Bolt, the way the datasource tab makes them.
//   node --test test/fabric-direct-sql.test.js
// The statement checks and the error mapping at the top need nothing. The rest needs PostgreSQL with an
// engine that knows QUERY FABRIC (patches/ontological/0017) and its Bolt gateway: runtime/pg/bin and
// runtime/bin/ontological-bolt, or OG_TEST_PG_BIN / OG_TEST_BOLT (an engine stage). It is skipped, with
// the reason, when they are missing or the engine predates the statement.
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
const { createBridge } = require('../src/main/fabric-bridge')
const sourceSqlModule = require('../src/main/source-sql')
const { createSourceSql, checkStatement, engineError } = sourceSqlModule

const ROOT = path.join(__dirname, '..')
const PG_BIN = process.env.OG_TEST_PG_BIN || path.join(ROOT, 'runtime', 'pg', 'bin')
const BOLT = process.env.OG_TEST_BOLT || path.join(ROOT, 'runtime', 'bin', 'ontological-bolt')
const HAVE_RUNTIME = fs.existsSync(path.join(PG_BIN, 'initdb')) && fs.existsSync(BOLT)
const READER = 'og_source_reader'

// ── the statement check (no database) ──
test('one SELECT or WITH statement passes; strings, quoted names and comments do not count', () => {
  for (const sql of [
    'SELECT 1', 'select 1;', '  WITH x AS (SELECT 1 AS a) SELECT a FROM x ;; ', '(SELECT 1) UNION (SELECT 2)',
    "SELECT 'delete; drop table x' AS note", 'SELECT "update" FROM t', "SELECT E'it\\'s; insert' AS s",
    'SELECT $$ ; delete $$ AS s', 'SELECT $tag$ ) ( ; $tag$ AS s', 'SELECT 1 -- ; drop table t', 'SELECT /* insert /* nested */ ; */ 1',
    "SELECT replace(name, 'a', 'b') FROM t", 'SELECT a$b FROM t WHERE x = $1', "SELECT U&'d\\0061t' AS s",
  ]) assert.equal(typeof checkStatement(sql), 'string', sql)
  assert.equal(checkStatement('  SELECT 1 ;  '), 'SELECT 1')
})

test('anything else is refused with a reason', () => {
  const cases = [
    ['', /비어/], ['DELETE FROM t', /SELECT 또는 WITH/], ['UPDATE t SET a = 1', /SELECT 또는 WITH/],
    ['SELECT 1; DROP TABLE t', /한 문장/], ['WITH d AS (DELETE FROM t RETURNING *) SELECT * FROM d', /DELETE/],
    ['SELECT * INTO t2 FROM t', /INTO/], ['SELECT * FROM t FOR UPDATE', /UPDATE/], ['TABLE t', /SELECT 또는 WITH/],
    ['SELECT 1) AS q --', /괄호/], ['SELECT (1', /괄호/], ["SELECT 'open", /문자열/], ['SELECT /* open', /주석/],
    ['SELECT $x$ open', /\$/], ['VALUES (1)', /SELECT 또는 WITH/], ['SET ROLE og', /SELECT 또는 WITH/],
  ]
  for (const [sql, why] of cases) assert.throws(() => checkStatement(sql), (e) => e.status === 400 && why.test(e.message), sql)
  assert.throws(() => checkStatement(42), (e) => e.status === 400)
})

// Replaces "the role password reaches the server only as a SCRAM verifier": the app no longer has a role or a
// password of its own for this path — the engine runs the statement — and what it must get right instead is
// reading the engine's SQLSTATE back out of a Bolt failure.
test('the engine\'s SQLSTATE, carried in the Bolt message, decides the HTTP status; no PostgreSQL client here', () => {
  const cases = [
    [{ code: 'Neo.DatabaseError.Statement.ExecutionFailed', message: 'column "nope" does not exist [SQLSTATE 42703, position 8]' }, 400, '42703', 8, 'column "nope" does not exist'],
    [{ code: 'Neo.ClientError.Transaction.TransactionTimedOut', message: 'the query ran past its time limit (1 s, og.statement_timeout) and was cancelled, here and at the source. Narrow it … (canceling statement due to statement timeout [SQLSTATE 57014])' }, 408, '57014', undefined, 'canceling statement due to statement timeout'],
    [{ code: 'Neo.ClientError.Security.Forbidden', message: 'QUERY FABRIC reads datasource tables only — pg_catalog.pg_class is not one [SQLSTATE 42501]' }, 403, '42501'],
    [{ code: 'Neo.ClientError.Statement.ArgumentError', message: 'the result is larger than 1 MB (max_bytes) — select fewer columns or rows, or aggregate [SQLSTATE 54000]' }, 413, '54000'],
    [{ code: 'Neo.ClientError.Statement.ArgumentError', message: 'could not connect to server "og_ds_erp" [SQLSTATE 08001]' }, 502, '08001'],
    [{ code: 'Neo.ClientError.Statement.ArgumentError', message: 'error from MySQL [SQLSTATE HV00L]' }, 502, 'HV00L'],
    [{ code: 'Neo.ClientError.Statement.ArgumentError', message: 'password authentication failed [SQLSTATE 28P01]' }, 503, '28P01'],
    [{ code: 'Neo.ClientError.Statement.ArgumentError', message: 'read only — DELETE cannot be used here (SELECT only) [SQLSTATE 42601]' }, 400, '42601'],
    [{ code: 'ServiceUnavailable', message: 'Could not perform discovery. No routing servers available.' }, 503, null],
    [{ code: 'Neo.ClientError.Statement.SyntaxError', message: 'expected a clause keyword at offset 0, near: …QUERY FABRIC WITH {datasource: …' }, 503, null],
    [{ code: 'Neo.ClientError.Statement.SyntaxError', message: 'fabric statement: unterminated { … } block' }, 400, null],
  ]
  for (const [e, status, state, position, message] of cases) {
    const got = engineError(Object.assign(new Error(e.message), e))
    assert.equal(got.status, status, e.message)
    assert.equal(got.state, state, e.message)
    if (position !== undefined) assert.equal(got.position, position)
    if (message) assert.equal(got.message, message)
  }
  assert.throws(() => createSourceSql({}), /getDriver/)
  for (const gone of ['loadPg', 'scramVerifier', 'READER']) assert.equal(sourceSqlModule[gone], undefined, gone)
  assert.ok(!/require\(['"][^'"]*\bpg['"]\)/.test(fs.readFileSync(path.join(ROOT, 'src', 'main', 'source-sql.js'), 'utf8')))
})

// ── the route against a real engine ──
function freePort() {
  return new Promise((resolve, reject) => {
    const s = net.createServer()
    s.once('error', reject)
    s.listen(0, '127.0.0.1', () => { const { port } = s.address(); s.close(() => resolve(port)) })
  })
}

function call(bridge, body, { method = 'POST', headers = {}, raw = null, path: where = '/text2sql/direct-sql' } = {}) {
  return new Promise((resolve) => {
    const req = new EventEmitter()
    req.method = method
    req.headers = { host: '127.0.0.1:39999', 'content-type': 'application/json', ...headers }
    const res = {
      code: 0, writableEnded: false, on() {},
      writeHead(code) { this.code = code },
      end(text) { this.writableEnded = true; resolve({ status: this.code, body: JSON.parse(text) }) },
    }
    bridge(req, res, where).catch((e) => resolve({ status: 0, body: { error: e.message } }))
    process.nextTick(() => { req.emit('data', raw !== null ? raw : JSON.stringify(body)); req.emit('end') })
  })
}

// SHOW DATASOURCES for a bridge with no source SQL path at all
function fakeDriver(names) {
  return {
    session: () => ({
      run: async (q) => ({ records: q === 'SHOW DATASOURCES' ? names.map((name) => ({ toObject: () => ({ name, engine: 'postgres', tables: 1 }) })) : [] }),
      close: async () => {},
    }),
  }
}

// The app makes a token at each start and gives it to Studio's backend only (TEXT2SQL_BASE_URL =
// …/fabric-bridge/k/<token>). The SQL path answers under it and nowhere else — not at the bare path, not at
// /api/gateway/text2sql/ (the SPA's gateway shim maps there), not under a wrong token.
test('with a run token the SQL path answers only under /k/<token>/', async () => {
  const token = crypto.randomBytes(24).toString('base64url')
  const b = createBridge(() => fakeDriver([]), 'ontology', { directSqlToken: token })
  const under = (t) => ({ path: `/k/${t}/text2sql/direct-sql` })
  let r = await call(b, { sql: 'SELECT 1' })
  assert.equal(r.status, 404, 'the bare path')
  r = await call(b, { sql: 'SELECT 1' }, under(token.slice(0, -1) + (token.endsWith('A') ? 'B' : 'A')))
  assert.equal(r.status, 404, 'a wrong token')
  r = await call(b, { sql: 'SELECT 1' }, under(token + 'x'))
  assert.equal(r.status, 404, 'a longer token')
  r = await call(b, { sql: 'SELECT 1' }, under(''))
  assert.notEqual(r.status, 200, 'an empty token')
  r = await call(b, { sql: 'SELECT 1' }, under('%E0%A4%A'))
  assert.equal(r.status, 404, 'a token that does not decode')
  // the right token reaches the path (this bridge has no source SQL, so 503 — not 404)
  r = await call(b, { sql: 'SELECT 1' }, under(token))
  assert.equal(r.status, 503, JSON.stringify(r.body))
  // the other guards still hold under the token
  r = await call(b, { sql: 'SELECT 1' }, { ...under(token), headers: { origin: 'http://127.0.0.1:39999' } })
  assert.equal(r.status, 403)
  r = await call(b, { sql: 'SELECT 1' }, { ...under(token), headers: { 'sec-fetch-site': 'same-origin' } })
  assert.equal(r.status, 403)
  r = await call(b, { sql: 'SELECT 1' }, { ...under(token), headers: { host: 'attacker.example:39999' } })
  assert.equal(r.status, 403)
  // the catalog reads the backend makes through the same base still answer under it
  r = await call(b, null, { method: 'GET', path: `/k/${token}/api/datasources` })
  assert.equal(r.status, 200)
  assert.deepEqual(r.body, { datasources: [] })
  r = await call(b, null, { method: 'GET', path: '/k/nope/api/datasources' })
  assert.equal(r.status, 404)
})

test('the app gives the token to the backend in TEXT2SQL_BASE_URL only', () => {
  const services = require('../src/main/services')
  const tmp = os.tmpdir()
  const dirs = { userEnv: path.join(tmp, `og-no-studio-env-${process.pid}`), sandbox: tmp, logDir: tmp, userData: tmp }
  const ports = { web: 27900, bolt: 27687, portal: 27474, backend: 27800, mcp: 27810 }
  const agent = { backend: 'cliagents', agentId: 'claude-code' }
  services.setBridgeToken('t0ken')
  try {
    const env = services.studioEnv({ bin: tmp, studioApp: tmp, resources: tmp }, dirs, ports, { pgPassword: 'p' }, agent, null)
    assert.equal(env.TEXT2SQL_BASE_URL, 'http://127.0.0.1:27900/fabric-bridge/k/t0ken')
    assert.equal(env.DATAFABRIC_BASE_URL, 'http://127.0.0.1:27900/fabric-bridge')
  } finally { services.setBridgeToken('') }
})

const waitPort = async (port, ms = 20000) => {
  const end = Date.now() + ms
  for (;;) {
    const ok = await new Promise((r) => { const s = net.connect(port, '127.0.0.1', () => { s.end(); r(true) }); s.on('error', () => r(false)) })
    if (ok) return
    if (Date.now() > end) throw new Error(`nothing listens on ${port}`)
    await new Promise((r) => setTimeout(r, 100))
  }
}

test('direct-sql over foreign tables, answered by the engine', { skip: HAVE_RUNTIME ? false : `${PG_BIN}/initdb or ${BOLT} not built` }, async (t) => {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'og-direct-sql-'))
  const superPw = crypto.randomBytes(12).toString('hex')
  const sourcePw = crypto.randomBytes(12).toString('hex')
  const pwfile = path.join(tmp, 'pw')
  fs.writeFileSync(pwfile, superPw, { mode: 0o600 })
  execFileSync(path.join(PG_BIN, 'initdb'), ['-D', path.join(tmp, 'data'), '-U', 'og', '--auth=scram-sha-256', `--pwfile=${pwfile}`, '-E', 'UTF8', '--locale=C', '--no-instructions'], { stdio: 'ignore' })
  fs.rmSync(pwfile)
  const port = await freePort()
  const boltPort = await freePort()
  const server = spawn(path.join(PG_BIN, 'postgres'), ['-D', path.join(tmp, 'data'), '-p', String(port), '-c', 'listen_addresses=127.0.0.1', '-c', 'unix_socket_directories=', '-c', 'max_connections=40'], { stdio: 'ignore' })
  // psql as the superuser — for the fixture and for looking behind the engine's back, never for the path under test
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

  // the "source": its own database and an account, as an outside system would have — one that may also
  // write supplier, so that a FOR SHARE is refused by the fabric's read-only transaction, not by the source
  su('postgres', 'CREATE DATABASE src')
  su('postgres', 'CREATE DATABASE fabric')
  su('src', `
    CREATE SCHEMA erp; CREATE SCHEMA wms;
    CREATE TABLE erp.supplier (supplier_id int PRIMARY KEY, name text, rating numeric(4,2), since date, active boolean, big bigint);
    INSERT INTO erp.supplier VALUES (1, '대성케이블', 4.50, '2020-01-02', true, 9007199254740993), (2, 'Acme', 3.25, '2021-06-30', false, 7), (3, 'Nord', NULL, NULL, true, NULL);
    CREATE TABLE erp.big AS SELECT g AS id, 'item-' || g AS label FROM generate_series(1, 3000) g;
    CREATE TABLE wms.shipment (shipment_no text, ref_supplier int);
    INSERT INTO wms.shipment VALUES ('SHP-01', 1), ('SHP-02', 2);
    CREATE ROLE src_ro LOGIN PASSWORD '${sourcePw}';
    GRANT USAGE ON SCHEMA erp, wms TO src_ro; GRANT SELECT ON ALL TABLES IN SCHEMA erp, wms TO src_ro;
    GRANT UPDATE ON erp.supplier TO src_ro;`)
  su('fabric', 'CREATE EXTENSION ontological CASCADE')
  if (su('fabric', "SELECT coalesce(og_cypher_check('QUERY FABRIC SELECT 1')->>'fabric', 'false')") !== 'true') {
    t.skip(`the engine in ${PG_BIN} predates QUERY FABRIC (patches/ontological/0017) — rebuild runtime/ or set OG_TEST_PG_BIN`)
    return
  }
  su('fabric', "SELECT og_create_graph('ontology')")
  // something in the same database that is not a datasource
  su('fabric', "CREATE SCHEMA secret; CREATE TABLE secret.notes (t text); INSERT INTO secret.notes VALUES ('classified')")

  gateway = spawn(BOLT, [], {
    stdio: 'ignore',
    env: { ...process.env, OG_BOLT_LISTEN: `127.0.0.1:${boltPort}`, OG_BOLT_PGHOST: '127.0.0.1', OG_BOLT_PGPORT: String(port), OG_BOLT_PGDATABASE: 'fabric', OG_BOLT_GRAPH: 'ontology' },
  })
  await waitPort(boltPort)
  driver = neo4j.driver(`bolt://127.0.0.1:${boltPort}`, neo4j.auth.basic('og', superPw), { maxConnectionPoolSize: 8, disableLosslessIntegers: false })
  // the datasources, made the way the datasource tab makes them: one fabric statement each, over Bolt
  for (const ds of ['erp', 'wms']) {
    const s = driver.session()
    try {
      await s.run(`CREATE DATASOURCE ${ds} WITH ENGINE = 'postgres', PARAMETERS = {host: '127.0.0.1', port: $port, database: 'src', schema: '${ds}', user: 'src_ro', password: $pw}`,
        { port: neo4j.int(port), pw: sourcePw })
    } finally { await s.close() }
  }

  const sourceSql = createSourceSql({ getDriver: () => driver, timeoutSec: 5, maxRows: 1000 })
  const runToken = crypto.randomBytes(24).toString('base64url')
  const keyedBridge = createBridge(() => driver, 'ontology', { sourceSql, directSqlToken: runToken })
  // as the app runs it: every call below goes under this run's token
  const bridge = (req, res, where) => keyedBridge(req, res, `/k/${runToken}${where}`)
  const activeHere = () => Number(su('postgres', "SELECT count(*) FROM pg_stat_activity WHERE state = 'active' AND datname IN ('src', 'fabric')"))

  await t.test('a SELECT answers in neo4j-text2sql\'s shape, values typed', async () => {
    const r = await call(bridge, { sql: 'SELECT supplier_id, name, rating, since, active, big FROM supplier ORDER BY supplier_id', datasource: 'erp', max_sql_seconds: 60, format_with_ai: false })
    assert.equal(r.status, 200, JSON.stringify(r.body))
    assert.equal(r.body.status, 'success')
    assert.deepEqual(r.body.columns, ['supplier_id', 'name', 'rating', 'since', 'active', 'big'])
    assert.deepEqual(r.body.rows[0], [1, '대성케이블', 4.5, '2020-01-02', true, '9007199254740993'])
    assert.deepEqual(r.body.rows[2], [3, 'Nord', null, null, true, null])
    assert.equal(r.body.row_count, 3)
    assert.equal(r.body.truncated, false)
    assert.equal(typeof r.body.execution_time_ms, 'number')
  })

  await t.test('qualified names across datasources; unqualified ones find any datasource\'s table', async () => {
    let r = await call(bridge, { sql: 'SELECT s.name, w.shipment_no FROM erp.supplier s JOIN wms.shipment w ON w.ref_supplier = s.supplier_id ORDER BY 2', datasource: '' })
    assert.equal(r.status, 200, JSON.stringify(r.body))
    assert.deepEqual(r.body.rows, [['대성케이블', 'SHP-01'], ['Acme', 'SHP-02']])
    r = await call(bridge, { sql: 'SELECT count(*) AS n FROM shipment' })
    assert.equal(r.status, 200, JSON.stringify(r.body))
    assert.deepEqual(r.body.rows, [[2]])
    r = await call(bridge, { sql: 'SELECT count(*) AS n FROM shipment', datasource: 'erp' }) // not in erp
    assert.equal(r.status, 400)
    assert.match(r.body.error_message, /shipment/)
  })

  await t.test('write statements are refused before they run (400), and nothing changed', async () => {
    for (const sql of ['DELETE FROM erp.supplier', 'UPDATE erp.supplier SET name = 1', "INSERT INTO erp.supplier VALUES (9, 'x')",
      'WITH d AS (DELETE FROM erp.supplier RETURNING *) SELECT * FROM d', 'SELECT 1; DROP TABLE erp.supplier',
      'SELECT * INTO erp.copy FROM erp.supplier', 'CREATE TABLE erp.x (a int)', 'SELECT * FROM erp.supplier FOR UPDATE']) {
      const r = await call(bridge, { sql, datasource: 'erp' })
      assert.equal(r.status, 400, sql)
      assert.equal(r.body.status, 'error')
      assert.ok(r.body.error_message && r.body.error, sql)
    }
    assert.equal(su('src', 'SELECT count(*) FROM erp.supplier'), '3')
  })

  await t.test('what the check lets through still cannot write or read past the datasources', async () => {
    // READ ONLY transaction
    let r = await call(bridge, { sql: "SELECT set_config('transaction_read_only', 'off', true)" })
    assert.equal(r.status, 400, JSON.stringify(r.body))
    assert.match(r.body.error_message, /read-write|read-only/i)
    r = await call(bridge, { sql: 'SELECT * FROM erp.supplier FOR SHARE' })
    assert.equal(r.status, 400, JSON.stringify(r.body))
    assert.match(r.body.error_message, /read-only/i)
    // the reader and what QUERY FABRIC lets it touch: datasource tables, no catalog, no pg_* function,
    // no climbing back to the caller's role
    for (const sql of ['SELECT * FROM secret.notes', "SELECT pg_read_file('postgresql.conf')", "SELECT set_config('role', 'og', false)",
      "SELECT set_config('session_authorization', 'og', false)", 'SELECT * FROM og_catalog.datasource', 'SELECT relname FROM pg_class']) {
      r = await call(bridge, { sql })
      assert.equal(r.status, 403, `${sql}: ${JSON.stringify(r.body)}`)
      assert.equal(r.body.code, '42501', sql)
    }
    // a password kept in a user mapping is not the reader's to see — nor, now, the catalog view at all
    r = await call(bridge, { sql: 'SELECT srvname, umoptions FROM pg_user_mappings ORDER BY 1' })
    assert.equal(r.status, 403, JSON.stringify(r.body))
    assert.ok(!JSON.stringify(r.body).includes(sourcePw))
    const role = su('fabric', `SELECT concat_ws(',', rolsuper, rolinherit, rolcreaterole, rolcreatedb, rolbypassrls, rolcanlogin, rolpassword IS NULL) FROM pg_authid WHERE rolname = '${READER}'`)
    assert.equal(role, 'f,f,f,f,f,f,t') // no login, and no password anywhere
    assert.equal(su('fabric', `SELECT count(*) FROM pg_auth_members WHERE member = '${READER}'::regrole`), '0')
    const granted = su('fabric', `SELECT string_agg(n.nspname || '.' || c.relname, ',' ORDER BY 1) FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
      WHERE has_table_privilege('${READER}', c.oid, 'SELECT') AND n.nspname NOT IN ('pg_catalog', 'information_schema')`)
    assert.equal(granted, 'erp.big,erp.supplier,wms.shipment')
  })

  await t.test('a statement past its time limit is canceled with 408, here and at the source', async () => {
    // a cartesian product over the foreign tables: the remote query goes too
    let t0 = Date.now()
    let r = await call(bridge, { sql: 'SELECT count(*) FROM erp.big a, erp.big b, erp.big c', max_sql_seconds: 1 })
    assert.equal(r.status, 408, JSON.stringify(r.body))
    assert.match(r.body.error_message, /시간 제한\(1초\)/)
    assert.ok(Date.now() - t0 < 5000, `took ${Date.now() - t0} ms`)
    await new Promise((res) => setTimeout(res, 1000))
    assert.equal(activeHere(), 0)
    // pg_sleep is a pg_* function: refused before it sleeps
    t0 = Date.now()
    r = await call(bridge, { sql: 'SELECT pg_sleep(30)', max_sql_seconds: 1 })
    assert.equal(r.status, 403, JSON.stringify(r.body))
    assert.ok(Date.now() - t0 < 2000)
    // a request cannot ask for more than the configured limit (5 s here)
    r = await call(bridge, { sql: "SELECT current_setting('statement_timeout') AS t", max_sql_seconds: 999 })
    assert.deepEqual(r.body.rows, [['5s']])
    // and the bridge answers again after a timeout
    r = await call(bridge, { sql: 'SELECT 1 AS one' })
    assert.deepEqual(r.body.rows, [[1]])
  })

  await t.test('rows are capped (default 1000) and `truncated` says so', async () => {
    let r = await call(bridge, { sql: 'SELECT id FROM big ORDER BY id', datasource: 'erp' })
    assert.equal(r.status, 200, JSON.stringify(r.body))
    assert.equal(r.body.rows.length, 1000)
    assert.equal(r.body.row_count, 1000)
    assert.equal(r.body.truncated, true)
    assert.equal(r.body.max_rows_cap, 1000)
    assert.deepEqual([r.body.rows[0][0], r.body.rows[999][0]], [1, 1000])
    r = await call(bridge, { sql: 'SELECT id FROM big ORDER BY id', datasource: 'erp', max_rows: 10 })
    assert.equal(r.body.rows.length, 10)
    assert.equal(r.body.truncated, true)
    r = await call(bridge, { sql: 'SELECT id FROM big ORDER BY id LIMIT 5', datasource: 'erp' })
    assert.equal(r.body.rows.length, 5)
    assert.equal(r.body.truncated, false)
    r = await call(bridge, { sql: 'SELECT id FROM big ORDER BY id', datasource: 'erp', max_rows: 5000 })
    assert.equal(r.body.rows.length, 1000)
  })

  await t.test('a result larger than the byte cap is cut off with 413, not buffered whole', async () => {
    const small = createSourceSql({ getDriver: () => driver, timeoutSec: 5, maxBytes: 1 << 20 })
    const b = createBridge(() => driver, 'ontology', { sourceSql: small })
    let r = await call(b, { sql: "SELECT repeat('x', 8 * 1024 * 1024) AS huge" })
    assert.equal(r.status, 413, JSON.stringify(r.body).slice(0, 300))
    assert.match(r.body.error_message, /너무 큽니다/)
    r = await call(b, { sql: 'SELECT id, label FROM big ORDER BY id', datasource: 'erp' }) // ~40 KB
    assert.equal(r.status, 200)
    assert.equal(r.body.rows.length, 1000)
  })

  await t.test('database errors are 4xx with the database message; never 501', async () => {
    let r = await call(bridge, { sql: 'SELECT nope FROM supplier', datasource: 'erp' })
    assert.equal(r.status, 400)
    assert.match(r.body.error_message, /column "nope" does not exist/)
    assert.ok(!/SQLSTATE/.test(r.body.error_message), r.body.error_message)
    assert.equal(r.body.code, '42703')
    assert.equal(r.body.position, 8)
    r = await call(bridge, { sql: 'SELECT 1', datasource: 'nowhere' })
    assert.equal(r.status, 404)
    assert.match(r.body.error_message, /erp, wms/)
    r = await call(bridge, { sql: 'SELECT 1' }, { headers: { 'content-type': 'text/plain' } })
    assert.equal(r.status, 415)
    r = await call(bridge, { sql: 'SELECT 1' }, { headers: { host: 'attacker.example:39999' } })
    assert.equal(r.status, 403)
    r = await call(bridge, null, { raw: '{not json' })
    assert.equal(r.status, 400)
    r = await call(createBridge(() => fakeDriver([]), 'ontology', {}), { sql: 'SELECT 1' })
    assert.equal(r.status, 503)
    assert.notEqual(r.status, 501)
    r = await call(bridge, { sql: 'SELECT 1' }, { method: 'PUT' })
    assert.equal(r.status, 405)
  })

  await t.test('re-imported tables (REFRESH DATASOURCE, or by hand) are granted again by the engine', async () => {
    // a table the source gained, picked up by REFRESH DATASOURCE over Bolt
    su('src', "CREATE TABLE wms.dock (dock_no text); INSERT INTO wms.dock VALUES ('D-1'); GRANT SELECT ON wms.dock TO src_ro")
    const s = driver.session()
    try { await s.run('REFRESH DATASOURCE wms') } finally { await s.close() }
    let r = await call(bridge, { sql: 'SELECT dock_no FROM dock', datasource: 'wms' })
    assert.equal(r.status, 200, JSON.stringify(r.body))
    assert.deepEqual(r.body.rows, [['D-1']])
    // the schema dropped and imported again behind the engine's back: granted on the next statement
    // the datasource's server: shared per connection since 0.1.4 (og_src_<hash>), so read it from the catalog
    const server = su('fabric', "SELECT server_name FROM og_catalog.datasource WHERE name = 'wms'")
    su('fabric', 'DROP SCHEMA wms CASCADE')
    su('fabric', `CREATE SCHEMA wms; IMPORT FOREIGN SCHEMA wms FROM SERVER ${server} INTO wms`)
    r = await call(bridge, { sql: 'SELECT shipment_no FROM shipment ORDER BY 1', datasource: 'wms' })
    assert.equal(r.status, 200, JSON.stringify(r.body))
    assert.deepEqual(r.body.rows, [['SHP-01'], ['SHP-02']])
  })

  await t.test('a page on the app\'s own origin cannot call it (an agent-written app under /apps/)', async () => {
    for (const headers of [{ origin: 'http://127.0.0.1:39999' }, { 'sec-fetch-site': 'same-origin' }]) {
      const r = await call(bridge, { sql: 'SELECT 1' }, { headers })
      assert.equal(r.status, 403, JSON.stringify(headers))
      assert.match(r.body.error_message, /웹 페이지/)
    }
  })

  await t.test('a caller that goes away takes its statement with it (RESET), here and at the source', async () => {
    const gone = new AbortController()
    const t0 = Date.now()
    const p = sourceSql.query({ sql: 'SELECT count(*) FROM erp.big a, erp.big b, erp.big c' }, ['erp', 'wms'], { signal: gone.signal })
    await new Promise((res) => setTimeout(res, 700))
    assert.ok(activeHere() > 0, 'the statement is running')
    gone.abort()
    await assert.rejects(p, (e) => e.status === 499)
    assert.ok(Date.now() - t0 < 3000)
    let left = activeHere()
    for (let i = 0; left && i < 30; i++) { await new Promise((res) => setTimeout(res, 100)); left = activeHere() }
    assert.equal(left, 0)
    const r = await call(bridge, { sql: 'SELECT 1 AS one' })
    assert.deepEqual(r.body.rows, [[1]])
  })
})
