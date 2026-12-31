'use strict'
// Virtual nodes made from an ontology's mapping (src/main/fabric-virtual.js): what is made, what is
// left out and why, and that only what differs is touched. The engine is a stand-in here; the real one
// is exercised by hand (docs/plan-fabric-split-neo4j.ko.md §10-5).
const test = require('node:test')
const assert = require('node:assert')
const fs = require('fs'), os = require('os'), path = require('path')
const { createVirtuals, plan, conditionSql, joinTerms, graphOf } = require('../src/main/fabric-virtual')

const cls = (name, keys, props, more = {}) => ({ class: name, datasource: 'net', schema: 'net', table: 'tb_' + name.toLowerCase(), keys, label_property: '', conditions: [],
  properties: props.map((p) => (typeof p === 'string' ? { property: p, column: p.toUpperCase(), type: 'string', pii: false } : { type: 'string', pii: false, ...p })), ...more })
const rel = (relation, from, to, ...joins) => ({ relation, from, to, joins: joins.map((j) => (Array.isArray(j) ? { on: j, condition: '', remark: '' } : { condition: '', remark: '', ...j })) })
const doc = (classes, relations = [], id = 'ab-12') => ({ format: 1, mapping: id, name: '통신', revision: '1.0', classes, relations })
const at = (d) => Object.fromEntries(d.classes.map((c) => [c.class, { schema: c.schema, table: c.table }]))
const reasons = (p) => Object.fromEntries(p.skipped.map((s) => [s.name, s.reason]))

test('노드 — 단일 키는 테이블에서, 복합 키와 조건은 질의로', () => {
  const d = doc([
    cls('Node', ['ID'], ['id', 'name']),
    cls('Port', ['EQP_ID', 'PORT_NO'], [{ property: '포트번호', column: 'PORT_NO' }, 'eqp_id']),
    cls('Rule', ['ID'], ['id'], { conditions: [{ column: 'USE_YN', op: '=', value: "Y'" }] }),
  ])
  const p = plan(d, at(d))
  assert.equal(p.graph, 'src_ab_12')
  assert.equal(p.nodes.Node.statement, 'CREATE VIRTUAL NODE "Node" IN "src_ab_12" FROM "net"."tb_node" KEY "ID" PROPERTIES ("ID" AS "id", "NAME" AS "name")')
  assert.equal(p.nodes.Port.statement, 'CREATE VIRTUAL NODE "Port" IN "src_ab_12" KEY row_key AS SELECT "PORT_NO" AS "포트번호", "EQP_ID" AS "eqp_id", jsonb_build_array("EQP_ID", "PORT_NO")::text AS row_key FROM "net"."tb_port"')
  assert.match(p.nodes.Rule.statement, / WHERE "USE_YN" = 'Y'''$/)
  assert.deepEqual(p.skipped, [])
})

test('노드 — 만들지 않는 경우와 사유', () => {
  const d = doc([
    cls('Gone', ['ID'], ['id']), cls('NoKey', [], ['id']), cls('Secret', ['SSN'], [{ property: 'ssn', column: 'SSN', pii: true }, 'name']),
    cls('Odd', ['ID'], [{ property: 'a"b', column: 'ID' }]), cls('Cond', ['ID'], ['id'], { conditions: [{ column: 'X', op: '~', value: '1' }] }),
    cls('Empty', ['ID'], []), cls('Person', ['ID'], ['id', { property: 'phone', column: 'PHONE', pii: true }]),
  ])
  const p = plan(d, { ...at(d), Gone: null })
  assert.deepEqual(reasons(p), { Gone: 'table_missing', NoKey: 'no_key', Secret: 'key_pii', Odd: 'name', Cond: 'condition', Empty: 'no_property' })
  assert.deepEqual(Object.keys(p.nodes), ['Person'])
  assert.doesNotMatch(p.nodes.Person.statement, /phone/i)
})

