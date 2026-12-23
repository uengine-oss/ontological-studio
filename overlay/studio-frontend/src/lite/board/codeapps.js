/**
 * 코드 앱 API (앱 main 의 src/main/codeapps.js — 같은 origin 의 /codeapps/api).
 * 에이전트가 앱 코드를 쓰는 동안의 진행은 SSE 로 흘러온다.
 */
const API = '/codeapps/api'

async function call(path, { timeout = 0, ...options } = {}) {
  const ctrl = timeout ? new AbortController() : null
  const timer = ctrl && setTimeout(() => ctrl.abort(), timeout)
  let res
  try {
    res = await fetch(`${API}${path}`, { headers: { 'content-type': 'application/json' }, ...(ctrl ? { signal: ctrl.signal } : {}), ...options })
  } catch (e) {
    throw Object.assign(new Error(e.name === 'AbortError' ? '서버 응답이 없습니다.' : '서버에 닿지 못했습니다.'), { network: true })
  } finally { clearTimeout(timer) }
  let body = {}
  try { body = await res.json() } catch { /* 본문 없음 */ }
  if (!res.ok) throw new Error(body.error || `HTTP ${res.status}`)
  return body
}

export const listApps = () => call('/apps').then((b) => b.apps || [])
export const getApp = (id) => call(`/apps/${encodeURIComponent(id)}`)
// idea: the recommended app a person picked (AppIdeas) — the agent's first turn is told what it must answer and do
export const createApp = (name, text, resources, idea = null) =>
  call('/apps', { method: 'POST', body: JSON.stringify({ name, text, resources, ...(idea ? { idea } : {}) }) })
/** 앱 아이디어 추천 — {status: ready|running|error|empty, ideas, questions, commands, …}. running 이면 다시 물어본다 */
export const getIdeas = (schema) => call(`/ideas?schema=${encodeURIComponent(schema || '')}`, { timeout: 60000 })
/** 「다시 추천」 — 같은 모델이라도 새로 묻는다 */
export const refreshIdeas = (schema) => call('/ideas', { method: 'POST', body: JSON.stringify({ schema }), timeout: 60000 })
// 서버는 턴을 등록하자마자 답한다 — 이 시간 안에 답이 없으면 보내졌는지 앱 상태로 확인한다
export const startTurn = (id, text, resources) =>
  call(`/apps/${encodeURIComponent(id)}/turns`, { method: 'POST', body: JSON.stringify({ text, resources }), timeout: 15000 })
/** 진행 중인 턴을 멈춘다 — 에이전트(CLI)와 그것이 띄운 것까지. 파일은 멈춘 때 그대로 */
export const stopTurn = (id) => call(`/apps/${encodeURIComponent(id)}/stop`, { method: 'POST', timeout: 15000 })
export const deleteApp = (id) => call(`/apps/${encodeURIComponent(id)}`, { method: 'DELETE' })
export const readFile = (id, path) => call(`/apps/${encodeURIComponent(id)}/file?path=${encodeURIComponent(path)}`)
// 앱을 여는 주소 — 데스크톱 /apps/<id>/, 서버 모드 /apps/c/<열쇠>/ (샌드박스 앱은 쿠키가 없어 열쇠로 인증한다)
export const saveKeys = (id, keys) => call(`/apps/${encodeURIComponent(id)}/keys`, { method: 'PUT', body: JSON.stringify({ keys }) })
export const launchApp = (id) => call(`/apps/${encodeURIComponent(id)}/launch`).then((b) => b.url)
/**
 * Agent 를 한 번 부른다 — 앱의 og.agent(…, { onEvent }) 와 같은 길(AG-UI 이벤트 스트림, src/main/codeapp-agent-run.js).
 * onEvent(e) 로 답·도구·대기를 받고, 끝나면 { text, tools, plans, session }. signal 로 멈추면 Agent 도 멈춘다.
 */
