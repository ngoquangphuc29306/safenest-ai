// MOCK_VERIFIED: fetch is mocked. These tests check the history/resume/timeout rules of the client code, not a real backend.
// Run from `frontend/`: node --test "tests/**/*.test.ts"
import assert from 'node:assert/strict'
import { test } from 'node:test'
import { ApiError, createApiClient, isApiError } from '../../src/lib/api/client.ts'
import { createHistoryApi, loadHistory, parseContractPage, parseDeletionAccepted, parseLatestReview } from '../../src/lib/api/historyApi.ts'
import { createReviewApi, parseReview } from '../../src/lib/api/reviewApi.ts'
import { pollReview } from '../../src/lib/api/pollReview.ts'

const C1 = '11111111-1111-4111-8111-111111111111'
const C2 = '11111111-1111-4111-8111-222222222222'
const C3 = '11111111-1111-4111-8111-333333333333'
const R1 = '22222222-2222-4222-8222-111111111111'
const R2 = '22222222-2222-4222-8222-222222222222'
const KEY = '33333333-3333-4333-8333-333333333333'
const contract = (id: string, name = 'hop-dong.pdf') => ({ contract_id: id, original_filename: name, detected_content_type: 'application/pdf', size_bytes: 1000, deletion_status: 'active', created_at: '2026-11-10T01:00:00Z' })
const incomplete = { summary: { incomplete_clauses: 2 }, items: [] }
const report11 = { schema_version: '1.1', input_quality: 'degraded', findings: [], coverage: incomplete, reference_passages: [] }
const review = (id: string, contractId: string, over: Record<string, unknown> = {}) =>
  ({ review_id: id, contract_id: contractId, status: 'queued', error_code: null, created_at: '2026-11-10T02:00:00Z', started_at: null, completed_at: null, report: null, ...over })
const json = (body: unknown, status = 200, headers: Record<string, string> = {}) => new Response(JSON.stringify(body), { status, headers })

type Call = { url: string; init: RequestInit; headers: Headers }
function backend(respond: (call: Call) => Response | Promise<Response>, token: string | null = 'T.o.k') {
  const calls: Call[] = []
  const fetchImpl = (async (input: string | URL | Request, init: RequestInit = {}) => {
    const call = { url: String(input), init, headers: new Headers(init.headers) }
    calls.push(call)
    return respond(call)
  }) as typeof fetch
  const client = createApiClient({ baseUrl: 'http://localhost:8000', fetchImpl })
  return { calls, history: createHistoryApi(async () => token, client), reviews: createReviewApi(async () => token, client) }
}
const live = () => new AbortController().signal

// ---- history -----------------------------------------------------------------------------------------------------------
test('history lists only what the backend returns and asks for the newest review of each contract', async () => {
  const { calls, history } = backend((call) => call.url.includes('/reviews')
    ? json({ items: [review(R1, call.url.includes(C1) ? C1 : C2, { status: 'needs_attention', report: report11 })], limit: 1, offset: 0, has_more: false })
    : json({ items: [contract(C1, 'a.pdf'), contract(C2, 'b.pdf')], limit: 20, offset: 0, has_more: true }))
  const { entries, hasMore } = await loadHistory(history, 0, live())
  assert.deepEqual(entries.map((e) => [e.contract.original_filename, e.review?.status, e.reviewError]), [['a.pdf', 'needs_attention', false], ['b.pdf', 'needs_attention', false]])
  assert.equal(hasMore, true)
  assert.equal(calls[0].url, 'http://localhost:8000/api/v1/contracts?limit=20&offset=0')
  assert.ok(calls.slice(1).every((c) => c.url.endsWith('/reviews?limit=1') && c.headers.get('Authorization') === 'Bearer T.o.k'))
  assert.equal(calls.length, 3, 'one list call and one review call per contract, nothing else')
})

test('an empty history is an empty list, not an error, and asks for no reviews', async () => {
  const { calls, history } = backend(() => json({ items: [], limit: 20, offset: 0, has_more: false }))
  assert.deepEqual(await loadHistory(history, 0, live()), { entries: [], hasMore: false })
  assert.equal(calls.length, 1)
})

test('the review of a contract is the backend\'s newest one (first item), and a review of ANOTHER contract is refused', () => {
  const page = { items: [review(R2, C1, { status: 'failed', error_code: 'PIPELINE_ERROR' }), review(R1, C1)], limit: 1, offset: 0, has_more: true }
  assert.equal(parseLatestReview(page, C1)?.review_id, R2)
  assert.equal(parseLatestReview({ items: [] }, C1), null)
  assert.throws(() => parseLatestReview({ items: [review(R1, C2)] }, C1), (e: unknown) => isApiError(e) && e.kind === 'invalid_response')
})

