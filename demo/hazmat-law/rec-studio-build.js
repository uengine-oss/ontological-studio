// 촬영 묶음 studio-build — S04 법령 등록 → S06 골든 퀘스천 → S07 구축 에이전트(빨리 보기) → S08 구축 결과·발행
//   DEMO_USER_DATA=~/.local/share/ontological-demo/hazmat-law/studio bash run.sh rec-studio-build.js
// 한 구축 탭(view=build)에서 차례로 찍는다. 문서만 쓴다 — 데이터소스·시스템·골든 커맨드 없음.
//
// 감독 파일: 구축 턴이 사용자에게 묻거나(ask-user) 끝났는데 결과가 모자라면 capture/studio-build/DIRECTOR-REQ-<n>.json 을 쓰고
// DIRECTOR-RES-<n>.txt 를 기다린다(그동안은 cut). 내용: 'OK' = 그대로, 'FAIL' = 실패, 그 밖의 글 = 채팅으로 보낼 글
// (ask-user 면 누를 선택지 이름 또는 보낼 글). 정해진 시간 안에 답이 없으면 기본 후속 글을 보낸다.
'use strict'
const path = require('path')
const fs = require('fs')
const { execFileSync } = require('child_process')
const { Rec, sleep, log, ROOT } = require('./lib')

const NAME = '위험물 관리 법률'
const GQ = [
  '위험물 제조소등을 설치하려면 어떤 허가가 필요하고 근거 조문은?',
  '유해화학물질 영업허가를 받은 사업자가 지켜야 할 의무는?',
  '정기점검 대상인 제조소등과 점검 주기는 어느 조문에 있나?',
  '위험물안전관리자를 선임하지 않으면 어떤 처분을 받나?',
]
const FOLLOWUP = '이어서 마무리해 줘'
const PUBLISH = '이 온톨로지를 발행해 줘'
const PUBLISH2 = '위험물 관리 법률 스키마를 지금 발행해 줘'
const LAW_BASE = path.join(process.env.HOME, 'hoseo/법규')
const LAW_FILES = fs.readdirSync(LAW_BASE).sort().filter((d) => fs.statSync(path.join(LAW_BASE, d)).isDirectory())
  .flatMap((d) => fs.readdirSync(path.join(LAW_BASE, d)).sort().filter((f) => f.endsWith('.txt')).map((f) => path.join(LAW_BASE, d, f)))
// --only=S08 : 이미 구축된 상태(데이터 폴더)에서 S08 만 다시 찍는다 → capture/studio-build-S08/
const ONLY = ((process.argv.find((a) => a.startsWith('--only=')) || '').slice(7) || '').toUpperCase()
const STAGE = ONLY === 'S08' ? 'studio-build-S08' : 'studio-build'
const BUILD_WAIT = 75 * 60000 // 구축 첫 턴 (지난 촬영: 45분 넘게 걸렸다)
const FOLLOW_WAIT = 45 * 60000 // 후속 글 한 번 뒤의 턴
const PUBLISH_WAIT = 15 * 60000
const DIRECTOR_WAIT = 10 * 60000
const PY = path.join(ROOT, 'runtime', 'studio', 'python', 'bin', 'python3')
// 그래프 실측(읽기 전용): 클래스별 노드 수·관계 타입별 수·발행된 모델 — 앱이 떠 있을 때만
const graphStats = (labels) => {
  try {
    const out = execFileSync(PY, [path.join(__dirname, 'graphstats.py'), process.env.DEMO_USER_DATA, ...labels], { timeout: 180000, encoding: 'utf8' })
    return JSON.parse(out.trim().split('\n').pop())
  } catch (e) { return { error: String(e.message || e).slice(0, 500) } }
}

