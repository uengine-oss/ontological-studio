'use strict'
// resources/relinfer is robo-data-catalog's relinfer/ at the commit pinned in resources/relinfer/UPSTREAM.json
// (scripts/sync-relinfer.sh). Fails when a file was edited here, added here, or the manifest does not match
// the catalog commit (when the catalog checkout is at hand).
//   node --test test/relinfer-vendored.test.js
const test = require('node:test')
const assert = require('node:assert/strict')
const fs = require('fs')
const path = require('path')
const { check, DIR } = require('../scripts/check-relinfer')

test('resources/relinfer is the pinned robo-data-catalog copy', (t) => {
  const { problems, notes } = check()
  for (const n of notes) t.diagnostic(n)
  assert.deepEqual(problems, [])
})

test('the bridge runs the copied fabric adapter (suggest.py → fabric.py → relinfer.py)', () => {
  const { manifest } = check()
  for (const f of ['suggest.py', 'fabric.py', 'relinfer.py', '__init__.py']) assert.ok(f in manifest.files, f)
  assert.match(manifest.commit, /^[0-9a-f]{40}$/)
  assert.match(fs.readFileSync(path.join(DIR, 'suggest.py'), 'utf8'), /from fabric import/)
})
