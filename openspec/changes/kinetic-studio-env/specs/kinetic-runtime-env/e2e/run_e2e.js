// 액션 실행기가 studio.env 의 비밀을 받는지 — 실제 Studio(창 없는 워커) 화면으로 확인하고 그림을 남긴다.
//
//   node run_e2e.js <Studio origin> <데이터 폴더> <그림 폴더> [--before]
//
// <데이터 폴더>/studio.env 에 ERP_API_KEY · PLAN_SVC_API_KEY 가 있어야 한다. 그 값을 기대하는 시험용 시스템 둘을 띄우고
// (keyed_service.py — X-API-Key 가 맞아야 200) Studio 의 /api/act/systems 로 등록한 뒤, 「시스템 등록」 화면에서
//   plan-svc   ($PLAN_SVC_API_KEY)  조회 · 편집 › 연결 테스트(환경변수 줄)
//   my-erp     ($ERP_API_KEY — 튜토리얼 팁과 같은 이름)  조회
//   sample-erp (예제 시스템 — 같은 이름 ERP_API_KEY 를 쓴다)  조회
// 를 눌러 본다. --before: 고치기 전 판 — 보이는 것만 적고 판정하지 않는다.
// 창 없는 Chromium(CHROMIUM_PATH, 없으면 Playwright 캐시의 headless shell). <그림 폴더>/result.json 에 결과.
'use strict'
const fs = require('fs')
const os = require('os')
const net = require('net')
const path = require('path')
const { spawn } = require('child_process')
const { chromium } = require(require.resolve('playwright-core', { paths: [process.cwd(), path.join(__dirname, '..', '..', '..', '..', '..', '..')] }))

