import { useEffect, useRef, useState } from 'react'
import { X } from 'lucide-react'
import StatusState from '../../components/ui/StatusState'
import SafeNestBrand from '../../components/SafeNestBrand'
import { BottomNavigation, type SafeRoomNavigationDestination } from '../safe-room/SafeRoom'
import type { AccountProfile, AccountRole } from './types'
import EditProfileScreen from './EditProfileScreen'
import LandlordNavigation from '../landlord/LandlordNavigation'
import type { LandlordNavigationDestination } from '../landlord/types'
import type { ProfilePatch } from '../../lib/api/accountApi'
import '../../components/ui/ui.css'
import './account.css'

/** Present only for a real signed-in account: roles come from the backend, saves go to `PATCH /me`, logout ends the session. */
export interface RealAccountActions {
  ownedRoles: readonly AccountRole[]
  onSwitchRole: (role: AccountRole) => void
  /** Adds a role to the account via the backend; resolves with an error message, or nothing on success. */
  onActivateRole: (role: AccountRole) => Promise<string | void>
  onSaveProfile: (patch: ProfilePatch) => Promise<string | void>
  onSignOut: () => Promise<string | void>
  /** Only given when the backend roles include `admin`. */
  onOpenModeration?: () => void
}

interface AccountScreenProps {
  onNavigate: (destination: SafeRoomNavigationDestination) => void
  profile: AccountProfile | null
  profileLoading: boolean
  onProfileChange: (profile: AccountProfile) => void
  landlordMode?: boolean
  onLandlordNavigate?: (destination: LandlordNavigationDestination) => void
  onOpenNotifications: () => void
  real?: RealAccountActions
}

