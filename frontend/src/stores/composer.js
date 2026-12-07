// Composer state shared by the desktop and phone home composers and the task composer:
// attachments (upload on pick, ids sent in the chat frame), the chosen project and the
// connector (tool) switches. Uploads go to POST /api/v1/uploads (backend/app/uploads.py).
import { reactive, watch } from 'vue'

let seq = 0
export const homeComposer = reactive({ files: [], project: null })
export const taskComposer = reactive({ files: [] })

const ls = (k, d) => { try { return JSON.parse(localStorage.getItem(k) ?? 'null') ?? d } catch { return d } }
// tools the user switched off; the backend refuses them for the task (main.py `_disabled`)
export const CONNECTORS = [
  { id: 'browser', label: 'Browser', desc: 'Open and use websites', tools: ['browser_navigate', 'browser_click', 'browser_type', 'browser_inspect', 'browser_wait', 'browser_scroll', 'browser_extract', 'browser_screenshot', 'browser_control'] },
  { id: 'search', label: 'Web search', desc: 'Search the web for sources', tools: ['web_search', 'web_fetch'] },
  { id: 'code', label: 'Code', desc: 'Run Python and Node snippets', tools: ['code_exec'] },
  { id: 'image', label: 'Image generation', desc: 'Charts, diagrams and posters', tools: ['generate_image'] },
  { id: 'deck', label: 'Slides and documents', desc: 'Decks and reports you can open', tools: ['create_slides_doc'] },
  { id: 'preview', label: 'Website preview', desc: 'Show a server the agent started', tools: ['preview_port'] },
  { id: 'subagents', label: 'Parallel workers', desc: 'Split work across sub-agents', tools: ['spawn_subagents'] },
  { id: 'schedule', label: 'Scheduled tasks', desc: 'Run later or on repeat', tools: ['schedule_task'] },
]
export const connectors = reactive({ off: ls('connectors_off', []) })
watch(() => [...connectors.off], v => { try { localStorage.setItem('connectors_off', JSON.stringify(v)) } catch {} })
export const toggleConnector = id => {
  const i = connectors.off.indexOf(id)
  if (i >= 0) connectors.off.splice(i, 1); else connectors.off.push(id)
}
export const disabledTools = () => CONNECTORS.filter(c => connectors.off.includes(c.id)).flatMap(c => c.tools)

export const fmtBytes = b => b == null ? '' : b >= 1048576 ? (b / 1048576).toFixed(1) + ' MB' : b >= 1024 ? Math.round(b / 1024) + ' KB' : b + ' B'

export async function uploadFile(state, file, sessionId) {
  const item = reactive({ key: 'f' + (++seq), name: file.name, size: file.size, mime: file.type, status: 'uploading',
    preview: file.type.startsWith('image/') && typeof URL !== 'undefined' ? URL.createObjectURL(file) : '', id: null, error: '' })
  state.files.push(item)
  try {
    const q = new URLSearchParams({ name: file.name })
    if (sessionId) q.set('session_id', sessionId)
    const r = await fetch('/api/v1/uploads?' + q, { method: 'POST', headers: { 'Content-Type': file.type || 'application/octet-stream' }, body: file })
    if (!r.ok) throw new Error(r.status === 413 ? 'File is too large (50 MB max)' : 'Upload failed')
    Object.assign(item, await r.json(), { status: 'ready' })
  } catch (e) {
    item.status = 'error'; item.error = e.message || 'Upload failed'
  }
  return item
}
export const addFiles = (state, list, sessionId) => Promise.all([...(list || [])].map(f => uploadFile(state, f, sessionId)))
export function pickFiles(state, sessionId) {
  const input = document.createElement('input')
  input.type = 'file'; input.multiple = true; input.style.display = 'none'
  input.addEventListener('change', () => { addFiles(state, input.files, sessionId); input.remove() })
  document.body.appendChild(input)
  input.click()
}
export const removeFile = (state, key) => { const i = state.files.findIndex(f => f.key === key); if (i >= 0) state.files.splice(i, 1) }
export const uploading = state => state.files.some(f => f.status === 'uploading')
// the ready uploads as the chat frame carries them, and as the local echo shows them; clears the tray
export function takeFiles(state) {
  const ready = state.files.filter(f => f.status === 'ready')
  state.files.splice(0)
  return ready.map(f => ({ id: f.id, filename: f.filename || f.name, bytes: f.bytes ?? f.size, content_type: f.content_type || f.mime,
    type: f.type, asset: f.asset }))
}
// drop / paste support for any composer element
export function dropHandlers(state, sessionId) {
  return {
    dragover: e => { if (e.dataTransfer?.types?.includes('Files')) e.preventDefault() },
    drop: e => { if (e.dataTransfer?.files?.length) { e.preventDefault(); addFiles(state, e.dataTransfer.files, sessionId?.()) } },
    paste: e => { const fs = [...(e.clipboardData?.files || [])]; if (fs.length) { e.preventDefault(); addFiles(state, fs, sessionId?.()) } },
  }
}
