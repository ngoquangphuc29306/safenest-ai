// The Home screen's shell: header, AI-review banner, rental guide and bottom navigation. It has no room data of its own:
// the search area and the room section are given by the caller (PreviewHomePage: fixtures; LiveHome: the backend), so this
// file never imports preview fixtures.
import { useState, type FormEvent, type ReactNode } from 'react'
import SmallBrandLogo from './SmallBrandLogo'
import { NavigationIcon } from '../features/safe-room/SafeRoom'
import aiButtonActive from '../assets/Rà soát AI-1.svg'
import aiButtonGlow from '../assets/ai-review-glow-soft.svg'
import contractImage from '../assets/home-figma-0.png'
import '../HomePage.css'

type IconName = 'bell' | 'search' | 'filter' | 'home' | 'pin' | 'shield' | 'users' | 'star' | 'bed' | 'file' | 'user' | 'spark' | 'bolt' | 'check'

export function Icon({ name, size = 24 }: { name: IconName; size?: number }) {
  const paths: Record<IconName, React.ReactNode> = {
    bell: <><path d="M18 8a6 6 0 0 0-12 0c0 7-3 7-3 9h18c0-2-3-2-3-9" /><path d="M10 21h4" /></>,
    search: <><circle cx="11" cy="11" r="7" /><path d="m16 16 5 5" /></>,
    filter: <><path d="M4 7h16M4 17h16" /><circle cx="9" cy="7" r="2" fill="currentColor" stroke="none" /><circle cx="16" cy="17" r="2" fill="currentColor" stroke="none" /></>,
    home: <><path d="m3 10 9-7 9 7v11H3z" /><path d="M9 21v-7h6v7" /></>,
    pin: <><path d="M20 10c0 5-8 11-8 11S4 15 4 10a8 8 0 1 1 16 0Z" /><circle cx="12" cy="10" r="2.5" /></>,
    shield: <><path d="m12 2 8 4v6c0 5-3.5 8-8 10-4.5-2-8-5-8-10V6z" /><path d="m8.5 12 2.5 2.5 4.5-5" /></>,
    users: <><circle cx="9" cy="8" r="3" /><path d="M3 20v-2a6 6 0 0 1 12 0v2zM16 5a3 3 0 0 1 0 6M18 15a5 5 0 0 1 3 5" /></>,
    star: <path d="m12 2 3 6.5 7 .9-5.1 5 .9 7-5.8-3.3-5.8 3.3.9-7-5.1-5 7-.9z" />,
    bed: <><path d="M3 20V7m18 13V7M3 17h18M5 11h14a2 2 0 0 1 2 2v4H3v-4a2 2 0 0 1 2-2ZM5 11V8a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2v3" /></>,
    file: <><path d="M5 2h10l4 4v16H5zM15 2v5h4M8 12h8M8 16h8" /></>,
    user: <><circle cx="12" cy="8" r="4" /><path d="M4 21a8 8 0 0 1 16 0" /></>,
    spark: <><path d="m12 2 1.8 6.2L20 10l-6.2 1.8L12 18l-1.8-6.2L4 10l6.2-1.8zM19 17l.7 1.3L21 19l-1.3.7L19 21l-.7-1.3L17 19l1.3-.7z" /></>,
    bolt: <path d="M13 2 5 13h6l-1 9 9-12h-6z" />,
    check: <path d="m5 12 4 4L19 6" />,
  }
  return <svg aria-hidden="true" width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">{paths[name]}</svg>
}

// Destinations outside the search flow. Wired by the parent only when those screens exist (development preview).
export type HomeNavigationTarget = 'safe-room' | 'ai-review' | 'contracts' | 'account'
const navigationTargets: Partial<Record<string, HomeNavigationTarget>> = {
  SafeRoom: 'safe-room', 'Rà soát AI': 'ai-review', 'Hợp đồng': 'contracts', 'Tài khoản': 'account',
}

function HomeHeader({ onNotice, onOpenNotifications }: { onNotice: (message: string) => void; onOpenNotifications?: () => void }) {
  return <>
    <header className="home-header">
      <SmallBrandLogo className="home-header__brand" />
      <button className="home-icon-button" type="button" aria-label="Thông báo" onClick={() => onOpenNotifications ? onOpenNotifications() : onNotice('Màn hình thông báo đang được phát triển.')}><Icon name="bell" /></button>
    </header>
    <div className="home-greeting"><p>Xin chào,</p><h1>Tìm phòng trọ an toàn cùng SafeNest</h1></div>
  </>
}

