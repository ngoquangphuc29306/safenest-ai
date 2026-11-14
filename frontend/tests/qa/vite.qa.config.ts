// Physical-device QA kit (Task 22): HTTPS dev server for phones on the LAN. NOT the production config (vite.config.ts).
// Same origin for everything: the app, and a proxy for /auth/v1, /api/v1 and /__qa/cert.crt to the loopback-only mock backend,
// so phones need one certificate exception and no CORS. Started by tests/qa/start-qa.mjs, which sets the env below.
//   QA_CERT_KEY / QA_CERT_CRT  PEM paths (self-signed, in the OS temp folder, never in the repo)
//   QA_HOST (empty = all interfaces), QA_PORT (default 5443), QA_MOCK_PORT (default 8788), VITE_* public placeholders (no real .env is read: envDir false)
import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

const key = process.env.QA_CERT_KEY
const cert = process.env.QA_CERT_CRT
if (!key || !cert) throw new Error('QA_CERT_KEY and QA_CERT_CRT are required: start the kit with `node tests/qa/start-qa.mjs`')
const mock = `http://127.0.0.1:${process.env.QA_MOCK_PORT ?? 8788}`

export default defineConfig({
  root: fileURLToPath(new URL('../..', import.meta.url)), // frontend/
  envDir: false, // never load frontend/.env*: the VITE_* placeholders come from start-qa.mjs
  // Own dependency cache: a normal dev server running at the same time would otherwise re-optimize the shared node_modules/.vite.
  cacheDir: 'node_modules/.vite-qa',
  plugins: [react()],
  server: {
    host: process.env.QA_HOST || true, // 127.0.0.1 in --localhost mode (adb reverse), else every interface
    port: Number(process.env.QA_PORT ?? 5443),
    strictPort: true,
    allowedHosts: true, // phones use the LAN IP as Host
    https: { key: readFileSync(key), cert: readFileSync(cert) },
    proxy: {
      '/auth/v1': { target: mock },
      '/api/v1': { target: mock },
      // Only the public certificate: the QA control routes (log, faults, reset, uploads) stay reachable from the PC only.
      '/__qa/cert.crt': { target: mock },
    },
  },
})
