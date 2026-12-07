<script setup>
import { ref } from 'vue'
import { t } from '../lib/i18n.js'

const annual = ref(false)
const notice = ref(false)
const plans = [
  { name:'Free', price:0, desc:'Try Manus on simple tasks', credits:'300 credits / day', intro:'Start with:',
    features:[['▤','Research, websites and slides'], ['ϟ','Manus 2.0 Lite'], ['☷','3 concurrent tasks · 2 automations']] },
  { name:'Pro', price:20, year:17, desc:'For everyday productivity', credits:'4,000 credits / month', intro:'Everything in Free, plus:',
    features:[['ϟ','Access to Manus 2.0 and 2.0 Max'], ['◎','Custom domain for websites'], ['◉','Wide Research: hundreds of sources at once'], ['▣','Advanced image and video generation'], ['⚿','Manus Flex: bring your own key'], ['☷','20 concurrent tasks · 20 automations']] },
  { name:'Max', price:200, year:167, desc:'Run your work and business', credits:'40,000 credits / month', intro:'Everything in Pro, plus:',
    features:[['▣','Usage-based billing after credits run out'], ['♧','Early access to beta features'], ['☊','Priority support']] },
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
        <button class="public-plan__action" @click="notice = true">{{ t('Get started') }}</button>
        <details v-if="plan.price" class="public-plan__credits">
          <summary>{{ t(plan.credits) }} <span aria-hidden="true">ⓘ</span>
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg>
          </summary>
          <p>{{ t(plan.credits) }}</p>
        </details>
        <div v-else class="public-plan__credits">{{ t(plan.credits) }} <span aria-hidden="true">ⓘ</span></div>
        <p class="public-plan__intro">{{ t(plan.intro) }}</p>
        <ul><li v-for="[icon,feature] in plan.features" :key="feature"><span aria-hidden="true">{{ icon }}</span>{{ t(feature) }}<span v-if="feature.startsWith('Manus Flex:') || feature.startsWith('Usage-based')" class="public-plan__info" aria-hidden="true">ⓘ</span></li></ul>
      </article>
    </div>
    <section class="public-pricing__further">
      <h2>{{ t('What people do with Manus Max') }}</h2>
      <div class="public-pricing__examples"><span v-for="label in ['Websites','Video','Research','Slides']" :key="label">{{ t(label) }}</span></div>
      <h2>{{ t('Give Manus as a gift') }}</h2>
      <p>{{ t('Give a friend months of Pro and credits.') }}</p>
      <button class="public-button" @click="notice = true">{{ t('Send a gift card') }}</button>
      <h2>{{ t('Manus plans for teams and businesses') }}</h2>
      <p>{{ t('Find plans for teams of every size, from startups to enterprises.') }}</p>
      <button class="public-button" @click="notice = true">{{ t('Get a team license') }}</button>
      <h2>{{ t('Security and compliance') }}</h2>
      <p>{{ t('Enterprise-grade security and industry-standard certifications.') }}</p>
    </section>
    <div v-if="notice" class="public-overlay" @click.self="notice = false" @keydown.esc="notice = false">
      <div class="public-notice" role="alertdialog" aria-modal="true" aria-labelledby="public-payment-notice">
        <p id="public-payment-notice">{{ t('There are no payments in the personal version') }}</p>
        <button class="public-button public-button--dark" @click="notice = false">{{ t('Dismiss') }}</button>
      </div>
    </div>
  </main>
</template>
