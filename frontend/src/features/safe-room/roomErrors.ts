// Safe Vietnamese wording for tenant-side room requests. Server messages are never shown.
import { isApiError } from '../../lib/api/client.ts'
import { describeLandlordError, isFeatureDisabled } from '../landlord/landlordErrors.ts'

const GENERIC = 'Đã xảy ra lỗi. Vui lòng thử lại sau.'

/** Public reads (list, detail). Network, timeout, bad data, busy and 5xx use the same wording as the landlord screens. */
export function describeRoomError(error: unknown): string {
  // The landlord wording for 401/403/404/409/… and its media note are about the landlord's own listing: not used here.
  if (isApiError(error) && error.kind === 'http' && error.status !== 429 && (error.status < 500 || isFeatureDisabled(error))) return GENERIC
  return describeLandlordError(error)
}

/** "45 giây", "2 phút" (rounded up), or "ít phút" when the server gave no Retry-After. */
function waitText(seconds: number | null): string {
  if (!seconds) return 'ít phút'
  return seconds < 60 ? `${seconds} giây` : `${Math.ceil(seconds / 60)} phút`
}

/** `GET /rooms/{id}/contact`: the backend answers 404 both when the listing is not public and when the phone is not shared. */
export function describeContactError(error: unknown): string {
  if (isApiError(error) && error.kind === 'http') {
    if (error.status === 401) return 'Phiên đăng nhập đã hết hạn. Vui lòng đăng nhập lại.'
    if (error.status === 404) return 'Chủ trọ chưa chia sẻ số điện thoại hoặc tin không còn công khai.'
    if (error.status === 429) return `Bạn đã xem quá nhiều số liên hệ. Thử lại sau ${waitText(error.retryAfterSeconds)}.`
  }
  return describeRoomError(error)
}
