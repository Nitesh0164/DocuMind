import { defineConfig } from '@playwright/test'

// Checks in a real browser. The answers of the backend are made up in the tests, so this
// needs neither a running backend nor OpenAI. Run it with `npm run test:e2e`.
export default defineConfig({
  testDir: 'e2e',
  outputDir: 'node_modules/.tmp/e2e',
  forbidOnly: true,
  use: {
    baseURL: 'http://localhost:5174',
    channel: 'chrome', // the installed one, instead of a download of 150 MB
  },
  webServer: {
    // Not 5173, so it does not collide with `make dev` or Docker.
    command: 'npm run dev -- --port 5174',
    url: 'http://localhost:5174',
  },
})
