/** The bridge of the data fabric (src/main/fabric-bridge.js): JSON in and out, its error as an Error. */
const BASE = '/fabric-bridge/fabric'

export async function api(method, path, body) {
  const res = await fetch(BASE + path, {
    method,
    headers: body ? { 'content-type': 'application/json' } : {},
    body: body ? JSON.stringify(body) : undefined,
  })
  const data = await res.json().catch(() => ({}))
  if (!res.ok) throw Object.assign(new Error(data.error || `HTTP ${res.status}`), { statement: data.statement })
  return data
}
