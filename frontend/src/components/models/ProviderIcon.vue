<script setup>
// The mark of the company that made a model (lib/providerIcons.js); a letter tile or a neutral chip otherwise.
import { computed } from 'vue'
import { ICONS, LETTERS } from '../../lib/providerIcons.js'
import { providerName } from '../../lib/modelInfo.js'
const props = defineProps({ provider: { type: String, default: '' }, size: { type: Number, default: 20 } })
const icon = computed(() => ICONS[props.provider])
const letter = computed(() => LETTERS[props.provider])
</script>
<template>
  <span class="pi" :style="{ width: size + 'px', height: size + 'px' }" :data-provider="provider || 'unknown'"
    :data-kind="icon ? 'logo' : letter ? 'letter' : 'neutral'" role="img" :aria-label="providerName(provider) || 'AI'">
    <svg v-if="icon" viewBox="0 0 24 24" :width="size" :height="size" :fill="icon.color || 'currentColor'" aria-hidden="true"><path :d="icon.path"/></svg>
    <span v-else-if="letter" class="pi__l" :style="{ fontSize: Math.round(size * .55) + 'px' }" aria-hidden="true">{{ letter }}</span>
    <svg v-else viewBox="0 0 24 24" :width="size" :height="size" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="7" y="7" width="10" height="10" rx="2"/><path d="M10 3.500v3.5M14 3.500v3.5M10 17v3.5M14 17v3.5M3.500 10h3.500M3.500 14h3.500M17 10h3.500M17 14h3.500"/></svg>
  </span>
</template>
<style scoped>
.pi{flex:none;display:inline-flex;align-items:center;justify-content:center;color:inherit;line-height:1}
.pi__l{width:100%;height:100%;display:flex;align-items:center;justify-content:center;border-radius:28%;border:1px solid currentColor;font-weight:600;font-family:var(--font-ui,system-ui);opacity:.85;box-sizing:border-box}
</style>
