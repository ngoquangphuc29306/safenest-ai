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
