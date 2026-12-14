'use strict'
// The single PostgreSQL instance. It holds two databases:
//   ogstudio — Ontological's storage (extension `ontological`, graph `ontology`)
//   sample   — the sample business data (schemas erp / wms / crm) that the
//              data fabric reaches through postgres_fdw on the same instance.
// This module only does what an installer does (initdb, CREATE DATABASE,
// CREATE EXTENSION, load sample). Everything after that goes through Bolt.
const fs = require('fs')
const path = require('path')
const crypto = require('crypto')
const { execFile } = require('child_process')
const procs = require('./procs')

const SUPERUSER = 'og'
const GRAPH_DB = 'ogstudio'
const GRAPH = 'ontology'
const SAMPLE_DB = 'sample'

/**
 * The app's own secrets (superuser password, sample systems' keys …). Kept encrypted by the
 * credentials keeper (OS keychain) when it can encrypt; an older secrets.json in clear is moved
 * there and deleted. Without encryption (some Linux desktops) they stay in secrets.json (0600).
 */
function secrets(userData, keeper) {
  const f = path.join(userData, 'secrets.json')
  const plain = fs.existsSync(f) ? JSON.parse(fs.readFileSync(f, 'utf8')) : null
  // a keeper that only reads (a background project's worker: the app's main process decrypts) uses what is kept
  if (keeper && !keeper.encrypted() && keeper.canRead && keeper.canRead()) {
    const kept = keeper.getApp()
    if (kept) return kept
  }
  if (keeper && keeper.encrypted()) {
    const kept = keeper.getApp()
    if (kept) { if (plain) fs.rmSync(f, { force: true }); return kept }
    const s = plain || fresh()
    keeper.putApp(s)
    fs.rmSync(f, { force: true })
    return s
  }
  if (plain) return plain
  const s = fresh()
  fs.writeFileSync(f, JSON.stringify(s, null, 2), { mode: 0o600 })
  return s
}
function fresh() {
  return { pgPassword: crypto.randomBytes(18).toString('base64url'), fabricPassword: crypto.randomBytes(18).toString('base64url') }
}

function saveSecrets(userData, sec, keeper) {
  if (keeper && keeper.encrypted()) return keeper.putApp(sec)
  fs.writeFileSync(path.join(userData, 'secrets.json'), JSON.stringify(sec, null, 2), { mode: 0o600 })
}

const EXE = process.platform === 'win32' ? '.exe' : ''
function bin(rt, name) { return path.join(rt.pg, 'bin', name + EXE) }

function run(cmd, args, env) {
  return new Promise((resolve, reject) => {
    // windowsHide: initdb, psql and pg_isready are console programs — each would open a cmd window
    execFile(cmd, args, { env: { ...process.env, ...env }, maxBuffer: 16 << 20, windowsHide: true }, (err, stdout, stderr) => {
      // the exit code tells a missing DLL (3221225781 = 0xC0000135) from a process killed from outside (1, no output)
      const exit = err && (err.signal ? `signal ${err.signal}` : `exit ${err.code}`)
      if (err) reject(new Error(`${path.basename(cmd)} ${args.slice(-2).join(' ')} (${exit}): ${stderr || err.message}`))
      else resolve(stdout)
    })
  })
}

function psql(rt, port, password, db, sqlOrFile, { file = false } = {}) {
  const args = ['-h', '127.0.0.1', '-p', String(port), '-U', SUPERUSER, '-d', db, '-v', 'ON_ERROR_STOP=1', '-q', '-X']
  args.push(file ? '-f' : '-c', sqlOrFile)
  return run(bin(rt, 'psql'), args, { PGPASSWORD: password, PGCONNECT_TIMEOUT: '5' })
}

