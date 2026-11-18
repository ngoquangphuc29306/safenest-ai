// Review history of the signed-in user, from endpoints that already exist (docs/api/API_CONTRACT.md):
//   GET /api/v1/contracts?limit&offset                -> ContractPage (only the caller's contracts that are still accessible)
//   GET /api/v1/contracts/{id}/reviews?limit=1        -> ReviewPage, newest first (created_at DESC)
// Nothing is guessed: the review shown for a contract is the first item the backend returns, validated by `parseReview`.
//
// Note: relative imports in `src/lib` carry the `.ts` extension so `frontend/tests` can run them with `node --test`.
import { ApiError, api as defaultClient, type ApiClient } from './client.ts'
import { parseReview } from './reviewApi.ts'
import type { ReviewResponse } from '../../features/contract-review/types.ts'

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i
export const HISTORY_PAGE_SIZE = 20

export interface ContractSummary {
  contract_id: string
  original_filename: string
  size_bytes: number
  created_at: string
}

export interface ContractPageResult {
  items: ContractSummary[]
  hasMore: boolean
}

/** One history row: the contract and the backend's latest review of it (null when it has none). */
export interface HistoryEntry {
  contract: ContractSummary
  review: ReviewResponse | null
}

function invalid(): ApiError {
  return new ApiError({ kind: 'invalid_response', status: 200, code: 'INVALID_RESPONSE' })
}

function record(value: unknown): Record<string, unknown> | null {
  return typeof value === 'object' && value !== null && !Array.isArray(value) ? (value as Record<string, unknown>) : null
}

export function parseContractPage(data: unknown): ContractPageResult {
  const page = record(data)
  if (!page || !Array.isArray(page.items) || typeof page.has_more !== 'boolean') throw invalid()
  const items = page.items.map((raw): ContractSummary => {
    const r = record(raw)
    if (!r || typeof r.contract_id !== 'string' || !UUID.test(r.contract_id) || typeof r.original_filename !== 'string'
      || typeof r.size_bytes !== 'number' || !Number.isSafeInteger(r.size_bytes) || typeof r.created_at !== 'string') throw invalid()
    return { contract_id: r.contract_id, original_filename: r.original_filename, size_bytes: r.size_bytes, created_at: r.created_at }
  })
  return { items, hasMore: page.has_more }
}

/** The newest review of a contract, or null. The ReviewPage is newest-first, so the choice is the backend's, not ours. */
export function parseLatestReview(data: unknown, contractId: string): ReviewResponse | null {
  const page = record(data)
  if (!page || !Array.isArray(page.items)) throw invalid()
  if (page.items.length === 0) return null
  const review = parseReview(page.items[0])
  if (review.contract_id !== contractId) throw invalid()
  return review
}

/** 202 body of DELETE /contracts/{id}: only the deletion request id is needed (completion is not implied). */
export function parseDeletionAccepted(data: unknown): { deletionRequestId: string } {
  const body = record(data)
  if (!body || typeof body.deletion_request_id !== 'string' || !UUID.test(body.deletion_request_id)) throw invalid()
  return { deletionRequestId: body.deletion_request_id }
}

export function createHistoryApi(getToken: () => Promise<string | null>, client: ApiClient = defaultClient) {
  async function token(): Promise<string> {
    const value = await getToken()
    if (!value) throw new ApiError({ kind: 'http', status: 401, code: 'AUTHENTICATION_REQUIRED' })
    return value
  }

  return {
    async listContracts(offset: number, signal?: AbortSignal): Promise<ContractPageResult> {
      const response = await client.get('/api/v1/contracts', { query: { limit: HISTORY_PAGE_SIZE, offset }, token: await token(), signal })
      return parseContractPage(response.data)
    },
    async latestReview(contractId: string, signal?: AbortSignal): Promise<ReviewResponse | null> {
      if (!UUID.test(contractId)) throw new TypeError('Invalid contract id')
      const response = await client.get(`/api/v1/contracts/${contractId}/reviews`, { query: { limit: 1 }, token: await token(), signal })
      return parseLatestReview(response.data, contractId)
    },
    async deleteContract(contractId: string, signal?: AbortSignal): Promise<{ deletionRequestId: string }> {
      if (!UUID.test(contractId)) throw new TypeError('Invalid contract id')
      const response = await client.delete(`/api/v1/contracts/${contractId}`, { token: await token(), signal })
      return parseDeletionAccepted(response.data)
    },
  }
}

/**
 * Loads one page of contracts and the latest review of each, a few at a time. A contract whose review cannot be read
 * still appears (review null, `reviewError` true): one failure never hides the rest of the list.
 */
export async function loadHistory(
  api: ReturnType<typeof createHistoryApi>,
  offset: number,
  signal: AbortSignal,
  concurrency = 4,
): Promise<{ entries: Array<HistoryEntry & { reviewError: boolean }>; hasMore: boolean }> {
  const page = await api.listContracts(offset, signal)
  const entries: Array<HistoryEntry & { reviewError: boolean }> = page.items.map((contract) => ({ contract, review: null, reviewError: false }))
  let next = 0
  async function worker() {
    while (next < entries.length && !signal.aborted) {
      const entry = entries[next++]
      try {
        entry.review = await api.latestReview(entry.contract.contract_id, signal)
      } catch (error) {
        if (signal.aborted) return
        if (error instanceof ApiError && error.status === 401) throw error // the session ended: say so, do not show a half list
        entry.reviewError = true
      }
    }
  }
  await Promise.all(Array.from({ length: Math.min(concurrency, entries.length) }, worker))
  return { entries, hasMore: page.hasMore }
}
