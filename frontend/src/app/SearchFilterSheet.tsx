import { useEffect, useRef, useState, type ReactNode } from 'react'
import SmallBrandLogo from './SmallBrandLogo'
import { BackArrowIcon } from './Login'
import { amenityOptions, defaultSearchFilters, districts, type SearchFilters } from './searchFilters'
import '../SearchFilterSheet.css'

type SearchFilterSheetProps = {
  searchBar: ReactNode
  filters: SearchFilters
  onFiltersChange: (filters: SearchFilters) => void
  onClose: () => void
  onApply: () => void
}

const priceOptions = [500000, 1000000, 1500000, 2000000, 2500000, 3000000, 3500000, 4000000, 5000000, 7000000]
const areaOptions = [10, 15, 20, 25, 30, 35, 40, 50, 60, 80, 100]
const formatPrice = (value: number) => `${new Intl.NumberFormat('vi-VN').format(value)} đ`

function FilterChip({ children, selected, onClick, className = '' }: { children: ReactNode; selected: boolean; onClick: () => void; className?: string }) {
  return <button type="button" className={`search-filter__chip ${className}${selected ? ' is-selected' : ''}`} aria-pressed={selected} onClick={onClick}>{children}</button>
}

function RangeFilter({ title, kind, min, max, onMinChange, onMaxChange }: {
  title: string
  kind: 'price' | 'area'
  min: number | null
  max: number | null
  onMinChange: (value: number | null) => void
  onMaxChange: (value: number | null) => void
}) {
  const options = kind === 'price' ? priceOptions : areaOptions
  const format = kind === 'price' ? formatPrice : (value: number) => `${value} m²`
  const makeSelect = (id: string, label: string, value: number | null, onChange: (value: number | null) => void) => (
    <label className="search-filter__range-field" htmlFor={id}>
      <span>{label}</span>
      <span className="search-filter__select-wrap">
        <select id={id} value={value ?? ''} onChange={(event) => onChange(event.target.value ? Number(event.target.value) : null)}>
          <option value="">Chưa chọn</option>
          {options.map((option) => <option key={option} value={option}>{format(option)}</option>)}
        </select>
        <svg aria-hidden="true" width="16" height="16" viewBox="0 0 16 16" fill="none"><path d="m4 6 4 4 4-4" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" /></svg>
      </span>
    </label>
  )
  return <section className="search-filter__section search-filter__section--range" aria-label={title}>
    <h2>{title}</h2>
    <div className="search-filter__range">{makeSelect(`${kind}-min`, 'Từ:', min, onMinChange)}{makeSelect(`${kind}-max`, 'Đến:', max, onMaxChange)}</div>
  </section>
}

