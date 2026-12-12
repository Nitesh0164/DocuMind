import react from '@vitejs/plugin-react'
import { defineConfig } from 'vitest/config'

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    // Fail if the port is taken instead of silently moving to another one.
    strictPort: true,
  },
  test: {
    // jsdom gives tests a fake browser page, so no real browser is needed.
    environment: 'jsdom',
    setupFiles: './src/test/setup.ts',
  },
})
