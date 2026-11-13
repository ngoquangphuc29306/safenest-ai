// Real review flow for a signed-in user: upload -> create review (stable Idempotency-Key) -> poll until a terminal status.
// Nothing here fabricates data: the review shown is whatever the backend returned, validated by `parseReview`.
// Retrying with the same file reuses the contract and the key, so a retry can never create a second review or pay twice.
import { useCallback, useEffect, useRef, useState } from 'react'
import { isApiError } from '../../lib/api/client'
import { createReviewApi, newIdempotencyKey } from '../../lib/api/reviewApi'
import { PollTimeoutError, pollReview } from '../../lib/api/pollReview'
import { getAccessToken } from '../../lib/auth/session'
import { isUploadOutcomeUnknown } from './pages/uploadOutcome'
import type { ReviewResponse } from './types'

const reviewApi = createReviewApi(getAccessToken)

export type LiveReviewState =
  | { phase: 'idle' }
  | { phase: 'working'; step: 'upload' | 'create' | 'open'; fileName: string }
  | { phase: 'review'; review: ReviewResponse; fileName: string }
  /** `uploadOutcomeUnknown`: the upload step failed in a way that may still have stored the contract (see isUploadOutcomeUnknown). */
  | { phase: 'error'; message: string; uploadOutcomeUnknown?: boolean }

/** Fixed, user-safe wording per failure; server messages and codes are never shown. */
export function describeFailure(error: unknown): string {
  if (error instanceof PollTimeoutError) return 'Việc rà soát đang mất nhiều thời gian hơn dự kiến. Bạn có thể quay lại sau và thử lại.'
  if (isApiError(error)) {
    if (error.kind === 'network') return 'Không kết nối được máy chủ SafeNest. Vui lòng kiểm tra mạng rồi thử lại.'
    if (error.kind === 'invalid_response') return 'Máy chủ trả về dữ liệu không hợp lệ. Vui lòng thử lại sau.'
    if (error.status === 401) return 'Phiên đăng nhập đã hết hạn. Vui lòng đăng nhập lại.'
    if (error.status === 404) return 'Không tìm thấy báo cáo này. Báo cáo có thể đã bị xóa hoặc không thuộc tài khoản của bạn.'
    if (error.code === 'REQUEST_TIMEOUT') return 'Máy chủ phản hồi quá chậm. Vui lòng thử lại.'
    if (error.status === 413) return 'Tệp vượt quá giới hạn 20 MiB.'
    if (error.status === 415) return 'Tệp không hợp lệ hoặc không được hỗ trợ (chỉ PDF, JPG, PNG hợp lệ).'
    if (error.status === 422) return 'Tệp không hợp lệ. Vui lòng chọn tệp khác.'
    if (error.status === 429) return `Bạn thao tác quá nhanh. Vui lòng thử lại sau${error.retryAfterSeconds ? ` ${error.retryAfterSeconds} giây` : ' ít phút'}.`
    if (error.status === 503 && error.code === 'FEATURE_NOT_ENABLED') return 'Tính năng rà soát hợp đồng chưa được bật trên máy chủ.'
    if (error.status >= 500) return 'Dịch vụ tạm thời không khả dụng. Vui lòng thử lại sau.'
  }
  return 'Không thể hoàn tất yêu cầu. Vui lòng thử lại.'
}

interface Attempt {
  file: File
  contractId: string | null
  key: string
}

export function useLiveReview() {
  const [state, setState] = useState<LiveReviewState>({ phase: 'idle' })
  const controller = useRef<AbortController | null>(null)
  const attempt = useRef<Attempt | null>(null)
  const alive = useRef(true)
  /** Set only while the network upload itself is pending (read at click time, not from the last render). */
  const uploading = useRef<AbortController | null>(null)

  useEffect(() => {
    alive.current = true
    return () => {
      alive.current = false
      controller.current?.abort()
    }
  }, [])

  const reset = useCallback(() => {
    controller.current?.abort()
    controller.current = null
    attempt.current = null
    setState({ phase: 'idle' })
  }, [])

  const start = useCallback(async (file: File) => {
    controller.current?.abort()
    const mine = new AbortController()
    controller.current = mine
    const publish = (next: LiveReviewState) => { if (alive.current && !mine.signal.aborted) setState(next) }
    // The same file keeps its contract and key (retry-safe); a different file starts a fresh attempt.
    if (attempt.current?.file !== file) attempt.current = { file, contractId: null, key: newIdempotencyKey() }
    const current = attempt.current
    let failedStep: 'upload' | 'later' = 'upload'
    try {
      if (!current.contractId) {
        publish({ phase: 'working', step: 'upload', fileName: file.name })
        uploading.current = mine
        try {
          current.contractId = (await reviewApi.uploadContract(file, mine.signal)).contract_id
        } finally {
          if (uploading.current === mine) uploading.current = null
        }
      }
      failedStep = 'later'
      publish({ phase: 'working', step: 'create', fileName: file.name })
      const accepted = await reviewApi.createReview(current.contractId, current.key, mine.signal)
      await pollReview({
        get: (signal) => reviewApi.getReview(accepted.review_id, signal),
        signal: mine.signal,
        onUpdate: (review) => publish({ phase: 'review', review, fileName: file.name }),
      })
    } catch (error) {
      if (mine.signal.aborted) return
      publish(failedStep === 'upload'
        ? { phase: 'error', message: describeFailure(error), uploadOutcomeUnknown: isUploadOutcomeUnknown(error) }
        : { phase: 'error', message: describeFailure(error) })
    }
  }, [])

  /** Opens an EXISTING review of the signed-in user (no upload, no new review): poll it until terminal. The backend enforces ownership. */
  const resume = useCallback(async (reviewId: string, fileName: string) => {
    controller.current?.abort()
    const mine = new AbortController()
    controller.current = mine
    attempt.current = null
    const publish = (next: LiveReviewState) => { if (alive.current && !mine.signal.aborted) setState(next) }
    publish({ phase: 'working', step: 'open', fileName })
    try {
      await pollReview({
        get: (signal) => reviewApi.getReview(reviewId, signal),
        signal: mine.signal,
        onUpdate: (review) => publish({ phase: 'review', review, fileName }),
      })
    } catch (error) {
      if (mine.signal.aborted) return
      publish({ phase: 'error', message: describeFailure(error) })
    }
  }, [])

  /**
   * Stops the network upload, and only that: once the upload has finished the review request may already be on the wire, and
   * the API has no cancel, so a late tap is ignored (returns false) instead of hiding a review the server may have accepted.
   */
  const cancelUpload = useCallback((): boolean => {
    if (!uploading.current) return false
    reset()
    return true
  }, [reset])

  return { state, start, reset, resume, cancelUpload }
}
