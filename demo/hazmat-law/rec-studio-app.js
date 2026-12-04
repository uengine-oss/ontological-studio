// 촬영 묶음 studio-app — S11 Agent 생성 → S12 앱 프롬프트 → S13 앱 생성(빨리 보기) → S14 앱 확인 → S15 Platform 으로 발행
//   DEMO_USER_DATA=~/.local/share/ontological-demo/hazmat-law/studio bash run.sh rec-studio-app.js [--only=S14,S15] [--fix="…"] [--preview]
// 전제: studio.before-studio-app (S09 까지 찍은 상태 — Agent·앱 없음).
// --only=…  그 장면만(앞 장면이 만든 것 — Agent·앱 — 은 이미 있어야 한다). 폴더는 capture/studio-app-<장면들>.
// --fix="…" S14 앞에서(cut) 코딩 에이전트에게 한 문장으로 고쳐 달라고 한다(사람이 하듯). 여러 번 주면 차례로.
// --preview S14 를 앱 탭이 아니라 코드 앱 화면의 미리보기에서.
'use strict'
const path = require('path')
const fs = require('fs')
const { execFileSync } = require('child_process')
const { Rec, sleep, log, HERE } = require('./lib')
const { DEF, ID: AGENT_ID } = require('./law-mapper-def')

const NAME = '위험물 관리 법률'
const APP_NAME = '인허가증 법규 매핑'
const APP_PROMPT = '인허가증 스캔본(이미지·PDF)을 올리면 법규 매핑 에이전트가 그 파일을 읽고 적용되는 법규를 찾아 보여 주는 화면. 왼쪽에는 올린 인허가증의 미리보기와 에이전트가 읽은 내용, 오른쪽에는 법률·시행령·시행규칙·고시 순으로 관련 조문과 적용 이유를 법령별로 묶어서. 맨 위에는 등록된 법령 수와 조문 수.'
const PERMIT = path.join(HERE, 'example/permits/위험물제조소등_완공검사합격확인증.png')
const PUBLISH_KEY = 'hazmat-law'
const PLATFORM = 'http://127.0.0.1:29180'

const arg = (k) => { const a = process.argv.find((x) => x.startsWith(`--${k}=`)); return a ? a.slice(k.length + 3) : null }
const only = (arg('only') || '').split(',').filter(Boolean)
const want = (id) => !only.length || only.includes(id)
const FIXES = process.argv.filter((x) => x.startsWith('--fix=')).map((x) => x.slice(6))
const USE_PREVIEW = process.argv.includes('--preview')
const FULL = process.argv.includes('--full') // 「전체 다시 올리기」
let ended = false

