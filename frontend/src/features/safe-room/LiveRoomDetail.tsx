// The real room detail of the tenant marketplace: GET /api/v1/rooms/{id} + its public image list. Only what the public API
// returns is shown: there is no street address, owner name, verification badge or capacity in it, so none is displayed.
import { useEffect, useRef, useState } from 'react'
import { ArrowLeft, ChevronLeft, ChevronRight, Image as ImageIcon, MapPin } from 'lucide-react'
import '../../RoomDetailPage.css'
import './safe-room.css'
import './live-room.css'
import StatusState from '../../components/ui/StatusState'
import { amenityIconFor } from '../../app/amenityDisplay'
import { isApiError } from '../../lib/api/client'
import { parseDescription } from '../landlord/listingForm'
import RoomContact from './RoomContact'
import { fetchRoom, isListingId } from './roomApi'
import { describeRoomError } from './roomErrors'
import { imageNote } from './roomImages'
import { areaText, availabilityText, costText, dateText, depositText, locationText, rentText } from './roomPresentation'
import { cancelRoomImageRequests, useRoomImages } from './useRoomImages'
import type { PublicRoom } from './types'

type DetailState =
  | { status: 'loading' }
  | { status: 'ready'; room: PublicRoom }
  | { status: 'not-found' }
  | { status: 'error'; message: string }

function Gallery({ room }: { room: PublicRoom }) {
  const result = useRoomImages(room.listing_id, room.images.length)
  const [active, setActive] = useState(0)
  const [failed, setFailed] = useState<ReadonlySet<string>>(() => new Set())
  const row = useRef<HTMLDivElement>(null)
  const note = imageNote(room.images.length, result)
  const images = result?.status === 'ready' ? result.images : []

  function show(index: number) {
    const element = row.current
    if (element) element.scrollTo({ left: index * element.clientWidth })
  }

  if (note || images.length === 0) {
    return (
      <section className="live-room__gallery" aria-label="Hình ảnh phòng">
        <div className="live-room__slide">
          {note ? <span className="room-thumb__note"><ImageIcon size={20} aria-hidden="true" />{note}</span> : <span className="room-thumb__skeleton" aria-hidden="true" />}
        </div>
      </section>
    )
  }
  return (
    <section className="live-room__gallery" aria-label="Hình ảnh phòng">
      <div
        ref={row}
        className="live-room__slides"
        onScroll={(event) => setActive(Math.round(event.currentTarget.scrollLeft / Math.max(1, event.currentTarget.clientWidth)))}
      >
        {images.map((image, index) => (
          <div className="live-room__slide" key={image.id}>
            {failed.has(image.id)
              ? <span className="room-thumb__note"><ImageIcon size={20} aria-hidden="true" />Không tải được ảnh</span>
              : <img
                  className="room-thumb__img"
                  src={image.url}
                  alt={image.alt || `Ảnh phòng ${index + 1}: ${room.title}`}
                  loading={index === 0 ? 'eager' : 'lazy'}
                  decoding="async"
                  referrerPolicy="no-referrer"
                  onError={() => setFailed((current) => new Set(current).add(image.id))}
                />}
          </div>
        ))}
      </div>
      {images.length > 1 && (
        <div className="live-room__gallery-controls">
          <button type="button" aria-label="Ảnh trước" disabled={active === 0} onClick={() => show(active - 1)}><ChevronLeft size={22} aria-hidden="true" /></button>
          <span aria-live="polite">Ảnh {active + 1} / {images.length}</span>
          <button type="button" aria-label="Ảnh sau" disabled={active >= images.length - 1} onClick={() => show(active + 1)}><ChevronRight size={22} aria-hidden="true" /></button>
        </div>
      )}
    </section>
  )
}

