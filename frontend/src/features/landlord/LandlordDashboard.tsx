import type { ReactNode } from 'react'
import { Bell, Check, CircleAlert, Clock, FilePlus2, House, ChevronRight, X } from 'lucide-react'
import SafeNestBrand from '../../components/SafeNestBrand'
import StatusState from '../../components/ui/StatusState'
import LandlordNavigation from './LandlordNavigation'
import { useLandlordListings } from './useLandlordListings'
import { countByStatus } from './listingStatus'
import type { AccountProfile } from '../account/types'
import type { LandlordDashboardPreviewData, LandlordNavigationDestination, LandlordListingPreview } from './types'
import '../../components/ui/ui.css'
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
  userId?: string | null
}

const listingStatusLabel = {
  pending_review: 'Chờ duyệt',
  approved: 'Đã duyệt',
  rejected: 'Bị từ chối',
} satisfies Record<LandlordListingPreview['moderationStatus'], string>

const verificationLabel = {
  unverified: 'Chưa xác minh',
  pending: 'Đang xác minh',
  verified: 'Đã xác minh',
} as const

export default function LandlordDashboard({ profile, data, activeDestination, onNavigate, notice, onDismissNotice, unreadNotificationCount, onOpenNotifications, preview = false, userId = null }: LandlordDashboardProps) {
  const displayName = profile?.fullName.trim() || 'Chủ trọ'
  // Only the development preview has listing data. A real landlord's listings, review states and verification are not read
  // by this app yet, so nothing below may look like real counts, a verification state or an empty inbox.
  const fixtures = import.meta.env.DEV && preview

  return (
    <main className="safe-room landlord-dashboard" aria-label="Trang chủ Chủ trọ">
      <header className="landlord-dashboard__header safenest-landlord-header">
        <SafeNestBrand variant="landlord" />
        <button className="landlord-dashboard__notification-button" type="button" aria-label={`Mở trung tâm thông báo${unreadNotificationCount ? `, ${unreadNotificationCount} chưa đọc` : ''}`} onClick={onOpenNotifications}>
          <Bell aria-hidden="true" />
          {unreadNotificationCount > 0 && <span aria-hidden="true">{unreadNotificationCount > 9 ? '9+' : unreadNotificationCount}</span>}
        </button>
      </header>

      <div className="landlord-dashboard__scroll">
        <section className="landlord-dashboard__greeting">
          <h1>Xin chào, {displayName}!</h1>
          <p>Quản lý phòng cho thuê của bạn</p>
        </section>

        {fixtures ? <PreviewOverview data={data} onNavigate={onNavigate} /> : <LiveOverview onNavigate={onNavigate} userId={userId} />}

        {/* The live region is always present (empty until there is a notice) so the text is announced when it arrives. */}
        <div role="status" className="landlord-dashboard__toast-region">
          {notice && (
            <div className="landlord-dashboard__toast">
              <span>{notice}</span>
              <button type="button" aria-label="Đóng thông báo" onClick={onDismissNotice}><X aria-hidden="true" /></button>
            </div>
          )}
        </div>
      </div>

      <LandlordNavigation activeDestination={activeDestination} onNavigate={onNavigate} />
    </main>
  )
}

/** Real mode (D11): counts by status from the first page (up to 100 listings). No analytics, no verification state. */
function LiveOverview({ onNavigate, userId }: { onNavigate: (destination: LandlordNavigationDestination) => void; userId: string | null }) {
  const listings = useLandlordListings(100, true, userId)
  const counts = countByStatus(listings.items)
  return (
    <>
      {listings.loading && <StatusState kind="loading" message="Đang tải tổng quan tin đăng…" />}
      {listings.error && <StatusState kind="error" title="Không tải được tổng quan" message={listings.error} onRetry={() => void listings.reload()} />}
      {!listings.loading && !listings.error && (
        <section className="landlord-dashboard__section" aria-labelledby="landlord-stats-title">
          <h2 id="landlord-stats-title">Tổng quan tin đăng</h2>
          <dl className="landlord-dashboard__stat-grid">
            <StatCard label="Nháp" count={counts.draft} tone="total" icon={<FilePlus2 />} />
            <StatCard label="Chờ duyệt" count={counts.pending_review} tone="pending" icon={<Clock />} />
            <StatCard label="Đã duyệt" count={counts.approved} tone="approved" icon={<Check />} />
            <StatCard label="Bị từ chối" count={counts.rejected} tone="rejected" icon={<X />} />
          </dl>
          {listings.hasMore && <p className="landlord-dashboard__counts-note">Số liệu tính trong 100 tin gần nhất.</p>}
        </section>
      )}
      <button className="sn-button sn-button--primary" type="button" onClick={() => onNavigate('create-listing')}><FilePlus2 aria-hidden="true" /> Tạo tin đăng</button>
      <button className="sn-button sn-button--secondary" type="button" onClick={() => onNavigate('rooms')}>Xem danh sách tin đăng</button>
    </>
  )
}

