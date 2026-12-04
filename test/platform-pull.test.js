'use strict'
// Platform 에서 받아오기 — Storage 의 발행 체인에 Platform 이 이은 단계를 이 프로젝트의 그래프에 합치는 것(3방향 병합)과,
// 받지 않은 채 발행하는 것을 막는 것. 실제 검사는 발행 도구와 같은 파이썬에서 돈다(test/platform-publish/pull_check.py) —
// runtime/studio 가 없으면 건너뛴다. 엔진·Storage 는 쓰지 않는다.
const test = require('node:test')
const assert = require('node:assert')
const fs = require('node:fs')
const path = require('node:path')
const { spawnSync } = require('node:child_process')

const root = path.join(__dirname, '..')
const python = path.join(root, 'runtime', 'studio', 'python', 'bin', 'python3')
const tool = path.join(root, 'resources', 'platform-publish')

test('Platform 에서 받아오기 — 받지 않은 단계 · 3방향 병합 · 쓰기 · 발행 막기', { skip: !fs.existsSync(python) && 'runtime/studio 없음 (scripts/build-studio.sh)' }, () => {
  const run = spawnSync(python, [path.join(__dirname, 'platform-publish', 'pull_check.py')], {
    cwd: tool, env: { ...process.env, PYTHONPATH: tool, PYTHONDONTWRITEBYTECODE: '1', OGP_PUBLISH_TOKEN: '' }, encoding: 'utf8', timeout: 60000,
  })
  const out = `${run.stdout}\n${run.stderr}`
  assert.strictEqual(run.status, 0, out.split('\n').filter((l) => /^FAIL|Error|passed/.test(l)).join('\n') || out.slice(-2000))
  assert.match(run.stdout, /(\d+)\/\1 passed/)
})
