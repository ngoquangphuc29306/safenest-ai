import { useState } from 'react'
import type { RoomFixture } from './roomFixtures'

function CheckIcon() {
  return <svg aria-hidden="true" width="10" height="10" viewBox="0 0 10 10" fill="none"><path d="m2 5 2 2 4-4" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" /></svg>
}

function RoomCard({ room, variant = 'compact', onOpen }: { room: RoomFixture; variant?: 'compact' | 'vertical'; onOpen?: () => void }) {
  const [imageFailed, setImageFailed] = useState(false)
  const content = <>
    {imageFailed ? <div className="home-room-card__image-fallback" role="img" aria-label="Không tải được ảnh minh họa phòng trọ">Không có ảnh</div> : <img src={room.image} alt={room.imageAlt} onError={() => setImageFailed(true)} />}
    <div className="home-room-card__details"><strong>{variant === 'vertical' ? room.description : 'Mô tả'}</strong><span>{variant === 'vertical' ? room.address : 'Địa chỉ'}</span><span>{variant === 'vertical' ? room.note : 'Ghi chú'}</span><b>{new Intl.NumberFormat('vi-VN').format(room.price)} đ/tháng</b>
      <div className="home-room-card__badges">{room.verifiedIdentity && <span><CheckIcon /> Xác minh CCCD</span>}{room.verifiedOwner && <span><CheckIcon /> Chính chủ</span>}</div>
    </div>
  </>
  const canOpen = Boolean(onOpen && room.id?.trim())
  return <article className={`home-room-card${variant === 'vertical' ? ' home-room-card--vertical' : ''}`}>
    {canOpen ? <button type="button" className="home-room-card__open" onClick={onOpen} aria-label={`Xem chi tiết ${room.description}`}>{content}</button> : <>{content}{onOpen && <span className="home-room-card__unavailable">Chưa có mã phòng để xem chi tiết</span>}</>}
  </article>
}

export default RoomCard
