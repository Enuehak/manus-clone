import { reactive, shallowRef } from 'vue'
import { go, route } from '../router.js'
import { t } from '../lib/i18n.js'

export const workspace = reactive({ projects: [], error: '' })
export const modal = shallowRef(null)
export const showSearch = () => { modal.value = { kind: 'search' } }

export async function api(path, method = 'GET', body) {
  const response = await fetch('/api/v1/' + path, {
    method,
    ...(body === undefined ? {} : { headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }),
  })
  if (!response.ok) {
    const error = new Error(t('Could not complete this action'))
    error.status = response.status
    throw error
  }
  return response.status === 204 ? null : response.json()
}

let projectRequest = 0
export async function loadProjects() {
  const request = ++projectRequest
  const projects = await api('projects')
  if (request === projectRequest) workspace.projects = projects
}

export const projectUrl = id => '/project/' + id
export const taskUrl = id => '/task/' + id
export const openTaskLink = id => go(taskUrl(id))

export async function saveProject(project, name) {
  const result = project
    ? await api('projects/' + project.id, 'PATCH', { name })
    : await api('projects', 'POST', { name })
  await loadProjects()
  if (!project) go(projectUrl(result.id))
}

export async function removeProject(project) {
  await api('projects/' + project.id, 'DELETE')
  await loadProjects()
  if (route.value.name === 'project' && route.value.id === project.id) go('/')
}