test('malformed contract pages are rejected instead of repaired', () => {
  for (const bad of [null, [], { items: 'x', has_more: false }, { items: [{ ...contract(C1), contract_id: 'nope' }], has_more: false }, { items: [contract(C1)] }])
    assert.throws(() => parseContractPage(bad), (e: unknown) => isApiError(e) && e.kind === 'invalid_response')
})

test('one unreadable review does not hide the other contracts; a 401 does stop everything', async () => {
  const partial = backend((call) => call.url.includes('/reviews')
    ? (call.url.includes(C2) ? json({ error: { code: 'X' } }, 500) : json({ items: [review(R1, C1)], limit: 1, offset: 0, has_more: false }))
    : json({ items: [contract(C1), contract(C2)], limit: 20, offset: 0, has_more: false }))
  const { entries } = await loadHistory(partial.history, 0, live())
  assert.deepEqual(entries.map((e) => [e.review?.review_id ?? null, e.reviewError]), [[R1, false], [null, true]])

  const expired = backend((call) => call.url.includes('/reviews') ? json({ error: { code: 'AUTHENTICATION_REQUIRED' } }, 401) : json({ items: [contract(C1)], limit: 20, offset: 0, has_more: false }))
  await assert.rejects(loadHistory(expired.history, 0, live()), (e: unknown) => isApiError(e) && e.status === 401)
})

test('history never calls the backend without a session, and rejects a non-UUID contract id before any request', async () => {
  const none = backend(() => json({}), null)
  await assert.rejects(none.history.listContracts(0), (e: unknown) => isApiError(e) && e.status === 401)
  await assert.rejects(none.history.latestReview(C1), (e: unknown) => isApiError(e) && e.status === 401)
  const ok = backend(() => json({}))
  await assert.rejects(ok.history.latestReview('../x'), TypeError)
  assert.equal(none.calls.length + ok.calls.length, 0)
})

test('deleteContract sends DELETE with the bearer token and returns the request id', async () => {
  const { calls, history } = backend(() => json({ deletion_request_id: R1, status_url: '/api/v1/deletion-requests/' + R1 }, 202))
  assert.deepEqual(await history.deleteContract(C1), { deletionRequestId: R1 })
  assert.equal(calls.length, 1)
  assert.equal(calls[0].init.method, 'DELETE')
  assert.ok(calls[0].url.endsWith(`/api/v1/contracts/${C1}`))
  assert.equal(calls[0].headers.get('Authorization'), 'Bearer T.o.k')
  assert.equal(calls[0].init.body ?? null, null)
})

test('deleteContract refuses a non-UUID id without any request', async () => {
  const { calls, history } = backend(() => json({}))
  await assert.rejects(history.deleteContract('../x'), TypeError)
  assert.equal(calls.length, 0)
})

test('deleteContract without a session is a 401 ApiError and sends nothing', async () => {
  const { calls, history } = backend(() => json({}), null)
  await assert.rejects(history.deleteContract(C1), (e: unknown) => isApiError(e) && e.status === 401)
  assert.equal(calls.length, 0)
})

test('parseDeletionAccepted rejects a body without a UUID deletion_request_id', () => {
  for (const bad of [{}, { deletion_request_id: 'x' }])
    assert.throws(() => parseDeletionAccepted(bad), (e: unknown) => isApiError(e) && e.kind === 'invalid_response')
})

test('deleteContract keeps 404 RESOURCE_NOT_ACCESSIBLE as an ApiError', async () => {
  const { history } = backend(() => json({ error: { code: 'RESOURCE_NOT_ACCESSIBLE' } }, 404))
  await assert.rejects(history.deleteContract(C1), (e: unknown) => isApiError(e) && e.status === 404 && e.code === 'RESOURCE_NOT_ACCESSIBLE')
})

test('cancelling the history load stops the review requests', async () => {
  const controller = new AbortController()
  const { calls, history } = backend((call) => {
    if (call.url.includes('/reviews')) controller.abort()
    return json({ items: [contract(C1), contract(C2), contract(C3)], limit: 20, offset: 0, has_more: false })
  })
  await loadHistory(history, 0, controller.signal, 1).catch(() => undefined)
  assert.ok(calls.length <= 2, `no request after the abort (saw ${calls.length})`)
})

// ---- what the report keeps saying --------------------------------------------------------------------------------------
test('a stored review keeps its incomplete clauses and its needs_attention status; it is never promoted to completed', () => {
  const parsed = parseReview(review(R1, C1, { status: 'needs_attention', report: { ...report11, coverage: { summary: { incomplete_clauses: 2, risk_accepted: 5 }, items: [] } } }))
  assert.equal(parsed.status, 'needs_attention')
  assert.equal((parsed.report as unknown as { coverage: { summary: { incomplete_clauses: number } } }).coverage.summary.incomplete_clauses, 2)
  // a "completed" review must carry an acceptable report: a degraded one is refused rather than shown as finished
  assert.throws(() => parseReview(review(R1, C1, { status: 'completed', report: report11 })), (e: unknown) => isApiError(e) && e.kind === 'invalid_response')
})

