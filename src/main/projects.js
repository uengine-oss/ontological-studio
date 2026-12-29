'use strict'
// Projects: each one is a data folder of its own — PostgreSQL cluster (graphs, data sources,
// virtual nodes), Studio's sessions.db (ontologies, conversations, quality), dashboards, code apps,
// releases, kinetic.db (registered systems, plans, audit) and the sandbox. Nothing is shared
// between projects but the app settings, so one project's data never shows in another.
//
//   <root>/projects.json            { active, projects: [{ id, name, description, sample, created_at, store?, neo4j? }] }
//   <root>/                         project 'default' — the data folder of the app before projects
//   <root>/projects/<id>/           every other project
//   <root>/studio.env · settings.json · ports.json · run/ · logs/desktop.log   app-wide
//
// One project runs at a time (the ports are the app's); switching stops the services and boots
// them on the other folder (runtime.js).
//
// `store` says where the project's graph is: absent — Ontological DB in the folder's own PostgreSQL —
// or 'neo4j', with `neo4j: { uri, user, database }`, a Neo4j the user runs (graph-store.js). It is
// chosen when the project is made and stays; the address and account can be changed. The password is
// in the project folder's secrets.json.
const fs = require('fs')
const path = require('path')
const crypto = require('crypto')
const { NEO4J, sameTarget } = require('./graph-store')

const DEFAULT = 'default'
const ID = /^[a-z0-9][a-z0-9-]{0,39}$/

