'use strict'
// Relationship suggestions through the bridge (src/main/fabric-bridge.js): `options` reaches
// resources/relinfer/suggest.py as sent, and an unknown key or a value of the wrong kind is a 400
// before anything is measured. No engine: the suggest runner is a stand-in.
//   node --test test/fabric-suggest.test.js
const test = require('node:test')
const assert = require('node:assert/strict')
const { EventEmitter } = require('events')
const fs = require('fs')
const path = require('path')
const { createBridge, SUGGEST_OPTIONS } = require('../src/main/fabric-bridge')

function call(bridge, body) {
  return new Promise((resolve) => {
    const req = new EventEmitter()
    req.method = 'POST'
    const res = {
      code: 0,
      writeHead(code) { this.code = code },
      end(text) { resolve({ status: this.code, body: JSON.parse(text) }) },
    }
    bridge(req, res, '/fabric/relationships/suggest').catch((e) => resolve({ status: 0, body: { error: e.message } }))
    process.nextTick(() => { req.emit('data', JSON.stringify(body)); req.emit('end') })
  })
}

function bridgeWith(seen) {
  return createBridge(() => { throw new Error('no engine in this test') }, 'ontology', {
    suggest: async (b) => { seen.push(b); return { relationships: [], options: b.options || {} } },
  })
}

test('options are passed to suggest.py as sent', async () => {
  const seen = []
  const r = await call(bridgeWith(seen), { datasources: ['erp'], options: { max_checks: 50, include_audit: true, min_ratio: 0.9 } })
  assert.equal(r.status, 200)
  assert.deepEqual(seen[0].options, { max_checks: 50, include_audit: true, min_ratio: 0.9 })
  assert.deepEqual(seen[0].datasources, ['erp'])
})

test('no options: the request carries none (relinfer defaults)', async () => {
  const seen = []
  const r = await call(bridgeWith(seen), { datasources: ['erp'] })
  assert.equal(r.status, 200)
  assert.equal('options' in seen[0], false)
})

test('an unknown option key is a 400, nothing is measured', async () => {
  const seen = []
  const r = await call(bridgeWith(seen), { datasources: ['erp'], options: { max_check: 50 } })
  assert.equal(r.status, 400)
  assert.match(r.body.error, /max_check/)
  assert.equal(seen.length, 0)
})

test('a value of the wrong kind is a 400', async () => {
  for (const options of [{ include_audit: 'yes' }, { max_checks: '50' }, { max_checks: 2.5 }, { min_ratio: 3 }, { top_parents: -1 }, [1, 2]]) {
    const seen = []
    const r = await call(bridgeWith(seen), { datasources: ['erp'], options })
    assert.equal(r.status, 400, JSON.stringify(options))
    assert.equal(seen.length, 0)
  }
})

test('the option list is relinfer.DEFAULT_OPTIONS', () => {
  const src = fs.readFileSync(path.join(__dirname, '..', 'resources', 'relinfer', 'relinfer.py'), 'utf8')
  const block = src.match(/DEFAULT_OPTIONS: Dict\[str, Any\] = \{([\s\S]*?)\n\}/)[1]
  const keys = [...block.matchAll(/"(\w+)":/g)].map((m) => m[1]).sort()
  assert.deepEqual(Object.keys(SUGGEST_OPTIONS).sort(), keys)
})

test('the judgement comes back as relinfer made it (unverified links, mirrors, timing)', async () => {
  const made = {
    relationships: [], checks: 3, rounds: 2,
    unverified: [
      { child_table: 'ops.visits', child_column: 'zoneid', parent_table: 'geo.zones', parent_column: 'zoneid', confidence: 0.3, evidence: { unverified: true } },
      // measured but left for a reviewer (relinfer 1.3): a low-cardinality id column, values alone
      { child_table: 'ops.legs', child_column: 'legtypeid', parent_table: 'ref.transport_modes', parent_column: 'modeid', confidence: 0.2,
        evidence: { unverified: false, review: 'low_cardinality', ratio: 1, sampled: 3, alternatives: ['ref.regions.regionid'] } },
    ],
    tables: { 'web.zones': { kind: 'view', view_of: 'geo.zones', mirror: true, key_candidates: ['zoneid'] } },
    timing: { stats_ms: 1, checks_ms: 2 }, queries: { stats: 2, overlap: 3 }, workers: 4,
  }
  const bridge = createBridge(() => { throw new Error('no engine in this test') }, 'ontology', { suggest: async () => made })
  const r = await call(bridge, { datasources: ['ops'] })
  assert.equal(r.status, 200)
  assert.deepEqual(r.body, made)
})
