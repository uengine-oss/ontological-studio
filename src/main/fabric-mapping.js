'use strict'
// Which table and columns the classes of a published ontology read, kept in the data fabric
// (og_fabric's fabric.mapping …, docs/plan-fabric-split-neo4j.ko.md §10). The graph has the
// ontology; Studio's backend compares publication numbers over these routes and puts what differs
// (backend ontology/fabric_mapping.py). Both graph stores' projects have it, and in both the
// extension's own functions are called: it is the fabric's data, not the graph's. Every value is bound.

const bad = (message, status = 400) => Object.assign(new Error(message), { status })
/** The largest ontology seen (24 classes, 248 columns, 38 relationships) is a 30 KB document. */
const MAX_BODY = 8e6

function createMappings({ query }) {
  // an og_fabric from before 0.2.0 that could not be upgraded has none of this
  const asked = (sql, params) => query(sql, params).catch((e) => {
    if (e.code === '42P01' || e.code === '42883') throw bad('설치된 og_fabric 이 연결 정보를 저장하지 않는 버전입니다(0.2.0 이상 필요).', 501)
    throw e
  })

  async function list() {
    const r = await asked(`SELECT m.mapping, m.name, m.revision, m.stored_at,
        (SELECT count(*)::int FROM fabric.mapped_class c WHERE c.mapping = m.mapping) AS classes,
        (SELECT count(DISTINCT (relation, from_class, to_class))::int FROM fabric.mapped_relation x WHERE x.mapping = m.mapping) AS relations,
        (SELECT count(*)::int FROM fabric.mapping_issue i WHERE i.mapping = m.mapping) AS issues
      FROM fabric.mapping m ORDER BY m.name, m.mapping`)
    return r.rows
  }

  async function document(id) {
    const r = await asked(`SELECT fabric.mapping_document($1) AS document,
      (SELECT coalesce(json_agg(json_build_object('kind', kind, 'name', name, 'problem', problem, 'detail', detail) ORDER BY kind, name, problem, detail), '[]')
         FROM fabric.mapping_issue WHERE mapping = $1) AS issues`, [id])
    if (!r.rows[0].document) throw bad('저장된 연결 정보가 없습니다.', 404)
    return r.rows[0]
  }

  /** class → { schema, table } its table is at now; null when it is not there. */
  async function relations(id) {
    const r = await asked(`SELECT t.class, n.nspname AS schema, c.relname AS "table" FROM fabric.mapped_table t
      LEFT JOIN pg_catalog.pg_class c ON c.oid = t.relation LEFT JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace WHERE t.mapping = $1`, [id])
    return Object.fromEntries(r.rows.map((x) => [x.class, x.table ? { schema: x.schema, table: x.table } : null]))
  }

  async function put(doc) {
    if (!doc || typeof doc !== 'object' || Array.isArray(doc)) throw bad('JSON 문서가 필요합니다.')
    return (await asked('SELECT fabric.put_mapping($1) AS r', [JSON.stringify(doc)])).rows[0].r
  }

  const drop = async (id) => ({ mapping: id, dropped: (await asked('SELECT fabric.drop_mapping($1) AS r', [id])).rows[0].r })

  return { list, document, relations, put, drop, MAX_BODY }
}

module.exports = { createMappings }
