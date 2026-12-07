<script setup>
// Composer "Thinking" selector: icon button + popover with the three depths the backend accepts
// (fast | balanced | deep -> thinking_mode in the chat frame). Closed by default so the composer
// keeps the measured one-row look.
import { ref, onMounted, onBeforeUnmount } from 'vue'
import { prefs, THINKING } from '../../stores/prefs.js'
import { runModel, providerName } from '../../stores/tiers.js'
import ProviderIcon from '../models/ProviderIcon.vue'
import { t as tr } from '../../lib/i18n.js'
// tiers: {fast,balanced,deep} -> model id for this chat's key; without it, the key new tasks use.
const props = defineProps({ tiers: { type: Object, default: null }, provider: { type: String, default: '' } })
// the model that really answers at this depth (the placed one, or the built-in model without a key)
const modelOf = id => runModel(id, props.tiers, props.provider || null)
const open = ref(false)
const root = ref(null)
const pick = id => { prefs.thinking = id; open.value = false }
const away = e => { if (open.value && root.value && !root.value.contains(e.target)) open.value = false }
const esc = e => { if (e.key === 'Escape') open.value = false }
onMounted(() => { document.addEventListener('mousedown', away); document.addEventListener('keydown', esc) })
onBeforeUnmount(() => { document.removeEventListener('mousedown', away); document.removeEventListener('keydown', esc) })
</script>
<template>
  <div ref="root" class="tp" data-test="thinking">
    <button type="button" class="tp__btn tap44" :class="{ on: prefs.thinking !== 'fast' }" :aria-label="tr('Thinking level')"
      :aria-expanded="open" :title="tr('Thinking level')" @click="open = !open">
      <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.3" stroke-linecap="round" stroke-linejoin="round">
        <path d="M8 2.2l1.1 2.4 2.4 1.1-2.4 1.1L8 9.2 6.9 6.8 4.5 5.7l2.4-1.1z"/>
        <path d="M12.4 9.6l.6 1.3 1.3.6-1.3.6-.6 1.3-.6-1.3-1.3-.6 1.3-.6z"/>
      </svg>
    </button>
    <Transition name="tp-fade">
      <div v-if="open" class="tp__pop" role="menu" data-test="thinking-pop">
        <p class="tp__title">{{ tr('Thinking level') }}</p>
        <button v-for="t in THINKING" :key="t.id" type="button" role="menuitemradio" :aria-checked="prefs.thinking === t.id"
          class="tp__opt" :class="{ on: prefs.thinking === t.id }" :data-thinking="t.id" @click="pick(t.id)">
          <span class="tp__txt"><b>{{ tr(t.label) }}:</b> {{ tr(t.desc) }}<span v-if="modelOf(t.id).id" class="tp__model" :title="modelOf(t.id).label"><ProviderIcon :provider="modelOf(t.id).maker" :size="13" /><span data-test="thinking-model">{{ modelOf(t.id).id }}</span><i v-if="modelOf(t.id).via">via {{ providerName(modelOf(t.id).via) }}</i></span></span>
          <svg v-if="prefs.thinking === t.id" class="tp__check" width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M3 8.4l3.2 3.2L13 4.8"/></svg>
        </button>
      </div>
    </Transition>
  </div>
</template>
<style scoped>
.tp{position:relative;display:inline-flex}
.tp__btn{width:32px;height:32px;border-radius:50%;border:1px solid var(--a06);background:var(--surface);color:var(--icon-2);display:inline-flex;align-items:center;justify-content:center;padding:0}
.tp__btn:hover{background:var(--a03)}
.tp__btn.on{color:var(--accent);border-color:var(--ac28)}
.tp__pop{position:absolute;left:0;bottom:calc(100% + 8px);width:288px;background:var(--surface);border:1px solid var(--a08);border-radius:12px;box-shadow:0 12px 32px rgba(0,0,0,.12);padding:6px;z-index:60}
.tp__title{margin:6px 8px 4px;font-size:12px;line-height:16px;color:var(--text-3)}
.tp__opt{display:flex;align-items:center;gap:8px;width:100%;text-align:left;border:0;background:none;border-radius:8px;padding:7px 8px;font-size:14px;line-height:20px;color:var(--text)}
.tp__opt:hover{background:var(--a04)}
.tp__opt.on{background:var(--ac06)}
.tp__txt{flex:1;min-width:0}
.tp__txt b{font-weight:600}
.tp__model{display:flex;align-items:center;gap:5px;margin-top:1px;font-family:var(--font-mono);font-size:12px;line-height:16px;color:var(--text-3);min-width:0}
.tp__model>span:not(.pi){min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.tp__model .pi{color:var(--text-2)}
.tp__model i{flex:none;font-style:normal;font-family:var(--font-ui)}
.tp__check{color:var(--accent);flex:none}
.tp-fade-enter-active,.tp-fade-leave-active{transition:opacity 120ms ease,transform 120ms ease}
.tp-fade-enter-from,.tp-fade-leave-to{opacity:0;transform:translateY(4px)}
</style>
