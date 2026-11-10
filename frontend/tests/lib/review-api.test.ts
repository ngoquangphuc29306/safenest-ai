// MOCK_VERIFIED: fetch is mocked; this checks the DTO contracts, the lifecycle matrix and the polling rules, not a real backend.
import assert from 'node:assert/strict'
import { test } from 'node:test'
import { ApiError, createApiClient, isApiError } from '../../src/lib/api/client.ts'
import { createReviewApi, isTerminal, newIdempotencyKey, parseReview } from '../../src/lib/api/reviewApi.ts'
import { PollTimeoutError, pollReview } from '../../src/lib/api/pollReview.ts'
import type { ReviewResponse } from '../../src/features/contract-review/types.ts'

const CID = '11111111-1111-4111-8111-111111111111'
const RID = '22222222-2222-4222-8222-222222222222'
const KEY = '33333333-3333-4333-8333-333333333333'
const base = { review_id: RID, contract_id: CID, created_at: '2026-11-08T10:00:00Z', started_at: null, completed_at: null }
const report10 = { schema_version: '1.0', input_quality: 'acceptable', findings: [] }
const report11 = { schema_version: '1.1', input_quality: 'acceptable', findings: [], coverage: { summary: {} } }
const dto = (over: Record<string, unknown>) => ({ ...base, status: 'queued', error_code: null, report: null, ...over })

test('parseReview accepts every legal status/error/report combination of the backend matrix', () => {
  for (const ok of [
    dto({}), dto({ status: 'processing', started_at: '2026-11-08T10:00:01Z' }),
    dto({ status: 'completed', report: report10 }), dto({ status: 'completed', report: report11 }),
    dto({ status: 'needs_attention', report: { ...report10, input_quality: 'degraded' } }),
    dto({ status: 'needs_attention', error_code: 'DOCUMENT_UNREADABLE' }),
    dto({ status: 'failed', error_code: 'PIPELINE_ERROR' }), dto({ status: 'failed', error_code: 'LLM_TIMEOUT' }),
    dto({ status: 'cancelled', error_code: 'REVIEW_CANCELLED' }),
  ]) assert.ok(parseReview(ok))
  assert.equal(parseReview(dto({ status: 'completed', report: report11 })).report?.schema_version, '1.1')
})

test('parseReview rejects violations instead of guessing', () => {
  const bad = [
    null, [], 'x', dto({ status: 'weird' }), dto({ review_id: 'nope' }), dto({ created_at: 5 }),
    dto({ status: 'queued', report: report10 }), dto({ status: 'processing', error_code: 'PIPELINE_ERROR' }),
    dto({ status: 'completed' }), dto({ status: 'completed', report: { ...report10, input_quality: 'degraded' } }),
    dto({ status: 'completed', report: report10, error_code: 'PIPELINE_ERROR' }),
    dto({ status: 'needs_attention' }), dto({ status: 'failed', error_code: 'DOCUMENT_UNREADABLE' }), dto({ status: 'failed' }),
    dto({ status: 'cancelled' }), dto({ status: 'completed', report: { schema_version: '2.0', input_quality: 'acceptable', findings: [] } }),
    dto({ status: 'completed', report: { schema_version: '1.1', input_quality: 'acceptable', findings: [] } }), // 1.1 needs its coverage ledger
    dto({ status: 'completed', report: { schema_version: '1.0', input_quality: 'acceptable' } }), dto({ error_code: 'MADE_UP' }),
  ]
  for (const value of bad) assert.throws(() => parseReview(value), (e: unknown) => isApiError(e) && e.kind === 'invalid_response')
})

test('isTerminal is false only while a review is still being produced', () => {
  assert.deepEqual((['queued', 'processing', 'completed', 'needs_attention', 'failed', 'cancelled'] as const).map(isTerminal), [false, false, true, true, true, true])
})

