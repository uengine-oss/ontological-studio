'use strict'
// 원천 테이블의 행을 프로젝트의 Neo4j에 적재하는 기능 (src/main/neo4j-load.js): 적재 계획 · 관계의 조건 · 값 변환.
// NEO4J_TEST_URI 와 NEO4J_TEST_PASSWORD(시험용)가 있으면 실제 적재도 확인한다 — 이 시험이 만든 노드만 삭제한다.
const test = require('node:test')
const assert = require('node:assert')
const neo4j = require('neo4j-driver')
const { createLoads, plan, relationCondition, kindOf, KINDS, idOf, CONFIRM_ROWS } = require('../src/main/neo4j-load')

const prop = (column, more = {}) => ({ property: column, column, type: 'string', pii: false, ...more })
const cls = (name, table, keys, properties, more = {}) => ({ class: name, datasource: 'src', schema: '', table, keys, label_property: '', conditions: [], properties, ...more })
const rel = (relation, from, to, ...joins) => ({ relation, from, to, joins: joins.map((j) => ({ on: [], condition: '', remark: '', ...j })) })
const table = (name, columns) => ({ schema: 'src', table: name, columns: Object.entries(columns).map(([n, type]) => ({ name: n, type })) })

const DOC = {
  mapping: 'm-test', name: '시험',
  classes: [
    cls('LoadOffice', 'office', ['ofc_id'], [prop('ofc_id'), prop('title', { column: 'ofc_nm' }), prop('tel', { pii: true })], { label_property: 'title' }),
    cls('LoadPort', 'port', ['ne', 'aid'], [prop('ne'), prop('aid'), prop('speed'), prop('opened')]),
    cls('LoadCall', 'call', ['tel'], [prop('tel', { pii: true }), prop('sec')]),
    cls('LoadGone', 'gone', ['id'], [prop('id')]),
  ],
  relations: [
    rel('LOAD_AT', 'LoadPort', 'LoadOffice', { on: [['ofc', 'ofc_id']], condition: "ofc_ty = 'OFC'" }),
    rel('LOAD_NEAR', 'LoadPort', 'LoadOffice', { on: [['ofc', 'ofc_id']] }, { on: [['ofc2', 'ofc_id']] }),
    rel('LOAD_SAME', 'LoadPort', 'LoadPort', { on: [['ne', 'ne'], ['aid', 'aid']] }),
    rel('LOAD_WORDS', 'LoadPort', 'LoadOffice', { on: [['ofc', 'ofc_id']], remark: '앞 6자리만 비교' }),
    rel('LOAD_NONE', 'LoadPort', 'LoadOffice'),
    rel('LOAD_CALLS', 'LoadCall', 'LoadOffice', { on: [['tel', 'tel']] }),
    rel('LOAD_FN', 'LoadPort', 'LoadOffice', { on: [['ofc', 'ofc_id']], condition: 'pg_sleep(9) = 1' }),
  ],
}
const TABLES = {
  LoadOffice: table('office', { ofc_id: 'text', ofc_nm: 'text', tel: 'text' }),
  LoadPort: table('port', { ne: 'text', aid: 'text', speed: 'integer', opened: 'timestamp without time zone', ofc: 'text', ofc2: 'text', ofc_ty: 'text' }),
  LoadCall: table('call', { tel: 'text', sec: 'integer' }),
}

test('적재 계획 — 개인정보 열은 읽지 않고, 적재할 수 없는 것에는 사유가 있다', () => {
  const p = plan(DOC, TABLES), { LoadOffice: office, LoadPort: port } = p.classes
  assert.ok(!/tel/.test(office.sql), office.sql)
  assert.deepStrictEqual(office.props.map((x) => x.property), ['ofc_id', 'title', 'name']) // 화면과 검색에 쓰는 이름
  assert.strictEqual(port.sql, 'SELECT "ne"::text, "aid"::text, "ne", "aid", "speed", "opened" FROM "src"."port"')
  assert.strictEqual(p.classes.LoadCall.reason, 'key_pii')
  assert.strictEqual(p.classes.LoadGone.reason, 'table_missing')
  const why = Object.fromEntries(p.relations.map((r) => [r.relation, r.reason]))
  assert.deepStrictEqual(why, { LOAD_AT: undefined, LOAD_NEAR: undefined, LOAD_SAME: undefined, LOAD_WORDS: 'join_unclear', LOAD_NONE: 'no_join', LOAD_CALLS: 'class_not_loadable', LOAD_FN: 'join_condition' })
  const sql = Object.fromEntries(p.relations.map((r) => [r.relation, r.sql]))
  assert.match(sql.LOAD_AT, /ON f\."ofc" = t\."ofc_id" AND \(f\."ofc_ty" = 'OFC'\) WHERE f\."ne" IS NOT NULL/)
  assert.match(sql.LOAD_NEAR, /f\."ofc" = .* UNION ALL .*f\."ofc2" = /)
  assert.match(sql.LOAD_SAME, /f\."ne" = t\."ne" AND f\."aid" = t\."aid"/)
})

