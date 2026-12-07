<script setup>
// One tool call in the timeline: icon, readable title, live elapsed / final duration, state (running, done,
// failed, retry). The raw call (command, URL, query, error) only appears in the expandable detail.
// Root keeps the `tool-chip` class: clicking it selects the call for the computer panel, as the chip did.
import { computed, ref } from 'vue'
import { toolCard, fmtDuration } from '../../lib/humanize.js'
import { now } from '../../lib/clock.js'
import { t } from '../../lib/i18n.js'
import '../thinking/animations.css'

const props = defineProps({
  tool: { type: Object, default: () => ({}) },
  toolId: { type: [String, Number], default: null },
  stepId: { type: [String, Number], default: null },
  selected: { type: Boolean, default: false },
  retry: { type: Boolean, default: false },   // same call repeated after a failure
  ko: { type: Boolean, default: false },
})
const emit = defineEmits(['select'])
const ICONS = {
  terminal: 'M3 4h10v8H3z M5 7l2 1.5L5 10 M8.5 10H11',
  browser: 'M2 8a6 6 0 1 0 12 0a6 6 0 1 0-12 0 M2 8h12 M8 2c2 2 2 10 0 12 M8 2c-2 2-2 10 0 12',
  editor: 'M4 2h6l3 3v9H4z M10 2v3h3 M6 9h5 M6 11h3',
  search: 'M3 7a4 4 0 1 0 8 0a4 4 0 1 0-8 0 M10 10l3.5 3.5',
  image: 'M2.5 3.5h11v9h-11z M2.5 10l3-3 3 3 2-2 3 3 M10 6h.01',
  agents: 'M5.5 6.5a2 2 0 1 0 0-4a2 2 0 0 0 0 4 M2 13c0-2 1.5-3.5 3.5-3.5S9 11 9 13 M11 7a1.7 1.7 0 1 0 0-3.4 M11.5 9.6c1.5.3 2.5 1.6 2.5 3.4',
  clock: 'M2 8a6 6 0 1 0 12 0a6 6 0 1 0-12 0 M8 4.5V8l2.3 1.5',
  other: 'M4 8h8 M8 4v8',
}
const card = computed(() => toolCard(props.tool, props.ko))
const running = computed(() => props.tool?.status === 'calling')
const state = computed(() => running.value ? 'running' : card.value.failed ? 'failed' : 'done')
const time = computed(() => {
  if (running.value) {
    const ms = now.value - (props.tool.started_ms || now.value)
    return ms >= 1000 ? fmtDuration(ms, props.ko) : ''
  }
  const ms = props.tool.duration_ms ?? ((props.tool.ended_ms && props.tool.started_ms) ? props.tool.ended_ms - props.tool.started_ms : null)
  return ms == null ? '' : fmtDuration(ms, props.ko)
})
const error = computed(() => card.value.failed && props.tool.content?.error ? String(props.tool.content.error) : '')
const hasDetail = computed(() => !!(card.value.detail || error.value))
const open = ref(false)
</script>

