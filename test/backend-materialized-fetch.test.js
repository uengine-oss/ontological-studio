'use strict'
// 적재 클래스의 entity_fetch: 범위 조건·묶음이 Cypher 로 바뀌는지, 없는 속성·잘못된 값이 빈 결과가 아니라 오류로 답하는지.
// 실제 검사는 Studio 백엔드의 파이썬에서 돈다(test/backend/materialized_fetch_check.py, DB 불필요) — runtime/studio 가 없으면 건너뛴다.
// STUDIO_APP_DIR 로 다른 백엔드 사본을 가리킬 수 있다(패치만 적용한 사본을 runtime 반영 전에 검사).
const test = require('node:test')
const assert = require('node:assert')
const fs = require('node:fs')
const path = require('node:path')
const { spawnSync } = require('node:child_process')

const root = path.join(__dirname, '..')
const python = path.join(root, 'runtime', 'studio', 'python', 'bin', 'python3')
const runtimeApp = path.join(root, 'runtime', 'studio', 'app')
const app = process.env.STUDIO_APP_DIR || runtimeApp

test('적재 클래스 조회 — 범위 조건 · 묶음 · 없는 속성 (patches/studio-backend/0024 · 0025)', { skip: !fs.existsSync(python) && 'runtime/studio 없음 (scripts/build-studio.sh)' }, () => {
  const run = spawnSync(python, [path.join(__dirname, 'backend', 'materialized_fetch_check.py')], {
    cwd: app, env: { ...process.env, PYTHONPATH: [app, runtimeApp].join(path.delimiter), PYTHONDONTWRITEBYTECODE: '1' }, encoding: 'utf8', timeout: 60000,
  })
  const out = `${run.stdout}\n${run.stderr}`
  assert.strictEqual(run.status, 0, out.split('\n').filter((l) => /^FAIL|Error|passed/.test(l)).join('\n') || out.slice(-2000))
  assert.match(run.stdout, /(\d+)\/\1 passed/)
})
