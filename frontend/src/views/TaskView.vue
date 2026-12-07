<script setup>
// Task screen. Live geometry (qa/live-measurements.md, share page @1440x900):
//   header 52px (16/22 600 title centred; with the computer panel open the title sits left),
//   chat column = the left half when the panel is open and the whole width when it is closed,
//   content column 752px centred (672px with the panel open) with the 190px tail above the bottom stack,
//   bottom stack = planner card 776x62 (radius 22 22 0 0, tucked 20px under the bar) + 56px bar.
import { ref, computed, watch, onBeforeUnmount, onMounted } from 'vue'
import { store, sendMessage, stopTask, apply } from '../stores/session.js'
import { tierState, shortModel, offerPicker, openPickerFor } from '../stores/tiers.js'
import { modelLabel, modelBadge } from '../lib/modelLabel.js'
import { prefs, thinkingLabel } from '../stores/prefs.js'
import ChatColumn from '../components/task/ChatColumn.vue'
import ComputerPanel from '../components/task/ComputerPanel.vue'
import ManusBrand from '../components/ManusBrand.vue'
import LiveControl from '../components/task/LiveControl.vue'
import PlanSteps from '../components/thinking/PlanSteps.vue'
import ThinkingLine from '../components/thinking/ThinkingLine.vue'
import ThinkingPicker from '../components/thinking/ThinkingPicker.vue'
import '../components/thinking/animations.css'
import { t } from '../lib/i18n.js'
import { taskComposer as tc, pickFiles, takeFiles, uploading, dropHandlers } from '../stores/composer.js'
import AttachTray from '../components/composer/AttachTray.vue'

const wide = typeof window === 'undefined' ? true : window.innerWidth > 900
const showComputer = ref(wide)
const maximized = ref(false)
const draft = ref('')
const selectedTool = ref(null)
const openFile = ref(null)
const pickedFiles = ref(false)
const s = computed(() => store.current)
const running = computed(() => s.value?.status === 'running')
const controlling = ref(false)
const resumeError = ref(false)
const resuming = ref(false)
const openTakeover = () => { resumeError.value = false; controlling.value = true }
async function resumeBrowser() {
  if (resuming.value) return
  const sid = s.value.id
  resuming.value = true
  resumeError.value = false
  try {
    const response = await fetch(`/api/v1/sandbox/${encodeURIComponent(sid)}/resume`, { method: 'POST' })
    if (!response.ok) throw new Error()
    if (s.value?.id === sid) controlling.value = false
  } catch {
    if (s.value?.id === sid) resumeError.value = true
  } finally {
    resuming.value = false
  }
}
watch(() => s.value?.id, () => { controlling.value = false })
// `model_selected` (run start, or right after a pasted key is registered) drives both the header pill
// and the agent badge; without one the header keeps its neutral "Local model" copy.
// Models placed on the thinking depths for this chat's key (`model_tiers`), else those of the key new tasks use.
const tiers = computed(() => s.value?.tiers?.tiers
  || ((!s.value?.modelId || s.value.modelId === tierState.modelId) && tierState.modelId ? tierState.tiers : null))
const tierProvider = computed(() => s.value?.tiers?.provider || s.value?.model?.provider || tierState.provider || '')
const modelText = computed(() => {
  const m = tiers.value?.[prefs.thinking]
  return m ? `${tierProvider.value} · ${shortModel(m)}` : modelLabel(s.value?.model)
})
// A registered key (`model_choices`) opens the picker once; a card that was already answered (asked of
// the server, so a reload or another browser agrees) is folded in as saved instead.
const lastChoice = computed(() => [...(s.value?.events || [])].reverse().find(e => e.event === 'model_choices')?.data)
watch(lastChoice, async c => {
  const cur = s.value
  if (!c || !cur || cur.demo) return
  if (cur.tiers?.model_id === c.model_id) return
  const saved = await offerPicker(c, cur.id)
  if (saved && store.current === cur && cur.tiers?.model_id !== c.model_id) apply(cur, 'model_tiers', saved)
}, { immediate: true })
// the card re-reads the server's placement: one edited in Settings since must not be overwritten by this chat's copy
const pickModels = c => openPickerFor(c.model_id, s.value?.id)
const pickFromHeader = () => { const id = s.value?.modelId || tierState.modelId; if (id) openPickerFor(id, s.value?.id) }
const modelShort = computed(() => modelBadge(s.value?.model))

