<script setup>
import { computed, ref, watch } from 'vue'
import ActionMenu from '../components/ActionMenu.vue'
import TaskRow from '../components/TaskRow.vue'
import { loadProjects, modal, workspace } from '../stores/workspace.js'
import { loadTasks, startProjectTask, store } from '../stores/session.js'
import { t } from '../lib/i18n.js'

const props = defineProps({ id: { type: String, required: true } })
const busy = ref(false)
const loading = ref(true)
const error = ref('')
const draft = ref('')
const project = computed(() => workspace.projects.find(p => p.id === props.id))
const tasks = computed(() => store.tasks.filter(task => task.project_id === props.id))
const items = computed(() => [
  { label: t('Rename project'), icon: '✎', action: () => { modal.value = { kind: 'renameProject', project: project.value } } },
  { label: t('Delete project'), icon: '×', danger: true, action: () => { modal.value = { kind: 'deleteProject', project: project.value } } },
])
watch(() => props.id, async (id, old, onCleanup) => {
  let current = true
  onCleanup(() => { current = false })
  loading.value = true
  error.value = ''
  draft.value = ''
  try { await Promise.all([loadProjects(), loadTasks()]) }
  catch (e) { if (current) error.value = e.message }
  finally { if (current) loading.value = false }
}, { immediate: true })
async function submit() {
  const text = draft.value.trim()
  if (!text || busy.value) return
  busy.value = true
  error.value = ''
  try { await startProjectTask(text, project.value) }
  catch (e) { error.value = e.message }
  finally { busy.value = false }
}
function key(event) {
  if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) {
    event.preventDefault(); submit()
  }
}
</script>
<template>
  <section class="project-page">
    <header class="project-header"><ActionMenu v-if="project" :label="t('More')" :items="items" data-test="project-page-menu"/></header>
    <div class="project-body">
      <p v-if="error || workspace.error" role="alert">{{ error || workspace.error }}</p>
      <template v-if="project">
        <h1><svg width="30" height="30" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linejoin="round"><path d="M3 6h6l2 2h10v10H3z"/></svg>{{ project.name }}</h1>
        <form @submit.prevent="submit">
          <textarea v-model="draft" :placeholder="t('Assign a task or type / for more')" :aria-label="t('New task')" @keydown="key"></textarea>
          <button type="submit" :disabled="busy || !draft.trim()" :aria-label="t('Send')">↑</button>
        </form>
        <h2>{{ t('Tasks') }}</h2>
        <p>{{ t('Your tasks stay private unless shared') }}</p>
        <ul v-if="tasks.length"><li v-for="task in tasks" :key="task.id"><TaskRow :task="task"/></li></ul>
        <p v-else-if="!loading">{{ t('No tasks yet') }}</p>
      </template>
      <p v-else-if="loading" role="status">{{ t('Loading…') }}</p>
      <p v-else-if="!error">{{ t('Project not found') }}</p>
    </div>
  </section>
</template>
<style scoped>
.project-page{height:100%;overflow:auto}
.project-header{position:sticky;top:0;display:flex;justify-content:flex-end;align-items:center;height:56px;padding:0 20px;background:var(--bg);z-index:1}
.project-body{max-width:816px;margin:auto;padding:32px 24px 32px}
h1{display:flex;align-items:center;gap:12px;margin:0 0 24px;font-size:28px;line-height:1.25;overflow-wrap:anywhere;font-weight:600}
h1 svg{flex:none;color:var(--text-2)}
form{display:flex;flex-direction:column;align-items:flex-end;min-height:130px;padding:14px;border:1px solid var(--border);border-radius:20px;background:var(--card)}
textarea{align-self:stretch;flex:1;min-height:64px;border:0;resize:vertical;background:none;color:var(--text);font:inherit}
form button{width:34px;height:34px;padding:0;border:0;border-radius:50%;background:var(--btn-black);color:var(--on-black)}
form button:disabled{opacity:.35;cursor:default}
h2{font-size:16px;font-weight:500;margin:30px 0 0}
p{margin:0 0 8px;font-size:13px;color:var(--text-3)}
p[role=alert]{color:var(--err)}
ul{list-style:none;margin:10px 0 0;padding:0}
li{padding:6px 0;border-bottom:1px solid var(--border)}
</style>
