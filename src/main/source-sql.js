'use strict'
// text2sql `direct-sql` for this package: one read-only SELECT over the data fabric's source tables,
// answered by Ontological itself.
//
// How the fabric reaches a source: `CREATE DATASOURCE erp …` imports the source's tables as foreign
// tables into the schema `erp` of Ontological's database, and virtual nodes read those. A SELECT over
// `erp.purchase_order` is the fabric's own SQL surface, and the engine answers it as a fabric statement —
//   QUERY FABRIC WITH {datasource: $datasource, max_rows: $max_rows, max_bytes: $max_bytes} <the SELECT>
// — sent over Bolt with the app's driver like every other fabric statement (SHOW DATASOURCES, CREATE
// VIRTUAL NODE …): this process opens no PostgreSQL connection and holds no role or password of its own
// (ontological-layering rule). Studio's SQL tools (ontology_query_datasource_sql, entity resolution,
// quality checks) send theirs here.
//
// What the engine keeps (patches/ontological/0010, engine/src/fabric/query.rs): one SELECT/WITH; run as
// og_source_reader (no login, SELECT on the datasources' foreign tables only, granted as datasources bring
// tables in) in a read-only subtransaction that is always rolled back; no other relation (catalogs,
// og_catalog/og_data, local tables) and no pg_*/og_* function; the statement timer; max_rows (`truncated`)
// and max_bytes (54000). Its errors end in "[SQLSTATE xxxxx(, position n)]", which this module turns
// back into the HTTP codes the route has always answered with.
//
// What stays here: the app's own limits (studio.env), a statement check that answers at once in the
// app's words (the engine checks again), at most `concurrency` statements at a time, and cancelling a
// statement whose caller went away (closing the session sends RESET; the gateway cancels the query here
// and at the source).
const neo4j = require('neo4j-driver')

const DEFAULT_TIMEOUT_SEC = 60
const DEFAULT_MAX_ROWS = 1000
// What one statement may send back, all rows together (the engine stops building the answer past it).
const DEFAULT_MAX_BYTES = 64 << 20

const HEAD = 'QUERY FABRIC WITH {datasource: $datasource, max_rows: $max_rows, max_bytes: $max_bytes}\n'

const bad = (msg, status = 400, extra = {}) => Object.assign(new Error(msg), { status, ...extra })

// The same words Studio's own precheck refuses (datasource_exec._FORBIDDEN_SQL_KEYWORDS, minus REPLACE —
// here a word in a string or a quoted name does not count, and replace() is a string function), plus INTO
// (SELECT … INTO creates a table).
const WRITE_WORDS = new Set(['insert', 'update', 'delete', 'merge', 'truncate', 'drop', 'alter', 'create', 'grant',
  'revoke', 'copy', 'call', 'exec', 'execute', 'load', 'into'])

/**
 * Lexes `sql` the way PostgreSQL does for what matters here — strings ('…', E'…' with backslash escapes,
 * $tag$…$tag$), quoted names, -- and nested /* comments — and returns the statement without a trailing
 * semicolon. Throws a 400 for anything but one SELECT/WITH statement. (The engine's check_statement
 * follows the same rules; this one answers before a round trip, in the app's language.)
 */
