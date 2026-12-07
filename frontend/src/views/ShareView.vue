<script setup>
// Public, read-only task view: #/share/<token>.
// No websocket and no sign-in. The backend hands back the persisted event log
// (GET /api/v1/share/<token>, credentials already masked) and this view rebuilds the task with the
// same reducer the live screen uses, revealing events as the replay advances — like the live
// share page, playback moves through the real recording rather than animating a mock-up.
import { ref, computed, onMounted, onBeforeUnmount, watch } from 'vue'
import ChatColumn from '../components/task/ChatColumn.vue'
import ComputerPanel from '../components/task/ComputerPanel.vue'
import { newState, apply } from '../stores/session.js'

const props = defineProps({ token: { type: String, required: true } })

const wide = typeof window === 'undefined' ? true : window.innerWidth > 900
const showComputer = ref(wide)
const maximized = ref(false)

const payload = ref(null)
const events = ref([])          // [{event, data, ts}]
const err = ref('')
const loading = ref(true)
const shown = ref(0)            // events revealed so far
const playing = ref(false)
const speed = ref(1)
const chosenTool = ref(null)
const openFile = ref(null)
let timer = null

const state = ref(newState('shared', 'Shared task'))

function rebuild(n) {
  const s = newState('share-' + props.token, payload.value?.session?.title || 'Shared task')
  for (let i = 0; i < n; i++) {
    const e = events.value[i]
    apply(s, e.event, { ...e.data, event_id: e.data?.event_id || 'sh-' + i })
  }
  s.status = n >= events.value.length ? (s.status === 'running' ? 'completed' : s.status) : 'running'
  if (payload.value?.session?.created) s.startedAt = payload.value.session.created * 1000
  state.value = s
}
watch(shown, n => rebuild(n))

const total = computed(() => events.value.length)
const s = computed(() => state.value)
const title = computed(() => payload.value?.session?.title || s.value.title || 'Shared task')
const planSteps = computed(() => (s.value.plan || []).map(p => ({ id: p.id, description: p.description, status: p.status })))
const panelSteps = computed(() => (s.value.plan || []).map(p => ({ id: p.id, description: p.description, status: p.status })))
const modelShort = computed(() => {
  const m = s.value.model?.model || ''
  return m ? (m.split('/').pop() || '').replace(/:.*/, '') : ''
})
const pct = computed(() => (total.value ? (shown.value / total.value) * 100 : 0))
const atEnd = computed(() => shown.value >= total.value)

function stop() { playing.value = false; clearInterval(timer); timer = null }

function gapAfter(i) {
  const a = events.value[i]?.ts || 0, b = events.value[i + 1]?.ts || a
  return Math.max(140, Math.min(1400, (b - a) / speed.value))
}
function tick() {
  if (shown.value >= total.value) { stop(); return }
  const wait = gapAfter(shown.value)
  shown.value++
  clearTimeout(timer)
  timer = setTimeout(tick, wait)
}
function play() {
  if (atEnd.value) shown.value = 0
  playing.value = true
  clearTimeout(timer)
  clearInterval(timer)
  timer = setTimeout(tick, 200)
}
function toggle() { playing.value ? stop() : play() }
function stepBy(d) { stop(); shown.value = Math.max(0, Math.min(total.value, shown.value + d)) }
function jumpEnd() { stop(); shown.value = total.value }
function onTrack(e) {
  stop()
  const r = e.currentTarget.getBoundingClientRect()
  shown.value = Math.round(Math.max(0, Math.min(1, (e.clientX - r.left) / r.width)) * total.value)
}
function setSpeed(v) { speed.value = v; if (playing.value) { stop(); play() } }
const selectTool = id => { chosenTool.value = id; openFile.value = null; showComputer.value = true }
const copyLink = () => { try { navigator.clipboard?.writeText(location.href) } catch {} }
const closePanel = () => { showComputer.value = false; maximized.value = false }

async function load() {
  loading.value = true
  try {
    const r = await fetch(`/api/v1/share/${encodeURIComponent(props.token)}`)
    if (r.status === 404) { err.value = 'This share link is not available. It may have been revoked by its owner.'; return }
    if (!r.ok) throw new Error('HTTP ' + r.status)
    payload.value = await r.json()
    const raw = (payload.value.events || []).map(e => ({
      event: e.event, data: e.data || {},
      ts: e.data?.ts_ms || ((e.data?.timestamp || 0) * 1000)
    }))
    events.value = raw
    shown.value = total.value            // open at the end, like a finished share page
    rebuild(shown.value)
  } catch (e) {
    err.value = 'Could not load this shared task (' + (e.message || e) + ').'
  } finally {
    loading.value = false
  }
}
onMounted(load)
onBeforeUnmount(stop)
</script>

