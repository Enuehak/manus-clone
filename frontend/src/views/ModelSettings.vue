<script setup>
// Model settings: paste an API key -> POST /api/models (backend detects provider, verifies, stores encrypted).
// The raw key is never stored in the browser. Selected model id is kept in localStorage('model_id') and sent with each chat.
import { ref, computed, onMounted } from 'vue'
import { detectProvider } from '../lib/provider.js'
import { openPickerFor, syncActive, deleteKey, picker, providerName, TIER_IDS } from '../stores/tiers.js'
import ProviderIcon from '../components/models/ProviderIcon.vue'
import { t } from '../lib/i18n.js'
import { watch } from 'vue'
import ManusApiKeys from '../components/ManusApiKeys.vue'
defineProps({ embedded: Boolean })
const key=ref(''),model=ref(''),base=ref(''),busy=ref(false),err=ref(''),ok=ref('')
const models=ref([]),selected=ref(localStorage.getItem('model_id')||'builtin')
const provider=computed(()=>detectProvider(key.value))
// Keys of one provider form a pool: one row (model placement is shared), its keys listed underneath.
const pools=computed(()=>{const out=[],by={}
  for(const m of models.value){
    if(m.id==='builtin'){out.push({...m,keys:[]});continue}
    const k=m.group||m.provider;let g=by[k];if(!g){g=by[k]={...m,keys:[]};out.push(g)}
    g.keys.push(m);if(m.id===selected.value)g.id=m.id
  }
  return out})
const STATUS={ok:'Healthy',cooldown:'Cooling down',disabled:'Disabled'}
const ERR={RateLimitError:'Rate limited',AuthenticationError:'Key rejected',PermissionDeniedError:'Key rejected'}
async function remove(k){
  if(!confirm(t('Delete the key ending {last4}?').replace('{last4}',k.key_last4)))return
  err.value=''
  try{await deleteKey(k.id);selected.value=localStorage.getItem('model_id')||'builtin';await load()}catch(e){err.value=e.message}
}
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
      <li v-for="m in pools" :key="m.id" :class="{on:selected===m.id}" data-test="model-row">
        <label><input type="radio" name="model" :checked="selected===m.id" @change="pick(m.id)"/>
          <ProviderIcon :provider="m.provider" :size="18"/>
          <span>{{m.label||m.provider}} · {{m.default_model}}</span><code v-if="m.keys.length===1">…{{m.key_last4}}</code>
          <code v-else-if="m.keys.length" data-test="pool-count">{{m.keys.length}} / {{m.pool?.max||10}}</code></label>
        <div v-if="m.id!=='builtin'" class="tiers" data-test="model-tiers">
          <span v-for="id in TIER_IDS" :key="id" class="tier" :data-tier="id"><b>{{t(LABEL[id])}}</b>{{(m.tiers&&m.tiers[id])||m.default_model}}</span>
          <button type="button" class="tbtn" data-test="edit-tiers" @click="openPickerFor(m.id)">{{t('Models by thinking level')}}</button>
        </div>
        <ul v-if="m.keys.length" class="keys" data-test="pool-keys" :aria-label="t('Keys in this pool')">
          <li v-for="k in m.keys" :key="k.id" class="key" data-test="pool-key" :data-status="k.status">
            <code>····{{k.key_last4}}</code>
            <span class="st" :class="k.status" data-test="key-status">{{t(STATUS[k.status]||'Healthy')}}<template v-if="k.status==='cooldown'&&k.cooldown_seconds"> · {{k.cooldown_seconds}}s</template></span>
            <span v-if="k.last_error" class="le" data-test="key-last-error" :title="k.last_error">{{t(ERR[k.last_error]||k.last_error)}}</span>
            <span class="us" data-test="key-uses">{{t('{n} calls').replace('{n}',k.uses||0)}}</span>
            <button type="button" class="del" :aria-label="t('Delete key')" data-test="key-delete" @click="remove(k)">
              <svg width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.3" stroke-linecap="round" stroke-linejoin="round"><path d="M3 4.500h10M6.500 4.500V3h3v1.500M4.500 4.500l.6 8.500h5.800l.6-8.500"/></svg>
            </button>
          </li>
        </ul>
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
.keys{list-style:none;margin:4px 0 0;padding:0 12px;display:flex;flex-direction:column}
.key{display:flex;align-items:center;gap:8px;min-height:32px;font-size:12px;line-height:18px;color:var(--text-3);border-top:1px solid var(--border)}
.key code{font-family:var(--font-mono);color:var(--text-2);flex:none}
.key .st{flex:none;padding:0 7px;border-radius:9px;background:var(--a06);white-space:nowrap}
.key .st.ok{color:var(--ok)}.key .st.cooldown{color:#c98a00}.key .st.disabled{color:var(--err)}
.key .le{min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.key .us{margin-left:auto;flex:none;font-variant-numeric:tabular-nums;white-space:nowrap}
.key .del{flex:none;width:28px;height:28px;border:0;border-radius:8px;background:none;color:var(--text-3);display:inline-flex;align-items:center;justify-content:center}
.key .del:hover{background:var(--a06);color:var(--err)}
.models label .pi{color:var(--text)}
.det{margin:0;font-size:14px;color:var(--accent)}.btn{align-self:flex-start;background:var(--text);color:var(--on-black);border:0;border-radius:10px;padding:9px 16px}.btn:disabled{opacity:.4}
.err{margin:0;color:#e5484d;font-size:14px}.okmsg{margin:0;color:var(--ok);font-size:14px}
</style>
