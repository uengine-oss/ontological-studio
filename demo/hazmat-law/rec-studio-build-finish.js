// 촬영 묶음 studio-build-finish — S07B 구축 마무리(빨리 보기) → S08 구축 결과·발행. 한 번에 이어서 찍는다.
//   DEMO_USER_DATA=~/.local/share/ontological-demo/hazmat-law/studio bash run.sh rec-studio-build-finish.js [--probe]
// 전제: studio-build 의 첫 구축 턴이 API 과부하(claude-code exited with 1)로 끊긴 데이터 폴더(studio.after-build-crash).
// 화면 밖 준비(녹화 전): 구축 탭을 그 대화(9ccae412bb92)로 다시 열고, 남은 턴이 있으면 멈추고, 오른쪽 패널을 그래프 › 스키마로.
// --probe : 준비까지만 하고 화면을 찍어 capture/_probe-finish/ 에 남긴다(녹화·전송 없음).
'use strict'
const path = require('path')
const fs = require('fs')
const { execFileSync } = require('child_process')
const { Rec, sleep, log, ROOT } = require('./lib')

const NAME = '위험물 관리 법률'
const SID = '9ccae412bb92'
const SCHEMA_ID = '9d0ada59d6ff'
const FINISH = '의무 추출은 여기까지만 하고, 골든 퀘스천 검수와 구축 보고로 마무리해 줘'
const FINISH2 = '골든 퀘스천 네 개를 검수하고 구축 보고를 보여 줘'
const RETRY = '이어서 마무리해 줘'
const PUBLISH = '이 온톨로지를 발행해 줘'
const PUBLISH2 = '위험물 관리 법률 스키마를 지금 발행해 줘'
const GQ = [
  '위험물 제조소등을 설치하려면 어떤 허가가 필요하고 근거 조문은?',
  '유해화학물질 영업허가를 받은 사업자가 지켜야 할 의무는?',
  '정기점검 대상인 제조소등과 점검 주기는 어느 조문에 있나?',
  '위험물안전관리자를 선임하지 않으면 어떤 처분을 받나?',
]
const EXPECT = { Law: 19, Chapter: 173, Article: 1280, Paragraph: 2781, Item: 4354, SubItem: 906, Sanction: 9, Obligation: 2, RegulatedParty: 2, RegulatedTarget: 1 }
const PROBE = process.argv.includes('--probe')
const TURN_WAIT = 30 * 60000
const PUBLISH_WAIT = 15 * 60000
const PY = path.join(ROOT, 'runtime', 'studio', 'python', 'bin', 'python3')
const graphStats = (labels) => {
  try {
    const out = execFileSync(PY, [path.join(__dirname, 'graphstats.py'), process.env.DEMO_USER_DATA, ...labels], { timeout: 180000, encoding: 'utf8' })
    return JSON.parse(out.trim().split('\n').pop())
  } catch (e) { return { error: String(e.message || e).slice(0, 500) } }
}

