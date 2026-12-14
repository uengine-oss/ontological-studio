'use strict'
// The services behind Ontological Studio, without a window: the desktop app (index.js) and
// server mode (src/server/index.js) both boot, switch agents and shut down through this.
// Boot order: PostgreSQL → (first run: bootstrap) → Bolt gateway → portal →
// (first run: fabric seed over Bolt) → Studio backend + MCP → local origin.
const fs = require('fs')
const path = require('path')
const neo4j = require('neo4j-driver')
const procs = require('./procs')
const ports_ = require('./ports')
const pg = require('./postgres')
const services = require('./services')
const web = require('./web')
const { createBridge } = require('./fabric-bridge')
const { createSourceSql } = require('./source-sql')
const credentials = require('./credentials')
const { createFabricSql } = require('./fabric-sql')
const kinetic = require('./kinetic')
const nl2cypher = require('./nl2cypher')
const { createCodeApps, parseMapHosts } = require('./codeapps')
// studio.env CODEAPP_MAP_HOSTS → origins; a bad entry is logged once per value, not on every request
let mapHostsSeen = null
function mapHostsOf(value) {
  const r = parseMapHosts(value)
  if (r.rejected.length && mapHostsSeen !== value) {
    mapHostsSeen = value
    console.warn(`CODEAPP_MAP_HOSTS: 주소로 볼 수 없어 뺐습니다 — ${r.rejected.join(', ')} (형식: https://host 또는 https://*.host[:port])`)
  }
  return r.hosts
}
const { createPlatformPublish } = require('./platform-publish')

/** Where the runtime lives: ROOT/runtime/* (built by scripts/build-all.sh) and the resources folder. */
function runtimePaths(ROOT, resources = path.join(ROOT, 'resources')) {
  return {
    root: path.join(ROOT, 'runtime'),
    pg: path.join(ROOT, 'runtime', 'pg'),
    bin: path.join(ROOT, 'runtime', 'bin'),
    portal: path.join(ROOT, 'runtime', 'portal'),
    studioPython: path.join(ROOT, 'runtime', 'studio', 'python'),
    studioApp: path.join(ROOT, 'runtime', 'studio', 'app'),
    // a build elsewhere (scripts/build-frontend.sh FRONTEND_OUT=…) — to try a screen change beside a Studio that is running
    frontend: process.env.ONTOLOGICAL_STUDIO_FRONTEND ? path.resolve(process.env.ONTOLOGICAL_STUDIO_FRONTEND) : path.join(ROOT, 'runtime', 'frontend'),
    resources,
  }
}

/**
 * `userData` is the running project's folder (projects.js); `root` the app's data folder, which
 * keeps what all projects share: studio.env (agent, keys), ports.json (one project runs at a
 * time on the app's ports) and run/ (pid files, so a crashed run's processes are reaped
 * whichever project they belonged to). The default project's folder is the root itself.
 */
function dataDirs(userData, root = userData) {
  return {
    userData, root,
    dataDir: path.join(userData, 'pgdata'),
    logDir: path.join(userData, 'logs'),
    runDir: path.join(root, 'run'),
    sandbox: path.join(userData, 'sandbox'),
    userEnv: path.join(root, 'studio.env'),
    portsFile: path.join(root, 'ports.json'),
  }
}

/**
 * hooks:
 *   onProgress(step, detail)  a boot step started (the desktop shows it on the boot page)
 *   afterReady()              services are up; the desktop waits here for its first page load
 * sample: false for a project made without the sample set — no sample data sources, systems or ontology
 */
