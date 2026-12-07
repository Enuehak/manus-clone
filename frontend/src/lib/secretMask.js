// Keeps a pasted API key out of everything the browser keeps: the optimistic task title, the local
// echo bubble, the task flyout. The backend masks its own copy (first four + "..." + last four), and the
// server echo replaces the local bubble, but the title in localStorage would otherwise hold the key.
// Same provider prefixes as backend/app/models/providers.py + keychat.py (frontend cannot import those).
const KEYISH = /(?:sk-ant-admin[A-Za-z0-9_-]*|sk-[A-Za-z0-9_-]{18,}|AIza[0-9A-Za-z_-]{30,}|AQ\.[A-Za-z0-9_-]{30,}|gsk_[A-Za-z0-9]{18,}|hf_[A-Za-z0-9]{18,}|xai-[A-Za-z0-9]{18,}|pplx-[A-Za-z0-9]{18,}|fw_[A-Za-z0-9]{18,}|csk-[A-Za-z0-9]{18,}|nvapi-[A-Za-z0-9_-]{18,}|r8_[A-Za-z0-9]{18,}|tgp_v1_[A-Za-z0-9_-]{18,})/g

export const maskSecrets = text => String(text ?? '').replace(KEYISH, k => k.slice(0, 4) + '...' + k.slice(-4))
