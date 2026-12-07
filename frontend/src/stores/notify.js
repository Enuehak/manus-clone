// Notifications: tasks that finished, failed or wait for you since you last opened the list.
// Built from the task list (GET /api/v1/sessions, `updated` + `status`); "seen" is kept per browser.
// While a task runs the list is re-read every 15 s; a task that finishes while the tab is hidden
// also raises a system notification when the browser allows it.
import { reactive, computed, watch } from 'vue'
import { store, loadTasks } from './session.js'

const KEY = 'notifications_seen'
const read = () => { try { return +localStorage.getItem(KEY) || 0 } catch { return 0 } }
export const notify = reactive({ seen: read(), open: false })
const DONE = { completed: 'Task completed', error: 'Task failed', failed: 'Task failed', waiting: 'Waiting for your reply' }
export const items = computed(() => store.tasks
  .filter(t => DONE[t.status] && t.updated)
  .sort((a, b) => b.updated - a.updated).slice(0, 20)
  .map(t => ({ id: t.id, title: t.title, status: t.status, label: DONE[t.status], at: t.updated * 1000, unread: t.updated * 1000 > notify.seen })))
export const unread = computed(() => items.value.filter(i => i.unread).length)
export function markSeen() {
  notify.seen = Date.now()
  try { localStorage.setItem(KEY, String(notify.seen)) } catch {}
}
// first visit: nothing old counts as new
if (!notify.seen) markSeen()

const last = new Map()
watch(() => store.tasks.map(t => t.id + ':' + t.status), () => {
  for (const t of store.tasks) {
    const before = last.get(t.id)
    last.set(t.id, t.status)
    if (before && (before === 'running' || before === 'pending') && DONE[t.status] && document.hidden
        && typeof Notification !== 'undefined' && Notification.permission === 'granted') {
      try { new Notification(t.title || 'Task', { body: DONE[t.status], tag: t.id }) } catch {}
    }
  }
})
setInterval(() => {
  if (store.tasks.some(t => t.status === 'running' || t.status === 'pending' || t.status === 'waiting')) loadTasks().catch(() => {})
}, 15000)
export function askPermission() {
  if (typeof Notification !== 'undefined' && Notification.permission === 'default') Notification.requestPermission().catch?.(() => {})
}
setTimeout(() => { if (!store.tasks.length) loadTasks().catch(() => {}) }, 1500)
