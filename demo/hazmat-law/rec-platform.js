// 촬영 묶음 platform — S17 프로젝트 가져오기·활성화 → S19 질의 → S20 앱 사용
//   bash run.sh rec-platform.js [--only=S19] [--oid=o-xxxx]
// 촬영용 Platform: http://127.0.0.1:29180 (데이터 ~/.local/share/ontological-demo/hazmat-law/platform)
// --only=…  그 장면만 (S19·S20 은 가져오기·활성화가 끝난 뒤). 폴더는 capture/platform-<장면들>.
'use strict'
const path = require('path')
const fs = require('fs')
const { Rec, sleep, log, HERE, PW, SCALE } = require('./lib')

const PLATFORM = 'http://127.0.0.1:29180'
const DATA = path.join(process.env.HOME, '.local/share/ontological-demo/hazmat-law/platform')
const KEY = 'hazmat-law'
const SEQ_TAG = 's2 전체'
const ONTO_NAME = '위험물 관리 법률'
const APP_NAME = '인허가증 법규 매핑'
const QUESTION = '유해화학물질 영업허가를 받은 사업자가 지켜야 할 의무와 근거 조문을 알려 줘'
const PERMIT = path.join(HERE, 'example/permits/유해화학물질_제조업_변경허가증.png')

const arg = (k) => { const a = process.argv.find((x) => x.startsWith(`--${k}=`)); return a ? a.slice(k.length + 3) : null }
const only = (arg('only') || '').split(',').filter(Boolean)
const want = (id) => !only.length || only.includes(id)
let oid = arg('oid') || ''

async function token() {
  const env = Object.fromEntries(fs.readFileSync(path.join(DATA, 'platform.env'), 'utf8')
    .split('\n').filter((l) => /^[A-Z_]+=/.test(l)).map((l) => [l.slice(0, l.indexOf('=')), l.slice(l.indexOf('=') + 1)]))
  const r = await fetch('http://127.0.0.1:54321/auth/v1/token?grant_type=password', { method: 'POST',
    headers: { apikey: env.SUPABASE_PUBLISHABLE_KEY, 'content-type': 'application/json' },
    body: JSON.stringify({ email: 'manual-shots@uengine.org', password: 'manual-shots-pw' }) })
  const t = (await r.json()).access_token
  if (!t) throw new Error(`login failed ${r.status}`)
  return t
}