export default function AccountScreen({ onNavigate, profile, profileLoading, onProfileChange, landlordMode = false, onLandlordNavigate, onOpenNotifications, real }: AccountScreenProps) {
  const [editing, setEditing] = useState(false)
  const [notificationsEnabled, setNotificationsEnabled] = useState(true)
  const [message, setMessage] = useState('')
  const [pendingRole, setPendingRole] = useState<AccountRole | null>(null)
  const [busy, setBusy] = useState(false)
  // Coming back from the edit screen, focus returns to the control that opened it (it was unmounted meanwhile).
  const editButton = useRef<HTMLButtonElement>(null)
  const returnFocus = useRef(false)
  useEffect(() => {
    if (!editing && returnFocus.current) { editButton.current?.focus(); returnFocus.current = false }
  }, [editing])

  function closeEditor(saved: boolean) {
    returnFocus.current = true
    setEditing(false)
    if (saved) setMessage(real ? 'Đã lưu thay đổi hồ sơ.' : 'Đã cập nhật hồ sơ trong bản xem trước; thông tin chưa được gửi lên máy chủ.')
  }

  if (editing && profile) {
    return <EditProfileScreen profile={profile} real={real ? { onSave: real.onSaveProfile, landlord: real.ownedRoles.includes('landlord') } : undefined} onSave={(updated) => { onProfileChange(updated); closeEditor(true) }} onCancel={() => closeEditor(false)} />
  }

  async function run(action: () => Promise<string | void>) {
    setBusy(true)
    const failure = await action()
    setBusy(false)
    if (failure) setMessage(failure)
  }

  return (
    <main className="safe-room account-screen" aria-label="Tài khoản">
      <header className="account-screen__header safenest-centered-header"><SafeNestBrand /></header>
      <section className="account-screen__content">
        {profileLoading ? (
          <StatusState kind="loading" title="Đang tải hồ sơ…" message="Hồ sơ xem trước đang được chuẩn bị." />
        ) : profile ? (
          <>
            {!real && import.meta.env.DEV && <p className="account-preview-note" role="note">Bản xem trước phát triển · Dữ liệu minh họa, chưa kết nối tài khoản thật.</p>}
            <section className="account-card account-profile-card" aria-labelledby="account-name">
              <ProfileAvatar profile={profile} />
              <div className="account-profile-card__details">
                <h1 id="account-name">{profile.fullName || 'Chưa cập nhật tên'}</h1>
                <p><PhoneIcon /> {profile.phone || 'Chưa cập nhật số điện thoại'}</p>
                <p><MailIcon /> {profile.email}</p>
                {/* The backend reports no verification state for an account; only the preview shows its sample one. */}
                {!real && <span className="account-status"><ShieldIcon /> Chưa xác minh danh tính hoặc liên hệ</span>}
              </div>
              <button ref={editButton} className="sn-button sn-button--secondary account-profile-card__edit" type="button" onClick={() => setEditing(true)}><PencilIcon /> Sửa hồ sơ</button>
            </section>

            <section className="account-card account-role-card" aria-labelledby="account-role-title">
              <h2 id="account-role-title"><SwitchIcon /> Vai trò hiện tại</h2>
              <p>{profile.role === 'tenant' ? 'Chuyển đổi giữa Người thuê trọ và Chủ cho thuê' : real ? 'Bạn đang dùng vai trò Chủ cho thuê' : 'Chế độ xem trước vai trò Chủ cho thuê'}</p>
              <div className="account-role-card__options" role="group" aria-label={real ? 'Vai trò' : 'Vai trò xem trước'}>
                {(['tenant', 'landlord'] as const).map((role) => (
                  <RoleButton key={role} role={role} currentRole={profile.role} disabled={busy}
                    onSelect={real
                      ? (picked) => (real.ownedRoles.includes(picked) ? real.onSwitchRole(picked) : setPendingRole(picked))
                      : (picked) => onProfileChange({ ...profile, role: picked })} />
                ))}
              </div>
              {real && pendingRole && (
                <div className="account-role-card__confirm" role="alert">
                  <p><InfoIcon /> Thêm vai trò {pendingRole === 'landlord' ? 'Chủ cho thuê' : 'Người thuê trọ'} vào tài khoản? Vai trò đã thêm không thể gỡ.</p>
                  <div>
                    <button className="sn-button sn-button--primary" type="button" disabled={busy} onClick={() => { const role = pendingRole; setPendingRole(null); void run(() => real.onActivateRole(role)) }}>Xác nhận</button>
                    <button className="sn-button sn-button--secondary" type="button" disabled={busy} onClick={() => setPendingRole(null)}>Huỷ</button>
                  </div>
                </div>
              )}
              <p className="account-role-card__notice"><InfoIcon /><span>{real ? 'Vai trò được máy chủ xác nhận cho tài khoản của bạn.' : 'Vai trò chỉ thay đổi trong bản xem trước này; quyền truy cập chưa được máy chủ xác nhận.'}</span></p>
            </section>

            <section className="account-security" aria-labelledby="account-security-title">
              <h2 id="account-security-title">Bảo mật và tiện ích</h2>
              <ul className="account-card account-security-card">
                {/* Not connected to an account service: shown as information, not as buttons that do nothing. */}
                <li className="account-setting is-unavailable">
                  <span className="account-setting__icon"><ResetIcon /></span>
                  <span className="account-setting__copy"><b>Đổi mật khẩu</b><small>Chưa khả dụng trong ứng dụng</small></span>
                </li>
                {real?.onOpenModeration && <li>
                  <button type="button" className="account-setting" onClick={real.onOpenModeration}>
                    <span className="account-setting__icon"><ShieldIcon /></span><span className="account-setting__copy"><b>Kiểm duyệt tin đăng</b><small>Duyệt tin chờ xét duyệt</small></span><ChevronIcon />
                  </button>
                </li>}
                {!real && <li className="account-setting">
                  <span className="account-setting__icon"><BellIcon /></span><span className="account-setting__copy"><b>Thông báo</b><small>Thay đổi cục bộ trong bản xem trước</small></span>
                  <button className={`account-switch${notificationsEnabled ? ' is-on' : ''}`} type="button" role="switch" aria-checked={notificationsEnabled} aria-label="Thông báo trong bản xem trước" onClick={() => setNotificationsEnabled((enabled) => !enabled)}><span /></button>
                </li>}
                {!real && <li>
                  <button type="button" className="account-setting" onClick={onOpenNotifications}>
                    <span className="account-setting__icon"><NotificationIcon /></span><span className="account-setting__copy"><b>Trung tâm thông báo</b><small>Xem hoạt động và cập nhật</small></span><ChevronIcon />
                  </button>
                </li>}
                <li className="account-setting is-unavailable">
                  <span className="account-setting__icon"><GlobeIcon /></span>
                  <span className="account-setting__copy"><b>Cài đặt ứng dụng và ngôn ngữ</b><small>Tiếng Việt · Chưa khả dụng để thay đổi</small></span>
                </li>
              </ul>
            </section>

            <button className="sn-button account-logout" type="button" disabled={busy} aria-busy={busy}
              onClick={real ? () => void run(real.onSignOut) : () => setMessage('Đăng xuất chưa khả dụng trong bản xem trước.')}>
              <LogoutIcon /> Đăng xuất tài khoản
            </button>
          </>
        ) : (
          <StatusState kind="empty" title="Chưa có hồ sơ tài khoản" message="Không có hồ sơ để hiển thị trong bản xem trước này." />
        )}
        {/* The live region is always present and visible (a region that appears together with its text is often not read). */}
        <div role="status">
          {message && (
            <div className="account-message">
              <span>{message}</span>
              <button type="button" aria-label="Đóng thông báo" onClick={() => setMessage('')}><X aria-hidden="true" /></button>
            </div>
          )}
        </div>
      </section>
      {landlordMode && onLandlordNavigate
        ? <LandlordNavigation activeDestination="account" onNavigate={onLandlordNavigate} />
        : <BottomNavigation activeDestination="account" enabledDestinations={['home', 'safe-room', 'contracts', 'account']} onNavigate={onNavigate} />}
    </main>
  )
}

