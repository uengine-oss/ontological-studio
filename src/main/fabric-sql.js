'use strict'
// Read-only SQL over the fabric's foreign tables, for the Studio features that speak SQL: the
// text2sql `direct-sql` route (behavior templates, query preview, class bindings) and MindsDB-style
// views (`POST /api/query` CREATE/DROP VIEW mindsdb.*). Off unless studio.env says
// FABRIC_BRIDGE_SQL=true — without it the bridge keeps answering 501 (HANDOVER §6).
//
// Queries run in the Ontological DB, where each datasource is a schema of foreign tables
// (telecom_oss.svc_circuit …) and the FDWs push down what they can. One exception goes to a source
// as text (remote()): a query whose tables are all on one Databricks warehouse, which Studio has
// already scope-checked and translated (patches/studio-backend 0017) — one read-only SELECT through
// databricks_fdw_remote_query, which refuses anything else; on any error Studio runs the original
// here instead. They run as og_fabric_sql, a login role that can read those schemas and own views in
// `mindsdb` and nothing else — not og_catalog, not the graph, not the user mappings' passwords.
// The superuser connection only grants, it never runs the caller's text.

const ROLE = 'og_fabric_sql'
const VIEWS = 'mindsdb'
// A bare word that is one of these stays a keyword even when a source has a column of that name.
const KEYWORDS = new Set(('select from where and or not in is null as on join left right inner outer full cross group by order ' +
  'having limit offset union all distinct case when then else end exists between like ilike with asc desc true false ' +
  'interval date time timestamp cast any some fetch first next rows row only over partition window filter values using natural lateral').split(' '))

