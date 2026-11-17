import { useState, type ChangeEvent, type FormEvent } from 'react'
import type { AccountProfile, ProfileField } from './types'
import { normalizePhone, type ProfilePatch } from '../../lib/api/accountApi'
import { buildProfilePatch, canSharePhone, phoneClearBlocked } from './profilePatch'

interface EditProfileScreenProps {
  profile: AccountProfile
  /** Real account: only name and phone are stored by the backend; the rest of the preview form is not shown. */
  real?: { onSave: (patch: ProfilePatch) => Promise<string | void>; /** The account has the landlord role: it may share its phone with tenants. */ landlord: boolean }
  onSave: (profile: AccountProfile) => void
  onCancel: () => void
}

type FieldErrors = Partial<Record<ProfileField, string>>

/** After React has marked the fields invalid, move focus to the first one so its error is read out. */
function focusFirstInvalid() {
  window.setTimeout(() => document.querySelector<HTMLElement>('.edit-profile [aria-invalid="true"]')?.focus(), 0)
}

function UserAvatar({ profile, onCameraClick }: { profile: AccountProfile; onCameraClick?: () => void }) {
  return (
    <div className="account-avatar-wrap">
      <div className="account-avatar" aria-label={profile.avatarDataUrl ? 'Ảnh đại diện đã chọn trong phiên này' : 'Chưa có ảnh đại diện'}>
        {profile.avatarDataUrl ? <img src={profile.avatarDataUrl} alt="" /> : <span>{profile.fullName.trim().slice(0, 1) || 'S'}</span>}
      </div>
      {onCameraClick && <button className="account-avatar__camera" type="button" onClick={onCameraClick} aria-label="Chọn ảnh đại diện"><CameraIcon /></button>}
    </div>
  )
}

function CameraIcon() {
  return <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 7h3l1.5-2h7L17 7h3v12H4z" /><circle cx="12" cy="13" r="3.5" /></svg>
}

function ShieldIcon() {
  return <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 2.5 19 5v6.2c0 4.6-3 8.2-7 10.3-4-2.1-7-5.7-7-10.3V5z" /><path d="M9 12h6M12 9v6" /></svg>
}

function Field({ label, name, value, type = 'text', trailing, onChange, error, readOnly }: {
  readOnly?: boolean
  label: string
  name: ProfileField
  value: string
  type?: string
  trailing?: string
  error?: string
  onChange: (name: ProfileField, value: string) => void
}) {
  const id = `edit-profile-${name}`
  return (
    <div className="edit-profile__field-group">
      <label className="edit-profile__field-label" htmlFor={id}>
        <span>{label}</span>
        {trailing && <span className="edit-profile__field-trailing">{trailing}</span>}
      </label>
      <input
        className={`edit-profile__input${error ? ' has-error' : ''}`}
        id={id}
        name={name}
        type={type}
        value={value}
        onChange={(event) => onChange(name, event.target.value)}
        readOnly={readOnly}
        aria-invalid={Boolean(error)}
        aria-describedby={error ? `${id}-error` : undefined}
        autoComplete={name === 'fullName' ? 'name' : name === 'phone' ? 'tel' : name === 'email' ? 'email' : undefined}
      />
      {error && <p id={`${id}-error`} className="edit-profile__error">{error}</p>}
    </div>
  )
}

