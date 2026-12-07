// Which model each thinking depth (fast | balanced | deep) runs on, for the key new tasks use.
// The server owns the placement (GET/PUT /api/models/{id}/tiers, API_CONTRACT "model picker"); this
// store mirrors the one for localStorage.model_id so the composer, the header chip and the mobile model
// menu can show it without a request, and drives the single picker dialog mounted in App.vue.
import { reactive } from 'vue'
import { providerName, makerOf, modelLabel2 } from '../lib/modelInfo.js'
export const TIER_IDS = ['fast', 'balanced', 'deep']
const read = (k, d) => { try { return JSON.parse(localStorage.getItem(k)) ?? d } catch { return d } }
const write = (k, v) => { try { localStorage.setItem(k, JSON.stringify(v)) } catch {} }
const none = () => ({ modelId: null, provider: null, key_last4: null, tiers: {} })
export const tierState = reactive({ ...none(), ...read('model_tiers', {}) })
// `choice`: {model_id, provider, key_last4, models, recommended, tiers, sessionId?, eventId?} or null (closed)
export const picker = reactive({ choice: null, busy: false, error: '' })
// Rows of GET /api/models (the built-in model first, then every stored key with its pool status).
export const modelRows = reactive({ list: [].concat(read('model_rows', []) || []).filter(m => m && m.id), loaded: false })
// The key form (KeyEntryDialog in App.vue): {provider, url, max, sessionId?} or null (closed)
export const keyForm = reactive({ request: null })
const dismissed = new Set(read('picker_dismissed', []))
const asked = new Set()

export const shortModel = m => String(m || '').split('/').pop()
export { providerName }

function setActive(d) {
  Object.assign(tierState, d ? { modelId: d.model_id, provider: d.provider, key_last4: d.key_last4, tiers: { ...(d.tiers || {}) } } : none())
  write('model_tiers', tierState)
}
// The placed model of a depth for the key new tasks use ('' when none is placed).
export const tierModel = mode => (tierState.modelId && tierState.tiers?.[mode]) || ''

async function fetchTiers(id) {
  const r = await fetch(`/api/models/${encodeURIComponent(id)}/tiers`)
  if (!r.ok) throw new Error('HTTP ' + r.status)
  return r.json()
}
// Re-read the placement of the key new tasks use (settings radio changed, or the app just loaded).
export async function loadModels() {
  const r = await fetch('/api/models')
  if (!r.ok) throw new Error('HTTP ' + r.status)  // signed out: keep the last list, never store the error body
  const rows = await r.json()
  // only what the menus show is mirrored to localStorage (ids, names, last four) — never key text
  modelRows.list = rows; modelRows.loaded = true; write('model_rows', rows)
  return rows
}
export const builtinRow = () => modelRows.list.find(m => m.id === 'builtin') || null
export const ownKeys = () => modelRows.list.filter(m => m.id !== 'builtin')
// What really answers at a thinking depth: {id, label, maker, via, provider, own}. `tiers`/`provider`
// override the key new tasks use (a chat that runs on another key); without a key it is the built-in model.
export function runModel(mode, tiers = null, provider = null) {
  const own = tiers || (tierState.modelId ? tierState.tiers : null)
  const prov = provider || tierState.provider
  const row = tierState.modelId ? modelRows.list.find(m => m.id === tierState.modelId) : null
  let id = own?.[mode] || (tiers || tierState.modelId ? row?.default_model : '') || ''
  if (id) return { id, label: modelLabel2(id), ...makerOf(prov, id), provider: prov, own: true }
  const b = builtinRow()
  id = b?.name || String(b?.default_model || '').split('/').pop()
  return { id, label: id ? modelLabel2(id) : '', ...makerOf(b?.provider || 'ollama', id), provider: b?.provider || 'ollama', own: false }
}
export function askForKey(request = {}) { keyForm.request = { provider: null, url: null, max: 10, ...request } }
// The key form's submit: every key in `text` is checked and stored by the server; only masks come back.
export async function submitKeys(text, sessionId = null) {
  const r = await fetch('/api/models/keys', { method: 'POST', headers: { 'content-type': 'application/json' },
    body: JSON.stringify({ text, session_id: sessionId || null }) })
  const j = await r.json().catch(() => ({}))
  if (!r.ok) throw new Error(j.detail || 'HTTP ' + r.status)
  if (j.model_id) { try { localStorage.setItem('model_id', j.model_id) } catch {} }
  await syncActive().catch(() => {})
  return j
}
export async function deleteKey(id) {
  const r = await fetch(`/api/models/${encodeURIComponent(id)}`, { method: 'DELETE' })
  if (!r.ok) throw new Error('HTTP ' + r.status)
  const j = await r.json()
  if (localStorage.getItem('model_id') === id) { try { j.replacement ? localStorage.setItem('model_id', j.replacement) : localStorage.removeItem('model_id') } catch {} }
  await syncActive().catch(() => {})
  return j
}
export async function syncActive(id = localStorage.getItem('model_id')) {
  if (!id || id === 'builtin') { setActive(null); try { await loadModels() } catch {} return }
  try {  // read from the list: an id that is no longer stored is a quiet miss, not a 404
    const rows = await loadModels()
    const row = rows.find(m => m.id === id)
    setActive(row ? { model_id: row.id, provider: row.provider, key_last4: row.key_last4, tiers: row.tiers } : null)
  } catch { if (tierState.modelId !== id) setActive(null) }
}
export function openPicker(choice) { picker.error = ''; picker.busy = false; picker.choice = { ...choice } }
export async function openPickerFor(modelId, sessionId = null) {
  try { openPicker({ ...(await fetchTiers(modelId)), sessionId }) } catch {}
}
export function closePicker(dismiss = true) {
  const c = picker.choice
  if (dismiss && c?.eventId) { dismissed.add(c.eventId); write('picker_dismissed', [...dismissed].slice(-50)) }
  picker.choice = null
}
// A `model_choices` event arrived (live or replayed): open the picker unless this card was already
// answered. The server is asked first, so a reload — or another browser — never re-opens a saved one.
// Resolves to the saved placement when there is one (the caller folds it into the session).
export async function offerPicker(choice, sessionId) {
  const eid = choice.event_id || choice.model_id
  if (asked.has(eid)) return null
  asked.add(eid)
  let cur = choice
  try { cur = await fetchTiers(choice.model_id) } catch {}
  // a key that joined a pool inherits its placement: still shown once, pre-filled, until answered here
  const fresh = choice.inherited && !dismissed.has(eid)
  if (cur.tiers && !fresh) return cur
  if (!dismissed.has(eid)) openPicker({ ...cur, sessionId, eventId: eid })
  return cur.tiers ? cur : null
}
// "Use these": store the placement; the key becomes the one new tasks run on.
export async function savePicker(tiers) {
  const c = picker.choice
  if (!c || picker.busy) return false
  picker.busy = true; picker.error = ''
  try {
    const r = await fetch(`/api/models/${encodeURIComponent(c.model_id)}/tiers`, { method: 'PUT',
      headers: { 'content-type': 'application/json' }, body: JSON.stringify({ ...tiers, session_id: c.sessionId || null }) })
    const j = await r.json().catch(() => ({}))
    if (!r.ok) throw new Error(j.detail || 'HTTP ' + r.status)
    try { localStorage.setItem('model_id', c.model_id) } catch {}
    setActive(j)
    c.onSaved?.(j)
    if (c.eventId) { dismissed.add(c.eventId); write('picker_dismissed', [...dismissed].slice(-50)) }
    picker.choice = null
    return true
  } catch (e) { picker.error = e.message || String(e); return false } finally { picker.busy = false }
}
