// Polls `GET /api/v1/reviews/{id}` until the review reaches a terminal status.
// Transient failures (network, 5xx, 429) are retried a bounded number of times; anything else (401/403/404/invalid response) stops at once.
// A cancelled signal stops the loop without reporting a failure. Pure of React/DOM so it is tested in Node.
//
// Note: relative imports in `src/lib` carry the `.ts` extension so `frontend/tests` can run them with `node --test`.
import { isApiError } from './client.ts'
import { isTerminal } from './reviewApi.ts'
import type { ReviewResponse } from '../../features/contract-review/types.ts'

export interface PollOptions {
  get: (signal: AbortSignal) => Promise<ReviewResponse>
  signal: AbortSignal
  onUpdate: (review: ReviewResponse) => void
  /** Wait between polls; injectable for tests. Must reject (or return early) when the signal aborts. */
  sleep?: (ms: number, signal: AbortSignal) => Promise<void>
  intervalMs?: number
  /** Interval used after `slowAfterMs` (a long AI review does not need a 3 s poll). */
  slowIntervalMs?: number
  slowAfterMs?: number
  /** Overall budget; the backend lease for one review is about 22 minutes, so the default is a little longer. */
  maxMs?: number
  maxConsecutiveErrors?: number
  now?: () => number
}

export class PollTimeoutError extends Error {
  constructor() {
    super('Review polling timed out')
    this.name = 'PollTimeoutError'
  }
}

const defaultSleep = (ms: number, signal: AbortSignal) =>
  new Promise<void>((resolve) => {
    const timer = setTimeout(done, ms)
    function done() { clearTimeout(timer); signal.removeEventListener('abort', done); resolve() }
    signal.addEventListener('abort', done, { once: true })
  })

function transient(error: unknown): boolean {
  if (!isApiError(error)) return false
  return error.kind === 'network' || error.status === 429 || error.status >= 500
}

/** Resolves with the terminal review, or `null` when cancelled. Rejects with the last error or a `PollTimeoutError`. */
export async function pollReview(options: PollOptions): Promise<ReviewResponse | null> {
  const sleep = options.sleep ?? defaultSleep
  const interval = options.intervalMs ?? 3000
  const slowInterval = options.slowIntervalMs ?? 6000
  const slowAfter = options.slowAfterMs ?? 60_000
  const maxMs = options.maxMs ?? 25 * 60_000
  const maxErrors = options.maxConsecutiveErrors ?? 5
  const now = options.now ?? Date.now
  const started = now()
  let errors = 0
  for (;;) {
    let serverDelay = 0
    if (options.signal.aborted) return null
    try {
      const review = await options.get(options.signal)
      if (options.signal.aborted) return null
      errors = 0
      options.onUpdate(review)
      if (isTerminal(review.status)) return review
    } catch (error) {
      if (options.signal.aborted) return null
      if (!transient(error) || ++errors > maxErrors) throw error
      serverDelay = isApiError(error) && error.retryAfterSeconds ? Math.min(error.retryAfterSeconds, 60) * 1000 : 0
    }
    if (now() - started > maxMs) throw new PollTimeoutError()
    const elapsed = now() - started
    const retryAfter = errors > 0 ? Math.min(30, 2 ** errors) * 1000 : 0
    // A server `Retry-After` (429/503) is honoured, capped at 60 s, and never shortens the backoff.
    await sleep(Math.max(elapsed > slowAfter ? slowInterval : interval, retryAfter, serverDelay), options.signal)
  }
}
