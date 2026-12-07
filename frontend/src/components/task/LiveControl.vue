<script setup>
import { t } from '../../lib/i18n.js'
// Take control / live view of the task's machine, inside the Computer panel's Browser tab.
//   * kubernetes (mode=novnc): a real noVNC desktop in an iframe (Route, WebSocket passed through).
//   * local (mode=screenshot): no desktop exists, so the live frame itself is the control surface —
//     clicks, keys, typing and scrolling are posted to /api/v1/sandbox/{sid}/input and each answer
//     carries a fresh screenshot.
// The panel never pretends: when the backend has no live machine, it says so instead of showing a
// frozen image as if it were live.
import { ref, watch, onMounted, onBeforeUnmount, nextTick } from 'vue'

const props = defineProps({
  sessionId: { type: String, required: true },
  frame: { type: String, default: '' },      // the agent's newest screenshot (empty while the timeline is scrubbed back)
  secretInput: { type: Boolean, default: false },
})
const emit = defineEmits(['close'])

const info = ref(null)
const frameUrl = ref(props.frame || '')
const busy = ref(false)
const err = ref('')
const text = ref('')
const wrap = ref(null)
let alive = true

async function load() {
  try {
    const r = await fetch(`/api/v1/sandbox/${props.sessionId}/vnc`)
    if (r.status === 404) throw new Error('This task’s computer is no longer running.')
    if (!r.ok) throw new Error('HTTP ' + r.status)
    if (!alive) return
    info.value = await r.json()
    await nextTick()
    wrap.value?.focus?.()
    // opened before the agent's first screenshot landed: ask the page for one instead of waiting
    if (info.value?.mode !== 'novnc' && !frameUrl.value) send({ action: 'screenshot' })
  } catch (e) { err.value = e.message || String(e) }
}
// the agent keeps browsing while the user watches: its newer frames repaint the surface
let seen = props.frame || ''
watch(() => props.frame, f => { if (f && f !== seen) { seen = f; frameUrl.value = f } })
onMounted(load)
onBeforeUnmount(() => { alive = false })

async function send(body) {
  if (busy.value || !alive) return false
  busy.value = true
  try {
    const r = await fetch(`/api/v1/sandbox/${props.sessionId}/input`, {
      method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(body)
    })
    const j = await r.json().catch(() => ({}))
    if (!r.ok) throw new Error(j.detail || ('HTTP ' + r.status))
    if (j.screenshot_url) frameUrl.value = j.screenshot_url
    err.value = ''
    return true
  } catch (e) {
    err.value = e.message || String(e)
    return false
  } finally { busy.value = false }
}

function click(e) {
  const r = e.currentTarget.getBoundingClientRect()
  send({ action: 'click', nx: (e.clientX - r.left) / r.width, ny: (e.clientY - r.top) / r.height })
}
function wheel(e) {
  e.preventDefault()
  send({ action: 'scroll', dy: e.deltaY })
}
const SPECIAL = new Set(['Enter', 'Tab', 'Escape', 'Backspace', 'Delete', 'ArrowUp', 'ArrowDown',
  'ArrowLeft', 'ArrowRight', 'PageUp', 'PageDown', 'Home', 'End'])
function key(e) {
  if (e.metaKey || e.ctrlKey || e.altKey) return       // let the browser keep its shortcuts
  if (['Shift', 'Control', 'Alt', 'Meta'].includes(e.key)) return
  e.preventDefault()
  if (SPECIAL.has(e.key)) return void send({ action: 'key', key: e.key })
  if (e.key.length === 1) send({ action: 'type', text: e.key })
}
async function submit() {
  const t = text.value.trim()
  if (!t) return
  text.value = ''
  if (await send({ action: 'type', text: t })) send({ action: 'key', key: 'Enter' })
}
</script>

