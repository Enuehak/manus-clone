<script setup>
// Assistant text. A message that has just arrived is revealed progressively with a caret (the server sends
// whole messages, so the reveal is client-side); replayed history renders at once.
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { md } from '../../lib/markdown.js'

const props = defineProps({
  text: { type: String, default: '' },
  stream: { type: Boolean, default: false },
  id: { type: String, default: '' },
})
const emit = defineEmits(['tick'])
const played = (globalThis.__mcStreamed ||= new Set())   // a message streams once per page load
const chars = computed(() => Array.from(props.text))
const calm = typeof matchMedia === 'function' && matchMedia('(prefers-reduced-motion: reduce)').matches
const live = props.stream && !calm && !played.has(props.id) && chars.value.length > 12
const shown = ref(live ? 0 : Infinity)
let timer = null
const stop = () => { if (timer) { clearInterval(timer); timer = null } shown.value = Infinity; played.add(props.id) }
if (live) {
  // ~1.6 s for any length, never slower than 3 characters per frame
  const step = Math.max(3, Math.ceil(chars.value.length / 55))
  timer = setInterval(() => {
    shown.value += step
    emit('tick')
    if (shown.value >= chars.value.length) stop()
  }, 30)
}
watch(() => props.text, () => { if (!timer) shown.value = Infinity })
onBeforeUnmount(() => { if (timer) clearInterval(timer) })
const streaming = computed(() => shown.value < chars.value.length)
const html = computed(() => {
  if (!streaming.value) return md(props.text)
  let part = chars.value.slice(0, shown.value).join('')
  if ((part.match(/```/g) || []).length % 2) part += '\n```'   // keep a half-arrived code fence a code block
  return md(part)
})
</script>

<template>
  <div class="md" :class="{ 'is-streaming': streaming }" :data-streaming="streaming ? '1' : null" v-html="html" />
</template>
