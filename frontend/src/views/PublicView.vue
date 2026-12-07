<script setup>
import { ref } from 'vue'
import { isKo, t } from '../lib/i18n.js'
import { homeDraft } from '../lib/draft.js'
import logo from '../assets/brand-mark.svg'
import word from '../assets/brand-word.svg'
import PublicAuth from './PublicAuth.vue'
import PublicPricing from './PublicPricing.vue'
import './public.css'

const props = defineProps({ pricing: Boolean, account: Object })
const emit = defineEmits(['enter'])
const auth = ref(false)
const nav = ref(false)
const more = ref(false)
const trailer = ref(null)
const trailerClose = ref(null)
const trailerLink = ref(null)
const draft = ref('')
const navLinks = [
  ['Features', '/features'], ['Solutions', '/usecase'], ['Resources', '/blog'],
  ['Events', '/events'], ['Business', '/team'], ['Pricing', '/pricing'],
]
const prompts = [
  ['M4 8l2-3h12l2 3m-13-5h10m-12 7.5h14a2 2 0 0 1 2 2V21H3v-8.5a2 2 0 0 1 2-2Z', 'Create slides'],
  ['M3 4h18v16H3zM3 8h18m-11 4-2 2 2 2m4-4 2 2-2 2', 'Build a website'],
  ['M8 7h8c3 0 5 4 5 7 0 3-2 4-4 2l-2-2H9l-2 2c-2 2-4 1-4-2 0-3 2-7 5-7zm-2 4h4m-2-2v4m7-2h.1m3 0h.1', 'Create a game', true],
  ['M3 5h18v14H3zm7 4 5 3-5 3z', 'Video', true], ['M12 3l9 9-9 9-9-9z', 'Design'],
]
const destination = path => path === '/pricing' ? path : 'https://manus.im' + path
const openAuth = () => { nav.value = false; auth.value = true }
function openTrailer(event) {
  event.currentTarget.focus()
  trailer.value.showModal()
}
const submit = () => { if (draft.value.trim()) openAuth() }
const enter = () => {
  if (draft.value.trim()) homeDraft.value = draft.value
  auth.value = false
  if (location.pathname !== '/') location.assign('/')
  else emit('enter')
}
function startFromPricing() {
  if (props.account.configured) location.assign('/')
  else openAuth()
}
</script>

<template>
  <div class="public-site" :lang="isKo ? 'ko' : 'en'" :class="{ 'public-site--pricing': pricing }">
    <header class="public-header">
      <div class="public-header__row">
        <a class="public-brand" href="/" aria-label="OpenBot">
          <img :src="logo" alt=""><img :src="word" alt="">
        </a>
        <nav class="public-nav" :class="{ 'public-nav--open': nav }" :aria-label="t('Menu')">
          <a v-for="[label,path] in navLinks" :key="label" :href="destination(path)">{{ t(label) }}</a>
        </nav>
        <div class="public-header__actions">
          <template v-if="pricing">
            <span class="public-locale">
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true"><circle cx="12" cy="12" r="9"/><ellipse cx="12" cy="12" rx="4" ry="9"/><path d="M3 12h18"/></svg>
              {{ isKo ? '한국어' : 'English' }}
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg>
            </span>
            <button class="public-button public-button--dark public-header__start" @click="startFromPricing">{{ t('Get started') }}</button>
          </template>
          <template v-else>
            <button class="public-button public-button--dark" @click="openAuth">{{ t('Log in') }}</button>
            <button class="public-button" @click="openAuth">{{ t('Sign up') }}</button>
          </template>
          <button class="public-nav-toggle" :aria-label="t('Menu')" :aria-expanded="nav" @click="nav = !nav">
            <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><path d="M4 5h16M4 12h16M4 19h16"/></svg>
          </button>
        </div>
      </div>
      <a class="public-announcement" href="https://manus.im/blog/introducing-manus-2-0">{{ t('Introducing Manus 2.0') }}
        <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 8h9.5m-4.25-4.25L12.5 8l-4.25 4.25"/></svg>
      </a>
    </header>

    <PublicPricing v-if="pricing"/>
    <main v-else class="public-landing" data-test="public-landing">
      <button class="public-trailer" type="button" :aria-label="t('Introducing Manus 2.0')" @click="openTrailer">
        <span>Introducing<br><strong>Manus 2.0</strong></span>
        <i aria-hidden="true"><svg width="24" height="24" viewBox="0 0 24 24" fill="currentColor"><path d="M8 4.8v14.4a.8.8 0 0 0 1.2.7l12-7.2a.8.8 0 0 0 0-1.4l-12-7.2a.8.8 0 0 0-1.2.7Z"/></svg></i>
      </button>
      <h1>{{ t('What can I do for you?') }}</h1>
      <form class="public-compose" @submit.prevent="submit">
        <textarea v-model="draft" :aria-label="t('Assign a task or ask anything')" :placeholder="t('Assign a task or ask anything')"
          @keydown.enter.exact.prevent="!$event.isComposing && submit()"/>
        <div>
          <button type="button" class="public-compose__attach" :aria-label="t('Add attachment')" @click="openAuth">
            <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" aria-hidden="true"><path d="M8 3v10M3 8h10"/></svg>
          </button>
          <button type="submit" class="public-compose__send" :aria-label="t('Send')" :disabled="!draft.trim()">
            <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 18V6m-5 5 5-5 5 5"/></svg>
          </button>
        </div>
      </form>
      <div class="public-prompts" :class="{ 'public-prompts--expanded': more }">
        <button v-for="[icon,label,badge] in prompts" :key="label" @click="draft = t(label); openAuth()">
          <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path :d="icon"/></svg>
          {{ t(label) }}<small v-if="badge">{{ t('New') }}</small>
        </button>
        <button :aria-expanded="more" @click="more = !more">{{ t('More') }}</button>
      </div>
    </main>
    <footer class="public-footer">
      <p>Less structure,<br>more intelligence.</p>
      <nav aria-label="OpenBot"><a v-for="[label,path] in navLinks" :key="label" :href="destination(path)">{{ t(label) }}</a></nav>
      <small>© 2026 Manus AI</small>
    </footer>
    <PublicAuth v-if="auth" :account="account" @close="auth = false" @enter="enter"/>
    <dialog v-if="!pricing" ref="trailer" class="public-overlay" :aria-label="t('Introducing Manus 2.0')" @click.self="trailer.close()">
      <div class="public-video">
        <button ref="trailerClose" class="public-close" :aria-label="t('Dismiss')" autofocus
          @click="trailer.close()" @keydown.tab.shift.prevent="trailerLink.focus()">×</button>
        <div class="public-trailer" aria-hidden="true"><span>Introducing<br><strong>Manus 2.0</strong></span></div>
        <a ref="trailerLink" href="https://manus.im/blog/introducing-manus-2-0"
          @keydown.tab.exact.prevent="trailerClose.focus()">{{ t('Introducing Manus 2.0') }} →</a>
      </div>
    </dialog>
  </div>
</template>