test('newIdempotencyKey only yields UUID v4 values (the backend refuses anything else)', () => {
  assert.match(newIdempotencyKey(), /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i)
  assert.throws(() => newIdempotencyKey(() => '11111111-1111-1111-8111-111111111111'), TypeError)
})

type Call = { url: string; init: RequestInit; headers: Headers }
function api(respond: (call: Call) => Response, token: string | null = 'T.o.k') {
  const calls: Call[] = []
  const fetchImpl = (async (input: string | URL | Request, init: RequestInit = {}) => {
    const call = { url: String(input), init, headers: new Headers(init.headers) }
    calls.push(call)
    return respond(call)
  }) as typeof fetch
  return { calls, review: createReviewApi(async () => token, createApiClient({ baseUrl: 'http://localhost:8000', fetchImpl })) }
}
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status })

test('uploadContract sends multipart with the Bearer token and returns only the non-secret contract fields', async () => {
  const { calls, review } = api(() => json({ contract_id: CID, original_filename: 'a.pdf', detected_content_type: 'application/pdf', size_bytes: 12, deletion_status: 'active', created_at: 'x' }, 201))
  const out = await review.uploadContract(new File(['%PDF-1.4'], 'a.pdf', { type: 'application/pdf' }))
  assert.deepEqual(out, { contract_id: CID, original_filename: 'a.pdf', detected_content_type: 'application/pdf', size_bytes: 12 })
  assert.equal(calls[0].url, 'http://localhost:8000/api/v1/contracts')
  assert.equal(calls[0].init.method, 'POST')
  assert.ok(calls[0].init.body instanceof FormData)
  assert.equal(calls[0].headers.get('Authorization'), 'Bearer T.o.k')
  assert.equal(calls[0].headers.get('Content-Type'), null, 'the browser must set the multipart boundary itself')
})

test('createReview sends an empty JSON object, the Idempotency-Key and distinguishes 202 (created) from 200 (replay)', async () => {
  let status = 202
  const { calls, review } = api(() => json({ review_id: RID, contract_id: CID, status: 'queued', status_url: `/api/v1/reviews/${RID}` }, status))
  const first = await review.createReview(CID, KEY)
  status = 200
  const replay = await review.createReview(CID, KEY)
  assert.deepEqual([first.created, replay.created, first.review_id], [true, false, RID])
  assert.equal(calls[0].url, `http://localhost:8000/api/v1/contracts/${CID}/reviews`)
  assert.equal(calls[0].init.body, '{}')
  assert.equal(calls[0].headers.get('Idempotency-Key'), KEY)
  await assert.rejects(review.createReview(CID, '11111111-1111-1111-8111-111111111111'), TypeError)
  await assert.rejects(review.createReview('../x', KEY), TypeError)
})

test('getReview validates the DTO; no token means no request and a structured 401', async () => {
  const ok = api(() => json(dto({ status: 'completed', report: report11 })))
  assert.equal((await ok.review.getReview(RID)).status, 'completed')
  assert.equal(ok.calls[0].url, `http://localhost:8000/api/v1/reviews/${RID}`)
  const bad = api(() => json(dto({ status: 'completed' })))
  await assert.rejects(bad.review.getReview(RID), (e: unknown) => isApiError(e) && e.kind === 'invalid_response')
  const none = api(() => json({}), null)
  for (const run of [() => none.review.getReview(RID), () => none.review.createReview(CID, KEY), () => none.review.uploadContract(new File(['x'], 'a.pdf'))])
    await assert.rejects(run(), (e: unknown) => isApiError(e) && e.status === 401 && e.code === 'AUTHENTICATION_REQUIRED')
  assert.equal(none.calls.length, 0)
})

test('backend errors reach the caller as structured, message-free ApiErrors (413/415/429/503)', async () => {
  for (const [status, code] of [[413, 'FILE_TOO_LARGE'], [415, 'UNSUPPORTED_MEDIA_TYPE'], [429, 'RATE_LIMITED'], [503, 'FEATURE_NOT_ENABLED']] as const) {
    const { review } = api(() => json({ error: { code, message: 'SECRET /storage/path', request_id: 'r', details: {} } }, status))
    await assert.rejects(review.uploadContract(new File(['x'], 'a.pdf')), (e: unknown) => {
      assert.ok(e instanceof ApiError); assert.equal(e.status, status); assert.equal(e.code, code); assert.equal(e.message.includes('SECRET'), false); return true
    })
  }
})

