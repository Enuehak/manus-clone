<script setup>
// Paste one or more API keys (one per line). The text is masked while typed, sent once to
// POST /api/models/keys and dropped; only masks (sk-a…x9ZZ) come back and nothing is kept in the browser.
import { ref, computed } from 'vue'
import { submitKeys, modelRows, providerName } from '../../stores/tiers.js'
import ProviderIcon from './ProviderIcon.vue'
import { t } from '../../lib/i18n.js'
const props = defineProps({
  request: { type: Object, default: () => ({}) },   // {provider, url, max}
  sessionId: { type: String, default: null },
})
const emit = defineEmits(['done'])
const text = ref(''), busy = ref(false), err = ref(''), results = ref([]), show = ref(false)
const max = computed(() => props.request.max || 10)
const have = computed(() => props.request.provider
  ? modelRows.list.filter(m => m.provider === props.request.provider).length : null)
const lines = computed(() => text.value.split(/\s+/).filter(Boolean).length)
async function send() {
  if (!text.value.trim() || busy.value) return
  busy.value = true; err.value = ''; results.value = []
  const raw = text.value
  text.value = ''                       // the field never keeps a key after it was sent
  try {
    const j = await submitKeys(raw, props.sessionId)
    results.value = j.results || []
    if (j.model_id) emit('done', j)
  } catch (e) { err.value = e.message || String(e) } finally { busy.value = false }
}
// where a person creates a key themselves when the request named no provider (backend: keychat.KEY_PAGES)
const PAGES = {
  gemini: 'https://aistudio.google.com/apikey', openai: 'https://platform.openai.com/api-keys',
  anthropic: 'https://console.anthropic.com/settings/keys', groq: 'https://console.groq.com/keys',
  openrouter: 'https://openrouter.ai/keys',
}
</script>
<template>
  <form class="kf" data-test="key-form" @submit.prevent="send">
    <div class="kf__head">
      <ProviderIcon :provider="request.provider || ''" :size="22" />
      <b>{{ request.provider ? t('{provider} API key').replace('{provider}', providerName(request.provider)) : t('API key') }}</b>
      <span v-if="have != null" class="kf__count" data-test="key-count">{{ have }} / {{ max }}</span>
    </div>
    <p class="kf__hint">{{ t('Paste up to {n} keys, one per line. Each is checked, encrypted and added to the pool.').replace('{n}', max) }}</p>
    <div class="kf__box">
      <textarea v-model="text" class="kf__in" :class="{ plain: show }" rows="3" autocomplete="off" autocapitalize="off" autocorrect="off"
        spellcheck="false" data-test="key-input" :aria-label="t('API keys, one per line')" :placeholder="t('Paste your API key')"
        @keydown.enter.exact="e => { if (!e.isComposing && lines <= 1) { e.preventDefault(); send() } }"></textarea>
      <button type="button" class="kf__eye" :aria-pressed="show" :aria-label="t(show ? 'Hide keys' : 'Show keys')" @click="show = !show">
        <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.3" stroke-linecap="round" stroke-linejoin="round"><path d="M1.500 8S4 3.500 8 3.500 14.500 8 14.500 8 12 12.500 8 12.500 1.500 8 1.500 8z"/><circle cx="8" cy="8" r="2"/><path v-if="!show" d="M2.500 2.500l11 11"/></svg>
      </button>
    </div>
    <div class="kf__foot">
      <a v-if="request.url" class="kf__link" :href="request.url" target="_blank" rel="noopener noreferrer" data-test="key-link">{{ t('Get a key') }} ↗</a>
      <span v-else class="kf__links" data-test="key-links">
        <a v-for="(u, k) in PAGES" :key="k" class="kf__link" :href="u" target="_blank" rel="noopener noreferrer">{{ providerName(k) }} ↗</a>
      </span>
      <span class="kf__grow"></span>
      <button type="submit" class="kf__btn" :disabled="!text.trim() || busy" data-test="key-submit">{{ t(busy ? 'Checking…' : 'Register keys') }}</button>
    </div>
    <p class="kf__note">{{ t('You create the key yourself on the provider page; this app never signs in for you.') }}</p>
    <ul v-if="results.length" class="kf__res" data-test="key-results">
      <li v-for="(r, i) in results" :key="i" :class="{ bad: !r.ok }"><code>{{ r.masked }}</code><span>{{ r.ok ? t('Saved') : (r.reason || t('Not accepted')) }}</span></li>
    </ul>
    <p v-if="err" class="kf__err" role="alert" data-test="key-error">{{ err }}</p>
  </form>
</template>
<style scoped>
.kf{display:flex;flex-direction:column;gap:8px;min-width:0;color:var(--text)}
.kf__head{display:flex;align-items:center;gap:8px;font-size:14px;line-height:20px}
.kf__head b{font-weight:600;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.kf__count{margin-left:auto;font-size:12px;line-height:18px;padding:0 8px;border-radius:9px;background:var(--a06);color:var(--text-3);font-variant-numeric:tabular-nums;white-space:nowrap}
.kf__hint,.kf__note{margin:0;font-size:12px;line-height:17px;color:var(--text-3)}
.kf__box{position:relative}
.kf__in{display:block;width:100%;box-sizing:border-box;resize:vertical;min-height:72px;max-height:220px;padding:10px 40px 10px 12px;border:1px solid var(--a10);border-radius:10px;background:none;color:var(--text);font-family:var(--font-mono);font-size:13px;line-height:18px;outline:0;-webkit-text-security:disc;text-security:disc}
.kf__in.plain{-webkit-text-security:none;text-security:none}
.kf__in:focus{border-color:var(--accent)}
.kf__eye{position:absolute;top:6px;right:6px;width:28px;height:28px;border:0;border-radius:8px;background:none;color:var(--text-3);display:inline-flex;align-items:center;justify-content:center}
.kf__eye:hover{background:var(--a06)}
.kf__foot{display:flex;align-items:center;gap:8px}
.kf__grow{flex:1}
.kf__link{font-size:13px;color:var(--accent);text-decoration:none;white-space:nowrap}
.kf__link:hover{text-decoration:underline}
.kf__btn{height:34px;padding:0 14px;border:0;border-radius:10px;background:var(--btn-black);color:var(--on-black);font-size:13px;font-weight:500;white-space:nowrap}
.kf__btn:disabled{opacity:.45}
.kf__res{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;gap:2px;font-size:12px;line-height:18px}
.kf__res li{display:flex;gap:8px;color:var(--ok)}
.kf__res li.bad{color:var(--err)}
.kf__res code{font-family:var(--font-mono);color:var(--text-2);flex:none}
.kf__res span{min-width:0;overflow-wrap:anywhere}
.kf__err{margin:0;font-size:13px;color:var(--err)}
.kf button:focus-visible,.kf a:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
@media (max-width:640px){.kf__in{font-size:16px;line-height:22px}.kf__btn{height:40px}}
.kf__links{display:flex;flex-wrap:wrap;gap:4px 12px;min-width:0}
.kf__foot:has(.kf__links){flex-wrap:wrap}
</style>
