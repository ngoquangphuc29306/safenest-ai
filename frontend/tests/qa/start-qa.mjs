// Physical-device QA kit (Task 22): one command, from frontend/:
//   node tests/qa/start-qa.mjs [--ip <LAN IPv4>] [--port 5443] [--mock-port 8788]
//   node tests/qa/start-qa.mjs --localhost      Android over USB: adb reverse tcp:5443 tcp:5443, then https://localhost:5443
//   node tests/qa/start-qa.mjs --cleanup        delete the temp certificate and the received uploads
// Creates (or reuses) a self-signed certificate in the OS temp folder, starts the loopback-only MOCK backend and the HTTPS
// QA Vite server (tests/qa/vite.qa.config.ts), prints the URLs, and stops both on Ctrl+C. Node built-ins + openssl only.
import { execFileSync, spawn } from 'node:child_process'
import { X509Certificate } from 'node:crypto'
import { existsSync, mkdirSync, readFileSync, rmSync } from 'node:fs'
import { networkInterfaces, tmpdir } from 'node:os'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { DEFAULT_UPLOAD_DIR } from './mock-backend.mjs'

const FRONTEND = fileURLToPath(new URL('../..', import.meta.url))
const CERT_DIR = join(tmpdir(), 'safenest-qa-cert')
const KEY = join(CERT_DIR, 'qa-key.pem')
const CRT = join(CERT_DIR, 'qa-cert.pem')
const args = process.argv.slice(2)
const option = (name, fallback) => { const i = args.indexOf(name); return i >= 0 ? args[i + 1] : fallback }
const die = (message) => { console.error(`\n[qa] ${message}\n`); process.exit(1) }

if (args.includes('--cleanup')) {
  for (const dir of [CERT_DIR, DEFAULT_UPLOAD_DIR]) { rmSync(dir, { recursive: true, force: true }); console.log(`[qa] removed ${dir}`) }
  process.exit(0)
}

const portOption = (name, fallback) => {
  const value = Number(option(name, fallback))
  return Number.isInteger(value) && value >= 1 && value <= 65535 ? value : die(`${name} must be an integer from 1 to 65535`)
}
const port = portOption('--port', 5443)
const mockPort = portOption('--mock-port', 8788)

// ---- LAN address ----
const candidates = Object.entries(networkInterfaces()).flatMap(([name, list]) =>
  (list ?? []).filter((a) => a.family === 'IPv4' && !a.internal && !a.address.startsWith('169.254.')).map((a) => ({ name, address: a.address })))
// --localhost: Android over USB (`adb reverse tcp:5443 tcp:5443`), app at https://localhost:<port>, nothing open to the LAN.
const localOnly = args.includes('--localhost')
let ip = localOnly ? '127.0.0.1' : option('--ip')
if (ip && !localOnly && !candidates.some((c) => c.address === ip)) die(`--ip ${ip} is not an address of this PC. Candidates: ${candidates.map((c) => `${c.address} (${c.name})`).join(', ') || 'none'}`)
if (!ip) {
  if (candidates.length === 0) die('No LAN IPv4 address found. Connect this PC to the same private Wi-Fi as the phone.')
  if (candidates.length > 1) die(`Several LAN addresses; choose the one on the phone's Wi-Fi with --ip:\n${candidates.map((c) => `  --ip ${c.address}   (${c.name})`).join('\n')}`)
  ip = candidates[0].address
}

// ---- certificate (reused while it covers this IP and has > 1 day left, so a certificate trusted on iOS keeps working) ----
function findOpenssl() {
  const options = ['openssl', 'C:\\Program Files\\Git\\usr\\bin\\openssl.exe', 'C:\\Program Files\\Git\\mingw64\\bin\\openssl.exe']
  for (const bin of options) {
    try { execFileSync(bin, ['version'], { stdio: 'ignore' }); return bin } catch { /* next */ }
  }
  return die('openssl not found. Install Git for Windows (ships openssl) or put openssl on PATH, then run again.')
}
const reusable = () => {
  if (!existsSync(KEY) || !existsSync(CRT)) return false
  try {
    const cert = new X509Certificate(readFileSync(CRT))
    return (cert.subjectAltName ?? '').split(', ').includes(`IP Address:${ip}`) && new Date(cert.validTo).getTime() - Date.now() > 86_400_000
  } catch { return false }
}
if (!reusable()) {
  mkdirSync(CERT_DIR, { recursive: true })
  execFileSync(findOpenssl(), ['req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-sha256', '-days', '14',
    '-keyout', KEY, '-out', CRT, '-subj', `/CN=SafeNest QA ${ip}/O=SafeNest QA local test only`,
    '-addext', `subjectAltName=IP:${ip},IP:127.0.0.1,DNS:localhost`,
    // CA:TRUE so iOS lists it under Certificate Trust Settings once the profile is installed; serverAuth is required by iOS.
    '-addext', 'basicConstraints=critical,CA:TRUE',
    '-addext', 'keyUsage=critical,digitalSignature,keyEncipherment,keyCertSign',
    '-addext', 'extendedKeyUsage=serverAuth'], { stdio: 'ignore' })
}
const cert = new X509Certificate(readFileSync(CRT))

