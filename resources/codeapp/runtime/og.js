// Ontological Studio — 코드 앱 SDK. 에이전트가 만든 앱은 이것 하나로 온톨로지를 읽는다.
//
//   import { query, theme, onTheme, color } from '/apps/_runtime/og.js'
//   const rows = await query('MATCH (s:Supplier) RETURN s.name AS name LIMIT 10')
//
// query 는 읽기 전용 Cypher 다(쓰기 절은 서버가 거절한다). 노드는 속성 객체로 오고 `_labels`·`_id` 가
// 붙는다. 앱과 Studio 는 같은 origin 이라, 테마는 Studio 의 설정(localStorage 'os-theme')을 그대로 따른다.

const API = '/codeapps/api'

/** 읽기 전용 Cypher → 행 배열. 실패하면 엔진의 메시지로 Error 를 던진다. */
export async function query(cypher, params = {}) {
  const res = await fetch(`${API}/query`, {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify({ cypher, params }),
  })
  let out = {}
  try { out = await res.json() } catch { /* 본문 없음 */ }
  if (!res.ok || out.error) throw new Error(out.error || `HTTP ${res.status}`)
  return out.rows || []
}

/** 발행된 온톨로지의 클래스·속성·관계 (앱이 스스로 둘러볼 때). */
export async function schema() {
  const res = await fetch(`${API}/schema`)
  if (!res.ok) throw new Error(`HTTP ${res.status}`)
  return res.json()
}

function stored() {
  try { return localStorage.getItem('os-theme') } catch { return null }
}

/** 'light' | 'dark' — Studio 의 설정, 없으면 시스템 설정. */
export function theme() {
  const t = stored()
  if (t === 'light' || t === 'dark') return t
  return window.matchMedia && window.matchMedia('(prefers-color-scheme: light)').matches ? 'light' : 'dark'
}

const listeners = new Set()
function apply() {
  const t = theme()
  if (document.documentElement.dataset.theme !== t) {
    document.documentElement.dataset.theme = t
    for (const fn of listeners) { try { fn(t) } catch (e) { console.error(e) } }
  }
}

/** 테마가 바뀌면 불린다 — 차트처럼 색을 직접 칠한 것을 다시 그릴 때. 해제 함수를 돌려준다. */
export function onTheme(fn) {
  listeners.add(fn)
  return () => listeners.delete(fn)
}

/** og.css 의 색 토큰 값 (예: color('accent')). 캔버스 차트에 넘길 때 쓴다. */
export function color(name) {
  return getComputedStyle(document.documentElement).getPropertyValue(`--og-${name}`).trim()
}

apply()
window.addEventListener('storage', (e) => { if (e.key === 'os-theme') apply() })
if (window.matchMedia) window.matchMedia('(prefers-color-scheme: light)').addEventListener('change', apply)
