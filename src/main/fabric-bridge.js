'use strict'
// data-fabric / text2sql compatible catalog endpoints for Ontology Studio,
// answered from Ontological's built-in data fabric over Bolt — and the
// datasource tab's own endpoints (/fabric/*).
//
// Studio's datasource features were written against two HTTP services
// (data-fabric :8004 over MindsDB, neo4j-text2sql :8020). In this package the
// fabric lives inside Ontological, so the shell answers the *catalog reads*
// those services used to answer, using fabric statements only:
//   SHOW DATASOURCES / SHOW TABLES FROM <ds> / SHOW COLUMNS FROM <ds>.<t> / MATCH (n:<VirtualNode>) …
// No SQL is sent to Ontological's internals (ontological-layering rule).
// text2sql direct-sql is answered by src/main/source-sql.js with the fabric statement
// QUERY FABRIC: one read-only SELECT over the datasources' foreign tables (the fabric's
// own SQL surface), which the engine runs as a role that can read those tables and
// nothing else. MindsDB statements are not offered.
//
// The datasource tab changes the fabric the same way: each write endpoint takes
// a structured body, builds exactly one fabric statement from it (identifiers
// checked, values passed as Bolt parameters), and returns that statement so the
// screen can show what ran. `{"dry": true}` returns the statement without running it.
const crypto = require('crypto')
const { URL } = require('url')
const neo4j = require('neo4j-driver')

function plain(v) {
  if (neo4j.isInt(v)) return v.inSafeRange() ? v.toNumber() : v.toString()
  if (v && typeof v === 'object') {
    if (v.properties && v.labels) return plain(v.properties)
    if (Array.isArray(v)) return v.map(plain)
    if (typeof v.toString === 'function' && v.constructor && /Date|Time|Duration|Point/.test(v.constructor.name)) return v.toString()
    const o = {}; for (const [k, x] of Object.entries(v)) o[k] = plain(x); return o
  }
  return v
}

function typeOf(v) {
  if (v === null || v === undefined) return 'unknown'
  if (typeof v === 'number') return Number.isInteger(v) ? 'integer' : 'numeric'
  if (typeof v === 'boolean') return 'boolean'
  if (/^\d{4}-\d{2}-\d{2}$/.test(String(v))) return 'date'
  return 'text'
}

const bad = (msg, status = 400) => Object.assign(new Error(msg), { status })
const ident = (x, what = 'identifier') => {
  if (typeof x !== 'string' || !/^[A-Za-z_][A-Za-z0-9_]*$/.test(x)) throw bad(`${what} 은(는) 영문·숫자·밑줄만 쓸 수 있고 숫자로 시작할 수 없습니다: ${JSON.stringify(x)}`)
  return x
}
// Datasource names become schema names; the engine takes lower case only.
const dsName = (x) => {
  if (typeof x !== 'string' || !/^[a-z_][a-z0-9_]*$/.test(x)) throw bad(`데이터소스 이름은 영문 소문자·숫자·밑줄만 쓸 수 있고 숫자로 시작할 수 없습니다: ${JSON.stringify(x)}`)
  return x
}
const credentialsKind = (c) => (!c || c === 'inline' ? 'inline' : String(c).split(':')[0])

// Relationship-suggestion options: the keys of resources/relinfer/relinfer.py DEFAULT_OPTIONS
// (test/fabric-suggest.test.js keeps the two lists equal). An unknown key or a value of the wrong kind is a
// 400 — a misspelt option silently ignored would change nothing and look like it did.
const SUGGEST_OPTIONS = {
  min_ratio: 'number', min_matched: 'number', max_checks: 'number', low_card_max: 'number',
  value_only_min_distinct: 'number', top_parents: 'number', include_audit: 'boolean',
}
function suggestOptions(o) {
  if (o === undefined || o === null) return undefined
  if (typeof o !== 'object' || Array.isArray(o)) throw bad('options 는 객체여야 합니다')
  for (const [k, v] of Object.entries(o)) {
    if (!Object.prototype.hasOwnProperty.call(SUGGEST_OPTIONS, k)) throw bad(`알 수 없는 options 키: ${k} (쓸 수 있는 키: ${Object.keys(SUGGEST_OPTIONS).join(', ')})`)
    if (v === null) continue
    if (typeof v !== SUGGEST_OPTIONS[k]) throw bad(`options.${k} 는 ${SUGGEST_OPTIONS[k] === 'number' ? '숫자' : 'true 또는 false'} 여야 합니다: ${JSON.stringify(v)}`)
    if (typeof v === 'number' && (!Number.isFinite(v) || v < 0 || (k === 'min_ratio' ? v > 1 : !Number.isInteger(v)))) throw bad(`options.${k} 값이 범위를 벗어났습니다: ${v}`)
  }
  return o
}

