// Supabase Auth operations used by the login / register / recovery screens. Every function returns a result object, never
// throws, never logs, and never returns an SDK message (messages are fixed Vietnamese text per failure code). Login and
// recovery answers are deliberately uniform so they do not reveal whether an email is registered.
//
// Note: relative imports in `src/lib` carry the `.ts` extension so `frontend/tests` can run them with `node --test`.
import type { AuthError, Session, User } from '@supabase/supabase-js'
import { getSupabaseClient, getSupabaseConfigStatus, type SupabaseConfigResult } from './supabaseClient.ts'

export type AuthFailureCode =
  | 'unconfigured'
  | 'invalid_credentials'
  | 'email_not_confirmed'
  | 'rate_limited'
  | 'network'
  | 'weak_password'
  | 'user_exists'
  | 'invalid_email'
  | 'signup_disabled'
  | 'same_password'
  | 'session_invalid'
  | 'unknown'

export type ActionResult<T = null> = { ok: true; value: T } | { ok: false; code: AuthFailureCode; message: string }

export const authFailureMessage: Record<AuthFailureCode, string> = {
  unconfigured: 'Xác thực chưa được cấu hình trong môi trường này.',
  invalid_credentials: 'Email hoặc mật khẩu không đúng.',
  email_not_confirmed: 'Email chưa được xác nhận. Hãy mở thư xác nhận trong hộp thư của bạn.',
  rate_limited: 'Bạn thao tác quá nhiều lần. Vui lòng thử lại sau ít phút.',
  network: 'Không thể kết nối tới dịch vụ xác thực. Vui lòng thử lại.',
  weak_password: 'Mật khẩu chưa đủ mạnh. Hãy dùng mật khẩu dài hơn và khó đoán hơn.',
  user_exists: 'Email này đã được đăng ký. Hãy đăng nhập hoặc đặt lại mật khẩu.',
  invalid_email: 'Địa chỉ email không hợp lệ.',
  signup_disabled: 'Hiện chưa mở đăng ký tài khoản mới.',
  same_password: 'Mật khẩu mới phải khác mật khẩu hiện tại.',
  session_invalid: 'Phiên đăng nhập không hợp lệ hoặc đã hết hạn. Hãy yêu cầu liên kết mới.',
  unknown: 'Đã xảy ra lỗi. Vui lòng thử lại sau.',
}

/** Maps an SDK error to a failure code using only its stable `code`/`status`/`name`; the SDK message is never read. */
export function failureCodeOf(error: unknown): AuthFailureCode {
  const { code, status, name } = (typeof error === 'object' && error !== null ? error : {}) as { code?: unknown; status?: unknown; name?: unknown }
  switch (code) {
    case 'invalid_credentials': return 'invalid_credentials'
    case 'email_not_confirmed': return 'email_not_confirmed'
    case 'over_request_rate_limit':
    case 'over_email_send_rate_limit': return 'rate_limited'
    case 'weak_password': return 'weak_password'
    case 'user_already_exists':
    case 'email_exists': return 'user_exists'
    case 'email_address_invalid':
    case 'validation_failed': return 'invalid_email'
    case 'signup_disabled':
    case 'email_provider_disabled': return 'signup_disabled'
    case 'same_password': return 'same_password'
    case 'session_not_found':
    case 'session_expired':
    case 'bad_jwt':
    case 'not_authenticated': return 'session_invalid'
    default: break
  }
  if (status === 429) return 'rate_limited'
  if (name === 'AuthRetryableFetchError' || status === 0 || (typeof status === 'number' && status >= 500)) return 'network'
  return 'unknown'
}

function failure(code: AuthFailureCode): ActionResult<never> {
  return { ok: false, code, message: authFailureMessage[code] }
}

