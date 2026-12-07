<script setup>
// Collapsed icon rail, matched to the logged-in reference (qa/live-loggedin/last.png, 1920px render):
// 52px wide, 1px right border #0000000f, icons 20px centred at x=26, 37px vertical pitch starting y≈74,
// divider after "Video", bottom: cast, bell (red dot), 28px green avatar with initials. Dark tooltips on hover.
// Placeholder logo (neutral diamond) — not the reference's mark. Items without a screen yet are disabled-looking but keep tooltips.
import { ref, onMounted, onBeforeUnmount } from 'vue'
import { store } from '../stores/session.js'
import { route, go } from '../router.js'
const flyout = ref(false)
const P = {
  new: 'M11.5 3.5l2 2-6.5 6.5H5v-2z M9.5 5.5l2 2 M4 3.5h4 M3.5 4v9.5h9.5V9',
  library: 'M3.5 3h2v10.5h-2z M6.5 3h2v10.5h-2z M9.6 3.6l1.9-.6 2.9 10-1.9.6z',
  plugins: 'M3 3h4v4H3z M9 3h4v4H9z M3 9h4v4H3z M9.5 9.5h4v4h-4z',
  auto: 'M3 4.5a1.5 1.5 0 1 0 3 0a1.5 1.5 0 1 0-3 0 M10 11.5a2 2 0 1 0 4 0a2 2 0 1 0-4 0 M6 4.5h2.5a1.5 1.5 0 0 1 1.5 1.5v3.5',
  browser: 'M2.5 3.5h11v7.5h-11z M6 13.5h4 M8 11v2.5',
  web: 'M2.5 3h11v10h-11z M2.5 5.5h11 M7 8.5L5.8 10l1.2 1.5 M9.5 8.5l1.2 1.5-1.2 1.5',
  slides: 'M3 6.5h10v6.5H3z M4.5 4.5h7 M6 2.5h4',
  video: 'M2.5 2.5h11v11h-11z M6.5 5.5v5l4-2.5z',
  projects: 'M2.5 4.5v8h11v-6.5H8L6.5 4.5z',
  tasks: 'M2.5 4l1 1 2-2 M2.5 9l1 1 2-2 M7.5 4.5h6 M7.5 9.5h6 M7.5 13h6',
  cast: 'M2.5 11.5v-7.5h11v4 M9 9.5h4.5v4H9z M4.5 13.5h2',
  bell: 'M4 11V7.5a4 4 0 0 1 8 0V11l1 1.5H3z M6.5 13.5a1.5 1.5 0 0 0 3 0',
}
const top = [
  { k: 'new', label: 'New task', act: () => go('/') },
  { k: 'library', label: 'Library' }, { k: 'plugins', label: 'Plugins & Skills' }, { k: 'auto', label: 'Automations' },
  { k: 'browser', label: 'My Browser' }, { k: 'web', label: 'Websites' }, { k: 'slides', label: 'Slides' }, { k: 'video', label: 'Video' },
]
const mid = [{ k: 'projects', label: 'Projects' }, { k: 'tasks', label: 'Tasks', act: () => { flyout.value = !flyout.value } }]
const close = e => { if (flyout.value && !e.target.closest('.flyout,[data-k=tasks]')) flyout.value = false }
onMounted(() => document.addEventListener('mousedown', close)); onBeforeUnmount(() => document.removeEventListener('mousedown', close))
const open = id => { flyout.value = false; go('/task/' + id) }
</script>
<template>
  <aside class="rail" data-test="rail">
    <a class="logo" href="#/" aria-label="Home" data-tip="Home"><svg width="22" height="22" viewBox="0 0 22 22" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"><path d="M11 2.5l8.5 8.5-8.5 8.5L2.5 11z M11 7l4 4-4 4-4-4z"/></svg></a>
    <nav class="group first">
      <button v-for="it in top" :key="it.k" class="ri" :data-k="it.k" :data-tip="it.label" :aria-label="it.label" :class="{ dim: !it.act }" @click="it.act?.()">
        <svg width="20" height="20" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.15" stroke-linecap="round" stroke-linejoin="round"><path :d="P[it.k]"/></svg></button>
      <hr/>
      <button v-for="it in mid" :key="it.k" class="ri" :data-k="it.k" :data-tip="it.label" :aria-label="it.label" :class="{ dim: !it.act, on: it.k==='tasks' && flyout }" @click="it.act?.()">
        <svg width="20" height="20" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.15" stroke-linecap="round" stroke-linejoin="round"><path :d="P[it.k]"/></svg></button>
    </nav>
    <div class="group bottom">
      <button class="ri dim" data-tip="Use anywhere" aria-label="Use anywhere"><svg width="18" height="18" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.15" stroke-linecap="round" stroke-linejoin="round"><path :d="P.cast"/></svg></button>
      <button class="ri dim bell" data-tip="Notifications" aria-label="Notifications"><svg width="18" height="18" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.15" stroke-linecap="round" stroke-linejoin="round"><path :d="P.bell"/></svg><i class="reddot"></i></button>
      <a class="avatar" href="#/settings/models" data-tip="Settings" aria-label="Settings">RM</a>
    </div>
    <Transition name="fly">
      <div v-if="flyout" class="flyout" data-test="tasks-flyout">
        <div class="fh"><b>Tasks</b><button class="ri sm" aria-label="New task" @click="flyout=false;go('/')"><svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.2" stroke-linecap="round" stroke-linejoin="round"><path :d="P.new"/></svg></button></div>
        <div class="list">
          <a v-for="t in store.tasks" :key="t.id" :class="['item',{on:route.id===t.id}]" :href="'#/task/'+t.id" @click.prevent="open(t.id)">
            <span :class="['dot',t.status]"></span><span class="tt">{{t.title}}</span></a>
          <p v-if="!store.tasks.length" class="empty">No tasks yet</p>
        </div>
      </div>
    </Transition>
  </aside>
