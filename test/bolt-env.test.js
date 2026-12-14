'use strict'
// The Bolt gateway reads its statement time limit only from its own environment (OG_BOLT_STATEMENT_TIMEOUT).
// The app starts it from the main process, so the value in studio.env has to be handed over there.
const test = require('node:test')
const assert = require('node:assert')
const fs = require('fs')
const os = require('os')
const path = require('path')
const services = require('../src/main/services')

const PORTS = { pg: 27432, bolt: 27687 }

function studioEnv(text) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'og-bolt-env-'))
  const file = path.join(dir, 'studio.env')
  fs.writeFileSync(file, text)
  return { file, done: () => fs.rmSync(dir, { recursive: true, force: true }) }
}

test('studio.env OG_BOLT_STATEMENT_TIMEOUT reaches the gateway', () => {
  const saved = process.env.OG_BOLT_STATEMENT_TIMEOUT
  delete process.env.OG_BOLT_STATEMENT_TIMEOUT
  const f = studioEnv('# 설명\nOG_BOLT_STATEMENT_TIMEOUT=300s\nOTHER=1\n')
  try {
    const env = services.boltEnv(PORTS, services.readUserEnv(f.file))
    assert.strictEqual(env.OG_BOLT_STATEMENT_TIMEOUT, '300s')
    assert.strictEqual(env.OG_BOLT_LISTEN, '127.0.0.1:27687')
    assert.strictEqual(env.OG_BOLT_PGPORT, '27432')
  } finally {
    f.done()
    if (saved === undefined) delete process.env.OG_BOLT_STATEMENT_TIMEOUT
    else process.env.OG_BOLT_STATEMENT_TIMEOUT = saved
  }
})

test('without it the gateway gets no limit of its own (the engine default applies)', () => {
  const saved = process.env.OG_BOLT_STATEMENT_TIMEOUT
  delete process.env.OG_BOLT_STATEMENT_TIMEOUT
  const f = studioEnv('# OG_BOLT_STATEMENT_TIMEOUT=300s\nOG_BOLT_STATEMENT_TIMEOUT=\n')
  try {
    assert.ok(!('OG_BOLT_STATEMENT_TIMEOUT' in services.boltEnv(PORTS, services.readUserEnv(f.file))))
    assert.ok(!('OG_BOLT_STATEMENT_TIMEOUT' in services.boltEnv(PORTS)))
  } finally {
    f.done()
    if (saved !== undefined) process.env.OG_BOLT_STATEMENT_TIMEOUT = saved
  }
})

test('studio.env wins over a value the app itself was started with; "0" (no limit) is passed as is', () => {
  const saved = process.env.OG_BOLT_STATEMENT_TIMEOUT
  process.env.OG_BOLT_STATEMENT_TIMEOUT = '10s'
  try {
    assert.strictEqual(services.boltEnv(PORTS, { OG_BOLT_STATEMENT_TIMEOUT: '0' }).OG_BOLT_STATEMENT_TIMEOUT, '0')
    assert.strictEqual(services.boltEnv(PORTS, {}).OG_BOLT_STATEMENT_TIMEOUT, '10s')
  } finally {
    if (saved === undefined) delete process.env.OG_BOLT_STATEMENT_TIMEOUT
    else process.env.OG_BOLT_STATEMENT_TIMEOUT = saved
  }
})
