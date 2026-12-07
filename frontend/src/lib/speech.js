// Voice input and voice chat on the browser's own speech services (Web Speech API; no audio leaves
// the browser through this app). Microphone = dictation into the composer. Voice chat = hands-free:
// what you say is sent when you stop talking, and the agent's replies are read aloud until you turn it off.
import { reactive } from 'vue'
import { store } from '../stores/session.js'

const SR = typeof window !== 'undefined' ? (window.SpeechRecognition || window.webkitSpeechRecognition) : null
export const speech = reactive({ supported: !!SR, listening: false, mode: '', interim: '', error: '', voice: false })
let rec = null

const lang = () => (document.documentElement.lang || navigator.language || 'en-US')

function stopRec() { try { rec?.stop() } catch {} rec = null; speech.listening = false; speech.interim = '' }

// text: a ref the transcript is appended to; onFinal(text) runs after a finished utterance in voice chat
export function listen(text, { mode = 'dictate', onFinal } = {}) {
  speech.error = ''
  if (!SR) { speech.error = 'Voice input is not supported in this browser'; return false }
  if (speech.listening) { stopRec(); return false }
  rec = new SR()
  rec.lang = lang(); rec.interimResults = true; rec.continuous = mode === 'dictate'
  const base = text.value ? text.value.replace(/\s*$/, ' ') : ''
  let said = ''
  rec.onresult = e => {
    let fin = '', mid = ''
    for (let i = 0; i < e.results.length; i++) {
      const r = e.results[i]
      if (r.isFinal) fin += r[0].transcript; else mid += r[0].transcript
    }
    said = fin
    speech.interim = mid
    text.value = (base + fin + mid).replace(/^\s+/, '')
  }
  rec.onerror = e => { speech.error = e.error === 'not-allowed' ? 'Microphone permission was denied' : (e.error || 'Voice input failed') }
  rec.onend = () => {
    const done = said.trim()
    speech.listening = false; speech.interim = ''; rec = null
    if (done && onFinal) onFinal(done)
  }
  speech.listening = true; speech.mode = mode
  try { rec.start() } catch (err) { speech.listening = false; speech.error = String(err?.message || err); return false }
  return true
}
export const stopListening = stopRec

// ---- voice chat: read the agent's replies aloud while it is on
const spoken = new Set()
let voiceText = null, voiceSend = null
const listenForVoice = () => listen(voiceText, { mode: 'voice', onFinal: t => { voiceText.value = ''; voiceSend(t) } })
export function speak(text) {
  if (!('speechSynthesis' in window) || !text) return
  const u = new SpeechSynthesisUtterance(String(text).replace(/[#*_`>|]/g, '').slice(0, 1200))
  u.lang = lang()
  // hands-free: listen again once the reply has been read
  u.onend = () => { if (speech.voice && !speech.listening && voiceText) listenForVoice() }
  window.speechSynthesis.speak(u)
}
export function toggleVoice(text, send) {
  speech.voice = !speech.voice
  if (!speech.voice) { stopRec(); try { window.speechSynthesis?.cancel() } catch {} return }
  // replies already on screen are not read again
  for (const e of store.current?.events || []) if (e.data?.event_id) spoken.add(e.data.event_id)
  voiceText = text; voiceSend = send
  if (!listenForVoice() && speech.error) speech.voice = false
}
// called by the session store for every assistant message
export function onAssistantMessage(d) {
  if (!speech.voice || !d?.event_id || spoken.has(d.event_id)) return
  spoken.add(d.event_id)
  speak(d.content)
}
