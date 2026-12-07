<script setup>
// Phone home, measured from logged-in manus.im captures on a 393x852 @3x phone (page area 393x695, dark scheme):
// top bar buttons 32px at y=8; h1 28px centred on y=215; composer 360 wide at y=265 — input card 119px
// (radius 22, #242424) on a 164px tray (#303030) whose bottom 45px holds Cloud / Choose project;
// three 40px outline pills at y=457; a 98px swipeable tip card at y=537 with 5 dots at y=651.
// Drawer 300px (#1f1f1f); model menu x=48..390 from y=43. Name, logo and model names follow the reference; the tip artwork is our own.
import { ref, computed, watch, nextTick, onMounted, onBeforeUnmount } from 'vue'
import { store, startTask } from '../stores/session.js'
import { prefs, THINKING } from '../stores/prefs.js'
import { tierModel, shortModel } from '../stores/tiers.js'
import { route, go } from '../router.js'
import { t } from '../lib/i18n.js'
import { homeDraft } from '../lib/draft.js'
import logoSvg from '../assets/manus-logo.svg?raw'
import wordSvg from '../assets/manus-word.svg?raw'
const text = homeDraft
const box = ref(null)
const submit = () => { const v = text.value.trim(); if (!v) return; text.value = ''; go('/task/' + startTask(v)) }
const onKey = e => { if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); submit() } }
const fill = p => { text.value = t(p); more.value = false; box.value?.focus() }
const drawer = ref(false)
const menu = ref(false)
const more = ref(false)
// The three agent depths the backend accepts, deepest first like the reference menu.
const depths = computed(() => [...THINKING].reverse())
// The reference's model names, mapped onto the depths the backend accepts.
const MODEL = { deep: { name: 'Manus 2.0 Max', pro: true }, balanced: { name: 'Manus 2.0', pro: true }, fast: { name: 'Manus 2.0 Lite' } }
const modelOf = id => MODEL[id] || { name: 'Manus 2.0' }
const depthLabel = computed(() => modelOf((THINKING.find(x => x.id === prefs.thinking) || THINKING[0]).id).name)
const recover = ref(localStorage.getItem('mh.recover') !== '0')
const dropRecover = () => { recover.value = false; localStorage.setItem('mh.recover', '0') }
const tierName = id => shortModel(tierModel(id))   // the model placed on this depth for the user's own key, if any
const pickDepth = id => { prefs.thinking = id; menu.value = false }
const settings = () => { menu.value = false; drawer.value = false; go('/settings/models') }
const openTask = id => { drawer.value = false; go('/task/' + id) }
const samples = ['Build a website for ', 'Create a slide deck about ', 'Research and summarise ', 'Make a short video about ']
let si = 0
const suggest = () => fill(samples[si++ % samples.length])
const quick = [
  { k: 'slides', label: 'Create slides', prompt: 'Create a slide deck about ' },
  { k: 'web', label: 'Build a website', prompt: 'Build a website for ' },
]
const extra = [
  { label: 'Research a topic', prompt: 'Research and summarise ' },
  { label: 'Make a video', prompt: 'Make a short video about ' },
]
const tips = [
  { text: 'Run on your own model key', art: 'key', act: settings },
  { text: 'Enable Computer Use in Manus', img: '/tips/computer-use.webp', act: settings },
  { text: 'Share a task as a replay link', art: 'link', act: () => { drawer.value = true } },
  { text: 'Make slides from a prompt', art: 'deck', act: () => fill('Create a slide deck about ') },
  { text: 'Pick how deeply the agent thinks', art: 'depth', act: () => { menu.value = true } },
]
const tip = ref(1)
const rail = ref(null)
const onScroll = () => { const el = rail.value; if (el) tip.value = Math.round(el.scrollLeft / el.clientWidth) }
const drawerEl = ref(null)
let drawerBack = null
watch(drawer, v => {
  if (v) { drawerBack = document.activeElement; nextTick(() => drawerEl.value?.querySelector('[data-test=drawer-close]')?.focus()) }
  else {
    // An action that already moved focus (e.g. a shortcut focusing the composer) keeps it.
    const a = document.activeElement
    if (!a || a === document.body || drawerEl.value?.contains(a)) drawerBack?.focus?.()
    drawerBack = null
  }
})
const trap = e => {
  if (e.key !== 'Tab' || !drawer.value || !drawerEl.value) return
  const f = [...drawerEl.value.querySelectorAll('a[href],button:not([disabled]),input,[tabindex]:not([tabindex="-1"])')]
  if (!f.length) return
  const first = f[0], last = f[f.length - 1], a = document.activeElement
  if (!drawerEl.value.contains(a)) { e.preventDefault(); first.focus() }
  else if (e.shiftKey && a === first) { e.preventDefault(); last.focus() }
  else if (!e.shiftKey && a === last) { e.preventDefault(); first.focus() }
}
const esc = e => {
  trap(e); if (e.key === 'Escape') { menu.value = false; more.value = false; drawer.value = false } }
