import { useCallback, useState } from 'react'
import { BottomNavigation, SearchBar, type HomeNavigationTarget } from './HomePage'
import RoomCard from './RoomCard'
import SearchFilterSheet from './SearchFilterSheet'
import { SearchHeader } from './SearchPage'
import { frontendPreviewEnabled } from './frontendPreview'
import { previewRoomFixtures } from './roomFixtures'
import { readSearchState, writeSearchState } from './searchFilters'
import '../HomePage.css'
import '../SearchPage.css'
import '../SearchResultsPage.css'

function SearchResultsPage({ onBack, onHome, onOpenRoom, onNavigate }: { onBack: () => void; onHome: () => void; onOpenRoom: (roomId: string) => void; onNavigate?: (target: HomeNavigationTarget) => void }) {
  const [initialSearchState] = useState(readSearchState)
  const [keyword, setKeyword] = useState(initialSearchState.keyword)
  const [appliedFilters, setAppliedFilters] = useState(initialSearchState.filters)
  const [draftFilters, setDraftFilters] = useState(initialSearchState.filters)
  const [filterOpen, setFilterOpen] = useState(false)
  const [notice, setNotice] = useState('')
  const results = frontendPreviewEnabled ? previewRoomFixtures : []

  const closeFilter = useCallback(() => {
    setDraftFilters(appliedFilters)
    setFilterOpen(false)
  }, [appliedFilters])

  function submitSearch() {
    writeSearchState(keyword, appliedFilters)
  }

  function applyFilters() {
    setAppliedFilters(draftFilters)
    writeSearchState(keyword, draftFilters)
    setFilterOpen(false)
  }

  function leave(go: () => void) {
    writeSearchState(keyword, appliedFilters)
    go()
  }

  const searchBar = (open: boolean) => <SearchBar
    query={keyword}
    onQueryChange={setKeyword}
    onClear={() => setKeyword('')}
    onSearch={open ? () => {} : submitSearch}
    onFilterClick={open ? closeFilter : () => setFilterOpen(true)}
    filterOpen={open}
  />

  return <main className="home-page search-page search-results">
    <div inert={filterOpen}>
      <div className="search-page__content search-results__content">
        <SearchHeader onBack={() => leave(onBack)} />
        {searchBar(false)}
        <div className="search-results__summary"><p>Có {results.length} kết quả được tìm thấy</p>{frontendPreviewEnabled && <span>Dữ liệu mẫu · Chế độ xem thử</span>}</div>
        {frontendPreviewEnabled && <p className="search-results__preview-note">Từ khóa và bộ lọc chỉ được lưu, không lọc phòng mẫu.</p>}
        {results.length ? <section className="search-results__list" aria-label="Kết quả tìm kiếm">
          {results.map((room) => <RoomCard key={room.id} room={room} variant="vertical" onOpen={() => onOpenRoom(room.id)} />)}
        </section> : <section className="search-results__empty" aria-live="polite"><h1>Không tìm thấy phòng phù hợp</h1><p>Hãy thử từ khóa hoặc bộ lọc khác.</p><button type="button" onClick={() => setFilterOpen(true)}>Điều chỉnh bộ lọc</button></section>}
      </div>
      <BottomNavigation activePage="search" onHome={() => leave(onHome)} onNotice={setNotice} onNavigate={onNavigate && ((target) => leave(() => onNavigate(target)))} />
    </div>
    {notice && <div className="home-notice" role="status">{notice}<button type="button" aria-label="Đóng thông báo" onClick={() => setNotice('')}>×</button></div>}
    {filterOpen && <SearchFilterSheet searchBar={searchBar(true)} filters={draftFilters} onFiltersChange={setDraftFilters} onClose={closeFilter} onApply={applyFilters} />}
  </main>
}

export default SearchResultsPage
