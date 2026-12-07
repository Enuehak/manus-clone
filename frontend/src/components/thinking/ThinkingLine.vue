<script setup>
// Live status line: shimmer sweep (4000ms linear) + fade-in (350ms ease-in) on each text change.
// Keyed by text so every update remounts and replays the fade.
import './animations.css'
defineProps({
  text: { type: String, default: '' },
  active: { type: Boolean, default: true }, // false = static muted text, no shimmer
})
</script>

<template>
  <div class="thinking-line" role="status" aria-live="polite">
    <span v-if="text" :key="text" class="th-fade-in" :class="active ? 'th-shimmer' : 'is-static'">{{ text }}</span>
  </div>
</template>

<style scoped>
.thinking-line {
  font-family: var(--th-font);
  font-size: 14px;
  line-height: 20px;
  min-height: 20px;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}
.is-static { color: var(--th-muted); }
</style>
