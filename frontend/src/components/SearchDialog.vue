<script setup>
import { nextTick, ref, watch } from 'vue'
import { api, openTaskLink } from '../stores/workspace.js'
import { go } from '../router.js'
import { t } from '../lib/i18n.js'

const emit = defineEmits(['close'])
const query = ref('')
const results = ref([])
const busy = ref(true)
const error = ref('')
const index = ref(0)
const rows = ref(null)
const date = new Intl.DateTimeFormat(undefined, { month: 'short', day: 'numeric' })
watch(query, (value, old, onCleanup) => {
  let current = true
  const q = value.trim()
  results.value = []
  busy.value = true
  error.value = ''
  index.value = 0
  const timer = setTimeout(async () => {
    try {
      const response = await api(q ? 'search?q=' + encodeURIComponent(q) : 'sessions')
      if (current) results.value = q ? response : response.slice(0, 25)
    } catch (e) {
      if (current) error.value = e.message
    } finally {
      if (current) busy.value = false
    }
  }, q ? 180 : 0)
  onCleanup(() => { current = false; clearTimeout(timer) })
}, { immediate: true })
function choose(task) {
  emit('close')
  if (task) openTaskLink(task.id)
  else go('/')
}
async function keys(event) {
  if (event.isComposing) return
  const offset = query.value.trim() ? 0 : 1
  const count = results.value.length + offset
  if (!count) return
  if (event.key === 'Enter') {
    event.preventDefault()
    choose(results.value[index.value - offset])
  } else if (['ArrowDown', 'ArrowUp'].includes(event.key)) {
    event.preventDefault()
    index.value = (index.value + (event.key === 'ArrowDown' ? 1 : count - 1)) % count
    await nextTick()
    rows.value?.querySelector('[aria-selected=true]')?.scrollIntoView({ block: 'nearest' })
  }
}
</script>
<template>
  <div class="search-bar">
    <svg width="18" height="18" viewBox="0 0 18 18" fill="none" stroke="currentColor" stroke-width="1.5"><circle cx="7.5" cy="7.5" r="4.5"/><path d="m11 11 4 4"/></svg>
    <input v-model="query" autofocus type="search" maxlength="200" :placeholder="t('Search tasks…')" :aria-label="t('Search tasks…')"
      role="combobox" aria-expanded="true" aria-controls="task-search-results"
      :aria-activedescendant="results.length || !query.trim() ? 'task-result-' + index : undefined" @keydown="keys">
    <button type="button" :aria-label="t('Close')" @click="emit('close')">×</button>
  </div>
  <div id="task-search-results" ref="rows" class="results" role="listbox" :aria-label="t('Tasks')">
    <button v-if="!query.trim()" id="task-result-0" class="result" type="button" role="option" :aria-selected="index === 0" @click="choose()">
      <span class="result-icon">+</span><span>{{ t('New task') }}</span>
    </button>
    <p v-if="!query.trim() && results.length" class="group">{{ t('Recent tasks') }}</p>
    <button v-for="(task, i) in results" :id="'task-result-' + (i + Number(!query.trim()))" :key="task.id"
      class="result" type="button" role="option" :aria-selected="index === i + Number(!query.trim())" @click="choose(task)">
      <span class="result-icon" aria-hidden="true">▤</span>
      <span class="result-copy"><b>{{ task.title === 'New task' ? t('New task') : task.title }}</b><small v-if="task.snippet">{{ task.snippet }}</small></span>
      <time>{{ date.format(new Date(task.updated * 1000)) }}</time>
    </button>
    <p v-if="error" class="empty" role="alert">{{ error }}</p>
    <p v-else-if="busy" class="empty" role="status">{{ t('Loading…') }}</p>
    <p v-else-if="!results.length && query.trim()" class="empty">{{ t('No matching tasks') }}</p>
  </div>
</template>
<style scoped>
.search-bar{display:flex;align-items:center;gap:14px;padding:16px 14px 16px 20px;border-bottom:1px solid var(--border);color:var(--text-2)}
.search-bar input{flex:1;min-width:0;border:0;padding:0;background:none;color:var(--text);font:inherit;outline:none}
.search-bar button{width:28px;height:28px;border:0;border-radius:6px;background:none;font-size:22px;line-height:1}
.search-bar button:hover{background:var(--a06)}
.results{padding:8px;overflow:auto;min-height:0}
.result{display:flex;align-items:center;gap:14px;width:100%;min-height:40px;padding:6px 12px;border:0;border-radius:8px;background:none;text-align:start;font-size:14px}
.result:hover,.result[aria-selected=true]{background:var(--a05)}
.result-copy{display:grid;flex:1;min-width:0}
.result-copy b,.result-copy small{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.result-copy b{font-weight:500}
.result-copy small,time,.result-icon,.empty,.group{color:var(--text-3)}
time{font-size:12px;flex:none}
.group{padding:8px 12px 2px;margin:0;font-size:13px}
.empty{text-align:center;padding:8px;font-size:14px}
</style>
