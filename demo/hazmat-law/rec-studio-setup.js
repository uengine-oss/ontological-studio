// 촬영 묶음 studio-setup — S03 프로젝트 생성, S05 데이터 소스·시스템 연결 (Studio 데스크톱 앱)
//   DEMO_USER_DATA=~/.local/share/ontological-demo/hazmat-law/studio bash run.sh rec-studio-setup.js [--only=S03|S05]
// S03 을 건너뛰면 이미 있는 「위험물 관리 법률」 프로젝트로 화면 밖에서 전환한 뒤 찍는다.
'use strict'
const { Rec, sleep, log } = require('./lib')

const NAME = '위험물 관리 법률'
const DESC = '위험물·유해화학물질 인허가와 관련 법규를 연결합니다'
const DS = { name: 'permit_ledger', engine: 'postgres', schema: 'permit', host: '127.0.0.1', port: '5432', db: 'hazmat_permits', user: 'permit' }
const DS_PW = 'permit1234' // 예제 원천 DB 계정 (RECORDING.md) — 가려진 입력란에만
const TABLES = ['site', 'facility', 'permit', 'inspection', 'corrective_request']
const SYS = { display: '인허가 관리 시스템', name: 'permit-ops', url: 'http://127.0.0.1:28121' }

const only = (process.argv.find((a) => a.startsWith('--only=')) || '').slice(7).split(',').filter(Boolean)
const want = (id) => !only.length || only.includes(id)

