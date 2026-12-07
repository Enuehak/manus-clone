import { createApp } from 'vue'
import './fonts.css'
import './theme.css'
import App from './App.vue'

const kinds = new Set(['Error', 'TypeError', 'RangeError', 'ReferenceError', 'SyntaxError'])
function reportError(error, fallback = 'Error') {
  const kind = kinds.has(error?.name) ? error.name : fallback
  fetch('/api/v1/frontend-errors', {
    method: 'POST', headers: { 'content-type': 'application/json' },
    body: JSON.stringify({ kind }), keepalive: true,
  }).catch(() => {})
}
window.addEventListener('error', event => reportError(event.error, 'resource'))
window.addEventListener('unhandledrejection', event => reportError(event.reason, 'unhandledrejection'))
const app = createApp(App)
app.config.errorHandler = error => {
  reportError(error)
  console.error(error)
}
app.mount('#app')
