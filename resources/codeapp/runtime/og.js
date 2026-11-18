// Ontological Studio — 코드 앱 SDK. 에이전트가 만든 앱은 이것 하나로 온톨로지를 읽는다.
//
//   import { query, fetchClass, theme, onTheme, color } from '/apps/_runtime/og.js'
//   const rows = await query('MATCH (s:Supplier) RETURN s.name AS name LIMIT 10')
//   const logs = await fetchClass('AlarmEvent', { orderBy: '발생시각ms', descending: true })   // 가상 클래스
//
// query 는 읽기 전용 Cypher 다(쓰기 절은 서버가 거절한다). 노드는 속성 객체로 오고 `_labels`·`_id` 가
// 붙는다. 앱과 Studio 는 같은 origin 이라, 테마는 Studio 의 설정(localStorage 'os-theme')을 그대로 따른다.
//
// 값을 바꾸는 일은 온톨로지의 **액션**으로만 한다. act() 가 계획 → 사람의 승인 → 실행 → 결과 → 취소 창을 띄운다:
//
//   import { actions, act } from '/apps/_runtime/og.js'
//   const list = await actions('Shipment')                     // 이 클래스에 발행된 액션
//   const out = await act({ class: 'Shipment', action: 'expediteShipment', ids: ['SH-1001'], params: { reason: '…' } })
//   if (out.executed) reload()                                 // 창이 닫히면 돌아온다 — 바뀌었으면 다시 읽는다

const API = '/codeapps/api'

/** 읽기 전용 Cypher → 행 배열. 실패하면 엔진의 메시지로 Error 를 던진다. */
export async function query(cypher, params = {}) {
  const res = await fetch(`${API}/query`, {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify({ cypher, params }),
  })
  let out = {}
  try { out = await res.json() } catch { /* 본문 없음 */ }
  if (!res.ok || out.error) throw new Error(out.error || `HTTP ${res.status}`)
  return out.rows || []
}

/**
 * 가상 클래스(원천 테이블에 바인딩된 클래스 — 그래프에 인스턴스가 없어 query() 로는 0건)의 행 배열.
 * Studio 가 바인딩을 원천 SQL 로 바꿔 읽는다. 속성 이름은 온톨로지 속성(한글일 수 있다).
 *
 *   await fetchClass('AlarmEvent', { orderBy: '발생시각ms', descending: true, limit: 200 })   // 최근 200건
 *   await fetchClass('AlarmEvent', { filters: { 발생시각ms: { gte: Date.now() - 3600e3 } } })  // 범위: gte·gt·lte·lt
 *   await fetchClass('AlarmEvent', { groupBy: ['장비ID'] })    // 묶음마다 한 행 + 건수 `_count`
 */
export async function fetchClass(cls, { filters = {}, limit = 500, orderBy = '', descending = false, groupBy = [] } = {}) {
  const res = await fetch(`${API}/fetch`, {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify({ class: cls, filters, limit, order_by: orderBy, descending, group_by: groupBy }),
  })
  let out = {}
  try { out = await res.json() } catch { /* 본문 없음 */ }
  if (!res.ok || out.error) throw new Error(out.error || `HTTP ${res.status}`)
  return out.rows || []
}

/** 발행된 온톨로지의 클래스·속성·관계 (앱이 스스로 둘러볼 때). */
export async function schema() {
  const res = await fetch(`${API}/schema`)
  if (!res.ok) throw new Error(`HTTP ${res.status}`)
  return res.json()
}

function stored() {
  try { return localStorage.getItem('os-theme') } catch { return null }
}

/** 'light' | 'dark' — Studio 의 설정, 없으면 Studio 의 기본값(dark). */
export function theme() {
  const t = stored()
  return t === 'light' ? 'light' : 'dark'
}

const listeners = new Set()
function apply() {
  const t = theme()
  if (document.documentElement.dataset.theme !== t) {
    document.documentElement.dataset.theme = t
    for (const fn of listeners) { try { fn(t) } catch (e) { console.error(e) } }
  }
}

/** 테마가 바뀌면 불린다 — 차트처럼 색을 직접 칠한 것을 다시 그릴 때. 해제 함수를 돌려준다. */
export function onTheme(fn) {
  listeners.add(fn)
  return () => listeners.delete(fn)
}

/** og.css 의 색 토큰 값 (예: color('accent')). 캔버스 차트에 넘길 때 쓴다. */
export function color(name) {
  return getComputedStyle(document.documentElement).getPropertyValue(`--og-${name}`).trim()
}

apply()
window.addEventListener('storage', (e) => { if (e.key === 'os-theme') apply() })


// ── 액션 ─────────────────────────────────────────────────────────────
// 앱은 업무 시스템을 직접 부르지 않는다. Studio 의 액션 경로(채팅의 계획 카드와 같은 길)로만:
// 계획(dry-run — 대상마다 정책이 허용·거부) → 사람의 승인 → 실행 → 취소(보상, 역순).

