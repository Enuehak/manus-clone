<script setup>
// Composer "Thinking" selector: icon button + popover with the five depths the backend accepts
// (instant | fast | balanced | deep | max -> thinking_mode in the chat frame). Closed by default so the
// composer keeps the measured one-row look; the button itself shows how deep it is set.
import { ref, computed, onMounted, onBeforeUnmount } from 'vue'
import { prefs, THINKING, TIER_OF } from '../../stores/prefs.js'
import { runModel, providerName } from '../../stores/tiers.js'
import ProviderIcon from '../models/ProviderIcon.vue'
import { t as tr } from '../../lib/i18n.js'
// tiers: {fast,balanced,deep} -> model id for this chat's key; without it, the key new tasks use.
const props = defineProps({ tiers: { type: Object, default: null }, provider: { type: String, default: '' } })
// the model that really answers at this depth (the placed one, or the built-in model without a key)
const modelOf = id => runModel(TIER_OF[id] || id, props.tiers, props.provider || null)
const open = ref(false)
const root = ref(null)
const level = computed(() => (THINKING.find(t => t.id === prefs.thinking) || THINKING[1]).level)
const current = computed(() => THINKING.find(t => t.id === prefs.thinking) || THINKING[1])
const pick = id => { prefs.thinking = id; open.value = false }
const away = e => { if (open.value && root.value && !root.value.contains(e.target)) open.value = false }
const esc = e => { if (e.key === 'Escape') open.value = false }
onMounted(() => { document.addEventListener('mousedown', away); document.addEventListener('keydown', esc) })
onBeforeUnmount(() => { document.removeEventListener('mousedown', away); document.removeEventListener('keydown', esc) })
</script>
<template>
  <div ref="root" class="tp" data-test="thinking">
    <button type="button" class="tp__btn tap44" :class="{ on: prefs.thinking !== 'fast' }" :aria-label="tr('Thinking level')"
      :aria-expanded="open" :title="`${tr('Thinking level')} · ${tr(current.label)}`" @click="open = !open">
      <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.3" stroke-linecap="round" stroke-linejoin="round">
        <path d="M8 2.2l1.1 2.4 2.4 1.1-2.4 1.1L8 9.2 6.9 6.8 4.5 5.7l2.4-1.1z"/>
        <path d="M12.4 9.6l.6 1.3 1.3.6-1.3.6-.6 1.3-.6-1.3-1.3-.6 1.3-.6z"/>
      </svg>
      <span class="tp__level" aria-hidden="true"><i v-for="n in 5" :key="n" :class="{ on: n <= level }" /></span>
    </button>
    <Transition name="tp-fade">
      <div v-if="open" class="tp__pop" role="menu" data-test="thinking-pop">
        <p class="tp__title"><span>{{ tr('Thinking level') }}</span><b>{{ tr(current.label) }}</b></p>
        <button v-for="(t, i) in THINKING" :key="t.id" type="button" role="menuitemradio" :aria-checked="prefs.thinking === t.id"
          class="tp__opt" :class="{ on: prefs.thinking === t.id }" :data-thinking="t.id"
          :style="{ '--i': i }" @click="pick(t.id)">
          <span class="tp__meter" aria-hidden="true"><i v-for="n in 5" :key="n" :class="{ on: n <= t.level }" /></span>
          <span class="tp__txt">
            <span class="tp__label">{{ tr(t.label) }}</span>
            <span class="tp__desc">{{ tr(t.desc) }}</span>
            <span v-if="modelOf(t.id).id" class="tp__model" :title="modelOf(t.id).label">
              <ProviderIcon :provider="modelOf(t.id).maker" :size="12" /><span data-test="thinking-model">{{ modelOf(t.id).id }}</span>
              <i v-if="modelOf(t.id).via">via {{ providerName(modelOf(t.id).via) }}</i>
            </span>
          </span>
          <span v-if="prefs.thinking === t.id" class="tp__check" aria-hidden="true">
            <svg width="12" height="12" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M3 8.4l3.2 3.2L13 4.8"/></svg>
          </span>
        </button>
      </div>
    </Transition>
  </div>