<template>
  <div class="tool-chip tcard" :class="['is-' + state, { 'is-selected': selected, 'is-open': open }]" :data-state="state"
    :data-tool="tool.function || tool.name" data-test="tool-card" @click="emit('select', { stepId, toolId })">
    <button type="button" class="tcard__main" :title="card.title">
      <svg class="tcard__icon" width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.3"
        stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path :d="ICONS[card.icon] || ICONS.other" /></svg>
      <span class="tcard__title verb" :class="{ 'th-shimmer': running }" data-test="tool-title">{{ card.title }}</span>
      <code v-if="card.arg" class="tcard__arg arg">{{ card.arg }}</code>
      <span v-if="retry" class="tcard__retry" data-test="tool-retry">{{ t('Retry') }}</span>
      <span v-if="time" class="tcard__time" data-test="tool-time">{{ time }}</span>
      <span class="tcard__state" :aria-label="t(state === 'running' ? 'Running' : state === 'failed' ? 'Failed' : 'Done')">
        <svg v-if="state === 'running'" class="th-spin" width="14" height="14" viewBox="0 0 16 16" fill="none">
          <circle cx="8" cy="8" r="6" stroke="currentColor" stroke-opacity=".2" stroke-width="1.5" />
          <path d="M8 2a6 6 0 0 1 6 6" stroke="var(--th-accent)" stroke-width="1.5" stroke-linecap="round" /></svg>
        <svg v-else-if="state === 'failed'" width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"><circle cx="8" cy="8" r="6" /><path d="M8 5v3.4M8 11h.01" /></svg>
        <svg v-else width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M3.4 8.4l3 3L12.8 5" /></svg>
      </span>
    </button>
    <button v-if="hasDetail" type="button" class="tcard__more" :aria-expanded="open" :aria-label="t(open ? 'Hide details' : 'Show details')"
      data-test="tool-more" @click.stop="open = !open">
      <svg class="th-chevron" :class="{ 'is-open': open }" width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"><path d="M4 6l4 4 4-4" /></svg>
    </button>
    <div v-if="open" class="tcard__detail" data-test="tool-detail" @click.stop>
      <pre v-if="card.detail">{{ card.detail }}</pre>
      <p v-if="error" class="tcard__err">{{ error }}</p>
    </div>
  </div>
</template>

<style scoped>
.tcard{display:inline-flex;flex-wrap:wrap;align-items:center;max-width:100%;border:1px solid var(--t08);border-radius:10px;background:var(--t04);
  color:var(--th-muted);font-family:var(--th-font);font-size:13px;line-height:18px;cursor:pointer;
  transition:background-color 150ms var(--ease-tw),border-color 150ms var(--ease-tw),color 150ms var(--ease-tw)}
.tcard:hover{background:var(--t08);color:var(--th-text)}
.tcard.is-selected{border-color:var(--th-accent);color:var(--th-text);background:var(--ac06)}
.tcard.is-failed{border-color:var(--err-tsp,rgba(220,60,60,.25))}
.tcard__main{display:inline-flex;align-items:center;gap:6px;min-width:0;flex:1 1 auto;padding:4px 6px 4px 10px;border:0;background:none;color:inherit;font:inherit;cursor:pointer;text-align:left}
.tcard__main:focus-visible,.tcard__more:focus-visible{outline:2px solid var(--th-accent);outline-offset:2px;border-radius:8px}
.tcard__icon{flex:none}
.tcard__title{min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.tcard__arg{min-width:0;flex:0 1 auto;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-family:var(--th-mono);font-size:12px;color:var(--th-text);opacity:.8}
.tcard__retry{flex:none;padding:0 6px;border-radius:999px;background:var(--warn-tsp,rgba(230,150,20,.14));color:var(--warn,#b7791f);font-size:11px;line-height:16px}
.tcard__time{flex:none;font-size:12px;color:var(--text-3);font-variant-numeric:tabular-nums}
.tcard__state{flex:none;display:inline-flex;color:var(--text-3)}
.is-done .tcard__state{color:var(--ok)}
.is-failed .tcard__state{color:var(--err)}
.tcard__more{flex:none;display:inline-flex;align-items:center;justify-content:center;width:26px;height:26px;margin-right:2px;border:0;border-radius:6px;background:none;color:var(--text-3);cursor:pointer}
.tcard__more:hover{background:var(--t08);color:var(--th-text)}
.tcard__detail{flex:1 0 100%;min-width:0;padding:0 10px 8px;cursor:default}
.tcard__detail pre{margin:0;padding:8px 10px;max-height:180px;overflow:auto;border-radius:8px;background:var(--code-bg);color:var(--th-text);
  font-family:var(--th-mono);font-size:12px;line-height:18px;white-space:pre-wrap;word-break:break-all}
.tcard__err{margin:6px 0 0;color:var(--err);font-size:12px;line-height:18px;word-break:break-word}
</style>
