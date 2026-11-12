import { useState } from 'react'
import SafeNestBrand from '../../components/SafeNestBrand'
import StatusState from '../../components/ui/StatusState'
import LandlordNavigation from './LandlordNavigation'
import type { LandlordDashboardPreviewData, LandlordNavigationDestination, LandlordListingPreview } from './types'
import '../../components/ui/ui.css'
import './landlord.css'
import './landlord-rooms.css'

type RoomsTab = 'published' | 'pending_review' | 'approved' | 'rejected'

interface LandlordRoomsScreenProps {
  data: LandlordDashboardPreviewData
  activeDestination: LandlordNavigationDestination
  onNavigate: (destination: LandlordNavigationDestination) => void
  preview?: boolean
}

const tabs: Array<{ id: RoomsTab; label: string }> = [
  { id: 'published', label: 'Đã đăng' },
  { id: 'pending_review', label: 'Chờ duyệt' },
  { id: 'approved', label: 'Đã duyệt' },
  { id: 'rejected', label: 'Bị từ chối' },
]

const emptyMessages: Record<RoomsTab, string> = {
  published: 'Chưa có phòng đang được đăng.',
  pending_review: 'Không có phòng đang chờ duyệt.',
  approved: 'Không có phòng đã duyệt.',
  rejected: 'Không có phòng bị từ chối.',
}

export default function LandlordRoomsScreen({ data, activeDestination, onNavigate, preview = false }: LandlordRoomsScreenProps) {
  const [selectedTab, setSelectedTab] = useState<RoomsTab>('published')
  const visibleListings = data.listings.filter((listing) => matchesTab(listing, selectedTab))
  // Only the development preview has listings; a real landlord's list is not read by this app yet, so there is nothing to filter.
  const fixtures = import.meta.env.DEV && preview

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
        <section className="landlord-rooms__content">
          <div className="landlord-dashboard__panel">
            <StatusState
              kind="empty"
              title="Danh sách phòng chưa được kết nối"
              message="Ứng dụng chưa đọc danh sách phòng và trạng thái duyệt của bạn từ máy chủ, nên không có gì để lọc ở đây."
              action={{ label: 'Tạo tin đăng', onClick: () => onNavigate('create-listing') }}
            />
          </div>
        </section>
      )}

      <LandlordNavigation activeDestination={activeDestination} onNavigate={onNavigate} />
    </main>
  )
}

function matchesTab(listing: LandlordListingPreview, tab: RoomsTab) {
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
