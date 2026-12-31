'use strict'
// Where a project's graph lives. A project picks it when it is made (projects.js) and keeps it:
//   ontological  Ontological DB inside this package (the default) — PostgreSQL with the engine, the
//                Bolt gateway and the portal; datasources and virtual nodes are in the graph itself.
//   neo4j        a Neo4j the user runs. Studio only connects to it. The data fabric stays in this
//                package's PostgreSQL, as the og_fabric extension without the graph engine, and the
//                bridge asks it for datasources directly (fabric-bridge.js); classes bound to a source
//                are read with SQL. There is no virtual node, portal or point-in-time query.
// Both speak Bolt, so what runs on the graph (Studio, kinetic-action, code apps) is the same code.
//
// The address, account and database name are in projects.json; the password is in the project
// folder's secrets.json (0600) and never in an answer or a log line.
const diagnostics = require('node:diagnostics_channel')
const neo4j = require('neo4j-driver')

const ONTOLOGICAL = 'ontological'
const NEO4J = 'neo4j'
/** CREATE VECTOR INDEX (document chunks, entity search) is 5.15's. */
const MIN_VERSION = [5, 15]
const CONNECT_MS = 8000
const SCHEMES = new Set(['bolt', 'bolt+s', 'bolt+ssc', 'neo4j', 'neo4j+s', 'neo4j+ssc'])
/** Labels Studio writes: instances, document chunks and the published registry (ontology/graph_store.py has the same list). */
const STUDIO_LABELS = ['_Entity', 'Document', 'Chunk', '_OntologyModel', '_OntologyClass', '_OntologyBinding', '_OntologyBehavior', '_OntologyRelationship', '_OntologyLoad']

const bad = (message, code) => Object.assign(new Error(message), { status: 400, ...(code ? { code } : {}) })

/** What a person typed → { uri, user, database } + password; throws what to correct. */
function clean({ uri, user, password, database } = {}) {
  const text = String(uri || '').trim()
  if (!text) throw bad('Neo4j 주소를 입력하세요. 예: bolt://neo4j.example.com:7687')
  const m = text.match(/^([a-z0-9+]+):\/\/(.*)$/i)
  if (!m || !SCHEMES.has(m[1].toLowerCase())) throw bad('Neo4j 주소는 bolt:// 또는 neo4j:// 로 시작해야 합니다(암호화 접속: bolt+s://, neo4j+s://).')
  const scheme = m[1].toLowerCase()
  let u
  try { u = new URL(`http://${m[2]}`) } catch { throw bad('Neo4j 주소의 형식이 올바르지 않습니다. 예: bolt://neo4j.example.com:7687') }
  if (u.username || u.password) throw bad('계정과 비밀번호는 주소가 아니라 해당 입력란에 입력하세요.')
  if ((u.pathname && u.pathname !== '/') || u.search || u.hash || !u.hostname) throw bad('Neo4j 주소에는 호스트와 포트만 입력하세요. 데이터베이스 이름은 별도 입력란에 입력합니다.')
  // new URL('http://h:80') drops the port as http's default
  const port = u.port || (/:80\/?$/.test(m[2]) ? '80' : '7687')
  const db = String(database || '').trim() || 'neo4j'
  if (!/^[A-Za-z][A-Za-z0-9.-]{2,62}$/.test(db)) throw bad('데이터베이스 이름은 영문자로 시작하고 영문·숫자·점·붙임표로 된 3~63자여야 합니다.')
  if (db.toLowerCase() === 'system') throw bad('system 데이터베이스에는 데이터를 저장할 수 없습니다.')
  const account = String(user || '').trim()
  if (!account) throw bad('Neo4j 계정을 입력하세요.')
  if (!password) throw bad('Neo4j 비밀번호를 입력하세요.')
  return { uri: `${scheme}://${u.hostname.toLowerCase()}:${port}`, user: account, database: db.toLowerCase(), password: String(password) }
}

/** Two projects on one database would mix their graphs — the scheme and account do not tell them apart. */
const sameTarget = (a, b) => !!a && !!b && a.uri.replace(/^[^:]+:/, '') === b.uri.replace(/^[^:]+:/, '') && a.database === b.database

