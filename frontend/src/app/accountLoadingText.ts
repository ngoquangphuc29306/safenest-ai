// Pure text/time rules for the account-loading screens, kept apart from React so `frontend/tests` can run them in Node.

export const SLOW_HINT_MS = 8_000
export const ESCAPE_HINT_MS = 20_000

export type LoadingHint = 'none' | 'slow' | 'escape'

/** What the "loading account" screen shows after `elapsedMs`: nothing extra, a slow-start explanation, or also a sign-out button. */
export function loadingHint(elapsedMs: number): LoadingHint {
  if (elapsedMs >= ESCAPE_HINT_MS) return 'escape'
  return elapsedMs >= SLOW_HINT_MS ? 'slow' : 'none'
}

export function accountErrorMessage(httpStatus: number): string {
  if (httpStatus === 403) return 'Tài khoản của bạn chưa được phép dùng chức năng này.'
  if (httpStatus === 0 || httpStatus >= 500) return 'Máy chủ chưa phản hồi (có thể đang khởi động). Vui lòng thử lại.'
  return 'Không thể tải thông tin tài khoản. Vui lòng thử lại.'
}
