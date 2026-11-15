// Physical-device QA kit (Task 22): a MOCK of the Supabase Auth + SafeNest API endpoints the live contract-review flow calls.
// TEST TOOL ONLY. Any email/password signs in; nothing reaches Supabase or the real backend. Synthetic documents only.
// Dependency-free (Node built-ins). Binds 127.0.0.1 ONLY: phones reach it through the QA Vite server's same-origin proxy.
//   node tests/qa/mock-backend.mjs [--port 8788]        (start-qa.mjs starts it for you)
// Received uploads are stored in <os temp>/safenest-qa-uploads/ under server-generated names (never a client name).
// The request log (GET /__qa/log) holds no token, password or file content: file NAMES only (the tester's own test files).
import { createHash, randomUUID } from 'node:crypto'
import { mkdirSync, readFileSync, writeFileSync } from 'node:fs'
import { createServer } from 'node:http'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'

export const DEFAULT_UPLOAD_DIR = join(tmpdir(), 'safenest-qa-uploads')
const MAX_FILE_BYTES = 20 * 1024 * 1024 // API contract: FILE_TOO_LARGE above 20 MiB
const MAX_MULTIPART_BYTES = 25 * 1024 * 1024 // request cap: the body is not buffered beyond this
const MAX_JSON_BYTES = 64 * 1024
const PROCESSING_POLLS = 2 // GET /reviews/{id} answers `processing` this many times, then the terminal state
const TIMEOUT_HOLD_MS = 200_000 // > the app's 180 s upload limit (UPLOAD_TIMEOUT_MS), so the app times out first
export const FAULT_MODES = ['none', 'upload-503-once', 'upload-timeout-once', 'review-create-500-once', 'drop-connection-once']
const UUID4 = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i

const b64url = (value) => Buffer.from(JSON.stringify(value)).toString('base64url')

/** First bytes -> the kind the real backend accepts (PDF/JPEG/PNG), else null. */
export function magicKind(bytes) {
  if (bytes.subarray(0, 5).toString('latin1') === '%PDF-') return { kind: 'pdf', type: 'application/pdf', ext: 'pdf' }
  if (bytes[0] === 0xff && bytes[1] === 0xd8 && bytes[2] === 0xff) return { kind: 'jpeg', type: 'image/jpeg', ext: 'jpg' }
  if (bytes.subarray(0, 8).equals(Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]))) return { kind: 'png', type: 'image/png', ext: 'png' }
  return null
}

/**
 * Page count by a simple structural method: counts `/Type /Page` dictionaries (not `/Pages`) in the raw bytes. Valid for the
 * app's PDFs (pdf-lib `useObjectStreams: false`, no compressed object streams). Returns null (never a guess) when the file
 * uses object streams, where page dictionaries are compressed. The backend probe is the authoritative check.
 */
export function countPdfPages(bytes) {
  const text = bytes.toString('latin1')
  if (/\/Type\s*\/ObjStm\b/.test(text)) return null
  const count = (text.match(/\/Type\s*\/Page(?![A-Za-z])/g) ?? []).length
  return count > 0 ? count : null
}