function SearchFilterSheet({ searchBar, filters, onFiltersChange, onClose, onApply }: SearchFilterSheetProps) {
  const [error, setError] = useState('')
  const [otherDistrictOpen, setOtherDistrictOpen] = useState(false)
  const closeButtonRef = useRef<HTMLButtonElement>(null)

  useEffect(() => {
    closeButtonRef.current?.focus()
    function onKeyDown(event: KeyboardEvent) {
      if (event.key === 'Escape') onClose()
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [onClose])

  function change(patch: Partial<SearchFilters>) {
    onFiltersChange({ ...filters, ...patch })
    setError('')
  }

  function toggleAmenity(id: string) {
    change({ amenities: filters.amenities.includes(id) ? filters.amenities.filter((item) => item !== id) : [...filters.amenities, id] })
  }

  function toggleDistrict(id: string) {
    change({
      districtIds: filters.districtIds.includes(id)
        ? filters.districtIds.filter((districtId) => districtId !== id)
        : [...filters.districtIds, id],
    })
  }

  function apply() {
    if (filters.minPrice !== null && filters.maxPrice !== null && filters.minPrice > filters.maxPrice) {
      setError('Mức giá từ không được lớn hơn mức giá đến.')
      return
    }
    if (filters.minArea !== null && filters.maxArea !== null && filters.minArea > filters.maxArea) {
      setError('Diện tích từ không được lớn hơn diện tích đến.')
      return
    }
    setError('')
    onApply()
  }

  return <div className="search-filter" role="dialog" aria-modal="true" aria-labelledby="search-filter-title">
    <header className="search-filter__top">
      <button type="button" className="search-filter__back" aria-label="Đóng bộ lọc tìm kiếm" onClick={onClose}><BackArrowIcon /></button>
      <SmallBrandLogo className="home-header__brand search-filter__brand" />
    </header>
    <div className="search-filter__search">{searchBar}</div>
    <div className="search-filter__scroll">
      <div className="search-filter__heading"><h1 id="search-filter-title">Bộ lọc tìm kiếm</h1><button type="button" ref={closeButtonRef} className="search-filter__close" aria-label="Đóng bộ lọc" onClick={onClose}>×</button></div>

      <section className="search-filter__section search-filter__section--district" aria-labelledby="district-title">
        <div className="search-filter__section-heading"><h2 id="district-title">Khu vực</h2><span>Đà Nẵng</span></div>
        <div className="search-filter__chips">
          {districts.map(({ id, label }) => <FilterChip key={id} selected={filters.districtIds.includes(id)} onClick={() => toggleDistrict(id)}>{filters.districtIds.includes(id) && <span aria-hidden="true">✓</span>}{label}</FilterChip>)}
          <button type="button" className="search-filter__chip search-filter__chip--more" aria-expanded={otherDistrictOpen} onClick={() => setOtherDistrictOpen((open) => !open)}>... Khác</button>
        </div>
        {otherDistrictOpen && <div className="search-filter__other" role="status">Chưa có dữ liệu khu vực bổ sung trong dự án.</div>}
      </section>

      <RangeFilter title="Mức giá (đồng/tháng)" kind="price" min={filters.minPrice} max={filters.maxPrice} onMinChange={(value) => change({ minPrice: value })} onMaxChange={(value) => change({ maxPrice: value })} />
      <RangeFilter title="Diện tích (mét vuông)" kind="area" min={filters.minArea} max={filters.maxArea} onMinChange={(value) => change({ minArea: value })} onMaxChange={(value) => change({ maxArea: value })} />

      <section className="search-filter__section" aria-labelledby="amenities-title"><h2 id="amenities-title">Tiện ích</h2><div className="search-filter__chips search-filter__chips--amenities">
        {amenityOptions.map(({ id, label, icon }) => <FilterChip key={id} selected={filters.amenities.includes(id)} className="search-filter__chip--amenity" onClick={() => toggleAmenity(id)}><span aria-hidden="true">{icon}</span>{label}</FilterChip>)}
      </div></section>

      <section className="search-filter__section search-filter__section--verification" aria-labelledby="verification-title"><h2 id="verification-title"><svg aria-hidden="true" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="m12 2 8 4v6c0 5-3.5 8-8 10-4.5-2-8-5-8-10V6z" /><path d="m8 12 3 3 5-6" /></svg>Chứng thực SafeNest</h2><div className="search-filter__chips">
        <FilterChip selected={filters.verifiedIdentity} onClick={() => change({ verifiedIdentity: !filters.verifiedIdentity })}><span aria-hidden="true">✓</span>Xác minh CCCD</FilterChip>
        <FilterChip selected={filters.verifiedOwner} onClick={() => change({ verifiedOwner: !filters.verifiedOwner })}><span aria-hidden="true">✓</span>Chính chủ cho thuê</FilterChip>
      </div><small>Tiêu chí chứng thực chỉ được lưu để xem thử; API tìm phòng chưa hỗ trợ.</small></section>
    </div>
    <footer className="search-filter__actions">{error && <p className="search-filter__error" role="alert">{error}</p>}<button type="button" onClick={() => { change({ ...defaultSearchFilters }); setOtherDistrictOpen(false) }}>Đặt lại</button><button type="button" onClick={apply}>Áp dụng</button></footer>
  </div>
}

export default SearchFilterSheet
