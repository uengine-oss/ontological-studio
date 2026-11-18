// Browser history for Studio's screens. Studio is one page whose screens are component state
// (rail view, board gallery/dashboard/code app, quality tabs), so nothing used to reach the
// browser's history: Back left Studio altogether, or did nothing in the desktop shell.
//
// Each screen records where it is under its own key in `history.state.ogNav`
// ({ view, board, quality }). Moving pushes an entry; Back/Forward (popstate) hands the
// restored state to the screens, which go there without pushing again — `pushNav` is a no-op
// when the state it would push is the one already current, which is the case right after
// a popstate.

const listeners = new Set()

export function navState() {
  return (window.history.state && window.history.state.ogNav) || {}
}

function same(a, b) {
  const ka = Object.keys(a)
  return ka.length === Object.keys(b).length && ka.every((k) => a[k] === b[k])
}

/**
 * Record a move. `patch` is merged into the current state (a null value drops the key);
 * `reset` starts from an empty state instead — a rail move leaves the old screen's sub-state
 * behind. `replace` rewrites the current entry rather than adding one.
 */
export function pushNav(patch, { reset = false, replace = false } = {}) {
  const current = navState()
  const next = { ...(reset ? {} : current), ...patch }
  for (const k of Object.keys(next)) if (next[k] == null || next[k] === '') delete next[k]
  if (!replace && same(next, current)) return
  const url = new URL(window.location.href)
  // ?session= opens a conversation once (the desktop home's link); it is not a place to return to.
  url.searchParams.delete('session')
  if (next.view) url.searchParams.set('view', next.view)
  const state = { ...(window.history.state || {}), ogNav: next }
  if (replace) window.history.replaceState(state, '', url)
  else window.history.pushState(state, '', url)
}

/** Called with the restored state on Back/Forward. Returns the unsubscribe function. */
export function onNav(fn) {
  listeners.add(fn)
  return () => listeners.delete(fn)
}

window.addEventListener('popstate', () => {
  const s = navState()
  for (const fn of [...listeners]) fn(s)
})

// The desktop shell (Electron) has no Back button and, unlike a browser, does not map the
// mouse's back/forward buttons or Alt+←/→ to history. A browser does both itself.
if (window.liteShell) {
  window.addEventListener('mouseup', (e) => {
    if (e.button === 3) { e.preventDefault(); window.history.back() }
    else if (e.button === 4) { e.preventDefault(); window.history.forward() }
  })
  window.addEventListener('keydown', (e) => {
    const mac = /Mac/.test(navigator.platform)
    const back = mac ? e.metaKey && e.key === '[' : e.altKey && e.key === 'ArrowLeft'
    const forward = mac ? e.metaKey && e.key === ']' : e.altKey && e.key === 'ArrowRight'
    if (!back && !forward) return
    // Inside a text field the keys belong to the field (word jumps, etc.).
    if (e.target.closest && e.target.closest('input, textarea, [contenteditable="true"]')) return
    e.preventDefault()
    if (back) window.history.back()
    else window.history.forward()
  })
}
