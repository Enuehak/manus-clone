<script setup>
// Model picker: one model per thinking depth (fast | balanced | deep) for a stored API key.
// Opens by itself when a pasted key is registered (`model_choices`), and from the chat card, the
// header chip and Settings. Shows the provider, the masked key (last four only) and the chat models
// of that key; the recommended model of each depth is preselected.
// Keys: Esc closes, Tab stays inside, Enter on the default button saves, Enter in the search box
// takes the first match, arrows move through the list.
// Each row: the maker's mark, a readable name, the id (and the relay it comes through), what the model is
// good at (quick / all-round / most capable) and its context window when that is published.
import { ref, computed, watch, nextTick, onMounted, onBeforeUnmount } from 'vue'
import { picker, closePicker, savePicker, providerName, TIER_IDS } from '../../stores/tiers.js'
import { makerOf, modelLabel2, contextLabel } from '../../lib/modelInfo.js'
import ProviderIcon from './ProviderIcon.vue'
import { t } from '../../lib/i18n.js'
import '../thinking/animations.css'

const LABEL = { fast: 'Fast', balanced: 'Balanced', deep: 'Deep' }
const HINT = { fast: 'Light, quick replies', balanced: 'Everyday tasks', deep: 'Hard, multi-step work' }
const c = computed(() => picker.choice)
const sel = ref({})
const active = ref('fast')
const q = ref('')
const body = ref(null)
const okBtn = ref(null)
const rec = computed(() => c.value?.recommended || {})
const KIND = { fast: 'Quick', balanced: 'All-round', deep: 'Most capable' }
const group = ref('all')
// what a row shows: the server's catalogue entry when it sent one, else derived from the id
const infoOf = m => ({ ...makerOf(c.value?.provider, m), label: modelLabel2(m), depth: null, context: null, ...(c.value?.info?.[m] || {}) })
const makers = computed(() => [...new Set((c.value?.models || []).map(m => infoOf(m).maker))])
const chips = computed(() => makers.value.length > 1
  ? [{ id: 'all', label: t('All') }, ...makers.value.map(k => ({ id: 'm:' + k, label: providerName(k), maker: k }))]
  : [{ id: 'all', label: t('All') }, ...TIER_IDS.filter(d => (c.value?.models || []).some(m => infoOf(m).depth === d)).map(d => ({ id: 'd:' + d, label: t(KIND[d]) }))])
const shown = computed(() => {
  let all = c.value?.models || []
  const g = group.value
  if (g.startsWith('m:')) all = all.filter(m => infoOf(m).maker === g.slice(2))
  if (g.startsWith('d:')) all = all.filter(m => infoOf(m).depth === g.slice(2))
  const words = q.value.trim().toLowerCase().split(/\s+/).filter(Boolean)
  return words.length ? all.filter(m => words.every(w => (m + ' ' + infoOf(m).label).toLowerCase().includes(w))) : all
})
// rows in list order, with a heading where the maker changes (only when a key reaches several makers)
const rows = computed(() => {
  const many = makers.value.length > 1, out = []
  const list = many ? [...shown.value].sort((a, b) => makers.value.indexOf(infoOf(a).maker) - makers.value.indexOf(infoOf(b).maker)) : shown.value
  let last = null
  for (const m of list) { const i = infoOf(m); out.push({ m, i, head: many && i.maker !== last ? i.maker : null }); last = i.maker }
  return out
})
const changed = computed(() => TIER_IDS.some(id => (sel.value[id] || null) !== (rec.value[id] || null)))
const usedBy = m => TIER_IDS.filter(id => sel.value[id] === m)

watch(c, async v => {
  if (!v) return
  sel.value = Object.fromEntries(TIER_IDS.map(id => [id, v.tiers?.[id] || v.recommended?.[id] || null]))
  active.value = 'fast'; q.value = ''; group.value = 'all'
  await nextTick(); okBtn.value?.focus()
}, { immediate: true })

