import { useState, type FormEvent } from 'react'
import '../Login.css'
import SmallBrandLogo from './SmallBrandLogo'
import type { ActionResult } from '../lib/auth/actions'

type LoginProps = {
  onBack: () => void
  onRegister: () => void
  onForgotPassword: () => void
  onSignIn: (email: string, password: string) => Promise<ActionResult>
  /** Why the user is back here (e.g. the session expired). */
  notice?: string
}

export function BackArrowIcon() {
  return (
    <svg viewBox="0 0 24 24" width="24" height="24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M20 12H4m7-7-7 7 7 7" />
    </svg>
  )
}

export function VisibilityIcon({ visible }: { visible: boolean }) {
  return visible ? (
    <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M2 12s3.5-5 10-5 10 5 10 5-3.5 5-10 5-10-5-10-5Z" />
      <circle cx="12" cy="12" r="2.5" />
    </svg>
  ) : (
    <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M3 3 21 21M10.6 7.1A11 11 0 0 1 12 7c6.5 0 10 5 10 5a16 16 0 0 1-3.2 3.2M6.1 8.1C3.5 9.7 2 12 2 12s3.5 5 10 5c1.2 0 2.3-.2 3.3-.5" />
      <path d="M10 10a2.8 2.8 0 0 0 4 4" />
    </svg>
  )
}

function Login({ onBack, onRegister, onForgotPassword, onSignIn, notice }: LoginProps) {
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [showPassword, setShowPassword] = useState(false)
  const [feedback, setFeedback] = useState('')
  const [busy, setBusy] = useState(false)

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (busy) return
    if (!email.trim() || !password) {
      setFeedback('Vui lòng nhập email và mật khẩu.')
      document.getElementById(email.trim() ? 'login-password' : 'login-username')?.focus()
      return
    }
    setBusy(true)
    setFeedback('')
    const result = await onSignIn(email, password)
    // On success the app switches screens (this component unmounts); only a failure stays here.
    if (!result.ok) {
      setBusy(false)
      setPassword('')
      setFeedback(result.message)
    }
  }

  return (
    <main className="login" aria-label="Đăng nhập SafeNest">
      <header className="auth-header">
        <button className="login__back" type="button" aria-label="Quay lại giới thiệu" onClick={onBack}>
          <BackArrowIcon />
        </button>
        <SmallBrandLogo className="small-brand-logo--flow" />
      </header>

      <h1 className="login__title">Đăng nhập</h1>
      <p className="login__intro">Chào mừng bạn quay trở lại với SafeNest</p>

      <form className="login__form" onSubmit={handleSubmit} noValidate>
        <div className="login__field login__field--username">
          <label htmlFor="login-username">Email</label>
          <input
            id="login-username"
            type="email"
            name="email"
            autoComplete="username"
            inputMode="email"
            placeholder="email@example.com"
            value={email}
            aria-invalid={Boolean(feedback) || undefined}
            aria-describedby={feedback ? 'login-error' : undefined}
            onChange={(event) => { setEmail(event.target.value); setFeedback('') }}
          />
        </div>

        <div className="login__field login__field--password">
          <label htmlFor="login-password">Mật Khẩu</label>
          <div className="login__password-box">
            <input
              id="login-password"
              type={showPassword ? 'text' : 'password'}
              name="password"
              autoComplete="current-password"
              value={password}
              aria-invalid={Boolean(feedback) || undefined}
              aria-describedby={feedback ? 'login-error' : undefined}
              onChange={(event) => { setPassword(event.target.value); setFeedback('') }}
            />
            <button
              className="login__visibility"
              type="button"
              aria-label={showPassword ? 'Ẩn mật khẩu' : 'Hiện mật khẩu'}
              aria-pressed={showPassword}
              onClick={() => setShowPassword((visible) => !visible)}
            >
              <VisibilityIcon visible={showPassword} />
            </button>
          </div>
        </div>

        <button className="login__forgot" type="button" onClick={onForgotPassword}>Quên mật khẩu?</button>
        <button className="login__submit" type="submit" disabled={busy} aria-busy={busy}>{busy ? 'Đang đăng nhập…' : 'Đăng nhập'}</button>
        {/* Errors sit next to the form they belong to and are tied to both fields; a session notice is only a status. */}
        {feedback && <p className="login__feedback login__feedback--error" id="login-error" role="alert">{feedback}</p>}
        {/* Always present, so the session notice is written into an existing live region. */}
        <div role="status">{!feedback && notice && <p className="login__feedback">{notice}</p>}</div>
      </form>

      <p className="login__register">Chưa có tài khoản? <button type="button" onClick={onRegister}>Đăng ký ngay</button></p>
    </main>
  )
}

export default Login