/** Development preview only: synthetic listings, notices and verification state, labelled as such. */
function PreviewOverview({ data, onNavigate }: { data: LandlordDashboardPreviewData; onNavigate: (destination: LandlordNavigationDestination) => void }) {
  const counts = data.listings.reduce((total, listing) => {
    total[listing.moderationStatus] += 1
    return total
  }, { pending_review: 0, approved: 0, rejected: 0 })
  return (
    <>
      <p className="landlord-dashboard__preview-note" role="note">Bản xem trước phát triển · Dữ liệu minh họa, chưa kết nối dịch vụ Chủ trọ</p>
      <p className="landlord-dashboard__account-badge">
        <span>Xác minh chủ trọ</span>
        <b className={`is-${data.verificationStatus}`}>{verificationLabel[data.verificationStatus]}</b>
      </p>

      <section className="landlord-dashboard__section" aria-labelledby="landlord-stats-title">
        <h2 id="landlord-stats-title">Tổng quan tin đăng</h2>
        <dl className="landlord-dashboard__stat-grid">
          <StatCard label="Tổng tin đăng" count={data.listings.length} tone="total" icon={<FilePlus2 />} />
          <StatCard label="Chờ duyệt" count={counts.pending_review} tone="pending" icon={<Clock />} />
          <StatCard label="Đã duyệt" count={counts.approved} tone="approved" icon={<Check />} />
          <StatCard label="Bị từ chối" count={counts.rejected} tone="rejected" icon={<X />} />
        </dl>
      </section>

      <button className="sn-button sn-button--primary" type="button" onClick={() => onNavigate('create-listing')}>
        <FilePlus2 aria-hidden="true" /> Tạo tin đăng
      </button>

      <section className="landlord-dashboard__section" aria-labelledby="landlord-recent-title">
        <div className="landlord-dashboard__section-heading">
          <h2 id="landlord-recent-title">Tin đăng gần đây</h2>
          <button type="button" onClick={() => onNavigate('rooms')}>Xem tất cả <ChevronRight aria-hidden="true" /></button>
        </div>
        {data.listings.length > 0 ? (
          <ul className="landlord-dashboard__listing-list">
            {data.listings.slice(0, 2).map((listing) => <li key={listing.id}><ListingCard listing={listing} /></li>)}
          </ul>
        ) : (
          <p className="landlord-dashboard__empty"><House aria-hidden="true" /> Chưa có tin đăng nào trong dữ liệu minh họa.</p>
        )}
      </section>

      <section className="landlord-dashboard__section" aria-labelledby="landlord-notices-title">
        <h2 id="landlord-notices-title">Thông báo</h2>
        {data.notices.length ? (
          <ul className="landlord-dashboard__notices">
            {data.notices.map((item) => (
              <li className="landlord-dashboard__notice" key={item.id}>
                <CircleAlert aria-hidden="true" />
                <div><strong>{item.title}</strong><p>{item.message}</p></div>
              </li>
            ))}
          </ul>
        ) : <p className="landlord-dashboard__empty">Không có thông báo trong dữ liệu minh họa.</p>}
      </section>
    </>
  )
}

function StatCard({ label, count, tone, icon }: { label: string; count: number; tone: string; icon: ReactNode }) {
  return (
    <div className={`landlord-dashboard__stat-card is-${tone}`}>
      <dt>{label}</dt>
      <dd>{count}</dd>
      <span aria-hidden="true">{icon}</span>
    </div>
  )
}

function ListingCard({ listing }: { listing: LandlordListingPreview }) {
  return (
    <article className="landlord-dashboard__listing-card">
      {listing.imageUrl
        ? <img className="landlord-dashboard__listing-image" src={listing.imageUrl} alt="" />
        : <span className="landlord-dashboard__listing-image landlord-dashboard__listing-image--none" aria-hidden="true"><House /></span>}
      <div className="landlord-dashboard__listing-copy">
        <h3>{listing.title}</h3>
        <p>{[listing.district, listing.province].filter(Boolean).join(', ')}</p>
        <strong>{new Intl.NumberFormat('vi-VN').format(listing.rentVnd)}đ/tháng</strong>
        <span className={`landlord-status is-${listing.moderationStatus}`}>{listingStatusLabel[listing.moderationStatus]}</span>
      </div>
    </article>
  )
}
