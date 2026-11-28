// Scenario S1 — source passwords kept by reference (docs/benchmark/plan.md), against the real app.
//   ONTOLOGY_LITE_USER_DATA=<new folder> node scripts/e2e-credentials.js [--dev]
// Three runs of the app on one data folder:
//   1  sample datasources by keychain reference · no password in the user mapping or logs · the
//      connectors' files 0600 · a new source connected, its password changed at the source, then
//      「암호 바꾸기」 — the virtual node reads again, not dropped · PostgreSQL started with
//      ontological.fabric_inline_passwords = refuse: an inline password over Bolt (CREATE DATASOURCE, SET CREDENTIALS)
//      is refused (Neo.ClientError.Security.Forbidden, SQLSTATE 42501) and makes nothing · a datasource made the old
//      way (inline — as an older version did, in a superuser session that allows it)
//   2  restart: files written again from the keychain · the inline one moved to the keychain
//   3  a keychain item lost: that datasource fails with an error, the others work
// Results: docs/benchmark/e2e/credentials-result.json. The test keychain entry
// ("<ONTOLOGY_LITE_KEYCHAIN_NAME> Safe Storage") is deleted at the end.
'use strict'
const path = require('path')
const fs = require('fs')
const { execFileSync } = require('child_process')
const { _electron: electron } = require('playwright-core')
const neo4j = require('neo4j-driver')

const ROOT = path.resolve(__dirname, '..')
const OUT = path.join(ROOT, 'docs', 'benchmark', 'e2e')
const dev = process.argv.includes('--dev')
const UD = process.env.ONTOLOGY_LITE_USER_DATA
if (!UD) throw new Error('ONTOLOGY_LITE_USER_DATA must point at a new data folder')
const KC = process.env.ONTOLOGY_LITE_KEYCHAIN_NAME || `Ontological Studio Test ${path.basename(UD)}`
const APP = path.join(ROOT, 'dist', process.arch === 'arm64' ? 'mac-arm64' : 'mac', 'Ontological Studio.app', 'Contents', 'MacOS', 'Ontological Studio')
const PSQL = path.join(ROOT, 'runtime', 'pg', 'bin', 'psql')
const result = { mode: dev ? 'dev' : 'packaged', keychain: `${KC} Safe Storage`, checks: [] }
const check = (name, ok, detail) => {
  result.checks.push({ name, ok: !!ok, detail })
  console.log(`${ok ? '✔' : '✘'} ${name}${detail !== undefined ? ' — ' + JSON.stringify(detail) : ''}`)
  if (!ok) throw new Error(`check failed: ${name}`)
}

async function launch() {
  const env = { ...process.env, ONTOLOGY_LITE_USER_DATA: UD, ONTOLOGY_LITE_KEYCHAIN_NAME: KC, ONTOLOGICAL_STUDIO_LANG: 'ko' }
  delete env.ELECTRON_RUN_AS_NODE
  const app = dev ? await electron.launch({ args: [ROOT], cwd: ROOT, env }) : await electron.launch({ executablePath: APP, env })
  const shell = await app.firstWindow()
  const deadline = Date.now() + 300000
  while (!shell.url().includes('/lite-shell/') && Date.now() < deadline) await shell.waitForTimeout(250)
  if (!shell.url().includes('/lite-shell/')) throw new Error('UI did not load: ' + shell.url())
  const status = await shell.evaluate(() => fetch('/app/status').then((r) => r.json()))
  // the app's own secrets, from the keychain, inside the main process (a test needs the superuser)
  const b64 = JSON.parse(fs.readFileSync(path.join(UD, 'credentials.json'), 'utf8')).items['app/secrets']
  const sec = JSON.parse(await app.evaluate(({ safeStorage }, b) => safeStorage.decryptString(Buffer.from(b, 'base64')), b64))
  const web = `http://127.0.0.1:${status.ports.web}`
  const driver = neo4j.driver(`bolt://127.0.0.1:${status.ports.bolt}`, neo4j.auth.basic('og', sec.pgPassword))
  const api = async (method, p, body) => {
    const r = await fetch(web + '/fabric-bridge/fabric' + p, { method, headers: { 'content-type': 'application/json' }, body: body ? JSON.stringify(body) : undefined })
    const j = await r.json().catch(() => ({}))
    if (!r.ok) throw Object.assign(new Error(j.error || `HTTP ${r.status}`), { status: r.status, body: j })
    return j
  }
  const cypher = async (q, params = {}, db = 'sample') => {
    const s = driver.session({ database: db })
    try { return (await s.run(q, params)).records.map((r) => r.toObject()) } finally { await s.close() }
  }
  const psql = (db, sql) => execFileSync(PSQL, ['-h', '127.0.0.1', '-p', String(status.ports.pg), '-U', 'og', '-d', db, '-X', '-q', '-t', '-A', '-c', sql],
    { env: { ...process.env, PGPASSWORD: sec.pgPassword } }).toString().trim()
  // a psql script on stdin, values from the environment (\getenv) and \bind — never in the command line or the SQL text
  const psqlScript = (db, script, env = {}) => execFileSync(PSQL, ['-h', '127.0.0.1', '-p', String(status.ports.pg), '-U', 'og', '-d', db, '-X', '-q', '-t', '-A', '-v', 'ON_ERROR_STOP=1'],
    { env: { ...process.env, PGPASSWORD: sec.pgPassword, ...env }, input: script }).toString().trim()
  const close = async () => { await driver.close().catch(() => {}); await app.close() }
  return { app, shell, status, sec, api, cypher, psql, psqlScript, close }
}

