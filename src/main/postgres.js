'use strict'
// The single PostgreSQL instance. It holds two databases:
//   ogstudio — Ontological's storage (extension `ontological`, graph `ontology`). In a project whose
//              graph is in a Neo4j (graph-store.js): the data fabric alone (extension `og_fabric`)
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

function secrets(userData) {
  const f = path.join(userData, 'secrets.json')
  // a new project on a Neo4j has the file already, with that password only (projects.js)
  const s = fs.existsSync(f) ? JSON.parse(fs.readFileSync(f, 'utf8')) : {}
  if (s.pgPassword) return s
  Object.assign(s, { pgPassword: crypto.randomBytes(18).toString('base64url'), fabricPassword: crypto.randomBytes(18).toString('base64url') })
  fs.writeFileSync(f, JSON.stringify(s, null, 2), { mode: 0o600 })
  return s
}

function saveSecrets(userData, sec) {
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
      // 0xC0000135: Windows did not even start the program — usually the Visual C++ runtime is missing
      const hint = err && err.code === 3221225781 ? ' — 실행에 필요한 DLL(Microsoft Visual C++ 재배포 패키지 등)을 찾지 못했습니다' : ''
      if (err) reject(new Error(`${path.basename(cmd)} ${args.slice(-2).join(' ')} (${exit}${hint}): ${stderr || err.message}`))
      else resolve(stdout)
    })
  })
}

function psql(rt, port, password, db, sqlOrFile, { file = false } = {}) {
  const args = ['-h', '127.0.0.1', '-p', String(port), '-U', SUPERUSER, '-d', db, '-v', 'ON_ERROR_STOP=1', '-q', '-X']
  args.push(file ? '-f' : '-c', sqlOrFile)
  return run(bin(rt, 'psql'), args, { PGPASSWORD: password, PGCONNECT_TIMEOUT: '5' })
}

/** One query's output, unaligned and without headers (-At): a single value comes back as itself. */
function scalar(rt, port, password, db, sql) {
  const args = ['-h', '127.0.0.1', '-p', String(port), '-U', SUPERUSER, '-d', db, '-X', '-At', '-c', sql]
  return run(bin(rt, 'psql'), args, { PGPASSWORD: password, PGCONNECT_TIMEOUT: '5' }).then((out) => out.trim())
}

const NON_ASCII = /[^\x00-\x7f]/

/** Windows: the 8.3 short form of a path (ASCII), or null when the volume keeps no short names. */
function shortPath(p) {
  try {
    // windowsVerbatimArguments: cmd does not follow the quoting Node would add
    const out = require('child_process').execFileSync('cmd.exe', ['/d', '/s', '/c', `"for %I in ("${p}") do @echo %~sI"`],
      { windowsVerbatimArguments: true, windowsHide: true, encoding: 'latin1', timeout: 10000 }).trim()
    return out && !NON_ASCII.test(out) && fs.existsSync(out) ? out : null
  } catch { return null }
}

/**
 * initdb's input folder (postgres.bki, sql_features.txt …) as a path with ASCII characters only, or
 * null when the installed one already is. initdb writes that folder into SQL
 * (`COPY information_schema.sql_features FROM '<share>\sql_features.txt'`) in the Windows code page,
 * and the UTF8 bootstrap backend refuses the bytes — "invalid byte sequence for encoding UTF8" — as
 * soon as the app is installed under a user folder with a Korean (any non-ASCII) name, which is the
 * default for a per-user install (C:\Users\<name>\AppData\Local\Programs\…).
 */
function asciiShareDir(rt, log) {
  if (process.platform !== 'win32') return null
  const share = [path.join(rt.pg, 'share'), path.join(rt.pg, 'share', 'postgresql')]
    .find((d) => fs.existsSync(path.join(d, 'postgres.bki')))
  if (!share || !NON_ASCII.test(share)) return null
  const short = shortPath(share)
  if (short) return short
  // no 8.3 names on this volume: a copy of the folder where the path is ASCII (initdb only reads it)
  const base = process.env.ProgramData || process.env.PUBLIC || 'C:\\ProgramData'
  const copy = path.join(base, 'OntologicalStudio', 'pg-share')
  if (NON_ASCII.test(copy)) return null
  log(`initdb 입력 폴더를 ASCII 경로로 복사합니다: ${copy}`)
  fs.rmSync(copy, { recursive: true, force: true })
  fs.cpSync(share, copy, { recursive: true })
  return copy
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
    const share = asciiShareDir(rt, log)
    if (share) log(`initdb -L ${share}`)
    await run(bin(rt, 'initdb'), ['-D', dataDir, '-U', SUPERUSER, '--auth=scram-sha-256', `--pwfile=${pw}`, '-E', 'UTF8', '--locale=C',
      ...(share ? ['-L', share] : []), '--no-instructions'])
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

function start(rt, dataDir, port) {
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
    execFile(bin(rt, 'pg_ctl'), ['start', '-W', '-D', dataDir, '-l', logFile, '-o', `-p ${port} -c listen_addresses=127.0.0.1`],
      { env, windowsHide: true }, () => {})
    return null
  }
  return procs.start('postgres', bin(rt, 'postgres'), [
    '-D', dataDir, '-p', String(port), '-c', 'listen_addresses=127.0.0.1', '-c', 'unix_socket_directories=',
  ], { env, stopSignal: 'SIGINT' })
}

