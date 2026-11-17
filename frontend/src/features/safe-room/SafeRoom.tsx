import { useEffect, useLayoutEffect, useRef, useState, type FormEvent } from 'react'
import './safe-room.css'
import { fetchRoomPage } from './roomApi'
import { describeRoomError } from './roomErrors'
import { describeFilters } from './homeQueries'
import { areaText } from './roomPresentation'
import RoomThumb from './RoomThumb'
import { cancelRoomImageRequests } from './useRoomImages'
import type { PublicRoom, RoomFilters, RoomSort } from './types'
import SafeNestBrand from '../../components/SafeNestBrand'
import BottomSheet from '../../components/ui/BottomSheet'
import StatusState from '../../components/ui/StatusState'
import AccountOutlineIcon from '../../components/AccountOutlineIcon'
import AccountFilledIcon from '../../components/AccountFilledIcon'
import safeRoomBedActive from '../../assets/Safenest-logo saferoom.svg'
import safeRoomBedInactive from '../../assets/logo_saferoom_0.svg'
import contractIconActive from '../../assets/Icon_hopdong.svg'
import aiButtonActive from '../../assets/Rà soát AI-1.svg'
import aiButtonGlow from '../../assets/ai-review-glow-soft.svg'
import aiLabelActive from '../../assets/ai-review-label-sharp.svg'

type RequestState = 'loading' | 'success' | 'empty' | 'error'
type IconName = 'home' | 'bed' | 'document' | 'user' | 'filter' | 'sort' | 'heart' | 'area' | 'chevron' | 'pin'
export type SafeRoomNavigationDestination = 'home' | 'safe-room' | 'ai-review' | 'contracts' | 'account'

const DEFAULT_FILTERS: RoomFilters = {}
const PAGE_SIZE = 20

/** One list request; its object identity is the key of the request generation. */
interface RoomQuery { sort: RoomSort; filters: RoomFilters }
interface SavedList { query: RoomQuery; rooms: PublicRoom[]; hasMore: boolean; nextOffset: number; scrollTop: number }
// The list as it was when a room was opened, so coming back shows the same rooms at the same place. Public data, memory only,
// used once: any other way of reaching the screen loads the first page again.
let savedList: SavedList | null = null
function rememberList(list: SavedList | null) { savedList = list }

function Icon({ name }: { name: IconName }) {
  const svgProps = {
    width: 22,
    height: 22,
    viewBox: '0 0 24 24',
    fill: 'none',
    stroke: 'currentColor',
    strokeWidth: 1.9,
    strokeLinecap: 'round' as const,
    strokeLinejoin: 'round' as const,
    'aria-hidden': true as const,
  }

  switch (name) {
    case 'home': return <svg {...svgProps}><path d="m3 10 9-7 9 7v10a1 1 0 0 1-1 1h-5v-7H9v7H4a1 1 0 0 1-1-1z" /></svg>
    case 'bed': return <svg {...svgProps}><path d="M3 5v15M3 15h18v5M6 15V9h6a4 4 0 0 1 4 4v2M16 11h3a2 2 0 0 1 2 2v2" /></svg>
    case 'document': return <svg {...svgProps}><path d="M6 3h9l5 5v13H6a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2zM14 3v6h6M8 13h8M8 17h6" /></svg>
    case 'user': return <svg {...svgProps}><circle cx="12" cy="8" r="4" /><path d="M4 21a8 8 0 0 1 16 0" /></svg>
    case 'filter': return <svg {...svgProps}><path d="M4 6h16M7 12h10M10 18h4" /><circle cx="8" cy="6" r="2" fill="white" /><circle cx="15" cy="12" r="2" fill="white" /></svg>
    case 'sort': return <svg {...svgProps}><path d="M4 5h16l-6.3 7.2v5.2l-3.4 1.8v-7z" /></svg>
    case 'heart': return <svg {...svgProps}><path d="M20.8 8.8c0 5.2-8.8 10-8.8 10s-8.8-4.8-8.8-10a4.4 4.4 0 0 1 8.8-1.1 4.4 4.4 0 0 1 8.8 1.1Z" /></svg>
    case 'area': return <svg {...svgProps}><path d="M3 4h12l6 6v10H3zM15 4v6h6M7 17l3-5 3 5" /></svg>
    case 'chevron': return <svg {...svgProps}><path d="m7 10 5 5 5-5" /></svg>
    case 'pin': return <svg {...svgProps}><path d="M12 21s7-6.2 7-11.5a7 7 0 0 0-14 0C5 14.8 12 21 12 21z" /><circle cx="12" cy="9.5" r="2.5" /></svg>
  }
}