const MAP = { pending: 'todo', running: 'doing', completed: 'done', failed: 'failed' }
const planSteps = computed(() => (s.value?.plan || []).map(p => ({ id: p.id, title: p.description, status: MAP[p.status] || 'todo', description: p.description, raw: p.status })))
const panelSteps = computed(() => (s.value?.plan || []).map(p => ({ id: p.id, description: p.description, status: p.status })))
const currentStep = computed(() => { const pl = s.value?.plan || []; return pl.find(p => p.status === 'running') || [...pl].reverse().find(p => p.status === 'completed' || p.status === 'failed') })

const now = ref(Date.now())
let tick = setInterval(() => { now.value = Date.now() }, 1000)
onBeforeUnmount(() => clearInterval(tick))
const elapsed = computed(() => {
  const st = s.value?.startedAt; if (!st) return ''
  const sec = Math.max(0, Math.floor(((s.value.endedAt || now.value) - st) / 1000))
  const h = Math.floor(sec / 3600), m = Math.floor(sec / 60) % 60, x = String(sec % 60).padStart(2, '0')
  return h ? `${h}:${String(m).padStart(2, '0')}:${x}` : `${m}:${x}`
})
const selectTool = id => { selectedTool.value = id; openFile.value = null; pickedFiles.value = false; showComputer.value = true }
const openInPanel = a => { openFile.value = { ...a };   // a fresh object, so clicking the same file again reopens it
   selectedTool.value = null; showComputer.value = true }
const showAllFiles = () => { pickedFiles.value = true; showComputer.value = true }
const closePanel = () => { showComputer.value = false; maximized.value = false }
// Share: POST /api/v1/sessions/{sid}/share returns a stable, revocable read-only token; the link opens
// #/share/<token>, which anyone can read without signing in (credentials already masked server-side).
const shareUrl = ref('')
const shareMsg = ref('')
const sharing = ref(false)
async function share() {
  const sid = s.value?.id
  if (!sid || sharing.value) return
  sharing.value = true
  try {
    const r = await fetch(`/api/v1/sessions/${sid}/share`, { method: 'POST' })
    if (!r.ok) throw new Error('HTTP ' + r.status)
    const j = await r.json()
    const url = j.path?.startsWith('/#/') ? location.origin + j.path
      : (j.url || '').startsWith('http') ? j.url : location.origin + '/#/share/' + j.token
    shareUrl.value = url
    try { await navigator.clipboard?.writeText(url) } catch {}
    shareMsg.value = t('Share link copied')
  } catch (e) {
    shareMsg.value = t('Could not create a share link') + ' (' + (e.message || e) + ')'
  } finally {
    sharing.value = false
    setTimeout(() => { shareMsg.value = '' }, 5000)
  }
}
const flash = msg => { shareUrl.value = ''; shareMsg.value = msg; setTimeout(() => { if (shareMsg.value === msg) shareMsg.value = '' }, 2500) }
const copyLink = async () => { try { await navigator.clipboard?.writeText(location.href); flash(t('Link copied')) } catch { flash(t('Select and copy the link')) } }
// A task URL nobody started (typed, stale or never sent): after the join settles with no event at all,
// say so instead of showing an empty chat and an idle computer.
const settled = ref(false)
let settleTimer = null
watch(() => s.value?.id, () => { settled.value = false; clearTimeout(settleTimer); settleTimer = setTimeout(() => { settled.value = true }, 2500) }, { immediate: true })
onBeforeUnmount(() => clearTimeout(settleTimer))
const notFound = computed(() => settled.value && s.value && !s.value.demo && s.value.conn !== 'missing'
  && !s.value.events?.length && !s.value.startedAt && (!s.value.title || s.value.title === 'New task'))
