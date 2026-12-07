// User-space preferences kept in localStorage; reactive so every composer shows the same state.
import { reactive, watch } from 'vue'
const ls = (k, d) => { try { return localStorage.getItem(k) ?? d } catch { return d } }
export const THINKING = [
  { id: 'fast', label: 'Fast', desc: 'Short plan, no self-check' },
  { id: 'balanced', label: 'Balanced', desc: 'Plan, act, verify once' },
  { id: 'deep', label: 'Deep', desc: 'Reviews the plan, verifies twice, model thinks' },
]
export const prefs = reactive({ thinking: ls('thinking_mode', 'fast') })
watch(() => prefs.thinking, v => { try { localStorage.setItem('thinking_mode', v) } catch {} })
export const thinkingLabel = () => (THINKING.find(t => t.id === prefs.thinking) || THINKING[0]).label