function checkStatement(sql) {
  if (typeof sql !== 'string') throw bad('sql 은 문자열이어야 합니다')
  let text = sql.trim()
  while (text.endsWith(';')) text = text.slice(0, -1).trimEnd()
  if (!text) throw bad('SQL 이 비어 있습니다')
  const tokens = []
  let depth = 0
  let i = 0
  const n = text.length
  const isWordStart = (c) => /[A-Za-z_\u0080-￿]/.test(c)
  const isWordChar = (c) => /[A-Za-z0-9_$\u0080-￿]/.test(c)
  const quoted = (q, backslash) => {
    // i is at the opening quote
    i++
    for (;;) {
      if (i >= n) throw bad(q === '"' ? '닫히지 않은 큰따옴표 이름이 있습니다' : '닫히지 않은 문자열이 있습니다')
      const c = text[i]
      if (backslash && c === '\\') { i += 2; continue }
      if (c === q) {
        if (text[i + 1] === q) { i += 2; continue }
        i++
        return
      }
      i++
    }
  }
  while (i < n) {
    const c = text[i]
    const d = text[i + 1]
    if (/\s/.test(c)) { i++; continue }
    if (c === '-' && d === '-') { const j = text.indexOf('\n', i); i = j < 0 ? n : j + 1; continue }
    if (c === '/' && d === '*') {
      let level = 1
      i += 2
      while (i < n && level) {
        if (text[i] === '/' && text[i + 1] === '*') { level++; i += 2 } else if (text[i] === '*' && text[i + 1] === '/') { level--; i += 2 } else i++
      }
      if (level) throw bad('닫히지 않은 주석(/* … */)이 있습니다')
      continue
    }
    if (c === "'") { quoted("'", false); tokens.push({ t: 'lit' }); continue }
    if (c === '"') { quoted('"', false); tokens.push({ t: 'name' }); continue }
    if (c === '$') {
      const m = /^\$([A-Za-z_\u0080-￿][A-Za-z0-9_\u0080-￿]*)?\$/.exec(text.slice(i))
      if (m) {
        const end = text.indexOf(m[0], i + m[0].length)
        if (end < 0) throw bad('닫히지 않은 $…$ 문자열이 있습니다')
        i = end + m[0].length
        tokens.push({ t: 'lit' })
        continue
      }
      i++
      tokens.push({ t: 'sym', v: c })
      continue
    }
    if (isWordStart(c)) {
      const start = i
      while (i < n && isWordChar(text[i])) i++
      const w = text.slice(start, i)
      // E'…' takes backslash escapes; B'…', X'…', N'…', U&'…' / U&"…" are ordinary quotes after a prefix
      if (text[i] === "'" && /^[eE]$/.test(w)) { quoted("'", true); tokens.push({ t: 'lit' }); continue }
      if (text[i] === "'" && /^[bBxXnN]$/.test(w)) { quoted("'", false); tokens.push({ t: 'lit' }); continue }
      if (/^[uU]$/.test(w) && text[i] === '&' && (text[i + 1] === "'" || text[i + 1] === '"')) {
        i++
        const q = text[i]
        quoted(q, false)
        tokens.push({ t: q === '"' ? 'name' : 'lit' })
        continue
      }
      tokens.push({ t: 'word', v: w.toLowerCase() })
      continue
    }
    if (c === ';') throw bad('한 번에 한 문장만 실행할 수 있습니다(세미콜론)')
    if (c === '(') depth++
    if (c === ')' && --depth < 0) throw bad('괄호가 맞지 않습니다')
    tokens.push({ t: 'sym', v: c })
    i++
  }
  if (depth !== 0) throw bad('괄호가 맞지 않습니다')
  let k = 0
  while (k < tokens.length && tokens[k].t === 'sym' && tokens[k].v === '(') k++
  const head = tokens[k]
  if (!head || head.t !== 'word' || (head.v !== 'select' && head.v !== 'with')) {
    throw bad('조회(SELECT 또는 WITH) 한 문장만 실행할 수 있습니다')
  }
  const write = tokens.find((x) => x.t === 'word' && WRITE_WORDS.has(x.v))
  if (write) throw bad(`읽기 전용입니다 — ${write.v.toUpperCase()} 는 쓸 수 없습니다(조회만)`)
  return text
}

/** HTTP status for a SQLSTATE the engine reported. */
function statusOf(state) {
  const code = String(state || '')
  if (code === '57014') return 408                                 // canceled: the statement timer (or a cancel)
  if (code === '42501') return 403                                 // not the reader's to read or call
  if (code === '54000') return 413                                 // the result is larger than max_bytes
  if (/^(08|HV)/.test(code)) return 502                            // the source behind a foreign table
  if (/^(28|53|57P)/.test(code)) return 503                        // the source refused the login, too many connections, shutting down
  if (/^[0-9A-Z]{5}$/.test(code)) return 400                       // the statement itself
  return 503
}

// "<message> [SQLSTATE 42703, position 8]" — the engine's way of carrying the state through Bolt, whose
// FAILURE has a Neo4j code and a message only. A timeout arrives inside the gateway's own sentence.
const TAG = /\s*\[SQLSTATE ([0-9A-Z]{5})(?:, position (\d+))?\]/

