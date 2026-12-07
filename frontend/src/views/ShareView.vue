<script setup>
// Public, read-only task view: #/share/<token>.
// No websocket and no sign-in. The backend hands back the persisted event log
// (GET /api/v1/share/<token>, credentials already masked) and this view rebuilds the task with the
// same reducer the live screen uses, revealing events as the replay advances — like the live
// share page, playback moves through the real recording rather than animating a mock-up.
import { ref, computed, onMounted, onBeforeUnmount, watch, nextTick } from 'vue'
import ChatColumn from '../components/task/ChatColumn.vue'
import ComputerPanel from '../components/task/ComputerPanel.vue'
import ShareFilesDialog from '../components/task/ShareFilesDialog.vue'
import ManusBrand from '../components/ManusBrand.vue'
import PlanSteps from '../components/thinking/PlanSteps.vue'
import '../components/thinking/animations.css'
import { modelLabel, modelBadge } from '../lib/modelLabel.js'
import { newState, apply } from '../stores/session.js'
import { t } from '../lib/i18n.js'

const props = defineProps({ token: { type: String, required: true } })
const phoneQuery = typeof matchMedia === 'function' ? matchMedia('(width < 768px)') : null
const phone = ref(Boolean(phoneQuery?.matches))
const updatePhone = e => { phone.value = e.matches }
const computer = ref(null)
const computerTitle = t("Manus's computer")
const moreButton = ref(null)
let computerBack

const showComputer = ref(false)
const maximized = ref(false)
const loginUrl = 'https://manus.im/login'

const payload = ref(null)
const events = ref([])          // [{event, data, ts}]
const err = ref('')
const loading = ref(true)
const shown = ref(0)            // events revealed so far
const chosenTool = ref(null)
const openFile = ref(null)
const openTabs = ref([])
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
const modelShort = computed(() => payload.value?.session?.model_badge || modelBadge(s.value.model))
const modelText = computed(() => payload.value?.session?.model_label
  || modelLabel(s.value.model))
const currentStep = computed(() => { const pl = s.value.plan || []; return pl.find(p => p.status === 'running') || [...pl].reverse().find(p => p.status === 'completed' || p.status === 'failed') })
const lastTool = computed(() => s.value.events.findLast(e => e.type === 'tool')?.data)
const thumbText = computed(() => {
  const d = lastTool.value
  const content = d?.content?.content || d?.args?.content || d?.args?.command
  return typeof content === 'string' ? content.slice(0, 600) : ''
})
const atEnd = computed(() => shown.value >= total.value)
const replaying = ref(false)

function stop() { clearTimeout(timer); timer = null }

