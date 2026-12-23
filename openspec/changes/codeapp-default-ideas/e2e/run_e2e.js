#!/usr/bin/env node
'use strict'
// 앱 빌더 — 기본은 코드 앱 · 추천 앱(온톨로지 모델 · 골든 퀘스천 · 골든 커맨드) 화면 시험.
// 창 없는 워커(src/server/worker.js)로 띄운 Studio 에 헤드리스 Chromium 으로 붙어, 사람이 하는 순서로 밟고 그림을 남긴다.
//
//   node run_e2e.js <웹 주소> <그림 폴더> [--make] [--lang en]
//     --make   첫 추천으로 코드 앱을 실제로 만든다(에이전트가 앱 코드를 씀 — 몇 분). 끝나면 미리보기를 찍는다
//
// 같은 데이터 폴더로 다시 돌리면 추천은 저장된 것이 바로 보인다(에이전트를 다시 부르지 않는다) — 그것도 확인한다.
const fs = require('fs')
const os = require('os')
const path = require('path')

const [base, outArg] = process.argv.slice(2)
const args = process.argv.slice(4)
const make = args.includes('--make')
const en = args.includes('--lang') && args[args.indexOf('--lang') + 1] === 'en'
if (!base || !outArg) { console.error('usage: node run_e2e.js <web url> <out dir> [--make] [--lang en]'); process.exit(2) }
const out = path.resolve(outArg)
fs.mkdirSync(out, { recursive: true })
const { chromium } = require(require.resolve('playwright-core', { paths: [process.cwd(), path.resolve(__dirname, '../../../..')] }))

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

const result = { base, steps: [], ok: true }
const step = (name, ok, detail = '') => {
  result.steps.push({ name, ok, detail })
  if (!ok) result.ok = false
  console.log(`${ok ? '✓' : '✗'} ${name}${detail ? ` — ${detail}` : ''}`)
}