<template>
  <div class="lc" data-test="live-control">
    <div class="lc__bar">
      <span class="lc__dot" :class="{ on: !err }" aria-hidden="true" />
      <span class="lc__mode" data-test="live-mode">{{ info?.mode === 'novnc' ? 'Live view (noVNC)' : 'Live view' }}</span>
      <button class="lc__btn" data-test="live-back" @click="send({ action: 'back' })">Back</button>
      <button class="lc__btn" data-test="live-refresh" @click="send({ action: 'reload' })">Reload</button>
      <span v-if="busy" class="lc__busy">sending…</span>
      <button class="lc__x" data-test="live-stop" @click="emit('close')">Stop</button>
    </div>
    <p v-if="err" class="lc__err" data-test="live-error">{{ err }}</p>
    <p v-else-if="info && info.mode !== 'novnc'" class="lc__hint">{{ info.reason }}</p>

    <iframe v-if="info?.mode === 'novnc'" :src="info.url" class="lc__frame" data-test="novnc-frame"
      title="Live desktop (noVNC)" />

    <div v-else ref="wrap" class="lc__wrap" tabindex="0" data-test="live-surface"
      @keydown="key" @wheel="wheel" @click="wrap?.focus?.()">
      <img v-if="frameUrl" :src="frameUrl" class="lc__shot" data-test="live-frame" alt="Live screenshot — click to control" @click="click" />
      <div v-else class="lc__empty">{{ t('Waiting for the first frame…') }}</div>
    </div>

    <form v-if="info?.mode !== 'novnc'" class="lc__type" @submit.prevent="submit">
      <input v-model="text" :type="secretInput ? 'password' : 'text'" :autocomplete="secretInput ? 'off' : undefined"
        data-test="live-type" placeholder="Type into the page, Enter to submit" aria-label="Type into the page" />
      <button type="submit">Send</button>
    </form>
  </div>
</template>

<style scoped>
.lc{position:absolute;inset:0;display:flex;flex-direction:column;background:#181a1f;color:#e7e9ee;min-height:0}
.lc__bar{display:flex;align-items:center;gap:8px;height:36px;padding:0 10px;flex:none;background:#111318;border-bottom:1px solid rgba(255,255,255,.08);font-size:12px}
.lc__dot{width:7px;height:7px;border-radius:50%;background:#8b8f98}
.lc__dot.on{background:#3ddc84;box-shadow:0 0 0 3px rgba(61,220,132,.18)}
.lc__mode{color:#e7e9ee;font-weight:500}
.lc__btn{border:1px solid rgba(255,255,255,.14);background:rgba(255,255,255,.04);color:#cfd3dc;border-radius:6px;padding:2px 8px;font-size:11px;line-height:16px}
.lc__btn:hover{background:rgba(255,255,255,.1);color:#fff}
.lc__busy{color:#9aa0ab;font-size:11px}
.lc__x{margin-left:auto;border:0;background:none;color:#cfd3dc;font-size:11px;padding:2px 6px;border-radius:6px}
.lc__x:hover{background:rgba(255,255,255,.1);color:#fff}
.lc__hint{margin:0;padding:6px 10px;font-size:11px;line-height:16px;color:#9aa0ab;background:#14161b;border-bottom:1px solid rgba(255,255,255,.06)}
.lc__err{margin:0;padding:6px 10px;font-size:12px;line-height:16px;color:#ff8d7a;background:#241416}
.lc__wrap{flex:1;min-height:0;overflow:auto;outline:0;cursor:crosshair}
.lc__shot{display:block;width:100%;height:auto}
.lc__frame{flex:1;min-height:0;width:100%;border:0;background:#000}
.lc__empty{margin:auto;padding:40px;text-align:center;color:#9aa0ab;font-size:12px}
.lc__type{display:flex;gap:6px;padding:6px 8px;flex:none;background:#111318;border-top:1px solid rgba(255,255,255,.08)}
.lc__type input{flex:1;min-width:0;border:1px solid rgba(255,255,255,.12);background:#1b1e24;color:#e7e9ee;border-radius:6px;padding:5px 8px;font-size:12px;font-family:inherit;outline:0}
.lc__type input::placeholder{color:#7b808c}
.lc__type button{border:1px solid rgba(255,255,255,.14);background:rgba(255,255,255,.06);color:#e7e9ee;border-radius:6px;padding:0 10px;font-size:12px}
</style>
