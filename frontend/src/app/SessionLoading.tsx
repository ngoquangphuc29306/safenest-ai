import { useEffect, useState } from 'react'
import '../ForgotPassword.css'
import SmallBrandLogo from './SmallBrandLogo'
import { ESCAPE_HINT_MS, loadingHint, SLOW_HINT_MS, type LoadingHint } from './accountLoadingText'

type SessionLoadingProps = {
  onSignOut: () => void
}

// Shown while the backend profile loads after sign-in (not the brand splash). A cold backend can take 1-2 minutes, so the
// screen says so after a few seconds and offers sign-out later, so the user is never trapped. Layout reuses AccountError's.
function SessionLoading({ onSignOut }: SessionLoadingProps) {
  const [hint, setHint] = useState<LoadingHint>('none')
  useEffect(() => {
    const slow = setTimeout(() => setHint(loadingHint(SLOW_HINT_MS)), SLOW_HINT_MS)
    const escape = setTimeout(() => setHint(loadingHint(ESCAPE_HINT_MS)), ESCAPE_HINT_MS)
    return () => { clearTimeout(slow); clearTimeout(escape) }
  }, [])
  return (
    <main className="forgot-password" aria-label="Đang tải tài khoản SafeNest" aria-busy="true">
      <header className="auth-header"><SmallBrandLogo className="small-brand-logo--flow" /></header>
      <div className="forgot-password__heading" role="status" aria-live="polite">
        <h1>Đang tải tài khoản…</h1>
        {hint !== 'none' && <p>Máy chủ đang khởi động, việc này có thể mất tới 1–2 phút. Vui lòng không đóng ứng dụng.</p>}
      </div>
      {hint === 'escape' && <footer className="forgot-password__footer"><button type="button" onClick={onSignOut}>Đăng xuất</button></footer>}
    </main>
  )
}

export default SessionLoading