test('관계 — 열과 조건으로 완전히 표현되는 것만', () => {
  const d = doc([cls('A', ['ID'], ['id', 'ref', 'other']), cls('B', ['ID'], ['id', { property: 'phone', column: 'PHONE', pii: true }]), cls('Gone', ['ID'], ['id'])], [
    rel('OK', 'A', 'B', [['REF', 'ID']]), rel('TWO', 'A', 'B', [['REF', 'ID'], ['OTHER', 'ID']]), rel('OR', 'A', 'B', [['REF', 'ID']], [['OTHER', 'ID']]),
    rel('COND', 'A', 'B', { on: [['REF', 'ID']], condition: "T='B'" }), rel('NOTE', 'A', 'B', { on: [['REF', 'ID']], remark: 'transform: …' }), rel('NONE', 'A', 'B'),
    rel('TWICE', 'A', 'B', [['REF', 'ID']]), rel('TWICE', 'B', 'A', [['ID', 'REF']]), rel('LOST', 'A', 'Gone', [['REF', 'ID']]), rel('PII', 'A', 'B', [['REF', 'PHONE']]), rel('A', 'A', 'B', [['REF', 'ID']]),
  ])
  const p = plan(d, { ...at(d), Gone: null })
  assert.deepEqual(Object.keys(p.rels), ['OK', 'TWO', 'OR'])
  assert.match(p.rels.TWO.statement, / FROM "A"\("ref", "other"\) TO "B"\("id", "id"\)$/)
  assert.match(p.rels.OR.statement, / FROM "A"\("ref"\) TO "B"\("id"\) OR FROM "A"\("other"\) TO "B"\("id"\)$/)
  assert.equal(p.rels.OK.statement, 'CREATE VIRTUAL RELATIONSHIP "OK" IN "src_ab_12" FROM "A"("ref") TO "B"("id")')
  assert.deepEqual(p.skipped.filter((s) => s.kind === 'relation').map((s) => `${s.name.split(' ')[0]} ${s.reason}`),
    ['COND join_condition', 'NOTE join_unclear', 'NONE no_join', 'TWICE name_repeated', 'TWICE name_repeated', 'LOST class_not_made', 'PII column_not_property', 'A name_is_class'])
})

test('관계의 조건 — 어느 쪽 열인지 정해지는 것만', () => {
  const d = doc([cls('Cable', ['ID'], ['id', 'end_id', 'end_ty', 'cd', 'ref', { property: 'memo', column: 'MEMO', pii: true }]), cls('Code', ['CD'], ['cd', 'grp_cd', 'id'])], [
    ['FROM_SIDE', [['END_ID', 'CD']], "END_TY='OFC'"], ['TO_SIDE', [['REF', 'CD']], "(GRP_CD = 'O''K') AND (REF IS NOT NULL)"], ['BOTH_JOINS', [['CD', 'ID']], 'CD <> 3'],
    ['BOTH', [['REF', 'GRP_CD']], "ID='1'"], ['NOWHERE', [['REF', 'CD']], "NOPE='1'"], ['HIDDEN', [['REF', 'CD']], "MEMO='1'"], ['OTHER_FORM', [['REF', 'CD']], "END_TY='A' OR END_TY='B'"], ['CALL', [['REF', 'CD']], "upper(REF)='A'"],
  ].map(([n, on, condition]) => rel(n, 'Cable', 'Code', { on, condition })))
  const p = plan(d, at(d))
  assert.deepEqual(Object.fromEntries(Object.entries(p.rels).map(([n, x]) => [n, x.statement.split(' IN "src_ab_12" ')[1]])), {
    FROM_SIDE: 'FROM "Cable"("end_id") WHERE "end_ty" = \'OFC\' TO "Code"("cd")',
    TO_SIDE: 'FROM "Cable"("ref") WHERE "ref" IS NOT NULL TO "Code"("cd") WHERE "grp_cd" = \'O\'\'K\'',
    BOTH_JOINS: 'FROM "Cable"("cd") WHERE "cd" <> \'3\' TO "Code"("id")',
  })
  assert.deepEqual(reasons(p), Object.fromEntries([['BOTH', 'join_condition'], ['NOWHERE', 'join_condition'], ['HIDDEN', 'column_not_property'], ['OTHER_FORM', 'join_condition'], ['CALL', 'join_condition']].map(([n, r]) => [`${n} (Cable → Code)`, r])))
  assert.deepEqual(joinTerms(''), [])
  for (const bad of ["A='1' AND", "A='1' B='2'", "A='1", 'A=B', "A='1'; DROP", "A LIKE 'x'"]) assert.equal(joinTerms(bad), null, bad)
})

