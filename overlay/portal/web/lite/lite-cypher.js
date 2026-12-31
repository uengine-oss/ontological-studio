// Ontological Studio: Cypher assist for the portal's query box — syntax colours and completion
// from the selected graph's schema (/api/schema, the portal's own API), like Neo4j Browser.
//
//   (n:       node labels               [r:      relationship types
//   n.        properties of n's label   word     keywords · functions Ontological has · variables
//   ↑↓ choose · Tab/Enter accept · Esc close · Ctrl+Space open
// The textarea stays the portal's: colours are a <pre> mirrored underneath, so its own handlers
// (history, ⌘Enter, autosize) keep working. Works in a browser too.
(() => {
  const $ = (s) => document.querySelector(s)
  const editor = $('#editor'), wrap = $('#editor-wrap'), graphSel = $('#graph-select')
  if (!editor || !wrap) return

  const KEYWORDS = ['MATCH', 'OPTIONAL MATCH', 'WHERE', 'RETURN', 'WITH', 'ORDER BY', 'SKIP', 'LIMIT', 'UNWIND', 'AS',
    'DISTINCT', 'AND', 'OR', 'NOT', 'XOR', 'IN', 'IS NULL', 'IS NOT NULL', 'STARTS WITH', 'ENDS WITH', 'CONTAINS',
    'ASC', 'DESC', 'CREATE', 'MERGE', 'SET', 'DELETE', 'DETACH DELETE', 'REMOVE', 'CALL', 'UNION', 'EXISTS',
    'SHOW DATASOURCES', 'SHOW TABLES FROM', 'SHOW VIRTUAL NODES', 'SHOW VIRTUAL RELATIONSHIPS', 'CREATE VIRTUAL NODE',
    'CREATE VIRTUAL RELATIONSHIP', 'TRUE', 'FALSE', 'NULL']
  // what Ontological's engine accepts (engine/src/cypher/compile.rs)
  const FUNCTIONS = ['count', 'sum', 'avg', 'min', 'max', 'collect', 'id', 'elementId', 'labels', 'type', 'length', 'size',
    'toUpper', 'toLower', 'trim', 'substring', 'replace', 'split', 'coalesce', 'abs', 'ceil', 'floor', 'round', 'sqrt',
    'rand', 'toString', 'toInteger', 'toFloat', 'timestamp', 'datetime', 'exists', 'keys']
  const HL_WORDS = new Set(['MATCH', 'OPTIONAL', 'WHERE', 'RETURN', 'WITH', 'ORDER', 'BY', 'SKIP', 'LIMIT', 'UNWIND', 'AS',
    'DISTINCT', 'AND', 'OR', 'NOT', 'XOR', 'IN', 'IS', 'NULL', 'STARTS', 'ENDS', 'CONTAINS', 'ASC', 'DESC', 'CREATE',
    'MERGE', 'SET', 'DELETE', 'DETACH', 'REMOVE', 'CALL', 'YIELD', 'UNION', 'ALL', 'EXISTS', 'TRUE', 'FALSE', 'SHOW',
    'DATASOURCES', 'DATASOURCE', 'TABLES', 'FROM', 'VIRTUAL', 'NODE', 'NODES', 'RELATIONSHIP', 'RELATIONSHIPS', 'KEY',
    'PROPERTIES', 'TO', 'DROP', 'REFRESH', 'EXPLAIN', 'PROFILE', 'CASE', 'WHEN', 'THEN', 'ELSE', 'END'])

  let schema = { labels: [], rels: [], props: {}, allProps: [] }
  async function loadSchema() {
    const g = graphSel && graphSel.value
    if (!g) return
    try {
      const r = await fetch(`/api/schema?graph=${encodeURIComponent(g)}`)
      const s = (await r.json()).schema || {}
      const visible = (n) => n && !n.startsWith('_')
      const props = {}
      for (const t of s.entity_types || []) if (visible(t.name)) props[t.name] = (t.properties || []).map((p) => ({ name: p.name, type: p.type })).filter((p) => visible(p.name))
      const rels = (s.relation_types || s.relationship_types || []).filter((r) => visible(r.name))
      for (const r of rels) props[r.name] = (r.properties || []).map((p) => ({ name: p.name, type: p.type }))
      schema = {
        labels: Object.keys(props).filter((k) => (s.entity_types || []).some((t) => t.name === k)).sort(),
        rels: rels.map((r) => r.name).sort(),
        props,
        allProps: [...new Set(Object.values(props).flat().map((p) => p.name))].sort(),
      }
    } catch { /* completion just has less to offer */ }
  }
  if (graphSel) graphSel.addEventListener('change', loadSchema)
  setTimeout(loadSchema, 600) // after the portal has filled the graph list

  // Virtual nodes and relationships are made from an ontology in the background (src/main/fabric-virtual.js):
  // until then a query over one finds nothing, which looks like an answer. Said here while it goes on.
  // Server mode only (/lite/mapped-nodes, src/server); the desktop says it in the tab strip.
  const work = document.createElement('div')
  work.id = 'work-bar'; work.hidden = true; work.setAttribute('role', 'status')
  wrap.insertAdjacentElement('afterend', work)
  let making = false
  async function watchWork() {
    let r = null
    if (!document.hidden) {
      try {
        const res = await fetch('/lite/mapped-nodes', { cache: 'no-store' })
        if (res.status === 404) return // the portal on its own
        r = await res.json()
      } catch { /* asked again */ }
    }
    if (r) {
      const w = r.working, stopped = (r.failed || []).join(', ')
      work.className = !w && stopped ? 'warn' : ''
      if (w) work.innerHTML = `<b>가상 노드·관계 생성 중 ${w.done} / ${w.total}</b><progress max="${w.total}" value="${w.done}"></progress><span>${esc(w.name)}</span><span>아직 생성되지 않은 관계는 조회 결과가 0건으로 표시될 수 있습니다.</span>`
      else if (stopped) work.innerHTML = `<b>가상 노드·관계 생성 중단</b><span>${esc(stopped)}</span><span>다음에 프로젝트를 시작하거나 온톨로지를 발행하면 이어서 생성합니다.</span>`
      else if (making) work.innerHTML = '<b>가상 노드·관계 생성 완료</b>'
      work.hidden = !w && !stopped && !making
      if (making && !w) loadSchema() // the new names, for completion
      making = !!w
    }
    setTimeout(watchWork, r && (r.working || !work.hidden) ? 3000 : 20000)
  }

  // ── colours: a <pre> under the textarea, same box, same text ──
  const box = document.createElement('div')
  box.className = 'cy-box'
  editor.parentNode.insertBefore(box, editor)
  const mirror = document.createElement('pre')
  mirror.id = 'cy-mirror'; mirror.setAttribute('aria-hidden', 'true')
  box.append(mirror, editor) // the same textarea, moved: its listeners stay
  wrap.classList.add('cy-assist')
  const esc = (s) => String(s).replace(/[&<>]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;' })[c])
  watchWork()
  function paint() {
    const text = editor.value
    if (text.startsWith(':sql ') || !isCypherish(text)) { mirror.innerHTML = esc(text) + '\n'; return }
    let out = '', i = 0, ctx = []
    const tok = /\/\/[^\n]*|'(?:\\.|[^'\\])*'?|"(?:\\.|[^"\\])*"?|`[^`]*`?|\$[A-Za-z_][\w]*|\d+(?:\.\d+)?|:[A-Za-z_][\w]*|[A-Za-z_][\w]*(?=\s*\()|[A-Za-z_][\w]*|[()\[\]{}]|\s+|./gs
    for (const m of text.matchAll(tok)) {
      const t = m[0]
      let cls = ''
      if (t === '(' || t === '[') ctx.push(t)
      else if (t === ')' || t === ']') ctx.pop()
      if (t.startsWith('//')) cls = 'cm'
      else if (t[0] === "'" || t[0] === '"') cls = 'st'
      else if (t[0] === '$') cls = 'pa'
      else if (/^\d/.test(t)) cls = 'nu'
      else if (t[0] === ':' && t.length > 1) cls = ctx[ctx.length - 1] === '[' ? 'rt' : 'lb'
      else if (/^[A-Za-z_]/.test(t) && HL_WORDS.has(t.toUpperCase())) cls = 'kw'
      else if (/^[A-Za-z_]/.test(t) && /^\s*\(/.test(text.slice(m.index + t.length))) cls = 'fn'
      out += cls ? `<span class="cy-${cls}">${esc(t)}</span>` : esc(t)
      i = m.index + t.length
    }
    mirror.innerHTML = out + '\n'
  }
  function isCypherish(text) { const t = text.trim(); return !t || /^(\/\/|MATCH|OPTIONAL|RETURN|WITH|UNWIND|CALL|CREATE|MERGE|DELETE|DETACH|SET|REMOVE|SHOW|DROP|EXPLAIN|PROFILE|REFRESH|UNION|:explain|:why)/i.test(t) }
  const sync = () => { mirror.scrollTop = editor.scrollTop; mirror.scrollLeft = editor.scrollLeft }
  editor.addEventListener('input', () => { paint(); sync(); suggest(false) })
  editor.addEventListener('scroll', sync)
  new MutationObserver(() => { paint(); sync() }).observe(editor, { attributes: true, attributeFilter: ['style'] })
  // the portal (and lite-nl.js) set .value directly; catch those too
  const desc = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value')
  Object.defineProperty(editor, 'value', { get() { return desc.get.call(this) }, set(v) { desc.set.call(this, v); paint(); sync() } })

  // ── completion ──
  const pop = document.createElement('ul')
  pop.id = 'cy-pop'; pop.className = 'hidden'; pop.setAttribute('role', 'listbox')
  document.body.appendChild(pop)
  let items = [], sel = 0, range = null

  function varLabel(text, v) {
    const m = text.match(new RegExp(`[(\\[]\\s*${v}\\s*:\\s*\`?([A-Za-z_][\\w]*)`))
    return m && m[1]
  }
  function context() {
    const pos = editor.selectionStart, before = editor.value.slice(0, pos)
    if (/'[^']*$|"[^"]*$|\/\/[^\n]*$/.test(before.replace(/'[^']*'|"[^"]*"/g, ''))) return null // in a string or comment
    let m
    if ((m = before.match(/([A-Za-z_][\w]*)\.([A-Za-z_][\w]*)?$/))) {
      const label = varLabel(editor.value, m[1])
      const props = label && schema.props[label] ? schema.props[label] : schema.allProps.map((n) => ({ name: n }))
      return { from: pos - (m[2] || '').length, prefix: m[2] || '', list: props.map((p) => ({ text: p.name, hint: p.type || '', kind: 'prop' })) }
    }
    if ((m = before.match(/:\s*`?([A-Za-z_][\w]*)?$/))) {
      // inside ( ) → labels, inside [ ] → relationship types
      let depth = { '(': 0, '[': 0 }
      for (const c of before) { if (c === '(') depth['(']++; if (c === ')') depth['(']--; if (c === '[') depth['[']++; if (c === ']') depth['[']-- }
      const inRel = depth['['] > 0 && before.lastIndexOf('[') > before.lastIndexOf('(')
      const list = (inRel ? schema.rels : schema.labels).map((n) => ({ text: n, hint: inRel ? '관계' : '노드', kind: inRel ? 'rel' : 'label' }))
      return { from: pos - (m[1] || '').length, prefix: m[1] || '', list }
    }
    if ((m = before.match(/([A-Za-z_][\w]*)$/))) {
      const vars = [...new Set([...editor.value.matchAll(/[(\[]\s*([A-Za-z_][\w]*)\s*[:)\]]/g)].map((x) => x[1]))]
        .filter((v) => v !== m[1]).map((v) => ({ text: v, hint: varLabel(editor.value, v) || '변수', kind: 'var' }))
      const kws = KEYWORDS.map((k) => ({ text: k, hint: '', kind: 'kw' }))
      const fns = FUNCTIONS.map((f) => ({ text: f, hint: '함수', kind: 'fn', insert: `${f}(` }))
      return { from: pos - m[1].length, prefix: m[1], list: [...vars, ...kws, ...fns] }
    }
    return null
  }
  function suggest(force) {
    if (!isCypherish(editor.value)) return close()
    const c = context()
    if (!c || (!force && !c.prefix && !/[.:]\s*`?$/.test(editor.value.slice(0, editor.selectionStart)))) return close()
    const p = c.prefix.toLowerCase()
    items = c.list.filter((x) => x.text.toLowerCase().startsWith(p) && x.text.toLowerCase() !== p)
      .concat(p.length > 1 ? c.list.filter((x) => !x.text.toLowerCase().startsWith(p) && x.text.toLowerCase().includes(p)) : [])
      .slice(0, 12)
    if (!items.length) return close()
    range = { from: c.from, to: editor.selectionStart }
    sel = 0; render(); place()
  }
  function render() {
    pop.innerHTML = items.map((x, i) => `<li class="${i === sel ? 'on' : ''} k-${x.kind}" data-i="${i}"><span>${esc(x.text)}</span><em>${esc(x.hint)}</em></li>`).join('')
    pop.className = ''
    const on = pop.children[sel]; if (on) on.scrollIntoView({ block: 'nearest' })
  }
  function place() {
    // caret position: measure with the mirror's text up to the caret
    const probe = document.createElement('span')
    const saved = mirror.innerHTML
    mirror.textContent = editor.value.slice(0, editor.selectionStart); mirror.appendChild(probe)
    const r = probe.getBoundingClientRect()
    mirror.innerHTML = saved
    pop.style.left = `${Math.round(r.left)}px`; pop.style.top = `${Math.round(r.bottom + 4)}px`
  }
  function close() { pop.className = 'hidden'; items = [] }
  function accept(i) {
    const x = items[i]; if (!x || !range) return
    const v = editor.value, ins = x.insert || x.text
    editor.value = v.slice(0, range.from) + ins + v.slice(range.to)
    const at = range.from + ins.length
    editor.setSelectionRange(at, at); editor.focus(); close()
    editor.dispatchEvent(new Event('input'))
  }
  editor.addEventListener('keydown', (e) => {
    if (e.key === ' ' && e.ctrlKey) { e.preventDefault(); suggest(true); return }
    if (pop.className === 'hidden' || !items.length) return
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      sel = (sel + (e.key === 'ArrowDown' ? 1 : items.length - 1)) % items.length; render()
    } else if ((e.key === 'Enter' && !(e.metaKey || e.ctrlKey)) || e.key === 'Tab') accept(sel)
    else if (e.key === 'Escape') close()
    else return
    e.preventDefault(); e.stopImmediatePropagation()
  }, true)
  pop.addEventListener('mousedown', (e) => { const li = e.target.closest('li'); if (li) { e.preventDefault(); accept(Number(li.dataset.i)) } })
  editor.addEventListener('blur', () => setTimeout(close, 120))
  editor.addEventListener('click', close)
  window.addEventListener('resize', close)
  paint(); sync()
})()
