<script setup>
// Model settings: paste an API key -> POST /api/models (backend detects provider, verifies, stores encrypted).
// The raw key is never stored in the browser. Selected model id is kept in localStorage('model_id') and sent with each chat.
import { ref, computed, onMounted } from 'vue'
import { detectProvider } from '../lib/provider.js'
import { openPickerFor, syncActive, picker, TIER_IDS } from '../stores/tiers.js'
import { t } from '../lib/i18n.js'
import { watch } from 'vue'
import ManusApiKeys from '../components/ManusApiKeys.vue'
defineProps({ embedded: Boolean })
const key=ref(''),model=ref(''),base=ref(''),busy=ref(false),err=ref(''),ok=ref('')
const models=ref([]),selected=ref(localStorage.getItem('model_id')||'builtin')
const provider=computed(()=>detectProvider(key.value))
async function load(){try{const r=await fetch('/api/models');if(!r.ok)throw new Error('HTTP '+r.status);models.value=await r.json()}catch(e){err.value='Could not load models: '+e.message}}
async function save(){
  if(!key.value.trim()||busy.value)return
  busy.value=true;err.value='';ok.value=''
  try{
    const r=await fetch('/api/models',{method:'POST',headers:{'content-type':'application/json'},
      body:JSON.stringify({api_key:key.value.trim(),base_url:base.value.trim()||null,model:model.value.trim()||null})})
    const j=await r.json().catch(()=>({}))
    if(!r.ok)throw new Error(j.detail||('HTTP '+r.status))
    ok.value=`Added ${j.provider} key ending ${j.key_last4}`;key.value='';model.value='';base.value='';await load()
  }catch(e){err.value=e.message}finally{busy.value=false}
}
const pick=id=>{selected.value=id;localStorage.setItem('model_id',id);syncActive(id)}
// "Models by thinking level": the same picker the chat opens; the list is re-read when it closes.
const LABEL={fast:'Fast',balanced:'Balanced',deep:'Deep'}
watch(()=>picker.choice,v=>{if(!v){selected.value=localStorage.getItem('model_id')||'builtin';load()}})
onMounted(load)
</script>
<template>
  <section class="set" :class="{ embedded }"><h2 v-if="!embedded">{{ t('Models') }}</h2>
    <h3>{{ t('Use for new tasks') }}</h3>
    <ul class="models">
      <li v-for="m in models" :key="m.id" :class="{on:selected===m.id}" data-test="model-row">
        <label><input type="radio" name="model" :checked="selected===m.id" @change="pick(m.id)"/>
          <span>{{m.label||m.provider}} · {{m.default_model}}</span><code v-if="m.key_last4">…{{m.key_last4}}</code></label>
        <div v-if="m.id!=='builtin'" class="tiers" data-test="model-tiers">
          <span v-for="id in TIER_IDS" :key="id" class="tier" :data-tier="id"><b>{{t(LABEL[id])}}</b>{{(m.tiers&&m.tiers[id])||m.default_model}}</span>
          <button type="button" class="tbtn" data-test="edit-tiers" @click="openPickerFor(m.id)">{{t('Models by thinking level')}}</button>
        </div>
      </li>
    </ul>
    <h3>{{ t('Add a model') }}</h3>
    <label>{{ t('API key') }}<input v-model="key" type="password" :placeholder="t('Paste your API key')" autocomplete="off" data-test="api-key"/></label>
    <p v-if="provider" class="det" data-test="detected">{{ t('Looks like:') }} <b>{{provider}}</b></p>
    <label>{{ t('Model (optional)') }}<input v-model="model" :placeholder="t('e.g. default for provider')"/></label>
    <label>{{ t('Base URL (optional)') }}<input v-model="base" placeholder="https://…"/></label>
    <button class="btn" :disabled="!key.trim()||busy" @click="save" data-test="add-model">{{ t(busy ? 'Checking…' : 'Add model') }}</button>
    <p v-if="err" class="err" role="alert" data-test="model-error">{{err}}</p>
    <p v-if="ok" class="okmsg" data-test="model-ok">{{ok}}</p>
    <ManusApiKeys/>
  </section>
</template>
<style scoped>
.set{max-width:560px;margin:0 auto;padding:60px 20px;display:flex;flex-direction:column;gap:14px}
.set.embedded{max-width:none;padding:0}
h3{margin:8px 0 0;font-size:14px;font-weight:600}
label{display:flex;flex-direction:column;gap:6px;font-size:14px}input{border:1px solid var(--border);border-radius:12px;padding:10px 12px;font:inherit;background:var(--card)}
.models{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;gap:6px}
.models label{flex-direction:row;align-items:center;gap:8px;padding:8px 12px;border:1px solid var(--border);border-radius:12px;background:var(--card);cursor:pointer}
.models li.on label{border-color:var(--accent)}.models input{width:auto}
/* the page scrolls by itself (the app shell clips overflow): the tier rows make the list taller than a phone */
.set{max-height:100dvh;box-sizing:border-box;overflow-y:auto}
.tiers{display:flex;flex-wrap:wrap;align-items:center;gap:6px 12px;padding:6px 12px 2px;font-size:12px;line-height:18px;color:var(--text-3)}
.tier{min-width:0;font-family:var(--font-mono);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.tier b{font-family:var(--font-ui);font-weight:500;margin-right:6px;color:var(--text-2)}
.tbtn{margin-left:auto;height:28px;padding:0 10px;border:1px solid var(--border);border-radius:8px;background:var(--card);font-size:12px;color:var(--text)}
.det{margin:0;font-size:14px;color:var(--accent)}.btn{align-self:flex-start;background:var(--text);color:var(--on-black);border:0;border-radius:10px;padding:9px 16px}.btn:disabled{opacity:.4}
.err{margin:0;color:#e5484d;font-size:14px}.okmsg{margin:0;color:var(--ok);font-size:14px}
</style>
