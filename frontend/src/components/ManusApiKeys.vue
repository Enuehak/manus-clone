<script setup>
import { ref } from 'vue'

const token = ref(''), name = ref(''), keys = ref([]), issued = ref(''), error = ref(''), busy = ref(false)
const canManage = ref(false)
const path = '/api/manus-v2/keys'

async function request(method, id = '') {
  busy.value = true
  error.value = ''
  issued.value = ''
  try {
    const headers = { 'content-type': 'application/json' }
    if (token.value) headers.authorization = `Bearer ${token.value}`
    const response = await fetch(path + (id ? '/' + encodeURIComponent(id) : ''), {
      method, headers, body: method === 'POST' ? JSON.stringify({ name: name.value.trim() }) : undefined
    })
    const result = await response.json()
    if (!response.ok) throw new Error(result.error?.message || 'Could not manage API keys')
    canManage.value = true
    if (method === 'GET') keys.value = result.data
    if (method === 'POST') {
      issued.value = result.key
      keys.value.push(result.api_key)
      name.value = ''
    }
    if (method === 'DELETE') keys.value = keys.value.filter(key => key.id !== id)
  } catch (e) {
    error.value = e.message
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <div class="api-keys">
    <h3>Manus API v2 keys</h3>
    <label>App token (if not already signed in)
      <input v-model="token" type="password" autocomplete="off">
    </label>
    <button type="button" :disabled="busy" @click="request('GET')">Show API keys</button>
    <ul v-if="canManage">
      <li v-for="key in keys" :key="key.id">
        {{ key.name }} <button type="button" :disabled="busy" @click="request('DELETE', key.id)">Revoke</button>
      </li>
    </ul>
    <label>Key name <input v-model="name" maxlength="100" autocomplete="off"></label>
    <button type="button" :disabled="busy || !name.trim()" @click="request('POST')">Create API key</button>
    <p v-if="issued" role="status">Copy this key now. It will not be shown again.
      <input :value="issued" type="text" autocomplete="off" aria-label="New Manus API key" readonly>
    </p>
    <p v-if="error" role="alert">{{ error }}</p>
  </div>
</template>

<style scoped>
.api-keys{display:flex;flex-direction:column;gap:10px;border-top:1px solid var(--border)}
h3{font-size:14px}
label{display:flex;flex-direction:column;gap:6px;font-size:14px}
input,button{border:1px solid var(--border);border-radius:10px;padding:8px 10px;font:inherit;background:var(--card)}
button{align-self:flex-start}
p{overflow-wrap:anywhere}
</style>