export function SearchBar({ query, onQueryChange, onSearch, onFilterClick, onFocus, onClear, filterOpen = false }: { query: string; onQueryChange: (value: string) => void; onSearch: () => void; onFilterClick: () => void; onFocus?: () => void; onClear?: () => void; filterOpen?: boolean }) {
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    onSearch()
  }
  return <form className="home-search" role="search" onSubmit={submit}>
    <button type="submit" className="home-search__submit" aria-label="Tìm kiếm"><Icon name="search" size={21} /></button>
    <input aria-label="Tìm kiếm phòng trọ" placeholder="Tìm kiếm" value={query} onFocus={onFocus} onChange={(event) => onQueryChange(event.target.value)} />
    {onClear && query && <button type="button" aria-label="Xóa từ khóa" onClick={onClear}>×</button>}
    <button type="button" aria-label={filterOpen ? 'Đóng bộ lọc tìm kiếm' : 'Mở bộ lọc tìm kiếm'} aria-expanded={filterOpen} onClick={onFilterClick}><Icon name="filter" size={21} /></button>
  </form>
}

function AIBanner({ onNotice, onTry }: { onNotice: (message: string) => void; onTry?: () => void }) {
  return <section className="home-ai-banner" aria-label="AI rà soát hợp đồng">
    <div className="home-ai-banner__copy"><div className="home-ai-banner__title"><Icon name="spark" size={29} /><span>AI RÀ SOÁT<br />HỢP ĐỒNG</span></div><button type="button" onClick={() => onTry ? onTry() : onNotice('Tính năng rà soát hợp đồng AI đang được phát triển.')}>Thử ngay</button></div>
    <img src={contractImage} alt="Minh họa tài liệu hợp đồng" />
  </section>
}

function RentalGuideCard({ onNotice }: { onNotice: (message: string) => void }) {
  return <section className="home-guide"><h2>Cẩm nang thuê trọ cho sinh viên</h2><p>Mô tả</p><button type="button" onClick={() => onNotice('Cẩm nang thuê trọ đang được phát triển.')}>xem thêm &gt;</button></section>
}

export function BottomNavigation({ onNotice, activePage = 'home', onHome, onNavigate }: { onNotice: (message: string) => void; activePage?: 'home' | 'search'; onHome?: () => void; onNavigate?: (target: HomeNavigationTarget) => void }) {
  const items: { label: string; icon: 'home' | 'bed' | 'document' | 'user'; active?: boolean; ai?: boolean }[] = [
    { label: 'Trang chủ', icon: 'home', active: activePage === 'home' }, { label: 'SafeRoom', icon: 'bed', active: activePage === 'search' },
    { label: 'Rà soát AI', icon: 'document', ai: true }, { label: 'Hợp đồng', icon: 'document' },
    { label: 'Tài khoản', icon: 'user' },
  ]
  return <nav className="home-bottom-nav" aria-label="Điều hướng chính">{items.map(({ label, icon, active, ai }) => <button key={label} type="button" className={`home-bottom-nav__item${active ? ' is-active' : ''}${ai ? ' is-ai' : ''}`} aria-current={active ? 'page' : undefined} aria-label={ai ? label : undefined} onClick={() => { const target = navigationTargets[label]; if (label === 'Trang chủ' && onHome) onHome(); else if (!active && target && onNavigate) onNavigate(target); else if (!active) onNotice(`Màn hình ${label} đang được phát triển.`) }}>
    {ai ? <span className="home-bottom-nav__icon" aria-hidden="true"><img className="home-bottom-nav__ai-glow" src={aiButtonGlow} alt="" /><img className="home-bottom-nav__ai-disc" src={aiButtonActive} alt="" /></span> : <span className="home-bottom-nav__icon"><NavigationIcon name={icon} active={Boolean(active)} /></span>}
    <span>{label === 'SafeRoom' ? <>Safe<wbr />Room</> : label}</span>
  </button>)}</nav>
}

function HomePage({ search, rooms, overlay, inert = false, onNavigate, onOpenNotifications }: {
  /** Search box and quick categories. */
  search: ReactNode
  /** The room section. */
  rooms: ReactNode
  /** A sheet shown above the page; the page behind it is `inert` while it is open. */
  overlay?: ReactNode
  inert?: boolean
  onNavigate?: (target: HomeNavigationTarget) => void
  onOpenNotifications?: () => void
}) {
  const [notice, setNotice] = useState('')
  return <main className="home-page" aria-label="Trang chủ">
    <div inert={inert}>
      <div className="home-page__content">
        <HomeHeader onNotice={setNotice} onOpenNotifications={onOpenNotifications} />
        {search}
        <AIBanner onNotice={setNotice} onTry={onNavigate && (() => onNavigate('ai-review'))} />
        {rooms}
        <RentalGuideCard onNotice={setNotice} />
      </div>
      <BottomNavigation onNotice={setNotice} onNavigate={onNavigate} />
    </div>
    {notice && <div className="home-notice" role="status">{notice}<button type="button" aria-label="Đóng thông báo" onClick={() => setNotice('')}>×</button></div>}
    {overlay}
  </main>
}

export default HomePage