;(async () => {
  const rec = new Rec(STAGE)
  let tab = null
  let page = null
  let SID = null
  const t0 = Date.now()
  try {
    if (LAW_FILES.length !== 19) throw new Error(`법령 파일이 19개가 아니다: ${LAW_FILES.length}`)
    if (ONLY && ONLY !== 'S08') throw new Error(`--only 는 S08 만 된다: ${ONLY}`)
    const { shell } = await rec.launchStudio(process.env.DEMO_USER_DATA)
    page = shell
    await rec.until('프로젝트 홈', async () => (await shell.locator('#hello-proj').innerText().catch(() => '')).includes(NAME)
      && (await shell.locator('#status .status-row:first-child .dot.ok').count()) > 0, 300000, 1000)
    if (await shell.evaluate(() => document.documentElement.dataset.theme) !== 'dark') await shell.locator('#btn-theme').click().catch(() => {})
    await sleep(1500)

    const api = (u, opt) => tab.evaluate(([u, opt]) => fetch(u, opt).then((r) => r.json()).catch((e) => ({ __error: String(e) })), [u, opt || null])
    // 가장 가까운 세로 스크롤 부모를 부드럽게 굴려 그 요소를 맞춘다 (점프하지 않게)
    const scrollTo = async (loc, block = 'start', pad = 16) => {
      await loc.first().evaluate((el, [block, pad]) => {
        let p = el.parentElement
        while (p && !(p.scrollHeight > p.clientHeight + 4 && /(auto|scroll)/.test(getComputedStyle(p).overflowY))) p = p.parentElement
        if (!p) { el.scrollIntoView({ behavior: 'smooth', block }); return }
        const r = el.getBoundingClientRect(), pr = p.getBoundingClientRect()
        const top = block === 'start' ? p.scrollTop + r.top - pr.top - pad
          : block === 'end' ? p.scrollTop + r.bottom - pr.bottom + pad
            : p.scrollTop + (r.top + r.bottom) / 2 - (pr.top + pr.bottom) / 2
        p.scrollTo({ top, behavior: 'smooth' })
      }, [block, pad])
      await sleep(1100)
    }
    // 턴이 도는가 — 화면(중단 버튼)과 백엔드(/api/agent/runs 의 running) 둘 중 하나라도 그렇다면 돈다
    const serverBusy = async () => { const r = await api('/api/agent/runs'); return Array.isArray(r.runs) ? r.runs.some((x) => x.running) : null }
    const busy = async () => {
      const ui = (await tab.locator('.btn-stop').count().catch(() => 0)) + (await tab.locator('[data-testid=chat-running]').count().catch(() => 0)) > 0
      if (ui) return true
      const sv = await serverBusy().catch(() => null)
      return sv === null ? false : sv
    }
    const chatBottom = () => tab.evaluate(() => { const c = document.querySelector('.chat-messages'); if (c) c.scrollTop = c.scrollHeight }).catch(() => {})
    const lastReply = () => tab.evaluate(() => [...document.querySelectorAll('.chat-messages > .msg-assistant, .chat-messages .msg-assistant')].filter((m) => !m.querySelector('.typing')).pop()?.innerText || '')
    const toasts = () => tab.evaluate(() => [...document.querySelectorAll('[class*=toast], [role=alert]')].filter((e) => e.offsetParent).map((e) => e.innerText.trim()).filter(Boolean))
    const dir = (n, req, maxMs) => {
      fs.writeFileSync(path.join(rec.dir, `DIRECTOR-REQ-${n}.json`), JSON.stringify(req, null, 2))
      log(`DIRECTOR-REQ-${n}`, JSON.stringify(req).slice(0, 300))
      const res = path.join(rec.dir, `DIRECTOR-RES-${n}.txt`)
      return (async () => {
        const s = Date.now()
        while (Date.now() - s < maxMs) {
          if (fs.existsSync(res)) { const t = fs.readFileSync(res, 'utf8').trim(); if (t) { log(`DIRECTOR-RES-${n}`, t); return t } }
          await sleep(2000)
        }
        log(`DIRECTOR-RES-${n} timeout`)
        return null
      })()
    }
    const followups = []
    let dirN = 0
    let b0 = Date.now()
    // 한 턴을 끝까지 따라간다 (사용자에게 묻는 카드가 나오면 감독에게). { done, sec } — 시간 안에 끝나지 않으면 done=false
    const followTurn = async (maxMs) => {
      const s = Date.now()
      let idle = 0
      let lastLog = 0
      while (Date.now() - s < maxMs) {
        await chatBottom()
        if (await tab.locator('.ask-user-option').first().isVisible().catch(() => false)) {
          const q = await tab.locator('.ask-user').last().innerText().catch(() => '')
          rec.cut()
          const ans = await dir(++dirN, { kind: 'ask-user', question: q, options: await tab.locator('.ask-user-option').allInnerTexts(), elapsed_sec: (Date.now() - b0) / 1000 }, DIRECTOR_WAIT)
          rec.uncut()
          const opt = ans && tab.locator('.ask-user-option', { hasText: ans })
          if (opt && await opt.count()) await rec.click(tab, opt.first())
          else {
            const msg = ans || (await tab.locator('.ask-user-option').first().innerText())
            if (!ans) await rec.click(tab, tab.locator('.ask-user-option').first())
            else { await tab.locator('.chat-input-bar textarea').fill(msg); await rec.click(tab, tab.locator('.btn-steer, .btn-send').first()) }
          }
          followups.push({ kind: 'ask-user', question: q, answer: ans || '(첫 선택지)' })
          rec.fact('followups', followups)
          await sleep(3000)
          continue
        }
        if (await busy()) idle = 0; else if (++idle >= 3) return { done: true, sec: (Date.now() - s) / 1000 }
        if (Date.now() - lastLog > 5 * 60000) { lastLog = Date.now(); log(`  turn running ${Math.round((Date.now() - s) / 1000)}s`) }
        await sleep(2000)
      }
      return { done: false, sec: (Date.now() - s) / 1000 }
    }
    // 결과 확인 (앱 자신의 주소로 백엔드에 + 그래프 실측)
    const collect = async (tag = 'state') => {
      const schemas = await api('/api/schemas')
      const s = (schemas.schemas || []).find((x) => x.name === NAME)
      const out = { schema: s || null, schemas_all: (schemas.schemas || []).map((x) => ({ id: x.id, name: x.name, total: x.total_entity_count })) }
      out.board_models = await api('/api/board/models')
      out.graph = graphStats(s ? s.classes.map((c) => c.class_name) : [])
      fs.writeFileSync(path.join(rec.dir, `api-${tag}.json`), JSON.stringify(out, null, 2))
      const classes = s ? s.classes.map((c) => ({ name: c.class_name, kind: c.binding_kind, count: c.entity_count })) : []
      const articleish = classes.filter((c) => /조문|조항|Article|Provision|Clause/i.test(c.name))
      const bm = out.board_models
      const models = (bm && Array.isArray(bm.models)) ? bm.models : null
      const gm = Array.isArray(out.graph.published_models) && !out.graph.published_error ? out.graph.published_models : null
      const mine = (arr) => arr.filter((m) => m.name === NAME || (s && m.schema_id === s.id)).map((m) => ({ schema_id: m.schema_id, name: m.name, published_at: m.published_at }))
      return {
        exists: !!s, schema_id: s ? s.id : null, classes,
        relationships_declared: s ? s.relationships.map((r) => `${r.from_class} -[${r.name}]-> ${r.to_class}`) : [],
        relationships_graph: out.graph.relationships || null,
        graph_error: out.graph.error || out.graph.relationships_error || null,
        article_count: articleish.reduce((n, c) => n + (c.count || 0), 0),
        total_entities: s ? s.total_entity_count : 0,
        // 발행 여부: /api/board/models(MCP 의 graph://schema) — 안 되면 그래프의 _OntologyModel 로
        published: models ? mine(models) : gm ? mine(gm) : null,
        published_source: models ? 'api/board/models' : gm ? 'graph _OntologyModel' : null,
        published_graph: gm ? mine(gm) : null,
        board_note: (bm && (bm.note || bm.detail || bm.__error)) || null,
      }
    }
    const turnOrFail = async (what, maxMs) => {
      const r = await followTurn(maxMs)
      log(`${what}: ${r.done ? 'ended' : 'STILL RUNNING'} after ${Math.round(r.sec)}s`)
      if (!r.done) {
        rec.fact(`${what}_timeout_sec`, Math.round(r.sec))
        await rec.fail(tab, `${what}: ${Math.round(maxMs / 60000)}분 안에 턴이 끝나지 않았다 (에이전트가 아직 일하는 중)`)
      }
      return r
    }

    if (ONLY !== 'S08') {
    await rec.startVideo()

    // ───────────────────────── S04 법령 등록 ─────────────────────────
    rec.scene('S04', '법령 등록')
    await sleep(1800)
    tab = await rec.openCard('온톨로지 구축', 'view=build')
    page = tab
    await rec.until('구축 1단계', () => tab.locator('.build-upload-zone').isVisible(), 60000)
    await sleep(800)
    // 새 프로젝트에는 대화가 없다 — 새 대화를 만들어 둔다(그래야 업로드·턴이 그 대화에 붙는다). 오른쪽 패널은 좁혀 브리프 칸을 넓힌다.
    rec.cut()
    await rec.hideCursor(tab, true)
    await tab.locator('.sidebar-rehandle').click()
    await sleep(900)
    await tab.locator('.sidebar-new').click()
    await sleep(1500)
    await tab.locator('.sidebar-toggle').click().catch(() => {})
    await sleep(900)
    const h = await tab.locator('.right-panel-resize-handle').boundingBox()
    if (h) {
      await tab.mouse.move(h.x + h.width / 2, h.y + 300)
      await tab.mouse.down()
      await tab.mouse.move(h.x + h.width / 2 + 210, h.y + 300, { steps: 12 })
      await tab.mouse.up()
      await sleep(600)
    }
    rec.fact('right_panel_width_build', await tab.evaluate(() => document.querySelector('.right-panel')?.getBoundingClientRect().width))
    const sess = await api('/api/sessions')
    rec.fact('build_session', (sess.sessions || [])[0] || sess)
    SID = ((sess.sessions || [])[0] || {}).id || null
    log('session', JSON.stringify(sess).slice(0, 300))
    await rec.hideCursor(tab, false)
    await sleep(500)
    rec.uncut()
    await sleep(800)
    // 올리기 — 커서를 올리기 자리에
    const zone = tab.locator('.build-upload-zone')
    const zp = await rec.point(tab, zone)
    await sleep(500)
    await tab.evaluate(([x, y]) => window.__demoClick && window.__demoClick(x, y), [zp.x, zp.y])
    await sleep(250)
    await tab.locator('input[type=file]').first().setInputFiles(LAW_FILES)
    try { await rec.until('파일 칩 19개', async () => (await tab.locator('.build-upload-chip').count()) >= 19, 60000, 300) } catch { }
    const chips = await tab.locator('.build-upload-chip').allInnerTexts()
    rec.fact('upload_chips', chips.map((s) => s.replace(/\s+/g, ' ').trim()))
    if (chips.length !== 19) await rec.fail(tab, `파일 칩이 19개가 아니다: ${chips.length}`)
    await sleep(2500)
    rec.fact('step1_sub', await tab.locator('.brief-step-sub').first().innerText().catch(() => ''))
    await scrollTo(tab.locator('.build-upload-add'), 'end', 40)
    await sleep(2500)
    // 왼쪽 파일 목록에서 위험물안전관리법.txt 를 연다
    await rec.click(tab, tab.locator('.sidebar-rehandle'))
    await sleep(700)
    const label = tab.locator('.file-panel-label')
    await rec.until('파일 목록', async () => (await tab.locator('.file-panel-item').count()) > 0 || (await label.count()) > 0, 15000)
    if (await label.count() && !(await tab.locator('.file-panel-item').count())) await rec.click(tab, label.first())
    await rec.until('파일 19개', async () => (await tab.locator('.file-panel-item').count()) >= 19, 15000)
    rec.fact('file_panel_label', await label.first().innerText().catch(() => ''))
    rec.fact('file_panel_items', (await tab.locator('.file-panel-item').allInnerTexts()).map((s) => s.replace(/\s+/g, ' ').replace(/ ×$/, '').trim()))
    await sleep(600)
    await rec.click(tab, tab.locator('.file-panel-item', { hasText: '위험물안전관리법.txt' }))
    await tab.locator('.fv-dialog').waitFor({ timeout: 15000 })
    await rec.until('본문', async () => (await tab.locator('.fv-pre').innerText().catch(() => '')).includes('제2조'), 15000)
    await sleep(900)
    await rec.point(tab, tab.locator('.fv-pre'), 500)
    await tab.locator('.fv-pre').evaluate((el) => { const s = [...document.querySelectorAll('.fv-dialog *')].find((e) => e.scrollHeight > e.clientHeight + 4 && /(auto|scroll)/.test(getComputedStyle(e).overflowY)) || el; s.scrollBy({ top: 70, behavior: 'smooth' }) })
    await sleep(3200)
    rec.fact('viewer_name', await tab.locator('.fv-name').innerText().catch(() => ''))
    rec.fact('viewer_text', (await tab.locator('.fv-pre').innerText()).slice(0, 600))
    await rec.shot(tab, 'S04-viewer')
    await rec.click(tab, tab.locator('.fv-close'))
    await sleep(500)
    await rec.click(tab, tab.locator('.sidebar-toggle'))
    await sleep(700)
    await scrollTo(tab.locator('.brief-steps'), 'start', 40)
    await rec.point(tab, tab.locator('.build-upload-chip').nth(4), 600)
    await sleep(1800)
    rec.fact('S04_toasts', await toasts())
    rec.fact('S04_brief_status', await tab.locator('[data-brief-status]').getAttribute('data-brief-status'))
    await rec.shot(tab, 'S04-end')

    // ─────────────────── S06 골든 퀘스천 ───────────────────
    rec.scene('S06', '온톨로지 구축 — 골든 퀘스천')
    await sleep(1000)
    rec.fact('step1_chips_datasource', await tab.locator('.datasource-chip').allInnerTexts().catch(() => []))
    await rec.click(tab, tab.locator('.btn-step-next'))
    await sleep(900)
    await rec.point(tab, tab.locator('select.build-brief-select'))
    rec.fact('step2_target', await tab.locator('select.build-brief-select').evaluate((s) => s.options[s.selectedIndex].text))
    await sleep(700)
    await rec.type(tab, tab.locator('input.build-brief-input'), NAME, { delay: 90 })
    await sleep(800)
    await rec.click(tab, tab.locator('.btn-step-next'))
    rec.lapse()
    const d0 = Date.now()
    await sleep(1500)
    await rec.until('브리프 초안', async () => ['ready', 'error'].includes(await tab.locator('[data-brief-status]').getAttribute('data-brief-status')), 8 * 60000, 1000)
    let bs = await tab.locator('[data-brief-status]').getAttribute('data-brief-status')
    if (bs === 'error') {
      rec.fact('draft_error_1', await tab.locator('.brief-draft-bar').innerText().catch(() => ''))
      await tab.locator('.brief-draft-bar .btn-inline-add').click()
      await sleep(1500)
      await rec.until('브리프 초안(다시)', async () => ['ready', 'error'].includes(await tab.locator('[data-brief-status]').getAttribute('data-brief-status')), 8 * 60000, 1000)
      bs = await tab.locator('[data-brief-status]').getAttribute('data-brief-status')
    }
    rec.fact('draft_sec', Math.round((Date.now() - d0) / 100) / 10)
    await sleep(1000)
    rec.real()
    if (bs !== 'ready') await rec.fail(tab, `초안 실패: ${await tab.locator('.brief-draft-bar').innerText().catch(() => '')}`)
    await sleep(800)
    const draft = await tab.evaluate(() => ({
      bar: document.querySelector('.brief-draft-bar')?.innerText || '',
      intent: document.querySelector('.build-brief-field textarea')?.value || '',
      questions: [...document.querySelectorAll('.build-brief-field:not([data-testid="brief-golden-commands"]) .golden-question-item input')].map((i) => i.value),
      commands: [...document.querySelectorAll('[data-testid="brief-golden-commands"] .golden-question-item input')].map((i) => i.value),
      evidence: [...document.querySelectorAll('.golden-question-evidence')].map((e) => e.innerText),
      strategy: document.querySelector('.brief-strategy')?.innerText || '',
      recap: document.querySelector('.brief-recap')?.innerText || '',
    }))
    rec.fact('draft', draft)
    const intentTa = tab.locator('.build-brief-field textarea').first()
    await scrollTo(intentTa, 'center')
    await rec.point(tab, intentTa)
    await sleep(2500)
    const gqField = tab.locator('.build-brief-field:not([data-testid="brief-golden-commands"])').filter({ has: tab.locator('.golden-question-list') }).first()
    const gqInputs = gqField.locator('.golden-question-item input')
    await scrollTo(gqInputs.first(), 'center')
    await rec.point(tab, gqInputs.first())
    await sleep(2500)
    rec.cut()
    while ((await gqField.locator('.golden-question-item').count()) > 1) { await gqField.locator('.btn-inline-remove').last().click(); await sleep(150) }
    await gqInputs.first().fill('')
    const gcField = tab.locator('[data-testid=brief-golden-commands]')
    const gcInputs = gcField.locator('.golden-question-item input')
    while ((await gcField.locator('.golden-question-item').count()) > 1) { await gcField.locator('.btn-inline-remove').last().click(); await sleep(150) }
    if (await gcInputs.count()) await gcInputs.first().fill('')
    // 의도는 AI 가 쓴 그대로 둔다 — 비었거나 법령 이야기가 아니면만 최소한으로 고친다
    if (!draft.intent.trim() || !/법령|조문|법규|법률/.test(draft.intent)) {
      const add = ' 위험물·유해화학물질 법령 19종의 조문을 연결합니다.'
      await intentTa.fill((draft.intent.trim() + add).trim())
      rec.fact('intent_edited', add)
    }
    await scrollTo(gqField, 'start', 12)
    await sleep(400)
    rec.uncut()
    await sleep(500)
    for (let i = 0; i < GQ.length; i++) {
      if (i === 2) rec.lapse()
      if (i > 0) { await rec.click(tab, gqField.getByRole('button', { name: '질문 추가' }), { pause: 300 }) }
      await rec.type(tab, gqInputs.nth(i), GQ[i], { delay: 45 })
    }
    rec.real()
    await sleep(600)
    // 네 줄 + 빈 골든 커맨드가 한 화면에
    await scrollTo(gqField, 'start', 8)
    await sleep(400)
    const vis = await tab.evaluate(() => {
      const ins = [...document.querySelectorAll('.golden-question-item input')]
      const H = window.innerHeight
      return ins.map((i) => { const r = i.getBoundingClientRect(); return { v: i.value, inView: r.top >= 0 && r.bottom <= H - 60, truncated: i.scrollWidth > i.clientWidth + 1 } })
    })
    rec.fact('brief_lines_visibility', vis)
    const qv = await gqInputs.evaluateAll((a) => a.map((i) => i.value))
    const cv = await gcInputs.evaluateAll((a) => a.map((i) => i.value))
    if (JSON.stringify(qv) !== JSON.stringify(GQ)) await rec.fail(tab, `골든 퀘스천이 다르다: ${JSON.stringify(qv)}`)
    if (cv.some((c) => c.trim())) await rec.fail(tab, `골든 커맨드가 비어 있지 않다: ${JSON.stringify(cv)}`)
    await rec.point(tab, gqField.locator('.build-brief-field-header'), 500)
    await sleep(2600)
    rec.fact('brief', {
      form: await tab.locator('.build-brief-form').innerText(),
      intent: await intentTa.inputValue(),
      questions: qv,
      commands: cv,
    })
    rec.fact('strategy_card', await tab.locator('.brief-strategy').innerText().catch(() => '(없음)'))
    await rec.shot(tab, 'S06-brief')
    const startBtn = tab.getByRole('button', { name: '이 브리프로 구축 시작' })
    if (await startBtn.isDisabled()) await rec.fail(tab, '시작 버튼이 비활성')
    await rec.point(tab, startBtn)
    await sleep(1800)


    // ─────────────────── S07 구축 에이전트 실행 ───────────────────
    rec.scene('S07', '구축 에이전트 실행')
    await sleep(600)
    b0 = Date.now()
    await rec.click(tab, startBtn)
    await sleep(4000)
    rec.fact('runs_at_start', await api('/api/agent/runs'))
    rec.lapse()
    // 시간 안에 끝나지 않으면(에이전트가 아직 일하는 중) 실패 — S08 로 넘어가지 않는다
    await turnOrFail('build_turn_1', BUILD_WAIT)
    rec.fact('build_sec', Math.round((Date.now() - b0) / 1000))
    rec.fact('build_first_turn_sec', Math.round((Date.now() - b0) / 1000))
    log('build turn ended', (Date.now() - b0) / 1000)

    let state = await collect('after-turn-1')
    log('state', JSON.stringify(state).slice(0, 1500))
    rec.fact('state_after_turn_1', state)
    const report1 = await lastReply()
    rec.fact('report_turn_1', report1.slice(0, 6000))
    for (let round = 0; round < 1; round++) {
      const hasReview = (await tab.locator('.golden-review-card').count()) > 0
      const ok = state.exists && state.article_count >= 100 && hasReview
      if (ok) break
      rec.cut()
      const res = await dir(++dirN, { kind: 'turn-ended', round, ok, hasReview, state, last_reply_tail: (await lastReply()).slice(-2500) }, DIRECTOR_WAIT)
      rec.uncut()
      const msg = res || FOLLOWUP
      if (msg === 'OK') break
      if (msg === 'FAIL') await rec.fail(tab, '감독 판단: 실패')
      // 후속 글 한 줄 (사용자가 보낼 법한) — 빨리 보기 안에서
      const ta = tab.locator('.chat-input-bar textarea')
      await rec.type(tab, ta, msg, { delay: 30 })
      await rec.click(tab, tab.locator('.btn-send'))
      followups.push({ kind: 'followup', text: msg, at_sec: Math.round((Date.now() - b0) / 1000) })
      rec.fact('followups', followups)
      await sleep(4000)
      await turnOrFail(`build_followup_${round + 1}`, FOLLOW_WAIT)
      rec.fact('build_sec', Math.round((Date.now() - b0) / 1000))
      state = await collect(`after-followup-${round + 1}`)
      rec.fact(`state_after_followup_${round + 1}`, state)
      log('state', JSON.stringify(state).slice(0, 1500))
    }
    rec.real()
    await chatBottom()
    await sleep(3800)
    rec.fact('build_state', state)
    if (!state.exists || state.article_count < 1) await rec.fail(tab, `구축 결과가 모자라다: ${JSON.stringify(state).slice(0, 500)}`)
    rec.fact('report', (await lastReply()).slice(0, 6000))
    rec.fact('S07_toasts', await toasts())
    await rec.shot(tab, 'S07-end')
    } else {
    // ───────── --only=S08: 구축이 끝난 데이터 폴더에서 구축 탭을 그 대화로 다시 연다 (화면 밖 준비, 녹화 전) ─────────
    const prev = JSON.parse(fs.readFileSync(path.join(__dirname, 'capture', 'studio-build', 'facts.json'), 'utf8'))
    SID = (prev.build_session && prev.build_session.id) || null
    rec.fact('build_session', prev.build_session || null)
    if (!SID) throw new Error('capture/studio-build/facts.json 에 build_session 이 없다')
    tab = await rec.openCard('온톨로지 구축', 'view=build', { show: false })
    page = tab
    await rec.hideCursor(tab, true)
    const sess = await api('/api/sessions')
    if (!(sess.sessions || []).some((x) => x.id === SID)) throw new Error(`구축 대화 ${SID} 가 없다: ${JSON.stringify(sess).slice(0, 300)}`)
    if (await tab.locator('.sidebar-rehandle').isVisible().catch(() => false)) { await tab.locator('.sidebar-rehandle').click(); await sleep(900) }
    await tab.locator('.session-item').first().waitFor({ timeout: 20000 })
    const items = tab.locator('.session-item')
    const n = await items.count()
    const titleOf = ((sess.sessions || []).find((x) => x.id === SID) || {}).title || ''
    let item = items.filter({ hasText: NAME })
    if (!(await item.count()) && titleOf) item = items.filter({ hasText: titleOf })
    if (!(await item.count())) item = items
    log(`session items ${n}, clicking`, await item.first().innerText().catch(() => ''))
    await item.first().click()
    await sleep(2500)
    await rec.until('구축 보고가 보인다', async () => (await tab.locator('.chat-messages .msg-assistant').count()) > 0, 30000)
    await tab.locator('.sidebar-toggle').click().catch(() => {})
    await sleep(900)
    await chatBottom()
    await sleep(1500)
    rec.fact('S08_only_review_cards', await tab.locator('.golden-review-card').count())
    await rec.hideCursor(tab, false)
    await rec.startVideo()
    await sleep(1500)
    }

    // ─────────────────── S08 구축 결과 · 발행 ───────────────────
    rec.scene('S08', '구축 결과 · 발행')
    const problems = [] // 그 자리에서 실패해도 발행까지는 간다 — 마지막에 검증 항목만 판정
    const soft = async (what, fn) => {
      try { return await fn() } catch (e) {
        log(`  soft-fail ${what}: ${e.message}`)
        problems.push(`${what}: ${String(e.message || e).slice(0, 200)}`)
        rec.fact('S08_soft_failures', problems)
        return null
      }
    }
    await sleep(1200)
    let reviewShown = false
    await soft('review card', async () => {
      const review = tab.locator('.golden-review-card').last()
      if (await review.count()) {
        await scrollTo(review, 'start', 12)
        await rec.point(tab, review, 500)
        rec.fact('gq_review', await review.innerText())
        reviewShown = true
      } else rec.fact('gq_review', '(golden-review-card 없음)')
    })
    await sleep(3500)
    rec.fact('quality_line', await tab.locator('[data-testid=build-report-quality]').last().innerText({ timeout: 2000 }).catch(() => '(없음)'))
    await rec.shot(tab, 'S08-report')
    // 그래프 — 패널을 넓히는 것은 잘라 낸다
    rec.cut()
    await soft('widen panel', async () => {
      const h2 = await tab.locator('.right-panel-resize-handle').boundingBox()
      if (h2) {
        await tab.mouse.move(h2.x + h2.width / 2, h2.y + 300)
        await tab.mouse.down()
        await tab.mouse.move(h2.x + h2.width / 2 - 420, h2.y + 300, { steps: 12 })
        await tab.mouse.up()
        await sleep(800)
      }
    })
    rec.uncut()
    await soft('graph tab', async () => {
      const graphTab = tab.locator('.right-tab-btn', { hasText: '그래프' })
      if (!((await graphTab.getAttribute('class', { timeout: 3000 })) || '').includes('active')) await rec.click(tab, graphTab)
    })
    await sleep(800)
    const schemaSel = tab.locator('.right-panel .graph-schema-bar select')
    await soft('schema select', async () => {
      if (await schemaSel.count()) {
        const curText = await schemaSel.evaluate((s) => s.options[s.selectedIndex]?.text || '')
        if (!curText.includes(NAME)) { await rec.point(tab, schemaSel); await schemaSel.selectOption({ label: NAME }, { timeout: 5000 }); await sleep(1500) }
      }
    })
    await soft('schema mode', async () => {
      const schemaMode = tab.locator('.right-panel .view-mode-btn', { hasText: '스키마' })
      if (await schemaMode.count() && !((await schemaMode.getAttribute('class', { timeout: 3000 })) || '').includes('active')) { await rec.click(tab, schemaMode); await sleep(1500) }
    })
    await soft('fit', async () => {
      const fit = tab.locator('.right-panel .btn-icon-sm[title="Fit to screen"]')
      await fit.first().waitFor({ state: 'visible', timeout: 8000 })
      await rec.click(tab, fit)
    })
    await sleep(1500)
    const graphShown = await tab.locator('.right-panel-graph canvas, .right-panel-graph svg').first().isVisible().catch(() => false)
    await soft('graph point', () => rec.point(tab, tab.locator('.right-panel-graph'), 600))
    await sleep(4000)
    rec.fact('graph_panel', {
      shown: graphShown,
      width: await tab.evaluate(() => document.querySelector('.right-panel')?.getBoundingClientRect().width).catch(() => null),
      schema_select: await schemaSel.evaluate((s) => s.options[s.selectedIndex]?.text || '', { timeout: 2000 }).catch(() => ''),
      modes: await tab.locator('.right-panel .view-mode-btn').allInnerTexts().catch(() => []),
      active_mode: await tab.locator('.right-panel .view-mode-btn.active').innerText({ timeout: 2000 }).catch(() => ''),
    })
    await rec.shot(tab, 'S08-graph')
    // 패널 너비를 되돌린다 (대화가 읽히게) — 잘라 낸다
    rec.cut()
    await soft('narrow panel', async () => {
      const h3 = await tab.locator('.right-panel-resize-handle').boundingBox()
      if (h3) {
        await tab.mouse.move(h3.x + h3.width / 2, h3.y + 300)
        await tab.mouse.down()
        await tab.mouse.move(h3.x + h3.width / 2 + 420, h3.y + 300, { steps: 12 })
        await tab.mouse.up()
        await sleep(800)
      }
    })
    await chatBottom()
    await sleep(500)
    rec.uncut()
    // 발행 — 대화로 (여기부터는 실패하면 실패)
    const p0 = Date.now()
    const ta = tab.locator('.chat-input-bar textarea')
    await rec.type(tab, ta, PUBLISH, { delay: 60 })
    await sleep(400)
    await rec.click(tab, tab.locator('.btn-send'))
    rec.fact('publish_typed', await ta.inputValue().catch(() => '?') === '' ? PUBLISH : '(입력란에 남아 있음)')
    await sleep(2500)
    rec.lapse()
    await turnOrFail('publish_turn', PUBLISH_WAIT)
    let st = await collect('after-publish')
    if (!st.published || !st.published.length) { await sleep(5000); st = await collect('after-publish-2') }
    if (st.published && !st.published.length) {
      log('not published yet — second ask')
      await rec.type(tab, ta, PUBLISH2, { delay: 30 })
      await rec.click(tab, tab.locator('.btn-send'))
      followups.push({ kind: 'publish-followup', text: PUBLISH2 })
      rec.fact('followups', followups)
      await sleep(3000)
      await turnOrFail('publish_turn_2', PUBLISH_WAIT)
      st = await collect('after-publish-3')
    }
    rec.fact('publish_sec', Math.round((Date.now() - p0) / 1000))
    await chatBottom()
    await sleep(800)
    rec.real()
    await sleep(3500)
    const answer = await lastReply()
    rec.fact('publish_answer', answer.slice(0, 3000))
    rec.fact('published', st.published)
    rec.fact('published_source', st.published_source)
    rec.fact('published_graph', st.published_graph)
    rec.fact('board_note', st.board_note || null)
    rec.fact('final_state', st)
    rec.fact('S08_toasts', await toasts().catch(() => []))
    rec.fact('followups', followups)
    await rec.shot(tab, 'S08-published')
    await rec.end()
    rec.fact('wall_sec', Math.round((Date.now() - t0) / 1000))
    // 검증 (scenario S08): 질문 검수 결과 · 그래프 · 발행 답 — 그리고 API 로 확인한 발행
    const fails = []
    if (!reviewShown) fails.push('질문 검수 결과(golden-review-card)가 화면에 없다')
    if (!graphShown) fails.push('그래프가 보이지 않는다')
    if (!/발행/.test(answer)) fails.push('발행했다는 답이 없다')
    if (!st.published) fails.push(`발행 여부를 API 로 확인하지 못했다: ${st.board_note || ''}`)
    else if (!st.published.length) fails.push('발행되지 않았다 (API)')
    rec.fact('S08_verify', { ok: !fails.length, fails, soft: problems })
    if (fails.length) await rec.fail(tab, fails.join(' / '))
    log('done')
  } catch (e) {
    console.error(e)
    if (page) await rec.fail(page, String(e.message || e)).catch(() => {})
    process.exitCode = 1
  } finally {
    await rec.close()
  }
})()
