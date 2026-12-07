// Readable labels for what the agent is doing. Nothing raw (JSON, `URL: https://…?q=…`, internal status
// strings) is shown as a title: every title is derived here and the raw value stays in the card's detail.
import { isKo, t } from './i18n.js'

const HANGUL = /[\u3131-\u318e\uac00-\ud7a3]/
export const hasHangul = s => HANGUL.test(String(s || ''))
// Korean wording applies when the UI is Korean or the request itself was written in Korean.
export const wantsKo = requestText => isKo.value || hasHangul(requestText)

export const host = u => { try { return new URL(u).hostname.replace(/^www\./, '') } catch { return '' } }
const clip = (s, n = 48) => { const a = Array.from(String(s || '').replace(/\s+/g, ' ').trim()); return a.length > n ? a.slice(0, n).join('') + '…' : a.join('') }
const base = p => String(p || '').split(/[\\/]/).filter(Boolean).pop() || ''

// A search-engine results URL -> the query the user would recognise.
const SEARCH_HOST = /(^|\.)(google\.[a-z.]+|bing\.com|duckduckgo\.com|search\.naver\.com|search\.daum\.net|search\.yahoo\.com|yandex\.[a-z]+|baidu\.com)$/
export function searchQuery(url) {
  try {
    const u = new URL(url)
    if (!SEARCH_HOST.test(u.hostname)) return ''
    return (u.searchParams.get('q') || u.searchParams.get('query') || u.searchParams.get('p') || u.searchParams.get('wd') || u.searchParams.get('text') || '').trim()
  } catch { return '' }
}

// Status phrases the server emits (backend/app/agent/loop.py). Keys are the exact server strings.
const STATUS_KO = {
  'Thinking': '생각하는 중',
  'Understanding what you need': '요청을 이해하는 중',
  'Skipping straight to the work': '바로 작업을 시작하는 중',
  'Reviewing the plan': '계획을 검토하는 중',
  'Thinking about the approach': '접근 방법을 고민하는 중',
  'Fixing my reply format': '응답 형식을 바로잡는 중',
  'Trying a different approach': '다른 방법으로 다시 시도하는 중',
  'Correcting unverified work': '검증되지 않은 결과를 고치는 중',
  'Replanning from observed progress': '진행 상황에 맞춰 계획을 다시 세우는 중',
  'Switching to the alternate configured model': '다른 모델로 전환하는 중',
  'Checking the existing result': '기존 결과를 확인하는 중',
  'Wrapping up': '마무리하는 중',
  'Writing the file': '파일을 작성하는 중',
  'Checking the file': '파일을 확인하는 중',
  'Working on sub-task': '하위 작업을 진행하는 중',
  'Sub-task done': '하위 작업 완료',
  'Run scripted tools': '준비된 도구 실행',
  'inspect first, then act': '먼저 살펴본 뒤 실행합니다',
  'Plan ready.': '계획을 세웠어요.',
  'Done.': '완료했어요.',
}
const TOOL_KO = {
  shell_exec: '명령 실행', code_exec: '코드 실행', file_write: '파일 작성', file_read: '파일 읽기',
  web_search: '웹 검색', web_fetch: '페이지 가져오기', browser_navigate: '페이지 열기', browser_click: '클릭',
  browser_type: '입력', browser_extract: '페이지 읽기', browser_screenshot: '화면 확인', generate_image: '이미지 생성',
  create_slides_doc: '문서 작성', preview_port: '미리보기 열기', spawn_subagents: '하위 작업 실행',
  schedule_task: '작업 예약', step_complete: '단계 마무리', message_notify: '안내', message_ask_user: '질문',
}

