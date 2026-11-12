import '../ForgotPassword.css'
import SmallBrandLogo from './SmallBrandLogo'

type AccountErrorProps = {
  httpStatus: number
  onRetry: () => void
  onSignOut: () => void
}

function messageFor(httpStatus: number): string {
  if (httpStatus === 403) return 'Tài khoản của bạn chưa được phép dùng chức năng này.'
  if (httpStatus === 0 || httpStatus >= 500) return 'Dịch vụ tạm thời không khả dụng hoặc không có kết nối. Vui lòng thử lại.'
  return 'Không thể tải thông tin tài khoản. Vui lòng thử lại.'
}

// The session is valid but the backend profile could not be loaded: nothing from the account is shown or guessed.
function AccountError({ httpStatus, onRetry, onSignOut }: AccountErrorProps) {
  return (
    <main className="forgot-password" aria-label="Lỗi tải tài khoản SafeNest">
      <header className="forgot-password__top"><SmallBrandLogo className="forgot-password__logo small-brand-logo--flow" /></header>
      <div className="forgot-password__heading">
        <h1>Không tải được tài khoản</h1>
        <p role="alert">{messageFor(httpStatus)}</p>
      </div>
      <div className="forgot-password__form">
        <button className="forgot-password__submit" type="button" onClick={onRetry}>Thử lại</button>
      </div>
      <footer className="forgot-password__footer"><button type="button" onClick={onSignOut}>Đăng xuất</button></footer>
    </main>
  )
}

export default AccountError
