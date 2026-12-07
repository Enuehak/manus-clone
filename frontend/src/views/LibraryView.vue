<script setup>
import { computed, onMounted, ref, watch } from 'vue'
import { route } from '../router.js'
import { api, taskUrl } from '../stores/workspace.js'
import { t } from '../lib/i18n.js'

const files = ref([])
const loading = ref(true)
const error = ref('')
const mode = ref('grid')
const query = ref('')
const favorite = ref(false)
const type = ref('All')
const selected = ref(null)
const expanded = ref(new Set())
const preview = ref(null)
const types = ['All', 'Images', 'Documents', 'Websites', 'Slides', 'Videos', 'Other files']
// rail Websites / Slides / Video open this page on that kind (#/library/websites|slides|videos)
const ROUTE_TYPE = { websites: 'Websites', slides: 'Slides', videos: 'Videos' }
watch(() => route.value.kind, k => { type.value = ROUTE_TYPE[k] || 'All' }, { immediate: true })
const heading = computed(() => ({ Websites: 'Websites', Slides: 'Slides', Videos: 'Videos' })[type.value] || 'Library')
const EMPTY = { Websites: 'No websites yet. Ask for one, e.g. "Build a website for my bakery".',
  Slides: 'No slides yet. Ask for a deck, e.g. "Create slides about our Q3 results".',
  Videos: 'No videos yet. Video files the agent makes show up here.' }
const mime = file => file.mime.split(';')[0].toLowerCase()
const BY_KIND = { slides: 'Slides', website: 'Websites', video: 'Videos', image: 'Images', doc: 'Documents' }
const kind = file => BY_KIND[file.artifact_kind] || (mime(file).startsWith('image/') ? 'Images'
  : mime(file).startsWith('video/') ? 'Videos'
  : /^(text\/|application\/(pdf|json|msword|vnd\.))/.test(mime(file)) ? 'Documents' : 'Other files')
