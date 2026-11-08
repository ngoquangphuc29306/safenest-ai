import type { ReactNode } from 'react'
import SafeNestBrand from '../../components/SafeNestBrand'
import LandlordNavigation from './LandlordNavigation'
import type { AccountProfile } from '../account/types'
import type { LandlordDashboardPreviewData, LandlordNavigationDestination, LandlordListingPreview } from './types'
import './landlord.css'

interface LandlordDashboardProps {
  profile: AccountProfile | null
  data: LandlordDashboardPreviewData
  activeDestination: LandlordNavigationDestination
  onNavigate: (destination: LandlordNavigationDestination) => void
  notice: string
  onDismissNotice: () => void
  unreadNotificationCount: number
  onOpenNotifications: () => void
  /** Development preview data only; false for a real signed-in landlord. */
  preview?: boolean
}

const statusCopy = {
  pending_review: 'Chờ duyệt',
  approved: 'Đã duyệt',
  rejected: 'Bị từ chối',
} satisfies Record<LandlordListingPreview['moderationStatus'], string>

export default function LandlordDashboard({ profile, data, activeDestination, onNavigate, notice, onDismissNotice, unreadNotificationCount, onOpenNotifications, preview = false }: LandlordDashboardProps) {
  const counts = data.listings.reduce((total, listing) => {
    total[listing.moderationStatus] += 1
    return total
  }, { pending_review: 0, approved: 0, rejected: 0 })
  const displayName = profile?.fullName.trim() || 'Chủ trọ'
  const isRoomsPage = activeDestination === 'rooms'
  const listings = isRoomsPage ? data.listings : data.listings.slice(0, 2)

  return (
    <main className="safe-room landlord-dashboard" aria-label="Trang chủ Chủ trọ">
      <header className="landlord-dashboard__header safenest-landlord-header">
        <SafeNestBrand variant="landlord" />
        <button className="landlord-dashboard__notification-button" type="button" aria-label={`Mở trung tâm thông báo${unreadNotificationCount ? `, ${unreadNotificationCount} chưa đọc` : ''}`} onClick={onOpenNotifications}>
          <BellIcon />
          {unreadNotificationCount > 0 && <span aria-label={`${unreadNotificationCount} chưa đọc`}>{unreadNotificationCount > 9 ? '9+' : unreadNotificationCount}</span>}
        </button>
      </header>

      <section className="landlord-dashboard__scroll" aria-live="polite">
        {isRoomsPage ? (
          <div className="landlord-dashboard__section-heading landlord-dashboard__rooms-heading">
            <h1>Phòng trọ</h1>
            <span>{data.listings.length} tin</span>
          </div>
        ) : (
          <>
            <section className="landlord-dashboard__greeting">
              <h1 title={`Xin chào, ${displayName}!`}>Xin chào, {displayName}!</h1>
              <p>Quản lý phòng cho thuê của bạn</p>
            </section>
            <div className="landlord-dashboard__account-badge" role="status">
              <span><CheckIcon /> Tài khoản chủ trọ</span>
              <b className={`is-${data.verificationStatus}`}>{verificationLabel[data.verificationStatus]}</b>
            </div>

            <section className="landlord-dashboard__stats" aria-label="Tổng quan tin đăng">
              <h2>Tổng quan tin đăng</h2>
              <div className="landlord-dashboard__stat-grid">
                <StatCard label="Tổng tin đăng" count={data.listings.length} tone="mint" icon={<PlusIcon />} />
                <StatCard label="Chờ duyệt" count={counts.pending_review} tone="amber" icon={<ClockIcon />} />
                <StatCard label="Đã duyệt" count={counts.approved} tone="green" icon={<CheckIcon />} />
                <StatCard label="Bị từ chối" count={counts.rejected} tone="red" icon={<CrossIcon />} />
              </div>
            </section>

            <button className="landlord-dashboard__create-button" type="button" onClick={() => onNavigate('create-listing')}>
              <PlusIcon /> Đăng tin cho thuê mới
            </button>
          </>
        )}

        <section className="landlord-dashboard__listings">
          {!isRoomsPage && (
            <div className="landlord-dashboard__section-heading">
              <h2>Tin đăng gần đây</h2>
              <button type="button" onClick={() => onNavigate('rooms')}>Xem tất cả ›</button>
            </div>
          )}
          {listings.length > 0 ? (
            <div className="landlord-dashboard__listing-list">
              {listings.map((listing) => <ListingCard key={listing.id} listing={listing} />)}
            </div>
          ) : (
            <div className="landlord-dashboard__empty">
              <HouseIcon />
              <p>Chưa có tin đăng nào.</p>
              <span>Tin đăng sẽ hiển thị tại đây sau khi được tạo.</span>
            </div>
          )}
        </section>

        {!isRoomsPage && (
          <section className="landlord-dashboard__notices" id="landlord-notifications">
            <h2>Thông báo</h2>
            {data.notices.length ? data.notices.map((item) => (
              <article className="landlord-dashboard__notice" key={item.id}>
                <span className="landlord-dashboard__notice-icon"><NoticeIcon /></span>
                <div><strong>{item.title}</strong><p>{item.message}</p></div>
              </article>
            )) : <p className="landlord-dashboard__notice-empty">Bạn chưa có thông báo mới.</p>}
          </section>
        )}
        {import.meta.env.DEV && preview && <p className="landlord-dashboard__preview-note">Bản xem trước phát triển · Dữ liệu minh họa, chưa kết nối dịch vụ Chủ trọ</p>}
        {notice && <div className="landlord-dashboard__toast" role="status"><span>{notice}</span><button type="button" aria-label="Đóng thông báo" onClick={onDismissNotice}>×</button></div>}
      </section>

      <LandlordNavigation activeDestination={activeDestination} onNavigate={onNavigate} />
    </main>
  )
}

