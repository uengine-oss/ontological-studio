'use strict'
// 그래프 저장소가 Neo4j 인 프로젝트에서 백엔드가 달라지는 것 (ontology/graph_store.py).
// 실제 검사는 Studio 백엔드의 파이썬에서 돈다 — runtime/studio 가 없으면 건너뛴다. NEO4J_TEST_URI(비어 있는 시험용)가 있으면 그 Neo4j 에서도 검사한다.
const test = require('node:test')
const assert = require('node:assert')
const fs = require('node:fs')
const path = require('node:path')
const { spawnSync } = require('node:child_process')

const root = path.join(__dirname, '..')
const python = path.join(root, 'runtime', 'studio', 'python', 'bin', 'python3')
const app = path.join(root, 'runtime', 'studio', 'app')

test('Neo4j 저장소 — 상위 라벨 · 시점 조회 거부 · 호출 제한 · 삭제 범위 (patches/studio-backend/0026)', { skip: !fs.existsSync(python) && 'runtime/studio 없음 (scripts/build-studio.sh)' }, () => {
  const run = spawnSync(python, [path.join(__dirname, 'backend', 'graph_store_check.py')], {
    cwd: app, env: { ...process.env, PYTHONPATH: app, PYTHONDONTWRITEBYTECODE: '1' }, encoding: 'utf8', timeout: 170000,
  })
  const out = `${run.stdout}\n${run.stderr}`
  assert.strictEqual(run.status, 0, out.split('\n').filter((l) => /^FAIL|Error|passed/.test(l)).join('\n') || out.slice(-2000))
  assert.match(run.stdout, /(\d+)\/\1 passed/)
})
