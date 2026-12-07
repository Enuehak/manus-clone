// WS client for /api/v1/ws/chat (protocol v2, see frontend/API_CONTRACT.md + backend/app/main.py).
// Server frames: joined | ack | event {event,data} | stream_end | stopped | left | ping | error.
// Outgoing frames are queued until the server answers `joined`, so a chat sent right after
// opening a task is never dropped (replaces the old 300 ms setTimeout race).
import fixture from '../demo/share-fixture.json'

export function connect(sessionId, onEvent, onState){
  const proto = location.protocol==='https:'?'wss':'ws'
  let ws, lastId=null, closed=false, retry=500, joined=false, missing=false
  const queue=[]
  const flush=()=>{while(joined&&ws?.readyState===1&&queue.length)ws.send(JSON.stringify(queue.shift()))}
  const send=f=>{if(missing)return false;queue.push(f);flush();return true}
  const open=()=>{
    joined=false
    ws=new WebSocket(`${proto}://${location.host}/api/v1/ws/chat`)
    ws.onopen=()=>{retry=500;onState?.('open');ws.send(JSON.stringify({id:'j'+Date.now(),version:2,type:'join_session',session_id:sessionId,last_event_id:lastId}))}
    ws.onmessage=e=>{let f;try{f=JSON.parse(e.data)}catch{return}
      if(f.type==='event'){ if(f.data?.event_id&&!String(f.data.event_id).endsWith('.e')) lastId=f.data.event_id; onEvent(f.event,f.data||{}) }
      else if(f.type==='joined'){joined=true;onState?.('joined');flush()}
      else if(f.type==='error'){
        if(f.code===404){missing=true;queue.length=0;onState?.('missing');ws.close()}
        else onEvent('error',{error:f.error||'Connection error',code:f.code,transport:true})
      }
      else if(f.type==='stream_end'){onState?.('idle')}
    }
    ws.onclose=ev=>{joined=false;if(missing)return;onState?.(ev.code===4001?'unauthorized':'closed');if(!closed&&ev.code!==4001)setTimeout(open,retry=Math.min(retry*2,8000))}
    ws.onerror=()=>onState?.('error')
  }
  open()
  return {
    // modelId: the session's own model after a key was registered in chat (API_CONTRACT §chat API keys);
    // omitted for a fresh task, which then uses the model picker's choice (localStorage.model_id).
    // extra: {attachments:[{id}], disabled_tools:[...]} (an array is taken as the attachments, as before)
    chat:(text,extra=[],thinkingMode,modelId)=>{const x=Array.isArray(extra)?{attachments:extra}:(extra||{})
      return send({id:'c'+Date.now(),version:2,type:'chat',session_id:sessionId,message:text,model_id:modelId||localStorage.getItem('model_id')||'builtin',thinking_mode:thinkingMode||'fast',last_event_id:lastId,attachments:x.attachments||[],...(x.disabled_tools?.length?{disabled_tools:x.disabled_tools}:{})})},
    stop:()=>send({id:'s'+Date.now(),version:2,type:'stop_session',session_id:sessionId}),
    close:()=>{closed=true;try{ws?.readyState===1&&ws.send(JSON.stringify({type:'leave_session',session_id:sessionId}))}catch{};ws?.close()} }
}

// Offline demo stream (?demo=1): replays qa/share-fixture.json, the public share page's own event
// stream (same task text, plan, file cards and chart images), reshaped into this clone's v2 event
// frames. Timestamps are the real recording's, so the date stamp and elapsed time read correctly;
// `?speed=<n>` divides the 451 s recording (default 45 -> ~10 s of replay).
export function demo(onEvent, opts = {}){
  const SPEED = +(opts.speed ?? new URLSearchParams(location.search).get('speed') ?? 45)
  const t0 = Date.parse(fixture.source.created_at)
  const timers = []
  const stop = () => { while (timers.length) clearTimeout(timers.pop()) }
  const pause = () => { paused = true; stop() }
  let paused = false, resumed = false
  const play = (from = 0) => {
    stop(); paused = false
    fixture.events.forEach(({ event, data, t_ms }, i) => {
      if (t_ms < from) return
      const t = Math.min(11000, t_ms / SPEED)
      timers.push(setTimeout(() => onEvent(event, { ...data, event_id: `fx-${t_ms}-${i}`, ts_ms: t0 + t_ms }), t))
    })
  }
  play()
  return {
    chat(){ /* the fixture's user message is already part of the recording */ },
    stop(){ pause(); onEvent('done', { event_id: `fx-stop-${Date.now()}` }) },
    resume(at){ resumed = true; play(at || 0) },
    isFixture: true,
    paused: () => paused || resumed,
    close(){ stop() },
  }
}
