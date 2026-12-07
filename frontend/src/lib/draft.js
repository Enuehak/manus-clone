import { ref, watch } from 'vue'
import { route } from '../router.js'
// One home draft for both the phone and desktop composers, so crossing the breakpoint keeps the text.
export const homeDraft = ref('')
// Leaving Home drops it, as it did when each composer owned its text.
watch(() => route.value.name, n => { if (n !== 'home') homeDraft.value = '' })