<template>
  <div class="share" :class="{ split: showComputer && s && !err, max: maximized }">
    <div class="chatcol" data-test="chat-col">
      <header data-test="share-header">
        <a class="mark" href="#/" aria-label="Home" title="Home">
          <svg width="18" height="18" viewBox="0 0 22 22" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round"><path d="M11 2.6l8.4 8.4-8.4 8.4L2.6 11z M11 7.1l3.9 3.9-3.9 3.9-3.9-3.9z"/></svg>
        </a>
        <span class="chip" data-test="share-badge">Shared task</span>
        <p class="ttl" :title="title" data-test="share-title">{{ title }}</p>
        <div class="hr">
          <button class="ib" aria-label="Copy share link" title="Copy share link" data-test="share-copy" @click="copyLink">
            <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.3" stroke-linecap="round" stroke-linejoin="round"><path d="M6.6 9.4a2.6 2.6 0 0 0 3.7 0l2-2a2.6 2.6 0 0 0-3.7-3.7l-1 1"/><path d="M9.4 6.6a2.6 2.6 0 0 0-3.7 0l-2 2a2.6 2.6 0 0 0 3.7 3.7l1-1"/></svg>
          </button>
          <button v-if="!showComputer" class="ib" aria-label="Show computer" title="Show computer" data-test="share-show-computer" @click="showComputer = true">
            <svg width="17" height="17" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.3" stroke-linecap="round"><rect x="2" y="3" width="12" height="8.4" rx="1.4"/><path d="M6 14h4M8 11.4V14"/></svg>
          </button>
        </div>
      </header>

      <div v-if="loading" class="state" data-test="share-loading">Loading shared task…</div>
      <div v-else-if="err" class="state state--err" data-test="share-error">{{ err }}</div>

      <div v-else class="chatwrap">
        <ChatColumn :events="s.events" :steps="s.plan" :step-items="s.stepItems" :tools="s.tools"
          :subagents="s.subagents" :model-short="modelShort" :readonly="true"
          :tail="showComputer ? 120 : 150" :split="showComputer"
          :selected-tool-id="chosenTool" @select-tool="selectTool" />
        <div class="bottom">
          <div class="rbar" data-test="replay-bar">
            <button class="rb" aria-label="Back one event" data-test="replay-back" @click="stepBy(-1)">
              <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M3.4 3v10"/><path d="M12.6 3.6L5.8 8l6.8 4.4z"/></svg>
            </button>
            <button class="rb" :aria-label="playing ? 'Pause' : 'Play'" data-test="replay-play" @click="toggle">
              <svg v-if="playing" width="16" height="16" viewBox="0 0 16 16" fill="currentColor"><rect x="4" y="3" width="3" height="10" rx="1"/><rect x="9" y="3" width="3" height="10" rx="1"/></svg>
              <svg v-else width="16" height="16" viewBox="0 0 16 16" fill="currentColor"><path d="M5 3.4l8 4.6-8 4.6z"/></svg>
            </button>
            <button class="rb" aria-label="Forward one event" data-test="replay-next" @click="stepBy(1)">
              <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M12.6 3v10"/><path d="M3.4 3.6L10.2 8l-6.8 4.4z"/></svg>
            </button>
            <div class="track" role="slider" tabindex="0" aria-label="Replay position" data-test="replay-track"
              :aria-valuenow="shown" aria-valuemin="0" :aria-valuemax="total"
              @click="onTrack" @keydown.left.prevent="stepBy(-1)" @keydown.right.prevent="stepBy(1)">
              <div class="fill" :style="{ width: pct + '%' }" />
              <span class="knob" :style="{ left: pct + '%' }" />
            </div>
            <span class="count" data-test="replay-count">{{ shown }} / {{ total }}</span>
            <div class="speeds">
              <button v-for="v in [1, 2, 4]" :key="v" class="sp" :class="{ on: speed === v }" :data-test="'speed-' + v"
                @click="setSpeed(v)">{{ v }}×</button>
            </div>
            <button class="live" :class="{ on: atEnd }" data-test="replay-live" @click="jumpEnd">End</button>
          </div>
          <p class="ro-note">Read-only shared task · credentials are masked</p>
        </div>
      </div>
    </div>

    <aside v-if="showComputer && !err && !loading" class="computer" data-test="computer">
      <ComputerPanel owner-name="Agent" :events="s.events" :steps="panelSteps" :selected-tool-id="chosenTool"
        :file-to-open="openFile" @close="closePanel" @maximize="maximized = !maximized" />
    </aside>
  </div>