const assign = m => { sel.value = { ...sel.value, [active.value]: m } }
const reset = () => { sel.value = Object.fromEntries(TIER_IDS.map(id => [id, rec.value[id] || null])) }
const save = () => savePicker(sel.value)
const focusables = () => [...(body.value?.querySelectorAll('button:not([disabled]),input,[tabindex="0"]') || [])]
function onKey(e) {
  if (!c.value) return
  if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); closePicker(); return }
  if (e.key === 'Tab') {
    const f = focusables(); if (!f.length) return
    const i = f.indexOf(document.activeElement)
    if (e.shiftKey ? i <= 0 : i === f.length - 1 || i < 0) { e.preventDefault(); f[e.shiftKey ? f.length - 1 : 0].focus() }
    return
  }
  const el = document.activeElement
  if (e.key === 'Enter' && el?.classList.contains('mp__search') && !e.isComposing) {
    e.preventDefault(); if (rows.value.length) assign(rows.value[0].m); return
  }
  if ((e.key === 'ArrowDown' || e.key === 'ArrowUp') && (el?.classList.contains('mp__opt') || el?.classList.contains('mp__search'))) {
    const opts = [...body.value.querySelectorAll('.mp__opt')]; if (!opts.length) return
    e.preventDefault()
    const i = opts.indexOf(el)
    opts[Math.max(0, Math.min(opts.length - 1, i + (e.key === 'ArrowDown' ? 1 : -1)))].focus()
    return
  }
  if (e.key === 'Enter' && el?.classList.contains('mp__opt')) { e.preventDefault(); assign(el.dataset.model) }
}
onMounted(() => document.addEventListener('keydown', onKey, true))
onBeforeUnmount(() => document.removeEventListener('keydown', onKey, true))
</script>