/** Parses a multipart/form-data body. Returns { parts } or { error }. Never touches the filesystem. */
export function parseMultipart(contentType, body) {
  const boundary = /boundary=(?:"([^"]+)"|([^;\s]+))/i.exec(contentType ?? '')
  if (!/^multipart\/form-data/i.test(contentType ?? '') || !boundary) return { error: 'not multipart/form-data with a boundary' }
  const delimiter = Buffer.from(`--${boundary[1] ?? boundary[2]}`)
  const parts = []
  let at = body.indexOf(delimiter)
  if (at < 0) return { error: 'boundary not found' }
  for (;;) {
    at += delimiter.length
    if (body.subarray(at, at + 2).toString('latin1') === '--') break // closing delimiter
    if (body.subarray(at, at + 2).toString('latin1') !== '\r\n') return { error: 'malformed delimiter line' }
    const headerEnd = body.indexOf('\r\n\r\n', at)
    const next = body.indexOf(delimiter, at)
    if (headerEnd < 0 || next < 0 || headerEnd > next) return { error: 'malformed part' }
    const headers = body.subarray(at + 2, headerEnd).toString('utf8')
    const disposition = /^content-disposition:\s*form-data(.*)$/im.exec(headers)?.[1]
    if (disposition === undefined) return { error: 'part without form-data disposition' }
    const content = body.subarray(headerEnd + 4, next - 2) // the CRLF before the next delimiter belongs to it
    if (body.subarray(next - 2, next).toString('latin1') !== '\r\n') return { error: 'malformed part end' }
    parts.push({
      name: /;\s*name="([^"]*)"/i.exec(disposition)?.[1] ?? null,
      filename: /;\s*filename="([^"]*)"/i.exec(disposition)?.[1] ?? null,
      type: /^content-type:\s*([^\r\n]+)$/im.exec(headers)?.[1]?.trim() ?? null,
      content,
    })
    at = next
  }
  return { parts }
}

