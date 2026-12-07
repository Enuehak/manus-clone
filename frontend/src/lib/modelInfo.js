// What a model id is shown as: the company that made it, the relay it is reached through, a readable name.
// Mirrors backend/app/models/catalog.py (maker/label) so menus can label a model without a request.
const MAKERS = { google: 'gemini', gemini: 'gemini', openai: 'openai', anthropic: 'anthropic', 'meta-llama': 'meta', meta: 'meta',
  mistralai: 'mistral', mistral: 'mistral', deepseek: 'deepseek', 'x-ai': 'xai', xai: 'xai', qwen: 'qwen', alibaba: 'qwen',
  moonshotai: 'moonshot', cohere: 'cohere', perplexity: 'perplexity', nvidia: 'nvidia_nim', microsoft: 'microsoft',
  amazon: 'amazon', 'z-ai': 'zai', groq: 'groq' }
const RELAYS = new Set(['openrouter', 'together_ai', 'fireworks_ai', 'huggingface', 'nvidia_nim', 'replicate', 'openai_compatible'])
const NAMES = { gemini: 'Google Gemini', openai: 'OpenAI', anthropic: 'Anthropic', groq: 'Groq', openrouter: 'OpenRouter',
  deepseek: 'DeepSeek', mistral: 'Mistral', xai: 'xAI', perplexity: 'Perplexity', huggingface: 'Hugging Face',
  fireworks_ai: 'Fireworks', cerebras: 'Cerebras', nvidia_nim: 'NVIDIA', together_ai: 'Together', cohere: 'Cohere',
  openai_compatible: 'OpenAI-compatible', ollama: 'Ollama', meta: 'Meta', qwen: 'Qwen', moonshot: 'Moonshot AI',
  microsoft: 'Microsoft', amazon: 'Amazon', zai: 'Z.ai', replicate: 'Replicate' }
const WORDS = { gpt: 'GPT', oss: 'OSS', glm: 'GLM', qwq: 'QwQ', llama: 'Llama', gemini: 'Gemini', claude: 'Claude',
  deepseek: 'DeepSeek', grok: 'Grok', tts: 'TTS', it: 'IT' }
export const providerName = p => NAMES[p] || p || ''

// {maker, via}: whose icon to show, and the relay (OpenRouter…) the model is reached through, if any.
export function makerOf(provider, model) {
  const prov = String(provider || '').toLowerCase(), id = String(model || '')
  const head = id.includes('/') ? id.split('/')[0].toLowerCase() : ''
  if (MAKERS[head] && RELAYS.has(prov)) return { maker: MAKERS[head], via: prov }
  return { maker: prov || 'unknown', via: null }
}
// gemini-2.5-flash-lite -> Gemini 2.5 Flash Lite; ids that are not a known family (lfm3:1.7b, llama-3.3-70b-versatile) stay as written.
export function modelLabel2(model) {
  const name = String(model || '').split('/').pop()
  if (name.includes(':') || !/^(gemini|claude|gpt|grok|deepseek|mistral|o[134])\b/.test(name)) return name
  return name.replace(/-(\d{8}|\d{4}-\d{2}-\d{2})$/, '').split('-')
    .map(w => WORDS[w] || (/^[\d.]+[a-z]?$|^o\d/.test(w) ? w : w[0].toUpperCase() + w.slice(1))).join(' ')
    .replace(/\b(\d) (\d)\b/g, '$1.$2')
}
export const contextLabel = n => !n ? '' : n >= 1e6 ? (Math.round(n / 1e5) / 10) + 'M' : Math.round(n / 1000) + 'K'
