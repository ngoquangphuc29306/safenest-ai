// Dependency-free tests (node:test, Node >= 22.18 type stripping). Run from `frontend/`:
//   node --test "tests/**/*.test.ts"
// They use a mocked fetch only: no network, no backend, no Supabase.
import assert from 'node:assert/strict'
import { test } from 'node:test'
import { ApiError, createApiClient, isApiError } from '../../src/lib/api/client.ts'

type Call = { url: string; init: RequestInit; headers: Headers }

function mockFetch(respond: (call: Call) => Response | Promise<Response>) {
  const calls: Call[] = []
  const fetchImpl = (async (input: string | URL | Request, init: RequestInit = {}) => {
    const call = { url: String(input), init, headers: new Headers(init.headers) }
    calls.push(call)
    return respond(call)
  }) as typeof fetch
  return { calls, fetchImpl }
}

const jsonResponse = (status: number, body: unknown, headers: Record<string, string> = {}) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json', ...headers } })

const envelope = (code: string, message = 'SECRET internal backend detail', details: Record<string, unknown> = {}) =>
  ({ error: { code, message, request_id: '5d0c1c5a-4f00-4c3b-8a3e-000000000001', details } })

/** Records any console output so token/PII leaks can be asserted away. */
function captureConsole() {
  const lines: string[] = []
  const original = { ...console }
  for (const name of ['log', 'info', 'warn', 'error', 'debug'] as const) console[name] = (...args: unknown[]) => { lines.push(args.map(String).join(' ')) }
  return { lines, restore: () => Object.assign(console, original) }
}

test('GET builds the URL from base + path + query, skips empty values, is anonymous by default', async () => {
  const { calls, fetchImpl } = mockFetch(() => jsonResponse(200, { items: [] }))
  const client = createApiClient({ baseUrl: 'http://localhost:8000/', fetchImpl })
  const response = await client.get('/api/v1/rooms', { query: { limit: 100, offset: 0, sort: 'newest', province: '', min_rent_vnd: undefined, q: 'a b' } })
  assert.equal(response.status, 200)
  assert.deepEqual(response.data, { items: [] })
  assert.equal(calls[0].url, 'http://localhost:8000/api/v1/rooms?limit=100&offset=0&sort=newest&q=a+b')
  assert.equal(calls[0].init.method, 'GET')
  assert.equal(calls[0].headers.get('Accept'), 'application/json')
  assert.equal(calls[0].headers.has('Authorization'), false)
  assert.equal(calls[0].headers.has('Content-Type'), false)
  assert.equal(calls[0].init.body, undefined)
  assert.equal(calls[0].init.credentials, 'omit')
})

test('JSON POST sends a serialized body and Content-Type; the token is attached only when given', async () => {
  const { calls, fetchImpl } = mockFetch(() => jsonResponse(201, { id: 'x' }))
  const client = createApiClient({ baseUrl: '', fetchImpl })
  await client.post('/api/v1/things', { json: { a: 1 } })
  assert.equal(calls[0].init.body, '{"a":1}')
  assert.equal(calls[0].headers.get('Content-Type'), 'application/json')
  assert.equal(calls[0].headers.has('Authorization'), false)
  await client.post('/api/v1/things', { json: { a: 1 }, token: 'abc.def.ghi' })
  assert.equal(calls[1].headers.get('Authorization'), 'Bearer abc.def.ghi')
})

test('multipart POST passes the FormData through and never sets Content-Type (the browser adds the boundary)', async () => {
  const { calls, fetchImpl } = mockFetch(() => jsonResponse(201, { contract_id: 'c' }))
  const client = createApiClient({ fetchImpl })
  const form = new FormData()
  form.append('file', new Blob(['%PDF-'], { type: 'application/pdf' }), 'contract.pdf')
  await client.post('/api/v1/contracts', { form, token: 't.t.t' })
  assert.equal(calls[0].init.body, form)
  assert.equal(calls[0].headers.has('Content-Type'), false)
  assert.equal(calls[0].headers.get('Authorization'), 'Bearer t.t.t')
})

