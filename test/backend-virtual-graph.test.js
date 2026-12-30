'use strict'
// 엔티티 그래프에 보이는 가상 클래스의 관계 (ontology/virtual_graph.py).
// 실제 검사는 Studio 백엔드의 파이썬에서 돈다 — runtime/studio 가 없으면 건너뛴다.
const test = require('node:test')
const assert = require('node:assert')
const fs = require('node:fs')
const path = require('node:path')
const { spawnSync } = require('node:child_process')

const root = path.join(__dirname, '..')
const python = path.join(root, 'runtime', 'studio', 'python', 'bin', 'python3')
const app = path.join(root, 'runtime', 'studio', 'app')

test('가상 클래스의 관계 — 조인 키에 적힌 대로만 잇는다 (patches/studio-backend/0028)', { skip: !fs.existsSync(python) && 'runtime/studio 없음 (scripts/build-studio.sh)' }, () => {
  const run = spawnSync(python, [path.join(__dirname, 'backend', 'virtual_graph_check.py')], {
    cwd: app, env: { ...process.env, PYTHONPATH: app, PYTHONDONTWRITEBYTECODE: '1' }, encoding: 'utf8', timeout: 170000,
  })
  const out = `${run.stdout}\n${run.stderr}`
  assert.strictEqual(run.status, 0, out.split('\n').filter((l) => /^FAIL|Error|passed/.test(l)).join('\n') || out.slice(-2000))
  assert.match(run.stdout, /(\d+)\/\1 passed/)
})
