// The tenant bottom bar, the single source for SafeRoom, Contracts, Account and Home. SafeRoom's bar is its design: icons, raised AI button,
// sizes and active state live here once. `fixed` only changes where the bar is placed (Home scrolls the document; SafeRoom's bar is
// absolute inside its own fixed-height screen) and never how it looks.
import './tenant-bottom-navigation.css'
import AccountOutlineIcon from './AccountOutlineIcon'
import AccountFilledIcon from './AccountFilledIcon'
import safeRoomBedActive from '../assets/Safenest-logo saferoom.svg'
import safeRoomBedInactive from '../assets/logo_saferoom_0.svg'
import contractIconActive from '../assets/Icon_hopdong.svg'
import aiButtonActive from '../assets/Rà soát AI-1.svg'
import aiButtonGlow from '../assets/ai-review-glow-soft.svg'
import aiLabelActive from '../assets/ai-review-label-sharp.svg'

export type TenantNavigationDestination = 'home' | 'safe-room' | 'ai-review' | 'contracts' | 'account'
type IconName = 'home' | 'bed' | 'document' | 'user'

function OutlineIcon({ name }: { name: 'home' | 'document' }) {
  const svgProps = { width: 22, height: 22, viewBox: '0 0 24 24', fill: 'none', stroke: 'currentColor', strokeWidth: 1.9, strokeLinecap: 'round' as const, strokeLinejoin: 'round' as const, 'aria-hidden': true as const }
  return name === 'home'
    ? <svg {...svgProps}><path d="m3 10 9-7 9 7v10a1 1 0 0 1-1 1h-5v-7H9v7H4a1 1 0 0 1-1-1z" /></svg>
    : <svg {...svgProps}><path d="M6 3h9l5 5v13H6a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2zM14 3v6h6M8 13h8M8 17h6" /></svg>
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
  return <OutlineIcon name={name} />
}

export default function TenantBottomNavigation({ activeDestination, onNavigate, enabledDestinations = [], fixed = false }: {
  activeDestination: TenantNavigationDestination
  onNavigate?: (destination: TenantNavigationDestination) => void
  enabledDestinations?: TenantNavigationDestination[]
  /** Pin the bar to the viewport bottom (Home) instead of the bottom of a fixed-height screen (SafeRoom and the other tenant screens). */
  fixed?: boolean
}) {
  const items: Array<{ id: TenantNavigationDestination; label: string; icon: IconName; ai?: boolean }> = [
    { id: 'home', label: 'Trang chủ', icon: 'home' },
    { id: 'safe-room', label: 'SafeRoom', icon: 'bed' },
    { id: 'ai-review', label: 'Rà soát AI', icon: 'document', ai: true },
    { id: 'contracts', label: 'Hợp đồng', icon: 'document' },
    { id: 'account', label: 'Tài khoản', icon: 'user' },
  ]

  return (
    <nav className={`safe-room__navigation${fixed ? ' safe-room__navigation--fixed' : ''}`} aria-label="Điều hướng chính">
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
