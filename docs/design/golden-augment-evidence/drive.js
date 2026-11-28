// Evidence run for patches 0022 (golden questions kept on a new ontology) and 0023 (golden-question suggestions).
//
//   node docs/design/golden-augment-evidence/drive.js <out-dir> [--ui] [--ui-en] [--build]
//
// Starts this worktree's app (dev start of runtime/) on a fresh user-data folder ($EVIDENCE_USERDATA, else <out-dir>/userdata), on ports
// 29432… (never the defaults, never :27532), loads the public Northwind dump as data source `northwind` the way the
// Data Source tab does, then
//   --ui     drives the 온톨로지 구축 screen: brief with the Northwind intent + its 2 golden questions → the
//            「질문 제안 받기」 affordance → ticks two suggestions → 「선택한 질문 더하기」 → screenshots; then clicks
//            「이 브리프로 구축 시작」 with /api/stream intercepted (aborted) to record the build_context the screen sends.
//   --ui-en  the same screen in English mode up to the affordance (no agent call is waited for), one screenshot.
//   --build  the API path the screen uses: POST /api/build-brief/suggestions → accept the generalised forms and the first
//            neighbour → POST /api/sessions → GET /api/stream (build_context with golden_question_meta) → publish if the
//            agent did not → GET /api/schemas and the published model (Bolt, read only).
// The app is stopped at the end; processes holding the data folder are killed and the run's keychain entry deleted.
// Reuses the experiment harness's launcher / fixture loader / SSE client (harness/lib) — not its evaluation material.
'use strict'
const path = require('path')
const fs = require('fs')

const PORTS = { PG: 29432, BOLT: 29687, PORTAL: 29474, BACKEND: 29800, MCP: 29810, WEB: 29900, KINETIC: 29830, ERP: 29841, WMS: 29842, CRM: 29843 }
for (const [k, v] of Object.entries(PORTS)) process.env[`ONTOLOGY_LITE_${k}_PORT`] = String(v)

const H = '/Users/uengine/worktrees/os-golden-eval/harness/lib'
const envlib = require(path.join(H, 'env.js'))
const applib = require(path.join(H, 'app.js'))
const datalib = require(path.join(H, 'data.js'))
const studio = require(path.join(H, 'studio.js'))
const onto = require(path.join(H, 'ontology.js'))
const { log, sleep, writeJson } = envlib

const OUT = path.resolve(process.argv[2] || '')
const args = new Set(process.argv.slice(3))
if (!process.argv[2]) throw new Error('usage: drive.js <out-dir> [--ui] [--ui-en] [--build]')
const BRIEF = JSON.parse(fs.readFileSync('/Users/uengine/worktrees/os-golden-eval/public/northwind/brief.json', 'utf8'))
const DS = [{ name: 'northwind', schemas: ['public'] }]
const KC = `Ontological Studio Augment Evidence ${path.basename(OUT)}`
const pickerSeen = []

async function until(what, fn, ms = 120000, every = 300) {
  const t0 = Date.now()
  for (;;) {
    const v = await fn().catch(() => null)
    if (v) return v
    if (Date.now() - t0 > ms) throw new Error(`timed out: ${what}`)
    await sleep(every)
  }
}

async function openBuildTab(inst, lang) {
  const { app } = inst
  await app.evaluate(({ BrowserWindow }) => { for (const w of BrowserWindow.getAllWindows()) { w.restore(); w.setContentSize(1280, 800) } })
  const shell = await app.firstWindow()
  const before = new Set(app.windows())
  await shell.evaluate(() => window.liteShell.tabs.activate('home'))
  await sleep(800)
  const card = lang === 'en' ? 'Build Ontology' : '온톨로지 구축'
  await shell.locator('.card').filter({ has: shell.locator('.card-title', { hasText: card }) }).first().click()
  const page = await until('build tab', async () => app.windows().find((x) => !before.has(x) && x.url().includes('view=build')))
  await page.waitForLoadState('networkidle').catch(() => {})
  await page.setViewportSize({ width: 1280, height: 800 }).catch(() => {})
  return { shell, page }
}

