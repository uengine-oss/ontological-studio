// 품질 화면 공용 API 호출.
export function useQualityApi(apiBase) {
  async function api(path, options = {}) {
    const res = await fetch(`${apiBase}${path}`, {
      headers: { 'Content-Type': 'application/json' },
      ...options,
    })
    const data = await res.json().catch(() => ({}))
    if (!res.ok) throw new Error(typeof data.detail === 'string' ? data.detail : `HTTP ${res.status}`)
    return data
  }
  const post = (path, body) => api(path, { method: 'POST', body: JSON.stringify(body || {}) })
  return { api, post }
}
