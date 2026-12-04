'use strict'
// UI language, 'ko' or 'en', chosen once per start:
//   ONTOLOGICAL_STUDIO_LANG (recordings, tests) > settings.json { language } in the data folder
//   (menu 보기 › 언어) > the OS language (Korean → 'ko', anything else → 'en').
// English mode translates the Korean UI through src/renderer/i18n/ko-en.json (translate.js); the
// main process uses the same dictionary for its menus. Studio's agents and the sample set follow
// STUDIO_LANG (services.js passes it on).
const fs = require('fs')
const path = require('path')
const { create } = require('../renderer/i18n/translate.js')

const DICT = path.join(__dirname, '..', 'renderer', 'i18n', 'ko-en.json')
let lang = 'ko'
let file = null
let t = { tr: (s) => s }

function init(app, userData) {
  file = path.join(userData, 'settings.json')
  let saved = null
  try { saved = JSON.parse(fs.readFileSync(file, 'utf8')).language } catch {}
  const env = String(process.env.ONTOLOGICAL_STUDIO_LANG || '').toLowerCase()
  const os = String((app.getPreferredSystemLanguages && app.getPreferredSystemLanguages()[0]) || app.getLocale() || '').toLowerCase()
  lang = ['ko', 'en'].includes(env) ? env : ['ko', 'en'].includes(saved) ? saved : os.startsWith('ko') ? 'ko' : 'en'
  if (lang === 'en') {
    try { t = create(JSON.parse(fs.readFileSync(DICT, 'utf8'))) } catch {}
  }
  return lang
}

/** The menu choice; takes effect at the next start. */
function save(next) {
  let s = {}
  try { s = JSON.parse(fs.readFileSync(file, 'utf8')) } catch {}
  s.language = next
  fs.writeFileSync(file, JSON.stringify(s, null, 2))
}

/** Korean UI text → the current language. */
const tr = (s) => (lang === 'en' ? t.tr(s) : s)

/** An HTML page from the local origin, with English mode turned on (served at /app/i18n/*). */
function inject(html) {
  if (lang !== 'en') return html
  // no inline script: code apps run under a CSP that allows scripts from this origin only
  const tags = '<script src="/app/i18n/lang.js"></script><script src="/app/i18n/dict.js"></script><script src="/app/i18n/translate.js"></script>'
  return html.replace(/<head[^>]*>/i, (m) => m + tags)
}

/** /app/i18n/translate.js and /app/i18n/dict.js (the dictionary as a script); null for other paths. */
function asset(url) {
  if (url === '/app/i18n/translate.js') return { type: 'text/javascript; charset=utf-8', body: fs.readFileSync(path.join(__dirname, '..', 'renderer', 'i18n', 'translate.js')) }
  if (url === '/app/i18n/lang.js') return { type: 'text/javascript; charset=utf-8', body: 'window.OS_LANG="en"' }
  if (url === '/app/i18n/dict.js') return { type: 'text/javascript; charset=utf-8', body: `window.__osDict=${fs.readFileSync(DICT, 'utf8')}` }
  return null
}

module.exports = { init, save, tr, inject, asset, get lang() { return lang }, DICT }
