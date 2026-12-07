<script setup>
import { computed, onMounted, ref } from 'vue'
import { t } from '../../lib/i18n.js'
import { openSettings, preferences, savePreferences } from '../../lib/settings.js'
import ModelSettings from '../../views/ModelSettings.vue'
import SettingsFeature from './SettingsFeature.vue'
import ImprovementSettings from './ImprovementSettings.vue'

const props = defineProps({ view: String, invite: String })
const emit = defineEmits(['close'])
const dialog = ref(null)
const active = ref('general')
const search = ref('')
const status = ref('')
const failed = ref(false)
const busy = ref(false)
const name = ref(preferences.name)
const nickname = ref(preferences.nickname)
const groups = [
  ['Settings', [['general', 'General', 'M3 5h12M3 12h12M6 3v4m6 3v4'],
    ['account', 'Account', 'M9 8a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5ZM4 15v-1a5 4 0 0 1 10 0v1'],
    ['shortcuts', 'Shortcuts', 'M2 5h14v8H2z M5 8h1m2 0h1m2 0h1M6 10h6']]],
  ['Features', [['personalization', 'Personalization', 'M3 3h5v5H3z M10 3h5v5h-5z M3 10h5v5H3z M10 10h5v5h-5z'],
    ['skills', 'Skills', 'M4 4h4a2 2 0 1 1 4 0h3v4a2 2 0 1 0 0 4v3H4v-3a2 2 0 1 0 0-4z'],
    ['improvement', 'Self-improvement', 'M3 12l4-5 4 3 4-6M11 4h4v4']]],
  ['', [['help', 'Get help', 'M9 16a7 7 0 1 0 0-14 7 7 0 0 0 0 14ZM7 7a2 2 0 1 1 3 1.7c-.7.4-1 1-1 1.3m0 2.5h.01']]],
]
const filtered = computed(() => groups.map(([group, items]) => [
  group, items.filter(([, title]) => t(title).toLowerCase().includes(search.value.trim().toLowerCase())),
]).filter(([, items]) => items.length))
const section = computed(() => groups.flatMap(([, items]) => items).find(([id]) => id === active.value)?.[1])
const titles = { settings: 'Settings', models: 'Connect model', upgrade: 'Upgrade', recovery: 'Account recovery',
  referrals: 'Get 2,500 credits', skills: 'Plugins & skills', automations: 'Automations',
  computer: 'Enable Computer Use in Manus', redeem: 'Accept invitation' }
const accountLinks = [['models', 'Connect model'], ['upgrade', 'Upgrade'], ['recovery', 'Account recovery'],
  ['referrals', 'Get 2,500 credits'], ['computer', 'Enable Computer Use in Manus']]
const help = [['Documentation', 'https://github.com/Enuehak/manus-clone#readme'], ['GitHub Issues', 'https://github.com/Enuehak/manus-clone/issues']]
const modifier = /Mac|iPhone|iPad|iPod/.test(navigator.platform || navigator.userAgent) ? '⌘' : 'Ctrl'
function select(tab) { active.value = tab; status.value = ''; failed.value = false }
async function save(data) {
  busy.value = true
  status.value = ''
  failed.value = false
  try { await savePreferences(data); status.value = 'Saved' }
  catch { failed.value = true; status.value = 'Something went wrong. Try again.' }
  finally { busy.value = false }
}
onMounted(() => dialog.value.showModal())
</script>