function gapAfter(i) {
  const a = events.value[i]?.ts || 0, b = events.value[i + 1]?.ts || a
  return Math.max(140, Math.min(1400, b - a))
}
function tick() {
  if (shown.value >= total.value) { jumpEnd(); return }
  const wait = gapAfter(shown.value)
  shown.value++
  clearTimeout(timer)
  timer = setTimeout(tick, wait)
}
function play() {
  if (atEnd.value) shown.value = 0
  replaying.value = true
  scroller?.scrollTo({ top: 0 })
  clearTimeout(timer)
  timer = setTimeout(tick, 200)
}
function jumpEnd() {
  stop(); shown.value = total.value; replaying.value = false
  if (phone.value) nextTick(() => scroller?.scrollTo({ top: scroller.scrollHeight }))
}
const fileKey = f => f.asset || f.url || f.filename
function showPanel() {
  if (phone.value && !showComputer.value) computerBack = document.activeElement
  showComputer.value = true
}
const selectTool = id => { chosenTool.value = id; openFile.value = null; showPanel() }
function openComputer() { chosenTool.value = null; openFile.value = null; showPanel() }
function openInPanel(a) {
  const existing = openTabs.value.find(f => fileKey(f) === fileKey(a))
  if (!existing) openTabs.value.push(a)
  openFile.value = existing || a
  chosenTool.value = null
  filesShown.value = false
  showPanel()
}
function closeFile(a) {
  const idx = openTabs.value.findIndex(f => fileKey(f) === fileKey(a))
  if (idx < 0) return
  openTabs.value.splice(idx, 1)
  if (openFile.value && fileKey(openFile.value) === fileKey(a)) {
    openFile.value = openTabs.value[Math.max(0, idx - 1)] || null
    if (!openFile.value) closePanel()
  }
}
const filesShown = ref(false)
const shareFiles = computed(() => {
  const files = new Map()
  for (const e of s.value.events) {
    const data = e.data || {}
    const attachments = data.attachments || (['image_generated', 'artifact'].includes(e.event) && data.url
      ? [{ ...data, filename: data.filename || data.title || t('Image') }] : [])
    for (const f of attachments) {
      const key = fileKey(f)
      files.set(key, { ...files.get(key), ...f, timestamp: e.ts || data.ts_ms })
    }
  }
  for (const f of payload.value?.files || []) {
    if (!files.has(f.url) && !replaying.value) {
      files.set(f.url, { ...f, filename: f.name, content_type: f.mime, bytes: f.size, timestamp: s.value.startedAt })
    }
  }
  return [...files.values()].sort((a, b) => Number(isImage(a)) - Number(isImage(b)))
})
const isImage = f => f.type === 'image' || (f.content_type || f.mime || '').startsWith('image/')
const photoFiles = computed(() => shareFiles.value.filter(isImage))
function locateFile(f) {
  filesShown.value = false
  nextTick(() => {
    const url = f.asset || f.url
    const byUrl = url && col.value?.querySelector(`[data-file-url="${CSS.escape(url)}"]`)
    const card = byUrl || col.value?.querySelector(`[data-file-name="${CSS.escape(f.filename)}"]`)
    card?.scrollIntoView({ block: 'center' })
  })
}
const copied = ref(false)
let copyTimer
async function copyLink() {
  try {
    await navigator.clipboard.writeText(location.href)
    copied.value = true
    clearTimeout(copyTimer)
    copyTimer = setTimeout(() => { copied.value = false }, 1600)
  } catch {}
}
const popover = ref('')
const header = ref(null)
function togglePopover(key) { popover.value = popover.value === key ? '' : key }
function dismissHeader(e) { if (!header.value?.contains(e.target)) popover.value = '' }
function onPageKey(e) {
  if (e.defaultPrevented || e.key !== 'Escape' || filesShown.value) return
  if (phone.value && popover.value === 'more') dismissPhoneMore()
  else popover.value = ''
}
function dismissPhoneMore() {
  popover.value = ''
  moreButton.value?.focus({ preventScroll: true })
}
function closePanel() {
  showComputer.value = false
  maximized.value = false
  if (phone.value) nextTick(() => {
    (computerBack?.isConnected ? computerBack : moreButton.value)?.focus({ preventScroll: true })
  })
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
onMounted(() => {
  phoneQuery?.addEventListener('change', updatePhone)
  load()
  document.addEventListener('pointerdown', dismissHeader)
  document.addEventListener('keydown', onPageKey)
})
onBeforeUnmount(() => {
  phoneQuery?.removeEventListener('change', updatePhone)
  stop()
  clearTimeout(copyTimer)
  document.removeEventListener('pointerdown', dismissHeader)
  document.removeEventListener('keydown', onPageKey)
})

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
  el.scrollTop = el.scrollHeight
  syncBar()
}
watch([loading, shown, showComputer], () => nextTick(bindBar), { flush: 'post' })
onBeforeUnmount(() => { scroller?.removeEventListener('scroll', syncBar); ro?.disconnect() })
</script>

