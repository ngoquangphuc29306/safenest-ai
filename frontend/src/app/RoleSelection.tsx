import { useState } from 'react'
import '../RoleSelection.css'
import SmallBrandLogo from './SmallBrandLogo'
import { BackArrowIcon } from './Login'

export type Role = 'tenant' | 'landlord'

type RoleSelectionProps = {
  selectedRole: Role | null
  onRoleChange: (role: Role) => void
  onBack: () => void
  /** Returns an error message to show, or nothing when the app navigates away. */
  onComplete: (role: Role) => Promise<string | void> | string | void
  /** Accessible name of the back button; omit `onBack` consumers' default wording for signed-in users. */
  backLabel?: string
}

const roleOptions: { role: Role; title: string; features: string[] }[] = [
  {
    role: 'tenant',
    title: 'Người thuê trọ',
    features: [
      'Khám phá thông tin phòng trọ và trạng thái xác minh',
      'AI hỗ trợ đọc hợp đồng và gợi ý câu hỏi cần làm rõ',
      'Tìm hiểu điều khoản đặt cọc, thanh toán trước khi ký',
    ],
  },
  {
    role: 'landlord',
    title: 'Chủ cho thuê',
    features: [
      'Đăng tin cho thuê theo quy trình 5 bước chuẩn hoá',
      'Gửi CCCD và giấy tờ nhà để được xem xét xác minh',
      'Quản lý các tin đăng của bạn trên SafeNest',
    ],
  },
]

function TenantIcon() {
  return (
    <svg viewBox="0 0 24 24" width="24" height="24" aria-hidden="true">
      <circle cx="12" cy="12" r="10" fill="currentColor" />
      <circle cx="12" cy="9" r="3.1" fill="var(--role-icon-cutout)" />
      <path d="M6.1 17.5c.8-3.1 2.8-4.5 5.9-4.5s5.1 1.4 5.9 4.5A8.1 8.1 0 0 1 12 20a8.1 8.1 0 0 1-5.9-2.5Z" fill="var(--role-icon-cutout)" />
    </svg>
  )
}

function LandlordIcon() {
  return (
    <svg viewBox="0 0 24 24" width="24" height="24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M4 21h16M6 21V3h12v18M9 7h2m2 0h2M9 11h2m2 0h2M9 15h2m2 0h2M11 21v-3h2v3" />
    </svg>
  )
}

function CheckIcon() {
  return (
    <svg viewBox="0 0 17 17" width="17" height="17" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="m3.1 8.7 3.3 3.2 7.4-7.3" />
    </svg>
  )
}

function RoleSelection({ selectedRole, onRoleChange, onBack, onComplete, backLabel = 'Quay lại' }: RoleSelectionProps) {
  const [feedback, setFeedback] = useState('')
  const [busy, setBusy] = useState(false)

  function chooseRole(role: Role) {
    onRoleChange(role)
    setFeedback('')
  }

  async function finishSelection() {
    if (!selectedRole || busy) return
    setBusy(true)
    setFeedback('')
    const message = await onComplete(selectedRole)
    setBusy(false)
    if (message) setFeedback(message)
  }

  return (
    <main className="role-selection" aria-label="Chọn vai trò SafeNest">
      <header className="role-selection__top">
        <button className="role-selection__back" type="button" aria-label={backLabel} onClick={onBack}>
          <BackArrowIcon />
        </button>
        <SmallBrandLogo className="role-selection__logo" />
      </header>

      <div className="role-selection__heading">
        <h1 id="role-selection-title">Chọn vai trò của bạn</h1>
        <p>Lựa chọn vai trò để sử dụng các tính năng phù hợp với nhu cầu thuê hoặc cho thuê phòng.</p>
      </div>

      <fieldset className="role-selection__choices" aria-labelledby="role-selection-title">
        {roleOptions.map(({ role, title, features }) => (
          <label className={`role-card role-card--${role}${selectedRole === role ? ' role-card--selected' : ''}`} key={role}>
            <input
              className="role-card__input"
              type="radio"
              name="safenest-role"
              value={role}
              checked={selectedRole === role}
              onChange={() => chooseRole(role)}
            />
            <span className="role-card__indicator" aria-hidden="true" />
            <span className="role-card__header">
              <span className="role-card__icon">{role === 'tenant' ? <TenantIcon /> : <LandlordIcon />}</span>
              <span className="role-card__title">{title}</span>
            </span>
            <span className="role-card__features">
              {features.map((feature) => (
                <span className="role-card__feature" key={feature}>
                  <CheckIcon />
                  <span>{feature}</span>
                </span>
              ))}
            </span>
          </label>
        ))}
      </fieldset>

      <button className="role-selection__finish" type="button" disabled={!selectedRole || busy} aria-busy={busy} onClick={finishSelection}>
        {busy ? 'Đang lưu…' : <>Hoàn tất &amp; Bắt đầu</>}
      </button>
      {feedback && <p className="role-selection__feedback" role="status">{feedback}</p>}
      <p className="role-selection__note">Bạn có thể chuyển đổi vai trò trong mục Cài đặt</p>
    </main>
  )
}

export default RoleSelection