const verificationLabel = {
  unverified: 'Chưa xác minh',
  pending: 'Đang xác minh',
  verified: 'Đã xác minh',
} as const

function StatCard({ label, count, tone, icon }: { label: string; count: number; tone: string; icon: ReactNode }) {
  return <article className={`landlord-dashboard__stat-card is-${tone}`}><div><span>{label}</span><strong>{String(count).padStart(2, '0')}</strong></div><i aria-hidden="true">{icon}</i></article>
}

function ListingCard({ listing }: { listing: LandlordListingPreview }) {
  return (
    <article className="landlord-dashboard__listing-card">
      {listing.imageUrl ? <img className="landlord-dashboard__listing-image" src={listing.imageUrl} alt="" /> : (
        <div className="landlord-dashboard__listing-placeholder" aria-hidden="true">
          <span className="landlord-dashboard__listing-scene">
            <i className="landlord-dashboard__listing-window" />
            <i className="landlord-dashboard__listing-window" />
            <i className="landlord-dashboard__listing-door" />
          </span>
        </div>
      )}
      <div className="landlord-dashboard__listing-copy">
        <h3>{listing.title}</h3>
        <p>{listing.district}, {listing.province}</p>
        <strong>{new Intl.NumberFormat('vi-VN').format(listing.rentVnd)}đ/tháng</strong>
        <span className={`landlord-dashboard__listing-status is-${listing.moderationStatus}`}>{statusCopy[listing.moderationStatus]}</span>
      </div>
    </article>
  )
}

function BellIcon() { return <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M18 9a6 6 0 0 0-12 0c0 7-3 7-3 9h18c0-2-3-2-3-9M10 21h4" /></svg> }
function CheckIcon() { return <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m5 12 4 4L19 6" /></svg> }
function PlusIcon() { return <svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9" /><path d="M12 7v10M7 12h10" /></svg> }
function ClockIcon() { return <svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9" /><path d="M12 7v5l3 2" /></svg> }
function CrossIcon() { return <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m7 7 10 10M17 7 7 17" /></svg> }
function HouseIcon() { return <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m3 10 9-7 9 7v10H3zM9 20v-7h6v7" /></svg> }
function NoticeIcon() { return <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3v10m0 4v.1" /><circle cx="12" cy="12" r="10" /></svg> }
