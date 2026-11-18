'use strict'
// Projects: each one is a data folder of its own — PostgreSQL cluster (graphs, data sources,
// virtual nodes), Studio's sessions.db (ontologies, conversations, quality), dashboards, code apps,
// releases, kinetic.db (registered systems, plans, audit) and the sandbox. Nothing is shared
// between projects but the app settings, so one project's data never shows in another.
//
//   <root>/projects.json            { active, projects: [{ id, name, description, sample, created_at }] }
//   <root>/                         project 'default' — the data folder of the app before projects
//   <root>/projects/<id>/           every other project
//   <root>/studio.env · settings.json · ports.json · run/ · logs/desktop.log   app-wide
//
// One project runs at a time (the ports are the app's); switching stops the services and boots
// them on the other folder (runtime.js).
const fs = require('fs')
const path = require('path')
const crypto = require('crypto')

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

  /** A new project (its folder is filled at its first start). `sample`: the sample data sources, systems and ontology. */
  function create({ name, description = '', sample = false } = {}) {
    const s = read()
    const n = cleanName(name)
    if (s.projects.some((p) => p.name === n)) throw new Error(`같은 이름의 프로젝트가 있습니다: ${n}`)
    const slug = n.toLowerCase().normalize('NFKD').replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 24)
    let id
    do id = `${slug || 'p'}-${crypto.randomBytes(3).toString('hex')}`
    while (s.projects.some((p) => p.id === id) || fs.existsSync(dirOf(id)))
    const p = { id, name: n, description: String(description || '').trim().slice(0, 200), sample: !!sample, created_at: new Date().toISOString() }
    fs.mkdirSync(dirOf(id), { recursive: true })
    s.projects.push(p)
    write(s)
    return p
  }

  function update(id, { name, description } = {}) {
    const s = read()
    const p = s.projects.find((x) => x.id === id)
    if (!p) throw new Error('없는 프로젝트입니다.')
    if (name != null) {
      const n = cleanName(name)
      if (s.projects.some((x) => x.id !== id && x.name === n)) throw new Error(`같은 이름의 프로젝트가 있습니다: ${n}`)
      p.name = n
    }
    if (description != null) p.description = String(description).trim().slice(0, 200)
    write(s)
    return p
  }

  /** Deletes a project and its whole folder. Not the default one, not the one running. */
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

  return { root, DEFAULT, list, get, create, update, remove, setActive, dirOf, active: () => read().active }
}

module.exports = { createProjects, DEFAULT }
