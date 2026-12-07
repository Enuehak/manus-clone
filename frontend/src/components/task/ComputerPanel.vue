<script setup>
import '../thinking/animations.css'
import { computed, ref, watch, onBeforeUnmount, onMounted } from 'vue'
import { md, mdSource } from '../../lib/markdown.js'
import { isKo, objectParticle, t } from '../../lib/i18n.js'
import { openSettings, preferences } from '../../lib/settings.js'
import WebCard from './WebCard.vue'
import LiveControl from './LiveControl.vue'

// Computer panel — geometry from the live page (qa/live-measurements.md «Computer panel»):
//   root bg #f8f8f7 with a 1px rgba(0,0,0,.06) left divider, 48px header with a tab pill,
//   56px tool-status bar, edge-to-edge mono document (14/19 #24292e, markdown #005cc5 700),
//   45px playback timeline (⏮⏭ 24x24 + 4px track), 52px step bar with a "Task progress" shelf.
const props = defineProps({
  events: { type: Array, default: () => [] },
  tickMs: { type: Number, default: 100 },
  selectedToolId: { type: String, default: null },
  steps: { type: Array, default: () => [] },         // [{id,description,status}]
  fileToOpen: { type: Object, default: null },        // attachment/file requested from the chat
  fileTabs: { type: Array, default: () => [] },
  images: { type: Array, default: () => [] },
  maximized: Boolean,
  readonly: Boolean,
  phoneSheet: Boolean,
  sessionId: { type: String, default: '' }            // needed by take-control (/api/v1/sandbox/{sid})
})
const emit = defineEmits(['close', 'maximize', 'update:step', 'open-computer', 'open-file', 'close-file', 'show-files'])

const frames = computed(() => props.events.filter(e => e.type === 'tool'))
const total = computed(() => frames.value.length)
const index = ref(-1)
const playing = ref(false)
let timer = null

const isLive = computed(() => index.value < 0 || index.value >= total.value - 1)
const curIdx = computed(() => (index.value < 0 ? total.value - 1 : Math.min(index.value, total.value - 1)))
const current = computed(() => frames.value[curIdx.value] || null)

function toolKind(f) {
  const n = (f?.data?.name || f?.data?.tool || f?.data?.function || '').toLowerCase()
  if (/preview/.test(n)) return 'preview'             // preview_port: iframe tab
  if (/generate_image|image_generated|^image$/.test(n)) return 'image'  // generate_image: the picture itself
  if (/slide|deck|create_slides_doc/.test(n)) return 'deck'     // create_slides_doc: the deck/document
  if (/search|fetch/.test(n)) return 'web'            // web_search results / web_fetch page (WebCard)
  if (/shell|terminal|exec|bash|command/.test(n)) return 'terminal'
  if (/browser|navigate|click|scroll|web|screenshot/.test(n)) return 'browser'
  if (/file|edit|write|read|editor/.test(n)) return 'editor'
  if (/code/.test(n)) return 'terminal'
  return f?.data?.content?.screenshot_url ? 'browser' : 'terminal'
}
const mode = ref('auto')                  // auto follows the running tool; a manual pick sticks
// A file opened from the chat takes the panel over (image -> picture, anything else -> editor) until a tool or tab is picked.
const opened = ref(null)                // cleared by any tab pick, timeline move or tool selection
const fileTabStrip = ref(null)
function revealOpenedTab() {
  fileTabStrip.value?.querySelector('[aria-pressed="true"]')?.parentElement.scrollIntoView({ block: 'nearest', inline: 'nearest' })
}
watch(opened, revealOpenedTab, { flush: 'post' })
const openedSrc = computed(() => opened.value?.asset || opened.value?.url || '')
const openedIsImage = computed(() => !!opened.value && (opened.value.type === 'image' || /^image\//.test(opened.value.mime || opened.value.content_type || '')
  || /\.(png|jpe?g|gif|webp|svg|avif|bmp)$/i.test(opened.value.filename || '')))
const readingFile = computed(() => props.readonly && !!opened.value)
const openedIsHtml = computed(() => readingFile.value && !!openedSrc.value &&
  (/^text\/html(?:\s*;|$)/i.test(opened.value.mime || opened.value.content_type || '') || /\.html?$/i.test(opened.value.filename || '')))