// Ontological's messages arrive wrapped by the driver/Bolt; keep the sentence that matters.
const engineMessage = (e) => String(e && e.message || e).replace(/^.*?(ERROR:\s*)/s, '').replace(/^fabric statement:\s*/, '').trim()

// `graph` is the graph Studio builds ontologies in; virtual types may live in any graph
// (the sample's are in their own, `sampleGraph`), so reads look across graphs and writes
// name theirs with `IN <graph>`.
// `directSqlToken`: a random value made at each start (index.js). The SQL path answers only under
// /k/<token>/… — the address Studio's backend is given as TEXT2SQL_BASE_URL (services.js) — and is a 404
// anywhere else. Without it (tests, a caller that sets none) the path is open as before.
function createBridge(getDriver, graph, { sampleGraph = graph, engines = null, sql = null, keeper = null, inlinePasswords = null, inlineEngines = [], log = () => {}, suggest = null, sourceSql = null, directSqlToken = '' } = {}) {
  async function run(cypher, params = {}, mode = 'READ', g = graph) {
    const s = getDriver().session({ database: g, defaultAccessMode: neo4j.session[mode] })
    try { return (await s.run(cypher, params)).records.map((r) => plain(r.toObject())) } finally { await s.close() }
  }
  const q = (cypher, params, g) => run(cypher, params, 'READ', g)
  async function graphs() {
    return (await q('SHOW GRAPHS')).map((r) => r.graph)
  }
  async function virtualNodes() {
    const out = []
    for (const g of await graphs()) for (const n of await q(`SHOW VIRTUAL NODES IN ${ident(g)}`)) out.push({ ...n, graph: g })
    return out
  }
  async function virtualRelationships() {
    const out = []
    for (const g of await graphs()) for (const r of await q(`SHOW VIRTUAL RELATIONSHIPS IN ${ident(g)}`)) out.push({ ...r, graph: g })
    return out
  }

  async function datasources() {
    return (await q('SHOW DATASOURCES')).map((d) => ({
      name: d.name, engine: d.engine, display_name: d.name, database: d.name, host: d.host, table_count: d.tables,
      // where the source password lives: a keychain or Vault reference, or `inline` (in the database, in clear)
      credentials: d.credentials || 'inline', credentials_kind: credentialsKind(d.credentials),
    }))
  }
  async function credentialRows() {
    try { return await q('SHOW CREDENTIALS') } catch { return [] }
  }
  async function credentialsOverview() {
    const rows = await credentialRows()
    return {
      keeper: keeper ? keeper.status() : { encrypted: false, backend: null, vault: false },
      // what this run's PostgreSQL was started with (ontological.fabric_inline_passwords): refuse = references only
      inline_passwords: inlinePasswords,
      datasources: rows.map((r) => ({ name: r.name, engine: r.engine, user: r.user, host: r.host, credentials: r.credentials, kind: credentialsKind(r.credentials) })),
    }
  }
  async function tables(ds) {
    return (await q(`SHOW TABLES FROM ${ident(ds, '데이터소스 이름')}`)).map((t) => ({
      name: String(t.table).replace(`${ds}.`, ''), schema: ds, column_count: t.columns, virtual_node: t.virtual_node, description: t.virtual_node ? `가상 노드 :${t.virtual_node}` : '',
    }))
  }
  async function sample(ds, table, limit) {
    const t = (await tables(ds)).find((x) => x.name === table)
    if (!t) throw bad(`table ${ds}.${table} not found`, 404)
    if (!t.virtual_node) return rawRows(ds, table, limit)
    // A table can back more than one node type; the first one is enough to read it — in its own graph.
    const node = (await virtualNodes()).find((n) => n.source === `${ds}.${table}`)
    const label = node ? node.node : String(t.virtual_node).split(',')[0].trim()
    const g = node ? node.graph : graph
    const rows = (await q(`MATCH (n:${ident(label)}) RETURN n LIMIT ${Math.max(1, Math.min(200, limit | 0 || 10))}`, {}, g)).map((r) => {
      const o = { ...r.n }; delete o._id; delete o._type; return o
    })
    const columns = rows.length ? Object.keys(rows[0]) : []
    return { columns, rows: rows.map((r) => columns.map((c) => r[c])), virtual_node: label, graph: g }
  }
  // A table no node type reads yet: SHOW ROWS (patches/ontological) reads it as it is — the key for a
  // node type is usually picked after looking at the rows. An engine without SHOW ROWS gets the old note.
  async function rawRows(ds, table, limit) {
    const n = Math.max(1, Math.min(200, limit | 0 || 10))
    let recs
    try {
      recs = await q(`SHOW ROWS FROM ${ident(ds, '데이터소스 이름')}.${ident(table, '테이블 이름')} LIMIT ${n}`)
    } catch (e) {
      if (!/SHOW ROWS|not a fabric statement|expected/i.test(engineMessage(e))) throw e
      return { columns: [], rows: [], note: `${ds}.${table} 에 가상 노드가 없습니다. CREATE VIRTUAL NODE … FROM ${ds}.${table} KEY … 로 노출하면 읽을 수 있습니다.` }
    }
    const rows = recs.map((r) => (typeof r.row === 'string' ? JSON.parse(r.row) : r.row || {}))
    // the source's column order, not jsonb's (which sorts keys by length)
    let columns = []
    try { columns = (await q(`SHOW COLUMNS FROM ${ident(ds)}.${ident(table)}`)).map((c) => c.column) } catch { /* keep row keys */ }
    if (!columns.length && rows.length) columns = Object.keys(rows[0])
    return { columns, rows: rows.map((r) => columns.map((c) => r[c])), virtual_node: null }
  }
  // SHOW COLUMNS is this package's addition to Ontological (patches/ontological). An engine
  // without it still answers for mapped tables, with types guessed from a sample row.
  async function columns(ds, table) {
    try {
      return (await q(`SHOW COLUMNS FROM ${ident(ds, '데이터소스 이름')}.${ident(table, '테이블 이름')}`)).map((c) => ({
        name: c.column, type: c.type, nullable: !!c.nullable, primary_key: !!c.key, description: '',
      }))
    } catch (e) {
      if (!/SHOW COLUMNS|not a fabric statement|expected/i.test(engineMessage(e))) throw e
      const s = await sample(ds, table, 1)
      if (!s.rows.length) return []
      return s.columns.map((c, i) => ({ name: c, type: typeOf(s.rows[0][i]), nullable: true, primary_key: false, description: '' }))
    }
  }
  async function overview() {
    const [ds, gs, nodes, rels] = await Promise.all([datasources(), graphs(), virtualNodes(), virtualRelationships()])
    return { graph, sample_graph: sampleGraph, graphs: gs, datasources: ds, virtual_nodes: nodes, virtual_relationships: rels }
  }
  const graphOf = (b) => ident(b.graph || sampleGraph, '그래프 이름')

  // ── writes: one structured body → one fabric statement ──
  // Engines this package has connectors for (scripts/build-fdw.sh, fdw/og_connectors) and the parameters
  // each takes. timezone: the zone of the source's zone-less date-times (MySQL DATETIME); without it they read as UTC.
  // port null: the engine has no host and port (a file, a cloud account or project).
  const ENGINES = {
    postgres: { port: 5432, schema: 'public', required: ['host', 'database', 'user'], keys: ['host', 'port', 'database', 'schema', 'user', 'password', 'timezone'] },
    // TimescaleDB is PostgreSQL (postgres_fdw); hypertables and continuous aggregates read as tables
    timescaledb: { port: 5432, schema: 'public', required: ['host', 'database', 'user'], keys: ['host', 'port', 'database', 'schema', 'user', 'password', 'timezone'] },
    mysql: { port: 3306, required: ['host', 'database', 'user'], keys: ['host', 'port', 'database', 'user', 'password', 'timezone'] },
    oracle: { port: 1521, required: ['host', 'service', 'schema', 'user'], keys: ['host', 'port', 'service', 'schema', 'user', 'password', 'timezone'] },
    sqlserver: { port: 1433, schema: 'dbo', required: ['host', 'database', 'user'], keys: ['host', 'port', 'database', 'schema', 'user', 'password', 'timezone'] },
    // Databricks SQL warehouse (databricks_fdw): schema is 'catalog.schema', user 'token', password the personal access token
    databricks: { port: 443, required: ['host', 'warehouse_id', 'schema', 'user'], keys: ['host', 'port', 'warehouse_id', 'catalog', 'schema', 'user', 'password'] },
    // og_connectors — database is the file's path on the machine running the data fabric
    sqlite: { port: null, required: ['database'], keys: ['database', 'timezone'] },
    mongodb: { port: 27017, required: ['host', 'database'], keys: ['host', 'port', 'database', 'user', 'password', 'auth_source', 'tls'] },
    influxdb: { port: 8086, required: ['host', 'database'], keys: ['host', 'port', 'database', 'user', 'password', 'ssl', 'tls_verify'] },
    clickhouse: { port: 8123, required: ['host', 'database'], keys: ['host', 'port', 'database', 'user', 'password', 'ssl', 'tls_verify'] },
    // password: a programmatic access token or a PKCS#8 private key (key pair); schema 'SCHEMA' of database, or 'DB.SCHEMA'
    snowflake: { port: null, required: ['account', 'database', 'schema', 'user', 'password'], keys: ['account', 'warehouse', 'database', 'schema', 'role', 'user', 'password', 'timezone'] },
    // password: a service account key (JSON) or an access token
    bigquery: { port: null, required: ['project', 'dataset', 'password'], keys: ['project', 'dataset', 'location', 'billing_project', 'password', 'timezone'] },
    elasticsearch: { port: 9200, required: ['host'], keys: ['host', 'port', 'index', 'user', 'password', 'ssl', 'tls_verify'] },
    opensearch: { port: 9200, required: ['host'], keys: ['host', 'port', 'index', 'user', 'password', 'ssl', 'tls_verify'] },
  }
  const ENGINE_ALIAS = {
    postgres: 'postgres', postgresql: 'postgres', timescaledb: 'timescaledb', timescale: 'timescaledb', mysql: 'mysql', mariadb: 'mysql',
    oracle: 'oracle', sqlserver: 'sqlserver', mssql: 'sqlserver', databricks: 'databricks', sqlite: 'sqlite', mongodb: 'mongodb', mongo: 'mongodb',
    influxdb: 'influxdb', influx: 'influxdb', clickhouse: 'clickhouse', snowflake: 'snowflake', bigquery: 'bigquery',
    elasticsearch: 'elasticsearch', elastic: 'elasticsearch', opensearch: 'opensearch',
  }
  // switches the form sends as true/false; the engine takes them as text
  const FLAGS = new Set(['ssl', 'tls_verify', 'tls'])
  const quote = (v) => `'${String(v).replace(/'/g, "\\'")}'`
  const REFUSE_INLINE = '키체인을 쓸 수 없어 암호를 보관하지 못했습니다. 이 실행은 데이터소스 암호를 참조로만 받습니다 — Vault 참조를 쓰거나 앱을 다시 시작하세요.'
  // Where a new password goes: `b.vault` names a Vault entry (vault:<mount>/<path>#<field>), else the
  // keychain. null: no keeper or no encryption on this machine — the password goes inline.
  function credentialsPlan(name, b) {
    if (typeof b.vault === 'string' && b.vault.trim()) {
      const ref = b.vault.trim().startsWith('vault:') ? b.vault.trim() : `vault:${b.vault.trim()}`
      if (!keeper || !keeper.vault.configured) throw bad('Vault 가 설정되지 않았습니다 — studio.env 에 VAULT_ADDR 와 VAULT_ROLE_ID · VAULT_SECRET_ID (또는 VAULT_TOKEN) 를 넣으세요.')
      return { ref, secret: ref }
    }
    if (!keeper || !keeper.encrypted()) {
      // this run's PostgreSQL takes references only (it started while the keychain worked): say so, do not send it inline
      if (inlinePasswords === 'refuse' && b.password) throw bad(REFUSE_INLINE, 403)
      return null
    }
    return { ref: `keychain:ds/${name}`, secret: String(b.password || '') }
  }
  const statements = {
    createDatasource(b) {
      const name = dsName(b.name)
      const engine = ENGINE_ALIAS[String(b.engine || 'postgres').toLowerCase()]
      if (!engine) throw bad(`지원하는 엔진: ${Object.keys(ENGINES).join(', ')}`)
      // engines whose connector this installation carries (index.js reads the extension files)
      if (engines && !engines.includes(engine)) throw bad(`이 설치에는 ${engine} 커넥터가 없습니다. 지금 쓸 수 있는 엔진: ${engines.join(', ')}`)
      const spec = ENGINES[engine]
      for (const k of spec.required) if (!b[k] || typeof b[k] !== 'string' || !b[k].trim()) throw bad(`${k} 를 입력하세요.`)
      const port = spec.port === null ? null : Number(b.port || spec.port)
      if (port !== null && (!Number.isInteger(port) || port < 1 || port > 65535)) throw bad('포트는 1~65535 사이 정수여야 합니다.')
      // values go as Bolt parameters; only the keys this engine takes, in its order
      const value = (k) => {
        if (k === 'port') return port === null ? undefined : port
        if (k === 'password') return String(b.password || '')
        if (k === 'schema' && !b.schema) return spec.schema
        const v = b[k]
        if (v === undefined || v === null || v === '') return undefined
        if (FLAGS.has(k)) return v === true || v === 'true' ? 'true' : v === false || v === 'false' ? 'false' : undefined
        return String(v).trim()
      }
      const vals = Object.fromEntries(spec.keys.map((k) => [k, value(k)]))
      // The password goes to the keychain (or stays in Vault) and the statement carries a reference;
      // only where neither is possible does it go into the database, as before. No password, no reference.
      const cred = spec.keys.includes('password') && !inlineEngines.includes(engine) && (vals.password || (typeof b.vault === 'string' && b.vault.trim())) ? credentialsPlan(name, b) : null
      const keys = spec.keys.filter((k) => vals[k] !== undefined && vals[k] !== '').filter((k) => !(cred && k === 'password'))
      if (cred) keys.push('credentials')
      const params = Object.fromEntries(keys.map((k) => [k, k === 'port' ? neo4j.int(port) : k === 'credentials' ? cred.ref : vals[k]]))
      const head = `CREATE DATASOURCE ${name} WITH ENGINE = '${engine}', PARAMETERS = `
      const row = { host: vals.host, port, database: vals.database || vals.service, user: vals.user }
      return {
        text: head + `{${keys.map((k) => `${k}: $${k}`).join(', ')}}`,
        params,
        shown: head + `{${keys.map((k) => `${k}: ${k === 'password' ? "'••••'" : k === 'port' ? port : quote(k === 'credentials' ? cred.ref : vals[k])}`).join(', ')}}`,
        // before it runs (CREATE DATASOURCE connects at once): keep the secret, write the connector's file
        before: cred ? async (st) => { st.params.credentials = await keeper.prepare(name, engine, row, cred.secret) } : null,
        after: null,
      }
    },
    async alterCredentials(b) {
      const name = dsName(b.name)
      const row = (await credentialRows()).find((r) => r.name === name)
      if (!row) throw bad(`데이터소스 ${name} 가 없습니다`, 404)
      const user = typeof b.user === 'string' && b.user ? b.user : row.user
      const cred = inlineEngines.includes(row.engine) ? null : credentialsPlan(name, b)
      const head = `ALTER DATASOURCE ${name} SET CREDENTIALS = `
      if (!cred) {
        return { text: head + '{user: $user, password: $password}', params: { user, password: String(b.password || '') }, shown: head + `{user: '${user}', password: '••••'}` }
      }
      return {
        text: head + '{user: $user, credentials: $credentials}',
        params: { user, credentials: cred.ref },
        shown: head + `{user: '${user}', credentials: '${cred.ref}'}`,
        before: async (st) => { st.params.credentials = await keeper.prepare(name, row.engine, { ...row, user }, cred.secret) },
      }
    },
    async dropDatasource(b) {
      const name = ident(b.name, '데이터소스 이름')
      const row = (await credentialRows()).find((r) => r.name === name)
      return {
        text: `DROP DATASOURCE ${name}`,
        after: keeper && row ? async () => keeper.forget(name, row.engine, row.credentials) : null,
      }
    },
    refreshDatasource: (b) => ({ text: `REFRESH DATASOURCE ${ident(b.name, '데이터소스 이름')}` }),
    createVirtualNode(b) {
      const label = ident(b.label, '노드 타입 이름')
      const [ds, table] = String(b.source || '').split('.')
      const key = ident(b.key, 'KEY 컬럼')
      let text = `CREATE VIRTUAL NODE ${label} IN ${graphOf(b)} FROM ${ident(ds, '데이터소스 이름')}.${ident(table, '테이블 이름')} KEY ${key}`
      const props = Array.isArray(b.properties) ? b.properties : []
      if (props.length) {
        const list = props.map((p) => {
          const col = ident(typeof p === 'string' ? p : p.column, '컬럼 이름')
          const as = typeof p === 'object' && p.as && p.as !== col ? ident(p.as, '속성 이름') : ''
          return as ? `${col} AS ${as}` : col
        })
        if (!props.some((p) => (typeof p === 'string' ? p : p.column) === key)) list.unshift(key)
        text += ` PROPERTIES (${list.join(', ')})`
      }
      return { text }
    },
    dropVirtualNode: (b) => ({ text: `DROP VIRTUAL NODE ${ident(b.label, '노드 타입 이름')} IN ${graphOf(b)}` }),
    createVirtualRelationship(b) {
      const f = b.from || {}, t = b.to || {}
      return { text: `CREATE VIRTUAL RELATIONSHIP ${ident(b.name, '관계 이름')} IN ${graphOf(b)} FROM ${ident(f.node, '출발 노드')}(${ident(f.property, '출발 속성')}) TO ${ident(t.node, '도착 노드')}(${ident(t.property, '도착 속성')})` }
    },
    dropVirtualRelationship: (b) => ({ text: `DROP VIRTUAL RELATIONSHIP ${ident(b.name, '관계 이름')} IN ${graphOf(b)}` }),
  }
  async function write(kind, body) {
    const st = await statements[kind](body || {})
    const shown = st.shown || st.text
    if (body && body.dry) return { statement: shown }
    try {
      if (st.before) await st.before(st)
      const rows = await run(st.text, st.params || {}, 'WRITE')
      if (st.after) await st.after().catch((e) => log(`fabric: ${e.message}`))
      return { statement: shown, result: rows[0] ? rows[0].result ?? rows[0] : null }
    } catch (e) {
      // the engine refused it (42501 — e.g. an inline password where only references are allowed): 403, not 422
      const status = e.status || (e.code === 'Neo.ClientError.Security.Forbidden' ? 403 : 422)
      throw Object.assign(bad(e.status ? e.message : engineMessage(e), status), { statement: shown })
    }
  }

  const GET = [
    [/^\/api\/datasources\/?$/, async () => ({ datasources: await datasources() })],
    [/^\/api\/datasources\/([^/]+)\/?$/, async (m) => (await datasources()).find((d) => d.name === m[1]) || Promise.reject(bad('not found', 404))],
    [/^\/api\/datasources\/([^/]+)\/health$/, async (m) => { await tables(m[1]); return { status: 'ok', datasource: m[1] } }],
    [/^\/api\/datasources\/([^/]+)\/schemas$/, async (m) => ({ schemas: [{ name: m[1], description: '', table_count: (await tables(m[1])).length }] })],
    [/^\/api\/datasources\/([^/]+)\/tables$/, async (m) => ({ tables: await tables(m[1]) })],
    [/^\/api\/datasources\/([^/]+)\/tables\/([^/]+)\/schema$/, async (m) => ({ columns: await columns(m[1], m[2]) })],
    [/^\/api\/datasources\/([^/]+)\/tables\/([^/]+)\/sample$/, async (m, u) => sample(m[1], m[2], Number(u.searchParams.get('limit') || 10))],
    [/^\/text2sql\/meta\/tables\/([^/]+)\/columns$/, async (m, u) => ({ columns: await columns(u.searchParams.get('datasource') || '', m[1]) })],
    [/^\/health$/, async () => ({ status: 'ok', engine: 'ontological-fabric' })],
    // what Studio needs to run a query whole on a Databricks warehouse (fabric-sql.js remote())
    [/^\/text2sql\/remote-catalog$/, async () => (sql ? sql.remoteCatalog() : { available: false })],
    // datasource tab
    [/^\/fabric\/overview$/, async () => overview()],
    [/^\/fabric\/engines$/, async () => ({ engines: engines || Object.keys(ENGINES) })],
    [/^\/fabric\/credentials$/, async () => credentialsOverview()],
    [/^\/fabric\/datasources\/([^/]+)\/tables$/, async (m) => ({ tables: await tables(m[1]) })],
    [/^\/fabric\/datasources\/([^/]+)\/tables\/([^/]+)\/columns$/, async (m) => ({ columns: await columns(m[1], m[2]) })],
    [/^\/fabric\/datasources\/([^/]+)\/tables\/([^/]+)\/preview$/, async (m, u) => sample(m[1], m[2], Number(u.searchParams.get('limit') || 20))],
  ]
  const WRITE = [
    ['POST', /^\/fabric\/datasources$/, (m, b) => write('createDatasource', b)],
    ['DELETE', /^\/fabric\/datasources\/([^/]+)$/, (m, b) => write('dropDatasource', { ...b, name: m[1] })],
    ['POST', /^\/fabric\/datasources\/([^/]+)\/refresh$/, (m, b) => write('refreshDatasource', { ...b, name: m[1] })],
    ['POST', /^\/fabric\/datasources\/([^/]+)\/credentials$/, (m, b) => write('alterCredentials', { ...b, name: m[1] })],
    // relationship suggestions: measured by the engine (SHOW COLUMN STATS / SHOW VALUE OVERLAP), judged by
    // resources/relinfer — nothing is created here; the tab creates what the user picks, statement by statement
    ['POST', /^\/fabric\/relationships\/suggest$/, async (m, b) => {
      if (!suggest) throw bad('이 설치에는 관계 제안이 없습니다', 501)
      const names = Array.isArray(b.datasources) ? b.datasources.map((d) => dsName(d)) : []
      const options = suggestOptions(b.options)
      return suggest({ datasources: names, graph: b.graph ? ident(b.graph, '그래프 이름') : null, llm: !!b.llm, sample: Number(b.sample) || 1000, overlap_sample: Number(b.overlap_sample) || 200, ...(options ? { options } : {}) })
    }],
    ['POST', /^\/fabric\/virtual-nodes$/, (m, b) => write('createVirtualNode', b)],
    ['DELETE', /^\/fabric\/virtual-nodes\/([^/]+)$/, (m, b) => write('dropVirtualNode', { ...b, label: m[1] })],
    ['POST', /^\/fabric\/virtual-relationships$/, (m, b) => write('createVirtualRelationship', b)],
    ['DELETE', /^\/fabric\/virtual-relationships\/([^/]+)$/, (m, b) => write('dropVirtualRelationship', { ...b, name: m[1] })],
  ]

  function readBody(req) {
    return new Promise((resolve, reject) => {
      let s = ''
      // stop reading once over: rejecting alone would keep appending the rest of the body
      req.on('data', (c) => { s += c; if (s.length > 1e5) { s = ''; req.destroy(); reject(bad('body too large', 413)) } })
      req.on('end', () => { try { resolve(s ? JSON.parse(s) : {}) } catch { reject(bad('JSON body expected')) } })
      req.on('error', reject)
    })
  }

  // text2sql direct-sql — what Studio's SQL tools send (ontology_query_datasource_sql, entity resolution,
  // quality checks): {sql, datasource, max_sql_seconds} → {status: 'success', columns, rows, row_count,
  // truncated, …}, the shape of neo4j-text2sql's answer. One read-only SELECT over the datasources'
  // foreign tables, run by the engine (QUERY FABRIC over Bolt, src/main/source-sql.js). A refusal or a
  // database error is a 4xx carrying the message (`error_message`); 503 when the path itself is down.
  // Callers on this machine only, only with a JSON body, and not from a web page: a page elsewhere can
  // neither send a JSON POST here without a preflight this server never answers, nor reach it under its
  // own host name — and a page on this origin (an agent-written app under /apps/) is told apart by what
  // every browser adds to a POST (Origin, Sec-Fetch-Site). Studio's backend and MCP send neither.
  // And only under /k/<directSqlToken>/ (see createBridge): another program on this machine that does not
  // know this run's token gets a 404.
  async function directSql(req, res, send) {
    let body = null
    const fail = (e) => {
      const msg = String(e.message || e)
      send(e.status || 502, { status: 'error', sql: body && typeof body.sql === 'string' ? body.sql : null, error_message: msg, error: msg,
        ...(e.code ? { code: e.code } : {}), ...(e.position ? { position: e.position } : {}) })
    }
    if (req.method !== 'POST') return fail(bad('POST 로 보내세요', 405))
    const host = String(req.headers && req.headers.host || '').replace(/:\d+$/, '')
    if (!['127.0.0.1', 'localhost', '[::1]'].includes(host)) return fail(bad('이 컴퓨터 안에서만 부를 수 있습니다', 403))
    if (req.headers.origin || req.headers['sec-fetch-site']) return fail(bad('웹 페이지에서는 부를 수 없습니다 — Studio 의 SQL 도구만 씁니다', 403))
    if (!/^application\/json\b/i.test(String(req.headers['content-type'] || ''))) return fail(bad('content-type: application/json 으로 보내세요', 415))
    if (!sourceSql) return fail(bad('이 설치에는 원천 SQL 경로가 없습니다 — 그래프 질의(Cypher)로 조회하세요', 503))
    // the caller went away (its own deadline): stop the statement rather than finish it for nobody
    const gone = new AbortController()
    if (typeof res.on === 'function') res.on('close', () => { if (!res.writableEnded) gone.abort() })
    try {
      body = await readBody(req)
      let names
      try { names = (await datasources()).map((d) => d.name) } catch (e) { throw bad(`데이터소스 목록을 읽지 못했습니다: ${engineMessage(e)}`, 503) }
      return send(200, await sourceSql.query(body, names, { signal: gone.signal }))
    } catch (e) { return fail(e) }
  }

  const tokenBuf = directSqlToken ? Buffer.from(String(directSqlToken)) : null
  const tokenOk = (raw) => {
    let t
    try { t = decodeURIComponent(raw) } catch { return false }
    const b = Buffer.from(String(t))
    return !!tokenBuf && b.length === tokenBuf.length && crypto.timingSafeEqual(b, tokenBuf)
  }

  return async function handle(req, res, subpath) {
    const send = (code, body) => { res.writeHead(code, { 'content-type': 'application/json; charset=utf-8' }); res.end(JSON.stringify(body)) }
    // /k/<token>/… — the backend's address (TEXT2SQL_BASE_URL); every route answers under it, and only there the SQL path
    let keyed = false
    const k = /^\/k\/([^/?]+)(\/.*)?$/.exec(subpath)
    if (k) {
      if (!tokenOk(k[1])) return send(404, { error: 'no route' })
      keyed = true
      subpath = k[2] || '/'
    }
    const u = new URL(subpath, 'http://bridge')
    const fail = (e) => send(e.status || 502, { error: String(e.message || e), ...(e.statement ? { statement: e.statement } : {}) })
    if (req.method === 'GET') {
      for (const [re, fn] of GET) {
        const m = u.pathname.match(re)
        if (!m) continue
        try { return send(200, await fn(m.map(decodeURIComponent), u)) } catch (e) { return fail(e) }
      }
      return send(404, { error: `no route ${u.pathname}` })
    }
    for (const [method, re, fn] of WRITE) {
      const m = u.pathname.match(re)
      if (!m || method !== req.method) continue
      try {
        const body = await readBody(req)
        if (u.searchParams.get('graph') && !body.graph) body.graph = u.searchParams.get('graph')
        return send(200, await fn(m.map(decodeURIComponent), body))
      } catch (e) { return fail(e) }
    }
    // Studio's SQL tools. studio.env FABRIC_BRIDGE_SQL=true (fabric-sql.js, 0.1.4): read-only SELECT as og_fabric_sql,
    // a Databricks warehouse statement run whole there. Otherwise QUERY FABRIC over Bolt (source-sql.js).
    if (/^\/text2sql\/direct-sql\/?$/.test(u.pathname)) {
      if (tokenBuf && !keyed) return send(404, { error: `no route ${u.pathname}` })
      if (sql && req.method === 'POST') {
        try {
          const b = await readBody(req)
          const seconds = Number(b.max_sql_seconds) || 60
          // `remote`: Databricks SQL for one warehouse, run whole there (Studio translated it)
          const r = b.remote && b.remote.server ? await sql.remote(b.remote.server, b.remote.sql, seconds) : await sql.query(b.sql, b.datasource || '', seconds)
          return send(200, { status: 'success', ...r })
        } catch (e) { return send(e.status === 413 ? 413 : 200, { status: 'error', error_message: engineMessage(e) }) }
      }
      return directSql(req, res, send)
    }
    if (sql && req.method === 'POST' && u.pathname === '/api/query') {
      try {
        const b = await readBody(req)
        return send(200, await sql.statement(b.query))
      } catch (e) { return send(e.status === 501 || e.status === 413 ? e.status : 200, { type: 'error', error: engineMessage(e) }) }
    }
    send(501, { status: 'error', type: 'error', error: '이 경로는 브리지에 없습니다. 원천 데이터는 Ontological 데이터 패브릭의 가상 노드(Cypher)나 text2sql/direct-sql 로 조회하세요.' })
  }
}

module.exports = { createBridge, plain, SUGGEST_OPTIONS }
