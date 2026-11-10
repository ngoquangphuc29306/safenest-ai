import { useCallback, useState } from 'react'
import SmallBrandLogo from './SmallBrandLogo'
import SearchFilterSheet from './SearchFilterSheet'
import { BackArrowIcon } from './Login'
import { BottomNavigation, SearchBar, type HomeNavigationTarget } from './HomePage'
import { readSearchState, writeSearchState } from './searchFilters'
import '../HomePage.css'
import '../SearchPage.css'

function SearchSuggestions() {
  return <section className="search-page__suggestions" aria-label="Gợi ý tìm kiếm">
    <p>Nhập từ khóa để tìm phòng trọ</p>
  </section>
}

export function SearchHeader({ onBack }: { onBack: () => void }) {
  return <header className="search-page__header">
    <button type="button" className="search-page__back" aria-label="Quay lại" onClick={onBack}><BackArrowIcon /></button>
    <SmallBrandLogo className="home-header__brand search-page__brand" />
  </header>
}

function SearchPage({ onBack, onResults, onNavigate }: { onBack: () => void; onResults: () => void; onNavigate?: (target: HomeNavigationTarget) => void }) {
  const [initialSearchState] = useState(readSearchState)
  const [keyword, setKeyword] = useState(initialSearchState.keyword)
  const [appliedFilters, setAppliedFilters] = useState(initialSearchState.filters)
  const [draftFilters, setDraftFilters] = useState(initialSearchState.filters)
  const [filterOpen, setFilterOpen] = useState(false)
  const [notice, setNotice] = useState('')

  const closeFilter = useCallback(() => {
    setDraftFilters(appliedFilters)
    setFilterOpen(false)
  }, [appliedFilters])

  function submitSearch() {
    writeSearchState(keyword, appliedFilters)
    onResults()
  }

  function applyFilters() {
    setAppliedFilters(draftFilters)
    writeSearchState(keyword, draftFilters)
    setFilterOpen(false)
    onResults()
  }

  const searchBar = (open: boolean) => <SearchBar
    query={keyword}
    onQueryChange={setKeyword}
    onClear={() => setKeyword('')}
    onSearch={open ? () => {} : submitSearch}
    onFilterClick={open ? closeFilter : () => setFilterOpen(true)}
    filterOpen={open}
  />

  function goHome() {
    writeSearchState(keyword, appliedFilters)
    onBack()
  }

  return <main className="home-page search-page">
    <div inert={filterOpen}>
      <div className="search-page__content">
        <SearchHeader onBack={goHome} />
        {searchBar(false)}
        <SearchSuggestions />
      </div>
      <BottomNavigation activePage="search" onHome={goHome} onNotice={setNotice} onNavigate={onNavigate && ((target) => { writeSearchState(keyword, appliedFilters); onNavigate(target) })} />
    </div>
    {notice && <div className="home-notice" role="status">{notice}<button type="button" aria-label="Đóng thông báo" onClick={() => setNotice('')}>×</button></div>}
    {filterOpen && <SearchFilterSheet searchBar={searchBar(true)} filters={draftFilters} onFiltersChange={setDraftFilters} onClose={closeFilter} onApply={applyFilters} />}
  </main>
}

export default SearchPage
