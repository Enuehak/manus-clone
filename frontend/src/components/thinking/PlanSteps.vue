<script setup>
/*
 * Collapsible task plan.
 * steps: [{ id, title, status: 'todo'|'doing'|'done', items?: [
 *   { id, type: 'tool', tool, verb, arg } | { id, type: 'text', text } ] }]
 * Timings (timeline.md): expand height 220ms drawer easing + opacity 140ms; collapse 160/100ms;
 * items enter 220ms, stagger 40ms; chevron 300ms; spinner 1000ms linear.
 * Spinner -> check is an INSTANT swap in the reference (no tween); we follow that.
 */
import { ref, watch } from 'vue'
import ToolChip from './ToolChip.vue'
import { t } from '../../lib/i18n.js'
import './animations.css'

const props = defineProps({
  steps: { type: Array, default: () => [] },
  title: { type: String, default: 'Task progress' },
  defaultOpen: { type: Boolean, default: true },
  selectedToolId: { type: [String, Number], default: null },
  current: { type: String, default: '' },   // current-task ticker text (swaps with 280ms slide)
  elapsed: { type: String, default: '' },   // running timer, e.g. "1:07"
  running: { type: Boolean, default: false },
  showComputer: { type: Boolean, default: false },
})
const emit = defineEmits(['select', 'open-computer'])

const open = ref(props.defaultOpen)
// per-step body expansion; current step auto-expands, done steps fold
const expanded = ref({})
watch(() => props.steps.map(s => s.id + ':' + s.status), () => {
  for (const s of props.steps) {
    if (s.status === 'doing') expanded.value[s.id] = true
    else if (s.status === 'done' && expanded.value[s.id] === undefined) expanded.value[s.id] = false
  }
}, { immediate: true })

const doneCount = () => props.steps.filter(s => s.status === 'done').length
const currentIndex = () => {
  const i = props.steps.findIndex(s => s.status === 'doing')
  return i === -1 ? doneCount() : i + 1
}
const stepCount = () => t('Step {n}/{m}').replace('{n}', String(currentIndex())).replace('{m}', String(props.steps.length))
const displayTitle = () => {
  const value = open.value ? props.title : (props.current || props.title)
  return value === 'Task progress' ? t(value) : value
}
function toggleStep(id) { expanded.value[id] = !expanded.value[id] }

// JS height transitions (height 0 <-> auto). A forced reflow (offsetHeight) is required between
// setting the start height and the transition, otherwise no transition runs, `transitionend` never
// fires and the list hangs half-faded (bug found by qa/e2e_test.py). A timeout guarantees done().
function run(el, done, ms, cleanup) {
  let finished = false
  const fin = () => { if (finished) return; finished = true; el.removeEventListener('transitionend', h); cleanup(); done() }
  const h = e => { if (e.target === el && e.propertyName === 'height') fin() }
  el.addEventListener('transitionend', h)
  setTimeout(fin, ms + 80)
}
function enter(el, done) {
  const duration = props.showComputer ? 100 : 220
  const easing = props.showComputer ? 'cubic-bezier(.23,1,.32,1)' : 'cubic-bezier(.32,.72,0,1)'
  el.style.overflow = 'hidden'; el.style.height = '0px'; el.style.opacity = '0'
  void el.offsetHeight
  el.style.transition = `height ${duration}ms ${easing}, opacity 140ms cubic-bezier(.23,1,.32,1)`
  el.style.height = el.scrollHeight + 'px'; el.style.opacity = '1'
  run(el, done, Math.max(duration, 140), () => { el.style.height = ''; el.style.overflow = ''; el.style.transition = ''; el.style.opacity = '' })
}
function leave(el, done) {
  el.style.overflow = 'hidden'; el.style.height = el.scrollHeight + 'px'; el.style.opacity = '1'
  void el.offsetHeight
  el.style.transition = 'height 160ms cubic-bezier(.23,1,.32,1), opacity 100ms cubic-bezier(.23,1,.32,1)'
  el.style.height = '0px'; el.style.opacity = '0'
  run(el, done, 160, () => { el.style.height = ''; el.style.overflow = ''; el.style.transition = ''; el.style.opacity = '' })
}
</script>