const url = file => '/api/v1/files/' + file.id
const canFrame = file => ['text/html', 'text/plain', 'text/markdown', 'text/csv', 'application/json'].includes(mime(file))
const date = new Intl.DateTimeFormat(undefined, { month: 'short', day: 'numeric' })
const groups = computed(() => {
  const q = query.value.trim().toLocaleLowerCase()
  if (q || favorite.value || type.value !== 'All') {
    const entries = files.value.filter(f =>
      (!q || f.name.toLocaleLowerCase().includes(q)) && (!favorite.value || f.favorite) &&
      (type.value === 'All' || type.value === kind(f)))
    return entries.length ? [{ id: '', entries }] : []
  }
  const result = new Map()
  for (const file of files.value) {
    if (!result.has(file.session_id)) result.set(file.session_id, { id: file.session_id, title: file.session_title, created: file.created, entries: [] })
    result.get(file.session_id).entries.push(file)
  }
  return [...result.values()]
})
const visible = group => !group.id || expanded.value.has(group.id) ? group.entries : group.entries.slice(0, 3)
onMounted(async () => {
  try { files.value = await api('library') }
  catch (e) { error.value = e.message }
  finally { loading.value = false }
})
async function setFavorite(file) {
  error.value = ''
  try {
    const updated = await api('library/' + file.id, 'PATCH', { favorite: !file.favorite })
    file.favorite = updated.favorite
  } catch (e) { error.value = e.message }
}
function open(file) {
  selected.value = file
  preview.value.showModal()
}
</script>
<template>
  <section class="library-page">
    <header><h1 data-test="library-title">{{ t(heading) }}</h1></header>
    <div class="library-scroll">
      <div class="toolbar">
        <select v-model="type" :aria-label="t('File type')">
          <option v-for="label in types" :key="label" :value="label">{{ t(label) }}</option>
        </select>
        <button type="button" :aria-pressed="favorite" @click="favorite = !favorite">☆ {{ t('My favorites') }}</button>
        <input v-model="query" type="search" :placeholder="t('Search files…')" :aria-label="t('Search files…')">
        <div class="modes">
          <button type="button" :title="t('Grid view')" :aria-label="t('Grid view')" :aria-pressed="mode === 'grid'" @click="mode = 'grid'">
            <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor"><path d="M2.5 2.5h4v4h-4z M9.5 2.5h4v4h-4z M2.5 9.5h4v4h-4z M9.5 9.5h4v4h-4z"/></svg>
          </button>
          <button type="button" :title="t('List view')" :aria-label="t('List view')" :aria-pressed="mode === 'list'" @click="mode = 'list'">
            <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-linecap="round"><path d="M2.5 4h1m3 0h7m-11 4h1m3 0h7m-11 4h1m3 0h7"/></svg>
          </button>
        </div>
      </div>
      <p v-if="error" class="state error" role="alert">{{ error }}</p>
      <p v-else-if="loading" class="state" role="status">{{ t('Loading…') }}</p>
      <p v-else-if="!groups.length" class="state" data-test="library-empty">{{ t(EMPTY[type] || (files.length ? 'No matching files' : 'No generated files yet')) }}</p>
      <section v-for="group in groups" :key="group.id" class="file-group">
        <div v-if="group.id" class="group-heading">
          <a :href="'#' + taskUrl(group.id)">{{ group.title === 'New task' ? t('New task') : group.title }}</a>
          <time>{{ date.format(new Date(group.created * 1000)) }}</time>
        </div>
        <div :class="['file-results', mode]" :data-test="'library-' + mode">
          <article v-for="file in visible(group)" :key="file.id">
            <button type="button" class="file-open" :title="file.name" @click="open(file)">
              <span class="filename"><span class="file-icon" aria-hidden="true">▤</span><span>{{ file.name }}</span></span>
              <span v-if="mode === 'grid'" class="thumbnail">
                <img v-if="kind(file) === 'Images'" :src="url(file)" loading="lazy" alt="">
                <span v-else class="file-type">{{ file.name.includes('.') ? file.name.split('.').at(-1).toUpperCase() : t(kind(file)) }}</span>
              </span>
            </button>
            <button type="button" class="star" :class="{ marked: file.favorite }"
              :title="t(file.favorite ? 'Remove from favorites' : 'Add to favorites')"
              :aria-label="t('Favorites') + ': ' + file.name" :aria-pressed="!!file.favorite"
              @click="setFavorite(file)">{{ file.favorite ? '★' : '☆' }}</button>
          </article>
        </div>
        <button v-if="group.id && visible(group).length < group.entries.length" class="more-files" @click="expanded.add(group.id)">{{ t('Show more files') }}</button>
      </section>
    </div>
    <dialog ref="preview" class="workspace-dialog file-preview" :aria-label="t('File preview')" @close="selected = null">
      <template v-if="selected">
        <div class="preview-top">
          <b>{{ selected.name }}</b>
          <a :href="url(selected)" :download="selected.name">{{ t('Download') }}</a>
          <button type="button" autofocus :aria-label="t('Close')" @click="preview.close()">×</button>
        </div>
        <div class="preview-body">
          <img v-if="kind(selected) === 'Images'" :src="url(selected)" :alt="selected.name">
          <iframe v-else-if="canFrame(selected)" :src="url(selected) + '?preview=1'" sandbox="allow-scripts" :title="selected.name"></iframe>
          <p v-else>{{ t('Preview unavailable. Download the file to open it.') }}</p>
        </div>
      </template>
    </dialog>
  </section>