// `safeStorage`: Electron's (desktop) — source passwords and the app's secrets are kept encrypted (credentials.js);
// without it (server mode) they stay as before. `secretSource`: a project the desktop app runs in the background
// (src/server/worker.js) has no keychain — the app's main process decrypts its secrets for it ({ get(name) }).
function createRuntime({ rt, dirs, log, hooks = {}, sample = true, safeStorage = null, secretSource = null }) {
  const T0 = Date.now()
  const timings = {}
  const mark = (k) => { timings[k] = Date.now() - T0 }

  const s = {
    phase: 'starting', lastError: null,
    ports: null, driver: null, server: null, handler: null, sec: null,
    agent: null, // who runs Studio's agent turns — services.resolveAgent
    kineticEnv: null, // Studio's KINETIC_* for the bundled kinetic-action (null: studio.env names another)
    kineticUp: false,
    codeapps: null, // code apps (codeapps.js) — their agent runs are stopped at quit
    platformPublish: null, // publishing to Ontologic Platform (platform-publish.js) — a running upload is stopped at quit
    keeper: null, // credentials keeper: source passwords and the app's own secrets (credentials.js)
    inlinePasswords: 'allow', // ontological.fabric_inline_passwords this run's PostgreSQL started with
    sourceSql: null, // text2sql direct-sql: read-only SELECT over the datasources' foreign tables (QUERY FABRIC, source-sql.js)
  }

  procs.init(dirs)

  function progress(step, detail) {
    s.phase = step
    log(`[${step}] ${detail || ''}`)
    if (hooks.onProgress) hooks.onProgress(step, detail)
  }

  function ensureUserEnv() {
    if (fs.existsSync(dirs.userEnv)) return
    fs.copyFileSync(path.join(rt.resources, 'studio.env.example'), dirs.userEnv)
    fs.chmodSync(dirs.userEnv, 0o600)
  }

  async function boot() {
    fs.mkdirSync(dirs.userData, { recursive: true })
    ensureUserEnv()
    await procs.reapOrphans(rt.root, log)
    const saved = fs.existsSync(dirs.portsFile) ? JSON.parse(fs.readFileSync(dirs.portsFile, 'utf8')) : {}
    const ports = s.ports = await ports_.allocate(saved)
    fs.writeFileSync(dirs.portsFile, JSON.stringify(ports, null, 2))
    log(`ports ${JSON.stringify(ports)}`)
    const keeper = s.keeper = credentials.createKeeper({ userData: dirs.userData, safeStorage, env: services.readUserEnv(dirs.userEnv), log, remote: secretSource })
    await keeper.ready() // the app's own secrets, through secretSource when this process has no keychain
    const sec = s.sec = pg.secrets(dirs.userData, keeper)
    if (kinetic.ensureSecrets(sec)) pg.saveSecrets(dirs.userData, sec, keeper)
    log(`credentials: ${keeper.encrypted() ? keeper.backend() : secretSource ? `${keeper.backend()} (앱이 풀어 줌)` : '암호화 저장소 없음 — 비밀값이 파일에 평문으로 남습니다'}${keeper.vault.configured ? ' · Vault ' + keeper.vault.addr : ''}`)

    progress('postgres', 'PostgreSQL 시작')
    const fresh = await pg.initdb(rt, dirs.dataDir, sec.pgPassword, log)
    keeper.clear() // a hard-killed run leaves its files; write them afresh below
    // the Windows build carries oracle_fdw's own release, which has no password_file option
    // (scripts/win/build-windows.sh): Oracle datasources there keep their password inline, as in 0.1.4
    const inlineEngines = process.platform === 'win32' ? ['oracle'] : []
    // every datasource this app makes carries a reference when the keeper can encrypt — then the engine refuses an
    // inline password from anywhere else too (the portal, a Bolt client): ontological.fabric_inline_passwords
    s.inlinePasswords = pg.inlinePasswordsFor(keeper, { inlineEngines })
    log(`credentials: 데이터소스 암호 직접 넣기 ${s.inlinePasswords === 'refuse' ? '거절(참조만)' : '허용 — 키체인을 쓸 수 없어 암호가 DB 에 평문으로 남습니다'} (ontological.fabric_inline_passwords=${s.inlinePasswords})`)
    pg.start(rt, dirs.dataDir, ports.pg, keeper.dir, { inlinePasswords: s.inlinePasswords })
    await pg.waitReady(rt, ports.pg); mark('postgres')
    if (fresh || !fs.existsSync(path.join(dirs.dataDir, '.ontology-lite-bootstrap'))) {
      progress('bootstrap', '첫 실행 — Ontological 확장과 예제 DB 준비')
      await pg.bootstrap(rt, dirs.dataDir, ports.pg, sec, log); mark('bootstrap')
    }
    const servicesMigrated = await pg.migrateServices(rt, dirs.dataDir, ports.pg, sec, log)

    progress('ontological', 'Ontological Bolt 게이트웨이 · 포털 시작')
    await Promise.all([services.startBolt(rt, ports, services.readUserEnv(dirs.userEnv)), services.startPortal(rt, ports, sec)]); mark('ontological')
    // 8: up to 4 of them may be source queries waiting on a source (source-sql.js), and the rest of the app's
    // Bolt work (catalog reads, the datasource tab, code apps) must not queue behind those
    s.driver = neo4j.driver(`bolt://127.0.0.1:${ports.bolt}`, neo4j.auth.basic(pg.SUPERUSER, sec.pgPassword), { maxConnectionPoolSize: 8, disableLosslessIntegers: false })
    const driver = s.driver
    await credentialsAtStart()
    await services.repointFabric(ports, sec, driver, log, dirs)
    // the services added columns (wms.shipment.priority) the existing foreign tables do not have
    if (servicesMigrated) await services.resetSampleFabric(driver, log, dirs, '예제 업무 DB 가 바뀌어(마이크로서비스 테이블) 예제 데이터소스를 다시 등록합니다')
    if (sample && await services.seedFabric(rt, dirs, ports, sec, driver, log, keeper)) mark('fabricSeed')

    progress('studio', 'Studio · 키네틱 액션 · 예제 시스템 시작')
    // Studio's SQL features over the fabric — off unless studio.env says FABRIC_BRIDGE_SQL=true (fabric-sql.js)
    const userEnv = services.readUserEnv(dirs.userEnv)
    if (/^(1|true|yes|on)$/i.test(userEnv.FABRIC_BRIDGE_SQL || '')) {
      if (!sec.fabricSqlPassword) { sec.fabricSqlPassword = require('crypto').randomBytes(18).toString('base64url'); pg.saveSecrets(dirs.userData, sec, keeper) }
      s.fabricSql = createFabricSql({ pg: require(path.join(rt.portal, 'node_modules', 'pg')), host: '127.0.0.1', port: ports.pg, database: pg.GRAPH_DB,
        superuser: pg.SUPERUSER, superPassword: sec.pgPassword, password: sec.fabricSqlPassword, timezone: userEnv.FABRIC_BRIDGE_SQL_TIMEZONE || 'UTC', log })
      log('fabric bridge: SQL 허용 (FABRIC_BRIDGE_SQL) — 읽기 전용 역할 og_fabric_sql')
    }
    // Otherwise Studio's SQL tools read the datasources' foreign tables through the engine: QUERY FABRIC over Bolt, run
    // there as a read-only role (studio.env: SOURCE_SQL_TIMEOUT_SECONDS, default 60 · SOURCE_SQL_MAX_ROWS, default 1000)
    s.sourceSql = createSourceSql({
      getDriver: () => s.driver, log,
      timeoutSec: Number(userEnv.SOURCE_SQL_TIMEOUT_SECONDS) > 0 ? Number(userEnv.SOURCE_SQL_TIMEOUT_SECONDS) : undefined,
      maxRows: Number(userEnv.SOURCE_SQL_MAX_ROWS) > 0 ? Math.floor(Number(userEnv.SOURCE_SQL_MAX_ROWS)) : undefined,
    })
    // the SQL path answers only under this run's token, which only Studio's backend is given (TEXT2SQL_BASE_URL)
    const directSqlToken = require('crypto').randomBytes(24).toString('base64url')
    services.setBridgeToken(directSqlToken)
    const bridge = createBridge(() => s.driver, pg.GRAPH, {
      sampleGraph: services.SAMPLE_GRAPH, engines: fabricEngines(), sql: s.fabricSql || null,
      keeper, inlinePasswords: s.inlinePasswords, inlineEngines, log, sourceSql: s.sourceSql, directSqlToken,
      // relationship suggestions: resources/relinfer (the pinned robo-data-catalog copy) over Bolt fabric statements
      suggest: async (body) => JSON.parse(await services.runStudioScript(rt, dirs, s.ports, s.sec, s.kineticEnv,
        path.join(rt.resources, 'relinfer', 'suggest.py'), log, JSON.stringify(body))),
    })
    const externalKinetic = !!services.readUserEnv(dirs.userEnv).KINETIC_URL
    // code apps: the ontology app written as code by the CLI agent (src/main/codeapps.js)
    s.codeapps = createCodeApps({
      dir: path.join(dirs.userData, 'codeapps'), driver: () => s.driver, graph: pg.GRAPH, webPort: ports.web, backendPort: ports.backend, log,
      runtimeDir: path.join(rt.resources, 'codeapp', 'runtime'), templateDir: path.join(rt.resources, 'codeapp', 'template'),
      rulesFile: path.join(rt.resources, 'codeapp', 'AGENTS.md'),
      spawnTurn: () => services.spawnStudioScript(rt, dirs, ports, sec, s.kineticEnv, path.join(rt.resources, 'code_app_turn.py')),
      // the identity act-mode Agents plan as (the chat agent's) — a plan they made is executed as its author
      kineticAgent: () => {
        const e = s.kineticEnv || services.readUserEnv(dirs.userEnv)
        return e.KINETIC_URL && e.KINETIC_AGENT_TOKEN ? { url: e.KINETIC_URL, token: e.KINETIC_AGENT_TOKEN } : null
      },
      // map servers an app may load tiles from (studio.env CODEAPP_MAP_HOSTS) — read per request, so an edit applies without a restart
      mapHosts: () => mapHostsOf(services.readUserEnv(dirs.userEnv).CODEAPP_MAP_HOSTS),
    })
    // publishing this project to Ontologic Platform, by Platform's own publisher (src/main/platform-publish.js)
    s.platformPublish = createPlatformPublish({ rt, dirs, ports, ready: () => s.phase === 'ready', log })
    const started = await web.start({ port: ports.web, frontend: rt.frontend, ports, graph: pg.GRAPH, bridge, codeapps: s.codeapps, platformPublish: s.platformPublish,
      kineticOn: () => externalKinetic || s.kineticUp, jwks: () => kinetic.jwks(sec),
      status: () => ({ phase: s.phase, timings, ports, userData: dirs.userData, error: s.lastError, pids: procs.running() }) })
    s.server = started.server; s.handler = started.handler
    // kinetic-action and Studio start side by side: Studio only needs kinetic-action's address
    // and tokens to start, not kinetic-action itself.
    s.kineticEnv = externalKinetic ? null : kinetic.studioEnv(ports, sec)
    const kineticStart = externalKinetic ? Promise.resolve(false) : kinetic.start(rt, dirs, ports, sec, { superuser: pg.SUPERUSER, graph: pg.GRAPH, sample })
      .then(async () => {
        if (sample) {
          await kinetic.repointSystems(ports, sec, log)
          await kinetic.registerSystems(ports, sec, log)
        }
        s.kineticUp = true; mark('kinetic')
        return true
      })
      .catch((e) => { log(`kinetic-action 을 시작하지 못했습니다 — 액션 없이 계속합니다: ${e.message}`); return false })
    s.agent = await services.startStudio(rt, dirs, ports, sec, s.kineticEnv); mark('studio')
    logAgent()
    if (sample && await kineticStart) await seedSampleOntology()

    s.phase = 'ready'
    progress('ready', '준비 완료')
    if (hooks.afterReady) { await hooks.afterReady(); mark('uiLoaded') }
    fs.writeFileSync(path.join(dirs.logDir, 'boot-timings.json'), JSON.stringify({ at: new Date().toISOString(), fresh, timings }, null, 2))
    log(`timings ${JSON.stringify(timings)}`)
  }

  /**
   * The connectors' password files, from the keychain or Vault (SHOW CREDENTIALS says which and
   * where). Datasources that still keep their password in the user mapping — made before
   * references existed — are moved to the keychain once, and the mapping table is rewritten.
   */
  async function credentialsAtStart() {
    const keeper = s.keeper
    const session = s.driver.session({ database: pg.GRAPH })
    try {
      let rows
      try { rows = (await session.run('SHOW CREDENTIALS')).records.map((r) => r.toObject()) } catch (e) {
        log(`credentials: SHOW CREDENTIALS 실패 — 엔진이 참조를 모르는 판입니다 (${e.message})`); return
      }
      const r = await keeper.materialize(rows)
      log(`credentials: 파일 ${r.written.length} · DB 평문 ${r.inline.length} · 실패 ${r.failed.length}`)
      if (!r.inline.length || !keeper.encrypted()) return
      // by datasource: since 0.1.4 servers are shared per connection (og_src_<hash>), see pg.inlineMappings
      const maps = await pg.inlineMappings(rt, s.ports.pg, s.sec.pgPassword)
      let moved = 0
      for (const row of rows.filter((x) => r.inline.includes(x.name))) {
        const m = maps.find((x) => x.datasource === row.name)
        if (!m || !m.password) continue
        const ref = await keeper.prepare(row.name, row.engine, { ...row, user: m.user || row.user }, m.password)
        await session.run(`ALTER DATASOURCE ${row.name} SET CREDENTIALS = {credentials: $ref}`, { ref })
        moved++
      }
      if (moved) {
        await pg.scrubMappings(rt, s.ports.pg, s.sec.pgPassword)
        log(`credentials: DB 에 평문으로 있던 데이터소스 암호 ${moved}개를 ${keeper.backend()} 로 옮겼습니다`)
      }
    } catch (e) {
      log(`credentials: ${e.message}`)
    } finally { await session.close() }
  }

  /**
   * First run: the sample ontology 「공급망 운영 (예제)」 with its actions and golden commands,
   * made by Studio's own code (resources/sample/seed_ontology.py) once kinetic-action and the
   * sample systems are up. A failure is logged and retried at the next start; the app still opens.
   */
  async function seedSampleOntology() {
    const marker = path.join(dirs.dataDir, '.ontology-lite-sample-ontology')
    if (fs.existsSync(marker)) return
    progress('studio', '예제 온톨로지 · 액션 준비 (첫 실행)')
    try {
      const out = await services.runStudioScript(rt, dirs, s.ports, s.sec, s.kineticEnv, path.join(rt.resources, 'sample', 'seed_ontology.py'), log)
      log(`예제 온톨로지: ${out.trim().split('\n').pop()}`)
      fs.writeFileSync(marker, new Date().toISOString())
      mark('sampleOntology')
    } catch (e) {
      log(`예제 온톨로지를 만들지 못했습니다(다음 시작에 다시 시도): ${e.message}`)
    }
  }

  /** Data fabric engines this installation can connect to: those whose FDW extension is installed. */
  function fabricEngines() {
    const dirs_ = [path.join(rt.pg, 'share', 'postgresql', 'extension'), path.join(rt.pg, 'share', 'extension')]
    const has = (ext) => dirs_.some((d) => fs.existsSync(path.join(d, `${ext}.control`)))
    // og_connectors is one extension with a wrapper per source (fdw/og_connectors)
    const og = 'og_connectors'
    // MySQL and SQL Server: mysql_fdw / tds_fdw where built (macOS, Linux), else og_connectors' own (Windows)
    return Object.entries({
      postgres: ['postgres_fdw'], timescaledb: ['postgres_fdw'], mysql: ['mysql_fdw', og], oracle: ['oracle_fdw'], sqlserver: ['tds_fdw', og],
      databricks: ['databricks_fdw'], sqlite: [og], mongodb: [og], influxdb: [og], clickhouse: [og], snowflake: [og], bigquery: [og],
      elasticsearch: [og], opensearch: [og],
    }).filter(([, exts]) => exts.some(has)).map(([e]) => e)
  }

  function logAgent() {
    const a = s.agent
    log(`에이전트: ${a.label} (AGENT_BACKEND=${a.backend}${a.backend === 'cliagents' ? `, ${a.agentId}` : ''})${a.note ? ' — ' + a.note : ''}`)
  }

  /**
   * Write the agent choice to studio.env and restart only Studio's two processes — the agent
   * backend is read once at start-up (the backend keeps one agent per mode). PostgreSQL, Bolt
   * and the portal keep running. Returns false when a switch could not start now.
   */
  let switching = false
  async function switchAgent(choice) {
    if (switching || s.phase !== 'ready') return false
    switching = true
    try {
      services.updateUserEnv(dirs.userEnv, choice === 'deepagents'
        ? { AGENT_BACKEND: 'deepagents' }
        : { AGENT_BACKEND: 'cliagents', EXTERNAL_AGENT_ID: choice })
      progress('studio', '에이전트를 바꾸어 Studio 를 다시 시작합니다')
      await Promise.all([procs.stop('backend', 8000), procs.stop('mcp', 8000)])
      s.agent = await services.startStudio(rt, dirs, s.ports, s.sec, s.kineticEnv)
      logAgent()
      s.phase = 'ready'
      progress('ready', '준비 완료')
      return true
    } catch (e) {
      s.lastError = String(e && e.message || e)
      log(`agent switch failed: ${s.lastError}`)
      return false
    } finally {
      switching = false
    }
  }

  /** Ontological portal: natural language → Cypher, through the CLI agent (nl2cypher.js). */
  async function translate(req) {
    if (s.phase !== 'ready') throw new Error('아직 시작하는 중입니다.')
    const t0 = Date.now()
    try {
      const out = await nl2cypher.translate(req, {
        ports: s.ports, driver: () => s.driver, agent: () => s.agent,
        runAgent: (system, user) => services.runStudioScript(rt, dirs, s.ports, s.sec, s.kineticEnv, path.join(rt.resources, 'agent_turn.py'), log, JSON.stringify({ system, user })),
      })
      log(`nl2cypher ${req.graph}: ${Date.now() - t0} ms${out.repaired ? ' (고침 1회)' : ''}${out.error ? ' — 실패: ' + out.error.slice(0, 120) : ''}`)
      return out
    } catch (e) {
      log(`nl2cypher 실패: ${e.message}`)
      throw new Error(e.message)
    }
  }

  function info(version) {
    const env = services.readUserEnv(dirs.userEnv)
    const a = s.agent || services.resolveAgent(env)
    return {
      graph: pg.GRAPH, ports: s.ports, phase: s.phase,
      agent: { backend: a.backend, agentId: a.agentId, label: a.label, ready: a.ready, note: a.note },
      llmConfigured: a.ready,
      kineticConfigured: s.kineticUp || !!env.KINETIC_URL,
      version,
    }
  }

  let stopping = null
  async function shutdown() {
    if (stopping) return stopping
    stopping = (async () => {
      log('shutdown')
      try { if (s.codeapps) s.codeapps.stopAll() } catch {}
      try { if (s.platformPublish) s.platformPublish.stopAll() } catch {}
      // the next project's runtime listens on the same port (project switch): drop open keep-alives too
      try { if (s.server) { s.server.close(); s.server.closeAllConnections() } } catch {}
      try { if (s.driver) await s.driver.close() } catch {}
      try { if (s.fabricSql) await s.fabricSql.close() } catch {}
      try { if (s.sourceSql) await s.sourceSql.close() } catch {}
      // Reverse of boot order. PostgreSQL last, with SIGINT (fast shutdown, clean checkpoint).
      await Promise.all([procs.stop('backend', 8000), procs.stop('mcp', 8000), procs.stop('kinetic', 5000),
        ...kinetic.SERVICES.map((n) => procs.stop(n, 5000))])
      await Promise.all([procs.stop('portal', 5000), procs.stop('bolt', 5000)])
      await pg.stopFast(rt, dirs.dataDir) // Windows: pg_ctl (no SIGINT there); a no-op elsewhere
      await procs.stop('postgres', 20000)
      try { if (s.keeper) s.keeper.clear() } catch {} // the connectors' files are only for while it runs
      log('all stopped')
    })()
    return stopping
  }

  function fail(err) {
    s.lastError = String(err && err.stack || err)
    s.phase = 'error'
    log(`BOOT FAILED: ${s.lastError}`)
  }

  return {
    state: s, graph: pg.GRAPH,
    boot, shutdown, fail, switchAgent, translate, info,
    isSwitching: () => switching,
    detectAgentClis: () => services.detectAgentClis(),
    readUserEnv: () => services.readUserEnv(dirs.userEnv),
  }
}

module.exports = { createRuntime, runtimePaths, dataDirs }
