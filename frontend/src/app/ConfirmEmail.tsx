import '../ForgotPassword.css'
import SmallBrandLogo from './SmallBrandLogo'
import { BackArrowIcon } from './Login'

type ConfirmEmailProps = {
  email: string
  onLogin: () => void
}

// Shown after sign-up when Supabase did not return a session (email confirmation required). The account is NOT signed in.
function ConfirmEmail({ email, onLogin }: ConfirmEmailProps) {
  return (
    <main className="forgot-password" aria-label="Xác nhận email SafeNest">
      <header className="forgot-password__top">
        <button className="forgot-password__back" type="button" aria-label="Quay lại đăng nhập" onClick={onLogin}>
          <BackArrowIcon />
        </button>
        <SmallBrandLogo className="forgot-password__logo small-brand-logo--flow" />
      </header>
      <div className="forgot-password__heading">
        <h1>Kiểm tra email của bạn</h1>
        <p>
          Nếu địa chỉ {email ? <strong>{email}</strong> : 'email của bạn'} có thể đăng ký, chúng tôi đã gửi một liên kết xác nhận.
          Hãy mở liên kết đó rồi đăng nhập. Bạn chưa được đăng nhập vào SafeNest.
        </p>
      </div>
      <div className="forgot-password__form">
        <button className="forgot-password__submit" type="button" onClick={onLogin}>Đến trang đăng nhập</button>
      </div>
    </main>
  )
}

export default ConfirmEmail