<template>
  <Teleport to="body">
    <Transition name="mp">
      <div v-if="c" class="mp" data-test="model-picker" @mousedown.self="closePicker()">
        <div ref="body" class="mp__body" role="dialog" aria-modal="true" aria-labelledby="mp-title">
          <header class="mp__head">
            <ProviderIcon class="mp__logo" :provider="c.provider" :size="28" />
            <div class="mp__ttl">
              <h2 id="mp-title">{{ t('Choose models') }}</h2>
              <p data-test="mp-key"><b>{{ providerName(c.provider) }}</b><span class="mp__dot">·</span><code>····{{ c.key_last4 }}</code><span class="mp__dot">·</span>{{ t('{n} models').replace('{n}', (c.models || []).length) }}<template v-if="c.pool && c.pool.size > 1"><span class="mp__dot">·</span><span data-test="mp-pool">{{ t('{n} keys').replace('{n}', c.pool.size) }}</span></template></p>
            </div>
            <button type="button" class="mp__x" :aria-label="t('Close')" data-test="mp-close" @click="closePicker()">
              <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"><path d="M3.5 3.5l9 9M12.500 3.5l-9 9"/></svg>
            </button>
          </header>

          <div class="mp__tiers" role="radiogroup" :aria-label="t('Thinking level')">
            <button v-for="id in TIER_IDS" :key="id" type="button" role="radio" class="mp__tier" :class="{ on: active === id }"
              :aria-checked="active === id" :data-tier="id" @click="active = id">
              <span class="mp__tl"><b>{{ t(LABEL[id]) }}</b><i v-if="sel[id] && sel[id] === rec[id]">{{ t('Recommended') }}</i></span>
              <span class="mp__tm" :title="sel[id] || ''" data-test="mp-tier-model">{{ sel[id] || t('Default model') }}</span>
              <span class="mp__th">{{ t(HINT[id]) }}</span>
            </button>
          </div>

          <div class="mp__find">
            <svg width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"><circle cx="7" cy="7" r="4.5"/><path d="M10.500 10.500L14 14"/></svg>
            <input v-model="q" class="mp__search" type="search" :placeholder="t('Search models')" :aria-label="t('Search models')" data-test="mp-search" autocomplete="off" spellcheck="false" />
          </div>
          <div class="mp__chips" role="tablist" :aria-label="t('Filter models')" data-test="mp-chips">
            <button v-for="ch in chips" :key="ch.id" type="button" role="tab" class="mp__chip" :class="{ on: group === ch.id }"
              :aria-selected="group === ch.id" :data-chip="ch.id" @click="group = ch.id">
              <ProviderIcon v-if="ch.maker" :provider="ch.maker" :size="14" />{{ ch.label }}</button>
          </div>
          <p class="mp__for">{{ t('Model for {tier}').replace('{tier}', t(LABEL[active])) }}</p>
          <div class="mp__list" role="listbox" :aria-label="t('Model for {tier}').replace('{tier}', t(LABEL[active]))" data-test="mp-list">
            <template v-for="r in rows" :key="r.m">
              <p v-if="r.head" class="mp__grp" :data-group="r.head">{{ providerName(r.head) }}</p>
              <button type="button" role="option" class="mp__opt" :class="{ on: sel[active] === r.m }"
                :aria-selected="sel[active] === r.m" :data-model="r.m" @click="assign(r.m)">
                <ProviderIcon class="mp__ico" :provider="r.i.maker" :size="24" />
                <span class="mp__main">
                  <span class="mp__name">{{ r.i.label }}</span>
                  <span class="mp__desc"><code>{{ r.m }}</code><template v-if="r.i.via"> · via {{ providerName(r.i.via) }}</template></span>
                </span>
                <span class="mp__meta">
                  <span v-for="u in usedBy(r.m)" :key="u" class="mp__tag" :class="{ cur: u === active }">{{ t(LABEL[u]) }}</span>
                  <span v-if="r.i.depth" class="mp__kind" :data-kind="r.i.depth">{{ t(KIND[r.i.depth]) }}</span>
                  <span v-if="r.i.context" class="mp__ctx" :title="t('Context window')">{{ contextLabel(r.i.context) }}</span>
                </span>
                <svg class="mp__check" :class="{ show: sel[active] === r.m }" width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M3 8.4l3.2 3.2L13 4.8"/></svg>
              </button>
            </template>
            <p v-if="!shown.length" class="mp__empty" data-test="mp-empty">{{ t('No models match') }}</p>
          </div>

          <p v-if="picker.error" class="mp__err" role="alert" data-test="mp-error">{{ t('Could not save') }} ({{ picker.error }})</p>
          <footer class="mp__foot">
            <button v-if="changed" type="button" class="mp__link" data-test="mp-reset" @click="reset">{{ t('Reset to recommended') }}</button>
            <span class="mp__grow"></span>
            <button type="button" class="mp__btn" data-test="mp-later" @click="closePicker()">{{ t('Later') }}</button>
            <button ref="okBtn" type="button" class="mp__btn mp__btn--ok" :disabled="picker.busy" data-test="mp-save" @click="save">{{ picker.busy ? t('Saving…') : t('Use these') }}</button>
          </footer>
        </div>
      </div>
    </Transition>
  </Teleport>
</template>