const openedText = ref('')
const openedHtml = ref('')
function htmlPreview(text, url) {
  const doc = new DOMParser().parseFromString(text, 'text/html')
  const base = doc.createElement('base')
  base.href = url
  base.target = '_blank'
  doc.head.prepend(base)
  return '<!doctype html>' + doc.documentElement.outerHTML
}
const zoom = ref(100)
const setZoom = n => { zoom.value = Math.min(250, Math.max(50, n)) }
const srcOf = a => a.asset || a.url || ''
watch(() => props.selectedToolId, id => {
  if (!id) return
  const i = frames.value.findIndex(f => f.data?.tool_call_id === id)
  if (i >= 0) { opened.value = null; stop(); index.value = i }
}, { immediate: true })
watch(() => props.fileToOpen, a => {
  opened.value = a || null
  openedText.value = ''
  openedHtml.value = ''
  zoom.value = 100
  if (!a) return
  stop(); mode.value = 'auto'
  if (!openedIsImage.value && openedSrc.value) {
    fetch(openedSrc.value).then(async response => {
      if (!response.ok) return
      const text = await response.text()
      if (opened.value !== a) return
      if (openedIsHtml.value) openedHtml.value = htmlPreview(text, response.url)
      else openedText.value = text
    }).catch(() => {})
  }
}, { immediate: true })
const view = computed(() => (mode.value !== 'auto' ? mode.value
  : opened.value ? (openedIsImage.value ? 'image' : 'editor')
  : current.value ? toolKind(current.value) : 'editor'))
const viewLabel = computed(() => ({ editor: 'Editor', terminal: 'Terminal', browser: 'Browser', web: 'Web', preview: 'Preview', image: 'Image', deck: 'Deck' })[view.value] || 'Editor')
const computerTitle = t("Manus's computer")
const usingPrefix = t('Manus is using')
const toolLabel = computed(() => t(viewLabel.value))
const toolSuffix = computed(() => `${objectParticle(toolLabel.value)} 사용 중입니다`)
const usingTitle = computed(() => isKo.value ? `${usingPrefix} ${toolLabel.value}${toolSuffix.value}` : null)
const d = computed(() => current.value?.data || {})
// The preview tab loads the last port the agent exposed (`preview` event) or the selected preview tool's url.
const previewUrl = computed(() => {
  if (view.value === 'preview') { const u = d.value.content?.url || d.value.url; if (u) return u }
  const ev = [...props.events].reverse().find(e => e.event === 'preview' && e.data?.url)
  return ev?.data?.url || ''
})

const terminalText = computed(() => {
  const con = d.value.content?.console
  if (Array.isArray(con)) return con.map(c => `$ ${c.command}\n${c.output ?? ''}${c.exit_code ? `\n[exit ${c.exit_code}]` : ''}`).join('\n')
  const cmd = d.value.args?.command
  if (d.value.content?.error) return (cmd ? `$ ${cmd}\n` : '') + d.value.content.error
  return cmd ? `$ ${cmd}\n` : ''
})
const screenshot = computed(() => d.value.content?.screenshot_url || d.value.frame || d.value.content?.screenshot || null)
const url = computed(() => d.value.content?.url || d.value.frame_url || d.value.args?.url || '')
const filePath = computed(() => d.value.args?.path || d.value.args?.file || '')
const fileContent = computed(() => d.value.content?.content ?? d.value.content?.error ?? d.value.args?.content ?? '')
const docText = computed(() => {
  if (opened.value) {
    const t = props.events.find(e => e.event === 'tool' && e.data?.content?.content && (e.data?.args?.path || '').endsWith(opened.value.filename))
    return t ? t.data.content.content : openedText.value
  }
  return fileContent.value
})
const madeSrc = computed(() => (opened.value ? openedSrc.value : d.value.content?.url || ''))
const base = p => String(p || '').split('/').pop()
const verb = computed(() => {
  const f = (d.value.function || d.value.name || '').toLowerCase()
  if (/generate_image|^image$/.test(f)) return 'Creating image'
  if (/slide|deck/.test(f)) return d.value.args?.kind === 'doc' ? 'Writing document' : 'Building slides'
  if (/read/.test(f)) return 'Reading file'
  if (/write|edit|create/.test(f)) return 'Creating file'
  if (/shell|exec|terminal/.test(f)) return 'Running command'
  if (/browser|navigate/.test(f)) return 'Browsing'
  if (/search/.test(f)) return 'Searching the web'
  if (!current.value) return 'Idle'
  return 'Working'
})
const monoName = computed(() => (opened.value ? (opened.value.title || opened.value.filename)
  : view.value === 'editor' ? base(filePath.value)
  : view.value === 'browser' ? url.value
  : view.value === 'preview' ? previewUrl.value
  : view.value === 'web' ? (d.value.args?.query || d.value.args?.url || '')
  : (d.value.args?.command || '')))