;(async () => {
  const rec = new Rec('studio-setup' + (only.length ? '-' + only.join('-') : ''))
  let page = null
  try {
    const { shell } = await rec.launchStudio(process.env.DEMO_USER_DATA)
    page = shell
    const projects = () => shell.evaluate(() => window.liteShell.projects('list'))
    const homeReady = async () => {
      const hello = await shell.locator('#hello-proj').innerText().catch(() => '')
      const cards = await shell.locator('.card').count()
      const ok = await shell.locator('#status .status-row:first-child .dot.ok').count()
      return hello.includes(NAME) && cards > 0 && ok > 0
    }
    let list = await projects()
    log('projects', JSON.stringify(list).slice(0, 400))
    const existing = (list.projects || []).find((p) => p.name === NAME)
    if (want('S03') && existing) throw new Error(`이미 있음: ${existing.id} — 복사본(studio.before-studio-setup)으로 되돌리고 다시`)
    if (!want('S03')) {
      if (!existing) throw new Error('프로젝트가 없다 — S03 을 먼저')
      if (list.running !== existing.id) {
        log('switch to', existing.id)
        await shell.evaluate((id) => window.liteShell.projects('switch', { id }), existing.id)
      }
      await rec.until('프로젝트 홈', homeReady, 300000, 1000)
      await rec.adopt(shell)
      await sleep(1500)
    }
    if (await shell.evaluate(() => document.documentElement.dataset.theme) !== 'dark') await shell.locator('#btn-theme').click().catch(() => {})

    await rec.startVideo()

    // ── S03 프로젝트 생성 ──
    if (want('S03')) {
      rec.scene('S03', '프로젝트 생성')
      await sleep(1800)
      await rec.click(shell, shell.locator('#proj-btn'))
      await sleep(900)
      await rec.click(shell, shell.locator('#proj-new'))
      await sleep(700)
      await rec.type(shell, shell.locator('#proj-name'), NAME, { delay: 90 })
      await sleep(300)
      await rec.type(shell, shell.locator('#proj-desc'), DESC, { delay: 45 })
      await sleep(500)
      if (await shell.locator('#proj-sample').isChecked()) await rec.fail(shell, '예제 포함이 체크돼 있다')
      await rec.point(shell, shell.locator('#proj-ok'))
      await sleep(500)
      await rec.click(shell, shell.locator('#proj-ok'))
      rec.lapse()
      await rec.until('새 프로젝트 홈', homeReady, 300000, 1000)
      await rec.adopt(shell)
      await shell.locator('.card').first().waitFor()
      await sleep(1500)
      rec.real()
      if (await shell.evaluate(() => document.documentElement.dataset.theme) !== 'dark') await shell.locator('#btn-theme').click().catch(() => {})
      await sleep(1000)
      list = await projects()
      const proj = (list.projects || []).find((p) => p.name === NAME)
      if (!proj) await rec.fail(shell, '새 프로젝트가 목록에 없다')
      rec.fact('project', proj)
      rec.fact('project_running', list.running)
      log('project', proj.id)
      await rec.point(shell, shell.locator('#hello-proj'))
      await sleep(2500)
      await rec.point(shell, shell.locator('#proj-btn'))
      await sleep(1500)
      rec.fact('home_hello', await shell.locator('#hello-proj').innerText())
      rec.fact('home_proj_btn', await shell.locator('#proj-btn').innerText())
      rec.fact('home_cards', await shell.locator('.card-title').allInnerTexts())
      rec.fact('home_rows', await shell.locator('#rows tr').count())
      rec.fact('home_empty', await shell.locator('#empty').isVisible() ? await shell.locator('#empty').innerText() : '(hidden)')
      rec.fact('home_list_count', await shell.locator('#count').innerText().catch(() => ''))
      await rec.shot(shell, 'S03-home')
      await sleep(800)
    }

    // ── S05 데이터 소스·시스템 연결 ──
    if (want('S05')) {
      rec.scene('S05', '데이터 소스·시스템 연결')
      // 폼 칸: 커서는 보이게, 이동·멈춤은 짧게 (실속도 장면을 45~70초 안에)
      const ftype = async (pg, loc, text, delay = 30) => {
        loc = loc.first()
        await rec.click(pg, loc, { pause: 100, move: 320 })
        await loc.fill('').catch(() => {})
        if (delay > 0) await loc.pressSequentially(text, { delay }); else await loc.fill(text)
        await sleep(150)
      }
      await sleep(800)
      // ① 데이터소스
      const ds = await rec.openCard('데이터소스', 'view=datasources')
      page = ds
      await rec.until('데이터소스 화면', () => ds.locator('button[title="데이터소스 연결"]').isVisible(), 60000)
      await sleep(500)
      await rec.click(ds, ds.locator('button[title="데이터소스 연결"]'))
      const m = ds.locator('.fds-modal')
      await m.waitFor()
      await sleep(600)
      const field = (label) => m.locator('label', { hasText: new RegExp('^\\s*' + label) }).locator('input, select').first()
      await ftype(ds, field('이름'), DS.name, 60)
      await rec.point(ds, field('엔진'))
      await field('엔진').selectOption(DS.engine)
      await sleep(300)
      await ftype(ds, field('스키마'), DS.schema, 60)
      rec.lapse() // 접속 정보 입력은 빨리 넘긴다
      await ftype(ds, field('호스트'), DS.host, 20)
      await ftype(ds, field('포트'), DS.port, 20)
      await ftype(ds, field('데이터베이스'), DS.db, 30)
      await ftype(ds, field('사용자'), DS.user, 30)
      await ftype(ds, field('비밀번호'), DS_PW, 0)
      rec.real()
      await sleep(400)
      await rec.point(ds, m.locator('.fds-stmt'))
      await sleep(2400)
      rec.fact('ds_statement', (await m.locator('.fds-stmt').innerText()).replace(DS_PW, '***'))
      await rec.click(ds, m.locator('.fds-btn-primary'))
      await rec.until('permit_ledger 연결', async () => {
        if (await m.locator('.fds-err').count()) return true
        return !(await m.isVisible()) && (await ds.locator('.fds-ds', { hasText: DS.name }).count()) > 0
      }, 120000)
      if (await m.locator('.fds-err').count()) await rec.fail(ds, `연결 실패: ${await m.locator('.fds-err').first().innerText()}`)
      await sleep(900)
      await rec.click(ds, ds.locator('.fds-ds', { hasText: DS.name }))
      await rec.until('테이블 목록', async () => (await ds.locator('.fds-table').count()) >= 5, 30000)
      await sleep(1000)
      const tables = await ds.locator('.fds-table-name').allInnerTexts()
      rec.fact('ds_tables', tables)
      if (!TABLES.every((t) => tables.includes(t))) await rec.fail(ds, `테이블이 다르다: ${tables.join(',')}`)
      await rec.click(ds, ds.locator('.fds-table', { has: ds.locator('.fds-table-name', { hasText: /^permit$/ }) }))
      await rec.until('컬럼', async () => (await ds.locator('.fds-grid tbody tr').count()) > 0, 30000)
      await sleep(600)
      await rec.point(ds, ds.locator('.fds-grid'))
      await sleep(3000)
      rec.fact('ds_list', await ds.locator('.fds-ds').allInnerTexts())
      rec.fact('ds_head', await ds.locator('.fds-head').innerText().catch(() => ''))
      rec.fact('ds_table_list', await ds.locator('.fds-table').allInnerTexts())
      rec.fact('ds_permit_detail', (await ds.locator('.fds-detail').innerText().catch(() => '')).slice(0, 3000))
      await rec.shot(ds, 'S05-datasource')
      if (await ds.locator('.fds-err, .fds-banner').count()) await rec.fail(ds, `오류 표시: ${await ds.locator('.fds-err, .fds-banner').first().innerText()}`)

      // ② 시스템 등록
      const sys = await rec.openCard('시스템 등록', 'view=systems')
      page = sys
      await rec.until('시스템 화면', () => sys.locator('[data-testid=system-new]').isVisible(), 60000)
      await sleep(500)
      const next = async () => { await rec.click(sys, sys.locator('[data-testid=system-next]'), { pause: 450, move: 400 }) }
      await rec.click(sys, sys.locator('[data-testid=system-new]'))
      await sleep(500)
      await ftype(sys, sys.locator('[data-testid=system-display-name]'), SYS.display, 70)
      await ftype(sys, sys.locator('[data-testid=system-name]'), SYS.name, 60)
      await sleep(300)
      await next()
      // 프로토콜·스펙: REST, URL
      await rec.click(sys, sys.locator('[data-testid=system-form] label', { hasText: /^\s*URL\s*$/ }))
      await sleep(250)
      await ftype(sys, sys.locator('[data-testid=system-openapi-url]'), SYS.url + '/openapi.json', 30)
      await sleep(500)
      await next()
      rec.lapse() // 주소·인증·정책 단계는 빨리 넘긴다
      await ftype(sys, sys.locator('[data-testid=system-env-url-0]'), SYS.url, 25)
      await sleep(200)
      await next()
      // 인증: 없음 (기본값 확인)
      const auth = await sys.locator('[data-testid=system-auth-kind]').inputValue().catch(() => '?')
      rec.fact('sys_auth_kind', auth)
      if (auth !== 'none') { await rec.point(sys, sys.locator('[data-testid=system-auth-kind]')); await sys.locator('[data-testid=system-auth-kind]').selectOption('none'); await sleep(400) }
      await sleep(400)
      await next()
      await ftype(sys, sys.locator('[data-testid=system-form] .ds-field', { has: sys.locator('label', { hasText: '헬스 체크 경로' }) }).locator('input'), '/health', 40)
      await sleep(200)
      await next()
      rec.real()
      await sleep(300)
      await rec.click(sys, sys.locator('[data-testid=system-test]'))
      await rec.until('연결 테스트 결과', () => sys.locator('[data-testid=system-test-result]').isVisible(), 30000)
      await sleep(600)
      await rec.point(sys, sys.locator('[data-testid=system-test-result]'))
      await sleep(2200)
      const testText = await sys.locator('[data-testid=system-test-result]').innerText()
      rec.fact('sys_test_result', testText.replace(/응답 원문[\s\S]*$/, '').trim())
      rec.fact('sys_form_summary', await sys.locator('[data-testid=system-form] .sr-info').innerText().catch(() => ''))
      if (await sys.locator('[data-testid=system-test-result] .sr-test-row.bad').count()) await rec.fail(sys, `연결 테스트 실패: ${testText}`)
      await rec.click(sys, sys.locator('[data-testid=system-submit]'))
      await rec.until('permit-ops 등록', async () => (await sys.locator('[data-testid=system-banner]').innerText().catch(() => '')).length > 0 && (await sys.locator('[data-testid=operation-table]').isVisible()), 60000)
      const banner = await sys.locator('[data-testid=system-banner]').innerText()
      rec.fact('sys_banner', banner)
      if (await sys.locator('[data-testid=system-banner].error').count()) await rec.fail(sys, `등록 실패: ${banner}`)
      await sleep(1500)
      const ops = await sys.locator('[data-testid=operation-table] tbody tr').allInnerTexts()
      rec.fact('sys_operations', ops.map((s) => s.replace(/\s+/g, ' ').trim()))
      rec.fact('sys_ops_header', await sys.locator('.sr-ops-head label').innerText().catch(() => ''))
      rec.fact('sys_detail_info', await sys.locator('[data-testid=system-detail] .sr-info').innerText().catch(() => ''))
      const opCell = (id) => sys.locator('[data-testid=operation-table] tbody tr td code', { hasText: new RegExp('^' + id + '$') })
      await rec.point(sys, opCell('scheduleInspection'))
      await sleep(2500)
      await rec.point(sys, opCell('requestCorrection'))
      await sleep(2500)
      await rec.shot(sys, 'S05-system-detail')
      await rec.click(sys, sys.locator('[data-testid=system-registry] button', { hasText: '목록' }))
      await rec.until('시스템 목록', () => sys.locator(`[data-testid="system-card-${SYS.name}"]`).isVisible(), 30000)
      await sleep(500)
      await rec.point(sys, sys.locator(`[data-testid="system-card-${SYS.name}"]`))
      await sleep(2500)
      rec.fact('sys_list', (await sys.locator('[data-testid=system-grid]').innerText()).slice(0, 2000))
      await rec.shot(sys, 'S05-system-list')
    }
    await rec.end()
    log('done')
  } catch (e) {
    console.error(e)
    if (page) await rec.fail(page, String(e.message || e)).catch(() => {})
    process.exitCode = 1
  } finally {
    await rec.close()
  }
})()
