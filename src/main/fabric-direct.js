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

  return { run, query, close: () => pool.end().catch(() => {}) }
}

module.exports = { createFabricDirect }
