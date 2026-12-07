<script setup>
// A menu that floats next to its anchor button (teleported to <body>, so the composer's own markup
// and measured geometry stay unchanged). Opens above the anchor when there is no room below.
import { ref, watch, onBeforeUnmount, nextTick } from 'vue'
const props = defineProps({ anchor: Object, open: Boolean, width: { type: Number, default: 280 }, label: String, test: String })
const emit = defineEmits(['close'])
const pop = ref(null)
const style = ref({})
function place() {
  const a = props.anchor?.getBoundingClientRect?.(); if (!a) return
  const h = pop.value?.offsetHeight || 240, vw = window.innerWidth, vh = window.innerHeight
  const left = Math.max(8, Math.min(a.left, vw - props.width - 8))
  const below = a.bottom + 8 + h <= vh
  style.value = { left: left + 'px', width: Math.min(props.width, vw - 16) + 'px',
    ...(below ? { top: a.bottom + 6 + 'px' } : { bottom: (vh - a.top + 6) + 'px' }) }
}
const away = e => { if (pop.value?.contains(e.target) || props.anchor?.contains?.(e.target)) return; emit('close') }
const esc = e => { if (e.key === 'Escape') emit('close') }
watch(() => props.open, async o => {
  document.removeEventListener('mousedown', away); document.removeEventListener('keydown', esc); window.removeEventListener('resize', place)
  if (!o) return
  await nextTick(); place()
  document.addEventListener('mousedown', away); document.addEventListener('keydown', esc); window.addEventListener('resize', place)
  pop.value?.querySelector('button,input,a')?.focus?.()
}, { immediate: true })
onBeforeUnmount(() => { document.removeEventListener('mousedown', away); document.removeEventListener('keydown', esc); window.removeEventListener('resize', place) })
</script>
<template>
  <Teleport to="body">
    <div v-if="open" ref="pop" class="cpop" role="menu" :aria-label="label" :data-test="test" :style="style"><slot /></div>
  </Teleport>
</template>
<style>
.cpop{position:fixed;z-index:200;background:var(--surface,#fff);border:1px solid var(--a08,rgba(0,0,0,.08));border-radius:12px;box-shadow:0 12px 32px rgba(0,0,0,.12);padding:6px;max-height:min(60vh,420px);overflow:auto;font-size:14px;line-height:20px;color:var(--text,#1a1a1a)}
.cpop__title{margin:6px 8px 4px;font-size:12px;line-height:16px;color:var(--text-3,#858481)}
.cpop__item{display:flex;align-items:center;gap:10px;width:100%;text-align:left;border:0;background:none;border-radius:8px;padding:7px 8px;font:inherit;color:inherit;cursor:pointer}
.cpop__item:hover,.cpop__item:focus-visible{background:var(--a04,rgba(0,0,0,.04));outline:none}
.cpop__item[aria-checked=true]{background:var(--ac06,rgba(0,129,242,.06))}
.cpop__txt{flex:1;min-width:0;display:flex;flex-direction:column}
.cpop__txt small{font-size:12px;line-height:16px;color:var(--text-3,#858481)}
.cpop__check{flex:none;color:var(--accent,#0081f2)}
.cpop hr{border:0;border-top:1px solid var(--a06,rgba(0,0,0,.06));margin:4px 2px}
.cpop__empty{margin:8px;color:var(--text-3,#858481);font-size:13px}
.cpop__sw{flex:none;width:30px;height:18px;border-radius:9px;background:var(--a12,rgba(0,0,0,.12));position:relative;transition:background .15s}
.cpop__sw::after{content:"";position:absolute;top:2px;left:2px;width:14px;height:14px;border-radius:50%;background:#fff;transition:transform .15s}
.cpop__item[aria-checked=true] .cpop__sw{background:var(--accent,#0081f2)}
.cpop__item[aria-checked=true] .cpop__sw::after{transform:translateX(12px)}
</style>