;(async () => {
  const browser = await chromium.launch({ executablePath: chromiumPath(), headless: true })
  try {
    const page = await browser.newPage({ viewport: { width: 1280, height: 860 }, deviceScaleFactor: 1.5 })
    const snap = async (name, el) => {
      const file = path.join(out, `${name}.png`)
      await (el || page).screenshot({ path: file })
      return file
    }
    const T = (ko, enText) => (en ? enText : ko)
    await page.goto(`${base}/?view=board`, { waitUntil: 'networkidle' })
    const maker = page.locator('[data-testid="app-maker"]')
    await maker.waitFor({ timeout: 30000 })
    await maker.scrollIntoViewIfNeeded()

    // 1. 기본은 코드 앱 — 열자마자 「코드 앱」이 골라져 있고 순서도 앞
    const codeOn = await page.locator('[data-testid="app-mode-code"]').evaluate((b) => b.classList.contains('on'))
    const order = await page.locator('[data-testid="app-mode"] button').allTextContents()
    step('기본은 코드 앱', codeOn && order[0].trim() === T('코드 앱', 'Code app'), `순서: ${order.map((s) => s.trim()).join(' | ')}`)

    // 2. 추천 — 처음이면 에이전트가 고르는 중(모델 · 골든 퀘스천 · 골든 커맨드 수가 보인다), 저장돼 있으면 바로 카드
    const ideas = page.locator('[data-testid="app-ideas"]')
    await ideas.waitFor({ timeout: 20000 })
    const firstStatus = await ideas.getAttribute('data-status')
    const t0 = Date.now()
    if (firstStatus === 'running') {
      await page.waitForTimeout(1500)
      await snap('01-ideas-running', maker)
    }
    await page.locator('[data-testid="idea-1"]').waitFor({ timeout: 6 * 60000 })
    const waited = Math.round((Date.now() - t0) / 1000)
    step('추천 앱 카드', true, firstStatus === 'running' ? `에이전트가 고름 ${waited}초` : `저장된 추천(${firstStatus}) — 기다림 ${waited}초`)
    result.first_status = firstStatus
    const basis = await ideas.locator('.ai-basis').textContent().catch(() => '')
    step('추천 기준이 보인다', /골든 퀘스천 \d+ · 골든 커맨드 \d+|Golden Questions/.test(basis || ''), (basis || '').trim())

    // 3. 첫 추천이 기본 — 골라져 있고, 이름과 요청(@클래스 칩)이 채워져 있다
    const firstOn = await page.locator('[data-testid="idea-1"]').evaluate((b) => b.classList.contains('on'))
    const name1 = await page.locator('[data-testid="app-name"]').inputValue()
    const card1 = (await page.locator('[data-testid="idea-1"] .ai-name').textContent()).trim()
    const chips1 = await page.locator('[data-testid="app-prompt"] .chip').allTextContents().catch(() => [])
    const prompt1 = await page.locator('[data-testid="app-prompt"]').innerText().catch(() => '')
    step('첫 추천이 기본으로 채워짐', firstOn && name1 === card1 && chips1.length > 0 && prompt1.length > 20,
      `이름 「${name1}」 · 칩 ${chips1.join(' ')}`)
    const detail = await page.locator('[data-testid="idea-detail"]').innerText().catch(() => '')
    step('고른 추천의 골든 퀘스천 · 골든 커맨드', /골든 퀘스천|Golden Questions/.test(detail) && /골든 커맨드|Golden Commands/.test(detail), detail.replace(/\s+/g, ' ').slice(0, 160))
    const go = (await page.locator('[data-testid="app-make"]').textContent()).trim()
    step('만들기 단추는 코드로', go === T('코드로 앱 만들기 →', 'Create app as code →'), go)
    await snap('02-first-idea-default', maker)
    result.ideas = await page.locator('[data-testid^="idea-"] .ai-name').allTextContents()

    // 4. 다른 추천을 고르면 이름 · 요청이 그것으로 바뀐다
    if (await page.locator('[data-testid="idea-2"]').count()) {
      await page.locator('[data-testid="idea-2"]').click()
      await page.waitForTimeout(300)
      const name2 = await page.locator('[data-testid="app-name"]').inputValue()
      const card2 = (await page.locator('[data-testid="idea-2"] .ai-name').textContent()).trim()
      const prompt2 = await page.locator('[data-testid="app-prompt"]').innerText().catch(() => '')
      step('다른 추천을 고르면 바뀐다', name2 === card2 && prompt2 !== prompt1, `「${name2}」`)
      await snap('03-second-idea', maker)
    }

    // 5. 「직접 쓰기」 — 채운 것만 비운다
    await page.locator('[data-testid="idea-own"]').click()
    await page.waitForTimeout(200)
    const emptyName = await page.locator('[data-testid="app-name"]').inputValue()
    const emptyPrompt = (await page.locator('[data-testid="app-prompt"]').innerText().catch(() => '')).trim()
    step('직접 쓰기는 비운다', !emptyName && !emptyPrompt)

    // 6. 대시보드로 바꾸면 추천은 숨고 예전 그대로
    await page.locator('[data-testid="app-mode-board"]').click()
    await page.waitForTimeout(200)
    const hidden = (await page.locator('[data-testid="app-ideas"]').count()) === 0
    step('대시보드 모드는 예전 그대로', hidden, '추천 숨김')
    await page.locator('[data-testid="app-mode-code"]').click()
    await page.locator('[data-testid="idea-1"]').waitFor({ timeout: 20000 })
    await page.locator('[data-testid="idea-1"]').click()
    await page.waitForTimeout(300)

    // 7. 그대로 만들기 — 코드 앱 화면으로 가고, 에이전트가 앱을 쓴다
    if (make) {
      await page.locator('[data-testid="app-make"]').click()
      await page.waitForURL(/codeapp|view=board/, { timeout: 30000 }).catch(() => {})
      const t1 = Date.now()
      await page.waitForTimeout(4000)
      await snap('04-agent-writing')
      // 끝날 때까지 — 화면 대신 앱 API 로 확인
      let app = null
      const list = async () => (await (await page.request.get(`${base}/codeapps/api/apps`, { headers: { origin: base } })).json()).apps || []
      const id = (await list())[0]?.id
      for (let i = 0; i < 180 && id; i++) {
        app = await (await page.request.get(`${base}/codeapps/api/apps/${id}`, { headers: { origin: base } })).json()
        if (!app.running && app.turns && app.turns.length) break
        await page.waitForTimeout(5000)
      }
      const secs = Math.round((Date.now() - t1) / 1000)
      const ok = app && app.turns && app.turns.at(-1) && app.turns.at(-1).ok
      step('추천 그대로 코드 앱이 만들어짐', !!ok && !!app.idea && app.files.some((f) => f.path === 'app.js'),
        `${app && app.name} · ${secs}초 · 파일 ${app && app.files.map((f) => f.path).join(', ')}`)
      result.app = app && { id: app.id, name: app.name, idea: app.idea, files: app.files, report: app.turns.at(-1)?.report?.slice(0, 1200), seconds: secs }
      await page.waitForTimeout(3000)
      await snap('05-app-made')
      if (app && app.id) {
        const p2 = await browser.newPage({ viewport: { width: 1280, height: 860 }, deviceScaleFactor: 1.5 })
        await p2.goto(`${base}/apps/${app.id}/`, { waitUntil: 'networkidle' }).catch(() => {})
        await p2.waitForTimeout(4000)
        await p2.screenshot({ path: path.join(out, '06-app-preview.png') })
        await p2.close()
      }
    }
  } catch (e) {
    step('실행', false, e.message)
  } finally {
    await browser.close()
    fs.writeFileSync(path.join(out, 'result.json'), JSON.stringify(result, null, 2))
    process.exitCode = result.ok ? 0 : 1
  }
})()
