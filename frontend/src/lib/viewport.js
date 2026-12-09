// Phone layout switch: the logged-in site swaps the icon rail for a drawer below this width.
import { ref } from 'vue'
const mq = typeof matchMedia === 'function' ? matchMedia('(max-width:720px)') : null
export const isPhone = ref(!!mq?.matches)
mq?.addEventListener?.('change', e => { isPhone.value = e.matches })
