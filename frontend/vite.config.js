import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
export default defineConfig({ plugins:[vue()], server:{ proxy:{ '/api':{ target:process.env.MC_BACKEND_URL||('http://127.0.0.1:'+(process.env.BACKEND_PORT||8000)), ws:true } } } })