const away = e => {
  if (menu.value && !e.target.closest('.mmenu,.model')) menu.value = false
  if (more.value && !e.target.closest('.more,.pill.m')) more.value = false
}
onMounted(() => {
  document.addEventListener('keydown', esc); document.addEventListener('pointerdown', away)
  const el = rail.value; if (el) el.scrollLeft = el.clientWidth * tip.value
})
onBeforeUnmount(() => { document.removeEventListener('keydown', esc); document.removeEventListener('pointerdown', away) })
const I = {
  new: 'M12.2 3.3l2.5 2.5-7 7H5.2v-2.5z M8.2 3.5H3.5v11h11V9.8',
  library: 'M3.5 3h2.6v12H3.5z M6.1 3h2.6v12H6.1z M9.9 3.7l2.4-.7 3.3 11.3-2.4.7z',
  computer: 'M2.5 3.5h13v8.5h-13z M6.5 15h5 M9 12v3',
  plugins: 'M5.500 2.500a3 3 0 1 0 0 6 3 3 0 0 0 0-6z M12.500 2.500a3 3 0 1 0 0 6 3 3 0 0 0 0-6z M5.500 9.500a3 3 0 1 0 0 6 3 3 0 0 0 0-6z M12.500 9.500a3 3 0 1 0 0 6 3 3 0 0 0 0-6z',
  auto: 'M3 3h5v5H3z M10.500 10.500a2.500 2.500 0 1 0 5 0 2.500 2.500 0 0 0-5 0z M5.500 8v2.500h5',
  web: 'M2.5 3.5h13v11h-13z M2.5 6.5h13 M8 9.5l-1.5 1.7L8 12.9 M10.5 9.5l1.5 1.7-1.5 1.7',
  slides: 'M3 8h12v6.5H3z M4.5 5.5h9v2.5h-9z M6 3.5h6v2H6z',
  video: 'M2.5 3h13v12h-13z M7.2 6.3v5.4l4.4-2.7z',
  project: 'M2.5 4.5v9.5h8 M15.5 9V6.500H9L7.5 4.500H2.5 M13.5 11.500v5 M11 14h5',
  search: 'M8 3a5 5 0 1 0 0 10A5 5 0 0 0 8 3z M11.7 11.700l3.3 3.3',
  panel: 'M3 3.500h12v11H3z M7 3.500v11',
  cast: 'M2.5 12.500V4h11v4 M10 9.500h4.500v5H10z M4 14.500h3',
  bell: 'M4.5 12V8a4.5 4.5 0 0 1 9 0v4l1 1.500h-11z M7.5 15a1.5 1.5 0 0 0 3 0',
}
const nav = [{ k: 'web', label: 'Websites', p: 'Build a website for ' }, { k: 'slides', label: 'Slides', p: 'Create a slide deck about ' }, { k: 'video', label: 'Video', p: 'Make a short video about ', isNew: true }]
const MINE = { plugins: 'Plugins & skills', auto: 'Automations', computer: 'Computer' }
const navFill = p => { drawer.value = false; fill(p) }
</script>
<template>
  <section class="mh" data-test="mobile-home">
    <header class="bar">
      <button class="burger" :aria-label="t('Menu')" data-test="burger" @click="drawer = true">
        <svg width="18" height="18" viewBox="0 0 18 18" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"><path d="M2.5 4.500h13M2.5 9h13M2.5 13.500h13"/></svg>
      </button>
      <button class="model" data-test="model-pill" :class="{ on: menu }" :aria-expanded="menu" @click="menu = !menu">
        <span class="mname" :title="depthLabel"><em>{{ depthLabel }}</em></span>
        <svg width="16" height="16" style="position:relative;top:-1.5px;margin:0 0 0 -2px" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"><path :d="menu ? 'M4 10l4-4 4 4' : 'M4 6l4 4 4-4'"/></svg>
      </button>
      <button class="tb blue" data-test="connect-model" @click="settings">{{ t('Upgrade') }}</button>
      <span v-if="recover" class="tb rec" data-test="recover">
        <button class="rec__go" @click="settings"><svg width="18" height="18" viewBox="0 0 18 18" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M13 5.8A4.2 4.2 0 1 0 8.4 10Q4.6 11 2.6 15.4"/><path d="M12.4 10.6A3.3 3.3 0 1 1 11.9 14.4"/><path d="M11.4 9.2v2.3h2.2"/></svg><span>{{ t('Account recovery') }}</span></button>
        <button class="rec__x" :aria-label="t('Dismiss')" data-test="recover-x" @click="dropRecover"><svg width="14" height="14" viewBox="0 0 14 14" fill="none" stroke="currentColor" stroke-width="1.3" stroke-linecap="round"><path d="M3 3l8 8M11 3l-8 8"/></svg></button>
      </span>
      <span class="grow"></span>
      <button class="tb sq" :aria-label="t('Suggest a task')" data-test="suggest" @click="suggest">
        <svg width="18" height="18" viewBox="0 0 18 18" fill="none"><path d="M7.8 2.9Q8.4 9 14.5 9.6Q8.4 10.2 7.8 16.3Q7.2 10.2 1.1 9.6Q7.2 9 7.8 2.9z" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round"/><path d="M13.7 1.1Q14 3.4 16.3 3.75Q14 4.1 13.7 6.4Q13.4 4.1 11.1 3.75Q13.4 3.4 13.7 1.1z" fill="currentColor"/></svg>
      </button>
    </header>

    <Transition name="pop">
      <div v-if="menu" class="mmenu" role="menu" data-test="model-menu">
        <button v-for="d in depths" :key="d.id" class="mi" role="menuitemradio" :aria-checked="prefs.thinking === d.id" :data-thinking="d.id" @click="pickDepth(d.id)">
          <span class="mt"><b>{{ modelOf(d.id).name }}<i v-if="modelOf(d.id).pro">Pro</i></b><span>{{ t(d.desc) }}</span><em v-if="tierName(d.id)" data-test="tier-model">{{ tierName(d.id) }}</em></span>
          <svg v-if="prefs.thinking === d.id" width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M2.5 8.500l3.5 3.5 7.5-8"/></svg>
        </button>
        <hr/>
        <button class="mi flex" role="menuitem" data-test="own-model" @click="settings">
          <span class="mt"><b>Manus Flex<i>Pro</i></b><span>{{ t('Run the agent on your own model API key.') }}</span></span>
        </button>
      </div>
    </Transition>

    <h1>{{ t('What can I do for you?') }}</h1>

    <form class="composer" data-test="composer" @submit.prevent="submit">
      <div class="card">
        <textarea ref="box" v-model="text" rows="2" :placeholder="t('Assign a task or type / for more')" @keydown="onKey"></textarea>
        <div class="row">
          <button type="button" class="circ" :aria-label="t('Add attachment')">
            <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"><path d="M8 3v10M3 8h10"/></svg>
          </button>
          <button type="button" class="circ" :aria-label="t('Connectors')">
            <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"><path d="M3.2 5V9.3a2.6 2.6 0 0 0 5.2 0V3a2.3 2.3 0 0 1 4.6 0V8"/><path d="M0.9 1.9h4.6v1.9a2.3 1.6 0 0 1-4.6 0z M10.4 7.8h4.8v1.6a2.4 1.6 0 0 1-4.8 0z" fill="currentColor" stroke="none"/><path d="M2.2 0.3v1.8 M4.6 0.3v1.8 M11.6 11v2.1 M14 11v2.1" stroke-width="0.9" stroke-linecap="butt"/></svg>
          </button>
          <span class="grow"></span>
          <button type="button" class="ib" :aria-label="t('Voice chat')">
            <svg width="20" height="20" viewBox="0 0 18 18" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M4.4 14.4l.9-2.8A6.56 6.56 0 1 1 7.4 13.6z"/><path d="M8.2 6.1v3.4 M10.5 4.3v6.7 M13.5 6.9v1.9"/></svg>
          </button>
          <button type="button" class="ib" :aria-label="t('Microphone')">
            <svg width="20" height="20" viewBox="0 0 18 18" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"><rect x="7.3" y="1.6" width="3.8" height="8.7" rx="1.9"/><path d="M4.4 6.5v1.5a4.5 4.5 0 0 0 9 0v-1.5 M8.9 12.5v1.9"/></svg>
          </button>
          <button type="submit" class="send" :class="{ on: text.trim() }" :disabled="!text.trim()" :aria-label="t('Send')">
            <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M8 13V3.200M4 7.200l4-4 4 4"/></svg>
          </button>
        </div>
      </div>
      <div class="tray">
        <button type="button" class="hi">
          <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.3" stroke-linecap="round" stroke-linejoin="round"><path d="M4.5 12.500a3 3 0 0 1-.4-5.970 4 4 0 0 1 7.7.970 2.5 2.5 0 0 1-.3 5z"/></svg>{{ t('Cloud') }}</button>
        <button type="button" class="hi">
          <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.3" stroke-linecap="round" stroke-linejoin="round"><path d="M2.5 6.500h11v7h-11z M3.5 6.500l1-3h7l1 3 M6 9.500h4"/></svg>{{ t('Choose project') }}</button>
      </div>
    </form>

    <div class="pills">
      <button v-for="q in quick" :key="q.k" class="pill" @click="fill(q.prompt)">
        <svg width="18" height="18" viewBox="0 0 18 18" fill="none" stroke="currentColor" stroke-width="1.3" stroke-linecap="round" stroke-linejoin="round"><path :d="I[q.k]"/></svg>{{ t(q.label) }}</button>
      <button class="pill m" :aria-expanded="more" data-test="more-pill" @click="more = !more">{{ t('More') }}</button>
      <Transition name="pop">
        <div v-if="more" class="more" role="menu">
          <button v-for="x in extra" :key="x.label" role="menuitem" @click="fill(x.prompt)">{{ t(x.label) }}</button>
        </div>
      </Transition>
    </div>

    <div ref="rail" class="tips" data-test="tips" @scroll.passive="onScroll">
      <button v-for="(c, i) in tips" :key="i" class="tip" :class="{ pic: c.img }" @click="c.act()">
        <span class="tt">{{ t(c.text) }}</span>
        <img v-if="c.img" class="pic" :src="c.img" alt="" width="96" height="70"/>
        <span v-else class="art" :class="c.art"><i></i><i></i><i></i></span>
      </button>
    </div>
    <div class="dots"><i v-for="(c, i) in tips" :key="i" :class="{ on: i === tip }"></i></div>

    <Transition name="shade"><div v-if="drawer" class="shade" @click="drawer = false"></div></Transition>
    <Transition name="slide">
      <aside v-if="drawer" ref="drawerEl" class="drawer" role="dialog" aria-modal="true" data-test="drawer">
        <div class="dh">
          <a class="brand" href="#/" @click="drawer = false">
            <span class="logo" v-html="logoSvg"></span><span class="word" v-html="wordSvg"></span><span class="sr">manus</span></a>
          <span class="grow"></span>
          <button class="di" :aria-label="t('Search')"><svg width="18" height="18" viewBox="0 0 18 18" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"><path :d="I.search"/></svg></button>
          <button class="di" :aria-label="t('Close menu')" data-test="drawer-close" @click="drawer = false"><svg width="18" height="18" viewBox="0 0 18 18" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linejoin="round"><path :d="I.panel"/></svg></button>
        </div>
        <button class="dr" @click="drawer = false; go('/')"><svg width="20" height="20" viewBox="0 0 18 18" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"><path :d="I.new"/></svg>{{ t('New task') }}</button>
        <button class="dr"><svg width="20" height="20" viewBox="0 0 18 18" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linejoin="round"><path :d="I.library"/></svg>{{ t('Library') }}</button>
        <div class="scroll">
          <p class="lbl">{{ t('My agent') }}</p>
          <button v-for="k in ['plugins', 'auto', 'computer']" :key="k" class="dr" @click="settings"><svg width="20" height="20" viewBox="0 0 18 18" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"><path :d="I[k]"/></svg>{{ t(MINE[k]) }}</button>
          <p class="lbl">{{ t('Explore') }}</p>
          <button v-for="n in nav" :key="n.k" class="dr" @click="navFill(n.p)"><svg width="20" height="20" viewBox="0 0 18 18" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"><path :d="I[n.k]"/></svg>{{ t(n.label) }}<i v-if="n.isNew" class="new">{{ t('New') }}</i></button>
          <p class="lbl">{{ t('Projects') }}<span class="grow"></span>
            <button class="li" :aria-label="t('More')"><svg width="18" height="18" viewBox="0 0 18 18" fill="currentColor"><circle cx="4" cy="9" r="1.2"/><circle cx="9" cy="9" r="1.2"/><circle cx="14" cy="9" r="1.2"/></svg></button>
            <button class="li" :aria-label="t('New project')"><svg width="18" height="18" viewBox="0 0 18 18" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"><path d="M9 3.500v11M3.500 9h11"/></svg></button></p>
          <button class="dr"><svg width="20" height="20" viewBox="0 0 18 18" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"><path :d="I.project"/></svg>{{ t('New project') }}</button>
          <p class="lbl tk">{{ t('Tasks') }}<span class="grow"></span>
            <button class="li" :aria-label="t('More')"><svg width="18" height="18" viewBox="0 0 18 18" fill="currentColor"><circle cx="4" cy="9" r="1.2"/><circle cx="9" cy="9" r="1.2"/><circle cx="14" cy="9" r="1.2"/></svg></button>
            <button class="li" :aria-label="t('Filter')"><svg width="18" height="18" viewBox="0 0 18 18" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"><path d="M2.500 5h13M5 9h8M7.500 13h3"/></svg></button>
            <button class="li" :aria-label="t('New task')" @click="drawer = false; go('/')"><svg width="18" height="18" viewBox="0 0 18 18" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"><path :d="I.new"/></svg></button></p>
          <a v-for="x in store.tasks" :key="x.id" :class="['dr', 'task', { on: route.id === x.id }]" :href="'#/task/' + x.id" @click.prevent="openTask(x.id)"><span>{{ x.title }}</span><i class="tm" aria-hidden="true"><svg width="18" height="18" viewBox="0 0 18 18" fill="currentColor"><circle cx="4" cy="9" r="1.2"/><circle cx="9" cy="9" r="1.2"/><circle cx="14" cy="9" r="1.2"/></svg></i></a>
          <p v-if="!store.tasks.length" class="empty">{{ t('No tasks yet') }}</p>
        </div>
        <button class="credit" data-test="invite" @click="settings">
          <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M11 14h2a2 2 0 1 0 0-4h-3c-.6 0-1.1.2-1.4.6L3 16"/><path d="m7 20 1.6-1.4c.3-.4.8-.6 1.4-.6h4c1.1 0 2.1-.4 2.8-1.2l4.6-4.4a2 2 0 0 0-2.75-2.91l-4.2 3.9"/><path d="m2 15 6 6"/><path d="M19.5 8.5c.7-.7 1.5-1.6 1.5-2.7A2.73 2.73 0 0 0 16 4a2.78 2.78 0 0 0-5 1.8c0 1.2.8 2 1.5 2.8L16 12Z"/></svg>
          <span><b>{{ t('Get 2,500 credits') }}</b><small>{{ t('For every friend you invite') }}</small></span>
          <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M6 3.500l4.500 4.500L6 12.500"/></svg>
        </button>
        <div class="acct">
          <a class="me" href="#/settings/models" @click="drawer = false"><i>Me</i><span>{{ t('Settings') }}</span></a>
          <span class="grow"></span>
          <button class="di" :aria-label="t('Use anywhere')"><svg width="18" height="18" viewBox="0 0 18 18" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"><path :d="I.cast"/></svg></button>
          <button class="di" :aria-label="t('Notifications')"><svg width="18" height="18" viewBox="0 0 18 18" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"><path :d="I.bell"/></svg></button>
        </div>
      </aside>
    </Transition>
  </section>