test('reference passages stay "not verified": an item that claims otherwise is dropped, not shown', () => {
  const passage = { passage_id: 'ref-1', finding_id: 'finding-1', contract_article_number: 4, document_title: 'Bộ luật', document_number: '91/2015/QH13', document_type: 'Bộ luật', article_number: '481', article_heading: 'Điều 481', clause_number: null, point_label: null, excerpt: 'Nội dung', excerpt_truncated: false, effective_from: null, source_url: 'https://example.org/x', source_check: 'source_snapshot_checked', structure_review_pending: false, corpus_version: 'v', applicability: 'not_verified' }
  const parsed = parseReview(review(R1, C1, { status: 'needs_attention', report: { ...report11, reference_passages: [passage, { ...passage, passage_id: 'ref-2', applicability: 'verified' }] } }))
  const passages = (parsed.report as unknown as { reference_passages: Array<{ applicability: string }> }).reference_passages
  assert.deepEqual(passages.map((p) => p.applicability), ['not_verified'])
})

// ---- network reliability -----------------------------------------------------------------------------------------------
test('a request that never answers ends as REQUEST_TIMEOUT (a network error), not as a cancellation', async () => {
  const stalled = (async (_input: string | URL | Request, init: RequestInit = {}) =>
    new Promise<Response>((_resolve, reject) => init.signal?.addEventListener('abort', () => reject(new DOMException('aborted', 'AbortError'))))) as typeof fetch
  const client = createApiClient({ fetchImpl: stalled })
  await assert.rejects(client.get('/api/v1/reviews/x', { timeoutMs: 20 }), (e: unknown) => isApiError(e) && e.kind === 'network' && e.code === 'REQUEST_TIMEOUT')
})

test('the caller cancelling wins over the timeout and is rethrown as is', async () => {
  const controller = new AbortController()
  const stalled = (async (_input: string | URL | Request, init: RequestInit = {}) =>
    new Promise<Response>((_resolve, reject) => init.signal?.addEventListener('abort', () => reject(new DOMException('aborted', 'AbortError'))))) as typeof fetch
  const pending = createApiClient({ fetchImpl: stalled }).get('/x', { signal: controller.signal, timeoutMs: 5_000 })
  controller.abort()
  await assert.rejects(pending, (e: unknown) => !(e instanceof ApiError) && (e as Error).name === 'AbortError')
})

test('a fast answer does not leave a timer that fires later', async () => {
  const client = createApiClient({ fetchImpl: (async () => json({ ok: true })) as typeof fetch })
  const response = await client.get('/x', { timeoutMs: 30 })
  assert.deepEqual(response.data, { ok: true })
  await new Promise((resolve) => setTimeout(resolve, 60)) // would surface as an unhandled abort if the timer survived
})

test('polling honours Retry-After from the server (capped) and never starts a second review', async () => {
  const waits: number[] = []
  let polls = 0
  const { calls, reviews } = backend((call) => {
    if (call.init.method === 'POST') return json({ review_id: R1, contract_id: C1, status: 'queued', status_url: '/x' }, 202)
    polls += 1
    if (polls === 1) return json({ error: { code: 'RATE_LIMIT_EXCEEDED' } }, 429, { 'Retry-After': '7' })
    if (polls === 2) return json({ error: { code: 'DEPENDENCY_UNAVAILABLE' } }, 503, { 'Retry-After': '9999' })
    return json(review(R1, C1, { status: 'needs_attention', report: report11 }))
  })
  const accepted = await reviews.createReview(C1, KEY)
  const done = await pollReview({
    get: (signal) => reviews.getReview(accepted.review_id, signal), signal: live(), onUpdate: () => undefined,
    sleep: async (ms) => { waits.push(ms) }, intervalMs: 1, slowIntervalMs: 1, maxConsecutiveErrors: 5,
  })
  assert.equal(done?.status, 'needs_attention')
  assert.ok(waits[0] >= 7000 && waits[1] >= 60_000 && waits[1] <= 60_000 + 1, `waits ${waits}`)
  assert.equal(calls.filter((c) => c.init.method === 'POST').length, 1, 'polling and its retries create no review')
})

test('retrying createReview after a network failure reuses the Idempotency-Key, so the backend replays instead of duplicating', async () => {
  let attempt = 0
  const { calls, reviews } = backend((call) => {
    attempt += 1
    if (attempt === 1) throw new TypeError('network down')
    return json({ review_id: R1, contract_id: C1, status: 'queued', status_url: '/x' }, 200, { Location: call.url })
  })
  await assert.rejects(reviews.createReview(C1, KEY), (e: unknown) => isApiError(e) && e.kind === 'network')
  const replay = await reviews.createReview(C1, KEY)
  assert.equal(replay.created, false)
  assert.deepEqual(calls.map((c) => c.headers.get('Idempotency-Key')), [KEY, KEY])
})
