<script setup>
import { ref } from 'vue'
import { t } from '../lib/i18n.js'

const annual = ref(false)
const notice = ref(null)
function openNotice(event) {
  event.currentTarget.focus()
  notice.value.showModal()
}
const icons = {
  research: 'M8 19H4a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1h13a1 1 0 0 1 1 1v6m0 8 3 3m-2-5a4 4 0 1 1-8 0 4 4 0 0 1 8 0Z',
  bolt: 'm13 2-9 11a1 1 0 0 0 .8 1.6H11l-1 7.4a.5.5 0 0 0 .9.4l9-11a1 1 0 0 0-.8-1.6H13l1-7.4a.5.5 0 0 0-1-.4Z',
  tasks: 'm2 6 2 2 4-4m-6 8 2 2 4-4m-6 8 2 2 4-4m4-10h9m-9 6h9m-9 6h9',
  globe: 'M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0ZM2 12h20m-10 10c-5-5.4-5-14.6 0-20 5 5.4 5 14.6 0 20Z',
  wide: 'M8 3a10 10 0 0 0-4 14m12 4a10 10 0 0 0 4-14m-4 5a4 4 0 1 1-8 0 4 4 0 0 1 8 0Z',
  video: 'M3 4h18v16H3zM10 8l6 4-6 4z',
  key: 'M8 11a6 6 0 1 1 5 5l-5 5H3v-4l5-6Zm7-2h.1',
  wallet: 'M20 7V5H5a2 2 0 0 0 0 4h16v12H5a2 2 0 0 1-2-2V7m18 5h-5a2 2 0 0 0 0 4h5',
  flask: 'M9 3h6m-5 0v6l-6 9a2 2 0 0 0 2 3h12a2 2 0 0 0 2-3l-6-9V3M8 16h8',
  support: 'M3 14v-2a9 9 0 0 1 18 0v5a4 4 0 0 1-4 4h-4m-10-8h4v6H5a2 2 0 0 1-2-2v-4Zm18 0h-4v6h2a2 2 0 0 0 2-2v-4Z',
}
const plans = [
  { name:'Free', price:0, desc:'Try Manus on simple tasks', credits:'300 credits / day', intro:'Start with:',
    features:[['research','Research, websites and slides'], ['bolt','Manus 2.0 Lite'], ['tasks','3 concurrent tasks · 2 automations']] },
  { name:'Pro', price:20, year:17, desc:'For everyday productivity', credits:'4,000 credits / month', intro:'Everything in Free, plus:',
    features:[['bolt','Access to Manus 2.0 and 2.0 Max'], ['globe','Custom domain for websites'], ['wide','Wide Research: hundreds of sources at once'], ['video','Advanced image and video generation'], ['key','Manus Flex: bring your own key'], ['tasks','20 concurrent tasks · 20 automations']] },
  { name:'Max', price:200, year:167, desc:'Run your work and business', credits:'40,000 credits / month', intro:'Everything in Pro, plus:',
    features:[['wallet','Usage-based billing after credits run out'], ['flask','Early access to beta features'], ['support','Priority support']] },
]
</script>

<template>
  <main class="public-pricing" data-test="public-pricing">
    <h1>{{ t('Manus pricing plans') }}</h1>
    <div class="public-billing" :aria-label="t('Pricing')">
      <button :aria-pressed="!annual" @click="annual = false">{{ t('Monthly') }}</button>
      <button :aria-pressed="annual" @click="annual = true">{{ t('Annual · Save 17%') }}</button>
    </div>
    <div class="public-plans">
      <article v-for="plan in plans" :key="plan.name" class="public-plan" :class="'public-plan--' + plan.name.toLowerCase()">
        <h2>{{ t(plan.name) }} <small v-if="plan.name === 'Max'">{{ t('Most powerful') }}</small></h2>
        <p class="public-plan__price"><strong>${{ annual && plan.year ? plan.year : plan.price }}</strong> {{ t('/ month') }}</p>
        <p class="public-plan__desc">{{ t(plan.desc) }}</p>
        <button class="public-plan__action" @click="openNotice">{{ t('Get started') }}</button>
        <details v-if="plan.price" class="public-plan__credits">
          <summary>{{ t(plan.credits) }} <span aria-hidden="true">ⓘ</span>
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg>
          </summary>
          <p>{{ t(plan.credits) }}</p>
        </details>
        <div v-else class="public-plan__credits">{{ t(plan.credits) }} <span aria-hidden="true">ⓘ</span></div>
        <p class="public-plan__intro">{{ t(plan.intro) }}</p>
        <ul><li v-for="[icon,feature] in plan.features" :key="feature">
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path :d="icons[icon]"/></svg>
          {{ t(feature) }}<span v-if="feature.startsWith('Manus Flex:') || feature.startsWith('Usage-based')" class="public-plan__info" aria-hidden="true">ⓘ</span>
        </li></ul>
      </article>
    </div>
    <section class="public-pricing__further">
      <h2>{{ t('What people do with Manus Max') }}</h2>
      <div class="public-pricing__examples"><span v-for="label in ['Websites','Video','Research','Slides']" :key="label">{{ t(label) }}</span></div>
      <h2>{{ t('Give Manus as a gift') }}</h2>
      <p>{{ t('Give a friend months of Pro and credits.') }}</p>
      <button class="public-button" @click="openNotice">{{ t('Send a gift card') }}</button>
      <h2>{{ t('Manus plans for teams and businesses') }}</h2>
      <p>{{ t('Find plans for teams of every size, from startups to enterprises.') }}</p>
      <button class="public-button" @click="openNotice">{{ t('Get a team license') }}</button>
      <h2>{{ t('Security and compliance') }}</h2>
      <p>{{ t('Enterprise-grade security and industry-standard certifications.') }}</p>
    </section>
    <dialog ref="notice" class="public-overlay" role="alertdialog" aria-labelledby="public-payment-notice"
      @click.self="notice.close()" @keydown.tab.prevent>
      <div class="public-notice">
        <p id="public-payment-notice">{{ t('There are no payments in the personal version') }}</p>
        <button class="public-button public-button--dark" autofocus @click="notice.close()">{{ t('Dismiss') }}</button>
      </div>
    </dialog>
  </main>
</template>
