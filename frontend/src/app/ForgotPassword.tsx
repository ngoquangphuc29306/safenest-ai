import { useState, type FormEvent } from 'react'
import '../ForgotPassword.css'
import SmallBrandLogo from './SmallBrandLogo'
import { BackArrowIcon } from './Login'
import type { ActionResult } from '../lib/auth/actions'

type ForgotPasswordProps = {
  onBack: () => void
  onRequestReset: (email: string) => Promise<ActionResult>
  /** Shown above the form, e.g. when a recovery link was expired. */
  notice?: string
}

function MailIcon() {
  return (
    <svg viewBox="0 0 20 20" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <rect x="2" y="3.5" width="16" height="13" rx="1.5" />
      <path d="m2.5 5 7.5 5.5L17.5 5" />
    </svg>
  )
}

function validateEmail(value: string): string {
  const trimmed = value.trim()
  if (!trimmed) return 'Vui lòng nhập địa chỉ email.'
  if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(trimmed)) return 'Địa chỉ email không đúng định dạng.'
  return ''
}

// Recovery is by email link only. Success here means "a request was made", never that an account exists or the email arrived.
function ForgotPassword({ onBack, onRequestReset, notice }: ForgotPasswordProps) {
  const [email, setEmail] = useState('')
  const [error, setError] = useState('')
  const [feedback, setFeedback] = useState('')
  const [busy, setBusy] = useState(false)

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (busy) return
    const nextError = validateEmail(email)
    setError(nextError)
    setFeedback('')
    if (nextError) return
    setBusy(true)
    const result = await onRequestReset(email)
    setBusy(false)
    if (result.ok) setFeedback('Nếu email này đã đăng ký, bạn sẽ nhận được liên kết đặt lại mật khẩu. Hãy kiểm tra hộp thư (cả mục thư rác).')
    else setError(result.message)
  }

  return (
    <main className="forgot-password" aria-label="Khôi phục mật khẩu SafeNest">
      <header className="forgot-password__top">
        <button className="forgot-password__back" type="button" aria-label="Quay lại đăng nhập" onClick={onBack}>
          <BackArrowIcon />
        </button>
        <SmallBrandLogo className="forgot-password__logo small-brand-logo--flow" />
      </header>

      <div className="forgot-password__heading">
        <h1>Quên mật khẩu</h1>
        <p>Nhập email đã đăng ký. Chúng tôi sẽ gửi liên kết để bạn đặt lại mật khẩu.</p>
      </div>

      {notice && <p className="forgot-password__error" role="alert">{notice}</p>}
      <form id="recovery-panel" className="forgot-password__form" onSubmit={handleSubmit} noValidate>
        <div className="forgot-password__field-heading">
          <label htmlFor="recovery-contact">Địa chỉ Email liên kết</label>
        </div>
        <div className="forgot-password__input-wrap">
          <MailIcon />
          <input
            id="recovery-contact"
            name="email"
            type="email"
            autoComplete="email"
            inputMode="email"
            placeholder="vd: sinhvien@hcmut.edu.vn"
            value={email}
            onChange={(event) => { setEmail(event.target.value); setError(''); setFeedback('') }}
            aria-invalid={Boolean(error)}
            aria-describedby={error ? 'recovery-contact-error' : undefined}
            required
          />
        </div>
        {error && <p id="recovery-contact-error" className="forgot-password__error" role="alert">{error}</p>}
        <button className="forgot-password__submit" type="submit" disabled={busy} aria-busy={busy}>
          {busy ? 'Đang gửi…' : <>Gửi liên kết đặt lại <span aria-hidden="true">→</span></>}
        </button>
        {feedback && <p className="forgot-password__feedback" role="status">{feedback}</p>}
      </form>

      <footer className="forgot-password__footer">Đã nhớ mật khẩu? <button type="button" onClick={onBack}>Đăng nhập ngay</button></footer>
    </main>
  )
}

export default ForgotPassword