/** Step 1 (northwind · public) → step 2 (new schema name) → step 3 (intent + the brief's golden questions). */
async function fillBrief(page, { schemaName, lang }) {
  const T = lang === 'en' ? { next: 'Next →', add: 'Add question', remove: 'Delete' } : { next: '다음 →', add: '질문 추가', remove: '삭제' }
  await until('northwind in the picker', async () => (await page.locator('.datasource-chip', { hasText: 'northwind' }).count()) > 0, 120000)
  await page.locator('.datasource-chip', { hasText: 'northwind' }).first().click()
  // the schema chips come from GET /api/datasources/northwind/schemas; a single-schema source may list none
  const row = page.locator('.datasource-schema-row').first()
  await until('schema row', async () => (await row.count()) > 0, 30000).catch(() => null)
  await sleep(3000)
  const chips = page.locator('.datasource-schema-chip')
  const shown = await chips.allInnerTexts().catch(() => [])
  const pick = shown.findIndex((x) => x.trim() === 'public')
  if (shown.length) await chips.nth(pick >= 0 ? pick : 0).click()
  pickerSeen.push({ schema_chips: shown.map((x) => x.trim()), row_text: (await row.innerText().catch(() => '')).trim() })
  await page.locator('.btn-step-next').click()
  const nameInput = page.locator('.brief-step-body input[type="text"], .brief-step-body input:not([type])').first()
  await nameInput.fill(schemaName)
  await page.locator('.btn-step-next').click()
  await page.locator('.build-brief-field textarea').first().fill(BRIEF.intent)
  await setQuestions(page, BRIEF.golden_questions, T)
  return T
}

async function setQuestions(page, questions, T) {
  const items = page.locator('.golden-question-list').first().locator('.golden-question-item')
  while ((await items.count()) > 1) await items.last().locator('.btn-inline-remove').click()
  await items.first().locator('input').fill(questions[0])
  for (const q of questions.slice(1)) {
    await page.locator('.build-brief-field-actions .btn-inline-add', { hasText: T.add }).first().click()
    await items.last().locator('input').fill(q)
  }
}

async function draftSettled(page) {
  // the brief draft starts by itself when a source is picked; wait for it so it cannot refill the questions mid-capture
  await until('brief draft settled', async () => {
    const s = await page.locator('[data-brief-status]').getAttribute('data-brief-status')
    return s && s !== 'loading'
  }, 600000, 1000)
}

async function shot(page, locator, file) {
  await locator.scrollIntoViewIfNeeded().catch(() => {})
  await sleep(400)
  await page.screenshot({ path: path.join(OUT, file) })
  log(`screenshot ${file}`)
}

async function uiPart(inst) {
  const { page } = await openBuildTab(inst, 'ko')
  const T = await fillBrief(page, { schemaName: '노스윈드 화면 확인' })
  await draftSettled(page)
  await setQuestions(page, BRIEF.golden_questions, T) // the draft keeps typed text; this only guards the other order
  const box = page.locator('[data-testid="brief-suggest"]')
  await until('affordance', async () => (await box.count()) > 0 && (await box.getAttribute('data-state')) === 'idle', 30000)
  const ui = { affordance_text: (await box.innerText()).trim() }
  await shot(page, box, '01-affordance.png')

  const t0 = Date.now()
  await page.locator('[data-testid="brief-suggest-open"]').click()
  await until('suggestions ready', async () => ['ready', 'error'].includes(await box.getAttribute('data-state')), 900000, 1000)
  ui.suggest_state = await box.getAttribute('data-state')
  ui.suggest_seconds = Math.round((Date.now() - t0) / 100) / 10
  ui.list_text = (await box.innerText()).trim()
  await shot(page, box, '02-suggestions.png')
  if (ui.suggest_state !== 'ready') { writeJson(path.join(OUT, 'ui.json'), ui); throw new Error('suggestions failed in the UI: ' + ui.list_text) }

  const items = box.locator('.brief-suggest-item')
  const n = await items.count()
  const kinds = []
  for (let i = 0; i < n; i++) kinds.push(await items.nth(i).locator('.brief-suggest-kind').getAttribute('data-kind'))
  const pick = [kinds.indexOf('generalised'), kinds.indexOf('neighbour')].filter((i) => i >= 0)
  ui.picked = []
  for (const i of pick) {
    await items.nth(i).locator('input[type="checkbox"]').check()
    ui.picked.push({ kind: kinds[i], question: (await items.nth(i).locator('.brief-suggest-q').innerText()).trim() })
  }
  await page.locator('[data-testid="brief-suggest-accept"]').click()
  await sleep(500)
  ui.questions_after = await page.locator('.golden-question-list').first().locator('.golden-question-item input').evaluateAll((els) => els.map((e) => e.value))
  ui.origin_lines = await page.locator('.golden-question-origin').allInnerTexts()
  await shot(page, page.locator('.golden-question-list').first(), '03-accepted.png')

  // what 「이 브리프로 구축 시작」 sends — the stream request is recorded and aborted, so no build runs from the screen
  let streamUrl = null
  await page.route('**/api/stream?**', (route) => { streamUrl = route.request().url(); route.abort() })
  await page.locator('.btn-build-start').click()
  await until('stream request', async () => streamUrl, 30000)
  const ctx = JSON.parse(new URL(streamUrl).searchParams.get('build_context'))
  ui.build_context_sent = ctx
  ui.picker = pickerSeen
  writeJson(path.join(OUT, 'ui.json'), ui)
  log(`ui: picked ${ui.picked.length}, questions now ${ui.questions_after.length}, meta ${JSON.stringify(ctx.golden_question_meta)}`)
  await page.close().catch(() => {})
}