async function initdb(rt, dataDir, password, log) {
  if (fs.existsSync(path.join(dataDir, 'global', 'pg_control'))) return false
  // PG_VERSION without pg_control: an initdb killed half-way (security software on a corporate PC
  // does this) — it had no time to clean up, and the server cannot start on what it left.
  if (fs.existsSync(path.join(dataDir, 'PG_VERSION'))) {
    log('initdb 가 끝나지 않은 데이터 폴더를 지우고 다시 만듭니다')
    fs.rmSync(dataDir, { recursive: true, force: true })
  }
  fs.mkdirSync(dataDir, { recursive: true, mode: 0o700 })
  const pw = path.join(path.dirname(dataDir), '.pwfile')
  fs.writeFileSync(pw, password, { mode: 0o600 })
  try {
    log('initdb')
    await run(bin(rt, 'initdb'), ['-D', dataDir, '-U', SUPERUSER, '--auth=scram-sha-256', `--pwfile=${pw}`, '-E', 'UTF8', '--locale=C', '--no-instructions'])
  } finally { fs.rmSync(pw, { force: true }) }
  // Small-footprint settings for a desktop. Port/listen are passed per start.
  fs.appendFileSync(path.join(dataDir, 'postgresql.conf'), [
    '', '# ontology-studio-lite',
    'shared_buffers = 64MB', 'max_connections = 40', 'work_mem = 8MB', 'maintenance_work_mem = 64MB',
    'max_wal_size = 256MB', 'min_wal_size = 32MB', 'wal_level = minimal', 'max_wal_senders = 0',
    'autovacuum_naptime = 5min', 'log_min_messages = warning', 'logging_collector = off', ''
  ].join('\n'))
  return true
}

/**
 * Whether a datasource may keep a source password inline (`password: …` — in clear in pg_user_mapping) or must carry a
 * credentials reference (`credentials: 'keychain:ds/<name>'`, `'vault:…'`) whose secret this app keeps
 * (patches/ontological/0021, `ontological.fabric_inline_passwords`). 'refuse' wherever the credentials keeper can hold
 * every password — then every path that makes a datasource (the datasource tab through the fabric bridge, the sample
 * seed, the move of an older inline datasource to the keychain) sends a reference, and an inline password typed into the
 * portal or sent over Bolt is refused (42501, Bolt Neo.ClientError.Security.Forbidden). 'allow' only where the keeper
 * cannot encrypt (no OS keychain): those paths then fall back to an inline password, as before.
 */
const INLINE_PASSWORDS = ['allow', 'refuse']
// `inlineEngines`: engines whose connector here cannot read a password file — their datasources keep the
// password inline, so the engine must take one (0.1.4's behaviour for them)
function inlinePasswordsFor(keeper, { inlineEngines = [] } = {}) {
  const keeps = keeper && (keeper.encrypted() || (keeper.canRead && keeper.canRead()))
  return keeps && !inlineEngines.length ? 'refuse' : 'allow'
}

/** The server settings this app passes at every start, as `-c name=value` pairs (Windows: inside pg_ctl's -o). */
function serverSettings({ credDir = null, inlinePasswords = 'allow' } = {}) {
  if (!INLINE_PASSWORDS.includes(inlinePasswords)) throw new Error(`ontological.fabric_inline_passwords: ${inlinePasswords} (allow | refuse)`)
  return [
    ['listen_addresses', '127.0.0.1'],
    // where the credentials keeper writes the connectors' password files (src/main/credentials.js)
    ...(credDir ? [['ontological.fabric_credentials_dir', credDir]] : []),
    // superuser-only (PGC_SUSET): no other role can turn the refusal off with a SET of its own
    ['ontological.fabric_inline_passwords', inlinePasswords],
  ]
}

/** postgres' argv (macOS · Linux): TCP on 127.0.0.1 only, no Unix socket, and the settings above. */
function serverArgs(dataDir, port, opts = {}) {
  return ['-D', dataDir, '-p', String(port), '-c', 'unix_socket_directories=',
    ...serverSettings(opts).flatMap(([k, v]) => ['-c', `${k}=${v}`])]
}

