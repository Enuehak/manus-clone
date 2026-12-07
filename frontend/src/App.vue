<script setup>
import { computed, onBeforeUnmount, watch } from 'vue'
import { go, replaceRoute, route } from './router.js'
import { store, openTask } from './stores/session.js'
import Sidebar from './components/Sidebar.vue'
import HomeView from './views/HomeView.vue'
import MobileHome from './views/MobileHome.vue'
import { isPhone } from './lib/viewport.js'
import TaskView from './views/TaskView.vue'
import ShareView from './views/ShareView.vue'
import ModelSettings from './views/ModelSettings.vue'
import SettingsDialog from './components/settings/SettingsDialog.vue'
import { loadPreferences, settingsView } from './lib/settings.js'
watch(()=>route.value,r=>{if(r.name==='task'&&store.current?.id!==r.id)openTask(r.id)},{immediate:true})
const activeSettings = computed(() => route.value.invite ? 'redeem' : settingsView.value)
loadPreferences().catch(() => {})
function closeSettings() {
  settingsView.value = ''
  if (route.value.invite) replaceRoute('/')
}
function newTaskShortcut(event) {
  if (!(event.metaKey || event.ctrlKey) || event.key.toLowerCase() !== 'k' || event.shiftKey || event.altKey || route.value.name === 'share') return
  event.preventDefault()
  closeSettings()
  go('/')
  requestAnimationFrame(() => document.querySelector('.main textarea')?.focus())
}
document.addEventListener('keydown', newTaskShortcut)
onBeforeUnmount(() => document.removeEventListener('keydown', newTaskShortcut))
</script>
<template>
  <div class="shell">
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
    <SettingsDialog v-if="activeSettings" :view="activeSettings" :invite="route.invite" @close="closeSettings"/>
  </div>
</template>
<style>
.shell{display:flex;height:100vh;height:100dvh;overflow:hidden}.main{flex:1;min-width:0;overflow:hidden}
</style>
