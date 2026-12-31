'use strict'
// Virtual nodes and relationships made from the mapping of a published ontology (fabric-mapping.js),
// so that its classes can be asked for in Cypher without declaring each one by hand. Only with
// Ontological DB: its engine compiles Cypher over a virtual node to SQL at the source.
// docs/plan-fabric-split-neo4j.ko.md §10-4.
//
// They are in a graph of their own, src_<mapping>. In the graph Studio builds in, the engine would
// replace a class's storage with a view, and `MATCH (n:_Entity)` would read every source table.
// What cannot be said as a virtual node or relationship is not made, and the reason is kept: an
// answer from half a join is worse than none. What was made is recorded in the data folder; only
// that is ever dropped, so what a person adds to the graph stays.
//
// A virtual node holds on to the table it reads: a datasource under one is neither dropped nor
// registered anew. So that work is done in here (without), and what still can be is made again afterwards.
const fs = require('fs')

const PREFIX = 'src_'
const graphOf = (id) => PREFIX + String(id).replace(/[^A-Za-z0-9_]/g, '_')
/** The key of a node whose table has several key columns, or whose rows are filtered. */
const ROW_KEY = 'row_key'
/** For a statement that only writes the catalog; and for making a relationship, which asks the source for a row. */
const STATEMENT_MS = 30000, CHECK_MS = 10000