function start(rt, dataDir, port, credDir, { inlinePasswords = 'allow' } = {}) {
  const settings = serverSettings({ credDir, inlinePasswords })
  // A server killed hard leaves postmaster.pid behind; nothing listens on our port, so it is stale.
  const pidFile = path.join(dataDir, 'postmaster.pid')
  if (fs.existsSync(pidFile)) {
    const pid = Number(fs.readFileSync(pidFile, 'utf8').split('\n')[0])
    let live = false; try { process.kill(pid, 0); live = true } catch {}
    if (!live) fs.rmSync(pidFile, { force: true })
  }
  const env = {
    ...process.env, LC_ALL: 'C',
    // mysql_fdw's client (MariaDB Connector/C 3.4) verifies a remote server's TLS certificate by
    // default, unlike MySQL's own client (ssl-mode=PREFERRED: encrypted, not verified). Servers with
    // self-signed certificates — most of them — would refuse. Keep MySQL's behaviour.
    MARIADB_TLS_DISABLE_PEER_VERIFICATION: '1',
  }
  if (process.platform === 'win32') {
    // postgres.exe refuses to run with administrative rights (an elevated session, a CI runner);
    // pg_ctl starts it with a restricted token. It is then not our child process: stopFast() stops
    // it with pg_ctl, and waitReady() watches the port instead of the process.
    const logFile = path.join(path.dirname(dataDir), 'logs', 'postgres.log')
    const opts = settings.map(([k, v]) => (k === 'ontological.fabric_credentials_dir' ? ` -c "${k}=${v}"` : ` -c ${k}=${v}`)).join('')
    execFile(bin(rt, 'pg_ctl'), ['start', '-W', '-D', dataDir, '-l', logFile, '-o', `-p ${port}${opts}`],
      { env, windowsHide: true }, () => {})
    return null
  }
  return procs.start('postgres', bin(rt, 'postgres'), serverArgs(dataDir, port, { credDir, inlinePasswords }), { env, stopSignal: 'SIGINT' })
}

async function waitReady(rt, port) {
  return procs.waitFor('PostgreSQL', async () => {
    try { await run(bin(rt, 'pg_isready'), ['-h', '127.0.0.1', '-p', String(port), '-q']); return true } catch { return false }
  }, { name: process.platform === 'win32' ? undefined : 'postgres', timeoutMs: 60000 })
}

/** First-run bootstrap. Idempotent: guarded by a marker file in the data dir. */
async function bootstrap(rt, dataDir, port, sec, log) {
  const marker = path.join(dataDir, '.ontology-lite-bootstrap')
  if (fs.existsSync(marker)) return false
  const pw = sec.pgPassword
  log('CREATE DATABASE ogstudio + EXTENSION ontological')
  await psql(rt, port, pw, 'postgres', `SELECT 1`)
  const dbs = await psql(rt, port, pw, 'postgres', `SELECT string_agg(datname, ',') FROM pg_database`)
  if (!dbs.includes(GRAPH_DB)) await psql(rt, port, pw, 'postgres', `CREATE DATABASE ${GRAPH_DB}`)
  await psql(rt, port, pw, GRAPH_DB, 'CREATE EXTENSION IF NOT EXISTS ontological CASCADE')
  await psql(rt, port, pw, GRAPH_DB, 'CREATE EXTENSION IF NOT EXISTS postgres_fdw')
  // Same as ontology-studio/scripts/ontological-entrypoint.sh: the graph and the
  // abstract `_Entity` root type Studio expects.
  await psql(rt, port, pw, GRAPH_DB, `SELECT og_create_graph('${GRAPH}')`)
  await psql(rt, port, pw, GRAPH_DB, `SELECT og_create_type('${GRAPH}', '_Entity', 'entity', '{}'::text[], true)
     WHERE NOT EXISTS (SELECT 1 FROM og_catalog.type t JOIN og_catalog.graph g USING (graph_id)
                        WHERE g.name = '${GRAPH}' AND t.name = '_Entity')`)
  log('sample DB (erp · wms · crm)')
  if (!dbs.includes(SAMPLE_DB)) {
    await psql(rt, port, pw, 'postgres', `CREATE DATABASE ${SAMPLE_DB}`)
    await psql(rt, port, pw, SAMPLE_DB, path.join(rt.resources, 'sample', 'sample.sql'), { file: true })
    // English mode on the first start: the same rows with the English sample set's names
    if (require('./lang').lang === 'en') await psql(rt, port, pw, SAMPLE_DB, path.join(rt.resources, 'sample', 'sample-en.sql'), { file: true })
  }
  await psql(rt, port, pw, SAMPLE_DB, `ALTER ROLE fabric_ro PASSWORD '${sec.fabricPassword.replace(/'/g, "''")}'`)
  fs.writeFileSync(marker, new Date().toISOString())
  return true
}

