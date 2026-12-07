// Maps a backend `tool` event (see frontend/API_CONTRACT.md tool table) to ToolChip props.
// Verbs mirror the live site's action labels ("Executing command", "Creating file", "Browsing"...).
export function toolChip(t={}){
  const f=t.function||'', a=t.args||{}
  if(f==='shell_exec'||t.name==='shell') return {tool:'terminal',verb:'Executing command',arg:a.command||''}
  if(f==='code_exec'||t.name==='code') return {tool:'terminal',verb:'Running code',arg:(a.language?a.language+': ':'')+String(a.code||'').split('\n')[0]}
  if(f==='file_write') return {tool:'editor',verb:'Creating file',arg:a.path||a.file||''}
  if(f==='file_read') return {tool:'editor',verb:'Reading file',arg:a.path||a.file||''}
  if(t.name==='file') return {tool:'editor',verb:'Editing file',arg:a.path||''}
  if(f==='web_search'||t.name==='search') return {tool:'search',verb:'Searching',arg:a.query||''}
  if(f==='generate_image'||t.name==='image') return {tool:'image',verb:'Creating image',arg:a.title||a.prompt||''}
  if(f==='create_slides_doc'||t.name==='deck') return {tool:'image',verb:a.kind==='doc'?'Writing document':'Building slides',arg:a.title||''}
  if(f==='web_fetch'||t.name==='fetch') return {tool:'browser',verb:'Fetching',arg:a.url||''}
  if(f==='browser_navigate') return {tool:'browser',verb:'Browsing',arg:a.url||''}
  if(f==='browser_click') return {tool:'browser',verb:'Clicking',arg:a.selector||a.text||''}
  if(f==='browser_type') return {tool:'browser',verb:'Typing',arg:a.text||''}
  if(f==='browser_extract') return {tool:'browser',verb:'Reading page',arg:a.url||''}
  if(f==='browser_screenshot') return {tool:'browser',verb:'Viewing page',arg:a.url||''}
  if(t.name==='browser') return {tool:'browser',verb:'Browsing',arg:a.url||''}
  if(f==='chaehomdan'||t.name==='chaehomdan') return {tool:'search',verb:'Checking campaign rules',arg:a.campaign||a.platform||''}
  if(t.name==='preview') return {tool:'browser',verb:'Exposing port',arg:String(a.port||'')}
  if(t.name==='subagent') return {tool:'other',verb:'Running sub-tasks',arg:''}
  if(t.name==='schedule') return {tool:'other',verb:'Scheduling task',arg:a.prompt||''}
  return {tool:'other',verb:'Using tool',arg:f||t.name||''}  // not the brief: it repeats the thought line above
}