// Retry under an answer: send the user's last request again (the task continues in the same session).
const retryLast = () => {
  if (running.value || s.value?.conn === 'missing') return
  const last = [...(s.value?.events || [])].reverse().find(e => e.event === 'message' && e.data?.role === 'user' && e.data?.content)
  if (last) sendMessage(String(last.data.content))
}
// attachments here are uploaded into this task (session_id) and staged into its computer when sent
const sendBusy = computed(() => uploading(tc))
const canSend = computed(() => !!draft.value.trim() && !sendBusy.value)
const submit = () => { const t = draft.value.trim(); if (!t || sendBusy.value) return; draft.value = ''; sendMessage(t, takeFiles(tc)) }
const attach = () => pickFiles(tc, s.value?.id)
const drop = dropHandlers(tc, () => s.value?.id)
watch(() => s.value?.id, () => { tc.files.splice(0) })
watch(() => s.value?.id, () => { selectedTool.value = null; openFile.value = null; pickedFiles.value = false })
const filesList = computed(() => {
  const last = [...(s.value?.events || [])].reverse().find(e => e.event === 'message' && e.data?.role === 'assistant' && e.data?.attachments?.length)
  return last?.data.attachments || []
})
// The chat column scrolls *under* the floating bottom stack (thinking line + progress card + composer).
// Its tail has to match the stack's real height, or the last message's name row and plan rows peek out
// from behind the card. Measured, not guessed, because the stack grows with the progress card, the
// attachment tray and the taller composer.
const bottomEl = ref(null)
const bottomH = ref(0)
let stackObserver = null
onMounted(() => {
  if (typeof ResizeObserver === 'undefined') return
  stackObserver = new ResizeObserver(() => { bottomH.value = bottomEl.value?.offsetHeight || 0 })
  if (bottomEl.value) { stackObserver.observe(bottomEl.value); bottomH.value = bottomEl.value.offsetHeight || 0 }
})
onBeforeUnmount(() => stackObserver?.disconnect())
watch(showComputer, () => { bottomH.value = bottomEl.value?.offsetHeight || bottomH.value })
const chatTail = computed(() => (bottomH.value ? bottomH.value + 28 : (showComputer.value ? 144 : 190)))
</script>

