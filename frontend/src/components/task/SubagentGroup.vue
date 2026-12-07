<script setup>
import { computed } from 'vue'
import ToolChip from '../thinking/ToolChip.vue'
import { toolChip } from '../../lib/toolLabel.js'
import '../thinking/animations.css'
// Nested group for `spawn_subagents`: one row per worker (`subagent` events share
// parent_tool_call_id with the spawn chip), each with the thinking lines and tool chips that worker's
// events carried (their `subagent_id`), and the result line it finished with.
const props = defineProps({
  workers: { type: Array, default: () => [] },
  tools: { type: Object, default: () => ({}) },
  selectedToolId: { type: String, default: null },
})
const emit = defineEmits(['select-tool'])
const num = id => String(id || '').split('.').map(n => parseInt(n, 10) || 0)
const list = computed(() => [...props.workers].sort((a, b) => {
  const x = num(a.subagent_id), y = num(b.subagent_id)
  return (x[0] - y[0]) || ((x[1] || 0) - (y[1] || 0))
}))
const done = computed(() => list.value.filter(w => w.status === 'completed').length)
const running = computed(() => list.value.some(w => w.status === 'running'))
const shortResult = w => {
  const t = String(w.result || '').replace(/\s+/g, ' ').trim()
  return t.length > 220 ? t.slice(0, 220).replace(/\s\S*$/, '') + '…' : t
}
</script>

<template>
  <div class="sa" data-test="subagent-group">
    <div class="sa__head">
      <span class="sa__ico">
        <svg v-if="running" class="th-spin" width="12" height="12" viewBox="0 0 16 16" fill="none">
          <circle cx="8" cy="8" r="6" stroke="currentColor" stroke-opacity=".25" stroke-width="1.6" />
          <path d="M8 2a6 6 0 0 1 6 6" stroke="var(--th-accent)" stroke-width="1.6" stroke-linecap="round" /></svg>
        <svg v-else width="12" height="12" viewBox="0 0 12 12" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M2 6.4l2.6 2.6L10 3.4" /></svg>
      </span>
      <span class="sa__title">{{ list.length }} sub-agent{{ list.length === 1 ? '' : 's' }}</span>
      <span class="sa__count" data-test="subagent-count">{{ done }}/{{ list.length }} done</span>
    </div>

    <div v-for="w in list" :key="w.subagent_id" class="sa__w" :class="'is-' + w.status" data-test="subagent" :data-subagent-id="w.subagent_id">
      <div class="sa__row">
        <span class="sa__wico">
          <svg v-if="w.status === 'running'" class="th-spin" width="13" height="13" viewBox="0 0 16 16" fill="none">
            <circle cx="8" cy="8" r="6.5" stroke="currentColor" stroke-opacity=".2" stroke-width="1.5" />
            <path d="M8 1.5a6.5 6.5 0 0 1 6.5 6.5" stroke="var(--th-accent)" stroke-width="1.5" stroke-linecap="round" /></svg>
          <span v-else-if="w.status === 'completed'" class="sa__check"><svg width="8" height="8" viewBox="0 0 10 10" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M2 5.2l2 2L8 3" /></svg></span>
          <span v-else class="sa__fail">!</span>
        </span>
        <span class="sa__task" :title="w.task">{{ w.task }}</span>
        <span class="sa__id">{{ w.subagent_id }}</span>
      </div>
      <div v-if="w.items && w.items.length" class="sa__body">
        <template v-for="x in w.items" :key="x.id">
          <p v-if="x.type === 'text'" class="sa__note">{{ x.text }}</p>
          <ToolChip v-else v-bind="toolChip(tools[x.id])" :tool-id="x.id" :step-id="w.step_id"
            :selected="selectedToolId === x.id" :running="tools[x.id]?.status === 'calling'"
            @select="emit('select-tool', $event.toolId)" />
        </template>
      </div>
      <p v-if="w.status !== 'running' && w.result" class="sa__res" data-test="subagent-result">{{ shortResult(w) }}</p>
    </div>
  </div>
</template>

<style scoped>
.sa{margin:6px 0 4px;padding-left:10px;border-left:1px dashed rgba(0,0,0,.12);max-width:100%}
.sa__head{display:flex;align-items:center;gap:6px;height:22px;color:var(--text-3);font-size:12px;line-height:16px}
.sa__ico{width:12px;height:12px;display:inline-flex;align-items:center;justify-content:center;flex:none}
.sa__title{flex:none;font-weight:500;color:var(--text-2)}
.sa__count{flex:none;margin-left:2px}
.sa__w{padding:1px 0 3px}
.sa__row{display:flex;align-items:center;gap:6px;min-height:24px;min-width:0}
.sa__wico{width:13px;height:13px;display:inline-flex;align-items:center;justify-content:center;flex:none;color:var(--text-2)}
.sa__check{width:15px;height:15px;border-radius:9999px;background:var(--fill-tsp);display:inline-flex;align-items:center;justify-content:center;color:var(--text-2)}
.sa__fail{width:15px;height:15px;border-radius:50%;background:#f25a5a14;color:var(--err);font-size:10px;display:inline-flex;align-items:center;justify-content:center}
.sa__task{font-size:13px;line-height:19px;color:var(--text);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;min-width:0;flex:1}
.sa__id{flex:none;font-family:var(--font-mono);font-size:11px;line-height:16px;color:var(--text-3);opacity:.8}
.sa__body{display:flex;flex-direction:column;align-items:flex-start;gap:4px;padding:2px 0 2px 19px;min-width:0}
.sa__note{margin:0;font-size:12px;line-height:18px;color:var(--text-3)}
.sa__res{margin:0;padding:0 0 2px 19px;font-size:12px;line-height:17px;color:var(--text-3);word-break:break-word}
.sa__w.is-failed .sa__task{color:var(--err)}
</style>