export function createMockBackend({ uploadDir = DEFAULT_UPLOAD_DIR, timeoutHoldMs = TIMEOUT_HOLD_MS } = {}) {
  let state
  const reset = () => { state = { sessions: new Map(), refresh: new Map(), contracts: [], reviews: new Map(), keys: new Map(), log: [], fault: 'none', seq: 0 } }
  reset()
  const user = { id: '00000000-0000-4000-8000-0000000000aa', aud: 'authenticated', role: 'authenticated', email: 'tenant@example.invalid',
    user_metadata: {}, app_metadata: { provider: 'email' }, created_at: '2026-01-01T00:00:00Z' }

  const newSession = () => {
    const now = Math.floor(Date.now() / 1000)
    // JWT-shaped but unsigned-in-practice: the mock only checks that it issued the exact string.
    const access = `${b64url({ alg: 'HS256', typ: 'JWT' })}.${b64url({ sub: user.id, aud: 'authenticated', role: 'authenticated', email: user.email, iat: now, exp: now + 3600, session_id: randomUUID() })}.bW9jay1zaWduYXR1cmU`
    const refresh = randomUUID()
    state.sessions.set(access, true)
    state.refresh.set(refresh, true)
    return { access_token: access, token_type: 'bearer', expires_in: 3600, expires_at: now + 3600, refresh_token: refresh, user }
  }

  const send = (res, status, body, headers = {}) => {
    const text = body === undefined ? '' : JSON.stringify(body)
    res.writeHead(status, { 'Content-Type': 'application/json', 'Cache-Control': 'no-store', ...headers, ...(text ? {} : { 'Content-Length': 0 }) })
    res.end(text)
    return status
  }
  const error = (res, status, code, message) => send(res, status, { error: { code, message, request_id: randomUUID() } })

  // Reads the body up to `limit` bytes. Over the limit: resolves null and discards the rest (bounded memory).
  const readBody = (req, limit) => new Promise((resolve, reject) => {
    const chunks = []
    let size = 0
    let over = false
    req.on('data', (chunk) => {
      size += chunk.length
      if (size > limit) { over = true; chunks.length = 0 } else if (!over) chunks.push(chunk)
    })
    req.on('end', () => resolve(over ? null : Buffer.concat(chunks)))
    req.on('error', reject)
  })

  const authorized = (req) => {
    const header = req.headers.authorization ?? ''
    return header.startsWith('Bearer ') && state.sessions.has(header.slice(7))
  }

  const reviewDto = (review) => {
    const base = { review_id: review.id, contract_id: review.contractId, created_at: review.createdAt, started_at: null, completed_at: null, error_code: null, report: null }
    if (review.polls === 0) return { ...base, status: 'queued' }
    if (review.polls <= PROCESSING_POLLS) return { ...base, status: 'processing', started_at: review.createdAt }
    // Legal terminal state (parseReview matrix): needs_attention + DOCUMENT_UNREADABLE + no report. The mock never reads the file.
    return { ...base, status: 'needs_attention', error_code: 'DOCUMENT_UNREADABLE', started_at: review.createdAt, completed_at: new Date().toISOString() }
  }

  async function upload(req, res, entry) {
    if (!(req.headers['content-type'] ?? '').toLowerCase().startsWith('multipart/form-data')) { req.resume(); return error(res, 400, 'INVALID_MULTIPART', 'Expected multipart/form-data.') }
    const body = await readBody(req, MAX_MULTIPART_BYTES)
    if (body === null) return error(res, 413, 'REQUEST_TOO_LARGE', 'Request too large.')
    const parsed = parseMultipart(req.headers['content-type'], body)
    if (parsed.error) { entry.reject = parsed.error; return error(res, 400, 'INVALID_MULTIPART', 'Malformed multipart body.') }
    const files = parsed.parts.filter((part) => part.filename !== null)
    if (parsed.parts.length !== 1 || files.length !== 1 || files[0].name !== 'file') {
      entry.reject = `expected exactly one "file" part, got ${parsed.parts.length} part(s)`
      return error(res, 400, 'INVALID_MULTIPART', 'Expected exactly one file part named "file".')
    }
    const part = files[0]
    entry.upload = { originalFilename: part.filename, declaredType: part.type, size: part.content.length }
    if (part.content.length === 0) return error(res, 400, 'INVALID_MULTIPART', 'Empty file.')
    if (part.content.length > MAX_FILE_BYTES) return error(res, 413, 'FILE_TOO_LARGE', 'File too large.')
    const magic = magicKind(part.content)
    entry.upload.magic = magic?.kind ?? 'unknown'
    entry.upload.sha256 = createHash('sha256').update(part.content).digest('hex')
    if (!magic) return error(res, 415, 'UNSUPPORTED_MEDIA_TYPE', 'Unsupported file type.')
    if (magic.kind === 'pdf') { entry.upload.pdfPages = countPdfPages(part.content); entry.upload.pdfPagesMethod = 'count of /Type /Page dictionaries; null if object streams' }
    // Faults act only on an upload that passed every check (a rejected upload does not consume them), after the body was
    // received and hashed, so the log shows whether a retry sent the same bytes.
    if (['upload-503-once', 'upload-timeout-once', 'drop-connection-once'].includes(state.fault)) { entry.fault = state.fault; state.fault = 'none' }
    if (entry.fault === 'upload-503-once') return error(res, 503, 'DEPENDENCY_UNAVAILABLE', 'QA fault: service unavailable (nothing stored).')
    if (entry.fault === 'upload-timeout-once') {
      // Never answers: the app's own 180 s limit fires first. Nothing is stored.
      const timer = setTimeout(() => res.destroy(), timeoutHoldMs)
      res.on('close', () => clearTimeout(timer))
      return 0
    }

    const id = randomUUID()
    const created = new Date()
    state.seq += 1
    const stored = `${created.toISOString().replace(/[-:]/g, '').replace(/\..+$/, '')}-${String(state.seq).padStart(3, '0')}-${id.slice(0, 8)}.${magic.ext}`
    mkdirSync(uploadDir, { recursive: true })
    writeFileSync(join(uploadDir, stored), part.content)
    entry.upload.storedName = stored
    entry.contractId = id
    const contract = { contract_id: id, original_filename: part.filename, detected_content_type: magic.type, size_bytes: part.content.length,
      created_at: created.toISOString(), status: 'uploaded' }
    state.contracts.push({ ...contract, storedName: stored, sha256: entry.upload.sha256, pdfPages: entry.upload.pdfPages ?? null })
    if (entry.fault === 'drop-connection-once') {
      // The contract IS stored, then the answer is lost mid-body (headers sent, body cut): the app cannot know it succeeded.
      const text = JSON.stringify(contract)
      res.writeHead(201, { 'Content-Type': 'application/json', 'Content-Length': Buffer.byteLength(text) })
      res.write(text.slice(0, 10))
      setTimeout(() => res.socket?.destroy(), 50)
      return 201
    }
    return send(res, 201, contract, { Location: `/api/v1/contracts/${id}` })
  }

  async function createReview(req, res, entry, contractId) {
    await readBody(req, MAX_JSON_BYTES)
    if (!state.contracts.some((c) => c.contract_id === contractId)) return error(res, 404, 'RESOURCE_NOT_ACCESSIBLE', 'Not found.')
    const key = req.headers['idempotency-key'] ?? ''
    entry.idempotencyKey = UUID4.test(key) ? key : '(invalid)'
    if (!UUID4.test(key)) return error(res, 400, 'VALIDATION_ERROR', 'Idempotency-Key must be a UUID v4.')
    if (state.fault === 'review-create-500-once') { state.fault = 'none'; entry.fault = 'review-create-500-once'; return error(res, 500, 'INTERNAL_ERROR', 'QA fault: review not created.') }
    const existing = state.keys.get(key)
    if (existing) {
      if (existing.contractId !== contractId) return error(res, 409, 'IDEMPOTENCY_CONFLICT', 'Key reused for another contract.')
      entry.reviewId = existing.id
      entry.replay = true
      return send(res, 200, { review_id: existing.id, contract_id: contractId, status: reviewDto(existing).status })
    }
    const review = { id: randomUUID(), contractId, createdAt: new Date().toISOString(), polls: 0 }
    state.reviews.set(review.id, review)
    state.keys.set(key, review)
    entry.reviewId = review.id
    return send(res, 202, { review_id: review.id, contract_id: contractId, status: 'queued' }, { Location: `/api/v1/reviews/${review.id}` })
  }

  async function route(req, res, url, entry) {
    const { pathname } = url
    const method = req.method
    // ---- QA control (not part of the product API) ----
    if (pathname === '/__qa/log' && method === 'GET') return send(res, 200, { fault: state.fault, entries: state.log })
    if (pathname === '/__qa/uploads' && method === 'GET') return send(res, 200, { uploadDir, items: state.contracts.map(({ contract_id, original_filename, size_bytes, created_at, storedName, sha256, pdfPages }) => ({ contract_id, original_filename, size_bytes, created_at, storedName, sha256, pdfPages })) })
    if (pathname === '/__qa/fault' && method === 'POST') {
      const mode = url.searchParams.get('mode')
      if (!FAULT_MODES.includes(mode)) return send(res, 400, { error: `mode must be one of ${FAULT_MODES.join(', ')}` })
      state.fault = mode
      entry.faultSet = mode
      return send(res, 200, { fault: mode })
    }
    // The public certificate only (never the key), so an iPhone can install and trust it as a profile.
    if (pathname === '/__qa/cert.crt' && method === 'GET' && process.env.QA_CERT_CRT) {
      res.writeHead(200, { 'Content-Type': 'application/x-x509-ca-cert', 'Content-Disposition': 'attachment; filename="safenest-qa.crt"' })
      res.end(readFileSync(process.env.QA_CERT_CRT))
      return 200
    }
    if (pathname === '/__qa/reset' && method === 'POST') { reset(); return send(res, 200, { reset: true, note: 'state and log cleared; stored files kept (use start-qa.mjs --cleanup)' }) }

    // ---- Supabase Auth (MOCK: any email/password) ----
    if (pathname === '/auth/v1/token' && method === 'POST') {
      const grant = url.searchParams.get('grant_type')
      entry.grant = grant
      const body = await readBody(req, MAX_JSON_BYTES) // never logged: holds the password or refresh token
      let input = null
      try { input = JSON.parse(body?.toString('utf8') ?? '') } catch { /* rejected below */ }
      if (grant === 'password' && typeof input?.email === 'string' && input.email && typeof input?.password === 'string' && input.password) return send(res, 200, newSession())
      if (grant === 'refresh_token' && state.refresh.delete(input?.refresh_token)) return send(res, 200, newSession())
      return send(res, 400, { error: 'invalid_grant', error_description: 'Invalid login credentials', code: 400, msg: 'Invalid login credentials' })
    }
    if (pathname === '/auth/v1/user' && method === 'GET') return authorized(req) ? send(res, 200, user) : send(res, 401, { code: 401, msg: 'invalid JWT' })
    if (pathname === '/auth/v1/logout' && method === 'POST') {
      const header = req.headers.authorization ?? ''
      state.sessions.delete(header.slice(7))
      req.resume()
      return send(res, 204)
    }

    // ---- SafeNest API ----
    if (pathname.startsWith('/api/v1/')) {
      if (!authorized(req)) { req.resume(); return error(res, 401, 'AUTHENTICATION_REQUIRED', 'Authentication required.') }
      if (pathname === '/api/v1/me' && method === 'GET') return send(res, 200, { user_id: user.id, full_name: 'Người thuê mẫu (QA)', phone: null, phone_sharing_consent_at: null, roles: ['tenant'] })
      if (pathname === '/api/v1/contracts' && method === 'POST') return upload(req, res, entry)
      if (pathname === '/api/v1/contracts' && method === 'GET') {
        const limit = Math.min(Math.max(Number(url.searchParams.get('limit')) || 20, 1), 100)
        const offset = Math.max(Number(url.searchParams.get('offset')) || 0, 0)
        const newest = [...state.contracts].reverse().map(({ contract_id, original_filename, detected_content_type, size_bytes, created_at, status }) => ({ contract_id, original_filename, detected_content_type, size_bytes, created_at, status }))
        return send(res, 200, { items: newest.slice(offset, offset + limit), limit, offset, has_more: offset + limit < newest.length })
      }
      const reviewsOf = /^\/api\/v1\/contracts\/([0-9a-f-]{36})\/reviews$/i.exec(pathname)
      if (reviewsOf && method === 'POST') return createReview(req, res, entry, reviewsOf[1])
      if (reviewsOf && method === 'GET') {
        if (!state.contracts.some((c) => c.contract_id === reviewsOf[1])) return error(res, 404, 'RESOURCE_NOT_ACCESSIBLE', 'Not found.')
        const items = [...state.reviews.values()].filter((r) => r.contractId === reviewsOf[1]).reverse().map(reviewDto)
        return send(res, 200, { items, limit: 20, offset: 0, has_more: false })
      }
      const review = /^\/api\/v1\/reviews\/([0-9a-f-]{36})$/i.exec(pathname)
      if (review && method === 'GET') {
        const found = state.reviews.get(review[1])
        if (!found) return error(res, 404, 'RESOURCE_NOT_ACCESSIBLE', 'Not found.')
        found.polls += 1
        const dto = reviewDto(found)
        entry.reviewStatus = dto.status
        return send(res, 200, dto)
      }
    }
    req.resume()
    return error(res, 404, 'NOT_FOUND', 'Not found in the QA mock.')
  }

  const server = createServer(async (req, res) => {
    const url = new URL(req.url, 'http://mock.invalid')
    // Path only, never the query (no credentials travel in this API's queries, but keep the log minimal anyway).
    const entry = { time: new Date().toISOString(), method: req.method, path: url.pathname, status: null }
    if (!url.pathname.startsWith('/__qa/log') && !url.pathname.startsWith('/__qa/uploads')) state.log.push(entry)
    try {
      entry.status = await route(req, res, url, entry)
    } catch {
      entry.status = 500
      if (!res.headersSent) error(res, 500, 'INTERNAL_ERROR', 'Mock failure.')
      else res.destroy()
    }
    if (entry.status === 0) entry.status = 'no answer (timeout fault)'
  })
  return { server, reset }
}

if (process.argv[1] && fileURLToPath(import.meta.url) === process.argv[1]) {
  const flag = process.argv.indexOf('--port')
  const port = Number(flag > 0 ? process.argv[flag + 1] : process.env.QA_MOCK_PORT ?? 8788)
  const { server } = createMockBackend()
  server.on('error', (err) => { console.error(`[mock] cannot listen on 127.0.0.1:${port}: ${err.code ?? err.message}`); process.exit(1) })
  server.listen(port, '127.0.0.1', () => console.log(`[mock] MOCK backend on http://127.0.0.1:${port} (loopback only). Uploads: ${DEFAULT_UPLOAD_DIR}`))
}