<template>
  <div class="task" :class="{ split: showComputer && s && !notFound, max: maximized }" v-if="s">
    <div class="chatcol" data-test="chat-col">
      <header data-test="task-header">
        <a class="mark" href="#/" :aria-label="t('Home')" :title="t('Home')">
          <ManusBrand />
        </a>
        <button class="model" data-test="model-pill" @click="pickFromHeader"><span>{{ modelText }}</span>
          <svg width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.3" stroke-linecap="round" stroke-linejoin="round"><path d="M4.5 6.5L8 10l3.5-3.5"/></svg>
        </button>
        <p class="ttl" :title="s.title" data-test="task-title">{{ s.title === 'New task' ? t('New task') : s.title }}</p>
        <div class="hr">
          <button class="ib tap44" :aria-label="t('Share task')" :title="t('Share task')" data-test="share-btn" :disabled="sharing" @click="share">
            <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.3" stroke-linecap="round" stroke-linejoin="round"><path d="M2.6 9.2v3.6h10.8V9.2"/><path d="M8 10.4V2.2M5.2 5l2.8-2.8L10.8 5"/></svg></button>
          <button class="ib tap44" :aria-label="t('Copy task link')" :title="t('Copy task link')" @click="copyLink">
            <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.3" stroke-linecap="round" stroke-linejoin="round"><path d="M6.6 9.4a2.6 2.6 0 0 0 3.7 0l2-2a2.6 2.6 0 0 0-3.7-3.7l-1 1"/><path d="M9.4 6.6a2.6 2.6 0 0 0-3.7 0l-2 2a2.6 2.6 0 0 0 3.7 3.7l1-1"/></svg></button>
          <button v-if="!showComputer" class="ib" :aria-label="t('Show computer')" :title="t('Show computer')" @click="showComputer = true">
            <svg width="17" height="17" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.3" stroke-linecap="round"><rect x="2" y="3" width="12" height="8.4" rx="1.4"/><path d="M6 14h4M8 11.4V14"/></svg></button>
        </div>
      </header>

      <div v-if="notFound" class="chatwrap task-empty" role="status" data-test="task-not-found">
        <b>{{ t('Task not found') }}</b>
        <p>{{ t('This task does not exist or was removed. Start a new one from the home screen.') }}</p>
        <a href="#/">{{ t('Go home') }}</a>
      </div>
      <div v-else class="chatwrap">
        <ChatColumn :events="s.events" :steps="s.plan" :step-items="s.stepItems" :tools="s.tools"
          :subagents="s.subagents" :model-short="modelShort"
          :tail="chatTail" :split="showComputer"
          :selected-tool-id="selectedTool" @select-tool="selectTool" @open-file="openInPanel" @open-files="showAllFiles"
          :takeover="s.takeover" :live="running" @take-control="openTakeover" @share="share" @pick-models="pickModels" @retry="retryLast" :session-id="s?.id" />
        <div class="bottom" ref="bottomEl">
          <div class="bbar">
            <ThinkingLine v-if="running" class="thinking" :text="t(s.thinking || 'Thinking')" />
            <PlanSteps v-if="planSteps.length" class="planner" :steps="planSteps" :default-open="false"
              title="Task progress" :current="currentStep?.description || ''"
              :elapsed="elapsed" :running="running" />
            <AttachTray v-if="s.conn !== 'missing'" class="tray" :state="tc" />
            <p v-if="s.conn === 'missing'" class="inp" role="alert">{{ t('This task has been deleted.') }}</p>
            <form v-else class="inp" :class="{ attached: planSteps.length }" data-test="task-composer" @submit.prevent="submit"
              @dragover="drop.dragover" @drop="drop.drop" @paste="drop.paste">
              <ThinkingPicker :tiers="tiers" :provider="tierProvider" />
              <button type="button" class="att tap44" :aria-label="t('Add attachment')" :title="t('Add attachment')" data-test="task-attach" @click="attach">
                <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"><path d="M8 3.2v9.6M3.2 8h9.6"/></svg></button>
              <input v-model="draft" :placeholder="t(running ? 'Send a message to steer the task' : 'Send message')" :aria-label="t('Message')" />
              <button v-if="running || s.takeover" type="button" class="stop tap44" @click="stopTask" :aria-label="t('Stop')" :title="t('Stop')">
                <svg width="10" height="10" viewBox="0 0 10 10"><rect width="10" height="10" rx="2" fill="currentColor"/></svg></button>
              <button v-else type="submit" class="send tap44" :class="{ on: canSend }" :disabled="!canSend" :aria-label="t('Send')">
                <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M8 13V3M4 7l4-4 4 4"/></svg></button>
            </form>
          </div>
        </div>
      </div>
    </div>

    <div v-if="shareMsg" class="toast" data-test="share-toast" role="status">
      <span>{{ shareMsg }}</span>
      <code v-if="shareUrl" class="toast__url">{{ shareUrl }}</code>
    </div>
    <div v-if="controlling && s.takeover" class="takeover-overlay" @keydown.esc="controlling = false">
      <section class="takeover-panel" role="dialog" aria-modal="true" :aria-label="t('Human confirmation required')">
        <div class="takeover-browser">
          <LiveControl :session-id="s.id" secret-input @close="controlling = false" />
        </div>
        <div class="takeover-footer">
          <button type="button" :disabled="resuming" @click="resumeBrowser">{{ t(s.takeoverReason === 'verification_code' ? 'Verification complete' : 'I finished verification') }}</button>
          <p v-if="resumeError" role="alert">{{ t('The browser is still waiting for human verification.') }}</p>
        </div>
      </section>
    </div>

    <Transition name="pc">
      <aside v-if="showComputer && !notFound" class="computer" data-test="computer">
        <ComputerPanel :events="s.events" :steps="panelSteps" :selected-tool-id="selectedTool"
          :file-to-open="openFile" :session-id="s.id" @close="closePanel" @maximize="maximized = !maximized" />
        <div v-if="pickedFiles" class="filesdialog" data-test="files-dialog">
          <div class="fd">
            <header><b>{{ t('Files in this task') }}</b><button :aria-label="t('Close')" @click="pickedFiles = false">✕</button></header>
            <button v-for="f in filesList" :key="f.filename" class="fdrow" @click="openInPanel(f); pickedFiles = false">
              <span class="fdname">{{ f.title || f.filename }}</span><span class="fdmeta">{{ f.filename }} · {{ f.bytes }} B</span>
            </button>
            <p v-if="!filesList.length" class="fdempty">{{ t('No files yet.') }}</p>
          </div>
        </div>
      </aside>
    </Transition>
  </div>