test('조건 — 값은 정해진 형식만 SQL 로 쓴다', () => {
  const c = (op, value, value_type) => conditionSql({ column: 'C', op, value, value_type })
  assert.equal(c('=', 'a'), `"C" = 'a'`)
  assert.equal(c('=', 5), `"C" = '5'`)
  assert.equal(c('>=', '5', 'integer'), '"C" >= 5')
  assert.equal(c('in', ['a', "b'"]), `"C" IN ('a', 'b''')`)
  assert.equal(c('between', [1, 2], 'number'), '"C" BETWEEN 1 AND 2')
  assert.equal(c('is  not null'), '"C" IS NOT NULL')
  for (const bad of [c('=', '1; DROP', 'integer'), c('=', null), c('IN', []), c('BETWEEN', [1]), c('=', { a: 1 }), c('=', 'a\\'), c('OR 1=1 --', 'a'), conditionSql({ column: 'a"b', op: '=', value: 1 })]) assert.equal(bad, null)
})

/** Just enough of the engine: graphs of nodes and relationships, and refusals. */
function stand(docs) {
  const graphs = { ontology: { nodes: {}, rels: {} } }, ran = [], refuse = new Set(), cut = new Set()
  const file = path.join(fs.mkdtempSync(path.join(os.tmpdir(), 'fv-')), 'made.json')
  const names = (s) => [...s.matchAll(/"([^"]+)"/g)].map((m) => m[1])
  const say = {}, run = async (s) => {
    if (/^SHOW GRAPHS/.test(s)) return Object.entries(graphs).map(([graph, g]) => ({ graph, types: Object.keys(g.nodes).length + Object.keys(g.rels).length }))
    const [a, b] = names(s)
    if (/^SHOW VIRTUAL NODES/.test(s)) return Object.keys(graphs[a].nodes).map((node) => ({ node }))
    if (/^SHOW VIRTUAL REL/.test(s)) return Object.keys(graphs[a].rels).map((relationship) => ({ relationship }))
    ran.push(s.split(/ IN | AS SELECT/)[0].replace(/"/g, ''))
    if (/^CREATE GRAPH/.test(s)) { graphs[a] = { nodes: {}, rels: {} }; return [] }
    if (refuse.has(a)) throw Object.assign(new Error('refused ' + a), { code: 'XX000' })
    const kind = /RELATIONSHIP/.test(s) ? 'rels' : 'nodes'
    if (/^DROP/.test(s)) { if (!graphs[b][kind][a]) throw new Error('does not exist'); delete graphs[b][kind][a]; return [] }
    graphs[b][kind][a] = s
    if (cut.delete(a)) throw Object.assign(new Error('connection lost'), { code: '57P01' })
    return []
  }
  const mappings = { list: async () => Object.keys(docs).map((mapping) => ({ mapping })), document: async (k) => ({ document: docs[k] }), relations: async (k) => at(docs[k]) }
  const dropped = [], make = () => createVirtuals({ engine: async (s) => ({ rows: await run(s), notices: say[names(s)[0]] || [] }), mappings, file, dropGraph: async (g) => { dropped.push(g); delete graphs[g] } })
  return { run, mappings, graphs, ran, say, refuse, cut, make, dropped, took: () => ran.splice(0), file }
}
const two = () => doc([cls('A', ['ID'], ['id', 'ref']), cls('B', ['ID'], ['id'], { datasource: 'erp' })], [rel('R', 'A', 'B', [['REF', 'ID']])], 'm')

test('맞추기 — 처음에 만들고, 같으면 아무것도 하지 않고, 바뀐 것만 다시 만든다', async () => {
  const docs = { m: two() }, e = stand(docs), v = e.make()
  await v.schedule()
  assert.deepEqual(e.took(), ['CREATE GRAPH src_m', 'CREATE VIRTUAL NODE A', 'CREATE VIRTUAL NODE B', 'CREATE VIRTUAL RELATIONSHIP R'])
  assert.deepEqual([v.isMade('src_m'), v.isMade('ontology'), v.made().src_m.nodes, v.made().src_m.rels], [true, false, 2, 1])
  await e.make().schedule() // the next start
  assert.deepEqual(e.took(), [])
  docs.m.classes[1].properties.push({ property: 'x', column: 'X', type: 'string', pii: false })
  await v.schedule()
  assert.deepEqual(e.took(), ['DROP VIRTUAL RELATIONSHIP R', 'DROP VIRTUAL NODE B', 'CREATE VIRTUAL NODE B', 'CREATE VIRTUAL RELATIONSHIP R'])
  delete e.graphs.src_m // a restored database
  await v.schedule()
  assert.equal(e.took().length, 4)
  assert.equal(fs.statSync(e.file).mode & 0o777, 0o600)
})

test('진행 상태 — 만드는 동안만 있고, 중단되면 다음에 이어서 만들 때까지 표시한다', async () => {
  const docs = { m: two() }, e = stand(docs), idle = { working: null, failed: [] }
  let v; const seen = [], make = () => { const x = createVirtuals({ engine: async (s) => { seen.push(x.progress().working); return { rows: await e.run(s), notices: [] } }, mappings: e.mappings, file: e.file }); return x }
  v = make(); assert.deepEqual(v.progress(), idle)
  e.cut.add('B'); await v.schedule() // the connection is lost at the second of three
  assert.deepEqual(seen.filter(Boolean).map((w) => `${w.name} ${w.done}/${w.total}`), ['통신 0/3', '통신 0/3', '통신 1/3'])
  assert.deepEqual(v.progress(), { working: null, failed: ['통신'] })
  seen.length = 0; v = make(); assert.deepEqual(v.progress().failed, ['통신']) // the next start
  await v.schedule()
  assert.deepEqual([seen.filter(Boolean).at(-1).done, v.progress()], [2, idle])
  seen.length = 0; await v.schedule()
  assert.deepEqual(seen.filter(Boolean), []) // nothing to make: nothing to say
})

test('맞추기 — 온톨로지가 없어지면 만든 것만 삭제한다', async () => {
  const docs = { m: two() }, e = stand(docs), v = e.make()
  await v.schedule()
  e.graphs.src_m.nodes.Mine = 'by hand'; delete docs.m
  await v.schedule()
  assert.deepEqual([Object.keys(e.graphs.src_m.nodes), e.dropped, v.made()], [['Mine'], [], {}])
  docs.m = two(); delete e.graphs.src_m; await v.schedule(); delete docs.m; await v.schedule()
  assert.deepEqual(e.dropped, ['src_m'])
})

test('맞추기 — 거부된 것은 사유를 남기고, 연결이 끊긴 것은 다음에 확인한다', async () => {
  const e = stand({ m: two() }), v = e.make()
  e.refuse.add('B'); await v.schedule()
  assert.deepEqual(v.made().src_m.skipped.map((s) => [s.name, s.reason]), [['B', 'refused'], ['R', 'class_not_made']])
  e.refuse.clear(); e.cut.add('B'); e.took(); await v.schedule() // B is made, but the answer is lost
  assert.ok(JSON.parse(fs.readFileSync(e.file)).m.nodes.B.pending)
  e.took(); const w = e.make(); await w.schedule()
  assert.deepEqual(e.took(), ['DROP VIRTUAL NODE B', 'CREATE VIRTUAL NODE B', 'CREATE VIRTUAL RELATIONSHIP R'])
  assert.deepEqual(w.made().src_m.skipped, [])
})

test('맞추기 — 원천에서 확인한 결과를 남긴다', async () => {
  const e = stand({ m: two() }), v = e.make()
  e.say.R = ['virtual relationship A.ref -[R]-> B.id was created, but whether it joins any rows could not be checked: canceling statement due to statement timeout']
  await v.schedule()
  assert.deepEqual([v.made().src_m.rels, v.made().src_m.notes], [1, [{ name: 'R', note: 'not_checked' }]])
  e.took(); await v.schedule()
  assert.deepEqual(e.took(), [], '확인하지 못한 것을 시작할 때마다 다시 만들지 않는다')
})

test('데이터소스 작업 — 그 데이터소스의 노드만 비우고 실행하며, 그 사이에 다시 만들지 않는다', async () => {
  const e = stand({ m: two() }), v = e.make()
  await v.schedule(); e.took()
  const p = v.without('erp', async () => { await new Promise((r) => setTimeout(r, 20)); e.ran.push('WORK'); return 7 })
  v.schedule()
  assert.equal(await p, 7)
  await v.idle()
  // asked for in the meantime: made again, but only after the work
  assert.deepEqual(e.took(), ['DROP VIRTUAL RELATIONSHIP R', 'DROP VIRTUAL NODE B', 'WORK', 'CREATE VIRTUAL NODE B', 'CREATE VIRTUAL RELATIONSHIP R'])
  assert.deepEqual(Object.keys(e.graphs.src_m.nodes).sort(), ['A', 'B'])
  await assert.rejects(v.without('erp', async () => { throw new Error('still read') }), /still read/)
  await v.schedule()
  assert.deepEqual(Object.keys(e.graphs.src_m.rels), ['R'])
})

test('그래프 이름', () => assert.equal(graphOf('e0d1-3b.한'), 'src_e0d1_3b__'))
