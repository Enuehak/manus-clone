<script setup>
// Public, read-only task view: #/share/<token>.
// No websocket and no sign-in. The backend hands back the persisted event log
// (GET /api/v1/share/<token>, credentials already masked) and this view rebuilds the task with the
// same reducer the live screen uses, revealing events as the replay advances — like the live
// share page, playback moves through the real recording rather than animating a mock-up.
import { ref, computed, onMounted, onBeforeUnmount, watch, nextTick } from 'vue'
import ChatColumn from '../components/task/ChatColumn.vue'
import ComputerPanel from '../components/task/ComputerPanel.vue'
import PlanSteps from '../components/thinking/PlanSteps.vue'
import '../components/thinking/animations.css'
import { modelLabel, modelBadge } from '../lib/modelLabel.js'
import { newState, apply } from '../stores/session.js'
import { t } from '../lib/i18n.js'
import logoSvg from '../assets/manus-logo.svg?raw'

const props = defineProps({ token: { type: String, required: true } })

const wide = typeof window === 'undefined' ? true : window.innerWidth > 900
const showComputer = ref(wide)
const maximized = ref(false)
const phoneQuery = typeof matchMedia === 'function' ? matchMedia('(width < 768px)') : null
const phone = ref(Boolean(phoneQuery?.matches))
const updatePhone = e => { phone.value = e.matches }
onMounted(() => phoneQuery?.addEventListener('change', updatePhone))
onBeforeUnmount(() => phoneQuery?.removeEventListener('change', updatePhone))

const payload = ref(null)
const events = ref([])          // [{event, data, ts}]
const err = ref('')
const loading = ref(true)
const shown = ref(0)            // events revealed so far
const playing = ref(false)
const speed = ref(1)
const chosenTool = ref(null)
const openFile = ref(null)
const more = ref(false)
const moreButton = ref(null)
const computer = ref(null)
let computerBack = null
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
const MAP = { pending: 'todo', running: 'doing', completed: 'done', failed: 'failed' }
const planSteps = computed(() => (s.value.plan || []).map(p => ({ id: p.id, title: p.description, status: MAP[p.status] || 'todo', description: p.description, raw: p.status })))
const panelSteps = computed(() => (s.value.plan || []).map(p => ({ id: p.id, description: p.description, status: p.status })))
const lastTool = computed(() => s.value.events.findLast(e => e.type === 'tool')?.data)
const thumbText = computed(() => {
  const d = lastTool.value
  const content = d?.content?.content || d?.args?.content || d?.args?.command
  return typeof content === 'string' ? content.slice(0, 600) : ''
})
const modelShort = computed(() => payload.value?.session?.model_badge || modelBadge(s.value.model))
const modelText = computed(() => payload.value?.session?.model_label
  || modelLabel(s.value.model))
const currentStep = computed(() => { const pl = s.value.plan || []; return pl.find(p => p.status === 'running') || [...pl].reverse().find(p => p.status === 'completed' || p.status === 'failed') })
const pct = computed(() => (total.value ? (shown.value / total.value) * 100 : 0))
const atEnd = computed(() => shown.value >= total.value)
const replaying = ref(false)     // transport controls are up (Watch again pressed, or scrubbing)
const home = () => { location.hash = '#/' }
const computerTitle = t("Agent's computer")

function stop() { playing.value = false; clearInterval(timer); timer = null }

