import { createApp } from 'vue'
import './fonts.css'
import './theme.css'
import App from './App.vue'
import { t } from './lib/i18n.js'
// Copy button of a rendered code block (lib/markdown.js), wherever the markdown is shown.
document.addEventListener('click', async e => {
  const btn = e.target.closest?.('[data-copy-code]')
  if (!btn) return
  try {
    await navigator.clipboard.writeText(btn.closest('.codeblk')?.querySelector('pre')?.textContent || '')
    btn.textContent = t('Copied'); btn.dataset.copied = '1'
    setTimeout(() => { btn.textContent = t('Copy'); delete btn.dataset.copied }, 1600)
  } catch {}
})
createApp(App).mount('#app')
