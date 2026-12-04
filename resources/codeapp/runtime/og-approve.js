// Ontological Studio — 액션 승인 창. 코드 앱의 og.js act() 가 부탁하면 **앱이 아니라 앱을 띄운 화면**이 그린다:
// Studio 의 코드 앱 화면(CodeAppView), Ontologic Platform 의 앱 화면, 또는 앱만 따로 열었을 때의 승인 팝업
// /apps/_approve/ (og-approve-page.js). 그래서 앱 코드는 이 창의 버튼을 누르거나 흉내 낼 수 없고, 승인·실행·취소
// 요청은 그 화면의 출처(Studio: Origin 이 Studio, Platform: 로그인 쿠키)로만 서버에 간다.
//
//   const { openApproval } = await import('/apps/_runtime/og-approve.js')
//   const result = await openApproval(request, { api: '/codeapps/api', theme: 'dark' })   // { executed, cancelled, plan, run }
//
//   request: { class, action, ids?, where?, params?, title? } — 계획을 세워 승인·실행
//            { plan: 계획 id, title? }                          — Agent 가 세운 계획을 열어 승인·실행
//   api:     act 경로의 바탕 — Studio '/codeapps/api', Platform '/apps/<온톨로지>/api'(쿠키 경로)
//
// 대화 에이전트가 세운 계획(작성자 ogp-agent:…)은 Platform 이 승인하지 않는다 — 창이 같은 내용을 보는 사람 이름으로 다시 계획한다.

const STATUS = { planned: '계획됨', awaiting_approval: '승인 대기', approved: '승인됨', executed: '실행됨', expired: '만료', rejected: '거부',
  running: '실행 중', succeeded: '성공', partial: '일부 성공', failed: '실패', compensated: '취소됨(되돌림)', compensating: '되돌리는 중', skipped: '건너뜀' }
const esc = (v) => String(v ?? '').replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]))
const sleep = (ms) => new Promise((r) => setTimeout(r, ms))
const isAgentPlan = (p) => String((p && p.actor_sub) || '').startsWith('ogp-agent:')

// og.css 를 그림자 DOM 안에서 쓴다 — :root 의 색 토큰을 창 자신(:host)에 걸어 화면의 스타일과 섞이지 않게
let cssText = null
async function css() {
  if (cssText == null) {
    try { cssText = (await (await fetch(new URL('og.css', import.meta.url))).text()).replace(/:root/g, ':host') } catch { cssText = '' }
  }
  return cssText
}

