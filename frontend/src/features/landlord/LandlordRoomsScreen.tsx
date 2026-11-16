import { useState } from 'react'
import SafeNestBrand from '../../components/SafeNestBrand'
import StatusState from '../../components/ui/StatusState'
import LandlordNavigation from './LandlordNavigation'
import { useLandlordListings } from './useLandlordListings'
import { ROOMS_TABS, formatCreatedDate, matchesTab as matchesLiveTab, statusLabel, visibilityLabel, type RoomsTab } from './listingStatus'
import type { LandlordDashboardPreviewData, LandlordNavigationDestination, LandlordListingPreview } from './types'
import '../../components/ui/ui.css'
import './landlord.css'
import './landlord-rooms.css'

type PreviewTab = 'published' | 'pending_review' | 'approved' | 'rejected'

interface LandlordRoomsScreenProps {
  data: LandlordDashboardPreviewData
  activeDestination: LandlordNavigationDestination
  onNavigate: (destination: LandlordNavigationDestination) => void
  preview?: boolean
  userId?: string | null
  /** Opens the editor for a listing of the signed-in landlord (real mode). */
  onOpenListing?: (listingId: string) => void
}

const tabs: Array<{ id: PreviewTab; label: string }> = [
  { id: 'published', label: 'Đã đăng' },
  { id: 'pending_review', label: 'Chờ duyệt' },
  { id: 'approved', label: 'Đã duyệt' },
  { id: 'rejected', label: 'Bị từ chối' },
]

const emptyMessages: Record<PreviewTab, string> = {
  published: 'Chưa có phòng đang được đăng.',
  pending_review: 'Không có phòng đang chờ duyệt.',
  approved: 'Không có phòng đã duyệt.',
  rejected: 'Không có phòng bị từ chối.',
}

export default function LandlordRoomsScreen({ data, activeDestination, onNavigate, preview = false, userId = null, onOpenListing = () => undefined }: LandlordRoomsScreenProps) {
  const [selectedTab, setSelectedTab] = useState<PreviewTab>('published')
  const visibleListings = data.listings.filter((listing) => matchesTab(listing, selectedTab))
  // Fixture listings exist only in the development preview; a signed-in landlord's list is read from the backend (LiveRooms).
  const fixtures = import.meta.env.DEV && preview
  const listings = useLandlordListings(PAGE_SIZE, !fixtures, userId)

  return (
    <main className="safe-room landlord-rooms" aria-label="Danh sách phòng">
      <header className="landlord-rooms__header safenest-centered-header">
        <SafeNestBrand />
        <div className="landlord-rooms__title">
          <h1>Danh sách phòng</h1>
          <p>Quản lý phòng cho thuê</p>
        </div>
      </header>

      {fixtures ? (
        <>
          <div className="landlord-rooms__tabs" role="group" aria-label="Lọc phòng theo trạng thái">
            {tabs.map((tab) => (
              <button
                key={tab.id}
                className={`landlord-rooms__tab${selectedTab === tab.id ? ' is-active' : ''}`}
                type="button"
                aria-pressed={selectedTab === tab.id}
                onClick={() => setSelectedTab(tab.id)}
              >
                {tab.label}
              </button>
            ))}
          </div>

          <section className="landlord-rooms__content" aria-label={`Phòng ${tabs.find((tab) => tab.id === selectedTab)?.label.toLowerCase()}`}>
            <p className="landlord-dashboard__preview-note" role="note">Bản xem trước phát triển · Dữ liệu minh họa</p>
            <p className="sn-visually-hidden" role="status">{visibleListings.length} phòng</p>
            {visibleListings.length ? (
              <ul className="landlord-rooms__list">
                {visibleListings.map((listing) => <li key={listing.id}><LandlordRoomCard listing={listing} /></li>)}
              </ul>
            ) : (
              <p className="landlord-dashboard__empty">{emptyMessages[selectedTab]}</p>
            )}
          </section>
        </>
      ) : (
        <LiveRooms listings={listings} onCreate={() => onNavigate('create-listing')} onOpenListing={onOpenListing} />
      )}

      <LandlordNavigation activeDestination={activeDestination} onNavigate={onNavigate} />
    </main>
  )
}

const PAGE_SIZE = 20

