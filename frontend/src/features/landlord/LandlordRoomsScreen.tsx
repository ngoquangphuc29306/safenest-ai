import { useState } from 'react'
import SafeNestBrand from '../../components/SafeNestBrand'
import LandlordNavigation from './LandlordNavigation'
import type { LandlordDashboardPreviewData, LandlordNavigationDestination, LandlordListingPreview } from './types'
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

  return (
    <main className="safe-room landlord-rooms" aria-label="Danh sách phòng">
      <header className="landlord-rooms__header safenest-centered-header">
        <SafeNestBrand />
        <div className="landlord-rooms__title">
          <h1>Danh sách phòng</h1>
          <p>Quản lý phòng cho thuê</p>
        </div>
      </header>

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

      <section className="landlord-rooms__content" aria-label={`${tabs.find((tab) => tab.id === selectedTab)?.label} phòng`}>
        {import.meta.env.DEV && preview && <p className="landlord-rooms__preview-note">Dữ liệu xem trước trong môi trường phát triển</p>}
        {visibleListings.length ? (
          <div className="landlord-rooms__list" aria-live="polite">
            {visibleListings.map((listing) => <LandlordRoomCard key={listing.id} listing={listing} selectedTab={selectedTab} />)}
          </div>
        ) : (
          <div className="landlord-rooms__empty" role="status">
            <BuildingIcon />
            <p>{emptyMessages[selectedTab]}</p>
          </div>
        )}
      </section>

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

function LandlordRoomCard({ listing, selectedTab }: { listing: LandlordListingPreview; selectedTab: RoomsTab }) {
  const location = [listing.district, listing.province].filter(Boolean).join(' - ') || 'Địa điểm chưa cập nhật'
  const area = listing.areaM2 === null ? 'Chưa cập nhật diện tích' : `${formatNumber(listing.areaM2)}m²`
  return (
    <article className="landlord-room-card">
      <div className="landlord-room-card__heading">
        <h2 title={listing.title}>{listing.title}</h2>
        <span className={`landlord-room-card__status is-${selectedTab}`}>{tabs.find((tab) => tab.id === selectedTab)?.label}</span>
      </div>
      <p className="landlord-room-card__location">{location} · {area}</p>
      <p className="landlord-room-card__price">{formatNumber(listing.rentVnd)}đ / tháng</p>
    </article>
  )
}

function formatNumber(value: number) {
  return new Intl.NumberFormat('vi-VN').format(value)
}

function BuildingIcon() {
  return <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 21V7l8-4v18M12 10l8-3v14H4M2 21h20M7 10v1m0 3v1m0 3v1m9-7v1m0 3v1m0 3v1" /></svg>
}
