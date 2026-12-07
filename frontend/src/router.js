// Minimal hash router (no vue-router dep): #/ , #/task/:id , #/share/:token , #/settings/models
import { ref } from 'vue'
export const route=ref(parse())
function parse(){const h=location.hash.slice(1)||'/';
  if(location.pathname.replace(/\/$/,'')==='/pricing')return{name:'pricing'}
  const t=h.match(/^\/task\/(.+)$/);if(t)return{name:'task',id:t[1]}
  const s=h.match(/^\/share\/([^/?#]+)/);if(s)return{name:'share',token:s[1]}
  return h.startsWith('/settings')?{name:'settings'}:{name:'home'}}
window.addEventListener('hashchange',()=>route.value=parse())
export const go=p=>location.hash=p