</template>
<style scoped>
.mh{--bg:#f8f8f7;--fg:#1a1a1a;--fg2:#4d4d4d;--fg3:#858481;--ph:#a6a6a6;--line:rgba(0,0,0,.1);--card:#fff;--tray:#f0f0ef;--tip:#efefee;--menu:#fff;
  --drawer:#f3f3f2;--send:rgba(55,53,47,.08);--blue:#0081f2;--dot:#d4d4d4;--dot-on:#8a8a8a;--shade:rgba(0,0,0,.35);--hover:rgba(0,0,0,.05);
  position:relative;height:100%;overflow-x:hidden;overflow-y:auto;background:var(--bg);color:var(--fg);font-family:var(--font-ui)}
@media (prefers-color-scheme:dark){
  .mh{--bg:#1a1a1a;--fg:#e6e6e6;--fg2:#b2b2b2;--fg3:#8c8c8c;--ph:#595959;--line:#323232;--card:#242424;--tray:#303030;--tip:#272727;--menu:#242424;
    --drawer:#1f1f1f;--send:#353535;--blue:#4591f6;--dot:#2c2c2c;--dot-on:#595959;--shade:rgba(0,0,0,.5);--hover:rgba(255,255,255,.06);color-scheme:dark}
}
button{border:0;background:none;padding:0;color:inherit}
.grow{flex:1}
.bar{height:48px;display:flex;align-items:center;gap:9px;padding:0 20px 0 12px}
.bar>.grow{margin-right:-10px}
.burger{flex:none;margin-right:-4px;width:36px;height:32px;display:flex;align-items:center;justify-content:center;color:var(--fg2)}
.model{height:32px;min-width:0;display:flex;align-items:center;gap:6px;padding:0 0 0 6px;margin:0 -5px 0 0;border-radius:8px;font-size:17px;line-height:22px;font-weight:500;color:var(--fg);padding-top:2px}
.model{flex:none}
.model span{min-width:0;max-width:38px;display:inline-flex;white-space:nowrap}
.model span em{font-style:normal;min-width:0;overflow:hidden}
.model span::after{content:"...";flex:none}
.model svg{flex:none;color:var(--fg3)}
.model.on{background:var(--hover)}
.tb{flex:none;height:32px;padding:0 9px;border:1px solid var(--line);border-radius:10px;font-size:14px;line-height:20px;color:var(--fg);white-space:nowrap}
.tb.blue{color:var(--blue);padding:0 12px}
.tb.rec{flex:0 1 auto;min-width:0;display:flex;align-items:center;gap:2px;padding:0 7px 0 10px}
.rec__go{min-width:0;display:flex;align-items:center;gap:2px;font:inherit;color:inherit}
.rec__go svg,.rec__x{flex:none}
.rec__go span{min-width:0;overflow:hidden;text-overflow:ellipsis}
.rec__x{width:24px;height:24px;display:flex;align-items:center;justify-content:center;color:var(--fg2)}
@media (max-width:370px){.tb.rec{display:none}}
.tb.sq{width:32px;padding:0;display:flex;align-items:center;justify-content:center}
h1{margin:153px 0 0;height:32px;font-size:30px;line-height:32px;font-weight:400;text-align:center;color:var(--fg);white-space:nowrap;letter-spacing:.25px}
.composer{margin:32px 16px 0;background:var(--tray);border-radius:22px}
.card{height:120px;display:flex;flex-direction:column;background:var(--card);border:1px solid var(--line);border-radius:22px;padding:0 0 11px}
.card textarea{flex:1;min-height:0;border:0;outline:0;resize:none;background:none;font:inherit;font-size:16px;line-height:24px;color:var(--fg);padding:15px 12px 0 16px}
.card textarea::placeholder{color:var(--ph)}
/* Off Apple systems the Hangul fallback sets wider than Apple SD Gothic Neo at these sizes; iOS keeps the plain sizes. */
@supports not (-webkit-touch-callout:none){
  h1{font-size:28px;letter-spacing:-.18px}
  .card textarea::placeholder{font-size:15px;letter-spacing:-.05px}
}
.row{height:32px;display:flex;align-items:center;gap:8px;padding:0 12px 0 12px}
.circ{width:32px;height:32px;border:1px solid var(--line);border-radius:50%;display:flex;align-items:center;justify-content:center;color:var(--fg2)}
.ib{width:32px;height:32px;margin-left:-6px;display:flex;align-items:center;justify-content:center;color:var(--fg2)}
.send{width:32px;height:32px;border-radius:50%;background:var(--send);color:var(--ph);display:flex;align-items:center;justify-content:center;cursor:default}
.send.on{background:var(--fg);color:var(--bg);cursor:pointer}
.tray{height:44px;display:flex;align-items:center;gap:22px;padding:1px 16px 0}
.hi svg{transform:translateY(-1.5px)}
.hi{display:flex;align-items:center;gap:6px;font-size:13px;line-height:20px;color:var(--fg2);letter-spacing:.25px}
.pills{position:relative;margin:28px 0 0;display:flex;justify-content:center;gap:8px;padding:0 12px}
.pill{height:40px;display:flex;align-items:center;gap:8px;padding:0 12px;border:1px solid var(--line);border-radius:20px;font-size:14px;line-height:20px;color:var(--fg);white-space:nowrap;letter-spacing:.15px}
.pill svg{color:var(--fg3);width:21px;height:21px;margin:0 -1.5px}
.more{position:absolute;right:28px;top:46px;min-width:150px;padding:6px;background:var(--menu);border:1px solid var(--line);border-radius:12px;box-shadow:0 12px 32px rgba(0,0,0,.25);z-index:20;display:flex;flex-direction:column}
.more button{height:36px;padding:0 10px;border-radius:8px;text-align:left;font-size:15px;color:var(--fg)}
.more button:active,.mi:active,.dr:active{background:var(--hover)}
.tips{margin:40px 20px 0;display:flex;overflow-x:auto;scroll-snap-type:x mandatory;scrollbar-width:none;border-radius:12px}
.tips::-webkit-scrollbar{display:none}
.tip{flex:none;width:100%;height:98px;scroll-snap-align:start;display:flex;align-items:center;justify-content:space-between;gap:12px;padding:0 34px 0 16px;background:var(--tip);border-radius:12px;text-align:left}
.tt{max-width:174px;font-size:16px;line-height:22px;color:var(--fg);letter-spacing:.25px}
.tip{position:relative}
.tip.pic{padding-right:140px}
.tip.pic .tt{position:relative;top:2px}
.tip>.pic{position:absolute;right:32px;top:16px;width:96px;height:78px;pointer-events:none}
.art{position:relative;flex:none;width:92px;height:64px;border-radius:8px;border:2px solid #111;background:linear-gradient(160deg,#8fb4e8,#c9dcf3 60%,#a9c4ea);overflow:hidden}
.art i{position:absolute;display:block}
.art i:nth-child(1){left:22px;top:16px;width:46px;height:28px;border-radius:4px;background:#2b2b2b}
.art i:nth-child(2){left:52px;top:36px;width:11px;height:4px;border-radius:2px;background:#3b82f6}
.art i:nth-child(3){left:14px;bottom:5px;width:62px;height:6px;border-radius:3px;background:rgba(255,255,255,.75)}
.art.key i:nth-child(2){background:#eab308}.art.link i:nth-child(2){background:#22c55e}.art.deck i:nth-child(2){background:#ef4444}.art.depth i:nth-child(2){background:#a855f7}
.dots{margin:13px 0 24px;display:flex;justify-content:center;gap:9px}
.dots i{width:7px;height:7px;border-radius:50%;background:var(--dot)}
.dots i.on{background:var(--dot-on)}
/* model menu */
.mmenu{position:fixed;left:48px;right:3px;top:43px;max-height:calc(100dvh - 51px);overflow-y:auto;padding:5px 0 4px;background:var(--menu);border:1px solid var(--line);border-radius:12px;box-shadow:0 12px 32px rgba(0,0,0,.3);z-index:30}
.mi{width:100%;display:flex;align-items:center;gap:12px;padding:8.1px 22px 8.1px 15px;text-align:left}
.mt{flex:1;min-width:0;display:flex;flex-direction:column}
.mt b{font-size:15px;line-height:20px;font-weight:400;color:var(--fg);letter-spacing:-.4px}
.mt b i{font-style:normal;font-size:12px;font-weight:600;letter-spacing:0;position:relative;top:-1px;margin-left:6px;padding:1px 6px;border-radius:6px;background:var(--tray)}
.mt>span{max-width:218px;font-size:12px;line-height:16px;color:var(--fg3);letter-spacing:.3px;position:relative;top:-1px}
.mt>em{font-style:normal;font-family:var(--font-mono);font-size:11px;line-height:16px;color:var(--fg3);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.mmenu hr{border:0;border-top:1px solid var(--line);margin:3.6px 16px 3.7px}
.mi.flex .mt>span{max-width:none;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
/* drawer */
.shade{position:fixed;inset:0;background:var(--shade);z-index:40}
.drawer{position:fixed;left:0;top:0;bottom:0;width:300px;max-width:86vw;display:flex;flex-direction:column;background:var(--drawer);border-right:1px solid var(--line);z-index:41;padding:0 0 2px}
.dh{height:48px;flex:none;display:flex;align-items:center;gap:4px;padding:0 9px 0 10px;margin-bottom:7px}
.brand{display:flex;align-items:center;gap:5.3px;color:var(--fg);text-decoration:none}
.logo{display:flex;width:28px;height:28px}.logo :deep(svg){width:100%;height:100%}
.word{display:flex;margin-left:1px}
.sr{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%)}
.new{margin-left:auto;margin-right:-4.5px;letter-spacing:-.2px;font-style:normal;font-size:11px;line-height:16px;padding:2px 6px;border-radius:6px;color:var(--blue);background:rgba(69,145,246,.14)}
.di{width:32px;height:32px;display:flex;align-items:center;justify-content:center;color:var(--fg2);border-radius:8px}
.dr{flex:none;height:37px;display:flex;align-items:center;gap:7px;margin:0 8px;padding:0 9px;border-radius:8px;font-size:14px;line-height:20px;color:var(--fg);text-decoration:none;text-align:left}
.dr svg{flex:none;color:var(--fg2)}
.dr.task{padding-left:8px;margin-top:2px}
.dr.task span{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.tm{flex:none;display:flex;margin-right:-1px;color:var(--fg2)}
.dr.on{background:var(--hover)}
.scroll{flex:1;min-height:0;overflow-y:auto;display:flex;flex-direction:column}
.lbl{display:flex;align-items:center;gap:2px;margin:10px 0 4px;padding:0 10px 0 16px;height:28px;font-size:13px;line-height:28px;color:var(--fg3)}
.lbl.tk{margin-top:12px;margin-bottom:2px}
.li{width:28px;height:28px;display:flex;align-items:center;justify-content:center;color:var(--fg2);border-radius:6px}
.credit{flex:none;height:54px;margin:0 8px 2px;padding:2px 7px 0 9px;display:flex;align-items:center;gap:9.3px;border:1px solid var(--line);border-radius:12px;background:rgba(255,255,255,.045);color:var(--fg);text-align:left}
.credit span{flex:1;min-width:0;display:flex;flex-direction:column}
.credit b{font-size:14px;line-height:20px;font-weight:400;letter-spacing:.3px}
.credit small{font-size:12px;line-height:16px;color:var(--fg3);letter-spacing:.35px}
.credit svg{flex:none;color:var(--fg2)}
.empty{margin:0;padding:6px 17px;font-size:14px;color:var(--fg3)}
.acct{flex:none;height:44px;display:flex;align-items:center;gap:4px;padding:0 8px 0 12px}
.me{display:flex;align-items:center;gap:9px;color:var(--fg);text-decoration:none;font-size:14px}
.me i{width:28px;height:28px;border-radius:50%;background:#3da546;color:#fff;font-style:normal;font-size:11px;line-height:28px;text-align:center;font-weight:500}
.pop-enter-active,.pop-leave-active{transition:opacity 150ms cubic-bezier(.4,0,.2,1),transform 150ms cubic-bezier(.4,0,.2,1)}
.pop-enter-from,.pop-leave-to{opacity:0;transform:translateY(-4px)}
.shade-enter-active,.shade-leave-active{transition:opacity 200ms ease}
.shade-enter-from,.shade-leave-to{opacity:0}
.slide-enter-active,.slide-leave-active{transition:transform 200ms ease-out}
.slide-enter-from,.slide-leave-to{transform:translateX(-100%)}
@media (prefers-reduced-motion:reduce){.pop-enter-active,.pop-leave-active,.shade-enter-active,.shade-leave-active,.slide-enter-active,.slide-leave-active{transition:none}}
</style>