const stepsArr = computed(() => props.steps || [])
const stepDone = computed(() => stepsArr.value.filter(s => s.status === 'completed').length)
const stepIndex = computed(() => {
  const i = stepsArr.value.findIndex(s => s.status === 'running')
  return i >= 0 ? i + 1 : Math.min(stepDone.value || 1, stepsArr.value.length || 1)
})
const stepLabel = (n, total) => t('Step {n}/{m}').replace('{n}', String(n)).replace('{m}', String(total))
const stepCur = computed(() => stepsArr.value.find(s => s.status === 'running') || [...stepsArr.value].reverse().find(s => s.status === 'completed') || null)
const shelf = ref(false)

// view menu on the tab pill
const menu = ref(false)
const pick = m => { opened.value = null; mode.value = m; menu.value = false }
const menuRef = ref(null)
const away = e => { if (menu.value && menuRef.value && !menuRef.value.contains(e.target)) menu.value = false }
function closeMenu(e) {
  if (e.key !== 'Escape' || !menu.value) return
  e.stopPropagation()
  menu.value = false
  menuRef.value?.querySelector('.pc__pill')?.focus()
}
onMounted(() => {
  document.addEventListener('mousedown', away)
  revealOpenedTab()
})
onBeforeUnmount(() => { document.removeEventListener('mousedown', away); stop() })

function seek(i) { opened.value = null; stop(); index.value = Math.max(0, Math.min(total.value - 1, +i)) }
function jumpToLive() { opened.value = null; stop(); index.value = -1 }
function stop() { playing.value = false; clearInterval(timer); timer = null }
function play() {
  if (!total.value) return
  if (isLive.value) index.value = 0
  playing.value = true
  clearInterval(timer)
  timer = setInterval(() => { if (index.value >= total.value - 1) { jumpToLive(); return } index.value++ }, props.tickMs)
}
function prev() { if (!total.value) return; if (isLive.value) seek(total.value - 2); else seek(curIdx.value - 1) }
function next() { if (!total.value) return; if (curIdx.value >= total.value - 1) jumpToLive(); else seek(curIdx.value + 1) }
const progress = computed(() => (total.value > 1 ? (curIdx.value / (total.value - 1)) * 100 : 100))
const onTrack = e => {
  const el = e.currentTarget.getBoundingClientRect()
  const p = Math.max(0, Math.min(1, (e.clientX - el.left) / el.width))
  if (p > 0.985) jumpToLive(); else seek(Math.round(p * (total.value - 1)))
}
const dragTrack = e => {
  if (e.button !== 0) return
  e.currentTarget.setPointerCapture(e.pointerId)
  onTrack(e)
}
// take control of the live machine (kubernetes noVNC, or the screenshot+input fallback)
const live = ref(false)
watch(() => view.value, v => { if (v !== 'browser') live.value = false })
watch(() => preferences.computer_use, enabled => { if (!enabled) live.value = false })
</script>

