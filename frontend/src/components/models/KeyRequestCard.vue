<script setup>
// The chat card of a `key_request` event ("register a Gemini key"): the key form, inline.
import KeyForm from './KeyForm.vue'
defineProps({ request: { type: Object, required: true }, sessionId: { type: String, default: null }, readonly: Boolean })
</script>
<template>
  <div class="krc" data-test="key-card" :data-provider="request.provider || ''">
    <KeyForm v-if="!readonly" :request="request" :session-id="sessionId" />
  </div>
</template>
<style scoped>
.krc{width:400px;max-width:100%;margin:10px 0 2px;padding:12px 14px;border:1px solid var(--a10);border-radius:12px;background:var(--surface);box-sizing:border-box;animation:th-fade-in var(--dur-dialog,240ms) cubic-bezier(0.23,1,0.32,1) both}
.krc:empty{display:none}
@media (prefers-reduced-motion:reduce){.krc{animation:none}}
</style>
