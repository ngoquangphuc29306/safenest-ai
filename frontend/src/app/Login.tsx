import { useState, type FormEvent } from 'react'
import '../Login.css'
import SmallBrandLogo from './SmallBrandLogo'

type LoginProps = {
  onBack: () => void
  onRegister: () => void
  onForgotPassword: () => void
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

export function GoogleIcon() {
  return (
    <svg width="20" height="20" viewBox="0 0 24 24" aria-hidden="true">
      <path fill="#4285F4" d="M22.6 12.25c0-.73-.07-1.25-.21-1.8H12v3.9h6.1a5.4 5.4 0 0 1-2.26 3.55v2.65h3.43c2-1.84 3.33-4.55 3.33-8.3Z" />
      <path fill="#34A853" d="M12 23c2.97 0 5.46-.98 7.27-2.45l-3.43-2.65c-.95.64-2.18 1.02-3.84 1.02a6.88 6.88 0 0 1-6.46-4.77H2v2.73A11 11 0 0 0 12 23Z" />
      <path fill="#FBBC05" d="M5.54 14.15A6.7 6.7 0 0 1 5.18 12c0-.75.13-1.48.36-2.15V7.12H2a11 11 0 0 0 0 9.76l3.54-2.73Z" />
      <path fill="#EA4335" d="M12 5.08c1.62 0 3.06.56 4.2 1.65l3.15-3.15A10.72 10.72 0 0 0 12 1 11 11 0 0 0 2 7.12l3.54 2.73A6.88 6.88 0 0 1 12 5.08Z" />
    </svg>
  )
}

function Login({ onBack, onRegister, onForgotPassword }: LoginProps) {
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('abcd123@')
  const [showPassword, setShowPassword] = useState(false)
  const [feedback, setFeedback] = useState('')

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setFeedback(username.trim() && password ? 'Đăng nhập hiện chưa khả dụng.' : 'Vui lòng nhập tên đăng nhập và mật khẩu.')
  }

  return (
    <main className="login" aria-label="Đăng nhập SafeNest">
      <button className="login__back" type="button" aria-label="Quay lại giới thiệu" onClick={onBack}>
        <BackArrowIcon />
      </button>
      <SmallBrandLogo className="login__logo" />

      <h1 className="login__title">Đăng nhập</h1>
      <p className="login__intro">Chào mừng bạn quay trở lại với SafeNest</p>

      <form className="login__form" onSubmit={handleSubmit} noValidate>
        <div className="login__field login__field--username">
          <label htmlFor="login-username">Tên đăng nhập</label>
          <input
            id="login-username"
            type="text"
            name="username"
            autoComplete="username"
            placeholder="SDT/email"
            value={username}
            onChange={(event) => setUsername(event.target.value)}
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
              onChange={(event) => setPassword(event.target.value)}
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
        <button className="login__submit" type="submit">Đăng nhập</button>
      </form>

      <div className="login__divider" aria-hidden="true"><span>hoặc</span></div>
      <button className="login__google" type="button" onClick={() => setFeedback('Đăng nhập Google hiện chưa khả dụng.')}>
        <GoogleIcon />
        Tiếp tục với Google
      </button>
      <p className="login__feedback" role="status">{feedback}</p>
      <p className="login__register">Chưa có tài khoản? <button type="button" onClick={onRegister}>Đăng ký ngay</button></p>
    </main>
  )
}

export default Login
