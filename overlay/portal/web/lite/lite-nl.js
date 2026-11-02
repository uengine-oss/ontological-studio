// Ontological Studio: natural language in the portal's query box.
//
// When the box holds words rather than Cypher (or ✨ is pressed), the question goes to the app
// (preload: liteShell.nl2cypher → main → the CLI agent through cliagents). The Cypher that comes
// back — already tried on the selected graph — replaces the question and runs the portal's own way.
// A query that would change data is put in the box but not run. In server mode (src/server)
// the same question goes to POST /lite/nl2cypher on the portal's listener. Elsewhere (the portal
// opened on its own) nothing here is active and the portal is unchanged.
(async () => {
  let shell = window.liteShell
  if (!shell || typeof shell.nl2cypher !== 'function') {
    try {
      const r = await fetch('/lite/nl2cypher', { cache: 'no-store' })
      if (!r.ok || !(await r.json()).nl2cypher) return
    } catch { return }
    shell = {
      async nl2cypher(question, graph) {
        const r = await fetch('/lite/nl2cypher', { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ question, graph }) })
        const j = await r.json().catch(() => ({}))
        if (!r.ok) throw new Error(j.error || `HTTP ${r.status}`)
        return j
      },
    }
  }
  const $ = (s) => document.querySelector(s)
  const editor = $('#editor'), runBtn = $('#run-btn'), wrap = $('#editor-wrap')
  if (!editor || !runBtn || !wrap) return

  // Cypher (and the portal's :commands) start with one of these; anything else is a question.
  const KEYWORDS = /^(MATCH|OPTIONAL|RETURN|WITH|UNWIND|CALL|CREATE|MERGE|DELETE|DETACH|SET|REMOVE|SHOW|DROP|EXPLAIN|PROFILE|USE|FOREACH|LOAD|REFRESH|ALTER|GRANT|REVOKE|UNION)\b/i
  const isQuestion = (text) => {
    const t = text.replace(/^\s*(\/\/[^\n]*\n\s*)*/, '').trim()
    return !!t && !t.startsWith(':') && !t.startsWith('(') && !KEYWORDS.test(t)
  }

  editor.placeholder = 'MATCH (n) RETURN n LIMIT 25   — 또는 자연어로: "3일 넘게 늦은 선적은 어느 협력사 건이야?"   ⌘/Ctrl + Enter'
  const ai = document.createElement('button')
  ai.id = 'nl-btn'; ai.className = 'ghost'; ai.type = 'button'
  ai.title = '자연어로 묻기 — CLI 에이전트가 Cypher 로 바꿔 실행합니다 (⇧ + ⌘/Ctrl + Enter)'
  ai.innerHTML = '<svg viewBox="0 0 24 24"><path d="M12 3l1.8 4.7L18.5 9.5l-4.7 1.8L12 16l-1.8-4.7L5.5 9.5l4.7-1.8z"/><path d="M19 15l.8 2.2L22 18l-2.2.8L19 21l-.8-2.2L16 18l2.2-.8z"/></svg>'
  runBtn.parentNode.insertBefore(ai, runBtn)
  const bar = document.createElement('div')
  bar.id = 'nl-bar'; bar.className = 'hidden'
  wrap.insertAdjacentElement('afterend', bar)

  const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c])
  const say = (html, kind = '') => { bar.className = kind; bar.innerHTML = html }
  let busy = false, bypass = false

  async function translate() {
    const question = editor.value.trim()
    const graph = ($('#graph-select') || {}).value || 'default'
    if (!question || busy) return
    busy = true; ai.disabled = runBtn.disabled = true; wrap.classList.add('nl-busy')
    say(`<span class="nl-spin"></span> 에이전트가 <b>${esc(graph)}</b> 그래프의 스키마를 보고 Cypher 로 바꾸는 중… <span class="nl-q">${esc(question)}</span>`, 'busy')
    try {
      const r = await shell.nl2cypher(question, graph)
      editor.value = r.cypher
      editor.dispatchEvent(new Event('input'))
      const meta = `${esc(r.agent)} · ${(r.ms / 1000).toFixed(1)} s${r.repaired ? ' · 한 번 고침' : ''}`
      if (r.error) {
        say(`<b>그래프에서 실패하는 Cypher 입니다</b> — 고쳐서 실행하세요. <span class="nl-q">${esc(question)}</span><span class="nl-meta">${meta}</span><div class="nl-err">${esc(r.error)}</div>`, 'bad')
      } else if (r.write) {
        say(`<b>데이터를 바꾸는 문장이라 실행하지 않았습니다.</b> 확인한 뒤 ▶ 로 실행하세요. <span class="nl-q">${esc(question)}</span><span class="nl-meta">${meta}</span>`, 'warn')
      } else {
        say(`<span class="nl-tag">자연어</span><span class="nl-q">${esc(question)}</span>${r.note ? `<span class="nl-note">${esc(r.note)}</span>` : ''}<span class="nl-meta">${meta}${r.checked ? ' · 그래프에서 확인됨' : ''}</span>`, 'ok')
        bypass = true
        runBtn.disabled = false
        runBtn.click()
      }
    } catch (e) {
      say(`<b>바꾸지 못했습니다.</b> ${esc(String(e.message || e).replace(/^Error invoking remote method '[^']+': (Error: )?/, ''))}`, 'bad')
    } finally {
      busy = false; ai.disabled = runBtn.disabled = false; wrap.classList.remove('nl-busy')
    }
  }

  // ahead of the portal's own handlers (capture phase)
  runBtn.addEventListener('click', (e) => {
    if (bypass) { bypass = false; return }
    if (isQuestion(editor.value)) { e.preventDefault(); e.stopImmediatePropagation(); translate() }
  }, true)
  editor.addEventListener('keydown', (e) => {
    if (e.key !== 'Enter' || !(e.metaKey || e.ctrlKey)) return
    if (e.shiftKey || isQuestion(editor.value)) { e.preventDefault(); e.stopImmediatePropagation(); translate() }
  }, true)
  ai.addEventListener('click', () => translate())
})()
