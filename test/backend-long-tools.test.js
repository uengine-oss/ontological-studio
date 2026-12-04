'use strict'
// 오래 걸리는 도구(추출 등): agent-bridge 가 이벤트 루프를 막지 않고 진행 알림을 보내는지, 추출의 모델 호출이 동시에 도는지.
// 실제 검사는 Studio 백엔드의 파이썬에서 돈다(test/backend/long_tools_check.py) — runtime/studio 가 없으면 건너뛴다.
const test = require('node:test')
const assert = require('node:assert')
const fs = require('node:fs')
const path = require('node:path')
const { spawnSync } = require('node:child_process')

const root = path.join(__dirname, '..')
const python = path.join(root, 'runtime', 'studio', 'python', 'bin', 'python3')
const app = path.join(root, 'runtime', 'studio', 'app')

test('오래 걸리는 도구 — 루프 밖 실행 · 진행 알림 · 동시 추출 (patches/studio-backend/0011)', { skip: !fs.existsSync(python) && 'runtime/studio 없음 (scripts/build-studio.sh)' }, () => {
  const run = spawnSync(python, [path.join(__dirname, 'backend', 'long_tools_check.py')], {
    cwd: app, env: { ...process.env, PYTHONPATH: app, PYTHONDONTWRITEBYTECODE: '1' }, encoding: 'utf8', timeout: 170000,
  })
  const out = `${run.stdout}\n${run.stderr}`
  assert.strictEqual(run.status, 0, out.split('\n').filter((l) => /^FAIL|Error|passed/.test(l)).join('\n') || out.slice(-2000))
  assert.match(run.stdout, /(\d+)\/\1 passed/)
})
