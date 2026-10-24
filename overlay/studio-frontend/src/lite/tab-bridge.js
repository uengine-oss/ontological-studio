// Inside the desktop shell each Studio instance is a tab (src/main/tabs.js). This keeps
// the tab's title on the current view and the theme in step with the other tabs.
// In a plain browser (no window.liteShell) it does nothing.
import { useTheme } from '../shared/hooks/useTheme.js'

export function connectLiteShell() {
  if (!window.liteShell) return
  document.documentElement.classList.add('lite-in-tab')

  const syncTitle = () => {
    const label = document.querySelector('.nav-rail-btn.active .nav-rail-label')?.textContent?.trim()
    const title = label || 'Ontological Studio'
    if (document.title !== title) document.title = title
  }
  // The rail lives as long as the app; watch only it, not the whole page.
  const attach = () => {
    const rail = document.querySelector('.nav-rail')
    if (!rail) return requestAnimationFrame(attach)
    syncTitle()
    new MutationObserver(syncTitle).observe(rail, { subtree: true, attributes: true, attributeFilter: ['class'] })
  }
  attach()

  // Theme is one setting (localStorage 'os-theme', same origin); follow changes made elsewhere.
  const { set } = useTheme()
  window.addEventListener('storage', (e) => {
    if (e.key === 'os-theme' && (e.newValue === 'light' || e.newValue === 'dark')) set(e.newValue)
  })
}
