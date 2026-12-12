'use strict'
// 구축 브리프 「권장 전략」: 고른 데이터소스 여러 개(스키마 칩을 누르지 않은 것 포함)를 모두 보고 권장한다.
// 실제 검사는 Studio 백엔드의 파이썬에서 돈다(test/backend/build_strategy_targets_check.py) — runtime/studio 가 없으면 건너뛴다.
const test = require('node:test')
const assert = require('node:assert')
const fs = require('node:fs')
const path = require('node:path')
const { spawnSync } = require('node:child_process')

const root = path.join(__dirname, '..')
const python = path.join(root, 'runtime', 'studio', 'python', 'bin', 'python3')
const app = path.join(root, 'runtime', 'studio', 'app')

test('권장 전략 — 데이터소스 여러 개 · 스키마 없이 고른 데이터소스 (patches/studio-backend/0018)', { skip: !fs.existsSync(python) && 'runtime/studio 없음 (scripts/build-studio.sh)' }, () => {
  const run = spawnSync(python, [path.join(__dirname, 'backend', 'build_strategy_targets_check.py')], {
    cwd: app, env: { ...process.env, PYTHONPATH: app, PYTHONDONTWRITEBYTECODE: '1' }, encoding: 'utf8', timeout: 170000,
  })
  const out = `${run.stdout}\n${run.stderr}`
  assert.strictEqual(run.status, 0, out.split('\n').filter((l) => /^FAIL|Error|passed/.test(l)).join('\n') || out.slice(-2000))
  assert.match(run.stdout, /(\d+)\/\1 passed/)
})

test('권장 전략 카드의 새 문구 — 영어 모드 사전(ko-en.json)', () => {
  const dict = JSON.parse(fs.readFileSync(path.join(root, 'src', 'renderer', 'i18n', 'ko-en.json'), 'utf8'))
  const { tr } = require(path.join(root, 'src', 'renderer', 'i18n', 'translate.js')).create(dict)
  assert.strictEqual(tr('대상 데이터소스 9개'), 'Data sources considered: 9')
  assert.strictEqual(tr('ora_org, ora_toe, ora_quota, ora_code, ora_hist, up_plan 외 3개'), 'ora_org, ora_toe, ora_quota, ora_code, ora_hist, up_plan and 3 more')
  assert.strictEqual(tr('고른 스키마 2개 가운데 시계열 전제를 충족하는 것이 없습니다'), 'None of the 2 chosen schemas meets the time-series requirements')
  assert.strictEqual(tr('고른 스키마 30개 가운데 앞의 20개에 시계열 전제를 충족하는 것이 없습니다'), 'None of the first 20 of the 30 chosen schemas meets the time-series requirements')
  assert.strictEqual(tr('스키마 목록을 받지 못했습니다 — 데이터소스 전체를 씁니다'), 'Could not read the schema list — the whole data source is used')
})
