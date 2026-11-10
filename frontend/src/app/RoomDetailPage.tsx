import { useState, type ComponentType } from 'react'
import { ArrowLeft, Bookmark, CarFront, Copy, Droplets, House, MapPin, Share2, Snowflake, Users, Wallet, Wifi, Zap, CookingPot, Bath, Clock3, Refrigerator, WashingMachine } from 'lucide-react'
import { frontendPreviewEnabled } from './frontendPreview'
import { previewRoomFixtures } from './roomFixtures'
import '../RoomDetailPage.css'

const money = (value: number) => `${new Intl.NumberFormat('vi-VN').format(value)} đ`

const amenityDisplay: Record<string, { label: string; icon: ComponentType<{ size?: number; 'aria-hidden'?: boolean }> }> = {
  wifi: { label: 'Wi-Fi', icon: Wifi },
  'air-conditioner': { label: 'Điều hòa', icon: Snowflake },
  parking: { label: 'Chỗ để xe', icon: CarFront },
  kitchen: { label: 'Bếp', icon: CookingPot },
  bathroom: { label: 'Phòng tắm', icon: Bath },
  'flexible-hours': { label: 'Giờ giấc tự do', icon: Clock3 },
  fridge: { label: 'Tủ lạnh', icon: Refrigerator },
  'washing-machine': { label: 'Máy giặt', icon: WashingMachine },
}

const galleryPositions = ['center center', 'left center', 'right center']

