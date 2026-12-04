// Server mode sign-in (src/main/auth.js): when Studio's login session ends, the app stops
// sending, tells the user, and goes to /auth/login — which comes back here once signed in.
// The unsent chat text is kept in sessionStorage and put back in the input after that.
// Without sign-in (desktop shell, auth off) /auth/session does not answer 401 and nothing happens.

// the gate's 401 reasons — a 401 from a service behind it (e.g. a bearer token) is not a sign-out
const REASONS = {
  'no-token': '로그인 세션이 끝났습니다.',
  expired: '로그인 세션이 만료되었습니다.',
  'bad-token': '로그인 정보를 확인할 수 없습니다.',
  'not-approved': '이 계정은 아직 가입 승인이 되지 않았습니다.',
  tenant: '이 조직의 계정으로는 쓸 수 없습니다.',
}
const DRAFT_KEY = 'og-unsent-draft'
const REDIRECT_MS = 4000

let ended = false

function loginUrl() {
  return `/auth/login?next=${encodeURIComponent(location.href)}`
}

function goLogin() {
  location.assign(loginUrl())
}

function notice(reason, kept) {
  const box = document.createElement('div')
  box.className = 'og-session-ended'
  box.setAttribute('role', 'alertdialog')
  box.innerHTML = `<div class="og-session-card">
  <h2>로그인이 필요합니다</h2>
  <p></p>
  <p class="og-session-sub"></p>
  <button type="button">로그인 화면으로 이동</button>
</div>`
  const [msg, sub] = box.querySelectorAll('p')
  msg.textContent = `${REASONS[reason] || REASONS['no-token']} 메시지를 보내지 않았습니다.`
  sub.textContent = `${kept ? '입력하던 내용은 저장해 두었다가 다시 로그인하면 입력창에 되돌려 놓습니다. ' : ''}잠시 후 로그인 화면으로 이동합니다.`
  box.querySelector('button').addEventListener('click', goLogin)
  document.body.appendChild(box)
  box.querySelector('button').focus()
}

/** The session is over: block further sends, keep `draft`, tell the user, go to the login page. */
export function sessionEnded(reason, draft = null) {
  if (draft && draft.text && draft.text.trim()) {
    try { sessionStorage.setItem(DRAFT_KEY, JSON.stringify(draft)) } catch {}
  }
  if (ended) return
  ended = true
  notice(reason, Boolean(draft && draft.text && draft.text.trim()))
  setTimeout(goLogin, REDIRECT_MS)
}

/** null while signed in (or no sign-in here); the gate's reason when the session is over. */
async function sessionReason() {
  try {
    const r = await fetch('/auth/session', { credentials: 'same-origin', cache: 'no-store' })
    if (r.status !== 401) return null
    const j = await r.clone().json().catch(() => ({}))
    return j.reason in REASONS ? j.reason : null
  } catch {
    return null // server unreachable: not a sign-out, the send reports its own error
  }
}

/** Before a send: true to go on; false (after the notice) when the session is over. */
export async function ensureSignedIn(draft = null) {
  if (ended) {
    sessionEnded(null, draft)
    return false
  }
  const reason = await sessionReason()
  if (!reason) return true
  sessionEnded(reason, draft)
  return false
}

/** The text kept by sessionEnded, once (it is removed on read). */
export function takeUnsentDraft() {
  try {
    const raw = sessionStorage.getItem(DRAFT_KEY)
    if (!raw) return null
    sessionStorage.removeItem(DRAFT_KEY)
    return JSON.parse(raw)
  } catch {
    return null
  }
}

/** Notice the end of a session on any API call, on return to the tab and every minute. */
export function watchSession() {
  const realFetch = window.fetch.bind(window)
  window.fetch = async (...args) => {
    const res = await realFetch(...args)
    if (res.status === 401 && !ended) {
      const j = await res.clone().json().catch(() => null)
      if (j && j.reason in REASONS && j.error) sessionEnded(j.reason)
    }
    return res
  }
  const check = async () => {
    if (ended || document.hidden) return
    const reason = await sessionReason()
    if (reason) sessionEnded(reason)
  }
  document.addEventListener('visibilitychange', check)
  setInterval(check, 60000)
}