</template>

<style scoped>
.takeover-overlay{position:fixed;inset:0;z-index:100;display:grid;place-items:center;padding:16px;background:var(--a14)}
.takeover-panel{width:min(880px,100%);height:min(720px,90dvh);display:flex;flex-direction:column;background:var(--surface);border:1px solid var(--border);border-radius:12px;overflow:hidden}
.takeover-browser{position:relative;flex:1;min-height:0}
.takeover-footer{flex:none;padding:12px;border-top:1px solid var(--border)}
.takeover-footer button{padding:7px 12px;border:1px solid var(--border);border-radius:8px;color:var(--text)}
.task{display:grid;grid-template-columns:minmax(0,1fr) 0%;transition:grid-template-columns var(--dur-panel) var(--ease-panel);height:100%;background:var(--bg);overflow:hidden;--font-ui:var(--font-ui-ref);font-family:var(--font-ui-ref)}
.task.split{grid-template-columns:minmax(0,1fr) 50%}
.task.split.max{grid-template-columns:minmax(0,0fr) 100%}
.chatcol{min-width:0;display:flex;flex-direction:column;height:100%;min-height:0}
/* header */
header{position:relative;display:flex;align-items:center;gap:8px;height:52px;padding:10px 20px;flex:none;background:var(--bg)}
.task.split header{height:48px;padding:8px 20px}
.mark{width:20px;height:20px;display:inline-flex;align-items:center;justify-content:center;color:var(--text);flex:none;text-decoration:none}
.model{display:inline-flex;align-items:center;gap:5px;height:22px;padding:0 0 0 12px;border:0;background:none;font-size:18px;line-height:22px;font-weight:500;color:var(--text)}
.model svg{color:var(--text-3);margin-top:1px}
.ttl{position:absolute;left:0;right:0;margin:0;padding:0 240px;text-align:center;font-size:16px;line-height:22px;font-weight:600;color:var(--text);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;pointer-events:none}
.hr{position:relative;margin-left:auto;display:flex;align-items:center;gap:8px;z-index:1}
.ib{width:32px;height:32px;border:0;background:none;border-radius:8px;color:var(--text-2);display:inline-flex;align-items:center;justify-content:center}
.ib:hover{background:var(--a04)}
.task.split .ttl{position:static;padding:0;text-align:left;flex:1;min-width:0;margin-left:-4px}
.task.split .model{display:none}
/* chat column */
.chatwrap{position:relative;flex:1;min-height:0}
/* The floating bottom stack: a scrim so text scrolling underneath fades out instead of colliding with
   the progress card, then the stack itself. The chat column's tail is measured from this element. */
.bottom{position:absolute;left:0;right:0;bottom:0;padding:22px 0 12px;pointer-events:none;
  background:linear-gradient(to bottom,transparent 0,var(--bg) 66px)}
.bbar{width:calc(100% - 48px);max-width:776px;margin:0 auto;pointer-events:auto}
.thinking{padding:0 14px 9px;font-size:13px;line-height:18px;letter-spacing:-.005em;color:var(--text-3)}
.planner{margin-bottom:-20px;position:relative;z-index:2;filter:drop-shadow(0 -6px 14px rgba(0,0,0,.035))}
.inp{position:relative;display:flex;align-items:center;gap:8px;height:56px;border:1px solid var(--a10);border-radius:14px;
  background:var(--surface);padding:9px 12px 9px 16px;
  box-shadow:0 1px 1px rgba(0,0,0,.02),0 10px 24px -12px rgba(0,0,0,.16),inset 0 1px 0 rgba(255,255,255,.6);
  transition:border-color 200ms var(--ease-out-quint),box-shadow 240ms var(--ease-out-quint)}