</template>
<style scoped>
.rail{position:relative;width:52px;flex:none;display:flex;flex-direction:column;align-items:center;background:var(--bg);border-right:1px solid var(--border);padding:12px 0 12px;z-index:20}
.logo{width:32px;height:32px;display:flex;align-items:center;justify-content:center;color:var(--text);border-radius:8px}
.group{display:flex;flex-direction:column;align-items:center;gap:5px}.first{margin-top:18px}
.bottom{margin-top:auto;gap:4px}
.ri{position:relative;width:32px;height:32px;border:0;background:none;border-radius:8px;color:var(--text-2);display:flex;align-items:center;justify-content:center;padding:0}
.ri:hover,.ri.on{background:var(--fill-tsp-main);color:var(--text)}
.ri.sm{width:28px;height:28px}
hr{width:20px;border:0;border-top:1px solid #0000001a;margin:9px 0}
.reddot{position:absolute;top:6px;right:7px;width:6px;height:6px;border-radius:50%;background:var(--err);box-shadow:0 0 0 1.5px var(--bg)}
.avatar{margin-top:6px;width:28px;height:28px;border-radius:50%;background:#3da546;color:#fff;font-size:12px;line-height:28px;text-align:center;text-decoration:none;font-weight:500}
[data-tip]:hover::after{content:attr(data-tip);position:absolute;left:calc(100% + 8px);top:50%;transform:translateY(-50%);white-space:nowrap;background:#1a1a1a;color:#fff;font-size:12px;line-height:16px;padding:6px 8px;border-radius:6px;pointer-events:none;z-index:50;box-shadow:0 4px 12px #0000001f}
.logo,.avatar{position:relative}
.flyout{position:absolute;left:58px;top:8px;bottom:8px;width:300px;background:var(--card);border:1px solid var(--border);border-radius:12px;box-shadow:0 8px 32px #0000001f;display:flex;flex-direction:column;padding:8px}
.fh{display:flex;align-items:center;justify-content:space-between;height:36px;padding:0 8px;font-size:14px}
.list{flex:1;overflow:auto;display:flex;flex-direction:column;gap:2px;margin-top:4px}
.item{display:flex;gap:8px;align-items:center;height:36px;padding:0 10px;border-radius:10px;color:var(--text);text-decoration:none;font-size:14px;line-height:20px}
.item:hover{background:var(--fill-tsp-main)}.item.on{background:var(--fill-tsp)}.tt{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.dot{width:8px;height:8px;border-radius:50%;background:#ccc;flex:none}.dot.running{background:var(--accent)}.dot.completed{background:var(--ok)}.dot.error{background:var(--err)}.dot.waiting{background:#efa201}
.empty{color:var(--text-3);font-size:14px;padding:8px 10px;margin:0}
.fly-enter-active,.fly-leave-active{transition:opacity 150ms cubic-bezier(.4,0,.2,1),transform 150ms cubic-bezier(.4,0,.2,1)}
.fly-enter-from,.fly-leave-to{opacity:0;transform:translateX(-6px)}
</style>
