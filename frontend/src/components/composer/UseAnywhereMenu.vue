<script setup>
// "Use anywhere": the same agent from a phone (this address, installable to the home screen),
// or by voice (the Alexa custom skill webhook, deploy/alexa/README.md).
import { ref } from 'vue'
import Popover from './Popover.vue'
import { openSettings } from '../../lib/settings.js'
import { t } from '../../lib/i18n.js'
defineProps({ anchor: Object, open: Boolean })
const emit = defineEmits(['close'])
const copied = ref('')
const origin = typeof location !== 'undefined' ? location.origin : ''
async function copy(what, text) { try { await navigator.clipboard.writeText(text); copied.value = what } catch { copied.value = '' } }
</script>
<template>
  <Popover :anchor="anchor" :open="open" :width="320" :label="t('Use anywhere')" test="anywhere-pop" @close="emit('close')">
    <p class="cpop__title">{{ t('Use anywhere') }}</p>
    <button type="button" class="cpop__item" data-test="anywhere-phone" @click="copy('phone', origin + '/')">
      <span class="cpop__txt">{{ t('On your phone') }}<small>{{ copied === 'phone' ? t('Link copied') : t('Open this address on your phone and add it to the home screen') }}</small><code class="acode">{{ origin }}/</code></span></button>
    <button type="button" class="cpop__item" data-test="anywhere-voice" @click="copy('voice', origin + '/api/v1/alexa/webhook')">
      <span class="cpop__txt">{{ t('By voice (Alexa)') }}<small>{{ copied === 'voice' ? t('Link copied') : t('Skill endpoint for an Alexa custom skill') }}</small><code class="acode">{{ origin }}/api/v1/alexa/webhook</code></span></button>
    <button type="button" class="cpop__item" @click="emit('close'); openSettings('models')">
      <span class="cpop__txt">{{ t('Connect model') }}<small>{{ t('Use your own model keys everywhere') }}</small></span><span aria-hidden="true">›</span></button>
  </Popover>
</template>
<style>.acode{font-family:var(--font-mono,monospace);font-size:11px;color:var(--text-2,#5e5e5b);word-break:break-all}</style>
