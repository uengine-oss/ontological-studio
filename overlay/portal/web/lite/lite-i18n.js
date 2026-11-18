// The portal's language, 'ko' or 'en'. The portal is Ontological's own console, written in English;
// this app's additions (lite-*.js, release.js) are written in Korean. Korean mode translates the
// console (lite-ko.js); English mode translates the additions with the app's translator and
// dictionary (src/renderer/i18n, copied to lite/i18n/ by build-portal.sh).
// Which: the 한/EN button in the rail (localStorage) > ?lang= from the desktop app's tab (tabs.js;
// kept in sessionStorage for the tab's later reloads) > Korean.
;(function () {
  'use strict'
  const KEY = 'os-portal-lang'
  const get = (store, k) => { try { return store.getItem(k) } catch { return null } }
  const set = (store, k, v) => { try { store.setItem(k, v) } catch {} }
  const q = new URLSearchParams(location.search).get('lang')
  if (q) set(sessionStorage, 'os-lang', JSON.stringify({ lang: q }))
  let tab = null
  try { tab = JSON.parse(get(sessionStorage, 'os-lang')) } catch {}
  const pick = [get(localStorage, KEY), tab && tab.lang].find((l) => l === 'ko' || l === 'en')
  const lang = pick || 'ko'

  const base = document.currentScript ? document.currentScript.src : location.origin + '/lite/lite-i18n.js'
  const add = (file, next) => {
    const el = document.createElement('script')
    el.src = new URL(file, base).href
    if (next) el.onload = next
    document.head.appendChild(el)
  }
  if (lang === 'en') {
    window.OS_LANG = 'en'
    add('i18n/dict.js', () => add('i18n/translate.js'))
  } else {
    add('lite-ko.js')
  }

  // the button: the other language's name, drawn from CSS so neither translator rewrites it
  const style = document.createElement('style')
  style.textContent =
    '.lite-lang::after { content: attr(data-label); font: 600 12px/1 -apple-system, "Segoe UI", sans-serif; letter-spacing: .02em; }' +
    'header.top .lite-lang { margin-left: auto; padding: 4px 10px; border: 1px solid var(--line, #2c333e); border-radius: 6px;' +
    ' background: transparent; color: var(--fg-dim, #93a1b3); cursor: pointer; }' +
    'header.top .lite-lang:hover { color: var(--fg, #e6eaf0); }'
  document.head.appendChild(style)
  const btn = document.createElement('button')
  btn.type = 'button'
  btn.className = 'lite-lang'
  btn.dataset.label = lang === 'en' ? '한' : 'EN'
  btn.title = lang === 'en' ? 'Switch to Korean' : '영어로 전환'
  btn.onclick = () => {
    const next = lang === 'en' ? 'ko' : 'en'
    set(localStorage, KEY, next)
    set(sessionStorage, 'os-lang', JSON.stringify({ lang: next }))
    location.reload()
  }
  const rail = document.getElementById('rail')
  const top = document.querySelector('header.top')
  if (rail) { btn.classList.add('rail-btn'); rail.insertBefore(btn, document.getElementById('conn-dot')) } else if (top) top.appendChild(btn)
})()