async function call(path, init) {
  const res = await fetch(`${API}/act${path}`, init && { ...init, headers: { 'content-type': 'application/json' } })
  let out = {}
  try { out = await res.json() } catch { /* 본문 없음 */ }
  if (!res.ok) {
    const d = out.detail || out
    throw new Error((d && (d.message || d.error)) || out.error || `HTTP ${res.status}`)
  }
  return out
}
const post = (path, data) => call(path, { method: 'POST', body: JSON.stringify(data || {}) })

/** 발행된 액션 — 클래스를 주면 그 클래스 것만. 액션 실행기가 없으면 빈 배열. */
export async function actions(className) {
  try { return await call(`/actions${className ? `?class=${encodeURIComponent(className)}` : ''}`) } catch { return [] }
}

const STATUS = { planned: '계획됨', awaiting_approval: '승인 대기', approved: '승인됨', executed: '실행됨', expired: '만료', rejected: '거부',
  running: '실행 중', succeeded: '성공', partial: '일부 성공', failed: '실패', compensated: '취소됨(되돌림)', compensating: '되돌리는 중', skipped: '건너뜀' }
const esc = (v) => String(v ?? '').replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]))
const sleep = (ms) => new Promise((r) => setTimeout(r, ms))

/**
 * 액션 하나를 사람이 확인하며 실행하는 창을 띄운다.
 *   opts: { class, action, ids?: [대상 키 값…] | where?: [{prop, op, value}], params?: {…}, title? }
 *   ids 는 그 액션의 key_property 값이다(예: 선적 번호). 둘 다 없으면 정책이 모든 인스턴스를 거른다.
 * 창이 닫히면 { executed, cancelled, plan, run } 로 끝난다. 승인·실행·취소는 창의 버튼으로만 일어난다.
 */