<style>
.mp{position:fixed;inset:0;z-index:200;background:var(--mask);display:flex;align-items:center;justify-content:center;padding:24px}
.mp__body{width:560px;max-width:100%;max-height:min(640px,100%);display:flex;flex-direction:column;background:var(--surface);color:var(--text);border:1px solid var(--a08);border-radius:16px;box-shadow:0 16px 48px rgba(0,0,0,.24);font-family:var(--font-ui);overflow:hidden}
.mp-enter-active,.mp-leave-active{transition:opacity var(--dur-mask,200ms) ease}
.mp-enter-active .mp__body,.mp-leave-active .mp__body{transition:opacity var(--dur-dialog,240ms) cubic-bezier(0.23,1,0.32,1),transform var(--dur-dialog,240ms) cubic-bezier(0.23,1,0.32,1)}
.mp-enter-from,.mp-leave-to{opacity:0}
.mp-enter-from .mp__body,.mp-leave-to .mp__body{opacity:0;transform:translateY(8px) scale(.98)}
.mp__logo{margin-top:8px;color:var(--text)}
.mp__head{display:flex;align-items:flex-start;gap:12px;padding:18px 16px 12px 20px}
.mp__ttl{flex:1;min-width:0}
.mp__ttl h2{margin:0;font-size:17px;line-height:24px;font-weight:600}
.mp__ttl p{margin:2px 0 0;font-size:13px;line-height:18px;color:var(--text-3);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.mp__ttl p b{font-weight:500;color:var(--text-2)}
.mp__ttl code{font-family:var(--font-mono);font-size:12px}
.mp__dot{margin:0 6px}
.mp__x{flex:none;width:32px;height:32px;border:0;border-radius:8px;background:none;color:var(--text-3);display:inline-flex;align-items:center;justify-content:center}
.mp__x:hover{background:var(--a06)}
.mp__tiers{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px;padding:0 20px}
.mp__tier{min-width:0;display:flex;flex-direction:column;gap:2px;text-align:left;padding:10px 12px;border:1px solid var(--a10);border-radius:12px;background:none;transition:border-color var(--dur-hover,150ms),background var(--dur-hover,150ms)}
.mp__tier:hover{background:var(--a03)}
.mp__tier.on{border-color:var(--accent);background:var(--ac06)}
.mp__tl{display:flex;align-items:center;gap:6px;font-size:13px;line-height:18px}
.mp__tl b{font-weight:600}
.mp__tl i{font-style:normal;font-size:11px;line-height:16px;padding:0 6px;border-radius:6px;background:var(--ac09);color:var(--accent);white-space:nowrap}
.mp__tm{font-size:13px;line-height:18px;font-family:var(--font-mono);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.mp__th{font-size:12px;line-height:16px;color:var(--text-3);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.mp__find{display:flex;align-items:center;gap:8px;margin:14px 20px 0;padding:0 12px;height:36px;border:1px solid var(--a10);border-radius:10px;color:var(--text-3)}
.mp__find:focus-within{border-color:var(--accent)}
.mp__search{flex:1;min-width:0;border:0;outline:0;background:none;font:inherit;font-size:14px;color:var(--text)}
.mp__search::-webkit-search-cancel-button{display:none}
.mp__for{margin:10px 20px 4px;font-size:12px;line-height:16px;color:var(--text-3)}
.mp__list{flex:1;min-height:96px;overflow-y:auto;padding:0 12px 4px;overscroll-behavior:contain}
.mp__chips{flex:none;display:flex;gap:6px;margin:10px 20px 0;overflow-x:auto;scrollbar-width:none;padding:2px}
.mp__chips::-webkit-scrollbar{display:none}
.mp__chip{flex:none;height:28px;display:inline-flex;align-items:center;gap:6px;padding:0 12px;border:1px solid var(--a10);border-radius:14px;background:none;font-size:13px;line-height:18px;color:var(--text-2);white-space:nowrap;transition:background var(--dur-hover,150ms),border-color var(--dur-hover,150ms),color var(--dur-hover,150ms)}
.mp__chip:hover{background:var(--a04)}
.mp__chip.on{background:var(--btn-black);border-color:transparent;color:var(--on-black)}
.mp__grp{position:sticky;top:0;z-index:1;margin:0;padding:8px 8px 4px;background:var(--surface);font-size:11px;line-height:16px;font-weight:600;letter-spacing:.04em;text-transform:uppercase;color:var(--text-3)}
.mp__opt{width:100%;min-height:52px;display:flex;align-items:center;gap:12px;text-align:left;padding:7px 10px;border:0;border-radius:10px;background:none;font-size:14px;line-height:20px;color:var(--text);transition:background var(--dur-hover,150ms)}
.mp__opt:hover{background:var(--a04)}
.mp__opt.on{background:var(--ac06)}
.mp__ico{color:var(--text)}
.mp__main{flex:1;min-width:0;display:flex;flex-direction:column}
.mp__name{overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-size:14px;line-height:20px;font-weight:500}
.mp__desc{overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-size:12px;line-height:16px;color:var(--text-3)}
.mp__desc code{font-family:var(--font-mono);font-size:11.5px}
.mp__meta{flex:none;display:flex;align-items:center;gap:4px;max-width:46%;flex-wrap:wrap;justify-content:flex-end}
.mp__tag,.mp__kind,.mp__ctx{flex:none;font-size:11px;line-height:18px;padding:0 7px;border-radius:9px;white-space:nowrap}
.mp__tag{background:var(--a06);color:var(--text-3)}
.mp__tag.cur{background:var(--ac09);color:var(--accent)}
.mp__kind{border:1px solid var(--a10);color:var(--text-2);line-height:16px}
.mp__ctx{color:var(--text-3);font-family:var(--font-mono);padding:0 2px;font-variant-numeric:tabular-nums}
.mp__check{flex:none;color:var(--accent);opacity:0;transform:scale(.6);transition:opacity var(--dur-hover,150ms),transform var(--dur-hover,150ms)}
.mp__check.show{opacity:1;transform:none}
.mp__empty{margin:16px 8px;font-size:13px;color:var(--text-3)}
.mp__err{margin:0 20px;font-size:13px;line-height:18px;color:var(--err)}
.mp__foot{display:flex;align-items:center;gap:8px;padding:12px 20px 16px;border-top:1px solid var(--a06)}
.mp__grow{flex:1}
.mp__link{border:0;background:none;padding:0;font-size:13px;color:var(--text-3);text-decoration:underline;text-underline-offset:2px}
.mp__btn{height:36px;padding:0 14px;border:1px solid var(--a10);border-radius:10px;background:none;font-size:14px;font-weight:500;color:var(--text);white-space:nowrap}
.mp__btn:hover{background:var(--a04)}
.mp__btn--ok{border-color:transparent;background:var(--btn-black);color:var(--on-black)}
.mp__btn--ok:hover{background:var(--btn-black);opacity:.9}
.mp__btn:disabled{opacity:.5}
.mp button:focus-visible,.mp__search:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
.mp__search:focus-visible{outline:0}
@media (max-width:640px){
  .mp{align-items:flex-end;padding:0}
  .mp__body{width:100%;max-height:88dvh;border-radius:16px 16px 0 0;border-bottom:0;padding-bottom:env(safe-area-inset-bottom)}
  .mp-enter-from .mp__body,.mp-leave-to .mp__body{transform:translateY(24px)}
  .mp__head{padding:16px 12px 10px 16px}
  .mp__tiers{grid-template-columns:1fr;gap:6px;padding:0 16px}
  .mp__tier{display:grid;grid-template-columns:auto minmax(0,1fr);align-items:center;column-gap:10px;padding:8px 12px;min-height:44px}
  .mp__tl{min-width:96px}
  .mp__tm{text-align:right}
  .mp__th{display:none}
  .mp__find{margin:12px 16px 0;height:40px}
  .mp__search{font-size:16px}
  .mp__for{margin:10px 16px 4px}
  .mp__list{padding:0 8px 4px}
  .mp__opt{min-height:56px}
  .mp__chips{margin:10px 16px 0}
  .mp__chip{height:32px}
  .mp__kind{display:none}
  .mp__foot{padding:10px 16px 14px}
  .mp__btn{height:44px}
  .mp__btn--ok{flex:1}
}
@media (prefers-reduced-motion:reduce){.mp-enter-active,.mp-leave-active,.mp-enter-active .mp__body,.mp-leave-active .mp__body{transition:none}}
</style>
