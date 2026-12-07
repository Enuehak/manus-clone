<script setup>
import { computed, ref, watch } from 'vue'
import { route } from './router.js'
import { store, openTask } from './stores/session.js'
import Sidebar from './components/Sidebar.vue'
import HomeView from './views/HomeView.vue'
import MobileHome from './views/MobileHome.vue'
import { isPhone } from './lib/viewport.js'
import TaskView from './views/TaskView.vue'
import ShareView from './views/ShareView.vue'
import ModelSettings from './views/ModelSettings.vue'
import PublicView from './views/PublicView.vue'
const demo = new URLSearchParams(location.search).get('demo') === '1'
const account = ref({ configured: false, requires_token: false })
const ready = ref(demo)
const publicPage = computed(() => route.value.name === 'pricing' ||
  (!demo && !account.value.configured && route.value.name !== 'share'))

if (!demo) fetch('/api/session').then(r => r.ok ? r.json() : null)
  .then(data => { if (data) account.value = data }).catch(() => {}).finally(() => { ready.value = true })

watch([route, publicPage], ([r, isPublic]) => {
  if (!isPublic && r.name === 'task' && store.current?.id !== r.id) openTask(r.id)
}, { immediate: true })
</script>
<template>
  <PublicView v-if="publicPage && (ready || route.name === 'pricing')" :pricing="route.name === 'pricing'" :account="account"
    @enter="account = { ...account, configured: true }"/>
  <div v-else-if="!publicPage" class="shell">
    <!-- The task screen is full-bleed: the live reference for it (the public share page) has no rail,
         and its chat/computer split is measured at 0–720 / 720–1440 of the whole viewport.
         A share link (?/#/share/<token>) is the same read-only screen with no account rail either. -->
    <Sidebar v-if="route.name !== 'task' && route.name !== 'share' && !(isPhone && route.name === 'home')"/>
    <main class="main">
      <MobileHome v-if="route.name==='home' && isPhone"/>
      <HomeView v-else-if="route.name==='home'"/>
      <TaskView v-else-if="route.name==='task'"/>
      <ShareView v-else-if="route.name==='share'" :token="route.token" :key="route.token"/>
      <ModelSettings v-else/>
    </main>
  </div>
</template>
<style>
.shell{display:flex;height:100vh;height:100dvh;overflow:hidden}.main{flex:1;min-width:0;overflow:hidden}
</style>