function RoomDetailPage({ roomId, onBack, backDestination }: { roomId: string; onBack: () => void; backDestination: 'home' | 'search-results' }) {
  const room = frontendPreviewEnabled ? previewRoomFixtures.find(({ id }) => id === roomId) : undefined
  const [activeImage, setActiveImage] = useState(0)
  const [imageFailed, setImageFailed] = useState(false)
  const [saved, setSaved] = useState(() => frontendPreviewEnabled && window.sessionStorage.getItem(`safenest.preview.saved-room.${roomId}`) === '1')
  const [notice, setNotice] = useState('')

  function toggleSaved() {
    const next = !saved
    setSaved(next)
    window.sessionStorage.setItem(`safenest.preview.saved-room.${roomId}`, next ? '1' : '0')
    setNotice(next ? 'Đã lưu phòng trong phiên xem thử.' : 'Đã bỏ lưu phòng trong phiên xem thử.')
  }

  async function shareRoom() {
    const url = new URL(`/rooms/${encodeURIComponent(roomId)}`, window.location.origin).toString()
    try {
      if (navigator.share) {
        setNotice('Đang mở tùy chọn chia sẻ…')
        await navigator.share({ title: room?.description ?? 'Phòng trọ mẫu', url })
        setNotice('Đã chia sẻ liên kết phòng mẫu.')
        return
      }
      await navigator.clipboard.writeText(url)
      setNotice('Đã sao chép liên kết phòng mẫu.')
    } catch (error) {
      if (error instanceof DOMException && error.name === 'AbortError') { setNotice(''); return }
      setNotice('Chưa thể chia sẻ liên kết. Hãy sao chép địa chỉ trên thanh trình duyệt.')
    }
  }

  return <main className="room-detail">
    <header className="room-detail__header">
      <button type="button" aria-label={backDestination === 'home' ? 'Quay lại trang chủ' : 'Quay lại kết quả tìm kiếm'} onClick={onBack}><ArrowLeft size={24} aria-hidden="true" /></button>
      <h1>Chi tiết phòng trọ</h1>
      {room && <div className="room-detail__header-actions">
        <button type="button" aria-label="Chia sẻ phòng" onClick={shareRoom}><Share2 size={22} aria-hidden="true" /></button>
        <button type="button" aria-label={saved ? 'Bỏ lưu phòng mẫu' : 'Lưu phòng mẫu'} aria-pressed={saved} onClick={toggleSaved}><Bookmark size={24} fill={saved ? 'currentColor' : 'none'} aria-hidden="true" /></button>
      </div>}
    </header>

    {!room ? <section className="room-detail__not-found"><h2>Không tìm thấy phòng trọ</h2><p>Phòng mẫu này không có trong danh sách xem thử.</p><button type="button" onClick={onBack}>{backDestination === 'home' ? 'Quay lại trang chủ' : 'Quay lại danh sách tìm kiếm'}</button></section> : <div className="room-detail__body">
      <section className="room-detail__gallery" aria-label="Hình ảnh phòng">
        <div className="room-detail__main-image">{imageFailed ? <span role="img" aria-label="Không tải được ảnh phòng">Không có ảnh phòng</span> : <img src={room.image} alt={`${room.imageAlt}, góc nhìn ${activeImage + 1}`} style={{ objectPosition: galleryPositions[activeImage] }} onError={() => setImageFailed(true)} />}</div>
        <div className="room-detail__thumbnails">{galleryPositions.map((position, index) => <button key={position} type="button" aria-label={`Xem góc nhìn minh họa ${index + 1}`} aria-pressed={activeImage === index} className={activeImage === index ? 'is-active' : ''} onClick={() => setActiveImage(index)}>{imageFailed ? <span>Ảnh {index + 1}</span> : <img src={room.image} alt="" style={{ objectPosition: position }} />}</button>)}</div>
        <p>Ba góc nhìn cắt từ cùng một ảnh minh họa.</p>
      </section>

      <section className="room-detail__section" aria-labelledby="room-info-title">
        <h2 id="room-info-title">Thông tin phòng</h2>
        <h3>{room.description}</h3>
        <strong className="room-detail__rent">{money(room.price)}/tháng</strong>
        <p className="room-detail__address"><MapPin size={16} aria-hidden="true" />{room.address}</p>
        <div className="room-detail__specs"><span><House size={16} aria-hidden="true" />{room.area} m²</span><span><Users size={16} aria-hidden="true" />{room.capacity === null ? 'Chưa cập nhật' : `${room.capacity} người`}</span><span><House size={16} aria-hidden="true" />{room.roomType ?? 'Chưa cập nhật'}</span></div>
      </section>

      <section className="room-detail__section" aria-labelledby="room-cost-title"><h2 id="room-cost-title">Chi phí thuê</h2><div className="room-detail__card room-detail__costs">
        <div><House size={16} aria-hidden="true" /><span>Tiền phòng</span><strong>{money(room.price)}/tháng</strong></div>
        <div><Wallet size={16} aria-hidden="true" /><span>Tiền cọc</span><strong>{room.deposit === null ? 'Chưa cập nhật' : money(room.deposit)}</strong></div>
        <div><Zap size={16} aria-hidden="true" /><span>Điện</span><strong>{room.electricityPrice === null ? 'Chưa cập nhật' : `${money(room.electricityPrice)}/kWh`}</strong></div>
        <div><Droplets size={16} aria-hidden="true" /><span>Nước</span><strong>{room.waterPrice === null ? 'Chưa cập nhật' : `${money(room.waterPrice)}/m³`}</strong></div>
        <div><Wifi size={16} aria-hidden="true" /><span>Internet</span><strong>{room.internetPrice === null ? 'Chưa cập nhật' : `${money(room.internetPrice)}/tháng`}</strong></div>
      </div></section>

      <section className="room-detail__section" aria-labelledby="room-amenities-title"><h2 id="room-amenities-title">Tiện ích</h2><div className="room-detail__card room-detail__amenities">{room.amenities.length ? room.amenities.map((id) => {
        const amenity = amenityDisplay[id]
        if (!amenity) return null
        const AmenityIcon = amenity.icon
        return <div key={id}><AmenityIcon size={20} aria-hidden={true} /><span>{amenity.label}</span></div>
      }) : <span>Chưa cập nhật</span>}</div></section>

      <section className="room-detail__section" aria-labelledby="room-description-title"><h2 id="room-description-title">Mô tả phòng</h2><div className="room-detail__card room-detail__description"><p>{room.details}</p><small>Dữ liệu mẫu trong Frontend Preview; chưa xác minh tin đăng.</small></div></section>

      <section className="room-detail__section" aria-labelledby="room-owner-title"><h2 id="room-owner-title">Thông tin chủ cho thuê</h2><div className="room-detail__card room-detail__owner">
        <div className="room-detail__owner-heading"><div className="room-detail__avatar" aria-hidden="true"><House size={24} /></div><div><strong>{room.ownerName ?? 'Chưa cập nhật'}</strong><span>Dữ liệu xem thử · Chưa xác minh</span></div></div>
        <div className="room-detail__phone"><span>Số điện thoại</span><strong>{room.ownerPhone ?? 'Chưa cập nhật'}</strong><button type="button" disabled={!room.ownerPhone} aria-label="Sao chép số điện thoại" onClick={async () => { if (!room.ownerPhone) return; try { await navigator.clipboard.writeText(room.ownerPhone); setNotice('Đã sao chép số điện thoại.') } catch { setNotice('Chưa thể sao chép số điện thoại.') } }}><Copy size={17} aria-hidden="true" /></button></div>
        <button type="button" className="room-detail__contact" onClick={() => setNotice('Liên hệ chỉ khả dụng khi Backend xác thực và cấp quyền xem số điện thoại.')}>Liên hệ ngay</button>
      </div></section>
    </div>}
    {notice && <div className="room-detail__notice" role="status">{notice}<button type="button" aria-label="Đóng thông báo" onClick={() => setNotice('')}>×</button></div>}
  </main>
}

export default RoomDetailPage
