<script setup>
import { computed, ref, watch, nextTick, onMounted, onBeforeUnmount } from 'vue'
import ToolCard from '../chat/ToolCard.vue'
import ThoughtBlock from '../chat/ThoughtBlock.vue'
import StreamText from '../chat/StreamText.vue'
import SourcesList from '../chat/SourcesList.vue'
import CompletionCard from '../chat/CompletionCard.vue'
import { statusText, fmtDuration, host, searchQuery, toolFailed } from '../../lib/humanize.js'
import { now } from '../../lib/clock.js'
import WebCard from './WebCard.vue'
import SubagentGroup from './SubagentGroup.vue'
import ModelChoiceCard from '../models/ModelChoiceCard.vue'
import KeyRequestCard from '../models/KeyRequestCard.vue'
import ManusBrand from '../ManusBrand.vue'
import { md } from '../../lib/markdown.js'
import { isKo, t } from '../../lib/i18n.js'
import '../thinking/animations.css'

// events: [{event,type,data,ts}] from store.current.events (backend field names, see stores/session.js)
// steps: store.current.plan; stepItems: {step_id:[{id,type:'text'|'tool',text?}]}; tools: {tool_call_id: merged tool data}
// Layout mirrors the live share page (qa/live-measurements.md):
//   date stamp 12/18 #737373 centred, user bubble white radius 12 12 4 right aligned,
//   per assistant message: 26px name row + 16/24 markdown + plan rows (28px) + message footer,
//   attachments: report preview card 570px, chart images 204x204, file chip 280x56 + "View all files".
const props = defineProps({
  events: { type: Array, default: () => [] },
  steps: { type: Array, default: () => [] },
  stepItems: { type: Object, default: () => ({}) },
  tools: { type: Object, default: () => ({}) },
  subagents: { type: Object, default: () => ({}) },   // subagent_id -> {parent_tool_call_id,task,status,items,result}
  modelShort: { type: String, default: 'Local' },     // agent badge: follows `model_selected`
  selectedToolId: { type: String, default: null },
  dateTs: { type: Number, default: null },
  tail: { type: Number, default: 190 },        // bottom padding: 190 on the live page / 144 with the panel open
  split: { type: Boolean, default: false },    // computer panel open: live uses 17/7 px gaps under the charts
  sessionId: { type: String, default: null },   // the chat a key form answers
  readonly: { type: Boolean, default: false },  // shared replay: no retry / share actions
  phoneShare: { type: Boolean, default: false },
  takeover: { type: Boolean, default: false },
  running: { type: Boolean, default: false },   // the agent is working: live status row / skeleton at the tail
  liveText: { type: String, default: '' },      // what it is doing right now (lib/humanize.js liveStatus)
  stepTimes: { type: Object, default: () => ({}) },   // step_id -> {start, end} ms
  ko: { type: Boolean, default: false },        // Korean wording for server texts (Korean UI or Korean request)
})
const emit = defineEmits(['select-tool', 'open-file', 'open-files', 'share', 'pick-models', 'take-control', 'resend', 'regenerate'])
// model_id -> the placement stored for it (latest `model_tiers`), so a key's card shows as saved after a reload
const savedTiers = computed(() => { const o = {}; for (const e of props.events) if (e.event === 'model_tiers') o[e.data.model_id] = e.data.tiers || {}; return o })
const scroller = ref(null)

// ---- blocks -------------------------------------------------------------------------------
const view = computed(() => {
  const out = []
  let cur = []            // running plan snapshot (objects are replaced on each `plan` event)
  let agent = null
  let firstUserTs = null
  // one turn = a user message and everything the agent did for it: timing, tool calls, files (completion card, sources)
  let turn = { start: null, end: null, open: false, calls: [], atts: [], gen: [], plan: [] }
  let pre = []            // thoughts without a step (understanding, plan review, model switch) waiting for a message
  let lastUser = null, lastAgent = null
  const mk = (key, text = '', attachments = [], fresh = false) => {
    agent = { kind: 'agent', key, text, attachments, plan: null, pre, turn, fresh }
    pre = []; lastAgent = agent; turn.atts.push(...attachments)
    out.push(agent)
    return agent
  }
  props.events.forEach((e, i) => {
    const d = e.data || {}
    const key = d.event_id || `l-${i}`
    if (e.event === 'message' && d.role === 'user') {
      if (firstUserTs == null) firstUserTs = e.ts || d.ts_ms || null
      agent = null; pre = []
      // a message sent while the run is still going steers that run: its card keeps the earlier calls and the start time
      if (!turn.open) turn = { start: e.ts || null, end: null, open: true, calls: [], atts: [], gen: [], plan: [] }
      lastUser = { kind: 'user', key, text: d.content ?? d.text ?? '', local: !!e.local, attachments: d.attachments || [] }
      out.push(lastUser)
    } else if (e.event === 'message') {
      mk(key, d.content ?? d.text ?? '', d.attachments || [], !!e.fresh)
    } else if (e.event === 'thinking') {
      if (!d.text || d.subagent_id || d.step_id != null) return
      ;(agent ? agent.pre : pre).push({ id: key, text: d.text, ts: e.ts, retry: !!d.retry })
    } else if (e.event === 'tool') {
      // keep the event, not the id: call ids restart with every run, the event carries this call's own result
      if (!d.subagent_id && d.tool_call_id) turn.calls.push(e)
    } else if (e.event === 'plan') {
      cur = (d.steps || []).map(s => ({ ...s }))
      turn.plan = cur
      if (agent) agent.plan = cur
    } else if (e.event === 'image_generated') {
      // generate_image: {url, width, height, kind, title, mime} -> an image card under the message
      if (!agent) mk(key)
      ;(agent.images ||= []).push({ key, ...d }); turn.gen.push(d)
    } else if (e.event === 'artifact') {
      // create_slides_doc: {kind: slides|doc, title, url, slides, preview:{title,bullets}} -> deck card
      if (!agent) mk(key)
      ;(agent.artifacts ||= []).push({ key, ...d }); turn.gen.push(d)
    } else if (e.event === 'model_choices') {
      // a key was registered: its picker card sits under the message that reports it
      if (!agent) mk(key)
      ;(agent.choices ||= []).push({ key, ...d })
    } else if (e.event === 'key_request') {
      // "register a Gemini key": the key form sits under the reply
      if (!agent) { agent = { kind: 'agent', key, text: '', attachments: [], plan: null }; out.push(agent) }
      ;(agent.keyAsks ||= []).push({ key, ...d })
    } else if (e.event === 'step') {
      const s = cur.find(x => x.id === d.id)
      if (s) Object.assign(s, d); else cur.push({ ...d })
      if (agent) agent.plan = cur.slice()
    } else if (e.event === 'agent_activity') {
      // the same note several times in a row (retry, retry, retry) is one row with a counter
      const last = out[out.length - 1]
      if (last?.kind === 'activity' && last.activity === d.kind && d.kind === 'retry') last.times++
      else out.push({ kind: 'activity', key, activity: d.kind, count: d.count, reason: d.reason, times: 1 })
    } else if (e.event === 'wait') {
      turn.open = false   // the run ended with a question; the reply starts a new run
      if (agent) agent.wait = true
    } else if (e.event === 'done') {
      turn.end = e.ts || null; turn.open = false
      if (agent) agent.done = true
      else out.push({ kind: 'done', key })
    } else if (e.event === 'error') {
      turn.open = false
      out.push({ kind: 'error', key, text: d.error })
    }
  })
  firstUserTs = firstUserTs || props.dateTs
  // `waiting`: the request is in but no answer block exists yet -> the skeleton row carries these thoughts
  return { items: out, dateTs: firstUserTs, lastUser: lastUser?.key, lastAgent: lastAgent?.key, waiting: !agent, pre, turn }
})
const lastUserKey = computed(() => view.value.lastUser)
const lastAgentKey = computed(() => view.value.lastAgent)
const thoughtsOf = list => (list || []).filter(x => !x.retry)
const notesOf = list => (list || []).filter(x => x.retry)

