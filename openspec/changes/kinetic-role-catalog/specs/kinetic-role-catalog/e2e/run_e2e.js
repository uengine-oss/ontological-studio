// 실행 역할 목록이 설정을 따르는지 — 실제 Studio(창 없는 워커)로 확인하고 그림을 남긴다.
//
//   node run_e2e.js <코드 작업 트리> <데이터 폴더> <그림 폴더> [--role quota_manager] [--before]
//
// <코드 작업 트리>: 그 워커를 띄운 코드(고치기 전이면 origin/main 그대로인 트리). 그 트리의 kinetic.js 로 Studio 가 받는
// KINETIC_* 를 runtime.js 와 같은 방법으로 만들어 role_check.py 를 Studio 백엔드와 같은 환경(services.runStudioScript)에서 돌린다:
//   - 구축 에이전트가 받는 [실행 역할] 절
//   - 예제 Shipment 에 정책 역할이 --role 인 시험 액션을 넣고 발행, 채팅 에이전트 토큰으로 dry-run(허용 수)
// 그다음 창 없는 Chromium 으로 Studio 화면에서 그 액션을 열어 「계획 만들기 (dry-run)」 — 화면의 사람(Studio 토큰)으로 본 허용 수.
// 결과는 <그림 폴더>/result.json · evidence.html(그림 01) · 화면 그림 02~03. --before 는 판정 없이 본 것만 적는다.
'use strict'
const fs = require('fs')
const os = require('os')
const path = require('path')

const args = process.argv.slice(2)
const [code, data, outArg] = args
const out = outArg && path.resolve(outArg)
const before = args.includes('--before')
const role = (() => { const i = args.indexOf('--role'); return i >= 0 ? args[i + 1] : 'quota_manager' })()
if (!code || !data || !out) { console.error('usage: node run_e2e.js <code worktree> <data folder> <out dir> [--role r] [--before]'); process.exit(2) }
const { chromium } = require(require.resolve('playwright-core', { paths: [code, process.cwd()] }))
const M = (m) => require(path.join(code, 'src', 'main', m))