test('적재 계획 — 표에서 이름이 바뀌었거나 사용할 수 없는 이름', () => {
  const one = (c, t) => plan({ mapping: 'm', name: '', classes: [c], relations: [] }, { [c.class]: t }).classes[c.class].reason
  assert.strictEqual(one(cls('A', 'a', ['id'], [prop('id'), prop('lost')]), table('a', { id: 'text' })), 'column_missing')
  assert.strictEqual(one(cls('A', 'a', [], [prop('id')]), table('a', { id: 'text' })), 'no_key')
  assert.strictEqual(one(cls('A', 'a', ['id'], [prop('id'), prop('x', { property: '_load' })]), table('a', { id: 'text', x: 'text' })), 'name')
  assert.strictEqual(one(cls('A', 'a', ['id'], [prop('id'), prop('x', { property: 'a`b' })]), table('a', { id: 'text', x: 'text' })), 'name')
  assert.strictEqual(one(cls('A', 'a', ['ID'], [prop('Id')]), table('a', { id: 'text' })), undefined) // 대소문자만 다르면 같은 열
  // 같은 열의 다른 속성도 개인정보다
  assert.strictEqual(one(cls('A', 'a', ['id'], [prop('id', { property: 'k' }), prop('id', { property: 'secret', pii: true })]), table('a', { id: 'text' })), 'key_pii')
})

test('관계의 조건 — 열과 값의 비교만 받는다', () => {
  const side = (n) => ({ ty: 'f."ty"', no: 't."no"' })[n]
  assert.strictEqual(relationCondition("ty = 'A' and no in (1, 2)", side), "f.\"ty\" = 'A' AND t.\"no\" IN ( 1 , 2 )")
  for (const bad of ["ty = 'A'; DROP TABLE x", 'pg_sleep(1) = 1', 'other = 1', "ty = E'\\x41'", 'pg_catalog.x = 1', "ty = 'A' -- 끝", "ty = 'A' /* */", "ty = $$a$$", '']) assert.strictEqual(relationCondition(bad, side), null, bad)
})

test('값 변환 — 저장할 수 없는 날짜는 비우고, ID 는 원천에서 조회한 행의 ID 와 같다', () => {
  assert.deepStrictEqual(['bigint', 'numeric(12,0)', 'numeric(30,0)', 'numeric(12,2)', 'double precision', 'timestamp with time zone', 'timestamp(6) without time zone', 'date', 'boolean', 'jsonb'].map(kindOf),
    ['int', 'int', 'whole', 'float', 'float', 'zoned', 'local', 'date', 'bool', 'text'])
  assert.ok(neo4j.isInt(KINDS.whole.send('9007199254740993')))
  assert.strictEqual(KINDS.whole.send('99999999999999999999'), 1e20)
  assert.strictEqual(KINDS.date.send('infinity'), undefined)
  assert.strictEqual(KINDS.date.send('12026-01-01'), undefined)
  assert.strictEqual(KINDS.local.send('2026-01-02 03:04:05.6'), '2026-01-02T03:04:05.6')
  assert.strictEqual(KINDS.zoned.send('0044-03-15 00:00:00+00 BC'), undefined)
  assert.strictEqual(idOf('A', ['a|b']), 'A:a|b')
  assert.strictEqual(idOf('A', ['a|b', 'c\\']), 'A:a\\|b|c\\\\')
})

