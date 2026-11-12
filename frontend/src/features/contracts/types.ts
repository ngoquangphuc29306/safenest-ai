import type { ReviewResponse, ReviewStatus } from '../contract-review/types'

/**
 * Frontend list item. The contract list API (`GET /contracts`) returns only the file fields; the review fields below come
 * from the review DTO (`GET /reviews/{id}`). There is no overall risk verdict and no score: do not invent one here.
 */
export interface SavedContractRecord {
  id: string
  fileName: string
  fileSizeLabel?: string
  savedAt: string
  /** Real history only: the ISO timestamp `savedAt` was formatted from (for `<time dateTime>`). */
  savedAtIso?: string
  pageCount?: number
  /** Lifecycle status of the latest review, when the record has one. */
  reviewStatus?: ReviewStatus
  /** The stored review (same DTO as the API); its report may be null. */
  review?: ReviewResponse
  /** Real history only: id of the backend's newest review of this contract (what "open" navigates to). */
  reviewId?: string
  /** Real history only: the contract is listed but its review could not be read just now. */
  reviewUnavailable?: boolean
  /** True for development placeholders; they are labelled as examples in the UI. */
  isSample?: boolean
}
