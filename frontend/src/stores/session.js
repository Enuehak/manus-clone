// Global reactive store: tasks list + per-session agent state reduced from WS events.
// Event/field names reconciled 2026-12-07 against backend/app/agent/loop.py + events.py:
//   status_update.agent_status, message.{role,content,attachments?}, thinking.{step_id,text,mode?,subagent_id?,depth?,detail?},
//   title.title, model_selected.{model,model_id?,provider?,key_last4?},
//   plan.steps[{id,description,status:pending|running|completed|failed,result?}], step.{id,description,status,result?},
//   tool.{tool_call_id,name,function,args,brief,step_id,subagent_id?,status:calling|called,content?,duration_ms?},
//   subagent.{subagent_id,parent_tool_call_id,step_id,task,status:running|completed|failed,result?},
//   browser_frame.{tool_call_id,step_id,subagent_id,url,title,image} (ephemeral),
//   preview.{tool_call_id,step_id,port,mode,url,proxy_url?,route_error?},
//   model_choices.{model_id,provider,key_last4,models,recommended,tiers?,default_model}, model_tiers.{model_id,provider,key_last4,tiers},
//   wait {}, done {}, error.error, every persisted data has event_id "<ms>-<seq>", ts_ms.
import { reactive } from 'vue'
import { connect, demo } from './ws.js'
import { prefs } from './prefs.js'
import { maskSecrets } from '../lib/secretMask.js'
import { api, taskUrl } from './workspace.js'
import { go, route } from '../router.js'
const newState=(id,title='New task')=>({id,title,status:'pending',events:[],plan:[],tools:{},stepItems:{},stepTimes:{},thinking:'',
  subagents:{},model:null,modelId:null,tiers:null,takeover:false,takeoverReason:null,
  startedAt:null,endedAt:null,conn:'idle',seen:new Set(),addressed:new Set(),demo:false})