.inp:focus-within{border-color:var(--ac28);box-shadow:0 1px 1px rgba(0,0,0,.02),0 14px 30px -14px rgba(0,0,0,.20),0 0 0 3px var(--ac04)}
.inp input{flex:1;border:0;outline:0;font:inherit;font-size:16px;line-height:24px;background:transparent;min-width:0;color:var(--text);padding:0}
.inp input::placeholder{color:var(--text-disable)}
.att{width:32px;height:32px;flex:none;border-radius:50%;border:1px solid var(--a06);background:var(--surface);color:var(--icon-2);display:inline-flex;align-items:center;justify-content:center;padding:0;
  transition:background 180ms,border-color 180ms,transform 180ms var(--ease-out-quint)}
.att:hover{background:var(--a03);border-color:var(--a12)}
.att:active{transform:scale(.94)}
.tray{background:var(--surface);border:1px solid var(--border);border-bottom:0;border-radius:12px 12px 0 0;padding-bottom:8px;margin-bottom:-6px}
.send,.stop{width:32px;height:32px;border-radius:9999px;border:0;color:#fff;flex:none;display:inline-flex;align-items:center;justify-content:center}
.send{background:var(--fill-tsp);color:var(--text-4);cursor:default}
.send.on{background:var(--btn-black);color:var(--on-black);cursor:pointer}
.stop{background:var(--btn-black);color:var(--on-black)}
/* the progress card overlaps the composer's top 20px: push the input row below it so the send/stop button is not cut */
.inp.attached{height:76px;padding-top:29px}
.task-empty{position:absolute;inset:0;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:8px;padding:24px;text-align:center}
.task-empty b{font-size:16px;line-height:22px;font-weight:600;color:var(--text)}
.task-empty p{margin:0;max-width:320px;font-size:14px;line-height:20px;color:var(--text-3);word-break:keep-all}
.task-empty a{margin-top:8px;height:36px;display:inline-flex;align-items:center;padding:0 16px;border-radius:10px;background:var(--btn-black);color:var(--on-black);font-size:14px;text-decoration:none}
.task>.toast{position:fixed}
/* computer half */
.computer{position:relative;min-width:0;height:100%;overflow:hidden}
.pc-enter-active,.pc-leave-active{transition:opacity var(--dur-panel) var(--ease-panel)}
.pc-enter-from,.pc-leave-to{opacity:0}
.filesdialog{animation:th-fade-in var(--dur-mask) ease both;position:absolute;inset:0;background:var(--mask);display:flex;align-items:center;justify-content:center;padding:24px}
.fd{animation:th-fade-in var(--dur-dialog) var(--ease-out-quint) both;width:420px;max-width:100%;max-height:80%;background:var(--surface);border-radius:12px;box-shadow:0 16px 48px rgba(0,0,0,.2);display:flex;flex-direction:column;padding:10px;gap:2px;overflow:auto}
.fd header{display:flex;align-items:center;justify-content:space-between;height:32px;padding:0 4px 0 8px;background:none}
.fd header b{font-size:14px;font-weight:600}
.fd header button{border:0;background:none;color:var(--text-3);width:24px;height:24px;border-radius:6px}
.fdrow{display:flex;flex-direction:column;gap:2px;text-align:left;border:0;background:none;border-radius:8px;padding:8px;font:inherit}
.fdrow:hover{background:var(--a04)}
.fdname{font-size:14px;line-height:20px;color:var(--text);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.fdmeta{font-size:12px;line-height:16px;color:var(--text-3)}
.fdempty{color:var(--text-3);font-size:14px;padding:8px;margin:0}
.toast{position:absolute;left:50%;bottom:96px;transform:translateX(-50%);z-index:40;display:flex;flex-direction:column;gap:2px;max-width:min(560px,90%);background:#1f1f22;color:#fff;border-radius:10px;padding:8px 12px;box-shadow:0 10px 30px rgba(0,0,0,.22);font-size:13px;line-height:18px}
.toast__url{font-family:var(--font-mono);font-size:11px;line-height:15px;color:#b9c6e6;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
@media (max-width:900px){
  .task.split{grid-template-columns:1fr}
  .task.split .chatcol{display:none}
  header{padding:10px 12px}
  .ttl{position:static;flex:1;min-width:0;padding:0;font-size:15px;text-align:left;margin-left:4px}
  .model{display:none}
  .bbar{width:calc(100% - 24px)}
}
</style>
