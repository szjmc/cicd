import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import { fileURLToPath, URL } from 'node:url'

export default defineConfig({
  plugins: [vue()],
  resolve: {
    alias: { '@': fileURLToPath(new URL('./src', import.meta.url)) }
  },
  server: {
    host: '0.0.0.0',
    port: 5173,
    allowedHosts: true,
    proxy: {
      // 浏览器侧永远走相对路径 /api，由 dev server 转发；用 VITE_API_TARGET 指到本地后端
      // （默认 8000，与部署文档一致；本机 8002 时启动前 export VITE_API_TARGET=http://127.0.0.1:8002）
      '/api': { target: process.env.VITE_API_TARGET || 'http://127.0.0.1:8000', changeOrigin: true }
    }
  }
})