async function uiEnPart(inst) {
  const { page } = await openBuildTab(inst, 'en')
  await fillBrief(page, { schemaName: 'Northwind EN check', lang: 'en' })
  const box = page.locator('[data-testid="brief-suggest"]')
  await until('affordance', async () => (await box.count()) > 0, 30000)
  await shot(page, box, '04-affordance-en.png')
  const i18n = await page.evaluate(() => ({ lang: window.osI18n && window.osI18n.lang, missing: (window.osI18n && window.osI18n.missing()) || [] }))
  const text = (await box.innerText()).trim()
  writeJson(path.join(OUT, 'ui-en.json'), { affordance_text: text, hangul_left_in_affordance: /[가-힣]/.test(text), i18n_missing_on_page: i18n.missing, lang: i18n.lang })
}

async function buildPart(inst) {
  const schemaName = '노스윈드 영업 (보강 확인)'
  // the schema chips the screen offers for the source (GET /api/datasources/{ds}/schemas) — pick as a person would
  const offered = ((await studio.api(inst, 'GET', '/api/datasources/northwind/schemas')).schemas || []).map((s) => s.name)
  const DS = [{ name: 'northwind', schemas: offered.includes('public') ? ['public'] : offered.slice(0, 1) }]
  const before = await studio.api(inst, 'GET', '/api/schemas')
  writeJson(path.join(OUT, 'schemas-before.json'), before)

  // 1. suggestions — the call the screen's 「질문 제안 받기」 makes
  const t0 = Date.now()
  const sug = await studio.api(inst, 'POST', '/api/build-brief/suggestions', {
    intent: BRIEF.intent, golden_questions: BRIEF.golden_questions, datasources: DS, documents: [], target_schema: schemaName,
  })
  writeJson(path.join(OUT, 'suggestions-response.json'), { seconds: Math.round((Date.now() - t0) / 100) / 10, response: sug })
  if (sug.error || !(sug.suggestions || []).length) throw new Error('suggestions failed: ' + JSON.stringify(sug))
  // 2. "the user ticks": every generalised form + the first neighbour; the rest are left unticked
  const firstNeighbour = sug.suggestions.find((s) => s.kind === 'neighbour')
  const accepted = sug.suggestions.filter((s) => s.kind === 'generalised' || s === firstNeighbour)
  const questions = [...BRIEF.golden_questions, ...accepted.map((s) => s.question)]
  const meta = [...BRIEF.golden_questions.map((q) => ({ question: q, origin: 'user' })),
    ...accepted.map((s) => ({ question: s.question, origin: 'suggestion', kind: s.kind }))]
  // 3. what the screen does on 「이 브리프로 구축 시작」 (useOntologyStudio.js send → ensureSessionOnServer, saveSchemaBrief
  //    (no schema yet — nothing to save), startStreamingRequest with createBuildContext())
  const session = await studio.createSession(inst, 'build', { schemaName })
  const buildContext = { intent: BRIEF.intent, golden_questions: questions, review_feedback: [], golden_question_meta: meta,
    datasources: DS, new_schema_name: schemaName }
  writeJson(path.join(OUT, 'build-request.json'), { schema_chips_offered: offered, session, prompt: studio.DEFAULT_BUILD_PROMPT, build_context: buildContext,
    accepted_ids: accepted.map((s) => s.id), declined_ids: sug.suggestions.filter((s) => !accepted.includes(s)).map((s) => s.id) })

  // watch the store while the agent builds: when does the schema appear, and does it already carry the brief?
  const watch = []
  let watching = true
  const watcher = (async () => {
    while (watching) {
      try {
        const s = (await studio.api(inst, 'GET', '/api/schemas')).schemas.find((x) => x.name === schemaName)
        const pub = (await onto.published(inst).catch(() => [])).find((m) => m.name === schemaName)
        watch.push({ t_s: Math.round((Date.now() - t0) / 1000), schema_exists: !!s, golden_questions: s ? s.golden_questions.length : null,
          classes: s ? s.classes.length : null, published: !!pub, published_golden_questions: pub ? pub.golden_questions.length : null })
      } catch (e) { watch.push({ t_s: Math.round((Date.now() - t0) / 1000), error: String(e.message || e) }) }
      await sleep(15000)
    }
  })()

  const turns = []
  const t1 = Date.now()
  let turn = await studio.turn(inst, { sessionId: session.id, mode: 'build', prompt: studio.DEFAULT_BUILD_PROMPT, buildContext,
    onAskUser: studio.askUserRule, eventLog: path.join(OUT, 'build-events.jsonl'), timeoutMs: 45 * 60000 })
  turns.push({ prompt: studio.DEFAULT_BUILD_PROMPT, ...studio.summarizeTurn(turn), build_report: (turn.done || {}).build_report || null })
  let pub = (await onto.published(inst)).find((m) => m.name === schemaName)
  if (!pub) {
    turn = await studio.turn(inst, { sessionId: session.id, mode: 'build', prompt: '발행해 줘', onAskUser: studio.askUserRule,
      eventLog: path.join(OUT, 'build-events.jsonl'), timeoutMs: 20 * 60000 })
    turns.push({ prompt: '발행해 줘', ...studio.summarizeTurn(turn) })
    pub = (await onto.published(inst)).find((m) => m.name === schemaName)
  }
  let restPublish = null
  if (!pub) {
    const s = (await studio.api(inst, 'GET', '/api/schemas')).schemas.find((x) => x.name === schemaName)
    if (s) restPublish = await studio.api(inst, 'POST', `/api/schema/${s.id}/publish`).catch((e) => ({ error: e.message }))
  }
  watching = false
  await watcher

  const after = await studio.api(inst, 'GET', '/api/schemas')
  writeJson(path.join(OUT, 'schemas-after.json'), after)
  const mine = after.schemas.find((x) => x.name === schemaName)
  const models = await onto.cypher(inst, 'MATCH (m:_OntologyModel) RETURN m.schema_id AS schema_id, m.name AS name, m.intent AS intent, '
    + 'm.golden_questions AS golden_questions, m.golden_question_meta AS golden_question_meta, m.golden_commands AS golden_commands, '
    + 'm.published_at AS published_at')
  writeJson(path.join(OUT, 'published-models.json'), models)
  const model = models.find((m) => m.name === schemaName)
  const parse = (v) => { try { return typeof v === 'string' ? JSON.parse(v) : v } catch { return v } }
  const summary = {
    schema_name: schemaName,
    build_seconds: Math.round((Date.now() - t1) / 1000),
    turns, rest_publish: restPublish, watch,
    store: mine ? { id: mine.id, intent: mine.intent, golden_questions: mine.golden_questions, golden_question_meta: mine.golden_question_meta,
      classes: mine.classes.map((c) => c.class_name) } : null,
    published_model: model ? { intent: model.intent, golden_questions: parse(model.golden_questions), golden_question_meta: parse(model.golden_question_meta) } : null,
  }
  summary.checks = {
    store_has_all_questions: !!mine && JSON.stringify(mine.golden_questions) === JSON.stringify(questions),
    store_origins: mine ? mine.golden_question_meta.map((m) => `${m.origin}${m.kind ? ':' + m.kind : ''}`) : null,
    published_has_all_questions: !!model && JSON.stringify(parse(model.golden_questions)) === JSON.stringify(questions),
    published_origins: model ? (parse(model.golden_question_meta) || []).map((m) => `${m.origin}${m.kind ? ':' + m.kind : ''}`) : null,
    declined_not_stored: !!mine && sug.suggestions.filter((s) => !accepted.includes(s)).every((s) => !mine.golden_questions.includes(s.question)),
    schema_had_questions_when_first_seen: (watch.find((w) => w.schema_exists) || {}).golden_questions > 0 || null,
  }
  writeJson(path.join(OUT, 'build-summary.json'), summary)
  log(`build: ${JSON.stringify(summary.checks)}`)
}

