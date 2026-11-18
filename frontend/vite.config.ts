import react from '@vitejs/plugin-react'
import { defineConfig, type Plugin } from 'vite'
import { DATA_NOTICE } from './src/features/contract-review/pages/dataNotice.ts'
import { noticeGateFailure, noticeGateMode } from './src/features/contract-review/pages/releaseGate.ts'

// Release gate G-PRIV: fails `vite build` while the data-processing notice is not approved.
// Fail-closed: on Vercel a missing/unknown VERCEL_ENV keeps the gate ON; there is deliberately no bypass variable.
// Only SAFENEST_REQUIRE_APPROVED_NOTICE=true (force ON) exists; a host other than Vercel must set it for production.
const noticeGate: Plugin = {
  name: 'safenest-notice-gate',
  apply: 'build',
  buildStart() {
    const { on, reason } = noticeGateMode(process.env)
    const failure = on ? noticeGateFailure(DATA_NOTICE) : null
    console.info(`notice-gate: ${on ? 'on' : 'off'} (${reason})${on ? (failure ? ' fail' : ' pass') : ''}`)
    if (failure) this.error(failure)
  },
}

// https://vite.dev/config/
export default defineConfig({
  plugins: [react(), noticeGate],
})
