<script setup>
// The key form as a dialog (bottom sheet on a phone), opened from the model menus ("Connect my API key").
// Registered keys open the model picker straight away.
import { ref, watch, nextTick, onMounted, onBeforeUnmount } from 'vue'
import { keyForm, openPickerFor } from '../../stores/tiers.js'
import KeyForm from './KeyForm.vue'
import { t } from '../../lib/i18n.js'
const body = ref(null)
const close = () => { keyForm.request = null }
const done = j => { close(); if (j.model_id) openPickerFor(j.model_id) }
watch(() => keyForm.request, async v => { if (v) { await nextTick(); body.value?.querySelector('textarea')?.focus() } })
function onKey(e) {
  if (!keyForm.request) return
  if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); close(); return }
  if (e.key !== 'Tab') return
  const f = [...body.value.querySelectorAll('button:not([disabled]),textarea,a[href]')]
  const i = f.indexOf(document.activeElement)
  if (e.shiftKey ? i <= 0 : i === f.length - 1 || i < 0) { e.preventDefault(); f[e.shiftKey ? f.length - 1 : 0].focus() }
}
onMounted(() => document.addEventListener('keydown', onKey, true))
onBeforeUnmount(() => document.removeEventListener('keydown', onKey, true))
</script>
<template>
  <Teleport to="body">
    <Transition name="kd">
      <div v-if="keyForm.request" class="kd" data-test="key-dialog" @mousedown.self="close">
        <div ref="body" class="kd__body" role="dialog" aria-modal="true" aria-labelledby="kd-title">
          <header><h2 id="kd-title">{{ t('Connect my API key') }}</h2>
            <button type="button" class="kd__x" :aria-label="t('Close')" data-test="key-close" @click="close">
              <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"><path d="M3.500 3.500l9 9M12.500 3.500l-9 9"/></svg>
            </button></header>
          <KeyForm :request="keyForm.request" :session-id="keyForm.request.sessionId || null" @done="done" />
        </div>
      </div>
    </Transition>
  </Teleport>
</template>
<style scoped>
.kd{position:fixed;inset:0;z-index:210;display:flex;align-items:center;justify-content:center;padding:16px;background:var(--mask)}
.kd__body{width:440px;max-width:100%;box-sizing:border-box;padding:16px 20px 18px;background:var(--surface);color:var(--text);border:1px solid var(--a08);border-radius:16px;box-shadow:0 24px 64px rgba(0,0,0,.24)}
.kd header{display:flex;align-items:center;gap:8px;margin-bottom:10px}
.kd h2{flex:1;margin:0;font-size:17px;line-height:24px;font-weight:600}
.kd__x{width:32px;height:32px;border:0;border-radius:8px;background:none;color:var(--text-3);display:inline-flex;align-items:center;justify-content:center}
.kd__x:hover{background:var(--a06)}
.kd-enter-active,.kd-leave-active{transition:opacity var(--dur-mask,200ms) ease}
.kd-enter-active .kd__body,.kd-leave-active .kd__body{transition:opacity var(--dur-dialog,240ms) cubic-bezier(0.23,1,0.32,1),transform var(--dur-dialog,240ms) cubic-bezier(0.23,1,0.32,1)}
.kd-enter-from,.kd-leave-to{opacity:0}
.kd-enter-from .kd__body,.kd-leave-to .kd__body{opacity:0;transform:translateY(8px) scale(.98)}
@media (max-width:640px){
  .kd{align-items:flex-end;padding:0}
  .kd__body{width:100%;border-radius:16px 16px 0 0;border-bottom:0;padding:16px 16px calc(16px + env(safe-area-inset-bottom))}
  .kd-enter-from .kd__body,.kd-leave-to .kd__body{transform:translateY(24px)}
}
@media (prefers-reduced-motion:reduce){.kd-enter-active,.kd-leave-active,.kd-enter-active .kd__body,.kd-leave-active .kd__body{transition:none}}
</style>
