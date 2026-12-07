<script setup>
// Connectors: switch the agent's tool groups on or off for new messages (sent as `disabled_tools`;
// the backend hides them from the model and refuses a call to one).
import Popover from './Popover.vue'
import { CONNECTORS, connectors, toggleConnector } from '../../stores/composer.js'
import { openSettings } from '../../lib/settings.js'
import { t } from '../../lib/i18n.js'
defineProps({ anchor: Object, open: Boolean })
const emit = defineEmits(['close'])
</script>
<template>
  <Popover :anchor="anchor" :open="open" :width="300" :label="t('Connectors')" test="connectors-pop" @close="emit('close')">
    <p class="cpop__title">{{ t('Tools the agent may use') }}</p>
    <button v-for="c in CONNECTORS" :key="c.id" type="button" class="cpop__item" role="menuitemcheckbox"
      :aria-checked="!connectors.off.includes(c.id)" :data-connector="c.id" @click="toggleConnector(c.id)">
      <span class="cpop__txt">{{ t(c.label) }}<small>{{ t(c.desc) }}</small></span><span class="cpop__sw" aria-hidden="true"></span>
    </button>
    <hr/>
    <button type="button" class="cpop__item" @click="emit('close'); openSettings('skills')"><span class="cpop__txt">{{ t('Plugins & skills') }}</span><span aria-hidden="true">›</span></button>
  </Popover>
</template>
