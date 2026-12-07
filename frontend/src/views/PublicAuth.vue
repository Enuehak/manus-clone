<script setup>
import { onMounted, ref } from 'vue'
import { t } from '../lib/i18n.js'
import logo from '../assets/manus-logo.svg'

const props = defineProps({ account: Object })
const emit = defineEmits(['close','enter'])
const dialog = ref(null)
const token = ref('')
const waiting = ref(false)
const error = ref(false)
const previews = [['TIDELINE','Studio photo journal'], ['Seven days','on the northern coast'],
  ['The Sunday table','A journal for home cooks'], ['The night sky','A field guide to the stars'],
  ['Overview','MONTHLY ANALYTICS'], ['An everyday cookbook','Simple recipes for four']]
const methods = ['Google', 'Microsoft', 'Apple', 'passkey']

onMounted(() => dialog.value.showModal())
function close() {
  dialog.value.close()
  emit('close')
}
async function enter() {
  waiting.value = true
  error.value = false
  try {
    const headers = props.account.requires_token ? { Authorization: 'Bearer ' + token.value } : {}
    const response = await fetch('/api/session', { method: 'POST', headers })
    if (!response.ok || !(await response.json()).configured) throw new Error()
    emit('enter')
  } catch {
    error.value = true
  } finally {
    token.value = ''
    waiting.value = false
  }
}
</script>

<template>
  <dialog ref="dialog" class="public-auth" aria-labelledby="public-auth-title" @cancel.prevent="close"
    @click.self="close">
    <div class="public-auth__surface">
      <aside class="public-auth__showcase" aria-hidden="true">
        <div class="public-auth__samples">
          <div v-for="[title,description] in previews" :key="title">
            <i></i><span>{{ title }}</span><small>{{ description }}</small>
          </div>
        </div>
        <p>{{ t('Log in to deploy full-stack websites.') }}</p>
        <div class="public-auth__progress"><i v-for="n in 4" :key="n"/></div>
      </aside>
      <section class="public-auth__content">
        <button class="public-close" :aria-label="t('Dismiss')" @click="close">×</button>
        <img :src="logo" alt="" width="40" height="40">
        <h2 id="public-auth-title">{{ t('Welcome to Manus') }}</h2>
        <p class="public-auth__subtitle">{{ t('Log in or sign up') }}</p>
        <div class="public-auth__providers">
          <button v-for="provider in methods" :key="provider" disabled type="button">
            <svg width="16" height="16" viewBox="0 0 18 18" aria-hidden="true">
              <template v-if="provider === 'Google'">
                <path d="M14.7 4.7A6 6 0 0 0 3.6 6" fill="none" stroke="#ea4335" stroke-width="2.5"/>
                <path d="M3.6 6a6 6 0 0 0 0 6" fill="none" stroke="#fbbc05" stroke-width="2.5"/>
                <path d="M3.6 12a6 6 0 0 0 10.3 1.6" fill="none" stroke="#34a853" stroke-width="2.5"/>
                <path d="M9 9h6a6 6 0 0 1-1.1 4.6" fill="none" stroke="#4285f4" stroke-width="2.5"/>
              </template>
              <template v-else-if="provider === 'Microsoft'">
                <path fill="#f35325" d="M1 1h7.5v7.5H1z"/><path fill="#81bc06" d="M9.5 1H17v7.5H9.5z"/>
                <path fill="#05a6f0" d="M1 9.5h7.5V17H1z"/><path fill="#ffba08" d="M9.5 9.5H17V17H9.5z"/>
              </template>
              <path v-else-if="provider === 'Apple'" fill="currentColor" d="M10 4c0-2 1.3-3.2 3.2-3.5-.1 2-1.2 3.4-3.2 3.5zm5.5 2.2c-2-2.5-4.4-1.2-5.7-.9-1.3-.3-3.5-1.5-5.2.2-2.9 2.4-.9 8.9 1.1 10.7 1.3 1.2 2.5-.1 4-.1 1.7 0 2.4 1.3 3.9 0 1-.9 1.7-2.4 2.1-3.7-3.4-1.5-2.8-4.7-.2-6.2z"/>
              <path v-else d="M7.5 8a4 4 0 1 1 3 3L5 16H2v-3l5.5-5zm5-2.5h.1" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"/>
            </svg>{{ t('Continue with ' + provider) }}
          </button>
        </div>
        <p class="public-auth__divider">{{ t('or') }}</p>
        <form @submit.prevent="enter">
          <input v-if="account.requires_token" v-model="token" type="password" autocomplete="off"
            :aria-label="t('Clone access token')" :placeholder="t('Clone access token')" required>
          <div v-else class="public-auth__local">{{ t('Local single-user mode') }}</div>
          <button class="public-auth__continue" :disabled="waiting || (account.requires_token && !token)">{{ t('Continue') }}</button>
          <p v-if="error" role="alert" class="public-auth__error">{{ t('Could not open the clone. Check your connection or access token.') }}</p>
        </form>
        <p class="public-auth__legal">{{ t('This is the personal clone. Do not enter your Manus account credentials.') }}</p>
      </section>
    </div>
  </dialog>
</template>