<template>
  <dialog ref="dialog" class="settings-dialog" :class="{ 'settings-dialog--tabs': view === 'settings' }"
    aria-labelledby="settings-dialog-title" @cancel.prevent="emit('close')" @click.self="emit('close')">
    <div v-if="view === 'settings'" class="settings-layout">
      <aside class="settings-nav">
        <div class="settings-profile"><span class="settings-avatar">{{ (preferences.name || 'M').charAt(0).toUpperCase() }}</span>
          <span><strong>{{ preferences.name || t('Your local account') }}</strong><small>Manus</small></span>
        </div>
        <h1 id="settings-dialog-title" class="settings-mobile-title">{{ t('Settings') }}</h1>
        <label class="settings-search"><span aria-hidden="true">⌕</span>
          <input v-model="search" type="search" :placeholder="t('Search')" :aria-label="t('Search')">
        </label>
        <nav :aria-label="t('Settings')">
          <div v-for="[group, items] in filtered" :key="group" class="settings-group">
            <small v-if="group">{{ t(group) }}</small>
            <button v-for="[id, label, path] in items" :key="id" :aria-current="active === id ? 'page' : undefined"
              :data-test="'settings-tab-' + id" @click="select(id)">
              <svg viewBox="0 0 18 18" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.3" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path :d="path"/></svg>
              {{ t(label) }}
            </button>
          </div>
        </nav>
      </aside>
      <div class="settings-content">
        <div class="settings-inner">
          <h2>{{ t(section) }}</h2>
          <template v-if="active === 'general'">
            <h3>{{ t('Appearance') }}</h3>
            <label>{{ t('Language') }}
              <select :value="preferences.language" :disabled="busy" @change="save({ language: $event.target.value })">
                <option value="system">{{ t('System') }}</option><option value="ko">{{ t('Korean') }}</option><option value="en">{{ t('English') }}</option>
              </select>
            </label>
            <div class="settings-field">{{ t('Theme') }}<div class="settings-actions">
              <button v-for="[id, label] in [['light', 'Light'], ['dark', 'Dark'], ['system', 'Auto']]" :key="id"
                class="settings-btn" :aria-pressed="preferences.theme === id" :disabled="busy" @click="save({ theme: id })">{{ t(label) }}</button>
            </div></div>
          </template>
          <template v-else-if="active === 'account'">
            <p>{{ t('Manage your identity information for Manus.') }}</p>
            <form @submit.prevent="save({ name })"><label>{{ t('Full name') }}<input v-model="name" maxlength="80"></label>
              <button class="settings-btn" :disabled="busy">{{ t('Save') }}</button></form>
            <button v-for="[id, label] in accountLinks" :key="id" class="settings-row settings-link" :data-test="'open-' + id" @click="openSettings(id)">
              {{ t(label) }} <span aria-hidden="true">›</span></button>
          </template>
          <template v-else-if="active === 'personalization'">
            <p>{{ t('Manus uses this information to personalize responses.') }}</p>
            <form @submit.prevent="save({ nickname })"><label>{{ t('Nickname') }}<input v-model="nickname" maxlength="80"></label>
              <button class="settings-btn" :disabled="busy">{{ t('Save') }}</button></form>
          </template>
          <SettingsFeature v-else-if="active === 'skills'" view="skills"/>
          <ImprovementSettings v-else-if="active === 'improvement'"/>
          <template v-else-if="active === 'shortcuts'">
            <p>{{ t('Shortcuts are shown for reference on this device.') }}</p>
            <div class="settings-row">{{ t('New task') }} <span><kbd>{{ modifier }}</kbd> <kbd>K</kbd></span></div>
          </template>
          <template v-else>
            <p>{{ t('Find documentation and report issues.') }}</p>
            <a v-for="[title, href] in help" :key="href" :href="href" class="settings-row settings-link" target="_blank" rel="noopener noreferrer">
              {{ t(title) }} <span aria-hidden="true">↗</span></a>
          </template>
          <p v-if="status" :role="failed ? 'alert' : 'status'">{{ t(status) }}</p>
        </div>
      </div>
    </div>
    <div v-else class="settings-pane">
      <header><h1 id="settings-dialog-title">{{ t(titles[view]) }}</h1></header>
      <div class="settings-pane-content">
        <ModelSettings v-if="view === 'models'" embedded/>
        <SettingsFeature v-else :key="view" :view="view" :invite="invite"/>
      </div>
    </div>
    <button class="settings-close" type="button" :aria-label="t('Close')" data-test="settings-close" autofocus @click="emit('close')">
      <svg viewBox="0 0 24 24" width="18" height="18" stroke="currentColor" stroke-width="1.6" aria-hidden="true"><path d="m6 6 12 12M18 6 6 18"/></svg>
    </button>
  </dialog>
</template>

<style src="./settings.css"></style>
