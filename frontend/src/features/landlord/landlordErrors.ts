// Safe Vietnamese wording for landlord API failures (D12). Server messages, tokens and storage paths are never shown.
import { isApiError } from '../../lib/api/client.ts'

export const MEDIA_DISABLED_NOTE = 'Máy chủ chưa bật tính năng ảnh phòng. Bạn vẫn có thể lưu và gửi tin không có ảnh.'

export function isFeatureDisabled(error: unknown): boolean {
  return isApiError(error) && error.status === 503 && error.code === 'FEATURE_NOT_ENABLED'
}

export function isSessionExpired(error: unknown): boolean {
  return isApiError(error) && error.status === 401
}

export function retryText(seconds: number | null): string {
  return seconds ? `${seconds} giây` : 'ít phút'
}

export function describeLandlordError(error: unknown): string {
  if (!isApiError(error)) return 'Đã xảy ra lỗi. Vui lòng thử lại sau.'
  if (error.kind === 'network') return error.code === 'REQUEST_TIMEOUT' ? 'Máy chủ phản hồi quá chậm. Vui lòng thử lại.' : 'Không kết nối được tới máy chủ. Hãy kiểm tra mạng rồi thử lại.'
  if (error.kind === 'invalid_response') return 'Máy chủ trả về dữ liệu không hợp lệ. Vui lòng thử lại sau.'
  if (error.status === 401) return 'Phiên đăng nhập đã hết hạn. Vui lòng đăng nhập lại.'
  if (error.status === 403) return 'Tài khoản chưa có quyền Chủ trọ.'
  if (error.status === 404) return 'Không tìm thấy tin đăng.'
  if (error.status === 409) return 'Tin đăng đã thay đổi trạng thái, vui lòng tải lại.'
  if (error.status === 413) return 'Ảnh vượt quá 5 MB.'
  if (error.status === 415) return 'Chỉ nhận ảnh JPEG hoặc PNG.'
  if (error.status === 422) return 'Thông tin chưa hợp lệ. Vui lòng kiểm tra lại các mục và thử lại.'
  if (error.status === 429) return `Máy chủ đang bận, thử lại sau ${retryText(error.retryAfterSeconds)}.`
  if (isFeatureDisabled(error)) return MEDIA_DISABLED_NOTE
  if (error.status >= 500) return 'Máy chủ tạm thời không khả dụng. Vui lòng thử lại sau ít phút.'
  return 'Đã xảy ra lỗi. Vui lòng thử lại sau.'
}

/** How one failed upload affects the rest of the queue: a busy server, a lost session, a lost connection or a disabled feature stop it. */
export function uploadFailure(error: unknown): { message: string; stop: boolean; featureDisabled: boolean } {
  const featureDisabled = isFeatureDisabled(error)
  const stop = featureDisabled || (isApiError(error) && (error.status === 401 || error.status === 403 || error.status === 429 || error.kind === 'network'))
  return { message: describeLandlordError(error), stop, featureDisabled }
}