function gapAfter(i) {
  const a = events.value[i]?.ts || 0, b = events.value[i + 1]?.ts || a
  return Math.max(140, Math.min(1400, (b - a) / speed.value))
}
function tick() {
  if (shown.value >= total.value) { stop(); replaying.value = false; return }
  const wait = gapAfter(shown.value)
  shown.value++
  clearTimeout(timer)
  timer = setTimeout(tick, wait)
}
function play() {
  if (atEnd.value) shown.value = 0
  replaying.value = true
  playing.value = true
  clearTimeout(timer)
  clearInterval(timer)
  timer = setTimeout(tick, 200)
}
function watchAgain() {
  if (phone.value && replaying.value) jumpEnd()
  else play()
}
function toggle() { playing.value ? stop() : play() }
function stepBy(d) { stop(); shown.value = Math.max(0, Math.min(total.value, shown.value + d)) }
function jumpEnd() {
  stop(); shown.value = total.value; replaying.value = false
  if (phone.value) nextTick(scrollToEnd)
}
function onTrack(e) {
  stop()
  const r = e.currentTarget.getBoundingClientRect()
  shown.value = Math.round(Math.max(0, Math.min(1, (e.clientX - r.left) / r.width)) * total.value)
}
function setSpeed(v) { speed.value = v; if (playing.value) { stop(); play() } }
function openComputer() {
  if (phone.value && !showComputer.value) computerBack = document.activeElement
  showComputer.value = true
}
const openFromThumb = () => { chosenTool.value = null; openFile.value = null; openComputer() }
const selectTool = id => { chosenTool.value = id; openFile.value = null; openComputer() }
const openInPanel = a => { openFile.value = { ...a };   // a fresh object, so clicking the same file again reopens it
   chosenTool.value = null; filesShown.value = null; openComputer() }
const filesShown = ref(null)   // attachments listed by "View all files in this task" (a page-wide dialog, as on the live share page)
const fileKey = f => f.asset || f.url || f.filename
const shareFiles = computed(() => {
  const files = new Map((payload.value?.files || []).map(f => [
    f.url, { filename: f.name, url: f.url, mime: f.mime, previewHtml: /^text\/html(?:;|$)/i.test(f.mime) },
  ]))
  const attachments = s.value.events.flatMap(e => e.data?.attachments || [])
  for (const f of attachments) {
    const key = fileKey(f)
    files.set(key, { ...files.get(key), ...f })
  }
  return [...files.values()]
})
const fdEl = ref(null)
let fdBack = null
watch(filesShown, (v, was) => {
  if (v && !was) { fdBack = document.activeElement; nextTick(() => fdEl.value?.querySelector('button')?.focus()) }
  else if (!v && was) { fdBack?.focus?.(); fdBack = null }
})
function fdKey(e) {
  if (e.key === 'Escape') { filesShown.value = null; return }
  if (e.key !== 'Tab') return
  const els = [...(fdEl.value?.querySelectorAll('button') || [])]
  if (!els.length) return
  const first = els[0], last = els[els.length - 1]
  if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus() }
  else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus() }
}
const copyLink = () => { try { navigator.clipboard?.writeText(location.href) } catch {} }
function dismissMore() {
  more.value = false
  moreButton.value?.focus()
}
function closePanel() {
  showComputer.value = false
  maximized.value = false
  if (phone.value) nextTick(() => { (computerBack?.isConnected ? computerBack : moreButton.value)?.focus() })
}
watch(showComputer, open => {
  if (open && phone.value) nextTick(() => computer.value?.querySelector('[data-test=pc-hide]')?.focus({ preventScroll: true }))
})

