// Which model each thinking depth (fast | balanced | deep) runs on, for the key new tasks use.
// The server owns the placement (GET/PUT /api/models/{id}/tiers, API_CONTRACT "model picker"); this
// store mirrors the one for localStorage.model_id so the composer, the header chip and the mobile model
// menu can show it without a request, and drives the single picker dialog mounted in App.vue.
import { reactive } from 'vue'
export const TIER_IDS = ['fast', 'balanced', 'deep']
const read = (k, d) => { try { return JSON.parse(localStorage.getItem(k)) ?? d } catch { return d } }
const write = (k, v) => { try { localStorage.setItem(k, JSON.stringify(v)) } catch {} }
const none = () => ({ modelId: null, provider: null, key_last4: null, tiers: {} })
export const tierState = reactive({ ...none(), ...read('model_tiers', {}) })
// `choice`: {model_id, provider, key_last4, models, recommended, tiers, sessionId?, eventId?} or null (closed)
export const picker = reactive({ choice: null, busy: false, error: '' })
const dismissed = new Set(read('picker_dismissed', []))
const asked = new Set()

export const shortModel = m => String(m || '').split('/').pop()
const NAMES = { gemini: 'Google Gemini', openai: 'OpenAI', anthropic: 'Anthropic', groq: 'Groq', openrouter: 'OpenRouter',
  deepseek: 'DeepSeek', mistral: 'Mistral', xai: 'xAI', perplexity: 'Perplexity', huggingface: 'Hugging Face',
  fireworks_ai: 'Fireworks', cerebras: 'Cerebras', nvidia_nim: 'NVIDIA', together_ai: 'Together', cohere: 'Cohere',
  openai_compatible: 'OpenAI-compatible', ollama: 'Ollama' }
export const providerName = p => NAMES[p] || p || ''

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
export async function syncActive(id = localStorage.getItem('model_id')) {
  if (!id || id === 'builtin') return setActive(null)
  try {  // read from the list: an id that is no longer stored is a quiet miss, not a 404
    const row = (await (await fetch('/api/models')).json()).find(m => m.id === id)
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
  if (cur.tiers) return cur
  if (!dismissed.has(eid)) openPicker({ ...cur, sessionId, eventId: eid })
  return null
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
    picker.choice = null
    return true
  } catch (e) { picker.error = e.message || String(e); return false } finally { picker.busy = false }
}
