<script setup>
import { t as tr } from '../../lib/i18n.js'
// Tool row chip: icon + action verb + mono argument, e.g. "Executing command `ls`".
// Emits `select` (with stepId/toolId) so the parent can sync the computer panel.
import { computed } from 'vue'
import './animations.css'

const props = defineProps({
  tool: { type: String, default: 'terminal' }, // terminal | browser | editor | search | image | other
  verb: { type: String, required: true },      // "Executing command"
  arg: { type: String, default: '' },          // "ls"
  stepId: { type: [String, Number], default: null },
  toolId: { type: [String, Number], default: null },
  selected: { type: Boolean, default: false },
  running: { type: Boolean, default: false },
})
const emit = defineEmits(['select'])

// Simple inline SVG paths (generic shapes, 16px, stroke icons)
const ICONS = {
  terminal: 'M3 4h10v8H3z M5 7l2 1.5L5 10 M8.5 10H11',
  browser: 'M2 8a6 6 0 1 0 12 0a6 6 0 1 0-12 0 M2 8h12 M8 2c2 2 2 10 0 12 M8 2c-2 2-2 10 0 12',
  editor: 'M4 2h6l3 3v9H4z M10 2v3h3 M6 9h5 M6 11h3',
  search: 'M3 7a4 4 0 1 0 8 0a4 4 0 1 0-8 0 M10 10l3.5 3.5',
  image: 'M2.5 3.5h11v9h-11z M2.5 10l3-3 3 3 2-2 3 3 M10 6h.01',
  other: 'M4 8h8 M8 4v8',
}
const path = computed(() => ICONS[props.tool] || ICONS.other)
function onClick() { emit('select', { stepId: props.stepId, toolId: props.toolId }) }
</script>

<template>
  <button type="button" class="tool-chip" :class="{ 'is-selected': selected }" :title="arg ? `${tr(verb)} ${arg}` : tr(verb)" @click="onClick">
    <svg class="icon" width="16" height="16" viewBox="0 0 16 16" fill="none"
      stroke="currentColor" stroke-width="1.3" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
      <path :d="path" />
    </svg>
    <span class="verb" :class="{ 'th-shimmer': running }">{{ tr(verb) }}</span>
    <code v-if="arg" class="arg">{{ arg }}</code>
  </button>
</template>

<style scoped>
.tool-chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  max-width: 100%;
  padding: 3px 10px;
  border: 1px solid var(--t08);
  border-radius: 999px;
  background: var(--t04);
  color: var(--th-muted);
  font-family: var(--th-font);
  font-size: 13px;
  line-height: 18px;
  cursor: pointer;
  transition: background-color 150ms var(--ease-tw), border-color 150ms var(--ease-tw), color 150ms var(--ease-tw);
}
.tool-chip:hover { background: var(--t08); color: var(--th-text); }
.tool-chip.is-selected { border-color: var(--th-accent); color: var(--th-text); background: var(--ac06); }
.tool-chip:focus-visible { outline: 2px solid var(--th-accent); outline-offset: 2px; }
.icon { flex: none; }
.verb { flex: none; white-space: nowrap; }
.arg {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-family: var(--th-mono);
  font-size: 12px;
  color: var(--th-text);
  opacity: .8;
}
</style>
