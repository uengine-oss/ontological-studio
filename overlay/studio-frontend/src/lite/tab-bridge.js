// Inside the desktop shell each Studio instance is a tab (src/main/tabs.js). This keeps
// the tab's title on the current view and the theme in step with the other tabs.
// In a plain browser (no window.liteShell) it does nothing.
import { useTheme } from '../shared/hooks/useTheme.js'

export function connectLiteShell() {
  if (!window.liteShell) return
  document.documentElement.classList.add('lite-in-tab')

  // Several tabs of one view (질의·액션 three times) read the same; the conversation's first question
  // tells them apart: "질의·액션 · What was revenue for the USB…". The full text is the tab's tooltip.
  const QUESTION_CHARS = 32
  const firstQuestion = () => {
    const text = document.querySelector('.msg-user .msg-bubble')?.innerText?.replace(/\s+/g, ' ').trim() || ''
    return text.length > QUESTION_CHARS ? `${text.slice(0, QUESTION_CHARS).trimEnd()}…` : text
  }
  const syncTitle = () => {
    const label = document.querySelector('.nav-rail-btn.active .nav-rail-label')?.textContent?.trim()
    const question = firstQuestion()
    const title = (label || 'Ontological Studio') + (question ? ` · ${question}` : '')
    if (document.title !== title) document.title = title
  }
  // The rail says which view; the messages say which conversation. Messages change while an answer
  // streams, so the title is recomputed at most a few times a second, not on every token.
  let pending = 0
  const later = () => { if (!pending) pending = setTimeout(() => { pending = 0; syncTitle() }, 300) }
  const attach = () => {
    const rail = document.querySelector('.nav-rail')
    if (!rail) return requestAnimationFrame(attach)
    syncTitle()
    new MutationObserver(syncTitle).observe(rail, { subtree: true, attributes: true, attributeFilter: ['class'] })
    new MutationObserver(later).observe(document.body, { subtree: true, childList: true })
  }
  attach()

  // Theme is one setting (localStorage 'os-theme', same origin); follow changes made elsewhere.
  const { set } = useTheme()
  window.addEventListener('storage', (e) => {
    if (e.key === 'os-theme' && (e.newValue === 'light' || e.newValue === 'dark')) set(e.newValue)
  })
}