export async function openApproval(request, { api, theme = 'dark' } = {}) {
  const opts = { ...(request || {}) }
  const style = await css()

  async function call(path, init) {
    const res = await fetch(`${api}/act${path}`, init && { ...init, headers: { 'content-type': 'application/json' } })
    let out = {}
    try { out = await res.json() } catch { /* 본문 없음 */ }
    if (!res.ok) {
      const d = out.detail || out
      const msg = (d && (d.message || (typeof d.error === 'string' ? d.error : d.error && d.error.message))) || `HTTP ${res.status}`
      throw Object.assign(new Error(msg), { code: out.code || (d && d.code) || (d && d.error && d.error.code) })
    }
    return out
  }
  const post = (path, data) => call(path, { method: 'POST', body: JSON.stringify(data || {}) })

  return new Promise((resolve) => {
    const st = { plan: null, run: null, busy: false, error: '', note: '', action: null, params: { ...(opts.params || {}) } }
    const holder = document.createElement('div')
    holder.dataset.testid = 'og-approve'
    holder.dataset.theme = theme === 'light' ? 'light' : 'dark'
    document.body.appendChild(holder)
    const shadow = holder.attachShadow({ mode: 'open' })
    shadow.innerHTML = `<style>${style}</style><div class="og-act" data-testid="og-act"></div>`
    const root = shadow.querySelector('.og-act')
    const done = () => { holder.remove(); resolve({ executed: !!st.run, cancelled: !!(st.run && st.run.cancel), plan: st.plan, run: st.run }) }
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
    function paramList(p) {
      const e = Object.entries(p.params || {})
      return e.length ? `<div class="og-act-sec">입력: ${e.map(([k, v]) => `<code>${esc(k)} = ${esc(v)}</code>`).join(' ')}</div>` : ''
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
      let body = `<div class="og-act-head"><b>${esc(opts.title || (a && a.description ? a.description.split(' — ')[0] : opts.action || '액션 계획'))}</b>
        <code>${esc(opts.class || '')}.${esc(opts.action || '')}</code><button class="og-act-x" data-do="close" title="닫기">×</button></div>`
      if (!p) {
        const scope = opts.ids && opts.ids.length ? `대상 ${opts.ids.length}건: ${opts.ids.map((x) => `<code>${esc(x)}</code>`).join(' ')}`
          : (opts.where && opts.where.length ? `조건: ${opts.where.map((w) => `<code>${esc(w.prop)} ${esc(w.op)} ${esc(w.value)}</code>`).join(' · ')}` : '조건 없음 — 정책이 대상마다 허용·거부를 정합니다')
        body += `<p class="og-act-dim">${a ? esc(a.description) : opts.plan ? '계획을 불러오는 중…' : '액션을 불러오는 중…'}</p>${a && a.golden_command ? `<p class="og-act-gc"><em>Golden Command</em> “${esc(a.golden_command)}”</p>` : ''}${opts.plan ? '' : `<div class="og-act-sec">${scope}</div>${paramForm()}`}
          <div class="og-act-foot"><button data-do="close">닫기</button>${opts.plan ? '' : `<button class="primary" data-do="plan" ${st.busy || !a ? 'disabled' : ''}>${st.busy ? '계획 세우는 중…' : '계획 세우기'}</button>`}</div>`
      } else {
        const agent = isAgentPlan(p)
        body += `<div class="og-act-meta">실행 계획 · <b>${esc(STATUS[p.status] || p.status)}</b> · 허용 ${(p.allowed || []).length}건 · 거부 ${(p.denied || []).length}건${p.requires_approval ? ' · <b class="warn">사람 승인 필요</b>' : ''}</div>${paramList(p)}${targetTable(p)}`
        if (r) {
          body += `<div class="og-act-meta">실행 결과 · <b>${esc(STATUS[r.status] || r.status)}</b>${r.cancel ? ` · 취소함${r.cancel.reason ? ` (“${esc(r.cancel.reason)}”)` : ''}` : ''}</div>${runTable(r)}`
        }
        const canApprove = !agent && p.status === 'awaiting_approval'
        const canRun = !agent && !r && (p.allowed || []).length && (p.status === 'approved' || (p.status === 'planned' && !p.requires_approval))
        const canCancel = r && !r.cancel && ['succeeded', 'partial'].includes(r.status)
        if (agent) body += '<p class="og-act-dim">Agent 가 제안한 계획입니다. 실행하려면 내 이름으로 다시 계획하세요 — 정책을 내 권한으로 다시 평가합니다.</p>'
        body += '<div class="og-act-foot">'
        if (agent && !r) body += `<button class="primary" data-do="replan" ${st.busy ? 'disabled' : ''}>내 이름으로 계획</button>`
        if (canApprove) body += `<input class="og-act-note" data-note placeholder="승인 메모 (선택)" value="${esc(st.note)}"><button class="primary" data-do="approve" ${st.busy ? 'disabled' : ''}>승인</button>`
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

    async function replan() {
      const p = st.plan
      const ids = [...(p.allowed || []), ...(p.denied || [])].map((t) => t.key)
      st.plan = await post('/plans/by-ids', { class: opts.class, action: opts.action, ids, params: p.params || {} })
    }

    root.addEventListener('input', (e) => {
      const k = e.target.dataset && e.target.dataset.param
      if (k) st.params[k] = e.target.value
      if (e.target.dataset && 'note' in e.target.dataset) st.note = e.target.value
    })
    root.addEventListener('click', async (e) => {
      if (e.target === root) return done()
      const what = e.target.dataset && e.target.dataset.do
      if (!what) return
      if (what === 'close') return done()
      // 입력란 값은 다시 그리기 전에 읽는다
      const reason = (root.querySelector('[data-reason]') || {}).value || ''
      st.busy = true; st.error = ''; draw()
      try {
        if (what === 'plan') {
          const body = { class: opts.class, action: opts.action, params: st.params }
          st.plan = opts.ids && opts.ids.length ? await post('/plans/by-ids', { ...body, ids: opts.ids }) : await post('/plans', { ...body, where: opts.where || [] })
        } else if (what === 'replan') {
          await replan()
        } else if (what === 'approve') {
          st.plan = await post(`/plans/${encodeURIComponent(st.plan.id)}/approve`, { note: st.note })
        } else if (what === 'execute') {
          st.run = await post(`/plans/${encodeURIComponent(st.plan.id)}/execute`)
          st.busy = false; draw(); await poll()
        } else if (what === 'cancel') {
          st.run = await post(`/runs/${encodeURIComponent(st.run.id)}/compensate`, { reason })
          st.busy = false; draw(); await poll()
        }
        st.busy = false; draw()
      } catch (err) {
        // 승인 직전에 작성자가 에이전트로 밝혀진 계획(오래된 응답에는 actor_sub 가 없다) — 내 이름으로 다시 세운다
        if (err.code === 'agent_plan' && st.plan) {
          st.plan = { ...st.plan, actor_sub: 'ogp-agent:' }
          st.busy = false; st.error = ''; draw(); return
        }
        fail(err)
      }
    })

    draw()
    if (opts.plan) { // Agent 가 세운 계획 — 계획을 읽어 클래스·액션을 채운다
      call(`/plans/${encodeURIComponent(opts.plan)}`).then((p) => {
        st.plan = p
        opts.class = opts.class || p.class || p.class_name || ''
        opts.action = opts.action || p.action || p.action_name || ''
        draw()
      }).catch(fail)
      return
    }
    call(`/actions${opts.class ? `?class=${encodeURIComponent(opts.class)}` : ''}`).then((list) => {
      st.action = (list || []).find((x) => x.action === opts.action) || null
      if (!st.action) st.error = `액션 ${opts.class}.${opts.action} 이 없거나 쓸 권한이 없습니다.`
      draw()
    }).catch(fail)
  })
}
