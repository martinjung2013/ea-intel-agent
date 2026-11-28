import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

export default defineConfig({
  plugins: [vue()],
  server: {
    port: 5173,
    proxy: { '/api': 'http://localhost:8000', '/health': 'http://localhost:8000' },
  },
  // 번들에 주석을 남기지 않는다(DEC-43: Prod 소스 무주석). esbuild 기본은 법적 주석(/*! */)을 남긴다
  esbuild: { legalComments: 'none' },
  test: { environment: 'jsdom' },
})
