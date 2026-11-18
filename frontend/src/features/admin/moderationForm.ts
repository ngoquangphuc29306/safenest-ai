// Pure rules of the moderation form. The backend re-checks everything; this only keeps the submit button honest.
import { isApiError } from '../../lib/api/client.ts'
import { describeLandlordError } from '../landlord/landlordErrors.ts'
import type { ModerationDecision } from '../../lib/api/adminApi.ts'

export const REASON_MAX = 200

/** `approved` needs no reason; the other decisions need 1-200 characters after trim. */
export function canSubmit(decision: ModerationDecision, reason: string): boolean {
  if (decision === 'approved') return true
  const length = reason.trim().length
  return length >= 1 && length <= REASON_MAX
}

export function moderationErrorText(error: unknown): string {
  if (isApiError(error) && error.status === 409) return 'Tin này đã được xử lý bởi người khác.'
  if (isApiError(error) && error.status === 403) return 'Tài khoản không có quyền quản trị.'
  return describeLandlordError(error)
}
