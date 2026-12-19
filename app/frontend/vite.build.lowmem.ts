// 临时低内存构建配置（仅用于 CI/沙箱内存受限时的验证，不参与正式构建）。
// 与 vite.config.ts 的差异：关闭压缩体积统计（reportCompressedSize）与 sourcemap，
// 避免在 2GB 内存的沙箱里 gzip 阶段被 OOM killer 杀掉。
import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import { fileURLToPath, URL } from 'node:url'

export default defineConfig({
  plugins: [vue()],
  resolve: {
    alias: { '@': fileURLToPath(new URL('./src', import.meta.url)) }
  },
  build: {
    reportCompressedSize: false,
    sourcemap: false,
    chunkSizeWarningLimit: 3000,
  },
})
