// 촬영 묶음 studio-use — S09 질의 (홈 카드 「질의·액션」).
//   DEMO_USER_DATA=~/.local/share/ontological-demo/hazmat-law/studio bash run.sh rec-studio-use.js [--probe]
// 전제: studio.before-studio-use (온톨로지 발행됨, 질의 대화 없음).
// 화면 밖 준비: 탭을 한 번 열어 새 대화를 만들고(.sidebar-new) 사이드바를 닫은 뒤, 탭을 닫고 녹화를 시작한다 —
//   녹화에서는 홈 → 카드 클릭이 보이고, 다시 열린 탭은 그 (빈) 대화로 열린다. 그렇지 않으면 대화 만들기를 cut 으로 버린다.
// --probe : 준비까지만 하고 화면을 찍어 capture/_probe-use/ 에 남긴다(녹화·전송 없음).
'use strict'
const path = require('path')
const fs = require('fs')
const { Rec, sleep, log } = require('./lib')

const NAME = '위험물 관리 법률'
const QUESTION = '옥외저장소에 지정수량의 100배 이상을 저장하면 어떤 의무가 생기고, 근거 조문은 뭐야?'
const PROBE = process.argv.includes('--probe')
const TURN_WAIT = 15 * 60000

;(async () => {
  const rec = new Rec(PROBE ? '_probe-use' : 'studio-use')
  let tab = null
  let page = null
  const t0 = Date.now()
  try {
    const { app, shell } = await rec.launchStudio(process.env.DEMO_USER_DATA)
    page = shell
    await rec.until('프로젝트 홈', async () => (await shell.locator('#hello-proj').innerText().catch(() => '')).includes(NAME)
      && (await shell.locator('#status .status-row:first-child .dot.ok').count()) > 0, 300000, 1000)
    if (await shell.evaluate(() => document.documentElement.dataset.theme) !== 'dark') await shell.locator('#btn-theme').click().catch(() => {})
    await sleep(1500)

    const api = (u, opt) => tab.evaluate(([u, opt]) => fetch(u, opt).then((r) => r.json()).catch((e) => ({ __error: String(e) })), [u, opt || null])
    const toasts = () => tab.evaluate(() => [...document.querySelectorAll('[class*=toast], [role=alert]')].filter((e) => e.offsetParent).map((e) => e.innerText.trim()).filter(Boolean))
    const busy = async () => (await tab.locator('.btn-stop').count().catch(() => 0)) > 0
    const replies = () => tab.evaluate(() => [...document.querySelectorAll('.msg-assistant')].filter((m) => !m.querySelector('.typing')).map((m) => m.innerText))
    const lastReply = async () => (await replies()).pop() || ''

    // 새 프로젝트의 질의 화면에는 대화가 없다(세션 default) — 카드를 연 뒤 새 대화를 만드는 조작은 cut 으로 버린다.
    const newSession = async () => {
      if (!(await tab.locator('.sidebar-new').isVisible().catch(() => false))) {
        if (await tab.locator('.sidebar-rehandle').isVisible().catch(() => false)) await tab.locator('.sidebar-rehandle').click()
        else await tab.getByText('워크스페이스').first().click().catch(() => {})
        await sleep(900)
      }
      await tab.locator('.sidebar-new').click()
      await sleep(1200)
      await tab.locator('.sidebar-toggle').click().catch(() => {})
      await sleep(1200)
    }
    if (PROBE) {
      tab = await rec.openCard('질의·액션', 'view=act', { show: false })
      page = tab
      await rec.until('질의 화면', () => tab.locator('textarea').last().isVisible(), 60000)
      await sleep(1500)
      await newSession()
      await rec.shot(tab, 'setup')
      log('probe', JSON.stringify((await api('/api/sessions')).sessions))
      return
    }

    // ─────────────────── S09 질의 ───────────────────
    await rec.startVideo()
    await sleep(1200)
    rec.scene('S09', '질의')
    await sleep(1000)
    tab = await rec.openCard('질의·액션', 'view=act')
    page = tab
    await rec.until('질의 화면', () => tab.locator('textarea').last().isVisible(), 60000)
    await sleep(1200)
    rec.cut()
    rec.fact('sessions_before', (await api('/api/sessions')).sessions || null)
    await rec.hideCursor(tab, true)
    await newSession()
    const sess = (await api('/api/sessions')).sessions || []
    rec.fact('sessions_after_new', sess)
    const actSess = sess.find((x) => x.mode === 'act')
    if (!actSess) await rec.fail(tab, '새 질의 대화가 만들어지지 않았다')
    rec.fact('session_id', actSess.id)
    await rec.hideCursor(tab, false)
    await sleep(500)
    rec.uncut()
    await sleep(800)
    const ta = tab.locator('textarea').last()
    await rec.type(tab, ta, QUESTION, { delay: 70 })
    await sleep(600)
    await rec.click(tab, tab.locator('.btn-send'))
    const q0 = Date.now()
    await sleep(2500)
    rec.lapse()
    let idle = 0
    while (Date.now() - q0 < TURN_WAIT) {
      await tab.evaluate(() => { const c = document.querySelector('.chat-messages'); if (c) c.scrollTop = c.scrollHeight }).catch(() => {})
      if (await busy()) idle = 0; else if (++idle >= 3) break
      await sleep(1500)
    }
    const askSec = Math.round((Date.now() - q0) / 1000)
    rec.fact('ask_sec', askSec)
    if (await busy()) await rec.fail(tab, `질의: ${TURN_WAIT / 60000}분 안에 답이 끝나지 않았다`)
    await sleep(800)
    // 답의 처음으로 (실속도 전에)
    const msg = tab.locator('.msg-assistant').last()
    const scroller = async () => msg.evaluate((el) => {
      let p = el.parentElement
      while (p && !(p.scrollHeight > p.clientHeight + 4 && /(auto|scroll)/.test(getComputedStyle(p).overflowY))) p = p.parentElement
      if (!p) return null
      const r = el.getBoundingClientRect(), pr = p.getBoundingClientRect()
      return { start: p.scrollTop + r.top - pr.top - 12, end: p.scrollTop + r.bottom - pr.bottom + 12, view: p.clientHeight }
    })
    const scrollChat = (top, ms) => msg.evaluate((el, [top, ms]) => new Promise((res) => {
      let p = el.parentElement
      while (p && !(p.scrollHeight > p.clientHeight + 4 && /(auto|scroll)/.test(getComputedStyle(p).overflowY))) p = p.parentElement
      if (!p) return res()
      const from = p.scrollTop, d = top - from, t0 = performance.now()
      const step = (now) => { const k = Math.min(1, (now - t0) / ms); p.scrollTop = from + d * (k < 0.5 ? 2 * k * k : 1 - Math.pow(-2 * k + 2, 2) / 2); if (k < 1) requestAnimationFrame(step); else res() }
      requestAnimationFrame(step)
    }), [top, ms])
    const pos = await scroller()
    if (pos) await scrollChat(Math.max(0, pos.start), 400)
    await sleep(500)
    rec.real()
    await sleep(1500)
    const answer = await lastReply()
    rec.fact('answer', answer.slice(0, 6000))
    rec.fact('answer_len', answer.length)
    // 도구 활동 요약(있으면)
    rec.fact('tool_activity', await tab.evaluate(() => {
      const m = [...document.querySelectorAll('.msg-assistant')].pop()
      if (!m) return null
      const t = [...m.querySelectorAll('[class*=tool], [class*=activity], details summary')].map((e) => e.innerText.trim()).filter(Boolean)
      return t.slice(0, 20)
    }).catch(() => null))
    await rec.point(tab, msg, 500).catch(() => {})
    // 끝까지 천천히: 남은 높이에 비례 (8~10초)
    const p2 = await scroller()
    if (p2 && p2.end > p2.start + 20) {
      const dist = p2.end - Math.max(0, p2.start)
      const ms = Math.max(6000, Math.min(10000, dist * 9))
      rec.fact('answer_scroll', { px: Math.round(dist), ms })
      await scrollChat(p2.end, ms)
    } else {
      rec.fact('answer_scroll', { px: 0, note: '답이 한 화면에 다 보인다' })
      await sleep(6000)
    }
    await sleep(1500)
    // 오른쪽 그래프 패널
    const graph = await tab.evaluate(() => {
      const r = document.querySelector('.right-panel')
      if (!r) return null
      const b = r.getBoundingClientRect()
      return { w: Math.round(b.width), visible: b.width > 50 && !!r.offsetParent, canvas: !!r.querySelector('canvas'), head: r.innerText.slice(0, 200) }
    }).catch(() => null)
    rec.fact('graph_panel', graph)
    if (graph && graph.visible && graph.canvas) {
      await rec.point(tab, tab.locator('.right-panel canvas').first(), 600).catch(() => {})
      await sleep(2500)
    } else await sleep(1500)
    rec.fact('S09_toasts', await toasts())
    await rec.shot(tab, 'S09-end')
    rec.fact('sessions_after', (await api('/api/sessions')).sessions || null)
    await rec.end()
    rec.fact('wall_sec', Math.round((Date.now() - t0) / 1000))

    // 검증
    const fails = []
    if (answer.trim().length < 40) fails.push('답이 비었다')
    const laws = ['위험물안전관리법 시행규칙', '위험물안전관리법 시행령', '위험물안전관리법']
    const hits = new Set()
    let rest = answer
    for (const l of laws) { if (rest.includes(l)) { hits.add(l); rest = rest.split(l).join('') } }
    // 「시행령 제N조」「시행규칙 제N조」처럼 법 이름을 줄여 쓴 경우
    if (/시행령\s*(\)|」)?\s*제\s*\d+\s*조/.test(answer)) hits.add('시행령(약칭)')
    if (/시행규칙\s*(\)|」)?\s*제\s*\d+\s*조/.test(answer)) hits.add('시행규칙(약칭)')
    if (/(법|법률)\s*(\)|」)?\s*제\s*\d+\s*조/.test(answer)) hits.add('법(약칭)')
    const arts = answer.match(/제\s*\d+\s*조(의\s*\d+)?/g) || []
    rec.fact('verify_laws', [...hits])
    rec.fact('verify_articles', [...new Set(arts.map((a) => a.replace(/\s+/g, '')))])
    const kinds = new Set([...hits].map((h) => (h.includes('시행규칙') ? '규칙' : h.includes('시행령') ? '령' : '법')))
    if (kinds.size < 2) fails.push(`서로 다른 법령의 조문이 둘 이상 없다: ${[...hits].join(',')}`)
    if (arts.length < 2) fails.push('조문 번호가 둘 미만')
    rec.fact('S09_verify', { ok: !fails.length, fails })
    if (fails.length) await rec.fail(tab, fails.join(' / '))
    log('done')
  } catch (e) {
    console.error(e)
    if (page) await rec.fail(page, String(e.message || e)).catch(() => {})
    process.exitCode = 1
  } finally {
    // 앱이 「all stopped」 뒤에도 끝나지 않는 일이 있었다 — 90초 기다린 뒤 이 프로세스를 끝낸다(Playwright 가 띄운 Electron 을 함께 거둔다)
    const done = await Promise.race([rec.close().then(() => true), sleep(90000).then(() => false)])
    if (!done) log('app.close() 가 90초 안에 끝나지 않았다 — 종료')
    process.exit(process.exitCode || 0)
  }
})()