export function act(opts) {
  return new Promise((resolve) => {
    const st = { plan: null, run: null, busy: false, error: '', action: null, params: { ...(opts.params || {}) } }
    const root = document.createElement('div')
    root.className = 'og-act'
    root.dataset.testid = 'og-act'
    document.body.appendChild(root)
    const done = () => { root.remove(); resolve({ executed: !!st.run, cancelled: !!(st.run && st.run.cancel), plan: st.plan, run: st.run }) }
    const fail = (e) => { st.error = e.message || String(e); st.busy = false; draw() }

    function paramForm() {
      const props = (st.action && st.action.parameters && st.action.parameters.properties) || {}
      const req = new Set((st.action && st.action.parameters && st.action.parameters.required) || [])
      const keys = Object.keys(props)
      if (!keys.length) return ''
      return `<div class="og-act-sec"><div class="og-act-label">입력</div>${keys.map((k) => `
        <label class="og-act-param"><span>${esc(props[k].description || k)}${req.has(k) ? ' <b>*</b>' : ''}</span>
        <input data-param="${esc(k)}" value="${esc(st.params[k] ?? '')}"></label>`).join('')}</div>`
    }
    function targetTable(p) {
      const rows = [...(p.allowed || []).map((t) => ['허용', t]), ...(p.denied || []).map((t) => ['거부', t])]
      if (!rows.length) return '<p class="og-act-dim">대상이 없습니다.</p>'
      return `<table class="og-act-table"><thead><tr><th>구분</th><th>대상</th><th>사유</th></tr></thead><tbody>${rows.map(([k, t]) =>
        `<tr class="${k === '거부' ? 'denied' : ''}"><td>${k}</td><td><code>${esc(t.key)}</code></td><td>${esc(t.reason || '')}</td></tr>`).join('')}</tbody></table>`
    }
    function runTable(r) {
      return `<table class="og-act-table"><thead><tr><th>대상</th><th>결과</th><th>단계</th></tr></thead><tbody>${(r.targets || []).map((t) =>
        `<tr class="${t.status === 'failed' ? 'denied' : ''}"><td><code>${esc(t.key)}</code></td><td>${esc(STATUS[t.status] || t.status)}</td><td>${(t.steps || []).map((s) =>
          `<span class="og-act-step s-${esc(s.status)}">${esc(s.name)} ${s.status === 'succeeded' ? '✓' : s.status === 'failed' ? '✗' : '·'}${s.compensation && s.compensation.status === 'succeeded' ? ' ↺' : ''}</span>`).join(' ')}</td></tr>`).join('')}</tbody></table>`
    }

    function draw() {
      const a = st.action, p = st.plan, r = st.run
      let body = `<div class="og-act-head"><b>${esc(opts.title || (a && a.description ? a.description.split(' — ')[0] : opts.action))}</b>
        <code>${esc(opts.class)}.${esc(opts.action)}</code><button class="og-act-x" data-do="close" title="닫기">×</button></div>`
      if (!p) {
        const scope = opts.ids && opts.ids.length ? `대상 ${opts.ids.length}건: ${opts.ids.map((x) => `<code>${esc(x)}</code>`).join(' ')}`
          : (opts.where && opts.where.length ? `조건: ${opts.where.map((w) => `<code>${esc(w.prop)} ${esc(w.op)} ${esc(w.value)}</code>`).join(' · ')}` : '조건 없음 — 정책이 대상마다 허용·거부를 정합니다')
        body += `<p class="og-act-dim">${a ? esc(a.description) : '액션을 불러오는 중…'}</p>${a && a.golden_command ? `<p class="og-act-gc"><em>Golden Command</em> “${esc(a.golden_command)}”</p>` : ''}<div class="og-act-sec">${scope}</div>${paramForm()}
          <div class="og-act-foot"><button data-do="close">닫기</button><button class="primary" data-do="plan" ${st.busy || !a ? 'disabled' : ''}>${st.busy ? '계획 세우는 중…' : '계획 세우기'}</button></div>`
      } else {
        body += `<div class="og-act-meta">실행 계획 · <b>${esc(STATUS[p.status] || p.status)}</b> · 허용 ${(p.allowed || []).length}건 · 거부 ${(p.denied || []).length}건${p.requires_approval ? ' · <b class="warn">사람 승인 필요</b>' : ''}</div>${targetTable(p)}`
        if (r) {
          body += `<div class="og-act-meta">실행 결과 · <b>${esc(STATUS[r.status] || r.status)}</b>${r.cancel ? ` · 취소함${r.cancel.reason ? ` (“${esc(r.cancel.reason)}”)` : ''}` : ''}</div>${runTable(r)}`
        }
        const canApprove = p.status === 'awaiting_approval'
        const canRun = !r && (p.allowed || []).length && (p.status === 'approved' || (p.status === 'planned' && !p.requires_approval))
        const canCancel = r && !r.cancel && ['succeeded', 'partial'].includes(r.status)
        body += '<div class="og-act-foot">'
        if (canApprove) body += `<input class="og-act-note" data-note placeholder="승인 메모 (선택)"><button class="primary" data-do="approve" ${st.busy ? 'disabled' : ''}>승인</button>`
        if (canRun) body += `<button class="primary" data-do="execute" ${st.busy ? 'disabled' : ''}>실행 (${p.allowed.length}건)</button>`
        if (canCancel) body += `<input class="og-act-note" data-reason placeholder="취소 사유 (선택)"><button class="danger" data-do="cancel" ${st.busy ? 'disabled' : ''}>취소 (되돌리기)</button>`
        body += '<button data-do="close">닫기</button></div>'
      }
      if (st.error) body += `<p class="og-act-err">${esc(st.error)}</p>`
      root.innerHTML = `<div class="og-act-card">${body}</div>`
    }

    async function poll() {
      while (st.run && ['running', 'compensating'].includes(st.run.status)) {
        await sleep(1200)
        st.run = await call(`/runs/${encodeURIComponent(st.run.id)}`)
        draw()
      }
      if (st.plan) { st.plan = await call(`/plans/${encodeURIComponent(st.plan.id)}`).catch(() => st.plan); draw() }
    }

    root.addEventListener('input', (e) => { const k = e.target.dataset && e.target.dataset.param; if (k) st.params[k] = e.target.value })
    root.addEventListener('click', async (e) => {
      if (e.target === root) return done()
      const what = e.target.dataset && e.target.dataset.do
      if (!what) return
      if (what === 'close') return done()
      // 입력란 값은 다시 그리기 전에 읽는다
      const note = (root.querySelector('[data-note]') || {}).value || ''
      const reason = (root.querySelector('[data-reason]') || {}).value || ''
      st.busy = true; st.error = ''; draw()
      try {
        if (what === 'plan') {
          const body = { class: opts.class, action: opts.action, params: st.params }
          st.plan = opts.ids && opts.ids.length ? await post('/plans/by-ids', { ...body, ids: opts.ids }) : await post('/plans', { ...body, where: opts.where || [] })
        } else if (what === 'approve') {
          st.plan = await post(`/plans/${encodeURIComponent(st.plan.id)}/approve`, { note })
        } else if (what === 'execute') {
          st.run = await post(`/plans/${encodeURIComponent(st.plan.id)}/execute`)
          st.busy = false; draw(); await poll()
        } else if (what === 'cancel') {
          st.run = await post(`/runs/${encodeURIComponent(st.run.id)}/compensate`, { reason })
          st.busy = false; draw(); await poll()
        }
        st.busy = false; draw()
      } catch (err) { fail(err) }
    })

    draw()
    actions(opts.class).then((list) => {
      st.action = list.find((x) => x.action === opts.action) || null
      if (!st.action) st.error = `액션 ${opts.class}.${opts.action} 이 없거나 쓸 권한이 없습니다.`
      draw()
    })
  })
}