/** The part of the SDK this module calls; the real `SupabaseClient` satisfies it structurally. */
export interface AuthActionsClientLike {
  auth: {
    signInWithPassword(credentials: { email: string; password: string }): Promise<{ data: { session: Session | null }; error: AuthError | null }>
    signUp(credentials: { email: string; password: string; options?: { data?: Record<string, unknown>; emailRedirectTo?: string } }): Promise<{
      data: { session: Session | null; user: User | null }
      error: AuthError | null
    }>
    resetPasswordForEmail(email: string, options?: { redirectTo?: string }): Promise<{ error: AuthError | null }>
    updateUser(attributes: { password: string }): Promise<{ error: AuthError | null }>
  }
}

export interface AuthActionsDeps {
  getClient: () => AuthActionsClientLike | null
  getConfigStatus: () => SupabaseConfigResult
  /** Where Supabase sends the user back after confirming an email or opening a recovery link. Same origin as the app. */
  redirectUrl: () => string | undefined
}

export interface SignUpInput {
  email: string
  password: string
  fullName: string
  phone: string
}

export function createAuthActions(deps: AuthActionsDeps) {
  function client(): AuthActionsClientLike | null {
    return deps.getConfigStatus().configured ? deps.getClient() : null
  }

  async function guard<T>(run: (sdk: AuthActionsClientLike) => Promise<ActionResult<T>>): Promise<ActionResult<T>> {
    const sdk = client()
    if (!sdk) return failure('unconfigured')
    try {
      return await run(sdk)
    } catch (error) {
      return failure(failureCodeOf(error))
    }
  }

  /** Email + password only: phone/username login is not enabled in the Supabase setup. */
  function signIn(email: string, password: string): Promise<ActionResult> {
    return guard(async (sdk) => {
      const { data, error } = await sdk.auth.signInWithPassword({ email: email.trim(), password })
      if (error) return failure(failureCodeOf(error))
      return data.session ? { ok: true, value: null } : failure('unknown')
    })
  }

  /**
   * Registers the account. `sessionCreated` is true only when Supabase returned a session (email confirmation disabled);
   * otherwise the user must confirm the email first. An already-registered email under confirmation is reported exactly
   * like a new one, so the response does not reveal which emails exist.
   */
  function signUp(input: SignUpInput): Promise<ActionResult<{ sessionCreated: boolean }>> {
    return guard(async (sdk) => {
      const { data, error } = await sdk.auth.signUp({
        email: input.email.trim(),
        password: input.password,
        options: { data: { full_name: input.fullName.trim(), phone: input.phone.trim() }, emailRedirectTo: deps.redirectUrl() },
      })
      if (error) return failure(failureCodeOf(error))
      return { ok: true, value: { sessionCreated: data.session !== null } }
    })
  }

  /** Sends the recovery email. Success only means "requested": the user still has to open the link and set a password. */
  function requestPasswordReset(email: string): Promise<ActionResult> {
    return guard(async (sdk) => {
      const { error } = await sdk.auth.resetPasswordForEmail(email.trim(), { redirectTo: deps.redirectUrl() })
      // Unknown emails get the same answer as known ones; only transport/limit failures are reported.
      if (error) {
        const code = failureCodeOf(error)
        return code === 'unknown' || code === 'invalid_credentials' ? { ok: true, value: null } : failure(code)
      }
      return { ok: true, value: null }
    })
  }

  /** Completes recovery (or changes the password of the current session). Needs an active session from the recovery link. */
  function updatePassword(password: string): Promise<ActionResult> {
    return guard(async (sdk) => {
      const { error } = await sdk.auth.updateUser({ password })
      return error ? failure(failureCodeOf(error)) : { ok: true, value: null }
    })
  }

  return { signIn, signUp, requestPasswordReset, updatePassword }
}

export type AuthActions = ReturnType<typeof createAuthActions>

const actions = createAuthActions({
  getClient: getSupabaseClient,
  getConfigStatus: getSupabaseConfigStatus,
  redirectUrl: () => (typeof window === 'undefined' ? undefined : `${window.location.origin}/`),
})

export const signIn = actions.signIn
export const signUp = actions.signUp
export const requestPasswordReset = actions.requestPasswordReset
export const updatePassword = actions.updatePassword
