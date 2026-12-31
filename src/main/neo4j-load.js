'use strict'
// Loading the source tables of a published ontology into the project's Neo4j, in batches. Only for a
// project whose graph is in a Neo4j (graph-store.js): there is no virtual node there, so a relationship
// or a path over source rows can be asked in Cypher only once they are in it.
// docs/plan-fabric-split-neo4j.ko.md §4-2, docs/neo4j-mode.ko.md.
//
// What to load comes from the mapping of the ontology (fabric-mapping.js); rows are read through the
// fabric's foreign tables as the read-only role (fabric-sql.js each). A row becomes the node Studio's own
// ingest makes — (:_Entity:<class>:<classes above it> {_source_id, properties, created_at, updated_at}) —
// with _source_id "<class>:<key>", the id a row read at the source is cited by.
//
// The database is the user's and may hold other data. Every node and relationship made here carries
// _load (which class or relationship it was loaded for) and _load_run, and only those are ever
// changed or deleted. What was loaded, when, and whether Studio reads a class from the source or from
// the loaded copy is in (:_OntologyLoad) nodes next to the data, so the two cannot come apart.
// The binding of a class to its table stays: its SQL actions keep reading the source.
//
// A reload updates in place, and only at its end deletes what the source no longer has. One that stops
// halfway leaves every row that was there; a first load that stops is removed.
const crypto = require('crypto')
const neo4j = require('neo4j-driver')
const { conditionSql } = require('./fabric-virtual')
const { prepare } = require('./graph-store')

const REGISTRY = '_OntologyLoad'
/** Rows read, and written in one transaction, at a time. */
const BATCH = 5000
/** Of them, how many go in one message: packing one is a stretch of this process's time in which the screens wait. */
const PART = 1000
/** Batches written at once: most of a write is waiting for its commit. Relationships loaded before go one by one (MERGE in two batches that meet in a node: each waits for the other). */
const LANES = 4
/** Above this many rows — or when they cannot be counted — a person has to say yes. */
const CONFIRM_ROWS = 1e6
/** Rows a second when a class was not loaded before (docs/neo4j-mode.ko.md has the measurements). */
const NODE_RATE = 25000, REL_RATE = 40000
const COUNT_SECONDS = 60
const MARKS = ['_load', '_load_run', '_load_gone']
/** Property names a loaded node uses itself. */
const TAKEN = new Set([...MARKS, '_source_id', '_parent_source_id', '_virtual_id', 'embedding'])

