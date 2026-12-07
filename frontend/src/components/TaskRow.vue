<script setup>
import { computed } from 'vue'
import ActionMenu from './ActionMenu.vue'
import { editTask } from '../stores/session.js'
import { modal, taskUrl, workspace } from '../stores/workspace.js'
import { route } from '../router.js'
import { t } from '../lib/i18n.js'

const props = defineProps({ task: { type: Object, required: true } })
const emit = defineEmits(['navigate'])
const dialog = kind => { modal.value = { kind, task: props.task } }
const edit = async change => {
  workspace.error = ''
  try { await editTask(props.task, change) } catch (error) { workspace.error = error.message }
}
const items = computed(() => [
  { label: t('Share'), icon: '↗', action: () => dialog('share') },
  { label: t('Rename'), icon: '✎', action: () => dialog('renameTask') },
  { label: t(props.task.pinned ? 'Unpin' : 'Pin'), icon: '♧', action: () => edit({ pinned: !props.task.pinned }) },
  { label: t(props.task.favorite ? 'Remove from favorites' : 'Add to favorites'), icon: '☆', action: () => edit({ favorite: !props.task.favorite }) },
  { label: t('Move to project'), icon: '↪', action: () => dialog('move') },
  { label: t('Delete'), icon: '×', danger: true, action: () => dialog('deleteTask') },
])
</script>
<template>
  <div class="task-row" :class="{ active: route.name === 'task' && route.id === task.id }">
    <a class="item" :href="'#' + taskUrl(task.id)" @click="emit('navigate')">
      <span :class="['dot', task.status]" aria-hidden="true"></span>
      <span class="task-name">{{ task.title === 'New task' ? t('New task') : task.title }}</span>
      <span v-if="task.pinned || task.favorite" class="marked" :title="t(task.pinned ? 'Pinned' : 'Favorites')">{{ task.favorite ? '★' : '♧' }}</span>
    </a>
    <ActionMenu :label="t('More') + ': ' + task.title" :items="items" data-test="task-menu"/>
  </div>
</template>
<style scoped>
.task-row{display:flex;align-items:center;height:36px;border-radius:8px;padding-inline:0 4px}
.task-row:hover,.task-row.active{background:var(--a05)}
.item{display:flex;align-items:center;gap:10px;align-self:stretch;flex:1;min-width:0;padding:0 8px;text-decoration:none;color:var(--text);font-size:14px}
.task-name{flex:1;overflow:hidden;white-space:nowrap;text-overflow:ellipsis}
.dot{width:8px;height:8px;border-radius:50%;background:var(--text-4);flex:none}
.dot.running{background:var(--accent)}.dot.completed{background:var(--ok)}.dot.error{background:var(--err)}.dot.waiting,.marked{color:#d59525}.dot.waiting{background:#d59525}
.marked{font-size:12px}
</style>
