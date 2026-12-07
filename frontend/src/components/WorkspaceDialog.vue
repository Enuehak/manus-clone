<script setup>
import { computed, nextTick, ref, watch } from 'vue'
import SearchDialog from './SearchDialog.vue'
import { api, modal, removeProject, saveProject, workspace } from '../stores/workspace.js'
import { deleteTask, editTask, loadTasks } from '../stores/session.js'
import { t } from '../lib/i18n.js'

const el = ref(null)
const value = ref('')
const error = ref('')
const busy = ref(false)
const copied = ref(false)
const link = ref('')
const heading = computed(() => ({
  renameProject: modal.value?.project ? 'Rename project' : 'New project',
  renameTask: 'Rename task', move: 'Move to project', share: 'Share task',
  deleteProject: 'Delete project?', deleteTask: 'Delete task?',
})[modal.value?.kind])
const close = () => { modal.value = null }
watch(modal, async data => {
  if (!data) {
    if (el.value?.open) el.value.close()
    return
  }
  value.value = data.kind === 'move' ? data.task.project_id || '' : data.project?.name ?? data.task?.title ?? ''
  error.value = ''
  link.value = ''
  copied.value = false
  busy.value = false
  await nextTick()
  if (modal.value === data && !el.value.open) el.value.showModal()
}, { flush: 'post' })
function cancel(event) {
  event.preventDefault()
  if (!busy.value) close()
}
async function submit() {
  const data = modal.value
  if (busy.value || !data) return
  busy.value = true
  error.value = ''
  try {
    if (data.kind === 'renameProject') await saveProject(data.project, value.value.trim())
    if (data.kind === 'renameTask') await editTask(data.task, { title: value.value.trim() })
    if (data.kind === 'move') await editTask(data.task, { project_id: value.value || null })
    if (data.kind === 'deleteProject') { await removeProject(data.project); await loadTasks() }
    if (data.kind === 'deleteTask') await deleteTask(data.task)
    if (data.kind === 'share') {
      const share = await api('sessions/' + data.task.id + '/share', 'POST')
      link.value = new URL(share.url, location.origin).href
      await loadTasks()
      return
    }
    close()
  } catch (e) { error.value = e.message }
  finally { busy.value = false }
}
async function copy() {
  try {
    await navigator.clipboard.writeText(link.value)
    copied.value = true
  } catch {
    el.value.querySelector('.share-link')?.select()
    error.value = t('Select and copy the link')
  }
}
async function revoke() {
  busy.value = true
  error.value = ''
  try {
    await api('sessions/' + modal.value.task.id + '/share', 'DELETE')
    link.value = ''
    copied.value = false
    await loadTasks()
    close()
  } catch (e) { error.value = e.message }
  finally { busy.value = false }
}
</script>
<template>
  <dialog ref="el" class="workspace-dialog" :class="{ search: modal?.kind === 'search' }"
    :aria-label="t(heading || 'Search')" @cancel="cancel" @click.self="cancel">
    <SearchDialog v-if="modal?.kind === 'search'" @close="close"/>
    <form v-else-if="modal" @submit.prevent="submit">
      <h2>{{ t(heading) }}</h2>
      <template v-if="modal.kind === 'renameProject' || modal.kind === 'renameTask'">
        <label for="workspace-name">{{ t(modal.kind === 'renameProject' ? 'Project name' : 'Task name') }}</label>
        <input id="workspace-name" v-model="value" autofocus required maxlength="120" :placeholder="t('Enter a name')">
      </template>
      <template v-if="modal.kind === 'move'">
        <label for="workspace-project">{{ t('Choose project') }}</label>
        <select id="workspace-project" v-model="value" autofocus>
          <option value="">{{ t('No project') }}</option>
          <option v-for="p in workspace.projects" :key="p.id" :value="p.id">{{ p.name }}</option>
        </select>
      </template>
      <p v-if="modal.kind === 'deleteProject'">{{ t('Tasks in this project will not be deleted.') }}</p>
      <p v-if="modal.kind === 'deleteTask'">{{ t('This task and its files will be removed.') }}</p>
      <template v-if="modal.kind === 'share'">
        <p>{{ t('Anyone with the link can view this task.') }}</p>
        <input v-if="link" class="share-link" readonly :aria-label="t('Share link')" :value="link" @focus="$event.target.select()">
      </template>
      <p v-if="error" class="form-error" role="alert">{{ error }}</p>
      <footer>
        <button v-if="modal.kind === 'share' && (link || modal.task.shared)" type="button" :disabled="busy" @click="revoke">{{ t('Stop sharing') }}</button>
        <button type="button" :disabled="busy" @click="close">{{ t(link ? 'Close' : 'Cancel') }}</button>
        <button v-if="link" type="button" class="primary" @click="copy">{{ t(copied ? 'Copied' : 'Copy link') }}</button>
        <button v-else type="submit" class="primary" :class="{ danger: modal.kind.startsWith('delete') }" :disabled="busy || (modal.kind.startsWith('rename') && !value.trim())">
          {{ t(modal.kind.startsWith('delete') ? 'Delete' : modal.kind === 'share' ? 'Get share link' : modal.kind === 'move' ? 'Move' : modal.kind === 'renameProject' && !modal.project ? 'Create' : 'Save') }}
        </button>
      </footer>
    </form>
  </dialog>
</template>
<style scoped>
.workspace-dialog{width:min(420px,calc(100vw - 24px));max-height:calc(100dvh - 24px);padding:0;border:1px solid var(--border);border-radius:18px;background:var(--surface);color:var(--text);box-shadow:0 12px 48px #0004}
.workspace-dialog::backdrop{background:#0009;backdrop-filter:blur(4px)}
.workspace-dialog.search{width:min(680px,95vw);height:min(440px,95dvh)}
.workspace-dialog.search[open]{display:flex;flex-direction:column}
form{padding:20px;display:flex;flex-direction:column;gap:10px}
h2{margin:0 0 4px;font-size:18px;font-weight:600}
label,p{margin:0;color:var(--text-2);font-size:14px}
input,select{width:100%;border:1px solid var(--a14);border-radius:8px;padding:8px 10px;color:var(--text);background:var(--bg);font:inherit}
footer{display:flex;justify-content:flex-end;gap:8px;margin-top:10px;flex-wrap:wrap}
footer button{font-size:14px;padding:5px 11px;border:1px solid var(--a14);border-radius:8px;background:none}
footer button.primary{background:var(--btn-black);color:var(--on-black);border-color:transparent}
footer button.danger{background:var(--err);color:white}
footer button:disabled{opacity:.55;cursor:default}
.form-error{color:var(--err)}
</style>