test('PATCH and DELETE use the right method; 204 yields null data', async () => {
  const { calls, fetchImpl } = mockFetch((call) => (call.init.method === 'DELETE' ? new Response(null, { status: 204 }) : jsonResponse(200, { ok: true })))
  const client = createApiClient({ fetchImpl })
  assert.equal((await client.patch('/api/v1/me', { json: { full_name: 'A' } })).status, 200)
  const deleted = await client.delete('/api/v1/landlord/listings/1')
  assert.deepEqual([calls[0].init.method, calls[1].init.method], ['PATCH', 'DELETE'])
  assert.equal(deleted.status, 204)
  assert.equal(deleted.data, null)
})

test('200/201/202/204 keep their status; Location and Retry-After are preserved', async () => {
  for (const status of [200, 201, 202]) {
    const { fetchImpl } = mockFetch(() => jsonResponse(status, { review_id: 'r' }, { Location: '/api/v1/reviews/r', 'Retry-After': '7' }))
    const response = await createApiClient({ fetchImpl }).post('/x', { json: {} })
    assert.equal(response.status, status)
    assert.equal(response.location, '/api/v1/reviews/r')
    assert.equal(response.retryAfterSeconds, 7)
    assert.equal(response.headers.get('Location'), '/api/v1/reviews/r')
  }
  const { fetchImpl } = mockFetch(() => new Response(null, { status: 204 }))
  assert.equal((await createApiClient({ fetchImpl }).delete('/x')).status, 204)
})

test('an empty 200 body is null data, not an error', async () => {
  const { fetchImpl } = mockFetch(() => new Response('', { status: 200 }))
  assert.equal((await createApiClient({ fetchImpl }).get('/x')).data, null)
})

for (const [status, code] of [[401, 'AUTHENTICATION_REQUIRED'], [403, 'FORBIDDEN'], [404, 'RESOURCE_NOT_ACCESSIBLE'], [409, 'IDEMPOTENCY_CONFLICT'], [422, 'VALIDATION_ERROR'], [429, 'RATE_LIMIT_EXCEEDED'], [503, 'DEPENDENCY_UNAVAILABLE']] as const) {
  test(`${status} ${code} is normalized into a structured ApiError with a safe message`, async () => {
    const { fetchImpl } = mockFetch(() => jsonResponse(status, envelope(code, 'SECRET internal backend detail', { field: 'x' }), status === 429 ? { 'Retry-After': '5' } : {}))
    await assert.rejects(createApiClient({ fetchImpl }).get('/x'), (error: unknown) => {
      assert.ok(isApiError(error) && error instanceof ApiError)
      assert.equal(error.kind, 'http')
      assert.equal(error.status, status)
      assert.equal(error.code, code)
      assert.equal(error.requestId, '5d0c1c5a-4f00-4c3b-8a3e-000000000001')
      assert.deepEqual(error.details, { field: 'x' })
      assert.equal(error.retryAfterSeconds, status === 429 ? 5 : null)
      assert.ok(error.message.length > 0 && !error.message.includes('SECRET'), 'the raw backend message must not be exposed')
      return true
    })
  })
}

test('an error without a valid envelope (HTML, plain text, bad JSON) still yields a structured error', async () => {
  for (const body of ['<html>Bad gateway</html>', 'not json', '{"error": 5}']) {
    const { fetchImpl } = mockFetch(() => new Response(body, { status: 502 }))
    await assert.rejects(createApiClient({ fetchImpl }).get('/x'), (error: unknown) => {
      assert.ok(isApiError(error))
      assert.equal(error.status, 502)
      assert.equal(error.code, 'HTTP_502')
      assert.equal(error.requestId, null)
      assert.equal(error.message.includes('Bad gateway'), false)
      return true
    })
  }
})

test('a success response with invalid JSON is an invalid_response error', async () => {
  const { fetchImpl } = mockFetch(() => new Response('{not json', { status: 200 }))
  await assert.rejects(createApiClient({ fetchImpl }).get('/x'), (error: unknown) => isApiError(error) && error.kind === 'invalid_response' && error.status === 200 && error.code === 'INVALID_RESPONSE')
})

test('a network failure becomes a network ApiError (status 0) and is NOT retried', async () => {
  const cause = new TypeError('fetch failed')
  const { calls, fetchImpl } = mockFetch(() => { throw cause })
  await assert.rejects(createApiClient({ fetchImpl }).post('/x', { json: {} }), (error: unknown) => {
    assert.ok(isApiError(error))
    assert.equal(error.kind, 'network')
    assert.equal(error.status, 0)
    assert.equal(error.code, 'NETWORK_ERROR')
    assert.equal(error.cause, cause)
    return true
  })
  assert.equal(calls.length, 1)
})