// The driver writes a message in pieces of 1400 bytes and leaves the socket's delay on: the last piece waits for the
// acknowledgement of the one before, 40 ms for every statement with more than a few parameters (neo4j-load.js).
let prompt = false
function connect(conn, options = {}) {
  if (!prompt) { prompt = true; diagnostics.subscribe('net.client.socket', ({ socket }) => socket.setNoDelay(true)) }
  return neo4j.driver(conn.uri, neo4j.auth.basic(conn.user, conn.password), {
    maxConnectionPoolSize: 8, connectionTimeout: CONNECT_MS, connectionAcquisitionTimeout: CONNECT_MS + 2000,
    maxTransactionRetryTime: 2000, disableLosslessIntegers: false, userAgent: 'ontological-studio', ...options,
  })
}

/** A driver error as something the person can act on. The server's own text follows when it adds anything. */
function explain(e, conn) {
  const code = String((e && e.code) || '')
  const text = String((e && e.message) || e).split('\n')[0].slice(0, 300)
  const say = (m, extra = false) => Object.assign(bad(extra ? `${m} (${text})` : m), { neo4jCode: code })
  if (/Unauthorized/.test(code)) return say('Neo4j 계정 또는 비밀번호가 올바르지 않습니다.')
  if (/AuthenticationRateLimit/.test(code)) return say('로그인 실패가 반복되어 Neo4j가 접속을 잠시 제한했습니다. 잠시 후 다시 시도하세요.')
  if (/CredentialsExpired/.test(code)) return say('Neo4j 계정의 초기 비밀번호를 변경한 뒤 접속하세요.')
  if (/DatabaseNotFound/.test(code)) return say(`Neo4j에 「${conn.database}」 데이터베이스가 없습니다.`)
  if (/DatabaseUnavailable/.test(code)) return say(`「${conn.database}」 데이터베이스가 실행 중이 아닙니다.`)
  if (/Forbidden|AccessMode/.test(code)) return say('이 계정에는 데이터를 저장할 권한이 없습니다.', true)
  if (/ServiceUnavailable|SessionExpired/.test(code) || /ECONN|ENOTFOUND|EAI_AGAIN|ETIMEDOUT|timed? ?out/i.test(text)) {
    const tls = /\+s/.test(conn.uri) ? ' 암호화 접속(+s)을 지원하는 서버인지도 확인하세요.'
      : /^neo4j:/.test(conn.uri) ? ' 단일 서버이면 bolt:// 주소를 사용하세요.' : ''
    return say(`Neo4j 서버에 접속하지 못했습니다: ${conn.uri} — 주소, 포트, 방화벽, 서버 실행 여부를 확인하세요.${tls}`)
  }
  return say('Neo4j 확인 중 오류가 발생했습니다.', true)
}

const int = (v) => (neo4j.isInt(v) ? v.toNumber() : Number(v))

/**
 * Connects, and says what a project needs to know before it uses this database:
 * { version, edition, apoc, nodes, studioNodes, models, notes }. Throws (explain) when Studio cannot work with it:
 * unreachable, wrong account, no such database, too old, or no right to write. Nothing is written —
 * the write is tried in a transaction that is rolled back.
 */
