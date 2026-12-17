import { fileURLToPath } from 'node:url'
import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vitest/config'

export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: {
    // '@/api/client' works from every folder. tsconfig.app.json says the same to TypeScript.
    alias: { '@': fileURLToPath(new URL('./src', import.meta.url)) },
  },
  server: {
    port: 5173,
    // Fail if the port is taken instead of silently moving to another one.
    strictPort: true,
    // The browser talks only to Vite, which passes /api on to the backend. So both have
    // the same address for the browser, and the backend needs no CORS rules.
    proxy: {
      '/api': process.env.API_PROXY_TARGET ?? 'http://127.0.0.1:8000',
    },
  },
  test: {
    // jsdom gives tests a fake browser page, so no real browser is needed.
    environment: 'jsdom',
    include: ['src/**/*.test.{ts,tsx}'],
    setupFiles: './src/test/setup.ts',
  },
})
