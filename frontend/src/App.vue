<script setup>
import { onMounted, onUnmounted, watch } from 'vue'
import { route } from './router.js'
import { store, openTask } from './stores/session.js'
import Sidebar from './components/Sidebar.vue'
import HomeView from './views/HomeView.vue'
import MobileHome from './views/MobileHome.vue'
import { isPhone } from './lib/viewport.js'
import TaskView from './views/TaskView.vue'
import ShareView from './views/ShareView.vue'
import ModelSettings from './views/ModelSettings.vue'
import ModelTierDialog from './components/models/ModelTierDialog.vue'
import { syncActive } from './stores/tiers.js'
syncActive()
import LibraryView from './views/LibraryView.vue'
import ProjectView from './views/ProjectView.vue'
import WorkspaceDialog from './components/WorkspaceDialog.vue'
import { modal, showSearch } from './stores/workspace.js'
watch(()=>route.value,r=>{if(r.name==='task'&&store.current?.id!==r.id)openTask(r.id)},{immediate:true})
watch(route, () => { modal.value = null })
function shortcuts(event) {
  if (route.value.name === 'share' || event.isComposing || event.altKey) return
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k') {
    if (modal.value || document.querySelector('dialog[open]')) return
    event.preventDefault(); showSearch()
  }
}
onMounted(() => window.addEventListener('keydown', shortcuts))
onUnmounted(() => window.removeEventListener('keydown', shortcuts))
</script>
<template>
  <div class="shell">
    <!-- The task screen is full-bleed: the live reference for it (the public share page) has no rail,
         and its chat/computer split is measured at 0–720 / 720–1440 of the whole viewport.
         A share link (?/#/share/<token>) is the same read-only screen with no account rail either. -->
    <Sidebar v-if="route.name !== 'task' && route.name !== 'share' && !isPhone"/>
    <main class="main">
      <MobileHome v-if="isPhone && ['project', 'library', 'settings'].includes(route.name)" compact/>
      <MobileHome v-if="route.name==='home' && isPhone"/>
      <HomeView v-else-if="route.name==='home'"/>
      <TaskView v-else-if="route.name==='task'"/>
      <ShareView v-else-if="route.name==='share'" :token="route.token" :key="route.token"/>
      <ProjectView v-else-if="route.name==='project'" :id="route.id"/>
      <LibraryView v-else-if="route.name==='library'"/>
      <ModelSettings v-else/>
    </main>
    <ModelTierDialog/>
    <WorkspaceDialog/>
  </div>
</template>
<style>
.shell{display:flex;height:100vh;height:100dvh;overflow:hidden}.main{position:relative;flex:1;min-width:0;overflow:hidden}
</style>