// `URL: https://www.google.com/search?q=…`, bare URLs and stray JSON -> a sentence a person would write.
function readable(text, ko) {
  let s = String(text ?? '').trim()
  if (!s) return ''
  if (/^[[{]/.test(s)) {
    try {
      const o = JSON.parse(s)
      const pick = o && typeof o === 'object' && (o.text || o.message || o.thought || o.description || o.result || o.title || o.query || o.url)
      s = pick ? String(pick) : ''
    } catch { s = s.replace(/[{}[\]"]/g, ' ').replace(/\s+/g, ' ').trim() }
    if (!s) return ko ? '작업 진행 중' : 'Working'
  }
  const m = s.match(/^(?:URL|Url|url|Navigating to|Opening|Open|Visit(?:ing)?|Browsing|Fetching)?\s*[:：]?\s*(https?:\/\/\S+)\s*$/)
  if (m) {
    const q = searchQuery(m[1])
    if (q) return ko ? `"${clip(q)}" 검색` : `Search "${clip(q)}"`
    const h = host(m[1])
    if (h) return ko ? `${h} 열기` : `Open ${h}`
  }
  // a sentence with an embedded long URL keeps the sentence and names the site instead of the address
  return s.replace(/https?:\/\/[^\s)]+/g, u => { const q = searchQuery(u); return q ? `"${clip(q)}"` : (host(u) || u) })
}

// Server status / step / thinking text for display.
export function statusText(text, ko = isKo.value) {
  const s = String(text ?? '').trim()
  if (!s) return ''
  if (ko) {
    if (STATUS_KO[s]) return STATUS_KO[s]
    const run = s.match(/^Running ([a-z_]+)$/)
    if (run) return (TOOL_KO[run[1]] || run[1]) + ' 중'
  }
  return readable(s, ko)
}

const ICON_OF = f => /^shell|^code/.test(f) ? 'terminal' : /^file/.test(f) ? 'editor' : /search/.test(f) ? 'search'
  : /image|slides/.test(f) ? 'image' : /browser|fetch|preview/.test(f) ? 'browser' : /subagent|spawn/.test(f) ? 'agents'
  : /schedule/.test(f) ? 'clock' : 'other'

// Same rule the runner uses to start recovery: an error field or a non-zero exit code (also per console entry).
const bad = c => c != null && c !== 0
export const toolFailed = c => !!c && typeof c === 'object' &&
  (!!c.error || bad(c.exit_code) || (Array.isArray(c.console) && c.console.some(x => x && typeof x === 'object' && bad(x.exit_code))))

// Tool event -> { icon, title, detail }. `title` is tense-aware (running / finished / failed).
export function toolCard(tool = {}, ko = isKo.value) {
  const f = String(tool.function || tool.name || ''), a = tool.args || {}
  const done = tool.status === 'called', failed = done && toolFailed(tool.content)
  const q = s => `"${clip(s)}"`
  // English keeps one verb per tool (the live site's labels); the card's state icon carries done / failed.
  const pick = (run, ok, bad) => !ko ? run : failed ? bad : done ? ok : run
  let title = '', detail = '', arg = ''
  const url = a.url || tool.content?.url || ''
  const sq = searchQuery(url)
  if (f === 'web_search' || tool.name === 'search') {
    title = ko ? pick(`${q(a.query)} 검색 중`, `${q(a.query)} 검색 완료`, `${q(a.query)} 검색 실패`)
      : pick(`Searching ${q(a.query)}`, `Searched ${q(a.query)}`, `Search failed: ${q(a.query)}`)
    detail = a.query || ''
  } else if (/^browser_navigate$|^web_fetch$/.test(f) || ((tool.name === 'browser' || tool.name === 'fetch') && url)) {
    if (sq) title = ko ? pick(`${q(sq)} 검색 중`, `${q(sq)} 검색 완료`, `${q(sq)} 검색 실패`)
      : pick(`Searching ${q(sq)}`, `Searched ${q(sq)}`, `Search failed: ${q(sq)}`)
    else { const h = host(url) || clip(url, 32)
      title = ko ? pick(`${h} 여는 중`, `${h} 확인 완료`, `${h} 열기 실패`) : pick(`Opening ${h}`, `Opened ${h}`, `Could not open ${h}`) }
    detail = url
  } else if (f === 'shell_exec' || tool.name === 'shell') {
    title = ko ? pick('명령 실행 중', '명령 실행 완료', '명령 실행 실패') : pick('Executing command', '', '')
    detail = a.command || ''; arg = clip(String(a.command || '').split('\n')[0], 60)
  } else if (f === 'code_exec' || tool.name === 'code') {
    const lang = a.language ? a.language + ' ' : ''
    title = ko ? pick(`${lang}코드 실행 중`, `${lang}코드 실행 완료`, `${lang}코드 실행 실패`) : pick(`Running ${lang}code`, '', '')
    detail = a.code || ''; arg = clip(String(a.code || '').split('\n')[0], 60)
  } else if (f === 'file_write') {
    const n = base(a.path || a.file)
    title = ko ? pick(`${n} 작성 중`, `${n} 작성 완료`, `${n} 작성 실패`) : pick(`Creating file ${n}`, '', '')
    detail = a.path || a.file || ''
  } else if (f === 'file_read' || tool.name === 'file') {
    const n = base(a.path || a.file)
    title = ko ? pick(`${n} 읽는 중`, `${n} 읽기 완료`, `${n} 읽기 실패`) : pick(`Reading file ${n}`, '', '')
    detail = a.path || a.file || ''
  } else if (f === 'generate_image') {
    const n = clip(a.title || a.prompt, 32)
    title = ko ? pick(`이미지 만드는 중: ${n}`, `이미지 생성 완료: ${n}`, `이미지 생성 실패: ${n}`) : pick(`Creating image: ${n}`, `Created image: ${n}`, `Image failed: ${n}`)
    detail = a.prompt || ''
  } else if (f === 'create_slides_doc') {
    const n = clip(a.title, 32), doc = a.kind === 'doc'
    title = ko ? pick(`${doc ? '문서' : '슬라이드'} 만드는 중: ${n}`, `${doc ? '문서' : '슬라이드'} 완성: ${n}`, `${doc ? '문서' : '슬라이드'} 만들기 실패: ${n}`)
      : pick(`${doc ? 'Writing document' : 'Building slides'}: ${n}`, `${doc ? 'Document' : 'Slides'} ready: ${n}`, `${doc ? 'Document' : 'Slides'} failed: ${n}`)
  } else if (f === 'browser_click') {
    title = ko ? pick('페이지에서 클릭하는 중', '클릭 완료', '클릭 실패') : pick('Clicking on the page', 'Clicked', 'Click failed')
    detail = a.selector || a.text || ''
  } else if (f === 'browser_type') {
    title = ko ? pick('페이지에 입력하는 중', '입력 완료', '입력 실패') : pick('Typing on the page', 'Typed', 'Typing failed')
    detail = a.text || ''
  } else if (f === 'browser_extract' || f === 'browser_screenshot' || tool.name === 'browser') {
    title = ko ? pick('페이지 내용을 읽는 중', '페이지 확인 완료', '페이지 읽기 실패') : pick('Reading the page', 'Read the page', 'Could not read the page')
    detail = url || a.selector || ''
  } else if (/preview/.test(f)) {
    title = ko ? pick(`미리보기 여는 중 (포트 ${a.port || ''})`, `미리보기 준비 완료 (포트 ${a.port || ''})`, '미리보기 열기 실패') : pick(`Opening preview on port ${a.port || ''}`, `Preview ready on port ${a.port || ''}`, 'Preview failed')
  } else if (/subagent|spawn/.test(f)) {
    const n = (a.tasks || []).length
    title = ko ? pick(`하위 작업 ${n}개 실행 중`, `하위 작업 ${n}개 완료`, '하위 작업 실패') : pick(`Running ${n} sub-tasks`, `Finished ${n} sub-tasks`, 'Sub-tasks failed')
  } else if (/schedule/.test(f)) {
    title = ko ? pick('작업 예약 중', '작업 예약 완료', '작업 예약 실패') : pick('Scheduling a task', 'Scheduled a task', 'Scheduling failed')
    detail = a.prompt || ''
  } else {
    const name = (ko && TOOL_KO[f]) || statusText(tool.brief, ko) || f.replace(/_/g, ' ') || t('Using tool')
    title = ko ? pick(`${name} 중`, `${name} 완료`, `${name} 실패`) : name
  }
  return { icon: ICON_OF(f), title, arg, detail: String(detail || ''), failed, done }
}

// 850 -> "0.9s", 4200 -> "4s", 75000 -> "1m 15s" (Korean: 초 / 분).
export function fmtDuration(ms, ko = isKo.value) {
  if (ms == null || !isFinite(ms)) return ''
  if (ms < 950) return ko ? `${(Math.max(ms, 100) / 1000).toFixed(1)}초` : `${(Math.max(ms, 100) / 1000).toFixed(1)}s`
  const s = Math.round(ms / 1000), m = Math.floor(s / 60), r = s % 60
  if (!m) return ko ? `${s}초` : `${s}s`
  return ko ? `${m}분 ${r}초` : `${m}m ${r}s`
}

// The one-line "what is happening right now", from the latest event that says so.
export function liveStatus(s, ko = isKo.value) {
  if (!s) return ''
  if (s.conn === 'closed' || s.conn === 'error') return ko ? '연결이 끊겨 다시 연결하는 중' : 'Connection lost — reconnecting'
  for (let i = s.events.length - 1; i >= 0; i--) {
    const e = s.events[i], d = e.data || {}
    if (e.event === 'tool' && !d.subagent_id) {
      if (d.status === 'calling') return toolCard(d, ko).title
      return ko ? '결과를 살펴보는 중' : 'Reading the result'
    }
    if (e.event === 'thinking' && d.text) return statusText(d.text, ko)
    if (e.event === 'subagent' && d.status === 'running') return ko ? '하위 작업을 진행하는 중' : 'Working on sub-tasks'
    if (e.event === 'step' && d.status === 'running') return statusText(d.description, ko)
    if (e.event === 'plan') return ko ? '계획을 세웠어요, 첫 단계를 시작하는 중' : 'Plan ready — starting the first step'
    if (e.event === 'sandbox') return ko ? '작업 환경을 준비하는 중' : 'Preparing the workspace'
    if (e.event === 'model_selected') return ko ? '모델에 연결하는 중' : 'Connecting to the model'
    if (e.event === 'message' && d.role === 'user') return ko ? '요청을 보내는 중' : 'Sending your request'
  }
  return ko ? '생각하는 중' : 'Thinking'
}
