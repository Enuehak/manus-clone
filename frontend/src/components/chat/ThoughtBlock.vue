<script setup>
// Collapsible "thought process": the server's `thinking` events for one step (or for the planning phase),
// appended live. Open while the step runs, folds itself when it ends; a manual toggle wins from then on.
import { computed, ref, watch } from 'vue'
import { statusText, fmtDuration } from '../../lib/humanize.js'
import { now } from '../../lib/clock.js'
import { t } from '../../lib/i18n.js'
import '../thinking/animations.css'

const props = defineProps({
  lines: { type: Array, default: () => [] },     // [{id, text, ts}]
  running: { type: Boolean, default: false },
  start: { type: Number, default: null },        // ms; defaults to the first line
  end: { type: Number, default: null },          // ms; defaults to the last line
  ko: { type: Boolean, default: false },
})
const manual = ref(null)
const open = computed(() => manual.value ?? props.running)
watch(() => props.running, r => { if (!r) manual.value = null })   // step ended: auto-collapse
const elapsed = computed(() => {
  const a = props.start ?? props.lines[0]?.ts
  if (!a) return ''
  const b = props.running ? now.value : (props.end ?? props.lines[props.lines.length - 1]?.ts ?? a)
  return fmtDuration(Math.max(0, b - a), props.ko)
})
</script>

<template>
  <div class="thought" :class="{ 'is-running': running, 'is-open': open }" data-test="thought-block">
    <button type="button" class="thought__head" :aria-expanded="open" data-test="thought-toggle" @click="manual = !open">
      <svg class="thought__ico" width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.3" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
        <path d="M8 1.8v2M8 12.2v2M1.8 8h2M12.2 8h2M3.6 3.6l1.4 1.4M11 11l1.4 1.4M12.4 3.6L11 5M5 11l-1.4 1.4" /></svg>
      <span class="thought__label" :class="{ 'th-shimmer': running }">{{ t(running ? 'Thinking' : 'Thought process') }}</span>
      <span v-if="elapsed" class="thought__time" data-test="thought-time">{{ elapsed }}</span>
      <svg class="th-chevron" :class="{ 'is-open': open }" width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"><path d="M4 6l4 4 4-4" /></svg>
    </button>
    <TransitionGroup v-if="open" name="th-item" tag="ol" class="thought__lines" appear>
      <li v-for="(l, i) in lines" :key="l.id" class="thought__line narration" :class="{ 'is-last': running && i === lines.length - 1 }">{{ statusText(l.text, ko) }}</li>
    </TransitionGroup>
  </div>
</template>

<style scoped>
.thought{max-width:100%}
.thought__head{display:inline-flex;align-items:center;gap:6px;height:24px;padding:0;border:0;background:none;color:var(--text-3);font:inherit;font-size:13px;line-height:18px;cursor:pointer}
.thought__head:hover{color:var(--text-2)}
.thought__ico{flex:none}
.is-running .thought__ico{animation:th-spin 2400ms linear infinite;color:var(--th-accent)}
.thought__time{font-size:12px;font-variant-numeric:tabular-nums;opacity:.85}
.thought__time::before{content:'· '}
.thought__lines{list-style:none;margin:2px 0 4px;padding:0 0 0 12px;border-left:2px solid var(--a10);display:flex;flex-direction:column;gap:4px}
.thought__line{margin:0;font-size:13.5px;line-height:21px;color:var(--text-2);word-break:break-word}
.thought__line.is-last{color:var(--text)}
@media (prefers-reduced-motion:reduce){.is-running .thought__ico{animation:none}}
</style>
