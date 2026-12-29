'use strict'
// Datasource statements sent to the og_fabric extension itself, for a project whose graph is in a
// Neo4j (graph-store.js). There is no Bolt gateway in front of PostgreSQL then, so the bridge and the
// sample set hand their statement (CREATE DATASOURCE, SHOW TABLES …) to fabric.run(), the same
// function the graph engine calls for them. The statement and its values are bound, never spliced:
// PostgreSQL logs the text of a failed statement but not its bind values, and a source's password is
// one of them. Queries over the sources do not go here — fabric-sql.js runs those as a read-only role.
// The mappings of the published ontologies (fabric-mapping.js) go through here in every project.

function createFabricDirect({ pg, host, port, database, user, password, log = () => {} }) {
  const pool = new pg.Pool({ host, port, database, user, password, max: 3, idleTimeoutMillis: 30000 })
  // a dropped connection emits 'error'; without a listener Node ends the project's process with it
  pool.on('error', (e) => log(`data fabric: 연결이 끊어짐 — ${e && e.message}`))

  /** One statement; its rows as objects. `params` supplies the `$name`s of a parameter block. */
  async function run(statement, params = {}) {
    const r = await pool.query('SELECT fabric.run($1, $2) AS row', [statement, JSON.stringify(params)])
    return r.rows.map((x) => x.row)
  }

  /** A query on what og_fabric keeps itself (fabric.mapping …); the pg result. */
  const query = (text, params = []) => pool.query(text, params)

  /**
   * One statement of the graph engine (og_fabric(), its entry for callers without the Bolt gateway), given
   * `ms` at most: { rows, notices }. Making a virtual relationship looks for one row at the source, which over
   * a view that aggregates a table reads all of it. The engine takes the timeout for "could not be checked"
   * and makes the relationship; any other statement fails with it.
   */
  async function engine(statement, ms) {
    const c = await pool.connect(), notices = []
    const heard = (n) => notices.push(String(n.message)), lost = () => {}
    c.on('notice', heard); c.on('error', lost) // a checked-out client that is cut off emits 'error' too
    let broken = false
    try {
      await c.query('BEGIN')
      await c.query(`SET LOCAL statement_timeout = ${Math.max(1, Number(ms) | 0)}`)
      const r = await c.query('SELECT og_fabric($1) AS row', [statement])
      await c.query('COMMIT')
      return { rows: r.rows.map((x) => x.row), notices }
    } catch (e) {
      await c.query('ROLLBACK').catch(() => { broken = true })
      throw e
    } finally { c.off('notice', heard); c.off('error', lost); c.release(broken) }
  }

  return { run, query, engine, close: () => pool.end().catch(() => {}) }
}

module.exports = { createFabricDirect }