function NavigationIcon({ name, active }: { name: IconName; active: boolean }) {
  if (name === 'bed') {
    return <img className="safe-room__nav-icon" src={active ? safeRoomBedActive : safeRoomBedInactive} alt="" />
  }

  if (name === 'user') {
    return (
      <span className="safe-room__account-icon-slot" aria-hidden="true">
        {active
          ? <AccountFilledIcon className="safe-room__nav-icon safe-room__nav-icon--account-active" />
          : <AccountOutlineIcon className="safe-room__nav-icon safe-room__nav-icon--account" />}
      </span>
    )
  }

  if (active) {
    if (name === 'home') return <svg className="safe-room__nav-icon" viewBox="0 0 24 24" aria-hidden="true"><path fill="currentColor" d="m12 2 10 8v11a1 1 0 0 1-1 1h-6v-7H9v7H3a1 1 0 0 1-1-1V10l10-8Zm0 2.6L4 11v9h3v-7h10v7h3v-9l-8-6.4Z" /><path fill="currentColor" d="M9 14h6v8H9z" /></svg>
    if (name === 'document') return <img className="safe-room__nav-icon" src={contractIconActive} alt="" />
  }
  return <Icon name={name} />
}

function RoomCard({ room, isFavorite, onToggleFavorite, onOpen }: {
  room: PublicRoom
  isFavorite: boolean
  onToggleFavorite: () => void
  onOpen?: () => void
}) {
  const location = [room.district, room.province].filter(Boolean).join(', ')

  const titleId = `room-${room.listing_id}-title`

  return (
    <article className="room-card" aria-labelledby={titleId}>
      {/* The landlord's own photo from the backend, or a text that says why there is none: never a stock photo. */}
      <div className="room-card__media">
        <RoomThumb room={room} />
        <button
          className={`room-card__favorite${isFavorite ? ' is-favorite' : ''}`}
          type="button"
          aria-label={`${isFavorite ? 'Bỏ khỏi' : 'Thêm vào'} danh sách yêu thích (chỉ trong phiên này): ${room.title}`}
          aria-pressed={isFavorite}
          onClick={onToggleFavorite}
        >
          <Icon name="heart" />
        </button>
      </div>
      <div className="room-card__body">
        <h2 className="room-card__title" id={titleId} title={room.title}>
          {/* A real link stretched over the card (CSS), so the favourite button is not nested inside another control. */}
          {onOpen
            ? <a className="room-card__link" href={`/rooms/${room.listing_id}`} onClick={(event) => {
                if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return // new tab/window: the browser's own behaviour
                event.preventDefault()
                onOpen()
              }}>{room.title}</a>
            : room.title}
        </h2>
        <p className="room-card__price"><strong>{new Intl.NumberFormat('vi-VN').format(room.rent_vnd)} đ</strong><span>/tháng</span></p>
        <p className="room-card__facts">
          <span className="room-card__area"><Icon name="area" />{areaText(room.area_m2)}</span>
          {location && <span className="room-card__location"><Icon name="pin" />{location}</span>}
        </p>
      </div>
    </article>
  )
}

const FILTER_FORM_ID = 'safe-room-filter-form'

