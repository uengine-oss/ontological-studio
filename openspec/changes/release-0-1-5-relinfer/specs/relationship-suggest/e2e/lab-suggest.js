// 0.1.5 merge check on real data: the org-quota lab's three DBs (Oracle FREEPDB1 · PostgreSQL unitplan · MySQL pers/eapv)
// registered through the bridge the way the datasource tab does (read-only accounts), the engine's profiling statements
// on each engine, then 관계 제안 (POST /fabric/relationships/suggest → resources/relinfer) across all of them and per DB.
//   node lab-suggest.js <out-dir>       (the app = this worktree's dev start, env from run-e2e.sh's port block)
'use strict'
const path = require('path')
const fs = require('fs')
const R = '/Users/uengine/uengine-platform/ontology-studio-desktop-release-0-1-5-relinfer'
const { _electron: electron } = require(path.join(R, 'node_modules', 'playwright-core'))
const neo4j = require(path.join(R, 'node_modules', 'neo4j-driver'))
const OUT = path.resolve(process.argv.slice(2).find((a) => !a.startsWith('--')))
fs.mkdirSync(OUT, { recursive: true })
const UD = process.env.ONTOLOGY_LITE_USER_DATA
const PW = process.env.LAB_RO_PASSWORD // the lab's read-only accounts (its README)
const SOURCES = [
  ...['ORG', 'TOE', 'QUOTA', 'CODE', 'HIST'].map((s) => ({ name: s.toLowerCase(), engine: 'oracle', host: '127.0.0.1', port: 15211, service: 'FREEPDB1', schema: s, user: 'FABRIC_RO', password: PW })),
  ...['plan', 'budget'].map((s) => ({ name: s, engine: 'postgres', host: '127.0.0.1', port: 15432, database: 'unitplan', schema: s, user: 'fabric_ro', password: PW })),
  ...['pers', 'eapv'].map((d) => ({ name: d, engine: 'mysql', host: '127.0.0.1', port: 13311, database: d, user: 'fabric_ro', password: PW })),
]
const out = { at: new Date().toISOString(), datasources: {}, probes: {}, suggest: {} }
const save = () => fs.writeFileSync(path.join(OUT, 'lab-result.json'), JSON.stringify(out, null, 2))

async function main() {
  const env = { ...process.env, ONTOLOGICAL_STUDIO_LANG: 'ko' }
  delete env.ELECTRON_RUN_AS_NODE
  const app = await electron.launch({ args: [R], cwd: R, env })
  try {
    const shell = await app.firstWindow()
    const t0 = Date.now()
    while (!shell.url().includes('/lite-shell/') && Date.now() - t0 < 300000) await shell.waitForTimeout(250)
    const status = await shell.evaluate(() => fetch('/app/status').then((r) => r.json()))
    const web = `http://127.0.0.1:${status.ports.web}`
    const b64 = JSON.parse(fs.readFileSync(path.join(UD, 'credentials.json'), 'utf8')).items['app/secrets']
    const sec = JSON.parse(await app.evaluate(({ safeStorage }, b) => safeStorage.decryptString(Buffer.from(b, 'base64')), b64))
    const driver = neo4j.driver(`bolt://127.0.0.1:${status.ports.bolt}`, neo4j.auth.basic('og', sec.pgPassword))
    const run = async (q, db = 'ontology') => {
      const s = driver.session({ database: db })
      try { return (await s.run(q)).records.map((r) => r.toObject()) } finally { await s.close() }
    }
    const api = async (method, p, body) => {
      const r = await fetch(web + '/fabric-bridge/fabric' + p, { method, headers: { 'content-type': 'application/json' }, body: body ? JSON.stringify(body) : undefined })
      const j = await r.json().catch(() => ({}))
      if (!r.ok) throw Object.assign(new Error(j.error || `HTTP ${r.status}`), { body: j })
      return j
    }
    out.credentials = await api('GET', '/credentials').catch((e) => ({ error: e.message }))
    for (const s of SOURCES) {
      const t = Date.now()
      try {
        const r = await api('POST', '/datasources', s)
        out.datasources[s.name] = { ok: true, ms: Date.now() - t, statement: r.statement || r.shown || null }
      } catch (e) { out.datasources[s.name] = { ok: false, error: e.message } }
      save()
    }
    // the statements relinfer sends, once per engine
    const probe = async (label, q) => {
      const t = Date.now()
      try { const rows = await run(q); out.probes[label] = { ok: true, ms: Date.now() - t, rows: rows.length, first: rows.slice(0, 3) } } catch (e) { out.probes[label] = { ok: false, error: e.message } }
      save()
    }
    for (const [ds, table] of [['org', 'TB01'], ['quota', 'TB09'], ['plan', 'tb41'], ['pers', 'tb33']]) {
      await probe(`SHOW TABLES FROM ${ds}`, `SHOW TABLES FROM ${ds}`)
      await probe(`SHOW COLUMN STATS ${ds}.${table}`, `SHOW COLUMN STATS FROM ${ds}.${table} SAMPLE 1000`)
    }
    await probe('SHOW VALUE OVERLAP quota.TB09(C001) IN org.TB01(C001)', 'SHOW VALUE OVERLAP FROM quota.TB09(C001) IN org.TB01(C001) SAMPLE 1000')
    await probe('SHOW VALUE OVERLAP pers.tb33(c001) IN org.TB01(C001)', 'SHOW VALUE OVERLAP FROM pers.tb33(c001) IN org.TB01(C001) SAMPLE 1000')
    await probe('SHOW VALUE OVERLAP plan.tb42(c012) IN budget.tb51(c012)', 'SHOW VALUE OVERLAP FROM plan.tb42(c012) IN budget.tb51(c012) SAMPLE 1000')
    await probe('QUERY FABRIC oracle', "QUERY FABRIC WITH {datasource: 'org'} SELECT count(*) AS n FROM TB01")
    await probe('QUERY FABRIC mysql', "QUERY FABRIC WITH {datasource: 'pers'} SELECT count(*) AS n FROM tb33")
    await probe('QUERY FABRIC postgres', "QUERY FABRIC WITH {datasource: 'plan'} SELECT count(*) AS n FROM tb41")
    // 관계 제안: all nine, then each DB on its own
    const ok = Object.entries(out.datasources).filter(([, v]) => v.ok).map(([k]) => k)
    await run('CREATE GRAPH oql').catch(() => {})
    const groups = { all: ok, oracle: ok.filter((n) => ['org', 'toe', 'quota', 'code', 'hist'].includes(n)), postgres: ok.filter((n) => ['plan', 'budget'].includes(n)), mysql: ok.filter((n) => ['pers', 'eapv'].includes(n)) }
    for (const [g, names] of Object.entries(groups)) {
      if (!names.length) continue
      const t = Date.now()
      try {
        const s = await api('POST', '/relationships/suggest', { datasources: names, graph: 'oql' })
        out.suggest[g] = { ms: Date.now() - t, relationships: s.relationships, composites: s.composites, unverified: s.unverified, rejected_count: (s.rejected || []).length, rejected: s.rejected, checks: s.checks, junctions: s.junctions, notes: s.notes }
      } catch (e) { out.suggest[g] = { error: e.message, body: e.body } }
      save()
    }
    await driver.close()
  } finally {
    save()
    await app.close().catch(() => {})
  }
}
main().catch((e) => { out.fatal = String(e && e.stack || e); save(); process.exit(1) })
