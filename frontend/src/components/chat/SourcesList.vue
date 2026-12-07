<script setup>
// Sources under an answer that used web_search / web_fetch / the browser: site icon + title + domain.
import { computed, ref } from 'vue'
import { t } from '../../lib/i18n.js'

const props = defineProps({
  sources: { type: Array, default: () => [] },   // [{url, title, host}]
  icons: { type: Boolean, default: true },       // false on shared pages: no authenticated icon endpoint there
})
const LIMIT = 4
const all = ref(false)
const list = computed(() => all.value ? props.sources : props.sources.slice(0, LIMIT))
const loaded = ref({})
const hue = h => { let n = 0; for (const c of h) n = (n * 31 + c.charCodeAt(0)) % 360; return n }
// the endpoint answers a 1x1 pixel for a site without an icon: keep the letter tile in that case
const onLoad = (e, h) => { if (e.target.naturalWidth > 1) loaded.value[h] = true }
</script>

<template>
  <section v-if="sources.length" class="sources" data-test="sources" :aria-label="t('Sources')">
    <h4 class="sources__head">
      <svg width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.3" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6.8 9.2a3 3 0 0 0 4.2 0l2.2-2.2a3 3 0 0 0-4.2-4.2l-.9.9M9.2 6.8a3 3 0 0 0-4.2 0L2.8 9a3 3 0 0 0 4.2 4.2l.9-.9" /></svg>
      <span>{{ t('Sources') }}</span><span class="sources__n">{{ sources.length }}</span>
    </h4>
    <ol class="sources__list">
      <li v-for="(s, i) in list" :key="s.url">
        <a class="src" :href="s.url" target="_blank" rel="noopener noreferrer" data-test="source" :title="s.url">
          <span class="src__ico" :style="{ '--h': hue(s.host) }" aria-hidden="true">
            <span v-if="!loaded[s.host]" class="src__letter">{{ (s.host[0] || '?').toUpperCase() }}</span>
            <img v-if="icons" :src="'/api/v1/favicon?host=' + encodeURIComponent(s.host)" alt="" width="16" height="16" loading="lazy"
              :class="{ on: loaded[s.host] }" data-test="source-icon" @load="onLoad($event, s.host)" />
          </span>
          <span class="src__txt">
            <span class="src__title">{{ s.title || s.host }}</span>
            <span class="src__host" data-test="source-host">{{ i + 1 }} · {{ s.host }}</span>
          </span>
        </a>
      </li>
      <li v-if="sources.length > LIMIT">
        <button type="button" class="src src--more" data-test="sources-more" @click="all = !all">
          {{ all ? t('Show less') : '+' + (sources.length - LIMIT) }}
        </button>
      </li>
    </ol>
  </section>
</template>

<style scoped>
.sources{margin:14px 0 4px;max-width:100%}
.sources__head{display:flex;align-items:center;gap:6px;margin:0 0 8px;font-size:13px;line-height:18px;font-weight:500;color:var(--text-2)}
.sources__n{padding:0 6px;border-radius:999px;background:var(--fill-tsp);font-size:11px;line-height:16px;color:var(--text-3)}
.sources__list{list-style:none;margin:0;padding:0;display:grid;grid-template-columns:repeat(auto-fill,minmax(168px,1fr));gap:8px}
.sources__list li{min-width:0}
.src{display:flex;align-items:center;gap:8px;height:48px;padding:6px 10px;border:1px solid var(--a10);border-radius:10px;background:var(--surface);color:inherit;text-decoration:none;min-width:0;width:100%;font:inherit}
.src:hover{border-color:var(--a20);background:var(--t04)}
.src--more{justify-content:center;color:var(--text-2);font-size:13px;cursor:pointer}
.src__ico{position:relative;flex:none;width:20px;height:20px;border-radius:5px;display:inline-flex;align-items:center;justify-content:center;overflow:hidden;
  background:hsl(var(--h) 55% 46%)}
.src__letter{color:#fff;font-size:11px;line-height:1;font-weight:600}
.src__ico img{position:absolute;inset:0;width:20px;height:20px;opacity:0;background:var(--surface)}
.src__ico img.on{opacity:1}
.src__txt{display:flex;flex-direction:column;min-width:0}
.src__title{font-size:13px;line-height:18px;color:var(--text);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.src__host{font-size:11.5px;line-height:16px;color:var(--text-3);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
@media (max-width:720px){.sources__list{grid-template-columns:repeat(2,minmax(0,1fr))}}
</style>