function FilterPanel({ initialFilters, onApply }: {
  initialFilters: RoomFilters
  onApply: (filters: RoomFilters) => void
}) {
  const [province, setProvince] = useState(initialFilters.province ?? '')
  const [minimumRent, setMinimumRent] = useState(initialFilters.min_rent_vnd?.toString() ?? '')
  const [maximumRent, setMaximumRent] = useState(initialFilters.max_rent_vnd?.toString() ?? '')
  const [minimumArea, setMinimumArea] = useState(initialFilters.min_area_m2?.toString() ?? '')
  const [maximumArea, setMaximumArea] = useState(initialFilters.max_area_m2?.toString() ?? '')
  const [validationMessage, setValidationMessage] = useState('')

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const minRent = minimumRent === '' ? undefined : Number(minimumRent)
    const maxRent = maximumRent === '' ? undefined : Number(maximumRent)
    const minArea = minimumArea === '' ? undefined : Number(minimumArea)
    const maxArea = maximumArea === '' ? undefined : Number(maximumArea)

    if ((minRent !== undefined && maxRent !== undefined && minRent > maxRent)
      || (minArea !== undefined && maxArea !== undefined && minArea > maxArea)) {
      setValidationMessage('Giá trị tối thiểu phải nhỏ hơn hoặc bằng giá trị tối đa.')
      return
    }

    setValidationMessage('')
    onApply({
      province: province.trim() || undefined,
      min_rent_vnd: minRent,
      max_rent_vnd: maxRent,
      min_area_m2: minArea,
      max_area_m2: maxArea,
    })
  }

  return (
    <form id={FILTER_FORM_ID} className="safe-room__filters" onSubmit={submit}>
      <div className="safe-room__filter-fields">
        <label>Tỉnh / thành (nhập đúng tên đã đăng)<input value={province} maxLength={100} onChange={(event) => setProvince(event.target.value)} /></label>
        <label>Giá tối thiểu (đ/tháng)<input type="number" min="0" value={minimumRent} onChange={(event) => setMinimumRent(event.target.value)} /></label>
        <label>Giá tối đa (đ/tháng)<input type="number" min="0" value={maximumRent} onChange={(event) => setMaximumRent(event.target.value)} /></label>
        <label>Diện tích tối thiểu (m²)<input type="number" min="0" step="0.01" value={minimumArea} onChange={(event) => setMinimumArea(event.target.value)} /></label>
        <label>Diện tích tối đa (m²)<input type="number" min="0" step="0.01" value={maximumArea} onChange={(event) => setMaximumArea(event.target.value)} /></label>
      </div>
      {validationMessage && <p className="safe-room__validation" role="alert">{validationMessage}</p>}
    </form>
  )
}

export function BottomNavigation({ activeDestination, onNavigate, enabledDestinations = [] }: {
  activeDestination: SafeRoomNavigationDestination
  onNavigate?: (destination: SafeRoomNavigationDestination) => void
  enabledDestinations?: SafeRoomNavigationDestination[]
}) {
  const items: Array<{ id: SafeRoomNavigationDestination; label: string; icon: IconName; ai?: boolean }> = [
    { id: 'home', label: 'Trang chủ', icon: 'home' },
    { id: 'safe-room', label: 'SafeRoom', icon: 'bed' },
    { id: 'ai-review', label: 'Rà soát AI', icon: 'document', ai: true },
    { id: 'contracts', label: 'Hợp đồng', icon: 'document' },
    { id: 'account', label: 'Tài khoản', icon: 'user' },
  ]

  return (
    <nav className="safe-room__navigation" aria-label="Điều hướng chính">
      {items.map((item) => (
        <button
          key={item.id}
          type="button"
          className={`safe-room__navigation-item${item.id === activeDestination ? ' is-active' : ''}${item.id === 'account' ? ' safe-room__navigation-item--account' : ''}${item.ai ? ' safe-room__navigation-item--ai' : ''}`}
          aria-current={item.id === activeDestination ? 'page' : undefined}
          aria-label={item.ai ? item.label : undefined}
          disabled={item.id !== activeDestination && (!onNavigate || (item.id !== 'ai-review' && !enabledDestinations.includes(item.id)))}
          onClick={() => onNavigate?.(item.id)}
        >
          {item.ai ? (
            <>
              <span className="safe-room__ai-button" aria-hidden="true">
                <img className="safe-room__ai-glow" src={aiButtonGlow} alt="" />
                <img className="safe-room__ai-disc" src={aiButtonActive} alt="" />
              </span>
              <img className="safe-room__ai-label-image" src={aiLabelActive} alt="" />
              {/* Real text for narrow screens / 200% zoom, where the fixed-width label image would cover its neighbours. */}
              <span className="safe-room__ai-label-text">{item.label}</span>
            </>
          ) : (
            <>
              <NavigationIcon name={item.icon} active={item.id === activeDestination} />
              <span>{item.id === 'safe-room' ? <>Safe<wbr />Room</> : item.label}</span>
            </>
          )}
        </button>
      ))}
    </nav>
  )
}