async function waitReady(rt, port) {
  return procs.waitFor('PostgreSQL', async () => {
    try { await run(bin(rt, 'pg_isready'), ['-h', '127.0.0.1', '-p', String(port), '-q']); return true } catch { return false }
  }, { name: process.platform === 'win32' ? undefined : 'postgres', timeoutMs: 60000 })
}

/**
 * First-run bootstrap. Idempotent: guarded by a marker file in the data dir.
 * engine false: the project's graph is in a Neo4j — the database holds the data fabric only.
 */
async function bootstrap(rt, dataDir, port, sec, log, { engine = true } = {}) {
  const marker = path.join(dataDir, '.ontology-lite-bootstrap')
  if (fs.existsSync(marker)) return false
  const pw = sec.pgPassword
  log(`CREATE DATABASE ogstudio + EXTENSION ${engine ? 'ontological' : 'og_fabric'}`)
  await psql(rt, port, pw, 'postgres', `SELECT 1`)
  const dbs = await psql(rt, port, pw, 'postgres', `SELECT string_agg(datname, ',') FROM pg_database`)
  if (!dbs.includes(GRAPH_DB)) await psql(rt, port, pw, 'postgres', `CREATE DATABASE ${GRAPH_DB}`)
  await psql(rt, port, pw, GRAPH_DB, engine ? 'CREATE EXTENSION IF NOT EXISTS ontological CASCADE' : 'CREATE EXTENSION IF NOT EXISTS og_fabric')
  await psql(rt, port, pw, GRAPH_DB, 'CREATE EXTENSION IF NOT EXISTS postgres_fdw')
  if (engine) {
    // Same as ontology-studio/scripts/ontological-entrypoint.sh: the graph and the
    // abstract `_Entity` root type Studio expects.
    await psql(rt, port, pw, GRAPH_DB, `SELECT og_create_graph('${GRAPH}')`)
    await psql(rt, port, pw, GRAPH_DB, `SELECT og_create_type('${GRAPH}', '_Entity', 'entity', '{}'::text[], true)
       WHERE NOT EXISTS (SELECT 1 FROM og_catalog.type t JOIN og_catalog.graph g USING (graph_id)
                          WHERE g.name = '${GRAPH}' AND t.name = '_Entity')`)
  }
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
 * Does the installed engine leave datasources to the og_fabric extension? An engine that keeps them
 * itself makes og_catalog.datasource in its install script. Asked of the files, not of the database:
 * a database keeps what it was created with until migrateFabric() moves it.
 */
function engineUsesOgFabric(rt) {
  const ext = extensionDir(rt)
  if (!ext || !fs.existsSync(path.join(ext, 'og_fabric.control'))) return false
  const scripts = engineScripts(rt)
  return scripts.length > 0 && !scripts.some((s) => /CREATE TABLE og_catalog\.datasource\b/.test(s))
}
const extensionDir = (rt) => [path.join(rt.pg, 'share', 'postgresql', 'extension'), path.join(rt.pg, 'share', 'extension')]
  .find((d) => fs.existsSync(path.join(d, 'ontological.control')))
/** The engine's install scripts, as text. */
function engineScripts(rt) {
  const ext = extensionDir(rt)
  return ext ? fs.readdirSync(ext).filter((f) => /^ontological--[\d.]+\.sql$/.test(f)).map((f) => fs.readFileSync(path.join(ext, f), 'utf8')) : []
}

/**
 * Datasource registrations: from the engine's catalog (og_catalog.datasource) to og_fabric's
 * (fabric.datasource), in the same database — resources/migrations/ontological-0006-….sql. Runs at
 * the start of a project whose database is from before the engine gave datasources up, and creates
 * the extension in a new one. What to do is read from the database, so a restored backup is moved too.
 * One transaction: when it fails nothing has changed, the graph and the virtual nodes still work, and
 * the next start tries again — only statements about datasources fail until then.
 */
async function migrateFabric(rt, port, sec, log) {
  if (!engineUsesOgFabric(rt)) return false
  const pw = sec.pgPassword
  const todo = await scalar(rt, port, pw, GRAPH_DB, `SELECT CASE WHEN to_regclass('og_catalog.datasource') IS NOT NULL THEN 'move'
    WHEN NOT EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'og_fabric') THEN 'create' END`)
  if (!todo) return false
  const t0 = Date.now()
  try {
    await psql(rt, port, pw, GRAPH_DB, path.join(rt.resources, 'migrations', 'ontological-0006-datasources-to-og-fabric.sql'), { file: true })
  } catch (e) {
    log(`데이터소스 등록 정보를 og_fabric 으로 옮기지 못했습니다(변경 없음, 다음 시작에 다시 시도): ${e.message}`)
    return false
  }
  if (todo === 'move') {
    const n = await scalar(rt, port, pw, GRAPH_DB, 'SELECT count(*) FROM fabric.datasource')
    log(`데이터소스 등록 정보 ${n}건을 og_fabric 으로 옮겼습니다 (${Date.now() - t0} ms)`)
  }
  return true
}

/**
 * What the engine keeps of a virtual relationship joined by several columns or on a condition: one catalog
 * column and one function, which a database made before engine patch 0027 lacks (ontological-0007-….sql).
 * They are only added. When that fails such relationships are not made, everything else works as before,
 * and the next start tries again.
 */
async function migrateVirtualJoins(rt, port, sec, log) {
  if (!engineScripts(rt).some((s) => /FUNCTION "og_create_virtual_join"/.test(s))) return false
  const todo = await scalar(rt, port, sec.pgPassword, GRAPH_DB, `SELECT NOT EXISTS (SELECT 1 FROM pg_proc WHERE proname = 'og_create_virtual_join')
    OR NOT EXISTS (SELECT 1 FROM pg_attribute WHERE attrelid = 'og_catalog.virtual_rel'::regclass AND attname = 'joins' AND NOT attisdropped)`)
  if (todo !== 't') return false
  const t0 = Date.now()
  try {
    await psql(rt, port, sec.pgPassword, GRAPH_DB, path.join(rt.resources, 'migrations', 'ontological-0007-virtual-joins.sql'), { file: true })
  } catch (e) {
    log(`가상 관계의 복합 키·조건을 저장할 준비를 하지 못했습니다(변경 없음, 다음 시작에 다시 시도): ${e.message}`)
    return false
  }
  log(`가상 관계의 복합 키·조건을 저장할 열과 함수를 추가했습니다 (${Date.now() - t0} ms)`)
  return true
}

/**
 * A project's og_fabric to the version this installation carries. The upgrade scripts only add to it, so
 * a project that could not be upgraded works as before, without what is new; the next start tries again.
 */
async function updateFabric(rt, port, sec, log) {
  const todo = await scalar(rt, port, sec.pgPassword, GRAPH_DB, `SELECT e.extversion || ' → ' || a.default_version
    FROM pg_extension e JOIN pg_available_extensions a ON a.name = e.extname
   WHERE e.extname = 'og_fabric' AND a.default_version <> e.extversion`)
  if (!todo) return false
  const t0 = Date.now()
  try {
    await psql(rt, port, sec.pgPassword, GRAPH_DB, 'ALTER EXTENSION og_fabric UPDATE')
  } catch (e) {
    log(`og_fabric 을 갱신하지 못했습니다(${todo}, 변경 없음, 다음 시작에 다시 시도): ${e.message}`)
    return false
  }
  log(`og_fabric ${todo} (${Date.now() - t0} ms)`)
  return true
}

/**
 * This server's port changed: datasources that read its own sample database follow, in place — the
 * tables, and the virtual nodes and views over them, stay. share_servers() then renames the server
 * after its new connection. False when og_fabric does not hold the registrations.
 */
async function moveFabricPort(rt, port, sec, prev, log) {
  if (await scalar(rt, port, sec.pgPassword, GRAPH_DB, `SELECT to_regclass('fabric.datasource') IS NOT NULL`) !== 't') return false
  await psql(rt, port, sec.pgPassword, GRAPH_DB, `DO $$ DECLARE s text; BEGIN
    FOR s IN SELECT DISTINCT server_name FROM fabric.datasource
              WHERE engine = 'postgres' AND options->>'host' = '127.0.0.1' AND options->>'port' = '${Number(prev)}' AND options->>'database' = '${SAMPLE_DB}' LOOP
      EXECUTE format('ALTER SERVER %I OPTIONS (SET port %L)', s, '${Number(port)}');
      UPDATE fabric.datasource SET options = jsonb_set(options, '{port}', '${Number(port)}') WHERE server_name = s;
    END LOOP;
    PERFORM fabric.share_servers();
  END $$`)
  log(`PostgreSQL 포트가 ${prev} → ${port} 로 바뀌어 예제 데이터소스의 접속 포트를 바꿨습니다`)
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
 * Windows: a child process cannot be sent SIGINT (Node's kill() terminates it), and PostgreSQL
 * would then recover from WAL at the next start. pg_ctl asks for a fast shutdown instead.
 * Elsewhere procs.stop('postgres') sends SIGINT, which is the same fast shutdown.
 */
async function stopFast(rt, dataDir) {
  if (process.platform !== 'win32') return
  await run(bin(rt, 'pg_ctl'), ['stop', '-D', dataDir, '-m', 'fast', '-w', '-t', '20']).catch(() => {})
}

module.exports = { SUPERUSER, GRAPH_DB, GRAPH, SAMPLE_DB, secrets, saveSecrets, scalar, initdb, start, waitReady, bootstrap, engineUsesOgFabric, migrateFabric, migrateVirtualJoins, updateFabric, moveFabricPort, migrateServices, stopFast }
