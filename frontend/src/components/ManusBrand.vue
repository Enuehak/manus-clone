<script setup>
import logo from '../assets/brand-mark.svg?raw'
import wordmark from '../assets/brand-word.svg?raw'

defineProps({ word: Boolean })
</script>

<template>
  <span v-if="word" class="brand brand--word" role="img" aria-label="OpenBot" v-html="wordmark" />
  <span v-else class="brand brand--logo" aria-hidden="true" v-html="logo" />
</template>

<style scoped>
.brand{display:inline-flex;align-items:center;justify-content:center;flex:none}
.brand--logo{width:24px;height:24px}
.brand--logo :deep(svg){display:block;width:100%;height:100%}
.brand--word :deep(svg){display:block}
</style>
