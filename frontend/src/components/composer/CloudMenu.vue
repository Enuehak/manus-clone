<script setup>
// Where the task runs: its own cloud computer (one sandbox per task). "My Browser" is Computer Use:
// taking control of that computer's browser yourself (live view); the item opens that setting.
import Popover from './Popover.vue'
import { preferences, openSettings } from '../../lib/settings.js'
import { t } from '../../lib/i18n.js'
defineProps({ anchor: Object, open: Boolean })
const emit = defineEmits(['close'])
</script>
<template>
  <Popover :anchor="anchor" :open="open" :width="290" :label="t('Cloud')" test="cloud-pop" @close="emit('close')">
    <p class="cpop__title">{{ t('Where the task runs') }}</p>
    <div class="cpop__item" role="menuitemradio" aria-checked="true">
      <span class="cpop__txt">{{ t('Cloud computer') }}<small>{{ t('A private computer is started for each task and closed when it ends') }}</small></span>
      <svg class="cpop__check" width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M3 8.4l3.2 3.2L13 4.8"/></svg>
    </div>
    <button type="button" class="cpop__item" data-test="cloud-my-browser" @click="emit('close'); openSettings('computer')">
      <span class="cpop__txt">{{ t('My Browser') }}<small>{{ t(preferences.computer_use ? 'Take control of the task browser: on' : 'Take control of the task browser: off') }}</small></span><span aria-hidden="true">›</span>
    </button>
  </Popover>
</template>
