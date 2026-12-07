<script setup>
import { nextTick, ref } from 'vue'

defineProps({ label: String, icon: { type: String, default: 'more' }, items: Array })
const trigger = ref(null)
const panel = ref(null)
const expanded = ref(false)

async function toggle() {
  if (panel.value.matches(':popover-open')) return panel.value.hidePopover()
  panel.value.showPopover()
  const rect = trigger.value.getBoundingClientRect()
  const { offsetWidth: width, offsetHeight: height } = panel.value
  panel.value.style.left = Math.max(8, Math.min(rect.right - width, innerWidth - width - 8)) + 'px'
  panel.value.style.top = (rect.bottom + height + 5 <= innerHeight
    ? rect.bottom + 4 : Math.max(8, rect.top - height - 4)) + 'px'
  await nextTick()
  panel.value.querySelector('button')?.focus()
}
function choose(item) {
  panel.value.hidePopover()
  trigger.value.focus()
  item.action()
}
function navigate(event) {
  if (event.key === 'Escape') {
    event.preventDefault(); event.stopPropagation()
    panel.value.hidePopover(); trigger.value.focus()
  }
  if (!['ArrowUp', 'ArrowDown', 'Home', 'End'].includes(event.key)) return
  event.preventDefault()
  const buttons = [...panel.value.querySelectorAll('button')]
  const index = buttons.indexOf(document.activeElement)
  const target = event.key === 'Home' ? 0 : event.key === 'End' ? buttons.length - 1
    : (index + (event.key === 'ArrowUp' ? -1 : 1) + buttons.length) % buttons.length
  buttons[target]?.focus()
}
</script>
<template>
  <button ref="trigger" v-bind="$attrs" type="button" class="menu-trigger" :title="label" :aria-label="label"
    aria-haspopup="menu" :aria-expanded="expanded" @click="toggle">
    <svg v-if="icon === 'filter'" width="18" height="18" viewBox="0 0 18 18" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"><path d="M2.5 5h13M5 9h8M7.5 13h3"/></svg>
    <svg v-else width="18" height="18" viewBox="0 0 18 18" fill="currentColor"><circle cx="4" cy="9" r="1.25"/><circle cx="9" cy="9" r="1.25"/><circle cx="14" cy="9" r="1.25"/></svg>
  </button>
  <div ref="panel" popover class="action-menu" role="menu" :aria-label="label"
    @toggle="expanded = $event.newState === 'open'" @keydown="navigate">
    <button v-for="item in items" :key="item.label" type="button" :role="item.checked === undefined ? 'menuitem' : 'menuitemradio'"
      :aria-checked="item.checked" :class="{ danger: item.danger }" @click="choose(item)">
      <span v-if="item.icon || item.checked !== undefined" class="menu-icon" aria-hidden="true">{{ item.checked ? '✓' : item.icon }}</span>
      {{ item.label }}
    </button>
  </div>
</template>
<style scoped>
.menu-trigger{display:grid;place-items:center;flex:none;width:28px;height:28px;padding:0;border:0;border-radius:6px;background:transparent;color:var(--text-2)}
.menu-trigger:hover,.menu-trigger[aria-expanded=true]{background:var(--a08)}
.action-menu{position:fixed;inset:auto;margin:0;width:max-content;min-width:168px;max-width:calc(100vw - 16px);max-height:calc(100dvh - 16px);overflow:auto;padding:4px;border:1px solid var(--a08);border-radius:12px;background:var(--surface);color:var(--text);box-shadow:0 8px 24px #0003}
.action-menu button{display:flex;align-items:center;gap:10px;width:100%;min-height:34px;padding:4px 10px;border:0;border-radius:7px;color:var(--text);background:none;font-size:14px;text-align:start}
.action-menu button:hover,.action-menu button:focus-visible{background:var(--a06)}
.action-menu .danger{color:var(--err)}
.menu-icon{width:17px;text-align:center}
</style>