const mode = (f) => fs.statSync(f).mode & 0o777
const count = (rows) => neo4j.integer.toNumber(Object.values(rows[0])[0])

async function main() {
  fs.mkdirSync(OUT, { recursive: true })
  const t0 = Date.now()
  // ── run 1 ──
  let a = await launch()
  result.bootMs = Date.now() - t0
  const ov = await a.api('GET', '/credentials')
  check('keeper encrypts with the OS keychain', ov.keeper.encrypted && ov.keeper.backend === 'macOS 키체인', ov.keeper.backend)
  check('PostgreSQL started with ontological.fabric_inline_passwords = refuse', ov.inline_passwords === 'refuse' &&
    a.psql('ogstudio', 'SHOW ontological.fabric_inline_passwords') === 'refuse', ov.inline_passwords)
  const refs = Object.fromEntries(ov.datasources.map((d) => [d.name, d.credentials]))
  check('sample datasources by keychain reference', ['erp', 'wms', 'crm'].every((n) => refs[n] === `keychain:ds/${n}`), refs)
  check('no secrets.json in clear', !fs.existsSync(path.join(UD, 'secrets.json')))
  const store = fs.readFileSync(path.join(UD, 'credentials.json'), 'utf8')
  check('credentials.json holds ciphertext only', !store.includes(a.sec.pgPassword) && !store.includes(a.sec.fabricPassword))
  const f = path.join(UD, 'run', 'creds', 'og_ds_erp.pgpass')
  check('connector file 0600 in a 0700 folder', fs.existsSync(f) && mode(f) === 0o600 && mode(path.dirname(f)) === 0o700, { file: f })
  check('no password in the user mappings', a.psql('ogstudio', "SELECT count(*) FROM pg_user_mapping WHERE array_to_string(umoptions, ',') LIKE '%password=%'") === '0')
  const supp = count(await a.cypher('MATCH (s:Supplier) RETURN count(s) AS n'))
  check('virtual nodes read through the passfile', supp > 0, { suppliers: supp })

  // a new source, as its own role with its own password
  a.psql('sample', "DROP ROLE IF EXISTS erp2_ro; CREATE ROLE erp2_ro LOGIN PASSWORD 'first-pw'; GRANT USAGE ON SCHEMA erp TO erp2_ro; GRANT SELECT ON ALL TABLES IN SCHEMA erp TO erp2_ro")
  const dry = await a.api('POST', '/datasources', { name: 'erp2', engine: 'postgres', host: '127.0.0.1', port: a.status.ports.pg, database: 'sample', schema: 'erp', user: 'erp2_ro', password: 'first-pw', dry: true })
  check('the statement shown carries the reference, not the password', /credentials: 'keychain:ds\/erp2'/.test(dry.statement) && !dry.statement.includes('first-pw'), dry.statement)
  await a.api('POST', '/datasources', { name: 'erp2', engine: 'postgres', host: '127.0.0.1', port: a.status.ports.pg, database: 'sample', schema: 'erp', user: 'erp2_ro', password: 'first-pw' })
  await a.api('POST', '/virtual-nodes', { label: 'Erp2Supplier', source: 'erp2.supplier', key: 'supplier_id', graph: 'sample' })
  const n1 = count(await a.cypher('MATCH (s:Erp2Supplier) RETURN count(s) AS n'))
  check('new source connected by reference', n1 === supp, { rows: n1 })

  // the source's password changes; open connections are cut, so the next query logs in again
  a.psql('sample', "ALTER ROLE erp2_ro PASSWORD 'second-pw'; SELECT count(pg_terminate_backend(pid)) FROM pg_stat_activity WHERE usename = 'erp2_ro'")
  let failed = ''
  try { await a.cypher('MATCH (s:Erp2Supplier) RETURN count(s) AS n') } catch (e) { failed = e.message }
  check('old password refused by the source', /password authentication failed|could not connect to server/.test(failed), failed.slice(0, 120))
  const alter = await a.api('POST', '/datasources/erp2/credentials', { password: 'second-pw' })
  check('ALTER DATASOURCE … SET CREDENTIALS, by reference', /keychain:ds\/erp2/.test(alter.statement), alter.statement)
  const n2 = count(await a.cypher('MATCH (s:Erp2Supplier) RETURN count(s) AS n'))
  const nodes = await a.cypher('SHOW VIRTUAL NODES IN sample')
  check('the same virtual node reads again — not dropped', n2 === supp && nodes.some((x) => x.node === 'Erp2Supplier'), { rows: n2 })

  // an inline password is refused — the run takes datasource passwords by reference only — and nothing is made
  const INLINE_PW = 'inline-pw-' + Date.now()
  let refused = null
  try {
    await a.cypher(`CREATE DATASOURCE inlinepw WITH ENGINE = 'postgres', PARAMETERS = {host: '127.0.0.1', port: $port, database: 'sample', schema: 'crm', user: 'fabric_ro', password: $pw}`,
      { port: neo4j.int(a.status.ports.pg), pw: INLINE_PW })
  } catch (e) { refused = e }
  check('an inline-password CREATE DATASOURCE is refused (42501 → Neo.ClientError.Security.Forbidden)',
    refused && refused.code === 'Neo.ClientError.Security.Forbidden' && /fabric_inline_passwords = refuse/.test(refused.message),
    refused ? { code: refused.code, message: refused.message.slice(0, 120) } : 'stored')
  check('… and nothing was made', !(await a.api('GET', '/credentials')).datasources.some((d) => d.name === 'inlinepw') &&
    a.psql('ogstudio', "SELECT count(*) FROM pg_foreign_server WHERE srvname = 'og_ds_inlinepw'") === '0')
  check('… SQLSTATE 42501 for a SQL caller too', a.psqlScript('ogstudio', `DO $$ BEGIN
      PERFORM og_fabric('CREATE DATASOURCE inlinepw WITH ENGINE = ''postgres'', PARAMETERS = {host: ''127.0.0.1'', port: ${a.status.ports.pg}, database: ''sample'', user: ''fabric_ro'', password: ''placeholder''}');
      RAISE EXCEPTION 'not refused';
    EXCEPTION WHEN insufficient_privilege THEN NULL;
    END $$;
    SELECT 'refused';`) === 'refused')
  refused = null
  try { await a.cypher("ALTER DATASOURCE erp2 SET CREDENTIALS = {user: 'erp2_ro', password: $pw}", { pw: 'second-pw' }) } catch (e) { refused = e }
  check('ALTER DATASOURCE … SET CREDENTIALS with an inline password is refused too', refused && refused.code === 'Neo.ClientError.Security.Forbidden',
    refused ? refused.code : 'changed')
  check('… and erp2 still reads by its reference', count(await a.cypher('MATCH (s:Erp2Supplier) RETURN count(s) AS n')) === supp &&
    (await a.api('GET', '/credentials')).datasources.find((d) => d.name === 'erp2').credentials === 'keychain:ds/erp2')

  // a datasource made the old way (an older version of the app): password in the user mapping. This run refuses that,
  // so it is made in a superuser session that allows it — the password as a \bind parameter, from the environment
  a.psqlScript('ogstudio', [
    '\\getenv pw OG_E2E_LEGACY_PW',
    'SET ontological.fabric_inline_passwords = allow;',
    "SELECT count(*) FROM og_fabric($1, jsonb_build_object('port', $2::int, 'pw', $3::text)) \\bind " +
      "'CREATE DATASOURCE legacy WITH ENGINE = ''postgres'', PARAMETERS = {host: ''127.0.0.1'', port: $port, database: ''sample'', schema: ''crm'', user: ''fabric_ro'', password: $pw}' " +
      `${a.status.ports.pg} :pw \\g`, // :pw — the value as it is (base64url); :'pw' would keep the quotes in a \bind value
  ].join('\n') + '\n', { OG_E2E_LEGACY_PW: a.sec.fabricPassword })
  check('an inline datasource shows as DB 평문', (await a.api('GET', '/credentials')).datasources.find((d) => d.name === 'legacy').kind === 'inline')
  const log = fs.readFileSync(path.join(UD, 'logs', 'postgres.log'), 'utf8')
  check('no password in the PostgreSQL log', !log.includes('first-pw') && !log.includes('second-pw') && !log.includes(a.sec.fabricPassword) && !log.includes(INLINE_PW))
  await a.close()
  check('quit removes the connectors\' files', !fs.existsSync(path.join(UD, 'run', 'creds')))

  // ── run 2 ──
  a = await launch()
  const ov2 = await a.api('GET', '/credentials')
  check('restart: files written again from the keychain', count(await a.cypher('MATCH (s:Erp2Supplier) RETURN count(s) AS n')) === supp, ov2.keeper.last)
  check('the inline datasource moved to the keychain', ov2.datasources.find((d) => d.name === 'legacy').credentials === 'keychain:ds/legacy')
  check('no password left in the user mappings', a.psql('ogstudio', "SELECT count(*) FROM pg_user_mapping WHERE array_to_string(umoptions, ',') LIKE '%password=%'") === '0')
  await a.close()

  // ── run 3: a keychain item lost ──
  const s = JSON.parse(fs.readFileSync(path.join(UD, 'credentials.json'), 'utf8'))
  delete s.items['ds/erp2']
  fs.writeFileSync(path.join(UD, 'credentials.json'), JSON.stringify(s, null, 2))
  a = await launch()
  const ov3 = await a.api('GET', '/credentials')
  check('a lost secret is reported, no file left for it', ov3.keeper.last.failed.some((x) => x.name === 'erp2') && !fs.existsSync(path.join(UD, 'run', 'creds', 'og_ds_erp2.pgpass')), ov3.keeper.last.failed)
  let err = ''
  try { await a.cypher('MATCH (s:Erp2Supplier) RETURN count(s) AS n') } catch (e) { err = e.message }
  check('that datasource fails with an error, it does not vanish', /password|passfile|could not connect/i.test(err), err.slice(0, 120))
  check('the others still work', count(await a.cypher('MATCH (s:Supplier) RETURN count(s) AS n')) === supp)
  await a.close()
  result.totalMs = Date.now() - t0
}

main()
  .then(() => { result.ok = true })
  .catch((e) => { result.ok = false; result.error = String(e && e.stack || e) ; console.error(e) })
  .finally(() => {
    fs.writeFileSync(path.join(OUT, 'credentials-result.json'), JSON.stringify(result, null, 2))
    if (process.platform === 'darwin') {
      try { execFileSync('security', ['delete-generic-password', '-s', `${KC} Safe Storage`], { stdio: 'ignore' }) } catch {}
    }
    console.log(result.ok ? `S1 passed (${result.checks.length} checks)` : 'S1 FAILED')
    process.exit(result.ok ? 0 : 1)
  })
