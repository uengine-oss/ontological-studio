'use strict'
// 그래프 저장소가 Neo4j 인 프로젝트(src/main/graph-store.js): 접속 정보 검사 · 비밀번호 보관 · 앱 질의 제한.
// NEO4J_TEST_URI 와 NEO4J_TEST_PASSWORD(시험용)가 있으면 실제 접속도 확인한다 — 그 데이터베이스에는 쓰지 않는다.
const test = require('node:test')
const assert = require('node:assert')
const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')
const store = require('../src/main/graph-store')
const { createProjects } = require('../src/main/projects')
const { neo4jRefuses, classOf } = require('../src/main/codeapps')

const SECRET = 'do-not-leak-1'
const conn = (o) => ({ uri: 'bolt://10.0.0.5:7687', user: 'neo4j', password: SECRET, database: '', ...o })
const folder = (t) => { const d = fs.mkdtempSync(path.join(os.tmpdir(), 'og-store-')); t.after(() => fs.rmSync(d, { recursive: true, force: true })); return d }

test('접속 정보 — 주소와 데이터베이스 이름을 확인한다', () => {
  assert.strictEqual(store.clean(conn()).database, 'neo4j')
  assert.strictEqual(store.clean(conn({ uri: ' neo4j+s://DB.example.com ' })).uri, 'neo4j+s://db.example.com:7687')
  for (const o of [{ uri: 'localhost:7687' }, { uri: 'http://x:7474' }, { uri: '' }, { uri: 'bolt://a@b:7687' }, { user: '' }, { database: 'system' }, { database: 'a b' }]) {
    assert.throws(() => store.clean(conn(o)), (e) => !e.message.includes(SECRET), JSON.stringify(o))
  }
})

test('프로젝트 — 비밀번호는 프로젝트 폴더에만, 데이터베이스는 프로젝트마다 하나', (t) => {
  const dir = folder(t), projects = createProjects(dir)
  const p = projects.create({ name: '네오', neo4j: store.clean(conn()) })
  assert.deepStrictEqual({ store: p.store, neo4j: p.neo4j }, { store: 'neo4j', neo4j: { uri: 'bolt://10.0.0.5:7687', user: 'neo4j', database: 'neo4j' } })
  assert.ok(!fs.readFileSync(path.join(dir, 'projects.json'), 'utf8').includes(SECRET))
  assert.ok(!JSON.stringify(projects.list()).includes(SECRET))
  const file = path.join(projects.dirOf(p.id), 'secrets.json')
  assert.strictEqual(fs.statSync(file).mode & 0o777, 0o600)
  assert.strictEqual(projects.neo4jPassword(p.id), SECRET)
  assert.throws(() => projects.create({ name: '둘째', neo4j: store.clean(conn()) }), /이미 사용/)
  assert.ok(projects.create({ name: '셋째', neo4j: store.clean(conn({ database: 'other' })) }).id)
  const plain = projects.create({ name: '통합' })
  assert.strictEqual(store.storeOf(plain), null)
  assert.throws(() => projects.update(plain.id, { neo4j: store.clean(conn({ database: 'third' })) }))
  assert.deepStrictEqual(store.storeOf(projects.get(p.id)), { kind: 'neo4j', uri: 'bolt://10.0.0.5:7687', user: 'neo4j', database: 'neo4j' })
})

test('접속 정보 변경 — 저장된 비밀번호는 저장한 주소와 계정에만 보낸다', async (t) => {
  const projects = createProjects(folder(t)), p = projects.create({ name: '네오', neo4j: store.clean(conn()) })
  for (const o of [{ uri: 'bolt://attacker:7687' }, { user: 'other' }]) {
    await assert.rejects(store.requested(projects, { store: 'neo4j', neo4j: conn({ password: '', ...o }) }, projects.get(p.id)), /비밀번호를 다시 입력/)
  }
  assert.strictEqual(await store.requested(projects, {}), null)
  assert.strictEqual(await store.requested(projects, { store: 'ontological' }), null)
  await assert.rejects(store.requested(projects, { store: 'oracle' }))
})

test('앱 질의 — Neo4j 에서 호출할 수 있는 것', () => {
  for (const q of ['MATCH (n) RETURN n', 'CALL db.labels() YIELD label RETURN label', 'MATCH (a) CALL { WITH a MATCH (a)--(b) RETURN count(b) AS n } RETURN n',
    "CALL db.index.fulltext.queryNodes('i', 'x') YIELD node RETURN node", 'CALL apoc.meta.schema() YIELD value RETURN value', "RETURN apoc.text.join(['a'], ',')", "MATCH (n {name: 'CALL dbms.x()'}) RETURN n"]) assert.ok(!neo4jRefuses(q), q)
  for (const q of ['CALL dbms.listConfig()', 'call apoc.load.json("http://x")', 'CALL `dbms`.`listConfig`()', "RETURN apoc.cypher.runFirstColumnSingle('x', {})",
    'RETURN `apoc`.load.json("x")', '\\u0043ALL dbms.x()', 'CALL /* db.labels */ dbms.x()', "RETURN apoc.meta.schema(), apoc.load.json('x')"]) assert.ok(neo4jRefuses(q), q)
})

test('노드의 클래스 — 상위 라벨이 아닌 것', () => {
  const up = new Map([['Pump', ['Resource', 'Equipment']], ['Equipment', ['Resource']]])
  assert.strictEqual(classOf(['Resource', '_Entity', 'Equipment', 'Pump'], up), 'Pump')
  assert.strictEqual(classOf(['Memo', '_Entity'], up), 'Memo')
  assert.strictEqual(classOf(['_Entity'], up), undefined)
})

test('실제 접속 — 버전과 노드 수, 잘못된 비밀번호 안내', { skip: !process.env.NEO4J_TEST_URI && 'NEO4J_TEST_URI 없음' }, async () => {
  const c = store.clean({ uri: process.env.NEO4J_TEST_URI, user: 'neo4j', password: process.env.NEO4J_TEST_PASSWORD })
  const found = await store.check(c)
  assert.match(found.version, /^\d+\.\d+/)
  await assert.rejects(store.check({ ...c, password: SECRET }), (e) => /비밀번호/.test(e.message) && !e.message.includes(SECRET))
})
