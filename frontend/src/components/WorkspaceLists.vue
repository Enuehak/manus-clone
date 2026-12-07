<script setup>
import { computed, onMounted, onUnmounted, ref } from 'vue'
import ActionMenu from './ActionMenu.vue'
import TaskRow from './TaskRow.vue'
import { store, loadTasks } from '../stores/session.js'
import { loadProjects, modal, projectUrl, workspace } from '../stores/workspace.js'
import { go, route } from '../router.js'
import { t } from '../lib/i18n.js'

const props = defineProps({ section: { type: String, default: 'both' } })
const emit = defineEmits(['navigate'])
const filters = {
  'All tasks': () => true,
  'Non-project tasks': task => !task.project_id,
  Favorites: task => task.favorite,
  Shared: task => task.shared,
  'In progress': task => task.status === 'running' || task.status === 'pending',
}
const filter = ref('All tasks')
const tasks = computed(() => store.tasks.filter(filters[filter.value]))
const expanded = ref(new Set())
const loading = ref(true)
const projectDialog = (kind, project) => { modal.value = { kind, project } }
const projectItems = project => [
  { label: t('Rename'), icon: '✎', action: () => projectDialog('renameProject', project) },
  { label: t('Delete'), icon: '×', danger: true, action: () => projectDialog('deleteProject', project) },
]
const filterItems = computed(() => Object.keys(filters).map(label => ({
  label: t(label), checked: filter.value === label, action: () => { filter.value = label },
})))
const taskItems = [
  { label: t('New task'), icon: '+', action: () => { emit('navigate'); go('/') } },
]
const projectHeaderItems = [
  { label: t('New project'), icon: '+', action: () => projectDialog('renameProject') },
]
function expand(id) {
  if (expanded.value.has(id)) expanded.value.delete(id)
  else expanded.value.add(id)
}
async function refresh() {
  try { await Promise.all([loadProjects(), loadTasks()]) }
  catch (error) { workspace.error = error.message }
  finally { loading.value = false }
}
let timer
onMounted(() => {
  workspace.error = ''
  refresh()
  timer = setInterval(() => { loadTasks().catch(() => {}) }, 2500)
})
onUnmounted(() => clearInterval(timer))
</script>
<template>
  <section class="workspace-lists">
    <p v-if="workspace.error" class="workspace-error" role="alert">{{ workspace.error }}</p>
    <template v-if="props.section !== 'tasks'">
      <header>
        <span>{{ t('Projects') }}</span>
        <ActionMenu :label="t('More') + ': ' + t('Projects')" :items="projectHeaderItems"/>
        <button class="quick" :aria-label="t('New project')" :title="t('New project')" @click="projectDialog('renameProject')">+</button>
      </header>
      <button v-if="!workspace.projects.length && !loading" class="new-project" @click="projectDialog('renameProject')">
        <svg width="18" height="18" viewBox="0 0 18 18" fill="none" stroke="currentColor"><path d="M2.5 4.5v9.5h8 M15.5 9V6.5H9L7.5 4.5H2.5 M13.5 11.5v5 M11 14h5"/></svg>{{ t('New project') }}
      </button>
      <div v-for="project in workspace.projects" :key="project.id">
        <div class="project-row" :class="{ active: route.name === 'project' && route.id === project.id }">
          <button class="quick expand" :aria-expanded="expanded.has(project.id)" :aria-label="t(expanded.has(project.id) ? 'Collapse' : 'Expand') + ': ' + project.name"
            @click="expand(project.id)">{{ expanded.has(project.id) ? '⌄' : '›' }}</button>
          <a :href="'#' + projectUrl(project.id)" @click="emit('navigate')">{{ project.name }}</a>
          <ActionMenu :label="t('More') + ': ' + project.name" :items="projectItems(project)" data-test="project-menu"/>
        </div>
        <div v-if="expanded.has(project.id)" class="nested">
          <TaskRow v-for="task in store.tasks.filter(row => row.project_id === project.id)" :key="task.id" :task="task" @navigate="emit('navigate')"/>
          <p v-if="!store.tasks.some(row => row.project_id === project.id)" class="empty">{{ t('No tasks yet') }}</p>
        </div>
      </div>
    </template>
    <template v-if="props.section !== 'projects'">
      <header>
        <span>{{ t(filter === 'All tasks' ? 'Tasks' : filter) }}</span>
        <ActionMenu :label="t('More') + ': ' + t('Tasks')" :items="taskItems"/>
        <ActionMenu :label="t('Filter')" icon="filter" :items="filterItems" data-test="task-filter"/>
        <button class="quick" :aria-label="t('New task')" :title="t('New task')" @click="emit('navigate'); go('/')">+</button>
      </header>
      <TaskRow v-for="task in tasks" :key="task.id" :task="task" @navigate="emit('navigate')"/>
      <p v-if="!tasks.length && !loading" class="empty">{{ t(filter === 'All tasks' ? 'No tasks yet' : 'No matching tasks') }}</p>
    </template>
    <p v-if="loading" class="empty" role="status">{{ t('Loading…') }}</p>
  </section>
</template>
<style scoped>
.workspace-lists{padding:0 8px 6px}
header{display:flex;align-items:center;gap:2px;height:36px;padding-inline:8px 4px;color:var(--text-3);font-size:13px;margin-top:4px}
header span{flex:1}
.quick{display:grid;place-items:center;width:28px;height:28px;padding:0;flex:none;border:0;border-radius:6px;background:none;color:var(--text-2);font-size:20px}
.quick:hover,.project-row:hover,.project-row.active,.new-project:hover{background:var(--a05)}
.project-row{display:flex;align-items:center;gap:4px;height:36px;padding-inline:2px 4px;border-radius:8px}
.project-row a{flex:1;min-width:0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;color:var(--text);text-decoration:none;font-size:14px;line-height:36px}
.new-project{display:flex;align-items:center;gap:9px;width:100%;height:36px;padding:0 8px;border:0;border-radius:8px;background:none;font-size:14px}
.nested{padding-inline-start:18px}
.empty,.workspace-error{margin:0;padding:7px 8px;color:var(--text-3);font-size:13px}
.workspace-error{color:var(--err)}
</style>
