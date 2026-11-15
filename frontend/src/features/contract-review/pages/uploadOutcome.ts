import { isApiError } from '../../../lib/api/client.ts'

/** Statuses a gateway or the server sends when it may have stored the upload but could not answer for it. */
const AMBIGUOUS_STATUSES = new Set([408, 502, 503, 504])

/**
 * Whether a failed upload may still have created the contract on the server: the answer was lost (network error, timeout),
 * unusable (invalid response) or came from a gateway/overload status. A definite refusal (4xx, 500) stored nothing.
 */
export function isUploadOutcomeUnknown(error: unknown): boolean {
  if (!isApiError(error)) return false
  if (error.kind === 'network' || error.kind === 'invalid_response') return true
  return AMBIGUOUS_STATUSES.has(error.status)
}