/**
 * The sample microservices' tables and account (resources/sample/services.sql). Runs once per
 * data folder — on a new one right after bootstrap, on an older one at its next start.
 * Returns true when it ran, so the caller can refresh the fabric's view of those schemas.
 */
async function migrateServices(rt, dataDir, port, sec, log) {
  const marker = path.join(dataDir, '.ontology-lite-services')
  if (fs.existsSync(marker)) return false
  log('예제 마이크로서비스 테이블 · 계정 (services.sql)')
  await psql(rt, port, sec.pgPassword, SAMPLE_DB, path.join(rt.resources, 'sample', 'services.sql'), { file: true })
  await psql(rt, port, sec.pgPassword, SAMPLE_DB, `ALTER ROLE sample_svc PASSWORD '${sec.svcPassword.replace(/'/g, "''")}'`)
  fs.writeFileSync(marker, new Date().toISOString())
  return true
}

/**
 * Datasources made before credentials references (or while the keychain was unavailable) keep their
 * password in the user mapping. This reads them once, so the keeper can move them out — an
 * installer-level step, like bootstrap; nothing else reads the catalog directly.
 */
async function inlineMappings(rt, port, password) {
  // by datasource: since 0.1.4 a datasource's server is shared per connection (og_src_<hash>,
  // patches/ontological/0010), so the catalog's server_name is the way from a datasource to its mapping
  const out = await run(bin(rt, 'psql'), ['-h', '127.0.0.1', '-p', String(port), '-U', SUPERUSER, '-d', GRAPH_DB, '-X', '-q', '-t', '-A', '-c',
    `SELECT coalesce(json_agg(json_build_object('datasource', d.name, 'server', s.srvname, 'options', m.umoptions)), '[]')
       FROM og_catalog.datasource d JOIN pg_foreign_server s ON s.srvname = d.server_name
       JOIN pg_user_mapping m ON m.umserver = s.oid
      WHERE EXISTS (SELECT 1 FROM unnest(m.umoptions) o WHERE o LIKE 'password=%')`],
  { PGPASSWORD: password, PGCONNECT_TIMEOUT: '5' })
  return JSON.parse(out.trim() || '[]').map((r) => {
    const o = Object.fromEntries((r.options || []).map((kv) => { const i = kv.indexOf('='); return [kv.slice(0, i), kv.slice(i + 1)] }))
    return { datasource: r.datasource, server: r.server, user: o.user || o.username || '', password: o.password || '' }
  })
}

/** After moving passwords out: rewrite the user mapping table so the old rows do not linger in its pages. */
async function scrubMappings(rt, port, password) {
  await psql(rt, port, password, GRAPH_DB, 'VACUUM FULL pg_catalog.pg_user_mapping')
  await psql(rt, port, password, GRAPH_DB, 'CHECKPOINT')
}

/**
 * Windows: a child process cannot be sent SIGINT (Node's kill() terminates it), and PostgreSQL
 * would then recover from WAL at the next start. pg_ctl asks for a fast shutdown instead.
 * Elsewhere procs.stop('postgres') sends SIGINT, which is the same fast shutdown.
 */
async function stopFast(rt, dataDir) {
  if (process.platform !== 'win32') return
  await run(bin(rt, 'pg_ctl'), ['stop', '-D', dataDir, '-m', 'fast', '-w', '-t', '20']).catch(() => {})
}

module.exports = { SUPERUSER, GRAPH_DB, GRAPH, SAMPLE_DB, secrets, saveSecrets, initdb, start, waitReady, bootstrap, migrateServices, stopFast, inlineMappings, scrubMappings, serverSettings, serverArgs, inlinePasswordsFor }