const URI = process.env.NEO4J_TEST_URI
test('실제 적재 — 재적재 · 삭제 · 취소 · 다른 데이터 보존', { skip: !URI && 'NEO4J_TEST_URI 없음' }, async (t) => {
  const driver = neo4j.driver(URI, neo4j.auth.basic('neo4j', process.env.NEO4J_TEST_PASSWORD || ''))
  const cy = async (q, p) => { const s = driver.session(); try { return (await s.run(q, p)).records.map((r) => r.toObject()) } finally { await s.close() } }
  const wipe = () => cy("MATCH (n) WHERE n:_OntologyLoad AND n.mapping = 'm-test' OR n:LoadOffice OR n:LoadPort OR n:LoadBranch DETACH DELETE n")
  t.after(async () => { await wipe(); await driver.close() })
  await wipe()
  const p = plan(DOC, TABLES), src = {}, sqlOf = (r) => p.relations.find((x) => x.relation === r).sql
  let slow = 0, counted = null, doc = DOC, tables = TABLES
  const each = async (text, { signal } = {}, take) => {
    if (/count\(\*\)/.test(text)) { await take([[String(counted ?? src[text.replace('count(*)', '*')] ?? 3)]]); return { rows: 1, read_ms: 0 } }
    const inner = /^SELECT DISTINCT \* FROM \((.*)\) AS pairs\(/s.exec(text) // 처음 적재하는 관계는 원천에서 중복을 제외한다
    const rows = inner ? [...new Map((src[inner[1]] || []).map((r) => [r.join('|'), r])).values()] : src[text] || []
    for (let i = 0; i < rows.length; i += 2) { signal.throwIfAborted(); if (slow) await new Promise((r) => setTimeout(r, slow)); await take(rows.slice(i, i + 2)) }
    return { rows: rows.length, read_ms: 0 }
  }
  const loads = createLoads({ driver: () => driver, database: 'neo4j', each, mappings: { list: async () => [{ mapping: 'm-test', name: '시험' }], document: async () => ({ document: doc }) },
    query: async () => ({ rows: Object.entries(tables).map(([c, x]) => ({ class: c, ...x })) }) })
  const load = async (body = {}) => { await loads.start('m-test', body); for (;;) { const j = loads.progress(); if (j.ended) return j; await new Promise((r) => setTimeout(r, 20)) } }
  const step = (j, n) => j.steps.find((s) => s.name === n)

  src[p.classes.LoadOffice.sql] = [['O1', 'O1', '국사 1', '국사 1'], ['O2', 'O2', '국사 2', '국사 2'], [null, null, '키 없음', '키 없음'], ['O1', 'O1', '중복', '중복'], ['O3', 'O3', '남의 ID', '남의 ID']]
  src[p.classes.LoadPort.sql] = [['N1', '1', 'N1', '1', '100', '2026-01-02 03:04:05'], ['N1', '2', 'N1', '2', null, 'infinity'], ['N2', '1', 'N2', '1', '300', null]]
  src[sqlOf('LOAD_AT')] = [['N1', '1', 'O1'], ['N1', '2', 'O2'], ['N2', '1', 'O9']]
  src[sqlOf('LOAD_NEAR')] = [['N1', '1', 'O1'], ['N1', '1', 'O1'], ['N1', '1', 'O2']] // 두 방법이 같은 쌍을 연결해도 관계는 하나
  await cy("CREATE (:_Entity:LoadOffice {_source_id: 'LoadOffice:O3', ofc_id: 'O3', title: '직접 만든 노드'})")

  let j = await load()
  assert.strictEqual(j.state, 'done', j.error)
  const o = step(j, 'LoadOffice')
  assert.deepStrictEqual([o.rows, o.null_key, o.duplicate, o.conflict], [2, 1, 1, 1])
  assert.deepStrictEqual([step(j, 'LoadPort').rows, step(j, 'LoadPort').bad_date, step(j, 'LOAD_AT').rows, step(j, 'LOAD_AT').no_end, step(j, 'LOAD_NEAR').rows], [3, 1, 2, 1, 2])
  const [{ n }] = await cy("MATCH (n:LoadPort {_source_id: 'LoadPort:N1|1'}) RETURN n")
  assert.deepStrictEqual([n.labels.includes('_Entity'), String(n.properties.speed), n.properties.opened.toString()], [true, '100', '2026-01-02T03:04:05'])
  assert.strictEqual((await cy("MATCH (n:LoadOffice {ofc_id: 'O3'}) RETURN n.title AS t, n._load AS m"))[0].t, '직접 만든 노드')

  // 조회 위치는 적재한 클래스에서만 바꿀 수 있고, 재적재해도 유지된다
  await assert.rejects(loads.read('m-test', 'LoadCall', 'copy'))
  await loads.read('m-test', 'LoadOffice', 'copy')
  src[p.classes.LoadOffice.sql] = [['O1', 'O1', '새 이름', '새 이름']]
  src[sqlOf('LOAD_NEAR')] = [['N1', '1', 'O1']]
  j = await load()
  assert.strictEqual(j.state, 'done', j.error)
  assert.deepStrictEqual((await cy("MATCH (n:LoadOffice) RETURN n.ofc_id + n.title AS x ORDER BY x")).map((r) => r.x), ['O1새 이름', 'O3직접 만든 노드'])
  assert.strictEqual(String((await cy('MATCH (:LoadPort)-[r:LOAD_NEAR]->() RETURN count(r) AS n'))[0].n), '1')
  const seen = (await loads.list()).ontologies[0].classes.find((c) => c.class === 'LoadOffice')
  assert.deepStrictEqual([seen.read, seen.changed, seen.loaded.rows], ['copy', false, 1])

  // 취소하면 이전 적재본이 남는다
  slow = 60
  await loads.start('m-test', { classes: ['LoadPort'], accept: true })
  await assert.rejects(loads.start('m-test'), (e) => e.status === 409)
  await new Promise((r) => setTimeout(r, 90)); loads.cancel()
  while (!loads.progress().ended) await new Promise((r) => setTimeout(r, 20))
  slow = 0
  assert.strictEqual(loads.progress().state, 'cancelled')
  assert.strictEqual(String((await cy('MATCH (n:LoadPort) RETURN count(n) AS n'))[0].n), '3')

  // 적재한 뒤 개인정보로 지정한 속성은 적재본에서 삭제한다
  const speeds = async () => String((await cy('MATCH (n:LoadPort) WHERE n.speed IS NOT NULL RETURN count(n) AS n'))[0].n)
  assert.strictEqual(await speeds(), '2')
  doc = JSON.parse(JSON.stringify(DOC)); doc.classes[1].properties.find((x) => x.property === 'speed').pii = true
  await loads.mapped('m-test')
  assert.strictEqual(await speeds(), '0')
  assert.strictEqual((await loads.list()).ontologies[0].classes.find((c) => c.class === 'LoadPort').changed, true)

  // 클래스 이름을 바꾸어 발행한 뒤 적재하면 옛 이름의 적재본은 남지 않는다
  const renamed = (x) => JSON.parse(JSON.stringify(x).replaceAll('"LoadOffice"', '"LoadBranch"'))
  doc = renamed(DOC); tables = renamed(TABLES)
  assert.deepStrictEqual((await loads.list()).left.map((l) => l.name).sort(), ['LOAD_AT', 'LOAD_NEAR', 'LoadOffice'])
  j = await load({ classes: ['LoadBranch'] })
  assert.strictEqual(j.state, 'done', j.error)
  assert.deepStrictEqual((await loads.list()).left, [])
  assert.deepStrictEqual((await cy('MATCH (n) WHERE n:LoadOffice OR n:LoadBranch RETURN labels(n) AS l, n.title AS t ORDER BY t')).map((r) => [r.l.find((x) => x !== '_Entity'), r.t]), [['LoadBranch', '새 이름'], ['LoadOffice', '직접 만든 노드']])

  // 행이 많거나 셀 수 없으면 확인 없이 시작하지 않는다
  counted = CONFIRM_ROWS + 1
  j = await load()
  assert.deepStrictEqual([j.state, j.code], ['failed', 'confirm'])

  assert.deepStrictEqual(await loads.drop('m-test'), { classes: 2, relations: 3, kept: 0 })
  assert.deepStrictEqual((await cy('MATCH (n) WHERE n:LoadOffice OR n:LoadPort RETURN n.title AS t')).map((r) => r.t), ['직접 만든 노드'])
})
