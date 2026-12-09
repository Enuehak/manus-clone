<script setup>
import { computed } from 'vue'
// Result card for the web tools, used in the chat (under the tool chip) and in the computer panel:
//   web_search -> content {query, engine, results:[{title,url,snippet}]}  => a clean result list
//   web_fetch  -> content {url, status, title, text, truncated}            => a page card
// Any tool failure arrives as content {error} (API_CONTRACT), shown as one quiet line.
const props = defineProps({
  tool: { type: Object, default: () => ({}) },
})
const f = computed(() => String(props.tool?.function || props.tool?.name || '').toLowerCase())
const kind = computed(() => (/fetch/.test(f.value) ? 'fetch' : /search/.test(f.value) ? 'search' : 'other'))
const c = computed(() => props.tool?.content || {})
const results = computed(() => (Array.isArray(c.value.results) ? c.value.results : []))
const query = computed(() => c.value.query || props.tool?.args?.query || '')
const fetchUrl = computed(() => c.value.url || props.tool?.args?.url || '')
const title = computed(() => c.value.title || fetchUrl.value)
const text = computed(() => {
  const t = String(c.value.text || '').replace(/\s+/g, ' ').trim()
  return t.length > 560 ? t.slice(0, 560).replace(/\s\S*$/, '') + '…' : t
})
const host = u => { try { return new URL(u).hostname.replace(/^www\./, '') } catch { return String(u || '') } }
</script>

<template>
  <div v-if="c.error" class="wcard werr" data-test="web-error">
    <svg width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"><circle cx="8" cy="8" r="6"/><path d="M8 5v3.4M8 11h.01"/></svg>
    <span>{{ c.error }}</span>
  </div>

  <div v-else-if="kind === 'search'" class="wcard" data-test="search-results">
    <div class="whead">
      <svg class="wico" width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"><circle cx="7" cy="7" r="4.4"/><path d="M10.3 10.3L14 14"/></svg>
      <span class="wq">{{ query || 'Web search' }}</span>
      <span class="wn">{{ results.length }} result{{ results.length === 1 ? '' : 's' }}</span>
    </div>
    <ol v-if="results.length" class="wlist">
      <li v-for="(r, i) in results" :key="i" class="wrow">
        <a class="wlink" :href="r.url" target="_blank" rel="noopener" data-test="search-result">
          <span class="wt">{{ r.title || host(r.url) }}</span>
          <span class="wu">{{ host(r.url) }}</span>
          <span v-if="r.snippet" class="ws">{{ r.snippet }}</span>
        </a>
      </li>
    </ol>
    <p v-else class="wempty">No results.</p>
  </div>

  <div v-else-if="kind === 'fetch'" class="wcard" data-test="fetch-card">
    <div class="whead wfh">
      <svg class="wico" width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"><circle cx="8" cy="8" r="6"/><path d="M2 8h12M8 2c1.8 1.8 1.8 10.2 0 12M8 2c-1.8 1.8-1.8 10.2 0 12"/></svg>
      <span class="wt wft">{{ title }}</span>
      <a class="wu wfu" :href="fetchUrl" target="_blank" rel="noopener">{{ host(fetchUrl) }}</a>
    </div>
    <p v-if="text" class="wp">{{ text }}</p>
  </div>
</template>

<style scoped>
.wcard{margin:6px 0 2px;width:100%;max-width:560px;background:var(--surface);border:1px solid var(--border);border-radius:12px;overflow:hidden;font-family:var(--font-ui)}
.whead{display:flex;align-items:center;gap:8px;height:36px;padding:0 12px;border-bottom:1px solid var(--border);color:var(--text-3);font-size:12px;line-height:16px;min-width:0}
.wico{flex:none}
.wq{flex:1;min-width:0;font-size:13px;line-height:18px;color:var(--text);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.wn{flex:none;font-size:12px;line-height:16px;color:var(--text-3)}
.wlist{list-style:none;margin:0;padding:0}
.wrow + .wrow{border-top:1px solid var(--border)}
.wlink{display:flex;flex-direction:column;gap:1px;padding:9px 12px;text-decoration:none}
.wlink:hover{background:var(--t03)}
.wt{font-size:14px;line-height:20px;font-weight:500;color:var(--text);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.wu{font-size:12px;line-height:16px;color:var(--accent);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.ws{font-size:13px;line-height:18px;color:var(--text-2);display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
.wfh{padding-top:10px;padding-bottom:10px;height:auto;min-height:36px;border-bottom:0}
.wft{flex:1;min-width:0;font-weight:500;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.wfu{flex:none;max-width:45%}
.wp{margin:0;padding:0 12px 11px;font-size:13px;line-height:19px;color:var(--text-2)}
.wempty{margin:0;padding:10px 12px;font-size:13px;line-height:18px;color:var(--text-3)}
.werr{display:flex;align-items:center;gap:8px;padding:9px 12px;color:var(--err);font-size:13px;line-height:18px}
</style>