function createFabricSql({ pg, host, port, database, superuser, superPassword, password, timezone = 'UTC', maxRows = 1000, log = () => {} }) {
  const admin = new pg.Pool({ host, port, database, user: superuser, password: superPassword, max: 1, idleTimeoutMillis: 30000 })
  const ro = new pg.Pool({ host, port, database, user: ROLE, password, max: 4, idleTimeoutMillis: 30000 })
  // A connection PostgreSQL drops (a backend crashed, the server restarted) emits 'error'. With
  // no listener Node throws it, and the whole project process — every running agent turn with
  // it — goes down. Log it; the pool replaces the connection and the query that was on it fails.
  const dropped = (e) => log(`fabric sql: 연결이 끊어짐 — ${e && e.message}`)
  admin.on('error', dropped)
  ro.on('error', dropped)
  const types = {
    getTypeParser(oid, format) {
      if (oid === 20 || oid === 1700) return (v) => { const n = Number(v); return Number.isSafeInteger(n) || oid === 1700 ? n : v }
      if (oid === 1082 || oid === 1114) return (v) => v // date, timestamp: as the source wrote them
      return pg.types.getTypeParser(oid, format)
    },
  }
  let ready = null
  let catalog = { at: 0, schemas: [], names: new Map() }

  async function setup() {
    const lit = password.replace(/'/g, "''")
    await admin.query(`DO $$ BEGIN
        IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '${ROLE}') THEN
          CREATE ROLE ${ROLE} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT PASSWORD '${lit}';
        ELSE
          ALTER ROLE ${ROLE} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT PASSWORD '${lit}';
        END IF;
      END $$`)
    // Joins across sources are done here, in PostgreSQL: with the server's 8MB a few hundred
    // thousand rows already sorted on disk. Only this role gets more (connections × work_mem).
    await admin.query(`ALTER ROLE ${ROLE} SET work_mem = '64MB'`)
    await admin.query(`CREATE SCHEMA IF NOT EXISTS ${VIEWS} AUTHORIZATION ${ROLE}`)
    // databricks_fdw 0.2 runs one statement whole on the warehouse (remote()). An installed 0.1
    // gets the function by updating; only this role may call it, and only through remote() —
    // prepare() refuses the name in caller text, which could otherwise reach any remote table.
    await admin.query(`DO $$ BEGIN
        IF EXISTS (SELECT 1 FROM pg_extension e JOIN pg_available_extensions a ON a.name = e.extname
                    WHERE e.extname = 'databricks_fdw' AND a.default_version <> e.extversion) THEN
          ALTER EXTENSION databricks_fdw UPDATE;
        END IF;
        IF to_regprocedure('public.databricks_fdw_remote_query(text,text)') IS NOT NULL THEN
          REVOKE ALL ON FUNCTION public.databricks_fdw_remote_query(text, text) FROM PUBLIC;
          GRANT EXECUTE ON FUNCTION public.databricks_fdw_remote_query(text, text) TO ${ROLE};
        END IF;
      END $$`).catch((e) => log(`fabric sql: databricks_fdw 원격 실행 준비 실패 — ${e.message}`))
  }

  // Datasource schemas, their grants, and the mixed-case names a MySQL-minded query writes bare.
  async function refresh(force) {
    if (!ready) ready = setup().catch((e) => { ready = null; throw e })
    await ready
    if (!force && Date.now() - catalog.at < 30000) return catalog
    // og_fabric's registrations; an engine from before it keeps them in its own catalog (postgres.js migrateFabric)
    const registry = (await admin.query(`SELECT to_regclass('fabric.datasource') IS NOT NULL AS own`)).rows[0].own ? 'fabric' : 'og_catalog'
    const { rows } = await admin.query(
      `SELECT n.nspname AS schema FROM pg_namespace n
        WHERE n.nspname IN (SELECT name FROM ${registry}.datasource) OR n.nspname LIKE 'og\\_ext\\_%'
        ORDER BY 1`)
    const schemas = rows.map((r) => r.schema)
    for (const s of schemas) {
      const q = '"' + s.replace(/"/g, '""') + '"'
      await admin.query(`GRANT USAGE ON SCHEMA ${q} TO ${ROLE}; GRANT SELECT ON ALL TABLES IN SCHEMA ${q} TO ${ROLE}`)
    }
    const names = new Map()
    const { rows: ns } = await admin.query(
      `SELECT DISTINCT x FROM (
         SELECT c.relname::text AS x FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname = ANY($1)
         UNION ALL
         SELECT a.attname::text FROM pg_attribute a JOIN pg_class c ON c.oid = a.attrelid JOIN pg_namespace n ON n.oid = c.relnamespace
          WHERE n.nspname = ANY($1) AND a.attnum > 0 AND NOT a.attisdropped) t
        `, [[...schemas, VIEWS]])
    for (const { x } of ns) {
      const k = x.toLowerCase()
      names.set(k, [...(names.get(k) || []), x])
    }
    catalog = { at: Date.now(), schemas: schemas.filter((s) => !s.startsWith('og_ext_')), names }
    return catalog
  }

  // MySQL/MindsDB habits → PostgreSQL: `ident` → "ident", bare TB_NODE → "TB_NODE" when the source
  // spells it that way. Also finds a second statement, which is refused.
  // A word written exactly as a source spells it wins (cbl_sn and CBL_SN both exist here); otherwise
  // the one spelling there is; with several and none exact, the word stays as written.
  const spell = (names, w) => {
    const all = names.get(w.toLowerCase()) || []
    const exact = all.includes(w) ? w : all.length === 1 ? all[0] : null
    return exact && exact !== exact.toLowerCase() ? exact : null
  }
  function normalize(text, names) {
    const sql = text.trim().replace(/;+\s*$/, '')
    let out = '', i = 0, statements = 1
    const n = sql.length
    while (i < n) {
      const c = sql[i]
      if (c === "'") {
        let j = i + 1
        while (j < n && !(sql[j] === "'" && sql[j + 1] !== "'")) j += sql[j] === "'" ? 2 : 1
        out += sql.slice(i, j + 1); i = j + 1
      } else if (c === '"') {
        const j = sql.indexOf('"', i + 1); const end = j < 0 ? n : j + 1
        out += sql.slice(i, end); i = end
      } else if (c === '`') {
        const j = sql.indexOf('`', i + 1); const end = j < 0 ? n : j
        const w = sql.slice(i + 1, end)
        const known = spell(names, w)
        out += '"' + (known || w).replace(/"/g, '""') + '"'
        i = end + 1
      } else if (/[A-Za-z_]/.test(c)) {
        let j = i + 1
        while (j < n && /[A-Za-z0-9_$]/.test(sql[j])) j++
        const w = sql.slice(i, j)
        const known = spell(names, w)
        const prev = out.trimEnd().slice(-2)
        out += known && !KEYWORDS.has(w.toLowerCase()) && !prev.endsWith('::') ? `"${known}"` : w
        i = j
      } else {
        if (c === ';') statements++
        out += c; i++
      }
    }
    return { sql: out, statements }
  }

  // `SELECT * FROM `ds` ( inner )` is MindsDB's passthrough: inner runs on ds.
  function unwrap(sql, datasource) {
    const m = String(sql || '').trim().replace(/;+\s*$/, '').match(/^SELECT\s+\*\s+FROM\s+[`"]?([A-Za-z0-9_]+)[`"]?\s*\(([\s\S]*)\)\s*$/i)
    return m ? { sql: m[2].trim(), datasource: m[1] } : { sql: String(sql || '').trim(), datasource }
  }

  function bad(message) { return Object.assign(new Error(message), { status: 400 }) }

  async function prepare(text, datasource) {
    let cat = await refresh(false)
    const u = unwrap(text, datasource)
    // registered since the list was read (it is kept for 30 s): read it again before saying it is not there
    if (u.datasource && u.datasource !== VIEWS && !cat.schemas.includes(u.datasource)) cat = await refresh(true)
    const ds = u.datasource && u.datasource !== VIEWS && cat.schemas.includes(u.datasource) ? u.datasource : ''
    if (u.datasource && u.datasource !== VIEWS && !ds) throw bad(`datasource '${u.datasource}' is not registered in the fabric`)
    const norm = normalize(u.sql, cat.names)
    if (norm.statements > 1) throw bad('one statement only')
    if (!/^\(*\s*(SELECT|WITH|VALUES)\b/i.test(norm.sql)) throw bad('only SELECT / WITH queries run here')
    if (/databricks_fdw_remote_query/i.test(norm.sql)) throw bad('databricks_fdw_remote_query is not callable here')
    // the named datasource first, so its unqualified tables win; then views and the other sources
    const path = [...(ds ? [ds] : []), VIEWS, ...cat.schemas.filter((s) => s !== ds)].map((s) => '"' + s.replace(/"/g, '""') + '"').join(', ')
    return { sql: norm.sql, path, ds }
  }

  async function withRole(readOnly, seconds, path, fn) {
    const client = await ro.connect()
    // a checked-out client has no pool listener: its own, and a broken one is not reused
    let broken = null
    const onError = (e) => { broken = e; dropped(e) }
    client.on('error', onError)
    try {
      await client.query(readOnly ? 'BEGIN READ ONLY' : 'BEGIN')
      await client.query(`SET LOCAL statement_timeout = ${Math.max(1, Math.min(300, seconds | 0 || 60)) * 1000}`)
      await client.query(`SET LOCAL search_path = ${path}`)
      // the zone "today"/"yesterday" mean in (CURRENT_DATE, now()::date) and zone-less source columns are in
      await client.query('SELECT set_config($1, $2, true)', ['TimeZone', timezone])
      const r = await fn(client)
      await client.query('COMMIT')
      return r
    } catch (e) {
      await client.query('ROLLBACK').catch((re) => { broken = broken || re })
      throw e
    } finally {
      client.removeListener('error', onError)
      // keep a listener until the socket is gone: a late 'error' must not throw either
      if (broken) client.on('error', () => {})
      client.release(broken || undefined)
    }
  }

  async function query(text, datasource, seconds) {
    const t0 = Date.now()
    let p = await prepare(text, datasource)
    const exec = (pp) => withRole(true, seconds, pp.path, (c) => c.query({ text: `SELECT * FROM (${pp.sql}\n) og_q LIMIT ${maxRows}`, rowMode: 'array', types }))
    let r
    try { r = await exec(p) } catch (e) {
      // a datasource registered since the last grant: grant again once and retry
      if (!/permission denied|does not exist/.test(String(e.message))) throw e
      await refresh(true); p = await prepare(text, datasource)
      r = await exec(p)
    }
    log(`fabric sql ${p.ds || '*'} → ${r.rowCount} rows`)
    return { columns: r.fields.map((f) => f.name), rows: r.rows, row_count: r.rowCount, execution_time_ms: Date.now() - t0 }
  }

  /**
   * Every row of a SELECT made in here (neo4j-load.js; never a caller's text), `size` at a time — query() stops at
   * maxRows. take(rows) gets each row as an array of the text PostgreSQL writes; the next ones are read meanwhile.
   * `seconds` is for one FETCH: the first may be all of the work at the source. Aborting `signal` cancels what runs.
   * { rows, read_ms }: read_ms is the time DECLARE (a warehouse runs its query in it) and the FETCHes took, part of it while take() was at work.
   */
  async function each(text, { size = 5000, seconds = 1800, signal } = {}, take) {
    await refresh(true) // a datasource registered a moment ago is readable too
    const raw = { getTypeParser: () => (v) => v }, done = { rows: 0, read_ms: 0 }
    return withRole(true, 60, VIEWS, async (c) => {
      const stop = () => admin.query('SELECT pg_cancel_backend($1)', [c.processID]).catch(() => {})
      const fetch = async () => {
        const t0 = Date.now(), r = await c.query({ text: `FETCH ${size} FROM og_each`, rowMode: 'array', types: raw })
        done.read_ms += Date.now() - t0
        return r.rows
      }
      if (signal) { signal.throwIfAborted(); signal.addEventListener('abort', stop) }
      let next = null
      try {
        await c.query(`SET LOCAL statement_timeout = ${seconds * 1000}; SET LOCAL datestyle = 'ISO'; SET LOCAL cursor_tuple_fraction = 1`)
        const t0 = Date.now()
        await c.query(`DECLARE og_each NO SCROLL CURSOR FOR ${text}`)
        done.read_ms += Date.now() - t0
        next = fetch()
        for (;;) {
          const rows = await next
          next = null
          if (!rows.length) return done
          if (rows.length === size) { next = fetch(); next.catch(() => {}) } // its error is met at the next await
          done.rows += rows.length
          await take(rows)
          if (!next) return done
          if (signal) signal.throwIfAborted()
        }
      } catch (e) {
        if (next) await stop() // the rollback waits for the FETCH that is still running
        if (signal && signal.aborted) throw signal.reason
        throw e
      } finally { if (signal) signal.removeEventListener('abort', stop) }
    })
  }

  // One statement run whole on a Databricks warehouse (databricks_fdw_remote_query). Studio sends
  // Databricks SQL it translated from a query whose tables are all on `server`; the rows come
  // back as the warehouse typed them. Errors go back to Studio, which then runs the original
  // query here through the foreign tables.
  async function remote(server, text, seconds) {
    const t0 = Date.now()
    await refresh(false)
    const r = await withRole(true, seconds, VIEWS, (c) => c.query(
      'SELECT n, item FROM public.databricks_fdw_remote_query($1, $2) ORDER BY n', [String(server || ''), String(text || '')]))
    const head = (r.rows[0] && r.rows[0].item) || { columns: [], types: [] }
    const rows = r.rows.slice(1, maxRows + 1).map((x) => x.item)
    log(`fabric sql remote ${server} → ${rows.length} rows`)
    return { columns: head.columns, column_types: head.types, rows, row_count: rows.length, execution_time_ms: Date.now() - t0, remote: true }
  }

  // Foreign tables on databricks_fdw servers: where each local table lives on the warehouse and
  // its column types, and the zone queries here read date-times in — what Studio needs to
  // translate a query for remote().
  async function remoteCatalog() {
    const { names } = await refresh(false)
    const { rows } = await admin.query(
      `SELECT n.nspname AS schema, c.relname AS table, s.srvname AS server,
              (SELECT substr(o, 7) FROM unnest(ft.ftoptions) o WHERE o LIKE 'table=%' LIMIT 1) AS remote,
              (SELECT json_agg(json_build_array(a.attname, format_type(a.atttypid, a.atttypmod)) ORDER BY a.attnum)
                 FROM pg_attribute a WHERE a.attrelid = c.oid AND a.attnum > 0 AND NOT a.attisdropped) AS columns
         FROM pg_foreign_table ft JOIN pg_class c ON c.oid = ft.ftrelid JOIN pg_namespace n ON n.oid = c.relnamespace
         JOIN pg_foreign_server s ON s.oid = ft.ftserver JOIN pg_foreign_data_wrapper w ON w.oid = s.srvfdw
        WHERE w.fdwname = 'databricks_fdw' ORDER BY 1, 2`)
    const fn = await admin.query(`SELECT has_function_privilege('${ROLE}', 'public.databricks_fdw_remote_query(text,text)', 'EXECUTE') AS ok`)
      .then((x) => x.rows[0].ok, () => false)
    // every mixed-case name normalize() respells, so a translated query names its columns alike
    const spellings = [...names.values()].flat().filter((x) => x !== x.toLowerCase())
    return { available: fn, timezone, tables: rows, spellings }
  }

  // MindsDB view statements, the two Studio sends: CREATE VIEW mindsdb.x AS (…) / DROP VIEW mindsdb.x
  async function statement(text) {
    const s = String(text || '').trim().replace(/;+\s*$/, '')
    let m = s.match(/^DROP\s+VIEW\s+(IF\s+EXISTS\s+)?(?:`?mindsdb`?\.)?`?([A-Za-z_][A-Za-z0-9_]*)`?$/i)
    if (m) {
      await refresh(false)
      await withRole(false, 30, VIEWS, (c) => c.query(`DROP VIEW IF EXISTS ${VIEWS}.${m[2]}`))
      return { type: 'ok' }
    }
    m = s.match(/^CREATE\s+(OR\s+REPLACE\s+)?VIEW\s+(?:`?mindsdb`?\.)?`?([A-Za-z_][A-Za-z0-9_]*)`?\s+AS\s*\(([\s\S]*)\)$/i)
    if (m) {
      const p = await prepare(m[3], '')
      await withRole(false, 120, p.path, (c) => c.query(`CREATE ${m[1] ? 'OR REPLACE ' : ''}VIEW ${VIEWS}.${m[2]} AS ${p.sql}`))
      return { type: 'ok' }
    }
    throw Object.assign(new Error('이 브리지는 CREATE VIEW mindsdb.<이름> AS (SELECT …) 와 DROP VIEW mindsdb.<이름> 만 받습니다.'), { status: 501 })
  }

  async function close() { await Promise.allSettled([admin.end(), ro.end()]) }

  return { query, each, remote, remoteCatalog, statement, close, normalize }
}

module.exports = { createFabricSql, ROLE, VIEWS }