function createProjects(root) {
  const file = path.join(root, 'projects.json')

  function read() {
    let s = null
    try { s = JSON.parse(fs.readFileSync(file, 'utf8')) } catch {}
    if (!s || !Array.isArray(s.projects)) s = { active: DEFAULT, projects: [] }
    // the folder the app used before projects is the default project, always there
    if (!s.projects.some((p) => p.id === DEFAULT)) {
      s.projects.unshift({ id: DEFAULT, name: '기본 프로젝트', description: '', sample: true, created_at: new Date().toISOString() })
    }
    if (!s.projects.some((p) => p.id === s.active)) s.active = DEFAULT
    return s
  }
  function write(s) {
    fs.mkdirSync(root, { recursive: true })
    const tmp = `${file}.tmp`
    fs.writeFileSync(tmp, JSON.stringify(s, null, 2))
    fs.renameSync(tmp, file)
  }

  const dirOf = (id) => (id === DEFAULT ? root : path.join(root, 'projects', id))
  const get = (id) => read().projects.find((p) => p.id === id) || null

  function cleanName(name) {
    const n = String(name || '').replace(/\s+/g, ' ').trim()
    if (!n) throw new Error('프로젝트 이름을 입력하세요.')
    if (n.length > 60) throw new Error('프로젝트 이름은 60자까지입니다.')
    return n
  }

  /** The project already on this Neo4j database, if any: two would mix their graphs. */
  const onSameDatabase = (s, conn, id) => s.projects.find((p) => p.id !== id && p.store === NEO4J && sameTarget(p.neo4j, conn))
  function freeDatabase(s, conn, id) {
    const other = onSameDatabase(s, conn, id)
    if (other) throw new Error(`프로젝트 「${other.name}」 가 이미 사용하는 데이터베이스입니다. 프로젝트마다 다른 데이터베이스를 지정하세요.`)
  }
  function keepPassword(id, password) {
    const f = path.join(dirOf(id), 'secrets.json')
    let sec = {}
    try { sec = JSON.parse(fs.readFileSync(f, 'utf8')) } catch (e) { if (e.code !== 'ENOENT') throw e }
    fs.writeFileSync(f, JSON.stringify({ ...sec, neo4jPassword: password }, null, 2), { mode: 0o600 })
  }
  function neo4jPassword(id) {
    try { return JSON.parse(fs.readFileSync(path.join(dirOf(id), 'secrets.json'), 'utf8')).neo4jPassword || '' } catch { return '' }
  }

  /**
   * A new project (its folder is filled at its first start). `sample`: the sample data sources, systems
   * and ontology. `neo4j`: { uri, user, database, password } as graph-store.js clean() returns it — the graph is there.
   */
  function create({ name, description = '', sample = false, neo4j = null } = {}) {
    const s = read()
    const n = cleanName(name)
    if (neo4j) freeDatabase(s, neo4j)
    if (s.projects.some((p) => p.name === n)) throw new Error(`같은 이름의 프로젝트가 있습니다: ${n}`)
    const slug = n.toLowerCase().normalize('NFKD').replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 24)
    let id
    do id = `${slug || 'p'}-${crypto.randomBytes(3).toString('hex')}`
    while (s.projects.some((p) => p.id === id) || fs.existsSync(dirOf(id)))
    const p = { id, name: n, description: String(description || '').trim().slice(0, 200), sample: !!sample, created_at: new Date().toISOString(),
      ...(neo4j ? { store: NEO4J, neo4j: { uri: neo4j.uri, user: neo4j.user, database: neo4j.database } } : {}) }
    fs.mkdirSync(dirOf(id), { recursive: true })
    if (neo4j) keepPassword(id, neo4j.password)
    s.projects.push(p)
    write(s)
    return p
  }

  /** `neo4j`: another address, account, database or password for a project whose graph is in a Neo4j; it applies at the project's next start. */
  function update(id, { name, description, neo4j } = {}) {
    const s = read()
    const p = s.projects.find((x) => x.id === id)
    if (!p) throw new Error('없는 프로젝트입니다.')
    if (name != null) {
      const n = cleanName(name)
      if (s.projects.some((x) => x.id !== id && x.name === n)) throw new Error(`같은 이름의 프로젝트가 있습니다: ${n}`)
      p.name = n
    }
    if (description != null) p.description = String(description).trim().slice(0, 200)
    if (neo4j) {
      if (p.store !== NEO4J) throw new Error('그래프 저장소는 프로젝트를 만든 뒤에 바꿀 수 없습니다.')
      freeDatabase(s, neo4j, id)
      p.neo4j = { uri: neo4j.uri, user: neo4j.user, database: neo4j.database }
      keepPassword(id, neo4j.password)
    }
    write(s)
    return p
  }

  /** Deletes a project and its whole folder. Not the default one, not the one running. What it wrote to a Neo4j stays there. */
  function remove(id) {
    const s = read()
    if (id === DEFAULT) throw new Error('기본 프로젝트는 지울 수 없습니다.')
    if (id === s.active) throw new Error('지금 열려 있는 프로젝트는 지울 수 없습니다. 다른 프로젝트로 바꾼 뒤 지우세요.')
    if (!ID.test(id) || !s.projects.some((p) => p.id === id)) throw new Error('없는 프로젝트입니다.')
    const dir = dirOf(id)
    if (path.dirname(dir) !== path.join(root, 'projects')) throw new Error('잘못된 프로젝트 경로입니다.')
    fs.rmSync(dir, { recursive: true, force: true })
    s.projects = s.projects.filter((p) => p.id !== id)
    write(s)
  }

  function setActive(id) {
    const s = read()
    if (!s.projects.some((p) => p.id === id)) throw new Error('없는 프로젝트입니다.')
    s.active = id
    write(s)
  }

  /** Projects, each with whether its folder holds a database yet (it does after its first start). */
  function list() {
    const s = read()
    return { active: s.active, projects: s.projects.map((p) => ({ ...p, initialized: fs.existsSync(path.join(dirOf(p.id), 'pgdata')) })) }
  }

  return { root, DEFAULT, list, get, create, update, remove, setActive, dirOf, neo4jPassword, freeDatabase: (conn, id) => freeDatabase(read(), conn, id), active: () => read().active }
}

module.exports = { createProjects, DEFAULT }
