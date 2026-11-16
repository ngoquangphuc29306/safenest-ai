// MOCK_VERIFIED: fetch is mocked. Binary (blob) responses of the shared API client, used for owner listing images.
import assert from 'node:assert/strict'
import { test } from 'node:test'
import { createApiClient, isApiError } from '../../src/lib/api/client.ts'

type Call = { url: string; init: RequestInit; headers: Headers }
function mockFetch(respond: (call: Call) => Response) {
  const calls: Call[] = []
  const fetchImpl = (async (input: string | URL | Request, init: RequestInit = {}) => {
    const call = { url: String(input), init, headers: new Headers(init.headers) }
    calls.push(call)
    return respond(call)
  }) as typeof fetch
  return { calls, fetchImpl }
}
const envelope = (code: string) => ({ error: { code, message: 'SECRET', request_id: 'r' } })

test('responseType blob returns the bytes with the same token, URL and an image Accept header', async () => {
  const { calls, fetchImpl } = mockFetch(() => new Response(new Uint8Array([1, 2, 3]), { status: 200, headers: { 'Content-Type': 'image/png' } }))
  const client = createApiClient({ baseUrl: 'http://localhost:8000', fetchImpl })
  const response = await client.get('/api/v1/x/content', { token: 'a.b.c', responseType: 'blob' })
  assert.equal(response.data, null)
  assert.equal(response.blob?.size, 3)
  assert.equal(response.blob?.type, 'image/png')
  assert.equal(calls[0].url, 'http://localhost:8000/api/v1/x/content')
  assert.equal(calls[0].headers.get('Authorization'), 'Bearer a.b.c')
  assert.equal(calls[0].headers.get('Accept'), 'image/jpeg, image/png, application/json')
})

test('a failed blob request still yields the structured error envelope', async () => {
  const { fetchImpl } = mockFetch(() => new Response(JSON.stringify(envelope('RESOURCE_NOT_ACCESSIBLE')), { status: 404 }))
  await assert.rejects(createApiClient({ fetchImpl }).get('/x', { responseType: 'blob' }),
    (e: unknown) => isApiError(e) && e.status === 404 && e.code === 'RESOURCE_NOT_ACCESSIBLE')
})

test('a body that is lost while reading is a network error, not a half image', async () => {
  const { fetchImpl } = mockFetch(() => ({ ok: true, status: 200, headers: new Headers(), blob: async () => { throw new Error('reset') } }) as unknown as Response)
  await assert.rejects(createApiClient({ fetchImpl }).get('/x', { responseType: 'blob' }), (e: unknown) => isApiError(e) && e.kind === 'network')
})

test('JSON requests have no blob and keep the JSON Accept header', async () => {
  const { calls, fetchImpl } = mockFetch(() => new Response('{}', { status: 200 }))
  const response = await createApiClient({ fetchImpl }).get('/x')
  assert.equal(response.blob, undefined)
  assert.equal(calls[0].headers.get('Accept'), 'application/json')
})
