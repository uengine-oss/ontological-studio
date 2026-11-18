// The project this Studio runs on, and the way to the home — from inside Studio (the rail).
// Desktop: the shell (window.liteShell, src/main/tabs.js) — the home is a tab of the window, and
// a switch closes every tab, this one included. Server mode: /app/projects and /lite-shell/ on
// this origin (src/server/index.js) — the page reloads into the server's "switching" page.

export function goHome(e) {
  if (!window.liteShell) return // the link's own href (/lite-shell/) does it
  e?.preventDefault()
  window.liteShell.home()
}

export async function listProjects() {
  if (window.liteShell) return window.liteShell.projects('list')
  const r = await fetch('/app/projects', { cache: 'no-store' })
  return r.ok ? r.json() : null
}

export async function switchProject(id) {
  if (window.liteShell) return window.liteShell.projects('switch', { id })
  const r = await fetch('/app/projects', { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ op: 'switch', id }) })
  const body = await r.json().catch(() => ({}))
  if (!r.ok) throw new Error(body.error || `HTTP ${r.status}`)
  setTimeout(() => location.reload(), 400)
}
