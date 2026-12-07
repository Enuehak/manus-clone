// One shared 1 s tick for every live "elapsed" label (thought blocks, tool cards, the status line).
import { ref } from 'vue'
export const now = ref(Date.now())
if (typeof window !== 'undefined') setInterval(() => { now.value = Date.now() }, 1000)
