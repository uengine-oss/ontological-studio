/**
 * Board API 클라이언트. `useOntologyStudio.js` 의 패턴을 따른다.
 *
 * 백엔드가 MCP 를 대신 불러 주므로 프론트는 온톨로지도 데이터소스도 직접 모른다.
 */
import { ref } from 'vue'

export function useBoard(apiBase) {
  const base = () => `${apiBase || ''}/api/board`

  const health = ref(null)
  const classes = ref([])
  const models = ref([])
  const note = ref('')
  const loading = ref(false)
  const error = ref('')

  async function call(path, options = {}) {
    const res = await fetch(`${base()}${path}`, {
      headers: { 'Content-Type': 'application/json' },
      ...options,
    })
    const text = await res.text()
    let body = null
    try { body = text ? JSON.parse(text) : null } catch { body = { detail: text } }
    if (!res.ok) {
      const detail = body && body.detail
      const err = new Error(
        typeof detail === 'string' ? detail : (detail && detail.error) || `HTTP ${res.status}`,
      )
      err.status = res.status
      err.detail = detail
      throw err
    }
    return body
  }

  async function loadHealth() {
    health.value = await call('/health')
    return health.value
  }

  async function loadClasses() {
    loading.value = true
    error.value = ''
    try {
      const out = await call('/classes')
      classes.value = out.classes || []
      models.value = out.models || []
      note.value = out.note || ''
      return out
    } catch (e) {
      error.value = e.message
      classes.value = []
      throw e
    } finally {
      loading.value = false
    }
  }

  const recommend = (cls, schemaName) =>
    call(`/classes/${encodeURIComponent(cls)}/recommend`
      + (schemaName ? `?schema_name=${encodeURIComponent(schemaName)}` : ''), { method: 'POST' })

  const profileOf = (cls, schemaName) =>
    call(`/classes/${encodeURIComponent(cls)}/profile`
      + (schemaName ? `?schema_name=${encodeURIComponent(schemaName)}` : ''))

  const relatedTo = (cls) => call(`/classes/${encodeURIComponent(cls)}/related`)

  const runWidget = (widget, params = {}, globalFilters = [], selection = null) =>
    call('/widgets/query', {
      method: 'POST',
      body: JSON.stringify({
        widget, params, global_filters: globalFilters, selection,
      }),
    })

  const distinctValues = (cls, property) =>
    call(`/classes/${encodeURIComponent(cls)}/values?property=${encodeURIComponent(property)}`)

  const filterApplicability = (sourceClass, property, classNames) =>
    call('/filters/applicability', {
      method: 'POST',
      body: JSON.stringify({ source_class: sourceClass, property, class_names: classNames }),
    })

  const askDashboard = (id, question, widgetId = '') =>
    call(`/dashboards/${encodeURIComponent(id)}/ask`, {
      method: 'POST',
      body: JSON.stringify({ question, widget_id: widgetId }),
    })

  /**
   * 진행을 흘려 가며 묻는다. `onEvent` 가 이벤트마다 불린다 —
   * `token` · `tool_start` · `tool_result` · `error` · `result`.
   *
   * SSE 를 `EventSource` 로 받지 못한다 — 그쪽은 GET 만 되고 본문을 못 싣는다.
   * fetch + ReadableStream 으로 직접 파싱한다.
   */
  async function askDashboardStream(id, question, widgetId, onEvent) {
    const res = await fetch(`${base()}/dashboards/${encodeURIComponent(id)}/ask/stream`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ question, widget_id: widgetId }),
    })
    if (!res.ok || !res.body) throw new Error(`HTTP ${res.status}`)

    const reader = res.body.getReader()
    const decoder = new TextDecoder()
    let buffer = ''
    for (;;) {
      const { done, value } = await reader.read()
      if (done) break
      buffer += decoder.decode(value, { stream: true })
      // SSE 는 빈 줄로 이벤트를 가른다. 마지막 조각은 다음 청크와 이어 붙인다.
      const chunks = buffer.split('\n\n')
      buffer = chunks.pop() || ''
      for (const chunk of chunks) {
        const line = chunk.split('\n').find((l) => l.startsWith('data: '))
        if (!line) continue
        try { onEvent(JSON.parse(line.slice(6))) } catch { /* 깨진 줄은 버린다 */ }
      }
    }
  }

  const listDashboards = () => call('/dashboards')
  const deleteDashboard = (id) =>
    call(`/dashboards/${encodeURIComponent(id)}`, { method: 'DELETE' })

  /** 자동 구성. 진행이 `onEvent` 로 흐르고 마지막이 `result` 다. */
  async function composeDashboard(schemaName, onEvent, useAgent = true) {
    const res = await fetch(`${base()}/compose`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ schema_name: schemaName, use_agent: useAgent }),
    })
    if (!res.ok || !res.body) throw new Error(`HTTP ${res.status}`)
    const reader = res.body.getReader()
    const decoder = new TextDecoder()
    let buffer = ''
    let final = null
    for (;;) {
      const { done, value } = await reader.read()
      if (done) break
      buffer += decoder.decode(value, { stream: true })
      const chunks = buffer.split('\n\n')
      buffer = chunks.pop() || ''
      for (const chunk of chunks) {
        const line = chunk.split('\n').find((l) => l.startsWith('data: '))
        if (!line) continue
        let event = null
        try { event = JSON.parse(line.slice(6)) } catch { continue }
        if (event.kind === 'result') final = event
        onEvent(event)
      }
    }
    return final
  }
  const openDashboard = (id) => call(`/dashboards/${encodeURIComponent(id)}`)
  const saveDashboard = (id, spec) =>
    call(`/dashboards/${encodeURIComponent(id)}`, { method: 'PUT', body: JSON.stringify(spec) })
  const patchDashboard = (id, patch, dryRun = true) =>
    call(`/dashboards/${encodeURIComponent(id)}/patch`,
      { method: 'POST', body: JSON.stringify({ patch, dry_run: dryRun }) })
  const exportSuperset = (id) =>
    call(`/dashboards/${encodeURIComponent(id)}/export/superset`, { method: 'POST' })

  return {
    health, classes, models, note, loading, error,
    loadHealth, loadClasses, recommend, profileOf, relatedTo, runWidget,
    distinctValues, filterApplicability, askDashboard, askDashboardStream,
    listDashboards, openDashboard, saveDashboard, patchDashboard, exportSuperset,
    deleteDashboard, composeDashboard,
  }
}