export async function runAgent(agent, input, { onEvent = () => {}, signal } = {}) {
  let res
  try {
    res = await fetch(`${API}/agent`, { method: 'POST', headers: { 'content-type': 'application/json', accept: 'text/event-stream' }, body: JSON.stringify({ agent, input }), signal })
  } catch (e) {
    throw Object.assign(new Error(e.name === 'AbortError' ? '멈췄습니다.' : '서버에 닿지 못했습니다.'), { network: true })
  }
  if (!/text\/event-stream/.test(res.headers.get('content-type') || '')) {
    let body = {}
    try { body = await res.json() } catch { /* 본문 없음 */ }
    if (!res.ok) throw new Error(body.error || `HTTP ${res.status}`)
    return body
  }
  const reader = res.body.pipeThrough(new TextDecoderStream()).getReader()
  let buf = ''; let result = null
  const take = (block) => {
    const data = block.split('\n').filter((l) => l.startsWith('data:')).map((l) => l.slice(5).trim()).join('\n')
    if (!data) return
    const e = JSON.parse(data)
    if (e.type === 'RUN_ERROR') throw new Error(e.message)
    if (e.type === 'RUN_FINISHED') result = e.result
    onEvent(e)
  }
  try {
    for (;;) {
      const { value, done } = await reader.read()
      if (done) break
      buf += value.replace(/\r\n/g, '\n')
      let i
      while ((i = buf.indexOf('\n\n')) >= 0) { take(buf.slice(0, i)); buf = buf.slice(i + 2) }
    }
  } catch (e) {
    if (e.name === 'AbortError') throw new Error('멈췄습니다.')
    throw e
  }
  if (buf.trim()) take(buf)
  if (!result) throw new Error('답이 중간에 끊겼습니다.')
  return result
}
/** Agent 사용 이력 — 내 것, all 이면 모두(관리자·데스크톱) → { items, total, me } */
export const agentRuns = ({ all = false, agent = '', offset = 0 } = {}) =>
  call(`/agent-runs?limit=50&offset=${offset}${all ? '&all=1' : ''}${agent ? `&agent=${encodeURIComponent(agent)}` : ''}`)

// 코드 앱 Agent 정의 (src/main/codeapp-agents.js) — 실행은 이 프로젝트의 에이전트(Studio)·보는 사람의 이름(Platform)
export const listAgentDefs = () => call('/agent-defs')
export const saveAgent = (id, def) => call(`/agent-defs/${encodeURIComponent(id)}`, { method: 'PUT', body: JSON.stringify(def) })
export const deleteAgent = (id) => call(`/agent-defs/${encodeURIComponent(id)}`, { method: 'DELETE' })

/**
 * 진행 중인(없으면 마지막) 턴의 이벤트를 받는다. 돌려주는 함수로 끊는다.
 * fetch + ReadableStream — EventSource 는 끊김을 스스로 재연결해 이벤트가 두 번 온다.
 * `onEnd` 는 스트림이 끝나거나 끊기면 불린다(직접 끊은 경우는 빼고) — `done` 없이 끝났다면 상태를 다시 읽을 때다.
 */
export function followEvents(id, onEvent, from = 0, onEnd = null) {
  const ctrl = new AbortController()
  const end = () => { if (!ctrl.signal.aborted && onEnd) onEnd() }
  ;(async () => {
    const res = await fetch(`${API}/apps/${encodeURIComponent(id)}/events?from=${from}`, { signal: ctrl.signal })
    if (!res.ok || !res.body) return end()
    const reader = res.body.getReader()
    const dec = new TextDecoder()
    let buf = ''
    for (;;) {
      const { done, value } = await reader.read()
      if (done) break
      buf += dec.decode(value, { stream: true })
      const chunks = buf.split('\n\n')
      buf = chunks.pop() || ''
      for (const c of chunks) {
        const line = c.split('\n').find((l) => l.startsWith('data: '))
        if (!line) continue
        try { onEvent(JSON.parse(line.slice(6))) } catch { /* 조각 */ }
      }
    }
    end()
  })().catch(end)
  return () => ctrl.abort()
}

const base = (p) => String(p || '').split('/').pop()

/** 도구 호출 한 줄 — 무엇을 했는지 사람 말로. */
export function describeTool(name, args = {}) {
  const n = String(name || '')
  if (n === 'Write') return { icon: '＋', label: `파일 작성 · ${base(args.file_path)}` }
  if (n === 'Edit' || n === 'MultiEdit') return { icon: '✎', label: `파일 수정 · ${base(args.file_path)}` }
  if (n === 'Read') return { icon: '◔', label: `읽기 · ${base(args.file_path)}` }
  if (n === 'Glob' || n === 'Grep') return { icon: '⌕', label: `찾기 · ${args.pattern || ''}` }
  if (n === 'Bash') {
    const cmd = String(args.command || '')
    const m = /"cypher"\s*:\s*"((?:\\.|[^"\\])*)"/.exec(cmd)
    if (/codeapps\/api\/query/.test(cmd) && m) return { icon: '⟡', label: `질의 시험 · ${m[1].replace(/\\"/g, '"')}`, query: true }
    if (/codeapps\/api\/schema/.test(cmd)) return { icon: '⟡', label: '온톨로지 구조 읽기', query: true }
    return { icon: '›', label: `명령 · ${cmd.slice(0, 120)}` }
  }
  return { icon: '·', label: n }
}

/** 질의 시험의 결과 한마디 — 행 수나 오류. */
export function describeResult(content, isError) {
  const s = String(content || '')
  if (isError) return { bad: true, text: s.slice(0, 160) }
  try {
    const out = JSON.parse(s)
    if (out.error) return { bad: true, text: out.error.slice(0, 160) }
    if (Array.isArray(out.rows)) return { bad: false, text: `${out.rows.length}행` }
  } catch { /* 질의가 아니다 */ }
  return null
}
