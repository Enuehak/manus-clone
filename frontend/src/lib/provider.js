// Detect provider from pasted API key prefix (heuristic, client-side only)
const rules=[[/^sk-ant-/,'Anthropic'],[/^sk-or-/,'OpenRouter'],[/^sk-proj-|^sk-[A-Za-z0-9]{20,}/,'OpenAI'],[/^AIza/,'Google Gemini'],[/^gsk_/,'Groq'],[/^xai-/,'xAI'],[/^pplx-/,'Perplexity'],[/^r8_/,'Replicate'],[/^hf_/,'Hugging Face'],[/^fw_/,'Fireworks'],[/^nvapi-/,'NVIDIA'],[/^[a-f0-9]{32}$/,'Mistral / Together (ambiguous)']]
export const detectProvider=k=>{k=(k||'').trim();if(!k)return null;for(const[r,n]of rules)if(r.test(k))return n;return 'Unknown (OpenAI-compatible?)'}
