// Home of a signed-in tenant: the shared Home shell with REAL data. The newest public rooms come from GET /api/v1/rooms
// (the backend only returns approved public listings); the search box and the quick categories open SafeRoom with a filter
// the API really supports (see homeQueries.ts). No fixture is imported here.
import { useEffect, useState, type FormEvent, type MouseEvent } from 'react'
import { House, Ruler, Search, Wallet } from 'lucide-react'
import HomePage, { type HomeNavigationTarget } from '../../app/HomePage'
import StatusState from '../../components/ui/StatusState'
import './live-home.css'
import { HOME_CATEGORIES, HOME_ROOM_LIMIT, homeSearchFilters } from './homeQueries'
import { fetchRoomPage } from './roomApi'
import { describeRoomError } from './roomErrors'
import { areaText, rentText } from './roomPresentation'
import RoomThumb from './RoomThumb'
import { cancelRoomImageRequests } from './useRoomImages'
import type { PublicRoom, RoomFilters } from './types'

const categoryIcons = { home: House, wallet: Wallet, area: Ruler }

function HomeSearch({ onSearch }: { onSearch: (filters: RoomFilters) => void }) {
  const [text, setText] = useState('')
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    onSearch(homeSearchFilters(text))
  }
  return (
    <>
      <form className="home-search live-home__search" role="search" onSubmit={submit}>
        <button type="submit" className="home-search__submit" aria-label="Tìm phòng"><Search size={21} aria-hidden="true" /></button>
        {/* The backend matches the province exactly and has no free-text search: the label says what is searched. */}
        <input aria-label="Tìm phòng theo tỉnh/thành (nhập đúng tên tỉnh/thành đã đăng)" placeholder="Nhập đúng tên tỉnh/thành, ví dụ: Đà Nẵng" maxLength={100} enterKeyHint="search" value={text} onChange={(event) => setText(event.target.value)} />
      </form>
      <nav className="home-categories live-home__categories" aria-label="Lọc nhanh trong SafeRoom">
        {HOME_CATEGORIES.map(({ label, icon, filters }) => {
          const CategoryIcon = categoryIcons[icon]
          return (
            <button key={label} type="button" className="home-category" onClick={() => onSearch(filters)}>
              <span className="home-category__icon"><CategoryIcon size={22} aria-hidden="true" /></span><span>{label}</span>
            </button>
          )
        })}
      </nav>
    </>
  )
}

type RoomsState = { status: 'loading' } | { status: 'ready'; rooms: PublicRoom[] } | { status: 'error'; message: string }

function LatestRooms({ onOpenRoom }: { onOpenRoom: (listingId: string) => void }) {
  const [attempt, setAttempt] = useState(0)
  const [settled, setSettled] = useState<{ attempt: number; state: RoomsState } | null>(null)
  const state: RoomsState = settled?.attempt === attempt ? settled.state : { status: 'loading' }

  useEffect(() => {
    const controller = new AbortController()
    fetchRoomPage('newest', {}, 0, HOME_ROOM_LIMIT, controller.signal)
      .then((page) => { if (!controller.signal.aborted) setSettled({ attempt, state: { status: 'ready', rooms: page.items.slice(0, HOME_ROOM_LIMIT) } }) })
      .catch((error: unknown) => { if (!controller.signal.aborted) setSettled({ attempt, state: { status: 'error', message: describeRoomError(error) } }) })
    return () => { controller.abort(); cancelRoomImageRequests() }
  }, [attempt])

  function open(event: MouseEvent, listingId: string) {
    if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return // new tab/window: the browser's own behaviour
    event.preventDefault()
    onOpenRoom(listingId)
  }

  return (
    <section className="home-featured live-home__rooms" aria-labelledby="latest-rooms-title">
      {/* "Mới đăng": the backend has no featured ranking, only the publication order. */}
      <div className="home-featured__heading"><h2 id="latest-rooms-title">Phòng trọ mới đăng</h2></div>
      {state.status === 'loading' && (
        <>
          <p className="sn-visually-hidden" role="status">Đang tải phòng mới đăng…</p>
          <div className="home-featured__list" aria-hidden="true">
            {[0, 1].map((key) => <div key={key} className="home-room-card"><span className="live-home__media"><span className="room-thumb__skeleton" /></span></div>)}
          </div>
        </>
      )}
      {state.status === 'error' && <StatusState kind="error" title="Không tải được phòng mới đăng" message={state.message} onRetry={() => setAttempt((current) => current + 1)} />}
      {state.status === 'ready' && state.rooms.length === 0 && <StatusState kind="empty" title="Chưa có phòng nào được đăng" message="Hãy quay lại sau." />}
      {state.status === 'ready' && state.rooms.length > 0 && (
        <div className="home-featured__list">
          {state.rooms.map((room) => (
            <article className="home-room-card" key={room.listing_id}>
              <a className="home-room-card__open" href={`/rooms/${room.listing_id}`} onClick={(event) => open(event, room.listing_id)}>
                <span className="live-home__media"><RoomThumb room={room} /></span>
                <span className="home-room-card__details">
                  <strong>{room.title}</strong>
                  <span>{[room.district, room.province].filter(Boolean).join(' – ')}</span>
                  <span>{areaText(room.area_m2)}</span>
                  <b>{rentText(room.rent_vnd)}</b>
                </span>
              </a>
            </article>
          ))}
        </div>
      )}
    </section>
  )
}

export default function LiveHome({ onNavigate, onOpenRoom, onSearch, onOpenNotifications }: {
  onNavigate: (target: HomeNavigationTarget) => void
  onOpenRoom: (listingId: string) => void
  /** Opens SafeRoom with these filters applied (an empty object = no filter). */
  onSearch: (filters: RoomFilters) => void
  onOpenNotifications?: () => void
}) {
  return <HomePage search={<HomeSearch onSearch={onSearch} />} rooms={<LatestRooms onOpenRoom={onOpenRoom} />} onNavigate={onNavigate} onOpenNotifications={onOpenNotifications} />
}