function ProfileAvatar({ profile }: { profile: AccountProfile }) {
  return <div className="account-profile-avatar">{profile.avatarDataUrl ? <img src={profile.avatarDataUrl} alt="" /> : <span>{profile.fullName.trim().slice(0, 1) || 'S'}</span>}</div>
}

function RoleButton({ role, currentRole, onSelect, disabled }: { role: AccountRole; currentRole: AccountRole; onSelect: (role: AccountRole) => void; disabled?: boolean }) {
  const selected = role === currentRole
  return <button className={selected ? 'is-selected' : ''} type="button" aria-pressed={selected} disabled={disabled} onClick={() => onSelect(role)}>
    {role === 'tenant' ? <TenantIcon /> : <LandlordIcon />}<span>{role === 'tenant' ? 'Người thuê trọ' : 'Chủ cho thuê'}</span>{selected && <CheckIcon />}
  </button>
}

function PhoneIcon() { return <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 3h4l2 5-2.5 2a15 15 0 0 0 4.5 4.5l2-2.5 5 2v4c0 1.1-.9 2-2 2C10 20 4 14 4 5c0-1.1.9-2 2-2Z" /></svg> }
function MailIcon() { return <svg viewBox="0 0 24 24" aria-hidden="true"><rect x="3" y="5" width="18" height="14" rx="2" /><path d="m4 7 8 6 8-6" /></svg> }
function ShieldIcon() { return <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 2.5 19 5v6.2c0 4.6-3 8.2-7 10.3-4-2.1-7-5.7-7-10.3V5z" /><path d="m9 12 2 2 4-4" /></svg> }
function SwitchIcon() { return <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M7 7H3l4-4M3 7l4 4M17 17h4l-4 4m4-4-4-4M4 7h10a5 5 0 0 1 0 10H10" /></svg> }
function InfoIcon() { return <svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9" /><path d="M12 11v5m0-8h.01" /></svg> }
function ResetIcon() { return <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 11a8 8 0 1 1 2 6M4 5v6h6m2-2v4l3 2" /></svg> }
function BellIcon() { return <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M18 9a6 6 0 0 0-12 0c0 7-3 7-3 9h18c0-2-3-2-3-9M10 21h4" /></svg> }
function NotificationIcon() { return <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M18 9a6 6 0 0 0-12 0c0 7-3 7-3 9h18c0-2-3-2-3-9M10 21h4" /><path d="M19 4v4m-2-2h4" /></svg> }
function GlobeIcon() { return <svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9" /><path d="M3 12h18M12 3a14 14 0 0 1 0 18m0-18a14 14 0 0 0 0 18" /></svg> }
function ChevronIcon() { return <svg className="account-setting__chevron" viewBox="0 0 24 24" aria-hidden="true"><path d="m9 18 6-6-6-6" /></svg> }
function LogoutIcon() { return <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M10 17l5-5-5-5m5 5H3m9-9h7a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2h-7" /></svg> }
function TenantIcon() { return <svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="10" cy="8" r="3" /><path d="M4 19v-1a6 6 0 0 1 10-4m2 4 2 2 4-5" /></svg> }
function LandlordIcon() { return <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m3 10 9-7 9 7M5 9v11h14V9m-9 11v-6h4v6m-7-8h2m6 0h2" /></svg> }
function CheckIcon() { return <svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9" /><path d="m8 12 2.5 2.5L16 9" /></svg> }
function PencilIcon() { return <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m15 5 4 4M4 20l4.5-1 11-11a2.1 2.1 0 0 0-3-3l-11 11L4 20Z" /></svg> }
