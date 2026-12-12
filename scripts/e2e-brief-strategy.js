// Screen check of the build brief's 「권장 전략」 card (patches/studio-frontend/0024 + studio-backend/0018):
// pick several datasources with one click each, go to step 3, type an intent, and check that the
// recommendation saw every one of them — not "no datasource", not only the first.
//
//   node scripts/e2e-brief-strategy.js <Studio origin> <out dir> [--ds a,b,c] [--docs <file>...] [--before] [--en]
//
// <Studio origin>: a running Studio's local origin (http://127.0.0.1:<web port> — ports.json `web`). Headless
// Chromium (no window): CHROMIUM_PATH, else the newest headless shell in the Playwright cache. Data sources
// must already be registered (데이터소스 tab); --ds defaults to every one but the sample erp/wms/crm.
// --before: only records what the screen shows (no assertions) — for a build without the fix.
// --en: the Studio runs in English mode (ONTOLOGICAL_STUDIO_LANG=en) — the card is checked in English.
// Writes <out>/<n>-*.png and <out>/result.json; exits 1 when a check fails.
'use strict'
const fs = require('fs')
const os = require('os')
const path = require('path')
const { chromium } = require('playwright-core')

function chromiumPath() {
  if (process.env.CHROMIUM_PATH) return process.env.CHROMIUM_PATH
  const cache = path.join(os.homedir(), process.platform === 'darwin' ? 'Library/Caches/ms-playwright' : '.cache/ms-playwright')
  const dirs = fs.existsSync(cache) ? fs.readdirSync(cache).filter((d) => d.startsWith('chromium_headless_shell-')).sort((a, b) => Number(b.split('-')[1]) - Number(a.split('-')[1])) : []
  for (const d of dirs) {
    for (const sub of fs.readdirSync(path.join(cache, d))) {
      const exe = path.join(cache, d, sub, process.platform === 'win32' ? 'chrome-headless-shell.exe' : 'chrome-headless-shell')
      if (fs.existsSync(exe)) return exe
    }
  }
  return undefined // playwright-core's own lookup
}

const args = process.argv.slice(2)
const flag = (f) => { const i = args.indexOf(f); return i >= 0 ? args[i + 1] : null }
const [base, out] = args
const before = args.includes('--before')
const en = args.includes('--en')
const NEXT = /다음|Next/
const docs = (() => { const i = args.indexOf('--docs'); if (i < 0) return []; const l = []; for (let j = i + 1; j < args.length && !args[j].startsWith('--'); j++) l.push(args[j]); return l })()
if (!base || !out) { console.error('usage: node scripts/e2e-brief-strategy.js <Studio origin> <out dir> [--ds a,b] [--docs f…] [--before] [--en]'); process.exit(2) }

