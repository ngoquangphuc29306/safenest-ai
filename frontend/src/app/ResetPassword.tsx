import { useState, type FormEvent } from 'react'
import '../ForgotPassword.css'
import SmallBrandLogo from './SmallBrandLogo'
import type { ActionResult } from '../lib/auth/actions'

type ResetPasswordProps = {
  onSubmit: (password: string) => Promise<ActionResult>
  /** Leave without setting a password: signs the recovery session out. */
  onCancel: () => void
}

// Reached only through a password-recovery link (the SDK reports PASSWORD_RECOVERY). Until the password is updated the
// user is held on this screen.
function ResetPassword({ onSubmit, onCancel }: ResetPasswordProps) {
  const [password, setPassword] = useState('')
  const [confirm, setConfirm] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (busy) return
    if (!password) return setError('Vui lòng nhập mật khẩu mới.')
    if (password !== confirm) return setError('Mật khẩu xác nhận không khớp.')
    setError('')
    setBusy(true)
    const result = await onSubmit(password)
    setBusy(false)
    setPassword('')
    setConfirm('')
    if (!result.ok) setError(result.message)
  }

  return (
    <main className="forgot-password" aria-label="Đặt lại mật khẩu SafeNest">
      <header className="forgot-password__top">
        <SmallBrandLogo className="forgot-password__logo small-brand-logo--flow" />
      </header>
      <div className="forgot-password__heading">
        <h1>Đặt mật khẩu mới</h1>
        <p>Nhập mật khẩu mới cho tài khoản của bạn.</p>
      </div>
      <form className="forgot-password__form" onSubmit={handleSubmit} noValidate>
        <div className="forgot-password__field-heading"><label htmlFor="reset-password">Mật khẩu mới</label></div>
        <div className="forgot-password__input-wrap">
          <input id="reset-password" type="password" autoComplete="new-password" value={password}
            onChange={(event) => { setPassword(event.target.value); setError('') }} aria-invalid={Boolean(error)} />
        </div>
        <div className="forgot-password__field-heading"><label htmlFor="reset-confirm">Xác nhận mật khẩu mới</label></div>
        <div className="forgot-password__input-wrap">
          <input id="reset-confirm" type="password" autoComplete="new-password" value={confirm}
            onChange={(event) => { setConfirm(event.target.value); setError('') }} aria-invalid={Boolean(error)}
            aria-describedby={error ? 'reset-error' : undefined} />
        </div>
        {error && <p id="reset-error" className="forgot-password__error" role="alert">{error}</p>}
        <button className="forgot-password__submit" type="submit" disabled={busy} aria-busy={busy}>{busy ? 'Đang lưu…' : 'Lưu mật khẩu mới'}</button>
      </form>
      <footer className="forgot-password__footer"><button type="button" onClick={onCancel}>Huỷ và đăng xuất</button></footer>
    </main>
  )
}

export default ResetPassword