const bad = (message, status = 400, code) => Object.assign(new Error(message), { status, ...(code ? { code } : {}) })
const nameable = (s) => typeof s === 'string' && s.length > 0 && !/["`\0]/.test(s)
const id = (s) => `"${s}"` // nameable() was asked
const lab = (s) => `\`${s}\``
const markOf = (...parts) => crypto.createHash('sha1').update(JSON.stringify(parts)).digest('hex').slice(0, 12)
const classMark = (mapping, name) => markOf(mapping, name)
const relMark = (mapping, r) => markOf(mapping, r.relation, r.from, r.to)
const int = (v) => (neo4j.isInt(v) ? v.toNumber() : Number(v))
const stamp = () => neo4j.types.DateTime.fromStandardDate(new Date())
const say = (n) => Number(n).toLocaleString('ko-KR')

// ── values ───────────────────────────────────────────────────────────────────
// PostgreSQL's text → the Neo4j type of the column. What is long to pack in JavaScript (integers and dates: a
// second of this process's time for every 20,000 rows, while Studio's screens wait) goes as text and is converted
// by the server. `send` prepares a value, undefined: a date Neo4j or its drivers cannot hold; `as` is its Cypher.

const same = (x) => x
const DAY = /^\d{4}-\d\d-\d\d$/, MOMENT = /^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d(\.\d{1,9})?([+-]\d\d(:\d\d)?)?$/
const fits = (s) => { const n = BigInt(s); return n >= -(2n ** 63n) && n < 2n ** 63n }
const moment = (s) => (MOMENT.test(s) ? `${s.slice(0, 10)}T${s.slice(11)}` : undefined)
const KINDS = {
  int: { send: same, as: (x) => `toInteger(${x})` },
  // a number of 19 digits and more: past 64 bits there is only the approximate one
  whole: { send: (s) => (/^-?\d+$/.test(s) && fits(s) ? neo4j.int(s) : Number(s)), as: same },
  float: { send: (s) => (s === 'Infinity' ? Infinity : s === '-Infinity' ? -Infinity : Number(s)), as: same },
  bool: { send: (s) => s === 't', as: same },
  text: { send: same, as: same },
  date: { send: (s) => (DAY.test(s) ? s : undefined), as: (x) => `date(${x})` },
  local: { send: moment, as: (x) => `localdatetime(${x})` },
  zoned: { send: moment, as: (x) => `datetime(${x})` },
}
/** format_type() of a column → how its values are converted. */
function kindOf(type) {
  const whole = /^numeric\((\d+)(,0)?\)$/.exec(type)
  if (/^(smallint|integer|bigint)$/.test(type) || (whole && Number(whole[1]) < 19)) return 'int'
  if (whole) return 'whole'
  if (/^(numeric|real|double precision)/.test(type)) return 'float'
  if (type === 'boolean') return 'bool'
  if (type === 'date') return 'date'
  if (/^timestamp/.test(type)) return /with time zone/.test(type) ? 'zoned' : 'local'
  return 'text'
}
/** Types whose values are compared as they are; anything else is compared as text. */
const family = (type) => (/^(smallint|integer|bigint|numeric|real|double precision)/.test(type) ? 'number' : /^(text|character|"?char)/.test(type) ? 'text' : /^(date|timestamp)/.test(type) ? 'time' : type)
/** A key column as the text an id is made of: 5 and 5.00 are one key. */
const keyText = (side, c) => (/^numeric/.test(c.type) ? `trim_scale(${side}${id(c.name)})::text` : `${side}${id(c.name)}::text`)
/** The id of a row, as a row read at the source is cited (backend entity_fetch _virtual_id). Between several key values a | inside one is escaped. */
const idOf = (cls, keys) => `${cls}:${keys.length === 1 ? keys[0] : keys.map((k) => k.replace(/[\\|]/g, '\\$&')).join('|')}`

// ── conditions ───────────────────────────────────────────────────────────────

const TOKEN = /\s*(?:('(?:[^']|'')*')|(-?\d+(?:\.\d+)?)|"([^"]+)"|([A-Za-z_\u0080-\uffff][\w$\u0080-\uffff]*)|(<>|!=|<=|>=|=|<|>|\(|\)|,))/y
const WORDS = new Set(['AND', 'OR', 'NOT', 'IS', 'NULL', 'IN', 'LIKE', 'BETWEEN', 'TRUE', 'FALSE'])
/**
 * The condition of a relationship is SQL text somebody wrote into the ontology. Taken apart, and put together again
 * from comparisons of columns and constants only: no call, no subquery. sideOf(name) → `f."X"` or null. null: not one of those.
 */
function relationCondition(text, sideOf) {
  const out = []
  TOKEN.lastIndex = 0
  while (TOKEN.lastIndex < text.trimEnd().length) {
    const m = TOKEN.exec(text)
    if (!m) return null
    const [, string, number, quoted, word, sign] = m, up = word && word.toUpperCase()
    if (string !== undefined) { if (/\\/.test(string)) return null; out.push(string) } else if (number !== undefined || sign) out.push(number || sign)
    else if (word && WORDS.has(up)) out.push(up)
    else {
      const column = sideOf(quoted || word)
      if (!column || /^\s*[(.]/.test(text.slice(TOKEN.lastIndex))) return null
      out.push(column)
    }
  }
  return out.length ? out.join(' ') : null
}

// ── what can be loaded ───────────────────────────────────────────────────────

/**
 * A mapping document → its classes and relationships with the SQL that reads them, or the `reason` they are left out.
 * columns: class → { schema, table, columns: [{ name, type }] } of the table it reads now, or null when that is gone.
 */
function plan(doc, tables) {
  const classes = {}, relations = []
  for (const c of doc.classes) {
    const at = tables[c.class], out = classes[c.class] = { class: c.class, mark: classMark(doc.mapping, c.class), source: [c.datasource, c.schema, c.table].join('.'), datasource: c.datasource, table: c.table, keys: c.keys }
    const no = (reason, detail = '') => Object.assign(out, { reason, detail })
    if (!nameable(c.class) || c.class.startsWith('_')) { no('name', c.class); continue }
    if (!at) { no('table_missing', `${c.datasource}.${c.table}`); continue }
    // as fabric-sql.js spells a bare name: exactly, else the one name that differs only in case
    const find = (name) => at.columns.find((x) => x.name === name) || ((l) => (l.length === 1 ? l[0] : null))(at.columns.filter((x) => x.name.toLowerCase() === String(name).toLowerCase()))
    const spelled = (name) => (find(name) || { name }).name
    const hidden = new Set(c.properties.filter((p) => p.pii).map((p) => spelled(p.column))) // by column: a second property of it is one too
    const shown = c.properties.filter((p) => !hidden.has(spelled(p.column)))
    const lost = [...c.keys, ...shown.map((p) => p.column), ...c.conditions.map((x) => x.column)].find((n) => !find(n))
    const odd = [at.schema, at.table, ...at.columns.map((x) => x.name), ...shown.map((p) => p.property)].find((x) => !nameable(x)) || shown.map((p) => p.property).find((x) => TAKEN.has(x))
    const where = c.conditions.map((x) => { const col = find(x.column); return col && conditionSql({ ...x, column: col.name }) })
    if (!c.keys.length) { no('no_key'); continue }
    if (c.keys.some((k) => hidden.has(spelled(k)))) { no('key_pii', c.keys.join(', ')); continue } // the id is made of it
    if (!shown.length) { no('no_property'); continue }
    if (lost !== undefined) { no('column_missing', String(lost)); continue }
    if (odd !== undefined) { no('name', odd); continue }
    if (where.some((w) => !w)) { no('condition', JSON.stringify(c.conditions[where.findIndex((w) => !w)])); continue }
    const props = shown.map((p) => { const col = find(p.column); return { property: p.property, column: col.name, kind: KINDS[kindOf(col.type)] } })
    // the name Studio shows and searches an instance by
    const label = shown.find((p) => p.property === c.label_property)
    if (label && !shown.some((p) => p.property === 'name')) props.push({ property: 'name', column: find(label.column).name, kind: KINDS.text })
    const keys = c.keys.map(find)
    Object.assign(out, {
      props, from: `${id(at.schema)}.${id(at.table)}`, where, find, keyColumns: keys, mapped: new Set(c.properties.map((p) => (find(p.column) || {}).name)),
      sql: `SELECT ${[...keys.map((k) => keyText('', k)), ...props.map((p) => id(p.column))].join(', ')} FROM ${id(at.schema)}.${id(at.table)}${where.length ? ` WHERE ${where.join(' AND ')}` : ''}`,
      count: `SELECT count(*) FROM ${id(at.schema)}.${id(at.table)}${where.length ? ` WHERE ${where.join(' AND ')}` : ''}`,
      // a change of any of this makes the loaded copy another table's, or a part of it
      shape: markOf(c.datasource, c.schema, c.table, c.keys, c.conditions, shown.map((p) => [p.property, p.column]), c.label_property),
    })
  }
  const seen = new Set()
  for (const r of doc.relations) {
    const out = { relation: r.relation, from: r.from, to: r.to, mark: relMark(doc.mapping, r) }, f = classes[r.from], t = classes[r.to]
    if (seen.has(out.mark)) continue
    seen.add(out.mark); relations.push(out)
    const no = (reason, detail = '') => Object.assign(out, { reason, detail })
    if (!nameable(r.relation)) { no('name', r.relation); continue }
    if (!f || !t || f.reason || t.reason) { no('class_not_loadable', [r.from, r.to].filter((x) => !classes[x] || classes[x].reason).join(', ')); continue }
    if (!r.joins.length || r.joins.some((j) => !j.on.length && !j.remark)) { no('no_join'); continue }
    if (r.joins.some((j) => j.remark)) { no('join_unclear', r.joins.map((j) => j.remark).filter(Boolean).join('; ')); continue }
    const parts = []
    for (const j of r.joins) {
      const pairs = j.on.map(([a, b]) => [f.find(a), t.find(b)]), miss = pairs.findIndex(([a, b]) => !a || !b)
      if (miss >= 0) { no('column_missing', !pairs[miss][0] ? `${r.from}.${j.on[miss][0]}` : `${r.to}.${j.on[miss][1]}`); break }
      // whose column a condition speaks of: the class that has it; when both do, the one that joins by it
      const sideOf = (name) => {
        const [a, b] = [f.find(name), t.find(name)], of = (x, y) => (x && !y ? `f.${id(a.name)}` : y && !x ? `t.${id(b.name)}` : null)
        const inMap = [a && f.mapped.has(a.name), b && t.mapped.has(b.name)]
        return of(...inMap) || (!inMap[0] === !inMap[1] && of(a, b)) || (a && b ? of(pairs.some(([x]) => x.name === a.name), pairs.some(([, y]) => y.name === b.name)) : null)
      }
      const cond = j.condition ? relationCondition(j.condition, sideOf) : ''
      if (cond === null) { no('join_condition', j.condition); break }
      const own = (c, side) => (c.where.length ? `(SELECT * FROM ${c.from} WHERE ${c.where.join(' AND ')}) ${side}` : `${c.from} ${side}`)
      parts.push(`SELECT ${[...f.keyColumns.map((k) => keyText('f.', k)), ...t.keyColumns.map((k) => keyText('t.', k))].join(', ')} FROM ${own(f, 'f')} JOIN ${own(t, 't')} ON ${
        pairs.map(([a, b]) => (family(a.type) === family(b.type) ? `f.${id(a.name)} = t.${id(b.name)}` : `${keyText('f.', a)} = ${keyText('t.', b)}`)).join(' AND ')}${
        cond ? ` AND (${cond})` : ''} WHERE ${[...f.keyColumns.map((k) => `f.${id(k.name)} IS NOT NULL`), ...t.keyColumns.map((k) => `t.${id(k.name)} IS NOT NULL`)].join(' AND ')}`)
    }
    // several alternatives: a pair that two of them join is one relationship (loadRelation)
    if (!out.reason) Object.assign(out, { sql: parts.join(' UNION ALL '), split: f.keyColumns.length, width: f.keyColumns.length + t.keyColumns.length, shape: markOf(f.shape, t.shape, r.joins) })
  }
  return { classes, relations }
}

// ── loading ──────────────────────────────────────────────────────────────────

/**
 * driver(): the project's Neo4j. mappings: { list, document } (fabric-mapping.js). query: og_fabric's own tables
 * (fabric-direct.js). each: rows of a SELECT over the foreign tables (fabric-sql.js), null when SQL is off.
 */
function createLoads({ driver, database, mappings, query, each, log = () => {} }) {
  /** { ...what the screen shows, abort } — one at a time in a project; the last one stays until the next. */
  let job = null, busy = false

  /** work(session); a deadlock or the like is tried again (it was rolled back). */
  async function attempt(work) {
    for (let n = 1; ; n++) {
      const s = driver().session({ database })
      try { return await work(s) } catch (e) {
        if (n >= 5 || !/^Neo\.TransientError/.test(String(e.code))) throw e
        await new Promise((r) => setTimeout(r, 100 * n * n))
      } finally { await s.close() }
    }
  }
  /** One statement of its own transaction. */
  const cypher = (text, params = {}) => attempt(async (s) => (await s.run(text, params)).records.map((r) => r.toObject()))
  /** The statements, each over its $rows, PART at a time, in one transaction. What they return. */
  const write = (todo, params) => attempt((s) => s.executeWrite(async (tx) => {
    const out = []
    for (const [text, rows] of todo) {
      for (let i = 0; i < rows.length; i += PART) out.push(...(await tx.run(text, { ...params, rows: rows.slice(i, i + PART) })).records.map((r) => r.toObject()))
    }
    return out
  }))

  const registry = async (mapping) => new Map((await cypher(`MATCH (l:${REGISTRY}) WHERE $mapping IS NULL OR l.mapping = $mapping RETURN properties(l) AS l`, { mapping: mapping || null }))
    .map(({ l }) => [l.load, Object.fromEntries(Object.entries(l).map(([k, v]) => [k, neo4j.isInt(v) ? v.toNumber() : v]))]))
  const register = (mark, values) => cypher(`MERGE (l:${REGISTRY} {load: $mark}) SET l += $values`, { mark, values: Object.fromEntries(Object.entries(values).map(([k, v]) => [k, Number.isInteger(v) ? neo4j.int(v) : v])) })

  async function planOf(mapping) {
    const { document: doc } = await mappings.document(mapping)
    const { rows } = await query(`SELECT t.class, n.nspname AS schema, c.relname AS "table",
        (SELECT json_agg(json_build_object('name', a.attname, 'type', format_type(a.atttypid, a.atttypmod)) ORDER BY a.attnum)
           FROM pg_catalog.pg_attribute a WHERE a.attrelid = c.oid AND a.attnum > 0 AND NOT a.attisdropped) AS columns
      FROM fabric.mapped_table t JOIN pg_catalog.pg_class c ON c.oid = t.relation JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace WHERE t.mapping = $1`, [mapping])
    return { doc, ...plan(doc, Object.fromEntries(rows.map((x) => [x.class, x]))) }
  }

  const view = (l) => l && { at: l.loaded_at || null, state: l.state, problem: l.problem || null, rows: l.rows || 0, seconds: l.seconds || 0,
    null_key: l.null_key || 0, duplicate: l.duplicate || 0, conflict: l.conflict || 0, kept: l.kept || 0, bad_date: l.bad_date || 0, no_end: l.no_end || 0, examples: l.examples || [] }

  /** Everything the screen shows. */
  async function list() {
    const all = await registry(), out = [], known = new Set()
    for (const m of await mappings.list()) {
      const p = await planOf(m.mapping)
      out.push({ mapping: m.mapping, name: m.name,
        classes: Object.values(p.classes).map((c) => {
          const l = all.get(c.mark)
          known.add(c.mark)
          return { class: c.class, datasource: c.datasource, table: c.table, ...(c.reason ? { reason: c.reason, detail: c.detail } : {}),
            loaded: view(l), read: l && l.loaded_at && l.read === 'copy' && l.source === c.source ? 'copy' : 'source', changed: !!(l && l.loaded_at && l.shape !== c.shape) }
        }),
        relations: p.relations.map((r) => {
          const l = all.get(r.mark)
          known.add(r.mark)
          return { relation: r.relation, from: r.from, to: r.to, ...(r.reason ? { reason: r.reason, detail: r.detail } : {}), loaded: view(l), changed: !!(l && l.loaded_at && l.shape !== r.shape) }
        }) })
    }
    // loaded for a class or an ontology that is no longer published
    const left = [...all.values()].filter((l) => !known.has(l.load)).map((l) => ({ load: l.load, kind: l.kind, name: l.name, ontology: l.ontology || '', ...view(l) }))
    return { available: !!each, ontologies: out, left, job: progress(), batch: BATCH, confirm_rows: CONFIRM_ROWS }
  }

  const progress = () => job && (({ abort, ...j }) => ({ ...j, seconds: Math.round(((j.ended || Date.now()) - j.started) / 100) / 10 }))(job)

  // the classes asked for, and the relationships that touch them and have both ends in the graph
  function chosen(p, names, have) {
    const classes = (names && names.length ? names : Object.keys(p.classes).filter((n) => !p.classes[n].reason)).map((n) => {
      const c = p.classes[n]
      if (!c) throw bad(`연결 정보에 없는 클래스입니다: ${n}`)
      if (c.reason) throw bad(`적재할 수 없는 클래스입니다: ${n}`)
      return c
    })
    if (!classes.length) throw bad('적재할 수 있는 클래스가 없습니다.')
    const now = new Set(classes.map((c) => c.class)), there = (n) => now.has(n) || !!(have.get(p.classes[n].mark) || {}).loaded_at
    return { classes, relations: p.relations.filter((r) => !r.reason && (now.has(r.from) || now.has(r.to)) && there(r.from) && there(r.to)) }
  }

  const sql = () => { if (!each) throw bad('데이터소스 SQL 조회(FABRIC_BRIDGE_SQL)가 중지되어 있어 적재할 수 없습니다.', 501); return each }

  /** Rows of each class at the source (null: not counted in time) and the time to expect. Loading times are the last ones' where there are any. */
  async function estimate(mapping, names, signal) {
    const read = sql(), have = await registry(mapping), p = await planOf(mapping), { classes, relations } = chosen(p, names, have)
    const rows = {}, queue = [...classes]
    await Promise.all([0, 1, 2].map(async () => {
      for (let c; (c = queue.shift());) {
        rows[c.class] = await new Promise((resolve, reject) => {
          let n = null
          read(c.count, { seconds: COUNT_SECONDS, signal }, (r) => { n = Number(r[0][0]) }).then(() => resolve(n), (e) => (e.code === '57014' && !(signal && signal.aborted) ? resolve(null) : reject(e)))
        })
      }
    }))
    const rate = (l, normal) => (l && l.loaded_at && l.rows > 1000 && l.seconds ? l.rows / l.seconds : normal)
    let seconds = 0
    for (const c of classes) seconds += (rows[c.class] || 0) / rate(have.get(c.mark), NODE_RATE)
    // how many rows join is known only by joining: as many as the class it goes out from
    for (const r of relations) { const l = have.get(r.mark), n = l && l.loaded_at ? l.rows : rows[r.from] ?? (have.get(p.classes[r.from].mark) || {}).rows ?? 0; seconds += n / rate(l, REL_RATE) }
    const total = classes.reduce((n, c) => (n === null || rows[c.class] === null ? null : n + rows[c.class]), 0)
    return { mapping, classes: classes.map((c) => ({ class: c.class, rows: rows[c.class] })), relations: relations.map((r) => ({ relation: r.relation, from: r.from, to: r.to })),
      rows: total, seconds: Math.ceil(seconds), confirm: total === null || total > CONFIRM_ROWS, limit: CONFIRM_ROWS }
  }

  /** The labels of the classes above each class (the reference ontology's), as the publication has them. */
  async function above(mapping) {
    const rows = await cypher(`MATCH (m:_OntologyModel {schema_id: $mapping})-[:HAS_CLASS]->(c:_OntologyClass) WHERE coalesce(m.standard_profile, '') <> ''
      RETURN c.class_name AS name, c.ancestors AS up, m.standard_profile AS profile`, { mapping })
    const top = new Set(rows.length ? JSON.parse(rows[0].profile).anchors.filter((a) => !a.parent).map((a) => a.name) : [])
    // a chain that does not reach the reference ontology gives no labels (backend standard_profile.label_chain)
    return Object.fromEntries(rows.map((r) => [r.name, JSON.parse(r.up || '[]')]).filter(([, up]) => up.length && top.has(up[up.length - 1]) && up.every((x) => /^[A-Za-z_가-힣][A-Za-z0-9_가-힣]*$/.test(x))))
  }

  /** A driver error in terms of what to do about it. */
  function explained(e, c) {
    if (/ConstraintValidationFailed/.test(String(e.code))) {
      return bad(`Neo4j의 고유 제약과 맞지 않아 「${c.class}」을(를) 적재하지 못했습니다. 온톨로지를 다시 발행한 뒤 실행하세요. 다시 발생하면 같은 클래스에 직접 만든 고유 제약이 있는지 확인하세요.`)
    }
    if (/^08|ServiceUnavailable|SessionExpired/.test(String(e.code))) return bad(`연결이 끊어졌습니다: ${String(e.message).split('\n')[0].slice(0, 200)}`, 502)
    return e
  }

  /** Nodes with the same value under a unique constraint as a row, not made by this load. */
  async function clashing(c, labels, rows) {
    const found = new Set()
    for (const k of await cypher("SHOW CONSTRAINTS YIELD type, labelsOrTypes, properties WHERE type CONTAINS 'UNIQUENESS' OR type CONTAINS 'NODE_KEY' RETURN labelsOrTypes[0] AS label, properties")) {
      if (!labels.includes(k.label) || !k.properties.every((p) => c.props.some((x) => x.property === p))) continue
      for (const x of await cypher(`UNWIND $rows AS r MATCH (n:${lab(k.label)}) WHERE ${k.properties.map((p) => { const i = c.props.findIndex((x) => x.property === p); return `n.${lab(p)} = ${c.props[i].kind.as(`r[${i + 1}]`)}` }).join(' AND ')} AND (n._load IS NULL OR n._load <> $mark) RETURN DISTINCT r[0] AS id`, { rows, mark: c.mark })) found.add(x.id)
    }
    return found
  }

  // the index the lookups below need (graph-store.js prepare). Named in them: with next to no nodes yet the planner
  // reads all of a label instead, for every row.
  const byId = (v, value) => `(${v}:_Entity {_source_id: ${value}}) USING INDEX ${v}:_Entity(_source_id)`
  async function indexed() {
    await prepare(driver(), database)
    await cypher('CALL db.awaitIndexes(600)')
  }

  /** work(rows) for every batch of a SELECT, `lanes` of them at once. When it returns or throws, none is under way any more. */
  async function laned(text, lanes, signal, work) {
    const flying = new Set()
    let failed = null
    try {
      const read = await sql()(text, { size: BATCH, signal }, async (rows) => {
        const one = work(rows).catch((e) => { failed = failed || e }).finally(() => flying.delete(one))
        flying.add(one)
        if (flying.size >= lanes) await Promise.race(flying)
        if (failed) throw failed
        signal.throwIfAborted()
      })
      await Promise.all(flying)
      if (failed) throw failed
      return read
    } finally { await Promise.all(flying) }
  }

  async function loadClass(c, up, step, run, signal, old) {
    const labels = ['_Entity', c.class, ...up], now = stamp()
    const stamps = ['created_at', 'updated_at'].filter((x) => !c.props.some((p) => p.property === x)) // a source's own column of that name wins
    const gone = (old.properties || []).filter((p) => nameable(p) && !c.props.some((x) => x.property === p) && !stamps.includes(p))
    // a row is a list: its id, then the values in the order of c.props
    const values = c.props.map((p, i) => `${lab(p.property)}: ${p.kind.as(`r[${i + 1}]`)}`)
    const always = [...values, '_load_run: $run', ...(stamps.includes('updated_at') ? ['updated_at: $now'] : [])]
    const FIND = `UNWIND $ids AS id MATCH ${byId('n', 'id')} RETURN id, n._load = $mark AS ours, n._load_run = $run AS done`
    const CREATE = `UNWIND $rows AS r CREATE (:${labels.map(lab).join(':')} {_source_id: r[0], _load: $mark, ${[...always, ...(stamps.includes('created_at') ? ['created_at: $now'] : [])].join(', ')}})`
    const UPDATE = `UNWIND $rows AS r MATCH ${byId('n', 'r[0]')} WHERE n._load = $mark
      SET n += {${[...gone.map((p) => `${lab(p)}: null`), '_load_gone: null', ...always].join(', ')}}, n:${labels.map(lab).join(':')}`
    const params = { mark: c.mark, run, now }
    const note = (kind, x) => { const e = `${kind}:${x}`; if (step.examples.length < 6 && !step.examples.includes(e)) step.examples.push(e) }
    const nk = c.keyColumns.length, flying = new Set() // the ids of each write under way
    const put = async (batch, count) => {
      // a node with this id that is not ours is left alone; one already written in this run is a second row with the same key
      const found = await cypher(FIND, { ids: [...batch.keys()], mark: c.mark, run }), there = new Set(found.filter((x) => x.ours).map((x) => x.id))
      for (const x of found) {
        const kind = x.ours ? x.done && 'duplicate' : !there.has(x.id) && 'conflict'
        if (kind && batch.delete(x.id)) { step[kind]++; note(kind, x.id) }
      }
      let made = [], kept = []
      for (const [key, r] of batch) (there.has(key) ? kept : made).push(r)
      const go = () => write([[UPDATE, kept], [CREATE, made]], params)
      await go().catch(async (e) => {
        if (!/ConstraintValidationFailed/.test(String(e.code))) throw e
        const others = await clashing(c, labels, [...kept, ...made])
        if (!others.size) throw e
        for (const x of others) { step.conflict++; note('conflict', x) }
        kept = kept.filter((r) => !others.has(r[0])); made = made.filter((r) => !others.has(r[0]))
        return go()
      })
      step.rows += kept.length + made.length
      step.done += count
    }
    const read = await laned(c.sql, LANES, signal, async (rows) => {
      const batch = new Map(), before = [...flying]
      for (const row of rows) {
        const keys = row.slice(0, nk)
        if (keys.includes(null)) { step.null_key++; continue }
        const key = idOf(c.class, keys)
        if (batch.has(key) || before.some((ids) => ids.has(key))) { step.duplicate++; note('duplicate', key); continue }
        const out = [key]
        for (let i = 0; i < c.props.length; i++) {
          const v = row[nk + i], x = v === null ? null : c.props[i].kind.send(v)
          if (x === undefined) step.bad_date++
          out.push(x === undefined ? null : x)
        }
        batch.set(key, out)
      }
      const ids = new Set(batch.keys())
      flying.add(ids)
      try { await put(batch, rows.length) } finally { flying.delete(ids) }
    }).catch((e) => { throw explained(e, c) })
    step.read_ms = read.read_ms
    if (old.load) step.kept = await clear(`MATCH (n:_Entity:${lab(c.class)}) WHERE n._load = $mark AND n._load_run <> $run`, { mark: c.mark, run })
  }

  /**
   * Delete the nodes `which` finds, all of them ours. To delete a node is to delete its relationships: one that somebody
   * else's hang on stays and is marked as gone (Studio does not read it as a row; a later load takes it up again). How many stayed.
   */
  async function clear(which, params) {
    await cypher(`${which} AND NOT EXISTS { (n)-[r]-() WHERE r._load IS NULL } CALL { WITH n DETACH DELETE n } IN TRANSACTIONS OF 5000 ROWS`, params)
    return int((await cypher(`${which} SET n._load_gone = true RETURN count(n) AS n`, params))[0].n)
  }

  async function loadRelation(r, step, run, signal, old) {
    const text = `UNWIND $rows AS r MATCH ${byId('a', 'r[0]')} WHERE a._load = $from MATCH ${byId('b', 'r[1]')} WHERE b._load = $to
      ${old.load ? `MERGE (a)-[e:${lab(r.relation)} {_load: $mark}]->(b) ON CREATE SET e.created_at = $now SET e._load_run = $run, e.updated_at = $now`
        : `CREATE (a)-[e:${lab(r.relation)} {_load: $mark, _load_run: $run, created_at: $now, updated_at: $now}]->(b)`} RETURN count(e) AS n`
    const now = stamp()
    // a pair may come twice (two rows with one key, two alternatives that join it): the source takes the second out when nothing is there to MERGE with
    const read = await laned(old.load ? r.sql : `SELECT DISTINCT * FROM (${r.sql}) AS pairs(${Array.from({ length: r.width }, (_, i) => `k${i}`).join(', ')})`, old.load ? 1 : LANES, signal, async (rows) => {
      const list = rows.map((x) => [idOf(r.from, x.slice(0, r.split)), idOf(r.to, x.slice(r.split))])
      const n = (await write([[text, list]], { from: r.fromMark, to: r.toMark, mark: r.mark, run, now })).reduce((sum, x) => sum + int(x.n), 0)
      step.no_end += rows.length - n; step.done += rows.length
    })
    step.read_ms = read.read_ms
    const mine = `MATCH (:_Entity:${lab(r.from)})-[e:${lab(r.relation)}]->() WHERE e._load = $mark`
    if (old.load) await cypher(`${mine} AND e._load_run <> $run CALL { WITH e DELETE e } IN TRANSACTIONS OF 5000 ROWS`, { mark: r.mark, run })
    step.rows = int((await cypher(`${mine} RETURN count(e) AS n`, { mark: r.mark }))[0].n)
  }

  /** Delete what one load made, and its entry. How many nodes had to stay. */
  async function remove(l) {
    let kept = 0
    if (l.kind === 'relation') await cypher(`MATCH ()-[e:${lab(l.name)}]->() WHERE e._load = $mark CALL { WITH e DELETE e } IN TRANSACTIONS OF 5000 ROWS`, { mark: l.load })
    else kept = await clear('MATCH (n:_Entity) WHERE n._load = $mark', { mark: l.load }) // not by the class: a renamed one has another label now
    await cypher(`MATCH (l:${REGISTRY}) WHERE l.load = $mark DELETE l`, { mark: l.load })
    return kept
  }
  /** The relationships loaded to or from a loaded class; without its nodes they are gone. */
  const touching = (l, have) => [...have.values()].filter((r) => r.kind === 'relation' && r.mapping === l.mapping && (r.from === l.name || r.to === l.name))

  async function run(p, todo, have) {
    const { signal } = job.abort, up = await above(p.doc.mapping), number = neo4j.int(Date.now()), t0 = Date.now()
    const items = [...todo.classes.map((c) => ({ kind: 'class', name: c.class, x: c })), ...todo.relations.map((r) => ({ kind: 'relation', name: r.relation, x: { ...r, fromMark: p.classes[r.from].mark, toMark: p.classes[r.to].mark } }))]
    // loaded from the same table for a class that has another name now: its nodes hold the ids' and keys' places
    for (const l of [...have.values()]) {
      if (l.kind !== 'class' || p.classes[l.name] || !todo.classes.some((c) => c.source === l.source)) continue
      for (const o of [...touching(l, have), l]) { await remove(o); have.delete(o.load) }
    }
    for (const [i, { kind, name, x }] of items.entries()) {
      signal.throwIfAborted()
      let old = have.get(x.mark) || {}
      const step = Object.assign(job.steps[i], { state: 'running', rows: 0, done: 0, null_key: 0, duplicate: 0, conflict: 0, kept: 0, bad_date: 0, no_end: 0, examples: [] }), started = Date.now()
      const about = { mapping: p.doc.mapping, ontology: p.doc.name, kind, name, from: x.from && kind === 'relation' ? x.from : null, to: x.to || null }
      try {
        // another table or another key: the rows that are there are not these
        if (old.loaded_at && kind === 'class' && (old.source !== x.source || JSON.stringify(old.keys) !== JSON.stringify(x.keys))) {
          for (const l of [...touching(old, have), old]) { await remove(l); have.delete(l.load) }
          old = {}
        }
        await register(x.mark, { ...about, state: 'loading', problem: null, ...(old.loaded_at ? {} : { read: 'source' }) })
        await (kind === 'class' ? loadClass(x, up[name] || [], step, number, signal, old) : loadRelation(x, step, number, signal, old))
        const { state, kind: k, name: n, from, to, done, expected, read_ms, ...counts } = step
        await register(x.mark, { ...counts, state: 'ready', shape: x.shape, seconds: Math.max(0.1, (Date.now() - started) / 1000), loaded_at: new Date().toISOString(),
          ...(kind === 'class' ? { source: x.source, keys: x.keys, properties: x.props.map((q) => q.property) } : {}) })
        Object.assign(step, { state: 'done', seconds: (Date.now() - started) / 1000 })
      } catch (e) {
        step.state = signal.aborted ? 'cancelled' : 'failed'
        const why = signal.aborted ? '취소' : String(e.message).split('\n')[0].slice(0, 300)
        // the copy that was there is whole, some rows newer than others; of a first one only a part is there
        await (old.loaded_at ? register(x.mark, { state: 'stopped', problem: why }) : remove({ load: x.mark, kind, name })).then(() => { step.left = old.loaded_at ? 'previous' : 'nothing' }, () => { step.left = 'part' })
        throw e
      }
    }
    log(`Neo4j 적재 — ${p.doc.name}: 클래스 ${todo.classes.length}개 · 관계 ${todo.relations.length}개, 노드 ${job.steps.filter((s) => s.kind === 'class').reduce((n, s) => n + s.rows, 0)}개, ${Date.now() - t0} ms`)
  }

  const free = () => { if (busy) throw bad('적재 또는 적재본 삭제가 실행 중입니다. 끝난 뒤에 실행하세요.', 409, 'busy') }

  /** Starts, and answers at once. Above CONFIRM_ROWS only with `accept`: the person has seen how many. */
  async function start(mapping, { classes: names, accept, expected } = {}) {
    sql(); free(); busy = true
    try {
      const have = await registry(mapping), p = await planOf(mapping), todo = chosen(p, names, have)
      const steps = [...todo.classes.map((c) => ({ kind: 'class', name: c.class, state: 'waiting' })), ...todo.relations.map((r) => ({ kind: 'relation', name: r.relation, from: r.from, to: r.to, state: 'waiting' }))]
      const mine = job = { mapping, name: p.doc.name, state: 'counting', started: Date.now(), steps, error: null, datasources: [...new Set(todo.classes.map((c) => c.datasource))], abort: new AbortController() }
      ;(async () => {
        if (!accept) {
          const e = await estimate(mapping, todo.classes.map((c) => c.class), mine.abort.signal)
          for (const c of e.classes) steps.find((s) => s.kind === 'class' && s.name === c.class).expected = c.rows
          if (e.confirm) throw Object.assign(bad(e.rows === null ? '행 수를 확인하지 못한 테이블이 있습니다. 확인한 뒤 실행하세요.' : `${say(e.rows)}행입니다. ${say(CONFIRM_ROWS)}행을 넘는 적재는 확인한 뒤 실행하세요.`), { code: 'confirm' })
        } else for (const s of steps) if (s.kind === 'class' && expected) s.expected = Number(expected[s.name]) || null
        mine.state = 'running'
        await indexed()
        await run(p, todo, have)
        mine.state = 'done'
      })().catch((e) => {
        mine.state = mine.abort.signal.aborted ? 'cancelled' : 'failed'
        if (mine.state === 'failed') { mine.error = String(e.message).split('\n')[0].slice(0, 400); mine.code = e.code === 'confirm' ? 'confirm' : undefined; log(`Neo4j 적재가 중단되었습니다: ${mine.error}`) }
      }).finally(() => { mine.ended = Date.now(); busy = false })
      return { job: progress() }
    } catch (e) { busy = false; throw e }
  }

  function cancel() {
    if (!job || job.ended) throw bad('실행 중인 적재가 없습니다.', 409)
    job.abort.abort(bad('취소'))
    return { job: progress() }
  }

  /** Where Studio reads a class: 'source' (its table, now) or 'copy' (what was loaded). */
  async function read(mapping, name, from) {
    if (!['source', 'copy'].includes(from)) throw bad('조회 위치는 원천(source) 또는 적재본(copy) 중에서 선택하세요.')
    const p = await planOf(mapping), c = p.classes[name], l = c && (await registry(mapping)).get(c.mark)
    if (!c) throw bad(`연결 정보에 없는 클래스입니다: ${name}`, 404)
    if (from === 'copy' && !(l && l.loaded_at && l.source === c.source)) throw bad('적재가 끝난 클래스만 적재본에서 조회할 수 있습니다.')
    if (l) await register(c.mark, { read: from })
    return { class: name, read: from }
  }

  /** Delete loaded copies: of these classes, with every relationship loaded to or from them; or of a mark in `left`. */
  async function drop(mapping, names, marks) {
    free(); busy = true
    try {
      const all = await registry(marks ? null : mapping), have = [...all.values()]
      const nodes = have.filter((l) => l.kind === 'class' && (marks ? marks.includes(l.load) : !names || names.includes(l.name)))
      const rels = new Set([...have.filter((l) => l.kind === 'relation' && marks && marks.includes(l.load)), ...nodes.flatMap((l) => touching(l, all))])
      let kept = 0
      for (const l of [...rels, ...nodes]) kept += await remove(l)
      return { classes: nodes.length, relations: rels.size, kept }
    } finally { busy = false }
  }

  /** After a mapping was stored: a property that is personal data now is taken out of the copy too. */
  const mapped = (mapping) => withdraw(mapping).catch((e) => log(`Neo4j 적재본의 개인정보 속성을 확인하지 못했습니다: ${e.message}`))
  async function withdraw(mapping) {
    const have = [...(await registry(mapping)).values()].filter((l) => l.kind === 'class' && l.properties)
    if (!have.length) return
    const { classes, doc } = await planOf(mapping)
    for (const l of have) {
      const c = doc.classes.find((x) => x.class === l.name), hidden = c ? c.properties.filter((p) => p.pii).map((p) => p.property) : []
      const out = l.properties.filter((p) => nameable(p) && (hidden.includes(p) || (p === 'name' && hidden.includes(c.label_property))))
      if (!out.length || (classes[l.name].reason === 'name')) continue
      await cypher(`MATCH (n:_Entity:${lab(l.name)}) WHERE n._load = $mark CALL { WITH n REMOVE ${out.map((p) => `n.${lab(p)}`).join(', ')} } IN TRANSACTIONS OF 5000 ROWS`, { mark: l.load })
      await register(l.load, { properties: l.properties.filter((p) => !out.includes(p)) })
      log(`Neo4j 적재본 — ${l.name}: 개인정보로 지정된 속성 ${out.length}개를 삭제했습니다`)
    }
  }

  async function close() {
    if (job && !job.ended) { job.abort.abort(bad('취소')); for (let i = 0; i < 50 && busy; i++) await new Promise((r) => setTimeout(r, 100)) }
  }

  /** Is this datasource being read? Its tables cannot be dropped then. */
  const reading = (datasource) => !!job && !job.ended && job.datasources.includes(datasource)

  return { list, estimate, start, cancel, read, drop, mapped, progress, reading, close }
}

module.exports = { createLoads, plan, relationCondition, kindOf, KINDS, idOf, REGISTRY, CONFIRM_ROWS }
