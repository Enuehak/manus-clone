<script setup>
// The chat card left by a registered key (`model_choices`): provider, masked key and the model of each
// thinking depth — the saved placement when there is one (`model_tiers`), otherwise the recommendation
// with a button that opens the picker.
import { computed } from 'vue'
import { providerName, TIER_IDS } from '../../stores/tiers.js'
import { t } from '../../lib/i18n.js'
const props = defineProps({
  choice: { type: Object, required: true },   // model_choices data
  saved: { type: Object, default: null },     // {fast, balanced, deep} once stored
  readonly: { type: Boolean, default: false },
})
const emit = defineEmits(['pick'])
const LABEL = { fast: 'Fast', balanced: 'Balanced', deep: 'Deep' }
const shownTiers = computed(() => props.saved || props.choice.recommended || {})
</script>
<template>
  <div class="mcc" :class="{ saved: !!saved }" data-test="model-card" :data-saved="saved ? '1' : '0'">
    <div class="mcc__head">
      <span class="mcc__prov">{{ providerName(choice.provider) }}</span>
      <code>····{{ choice.key_last4 }}</code>
      <span class="mcc__state" data-test="model-card-state">{{ saved ? t('Models saved') : t('Recommended models') }}</span>
    </div>
    <dl class="mcc__rows">
      <div v-for="id in TIER_IDS" :key="id" class="mcc__row" :data-tier="id">
        <dt>{{ t(LABEL[id]) }}</dt><dd :title="shownTiers[id] || ''">{{ shownTiers[id] || choice.default_model || '—' }}</dd>
      </div>
    </dl>
    <button v-if="!readonly" type="button" class="mcc__btn" data-test="model-card-open" @click="emit('pick')">{{ saved ? t('Change') : t('Choose models') }}</button>
  </div>
</template>
<style scoped>
.mcc{width:360px;max-width:100%;margin:10px 0 2px;padding:12px 14px;border:1px solid var(--a10);border-radius:12px;background:var(--surface);animation:th-fade-in var(--dur-dialog,240ms) cubic-bezier(0.23,1,0.32,1) both}
.mcc__head{display:flex;align-items:center;gap:8px;font-size:14px;line-height:20px;min-width:0}
.mcc__prov{font-weight:600;white-space:nowrap}
.mcc__head code{font-family:var(--font-mono);font-size:12px;color:var(--text-3);white-space:nowrap}
.mcc__state{margin-left:auto;font-size:12px;line-height:18px;padding:0 8px;border-radius:9px;background:var(--a06);color:var(--text-3);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.mcc.saved .mcc__state{background:var(--ac09);color:var(--accent)}
.mcc__rows{margin:10px 0 0;display:flex;flex-direction:column;gap:4px}
.mcc__row{display:flex;align-items:baseline;gap:12px;font-size:13px;line-height:20px}
.mcc__row dt{flex:none;width:56px;color:var(--text-3)}
.mcc__row dd{margin:0;flex:1;min-width:0;font-family:var(--font-mono);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.mcc__btn{margin-top:10px;height:32px;padding:0 12px;border:1px solid var(--a10);border-radius:8px;background:none;font-size:13px;font-weight:500;color:var(--text)}
.mcc__btn:hover{background:var(--a04)}
.mcc__btn:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
@media (prefers-reduced-motion:reduce){.mcc{animation:none}}
</style>
