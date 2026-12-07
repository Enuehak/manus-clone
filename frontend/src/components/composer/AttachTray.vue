<script setup>
// Chips for the files picked in a composer: thumbnail or type, name, size, upload state, remove.
import { removeFile, fmtBytes } from '../../stores/composer.js'
import { t } from '../../lib/i18n.js'
defineProps({ state: { type: Object, required: true } })
const ext = n => (String(n).split('.').pop() || '').slice(0, 4).toUpperCase()
</script>
<template>
  <div v-if="state.files.length" class="atray" data-test="attach-tray">
    <div v-for="f in state.files" :key="f.key" class="achip" :class="f.status" :data-status="f.status" data-test="attach-chip" :title="f.error || f.name">
      <img v-if="f.preview" class="achip__img" :src="f.preview" alt="" />
      <span v-else class="achip__ext">{{ ext(f.name) || 'FILE' }}</span>
      <span class="achip__txt"><span class="achip__name">{{ f.name }}</span>
        <small>{{ f.status === 'uploading' ? t('Uploading…') : f.status === 'error' ? t(f.error) : fmtBytes(f.bytes ?? f.size) }}</small></span>
      <button type="button" class="achip__x" :aria-label="t('Remove') + ' ' + f.name" @click="removeFile(state, f.key)">×</button>
    </div>
  </div>
</template>
<style scoped>
.atray{display:flex;flex-wrap:wrap;gap:8px;padding:10px 12px 0}
.achip{display:flex;align-items:center;gap:8px;max-width:240px;height:44px;padding:4px 6px 4px 4px;border:1px solid var(--a08);border-radius:10px;background:var(--surface);font-size:13px;line-height:16px}
.achip.uploading{opacity:.7}
.achip.error{border-color:var(--err,#d33)}
.achip__img{width:36px;height:36px;border-radius:7px;object-fit:cover;flex:none}
.achip__ext{width:36px;height:36px;border-radius:7px;flex:none;display:flex;align-items:center;justify-content:center;background:#4b8bf5;color:#fff;font-size:10px;font-weight:600}
.achip__txt{display:flex;flex-direction:column;min-width:0}
.achip__name{white-space:nowrap;overflow:hidden;text-overflow:ellipsis;color:var(--text)}
.achip__txt small{color:var(--text-3);font-size:12px}
.achip.error small{color:var(--err,#d33)}
.achip__x{flex:none;width:20px;height:20px;border:0;border-radius:50%;background:var(--a06);color:var(--text-2);line-height:18px;padding:0;font-size:14px}
</style>
