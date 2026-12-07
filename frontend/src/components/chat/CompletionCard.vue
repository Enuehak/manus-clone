<script setup>
// What the finished turn amounted to: one-line summary, elapsed time, steps, tool calls, files, and a few
// follow-up requests that can be sent with one click.
import { t } from '../../lib/i18n.js'
defineProps({
  summary: { type: String, default: '' },
  elapsed: { type: String, default: '' },
  steps: { type: Object, default: () => ({ done: 0, total: 0 }) },
  tools: { type: Number, default: 0 },
  files: { type: Array, default: () => [] },         // [{name, attachment?}]
  suggestions: { type: Array, default: () => [] },   // strings; empty hides the row
})
const emit = defineEmits(['suggest', 'open-file'])
</script>

<template>
  <section class="done" data-test="completion-card" :aria-label="t('Task summary')">
    <p v-if="summary" class="done__sum" data-test="completion-summary">{{ summary }}</p>
    <dl class="done__stats">
      <div v-if="elapsed" data-test="completion-elapsed"><dt>{{ t('Elapsed') }}</dt><dd>{{ elapsed }}</dd></div>
      <div v-if="steps.total" data-test="completion-steps"><dt>{{ t('Steps') }}</dt><dd>{{ steps.done }}/{{ steps.total }}</dd></div>
      <div v-if="tools" data-test="completion-tools"><dt>{{ t('Tool calls') }}</dt><dd>{{ tools }}</dd></div>
      <div data-test="completion-files"><dt>{{ t('Files') }}</dt><dd>{{ files.length }}</dd></div>
    </dl>
    <ul v-if="files.length" class="done__files">
      <li v-for="f in files.slice(0, 4)" :key="f.name">
        <component :is="f.attachment ? 'button' : 'span'" class="done__file" :type="f.attachment ? 'button' : null" :title="f.name"
          @click="f.attachment && emit('open-file', f.attachment)">
          <svg width="13" height="13" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.3" stroke-linejoin="round" aria-hidden="true"><path d="M4 2h5.5L12.5 5v9H4z M9.5 2v3h3" /></svg>
          <span>{{ f.name }}</span>
        </component>
      </li>
      <li v-if="files.length > 4" class="done__file done__file--more">+{{ files.length - 4 }}</li>
    </ul>
    <div v-if="suggestions.length" class="done__next">
      <span class="done__nexthead">{{ t('Continue with') }}</span>
      <div class="done__chips">
        <button v-for="s in suggestions" :key="s" type="button" class="done__chip" data-test="suggestion" @click="emit('suggest', s)">
          <span>{{ s }}</span>
          <svg width="13" height="13" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3.5 8h9M8.5 4l4 4-4 4" /></svg>
        </button>
      </div>
    </div>
  </section>
</template>

<style scoped>
.done{margin:10px 0 20px;padding:14px 16px;max-width:570px;border:1px solid var(--a10);border-radius:12px;background:var(--surface)}
.done__sum{margin:0 0 10px;font-size:14px;line-height:21px;color:var(--text)}
.done__stats{display:flex;flex-wrap:wrap;gap:8px 24px;margin:0}
.done__stats div{display:flex;flex-direction:column;gap:1px;min-width:56px}
.done__stats dt{font-size:11.5px;line-height:16px;color:var(--text-3)}
.done__stats dd{margin:0;font-size:15px;line-height:22px;font-weight:500;color:var(--text);font-variant-numeric:tabular-nums}
.done__files{list-style:none;display:flex;flex-wrap:wrap;gap:6px;margin:12px 0 0;padding:0}
.done__files li{min-width:0;max-width:100%}
.done__file{display:inline-flex;align-items:center;gap:5px;max-width:100%;padding:3px 9px;border:1px solid var(--a10);border-radius:999px;background:var(--t04);color:var(--text-2);font:inherit;font-size:12.5px;line-height:18px}
.done__file span{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
button.done__file{cursor:pointer}
button.done__file:hover{border-color:var(--a20);color:var(--text)}
.done__next{margin-top:14px;padding-top:12px;border-top:1px solid var(--a06)}
.done__nexthead{display:block;margin-bottom:8px;font-size:12px;line-height:16px;color:var(--text-3)}
.done__chips{display:flex;flex-wrap:wrap;gap:8px}
.done__chip{display:inline-flex;align-items:center;gap:6px;max-width:100%;padding:6px 12px;border:1px solid var(--a14);border-radius:999px;background:none;color:var(--text);font:inherit;font-size:13px;line-height:18px;text-align:left;cursor:pointer}
.done__chip:hover{border-color:var(--th-accent);background:var(--ac04)}
.done__chip svg{flex:none;color:var(--text-3)}
@media (max-width:720px){.done{padding:12px}.done__stats{gap:8px 18px}}
</style>