;(async () => {
  const rec = new Rec('platform' + (only.length ? '-' + only.join('-') : ''))
  let page = null
  const t0 = Date.now()
  try {
    const tok = await token()
    // lib.launchWeb 은 이 Chromium 에서 --kiosk 가 듣지 않고(탭 줄·주소창이 보인다) 창이 1.5배 커진다 —
    // 창 크기를 CSS px(1280×720)로 주고, CDP 로 전체 화면(테두리 없음)으로 만든다.
    const exe = process.env.DEMO_CHROME || path.join(process.env.HOME, '.cache/ms-playwright/chromium-1248/chrome-linux64/chrome')
    const browser = await PW.chromium.launch({ headless: false, executablePath: exe,
      args: ['--no-sandbox', `--force-device-scale-factor=${SCALE}`, '--window-size=1280,720', '--window-position=0,0', '--hide-scrollbars',
        '--disable-infobars', '--no-first-run', '--lang=ko-KR'] })
    rec.browser = browser
    const ctx = await browser.newContext({ viewport: null, locale: 'ko-KR', timezoneId: 'Asia/Seoul' })
    await ctx.addCookies([{ name: 'access_token', value: tok, domain: '127.0.0.1', path: '/', sameSite: 'Lax' }])
    page = await ctx.newPage()
    await rec.adopt(page)
    const cdp = await ctx.newCDPSession(page)
    const { windowId } = await cdp.send('Browser.getWindowForTarget')
    await cdp.send('Browser.setWindowBounds', { windowId, bounds: { windowState: 'fullscreen' } })
    await page.goto(PLATFORM + '/#/', { waitUntil: 'networkidle' })
    rec.fact('viewport', await page.evaluate(() => [innerWidth, innerHeight, devicePixelRatio]))
    // 어두운 테마(Studio 와 같은 localStorage 키) — 녹화 전
    await page.evaluate(() => { try { localStorage.setItem('os-theme', 'dark') } catch {} })
    await page.reload({ waitUntil: 'networkidle' })
    await rec.adopt(page)
    await page.locator('.side .status-row b').first().waitFor({ timeout: 30000 })
    const api = (u, opt) => page.evaluate(([u, opt]) => fetch(u, opt || {}).then(async (r) => ({ status: r.status, body: await r.json().catch(() => null) })), [u, opt || null])
    const toasts = () => page.evaluate(() => [...document.querySelectorAll('.banner.err, [class*=toast], [role=alert]')].filter((e) => e.offsetParent).map((e) => e.innerText.trim()).filter(Boolean)).catch(() => [])
    const rail = (label) => page.locator('.side .side-item', { hasText: label }).first()
    rec.fact('me', (await api('/api/me')).body)
    const findOid = async () => {
      const os = (await api('/api/ontologies')).body || []
      const o = os.find((x) => x.name === ONTO_NAME)
      return o ? o.id : ''
    }
    if (!want('S17') && !oid) oid = await findOid()
    if (!want('S17')) {
      if (!oid) throw new Error('온톨로지가 없다 — S17 먼저')
      await page.evaluate((id) => { try { localStorage.setItem('ogp-current', id) } catch {} }, oid)
      await page.reload({ waitUntil: 'networkidle' })
      await rec.adopt(page)
      await page.locator('.side .status-row b').first().waitFor({ timeout: 30000 })
    }
    await sleep(1000)

    await rec.startVideo()
    await sleep(1200)

    // ─────────────────── S17 프로젝트 가져오기 · 활성화 ───────────────────
    if (want('S17')) {
      rec.scene('S17', '프로젝트 가져오기 · 활성화')
      await rec.point(page, page.locator('h1.hello'), 600)
      await sleep(1600)
      rec.fact('home_text', (await page.locator('main').innerText()).slice(0, 800))
      rec.fact('rail_user', await page.locator('.side .status-row').first().innerText())
      await rec.click(page, rail('프로젝트 가져오기'))
      await page.locator('h1', { hasText: '프로젝트 가져오기' }).waitFor({ timeout: 15000 })
      await rec.until('첫 목록', async () => !(await page.getByText('불러오는 중…').count()), 30000)
      await sleep(1200)
      await rec.click(page, page.getByRole('button', { name: '목록 새로고침' }))
      await rec.until('목록', async () => !(await page.getByText('불러오는 중…').count()), 30000)
      const row = page.locator('tr', { hasText: KEY }).filter({ hasText: SEQ_TAG }).first()
      await rec.until('s2 줄', () => row.isVisible(), 30000)
      await sleep(900)
      const rows = page.locator('tr', { hasText: KEY })
      const rowTexts = []
      for (let i = 0; i < await rows.count(); i++) rowTexts.push((await rows.nth(i).innerText()).replace(/\s+/g, ' ').trim())
      rec.fact('list_rows_hazmat', rowTexts)
      await rec.point(page, row.locator('td').nth(1), 600)
      await sleep(900)
      await rec.point(page, row.locator('td').nth(2), 500)
      await sleep(1200)
      await rec.click(page, row.getByRole('button', { name: '불러오기' }))
      const i0 = Date.now()
      const job = page.locator('.panel').filter({ has: page.locator('.stages') }).first()
      await job.waitFor({ timeout: 30000 })
      await job.scrollIntoViewIfNeeded().catch(() => {})
      await sleep(1200)
      rec.lapse()
      const stageSeen = []
      await rec.until('가져오기 끝', async () => {
        const st = (await job.locator('.row').first().locator('span.tag').last().innerText().catch(() => '')).trim()
        if (st && stageSeen[stageSeen.length - 1] !== st) { stageSeen.push(st); log('  stage', st) }
        return st === '완료' || st === '실패'
      }, 15 * 60000, 700)
      const importSec = Math.round((Date.now() - i0) / 1000)
      rec.fact('import_sec', importSec)
      rec.fact('import_stage_tags_seen', stageSeen)
      await job.scrollIntoViewIfNeeded().catch(() => {})
      await sleep(600)
      rec.real()
      const jobText = await job.innerText()
      rec.fact('import_panel', jobText.slice(0, 3000))
      if (/실패/.test(stageSeen[stageSeen.length - 1] || '')) await rec.fail(page, '가져오기 실패: ' + jobText.slice(0, 500))
      rec.fact('stage_texts', await job.locator('.stage').allInnerTexts())
      await rec.point(page, job.locator('.row').first().locator('span.tag', { hasText: '완료' }).first(), 600)
      await sleep(2500)
      const href = await job.locator('a.btn[href^="#/admin/o/"]').getAttribute('href').catch(() => null)
      oid = (href && (href.match(/o\/([^/?#]+)/) || [])[1]) || oid
      rec.fact('oid', oid)
      rec.fact('version_tag', await job.locator('.row span.tag', { hasText: /^v\d+/ }).first().innerText().catch(() => ''))
      const cred = page.locator('.panel', { hasText: '계정 정보 입력' })
      rec.fact('credentials_panel', (await cred.count()) ? await cred.first().innerText() : '(표시되지 않음)')
      rec.fact('credentials_api', (await api(`/api/admin/ontologies/${oid}/versions/${(rec.facts.version_tag || '').replace(/^v/, '')}/credentials`)).body)
      // 활성화
      const act = page.getByRole('button', { name: '이 버전 활성화' })
      await rec.click(page, act)
      const a0 = Date.now()
      rec.lapse()
      await rec.until('활성화', async () => (await page.locator('span.tag.ok', { hasText: '활성화했습니다' }).count()) > 0 ||
        (await page.locator('.banner.err').count()) > 0, 15 * 60000, 500)
      const activateSec = Math.round((Date.now() - a0) / 1000)
      rec.fact('activate_sec', activateSec)
      rec.real()
      if (await page.locator('.banner.err').count()) await rec.fail(page, '활성화 오류: ' + (await page.locator('.banner.err').first().innerText()))
      await sleep(500)
      await rec.point(page, page.locator('span.tag.ok', { hasText: '활성화했습니다' }), 600)
      await sleep(3000)
      rec.fact('after_activate_panel', (await job.innerText()).slice(0, 3000))
      rec.fact('rail_ontology', await page.locator('.side .proj-btn').innerText().catch(() => ''))
      rec.fact('S17_toasts', await toasts())
      await rec.shot(page, 'S17-end')
      await rec.end()
    }

    if (!oid) oid = await findOid()
    rec.fact('oid', oid)

    // ─────────────────── S19 질의 ───────────────────
    if (want('S19')) {
      rec.scene('S19', '질의')
      await sleep(800)
      await rec.click(page, rail('질의'))
      const ta = page.locator('.chat-input-bar textarea')
      await ta.waitFor({ timeout: 30000 })
      await sleep(800)
      // 이미 대화가 열려 있으면 새 대화
      if ((await page.locator('.msg').count()) > 0) await rec.click(page, page.locator('.ask-new'))
      await rec.until('질의 입력', () => ta.isEnabled(), 60000)
      // 왼쪽 레일을 휠로 내려 로그인한 사용자 이름이 보이게 한다 (1280×720 에서는 레일 아래가 잘린다)
      await rec.point(page, rail('업무 시스템'), 500)
      const rb = await rail('업무 시스템').boundingBox()
      await page.mouse.move(rb.x + 60, rb.y + rb.height / 2)
      for (let i = 0; i < 6; i++) { await page.mouse.wheel(0, 40); await sleep(70) }
      await sleep(600)
      const statusVisible = await page.locator('.side .status-row b').first().evaluate((el) => el.getBoundingClientRect().bottom <= innerHeight)
      rec.fact('user_name_in_view', statusVisible)
      if (!statusVisible) await rec.fail(page, '레일의 사용자 이름이 화면에 없다')
      await rec.point(page, page.locator('.side .status-row b').first(), 500)
      await sleep(1200)
      await rec.type(page, ta, QUESTION, { delay: 65 })
      if ((await ta.inputValue()) !== QUESTION) await rec.fail(page, '질문이 그대로 들어가지 않았다')
      await sleep(700)
      const q0 = Date.now()
      await ta.press('Enter')
      await rec.until('답 시작', async () => !(await ta.isEnabled()), 30000, 200)
      await sleep(1500)
      rec.lapse()
      const scroller = page.locator('.chat-messages')
      await rec.until('답 끝', async () => {
        await scroller.evaluate((el) => { el.scrollTop = el.scrollHeight }).catch(() => {})
        return ta.isEnabled()
      }, 10 * 60000, 1000)
      const askSec = Math.round((Date.now() - q0) / 1000)
      rec.fact('ask_sec', askSec)
      const ans = page.locator('.msg-assistant').last()
      const ansMd = ans.locator('.md')
      const answer = (await ansMd.innerText()).trim()
      rec.fact('answer', answer.slice(0, 6000))
      rec.fact('answer_len', answer.length)
      rec.fact('answer_tools', await ans.locator('.tool-activity-summary').innerText().catch(() => ''))
      // 답의 처음으로 (질문이 보이게)
      await scroller.evaluate((el) => {
        const u = el.querySelectorAll('.msg-user'); const q = u[u.length - 1]
        el.scrollTop = q ? Math.max(0, q.offsetTop - 20) : 0
      })
      await sleep(600)
      rec.real()
      await sleep(2500)
      const fails = []
      if (answer.length < 40) fails.push('답이 비었다')
      if (!/화학물질관리법/.test(answer) || !/제\s*\d+\s*조/.test(answer)) fails.push('화학물질관리법 조문이 없다')
      if (/오류|실패했습니다/.test(answer.slice(0, 200))) fails.push('답에 오류 문구')
      if (fails.length) await rec.fail(page, fails.join(' / '))
      // 천천히 내려 본다 (≈8초) — 「한계」 문단 앞에서 멈춘다
      const scrolled = await scroller.evaluate(async (el) => {
        const msgs = el.querySelectorAll('.msg-assistant'); const md = msgs[msgs.length - 1].querySelector('.md')
        const top = (n) => n.getBoundingClientRect().top - el.getBoundingClientRect().top + el.scrollTop
        let stop = el.scrollHeight - el.clientHeight
        let limitAt = null
        for (const c of md.children) {
          if (/^H[1-6]$|^P$|^STRONG$/.test(c.tagName) && /한계|제한 사항|유의|주의할 점|확인하지 못|온톨로지에 없/.test((c.innerText || '').slice(0, 40))) {
            limitAt = top(c); stop = Math.min(stop, Math.max(0, limitAt - el.clientHeight + 8)); break
          }
        }
        const from = el.scrollTop
        if (stop <= from) return { px: 0, from, stop, limitAt }
        const dist = stop - from
        const ms = Math.max(6000, Math.min(9000, dist * 6))
        const t0 = performance.now()
        await new Promise((res) => { const step = (now) => { const k = Math.min(1, (now - t0) / ms); el.scrollTop = from + dist * (k < 0.5 ? 2 * k * k : 1 - Math.pow(-2 * k + 2, 2) / 2); if (k < 1) requestAnimationFrame(step); else res() }; requestAnimationFrame(step) })
        return { px: dist, ms, from, stop, limitAt }
      })
      rec.fact('answer_scroll', scrolled)
      if (!scrolled.px) await sleep(6000)
      await sleep(3000)
      rec.fact('rail_user_S19', await page.locator('.side .status-row').first().innerText())
      rec.fact('S19_toasts', await toasts())
      await rec.shot(page, 'S19-end')
      await rec.end()
    }

    // ─────────────────── S20 앱 사용 ───────────────────
    if (want('S20')) {
      rec.scene('S20', '앱 사용')
      await sleep(800)
      await rec.click(page, rail('앱'))
      const card = page.locator('.app-card', { hasText: APP_NAME }).first()
      await card.waitFor({ timeout: 30000 })
      await sleep(1200)
      rec.fact('apps_list', await page.locator('.app-grid').innerText())
      await rec.click(page, card)
      // 진짜 마우스를 iframe 밖(Platform 머리)으로 — iframe 위에 머물면 title 툴팁(「인허가증 법규 매핑」)이 화면에 뜬다
      await page.mouse.move(560, 22)
      const frameEl = page.locator('iframe[data-app]')
      await frameEl.waitFor({ timeout: 30000 })
      const frame = page.frameLocator('iframe[data-app]')
      rec.fact('codeapp_head', await page.locator('.codeapp-head').innerText())
      await rec.until('앱 표시', async () => (await frame.locator('.drop').isVisible()) && /\d/.test(await frame.locator('.kpi.main .k-value').first().innerText()), 60000)
      await sleep(2000)
      rec.fact('app_first_text', (await frame.locator('body').innerText()).slice(0, 1500))
      const runsNow = async () => { const r = await api(`/api/ontologies/${oid}/agent-runs`); const b = r.body; return { list: (b && (b.items || b.runs || (Array.isArray(b) ? b : []))) || [], raw: b } }
      const runs0 = (await runsNow()).list.length
      const drop = frame.locator('.drop')
      await rec.point(page, drop, 650)
      await page.evaluate(() => { const c = document.getElementById('__demo_cursor'); if (c) { const m = /translate\(([\d.]+)px,\s*([\d.]+)px/.exec(c.style.transform); if (m && window.__demoClick) window.__demoClick(+m[1] + 3, +m[2] + 2) } }).catch(() => {})
      await sleep(500)
      await frame.locator('input[type=file]').setInputFiles(PERMIT)
      const previewImg = frame.locator('.preview img')
      const hasPreview = await rec.until('스캔본 미리보기', () => previewImg.isVisible(), 15000).catch(() => false)
      rec.fact('scan_preview_shown', !!hasPreview)
      if (!hasPreview) await rec.fail(page, '스캔본 미리보기가 없다')
      await rec.point(page, previewImg, 600)
      await sleep(2000)
      const goBtn = frame.locator('.actions button.primary', { hasText: '법규 매핑 실행' })
      await rec.click(page, goBtn, { pause: 150 })
      // 진짜 마우스를 iframe 밖(Platform 머리)으로 — iframe 위에 머물면 title 툴팁(「인허가증 법규 매핑」)이 화면에 뜬다
      await page.mouse.move(560, 22)
      const u0 = Date.now()
      await rec.until('실행 시작', () => frame.locator('.progress').isVisible(), 15000).catch(() => {})
      await sleep(1500)
      rec.lapse()
      await rec.until('Agent 끝', async () => !(await frame.locator('.progress').isVisible()) && !(await frame.locator('.loading').isVisible()), 6 * 60000, 1000)
      const agentSec = Math.round((Date.now() - u0) / 1000)
      rec.fact('agent_sec_wall', agentSec)
      await sleep(1500)
      const { list: runList, raw: runRaw } = await runsNow()
      rec.fact('agent_runs_count', { before: runs0, after: runList.length })
      const row = [...runList].sort((a, b) => String(b.at || b.started_at || '').localeCompare(String(a.at || a.started_at || '')))[0] || null
      rec.fact('agent_run_row', row)
      rec.fact('agent_runs_raw_head', JSON.stringify(runRaw).slice(0, 3000))
      // 결과의 처음으로
      await frame.locator('body').evaluate(() => { window.scrollTo(0, 0); document.querySelectorAll('*').forEach((e) => { if (e.scrollHeight > e.clientHeight + 4 && /(auto|scroll)/.test(getComputedStyle(e).overflowY)) e.scrollTop = 0 }) }).catch(() => {})
      await sleep(600)
      rec.real()
      await sleep(1500)
      const resultText = await frame.locator('body').innerText()
      rec.fact('app_result_text', resultText.slice(0, 6000))
      rec.fact('permit_read', await frame.locator('dl.permit').innerText().catch(() => ''))
      rec.fact('result_groups', await frame.locator('.result').innerText().catch(() => ''))
      rec.fact('app_banners', await frame.locator('.banner').allInnerTexts().catch(() => []))
      rec.fact('app_error_banners', await frame.locator('.banner.err').allInnerTexts().catch(() => []))
      rec.fact('app_note_banner', await frame.locator('.banner.warn').allInnerTexts().catch(() => []))
      // 읽은 값을 가리킨다
      const permitBox = frame.locator('dl.permit')
      if (await permitBox.count()) { await rec.point(page, permitBox, 600); await sleep(2500) }
      // 법령 묶음을 천천히 내려 본다 (≈10초)
      const scrolled = await frame.locator('body').evaluate(async () => {
        const cands = [document.scrollingElement, ...document.querySelectorAll('*')].filter((e) => e && e.scrollHeight > e.clientHeight + 40 &&
          (e === document.scrollingElement || /(auto|scroll)/.test(getComputedStyle(e).overflowY)))
        const pick = cands.filter((e) => /제\s*\d+\s*조/.test(e.innerText || '')).sort((a, b) => (b.scrollHeight - b.clientHeight) - (a.scrollHeight - a.clientHeight))[0]
        if (!pick) return { px: 0 }
        const dist = pick.scrollHeight - pick.clientHeight
        const ms = Math.max(8000, Math.min(11000, dist * 8))
        const from = pick.scrollTop, t0 = performance.now()
        await new Promise((res) => { const step = (now) => { const k = Math.min(1, (now - t0) / ms); pick.scrollTop = from + (dist - from) * (k < 0.5 ? 2 * k * k : 1 - Math.pow(-2 * k + 2, 2) / 2); if (k < 1) requestAnimationFrame(step); else res() }; requestAnimationFrame(step) })
        return { px: dist, ms, tag: pick.tagName, cls: String(pick.className).slice(0, 60) }
      }).catch((e) => ({ error: String(e) }))
      rec.fact('result_scroll', scrolled)
      if (!scrolled.px) await sleep(8000)
      await sleep(2500)
      await rec.shot(page, 'S20-end')
      rec.fact('S20_toasts', await toasts())
      // 검증
      const fails = []
      if (!/유해화학물질\s*제조업/.test(resultText)) fails.push('읽은 값: 유해화학물질 제조업 없음')
      if (!/N,\s*N-디메틸포름아/.test(resultText)) fails.push('읽은 값: N,N-디메틸포름아미드 없음')
      if (!/1111-22-33|가나다/.test(resultText)) fails.push('읽은 값: 허가번호·가나다㈜ 없음')
      if (!/화학물질관리법/.test(resultText)) fails.push('화학물질관리법 없음')
      const levels = ['시행령', '시행규칙', '고시'].filter((x) => (rec.facts.result_groups || '').includes(x))
      if (!levels.length) fails.push('법률 외 위계(시행령·시행규칙·고시)가 없다')
      if (((rec.facts.result_groups || '').match(/제\s*\d+\s*조/g) || []).length < 3) fails.push('조문 번호가 거의 없다')
      if ((rec.facts.app_error_banners || []).length) fails.push('앱에 오류 배너')
      rec.fact('S20_verify', { ok: !fails.length, fails, levels })
      await rec.end()
      if (fails.length) await rec.fail(page, fails.join(' / '))
    }
    rec.fact('wall_sec', Math.round((Date.now() - t0) / 1000))
    log('done')
  } catch (e) {
    console.error(e)
    if (page) await rec.fail(page, String(e.message || e)).catch(() => {})
    process.exitCode = 1
  } finally {
    await rec.close()
    process.exit(process.exitCode || 0)
  }
})()
