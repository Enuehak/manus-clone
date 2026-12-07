import { reactive, ref } from 'vue'
import { setLanguage } from './i18n.js'

export const settingsView = ref('')
export const preferences = reactive({ name: '', nickname: '', theme: 'system', language: 'system', computer_use: true })
export const settingsApi = '/api/v1/settings'
const dark = matchMedia('(prefers-color-scheme: dark)')

export async function api(path, method = 'GET', data) {
  const response = await fetch(path, {
    method,
    headers: data === undefined ? undefined : { 'content-type': 'application/json' },
    body: data === undefined ? undefined : JSON.stringify(data),
  })
  if (!response.ok) throw new Error('HTTP ' + response.status)
  return response.json()
}

function applyTheme() {
  document.documentElement.dataset.theme = preferences.theme === 'system' ? (dark.matches ? 'dark' : 'light') : preferences.theme
}
dark.addEventListener('change', applyTheme)
applyTheme()

function applyPreferences(value) {
  Object.assign(preferences, value)
  setLanguage(preferences.language)
  applyTheme()
}

export const loadPreferences = async () => applyPreferences(await api(settingsApi))
export const savePreferences = async data => applyPreferences(await api(settingsApi, 'PATCH', data))
export const openSettings = (view = 'settings') => { settingsView.value = view }