/** The signed-in landlord's real listings (D10). Tabs filter the pages loaded so far, not the whole account. */
function LiveRooms({ listings, onCreate, onOpenListing }: { listings: ReturnType<typeof useLandlordListings>; onCreate: () => void; onOpenListing: (id: string) => void }) {
  const [tab, setTab] = useState<RoomsTab>('all')
  const visible = listings.items.filter((item) => matchesLiveTab(tab, item.latest_version_status))
  const showList = !listings.loading && !listings.error
  return (
    <>
      <div className="landlord-rooms__tabs" role="group" aria-label="Lọc phòng theo trạng thái">
        {ROOMS_TABS.map((entry) => (
          <button key={entry.id} className={`landlord-rooms__tab${tab === entry.id ? ' is-active' : ''}`} type="button" aria-pressed={tab === entry.id} onClick={() => setTab(entry.id)}>{entry.label}</button>
        ))}
      </div>
      <section className="landlord-rooms__content" aria-label="Tin đăng của bạn">
        {listings.loading && <StatusState kind="loading" message="Đang tải danh sách tin đăng…" />}
        {listings.error && <StatusState kind="error" title="Không tải được danh sách" message={listings.error} onRetry={() => void listings.reload()} />}
        {showList && listings.items.length === 0 && <StatusState kind="empty" title="Bạn chưa có tin đăng nào" message="Tạo tin đăng đầu tiên để gửi duyệt." action={{ label: 'Tạo tin đăng', onClick: onCreate }} />}
        {showList && listings.items.length > 0 && (
          <>
            {listings.hasMore && <p className="landlord-rooms__note" role="note">Bộ lọc chỉ áp dụng cho các tin đã tải. Bấm “Tải thêm” để xem tiếp.</p>}
            <p className="sn-visually-hidden" role="status">{visible.length} tin</p>
            {visible.length === 0 ? <p className="landlord-dashboard__empty">Không có tin nào trong mục này.</p> : (
              <ul className="landlord-rooms__list">
                {visible.map((item) => (
                  <li key={item.id}>
                    <button className="landlord-room-card landlord-room-card--button" type="button" onClick={() => onOpenListing(item.id)}>
                      <span className="landlord-room-card__title">{item.title?.trim() || 'Tin chưa có tiêu đề'}</span>
                      <span className="landlord-room-card__states">
                        <span className={`landlord-status is-${item.latest_version_status ?? 'none'}`}>{statusLabel(item.latest_version_status)}</span>
                        <span className="landlord-status is-visibility">{visibilityLabel(item)}</span>
                      </span>
                      <span className="landlord-room-card__location">Tạo ngày {formatCreatedDate(item.created_at)}</span>
                    </button>
                  </li>
                ))}
              </ul>
            )}
            {listings.hasMore && <button className="sn-button sn-button--secondary" type="button" disabled={listings.loadingMore} onClick={() => void listings.loadMore()}>{listings.loadingMore ? 'Đang tải…' : 'Tải thêm'}</button>}
          </>
        )}
      </section>
    </>
  )
}

function matchesTab(listing: LandlordListingPreview, tab: PreviewTab) {
  if (tab === 'published') return listing.publicationState === 'published'
  if (tab === 'pending_review') return listing.moderationStatus === 'pending_review'
  if (tab === 'approved') return listing.moderationStatus === 'approved'
  return listing.moderationStatus === 'rejected'
}

const moderationLabel: Record<LandlordListingPreview['moderationStatus'], string> = {
  pending_review: 'Chờ duyệt', approved: 'Đã duyệt', rejected: 'Bị từ chối',
}

function LandlordRoomCard({ listing }: { listing: LandlordListingPreview }) {
  const location = [listing.district, listing.province].filter(Boolean).join(' – ') || 'Địa điểm chưa cập nhật'
  const area = listing.areaM2 === null ? 'Chưa cập nhật diện tích' : `${formatNumber(listing.areaM2)} m²`
  return (
    <article className="landlord-room-card">
      <h2>{listing.title}</h2>
      <p className="landlord-room-card__location">{location} · {area}</p>
      <p className="landlord-room-card__price">{formatNumber(listing.rentVnd)}đ / tháng</p>
      {/* The listing's own states, not the tab it was found under. */}
      <p className="landlord-room-card__states">
        <span className={`landlord-status is-${listing.moderationStatus}`}>{moderationLabel[listing.moderationStatus]}</span>
        <span className="landlord-status is-visibility">{listing.publicationState === 'published' ? 'Đang hiển thị' : 'Chưa hiển thị'}</span>
      </p>
    </article>
  )
}

function formatNumber(value: number) {
  return new Intl.NumberFormat('vi-VN').format(value)
}
