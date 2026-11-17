// Home of the signed-out DEVELOPMENT PREVIEW only: fixture rooms, the fixture search flow and its filter sheet.
// A real session never renders this file (App shows LiveHome instead).
import { useCallback, useState } from 'react'
import HomePage, { Icon, SearchBar, type HomeNavigationTarget } from './HomePage'
import SearchFilterSheet from './SearchFilterSheet'
import RoomCard from './RoomCard'
import { readSearchState, writeSearchState } from './searchFilters'
import { roomFixtures } from './roomFixtures'

const categories = [
  { label: 'Tất cả', icon: 'home' }, { label: 'Gần tôi', icon: 'pin' },
  { label: 'Chính chủ', icon: 'shield' }, { label: 'Ở ghép', icon: 'users' },
  { label: 'Ưu đãi SV', icon: 'star' },
] as const

function QuickCategories() {
  const [selected, setSelected] = useState('Tất cả')
  return <div className="home-categories" aria-label="Danh mục tìm kiếm nhanh">
    {categories.map(({ label, icon }) => <button key={label} type="button" className={selected === label ? 'home-category is-active' : 'home-category'} aria-pressed={selected === label} onClick={() => setSelected(label)}>
      <span className="home-category__icon"><Icon name={icon} size={22} /></span><span>{label}</span>
    </button>)}
  </div>
}

function FeaturedRooms({ onOpenRoom }: { onOpenRoom: (roomId: string) => void }) {
  return <section className="home-featured" aria-labelledby="featured-title">
    <div className="home-featured__heading"><h2 id="featured-title">Phòng trọ nổi bật</h2><span>Dữ liệu minh họa · Chưa xác minh</span></div>
    <div className="home-featured__list">{roomFixtures.map((room) => <RoomCard key={room.id} room={room} onOpen={() => onOpenRoom(room.id)} />)}</div>
  </section>
}

function PreviewHomePage({ onOpenSearch, onShowResults, onOpenRoom, onNavigate, onOpenNotifications }: { onOpenSearch: () => void; onShowResults: () => void; onOpenRoom: (roomId: string) => void; onNavigate?: (target: HomeNavigationTarget) => void; onOpenNotifications?: () => void }) {
  const [initialSearchState] = useState(readSearchState)
  const [keyword, setKeyword] = useState(initialSearchState.keyword)
  const [appliedFilters, setAppliedFilters] = useState(initialSearchState.filters)
  const [draftFilters, setDraftFilters] = useState(initialSearchState.filters)
  const [filterOpen, setFilterOpen] = useState(false)
  const closeFilter = useCallback(() => { setFilterOpen(false); setDraftFilters(appliedFilters) }, [appliedFilters])

  function openSearch() {
    writeSearchState(keyword, appliedFilters)
    onOpenSearch()
  }

  function applyFilters() {
    setAppliedFilters(draftFilters)
    writeSearchState(keyword, draftFilters)
    setFilterOpen(false)
    onShowResults()
  }

  const navigate = onNavigate && ((target: HomeNavigationTarget) => { writeSearchState(keyword, appliedFilters); onNavigate(target) })

  const searchBar = (open: boolean) => <SearchBar query={keyword} onQueryChange={setKeyword} onFocus={open ? undefined : openSearch} onSearch={open ? () => {} : openSearch} onFilterClick={open ? closeFilter : () => setFilterOpen(true)} filterOpen={open} />

  return <HomePage
    search={<>{searchBar(false)}<QuickCategories /></>}
    rooms={<FeaturedRooms onOpenRoom={onOpenRoom} />}
    overlay={filterOpen && <SearchFilterSheet searchBar={searchBar(true)} filters={draftFilters} onFiltersChange={setDraftFilters} onClose={closeFilter} onApply={applyFilters} />}
    inert={filterOpen}
    onNavigate={navigate}
    onOpenNotifications={onOpenNotifications}
  />
}

export default PreviewHomePage
