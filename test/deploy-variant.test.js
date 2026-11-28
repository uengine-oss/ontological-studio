'use strict'
// The desktop package is the Ontological DB variant (reports/dual-variation/DESIGN.md §4.4, §9 결정 2): the
// main process hands DEPLOY_VARIANT=ontological to the Studio backend and MCP, and studio.env cannot change it —
// the graph, fabric bridge and source SQL this package starts are that variant's.
const test = require('node:test')
const assert = require('node:assert')
const fs = require('fs')
const os = require('os')
const path = require('path')
const services = require('../src/main/services')

function envWith(userEnvText) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'og-variant-'))
  const userEnv = path.join(dir, 'studio.env')
  if (userEnvText !== null) fs.writeFileSync(userEnv, userEnvText)
  const dirs = { userEnv, sandbox: dir, logDir: dir, userData: dir }
  const ports = { web: 27900, bolt: 27687, portal: 27474, backend: 27800, mcp: 27810 }
  const agent = { backend: 'cliagents', agentId: 'claude-code' }
  try {
    return services.studioEnv({ bin: dir, studioApp: dir, resources: dir }, dirs, ports, { pgPassword: 'p' }, agent, null)
  } finally { fs.rmSync(dir, { recursive: true, force: true }) }
}

test('the backend and MCP are told this is the Ontological DB variant', () => {
  assert.strictEqual(envWith(null).DEPLOY_VARIANT, 'ontological')
})

test('studio.env cannot switch the packaged app to another variant', () => {
  assert.strictEqual(envWith('DEPLOY_VARIANT=neo4j-mindsdb\n').DEPLOY_VARIANT, 'ontological')
  assert.strictEqual(envWith('DEPLOY_VARIANT=auto\n').DEPLOY_VARIANT, 'ontological')
})

test('a value inherited from the environment the app was started in does not leak through either', () => {
  const saved = process.env.DEPLOY_VARIANT
  process.env.DEPLOY_VARIANT = 'neo4j-mindsdb'
  try {
    assert.strictEqual(envWith(null).DEPLOY_VARIANT, 'ontological')
  } finally {
    if (saved === undefined) delete process.env.DEPLOY_VARIANT
    else process.env.DEPLOY_VARIANT = saved
  }
})