function chromiumPath() {
  if (process.env.CHROMIUM_PATH) return process.env.CHROMIUM_PATH
  const cache = path.join(os.homedir(), process.platform === 'darwin' ? 'Library/Caches/ms-playwright' : '.cache/ms-playwright')
  const dirs = fs.existsSync(cache) ? fs.readdirSync(cache).filter((d) => d.startsWith('chromium_headless_shell-')).sort((a, b) => Number(b.split('-')[1]) - Number(a.split('-')[1])) : []
  for (const d of dirs) for (const sub of fs.readdirSync(path.join(cache, d))) {
    const exe = path.join(cache, d, sub, 'chrome-headless-shell')
    if (fs.existsSync(exe)) return exe
  }
  return undefined
}
const claims = (jwt) => JSON.parse(Buffer.from(String(jwt).split('.')[1], 'base64url').toString())
const esc = (s) => String(s).replace(/[&<>]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;' })[c])

;(async () => {
  fs.mkdirSync(out, { recursive: true })
  const { runtimePaths, dataDirs } = M('runtime')
  const services = M('services')
  const kinetic = M('kinetic')
  const pg = M('postgres')
  const rt = runtimePaths(code)
  const dirs = dataDirs(data)
  const ports = JSON.parse(fs.readFileSync(dirs.portsFile, 'utf8'))
  const sec = pg.secrets(data)
  // what runtime.js gives Studio (the code under test decides: with roleCatalog(dirs) or the 0.1.4 fixed list)
  const fixed = Array.isArray(kinetic.roleCatalog()) // 0.1.4: a fixed list, no settings
  const rc = fixed ? { roles: kinetic.roleCatalog(), source: '0.1.4 고정', rejected: [] } : kinetic.roleCatalog(dirs)
  const kenv = fixed ? kinetic.studioEnv(ports, sec) : kinetic.studioEnv(ports, sec, rc.roles)
  const studioRoles = claims(kenv.KINETIC_STUDIO_TOKEN).roles
  const agentRoles = claims(kenv.KINETIC_AGENT_TOKEN).roles
  const raw = await services.runStudioScript(rt, dirs, ports, sec, kenv, path.join(__dirname, 'role_check.py'), console.error, role)
  const r = JSON.parse(raw.trim().split('\n').pop())

  const checks = {}
  const check = (name, ok, detail) => { checks[name] = { ok: !!ok, detail }; console.log(`${before ? 'seen' : ok ? 'ok  ' : 'FAIL'} ${name} — ${JSON.stringify(detail)}`) }
  check('구축 에이전트의 [실행 역할]에 설정한 역할', r.role_catalog.some((x) => x.role === role), r.role_catalog.map((x) => x.role))
  check('[실행 역할]에 scm_operator 없음(설정했을 때)', !r.role_catalog.some((x) => x.role === 'scm_operator'), r.role_catalog.map((x) => x.role))
  check('에이전트 토큰에 설정한 역할', agentRoles.includes(role), agentRoles)
  check('Studio 토큰에 설정한 역할', studioRoles.includes(role), studioRoles)
  const allowed = r.agent_dry_run.summary ? r.agent_dry_run.summary.allowed : null
  check(`에이전트 dry-run — 정책 역할 ${role} 액션 허용`, allowed > 0, r.agent_dry_run)

  // evidence page (picture 01)
  const html = `<!doctype html><meta charset="utf-8"><title>실행 역할</title>
<style>body{font:14px/1.5 -apple-system,'Apple SD Gothic Neo',sans-serif;margin:24px;background:#111418;color:#e6e6e6}h1{font-size:18px}h2{font-size:15px;margin-top:20px;color:#7fd1c7}
pre{background:#1b2027;padding:10px;border-radius:6px;white-space:pre-wrap}table{border-collapse:collapse}td,th{border:1px solid #333;padding:4px 8px;text-align:left}.ok{color:#5fd38d}.bad{color:#ff7b72}</style>
<h1>실행 역할 — ${before ? '고치기 전(0.1.4)' : '고친 뒤'} · ${esc(new Date().toISOString().slice(0, 16).replace('T', ' '))}</h1>
<h2>역할 출처</h2><pre>${esc(`${rc.source}: ${rc.roles.map((x) => x.role).join(', ')}${rc.rejected.length ? `\n뺀 것: ${rc.rejected.join(' · ')}` : ''}`)}</pre>
<h2>구축 에이전트가 받는 프롬프트의 [실행 역할] 절 (골든 커맨드가 있는 브리프)</h2><pre>${esc(r.prompt_section || '(없음)')}</pre>
<h2>토큰의 역할</h2><table><tr><th>신원</th><th>roles</th></tr><tr><td>Studio (lite-user · 화면의 사람)</td><td>${esc(studioRoles.join(', '))}</td></tr><tr><td>에이전트 (lite-agent)</td><td>${esc(agentRoles.join(', '))}</td></tr></table>
<h2>정책 역할이 ${esc(role)} 인 시험 액션 ${esc(r.action)} — 에이전트 신원 dry-run</h2><pre>${esc(JSON.stringify(r.agent_dry_run, null, 2))}</pre>
<h2>판정</h2><table>${Object.entries(checks).map(([n, c]) => `<tr><td>${esc(n)}</td><td class="${before ? '' : c.ok ? 'ok' : 'bad'}">${before ? '본 것' : c.ok ? '통과' : '실패'}</td></tr>`).join('')}</table>`
  fs.writeFileSync(path.join(out, 'evidence.html'), html)

  const browser = await chromium.launch({ executablePath: chromiumPath(), headless: true })
  let uiAllowed = null
  try {
    const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } })
    await page.goto(`file://${path.join(out, 'evidence.html')}`)
    await page.screenshot({ path: path.join(out, '01-roles-evidence.png'), fullPage: true })

    const base = `http://127.0.0.1:${ports.web}`
    await page.setViewportSize({ width: 1440, height: 900 })
    await page.goto(`${base}/?view=build`, { waitUntil: 'networkidle' })
    // the schema list is in the right panel's 「정보」 tab
    await page.getByRole('button', { name: '정보', exact: true }).first().click()
    const group = page.locator('.schema-group').filter({ hasText: '공급망 운영' }).first()
    await group.waitFor({ timeout: 30000 })
    await group.locator('.schema-group-name').click()
    const cls = group.locator('.schema-class-header').filter({ hasText: /^\s*C\s*Shipment/ }).first()
    await cls.locator('button[title="데이터 연결"]').click()
    await page.locator('[data-testid="class-actions-tab"]').click()
    await page.locator('[data-testid="class-actions-panel"] .ds-behavior-chip').filter({ hasText: 'expediteShipmentRoleTest' }).click()
    await page.getByRole('button', { name: '조건 추가' }).click()
    const row = page.locator('.kact-dry .ds-condition-row').first()
    await row.locator('input').first().fill('delay_days')
    await row.locator('select').first().selectOption('>')
    await row.locator('input').nth(1).fill('3')
    await page.locator('.kact-dry textarea').fill(JSON.stringify({ reason: '역할 시험' }))
    await page.getByRole('button', { name: /계획 만들기/ }).click()
    await page.waitForTimeout(3000)
    const policyInput = page.locator('[data-testid="class-actions-panel"] input[placeholder^="plant_operator"]').first()
    await policyInput.scrollIntoViewIfNeeded().catch(() => {})
    await page.screenshot({ path: path.join(out, '02-action-policy.png') })
    const dryBox = page.locator('.kact-dry')
    await dryBox.scrollIntoViewIfNeeded()
    await page.waitForTimeout(500)
    await page.screenshot({ path: path.join(out, '03-dry-run-card.png') })
    const text = (await dryBox.textContent()).replace(/\s+/g, ' ')
    const m = text.match(/허용\s*(\d+)/) || text.match(/(\d+)\s*건\s*허용/)
    uiAllowed = m ? Number(m[1]) : null
    check('화면(Studio 토큰) dry-run — 허용 대상 있음', uiAllowed > 0, { allowed: uiAllowed, text: text.slice(0, 300) })
  } finally {
    await browser.close()
  }
  const failed = Object.entries(checks).filter(([, c]) => !c.ok).map(([n]) => n)
  fs.writeFileSync(path.join(out, 'result.json'), JSON.stringify({ at: new Date().toISOString(), before, role, source: rc.source,
    role_catalog: r.role_catalog, prompt_section: r.prompt_section, studio_token_roles: studioRoles, agent_token_roles: agentRoles,
    agent_dry_run: r.agent_dry_run, ui_allowed: uiAllowed, checks, failed }, null, 2))
  if (!before && failed.length) { console.error(`실패: ${failed.join(', ')}`); process.exit(1) }
})().catch((e) => { console.error(e); process.exit(1) })