async function check(conn) {
  const driver = connect(conn, { maxConnectionPoolSize: 2 })
  const database = conn.database
  const read = async (q, params) => {
    const s = driver.session({ database, defaultAccessMode: neo4j.session.READ })
    try { return (await s.run(q, params)).records.map((r) => r.toObject()) } finally { await s.close() }
  }
  try {
    await driver.verifyConnectivity({ database })
    const [server] = await read("CALL dbms.components() YIELD name, versions, edition WITH * WHERE name = 'Neo4j Kernel' RETURN versions[0] AS version, edition")
    if (!server) throw bad('Neo4j 서버가 아닙니다.')
    const [major, minor] = String(server.version).split('.').map(Number)
    if (major < MIN_VERSION[0] || (major === MIN_VERSION[0] && minor < MIN_VERSION[1])) {
      throw bad(`Neo4j ${MIN_VERSION.join('.')} 이상이 필요합니다(현재 ${server.version}).`)
    }
    const apoc = await read("SHOW PROCEDURES YIELD name WHERE name = 'apoc.meta.schema' RETURN count(*) AS n").then((r) => int(r[0].n) > 0, () => null)
    const nodes = int((await read('MATCH (n) RETURN count(n) AS n'))[0].n)
    let studioNodes = 0
    for (const l of nodes ? STUDIO_LABELS : []) studioNodes += int((await read(`MATCH (n:\`${l}\`) RETURN count(n) AS n`))[0].n)
    const models = nodes ? (await read('MATCH (m:_OntologyModel) RETURN m.name AS name ORDER BY name LIMIT 20')).map((r) => r.name) : []
    const s = driver.session({ database })
    try {
      const tx = await s.beginTransaction()
      try { await tx.run('CREATE (n:_Entity {_source_id: $id})', { id: 'ontological-studio:connection-check' }) } finally { await tx.rollback() }
    } finally { await s.close() }
    const notes = []
    if (studioNodes) notes.push(`이 데이터베이스에 Studio가 저장한 노드 ${studioNodes}개가 있습니다${models.length ? `(온톨로지: ${models.join(', ')})` : ''}. 이 프로젝트가 이어서 사용합니다.`)
    if (nodes > studioNodes) notes.push(`이 데이터베이스에 다른 용도의 노드 ${nodes - studioNodes}개가 있습니다. Studio는 이 노드를 삭제하지 않지만, 라벨이 같은 노드는 온톨로지 조회 결과에 포함될 수 있습니다.`)
    if (apoc === false) notes.push('APOC가 설치되어 있지 않습니다. Studio의 기능은 APOC 없이 동작합니다.')
    return { version: String(server.version), edition: String(server.edition || ''), apoc, nodes, studioNodes, models, notes }
  } catch (e) {
    throw e.status === 400 ? e : explain(e, conn)
  } finally { await driver.close().catch(() => {}) }
}

/**
 * Before Studio starts on a Neo4j: the lookups every ingest makes (MERGE on _source_id, by name) have
 * an index. Ontological DB indexes these itself. Idempotent.
 */
async function prepare(driver, database) {
  const s = driver.session({ database })
  try {
    await (await s.run('CREATE INDEX ontology_entity_source_id IF NOT EXISTS FOR (n:_Entity) ON (n._source_id)')).summary
    await (await s.run('CREATE INDEX ontology_entity_name IF NOT EXISTS FOR (n:_Entity) ON (n.name)')).summary
  } finally { await s.close() }
}

/**
 * What a request to make or change a project says about its store, checked against the server:
 *   store 'ontological' or nothing  → null
 *   store 'neo4j'                   → { conn, found } — conn for projects.create/update, found from check()
 * `project`: the one being changed; an empty password keeps the saved one. A database that already
 * holds data needs `accept` — the person has seen what is in it (found.notes).
 */
async function requested(projects, { store, neo4j: input, accept }, project = null) {
  if (!store || store === ONTOLOGICAL) return null
  if (store !== NEO4J) throw bad('그래프 저장소는 Ontological DB 또는 Neo4j 중에서 선택하세요.')
  const typed = input || {}
  if (project && !typed.password) {
    // the saved password goes only to the server it was saved for
    if (!project.neo4j || String(typed.uri || '').trim() !== project.neo4j.uri || String(typed.user || '').trim() !== project.neo4j.user) {
      throw bad('주소나 계정을 변경하려면 비밀번호를 다시 입력하세요.')
    }
    typed.password = projects.neo4jPassword(project.id)
  }
  const conn = clean(typed)
  projects.freeDatabase(conn, project && project.id)
  const found = await check(conn)
  const same = project && sameTarget(project.neo4j, conn)
  if (found.nodes && !accept && !same) throw bad(found.notes.join(' '), 'store_in_use')
  return { conn, found }
}

/** The store of a project (projects.js) as the runtime uses it; null: Ontological DB in this package. */
const storeOf = (project) => (project && project.store === NEO4J && project.neo4j ? { kind: NEO4J, ...project.neo4j } : null)

module.exports = { ONTOLOGICAL, NEO4J, STUDIO_LABELS, MIN_VERSION, clean, sameTarget, connect, explain, check, prepare, requested, storeOf }