<template>
  <div class="share" :class="{ split: showComputer && s && !err, max: maximized }">
    <div ref="col" class="chatcol" data-test="chat-col" :inert="phone && showComputer && !loading && !err || undefined">
      <div v-if="bar.show" class="sbar" aria-hidden="true" :style="{ height: bar.height + 'px', transform: `translateY(${bar.top}px)` }" />
      <header ref="header" data-test="share-header">
        <a class="mark" href="#/" aria-label="Home" title="Home">
          <ManusBrand />
        </a>
        <button class="model" data-test="share-badge" :aria-expanded="popover === 'model'" @click="togglePopover('model')"><span>{{ modelText }}</span>
          <svg width="16" height="16" viewBox="0 0 24 25" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M6 10l6 6 6-6"/></svg>
        </button>
        <div v-if="popover === 'model'" class="head-pop model-info" role="dialog" :aria-label="modelText">
          <div v-for="[name, detail] in [
            ['Manus 2.0 Max', 'Reviews the plan, verifies twice, model thinks'],
            ['Manus 2.0', 'Plan, act, verify once'],
            ['Manus 2.0 Lite', 'Short plan, no self-check'],
            ['Manus Flex', 'Bring your own model API key to power Manus.'],
          ]" :key="name">
            <strong>{{ name }}</strong><p>{{ t(detail) }}</p>
          </div>
        </div>
        <p class="ttl" :title="title" data-test="share-title">{{ title }}</p>
        <div class="hr">
          <button class="ib with-tip" :aria-label="t('Copy link')" data-test="share-copy" @click="copyLink">
            <svg v-if="copied" class="copied" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="m5 12 4 4L19 6"/></svg>
            <svg v-else width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71"/><path d="M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71"/></svg>
            <span v-if="copied" class="tip" role="status">{{ t('Link copied') }}</span>
            <span v-else class="tip" role="tooltip">{{ t('Copy link') }}</span>
          </button>
          <button class="ib with-tip" :aria-label="t('Files in this task')" data-test="share-files" @click="popover = ''; filesShown = true">
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M11.1 22H6a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h8a2.4 2.4 0 0 1 1.706.706l3.589 3.588A2.4 2.4 0 0 1 20 8v3.25"/><path d="M14 2v5a1 1 0 0 0 1 1h5"/><path d="m21 22-2.88-2.88"/><circle cx="16" cy="17" r="3"/></svg>
            <span class="tip" role="tooltip">{{ t('Files in this task') }}</span>
          </button>
          <button ref="moreButton" class="ib" :aria-label="t('More')" :aria-expanded="popover === 'more'" data-test="share-more" @click="togglePopover('more')">
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="1"/><circle cx="19" cy="12" r="1"/><circle cx="5" cy="12" r="1"/></svg>
          </button>
          <a class="signin" :href="loginUrl" rel="noreferrer" data-test="share-signin">{{ t('Sign in') }}</a>
          <div v-if="phone && popover === 'more'" class="head-pop more-menu more-menu--phone">
            <button @click="copyLink(); dismissPhoneMore()">{{ t('Copy link') }}</button>
            <button @click="dismissPhoneMore(); filesShown = true">{{ t('View all files') }}</button>
          </div>
          <div v-else-if="popover === 'more'" class="head-pop more-menu" role="menu">
            <button role="menuitem" @click="popover = ''">{{ t('Report') }}</button>
          </div>
        </div>
      </header>

      <div v-if="loading" class="state" data-test="share-loading">Loading shared task…</div>
      <div v-else-if="err" class="state state--err" data-test="share-error">{{ err }}</div>

      <div v-else class="chatwrap">
        <ChatColumn :events="s.events" :steps="s.plan" :step-items="s.stepItems" :tools="s.tools"
          :subagents="s.subagents" :model-short="modelShort" :readonly="true"
          :tail="phone ? (replaying ? 132 : 174.5) : showComputer ? 148 : 150" :split="showComputer && !phone" :phone-share="phone"
          :selected-tool-id="chosenTool" @select-tool="selectTool" @open-file="openInPanel" @open-files="filesShown = true" />
        <div class="bottom">
          <div class="bbar" :data-test="replaying ? 'replay-bar' : 'replay-done'">
            <PlanSteps v-if="!replaying && planSteps.length && (phone || !showComputer || openFile)" class="planner" :steps="planSteps" :default-open="false"
              title="Task progress" :current="currentStep?.description || ''" :show-computer="!phone" @open-computer="openComputer">
              <template v-if="phone" #thumbnail>
                <button class="computer-thumb" type="button" :aria-label="t('Show computer')" data-test="share-computer-thumb" @click="openComputer">
                  <pre v-if="thumbText" aria-hidden="true">{{ thumbText }}</pre>
                  <svg v-else width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" aria-hidden="true"><rect x="3" y="3" width="18" height="14" rx="2"/><path d="M8 21h8m-4-4v4"/></svg>
                </button>
              </template>
            </PlanSteps>
            <div class="done" :class="{ attached: !replaying && planSteps.length && (phone || !showComputer || openFile) }">
              <ManusBrand class="done__mark" />
              <p>{{ t(replaying ? 'Manus is replaying the task…' : 'Manus task replay completed.') }}</p>
              <button v-if="replaying" class="again" data-test="replay-live" @click="jumpEnd">{{ t('Skip to results') }}</button>
              <button v-else class="again" data-test="replay-again" @click="play">{{ t('Watch again') }}</button>
              <a class="try" :href="phone ? '#/' : loginUrl" rel="noreferrer" data-test="replay-try">
                <svg v-if="phone" class="try-icon" width="30" height="24" viewBox="0 0 30 24" fill="none" stroke="currentColor" stroke-width="1.35" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                  <path d="M14.8 18.3c-2.2 4-7.4 3.3-9.6.9l-3.5-4.3c-1.1-1.4.3-2.6 1.6-1.6l2.5 2.1L2.4 7c-.5-1.3 1.2-1.9 1.8-.8l2.4 5.6-1.7-6.3c-.4-1.3 1.4-1.9 2-.6l2.2 5.8-1.1-5.4c-.2-1.2 1.5-1.5 1.9-.3l1.9 6 1.3-3.2c.6-1.3 2.3-.8 2.1.6l-.8 5.5"/>
                  <path d="M14.9 18.3c2.2 4 7.4 3.3 9.6.9l3.5-4.3c1.1-1.4-.3-2.6-1.6-1.6l-2.5 2.1L27.3 7c.5-1.3-1.2-1.9-1.8-.8l-2.4 5.6 1.7-6.3c.4-1.3-1.4-1.9-2-.6l-2.2 5.8 1.1-5.4c.2-1.2-1.5-1.5-1.9-.3l-1.9 6-1.3-3.2c-.6-1.3-2.3-.8-2.1.6l.8 5.5"/>
                </svg>
                <svg v-else width="28" height="22" viewBox="0 0 28 22" fill="none" stroke="currentColor" stroke-width="1.2" aria-hidden="true"><rect x="1" y="3" width="14" height="16" rx="5"/><path d="M12 16l10-12a3 3 0 0 1 5 2v10a3 3 0 0 1-3 3h-7"/><path d="m20 7 4 7m-6-3h8"/></svg>
                {{ t('Try it yourself') }}
              </a>
            </div>
          </div>
          <p v-if="replaying" class="sr-only">{{ t('Read-only shared task · credentials are masked') }}</p>
        </div>
      </div>
    </div>

    <ShareFilesDialog v-if="filesShown" :files="shareFiles" @close="filesShown = false" @open="openInPanel" @locate="locateFile" />

    <Transition name="pc">
      <aside v-if="showComputer && !err && !loading" ref="computer" class="computer" data-test="computer"
        :role="phone ? 'dialog' : undefined" :aria-modal="phone || undefined" :aria-label="phone ? computerTitle : undefined"
        @keydown.esc="phone && !$event.defaultPrevented && closePanel()">
        <ComputerPanel :events="s.events" :steps="panelSteps" :selected-tool-id="chosenTool"
          :file-to-open="openFile" :file-tabs="openTabs" :images="photoFiles" :maximized="maximized" :phone-sheet="phone" readonly
          @close="closePanel" @maximize="maximized = !maximized" @open-computer="openComputer"
          @open-file="openInPanel" @close-file="closeFile" @show-files="filesShown = true" />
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
.share.split .mark .brand{width:22px;height:22px}
.share.split .ib{width:28px;height:28px;border-radius:6px}
.share.split .signin,.share.split [data-test=share-copy],.share.split [data-test=share-files]{display:none}
.share.split .bbar{width:calc(100% - 24px);max-width:none}
.mark{width:20px;height:24px;display:inline-flex;align-items:center;justify-content:center;color:var(--text);flex:none;text-decoration:none;border-radius:6px}
.mark:hover{background:var(--a04)}
.model{display:inline-flex;align-items:center;gap:5px;height:22px;padding:0 0 0 12px;border:0;background:none;font-size:18px;line-height:22px;font-weight:500;color:var(--text)}
.model svg{color:var(--text-3);margin-top:1px}
.share.split .model{display:none}
.head-pop{position:absolute;z-index:10;top:calc(100% - 6px);background:var(--bg);color:var(--text);border:1px solid var(--border);border-radius:12px;box-shadow:0 10px 24px #0003;animation:share-pop 150ms ease both}
@keyframes share-pop{from{opacity:0;transform:translateY(-4px)}to{opacity:1;transform:translateY(0)}}
.model-info{left:52px;width:300px;max-width:calc(100vw - 58px);padding:8px}
.model-info div{min-height:62px;padding:8px 10px}
.model-info strong{font-size:14px}
.model-info p{margin:6px 0 0;color:var(--text-3);font-size:13px;line-height:19px}
.more-menu{right:48px;min-width:140px;padding:4px}
.more-menu button{display:block;text-align:left;width:100%;border:0;background:none;padding:5px 9px;border-radius:6px;font-size:14px}
.more-menu button:hover{background:var(--a04)}
.ttl{position:absolute;left:0;right:0;margin:0;padding:0 240px;text-align:center;font-size:16px;line-height:22px;font-weight:600;letter-spacing:-.304px;color:var(--text);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;pointer-events:none}
.share.split .ttl{position:static;padding:0;text-align:left;flex:1;min-width:0;margin-left:-4px}
.hr{position:relative;margin-left:auto;display:flex;align-items:center;gap:4px;z-index:1}
.ib{width:32px;height:32px;border:0;background:none;border-radius:8px;color:var(--text-2);display:inline-flex;align-items:center;justify-content:center}
.ib:hover{background:var(--a04)}
.with-tip{position:relative}
.tip{position:absolute;top:calc(100% + 6px);right:0;width:max-content;padding:3px 7px;line-height:18px;z-index:12;border-radius:6px;background:#050505;color:#fff;font-size:12px;opacity:0;visibility:hidden;pointer-events:none;transition:opacity 100ms linear,visibility 100ms linear}
.with-tip:hover .tip,.with-tip:focus-visible .tip,.tip[role=status]{opacity:1;visibility:visible;transition-delay:250ms}
.tip[role=status]{transition-delay:0ms}
.copied{animation:th-fade-in 100ms cubic-bezier(.4,0,1,1)}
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
.done__mark{width:24px;height:20px;color:var(--text)}
.done p{flex:1;min-width:0;margin:0 0 0 -6px;font-size:14px;line-height:20px;color:var(--text);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.again,.try{flex:none;height:36px;font:inherit;font-size:14px;line-height:20px;font-weight:500;white-space:nowrap}
.again{padding:6px 14px;border:1px solid var(--a12);border-radius:8px;background:var(--surface);color:var(--text)}
.again:hover{background:var(--a04)}
.try{padding:7px 12px;border:0;border-radius:10px;background:var(--btn-black);color:var(--on-black);display:inline-flex;align-items:center;gap:6px;text-decoration:none}
.try:hover{opacity:.9}
.sr-only{position:absolute;width:1px;height:1px;padding:0;overflow:hidden;clip-path:inset(50%);white-space:nowrap}
.computer{position:relative;min-width:0;height:100%;overflow:hidden}
.pc-enter-active,.pc-leave-active{transition:opacity var(--dur-panel) var(--ease-panel)}
.pc-enter-from,.pc-leave-to{opacity:0}
@media (max-width:900px){
  .share.split{grid-template-columns:1fr}
  .share.split .chatcol{display:none}
  header{padding:10px 12px}
  .ttl{position:static;flex:1;min-width:0;padding:0;font-size:15px;text-align:left}
  .bbar{width:calc(100% - 24px)}
  .model{font-size:16px;padding-left:8px}
}
@media (width < 768px){
  .share,.share.split,.share.split.max{grid-template-columns:minmax(0,1fr)}
  .share.split .chatcol{display:flex}
  .share.split.max .chatcol{visibility:visible}
  .chatcol > header,.share.split .chatcol > header{height:48px;padding:0 16px 0 12px;background:var(--bg);z-index:6}
  .mark,.share.split .mark{width:24px;height:24px}
  .mark .brand,.share.split .mark .brand{width:24px;height:24px;transform:translateX(4px)}
  .model,.signin,[data-test=share-copy],[data-test=share-files]{display:none}
  .ttl,.share.split .ttl{margin:0;font-size:16px}
  .hr{margin:0}
  .ib,.share.split .ib{width:28px;height:28px}
  .more-menu--phone{top:34px;right:0;min-width:160px}
  .bottom{bottom:.5px}
  .done{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);grid-template-rows:24px 36px;gap:12px 8px;height:90px;padding:8px}
  .done__mark{grid-area:1/1;z-index:1;height:24px}
  .done p{grid-area:1/1/2/3;margin:0 0 0 26px}
  .again{grid-area:2/1;background:transparent;margin-right:.5px}
  .try{grid-area:2/2;display:flex;align-items:center;justify-content:center;gap:6px;padding-inline:6px;margin-left:-.5px}
  .try-icon{flex:none}
  .planner{font-family:var(--font-ui-ref)}
  .planner :deep(.plan-count){font-variant-numeric:normal}
  .computer-thumb{display:grid;place-items:center;width:30px;height:20px;padding:0;border:1px solid var(--a08);border-radius:4px;background:var(--bg);color:var(--text-2);overflow:hidden;cursor:pointer}
  .computer-thumb pre{align-self:start;width:100%;margin:0;padding:1px;color:var(--code-fg);text-align:left;font:1.5px/1.6px var(--font-mono);white-space:pre-wrap;overflow-wrap:anywhere;pointer-events:none}
  .sbar{right:2px;width:10px}
  .computer{position:fixed;inset:0;z-index:50;height:auto;background:var(--bg)}
}
</style>
