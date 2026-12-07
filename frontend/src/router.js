// Minimal hash router (no vue-router dep): #/ , #/task/:id , #/share/:token , #/settings/models
import { ref } from 'vue'
export const route=ref(parse())
function parse(){const h=location.hash.slice(1)||'/';
  const t=h.match(/^\/task\/(.+)$/);if(t)return{name:'task',id:t[1]}
  const s=h.match(/^\/share\/([^/?#]+)/);if(s)return{name:'share',token:s[1]}
  const p=h.match(/^\/project\/([a-f0-9]+)$/);if(p)return{name:'project',id:p[1]}
  if(h==='/library')return{name:'library'}
  return h.startsWith('/settings')?{name:'settings'}:{name:'home'}}
window.addEventListener('hashchange',()=>route.value=parse())
export const go=p=>location.hash=p
