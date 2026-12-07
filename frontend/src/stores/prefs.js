// User-space preferences kept in localStorage; reactive so every composer shows the same state.
import { reactive, watch } from 'vue'
const ls = (k, d) => { try { return localStorage.getItem(k) ?? d } catch { return d } }
// Five thinking depths, in the order a person escalates: answer now -> think harder -> metacognition.
// The ids are what the backend's `thinking_mode` accepts (backend/app/agent/thinking.py).
export const THINKING = [
  { id: 'instant', level: 1, label: 'Instant', desc: 'One step, answer straight away' },
  { id: 'fast', level: 2, label: 'Fast', desc: 'Short plan, no self-check' },
  { id: 'balanced', level: 3, label: 'Balanced', desc: 'Plan, act, verify once' },
  { id: 'deep', level: 4, label: 'Deep', desc: 'Plan review, two checks, thinks before acting' },
  { id: 'max', level: 5, label: 'Max', desc: 'Metacognition every turn, goal check, three checks' },
]
// A depth without its own saved model placement borrows the neighbouring tier's (server does the same).
export const TIER_OF = { instant: 'fast', fast: 'fast', balanced: 'balanced', deep: 'deep', max: 'deep' }
export const prefs = reactive({ thinking: ls('thinking_mode', 'fast') })
watch(() => prefs.thinking, v => { try { localStorage.setItem('thinking_mode', v) } catch {} })
export const thinkingLabel = () => (THINKING.find(t => t.id === prefs.thinking) || THINKING[1]).label
export const thinkingLevel = () => (THINKING.find(t => t.id === prefs.thinking) || THINKING[1]).level
