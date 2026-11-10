// Backend contract/review endpoints (docs/api/API_CONTRACT.md; OpenAPI `ContractCreated`, `ReviewAccepted`,
// `VersionedContractReviewResponse`):
//   POST /api/v1/contracts                  multipart `file`            -> ContractCreated (201)
//   POST /api/v1/contracts/{id}/reviews     JSON {} + Idempotency-Key  -> ReviewAccepted (202 created / 200 replay)
//   GET  /api/v1/reviews/{id}                                          -> VersionedContractReviewResponse
// The review DTO is validated against the backend's own lifecycle matrix; a report is never invented, defaulted or repaired here.
//
// Note: relative imports in `src/lib` carry the `.ts` extension so `frontend/tests` can run them with `node --test`.
import { ApiError, api as defaultClient, type ApiClient } from './client.ts'
import type { ReviewResponse, ReviewStatus } from '../../features/contract-review/types.ts'
import { parseReferencePassages } from './referencePassages.ts'

const STATUSES: readonly string[] = ['queued', 'processing', 'completed', 'needs_attention', 'failed', 'cancelled']
const ERRORS: readonly string[] = ['DOCUMENT_UNREADABLE', 'SCHEMA_VALIDATION_FAILED', 'LLM_TIMEOUT', 'PIPELINE_ERROR', 'REVIEW_CANCELLED']
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i

export interface UploadedContract {
  contract_id: string
  original_filename: string
  detected_content_type: string
  size_bytes: number
}

export interface AcceptedReview {
  review_id: string
  contract_id: string
  status: ReviewStatus
  /** True when the backend created a new review (202); false when the Idempotency-Key replayed an existing one (200). */
  created: boolean
}

/** A 20 MiB upload on a slow phone connection needs far longer than an API read (the default is 120 s). */
export const UPLOAD_TIMEOUT_MS = 180_000

export const isTerminal = (status: ReviewStatus): boolean => status !== 'queued' && status !== 'processing'

function invalidResponse(status = 200): ApiError {
  return new ApiError({ kind: 'invalid_response', status, code: 'INVALID_RESPONSE' })
}

function record(value: unknown): Record<string, unknown> | null {
  return typeof value === 'object' && value !== null && !Array.isArray(value) ? (value as Record<string, unknown>) : null
}

export function parseUploadedContract(data: unknown): UploadedContract {
  const r = record(data)
  if (!r || typeof r.contract_id !== 'string' || !UUID.test(r.contract_id)) throw invalidResponse(201)
  if (typeof r.original_filename !== 'string' || typeof r.detected_content_type !== 'string') throw invalidResponse(201)
  if (typeof r.size_bytes !== 'number' || !Number.isSafeInteger(r.size_bytes) || r.size_bytes < 1) throw invalidResponse(201)
  return { contract_id: r.contract_id, original_filename: r.original_filename, detected_content_type: r.detected_content_type, size_bytes: r.size_bytes }
}

function parseStatus(value: unknown): ReviewStatus {
  if (typeof value !== 'string' || !STATUSES.includes(value)) throw invalidResponse()
  return value as ReviewStatus
}