export default function EditProfileScreen({ profile, real, onSave, onCancel }: EditProfileScreenProps) {
  const [draft, setDraft] = useState(profile)
  const [errors, setErrors] = useState<FieldErrors>({})
  const [avatarError, setAvatarError] = useState('')
  const [notice, setNotice] = useState('')
  const [busy, setBusy] = useState(false)

  function updateField(name: ProfileField, value: string) {
    setDraft((current) => ({ ...current, [name]: value }))
    setErrors((current) => ({ ...current, [name]: undefined }))
  }

  function handleAvatar(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0]
    event.target.value = ''
    setAvatarError('')
    if (!file) return
    if (!file.type.startsWith('image/')) {
      setAvatarError('Vui lòng chọn tệp hình ảnh.')
      return
    }

    const reader = new FileReader()
    reader.onload = () => {
      const result = reader.result
      if (typeof result === 'string') setDraft((current) => ({ ...current, avatarDataUrl: result }))
      else setAvatarError('Không thể đọc ảnh đã chọn.')
    }
    reader.onerror = () => setAvatarError('Không thể đọc ảnh đã chọn.')
    reader.readAsDataURL(file)
  }

  function savedEdit() {
    return { fullName: profile.fullName, phone: profile.phone, sharePhone: profile.sharePhone === true }
  }

  function validateReal(): FieldErrors {
    const next: FieldErrors = {}
    const name = draft.fullName.trim()
    if (name.length < 2 || name.length > 200) next.fullName = 'Nhập họ và tên hợp lệ.'
    if (draft.phone.trim() && !normalizePhone(draft.phone)) next.phone = 'Nhập số điện thoại hợp lệ.'
    if (real && phoneClearBlocked(savedEdit(), { fullName: draft.fullName, phone: draft.phone, sharePhone: draft.sharePhone === true }, real.landlord)) next.phone = 'Không thể xóa số điện thoại đã lưu. Hãy nhập số mới.'
    return next
  }

  async function submitReal(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (busy || !real) return
    const nextErrors = validateReal()
    setErrors(nextErrors)
    if (Object.keys(nextErrors).length) { setNotice('Vui lòng kiểm tra các trường được đánh dấu.'); focusFirstInvalid(); return }
    const name = draft.fullName.trim()
    const phone = draft.phone.trim() ? normalizePhone(draft.phone) : null
    const patch = buildProfilePatch(
      savedEdit(),
      { fullName: draft.fullName, phone: draft.phone, sharePhone: draft.sharePhone === true },
      real.landlord,
    )
    if (Object.keys(patch).length === 0) return onCancel()
    setBusy(true)
    setNotice('')
    const failure = await real.onSave(patch)
    setBusy(false)
    if (failure) setNotice(failure)
    else onSave({ ...profile, fullName: name, phone: phone ?? profile.phone, sharePhone: patch.phone ? false : patch.phone_sharing_consent ?? profile.sharePhone })
  }

  function validate(): FieldErrors {
    const next: FieldErrors = {}
    if (draft.fullName.trim().length < 2) next.fullName = 'Nhập họ và tên hợp lệ.'
    if (!/^(?:\+84|0)\d{9,10}$/.test(draft.phone.replace(/[\s.-]/g, ''))) next.phone = 'Nhập số điện thoại hợp lệ.'
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(draft.email.trim())) next.email = 'Nhập địa chỉ email hợp lệ.'
    if (!draft.schoolOrArea.trim()) next.schoolOrArea = 'Vui lòng nhập trường học hoặc khu vực sinh sống.'
    if (!draft.dateOfBirth || Number.isNaN(Date.parse(draft.dateOfBirth))) next.dateOfBirth = 'Chọn ngày sinh hợp lệ.'
    return next
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const nextErrors = validate()
    setErrors(nextErrors)
    if (Object.keys(nextErrors).length) {
      setNotice('Vui lòng kiểm tra các trường được đánh dấu.'); focusFirstInvalid()
      return
    }
    setNotice('Đã cập nhật bản xem trước trong phiên này. Thông tin chưa được gửi lên máy chủ.')
    onSave({ ...draft, fullName: draft.fullName.trim(), email: draft.email.trim(), schoolOrArea: draft.schoolOrArea.trim() })
  }

  return (
    <main className="safe-room account-screen edit-profile" aria-label="Chỉnh sửa hồ sơ">
      <header className="edit-profile__header">
        <button type="button" onClick={onCancel} aria-label="Quay lại tài khoản"><ArrowLeftIcon /></button>
        <h1>Chỉnh sửa hồ sơ</h1>
        <span aria-hidden="true" />
      </header>
      {real ? (
      <form className="edit-profile__scroll" onSubmit={submitReal} noValidate>
        <div className="edit-profile__fields">
          <Field label="Họ và tên" name="fullName" value={draft.fullName} onChange={updateField} error={errors.fullName} />
          <Field label="Số điện thoại" name="phone" value={draft.phone} type="tel" onChange={updateField} error={errors.phone} />
          <Field label="Email" name="email" value={draft.email} type="email" trailing="Không thể thay đổi tại đây" onChange={updateField} readOnly />
        </div>
        {real.landlord && (
          <div className="edit-profile__consent">
            <label>
              <input
                type="checkbox"
                checked={draft.sharePhone === true && canSharePhone(draft.phone)}
                disabled={!canSharePhone(draft.phone)}
                aria-describedby="edit-profile-consent-hint"
                onChange={(event) => setDraft((current) => ({ ...current, sharePhone: event.target.checked }))}
              />
              <span>Cho phép người thuê đã đăng nhập xem số điện thoại này ở tin đã đăng</span>
            </label>
            <p id="edit-profile-consent-hint">{canSharePhone(draft.phone) ? 'Nếu không chọn, người thuê sẽ không xem được số điện thoại của bạn. Khi đổi số điện thoại, việc chia sẻ sẽ tắt; hãy lưu rồi bật lại cho số mới.' : 'Nhập số điện thoại hợp lệ trước khi cho phép chia sẻ.'}</p>
          </div>
        )}
        {notice && <p className="edit-profile__notice" role="alert">{notice}</p>}
        <div className="edit-profile__actions">
          <button className="sn-button sn-button--primary" type="submit" disabled={busy} aria-busy={busy}><SaveIcon /> {busy ? 'Đang lưu…' : 'Lưu thay đổi'}</button>
          <button className="sn-button sn-button--secondary" type="button" onClick={onCancel}>Hủy bỏ và quay lại</button>
        </div>
      </form>
      ) : (
      <form className="edit-profile__scroll" onSubmit={submit} noValidate>
        <section className="edit-profile__avatar-section" aria-label="Ảnh đại diện">
          <UserAvatar profile={draft} onCameraClick={() => document.getElementById('profile-avatar-file')?.click()} />
          <input id="profile-avatar-file" className="account-visually-hidden" type="file" accept="image/*" onChange={handleAvatar} />
          <button className="edit-profile__change-avatar" type="button" onClick={() => document.getElementById('profile-avatar-file')?.click()}><PencilIcon /> Thay đổi ảnh</button>
          {avatarError && <p className="edit-profile__error" role="alert">{avatarError}</p>}
        </section>

        <section className="edit-profile__identity-card" aria-label="Định danh CCCD">
          <div className="edit-profile__identity-heading"><span><ShieldIcon /></span><h2>Định danh CCCD</h2><b>Chưa xác minh</b></div>
          <p>Trạng thái xác minh danh tính chưa được kết nối với hệ thống.</p>
        </section>

        <div className="edit-profile__fields">
          <Field label="Họ và tên" name="fullName" value={draft.fullName} trailing="Hồ sơ xem trước" onChange={updateField} error={errors.fullName} />
          <Field label="Số điện thoại" name="phone" value={draft.phone} type="tel" trailing="Chưa xác minh OTP" onChange={updateField} error={errors.phone} />
          <Field label="Email" name="email" value={draft.email} type="email" trailing="Chưa liên kết" onChange={updateField} error={errors.email} />
          <Field label="Trường đại học / Khu vực sinh sống" name="schoolOrArea" value={draft.schoolOrArea} trailing="" onChange={updateField} error={errors.schoolOrArea} />
          <Field label="Ngày sinh" name="dateOfBirth" value={draft.dateOfBirth} type="date" trailing="" onChange={updateField} error={errors.dateOfBirth} />
        </div>

        <fieldset className="edit-profile__gender">
          <legend>Giới tính</legend>
          <div role="radiogroup" aria-label="Giới tính">
            {(['male', 'female', 'other'] as const).map((gender) => (
              <button key={gender} type="button" role="radio" aria-checked={draft.gender === gender} className={draft.gender === gender ? 'is-selected' : ''} onClick={() => setDraft((current) => ({ ...current, gender }))}>
                <span>{gender === 'male' ? 'Nam' : gender === 'female' ? 'Nữ' : 'Khác'}</span>
              </button>
            ))}
          </div>
        </fieldset>
        {import.meta.env.DEV && <p className="account-preview-note" role="status">Bản xem trước phát triển · Thông tin chỉ lưu trong bộ nhớ phiên này.</p>}
        {notice && <p className="edit-profile__notice" role="status">{notice}</p>}
        <div className="edit-profile__actions">
          <button className="sn-button sn-button--primary" type="submit"><SaveIcon /> Lưu thay đổi</button>
          <button className="sn-button sn-button--secondary" type="button" onClick={onCancel}>Hủy bỏ và quay lại</button>
        </div>
      </form>
      )}
    </main>
  )
}

function ArrowLeftIcon() { return <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M19 12H5m7 7-7-7 7-7" /></svg> }
function PencilIcon() { return <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m15 5 4 4M4 20l4.5-1 11-11a2.1 2.1 0 0 0-3-3l-11 11L4 20Z" /></svg> }
function SaveIcon() { return <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 3h12l3 3v15H4V4a1 1 0 0 1 1-1Zm3 0v6h8V3M8 21v-8h8v8" /></svg> }