const id = (s) => `"${s}"` // checked by nameable(): the statement grammar has no escape inside quotes
const nameable = (s) => typeof s === 'string' && s.length > 0 && !/["`\0]/.test(s)
const lit = (s) => `'${String(s).replace(/'/g, "''")}'`

/** One always-on condition of a binding as SQL, or null when it is not one we know how to say. */
function conditionSql(c) {
  const op = String(c.op || '=').trim().toUpperCase().replace(/\s+/g, ' ')
  if (!nameable(c.column)) return null
  if (op === 'IS NULL' || op === 'IS NOT NULL') return `${id(c.column)} ${op}`
  const value = (v) => {
    const t = String(c.value_type || 'string') // as Studio reads one without a type (fabric_cypher.py base_filter)
    if (v === null || v === undefined || typeof v === 'object') return null
    if (/^(int|integer|integer_list|number|numeric|float|decimal|long)$/.test(t)) return /^-?\d+(\.\d+)?$/.test(String(v)) ? String(v) : null
    if (/^bool/.test(t)) return /^(true|false)$/i.test(String(v)) ? String(v).toLowerCase() : null
    return /\\/.test(String(v)) ? null : lit(v)
  }
  if (op === 'IN' || op === 'NOT IN' || op === 'BETWEEN') {
    const vs = Array.isArray(c.value) ? c.value.map(value) : []
    if (!vs.length || vs.includes(null) || (op === 'BETWEEN' && vs.length !== 2)) return null
    return op === 'BETWEEN' ? `${id(c.column)} BETWEEN ${vs[0]} AND ${vs[1]}` : `${id(c.column)} ${op} (${vs.join(', ')})`
  }
  const v = value(c.value)
  return ['=', '<>', '!=', '<', '<=', '>', '>=', 'LIKE', 'NOT LIKE'].includes(op) && v !== null ? `${id(c.column)} ${op} ${v}` : null
}

const TERM = /\(*\s*"?([\p{L}\p{N}_]+)"?\s*(?:(=|<>|!=)\s*(?:'((?:[^']|'')*)'|(-?\d+(?:\.\d+)?))|IS\s+(NOT\s+)?NULL)\s*\)*\s*(?:AND\b\s*(?=\S)|$)/iuy
/**
 * The condition of a join, `A='x' AND B IS NOT NULL` → [{ column, op, value }]; null for anything else.
 * What the entity view reads too (patches/studio-backend/0028, `_terms`).
 */
function joinTerms(text) {
  const out = []
  for (let at = 0, s = String(text || '').trim(); at < s.length; at = TERM.lastIndex) {
    TERM.lastIndex = at
    const m = TERM.exec(s)
    if (!m) return null
    const [, column, op, quoted, number, not] = m
    if (!op) out.push({ column, op: not ? 'IS NOT NULL' : 'IS NULL' })
    else out.push({ column, op: op === '=' ? '=' : '<>', value: quoted !== undefined ? quoted.replace(/''/g, "'") : number })
  }
  return out
}

/**
 * A mapping document → what to make. `relations`: class → { schema, table } it reads now (null: gone).
 * { graph, nodes: { name: { statement, datasource } }, rels: { name: { statement, ends } }, skipped: [{ kind, name, reason, detail }] }
 */
function plan(doc, relations) {
  const graph = graphOf(doc.mapping), nodes = {}, rels = {}, skipped = [], props = {}
  const columns = Object.fromEntries(doc.classes.map((c) => [c.class, new Set(c.properties.map((p) => p.column))]))
  const skip = (kind, name, reason, detail = '') => skipped.push({ kind, name, reason, detail })
  for (const c of doc.classes) {
    const at = relations[c.class], why = (reason, detail) => skip('class', c.class, reason, detail)
    if (!nameable(c.class)) { why('name'); continue }
    if (!at) { why('table_missing', `${c.datasource}.${c.table}`); continue }
    if (!nameable(at.schema) || !nameable(at.table) || /\./.test(at.schema + at.table)) { why('name', at.table); continue }
    if (!c.keys.length) { why('no_key'); continue }
    const hidden = new Set(c.properties.filter((p) => p.pii).map((p) => p.column))
    // a node's id is made of its key: an integer key can be read out of it
    if (c.keys.some((k) => hidden.has(k))) { why('key_pii', c.keys.join(', ')); continue }
    const shown = c.properties.filter((p) => !hidden.has(p.column))
    const odd = [...shown.flatMap((p) => [p.property, p.column]), ...c.keys].find((x) => !nameable(x))
    if (odd !== undefined) { why('name', odd); continue }
    if (!shown.length) { why('no_property'); continue }
    const where = c.conditions.map(conditionSql)
    if (where.includes(null)) { why('condition', JSON.stringify(c.conditions[where.indexOf(null)])); continue }
    props[c.class] = new Map([...shown].reverse().map((p) => [p.column, p.property])) // the first property of a column wins
    const head = `CREATE VIRTUAL NODE ${id(c.class)} IN ${id(graph)}`, table = `${id(at.schema)}.${id(at.table)}`
    const plain = c.keys.length === 1 && !where.length
    if (!plain && shown.some((p) => p.property === ROW_KEY)) { why('name', ROW_KEY); continue }
    nodes[c.class] = {
      datasource: c.datasource,
      statement: plain
        ? `${head} FROM ${table} KEY ${id(c.keys[0])} PROPERTIES (${shown.map((p) => `${id(p.column)} AS ${id(p.property)}`).join(', ')})`
        // the key as one value, whatever is in the columns: ["a", "b|c"] is not ["a|b", "c"]
        : `${head} KEY ${ROW_KEY} AS SELECT ${shown.map((p) => `${id(p.column)} AS ${id(p.property)}`).join(', ')}, jsonb_build_array(${c.keys.map(id).join(', ')})::text AS ${ROW_KEY} FROM ${table}${where.length ? ` WHERE ${where.join(' AND ')}` : ''}`,
    }
  }
  const pairs = new Map()
  for (const r of doc.relations) pairs.set(r.relation, (pairs.get(r.relation) || 0) + 1)
  for (const r of doc.relations) {
    const why = (reason, detail) => skip('relation', `${r.relation} (${r.from} → ${r.to})`, reason, detail)
    if (!nameable(r.relation)) why('name')
    else if (pairs.get(r.relation) > 1) why('name_repeated') // the engine keeps one pair of node types per name
    else if (!nodes[r.from] || !nodes[r.to]) why('class_not_made', [r.from, r.to].filter((x) => !nodes[x]).join(', '))
    else if (nodes[r.relation]) why('name_is_class')
    else if (!r.joins.length || r.joins.some((j) => !j.on.length && !j.remark)) why('no_join')
    else if (r.joins.some((x) => x.remark)) why('join_unclear', r.joins.map((x) => x.remark).filter(Boolean).join('; '))
    else {
      const joins = r.joins.map((j) => joinSql(r, j, props, columns)), not = joins.find((x) => x.reason)
      if (not) { why(not.reason, not.detail); continue }
      rels[r.relation] = { ends: [r.from, r.to], statement: `CREATE VIRTUAL RELATIONSHIP ${id(r.relation)} IN ${id(graph)} ${joins.map((x) => x.sql).join(' OR ')}` }
    }
  }
  return { graph, nodes, rels, skipped }
}

/** One join of a relationship, `FROM A(x, y) WHERE … TO B(u, v) WHERE …`, or why it cannot be said. */
function joinSql(r, j, props, columns) {
  const ends = [r.from, r.to], terms = joinTerms(j.condition), where = [[], []]
  if (!terms) return { reason: 'join_condition', detail: j.condition }
  const on = [0, 1].map((e) => j.on.map((p) => p[e]))
  const hidden = (e, c) => (props[ends[e]].has(c) ? null : { reason: 'column_not_property', detail: `${ends[e]}.${c}` })
  for (const e of [0, 1]) for (const c of on[e]) if (hidden(e, c)) return hidden(e, c)
  for (const t of terms) {
    // which end's column it is; when both have one of that name, the end that joins by it
    let of = [0, 1].filter((e) => columns[ends[e]].has(t.column))
    if (of.length === 2) of = of.filter((e) => on[e].includes(t.column))
    if (of.length !== 1) return { reason: 'join_condition', detail: j.condition }
    if (hidden(of[0], t.column)) return hidden(of[0], t.column)
    where[of[0]].push(`${id(props[ends[of[0]]].get(t.column))} ${t.op}${t.value === undefined ? '' : ` ${lit(t.value)}`}`)
  }
  const end = (e) => `${id(ends[e])}(${on[e].map((c) => id(props[ends[e]].get(c))).join(', ')})${where[e].length ? ` WHERE ${where[e].join(' AND ')}` : ''}`
  return { sql: `FROM ${end(0)} TO ${end(1)}` }
}

/**
 * engine(statement, ms) → { rows, notices } (fabric-direct.js). mappings: { list, document, relations } (fabric-mapping.js).
 * file: where what was made is recorded. dropGraph(name): removes a graph nothing is left in.
 */
function createVirtuals({ engine, mappings, file, dropGraph = async () => {}, log = () => {} }) {
  const run = async (statement) => (await engine(statement, STATEMENT_MS)).rows
  let state = {}
  try { state = JSON.parse(fs.readFileSync(file, 'utf8')) } catch { /* nothing made yet */ }
  const save = () => { fs.writeFileSync(file + '.new', JSON.stringify(state, null, 1), { mode: 0o600 }); fs.renameSync(file + '.new', file) }
  let queue = Promise.resolve(), waiting = null, holds = 0, closed = false
  let working = null // what is being made now, for people to see: minutes, for a large source
  const halted = () => closed || holds > 0
  const inTurn = (f) => { const r = queue.then(f); queue = r.catch(() => {}); return r }
  const gone = (e) => /does not exist|is not a virtual|is not virtual|no (such )?(type|virtual)/i.test(String(e.message))
  // the engine said no (an SQLSTATE); a cut connection, a shutdown or a timeout leaves the statement to the next run
  const refused = (e) => /^(?!08|40|53|57)[0-9A-Z]{5}$/.test(String(e.code))
  /** What is really there. A record of what is not (a restored database) would keep it from being made. */
  async function check(m, graphs) {
    if (!graphs.includes(m.graph)) { m.nodes = {}; m.rels = {}; return }
    const nodes = new Set((await run(`SHOW VIRTUAL NODES IN ${id(m.graph)}`)).map((r) => r.node))
    const rels = new Set((await run(`SHOW VIRTUAL RELATIONSHIPS IN ${id(m.graph)}`)).map((r) => r.relationship))
    for (const n of Object.keys(m.nodes)) if (!nodes.has(n)) delete m.nodes[n]
    for (const n of Object.keys(m.rels)) if (!rels.has(n)) delete m.rels[n]
  }

  /** Drop from one graph what `which` picks, relationships first; a node takes its relationships along. */
  async function drop(m, which) {
    const nodes = Object.keys(m.nodes).filter((n) => which('node', n, m.nodes[n]))
    const rels = Object.keys(m.rels).filter((r) => which('rel', r, m.rels[r]) || m.rels[r].ends.some((e) => nodes.includes(e)))
    for (const [kind, names, all] of [['RELATIONSHIP', rels, m.rels], ['NODE', nodes, m.nodes]]) {
      for (const n of names) {
        await run(`DROP VIRTUAL ${kind} ${id(n)} IN ${id(m.graph)}`).catch((e) => { if (!gone(e)) throw e })
        delete all[n]; save()
      }
    }
    return nodes.length + rels.length
  }

  async function make(mapping) {
    const { document: doc } = await mappings.document(mapping)
    const want = plan(doc, await mappings.relations(mapping)), t0 = Date.now()
    const m = state[mapping] = { nodes: {}, rels: {}, ...state[mapping], graph: want.graph, name: doc.name }
    const graphs = (await run('SHOW GRAPHS')).map((r) => r.graph)
    await check(m, graphs)
    const dropped = await drop(m, (kind, n, x) => x.pending || (kind === 'node' ? want.nodes : want.rels)[n]?.statement !== x.statement)
    const skipped = [...want.skipped], count = (x) => Object.keys(x.nodes).length + Object.keys(x.rels).length
    let made = 0
    if (count(m) < count(want)) working = { name: doc.name, graph: m.graph, done: count(m), total: count(want), since: new Date().toISOString() }
    const step = () => { if (working) working.done++ }
    if (!graphs.includes(m.graph) && Object.keys(want.nodes).length) await run(`CREATE GRAPH ${id(m.graph)}`)
    for (const [kind, all, have] of [['class', want.nodes, m.nodes], ['relation', want.rels, m.rels]]) {
      for (const [n, x] of Object.entries(all)) {
        if (have[n]) continue
        if (halted()) return false
        if (x.ends && x.ends.some((e) => !m.nodes[e])) { skipped.push({ kind, name: n, reason: 'class_not_made', detail: x.ends.filter((e) => !m.nodes[e]).join(', ') }); step(); continue }
        have[n] = { ...x, pending: true }; save() // recorded first: made and not recorded would never be dropped
        try {
          const { notices } = await engine(x.statement, kind === 'relation' ? CHECK_MS : STATEMENT_MS)
          const note = kind !== 'relation' ? null : notices.some((s) => /joins no rows/.test(s)) ? 'no_rows' : notices.some((s) => /could not be checked/.test(s)) ? 'not_checked' : null
          made++; have[n] = note ? { ...x, note } : x; save()
        } catch (e) {
          if (!refused(e)) throw e
          delete have[n]; save()
          skipped.push({ kind, name: n, reason: 'refused', detail: String(e.message).slice(0, 400) })
        }
        step()
      }
    }
    Object.assign(m, { revision: doc.revision, skipped, at: new Date().toISOString() }); delete m.failed; save()
    if (made || dropped) log(`가상 노드 — ${doc.name}: 노드 ${Object.keys(m.nodes).length}개 · 관계 ${Object.keys(m.rels).length}개 (${made}개 생성, ${dropped}개 삭제, 제외 ${skipped.length}개, ${Date.now() - t0} ms)`)
    return true
  }

  /** Every mapping's nodes as they should be; those of a mapping that is gone are dropped. */
  async function all() {
    waiting = null
    if (halted()) return // who holds it schedules again
    const have = (await mappings.list()).map((x) => x.mapping)
    for (const k of Object.keys(state)) {
      if (have.includes(k)) continue
      const g = state[k].graph, graphs = (await run('SHOW GRAPHS')).map((r) => r.graph)
      await check(state[k], graphs); await drop(state[k], () => true); delete state[k]; save()
      const left = (await run('SHOW GRAPHS')).find((r) => r.graph === g)
      if (left && Number(left.types) === 0) await dropGraph(g)
      log(`가상 노드 — 온톨로지가 삭제되어 그래프 ${g} 의 가상 노드를 삭제했습니다`)
    }
    for (const k of have) {
      if (halted()) return
      await make(k).catch((e) => {
        log(`가상 노드를 만들지 못했습니다(${k}): ${e.message}`)
        if (state[k] && !closed) { state[k].failed = true; save() } // until the next run, which goes on from here
      }).finally(() => { working = null })
    }
  }

  /** In the background: making a relationship asks the source for a row, which can take seconds each. */
  function schedule() {
    if (closed || waiting) return waiting
    waiting = inTurn(all).catch((e) => log(`가상 노드: ${e.message}`))
    return waiting
  }

  /** Do `work` — drop a datasource, register it anew — while no node made here reads it. schedule() afterwards. */
  function without(datasource, work) {
    holds++ // a run under way stops at its next statement
    return inTurn(async () => {
      try {
        for (const m of Object.values(state)) await drop(m, (kind, name, x) => kind === 'node' && x.datasource === datasource)
        return await work()
      } finally { holds-- }
    })
  }

  return {
    schedule, without,
    made: () => Object.fromEntries(Object.entries(state).map(([k, m]) => [m.graph, { mapping: k, name: m.name, nodes: Object.keys(m.nodes).length, rels: Object.keys(m.rels).length, skipped: m.skipped || [],
      notes: Object.entries(m.rels).filter(([, x]) => x.note).map(([name, x]) => ({ name, note: x.note })), at: m.at || null }])),
    /** What is being made now, and the ontologies whose last run stopped halfway. */
    progress: () => ({ working: working && { ...working }, failed: working ? [] : Object.values(state).filter((m) => m.failed).map((m) => m.name) }),
    isMade: (graph) => Object.values(state).some((m) => m.graph === graph),
    idle: () => queue,
    close: () => { closed = true; return queue },
  }
}

module.exports = { createVirtuals, plan, conditionSql, joinTerms, graphOf }
