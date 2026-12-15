import { defineConfig } from 'vitest/config'
import react from '@vitejs/plugin-react'
import tailwind from '@tailwindcss/vite'
import { fileURLToPath, URL } from 'node:url'
export default defineConfig({
  base: '/dashboard/',
  resolve: { alias: { '@': fileURLToPath(new URL('./src', import.meta.url)) } },
  plugins: [react(), tailwind()],
  server: {
    host: '127.0.0.1',
    strictPort: true,
    proxy: {
      '^/(mode|simulation|discovery|overview|health|devices|diagnostics|assistant/chat|docs|openapi\\.json)(?:[/?]|$)':
        'http://127.0.0.1:8000',
    },
  },
  test: { environment: 'jsdom' },
})
