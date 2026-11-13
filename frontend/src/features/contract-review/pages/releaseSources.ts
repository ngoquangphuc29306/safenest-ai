import { isTerminal } from '../../../lib/api/reviewApi.ts'
import type { ReviewStatus } from '../types.ts'
import type { LiveReviewState } from '../useLiveReview.ts'

/**
 * Whether the chosen file/pages, prepared PDF and acknowledgement can be dropped on their own (Back and a new source drop
 * them too). Only once the review is terminal: while it is queued/processing a polling failure is retried with the very
 * same File (same contract, same Idempotency-Key), so the sources must survive.
 */
export function shouldReleaseSources(phase: LiveReviewState['phase'], reviewStatus?: ReviewStatus): boolean {
  return phase === 'review' && reviewStatus !== undefined && isTerminal(reviewStatus)
}
