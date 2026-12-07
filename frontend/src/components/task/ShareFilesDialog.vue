<script setup>
import { computed, nextTick, onMounted, onBeforeUnmount, ref } from 'vue'
import { isKo, t } from '../../lib/i18n.js'

const props = defineProps({ files: { type: Array, required: true } })
const emit = defineEmits(['close', 'open', 'locate'])
const panel = ref(null)
const filter = ref('all')
const menu = ref(null)
const filters = [['all', 'All'], ['document', 'Documents'], ['image', 'Images']]
const image = file => file.type === 'image' || /^image\//.test(file.mime || file.content_type || '')
  || /\.(png|jpe?g|gif|webp|svg|avif|bmp)$/i.test(file.filename)
const rows = computed(() => props.files.filter(f => filter.value === 'all' || image(f) === (filter.value === 'image')))
const dateFmt = new Intl.DateTimeFormat(isKo.value ? 'ko-KR' : 'en-US', { month: isKo.value ? 'long' : 'short', day: 'numeric' })
const dateLabel = stamp => stamp ? dateFmt.format(stamp) : ''
const urlOf = file => file.asset || file.url
let previousFocus
onMounted(() => { previousFocus = document.activeElement; panel.value.focus({ preventScroll: true }) })
onBeforeUnmount(() => { nextTick(() => previousFocus?.focus({ preventScroll: true })) })

function keydown(e) {
  if (e.key === 'Escape') {
    e.stopPropagation()
    if (menu.value !== null) {
      const trigger = panel.value.querySelector('[aria-expanded=true]')
      menu.value = null
      trigger?.focus()
    } else emit('close')
  } else if (e.key === 'Tab') {
    const controls = [...panel.value.querySelectorAll('button:not([disabled]):not([tabindex="-1"]),a[href]')]
    const first = controls[0], last = controls.at(-1)
    if (!first || !last) { e.preventDefault(); return }
    if (e.shiftKey && [first, panel.value].includes(document.activeElement)) { e.preventDefault(); last.focus() }
    if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus() }
  }
}
</script>

<template>
  <div class="filesdialog" data-test="files-dialog" @click.self="emit('close')">
    <section ref="panel" class="fd" role="dialog" aria-modal="true" tabindex="-1"
      aria-labelledby="share-files-title" @keydown="keydown" @click.self="menu = null">
      <div class="filters" :aria-label="t('Filter')">
        <button v-for="[key, label] in filters" :key="key" data-test="files-filter" :data-filter="key" :aria-pressed="filter === key"
          @click="filter = key; menu = null">{{ t(label) }}</button>
      </div>
      <div class="filelist">
        <p v-if="rows.length" class="fdlabel">{{ t('Earlier') }}</p>
        <div v-for="(f, i) in rows" :key="urlOf(f) || f.filename" class="fditem">
          <button class="fdrow" @click="emit('open', f)">
            <img v-if="image(f) && urlOf(f)" :src="urlOf(f)" alt="" class="fdthumb" />
            <svg v-else width="32" height="32" viewBox="0 0 24 24" fill="none" aria-hidden="true"><path fill="#4b8bf5" d="M4 2h10l6 6v12a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2z"/><path fill="#77a9ff" d="M14 2v6h6"/><path stroke="white" stroke-width="1.3" d="M8 11h8m-8 3h8m-8 3h5"/></svg>
            <span class="fdtext"><span class="fdname">{{ f.title || f.filename }}</span><span class="fdmeta">{{ dateLabel(f.timestamp) }}</span></span>
          </button>
          <button v-if="urlOf(f)" class="fdicon fdmore" :aria-label="t('More')" :aria-expanded="menu === i" @click="menu = menu === i ? null : i">
            <svg width="20" height="20" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><circle cx="5" cy="12" r="1.5"/><circle cx="12" cy="12" r="1.5"/><circle cx="19" cy="12" r="1.5"/></svg>
          </button>
          <div v-if="menu === i" class="fdmenu" role="menu">
            <button @click="emit('open', f)">{{ t('Preview') }}</button>
            <button @click="emit('locate', f)">{{ t('Locate in chat') }}</button>
            <a :href="urlOf(f)" :download="f.filename" @click="menu = null">{{ t('Download') }}</a>
          </div>
        </div>
        <p v-if="!rows.length" class="fdempty">{{ t('No files yet.') }}</p>
      </div>
      <header>
        <h2 id="share-files-title">{{ t('Files in this task') }}</h2>
        <button class="fdicon" :aria-label="t('Close')" data-test="files-close" @click="emit('close')">
          <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true"><path d="m6 6 12 12M18 6 6 18"/></svg>
        </button>
      </header>
    </section>
  </div>
</template>

<style scoped>
.filesdialog{animation:th-fade-in 200ms ease both;position:fixed;inset:0;z-index:60;background:var(--mask);backdrop-filter:blur(4px);display:grid;place-items:center;padding:24px}
.fd{animation:th-fade-in 240ms var(--ease-out-quint) both;width:600px;max-width:100%;height:min(680px,100%);background:var(--bg);border:1px solid var(--border);border-radius:16px;box-shadow:0 16px 48px #0003;display:flex;flex-direction:column;padding:20px 12px;outline:none;color:var(--text)}
.fd header{order:-1;display:flex;align-items:center;justify-content:space-between;margin:0 10px 14px;height:36px}
.fd h2{margin:0;font-size:20px;font-weight:600}
.fdicon{height:32px;width:32px;display:grid;place-items:center;border:0;border-radius:8px;background:none;color:var(--text-2);padding:0}
.fdicon:hover,.fdrow:hover,.fdmenu a:hover{background:var(--a04)}
.filters{display:flex;gap:4px;margin:0 10px 12px}
.filters button{height:32px;min-width:48px;padding:0 10px;border:0;border-radius:8px;background:none;color:var(--text-3);font-size:14px;transition:color 150ms cubic-bezier(.4,0,.2,1),background-color 150ms cubic-bezier(.4,0,.2,1)}
.filters button[aria-pressed=true],.filters button:hover{background:var(--a04);color:var(--text)}
.filelist{flex:1;min-height:0;overflow:auto}
.fdlabel,.fdempty{margin:0;padding:0 12px 4px;color:var(--text-3);font-size:12px}
.fditem{position:relative;display:flex;align-items:center;border-radius:8px}
.fdrow{display:flex;align-items:center;gap:12px;flex:1;min-width:0;height:56px;text-align:left;border:0;border-radius:8px;padding:10px 42px 10px 12px;background:none;transition:background-color 150ms cubic-bezier(.4,0,.2,1)}
.fdrow :is(img,svg){flex:none}
.fdthumb{width:32px;height:32px;object-fit:cover;border-radius:4px}
.fdtext{display:grid;min-width:0}
.fdname{font-size:14px;line-height:20px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.fdmeta{font-size:12px;line-height:16px;color:var(--text-3)}
.fdmore{position:absolute;right:8px;top:12px}
.fdmenu{position:absolute;z-index:1;right:8px;top:46px;background:var(--surface);border:1px solid var(--border);border-radius:8px;padding:4px;min-width:120px}
.fdmenu :is(a,button){display:block;width:100%;padding:4px 8px;border:0;border-radius:4px;background:none;text-align:left;color:var(--text);text-decoration:none;font-size:14px;white-space:nowrap}
.fdmenu button:hover{background:var(--a04)}
@media (width < 768px){
  .filesdialog{grid-template-columns:minmax(0,1fr);grid-template-rows:minmax(0,1fr)}
}
</style>