</template>
<style scoped>
.tp{position:relative;display:inline-flex}
.tp__btn{position:relative;width:32px;height:32px;border-radius:50%;border:1px solid var(--a06);background:var(--surface);color:var(--icon-2);
  display:inline-flex;align-items:center;justify-content:center;gap:3px;padding:0;transition:background 180ms var(--ease-out-quint),border-color 180ms,color 180ms,box-shadow 220ms}
.tp__btn:hover{background:var(--a03);border-color:var(--a12)}
.tp__btn.on{color:var(--accent);border-color:var(--ac28);box-shadow:0 0 0 3px var(--ac04)}
.tp__level{position:absolute;left:50%;bottom:3px;transform:translateX(-50%);display:flex;gap:1.5px;opacity:0;transition:opacity 220ms ease}
.tp__btn:hover .tp__level,.tp__btn.on .tp__level{opacity:1}
.tp__level i{width:1.5px;height:1.5px;border-radius:1px;background:currentColor;opacity:.2;transition:opacity 200ms,height 200ms}
.tp__level i.on{opacity:.9;height:2.5px}
.tp__pop{position:absolute;left:0;bottom:calc(100% + 10px);width:304px;background:var(--surface);border:1px solid var(--a10);border-radius:16px;
  box-shadow:0 1px 1px rgba(0,0,0,.03),0 18px 44px -12px rgba(0,0,0,.22),0 4px 12px -4px rgba(0,0,0,.10);
  padding:8px;z-index:60;transform-origin:bottom left;backdrop-filter:saturate(1.4) blur(6px)}
.tp__title{display:flex;align-items:baseline;justify-content:space-between;gap:8px;margin:6px 10px 8px;font-size:11px;line-height:16px;
  letter-spacing:.06em;text-transform:uppercase;color:var(--text-3)}
.tp__title b{font-size:11px;font-weight:600;letter-spacing:.02em;text-transform:none;color:var(--accent)}
.tp__opt{display:flex;align-items:flex-start;gap:10px;width:100%;text-align:left;border:0;background:none;border-radius:11px;
  padding:9px 10px;font:inherit;color:var(--text);cursor:pointer;position:relative;
  transition:background 160ms ease,transform 160ms var(--ease-out-quint)}
.tp__opt:hover{background:var(--a04)}
.tp__opt:active{transform:scale(.994)}
.tp__opt.on{background:linear-gradient(180deg,var(--ac06),var(--ac04))}
.tp__meter{display:flex;align-items:flex-end;gap:2px;height:18px;padding-top:4px;flex:none}
.tp__meter i{width:3px;border-radius:2px;background:var(--a12);transition:background 200ms ease,height 200ms ease}
.tp__meter i:nth-child(1){height:5px}.tp__meter i:nth-child(2){height:7px}.tp__meter i:nth-child(3){height:9px}
.tp__meter i:nth-child(4){height:12px}.tp__meter i:nth-child(5){height:15px}
.tp__opt.on .tp__meter i.on{background:var(--accent)}
.tp__opt:not(.on) .tp__meter i.on{background:var(--ac40,var(--a30,var(--accent)));opacity:.45}
.tp__txt{flex:1;min-width:0;display:flex;flex-direction:column;gap:1px}
.tp__label{font-size:14px;line-height:20px;font-weight:600;letter-spacing:-.01em}
.tp__desc{font-size:12.5px;line-height:17px;color:var(--text-3)}
.tp__model{display:flex;align-items:center;gap:5px;margin-top:3px;font-family:var(--font-mono);font-size:11px;line-height:15px;color:var(--text-3);min-width:0}
.tp__model>span:not(.pi){min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.tp__model .pi{color:var(--text-2)}
.tp__model i{flex:none;font-style:normal;font-family:var(--font-ui)}
.tp__check{flex:none;width:16px;height:16px;border-radius:50%;background:var(--accent);color:#fff;display:inline-flex;align-items:center;justify-content:center;margin-top:2px;
  box-shadow:0 1px 2px rgba(0,0,0,.18)}
.tp-fade-enter-active,.tp-fade-leave-active{transition:opacity 140ms ease,transform 180ms var(--ease-out-quint)}
.tp-fade-enter-from,.tp-fade-leave-to{opacity:0;transform:translateY(6px) scale(.985)}
</style>