;(async () => {
  const rec = new Rec(PROBE ? '_probe-finish' : 'studio-build-finish')
  let tab = null
  let page = null
  const t0 = Date.now()
  try {
    const { shell } = await rec.launchStudio(process.env.DEMO_USER_DATA)
    page = shell
    await rec.until('프로젝트 홈', async () => (await shell.locator('#hello-proj').innerText().catch(() => '')).includes(NAME)
      && (await shell.locator('#status .status-row:first-child .dot.ok').count()) > 0, 300000, 1000)
    if (await shell.evaluate(() => document.documentElement.dataset.theme) !== 'dark') await shell.locator('#btn-theme').click().catch(() => {})
    await sleep(1500)

    const api = (u, opt) => tab.evaluate(([u, opt]) => fetch(u, opt).then((r) => r.json()).catch((e) => ({ __error: String(e) })), [u, opt || null])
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
    const serverBusy = async () => { const r = await api('/api/agent/runs'); return Array.isArray(r.runs) ? r.runs.some((x) => x.running) : null }
    const busy = async () => {
      const ui = (await tab.locator('.btn-stop').count().catch(() => 0)) + (await tab.locator('[data-testid=chat-running]').count().catch(() => 0)) > 0
      if (ui) return true
      const sv = await serverBusy().catch(() => null)
      return sv === null ? false : sv
    }
    const chatBottom = () => tab.evaluate(() => { const c = document.querySelector('.chat-messages'); if (c) c.scrollTop = c.scrollHeight }).catch(() => {})
    const replies = () => tab.evaluate(() => [...document.querySelectorAll('.chat-messages .msg-assistant')].filter((m) => !m.querySelector('.typing')).map((m) => m.innerText))
    const lastReply = async () => (await replies()).pop() || ''
    const toasts = () => tab.evaluate(() => [...document.querySelectorAll('[class*=toast], [role=alert]')].filter((e) => e.offsetParent).map((e) => e.innerText.trim()).filter(Boolean))
    const reviewCards = () => tab.locator('.golden-review-card').count()
    const collect = async (tag) => {
      const schemas = await api('/api/schemas')
      const s = (schemas.schemas || []).find((x) => x.name === NAME)
      const out = { schema: s || null }
      out.board_models = await api('/api/board/models')
      out.review_status = await api(`/api/quality/review-status?schema_id=${SCHEMA_ID}`)
      out.quality_summary = await api(`/api/quality/summary?schema_id=${SCHEMA_ID}`)
      out.graph = graphStats(s ? s.classes.map((c) => c.class_name) : [])
      fs.writeFileSync(path.join(rec.dir, `api-${tag}.json`), JSON.stringify(out, null, 2))
      const bm = out.board_models
      const models = (bm && Array.isArray(bm.models)) ? bm.models : null
      const gm = Array.isArray(out.graph.published_models) && !out.graph.published_error ? out.graph.published_models : null
      const mine = (arr) => arr.filter((m) => m.name === NAME || (s && m.schema_id === s.id)).map((m) => ({ schema_id: m.schema_id, name: m.name, published_at: m.published_at }))
      return {
        exists: !!s, schema_id: s ? s.id : null,
        classes: s ? s.classes.map((c) => ({ name: c.class_name, kind: c.binding_kind, count: c.entity_count })) : [],
        classes_graph: out.graph.classes || null,
        relationships_declared: s ? s.relationships.map((r) => `${r.from_class} -[${r.name}]-> ${r.to_class}`) : [],
        relationships_graph: out.graph.relationships || null,
        graph_error: out.graph.error || out.graph.relationships_error || null,
        total_entities: s ? s.total_entity_count : 0,
        review_status: out.review_status,
        quality_summary: out.quality_summary,
        published: models ? mine(models) : gm ? mine(gm) : null,
        published_source: models ? 'api/board/models' : gm ? 'graph _OntologyModel' : null,
        published_graph: gm ? mine(gm) : null,
        board_note: (bm && (bm.note || bm.detail || bm.__error)) || null,
      }
    }

    // ───────── 화면 밖 준비 ─────────
    tab = await rec.openCard('온톨로지 구축', 'view=build', { show: false })
    page = tab
    await rec.hideCursor(tab, true)
    const sess = await api('/api/sessions')
    rec.fact('sessions', sess.sessions || sess)
    if (!(sess.sessions || []).some((x) => x.id === SID)) throw new Error(`구축 대화 ${SID} 가 없다: ${JSON.stringify(sess).slice(0, 300)}`)
    const state0 = await collect('before')
    rec.fact('state_before', state0)
    const counts = Object.fromEntries(state0.classes.map((c) => [c.name, c.count]))
    const diff = Object.entries(EXPECT).filter(([k, v]) => counts[k] !== v)
    if (diff.length || state0.total_entities !== 9527) throw new Error(`그래프가 예상과 다르다: ${JSON.stringify({ counts, total: state0.total_entities })}`)
    const runs0 = await api('/api/agent/runs')
    rec.fact('runs_before', runs0)
    log('runs before', JSON.stringify(runs0).slice(0, 400))
    if (Array.isArray(runs0.runs) && runs0.runs.some((r) => r.running)) {
      for (const r of runs0.runs.filter((r) => r.running)) {
        rec.fact('stopped_stale_run', await api(`/api/agent/stop?session_id=${r.session_id}&mode=${r.mode}`, { method: 'POST' }))
      }
      await sleep(5000)
    }
    if (await tab.locator('.sidebar-rehandle').isVisible().catch(() => false)) { await tab.locator('.sidebar-rehandle').click(); await sleep(900) }
    await tab.locator('.session-item').first().waitFor({ timeout: 20000 })
    const items = tab.locator('.session-item')
    log('session items', JSON.stringify(await items.allInnerTexts()))
    await items.first().click()
    await sleep(2500)
    await rec.until('구축 대화가 보인다', async () => (await tab.locator('.chat-messages .msg-assistant').count()) > 0, 30000)
    await tab.locator('.sidebar-toggle').click().catch(() => {})
    await sleep(900)
    // 남은 턴(화면이 돌고 있다고 보는 것)이 있으면 멈춘다
    if (await busy()) {
      log('busy after reopen — stopping')
      rec.fact('busy_after_reopen', true)
      await api(`/api/agent/stop?session_id=${SID}&mode=build`, { method: 'POST' })
      await sleep(3000)
      if (await tab.locator('.btn-stop').count()) { await tab.locator('.btn-stop').click(); await sleep(3000) }
      await api(`/api/agent/runs?session_id=${SID}&mode=build`, { method: 'DELETE' })
      await sleep(2000)
      if (await busy()) throw new Error('남은 턴을 멈추지 못했다')
    }
    // 오른쪽 패널: 그래프 › 스키마, 「위험물 관리 법률」, 화면 맞춤
    const graphTab = tab.locator('.right-tab-btn', { hasText: '그래프' })
    if (await graphTab.count() && !((await graphTab.getAttribute('class')) || '').includes('active')) { await graphTab.click(); await sleep(1500) }
    const schemaSel = tab.locator('.right-panel .graph-schema-bar select')
    if (await schemaSel.count()) {
      const cur = await schemaSel.evaluate((s) => s.options[s.selectedIndex]?.text || '')
      if (!cur.includes(NAME)) { await schemaSel.selectOption({ label: NAME }).catch(async () => {
        const v = await schemaSel.evaluate((s, n) => [...s.options].find((o) => o.text.includes(n))?.value, NAME); if (v) await schemaSel.selectOption(v)
      }); await sleep(1500) }
    }
    const schemaMode = tab.locator('.right-panel .view-mode-btn', { hasText: '스키마' })
    if (await schemaMode.count() && !((await schemaMode.getAttribute('class')) || '').includes('active')) { await schemaMode.click(); await sleep(1500) }
    const fit = tab.locator('.right-panel .btn-icon-sm[title="Fit to screen"]')
    if (await fit.count()) { await fit.first().click(); await sleep(1500) }
    await chatBottom()
    await sleep(1500)
    rec.fact('setup', {
      review_cards: await reviewCards(),
      msgs: await tab.locator('.chat-messages .msg').count(),
      last_texts: (await tab.evaluate(() => [...document.querySelectorAll('.chat-messages .msg')].slice(-3).map((m) => m.innerText.slice(-300)))),
      schema_select: await schemaSel.evaluate((s) => s.options[s.selectedIndex]?.text || '').catch(() => ''),
      modes: await tab.locator('.right-panel .view-mode-btn').allInnerTexts().catch(() => []),
      right_width: await tab.evaluate(() => document.querySelector('.right-panel')?.getBoundingClientRect().width),
      toasts: await toasts(),
    })
    await rec.shot(tab, 'setup')
    if (PROBE) {
      log('probe setup', JSON.stringify(rec.facts.setup).slice(0, 2000))
      log('probe — no recording')
      return
    }
    await rec.hideCursor(tab, false)

    // ─────────────────── S07B 구축 마무리 ───────────────────
    await rec.startVideo()
    await sleep(1200)
    rec.scene('S07B', '구축 마무리')
    await sleep(1000)
    const ta = tab.locator('.chat-input-bar textarea')
    const followups = []
    const finishSec = []
    const send = async (text, delay) => {
      await rec.type(tab, ta, text, { delay })
      await sleep(400)
      await rec.click(tab, tab.locator('.btn-send'))
      followups.push(text)
      rec.fact('followups', followups)
    }
    // 한 턴을 끝까지 (채팅은 맨 아래). { done, sec }
    const followTurn = async (maxMs) => {
      const s = Date.now()
      let idle = 0, lastLog = 0
      while (Date.now() - s < maxMs) {
        await chatBottom()
        if (await busy()) idle = 0; else if (++idle >= 3) return { done: true, sec: Math.round((Date.now() - s) / 1000) }
        if (Date.now() - lastLog > 5 * 60000) { lastLog = Date.now(); log(`  turn running ${Math.round((Date.now() - s) / 1000)}s`) }
        await sleep(2000)
      }
      return { done: false, sec: Math.round((Date.now() - s) / 1000) }
    }
    const turnOrFail = async (what, maxMs) => {
      const r = await followTurn(maxMs)
      log(`${what}: ${r.done ? 'ended' : 'STILL RUNNING'} after ${r.sec}s`)
      if (!r.done) { rec.fact(`${what}_timeout_sec`, r.sec); await rec.fail(tab, `${what}: ${Math.round(maxMs / 60000)}분 안에 턴이 끝나지 않았다`) }
      return r
    }
    const nAssist0 = (await replies()).length
    await send(FINISH, 40)
    await sleep(2500)
    rec.lapse()
    let r = await turnOrFail('finish_turn_1', TURN_WAIT)
    finishSec.push(r.sec)
    rec.fact('finish_sec', finishSec)
    const hasReview = async () => {
      if (await reviewCards()) return true
      const txt = (await replies()).slice(nAssist0).join('\n')
      return GQ.filter((q) => txt.includes(q.slice(0, 12))).length >= 3
    }
    let retries = 0, asked2 = false
    for (;;) {
      const last = await lastReply()
      if (/claude-code exited/.test(last) && retries < 2) {
        retries++
        log(`turn died (claude-code exited) — wait 2 min, retry ${retries}`)
        rec.note(`retry ${retries}: claude-code exited`)
        await sleep(120000)
        await send(RETRY, 30)
        await sleep(2500)
        r = await turnOrFail(`finish_retry_${retries}`, TURN_WAIT)
        finishSec.push(r.sec); rec.fact('finish_sec', finishSec)
        continue
      }
      if (await hasReview()) break
      if (/claude-code exited/.test(last)) await rec.fail(tab, '구축 마무리: 재시도 두 번 뒤에도 claude-code exited')
      if (asked2) await rec.fail(tab, '구축 마무리: 골든 퀘스천 검수가 나오지 않았다')
      asked2 = true
      await send(FINISH2, 30)
      await sleep(2500)
      r = await turnOrFail('finish_turn_2', TURN_WAIT)
      finishSec.push(r.sec); rec.fact('finish_sec', finishSec)
    }
    await chatBottom()
    await sleep(600)
    rec.real()
    await sleep(3600)
    const report = await lastReply()
    rec.fact('report', report.slice(0, 6000))
    rec.fact('review_cards', await reviewCards())
    rec.fact('S07B_toasts', await toasts())
    await rec.shot(tab, 'S07B-end')
    let st = await collect('after-finish')
    rec.fact('state_after_finish', st)

    // ─────────────────── S08 구축 결과 · 발행 ───────────────────
    rec.scene('S08', '구축 결과 · 발행')
    await sleep(1000)
    let reviewShown = false
    const review = tab.locator('.golden-review-card').last()
    if (await review.count()) {
      await scrollTo(review, 'start', 12)
      await rec.point(tab, review.locator('.golden-review-list, .golden-review-header').first(), 500)
      rec.fact('gq_review', await review.innerText())
      reviewShown = true
    } else {
      // 보고 글의 질문 부분
      const q = tab.locator('.chat-messages .msg-assistant').last().locator('h1,h2,h3,h4,p,li,strong', { hasText: /골든|Golden/ }).first()
      if (await q.count()) { await scrollTo(q, 'start', 12); await rec.point(tab, q, 500); reviewShown = true }
      rec.fact('gq_review', '(golden-review-card 없음 — 보고 글의 질문 부분)')
    }
    await sleep(3500)
    rec.fact('quality_line', await tab.locator('[data-testid=build-report-quality]').last().innerText({ timeout: 2000 }).catch(() => '(없음)'))
    await rec.shot(tab, 'S08-review')
    const graphTab2 = tab.locator('.right-tab-btn', { hasText: '그래프' })
    if (!((await graphTab2.getAttribute('class').catch(() => '')) || '').includes('active')) await rec.click(tab, graphTab2)
    if (await schemaSel.count()) {
      const cur = await schemaSel.evaluate((s) => s.options[s.selectedIndex]?.text || '')
      await rec.point(tab, schemaSel)
      if (!cur.includes(NAME)) { await schemaSel.selectOption({ label: NAME }).catch(() => {}); await sleep(1500) }
    }
    if (await schemaMode.count() && !((await schemaMode.getAttribute('class')) || '').includes('active')) { await rec.click(tab, schemaMode); await sleep(1500) }
    await rec.click(tab, fit)
    await sleep(1200)
    const graphShown = await tab.locator('.right-panel-graph canvas, .right-panel-graph svg, .right-panel canvas').first().isVisible().catch(() => false)
    await rec.point(tab, tab.locator('.right-panel-graph, .right-panel canvas').first(), 600).catch(() => {})
    await sleep(3800)
    rec.fact('graph_panel', {
      shown: graphShown,
      schema_select: await schemaSel.evaluate((s) => s.options[s.selectedIndex]?.text || '').catch(() => ''),
      active_mode: await tab.locator('.right-panel .view-mode-btn.active').innerText({ timeout: 2000 }).catch(() => ''),
    })
    await rec.shot(tab, 'S08-graph')
    await chatBottom()
    await sleep(600)
    const p0 = Date.now()
    await send(PUBLISH, 60)
    await sleep(2500)
    rec.lapse()
    await turnOrFail('publish_turn', PUBLISH_WAIT)
    st = await collect('after-publish')
    if (!st.published || !st.published.length) { await sleep(5000); st = await collect('after-publish-2') }
    if (st.published && !st.published.length) {
      log('not published yet — second ask')
      await send(PUBLISH2, 30)
      await sleep(2500)
      await turnOrFail('publish_turn_2', PUBLISH_WAIT)
      st = await collect('after-publish-3')
    }
    rec.fact('publish_sec', Math.round((Date.now() - p0) / 1000))
    await chatBottom()
    await sleep(800)
    rec.real()
    await sleep(600)
    // 발행했다는 문장이 보이게 — 답의 끝(검수 카드)이 아니라 그 문장으로 올린다
    const lastMsg = tab.locator('.chat-messages .msg-assistant').last()
    let pubLine = lastMsg.locator('p, li').filter({ hasText: /발행했|발행되었|발행을 마쳤|발행 완료/ })
    pubLine = (await pubLine.count()) ? pubLine.first() : lastMsg.locator('p').first()
    let pubShown = false
    if (await pubLine.count()) {
      await scrollTo(pubLine, 'start', 60)
      await rec.point(tab, pubLine, 500)
      pubShown = true
      rec.fact('publish_line_shown', await pubLine.innerText().catch(() => ''))
    }
    await sleep(3600)
    const answer = await lastReply()
    rec.fact('publish_answer', answer.slice(0, 3000))
    rec.fact('published', st.published)
    rec.fact('published_source', st.published_source)
    rec.fact('board_note', st.board_note || null)
    rec.fact('final_state', st)
    rec.fact('S08_toasts', await toasts().catch(() => []))
    await rec.shot(tab, 'S08-published')
    await rec.end()
    rec.fact('wall_sec', Math.round((Date.now() - t0) / 1000))
    const fails = []
    if (!reviewShown) fails.push('질문 검수 결과가 화면에 없다')
    if (!graphShown) fails.push('그래프가 보이지 않는다')
    if (!/발행/.test(answer)) fails.push('발행했다는 답이 없다')
    if (!pubShown) fails.push('발행했다는 문장으로 화면을 올리지 못했다')
    if (!st.published) fails.push(`발행 여부를 API 로 확인하지 못했다: ${st.board_note || ''}`)
    else if (!st.published.length) fails.push('발행되지 않았다 (API)')
    rec.fact('S08_verify', { ok: !fails.length, fails })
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
