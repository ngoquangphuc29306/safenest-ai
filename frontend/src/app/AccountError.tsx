import '../ForgotPassword.css'
import SmallBrandLogo from './SmallBrandLogo'
import { accountErrorMessage } from './accountLoadingText'

type AccountErrorProps = {
  httpStatus: number
  onRetry: () => void
  onSignOut: () => void
}

// The session is valid but the backend profile could not be loaded: nothing from the account is shown or guessed.
function AccountError({ httpStatus, onRetry, onSignOut }: AccountErrorProps) {
  return (
    <main className="forgot-password" aria-label="Lỗi tải tài khoản SafeNest">
      <header className="auth-header"><SmallBrandLogo className="small-brand-logo--flow" /></header>
      <div className="forgot-password__heading">
        <h1>Không tải được tài khoản</h1>
        <p role="alert">{accountErrorMessage(httpStatus)}</p>
      </div>
      <div className="forgot-password__form">
        <button className="forgot-password__submit" type="button" onClick={onRetry}>Thử lại</button>
      </div>
      <footer className="forgot-password__footer"><button type="button" onClick={onSignOut}>Đăng xuất</button></footer>
    </main>
  )
}

export default AccountError