;(async () => {
  fs.mkdirSync(out, { recursive: true })
  const all = (await (await fetch(`${base}/api/datasources?refresh=true`)).json()).datasources.map((d) => d.name)
  const names = flag('--ds') ? flag('--ds').split(',') : all.filter((n) => !['erp', 'wms', 'crm'].includes(n))
  const browser = await chromium.launch({ executablePath: chromiumPath(), headless: true })
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } })
  const asked = []
  page.on('response', async (r) => {
    if (!r.url().includes('/api/build-strategy/recommend')) return
    const u = new URL(r.url())
    let body = null; try { body = await r.json() } catch {}
    asked.push({ datasource: u.searchParams.getAll('datasource'), schema: u.searchParams.getAll('schema'), recommended: body && body.recommended, reason: body && body.reason })
  })
  const checks = {}
  const check = (name, ok, detail) => { checks[name] = { ok: !!ok, detail }; console.log(`${ok ? 'ok  ' : 'FAIL'} ${name}${detail !== undefined ? ` — ${JSON.stringify(detail)}` : ''}`) }
  try {
    await page.goto(`${base}/?view=build`, { waitUntil: 'networkidle' })
    await page.locator('.datasource-chip').first().waitFor({ timeout: 30000 })
    if (docs.length) {
      await page.locator('input[type=file]').first().setInputFiles(docs)
      await page.locator('.build-upload-chip').first().waitFor({ timeout: 60000 })
    }
    // one click per datasource — the schema chip under it is not touched
    for (const n of names) {
      await page.locator('.datasource-chip', { hasText: new RegExp(`^\\s*${n}\\b`) }).first().click()
      await page.waitForTimeout(150)
    }
    await page.waitForTimeout(1500)
    const picked = await page.locator('.datasource-schema-chip.selected').count()
    const shortcut = await page.locator('.brief-shortcut select option').count()
    await page.locator('.datasource-picker').first().scrollIntoViewIfNeeded()
    await page.screenshot({ path: path.join(out, '1-sources.png') })
    if (await page.locator('.brief-shortcut').count()) {
      await page.locator('.brief-shortcut').scrollIntoViewIfNeeded()
      await page.screenshot({ path: path.join(out, '2-catalog-shortcut.png') })
    }
    // 대상 (새 스키마) → 의도
    await page.getByRole('button', { name: NEXT }).click()
    const schemaName = page.locator('input[placeholder*="스키마"], input[placeholder*="이름"], input[placeholder*="schema" i], input[placeholder*="name" i]').first()
    if (await schemaName.count() && await schemaName.isVisible()) await schemaName.fill(en ? 'Unit quota' : '정원 관리')
    await page.getByRole('button', { name: NEXT }).click()
    await page.locator('textarea').first().fill('부대별 정원 · 현원 · 부대계획을 하나의 온톨로지로 묶어 정원 충족률과 계획 영향을 묻는다')
    await page.waitForTimeout(2500)
    const card = page.locator('.brief-strategy')
    const text = (await card.count()) ? await card.innerText() : ''
    if (await card.count()) await card.scrollIntoViewIfNeeded()
    await page.screenshot({ path: path.join(out, '3-strategy.png') })
    if (await card.count()) await card.screenshot({ path: path.join(out, '4-strategy-card.png') })
    const last = asked[asked.length - 1] || null
    const result = { base, names, docs: docs.map((d) => path.basename(d)), pickedSchemaChips: picked, catalogShortcutTargets: shortcut, card: text, lastRequest: last, requests: asked.length }
    if (!before) {
      check('데이터소스마다 하나뿐인 스키마가 함께 골라짐', picked === names.length, { picked, datasources: names.length })
      check('「테이블 구조로 바로 생성」 대상에 고른 스키마가 모두', shortcut === names.length, shortcut)
      check('권장 전략 카드가 보임', !!text, text.slice(0, 80))
      check('「바인딩할 데이터소스가 없습니다」가 아님', text && !text.includes('바인딩할 데이터소스가 없습니다') && !text.includes('No data source to bind'))
      check(`카드가 데이터소스 ${names.length}개를 봤다고 말함`, text.includes(en ? `Data sources considered: ${names.length}` : `대상 데이터소스 ${names.length}개`))
      if (en) check('영어 모드 — 카드에 남은 한글 없음', !/[가-힣]/.test(text), text)
      check('마지막 권장 요청에 고른 데이터소스가 모두', last && names.every((n) => last.datasource.includes(n)), last && last.datasource)
      check(docs.length ? '문서 + 데이터소스 → 역바인딩 권장' : '데이터소스만 → 테이블 구조 매핑 권장',
        last && last.recommended === (docs.length ? 'doc_reverse_bind' : 'catalog_schema'), last && last.recommended)
    }
    result.checks = checks
    fs.writeFileSync(path.join(out, 'result.json'), JSON.stringify(result, null, 2))
  } finally {
    await browser.close()
  }
  process.exit(Object.values(checks).every((c) => c.ok) ? 0 : 1)
})().catch((e) => { console.error(e); process.exit(1) })