// ---------------------------------------------------------------- polling
const R = (status: ReviewResponse['status'], over: Partial<ReviewResponse> = {}) => parseReview(dto({ status, ...(status === 'completed' ? { report: report10 } : {}), ...(status === 'failed' ? { error_code: 'PIPELINE_ERROR' } : {}), ...over }))
const instant = async () => {}
const live = () => new AbortController().signal

test('pollReview reports every update and stops at the first terminal status', async () => {
  const seq = [R('queued'), R('processing'), R('processing'), R('completed')]; const seen: string[] = []; let calls = 0
  const done = await pollReview({ get: async () => seq[calls++], signal: live(), onUpdate: (r) => seen.push(r.status), sleep: instant })
  assert.equal(done?.status, 'completed'); assert.deepEqual(seen, ['queued', 'processing', 'processing', 'completed']); assert.equal(calls, 4)
})

test('pollReview retries transient failures (network, 429, 503) and recovers', async () => {
  const errors = [new ApiError({ kind: 'network', status: 0, code: 'NETWORK_ERROR' }), new ApiError({ kind: 'http', status: 429, code: 'RATE_LIMITED' }), new ApiError({ kind: 'http', status: 503, code: 'X' })]
  let i = 0; const waits: number[] = []
  const done = await pollReview({ get: async () => { if (i < 3) throw errors[i++]; return R('failed') }, signal: live(), onUpdate: () => {}, sleep: async (ms) => { waits.push(ms) } })
  assert.equal(done?.status, 'failed'); assert.ok(waits[1] > waits[0], 'backs off after consecutive errors')
})

test('pollReview stops immediately on non-transient errors (401, 404, invalid response)', async () => {
  for (const error of [new ApiError({ kind: 'http', status: 401, code: 'AUTHENTICATION_REQUIRED' }), new ApiError({ kind: 'http', status: 404, code: 'NOT_FOUND' }), new ApiError({ kind: 'invalid_response', status: 200, code: 'INVALID_RESPONSE' })]) {
    let calls = 0
    await assert.rejects(pollReview({ get: async () => { calls++; throw error }, signal: live(), onUpdate: () => {}, sleep: instant }), (e) => e === error)
    assert.equal(calls, 1)
  }
})

test('pollReview gives up after too many consecutive transient errors, and after the overall budget', async () => {
  let calls = 0
  await assert.rejects(pollReview({ get: async () => { calls++; throw new ApiError({ kind: 'network', status: 0, code: 'NETWORK_ERROR' }) }, signal: live(), onUpdate: () => {}, sleep: instant, maxConsecutiveErrors: 3 }), isApiError)
  assert.equal(calls, 4)
  let clock = 0
  await assert.rejects(pollReview({ get: async () => R('processing'), signal: live(), onUpdate: () => {}, sleep: async (ms) => { clock += ms }, now: () => clock, maxMs: 10_000 }), PollTimeoutError)
})

test('cancellation stops polling quietly: no further requests, no update after abort, resolves null', async () => {
  const controller = new AbortController(); let calls = 0; const seen: string[] = []
  const result = await pollReview({
    get: async () => { calls++; return R('processing') }, signal: controller.signal, onUpdate: (r) => { seen.push(r.status); if (seen.length === 2) controller.abort() },
    sleep: instant,
  })
  assert.equal(result, null); assert.equal(calls, 2)
  const late = new AbortController()
  const out = await pollReview({ get: async () => { late.abort(); return R('completed') }, signal: late.signal, onUpdate: () => assert.fail('update after abort'), sleep: instant })
  assert.equal(out, null)
})