<template>
  <aside class="pc" :class="{ 'pc--sheet': phoneSheet }" data-test="pc">
    <header class="pc__head" @keydown="closeMenu">
      <div v-if="fileTabs.length" ref="fileTabStrip" class="pc__filetabs">
        <div v-for="f in fileTabs" :key="srcOf(f) || f.filename" class="pc__pillwrap pc__filetab">
          <button class="pc__pill" :aria-pressed="opened === f" :title="f.title || f.filename" @click="emit('open-file', f)">
            <span class="pc__fileico" aria-hidden="true">▤</span>
            <span class="pc__plabel">{{ f.title || f.filename }}</span>
          </button>
          <button class="pc__x" :aria-label="t('Close') + ': ' + (f.title || f.filename)" @click="emit('close-file', f)">×</button>
        </div>
      </div>
      <div v-if="!readingFile || fileTabs.length > 1" ref="menuRef" class="pc__pillwrap">
        <button class="pc__pill" :aria-expanded="menu" :title="computerTitle" @click="readingFile ? emit('open-computer') : menu = !menu">
          <span class="pc__pico" aria-hidden="true">
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect width="20" height="14" x="2" y="3" rx="2"/><path d="M8 21h8M12 17v4"/></svg>
          </span>
          <span class="pc__plabel">{{ computerTitle }}</span>
        </button>
        <button class="pc__x" :aria-label="t('Close')" @click="emit('close')">
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M18 6 6 18"/><path d="m6 6 12 12"/></svg>
        </button>
        <div v-if="menu" class="pc__menu" role="menu">
          <button v-for="m in [['auto', 'Auto (follow the tool)'], ['editor', 'Editor'], ['terminal', 'Terminal'], ['browser', 'Browser'], ['web', 'Web results'], ['preview', 'Preview'], ['image', 'Image'], ['deck', 'Deck']]" :key="m[0]"
            class="pc__mitem" :class="{ on: mode === m[0] }" role="menuitemradio" :aria-checked="mode === m[0]" @click="pick(m[0])">{{ t(m[1]) }}</button>
        </div>
      </div>
      <span class="pc__spacer" />
      <button class="pc__ib" :aria-label="t(maximized ? 'Restore' : 'Maximize')" :title="t(maximized ? 'Restore' : 'Maximize')" data-test="pc-maximize" @click="emit('maximize')">
        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M15 3h6v6"/><path d="m21 3-7 7"/><path d="m3 21 7-7"/><path d="M9 21H3v-6"/></svg></button>
      <button class="pc__ib" :aria-label="t('Hide panel')" :title="t('Hide panel')" data-test="pc-hide" @click="emit('close')">
        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect width="18" height="18" x="3" y="3" rx="2"/><path d="M15 3v18"/></svg></button>
    </header>

    <template v-if="readingFile">
      <div class="pc__fhead">
        <span class="pc__fname">{{ opened.title || opened.filename }}</span>
        <a v-if="openedSrc" class="pc__ib" :aria-label="t('Download')" :title="t('Download')" :href="openedSrc" :download="opened.filename">
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M12 3v12m-5-5 5 5 5-5M5 16v4h14v-4"/></svg>
        </a>
        <button class="pc__ib" :aria-label="t('Files in this task')" :title="t('Files in this task')" @click="emit('show-files')">
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M3 7V5a2 2 0 0 1 2-2h4l2 3h8a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/></svg>
        </button>
      </div>
      <div v-if="openedIsImage" class="pc__photo" data-test="pc-image">
        <div class="pc__photocanvas">
          <img v-if="openedSrc" :src="openedSrc" :alt="opened.title || opened.filename" data-test="pc-image-img" :style="{ width: zoom + '%', height: zoom + '%' }" />
          <p v-else>{{ t('No image yet.') }}</p>
        </div>
        <div v-if="images.length > 1" class="pc__thumbs">
          <button v-for="im in images" :key="srcOf(im)" :aria-label="im.title || im.filename" :aria-pressed="srcOf(im) === openedSrc" @click="emit('open-file', im)">
            <img :src="srcOf(im)" alt="" />
          </button>
        </div>
        <div class="pc__zoom">
          <button :aria-label="t('Zoom out')" :disabled="zoom <= 50" @click="setZoom(zoom - 25)">−</button>
          <button @click="setZoom(100)">{{ zoom }}%</button>
          <button :aria-label="t('Zoom in')" :disabled="zoom >= 250" @click="setZoom(zoom + 25)">+</button>
        </div>
      </div>
      <iframe v-else-if="openedIsHtml && openedHtml" class="pc__iframe pc__html" :title="opened.title || opened.filename"
        :sandbox="'allow-popups allow-popups-to-escape-sandbox' + (opened.kind === 'slides' ? ' allow-scripts' : '')"
        :srcdoc="openedHtml" data-test="pc-file-preview" />
      <div v-else class="pc__filebody" data-test="pc-file-preview">
        <div v-if="!openedIsHtml && docText" class="pc__markdown" v-html="md(docText)" />
        <p v-else>{{ t('Preview unavailable') }}</p>
      </div>
    </template>
    <template v-else>
    <div class="pc__status" :title="usingTitle || undefined" data-test="pc-status">
      <span v-if="phoneSheet && isKo" class="pc__using" data-test="pc-tool">{{ usingTitle }}</span>
      <template v-else>
        <span class="pc__using">{{ usingPrefix }}</span>
        <span class="pc__tool" data-test="pc-tool"><template v-if="isKo"><b>{{ toolLabel }}</b>{{ toolSuffix }}</template><template v-else>{{ toolLabel }}</template></span>
      </template>
      <span class="pc__sep" aria-hidden="true" />
      <span v-if="phoneSheet" class="pc__act pc__act--inline" data-test="pc-action">
        {{ current ? t(verb) : t('Waiting for the first tool') }}<code v-if="monoName" class="pc__file" :title="monoName">{{ monoName }}</code>
      </span>
      <template v-else>
        <span class="pc__act" data-test="pc-action">{{ current ? t(verb) : t('Waiting for the first tool') }}</span>
        <code v-if="monoName" class="pc__file" :title="monoName">{{ monoName }}</code>
      </template>
    </div>

    <div class="pc__body">
      <div v-if="!total && !opened" class="pc__empty" data-test="pc-empty">{{ t("Manus's computer is idle — the terminal, files and browser appear here as tools run.") }}</div>
      <pre v-else-if="view === 'terminal'" class="pc__term">{{ terminalText || t('No terminal output yet.') }}</pre>
      <div v-else-if="view === 'browser'" class="pc__browser">
        <LiveControl v-if="live" :session-id="sessionId" :frame="isLive ? (screenshot || '') : ''" @close="live = false" />
        <template v-else>
          <button v-if="sessionId" class="pc__take" data-test="take-control" @click="preferences.computer_use ? live = true : openSettings('computer')">
            <span class="pc__takedot" aria-hidden="true" />
            <span>{{ t('Take control') }}</span>
          </button>
          <img v-if="screenshot" :src="screenshot" alt="Screenshot of the agent's browser" class="pc__shot" data-test="pc-shot" />
          <div v-else class="pc__empty">{{ t('No screenshot yet.') }}</div>
        </template>
      </div>
      <div v-else-if="view === 'web'" class="pc__web" data-test="pc-web">
        <WebCard v-if="current" :tool="d" />
        <div v-else class="pc__empty">{{ t('No web results yet.') }}</div>
      </div>
      <div v-else-if="view === 'preview'" class="pc__prev" data-test="pc-preview">
        <iframe v-if="previewUrl" class="pc__iframe" :src="previewUrl" :title="'Preview of ' + previewUrl" data-test="pc-iframe" />
        <div v-else class="pc__empty">{{ t('No preview yet — the agent exposes a port with preview_port.') }}</div>
      </div>
      <div v-else-if="view === 'image'" class="pc__img" data-test="pc-image">
        <img v-if="madeSrc" :src="madeSrc" :alt="(opened ? opened.filename : d.content?.title) || 'Generated image'" class="pc__made" data-test="pc-image-img" />
        <div v-else class="pc__empty">{{ t('No image yet.') }}</div>
      </div>
      <div v-else-if="view === 'deck'" class="pc__prev" data-test="pc-deck">
        <iframe v-if="d.content?.url" class="pc__iframe" :src="d.content.url" :title="d.content.title || 'Deck'" data-test="pc-deck-frame" />
        <div v-else class="pc__empty">{{ t('No deck yet.') }}</div>
      </div>
      <div v-else class="pc__doc" data-test="pc-editor">
        <pre class="code"><code v-if="docText" v-html="mdSource(docText, phoneSheet)"></code><code v-else>{{ t('No file open.') }}</code></pre>
      </div>
    </div>

    <div v-if="total" class="pc__tl" data-test="timeline">
      <button class="pc__tb" :aria-label="t('Previous frame')" :disabled="total < 2" @click="prev">
        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M17.971 4.285A2 2 0 0 1 21 6v12a2 2 0 0 1-3.029 1.715l-9.997-5.998a2 2 0 0 1-.003-3.432z"/><path d="M3 20V4"/></svg></button>
      <button class="pc__tb" :aria-label="t(playing ? 'Pause' : 'Next frame')" :disabled="total < 2" @click="next">
        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 4v16"/><path d="M6.029 4.285A2 2 0 0 0 3 6v12a2 2 0 0 0 3.029 1.715l9.997-5.998a2 2 0 0 0 .003-3.432z"/></svg></button>
      <div class="pc__track" role="slider" tabindex="0" :aria-label="t('Timeline')" :aria-valuenow="curIdx + 1" aria-valuemin="1" :aria-valuemax="total"
        @pointerdown="dragTrack" @pointermove="e => { if (e.currentTarget.hasPointerCapture(e.pointerId)) onTrack(e) }"
        @keydown.left.prevent="prev" @keydown.right.prevent="next" @keydown.home.prevent="seek(0)" @keydown.end.prevent="jumpToLive">
        <div class="pc__fill" :style="{ width: progress + '%' }" />
        <span class="pc__knob" :style="{ left: progress + '%' }" />
      </div>
    </div>

    <template v-if="stepsArr.length">
      <Transition name="shelf">
        <div v-if="shelf" class="pc__shelf" data-test="pc-shelf">
          <div class="pc__shead">
            <span class="pc__stitle">{{ t('Task progress') }}</span>
            <span class="pc__scount">{{ stepLabel(stepIndex, stepsArr.length) }}</span>
          </div>
          <ol class="pc__slist">
            <li v-for="s in stepsArr" :key="s.id" class="pc__srow" :class="'is-' + s.status">
              <span class="pc__sico">
                <svg v-if="s.status === 'completed'" class="pc__ok" width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M20 6 9 17l-5-5"/></svg>
                <svg v-else-if="s.status === 'running'" class="th-spin" width="12" height="12" viewBox="0 0 16 16" fill="none"><circle cx="8" cy="8" r="6" stroke="currentColor" stroke-opacity=".25" stroke-width="2"/><path d="M8 2a6 6 0 0 1 6 6" stroke="var(--th-accent)" stroke-width="2" stroke-linecap="round"/></svg>
                <span v-else class="pc__stodo" />
              </span>
              <span class="pc__slabel">{{ s.description }}</span>
            </li>
          </ol>
        </div>
      </Transition>
      <button class="pc__stepbar" :aria-expanded="shelf" data-test="stepbar" @click="shelf = !shelf">
        <span class="pc__sbrow">
          <span class="pc__sbico">
            <svg v-if="stepCur && stepCur.status === 'completed'" class="pc__ok" width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M20 6 9 17l-5-5"/></svg>
            <svg v-else class="th-spin" width="12" height="12" viewBox="0 0 16 16" fill="none"><circle cx="8" cy="8" r="6" stroke="currentColor" stroke-opacity=".25" stroke-width="2"/><path d="M8 2a6 6 0 0 1 6 6" stroke="var(--th-accent)" stroke-width="2" stroke-linecap="round"/></svg>
          </span>
          <span class="pc__sblabel" data-test="stepbar-label">{{ stepCur ? stepCur.description : t('Task progress') }}</span>
        </span>
        <span class="pc__sbcount" data-test="stepbar-count">{{ stepLabel(stepIndex, stepsArr.length) }}
          <svg class="pc__chev" :class="{ open: shelf }" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="m6 9 6 6 6-6"/></svg>
        </span>
      </button>
    </template>

    <button v-else class="pc__stepbar" disabled data-test="stepbar">
      <span class="pc__sbrow"><span class="pc__sblabel">{{ t('No plan yet') }}</span></span>
      <span class="pc__sbcount">{{ stepLabel(0, 0) }}</span>
    </button>
    </template>
  </aside>
