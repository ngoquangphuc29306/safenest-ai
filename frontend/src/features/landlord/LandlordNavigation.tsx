import type { LandlordNavigationDestination } from './types'
import AccountOutlineIcon from '../../components/AccountOutlineIcon'
import AccountFilledIcon from '../../components/AccountFilledIcon'
import './landlord.css'

interface LandlordNavigationProps {
  activeDestination: LandlordNavigationDestination
  onNavigate: (destination: LandlordNavigationDestination) => void
}

const items: Array<{ id: LandlordNavigationDestination; label: string; icon: 'home' | 'create' | 'rooms' | 'account' }> = [
  { id: 'home', label: 'Trang chủ', icon: 'home' },
  { id: 'create-listing', label: 'Tạo tin đăng', icon: 'create' },
  { id: 'rooms', label: 'Phòng trọ', icon: 'rooms' },
  { id: 'account', label: 'Tài khoản', icon: 'account' },
]

export default function LandlordNavigation({ activeDestination, onNavigate }: LandlordNavigationProps) {
  return (
    <nav className="landlord-navigation" aria-label="Điều hướng chủ trọ">
      {items.map((item) => (
        <button
          key={item.id}
          className={`landlord-navigation__item${item.id === 'account' ? ' landlord-navigation__item--account' : ''}${item.id === activeDestination ? ' is-active' : ''}`}
          type="button"
          aria-current={item.id === activeDestination ? 'page' : undefined}
          onClick={() => onNavigate(item.id)}
        >
          {item.id === 'account' ? (
            <span className="landlord-navigation__account-icon-slot" aria-hidden="true">
              <NavigationIcon name={item.icon} active={item.id === activeDestination} />
            </span>
          ) : (
            <NavigationIcon name={item.icon} active={item.id === activeDestination} />
          )}
          <span>{item.label}</span>
        </button>
      ))}
    </nav>
  )
}

function NavigationIcon({ name, active }: { name: 'home' | 'create' | 'rooms' | 'account'; active: boolean }) {
  const common = {
    className: 'landlord-navigation__icon',
    viewBox: '0 0 24 24',
    fill: 'none',
    stroke: 'currentColor',
    strokeWidth: 1.8,
    strokeLinecap: 'round' as const,
    strokeLinejoin: 'round' as const,
    'aria-hidden': true as const,
  }

  if (name === 'home') {
    return active
      ? <svg {...common} fill="currentColor" stroke="none"><path d="m2 11 10-9 10 9h-3v10h-5v-7h-4v7H5V11z" /></svg>
      : <svg {...common}><path d="m3 10 9-7 9 7v10a1 1 0 0 1-1 1h-5v-7H9v7H4a1 1 0 0 1-1-1z" /></svg>
  }
  if (name === 'create') return active
    ? <svg {...common}>
        <path d="M5 2h10l5 5v15H5z" fill="currentColor" stroke="none" />
        <path d="M15 2v5h5M8 11h7M8 15h4" stroke="#fff" strokeWidth="1.7" />
        <path d="m13.7 19.4 5.8-5.8 1.9 1.9-5.8 5.8-2.8.8z" fill="currentColor" stroke="#fff" strokeWidth="1" strokeLinejoin="round" />
      </svg>
    : <svg {...common}><path d="M5 3h12l4 4v14H5zM16 3v5h5M8 12h8M8 16h5" /></svg>
  if (name === 'rooms') return active
    ? <svg {...common}>
        <path d="M3 21V8l8-4v17zM11 21V3l10 4v14zM2 21h20" fill="currentColor" stroke="none" />
        <path d="M6 10h2v2H6zm0 4h2v2H6zm8-7h2v2h-2zm0 4h2v2h-2zm0 4h2v2h-2zm4-7h1v2h-1zm0 4h1v2h-1z" fill="#fff" stroke="none" />
      </svg>
    : <svg {...common}><path d="M3 21V8l8-4v17M11 21V3l10 4v14M2 21h20M6 10v2m0 3v2m9-8v2m0 3v2m3-6v2m0 3v2" /></svg>
  return active
    ? <AccountFilledIcon className="landlord-navigation__icon" />
    : <AccountOutlineIcon className="landlord-navigation__icon" />
}