<template>
  <section class="plan" :class="{ 'is-open': open, 'has-thumb-action': $slots.thumbnail }">
    <div v-if="$slots.thumbnail" class="plan-thumb-action"><slot name="thumbnail" /></div>
    <button type="button" class="plan-header" :aria-expanded="open" @click="open = !open">
      <span v-if="!$slots.thumbnail" class="plan-thumb" aria-hidden="true"><i/><i/><i/></span>
      <span class="plan-state" aria-hidden="true">
        <svg v-if="running" class="th-spin" width="16" height="16" viewBox="0 0 16 16" fill="none">
          <circle cx="8" cy="8" r="6.5" stroke="currentColor" stroke-opacity=".2" stroke-width="1.5" />
          <path d="M8 1.5a6.5 6.5 0 0 1 6.5 6.5" stroke="var(--th-accent)" stroke-width="1.5" stroke-linecap="round" /></svg>
        <svg v-else-if="steps.length && doneCount() === steps.length" class="plan-done" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M20 6 9 17l-5-5" /></svg>
        <span v-else class="todo" />
      </span>
      <span class="plan-title ticker">
        <Transition name="th-ticker"><span :key="open ? title : (current || title)" class="ticker-line">{{ displayTitle() }}</span></Transition>
      </span>
      <span v-if="elapsed" class="plan-timer" aria-label="Elapsed time">{{ elapsed }}</span>
      <span class="plan-count" data-test="plan-count">{{ stepCount() }}</span>
      <svg class="th-chevron plan-chev" :class="{ 'is-open': open }" width="16" height="16" viewBox="0 0 24 24" fill="none"
        stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m6 9 6 6 6-6" /></svg>
    </button>
    <button v-if="showComputer" class="plan-computer" :aria-label="t('Show Manus’s computer')"
      :title="t('Show Manus’s computer')" data-test="panel-open" @click="emit('open-computer')" />

    <p v-if="$slots.thumbnail && open" class="plan-open-title">{{ displayTitle() }}</p>
    <Transition :css="false" @enter="enter" @leave="leave">
      <ol v-show="open" class="plan-list">
        <li v-for="step in steps" :key="step.id" class="step" :class="['is-' + step.status]">
          <button type="button" class="step-row" :aria-expanded="!!expanded[step.id]" @click="toggleStep(step.id)">
            <span class="step-icon" aria-hidden="true">
              <!-- instant swap per reference -->
              <svg v-if="step.status === 'doing'" class="th-spin" width="16" height="16" viewBox="0 0 16 16" fill="none">
                <circle cx="8" cy="8" r="6.5" stroke="currentColor" stroke-opacity=".2" stroke-width="1.5" />
                <path d="M8 1.5a6.5 6.5 0 0 1 6.5 6.5" stroke="var(--th-accent)" stroke-width="1.5" stroke-linecap="round" />
              </svg>
              <span v-else-if="step.status === 'done'" class="check">
                <svg width="9" height="9" viewBox="0 0 10 10" fill="none" stroke="currentColor" stroke-width="1.6"
                  stroke-linecap="round" stroke-linejoin="round"><path d="M2 5.2l2 2L8 3" /></svg>
              </span>
              <span v-else class="todo" />
            </span>
            <span class="step-title">{{ step.title }}</span>
            <svg v-if="step.items && step.items.length" class="th-chevron step-chev" :class="{ 'is-open': expanded[step.id] }"
              width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5"
              stroke-linecap="round" aria-hidden="true"><path d="M4 6l4 4 4-4" /></svg>
          </button>

          <Transition :css="false" @enter="enter" @leave="leave">
            <div v-if="step.items && step.items.length && expanded[step.id]" class="step-body">
              <TransitionGroup name="th-item" tag="ul" class="items">
                <li v-for="(item, i) in step.items" :key="item.id" class="item"
                  :style="{ transitionDelay: (i * 40) + 'ms' }">
                  <p v-if="item.type === 'text'" class="narration">{{ item.text }}</p>
                  <ToolChip v-else :tool="item.tool" :verb="item.verb" :arg="item.arg" :step-id="step.id"
                    :tool-id="item.id" :selected="selectedToolId === item.id"
                    :running="step.status === 'doing' && i === step.items.length - 1"
                    @select="emit('select', $event)" />
                </li>
              </TransitionGroup>
            </div>
          </Transition>
        </li>
      </ol>
    </Transition>
  </section>
</template>

<style scoped>
.plan-computer{position:absolute;top:9px;left:12px;width:36px;height:30px;padding:0;border:0;border-radius:5px;background:transparent;z-index:1}
.plan-computer:hover{background:var(--a04)}
/* Live planner card (share page @1440x900): 776x62 at x=332, bg #fafafa, radius 22 22 0 0,
   1px top border, row 20px at padding 10px 16px, thumb 30x20 at x=349, 16px state icon at x=391, current-step title at x=415 (14/20),
   "Step 4/4" 13/18 #737373 at the right. The card tucks 20px under the composer below it. */