</template>
<style scoped>
.library-page{display:flex;flex-direction:column;height:100%;background:var(--bg)}
header{display:flex;align-items:center;min-height:56px;padding:0 24px}
h1{margin:0;font-size:18px;font-weight:500}
.library-scroll{flex:1;min-height:0;overflow:auto;padding:0 24px 24px}
.toolbar,.file-group,.state{width:100%;max-width:1000px;margin:0 auto}
.toolbar{position:sticky;top:0;z-index:1;display:flex;align-items:center;gap:8px;background:var(--bg);padding-bottom:20px}
.toolbar button,.toolbar select,.toolbar input,.preview-top button,.more-files{height:32px;border:1px solid var(--a10);border-radius:8px;background:none;color:var(--text);font:inherit;font-size:13px;padding:0 9px}
.toolbar button:hover,.toolbar button[aria-pressed=true],.preview-top button:hover,.more-files:hover{background:var(--a08)}
.toolbar input{margin-inline-start:auto;width:200px;max-width:40%}
.modes{display:flex;gap:2px;padding:2px;border:1px solid var(--a08);border-radius:8px}
.modes button{display:grid;place-items:center;border:0;width:32px;height:28px;padding:0}
.file-group+.file-group{margin-top:24px}
.group-heading{display:flex;align-items:center;justify-content:space-between;gap:8px;margin:0 0 8px}
.group-heading a{color:var(--text);text-decoration:none;font-weight:500;overflow-wrap:anywhere}
.group-heading a:hover{text-decoration:underline}
time,.state{color:var(--text-3);font-size:13px}
.state{text-align:center;padding:32px 0}.state.error{color:var(--err)}
.grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px}
article{position:relative;min-width:0}
.grid article{border:1px solid var(--a10);border-radius:12px;overflow:hidden;background:var(--surface)}
.grid article:hover{box-shadow:0 7px 16px var(--a08)}
.list article{border-bottom:1px solid var(--border)}
.list article:hover{background:var(--a04)}
.file-open{display:block;width:100%;border:0;padding:0;background:none;text-align:start}
.filename{display:flex;gap:8px;align-items:center;padding:10px 40px 10px 8px;font-size:14px;line-height:24px}
.filename span:last-child{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.file-icon{width:24px;text-align:center;color:var(--text-3);font-size:20px;flex:none}
.star{position:absolute;top:6px;right:6px;width:32px;height:32px;padding:0;border:0;border-radius:7px;background:none;color:var(--text-3)}
.star:hover{background:var(--a06)}.star.marked{color:#d59525}
.thumbnail{display:grid;place-items:center;aspect-ratio:16/9;border-top:1px solid var(--border);background:var(--code-bg);overflow:hidden}
.thumbnail img{width:100%;height:100%;object-fit:cover}
.file-type{border:1px solid var(--a12);border-radius:9px;padding:4px 12px;font:14px var(--font-mono);color:var(--text-3)}
.more-files{margin-top:10px}
.file-preview{margin:0 0 0 auto;width:min(600px,100%);max-width:100%;height:100%;max-height:100%;border:0;border-left:1px solid var(--border);background:var(--surface);color:var(--text);padding:0}
.file-preview[open]{display:flex;flex-direction:column}
.file-preview::backdrop{background:var(--mask)}
.preview-top{display:flex;align-items:center;gap:10px;height:56px;padding:0 16px;border-bottom:1px solid var(--border)}
.preview-top b{flex:1;overflow:hidden;white-space:nowrap;text-overflow:ellipsis;font-size:14px}
.preview-top a{color:var(--accent);font-size:14px}
.preview-body{flex:1;min-height:0;display:grid;place-items:center;padding:12px;color:var(--text-2)}
.preview-body img{max-width:100%;max-height:100%;object-fit:contain}
.preview-body iframe{width:100%;height:100%;border:0;background:#fff}
@media(max-width:720px){
  header{padding-inline-start:52px}
  .library-scroll{padding-inline:16px}
  .toolbar{flex-wrap:wrap;padding-bottom:12px}
  .toolbar input{order:-1;max-width:none;width:100%;margin:0}
  .modes{margin-inline-start:auto}
  .grid{grid-template-columns:minmax(0,1fr)}
  .group-heading a{font-size:14px}
}
</style>