</template>

<style scoped>
.pc__filetabs{display:flex;align-items:center;gap:12px;height:100%;min-width:0;padding-left:8px;overflow-x:auto;scrollbar-width:none}
.pc__filetab{flex:none;max-width:155px}
.pc__head>.pc__pillwrap,.pc__head>.pc__ib{flex:none}
.pc__filetab .pc__pill{margin-left:0}
.pc__fileico{color:#f1aa3b}
.pc__fhead{display:flex;align-items:center;gap:6px;height:48px;flex:none;padding:0 12px 0 20px;border-bottom:1px solid var(--border)}
.pc__fname{flex:1;min-width:0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;font-size:14px}
.pc__photo{position:relative;flex:1;min-height:0;background:#080808;color:#e6e6e6}
.pc__photocanvas{height:100%;padding:24px 88px 68px 38px;overflow:auto;display:grid;place-items:safe center}
.pc__photocanvas img{display:block;object-fit:contain;border-radius:8px;min-height:0;max-width:none}
.pc__thumbs{position:absolute;right:16px;top:50%;transform:translateY(-50%);display:grid;gap:8px}
.pc__thumbs button{border:0;padding:0;width:44px;height:44px;border-radius:8px;opacity:.55;background:#444;overflow:hidden}
.pc__thumbs button[aria-pressed=true]{opacity:1;outline:2px solid #aaa}
.pc__thumbs img{width:100%;height:100%;object-fit:cover}
.pc__zoom{position:absolute;bottom:12px;left:50%;transform:translateX(-50%);display:flex;gap:4px;align-items:center;height:36px;padding:0 8px;border-radius:12px;background:#242424}
.pc__zoom button{background:none;border:0;padding:2px 3px;color:inherit;font-size:14px}
.pc__zoom button:disabled{opacity:.4}
.pc__filebody{flex:1;overflow:auto;padding:16px 14px}
.pc__html{flex:1;min-height:0}
.pc__markdown :deep(h1){font-size:28px;line-height:1.3;margin:4px 0 36px}
.pc__markdown :deep(h2){font-size:24px;line-height:1.35;margin:24px 0 14px}
.pc__markdown :deep(h3){font-size:20px;line-height:1.4;margin:18px 0 4px}
.pc__markdown :deep(a){color:var(--accent)}
.pc__track{touch-action:none}
.pc{display:flex;flex-direction:column;height:100%;min-width:0;background:var(--bg);box-shadow:inset 1px 0 var(--pc-edge);color:var(--text);overflow:hidden}
/* header 48px */
.pc__head{display:flex;align-items:center;gap:4px;height:48px;padding:0 12px 1px 0;box-sizing:border-box;flex:none;box-shadow:inset 0 -1px var(--pc-head-line)}
.pc__pillwrap{position:relative;display:flex;align-items:center;height:100%}
.pc__pill{display:flex;align-items:center;gap:2px;height:32px;max-width:160px;margin-left:12px;padding:0 29px 0 8px;border:0;border-radius:8px;background:var(--t06);color:var(--text)}
.pc__pill:hover{background:var(--t09)}
:lang(ko) .pc__pill{max-width:184px}  /* "Manus의 컴퓨터" is ~14px wider than the English label and was cut mid-glyph */
.pc__pico{width:16px;height:16px;display:inline-flex;align-items:center;justify-content:center;color:var(--text-2)}
.pc__plabel{font-size:13px;line-height:19.5px;color:var(--text);white-space:nowrap;flex:1;min-width:0;overflow:hidden;padding:0 4px 0 5px;-webkit-mask-image:linear-gradient(90deg,#000 calc(100% - 16px),transparent);mask-image:linear-gradient(90deg,#000 calc(100% - 16px),transparent)}
.pc__x{position:absolute;right:4px;top:50%;transform:translateY(-50%);width:24px;height:24px;display:inline-flex;align-items:center;justify-content:center;padding:0;border:0;background:none;border-radius:4px;color:var(--icon-tertiary,var(--text-3))}
.pc__x:hover{background:var(--a06)}
.pc__spacer{flex:1}
.pc__ib{width:32px;height:32px;border:0;background:none;border-radius:6px;color:var(--text-2);display:inline-flex;align-items:center;justify-content:center}
.pc__ib:hover{background:var(--a04)}
.pc__menu{position:absolute;left:12px;top:44px;z-index:30;min-width:220px;background:var(--surface);border:1px solid var(--border);border-radius:10px;box-shadow:0 12px 32px rgba(0,0,0,.12);padding:5px}
.pc__mitem{display:block;width:100%;text-align:left;border:0;background:none;border-radius:7px;padding:7px 9px;font-size:13px;line-height:18px;color:var(--text)}
.pc__mitem:hover{background:var(--a04)}
.pc__mitem.on{background:var(--ac08);color:var(--accent)}
/* status bar 56px */
.pc__status{display:flex;align-items:center;gap:8px;height:56px;padding:11.5px 16px 12.5px;border-bottom:1px solid var(--a06);flex:none;font-size:12px;line-height:16px;color:var(--text-3);min-width:0}
.pc__using,.pc__tool{flex:none}
.pc__sep{flex:none;width:1px;height:12px;background:var(--a06)}
.pc__act{min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;flex:0 1 auto}
.pc__file{font-family:var(--font-mono);font-size:12px;line-height:16px;color:var(--text-3);margin-left:-4px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;max-width:42%}
/* body */
.pc__body{flex:1;min-height:0;overflow:auto}
.pc__doc{padding:15px 17px 24px 16px;min-height:100%;box-sizing:border-box}
.pc__doc .code{margin:0;font-family:"Droid Sans Mono","monospace",monospace;font-size:14px;line-height:19px;color:var(--code-fg);white-space:pre-wrap;word-break:break-word}
.pc__doc :deep(.k-h){color:var(--code-kw);font-weight:700}
.pc__doc :deep(.k-b){color:var(--code-fg);font-weight:700}
.pc__doc :deep(.k-p){color:var(--code-link)}
.pc__doc :deep(.k-u){color:var(--code-link);text-decoration:underline;text-decoration-thickness:1px;text-underline-offset:4px}
.pc__term{margin:0;padding:14px 16px;font:13px/20px var(--font-mono);white-space:pre-wrap;word-break:break-word;min-height:100%;color:var(--code-fg)}
.pc__browser{position:relative;display:flex;align-items:flex-start;justify-content:center;min-height:100%}
.pc__shot{width:100%;height:auto;display:block}
.pc__take{position:absolute;top:10px;right:10px;z-index:5;display:inline-flex;align-items:center;gap:6px;height:28px;padding:0 10px;border:1px solid var(--a12);border-radius:999px;background:var(--chip);color:var(--text);font-size:12px;line-height:16px;box-shadow:0 2px 8px rgba(0,0,0,.08)}
.pc__take:hover{background:var(--surface);border-color:var(--a20)}
.pc__takedot{width:7px;height:7px;border-radius:50%;background:#3ddc84}
.pc__img{display:flex;align-items:flex-start;justify-content:center;min-height:100%;padding:12px;background:var(--surface)}
.pc__made{max-width:100%;height:auto;display:block;border-radius:8px;border:1px solid var(--a06)}
.pc__web{padding:12px 16px;min-height:100%}
.pc__prev{height:100%;min-height:100%;background:var(--surface)}
.pc__iframe{width:100%;height:100%;border:0;display:block;background:var(--surface)}
.pc__empty{margin:auto;padding:40px;font-size:13px;line-height:20px;color:var(--text-3);text-align:center;font-family:var(--font-ui)}
/* timeline 45px */
.pc__tl{display:flex;align-items:center;gap:8px;height:45px;padding:12.5px 16px 11.5px;border-bottom:1px solid var(--a06);flex:none}
.pc__tb{width:24px;height:24px;border:0;background:none;color:var(--text-2);display:inline-flex;align-items:center;justify-content:center;padding:0}
.pc__tb:disabled{opacity:.4;cursor:default}
.pc__track{position:relative;flex:1;height:4px;border-radius:9999px;background:var(--t08);cursor:pointer}
.pc__fill{position:absolute;inset:0 auto 0 0;background:var(--accent);border-radius:9999px}
.pc__knob{position:absolute;top:50%;width:14px;height:14px;margin-left:-7px;transform:translateY(-50%);border-radius:9999px;background:var(--accent);border:2px solid var(--surface);box-sizing:border-box;pointer-events:none}
/* shelf */
.pc__shelf{flex:none;background:var(--t04);padding:16px 0 16px 16px;display:flex;flex-direction:column;gap:8px}
.pc__shead{display:flex;align-items:center;justify-content:space-between;padding-right:16px}
.pc__stitle{font-size:14px;line-height:20px;font-weight:500;color:var(--text)}
.pc__scount{font-size:12px;line-height:16px;color:var(--text-3)}
.pc__slist{list-style:none;margin:0;padding:0 16px 0 0;display:flex;flex-direction:column;gap:4px;max-height:260px;overflow-y:auto}
.pc__srow{display:flex;align-items:center;gap:8px;min-height:20px;font-size:14px;line-height:20px;color:var(--text)}
.pc__sico{width:12px;height:12px;display:inline-flex;align-items:center;justify-content:center;flex:none;color:var(--text-2)}
.pc__stodo{width:8px;height:8px;border-radius:50%;border:1.5px solid var(--text-disable)}
.pc__slabel{min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.shelf-enter-active,.shelf-leave-active{transition:height 200ms cubic-bezier(.4,0,.2,1),opacity 160ms ease}
.shelf-enter-from,.shelf-leave-to{height:0;opacity:0}
/* step bar 52px */
.pc__stepbar{display:flex;align-items:center;justify-content:space-between;gap:16px;height:52px;width:100%;flex:none;padding:16px 16px 16px 16px;border:0;background:none;text-align:left}
.pc__stepbar:hover:not(:disabled){background:var(--t04)}
.pc__stepbar:disabled{cursor:default;color:var(--text-3)}
.pc__sbrow{display:flex;align-items:center;gap:8px;min-width:0;flex:1}
.pc__sbico{width:12px;height:12px;display:inline-flex;align-items:center;justify-content:center;flex:none;color:var(--text-2)}
.pc__sblabel{font-size:14px;line-height:20px;color:var(--text);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.pc__sbcount{display:flex;align-items:center;gap:4px;flex:none;font-size:12px;line-height:16px;color:var(--text-3)}
.pc__ok{color:var(--function-success,var(--ok))}
.pc__chev{transition:transform 200ms cubic-bezier(.4,0,.2,1)}
.pc__chev.open{transform:rotate(180deg)}
.pc--sheet{box-shadow:none}
.pc--sheet .pc__status{padding:12px 24px 12px 16px}
.pc--sheet .pc__using{min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;flex:0 1 auto}
.pc--sheet .pc__act--inline{flex:1}
.pc--sheet .pc__file{margin-left:4px}
.pc--sheet .pc__doc :deep(.k-h){font-weight:400}
</style>