/**
 * What a failed QUERY FABRIC said: {state, position, message, status}. `state` is null when the error did
 * not come from the statement (no connection, an engine that does not know it); `status` is then decided
 * from the driver's / gateway's code.
 */
function engineError(e) {
  const raw = String(e && e.message || e)
  const m = TAG.exec(raw)
  const gwCode = String(e && e.code || '')
  if (m) {
    // the engine's sentence (the gateway may have wrapped it: "the query ran past … (<sentence>)")
    const inner = /\(([^()]*\[SQLSTATE [0-9A-Z]{5}[^()]*\])\)\s*$/.exec(raw)
    const message = (inner ? inner[1] : raw).replace(TAG, '').trim()
    return { state: m[1], position: m[2] ? Number(m[2]) : undefined, message, status: statusOf(m[1]) }
  }
  let status = 503
  if (gwCode === 'Neo.ClientError.Transaction.TransactionTimedOut') status = 408
  else if (gwCode === 'Neo.ClientError.Security.Forbidden') status = 403
  else if (gwCode === 'Neo.ClientError.Security.Unauthorized') status = 503
  else if (gwCode === 'Neo.ClientError.Statement.SyntaxError' && /QUERY FABRIC|clause keyword/.test(raw)) status = 503 // an engine without the statement
  else if (gwCode.startsWith('Neo.ClientError.')) status = 400
  else if (gwCode.startsWith('Neo.DatabaseError.')) status = 502
  return { state: null, position: undefined, message: raw.replace(/^.*?(ERROR:\s*)/s, '').trim(), status }
}

/** Bolt values as the agent should see them: integers as numbers while they are exact, else as text. */
function value(v) {
  if (neo4j.isInt(v)) return v.inSafeRange() ? v.toNumber() : v.toString()
  if (Array.isArray(v)) return v.map(value)
  if (v && typeof v === 'object') {
    if (v.labels && v.properties) return value(v.properties) // a json value shaped like a node: its fields
    const o = {}
    for (const [k, x] of Object.entries(v)) o[k] = value(x)
    return o
  }
  return v
}

/**
 * @param {object} o
 * @param {() => object} o.getDriver  the app's neo4j driver (Bolt to Ontological)
 * @param {number} [o.timeoutSec]     statement timeout, and the most a request may ask for
 * @param {number} [o.maxRows]        row cap, and the most a request may ask for
 * @param {number} [o.maxBytes]       what one answer may hold, all values together
 */
