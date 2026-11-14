// Self-check of the QA mock backend (not product code). Loopback only, temp upload folder, no network beyond 127.0.0.1.
//   node --test tests/qa/mock-backend.test.mjs
import assert from 'node:assert/strict'
import { mkdtempSync, readdirSync, readFileSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { after, before, test } from 'node:test'
import { createMockBackend } from './mock-backend.mjs'

const dir = mkdtempSync(join(tmpdir(), 'qa-mock-test-'))
const { server } = createMockBackend({ uploadDir: dir, timeoutHoldMs: 300 })
let base
before(() => new Promise((resolve) => server.listen(0, '127.0.0.1', () => { base = `http://127.0.0.1:${server.address().port}`; resolve() })))
after(() => { server.close(); rmSync(dir, { recursive: true, force: true }) })

const pdf = (pages) => Buffer.from(`%PDF-1.7\n1 0 obj << /Type /Pages /Count ${pages} >> endobj\n${Array.from({ length: pages }, (_, i) => `${i + 2} 0 obj << /Type /Page /Parent 1 0 R >> endobj\n`).join('')}%%EOF\n`)
const form = (name, filename, bytes, type = 'application/pdf') => { const f = new FormData(); f.append(name, new Blob([bytes], { type }), filename); return f }
const signIn = async () => (await (await fetch(`${base}/auth/v1/token?grant_type=password`, { method: 'POST', body: JSON.stringify({ email: 'a@example.invalid', password: 'x' }) })).json()).access_token
const raw = (token, body, type) => fetch(`${base}/api/v1/contracts`, { method: 'POST', headers: { Authorization: `Bearer ${token}`, 'Content-Type': type }, body })

test('auth: any credentials sign in; API needs the issued token', async () => {
  assert.equal((await fetch(`${base}/api/v1/me`)).status, 401)
  assert.equal((await fetch(`${base}/api/v1/me`, { headers: { Authorization: 'Bearer forged' } })).status, 401)
  const token = await signIn()
  assert.deepEqual((await (await fetch(`${base}/api/v1/me`, { headers: { Authorization: `Bearer ${token}` } })).json()).roles, ['tenant'])
})

test('upload: valid PDF stored under a server name, 4 required fields, page count, sha256', async () => {
  const token = await signIn()
  const res = await fetch(`${base}/api/v1/contracts`, { method: 'POST', headers: { Authorization: `Bearer ${token}` }, body: form('file', '../../evil.pdf', pdf(2)) })
  assert.equal(res.status, 201)
  const body = await res.json()
  assert.match(body.contract_id, /^[0-9a-f-]{36}$/)
  assert.equal(body.detected_content_type, 'application/pdf')
  assert.equal(body.size_bytes, pdf(2).length)
  const files = readdirSync(dir)
  assert.equal(files.length, 1)
  assert.ok(!files[0].includes('evil'), 'stored name came from the client')
  assert.deepEqual(readFileSync(join(dir, files[0])), pdf(2))
  const log = (await (await fetch(`${base}/__qa/log`)).json()).entries
  const up = log.find((e) => e.upload)
  assert.equal(up.upload.pdfPages, 2)
  assert.equal(up.upload.magic, 'pdf')
  assert.ok(!JSON.stringify(log).includes(token), 'token in the log')
  assert.ok(!JSON.stringify(log).includes('%PDF'), 'file content in the log')
})

test('upload: malformed or unexpected multipart is refused without storing', async () => {
  const token = await signIn()
  const before = readdirSync(dir).length
  const twoParts = form('file', 'a.pdf', pdf(1)); twoParts.append('file', new Blob([pdf(1)]), 'b.pdf')
  const cases = [
    await raw(token, 'x', 'multipart/form-data'), // no boundary
    await raw(token, '--b\r\nbroken', 'multipart/form-data; boundary=b'),
    await fetch(`${base}/api/v1/contracts`, { method: 'POST', headers: { Authorization: `Bearer ${token}` }, body: twoParts }),
    await fetch(`${base}/api/v1/contracts`, { method: 'POST', headers: { Authorization: `Bearer ${token}` }, body: form('other', 'a.pdf', pdf(1)) }),
  ]
  assert.deepEqual(cases.map((r) => r.status), [400, 400, 400, 400])
  const text = await fetch(`${base}/api/v1/contracts`, { method: 'POST', headers: { Authorization: `Bearer ${token}` }, body: form('file', 'a.txt', Buffer.from('hello'), 'text/plain') })
  assert.equal(text.status, 415)
  const big = await fetch(`${base}/api/v1/contracts`, { method: 'POST', headers: { Authorization: `Bearer ${token}` }, body: form('file', 'big.pdf', Buffer.concat([pdf(1), Buffer.alloc(26 * 1024 * 1024)])) })
  assert.equal(big.status, 413)
  assert.equal(readdirSync(dir).length, before)
})

test('review: Idempotency-Key replays, processing then a legal terminal state', async () => {
  const token = await signIn()
  const auth = { Authorization: `Bearer ${token}` }
  const { contract_id } = await (await fetch(`${base}/api/v1/contracts`, { method: 'POST', headers: auth, body: form('file', 'p.pdf', pdf(1)) })).json()
  const key = crypto.randomUUID()
  const create = () => fetch(`${base}/api/v1/contracts/${contract_id}/reviews`, { method: 'POST', headers: { ...auth, 'Idempotency-Key': key, 'Content-Type': 'application/json' }, body: '{}' })
  const first = await create(), second = await create()
  assert.deepEqual([first.status, second.status], [202, 200])
  const id = (await first.json()).review_id
  assert.equal((await second.json()).review_id, id)
  const statuses = []
  for (let i = 0; i < 4; i += 1) statuses.push(await (await fetch(`${base}/api/v1/reviews/${id}`, { headers: auth })).json())
  assert.deepEqual(statuses.map((s) => s.status), ['processing', 'processing', 'needs_attention', 'needs_attention'])
  assert.equal(statuses[2].error_code, 'DOCUMENT_UNREADABLE')
  assert.equal(statuses[2].report, null)
})

test('faults: each once-mode fires once and auto-clears', async () => {
  const token = await signIn()
  const auth = { Authorization: `Bearer ${token}` }
  const setFault = (mode) => fetch(`${base}/__qa/fault?mode=${mode}`, { method: 'POST' })
  const up = () => fetch(`${base}/api/v1/contracts`, { method: 'POST', headers: auth, body: form('file', 'p.pdf', pdf(1)) })
  assert.equal((await setFault('bogus')).status, 400)
  await setFault('upload-503-once')
  // A rejected upload (415, malformed multipart) must not consume the fault.
  assert.equal((await fetch(`${base}/api/v1/contracts`, { method: 'POST', headers: auth, body: form('file', 'a.txt', Buffer.from('hello'), 'text/plain') })).status, 415)
  assert.equal((await raw(token, '--b\r\nbroken', 'multipart/form-data; boundary=b')).status, 400)
  assert.equal((await (await fetch(`${base}/__qa/log`)).json()).fault, 'upload-503-once')
  assert.equal((await up()).status, 503)
  assert.equal((await up()).status, 201)
  await setFault('upload-timeout-once')
  await assert.rejects(up()) // held, then the socket is destroyed (300 ms in this test)
  await setFault('drop-connection-once')
  const dropped = readdirSync(dir).length
  await assert.rejects(async () => (await up()).text()) // headers arrive, the body is cut
  assert.equal(readdirSync(dir).length, dropped + 1, 'drop-connection must store the contract (answer lost, not the upload)')
  const { contract_id } = await (await up()).json()
  await setFault('review-create-500-once')
  const create = () => fetch(`${base}/api/v1/contracts/${contract_id}/reviews`, { method: 'POST', headers: { ...auth, 'Idempotency-Key': '4b1c2d3e-0000-4000-8000-000000000001' }, body: '{}' })
  assert.equal((await create()).status, 500)
  assert.equal((await create()).status, 202)
})