test('POST (and GET) are never retried automatically, whatever the status', async () => {
  for (const status of [429, 500, 503]) {
    const { calls, fetchImpl } = mockFetch(() => jsonResponse(status, envelope('X')))
    const client = createApiClient({ fetchImpl })
    await assert.rejects(client.post('/x', { json: {} }))
    await assert.rejects(client.get('/x'))
    assert.equal(calls.length, 2)
  }
})

test('a cancelled request rethrows the original abort error and the caller signal reaches fetch', async () => {
  const controller = new AbortController()
  const abortError = new DOMException('The operation was aborted.', 'AbortError')
  const { calls, fetchImpl } = mockFetch(() => { controller.abort(); throw abortError })
  await assert.rejects(createApiClient({ fetchImpl }).get('/x', { signal: controller.signal }), (error: unknown) => {
    assert.equal(error, abortError)
    assert.equal(isApiError(error), false)
    return true
  })
  // The client forwards the caller's cancellation through its own signal (it also carries the time limit).
  const forwarded = calls[0].init.signal as AbortSignal
  assert.equal(forwarded.aborted, true)
})

test('Idempotency-Key is passed through unchanged and never generated', async () => {
  const key = '3f2a0c1e-7b1d-4c58-9d3e-6a1f2b4c5d6e'
  const { calls, fetchImpl } = mockFetch(() => jsonResponse(202, { review_id: 'r' }))
  const client = createApiClient({ fetchImpl })
  await client.post('/api/v1/contracts/c/reviews', { json: {}, headers: { 'Idempotency-Key': key }, token: 'a.b.c' })
  await client.post('/api/v1/contracts/c/reviews', { json: {}, token: 'a.b.c' })
  assert.equal(calls[0].headers.get('Idempotency-Key'), key)
  assert.equal(calls[1].headers.has('Idempotency-Key'), false)
})

test('misuse is rejected before any request: foreign URLs, Authorization header, bad tokens, GET bodies', async () => {
  const { calls, fetchImpl } = mockFetch(() => jsonResponse(200, {}))
  const client = createApiClient({ baseUrl: 'http://localhost:8000', fetchImpl })
  await assert.rejects(client.get('https://evil.example/steal'), TypeError)
  await assert.rejects(client.get('//evil.example/steal'), TypeError)
  await assert.rejects(client.get('api/v1/rooms'), TypeError)
  await assert.rejects(client.get('/x', { headers: { Authorization: 'Bearer x' } }), TypeError)
  await assert.rejects(client.get('/x', { token: 'a b' }), TypeError)
  await assert.rejects(client.get('/x', { token: 'a\r\nX-Injected: 1' }), TypeError)
  await assert.rejects(client.request('/x', { method: 'GET', json: {} }), TypeError)
  await assert.rejects(client.post('/x', { json: {}, form: new FormData() }), TypeError)
  assert.equal(calls.length, 0)
})

test('tokens, bodies and responses are never logged', async () => {
  const spy = captureConsole()
  try {
    const { fetchImpl } = mockFetch((call) => (call.init.method === 'GET' ? jsonResponse(200, { secret: 'RESPONSE-SECRET' }) : jsonResponse(401, envelope('AUTHENTICATION_REQUIRED'))))
    const client = createApiClient({ fetchImpl })
    await client.get('/x', { token: 'TOKEN-SECRET.a.b' })
    await assert.rejects(client.post('/x', { json: { password: 'BODY-SECRET' }, token: 'TOKEN-SECRET.a.b' }))
  } finally {
    spy.restore()
  }
  assert.deepEqual(spy.lines, [])
})

test('the client returns structured 401 errors without redirecting or signing out', async () => {
  const { fetchImpl } = mockFetch(() => jsonResponse(401, envelope('AUTHENTICATION_REQUIRED')))
  const client = createApiClient({ fetchImpl })
  await assert.rejects(client.get('/api/v1/me', { token: 'expired.token.value' }), (error: unknown) => isApiError(error) && error.status === 401 && error.code === 'AUTHENTICATION_REQUIRED')
  assert.equal((globalThis as { location?: unknown }).location, undefined, 'no navigation side effect exists in this layer')
})