function RoomBody({ room, userId }: { room: PublicRoom; userId: string | null }) {
  const { roomType, description } = parseDescription(room.description)
  const facts: Array<[string, string]> = [
    ['Diện tích', areaText(room.area_m2)],
    ['Tình trạng', availabilityText(room.availability)],
    ...(room.available_from ? [['Có thể vào ở từ', dateText(room.available_from)] as [string, string]] : []),
    ...(roomType ? [['Loại phòng', roomType] as [string, string]] : []),
    ['Tiền cọc', depositText(room.deposit_vnd)],
    ['Ngày đăng', dateText(room.published_at)],
  ]
  return (
    <div className="room-detail__body">
      <Gallery room={room} />

      <section className="room-detail__section" aria-labelledby="live-room-title">
        <h2 className="live-room__title" id="live-room-title">{room.title}</h2>
        <strong className="room-detail__rent">{rentText(room.rent_vnd)}</strong>
        <p className="room-detail__address live-room__text"><MapPin size={16} aria-hidden="true" />{locationText(room)}</p>
        <dl className="room-detail__card live-room__facts">
          {facts.map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}
        </dl>
      </section>

      <section className="room-detail__section" aria-labelledby="live-room-costs">
        <h2 id="live-room-costs">Chi phí khác</h2>
        {room.costs.length === 0
          ? <p className="room-detail__card live-room__text">Chủ trọ chưa công bố chi phí điện, nước và phí khác.</p>
          : (
            <dl className="room-detail__card live-room__facts">
              {room.costs.map((cost) => (
                <div key={cost.cost_type}>
                  <dt>{cost.cost_type}</dt>
                  <dd>{costText(cost)}{cost.notes && <small>{cost.notes}</small>}</dd>
                </div>
              ))}
            </dl>
          )}
      </section>

      <section className="room-detail__section" aria-labelledby="live-room-amenities">
        <h2 id="live-room-amenities">Tiện ích</h2>
        {room.amenities.length === 0
          ? <p className="room-detail__card live-room__text">Chủ trọ chưa liệt kê tiện ích.</p>
          : (
            <ul className="live-room__chips">
              {room.amenities.map((amenity) => {
                const AmenityIcon = amenityIconFor(amenity)
                return <li key={amenity}>{AmenityIcon && <AmenityIcon size={16} aria-hidden={true} />}{amenity}</li>
              })}
            </ul>
          )}
      </section>

      <section className="room-detail__section" aria-labelledby="live-room-description">
        <h2 id="live-room-description">Mô tả phòng</h2>
        <p className="room-detail__card live-room__text live-room__description">{description.trim() || 'Chủ trọ chưa viết mô tả.'}</p>
      </section>

      {/* key: another room or another signed-in user never sees a number that was fetched before. */}
      <RoomContact key={`${room.listing_id}:${userId ?? ''}`} listingId={room.listing_id} />
    </div>
  )
}

export default function LiveRoomDetail({ listingId, userId, onBack, onOpenList }: {
  /** The id from the address bar; anything that is not a UUID is shown as "not found" without a request. */
  listingId: string
  /** The signed-in user; only used to drop a shown phone number when the user changes. */
  userId: string | null
  onBack: () => void
  onOpenList: () => void
}) {
  const valid = isListingId(listingId)
  const [attempt, setAttempt] = useState(0)
  const requestKey = `${listingId}:${attempt}`
  const [settled, setSettled] = useState<{ key: string; state: DetailState } | null>(null)
  // A result belongs to the request that produced it: after the room changes, the old one is never shown.
  const state: DetailState = !valid ? { status: 'not-found' } : settled?.key === requestKey ? settled.state : { status: 'loading' }

  useEffect(() => {
    if (!valid) return
    const controller = new AbortController()
    fetchRoom(listingId, controller.signal)
      .then((room) => { if (!controller.signal.aborted) setSettled({ key: requestKey, state: { status: 'ready', room } }) })
      .catch((error: unknown) => {
        if (controller.signal.aborted) return
        setSettled({ key: requestKey, state: isApiError(error) && error.status === 404 ? { status: 'not-found' } : { status: 'error', message: describeRoomError(error) } })
      })
    return () => { controller.abort(); cancelRoomImageRequests() }
  }, [listingId, requestKey, valid])

  return (
    <main className="room-detail live-room" aria-label="Chi tiết phòng">
      <header className="room-detail__header">
        <button type="button" aria-label="Quay lại" onClick={onBack}><ArrowLeft size={24} aria-hidden="true" /></button>
        <h1>Chi tiết phòng</h1>
        <span aria-hidden="true" />
      </header>
      {state.status === 'loading' && <StatusState kind="loading" message="Đang tải thông tin phòng…" />}
      {state.status === 'error' && <StatusState kind="error" title="Không tải được thông tin phòng" message={state.message} onRetry={() => setAttempt((current) => current + 1)} />}
      {state.status === 'not-found' && (
        <section className="room-detail__not-found live-room__not-found" role="status">
          <h2>Phòng không còn được đăng công khai</h2>
          <p>Tin này đã được gỡ, đang chờ duyệt lại hoặc địa chỉ không đúng.</p>
          <button type="button" onClick={onOpenList}>Về danh sách phòng</button>
        </section>
      )}
      {state.status === 'ready' && <RoomBody room={state.room} userId={userId} />}
    </main>
  )
}
