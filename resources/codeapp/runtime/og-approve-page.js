// 승인 팝업 /apps/_approve/ — 앱만 따로 연 탭(둘러싼 Studio·Platform 화면이 없음)에서 og.js act() 가 연다.
// 이 페이지는 Studio·Platform 자신의 페이지다(샌드박스 아님, 다른 페이지에 끼워 넣을 수 없음): 승인 창을 그리고
// 결과를 연 앱에 og/act.result 로 돌려준 뒤 닫힌다. 주소 #뒤: { id, request, cap, theme } (og.js act()).
import { openApproval } from './og-approve.js'

function apiFor(cap) {
  // Ontologic Platform 의 앱 열쇠에는 온톨로지(o)가 있다 → 그 온톨로지의 쿠키 경로. Studio 는 늘 /codeapps/api.
  const data = /^\/apps\/c\/([\w-]+)\.[\w-]+\/$/.exec(cap || '')
  if (data) {
    try {
      const body = JSON.parse(atob(data[1].replace(/-/g, '+').replace(/_/g, '/')))
      if (body && typeof body.o === 'string' && /^[\w-]+$/.test(body.o)) return `/apps/${body.o}/api`
    } catch { /* Studio 의 열쇠 */ }
  }
  return '/codeapps/api'
}

let req = {}
try { req = JSON.parse(decodeURIComponent(location.hash.slice(1))) } catch { /* 빈 요청 */ }
const theme = req.theme === 'light' ? 'light' : 'dark'
document.documentElement.dataset.theme = theme
document.title = req.request && req.request.plan ? '계획 승인' : '액션 승인'

if (!req.id || !req.request) {
  document.body.textContent = '잘못된 승인 요청입니다. 앱에서 다시 여세요.'
} else {
  const result = await openApproval(req.request, { api: apiFor(req.cap), theme })
  try { if (window.opener) window.opener.postMessage({ type: 'og/act.result', id: req.id, result }, '*') } catch { /* 앱이 닫혔다 */ }
  window.close()
  document.body.textContent = '끝났습니다. 이 창을 닫아도 됩니다.'
}