// The reducer is exported so a read-only share view can rebuild a task's state locally from the
// persisted event log (same field names, same folding) without a websocket or the task list.
export {newState}
export const store=reactive({tasks:[],current:null,models:JSON.parse(localStorage.getItem('models')||'[]')})
let client=null
let taskRequest=0
export async function loadTasks(){
  if(isDemo())return
  const request=++taskRequest
  const tasks=await api('sessions')
  if(request===taskRequest)store.tasks=tasks
}
export async function editTask(task, changes){
  const updated=await api('sessions/'+task.id,'PATCH',changes)
  const row=store.tasks.find(t=>t.id===updated.id)
  if(row)Object.assign(row,updated)
  if(store.current?.id===updated.id && updated.manual_title){
    store.current.title=updated.title;store.current.manualTitle=true
  }
  await loadTasks()
}
export async function deleteTask(task){
  await api('sessions/'+task.id,'DELETE')
  store.tasks=store.tasks.filter(t=>t.id!==task.id)
  if(store.current?.id===task.id){client?.close();store.current=null}
  if(route.value.name==='task'&&route.value.id===task.id)go('/')
  await loadTasks()
}
const items=(s,sid)=>(s.stepItems[sid??'_']??=[])
// A worker's thinking / tool rows live under the sub-agent that made them (session.subagents[sub_id].items),
// not in the main step list; the spawn chip renders them nested (ChatColumn -> SubagentGroup).
const worker=(s,id,seed={})=>(s.subagents[id]??={subagent_id:id,parent_tool_call_id:null,step_id:null,task:'',status:'running',items:[],...seed})
export function apply(s,ev,d){
  if(d.event_id){if(s.seen.has(d.event_id))return;s.seen.add(d.event_id)}
  const ts=d.ts_ms||(d.timestamp?d.timestamp*1000:Date.now())
  if(ev==='message'&&d.role==='user'){ // replace optimistic local echo
    const i=s.events.findIndex(e=>e.local&&e.event==='message'&&e.data.role==='user');if(i>=0)s.events.splice(i,1)}
  if(ev==='browser_frame'){const t=s.tools[d.tool_call_id];if(t){s.tools[d.tool_call_id]={...t,frame:d.image,frame_url:d.url,frame_title:d.title};const e=s.events.find(e=>e.event==='tool'&&e.data.tool_call_id===d.tool_call_id);if(e)e.data=s.tools[d.tool_call_id]}return} // ephemeral live screenshot, not stored as an event
  // `fresh`: an assistant message that arrived live (not a replay of the log) is revealed progressively by the chat
  const fresh=ev==='message'&&d.role!=='user'&&!s.demo&&Math.abs(Date.now()-ts)<5000
  if(ev!=='tool'||d.status==='calling'||!s.tools[d.tool_call_id]) s.events.push({event:ev,type:ev,data:d,ts,...(fresh?{fresh:true}:{})})
  switch(ev){
    case 'title':if(d.manual||!s.manualTitle){s.title=d.title;s.manualTitle=!!d.manual}break
    case 'plan':s.plan=(d.steps||[]).map(x=>({...x}));break
    case 'step':{const st=s.plan.find(p=>p.id===d.id);if(st)Object.assign(st,d);else s.plan.push({...d})
      const tm=(s.stepTimes[d.id]??={start:null,end:null})   // when the step ran: the thought block's elapsed time
      if(d.status==='running'){tm.start=ts;tm.end=null}else if(d.status==='completed'||d.status==='failed'){tm.start??=ts;tm.end=ts}
      break}
    case 'model_selected':{
      // follows a pasted API key: {model, model_id, provider, key_last4}; a plain run start sends {model} only.
      s.model={model:d.model||s.model?.model||'',model_id:d.model_id||s.model?.model_id||null,
               provider:d.provider||(d.model_id?s.model?.provider:null)||null,key_last4:d.key_last4||null}
      if(d.model_id)s.modelId=d.model_id
      break}
    // model picker (API_CONTRACT "model picker"): model_choices follows a registered key; model_tiers is the
    // placement stored for that key ({fast,balanced,deep} -> model id), also replayed after a reload.
    case 'model_tiers':s.tiers={model_id:d.model_id,provider:d.provider||null,key_last4:d.key_last4||null,tiers:{...(d.tiers||{})}};break
    case 'subagent':{const w=worker(s,d.subagent_id,{parent_tool_call_id:d.parent_tool_call_id,step_id:d.step_id,task:d.task})
      Object.assign(w,{step_id:d.step_id??w.step_id,task:d.task||w.task,status:d.status||w.status})
      if(d.result!=null)w.result=d.result
      break}
    case 'thinking':{
      if(d.subagent_id){if(d.text)worker(s,d.subagent_id).items.push({id:'th-'+d.event_id,type:'text',text:d.text});break}
      // `retry` marks a recovery (different approach, replanning, alternate model): shown as a timeline note
      s.thinking=d.text||'';if(d.text)items(s,d.step_id).push({id:'th-'+d.event_id,type:'text',text:d.text,ts,retry:!!d.retry,detail:d.detail||'',depth:d.depth||''});break}
    case 'tool':{const seen=s.tools[d.tool_call_id],prev=d.status==='calling'&&seen?.status==='called'?null:seen // a later run reuses the id: start clean
      s.tools[d.tool_call_id]={...prev,...d,started_ms:prev?.started_ms??ts,ended_ms:d.status==='called'?ts:null}
      if(!seen){if(d.subagent_id)worker(s,d.subagent_id).items.push({id:d.tool_call_id,type:'tool'});else items(s,d.step_id).push({id:d.tool_call_id,type:'tool'})}
      // keep the event in s.events pointing at merged data so ComputerPanel sees the result
      const e=s.events.findLast(e=>e.event==='tool'&&e.data.tool_call_id===d.tool_call_id);if(e)e.data=s.tools[d.tool_call_id];break} // last: call ids restart with every run
    case 'agent_activity':if(d.kind==='takeover'){s.takeover=true;s.takeoverReason=d.reason}break
    case 'status_update':{const a=d.agent_status;if(a)s.status=a
      if(a&&a!=='waiting'){s.takeover=false;s.takeoverReason=null}
      if(a==='running'&&(!s.startedAt||s.endedAt)){s.startedAt=ts;s.endedAt=null}
      if(a&&a!=='running'&&s.startedAt&&!s.endedAt)s.endedAt=ts;break}
    case 'wait':s.status='waiting';break
    case 'done':s.thinking='';if(!s.endedAt)s.endedAt=ts;break
    case 'error':s.status=d.transport?s.status:'error';break
  }
}
const isDemo=()=>new URLSearchParams(location.search).has('demo')
export function openTask(id){
  client?.close()
  const meta=store.tasks.find(t=>t.id===id)
  store.current=newState(id,meta?.title)
  const s=store.current
  s.manualTitle=!!meta?.manual_title
  s.demo=isDemo()
  const on=(e,d)=>{
    // the fixture carries the recorded user message: it replaces the optimistic echo of the typed prompt
    if(s.demo&&e==='message'&&d.role==='user'){
      const i=s.events.findIndex(x=>x.local&&x.event==='message')
      if(i>=0)s.events.splice(i,1)
    }
    apply(s,e,d)
    if(store.current!==s)return
    const row=store.tasks.find(t=>t.id===id)
    if(row&&e==='title'){row.title=s.title;row.manual_title=s.manualTitle}
    if(row&&['status_update','wait','error'].includes(e))row.status=s.status
  }
  client=s.demo?demo(on):connect(id,on,st=>{
    s.conn=st
    if(st==='missing')s.events=s.events.filter(e=>!e.local)
  })
}
function localEcho(text){store.current.events.push({event:'message',type:'message',local:true,data:{role:'user',content:text},ts:Date.now()})}
// after a key is registered the session has its own model_id (API_CONTRACT §"chat API keys"); send it back
const modelArg=()=>store.current?.modelId||null
const shortTitle=text=>Array.from(text).slice(0,60).join('')
export function startTask(text, existingId){
  const id=existingId||(crypto.randomUUID?.()||String(Date.now()))
  const shown=maskSecrets(text)
  openTask(id);store.current.title=shortTitle(shown);store.current.status='running';store.current.startedAt=Date.now()
  localEcho(shown);client?.chat(text, [], prefs.thinking, null) // queued until the server answers `joined`
  return id
}
export async function startProjectTask(text, project){
  const task=await api('sessions','POST',{title:shortTitle(maskSecrets(text)),project_id:project.id})
  go(taskUrl(startTask(text,task.id)))
}
export const sendMessage=t=>{if(!store.current||store.current.conn==='missing')return;localEcho(maskSecrets(t));client?.chat(t, [], prefs.thinking, modelArg())}
export const stopTask=()=>client?.stop()
// Regenerate: the last request again. The server keeps one linear log, so this is a new turn (no branch).
export function lastUserText(){
  const ev=[...(store.current?.events||[])].reverse().find(e=>e.event==='message'&&e.data?.role==='user')
  return ev?.data?.content??ev?.data?.text??''
}
export const regenerate=()=>{const t=lastUserText();if(t&&store.current?.status!=='running')sendMessage(t)}
export function addModel(m){store.models.push(m);localStorage.setItem('models',JSON.stringify(store.models))}
