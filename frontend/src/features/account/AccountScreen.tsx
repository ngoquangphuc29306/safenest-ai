import { useState } from 'react'
import SafeNestBrand from '../../components/SafeNestBrand'
import { BottomNavigation, type SafeRoomNavigationDestination } from '../safe-room/SafeRoom'
import type { AccountProfile, AccountRole } from './types'
import EditProfileScreen from './EditProfileScreen'
import LandlordNavigation from '../landlord/LandlordNavigation'
import type { LandlordNavigationDestination } from '../landlord/types'
import './account.css'

/** Present only for a real signed-in account: roles come from the backend, saves go to `PATCH /me`, logout ends the session. */
export interface RealAccountActions {
  ownedRoles: readonly AccountRole[]
  onSwitchRole: (role: AccountRole) => void
  /** Adds a role to the account via the backend; resolves with an error message, or nothing on success. */
  onActivateRole: (role: AccountRole) => Promise<string | void>
  onSaveProfile: (patch: { full_name?: string; phone?: string }) => Promise<string | void>
  onSignOut: () => Promise<string | void>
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

  if (editing && profile) {
    return <EditProfileScreen profile={profile} real={real ? { onSave: real.onSaveProfile } : undefined} onSave={(updated) => { onProfileChange(updated); setEditing(false) }} onCancel={() => setEditing(false)} />
  }

  async function run(action: () => Promise<string | void>) {
    setBusy(true)
    const failure = await action()
    setBusy(false)
    if (failure) setMessage(failure)
  }

  function showUnavailable(feature: string) {
    setMessage(`${feature} chưa được kết nối với dịch vụ tài khoản.`)
  }

  return (
    <main className="safe-room account-screen" aria-label="Tài khoản">
      <header className="account-screen__header safenest-centered-header"><SafeNestBrand /></header>
      <section className="account-screen__content">
        {profileLoading ? (
          <p className="account-screen__state" role="status">Đang tải hồ sơ xem trước…</p>
        ) : profile ? (
          <>
            {!real && import.meta.env.DEV && <p className="account-preview-note">Bản xem trước phát triển · Dữ liệu minh họa, chưa kết nối tài khoản thật.</p>}
            <section className="account-card account-profile-card">
              <ProfileAvatar profile={profile} />
              <div className="account-profile-card__details">
                <h1>{profile.fullName || 'Chưa cập nhật tên'}</h1>
                <p><PhoneIcon /> {profile.phone || 'Chưa cập nhật số điện thoại'}</p>
                <p><MailIcon /> {profile.email}</p>
                <span className="account-status account-status--preview"><ShieldIcon /> Chưa xác minh danh tính hoặc liên hệ</span>
              </div>
              <button className="account-profile-card__edit" type="button" onClick={() => setEditing(true)}><PencilIcon /> Sửa</button>
            </section>

            <section className="account-card account-role-card">
              <h2><SwitchIcon /> Vai trò hiện tại</h2>
              <p>{profile.role === 'tenant' ? 'Chuyển đổi linh hoạt giữa Người tìm trọ và Chủ trọ' : real ? 'Bạn đang dùng vai trò Chủ cho thuê' : 'Chế độ xem trước vai trò Chủ cho thuê'}</p>
              <div className="account-role-card__options" role="group" aria-label={real ? 'Vai trò' : 'Vai trò xem trước'}>
                {(['tenant', 'landlord'] as const).map((role) => (
                  <RoleButton key={role} role={role} currentRole={profile.role} disabled={busy}
                    onSelect={real
                      ? (picked) => (real.ownedRoles.includes(picked) ? real.onSwitchRole(picked) : setPendingRole(picked))
                      : (picked) => onProfileChange({ ...profile, role: picked })} />
                ))}
              </div>
              {real && pendingRole && (
                <div className="account-role-card__notice" role="alert">
                  <InfoIcon />
                  <span>Thêm vai trò {pendingRole === 'landlord' ? 'Chủ cho thuê' : 'Người thuê trọ'} vào tài khoản? Vai trò đã thêm không thể gỡ.</span>
                  <button type="button" disabled={busy} onClick={() => { const role = pendingRole; setPendingRole(null); void run(() => real.onActivateRole(role)) }}>Xác nhận</button>
                  <button type="button" disabled={busy} onClick={() => setPendingRole(null)}>Huỷ</button>
                </div>
              )}
              <div className="account-role-card__notice"><InfoIcon /><span>{real ? 'Vai trò được máy chủ xác nhận cho tài khoản của bạn.' : 'Vai trò chỉ thay đổi trong bản xem trước này; quyền truy cập chưa được máy chủ xác nhận.'}</span></div>
            </section>

            <section className="account-security">
              <h2>BẢO MẬT &amp; TIỆN ÍCH</h2>
              <div className="account-card account-security-card">
                <button type="button" className="account-setting" onClick={() => showUnavailable('Đổi mật khẩu')}>
                  <span className="account-setting__icon"><ResetIcon /></span><span className="account-setting__copy"><b>Đổi mật khẩu</b></span><ChevronIcon />
                </button>
                {!real && <div className="account-setting">
                  <span className="account-setting__icon"><BellIcon /></span><span className="account-setting__copy"><b>Thông báo</b><small>Thay đổi cục bộ trong bản xem trước</small></span>
                  <button className={`account-switch${notificationsEnabled ? ' is-on' : ''}`} type="button" role="switch" aria-checked={notificationsEnabled} aria-label="Thông báo trong bản xem trước" onClick={() => setNotificationsEnabled((enabled) => !enabled)}><span /></button>
                </div>}
                {!real && <button type="button" className="account-setting" onClick={onOpenNotifications}>
                  <span className="account-setting__icon"><NotificationIcon /></span><span className="account-setting__copy"><b>Trung tâm thông báo</b><small>Xem hoạt động và cập nhật</small></span><ChevronIcon />
                </button>}
                <button type="button" className="account-setting" onClick={() => showUnavailable('Cài đặt ứng dụng & ngôn ngữ')}>
                  <span className="account-setting__icon"><GlobeIcon /></span><span className="account-setting__copy"><b>Cài đặt ứng dụng &amp; Ngôn ngữ</b><small>Tiếng Việt (VN)</small></span><ChevronIcon />
                </button>
              </div>
            </section>

            <button className="account-logout" type="button" disabled={busy} onClick={real ? () => void run(real.onSignOut) : () => showUnavailable('Đăng xuất tài khoản')}><LogoutIcon /> Đăng xuất tài khoản</button>
          </>
        ) : (
          <section className="account-screen__state" aria-live="polite">
            <h1>Chưa có hồ sơ tài khoản</h1>
            <p>Hồ sơ sẽ hiển thị sau khi tích hợp Supabase Auth và API tài khoản.</p>
          </section>
        )}
        {message && <div className="account-message" role="status"><span>{message}</span><button type="button" aria-label="Đóng thông báo" onClick={() => setMessage('')}>×</button></div>}
      </section>
      {landlordMode && onLandlordNavigate
        ? <LandlordNavigation activeDestination="account" onNavigate={onLandlordNavigate} />
        : <BottomNavigation activeDestination="account" enabledDestinations={['safe-room', 'contracts', 'account']} onNavigate={onNavigate} />}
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
