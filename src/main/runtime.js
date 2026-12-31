'use strict'
// The services behind Ontological Studio, without a window: the desktop app (index.js) and
// server mode (src/server/index.js) both boot, switch agents and shut down through this.
// Boot order: PostgreSQL → (first run: bootstrap) → Bolt gateway → portal →
// (first run: fabric seed over Bolt) → Studio backend + MCP → local origin.
// A project whose graph is in a Neo4j (graph-store.js) has no gateway and no portal: PostgreSQL holds
// the data fabric only, and everything that speaks Bolt goes to that Neo4j.
const fs = require('fs')
const path = require('path')
const neo4j = require('neo4j-driver')
const procs = require('./procs')
const ports_ = require('./ports')
const pg = require('./postgres')
const services = require('./services')
const web = require('./web')
const { createBridge } = require('./fabric-bridge')
const { createFabricSql } = require('./fabric-sql')
const { createFabricDirect } = require('./fabric-direct')
const { createMappings } = require('./fabric-mapping')
const { createVirtuals } = require('./fabric-virtual')
const { createLoads } = require('./neo4j-load')
const graphStore = require('./graph-store')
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
 * store:  the project's Neo4j, { uri, user, database } (graph-store.js storeOf); null: Ontological DB
 */
function createRuntime({ rt, dirs: folders, log, hooks = {}, sample = true, store = null }) {
  const dirs = { ...folders, store }
  // the graph Studio builds in: a graph of Ontological DB, or the Neo4j database
  const graph = store ? store.database : pg.GRAPH
  const T0 = Date.now()
  const timings = {}
  const mark = (k) => { timings[k] = Date.now() - T0 }

  const s = {
    phase: 'starting', lastError: null,
    ports: null, driver: null, server: null, handler: null, sec: null,
    fabricDirect: null, // og_fabric itself (fabric-direct.js): the ontologies' mappings
    fabric: null, // the same, for datasource statements too: with a Neo4j there is no Bolt in front of it
    virtuals: null, // virtual nodes made from the ontologies' mappings (fabric-virtual.js), with Ontological DB
    loads: null, // loading source tables into the project's Neo4j (neo4j-load.js)
    neo4jVersion: null,
    agent: null, // who runs Studio's agent turns — services.resolveAgent
    kineticEnv: null, // Studio's KINETIC_* for the bundled kinetic-action (null: studio.env names another)
    kineticUp: false,
    codeapps: null, // code apps (codeapps.js) — their agent runs are stopped at quit
    platformPublish: null, // publishing to Ontologic Platform (platform-publish.js) — a running upload is stopped at quit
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
    const sec = s.sec = pg.secrets(dirs.userData)
    if (kinetic.ensureSecrets(sec)) pg.saveSecrets(dirs.userData, sec)
    const conn = services.graphEndpoint(ports, sec, store)
    if (store) {
      // first of all: without the graph nothing else is of use, and the reason should be the only message
      progress('ontological', `Neo4j 접속 — ${store.uri}`)
      const found = await graphStore.check(conn)
      s.neo4jVersion = found.version; mark('neo4j')
      log(`Neo4j ${found.version} ${found.edition} — ${store.uri}, 데이터베이스 ${store.database}, 노드 ${found.nodes}`)
    }

    progress('postgres', 'PostgreSQL 시작')
    const fresh = await pg.initdb(rt, dirs.dataDir, sec.pgPassword, log)
    pg.start(rt, dirs.dataDir, ports.pg)
    await pg.waitReady(rt, ports.pg); mark('postgres')
    if (fresh || !fs.existsSync(path.join(dirs.dataDir, '.ontology-lite-bootstrap'))) {
      progress('bootstrap', store ? '첫 실행 — 데이터 패브릭과 예제 DB 준비' : '첫 실행 — Ontological 확장과 예제 DB 준비')
      await pg.bootstrap(rt, dirs.dataDir, ports.pg, sec, log, { engine: !store }); mark('bootstrap')
    }
    if (!store) { await pg.migrateFabric(rt, ports.pg, sec, log); await pg.migrateVirtualJoins(rt, ports.pg, sec, log) }
    await pg.updateFabric(rt, ports.pg, sec, log)
    const servicesMigrated = await pg.migrateServices(rt, dirs.dataDir, ports.pg, sec, log)

    const pgModule = require(path.join(rt.portal, 'node_modules', 'pg'))
    s.fabricDirect = createFabricDirect({ pg: pgModule, host: '127.0.0.1', port: ports.pg, database: pg.GRAPH_DB, user: pg.SUPERUSER, password: sec.pgPassword, log })
    if (store) {
      s.fabric = s.fabricDirect
      s.driver = graphStore.connect(conn)
      await graphStore.prepare(s.driver, store.database).catch((e) => { throw graphStore.explain(e, conn) })
    } else {
      progress('ontological', 'Ontological Bolt 게이트웨이 · 포털 시작')
      await Promise.all([services.startBolt(rt, ports), services.startPortal(rt, ports, sec)]); mark('ontological')
      s.driver = neo4j.driver(conn.uri, neo4j.auth.basic(conn.user, conn.password), { maxConnectionPoolSize: 4, disableLosslessIntegers: false })
    }
    const driver = s.driver
    const userEnv = services.readUserEnv(dirs.userEnv)
    const mappings = createMappings(s.fabricDirect)
    if (!store) {
      const off = /^(0|false|no|off)$/i.test(userEnv.FABRIC_MAPPED_NODES || '')
      s.virtuals = createVirtuals({
        engine: s.fabricDirect.engine,
        mappings: off ? { ...mappings, list: async () => [] } : mappings, // off: what was made is dropped
        dropGraph: (g) => s.fabricDirect.query('SELECT og_drop_graph($1)', [g]),
        file: path.join(dirs.dataDir, '.ontology-lite-mapped-nodes.json'), log,
      })
    }
    const without = s.virtuals ? s.virtuals.without : undefined
    await services.repointFabric(rt, ports, sec, driver, log, dirs, without)
    // the services added columns (wms.shipment.priority) the existing foreign tables do not have
    if (servicesMigrated) await services.resetSampleFabric(driver, log, dirs, '예제 업무 DB 가 바뀌어(마이크로서비스 테이블) 예제 데이터소스를 다시 등록합니다', without)
    if (sample && await services.seedFabric(rt, dirs, ports, sec, driver, log, s.fabric)) mark('fabricSeed')

    progress('studio', 'Studio · 키네틱 액션 · 예제 시스템 시작')
    // Studio's SQL features over the fabric (fabric-sql.js) — off unless studio.env says FABRIC_BRIDGE_SQL=true.
    // With a Neo4j they are the only way to a source's rows (no virtual nodes): on unless studio.env says false.
    if (/^(1|true|yes|on)$/i.test(userEnv.FABRIC_BRIDGE_SQL || (store ? 'true' : ''))) {
      if (!sec.fabricSqlPassword) { sec.fabricSqlPassword = require('crypto').randomBytes(18).toString('base64url'); pg.saveSecrets(dirs.userData, sec) }
      s.fabricSql = createFabricSql({ pg: pgModule, host: '127.0.0.1', port: ports.pg, database: pg.GRAPH_DB,
        superuser: pg.SUPERUSER, superPassword: sec.pgPassword, password: sec.fabricSqlPassword, timezone: userEnv.FABRIC_BRIDGE_SQL_TIMEZONE || 'UTC', log })
      log('fabric bridge: SQL 허용 (FABRIC_BRIDGE_SQL) — 읽기 전용 역할 og_fabric_sql')
    }
    if (store) s.loads = createLoads({ driver: () => s.driver, database: store.database, mappings, query: s.fabricDirect.query, each: s.fabricSql ? s.fabricSql.each : null, log })
    const bridge = createBridge(() => s.driver, graph, { sampleGraph: services.SAMPLE_GRAPH, engines: fabricEngines(), sql: s.fabricSql || null, fabric: s.fabric, mappings, virtuals: s.virtuals, loads: s.loads })
    const externalKinetic = !!services.readUserEnv(dirs.userEnv).KINETIC_URL
    // code apps: the ontology app written as code by the CLI agent (src/main/codeapps.js)
    s.codeapps = createCodeApps({
      dir: path.join(dirs.userData, 'codeapps'), driver: () => s.driver, graph, neo4jStore: !!store, webPort: ports.web, backendPort: ports.backend, log,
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
    // publishing this project to Ontologic Platform, by Platform's own publisher (src/main/platform-publish.js).
    // It reads the graph out of Ontological DB; a graph in a Neo4j has no such publisher.
    s.platformPublish = store ? null : createPlatformPublish({ rt, dirs, ports, ready: () => s.phase === 'ready', log })
    const started = await web.start({ port: ports.web, frontend: rt.frontend, ports, graph, store: store ? 'neo4j' : 'ontological', bridge, codeapps: s.codeapps, platformPublish: s.platformPublish,
      kineticOn: () => externalKinetic || s.kineticUp, jwks: () => kinetic.jwks(sec),
      status: () => ({ phase: s.phase, timings, ports, userData: dirs.userData, error: s.lastError, pids: procs.running() }) })
    s.server = started.server; s.handler = started.handler
    // kinetic-action and Studio start side by side: Studio only needs kinetic-action's address
    // and tokens to start, not kinetic-action itself.
    s.kineticEnv = externalKinetic ? null : kinetic.studioEnv(ports, sec)
    const kineticStart = externalKinetic ? Promise.resolve(false) : kinetic.start(rt, dirs, ports, sec, { sample })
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

    if (s.virtuals) s.virtuals.schedule()
    s.phase = 'ready'
    progress('ready', '준비 완료')
    if (hooks.afterReady) { await hooks.afterReady(); mark('uiLoaded') }
    fs.writeFileSync(path.join(dirs.logDir, 'boot-timings.json'), JSON.stringify({ at: new Date().toISOString(), fresh, timings }, null, 2))
    log(`timings ${JSON.stringify(timings)}`)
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
    if (store) throw new Error('이 프로젝트의 그래프는 Neo4j에 있어 Ontological Portal을 사용하지 않습니다.')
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
      graph, ports: s.ports, phase: s.phase,
      store: store ? { kind: 'neo4j', database: store.database, version: s.neo4jVersion } : { kind: 'ontological' },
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
      // a node being made is given a moment; one cut off is recorded as unsure and settled at the next start
      try { if (s.virtuals) await Promise.race([s.virtuals.close(), new Promise((r) => setTimeout(r, 2000))]) } catch {}
      // a load under way stops as if it was cancelled; the rows that were there before stay
      try { if (s.loads) await s.loads.close() } catch {}
      try { if (s.driver) await s.driver.close() } catch {}
      try { if (s.fabricSql) await s.fabricSql.close() } catch {}
      try { if (s.fabricDirect) await Promise.race([s.fabricDirect.close(), new Promise((r) => setTimeout(r, 1000))]) } catch {}
      // Reverse of boot order. PostgreSQL last, with SIGINT (fast shutdown, clean checkpoint).
      await Promise.all([procs.stop('backend', 8000), procs.stop('mcp', 8000), procs.stop('kinetic', 5000),
        ...kinetic.SERVICES.map((n) => procs.stop(n, 5000))])
      await Promise.all([procs.stop('portal', 5000), procs.stop('bolt', 5000)])
      await pg.stopFast(rt, dirs.dataDir) // Windows: pg_ctl (no SIGINT there); a no-op elsewhere
      await procs.stop('postgres', 20000)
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
    state: s, graph, store: store ? 'neo4j' : 'ontological',
    boot, shutdown, fail, switchAgent, translate, info,
    isSwitching: () => switching,
    detectAgentClis: () => services.detectAgentClis(),
    readUserEnv: () => services.readUserEnv(dirs.userEnv),
  }
}

module.exports = { createRuntime, runtimePaths, dataDirs }