async function main() {
  fs.mkdirSync(OUT, { recursive: true })
  envlib.setLog(path.join(OUT, 'driver.log'))
  const lang = args.has('--ui-en') && !args.has('--ui') && !args.has('--build') ? 'en' : 'ko'
  // the data folder (PostgreSQL cluster, logs) stays out of the evidence folder
  const ud = process.env.EVIDENCE_USERDATA || path.join(OUT, 'userdata')
  let inst = null
  try {
    inst = await applib.launch(ud, { keychainName: KC, lang })
    writeJson(path.join(OUT, 'app.json'), { ports: inst.ports, boot_ms: inst.bootMs, sample_suppressed: inst.sampleSuppressed, lang })
    const fx = await datalib.loadFixture(inst, 'northwind')
    for (const d of fx.datasources) delete d.statement // the registration statement is not evidence and may carry the login
    writeJson(path.join(OUT, 'fixture.json'), fx)
    if (args.has('--ui')) await uiPart(inst)
    if (args.has('--ui-en')) await uiEnPart(inst)
    if (args.has('--build')) await buildPart(inst)
  } catch (e) {
    log(`FAILED: ${e.stack || e}`)
    process.exitCode = 1
  } finally {
    if (inst) {
      await onto.closeDriver(inst).catch(() => {})
      const left = await applib.stop(inst)
      writeJson(path.join(OUT, 'stopped.json'), left)
    }
  }
}

main()
