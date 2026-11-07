import { useRef, useState, type FormEvent, type KeyboardEvent } from 'react'
import '../ForgotPassword.css'
import SmallBrandLogo from './SmallBrandLogo'
import { BackArrowIcon } from './Login'

type RecoveryMethod = 'email' | 'sms'

type ForgotPasswordProps = {
  onBack: () => void
}

function MailIcon({ withCheck = false }: { withCheck?: boolean }) {
  return (
    <svg viewBox="0 0 20 20" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <rect x="2" y="3.5" width="16" height="13" rx="1.5" />
      <path d="m2.5 5 7.5 5.5L17.5 5" />
      {withCheck && <path d="m11.8 14.2 1.5 1.5 3.1-3.2" strokeWidth="2" />}
    </svg>
  )
}

function MessageIcon() {
  return (
    <svg viewBox="0 0 20 20" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M3 3.5h14v11H7l-4 3v-14Z" />
      <path d="M6.5 8.5h.01M10 8.5h.01M13.5 8.5h.01" strokeWidth="2.6" />
    </svg>
  )
}

function ClockIcon() {
  return (
    <svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <circle cx="8" cy="8" r="6.2" />
      <path d="M8 4.5V8l2.3 1.6" />
    </svg>
  )
}

function validateContact(method: RecoveryMethod, value: string): string {
  const trimmed = value.trim()
  if (!trimmed) return method === 'email' ? 'Vui lòng nhập địa chỉ email.' : 'Vui lòng nhập số điện thoại.'
  if (method === 'email' && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(trimmed)) return 'Địa chỉ email không đúng định dạng.'
  if (method === 'sms' && !/^(?:0\d{9}|\+84\d{9})$/.test(trimmed.replace(/[\s.-]/g, ''))) return 'Số điện thoại Việt Nam không đúng định dạng.'
  return ''
}

function ForgotPassword({ onBack }: ForgotPasswordProps) {
  const [method, setMethod] = useState<RecoveryMethod>('email')
  const [email, setEmail] = useState('')
  const [phone, setPhone] = useState('')
  const [error, setError] = useState('')
  const [feedback, setFeedback] = useState('')
  const emailTabRef = useRef<HTMLButtonElement>(null)
  const smsTabRef = useRef<HTMLButtonElement>(null)

  function selectMethod(nextMethod: RecoveryMethod) {
    setMethod(nextMethod)
    setError('')
    setFeedback('')
  }

  function handleTabKeyDown(event: KeyboardEvent<HTMLButtonElement>) {
    let nextMethod: RecoveryMethod
    if (event.key === 'ArrowRight' || event.key === 'End') nextMethod = 'sms'
    else if (event.key === 'ArrowLeft' || event.key === 'Home') nextMethod = 'email'
    else return
    event.preventDefault()
    selectMethod(nextMethod)
    const targetTab = nextMethod === 'email' ? emailTabRef.current : smsTabRef.current
    targetTab?.focus()
  }

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const nextError = validateContact(method, method === 'email' ? email : phone)
    setError(nextError)
    if (nextError) {
      setFeedback('')
      return
    }
    setFeedback('Chưa thể gửi mã xác nhận: chức năng khôi phục mật khẩu chưa được tích hợp.')
  }

  const isEmail = method === 'email'
  const fieldLabel = isEmail ? 'Địa chỉ Email liên kết' : 'SĐT liên kết'

  return (
    <main className="forgot-password" aria-label="Khôi phục mật khẩu SafeNest">
      <header className="forgot-password__top">
        <button className="forgot-password__back" type="button" aria-label="Quay lại đăng nhập" onClick={onBack}>
          <BackArrowIcon />
        </button>
        <SmallBrandLogo className="forgot-password__logo" />
      </header>

      <div className="forgot-password__heading">
        <h1>Quên mật khẩu</h1>
        <p>Hãy nhập Email hoặc Số điện thoại đã đăng ký để nhận mã OTP khôi phục tài khoản</p>
      </div>

      <div className="forgot-password__switcher">
        <span id="recovery-method-label" className="forgot-password__switcher-label">Chọn kênh nhận mã</span>
        <div className="forgot-password__tabs" role="tablist" aria-labelledby="recovery-method-label">
          <button
            id="recovery-tab-email"
            ref={emailTabRef}
            type="button"
            role="tab"
            aria-selected={isEmail}
            aria-controls="recovery-panel"
            tabIndex={isEmail ? 0 : -1}
            className={isEmail ? 'forgot-password__tab forgot-password__tab--active' : 'forgot-password__tab'}
            onClick={() => selectMethod('email')}
            onKeyDown={handleTabKeyDown}
          >
            <MailIcon withCheck />
            Email
          </button>
          <button
            id="recovery-tab-sms"
            ref={smsTabRef}
            type="button"
            role="tab"
            aria-selected={!isEmail}
            aria-controls="recovery-panel"
            tabIndex={isEmail ? -1 : 0}
            className={isEmail ? 'forgot-password__tab' : 'forgot-password__tab forgot-password__tab--active'}
            onClick={() => selectMethod('sms')}
            onKeyDown={handleTabKeyDown}
          >
            <MessageIcon />
            Tin nhắn SMS
          </button>
        </div>
      </div>

      <form id="recovery-panel" className="forgot-password__form" role="tabpanel" aria-labelledby={`recovery-tab-${method}`} onSubmit={handleSubmit} noValidate>
        <div className="forgot-password__field-heading">
          <label htmlFor="recovery-contact">{fieldLabel}</label>
          {isEmail && <span className="forgot-password__badge">Khuyên dùng</span>}
        </div>
        <div className="forgot-password__input-wrap">
          <MailIcon />
          <input
            key={method}
            id="recovery-contact"
            name={method}
            type={isEmail ? 'email' : 'tel'}
            autoComplete={isEmail ? 'email' : 'tel'}
            inputMode={isEmail ? 'email' : 'tel'}
            placeholder={isEmail ? 'vd: sinhvien@hcmut.edu.vn' : 'vd: 09******378'}
            value={isEmail ? email : phone}
            onChange={(event) => {
              if (isEmail) setEmail(event.target.value)
              else setPhone(event.target.value)
              setError('')
              setFeedback('')
            }}
            aria-invalid={Boolean(error)}
            aria-describedby={error ? 'recovery-hint recovery-contact-error' : 'recovery-hint'}
            required
          />
        </div>
        {error && <p id="recovery-contact-error" className="forgot-password__error">{error}</p>}
        <p id="recovery-hint" className="forgot-password__hint"><ClockIcon />Mã xác nhận 6 số có hiệu lực bảo vệ trong 5 phút.</p>
        <button className="forgot-password__submit" type="submit">Gửi mã xác nhận <span aria-hidden="true">→</span></button>
        {feedback && <p className="forgot-password__feedback" role="status">{feedback}</p>}
      </form>

      <footer className="forgot-password__footer">Đã nhớ mật khẩu? <button type="button" onClick={onBack}>Đăng nhập ngay</button></footer>
    </main>
  )
}

export default ForgotPassword
