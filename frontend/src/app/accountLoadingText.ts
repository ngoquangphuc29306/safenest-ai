// Pure text/time rules for the account-loading screens, kept apart from React so `frontend/tests` can run them in Node.

export const SLOW_HINT_MS = 8_000
export const ESCAPE_HINT_MS = 20_000

export type LoadingHint = 'none' | 'slow' | 'escape'

/** What the "loading account" screen shows after `elapsedMs`: nothing extra, a slow-start explanation, or also a sign-out button. */
export function loadingHint(elapsedMs: number): LoadingHint {
  if (elapsedMs >= ESCAPE_HINT_MS) return 'escape'
  return elapsedMs >= SLOW_HINT_MS ? 'slow' : 'none'
}

/** Shown after SLOW_HINT_MS. States only what is observed (no answer yet), never a cause. */
export const SLOW_HINT_TEXT = 'Máy chủ đang phản hồi chậm. Có thể mất thêm một lúc, đôi khi tới 1–2 phút. Vui lòng không đóng ứng dụng.'

/** `code` is the ApiError code (e.g. REQUEST_TIMEOUT): a slow server is not the same as a lost connection. */
export function accountErrorMessage(httpStatus: number, code?: string): string {
  if (httpStatus === 403) return 'Tài khoản của bạn chưa được phép dùng chức năng này.'
  if (code === 'REQUEST_TIMEOUT') return 'Máy chủ phản hồi quá chậm. Vui lòng thử lại.'
  if (httpStatus === 0) return 'Không kết nối được tới máy chủ. Hãy kiểm tra mạng rồi thử lại.'
  if (httpStatus === 502 || httpStatus === 503 || httpStatus === 504) return 'Máy chủ tạm thời không khả dụng. Vui lòng thử lại sau ít phút.'
  if (httpStatus >= 500) return 'Máy chủ gặp lỗi. Vui lòng thử lại.'
  return 'Không thể tải thông tin tài khoản. Vui lòng thử lại.'
}