/** Validates the DTO and the backend's status/error/report matrix. Anything unexpected is an `invalid_response`. */
export function parseReview(data: unknown): ReviewResponse {
  const r = record(data)
  if (!r) throw invalidResponse()
  const status = parseStatus(r.status)
  if (typeof r.review_id !== 'string' || !UUID.test(r.review_id) || typeof r.contract_id !== 'string' || !UUID.test(r.contract_id)) throw invalidResponse()
  const error = r.error_code ?? null
  if (error !== null && (typeof error !== 'string' || !ERRORS.includes(error))) throw invalidResponse()
  for (const key of ['created_at']) if (typeof r[key] !== 'string') throw invalidResponse()
  for (const key of ['started_at', 'completed_at']) if (r[key] !== null && r[key] !== undefined && typeof r[key] !== 'string') throw invalidResponse()
  const reportValue = r.report ?? null
  const report = reportValue === null ? null : record(reportValue)
  if (reportValue !== null) {
    // Light structural check only; the UI renders the typed report and the backend already validated it end to end.
    const versionOk = report?.schema_version === '1.0' || (report?.schema_version === '1.1' && record(report.coverage) !== null)
    if (!report || !versionOk || !Array.isArray(report.findings) || typeof report.input_quality !== 'string') throw invalidResponse()
  }
  // Reference passages are an optional, additive extra of 1.1: validated item by item (malformed ones dropped, never repaired).
  const parsedReport = report && report.schema_version === '1.1' && 'reference_passages' in report
    ? { ...report, reference_passages: parseReferencePassages(report.reference_passages) }
    : report
  const quality = report ? report.input_quality : null
  const valid =
    status === 'queued' || status === 'processing' ? report === null && error === null
    : status === 'completed' ? report !== null && quality === 'acceptable' && error === null
    : status === 'needs_attention' ? (report === null && error === 'DOCUMENT_UNREADABLE') || (report !== null && quality === 'degraded' && error === null)
    : status === 'failed' ? report === null && (error === 'SCHEMA_VALIDATION_FAILED' || error === 'LLM_TIMEOUT' || error === 'PIPELINE_ERROR')
    : report === null && error === 'REVIEW_CANCELLED'
  if (!valid) throw invalidResponse()
  return {
    review_id: r.review_id,
    contract_id: r.contract_id,
    status,
    error_code: error as ReviewResponse['error_code'],
    created_at: r.created_at as string,
    started_at: (r.started_at as string | null | undefined) ?? null,
    completed_at: (r.completed_at as string | null | undefined) ?? null,
    report: parsedReport as unknown as ReviewResponse['report'],
  }
}

export function parseAcceptedReview(data: unknown, httpStatus: number): AcceptedReview {
  const r = record(data)
  if (!r || typeof r.review_id !== 'string' || !UUID.test(r.review_id) || typeof r.contract_id !== 'string' || !UUID.test(r.contract_id)) throw invalidResponse(httpStatus)
  return { review_id: r.review_id, contract_id: r.contract_id, status: parseStatus(r.status), created: httpStatus === 202 }
}

/** A UUID v4 for `Idempotency-Key` (the backend refuses any other version). */
export function newIdempotencyKey(random: () => string = () => crypto.randomUUID()): string {
  const key = random()
  if (!/^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i.test(key)) throw new TypeError('Idempotency-Key must be a UUID v4')
  return key
}

export function createReviewApi(getToken: () => Promise<string | null>, client: ApiClient = defaultClient) {
  async function token(): Promise<string> {
    const value = await getToken()
    if (!value) throw new ApiError({ kind: 'http', status: 401, code: 'AUTHENTICATION_REQUIRED' })
    return value
  }

  return {
    async uploadContract(file: File, signal?: AbortSignal): Promise<UploadedContract> {
      const form = new FormData()
      form.append('file', file, file.name)
      return parseUploadedContract((await client.post('/api/v1/contracts', { form, token: await token(), signal, timeoutMs: UPLOAD_TIMEOUT_MS })).data)
    },
    async createReview(contractId: string, idempotencyKey: string, signal?: AbortSignal): Promise<AcceptedReview> {
      if (!UUID.test(contractId)) throw new TypeError('Invalid contract id')
      const key = newIdempotencyKey(() => idempotencyKey)
      const response = await client.post(`/api/v1/contracts/${contractId}/reviews`, { json: {}, headers: { 'Idempotency-Key': key }, token: await token(), signal })
      return parseAcceptedReview(response.data, response.status)
    },
    async getReview(reviewId: string, signal?: AbortSignal): Promise<ReviewResponse> {
      if (!UUID.test(reviewId)) throw new TypeError('Invalid review id')
      return parseReview((await client.get(`/api/v1/reviews/${reviewId}`, { token: await token(), signal })).data)
    },
  }
}

export type ReviewApi = ReturnType<typeof createReviewApi>
