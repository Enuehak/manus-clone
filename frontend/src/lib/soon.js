// Feedback for composer/rail buttons whose feature is not built yet: a short toast instead of a silent no-op.
// (Audit 2026-12-08: voice, microphone, connectors, attachments on home, Cloud, Choose project, Use anywhere,
// Notifications had no handler at all.)
import { t } from './i18n.js'
let el = null, timer = null
export function soon(label) {
  if (typeof document === 'undefined') return
  if (!el) {
    el = document.createElement('div')
    el.className = 'soon-toast'
    el.setAttribute('role', 'status')
    el.setAttribute('data-test', 'soon-toast')
    document.body.appendChild(el)
  }
  el.textContent = `${label} · ${t('Coming soon')}`
  el.classList.add('on')
  clearTimeout(timer)
  timer = setTimeout(() => el && el.classList.remove('on'), 1800)
}