function chromiumPath() {
  if (process.env.CHROMIUM_PATH) return process.env.CHROMIUM_PATH
  const cache = path.join(os.homedir(), process.platform === 'darwin' ? 'Library/Caches/ms-playwright' : '.cache/ms-playwright')
  const dirs = fs.existsSync(cache) ? fs.readdirSync(cache).filter((d) => d.startsWith('chromium_headless_shell-')).sort((a, b) => Number(b.split('-')[1]) - Number(a.split('-')[1])) : []
  for (const d of dirs) {
    for (const sub of fs.readdirSync(path.join(cache, d))) {
      const exe = path.join(cache, d, sub, 'chrome-headless-shell')
      if (fs.existsSync(exe)) return exe
    }
  }
  return undefined
}
const freePort = () => new Promise((resolve) => { const s = net.createServer(); s.listen(0, '127.0.0.1', () => { const p = s.address().port; s.close(() => resolve(p)) }) })
const readEnv = (f) => Object.fromEntries(fs.readFileSync(f, 'utf8').split('\n').map((l) => l.match(/^\s*([A-Z0-9_]+)\s*=\s*(.*)\s*$/)).filter((m) => m && m[2]).map((m) => [m[1], m[2].replace(/^["']|["']$/g, '')]))

const [base, data, out] = process.argv.slice(2)
const before = process.argv.includes('--before')
if (!base || !data || !out) { console.error('usage: node run_e2e.js <Studio origin> <data folder> <out dir> [--before]'); process.exit(2) }

;(async () => {
  fs.mkdirSync(out, { recursive: true })
  const env = readEnv(path.join(data, 'studio.env'))
  for (const k of ['ERP_API_KEY', 'PLAN_SVC_API_KEY']) if (!env[k]) throw new Error(`studio.env 에 ${k} 가 없습니다`)
  const kids = []
  const systems = []
  for (const [name, display, secretEnv] of [['plan-svc', '부대계획 시스템(시험)', 'PLAN_SVC_API_KEY'], ['my-erp', '내 ERP(시험)', 'ERP_API_KEY']]) {
    const port = await freePort()
    const kid = spawn('python3', [path.join(__dirname, 'keyed_service.py'), String(port), env[secretEnv], name], { stdio: ['ignore', 'ignore', 'pipe'] })
    kids.push(kid)
    systems.push({ name, display, secretEnv, url: `http://127.0.0.1:${port}` })
  }
  const checks = {}
  const check = (name, ok, detail) => { checks[name] = { ok: !!ok, detail }; console.log(`${before ? 'seen' : ok ? 'ok  ' : 'FAIL'} ${name} — ${JSON.stringify(detail)}`) }
  const browser = await chromium.launch({ executablePath: chromiumPath(), headless: true })
  try {
    await new Promise((r) => setTimeout(r, 800))
    for (const s of systems) {
      const body = { name: s.name, display_name: s.display, description: `X-API-Key ← $${s.secretEnv} (studio.env)`, owner_team: '시험',
        base_url: s.url, openapi_url: `${s.url}/openapi.json`, health_path: '/health', protocol: 'rest', timeout_ms: 5000, retries: 0,
        environments: [{ name: 'local', base_url: s.url }], active_environment: 'local', tags: ['test'],
        auth: { kind: 'api_key', header: 'X-API-Key', secret_env: s.secretEnv } }
      const r = await fetch(`${base}/api/act/systems`, { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(body) })
      if (!r.ok) throw new Error(`register ${s.name}: ${r.status} ${await r.text()}`)
    }
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } })
    const shot = async (n) => { await page.waitForTimeout(400); await page.screenshot({ path: path.join(out, n) }) }
    await page.goto(`${base}/?view=systems`, { waitUntil: 'networkidle' })
    await page.locator('[data-testid="system-card-plan-svc"]').waitFor({ timeout: 30000 })
    await shot('01-systems-grid.png')

    const query = async (system, op, file) => {
      await page.goto(`${base}/?view=systems`, { waitUntil: 'networkidle' })
      await page.locator(`[data-testid="system-card-${system}"]`).click()
      await page.locator('[data-testid="system-detail"]').waitFor()
      const row = page.locator('[data-testid="operation-table"] tr').filter({ hasText: op })
      await row.locator('[data-testid="operation-query"]').click()
      const box = page.locator('[data-testid="operation-query-result"]')
      await box.locator('label').filter({ hasText: /HTTP|조회 결과/ }).waitFor()
      await page.waitForFunction(() => !document.querySelector('[data-testid="operation-query-result"]')?.textContent.includes('조회 중'), null, { timeout: 30000 })
      await box.scrollIntoViewIfNeeded()
      await shot(file)
      const text = (await box.textContent()).replace(/\s+/g, ' ')
      const status = (text.match(/HTTP (\d{3})/) || [])[1] || null
      return { status, text: text.slice(0, 240) }
    }

    const plan = await query('plan-svc', 'listPlans', '02-plan-svc-query.png')
    check('plan-svc 조회 ($PLAN_SVC_API_KEY)', plan.status === '200', plan)

    // 편집 › ⑥ 연결 테스트 — 실행기가 그 이름의 환경변수를 갖고 있는지(값은 보지 않음)
    await page.getByRole('button', { name: '편집' }).click()
    await page.locator('[data-testid="system-step-6"]').click()
    await page.locator('[data-testid="system-test"]').click()
    const result = page.locator('[data-testid="system-test-result"]')
    await result.waitFor({ timeout: 30000 })
    const envRow = (await result.locator('.sr-test-row').filter({ hasText: '환경변수' }).textContent()).replace(/\s+/g, ' ').trim()
    await result.scrollIntoViewIfNeeded()
    await shot('03-plan-svc-connection-test.png')
    check('plan-svc 연결 테스트 환경변수 줄', /모두 있습니다/.test(envRow), envRow)

    const mine = await query('my-erp', 'listPlans', '04-my-erp-query.png')
    check('my-erp 조회 ($ERP_API_KEY — 튜토리얼 팁의 이름)', mine.status === '200', mine)

    const sample = await query('sample-erp', 'listExpediteRequests', '05-sample-erp-query.png')
    check('sample-erp 조회 (예제 시스템 — 같은 이름 ERP_API_KEY)', sample.status === '200', sample)
  } finally {
    await browser.close()
    for (const k of kids) k.kill()
  }
  const failed = Object.entries(checks).filter(([, c]) => !c.ok).map(([n]) => n)
  fs.writeFileSync(path.join(out, 'result.json'), JSON.stringify({ at: new Date().toISOString(), base, before, checks, failed }, null, 2))
  if (!before && failed.length) { console.error(`실패: ${failed.join(', ')}`); process.exit(1) }
})().catch((e) => { console.error(e); process.exit(1) })
