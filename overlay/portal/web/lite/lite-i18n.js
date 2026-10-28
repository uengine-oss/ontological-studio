// English mode for the portal. tabs.js opens it with ?lang=en&ui=<the app's local port>; the
// portal is its own origin, so the app's translator and dictionary come from there
// (src/renderer/i18n, served at /app/i18n/). Kept for the tab's later reloads.
;(function () {
  'use strict'
  const q = new URLSearchParams(location.search)
  if (q.get('lang')) sessionStorage.setItem('os-lang', JSON.stringify({ lang: q.get('lang'), ui: q.get('ui') }))
  let s = null
  try { s = JSON.parse(sessionStorage.getItem('os-lang')) } catch {}
  if (!s || s.lang !== 'en' || !/^\d+$/.test(s.ui || '')) return
  window.OS_LANG = 'en'
  const add = (file, next) => {
    const el = document.createElement('script')
    el.src = `http://127.0.0.1:${s.ui}/app/i18n/${file}`
    if (next) el.onload = next
    document.head.appendChild(el)
  }
  add('dict.js', () => add('translate.js'))
})()
