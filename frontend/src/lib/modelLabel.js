// What the UI shows for the model a session is running on.
// `model_selected {model, model_id?, provider?, key_last4?}` arrives at the start of every run (model only)
// and again right after a pasted API key is registered (model + model_id + provider + key_last4), so the
// header pill and the agent badge can follow the switch without a reload.
//   local/builtin (mock | ollama_chat/...)  -> "Local model"            badge "Local"
//   a keyed model                           -> "anthropic · claude-…"   badge "anthropic"
const LOCAL = /^(mock|builtin|ollama(_chat)?\/|local)/

export function isLocalModel(m){
  const id = String(m?.model || '')
  if (!id) return true
  if (m?.model_id) return false          // a stored key row: never the builtin model
  return LOCAL.test(id)
}

export function modelLabel(m){
  if (!m || isLocalModel(m)) return 'Local model'
  const id = String(m.model || '')
  if (/^(mock|builtin|ollama)/.test(id)) return id.split('/').pop() || id   // a run started on the local model
  const short = id.split('/').pop() || id
  const prov = (id.includes('/') ? id.split('/')[0] : '') || m.provider || ''
  return prov ? `${prov} · ${short}` : short
}

export function modelBadge(m){
  if (!m || isLocalModel(m)) return 'Local'
  const id = String(m.model || '')
  return m.provider || (id.includes('/') ? id.split('/')[0] : '') || 'Model'
}
