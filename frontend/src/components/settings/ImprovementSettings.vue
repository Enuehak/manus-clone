<script setup>
import { onMounted, ref } from 'vue'
import { t } from '../../lib/i18n.js'

const audit = ref(null), bugs = ref([]), lessons = ref(null), error = ref(false)
const base = '/api/v1/settings/'
async function request(path, options) {
  const response = await fetch(base + path, options)
  if (!response.ok) throw new Error()
  return response.json()
}
async function load() {
  error.value = false
  try {
    const [a, b, l] = await Promise.all(['self-improve', 'bugs', 'lessons'].map(path => request(path)))
    audit.value = a
    bugs.value = b.bugs
    lessons.value = l
  } catch { error.value = true }
}
async function updateLesson(id, enabled) {
  try {
    if (id) await request('lessons/' + id, { method: 'DELETE' })
    else await request('lessons', {
      method: 'PATCH', headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ enabled }),
    })
    await load()
  } catch { error.value = true }
}
const date = seconds => new Date(seconds * 1000).toLocaleString()
onMounted(load)
</script>

<template>
  <button class="settings-btn" @click="load">{{ t('Refresh') }}</button>
  <p v-if="error" role="alert">{{ t('Something went wrong. Try again.') }}</p>
  <template v-if="audit">
    <h3>{{ t('Maintenance attempts') }}</h3>
    <p>SELF_IMPROVE_ENABLED: {{ audit.enabled ? '1' : '0' }} · SELF_IMPROVE_AUTOMERGE: {{ audit.automerge ? '1' : '0' }}</p>
    <ul><li v-for="row in audit.attempts" :key="row.id">
      {{ date(row.started) }} · {{ row.status }} · {{ row.target || '—' }} · {{ row.proposal || '—' }}
    </li></ul>
    <h3>{{ t('Bug reports') }}</h3>
    <ul><li v-for="row in bugs" :key="row.fingerprint">
      {{ row.kind }} · {{ row.location || row.source }} · ×{{ row.occurrences }} · {{ row.status }}
    </li></ul>
  </template>
  <template v-if="lessons">
    <h3>{{ t('Lessons') }}</h3>
    <label><input type="checkbox" :checked="lessons.enabled" @change="updateLesson(null, $event.target.checked)"> {{ t('Use lessons in planning') }}</label>
    <ul><li v-for="row in lessons.lessons" :key="row.id">
      {{ row.task_kind }} · {{ row.tool }} · {{ row.lesson }} (×{{ row.occurrences }})
      <button class="settings-btn" @click="updateLesson(row.id)">{{ t('Delete') }}</button>
    </li></ul>
  </template>
</template>