export default function SafeRoom({ activeDestination, onNavigate, enabledDestinations, onOpenRoom, initialFilters }: {
  activeDestination: SafeRoomNavigationDestination
  onNavigate?: (destination: SafeRoomNavigationDestination) => void
  enabledDestinations?: SafeRoomNavigationDestination[]
  /** Opens the real room page; absent in the signed-out preview, where cards are not links. */
  onOpenRoom?: (listingId: string) => void
  /** The filter the screen starts with (chosen on Home); afterwards the screen's own filter state is the only one. */
  initialFilters?: RoomFilters
}) {
  const [restored] = useState(() => savedList)
  const [query, setQuery] = useState<RoomQuery>(() => restored?.query ?? { sort: 'newest', filters: initialFilters ?? DEFAULT_FILTERS })
  const { sort, filters } = query
  const [filterOpen, setFilterOpen] = useState(false)
  const filterTrigger = useRef<HTMLButtonElement>(null)
  const [rooms, setRooms] = useState<PublicRoom[]>(() => restored?.rooms ?? [])
  const [hasMore, setHasMore] = useState(() => restored?.hasMore ?? false)
  const [nextOffset, setNextOffset] = useState(() => restored?.nextOffset ?? 0)
  const [favorites, setFavorites] = useState<Set<string>>(() => new Set())
  const [requestState, setRequestState] = useState<RequestState>(() => (restored ? (restored.rooms.length ? 'success' : 'empty') : 'loading'))
  const [moreState, setMoreState] = useState<'idle' | 'loading' | 'error'>('idle')
  const [errorMessage, setErrorMessage] = useState('')
  const [requestVersion, setRequestVersion] = useState(0)
  const listingRef = useRef<HTMLElement>(null)
  // Cancels everything that belongs to the current sort/filter generation (first page and "Tải thêm").
  const generationRef = useRef<AbortController | null>(null)
  // Set when the pressed control disappears with the state it belongs to ("Xóa bộ lọc", "Thử lại"): focus then goes to the results.
  const focusResultsWhenSettled = useRef(false)
  const activeFilters = describeFilters(filters)
  const hasActiveFilters = activeFilters.length > 0

  useLayoutEffect(() => {
    if (restored && listingRef.current) listingRef.current.scrollTop = restored.scrollTop
    rememberList(null)
  }, [restored])

  useEffect(() => {
    const generation = new AbortController()
    generationRef.current = generation
    // A restored list is shown as it was: nothing is requested until the person changes the query or retries.
    if (restored?.query !== query || requestVersion > 0) {
      fetchRoomPage(query.sort, query.filters, 0, PAGE_SIZE, generation.signal)
        .then((page) => {
          if (generation.signal.aborted) return
          setRooms(page.items)
          setHasMore(page.has_more)
          setNextOffset(page.items.length)
          setRequestState(page.items.length ? 'success' : 'empty')
        })
        .catch((error: unknown) => {
          if (generation.signal.aborted) return
          setErrorMessage(describeRoomError(error))
          setRequestState('error')
        })
    }
    return () => { generation.abort(); cancelRoomImageRequests() }
  }, [query, requestVersion, restored])

  useEffect(() => {
    if (requestState === 'loading' || !focusResultsWhenSettled.current) return
    focusResultsWhenSettled.current = false
    listingRef.current?.focus()
  }, [requestState])

  /** A new sort or filter starts again from the first page; the effect cleanup aborts the previous generation. */
  function changeQuery(next: RoomQuery) {
    setRequestState('loading')
    setMoreState('idle')
    setErrorMessage('')
    setQuery(next)
    setFilterOpen(false)
  }
  const applyFilters = (nextFilters: RoomFilters) => changeQuery({ sort, filters: nextFilters })
  const clearFilters = () => changeQuery({ sort, filters: {} })

  function loadMore() {
    const generation = generationRef.current
    if (!generation || moreState === 'loading') return
    setMoreState('loading')
    fetchRoomPage(sort, filters, nextOffset, PAGE_SIZE, generation.signal)
      .then((page) => {
        if (generation.signal.aborted) return
        // Offset pages can overlap when a room is published in between: a room is never listed twice.
        setRooms((current) => current.concat(page.items.filter((room) => !current.some((shown) => shown.listing_id === room.listing_id))))
        setHasMore(page.has_more)
        setNextOffset(nextOffset + page.items.length)
        setMoreState('idle')
      })
      .catch(() => { if (!generation.signal.aborted) setMoreState('error') })
  }

  function openRoom(listingId: string) {
    rememberList({ query, rooms, hasMore, nextOffset, scrollTop: listingRef.current?.scrollTop ?? 0 })
    onOpenRoom?.(listingId)
  }

  function toggleFavorite(listingId: string) {
    setFavorites((current) => {
      const updated = new Set(current)
      if (updated.has(listingId)) updated.delete(listingId)
      else updated.add(listingId)
      return updated
    })
  }

  return (
    <main className="safe-room safe-room--discovery" aria-label="SafeRoom">
      {/* The screen's title for assistive technology: the page had no heading before the room cards. */}
      <h1 className="safe-room__visually-hidden">Tìm phòng trọ</h1>
      <header className="safe-room__header safenest-centered-header">
        <SafeNestBrand />
        <div className="safe-room__controls">
          <label className="safe-room__control">
            <Icon name="sort" />
            <span className="safe-room__visually-hidden">Sắp xếp</span>
            <select aria-label="Sắp xếp phòng" value={sort} onChange={(event) => changeQuery({ sort: event.target.value as RoomSort, filters })}>
              <option value="newest">Mới nhất</option>
              <option value="rent_asc">Giá tăng dần</option>
              <option value="rent_desc">Giá giảm dần</option>
            </select>
            <Icon name="chevron" />
          </label>
          <button
            className="safe-room__control safe-room__filter-trigger"
            type="button"
            aria-haspopup="dialog"
            aria-expanded={filterOpen}
            ref={filterTrigger}
            onClick={() => setFilterOpen(true)}
          >
            <Icon name="filter" /><span>Lọc</span>
          </button>
        </div>
        <BottomSheet
          open={filterOpen}
          returnFocusTo={filterTrigger}
          onClose={() => setFilterOpen(false)}
          title="Lọc phòng"
          footer={(
            <div className="safe-room__filter-actions">
              <button type="button" onClick={clearFilters}>Xóa lọc</button>
              <button type="submit" form={FILTER_FORM_ID}>Áp dụng</button>
            </div>
          )}
        >
          {/* Mounted only while open, so it always starts from the filters in use (as before). */}
          {filterOpen && <FilterPanel initialFilters={filters} onApply={applyFilters} />}
        </BottomSheet>
        <div className="safe-room__categories" role="tablist" aria-label="Danh mục phòng">
          <button className="is-active" type="button" role="tab" aria-selected="true">
            Tất cả phòng
          </button>
        </div>
      </header>

      {/* Not a live region: the cards are not read out. State changes are announced by StatusState and the result count below. */}
      <section ref={listingRef} className="safe-room__listing" aria-label="Danh sách phòng" tabIndex={-1}>
        {/* An applied filter is always visible here (also one that came from Home), with a way to remove it. */}
        {hasActiveFilters && (
          <p className="safe-room__active-filters">
            <span>Đang lọc: {activeFilters.join(' · ')}</span>
            <button type="button" onClick={clearFilters}>Bỏ lọc</button>
          </p>
        )}
        {/* The API gives no total: the line says how many rooms are on screen. */}
        <p className="safe-room__count" role="status">{requestState === 'success' ? `Đang hiển thị ${rooms.length} phòng${hasMore ? ' · còn nữa' : ''}` : ''}</p>
        {requestState === 'loading' && (
          <>
            <StatusState kind="loading" message="Đang tải danh sách phòng…" />
            {/* Card-shaped placeholders so the page does not jump; decorative only. */}
            <div className="safe-room__skeletons" aria-hidden="true">
              {[0, 1].map((key) => <div key={key} className="room-card room-card--skeleton"><span /><span /><span /></div>)}
            </div>
          </>
        )}
        {requestState === 'empty' && (
          <StatusState
            kind="empty"
            title="Chưa có phòng phù hợp"
            message={hasActiveFilters ? 'Thử nới rộng hoặc xóa bộ lọc để xem thêm phòng.' : 'Hiện chưa có phòng nào được đăng. Hãy quay lại sau.'}
            action={hasActiveFilters ? { label: 'Xóa bộ lọc', onClick: () => { focusResultsWhenSettled.current = true; clearFilters() } } : undefined}
          />
        )}
        {requestState === 'error' && (
          <StatusState
            kind="error"
            title="Không tải được danh sách phòng"
            message={errorMessage}
            onRetry={() => { focusResultsWhenSettled.current = true; setRequestState('loading'); setMoreState('idle'); setErrorMessage(''); setRequestVersion((version) => version + 1) }}
          />
        )}
        {requestState === 'success' && rooms.map((room) => (
          <RoomCard
            key={room.listing_id}
            room={room}
            isFavorite={favorites.has(room.listing_id)}
            onToggleFavorite={() => toggleFavorite(room.listing_id)}
            onOpen={onOpenRoom ? () => openRoom(room.listing_id) : undefined}
          />
        ))}
        {requestState === 'success' && hasMore && (
          <div className="safe-room__more">
            {moreState === 'error' && <p role="alert">Không tải thêm được phòng. Hãy kiểm tra mạng rồi thử lại.</p>}
            <button type="button" onClick={loadMore} disabled={moreState === 'loading'} aria-busy={moreState === 'loading'}>{moreState === 'loading' ? 'Đang tải…' : 'Tải thêm'}</button>
          </div>
        )}
      </section>
      <BottomNavigation activeDestination={activeDestination} onNavigate={onNavigate} enabledDestinations={enabledDestinations} />
    </main>
  )
}