function createSourceSql({ getDriver, timeoutSec = DEFAULT_TIMEOUT_SEC, maxRows = DEFAULT_MAX_ROWS, maxBytes = DEFAULT_MAX_BYTES, concurrency = 4, log = () => {} }) {
  if (typeof getDriver !== 'function') throw new Error('createSourceSql: getDriver is required')

  // At most `concurrency` statements at once; the rest wait their turn.
  let running = 0
  const waiting = []
  const acquire = () => (running < concurrency ? (running++, Promise.resolve()) : new Promise((r) => waiting.push(r)))
  const release = () => { const next = waiting.shift(); if (next) next(); else running-- }

  /**
   * @param {object} body   {sql, datasource?, max_sql_seconds?, max_rows?}
   * @param {string[]} names the datasources there are (SHOW DATASOURCES)
   * @param {{signal?: AbortSignal}} [opt] aborting cancels the statement (the caller went away)
   */
  async function query(body, names, { signal } = {}) {
    if (!body || typeof body !== 'object' || Array.isArray(body)) throw bad('JSON 객체 {sql, datasource} 를 보내세요')
    const original = body.sql
    const statement = checkStatement(original)
    const datasource = body.datasource === undefined || body.datasource === null ? '' : String(body.datasource).trim()
    if (datasource && !/^[a-z_][a-z0-9_]*$/.test(datasource)) throw bad(`데이터소스 이름이 올바르지 않습니다: ${JSON.stringify(datasource)}`)
    const known = names.filter((x) => /^[a-z_][a-z0-9_]*$/.test(x))
    if (datasource && !known.includes(datasource)) throw bad(`데이터소스 ${datasource} 가 없습니다. 있는 데이터소스: ${known.join(', ') || '(없음)'}`, 404)
    const seconds = Math.max(1, Math.min(timeoutSec, Number(body.max_sql_seconds) > 0 ? Number(body.max_sql_seconds) : timeoutSec))
    const cap = Math.max(1, Math.min(maxRows, Number.isInteger(body.max_rows) && body.max_rows > 0 ? body.max_rows : maxRows))

    await acquire()
    let session = null
    let canceled = null
    let stop = null
    const stopped = new Promise((_, reject) => { stop = reject })
    stopped.catch(() => {})
    const cancel = (why) => {
      if (canceled) return
      canceled = why
      // closing a session with a statement in flight sends RESET: the gateway cancels it, here and at the source
      if (session) session.close().catch(() => {})
      stop(new Error(why))
    }
    // the statement timer ends the statement in the engine; this is for an engine or a source that does not answer
    const deadline = setTimeout(() => cancel('deadline'), seconds * 1000 + 3000)
    const onAbort = () => cancel('aborted')
    if (signal) { if (signal.aborted) onAbort(); else signal.addEventListener('abort', onAbort, { once: true }) }
    const t0 = Date.now()
    try {
      if (canceled) throw new Error(canceled)
      session = getDriver().session({ defaultAccessMode: neo4j.session.READ })
      const run = session.run(HEAD + statement,
        { datasource: datasource || null, max_rows: neo4j.int(cap), max_bytes: neo4j.int(maxBytes) },
        { timeout: seconds * 1000 })
      const result = await Promise.race([run, stopped])
      const rec = result.records[0]
      if (!rec) throw bad('엔진이 QUERY FABRIC 에 답을 돌려주지 않았습니다', 502)
      const rows = value(rec.get('rows'))
      return {
        status: 'success', sql: original, validated_sql: statement, datasource: datasource || null,
        columns: value(rec.get('columns')), rows, row_count: rows.length, returned_row_count: rows.length,
        truncated: !!rec.get('truncated'), max_rows_cap: cap, execution_time_ms: Date.now() - t0, error_message: null, formatted_summary: null,
      }
    } catch (e) {
      if (e.status) throw e
      if (canceled === 'aborted') throw bad('요청이 취소되었습니다', 499)
      if (canceled === 'deadline') throw bad(`시간 제한(${seconds}초)을 넘겨 취소했습니다 — 범위를 좁혀 다시 시도하세요 (엔진이 제때 답하지 않음)`, 408)
      const { state, position, message, status } = engineError(e)
      let msg = message
      if (status === 408) msg = `시간 제한(${seconds}초)을 넘겨 취소했습니다 — 범위를 좁혀 다시 시도하세요 (${msg})`
      else if (status === 403) msg = `${msg} — 이 경로는 데이터소스의 원천 표만 읽을 수 있습니다`
      else if (status === 413) msg = `결과가 너무 큽니다(${Math.round(maxBytes / 1048576)} MB 초과) — 열이나 행을 줄이거나 집계해서 다시 시도하세요`
      else if (status === 502) msg = `원천에서 읽지 못했습니다: ${msg}`
      else if (status === 503 && !state) msg = `원천 SQL 경로(Ontological QUERY FABRIC)를 쓸 수 없습니다: ${msg}`
      if (!state && status >= 500) log(`source-sql: ${message}`)
      throw bad(msg, status, { code: state || undefined, position })
    } finally {
      clearTimeout(deadline)
      if (signal) signal.removeEventListener('abort', onAbort)
      // after an answer the connection goes back to the pool; after a cancel, close() already sent RESET
      if (session && !canceled) await session.close().catch(() => {})
      release()
    }
  }

  return {
    query,
    config: { timeoutSec, maxRows, maxBytes },
    close: async () => {},
  }
}

module.exports = { createSourceSql, checkStatement, statusOf, engineError, HEAD, DEFAULT_TIMEOUT_SEC, DEFAULT_MAX_ROWS, DEFAULT_MAX_BYTES }