.plan { font-family: var(--th-font); color: var(--th-text); font-size: 14px; height: 62px; box-sizing: border-box;
  background: var(--card-gray); border: 1px solid var(--a06); border-bottom: 0; border-radius: 22px 22px 0 0;
  padding: 10px 16px 32px; box-shadow: 0 8px 16px rgba(0,0,0,.02); overflow: hidden; }
.plan.is-open { height: auto; max-height: 320px; padding-bottom: 12px; overflow: auto; }
.plan-header, .step-row {
  all: unset; box-sizing: border-box; display: flex; align-items: center; gap: 8px; width: 100%; cursor: pointer;
}
.plan-header { height: 20px; color: var(--th-text); font-weight: 400; font-size: 14px; line-height: 20px; gap: 8px; }
.plan-header:focus-visible, .step-row:focus-visible { outline: 2px solid var(--th-accent); outline-offset: 2px; border-radius: 6px; }
.plan-thumb-action { float: left; margin-right: 12px; }
.plan-thumb-action + .plan-header { width: calc(100% - 42px); margin-left: 42px; }
.plan-thumb-action + .plan-header .plan-count { margin-left: 16px; }
.plan-thumb-action ~ .plan-list { clear: both; }
.plan.has-thumb-action.is-open { padding-bottom: 32px; }
.has-thumb-action.is-open .plan-state, .has-thumb-action.is-open .plan-title { visibility: hidden; }
.plan-open-title { margin: 10px 0 0; color: var(--th-muted); line-height: 20px; }
.has-thumb-action .step-row { gap: 8px; padding: 4px 0; }
.has-thumb-action .step.is-done .step-title { color: var(--th-text); }
.has-thumb-action .check { background: none; color: var(--ok); }
.has-thumb-action .check svg { width: 14px; height: 14px; }
.plan-thumb { width: 30px; height: 20px; margin-right: 4px; flex: none; border-radius: 3px; background: var(--surface); border: 1px solid var(--a08); display: flex; flex-direction: column; justify-content: center; gap: 2px; padding: 0 3px; overflow: hidden; }
.plan-thumb i { display: block; height: 2px; border-radius: 1px; background: #d6d6d4; }
.plan-thumb i:first-child { width: 60%; background: #b9c6d8; }
.plan-thumb i:nth-child(2) { width: 85%; }
.plan-thumb i:last-child { width: 45%; }
.plan-done { color: var(--function-success, var(--ok)); }
.plan-chev { margin-left: -4px; }
.plan-state { width: 16px; height: 16px; display: inline-flex; align-items: center; justify-content: center; flex: none; color: var(--th-muted); }
.ticker { position: relative; flex: 1; min-width: 0; height: 20px; overflow: hidden; }
.ticker-line { position: absolute; inset: 0; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; line-height: 20px; }
.plan-timer { color: var(--th-muted); font-size: 12px; font-variant-numeric: tabular-nums; flex: none; }
.plan-count { font-size: 13px; line-height: 18px; color: var(--th-muted); font-variant-numeric: tabular-nums; flex: none; white-space: nowrap; }
.th-chevron { color: var(--th-muted); flex: none; transition: transform 300ms cubic-bezier(.4,0,.2,1); }
.th-chevron.is-open { transform: rotate(180deg); }
.plan-list, .items { list-style: none; margin: 0; padding: 0; }
.plan-list { margin-top: 8px; }
.step { position: relative; }
.step-row { min-height: 28px; padding: 4px 6px; border-radius: 8px; transition: background-color 150ms var(--ease-tw); }
.step-row:hover { background: var(--t04); }
.step.is-doing > .step-row { background: var(--ac06); }
.step.is-doing .step-title { color: var(--th-text); font-weight: 500; }
.step.is-done .step-title, .step.is-todo .step-title { color: var(--th-muted); }
.step-title { min-width: 0; flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.step-chev { color: var(--th-muted); flex: none; }
.step-icon { width: 17px; height: 17px; display: inline-flex; align-items: center; justify-content: center; flex: none; color: var(--th-muted); }
.check { width: 17px; height: 17px; border-radius: 50%; background: var(--t08); display: inline-flex; align-items: center; justify-content: center; color: var(--th-muted); }
.todo { width: 12px; height: 12px; border-radius: 50%; border: 1.5px solid rgba(133, 132, 129, 0.5); }
.step-body { padding: 2px 0 6px 31px; border-left: 1px dashed rgba(133, 132, 129, 0.35); margin-left: 14px; }
.item { padding: 3px 0; }
.narration { margin: 0; color: var(--th-text); font-size: 14px; line-height: 22px; }
</style>