;(async () => {
  const rec = new Rec('studio-app' + (only.length ? '-' + only.join('-') : ''))
  let board = null   // 「온톨로지 앱」 탭
  let appTab = null  // 앱 탭(앱 탭으로 열기)
  let page = null
  const t0 = Date.now()
  try {
    const { app, shell } = await rec.launchStudio(process.env.DEMO_USER_DATA)
    page = shell
    await rec.until('프로젝트 홈', async () => (await shell.locator('#hello-proj').innerText().catch(() => '')).includes(NAME)
      && (await shell.locator('#status .status-row:first-child .dot.ok').count()) > 0, 300000, 1000)
    if (await shell.evaluate(() => document.documentElement.dataset.theme) !== 'dark') await shell.locator('#btn-theme').click().catch(() => {})
    await sleep(1500)

    const api = (u, opt) => board.evaluate(([u, opt]) => fetch(u, opt).then((r) => r.json()).catch((e) => ({ __error: String(e) })), [u, opt || null])
    const toasts = (p) => p.evaluate(() => [...document.querySelectorAll('[class*=toast], [role=alert]')].filter((e) => e.offsetParent).map((e) => e.innerText.trim()).filter(Boolean)).catch(() => [])
    const shellTab = (title) => shell.locator('.tab', { has: shell.locator('.tab-title', { hasText: title }) }).first()
    const openBoard = async (show) => {
      board = await rec.openCard('온톨로지 앱', 'view=board', { show })
      page = board
      await board.getByTestId('agent-list').waitFor({ timeout: 60000 })
      await sleep(800)
    }
    const appsNow = async () => { const r = await api('/codeapps/api/apps'); return Array.isArray(r) ? r : (r.apps || []) }
    const runsNow = async () => { const r = await api('/codeapps/api/agent-runs'); return { list: r.runs || r.items || (Array.isArray(r) ? r : []), raw: r } }
    // 화면 밖 준비 — Platform 발행 설정이 이미 있으면 기록만
    const pre = { tabs: app.windows().map((w) => w.url()) }

    // ─────────────────── 시작 ───────────────────
    if (!want('S11')) {
      await openBoard(false)
      await rec.hideCursor(board, true)
    }
    await rec.startVideo()
    await sleep(1200)

    // ─────────────────── S11 Agent 생성 ───────────────────
    if (want('S11')) {
      rec.scene('S11', 'Agent 생성')
      await sleep(1000)
      await openBoard(true)
      const before = await api('/codeapps/api/agent-defs')
      rec.fact('agent_defs_before', before)
      if (Array.isArray(before) && before.some((a) => a.id === AGENT_ID)) await rec.fail(board, `${AGENT_ID} 가 이미 있다 — 복사본에서 다시`)
      await rec.click(board, board.getByTestId('agent-new'))
      await board.getByTestId('agent-form').waitFor()
      await sleep(500)
      await rec.type(board, board.getByTestId('agent-name'), DEF.name, { delay: 75 })
      const idBox = board.getByTestId('agent-id')
      await rec.click(board, idBox, { pause: 150 })
      await idBox.fill('')
      await idBox.pressSequentially(AGENT_ID, { delay: 60 })
      await sleep(300)
      await rec.type(board, board.locator('[data-testid=agent-form] input[placeholder^="무엇을 하는"]'), DEF.description, { delay: 45 })
      await rec.click(board, board.locator('[data-testid=agent-form] input[type=radio][value=answer]'), { pause: 700 })
      const ins = board.getByTestId('agent-instructions')
      await rec.click(board, ins, { pause: 200 })
      rec.lapse()
      await ins.fill('')
      await ins.pressSequentially(DEF.instructions, { delay: 6 })
      await sleep(300)
      rec.real()
      await sleep(400)
      await rec.type(board, board.locator('[data-testid=agent-form] input[placeholder^="예: 고객"]'), DEF.input_hint, { delay: 45 })
      const shown = await ins.inputValue()
      if (shown !== DEF.instructions) await rec.fail(board, '지시문이 그대로 들어가지 않았다')
      await sleep(1200)
      await rec.click(board, board.getByTestId('agent-save'))
      const card = board.getByTestId(`agent-${AGENT_ID}`)
      await card.waitFor({ timeout: 15000 })
      await sleep(600)
      if (await board.getByTestId('agent-form').isVisible().catch(() => false)) {
        // 저장 뒤에도 폼이 열려 있으면 카드가 보이게 내린다
        log('form still open after save')
      }
      await card.scrollIntoViewIfNeeded()
      await rec.point(board, card, 500)
      await sleep(2000)
      rec.fact('agent_card', await card.innerText())
      const defs = await api('/codeapps/api/agent-defs')
      rec.fact('agent_def_saved', Array.isArray(defs) ? defs.find((a) => a.id === AGENT_ID) : defs)
      rec.fact('S11_toasts', await toasts(board))
      await rec.shot(board, 'S11-end')
    }

    // ─────────────────── S12 앱 프롬프트 ───────────────────
    if (want('S12')) {
      if (!board) await openBoard(false)
      rec.scene('S12', '앱 프롬프트')
      await sleep(600)
      const maker = board.getByTestId('app-maker')
      await maker.evaluate((el) => el.scrollIntoView({ behavior: 'smooth', block: 'start' }))
      await sleep(1200)
      await rec.click(board, board.getByTestId('app-mode-code'))
      await sleep(500)
      await rec.type(board, board.getByTestId('app-name'), APP_NAME, { delay: 75 })
      await rec.click(board, board.getByTestId('app-prompt'), { pause: 200 })
      await board.keyboard.type(APP_PROMPT, { delay: 38 })
      await sleep(400)
      await rec.point(board, board.getByTestId('app-prompt'), 400)
      await sleep(2500)
      const shownPrompt = (await board.getByTestId('app-prompt').innerText()).trim()
      rec.fact('prompt_shown', shownPrompt)
      if (shownPrompt.replace(/\s+/g, ' ') !== APP_PROMPT) await rec.fail(board, `프롬프트가 다르다: ${shownPrompt}`)
      rec.fact('app_name_shown', await board.getByTestId('app-name').inputValue())
      await rec.point(board, board.getByTestId('app-make'))
      await sleep(1300)
      await rec.shot(board, 'S12-end')
    }

    // ─────────────────── S13 앱 생성 ───────────────────
    if (want('S13')) {
      rec.scene('S13', '앱 생성')
      await sleep(300)
      await rec.click(board, board.getByTestId('app-make'))
      const a0 = Date.now()
      await board.getByTestId('codeapp-view').waitFor({ timeout: 60000 })
      await sleep(5000)
      rec.lapse()
      const thread = board.getByTestId('codeapp-thread')
      const MAX = 30 * 60000
      let lastLog = 0
      for (;;) {
        await thread.evaluate((el) => { el.scrollTop = el.scrollHeight }).catch(() => {})
        const running = await board.getByTestId('codeapp-running').count()
        const state = await board.getByTestId('codeapp-state').innerText().catch(() => '')
        if (!running && /완료|실패|멈춤/.test(state)) break
        if (Date.now() - a0 > MAX) await rec.fail(board, '코드 앱: 30분 안에 끝나지 않았다')
        if (Date.now() - lastLog > 120000) { lastLog = Date.now(); log(`  app turn ${Math.round((Date.now() - a0) / 1000)}s`) }
        await sleep(2000)
      }
      const appSec = Math.round((Date.now() - a0) / 1000)
      rec.fact('app_sec', appSec)
      await thread.evaluate((el) => { el.scrollTop = el.scrollHeight }).catch(() => {})
      await sleep(1500) // 미리보기가 다시 그려질 틈
      rec.real()
      const state = await board.getByTestId('codeapp-state').innerText().catch(() => '')
      rec.fact('app_state', state)
      await rec.point(board, board.locator('iframe[data-testid=codeapp-preview]'), 600).catch(() => {})
      await sleep(4000)
      rec.fact('app_report', (await board.locator('.ca-report, .ca-text').last().innerText().catch(() => '')).slice(0, 3000))
      rec.fact('app_thread_tail', (await thread.innerText().catch(() => '')).slice(-3000))
      await rec.shot(board, 'S13-end')
      if (!/완료/.test(state)) await rec.fail(board, `코드 앱 생성이 완료되지 않았다: ${state}`)
    }

    // 코드 앱 id·파일
    const apps = await appsNow()
    const ca = apps.find((x) => x.name === APP_NAME) || null
    if (!ca && (want('S14') || want('S13'))) await rec.fail(board, `코드 앱 「${APP_NAME}」 이 없다: ${JSON.stringify(apps).slice(0, 300)}`)
    if (ca) {
      const meta = await api(`/codeapps/api/apps/${ca.id}`)
      rec.fact('app_id', ca.id)
      rec.fact('app_files', (meta.files || []).map((f) => ({ path: f.path, size: f.size })))
      // 앱이 Agent 를 부르는 곳(파일 첨부)
      const calls = []
      for (const f of meta.files || []) {
        if (!/\.(js|vue|html|mjs)$/.test(f.path)) continue
        const src = await board.evaluate(([id, p]) => fetch(`/codeapps/api/apps/${id}/file?path=${encodeURIComponent(p)}`).then((r) => r.text()), [ca.id, f.path]).catch(() => '')
        const lines = src.split('\n')
        lines.forEach((l, i) => { if (/agent\(|files\s*:|type=["']?file|createObjectURL/.test(l)) calls.push(`${f.path}:${i + 1}: ${l.trim().slice(0, 200)}`) })
      }
      rec.fact('app_agent_calls', calls.slice(0, 40))
    }

    // ─────────────────── S14 앱 확인 ───────────────────
    if (want('S14')) {
      // 코드 앱 화면에 있지 않으면 갤러리에서 연다(화면 밖)
      if (!(await board.getByTestId('codeapp-view').isVisible().catch(() => false))) {
        rec.cut()
        await board.locator('.cl-card', { hasText: APP_NAME }).first().click()
        await board.getByTestId('codeapp-view').waitFor({ timeout: 30000 })
        await sleep(2500)
        rec.uncut()
      }
      // 사람이 하듯 고쳐 달라고 하기(버림)
      const fixPrompts = []
      for (const fx of FIXES) {
        rec.cut()
        log('fix prompt:', fx)
        const box = board.getByTestId('codeapp-input')
        await box.click()
        await board.keyboard.type(fx, { delay: 20 })
        await sleep(400)
        await board.getByTestId('codeapp-send').click()
        await board.getByTestId('codeapp-running').waitFor({ timeout: 30000 }).catch(() => {})
        const f0 = Date.now()
        for (;;) {
          const running = await board.getByTestId('codeapp-running').count()
          const state = await board.getByTestId('codeapp-state').innerText().catch(() => '')
          if (!running && /완료|실패|멈춤/.test(state)) break
          if (Date.now() - f0 > 30 * 60000) await rec.fail(board, '고치기: 30분 안에 끝나지 않았다')
          await sleep(2000)
        }
        const st = await board.getByTestId('codeapp-state').innerText().catch(() => '')
        fixPrompts.push({ prompt: fx, sec: Math.round((Date.now() - f0) / 1000), state: st,
          report: (await board.locator('.ca-report, .ca-text').last().innerText().catch(() => '')).slice(0, 1500) })
        rec.fact('fix_prompts', fixPrompts)
        await board.getByTestId('codeapp-thread').evaluate((el) => { el.scrollTop = el.scrollHeight }).catch(() => {})
        await sleep(2500)
        rec.uncut()
        if (!/완료/.test(st)) await rec.fail(board, `고치기 실패: ${st}`)
      }

      await rec.hideCursor(board, false)
      rec.scene('S14', '앱 확인')
      await sleep(800)
      let host, frame
      if (USE_PREVIEW) {
        host = board
        frame = board.frameLocator('iframe[data-testid=codeapp-preview]')
      } else {
        const before = new Set(app.windows())
        await rec.click(board, board.getByTestId('codeapp-open-tab'))
        for (let i = 0; i < 100 && !appTab; i++) {
          appTab = app.windows().find((x) => !before.has(x) && /\/apps\//.test(x.url())) || null
          if (!appTab) await sleep(200)
        }
        if (!appTab) await rec.fail(board, '앱 탭이 열리지 않았다')
        await appTab.waitForLoadState('networkidle').catch(() => {})
        await rec.adopt(appTab)
        host = appTab
        page = appTab
        rec.fact('app_tab_url', appTab.url())
        frame = null
        await sleep(2500)
      }
      const scope = frame || host // locator 의 뿌리 (iframe 이면 frameLocator)
      const frameText = async () => {
        if (frame) return frame.locator('body').innerText({ timeout: 3000 }).catch(() => '')
        return host.locator('body').innerText({ timeout: 3000 }).catch(() => '')
      }
      await rec.until('앱이 그려졌다', async () => (await frameText()).trim().length > 10, 30000)
      rec.fact('app_first_text', (await frameText()).slice(0, 1500))
      await sleep(1500)
      const input = scope.locator('input[type=file]').first()
      if (!(await input.count())) await rec.fail(host, '앱에 파일 입력이 없다')
      // 올리는 자리를 가리킨다: 보이는 label·버튼·끌어 놓는 곳
      let target = null
      for (const sel of ['label:has(input[type=file])', '[class*=drop]', '[class*=upload]', 'button:has-text("올리")', 'button:has-text("선택")', 'button:has-text("업로드")', 'label']) {
        const l = scope.locator(sel).first()
        if ((await l.count()) && (await l.isVisible().catch(() => false))) { target = l; break }
      }
      if (target) { await rec.point(host, target, 650); await host.evaluate(() => { const c = document.getElementById('__demo_cursor'); if (c) { const m = /translate\(([\d.]+)px,\s*([\d.]+)px/.exec(c.style.transform); if (m && window.__demoClick) window.__demoClick(+m[1] + 3, +m[2] + 2) } }).catch(() => {}) }
      await sleep(500)
      const runs0 = (await runsNow()).list.length
      const u0 = Date.now()
      await input.setInputFiles(PERMIT)
      // 스캔본 미리보기
      const previewImg = scope.locator('img[src^="blob:"], img[src^="data:"], embed, object, canvas').first()
      const hasPreview = await rec.until('스캔본 미리보기', () => previewImg.isVisible(), 15000).catch(() => false)
      rec.fact('scan_preview_shown', !!hasPreview)
      await sleep(2500)
      // 앱이 버튼을 눌러야 부르는 모양이면 누른다 (「법규 매핑 실행」)
      let goBtn = scope.locator('button', { hasText: /매핑 실행/ }).first()
      if (!(await goBtn.count())) goBtn = scope.locator('button', { hasText: /실행|매핑|분석/ }).first()
      if ((await goBtn.count()) && (await goBtn.isEnabled().catch(() => false))) {
        rec.fact('clicked_button', await goBtn.innerText().catch(() => ''))
        await rec.click(host, goBtn)
      } else rec.fact('clicked_button', null)
      await sleep(1500)
      rec.lapse()
      // 끝: 이력에 새 줄이 생기고 화면 글이 멈춘다
      let done = false, prev = '', same = 0
      while (Date.now() - u0 < 6 * 60000) {
        const { list } = await runsNow()
        const txt = await frameText()
        if (list.length > runs0) {
          if (txt === prev) same++; else same = 0
          if (same >= 3) { done = true; break }
        }
        prev = txt
        await sleep(1500)
      }
      const agentSec = Math.round((Date.now() - u0) / 1000)
      rec.fact('agent_sec_wall', agentSec)
      if (!done) await rec.fail(host, 'Agent 실행이 6분 안에 끝나지 않았다(이력에 줄이 없다)')
      const { list: runList, raw: runRaw } = await runsNow()
      rec.fact('agent_runs', runRaw)
      const row = [...runList].sort((a, b) => String(b.at).localeCompare(String(a.at)))[0] || null
      rec.fact('agent_run_row', row)
      // 결과의 처음으로
      const scrollRoot = async () => (frame ? frame.locator('body') : host.locator('body'))
      await (await scrollRoot()).evaluate(() => { window.scrollTo(0, 0); document.querySelectorAll('*').forEach((e) => { if (e.scrollHeight > e.clientHeight + 4 && /(auto|scroll)/.test(getComputedStyle(e).overflowY)) e.scrollTop = 0 }) }).catch(() => {})
      await sleep(600)
      rec.real()
      await sleep(1500)
      const resultText = await frameText()
      rec.fact('app_result_text', resultText.slice(0, 6000))
      // 읽은 값을 가리킨다
      const readBox = scope.getByText(/옥외저장소/).first()
      if (await readBox.count()) { await rec.point(host, readBox, 600); await sleep(2500) }
      // 법령 묶음을 천천히 내려 본다 (≈10초): 스크롤되는 상자를 찾아 끝까지
      const scrolled = await (await scrollRoot()).evaluate(async () => {
        const cands = [document.scrollingElement, ...document.querySelectorAll('*')].filter((e) => e && e.scrollHeight > e.clientHeight + 40 &&
          (e === document.scrollingElement || /(auto|scroll)/.test(getComputedStyle(e).overflowY)))
        const pick = cands.filter((e) => /제\s*\d+\s*조/.test(e.innerText || '')).sort((a, b) => (b.scrollHeight - b.clientHeight) - (a.scrollHeight - a.clientHeight))[0]
        if (!pick) return { px: 0 }
        const dist = pick.scrollHeight - pick.clientHeight
        const ms = Math.max(7000, Math.min(11000, dist * 8))
        const from = pick.scrollTop, t0 = performance.now()
        await new Promise((res) => { const step = (now) => { const k = Math.min(1, (now - t0) / ms); pick.scrollTop = from + (dist - from) * (k < 0.5 ? 2 * k * k : 1 - Math.pow(-2 * k + 2, 2) / 2); if (k < 1) requestAnimationFrame(step); else res() }; requestAnimationFrame(step) })
        return { px: dist, ms, tag: pick.tagName, cls: String(pick.className).slice(0, 60) }
      }).catch((e) => ({ error: String(e) }))
      rec.fact('result_scroll', scrolled)
      if (!scrolled.px) await sleep(8000)
      await sleep(2500)
      await rec.shot(host, 'S14-end')
      rec.fact('S14_toasts', await toasts(host))

      // 검증
      const fails = []
      if (!hasPreview) fails.push('스캔본 미리보기가 없다')
      if (!/옥외저장소/.test(resultText)) fails.push('읽은 값: 옥외저장소 없음')
      if (!/197\s*배|274,?000/.test(resultText)) fails.push('읽은 값: 197배·274,000 없음')
      if (!/1111-2222-3333/.test(resultText)) fails.push('읽은 값: 허가 번호 없음')
      const levels = ['시행령', '시행규칙'].filter((x) => resultText.includes(x))
      if (!/위험물안전관리법/.test(resultText) || !levels.length) fails.push(`법령 묶음이 둘 미만: ${levels.join(',')}`)
      if ((resultText.match(/제\s*\d+\s*조/g) || []).length < 3) fails.push('조문 번호가 거의 없다')
      if (/오류|실패|timeout|시간이 초과/.test(resultText)) fails.push('앱에 오류 문구')
      rec.fact('S14_verify', { ok: !fails.length, fails })
      if (fails.length) await rec.fail(host, fails.join(' / '))
    }

    // ─────────────────── S15 Platform 으로 발행 ───────────────────
    if (want('S15')) {
      if (!board) await openBoard(false)
      await rec.hideCursor(board, false)
      rec.scene('S15', 'Platform 으로 발행')
      await sleep(600)
      if (appTab) {
        // 「온톨로지 앱」 탭으로 돌아간다(왼쪽 레일의 프로젝트 버튼은 Studio 화면에 있다)
        const t = shellTab('대시보드')
        if (await t.count()) await rec.click(shell, t)
        else await board.bringToFront()
        page = board
        await sleep(1000)
      }
      const sb = JSON.parse(execFileSync('supabase', ['status', '-o', 'json'], { cwd: path.join(process.env.HOME, 'process-gpt-vue3'), encoding: 'utf8' }))
      await rec.click(board, board.locator('.lite-proj-btn'))
      await sleep(700)
      await rec.click(board, board.getByTestId('platform-publish-open'))
      await board.getByTestId('platform-publish').waitFor({ timeout: 15000 })
      await rec.until('발행 상태', async () => (await board.locator('.pp-body').count()) > 0 || (await board.locator('.pp-err').count()) > 0, 30000)
      await sleep(1200)
      if (!(await board.getByTestId('pp-url').count())) {
        // 이미 저장된 곳이 있다 — 바꾸기로 연다
        if (await board.getByTestId('pp-edit').count()) await rec.click(board, board.getByTestId('pp-edit'))
        await sleep(600)
      }
      const url = board.getByTestId('pp-url')
      if (!(await url.inputValue())) await rec.type(board, url, sb.API_URL, { delay: 40 })
      else rec.fact('pp_url_prefilled', await url.inputValue())
      if (await board.getByTestId('pp-token-replace').count()) { await rec.click(board, board.getByTestId('pp-token-replace')); await sleep(400) }
      if (await board.getByTestId('pp-token').count()) await rec.type(board, board.getByTestId('pp-token'), sb.SECRET_KEY, { delay: 0 })
      else rec.fact('pp_token', '저장된 토큰을 그대로 썼다')
      if (await board.getByTestId('pp-token').count() && (await board.getByTestId('pp-token').getAttribute('type')) !== 'password') await rec.fail(board, '토큰 칸이 가려지지 않았다')
      await rec.type(board, board.getByTestId('pp-key'), PUBLISH_KEY, { delay: 70 })
      await sleep(700)
      await rec.click(board, board.getByTestId('pp-save'))
      if (FULL) { await rec.click(board, board.getByTestId('pp-full'), { pause: 600 }); rec.fact('pp_full', true) }
      await sleep(1800)
      const dlg = board.getByTestId('platform-publish')
      rec.fact('pp_before', (await dlg.innerText()).slice(0, 1500))
      await rec.click(board, board.getByTestId('pp-publish'))
      const p0 = Date.now()
      await sleep(800)
      rec.lapse()
      await rec.until('발행 끝', async () => (await board.getByTestId('pp-result').count()) > 0 || (await board.getByTestId('pp-error').count()) > 0, 10 * 60000, 1000)
      rec.fact('publish_sec', Math.round((Date.now() - p0) / 1000))
      await sleep(500)
      rec.real()
      const res = board.getByTestId('pp-result')
      if (await res.count()) { await res.scrollIntoViewIfNeeded().catch(() => {}); await rec.point(board, res, 500) }
      await sleep(3200)
      rec.fact('publish_result', await res.innerText().catch(() => ''))
      rec.fact('publish_error', await board.getByTestId('pp-error').innerText().catch(() => ''))
      await rec.shot(board, 'S15-end')
      await rec.end(); ended = true
      rec.fact('S15_toasts', await toasts(board))
      // Storage 확인 — 촬영용 Platform 의 올라온 목록
      try {
        const env = Object.fromEntries(fs.readFileSync(path.join(process.env.HOME, '.local/share/ontological-demo/hazmat-law/platform/platform.env'), 'utf8')
          .split('\n').filter((l) => /^[A-Z_]+=/.test(l)).map((l) => [l.slice(0, l.indexOf('=')), l.slice(l.indexOf('=') + 1)]))
        const tr = await fetch('http://127.0.0.1:54321/auth/v1/token?grant_type=password', { method: 'POST',
          headers: { apikey: env.SUPABASE_PUBLISHABLE_KEY, 'content-type': 'application/json' },
          body: JSON.stringify({ email: 'manual-shots@uengine.org', password: 'manual-shots-pw' }) })
        const tok = (await tr.json()).access_token
        const pr = await fetch(`${PLATFORM}/api/admin/packages`, { headers: { cookie: `access_token=${tok}` } })
        const body = await pr.json().catch(() => null)
        const items = (body && (body.packages || body.items || (Array.isArray(body) ? body : []))) || []
        const mine = items.filter((x) => JSON.stringify(x).includes(PUBLISH_KEY))
        rec.fact('platform_packages', { status: pr.status, hazmat: mine, total: items.length })
      } catch (e) { rec.fact('platform_packages', { error: String(e) }) }
      const resultTxt = rec.facts.publish_result || ''
      if (!/올렸습니다/.test(resultTxt) || !/s\d+/.test(resultTxt)) await rec.fail(board, `발행 결과가 없다: ${rec.facts.publish_error || resultTxt}`)
    }
    if (!ended) await rec.end()
    rec.fact('wall_sec', Math.round((Date.now() - t0) / 1000))
    rec.fact('pre', pre)
    log('done')
  } catch (e) {
    console.error(e)
    if (page) await rec.fail(page, String(e.message || e)).catch(() => {})
    process.exitCode = 1
  } finally {
    const done = await Promise.race([rec.close().then(() => true), sleep(90000).then(() => false)])
    if (!done) log('app.close() 가 90초 안에 끝나지 않았다 — 종료')
    process.exit(process.exitCode || 0)
  }
})()