</template>

<style scoped>
.share{display:grid;grid-template-columns:1fr;height:100%;background:var(--bg);overflow:hidden;font-family:var(--font-ui-ref)}
.share.split{grid-template-columns:1fr 1fr}
.share.split.max{grid-template-columns:0 1fr}
.chatcol{min-width:0;display:flex;flex-direction:column;height:100%;min-height:0}
header{position:relative;display:flex;align-items:center;gap:8px;height:52px;padding:10px 20px;flex:none;background:var(--bg)}
.share.split header{height:48px;padding:8px 20px}
.mark{width:20px;height:20px;display:inline-flex;align-items:center;justify-content:center;color:var(--text);flex:none;text-decoration:none}
.chip{font-size:12px;line-height:16px;color:var(--accent);border:1px solid rgba(0,129,242,.28);border-radius:6px;padding:2px 6px;flex:none}
.ttl{position:absolute;left:0;right:0;margin:0;padding:0 240px;text-align:center;font-size:16px;line-height:22px;font-weight:600;color:var(--text);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;pointer-events:none}
.share.split .ttl{position:static;padding:0;text-align:left;flex:1;min-width:0;margin-left:2px}
.hr{position:relative;margin-left:auto;display:flex;align-items:center;gap:8px;z-index:1}
.ib{width:32px;height:32px;border:0;background:none;border-radius:8px;color:var(--text-2);display:inline-flex;align-items:center;justify-content:center}
.ib:hover{background:rgba(0,0,0,.04)}
.state{padding:64px 24px;text-align:center;color:var(--text-3);font-size:14px}
.state--err{color:var(--err)}
.chatwrap{position:relative;flex:1;min-height:0}
.bottom{position:absolute;left:0;right:0;bottom:0;padding:0 0 10px;pointer-events:none}
.rbar{pointer-events:auto;width:calc(100% - 48px);max-width:776px;margin:0 auto;display:flex;align-items:center;gap:8px;height:48px;padding:8px 12px;background:#fff;border:1px solid var(--border);border-radius:12px;box-shadow:0 8px 16px rgba(0,0,0,.03)}
.rb{width:24px;height:24px;border:0;background:none;color:var(--text-2);display:inline-flex;align-items:center;justify-content:center;padding:0;flex:none}
.rb:hover{color:var(--text)}
.track{position:relative;flex:1;height:4px;border-radius:9999px;background:rgba(55,53,47,.08);cursor:pointer;min-width:60px}
.fill{position:absolute;inset:0 auto 0 0;background:var(--accent);border-radius:9999px}
.knob{position:absolute;top:50%;width:12px;height:12px;margin-left:-6px;transform:translateY(-50%);border-radius:9999px;background:var(--accent);pointer-events:none}
.count{font-size:12px;line-height:16px;color:var(--text-3);font-variant-numeric:tabular-nums;flex:none;min-width:52px;text-align:right}
.speeds{display:flex;gap:2px;flex:none}
.sp{border:0;background:none;border-radius:6px;padding:3px 6px;font-size:12px;line-height:16px;color:var(--text-3)}
.sp.on{background:rgba(55,53,47,.08);color:var(--text)}
.live{border:1px solid var(--border);background:#fff;border-radius:999px;padding:3px 10px;font-size:12px;line-height:16px;color:var(--text-2);flex:none}
.live.on{border-color:rgba(0,129,242,.28);color:var(--accent)}
.ro-note{margin:6px auto 0;max-width:776px;width:calc(100% - 48px);font-size:11px;line-height:16px;color:var(--text-3);text-align:center}
.computer{position:relative;min-width:0;height:100%;overflow:hidden}
@media (max-width:900px){
  .share.split{grid-template-columns:1fr}
  .share.split .chatcol{display:none}
  header{padding:10px 12px}
  .ttl{position:static;flex:1;min-width:0;padding:0;font-size:15px;text-align:left}
  .rbar,.ro-note{width:calc(100% - 24px)}
  .speeds{display:none}
}
</style>
