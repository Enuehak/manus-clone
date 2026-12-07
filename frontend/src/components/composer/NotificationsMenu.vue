<script setup>
import { watch } from 'vue'
import Popover from './Popover.vue'
import { items, markSeen, askPermission } from '../../stores/notify.js'
import { loadTasks } from '../../stores/session.js'
import { go } from '../../router.js'
import { taskUrl } from '../../stores/workspace.js'
import { t } from '../../lib/i18n.js'
const props = defineProps({ anchor: Object, open: Boolean })
const emit = defineEmits(['close'])
watch(() => props.open, o => { if (o) { loadTasks().catch(() => {}); askPermission() } else markSeen() })
const ago = ms => { const s = Math.max(0, (Date.now() - ms) / 1000)
  return s < 60 ? t('just now') : s < 3600 ? Math.floor(s / 60) + ' ' + t('min ago') : s < 86400 ? Math.floor(s / 3600) + ' ' + t('h ago') : new Date(ms).toLocaleDateString() }
const openIt = id => { emit('close'); go(taskUrl(id)) }
</script>
<template>
  <Popover :anchor="anchor" :open="open" :width="320" :label="t('Notifications')" test="notifications-pop" @close="emit('close')">
    <p class="cpop__title">{{ t('Notifications') }}</p>
    <p v-if="!items.length" class="cpop__empty">{{ t('No notifications yet. Finished tasks show up here.') }}</p>
    <button v-for="n in items" :key="n.id + n.at" type="button" class="cpop__item" :class="{ unread: n.unread }" data-test="notification" @click="openIt(n.id)">
      <span class="ndot" :class="n.status" aria-hidden="true"></span>
      <span class="cpop__txt"><span class="ntitle">{{ n.title === 'New task' ? t('New task') : n.title }}</span><small>{{ t(n.label) }} · {{ ago(n.at) }}</small></span>
    </button>
  </Popover>
</template>
<style>
.ndot{flex:none;width:8px;height:8px;border-radius:50%;background:var(--text-4,#c4c4c4)}
.ndot.completed{background:var(--ok,#25ba3b)}.ndot.error,.ndot.failed{background:var(--err,#d33)}.ndot.waiting{background:#c98a00}
.cpop__item.unread .ntitle{font-weight:600}
.ntitle{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
</style>