// ---- children ----
const host = localOnly ? 'localhost' : ip
const origin = `https://${host}:${port}`
const env = Object.fromEntries(Object.entries(process.env).filter(([k]) => !k.startsWith('VITE_')))
Object.assign(env, {
  VITE_ENABLE_FRONTEND_PREVIEW: 'false', VITE_SUPABASE_URL: origin, VITE_SUPABASE_ANON_KEY: 'sb_publishable_mock', VITE_API_BASE_URL: origin,
  QA_CERT_KEY: KEY, QA_CERT_CRT: CRT, QA_PORT: String(port), QA_MOCK_PORT: String(mockPort), QA_HOST: localOnly ? '127.0.0.1' : '',
})
const children = []
let stopping = false
const stop = (code = 0) => {
  if (stopping) return
  stopping = true
  for (const child of children) if (child.exitCode === null) child.kill()
  setTimeout(() => process.exit(code), 300)
}
const start = (label, script, extra) => {
  const child = spawn(process.execPath, [script, ...extra], { cwd: FRONTEND, env, stdio: 'inherit' })
  child.on('exit', (code) => { if (!stopping) { console.error(`[qa] ${label} stopped (code ${code}); stopping the kit.`); stop(1) } })
  children.push(child)
}
process.on('SIGINT', () => stop(0))
process.on('SIGTERM', () => stop(0))
process.on('exit', () => { for (const child of children) if (child.exitCode === null) child.kill() })

console.log(`
======================================================================
 SafeNest physical-device QA kit (MOCK backend, test only)
 - ${localOnly ? `Local mode: app on 127.0.0.1:${port} only (use adb reverse tcp:${port} tcp:${port}).` : `Use ONLY on a trusted private Wi-Fi. The app port ${port} is open to the LAN
   (the dev server serves the frontend source); the mock is on 127.0.0.1 only.`}
 - QA controls (log, faults, reset, uploads) are on this PC only: http://127.0.0.1:${mockPort}/__qa/...
 - The certificate is a self-signed ROOT (CA:TRUE). If you trust it on an iPhone, remove the profile and
   turn off full trust after testing. Its key sits unencrypted in the OS temp folder until --cleanup.
 - Fake documents only: never photograph real contracts, IDs or people.
 - Sign in with ANY email/password: it is a mock, not a real account.
 - Results from this kit are device evidence only when run on a physical phone.
======================================================================
 App (phone):        ${origin}/
 AI review:          ${origin}/ai-review
 Diagnostics:        ${origin}/tests/qa/qa-info.html
 Certificate (iOS):  ${origin}/__qa/cert.crt
 Request log (PC):   http://127.0.0.1:${mockPort}/__qa/log   (uploads: /__qa/uploads)
 Uploads stored in:  ${DEFAULT_UPLOAD_DIR}
 Certificate:        ${CRT} (valid to ${cert.validTo})
 SHA-256:            ${cert.fingerprint256}
 Fault (PC):         curl.exe -X POST "http://127.0.0.1:${mockPort}/__qa/fault?mode=upload-503-once"
 Stop: Ctrl+C.  Afterwards: node tests/qa/start-qa.mjs --cleanup
======================================================================
`)
start('mock backend', 'tests/qa/mock-backend.mjs', ['--port', String(mockPort)])
start('QA Vite server', 'node_modules/vite/bin/vite.js', ['--config', 'tests/qa/vite.qa.config.ts'])