async function load() {
  loading.value = true
  try {
    if (props.token === 'demo' && new URLSearchParams(location.search).has('demo')) {
      // offline demo (?demo=1#/share/demo): the bundled recording, same frames the task demo replays
      const fx = (await import('../demo/share-fixture.json')).default
      const t0 = Date.parse(fx.source.created_at)
      payload.value = {
        session: { title: fx.source.title, created: t0 / 1000, model_label: fx.display?.model_label, model_badge: fx.display?.model_badge },
        events: fx.events.map(({ event, data, t_ms }) => ({ event, data: { ...data, ts_ms: t0 + t_ms } })),
      }
    } else {
      const r = await fetch(`/api/v1/share/${encodeURIComponent(props.token)}`)
      if (r.status === 404) { err.value = 'This share link is not available. It may have been revoked by its owner.'; return }
      if (!r.ok) throw new Error('HTTP ' + r.status)
      payload.value = await r.json()
    }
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

// Overlay scrollbar (live: 4px thumb, 2px from the edge, sized against the whole column incl. the header)
const col = ref(null)
const bar = ref({ show: false, top: 0, height: 0 })
let scroller = null, ro = null
function syncBar() {
  const el = scroller, c = col.value
  if (!el || !c) return
  const H = c.clientHeight, head = H - el.clientHeight, max = el.scrollHeight - el.clientHeight
  const height = Math.max(25, Math.round(H * H / (el.scrollHeight + head)))
  bar.value = { show: max > 1, height, top: max > 0 ? (el.scrollTop / max) * (H - height) : 0 }
}
function bindBar() {
  const el = col.value?.querySelector('[data-test=chat-scroll]')
  if (!el || el === scroller) return syncBar()
  scroller?.removeEventListener('scroll', syncBar)
  scroller = el
  el.addEventListener('scroll', syncBar, { passive: true })
  ro?.disconnect()
  ro = new ResizeObserver(syncBar)
  ro.observe(el)
  if (el.firstElementChild) ro.observe(el.firstElementChild)
  syncBar()
}
watch([loading, shown, showComputer], () => nextTick(bindBar), { flush: 'post' })
function scrollToEnd() {
  const el = col.value?.querySelector('[data-test=chat-scroll]')
  if (el) el.scrollTop = el.scrollHeight
}
watch(loading, async busy => {
  if (busy || !phone.value || err.value) return
  await nextTick()
  scrollToEnd()
}, { flush: 'post' })
onBeforeUnmount(() => { scroller?.removeEventListener('scroll', syncBar); ro?.disconnect() })
</script>

<template>
  <div class="share" :class="{ split: showComputer && s && !err, max: maximized }">
    <div ref="col" class="chatcol" data-test="chat-col" :inert="phone && showComputer && !loading && !err || undefined">
      <div v-if="bar.show" class="sbar" aria-hidden="true" :style="{ height: bar.height + 'px', transform: `translateY(${bar.top}px)` }" />
      <header data-test="share-header">
        <a class="mark" href="#/" aria-label="Home" title="Home">
          <span class="mobile-mark" v-html="logoSvg" aria-hidden="true" />
          <svg width="18" height="18" viewBox="0 0 22 22" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round"><path d="M11 2.6l8.4 8.4-8.4 8.4L2.6 11z M11 7.1l3.9 3.9-3.9 3.9-3.9-3.9z"/></svg>
        </a>
        <button class="model" data-test="share-badge" title="Shared task"><span>{{ modelText }}</span>
          <svg width="16" height="16" viewBox="0 0 24 25" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M6 10l6 6 6-6"/></svg>
        </button>
        <p class="ttl" :title="title" data-test="share-title">{{ title }}</p>
        <div class="hr">
          <button class="ib" aria-label="Copy share link" title="Copy share link" data-test="share-copy" @click="copyLink">
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71"/><path d="M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71"/></svg>
          </button>
          <button class="ib" :aria-label="showComputer ? 'Hide computer' : 'Show computer'" title="Files and computer" data-test="share-show-computer" @click="showComputer = !showComputer">
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M11.1 22H6a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h8a2.4 2.4 0 0 1 1.706.706l3.589 3.588A2.4 2.4 0 0 1 20 8v3.25"/><path d="M14 2v5a1 1 0 0 0 1 1h5"/><path d="m21 22-2.88-2.88"/><circle cx="16" cy="17" r="3"/></svg>
          </button>
          <button ref="moreButton" class="ib" :aria-label="phone ? t('More') : 'Replay controls'" :title="phone ? t('More') : 'Replay controls'"
            :aria-expanded="phone ? more : undefined" data-test="share-more" @click="phone ? more = !more : replaying = !replaying" @keydown.escape="dismissMore">
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="1"/><circle cx="19" cy="12" r="1"/><circle cx="5" cy="12" r="1"/></svg>
          </button>
          <a class="signin" href="#/" data-test="share-signin">{{ t('Sign in') }}</a>
          <template v-if="phone && more">
            <div class="more-backdrop" aria-hidden="true" @click="dismissMore" />
            <div class="more-menu" @keydown.escape.stop="dismissMore">
              <button @click="copyLink(); dismissMore()">{{ t('Copy link') }}</button>
              <button @click="dismissMore(); filesShown = shareFiles">{{ t('View all files') }}</button>
            </div>
          </template>
        </div>
      </header>

      <div v-if="loading" class="state" data-test="share-loading">Loading shared task…</div>
      <div v-else-if="err" class="state state--err" data-test="share-error">{{ err }}</div>

      <div v-else class="chatwrap">
        <ChatColumn :events="s.events" :steps="s.plan" :step-items="s.stepItems" :tools="s.tools"
          :subagents="s.subagents" :model-short="modelShort" :readonly="true"
          :tail="phone ? (atEnd && !replaying ? 174.5 : 132) : showComputer ? 148 : 150"
          :split="showComputer && !phone" :phone-share="phone"
          :selected-tool-id="chosenTool" @select-tool="selectTool" @open-file="openInPanel" @open-files="l => filesShown = l || []" @branch="home" />
        <div class="bottom">
          <div v-if="phone || atEnd && !replaying" class="bbar" :data-test="replaying ? 'replay-bar' : 'replay-done'">
            <PlanSteps v-if="atEnd && !replaying && planSteps.length && (!showComputer || phone)" class="planner" :steps="planSteps" :default-open="false"
              title="Task progress" :current="currentStep?.description || ''">
              <template v-if="phone" #thumbnail>
                <button class="computer-thumb" type="button" :aria-label="t('Show computer')" data-test="share-computer-thumb" @click="openFromThumb">
                  <pre v-if="thumbText" aria-hidden="true">{{ thumbText }}</pre>
                  <svg v-else width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" aria-hidden="true"><rect x="3" y="3" width="18" height="14" rx="2"/><path d="M8 21h8m-4-4v4"/></svg>
                </button>
              </template>
            </PlanSteps>
            <div class="done" :class="{ attached: planSteps.length && !showComputer }">
              <span class="mobile-mark" v-html="logoSvg" aria-hidden="true" />
              <svg class="done__mark" width="18" height="18" viewBox="0 0 22 22" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round" aria-hidden="true"><path d="M11 2.6l8.4 8.4-8.4 8.4L2.6 11z M11 7.1l3.9 3.9-3.9 3.9-3.9-3.9z"/></svg>
              <p>{{ t(replaying ? 'Agent is replaying the task...' : 'Agent task replay completed.') }}</p>
              <button class="again" :data-test="replaying ? 'replay-live' : 'replay-again'" @click="watchAgain">{{ t(replaying ? 'Go to result' : 'Watch again') }}</button>
              <button class="try" data-test="replay-try" @click="home">
                <svg class="try-icon" width="30" height="24" viewBox="0 0 30 24" fill="none" stroke="currentColor" stroke-width="1.35" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                  <path d="M14.8 18.3c-2.2 4-7.4 3.3-9.6.9l-3.5-4.3c-1.1-1.4.3-2.6 1.6-1.6l2.5 2.1L2.4 7c-.5-1.3 1.2-2 1.8-.8l2.4 4.6-1.7-6.3c-.4-1.3 1.4-1.9 1.9-.6l2.2 5.8-.8-5.1c-.2-1.4 1.6-1.8 2-.4l1.4 5.6.2-3.1c.2-1.4 2-1.3 2 .1l.2 5.5"/>
                  <path d="M14.9 18.3c2.2 4 7.4 3.3 9.6.9l3.5-4.3c1.1-1.4-.3-2.6-1.6-1.6l-2.5 2.1L27.3 7c.5-1.3-1.2-2-1.8-.8l-2.4 4.6 1.7-6.3c.4-1.3-1.4-1.9-1.9-.6l-2.2 5.8.8-5.1c.2-1.4-1.6-1.8-2-.4l-1.4 5.6-.2-3.1c-.2-1.4-2-1.3-2 .1l-.2 5.5"/>
                </svg>
                {{ t('Try it yourself') }}
              </button>
            </div>
          </div>
          <div v-else class="rbar" data-test="replay-bar">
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
          <p v-if="!phone && (!atEnd || replaying)" class="ro-note">Read-only shared task · credentials are masked</p>
        </div>
      </div>
    </div>

    <div v-if="filesShown" class="filesdialog" data-test="files-dialog" @click.self="filesShown = null">
      <div ref="fdEl" class="fd" role="dialog" aria-modal="true" aria-label="Files in this task" @keydown="fdKey">
        <header><b>Files in this task</b><button aria-label="Close" @click="filesShown = null">✕</button></header>
        <button v-for="f in filesShown" :key="fileKey(f)" class="fdrow" @click="openInPanel(f)">
          <span class="fdname">{{ f.title || f.filename }}</span><span class="fdmeta">{{ f.filename }}</span>
        </button>
        <p v-if="!filesShown.length" class="fdempty">No files yet.</p>
      </div>
    </div>

    <Transition name="pc">
      <aside v-if="showComputer && !err && !loading" ref="computer" class="computer" data-test="computer"
        :role="phone ? 'dialog' : undefined" :aria-modal="phone || undefined"
        :aria-label="phone ? computerTitle : undefined" @keydown.esc="phone && closePanel()">
        <ComputerPanel owner-name="Agent" :events="s.events" :steps="panelSteps" :selected-tool-id="chosenTool"
          :file-to-open="openFile" :phone-sheet="phone" @close="closePanel" @maximize="maximized = !maximized" />
      </aside>
    </Transition>
  </div>
</template>

<style scoped>
.share{display:grid;grid-template-columns:minmax(0,1fr) 0%;transition:grid-template-columns var(--dur-panel) var(--ease-panel);height:100%;background:var(--bg);overflow:hidden;font-family:var(--font-ui-ref)}
.share.split{grid-template-columns:minmax(0,1fr) 50%}
.share.split.max{grid-template-columns:minmax(0,0fr) 100%}
.share.split.max .chatcol{overflow:hidden;visibility:hidden}
.chatcol{position:relative;min-width:0;display:flex;flex-direction:column;height:100%;min-height:0}
.sbar{position:absolute;top:0;right:4px;width:8px;z-index:5;pointer-events:none}
.sbar::before{content:"";position:absolute;inset:2px;border-radius:7px;background:var(--text-3);opacity:.5}
header{position:relative;display:flex;align-items:center;gap:8px;height:52px;padding:10px 20px;flex:none;background:var(--bg)}
.share.split header{height:48px;padding:10px 16px}
.share.split .mark{width:28px;height:28px}
.share.split .mark svg{width:22px;height:22px}
.share.split .ib{width:28px;height:28px;border-radius:6px}
.share.split .signin,.share.split [data-test=share-copy],.share.split [data-test=share-show-computer]{display:none}
.share.split .bbar{width:calc(100% - 24px);max-width:none}
.mark{width:20px;height:20px;display:inline-flex;align-items:center;justify-content:center;color:var(--text);flex:none;text-decoration:none}
.model{display:inline-flex;align-items:center;gap:5px;height:22px;padding:0 0 0 12px;border:0;background:none;font-size:18px;line-height:22px;font-weight:500;color:var(--text)}
.model svg{color:var(--text-3);margin-top:1px}
.share.split .model{display:none}
.ttl{position:absolute;left:0;right:0;margin:0;padding:0 240px;text-align:center;font-size:16px;line-height:22px;font-weight:600;letter-spacing:-.304px;color:var(--text);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;pointer-events:none}
.share.split .ttl{position:static;padding:0;text-align:left;flex:1;min-width:0;margin-left:-4px}
.hr{position:relative;margin-left:auto;display:flex;align-items:center;gap:4px;z-index:1}
.ib{width:32px;height:32px;border:0;background:none;border-radius:8px;color:var(--text-2);display:inline-flex;align-items:center;justify-content:center}
.ib:hover{background:var(--a04)}
.signin{margin-left:6px;height:28px;min-width:64px;padding:0 8px;border-radius:8px;background:var(--btn-black);color:var(--on-black);font-size:13px;line-height:18px;font-weight:500;display:inline-flex;align-items:center;justify-content:center;text-decoration:none;white-space:nowrap}
.signin:hover{opacity:.9}
.state{padding:64px 24px;text-align:center;color:var(--text-3);font-size:14px}
.state--err{color:var(--err)}
.chatwrap{position:relative;flex:1;min-height:0}
.bottom{position:absolute;left:0;right:0;bottom:0;padding:0 0 12px;pointer-events:none;background:linear-gradient(to top,var(--bg) 40px,transparent 40px)}
.bbar{width:calc(100% - 48px);max-width:776px;margin:0 auto;pointer-events:auto}
.planner{margin-bottom:-20px;position:relative;z-index:2}
.done{position:relative;display:flex;align-items:center;gap:8px;height:56px;border:1px solid var(--border);border-radius:12px;background:var(--surface);padding:9px 12px 9px 16px}
.done.attached{z-index:3}
.done__mark{flex:none;width:24px;color:var(--text)}
.done p{flex:1;min-width:0;margin:0 0 0 -6px;font-size:14px;line-height:20px;color:var(--text);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.again,.try{flex:none;height:36px;font:inherit;font-size:14px;line-height:20px;font-weight:500;white-space:nowrap}
.again{padding:6px 14px;border:1px solid var(--a12);border-radius:8px;background:var(--surface);color:var(--text)}
.again:hover{background:var(--a04)}
.try{padding:8px 12px;border:0;border-radius:10px;background:var(--btn-black);color:var(--on-black)}
.try:hover{opacity:.9}
.rbar{pointer-events:auto;width:calc(100% - 48px);max-width:776px;margin:0 auto;display:flex;align-items:center;gap:8px;height:48px;padding:8px 12px;background:var(--surface);border:1px solid var(--border);border-radius:12px;box-shadow:0 8px 16px rgba(0,0,0,.03)}
.rb{width:24px;height:24px;border:0;background:none;color:var(--text-2);display:inline-flex;align-items:center;justify-content:center;padding:0;flex:none}
.rb:hover{color:var(--text)}
.track{position:relative;flex:1;height:4px;border-radius:9999px;background:var(--t08);cursor:pointer;min-width:60px}
.fill{position:absolute;inset:0 auto 0 0;background:var(--accent);border-radius:9999px}
.knob{position:absolute;top:50%;width:12px;height:12px;margin-left:-6px;transform:translateY(-50%);border-radius:9999px;background:var(--accent);pointer-events:none}
.count{font-size:12px;line-height:16px;color:var(--text-3);font-variant-numeric:tabular-nums;flex:none;min-width:52px;text-align:right}
.speeds{display:flex;gap:2px;flex:none}
.sp{border:0;background:none;border-radius:6px;padding:3px 6px;font-size:12px;line-height:16px;color:var(--text-3)}
.sp.on{background:var(--t08);color:var(--text)}
.live{border:1px solid var(--border);background:var(--surface);border-radius:999px;padding:3px 10px;font-size:12px;line-height:16px;color:var(--text-2);flex:none}
.live.on{border-color:var(--ac28);color:var(--accent)}
.ro-note{margin:6px auto 0;max-width:776px;width:calc(100% - 48px);font-size:11px;line-height:16px;color:var(--text-3);text-align:center}
.computer{position:relative;min-width:0;height:100%;overflow:hidden}
.pc-enter-active,.pc-leave-active{transition:opacity var(--dur-panel) var(--ease-panel)}
.pc-enter-from,.pc-leave-to{opacity:0}
.filesdialog{animation:th-fade-in var(--dur-mask) ease both;position:fixed;inset:0;z-index:60;background:var(--mask);display:flex;align-items:center;justify-content:center;padding:24px}
.fd{animation:th-fade-in var(--dur-dialog) var(--ease-out-quint) both;width:420px;max-width:100%;max-height:80%;background:var(--surface);border-radius:12px;box-shadow:0 16px 48px rgba(0,0,0,.2);display:flex;flex-direction:column;padding:10px;gap:2px;overflow:auto}
.fd header{display:flex;align-items:center;justify-content:space-between;height:32px;padding:0 4px 0 8px;background:none}
.fd header b{font-size:14px;font-weight:600}
.fd header button{border:0;background:none;color:var(--text-3);width:24px;height:24px;border-radius:6px}
.fdrow{display:flex;flex-direction:column;gap:2px;text-align:left;border:0;background:none;border-radius:8px;padding:8px;font:inherit}
.fdrow:hover{background:var(--a04)}
.fdname{font-size:14px;line-height:20px;color:var(--text);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.fdmeta{font-size:12px;line-height:16px;color:var(--text-3)}
.fdempty{color:var(--text-3);font-size:14px;padding:8px;margin:0}
.mobile-mark,.try-icon{display:none}
@media (max-width:900px){
  .share.split{grid-template-columns:1fr}
  .share.split .chatcol{display:none}
  header{padding:10px 12px}
  .ttl{position:static;flex:1;min-width:0;padding:0;font-size:15px;text-align:left}
  .rbar,.ro-note,.bbar{width:calc(100% - 24px)}
  .model{font-size:16px;padding-left:8px}
  .speeds{display:none}
}
@media (width < 768px){
  .share,.share.split,.share.split.max{grid-template-columns:minmax(0,1fr)}
  .share.split .chatcol{display:flex}
  .share.split.max .chatcol{visibility:visible}
  .chatcol > header,.share.split .chatcol > header{height:48px;padding:0 16px 0 12px;background:transparent;z-index:6}
  .chatcol > header::before{content:"";position:absolute;inset:0;background:var(--bg);z-index:-1}
  .mark,.share.split .mark{width:24px;height:24px}
  .mark .mobile-mark{transform:translateX(4px)}
  .mobile-mark{display:flex;width:24px;height:24px;flex:none;color:var(--text)}
  .mark > svg,.done__mark,.model,.signin,[data-test=share-copy],[data-test=share-show-computer]{display:none}
  .ttl,.share.split .ttl{margin:0;font-size:16px}
  .hr{margin:0}
  .ib,.share.split .ib{width:28px;height:28px}
  .more-backdrop{position:fixed;inset:0}
  .more-menu{position:absolute;z-index:1;top:34px;right:0;min-width:160px;padding:4px;background:var(--surface);border:1px solid var(--border);border-radius:12px;box-shadow:0 8px 24px var(--mask)}
  .more-menu button{display:block;width:100%;padding:8px 10px;border:0;border-radius:6px;background:none;color:var(--text);text-align:left;font-size:14px;line-height:20px}
  .more-menu button:hover,.more-menu button:focus-visible{background:var(--a06)}
  .bottom{bottom:.5px}
  .done{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);grid-template-rows:24px 36px;gap:12px 8px;height:90px;padding:8px}
  .done .mobile-mark{grid-area:1/1;z-index:1}
  .done p{grid-area:1/1/2/3;margin:0 0 0 26px}
  .again{grid-area:2/1;background:transparent;margin-right:.5px}
  .try{grid-area:2/2;display:flex;align-items:center;justify-content:center;gap:6px;padding-inline:6px;margin-left:-.5px}
  .try-icon{display:block;flex:none}
  .planner{font-family:var(--font-ui-ref)}
  .planner :deep(.plan-count){font-variant-numeric:normal}
  .computer-thumb{display:grid;place-items:center;width:30px;height:20px;padding:0;border:1px solid var(--a08);border-radius:4px;background:var(--bg);color:var(--text-2);overflow:hidden;cursor:pointer}
  .computer-thumb pre{align-self:start;width:100%;margin:0;padding:1px;color:var(--code-fg);text-align:left;font:1.5px/1.6px var(--font-mono);white-space:pre-wrap;overflow-wrap:anywhere;pointer-events:none}
  .sbar{right:2px;width:10px}
  .computer{position:fixed;inset:0;z-index:50;height:auto;background:var(--bg)}
}
</style>
