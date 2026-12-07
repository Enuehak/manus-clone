<script setup>
// "Choose project": the task starts inside the picked project (POST /api/v1/sessions {project_id}).
import { ref, watch } from 'vue'
import Popover from './Popover.vue'
import { workspace, loadProjects, api } from '../../stores/workspace.js'
import { t } from '../../lib/i18n.js'
const props = defineProps({ anchor: Object, open: Boolean, state: { type: Object, required: true } })
const emit = defineEmits(['close'])
const naming = ref(false), name = ref(''), err = ref('')
watch(() => props.open, o => { if (o) { naming.value = false; err.value = ''; loadProjects().catch(() => { err.value = t('Could not load projects') }) } })
const pick = p => { props.state.project = p ? { id: p.id, name: p.name } : null; emit('close') }
async function create() {
  const n = name.value.trim(); if (!n) return
  try { const p = await api('projects', 'POST', { name: n }); await loadProjects(); name.value = ''; pick(p) }
  catch { err.value = t('Could not complete this action') }
}
</script>
<template>
  <Popover :anchor="anchor" :open="open" :width="260" :label="t('Choose project')" test="project-menu-pop" @close="emit('close')">
    <p class="cpop__title">{{ t('Start this task in') }}</p>
    <button type="button" class="cpop__item" role="menuitemradio" :aria-checked="!state.project" @click="pick(null)">
      <span class="cpop__txt">{{ t('No project') }}</span></button>
    <button v-for="p in workspace.projects" :key="p.id" type="button" class="cpop__item" role="menuitemradio"
      :aria-checked="state.project?.id === p.id" data-test="project-option" @click="pick(p)">
      <span class="cpop__txt">{{ p.name }}</span>
      <svg v-if="state.project?.id === p.id" class="cpop__check" width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M3 8.4l3.2 3.2L13 4.8"/></svg>
    </button>
    <hr/>
    <form v-if="naming" class="cpop__new" @submit.prevent="create">
      <input v-model="name" :placeholder="t('Project name')" :aria-label="t('Project name')" data-test="project-new-name" />
      <button type="submit" class="cpop__item cpop__ok" :disabled="!name.trim()">{{ t('Create') }}</button>
    </form>
    <button v-else type="button" class="cpop__item" data-test="project-new" @click="naming = true"><span class="cpop__txt">+ {{ t('New project') }}</span></button>
    <p v-if="err" class="cpop__empty" role="alert">{{ err }}</p>
  </Popover>
</template>
<style>
.cpop__new{display:flex;gap:6px;padding:4px}
.cpop__new input{flex:1;min-width:0;height:32px;border:1px solid var(--a12,rgba(0,0,0,.12));border-radius:8px;padding:0 8px;font:inherit;background:var(--surface,#fff);color:inherit}
.cpop__ok{width:auto;flex:none}
</style>