// ---- one step's timeline: its thought block first, then tool cards and recovery notes in order ----------
const stepThoughts = id => (props.stepItems[id] || []).filter(x => x.type === 'text' && !x.retry)
const stepRest = id => {
  const out = []
  let prev = null
  for (const x of props.stepItems[id] || []) {
    if (x.type === 'text') { if (x.retry) out.push(x); continue }
    const tool = props.tools[x.id]
    // the same tool again right after it failed is a retry
    const retry = !!(prev && tool && prev.function === tool.function && toolFailed(prev.content))
    out.push({ ...x, retry })
    prev = tool || prev
  }
  return out
}
const stepTime = st => {
  const tm = props.stepTimes[st.id]
  if (!tm?.start) return ''
  const ms = (st.status === 'running' ? now.value : (tm.end ?? tm.start)) - tm.start
  return ms >= 1000 || st.status !== 'running' ? fmtDuration(Math.max(0, ms), props.ko) : ''
}
const turnElapsed = computed(() => { const a = view.value.turn.start; return a ? fmtDuration(Math.max(0, now.value - a), props.ko) : '' })

// ---- sources: pages the turn actually opened first, then search hits ------------------------------------
const sourcesOf = b => {
  if (!b.done) return []
  const opened = [], hits = [], seen = new Set()
  const add = (to, url, title) => {
    const h = host(url)
    const k = String(url).replace(/#.*$/, '').replace(/\/(?=$|\?)/, '')
    if (!h || searchQuery(url) || seen.has(k)) return
    seen.add(k); to.push({ url, title: String(title || '').trim(), host: h })
  }
  for (const c of b.turn.calls) {
    const tl = c.data
    if (!tl || tl.status !== 'called' || tl.content?.error) continue
    const f = fn(tl)
    if (/search/.test(f)) for (const r of tl.content?.results || []) add(hits, r.url, r.title)
    else if (/fetch|browser_navigate/.test(f) || tl.name === 'browser') add(opened, tl.content?.url || tl.args?.url, tl.content?.title)
  }
  return [...opened, ...hits.filter(h => !opened.some(o => o.url === h.url))].slice(0, 12)
}
// ---- completion card ------------------------------------------------------------------------------------
const base = p => String(p || '').split(/[\\/]/).filter(Boolean).pop() || ''
const doneOf = b => {
  const tn = b.turn, files = [], names = new Set()
  const add = (name, attachment) => { if (name && !names.has(name)) { names.add(name); files.push({ name, attachment }) } }
  for (const a of tn.atts) add(a.filename, a)
  for (const c of tn.calls) {
    const tl = c.data
    if (tl?.function === 'file_write' && !tl.content?.error) add(base(tl.args?.path || tl.args?.file), null)
  }
  // generated images / decks are saved by their tools without being attached to a message
  for (const g of tn.gen) files.push({ name: g.title || base(String(g.url || '').split('?')[0]), attachment: null })   // each is its own file, titles may repeat
  const total = tn.plan.length, done = tn.plan.filter(s => s.status === 'completed').length
  const elapsed = tn.start && tn.end ? fmtDuration(Math.max(0, tn.end - tn.start), props.ko) : ''
  const failed = tn.plan.some(s => s.status === 'failed')
  const summary = failed && elapsed ? t('Stopped after {time}: {n} of {m} steps could not be finished.').replace('{n}', total - done).replace('{m}', total).replace('{time}', elapsed)
    : total && elapsed ? t('Finished {n} steps in {time}.').replace('{n}', done).replace('{time}', elapsed)
    : elapsed ? t('Finished in {time}.').replace('{time}', elapsed) : ''
  const next = []
  if (sourcesOf(b).length) next.push(t('Cross-check this with more sources'))
  if (files.length) next.push(t('Summarise the files you made'))
  next.push(t('Put the result in a table'), t('Explain in more detail'))
  return { summary, elapsed, steps: { done, total }, tools: tn.calls.length, files, suggestions: next.slice(0, 3) }
}

// ---- edit and resend the last request -------------------------------------------------------------------
const editing = ref(null), editText = ref('')
const startEdit = b => { editing.value = b.key; editText.value = b.text }
const saveEdit = () => { const v = editText.value.trim(); editing.value = null; if (v) emit('resend', v) }
const blocks = computed(() => view.value.items)
const activityLabels = {
  retry: 'Retrying with a different approach',
  replan: 'Changing strategy',
  memory: 'Using related memories',
  takeover: 'Human confirmation required'
}
const lastTakeover = computed(() => [...blocks.value].reverse().find(b => b.activity === 'takeover')?.key)
const dateTs = computed(() => view.value.dateTs)
const fmtDate = ts => {
  if (!ts) return ''
  const d = new Date(ts)
  if (isKo.value) {
    const day = new Intl.DateTimeFormat('ko-KR', { month: 'long', day: 'numeric' }).format(d)
    const time = new Intl.DateTimeFormat('ko-KR', { hour: 'numeric', minute: '2-digit' }).format(d)
    return `${day} ${time}`
  }
  const day = d.toLocaleDateString('en-US', { month: 'short', day: 'numeric' })
  const time = d.toLocaleTimeString('en-US', { hour: 'numeric', minute: '2-digit' })
  return `${day} ${time}`
}

// plan rows shown under a message: the non-pending steps as of the end of that message's segment
// (the live page attaches the plan to the message that progressed it and shows none to messages
// that did not); statuses come from the final plan so finished steps show a check.
const rowsOf = a => {
  if (!a.plan) return []
  return a.plan.filter(s => s.status !== 'pending').map(s => {
    const fin = props.steps.find(x => x.id === s.id) || s
    return { id: s.id, title: s.description || fin.description || '', status: fin.status || s.status }
  })
}
// ---- new tool results (API_CONTRACT 2026-12-07) ---------------------------------------------
//   web_search / web_fetch -> result card under the chip (WebCard)
//   preview_port           -> "Open preview" button; the panel opens its iframe tab
//   spawn_subagents        -> nested worker group (SubagentGroup) under the spawn chip
const fn = t => String(t?.function || t?.name || '').toLowerCase()
const toolKind = t => /preview/.test(fn(t)) ? 'preview'
  : (/fetch/.test(fn(t)) || /search/.test(fn(t)) || t?.name === 'search' || t?.name === 'fetch') ? 'web'
  : (/subagent|spawn/.test(fn(t)) || t?.name === 'subagent') ? 'subagent' : ''
const previewUrl = id => {
  const ev = [...props.events].reverse().find(e => e.event === 'preview' && e.data?.tool_call_id === id)
  return ev?.data?.url || props.tools[id]?.content?.url || ''
}
const workersOf = id => Object.values(props.subagents || {}).filter(w => w.parent_tool_call_id === id)

const collapsed = ref({})
// a step that is still running (or failed) shows its tool chips; finished steps fold like the live page
const isOpen = (mkey, id, status) => collapsed.value[`${mkey}:${id}`] === undefined ? status === 'running' : !collapsed.value[`${mkey}:${id}`]
const toggle = (mkey, id, status) => { collapsed.value[`${mkey}:${id}`] = isOpen(mkey, id, status) }

// ---- attachments --------------------------------------------------------------------------
const filesOf = a => (a.attachments || []).filter(x => x.type !== 'image')
const imagesOf = a => (a.attachments || []).filter(x => x.type === 'image')
const previewOf = a => filesOf(a)[0] || null
const chipsOf = a => filesOf(a).slice(1)
// ---- generated images and decks (backend `image_generated` / `artifact` events) -----------------
const imagesOfGen = a => a.images || []
const artifactsOf = a => a.artifacts || []
const deckSub = a => a.kind === 'doc' ? 'Document · HTML' : `${a.slides || 0} slide${a.slides === 1 ? '' : 's'} · HTML`
const fmtSize = b => (b == null ? '' : b > 1048576 ? (b / 1048576).toFixed(1) + ' MB' : (b / 1024).toFixed(2) + ' KB')
const kindOf = a => a.content_type?.includes('markdown') ? 'Markdown' : a.content_type?.includes('image') ? 'Image' : (a.filename || '').split('.').pop().toUpperCase()

// file text for the preview card: the file_write result of the same path, else the static asset
const texts = ref({})
const textOf = a => {
  if (!a) return ''
  if (texts.value[a.filename] != null) return texts.value[a.filename]
  const t = props.events.find(e => e.event === 'tool' && e.data?.content?.content && (e.data?.args?.path || '').endsWith(a.filename))
  if (t) { texts.value[a.filename] = t.data.content.content; return texts.value[a.filename] }
  if (a.asset) {
    texts.value[a.filename] = ''
    fetch(a.asset).then(r => r.text()).then(txt => { texts.value[a.filename] = txt }).catch(() => {})
  }
  return ''
}
const previewTitle = a => a?.title || a?.filename || ''
const html = s => md(s)
// the card header already shows the document title, so the body starts after the leading H1
const cardHtml = a => {
  const src = textOf(a).replace(/^\s*#\s+.*(\n|$)/, '')
  return md(src) || `<p class="ph">${t('Preview unavailable')}</p>`
}
const copied = ref(null)
async function copyText(text, key) {
  try {
    await navigator.clipboard.writeText(text)
    copied.value = key
  } catch {}
}
const copyLink = () => copyText(location.href, null)

// one-line server phrases ("Plan ready.") read in Korean for a Korean request; real answers pass through
const shortMsg = text => (props.ko && text.length < 40 && !/[가-힣]/.test(text) && statusText(text, true)) || text
const atBottom = ref(true)
// Only an upward scroll leaves the tail: a scroll event that arrives after the content has already grown must not.
let lastTop = 0
const onScroll = () => {
  const el = scroller.value; if (!el) return
  if (el.scrollHeight - el.scrollTop - el.clientHeight < 60) atBottom.value = true
  else if (el.scrollTop < lastTop - 4) atBottom.value = false
  lastTop = el.scrollTop
}
// follow the tail only while the reader is at the bottom; scrolling up stops it until they come back
const follow = () => { const el = scroller.value; if (el && atBottom.value) el.scrollTop = el.scrollHeight }
watch(() => props.events.length, async () => { await nextTick(); follow() })
const toBottom = () => { const el = scroller.value; if (!el) return; atBottom.value = true; el.scrollTo({ top: el.scrollHeight, behavior: 'smooth' }) }
// content also grows without new events (streamed text, thoughts opening, cards expanding)
let ro = null
const col = ref(null)
onMounted(() => { if (typeof ResizeObserver === 'function' && col.value) { ro = new ResizeObserver(follow); ro.observe(col.value) } })
onBeforeUnmount(() => ro?.disconnect())
defineExpose({ scroller })
</script>

<template>
  <div class="chatcolscroll" :class="{ 'phone-share': phoneShare }">
    <div ref="scroller" class="chat__scroll" data-test="chat-scroll" @scroll="onScroll">
      <div ref="col" class="col" :class="{ split }" :style="{ paddingBottom: tail + 'px' }">
        <div v-if="dateTs" class="date" data-test="date-stamp">{{ fmtDate(dateTs) }}</div>

        <template v-for="b in blocks" :key="b.key">
          <div v-if="b.kind === 'user'" class="row row--user">
            <div v-if="editing === b.key" class="bubble bubble--user bubble--edit" data-test="user-edit">
              <textarea v-model="editText" class="edit__box" rows="3" :aria-label="t('Edit message')"
                @keydown.enter.exact.prevent="saveEdit" @keydown.esc="editing = null" />
              <div class="edit__row">
                <button type="button" class="edit__btn" @click="editing = null">{{ t('Cancel') }}</button>
                <button type="button" class="edit__btn edit__btn--go" data-test="user-edit-send" :disabled="!editText.trim()" @click="saveEdit">{{ t('Send') }}</button>
              </div>
            </div>
            <div v-else class="bubble bubble--user" :class="{ pending: b.local }">
              <div class="md" v-html="html(b.text)" />
              <div v-if="b.attachments.length" class="atts">
                <button v-for="(a, i) in b.attachments" :key="i" class="att" @click="emit('open-file', a)">
                  <span class="att__icon">📄</span>
                  <span class="att__meta"><span class="att__name">{{ a.filename }}</span><span class="att__size">{{ fmtSize(a.bytes) }}</span></span>
                </button>
              </div>
            </div>
            <div v-if="!readonly && editing !== b.key" class="uacts" data-test="user-actions">
              <button type="button" class="mib" :aria-label="t('Copy message')" :title="t('Copy message')" data-test="user-copy" @click="copyText(b.text, b.key)">
                <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path v-if="copied === b.key" d="m5 12 4 4L19 6"/><template v-else><rect width="14" height="14" x="8" y="8" rx="2" ry="2"/><path d="M4 16c-1.1 0-2-.9-2-2V4c0-1.1.9-2 2-2h10c1.1 0 2 .9 2 2"/></template></svg></button>
              <button v-if="b.key === lastUserKey && !running && !b.local" type="button" class="mib" :aria-label="t('Edit message')" :title="t('Edit message')" data-test="user-edit-open" @click="startEdit(b)">
                <svg width="15" height="15" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.3" stroke-linecap="round" stroke-linejoin="round"><path d="M10.8 2.6l2.6 2.6-7.6 7.6-3.2.6.6-3.2z M9.4 4l2.6 2.6"/></svg></button>
            </div>
          </div>

          <div v-else-if="b.kind === 'agent'" class="row row--agent msg">
            <div class="agent__name"><ManusBrand /><ManusBrand word /><span class="badge" data-test="model-badge">{{ modelShort }}</span></div>
            <template v-if="b.pre.length">
              <ThoughtBlock v-if="thoughtsOf(b.pre).length" class="prethought" :lines="thoughtsOf(b.pre)" :ko="ko"
                :running="running && b.key === lastAgentKey && !rowsOf(b).length" />
              <p v-for="n in notesOf(b.pre)" :key="n.id" class="tnote" data-test="timeline-note">
                <svg width="13" height="13" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M2.6 6.4h4.2V2.6"/><path d="M2.9 6.2A5.4 5.4 0 1 1 3 11"/></svg>
                <span>{{ statusText(n.text, ko) }}</span></p>
            </template>
            <StreamText :id="b.key" :text="shortMsg(b.text)" :stream="b.fresh && !readonly" />
            <ModelChoiceCard v-for="c in b.choices || []" :key="c.key" :choice="c" :saved="savedTiers[c.model_id] || c.tiers || null"
              :readonly="readonly" @pick="emit('pick-models', c)" />
            <KeyRequestCard v-for="k in b.keyAsks || []" :key="k.key" :request="k" :session-id="sessionId" :readonly="readonly" />

            <div v-if="rowsOf(b).length" class="steps">
              <div v-for="st in rowsOf(b)" :key="st.id" class="stepgrp" :class="'is-' + st.status">
                <button type="button" class="step" :aria-expanded="isOpen(b.key, st.id, st.status)" :data-step="st.id" @click="toggle(b.key, st.id, st.status)">
                  <span class="step-icon">
                    <svg v-if="st.status === 'running'" class="th-spin" width="16" height="16" viewBox="0 0 16 16" fill="none">
                      <circle cx="8" cy="8" r="6.5" stroke="currentColor" stroke-opacity=".2" stroke-width="1.5" />
                      <path d="M8 1.5a6.5 6.5 0 0 1 6.5 6.5" stroke="var(--th-accent)" stroke-width="1.5" stroke-linecap="round" /></svg>
                    <span v-else-if="st.status === 'completed'" class="check"><svg width="9" height="9" viewBox="0 0 10 10" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M2 5.2l2 2L8 3" /></svg></span>
                    <span v-else-if="st.status === 'failed'" class="fail">!</span>
                    <span v-else class="todo" />
                  </span>
                  <span class="step__title">{{ statusText(st.title, ko) }}</span>
                  <span v-if="stepTime(st)" class="step__time" data-test="step-time">{{ stepTime(st) }}</span>
                  <svg class="th-chevron" :class="{ 'is-open': isOpen(b.key, st.id, st.status) }" width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"><path d="M4 6l4 4 4-4" /></svg>
                </button>
                <TransitionGroup v-if="isOpen(b.key, st.id, st.status)" name="th-item" tag="ul" class="step__items" appear>
                  <li v-if="stepThoughts(st.id).length" key="thought" class="step__item">
                    <ThoughtBlock :lines="stepThoughts(st.id)" :running="st.status === 'running'" :ko="ko"
                      :start="stepTimes[st.id]?.start ?? null" :end="stepTimes[st.id]?.end ?? null" />
                  </li>
                  <li v-for="(x, i) in stepRest(st.id)" :key="x.id" class="step__item" :style="{ transitionDelay: Math.min(i, 6) * 40 + 'ms' }">
                    <p v-if="x.type === 'text'" class="tnote" data-test="timeline-note">
                      <svg width="13" height="13" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M2.6 6.4h4.2V2.6"/><path d="M2.9 6.2A5.4 5.4 0 1 1 3 11"/></svg>
                      <span>{{ statusText(x.text, ko) }}</span></p>
                    <template v-else>
                      <ToolCard :tool="tools[x.id]" :tool-id="x.id" :step-id="st.id" :ko="ko" :retry="x.retry"
                        :selected="selectedToolId === x.id" @select="emit('select-tool', $event.toolId)" />
                      <WebCard v-if="toolKind(tools[x.id]) === 'web' && tools[x.id]?.status === 'called'" :tool="tools[x.id]" />
                      <button v-if="toolKind(tools[x.id]) === 'preview' && previewUrl(x.id)" type="button" class="openprev"
                        data-test="open-preview" @click="emit('select-tool', x.id)">
                        <svg width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6.4 3H3.4v9.6H13V9.6"/><path d="M9.4 2.6h4v4M13.4 2.6L7.6 8.4"/></svg>
                        <span>{{ t('Open preview') }}</span><code class="openprev__port">:{{ tools[x.id]?.args?.port || '' }}</code>
                      </button>
                      <SubagentGroup v-if="toolKind(tools[x.id]) === 'subagent'" :workers="workersOf(x.id)"
                        :tools="tools" :selected-tool-id="selectedToolId" @select-tool="emit('select-tool', $event)" />
                    </template>
                  </li>
                </TransitionGroup>
              </div>
            </div>

            <div v-if="imagesOfGen(b).length" class="genimgs" data-test="generated-images">
              <a v-for="im in imagesOfGen(b)" :key="im.key" class="genimg" :href="im.url" target="_blank" rel="noopener"
                :title="im.title || im.prompt" :data-file-url="im.url" :data-test="'gen-image-' + im.kind">
                <img :src="im.url" :alt="im.title || im.prompt" loading="lazy" data-test="gen-image" />
              </a>
            </div>

            <div v-if="artifactsOf(b).length" class="dcards">
              <a v-for="a in artifactsOf(b)" :key="a.key" class="dcard" :href="a.url" target="_blank" rel="noopener"
                :data-file-url="a.url" data-test="deck-card">
                <span class="dcard__peek" aria-hidden="true">
                  <b>{{ a.preview?.title || a.title }}</b>
                  <span v-for="(x, i) in (a.preview?.bullets || []).slice(0, 3)" :key="i" class="dcard__b">{{ x }}</span>
                </span>
                <span class="dcard__meta">
                  <span class="dcard__title">{{ a.title }}</span>
                  <span class="dcard__sub" data-test="deck-sub">{{ deckSub(a) }}</span>
                </span>
                <span class="dcard__open">Open
                  <svg width="13" height="13" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"><path d="M6.4 3H3.4v9.6H13V9.6"/><path d="M9.4 2.6h4v4M13.4 2.6L7.6 8.4"/></svg>
                </span>
              </a>
            </div>

            <div v-if="b.attachments.length" class="atts" data-test="attachments">
              <div v-if="previewOf(b)" class="pcard" data-test="file-preview" :data-file-name="previewOf(b).filename">
                <div class="pcard__head">
                  <span class="pcard__ico" aria-hidden="true">
                    <svg width="18" height="20" viewBox="0 0 18 20" fill="none"><path d="M1 3a2 2 0 0 1 2-2h8l6 6v10a2 2 0 0 1-2 2H3a2 2 0 0 1-2-2z" fill="#4b8bf5"/><path d="M11 1l6 6h-6z" fill="#2f6fe0"/><path d="M4.5 10h9M4.5 13h9M4.5 16h6" stroke="#fff" stroke-width="1.6" stroke-linecap="round"/></svg>
                  </span>
                  <button v-if="readonly" class="pcard__title pcard__title--open" :title="previewTitle(previewOf(b))" @click="emit('open-file', previewOf(b))">{{ previewTitle(previewOf(b)) }}</button>
                  <span v-else class="pcard__title" :title="previewTitle(previewOf(b))">{{ previewTitle(previewOf(b)) }}</span>
                  <a class="pcard__btn" :href="previewOf(b).asset" :download="previewOf(b).filename" aria-label="Download">
                    <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"><path d="M8 2.5v7.5M4.8 7l3.2 3.2L11.2 7M2.8 13.2h10.4"/></svg></a>
                  <button class="pcard__btn" aria-label="Open in computer" @click="emit('open-file', previewOf(b))">
                    <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"><circle cx="3.2" cy="8" r=".9" fill="currentColor" stroke="none"/><circle cx="8" cy="8" r=".9" fill="currentColor" stroke="none"/><circle cx="12.8" cy="8" r=".9" fill="currentColor" stroke="none"/></svg></button>
                </div>
                <div class="pcard__body">
                  <div class="md md--card" v-html="cardHtml(previewOf(b))" />
                  <div class="pcard__fade" />
                </div>
              </div>

              <div v-if="imagesOf(b).length" class="imgs">
                <a v-for="(im, i) in imagesOf(b)" :key="i" class="img" :href="im.asset" :data-file-name="im.filename" target="_blank" rel="noopener" @click.prevent="emit('open-file', im)">
                  <img :src="im.asset" :alt="im.filename" loading="eager" />
                </a>
              </div>

              <div v-if="chipsOf(b).length || filesOf(b).length > 1" class="fchips">
                <button v-for="f in chipsOf(b)" :key="f.filename" class="fchip" :title="f.title || f.filename" :data-file-name="f.filename" @click="emit('open-file', f)">
                  <span class="fchip__ico" aria-hidden="true">
                    <svg width="32" height="32" viewBox="-1.285 -.285 20.57 20.57" fill="none"><path d="M1 3a2 2 0 0 1 2-2h8l6 6v10a2 2 0 0 1-2 2H3a2 2 0 0 1-2-2z" fill="#4b8bf5"/><path d="M11 1l6 6h-6z" fill="#2f6fe0"/><path d="M4.5 10h9M4.5 13h9M4.5 16h6" stroke="#fff" stroke-width="1.6" stroke-linecap="round"/></svg>
                  </span>
                  <span class="fchip__txt">
                    <span class="fchip__name">{{ f.title || f.filename }}</span>
                    <span class="fchip__meta">{{ t(kindOf(f)) }} · {{ fmtSize(f.bytes) }}</span>
                  </span>
                </button>
                <button class="fall" data-test="view-all-files" @click="emit('open-files', b.attachments)">
                  <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M11.1 22H6a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h8a2.4 2.4 0 0 1 1.706.706l3.589 3.588A2.4 2.4 0 0 1 20 8v3.25"/><path d="M14 2v5a1 1 0 0 0 1 1h5"/><path d="m21 22-2.88-2.88"/><circle cx="16" cy="17" r="3"/></svg>
                  <span>{{ t(phoneShare ? 'View all files' : 'View all files in this task') }}</span>
                </button>
              </div>
            </div>

            <SourcesList v-if="b.done && !phoneShare && sourcesOf(b).length" :sources="sourcesOf(b)" :icons="!readonly" />

            <div v-if="b.done" class="notice notice--done" :class="{ 'notice--partial': b.turn.plan.some(x => x.status === 'failed') }" data-test="task-done">
              <span class="notice__main">
                <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M20 6 9 17l-5-5"/></svg>
                <span>{{ t(b.turn.plan.some(x => x.status === 'failed') ? 'Task ended with unfinished steps' : 'Task completed') }}</span>
              </span>
              <span class="mfdiv" />
              <button class="mib" :aria-label="readonly ? t('Copy message') : 'Copy task link'" data-test="done-copy"
                @click="readonly ? copyText(b.text, b.key) : copyLink()">
                <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path v-if="copied === b.key" d="m5 12 4 4L19 6"/><template v-else><rect width="14" height="14" x="8" y="8" rx="2" ry="2"/><path d="M4 16c-1.1 0-2-.9-2-2V4c0-1.1.9-2 2-2h10c1.1 0 2 .9 2 2"/></template></svg>
              </button>
              <button v-if="readonly" class="mib mib--branch" aria-label="Start a new task" aria-disabled="true" data-test="done-branch"><svg width="16" height="16" viewBox="0 0 18 18" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M1.4 4.3h4.5a2.5 2.5 0 0 1 2.5 2.5v5a2.5 2.5 0 0 0 2.5 2.5h5.4"/><path d="M11 4.7h5.4"/><path d="M14.4 2.3l2.2 2.5-2.2 2.2"/><path d="M14.4 11.9l2.2 2.5-2.2 2.2"/></svg><span class="mib__tip" role="tooltip">{{ t('Only the task owner can branch from here') }}</span></button>
              <button v-if="!readonly" class="mib" aria-label="Share" data-test="share-message" @click="emit('share')"><svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.3" stroke-linecap="round" stroke-linejoin="round"><path d="M2.6 9.2v3.6h10.8V9.2"/><path d="M8 10.4V2.2M5.2 5l2.8-2.8L10.8 5"/></svg></button>
              <button v-if="!readonly && b.key === lastAgentKey && !running" class="mib" :aria-label="t('Regenerate')" :title="t('Regenerate')" data-test="regenerate" @click="emit('regenerate')"><svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.3" stroke-linecap="round" stroke-linejoin="round"><path d="M2.6 6.4h4.2V2.6"/><path d="M2.9 6.2A5.4 5.4 0 1 1 3 11"/></svg></button>
            </div>
            <div v-else-if="b.wait" class="notice">{{ t('Waiting for your reply…') }}</div>
            <div v-else class="mfoot">
              <button class="mib" :aria-label="t('Copy message')" @click="copyText(b.text, b.key)"><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path v-if="copied === b.key" d="m5 12 4 4L19 6"/><template v-else><rect width="14" height="14" x="8" y="8" rx="2" ry="2"/><path d="M4 16c-1.1 0-2-.9-2-2V4c0-1.1.9-2 2-2h10c1.1 0 2 .9 2 2"/></template></svg></button>
              <button v-if="readonly" class="mib mib--branch" aria-label="Start a new task" aria-disabled="true" data-test="msg-branch"><svg width="16" height="16" viewBox="0 0 18 18" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M1.4 4.3h4.5a2.5 2.5 0 0 1 2.5 2.5v5a2.5 2.5 0 0 0 2.5 2.5h5.4"/><path d="M11 4.7h5.4"/><path d="M14.4 2.3l2.2 2.5-2.2 2.2"/><path d="M14.4 11.9l2.2 2.5-2.2 2.2"/></svg><span class="mib__tip" role="tooltip">{{ t('Only the task owner can branch from here') }}</span></button>
              <button v-if="!readonly && b.key === lastAgentKey && !running" class="mib" :aria-label="t('Regenerate')" :title="t('Regenerate')" data-test="regenerate" @click="emit('regenerate')"><svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.3" stroke-linecap="round" stroke-linejoin="round"><path d="M2.6 6.4h4.2V2.6"/><path d="M2.9 6.2A5.4 5.4 0 1 1 3 11"/></svg></button>
            </div>
            <CompletionCard v-if="b.done && !readonly" v-bind="doneOf(b)" :suggestions="b.key === lastAgentKey && !running ? doneOf(b).suggestions : []"
              @suggest="emit('resend', $event)" @open-file="emit('open-file', $event)" />
          </div>

          <div v-else-if="b.kind === 'activity' && activityLabels[b.activity]" class="activity" role="status" :data-test="'activity-' + b.activity">
            <strong>{{ t(b.activity === 'takeover' && b.reason === 'verification_code' ? 'Enter the verification code yourself' : activityLabels[b.activity]) }}<template v-if="b.count"> · {{ b.count }}</template><template v-if="b.times > 1"> ×{{ b.times }}</template></strong>
            <span v-if="b.activity === 'takeover'">{{ t(b.reason === 'verification_code'
              ? 'Open the browser, select the masked field, then enter and submit the code on the site.'
              : 'Complete the CAPTCHA in the browser to continue.') }}</span>
            <button v-if="!readonly && takeover && b.key === lastTakeover" type="button" @click="emit('take-control')">{{ t('Take control') }}</button>
          </div>
          <div v-else-if="b.kind === 'done'" class="notice notice--done"><span class="notice__main"><svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M2.8 8.6l3.6 3.6L13.4 5"/></svg><span>{{ t('Task completed') }}</span></span></div>
          <div v-else-if="b.kind === 'error'" class="notice notice--err">{{ b.text }}</div>
        </template>

        <!-- the agent is working: never an empty gap. Before the first answer a skeleton, afterwards a live status row. -->
        <div v-if="running && !readonly && view.waiting" class="row row--agent msg skel" aria-busy="true">
          <div class="agent__name"><ManusBrand /><ManusBrand word /><span class="badge">{{ modelShort }}</span></div>
          <ThoughtBlock v-if="thoughtsOf(view.pre).length" class="prethought" :lines="thoughtsOf(view.pre)" :ko="ko" running />
          <div class="livestat" role="status" data-test="live-status"><span class="livestat__dot" /><span class="livestat__txt th-shimmer" :key="liveText">{{ liveText }}</span><span v-if="turnElapsed" class="livestat__time">{{ turnElapsed }}</span></div>
          <div class="skel__bars" data-test="skeleton" aria-hidden="true"><span style="width:92%" /><span style="width:78%" /><span style="width:54%" /></div>
        </div>
        <!-- acknowledged but no plan yet; once steps exist the composer's status line (TaskView) carries the live status -->
        <div v-else-if="running && !readonly && !view.turn.plan.length" class="tailstat" aria-busy="true">
          <div class="livestat livestat--tail" role="status" data-test="live-status">
            <span class="livestat__dot" /><span class="livestat__txt th-shimmer" :key="liveText">{{ liveText }}</span><span v-if="turnElapsed" class="livestat__time">{{ turnElapsed }}</span>
          </div>
          <!-- acknowledged but no plan yet: keep the answer area from looking empty -->
          <div class="skel__bars" data-test="skeleton" aria-hidden="true"><span style="width:92%" /><span style="width:78%" /><span style="width:54%" /></div>
        </div>
      </div>
    </div>
    <Transition name="th-item">
      <button v-if="!atBottom" type="button" class="tobottom" :style="{ bottom: tail - 28 + 'px' }" :aria-label="t('Scroll to bottom')"
        :title="t('Scroll to bottom')" data-test="scroll-bottom" @click="toBottom">
        <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M8 3v10M3.5 8.5L8 13l4.5-4.5"/></svg>
      </button>
    </Transition>
  </div>
</template>

<style scoped>
.activity{display:grid;gap:6px;padding:12px 14px;border:1px solid var(--border);border-radius:12px;background:var(--surface);color:var(--text-2);font-size:14px}
.activity button{justify-self:start;padding:5px 10px;border:1px solid var(--border);border-radius:8px;color:inherit}
/* Live-measured (share page, 1440x900): column 752 wide centred (672 with the computer panel open),
   wrapper padding 16 24, 190 to the bottom so the tail sits at y=710 above the planner/composer. */
.chatcolscroll{position:absolute;inset:0;overflow:hidden}
.chat__scroll{height:100%;overflow-y:auto;overflow-x:hidden;scrollbar-width:none}
.chat__scroll::-webkit-scrollbar{width:0;height:0}
.col{max-width:800px;margin:0 auto;padding:16px 24px 190px}
.date{padding:24px 0 8px;text-align:center;font-size:12px;line-height:18px;color:var(--text-3)}
.row{display:flex;flex-direction:column}
.row--user{align-items:flex-end;margin:24px 0 40px}
.bubble--user{max-width:90%;background:var(--bubble);border:0;border-radius:12px 12px 4px 12px;padding:12px}
.pending{opacity:.7}
.msg{padding-top:12px}
.bubble--user .md{margin-top:0}
/* live: every link in a user message carries a 1em site icon + 4px gap (lucide "earth" as the neutral icon) */
.bubble--user .md :deep(a)::before{content:"";display:inline-block;width:1em;height:1em;margin-inline-end:4px;vertical-align:-2px;background:var(--icon-tertiary,#858481);-webkit-mask:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='black' stroke-width='2' stroke-linecap='round' stroke-linejoin='round'%3E%3Cpath d='M21.54 15H17a2 2 0 0 0-2 2v4.54'/%3E%3Cpath d='M7 3.34V5a3 3 0 0 0 3 3a2 2 0 0 1 2 2c0 1.1.9 2 2 2a2 2 0 0 0 2-2c0-1.1.9-2 2-2h3.17'/%3E%3Cpath d='M11 21.95V18a2 2 0 0 0-2-2a2 2 0 0 1-2-2v-1a2 2 0 0 0-2-2H2.05'/%3E%3Ccircle cx='12' cy='12' r='10'/%3E%3C/svg%3E") center/contain no-repeat;mask:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='black' stroke-width='2' stroke-linecap='round' stroke-linejoin='round'%3E%3Cpath d='M21.54 15H17a2 2 0 0 0-2 2v4.54'/%3E%3Cpath d='M7 3.34V5a3 3 0 0 0 3 3a2 2 0 0 1 2 2c0 1.1.9 2 2 2a2 2 0 0 0 2-2c0-1.1.9-2 2-2h3.17'/%3E%3Cpath d='M11 21.95V18a2 2 0 0 0-2-2a2 2 0 0 1-2-2v-1a2 2 0 0 0-2-2H2.05'/%3E%3Ccircle cx='12' cy='12' r='10'/%3E%3C/svg%3E") center/contain no-repeat}
.agent__name{display:flex;align-items:center;gap:8px;height:24px;margin:1px 0 1px -2px;color:var(--text)}
.agent__name .brand--word{margin-right:3px}
.agent__name .badge{font-family:var(--font-ui);font-size:12px;line-height:16px;font-weight:400;color:var(--accent);border:1px solid var(--ac28);border-radius:6px;padding:0 6px;height:20px;box-sizing:border-box;display:inline-flex;align-items:center}
.md{font-size:16px;line-height:24px;word-break:break-word;margin-top:8px}
.md :deep(p){margin:0;padding:2px 0}
.md :deep(p:first-child){padding-top:0}
.md :deep(p:last-child){padding-bottom:0}
.md :deep(h1:first-child),.md :deep(h2:first-child),.md :deep(h3:first-child){margin-top:0}
.md :deep(strong){font-weight:600}
.md :deep(a){color:var(--accent);text-decoration:none}
.md :deep(code){background:var(--code-bg);border-radius:4px;padding:1px 4px;font-size:14px;font-family:var(--font-mono)}
/* streamed answer: a caret after the last revealed character */
.md.is-streaming > :deep(:last-child)::after{content:'';display:inline-block;width:7px;height:1.05em;margin-left:2px;vertical-align:-.16em;border-radius:1.5px;background:var(--text);animation:mc-caret 900ms steps(2,jump-none) infinite}
@keyframes mc-caret{from{opacity:1}to{opacity:.15}}
/* thought process + timeline notes */
.prethought{margin:0 0 6px}
.tnote{display:inline-flex;align-items:flex-start;gap:6px;margin:2px 0;padding:3px 10px 3px 8px;border-radius:8px;background:var(--warn-tsp,rgba(230,150,20,.1));color:var(--text-2);font-size:13px;line-height:19px;max-width:100%}
.tnote svg{flex:none;margin-top:3px;color:var(--warn,#c2831d)}
.tnote span{min-width:0;word-break:break-word}
.step__time{flex:none;margin-left:6px;font-size:12px;color:var(--text-3);font-variant-numeric:tabular-nums}
.notice--done.notice--partial .notice__main{color:var(--text-3)}
/* live status row / skeleton while the agent works */
.livestat{display:flex;align-items:center;gap:8px;min-height:24px;margin:6px 0;font-size:14px;line-height:20px;color:var(--text-3);min-width:0}
.livestat--tail{margin:10px 0 0}
.livestat__dot{flex:none;width:8px;height:8px;border-radius:50%;background:var(--th-accent);animation:mc-pulse 1400ms ease-in-out infinite}
.livestat__txt{min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.livestat__time{flex:none;font-size:12px;font-variant-numeric:tabular-nums}
@keyframes mc-pulse{0%,100%{transform:scale(.7);opacity:.55}50%{transform:scale(1);opacity:1}}
.skel__bars{display:grid;gap:10px;margin:10px 0 0;max-width:520px}
.skel__bars span{display:block;height:12px;border-radius:6px;background:linear-gradient(100deg,var(--fill-tsp) 30%,var(--a04,rgba(127,127,127,.06)) 50%,var(--fill-tsp) 70%);background-size:220% 100%;animation:th-shimmer 1800ms linear infinite}
/* user message actions + edit */
.row--user{position:relative}
.uacts{position:absolute;right:2px;bottom:-26px;display:flex;gap:12px;height:20px;align-items:center;color:var(--icon-tertiary,var(--text-3));opacity:0;transition:opacity 150ms}
.row--user:hover .uacts,.uacts:focus-within{opacity:1}
@media (hover:none){.uacts{opacity:1}}
.bubble--edit{width:min(560px,90%);display:grid;gap:8px}
.edit__box{width:100%;min-height:72px;resize:vertical;border:1px solid var(--a14);border-radius:8px;padding:8px 10px;background:var(--surface);color:var(--text);font:inherit;font-size:16px;line-height:24px;outline:none}
.edit__box:focus{border-color:var(--th-accent)}
.edit__row{display:flex;justify-content:flex-end;gap:8px}
.edit__btn{padding:5px 12px;border:1px solid var(--a14);border-radius:8px;background:none;color:var(--text);font:inherit;font-size:13px;line-height:18px;cursor:pointer}
.edit__btn--go{background:var(--btn-black);border-color:transparent;color:var(--on-black)}
.edit__btn:disabled{opacity:.4;cursor:default}
/* scroll to bottom */
.tobottom{position:absolute;left:50%;z-index:6;width:34px;height:34px;margin-left:-17px;display:inline-flex;align-items:center;justify-content:center;border:1px solid var(--a14);border-radius:50%;background:var(--surface);color:var(--text-2);box-shadow:0 4px 14px rgba(0,0,0,.12);cursor:pointer}
.tobottom:hover{color:var(--text);border-color:var(--a20)}
@media (prefers-reduced-motion:reduce){.livestat__dot,.skel__bars span,.md.is-streaming > :deep(:last-child)::after{animation:none}}
.md :deep(pre.code){background:var(--code-bg);border-radius:8px;padding:12px;overflow-x:auto;font-size:14px;line-height:20px}
.md :deep(pre.code code){background:none;padding:0}
.md :deep(ul),.md :deep(ol){margin:2px 0;padding-left:24px}
.md :deep(hr){border:0;border-top:1px solid var(--a08);margin:14px 0}
.md :deep(h1),.md :deep(h2),.md :deep(h3){font-weight:600;color:var(--text);letter-spacing:-.1px}
.md :deep(h1){font-size:30px;line-height:39px;margin:18px 0 6px}
.md :deep(h2){font-size:24px;line-height:31.2px;margin:26px 0 6px}
.md :deep(h3){font-size:20px;line-height:26px;margin:20px 0 6px}
.md :deep(.tblwrap){overflow-x:auto;margin:10px 0}
.md :deep(table){border-collapse:separate;border-spacing:0;font-size:14px;line-height:20px;width:100%}
.md :deep(th){background:var(--t04);font-weight:500;text-align:left;padding:7px 9px}
.md :deep(td){padding:7px 9px;vertical-align:top}
.md :deep(th:first-child){border-radius:8px 0 0 0}
.md :deep(th:last-child){border-radius:0 8px 0 0}
/* plan rows under a message */
.steps{margin-top:8px;padding-bottom:8px}
.stepgrp{position:relative}
.step{display:flex;align-items:center;gap:4px;height:28px;background:none;border:0;padding:0;cursor:pointer;font:inherit;color:var(--text-2);font-size:14px;line-height:20px;text-align:left;max-width:100%;width:100%}
.step .th-chevron{color:var(--text-3);opacity:0;transition:opacity 150ms,transform 300ms cubic-bezier(.4,0,.2,1)}
.step:hover .th-chevron,.step[aria-expanded="true"] .th-chevron{opacity:1}
.step-icon{width:20px;height:20px;display:inline-flex;align-items:center;justify-content:center;flex:none;color:var(--text-2)}
.check{width:17px;height:17px;border-radius:9999px;background:var(--fill-tsp);display:inline-flex;align-items:center;justify-content:center;color:var(--text-2)}
.todo{width:12px;height:12px;border-radius:50%;border:1.5px solid var(--text-disable)}
.fail{width:17px;height:17px;border-radius:50%;background:var(--err-tsp);color:var(--err);font-size:11px;display:inline-flex;align-items:center;justify-content:center}
.step__title{overflow:hidden;text-overflow:ellipsis;white-space:nowrap;flex:1;min-width:0}
.step__items{list-style:none;margin:0;padding:0 0 0 24px;position:relative;display:flex;flex-direction:column;align-items:flex-start}
.step__items::before{content:'';position:absolute;left:9.5px;top:0;bottom:0;width:1px;border-left:1px dashed var(--a10)}
.step__item{max-width:100%;padding:4px 0}
.narration{margin:0;font-size:14px;line-height:22px;color:var(--text)}
/* preview_port result: opens the panel's iframe tab for the exposed port */
.openprev{display:inline-flex;align-items:center;gap:6px;margin:6px 0 2px;padding:5px 11px;border:1px solid var(--ac28);border-radius:999px;background:var(--ac04);color:var(--accent);font-size:13px;line-height:18px;font-family:var(--font-ui)}
.openprev:hover{background:var(--ac09)}
.openprev__port{font-family:var(--font-mono);font-size:12px;opacity:.75}
/* message footer (copy / retry) — live: 28px row then 20px space */
.mfoot{display:flex;align-items:center;gap:14px;height:28px;margin:0 0 20px;color:var(--icon-tertiary,var(--text-3))}
.mib,.pcard__btn{width:16px;height:16px;display:inline-flex;align-items:center;justify-content:center;border:0;background:none;padding:0;color:inherit;cursor:pointer}
.mib:hover{color:var(--text-3)}
.mib--branch{position:relative;cursor:default}
.mib__tip{position:absolute;z-index:4;bottom:calc(100% + 5px);left:50%;transform:translateX(-50%);width:max-content;max-width:280px;padding:4px 8px;border-radius:6px;background:#050505;color:#fff;font-size:12px;line-height:18px;opacity:0;visibility:hidden;pointer-events:none;transition:opacity 100ms linear}
.mib--branch:hover .mib__tip,.mib--branch:focus-visible .mib__tip{opacity:1;visibility:visible}
.fall{display:flex;align-items:center;justify-content:center;gap:6px;padding:0 6px 2px 16px;height:56px;width:280px;background:var(--surface);border:1px solid var(--a14);border-radius:12px;font-size:14px;line-height:20px;color:var(--text-2)}
.fall:hover{border-color:var(--a20)}
/* attachments */
.atts{margin-top:8px;padding-top:4px}
.pcard{width:570px;max-width:100%;background:var(--surface);border:1px solid var(--a14);border-radius:12px;overflow:hidden}
.pcard__head{display:flex;align-items:center;gap:8px;height:61px;padding:13px 12px 14px}
.pcard__ico{display:inline-flex;align-items:center;justify-content:center;width:24px;height:24px;flex:none}
.pcard__btn+.pcard__btn{margin-left:-4px}
.pcard__title{flex:1;min-width:0;font-size:14px;line-height:20px;font-weight:500;color:var(--text);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.pcard__title--open{padding:0;border:0;background:none;text-align:left}
.pcard__btn{color:var(--text-2);width:32px;height:32px;border-radius:8px;flex:none}
.pcard__btn:hover{background:var(--a04)}
.pcard__body{position:relative;max-height:320px;overflow:hidden;padding:8px 16px}
.md--card{margin-top:0;font-size:16px;line-height:24px;zoom:.75;width:714.7px}
.md--card :deep(.ph){color:var(--text-3)}
.md--card :deep(p),.md--card :deep(p:first-child){margin:1px 0;padding:3px 0}
.md--card :deep(p:first-child){margin-top:0}
.md--card :deep(hr){height:13px;margin:1px 0;border:0;background:linear-gradient(var(--a06),var(--a06)) 0 6px/100% 1px no-repeat}
.md--card :deep(h1),.md--card :deep(h2),.md--card :deep(h3){margin:22.4px 0 1px;padding:4px 0 2px;letter-spacing:0}
.pcard__fade{position:absolute;left:0;right:0;bottom:0;height:40px;background:linear-gradient(var(--surface-0),var(--surface) 80%)}
.imgs{display:flex;gap:8px;margin-top:8px}.img{display:block;width:204px;height:204px;border-radius:8px;overflow:hidden;background:var(--surface);border:1px solid var(--border)}
.img img{width:100%;height:100%;object-fit:cover;display:block}
/* generate_image / create_slides_doc results */
.genimgs{display:flex;gap:8px;margin-top:10px;flex-wrap:wrap}
.genimg{display:block;width:420px;max-width:100%;border:1px solid var(--border);border-radius:10px;overflow:hidden;background:var(--surface)}
.genimg:hover{border-color:var(--a14)}
.genimg img{display:block;width:100%;height:auto}
.dcards{display:grid;gap:8px;margin-top:10px;max-width:570px}
.dcard{display:flex;align-items:center;gap:12px;padding:10px;background:var(--surface);border:1px solid var(--border);border-radius:12px;text-decoration:none;color:inherit}
.dcard:hover{border-color:var(--a14)}
.dcard__peek{flex:none;width:120px;height:76px;border-radius:8px;background:linear-gradient(135deg,#0b1220,#1b2b4d);color:#f5f8ff;padding:9px 10px;display:flex;flex-direction:column;gap:3px;overflow:hidden;font-size:7.5px;line-height:1.3}
.dcard__peek b{font-size:10px;line-height:1.25;font-weight:600;display:block;max-height:25px;overflow:hidden}
.dcard__b{color:#cfdcff;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.dcard__meta{display:flex;flex-direction:column;gap:2px;min-width:0}
.dcard__title{font-size:14px;line-height:20px;color:var(--text);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.dcard__sub{font-size:12px;line-height:16px;color:var(--text-3)}
.dcard__open{margin-left:auto;display:inline-flex;align-items:center;gap:4px;font-size:13px;color:var(--accent);flex:none}
.fchips{display:grid;grid-template-columns:repeat(2,280px);gap:8px;margin-top:8px}
.fchip{display:flex;align-items:center;gap:6px;height:56px;width:280px;padding:8px 10px 8px 8px;background:var(--surface);border:1px solid var(--a14);border-radius:12px;text-align:left;overflow:hidden}
.fchip__ico{flex:none;display:inline-flex}
.fchip__txt{display:flex;flex-direction:column;min-width:0;gap:2px}
.fchip__name{font-size:14px;line-height:20px;color:var(--text);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.fchip__meta{font-size:12px;line-height:16px;color:var(--text-3)}
/* done row: 28px, green, then the message actions */
.notice{font-size:14px;line-height:20px;color:var(--text-3)}
.notice--done{display:flex;align-items:center;gap:12px;height:28px;margin-top:12px;color:var(--ok)}
.notice--done .mfdiv{height:16px;background:var(--a14)}
.notice--done .mib{width:28px;height:28px;margin-right:-10px}
.notice--done .mfdiv+.mib{margin-left:0}
.notice__main{display:flex;align-items:center;gap:8px;padding-right:8px}
.notice--done .notice__main span{font-size:14px;line-height:20px}
.mfdiv{width:1px;height:14px;background:var(--a10)}
.notice--done .mib{color:var(--icon-tertiary,var(--text-3))}
.notice--done .mib:hover{color:var(--text-3)}
.notice--err{color:var(--err)}
@media (max-width:720px){
  .col{padding:12px 16px 200px}
  .row--user{margin:16px 0 24px}
  .pcard{width:100%}
  .md--card{zoom:1;width:auto}
  .imgs{flex-wrap:wrap}
  .genimg{width:100%}
  .img{width:calc(50% - 4px);height:auto;aspect-ratio:1/1}
  .fchips{grid-template-columns:1fr}
  .fchip,.fall{width:100%}
}
@media (width < 768px){
  .phone-share .chat__scroll{position:relative;top:.5px}
  .phone-share .col{padding-inline:24px}
  .phone-share .imgs{flex-flow:column nowrap}
  .phone-share .img{width:204px;height:auto;max-width:100%;aspect-ratio:1;border-color:rgba(0,0,0,.03)}
  .phone-share .fchips{grid-template-columns:repeat(2,minmax(0,1fr))}
  .phone-share .fchip,.phone-share .fall{width:100%;border-color:var(--a12)}
  .phone-share .fchip__ico{width:32px}
  .phone-share .fchip__txt{white-space:nowrap}
  .phone-share .fchip__meta{overflow:hidden;text-overflow:ellipsis}
  .phone-share .fall{height:55px;padding-bottom:0}
}
@media (width < 768px) and (prefers-color-scheme:dark){
  .phone-share .img{border-color:rgba(255,255,255,.03)}
}
</style>
